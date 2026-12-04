"""
Calculadora segura para contas ditadas ou digitadas em português.

Avalia somente números e operadores aritméticos por meio da árvore sintática, sem 'eval'.
"""

import ast
import operator
import re
from typing import Optional

_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_WORDS = (
    (r"\bpor cento\b", "%"),
    (r"\b(?:multiplicado por|vezes)\b|(?<=\d)\s*x\s*(?=\d)", "*"),
    (r"\b(?:dividido por|sobre)\b", "/"),
    (r"\bmais\b", "+"),
    (r"\bmenos\b", "-"),
    (r"\belevado a\b|\^", "**"),
)


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _evaluate(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise ValueError("potência grande demais")
        return _OPERATORS[type(node.op)](left, right)
    raise ValueError("expressão não aritmética")


def format_number(value: float) -> str:
    """Formata no padrão brasileiro: 1234567.5 -> '1.234.567,5'."""
    if abs(value) >= 1e15:
        return f"{value:.6g}".replace(".", ",")
    text = f"{round(value, 6):,.6f}".rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


def calculate(expression: str) -> Optional[str]:
    """
    Resolve uma conta em texto normalizado (minúsculo e sem acentos).

    Returns:
        Optional[str]: Resultado formatado, ou None se o texto não for uma conta.
    """
    expr = expression.strip()
    for pattern, symbol in _WORDS:
        expr = re.sub(pattern, f" {symbol} ", expr)
    expr = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", expr)  # separador de milhar
    expr = re.sub(r"(?<=\d),(?=\d)", ".", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*(?:de|do|da)\s+", r"(\1/100)*", expr)
    if not re.search(r"\d\s*\)?\s*[-+*/%]", expr) or not re.fullmatch(r"[\d\s.+\-*/%()]{3,120}", expr):
        return None
    try:
        return format_number(_evaluate(ast.parse(expr.strip(), mode="eval").body))
    except ZeroDivisionError:
        return "indefinido (divisão por zero)"
    except (SyntaxError, ValueError, OverflowError, TypeError, RecursionError):
        return None
