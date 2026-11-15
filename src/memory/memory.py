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
