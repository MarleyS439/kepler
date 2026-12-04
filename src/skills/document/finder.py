"""
Localiza arquivos pelo nome aproximado, como as pessoas falam: sem extensão, sem o nome completo e
com os erros de uma transcrição de voz. "termo de aceite" encontra 'TERMO DE ACEITE - GRUPO -8.pdf'.
"""

import os
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher, get_close_matches
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, Iterator, List, Optional, Tuple

from actions.intent_router import fold
from skills.guardrails import is_private_path

SHEETS: FrozenSet[str] = frozenset({".xlsx", ".xls", ".csv"})
WORD: FrozenSet[str] = frozenset({".docx", ".odt"})
DOCUMENTS: FrozenSet[str] = SHEETS | WORD | {".pdf", ".txt", ".md"}
READABLE: FrozenSet[str] = DOCUMENTS | {
    ".py", ".java", ".c", ".cpp", ".h", ".sh", ".js", ".ts", ".html", ".css", ".json", ".sql", ".xml", ".yml", ".yaml",
    ".toml", ".ini", ".log", ".tf", ".rs", ".go", ".kt", ".php", ".rb",
}

MAX_CHOICES = 6
_MAX_ENTRIES = 20000
_HEAVY = {"node_modules", "target", "build", "dist", "__pycache__", "venv", "vendor"}
# Abaixo disso o nome é outro; a partir do segundo valor o arquivo é aceito mesmo sem a pessoa dizer que é um arquivo
_LIKELY, _CERTAIN = 0.75, 0.9

_NOISE = set("a o as os um uma de do da dos das e em no na para pra com que la meu minha meus minhas esse essa este esta aquele aquela".split())
_NUMBERS = dict(zip("dois duas tres quatro cinco seis sete oito nove dez".split(), "2 2 3 4 5 6 7 8 9 10".split()))
_SOUNDS = tuple((re.compile(pattern), sound) for pattern, sound in (
    ("ph", "f"), ("ch|sh", "x"), ("sc(?=[ei])|ss", "s"), ("c(?=[eiy])|z", "s"), ("qu(?=[ei])|c|q", "k"), ("g(?=[ei])", "j"),
    ("y", "i"), ("w", "v"), ("h", ""), ("m(?![aeiou])", "n"), (r"(.)\1+", r"\1"), ("e$", "i"),
))


def _words(text: str) -> List[str]:
    """Palavras que identificam um nome, sem acentos, artigos nem preposições."""
    spaced = re.sub(r"(?<=[a-zà-ÿ])(?=[A-Z])|(?<=[^\W\d])(?=\d)", " ", text)
    found = [_NUMBERS.get(w, w) for w in re.findall(r"[a-z0-9]+", fold(spaced))]
    return [w for w in found if w not in _NOISE]


def _sound(word: str) -> str:
    """Reduz a palavra ao som, para 'azeite' e 'aceite' ou 'xerox' e 'cherox' ficarem próximos."""
    for pattern, sound in _SOUNDS:
        word = pattern.sub(sound, word)
    return word


