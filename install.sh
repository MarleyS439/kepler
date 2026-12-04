#!/usr/bin/env bash
# Instala o assistente em qualquer Linux com glibc (x86_64 ou ARM de 64 bits).
#
#   curl -fsSL https://raw.githubusercontent.com/MarleyS439/voice-assistant/master/install.sh | bash
#
# Pode ser executado de novo para atualizar ou para concluir uma instalação interrompida.
set -euo pipefail

REPO_TARBALL="${JARVIS_TARBALL:-https://github.com/MarleyS439/voice-assistant/archive/refs/heads/master.tar.gz}"
VOICE_URL="https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/cadu/medium"
VOICE="pt_BR-cadu-medium"
PYTHON_VERSION="3.13"
DEFAULT_MODEL="qwen2.5:3b-instruct"
SMALL_MODEL="qwen2.5:1.5b-instruct"

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
TARGET="${JARVIS_HOME:-$DATA_HOME/voice-assistant}"
VOICES="$HOME/.local/share/piper-voices"
COMMAND="$HOME/.local/bin/jarvis"
DESKTOP_FILE="$DATA_HOME/applications/jarvis-assistente.desktop"

MODEL="${OLLAMA_MODEL:-}"
MODEL_EXPLICIT="$MODEL"
WITH_MODEL=1 WITH_AUDIO=1 ASSUME_YES=0 DRY_RUN=0
WARNINGS=()
TMP=""

if [ -t 1 ]; then B=$'\e[1m' BLUE=$'\e[34m' GREEN=$'\e[32m' YELLOW=$'\e[33m' RED=$'\e[31m' R=$'\e[0m'; else B='' BLUE='' GREEN='' YELLOW='' RED='' R=''; fi

step() { printf '\n%s▸ %s%s\n' "$B$BLUE" "$1" "$R"; }
info() { printf '  %s\n' "$1"; }
warn() { printf '  %s! %s%s\n' "$YELLOW" "$1" "$R"; WARNINGS+=("$1"); }
die() { printf '\n%s✗ %s%s\n' "$RED" "$1" "$R" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }
# Com pipefail, 'comando | grep -q' falha quando o grep encontra cedo e fecha o pipe
contains() { grep -qi -- "$2" <<<"$1"; }
fetch() { curl -fL --retry 3 --connect-timeout 20 "$@"; }

usage() {
    cat <<TXT
Instala ou atualiza o assistente Jarvis.

Uso: ./install.sh [opções]

  -t, --text        só texto: sem voz, microfone nem transcrição
  -m, --model NOME  modelo do Ollama (padrão: $DEFAULT_MODEL, ou $SMALL_MODEL com pouca RAM)
      --no-model    não instala o Ollama nem baixa o modelo
      --dir PASTA   onde instalar (padrão: $TARGET)
  -y, --yes         não pede confirmação
      --dry-run     mostra o que seria feito e sai
  -h, --help        esta ajuda
TXT
}

parse_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            -t|--text) WITH_AUDIO=0 ;;
            -m|--model) [ -n "${2:-}" ] || die "Informe o nome do modelo depois de $1."; MODEL="$2" MODEL_EXPLICIT="$2"; shift ;;
            --no-model) WITH_MODEL=0 ;;
            --dir) [ -n "${2:-}" ] || die "Informe a pasta depois de $1."; TARGET="$(realpath -m -- "$2")"; shift ;;
            -y|--yes) ASSUME_YES=1 ;;
            --dry-run) DRY_RUN=1 ;;
            -h|--help) usage; exit 0 ;;
            *) usage >&2; die "Opção desconhecida: $1" ;;
        esac
        shift
    done
}

confirm() {
    [ "$ASSUME_YES" = 1 ] && return 0
    # Com 'curl | bash' a entrada padrão é o próprio script; a resposta vem do terminal
    local answer
    if ! { exec 3</dev/tty; } 2>/dev/null; then
        die "Sem terminal para confirmar. Use --yes para instalar sem perguntas."
    fi
    printf '\n%s [S/n] ' "$1"
    read -r answer <&3 || answer=n
    exec 3<&-
    case "$answer" in ''|[sSyY]*) return 0 ;; *) return 1 ;; esac
}

# ---- sistema

