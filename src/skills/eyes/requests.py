"""
Pedidos aos olhos do Kepler, atendidos sem o modelo de IA.

Com os olhos desligados, um pedido para ver não falha: o Kepler pergunta se pode ligar a câmera, e um "sim"
logo depois liga e atende o pedido.
"""

import re
import time
from typing import Callable, Optional, Tuple

from actions.intent_router import fold
from eyes.manager import eyes

Run = Callable[..., str]
CONFIRM_SECONDS = 60.0

# Pedido à espera do "sim" para ligar a câmera: a ação, até quando vale a resposta e a pergunta (em 'ask')
_pending: Optional[Tuple[str, float, str]] = None

# Palavras em volta do pedido que não mudam o que se quer ("Kepler, eu preciso que você veja isso aqui agora")
_PREFIX = re.compile(
    r"^(?:(?:ei |oi |ola )?kepler,? |por favor,? |(?:eu )?(?:preciso|quero) que (?:voce |vc )?"
    r"|(?:voce |vc )?(?:pode|poderia|consegue|conseguiria|deve|deveria|precisa|tem que|tem de|vai) "
    r"|(?:use|usa|usar|usando|utilize|liga|ligue) (?:a |as |o |os )?(?:sua |seus |suas |seu )?(?:habilidades? |funcao |ferramenta |recurso )?(?:de |dos |da |do )?"
    r"(?:olhos|camera|visao|eyes|kepler eyes)(?: e | para | pra |$)"
    r"|com (?:os )?(?:seus )?olhos,? |(?:agora|entao|e),? )+"
)
_SUFFIX = re.compile(r"(?:,? (?:aqui|agora|ai|para ti|para voce|pra voce|pra ti|pra mim|para mim|na camera|para a camera|pra camera|para camera"
                     r"|a camera|na frente da camera|na minha mao|nos seus olhos|por favor|kepler|rapidinho))+$")

_YOU = r"(?:voce |vc |tu )?"
_LOOK_VERB = r"(?:veja|vejo|ve|ver|olhe|olha|olhar|observe|repare|me diga|diga|me fala|fala|identifique|identifica)"
# O que a pessoa mostra à câmera: o detector conhece só 80 tipos de objeto, então vai para o modelo visual
_SHOWING = r"(?:o que|que|oque) (?:eu )?(?:estou|to|tou|esta|ta) (?:te |lhe )?(?:mostrando|exibindo|segurando|apontando|apresentando)"
_IDENTIFY = re.compile(
    rf"(?:{_LOOK_VERB} )?{_SHOWING}|(?:o que|que) (?:e|eh|seria) (?:isso|isto|esse|essa|este|esta)(?: (?:objeto|coisa))? que {_SHOWING.split(' ', 2)[2]}|(?:{_LOOK_VERB} )?(?:o que|que) (?:objeto|coisa) (?:e|eh) (?:essa|esse|este|esta|isso|isto)"
)
_IDENTIFY_WHEN_ON = re.compile(rf"(?:{_LOOK_VERB} )?(?:isso|isto)|o que (?:e|eh|seria|sera) (?:isso|isto|essa coisa|esse objeto|este objeto)")
_LOOK = re.compile(
    rf"(?:{_LOOK_VERB} )?(?:o que|que) {_YOU}(?:esta|ta|consegue) (?:vendo|enxergando|ver|enxergar)"
    rf"|(?:{_LOOK_VERB} )?(?:o que|que) {_YOU}(?:ve|enxerga)"
    r"|(?:o que|que) (?:tem|ha|aparece) na (?:minha )?(?:frente|camera)(?: da camera)?"
    rf"|{_LOOK_VERB} (?:o que|que) (?:tem|ha)(?: ai| ali| na (?:minha )?frente| na camera)?|(?:o que|que) (?:tem|ha) (?:ai|ali)"
    rf"|{_YOU}(?:esta|ta) me vendo|(?:olhe|olha|de uma olhada) (?:ao redor|em volta|pela camera|na camera)"
)
_DESCRIBE = re.compile(
    rf"(?:descrev[ae]|descricao d[oa])(?: para mim| pra mim)? (?:o que {_YOU}(?:esta |ta )?(?:vendo|ve|enxerga)|a cena|o ambiente|o lugar"
    r"|o que (?:tem|ha) na (?:minha )?frente|o que aparece na camera)"
)
# Só com os olhos ligados: desligados, são perguntas comuns ("descreva" sozinho é ambíguo)
_DESCRIBE_WHEN_ON = re.compile(
    r"(?:como|o que) (?:eu )?(?:estou|to) vestid[oa]|(?:o que|que roupa) (?:eu )?(?:estou|to) vestindo"
    r"|descrev[ae](?: para mim| pra mim)?(?: (?:isso|isto|a imagem|a foto|a cena|tudo))?"
)
# Ação: o que a pessoa está fazendo. "essa pessoa" funciona desligado (oferece ligar); "eu" só faz sentido ligado.
_ACTIVITY_PERSON = re.compile(r"(?:o que|que) (?:essa|esta|a|aquela) pessoa(?: (?:nos seus olhos|na camera|na minha frente|ai))? (?:esta|ta) fazendo")
_ACTIVITY_SELF = re.compile(r"(?:o que|que) (?:eu )?(?:estou|to|tou) fazendo")
# Ensinar: "guarde isto como X", "isto é minha X". Esquecer e listar o que foi ensinado.
_SHOW = r"(?:isto|isso|este objeto|esta coisa|este item)"
_LEARN = re.compile(
    r"(?:guarde|guarda|salve|salva|memorize|memoriza|aprenda|aprende|registre|registra|lembre|lembra)"
    rf"(?:-se)?(?: {_SHOW}| disto| disso)? (?:como|sendo) (?P<label>.+)"
    rf"|{_SHOW} (?:e|eh) (?P<label2>(?:o |a |os |as |um |uma |meu |minha |meus |minhas |o meu |a minha )\S.*)"
)
_FORGET = re.compile(
    r"(?:esqueca|esquece|apague|apaga|remova|remove|delete|deleta|esquecer|apagar) "
    r"(?:o objeto |o item |a |o )?(?P<label>.+)"
)
_FORGET_ALL = frozenset({"tudo", "todos", "todas", "tudo o que aprendeu", "tudo que aprendeu", "o que aprendeu",
                         "os objetos", "todos os objetos"})
