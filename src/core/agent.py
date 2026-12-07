"""
Agente de conversa: decide entre resposta instantânea, documento ativo e ferramentas,
executa as ações e transmite a resposta conforme ela é gerada.

Não conhece terminal nem áudio. Quem exibe ou fala implementa AgentOutput.
"""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from actions.deterministic_router import handle_deterministic_command
from actions.intent_router import normalize_input
from config import config
from core import llm
from core.tool_calls import (
    ToolCall, ToolTextFilter, extract_text_tool_calls, render_tools, resolve_call, strip_tool_calls, to_model_messages,
)
from memory.active_context import active_context
from memory.fast_cache import fast_cache
from memory.memory import HISTORY, fit_history, refresh_system_prompt
from memory.recall import FACT, fold, recall, terms
from skills.document import finder
from skills.guardrails import confirm_user_action, note_user_text
from skills import policy
from skills.registry import registry

MAX_TURNS = 5
# Um script completo precisa caber nos argumentos da chamada, senão o JSON chega cortado.
WRITING_TOKENS = 2048
# Quanto do resultado de uma habilidade o modelo lê. Nesta classe de CPU, cada 1.000 caracteres custam uns 4 s antes
# da primeira palavra; a maioria das habilidades já devolve bem menos, e o documento precisa do texto
MAX_TOOL_RESULT_CHARS = 3000
TOOL_RESULT_CHARS: Dict[str, int] = {"document": 4400}
# Resposta simples: passando disto, a geração para no fim da frase e o resto fica para um "continue".
# O modelo pequeno obedece pouco a "seja breve", e cada token custa cerca de 0,1 s na CPU.
SHORT_ANSWER_CHARS = 700
# Pedidos que pedem uma resposta longa: ficam só com o limite de tokens
_DETAIL_RE = re.compile(
    r"\b(?:expli\w*|detalh\w*|passo a passo|tutorial|list\w*|enumer\w*|compar\w*|tabela|diferenc\w*|codigo|script|"
    r"programa|funcao|exemplos?|resum\w*|escrev\w*|redij\w*|redacao|text(?:o|inho)|crie|criar|gere|gerar|complet\w*|"
    r"todos|todas|como (?:faco|fazer|funciona|instal\w*|configur\w*|usar|uso)|por ?que|continu\w*)\b"
)
# Nome com que a memória pesquisável aparece entre as habilidades usadas (skills/policy.py)
RECALL_SKILL = "memoria"
# Quanto da pergunta uma anotação precisa conter para a resposta sair dela, sem ferramentas
ANSWERED_COVERAGE = 0.75
# Ponto em que uma resposta pode parar: fim de frase ou de linha, mas não depois de dois-pontos
_BOUNDARY_RE = re.compile(r"(?<!:)(?:[.!?…][\"')\]]?(?=\s)|\n)")


def wants_detail(query: str) -> bool:
    """Indica se o pedido pede uma resposta longa, que não deve ser encurtada."""
    return bool(_DETAIL_RE.search(normalize_input(query)))


def _cut_point(text: str) -> int:
    """Posição logo depois do primeiro ponto de parada do trecho, ou -1."""
    match = _BOUNDARY_RE.search(text)
    return match.end() if match else -1

_COMPOUND_RE = re.compile(
    r"\b(?:depois|tambem|alem disso|em seguida)\b|"
    r"\be (?:me |ja |entao )?(?:abr|fech|dig|diz|fal|mostr|cri|salv|envi|mand|copi|analis|resum|expli|list|verifi|coloc|toqu|avis|anot|leia|le)\w*"
)


# Pedidos que já são, em si, uma pesquisa: dispensam perguntar ao modelo qual ferramenta usar
_SEARCH_RES = (
    re.compile(
        r"(?:pesquis\w+|busqu\w+|busca(?:r)?|procur\w+)\s+(?:(?:na|pela) (?:internet|web)|no google|online)?\s*"
        r"(?:sobre|por|a respeito de)?\s*(?P<query>.{3,150})", re.IGNORECASE
    ),
    re.compile(r"(?P<query>quem (?:foi|é|e|era|ganhou|venceu) (?!voc).{3,100})", re.IGNORECASE),
    re.compile(r"(?:qual (?:é |e )?(?:a |o )?)?(?P<query>(?:cotação|cotacao|preço|preco) d[aeo] .{2,80})", re.IGNORECASE),
)
_LOCAL_RE = re.compile(r"\b(?:arquivo|pasta|diret[oó]rio|documento|pdf|planilha|nota|e depois|e salv\w+|e cri\w+)\w*\b|[~*]|/\w", re.IGNORECASE)