check_system() {
    [ "$(uname -s)" = Linux ] || die "Este instalador é só para Linux."
    case "$(uname -m)" in
        x86_64|aarch64|arm64) ;;
        *) die "Processador não suportado: $(uname -m). É preciso x86_64 ou ARM de 64 bits." ;;
    esac
    if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
        die "Execute sem sudo. O instalador pede a senha só quando precisar."
    fi
    # shellcheck disable=SC1090
    OS_NAME="$(. "${JARVIS_OS_RELEASE:-/etc/os-release}" 2>/dev/null && echo "${PRETTY_NAME:-$NAME}" || echo Linux)"
    if [ -e /etc/NIXOS ]; then
        die "O NixOS não executa os programas prontos que o assistente usa. Instale dentro de um distrobox com Debian ou Fedora."
    fi
    if contains "$(ldd --version 2>&1 || true)" musl; then
        die "$OS_NAME usa musl, e as bibliotecas de voz só existem para glibc. Instale dentro de um distrobox com Debian ou Fedora."
    fi
    has curl || [ -n "$(detect_pm)" ] || die "Instale o 'curl' e execute de novo."
}

detect_pm() {
    # Em sistemas imutáveis (Silverblue, Bazzite, SteamOS) a raiz não aceita pacotes pela via comum
    [ -e /run/ostree-booted ] && return 0
    local tool
    for tool in apt-get dnf zypper pacman xbps-install; do
        if has "$tool"; then echo "$tool"; return 0; fi
    done
}

as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif has sudo; then sudo "$@"
    elif has doas; then doas "$@"
    else return 127
    fi
}

can_be_root() { [ "$(id -u)" = 0 ] || has sudo || has doas; }

# Nome do pacote de cada recurso, por gerenciador
package() {
    case "$PM:$1" in
        apt-get:portaudio|zypper:portaudio) echo libportaudio2 ;;
        *:portaudio) echo portaudio ;;
        pacman:pulse) echo libpulse ;;
        *:pulse) echo pulseaudio-utils ;;
        dnf:ocr) echo tesseract tesseract-langpack-por ;;
        zypper:ocr) echo tesseract-ocr tesseract-ocr-traineddata-por ;;
        pacman:ocr) echo tesseract tesseract-data-por ;;
        *:ocr) echo tesseract-ocr tesseract-ocr-por ;;
        apt-get:notify) echo libnotify-bin ;;
        zypper:notify) echo libnotify-tools ;;
        *:notify) echo libnotify ;;
        *) echo "$1" ;;
    esac
}

# Só entra na lista o que ainda falta no sistema
missing_packages() {
    need() { package "$1" | tr ' ' '\n'; }
    has curl || need curl
    has tar || need tar
    has gzip || need gzip
    if [ "$INSTALL_OLLAMA" = 1 ]; then
        if [ "$PM" = pacman ]; then need ollama; else has zstd || need zstd; fi
    fi
    if [ "$WITH_AUDIO" = 1 ]; then
        contains "$(ldconfig -p 2>/dev/null || true)" libportaudio || need portaudio
        has pw-play || has paplay || need pulse
    fi
    contains "$(tesseract --list-langs 2>/dev/null || true)" '^por$' || need ocr
    has notify-send || need notify
    has xdg-open || need xdg-utils
    if [ "${XDG_SESSION_TYPE:-}" = x11 ]; then
        has xclip || need xclip
    else
        has wl-copy || need wl-clipboard
    fi
}

pm_install() {
    case "$PM" in
        apt-get) as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@" ;;
        dnf) as_root dnf install -y "$@" ;;
        zypper) as_root zypper --non-interactive install --no-recommends "$@" ;;
        pacman) as_root pacman -S --needed --noconfirm "$@" ;;
        xbps-install) as_root xbps-install -y "$@" ;;
    esac </dev/null
}

install_packages() {
    [ "${#PACKAGES[@]}" -gt 0 ] || { info "Nada a instalar."; return; }
    if [ -z "$PM" ]; then
        warn "Não sei instalar pacotes neste sistema. Para ter todos os recursos, instale você mesmo o equivalente a: ${PACKAGES[*]}"
        return
    fi
    if ! can_be_root; then
        warn "Sem sudo. Peça a um administrador para instalar: ${PACKAGES[*]}"
        return
    fi
    case "$PM" in
        apt-get) as_root apt-get update </dev/null || warn "Não consegui atualizar a lista de pacotes." ;;
        xbps-install) as_root xbps-install -S </dev/null || true ;;
        # No Arch, instalar com a lista nova sem atualizar o sistema pode quebrá-lo; só baixa se não houver lista nenhuma
        pacman) compgen -G "/var/lib/pacman/sync/*.db" >/dev/null || as_root pacman -Syu --noconfirm </dev/null || true ;;
    esac
    if ! pm_install "${PACKAGES[@]}"; then
        # Um nome que não existe nesta versão não pode impedir os outros
        info "Tentando um pacote por vez."
        local name failed=()
        for name in "${PACKAGES[@]}"; do pm_install "$name" || failed+=("$name"); done
        if [ "${#failed[@]}" -gt 0 ]; then
            warn "Não consegui instalar: ${failed[*]}$([ "$PM" = pacman ] && echo ". Atualize o sistema com 'sudo pacman -Syu' e tente de novo")"
        fi
    fi
    hash -r
}

