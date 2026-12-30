"""
Módulo do Registro Central de Habilidades (Skill Registry).

Armazena as instâncias de cada ferramenta disponível, converte seus schemas
para a especificação oficial de Function Calling da API do Ollama e gerencia
a execução segura com respeito ao modo Offline.
"""

import copy
import re
import time
from typing import Any, Dict, List, Optional

from core import feedback
from skills import policy
from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action
from skills.browser.skill import BrowserSkill
from skills.weather.skill import WeatherSkill
from skills.news.skill import NewsSkill
from skills.application.skill import ApplicationsSkill
from skills.filesystem.skill import FileSystemSkill
from skills.terminal.skill import TerminalSkill
from skills.memory.skill import MemorySkill
from skills.document.skill import DocumentSkill
from skills.knowledge.skill import KnowledgeSkill
from skills.vision.skill import VisionSkill
from skills.timer.skill import TimerSkill
from skills.network.skill import NetworkSkill
from skills.clipboard.skill import ClipboardSkill
from skills.notify.skill import NotifySkill
from skills.docker.skill import DockerSkill
from skills.ports.skill import PortsSkill
from skills.desktop.skill import DesktopSkill
from skills.gemini.skill import GeminiSkill
from skills.maps.skill import MapsSkill
from skills.media.skill import MediaSkill
from skills.nextcloud.skill import NextcloudSkill
from skills.ktasks.skill import KTasksSkill
from skills.eyes.skill import EyesSkill
from skills.song.skill import SongSkill
from skills.image.skill import ImageSkill
from skills.plot.skill import PlotSkill
from skills.konstela.skill import KonstelaSkill
from skills.android.skill import AndroidSkill


# Partes das descrições de parâmetros que não ajudam o modelo a preencher o valor
_DESCRIPTION_NOISE = re.compile(
    r"\s*\((?:opcional|padr[ãa]o)[^)]*\)|\s*Padr[ãa]o:[^.]*\.?|\s*\(?quando (?:a )?(?:a[çc][ãa]o|action) ?(?:for|=)[^).]*\)?|"
    r"\s*\(usado com [^)]*\)|\s*Suporta ~\.",
    re.IGNORECASE,
)


def _brief_description(text: str) -> str:
    """Descrição de parâmetro sem 'padrão', 'opcional' e afins."""
    return " ".join(_DESCRIPTION_NOISE.sub("", text).split()).strip()


