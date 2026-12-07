"""
Pedidos de gráfico que não precisam do modelo: "plote x² - 2x de 0 a 10", "gráfico de sen(x) com a derivada",
"gráfico dos gastos: jan 120, fev 80, mar 200", "desenhe uma esfera de raio 2 e um cone", "plote z = x² - y²".
O que não for claro (sem uma função válida) fica com o modelo.
"""

import math
import re
import time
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


_SHAPES = {"esfera": "sphere", "bola": "sphere", "cubo": "cube", "caixa": "box", "paralelepipedo": "box", "cilindro": "cylinder",
           "cone": "cone", "toro": "torus", "rosquinha": "torus", "donut": "torus", "helice": "helix", "espiral": "helix",
           "circulo": "circle", "circunferencia": "circle", "elipse": "ellipse", "tetraedro": "tetrahedron",
           "octaedro": "octahedron", "icosaedro": "icosahedron", "dodecaedro": "dodecahedron", "piramide": "pyramid",
           "prisma": "prism", "poliedro": "icosahedron"}
_SHAPE_WORD = re.compile(r"\b(?:" + "|".join(_SHAPES) + r")s?\b")
_NUMBER = r"(\d+(?:[.,]\d+)?)"
# Medidas ditas em português: "de raio 2", "com lado 3", "altura 4", "3 voltas"
_MEASURES = (("R", rf"raio maior (?:de |igual a )?{_NUMBER}"), ("r", rf"raio menor (?:de |igual a )?{_NUMBER}"),
             ("r", rf"raio (?:de |igual a )?{_NUMBER}"), ("r", rf"diametro (?:de |igual a )?{_NUMBER}"),
             ("size", rf"(?:lado|aresta|tamanho) (?:de |igual a )?{_NUMBER}"), ("h", rf"altura (?:de |igual a )?{_NUMBER}"),
             ("w", rf"largura (?:de |igual a )?{_NUMBER}"), ("d", rf"profundidade (?:de |igual a )?{_NUMBER}"),
             ("turns", rf"{_NUMBER} voltas"), ("a", rf"semieixos? (?:de )?{_NUMBER}"))
_SURFACE_RE = re.compile(r"(?:(?:" + _VERB + r")\s+)?(?:(?:o|um|a|uma)\s+)?(?:grafico|superficie|plot)?\s*(?:3d\s+)?"
                         r"(?:d[aeo]\s+)?(?:superficie\s+)?(?:3d\s+)?(?:(?:z|f\s*\(\s*x\s*,\s*y\s*\))\s*=\s*)?(?P<expr>.+?)(?:\s+em\s+3d)?")


def _shapes(text: str, folded: str) -> Optional[str]:
    """Linhas da cena para as formas citadas, cada uma com as medidas ditas até a próxima forma."""
    found = list(_SHAPE_WORD.finditer(folded))
    lines = []
    for index, match in enumerate(found):
        end = found[index + 1].start() if index + 1 < len(found) else len(folded)
        segment = folded[match.end():end]
        args = []
        taken = set()
        for key, pattern in _MEASURES:
            measure = re.search(pattern, segment)
            if measure and key not in taken:
                value = float(measure.group(1).replace(",", "."))
                if "diametro" in measure.group(0):
                    value /= 2
                args.append(f"{key}={value:g}")
                taken.add(key)
                segment = segment[:measure.start()] + segment[measure.end():]
        # Sobrou outra coisa ("cubo de gelo", "bola de futebol"): não é um pedido de forma
        leftover = re.sub(r"\b(?:de|com|e|um|uma|uns|umas|o|a|os|as|em|no|na|3d|tres dimensoes|igual|ao lado|do|da|lado a lado|"
                          r"por favor|pra mim|para mim|centrad[oa]|na origem)\b|[\d.,?!]", " ", segment)
        if leftover.strip():
            return None
        name = _SHAPES[match.group(0).rstrip("s") if match.group(0).rstrip("s") in _SHAPES else match.group(0)]
        lines.append(f"{name}: {', '.join(args)}" if args else name)
    return "\n".join(lines) or None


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


