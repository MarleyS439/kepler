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
    r"^(?:(?:ei |oi |ola )?kepler,? |por favor,? |(?:eu )?(?:preciso|quero) que (?:voce |vc )?|(?:voce |vc )?(?:pode|poderia|consegue|conseguiria) "
    r"|(?:use|usa|usando) (?:a |as )?(?:sua |seus |suas )?(?:habilidades? |funcao |ferramenta )?(?:de |dos |da )?(?:olhos|camera|visao|eyes) (?:e |para |pra )?"
    r"|com (?:os )?(?:seus )?olhos,? |(?:agora|entao|e),? )+"
)
_SUFFIX = re.compile(r"(?:,? (?:aqui|agora|ai|para ti|para voce|pra voce|pra ti|pra mim|para mim|na camera|na minha mao|por favor|kepler|rapidinho))+$")

_YOU = r"(?:voce |vc |tu )?"
_LOOK_VERB = r"(?:veja|vejo|ve|ver|olhe|olha|olhar|observe|repare|me diga|diga|me fala|fala|identifique|identifica)"
# O que a pessoa mostra à câmera: o detector conhece só 80 tipos de objeto, então vai para o modelo visual
_SHOWING = r"(?:o que|que|oque) (?:eu )?(?:estou|to|tou|esta|ta) (?:te |lhe )?(?:mostrando|exibindo|segurando|apontando|apresentando)"
_IDENTIFY = re.compile(
    rf"(?:{_LOOK_VERB} )?{_SHOWING}|(?:{_LOOK_VERB} )?(?:o que|que) (?:objeto|coisa) (?:e|eh) (?:essa|esse|este|esta|isso|isto)"
)
_IDENTIFY_WHEN_ON = re.compile(rf"(?:{_LOOK_VERB} )?(?:isso|isto)|o que (?:e|eh|seria|sera) (?:isso|isto|essa coisa|esse objeto|este objeto)")
_LOOK = re.compile(
    rf"(?:{_LOOK_VERB} )?(?:o que|que) {_YOU}(?:esta|ta|consegue) (?:vendo|enxergando|ver|enxergar)"
    rf"|(?:{_LOOK_VERB} )?(?:o que|que) {_YOU}(?:ve|enxerga)"
    r"|(?:o que|que) (?:tem|ha|aparece) na (?:minha )?(?:frente|camera)(?: da camera)?"
    rf"|{_YOU}(?:esta|ta) me vendo|(?:olhe|olha|de uma olhada) (?:ao redor|em volta|pela camera|na camera)"
)
_DESCRIBE = re.compile(
    rf"(?:descrev[ae]|descricao d[oa])(?: para mim| pra mim)? (?:o que {_YOU}(?:esta |ta )?(?:vendo|ve|enxerga)|a cena|o ambiente|o lugar"
    r"|o que (?:tem|ha) na (?:minha )?frente|o que aparece na camera)"
)
_READ = re.compile(r"(?:le|leia|ler)(?: para mim| pra mim)? (?:o que (?:eu )?(?:estou|to) (?:mostrando|exibindo)|o que (?:esta|ta) na camera|o texto na camera)")
_READ_WHEN_ON = re.compile(r"(?:le|leia)(?: para mim| pra mim)? (?:isso|isto|esse texto|este texto|esse papel|o papel|o que esta escrito)")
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
    if not waiting or time.monotonic() > waiting[1] or eyes.on:
        return None
    folded = " ".join(re.sub(r"[,;!.]", " ", folded).split())
    if _YES.fullmatch(folded):
        return run("eyes", action="start", then=waiting[0])
    if _NO.fullmatch(folded):
        return "Tudo bem, a câmera continua desligada."
    return None


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for para os olhos."""
    folded = _core(text)
    answer = _answer_offer(folded, run)
    if answer:
        return answer
    if _DESCRIBE.fullmatch(folded):
        return run("eyes", action="describe")
    if _READ.fullmatch(folded) or (eyes.on and _READ_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="read")
    if _IDENTIFY.fullmatch(folded) or (eyes.on and _IDENTIFY_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="identify")
    if _LOOK.fullmatch(folded):
        return run("eyes", action="look")
    return None