_LEARNED = re.compile(
    r"(?:o que|quais)(?: objetos| coisas)? (?:voce |vc )?(?:(?:aprendeu|aprendi)(?: a reconhecer)?|sabe reconhecer)"
    r"|(?:o que|quais objetos) (?:eu )?(?:te |lhe )?ensinei(?: a reconhecer)?"
    r"|(?:liste|lista|mostre|mostra) os objetos (?:que )?(?:eu )?(?:te )?ensinei"
    r"|o que (?:eu )?(?:te )?ensinei(?: a reconhecer)?"
)
_READ = re.compile(r"(?:le|leia|ler)(?: para mim| pra mim)? (?:o que (?:eu )?(?:estou|to) (?:mostrando|exibindo)|o que (?:esta|ta) na camera|o texto na camera)")
_READ_WHEN_ON = re.compile(r"(?:le|leia)(?: para mim| pra mim)? (?:isso|isto|esse texto|este texto|esse papel|o papel|o que esta escrito)")
# Perguntas sobre a aparência de quem está diante da câmera: vão com a pergunta exata ao modelo visual
_BODY = (r"(?:cabelo|cabelos|barba|bigode|olhos|oculos|camisa|camiseta|blusa|roupa|casaco|moletom|blusao|rosto|pele"
         r"|bone|chapeu|fone|fones|headset|brinco|brincos|colar|tatuagem|sobrancelha|sobrancelhas)")
