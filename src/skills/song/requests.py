"""Pedidos para reconhecer música, atendidos sem o modelo de IA."""

import re
from typing import Callable, Optional

from actions.intent_router import fold

Run = Callable[..., str]

_SONG = r"(?:musica|cancao|som|faixa)"
_THIS = r"(?:essa|esta|esse|este|essa ai|esse ai|que (?:esta|ta) tocando(?: (?:agora|no pc|aqui))?|tocando(?: agora)?)"
_ASK = re.compile(
    rf"(?:kepler,? )?(?:(?:que|qual|qual e a|qual e o nome d[ae]|como (?:se )?chama) {_SONG} (?:e )?{_THIS}"
    rf"|(?:que|qual) {_SONG} (?:e|eh) (?:essa|esta|esse|este)(?: ai| que (?:esta|ta) tocando(?: agora)?)?"
    rf"|(?:reconhec[ae]|identifi(?:ca|que|car)|descubr[ae]|descobr[ei]|escut[ae]|ouc[ao]|ouve|ouvir)(?: para mim| pra mim)?(?: (?:essa|esta|esse|este|a|o|qual e a|que))? {_SONG}(?: (?:que (?:esta|ta) tocando|tocando|ai|agora|no pc))?"
    rf"|(?:qual (?:e )?o nome|como (?:se )?chama|como e o nome) d?(?:essa|esta|esse|este|a|o) {_SONG}(?: (?:que (?:esta|ta) tocando|tocando|ai|agora|no pc))?"
    rf"|quem canta (?:essa|esta|esse|este)(?: {_SONG})?"
    rf"|que {_SONG} (?:e|eh) (?:essa|esta|esse|este) que (?:esta|ta) tocando"
    rf"|qual {_SONG} (?:esta|ta) tocando(?: agora| no pc)?"
    rf"|shazam(?: (?:nessa|nesta|esse|este|a|o) {_SONG})?"
    rf"|o que(?: e| eh)?(?: que)? (?:esta|ta) tocando(?: agora| no pc| aqui)?)"
)


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for para reconhecer música."""
    folded = fold(" ".join(text.split()).rstrip(" .!?"))
    if _ASK.fullmatch(folded):
        return run("song", action="recognize")
    return None
