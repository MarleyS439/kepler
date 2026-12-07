"""
Cenas da habilidade de gráficos, no mesmo formato de linhas do KLLM ("sphere: r=2", "z = sin(x)*cos(y)",
"x = cos(t)" / "y = sin(t)" / "z = t/5", "points3d: (1, 2, 3)"). A habilidade calcula as malhas daqui e a janela as
desenha (desktop/scene3d.py).

Interactive plot blocks in answers: a fenced code block tagged `plot` (also `graph`, `chart`, `plot3d`) becomes a
chart in the chat instead of code. One item per line:

    ```plot
    title: Parabola and its tangent
    y = x^2 - 2x
    y = 2x - 4
    x: -2..4
    integral: 0..2
    ```

What a block can hold:
- functions of x (`y = ...`), with `derivative` and `integral: a..b`; points `points: (1, 2), (2, 3.5)`;
- 2D curves `x = cos(t)`, `y = sin(t)` with `t: 0..2pi`, and `circle: r=2`, `ellipse: a=3, b=2`;
- 3D: surfaces `z = sin(x)*cos(y)`, parametric surfaces `x = cos(u)*sin(v)`, `y = ...`, `z = ...` with `u:` and `v:`
  ranges, curves in space `x = cos(t)`, `y = sin(t)`, `z = t/5`, ready-made shapes (`sphere: r=2`, `cube: size=2`,
  `box: w=2, d=1, h=3`, `cylinder: r=1, h=3`, `cone: r=1, h=2`, `torus: R=2, r=0.5`, `helix: r=1, turns=3, h=4`, all
  with an optional `center=(x, y, z)`) and points `points3d: (1, 2, 3), ...`;
- bars `bars: Jan=120, Feb=80`.

The model never writes code that runs: only these functions, checked by mathexpr.
"""
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from skills.plot import solids
from skills.plot.mathexpr import ExprError, Function, constant

PLOT_LANGUAGES = {"plot", "graph", "chart", "plot3d", "plot2d"}
MAX_FUNCTIONS = 6
MAX_OBJECTS = 8
# Formas e sólidos numa cena: objetos montados por partes (uma cadeira, um foguete) precisam de mais
MAX_SHAPES = 24
MAX_BARS = 40
MAX_POINTS = 500
CURVE_SAMPLES = 600

Point3 = Tuple[float, float, float]
Grid = List[List[Optional[Point3]]]

_KEY = re.compile(r"^\s*(?P<key>title|titulo|x|y|z|t|u|v|integral|area|bars|barras|data|dados|points3d|pontos3d|points|pontos|"
                  r"derivative|derivada)\s*(?:(?:from|de|in|em)\s+|[:=]\s*)?(?P<value>.*)$", re.I)
_SHAPE_WORDS = (r"sphere|esfera|cube|cubo|box|caixa|cylinder|cilindro|cone|torus|toro|helix|helice|circle|circulo|ellipse|elipse|"
                + solids.WORDS)
_SHAPE = re.compile(r"^\s*(?P<shape>" + _SHAPE_WORDS + r")\b\s*(?:\((?P<call>[^()]*)\)|:?\s*(?P<args>.*?))\s*$", re.I)
_COMPONENT = re.compile(r"^\s*(?P<axis>[xyz])\s*(?:\(\s*[tuv](?:\s*,\s*[tuv])?\s*\))?\s*=\s*(?P<expr>.+)$", re.I)
# Settings models add on their own and KLLM does not need: skipped instead of failing the block
_IGNORED = re.compile(r"^\s*(?:center|centro|color|colou?rs?|cor|cores|style|estilo|label|legend|legenda|resolution|step|passo|"
                      r"grid|axis|axes|eixos?|type|tipo|kind|width|height)\s*[:=]", re.I)
_SHAPE_NAMES = {"esfera": "sphere", "cubo": "cube", "caixa": "box", "cilindro": "cylinder", "toro": "torus",
                "helice": "helix", "circulo": "circle", "elipse": "ellipse", **solids.NAMES}
