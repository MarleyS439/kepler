"""
Registro de funcionamento e avaliações, para saber o que melhorar. Nada sai do computador.

São dois arquivos em ~/.voice_assistant/avaliacoes/:
  funcionamento.jsonl -> uma linha por pedido, sem o texto da conversa: caminho, habilidades, tempos e sinais de problema
  avaliacoes.jsonl    -> só o que a pessoa avaliou, com o pedido e, se algo deu errado, a resposta e os resultados
"""

import difflib
import json
import os
import re
import time
import uuid
from collections import Counter, OrderedDict, deque
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Deque, Dict, Iterable, List

from config import config
from config.paths import BASE_DIR
from core import settings

FOLDER = BASE_DIR / "avaliacoes"
LOG_FILE = FOLDER / "funcionamento.jsonl"
RATINGS_FILE = FOLDER / "avaliacoes.jsonl"
MAX_LOG_BYTES = 1_000_000
# Pedidos que ainda podem ser avaliados nesta sessão
_MAX_RECENT = 100
_REPEAT_SECONDS = 120
_SLOW_SECONDS = 60

GOOD, BAD = "boa", "ruim"
REASONS: Dict[str, str] = {
    "entendeu": "Não entendeu o pedido",
    "ouviu": "Ouviu errado",
    "acao": "Fez a coisa errada",
    "nao_fez": "Disse que fez, mas não fez",
    "informacao": "Informação errada",
    "demorou": "Demorou demais",
}
SIGNALS: Dict[str, str] = {
    "erro": "o modelo falhou",
    "habilidade": "uma habilidade falhou",
    "nao_soube": "ele não soube responder",
    "interrompido": "você interrompeu",
    "cortada": "a resposta foi cortada",
    "lento": f"levou mais de {_SLOW_SECONDS} s",
    "repetido": "você repetiu o pedido logo depois",
    "fingiu": "escreveu que usou uma ferramenta sem usar",
}

_calls: Deque[Dict[str, Any]] = deque(maxlen=30)
_recent: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()


def outcome(result: str) -> str:
    """Classifica o resultado de uma habilidade: ok, erro, negado (pela pessoa) ou bloqueado (pela segurança)."""
    if result.startswith(("🛡️ Autorização Negada", "Aviso: você não autorizou")):
        return "negado"
    if result.startswith(("🛡️", "Aviso: você desligou", "Aviso: A ferramenta")):
        return "bloqueado"
    return "erro" if result.startswith(("Erro", "Falha", "Aviso", "Não foi possível", "Não consegui")) else "ok"


def _cut(value: Any, limit: int) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


# ---- registro de cada pedido


def begin() -> None:
    """Começa um pedido novo."""
    _calls.clear()


def note_call(name: str, args: Dict[str, Any], result: Any, seconds: float) -> None:
    """Anota uma habilidade usada no pedido atual."""
    _calls.append({
        "name": name, "args": {key: _cut(value, 200) for key, value in args.items() if value not in (None, "")},
        "status": outcome(str(result)), "result": _cut(result, 300), "seconds": round(seconds, 2),
    })


def record(question: str, reply: Any, by_voice: bool = False, interrupted: bool = False, unsure: bool = False) -> str:
    """
    Registra como um pedido terminou.

    Args:
        question: O que a pessoa pediu.
        reply: Resultado do agente (core.agent.Reply).
        by_voice: O pedido foi falado.
        interrupted: A pessoa cancelou a resposta.
        unsure: A resposta é, na prática, um "não sei".

    Returns:
        Identificador para avaliar a resposta.
    """
    calls = list(_calls)
    flags = {
        "erro": reply.error, "habilidade": any(call["status"] == "erro" for call in calls), "nao_soube": unsure,
        "interrompido": interrupted, "cortada": reply.truncated, "lento": reply.seconds > _SLOW_SECONDS, "repetido": _is_repeated(question),
        "fingiu": getattr(reply, "pretended", False),
    }
    entry = {
        "id": uuid.uuid4().hex[:12], "time": datetime.now().isoformat(timespec="seconds"), "version": _version(),
        "route": reply.route, "input": "voz" if by_voice else "texto", "model": config.OLLAMA_MODEL,
        "whisper": config.WHISPER_MODEL_SIZE if by_voice else "", "offline": config.OFFLINE_MODE,
        "seconds": round(reply.seconds, 2), "first": round(reply.first_token_seconds or 0, 2), "tokens": reply.tokens,
        "speed": round(reply.tokens_per_second, 1), "signals": [name for name, on in flags.items() if on],
        "question": _cut(question, 1000), "answer": _cut(reply.text, 1500), "calls": calls,
    }
    _recent[entry["id"]] = {**entry, "moment": time.monotonic()}
    while len(_recent) > _MAX_RECENT:
        _recent.popitem(last=False)
    if enabled():
        _append(LOG_FILE, _without_text(entry))
    return entry["id"]


