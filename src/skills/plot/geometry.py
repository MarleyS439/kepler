"""
Área e volume das formas, calculados aqui: "calcule a área dessa esfera", "volume de um cilindro de raio 2 e altura 5",
"qual a área do cubo de lado 3?". Sem medida na frase, vale a forma que acabou de ser desenhada; sem nenhuma, a de
medida padrão da cena (raio 1, lado 2). O modelo pequeno erra essas contas e às vezes nem tenta.
"""

import math
import re
import time
from typing import Callable, Dict, List, Optional, Tuple

from actions.calculator import format_number

_NAMES = {"esfera": "sphere", "bola": "sphere", "cubo": "cube", "caixa": "box", "paralelepipedo": "box", "cilindro": "cylinder",
          "cone": "cone", "toro": "torus", "rosquinha": "torus", "tetraedro": "tetrahedron", "octaedro": "octahedron",
          "icosaedro": "icosahedron", "dodecaedro": "dodecahedron", "piramide": "pyramid", "poliedro": "icosahedron"}
SHOWN = {"sphere": "esfera", "cube": "cubo", "box": "caixa", "cylinder": "cilindro", "cone": "cone", "torus": "toro",
         "tetrahedron": "tetraedro", "octahedron": "octaedro", "icosahedron": "icosaedro", "dodecahedron": "dodecaedro",
         "pyramid": "pirâmide"}
_FEMININE = {"sphere", "box", "pyramid"}

_NUMBER = r"(\d+(?:[.,]\d+)?)"
_MEASURES = (("R", rf"raio maior (?:de |igual a |=\s*)?{_NUMBER}"), ("r", rf"raio menor (?:de |igual a |=\s*)?{_NUMBER}"),
             ("r", rf"raio (?:de |igual a |=\s*)?{_NUMBER}"), ("d_", rf"diametro (?:de |igual a |=\s*)?{_NUMBER}"),
             ("size", rf"(?:lado|aresta|tamanho) (?:de |igual a |=\s*)?{_NUMBER}"), ("h", rf"altura (?:de |igual a |=\s*)?{_NUMBER}"),
             ("w", rf"largura (?:de |igual a |=\s*)?{_NUMBER}"), ("d", rf"profundidade (?:de |igual a |=\s*)?{_NUMBER}"))

_QUESTION = re.compile(r"\b(?:area|areas|volume|volumes|superficie)\b")
_ASK = re.compile(r"\b(?:calcul\w*|qual|quais|quanto|quanta|me (?:da|diga|fala)|descubr\w*|ach\w*|determin\w*)\b|\?$|"
                  r"^(?:e )?(?:a |o )?(?:area|volume)s? (?:d[aeo]s?|dess[ae]|del[ae])\b")
_THAT = re.compile(r"\b(?:dess[ae]s?|dest[ae]s?|del[ae]s?|d[ao]s? (?:mesm[ao]s?|grafico|desenho|figura|forma|cena)|que (?:voce )?desenhou)\b")

Formula = Callable[[Dict[str, float]], Tuple[str, float, str, float]]


def _get(args: Dict[str, float], *names: str, default: float) -> float:
    for name in names:
        if name in args:
            return abs(args[name])
    return default


def _fmt(value: float) -> str:
    return format_number(round(value, 4 if abs(value) < 100 else 2))