# ---- Ollama

ollama_up() { curl -s -m 3 -o /dev/null "http://localhost:11434/api/version"; }

start_ollama() {
    ollama_up && return 0
    if [ -d /run/systemd/system ] && systemctl cat ollama.service >/dev/null 2>&1; then
        as_root systemctl enable --now ollama || true
    elif has ollama; then
        mkdir -p "$HOME/.voice_assistant"
        nohup ollama serve >"$HOME/.voice_assistant/ollama.log" 2>&1 </dev/null &
    fi
    local _
    for _ in $(seq 30); do ollama_up && return 0; sleep 1; done
    return 1
}

install_ollama() {
    if [ "$INSTALL_OLLAMA" = 1 ] && ! has ollama; then
        if ! can_be_root; then
            warn "O Ollama precisa de sudo para ser instalado. Veja https://ollama.com/download/linux"
            return
        fi
        info "Usando o instalador oficial (ollama.com)."
        fetch -sS -o "$TMP/ollama.sh" https://ollama.com/install.sh
        sh "$TMP/ollama.sh" </dev/null || { warn "A instalação do Ollama falhou. Veja https://ollama.com/download/linux"; return; }
        hash -r
    fi
    if ! start_ollama; then
        warn "O Ollama não respondeu. Inicie-o e execute: ollama pull $MODEL"
        return
    fi
    ollama pull "$MODEL" || warn "Não consegui baixar o modelo. Tente depois: ollama pull $MODEL"
}

# ---- assistente