def _alike(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 4 or a.isdigit() or b.isdigit():
        return 0.0
    if a.startswith(b) or b.startswith(a):
        return 0.92
    ratio = max(SequenceMatcher(None, a, b).ratio(), SequenceMatcher(None, _sound(a), _sound(b)).ratio() * 0.98)
    return ratio if ratio >= 0.6 else 0.0


def similarity(wanted: str, name: str) -> float:
    """Quanto do que foi pedido aparece no nome do arquivo, de 0 a 1. Palavras a mais no arquivo não atrapalham."""
    asked, existing = _words(wanted), _words(name)
    if not asked or not existing:
        return 0.0
    covered = sum(len(a) * max(_alike(a, b) for b in existing) for a in asked) / sum(map(len, asked))
    joined = "".join(asked)
    if covered < _CERTAIN and len(joined) >= 6:
        # A voz junta e separa palavras: 'bolsa família' e 'bolsafamilia'
        for start in range(len(existing)):
            for end in range(start + 1, min(len(existing), start + 6) + 1):
                window = "".join(existing[start:end])
                if 0.75 < len(window) / len(joined) < 1.35:
                    covered = max(covered, SequenceMatcher(None, _sound(joined), _sound(window)).ratio() * 0.95)
    return covered


def same_name(wanted: str, name: str) -> bool:
    """Indica se é o mesmo nome, a menos de maiúsculas, acentos e pontuação."""
    return _words(wanted) == _words(name)


# ---- pastas

def known_folders() -> Dict[str, Path]:
    """Pastas do usuário pelos nomes com que são chamadas, conforme o idioma e a configuração do sistema."""
    home = Path.home()
    configured: Dict[str, Path] = {}
    try:
        config_home = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
        for key, value in re.findall(r'^XDG_(\w+)_DIR="(.+)"', (config_home / "user-dirs.dirs").read_text(encoding="utf-8"), re.MULTILINE):
            configured[key] = Path(value.replace("$HOME", str(home)))
    except OSError:
        pass
    folders: Dict[str, Path] = {}
    for key, names in (
        ("DOWNLOAD", ("Downloads", "Download", "Transferências", "baixados")),
        ("DOCUMENTS", ("Documentos", "Documents", "Documento")),
        ("DESKTOP", ("Área de trabalho", "Desktop")),
        ("PROJECTS", ("Projetos", "Projects")),
        ("PICTURES", ("Imagens", "Pictures")),
    ):
        path = next((p for p in (configured.get(key), *(home / n for n in names)) if p and p != home and p.is_dir()), None)
        if path:
            folders.update({fold(name): path for name in names})
    return folders


def find_folder(name: str) -> Optional[Path]:
    """Pasta com esse nome aproximado: as conhecidas e as que ficam dentro delas."""
    folders = known_folders()
    wanted = " ".join(fold(name).split())
    if wanted in folders:
        return folders[wanted]
    close = get_close_matches(wanted, folders, n=1, cutoff=0.75)
    if close:
        return folders[close[0]]
    roots = [Path.home(), *dict.fromkeys(folders.values())]
    inside = [d for root in roots for d in _walk(root, 1 if root == Path.home() else 2, want_dirs=True)]
    ranked = sorted(((similarity(name, d.name), -len(d.parts), d) for d in dict.fromkeys(inside)), reverse=True)
    return ranked[0][2] if ranked and ranked[0][0] >= 0.85 else None


def _walk(root: Path, depth: int, want_dirs: bool = False) -> Iterator[Path]:
    """Percorre a pasta sem entrar em itens ocultos, dependências de programas ou links."""
    seen = 0
    for current, dirs, files in os.walk(root):
        level = len(Path(current).relative_to(root).parts)
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _HEAVY] if level < depth else []
        for name in dirs if want_dirs else files:
            if not name.startswith("."):
                yield Path(current) / name
        seen += len(files) + len(dirs)
        if seen > _MAX_ENTRIES:
            return


