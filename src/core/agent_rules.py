"""
Regras puras de linguagem do agente: intenções de busca, gráfico, brevidade e incerteza.

Sem estado e sem I/O. O agente importa estes nomes e os reexporta para manter o ponto de entrada em core.agent.
"""

import re
from typing import Any, Dict, List, Optional, Set

from actions.intent_router import normalize_input


# Pedidos que pedem uma resposta longa: ficam só com o limite de tokens
_DETAIL_RE = re.compile(
    r"\b(?:expli\w*|detalh\w*|passo a passo|tutorial|list\w*|enumer\w*|compar\w*|tabela|diferenc\w*|codigo|script|"
    r"programa|funcao|exemplos?|resum\w*|escrev\w*|redij\w*|redacao|text(?:o|inho)|crie|criar|gere|gerar|complet\w*|"
    r"todos|todas|como (?:faco|fazer|funciona|instal\w*|configur\w*|usar|uso)|por ?que|continu\w*)\b"
)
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
_SEARCH_ENGINES_PAT = (
    r"(?:"
    r"(?:na|pela)\s+(?:internet|web)|online|"
    r"(?:no|pelo|via|usando(?:\s+o)?)\s+(?P<eng>google|duckduckgo|duck\s+duck\s+go|ddg|bing|brave|yahoo|youtube|github|archwiki|aur|principais\s+buscadores|todos\s+os\s+buscadores|varios\s+buscadores)|"
    r"(?:na|pela|usando(?:\s+a)?)\s+(?P<eng2>wikipedia|wikip[eé]dia)"
    r")"
)
_SEARCH_RES = (
    re.compile(
        rf"(?:pesquis\w+|busqu\w+|busca(?:r)?|procur\w+)\s+(?:{_SEARCH_ENGINES_PAT}\s*)?"
        r"(?:sobre|por|a respeito de)?\s*(?P<query>.{3,150})", re.IGNORECASE
    ),
    re.compile(r"(?P<query>quem (?:foi|é|e|era|ganhou|venceu) (?!voc).{3,100})", re.IGNORECASE),
    re.compile(r"(?:qual (?:é |e )?(?:a |o )?)?(?P<query>(?:cotação|cotacao|preço|preco) d[aeo] .{2,80})", re.IGNORECASE),
)
_LOCAL_RE = re.compile(r"\b(?:arquivo|pasta|diret[oó]rio|documento|pdf|planilha|nota|e depois|e salv\w+|e cri\w+)\w*\b|[~*]|/\w", re.IGNORECASE)
_ENGINE_MAP = {
    "google": "google",
    "duckduckgo": "duckduckgo",
    "duck duck go": "duckduckgo",
    "ddg": "duckduckgo",
    "bing": "bing",
    "brave": "brave",
    "yahoo": "yahoo",
    "youtube": "youtube",
    "github": "github",
    "archwiki": "archwiki",
    "aur": "aur",
    "wikipedia": "wikipedia",
    "wikipédia": "wikipedia",
    "principais buscadores": "mix",
    "todos os buscadores": "mix",
    "varios buscadores": "mix",
}


def planned_search_spec(query: str, offered: Set[str]) -> Optional[tuple]:
    """Extrai (termo, motor) de uma pesquisa explícita na internet, ou None."""
    if "browser" not in offered or _LOCAL_RE.search(query):
        return None
    text = query.strip().rstrip("?!. ")
    match = next((m for m in (pattern.fullmatch(text) for pattern in _SEARCH_RES) if m), None)
    if not match:
        return None
    groups = match.groupdict()
    raw_eng = (groups.get("eng") or groups.get("eng2") or "").strip().lower()
    engine = _ENGINE_MAP.get(raw_eng, "auto")
    term = match["query"].strip()
    # Remove preenchimentos coloquiais no início ("aí", "para mim") e preposição solta antes de loja/site
    # ("no mercado livre capa..." -> "mercado livre capa...", evitando o buscador focar na palavra "no")
    term = re.sub(r"^(?:a[ií]|pfv|por\s+favor|para\s+mim|pra\s+mim)\s+", "", term, flags=re.IGNORECASE).strip()
    term = re.sub(r"^(?:sobre|a\s+respeito\s+de|por)\s+", "", term, flags=re.IGNORECASE).strip()
    term = re.sub(r"^(?:n[ao]s?|em|pel[ao]s?)\s+(?=\S+\s+\S+)", "", term, flags=re.IGNORECASE).strip()
    if len(term) < 2:
        return None
    return term, engine


def planned_search(query: str, offered: Set[str]) -> Optional[str]:
    """Extrai o termo de uma pesquisa explícita na internet, ou None se a intenção não for evidente."""
    spec = planned_search_spec(query, offered)
    return spec[0] if spec else None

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