def _without_text(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Versão para o registro automático: nem o pedido, nem a resposta, nem o que foi passado às habilidades."""
    kept = {key: value for key, value in entry.items() if key not in ("question", "answer", "calls")}
    kept["calls"] = [
        {"name": call["name"], "action": re.sub(r"\W", "", call["args"].get("action", ""))[:30], "status": call["status"], "seconds": call["seconds"]}
        for call in entry["calls"]
    ]
    return kept


def _is_repeated(question: str) -> bool:
    if not _recent:
        return False
    last = next(reversed(_recent.values()))
    return (
        time.monotonic() - last["moment"] < _REPEAT_SECONDS
        and difflib.SequenceMatcher(None, last["question"].lower(), question.lower()).ratio() >= 0.75
    )


@lru_cache(maxsize=1)
def _version() -> str:
    """Começo do commit instalado, para saber se um problema é de antes ou de depois de uma correção."""
    git = config.BASE_DIR / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            head = (git / head[5:]).read_text().strip()
        return head[:7]
    except OSError:
        return ""


def forget_session() -> None:
    """Esquece os pedidos da conversa excluída. O que já foi avaliado continua no arquivo."""
    _recent.clear()
    _calls.clear()


def last_id() -> str:
    """Identificador do último pedido, ou vazio."""
    return next(reversed(_recent), "")


# ---- avaliações


def rate(entry_id: str, verdict: str, reasons: Iterable[str] = (), comment: str = "") -> bool:
    """Salva a avaliação de uma resposta, no lugar da anterior; verdict vazio a desfaz. Retorna False se o pedido não existe mais."""
    ratings = _read(RATINGS_FILE)
    entry = _recent.get(entry_id) or next((r for r in ratings if r.get("id") == entry_id), None)
    if not entry or verdict not in (GOOD, BAD, ""):
        return False
    ratings = [r for r in ratings if r.get("id") != entry_id]
    if verdict == BAD:
        # Resposta ruim não pode virar memória
        try:
            from memory.recall import recall

            recall.forget_answer(entry.get("question", ""))
        except Exception:
            pass
    if verdict:
        saved = {key: value for key, value in entry.items() if key != "moment"}
        if verdict == GOOD:
            # Para repetir o que deu certo bastam o pedido e o caminho
            saved = {**_without_text(saved), "question": entry["question"]}
        saved.update(verdict=verdict, reasons=[r for r in reasons if r in REASONS], comment=_cut(comment.strip(), 1000))
        ratings.append(saved)
    return _write(RATINGS_FILE, ratings)


def enabled() -> bool:
    """Indica se o registro automático está ligado."""
    return settings.load().get("feedback_log") is not False


def set_enabled(value: bool) -> None:
    """Liga ou desliga o registro automático. Avaliar continua possível."""
    settings.save(feedback_log=value)


def clear() -> None:
    """Apaga o registro e as avaliações."""
    for file in (LOG_FILE, RATINGS_FILE):
        file.unlink(missing_ok=True)


# ---- resumo e relatório


def summary(days: int = 30) -> Dict[str, Any]:
    """Números dos últimos dias e os casos avaliados como ruins, do mais novo ao mais antigo."""
    since = (datetime.now() - timedelta(days=days)).isoformat()
    log = [e for e in _read(LOG_FILE) if str(e.get("time", "")) >= since]
    ratings = [r for r in _read(RATINGS_FILE) if str(r.get("time", "")) >= since]
    uses: Counter = Counter()
    failures: Counter = Counter()
    for entry in log:
        for call in entry.get("calls", []):
            uses[call["name"]] += 1
            failures[call["name"]] += call["status"] == "erro"
    thought = [e["seconds"] for e in log if e.get("route") == "modelo"]
    return {
        "enabled": enabled(), "days": days, "total": len(log),
        "flagged": sum(bool(e.get("signals")) for e in log),
        "instant": sum(e.get("route") != "modelo" for e in log),
        "seconds": round(sum(thought) / len(thought), 1) if thought else 0,
        "good": sum(r.get("verdict") == GOOD for r in ratings), "bad": sum(r.get("verdict") == BAD for r in ratings),
        "signals": [{"text": SIGNALS[name], "count": count} for name, count in Counter(s for e in log for s in e.get("signals", []) if s in SIGNALS).most_common()],
        "skills": [{"name": name, "uses": uses[name], "failures": failures[name]} for name in sorted(uses, key=lambda n: (-failures[n], -uses[n]))],
        "problems": [
            {"id": r["id"], "time": r["time"], "question": r.get("question", ""), "answer": r.get("answer", ""),
             "reasons": [REASONS[name] for name in r.get("reasons", []) if name in REASONS], "comment": r.get("comment", "")}
            for r in reversed(ratings) if r.get("verdict") == BAD
        ],
    }


def report() -> str:
    """Relatório em Markdown, com o que é preciso para reproduzir cada problema."""
    data = summary()
    lines = [
        f"# Funcionamento do {config.ASSISTANT_NAME} em {datetime.now():%d/%m/%Y}", "",
        f"Últimos {data['days']} dias: {data['total']} pedidos, {data['flagged']} com sinal de problema, {data['instant']} respondidos sem o modelo. "
        f"Média com o modelo: {data['seconds']} s. Avaliações: {data['good']} boas e {data['bad']} ruins.", "",
    ]
    if data["signals"]:
        lines += ["## Sinais de problema", "", *(f"- {s['text']}: {s['count']}" for s in data["signals"]), ""]
    if data["skills"]:
        lines += ["## Habilidades", "", "| Habilidade | Usos | Falhas |", "| :--- | ---: | ---: |",
                  *(f"| `{s['name']}` | {s['uses']} | {s['failures']} |" for s in data["skills"]), ""]
    bad = [r for r in reversed(_read(RATINGS_FILE)) if r.get("verdict") == BAD]
    if bad:
        lines += ["## Respostas avaliadas como ruins", ""]
    for r in bad:
        reasons = ", ".join(REASONS[name].lower() for name in r.get("reasons", []) if name in REASONS)
        lines += [f"### {r['time'].replace('T', ' ')}", "", f"- Pedido ({r['input']}): {_quote(r['question'])}", f"- Resposta: {_quote(r.get('answer', ''))}"]
        lines += [f"- Problema: {reasons}"] if reasons else []
        lines += [f"- Esperado: {_quote(r['comment'])}"] if r.get("comment") else []
        lines.append(f"- Caminho: {r['route']}, {r['seconds']} s, `{r['model']}`" + (f", transcrição `{r['whisper']}`" if r.get("whisper") else "") + f", versão {r.get('version') or '?'}")
        for call in r.get("calls", []):
            lines.append(f"- `{call['name']}` {json.dumps(call.get('args', {}), ensure_ascii=False)}: {call['status']}. {_quote(call.get('result', ''))}")
        lines.append("")
    return "\n".join(lines)


def _quote(text: str) -> str:
    return " ".join(str(text).split())


# ---- arquivos


def _read(file: Path) -> List[Dict[str, Any]]:
    entries = []
    try:
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
    except OSError:
        pass
    return entries


def _append(file: Path, entry: Dict[str, Any]) -> None:
    try:
        FOLDER.mkdir(parents=True, exist_ok=True, mode=0o700)
        if file.exists() and file.stat().st_size > MAX_LOG_BYTES:
            kept = _read(file)
            _write(file, kept[len(kept) // 2:])
        with open(os.open(file, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600), "a", encoding="utf-8") as output:
            output.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        # O registro é acessório: um disco cheio não pode derrubar a resposta
        pass


def _write(file: Path, entries: List[Dict[str, Any]]) -> bool:
    new = file.with_suffix(".novo")
    try:
        FOLDER.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(os.open(new, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w", encoding="utf-8") as output:
            output.writelines(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries)
        new.replace(file)
        return True
    except OSError:
        return False
