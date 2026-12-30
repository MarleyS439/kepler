"""
Componentes visuais do terminal: indicador de atividade, resposta em streaming, onda de voz e banner.
"""

import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from rich.cells import cell_len
from rich.style import Style
from rich.table import Table
from rich.text import Text

from config import config
from core import version
from desktop.links import find_links, link_for
from ui import events, theme
from ui.live import screen
from ui.theme import console

_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_BARS = " ▁▂▃▄▅▆▇"
_MAX_WIDTH = 100
_GUTTER = "  "


def bars(levels: Iterable[int]) -> str:
    """Converte níveis de 0 a 7 em barras verticais."""
    return "".join(_BARS[max(0, min(7, level))] for level in levels)


def status_line(text: Text, **event: Any) -> None:
    """Redesenha uma linha de estado no lugar, sem rolar a tela. 'event' é a versão dela para as interfaces gráficas."""
    if events.emit("status", **event):
        return
    text.truncate(max(10, console.width - 1), overflow="ellipsis")
    if screen.active:
        with console.capture() as capture:
            console.print(text, end="")
        screen.set_status(capture.get())
    elif console.is_terminal:
        console.file.write("\r\033[2K")
        console.print(text, end="")
        console.file.flush()


def clear_line() -> None:
    """Apaga a linha de estado."""
    if events.emit("status", activity=""):
        return
    if screen.active:
        screen.set_status("")
    elif console.is_terminal:
        console.file.write("\r\033[2K")
        console.file.flush()