# Several shapes on one line, as small models write them: "sphere: r=2, cone: r=1, h=2" -> one shape per line
_NEXT_SHAPE = re.compile(r"\s*(?:[,;]|\s(?:and|e)\s)\s*(?=(?:" + _SHAPE_WORDS + r")\s*[:(])", re.I)


class PlotError(ValueError):
    """The block does not describe a plot KLLM can draw."""


@dataclass
class Surface:
    """Something drawn as a mesh: make(columns, rows) returns the grid of points (None where undefined)."""

    label: str
    make: Callable[[int, int], Grid]
    by_height: bool = False  # colored by height (z = f(x, y)) instead of one color
    group: int = 0  # surfaces of the same object share a color
    resolution: Tuple[int, int] = (40, 40)


@dataclass
class Curve:
    label: str
    points: List[Optional[Tuple[float, ...]]]
    params: List[float]
    group: int = 0

    @property
    def dims(self) -> int:
        return max((len(p) for p in self.points if p), default=2)


@dataclass
class PlotSpec:
    kind: str = "2d"  # "2d" | "3d" | "bars"
    title: str = ""
    functions: List[Function] = field(default_factory=list)
    x_range: Optional[Tuple[float, float]] = None
    y_range: Optional[Tuple[float, float]] = None
    integral: Optional[Tuple[float, float]] = None
    derivative: bool = False
    bars: List[Tuple[str, float]] = field(default_factory=list)
    points: List[Tuple[float, float]] = field(default_factory=list)
    points3d: List[Point3] = field(default_factory=list)
    surfaces: List[Surface] = field(default_factory=list)
    curves: List[Curve] = field(default_factory=list)
    objects: List[str] = field(default_factory=list)  # one name per color group, for the legend


def _fold(text: str) -> str:
    folded = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return folded if len(folded) == len(text) else text


def _number(text: str) -> float:
    try:
        return constant(text.replace("π", "pi"))
    except ExprError as error:
        raise PlotError(str(error)) from error


def _split_range(text: str) -> Optional[Tuple[str, str]]:
    text = _fold(text).strip().strip("[]() ")
    # A step the model sometimes adds ("-2pi..2pi :0.1", "0..10 step 0.5") is not needed
    text = re.sub(r"\s*(?:\bstep\b|\bpasso\b|:)\s*[-+]?[\d.,]+\s*$", "", text, flags=re.I) if ".." in text or "…" in text or " to " in text else text
    parts = re.split(r"\.\.\.?|…|\s+to\s+|\s+ate\s+", text, maxsplit=1, flags=re.I)
    if len(parts) == 2:
        return parts[0], parts[1]
    commas = re.split(r"\s*[,;]\s*", text)
    if len(commas) == 2:
        return commas[0], commas[1]
    return None


def is_range(text: str) -> bool:
    try:
        parse_range(text)
        return True
    except PlotError:
        return False


def parse_range(text: str) -> Tuple[float, float]:
    parts = _split_range(text)
    if not parts:
        raise PlotError(f"not a range: '{text.strip()}' (write it like -3..3)")
    a, b = _number(parts[0]), _number(parts[1])
    if a == b:
        raise PlotError("the range is empty")
    return (min(a, b), max(a, b))


def _bars(text: str) -> List[Tuple[str, float]]:
    bars = []
    for index, item in enumerate(re.split(r"\s*[;,](?!\d)\s*", text.strip())):
        if not item:
            continue
        match = re.fullmatch(r"(?:(?P<label>[^=:]+?)\s*[=:]\s*)?(?P<value>[-+]?\d+(?:[.,]\d+)?)", item.strip())
        if not match:
            raise PlotError(f"not a bar: '{item}' (write it like Jan=120)")
        bars.append(((match["label"] or str(index + 1)).strip(), float(match["value"].replace(",", "."))))
    return bars[:MAX_BARS]


_NUM = r"[-+]?\d+(?:\.\d+)?"


def _points(text: str) -> List[Tuple[float, float]]:
    pairs = re.findall(rf"\(\s*({_NUM})\s*[,;]\s*({_NUM})\s*\)", text)
    if not pairs:
        raise PlotError("write points like (1, 2), (2, 3.5)")
    return [(float(a), float(b)) for a, b in pairs][:MAX_POINTS]


