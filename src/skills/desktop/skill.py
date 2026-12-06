"""
Skill de Controle de Desktop e Sessão Wayland (Captura, Sessão e Energia).

Permite ao assistente capturar prints de tela em segundo plano,
com suporte a seleção individual de monitores (Monitor 1, Monitor 2, Atual ou Todos),
analisar o conteúdo visualmente via OCR/Vision, bloquear a tela via loginctl
e suspender o computador quando solicitado pelo usuário.
"""

from datetime import datetime
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from PIL import Image

from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action
from config.paths import SCRATCH_DIR, SCREENSHOTS_DIR



# Tempo para a pessoa escolher a área na seleção do Spectacle
SELECT_SECONDS = 120
# Quanto a moldura fica na tela antes da captura (ela some antes, para não sair na imagem)
LOOK_SECONDS = 1.1
_INTERNAL = ("eDP", "LVDS", "DSI")


def is_internal(monitor: Dict[str, Any]) -> bool:
    return str(monitor.get("name", "")).startswith(_INTERNAL)


def describe_monitor(monitor: Dict[str, Any], monitors: List[Dict[str, Any]]) -> str:
    """"tela do notebook, à esquerda", "monitor externo, à direita"..."""
    name = "tela do notebook" if is_internal(monitor) else "monitor externo"
    if sum(is_internal(m) == is_internal(monitor) for m in monitors) > 1 or len(monitors) > 2:
        name = f"monitor {monitors.index(monitor) + 1}"
    if len(monitors) > 1:
        index = monitors.index(monitor)
        name += ", à esquerda" if index == 0 else ", à direita" if index == len(monitors) - 1 else ", no meio"
    return name


_WORDS = (
    (r"\b(?:todos|todas|ambos|ambas|as duas|os dois|all|full|tudo|inteira)\b", lambda ms: ms),
    (r"\b(?:notebook|laptop|interno|interna|embutid[oa]|do note)\b", lambda ms: [m for m in ms if is_internal(m)][:1]),
    (r"\b(?:extern[oa]|hdmi|displayport|dp|tv|outro monitor|segundo monitor|monitor grande)\b", lambda ms: [m for m in ms if not is_internal(m)][:1]),
    (r"\b(?:esquerda|esquerdo)\b", lambda ms: ms[:1]),
    (r"\b(?:direita|direito)\b", lambda ms: ms[-1:]),
    (r"\b(?:principal|primario|primaria)\b", lambda ms: sorted(ms, key=lambda m: m.get("priority", 99))[:1]),
)


