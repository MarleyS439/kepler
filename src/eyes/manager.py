"""
Kepler Eyes do lado do assistente: liga e desliga o processo dos olhos, guarda o que ele vê e o vigia.

- O modelo (YOLOX-Nano, 3,6 MB) é baixado na primeira vez e conferido pelo SHA-256.
- Se o processo cair, ele é reiniciado até 3 vezes em 2 minutos; câmera ocupada ou ausente não é reiniciada.
- Sem uso por KEPLER_EYES_MINUTES (10 por padrão), os olhos desligam sozinhos e a câmera é solta.
- Nada é gravado em disco: a prévia e as fotos para descrever ficam na pasta temporária da sessão (em memória).
"""

import atexit
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from config.paths import BASE_DIR

MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx"
MODEL_SHA256 = "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d"
MODEL_FILE = BASE_DIR / "modelos" / "yolox_nano.onnx"
WORKER = Path(__file__).resolve().parent / "worker.py"
DEVICE = os.getenv("KEPLER_EYES_DEVICE", "/dev/video0")
IDLE_MINUTES = float(os.getenv("KEPLER_EYES_MINUTES", "10"))
MAX_RESTARTS = 3
RESTART_WINDOW = 120.0
EXIT_CAMERA = 3


class EyesError(RuntimeError):
    """Os olhos não puderam ligar. A mensagem vai para o usuário."""


