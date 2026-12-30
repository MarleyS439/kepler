"""
Agente de conversa: decide entre resposta instantânea, documento ativo e ferramentas,
executa as ações e transmite a resposta conforme ela é gerada.

Não conhece terminal nem áudio. Quem exibe ou fala implementa AgentOutput.
"""

import json
import re
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from actions.deterministic_router import handle_deterministic_command
from actions.intent_router import normalize_input
from config import config
from core import llm
from core.privacy import mark_sensitive_turn, reset_sensitive_turn
from core.code_cache import code_cache, locate_code_hints
from core.agent_rules import (
    CHART_HINT, CHART_RETRY, KONSTELA_ACTION_RETRY, KONSTELA_BROWSE_CONTINUE, NO_TOOLS_RETRY,
    _COMPOUND_RE, _GEMINI_RE, _THEN_ACT_RE, _cut_point,
    chart_request, claims_no_tools, has_plot_code, is_deflecting_to_user, is_interactive_browser_goal,
    is_unsure as is_unsure, planned_search as planned_search, planned_search_spec, pretends_tool_use, wants_detail,
)
from core.agent_types import AgentOutput, Reply
from core.tool_calls import (
    ToolCall, ToolTextFilter, extract_text_tool_calls, render_tools, resolve_call, strip_tool_calls, to_model_messages,
)
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import HISTORY, collapse_turn_tools, estimate_tokens, fit_history, refresh_system_prompt
from memory.recall import FACT, fold, recall, terms
from memory.scratch_spill import spill_threshold_for, spill_tool_output
from skills.document import finder
from skills.guardrails import is_private_path, mark_untrusted_web, note_user_text, reset_turn_taint
from skills.registry import registry

# Rodadas de ferramenta por pedido. Uma investigação no computador (ler, buscar, editar, conferir)
# precisa de mais passos do que uma pergunta comum, e uma rodada sem chamada nova encerra o loop.
MAX_TURNS = 8
CODE_MAX_TURNS = 12
KONSTELA_MAX_TURNS = 5
KONSTELA_INTERACTIVE_MAX_TURNS = 8
_SIMPLE_KONSTELA_TAB_OPS = frozenset({
    "new", "close", "close_others", "close_duplicates",
    "next", "prev", "reload", "back", "forward", "stop",
    "switch", "split", "split_close", "split_swap", "split_orientation",
    "bookmark", "fullscreen", "zoom_in", "zoom_out", "zoom_reset",
})
# Um script completo precisa caber nos argumentos da chamada, senão o JSON chega cortado.
WRITING_TOKENS = 2048
# Quanto do resultado de uma habilidade o modelo lê. Nesta classe de CPU, cada 1.000 caracteres custam uns 4 s antes
# da primeira palavra; a maioria das habilidades já devolve bem menos, e o documento precisa do texto
MAX_TOOL_RESULT_CHARS = 3000
TOOL_RESULT_CHARS: Dict[str, int] = {"document": 4400, "filesystem": 6000, "terminal": 4000}
# Resposta normal: permite respostas completas e úteis sem cortar ideias no meio.
SHORT_ANSWER_CHARS = 4000
# Habilidades de estado em tempo real: nunca podem ser substituídas por uma resposta antiga da memória
_LIVE_SKILLS = frozenset({
    "terminal", "weather", "ports", "docker", "media", "timer",
    "browser", "news", "ktasks", "nextcloud", "desktop", "eyes", "song",
})
# Nome com que a memória pesquisável aparece entre as habilidades usadas (skills/policy.py)
RECALL_SKILL = "memoria"
# Quanto da pergunta uma anotação precisa conter para a resposta sair dela, sem ferramentas
ANSWERED_COVERAGE = 0.85


_FRESH_CODE_RE = re.compile(
    r"\b(?:ger[ae]\w*|cri[ae]\w*|fa[zc]a?|escrev\w*|mont[ae]\w*|desenvolv\w*|implement\w*|constru\w*|program\w*|exempl\w*)\b"
    r".*\b(?:codigo|script|programa|funcao|classe|algoritmo|calculadora|jogo|site|pagina|app|api|componente|html|css|js|javascript|python|java|bash|ts|typescript|sql|c\+\+|rust|go)\b"
    r"|\b(?:codigo|script|programa|exemplo)\s+(?:em|de)\s+(?:python|java|js|javascript|html|css|bash|c|cpp|ts|go|rust)\b",
    re.IGNORECASE,
)
_MEMORY_HINT_RE = re.compile(
    r"\b(?:lembr\w*|memor\w*|salvei|guardei|anot\w*|prefer\w*|esquec\w*|sobre mim|"
    r"conversa\s+anterior|conversas\s+anteriores|o\s+que\s+(?:eu\s+)?(?:disse|falei|contei|te\s+falei|te\s+contei)|"
    r"meu\s+(?:servidor|notebook|computador|pc|ip|nome|endere[cç]o|editor|distro|sistema)|"
    r"minha\s+(?:casa|cidade|config\w*|prefer[eê]ncia|distro|nota|anota[cç][aã]o))\b",
    re.IGNORECASE,
)


def _is_fresh_code(query: str) -> bool:
    norm = normalize_input(query)
    return bool(_FRESH_CODE_RE.search(norm) and not _MEMORY_HINT_RE.search(norm))


_WORKSPACE_ACTION_RE = re.compile(
    r"(?:\b[\w.-]+\.(?:py|qml|js|ts|tsx|jsx|java|c|cpp|h|hpp|rs|go|sh|json|toml|ya?ml|md|html|css|sql)\b)|"
    r"\b(?:arquivo|arquivos|pasta|diretorio|repositorio|projeto|workspace|git|diff|branch|commit|"
    r"edite|editar|altera|altere|modifique|corrija|corrigir|conserte|salve|salvar|grave|gravar|"
    r"rode|rodar|execute|executar|teste|testes|pytest|unittest|ruff|linter|build|compile|leia|ler|liste|buscar|busque|"
    r"aqui\s+na\s+pasta|neste\s+projeto|nesse\s+projeto|neste\s+repo)\b",
    re.IGNORECASE,
)


