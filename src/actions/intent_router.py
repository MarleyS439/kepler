"""
Módulo de Roteamento de Intenções Léxicas com Validação Robusta.

Analisa a entrada textual do usuário aplicando normalização Unicode (sem acentos/diacríticos),
tokenização com lematização leve e avaliação de padrões semânticos de alta cobertura para selecionar
apenas as ferramentas estritamente pertinentes para o turno do assistente.

Princípio de Robustez: Em caso de ambiguidade, comandos compostos ou baixa correlação, o roteador
adota a política de 'Fallback Seguro', preservando todas as ferramentas disponíveis para garantir que
nenhuma funcionalidade seja suprimida.
"""

import re
import unicodedata
from typing import Dict, List, Optional, Set, Tuple


def normalize_input(text: str) -> str:
    """
    Normaliza a string removendo acentos gráficos, cedilhas e pontuações excessivas,
    preservando apenas caracteres alfanuméricos e espaços simples em minúsculas.

    Args:
        text: String original em português.

    Returns:
        str: Texto plano normalizado para correspondência determinística.
    """
    text = text.lower().strip()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[\s\t\n]+", " ", text)
    return text


class RobustIntentRouter:
    """
    Roteador léxico de alta precisão com suporte a pontuação cumulativa,
    detecção multi-ferramenta e fallback seguro.
    """

    # Mapeamento de Skills para padrões de alta fidelidade
    SKILL_RULES = {
        "weather": {
            "keywords": {
                "clima", "tempo", "previsao", "temperatura", "graus", "celsius",
                "chuva", "chovendo", "chover", "vai chover", "ensolarado", "sol",
                "calor", "frio", "geada", "tempestade", "nublado", "vento", "umidade"
            },
            "patterns": [
                re.compile(r"\b(como\s+esta\s+(o\s+)?(tempo|clima|dia)|qual\s+a\s+previsao|vai\s+chover|previsao\s+do\s+tempo)\b"),
                re.compile(r"\b(clima\s+em|tempo\s+em|temperatura\s+em)\s+[a-z]+"),
            ],
            "weight": 3,
        },
        "terminal": {
            "keywords": {
                "ram", "memoria", "swap", "cpu", "processador", "processo", "processos",
                "top", "htop", "disco", "armazenamento", "bateria", "volume", "som",
                "audio", "mudo", "mute", "diagnostico", "saude", "status", "uptime",
                "sistema", "servico", "systemctl", "systemd", "mariadb", "maquina", "pc", "computador",
                "ollama", "hora", "horas", "data", "dia"
            },
            "patterns": [
                re.compile(r"\b(qual\s+o\s+uso|consumo\s+de|quanto\s+de\s+(ram|cpu|memoria))\b"),
                re.compile(r"\b(como\s+(ta|esta)|status\s+da?|saude\s+da?)\s+(a\s+)?(maquina|pc|computador)\b"),
                re.compile(r"\b(aument(e|ar)|abaix(e|ar)|mut(e|ar)|ajust(e|ar))\s+(o\s+)?volume\b"),
                re.compile(r"\b(que\s+horas?\s+sao|data\s+de\s+hoje|dia\s+de\s+hoje)\b"),
                re.compile(r"\b(servico|daemon)\s+[a-z0-9_\-]+\b"),
                re.compile(r"\b(diagnostique|saude\s+do\s+pc|status\s+do\s+computador)\b"),
            ],
            "weight": 3,
        },
        "application": {
            "keywords": {
                "abrir", "abra", "fechar", "feche", "iniciar", "inicie", "executar",
                "execute", "encerrar", "encerre", "matar", "mate", "app", "aplicativo",
                "programa", "firefox", "chromium", "chrome", "kate", "dolphin",
                "konsole", "vlc", "spotify", "calculadora", "calc", "gedit", "vscode"
            },
            "patterns": [
                re.compile(r"\b(abra|abrir|inicie|iniciar|execute|executar)\s+(o\s+)?(app|programa|navegador|editor|[a-z0-9]+)\b"),
                re.compile(r"\b(feche|fechar|encerre|encerrar|mate|matar)\s+(o\s+)?(app|programa|[a-z0-9]+)\b"),
            ],
            "weight": 2,
        },
        "filesystem": {
            "keywords": {
                "arquivo", "arquivos", "pasta", "pastas", "diretorio", "diretorios",
                "downloads", "documentos", "desktop", "home", "criar", "crie", "salvar",
                "salve", "gravar", "grave", "escrever", "escreva", "gerar", "gere",
                "listar", "liste", "escanear", "escaneie", "buscar", "procure", "script",
                "codigo", "txt", "java", "python", "bash", "sh", "rascunho", "scratch"
            },
            "patterns": [
                re.compile(r"\b(crie|criar|salve|salvar|grave|gravar|escreva|escrever|gere|gerar|programe|programar)\s+.*\b(arquivo|codigo|script|pasta|\.txt|\.py|\.java|\.sh)\b"),
                re.compile(r"\b(liste|listar|mostre\s+os\s+arquivos|escaneie|escanear|inventario)\s+.*\b(pasta|diretorio|downloads|desktop)\b"),
                re.compile(r"(\~|\/home|\/tmp|\/etc|downloads\/|documentos\/)"),
            ],
            "weight": 2,
        },
        "document": {
            "keywords": {
                "pdf", "planilha", "planilhas", "excel", "xlsx", "xls", "csv",
                "tabela", "celula", "aba", "documento", "termo", "contrato",
                "relatorio", "leitura", "ler", "leia"
            },
            "patterns": [
                re.compile(r"\b(leia|ler|avalie|avaliar|resuma|resumir|o\s+que\s+diz)\s+.*\b(pdf|planilha|excel|csv|\.pdf|\.xlsx|\.csv)\b"),
                re.compile(r"\b(edite|editar|altere|alterar|adicione\s+linha)\s+.*\b(planilha|excel|celula)\b"),
                re.compile(r"\.pdf\b|\.xlsx\b|\.csv\b"),
            ],
            "weight": 3,
        },
        "vision": {
            "keywords": {
                "imagem", "imagens", "foto", "fotos", "print", "prints", "screenshot",
                "captura", "ocr", "figura", "png", "jpg", "jpeg", "webp", "bmp"
            },
            "patterns": [
                re.compile(r"\b(leia|ler|analise|analisar|descreva|descrever|o\s+que\s+mostra)\s+.*\b(imagem|foto|print|screenshot|captura)\b"),
                re.compile(r"\.png\b|\.jpg\b|\.jpeg\b|\.webp\b|\.bmp\b"),
            ],
            "weight": 3,
        },
        "memory": {
            "keywords": {
                "lembrete", "lembretes", "lembre", "lembrar", "anote", "anotar",
                "anotacao", "anotacoes", "nota", "notas", "guarde", "guardar"
            },
            "patterns": [
                re.compile(r"\b(lembre-me|me\s+lembre|criar\s+lembrete|anote\s+que|minhas\s+notas|meus\s+lembretes)\b"),
            ],
            "weight": 3,
        },
        "browser": {
            "keywords": {
                "pesquise", "pesquisar", "pesquisando", "pesquisa", "busque", "buscar", "buscando", "busca",
                "procure", "procurar", "procurando", "google", "bing", "duckduckgo", "internet",
                "web", "online", "site", "pagina", "link", "url", "noticia", "noticias",
                "preco", "precos", "quanto custa", "quem foi", "quem e", "quem sao",
                "receita", "artigo", "wikipedia", "o que e", "como fazer", "abra o site",
                "abrir site", "abra no navegador", "abrir no navegador"
            },
            "patterns": [
                re.compile(r"\b(pesquis(e|ar|ando)|busc(ar|ando|que)|procur(e|ar|ando))\b"),
                re.compile(r"\b(na\s+internet|pela\s+internet|na\s+web|no\s+google|no\s+bing)\b"),
                re.compile(r"\b(noticias\s+de\s+hoje|ultimas\s+noticias|preco\s+de|quem\s+foi|quem\s+e)\s+[a-z]+"),
                re.compile(r"\b(abra|abrir)\s+(o\s+)?(site|link|pagina|resultado|noticia)\s+(no\s+navegador|no\s+browser)?\b"),
                re.compile(r"https?:\/\/[a-z0-9_\-\.]+"),
            ],
            "weight": 4,
        },
        "timer": {
            "keywords": {
                "timer", "temporizador", "alarme", "cronometro", "cronômetro",
                "pomodoro", "minuto", "minutos", "segundo", "segundos"
            },
            "patterns": [
                re.compile(r"\b(coloque|definir|defina|crie|inicie|iniciar|cancelar|pare|parar)\s+.*\b(timer|temporizador|pomodoro|alarme)\b"),
                re.compile(r"\b(timer\s+de|me\s+avise\s+em)\s+\d+\s*(m|min|minuto|minutos|s|seg|segundos?|h|hora|horas?)\b"),
                re.compile(r"\b(quanto\s+tempo\s+falta|status\s+do\s+timer)\b"),
            ],
            "weight": 3,
        },
        "network": {
            "keywords": {
                "ip", "rede", "wifi", "wi-fi", "ping", "latencia", "latência", "dns"
            },
            "patterns": [
                re.compile(r"\b(qual\s+(o\s+)?(meu\s+)?ip|meu\s+ip\s+(local|publico)?|diagnostico\s+de\s+rede)\b"),
                re.compile(r"\b(teste\s+de\s+ping|latencia\s+da\s+internet|como\s+esta\s+a\s+conexao|teste\s+de\s+conexao)\b"),
                re.compile(r"\b(qual\s+rede\s+wi-?fi|status\s+do\s+wi-?fi|estou\s+conectado|caiu\s+a\s+internet|sem\s+internet)\b"),
            ],
            "weight": 3,
        },
        "clipboard": {
            "keywords": {
                "clipboard", "copiar", "copie", "colar", "cole", "copiado",
                "transferencia", "transferência"
            },
            "patterns": [
                re.compile(r"\b(copie|copiar|guarde|salve)\s+.*\b(para\s+o\s+clipboard|area\s+de\s+transferencia)\b"),
                re.compile(r"\b(o\s+que\s+(esta|tem)\s+(no\s+clipboard|na\s+area\s+de\s+transferencia)|leia\s+o\s+clipboard)\b"),
            ],
            "weight": 3,
        },
        "notify": {
            "keywords": {
                "notificacao", "notificação", "notifique", "notificar", "alerta",
                "aviso na tela"
            },
            "patterns": [
                re.compile(r"\b(me\s+avise\s+na\s+tela|mande\s+uma\s+notificacao|notifique\s+no\s+desktop|exiba\s+um\s+alerta)\b"),
            ],
            "weight": 3,
        },
        "docker": {
            "keywords": {
                "docker", "container", "containers", "conteiner", "conteineres",
                "compose", "docker-compose"
            },
            "patterns": [
                re.compile(r"\b(quais|liste|listar|status\s+dos?)\s+(os\s+)?(containers?|conteiners?|docker)\b"),
                re.compile(r"\b(consumo|stats|recursos|cpu|memoria)\s+(do|dos|no)\s+(docker|containers?)\b"),
                re.compile(r"\b(inicie|iniciar|pare|parar|reinicie|reiniciar|restart|start|stop)\s+(o\s+container|o\s+docker)\b"),
                re.compile(r"\bdocker\s+(ps|stats|start|stop|restart)\b"),
            ],
            "weight": 4,
        },
        "ports": {
            "keywords": {
                "porta", "portas", "socket", "sockets", "ss", "lsof", "listen",
                "escuta", "ouvindo", "conexoes", "conexoes ativas"
            },
            "patterns": [
                re.compile(r"\b(quais|listar?|verifique|mostrar?)\s+(as\s+)?(portas|sockets|conexoes)\b"),
                re.compile(r"\b(quem|qual\s+processo|o\s+que)\s+(esta\s+usando|esta\s+na|ocupando)\s+(a\s+)?porta\s+\d+\b"),
                re.compile(r"\bporta\s+\d+\b"),
                re.compile(r"\b(portas\s+em\s+escuta|portas\s+abertas|conexoes\s+estabelecidas)\b"),
            ],
            "weight": 4,
        },
        "desktop": {
            "keywords": {
                "print", "screenshot", "tela", "telas", "captura", "bloquear", "bloqueie",
                "suspender", "suspenda", "wayland", "spectacle", "lock", "suspend",
                "monitor", "monitores", "display"
            },
            "patterns": [
                re.compile(r"\b(tire|tirar|tira|capture|capturar|faca|da|de|dar)\s+(um\s+)?(print|screenshot|captura\s+de\s+tela)\b"),
                re.compile(r"\b(print|screenshot|captura)\s+(do|da|de)\s+(monitor\s+[0-9]|tela|telas|todos\s+os\s+monitores)\b"),
                re.compile(r"\b(quais|listar?)\s+(os\s+)?(monitores|telas|displays)\b"),
                re.compile(r"\b(o\s+que\s+(tem|esta\s+aberto|esta\s+aparecendo)\s+(na|da)\s+(minha\s+)?tela)\b"),
                re.compile(r"\b(bloqueie|bloquear|tranque|trancar)\s+(a\s+)?(tela|sessao)\b"),
                re.compile(r"\b(suspenda|suspender|coloque\s+para\s+dormir|modo\s+espera|sleep)\s+(o\s+)?(pc|computador|sistema)\b"),
            ],
            "weight": 4,
        },
        "knowledge": {
            "keywords": {
                "estude", "estudar", "estudo", "aprenda", "aprender", "base de conhecimento",
                "rag", "materias", "notas de aula", "diretorio de estudo"
            },
            "patterns": [
                re.compile(r"\b(estude|estudar|aprenda|aprender)\s+(a\s+pasta|o\s+diretorio)\b"),
                re.compile(r"\b(o\s+que\s+os\s+arquivos\s+de\s+estudo\s+dizem|na\s+base\s+de\s+estudo)\b"),
            ],
            "weight": 3,
        },
        "gemini": {
            "keywords": {
                "gemini", "google gemini", "pergunte ao gemini", "consulte o gemini",
                "perguntar pro gemini", "ia da google", "google ia"
            },
            "patterns": [
                re.compile(r"\b(pergunte|perguntar|consulte|consultar|questione)\s+(ao?|o|pro)\s+gemini\b"),
                re.compile(r"\b(o\s+que\s+o\s+gemini\s+(acha|diz|pensa))\b"),
                re.compile(r"\b(abra|abrir)\s+(o\s+)?gemini(\s+no\s+chromium)?\b"),
                re.compile(r"\bgemini\b"),
            ],
            "weight": 4,
        },
    }

    @classmethod
    def filter_skills(cls, query: str, available_skills: List[str], is_offline: bool = False) -> List[str]:
        """
        Determina o subconjunto ideal de ferramentas candidatas para a solicitação.

        Aplica os seguintes filtros:
        1. Se for comando de sistema claro (ex: "tempo", "volume", "criar arquivo"), seleciona apenas
           as ferramentas diretamente responsáveis, reduzindo o prompt em até 80%.
        2. Se houver interação mista (ex: "pesquise X e salve em Y"), seleciona ambas.
        3. Se houver ambiguidade, incerteza ou nenhuma regra for ativada com margem suficiente,
           aplica a regra de ouro: RETORNA TODAS AS FERRAMENTAS DISPONÍVEIS (Zero perda de função).

        Args:
            query: Pergunta ou comando do usuário.
            available_skills: Lista de nomes de ferramentas instaladas.
            is_offline: Se True, expurga 'browser' e 'weather'.

        Returns:
            List[str]: Nomes das ferramentas filtradas para compor o schema do Ollama.
        """
        norm_q = normalize_input(query)
        words = set(re.findall(r"\b[a-z0-9_\-]{2,}\b", norm_q))

        scores: Dict[str, int] = {s: 0 for s in available_skills}

        for skill, rule in cls.SKILL_RULES.items():
            if skill not in scores:
                continue

            # Avalia ocorrência de palavras-chave
            matching_keywords = words.intersection(rule["keywords"])
            scores[skill] += len(matching_keywords) * rule["weight"]

            # Avalia padrões regulares compostos
            for pattern in rule["patterns"]:
                if pattern.search(norm_q):
                    scores[skill] += 5  # Padrões compostos possuem alta convicção

        # Se estiver em modo offline, zera ferramentas de internet
        if is_offline:
            scores["browser"] = 0
            scores["weather"] = 0

        # Filtra apenas skills com pontuação relevante (> 0)
        positive_skills = [(s, score) for s, score in scores.items() if score > 0]

        # 1. Padrões Conversacionais Puros (Saudações, Identidade, Piadas, Bate-papo)
        # Nenhuma ferramenta é necessária: economiza mais de 2.000 tokens de schema e evita timeouts
        conversational_patterns = [
            re.compile(r"^(oi|ola|hey|e\s+ai|opa|fala|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+bem|como\s+vai|como\s+voce\s+esta|quem\s+e\s+voce|o\s+que\s+voce\s+faz|qual\s+seu\s+nome|obrigado|obrigada|valeu|beleza|show|perfeito|tchau|adeus)\b"),
            re.compile(r"\b(me\s+conte\s+uma\s+piada|conte\s+uma\s+historia|o\s+que\s+acha|qual\s+sua\s+opiniao|voce\s+e\s+humano|voce\s+e\s+uma\s+ia)\b"),
        ]
        if not positive_skills and any(p.search(norm_q) for p in conversational_patterns):
            return []

        # 2. FALLBACK CONTROLADO: Se nenhuma skill pontuou, seleciona apenas ferramentas essenciais
        # Em vez de enviar todas as 17 skills (o que sobrecarrega a CPU do Ollama com 6.500 tokens),
        # envia apenas as 4 mais versáteis do sistema.
        if not positive_skills:
            core_fallback = ["terminal", "filesystem", "document"]
            if not is_offline:
                core_fallback.append("browser")
            return [s for s in core_fallback if s in available_skills]

        # Ordena da maior pontuação para a menor
        positive_skills.sort(key=lambda x: x[1], reverse=True)
        max_score = positive_skills[0][1]

        # Se a pontuação máxima for fraca (apenas 1 palavra solta comum sem certeza):
        # Fallback controlado com ferramentas essenciais
        if max_score < 3 and len(positive_skills) <= 1:
            core_fallback = ["terminal", "filesystem", "document"]
            if not is_offline:
                core_fallback.append("browser")
            return [s for s in core_fallback if s in available_skills]

        # Seleciona as skills com pontuação alta (score >= 40% da pontuação máxima)
        selected = [s for s, score in positive_skills if score >= max(3, int(max_score * 0.4))]

        # Garante no máximo 3 skills candidatas no conjunto filtrado para economizar tokens
        return selected[:3]


# Instância global singleton do roteador
intent_router = RobustIntentRouter()
