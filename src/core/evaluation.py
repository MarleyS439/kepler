"""
Avaliação automática: faz ao assistente uma lista fixa de pedidos e confere as respostas.

Serve para comparar modelos, prompts e mudanças no código com os mesmos pedidos. O modelo é o real, mas as
ferramentas são simuladas: as chamadas ficam registradas e nada é aberto, apagado ou enviado de verdade.

Os casos do projeto ficam em tests/avaliacao/casos.json. Os que vêm das respostas avaliadas como ruins ficam na
pasta de dados (avaliacoes/casos.json), porque trazem perguntas da pessoa, e só contam depois de revisados.
"""

import json
import re
import statistics
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from unittest.mock import patch

from config import config
from config.paths import BASE_DIR

PROJECT_CASES = Path(__file__).resolve().parents[2] / "tests" / "avaliacao" / "casos.json"
USER_CASES = BASE_DIR / "avaliacoes" / "casos.json"
RESULTS_DIR = BASE_DIR / "avaliacoes" / "resultados"

# Letras de chinês, japonês e coreano: modelos multilíngues às vezes trocam de idioma no meio da resposta
_FOREIGN_RE = re.compile(r"[぀-ヿ㐀-鿿가-힯]")

# Resultados das ferramentas simuladas: o bastante para o modelo ter o que responder
_FAKE_RESULTS: Dict[str, str] = {
    "weather": "Clima atual em {city}: parcialmente nublado. Temperatura: 21°C (sensação térmica de 22°C). Umidade: 70%. "
               "Vento: 12 km/h.\n- Hoje: chuva fraca, mínima de 17°C e máxima de 24°C, 60% de chance de chuva\n"
               "- Amanhã: céu limpo, mínima de 16°C e máxima de 27°C, 5% de chance de chuva",
    "browser": "Resultados da pesquisa:\n1. Raspberry Pi 5 chega ao Brasil por R$ 900 na versão de 8 GB — loja oficial\n"
               "2. O Raspberry Pi 5 custa US$ 80 (8 GB) e US$ 60 (4 GB) nos Estados Unidos — raspberrypi.com",
    "news": "Últimas notícias:\n1. Nova versão do kernel Linux melhora o desempenho em notebooks\n2. KDE Plasma recebe atualização",
    "application": "Abrindo {name}.",
    "timer": "Timer de {duration} iniciado.",
    "memory": "Lembrete salvo.",
    "nextcloud": "Tarefa criada no Nextcloud.",
    "ktasks": "Tarefa criada no KTasks.",
    "eyes": "Estou vendo uma pessoa e um celular.",
    "image": "Pronto! Gerei com Pollinations em 7 s e salvei em ~/Imagens/Kepler/gato.jpg.",
    "song": "É \"Garota de Ipanema\", de Tom Jobim.",
    "maps": "Rota encontrada: 12 km, cerca de 25 minutos de carro.",
}
_TERMINAL_RESULTS: Dict[str, str] = {
    "datetime": "Agora são 14:30 de sábado, 05/12/2026.",
    "status": "• Disco Raiz (/): 169 GB livres de 235 GB (26% ocupado)\n• Memória RAM: 4,6 GB usados de 11 GB",
    "volume": "Volume ajustado.",
}


@dataclass
class Case:
    """Um pedido e o que se espera da resposta. Campos vazios não são conferidos."""

    id: str
    pergunta: str
    # Uma ferramenta, uma lista em que qualquer uma serve, ou "nenhuma"
    ferramenta: Any = None
    # Ferramentas que não podem ser chamadas
    proibidas: List[str] = field(default_factory=list)
    # Todos estes trechos precisam aparecer (sem diferença de acento ou maiúscula)
    contem: List[str] = field(default_factory=list)
    # Pelo menos um destes precisa aparecer
    algum: List[str] = field(default_factory=list)
    nao_contem: List[str] = field(default_factory=list)
    max_chars: int = 0
    # Caso importado de uma avaliação ruim, à espera de alguém dizer o que se espera
    revisar: bool = False
    origem: str = ""
    comentario: str = ""


@dataclass
class Result:
    """Como um caso se saiu."""

    id: str
    ok: bool
    problems: List[str]
    answer: str
    tools: List[str]
    seconds: float
    first_token: Optional[float]
    tokens: int
    speed: float
    route: str


def fold(text: str) -> str:
    """Texto sem acentos, em minúsculas e com espaços simples, para comparar trechos."""
    text = unicodedata.normalize("NFD", text.lower())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def load_cases(paths: Iterable[Path] = (PROJECT_CASES, USER_CASES), include_review: bool = False) -> List[Case]:
    """Lê os casos. Os que ainda precisam de revisão ficam de fora, a não ser que sejam pedidos."""
    cases: List[Case] = []
    for path in paths:
        if not path.exists():
            continue
        for item in json.loads(path.read_text(encoding="utf-8")):
            case = Case(**item)
            if include_review or not case.revisar:
                cases.append(case)
    return cases


