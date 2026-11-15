#!/usr/bin/env bash
# Abre o assistente de voz em uma janela dedicada no Konsole

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

konsole --workdir "$DIR" \
        -p "tabtitle=🎙️ Assistente de Voz Local (IA + CAVA)" \
        --qwindowgeometry 1020x680 \
        -e "$DIR/run.sh" "$@"
