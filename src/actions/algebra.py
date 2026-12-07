"""
Contas com variáveis e funções, resolvidas aqui: "se a=3, b=10, c = a/(b-3) e d = sqrt(90), quanto é (a+b+c)/(1/a · d)?",
"quanto é raiz de 90 vezes pi?". O modelo pequeno erra essas contas; o avaliador de mathexpr (sem eval de texto livre)
calcula, e a resposta mostra cada valor para a pessoa conferir a leitura.
"""

import re
from typing import Dict, List, Optional, Tuple

from actions.calculator import format_number

_PREMISE = re.compile(
    r"^(?:se|sendo|considerando(?: que)?|dad[oa]s?(?: que)?|com|para|supondo(?: que)?|seja[m]?)\s+(?P<defs>.+?)"
    r"[,;]?\s*(?:entao\s+|,\s*)?(?:quanto (?:e|vale|da|fica|sera)|calcul[ae](?:r)?|qual (?:e |o )?(?:valor de |resultado de )?|resolva|encontre)"
    r"\s*(?:o valor de\s+|o resultado de\s+)?(?P<expr>.+?)[\s?.!]*$"
)
_DIRECT = re.compile(r"^(?:quanto (?:e|da|fica|vale)|calcul[ae](?:r)?|qual (?:e )?(?:o )?(?:valor|resultado) de|resolva)\s+(?P<expr>.+?)[\s?.!]*$")
# "b = 10", "c = a/(b - 3)", e "b- 10" (o "=" que escapou na digitação, só com um número depois)
_DEF = re.compile(r"^\s*(?P<name>[a-z])\s*(?:=|:|vale|igual a|-(?=\s*\d+(?:[.,]\d+)?\s*$))\s*(?P<value>.+?)\s*$")
_SPLIT = re.compile(r"\s*(?:[,;]|\s+e\s+(?=[a-z]\s*(?:=|:|vale|igual a|-\s*\d)))\s*")
_WORDS = ((r"\bmultiplicado por\b|\bvezes\b", "*"), (r"\bdividido por\b", "/"), (r"\bmais\b", "+"), (r"\bmenos\b", "-"),
          (r"\belevado a\b", "^"), (r"\bao quadrado\b", "^2"), (r"\bao cubo\b", "^3"))
_FUNCTION_NAMES = re.compile(r"sqrt|raiz|sen|sin|cos|tan|tg|log|ln|exp|abs|pi|π|√")


def _clean(expression: str) -> str:
    text = expression.strip()
    for pattern, symbol in _WORDS:
        text = re.sub(pattern, f" {symbol} ", text)
    # "1/a . d" e "1/a · d": o ponto solto entre termos é multiplicação (3.5 continua decimal)
    text = re.sub(r"(?<=[\w)])\s+\.\s*(?=[\w(])|(?<=[\w)])\s*\.\s+(?=[\w(])|(?<=[a-z)])\.(?=[a-z(])", "*", text)
    # "raiz de 90" -> sqrt(90), "x^2" -> x**2: também para a fórmula exibida sair limpa
    text = re.sub(r"\braiz(?: quadrada)?(?: de)?\s*(\d+(?:[.,]\d+)?|[a-z]\b|\()", lambda m: "sqrt(" if m.group(1) == "(" else f"sqrt({m.group(1)})", text)
    text = re.sub(r"\^\s*(\d)", r"**\1", text)
    return text.replace("·", "*").replace("×", "*")


def _evaluate(expression: str, values: Dict[str, float]) -> float:
    from skills.plot.mathexpr import ExprError, Function

    text = _clean(expression)
    for name, value in values.items():
        text = re.sub(rf"(?<![a-z]){name}(?![a-z])", f"({value!r})", text)
    function = Function(text)
    if function.variables:
        raise ExprError(f"falta o valor de {', '.join(sorted(function.variables))}")
    result = function()
    if result is None:
        raise ExprError("o resultado não existe (divisão por zero ou fora do domínio)")
    return result


def evaluate(expression: str) -> float:
    """Valor de uma conta sem variáveis ('2^10 / 4'); ValueError se não for uma conta."""
    return _evaluate(expression, {})


def _fmt(value: float) -> str:
    return format_number(round(value, 4 if abs(value) < 1000 else 2))


def _shown(expression: str) -> str:
    from skills.plot.mathexpr import pretty

    try:
        return pretty(_clean(expression).replace(" ", ""))
    except Exception:  # noqa: BLE001 - só a exibição; o cálculo já deu certo
        return expression.strip()


def solve(folded: str) -> Optional[str]:
    """Resolve a conta na frase (minúscula, sem acentos). None quando não é uma conta com variáveis ou funções."""
    from skills.plot.mathexpr import ExprError

    text = " ".join(folded.split())
    premise = _PREMISE.match(text)
    definitions: List[Tuple[str, str]] = []
    if premise:
        for item in _SPLIT.split(premise["defs"]):
            found = _DEF.match(item)
            if not found:
                return None
            definitions.append((found["name"], found["value"]))
        expression = premise["expr"]
    else:
        direct = _DIRECT.match(text)
        # Sem variáveis, só vale com função ou constante ("raiz de 90"); contas simples ficam com a calculadora
        if not direct or not _FUNCTION_NAMES.search(direct["expr"]):
            return None
        expression = direct["expr"]
    values: Dict[str, float] = {}
    shown: List[str] = []
    try:
        for name, value in definitions:
            values[name] = _evaluate(value, values)
            plain = re.fullmatch(r"-?\d+(?:[.,]\d+)?", value.strip())
            shown.append(f"{name} = {_fmt(values[name])}" if plain else f"{name} = {_shown(value)} ≈ {_fmt(values[name])}")
        result = _evaluate(expression, values)
    except ExprError as error:
        return f"Não consegui calcular: {error}." if definitions else None
    lines = [", ".join(shown)] if shown else []
    lines.append(f"{_shown(expression)} ≈ {_fmt(result)}")
    return "\n".join(lines)
