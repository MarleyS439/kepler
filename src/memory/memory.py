from config.config import SYSTEM_PROMPT

HISTORY = [
    {
        "role": "system",
        "content": SYSTEM_PROMPT
    }
]


def reset_history():
    global HISTORY
    HISTORY = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT
        }
    ]
