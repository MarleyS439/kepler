"""
Módulo de Detecção de Palavra de Ativação (Wake Word: 'Jarvis') via openWakeWord.

Opera em segundo plano com baixíssimo consumo de CPU (< 2%), ouvindo fatias
de áudio de 80ms a 16kHz mono. Permite ativação/desativação instantânea
em tempo real ou parada do modo sentinela através de comandos ou teclas.
"""

import os
import sys
from types import SimpleNamespace
from typing import Any, Optional

from rich.text import Text

from config import config
from core.lazy_model import free_memory
from ui import prompt
from ui.render import clear_line, notice, status_line


class WakeWordDetector:
    """
    Controlador do detector ultraleve de Wake Word baseado em openWakeWord (ONNX).
    """

    THRESHOLD: float = 0.68  # Limiar de confiança calibrado para ativação do "Jarvis"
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
        return "Modo Wake Word ativado! Diga 'Jarvis' para acordar o assistente."

    def disable(self) -> str:
        """Desativa a escuta de Wake Word, voltando para escuta direta ou texto."""
        self._is_enabled = False
        config.WAKEWORD_ENABLED = False
        self._model = None
        free_memory()
        return "Modo Wake Word desativado! O assistente não ouvirá mais 'Jarvis'."

    def toggle(self) -> str:
        """Alterna o estado do Wake Word entre ligado e desligado."""
        if self._is_enabled:
            return self.disable()
        return self.enable()

    def _ensure_model(self) -> bool:
        """Carrega o modelo do openWakeWord na primeira utilização."""
        if self._model is not None:
            return True

        try:
            # O pacote importa scipy e scikit-learn (mais de 100 MB) só para treinar verificadores, o que não é usado
            sys.modules.setdefault("openwakeword.custom_verifier_model", SimpleNamespace(train_custom_verifier=None))
            import openwakeword
            from openwakeword.model import Model

            # Prioriza o modelo dedicado 'jarvis.onnx' (calibrado para a palavra única "Jarvis")
            custom_jarvis = os.path.join(os.path.dirname(__file__), "models", "jarvis.onnx")
            pkg_dir = os.path.dirname(openwakeword.__file__)
            fallback_jarvis = os.path.join(pkg_dir, "resources", "models", "hey_jarvis_v0.1.onnx")

            if os.path.exists(custom_jarvis):
                self._model_path = custom_jarvis
            elif os.path.exists(fallback_jarvis):
                self._model_path = fallback_jarvis
            else:
                notice("Modelo de wake word Jarvis não encontrado.", "warn", "·")
                return False

            # Carrega o modelo ONNX para CPU
            self._model = Model(wakeword_model_paths=[self._model_path])
            return True
        except Exception as e:
            notice(f"Erro ao carregar openWakeWord: {e}", "error", "✗")
            return False

    def wait_for_wake(self) -> Optional[str]:
        """
        Aguarda 'Jarvis', Enter ou uma mensagem digitada.

        Returns:
            A mensagem digitada, ou None quando é hora de ouvir o microfone.
        """
        if not self._is_enabled or not config.LISTEN_ENABLED or not self._ensure_model():
            return None

        import sounddevice as sd

        try:
            self._model.reset()
        except Exception:
            pass

        status_line(Text("  ◌ diga 'Jarvis', ou digite · Enter fala agora", "dim2"))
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
                    if any("jarvis" in key.lower() and score >= self.THRESHOLD for key, score in scores.items()):
                        return None
        except Exception as exc:
            notice(f"Detector da palavra de ativação: {exc}", "warn", "·")
        finally:
            clear_line()
        return None


# Instância singleton global do detector
wakeword_detector: WakeWordDetector = WakeWordDetector()
