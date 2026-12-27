"""
Permissões que o usuário dá a cada habilidade, ou a cada ação dela.

Só restringem: "livre" é o comportamento normal, em que as ações de impacto continuam pedindo autorização.
São lidas do disco a cada uso, para valer na hora também em outra janela ou terminal aberto.
"""

from typing import Any, Dict, List, NamedTuple, Tuple

from core import settings

FREE, ASK, OFF = "livre", "perguntar", "desligada"
LEVELS: Dict[str, str] = {
    FREE: "usa quando você pedir; ações de impacto continuam pedindo autorização",
    ASK: "pede autorização todas as vezes",
    OFF: "nunca usa",
}
_ORDER = (FREE, ASK, OFF)


class Info(NamedTuple):
    """Como uma habilidade é apresentada ao usuário."""

    title: str
    icon: str
    group: str
    # O que ela pergunta por conta própria, mesmo quando está livre
    asks: str
    # Ações e o que cada uma faz; nomes separados por espaço são sinônimos
    actions: Tuple[Tuple[str, str], ...] = ()


CATALOG: Dict[str, Info] = {
    "browser": Info("Pesquisa na web", "internet-web-browser", "Informação", "Abrir links que você não escreveu e que não vieram de uma busca", (
        ("search", "Pesquisar na internet"), ("visit", "Ler páginas"), ("open", "Abrir páginas no navegador"))),
    "maps": Info("Mapas", "mark-location", "Informação", "Detectar onde você está, na primeira vez", (
        ("where", "Dizer onde você está"), ("nearby", "Achar lugares por perto"), ("find", "Achar endereços"),
        ("route", "Calcular rotas"), ("open", "Abrir no Google Maps"))),
    "news": Info("Notícias", "news-subscribe", "Informação", "", (
        ("headlines more", "Buscar manchetes"), ("read", "Ler o começo de uma matéria"), ("open", "Abrir notícias e sites no navegador"))),
    "weather": Info("Clima", "weather-few-clouds", "Informação", ""),
    "gemini": Info("Google Gemini", "cloudstatus", "Informação", "Enviar uma pergunta ao Gemini quando você pedir", (
        ("ask", "Enviar perguntas"), ("open", "Abrir o Gemini no navegador"))),
    "document": Info("Documentos", "x-office-document", "Arquivos e estudo", "Ler arquivos ocultos ou privados", (
        ("read_document", "Ler PDF, Word, planilhas e texto"), ("edit_excel", "Alterar planilhas"))),
    "filesystem": Info("Arquivos", "folder", "Arquivos e estudo", "Sobrescrever arquivos e mexer em arquivos ocultos", (
        ("read", "Ler arquivos"), ("list", "Listar pastas"), ("search", "Procurar pelo nome"), ("scan", "Fazer inventário de pastas"),
        ("write", "Criar e alterar arquivos"), ("edit", "Trocar trechos de arquivos"), ("undo", "Desfazer a última edição"),
        ("append", "Completar arquivos no fim"),
        ("scratch", "Guardar rascunhos na pasta do assistente"))),
    "knowledge": Info("Materiais de estudo", "bookmarks", "Arquivos e estudo", "", (
        ("study", "Indexar pastas"), ("query", "Responder com base nelas"), ("list", "Listar o que foi estudado"), ("clear", "Esquecer tudo"))),
    "vision": Info("Imagens", "image-x-generic", "Arquivos e estudo", "", (
        ("ocr", "Ler o texto de imagens"), ("describe", "Descrever o que aparece"), ("auto", "Escolher entre ler e descrever"),
        ("batch", "Analisar uma pasta de imagens"))),
    "nextcloud": Info("Nextcloud", "folder-cloud", "Dia a dia", "", (
        ("add_task", "Criar tarefas"), ("complete_task", "Concluir tarefas"), ("list_tasks", "Ver suas tarefas"),
        ("add_event", "Criar eventos"), ("list_events", "Ver sua agenda"))),
    "ktasks": Info("KTasks", "view-task", "Dia a dia", "", (
        ("day", "Resumir o dia"), ("list_tasks", "Ver suas tarefas"), ("list_routine", "Ver sua rotina"),
        ("add_task", "Criar tarefas"), ("complete_task", "Concluir tarefas"), ("open", "Abrir o KTasks"))),
    "timer": Info("Temporizadores", "chronometer", "Dia a dia", "", (("set", "Criar"), ("status", "Ver o tempo restante"), ("cancel", "Cancelar"))),
    "memory": Info("Notas", "knotes", "Dia a dia", "Apagar todas as notas", (("add", "Anotar"), ("list", "Ver as notas"), ("clear", "Apagar tudo"))),
    "media": Info("Música e vídeo", "media-playback-start", "Dia a dia", "", (
        ("play pause toggle stop", "Tocar e pausar"), ("next previous", "Trocar de faixa"), ("status", "Ver o que está tocando"))),
    "image": Info("Gerar imagens", "viewimage", "Informação", "", (
        ("generate", "Gerar uma imagem a partir de uma descrição"), ("again", "Fazer outra versão"), ("change", "Alterar a última imagem"))),
    "plot": Info("Gráficos", "office-chart-line", "Informação", "", (
        ("function", "Desenhar funções, com derivada e integral"), ("data", "Fazer gráficos de barras com valores"),
        ("scene", "Desenhar em 3D: formas, superfícies e curvas"), ("calculate", "Fazer contas com variáveis e funções"))),
    "song": Info("Reconhecer música", "media-optical-audio", "Dia a dia", "", (
        ("recognize", "Ouvir e dizer que música está tocando"),)),
    "clipboard": Info("Área de transferência", "edit-paste", "Dia a dia", "", (("read", "Ler o que está copiado"), ("write", "Copiar textos"))),
    "notify": Info("Notificações", "notifications", "Dia a dia", ""),
    "android": Info("Android Remoto", "smartphone", "Dia a dia", "", (
        ("open_url", "Abrir link no celular"), ("clipboard", "Copiar texto para o celular"),
        ("notify", "Enviar notificação para o celular"), ("status", "Ver celulares conectados"))),
    "eyes": Info("Kepler Eyes", "camera-web", "Computador", "", (
        ("look", "Dizer o que a câmera está vendo"), ("identify", "Dizer o que você mostra ou segura"), ("describe", "Descrever a cena com o modelo visual"),
        ("activity", "Dizer o que a pessoa está fazendo"), ("ask", "Responder perguntas sobre a imagem (cabelo, roupa, gesto)"),
        ("photo", "Tirar uma foto e salvar em Imagens"), ("portrait", "Gerar uma imagem de como ele te vê"),
        ("read", "Ler um texto mostrado à câmera"),
        ("learn", "Guardar um objeto mostrado para reconhecê-lo depois"), ("forget", "Esquecer um objeto ensinado"),
        ("learned", "Listar os objetos ensinados"), ("start", "Ligar os olhos"), ("stop", "Desligar os olhos"))),
    "application": Info("Programas", "applications-all", "Computador", "Fechar programas", (
        ("open", "Abrir"), ("close", "Fechar"), ("list", "Listar os abertos"))),
    "desktop": Info("Tela e sessão", "video-display", "Computador", "Suspender o computador", (
        ("screenshot", "Capturar e analisar a tela"), ("monitors info", "Ver os monitores"), ("lock", "Bloquear a sessão"),
        ("suspend", "Suspender"))),
    "terminal": Info("Sistema", "utilities-terminal", "Computador", "Executar comandos que não sejam só de leitura. Os destrutivos são bloqueados", (
        ("status diagnose", "Ver CPU, RAM, disco e bateria"), ("processes", "Ver processos"), ("service", "Ver serviços"),
        ("volume", "Ajustar o volume"), ("datetime", "Dizer data e hora"), ("exec", "Executar comandos"))),
    "network": Info("Rede", "network-wireless", "Computador", "", (
        ("info", "Ver o IP"), ("ping", "Testar a conexão"), ("wifi wifi_scan", "Ver redes Wi-Fi"), ("bluetooth", "Ver dispositivos Bluetooth"))),
    "ports": Info("Portas", "network-connect", "Computador", "", (
        ("list", "Listar as abertas"), ("check", "Ver quem usa uma porta"), ("connections", "Ver conexões"))),
    "docker": Info("Docker", "utilities-system-monitor", "Computador", "Parar e reiniciar containers", (
        ("ps list", "Listar containers"), ("stats", "Ver o consumo"), ("start", "Iniciar"), ("stop", "Parar"), ("restart", "Reiniciar"))),
    "konstela": Info("Konstela", "internet-web-browser", "Navegador", "", (
        ("navigate", "Abrir sites HTTPS seguros no Konstela"), ("search", "Pesquisar nos buscadores do Konstela"),
        ("play", "Tocar música ou vídeo no YouTube pelo Konstela"),
        ("inspect", "Inspecionar elementos interativos da página"), ("type", "Preencher buscas e filtros não-sensíveis"),
        ("select", "Selecionar opções de filtros ou ordenação"), ("click", "Clicar em links ou botões da página"),
        ("links", "Listar links da aba"), ("copy_link", "Copiar URL da página ou de um link"),
        ("tab", "Gerenciar abas, zoom e favoritos"), ("scroll", "Rolar a página"),
        ("read_page", "Ler o texto da aba atual"), ("read_screen", "Capturar e ler a janela aberta"),
        ("engines", "Listar os buscadores configurados"),
        ("stay", "Manter o navegador visível após executar"), ("focus", "Trazer a janela do navegador para frente"))),
}


