"""
Módulo de Gerenciamento de Memória e Histórico de Conversação.

Mantém a lista de mensagens da sessão (HISTORY) dentro da janela de contexto do modelo.
O ajuste automático não usa o LLM: numa máquina sem GPU, resumir a conversa bloquearia o
usuário por dezenas de segundos. O resumo semântico fica para o comando explícito /compact.
"""

from typing import Any, Dict, List, Tuple

from config import config

Message = Dict[str, Any]

# Folga para a pergunta, os schemas de ferramentas e a resposta dentro de NUM_CTX.
HISTORY_BUDGET: int = int(config.NUM_CTX * 0.6)
OLD_TOOL_RESULT_CHARS = 400
DIGEST_PREFIX = "[ASSUNTOS ANTERIORES DA CONVERSA]"

# Histórico da sessão. O índice 0 é sempre o system prompt.
HISTORY: List[Message] = [{"role": "system", "content": config.build_system_prompt(config.OFFLINE_MODE)}]


def refresh_system_prompt() -> None:
    """Atualiza o system prompt (data e modo offline) sem perder a conversa."""
    HISTORY[0]["content"] = config.build_system_prompt(config.OFFLINE_MODE)


def reset_history() -> None:
    """Descarta a conversa, mantendo apenas o system prompt ativo."""
    del HISTORY[1:]
    refresh_system_prompt()


def estimate_tokens(text: str) -> int:
    """Estimativa heurística para português: cerca de 3,5 caracteres por token."""
    return int(len(text) / 3.5)


def get_history_token_estimate() -> int:
    """Soma estimada de tokens de todas as mensagens do histórico."""
    return sum(estimate_tokens(msg.get("content") or "") for msg in HISTORY)


def _turn_starts() -> List[int]:
    """Índices das mensagens do usuário, que delimitam cada turno da conversa."""
    return [i for i, msg in enumerate(HISTORY) if msg["role"] == "user"]


def trim_history(max_messages: int = 10) -> None:
    """
    Mantém o system prompt e, no máximo, as mensagens mais recentes.
    O corte respeita o início de um turno para não deixar resultado de ferramenta órfão.
    """
    cut = len(HISTORY) - max_messages
    if cut <= 1:
        return
    starts = _turn_starts()
    if starts:
        cut = next((i for i in starts if i >= cut), starts[-1])
    del HISTORY[1:cut]


def fit_history() -> None:
    """
    Mantém o histórico dentro do orçamento, do corte mais barato para o mais agressivo:
    encurta resultados antigos de ferramentas e só então remove os turnos mais velhos,
    deixando no lugar uma lista dos assuntos tratados.
    """
    if get_history_token_estimate() <= HISTORY_BUDGET:
        return

    starts = _turn_starts()
    current_turn = starts[-1] if starts else len(HISTORY)
    for msg in HISTORY[1:current_turn]:
        if msg["role"] == "tool" and len(msg["content"]) > OLD_TOOL_RESULT_CHARS:
            msg["content"] = msg["content"][:OLD_TOOL_RESULT_CHARS] + "... [resumido]"

    topics: List[str] = []
    # Remove até metade do orçamento para não refazer o corte (e perder o cache) a cada turno.
    while get_history_token_estimate() > HISTORY_BUDGET // 2:
        starts = _turn_starts()
        if len(starts) < 3:
            break
        topics.append(HISTORY[starts[0]]["content"][:100].replace("\n", " "))
        del HISTORY[starts[0]:starts[1]]

    if topics:
        previous = ""
        if len(HISTORY) > 1 and HISTORY[1]["role"] == "system" and HISTORY[1]["content"].startswith(DIGEST_PREFIX):
            previous = HISTORY.pop(1)["content"][len(DIGEST_PREFIX):]
        lines = [line for line in previous.splitlines() if line.strip()] + [f"- {t}" for t in topics]
        HISTORY.insert(1, {"role": "system", "content": DIGEST_PREFIX + "\n" + "\n".join(lines[-12:])})


def compact_history() -> Tuple[bool, str]:
    """
    Resume com o LLM tudo que for anterior aos dois últimos turnos (comando /compact).

    Returns:
        Tuple[bool, str]: (histórico foi reduzido?, resumo produzido ou mensagem informativa).
    """
    from core import llm

    starts = _turn_starts()
    if len(starts) < 4:
        return False, "A conversa ainda é curta; não há o que compactar."

    cut = starts[-2]
    lines = []
    for msg in HISTORY[1:cut]:
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if msg["role"] == "tool":
            content = content[:300]
        lines.append(f"{msg['role']}: {content}")

    try:
        summary = llm.complete(
            [
                {"role": "system", "content": "Você resume diálogos em tópicos curtos e factuais, em português."},
                {
                    "role": "user",
                    "content": (
                        "Resuma o diálogo abaixo em até 5 tópicos curtos: fatos, preferências do usuário, "
                        "arquivos citados e decisões. Responda só com os tópicos.\n\n" + "\n".join(lines)
                    ),
                },
            ]
        )
    except llm.LLMError as exc:
        return False, f"Não consegui resumir agora; a conversa foi mantida. {exc}"

    if not summary:
        return False, "O modelo não produziu um resumo; a conversa foi mantida."

    HISTORY[1:cut] = [{"role": "system", "content": f"[RESUMO DA CONVERSA ANTERIOR]\n{summary}"}]
    return True, summary
