"""
Ciclo de interação do assistente: recebe a entrada (teclado ou voz), aciona o agente e
apresenta a resposta na tela e, se habilitado, em voz alta.
"""

import re
import select
import sys
import time
from typing import Any, Dict, List, Optional

from rich.text import Text

from audio.tts import SpeechSession, Spectrum
from config import config
from core.agent import AgentOutput, Reply, agent
from ui import prompt
from ui.render import (
    StreamRenderer, activity, assistant_header, bars, clear_line, footer, notice, status_line, tool_line, user_line,
)
from ui.theme import console


def sanitize_typed(text: str) -> str:
    """Remove sequências ANSI e caracteres de controle de uma linha digitada fora do prompt."""
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z~]", "", text)
    return re.sub(r"[\x00-\x1f\x7f]", "", text).strip()


def _enter_pressed() -> bool:
    """Verifica, sem bloquear, se o usuário apertou Enter."""
    if not sys.stdin.isatty() or not select.select([sys.stdin], [], [], 0)[0]:
        return False
    sys.stdin.readline()
    return True


class TerminalOutput(AgentOutput):
    """Apresenta os eventos do agente no terminal e encaminha o texto para a fala."""

    def __init__(self) -> None:
        self._renderer: Optional[StreamRenderer] = None
        self._args: Dict[str, Any] = {}
        self._note = ""
        self.speech: Optional[SpeechSession] = None

    def thinking(self, label: str) -> None:
        self._close_text()
        activity.start(label)

    def instant(self, source: str) -> None:
        self._note = source

    def text(self, delta: str) -> None:
        if self._renderer is None:
            activity.stop()
            assistant_header(self._note)
            self._renderer = StreamRenderer()
            delta = delta.lstrip("\n")
        self._renderer.feed(delta)
        if config.SPEAK_ENABLED:
            if self.speech is None:
                self.speech = SpeechSession()
            self.speech.feed(delta)
            if _enter_pressed():
                self.speech.stop()

    def tool_start(self, name: str, args: Dict[str, Any]) -> None:
        self._close_text()
        self._args = args
        activity.start(f"Usando {name}")

    def tool_end(self, name: str, result: str, seconds: float) -> None:
        activity.stop()
        tool_line(name, self._args, result, seconds)

    def _close_text(self) -> None:
        if self._renderer:
            self._renderer.close()
            self._renderer = None

    def finish(self, reply: Optional[Reply] = None) -> None:
        """Encerra o texto, mostra as métricas e aguarda a fala terminar."""
        activity.stop()
        self._close_text()
        if reply and not reply.instant and not reply.error:
            parts: List[str] = [f"{reply.seconds:.1f}s"]
            if reply.tokens:
                parts.append(f"{reply.tokens} tokens a {reply.tokens_per_second:.0f}/s")
            if reply.truncated:
                parts.append("resposta cortada pelo limite, diga 'continue'")
            footer(parts)
        if self.speech:
            self.speech.finish()
            self._show_wave(self.speech)

    def abort(self) -> None:
        """Interrompe tudo após Ctrl+C."""
        if self.speech:
            self.speech.stop()
        activity.stop()
        self._close_text()
        notice("Interrompido.", "warn", "·")

    @staticmethod
    def _show_wave(speech: SpeechSession) -> None:
        """Desenha a onda da voz até a fala acabar ou o usuário apertar Enter."""
        if not speech.spoke:
            speech.wait()
            return
        spectrum = Spectrum() if console.is_terminal else None
        try:
            while speech.active:
                if _enter_pressed():
                    speech.stop()
                    break
                if spectrum:
                    line = Text("  ")
                    line.append(bars(spectrum.levels) or "falando", "accent")
                    line.append("  Enter interrompe", "dim2")
                    status_line(line)
                time.sleep(0.04)
        except KeyboardInterrupt:
            speech.stop()
        finally:
            if spectrum:
                spectrum.close()
            clear_line()


class Interaction:
    """Operações de alto nível usadas pelo loop principal."""

    @staticmethod
    def read() -> str:
        """Obtém a próxima mensagem do usuário na modalidade ativa; vazia se não houve entrada."""
        if not config.LISTEN_ENABLED:
            return prompt.read_line()

        if config.WAKEWORD_ENABLED:
            from actions.wakeword import wakeword_detector

            _, typed = wakeword_detector.wait_for_wake()
            if typed:
                return Interaction._typed(typed.removeprefix("__TEXT__:"))

        from audio import microphone

        try:
            heard = microphone.listen()
        except OSError as exc:
            notice(f"{exc}. Mudando para o teclado.".capitalize(), "warn", "·")
            config.set_mode("hibrido")
            return prompt.read_line()
        if heard is None:
            return ""
        if isinstance(heard, str):
            return Interaction._typed(heard)
        text = microphone.transcribe(heard)
        if text:
            user_line(text)
        return text

    @staticmethod
    def _typed(line: str) -> str:
        """No modo voz, '/' sozinho abre o prompt com o menu de comandos."""
        line = sanitize_typed(line)
        return prompt.read_line(default="/") if line == "/" else line

    @staticmethod
    def ask(text: str) -> str:
        """Responde a um pedido, transmitindo na tela e em voz. Ctrl+C cancela só esta resposta."""
        output = TerminalOutput()
        try:
            reply = agent.run(text, output)
            output.finish(reply)
            return reply.text
        except KeyboardInterrupt:
            output.abort()
            return ""

    @staticmethod
    def talk(text: str) -> None:
        """Apresenta uma mensagem pronta do assistente."""
        output = TerminalOutput()
        output.text(text)
        output.finish()