# Aparecem entre as habilidades usadas, mas o modelo não as chama: a memória pesquisável (memory/recall.py)
# acompanha a pergunta sozinha
SHOWN: Dict[str, Info] = {
    "memoria": Info("Memória", "view-history", "Conversa", ""),
}


def info(skill: str) -> Info:
    """Apresentação de uma habilidade; as que não estão no catálogo aparecem pelo próprio nome."""
    return CATALOG.get(skill) or SHOWN.get(skill) or Info(skill, "preferences-plugin", "Outras", "")


def action_label(skill: str, action: str) -> str:
    """O que uma ação faz, como o usuário a vê ("Resumir o dia"); vazio se ela não estiver no catálogo."""
    return next((label for names, label in info(skill).actions if action and action in names.split()), "")


def _saved() -> Dict[str, Any]:
    saved = settings.load().get("skills")
    return saved if isinstance(saved, dict) else {}


def _known(value: Any) -> str:
    return value if value in LEVELS else FREE


def _key(skill: str, action: str) -> str:
    """Chave de uma ação: o primeiro dos sinônimos. Vazia se a ação não estiver no catálogo."""
    names = next((names.split() for names, _ in info(skill).actions if action in names.split()), [])
    return f"{skill}.{names[0]}" if names else ""


def level(skill: str, action: str = "") -> str:
    """
    Permissão em vigor: a mais restritiva entre a da habilidade e a da ação.
    Uma ação ausente ou desconhecida (um apelido, por exemplo) recebe a mais restritiva entre todas as da habilidade,
    para não servir de atalho.
    """
    saved = _saved()
    key = _key(skill, action)
    keys = [key] if key else [k for k in saved if k.startswith(f"{skill}.")]
    return max((_known(saved.get(k)) for k in [skill, *keys]), key=_ORDER.index)


