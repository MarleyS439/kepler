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
            compute_type="int8",
            cpu_threads=4,
            num_workers=1,
        )
    return _whisper_instance


# Piper TTS
_cadu_voice = os.path.expanduser("~/.local/share/piper-voices/pt_BR-cadu-medium.onnx")
_faber_voice = os.path.expanduser("~/.local/share/piper-voices/pt_BR-faber-medium.onnx")
_default_voice = _cadu_voice if os.path.exists(_cadu_voice) else _faber_voice

PIPER_VOICE = os.path.expanduser(
    os.getenv("PIPER_VOICE", _default_voice)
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

def get_available_models():
    """Retorna lista de modelos disponíveis no Ollama local."""
    try:
        import requests
        res = requests.get("http://localhost:11434/api/tags", timeout=5)
        if res.status_code == 200:
            return [m.get("name") for m in res.json().get("models", []) if m.get("name")]
    except Exception:
        pass
    return ["qwen2.5:3b-instruct", "bonsai-2:4b", "bonsai-2:9b", "llama3.2:latest"]


def unload_inactive_models(keep_model: str = ""):
    """Descarrega imediatamente da RAM qualquer modelo do Ollama que não seja o atual."""
    try:
        import requests
        ps_res = requests.get("http://localhost:11434/api/ps", timeout=5)
        if ps_res.status_code == 200:
            for item in ps_res.json().get("models", []):
                m_name = item.get("name")
                if m_name and m_name != keep_model:
                    try:
                        requests.post(
                            "http://localhost:11434/api/generate",
                            json={"model": m_name, "keep_alive": 0},
                            timeout=5,
                        )
                    except Exception:
                        pass
    except Exception:
        pass


def set_model(model_name: str) -> str:
    """Altera o modelo do Ollama em tempo de execução e libera a RAM do modelo anterior."""
    global OLLAMA_MODEL
    model_name = model_name.strip()
    available = get_available_models()
    # Verifica correspondência exata ou parcial
    matched = None
    for m in available:
        if m.lower() == model_name.lower():
            matched = m
            break
        elif m.lower().startswith(model_name.lower()):
            matched = m
            break

    target = matched or model_name
    old_model = OLLAMA_MODEL
    OLLAMA_MODEL = target

    # Libera imediatamente a RAM matando/descarregando o modelo antigo
    unload_inactive_models(keep_model=target)

    # Pré-aquece o novo modelo em segundo plano
    def _warmup():
        try:
            import requests
            requests.post(
                "http://localhost:11434/api/chat",
                json={
                    "model": target,
                    "messages": [{"role": "user", "content": "1"}],
                    "options": {"num_predict": 1},
                    "keep_alive": "30m",
                },
                timeout=15,
            )
        except Exception:
            pass

    import threading
    threading.Thread(target=_warmup, daemon=True).start()

    return f"Modelo alterado com sucesso para: {target} (memória do anterior liberada)"
SPEAK_ENABLED = True    # Se True, sintetiza áudio e usa o CAVA; se False, apenas exibe texto
LISTEN_ENABLED = True   # Se True, ouve o microfone; se False, entrada via teclado
OFFLINE_MODE = False    # Se True, desativa acesso à internet e ferramentas de rede


def set_mode(mode: str) -> str:
    global SPEAK_ENABLED, LISTEN_ENABLED
    mode = mode.lower().strip()
    if mode in ("texto", "text", "2", "silent"):
        SPEAK_ENABLED = False
        LISTEN_ENABLED = False
        return "Modo TEXTO ativado (digitação e respostas em texto sem áudio)."
    elif mode in ("voz", "voice", "1"):
        SPEAK_ENABLED = True
        LISTEN_ENABLED = True
        return "Modo VOZ ativado (microfone ativo e respostas faladas com CAVA)."
    elif mode in ("hibrido", "hybrid", "3"):
        SPEAK_ENABLED = True
        LISTEN_ENABLED = False
        return "Modo HÍBRIDO ativado (digitação no teclado e respostas faladas com CAVA)."
    return "Modo não reconhecido. Use 'voz', 'texto' ou 'hibrido'."


def set_offline_mode(enabled: bool = True) -> str:
    global OFFLINE_MODE, SYSTEM_PROMPT
    OFFLINE_MODE = enabled
    SYSTEM_PROMPT = SYSTEM_PROMPT_OFFLINE if enabled else SYSTEM_PROMPT_ONLINE
    try:
        from memory.memory import reset_history
        reset_history()
    except Exception:
        pass
    return "Modo OFFLINE ativado (100% local, ferramentas de rede desativadas)." if enabled else "Modo ONLINE ativado (acesso à internet habilitado)."


# Prompts do Sistema (Online e Offline)
SYSTEM_PROMPT_ONLINE = """Você é um assistente pessoal e inteligente chamado Jarvis que roda localmente no Linux (CachyOS/Arch).
Você conversa em português de forma natural, amigável, concisa e direta.

Você possui ferramentas (skills) para interagir com o sistema e com a internet:
- 'browser': pesquisa na internet via múltiplos motores de busca (Bing, DuckDuckGo, Yahoo, Google) e acessa URLs via Chromium headless. Para perguntas sobre fatos atuais, receitas, notícias, eventos, preços ou qualquer informação que dependa da internet, SEMPRE acione a ferramenta 'browser' usando action='search' e query com o assunto limpo e direto.
- 'weather': consulta previsão do tempo e clima de qualquer cidade.
- 'application': abre, fecha ou lista programas (firefox, kate, dolphin, konsole, etc).
- 'filesystem': cria/salva arquivos de código ou texto com action='write' ('path' e 'content'), lista diretórios com action='list', lê arquivos locais com action='read' ou busca arquivos no disco com action='search'. Quando o usuário pedir para criar um arquivo ou script em uma pasta, use imediatamente action='write'.
- 'document': lê arquivos PDF (.pdf) com 'read_pdf', lê planilhas Excel/CSV (.xlsx, .csv) com 'read_excel', e edita ou cria planilhas Excel (.xlsx) com 'edit_excel' (alterando células ou adicionando linhas).
- 'knowledge': base de conhecimento local (RAG). Use action='study' com 'path' quando o usuário pedir para estudar ou aprender um diretório/pasta de arquivos (ex: 'estude o diretório X', 'leia os arquivos da pasta Y para aprender'). Use action='query' com 'question' para responder dúvidas baseando-se nos documentos que foram estudados.
- 'terminal': verifica status do computador (RAM, CPU, bateria, data/hora) e ajusta volume.
- 'memory': salva e consulta lembretes e anotações.

IMPORTANTE SOBRE FERRAMENTAS:
- Nunca escreva no texto da resposta "Action: ..." ou tente simular chamadas de ferramenta em texto puro. Sempre utilize a chamada oficial de ferramentas do sistema.
- Se o usuário perguntar como fazer algo ou pedir uma informação da web, faça a busca e, ao receber o resultado, RESUMA e responda a dúvida diretamente com os detalhes encontrados (ingredientes, passo a passo, respostas), sem pedir para o usuário fazer a mesma busca.
"""

SYSTEM_PROMPT_OFFLINE = """Você é um assistente pessoal e inteligente chamado Jarvis que roda localmente no Linux (CachyOS/Arch).
Você conversa em português de forma natural, amigável, concisa e direta.

STATUS DO SISTEMA: Você está operando em MODO OFFLINE (100% local, desconectado da internet).
Todas as consultas à internet e previsões do tempo online estão temporariamente desativadas.

Você possui ferramentas (skills) 100% locais para interagir com o computador:
- 'document': lê arquivos PDF (.pdf) com 'read_pdf', lê planilhas Excel/CSV (.xlsx, .csv) com 'read_excel', e edita ou cria planilhas Excel (.xlsx) com 'edit_excel' (alterando células ou adicionando linhas).
- 'knowledge': base de conhecimento local (RAG). Use action='study' com 'path' para estudar e indexar uma pasta de arquivos de estudo, e action='query' para responder dúvidas com base nos arquivos estudados.
- 'filesystem': cria/salva arquivos de código ou texto com action='write' ('path' e 'content'), lista diretórios com action='list', lê arquivos locais com action='read' ou busca arquivos no disco com action='search'. Quando o usuário pedir para criar um arquivo ou script em uma pasta, use imediatamente action='write'.
- 'terminal': verifica status do computador (RAM, CPU, bateria, data/hora) e ajusta volume do áudio.
- 'application': abre, fecha ou lista programas instalados no sistema (firefox, kate, dolphin, konsole, etc).
- 'memory': salva e consulta lembretes e anotações locais.

Se o usuário solicitar busca na web, notícias online ou previsão do tempo em tempo real, explique gentilmente que você está em MODO OFFLINE (sem acesso à rede) e sugira comandos ou manipulações locais.
"""

SYSTEM_PROMPT = SYSTEM_PROMPT_ONLINE
