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

# Pedido à espera do "sim" para ligar a câmera: a ação e até quando vale a resposta
_pending: Optional[Tuple[str, float]] = None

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
    r"(?:o que|que) (?:essa|esta|a|aquela) pessoa(?: (?:nos seus olhos|na camera|na minha frente|ai))? (?:esta|ta) fazendo"
    r"|"
    rf"(?:descrev[ae]|descricao d[oa])(?: para mim| pra mim)? (?:o que {_YOU}(?:esta |ta )?(?:vendo|ve|enxerga)|a cena|o ambiente|o lugar"
    r"|o que (?:tem|ha) na (?:minha )?frente|o que aparece na camera)"
)
# Só com os olhos ligados: desligados, são perguntas comuns
_DESCRIBE_WHEN_ON = re.compile(
    r"(?:o que|que) (?:eu )?(?:estou|to|tou) fazendo|(?:como|o que) (?:eu )?(?:estou|to) vestid[oa]|(?:o que|que roupa) (?:eu )?(?:estou|to) vestindo"
    r"|(?:o que|que) (?:essa|esta|a) pessoa (?:esta|ta) fazendo"
)
_READ = re.compile(r"(?:le|leia|ler)(?: para mim| pra mim)? (?:o que (?:eu )?(?:estou|to) (?:mostrando|exibindo)|o que (?:esta|ta) na camera|o texto na camera)")
_READ_WHEN_ON = re.compile(r"(?:le|leia)(?: para mim| pra mim)? (?:isso|isto|esse texto|este texto|esse papel|o papel|o que esta escrito)")
# "Essa pessoa sou eu", logo depois de os olhos verem alguém
_ITS_ME = re.compile(r"(?:(?:essa|esta|esse|a) (?:pessoa|ai) (?:sou|e) eu|(?:sou|e|eh) eu|quem (?:voce |vc )?(?:esta|ta) vendo sou eu)(?: mesmo| mesma)?")
_YES = re.compile(r"(?:sim|pode|pode sim|pode ligar|liga|ligue|ligar|claro|ok|beleza|quero|por favor|isso|vai|manda ver|bora)(?: (?:sim|pode|ligar|liga|ligue|por favor|kepler|a camera|os olhos))*")
_NO = re.compile(r"(?:nao|nem|deixa|esquece|cancela|agora nao)(?: .*)?")


def _core(text: str) -> str:
    """O pedido sem as palavras de enfeite em volta."""
    folded = fold(" ".join(text.split()).rstrip(" .!?"))
    previous = None
    while previous != folded:
        previous = folded
        folded = _SUFFIX.sub("", _PREFIX.sub("", folded)).strip(" ,")
    return folded


def offer(action: str) -> str:
    """Os olhos estão desligados: pergunta se pode ligar e guarda o pedido para o "sim"."""
    global _pending
    error = eyes.summary().get("error")
    _pending = (action, time.monotonic() + CONFIRM_SECONDS)
    reason = f" Da última vez: {error}" if error else ""
    return f"Os olhos estão desligados.{reason} Quer que eu ligue a câmera para ver?"


def _answer_offer(folded: str, run: Run) -> Optional[str]:
    global _pending
    waiting, _pending = _pending, None
    if not waiting or time.monotonic() > waiting[1]:
        return None
    folded = " ".join(re.sub(r"[,;!.]", " ", folded).split())
    if _YES.fullmatch(folded):
        return run("eyes", action=waiting[0]) if eyes.on else run("eyes", action="start", then=waiting[0])
    if _NO.fullmatch(folded):
        return "Tudo bem." if eyes.on else "Tudo bem, a câmera continua desligada."
    return None


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for para os olhos."""
    raw = fold(" ".join(text.split()).rstrip(" .!?"))
    folded = _core(text)
    # "Use os olhos", sem mais nada: o pedido é para olhar
    if not folded and re.search(r"\b(?:olhos|eyes|camera|visao)\b", raw):
        return run("eyes", action="look")
    answer = _answer_offer(folded, run)
    if answer:
        return answer
    if eyes.on and _ITS_ME.fullmatch(folded) and "pessoa" in (eyes.summary().get("sentence") or ""):
        global _pending
        eyes.touch()
        _pending = ("identify", time.monotonic() + CONFIRM_SECONDS)
        return ("Oi! Então é você que estou vendo. Eu só sei que há uma pessoa diante da câmera: não reconheço rostos nem guardo "
                "imagens. Quer que eu diga o que você está segurando?")
    if _DESCRIBE.fullmatch(folded) or (eyes.on and _DESCRIBE_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="describe")
    if _READ.fullmatch(folded) or (eyes.on and _READ_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="read")
    if _IDENTIFY.fullmatch(folded) or (eyes.on and _IDENTIFY_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="identify")
    if _LOOK.fullmatch(folded):
        return run("eyes", action="look")
    return None