_NO_TOOLS_RE = re.compile(
    r"\b(?:nao\s+(?:ha|existe[mn]?|possuo|tenho(?:\s+acesso)?|consigo\s+(?:acessar|usar|ativar|chamar|pesquisar|criar))|"
    r"sem\s+(?:acesso\s+a|ferramentas?|tools?)|"
    r"nao\s+e\s+possivel\b.{0,80}\bsem\s+(?:usar\s+)?ferramentas?|"
    r"nao\s+posso\s+(?:usar|acessar|ativar|chamar))\b.{0,60}"
    r"\b(?:ferramentas?|tools?|mcp|mcp_\w+|internet|web|recursos?\s+externos?|plugins?|componentes?\s+visuais?)\b"
    r"|\b(?:precisaria|preciso)\s+(?:de\s+)?(?:ferramentas?|tools?|mcp_\w+)\b"
    r"|\bcomo\s+(?:um\s+)?assistente\s+local\b.{0,60}\b(?:sem\s+acesso|nao\s+(?:tenho|posso|consigo))\b"
)


def claims_no_tools(answer: str) -> bool:
    """Detecta quando o modelo afirma falsamente não ter ferramentas/MCP/internet disponíveis no turno."""
    norm = normalize_input(answer or "")
    if not norm or "modo offline" in norm:
        return False
    return bool(_NO_TOOLS_RE.search(norm))


NO_TOOLS_RETRY = (
    "ERRO INTERNO: você afirmou que não há ferramentas ou que não tem acesso, mas as ferramentas ESTÃO ATIVAS E PRONTAS neste turno: {tools}. "
    "NUNCA diga que não tem acesso ou que não pode usar ferramentas. "
    "Execute agora o pedido do usuário respondendo SOMENTE com <tool_call>{{\"name\": \"...\", \"arguments\": {{...}}}}</tool_call>."
)


_SECURITY_BLOCK_RE = re.compile(
    r"\b(?:bloquead[ao] por (?:seguranca|privacidade)|conclua essa etapa (?:manualmente|voce mesmo))\b"
)
_DEFLECT_RE = re.compile(
    r"\b(?:voce|vc) (?:pode|precisa|deve|consegue) (?:tentar )?(?:pesquisar|buscar|procurar|acessar|entrar|abrir|clicar|verificar|conferir|consultar|olhar|navegar|visitar|digitar|selecionar|filtrar|ir|usar|fazer|executar|rodar)\b"
    r"|\b(?:tente|tenta|experimente|sugiro que|sugerimos|recomendo (?:que )?|basta|vale) (?:voce )?(?:tentar )?(?:pesquisar|buscar|procurar|acessar|entrar|abrir|clicar|verificar|conferir|consultar|olhar|navegar|visitar|digitar|selecionar|filtrar|fazer|executar|rodar)\b"
    r"|\b(?:por favor,?\s+)?(?:execute|rode) (?:um |o |este |esse )?(?:desses |estes |esses )?comandos?\b"
    r"|\b(?:para (?:isso|encontrar|ver|saber|obter|comprar|conferir)(?:\s+\w+){0,2}|se preferir|nesse caso)[,:]?\s*(?:voce pode\s+)?(?:acesse|acessar|visite|visitar|abra|abrir|entre n[ao]|va para|clique em|pesquise|pesquisar|busque|buscar|procure|procurar)\b"
    r"|\bnao (?:consigo|posso|tenho acesso) (?:a )?(?:acessar|navegar|clicar|pesquisar|buscar|ver em tempo real|abrir)\b"
)


def is_deflecting_to_user(answer: str) -> bool:
    """Indica se o modelo está empurrando a tarefa para o usuário em vez de executar com ferramentas."""
    norm = normalize_input(answer or "")
    if not norm or _SECURITY_BLOCK_RE.search(norm):
        return False
    return bool(_DEFLECT_RE.search(norm))


KONSTELA_ACTION_RETRY = (
    "PARE de mandar o usuário tentar, pesquisar, acessar, clicar ou verificar sozinho. "
    "Quem executa a tarefa é VOCÊ agora usando as ferramentas `konstela` e `browser`. "
    "Chame imediatamente a ferramenta necessária (`konstela` `navigate`/`search`/`inspect`/`type`/`select`/`click`/`play`/`read_page`/`read_screen`, "
    "ou `browser` `search`/`visit`) e conclua o pedido."
)

_INTERACTIVE_GOAL_RE = re.compile(
    r"\b(?:compr\w*|produt\w*|tv|televis\w*|notebook\w*|celular\w*|smartphone\w*|preco\w*|modelo\w*|"
    r"melhor\w*|barat\w*|ofert\w*|loja\w*|site\w*|entr\w*|acess\w*|naveg\w*|interag\w*|"
    r"cliqu\w*|escolh\w*|selecion\w*|filtr\w*|orden\w*|compar\w*|avancad\w*|busc\w*|pesquis\w*)\b"
)


def is_interactive_browser_goal(query: str) -> bool:
    """Indica pedido que exige explorar/abrir sites reais em vez de responder só com snippets de busca."""
    norm = normalize_input(query or "")
    return bool(_INTERACTIVE_GOAL_RE.search(norm))


KONSTELA_BROWSE_CONTINUE = (
    "Você ainda só fez uma busca inicial e não abriu nem interagiu com nenhum site para cumprir o objetivo. "
    "Escolha um link relevante dos resultados e chame `konstela(action='navigate', url=...)` agora mesmo para abrir o site na tela, "
    "ou use `inspect`/`type`/`select`/`click` para avançar na busca e trazer opções/preços reais."
)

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