# "gráfico 3D", "faz agora em 3D", "monta um gráfico polinomial 3D": 3D sem dizer o quê
_ONLY_3D = re.compile(r"(?:(?:" + _VERB + r"|monta|monte|montar)\s+)?(?:(?:agora|so|tambem|isso|esse|essa|ele|ela|de novo|novamente)\s+)*"
                      r"(?:(?:o|um|uma|a|em|no|na|pra mim|por favor)\s+)*(?:(?:grafico|plot|superficie|figura|desenho)\s+)?"
                      r"(?:(?:polinomial|de (?:um )?polinomio|de funcao)\s+)?(?:(?:em|no|na)\s+)?3\s?d"
                      r"(?:\s+(?:agora|tambem|pra mim|por favor|de novo))*[.!?\s]*")
# Pedido de seguimento: "agora em 3D" usa a função que acabou de ser desenhada
_FOLLOW_UP = re.compile(r"\b(?:agora|isso|esse|essa|ele|ela|tambem|mesm[ao]|de novo|novamente)\b")
DEFAULT_POLYNOMIAL = "x^2 - y^2"
DEFAULT_SURFACE = "sin(x)*cos(y)"


def _in_y(source: str) -> str:
    """A mesma função escrita em y: 'x² - 3x + 2' -> 'y² - 3y + 2'."""
    return re.sub(r"(?<![a-z])x(?![a-z])", "y", source)


def _three_d(folded: str, run: Callable[..., Any]) -> Optional[str]:
    if not _ONLY_3D.fullmatch(folded.strip()):
        return None
    from skills.plot import skill

    last = skill.last_function
    if last and time.monotonic() - last["at"] < skill.REMEMBER_SECONDS and (_FOLLOW_UP.search(folded) or "polinom" in folded):
        source = last["text"]
        result = run("plot", action="scene", scene=f"z = ({source}) + ({_in_y(source)})", title=f"f(x) + f(y), com f = {source}")
        return (f"Em 3D, a mesma função em x e em y: z = f(x) + f(y), com f(t) = {_in_y(source).replace('y', 't')}. "
                f"Cada corte paralelo a um eixo é a curva de antes.\n{result}")
    if "polinom" in folded:
        result = run("plot", action="scene", scene=f"z = {DEFAULT_POLYNOMIAL}", title="Polinômio em 3D: z = x² − y²")
        return ("Um polinômio de duas variáveis, z = x² − y² (a sela): sobe ao longo de x e desce ao longo de y. "
                f"Para outro, diga a fórmula, como \"gráfico 3D de x³ − 3xy²\".\n{result}")
    result = run("plot", action="scene", scene=f"z = {DEFAULT_SURFACE}", title="z = sen(x)·cos(y)")
    return f"Um exemplo de superfície: z = sen(x)·cos(y). Para outra, diga a fórmula, como \"gráfico 3D de x² + y²\".\n{result}"


def handle(text: str, run: Callable[..., Any]) -> Optional[str]:
    folded = _fold(text)
    if not folded:
        return None
    from skills.plot import geometry

    # Área e volume: "calcule a área dessa esfera", "volume de um cone de raio 2 e altura 3"
    computed = geometry.answer(folded)
    if computed:
        return computed
    drawn = _three_d(folded, run)
    if drawn:
        return drawn
    # Formas: "desenhe uma esfera de raio 2", "mostre um cubo e um cone"
    # Com "mostre", "crie" ou "faça" a forma precisa de uma medida ou de "3D" ("mostre a caixa de entrada" não é desenho)
    geometric = re.search(r"\b(?:esfera|cubo|cilindro|cone|toro|helice|circulo|circunferencia|elipse|paralelepipedo|tetraedro|"
                          r"octaedro|icosaedro|dodecaedro|piramide|prisma|poliedro)s?\b", folded)
    strong = re.search(r"\b(?:plot\w*|grafico|3d)\b", folded) or (geometric and re.search(r"\bdesenh\w*\b", folded))
    weak = re.search(r"\b(?:mostr\w*|fa(?:z|ca|zer)|cri\w*|ger\w*)\b", folded)
    if _SHAPE_WORD.search(folded) and (strong or weak) and not re.search(r"\b(?:qual|quanto|calcul\w*|volume|area)\b", folded):
        lines = _shapes(text, folded)
        # Formas geométricas com "gere", "faça", "crie": também é desenho, a não ser que peça imagem ou foto
        drawable = geometric and not re.search(r"\b(?:imagem|foto|ilustracao|figura realista|arte|wallpaper)\b", folded)
        if lines and (strong or ":" in lines or drawable):
            return run("plot", action="scene", scene=lines)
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
