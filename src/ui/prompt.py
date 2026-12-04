"""
Barra de digitação fixa na parte de baixo do terminal, com autocompletar, histórico persistente,
sugestão em cinza e estado da sessão.

A barra roda em uma thread própria e continua utilizável enquanto o assistente responde: mensagens
enviadas nesse meio-tempo entram em uma fila. Sem terminal interativo, a leitura é feita da entrada padrão.
"""

import asyncio
import os
import queue
import re
import select
import signal
import sys
import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory, ConditionalAutoSuggest
from prompt_toolkit.buffer import Buffer, CompletionState
from prompt_toolkit.completion import CompleteEvent, ThreadedCompleter, get_common_complete_suffix
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, has_completions, is_done
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent, merge_key_bindings
from prompt_toolkit.key_binding.bindings.auto_suggest import load_auto_suggest_bindings
from prompt_toolkit.layout import (
    BufferControl, ConditionalContainer, Dimension, FormattedTextControl, HSplit, Layout, ScrollbarMargin, VSplit, Window,
)
from prompt_toolkit.layout.menus import CompletionsMenuControl
from prompt_toolkit.layout.processors import AppendAutoSuggestion, HighlightIncrementalSearchProcessor
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import DynamicStyle, Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import SearchToolbar

from config import config
from config.paths import BASE_DIR
from core import llm
from memory.memory import get_history_token_estimate
from ui import theme
from ui.completion import JarvisCompleter
from ui.live import screen
from ui.render import activity, mode_name
from ui.theme import console

HISTORY_FILE = BASE_DIR / "input_history"
EXIT = "/sair"

_completer = JarvisCompleter()


