"""
Funções de x escritas como gente escreve ("x² - 2x", "2sen(x)", "√x", "e^-x"), avaliadas com segurança.

Sem 'eval': a expressão vira árvore sintática e só passam números, x, pi, e, operadores e algumas funções de uma
variável. Um ponto fora do domínio (log de negativo, divisão por zero) vira um buraco no gráfico, não um erro.
"""

import ast
import math
import re
from typing import Callable, List, Optional, Tuple

FUNCTIONS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "exp": math.exp, "log": math.log, "log10": math.log10,
    "log2": math.log2, "sqrt": math.sqrt, "abs": abs, "floor": math.floor, "ceil": math.ceil,
}
CONSTANTS = {"pi": math.pi, "e": math.e}
# Como as pessoas escrevem em português, e símbolos, para o nome da função acima
_ALIASES = (
    (r"(?<![a-z])sen(?![a-z])", "sin"), (r"(?<![a-z])tg(?![a-z])", "tan"), (r"(?<![a-z])ln(?![a-z])", "log"),
    (r"(?<![a-z])arc(?:sen|sin)(?![a-z])", "asin"), (r"(?<![a-z])arccos(?![a-z])", "acos"),
    (r"(?<![a-z])arc(?:tg|tan)(?![a-z])", "atan"), (r"(?<![a-z])raiz(?: quadrada)?(?: de)?(?![a-z])", "sqrt"),
    (r"(?<![a-z])m[oó]dulo(?: de)?(?![a-z])", "abs"),
)
# "sen x", "log 2x": função sem parênteses vale para o termo logo depois
_BARE_CALL = re.compile(r"\b(sinh|cosh|tanh|asin|acos|atan|sin|cos|tan|exp|log10|log2|log|sqrt|abs)\s+(\d*\.?\d*x|\d+(?:\.\d+)?|pi)\b")
_POWERS = str.maketrans({"²": "^2", "³": "^3", "⁴": "^4", "π": "pi", "×": "*", "·": "*", "÷": "/", "−": "-", "–": "-"})
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([a-z][a-z0-9]*)|(\*\*|[-+*/^()]))")

MAX_POINTS = 400
LIMIT = 1e9


class ExprError(ValueError):
    """A expressão não é uma função de x que o Kepler saiba desenhar."""


def _tokens(text: str) -> List[str]:
    tokens, index = [], 0
    while index < len(text):
        match = _TOKEN.match(text, index)
        if not match or match.end() == index:
            if text[index:].strip():
                raise ExprError(f"Não entendi '{text[index:].strip()[:10]}'.")
            break
        number, name, op = match.groups()
        if name and name not in FUNCTIONS and name not in CONSTANTS and name != "x":
            # "xsin" ou "pix": separa nomes conhecidos colados ("2xsen(x)" já virou "2xsin(x)")
            parts = re.findall(r"sinh|cosh|tanh|asin|acos|atan|sin|cos|tan|exp|log10|log2|log|sqrt|abs|floor|ceil|pi|x|e", name)
            if "".join(parts) != name:
                raise ExprError(f"Não conheço '{name}'.")
            tokens.extend(parts)
        else:
            tokens.append(number or name or op)
        index = match.end()
    return tokens


def normalize(text: str) -> str:
    """'f(x) = 2x² + 3sen(x)' -> '2*x**2+3*sin(x)'."""
    text = text.strip().lower().translate(_POWERS)
    text = re.sub(r"^\s*(?:[fgy]\s*(?:\(\s*x\s*\))?\s*=)", "", text)
    text = re.sub(r"√\s*\(", "sqrt(", text)
    text = re.sub(r"√\s*([a-z0-9.]+)", r"sqrt(\1)", text)
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    for pattern, name in _ALIASES:
        text = re.sub(pattern, name, text)
    text = _BARE_CALL.sub(r"\1(\2)", text)
    out: List[str] = []
    for token in _tokens(text):
        # Multiplicação implícita: 2x, 3(x+1), x(x-1), (x+1)(x-1), 2pi, x sin(x)
        if out and (out[-1][0].isdigit() or out[-1] in ("x", ")", "pi", "e")) and (token[0].isalnum() or token == "("):
            out.append("*")
        out.append("**" if token == "^" else token)
    return "".join(out)