def planned_search(query: str, offered: Set[str]) -> Optional[str]:
    """Extrai o termo de uma pesquisa explícita na internet, ou None se a intenção não for evidente."""
    if "browser" not in offered or _LOCAL_RE.search(query):
        return None
    text = query.strip().rstrip("?!. ")
    match = next((m for m in (pattern.fullmatch(text) for pattern in _SEARCH_RES) if m), None)
    return match["query"].strip() if match else None


# Depois de ler o documento, o pedido ainda inclui outra ação
_THEN_ACT_RE = re.compile(r"\b(?:e|depois) (?:me |entao |ja )?(?:abr|cri|salv|grav|escrev|envi|mand|copi|anot|ger|edit|alter|adicion|avis|pesquis)\w*")

_GEMINI_RE = re.compile(
    r"(?:pergunt|consult|question)\w* (?:isso |isto )?(?:ao|no|pro|para o|o|com o) gemini\b[\s,:]*(?:sobre |se )?(?P<query>.*)",
    re.IGNORECASE | re.DOTALL,
)
# O modelo local admite que não tem a resposta
_UNSURE_RE = re.compile(
    r"\bnao (?:sei|tenho (?:certeza|conhecimento|(?:acesso a )?(?:informac|dados))|possuo informac|encontrei|"
    r"(?:consigo|posso) (?:responder|confirmar|determinar|fornecer|afirmar|verificar)|consegui (?:concluir|encontrar|determinar))|"
    r"\bdesconheco\b"
)


def is_unsure(answer: str) -> bool:
    """Indica se a resposta é, na prática, um "não sei"."""
    return bool(_UNSURE_RE.search(normalize_input(answer[:250])))


class AgentOutput:
    """Destino dos eventos do agente. A implementação padrão ignora tudo."""

    def thinking(self, label: str) -> None:
        """O modelo está processando e ainda não há texto."""

    def text(self, delta: str) -> None:
        """Novo trecho da resposta."""

    def reasoning(self, delta: str) -> None:
        """Novo trecho do raciocínio do modelo (só modelos com raciocínio, com /pensar on). Não entra na resposta."""

    def tool_start(self, name: str, args: Dict[str, Any]) -> None:
        """Uma ferramenta vai ser executada (pode pedir autorização no terminal)."""

    def tool_end(self, name: str, result: str, seconds: float) -> None:
        """A ferramenta terminou."""

    def instant(self, source: str) -> None:
        """A resposta virá sem passar pelo modelo."""


# "Executando 'identify'...", "Executado 'generate':", "Executando consulta ao status do computador..."
_PRETEND_RE = re.compile(
    r"(?:^|\n|[.!?] )\s*(?:\*\*)?(?:executando|executado|executei|chamando a ferramenta|usando a ferramenta|acionando)"
    r"(?:\*\*)?\s*(?:['\"`(\[]|[ao]? ?(?:consulta|ferramenta|fun[cç][aã]o|a[cç][aã]o|comando|plot|gr[aá]fico|desenho)\b)",
    re.IGNORECASE,
)
# "Este é o gráfico interativo que você solicitou", "Aqui está o gráfico 3D": sem a ferramenta, não há gráfico
_PRETEND_CHART_RE = re.compile(
    r"\b(?:este|esse|aqui) (?:[eé] |est[aá] )?(?:o |seu )?(?:gr[aá]fico|plot|desenho)\b|\bgerei o gr[aá]fico\b|\bdesenhei o gr[aá]fico\b",
    re.IGNORECASE,
)


def pretends_tool_use(text: str) -> bool:
    """Se o texto narra a execução de uma ferramenta (o modelo pequeno às vezes finge em vez de chamar)."""
    return bool(_PRETEND_RE.search(text or "") or _PRETEND_CHART_RE.search(text or ""))


