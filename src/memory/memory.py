"""
Módulo de Gerenciamento de Memória e Histórico de Conversação.

Controla a lista de mensagens ativas (HISTORY), fornece estimativa heurística de tokens,
trunca mensagens antigas e executa compactação semântica (/compact) chamando o Ollama
para sumarizar diálogos em tópicos e liberar a janela de contexto.
"""

from typing import Dict, List, Tuple
from config import config

# Histórico global da sessão
HISTORY: List[Dict[str, str]] = [
    {
        "role": "system",
        "content": config.SYSTEM_PROMPT,
    }
]


def reset_history() -> None:
    """
    Restaura o histórico de mensagens para o estado inicial contendo apenas o System Prompt ativo.
    """
    global HISTORY
    HISTORY.clear()
    HISTORY.append({
        "role": "system",
        "content": config.SYSTEM_PROMPT,
    })


def trim_history(max_messages: int = 10) -> None:
    """
    Trunca mensagens intermediárias preservando o system prompt e as mensagens mais recentes.

    Args:
        max_messages: Número máximo de mensagens recentes a manter.
    """
    global HISTORY
    if len(HISTORY) > max_messages + 1:
        system_msg = HISTORY[0]
        recent = HISTORY[-max_messages:]
        HISTORY.clear()
        HISTORY.append(system_msg)
        HISTORY.extend(recent)


def estimate_tokens(text: str) -> int:
    """
    Realiza uma estimativa heurística de contagem de tokens (~4 caracteres por token).

    Args:
        text: Texto para estimar a quantidade de tokens.

    Returns:
        int: Quantidade estimada de tokens.
    """
    return len(text) // 4


def get_history_token_estimate() -> int:
    """
    Calcula a soma estimada de tokens de todas as mensagens presentes no histórico atual.

    Returns:
        int: Total estimado de tokens.
    """
    total = 0
    for msg in HISTORY:
        total += estimate_tokens(msg.get("content", ""))
    return total


def compact_history() -> Tuple[bool, str]:
    """
    Executa a compactação semântica do histórico da conversa através do modelo Ollama.

    Substitui mensagens intermediárias por um resumo estruturado de tópicos factuais,
    preservando o prompt de sistema e os turnos mais recentes.

    Returns:
        Tuple[bool, str]: (Sucesso da operação, Resumo produzido ou mensagem informativa).
    """
    global HISTORY
    import requests

    if len(HISTORY) <= 8:
        return False, "O histórico recente ainda é curto e está fluindo bem sem necessidade de compactação."

    # Preserva o prompt de sistema (índice 0) e os últimos 6 turnos intactos (para conversa fluida e natural)
    # Apenas condensa o passado mais distante que esses 6 turnos
    older_messages = HISTORY[1:-6]
    recent_messages = HISTORY[-6:]

    if not older_messages:
        return False, "Nenhuma mensagem antiga além da janela recente para condensar."

    transcript_lines = []
    for msg in older_messages:
        role = msg.get("role", "user")
        content = msg.get("content", "").strip()
        # Trunca retornos brutos extensos de ferramentas para economizar no prompt de resumo
        if role == "tool" and len(content) > 300:
            content = content[:300] + "... [saída truncada]"
        transcript_lines.append(f"{role.capitalize()}: {content}")

    transcript = "\n".join(transcript_lines)

    summary_prompt = (
        "Você é um sintetizador de contexto de conversas. Resuma o diálogo anterior em português em no máximo 3 ou 4 tópicos "
        "ultra-concisos, destacando apenas fatos acordados, preferências do usuário, nomes de arquivos citados ou decisões. "
        "Não adicione saudações nem explicações, apenas os tópicos diretos:\n\n"
        f"{transcript}"
    )

    try:
        payload = {
            "model": config.OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": "Você resume diálogos de forma concisa e factual em tópicos objetivos."},
                {"role": "user", "content": summary_prompt},
            ],
            "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 2048},
        }
        resp = requests.post(config.OLLAMA_URL, json=payload, timeout=25)
        summary_text = resp.json().get("message", {}).get("content", "").strip()

        if summary_text:
            from memory.active_context import active_context
            active_doc = active_context.get_active_document()
            doc_note = ""
            if active_doc:
                doc_note = f"\n[DOCUMENTO ATIVO EM SESSÃO]: '{active_doc.get('name')}' ({active_doc.get('type')})"

            system_msg = HISTORY[0]
            context_summary_msg = {
                "role": "system",
                "content": f"[RESUMO DO CONTEXTO ANTERIOR]:\n{summary_text}{doc_note}",
            }
            HISTORY.clear()
            HISTORY.append(system_msg)
            HISTORY.append(context_summary_msg)
            HISTORY.extend(recent_messages)
            return True, summary_text
        else:
            trim_history(6)
            return True, "Histórico reduzido por truncamento estruturado."
    except Exception as e:
        trim_history(6)
        return False, f"Falha na sintetização de resumo ({e}); histórico podado por segurança."
