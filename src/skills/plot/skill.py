"""
Gráficos: "plote x² - 2x de 0 a 10", "gráfico de sen(x) com a derivada", "gráfico dos gastos: 120, 80, 200".

Na janela, o gráfico vira um cartão interativo desenhado com QtQuick Shapes (passe o mouse para ver os valores, role
para dar zoom); no terminal, um gráfico em braille. O modelo nunca escreve código: passa só a função e o intervalo, ou
os valores, e o Kepler calcula os pontos com o avaliador seguro de expr.py.
"""

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from actions.calculator import format_number
from skills.base import Skill
from skills.plot import expr

MAX_SERIES = 4
MAX_BARS = 24


def _number(value: Any, default: float) -> float:
    try:
        return float(str(value).replace(",", ".")) if value not in (None, "") else default
    except ValueError:
        return default


def _numbers(value: Any) -> List[float]:
    """'120, 80; 200' ou [120, 80, 200] -> [120.0, 80.0, 200.0]. Aceita 1.234,5 no padrão brasileiro."""
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        items = re.findall(r"-?\d[\d.]*(?:,\d+)?", str(value or ""))
    numbers = []
    for item in items:
        item = item.strip()
        if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?", item):
            item = item.replace(".", "")
        try:
            numbers.append(float(item.replace(",", ".")))
        except ValueError:
            continue
    return numbers


def _labels(value: Any) -> List[str]:
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value]
    return [part.strip() for part in re.split(r"[;,]", str(value or "")) if part.strip()]


def _fmt(value: float) -> str:
    return format_number(round(value, 4 if abs(value) < 10 else 2))


def _points(samples: Sequence[Tuple[float, Optional[float]]]) -> List[Optional[List[float]]]:
    return [None if y is None else [round(x, 6), round(y, 6)] for x, y in samples]


