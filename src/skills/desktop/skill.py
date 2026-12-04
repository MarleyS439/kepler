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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action
from config.paths import SCRATCH_DIR, SCREENSHOTS_DIR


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
                    "description": "Monitor a ser capturado: '1' (monitor primário/laptop), '2' (segundo monitor/HDMI), 'all' (todos os monitores juntos) ou 'current' (onde o cursor/janela ativa está). O padrão é 'current' ou 'all'.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Pergunta ou instrução sobre o que analisar na tela capturada (usado com 'screenshot').",
                },
                "analyze": {
                    "type": "boolean",
                    "description": "Se verdadeiro, analisa imediatamente o print tirado usando OCR ou visão computacional.",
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
        """Retorna a lista textual de monitores conectados."""
        monitors = self._get_active_monitors()
        if not monitors:
            return "Nenhum monitor ativo detectado ou utilitário 'kscreen-doctor' indisponível."

        lines = [f"🖥️ Monitores Conectados ({len(monitors)} detectados):"]
        for idx, m in enumerate(monitors, 1):
            name = m.get("name", "Desconhecido")
            x, y, w, h = m.get("geometry", (0, 0, 0, 0))
            tag = "Principal" if idx == 1 else "Secundário"
            lines.append(f"• Monitor {idx} ({tag}): {name} | Resolução: {w}x{h} (Posição X={x}, Y={y})")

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
        Captura a tela em segundo plano com suporte a monitor 1, 2 ou todos (fora do KDE, sempre a tela inteira).
        Se analyze=True ou prompt presente, envia o print específico para o pipeline de visão.
        """
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)

        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        monitors = self._get_active_monitors()

        # Determina o modo de captura do monitor
        target_mode = "current"
        crop_box: Optional[Tuple[int, int, int, int]] = None
        mon_label = "atual"

        # Se o usuário especificou monitor por número ou nome
        if monitor in ("1", "mon1", "monitor1", "primeiro", "principal"):
            mon_label = "Monitor 1"
            if len(monitors) >= 1:
                target_mode = "crop"
                x, y, w, h = monitors[0]["geometry"]
                crop_box = (x, y, x + w, y + h)
            else:
                target_mode = "fullscreen"

        elif monitor in ("2", "mon2", "monitor2", "segundo", "secundario", "hdmi"):
            mon_label = "Monitor 2"
            if len(monitors) >= 2:
                target_mode = "crop"
                x, y, w, h = monitors[1]["geometry"]
                crop_box = (x, y, x + w, y + h)
            else:
                return "Aviso: O Monitor 2 não está conectado ou ativo no momento."

        elif monitor in ("all", "todos", "ambos", "telas", "full"):
            mon_label = "Todos os Monitores"
            target_mode = "fullscreen"

        elif not monitor or monitor in ("current", "atual", "ativo"):
            mon_label = "Monitor Ativo"
            target_mode = "current"

        # Caminho final da imagem
        final_filename = f"screenshot_{now_str}_{mon_label.lower().replace(' ', '_')}.png"
        final_path = SCREENSHOTS_DIR / final_filename

        # Execução da captura
        try:
            if target_mode == "current":
                if shutil.which("spectacle"):
                    cmd = ["spectacle", "-b", "-n", "-m", "-o", str(final_path)]
                    subprocess.run(cmd, capture_output=True, text=True, timeout=8)
                if not final_path.exists():
                    self._capture_all(final_path)

            elif target_mode == "fullscreen":
                self._capture_all(final_path)

            elif target_mode == "crop" and crop_box:
                temp_full = SCRATCH_DIR / f"temp_full_{now_str}.png"
                if not self._capture_all(temp_full):
                    return self._NO_CAPTURE

                im = Image.open(temp_full)
                cropped = im.crop(crop_box)
                cropped.save(final_path)
                try:
                    temp_full.unlink()
                except Exception:
                    pass

        except Exception as e:
            return f"Falha na captura de tela: {e}"

        if not final_path.exists() or final_path.stat().st_size == 0:
            return self._NO_CAPTURE

        # Se não for para analisar, confirma o salvamento
        if not analyze and not prompt:
            return (
                f"Captura de tela realizada com sucesso!\n"
                f"• Monitor: {mon_label}\n"
                f"• Salvo em: {final_path}"
            )

        # Análise visual e OCR via VisionSkill
        try:
            from skills.vision.skill import VisionSkill
            vision = VisionSkill()
            analysis_prompt = prompt or f"O que está visível na tela ({mon_label}) do computador?"
            result = vision.execute(action="auto", path=str(final_path), prompt=analysis_prompt)
            return f"📸 Captura de Tela ({mon_label}) Analisada:\n{result}"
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
