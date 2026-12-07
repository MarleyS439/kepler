"""
Processo dos olhos do Kepler: lê a câmera em tons de cinza e diz o que está à vista.

Sob demanda ("o que estou segurando?"), o reconhecimento aberto (CLIP, open_vocab.py) diz o que está no centro da
imagem entre centenas de nomes. Ele só é carregado no primeiro pedido e sai da memória depois de RECOGNIZER_KEEP
segundos sem uso, para os olhos ligados continuarem leves.

Roda à parte do assistente, com prioridade baixa e um núcleo: se travar, o Kepler continua. Conversa por linhas JSON:
recebe comandos na entrada e escreve eventos na saída. Ao perder a entrada (o Kepler fechou), encerra e solta a câmera.

Uso: python worker.py MODELO [DISPOSITIVO]
"""

import json
import os
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from eyes.detector import Detector, describe  # noqa: E402
from eyes.tracking import Motion, Stable  # noqa: E402

WIDTH, HEIGHT = 640, 480
# Quadros por segundo pedidos ao ffmpeg; o detector roda menos que isso quando a cena está parada
RATE = 4
PREVIEW_SIZE = (320, 240)
# Código de saída quando a câmera não abre: não adianta tentar de novo sozinho
EXIT_CAMERA = 3
EXIT_LOST = 4

CAMERA_BUSY = "A câmera está em uso por outro programa. Feche-o e ligue os olhos de novo."
CAMERA_MISSING = "Não achei a câmera ({device})."
CAMERA_LOST = "A câmera parou de responder."
# Quanto o reconhecimento aberto fica na memória (uns 480 MB) depois do último pedido
RECOGNIZER_KEEP = 120