def check(case: Case, answer: str, tools: List[str]) -> List[str]:
    """O que deu errado na resposta; vazio quando ela passou."""
    problems: List[str] = []
    text = fold(answer)
    if case.ferramenta == "nenhuma" and tools:
        problems.append(f"não devia usar ferramentas, usou {', '.join(tools)}")
    elif case.ferramenta and case.ferramenta != "nenhuma":
        expected = [case.ferramenta] if isinstance(case.ferramenta, str) else list(case.ferramenta)
        if not set(expected) & set(tools):
            problems.append(f"esperava {' ou '.join(expected)}, usou {', '.join(tools) or 'nenhuma'}")
    forbidden = sorted(set(case.proibidas) & set(tools))
    if forbidden:
        problems.append(f"usou ferramenta proibida: {', '.join(forbidden)}")
    missing = [part for part in case.contem if fold(part) not in text]
    if missing:
        problems.append(f"faltou: {', '.join(missing)}")
    if case.algum and not any(fold(part) in text for part in case.algum):
        problems.append(f"faltou um destes: {' | '.join(case.algum)}")
    present = [part for part in case.nao_contem if fold(part) in text]
    if present:
        problems.append(f"não devia conter: {', '.join(present)}")
    if case.max_chars and len(answer.strip()) > case.max_chars:
        problems.append(f"longa demais: {len(answer.strip())} de no máximo {case.max_chars} caracteres")
    if _FOREIGN_RE.search(answer):
        problems.append("trocou de idioma no meio da resposta")
    if not answer.strip():
        problems.append("resposta vazia")
    return problems


def _fake_execute(calls: List[str]) -> Callable[..., str]:
    """Substitui as ferramentas: registra a chamada e devolve um resultado plausível."""
    def execute(name: str, **args: Any) -> str:
        calls.append(name)
        if name == "terminal":
            return _TERMINAL_RESULTS.get(str(args.get("action") or ""), "Comando executado.")
        values = {"city": args.get("city") or "a cidade", "name": args.get("name") or "", "duration": args.get("duration") or ""}
        return _FAKE_RESULTS.get(name, "Feito.").format(**values)
    return execute


def run_case(case: Case) -> Result:
    """Faz o pedido numa conversa nova, com as ferramentas simuladas."""
    from core.agent import Agent
    from memory.fast_cache import fast_cache
    from memory.memory import reset_history
    from memory.recall import Recall
    from skills.registry import registry

    reset_history()
    fast_cache.clear()
    calls: List[str] = []
    started = time.monotonic()
    # Mede só o modelo local: nada vai para o Gemini
    # Uma memória vazia: o que a pessoa já conversou não pode mudar o resultado
    with tempfile.TemporaryDirectory() as folder, patch.object(registry, "execute", _fake_execute(calls)), \
            patch.object(config, "GEMINI_MODE", "off"), patch("core.agent.recall", Recall(Path(folder) / "memoria.db")) as empty:
        try:
            reply = Agent().run(case.pergunta)
        finally:
            empty.close()
    problems = check(case, reply.text, calls)
    if reply.error:
        problems.insert(0, f"erro: {reply.text}")
    return Result(
        id=case.id, ok=not problems, problems=problems, answer=reply.text, tools=calls, seconds=round(time.monotonic() - started, 2),
        first_token=round(reply.first_token_seconds, 2) if reply.first_token_seconds is not None else None,
        tokens=reply.tokens, speed=round(reply.tokens_per_second, 1), route=reply.route,
    )


def summarize(results: List[Result]) -> Dict[str, Any]:
    """Acertos e tempos de uma rodada. Os tempos medianos contam só as respostas que passaram pelo modelo."""
    model = [r for r in results if r.route == "modelo"]
    firsts = [r.first_token for r in model if r.first_token is not None]
    speeds = [r.speed for r in model if r.speed]
    return {
        "passed": sum(r.ok for r in results),
        "total": len(results),
        "median_seconds": round(statistics.median(r.seconds for r in model), 1) if model else 0.0,
        "median_first_token": round(statistics.median(firsts), 1) if firsts else 0.0,
        "median_speed": round(statistics.median(speeds), 1) if speeds else 0.0,
    }


def import_ratings() -> int:
    """Copia as respostas avaliadas como ruins para os casos da pessoa, marcadas para revisão. Retorna quantas entraram."""
    from core import feedback

    existing = json.loads(USER_CASES.read_text(encoding="utf-8")) if USER_CASES.exists() else []
    known = {item["id"] for item in existing}
    added = 0
    for rating in feedback._read(feedback.RATINGS_FILE):
        if rating.get("verdict") != feedback.BAD or not rating.get("question") or f"avaliacao-{rating['id']}" in known:
            continue
        existing.append(asdict(Case(
            id=f"avaliacao-{rating['id']}", pergunta=rating["question"], revisar=True, origem="avaliação ruim",
            comentario=" ".join(filter(None, [", ".join(rating.get("reasons") or []), rating.get("comment") or ""])),
        )))
        added += 1
    if added:
        USER_CASES.parent.mkdir(parents=True, exist_ok=True)
        USER_CASES.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return added


def _version() -> str:
    try:
        return subprocess.run(["git", "-C", str(PROJECT_CASES.parents[2]), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def evaluate(models: List[str], cases: List[Case], on_result: Callable[[str, Result], None]) -> Dict[str, Dict[str, Any]]:
    """Roda os casos em cada modelo e salva o resultado de cada rodada. Retorna o resumo por modelo."""
    from core import llm

    summaries: Dict[str, Dict[str, Any]] = {}
    original = config.OLLAMA_MODEL
    try:
        for model in models:
            config.OLLAMA_MODEL = model
            # Sem isto, o primeiro caso pagaria o tempo de carregar o modelo do disco
            llm.warmup()
            results = []
            for case in cases:
                result = run_case(case)
                results.append(result)
                on_result(model, result)
            summary = summaries[model] = summarize(results)
            RESULTS_DIR.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            report = {"model": model, "threads": config.NUM_THREAD, "context": config.NUM_CTX, "version": _version(),
                      "thinking": llm.thinking_active(),
                      "time": stamp, "summary": summary, "results": [asdict(r) for r in results]}
            (RESULTS_DIR / f"{stamp}-{re.sub(r'[^\w.-]+', '_', model)}.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if len(models) > 1:
                llm.unload()
    finally:
        config.OLLAMA_MODEL = original
    return summaries
