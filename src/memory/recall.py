"""
Memória pesquisável do Kepler: SQLite com FTS5 (BM25 escrito em C), local e sem modelo nenhum.

Guarda, sem chamar o LLM:
  turno      -> pergunta e resposta das conversas guardadas (as que usaram a internet ficam de fora);
  fato       -> o que a pessoa contou sobre si ("eu uso o Neovim") e o que corrigiu, sempre com as palavras dela;
  documento  -> trechos dos arquivos locais que o Kepler leu;
  estudo     -> trechos das pastas estudadas (skills/knowledge).

A cada pergunta, uma busca de menos de 1 ms traz os trechos que passam de um limite de relevância. Eles vão
junto da pergunta, e não no system prompt, para o Ollama continuar aproveitando o que já processou.

Para acrescentar busca por significado no futuro, basta uma tabela de vetores (sqlite-vec) ligada a items.id.
"""

import hashlib
import re
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence, Set, Tuple

from config.paths import BASE_DIR

DB_FILE: Path = BASE_DIR / "memoria.db"

TURN, FACT, DOC, STUDY = "turno", "fato", "documento", "estudo"
# Um fato corrigido ou anotado vale mais que um trecho qualquer; conversas antigas têm peso menor
WEIGHT = {FACT: 2.0, TURN: 0.75, DOC: 1.0, STUDY: 1.0}

CHUNK_WORDS, CHUNK_OVERLAP = 180, 40
MAX_DOC_CHUNKS = 600
MAX_DOCUMENTS = 60
MAX_FACTS = 400
MAX_TURNS = 20000
FACT_CHARS = 200
TURN_ANSWER_CHARS = 1200
# Quanto a memória acrescenta a uma pergunta (uns 300 tokens, uns 4 s de leitura numa CPU sem GPU)
CONTEXT_CHARS = 1000
# De cada conversa ou trecho lembrado, só a parte mais ligada à pergunta
EXCERPT_CHARS = 420
# Quanto da pergunta um trecho precisa cobrir para entrar na conversa. Fatos são curtos e específicos;
# conversas antigas e trechos de arquivo pedem sinal mais forte, para uma palavra comum não trazer
# lembrança sem relação com o que foi perguntado.
FACT_COVERAGE = 0.4
TEXT_COVERAGE = 0.55
TURN_COVERAGE = 0.65
# Habilidades cujo resultado pode trazer texto de terceiros (páginas, telas, área de transferência)
UNTRUSTED_TOOLS = frozenset({"vision", "eyes", "desktop", "clipboard"})

HEADER = (
    "[MEMÓRIA DO KEPLER: consulta opcional; ignore se não responder diretamente à pergunta atual]"
)

_STOP = set("""
a o as os um uma uns umas de do da dos das em no na nos nas por pelo pela pelos pelas para pra pro com sem sob sobre
e ou mas que se como qual quais quem quando onde porque ele ela eles elas esse essa esses essas este esta isto isso
aquilo aquele aquela ali aqui la tem ha foi era sao ser estar esta estao me te lhe voce vc seu sua seus suas meu minha
meus minhas diga fale mostre conte explique sabe saber lembra lembrar quero queria pode poderia faz fazer fiz ja nao sim
mais muito muita ate entao tambem agora hoje ontem coisa algo uso usa usar usando tenho tinha the and for you are what how
continue continua continuar prossiga prossegue segue siga resto ok okay beleza blz certo valeu obrigado obrigada entendi
""".split())

# A pessoa corrigindo a resposta anterior
_CORRECTION_RE = re.compile(
    r"^(?:nao[,.!;:]\s*\S|errad[oa]\b|(?:ta|esta|isso (?:ta|esta)) errad|incorret|na verdade\b|voce errou|vc errou|"
    r"nao e (?:isso|assim|bem assim)\b|nao era (?:isso|assim)\b|nada a ver\b)"
)

