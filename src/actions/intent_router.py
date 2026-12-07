"""
Módulo de Roteamento de Intenções Léxicas com Validação Robusta.

Analisa a entrada textual do usuário aplicando normalização Unicode (sem acentos/diacríticos),
tokenização com lematização leve e avaliação de padrões semânticos de alta cobertura para selecionar
apenas as ferramentas estritamente pertinentes para o turno do assistente.

Cada schema enviado ao modelo custa segundos de processamento em CPU. Por isso, perguntas sem indício
de ferramenta seguem sem nenhuma, e as demais recebem apenas as mais prováveis.
"""

import re
import unicodedata
from typing import Dict, List

from config import config


def fold(text: str) -> str:
    """Remove acentos e maiúsculas sem alterar o comprimento, preservando as posições."""
    return "".join((unicodedata.normalize("NFKD", c)[0].lower() or c)[0] for c in text)


def canonical_name(text: str) -> str:
    """Troca o nome escolhido pelo usuário pelo nome padrão quando ele abre a frase, para as regras reconhecerem."""
    text = unicodedata.normalize("NFC", text)
    greeting = r"\s*(?:(?:hey|ei|oi|ola|e ai|fala|opa|ok|bom dia|boa tarde|boa noite),?\s+)?"
    match = re.match(rf"({greeting}){re.escape(fold(config.ASSISTANT_NAME))}\b", fold(text))
    return text[:match.end(1)] + config.DEFAULT_NAME + text[match.end():] if match else text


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


# Na fala, o pedido vem tanto no imperativo formal ("feche") quanto no coloquial ("fecha").
# As regras usam a forma formal; aqui a coloquial é convertida para ela.
_COLLOQUIAL = {
    "abre": "abra", "fecha": "feche", "encerra": "encerre", "inicia": "inicie", "executa": "execute", "mata": "mate",
    "cria": "crie", "salva": "salve", "grava": "grave", "escreve": "escreva", "gera": "gere", "lista": "liste",
    "procura": "procure", "pesquisa": "pesquise", "busca": "busque", "le": "leia", "analisa": "analise",
    "descreve": "descreva", "resume": "resuma", "copia": "copie", "estuda": "estude", "edita": "edite", "altera": "altere",
    "reinicia": "reinicie", "suspende": "suspenda", "bloqueia": "bloqueie", "tira": "tire", "coloca": "coloque",
    "pergunta": "pergunte", "consulta": "consulte", "notifica": "notifique", "anota": "anote", "guarda": "guarde",
}
_COLLOQUIAL_RE = re.compile(rf"\b({'|'.join(_COLLOQUIAL)})\b")


_SCREEN_RE = re.compile(r"\b(?:tela|telas|monitor|monitores|screen|print|captura|desktop|area de trabalho|janela|janelas|wallpaper|papel de parede)\b")
_CAMERA_RE = re.compile(r"\b(?:camera|webcam|olhos|eyes|segurando|na minha mao|na mao)\b")


