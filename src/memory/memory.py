from typing import Tuple
from config import config

HISTORY = [
    {
        "role": "system",
        "content": config.SYSTEM_PROMPT
    }
]


def reset_history():
    global HISTORY
    HISTORY.clear()
    HISTORY.append({
        "role": "system",
        "content": config.SYSTEM_PROMPT
    })


def trim_history(max_messages: int = 10):
    """Mantém o prompt do sistema e trunca mensagens antigas para economizar tokens e RAM."""
    global HISTORY
    if len(HISTORY) > max_messages + 1:
        system_msg = HISTORY[0]
        recent = HISTORY[-max_messages:]
        HISTORY.clear()
        HISTORY.append(system_msg)
        HISTORY.extend(recent)


def estimate_tokens(text: str) -> int:
    """Estimativa rápida de tokens (~4 caracteres por token em português/código)."""
    return len(text) // 4


def get_history_token_estimate() -> int:
    """Calcula a estimativa total de tokens no histórico atual."""
    total = 0
    for msg in HISTORY:
        total += estimate_tokens(msg.get("content", ""))
    return total


def compact_history() -> Tuple[bool, str]:
    """
    Compacta o histórico da conversa usando o próprio modelo local (Ollama).
    Resume mensagens intermediárias em tópicos essenciais e preserva:
    1. O prompt do sistema base.
    2. O resumo condensado da conversa anterior.
    3. As mensagens mais recentes (último turno).
    """
    global HISTORY
    import requests

    if len(HISTORY) <= 4:
        return False, "O histórico ainda é muito curto para ser compactado."

    # Mensagens para resumir: do índice 1 até N-2 (mantém as 2 últimas intactas)
    older_messages = HISTORY[1:-2]
    recent_messages = HISTORY[-2:]

    if not older_messages:
        return False, "Nenhuma mensagem antiga para condensar."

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
                {"role": "user", "content": summary_prompt}
            ],
            "stream": False,
            "options": {"temperature": 0.2, "num_ctx": 2048}
        }
        resp = requests.post(config.OLLAMA_URL, json=payload, timeout=25)
        summary_text = resp.json().get("message", {}).get("content", "").strip()

        if summary_text:
            system_msg = HISTORY[0]
            context_summary_msg = {
                "role": "system",
                "content": f"[Resumo do contexto anterior da conversa]:\n{summary_text}"
            }
            HISTORY.clear()
            HISTORY.append(system_msg)
            HISTORY.append(context_summary_msg)
            HISTORY.extend(recent_messages)
            return True, summary_text
    except Exception as e:
        # Fallback de segurança: se a compactação falhar, usa trim
        trim_history(10)
        return False, f"Falha ao gerar resumo pelo modelo ({e}). Histórico foi podado."

    return False, "Não foi possível compactar o histórico."
