"""
Pedidos de gráfico que não precisam do modelo: "plote x² - 2x de 0 a 10", "gráfico de sen(x) com a derivada",
"gráfico dos gastos: jan 120, fev 80, mar 200". O que não for claro (sem uma função de x válida) fica com o modelo.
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
    if not folded or not re.search(r"\b(?:grafico|plot\w*|curva|desenh\w*)\b", folded):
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
