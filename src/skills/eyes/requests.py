"""Pedidos aos olhos do Kepler, atendidos sem o modelo de IA."""

import re
from typing import Callable, Optional

from actions.intent_router import fold
from eyes.manager import eyes

Run = Callable[..., str]

_YOU = r"(?:voce |vc )?"
_LOOK = re.compile(
    rf"(?:kepler,? )?(?:o que|que) {_YOU}(?:esta|ta|consegue) (?:vendo|enxergando|ver)(?: agora| ai)?"
    rf"|(?:kepler,? )?(?:o que|que) {_YOU}(?:ve|enxerga)(?: agora| ai)?"
    r"|o que (?:tem|ha|aparece) na (?:minha )?frente(?: da camera)?|o que aparece na camera"
    rf"|{_YOU}(?:esta|ta) me vendo"
)
# Só com os olhos ligados: fora disso, "o que é isso?" é uma pergunta comum
_LOOK_WHEN_ON = re.compile(r"o que (?:e|tem) (?:isso|aqui)(?: na camera)?|o que eu (?:estou|to) segurando|o que eu (?:estou|to) mostrando")
_DESCRIBE = re.compile(
    rf"(?:descrev[ae]|descricao d[oa])(?: para mim| pra mim)? (?:o que {_YOU}(?:esta |ta )?(?:vendo|ve|enxerga)|a cena|o ambiente|o lugar"
    r"|o que (?:tem|ha) na (?:minha )?frente|o que aparece na camera)"
)
_READ = re.compile(r"(?:le|leia|ler)(?: para mim| pra mim)? (?:o que (?:eu )?(?:estou|to) mostrando|o que (?:esta|ta) na camera|o texto na camera)")
_READ_WHEN_ON = re.compile(r"(?:le|leia)(?: para mim| pra mim)? (?:isso|isto|esse texto|este texto|esse papel|o papel)(?: aqui)?")


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for para os olhos."""
    folded = fold(" ".join(text.split()).rstrip(" .!?"))
    if _DESCRIBE.fullmatch(folded):
        return run("eyes", action="describe")
    if _READ.fullmatch(folded) or (eyes.on and _READ_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="read")
    if _LOOK.fullmatch(folded) or (eyes.on and _LOOK_WHEN_ON.fullmatch(folded)):
        return run("eyes", action="look")
    return None
