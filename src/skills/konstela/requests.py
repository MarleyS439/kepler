"""
Atalhos determinísticos (Zero-LLM) para operar o Konstela por voz ou texto em milissegundos.

Só atuam quando o Kepler está conectado a uma janela do Konstela (current_host() is not None).
"""

import re
from typing import Callable, Optional, Tuple

from actions.intent_router import fold
from skills.konstela.skill import current_host

_Run = Callable[..., str]

_TAB_ACTIONS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"^(?:abr(?:a|e|ir)|cri(?:a|e|ar)|nova)\s+(?:uma\s+)?(?:nova\s+)?aba$"), "new"),
    (re.compile(r"^(?:fech(?:a|e|ar)|encerr(?:a|e|ar))\s+(?:esta\s+|essa\s+|a\s+)?aba(?:\s+atual)?$"), "close"),
    (re.compile(r"^(?:proxima|próxima)\s+aba$|^avanc(?:a|e|ar)\s+aba$|^ir\s+para\s+a?\s*proxima\s+aba$"), "next"),
    (re.compile(r"^aba\s+anterior$|^volt(?:a|e|ar)\s+(?:para\s+a?\s+)?aba\s+anterior$"), "prev"),
    (re.compile(r"^(?:recarreg(?:a|ue|ar)|atualiz(?:a|e|ar))\s+(?:a\s+|esta\s+|essa\s+)?pagina$|^recarregar$|^atualizar$"), "reload"),
    (re.compile(r"^volt(?:a|e|ar)\s+(?:a\s+|na\s+)?pagina$|^pagina\s+anterior$"), "back"),
    (re.compile(r"^avanc(?:a|e|ar)\s+(?:a\s+|na\s+)?pagina$|^proxima\s+pagina$"), "forward"),
    (re.compile(r"^par(?:a|e|ar)\s+(?:de\s+)?carregar(?:\s+a\s+pagina)?$"), "stop"),
    (re.compile(r"^(?:favorit(?:a|e|ar)|adicion(?:a|e|ar)\s+(?:aos|nos)\s+favoritos|salv(?:a|e|ar)\s+nos\s+favoritos)(?:\s+(?:esta|essa|a)\s+pagina)?$"), "bookmark"),
    (re.compile(r"^(?:entr(?:a|e|ar)\s+em\s+|sair\s+da\s+|altern(?:a|e|ar)\s+)?tela\s+cheia$"), "fullscreen"),
    (re.compile(r"^(?:aument(?:a|e|ar)|d[ae]\s+mais)\s+(?:o\s+)?zoom$|^zoom\s+(?:mais|\+)$"), "zoom_in"),
    (re.compile(r"^(?:diminu(?:a|i|ir)|reduz(?:a|ir))\s+(?:o\s+)?zoom$|^zoom\s+(?:menos|-)$"), "zoom_out"),
    (re.compile(r"^(?:reset(?:a|e|ar)|restaur(?:a|e|ar)|zer(?:a|e|ar))\s+(?:o\s+)?zoom$|^zoom\s+(?:normal|100%?)$"), "zoom_reset"),
    (re.compile(r"^(?:list(?:a|e|ar)|quais(?:\s+sao)?|mostr(?:a|e|ar))\s+(?:as\s+)?abas(?:\s+abertas)?$"), "list"),
    (re.compile(r"^(?:fech(?:a|e|ar)|remov(?:a|e|er))\s+(?:as\s+)?abas?\s+duplicadas?$"), "close_duplicates"),
    (re.compile(r"^(?:fech(?:a|e|ar)|sair\s+d[eo]|desativ(?:a|e|ar))\s+(?:o\s+)?(?:modo\s+)?(?:lado\s+a\s+lado|divisao|split)$"), "split_close"),
    (re.compile(r"^(?:troc(?:a|ue|ar)|invert(?:a|e|er))\s+(?:os\s+)?lados(?:\s+da\s+divisao)?$"), "split_swap"),
)