def _points3d(text: str) -> List[Point3]:
    triples = re.findall(rf"\(\s*({_NUM})\s*[,;]\s*({_NUM})\s*[,;]\s*({_NUM})\s*\)", text)
    if not triples:
        raise PlotError("write 3D points like (1, 2, 3), (0, 1, 2)")
    return [(float(a), float(b), float(c)) for a, b, c in triples][:MAX_POINTS]


# Small models name their curves ("y2: x^2", "g(x) = 2x", "derivative: 2x - 2"): the name becomes the label
_LABELED = re.compile(r"^\s*(?P<label>[a-zA-Z][\w']{0,15}(?:\s*\(\s*[xy](?:\s*,\s*y)?\s*\))?)\s*[:=]\s*(?P<expr>.+)$")


def _function(line: str) -> Function:
    try:
        return Function(line)
    except ExprError as error:
        labeled = _LABELED.match(line)
        if labeled:
            try:
                return Function(labeled["expr"], labeled["label"])
            except ExprError:
                pass
        raise PlotError(f"'{line}': {error}") from error


# ---- shapes

def _shape_args(text: str) -> Dict[str, float]:
    """'r=2, center=(1, 0, 0)' or '2' -> {'r': 2, 'cx': 1, 'cy': 0, 'cz': 0} ('size' for a lone number)."""
    args: Dict[str, float] = {}
    center = re.search(r"(?:center|centro|at|em)\s*[=:]?\s*\(([^)]*)\)", text, re.I)
    if center:
        values = [v for v in re.split(r"\s*[,;]\s*", center.group(1).strip()) if v]
        for name, value in zip(("cx", "cy", "cz"), values):
            args[name] = _number(value)
        text = text[:center.start()] + text[center.end():]
    for key, value in re.findall(r"([A-Za-z]+)\s*[=:]\s*([^,;\s]+)", text):
        args[key if key == "R" else key.lower()] = _number(value)
    lone = re.fullmatch(r"\s*([-+\d.,pi*/ ]+?)\s*", re.sub(r"[A-Za-z]+\s*[=:]\s*[^,;\s]+", "", text).strip(" ,;"))
    if lone and lone.group(1).strip():
        args.setdefault("size", _number(lone.group(1)))
    return args


def _get(args: Dict[str, float], *names: str, default: float) -> float:
    for name in names:
        if name in args:
            return abs(args[name])
    return default


def _cube_side(name: str, args: Dict[str, float]) -> float:
    """O lado do cubo como o modelo escrever: size=1, r=0.5 (metade do lado) ou, num cubo, h=1."""
    side = _get(args, "size", "side", "lado", "a", "l", default=0.0)
    if not side and "r" in args:
        side = 2 * abs(args["r"])
    if not side and name == "cube":
        side = _get(args, "h", "w", "d", default=0.0)
    return side or 2.0


def _extent(name: str, args: Dict[str, float]) -> float:
    """How wide a shape is along x, to line shapes up."""
    if name == "torus":
        big = _get(args, "R", "major", default=2.0)
        return 2 * (big + _get(args, "r", "minor", "size", default=big / 4))
    if name in ("cube", "box"):
        return _get(args, "w", "width", "largura", default=_cube_side(name, args))
    if name == "ellipse":
        return 2 * _get(args, "a", "rx", "r", "size", default=1.0)
    return 2 * _get(args, "r", "radius", "raio", "size", default=1.0)


def _grid(fn: Callable[[float, float], Optional[Point3]], u: Tuple[float, float], v: Tuple[float, float]) -> Callable[[int, int], Grid]:
    def make(columns: int, rows: int) -> Grid:
        return [[fn(u[0] + (u[1] - u[0]) * i / (columns - 1), v[0] + (v[1] - v[0]) * j / (rows - 1)) for i in range(columns)]
                for j in range(rows)]
    return make


