"""Avaliação das respostas e relatórios de funcionamento."""

from datetime import datetime
from pathlib import Path
from typing import List

from rich.text import Text

from actions.intent_router import normalize_input
from core import feedback
from ui import events

from . import _runtime as rt


_VERDICTS = {
    "boa": feedback.GOOD, "bom": feedback.GOOD, "certo": feedback.GOOD,
    "good": feedback.GOOD, "ok": feedback.GOOD, "worked": feedback.GOOD, "right": feedback.GOOD,
    "ruim": feedback.BAD, "errado": feedback.BAD,
    "bad": feedback.BAD, "wrong": feedback.BAD, "failed": feedback.BAD,
}
_REASONS = {
    "entendeu": "entendeu", "misunderstood": "entendeu", "notunderstood": "entendeu",
    "ouviu": "ouviu", "heard": "ouviu", "heardwrong": "ouviu",
    "acao": "acao", "action": "acao", "wrongaction": "acao",
    "nao_fez": "nao_fez", "notdone": "nao_fez",
    "informacao": "informacao", "information": "informacao", "wronginformation": "informacao",
    "demorou": "demorou", "slow": "demorou", "tooslow": "demorou",
}


def _reason(word: str) -> str:
    folded = normalize_input(word).replace(" ", "")
    return _REASONS.get(folded, "")


def _rate(arg: str) -> None:
    """Avalia a última resposta: /rate bad [reasons] [what should have happened]."""
    word, _, comment = arg.strip().partition(" ")
    verdict = _VERDICTS.get(normalize_input(word))
    # Os motivos da janela (ouviu, demorou...) vêm no começo do comentário, separados por vírgula ou espaço
    reasons: List[str] = []
    words = comment.split()
    while words:
        parts = [part for part in words[0].split(",") if part]
        mapped = [_reason(part) for part in parts]
        if not parts or not all(mapped):
            break
        reasons += mapped
        words.pop(0)
    comment = " ".join(words)
    if not verdict:
        rt.notice("Use /good ou /bad, seguido do motivo (" + ", ".join(feedback.REASONS) + ") e do que deveria ter acontecido.", "dim2", "·")
    elif not feedback.last_id():
        rt.notice("Ainda não há resposta para avaliar nesta conversa.", "dim2", "·")
    elif feedback.rate(feedback.last_id(), verdict, reasons, comment):
        events.emit("rated", ref=feedback.last_id(), verdict=verdict)
        rt.notice("Avaliação salva neste computador. Veja o resumo com /ratings.")
    else:
        rt.notice("Não consegui salvar a avaliação.", "error", "✗")


def _ratings(arg: str) -> None:
    """Resumo do funcionamento, relatório e controle do registro."""
    option, _, rest = arg.strip().partition(" ")
    option = normalize_input(option)
    if option in ("on", "off"):
        feedback.set_enabled(option == "on")
        rt.notice("Registro automático ligado: anoto como cada pedido terminou, sem o texto." if option == "on" else "Registro automático desligado. Você ainda pode avaliar as respostas.")
        return
    if option in ("apagar", "delete", "remove", "clear"):
        if normalize_input(rest) not in ("sim", "yes") and not rt.guardrails.confirm_user_action("Apagar o registro", "O registro de funcionamento e todas as avaliações serão apagados. Não dá para desfazer."):
            rt.notice("O registro foi mantido.", "dim2", "·")
            return
        feedback.clear()
        rt.notice("Registro e avaliações apagados.")
        return
    if option in ("exportar", "export", "save"):
        path = Path(rest.strip()).expanduser() if rest.strip() else feedback.FOLDER / f"relatorio-{datetime.now():%Y-%m-%d_%H%M%S}.md"
        if path.exists():
            rt.notice(f"{path} já existe; escolha outro nome.", "error", "✗")
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(feedback.report(), encoding="utf-8")
            path.chmod(0o600)
        except OSError as exc:
            rt.notice(f"Não foi possível salvar: {exc}", "error", "✗")
            return
        rt.notice(f"Relatório salvo em {path}. Ele inclui os pedidos e as respostas que você avaliou como ruins.")
        return
    data = feedback.summary()
    rt.notice(f"Últimos {data['days']} dias: {data['total']} pedidos, {data['flagged']} com sinal de problema. Avaliações: {data['good']} boas, {data['bad']} ruins.", "accent", "·")
    for signal in data["signals"]:
        rt.console.print(Text(f"  {signal['count']:>4}  ", "accent") + Text(signal["text"]))
    for skill in [s for s in data["skills"] if s["failures"]]:
        rt.console.print(Text(f"  {skill['name']:<14}", "accent") + Text(f"falhou {skill['failures']} de {skill['uses']} vezes"))
    for problem in data["problems"][:5]:
        rt.console.print(Text("  ✗ ", "error") + Text(problem["question"][:80]) + Text("  " + (problem["comment"] or ", ".join(problem["reasons"]))[:80], "dim2"))
    if not data["enabled"]:
        rt.notice("O registro automático está desligado. Para ligar: /ratings on", "dim2", "·")
