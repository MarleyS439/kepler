"""
Captura de voz com detecção automática do fim da fala, e transcrição com Faster-Whisper.
"""

import io
import os
import re
import time
import wave
from collections import deque
from typing import Any, Deque, List, Optional, Union

import numpy as np
import requests
from rich.text import Text

from config import config
from core import llm
from skills.document import finder
from ui import prompt
from ui.render import activity, bars, clear_line, notice, status_line

MAX_SECONDS = 30.0
_METER_WIDTH = 24
_GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
_groq_stt_paused_until = 0.0
_GROQ_STT_PAUSE_SECONDS = 60.0

# Frases que o Whisper inventa quando recebe silêncio ou ruído
_HALLUCINATION_RE = re.compile(r"legendas? (?:pela|por)|amara\.org|inscreva-se|obrigad[oa] por assistir", re.IGNORECASE)


def rms(chunk: np.ndarray) -> float:
    """Energia média de um bloco de áudio."""
    return float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))


def listen() -> Optional[Union[str, np.ndarray]]:
    """
    Grava até o usuário terminar de falar.

    Returns:
        Áudio float32 mono para o Whisper; texto, se o usuário digitou; None se não houve fala.

    Raises:
        OSError: Microfone indisponível.
    """
    import sounddevice as sd

    frames: List[np.ndarray] = []

    def callback(indata: np.ndarray, _frames: int, _time: Any, _status: Any) -> None:
        frames.append(indata.copy())

    from audio.tts import play_tone

    # Toca o bip de início antes de abrir a gravação para o som não inflar o ruído base do microfone
    play_tone("start")
    try:
        stream = sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype="int16", blocksize=1024, callback=callback)
        stream.start()
    except Exception as exc:
        raise OSError(f"microfone indisponível ({exc})") from exc

    meter: Deque[int] = deque([0] * _METER_WIDTH, maxlen=_METER_WIDTH)
    has_spoken = False
    silence_start: Optional[float] = None
    started = time.monotonic()
    speech_start_idx = 0
    noise_floor = 250.0
    try:
        # Aguarda estabilizar o hardware/PipeWire e mede o piso com mediana/percentil baixo para ignorar estalos iniciais
        time.sleep(0.25)
        calib = [rms(f) for f in frames[-6:]]
        noise_floor = float(np.percentile(calib, 25)) if calib else 250.0
        calib_idx = max(0, len(frames) - 2)
        threshold = max(200.0, noise_floor * 1.45)

        while time.monotonic() - started < MAX_SECONDS:
            typed = prompt.poll(0.04)
            if prompt.cancel_listen_requested():
                has_spoken = False
                return None
            if typed:
                return typed
            if typed is not None:
                if has_spoken:
                    play_tone("stop")
                    status_line(Text("  ✓ fala capturada", "accent"), activity="working", label="Entendendo sua fala…", levels=[], speaking=False)
                break  # Enter / clique conclui a fala
            if not frames:
                status_line(Text("  ● " + bars(meter) + "  pode falar, ou digite", "dim2"), activity="listening", levels=list(meter), speaking=False)
                continue

            level = rms(frames[-1])
            now = time.monotonic()
            if not has_spoken:
                if level <= threshold:
                    # Acompanha rapidamente a queda do transiente inicial do microfone (ex.: PipeWire/ALSA)
                    if level < noise_floor:
                        noise_floor = 0.65 * noise_floor + 0.35 * level
                    else:
                        noise_floor = 0.96 * noise_floor + 0.04 * level
                    threshold = max(200.0, noise_floor * 1.45)
                meter.append(int(min(7, level / max(threshold, 1.0) * 2.5)))
                if level > threshold:
                    # Enquanto a pessoa fala há tempo de trazer os modelos de volta à RAM
                    if not _can_use_groq_stt():
                        config.whisper.preload()
                    llm.wake()
                    has_spoken, silence_start = True, None
                    speech_start_idx = max(calib_idx, len(frames) - 6)
            else:
                meter.append(int(min(7, level / max(threshold, 1.0) * 2.5)))
                if level > threshold:
                    silence_start = None
                else:
                    silence_start = silence_start or now
                    # Pausa um pouco mais folgada evita cortar frases no meio
                    if now - silence_start >= (0.95 if now - started >= 1.1 else 1.20):
                        play_tone("stop")
                        status_line(Text("  ✓ fala capturada", "accent"), activity="working", label="Entendendo sua fala…", levels=[], speaking=False)
                        break

            line_text = Text("  ● ", "error" if has_spoken else "dim2")
            line_text.append(bars(meter), "accent" if has_spoken else "dim2")
            line_text.append("  ouvindo" if has_spoken else "  pode falar, ou digite", "dim2")
            status_line(line_text, activity="listening", levels=list(meter), speaking=has_spoken)
    finally:
        stream.stop()
        stream.close()
        if not has_spoken:
            clear_line()

    spoken_frames = frames[speech_start_idx:]
    if len(spoken_frames) < 4 or not has_spoken:
        return None
    audio = np.concatenate(spoken_frames).flatten()
    if rms(audio) < max(100.0, noise_floor * 0.85):
        return None
    return audio.astype(np.float32) / 32768.0


