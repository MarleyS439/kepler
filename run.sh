#!/usr/bin/env bash
# Launcher do Assistente de Voz Local com CAVA

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# Garante que o serviço do Ollama esteja ativo
if ! systemctl is-active --quiet ollama; then
    echo "Iniciando serviço do Ollama..."
    sudo systemctl start ollama
fi

# Ativa o ambiente virtual
if [ -f "$DIR/.venv/bin/activate" ]; then
    source "$DIR/.venv/bin/activate"
fi

python3 "$DIR/main.py" "$@"
