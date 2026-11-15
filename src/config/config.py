import os
import shutil
from pathlib import Path

# Raiz do projeto
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Ollama
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")

# Whisper (Carregamento Preguiçoso / Lazy para não consumir memória antes da hora)
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "base")
WHISPER_LANG = os.getenv("WHISPER_LANG", "pt")
_whisper_instance = None


def get_whisper():
    global _whisper_instance
    if _whisper_instance is None:
        from faster_whisper import WhisperModel
        _whisper_instance = WhisperModel(
            model_size_or_path=WHISPER_MODEL_SIZE,
            device="cpu",
            compute_type="int8"
        )
    return _whisper_instance


# Piper TTS
PIPER_VOICE = os.path.expanduser(
    os.getenv("PIPER_VOICE", "~/.local/share/piper-voices/pt_BR-faber-medium.onnx")
)

# Caminho do executável piper
_venv_piper = BASE_DIR / ".venv" / "bin" / "piper"
if _venv_piper.exists():
    PIPER_BIN = str(_venv_piper)
else:
    PIPER_BIN = shutil.which("piper") or "piper"

SAMPLE_RATE = int(os.getenv("SAMPLE_RATE", "16000"))

# Player de Áudio (pw-play do PipeWire ou paplay do PulseAudio)
AUDIO_PLAYER = shutil.which("pw-play") or shutil.which("paplay") or shutil.which("aplay") or "aplay"

# Cava
CAVA_BIN = shutil.which("cava") or "cava"

# Prompt do Sistema
SYSTEM_PROMPT = """Você é um assistente de voz pessoal e inteligente chamado Jarvis que roda localmente no Linux (CachyOS/Arch).
Você conversa em português de forma natural, amigável, concisa e direta, pois suas respostas serão sintetizadas em voz alta.

Você possui ferramentas (skills) para interagir com o sistema e com a internet:
- 'browser': pesquisa na web e acessa páginas via Chromium headless.
- 'weather': consulta previsão do tempo e clima.
- 'application': abre, fecha ou lista programas (firefox, kate, dolphin, konsole, etc).
- 'filesystem': lista diretórios, lê arquivos ou busca no disco.
- 'terminal': verifica status do computador (RAM, CPU, bateria, data/hora) e ajusta volume.
- 'memory': salva e consulta lembretes e anotações.

Quando o usuário pedir algo que exija uma dessas ações, use a ferramenta adequada.
Após executar a ferramenta, responda ao usuário de maneira falada resumindo os resultados de forma clara.
"""
