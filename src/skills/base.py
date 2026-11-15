from abc import ABC, abstractmethod
from typing import Any, Dict


class Skill(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        """Nome identificador da skill (ex: 'browser', 'weather')"""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Descrição de uso da skill para o modelo de IA"""
        pass

    @property
    def parameters(self) -> Dict[str, Any]:
        """Schema JSON dos parâmetros aceitos pela skill"""
        return {"type": "object", "properties": {}}

    @abstractmethod
    def execute(self, **kwargs) -> Any:
        """Executa a skill e retorna o resultado"""
        pass