def _shape(name: str, args: Dict[str, float], group: int, spec: PlotSpec) -> None:
    cx, cy, cz = args.get("cx", 0.0), args.get("cy", 0.0), args.get("cz", 0.0)
    tau = 2 * math.pi
    if name == "sphere":
        r = _get(args, "r", "radius", "raio", "size", default=1.0)
        spec.surfaces.append(Surface("sphere", _grid(lambda u, v: (cx + r * math.cos(u) * math.sin(v), cy + r * math.sin(u) * math.sin(v),
                                                                     cz + r * math.cos(v)), (0, tau), (0, math.pi)), group=group, resolution=(36, 24)))
    elif name == "torus":
        big = _get(args, "R", "major", default=2.0)
        r = _get(args, "r", "minor", "size", default=big / 4)
        spec.surfaces.append(Surface("torus", _grid(lambda u, v: (cx + (big + r * math.cos(v)) * math.cos(u), cy + (big + r * math.cos(v)) * math.sin(u),
                                                                    cz + r * math.sin(v)), (0, tau), (0, tau)), group=group, resolution=(48, 20)))
    elif name in ("cylinder", "cone"):
        r = _get(args, "r", "radius", "raio", "size", default=1.0)
        h = _get(args, "h", "height", "altura", default=2 * r)
        bottom, top = cz - h / 2, cz + h / 2
        tip = 0.0 if name == "cone" else 1.0
        spec.surfaces.append(Surface(name, _grid(lambda u, s: (cx + r * (1 - s * (1 - tip)) * math.cos(u), cy + r * (1 - s * (1 - tip)) * math.sin(u),
                                                              bottom + s * h), (0, tau), (0, 1)), group=group, resolution=(36, 8)))
        caps = [bottom] + ([top] if name == "cylinder" else [])
        for z in caps:
            spec.surfaces.append(Surface(name, _grid(lambda u, s, z=z: (cx + r * s * math.cos(u), cy + r * s * math.sin(u), z), (0, tau), (0, 1)),
                                         group=group, resolution=(36, 4)))
    elif name in ("cube", "box"):
        size = _cube_side(name, args)
        w, d, h = (_get(args, "w", "width", "largura", default=size), _get(args, "d", "depth", "profundidade", default=size),
                   _get(args, "h", "height", "altura", default=size))
        x0, x1, y0, y1, z0, z1 = cx - w / 2, cx + w / 2, cy - d / 2, cy + d / 2, cz - h / 2, cz + h / 2
        faces = [lambda a, b: (x0 + (x1 - x0) * a, y0 + (y1 - y0) * b, z0), lambda a, b: (x0 + (x1 - x0) * a, y0 + (y1 - y0) * b, z1),
                 lambda a, b: (x0 + (x1 - x0) * a, y0, z0 + (z1 - z0) * b), lambda a, b: (x0 + (x1 - x0) * a, y1, z0 + (z1 - z0) * b),
                 lambda a, b: (x0, y0 + (y1 - y0) * a, z0 + (z1 - z0) * b), lambda a, b: (x1, y0 + (y1 - y0) * a, z0 + (z1 - z0) * b)]
        for face in faces:
            spec.surfaces.append(Surface(name, _grid(face, (0, 1), (0, 1)), group=group, resolution=(7, 7)))
    elif name in solids.REGULAR or name in ("pyramid", "prism", "polyhedron"):
        kind = "icosahedron" if name == "polyhedron" else name
        r = _get(args, "r", "radius", "raio", "size", "a", default=1.0)
        height = _get(args, "h", "height", "altura", default=2 * r) if kind in ("pyramid", "prism") else None
        points, faces = solids.solid(kind, r, int(_get(args, "n", "sides", "lados", default=4 if kind == "pyramid" else 6)), height)
        _add_triangles([(cx + x, cy + y, cz + z) for x, y, z in points], faces, kind, group, spec)
    elif name == "helix":
        r = _get(args, "r", "radius", "raio", "size", default=1.0)
        turns = _get(args, "turns", "voltas", "n", default=3.0)
        h = _get(args, "h", "height", "altura", default=4.0)
        params = [tau * turns * i / (CURVE_SAMPLES - 1) for i in range(CURVE_SAMPLES)]
        spec.curves.append(Curve("helix", [(cx + r * math.cos(t), cy + r * math.sin(t), cz - h / 2 + h * t / (tau * turns)) for t in params],
                                 params, group=group))
    elif name in ("circle", "ellipse"):
        a = _get(args, "a", "r", "radius", "raio", "rx", "size", default=1.0)
        b = _get(args, "b", "ry", default=a) if name == "ellipse" else a
        params = [tau * i / (CURVE_SAMPLES - 1) for i in range(CURVE_SAMPLES)]
        pts: List[Optional[Tuple[float, ...]]] = [(cx + a * math.cos(t), cy + b * math.sin(t)) + ((cz,) if "cz" in args else ())
                                                  for t in params]
        spec.curves.append(Curve(name, pts, params, group=group))


