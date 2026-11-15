"""
Módulo do Registro Central de Habilidades (Skill Registry).

Armazena as instâncias de cada ferramenta disponível, converte seus schemas
para a especificação oficial de Function Calling da API do Ollama e gerencia
a execução segura com respeito ao modo Offline.
"""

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
        if config.OFFLINE_MODE and skill_name in ("browser", "weather"):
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

    def to_ollama_tools(self) -> List[Dict[str, Any]]:
        """
        Converte o catálogo de skills para a lista de tools no formato aceito pelo Ollama.
        Filtra automaticamente ferramentas dependentes de internet caso o modo offline esteja ativo.

        Returns:
            List[Dict[str, Any]]: Lista de definições no padrão Function Calling.
        """
        from config import config
        tools: List[Dict[str, Any]] = []
        for s in self._skills.values():
            if config.OFFLINE_MODE and s.name in ("browser", "weather"):
                continue
            tools.append({
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.parameters,
                },
            })
        return tools

    def system_prompt_tools(self) -> str:
        """
        Gera uma representação textual das ferramentas para exibição no prompt ou ajuda.

        Returns:
            str: Linhas formatadas com nome e descrição de cada ferramenta.
        """
        lines = [f"- {s.name}: {s.description}" for s in self._skills.values()]
        return "\n".join(lines)

    def _register_defaults(self) -> None:
        """Instancia e registra as 9 ferramentas padrão do sistema."""
        self.register(BrowserSkill())
        self.register(WeatherSkill())
        self.register(ApplicationsSkill())
        self.register(FileSystemSkill())
        self.register(TerminalSkill())
        self.register(MemorySkill())
        self.register(DocumentSkill())
        self.register(KnowledgeSkill())
        self.register(VisionSkill())


# Instância singleton global do registro de ferramentas
registry: SkillRegistry = SkillRegistry()
