#!/usr/bin/env bash
# Remove o assistente. Conversas, preferências e vozes só saem se você confirmar.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
COMMAND="$HOME/.local/bin/kepler"
SHORT_COMMAND="$HOME/.local/bin/kp"
DESKTOP_FILE="$DATA_HOME/applications/kepler.desktop"
EXTRA_FILES=(
    "$DATA_HOME/krunner/dbusplugins/kepler.desktop"
    "$DATA_HOME/dbus-1/services/io.github.marleys439.Kepler.service"
    "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/kepler.desktop"
    "$DATA_HOME"/icons/hicolor/scalable/apps/kepler{,-tray,-tray-off,-tray-active}.svg
    "$DATA_HOME"/icons/oxygen/{16x16,22x22,32x32,48x48,64x64,128x128,256x256}/apps/kepler.png
    "$DATA_HOME"/icons/oxygen/{22x22,32x32,48x48}/status/kepler-tray{,-off,-active}.png
    "$DATA_HOME"/icons/air/apps/48/kepler.png
    "$DATA_HOME"/icons/air/22x22/status/kepler-tray{,-off,-active}.png
    "$DATA_HOME"/icons/{breeze,breeze-dark}/apps/{16,22,32,48}/kepler.png
    "$DATA_HOME"/icons/{breeze,breeze-dark}/status/22/kepler-tray{,-off,-active}.svg
)

ask() {
    local answer
    read -r -p "$1 [s/N] " answer || answer=n
    case "$answer" in [sSyY]*) return 0 ;; *) return 1 ;; esac
}

main() {
    local assume_yes=0
    case "${1:-}" in
        -y|--yes) assume_yes=1 ;;
        '') ;;
        *) echo "Uso: ./uninstall.sh [--yes]   (--yes mantém seus dados e não pergunta nada)"; exit 1 ;;
    esac

    if [ -e "$DIR/.kepler-install" ]; then
        echo "Serão removidos: $DIR, o comando 'kepler' e o item do menu."
    else
        echo "Esta é a pasta do projeto: o código fica. Serão removidos o ambiente Python (.venv), o comando 'kepler' e o item do menu."
    fi
    [ "$assume_yes" = 1 ] || ask "Continuar?" || { echo "Nada foi alterado."; exit 0; }

    local command
    if [ -x "$DIR/run.sh" ] && [ -S "${XDG_RUNTIME_DIR:-/nenhuma}/kepler-desktop.sock" ]; then "$DIR/run.sh" --desktop --quit >/dev/null 2>&1 || true; fi
    for command in "$COMMAND" "$SHORT_COMMAND"; do
        if grep -q "criado pelo instalador do Kepler" "$command" 2>/dev/null; then rm -f "$command"; fi
    done
    rm -f "$DESKTOP_FILE" "${EXTRA_FILES[@]}"
    if command -v kbuildsycoca6 >/dev/null; then kbuildsycoca6 >/dev/null 2>&1 || true; fi
    if [ "$assume_yes" = 0 ]; then
        if [ -d "$HOME/.voice_assistant" ] && ask "Apagar também suas notas, conversas e preferências (~/.voice_assistant)?"; then
            rm -rf "$HOME/.voice_assistant"
        fi
        if [ -d "$HOME/.local/share/piper-voices" ] && ask "Apagar as vozes do Piper (~/.local/share/piper-voices)? Outros programas podem usá-las."; then
            rm -rf "$HOME/.local/share/piper-voices"
        fi
    fi
    if [ -e "$DIR/.kepler-install" ]; then
        cd /
        rm -rf "$DIR"
    else
        rm -rf "$DIR/.venv" "$DIR/.tools" "$DIR/.python"
    fi
    echo "Removido. O Ollama e os modelos continuam no sistema: 'ollama list' mostra e 'ollama rm <modelo>' apaga cada um."
}

# Em função, porque o script apaga a própria pasta
main "$@"
exit
