#!/usr/bin/env bash
# Inicia o assistente, garantindo que o Ollama esteja ativo.
# Com --desktop, abre a janela do KDE Plasma; sem isso, usa o terminal.

DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PYTHON="$DIR/.venv/bin/python"
# A janela usa o Qt do sistema, que só funciona com o Python do sistema
SYSTEM_PYTHON="${KEPLER_SYSTEM_PYTHON:-/usr/bin/python3}"
DESKTOP=0
if [ "${1:-}" = --desktop ]; then DESKTOP=1; shift; fi
if [ "$(basename "$0")" = "kepler-code" ]; then
    set -- --code "$@"
fi

fail() {
    echo "$1" >&2
    # Aberto pelo menu, não há terminal para ler a mensagem
    if [ ! -t 2 ] && command -v notify-send >/dev/null; then notify-send "Kepler" "$1"; fi
    exit 1
}

[ -x "$PYTHON" ] || fail "Falta o ambiente Python. Execute antes: $DIR/install.sh"

# A versão não precisa do Ollama, do Qt nem da janela
case "${1:-}" in
    -V|--version|--versao) exec "$PYTHON" "$DIR/main.py" --version ;;
esac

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

# ---- Atalhos de navegador (antes do Ollama, para abrir na hora):
#   kepler kde.org            abre o site no navegador
#   kepler -o ENDEREÇO        o mesmo, explícito (--abrir)
#   kepler -d TERMOS          pesquisa no DuckDuckGo (--ddg)
#   kepler -g TERMOS          pesquisa no Google (--google)
#   kepler -b ATALHO TERMOS   pesquisa com um atalho de buscador do Konstela, ex.: -b yt lofi (--busca)
#   kepler -p ENDEREÇO        abre em aba anônima (--anonimo)
open_in_browser() {
    if command -v konstela >/dev/null; then exec konstela "$@"; fi
    # Sem o Konstela: o navegador padrão (só endereço; buscas viram DuckDuckGo)
    shift_to_url() { case "$1" in -d|--ddg) shift; printf 'https://duckduckgo.com/?q=%s' "$(printf '%s' "$*" | jq -sRr @uri 2>/dev/null || printf '%s' "$*")";;
        -g|--google) shift; printf 'https://www.google.com/search?q=%s' "$(printf '%s' "$*" | jq -sRr @uri 2>/dev/null || printf '%s' "$*")";;
        -o|--abrir|-p|--anonimo|--) shift; printf '%s' "$1";; *) printf '%s' "$1";; esac; }
    exec xdg-open "$(shift_to_url "$@")"
}
if [ "$DESKTOP" = 0 ]; then
    case "${1:-}" in
        -o|--abrir) shift; open_in_browser -- "$@" ;;
        -d|--ddg|-g|--google|-b|--busca|-p|--anonimo) open_in_browser "$@" ;;
    esac
    # Um único argumento com cara de endereço (kde.org, https://…, localhost:8080) também abre direto
    if [ "$#" = 1 ] && printf '%s' "$1" | grep -Eqi '^(https?://[^[:space:]]+|www\.[^[:space:]]+|localhost(:[0-9]+)?(/[^[:space:]]*)?|[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}(:[0-9]+)?(/[^[:space:]]*)?)$'; then
        open_in_browser -- "$1"
    fi
fi

using_llamafile() {
    case " $* " in *" --llamafile "*) return 0 ;; esac
    [ "${KEPLER_LOCAL_BACKEND:-}" = "llamafile" ] && return 0
    grep -q '"local_backend"[[:space:]]*:[[:space:]]*"llamafile"' "$HOME/.voice_assistant/settings.json" 2>/dev/null
}

case " $* " in
    *" -h "*|*" --help "*|*" --quit "*) ;;
    # Com llamafile configurado, não tenta subir o serviço do Ollama
    *) if ! using_llamafile "$@"; then
           if [ "$DESKTOP" = 1 ]; then start_ollama </dev/null >/dev/null & else start_ollama; fi
       fi ;;
esac

if [ "$DESKTOP" = 1 ]; then
    "$SYSTEM_PYTHON" -c 'import PySide6.QtQuickControls2, PySide6.QtWidgets' 2>/dev/null ||
        fail "Falta o PySide6, usado pela janela. Execute $DIR/install.sh de novo, ou use 'kepler' no terminal."
    exec "$SYSTEM_PYTHON" "$DIR/src/desktop/app.py" "$@"
fi
exec "$PYTHON" "$DIR/main.py" "$@"
