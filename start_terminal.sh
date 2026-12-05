#!/usr/bin/env bash
# Abre o assistente em uma janela de terminal própria

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPEN_TERMINAL_ICON=kepler OPEN_TERMINAL_TITLE=Kepler exec "$DIR/scripts/open-terminal.sh" "$DIR/run.sh" "$@"