def _sphere(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    r = _get(a, "r", "radius", "raio", "size", default=1.0)
    return f"A = 4πr² = 4π·{_fmt(r)}²", 4 * math.pi * r * r, f"V = 4/3·πr³ = 4/3·π·{_fmt(r)}³", 4 / 3 * math.pi * r ** 3


def _box(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    size = _get(a, "size", "side", "lado", "a", "l", default=2.0)
    w, d, h = _get(a, "w", "width", default=size), _get(a, "d", "depth", default=size), _get(a, "h", "height", default=size)
    if w == d == h:
        return f"A = 6a² = 6·{_fmt(w)}²", 6 * w * w, f"V = a³ = {_fmt(w)}³", w ** 3
    return (f"A = 2(wd + wh + dh) = 2({_fmt(w)}·{_fmt(d)} + {_fmt(w)}·{_fmt(h)} + {_fmt(d)}·{_fmt(h)})", 2 * (w * d + w * h + d * h),
            f"V = w·d·h = {_fmt(w)}·{_fmt(d)}·{_fmt(h)}", w * d * h)


def _cylinder(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    r = _get(a, "r", "radius", "raio", "size", default=1.0)
    h = _get(a, "h", "height", "altura", default=2 * r)
    return (f"A = 2πr(r + h) = 2π·{_fmt(r)}·({_fmt(r)} + {_fmt(h)})", 2 * math.pi * r * (r + h),
            f"V = πr²h = π·{_fmt(r)}²·{_fmt(h)}", math.pi * r * r * h)


def _cone(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    r = _get(a, "r", "radius", "raio", "size", default=1.0)
    h = _get(a, "h", "height", "altura", default=2 * r)
    g = math.hypot(r, h)
    return (f"A = πr(r + g), com a geratriz g = √(r² + h²) ≈ {_fmt(g)}", math.pi * r * (r + g),
            f"V = πr²h/3 = π·{_fmt(r)}²·{_fmt(h)}/3", math.pi * r * r * h / 3)


def _torus(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    big = _get(a, "R", "major", default=2.0)
    r = _get(a, "r", "minor", "size", default=big / 4)
    return (f"A = 4π²Rr = 4π²·{_fmt(big)}·{_fmt(r)}", 4 * math.pi ** 2 * big * r,
            f"V = 2π²Rr² = 2π²·{_fmt(big)}·{_fmt(r)}²", 2 * math.pi ** 2 * big * r * r)


def _regular(faces: int, area_factor: float, volume_factor: float, edge_per_radius: float) -> Formula:
    """Poliedros regulares: a cena usa o raio da esfera que os contém; as fórmulas usam a aresta."""
    def formula(a: Dict[str, float]) -> Tuple[str, float, str, float]:
        edge = _get(a, "size", "side", "lado", default=_get(a, "r", "radius", "raio", default=1.0) * edge_per_radius)
        return (f"A = {faces} faces · (√3/4)·a², com aresta a ≈ {_fmt(edge)}", area_factor * edge * edge,
                f"V ≈ {volume_factor:.4g}·a³".replace(".", ","), volume_factor * edge ** 3)
    return formula


def _pyramid(a: Dict[str, float]) -> Tuple[str, float, str, float]:
    # Como na cena (solids.py): base regular de n lados no círculo de raio r, altura 2r se não for dita
    n = max(3, int(round(_get(a, "n", "sides", "lados", default=4))))
    r = _get(a, "r", "radius", "raio", default=1.0)
    side = _get(a, "size", "side", "lado", default=2 * r * math.sin(math.pi / n))
    r = side / (2 * math.sin(math.pi / n))
    h = _get(a, "h", "height", "altura", default=2 * r)
    apothem = r * math.cos(math.pi / n)
    base = n * side * apothem / 2
    slant = math.hypot(apothem, h)
    return (f"A = base + {n} triângulos, com lado da base ≈ {_fmt(side)} e apótema lateral ≈ {_fmt(slant)}",
            base + n * side * slant / 2, f"V = área da base·h/3 = {_fmt(base)}·{_fmt(h)}/3", base * h / 3)


_FORMULAS: Dict[str, Formula] = {
    "pyramid": _pyramid,
    "sphere": _sphere, "cube": _box, "box": _box, "cylinder": _cylinder, "cone": _cone, "torus": _torus,
    "tetrahedron": _regular(4, math.sqrt(3), math.sqrt(2) / 12, math.sqrt(8 / 3)),
    "octahedron": _regular(8, 2 * math.sqrt(3), math.sqrt(2) / 3, math.sqrt(2)),
    "icosahedron": _regular(20, 5 * math.sqrt(3), 5 * (3 + math.sqrt(5)) / 12, 1 / math.sin(2 * math.pi / 5)),
}


def _measures(folded: str) -> Dict[str, float]:
    args: Dict[str, float] = {}
    for key, pattern in _MEASURES:
        found = re.search(pattern, folded)
        if found:
            value = float(found.group(1).replace(",", "."))
            if key == "d_":
                key, value = "r", value / 2
            args.setdefault(key, value)
    return args


def _recent() -> List[Tuple[str, Dict[str, float]]]:
    from skills.plot import skill

    return [(name, args) for name, args, at in skill.last_shapes if time.monotonic() - at < skill.REMEMBER_SECONDS]


def answer(folded: str) -> Optional[str]:
    """Área e/ou volume pedidos na frase (minúscula e sem acentos), ou None se não for isso."""
    if not _QUESTION.search(folded) or not _ASK.search(folded):
        return None
    words = [w for w in re.findall(r"[a-z]+", folded) if w.rstrip("s") in _NAMES or w in _NAMES]
    name = _NAMES.get(words[0], _NAMES.get(words[0].rstrip("s"))) if words else None
    recent = _recent()
    measures = _measures(folded)
    args: Dict[str, float] = dict(measures)
    if not measures:
        # "dessa esfera", "a área dela", "o volume do cubo" logo depois de desenhar: as medidas do desenho
        same = [a for n, a in recent if n == name] if name else ([recent[-1][1]] if recent and _THAT.search(folded) else [])
        if name is None and recent and _THAT.search(folded):
            name = recent[-1][0]
        if same:
            args = dict(same[-1])
    if name not in _FORMULAS:
        return None
    area_text, area, volume_text, volume = _FORMULAS[name](args)
    wants_area = bool(re.search(r"\b(?:area|areas|superficie)\b", folded))
    wants_volume = bool(re.search(r"\bvolumes?\b", folded))
    article = "da" if name in _FEMININE else "do"
    described = _describe(name, args)
    lines = []
    if wants_area:
        lines.append(f"Área {article} {SHOWN[name]}{described}: {area_text} ≈ {_fmt(area)}.")
    if wants_volume:
        lines.append(f"Volume {article} {SHOWN[name]}{described}: {volume_text} ≈ {_fmt(volume)}.")
    if not measures and not any(n == name for n, _ in recent):
        lines.append("Usei a medida padrão; diga o raio ou o lado para outro valor.")
    return "\n".join(lines)


def _describe(name: str, args: Dict[str, float]) -> str:
    parts = []
    labels = (("R", "raio maior"), ("r", "raio menor" if name == "torus" else "raio"), ("size", "lado"), ("h", "altura"),
              ("w", "largura"), ("d", "profundidade"))
    for key, label in labels:
        if key in args:
            parts.append(f"{label} {_fmt(abs(args[key]))}")
    if not parts:
        defaults = {"sphere": "raio 1", "cube": "lado 2", "box": "lado 2", "cylinder": "raio 1 e altura 2", "cone": "raio 1 e altura 2",
                    "torus": "raio maior 2 e raio menor 0,5"}
        return f" de {defaults[name]}" if name in defaults else ""
    return " de " + " e ".join(parts)
