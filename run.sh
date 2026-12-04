#!/usr/bin/env bash
# Inicia o assistente, garantindo que o Ollama esteja ativo

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$DIR/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "Falta o ambiente Python. Execute antes: $DIR/install.sh" >&2
    exit 1
fi

ollama_up() { curl -s -m 2 -o /dev/null http://localhost:11434/api/version; }

# Só mexe no serviço se o servidor configurado for o local padrão e ele não responder
if [ -z "${OLLAMA_URL:-}" ] && ! ollama_up; then
    if [ -d /run/systemd/system ] && systemctl cat ollama.service >/dev/null 2>&1; then
        echo "Iniciando o Ollama..."
        sudo systemctl start ollama
    elif command -v ollama >/dev/null; then
        echo "Iniciando o Ollama..."
        mkdir -p "$HOME/.voice_assistant"
        nohup ollama serve >"$HOME/.voice_assistant/ollama.log" 2>&1 </dev/null &
        for _ in $(seq 15); do ollama_up && break; sleep 1; done
    else
        echo "O Ollama não está instalado: só os comandos diretos vão responder. Instale com $DIR/install.sh" >&2
    fi
fi

exec "$PYTHON" "$DIR/main.py" "$@"
