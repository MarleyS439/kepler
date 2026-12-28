"""
Dados puros de roteamento de intenções: regras por skill, perfis para desempate e normalizações.

Ficam fora do roteador para facilitar leitura e ajustes sem mexer na lógica de pontuação.
"""

import re
from typing import Any, Dict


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

SKILL_RULES: Dict[str, Dict[str, Any]] = {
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
            "ollama", "git", "repositorio", "repo", "branch", "branches", "commit",
            "commits", "merge", "stash", "revisao", "revisoes", "tag", "tags", "shell",
            "comando", "comandos", "linha", "pip", "pacman"
        },
        "patterns": [
            re.compile(r"\b(?:rod|execut)(?:e|a|ar)\b.*\b(?:comando|shell|terminal)\b|^(?:rod|execut)(?:e|a|ar) (?:o )?(?:ls|df|du|ps|cat|git|grep|pip|python|npm|docker|systemctl|pacman|mkdir|touch|mv|cp)\b"),
            re.compile(r"\b(quais|mostre|liste|ver)\b.*\b(branches?|tags?|commits?|revisoes|stash)\b"),
            re.compile(r"\bgit\s+(status|branch|log|diff|show|stash|tag|remote)\b"),
            re.compile(r"\b(no|do|d[oa])\s+(repositorio|repo)\b"),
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
            "codigo", "txt", "rascunho", "scratch", "editar", "edite", "alterar",
            "altere", "corrigir", "corrija", "refatorar", "refatore", "funcao",
            "metodo", "classe", "linha", "linhas", "bug"
        },
        "patterns": [
            re.compile(r"\b(crie|criar|salve|salvar|grave|gravar|escreva|escrever|gere|gerar|programe|programar)\s+.*\b(arquivo|codigo|script|pasta|\.txt|\.py|\.java|\.sh)\b"),
            re.compile(r"\b(edite|editar|altere|alterar|corrija|corrigir|refatore|refatorar|arrume|arrumar)\s+.*\b(arquivo|codigo|script|funcao|metodo|classe|linha|\.py|\.js|\.ts|\.java|\.sh)\b"),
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
            "youtube", "navegador", "browser", "ouvir", "escutar", "musica", "musicas", "cancao",
            "rock", "pop", "rap", "jazz", "blues", "lofi", "playlist", "podcast", "clipe", "video", "videos", "assistir",
            "preco", "precos", "quanto custa", "valor", "comprar", "loja", "review", "especificacoes", "comparar",
            "capinha", "reais", "orcamento", "mercado livre", "amazon", "shopee", "magalu", "kabum",
            "github", "reddit", "stackoverflow",
            "receita", "artigo", "wikipedia", "cotacao", "dolar", "euro", "bitcoin", "placar", "lancamento", "lancamentos",
            "novidade", "novidades", "atualizacao", "atualizacoes", "abra o site",
            "abrir site", "abra no navegador", "abrir no navegador"
        },
        "patterns": [
            re.compile(r"\b(pesquis(e|ar|ando)|busc(ar|ando|que)|procur(e|ar|ando))\b"),
            re.compile(r"\b(na\s+internet|pela\s+internet|na\s+web|no\s+google|no\s+bing)\b"),
            re.compile(r"\b(preco\s+de|quanto\s+custa|quem\s+foi|quem\s+e)\s+[a-z0-9]+"),
            re.compile(r"\b(abra|abrir|abre)\s+(o\s+|a\s+)?(site|link|pagina|resultado|youtube|video)\s*(no\s+navegador|no\s+browser)?\b"),
            re.compile(r"\b(abra|abre|abrir)\s+(o\s+)?\w+\s+(resultado|link|site)\b"),
            re.compile(r"\b(poe|coloca|bota|toca|roda|passa)\s+(um|uma|o|a|uns|umas)?\s*(musica|som|rock|pop|rap|funk|jazz|blues|eletronica|sertanejo|pagode|samba|lofi|lo-fi|playlist|video|clipe|podcast|youtube)\b"),
            re.compile(r"\b(quero|queria|to\s+querendo|estou\s+querendo)\s+(ouvir|escutar|assistir)\b"),
            re.compile(r"\b(?:quero|queria|preciso\s+de)\s+(?:comprar\s+)?(?:um|uma)\s+(?:capinha|capa|celular|smartphone|notebook|tv|televisao|fone|headset|monitor|mouse|teclado|cadeira|geladeira|fogao|tenis|sapato)\b"),
            re.compile(r"\b(?:ate|abaixo\s+de|no\s+maximo)\s+(?:r\$\s*)?\d+\s*(?:reais|mil|conto)?\b|\br\$\s*\d+"),
            re.compile(r"\b(no|pelo|via|na)\s+(youtube|navegador|browser|konstela|chrome|firefox|chromium)\b"),
            re.compile(r"https?:\/\/[a-z0-9_\-\.]+"),
        ],
        "weight": 4,
    },
    "timer": {
        "keywords": {
            "timer", "temporizador", "alarme", "despertador", "cronometro", "cronômetro",
            "pomodoro", "contagem", "regressiva", "minuto", "minutos", "segundo", "segundos"
        },
        "patterns": [
            re.compile(r"\b(coloque|definir|defina|crie|inicie|iniciar|cancelar|pare|parar)\s+.*\b(timer|temporizador|pomodoro|alarme|despertador)\b"),
            re.compile(r"\b(timer\s+de|me\s+avise\s+em|avisa\s+em|lembra\s+em|daqui\s+a)\s+\d+\s*(m|min|minuto|minutos|s|seg|segundos?|h|hora|horas?)\b"),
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
    "konstela": {
        "keywords": {"konstela", "skydive", "navegador", "aba", "abas"},
        "patterns": [re.compile(r"\b(konstela|skydive|modo\s+skydive)\b|\b(no|pelo|via|na|com o|abre o|abrir o|foca o|focar o)\s+konstela\b")],
        "weight": 8,
    },
    "image": {
        "keywords": {"imagem", "imagens", "desenhe", "desenha", "desenho", "ilustracao", "ilustre", "wallpaper", "logo", "pinte", "pintura", "gere", "gerar"},
        "patterns": [re.compile(r"\b(gere|gera|crie|cria|faca|faz|desenhe|desenha) (uma? )?(imagem|foto|figura|ilustracao|desenho|arte|logo)\b")],
        "weight": 4,
    },
    "song": {
        "keywords": {"reconhecer", "reconheca", "reconhece", "identificar", "identifica", "identifique", "shazam", "canta", "cantor", "cantora", "banda", "descobre", "descobrir", "tocando"},
        "patterns": [re.compile(r"\b(que|qual) (musica|cancao|som|faixa) (e|eh) (essa|esta|esse|este)\b|\bquem canta\b|\breconhec\w* (essa|a|esse|o) (musica|som|faixa)\b|\bidentifi\w* (essa|a|esse|o) (musica|som|faixa)\b|\bo que(?: e| eh)?(?: que)? (esta|ta) tocando\b")],
        "weight": 5,
    },
    "media": {
        "keywords": {
            "musica", "musicas", "cancao", "faixa", "tocando", "player", "spotify",
            "pausa", "pausar", "pause", "retoma", "retomar", "pula", "pular", "proxima", "anterior",
            "playlist", "podcast"
        },
        "patterns": [
            re.compile(r"\b(paus(a|ar|e)|toc(a|ar|que|ue)|pul(a|ar|e)|retom(a|ar|e)|continu(a|ar|e))\s+.*\b(musica|faixa|video|som|podcast)\b"),
            re.compile(r"\b(o\s+que\s+(esta|ta)\s+tocando|proxima\s+(musica|faixa)|(musica|faixa)\s+anterior)\b"),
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

SKILL_PROFILES: Dict[str, str] = {
    "maps": "mapa maps endereco rota trajeto distancia perto proximo localizacao lugar chegar rua avenida bairro",
    "news": "noticia noticias manchete jornal acontecendo acontecimentos imprensa materia reportagem",
    "weather": "clima tempo previsao temperatura chuva sol calor frio umidade vento cidade",
    "terminal": "ram memoria swap cpu processador disco ssd espaco livre bateria volume som audio sistema servico systemd horas data uptime git repositorio repo branch branches commit commits merge stash tag tags revisao shell comando linha pacman pip",
    "application": "abrir fechar iniciar encerrar matar aplicativo programa software navegador editor terminal",
    "filesystem": "arquivo pasta diretorio criar salvar escrever gerar ler listar escanear script codigo python java bash downloads documentos desktop editar alterar corrigir refatorar funcao metodo classe linha bug",
    "document": "pdf planilha excel xlsx csv tabela celula contrato termo relatorio ler resumir editar",
    "vision": "imagem foto print screenshot captura tela ocr figura png jpg webp descrever analisar",
    "memory": "lembrete lembrar anotar nota guardar recado",
    "nextcloud": "nextcloud tarefa pendencia agenda calendario evento compromisso reuniao marcar agendar",
    "konstela": "konstela navegador skydive modo visual aba abas abrir site youtube pesquisar loja preco comparar foco janela",
    "image": "imagem gerar criar desenhar desenho ilustracao foto arte wallpaper logo pintura estilo",
    "song": "musica cancao reconhecer identificar shazam quem canta tocando ouvir nome artista banda",
    "eyes": "camera webcam olhos ver vendo enxergar objeto frente segurando mostrando cena descrever ler",
    "ktasks": "ktasks tarefa pendencia rotina agenda dia planejamento compromisso prioridade lista lembrete",
    "browser": "pesquisar buscar procurar internet web site pagina link url preco valor comprar loja review wikipedia github reddit stackoverflow como fazer youtube navegador browser ouvir escutar musica cancao rock pop rap jazz lofi playlist podcast video clipe assistir",
    "timer": "timer temporizador alarme despertador cronometro pomodoro contar contagem regressiva avisar daqui",
    "network": "ip rede wifi internet ping latencia dns conexao roteador modem cabo ethernet velocidade offline online oscilando",
    "clipboard": "clipboard copiar copia colar cola area de transferencia texto copiado",
    "notify": "notificacao notificar avisar alerta popup desktop tela",
    "docker": "docker container conteiner imagem compose ps stats start stop restart logs",
    "ports": "porta portas socket sockets ss lsof listen escuta processo pid ocupando rede",
    "desktop": "print screenshot captura tela monitor display bloquear trancar sessao suspender hibernar dormir",
    "knowledge": "estudar aprender base conhecimento rag apostila materia aula resumo estudo",
    "media": "musica cancao faixa tocar pausar pause retomar pular proxima anterior player spotify video podcast reproducao tocando",
    "plot": "grafico plot plotar curva funcao derivada integral area parabola seno cosseno barras valores eixo 3d esfera cubo cilindro cone toro superficie",
    "gemini": "gemini google ia nuvem perguntar consultar raciocinio complexo explicar",
}
