"""
Módulo do Registro Central de Habilidades (Skill Registry).

Armazena as instâncias de cada ferramenta disponível, converte seus schemas
para a especificação oficial de Function Calling da API do Ollama e gerencia
a execução segura com respeito ao modo Offline.
"""

import copy
from typing import Any, Dict, List, Optional

from skills.base import Skill
from skills.browser.skill import BrowserSkill
from skills.weather.skill import WeatherSkill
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

    def execute(self, skill_name: str, **kwargs: Any) -> Any:
        """
        Executa uma skill com validação de isolamento offline e captura de exceções.

        Args:
            skill_name: Nome da ferramenta a ser chamada.
            **kwargs: Parâmetros enviados pelo modelo de IA.

        Returns:
            Any: Resultado da execução ou mensagem amigável de erro/bloqueio.
        """
        from config import config
        if config.OFFLINE_MODE and skill_name in config.ONLINE_SKILLS:
            return (
                f"Aviso: A ferramenta '{skill_name}' está desativada no momento "
                "porque o assistente está operando em MODO OFFLINE (100% local)."
            )

        skill = self.get(skill_name)
        if not skill:
            return f"Erro: Skill '{skill_name}' não encontrada."
        try:
            return skill.execute(**kwargs)
        except Exception as e:
            return f"Erro ao executar {skill_name}: {e}"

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

        available_names = list(self._skills.keys())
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
        action = parameters.get("properties", {}).get("action")
        if brief and action and action.get("enum"):
            action.pop("description", None)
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
        self.register(MapsSkill())


# Instância singleton global do registro de ferramentas
registry: SkillRegistry = SkillRegistry()
