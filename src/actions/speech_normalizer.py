"""
Módulo de Normalização e Sanitização Textual para Síntese Neural de Voz (Piper TTS).

Transforma formatações ricas geradas por modelos de linguagem (Markdown, URLs, blocos de código,
símbolos matemáticos e unidades) em texto foneticamente fluido e natural em português,
evitando que o sintetizador soletre pontuações, asteriscos ou links brutos.
"""

import importlib.util
import re
from pathlib import Path

# As fórmulas em LaTeX que a janela desenha viram símbolos antes da fala (o mesmo conversor do texto da janela)
_LATEX_FILE = Path(__file__).resolve().parents[1] / "desktop" / "latex.py"
_readable_math = None


def _latex_to_symbols(text: str) -> str:
    global _readable_math
    if "\\" not in text and "$" not in text:
        return text
    if _readable_math is None:
        try:
            spec = importlib.util.spec_from_file_location("kepler_latex", _LATEX_FILE)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _readable_math = module.readable_math
        except Exception:  # noqa: BLE001 - sem o conversor, a fala só perde as fórmulas legíveis
            _readable_math = lambda value: value  # noqa: E731
    return _readable_math(text)


def normalize_for_speech(text: str) -> str:
    """
    Higieniza o texto bruto para que soe com dicção humana e natural no Piper TTS.

    Args:
        text: Texto original com possíveis marcações de markdown e símbolos técnicos.

    Returns:
        str: Texto limpo adaptado para reprodução fonética.
    """
    if not text:
        return ""

    s = _latex_to_symbols(text)

    # 1. Remove blocos de código completos (```linguagem ... ```)
    s = re.sub(r"```(?:\w+)?\s*\n([\s\S]+?)```", r"Código: \1", s)

    # 2. Remove backticks de código inline (`codigo`) e links markdown [texto](url) ANTES de tratar URLs
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", s)

    # 3. Remove linhas que são apenas URLs cruas ("Link: https://...") e converte URLs soltas em domínio
    s = re.sub(r"(?im)^\s*(?:[-*+]\s*)?(?:link|url|fonte|acesso|endereço|endereco)\s*:\s*https?://\S+\s*$", "", s)
    s = re.sub(r"https?:\/\/(?:www\.)?([a-zA-Z0-9_\-\.]+)(?:\/[^\s)\]]*)?", r"no site \1", s)

    # 4. Remove tabelas markdown e marcadores (#, ##, ###, >, ---)
    s = re.sub(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*$", "", s, flags=re.MULTILINE)
    s = re.sub(r"^\s*\|\s*|\s*\|\s*$", "", s, flags=re.MULTILINE)
    s = re.sub(r"\s*\|\s*", ", ", s)
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.MULTILINE)
    s = re.sub(r"^\s*>\s*", "", s, flags=re.MULTILINE)
    s = re.sub(r"^\s*[-*+]\s+", "", s, flags=re.MULTILINE)
    s = re.sub(r"^\s*\d+\.\s+", "", s, flags=re.MULTILINE)
    s = re.sub(r"^-{3,}$", "", s, flags=re.MULTILINE)

    # 5. Remove ênfases de markdown (**negrito**, *itálico*, __sublinhado__)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"_([^_]+)_", r"\1", s)

    # 6. Preços em reais / dólares e unidades técnicas para fala natural
    def _brl(m: re.Match) -> str:
        reais = m.group(1).replace(".", "")
        cents = m.group(2)
        if not cents or cents == "00":
            return f"{reais} reais"
        return f"{reais} reais e {int(cents)} centavos"

    s = re.sub(r"R\$\s*(\d+(?:\.\d{3})*)(?:,(\d{2}))?\b", _brl, s)
    s = re.sub(r"US\$\s*(\d+(?:[.,]\d+)?)\b", r"\1 dólares", s)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*°\s*C\b", r"\1 graus célsius", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*°\s*F\b", r"\1 graus fahrenheit", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*%", r"\1 por cento", s)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*km\/h\b", r"\1 quilômetros por hora", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*ms\b", r"\1 milissegundos", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*TB\b", r"\1 terabytes", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*GB\b", r"\1 gigabytes", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*MB\b", r"\1 megabytes", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*GHz\b", r"\1 gigahertz", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*MHz\b", r"\1 megahertz", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+(?:[.,]\d+)?)\s*mAh\b", r"\1 miliamperes hora", s, flags=re.IGNORECASE)

    # 7a. IPs são ditos com "ponto" e o ponto de milhar não é dito ("1.520" -> "1520")
    s = re.sub(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b", r"\1 ponto \2 ponto \3 ponto \4", s)
    s = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda m: m[0].replace(".", ""), s)
    s = re.sub(r"\s=\s", " é igual a ", s)

    # 7b. Converte decimais para fonética natural ("18.7" -> "18 vírgula 7")
    s = re.sub(r"(\d+)\.(\d+)", r"\1 vírgula \2", s)

    # 8. Remove emojis e símbolos decorativos que causam leitura estranha no TTS
    s = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", s)

    # 9. Limpa parênteses e colchetes vazios
    s = re.sub(r"\[\s*\]|\(\s*\)", "", s)

    # 10. Suprime pontuações repetidas (ex: "...", "???", "!!!")
    s = re.sub(r"\.{2,}", ".", s)
    s = re.sub(r"!{2,}", "!", s)
    s = re.sub(r"\?{2,}", "?", s)

    # 11. Remove frases de enchimento inúteis para quem está só ouvindo e deduplica frases repetidas
    filler_re = re.compile(
        r"^(?:aqui est[aã]o (?:algumas?|as) (?:op[cç][oõ]es|informa[cç][oõ]es|links|resultados)[^.!?]*[.!?]?|"
        r"voc[eê] pode (?:acessar|conferir|clicar|verificar) (?:os |nos |esses )?(?:links|endere[cç]os|sites)[^.!?]*[.!?]?|"
        r"caso (?:continue|queira|prefira)[^.!?]*(?:site|link|p[aá]gina)[^.!?]*[.!?]?|"
        r"para (?:mais detalhes|mais informa[cç][oõ]es),?\s*(?:acesse|consulte|visite)[^.!?]*[.!?]?)$",
        re.IGNORECASE,
    )
    parts = re.split(r"(?<=[.!?])\s+|\n+", s)
    kept = []
    seen = set()
    for part in parts:
        cleaned = part.strip()
        if not cleaned or filler_re.match(cleaned):
            continue
        key = re.sub(r"\W+", "", cleaned.lower())
        if not key or key in seen:
            continue
        seen.add(key)
        kept.append(cleaned)
    s = " ".join(kept)

    # Normaliza espaços em branco
    s = re.sub(r"[ \t]+", " ", s)

    return s.strip()