def _add_triangles(points: List[Point3], faces: List[List[int]], label: str, group: int, spec: PlotSpec) -> None:
    for a, b, c in solids.triangles(points, faces):
        spec.surfaces.append(Surface(label, solids.triangle(a, b, c), group=group, resolution=(4, 4)))


def _free_solid(kind: str, body: str, group: int, spec: PlotSpec) -> None:
    """Objects written with their own coordinates: polyhedron (hull of the points), mesh, polygon and line."""
    if kind == "mesh":
        if "|" not in body:
            raise solids.SolidError("write the points, then | and the faces, like (0,0,0) (1,0,0) (0,1,0) | 0 1 2")
        point_text, face_text = body.split("|", 1)
        points = [p if len(p) == 3 else (p[0], p[1], 0.0) for p in solids.parse_points(point_text, _number)]
        _add_triangles(points, solids.parse_faces(face_text), kind, group, spec)  # type: ignore[arg-type]
        return
    points = solids.parse_points(body, _number)
    if kind == "polyhedron":
        if len(points[0]) != 3:
            raise solids.SolidError("a solid needs 3D points like (0, 0, 0)")
        _add_triangles(points, solids.hull_faces(points), kind, group, spec)  # type: ignore[arg-type]
        return
    if len(points) < 2:
        raise solids.SolidError("give at least 2 points")
    path = list(points) + ([points[0]] if kind == "polygon" else [])
    sampled: List[Optional[Tuple[float, ...]]] = []
    params: List[float] = []
    for index in range(len(path) - 1):
        a, b = path[index], path[index + 1]
        for step in range(20):
            s = step / 20
            sampled.append(tuple(a[k] + (b[k] - a[k]) * s for k in range(len(a))))
            params.append(index + s)
    sampled.append(tuple(path[-1]))
    params.append(float(len(path) - 1))
    spec.curves.append(Curve(kind, sampled, params, group=group))


# ---- parametric curves and surfaces

def _sample_curve(parts: Dict[str, Function], t_range: Tuple[float, float]) -> Curve:
    params = [t_range[0] + (t_range[1] - t_range[0]) * i / (CURVE_SAMPLES - 1) for i in range(CURVE_SAMPLES)]
    axes = [axis for axis in "xyz" if axis in parts]
    points: List[Optional[Tuple[float, ...]]] = []
    for t in params:
        values = [parts[axis](t=t) for axis in axes]
        points.append(None if any(v is None for v in values) else tuple(values))
    label = ", ".join(f"{axis}(t) = {parts[axis].text}" for axis in axes)
    return Curve(label, points, params)


def _parametric_surface(parts: Dict[str, Function], u: Tuple[float, float], v: Tuple[float, float]) -> Surface:
    def point(a: float, b: float) -> Optional[Point3]:
        values = [parts[axis](u=a, v=b) for axis in "xyz"]
        return None if any(value is None for value in values) else (values[0], values[1], values[2])

    return Surface("parametric surface", _grid(point, u, v), resolution=(36, 28))


def _function_surface(function: Function, x: Tuple[float, float], y: Tuple[float, float]) -> Surface:
    def point(a: float, b: float) -> Optional[Point3]:
        z = function(a, b)
        return None if z is None else (a, b, z)

    return Surface(f"z = {function.text}", _grid(point, x, y), by_height=True, resolution=(40, 40))


