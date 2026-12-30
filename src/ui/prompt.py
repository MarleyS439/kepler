"""
Interface em tela inteira: a conversa, com rolagem própria, e abaixo dela a barra de digitação fixa, com
autocompletar, histórico persistente, sugestão em cinza e estado da sessão.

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
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, List, Optional

from prompt_toolkit.application import Application
from prompt_toolkit.application.current import get_app
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory, ConditionalAutoSuggest
from prompt_toolkit.buffer import Buffer, CompletionState
from prompt_toolkit.completion import CompleteEvent, ThreadedCompleter, get_common_complete_suffix
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, has_completions, is_done
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent, merge_key_bindings
from prompt_toolkit.key_binding.bindings.auto_suggest import load_auto_suggest_bindings
from prompt_toolkit.keys import Keys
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
from memory.active_context import active_context
from memory.memory import get_history_token_estimate
from ui import events, theme
from ui.completion import AssistantCompleter
from ui.live import screen
from ui.render import activity, mode_name
from ui.theme import console

HISTORY_FILE = BASE_DIR / "input_history"
EXIT = "/exit"
# Pedido de ouvir uma fala, do botão de microfone das interfaces gráficas
LISTEN = "\0ouvir"

# Cliques, arraste e roda do mouse. O movimento sem botão fica de fora: acordaria o processo à toa
_MOUSE_ON, _MOUSE_OFF = "\x1b[?1000h\x1b[?1002h\x1b[?1006h", "\x1b[?1006l\x1b[?1002l\x1b[?1000l"
_MOUSE_RE = re.compile(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
_WHEEL_ROWS = 3

_completer = AssistantCompleter()


class TypedHistory(FileHistory):
    """Histórico das setas, guardado em arquivo, que consegue esquecer o que foi digitado em uma conversa."""

    def forget(self, texts: Iterable[str]) -> None:
        """Apaga do arquivo e da memória todas as ocorrências dos textos."""
        unwanted = set(texts)
        # Cada registro é uma linha "# data" seguida do texto, com "+" no começo de cada linha
        entries = re.split(r"(?m)^(?=# )", Path(self.filename).read_text(encoding="utf-8", errors="replace"))
        kept = [e for e in entries if "\n".join(line[1:] for line in e.split("\n") if line.startswith("+")) not in unwanted]
        replacement = Path(f"{self.filename}.novo")
        with open(os.open(replacement, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            file.write("".join(kept))
        replacement.replace(self.filename)
        self._loaded_strings = [text for text in self._loaded_strings if text not in unwanted]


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
        self._copied = False
        # O que foi digitado na conversa atual
        self._typed: List[str] = []
        # Momento do último Ctrl+C/D na linha vazia, para confirmar duplo toque
        self._exit_pressed: float = 0.0
        self.buffer = self._build_buffer()
        self.app = self._build_app()

    # ---- uso pela thread principal

    def start(self) -> None:
        """Mostra a barra."""
        self._thread = threading.Thread(target=self._run, daemon=True, name="barra")
        self._thread.start()
        self._ready.wait(5)
        # Fora da thread principal o prompt_toolkit só percebe o novo tamanho ao conferir de tempos em tempos
        signal.signal(signal.SIGWINCH, lambda *_: self._call(self.app._on_resize))

    def stop(self) -> None:
        """Remove a barra e devolve o terminal."""
        signal.signal(signal.SIGWINCH, signal.SIG_DFL)
        if self._thread and self._thread.is_alive() and self.app.is_running:
            self._call(lambda: self.app.is_done or self.app.exit())
            self._thread.join(3)
        screen.detach_screen()

    def _call(self, action: Callable[[], object]) -> None:
        """Executa na thread da barra, se ela ainda estiver de pé."""
        try:
            screen._loop.call_soon_threadsafe(lambda: self.app.is_running and action())
        except RuntimeError:
            pass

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
            # O que está sendo autorizado precisa estar à vista
            screen.follow()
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

    def forget_secret(self, secret: str) -> None:
        """Tira do histórico as linhas digitadas que contêm um segredo, como um comando com um token."""
        lines = [typed for typed in self._typed if secret in typed]
        self._typed = [typed for typed in self._typed if secret not in typed]
        self.buffer.history.forget(lines)
        self._call(lambda: self.buffer.reset(self.buffer.document))

    def new_conversation(self, forget: bool) -> None:
        """Começa a contar outra conversa; com forget, o que foi digitado na atual sai do histórico."""
        typed, self._typed = self._typed, []
        if forget:
            self.buffer.history.forget(typed)
            # As setas percorrem uma cópia do histórico, refeita ao reiniciar o campo
            self._call(lambda: self.buffer.reset(self.buffer.document))

    # ---- thread da barra

    def _run(self) -> None:
        async def main() -> None:
            screen.attach(self.app, asyncio.get_running_loop())
            output = self.app.output

            def ready() -> None:
                output.write_raw(_MOUSE_ON)
                self._ready.set()

            try:
                await self.app.run_async(pre_run=ready, handle_sigint=False)
            finally:
                output.write_raw(_MOUSE_OFF)
                output.flush()

        try:
            asyncio.run(main())
        finally:
            self._ready.set()
            # Se a barra cair, quem espera por uma mensagem ou resposta não pode ficar preso
            self._answers.put("")
            self._messages.put(EXIT)

    def _submit(self, buffer: Buffer) -> bool:
        text = buffer.text
        screen.follow()
        if self._asking:
            # Esvaziar antes evita que o "s" entre no histórico
            buffer.reset()
            self._answers.put(text)
        elif text.strip():
            self._typed.append(text)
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
            history=TypedHistory(str(HISTORY_FILE)),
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
        border = "class:frame"

        def edge(char: str) -> Window:
            return Window(char=char, width=1, style=border)

        def if_rows(minimum: int, window: Window) -> ConditionalContainer:
            """Em janelas muito baixas some primeiro o que é acessório; o campo de digitação fica."""
            return ConditionalContainer(window, Condition(lambda: get_app().output.get_size().rows >= minimum))

        body = HSplit([
            Window(screen, always_hide_cursor=True),
            if_rows(12, Window(height=1)),
            ConditionalContainer(VSplit([Window(width=2), menu, Window()]), has_completions & ~is_done),
            Window(FormattedTextControl(self._top_border), height=1, style=border),
            VSplit([edge("│"), Window(width=1), field, Window(width=1), edge("│")]),
            Window(FormattedTextControl(lambda: "╰" + "─" * (self._columns() - 2) + "╯"), height=1, style=border),
            search,
            if_rows(8, Window(FormattedTextControl(self._toolbar), height=1, style="class:toolbar")),
            # Respiro até a borda do terminal
            if_rows(12, Window(height=1)),
        ])
        truecolor = os.environ.get("COLORTERM", "") in ("truecolor", "24bit")
        return Application(
            layout=Layout(body, focused_element=field),
            key_bindings=merge_key_bindings([load_auto_suggest_bindings(), self._bindings()]),
            style=DynamicStyle(self._style),
            color_depth=ColorDepth.DEPTH_24_BIT if truecolor else None,
            full_screen=True,
            erase_when_done=True,
        )

    def _copy_selection(self) -> None:
        """Copia o trecho selecionado com o mouse."""
        text = screen.selected_text()
        if not text:
            screen.select_clear()
            return

        def copy() -> None:
            from skills.registry import registry

            result = str(registry.get("clipboard").execute(action="write", content=text))
            self._call(lambda: done(not result.startswith("Erro")))

        def done(copied: bool) -> None:
            self._copied = copied
            screen.select_clear()
            self.app.invalidate()
            screen._loop.call_later(2, clear_note)

        def clear_note() -> None:
            self._copied = False
            self.app.invalidate()

        threading.Thread(target=copy, daemon=True).start()

    # ---- aparência

    @staticmethod
    def _columns() -> int:
        return get_app().output.get_size().columns

    def _style(self) -> Style:
        # Percorrer a lista de '/theme' com Tab já mostra cada tema
        preview = re.fullmatch(r"/theme\s+(\w+)\s*", self.buffer.text)
        return theme.prompt_style(preview[1] if preview and preview[1] in theme.PALETTES else theme.current_name)

    def _line_prefix(self, line: int, wrap: int) -> StyleAndTextTuples:
        if line or wrap:
            return [("", "  ")]
        return [("class:question", "Autorizar? [s/N] ")] if self._asking else [("class:prompt", "❯ ")]

    def _top_border(self) -> StyleAndTextTuples:
        name = f" {config.ASSISTANT_NAME} "
        note = " ✓ copiado " if self._copied else f" ↓ {screen.below} abaixo · PgDn " if screen.below else ""
        room = self._columns() - 4 - get_cwidth(name) - get_cwidth(note)
        if room < 0:
            note, room = "", self._columns() - 4 - get_cwidth(name)
        return [("", "╭─"), ("class:frame.title", name), ("", "─" * max(0, room)), ("class:toolbar.key", note), ("", "─╮")]

    def _toolbar(self) -> StyleAndTextTuples:
        used = min(100, round(get_history_token_estimate() * 100 / config.NUM_CTX))
        key = "class:toolbar.key"
        left: StyleAndTextTuples = [
            ("class:toolbar.mode", f"  {mode_name()}"),
            ("", f" · {config.model_label()} · {'offline' if config.OFFLINE_MODE else 'online'} · contexto {used}%"),
        ]
        document = active_context.get_active_document()
        if document:
            left.append(("", f" · doc {str(document.get('name', ''))[:24]}"))
        waiting = self._messages.qsize()
        if waiting:
            left.append((key, f" · {waiting} na fila"))
        if self._asking:
            hints = [("Enter", "nega")]
        elif self._busy:
            hints = [("Ctrl+C", "cancela"), *([("Enter", "para a fala")] if config.SPEAK_ENABLED else [])]
        else:
            # Se estiver no primeiro toque de saída, exibe o aviso em vez dos atalhos normais
            exiting = time.monotonic() - self._exit_pressed <= self._EXIT_CONFIRM_SECONDS and self._exit_pressed > 0
            if exiting:
                hints = [("Ctrl+C", "de novo para sair"), ("Ctrl+D", "de novo para sair")]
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
            if not chosen or re.fullmatch(r"/\S+|/(?:theme|model)\s+\S+", buffer.text):
                buffer.validate_and_handle()

        @keys.add("escape", "enter", filter=editing)
        def _(event: KeyPressEvent) -> None:
            """Alt+Enter insere uma quebra de linha."""
            self.buffer.insert_text("\n")

        @keys.add("s-tab", filter=idle & editing & ~has_completions)
        def _(event: KeyPressEvent) -> None:
            """Shift+Tab alterna a modalidade sem perder o que foi digitado."""
            config.set_mode("hibrido" if not config.SPEAK_ENABLED else "texto")

        @keys.add("pageup")
        def _(event: KeyPressEvent) -> None:
            """Volta na conversa; a barra não sai do lugar."""
            screen.scroll_page(-1)

        @keys.add("pagedown")
        def _(event: KeyPressEvent) -> None:
            """Avança na conversa."""
            screen.scroll_page(1)

        @keys.add("c-home")
        def _(event: KeyPressEvent) -> None:
            """Começo da conversa."""
            screen.scroll_to_start()

        @keys.add("c-end")
        def _(event: KeyPressEvent) -> None:
            """Fim da conversa."""
            screen.follow()

        @keys.add(Keys.Vt100MouseEvent)
        def _(event: KeyPressEvent) -> None:
            """Roda: rola a conversa. Arrastar: seleciona e copia."""
            match = _MOUSE_RE.fullmatch(event.data)
            if not match:
                return
            # Os bits 4, 8 e 16 são Shift, Alt e Ctrl
            button, x, y = int(match[1]) & ~28, int(match[2]) - 1, int(match[3]) - 1
            if button in (64, 65):
                screen.scroll(_WHEEL_ROWS if button == 65 else -_WHEEL_ROWS)
            elif button == 32:
                screen.select_to(x, y)
            elif button == 0 and match[4] == "M":
                screen.select_start(x, y)
            elif button == 0:
                self._copy_selection()

        @keys.add("c-t", filter=idle)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+T passa para o próximo tema."""
            names = list(theme.PALETTES)
            theme.set_theme(names[(names.index(theme.current_name) + 1) % len(names)])

        @keys.add("c-o", filter=idle & editing)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+O abre a lista de modelos na própria barra."""
            self.buffer.document = Document("/model ")
            self.buffer.start_completion()

        @keys.add("c-c", filter=editing)
        def _(event: KeyPressEvent) -> None:
            """Ctrl+C nega a pergunta, cancela a resposta, fecha o menu, limpa a linha ou encerra, nesta ordem.
            Na linha vazia e sem resposta em andamento, precisa de dois toques em até 2 s para encerrar."""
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
                self._confirm_exit()

        @keys.add("c-d", filter=editing & Condition(lambda: not self.buffer.text))
        def _(event: KeyPressEvent) -> None:
            """Ctrl+D com a linha vazia encerra; precisa de dois toques em até 2 s para confirmar."""
            if self._asking:
                self._answers.put("")
            else:
                self._confirm_exit()

        return keys

    # Prazo em segundos para o segundo toque de Ctrl+C/D confirmar o encerramento
    _EXIT_CONFIRM_SECONDS = 2.0

    def _confirm_exit(self) -> None:
        """Encerra na segunda vez que Ctrl+C ou Ctrl+D é pressionado na linha vazia dentro do prazo."""
        now = time.monotonic()
        if now - self._exit_pressed <= self._EXIT_CONFIRM_SECONDS:
            self._exit_pressed = 0.0
            self._messages.put(EXIT)
        else:
            self._exit_pressed = now
            # Aviso inline na barra de estado — desaparece sozinho quando o usuário digita
            # ou quando o prazo passa (via refresh da barra)
            self._call(self.app.invalidate)


_bar: Any = None


def clean(text: str) -> str:
    """Remove o '@' de '@~/arquivo', que só serve para chamar o autocompletar."""
    return re.sub(r"(?<!\S)@(?=[\w~./])", "", text).strip()


def start() -> None:
    """Mostra a barra fixa, se houver um terminal interativo."""
    global _bar
    if sys.stdin.isatty() and sys.stdout.isatty():
        _bar = InputBar()
        _bar.start()


def use(bar: Any) -> None:
    """Troca a barra do terminal por outra origem de mensagens, com os mesmos métodos (ver ui/bridge.py)."""
    global _bar
    _bar = bar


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


def consume_suppress_user_echo() -> bool:
    """Evita duplicar a bolha do usuário quando uma troca de fallback reenvia o mesmo pedido."""
    fn = getattr(_bar, "consume_suppress_user_echo", None)
    return bool(fn()) if fn else False


def consume_suppress_abort_notice() -> bool:
    """Suprime o aviso genérico 'Interrompido.' quando a troca de modelo reinicia o pedido."""
    fn = getattr(_bar, "consume_suppress_abort_notice", None)
    return bool(fn()) if fn else False


def consume_drop_aborted_history() -> bool:
    """Remove o turno abortado do histórico para evitar poluição antes de reiniciar no novo modelo."""
    fn = getattr(_bar, "consume_drop_aborted_history", None)
    return bool(fn()) if fn else False


def cancel_listen_requested() -> bool:
    """Indica se o usuário cancelou a gravação atual do microfone sem enviar."""
    fn = getattr(_bar, "consume_cancel_listen", None)
    return bool(fn()) if fn else False


def forget_secret(secret: str) -> None:
    """Esquece as linhas digitadas com um segredo (no histórico das setas e no arquivo). Sem a barra, não há o que esquecer."""
    if _bar and secret:
        _bar.forget_secret(secret)


def new_conversation(forget: bool = False) -> None:
    """Avisa que outra conversa começou; com forget, o que foi digitado na anterior é esquecido."""
    if _bar:
        _bar.new_conversation(forget)


def confirm_code_action(
    label: str,
    detail: str,
    *,
    diff_preview: str = "",
    allow_always: bool = False,
) -> str:
    """Confirmação rica para o Kepler Code: mostra diff colorido e aceita [s]im, [N]ão ou [a]uto-edit."""
    from ui.render import render_diff

    activity.stop()
    if events.active():
        return "allow" if _bar.confirm(label, detail) else "deny"
    console.print()
    console.print(f"  [warn]🛡 Aprovação necessária[/]  [dim2]{label}[/]")
    if detail:
        console.print(f"    {detail}", markup=False)
    if diff_preview:
        render_diff(diff_preview)
    prompt_hint = "  Autorizar? [s/N/a (sempre editar nesta sessão)] " if allow_always else "  Autorizar? [s/N] "
    if _bar:
        console.print(f"    [dim2]{prompt_hint.strip()}[/]")
    try:
        answer = _bar.ask() if _bar else input(prompt_hint)
    except (EOFError, KeyboardInterrupt):
        answer = ""
    norm = answer.strip().lower()
    if allow_always and norm in ("a", "always", "sempre", "auto"):
        if _bar:
            console.print("    [ok]autorizado (auto-edit ativado nesta sessão)[/]")
        return "always"
    if norm in ("s", "sim", "y", "yes"):
        if _bar:
            console.print("    [ok]autorizado[/]")
        return "allow"
    if _bar:
        console.print("    [dim2]negado[/]")
    return "deny"


def confirm(label: str, detail: str, *, level: Optional[int] = None, diff_preview: str = "") -> bool:
    """Pergunta se uma ação está autorizada. Só uma resposta afirmativa digitada autoriza."""
    if events.active():
        try:
            return _bar.confirm(label, detail, level=level, diff_preview=diff_preview)
        except TypeError:
            return _bar.confirm(label, detail)
    return confirm_code_action(label, detail, diff_preview=diff_preview, allow_always=False) in ("allow", "always")