# Pedido para ver um gráfico: "faça um plot de uma função hiperbólica", "quero visualizar a curva dela"
_CHART_REQUEST_RE = re.compile(
    r"\b(?:graficos?|plot\w*|curvas?|esboc\w*)\b|"
    r"\b(?:desenh|visualiz|mostr|ger|cri|renderiz)\w* (?:\w+ ){0,2}(?:funcao|funcoes|parabola|hiperbole|superficie|solido|poliedro)\b"
)
# Pergunta sobre o assunto, sem pedir o desenho: "o que é um gráfico de barras?" fica com a resposta em texto
_CHART_QUESTION_RE = re.compile(r"(?:kepler,? )?(?:o que (?:e|sao|significa)|como funciona|qual|quais|por ?que|quando)\b")
_CHART_VERB_RE = re.compile(r"\b(?:plot\w*|desenh\w*|mostr\w*|ger[ae]\w*|fa[zc]\w*|visualiz\w*|renderiz\w*|cri[ae]\w*|quero ver)\b")
# Resposta curta a uma oferta ou a um gráfico que não apareceu: "faz", "pode sim", "não plotou nada aqui", "cadê?"
_CHART_FOLLOWUP_RE = re.compile(
    r"(?:sim|pode|faz|faca|manda|bora|quero|claro|ok|isso|vai|gera|desenha|mostra|plota)(?: (?:sim|ai|isso|ele|ela|la|entao|por favor|pf))*"
    r"|.*\bnao (?:\w+ )?(?:plot|desenh|ger|renderiz|apareceu|aparece|mostr|vi)\w*.*|.*\bcade\b.*"
)
_CHART_TOPIC_RE = re.compile(r"\b(?:graficos?|plot\w*|curvas?|funcao|matplotlib|desenh\w*)\b")

# Vai logo antes da pergunta, só nesta chamada: o modelo pequeno precisa ouvir, no pedido, que o gráfico é renderizado
CHART_HINT = (
    "ESTE PEDIDO É PARA RENDERIZAR UM GRÁFICO NA CONVERSA. O Kepler só desenha quando você chama a ferramenta plot: "
    "texto ou código (matplotlib, Python, plotly) nunca aparece como gráfico.\n"
    "- Responda SOMENTE com o <tool_call> da ferramenta plot.\n"
    "- Se a pessoa disse só o tipo de função ou de objeto, sem a fórmula, escolha você a fórmula que representa esse "
    "tipo e um intervalo em que a forma da curva fique clara.\n"
    "- Se ela se refere ao que foi dito antes (\"faz\", \"isso\", \"não plotou\"), desenhe a função ou o objeto da "
    "conversa; uma constante sem valor recebe um valor de exemplo.\n"
    "- Nunca diga que desenhou sem chamar a ferramenta."
)
CHART_RETRY = (
    "Sua resposta não chamou a ferramenta plot, então nada foi desenhado{reason}. Copiar o texto de um gráfico "
    "anterior também não desenha nada. Chame agora a ferramenta plot, SOMENTE com o <tool_call>, com a fórmula do pedido."
)


def chart_request(query: str, history: List[Dict[str, Any]]) -> bool:
    """Se o pedido é para ver um gráfico renderizado, inclusive um "faz" depois de uma conversa sobre gráfico."""
    text = normalize_input(query).strip(" .!?")
    if _CHART_REQUEST_RE.search(text):
        return not (_CHART_QUESTION_RE.match(text) and not _CHART_VERB_RE.search(text))
    if not _CHART_FOLLOWUP_RE.fullmatch(text):
        return False
    users = [i for i, m in enumerate(history) if m["role"] == "user"]
    current = users[-1] if users else len(history)
    previous = next((m.get("content") or "" for m in reversed(history[:current]) if m["role"] == "assistant"), "")
    return bool(_CHART_TOPIC_RE.search(normalize_input(previous)))


def has_plot_code(text: str) -> bool:
    """Se a resposta traz código para desenhar um gráfico em vez de chamar a ferramenta."""
    return bool(re.search(r"\b(?:import matplotlib|matplotlib\.|pyplot|plt\.\w+\(|plotly|seaborn|\.plot\()", text or ""))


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