def _can_use_groq_stt() -> bool:
    """True quando o modo 'groq' está selecionado, online, com chave configurada e fora de pausa."""
    if config.WHISPER_MODEL_SIZE != "groq" or config.OFFLINE_MODE:
        return False
    if time.monotonic() < _groq_stt_paused_until:
        return False
    try:
        from core import cloud

        return bool(cloud.key("groq"))
    except Exception:
        return False


def _audio_to_wav_bytes(audio: np.ndarray, sample_rate: int) -> bytes:
    pcm = np.clip(audio.flatten(), -1.0, 1.0)
    int16_data = (pcm * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16_data.tobytes())
    return buf.getvalue()


def _transcribe_groq(audio: np.ndarray, prompt_hint: str) -> str:
    """Transcreve via Groq Whisper (whisper-large-v3-turbo). Raises RuntimeError em falha/cota."""
    from core import cloud

    api_key = cloud.key("groq")
    if not api_key:
        raise RuntimeError("sem chave do Groq")
    wav_bytes = _audio_to_wav_bytes(audio, config.SAMPLE_RATE)
    try:
        resp = requests.post(
            _GROQ_STT_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": ("audio.wav", wav_bytes, "audio/wav")},
            data={
                "model": config.GROQ_WHISPER_MODEL,
                "language": config.WHISPER_LANG,
                "prompt": prompt_hint[:240],
                "temperature": "0",
                "response_format": "json",
            },
            timeout=(4, 15),
        )
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"falha de rede no Groq Whisper ({exc.__class__.__name__})") from exc
    if not resp.ok:
        raise RuntimeError(f"Groq Whisper retornou HTTP {resp.status_code}")
    try:
        text = str(resp.json().get("text") or "").strip()
    except ValueError as exc:
        raise RuntimeError("resposta inválida do Groq Whisper") from exc
    return text


def transcribe(audio: np.ndarray) -> str:
    """Converte a fala em texto (Groq Whisper quando selecionado, com fallback automático no local 'small')."""
    global _groq_stt_paused_until
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    names = finder.spoken_names()
    names = f"Downloads, Documentos, {names}. " if names else ""
    browser_hint = "Konstela, Skydive, Google, DuckDuckGo, Bing, Brave, YouTube, Amazon, Mercado Livre, Shopee, " if config.KONSTELA_MODE else ""
    prompt_hint = (
        f"{names}{browser_hint}{config.ASSISTANT_NAME}, Konstela, Lunacy, {config.DISTRO}, Ollama, Python, "
        "PDF, Excel, terminal, script, Konsole, Piper, Markdown, bash, zsh, Linux, RAM, CPU."
    )

    if _can_use_groq_stt():
        activity.start("Entendendo")
        try:
            text = _transcribe_groq(audio, prompt_hint)
            return "" if _HALLUCINATION_RE.search(text) else text
        except RuntimeError as exc:
            _groq_stt_paused_until = time.monotonic() + _GROQ_STT_PAUSE_SECONDS
            notice(f"{exc}. Usando Whisper local ({config.local_whisper_model()}).", "warn", "·")
        finally:
            activity.stop()

    local_model = config.local_whisper_model()
    if config.whisper_needs_download() and not config.OFFLINE_MODE:
        size = {"base": "cerca de 145 MB, ", "small": "cerca de 480 MB, "}.get(local_model, "")
        notice(f"Baixando o modelo de transcrição {local_model} ({size}só desta vez).", "warn", "·")
        activity.start("Baixando")
    else:
        activity.start("Entendendo")
    try:
        segments, _ = config.whisper.get().transcribe(
            audio.flatten(),
            language=config.WHISPER_LANG,
            beam_size=3,
            best_of=1,
            temperature=0.0,
            vad_filter=True,
            without_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=prompt_hint,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        activity.stop()
        notice(f"Erro na transcrição: {exc}", "error", "✗")
        return ""
    finally:
        activity.stop()
    return "" if _HALLUCINATION_RE.search(text) else text
