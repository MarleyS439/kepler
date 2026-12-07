"""
Fórmulas em LaTeX desenhadas de verdade na janela: frações empilhadas, raízes, integrais com limites, somatórios.

O texto rico do Qt não sabe compor LaTeX. Cada fórmula vira uma imagem PNG, desenhada pelo mathtext do matplotlib (sem
precisar de TeX instalado) na cor do texto do tema, e guardada em ~/.cache/kepler/math; o HTML da mensagem mostra a
imagem no lugar da fórmula. Sem o matplotlib, ou com LaTeX que o mathtext não conhece (matrizes, 'cases'), a fórmula
continua legível em símbolos Unicode (latex.py).

As fórmulas passam pelo Markdown como marcas (um caractere de uso privado, a chave e outro): o Markdown do Qt engoliria
as barras invertidas de \\( \\frac{a}{b} \\).
"""

import hashlib
import html
import io
import re
import struct
from pathlib import Path
from typing import Dict, Optional, Tuple

from latex import readable_math

CACHE = Path.home() / ".cache" / "kepler" / "math"
# Desenhada no dobro do tamanho e mostrada na metade: nítida em telas de alta densidade
SCALE = 2
INLINE_PT = 11.5
DISPLAY_PT = 13.5
MAX_FORMULAS = 2000

OPEN, CLOSE = "\ue000", "\ue001"
MARK_RE = re.compile(OPEN + r"([id])([0-9a-f]{16})" + CLOSE)

# \( \), \[ \], $$ $$ e $ $ (este só com conteúdo que parece fórmula, para não pegar preços como "R$ 10 e R$ 20")
DELIMITED_RE = re.compile(
    r"\\\((?P<inline>.+?)\\\)|\\\[(?P<display>.+?)\\\]|\$\$(?P<display2>.+?)\$\$"
    r"|(?<![\w$\\])\$(?=[^\s$])(?P<inline2>[^$\n]*?\\[a-zA-Z][^$\n]*?|[^$\n]*?[_^{}][^$\n]*?)(?<!\s)\$(?!\w)",
    re.DOTALL,
)

# chave -> fórmula, para o HTML achar o LaTeX de cada marca
_FORMULAS: Dict[str, str] = {}
_FAILED: set = set()
_engine = None


def _mathtext():
    global _engine
    if _engine is None:
        try:
            from matplotlib import mathtext
            from matplotlib.font_manager import FontProperties

            _engine = (mathtext, FontProperties)
        except Exception:  # noqa: BLE001 - qualquer problema na importação quer dizer "sem imagens"
            _engine = False
    return _engine or None


def available() -> bool:
    return _mathtext() is not None


def mark(text: str) -> str:
    """
    Troca as fórmulas do texto por marcas. Uma fórmula em destaque (\\[ \\], $$ $$) fica num parágrafo só dela.
    Sem o matplotlib, as fórmulas viram símbolos Unicode, como antes.
    """
    if not available():
        return readable_math(text)

    def replace(match: "re.Match[str]") -> str:
        latex = next(group for group in match.groups() if group is not None).strip()
        if not latex:
            return match.group(0)
        key = hashlib.sha1(latex.encode()).hexdigest()[:16]
        if len(_FORMULAS) >= MAX_FORMULAS:
            _FORMULAS.pop(next(iter(_FORMULAS)))
        _FORMULAS[key] = latex
        display = match.group("display") is not None or match.group("display2") is not None
        token = f"{OPEN}{'d' if display else 'i'}{key}{CLOSE}"
        return f"\n\n{token}\n\n" if display else token

    return DELIMITED_RE.sub(replace, text)


def _clean(latex: str) -> str:
    """O LaTeX que o mathtext não conhece, mas sem o qual a fórmula continua a mesma."""
    latex = re.sub(r"\\(?:displaystyle|textstyle|limits|nonumber|notag)\b", "", latex)
    latex = re.sub(r"\\tag\{[^}]*\}", "", latex)
    latex = re.sub(r"\\[dt]frac\b", r"\\frac", latex)
    latex = latex.replace("\\operatorname", "\\mathrm").replace("\\le ", "\\leq ").replace("\\ge ", "\\geq ")
    return " ".join(latex.split())


