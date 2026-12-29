"""
Módulo de Detecção de Palavra de Ativação (o nome do assistente) via openWakeWord.

Opera em segundo plano com baixíssimo consumo de CPU (< 2%), ouvindo fatias
de áudio de 80ms a 16kHz mono. Permite ativação/desativação instantânea
em tempo real ou parada do modo sentinela através de comandos ou teclas.
"""

import fcntl
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional, Tuple


def _wake_lock_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime and os.path.isdir(runtime):
        return Path(runtime) / "kepler-wake.lock"
    return Path(f"/tmp/kepler-wake-{os.getuid()}.lock")


def _try_acquire_wake_lock(owner: str = "kepler") -> Tuple[Optional[int], str]:
    """Trava exclusiva compartilhada com o Konstela para evitar dupla ativação por voz."""
    import stat

    path = _wake_lock_path()
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags, 0o600)
    except OSError:
        return None, "arquivo de trava inválido"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            os.close(fd)
            return None, "arquivo de trava inseguro"
    except OSError:
        os.close(fd)
        return None, "erro ao verificar trava"
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        try:
            holder = os.pread(fd, 128, 0).decode("utf-8", errors="ignore").strip()
        except OSError:
            holder = "outra instância"
        os.close(fd)
        return None, (holder or "outra instância")
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"{owner}:{os.getpid()}\n".encode("utf-8"), 0)
    except OSError:
        pass
    return fd, ""

from rich.text import Text

from config import config
from core.lazy_model import free_memory
from ui import prompt
from ui.render import clear_line, notice, status_line


class WakeWordDetector:
    """
    Controlador do detector ultraleve de Wake Word baseado em openWakeWord (ONNX).
    """

    THRESHOLD: float = 0.68  # Os modelos são calibrados para este limiar no treino
    CHUNK_SIZE: int = 1280    # 80ms a 16000 Hz

    def __init__(self) -> None:
        """Inicializa o modelo ONNX do openWakeWord sob demanda (lazy loading)."""
        self._model: Any = None
        self._model_path: Optional[str] = None
        self._is_enabled: bool = config.WAKEWORD_ENABLED

    @property
    def is_enabled(self) -> bool:
        """Indica se o modo sentinela de Wake Word está ativo."""
        return self._is_enabled

    def enable(self) -> str:
        """Ativa a escuta sentinela de Wake Word."""
        self._is_enabled = True
        config.WAKEWORD_ENABLED = True
        return f"Agora eu espero você dizer '{config.wake_word()[0]}' antes de ouvir."

    def disable(self) -> str:
        """Desativa a escuta de Wake Word, voltando para escuta direta ou texto."""
        self._is_enabled = False
        config.WAKEWORD_ENABLED = False
        self._model = None
        free_memory()
        return "Não espero mais a palavra de ativação."

    def toggle(self) -> str:
        """Alterna o estado do Wake Word entre ligado e desligado."""
        if self._is_enabled:
            return self.disable()
        return self.enable()

    def _ensure_model(self) -> bool:
        """Carrega o modelo do openWakeWord na primeira utilização."""
        path = str(config.wake_word()[1])
        if self._model is not None and self._model_path == path:
            return True

        try:
            # O pacote importa scipy e scikit-learn (mais de 100 MB) só para treinar verificadores, o que não é usado
            sys.modules.setdefault("openwakeword.custom_verifier_model", SimpleNamespace(train_custom_verifier=None))
            from openwakeword.model import Model

            if not os.path.exists(path):
                notice("O detector da palavra de ativação não foi encontrado.", "warn", "·")
                return False

            # Carrega o modelo ONNX para CPU
            self._model, self._model_path = Model(wakeword_model_paths=[path]), path
            return True
        except Exception as e:
            notice(f"Erro ao carregar openWakeWord: {e}", "error", "✗")
            return False

    def wait_for_wake(self) -> Optional[str]:
        """
        Aguarda a palavra de ativação, Enter ou uma mensagem digitada.

        Returns:
            A mensagem digitada, ou None quando é hora de ouvir o microfone.
        """
        if not self._is_enabled or not config.LISTEN_ENABLED or not self._ensure_model():
            return None

        lock_fd, holder = _try_acquire_wake_lock("kepler")
        if lock_fd is None:
            label = "Konstela" if holder.startswith("konstela") else holder
            notice(f"Escuta por palavra pausada: já está ativa em {label}.", "warn", "·")
            return None

        import sounddevice as sd

        try:
            self._model.reset()
        except Exception:
            pass

        status_line(Text(f"  ◌ diga '{config.wake_word()[0]}', ou digite · Enter fala agora", "dim2"), activity="wake", label=config.wake_word()[0])
        try:
            with sd.InputStream(
                samplerate=config.SAMPLE_RATE, channels=1, dtype="int16", blocksize=self.CHUNK_SIZE
            ) as stream:
                while self._is_enabled:
                    typed = prompt.poll()
                    if typed is not None:
                        return typed or None
                    chunk, overflow = stream.read(self.CHUNK_SIZE)
                    if overflow:
                        continue
                    scores = self._model.predict(chunk.flatten())
                    if max(scores.values()) >= self.THRESHOLD:
                        return None
        except Exception as exc:
            notice(f"Detector da palavra de ativação: {exc}", "warn", "·")
        finally:
            try:
                os.close(lock_fd)
            except OSError:
                pass
            clear_line()
        return None


# Instância singleton global do detector
wakeword_detector: WakeWordDetector = WakeWordDetector()