_ASK = re.compile(
    rf"(?:qual|quais|de que) (?:e |eh |sao )?(?:a )?cor (?:e |eh )?(?:do|da|dos|das) (?:meu|minha|meus|minhas) {_BODY}"
    rf"|(?:qual|quais|de que) (?:e |eh |sao )?(?:a )?cor (?:do|da|dos|das) {_BODY} (?:da|dessa|desta|daquela) pessoa(?: .*)?"
    rf"|como (?:e|eh|esta|ta|sao|estao) (?:o |a |os |as )?(?:meu|minha|meus|minhas) (?:{_BODY}|cara|aparencia|visual)"
    rf"|(?:eu )?(?:estou|to|tou) (?:de|usando|com|vestindo) (?:um |uma )?{_BODY}"
    r"|(?:eu )?(?:estou|to|tou) (?:acenando|sorrindo|piscando|apontando|fazendo joia|com a mao levantada)"
    r"|(?:que|qual) gesto (?:eu )?(?:estou|to|tou) fazendo|quantos dedos (?:eu )?(?:estou|to|tou) mostrando"
    r"|como (?:voce |vc )?me (?:ve|enxerga|descreveria)|me descreva|descreva-me|(?:como|o que) (?:voce |vc )?(?:acha|ve) (?:de mim|dessa pessoa|desta pessoa|da minha aparencia|do meu visual)"
    r"|descrev[ae](?: para mim| pra mim)? (?:essa|esta|a|aquela|esse|este|aquele) pessoa(?: .*)?"
)
# Com os olhos ligados, perguntas vagas também são sobre a imagem
_ASK_WHEN_ON = re.compile(r"como (?:eu )?(?:estou|to|tou|pareco)|(?:o que|que) (?:voce |vc )?acha (?:dessa|desta|da) pessoa|quem (?:e|eh) essa pessoa")
_PHOTO = re.compile(r"(?:tirar|tire|tira|bater|bata|bate|fazer|faca|faz) (?:uma )?(?:foto|selfie)(?: minha| de mim)?(?: pela camera| com a camera| na camera)?"
                    r"|(?:uma )?(?:foto|selfie) (?:minha|de mim)")
_PORTRAIT = re.compile(
    r"(?:me descreva e |me descreve e |descreva-me e )?(?:gere|gera|crie|cria|faca|faz|desenhe|desenha|gerar|criar|fazer|desenhar)"
    r" (?:uma )?(?:imagem|ilustracao|desenho|retrato|foto) (?:de como (?:voce |vc )?me (?:ve|enxerga|esta vendo|imagina)|minha|de mim)"
    r"(?: pelo que (?:voce |vc )?(?:ve|esta vendo))?"
)
# "Essa pessoa sou eu", logo depois de os olhos verem alguém
_ITS_ME = re.compile(r"(?:(?:essa|esta|esse|a) (?:pessoa|ai) (?:sou|e) eu|(?:sou|e|eh) eu|quem (?:voce |vc )?(?:esta|ta) vendo sou eu)(?: mesmo| mesma)?")
_YES = re.compile(r"(?:sim|pode|pode sim|pode ligar|liga|ligue|ligar|claro|ok|beleza|quero|por favor|isso|vai|manda ver|bora)(?: (?:sim|pode|ligar|liga|ligue|por favor|kepler|a camera|os olhos))*")
_NO = re.compile(r"(?:nao|nem|deixa|esquece|cancela|agora nao)(?: .*)?")


def _spoken_label(spoken: str, match: "re.Match[str]", group: str) -> str:
    """O rótulo falado (com acento), sem enfeites no fim. spoken e o texto casado têm as mesmas posições (fold as preserva)."""
    start, end = match.span(group)
    piece = spoken[start:end]
    cut = _SUFFIX.search(fold(piece))
    if cut:
        piece = piece[:cut.start()]
    return " ".join(piece.split()).strip(" ,.;!?\"'")


def _should_forget(raw: str, label: str) -> bool:
    """'esqueça X' só é dos olhos quando X é claramente um objeto ensinado (não sequestra um 'esquece isso' qualquer)."""
    folded_label = fold(label)
    if folded_label in _FORGET_ALL:
        return True
    if "objeto" in raw or "aprend" in raw or "ensin" in raw:
        return True
    from eyes.open_vocab import Taught

    return any(fold(name) == folded_label for name in Taught().labels)


def _core(text: str) -> str:
    """O pedido sem as palavras de enfeite em volta."""
    folded = fold(" ".join(text.split()).rstrip(" .!?"))
    previous = None
    while previous != folded:
        previous = folded
        folded = _SUFFIX.sub("", _PREFIX.sub("", folded)).strip(" ,")
    return folded