class RobustIntentRouter:
    """
    Roteador léxico de alta precisão com suporte a pontuação cumulativa,
    e detecção multi-ferramenta.
    """

    # Mapeamento de Skills para padrões de alta fidelidade
    SKILL_RULES = {
        "maps": {
            # Sem "km" e "quilômetros": aparecem em conversões ("5 milhas em km"); rota e distância têm os padrões abaixo
            "keywords": {"maps", "mapa", "mapas", "endereco", "trajeto"},
            "patterns": [
                re.compile(r"\b(?:perto|proxim[oa]s?) (?:de mim|daqui|d[aeo]s?)\b|\b(?:por|aqui) perto\b"),
                re.compile(r"\bonde (?:eu )?(?:estou|fica|moro)\b|\bminha localizacao\b"),
                re.compile(r"\bdistancia (?:de|d[ao]|entre|ate)\b|\bcomo (?:eu )?(?:chego|chegar|vou|ir) (?:em|n[ao]|ao?|ate|para)\b|\brota (?:de|d[ao]|para|ate)\b"),
                re.compile(r"\bquanto tempo\b.*\b(?:ate|de carro|a pe)\b"),
            ],
            "weight": 3,
        },
        "news": {
            "keywords": {"noticia", "noticias", "manchete", "manchetes", "noticiario", "jornal", "g1"},
            "patterns": [
                re.compile(r"\b(?:site|portal|pagina) de noticias?\b"),
                re.compile(r"\bo que (?:esta |ta )?acontec\w+ (?:hoje|no (?:mundo|brasil|pais))\b"),
            ],
            "weight": 5,
        },
        "weather": {
            "keywords": {
                "clima", "previsao", "temperatura", "graus", "celsius",
                "chuva", "chovendo", "chover", "vai chover", "ensolarado",
                "geada", "tempestade", "nublado", "vento", "umidade"
            },
            "patterns": [
                re.compile(r"\b(como\s+esta\s+(o\s+)?(tempo|clima|dia)|qual\s+a\s+previsao|vai\s+chover|previsao\s+do\s+tempo|tempo\s+(hoje|amanha|la\s+fora))\b"),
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
                "ollama"
            },
            "patterns": [
                re.compile(r"\b(?:rod|execut)(?:e|a|ar)\b.*\b(?:comando|shell|terminal)\b|^(?:rod|execut)(?:e|a|ar) (?:o )?(?:ls|df|du|ps|cat|git|grep|pip|python|npm|docker|systemctl|pacman|mkdir|touch|mv|cp)\b"),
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
                "codigo", "txt", "rascunho", "scratch"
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
                "web", "online", "site", "pagina", "link", "url",
                "preco", "precos", "quanto custa",
                "receita", "artigo", "wikipedia", "cotacao", "dolar", "euro", "bitcoin", "placar", "lancamento", "abra o site",
                "abrir site", "abra no navegador", "abrir no navegador"
            },
            "patterns": [
                re.compile(r"\b(pesquis(e|ar|ando)|busc(ar|ando|que)|procur(e|ar|ando))\b"),
                re.compile(r"\b(na\s+internet|pela\s+internet|na\s+web|no\s+google|no\s+bing)\b"),
                re.compile(r"\b(preco\s+de|quem\s+foi|quem\s+e)\s+[a-z]+"),
                re.compile(r"\b(abra|abrir)\s+(o\s+)?(site|link|pagina|resultado)\s+(no\s+navegador|no\s+browser)?\b"),
                re.compile(r"\b(abra|abre|abrir)\s+(o\s+)?\w+\s+(resultado|link|site)\b"),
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
                "ip", "rede", "redes", "wifi", "wi-fi", "ping", "latencia", "latência", "dns",
                "conexao", "conectado", "conectividade", "bluetooth", "pareado", "pareados"
            },
            "patterns": [
                re.compile(r"\b(qual\s+(o\s+)?(meu\s+)?ip|meu\s+ip\s+(local|publico)?|diagnostico\s+de\s+rede)\b"),
                re.compile(r"\b(teste\s+de\s+ping|latencia\s+da\s+internet|como\s+esta\s+a\s+conexao|teste\s+de\s+conexao)\b"),
                re.compile(r"\b(qual\s+rede\s+wi-?fi|status\s+do\s+wi-?fi|estou\s+conectado|caiu\s+a\s+internet|sem\s+internet)\b"),
                re.compile(r"\b(valida(r)?|testa(r)?|verifi(ca|car|que)|checa(r|que)?)\s+.*\b(internet|conexao|rede|wi-?fi|bluetooth)\b"),
                re.compile(r"\b(internet|conexao|rede)\s+(esta|ta)\s+(ok|boa|funcionando|normal|lenta|fora|caindo)\b"),
                re.compile(r"\b(redes?\s+wi-?fi\s+(disponiveis|livres|abertas|proximas)|dispositivos?\s+bluetooth)\b"),
                re.compile(r"\bminha\s+internet\b"),
            ],
            "weight": 4,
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
                "estude", "estudar", "aprenda", "base de conhecimento",
                "rag", "materias", "notas de aula", "diretorio de estudo"
            },
            "patterns": [
                re.compile(r"\b(estude|estudar|aprenda|aprender)\s+(a\s+pasta|o\s+diretorio)\b"),
                re.compile(r"\b(o\s+que\s+os\s+arquivos\s+de\s+estudo\s+dizem|na\s+base\s+de\s+estudo)\b"),
                re.compile(r"\b(o\s+que|quais\s+pastas)\s+(voce\s+)?(ja\s+)?(estudou|aprendeu\s+das\s+pastas)\b"),
            ],
            "weight": 3,
        },
        "image": {
            "keywords": {"imagem", "imagens", "desenhe", "desenha", "desenho", "ilustracao", "ilustre", "wallpaper", "logo", "pinte", "pintura", "gere", "gerar"},
            "patterns": [re.compile(r"\b(gere|gera|crie|cria|faca|faz|desenhe|desenha) (uma? )?(imagem|foto|figura|ilustracao|desenho|arte|logo)\b")],
            "weight": 4,
        },
        "song": {
            "keywords": {"reconhecer", "reconheca", "shazam", "canta", "cantor", "cantora", "banda"},
            "patterns": [re.compile(r"\b(que|qual) (musica|cancao|som) (e|eh) (essa|esta)\b|\bquem canta\b|\breconhec\w* (essa|a) musica\b")],
            "weight": 4,
        },
        "media": {
            "keywords": {"musica", "musicas", "faixa", "tocando", "player", "spotify"},
            "patterns": [
                re.compile(r"\b(paus(a|ar|e)|toc(a|ar|que|ue)|pul(a|ar|e)|retom(a|ar|e)|continu(a|ar|e))\s+.*\b(musica|faixa|video|som)\b"),
            ],
            "weight": 3,
        },
        "nextcloud": {
            "keywords": {
                "nextcloud", "tarefa", "tarefas", "pendencia", "pendencias", "agenda", "agende", "agendar", "calendario",
                "evento", "eventos", "compromisso", "compromissos", "reuniao"
            },
            "patterns": [
                re.compile(r"\b(marque|marcar|marca|agende|agendar)\s+.*\b(hoje|amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo|dia\s+\d+)\b"),
            ],
            "weight": 4,
        },
        "eyes": {
            "keywords": {"camera", "webcam", "olhos", "vendo", "enxerga", "enxergando", "segurando", "mostrando", "exibindo", "veja", "olha", "olhe", "eyes", "visao"},
            "patterns": [re.compile(r"\b(o que (voce )?(ve|esta vendo)|descreva a cena|leia o que)\b")],
            "weight": 4,
        },
        "ktasks": {
            "keywords": {
                "ktasks", "tarefa", "tarefas", "pendencia", "pendencias", "rotina", "agenda", "compromisso", "compromissos",
                "planejamento", "lembrete"
            },
            "patterns": [
                re.compile(r"\b(meu dia|resumo do dia|minha rotina)\b"),
            ],
            "weight": 4,
        },
        "plot": {
            "keywords": {"grafico", "graficos", "plot", "plote", "plotar", "plota", "plotagem", "curva", "derivada", "integral", "funcao",
                         "3d", "esfera", "cubo", "cilindro", "cone", "toro", "helice", "superficie", "paraboloide", "piramide", "poliedro",
                         "tetraedro", "octaedro", "icosaedro", "polinomio", "polinomial", "calcule", "calcular", "calcula", "raiz",
                         "equacao", "area", "volume", "conta"},
            "patterns": [re.compile(r"\b(calculo (diferencial|integral)|f\s*\(\s*x\s*\))"),
                         # Contas: "a = 3", "quanto é 2^10", "sqrt(90)"
                         re.compile(r"(?:^|[\s,(])[a-z]\s*=\s*[-\d(]|\bquanto (?:e|vale|da|fica)\b.*\d|\bsqrt\s*\(")],
            "weight": 4,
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

    # Perfis semânticos para desempate BM25 leve quando keywords/regex não batem diretamente
    SKILL_PROFILES: Dict[str, str] = {
        "maps": "mapa maps endereco rota trajeto distancia perto proximo localizacao lugar chegar rua avenida bairro",
        "news": "noticia noticias manchete jornal acontecendo acontecimentos imprensa materia reportagem",
        "weather": "clima tempo previsao temperatura chuva sol calor frio umidade vento cidade",
        "terminal": "ram memoria swap cpu processador disco ssd espaco livre bateria volume som audio sistema servico systemd horas data uptime",
        "application": "abrir fechar iniciar encerrar matar aplicativo programa software navegador editor terminal",
        "filesystem": "arquivo pasta diretorio criar salvar escrever gerar ler listar escanear script codigo python java bash downloads documentos desktop",
        "document": "pdf planilha excel xlsx csv tabela celula contrato termo relatorio ler resumir editar",
        "vision": "imagem foto print screenshot captura tela ocr figura png jpg webp descrever analisar",
        "memory": "lembrete lembrar anotar nota guardar recado",
        "nextcloud": "nextcloud tarefa pendencia agenda calendario evento compromisso reuniao marcar agendar",
        "image": "imagem gerar criar desenhar desenho ilustracao foto arte wallpaper logo pintura estilo",
        "song": "musica cancao reconhecer identificar shazam quem canta tocando ouvir nome artista banda",
        "eyes": "camera webcam olhos ver vendo enxergar objeto frente segurando mostrando cena descrever ler",
        "ktasks": "ktasks tarefa pendencia rotina agenda dia planejamento compromisso prioridade lista lembrete",
        "browser": "pesquisar buscar procurar internet web site pagina link url preco wikipedia como fazer",
        "timer": "timer temporizador alarme cronometro pomodoro contar regressivo avisar",
        "network": "ip rede wifi internet ping latencia dns conexao roteador cabo offline online",
        "clipboard": "clipboard copiar colar area de transferencia texto copiado",
        "notify": "notificacao notificar avisar alerta popup desktop tela",
        "docker": "docker container conteiner imagem compose ps stats start stop restart logs",
        "ports": "porta portas socket sockets ss lsof listen escuta processo pid ocupando rede",
        "desktop": "print screenshot captura tela monitor display bloquear trancar sessao suspender dormir",
        "knowledge": "estudar aprender base conhecimento rag apostila materia aula resumo estudo",
        "media": "musica faixa tocar pausar proxima anterior player spotify video reproducao",
        "plot": "grafico plot plotar curva funcao derivada integral area parabola seno cosseno barras valores eixo 3d esfera cubo cilindro cone toro superficie",
        "gemini": "gemini google ia nuvem perguntar consultar raciocinio complexo explicar",
    }

    _OFFLINE_BLOCKED = config.ONLINE_SKILLS

    @classmethod
    def _bm25_skill_scores(cls, norm_q: str, available_skills: List[str]) -> Dict[str, float]:
        """Pontua skills por similaridade léxica TF-IDF/BM25 leve sobre perfis semânticos."""
        import math
        q_tokens = set(re.findall(r"\b[a-z0-9_\-]{2,}\b", norm_q))
        if not q_tokens:
            return {}

        docs = {s: cls.SKILL_PROFILES[s].split() for s in available_skills if s in cls.SKILL_PROFILES}
        n_docs = len(docs)
        if n_docs == 0:
            return {}

        avg_len = sum(len(t) for t in docs.values()) / n_docs
        df: Dict[str, int] = {}
        for tokens in docs.values():
            for t in set(tokens):
                df[t] = df.get(t, 0) + 1

        k1, b = 1.2, 0.75
        scores: Dict[str, float] = {}
        for skill, tokens in docs.items():
            doc_len = len(tokens)
            score = 0.0
            for qt in q_tokens:
                tf = tokens.count(qt)
                if tf == 0:
                    continue
                idf = math.log(1 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
                score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * (doc_len / avg_len)))
            # Uma única palavra em comum é coincidência, não intenção
            if len(q_tokens.intersection(tokens)) >= 2:
                scores[skill] = score
        return scores

    # Perguntas conceituais e pedidos de texto: o modelo responde sozinho, sem ferramentas
    _KNOWLEDGE_RE = re.compile(
        r"^(?:kepler,?\s+)?(?:me\s+)?(?:expli(?:ca|que|car)|defin(?:a|e|ir)|ensin(?:a|e|ar)|traduz(?:a|ir)?|cont(?:a|e|ar)|"
        r"o\s+que\s+(?:e|sao|significa)|qual\s+(?:e\s+)?a\s+(?:diferenca|capital)|como\s+funciona|por\s*que|"
        r"(?:escrev(?:a|e)|cri(?:a|e)|faca|faz)\s+(?:um|uma)\s+(?:poema|historia|piada|texto|email|e-mail|mensagem|frase|resumo|legenda))\b"
    )
    # Sinais de que a pergunta é sobre esta máquina, um arquivo ou dados atuais
    _CONCRETE_RE = re.compile(
        r"\b(?:meu|minha|meus|minhas|neste|nesta|nesse|nessa|aqui|agora|hoje|atual|salv\w+|arquivo|pasta|tela|pesquis\w+|internet)\b|[~/]|\.\w{2,4}\b"
    )

    @classmethod
    def add_dynamic(cls, skill: str, keywords: set, profile: str, weight: int = 3) -> None:
        """Regras de uma habilidade que só existe em tempo de execução (ferramentas de servidores MCP)."""
        cls.SKILL_RULES[skill] = {"keywords": set(keywords), "patterns": [], "weight": weight}
        cls.SKILL_PROFILES[skill] = profile

    @classmethod
    def remove_dynamic(cls, skill: str) -> None:
        cls.SKILL_RULES.pop(skill, None)
        cls.SKILL_PROFILES.pop(skill, None)

    @classmethod
    def filter_skills(cls, query: str, available_skills: List[str], is_offline: bool = False) -> List[str]:
        """
        Determina o subconjunto ideal de ferramentas candidatas para a solicitação.

        Combina correspondência léxica/regex de alta precisão com desempate BM25 leve
        sobre o catálogo de skills.
        """
        norm_q = normalize_input(canonical_name(query))
        # Avalia as duas formas: "pesquisa" e "busca" também são substantivos nas regras
        norm_q = f"{norm_q} {_COLLOQUIAL_RE.sub(lambda m: _COLLOQUIAL[m[1]], norm_q)}" if _COLLOQUIAL_RE.search(norm_q) else norm_q
        words = set(re.findall(r"\b[a-z0-9_\-]{2,}\b", norm_q))

        scores: Dict[str, int] = {s: 0 for s in available_skills}

        for skill, rule in cls.SKILL_RULES.items():
            if skill not in scores:
                continue

            matching_keywords = words.intersection(rule["keywords"])
            scores[skill] += len(matching_keywords) * rule["weight"]

            for pattern in rule["patterns"]:
                if pattern.search(norm_q):
                    scores[skill] += 5

        if is_offline:
            for blocked in cls._OFFLINE_BLOCKED:
                if blocked in scores:
                    scores[blocked] = 0

        if cls._KNOWLEDGE_RE.search(norm_q) and not cls._CONCRETE_RE.search(norm_q):
            return []

        # Expressões com mais de uma palavra não aparecem na tokenização e são buscadas na frase
        for skill, rule in cls.SKILL_RULES.items():
            if scores.get(skill) is not None and not (is_offline and skill in cls._OFFLINE_BLOCKED):
                scores[skill] += rule["weight"] * sum(1 for k in rule["keywords"] if " " in k and k in norm_q)

        # Tela é captura de tela, câmera é olhos: "o que está exibindo na tela" nunca vai para a webcam
        screen, camera = _SCREEN_RE.search(norm_q), _CAMERA_RE.search(norm_q)
        if screen and not camera and "eyes" in scores:
            scores["eyes"] = 0
        elif camera and not screen and "desktop" in scores:
            scores["desktop"] = 0

        positive_skills = [(s, score) for s, score in scores.items() if score > 0]

        # 1. Padrões Conversacionais Puros (economiza tokens e evita tool-calling desnecessário)
        conversational_patterns = [
            re.compile(r"^(oi|ola|hey|e\s+ai|opa|fala|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+bem|como\s+vai|como\s+voce\s+esta|quem\s+e\s+voce|o\s+que\s+voce\s+faz|qual\s+seu\s+nome|obrigado|obrigada|valeu|beleza|show|perfeito|tchau|adeus)\b"),
            re.compile(r"\b(me\s+conte\s+uma\s+piada|conte\s+uma\s+historia|o\s+que\s+acha|qual\s+sua\s+opiniao|voce\s+e\s+humano|voce\s+e\s+uma\s+ia)\b"),
        ]
        if not positive_skills and any(p.search(norm_q) for p in conversational_patterns):
            return []

        # 2. Desempate BM25 quando nenhuma skill pontuou ou a pontuação foi fraca
        if not positive_skills or (max(s for _, s in positive_skills) < 3 and len(positive_skills) <= 1):
            bm25 = cls._bm25_skill_scores(norm_q, available_skills)
            if is_offline:
                for blocked in cls._OFFLINE_BLOCKED:
                    bm25.pop(blocked, None)
            if bm25:
                ranked = sorted(bm25.items(), key=lambda x: x[1], reverse=True)
                selected_bm25 = [s for s, _ in ranked[:2]]
                # Garante que skills lexicais fracas ainda sejam consideradas se couberem
                for s, _ in positive_skills:
                    if s not in selected_bm25:
                        selected_bm25.append(s)
                return selected_bm25[:3]
            # Nenhum indício de ferramenta: é conversa. Enviar schemas "por via das dúvidas" custava
            # mais de 20 segundos de processamento e induzia chamadas sem sentido.
            return []

        positive_skills.sort(key=lambda x: x[1], reverse=True)
        max_score = positive_skills[0][1]

        selected = [s for s, score in positive_skills if score >= max(2, int(max_score * 0.5))]
        is_compound = bool(re.search(r"\b(e\s+depois|depois|tambem|alem\s+disso|entao)\b|,", norm_q))
        limit = 5 if is_compound else 3
        return selected[:limit]


# Instância global singleton do roteador
intent_router = RobustIntentRouter()
