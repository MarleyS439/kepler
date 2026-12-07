"""Pedidos de imagem, atendidos sem o modelo de IA decidir a ferramenta."""

import re
from typing import Callable, Optional

from actions.intent_router import fold
from skills.image import skill

Run = Callable[..., str]

_MAKE = r"(?:gere|gera|gerar|crie|cria|criar|faca|faz|fazer|desenhe|desenha|desenhar|pinte|pinta|ilustre|ilustra|produza|monte|me (?:faz|faca|gera|gere|cria|crie|desenha|desenhe|da|de|mostra|mostre))"
_PICTURE = r"(?:imagem|imagens|foto|figura|ilustracao|desenho|arte|wallpaper|papel de parede|logo|logotipo|pintura|avatar|icone|poster|cartaz)"
_GENERATE = re.compile(
    rf"(?:kepler,? )?(?:(?:voce )?(?:pode|poderia|consegue) )?{_MAKE} (?:para mim |pra mim )?(?:uma? |umas? )?(?:nova |novo )?"
    rf"(?P<what>{_PICTURE} .{{3,}})"
    rf"|(?:kepler,? )?(?:desenhe|desenha|pinte|pinta|ilustre|ilustra) (?:para mim |pra mim )?(?P<what2>.{{3,}})"
)
_AGAIN = re.compile(r"(?:faz|faca|gera|gere|cria|crie|tenta|tente|quero)? ?(?:outra|outro|mais uma|de novo|novamente)(?: (?:imagem|versao|vez|opcao))?(?: (?:por favor|ai))?")
_CHANGE = re.compile(
    r"(?:agora |e agora |mas |so que )?(?:(?:em|no|com) estilo|estilo) (?P<style>.+)"
    r"|(?:agora|e agora|mas|so que) (?P<change>(?:em|com|sem|mais|menos|de|no|na|a noite|de dia|colorid|preto e branco).*)"
    # Verbos genéricos só valem com uma palavra da imagem: "mude o volume" não é com ela
    r"|(?=.*\b(?:imagem|fundo|ceu|cor|cores|luz|iluminacao|estilo|cenario|desenho|foto|personagem|roupa|cabelo|olhos)\b)"
    r"(?:mude|muda|troque|troca|deixe|deixa|coloque|coloca|adicione|adiciona|acrescente|acrescenta|tire|tira|remova|remove|ponha|poe) (?P<change2>.+)"
)


def handle(text: str, run: Run) -> Optional[str]:
    """Atende o pedido, ou devolve None se não for de imagem."""
    original = " ".join(text.split()).rstrip(" .!?")
    folded = fold(original)
    match = _GENERATE.fullmatch(folded)
    # "desenhe uma cadeira em 3D" é uma cena para o gráfico (o modelo monta), não uma imagem; "imagem 3D de..." continua aqui
    if match and match["what2"] and re.search(r"\b(?:3\s?d|tres dimensoes)\b", folded):
        return None
    if match:
        group = "what" if match["what"] else "what2"
        return run("image", action="generate", description=original[match.start(group):match.end(group)])
    if skill.recent():
        if _AGAIN.fullmatch(folded):
            return run("image", action="again")
        match = _CHANGE.fullmatch(folded)
        if match:
            group = next(name for name in ("style", "change", "change2") if match[name])
            change = original[match.start(group):match.end(group)]
            if group == "change2":
                change = original[match.start():]
            return run("image", action="change", description=f"estilo {change}" if group == "style" else change)
    return None
