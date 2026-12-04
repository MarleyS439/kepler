"""
Conversa em tela inteira, acima da barra de digitação.

Substitui sys.stdout: o que o assistente imprime vira linhas desta tela, que tem rolagem própria. Assim a
barra nunca sai do lugar, nem quando o usuário volta para reler algo. Ao encerrar, a conversa é devolvida
ao histórico do terminal.
"""

import io
import os
import re
import sys
import threading
from collections import deque
from functools import lru_cache
from typing import Any, Deque, List, NamedTuple, Optional, Tuple

from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.layout.controls import UIContent, UIControl
from prompt_toolkit.utils import get_cwidth

from ui import events

# Só cores passam: outras sequências, vindas de páginas ou arquivos, não podem comandar o terminal
_CONTROL_RE = re.compile(
    r"\x1b\[[0-9;?]*[@-ln-~]|\x1b\].*?(?:\x07|\x1b\\)|\x1b(?!\[[0-9;]*m)|[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f]"
)
# Agrupa escritas próximas em um único redesenho
_REFRESH_SECONDS = 0.05
# Linhas de tela guardadas para rolagem
_MAX_ROWS = 4000

Fragments = List[Tuple[str, str]]
Position = Tuple[int, int]


class Row(NamedTuple):
    """Uma linha da tela."""

    fragments: Fragments
    # Continua a linha anterior, que não coube na largura
    continued: bool = False


def _split(fragments: Fragments, columns: int) -> "Tuple[Fragments, Fragments]":
    """Divide uma linha na coluna indicada, sem cortar caracteres largos ao meio."""
    used = 0
    for i, (style, text) in enumerate(fragments):
        width = get_cwidth(text)
        if used + width <= columns:
            used += width
            continue
        cut = 0
        while used + get_cwidth(text[cut]) <= columns:
            used += get_cwidth(text[cut])
            cut += 1
        left = fragments[:i] + ([(style, text[:cut])] if cut else [])
        return left, [(style, text[cut:])] + fragments[i + 1:]
    return fragments, []


@lru_cache(maxsize=8)
def _layout(line: str, columns: int) -> Tuple[Row, ...]:
    """Converte uma linha com cores ANSI em linhas de tela."""
    rest: Fragments = []
    for style, char, *_ in to_formatted_text(ANSI(line)):
        if rest and rest[-1][0] == style:
            rest[-1] = (style, rest[-1][1] + char)
        else:
            rest.append((style, char))
    rows: List[Row] = []
    while rest or not rows:
        fragments, rest = _split(rest, max(2, columns))
        rows.append(Row(fragments, bool(rows)))
    return tuple(rows)