_SNIPPET_ONLY_RE = re.compile(
    r"\b(?:quero|me\s+d[ae]|mostr[ae]|explic[ae]|exemplo\s+de|como\s+(?:fazer|escrever|implementar|funciona))\b.*"
    r"\b(?:codigo|programa|script|funcao|classe|algoritmo|exemplo|python|java|javascript|typescript|rust|go|sql|html|css|bash|shell)\b",
    re.IGNORECASE,
)


def _is_code_snippet_only(query: str, hints: str = "") -> bool:
    """Verdadeiro quando o usuário pediu apenas um exemplo/explicação de código sem mexer no projeto."""
    if hints:
        return False
    norm = normalize_input(query)
    if _WORKSPACE_ACTION_RE.search(norm):
        return False
    return _is_fresh_code(query) or bool(_SNIPPET_ONLY_RE.search(norm))


class _HeldOutput:
    """Repassa os eventos, mas guarda o texto: se o modelo errar o gráfico, a resposta errada nem aparece."""

    def __init__(self, out: "AgentOutput") -> None:
        self._out = out
        self._held: List[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._out, name)

    def text(self, delta: str) -> None:
        self._held.append(delta)

    def release(self) -> None:
        if self._held:
            self._out.text("".join(self._held))
        self._held.clear()