# A pessoa contando algo duradouro sobre si: "eu uso o Neovim", "meu notebook é um Dell", "prefiro respostas curtas"
_SELF_RE = re.compile(
    r"^(?:(?:so )?(?:pra|para) (?:voce|vc) saber,?\s*|anota(?: ai)?,?\s*|fica sabendo,?\s*)?"
    r"(?:eu (?:uso|moro|trabalho|tenho|prefiro|gosto|nao gosto|sou|estudo|programo|costumo)\b|"
    r"(?:o )?meu |(?:a )?minha |(?:os )?meus |(?:as )?minhas |prefiro |gosto de |nao gosto de |sou )"
)
# Coisas do momento não são fatos duradouros
_TRANSIENT_RE = re.compile(r"\b(?:agora|hoje|ontem|esta|estao|ta|caiu|travou|travando|parou|lent[oa]|erro|deu|nao (?:funciona|liga|abre|sobe))\b")
_QUESTION_START_RE = re.compile(r"^(?:qual|quais|como|quando|onde|quem|o que|que|por ?que|quanto|quantos|quantas|sera|voce|vc|pode|consegue)\b")
_TAG_QUESTION_RE = re.compile(r",?\s*(?:ta|ok|certo|beleza|blz|viu)\s*\?$")
SELF_CHARS = 200

_NOTE_RE = re.compile(r"<lembr\w{0,3}>(.*?)</lembr\w{0,3}>", re.S | re.I)
_NOTE_OPEN_RE = re.compile(r"<lembr\w{0,3}>", re.I)


def fold(text: str) -> str:
    """Minúsculas, sem acentos."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def _stem(word: str) -> str:
    """
    Radical grosseiro, bom para plurais e flexões do português: 'contratos' e 'contrato' viram 'contra',
    'servidores' e 'servidor', 'servid'. A busca casa pelo começo da palavra.
    """
    if len(word) > 4 and word.endswith("s") and not word.isdigit():
        word = word[:-1]
    return word[:6] if len(word) > 6 and not word.isdigit() else word


def terms(text: str, limit: int = 12) -> List[str]:
    """Radicais das palavras que importam na frase."""
    words = re.findall(r"\w{3,}", fold(text))
    return list(dict.fromkeys(_stem(w) for w in words if w not in _STOP))[:limit]


def is_correction(text: str) -> bool:
    return bool(_CORRECTION_RE.search(fold(" ".join(text.split()))))


def strip_notes(text: str) -> str:
    """Tira as anotações <lembrar> e uma anotação que ficou aberta no fim."""
    text = _NOTE_RE.sub("", text)
    opened = _NOTE_OPEN_RE.search(text)
    return (text[:opened.start()] if opened else text).rstrip()


def find_notes(text: str) -> List[str]:
    return [" ".join(note.split()) for note in _NOTE_RE.findall(text) if note.strip()]


def excerpt(text: str, query: str, size: int) -> str:
    """
    A janela de uns 'size' caracteres do texto com mais palavras da pergunta, sem cortar palavras.
    Um trecho de 180 palavras costuma ter a resposta numa frase só: o resto custaria tempo de leitura ao modelo.
    """
    text = " ".join(text.split())
    if len(text) <= size:
        return text
    words = text.split(" ")
    wanted = terms(query)
    hits = [1 if any(fold(word).strip(".,;:!?()\"'").startswith(t) for t in wanted) else 0 for word in words]
    # Quantas palavras cabem, em média, na janela
    span = max(5, int(len(words) * size / len(text)))
    counts, current = [], sum(hits[:span])
    for start in range(0, max(1, len(words) - span + 1)):
        if start:
            current += hits[start + span - 1] - hits[start - 1]
        counts.append(current)
    # Entre as janelas com mais palavras da pergunta, a do meio: a frase que importa fica no centro, não na borda
    best = max(counts)
    ties = [start for start, count in enumerate(counts) if count == best]
    best_start = ties[len(ties) // 2]
    piece = " ".join(words[best_start:best_start + span])
    return ("…" if best_start else "") + piece + ("…" if best_start + span < len(words) else "")


def chunks(text: str, words_per_chunk: int = CHUNK_WORDS, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Janelas de palavras que se sobrepõem um pouco, para uma frase não ficar partida entre duas."""
    words = text.split()
    if len(words) <= words_per_chunk:
        return [" ".join(words)] if len(words) >= 8 else []
    step = words_per_chunk - overlap
    return [" ".join(words[i:i + words_per_chunk]) for i in range(0, len(words) - overlap, step) if len(words[i:i + words_per_chunk]) >= 8]


@dataclass
class Hit:
    id: int
    kind: str
    source: str
    text: str
    created: float
    score: float
    # Parte das palavras da pergunta que o trecho contém
    coverage: float = 0.0