def _modified(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _usual_places() -> List[Path]:
    folders = known_folders()
    return list(dict.fromkeys(folders[n] for n in ("downloads", "documentos", "area de trabalho") if n in folders))


# ---- arquivos

def find_files(
    name: str, folder: Optional[Path] = None, extensions: Optional[FrozenSet[str]] = READABLE, minimum: float = _LIKELY
) -> List[Path]:
    """
    Arquivos que podem ser o que a pessoa pediu, do mais provável para o menos.

    Devolve um só quando não há dúvida. Sem pasta, procura nos lugares de costume e depois na pasta pessoal.
    """
    # "termo de aceite ponto pdf" e "termo.pdf": a extensão ajuda a desempatar, mas não é exigida
    spoken = re.search(r"(?:\.|\s+ponto\s+)(\w{2,5})\s*$", name)
    suffix = "." + spoken[1].lower() if spoken else ""
    if suffix in READABLE:
        name = name[:spoken.start()]
    else:
        suffix = ""

    for places, depth in ([([folder], 4)] if folder else [(_usual_places(), 3), ([Path.home()], 3)]):
        scored: List[Tuple[float, Path]] = []
        for file in dict.fromkeys(f for place in places for f in _walk(place, depth)):
            if extensions is None or file.suffix.lower() in extensions:
                score = similarity(name, file.stem)
                if score >= minimum:
                    scored.append((score, file))
        if not scored:
            continue
        identical = [(s, f) for s, f in scored if same_name(name, f.stem)]
        best = max(s for s, _ in scored)
        chosen = identical or [(s, f) for s, f in scored if s >= best - 0.08]
        chosen = [(s, f) for s, f in chosen if f.suffix.lower() == suffix] or chosen
        files = [f for _, f in sorted(chosen, key=lambda item: (item[0], _modified(item[1])), reverse=True)]
        # O mesmo documento em dois formatos não é uma dúvida: vale o mais recente
        if len({(f.parent, f.stem) for f in files}) == 1:
            files = files[:1]
        return files
    return []


def recent_files(folder: Optional[Path] = None, limit: int = MAX_CHOICES, extensions: Optional[FrozenSet[str]] = DOCUMENTS) -> List[Path]:
    """Documentos mais recentes da pasta, ou dos lugares de costume."""
    places = [folder] if folder else _usual_places()
    files = [f for p in places for f in _walk(p, 2) if (extensions is None or f.suffix.lower() in extensions) and not is_private_path(f)]
    return sorted(dict.fromkeys(files), key=_modified, reverse=True)[:limit]


def spoken_names(max_chars: int = 260) -> str:
    """Nomes dos documentos recentes, para a transcrição de voz reconhecer quando a pessoa disser um deles."""
    names: List[str] = []
    for file in recent_files(limit=20):
        text = " ".join(re.findall(r"[^\W\d_]{2,}", file.stem)).lower()
        if 4 < len(text) <= 45 and text.capitalize() not in names:
            names.append(text.capitalize())
    while names and len(", ".join(names)) > max_chars:
        names.pop()
    return ", ".join(names)


def describe(files: Iterable[Path]) -> str:
    """Lista numerada, com a pasta de cada arquivo."""
    home = str(Path.home())
    return "\n".join(f"{i}. {f.name} ({str(f.parent).replace(home, '~', 1)})" for i, f in enumerate(list(files)[:MAX_CHOICES], 1))


def locate(raw_path: str, extensions: Optional[FrozenSet[str]] = READABLE) -> Tuple[Path, str]:
    """
    Corrige o caminho que o modelo escreveu, quando ele não existe.

    Returns:
        O arquivo ou a pasta, e uma mensagem de erro se não houver um único candidato.
    """
    path = Path(raw_path).expanduser()
    exact = path.resolve()
    if exact.exists() or is_private_path(path):
        return exact, "" if exact.exists() else f"Erro: Arquivo não encontrado: {raw_path}"

    folder: Optional[Path] = None
    if len(path.parts) > 1:
        # Sem '/' ou '~' no início, o caminho se refere às pastas do usuário, e não à do programa
        folder = path.parent if path.is_absolute() and path.parent.is_dir() else find_folder(path.parent.name)
        if folder == Path.home():
            folder = None
    same_folder = find_folder(path.name) if not path.suffix else None
    if same_folder and same_name(path.name, same_folder.name) or fold(path.name) in known_folders():
        return same_folder or known_folders()[fold(path.name)], ""

    files = find_files(path.name, folder, extensions)
    if len(files) == 1:
        return files[0], ""
    if files:
        return exact, f"Erro: há mais de um arquivo parecido com '{path.name}'. Pergunte ao usuário qual é:\n{describe(files)}"
    nearby = recent_files(folder)
    hint = f" Os documentos mais recentes são:\n{describe(nearby)}" if nearby else ""
    return exact, f"Erro: não encontrei nenhum arquivo parecido com '{path.name}'.{hint}"


# ---- pedidos

@dataclass
class FileRequest:
    """Pedido para ler ou achar um arquivo, já com os candidatos."""

    name: str
    files: List[Path] = field(default_factory=list)
    folder: Optional[Path] = None
    only_find: bool = False


# A transcrição costuma trocar o fim do verbo: "analis", "leio"
_READ = r"(?:anal[iy][sz]\w*|avali\w+|resum\w+|lei[ao]?|ler|le|examin\w+|revis\w+)"
_LOOK = r"(?:verifi\w+|interpret\w+|expli\w+|olh\w+|veja|ver|consult\w+)"
_FIND = r"(?:procur\w+|ach\w+|encontr\w+|localiz\w+|busc\w+|cade|onde (?:esta|fica|ta|foi parar))"
_OPENING = re.compile(
    r"^(?:(?:ok|oi|ei|entao|agora),?\s+)*(?:(?:eu )?(?:quero|queria|preciso|gostaria)(?: que| de)?(?: voce)?\s+)?"
    rf"(?:(?P<read>{_READ})|(?P<look>{_LOOK})|(?P<find>{_FIND})),?\s+(?:(?:(?:pra|para) mim|ai|aqui|tambem),?\s+)*"
)
_NOUN = r"(?:arquivos?|documentos?|pdf|planilhas?|textos?|word|docx?|excel|relatorios?|contratos?|script)"
# 'contrato' e 'relatório' também fazem parte do nome; os demais só dizem que é um arquivo
_LABEL = re.compile(
    r"^(?:(?:o|a|os|as|de|do|da|um|uma|meu|minha|esse|essa|este|esta|aquele|aquela)\s+)*"
    r"(?P<noun>(?:(?:arquivos?|documentos?|pdf|planilhas?|word|docx?|excel|script)\s+)(?:(?:em|de|do|no formato) (?:pdf|word|excel|texto)\s+)?)?"
    r"(?P<named>(?:(?:que (?:se )?chama|chamad[oa]|intitulad[oa]|nomead[oa]|(?:com |de |que tem )?(?:o )?nome)(?:\s+(?:de|e|como))?\s+)?)"
    r"(?:(?:o|a|do|da|de|sobre o|sobre a|sobre)\s+)?"
)
_IMAGE = re.compile(r"\b(?:imagem|imagens|foto|fotos|print|prints|captura|screenshot|tela|video|musica)\b")
_TAIL = re.compile(
    r"\s*(?:[,;:?!]|\b(?:e|depois|para|pra)\s+(?:me\s+|entao\s+|depois\s+)?"
    r"(?:dig|diz|fal|mostr|cont|expli|resum|analis|list|cri|salv|grav|escrev|envi|mand|copi|anot|ger|ver|veja|v[eê]|saber|le|apont|extra|traduz)\w*"
    r"|\bpor favor\b|\bque (?:esta|fica|ta|eu|voce)\b).*$"
)
_PLACE_LINK = r"(?:\s*,?\s*(?:que )?(?:esta|ta|fica|ficou|se encontra|salv[oa]|eu (?:baixei|salvei|deixei|tenho))(?: (?:salv[oa]|la|aqui))?)?\s*\b(?:la |aqui )?(?:em|n[ao]s?|dentro d[aeo]s?|d[ao]s?)\s+(?:(?:meus?|minhas?)\s+)?"


def _take_folder(text: str) -> Tuple[str, str, Optional[Path], bool]:
    """Separa a pasta do restante: devolve o que vem antes, o que vem depois, a pasta e se ela foi citada."""
    aliases = "|".join(sorted(map(re.escape, known_folders()), key=len, reverse=True)) or "downloads"
    known = re.search(rf"(?:^|{_PLACE_LINK})(?:(?:pasta|diretorio)\s+(?:de\s+|do\s+|da\s+)?)?(?P<folder>{aliases})\b(?!\s+(?:d[aeo]|para)\b)", text)
    if known and known.end() > known.start("folder"):
        # 'documento' no começo da frase é o tipo do arquivo, e não a pasta
        if not (known.start() == 0 and not re.match(r"em |na |no |nos |nas ", text) and re.match(r"documentos?\b", text)):
            return text[:known.start()], text[known.end():], find_folder(known["folder"]), True
    named = re.search(rf"{_PLACE_LINK}(?:pasta|diretorio)\s+(?:(?:chamad[oa]|de|do|da)\s+)?(?P<folder>[\w][\w .-]*)", text)
    if named:
        folder = _TAIL.sub("", named["folder"]).strip()
        return text[:named.start()], text[named.start("folder") + len(folder):], find_folder(folder), True
    return text, "", None, False


def parse_request(query: str) -> Optional[FileRequest]:
    """
    Reconhece pedidos como "analise o termo de aceite que está em downloads" e já procura o arquivo.

    Devolve None quando o pedido não é sobre um arquivo ou não dá para ter certeza disso.
    """
    original = " ".join(query.split()).rstrip(" .!?")
    text = fold(original)
    if len(text) > 300 or re.search(r"[~/*]|https?:", text) or _IMAGE.search(text):
        return None

    opening = _OPENING.match(text)
    start = opening.end() if opening else 0
    before, after, folder, has_folder = _take_folder(text[start:])
    if not opening and not (has_folder and before.strip() and not _TAIL.sub("", after).strip() and re.search(r"\b(?:esta|ta|fica|ficou|salv\w+)\b", text)):
        return None

    # "analise em downloads o termo de aceite": o nome vem depois da pasta
    offset = start if before.strip(" ,") else len(text) - len(after)
    rest = text[offset:offset + len(before)] if before.strip(" ,") else after
    lead = len(rest) - len(rest.lstrip(" ,"))
    rest, offset = rest.strip(" ,"), offset + lead
    label = _LABEL.match(rest)
    name = _TAIL.sub("", rest[label.end():]).strip()
    name_start = offset + label.end()
    shown = original[name_start:name_start + len(name)]
    if not _words(name) or re.fullmatch(_NOUN, name):
        return None

    only_find = bool(opening and opening["find"])
    by_name = bool(label["named"]) or bool(re.search(r"\.\w{2,5}$|\bponto (?:pdf|doc|docx|txt|csv|xlsx)$", name))
    said_file = bool(label["noun"]) or by_name or has_folder
    if not said_file and (not opening or not opening["read"] or len(_words(name)) < 2):
        return None
    if has_folder and folder is None and not label["noun"] and not by_name:
        return None

    files = find_files(shown, folder, None if only_find else READABLE, _LIKELY if said_file else _CERTAIN)
    if not files and not (by_name or has_folder or (only_find and label["noun"])):
        return None
    hint = label["noun"] or ""
    wanted = SHEETS if re.search("planilha|excel", hint) else WORD if re.search("word|doc", hint) and "documento" not in hint else {".pdf"} if "pdf" in hint else None
    if wanted and not only_find:
        files = [f for f in files if f.suffix.lower() in wanted] or files
    return FileRequest(shown, files, folder, only_find)


_ORDINALS = {w: i for i, w in enumerate("primeir segund terceir quart quint sext".split())}


def pick(answer: str, choices: List[Path]) -> Optional[Path]:
    """Entende a resposta a "qual deles?": "o segundo", "2", "o último" ou parte do nome."""
    text = fold(answer).strip(" .!?")
    if not choices or len(text) > 80:
        return None
    number = re.fullmatch(r"(?:(?:e|quero|pode ser|analis\w+|leia|le|abr\w+)\s+)?(?:o |a )?(?:(?:numero|opcao|item|arquivo|documento) )?(\w+?)(?:[oa])?(?: (?:arquivo|documento|opcao|deles|da lista))?", text)
    if number:
        word = number[1]
        if word in _ORDINALS or word.isdigit() or word in _NUMBERS or word in ("um", "ultim"):
            index = len(choices) - 1 if word == "ultim" else 0 if word == "um" else _ORDINALS.get(word, int(_NUMBERS.get(word, word)) - 1 if word not in _ORDINALS else 0)
            return choices[index] if 0 <= index < len(choices) else None
    ranked = sorted(((similarity(re.sub(rf"^{_READ}\s+", "", text), f.stem), i) for i, f in enumerate(choices)), reverse=True)
    if ranked[0][0] >= 0.8 and (len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= 0.08):
        return choices[ranked[0][1]]
    return None