class Agent:
    """Processa um pedido do usuário por vez, mantendo o histórico coerente inclusive em interrupções."""

    def __init__(self) -> None:
        # Arquivos oferecidos na última resposta, à espera de o usuário dizer qual
        self._choices: List[Path] = []
        # Cancelamento cooperativo compartilhado entre CLI, janela e controle remoto
        self._cancel_event = threading.Event()
        self._procs_lock = threading.Lock()
        self._active_procs: Set[subprocess.Popen[Any]] = set()
        self._run_id = "init"
        self._tool_seq = 0

    def register_process(self, proc: subprocess.Popen[Any]) -> None:
        with self._procs_lock:
            self._active_procs.add(proc)

    def unregister_process(self, proc: subprocess.Popen[Any]) -> None:
        with self._procs_lock:
            self._active_procs.discard(proc)

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        """Cancela cooperativamente o turno atual: streaming, subprocessos ativos e carregamento do Konstela."""
        self._cancel_event.set()
        with self._procs_lock:
            procs = list(self._active_procs)
        for proc in procs:
            try:
                if proc.poll() is None:
                    proc.terminate()
            except OSError:
                pass
        try:
            from skills.konstela.skill import current_host

            host = current_host()
            if host is not None:
                host.send_action("tab", op="stop")
        except Exception:
            pass

    def run(self, query: str, output: Optional[AgentOutput] = None) -> Reply:
        """
        Responde ao usuário.

        Raises:
            KeyboardInterrupt: Repassada a quem chamou, após registrar no histórico o que já foi dito.
        """
        out = output or AgentOutput()
        reply = Reply()
        started = time.monotonic()
        self._cancel_event.clear()
        self._run_id = uuid.uuid4().hex[:8]
        self._tool_seq = 0
        reset_turn_taint()
        reset_sensitive_turn()
        refresh_system_prompt()
        note_user_text(query)
        HISTORY.append({"role": "user", "content": query})
        try:
            choices, self._choices = self._choices, []
            document = None if config.KONSTELA_MODE else finder.pick(query, choices)
            attached = active_context.attached
            if document or attached or not self._answer_instantly(query, out, reply):
                request = None if (config.KONSTELA_MODE or document or attached) else finder.parse_request(query)
                if request and (request.only_find or len(request.files) != 1):
                    self._answer_files(request, out, reply)
                    reply.seconds = time.monotonic() - started
                    return reply
                fit_history()
                self._converse(query, out, reply, started, document or (request.files[0] if request else None))
                if not config.KONSTELA_MODE and not _is_fresh_code(query):
                    fast_cache.store_if_safe(query, reply.text, reply.tools)
        except llm.LLMError as exc:
            reply.error = True
            reply.text = str(exc)
            # Remove o turno que falhou para que o erro não vire contexto da próxima pergunta
            self._drop_current_turn()
            out.text(reply.text)
        except KeyboardInterrupt:
            from ui import prompt

            if prompt.consume_drop_aborted_history():
                self._drop_current_turn()
            else:
                HISTORY.append({"role": "assistant", "content": (reply.text + " [interrompido pelo usuário]").strip()})
            raise
        reply.seconds = time.monotonic() - started
        return reply

    @staticmethod
    def _recall(query: str, question: str, reply: Reply, out: Optional["AgentOutput"] = None) -> str:
        """
        Acrescenta à pergunta o que a memória tem de relevante. Vale só para esta chamada: o histórico guarda o
        texto curto. O que já está na conversa não se repete, e com um documento aberto só entram os fatos.
        """
        asked = {fold(" ".join(m["content"].split())) for m in HISTORY[:-1] if m["role"] == "user" and m.get("content")}
        try:
            block, hits = recall.context_for(query, exclude=asked, only_facts=reply.outside)
        except Exception:
            return question
        if not block:
            return question
        reply.recalled = len(hits)
        reply.from_memory = any(hit.kind == FACT and hit.coverage >= ANSWERED_COVERAGE for hit in hits) and len(terms(query)) >= 2
        if any(hit.kind != FACT for hit in hits):
            reply.outside = True
        if out:
            # Fica visível como uma habilidade usada, para a pessoa saber de onde veio a resposta
            out.tool_start(RECALL_SKILL, {"lembranças": _recalled_summary(hits)})
            out.tool_end(RECALL_SKILL, "ok", 0.0)
        return f"{question}\n\n{block}"

    @staticmethod
    def _drop_current_turn() -> None:
        last_user = max(i for i, msg in enumerate(HISTORY) if msg["role"] == "user")
        del HISTORY[last_user:]

    @staticmethod
    def _answer_instantly(query: str, out: AgentOutput, reply: Reply) -> bool:
        """Tenta comandos determinísticos e respostas em cache."""
        # Alguns comandos diretos consultam a internet e levam alguns segundos
        out.thinking("Pensando")
        source, answer = "instantâneo", handle_deterministic_command(query)
        if not answer and not config.KONSTELA_MODE and not config.CODE_MODE and not _is_fresh_code(query):
            source, answer = "cache", fast_cache.get(query)
        if not answer:
            return False
        reply.instant, reply.route = True, source
        reply.text = answer
        out.instant(source)
        out.text(answer)
        HISTORY.append({"role": "assistant", "content": answer})
        return True

    def _answer_files(self, request: finder.FileRequest, out: AgentOutput, reply: Reply) -> None:
        """Mostra os arquivos encontrados, ou pergunta qual deles é, sem passar pelo modelo."""
        where = f" em {request.folder.name}" if request.folder else ""
        self._choices = request.files[:finder.MAX_CHOICES]
        if request.files:
            extra = len(request.files) - len(self._choices)
            more = f"\n… e mais {extra}. Diga mais uma palavra do nome para eu filtrar." if extra else ""
            title = f"Encontrei{where}:" if request.only_find else f"Há mais de um arquivo parecido com \"{request.name}\"{where}. Qual deles?"
            reply.text = f"{title}\n{finder.describe(self._choices)}{more}"
        else:
            reply.text = f"Não achei nenhum arquivo parecido com \"{request.name}\"{where}."
            self._choices = finder.recent_files(request.folder, 5)
            if self._choices:
                reply.text += f" É um destes, os mais recentes?\n{finder.describe(self._choices)}"
        reply.instant, reply.route = True, "arquivos"
        out.instant("instantâneo")
        out.text(reply.text)
        HISTORY.append({"role": "assistant", "content": reply.text})

    def _converse(self, query: str, out: AgentOutput, reply: Reply, started: float, document: Optional[Path] = None) -> None:
        # No modo Código (CLI/Desktop --code) usa o motor Antigravity por padrão (respeitando override),
        # com fallback automático para o motor Python se o runtime/modelo local não suportar o SDK.
        if not config.KONSTELA_MODE and not document and not active_context.attached:
            from core import antigravity_engine

            if antigravity_engine.should_use():
                if antigravity_engine.run_turn(
                    query,
                    out,
                    reply,
                    system_prompt=config.build_system_prompt(),
                    workspace=config.active_workspace(),
                    cancel_event=self._cancel_event,
                ):
                    if reply.text:
                        HISTORY.append({"role": "assistant", "content": reply.text})
                    return

        tools: List[Dict[str, Any]] = []
        question = query
        if document:
            if _THEN_ACT_RE.search(normalize_input(query)):
                tools = registry.to_ollama_tools(query=query)
        elif active_context.is_query_related(query):
            # O trecho do documento acompanha só esta pergunta; o histórico guarda o texto curto
            question = (
                f"{query}\n\n{active_context.get_surgical_context(query)}\n\n"
                "(Responda com base no documento acima. Se a resposta não estiver nele, diga isso.)"
            )
            reply.outside = True
            # Em Resumir / Ler tela (attached=True) sem intenção de ação externa, responde em streaming direto sem carregar schemas de ferramentas
            if active_context.has_action_intent(query) or (config.KONSTELA_MODE and not active_context.attached):
                tools = registry.to_ollama_tools(query=query)
        else:
            if config.KONSTELA_MODE:
                # Novo assunto independente: limpa contexto passivo de página anterior para não misturar objetivos
                if active_context.get_active_document() and not active_context.attached:
                    active_context.clear()
                tools = registry.to_ollama_tools()
            else:
                tools = registry.to_ollama_tools(query=query)
        _ASKS_ABOUT_TOOLS_RE = re.compile(
            r"\b(?:ferramenta|ferramentas|tool|tools|habilidade|habilidades|skill|skills|recursos?|mcp|plugins?|conectores?|servidores?)\b",
            re.IGNORECASE,
        )
        asks_tools = bool(_ASKS_ABOUT_TOOLS_RE.search(query))
        if document:
            reply.outside = True
        elif not config.KONSTELA_MODE and not _is_fresh_code(query) and not asks_tools:
            has_live_tool = any(
                t["function"]["name"] in _LIVE_SKILLS or t["function"]["name"].startswith("mcp_")
                for t in tools
            )
            if not has_live_tool and _MEMORY_HINT_RE.search(normalize_input(query)):
                question = self._recall(query, question, reply, out)
                if reply.from_memory and not active_context.has_action_intent(query):
                    # "qual o IP do meu servidor?" com o IP anotado: oferecer a ferramenta de rede só faria o modelo
                    # consultar este computador e misturar as respostas
                    tools = []

        from core import cloud

        native_search = cloud.has_native_search()

        hints = ""
        if config.CODE_MODE and not document:
            hints = locate_code_hints(query)
            if hints:
                question = f"{question}\n\n[Pistas no repositório atual]\n{hints}"

        turn_start = len(HISTORY) - 1
        # No modo Kepler Code (motor Python / offline / llamafile):
        # - Pedidos puros de exemplo/snippet de código (sem citar arquivo, pasta, git, teste ou edição no projeto)
        #   rodam sem schemas de ferramentas para evitar que modelos pequenos (3B) inventem JSON de tool falsa.
        # - Qualquer tarefa sobre o projeto/workspace garante filesystem e terminal disponíveis.
        snippet_only = config.CODE_MODE and not document and _is_code_snippet_only(query, hints)
        if config.CODE_MODE:
            if snippet_only:
                tools = []
            else:
                present = {t["function"]["name"] for t in tools}
                missing = {"filesystem", "terminal"} - present
                if missing:
                    tools = list(tools) + [t for t in registry.to_ollama_tools() if t["function"]["name"] in missing]
        if native_search and tools:
            tools = [t for t in tools if t["function"]["name"] != "browser"]

        all_available_tools = registry.to_ollama_tools() if (asks_tools or (config.CODE_MODE and not snippet_only)) else []
        present_names = {t["function"]["name"] for t in tools}
        extra_tool_names: List[str] = [
            t["function"]["name"] for t in all_available_tools if t["function"]["name"] not in present_names
        ]
        # Descoberta em 2 estágios: adiciona a meta-tool load_tool quando há tools oferecidas ou
        # quando o usuário pergunta pelas ferramentas disponíveis; resolve_call continua restrito a turn_tools.
        load_tool_schema: Dict[str, Any] = {
            "type": "function",
            "function": {
                "name": "load_tool",
                "description": "Carrega o schema completo de uma ou mais habilidades extras pelo nome antes de chamá-las.",
                "parameters": {
                    "type": "object",
                    "properties": {"names": {"type": "array", "items": {"type": "string"}}},
                    "required": ["names"],
                },
            },
        }
        if (tools or (asks_tools and extra_tool_names)) and not any(t["function"]["name"] == "load_tool" for t in tools):
            tools = list(tools) + [load_tool_schema]

        # Pedido de gráfico: a ferramenta plot vai junto mesmo num "faz" ou "não plotou nada", e o modelo recebe
        # a instrução de que o gráfico é renderizado por ela
        chart = not document and chart_request(query, HISTORY)
        if chart and not any(t["function"]["name"] == "plot" for t in tools):
            tools = tools + [t for t in registry.to_ollama_tools() if t["function"]["name"] == "plot"]
        chart = chart and any(t["function"]["name"] == "plot" for t in tools)
        offered = {t["function"]["name"] for t in tools}
        writes = bool(offered & {"filesystem", "clipboard", "document"})
        brief = None if config.CODE_MODE or config.KONSTELA_MODE or document or writes or active_context.is_query_related(query) or wants_detail(query) else SHORT_ANSWER_CHARS
        executed: Set[Tuple[str, str]] = set()

        if document:
            # O arquivo já foi encontrado: lê direto, sem gastar uma rodada do modelo para pedir isso
            args = {"action": "read_document", "path": str(document)}
            executed.add(("document", json.dumps(args, sort_keys=True, ensure_ascii=False)))
            HISTORY.append({"role": "assistant", "content": "", "tool_calls": [("document", args)]})
            self._execute("document", args, out, reply)

        gemini = None if document else _GEMINI_RE.fullmatch(query.strip())
        if gemini and not config.OFFLINE_MODE:
            # "pergunte ao Gemini", sem mais nada, repete a pergunta anterior
            earlier = [m["content"] for m in HISTORY[:turn_start] if m["role"] == "user"]
            prompt = gemini["query"].strip() or (earlier[-1] if earlier else "")
            if prompt:
                reply.text = self._ask_gemini(prompt, out, reply)
                out.text(reply.text)
                HISTORY.append({"role": "assistant", "content": reply.text})
                return

        search_spec = None if (document or native_search) else planned_search_spec(query, offered)
        if search_spec:
            search_q, search_eng = search_spec
            if search_eng in ("youtube", "wikipedia", "github", "archwiki", "aur") and "konstela" in offered:
                args = {"action": "search", "query": search_q, "engine": search_eng}
                executed.add(("konstela", json.dumps(args, sort_keys=True, ensure_ascii=False)))
                HISTORY.append({"role": "assistant", "content": "", "tool_calls": [("konstela", args)]})
                search_result = self._execute("konstela", args, out, reply)
            else:
                args = {"action": "search", "query": search_q}
                if search_eng != "auto":
                    args["engine"] = search_eng
                executed.add(("browser", json.dumps(args, sort_keys=True, ensure_ascii=False)))
                HISTORY.append({"role": "assistant", "content": "", "tool_calls": [("browser", args)]})
                search_result = self._execute("browser", args, out, reply)
            # Mantém browser/konstela para permitir refinar a busca caso o resultado inicial seja ruim ou incompleto
            wants_browse = "konstela" in offered or "browser" in offered or "[TRECHO DE " not in search_result
            if wants_browse:
                tools = [t for t in tools if t["function"]["name"] in ("konstela", "browser")]
            else:
                tools = []

        konstela_turns = KONSTELA_INTERACTIVE_MAX_TURNS if is_interactive_browser_goal(query) else KONSTELA_MAX_TURNS
        max_turns = CODE_MAX_TURNS if config.CODE_MODE else (konstela_turns if config.KONSTELA_MODE else MAX_TURNS)
        compact_limit = 1400 if config.KONSTELA_MODE else 380
        rejected_retried = False
        no_tools_retried = False
        retry_hint = ""
        for turn in range(max_turns):
            if self._cancel_event.is_set():
                raise KeyboardInterrupt("cancelado pelo usuário")
            last_turn = turn == max_turns - 1
            if native_search and not cloud.answering():
                # O serviço na nuvem pausou (ex.: 429) e o local assumiu: devolve 'browser' para busca local
                native_search = False
                if "browser" not in offered:
                    browser_tools = [t for t in registry.to_ollama_tools() if t["function"]["name"] == "browser"]
                    if browser_tools:
                        tools = list(tools) + browser_tools
                        offered = {t["function"]["name"] for t in tools}
                        extra_tool_names = [n for n in extra_tool_names if n != "browser"]
            # As ferramentas entram logo antes da pergunta, e não no início: assim toda a conversa
            # anterior continua aproveitada do cache do modelo.
            turn_tools = [] if last_turn else tools
            tools_block = render_tools(turn_tools, extra_tool_names) if turn_tools else ""
            active_provider = cloud.answering() or "local"
            fit_history(
                provider=active_provider,
                tools_tokens=estimate_tokens(tools_block),
                tool_output_cap=300,
                reply_reserve=WRITING_TOKENS if (writes or config.CODE_MODE) else 700,
            )
            messages = to_model_messages(HISTORY, compact_chars=compact_limit, current_turn_start=turn_start)
            messages[turn_start]["content"] = question
            if config.KONSTELA_MODE and turn == 0 and not active_context.attached:
                messages.insert(
                    turn_start,
                    {
                        "role": "system",
                        "content": (
                            f"[OBJETIVO ATUAL: {query}]\n"
                            "Execute exclusivamente este pedido atual. Ignore produtos, lojas ou pesquisas de pedidos anteriores."
                        ),
                    },
                )
            if turn_tools:
                messages.insert(turn_start, {"role": "system", "content": tools_block})
            hinted = chart and turn == 0 and bool(turn_tools)
            if hinted:
                messages.insert(len(messages) - 1, {"role": "system", "content": CHART_HINT})
            elif retry_hint:
                messages.insert(len(messages) - 1, {"role": "system", "content": retry_hint})
                retry_hint = ""
            elif config.KONSTELA_MODE and turn == 0 and search_spec and turn_tools and is_interactive_browser_goal(query):
                messages.insert(len(messages) - 1, {"role": "system", "content": KONSTELA_BROWSE_CONTINUE})
            _add_senses(messages, turn_start)
            step = ("Lendo o documento" if document else "Escolhendo o caminho" if turn_tools else "Pensando na resposta") if turn == 0 else "Analisando o resultado"
            out.thinking(step)
            if writes or config.CODE_MODE:
                tokens_limit = WRITING_TOKENS
            elif active_provider == "groq":
                # Mantém margem para chamadas multi-step dentro do limite de 8000 TPM do Groq
                tokens_limit = 500
            else:
                tokens_limit = 700
            if hinted:
                content, calls = self._generate_chart(messages, turn_tools, out, reply, started, brief)
            elif config.KONSTELA_MODE and turn_tools and not last_turn:
                content, calls = self._generate_konstela(
                    messages, turn_tools, out, reply, started, brief,
                    tokens_limit=tokens_limit,
                    need_site=is_interactive_browser_goal(query) and not any(
                        m.get("role") == "assistant" and any(
                            tc[0] == "konstela" and tc[1].get("action") in ("navigate", "click", "inspect", "type", "select")
                            for tc in (m.get("tool_calls") or ())
                        )
                        for m in HISTORY[turn_start:]
                    ),
                )
            else:
                has_mcp_tools = any(t["function"]["name"].startswith("mcp_") for t in turn_tools)
                if not config.KONSTELA_MODE and has_mcp_tools and not no_tools_retried and not last_turn:
                    content, calls = self._generate_with_tool_guard(
                        messages, turn_tools, out, reply, started, tokens_limit, brief,
                    )
                    if calls or reply.text.strip():
                        no_tools_retried = True
                else:
                    content, calls = self._generate(messages, turn_tools, out, reply, started, tokens_limit, brief)

            fresh = []
            loaded_new_tools = False
            for name, args in calls:
                if name == "load_tool":
                    wanted = args.get("names") or []
                    if isinstance(wanted, str):
                        wanted = [wanted]
                    available_map = {t["function"]["name"]: t for t in registry.to_ollama_tools()}
                    current_names = {t["function"]["name"] for t in tools}
                    added: List[str] = []
                    for w in wanted:
                        w_name = str(w).strip()
                        if w_name in available_map and w_name not in current_names:
                            tools.append(available_map[w_name])
                            current_names.add(w_name)
                            added.append(w_name)
                    offered = {t["function"]["name"] for t in tools}
                    msg = (
                        f"Ferramentas carregadas: {', '.join(added)}."
                        if added
                        else "Nenhuma nova ferramenta encontrada ou carregada."
                    )
                    HISTORY.append({"role": "assistant", "content": content, "tool_calls": [(name, args)]})
                    HISTORY.append({"role": "tool", "content": msg})
                    loaded_new_tools = True
                    continue
                signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                if signature not in executed and not last_turn:
                    executed.add(signature)
                    fresh.append((name, args))

            if loaded_new_tools and not fresh:
                continue

            if not fresh:
                if reply.rejected and not rejected_retried and not reply.text.strip() and not last_turn and turn_tools:
                    rejected_retried = True
                    bad = ", ".join(reply.rejected)
                    avail = ", ".join(sorted({t["function"]["name"] for t in turn_tools}))
                    retry_hint = (
                        f"A ferramenta ({bad}) não existe ou não está disponível agora. "
                        f"Use apenas uma das ferramentas disponíveis ({avail}) — por exemplo, "
                        "`browser` com `action='open'` e a URL completa — ou responda em texto."
                    )
                    continue
                if calls and not reply.text:
                    # O modelo insistiu em repetir a mesma chamada: pede a resposta sem ferramentas
                    messages = to_model_messages(HISTORY)
                    messages[turn_start]["content"] = question
                    _add_senses(messages, turn_start)
                    self._generate(messages, [], out, reply, started, 500 if active_provider == "groq" else 700, brief)
                break

            HISTORY.append({
                "role": "assistant",
                "content": content,
                "tool_calls": fresh,
            })
            results = self._execute_batch(fresh, out, reply)

            if self._is_final(query, fresh, results):
                separator = "\n\n" if reply.text else ""
                answer = "\n".join(results)
                reply.text += separator + answer
                out.text(separator + answer)
                break

        if not reply.tools and reply.text and (is_unsure(reply.text) or (config.KONSTELA_MODE and is_deflecting_to_user(reply.text))) and not native_search and self._can_search():
            # O modelo admitiu que não sabe ou tentou empurrar a pesquisa ao usuário: pesquisa e responde com os dados
            if config.KONSTELA_MODE and is_deflecting_to_user(reply.text):
                reply.text = ""
            self._search_fallback(query, question, out, reply, started, brief)

        if not reply.tools and pretends_tool_use(reply.text):
            # A resposta já está na tela: o aviso vem logo abaixo, para ninguém confiar num resultado inventado
            reply.pretended = True
            warning = ("\n\n⚠ Nada disso foi executado: o modelo escreveu como se tivesse usado uma ferramenta, sem usá-la. "
                       "Peça de novo de forma direta.")
            reply.text += warning
            out.text(warning)
        if not reply.text.strip():
            if reply.truncated and reply.thinking_tokens:
                reply.text = (
                    "O raciocínio usou todo o limite antes de chegar à resposta. Tente uma pergunta mais direta, "
                    "ou desligue o raciocínio com /thinking off."
                )
            elif reply.rejected:
                bad = ", ".join(reply.rejected)
                reply.text = (
                    f"Não consegui executar esse pedido porque a ferramenta '{bad}' não está disponível agora. "
                    "Tente pedir de outro jeito ou conecte o recurso correspondente."
                )
            else:
                reply.text = "Não consegui concluir esse pedido. Pode reformular?"
            out.text(reply.text)
        collapse_turn_tools(turn_start)
        HISTORY.append({"role": "assistant", "content": reply.text})

    @staticmethod
    def _ask_gemini(prompt: str, out: AgentOutput, reply: Reply) -> str:
        args = {"action": "ask", "prompt": prompt}
        out.tool_start("gemini", args)
        started = time.monotonic()
        answer = str(registry.execute("gemini", **args))
        out.tool_end("gemini", answer, time.monotonic() - started)
        reply.tools.append("gemini")
        return answer

    @staticmethod
    def _can_search() -> bool:
        """Se a busca na internet pode salvar uma resposta agora: habilidade presente, ligada e online."""
        from config import config
        from skills import policy

        if config.OFFLINE_MODE or not config.WEB_FALLBACK:
            return False
        skill = registry.get("browser")
        return bool(skill and skill.available() and policy.level("browser", "search") != policy.OFF)

    def _search_fallback(self, query: str, question: str, out: AgentOutput, reply: Reply, started: float,
                         brief: Optional[int]) -> None:
        """
        O modelo respondeu que não sabia: pesquisa na internet e responde de novo com o resultado.
        O "não sei" já está na tela; a resposta nova chega logo abaixo, separada, e a busca aparece
        entre as ferramentas usadas.
        """
        out.thinking("Pesquisando na internet")
        args = {"action": "search", "query": " ".join(query.split())[:200]}
        HISTORY.append({"role": "assistant", "content": "", "tool_calls": [("browser", args)]})
        result = self._execute("browser", args, out, reply)
        if result.startswith(("Erro", "Aviso", "🛡")):
            return
        messages = to_model_messages(HISTORY)
        position = max(i for i, msg in enumerate(messages) if msg["role"] == "user")
        messages[position]["content"] = (
            f"{question}\n\n"
            "(Você acabou de responder que não sabia. Com o resultado da pesquisa acima, responda agora à "
            "pergunta, em português, sem repetir o que já disse.)"
        )
        self._generate(messages, [], out, reply, started, 700, brief)

    @staticmethod
    def _generate(
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        out: AgentOutput,
        reply: Reply,
        started: float,
        num_predict: int,
        brief: Optional[int] = None,
    ) -> Tuple[str, List[ToolCall]]:
        """
        Executa uma geração, transmitindo o texto visível e coletando as chamadas de ferramenta.
        Com 'brief', passando desse número de caracteres a geração para no fim da frase seguinte.
        """
        text_filter = ToolTextFilter()
        raw: List[str] = []
        calls: List[ToolCall] = []
        visible_before = len(reply.text)
        stopped = False

        def emit(delta: str) -> None:
            if not delta:
                return
            if reply.first_token_seconds is None:
                reply.first_token_seconds = time.monotonic() - started
            if visible_before and len(reply.text) == visible_before:
                delta = "\n\n" + delta
            reply.text += delta
            out.text(delta)

        stream = llm.stream_chat(messages, num_predict=num_predict)
        thinking_since = None
        try:
            for chunk in stream:
                if agent.is_cancelled():
                    raise KeyboardInterrupt("cancelado pelo usuário")
                if chunk.thinking:
                    # O raciocínio não entra na resposta nem no histórico: aparece à parte, recolhível
                    if thinking_since is None:
                        thinking_since = time.monotonic()
                        out.thinking("Raciocinando")
                    reply.thinking_tokens += 1
                    out.reasoning(chunk.thinking)
                if chunk.text and thinking_since is not None:
                    reply.thinking_seconds += time.monotonic() - thinking_since
                    thinking_since = None
                if chunk.text:
                    raw.append(chunk.text)
                    visible = text_filter.feed(chunk.text)
                    written = reply.text[visible_before:]
                    # Nunca para no meio de um bloco de código nem de uma chamada de ferramenta
                    if brief and visible and len(written) + len(visible) >= brief and written.count("```") % 2 == 0 and not text_filter.suppressed:
                        cut = _cut_point(visible)
                        if cut >= 0:
                            visible, stopped = visible[:cut], True
                    emit(visible)
                    if stopped:
                        # Fechar o gerador encerra a conexão, e o Ollama para de gerar. Sem o resumo final
                        # dele, cada fragmento recebido conta como um token.
                        reply.shortened = True
                        reply.tokens += len(raw)
                        if reply.first_token_seconds is not None:
                            writing = time.monotonic() - started - reply.first_token_seconds
                            reply.tokens_per_second = len(raw) / writing if writing > 0 else 0.0
                        break
                if chunk.done:
                    reply.tokens += chunk.tokens
                    reply.tokens_per_second = chunk.tokens_per_second
                    reply.truncated = chunk.truncated
        finally:
            stream.close()
            if thinking_since is not None:
                reply.thinking_seconds += time.monotonic() - thinking_since

        content = "".join(raw)
        if stopped:
            reply.text = reply.text.rstrip()
            return reply.text[visible_before:].strip(), []
        if text_filter.suppressed and tools:
            for name, args in extract_text_tool_calls(content):
                # Estritamente restrito às ferramentas oferecidas neste turno (turn_tools | {"load_tool"})
                call = resolve_call(name, args, tools)
                if call:
                    calls.append(call)
                elif name not in reply.rejected:
                    reply.rejected.append(name)
        emit(text_filter.flush(skill.name for skill in registry.all()))
        reply.notes.extend(text_filter.notes)
        return strip_tool_calls(content), calls

    def _generate_chart(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        out: AgentOutput,
        reply: Reply,
        started: float,
        brief: Optional[int],
    ) -> Tuple[str, List[ToolCall]]:
        """
        Geração de um pedido de gráfico. O texto fica guardado até se saber se o modelo chamou a ferramenta: se ele
        escreveu código ou só descreveu o gráfico, a resposta é descartada e ele ouve por que, uma vez, antes de tentar
        de novo. A segunda tentativa já aparece na tela como vier.
        """
        held = _HeldOutput(out)
        before = len(reply.text)
        content, calls = self._generate(messages, tools, held, reply, started, 700, brief)  # type: ignore[arg-type]
        if calls:
            held.release()
            return content, calls
        wrong = reply.text[before:]
        reason = (": código de gráfico não é executado" if has_plot_code(wrong) else
                  ": descrever o gráfico não o desenha" if pretends_tool_use(wrong) else "")
        reply.text = reply.text[:before]
        retry = messages + [
            {"role": "assistant", "content": content or wrong},
            {"role": "user", "content": CHART_RETRY.format(reason=reason)},
        ]
        out.thinking("Desenhando o gráfico")
        return self._generate(retry, tools, out, reply, started, 700, brief)

    def _generate_with_tool_guard(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        out: AgentOutput,
        reply: Reply,
        started: float,
        num_predict: int,
        brief: Optional[int],
    ) -> Tuple[str, List[ToolCall]]:
        """
        Impede modelos pequenos de responderem "não há ferramentas / sem acesso" quando há ferramentas
        ativas no turno: retém o rascunho e retenta uma vez reforçando as ferramentas disponíveis.
        """
        held = _HeldOutput(out)
        before = len(reply.text)
        content, calls = self._generate(messages, tools, held, reply, started, num_predict, brief)  # type: ignore[arg-type]
        if calls:
            # Descarta preâmbulos de enrolação antes do <tool_call> (ex.: "aqui está um exemplo de como usar browser:")
            reply.text = reply.text[:before]
            return content, calls
        wrong = reply.text[before:] or content
        if not claims_no_tools(wrong):
            held.release()
            return content, calls
        reply.text = reply.text[:before]
        avail = ", ".join(sorted({t["function"]["name"] for t in tools if t["function"]["name"] != "load_tool"}))
        hint = NO_TOOLS_RETRY.format(tools=avail)
        retry = messages + [
            {"role": "assistant", "content": content or wrong},
            {"role": "user", "content": hint},
        ]
        out.thinking("Acionando ferramenta")
        return self._generate(retry, tools, out, reply, started, num_predict, brief)

    def _generate_konstela(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        out: AgentOutput,
        reply: Reply,
        started: float,
        brief: Optional[int],
        tokens_limit: int = 700,
        need_site: bool = False,
    ) -> Tuple[str, List[ToolCall]]:
        """
        No Konstela, impede respostas passivas ("você pode tentar / pesquisar / acessar") e evita parar só em
        snippets genéricos de buscador quando o objetivo pede entrar em um site e escolher na tela.
        """
        held = _HeldOutput(out)
        before = len(reply.text)
        content, calls = self._generate(messages, tools, held, reply, started, tokens_limit, brief)  # type: ignore[arg-type]
        if calls:
            held.release()
            return content, calls
        wrong = reply.text[before:] or content
        only_searched = bool(need_site and reply.tools and all(t == "browser" for t in reply.tools))
        deflected = is_deflecting_to_user(wrong) or is_unsure(wrong) or pretends_tool_use(wrong)
        if not deflected and not only_searched:
            held.release()
            return content, calls
        reply.text = reply.text[:before]
        hint = KONSTELA_BROWSE_CONTINUE if (only_searched and not deflected) else KONSTELA_ACTION_RETRY
        retry = messages + [
            {"role": "assistant", "content": content or wrong},
            {"role": "user", "content": hint},
        ]
        out.thinking("Navegando no site" if only_searched else "Executando no navegador")
        retry_held = _HeldOutput(out)
        retry_before = len(reply.text)
        retry_content, retry_calls = self._generate(retry, tools, retry_held, reply, started, tokens_limit, brief)  # type: ignore[arg-type]
        retry_wrong = reply.text[retry_before:] or retry_content
        if retry_calls or not (is_deflecting_to_user(retry_wrong) and not reply.tools and self._can_search()):
            retry_held.release()
            return retry_content, retry_calls
        # Ainda tentou empurrar sem chamar ferramenta: limpa o rascunho para o fallback executar a busca real
        reply.text = reply.text[:retry_before]
        return retry_wrong, []

    @classmethod
    def _execute_batch(cls, calls: List[ToolCall], out: AgentOutput, reply: Reply) -> List[str]:
        """Executa chamadas independentes e livres em paralelo; com confirmação ou 1 chamada, roda em sequência."""
        from skills import policy

        can_parallel = len(calls) > 1 and all(
            policy.level(name, str(args.get("action") or "")) == policy.FREE for name, args in calls
        )
        if not can_parallel:
            return [cls._execute(name, args, out, reply) for name, args in calls]

        for name, args in calls:
            out.tool_start(name, args)

        def _run(call: ToolCall) -> Tuple[str, float]:
            name, args = call
            key = json.dumps(args, sort_keys=True, ensure_ascii=False)
            started = time.monotonic()
            cached = code_cache.get(name, args, key)
            if cached is not None:
                return cached, 0.0
            result = str(registry.execute(name, **args))
            code_cache.put(name, args, key, result)
            return result, time.monotonic() - started

        with ThreadPoolExecutor(max_workers=min(4, len(calls))) as pool:
            outcomes = list(pool.map(_run, calls))

        results: List[str] = []
        for (name, args), (result, elapsed) in zip(calls, outcomes):
            if name in ("browser", "konstela"):
                mark_untrusted_web(name)
            if name in ("filesystem", "document") and args.get("path"):
                try:
                    if is_private_path(Path(str(args["path"]))):
                        mark_sensitive_turn()
                except Exception:
                    pass
            out.tool_end(name, result, elapsed)
            reply.tools.append(name)
            limit = TOOL_RESULT_CHARS.get(name, MAX_TOOL_RESULT_CHARS)
            if len(result) > limit:
                result = result[:limit] + "\n... [resultado truncado]"
            agent._tool_seq += 1
            from core import cloud

            digest, _ = spill_tool_output(
                agent._run_id, agent._tool_seq, name, result,
                threshold=spill_threshold_for(cloud.answering() or "local"),
            )
            HISTORY.append({"role": "tool", "content": digest})
            results.append(result)
        return results

    @staticmethod
    def _execute(name: str, args: Dict[str, Any], out: AgentOutput, reply: Reply) -> str:
        out.tool_start(name, args)
        key = json.dumps(args, sort_keys=True, ensure_ascii=False)
        started = time.monotonic()
        cached = code_cache.get(name, args, key)
        if cached is not None:
            result = cached
            out.tool_end(name, result, 0.0)
        else:
            result = str(registry.execute(name, **args))
            code_cache.put(name, args, key, result)
            out.tool_end(name, result, time.monotonic() - started)
        reply.tools.append(name)
        if name in ("browser", "konstela"):
            mark_untrusted_web(name)
        if name in ("filesystem", "document") and args.get("path"):
            try:
                if is_private_path(Path(str(args["path"]))):
                    mark_sensitive_turn()
            except Exception:
                pass
        limit = TOOL_RESULT_CHARS.get(name, MAX_TOOL_RESULT_CHARS)
        if len(result) > limit:
            result = result[:limit] + "\n... [resultado truncado]"
        agent._tool_seq += 1
        from core import cloud

        digest, _ = spill_tool_output(
            agent._run_id, agent._tool_seq, name, result,
            threshold=spill_threshold_for(cloud.answering() or "local"),
        )
        HISTORY.append({"role": "tool", "content": digest})
        return result

    @staticmethod
    def _is_final(query: str, calls: List[ToolCall], results: List[str]) -> bool:
        """
        Indica se os resultados já são a resposta. Pedidos compostos ("abra o Kate e me diga...")
        e erros voltam ao modelo, que pode continuar ou corrigir os argumentos.
        """
        if _COMPOUND_RE.search(normalize_input(query)):
            return False
        for (name, args), result in zip(calls, results):
            if name == "konstela":
                act = str(args.get("action") or "")
                op = str(args.get("op") or "").strip().lower()
                is_simple_ui = act == "scroll" or (act == "tab" and op in _SIMPLE_KONSTELA_TAB_OPS)
                if is_simple_ui and not result.startswith(("Erro", "Não consegui", "Navegação bloqueada", "Ação bloqueada")):
                    continue
                return False
            skill = registry.get(name)
            if not skill or not skill.is_direct(str(args.get("action") or "")) or result.startswith("Erro"):
                return False
        return True


def _recalled_summary(hits: List[Any]) -> str:
    """'1 anotação, 2 conversas': o que a memória trouxe, para mostrar."""
    names = {"fato": ("anotação", "anotações"), "turno": ("conversa", "conversas"),
             "documento": ("trecho de arquivo", "trechos de arquivos"), "estudo": ("trecho estudado", "trechos estudados")}
    counts: Dict[str, int] = {}
    for hit in hits:
        counts[hit.kind] = counts.get(hit.kind, 0) + 1
    return ", ".join(f"{n} {names[k][n > 1]}" for k, n in counts.items() if k in names)


def _add_senses(messages: List[Dict[str, Any]], position: int) -> None:
    """
    Com os olhos ligados, uma nota logo antes da pergunta diz o que a câmera vê. Ela vale só para esta
    chamada: não entra no histórico nem no início da conversa, para não desfazer o cache do modelo.
    """
    from eyes.manager import eyes

    note = eyes.note()
    if note:
        messages.insert(position, {"role": "system", "content": note})


agent = Agent()
