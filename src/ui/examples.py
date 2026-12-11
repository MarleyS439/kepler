"""
Exemplos do que o Kepler faz: as sugestões aleatórias da tela inicial, a lista completa ("O que posso pedir"),
o /exemplos do terminal e o Tab da barra de digitação.

Cada exemplo diz qual habilidade deve responder; tests/test_exemplos.py confere que o roteador chega nela, e
`main.py --exemplos` confere com o modelo de verdade (ferramentas simuladas). Texto que termina em espaço é completado
pela pessoa: vai para a caixa de digitar em vez de ser enviado.
"""

from typing import Dict, List, NamedTuple, Tuple

# O que um exemplo precisa para funcionar
ONLINE, KTASKS, NEXTCLOUD, CAMERA = "online", "ktasks", "nextcloud", "camera"


class Example(NamedTuple):
    text: str
    group: str
    icon: str
    # Habilidades que podem responder; vazio: o próprio modelo responde, sem ferramenta
    skills: Tuple[str, ...] = ()
    needs: Tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """Pode ser enviado como está (não pede para a pessoa completar)."""
        return not self.text.endswith(" ")


DAY, INFO, PLACES, PC, FILES, MEDIA, CREATE, TALK = (
    "Seu dia", "Informação", "Lugares", "Computador", "Arquivos", "Mídia", "Criar", "Conversa")