class Output:
    """Escreve eventos JSON na saída, uma linha cada, sem misturar as threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def __call__(self, kind: str, **data: Any) -> None:
        line = json.dumps({"type": kind, **data}, ensure_ascii=False)
        with self._lock:
            try:
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
            except (BrokenPipeError, ValueError):
                os._exit(0)


# O Y da câmera vai de 16 a 235; esticado para 0 a 255, fica igual ao cinza que o ffmpeg entregava
_FULL_RANGE = np.clip((np.arange(256) - 16) * 255 / 219, 0, 255).round().astype(np.uint8)


class Camera:
    """Quadros em cinza do ffmpeg. Só o mais recente é guardado: se o detector atrasar, os velhos são descartados."""

    def __init__(self, device: str) -> None:
        self.device = device
        self.error = ""
        self._frame: Optional[np.ndarray] = None
        self._raw = b""
        self._count = 0
        self._ready = threading.Condition()
        self._process: Optional[subprocess.Popen] = None
        self._stderr = b""

    def start(self) -> None:
        if not Path(self.device).exists():
            raise RuntimeError(CAMERA_MISSING.format(device=self.device))
        self._process = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "v4l2", "-input_format", "yuyv422",
             "-video_size", f"{WIDTH}x{HEIGHT}", "-i", self.device, "-r", str(RATE), "-f", "rawvideo", "pipe:1"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
        )
        threading.Thread(target=self._read, daemon=True, name="camera").start()
        threading.Thread(target=self._errors, daemon=True, name="camera-erros").start()

    def _errors(self) -> None:
        assert self._process and self._process.stderr
        self._stderr = self._process.stderr.read(4000)

    def _read(self) -> None:
        assert self._process and self._process.stdout
        # O formato da própria câmera (YUYV, 2 bytes por pixel): sem conversão, o ffmpeg usa 0,7% de um núcleo
        # em vez de 2,7% pedindo cinza. O cinza é o byte Y de cada pixel, um sim e outro não.
        size = WIDTH * HEIGHT * 2
        stream = self._process.stdout
        while True:
            data = bytearray()
            while len(data) < size:
                try:
                    chunk = stream.read(size - len(data))
                except (OSError, ValueError):
                    # O Kepler fechou a leitura para encerrar
                    chunk = b""
                if not chunk:
                    break
                data += chunk
            if len(data) < size:
                break
            with self._ready:
                self._raw = bytes(data)
                self._frame = _FULL_RANGE[np.frombuffer(self._raw, dtype=np.uint8)[0::2].reshape(HEIGHT, WIDTH)]
                self._count += 1
                self._ready.notify_all()
        busy = b"busy" in self._stderr.lower() or b"resource busy" in self._stderr.lower()
        self.error = CAMERA_BUSY if busy else CAMERA_LOST
        with self._ready:
            self._ready.notify_all()

    def next(self, after: int, timeout: float) -> tuple:
        """O quadro mais recente depois do número 'after', e o número dele. (None, after) se não chegou nenhum."""
        with self._ready:
            self._ready.wait_for(lambda: self._count > after or self.error, timeout)
            return (self._frame, self._count) if self._count > after else (None, after)

    def latest(self) -> Optional[np.ndarray]:
        with self._ready:
            return self._frame

    def latest_color(self) -> Optional[Image.Image]:
        """O quadro mais recente em cores, convertido só quando pedido (para descrever a cena)."""
        with self._ready:
            raw = self._raw
        if not raw:
            return None
        pixels = np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH // 2, 4)
        luma = pixels[:, :, 0::2].reshape(HEIGHT, WIDTH)
        # U e V valem para os dois pixels do par
        blue, red = (np.repeat(pixels[:, :, index], 2, axis=1) for index in (1, 3))
        return Image.merge("YCbCr", [Image.fromarray(np.ascontiguousarray(channel)) for channel in (luma, blue, red)]).convert("RGB")

    def stop(self) -> None:
        process = self._process
        if process is None:
            return
        # Fechar a leitura antes: senão o ffmpeg fica preso escrevendo num pipe cheio e não termina
        for stream in (process.stdout, process.stderr):
            try:
                stream and stream.close()
            except OSError:
                pass
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class Eyes:
    def __init__(self, model: Path, device: str, preview_path: Path) -> None:
        self.emit = Output()
        self.camera = Camera(device)
        self.detector = Detector(model)
        self.preview_path = preview_path
        self.preview = False
        self.running = True
        self.motion = Motion()
        self.stable = Stable()
        self._recognizer: Any = None
        self._release: Optional[threading.Timer] = None
        self._recognizer_lock = threading.Lock()

    # ---- comandos vindos do Kepler

    def listen(self) -> None:
        for line in sys.stdin:
            try:
                command = json.loads(line)
            except ValueError:
                continue
            name = command.get("cmd")
            if name == "preview":
                self.preview = bool(command.get("on"))
            elif name == "snapshot":
                self._snapshot(str(command.get("path") or ""))
            elif name == "identify":
                self._identify()
            elif name == "stop":
                break
        # Sem entrada, o Kepler fechou: solta a câmera
        self.running = False

    def _snapshot(self, path: str) -> None:
        frame = self.camera.latest_color()
        if frame is None or not path:
            self.emit("snapshot", path="", error="Ainda não chegou nenhuma imagem da câmera.")
            return
        _save_private(frame, Path(path), quality=90)
        self.emit("snapshot", path=path)

    def _identify(self) -> None:
        """O que está no centro da imagem, somando leituras de quadros seguidos."""
        from eyes import open_vocab

        with self._recognizer_lock:
            if self._release:
                self._release.cancel()
            try:
                if self._recognizer is None:
                    self._recognizer = open_vocab.Recognizer()
                recognizer = self._recognizer
            except Exception as exc:  # modelo ausente, corrompido ou onnxruntime com problema
                self.emit("identified", name="", error=f"o reconhecimento aberto não abriu ({exc.__class__.__name__})")
                return
            center = open_vocab.Center(recognizer.names, recognizer.background)
            number, readings, total = 0, 0, None
            for _ in range(open_vocab.WINDOW):
                _, number = self.camera.next(number, timeout=2)
                image = self.camera.latest_color()
                if image is None:
                    break
                # O vetor do CLIP é calculado uma vez e serve tanto ao vocabulário quanto a ensinar/reconhecer objetos
                vector = recognizer.embedding(image)
                center.update(recognizer.probabilities_from(vector))
                total = vector if total is None else total + vector
                readings += 1
            self._release = threading.Timer(RECOGNIZER_KEEP, self._drop_recognizer)
            self._release.daemon = True
            self._release.start()
        if not readings:
            self.emit("identified", name="", error="Ainda não chegou nenhuma imagem da câmera.")
            return
        found = center.current
        # O vetor médio dos quadros vai junto: é com ele que o Kepler ensina e reconhece os objetos do usuário
        embedding = [round(float(x), 6) for x in (total / np.linalg.norm(total))] if total is not None else []
        self.emit("identified", name=found[0] if found else "", score=round(found[1], 2) if found else 0.0,
                  others=found[2] if found else [], embedding=embedding)

    def _drop_recognizer(self) -> None:
        with self._recognizer_lock:
            self._recognizer = None
        _return_memory()

    # ---- laço principal

    def run(self) -> int:
        try:
            self.camera.start()
        except (RuntimeError, OSError) as exc:
            self.emit("error", text=str(exc))
            return EXIT_CAMERA
        threading.Thread(target=self.listen, daemon=True, name="comandos").start()

        number, analyses, started = 0, 0, time.monotonic()
        last_stats, last_cpu, last_analyses = started, _cpu_seconds(), 0
        while self.running:
            frame, number = self.camera.next(number, timeout=5)
            now = time.monotonic()
            if frame is None:
                if self.camera.error or now - started > 8:
                    self.emit("error", text=self.camera.error or CAMERA_LOST)
                    return EXIT_CAMERA if self.camera.error == CAMERA_BUSY or analyses == 0 else EXIT_LOST
                continue
            if analyses == 0:
                self.emit("ready", seconds=round(now - started, 2))
            if self.motion.should_analyze(frame, now, bool(self.stable.objects)) or self.preview:
                found = self.detector.detect(frame)
                self.motion.analyzed(frame, now)
                analyses += 1
                if self.stable.update([d.name for d in found]):
                    listing = self.stable.listing()
                    self.emit("seen", objects=[{"name": name, "count": count} for name, count in listing],
                              sentence=describe(self.stable.names()))
                if self.preview:
                    self._write_preview(frame, found, number)
            if now - last_stats >= 5:
                cpu = _cpu_seconds()
                self.emit("stats", analyses_per_second=round((analyses - last_analyses) / (now - last_stats), 2),
                          cpu_percent=round((cpu - last_cpu) / (now - last_stats) * 100, 1), memory_mb=round(_rss_mb()))
                last_stats, last_cpu, last_analyses = now, cpu, analyses
        return 0

    def _write_preview(self, frame: np.ndarray, found: list, number: int) -> None:
        image = Image.fromarray(frame).resize(PREVIEW_SIZE, Image.BILINEAR)
        _save_private(image, self.preview_path, quality=70)
        self.emit("frame", seq=number, path=str(self.preview_path),
                  boxes=[{"name": d.name, "score": round(d.score, 2), "box": list(d.box)} for d in found])


def _cpu_seconds() -> float:
    """Tempo de processador gasto até agora por este processo. O ffmpeg conta à parte, lido do /proc."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime + _children_cpu()


