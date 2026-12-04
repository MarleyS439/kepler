#!/usr/bin/env bash
# Inicia o assistente, garantindo que o Ollama esteja ativo

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$DIR/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON=python3

# Só mexe no serviço se o servidor configurado for o local padrão e ele não responder
if [ -z "$OLLAMA_URL" ] && ! curl -s -m 2 -o /dev/null http://localhost:11434/api/version; then
    echo "Iniciando o Ollama..."
    sudo systemctl start ollama
fi

exec "$PYTHON" "$DIR/main.py" "$@"