def _rows(latex: str) -> list:
    """As linhas de aligned, align, gather e split, desenhadas uma embaixo da outra."""
    found = re.fullmatch(r"\s*\\begin\{(aligned|align\*?|gathered|gather\*?|split)\}(.*)\\end\{\1\}\s*", latex, re.S)
    if not found:
        return [latex]
    return [row.replace("&", "") for row in re.split(r"\\\\", found.group(2)) if row.strip()]


def _draw(mathtext, prop, latex: str, color: str, dpi: int):
    """PNG da fórmula com fundo transparente (o math_to_image pinta o fundo de branco)."""
    from matplotlib.figure import Figure

    width, height, depth = mathtext.MathTextParser("path").parse(latex, dpi=72, prop=prop)[:3]
    fig = Figure(figsize=(width / 72.0, height / 72.0))
    fig.text(0, depth / height, latex, fontproperties=prop, color=color)
    buffer = io.BytesIO()
    fig.savefig(buffer, dpi=dpi, format="png", transparent=True)
    return buffer.getvalue()


def render(latex: str, color: str, size: float) -> Optional[Tuple[Path, int, int]]:
    """Desenha a fórmula: o arquivo PNG e o tamanho em que deve aparecer. None se o mathtext não souber desenhá-la."""
    key = hashlib.sha1(f"{latex}|{color}|{size}".encode()).hexdigest()[:24]
    path = CACHE / f"{key}.png"
    if key in _FAILED:
        return None
    if not path.exists():
        engine = _mathtext()
        if not engine:
            return None
        mathtext, font = engine
        try:
            data = _draw(mathtext, font(size=size), f"${_clean(latex)}$", color, 96 * SCALE)
        except Exception:  # noqa: BLE001 - o mathtext levanta ValueError e erros do analisador para LaTeX desconhecido
            _FAILED.add(key)
            return None
        CACHE.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(path)
    with path.open("rb") as handle:
        width, height = struct.unpack(">II", handle.read(24)[16:24])
    return path, max(1, width // SCALE), max(1, height // SCALE)


def _image(latex: str, color: str, size: float) -> Optional[str]:
    drawn = render(latex, color, size)
    if not drawn:
        return None
    path, width, height = drawn
    alt = html.escape(latex, quote=True)
    return f'<img src="{path.as_uri()}" width="{width}" height="{height}" align="middle" alt="{alt}">'


def to_html(document: str, color: str) -> str:
    """Troca as marcas do HTML pelas imagens das fórmulas, ou pelos símbolos quando a fórmula não pode ser desenhada."""
    if re.fullmatch(r"#[0-9a-fA-F]{8}", color):
        # O QML escreve a cor com transparência como #aarrggbb; o matplotlib lê #rrggbbaa
        color = f"#{color[3:]}{color[1:3]}"

    def replace(match: "re.Match[str]") -> str:
        display, key = match.group(1) == "d", match.group(2)
        latex = _FORMULAS.get(key, "")
        if not latex:
            return ""
        rows = _rows(latex) if display else [latex]
        images = [_image(row, color, DISPLAY_PT if display else INLINE_PT) for row in rows]
        if all(images):
            return "<br>".join(images)
        return html.escape(readable_math(f"\\({latex}\\)"), quote=False)

    # Fórmula em destaque: o parágrafo só dela fica centralizado
    document = re.sub(r"<p([^>]*)>(\s*" + OPEN + r"d[0-9a-f]{16}" + CLOSE + r"\s*)</p>", r'<p align="center"\1>\2</p>', document)
    return MARK_RE.sub(replace, document)


def strip(text: str) -> str:
    """O texto com as marcas de volta a símbolos legíveis (para onde não há imagem)."""
    return MARK_RE.sub(lambda m: readable_math(f"\\({_FORMULAS.get(m.group(2), '')}\\)"), text)
