"""
Ciclo de interação do assistente: recebe a entrada (teclado ou voz), aciona o agente e
apresenta a resposta na tela e, se habilitado, em voz alta.
"""

import re
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from rich.text import Text

from audio.tts import WAVE_STEP, SpeechSession
from config import config
from core.agent import AgentOutput, Reply, agent, is_unsure
from core import feedback, llm
from memory import conversations
from memory.fast_cache import fast_cache
from memory.recall import recall
from ui import prompt
from ui.render import (
    StreamRenderer, activity, assistant_header, bars, clear_line, footer, notice, status_line, tool_line, user_line,
)
from ui.theme import console


_WAVE_WIDTH = 36
# Dois passos da onda por quadro: cerca de 12 quadros por segundo, suave e barato
_WAVE_FRAME = WAVE_STEP * 2


def sanitize_typed(text: str) -> str:
    """Remove sequências ANSI e caracteres de controle de uma linha digitada fora do prompt."""
    text = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z~]", "", text)
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", text).strip()


class TerminalOutput(AgentOutput):
    """Apresenta os eventos do agente no terminal e encaminha o texto para a fala."""

    def __init__(self) -> None:
        self._renderer: Optional[StreamRenderer] = None
        self._args: Dict[str, Any] = {}
        self._note = ""
        self.speech: Optional[SpeechSession] = None
        # Raciocínio em andamento: quando começou e, no terminal, quem o escreve
        self._reasoning_since: Optional[float] = None
        self._reasoner: Optional[StreamRenderer] = None

    def thinking(self, label: str) -> None:
        self._close_text()
        activity.start(label, lambda: "carregando o modelo na RAM" if llm.is_loading() else "")

    def instant(self, source: str) -> None:
        self._note = source

    def reasoning(self, delta: str) -> None:
        from ui import events

        if self._reasoning_since is None:
            self._reasoning_since = time.monotonic()
            if not events.active() and config.SHOW_REASONING:
                activity.stop()
                self._close_text()
                console.print(Text("\n  ▾ Raciocínio  (/thinking hide esconde)", "dim2"))
                self._reasoner = StreamRenderer(base_style="dim2")
        if events.emit("reasoning", delta=delta):
            return
        if self._reasoner:
            self._reasoner.feed(delta)

    def _end_reasoning(self) -> None:
        """O modelo parou de raciocinar: fecha o bloco (na janela, ele recolhe e mostra quanto tempo levou)."""
        from ui import events

        if self._reasoning_since is None:
            return
        seconds = time.monotonic() - self._reasoning_since
        self._reasoning_since = None
        if events.emit("reasoning_end", seconds=round(seconds, 1)):
            return
        if self._reasoner:
            self._reasoner.close()
            self._reasoner = None
            console.print(Text(f"  ▴ raciocinou {seconds:.0f} s", "dim2"))

    def text(self, delta: str) -> None:
        self._end_reasoning()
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
            if prompt.skip_requested():
                self.speech.stop()

    def tool_start(self, name: str, args: Dict[str, Any]) -> None:
        self._end_reasoning()
        self._close_text()
        self._args = args
        from skills import policy

        activity.start(f"Usando {policy.info(name).title or name}")

    def tool_end(self, name: str, result: str, seconds: float) -> None:
        activity.stop()
        tool_line(name, self._args, result, seconds)

    def _close_text(self) -> None:
        if self._renderer:
            self._renderer.close()
            self._renderer = None

    def finish(self, reply: Optional[Reply] = None, ref: str = "") -> None:
        """Encerra o texto, mostra as métricas e aguarda a fala terminar. 'ref' identifica o pedido para a avaliação."""
        self._end_reasoning()
        activity.stop()
        self._close_text()
        if reply and (reply.instant or reply.error):
            footer([], ref)
        elif reply:
            parts: List[str] = [f"{reply.seconds:.1f}s"]
            if reply.thinking_seconds >= 0.5:
                parts.append(f"raciocinou {reply.thinking_seconds:.0f}s")
            if reply.tokens:
                parts.append(f"{reply.tokens} tokens a {reply.tokens_per_second:.0f}/s")
            if reply.truncated:
                parts.append("resposta cortada pelo limite, diga 'continue'")
            elif reply.shortened:
                parts.append("resumida, diga 'continue' para o resto")
            footer(parts, ref, more=reply.truncated or reply.shortened)
        if self.speech:
            self.speech.finish()
            self._show_wave(self.speech)

    def abort(self, *, quiet: bool = False) -> None:
        """Interrompe tudo após Ctrl+C."""
        if self.speech:
            self.speech.stop()
        activity.stop()
        clear_line()
        self._close_text()
        if not quiet:
            notice("Interrompido.", "warn", "·")

    @staticmethod
    def _show_wave(speech: SpeechSession) -> None:
        """Desenha a onda da voz até a fala acabar ou o usuário apertar Enter."""
        if not speech.spoke:
            speech.wait()
            return
        try:
            while speech.active:
                if prompt.skip_requested():
                    speech.stop()
                    break
                line = Text("  ")
                wave = bars(speech.levels(_WAVE_WIDTH))
                line.append(wave[: _WAVE_WIDTH // 3], "dim2")
                line.append(wave[_WAVE_WIDTH // 3:], "accent")
                line.append("  Enter interrompe", "dim2")
                status_line(line, activity="speaking", levels=speech.levels(_WAVE_WIDTH))
                time.sleep(_WAVE_FRAME)
        except KeyboardInterrupt:
            speech.stop()
        finally:
            clear_line()


class PlainOutput(AgentOutput):
    """Só o texto da resposta na saída padrão, para usar com arquivos e outros programas. O resto vai para a saída de erros."""

    def text(self, delta: str) -> None:
        sys.stdout.write(delta)
        sys.stdout.flush()

    def tool_end(self, name: str, result: str, seconds: float) -> None:
        failed = result.startswith(("Erro", "🛡️", "Falha"))
        print(f"[{name}: {'falhou' if failed else 'ok'}, {seconds:.1f}s]", file=sys.stderr)


class Interaction:
    """Operações de alto nível usadas pelo loop principal."""

    # Última fala transcrita, para o registro saber se o pedido veio por voz
    _spoken = ""

    @staticmethod
    def read() -> str:
        """Obtém a próxima mensagem do usuário na modalidade ativa; vazia se não houve entrada."""
        if not config.LISTEN_ENABLED:
            line = prompt.poll(None) or ""
            return Interaction._hear() if line == prompt.LISTEN else Interaction._typed(line)

        if config.WAKEWORD_ENABLED:
            from actions.wakeword import wakeword_detector

            typed = wakeword_detector.wait_for_wake()
            if typed:
                return Interaction._typed(typed)
        return Interaction._hear()

    @staticmethod
    def _hear() -> str:
        """Ouve uma fala pelo microfone; durante a espera também aceita uma mensagem digitada."""
        from audio import microphone

        try:
            heard = microphone.listen()
        except OSError as exc:
            notice(f"{exc}. Mudando para o teclado.".capitalize(), "warn", "·")
            config.set_mode("hibrido")
            return ""
        if heard is None:
            return ""
        if isinstance(heard, str):
            return Interaction._typed(heard)
        text = microphone.transcribe(heard)
        if text:
            Interaction._spoken = text
            user_line(text)
        return text

    @staticmethod
    def _typed(line: str) -> str:
        """Registra na conversa o que foi digitado: a barra se esvazia ao enviar."""
        text = sanitize_typed(line)
        suppress = prompt.consume_suppress_user_echo()
        if text and not suppress:
            user_line(text)
        return text

    @staticmethod
    def ask(text: str) -> str:
        """Responde a um pedido, transmitindo na tela e em voz. Ctrl+C cancela só esta resposta."""
        output = TerminalOutput()
        by_voice, Interaction._spoken = Interaction._spoken == text, ""
        if config.SPEAK_ENABLED:
            config.piper.preload()
        feedback.begin()
        started = time.monotonic()
        asked = datetime.now()
        reply: Optional[Reply] = None
        try:
            if not config.KONSTELA_MODE:
                Interaction._learn_correction(text)
            reply = agent.run(text, output)
            ref = feedback.record(text, reply, by_voice, unsure=is_unsure(reply.text))
            if not reply.error and not config.KONSTELA_MODE:
                Interaction._learn(text, reply, conversations.record(text, reply.text, asked))
            output.finish(reply, ref)
            return reply.text
        except KeyboardInterrupt:
            quiet_abort = prompt.consume_suppress_abort_notice()
            if reply is None and not quiet_abort:
                feedback.record(text, Reply(seconds=time.monotonic() - started), by_voice, interrupted=True)
            output.abort(quiet=quiet_abort)
            return ""

    @staticmethod
    def _learn_correction(text: str) -> None:
        """Com a memória ligada, uma correção ("não, é a 8097") desfaz a resposta anterior na memória e no cache."""
        if not conversations.enabled():
            return
        try:
            corrected = recall.learn_correction(text)
        except Exception:
            return
        if corrected:
            fast_cache.forget(corrected)

    @staticmethod
    def _learn(text: str, reply: Reply, conversation: Optional[str]) -> None:
        """Guarda o pedido na memória pesquisável. Desligar o "guardar conversas" desliga o aprendizado também."""
        if not conversation:
            return
        try:
            recall.learn(text, reply, conversation)
        except Exception:
            pass

    @staticmethod
    def talk(text: str) -> None:
        """Apresenta uma mensagem pronta do assistente."""
        output = TerminalOutput()
        output.text(text)
        output.finish()
