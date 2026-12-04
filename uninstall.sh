#!/usr/bin/env bash
# Remove o assistente. Conversas, preferências e vozes só saem se você confirmar.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
COMMAND="$HOME/.local/bin/jarvis"
DESKTOP_FILE="$DATA_HOME/applications/jarvis-assistente.desktop"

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

    if [ -e "$DIR/.jarvis-install" ]; then
        echo "Serão removidos: $DIR, o comando 'jarvis' e o item do menu."
    else
        echo "Esta é a pasta do projeto: o código fica. Serão removidos o ambiente Python (.venv), o comando 'jarvis' e o item do menu."
    fi
    [ "$assume_yes" = 1 ] || ask "Continuar?" || { echo "Nada foi alterado."; exit 0; }

    if grep -q "criado pelo instalador do Jarvis" "$COMMAND" 2>/dev/null; then rm -f "$COMMAND"; fi
    rm -f "$DESKTOP_FILE"
    if [ "$assume_yes" = 0 ]; then
        if [ -d "$HOME/.voice_assistant" ] && ask "Apagar também suas notas, conversas e preferências (~/.voice_assistant)?"; then
            rm -rf "$HOME/.voice_assistant"
        fi
        if [ -d "$HOME/.local/share/piper-voices" ] && ask "Apagar as vozes do Piper (~/.local/share/piper-voices)? Outros programas podem usá-las."; then
            rm -rf "$HOME/.local/share/piper-voices"
        fi
    fi
    if [ -e "$DIR/.jarvis-install" ]; then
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