def pick_monitors(text: str, monitors: List[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """
    Os monitores que o texto pede. Lista vazia: o texto não fala de nenhum (a pessoa escolhe a área);
    None: fala de um que não existe.
    """
    from actions.intent_router import normalize_input

    folded = normalize_input(text or "")
    if not folded or folded in ("current", "atual", "ativo") or not monitors:
        return []
    by_name = [m for m in monitors if m["name"].lower() in folded]
    if by_name:
        return by_name[:1]
    number = re.fullmatch(r"(?:monitor |tela )?(\d)", folded) or re.search(r"\b(?:monitor|tela) (\d)\b", folded)
    if number:
        index = int(number.group(1)) - 1
        return [monitors[index]] if 0 <= index < len(monitors) else None
    for pattern, choose in _WORDS:
        if re.search(pattern, folded):
            return choose(monitors) or None
    return []


def show_where(monitors: List[Dict[str, Any]]) -> None:
    """Mostra uma moldura nos monitores que vão ser capturados (na janela) e espera ela sumir antes da captura."""
    try:
        from ui import events
    except ImportError:
        return
    if events.emit("looking", outputs=[m["name"] for m in monitors], seconds=LOOK_SECONDS - 0.3):
        time.sleep(LOOK_SECONDS)

class DesktopSkill(Skill):
    """
    Controlador de sessão Wayland, captura de tela multi-monitor e estado do desktop.
    """

    direct_actions = frozenset({"monitors", "lock", "suspend"})

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'desktop'
        """
        return "desktop"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para screenshot multi-monitor, bloqueio e suspensão.
        """
        return (
            "Controla o desktop Linux/Wayland e captura de telas: "
            "'screenshot' para capturar tela em background com suporte a escolha de monitor ('1', '2', 'all'/'todos' ou 'current'/'atual'), "
            "com análise opcional via OCR/Visão quando 'analyze' for true ou houver 'prompt'; "
            "'monitors' para listar monitores conectados e resoluções; "
            "'lock' para bloquear a sessão de tela do usuário; "
            "e 'suspend' para colocar o computador em modo de suspensão."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('screenshot', 'monitors', 'lock', 'suspend', 'info'), monitor, prompt e analyze.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["screenshot", "monitors", "lock", "suspend", "info"],
                    "description": "Ação a executar: 'screenshot' (captura tela), 'monitors' (lista monitores conectados), 'lock' (bloqueia tela), 'suspend' (suspende o sistema) ou 'info' (informações do ambiente gráfico).",
                },
                "monitor": {
                    "type": "string",
                    "description": "Só se o usuário disser qual: 'notebook', 'externo', 'esquerda', 'direita', 'todos' ou o número. "
                                   "Sem ele, o usuário escolhe a área na tela.",
                },
                "prompt": {
                    "type": "string",
                    "description": "O que analisar na captura.",
                },
                "analyze": {
                    "type": "boolean",
                    "description": "Analisa a captura logo em seguida.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa as ações no desktop Wayland/Linux.

        Args:
            **kwargs: Dicionário contendo 'action', 'monitor', 'prompt' e 'analyze'.

        Returns:
            str: Resultado da ação ou análise da tela capturada.
        """
        action = kwargs.get("action", "screenshot").lower()
        monitor = str(kwargs.get("monitor", "")).strip().lower()
        prompt = kwargs.get("prompt", "")
        analyze = kwargs.get("analyze", bool(prompt))

        if action == "screenshot":
            return self._take_screenshot(monitor=monitor, prompt=prompt, analyze=analyze)
        elif action == "monitors":
            return self._list_monitors()
        elif action == "lock":
            return self._lock_session()
        elif action == "suspend":
            return self._suspend_system()
        elif action == "info":
            return self._desktop_info()

        return f"Ação de desktop '{action}' não reconhecida. Use 'screenshot', 'monitors', 'lock', 'suspend' ou 'info'."

    def _get_active_monitors(self) -> List[Dict[str, Any]]:
        """
        Consulta os monitores conectados e ativos via kscreen-doctor.

        Returns:
            List[Dict]: Lista ordenada da esquerda para a direita com metadados dos monitores.
        """
        if not shutil.which("kscreen-doctor"):
            return []

        try:
            res = subprocess.run(["kscreen-doctor", "-o"], capture_output=True, text=True, timeout=5)
            # Remove códigos de escape ANSI
            clean_text = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", res.stdout)
            outputs = []
            current_out: Dict[str, Any] = {}

            for line in clean_text.splitlines():
                m_out = re.match(r"^Output:\s*(\d+)\s+([^\s]+)", line)
                if m_out:
                    if current_out:
                        outputs.append(current_out)
                    current_out = {"id": int(m_out.group(1)), "name": m_out.group(2), "enabled": False}
                elif "enabled" in line:
                    if current_out:
                        current_out["enabled"] = True
                elif re.match(r"^\s*priority\s+(\d+)", line):
                    if current_out:
                        current_out["priority"] = int(re.match(r"^\s*priority\s+(\d+)", line).group(1))
                elif "Geometry:" in line:
                    m_geo = re.search(r"Geometry:\s*(\d+),(\d+)\s+(\d+)x(\d+)", line)
                    if m_geo and current_out:
                        current_out["geometry"] = (
                            int(m_geo.group(1)),
                            int(m_geo.group(2)),
                            int(m_geo.group(3)),
                            int(m_geo.group(4))
                        )

            if current_out:
                outputs.append(current_out)

            active = [o for o in outputs if o.get("enabled", True) and "geometry" in o]
            # Ordena da esquerda para a direita com base na coordenada X
            active.sort(key=lambda o: o["geometry"][0])
            return active
        except Exception:
            return []

    def _list_monitors(self) -> str:
        """Os monitores, da esquerda para a direita, pelo nome que a pessoa usaria."""
        monitors = self._get_active_monitors()
        if not monitors:
            return "Nenhum monitor ativo detectado ou utilitário 'kscreen-doctor' indisponível."
        lines = [f"{len(monitors)} {'monitor conectado' if len(monitors) == 1 else 'monitores conectados'}, da esquerda para a direita:"]
        for index, m in enumerate(monitors, 1):
            _, _, w, h = m["geometry"]
            lines.append(f"{index}. {describe_monitor(m, monitors)}: {w}×{h} ({m['name']})")
        if len(monitors) > 1:
            lines.append("Para capturar um, diga por exemplo \"o que tem na tela da direita?\". Sem dizer qual, você escolhe a área.")
        return "\n".join(lines)

    # Captura da tela inteira em cada ambiente gráfico; o arquivo de destino vai no fim
    _CAPTURE_COMMANDS = (
        ("spectacle", "-b", "-n", "-f", "-o"),
        ("gnome-screenshot", "-f"),
        ("xfce4-screenshooter", "-f", "-s"),
        ("grim",),
    )
    # No Wayland estes só enxergariam uma tela preta
    _CAPTURE_COMMANDS_X11 = (("scrot",), ("maim",), ("import", "-window", "root"))
    _NO_CAPTURE = (
        "Erro: não consegui capturar a tela. Instale o programa do seu ambiente: spectacle (KDE), gnome-screenshot (GNOME), "
        "xfce4-screenshooter (Xfce), grim (Sway e Hyprland) ou scrot (X11)."
    )

    def _capture_monitor(self, chosen: Dict[str, Any], monitors: List[Dict[str, Any]], path: Path) -> bool:
        """Captura tudo e recorta o monitor; a imagem pode ter outra escala que as coordenadas do kscreen."""
        temp_full = SCRATCH_DIR / f"tela_inteira_{datetime.now():%H%M%S%f}.png"
        if not self._capture_all(temp_full):
            return False
        try:
            with Image.open(temp_full) as full:
                right = max(m["geometry"][0] + m["geometry"][2] for m in monitors)
                bottom = max(m["geometry"][1] + m["geometry"][3] for m in monitors)
                scale_x, scale_y = full.width / right, full.height / bottom
                x, y, w, h = chosen["geometry"]
                full.crop((round(x * scale_x), round(y * scale_y), round((x + w) * scale_x), round((y + h) * scale_y))).save(path)
        finally:
            temp_full.unlink(missing_ok=True)
        return True

    def _capture_all(self, path: Path) -> bool:
        """Salva a tela inteira com o primeiro programa instalado que funcionar."""
        commands = self._CAPTURE_COMMANDS + (() if os.getenv("WAYLAND_DISPLAY") else self._CAPTURE_COMMANDS_X11)
        for command in commands:
            if not shutil.which(command[0]):
                continue
            try:
                subprocess.run([*command, str(path)], capture_output=True, timeout=8)
            except (OSError, subprocess.SubprocessError):
                continue
            if path.exists() and path.stat().st_size:
                return True
        return False

    def _take_screenshot(self, monitor: str = "", prompt: str = "", analyze: bool = False) -> str:
        """
        Captura a tela. Com um monitor dito pela pessoa (no pedido ou na pergunta), uma moldura mostra nele, por um instante,
        onde o Kepler vai olhar; sem isso, ela mesma escolhe a área com a seleção do Spectacle (Esc cancela).
        Se analyze=True ou prompt presente, envia a captura para o pipeline de visão.
        """
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        monitors = self._get_active_monitors()
        chosen = pick_monitors(monitor, monitors) or ([] if monitor else pick_monitors(prompt, monitors))
        if chosen is None:
            return "Não achei esse monitor. " + self._list_monitors()
        final_path = SCREENSHOTS_DIR / f"captura_{datetime.now():%Y%m%d_%H%M%S}.png"

        try:
            if chosen:
                mon_label = " e ".join(describe_monitor(m, monitors) for m in chosen) if len(chosen) < len(monitors) or len(monitors) == 1 \
                    else "todas as telas"
                show_where(chosen)
                if len(chosen) == len(monitors):
                    captured = self._capture_all(final_path)
                else:
                    captured = self._capture_monitor(chosen[0], monitors, final_path)
                if not captured:
                    return self._NO_CAPTURE
            elif shutil.which("spectacle") and os.getenv("WAYLAND_DISPLAY") or shutil.which("spectacle") and os.getenv("DISPLAY"):
                mon_label = "a área que você escolheu"
                try:
                    subprocess.run(["spectacle", "-b", "-n", "-r", "-o", str(final_path)], capture_output=True, timeout=SELECT_SECONDS)
                except subprocess.TimeoutExpired:
                    return "Ninguém escolheu a área a tempo, então não capturei nada."
                if not final_path.exists():
                    return "Captura cancelada: nenhuma área escolhida."
            else:
                mon_label = "a tela inteira"
                if not self._capture_all(final_path):
                    return self._NO_CAPTURE
        except Exception as e:
            return f"Falha na captura de tela: {e}"

        if not final_path.exists() or final_path.stat().st_size == 0:
            return self._NO_CAPTURE

        # Se não for para analisar, confirma o salvamento
        if not analyze and not prompt:
            return f"Capturei {mon_label} e salvei em {final_path}"

        # Análise visual e OCR via VisionSkill
        try:
            from skills.vision.skill import VisionSkill
            vision = VisionSkill()
            analysis_prompt = prompt or "O que está visível na tela do computador?"
            result = vision.execute(action="auto", path=str(final_path), prompt=analysis_prompt)
            return f"Capturei {mon_label} (salvo em {final_path}). O que há nela:\n{result}"
        except Exception as e:
            return f"Captura realizada em {final_path}, mas ocorreu erro ao analisar: {e}"

    def _lock_session(self) -> str:
        """Bloqueia a sessão gráfica ativa via loginctl."""
        if not shutil.which("loginctl"):
            return "Utilitário 'loginctl' não encontrado para bloquear a sessão."

        try:
            subprocess.run(["loginctl", "lock-session"], check=True, timeout=5)
            return "Sessão de usuário bloqueada com sucesso."
        except Exception as e:
            return f"Erro ao bloquear sessão: {e}"

    def _suspend_system(self) -> str:
        """Suspende o computador via systemctl."""
        if not shutil.which("systemctl"):
            return "Utilitário 'systemctl' não encontrado para suspender o sistema."
        if not confirm_user_action("desktop:suspend", "Suspender o computador agora"):
            audit_log("desktop", "suspend", "systemctl suspend", "DENIED_BY_USER")
            return "🛡️ Autorização Negada: A suspensão do computador foi cancelada."
        audit_log("desktop", "suspend", "systemctl suspend", "ALLOWED")

        try:
            subprocess.run(["systemctl", "suspend"], check=True, timeout=5)
            return "Comando de suspensão enviado com sucesso. O sistema está entrando em modo de espera."
        except Exception as e:
            return f"Erro ao suspender sistema: {e}"

    def _desktop_info(self) -> str:
        """Retorna informações da sessão gráfica atual e monitores."""
        session_type = os.environ.get("XDG_SESSION_TYPE", "desconhecido")
        current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "desconhecido")
        wayland_display = os.environ.get("WAYLAND_DISPLAY", "nenhum")
        monitors = self._get_active_monitors()

        return (
            f"Ambiente Gráfico Atual:\n"
            f"• Desktop: {current_desktop}\n"
            f"• Tipo de Sessão: {session_type}\n"
            f"• Display Wayland: {wayland_display}\n"
            f"• Monitores Ativos: {len(monitors)}"
        )