def offer(action: str, question: str = "") -> str:
    """Os olhos estão desligados: pergunta se pode ligar e guarda o pedido para o "sim"."""
    global _pending
    error = eyes.summary().get("error")
    _pending = (action, time.monotonic() + CONFIRM_SECONDS, question)
    reason = f" Da última vez: {error}" if error else ""
    return f"Os olhos estão desligados.{reason} Quer que eu ligue a câmera para ver?"


def take_pending() -> Optional[Tuple[str, str]]:
    """Devolve (ação, pergunta) do pedido que esperava o "sim" para ligar a câmera, e o consome.
    Serve para quando os olhos são ligados por outro caminho (comando ou interface): o pedido é
    atendido na hora, sem precisar repetir. Vale só por CONFIRM_SECONDS; depois disso, None."""
    global _pending
    waiting, _pending = _pending, None
    if not waiting or time.monotonic() > waiting[1]:
        return None
    return waiting[0], waiting[2]


def _answer_offer(folded: str, run: Run) -> Optional[str]:
    global _pending
    waiting, _pending = _pending, None
    if not waiting or time.monotonic() > waiting[1]:
        return None
    folded = " ".join(re.sub(r"[,;!.]", " ", folded).split())
    if _YES.fullmatch(folded):
        extra = {"question": waiting[2]} if waiting[2] else {}
        return run("eyes", action=waiting[0], **extra) if eyes.on else run("eyes", action="start", then=waiting[0], **extra)
    if _NO.fullmatch(folded):
        return "Tudo bem." if eyes.on else "Tudo bem, a câmera continua desligada."
    return None


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for para os olhos."""
    spoken = " ".join(text.split()).rstrip(" .!?")
    raw = fold(spoken)
    folded = _core(text)
    # "Use os olhos", sem mais nada: o pedido é para olhar
    if not folded and re.search(r"\b(?:olhos|eyes|camera|visao)\b", raw):
        return run("eyes", action="look")
    answer = _answer_offer(folded, run)
    if answer:
        return answer
    # Ensinar, listar e esquecer objetos que o usuário mostra à câmera
    learn = _LEARN.search(raw)
    if learn:
        label = _spoken_label(spoken, learn, "label" if learn.group("label") else "label2")
        if label:
            return run("eyes", action="learn", label=label)
    if _LEARNED.fullmatch(folded):
        return run("eyes", action="learned")
    forget = _FORGET.search(raw)
    if forget:
        label = _spoken_label(spoken, forget, "label")
        if label and _should_forget(raw, label):
            return run("eyes", action="forget", label=label)
    if eyes.on and _ITS_ME.fullmatch(folded) and "pessoa" in (eyes.summary().get("sentence") or ""):
        global _pending
        eyes.touch()
        _pending = ("identify", time.monotonic() + CONFIRM_SECONDS, "")
        return ("Oi! Então é você que estou vendo. Eu só sei que há uma pessoa diante da câmera: não reconheço rostos nem guardo "
                "imagens. Quer que eu diga o que você está segurando?")
    # "Sim, o que estou fazendo agora?": o "sim" (já não é a resposta a uma oferta) não muda o pedido
    folded = re.sub(r"^(?:sim|nao|certo|ok|beleza),? ", "", folded)
    if _PORTRAIT.fullmatch(folded):
        return run("eyes", action="portrait")
    if _PHOTO.fullmatch(folded):
        return run("eyes", action="photo")
    if _ASK.fullmatch(folded) or (eyes.on and _ASK_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="ask", question=spoken)
    if _ACTIVITY_PERSON.fullmatch(folded) or (eyes.on and _ACTIVITY_SELF.fullmatch(folded)):
        return run("eyes", action="activity")
    if _DESCRIBE.fullmatch(folded) or (eyes.on and _DESCRIBE_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="describe")
    if _READ.fullmatch(folded) or (eyes.on and _READ_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="read")
    if _IDENTIFY.fullmatch(folded) or (eyes.on and _IDENTIFY_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="identify")
    if _LOOK.fullmatch(folded):
        return run("eyes", action="look")
    return None