def _check(node: ast.AST) -> None:
    if isinstance(node, ast.Expression):
        return _check(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return None
    if isinstance(node, ast.Name) and (node.id == "x" or node.id in CONSTANTS):
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _check(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod)):
        _check(node.left)
        return _check(node.right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and len(node.args) == 1 and not node.keywords:
        return _check(node.args[0])
    raise ExprError("Só desenho funções de x com números, operações e funções como sen, cos, log e raiz.")


def compile_function(text: str) -> Tuple[str, Callable[[float], Optional[float]]]:
    """A expressão normalizada e a função; ExprError se não for uma função de x."""
    source = normalize(text)
    if not source:
        raise ExprError("Qual função?")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as error:
        raise ExprError("A expressão está incompleta.") from error
    _check(tree)
    # Números como float: 9^9^9 estoura na hora (OverflowError) em vez de calcular um inteiro gigante
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            node.value = float(node.value)
    code = compile(tree, "<função>", "eval")
    scope = {"__builtins__": {}, **FUNCTIONS, **CONSTANTS}

    def function(x: float) -> Optional[float]:
        try:
            value = eval(code, scope, {"x": x})  # noqa: S307 - a árvore foi conferida em _check
        except (ArithmeticError, ValueError, TypeError):
            return None
        if isinstance(value, complex) or not math.isfinite(value) or abs(value) > LIMIT:
            return None
        return float(value)

    return source, function


def pretty(source: str) -> str:
    """'2*x**2-3*sin(x)' -> '2x² − 3sen(x)', para mostrar."""
    text = re.sub(r"\*\*(\d)", lambda m: "⁰¹²³⁴⁵⁶⁷⁸⁹"[int(m.group(1))], source)
    text = text.replace("**", "^")
    text = re.sub(r"(\d)\*(?=[a-z(])", r"\1", text).replace("*", "·")
    text = re.sub(r"(?<=\w|\))([-+])(?=\w|\()", r" \1 ", text).replace("-", "−")
    text = re.sub(r"(?<![a-z])sin\(", "sen(", text).replace("pi", "π").replace("sqrt(", "√(").replace("log(", "ln(")
    return re.sub(r"(?<=\d)\.(?=\d)", ",", text)


def sample(function: Callable[[float], Optional[float]], start: float, end: float, count: int = 241) -> List[Tuple[float, Optional[float]]]:
    count = max(2, min(count, MAX_POINTS))
    step = (end - start) / (count - 1)
    return break_jumps([(start + i * step, function(start + i * step)) for i in range(count)])


def break_jumps(samples: List[Tuple[float, Optional[float]]]) -> List[Tuple[float, Optional[float]]]:
    """
    Parte a linha nas assíntotas (tan, 1/x): dois pontos vizinhos de sinais opostos, ambos muito maiores que o resto,
    não se ligam. Sem isso o gráfico mostra um traço vertical que a função não tem.
    """
    sizes = sorted(abs(y) for _, y in samples if y is not None)
    if len(sizes) < 8:
        return samples
    typical = sizes[len(sizes) // 2] or 1.0
    out = list(samples)
    for i in range(1, len(out)):
        a, b = out[i - 1][1], out[i][1]
        if a is not None and b is not None and a * b < 0 and min(abs(a), abs(b)) > 5 * typical and abs(a - b) > 20 * typical:
            out[i] = (out[i][0], None)
    return out


def derivative(function: Callable[[float], Optional[float]], span: float) -> Callable[[float], Optional[float]]:
    """Derivada numérica (diferença central)."""
    h = max(span, 1e-9) * 1e-5

    def slope(x: float) -> Optional[float]:
        ahead, behind = function(x + h), function(x - h)
        return None if ahead is None or behind is None else (ahead - behind) / (2 * h)

    return slope


def integral(function: Callable[[float], Optional[float]], start: float, end: float, steps: int = 2000) -> Optional[float]:
    """Integral definida pela regra de Simpson; None se a função tiver buraco no intervalo."""
    steps += steps % 2
    h = (end - start) / steps
    total = 0.0
    for i in range(steps + 1):
        value = function(start + i * h)
        if value is None:
            return None
        total += value * (1 if i in (0, steps) else 4 if i % 2 else 2)
    result = total * h / 3
    return 0.0 if abs(result) < 1e-9 else result
