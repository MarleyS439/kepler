"""
Histórico de conversas: cada conversa fica num arquivo, para ser reaberta e pesquisada depois.

Guarda só o que a pessoa perguntou e o que o assistente respondeu. O conteúdo de páginas, arquivos e outras
saídas de ferramentas fica de fora: pode ser grande e trazer dados que ninguém pediu para guardar. Os arquivos
só podem ser lidos pelo próprio usuário, e "excluir a conversa" apaga também o arquivo dela.
"""

import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.paths import BASE_DIR
from core import settings

# "conversas/" guarda as exportações do /save; o histórico automático fica à parte
FOLDER = BASE_DIR / "historico"
# As mais antigas saem quando passa disto
MAX_CONVERSATIONS = 200
TITLE_CHARS = 70
_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")

# Conversa em andamento; None até a primeira resposta
_current: Optional[str] = None


def enabled() -> bool:
    """Indica se as conversas são guardadas."""
    return settings.load().get("conversations") is not False


def set_enabled(value: bool) -> None:
    settings.save(conversations=value)


def current() -> Optional[str]:
    return _current


def new_conversation() -> None:
    """A próxima resposta começa uma conversa nova; a anterior continua guardada."""
    global _current
    _current = None


def _title(turns: List[Dict[str, str]]) -> str:
    first = next((t["content"] for t in turns if t["role"] == "user"), "Conversa")
    first = " ".join(first.split())
    return first if len(first) <= TITLE_CHARS else first[: TITLE_CHARS - 1].rstrip() + "…"


def _path(conversation: str) -> Path:
    if not _ID_RE.match(conversation):
        raise ValueError(f"Conversa inválida: {conversation}")
    return FOLDER / f"{conversation}.json"


def _write(path: Path, data: Dict[str, Any]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    os.chmod(FOLDER, 0o700)
    temporary = path.with_suffix(".tmp")
    with open(os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as output:
        json.dump(data, output, ensure_ascii=False, indent=1)
    temporary.replace(path)


def record(question: str, answer: str, asked: Optional[datetime] = None) -> Optional[str]:
    """
    Acrescenta uma pergunta e a resposta à conversa em andamento, criando o arquivo na primeira. Cada uma guarda a
    hora ("at"): a pergunta, a de quando foi feita ('asked'); a resposta, a de agora. Ao abrir a conversa de novo, a
    janela separa os dias com elas.
    O histórico do modelo perde as mensagens antigas para caber no contexto; o arquivo não perde.
    Retorna o identificador da conversa, ou None se nada foi guardado.
    """
    global _current
    if not enabled() or not question.strip() or not answer.strip():
        return None
    now = datetime.now()
    data: Dict[str, Any] = {}
    if _current:
        try:
            data = load(_current)
        except (OSError, ValueError):
            data = {}
    if not data:
        _current = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        data = {"id": _current, "started": now.isoformat(timespec="seconds"), "turns": []}
    data["turns"] += [
        {"role": "user", "content": question.strip(), "at": (asked or now).isoformat(timespec="seconds")},
        {"role": "assistant", "content": answer.strip(), "at": now.isoformat(timespec="seconds")},
    ]
    data.update(title=_title(data["turns"]), updated=now.isoformat(timespec="seconds"))
    try:
        _write(_path(_current), data)
        _prune()
    except OSError:
        return None
    return _current


def _prune() -> None:
    files = sorted(FOLDER.glob("*.json"), key=lambda path: path.stat().st_mtime)
    for old in files[:-MAX_CONVERSATIONS]:
        old.unlink(missing_ok=True)


def load(conversation: str) -> Dict[str, Any]:
    """
    Lê uma conversa guardada.

    Raises:
        ValueError: Identificador inválido ou arquivo ilegível.
        FileNotFoundError: A conversa não existe mais.
    """
    try:
        return json.loads(_path(conversation).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Não consegui ler a conversa {conversation}.") from exc


def open_conversation(conversation: str, history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Põe uma conversa guardada no lugar da atual; as próximas respostas continuam nela."""
    global _current
    data = load(conversation)
    del history[1:]
    summary = str(data.get("rolling_summary") or "").strip()
    if summary:
        from memory.memory import DIGEST_PREFIX, set_rolling_summary

        set_rolling_summary(summary)
        history.append({"role": "system", "content": f"{DIGEST_PREFIX}\n{summary}"})
    history.extend({"role": t["role"], "content": t["content"]} for t in data.get("turns", []) if t.get("role") in ("user", "assistant"))
    _current = conversation
    return data


def save_rolling_summary(summary: str) -> None:
    """Persiste o resumo rolante no JSON da conversa ativa, se houver uma."""
    if not _current or not summary.strip():
        return
    try:
        path = _path(_current)
        if not path.is_file():
            return
        data = load(_current)
        data["rolling_summary"] = summary.strip()
        _write(path, data)
    except (OSError, ValueError):
        pass


def listing(query: str = "", limit: int = 100) -> List[Dict[str, Any]]:
    """Conversas guardadas, da mais recente para a mais antiga. Com 'query', só as que citam todas as palavras dela."""
    from actions.intent_router import normalize_input

    words = normalize_input(query).split()
    loaded = []
    for path in FOLDER.glob("*.json") if FOLDER.exists() else []:
        try:
            loaded.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    # Uma conversa antiga que foi continuada sobe para o topo
    loaded.sort(key=lambda entry: (entry[1].get("updated", ""), entry[0].stem), reverse=True)
    items = []
    for path, data in loaded:
        turns = data.get("turns", [])
        if words:
            text = normalize_input(" ".join([data.get("title", "")] + [t.get("content", "") for t in turns]))
            if not all(word in text for word in words):
                continue
        items.append({
            "id": data.get("id", path.stem), "title": data.get("title") or "Conversa", "updated": data.get("updated", ""),
            "questions": sum(t.get("role") == "user" for t in turns), "current": data.get("id") == _current,
            # Para a busca da janela, que filtra sem pedir de novo
            "search": normalize_input(" ".join(t.get("content", "")[:300] for t in turns if t.get("role") == "user"))[:1500],
        })
        if len(items) >= limit:
            break
    return items


def delete(conversation: str) -> bool:
    """Apaga uma conversa guardada. Retorna False se ela não existia."""
    global _current
    path = _path(conversation)
    if conversation == _current:
        _current = None
    _forget(conversation)
    if not path.exists():
        return False
    path.unlink()
    return True


def _forget(conversation: str) -> None:
    """Apagar uma conversa apaga também o que a memória pesquisável guardou dela."""
    try:
        from memory.recall import recall

        recall.forget_conversation(conversation)
    except Exception:
        pass


def drop_last() -> None:
    """Tira a última pergunta e a resposta da conversa em andamento, para uma resposta refeita ficar no lugar."""
    if not _current:
        return
    try:
        data = load(_current)
    except (OSError, ValueError):
        return
    try:
        from memory.recall import recall

        recall.forget_last()
    except Exception:
        pass
    if len(data.get("turns", [])) >= 2:
        data["turns"] = data["turns"][:-2]
        try:
            _write(_path(_current), data)
        except OSError:
            pass


def delete_current() -> None:
    """Apaga o arquivo da conversa em andamento, se houver um."""
    if _current:
        delete(_current)