class LiveScreen(io.TextIOBase, UIControl):
    """
    Arquivo de texto, que qualquer thread pode usar, e área rolável que mostra o que foi escrito.
    A rolagem e a seleção pertencem à thread da barra.
    """

    encoding = "utf-8"

    def __init__(self) -> None:
        self._app: Optional[Application] = None
        self._loop: Any = None
        self._original: Any = None
        self._stderr = -1
        self._lock = threading.Lock()
        self._buffer = ""
        self._cleared = False
        self._scheduled = False
        self._partial = ""
        self._status = ""
        self._lines: Deque[str] = deque(maxlen=_MAX_ROWS)
        self._rows: List[Row] = []
        self._columns = 80
        self._height = 1
        # Primeira linha visível, ou None para acompanhar o fim da conversa
        self._top: Optional[int] = None
        self._anchor: Optional[Position] = None
        self._head: Position = (0, 0)

    @property
    def active(self) -> bool:
        """Indica se a barra está na tela."""
        return self._app is not None

    # ---- ciclo de vida

    def attach(self, app: Application, loop: Any) -> None:
        """Passa a mostrar na aplicação informada tudo o que for impresso."""
        self._app, self._loop = app, loop
        self._original = (sys.stdout, sys.stderr)
        sys.stdout = sys.stderr = self  # type: ignore[assignment]
        # Avisos de bibliotecas nativas (áudio, por exemplo) escreveriam por cima da tela
        self._stderr = os.dup(2)
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, 2)
        os.close(null)

    def detach_screen(self) -> None:
        """Devolve a saída ao terminal, com a conversa, para ela continuar no histórico dele."""
        if not self._original:
            return
        sys.stdout, sys.stderr = self._original
        self._app = self._original = None
        os.dup2(self._stderr, 2)
        os.close(self._stderr)
        self._store()
        pending = [self._partial] if self._partial else []
        sys.stdout.write("".join(f"{line}\n" for line in [*self._lines, *pending]))
        sys.stdout.flush()
        self._lines.clear()
        self._rows.clear()
        self._partial = self._status = ""

    # ---- escrita, por qualquer thread

    def isatty(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        return sys.__stdout__.fileno()

    def write(self, data: str) -> int:
        with self._lock:
            self._buffer += data
        self.refresh()
        return len(data)

    def flush(self) -> None:
        pass

    def set_status(self, ansi: str) -> None:
        """Define a linha de estado, mostrada abaixo do texto; vazia remove."""
        if self._status != ansi:
            self._status = ansi
            self.refresh()

    def clear(self) -> None:
        """Apaga a conversa da tela; a barra fica."""
        if events.emit("clear"):
            return
        if not self.active:
            if sys.stdout.isatty():
                sys.stdout.write("\x1b[H\x1b[2J")
            return
        with self._lock:
            self._buffer = ""
            self._cleared = True
        self.refresh()

    def refresh(self) -> None:
        """Agenda um redesenho."""
        with self._lock:
            if self._scheduled or not self.active:
                return
            self._scheduled = True
        try:
            self._loop.call_soon_threadsafe(self._loop.call_later, _REFRESH_SECONDS, self._draw)
        except RuntimeError:
            # A barra já foi encerrada; detach_screen() escreve o restante
            pass

    # ---- thread da barra

    def _draw(self) -> None:
        self._scheduled = False
        self._store()
        if self._app:
            self._app.invalidate()

    def _store(self) -> None:
        """Transforma em linhas o que foi escrito desde a última vez."""
        with self._lock:
            complete, newline, self._buffer = self._buffer.rpartition("\n")
            partial, cleared, self._cleared = self._buffer, self._cleared, False
        if cleared:
            self._lines.clear()
            self._rows.clear()
            self._top = self._anchor = None
        for line in complete.split("\n") if newline else ():
            line = self._clean(line)
            self._lines.append(line)
            self._rows.extend(_layout(line, self._columns))
        self._partial = self._clean(partial)
        # Descarta em blocos, para não mover a lista a cada linha
        if len(self._rows) > _MAX_ROWS * 1.1:
            excess = len(self._rows) - _MAX_ROWS
            del self._rows[:excess]
            self._anchor = None
            if self._top is not None:
                self._top = max(0, self._top - excess)

    @staticmethod
    def _clean(line: str) -> str:
        # Barras de progresso reescrevem a linha com '\r': vale só a última versão
        return _CONTROL_RE.sub("", line.rstrip("\r").rsplit("\r", 1)[-1]).expandtabs(4)

    def create_content(self, width: int, height: int) -> UIContent:
        """Monta apenas as linhas visíveis."""
        if width != self._columns:
            before = max(1, len(self._rows))
            self._columns = width
            self._rows = [row for line in self._lines for row in _layout(line, width)]
            self._anchor = None
            if self._top is not None:
                self._top = self._top * len(self._rows) // before
        self._height = height
        if self._top is not None and self._top >= self._last_top():
            self._top = None
        first = self._first()
        rows = self._visible(first, first + height)
        if self._anchor:
            rows = [self._highlight(first + i, row) for i, row in enumerate(rows)]
        return UIContent(get_line=lambda i: rows[i].fragments, line_count=len(rows), show_cursor=False)

    def _tail(self) -> List[Row]:
        """Linha ainda em construção e linha de estado."""
        return [row for text in (self._partial, self._status) if text for row in _layout(text, self._columns)]

    def _visible(self, start: int, stop: int) -> List[Row]:
        stored = len(self._rows)
        rows = self._rows[start:stop]
        return rows if stop <= stored else rows + self._tail()[max(0, start - stored):stop - stored]

    def _last_top(self) -> int:
        return max(0, len(self._rows) + len(self._tail()) - self._height)

    def _first(self) -> int:
        return self._last_top() if self._top is None else self._top

    # ---- rolagem

    @property
    def below(self) -> int:
        """Quantas linhas há abaixo do que está visível."""
        return self._last_top() - self._first()

    def scroll(self, rows: int) -> None:
        """Rola a conversa; valores negativos voltam no tempo."""
        top = max(0, self._first() + rows)
        self._top = None if top >= self._last_top() else top

    def scroll_page(self, direction: int) -> None:
        """Rola quase uma tela, mantendo duas linhas de referência."""
        self.scroll(direction * max(1, self._height - 2))

    def scroll_to_start(self) -> None:
        """Vai para o começo da conversa."""
        self.scroll(-self._first())

    def follow(self) -> None:
        """Volta para o fim da conversa e passa a acompanhá-la."""
        self._top = None

    # ---- seleção com o mouse

    def select_start(self, x: int, y: int) -> None:
        """Começa uma seleção, se o clique foi na conversa."""
        self._anchor = self._head = (self._first() + y, x)
        if y >= self._height:
            self._anchor = None

    def select_to(self, x: int, y: int) -> None:
        """Estende a seleção, rolando quando o mouse chega à borda."""
        if self._anchor is None:
            return
        if y <= 0:
            self.scroll(-1)
        elif y >= self._height:
            self.scroll(1)
        self._head = (self._first() + max(0, min(y, self._height - 1)), x)

    def select_clear(self) -> None:
        """Desfaz a seleção."""
        self._anchor = None

    def selected_text(self) -> str:
        """Texto selecionado, sem a margem e a borda dos blocos de código."""
        if self._anchor is None or self._anchor == self._head:
            return ""
        text = ""
        first = min(self._anchor, self._head)[0]
        for i, row in enumerate(self._visible(first, max(self._anchor, self._head)[0] + 1)):
            start, end = self._selected_columns(first + i)
            part = "".join(t for _, t in _split(_split(row.fragments, end)[0], start)[1])
            if start == 0 and not row.continued:
                part = re.sub(r"^ {2}(?:│ )?", "", part)
            text += part if row.continued or not i else "\n" + part
        return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")

    def _selected_columns(self, index: int) -> Tuple[int, int]:
        """Trecho selecionado de uma linha, em colunas."""
        assert self._anchor is not None
        start, end = sorted((self._anchor, self._head))
        if not start[0] <= index <= end[0]:
            return 0, 0
        return start[1] if index == start[0] else 0, end[1] + 1 if index == end[0] else self._columns

    def _highlight(self, index: int, row: Row) -> Row:
        start, end = self._selected_columns(index)
        if start >= end:
            return row
        left, after = _split(row.fragments, end)
        before, chosen = _split(left, start)
        return Row(before + [(f"{style} reverse", text) for style, text in chosen] + after, row.continued)


screen = LiveScreen()