def chosen(skill: str) -> str:
    """A permissão que o usuário escolheu para a habilidade; vazio se ele nunca escolheu."""
    value = _saved().get(skill)
    return value if value in LEVELS else ""


def own_level(skill: str, action: str = "") -> str:
    """Permissão escolhida para a habilidade ou para a ação, sem combinar as duas."""
    return _known(_saved().get(_key(skill, action) if action else skill))


def set_level(skill: str, action: str, value: str) -> None:
    """
    Salva a permissão de uma habilidade ou, se 'action' não for vazia, de uma ação dela.

    Raises:
        ValueError: A ação ou a permissão não existe.
    """
    key = _key(skill, action) if action else skill
    if not key or value not in LEVELS:
        raise ValueError(f"'{action or value}' não existe.")
    saved = {**_saved(), key: value}
    settings.save(skills={k: v for k, v in saved.items() if v != FREE})


def allowed_actions(skill: str, actions: List[str]) -> List[str]:
    """Ações que não estão desligadas."""
    return [action for action in actions if level(skill, action) != OFF]


def summary(skill: str) -> str:
    """Permissão da habilidade em poucas palavras, contando as ações restritas."""
    own = own_level(skill)
    if own != FREE:
        return own
    limited = sum(own_level(skill, names.split()[0]) != FREE for names, _ in info(skill).actions)
    return f"livre, {limited} com restrição" if limited else FREE
