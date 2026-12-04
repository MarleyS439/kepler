"""
Síntese e reprodução de voz com Piper, frase a frase, enquanto a resposta ainda é gerada.
"""

import os
import queue
import re
import subprocess
import tempfile
import threading
import wave
from typing import List, Optional, Tuple

from actions.speech_normalizer import normalize_for_speech
from config import config

_SENTENCE_RE = re.compile(r"(?:(?<!\d)[.!?]+|[!?]|\n)\s+")
# Na primeira fala vale quebrar também em vírgula ou dois-pontos: o áudio começa antes
_CLAUSE_RE = re.compile(r"(?:(?<!\d)[.!?]+|[!?]|\n|(?<=\w{2})[,;:])\s+")
_MIN_FIRST_CLAUSE = 25


def split_complete_sentences(buffer: str, first: bool = False) -> Tuple[List[str], str]:
    """
    Separa as frases completas de um texto em streaming.

    Args:
        buffer: Texto acumulado.
        first: Se nada foi falado ainda, aceita um trecho menor para começar logo.

    Returns:
        Tuple[List[str], str]: (frases prontas, restante ainda incompleto).
    """
    sentences: List[str] = []
    last_end = 0
    for match in (_CLAUSE_RE if first else _SENTENCE_RE).finditer(buffer):
        chunk = buffer[last_end:match.end()].strip()
        if first and not sentences and chunk[-1:] in ",;:" and len(chunk) < _MIN_FIRST_CLAUSE:
            continue
        if chunk:
            sentences.append(chunk)
        last_end = match.end()
    return sentences, buffer[last_end:]


class SpeechSession:
    """
    Fala uma resposta: uma thread sintetiza as frases e outra as reproduz em ordem.
    Não lê o teclado; quem controla a interface decide quando chamar stop().
    """

    def __init__(self) -> None:
        self._texts: "queue.Queue[Optional[str]]" = queue.Queue()
        self._wavs: "queue.Queue[Optional[str]]" = queue.Queue(maxsize=3)
        self._stopped = threading.Event()
        self._player: Optional[subprocess.Popen] = None
        self._buffer = ""
        self._in_code = False
        self._spoke = False
        self._threads = [
            threading.Thread(target=self._synthesize_loop, daemon=True),
            threading.Thread(target=self._play_loop, daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def feed(self, delta: str) -> None:
        """Recebe texto em streaming e enfileira cada frase assim que ela se completa."""
        if self._stopped.is_set():
            return
        self._buffer += delta
        self._drop_code_blocks()
        sentences, self._buffer = split_complete_sentences(self._buffer, first=not self._spoke)
        for sentence in sentences:
            self._enqueue(sentence)

    def _drop_code_blocks(self) -> None:
        """Código é exibido na tela, mas não é lido em voz alta."""
        while True:
            fence = self._buffer.find("```")
            if fence == -1:
                if self._in_code:
                    self._buffer = self._buffer[-2:]
                return
            before, after = self._buffer[:fence], self._buffer[fence + 3:]
            if self._in_code:
                self._buffer = after
            else:
                self._enqueue(before)
                self._enqueue("O código está na tela.")
                self._buffer = after
            self._in_code = not self._in_code

    def _enqueue(self, text: str) -> None:
        spoken = normalize_for_speech(text).strip()
        if re.search(r"\w", spoken):
            self._spoke = True
            self._texts.put(spoken)

    def finish(self) -> None:
        """Avisa que não haverá mais texto; a reprodução continua até esvaziar a fila."""
        if not self._in_code:
            self._enqueue(self._buffer)
        self._buffer = ""
        self._texts.put(None)

    def stop(self) -> None:
        """Interrompe a fala imediatamente."""
        self._stopped.set()
        self._texts.put(None)
        player = self._player
        if player and player.poll() is None:
            player.terminate()

    @property
    def active(self) -> bool:
        """Indica se ainda há fala sendo sintetizada ou reproduzida."""
        return any(thread.is_alive() for thread in self._threads)

    @property
    def spoke(self) -> bool:
        """Indica se algo foi enviado para a fala."""
        return self._spoke

    def wait(self, timeout: Optional[float] = None) -> None:
        """Aguarda o fim da reprodução."""
        for thread in self._threads:
            thread.join(timeout)

    def _synthesize_loop(self) -> None:
        while not self._stopped.is_set():
            text = self._texts.get()
            if text is None:
                break
            fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-")
            os.close(fd)
            try:
                synthesize(text, path)
            except Exception:
                _remove(path)
                continue
            self._put_wav(path)
        self._put_wav(None)

    def _put_wav(self, path: Optional[str]) -> None:
        while True:
            try:
                self._wavs.put(path, timeout=0.2)
                return
            except queue.Full:
                if self._stopped.is_set() and path is not None:
                    _remove(path)
                    return

    def _play_loop(self) -> None:
        while True:
            path = self._wavs.get()
            if path is None:
                return
            try:
                if not self._stopped.is_set():
                    self._player = subprocess.Popen(
                        [config.AUDIO_PLAYER, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
                    if self._stopped.is_set():
                        self._player.terminate()
                    self._player.wait()
            except OSError:
                self._stopped.set()
            finally:
                _remove(path)


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def synthesize(text: str, out_path: str) -> None:
    """Gera um WAV com o Piper carregado em memória, ou pelo binário se a biblioteca falhar."""
    voice = config.get_piper_voice()
    if voice is not None:
        from piper.config import SynthesisConfig

        with wave.open(out_path, "wb") as wav:
            voice.synthesize_wav(
                text, wav, syn_config=SynthesisConfig(length_scale=0.95, noise_scale=0.667, noise_w_scale=0.8)
            )
        return
    subprocess.run(
        [config.PIPER_BIN, "--model", config.PIPER_VOICE, "--output_file", out_path, "--length-scale", "0.95"],
        input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )


class Spectrum:
    """Lê os níveis de áudio do CAVA em modo raw para desenhar a onda da voz."""

    def __init__(self) -> None:
        self.levels: List[int] = []
        self._proc: Optional[subprocess.Popen] = None
        try:
            self._proc = subprocess.Popen(
                [config.CAVA_BIN, "-p", str(config.BASE_DIR / "cava_voice.conf")],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True,
            )
        except OSError:
            return
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            levels = [int(v) for v in line.strip().split(";") if v.isdigit()]
            if levels:
                self.levels = levels

    def close(self) -> None:
        """Encerra o processo do CAVA."""
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
