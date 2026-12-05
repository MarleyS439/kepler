"""
Ouve um trecho de música e pergunta ao SongRec o que é.

- Grava ao mesmo tempo o som que sai do computador (YouTube, jogos) e o do microfone (TV, rádio, celular),
  e tenta primeiro o mais alto. O som do computador chega limpo, sem o ruído do ambiente.
- O SongRec (GPL-3.0, pacote do sistema) roda como programa separado: calcula no computador a assinatura do
  áudio e manda só ela ao serviço do Shazam. O som não sai do computador, e não há chave nem custo.
- O trecho gravado fica na pasta temporária da sessão, só para o usuário, e é apagado logo em seguida.
"""

import array
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

RATE = 16000
# Medido com prévias de pop, sertanejo, funk e eletrônica: 5 s bastam, mesmo com ruído forte por cima.
# Sem reconhecer, o Kepler ouve mais um trecho e tenta com os dois juntos.
SECONDS = float(os.getenv("KEPLER_SONG_SECONDS", "6"))
# Abaixo disso é silêncio ou ruído de fundo (RMS de amostras de 16 bits)
SILENCE = 120.0
SOURCES = (("computador", "@DEFAULT_MONITOR@"), ("microfone", "@DEFAULT_SOURCE@"))


class SongError(RuntimeError):
    """Não deu para ouvir ou reconhecer. A mensagem vai para o usuário."""


@dataclass
class Song:
    title: str
    artist: str
    album: str = ""
    year: str = ""
    cover: str = ""
    source: str = ""

    @property
    def query(self) -> str:
        return f"{self.artist} {self.title}".strip()


def available() -> bool:
    return bool(shutil.which("songrec") and shutil.which("parec"))


def _runtime_dir() -> Path:
    folder = Path(os.getenv("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    return folder if folder.is_dir() else Path(tempfile.gettempdir())


def record(seconds: float = SECONDS) -> List[Tuple[str, bytes, float]]:
    """Grava as duas fontes juntas. Retorna (fonte, áudio, volume), da mais alta para a mais baixa."""
    results: Dict[str, Tuple[bytes, float]] = {}

    def capture(name: str, device: str) -> None:
        try:
            process = subprocess.Popen(
                ["parec", "-d", device, "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=200"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return
        assert process.stdout
        audio, end = bytearray(), time.monotonic() + seconds
        wanted = int(RATE * 2 * seconds)
        while time.monotonic() < end and len(audio) < wanted:
            chunk = process.stdout.read1(8192) if hasattr(process.stdout, "read1") else process.stdout.read(8192)
            if not chunk:
                break
            audio += chunk
        process.stdout.close()
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
        results[name] = (bytes(audio), loudness(bytes(audio)))

    threads = [threading.Thread(target=capture, args=source, daemon=True) for source in SOURCES]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(seconds + 5)
    return sorted(((name, audio, level) for name, (audio, level) in results.items()), key=lambda item: -item[2])


def loudness(audio: bytes) -> float:
    """Volume médio (RMS) de áudio de 16 bits."""
    samples = array.array("h", audio[: len(audio) // 2 * 2])
    if not samples:
        return 0.0
    # Uma amostra a cada oito basta para o volume e é bem mais rápido em Python
    picked = samples[::8]
    return math.sqrt(sum(value * value for value in picked) / len(picked))


def recognize(audio: bytes, source: str = "") -> Optional[Song]:
    """Pergunta ao SongRec. None se ele não reconheceu. Raises SongError se não deu para perguntar."""
    path = _runtime_dir() / f"kepler-musica-{os.getpid()}.wav"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle, wave.open(handle, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes(audio)
        try:
            result = subprocess.run(["songrec", "audio-file-to-recognized-song", str(path)],
                                    capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise SongError("O serviço de reconhecimento demorou demais para responder.") from None
    finally:
        path.unlink(missing_ok=True)
    if result.returncode != 0:
        raise SongError("O serviço de reconhecimento não respondeu. Confira a internet e tente de novo.")
    return parse(result.stdout, source)


def parse(output: str, source: str = "") -> Optional[Song]:
    """Lê a resposta do SongRec (a do Shazam, em JSON)."""
    start = output.find("{")
    try:
        data = json.loads(output[start:]) if start >= 0 else {}
    except ValueError:
        return None
    track = data.get("track") if isinstance(data, dict) else None
    if not track or not data.get("matches", [None]):
        return None
    details = {}
    for section in track.get("sections") or []:
        for item in section.get("metadata") or []:
            details[str(item.get("title", "")).lower()] = str(item.get("text", ""))
    images = track.get("images") or {}
    return Song(
        title=str(track.get("title") or "").strip(),
        artist=str(track.get("subtitle") or "").strip(),
        album=details.get("album", "") or details.get("álbum", ""),
        year=details.get("released", "") or details.get("lançado", ""),
        cover=str(images.get("coverarthq") or images.get("coverart") or ""),
        source=source,
    ) if track.get("title") else None
