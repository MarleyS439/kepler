#!/usr/bin/env bash
# Abre o assistente em uma janela de terminal própria

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/scripts/open-terminal.sh" "$DIR/run.sh" "$@"