class InputBar:
    """Barra fixa: aplicação prompt_toolkit em segundo plano e a fila de mensagens digitadas."""

    def __init__(self) -> None:
        self._messages: "queue.Queue[str]" = queue.Queue()
        self._answers: "queue.Queue[str]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._skip = threading.Event()
        self._asking = False
        self._draft = Document()
        self._busy = False
        self.buffer = self._build_buffer()
        self.app = self._build_app()

    # ---- uso pela thread principal

    def start(self) -> None:
        """Mostra a barra."""
        self._thread = threading.Thread(target=self._run, daemon=True, name="barra")
        self._thread.start()
        self._ready.wait(5)

    def stop(self) -> None:
        """Remove a barra e devolve o terminal."""
        if self._thread and self._thread.is_alive() and self.app.is_running:
            screen._loop.call_soon_threadsafe(lambda: self.app.is_done or self.app.exit())
            self._thread.join(3)
        screen.detach_screen()

    def get(self, timeout: Optional[float]) -> Optional[str]:
        """Próxima mensagem (vazia se só apertaram Enter), ou None se o prazo acabar."""
        try:
            return self._messages.get(timeout=timeout) if timeout != 0 else self._messages.get_nowait()
        except queue.Empty:
            return None

    @contextmanager
    def working(self) -> Iterator[None]:
        """Marca o período em que Ctrl+C cancela a resposta e Enter interrompe a fala."""
        self._skip.clear()
        self._busy = True
        try:
            yield
        finally:
            self._busy = False
            screen.refresh()

    def skip_requested(self) -> bool:
        """Indica se o usuário quer passar adiante: apertou Enter ou já mandou outra mensagem."""
        if self._skip.is_set():
            self._skip.clear()
            return True
        return not self._messages.empty()

    def ask(self) -> str:
        """Usa a barra para responder a uma pergunta, guardando o que estava sendo digitado."""

        def begin() -> None:
            self._draft = self.buffer.document
            self.buffer.reset()
            self._asking = True
            self.app.invalidate()

        def end() -> None:
            self._asking = False
            self.buffer.reset(self._draft)
            self.app.invalidate()

        while not self._answers.empty():
            self._answers.get_nowait()
        screen._loop.call_soon_threadsafe(begin)
        try:
            return self._answers.get()
        finally:
            screen._loop.call_soon_threadsafe(end)

    # ---- thread da barra

    def _run(self) -> None:
        async def main() -> None:
            screen.attach(self.app, asyncio.get_running_loop())
            await self.app.run_async(pre_run=self._ready.set, handle_sigint=False)

        try:
            asyncio.run(main())
        finally:
            self._ready.set()
            # Se a barra cair, quem espera por uma mensagem ou resposta não pode ficar preso
            self._answers.put("")
            self._messages.put(EXIT)

    def _submit(self, buffer: Buffer) -> bool:
        text = buffer.text
        if self._asking:
            # Esvaziar antes evita que o "s" entre no histórico
            buffer.reset()
            self._answers.put(text)
        elif text.strip():
            self._messages.put(clean(text))
        elif self._busy:
            self._skip.set()
        else:
            self._messages.put("")
        return False

    def _build_buffer(self) -> Buffer:
        # O histórico pode conter dados pessoais: só o próprio usuário pode ler
        os.close(os.open(HISTORY_FILE, os.O_CREAT | os.O_APPEND, 0o600))
        idle = Condition(lambda: not self._asking)
        return Buffer(
            history=FileHistory(str(HISTORY_FILE)),
            auto_suggest=ConditionalAutoSuggest(AutoSuggestFromHistory(), idle),
            completer=ThreadedCompleter(_completer),
            complete_while_typing=Condition(
                lambda: not self._asking and bool(re.match(r"/|.*(?:^|\s)@", self.buffer.text))
            ),
            accept_handler=self._submit,
            multiline=False,
            on_text_changed=lambda _: llm.wake(),
        )

    def _build_app(self) -> Application:
        search = SearchToolbar()
        field = Window(
            BufferControl(
                self.buffer,
                input_processors=[HighlightIncrementalSearchProcessor(), AppendAutoSuggestion()],
                search_buffer_control=search.control,
            ),
            height=Dimension(min=1, max=8), dont_extend_height=True, wrap_lines=True, get_line_prefix=self._line_prefix,
        )
        menu = Window(
            CompletionsMenuControl(), height=Dimension(min=1, max=10), dont_extend_height=True, dont_extend_width=True,
            right_margins=[ScrollbarMargin(display_arrows=False)], style="class:completion-menu",
        )
        live = Window(FormattedTextControl(self._live_text), dont_extend_height=True, wrap_lines=True)
        border = "class:frame"

        def edge(char: str) -> Window:
            return Window(char=char, width=1, style=border)

        body = HSplit([
            ConditionalContainer(live, Condition(lambda: bool(screen.partial or screen.status))),
            # Ocupa a sobra, para a barra ficar sempre na mesma posição
            Window(height=Dimension(min=1, preferred=1)),
            ConditionalContainer(VSplit([Window(width=2), menu, Window()]), has_completions & ~is_done),
            Window(FormattedTextControl(self._top_border), height=1, style=border),
            VSplit([edge("│"), Window(width=1), field, Window(width=1), edge("│")]),
            Window(FormattedTextControl(lambda: "╰" + "─" * (self._columns() - 2) + "╯"), height=1, style=border),
            search,
            Window(FormattedTextControl(self._toolbar), height=1, style="class:toolbar"),
            # Respiro até a borda do terminal
            Window(height=1),
        ])
        truecolor = os.environ.get("COLORTERM", "") in ("truecolor", "24bit")
        return Application(
            layout=Layout(body, focused_element=field),
            key_bindings=merge_key_bindings([load_auto_suggest_bindings(), self._bindings()]),
            style=DynamicStyle(self._style),
            color_depth=ColorDepth.DEPTH_24_BIT if truecolor else None,
            erase_when_done=True,
        )

    # ---- aparência

    @staticmethod
    def _columns() -> int:
        return get_app().output.get_size().columns

    def _style(self) -> Style:
        # Percorrer a lista de '/tema' com Tab já mostra cada tema
        preview = re.fullmatch(r"/(?:tema|theme)\s+(\w+)\s*", self.buffer.text)
        return theme.prompt_style(preview[1] if preview and preview[1] in theme.PALETTES else theme.current_name)

    @staticmethod
    def _live_text() -> StyleAndTextTuples:
        return to_formatted_text(ANSI("\n".join(part for part in (screen.partial, screen.status) if part)))

    def _line_prefix(self, line: int, wrap: int) -> StyleAndTextTuples:
        if line or wrap:
            return [("", "  ")]
        return [("class:question", "Autorizar? [s/N] ")] if self._asking else [("class:prompt", "❯ ")]

    def _top_border(self) -> StyleAndTextTuples:
        name = f" {config.ASSISTANT_NAME} "
        return [("", "╭─"), ("class:frame.title", name), ("", "─" * max(0, self._columns() - 3 - get_cwidth(name)) + "╮")]

    def _toolbar(self) -> StyleAndTextTuples:
        used = min(100, round(get_history_token_estimate() * 100 / config.NUM_CTX))
        key = "class:toolbar.key"
        left: StyleAndTextTuples = [
            ("class:toolbar.mode", f"  {mode_name()}"),
            ("", f" · {config.OLLAMA_MODEL} · {'offline' if config.OFFLINE_MODE else 'online'} · contexto {used}%"),
        ]
        if config.GEMINI_MODE != "off" and not config.OFFLINE_MODE:
            left.append(("", f" · gemini {config.GEMINI_MODE}"))
        waiting = self._messages.qsize()
        if waiting:
            left.append((key, f" · {waiting} na fila"))
        if self._asking:
            hints = [("Enter", "nega")]
        elif self._busy:
            hints = [("Ctrl+C", "cancela"), *([("Enter", "para a fala")] if config.SPEAK_ENABLED else [])]
        else:
            hints = [("/", "comandos"), ("Tab", "completa"), ("Ctrl+O", "modelo"), ("Shift+Tab", "modo"), ("Ctrl+T", "tema")]
        # Em terminais estreitos entram só as dicas que couberem
        room = self._columns() - sum(get_cwidth(text) for _, text, *_ in left) - 2
        right: StyleAndTextTuples = []
        for name, action in hints:
            room -= get_cwidth(f"{name} {action}  ")
            if room < 0:
                break
            right += [(key, name), ("", f" {action}  ")]
        return left + [("", " " * (2 + max(0, room)))] + right if room >= 0 else left + [("", "  ")] + right

    # ---- teclado

    def _bindings(self) -> KeyBindings:
        keys = KeyBindings()
        idle = Condition(lambda: not self._asking)
        editing = Condition(lambda: get_app().layout.has_focus(self.buffer))

        @keys.add("tab", filter=idle & editing)
        def _(event: KeyPressEvent) -> None:
            """
            Avança no menu; com uma única opção, completa direto.
            As opções são calculadas aqui, e não por start_completion(), porque ele ignora o Tab
            enquanto a busca disparada pela digitação ainda não terminou.
            """
            buffer = self.buffer
            if buffer.complete_state and buffer.complete_state.current_completion:
                buffer.complete_next()
                return
            request = CompleteEvent(completion_requested=True)
            options = list(_completer.get_completions(buffer.document, request))
            if len(options) == 1:
                buffer.apply_completion(options[0])
            elif options:
                common = get_common_complete_suffix(buffer.document, options)
                if common:
                    buffer.insert_text(common)
                    options = list(_completer.get_completions(buffer.document, request))
                buffer.complete_state = CompletionState(buffer.document, options)
                if not common:
                    buffer.complete_next()

        @keys.add("enter", filter=editing)
        def _(event: KeyPressEvent) -> None:
            """Envia. Com um item do menu destacado, aceita o item; comandos completos já são executados."""
            buffer = self.buffer
            chosen = buffer.complete_state and buffer.complete_state.current_completion
            buffer.complete_state = None
            if not chosen or re.fullmatch(r"/\S+|/(?:tema|theme|modelo|model)\s+\S+", buffer.text):
                buffer.validate_and_handle()

        @keys.add("escape", "enter", filter=editing)
        def _(event: KeyPressEvent) -> None:
            """Alt+Enter insere uma quebra de linha."""
            self.buffer.insert_text("\n")

        @keys.add("s-tab", filter=idle & editing & ~has_completions)
        def _(event: KeyPressEvent) -> None:
            """Shift+Tab alterna a modalidade sem perder o que foi digitado."""
            config.set_mode("hibrido" if not config.SPEAK_ENABLED else "texto")

        @keys.add("c-t", filter=idle)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+T passa para o próximo tema."""
            names = list(theme.PALETTES)
            theme.set_theme(names[(names.index(theme.current_name) + 1) % len(names)])

        @keys.add("c-o", filter=idle & editing)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+O abre a lista de modelos na própria barra."""
            self.buffer.document = Document("/modelo ")
            self.buffer.start_completion()

        @keys.add("c-c", filter=editing)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+C nega a pergunta, cancela a resposta, fecha o menu, limpa a linha ou encerra, nesta ordem."""
            buffer = self.buffer
            if self._asking:
                buffer.reset()
                self._answers.put("")
            elif self._busy:
                # Só um sinal na própria thread principal interrompe uma leitura de rede em andamento
                signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
            elif buffer.complete_state and not buffer.text:
                buffer.cancel_completion()
            elif buffer.text:
                buffer.reset()
            else:
                self._messages.put(EXIT)

        @keys.add("c-d", filter=editing & Condition(lambda: not self.buffer.text))
        def _(event: KeyPressEvent) -> None:
            """Ctrl+D com a linha vazia encerra."""
            if self._asking:
                self._answers.put("")
            else:
                self._messages.put(EXIT)

        return keys


_bar: Optional[InputBar] = None


def clean(text: str) -> str:
    """Remove o '@' de '@~/arquivo', que só serve para chamar o autocompletar."""
    return re.sub(r"(?<!\S)@(?=[\w~./])", "", text).strip()


def start() -> None:
    """Mostra a barra fixa, se houver um terminal interativo."""
    global _bar
    if sys.stdin.isatty() and sys.stdout.isatty():
        _bar = InputBar()
        _bar.start()


def is_active() -> bool:
    """Indica se a barra fixa está na tela."""
    return _bar is not None


def stop() -> None:
    """Remove a barra."""
    global _bar
    if _bar:
        _bar.stop()
        _bar = None


@contextmanager
def working() -> Iterator[None]:
    """Período em que o assistente está ocupado com um pedido."""
    if _bar:
        with _bar.working():
            yield
    else:
        yield


def poll(timeout: Optional[float] = 0) -> Optional[str]:
    """
    Consulta o teclado.

    Args:
        timeout: Espera máxima em segundos; 0 não espera e None espera indefinidamente.

    Returns:
        A mensagem enviada, vazia se só apertaram Enter, ou None se não houve nada.
    """
    if _bar:
        return _bar.get(timeout)
    if not select.select([sys.stdin], [], [], timeout)[0]:
        return None
    line = sys.stdin.readline()
    return clean(line) if line else EXIT


def skip_requested() -> bool:
    """Indica, sem esperar, se o usuário quer interromper a fala."""
    if _bar:
        return _bar.skip_requested()
    return sys.stdin.isatty() and poll() is not None


def confirm(label: str, detail: str) -> bool:
    """Pergunta se uma ação está autorizada. Só uma resposta afirmativa digitada autoriza."""
    activity.stop()
    console.print()
    console.print(f"  [warn]⚠ Autorização necessária[/]  [dim2]{label}[/]")
    console.print(f"    {detail}", markup=False)
    try:
        answer = _bar.ask() if _bar else input("  Autorizar? [s/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    allowed = answer.strip().lower() in ("s", "sim", "y", "yes")
    if _bar:
        console.print("    [ok]autorizado[/]" if allowed else "    [dim2]negado[/]")
    return allowed