@dataclass
class Reply:
    """Resultado de um pedido ao agente."""

    text: str = ""
    tools: List[str] = field(default_factory=list)
    tokens: int = 0
    tokens_per_second: float = 0.0
    seconds: float = 0.0
    first_token_seconds: Optional[float] = None
    instant: bool = False
    # De onde veio a resposta: modelo, instantâneo, cache ou arquivos
    route: str = "modelo"
    truncated: bool = False
    # Parou no fim de uma frase para ser breve; o resto vem com "continue"
    shortened: bool = False
    # Raciocínio do modelo, quando ligado: quanto tempo levou e quantos fragmentos teve
    thinking_seconds: float = 0.0
    thinking_tokens: int = 0
    error: bool = False
    # Anotações <lembrar> que o modelo escreveu por conta própria: só servem de sinal (memory/recall.py)
    notes: List[str] = field(default_factory=list)
    # A pergunta foi junto com conteúdo de arquivos ou trechos guardados: as anotações dela não valem
    outside: bool = False
    # O modelo escreveu que executou uma ferramenta ("Executando 'identify'...") sem chamá-la
    pretended: bool = False
    # Quantos trechos da memória acompanharam a pergunta
    recalled: int = 0
    # Uma anotação cobre a pergunta quase inteira: a resposta está na memória
    from_memory: bool = False