def shapes_of(code: str) -> List[Tuple[str, Dict[str, float]]]:
    """The ready-made shapes of a scene and their measures, as written (for questions about them afterwards)."""
    found = []
    for raw in _NEXT_SHAPE.sub("\n", code).splitlines():
        line = raw.split("#", 1)[0].strip().rstrip(";")
        shape = _SHAPE.match(_fold(line))
        if shape:
            group_name = "call" if shape["call"] is not None else "args"
            name = shape["shape"].lower()
            found.append((_SHAPE_NAMES.get(name, name), _shape_args(line[shape.start(group_name):shape.end(group_name)])))
    return found


def parse(code: str) -> PlotSpec:
    spec = PlotSpec()
    ranges: Dict[str, Tuple[float, float]] = {}
    curve_parts: List[Dict[str, Function]] = []
    surface_parts: List[Dict[str, Function]] = []
    shapes: List[Tuple[str, Dict[str, float], str]] = []

    def add_part(store: List[Dict[str, Function]], axis: str, function: Function) -> None:
        # A repeated axis starts the next object ("x = ..., y = ..." then "x = ..." again)
        if not store or axis in store[-1]:
            store.append({})
        store[-1][axis] = function

    free: List[Tuple[str, str]] = []
    for raw in _NEXT_SHAPE.sub("\n", code).splitlines():
        line = raw.split("#", 1)[0].strip().rstrip(";")
        if not line or _IGNORED.match(_fold(line)):
            continue
        folded = _fold(line)
        loose = solids.FREE.match(folded)
        if loose:
            if len(free) + len(shapes) >= MAX_SHAPES:
                continue
            kind = loose["kind"].lower()
            free.append((solids.FREE_NAMES.get(kind, kind), line[loose.start("body"):]))
            continue
        shape = _SHAPE.match(folded)
        if shape and len(free) + len(shapes) >= MAX_SHAPES:
            continue
        if shape:
            name = shape["shape"].lower()
            group_name = "call" if shape["call"] is not None else "args"
            args_text = line[shape.start(group_name):shape.end(group_name)]
            shapes.append((_SHAPE_NAMES.get(name, name), _shape_args(args_text), line))
            continue
        component = _COMPONENT.match(line)
        if component:
            axis = component["axis"].lower()
            value = component["expr"]
            if not (axis in "xy" and is_range(value)):
                try:
                    function = Function(value)
                except ExprError as error:
                    raise PlotError(f"'{line}': {error}") from error
                if function.variables & {"u", "v"}:
                    add_part(surface_parts, axis, function)
                    continue
                if "t" in function.variables:
                    add_part(curve_parts, axis, function)
                    continue
        key = _KEY.match(folded)
        name = key["key"].lower() if key else ""
        value = line[key.start("value"):].strip() if key else ""
        # "y = x^2" is a function, "y: -1..1" a range
        if name in ("x", "y", "z", "t", "u", "v") and value and not is_range(value):
            name = ""
        if name in ("title", "titulo"):
            # Models sometimes put LaTeX in the title; a label shows plain text
            spec.title = re.sub(r"\\[()\[\]]|\$", "", value).strip()
        elif name in ("x", "y", "t", "u", "v"):
            ranges[name] = parse_range(value)
        elif name == "z":
            continue  # a z range is not needed: the surface fits its own height
        elif name in ("integral", "area"):
            spec.integral = parse_range(value) if value else (math.nan, math.nan)
        elif name in ("derivative", "derivada"):
            if re.search(r"[xy]", value):
                # "derivative: 2x - 2" is a curve named derivative, not the switch
                spec.functions.append(_function(line))
            else:
                spec.derivative = _fold(value.lower()) not in ("false", "no", "nao", "0")
        elif name in ("bars", "barras", "data", "dados"):
            spec.bars = _bars(value)
        elif name in ("points3d", "pontos3d"):
            spec.points3d = _points3d(value)
        elif name in ("points", "pontos"):
            spec.points = _points(value)
        elif len(spec.functions) < MAX_FUNCTIONS:
            spec.functions.append(_function(line))

    spec.x_range, spec.y_range = ranges.get("x"), ranges.get("y")
    t_range = ranges.get("t", (0.0, 2 * math.pi))
    u_range, v_range = ranges.get("u", (0.0, 2 * math.pi)), ranges.get("v", (0.0, math.pi))

    # Shapes written without a position (small models rarely give one) are lined up along x instead of overlapping
    loose = [args for _name, args, _line in shapes if not {"cx", "cy", "cz"} & set(args)]
    if len(loose) > 1:
        widths = [_extent(name, args) for name, args, _line in shapes if args in loose]
        gap = max(widths) * 0.4
        x = -(sum(widths) + gap * (len(widths) - 1)) / 2
        for args, width in zip(loose, widths):
            args["cx"] = x + width / 2
            x += width + gap

    # Objects: each one gets a color group, in the order written
    group = 0
    for name, args, _line in shapes:
        before = len(spec.surfaces), len(spec.curves)
        _shape(name, args, group, spec)
        if (len(spec.surfaces), len(spec.curves)) != before:
            spec.objects.append(name)
            group += 1
    for kind, body in free:
        try:
            _free_solid(kind, body, group, spec)
        except solids.SolidError as error:
            raise PlotError(f"{kind}: {error}") from error
        spec.objects.append(kind)
        group += 1
    for parts in curve_parts[:MAX_OBJECTS]:
        if not {"x", "y"} <= set(parts):
            raise PlotError("a curve needs x = ... and y = ... (and z = ... in 3D), all using t")
        curve = _sample_curve(parts, t_range)
        curve.group = group
        spec.curves.append(curve)
        spec.objects.append(curve.label)
        group += 1
    for parts in surface_parts[:MAX_OBJECTS]:
        if set(parts) != {"x", "y", "z"}:
            raise PlotError("a parametric surface needs x = ..., y = ... and z = ..., using u and v")
        surface = _parametric_surface(parts, u_range, v_range)
        surface.group = group
        spec.surfaces.append(surface)
        spec.objects.append(surface.label)
        group += 1

    surface_functions = [f for f in spec.functions if "y" in f.variables or re.match(r"\s*(?:z\s*=|f\s*\(\s*x\s*,\s*y\s*\))", f.text, re.I)]
    three_d = bool(surface_functions or spec.surfaces or spec.points3d or any(c.dims == 3 for c in spec.curves))
    if spec.bars:
        spec.kind = "bars"
    elif three_d:
        spec.kind = "3d"
        spec.functions = surface_functions[:2]
        spec.x_range = spec.x_range or (-3.0, 3.0)
        spec.y_range = spec.y_range or (-3.0, 3.0)
        for function in spec.functions:
            surface = _function_surface(function, spec.x_range, spec.y_range)
            surface.group = group
            spec.surfaces.append(surface)
            group += 1
        # A 2D curve (a circle) in a 3D scene lies on the floor, z = 0
        for curve in spec.curves:
            curve.points = [p if p is None or len(p) == 3 else (p[0], p[1], 0.0) for p in curve.points]
    elif not spec.functions and not spec.points and not spec.curves:
        raise PlotError("nothing to draw: write a function such as y = x^2, a shape such as sphere: r=1, or a curve")
    if spec.kind == "2d":
        if not spec.x_range:
            xs = [p[0] for p in spec.points] + [p[0] for c in spec.curves for p in c.points if p]
            trig = any(re.search(r"\b(?:sin|cos|tan)\b", f.source) for f in spec.functions)
            if xs and not spec.functions and min(xs) < max(xs):
                pad = (max(xs) - min(xs)) * 0.08
                spec.x_range = (min(xs) - pad, max(xs) + pad)
            else:
                spec.x_range = (-2 * math.pi, 2 * math.pi) if trig else (-10.0, 10.0)
        if spec.integral and math.isnan(spec.integral[0]):
            spec.integral = spec.x_range
    return spec
