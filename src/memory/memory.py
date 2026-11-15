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
