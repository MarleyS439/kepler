"""
Gráficos: "plote x² - 2x de 0 a 10", "gráfico de sen(x) com a derivada", "gráfico dos gastos: 120, 80, 200".

Na janela, o gráfico vira um cartão interativo desenhado com QtQuick Shapes (passe o mouse para ver os valores, role
para dar zoom); no terminal, um gráfico em braille. O modelo nunca escreve código: passa só a função e o intervalo, ou
os valores, e o Kepler calcula os pontos com o avaliador seguro de expr.py.
"""

import math
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from actions.calculator import format_number
from skills.base import Skill
from skills.plot import expr

MAX_SERIES = 4
MAX_BARS = 24
# O que acabou de ser desenhado, para "calcule a área dessa esfera" e "faz agora em 3D" (vale por 10 minutos)
REMEMBER_SECONDS = 600
last_shapes: List[Tuple[str, Dict[str, float]]] = []
last_function: Dict[str, Any] = {}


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
                "integral. 'data': valores numéricos em 'values', com 'labels' (barras). 'scene': objetos 3D em 'scene', "
                "um por linha: 'sphere: r=2', 'cube: size=2', 'box: w=2, d=1, h=3', 'cylinder: r=1, h=3', 'cone: r=1, h=2', "
                "'torus: R=2, r=0.5', 'helix: r=1, turns=3', 'pyramid: n=4, h=2', 'prism: n=6', 'dodecahedron' (center=(x, y, z) "
                "opcional), qualquer objeto por pontos: 'polyhedron: (0,0,0) (2,0,0) (0,2,0) (0,0,2)' (o sólido em volta), "
                "'mesh: pontos | 0 1 2, 0 2 3' (faces pelos números dos pontos), 'polygon: (0,0) (2,0) (1,1)' e 'line: ...'; "
                "superfícies 'z = sin(x)*cos(y)', "
                "curvas 'x = cos(t)' / 'y = sin(t)' / 'z = t/5' com 't: 0..6pi' e 'points3d: (1, 2, 3)'. "
                "'calculate': contas em 'expression', com as variáveis antes ('a=3; b=10; (a+b)/sqrt(a)'). "
                "Para explicar cálculo ou geometria, desenhe um exemplo.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["function", "data", "scene", "calculate"], "description": "Função de x, valores, cena 3D ou conta."},
                "scene": {"type": "string", "description": "Cena 3D, um item por linha, como 'sphere: r=2' ou 'z = x^2 - y^2'."},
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
        if str(kwargs.get("action") or "") == "calculate":
            return self._calculate(kwargs)
        if str(kwargs.get("action") or "") == "scene" or (kwargs.get("scene") and not kwargs.get("expression")):
            return self._scene(kwargs)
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
                # Começa com "Erro" para o modelo receber de volta e corrigir a chamada, em vez de virar a resposta
                return (f"Erro: não consegui desenhar \"{text}\": {error} Em 'expression' vai só a fórmula em x, com "
                        "números, + - * / ^ e as funções sin, cos, tan, sinh, cosh, tanh, exp, log, sqrt e abs.")
        last_function.clear()
        last_function.update(text=texts[0], at=time.monotonic())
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

    # ---- contas

    def _calculate(self, args: Dict[str, Any]) -> str:
        """'a=3; b=10; (a+b)/sqrt(a)' -> cada valor e o resultado, pelo avaliador seguro."""
        from actions import algebra
        from core.evaluation import fold

        parts = [p.strip() for p in re.split(r"[;\n]", str(args.get("expression") or "")) if p.strip()]
        if not parts:
            return "Qual conta? Por exemplo: 'a=3; b=10; (a+b)/2'."
        *definitions, expression = parts
        sentence = (f"se {', '.join(definitions)}, quanto e {expression}" if definitions else f"calcule {expression}")
        answer = algebra.solve(fold(sentence))
        if answer is None:
            try:
                return f"{expression} = {_fmt(algebra.evaluate(fold(expression)))}"
            except ValueError as error:
                return f"Não consegui calcular \"{expression}\": {error}"
        return answer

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

    # ---- cenas 3D

    def _scene(self, args: Dict[str, Any]) -> str:
        from skills.plot import scene

        text = str(args.get("scene") or args.get("expression") or "").replace(";", "\n").strip()
        if not text:
            return "O que você quer ver em 3D? Por exemplo: \"desenhe uma esfera de raio 2\" ou \"plote z = x² - y²\"."
        try:
            spec = scene.parse(text)
        except scene.PlotError as error:
            return (f"Não consegui montar a cena: {error}. Escreva um objeto por linha, como 'sphere: r=2', "
                    "'cone: r=1, h=2' ou 'z = x^2 - y^2'.")
        shapes = scene.shapes_of(text)
        if shapes:
            last_shapes[:] = [(name, args, time.monotonic()) for name, args in shapes]
        if spec.kind == "bars":
            return self._data({"values": "; ".join(str(v) for _l, v in spec.bars), "labels": ", ".join(l for l, _v in spec.bars),
                               "title": spec.title})
        top = False
        if spec.kind == "2d":
            if not spec.curves:
                # Só funções de x: o gráfico 2D de sempre
                return self._function({"expression": "; ".join(f.text for f in spec.functions), "x_min": spec.x_range[0],
                                       "x_max": spec.x_range[1], "derivative": spec.derivative, "integral": bool(spec.integral),
                                       "title": spec.title})
            # Curvas planas (círculo, x(t) e y(t)) entram na cena 3D no chão, vistas de cima
            for curve in spec.curves:
                curve.points = [p if p is None or len(p) == 3 else (p[0], p[1], 0.0) for p in curve.points]
            top = True
        payload = scene_payload(spec, top)
        summary = describe_scene(spec)
        if self._window():
            from ui import events

            events.emit("chart", text="", title=spec.title or str(args.get("title") or "").strip() or payload["name"], chart=payload)
            return summary
        drawing = scene_braille(payload)
        return summary + (f"\n```\n{drawing}\n```" if drawing else "")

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