class SkillRegistry:
    """
    Registro e orquestrador de skills disponíveis no assistente.
    """

    def __init__(self) -> None:
        """Inicializa o dicionário interno de ferramentas e cadastra as skills padrão."""
        self._skills: Dict[str, Skill] = {}
        self._register_defaults()

    def register(self, skill: Skill) -> None:
        """
        Registra uma nova instância de skill no catálogo.

        Args:
            skill: Instância de uma subclasse de Skill.
        """
        self._skills[skill.name] = skill

    def unregister(self, name: str) -> None:
        """Tira uma habilidade do catálogo (as de servidores MCP desconectados)."""
        self._skills.pop(name, None)

    def get(self, name: str) -> Optional[Skill]:
        """
        Recupera uma skill pelo seu identificador.

        Args:
            name: Nome identificador da skill (ex: 'filesystem').

        Returns:
            Optional[Skill]: Instância encontrada ou None.
        """
        return self._skills.get(name)

    def all(self) -> List[Skill]:
        """
        Retorna a lista de todas as skills registradas.

        Returns:
            List[Skill]: Lista contendo todas as instâncias cadastradas.
        """
        return list(self._skills.values())

    def _execute(self, skill_name: str, **kwargs: Any) -> Any:
        """
        Executa uma skill, respeitando o modo offline e as permissões dadas pelo usuário, com captura de exceções.

        Args:
            skill_name: Nome da ferramenta a ser chamada.
            **kwargs: Parâmetros enviados pelo modelo de IA.

        Returns:
            Any: Resultado da execução ou mensagem amigável de erro/bloqueio.
        """
        from config import config
        if config.KONSTELA_MODE and skill_name not in config.KONSTELA_SKILLS:
            return "No modo navegador do Konstela, apenas ações do navegador e pesquisa na web estão ativas."
        if config.CODE_MODE and skill_name not in config.CODE_SKILLS:
            return "No modo Kepler Code, apenas ferramentas de código, arquivos, terminal e pesquisa estão ativas."
        if config.OFFLINE_MODE and skill_name in config.ONLINE_SKILLS:
            return (
                f"Aviso: A ferramenta '{skill_name}' está desativada no momento "
                "porque o assistente está operando em MODO OFFLINE (100% local)."
            )

        skill = self.get(skill_name)
        if not skill:
            return f"Erro: Skill '{skill_name}' não encontrada."
        if not skill.available():
            return skill.unavailable_reason or f"Aviso: '{skill_name}' está desligada. Para ligar, use /{skill_name} on."
        refusal = self._refusal(skill_name, kwargs)
        if refusal:
            return refusal
        call_kwargs = dict(kwargs)
        if config.CODE_MODE and skill_name in ("terminal", "filesystem"):
            call_kwargs["_code_approved"] = True
        try:
            return skill.execute(**call_kwargs)
        except Exception as e:
            return f"Erro ao executar {skill_name}: {e}"

    def execute(self, skill_name: str, **kwargs: Any) -> Any:
        """Executa uma skill e anota como ela terminou, para o registro de funcionamento. Argumentos e retorno como em _execute."""
        started = time.monotonic()
        result = self._execute(skill_name, **kwargs)
        feedback.note_call(skill_name, kwargs, result, time.monotonic() - started)
        return result

    @staticmethod
    def _refusal(name: str, args: Dict[str, Any]) -> str:
        """Aplica a permissão escolhida pelo usuário (e a política do modo Kepler Code)."""
        from config import config

        action = str(args.get("action") or "")
        level = policy.level(name, action)
        title = policy.info(name).title
        label = f"{name}:{action}" if action else name

        # Política dedicada do Kepler Code (plan / auto-edit / ask com diff colorido)
        diff_preview = ""
        force_confirm = False
        if config.CODE_MODE and level != policy.OFF:
            from core import code_tools

            approval = getattr(config, "CODE_APPROVAL", "ask")
            if name == "filesystem" and action in ("write", "edit", "append"):
                raw_path = str(args.get("path") or "")
                status, reason, fp = code_tools.check_write_safety(
                    raw_path, config.active_workspace(), approval_mode=approval
                )
                if status == "block":
                    audit_log(name, action, raw_path, f"BLOCKED_CODE_MODE: {reason}")
                    return f"🛡️ {reason}"
                if status == "allow":
                    audit_log(name, action, raw_path, "AUTO_EDIT_ALLOWED")
                    return ""
                force_confirm = True
                if fp is not None:
                    old_text = fp.read_text(encoding="utf-8", errors="replace") if fp.is_file() else ""
                    if action == "edit":
                        old_s, new_s = str(args.get("old") or ""), str(args.get("new") or "")
                        new_text = old_text.replace(old_s, new_s, 1) if old_s and old_s in old_text else old_text
                    elif action == "append":
                        new_text = old_text + str(args.get("content") or "")
                    else:
                        new_text = str(args.get("content") or "")
                    diff_preview = code_tools.unified_diff_preview(fp.name, old_text, new_text)
            elif name == "terminal" and action == "exec":
                cmd = str(args.get("command") or "")
                status, reason = code_tools.check_command_safety(cmd, approval_mode=approval)
                if status == "block":
                    audit_log(name, action, cmd, f"BLOCKED_CODE_MODE: {reason}")
                    return f"🛡️ {reason}"
                if status == "allow":
                    audit_log(name, action, cmd, "ALLOWED_READONLY")
                    return ""
                force_confirm = True

        if level == policy.FREE and not force_confirm:
            return ""
        if level == policy.OFF:
            audit_log(name, action, "", "BLOCKED_BY_POLICY")
            return f"Aviso: você desligou isto em {title}. Para religar, use /skills {name} free."
        detail = " · ".join(f"{key}: {value}" for key, value in args.items() if key != "action" and value not in (None, ""))
        if confirm_user_action(
            f"{title} ({label})",
            detail if len(detail) <= 2000 else detail[:2000] + "… [cortado]",
            diff_preview=diff_preview,
        ):
            return ""
        audit_log(name, action, detail, "DENIED_BY_USER")
        return f"Aviso: você não autorizou o uso de {title}."

    def to_ollama_tools(self, query: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Converte o catálogo de skills para a lista de tools no formato aceito pelo Ollama.
        Se 'query' for fornecida, aplica a poda léxica robusta selecionando apenas as
        ferramentas pertinentes (ou todas em fallback), economizando até 80% dos tokens de schema.
        Filtra automaticamente ferramentas dependentes de internet caso o modo offline esteja ativo.

        Args:
            query: Texto do comando do usuário para filtragem contextual (opcional).

        Returns:
            List[Dict[str, Any]]: Lista filtrada de definições no padrão Function Calling.
        """
        from config import config
        from actions.intent_router import intent_router

        available_names = [name for name, skill in self._skills.items() if policy.own_level(name) != policy.OFF and skill.available()]
        if config.KONSTELA_MODE:
            available_names = [name for name in available_names if name in config.KONSTELA_SKILLS]
        elif config.CODE_MODE:
            available_names = [name for name in available_names if name in config.CODE_SKILLS]
        if query:
            target_skills = intent_router.filter_skills(query, available_names, is_offline=config.OFFLINE_MODE)
        else:
            target_skills = available_names

        tools: List[Dict[str, Any]] = []
        for name in target_skills:
            s = self.get(name)
            if not s:
                continue
            if config.OFFLINE_MODE and s.name in config.ONLINE_SKILLS:
                continue
            tools.append({"type": "function", "function": self._compact_schema(s)})
        return tools

    @staticmethod
    def _compact_schema(skill: Skill) -> Dict[str, Any]:
        """
        Monta o schema enviado ao modelo com a descrição curta da ferramenta.
        A descrição do parâmetro 'action' é omitida porque a curta já explica cada ação.
        """
        from config import config

        brief = config.TOOL_BRIEFS.get(skill.name)
        parameters = copy.deepcopy(skill.parameters)
        properties = parameters.get("properties", {})
        # Opcionais que quase nunca mudam: a skill usa o padrão, e o modelo lê menos a cada pedido
        required = set(parameters.get("required", []))
        for name in config.TOOL_HIDDEN_PARAMS.get(skill.name, ()):
            if name not in required and not (config.KONSTELA_MODE and skill.name == "browser" and name == "engine"):
                properties.pop(name, None)
        for value in properties.values():
            if "description" in value:
                value["description"] = _brief_description(value["description"])
        action = properties.get("action")
        if brief and action and action.get("enum"):
            action.pop("description", None)
            action["enum"] = policy.allowed_actions(skill.name, action["enum"]) or action["enum"]
        return {"name": skill.name, "description": brief or skill.description, "parameters": parameters}

    def system_prompt_tools(self) -> str:
        """
        Gera uma representação textual das ferramentas para exibição no prompt ou ajuda.

        Returns:
            str: Linhas formatadas com nome e descrição de cada ferramenta.
        """
        lines = [f"- {s.name}: {s.description}" for s in self._skills.values()]
        return "\n".join(lines)

    def _register_defaults(self) -> None:
        """Instancia e registra as ferramentas padrão do sistema."""
        self.register(BrowserSkill())
        self.register(WeatherSkill())
        self.register(NewsSkill())
        self.register(ApplicationsSkill())
        self.register(FileSystemSkill())
        self.register(TerminalSkill())
        self.register(MemorySkill())
        self.register(DocumentSkill())
        self.register(KnowledgeSkill())
        self.register(VisionSkill())
        self.register(TimerSkill())
        self.register(NetworkSkill())
        self.register(ClipboardSkill())
        self.register(NotifySkill())
        self.register(DockerSkill())
        self.register(PortsSkill())
        self.register(DesktopSkill())
        self.register(GeminiSkill())
        self.register(MediaSkill())
        self.register(NextcloudSkill())
        self.register(KTasksSkill())
        self.register(EyesSkill())
        self.register(SongSkill())
        self.register(ImageSkill())
        self.register(PlotSkill())
        self.register(MapsSkill())
        self.register(KonstelaSkill())
        self.register(AndroidSkill())


# Instância singleton global do registro de ferramentas
registry: SkillRegistry = SkillRegistry()