def _children_cpu() -> float:
    total = 0.0
    tick = os.sysconf("SC_CLK_TCK")
    for task in Path("/proc/self/task").iterdir():
        try:
            children = (task / "children").read_text().split()
        except OSError:
            continue
        for pid in children:
            try:
                fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                total += (int(fields[11]) + int(fields[12])) / tick
            except (OSError, IndexError, ValueError):
                pass
    return total


def _rss_mb() -> float:
    """Memória em uso agora (não o pico), lida do /proc."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _return_memory() -> None:
    """Devolve ao sistema a memória que o modelo liberou; sem isso, o processo continua grande."""
    import ctypes
    import gc

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _save_private(image: Image.Image, path: Path, quality: int) -> None:
    """Grava um JPEG só para o usuário, trocando o arquivo de uma vez para quem lê nunca ver um pela metade."""
    temporary = path.with_name(f".{path.name}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        image.save(handle, "JPEG", quality=quality)
    os.replace(temporary, path)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        os.nice(10)
    except OSError:
        pass
    model = Path(sys.argv[1])
    device = sys.argv[2] if len(sys.argv) > 2 else "/dev/video0"
    preview = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(os.getenv("XDG_RUNTIME_DIR") or "/tmp") / "kepler-eyes.jpg"
    eyes = Eyes(model, device, preview)
    try:
        return eyes.run()
    finally:
        eyes.camera.stop()
        for path in (preview, preview.with_name(f".{preview.name}.tmp")):
            try:
                path.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