EXAMPLES: Tuple[Example, ...] = (
    # Seu dia
    Example("como está meu dia?", DAY, "view-calendar-day", ("ktasks",), (KTASKS,)),
    Example("o que tenho na rotina amanhã?", DAY, "view-calendar-week", ("ktasks",), (KTASKS,)),
    Example("quais tarefas estão pendentes?", DAY, "view-task", ("ktasks", "nextcloud")),
    Example("crie a tarefa pagar o boleto amanhã às 9h", DAY, "view-task-add", ("ktasks", "nextcloud")),
    Example("o que tenho na agenda hoje?", DAY, "view-calendar-day", ("nextcloud", "ktasks")),
    Example("coloque um timer de 25 minutos", DAY, "chronometer", ("timer",)),
    Example("me lembre de beber água em 30 minutos", DAY, "appointment-new", ("timer",)),
    Example("quanto falta no timer?", DAY, "chronometer", ("timer",)),
    # Respondida na hora, sem ferramenta
    Example("que horas são?", DAY, "clock"),
    Example("anote que a reunião com o Pedro é às 15h", DAY, "note", ("memory",)),
    Example("quais são minhas notas?", DAY, "note", ("memory",)),
    # Informação
    Example("como está o tempo agora?", INFO, "weather-few-clouds", ("weather",), (ONLINE,)),
    Example("vai chover amanhã?", INFO, "weather-showers", ("weather",), (ONLINE,)),
    Example("como está o tempo em Curitiba?", INFO, "weather-clouds", ("weather",), (ONLINE,)),
    Example("quais são as últimas notícias?", INFO, "news-subscribe", ("news",), (ONLINE,)),
    Example("notícias sobre tecnologia", INFO, "news-subscribe", ("news",), (ONLINE,)),
    Example("pesquise o preço da RTX 5060", INFO, "internet-web-browser", ("browser",), (ONLINE,)),
    Example("pesquise sobre ", INFO, "internet-web-browser", ("browser",), (ONLINE,)),
    Example("quanto é 15% de 320?", INFO, "accessories-calculator"),
    Example("converta 5 milhas para quilômetros", INFO, "accessories-calculator"),
    Example("que música está tocando?", INFO, "audio-x-generic", ("song", "media"), (ONLINE,)),
    # Lugares
    Example("onde estou?", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("academias perto de mim", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("farmácias abertas por perto", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("restaurantes perto de mim", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("postos de gasolina por perto", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("supermercados perto de mim", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("como chegar na Avenida Paulista?", PLACES, "route", ("maps",), (ONLINE,)),
    Example("como chegar em ", PLACES, "route", ("maps",), (ONLINE,)),
    # Computador
    Example("como está o computador?", PC, "utilities-system-monitor", ("terminal",)),
    Example("quais processos consomem mais memória?", PC, "utilities-system-monitor", ("terminal",)),
    Example("quanto espaço livre tenho no disco?", PC, "drive-harddisk", ("terminal",)),
    Example("qual é o meu IP?", PC, "network-wired", ("network",)),
    Example("como está o Wi-Fi?", PC, "network-wireless", ("network",)),
    Example("quais portas estão abertas?", PC, "network-connect", ("ports",)),
    Example("quais containers estão rodando?", PC, "docker", ("docker",)),
    Example("quais monitores estão conectados?", PC, "video-display", ("desktop",)),
    Example("o que tem na minha tela?", PC, "video-display", ("desktop", "vision")),
    Example("tire um print da tela", PC, "camera-photo", ("desktop",)),
    Example("abra o Firefox", PC, "applications-internet", ("application",)),
    Example("feche o Spotify", PC, "window-close", ("application",)),
    Example("o que está copiado?", PC, "edit-paste", ("clipboard",)),
    # Arquivos
    Example("o que tem na pasta Downloads?", FILES, "folder-download", ("filesystem",)),
    Example("procure arquivos PDF em Documentos", FILES, "edit-find", ("filesystem",)),
    Example("resuma o arquivo ", FILES, "x-office-document", ("document",)),
    Example("leia o PDF ", FILES, "application-pdf", ("document",)),
    Example("estude a pasta ", FILES, "bookmarks", ("knowledge",)),
    Example("o que você estudou?", FILES, "bookmarks", ("knowledge",)),
    Example("crie um script Python que renomeia fotos pela data", FILES, "text-x-python", ("filesystem",)),
    # Mídia
    Example("aumente o volume", MEDIA, "audio-volume-high", ("terminal", "media")),
    Example("deixe o volume em 30%", MEDIA, "audio-volume-medium", ("terminal", "media")),
    Example("pause a música", MEDIA, "media-playback-pause", ("media",)),
    Example("próxima música", MEDIA, "media-skip-forward", ("media",)),
    Example("o que está tocando?", MEDIA, "media-playback-start", ("media",)),
    Example("o que você está vendo?", MEDIA, "camera-web", ("eyes",), (CAMERA,)),
    Example("leia o texto que estou mostrando", MEDIA, "camera-web", ("eyes",), (CAMERA,)),
    # Criar
    Example("crie uma imagem de um gato astronauta", CREATE, "viewimage", ("image",), (ONLINE,)),
    Example("gere uma imagem de uma cidade futurista à noite", CREATE, "viewimage", ("image",), (ONLINE,)),
    Example("escreva um e-mail pedindo reunião na segunda", CREATE, "mail-message-new"),
    Example("me dê 5 ideias de nome para uma cafeteria", CREATE, "draw-brush"),
    Example("traduza para o inglês: bom dia, tudo bem?", CREATE, "languages"),
    # Conversa
    Example("explique o que é uma API REST", TALK, "help-about"),
    Example("qual a diferença entre RAM e SSD?", TALK, "help-about"),
    Example("para que serve o comando chmod?", TALK, "utilities-terminal"),
    Example("me ajude a montar um treino de 3 dias por semana", TALK, "user-available"),
    Example("monte uma lista de compras para a semana", TALK, "view-list-details"),
    Example("explique ", TALK, "help-about"),
    # ---- Mais ideias de uso
    # Seu dia
    Example("o que tenho para fazer hoje?", DAY, "view-task", ("ktasks", "nextcloud")),
    Example("marque o dentista na sexta às 10h", DAY, "view-calendar-day", ("nextcloud", "ktasks")),
    Example("pause o timer", DAY, "media-playback-pause", ("timer",)),
    # Informação
    Example("vai fazer frio hoje?", INFO, "weather-few-clouds", ("weather",), (ONLINE,)),
    Example("qual a previsão para o fim de semana?", INFO, "weather-showers-scattered", ("weather",), (ONLINE,)),
    Example("resuma as notícias de hoje", INFO, "news-subscribe", ("news",), (ONLINE,)),
    Example("quanto é 3 elevado a 12?", INFO, "accessories-calculator"),
    # Lugares
    Example("cafés perto de mim", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("hospitais por perto", PLACES, "mark-location", ("maps",), (ONLINE,)),
    Example("padarias abertas agora", PLACES, "mark-location", ("maps",), (ONLINE,)),
    # Computador
    Example("qual a temperatura da CPU?", PC, "utilities-system-monitor", ("terminal",)),
    Example("quanta memória está livre?", PC, "utilities-system-monitor", ("terminal",)),
    Example("abra o gerenciador de arquivos", PC, "system-file-manager", ("application",)),
    # Arquivos
    Example("encontre o arquivo do contrato", FILES, "edit-find", ("filesystem",)),
    Example("quantos arquivos tem na pasta Imagens?", FILES, "folder-image", ("filesystem",)),
    # Mídia
    Example("diminua o volume", MEDIA, "audio-volume-low", ("terminal", "media")),
    Example("deixe no mudo", MEDIA, "audio-volume-muted", ("terminal", "media")),
    Example("música anterior", MEDIA, "media-skip-backward", ("media",)),
    # Criar
    Example("crie uma imagem de uma praia ao pôr do sol", CREATE, "viewimage", ("image",), (ONLINE,)),
    Example("escreva uma mensagem de aniversário para a minha mãe", CREATE, "mail-message-new"),
    Example("faça um poema curto sobre o mar", CREATE, "draw-brush"),
    Example("corrija a gramática deste texto: ", CREATE, "tools-check-spelling"),
    Example("traduza para o espanhol: ", CREATE, "languages"),
    # Conversa
    Example("explique o que é machine learning", TALK, "help-about"),
    Example("o que é um buraco negro?", TALK, "help-about"),
    Example("me dê dicas para dormir melhor", TALK, "user-available"),
    Example("sugira um filme para a noite", TALK, "view-media-video"),
)

GROUP_ICONS: Dict[str, str] = {
    DAY: "view-calendar-day", INFO: "documentinfo", PLACES: "mark-location", PC: "computer", FILES: "folder",
    MEDIA: "media-playback-start", CREATE: "draw-brush", TALK: "dialog-messages",
}


def available(example: Example, ready: Dict[str, bool]) -> bool:
    """Se o que o exemplo precisa está disponível agora ('ready': online, ktasks, nextcloud, camera)."""
    return all(ready.get(need, False) for need in example.needs)


def as_list(ready: Dict[str, bool]) -> List[Dict[str, object]]:
    """Para a janela: todos os exemplos, marcando os que não funcionam agora (sem internet, KTasks desligado...)."""
    return [{"text": e.text, "group": e.group, "icon": e.icon, "complete": e.complete, "ready": available(e, ready)}
            for e in EXAMPLES]