class Agent:
    """Processa um pedido do usuário por vez, mantendo o histórico coerente inclusive em interrupções."""

    def __init__(self) -> None:
        # Arquivos oferecidos na última resposta, à espera de o usuário dizer qual
        self._choices: List[Path] = []

    def run(self, query: str, output: Optional[AgentOutput] = None) -> Reply:
        """
        Responde ao usuário.

        Raises:
            KeyboardInterrupt: Repassada a quem chamou, após registrar no histórico o que já foi dito.
        """
        out = output or AgentOutput()
        reply = Reply()
        started = time.monotonic()
        refresh_system_prompt()
        note_user_text(query)
        HISTORY.append({"role": "user", "content": query})
        try:
            choices, self._choices = self._choices, []
            document = finder.pick(query, choices)
            attached = active_context.attached
            if document or attached or not self._answer_instantly(query, out, reply):
                request = None if document or attached else finder.parse_request(query)
                if request and (request.only_find or len(request.files) != 1):
                    self._answer_files(request, out, reply)
                    reply.seconds = time.monotonic() - started
                    return reply
                fit_history()
                self._converse(query, out, reply, started, document or (request.files[0] if request else None))
                self._escalate(query, out, reply)
                fast_cache.store_if_safe(query, reply.text, reply.tools)
        except llm.LLMError as exc:
            reply.error = True
            reply.text = str(exc)
            # Remove o turno que falhou para que o erro não vire contexto da próxima pergunta
            self._drop_current_turn()
            out.text(reply.text)
        except KeyboardInterrupt:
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
        if not answer:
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
            if active_context.has_action_intent(query):
                tools = registry.to_ollama_tools(query=query)
        else:
            tools = registry.to_ollama_tools(query=query)
        if document:
            reply.outside = True
        else:
            question = self._recall(query, question, reply, out)
            if reply.from_memory and not active_context.has_action_intent(query):
                # "qual o IP do meu servidor?" com o IP anotado: oferecer a ferramenta de rede só faria o modelo
                # consultar este computador e misturar as respostas
                tools = []

        turn_start = len(HISTORY) - 1
        # Pedido de gráfico: a ferramenta plot vai junto mesmo num "faz" ou "não plotou nada", e o modelo recebe
        # a instrução de que o gráfico é renderizado por ela
        chart = not document and chart_request(query, HISTORY)
        if chart and not any(t["function"]["name"] == "plot" for t in tools):
            tools = tools + [t for t in registry.to_ollama_tools() if t["function"]["name"] == "plot"]
        chart = chart and any(t["function"]["name"] == "plot" for t in tools)
        offered = {t["function"]["name"] for t in tools}
        writes = bool(offered & {"filesystem", "clipboard", "document"})
        brief = None if document or writes or active_context.is_query_related(query) or wants_detail(query) else SHORT_ANSWER_CHARS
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

        search = None if document else planned_search(query, offered)
        if search:
            args = {"action": "search", "query": search}
            executed.add(("browser", json.dumps(args, sort_keys=True, ensure_ascii=False)))
            HISTORY.append({"role": "assistant", "content": "", "tool_calls": [("browser", args)]})
            self._execute("browser", args, out, reply)
            # Com o resultado em mãos, basta responder: sem schemas, o modelo lê menos texto
            tools = []

        for turn in range(MAX_TURNS):
            last_turn = turn == MAX_TURNS - 1
            # As ferramentas entram logo antes da pergunta, e não no início: assim toda a conversa
            # anterior continua aproveitada do cache do modelo.
            turn_tools = [] if last_turn else tools
            messages = to_model_messages(HISTORY)
            messages[turn_start]["content"] = question
            if turn_tools:
                messages.insert(turn_start, {"role": "system", "content": render_tools(turn_tools)})
            hinted = chart and turn == 0 and bool(turn_tools)
            if hinted:
                messages.insert(len(messages) - 1, {"role": "system", "content": CHART_HINT})
            _add_senses(messages, turn_start)
            out.thinking("Lendo o documento" if document and turn == 0 else "Pensando" if turn == 0 else "Analisando o resultado")
            if hinted:
                content, calls = self._generate_chart(messages, turn_tools, out, reply, started, brief)
            else:
                content, calls = self._generate(messages, turn_tools, out, reply, started, WRITING_TOKENS if writes else 700, brief)

            fresh = []
            for name, args in calls:
                signature = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
                if signature not in executed and not last_turn:
                    executed.add(signature)
                    fresh.append((name, args))

            if not fresh:
                if calls and not reply.text:
                    # O modelo insistiu em repetir a mesma chamada: pede a resposta sem ferramentas
                    messages = to_model_messages(HISTORY)
                    messages[turn_start]["content"] = question
                    _add_senses(messages, turn_start)
                    self._generate(messages, [], out, reply, started, 700, brief)
                break

            HISTORY.append({
                "role": "assistant",
                "content": content,
                "tool_calls": fresh,
            })
            results = [self._execute(name, args, out, reply) for name, args in fresh]

            if self._is_final(query, fresh, results):
                separator = "\n\n" if reply.text else ""
                answer = "\n".join(results)
                reply.text += separator + answer
                out.text(separator + answer)
                break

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
                    "ou desligue o raciocínio com /pensar off."
                )
            else:
                reply.text = "Não consegui concluir esse pedido. Pode reformular?"
            out.text(reply.text)
        HISTORY.append({"role": "assistant", "content": reply.text})

    def _escalate(self, query: str, out: AgentOutput, reply: Reply) -> None:
        """
        Encaminha ao Gemini uma pergunta que o modelo local não soube responder, se o usuário ativou isso.
        Só a pergunta é enviada: nem a conversa, nem documentos, nem resultados de ferramentas. Pedidos
        sobre o computador ou sobre um documento ficam de fora, porque o Gemini não teria como responder.
        """
        if (
            config.GEMINI_MODE == "off" or config.OFFLINE_MODE or policy.level("gemini", "ask") == policy.OFF or not is_unsure(reply.text)
            or not set(reply.tools) <= {"browser"} or active_context.is_query_related(query)
        ):
            return
        from skills.gemini.skill import GeminiSkill

        if not GeminiSkill().has_key():
            return
        # Conclui a linha do texto já transmitido antes de uma pergunta ou de outra ferramenta
        out.thinking("Consultando o Gemini")
        if config.GEMINI_MODE == "perguntar" and not confirm_user_action("enviar ao Gemini", query):
            return
        answer = self._ask_gemini(query, out, reply)
        reply.text += "\n\n" + answer
        out.text("\n\n" + answer)
        HISTORY[-1]["content"] = answer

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
            resolved = (resolve_call(name, args, tools) for name, args in extract_text_tool_calls(content))
            calls = [call for call in resolved if call]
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

    @staticmethod
    def _execute(name: str, args: Dict[str, Any], out: AgentOutput, reply: Reply) -> str:
        out.tool_start(name, args)
        started = time.monotonic()
        result = str(registry.execute(name, **args))
        out.tool_end(name, result, time.monotonic() - started)
        reply.tools.append(name)
        limit = TOOL_RESULT_CHARS.get(name, MAX_TOOL_RESULT_CHARS)
        if len(result) > limit:
            result = result[:limit] + "\n... [resultado truncado]"
        HISTORY.append({"role": "tool", "content": result})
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