_SPLIT_HORIZONTAL_RE = re.compile(
    r"^(?:(?:abr(?:a|e|ir)|coloc(?:a|ue|ar)|bot(?:a|e|ar)|poe|ponha|ativ(?:a|e|ar)|entr(?:a|e|ar)\s+em|divid(?:a|e|ir)|deix(?:a|e|ar))\s+(?:as\s+abas\s+|a\s+tela\s+|em\s+|no\s+)?(?:modo\s+)?)?(?:lado\s+a\s+lado|split|tela\s+dividida)$"
)
_SPLIT_VERTICAL_RE = re.compile(
    r"^(?:(?:abr(?:a|e|ir)|coloc(?:a|ue|ar)|bot(?:a|e|ar)|poe|ponha|ativ(?:a|e|ar)|divid(?:a|e|ir)|deix(?:a|e|ar))\s+(?:as\s+abas\s+|a\s+tela\s+|em\s+|no\s+)?(?:modo\s+)?)?(?:empilhad[oa]|dividid[oa]\s+vertical|vertical)$"
)

_SCROLL_ACTIONS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"^(?:rol(?:a|e|ar)|des(?:ca|ce|cer))\s+(?:a\s+pagina\s+)?(?:para\s+|pra\s+)?baixo$"), "down"),
    (re.compile(r"^(?:rol(?:a|e|ar)|sub(?:a|e|ir))\s+(?:a\s+pagina\s+)?(?:para\s+|pra\s+)?cima$"), "up"),
    (re.compile(r"^(?:v[aá]|ir|volt(?:a|e|ar))\s+(?:para\s+|pro\s+|ao\s+)?(?:topo|inicio|comeco)(?:\s+da\s+pagina)?$"), "top"),
    (re.compile(r"^(?:v[aá]|ir)\s+(?:para\s+|pro\s+|ao\s+)?(?:fim|final|rodape)(?:\s+da\s+pagina)?$"), "bottom"),
)

_SWITCH_TAB_RE = re.compile(r"^(?:ir|trocar|mudar|vai|muda|abre?)\s+(?:para\s+)?(?:a\s+)?aba\s+(?P<target>.+)$")
_FIND_IN_PAGE_RE = re.compile(r"^(?:procur(?:a|e|ar)|ach(?:a|e|ar)|busc(?:a|ue|ar))\s+na\s+pagina\s+(?:por\s+)?(?P<q>.+)$")
_LIST_LINKS_RE = re.compile(r"^(?:list(?:a|e|ar)|quais(?:\s+sao)?|mostr(?:a|e|ar))\s+(?:os\s+)?links(?:\s+(?:da|na)\s+pagina)?$")
_INSPECT_RE = re.compile(r"^(?:inspecion(?:a|e|ar)|ver|list(?:a|e|ar)|mostr(?:a|e|ar))\s+(?:os\s+)?(?:elementos|botoes|campos)(?:\s+(?:da|na)\s+pagina)?$")
_ENGINES_RE = re.compile(r"^(?:quais(?:\s+sao)?|list(?:a|e|ar)|mostr(?:a|e|ar))\s+(?:os\s+)?(?:buscadores|motores(?:\s+de\s+(?:busca|pesquisa))?)(?:\s+do\s+konstela)?$")
_PLAY_MEDIA_RE = re.compile(
    r"^(?:"
    r"(?:toc(?:a|ue|ar)|reproduz(?:a|ir)?|ouv(?:ir|e)|escut(?:a|e|ar))\s+(?:pra\s+mim\s+|para\s+mim\s+)?"
    r"(?:(?:uma?\s+)?(?:musica|música|som|faixa|playlist|video|vídeo|clipe|podcast)(?:\s+(?:d[eao]|chamada|sobre|no\s+youtube))?\s*)?(?P<q1>.*?)(?:\s+no\s+youtube)?"
    r"|(?:coloc(?:a|ue|ar)|bot(?:a|e|ar)|ponha|poe|põe|abr(?:a|e|ir))\s+(?:pra\s+mim\s+|para\s+mim\s+)?"
    r"(?:uma?\s+)?(?:musica|música|som|faixa|playlist|video|vídeo|clipe|podcast)(?:\s+(?:(?:d[eao]|chamada|sobre)\s+)?(?P<q2>.+?))?(?:\s+no\s+youtube)?"
    r"|(?:coloc(?:a|ue|ar)|bot(?:a|e|ar)|ponha|poe|põe)\s+(?:pra\s+mim\s+|para\s+mim\s+)?(?P<q3>.+?)\s+no\s+youtube"
    r")$"
)
_COPY_LINK_RE = re.compile(r"^copi(?:a|e|ar)\s+(?:o\s+)?(?:link|url|endereco)(?:\s+(?:(?P<idx>\d+)|(?:da|dessa|desta)\s+(?:pagina|aba)))?$")
_CLICK_LINK_RE = re.compile(r"^(?:abr(?:a|e|ir)|cliqu(?:e|ar)|clica)\s+(?:no\s+|o\s+)?link\s+(?P<idx>\d+)(?:\s+(?P<new>em\s+nova\s+aba))?$")
_READ_SCREEN_RE = re.compile(
    r"^(?:"
    r"(?:l[eê](?:ia)?|ler|descrev(?:a|e|er)|o\s+que\s+(?:tem|ha|aparece))\s+(?:n?a\s+(?:tela|janela|aba)|aqui\s+na\s+tela)(?:\s+agora)?"
    r"|(?:captur(?:a|e|ar)|tir(?:a|e|ar)|faz(?:er)?|faca|bat(?:a|e|er))\s+(?:(?:um(?:a)?\s+)?(?:print|screenshot|captura(?:\s+de\s+tela)?)(?:\s+(?:d[ao]|na)\s+(?:tela|janela|aba|pagina)(?:\s+(?:atual|aberta))?)?|(?:a|esta|essa)\s+(?:tela|janela|aba|pagina)(?:\s+(?:atual|aberta))?)"
    r"|(?:print|screenshot)\s+(?:d[ao]\s+)?(?:tela|janela|aba|pagina)"
    r")$"
)


