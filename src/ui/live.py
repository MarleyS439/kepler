"""
Saída do terminal enquanto a barra de digitação está fixa na parte de baixo.

Substitui sys.stdout: linhas completas são impressas acima da barra e ficam no histórico do terminal;
a linha ainda em construção (texto chegando do modelo, indicador de atividade) é desenhada junto com ela.
"""

import io
import re
import sys
import threading
from typing import Any, Optional

from prompt_toolkit.application import Application
from rich.cells import cell_len

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
# Agrupa escritas próximas em um único redesenho
_REFRESH_SECONDS = 0.03
# Atualização sincronizada: o terminal só mostra o quadro pronto, sem piscar
_SYNC_START, _SYNC_END = "\x1b[?2026h", "\x1b[?2026l"


class LiveScreen(io.TextIOBase):
    """Arquivo de texto que imprime acima da barra. Pode ser usado por qualquer thread."""

    encoding = "utf-8"

    def __init__(self) -> None:
        self._app: Optional[Application] = None
        self._loop: Any = None
        self._original: Any = None
        self._lock = threading.Lock()
        self._buffer = ""
        self._scheduled = False
        self.partial = ""
        self.status = ""

    @property
    def active(self) -> bool:
        """Indica se a barra está na tela."""
        return self._app is not None

    def attach(self, app: Application, loop: Any) -> None:
        """Passa a imprimir acima da aplicação informada."""
        self._app, self._loop = app, loop
        self._original = (sys.stdout, sys.stderr)
        sys.stdout = sys.stderr = self  # type: ignore[assignment]

    def detach_screen(self) -> None:
        """Devolve a saída ao terminal e escreve o que ainda estava pendente."""
        if not self._original:
            return
        sys.stdout, sys.stderr = self._original
        self._app = self._original = None
        with self._lock:
            pending, self._buffer = self._buffer, ""
        sys.stdout.write(pending)
        sys.stdout.flush()

    def isatty(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        return sys.__stdout__.fileno()

    def write(self, data: str) -> int:
        with self._lock:
            self._buffer += data
        self._schedule()
        return len(data)

    def flush(self) -> None:
        pass

    def set_status(self, ansi: str) -> None:
        """Define a linha de estado, desenhada abaixo do texto; vazia remove."""
        if self.status != ansi:
            self.status = ansi
            self._schedule()

    def refresh(self) -> None:
        """Redesenha a barra."""
        self._schedule()

    def _schedule(self) -> None:
        with self._lock:
            if self._scheduled or not self.active:
                return
            self._scheduled = True
        try:
            self._loop.call_soon_threadsafe(self._loop.call_later, _REFRESH_SECONDS, self._draw)
        except RuntimeError:
            # A barra já foi encerrada; detach_screen() escreve o restante
            pass

    def _draw(self) -> None:
        with self._lock:
            self._scheduled = False
            complete, newline, self._buffer = self._buffer.rpartition("\n")
            # Barras de progresso reescrevem a linha com '\r': vale só a última versão
            self.partial = self._buffer.rsplit("\r", 1)[-1]
        app = self._app
        if app is None or not app.is_running:
            with self._lock:
                self._buffer = complete + newline + self._buffer
        elif newline:
            self._print_above(app, [line.rstrip("\r").rsplit("\r", 1)[-1] for line in complete.split("\n")])
        else:
            app.invalidate()

    @staticmethod
    def _print_above(app: Application, lines: "list[str]") -> None:
        renderer, output = app.renderer, app.output
        columns = max(1, output.get_size().columns)
        screen = renderer.last_rendered_screen
        height = max(renderer._min_available_height, screen.height if screen else 0)
        known = renderer._min_available_height > 0

        output.write_raw(_SYNC_START)
        renderer.erase()
        output.write_raw("".join(f"{line}\r\n" for line in lines))
        if known:
            # A altura restante é calculada aqui: perguntá-la ao terminal faria a barra saltar a cada linha
            rows = sum(max(1, -(-cell_len(_ANSI_RE.sub("", line)) // columns)) for line in lines)
            renderer._min_available_height = max(1, height - rows)
        app._redraw()
        output.write_raw(_SYNC_END)
        output.flush()


screen = LiveScreen()
