#!/usr/bin/env bash
# Instala o assistente no Arch/CachyOS: pacotes do sistema, modelo de IA, ambiente Python e voz.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET="${JARVIS_HOME:-$HOME/.programas/ai-model}"
VOICES="$HOME/.local/share/piper-voices"
MODEL="${OLLAMA_MODEL:-qwen2.5:3b-instruct}"
VOICE="pt_BR-cadu-medium"

step() { echo -e "\e[34m[$1/5] $2\e[0m"; }

step 1 "Instalando pacotes do sistema"
sudo pacman -Syu --needed ollama python portaudio cava tesseract tesseract-data-por wl-clipboard libnotify

step 2 "Ativando o Ollama"
sudo systemctl enable --now ollama

step 3 "Baixando o modelo $MODEL"
ollama pull "$MODEL"

step 4 "Preparando o ambiente Python em $TARGET"
mkdir -p "$TARGET"
if [ "$SCRIPT_DIR" != "$TARGET" ]; then
    cp -r "$SCRIPT_DIR"/* "$TARGET"/
fi
python -m venv "$TARGET/.venv"
"$TARGET/.venv/bin/pip" install -r "$TARGET/requirements.txt"

step 5 "Baixando a voz $VOICE"
mkdir -p "$VOICES"
for file in "$VOICE.onnx" "$VOICE.onnx.json"; do
    [ -s "$VOICES/$file" ] || curl -fL -o "$VOICES/$file" \
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/cadu/medium/$file"
done

echo -e "\e[32mPronto. Inicie com: $TARGET/run.sh --text\e[0m"