def handle(text: str, run: _Run) -> Optional[str]:
    """Executa comandos diretos de navegação/abas no Konstela quando conectado."""
    if current_host() is None:
        return None
    folded = fold(text).strip()
    if not folded:
        return None

    if _SPLIT_HORIZONTAL_RE.fullmatch(folded):
        return run("konstela", action="tab", op="split", orientation="horizontal")

    if _SPLIT_VERTICAL_RE.fullmatch(folded):
        return run("konstela", action="tab", op="split", orientation="vertical")

    for pattern, op in _TAB_ACTIONS:
        if pattern.fullmatch(folded):
            return run("konstela", action="tab", op=op)

    for pattern, direction in _SCROLL_ACTIONS:
        if pattern.fullmatch(folded):
            return run("konstela", action="scroll", direction=direction)

    m = _SWITCH_TAB_RE.fullmatch(folded)
    if m:
        target = m.group("target").strip()
        if target.isdigit():
            return run("konstela", action="tab", op="switch", index=int(target))
        return run("konstela", action="tab", op="switch", query=target)

    m = _FIND_IN_PAGE_RE.fullmatch(folded)
    if m:
        return run("konstela", action="tab", op="find", query=m.group("q").strip())

    if _LIST_LINKS_RE.fullmatch(folded):
        return run("konstela", action="links")

    if _INSPECT_RE.fullmatch(folded):
        return run("konstela", action="inspect")

    if _ENGINES_RE.fullmatch(folded):
        return run("konstela", action="engines")

    m = _PLAY_MEDIA_RE.fullmatch(folded)
    if m:
        q = (m.group("q1") or m.group("q2") or m.group("q3") or "").strip()
        if not re.search(r"\b(?:lado\s+a\s+lado|split|empilhad[oa]|dividid[oa]|duplicad[oa]|tela\s+cheia|modo\s+escuro|modo\s+claro)\b", q) and not re.fullmatch(r"(?:aba|pagina|link|links|site|zoom|tela|janela|menu|configuracoes)", q):
            if re.fullmatch(r"(?:pra mim|para mim|aqui|ai|aí|algo|uma)?", q):
                q = "playlist musicas mais tocadas"
            return run("konstela", action="play", query=q)

    m = _COPY_LINK_RE.fullmatch(folded)
    if m:
        idx = m.group("idx")
        return run("konstela", action="copy_link", **({"index": int(idx)} if idx else {}))

    m = _CLICK_LINK_RE.fullmatch(folded)
    if m:
        return run("konstela", action="click", index=int(m.group("idx")), new_tab=bool(m.group("new")))

    if _READ_SCREEN_RE.fullmatch(folded):
        return run("konstela", action="read_screen")

    return None
