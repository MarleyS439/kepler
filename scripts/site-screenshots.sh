#!/usr/bin/env bash
# Gera docs/screenshots/*.png com a janela real do Kepler, em Breeze claro e escuro.
# Usa uma pasta pessoal temporária, então nenhum dado seu aparece nas capturas.
# Precisa do Ollama rodando com o modelo padrão. Leva uns três minutos.
set -u
ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
OUT="$ROOT/docs/screenshots"
mkdir -p "$OUT"
for scheme in BreezeLight BreezeDark; do
    T=$(mktemp -d)
    mkdir -p "$T/.config" "$T/.local/share" "$T/.cache" "$T/run"
    chmod 700 "$T/run"
    icons=breeze; suffix=""
    if [ "$scheme" = BreezeDark ]; then icons=breeze-dark; suffix="-dark"; fi
    {
        cat "/usr/share/color-schemes/$scheme.colors"
        printf '\n[Icons]\nTheme=%s\n\n[General]\nColorScheme=%s\n\n[KDE]\nwidgetStyle=Breeze\n' "$icons" "$scheme"
    } > "$T/.config/kdeglobals"
    env -i HOME="$T" PATH=/usr/bin:/bin USER="$USER" LANG=pt_BR.UTF-8 \
        XDG_CONFIG_HOME="$T/.config" XDG_DATA_HOME="$T/.local/share" XDG_CACHE_HOME="$T/.cache" XDG_RUNTIME_DIR="$T/run" \
        QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME=kde KP_WAIT="${KP_WAIT:-70000}" \
        dbus-run-session -- /usr/bin/python3 "$ROOT/scripts/site_capture.py" "$ROOT" "$OUT" "$suffix" 2>/dev/null | grep '^saved'
    rm -rf "$T" 2>/dev/null
done
for f in "$OUT"/*.png; do command -v magick >/dev/null && magick "$f" -strip "$f"; done