def runtime_dir() -> Path:
    """Pasta temporária da sessão, em memória e só do usuário; a de temporários do sistema se ela não existir."""
    folder = Path(os.getenv("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    return folder if folder.is_dir() else Path(tempfile.gettempdir())


def _verified(path: Path) -> bool:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest() == MODEL_SHA256


def ensure_model(offline: bool = False) -> Path:
    """O modelo no disco, baixando na primeira vez. Raises EyesError se não der."""
    if MODEL_FILE.is_file():
        return MODEL_FILE
    if offline:
        raise EyesError("O modelo dos olhos ainda não foi baixado, e o modo offline está ligado. Use /online e ligue de novo.")
    import requests

    MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    partial = MODEL_FILE.with_suffix(".parcial")
    try:
        with requests.get(MODEL_URL, stream=True, timeout=(5, 60)) as response:
            response.raise_for_status()
            with partial.open("wb") as handle:
                for block in response.iter_content(1 << 16):
                    handle.write(block)
    except requests.exceptions.RequestException as exc:
        partial.unlink(missing_ok=True)
        raise EyesError(f"Não consegui baixar o modelo dos olhos ({exc.__class__.__name__}).") from None
    if not _verified(partial):
        partial.unlink(missing_ok=True)
        raise EyesError("O modelo dos olhos veio diferente do esperado e foi descartado.")
    partial.replace(MODEL_FILE)
    return MODEL_FILE


class Eyes:
    """Estado dos olhos, seguro para várias threads. Quem quiser saber das mudanças passa 'listener'."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._process: Optional[subprocess.Popen] = None
        self._restarts: List[float] = []
        self._snapshot = threading.Event()
        self._snapshot_reply: Dict[str, Any] = {}
        self._wanted = False
        self._preview = False
        self._touched = 0.0
        self._exit_hook = False
        self.listener: Optional[Callable[[Dict[str, Any]], None]] = None
        self.frame_listener: Optional[Callable[[Dict[str, Any]], None]] = None
        self.stopped_listener: Optional[Callable[[str], None]] = None
        self._reset()

    def _reset(self) -> None:
        self.state: Dict[str, Any] = {"on": False, "ready": False, "objects": [], "sentence": "", "error": "", "since": 0.0,
                                      "stats": {}, "preview": self._preview}

    # ---- ligar e desligar

    @property
    def on(self) -> bool:
        return self._wanted

    def start(self, offline: bool = False) -> None:
        """Liga os olhos. Raises EyesError se o modelo não estiver disponível."""
        with self._lock:
            if self._wanted:
                self.touch()
                return
            model = ensure_model(offline)
            self._wanted, self._restarts = True, []
            self._reset()
            self.state.update(on=True, since=time.time())
            self._spawn(model)
            self.touch()
        threading.Thread(target=self._watch_idle, daemon=True, name="olhos-ociosos").start()
        if not self._exit_hook:
            # O processo também encerra ao perder a entrada; isto só apressa a câmera a ser solta
            atexit.register(self.stop)
            self._exit_hook = True
        self._changed()

    def stop(self, reason: str = "") -> None:
        with self._lock:
            self._wanted = False
            process, self._process = self._process, None
            self._reset()
            self.state["error"] = ""
        if process:
            _close(process)
        self._changed()
        if reason and self.stopped_listener:
            self.stopped_listener(reason)

    def touch(self) -> None:
        """Alguém usou os olhos: o prazo para desligar sozinhos recomeça."""
        self._touched = time.monotonic()

    def set_preview(self, enabled: bool) -> None:
        with self._lock:
            self._preview = enabled
            self.state["preview"] = enabled
            self._send({"cmd": "preview", "on": enabled})
        if enabled:
            self.touch()

    # ---- consultas

    def snapshot(self, timeout: float = 4.0) -> Path:
        """Grava o quadro atual na pasta temporária da sessão. Raises EyesError."""
        if not self._wanted:
            raise EyesError("Os olhos estão desligados. Diga \"ligue os olhos\" ou use /eyes on.")
        self.touch()
        path = runtime_dir() / f"kepler-eyes-foto-{os.getpid()}.jpg"
        self._snapshot.clear()
        self._send({"cmd": "snapshot", "path": str(path)})
        if not self._snapshot.wait(timeout):
            raise EyesError("A câmera não respondeu a tempo.")
        if self._snapshot_reply.get("error") or not path.is_file():
            raise EyesError(self._snapshot_reply.get("error") or "Não consegui a imagem da câmera.")
        return path

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self.state)

    # ---- processo

    def _spawn(self, model: Path) -> None:
        preview = runtime_dir() / f"kepler-eyes-{os.getpid()}.jpg"
        self._process = subprocess.Popen(
            [sys.executable, str(WORKER), str(model), DEVICE, str(preview)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        if self._preview:
            self._send({"cmd": "preview", "on": True})
        threading.Thread(target=self._read, args=(self._process, model), daemon=True, name="olhos").start()

    def _send(self, command: Dict[str, Any]) -> None:
        process = self._process
        if process and process.stdin and process.poll() is None:
            try:
                process.stdin.write(json.dumps(command) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def _read(self, process: subprocess.Popen, model: Path) -> None:
        assert process.stdout
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            self._on_event(process, event)
        code = process.wait()
        with self._lock:
            if process is not self._process or not self._wanted:
                return
            # Câmera ocupada ou ausente: não adianta tentar de novo
            now = time.monotonic()
            self._restarts = [t for t in self._restarts if now - t < RESTART_WINDOW] + [now]
            give_up = code == EXIT_CAMERA or len(self._restarts) > MAX_RESTARTS
            if give_up:
                error = self.state.get("error") or "Os olhos pararam várias vezes e foram desligados."
                self._wanted, self._process = False, None
                self._reset()
                self.state["error"] = error
            else:
                self.state.update(ready=False)
        self._changed()
        if give_up:
            return
        time.sleep(1)
        with self._lock:
            if self._wanted and process is self._process:
                self._spawn(model)

    def _on_event(self, process: subprocess.Popen, event: Dict[str, Any]) -> None:
        kind = event.get("type")
        with self._lock:
            if process is not self._process:
                return
            if kind == "ready":
                self.state.update(ready=True, error="")
            elif kind == "seen":
                self.state.update(objects=event.get("objects") or [], sentence=event.get("sentence") or "")
            elif kind == "stats":
                self.state["stats"] = {key: value for key, value in event.items() if key != "type"}
            elif kind == "error":
                self.state["error"] = str(event.get("text") or "")
            elif kind == "snapshot":
                self._snapshot_reply = event
                self._snapshot.set()
                return
            elif kind == "frame":
                if self.frame_listener:
                    self.frame_listener(event)
                return
        self._changed()

    def _changed(self) -> None:
        if self.listener:
            try:
                self.listener(self.summary())
            except Exception:
                pass

    def _watch_idle(self) -> None:
        while self._wanted:
            time.sleep(5)
            if self._wanted and time.monotonic() - self._touched > IDLE_MINUTES * 60:
                minutes = f"{IDLE_MINUTES:g}"
                self.stop(f"Desliguei os olhos depois de {minutes} minutos sem uso.")


def _close(process: subprocess.Popen) -> None:
    """Pede para o processo parar; se não parar, encerra. Ao perder a entrada ele também solta a câmera."""
    try:
        if process.stdin:
            process.stdin.write(json.dumps({"cmd": "stop"}) + "\n")
            process.stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()


eyes = Eyes()