SHAPE_NAMES = {"sphere": "esfera", "cube": "cubo", "box": "caixa", "cylinder": "cilindro", "cone": "cone", "torus": "toro",
               "helix": "hélice", "circle": "círculo", "ellipse": "elipse", "parametric surface": "superfície paramétrica",
               "tetrahedron": "tetraedro", "octahedron": "octaedro", "icosahedron": "icosaedro", "pyramid": "pirâmide",
               "dodecahedron": "dodecaedro", "prism": "prisma", "polyhedron": "poliedro", "mesh": "malha", "polygon": "polígono",
               "line": "linha"}


def _round(point: Optional[Sequence[float]]) -> Optional[List[float]]:
    return None if point is None else [round(v, 4) for v in point]


def scene_payload(spec: Any, top: bool = False) -> Dict[str, Any]:
    """A cena para a janela: malhas (fina e grossa, para girar sem engasgar), curvas, pontos e nomes."""
    surfaces = []
    for surface in spec.surfaces:
        columns, rows = surface.resolution
        surfaces.append({"group": surface.group, "byHeight": surface.by_height,
                         "fine": [[_round(p) for p in row] for row in surface.make(columns, rows)],
                         "coarse": [[_round(p) for p in row] for row in surface.make(max(4, columns // 2), max(3, rows // 2))]})
    curves = [{"group": c.group, "points": [_round(p) for p in c.points], "params": [round(t, 4) for t in c.params]} for c in spec.curves]
    names = [SHAPE_NAMES.get(o, o) for o in spec.objects] + [f"z = {f.text.split('=')[-1].strip()}" for f in spec.functions]
    return {"kind": "scene", "surfaces": surfaces, "curves": curves, "points": [list(p) for p in spec.points3d],
            "objects": names, "top": top, "name": " · ".join(names[:4]) or "Cena 3D"}


def describe_scene(spec: Any) -> str:
    """O que foi desenhado, em texto, para a resposta e para a voz."""
    names = [SHAPE_NAMES.get(o, o) for o in spec.objects]
    parts = []
    if names:
        parts.append(", ".join(names))
    for function in spec.functions:
        parts.append(f"a superfície z = {function.text.split('=')[-1].strip()}")
    if spec.points3d:
        parts.append(f"{len(spec.points3d)} pontos")
    points = [p for s in spec.surfaces for row in s.make(12, 12) for p in row if p] + [p for c in spec.curves for p in c.points if p]
    points += list(spec.points3d)
    text = "Desenhei em 3D: " + "; ".join(parts) + "." if parts else "Desenhei a cena 3D."
    if points:
        low = [min(p[k] for p in points) for k in range(3)]
        high = [max(p[k] for p in points) for k in range(3)]
        text += " Vai de " + ", ".join(f"{axis} = {_fmt(a)} a {_fmt(b)}" for axis, a, b in zip("xyz", low, high)) + "."
    return text


def scene_braille(payload: Dict[str, Any], width: int = 48, height: int = 14) -> str:
    """No terminal: os vértices da cena projetados (vista inclinada), em braille."""
    points = [p for s in payload["surfaces"] for row in s["coarse"] for p in row if p]
    points += [p for c in payload["curves"] for p in c["points"][::4] if p] + payload["points"]
    if not points:
        return ""
    azimuth, elevation = (0.0, math.pi / 2) if payload.get("top") else (math.radians(-50), math.radians(25))
    ca, sa, ce, se = math.cos(azimuth), math.sin(azimuth), math.cos(elevation), math.sin(elevation)
    flat = [((x * ca - y * sa), (z * ce - (x * sa + y * ca) * se)) for x, y, z in points]
    x0, x1 = min(p[0] for p in flat), max(p[0] for p in flat)
    y0, y1 = min(p[1] for p in flat), max(p[1] for p in flat)
    cols, rows = width * 2, height * 4
    # Os pontos braille são quase quadrados: a mesma escala nos dois eixos mantém a esfera redonda
    span = max(x1 - x0, (y1 - y0) * (cols - 1) / (rows - 1), 1e-9)
    grid = [[0] * width for _ in range(height)]
    bits = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
    for x, y in flat:
        col = int((x - x0) / span * (cols - 1))
        row = int((y1 - y) / span * (cols - 1))
        if 0 <= row < rows and 0 <= col < cols:
            grid[row // 4][col // 2] |= bits[row % 4][col % 2]
    lines = ["".join(chr(0x2800 + c) if c else " " for c in row).rstrip() for row in grid]
    return "\n".join(line for line in lines if line.strip() or line is lines[0])


def nice_range(text: str) -> Tuple[float, float]:
    """Intervalo padrão: [-10, 10], ou [0, 2π] para trigonométricas sozinhas."""
    return (-2 * math.pi, 2 * math.pi) if re.search(r"\b(?:sen|sin|cos|tg|tan)\b", text) else (-10.0, 10.0)