class Recall:
    """A memória em disco. Segura para usar de mais de uma thread."""

    def __init__(self, path: Path = DB_FILE) -> None:
        self.path = path
        self._db: Optional[sqlite3.Connection] = None
        self._lock = threading.RLock()
        # O último turno guardado, para "esquece isso" e para as correções
        self.last: Optional[Tuple[int, str]] = None
        # A última pergunta respondida, guardada ou não
        self.last_question = ""

    # ---- banco

    def _connect(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self.path), check_same_thread=False)
            db.executescript("""
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                CREATE TABLE IF NOT EXISTS items(
                    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL DEFAULT '',
                    key TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, created REAL NOT NULL,
                    digest TEXT NOT NULL UNIQUE, bad INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS items_source ON items(kind, source);
                CREATE INDEX IF NOT EXISTS items_key ON items(key);
                CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
                    text, content='items', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
                CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
                    INSERT INTO search(rowid, text) VALUES (new.id, new.text); END;
                CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
                    INSERT INTO search(search, rowid, text) VALUES ('delete', old.id, old.text); END;
                CREATE TABLE IF NOT EXISTS studied(folder TEXT PRIMARY KEY, created REAL NOT NULL);
            """)
            self._db = db
        return self._db

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def _insert(self, kind: str, text: str, source: str = "", key: str = "", created: Optional[float] = None) -> Optional[int]:
        digest = hashlib.sha1(f"{kind}\0{source}\0{fold(' '.join(text.split()))}".encode()).hexdigest()
        cursor = self._connect().execute(
            "INSERT OR IGNORE INTO items(kind, source, key, text, created, digest) VALUES (?, ?, ?, ?, ?, ?)",
            (kind, source, key, text, created or time.time(), digest),
        )
        return cursor.lastrowid if cursor.rowcount else None

    def count(self, kind: Optional[str] = None) -> int:
        with self._lock:
            sql, args = ("SELECT count(*) FROM items WHERE kind = ?", (kind,)) if kind else ("SELECT count(*) FROM items", ())
            return self._connect().execute(sql, args).fetchone()[0]

    # ---- aprender

    def remember_turn(self, question: str, answer: str, conversation: str = "") -> Optional[int]:
        """Guarda uma pergunta e a resposta. Conversa de uma palavra ou resposta vazia não vale a pena."""
        question, answer = " ".join(question.split()), strip_notes(answer).strip()
        if len(terms(question)) < 1 or len(answer) < 20:
            return None
        if len(answer) > TURN_ANSWER_CHARS:
            answer = answer[:TURN_ANSWER_CHARS].rsplit(" ", 1)[0] + "…"
        with self._lock, self._connect() as db:
            item = self._insert(TURN, f"{question}\n{answer}", conversation, fold(question))
            if item and item % 200 == 0:
                # De vez em quando, as conversas mais velhas além do limite saem
                db.execute("DELETE FROM items WHERE kind = ? AND id NOT IN (SELECT id FROM items WHERE kind = ? ORDER BY id DESC LIMIT ?)",
                           (TURN, TURN, MAX_TURNS))
        if item:
            self.last = (item, question)
        return item

    def remember_fact(self, text: str, source: str = "") -> Optional[int]:
        text = " ".join("".join(c for c in text if c.isprintable()).split()).strip(" .")
        if len(text) < 6:
            return None
        text = text[:FACT_CHARS]
        with self._lock, self._connect() as db:
            item = self._insert(FACT, text, source, fold(text))
            # Passando do limite, os fatos mais velhos saem
            db.execute("DELETE FROM items WHERE kind = ? AND id NOT IN (SELECT id FROM items WHERE kind = ? ORDER BY id DESC LIMIT ?)",
                       (FACT, FACT, MAX_FACTS))
        return item

    def remember_statement(self, question: str, notes: Sequence[str] = ()) -> Optional[str]:
        """
        Guarda, com as palavras da própria pessoa, algo duradouro que ela contou sobre si. O modelo não escreve na
        memória: uma anotação <lembrar> dele só serve de sinal, e só vale se tiver a ver com o que a pessoa disse.
        Retorna o fato guardado, ou None.
        """
        said = " ".join(question.split())
        folded = _TAG_QUESTION_RE.sub("", fold(said)).strip(" .!")
        if not folded or "?" in folded or _QUESTION_START_RE.match(folded) or len(said) > SELF_CHARS:
            return None
        wanted = set(terms(said, 30))
        grounded = any(set(terms(note, 30)) & wanted for note in notes)
        if not (_SELF_RE.match(folded) or grounded) or _TRANSIENT_RE.search(folded):
            return None
        fact = f"O usuário disse: {said.rstrip(' .')}"
        return fact if self.remember_fact(fact, "dito") else None

    def learn_correction(self, text: str) -> Optional[str]:
        """
        Se a pessoa corrigiu a resposta anterior, ela para de ser lembrada e a correção vira um fato.
        Retorna a pergunta corrigida (para quem chamou esquecer a resposta em cache), ou None.
        """
        question = self.last_question
        if not question or not is_correction(text):
            return None
        if self.last:
            with self._lock, self._connect() as db:
                db.execute("UPDATE items SET bad = 1 WHERE id = ?", (self.last[0],))
        self.remember_fact(f"Sobre \"{question[:90]}\", o usuário corrigiu: {text}", "correção")
        self.last, self.last_question = None, ""
        return question

    def learn(self, question: str, reply, conversation: str = "") -> List[str]:
        """
        Aprende com um pedido respondido (core.agent.Reply). A resposta só é guardada se não veio da internet
        nem de telas e área de transferência, que podem trazer texto de terceiros; um fato sobre a pessoa, só se
        a pergunta não usou habilidades nem levou junto conteúdo de arquivos ou trechos guardados. Retorna os fatos
        guardados.
        """
        from config import config

        self.last, self.last_question = None, "" if reply.error else " ".join(question.split())
        if reply.error or reply.instant:
            return []
        if not set(reply.tools) & (set(config.ONLINE_SKILLS) | UNTRUSTED_TOOLS):
            self.remember_turn(question, reply.text, conversation)
        if reply.tools or reply.outside:
            return []
        fact = self.remember_statement(question, reply.notes)
        return [fact] if fact else []

    def forget_answer(self, question: str) -> int:
        """A resposta a essa pergunta foi avaliada como ruim: deixa de ser lembrada."""
        with self._lock, self._connect() as db:
            return db.execute("UPDATE items SET bad = 1 WHERE kind = ? AND key = ?", (TURN, fold(" ".join(question.split())))).rowcount

    def index_document(self, path: str, text: str, kind: str = DOC) -> Tuple[int, bool]:
        """
        Guarda os trechos de um arquivo, no lugar dos de uma leitura anterior.
        Retorna quantos trechos entraram e se o arquivo era grande demais para entrar inteiro.
        """
        pieces = chunks(text)
        cut = len(pieces) > MAX_DOC_CHUNKS
        pieces = pieces[:MAX_DOC_CHUNKS]
        name = Path(path).name
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM items WHERE kind = ? AND source = ?", (kind, path))
            now = time.time()
            for number, piece in enumerate(pieces):
                self._insert(kind, piece, path, f"{name}#{number}", now)
            if kind == DOC:
                # Só os documentos lidos mais recentemente ficam
                db.execute(
                    "DELETE FROM items WHERE kind = ? AND source NOT IN "
                    "(SELECT source FROM items WHERE kind = ? GROUP BY source ORDER BY max(created) DESC LIMIT ?)",
                    (DOC, DOC, MAX_DOCUMENTS),
                )
        return len(pieces), cut

    def add_studied(self, folder: str) -> None:
        with self._lock, self._connect() as db:
            db.execute("INSERT OR REPLACE INTO studied VALUES (?, ?)", (folder, time.time()))

    def studied(self) -> List[str]:
        with self._lock:
            return [row[0] for row in self._connect().execute("SELECT folder FROM studied ORDER BY folder")]

    def drop_source_prefix(self, kind: str, prefix: str) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM items WHERE kind = ? AND (source = ? OR source LIKE ? ESCAPE '\\')",
                       (kind, prefix, prefix.rstrip("/").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"))

    # ---- esquecer

    def facts(self) -> List[Tuple[int, str]]:
        with self._lock:
            return list(self._connect().execute("SELECT id, text FROM items WHERE kind = ? AND bad = 0 ORDER BY id", (FACT,)))

    def forget(self, item: int) -> bool:
        with self._lock, self._connect() as db:
            return db.execute("DELETE FROM items WHERE id = ?", (item,)).rowcount > 0

    def forget_last(self) -> bool:
        """Esquece o último turno guardado e o que foi anotado depois dele."""
        if not self.last:
            return False
        item, _ = self.last
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM items WHERE id = ? OR (kind = ? AND id > ?)", (item, FACT, item))
        self.last = None
        return True

    def forget_conversation(self, conversation: str) -> None:
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM items WHERE kind = ? AND source = ?", (TURN, conversation))
        if self.last and conversation:
            self.last = None

    def clear(self, kinds: Sequence[str] = (TURN, FACT, DOC)) -> None:
        with self._lock, self._connect() as db:
            db.execute(f"DELETE FROM items WHERE kind IN ({','.join('?' * len(kinds))})", tuple(kinds))
            if STUDY in kinds:
                db.execute("DELETE FROM studied")
        self.last = None

    # ---- lembrar

    def search(self, query: str, kinds: Optional[Sequence[str]] = None, limit: int = 4, strict: bool = True,
               exclude: Set[str] = frozenset()) -> List[Hit]:
        """
        Os trechos mais relevantes. Com 'strict', só os que cobrem boa parte da pergunta: um trecho que só
        compartilha uma palavra comum não entra na conversa.
        """
        wanted = terms(query)
        if not wanted:
            return []
        match = " OR ".join(f'"{t}"*' if len(t) >= 4 else f'"{t}"' for t in wanted)
        sql = ("SELECT items.id, kind, source, key, items.text, created, bm25(search) FROM search JOIN items ON items.id = search.rowid "
               "WHERE search MATCH ? AND bad = 0")
        args: list = [match]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        sql += " ORDER BY bm25(search) LIMIT 40"
        with self._lock:
            try:
                rows = self._connect().execute(sql, args).fetchall()
            except sqlite3.Error:
                return []
        needed = min(2, len(wanted)) if strict else 1
        hits = []
        for item, kind, source, key, text, created, rank in rows:
            if key and key in exclude:
                continue
            # Uma palavra só ("Palmeiras?") não basta para trazer uma conversa antiga: o trecho seria quase aleatório
            if strict and kind == TURN and len(wanted) < 2:
                continue
            words = set(re.findall(r"\w+", fold(text)))
            found = sum(1 for t in wanted if t in words or any(w.startswith(t) for w in words))
            coverage = found / len(wanted)
            # Um fato é curto e específico: basta uma palavra rara em comum; conversas antigas exigem sinal forte
            floor = FACT_COVERAGE if kind == FACT else (TURN_COVERAGE if kind == TURN else TEXT_COVERAGE)
            if found < (1 if kind == FACT else needed) or (strict and coverage < floor):
                continue
            score = -rank * WEIGHT.get(kind, 1.0) * coverage
            if kind == TURN:
                # Conversas velhas pesam menos: 90 dias valem metade
                score /= 1 + (time.time() - created) / (90 * 86400)
            hits.append(Hit(item, kind, source, text, created, score, coverage))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    def context_for(self, query: str, exclude: Set[str] = frozenset(), only_facts: bool = False,
                    max_chars: int = CONTEXT_CHARS) -> Tuple[str, List[Hit]]:
        """O bloco que acompanha a pergunta, ou "" quando nada é relevante o bastante."""
        kinds = (FACT,) if only_facts else (FACT, TURN, DOC, STUDY)
        hits = self.search(query, kinds, limit=6, exclude=exclude)
        lines, used, size = [], [], len(HEADER)
        for hit in hits:
            line = _describe(hit, query)
            if size + len(line) > max_chars:
                if used:
                    break
                line = line[:max_chars - size].rsplit(" ", 1)[0] + "…"
            lines.append(line)
            used.append(hit)
            size += len(line) + 1
        return (HEADER + "\n" + "\n".join(lines), used) if lines else ("", [])

    # ---- migração

    def migrate_knowledge(self, path: Path) -> int:
        """Traz para cá a base de estudo antiga (knowledge.json) e a renomeia. Retorna quantos trechos vieram."""
        import json

        if not path.is_file():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        by_file: dict = {}
        for chunk in data.get("chunks", []):
            by_file.setdefault(chunk.get("file", ""), []).append(chunk.get("text", ""))
        total = 0
        for file, texts in by_file.items():
            # Os trechos antigos se sobrepunham em 100 palavras; o texto refeito é dividido de novo
            words: List[str] = []
            for text in texts:
                piece = text.split()
                words.extend(piece[100:] if words else piece)
            total += self.index_document(file, " ".join(words), STUDY)[0]
        for folder in data.get("sources", []):
            self.add_studied(folder)
        path.rename(path.with_suffix(".json.migrado"))
        return total


def _describe(hit: Hit, query: str = "") -> str:
    if hit.kind == FACT:
        return f"- (anotado) {hit.text}"
    if hit.kind == TURN:
        question, _, answer = hit.text.partition("\n")
        day = datetime.fromtimestamp(hit.created).strftime("%d/%m")
        return f"- (conversa de {day}) O usuário perguntou: {question[:150]} → Você respondeu: {excerpt(answer, query, EXCERPT_CHARS - 150)}"
    return f"- (trecho de {Path(hit.source).name}) {excerpt(hit.text, query, EXCERPT_CHARS)}"


recall = Recall()
