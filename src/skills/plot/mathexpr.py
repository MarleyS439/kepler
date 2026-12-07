"""
Funções com várias variáveis (x, y, t, u, v) para as cenas 3D: "sin(x)*cos(y)", "cos(u)*sin(v)", "t/5".
Mesmo avaliador do KLLM: árvore sintática conferida, sem eval de texto livre. (expr.py, só com x, atende os gráficos 2D.)

Math functions written the way people write them, evaluated safely.

There is no eval of free text: the expression is parsed into a syntax tree and only numbers, the variables x and y,
pi, e, arithmetic and a short list of one-argument math functions get through. A point outside the domain (log of a
negative number, division by zero) becomes a gap in the plot instead of an error.
"""
import ast
import math
import re
from typing import Callable, List, Optional, Sequence, Tuple

FUNCTIONS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "exp": math.exp, "log": math.log, "log10": math.log10,
    "log2": math.log2, "sqrt": math.sqrt, "abs": abs, "floor": math.floor, "ceil": math.ceil,
}
CONSTANTS = {"pi": math.pi, "e": math.e}
# x and y for functions; t for curves; u and v for parametric surfaces
VARIABLES = ("x", "y", "t", "u", "v")
# Portuguese and symbolic spellings, mapped to the names above
_ALIASES = (
    (r"(?<![a-z])sen(?![a-z])", "sin"), (r"(?<![a-z])tg(?![a-z])", "tan"), (r"(?<![a-z])ln(?![a-z])", "log"),
    (r"(?<![a-z])arc(?:sen|sin)(?![a-z])", "asin"), (r"(?<![a-z])arccos(?![a-z])", "acos"),
    (r"(?<![a-z])arc(?:tg|tan)(?![a-z])", "atan"), (r"(?<![a-z])(?:raiz|root)(?: quadrada)?(?: de)?(?![a-z])", "sqrt"),
)
_NAMES = r"sinh|cosh|tanh|asin|acos|atan|sin|cos|tan|exp|log10|log2|log|sqrt|abs|floor|ceil"
# "sin x", "log 2x": a function without parentheses applies to the term right after it
_BARE_CALL = re.compile(rf"(?<![a-z])({_NAMES})\s+(\d*\.?\d*[xytuv]|\d+(?:\.\d+)?|pi)\b")
_SYMBOLS = str.maketrans({"²": "^2", "³": "^3", "⁴": "^4", "π": "pi", "×": "*", "·": "*", "÷": "/", "−": "-", "–": "-"})
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([a-z][a-z0-9]*)|(\*\*|[-+*/^()]))")
LIMIT = 1e12


def constant(text: str) -> float:
    """A number written as an expression: '2pi', 'pi/2', '-3,5', 'sqrt(2)'."""
    function = Function(text)
    if function.variables:
        raise ExprError(f"'{text.strip()}' is not a number")
    value = function()
    if value is None:
        raise ExprError(f"'{text.strip()}' is not a number")
    return value


class ExprError(ValueError):
    """The text is not a function of x (and y) that KLLM can plot."""


def _tokens(text: str) -> List[str]:
    tokens, index = [], 0
    while index < len(text):
        match = _TOKEN.match(text, index)
        if not match or match.end() == index:
            if text[index:].strip():
                raise ExprError(f"unexpected '{text[index:].strip()[:10]}'")
            break
        number, name, op = match.groups()
        if name and name not in FUNCTIONS and name not in CONSTANTS and name not in VARIABLES:
            # Known names written together: "xy", "2xsin(x)", "pix"
            parts = re.findall(rf"{_NAMES}|pi|x|y|t|u|v|e", name)
            if "".join(parts) != name:
                raise ExprError(f"unknown name '{name}'")
            tokens.extend(parts)
        else:
            tokens.append(number or name or op)
        index = match.end()
    return tokens