copy_code() {
    local source="$SCRIPT_DIR"
    if [ -z "$source" ]; then
        info "Baixando do GitHub."
        fetch -sS -o "$TMP/code.tar.gz" "$REPO_TARBALL"
        mkdir "$TMP/code"
        tar -xzf "$TMP/code.tar.gz" -C "$TMP/code" --strip-components=1
        source="$TMP/code"
    fi
    if [ "$IN_PLACE" = 1 ]; then info "O código já está em $TARGET."; return; fi
    mkdir -p "$TARGET/scripts"
    # Marca a pasta como criada pelo instalador; sem isso o desinstalador não a apaga
    touch "$TARGET/.jarvis-install"
    rm -rf "$TARGET/src" "$TARGET/piper-worker"
    cp -r "$source/src" "$source/piper-worker" "$TARGET/"
    find "$TARGET/src" -name __pycache__ -type d -prune -exec rm -rf {} +
    cp "$source"/{main.py,requirements.txt,README.md,LICENSE,LICENCAS-DE-TERCEIROS.md,run.sh,start_terminal.sh,install.sh,uninstall.sh} "$TARGET/"
    cp "$source/scripts/open-terminal.sh" "$TARGET/scripts/"
    chmod +x "$TARGET"/*.sh "$TARGET/scripts/open-terminal.sh"
    info "Código em $TARGET"
}

setup_python() {
    local uv
    if has uv; then
        uv="$(command -v uv)"
    else
        uv="$TARGET/.tools/uv"
        if [ ! -x "$uv" ]; then
            info "Baixando o uv, que traz o Python certo sem mexer no do sistema."
            fetch -sS -o "$TMP/uv.sh" https://astral.sh/uv/install.sh
            UV_UNMANAGED_INSTALL="$TARGET/.tools" sh "$TMP/uv.sh" -q </dev/null
        fi
        # Tudo dentro da pasta do assistente, para a desinstalação não deixar restos
        export UV_CACHE_DIR="${UV_CACHE_DIR:-$TARGET/.cache}" UV_PYTHON_INSTALL_DIR="$TARGET/.python"
    fi
    if ! "$TARGET/.venv/bin/python" -c '' 2>/dev/null; then
        rm -rf "$TARGET/.venv"
        "$uv" venv --quiet --python-preference only-managed --python "$PYTHON_VERSION" "$TARGET/.venv"
    fi
    UV_HTTP_TIMEOUT=120 "$uv" pip install --python "$TARGET/.venv/bin/python" -r "$TARGET/requirements.txt"
    rm -rf "$TARGET/.cache"
}

download_voice() {
    mkdir -p "$VOICES"
    local file
    for file in "$VOICE.onnx.json" "$VOICE.onnx"; do
        [ -s "$VOICES/$file" ] && continue
        # Um download interrompido não pode passar por arquivo completo
        if fetch -o "$VOICES/$file.part" "$VOICE_URL/$file"; then
            mv "$VOICES/$file.part" "$VOICES/$file"
        else
            rm -f "$VOICES/$file.part"
            warn "Não consegui baixar a voz. Execute o instalador de novo para tentar outra vez."
            return
        fi
    done
    info "Baixando o modelo de transcrição (145 MB)."
    HF_HUB_DISABLE_XET=1 "$TARGET/.venv/bin/python" -c \
        'import os; from faster_whisper.utils import download_model; download_model(os.getenv("WHISPER_MODEL_SIZE", "base"))' ||
        warn "O modelo de transcrição será baixado na primeira vez que você falar."
}

save_model() {
    # Só registra a escolha quando ela difere do padrão e o usuário ainda não escolheu outro pelo /modelo
    (cd "$TARGET/src" && EXPLICIT="$MODEL_EXPLICIT" "$TARGET/.venv/bin/python" - "$MODEL" "$DEFAULT_MODEL" <<'PY'
import os, sys
sys.path.insert(0, ".")
from core import settings
model, default = sys.argv[1:]
saved = settings.load().get("model")
if os.environ["EXPLICIT"] or (model != default and not saved):
    settings.save(model=model)
PY
    )
}

create_launchers() {
    mkdir -p "$(dirname "$COMMAND")" "$(dirname "$DESKTOP_FILE")"
    if [ -e "$COMMAND" ] && ! grep -q "criado pelo instalador do Jarvis" "$COMMAND" 2>/dev/null; then
        warn "$COMMAND já existe e é de outro programa. Use $TARGET/run.sh"
    else
        {
            echo '#!/usr/bin/env bash'
            echo '# criado pelo instalador do Jarvis'
            [ "$WITH_AUDIO" = 1 ] || echo '[ $# -gt 0 ] || set -- --text'
            printf 'exec %q "$@"\n' "$TARGET/run.sh"
        } >"$COMMAND"
        chmod +x "$COMMAND"
    fi
    local mode=""
    [ "$WITH_AUDIO" = 1 ] || mode=" --text"
    cat >"$DESKTOP_FILE" <<TXT
[Desktop Entry]
Type=Application
Name=Jarvis
Comment=Assistente de voz e texto que roda no seu computador
Exec="$TARGET/start_terminal.sh"$mode
Icon=audio-input-microphone
Terminal=false
Categories=Utility;
TXT
}

verify() {
    local python="$TARGET/.venv/bin/python" output
    # Responde sem o modelo de IA: testa só o assistente
    output="$(timeout 120 "$python" "$TARGET/main.py" "que horas são?" 2>&1 </dev/null)" || true
    case "$output" in
        *"Agora são"*) info "O assistente responde." ;;
        *) printf '%s\n' "$output" | tail -n 15; die "O assistente não iniciou. A mensagem acima mostra o motivo." ;;
    esac
    [ "$WITH_AUDIO" = 1 ] || return 0
    if "$python" -c 'import faster_whisper, sounddevice' 2>/dev/null; then
        info "Voz e microfone disponíveis."
    else
        warn "O microfone não vai funcionar: falta a biblioteca PortAudio. O modo texto funciona."
    fi
}

# ---- roteiro

choose_model() {
    RAM_GB=$(awk '/^MemTotal/ {printf "%d", $2 / 1000000 + 0.5}' /proc/meminfo)
    if [ -z "$MODEL" ]; then
        if [ "$RAM_GB" -lt 6 ]; then MODEL="$SMALL_MODEL"; else MODEL="$DEFAULT_MODEL"; fi
    fi
}

show_plan() {
    printf '%sInstalação do Jarvis%s\n\n' "$B" "$R"
    info "Sistema:   $OS_NAME, $(uname -m), $RAM_GB GB de RAM"
    info "Pasta:     $TARGET"
    if [ "${#PACKAGES[@]}" -gt 0 ]; then
        info "Pacotes:   ${PACKAGES[*]}${PM:+ (com $PM, pede a senha)}"
    else
        info "Pacotes:   nenhum, o sistema já tem tudo"
    fi
    info "Python:    $PYTHON_VERSION próprio, só para o assistente (cerca de 400 MB de download)"
    [ "$WITH_AUDIO" = 0 ] || info "Voz:       $VOICE e transcrição (cerca de 210 MB)"
    if [ "$WITH_MODEL" = 0 ]; then
        info "Modelo:    não será instalado"
    elif [ -n "${OLLAMA_URL:-}" ]; then
        info "Modelo:    servidor já configurado em OLLAMA_URL"
    else
        [ "$INSTALL_OLLAMA" = 0 ] || info "Ollama:    será instalado$([ "$PM" = pacman ] || echo " (cerca de 1,7 GB)")"
        info "Modelo:    $MODEL (1 a 2 GB)"
    fi
    info "Atalhos:   comando 'jarvis' e item no menu de aplicativos"
    info "Licença:   gratuito para uso pessoal; ao continuar, você aceita os termos do arquivo LICENSE"
}

check_space() {
    local dir="$TARGET" free
    while [ ! -d "$dir" ]; do dir="$(dirname "$dir")"; done
    free=$(df -Pm "$dir" | awk 'NR == 2 {print $4}')
    [ "$free" -ge 2500 ] || die "Espaço insuficiente em $dir: há $free MB livres e são necessários 2500 MB."
    if [ "$WITH_MODEL" = 1 ] && [ -z "${OLLAMA_URL:-}" ]; then
        free=$(df -Pm /usr | awk 'NR == 2 {print $4}')
        [ "$free" -ge 6000 ] || [ "$INSTALL_OLLAMA" = 0 ] || warn "Há só $free MB livres em /usr; o Ollama e o modelo ocupam cerca de 6000 MB."
    fi
}

main() {
    # No Debian o ldconfig fica fora do PATH dos usuários comuns
    has ldconfig || PATH="$PATH:/usr/sbin:/sbin"
    parse_args "$@"
    check_system
    PM="$(detect_pm)"
    choose_model

    # Executado de dentro do projeto, usa esses arquivos; com 'curl | bash', baixa do GitHub
    SCRIPT_DIR=""
    if [ -f "${BASH_SOURCE[0]:-}" ]; then
        SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
        [ -f "$SCRIPT_DIR/main.py" ] && [ -d "$SCRIPT_DIR/src" ] || SCRIPT_DIR=""
    fi
    IN_PLACE=0
    if [ -d "$TARGET" ]; then
        TARGET="$(cd "$TARGET" && pwd -P)"
        if [ "$TARGET" = "$SCRIPT_DIR" ]; then
            IN_PLACE=1
        elif [ ! -e "$TARGET/.jarvis-install" ] && [ -n "$(ls -A "$TARGET")" ]; then
            die "$TARGET já existe e tem outros arquivos. Escolha outra pasta com --dir."
        fi
    fi

    INSTALL_OLLAMA=0
    if [ "$WITH_MODEL" = 1 ] && [ -z "${OLLAMA_URL:-}" ] && ! has ollama && ! ollama_up; then INSTALL_OLLAMA=1; fi
    mapfile -t PACKAGES < <(missing_packages)

    show_plan
    [ "$DRY_RUN" = 0 ] || return 0
    check_space
    confirm "Continuar?" || { echo "Nada foi alterado."; return 0; }

    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    trap 'printf "\n%s✗ A instalação parou. Corrija o problema acima e execute de novo: ela continua de onde parou.%s\n" "$RED" "$R" >&2' ERR

    step "Pacotes do sistema"
    install_packages
    has curl || die "O 'curl' é indispensável e não foi instalado."
    step "Código do assistente"
    copy_code
    step "Python e bibliotecas"
    setup_python
    if [ "$WITH_AUDIO" = 1 ]; then
        step "Voz"
        download_voice
    fi
    if [ "$WITH_MODEL" = 1 ] && [ -z "${OLLAMA_URL:-}" ]; then
        step "Modelo de IA"
        install_ollama
    fi
    [ "$WITH_MODEL" = 0 ] || save_model
    create_launchers
    step "Verificação"
    verify

    printf '\n%s✓ Pronto.%s ' "$B$GREEN" "$R"
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) echo "Abra com: ${B}jarvis${R}" ;;
        *) echo "Abra com: ${B}$COMMAND${R}"; info "Para usar só 'jarvis', inclua ~/.local/bin no PATH do seu shell." ;;
    esac
    info "Para remover: $TARGET/uninstall.sh"
    if [ "${#WARNINGS[@]}" -gt 0 ]; then
        printf '\n%sFicou pendente:%s\n' "$YELLOW" "$R"
        printf '  - %s\n' "${WARNINGS[@]}"
    fi
}

# Tudo em funções: um download interrompido não executa meio script
main "$@"
