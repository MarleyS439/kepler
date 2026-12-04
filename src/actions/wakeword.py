"""
Módulo de Detecção de Palavra de Ativação (Wake Word: 'Jarvis') via openWakeWord.

Opera em segundo plano com baixíssimo consumo de CPU (< 2%), ouvindo fatias
de áudio de 80ms a 16kHz mono. Permite ativação/desativação instantânea
em tempo real ou parada do modo sentinela através de comandos ou teclas.
"""

import os
import select
import sys
import time
from typing import Any, Optional, Tuple, Union
import numpy as np
from colorama import Fore, Style

from config import config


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
                print(f"{Fore.YELLOW}Aviso: Modelo de wake word Jarvis não encontrado.{Style.RESET_ALL}")
                return False

            # Carrega o modelo ONNX para CPU
            self._model = Model(wakeword_model_paths=[self._model_path])
            return True
        except Exception as e:
            print(f"{Fore.RED}Erro ao carregar openWakeWord: {e}{Style.RESET_ALL}")
            return False

    def wait_for_wake(self) -> Tuple[bool, Optional[str]]:
        """
        Bloqueia em modo sentinela ultraleve aguardando 'Jarvis' ou entrada por teclado.

        Returns:
            Tuple[bool, Optional[str]]:
                - (True, None): 'Jarvis' detectado com sucesso.
                - (False, None): Usuário pressionou [Enter] para falar manualmente.
                - (False, "__TEXT__:<texto>"): Usuário digitou comando ou texto no teclado.
        """
        if not self._is_enabled or not config.LISTEN_ENABLED:
            return False, None

        if not self._ensure_model():
            return False, None

        import sounddevice as sd

        # Reset dos estados internos do modelo
        try:
            self._model.reset()
        except Exception:
            pass

        print(
            f"\n{Fore.LIGHTBLACK_EX}👂 [Sentinela Wake Word] Aguardando {Style.BRIGHT}'Jarvis'{Style.NORMAL}... "
            f"([Enter] p/ falar agora | digite '/wake off' p/ desativar){Style.RESET_ALL}"
        )

        try:
            with sd.InputStream(
                samplerate=config.SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=self.CHUNK_SIZE,
            ) as stream:
                while self._is_enabled:
                    # 1. Verifica se o usuário digitou algo ou pressionou Enter no teclado
                    r, _, _ = select.select([sys.stdin], [], [], 0.01)
                    if r:
                        raw_line = sys.stdin.readline()
                        if raw_line == "":  # EOF (Ctrl+D)
                            return False, "__TEXT__:sair"
                        line = raw_line.strip()
                        if not line:
                            # [Enter] sem texto: acorda para falar manualmente
                            print(f"{Fore.GREEN}✔ Ativação manual via [Enter].{Style.RESET_ALL}")
                            return False, None
                        else:
                            # Comando ou texto digitado
                            return False, f"__TEXT__:{line}"

                    # 2. Lê 1280 amostras do microfone (80ms)
                    chunk, overflow = stream.read(self.CHUNK_SIZE)
                    if overflow:
                        continue

                    flat_chunk = chunk.flatten()
                    predictions = self._model.predict(flat_chunk)

                    # Verifica pontuação de 'jarvis'
                    for model_key, score in predictions.items():
                        if "jarvis" in model_key.lower() and score >= self.THRESHOLD:
                            print(
                                f"\n{Fore.GREEN}⚡ Palavra de ativação detectada! "
                                f"{Fore.LIGHTGREEN_EX}('Jarvis' - Confiança: {int(score * 100)}%){Style.RESET_ALL}"
                            )
                            # Feedback visual de ativação
                            return True, None

        except Exception as e:
            print(f"{Fore.YELLOW}Aviso no detector Wake Word: {e}{Style.RESET_ALL}")
            return False, None

        return False, None


# Instância singleton global do detector
wakeword_detector: WakeWordDetector = WakeWordDetector()