class Activity:
    """Indicador animado com o tempo decorrido, enquanto o modelo ou uma ferramenta trabalha."""

    def __init__(self) -> None:
        self._label = ""
        self._waiting: Optional[Callable[[], str]] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self, label: str, waiting: Optional[Callable[[], str]] = None) -> None:
        """Mostra o indicador, substituindo o anterior. 'waiting' explica a demora enquanto ela dura."""
        self.stop()
        if not events.active() and not console.is_terminal:
            return
        self._label, self._waiting = label, waiting
        self._stop = threading.Event()
        target = self._report if events.active() else self._animate
        self._thread = threading.Thread(target=target, args=(self._stop,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Remove o indicador. Precisa ser chamado antes de qualquer outra escrita ou pergunta na tela."""
        if self._thread:
            self._stop.set()
            self._thread.join()
            self._thread = None
            clear_line()

    def _report(self, stop: threading.Event) -> None:
        """A janela faz a própria animação: só recebe o que está acontecendo e o motivo, se demorar."""
        events.emit("status", activity="working", label=self._label)
        shown = ""
        while self._waiting and not stop.wait(3 if not shown else 1):
            reason = self._waiting()
            if reason != shown:
                events.emit("status", activity="working", label=self._label, reason=reason)
            shown = reason or " "

    def _animate(self, stop: threading.Event) -> None:
        started = time.monotonic()
        frame = 0
        while not stop.is_set():
            elapsed = time.monotonic() - started
            line = Text(_GUTTER)
            line.append(_FRAMES[frame % len(_FRAMES)], "accent")
            line.append(f" {self._label}… ", "dim2")
            if elapsed >= 1:
                line.append(f"{elapsed:.0f}s", "dim2")
            if elapsed >= 3:
                reason = self._waiting() if self._waiting else ""
                line.append(f"  {reason} · Ctrl+C cancela" if reason else "  Ctrl+C cancela", "dim2")
            status_line(line)
            frame += 1
            stop.wait(0.1)


activity = Activity()


class StreamRenderer:
    """
    Escreve a resposta conforme ela chega, com quebra por palavra e Markdown básico
    (negrito, código, títulos e listas), sem redesenhar o que já está na tela.
    """

    def __init__(self, base_style: str = "") -> None:
        # Estilo do texto comum (o raciocínio vem em cinza)
        self._base = base_style
        self._word = ""
        self._column = 0
        self._line_start = True
        self._indent = 0
        self._bold = False
        self._code = False
        self._heading = False
        self._fence = False
        self._pending_space = False
        self._width = min(_MAX_WIDTH, max(20, console.width - len(_GUTTER) - 1))

    def feed(self, delta: str) -> None:
        """Recebe um fragmento; palavras são escritas quando se completam."""
        if events.active() and not self._base:
            events.emit("text", delta="".join(c for c in delta if c in "\n\t" or c.isprintable() or c in "\u200d\ufe0f"))
            return
        for char in delta:
            if char < " " and char not in "\n\t" or "\x7f" <= char <= "\x9f":
                # Sequências de controle vindas de páginas ou arquivos não podem comandar o terminal
                continue
            if self._fence or (self._line_start and self._word.startswith("```")):
                # Dentro de código (ou na linha que o abre) a unidade é a linha inteira
                if char == "\n":
                    self._code_line(self._word)
                    self._word = ""
                else:
                    self._word += char
            elif char == "\n":
                self._flush_word()
                self._newline()
            elif char in " \t":
                if self._word:
                    self._flush_word()
                    self._pending_space = True
                elif self._line_start:
                    self._indent = min(8, self._indent + 1)
            else:
                self._word += char
        console.file.flush()

    def close(self) -> None:
        """Escreve o que restou e termina a linha."""
        if self._word:
            if self._fence or self._word.startswith("```"):
                self._code_line(self._word)
            else:
                self._flush_word()
        self._word = ""
        if not self._line_start:
            self._newline()

    def _write(self, text: str, style: str = "") -> None:
        if text:
            console.print(Text(text, style or self._base), end="", soft_wrap=True)

    def _newline(self) -> None:
        console.file.write("\n")
        self._column = 0
        self._indent = 0
        self._line_start = True
        self._heading = False
        self._pending_space = False

    def _code_line(self, line: str) -> None:
        if line.lstrip().startswith("```"):
            self._fence = not self._fence
            language = line.strip().strip("`") if self._fence else ""
            self._write(f"{_GUTTER}{'╭' if self._fence else '╰'}─ {language}".rstrip(), "dim2")
        else:
            self._write(f"{_GUTTER}│ ", "dim2")
            self._write(line, "code")
        self._line_start = True
        console.file.write("\n")

    def _flush_word(self) -> None:
        word, self._word = self._word, ""
        if not word:
            return
        if self._line_start:
            self._write(_GUTTER + " " * self._indent)
            self._column = self._indent
            self._line_start = False
            if re.fullmatch(r"#{1,6}", word):
                self._heading = True
                return
            if word in ("-", "*", "•"):
                self._write("• ", "accent")
                self._column += 2
                self._indent += 2
                return
            if re.fullmatch(r"\d{1,2}[.)]", word):
                self._write(word + " ", "accent")
                self._column += len(word) + 1
                self._indent += len(word) + 1
                return

        width = cell_len(re.sub(r"\*\*|`", "", word))
        space = 1 if self._pending_space and self._column > self._indent else 0
        if self._column + space + width > self._width and self._column > self._indent:
            console.file.write("\n")
            self._write(_GUTTER + " " * self._indent)
            self._column = self._indent
            space = 0
        if space:
            self._write(" ")
        self._pending_space = False
        for part in re.split(r"(\*\*|`)", word):
            if part == "**" and not self._code:
                self._bold = not self._bold
            elif part == "`":
                self._code = not self._code
            elif part:
                style = "code" if self._code else "heading" if self._heading else "strong" if self._bold else ""
                self._write_linked(part, style)
        self._column += space + width

    def _write_linked(self, text: str, style: str) -> None:
        """Escreve com as URLs e os caminhos clicáveis (hyperlinks OSC 8: Ctrl+clique na maioria dos terminais)."""
        links = [(0, len(text), url)] if self._code and (url := link_for(text)) else \
            [(link.start, link.end, link.url) for link in find_links(text)]
        position = 0
        for start, end, url in links:
            self._write(text[position:start], style)
            console.print(Text(text[start:end], console.get_style(style or "none") + Style(underline=True, link=url)), end="", soft_wrap=True)
            position = end
        self._write(text[position:], style)


def assistant_header(note: str = "", at: str = "") -> None:
    """Cabeçalho da resposta. 'at' (ISO) é a hora de uma resposta de conversa guardada."""
    if events.emit("reply", note=note, **({"at": at} if at else {})):
        return
    line = Text("\n")
    line.append(f"✦ {config.ASSISTANT_NAME}", "heading")
    if at:
        line.append(f"  {at[11:16]}", "dim2")
    if note:
        line.append(f"  ⚡ {note}", "second")
    console.print(line)


def footer(parts: List[str], ref: str = "", more: bool = False) -> None:
    """
    Rodapé discreto com as métricas da resposta. Nas interfaces gráficas traz também os botões de avaliar o pedido 'ref',
    e o de continuar quando 'more' indica que a resposta parou antes do fim.
    """
    if events.active():
        events.emit("footer", text=" · ".join(parts), ref=ref, more=more)
    elif parts:
        console.print(Text(_GUTTER + " · ".join(parts), "dim2"))


def describe_args(args: Dict[str, Any], limit: int = 70) -> str:
    """Resume os argumentos de uma ferramenta em uma linha."""
    text = " · ".join(" ".join(str(v).split()) for v in args.values() if v not in (None, ""))
    text = "".join(c for c in text if c.isprintable())
    return text if len(text) <= limit else text[: limit - 1] + "…"


_CAPTURE_RE = re.compile(r"(/\S+\.(?:png|jpe?g|webp))\b", re.IGNORECASE)


def _captured_image(result: str) -> str:
    """Uma captura de tela citada no resultado: a janela a mostra como miniatura no cartão da habilidade."""
    from config.paths import SCREENSHOTS_DIR

    for match in _CAPTURE_RE.finditer(result):
        path = Path(match[1])
        if path.is_relative_to(SCREENSHOTS_DIR) and path.is_file():
            return str(path)
    return ""


def render_diff(diff_text: str, *, max_lines: int = 28) -> None:
    """Exibe um unified diff compacto com cores (+ verde, - vermelho, @@ destaque)."""
    if not diff_text or events.active():
        return
    lines = diff_text.splitlines()
    shown = lines[:max_lines]
    for raw in shown:
        if raw.startswith(("+++", "---")):
            console.print(Text(f"{_GUTTER}  {raw}", "dim2"))
        elif raw.startswith("@@"):
            console.print(Text(f"{_GUTTER}  {raw}", "accent"))
        elif raw.startswith("+"):
            console.print(Text(f"{_GUTTER}  {raw}", "ok"))
        elif raw.startswith("-"):
            console.print(Text(f"{_GUTTER}  {raw}", "error"))
        else:
            console.print(Text(f"{_GUTTER}  {raw}", "dim2"))
    if len(lines) > max_lines:
        console.print(Text(f"{_GUTTER}  … (+{len(lines) - max_lines} linhas)", "dim2"))


def tool_line(name: str, args: Dict[str, Any], result: str, seconds: float) -> None:
    """Linha que registra uma ferramenta executada e o início do resultado."""
    from skills import policy

    failed = result.startswith(("Erro", "🛡️", "Falha", "Bloqueado", "Comando negado", "Edição negada", "Escrita negada"))
    about = policy.info(name)
    action = str(args.get("action") or "")
    label = policy.action_label(name, action)
    # A ferramenta aparece pelo nome que o usuário conhece, e a ação pelo que ela faz
    shown = {key: value for key, value in args.items() if key != "action" or not label}
    if events.active():
        error = result.splitlines()[0][:200] if failed else ""
        events.emit("tool", name=name, detail=describe_args(shown, 200), ok=not failed, seconds=round(seconds, 1), error=error,
                    title=about.title, icon=about.icon, action=label, image=_captured_image(result))
        return
    line = Text(_GUTTER)
    line.append("✗ " if failed else "✓ ", "error" if failed else "ok")
    line.append(about.title or name, "accent")
    if label:
        line.append(f" · {label}", "accent")
    detail = describe_args(shown, max(30, console.width - 30))
    if detail:
        line.append(f"  {detail}", "dim2")
    if seconds >= 0.05:
        line.append(f"  {seconds:.1f}s", "dim2")
    line.truncate(max(20, console.width - 1), overflow="ellipsis")
    console.print(line)
    if failed:
        console.print(Text(f"{_GUTTER}  {result.splitlines()[0][:200]}", "dim2"))
    elif "\n--- " in result and "\n+++ " in result:
        diff_start = result.index("\n--- ") + 1
        render_diff(result[diff_start:])


_SECRET_RE = re.compile(r"^(/images\s+cloudflare\s+\S+\s+|/key\s+\S+\s+|/mcp\s+(?:segredo|secret)\s+\S+\s+)(?!(?:sair|exit|apagar|delete|remove|forget|off)\b)\S+", re.IGNORECASE)


def mask_secrets(text: str) -> str:
    """Esconde o token de comandos como "/images cloudflare <conta> <token>" e "/key claude <chave>" antes de mostrar."""
    return _SECRET_RE.sub(lambda match: match[1] + "••••••", text)


def user_line(text: str, at: str = "") -> None:
    """Mostra o que foi entendido da fala do usuário. 'at' (ISO) é a hora de uma pergunta de conversa guardada."""
    text = mask_secrets(text)
    if events.emit("user", text=text, **({"at": at} if at else {})):
        return
    line = Text("\n")
    line.append("❯ ", "accent")
    line.append(text)
    if at:
        line.append(f"  {at[11:16]}", "dim2")
    console.print(line)


def notice(message: str, style: str = "ok", icon: str = "✓", action: str = "", action_label: str = "") -> None:
    """Mensagem curta do sistema. Na janela, 'action' (um comando ou uma mensagem) vira um botão chamado 'action_label'."""
    extra = {"action": action, "action_label": action_label} if action and action_label else {}
    if events.emit("notice", text=message, style=style, **extra):
        return
    line = Text(_GUTTER)
    line.append(f"{icon} ", style)
    line.append(message)
    console.print(line)
    if extra:
        console.print(Text(f"{_GUTTER}  → {action_label}: ", "dim2") + Text(action, "accent"))


def mode_name() -> str:
    """Nome da modalidade ativa."""
    if not config.SPEAK_ENABLED:
        return "texto"
    return "voz" if config.LISTEN_ENABLED else "híbrido"


def banner() -> None:
    """Abertura compacta: estado atual e os atalhos que importam."""
    p = theme.palette()
    # O ícone do app em traço: planeta com anel, a estrela no centro e a lua na ponta do anel
    art = ["    ╭─────╮  ●", "  ──┤  ✦  ├──╯", "    ╰─────╯"]
    hints = {
        "texto": "Digite sua mensagem. Tab completa comandos, caminhos e sugestões.",
        "híbrido": "Digite e ouça a resposta. Enter interrompe a fala.",
        "voz": "Pode falar ou digitar. Enter conclui a fala; / mostra os comandos.",
    }
    if config.CODE_MODE:
        from core.code_tools import git_info

        ws = config.active_workspace()
        ginfo = git_info(ws)
        ws_label = ws.name + (f" ({ginfo['branch']})" if ginfo["is_git"] else "")
        eng_label = "Antigravity SDK" if config.active_engine() == "antigravity" else "Kepler Python"
        state = [
            ws_label,
            config.model_label(),
            eng_label,
            f"aprovação: {config.CODE_APPROVAL}",
            "offline" if config.OFFLINE_MODE else "online",
            version.short(),
        ]
        hint_line = "Comandos: /approval  /diff  /undo  /engine  /offline  /llamafile  /brain  /help"
        title = f"{' '.join(config.ASSISTANT_NAME.upper())} · CODE"
    else:
        state = [
            mode_name(),
            config.model_label(),
            "offline" if config.OFFLINE_MODE else "online",
            *([f"espera '{config.wake_word()[0]}'"] if config.WAKEWORD_ENABLED else []),
            version.short(),
        ]
        hint_line = hints[mode_name()]
        title = " ".join(config.ASSISTANT_NAME.upper())
    grid = Table.grid(padding=(0, 3))
    grid.add_row(Text(art[0], p.accent), Text(title, f"bold {p.accent}"))
    grid.add_row(Text(art[1], p.accent), Text(" · ".join(state), p.dim))
    grid.add_row(Text(art[2], p.accent), Text(hint_line))
    console.print()
    console.print(grid)
    console.print()