def normalize(text: str) -> str:
    """'f(x) = 2x² + 3sen(x)' -> '2*x**2+3*sin(x)'."""
    text = text.strip().lower().translate(_SYMBOLS)
    text = re.sub(r"^\s*(?:[fgh]\s*\(\s*[xytuv](?:\s*,\s*[xytuv])?\s*\)|[yz])\s*=", "", text)
    text = re.sub(r"√\s*\(", "sqrt(", text)
    text = re.sub(r"√\s*([a-z0-9.]+)", r"sqrt(\1)", text)
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    for pattern, name in _ALIASES:
        text = re.sub(pattern, name, text)
    text = _BARE_CALL.sub(r"\1(\2)", text)
    out: List[str] = []
    for token in _tokens(text):
        # Implicit multiplication: 2x, 3(x+1), x(x-1), (x+1)(x-1), 2pi, xy
        if out and (out[-1][0].isdigit() or out[-1] in (*VARIABLES, ")", "pi", "e")) and (token[0].isalnum() or token == "("):
            out.append("*")
        out.append("**" if token == "^" else token)
    return "".join(out)


def _check(node: ast.AST) -> None:
    if isinstance(node, ast.Expression):
        return _check(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return None
    if isinstance(node, ast.Name) and (node.id in VARIABLES or node.id in CONSTANTS):
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _check(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod)):
        _check(node.left)
        return _check(node.right)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS
            and len(node.args) == 1 and not node.keywords):
        return _check(node.args[0])
    raise ExprError("only numbers, x, y, arithmetic and math functions such as sin, cos, log and sqrt are allowed")


class Function:
    """A checked expression: call it with x (and y)."""

    def __init__(self, text: str, label: str = ""):
        self.text = text.strip()
        self.label = label.strip()
        self.source = normalize(text)
        if not self.source:
            raise ExprError("empty expression")
        try:
            tree = ast.parse(self.source, mode="eval")
        except SyntaxError as error:
            raise ExprError("incomplete expression") from error
        _check(tree)
        # Numbers as floats: 9^9^9 overflows at once instead of building a gigantic integer
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and type(node.value) is int:
                node.value = float(node.value)
        self.variables = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id in VARIABLES}
        self._code = compile(tree, "<function>", "eval")
        self._scope = {"__builtins__": {}, **FUNCTIONS, **CONSTANTS}

    def __call__(self, x: float = 0.0, y: float = 0.0, t: float = 0.0, u: float = 0.0, v: float = 0.0) -> Optional[float]:
        try:
            value = eval(self._code, self._scope, {"x": x, "y": y, "t": t, "u": u, "v": v})  # noqa: S307 - checked in _check
        except (ArithmeticError, ValueError, TypeError):
            return None
        if isinstance(value, complex) or not math.isfinite(value) or abs(value) > LIMIT:
            return None
        return float(value)


def pretty(source: str) -> str:
    """'2*x**2-3*sin(x)' -> '2x² − 3sin(x)', for labels."""
    text = re.sub(r"\*\*(\d)(?![\d.])", lambda m: "⁰¹²³⁴⁵⁶⁷⁸⁹"[int(m.group(1))], source)
    text = text.replace("**", "^")
    text = re.sub(r"(\d)\*(?=[a-z(])", r"\1", text).replace("*", "·")
    text = re.sub(r"(?<=[\w)])([-+])(?=[\w(])", r" \1 ", text).replace("-", "−")
    return text.replace("pi", "π").replace("sqrt(", "√(")


def sample(function: Callable[[float], Optional[float]], start: float, end: float, count: int) -> List[Tuple[float, Optional[float]]]:
    count = max(2, count)
    step = (end - start) / (count - 1)
    return break_jumps([(start + i * step, function(start + i * step)) for i in range(count)])


def break_jumps(samples: Sequence[Tuple[float, Optional[float]]]) -> List[Tuple[float, Optional[float]]]:
    """
    Split the line at asymptotes (tan, 1/x): neighbours with opposite signs, both much larger than the rest, are not
    joined. Without this the plot shows a vertical stroke the function does not have.
    """
    out = list(samples)
    sizes = sorted(abs(y) for _x, y in out if y is not None)
    if len(sizes) < 8:
        return out
    typical = sizes[len(sizes) // 2] or 1.0
    for i in range(1, len(out)):
        a, b = out[i - 1][1], out[i][1]
        if a is not None and b is not None and a * b < 0 and min(abs(a), abs(b)) > 5 * typical and abs(a - b) > 20 * typical:
            out[i] = (out[i][0], None)
    return out


def integral(function: Callable[[float], Optional[float]], start: float, end: float, steps: int = 2000) -> Optional[float]:
    """Definite integral by Simpson's rule; None when the function has a gap or an asymptote in the interval."""
    if any(y is None for _x, y in sample(function, start, end, 400)):
        return None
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
