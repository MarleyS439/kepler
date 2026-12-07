"""
Fórmulas em LaTeX como texto legível, para a janela (o Markdown do Qt não desenha LaTeX).

Os modelos escrevem contas como \\( \\frac{a}{b - 3} \\) ou \\[ \\sqrt{90} \\approx 9,49 \\]; a janela mostrava as barras
e chaves. Aqui o LaTeX mais comum vira símbolos Unicode: a/(b − 3), √90 ≈ 9,49, x², α, ≤, ×. O que não é reconhecido
fica como está, sem as barras invertidas que só atrapalham a leitura.
"""

import re

# \( ... \), \[ ... \], $$ ... $$ e $ ... $ (este só com conteúdo que parece fórmula, para não pegar preços "R$ 10")
_DELIMITED = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$|(?<![\w$])\$(?=[^\s$])([^$\n]*?\\[a-zA-Z][^$\n]*?|[^$\n]*?[_^{}][^$\n]*?)\$(?!\w)",
                        re.DOTALL)
_HAS_LATEX = re.compile(r"\\[a-zA-Z]+|\\[()\[\]]|\$")

_SYMBOLS = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "approx": "≈", "neq": "≠", "ne": "≠", "leq": "≤",
    "le": "≤", "geq": "≥", "ge": "≥", "infty": "∞", "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒",
    "implies": "⇒", "Leftrightarrow": "⇔", "iff": "⇔", "sum": "∑", "prod": "∏", "int": "∫", "partial": "∂",
    "nabla": "∇", "in": "∈", "notin": "∉", "subset": "⊂", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃",
    "degree": "°", "circ": "°", "ldots": "…", "cdots": "⋯", "dots": "…", "equiv": "≡", "propto": "∝", "angle": "∠",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "theta": "θ",
    "lambda": "λ", "mu": "μ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "omega": "ω",
    "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "Pi": "Π", "Gamma": "Γ", "Theta": "Θ", "Lambda": "Λ", "Phi": "Φ",
    "quad": " ", "qquad": "  ", "%": "%",
}
_SUPERSCRIPT = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUBSCRIPT = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
# Comandos que só formatam: some o comando e fica o conteúdo
_WRAPPERS = ("text", "mathrm", "mathbf", "mathit", "textbf", "textit", "operatorname", "mbox", "boxed", "mathbb")


def _group(text: str, start: int) -> tuple:
    """O conteúdo entre chaves que começa em 'start' (que deve ser '{'), e onde ele termina. Sem chave: um caractere."""
    if start >= len(text):
        return "", start
    if text[start] != "{":
        return text[start], start + 1
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
    return text[start + 1:], len(text)


def _wrap(part: str) -> str:
    """Parênteses só quando a parte tem mais de um termo: a/b, mas (a + b)/(c − 1)."""
    part = part.strip()
    return part if re.fullmatch(r"[\w.,·√²³⁰¹⁴-⁹π]+|\(.*\)", part) else f"({part})"


def _convert(formula: str) -> str:
    out, index = [], 0
    while index < len(formula):
        char = formula[index]
        if char == "\\":
            match = re.match(r"\\([a-zA-Z]+|.)", formula[index:])
            name = match.group(1)
            index += len(match.group(0))
            if name in ("frac", "dfrac", "tfrac"):
                top, index = _group(formula, _skip_spaces(formula, index))
                bottom, index = _group(formula, _skip_spaces(formula, index))
                out.append(f"{_wrap(_convert(top))}/{_wrap(_convert(bottom))}")
            elif name == "sqrt":
                root = ""
                if index < len(formula) and formula[index] == "[":
                    end = formula.find("]", index)
                    root, index = formula[index + 1:end], end + 1
                inner, index = _group(formula, _skip_spaces(formula, index))
                out.append(f"{root.translate(_SUPERSCRIPT)}√{_wrap(_convert(inner))}")
            elif name in ("int", "sum", "prod") and index < len(formula) and formula[index] in "_^":
                # Limites: ∫₀¹⁰⁰ quando cabem em sobrescrito; senão, "∫ de a até b"
                limits = {}
                while index < len(formula) and formula[index] in "_^" and formula[index] not in limits:
                    mark = formula[index]
                    limits[mark], index = _group(formula, index + 1)
                low, high = _convert(limits.get("_", "")), _convert(limits.get("^", ""))
                low_mapped, high_mapped = low.translate(_SUBSCRIPT), high.translate(_SUPERSCRIPT)
                if all(c in "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ" for c in low_mapped + high_mapped):
                    out.append(f"{_SYMBOLS[name]}{low_mapped}{high_mapped}")
                else:
                    out.append(f"{_SYMBOLS[name]} (de {low} até {high})" if high else f"{_SYMBOLS[name]} ({low})")
            elif name in _WRAPPERS:
                inner, index = _group(formula, _skip_spaces(formula, index))
                out.append(_convert(inner))
            elif name in ("left", "right", "big", "Big", "bigl", "bigr", "displaystyle", "limits"):
                continue
            elif name in (",", ";", ":", "!", " "):
                out.append(" " if name != "!" else "")
            elif name in ("{", "}", "$", "&", "#", "_"):
                out.append(name)
            elif name == "\\":
                out.append("\n")
            else:
                out.append(_SYMBOLS.get(name, name))
        elif char in "^_":
            inner, index = _group(formula, index + 1)
            converted = _convert(inner)
            table = _SUPERSCRIPT if char == "^" else _SUBSCRIPT
            mapped = converted.translate(table)
            # Sem um caractere sobrescrito para tudo (x^{a+b}), fica legível como ^(a+b)
            if all(c in "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎" for c in mapped):
                out.append(mapped)
            else:
                out.append(f"{char}{_wrap(converted)}")
        elif char in "{}":
            index += 1
        else:
            out.append("−" if char == "-" and out and out[-1].endswith(" ") else char)
            index += 1
    return re.sub(r"[ \t]{2,}", " ", "".join(out)).strip()


def _skip_spaces(text: str, index: int) -> int:
    while index < len(text) and text[index] == " ":
        index += 1
    return index


def readable_math(text: str) -> str:
    """O texto com as fórmulas em LaTeX trocadas por símbolos; sem LaTeX, volta igual."""
    if not _HAS_LATEX.search(text):
        return text

    def replace(match: "re.Match[str]") -> str:
        inline = match.group(1) is not None or match.group(4) is not None
        formula = _convert(next(group for group in match.groups() if group is not None))
        # Fórmula em destaque (\[ \], $$ $$) vira uma linha própria
        return formula if inline else f"\n{formula}\n"

    return _DELIMITED.sub(replace, text)
