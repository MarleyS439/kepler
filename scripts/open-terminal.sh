#!/usr/bin/env bash
# Executa um comando em uma janela nova do terminal instalado, seja qual for o ambiente gráfico.
# Uso: open-terminal.sh comando [argumentos]
# OPEN_TERMINAL_ICON e OPEN_TERMINAL_TITLE dão à janela um ícone e um título próprios, onde o terminal permite.

has() { command -v "$1" >/dev/null 2>&1; }

# Valem só para esta janela: o comando aberto nela não deve repassá-los
icon="${OPEN_TERMINAL_ICON:-}" title="${OPEN_TERMINAL_TITLE:-}"
unset OPEN_TERMINAL_ICON OPEN_TERMINAL_TITLE

if [ -n "${TERMINAL:-}" ] && has "$TERMINAL"; then
    case "$(basename "$TERMINAL")" in
        gnome-terminal|ptyxis|kgx|kitty|foot|wezterm|xfce4-terminal|mate-terminal) ;;
        *) exec "$TERMINAL" -e "$@" ;;
    esac
fi
# O preferido do usuário, quando o ambiente oferece esse padrão
has xdg-terminal-exec && exec xdg-terminal-exec "$@"

case "${XDG_CURRENT_DESKTOP:-}" in
    *KDE*) order="konsole" ;;
    *GNOME*) order="ptyxis gnome-terminal kgx" ;;
    *XFCE*) order="xfce4-terminal" ;;
    *MATE*) order="mate-terminal" ;;
    *) order="" ;;
esac
for terminal in ${TERMINAL:-} $order konsole gnome-terminal ptyxis kgx xfce4-terminal mate-terminal tilix \
    alacritty kitty foot wezterm ghostty x-terminal-emulator xterm; do
    has "$terminal" || continue
    case "$(basename "$terminal")" in
        konsole)
            profile=()
            [ -n "$icon" ] && profile+=(-p "Icon=$icon")
            [ -n "$title" ] && profile+=(-p "TabTitleFormat=$title" -p "LocalTabTitleFormat=$title")
            exec konsole --qwindowgeometry 1020x680 "${profile[@]}" -e "$@" ;;
        gnome-terminal|ptyxis|kgx) exec "$terminal" -- "$@" ;;
        xfce4-terminal|mate-terminal) exec "$terminal" -x "$@" ;;
        kitty|foot) exec "$terminal" "$@" ;;
        wezterm) exec wezterm start -- "$@" ;;
        *) exec "$terminal" -e "$@" ;;
    esac
done

has notify-send && notify-send "Kepler" "Nenhum terminal encontrado. Abra um e execute: $1"
echo "Nenhum terminal gráfico encontrado." >&2
exit 1
