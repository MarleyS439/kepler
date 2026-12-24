"""Avaliação das respostas e relatórios de funcionamento."""

from datetime import datetime
from pathlib import Path
from typing import List

from rich.text import Text

from actions.intent_router import normalize_input
from core import feedback
from ui import events

from . import _runtime as rt


def _rate(arg: str) -> None:
    """Avalia a última resposta: /avaliar ruim [motivos] [o que deveria ter acontecido]."""
    word, _, comment = arg.strip().partition(" ")
    verdict = {"boa": feedback.GOOD, "bom": feedback.GOOD, "certo": feedback.GOOD, "ruim": feedback.BAD, "errado": feedback.BAD}.get(normalize_input(word))
    # Os motivos da janela (ouviu, demorou...) vêm no começo do comentário, separados por vírgula ou espaço
    reasons: List[str] = []
    words = comment.split()
    while words and all(normalize_input(part) in feedback.REASONS for part in words[0].split(",") if part):
        reasons += [normalize_input(part) for part in words.pop(0).split(",") if part]
    comment = " ".join(words)
    if not verdict:
        rt.notice("Use /bom ou /ruim, seguido do motivo (" + ", ".join(feedback.REASONS) + ") e do que deveria ter acontecido.", "dim2", "·")
    elif not feedback.last_id():
        rt.notice("Ainda não há resposta para avaliar nesta conversa.", "dim2", "·")
    elif feedback.rate(feedback.last_id(), verdict, reasons, comment):
        events.emit("rated", ref=feedback.last_id(), verdict=verdict)
        rt.notice("Avaliação salva neste computador. Veja o resumo com /avaliacoes.")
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
    if option == "apagar":
        if normalize_input(rest) != "sim" and not rt.guardrails.confirm_user_action("Apagar o registro", "O registro de funcionamento e todas as avaliações serão apagados. Não dá para desfazer."):
            rt.notice("O registro foi mantido.", "dim2", "·")
            return
        feedback.clear()
        rt.notice("Registro e avaliações apagados.")
        return
    if option == "exportar":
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
        rt.notice("O registro automático está desligado. Para ligar: /avaliacoes on", "dim2", "·")
