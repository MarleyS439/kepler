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


class SkillRegistry:
    def __init__(self):
        self._skills: Dict[str, Skill] = {}
        self._register_defaults()

    def register(self, skill: Skill):
        self._skills[skill.name] = skill

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)

    def all(self) -> List[Skill]:
        return list(self._skills.values())

    def execute(self, skill_name: str, **kwargs) -> Any:
        from config import config
        if config.OFFLINE_MODE and skill_name in ("browser", "weather"):
            return f"Aviso: A ferramenta '{skill_name}' está desativada no momento porque o assistente está operando em MODO OFFLINE (100% local)."

        skill = self.get(skill_name)
        if not skill:
            return f"Erro: Skill '{skill_name}' não encontrada."
        try:
            return skill.execute(**kwargs)
        except Exception as e:
            return f"Erro ao executar {skill_name}: {e}"

    def to_ollama_tools(self) -> List[Dict[str, Any]]:
        """Gera lista de ferramentas no formato aceito pelo Ollama"""
        from config import config
        tools = []
        for s in self._skills.values():
            if config.OFFLINE_MODE and s.name in ("browser", "weather"):
                continue
            tools.append({
                "type": "function",
                "function": {
                    "name": s.name,
                    "description": s.description,
                    "parameters": s.parameters,
                }
            })
        return tools

    def system_prompt_tools(self) -> str:
        """Descrição textual das ferramentas disponíveis"""
        lines = []
        for s in self._skills.values():
            lines.append(f"- {s.name}: {s.description}")
        return "\n".join(lines)

    def _register_defaults(self):
        self.register(BrowserSkill())
        self.register(WeatherSkill())
        self.register(ApplicationsSkill())
        self.register(FileSystemSkill())
        self.register(TerminalSkill())
        self.register(MemorySkill())
        self.register(DocumentSkill())
        self.register(KnowledgeSkill())


# Instância global do registro
registry = SkillRegistry()
