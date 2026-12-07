"""
Pedidos de gráfico em que a pessoa já deu o que desenhar, sem nada a inventar: "plote x² - 2x de 0 a 10",
"gráfico de sen(x) com a derivada", "gráfico dos gastos: jan 120, fev 80, mar 200", "plote z = x² - y²"; e a área ou o
volume de uma forma (calculados, não estimados). Formas, sólidos e objetos ("uma pirâmide", "um gráfico 3D polinomial",
"uma casa") ficam com o modelo, que escolhe e monta a cena: aqui não há forma nem função padrão.
"""

import math
import re
import unicodedata
from typing import Any, Callable, Optional

from skills.plot import expr

_VERB = r"(?:plot(?:e|a|ar)|desenh(?:e|a|ar)|fa(?:z|ca|zer)|ger(?:e|a|ar)|cri(?:e|a|ar)|mostr(?:e|a|ar)|quero ver|ver)"
_BOUND = r"-?\s*\d+(?:[.,]\d+)?\s*(?:pi)?|-?\s*\d*\s*pi"
_EXTRA = r"(?:\s*,?\s*(?:com|e|mostrando|mais|junto com)\s+(?:a\s+)?(?:sua\s+)?(?:derivada|integral|area(?: embaixo| sob a curva)?))"
_FUNCTION_RE = re.compile(
    rf"(?:(?P<verb>{_VERB})\s+)?(?:(?:o|um)\s+)?(?P<word>grafico|plot|curva)?\s*(?:(?:d[aeo]|para)\s+(?:a\s+)?)?(?:funcao\s+)?"
    rf"(?P<expr>.+?)"
    rf"(?:(?:\s*,\s*|\s+)(?:de|entre|no intervalo(?: de)?|(?:com |para )x (?:de|entre|indo de))\s+(?P<a>{_BOUND})\s+(?:a|ate|e)\s+(?P<b>{_BOUND}))?"
    rf"(?P<extras>{_EXTRA}*)"
)
_DATA_RE = re.compile(
    r"(?:(?:" + _VERB + r")\s+)?(?:(?:o|um)\s+)?grafico(?: de (?:barras|colunas))?(?:\s+(?:d[aeo]s?|com(?: os valores)?)\s+(?P<title>[^:\d]{1,60}?))?"
    r"\s*(?::|com(?: os valores)?|valores)\s*(?P<values>[^:]*\d[^:]*)"
)
_ITEM_RE = re.compile(r"^\s*(?P<label>[^\d-][^\d]*?)?\s*[:=]?\s*(?P<number>-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+(?:[.,]\d+)?)\s*$")


_SURFACE_RE = re.compile(r"(?:(?:" + _VERB + r")\s+)?(?:(?:o|um|a|uma)\s+)?(?:grafico|superficie|plot)?\s*(?:3d\s+)?"
                         r"(?:d[aeo]\s+)?(?:superficie\s+)?(?:3d\s+)?(?:(?:z|f\s*\(\s*x\s*,\s*y\s*\))\s*=\s*)?(?P<expr>.+?)(?:\s+em\s+3d)?")


def _fold(text: str) -> str:
    """Minúsculo e sem acentos, com o mesmo tamanho (para recortar o texto original nas mesmas posições)."""
    folded = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    return folded if len(folded) == len(text) else ""


def _bound(text: str) -> float:
    text = text.replace(" ", "").replace(",", ".")
    if "pi" in text:
        factor = text.replace("pi", "")
        return float(factor + "1" if factor in ("", "-") else factor) * math.pi
    return float(text)


def handle(text: str, run: Callable[..., Any]) -> Optional[str]:
    folded = _fold(text)
    if not folded:
        return None
    from skills.plot import geometry

    # Área e volume: "calcule a área dessa esfera", "volume de um cone de raio 2 e altura 3"
    computed = geometry.answer(folded)
    if computed:
        return computed
    if not re.search(r"\b(?:grafico|plot\w*|curva|desenh\w*)\b", folded):
        return None
    data = _DATA_RE.fullmatch(folded)
    if data:
        values = text[data.start("values"):data.end("values")]
        labels, numbers = [], []
        for item in re.split(r"\s*(?:;|,(?!\d)|\se\s)\s*", values):
            found = _ITEM_RE.match(item)
            if not found:
                return None
            labels.append((found["label"] or "").strip())
            numbers.append(found["number"])
        title = text[data.start("title"):data.end("title")].strip() if data["title"] else ""
        # Separados por ';', para "1.234,5" chegar inteiro à habilidade
        args = {"action": "data", "values": "; ".join(numbers)}
        if any(labels):
            args["labels"] = ", ".join(label or str(i + 1) for i, label in enumerate(labels))
        if title:
            args["title"] = title[0].upper() + title[1:]
        return run("plot", **args)
    # Superfícies: uma função de x e y, ou um pedido em 3D
    surface = _SURFACE_RE.fullmatch(folded)
    if surface and (re.search(r"\b(?:3d|superficie)\b|z\s*=", folded) or re.search(r"\by\b", surface["expr"])):
        from skills.plot import scene

        source = text[surface.start("expr"):surface.end("expr")].strip(" ,:")
        try:
            function = scene.Function(source)
        except scene.ExprError:
            function = None
        if function is not None and function.variables & {"x", "y"} and function.variables <= {"x", "y"}:
            return run("plot", action="scene", scene=f"z = {source}")
    match = _FUNCTION_RE.fullmatch(folded)
    if not match or not (match["verb"] or match["word"]):
        return None
    source = text[match.start("expr"):match.end("expr")].strip(" ,:")
    try:
        normalized, _ = expr.compile_function(source)
    except expr.ExprError:
        return None
    # Uma constante ("gráfico de 5") não é pedido de função
    if "x" not in normalized:
        return None
    args = {"action": "function", "expression": source}
    if match["a"] is not None:
        args["x_min"], args["x_max"] = _bound(match["a"]), _bound(match["b"])
    extras = match["extras"] or ""
    if "derivada" in extras:
        args["derivative"] = True
    if "integral" in extras or "area" in extras:
        args["integral"] = True
    return run("plot", **args)
