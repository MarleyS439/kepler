"""
Comunicação com o programa de voz, que roda em um processo separado (ver piper-worker/).
"""

import json
import subprocess
import sys
import threading
from pathlib import Path

WORKER = Path(__file__).resolve().parents[2] / "piper-worker" / "worker.py"


class SpeechProcess:
    """
    Programa de voz em execução. Encerra sozinho quando este objeto deixa de ser usado ou o assistente
    termina, e devolve ao sistema toda a memória que ocupava.
    """

    def __init__(self, voice: str, threads: int = 2) -> None:
        self._lock = threading.Lock()
        self._process = subprocess.Popen(
            [sys.executable, str(WORKER), voice, str(threads)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            # Ctrl+C cancela a resposta, não a voz
            start_new_session=True,
        )
        if self._read() != "pronto":
            self.close()
            raise RuntimeError("o programa de voz não iniciou")

    @property
    def alive(self) -> bool:
        """Indica se o programa continua em execução."""
        return self._process.poll() is None

    def synthesize(self, text: str, path: str, length_scale: float | None = None) -> None:
        """
        Grava a fala em um arquivo WAV.

        Raises:
            RuntimeError: O programa falhou ou foi encerrado.
        """
        payload: dict = {"text": text, "path": path}
        if length_scale is not None:
            payload["length_scale"] = float(length_scale)
        with self._lock:
            try:
                self._process.stdin.write(json.dumps(payload) + "\n")
                self._process.stdin.flush()
            except (OSError, ValueError):
                raise RuntimeError("o programa de voz foi encerrado") from None
            answer = self._read()
        if answer != "ok":
            raise RuntimeError(answer or "o programa de voz foi encerrado")

    def _read(self) -> str:
        return self._process.stdout.readline().strip()

    def close(self) -> None:
        """Encerra o programa."""
        for stream in (self._process.stdin, self._process.stdout):
            try:
                stream.close()
            except OSError:
                pass
        try:
            self._process.wait(2)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()

    def __del__(self) -> None:
        if hasattr(self, "_process"):
            self.close()