def braille(series: Sequence[Sequence[Tuple[float, Optional[float]]]], width: int = 56, height: int = 12) -> str:
    """Gráfico de linhas em caracteres braille (2×4 pontos por caractere), para o terminal."""
    values = [(x, y) for line in series for x, y in line if y is not None]
    if not values:
        return ""
    x0, x1 = min(v[0] for v in values), max(v[0] for v in values)
    y0, y1 = min(v[1] for v in values), max(v[1] for v in values)
    if y1 - y0 < 1e-12:
        y0, y1 = y0 - 1, y1 + 1
    cols, rows = width * 2, height * 4
    grid = [[0] * width for _ in range(height)]
    bits = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
    for line in series:
        last = None
        for x, y in line:
            if y is None:
                last = None
                continue
            point = (round((x - x0) / (x1 - x0 or 1) * (cols - 1)), round((y1 - y) / (y1 - y0) * (rows - 1)))
            steps = max(1, abs(point[0] - last[0]), abs(point[1] - last[1])) if last else 1
            for step in range(steps + 1 if last else 1):
                px = round(last[0] + (point[0] - last[0]) * step / steps) if last else point[0]
                py = round(last[1] + (point[1] - last[1]) * step / steps) if last else point[1]
                grid[py // 4][px // 2] |= bits[py % 4][px % 2]
            last = point
    lines = ["".join(chr(0x2800 + cell) if cell else " " for cell in row) for row in grid]
    label = max(len(_fmt(y1)), len(_fmt(y0)))
    out = [f"{_fmt(y1).rjust(label)} ┤{lines[0]}"] + [f"{'':>{label}} │{line}" for line in lines[1:-1]]
    out.append(f"{_fmt(y0).rjust(label)} ┤{lines[-1]}")
    out.append(f"{'':>{label}} └{_fmt(x0)}{_fmt(x1).rjust(width - len(_fmt(x0)))}")
    return "\n".join(out)


class PlotSkill(Skill):
    """Desenha gráficos de funções e de valores."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        return "plot"

    @property
    def description(self) -> str:
        return ("Desenha um gráfico interativo na conversa. 'function': funções de x em 'expression' (várias separadas "
                "por ';'), de x_min a x_max; derivative=true mostra a derivada e integral=true pinta a área e calcula a "
                "integral. 'data': valores numéricos em 'values', com 'labels' (barras). Para explicar cálculo, plote um exemplo.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["function", "data"], "description": "Função de x ou valores."},
                "expression": {"type": "string", "description": "Função de x, como 'x^2 - 2x' ou 'sin(x); cos(x)'."},
                "x_min": {"type": "number", "description": "Começo do intervalo de x."},
                "x_max": {"type": "number", "description": "Fim do intervalo de x."},
                "derivative": {"type": "boolean", "description": "Mostrar também a derivada."},
                "integral": {"type": "boolean", "description": "Pintar a área e calcular a integral de x_min a x_max."},
                "values": {"type": "string", "description": "Valores separados por vírgula, como '120, 80, 200'."},
                "labels": {"type": "string", "description": "Nomes dos valores, separados por vírgula."},
                "title": {"type": "string", "description": "Título do gráfico."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        if str(kwargs.get("action") or "function") == "data" or (kwargs.get("values") and not kwargs.get("expression")):
            return self._data(kwargs)
        return self._function(kwargs)

    # ---- funções de x

    def _function(self, args: Dict[str, Any]) -> str:
        texts = [part.strip() for part in str(args.get("expression") or "").split(";") if part.strip()][:MAX_SERIES]
        if not texts:
            return "Qual função você quer ver? Por exemplo: \"plote x² - 2x de 0 a 10\"."
        default = nice_range(" ".join(texts))
        start, end = _number(args.get("x_min"), default[0]), _number(args.get("x_max"), default[1])
        if start > end:
            start, end = end, start
        if end - start < 1e-9:
            start, end = start - 5, end + 5
        compiled = []
        for text in texts:
            try:
                compiled.append(expr.compile_function(text))
            except expr.ExprError as error:
                return f"Não consegui desenhar \"{text}\": {error}"
        series, lines, curves = [], [], []
        for source, function in compiled:
            name = f"f(x) = {expr.pretty(source)}" if len(compiled) == 1 else expr.pretty(source)
            samples = expr.sample(function, start, end)
            valid = [(x, y) for x, y in samples if y is not None]
            if not valid:
                return f"{name} não tem valores reais entre {_fmt(start)} e {_fmt(end)}."
            series.append({"name": name, "points": _points(samples), "role": "function"})
            curves.append(samples)
            low, high = min(valid, key=lambda p: p[1]), max(valid, key=lambda p: p[1])
            line = f"{name}, de x = {_fmt(start)} a {_fmt(end)}: mínimo {_fmt(low[1])} em x = {_fmt(low[0])}, máximo {_fmt(high[1])} em x = {_fmt(high[0])}"
            if len(valid) < len(samples):
                line += " (com trechos fora do domínio)"
            lines.append(line + ".")
        shade = None
        source, function = compiled[0]
        if args.get("derivative") in (True, "true", "sim", 1):
            slope = expr.derivative(function, end - start)
            samples = expr.sample(slope, start, end)
            series.append({"name": "derivada f′(x)", "points": _points(samples), "role": "derivative"})
            curves.append(samples)
            lines.append("A derivada f′(x), em tracejado, é a inclinação da curva em cada ponto: positiva onde f sobe, "
                         "negativa onde desce e zero nos pontos de mínimo e máximo.")
        if args.get("integral") in (True, "true", "sim", 1):
            # Com a linha partida (assíntota) dentro do intervalo, a área é infinita: não há integral
            area = None if any(y is None for _, y in curves[0]) else expr.integral(function, start, end)
            if area is None:
                lines.append(f"A integral de {_fmt(start)} a {_fmt(end)} não existe: a função tem um buraco no intervalo.")
            else:
                shade = {"from": start, "to": end, "value": area}
                lines.append(f"A integral de {_fmt(start)} a {_fmt(end)} é ≈ {_fmt(area)}: a área pintada, com o que fica "
                             "abaixo do eixo x contando como negativo.")
        title = str(args.get("title") or "").strip() or ("Gráfico" if len(compiled) > 1 else series[0]["name"])
        text = "\n".join(lines)
        self._emit({"kind": "line", "title": title, "series": series, "shade": shade, "summary": text}, text)
        return text + self._terminal(curves)

    # ---- valores

    def _data(self, args: Dict[str, Any]) -> str:
        values = _numbers(args.get("values"))[:MAX_BARS]
        if not values:
            return "Quais valores? Por exemplo: \"gráfico dos gastos: 120, 80, 200\"."
        labels = _labels(args.get("labels"))
        labels = (labels + [str(i + 1) for i in range(len(labels), len(values))])[:len(values)]
        title = str(args.get("title") or "").strip() or "Valores"
        total = sum(values)
        top = max(range(len(values)), key=values.__getitem__)
        text = (f"{title}: {len(values)} valores, total {_fmt(total)}, média {_fmt(total / len(values))}. "
                f"O maior é {labels[top]} ({_fmt(values[top])}).")
        self._emit({"kind": "bar", "title": title, "bars": [{"label": l, "value": v} for l, v in zip(labels, values)],
                    "summary": text}, text)
        if self._window():
            return text
        width = max(len(l) for l in labels)
        peak = max(abs(v) for v in values) or 1
        rows = [f"{l.ljust(width)} {'█' * max(1, round(abs(v) / peak * 30))} {_fmt(v)}" for l, v in zip(labels, values)]
        return text + "\n```\n" + "\n".join(rows) + "\n```"

    # ---- saída

    @staticmethod
    def _window() -> bool:
        from ui import events

        return events.active()

    def _emit(self, chart: Dict[str, Any], text: str) -> None:
        from ui import events

        if events.active():
            events.emit("chart", text="", title=chart.pop("title"), chart=chart)

    def _terminal(self, curves: List[Sequence[Tuple[float, Optional[float]]]]) -> str:
        if self._window():
            return ""
        drawing = braille(curves)
        return f"\n```\n{drawing}\n```" if drawing else ""


def nice_range(text: str) -> Tuple[float, float]:
    """Intervalo padrão: [-10, 10], ou [0, 2π] para trigonométricas sozinhas."""
    return (-2 * math.pi, 2 * math.pi) if re.search(r"\b(?:sen|sin|cos|tg|tan)\b", text) else (-10.0, 10.0)
