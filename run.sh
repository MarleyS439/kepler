#!/usr/bin/env bash
# Inicia o assistente, garantindo que o Ollama esteja ativo.
# Com --desktop, abre a janela do KDE Plasma; sem isso, usa o terminal.

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PYTHON="$DIR/.venv/bin/python"
# A janela usa o Qt do sistema, que só funciona com o Python do sistema
SYSTEM_PYTHON="${KEPLER_SYSTEM_PYTHON:-/usr/bin/python3}"
DESKTOP=0
if [ "${1:-}" = --desktop ]; then DESKTOP=1; shift; fi

fail() {
    echo "$1" >&2
    # Aberto pelo menu, não há terminal para ler a mensagem
    if [ ! -t 2 ] && command -v notify-send >/dev/null; then notify-send "Kepler" "$1"; fi
    exit 1
}

[ -x "$PYTHON" ] || fail "Falta o ambiente Python. Execute antes: $DIR/install.sh"

ollama_up() { curl -s -m 2 -o /dev/null http://localhost:11434/api/version; }

start_ollama() {
    # Só mexe no serviço se o servidor configurado for o local padrão e ele não responder
    if [ -n "${OLLAMA_URL:-}" ] || ollama_up; then return; fi
    if [ -d /run/systemd/system ] && systemctl cat ollama.service >/dev/null 2>&1; then
        echo "Iniciando o Ollama..." >&2
        # Sem terminal, o próprio sistema pede a senha em uma janela
        if [ -t 0 ]; then sudo systemctl start ollama; else systemctl start ollama; fi
    elif command -v ollama >/dev/null; then
        echo "Iniciando o Ollama..." >&2
        mkdir -p "$HOME/.voice_assistant"
        nohup ollama serve >"$HOME/.voice_assistant/ollama.log" 2>&1 </dev/null &
        for _ in $(seq 15); do ollama_up && break; sleep 1; done
    else
        echo "O Ollama não está instalado: só os comandos diretos vão responder. Instale com $DIR/install.sh" >&2
    fi
}

case " $* " in
    *" -h "*|*" --help "*|*" --quit "*) ;;
    # A janela não espera: ela abre na hora e o modelo fica pronto em seguida
    *) if [ "$DESKTOP" = 1 ]; then start_ollama </dev/null >/dev/null & else start_ollama; fi ;;
esac

if [ "$DESKTOP" = 1 ]; then
    "$SYSTEM_PYTHON" -c 'import PySide6.QtQuickControls2, PySide6.QtWidgets' 2>/dev/null ||
        fail "Falta o PySide6, usado pela janela. Execute $DIR/install.sh de novo, ou use 'kepler' no terminal."
    exec "$SYSTEM_PYTHON" "$DIR/src/desktop/app.py" "$@"
fi
exec "$PYTHON" "$DIR/main.py" "$@"
