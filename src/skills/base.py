"""
Definição da Classe Abstrata Base para Ferramentas (Skills).

Todas as habilidades do assistente (filesystem, document, browser, etc.) herdam
desta classe, implementando nome, descrição, schema JSON e método execute.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict


class Skill(ABC):
    """
    Classe base para criação de ferramentas executáveis pelo assistente local.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """
        Nome identificador único da skill para o modelo de IA (ex: 'browser', 'filesystem').

        Returns:
            str: Identificador da ferramenta.
        """
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """
        Descrição semântica de funcionalidade e quando deve ser utilizada pelo modelo LLM.

        Returns:
            str: Descrição detalhada.
        """
        pass

    @property
    def parameters(self) -> Dict[str, Any]:
        """
        Schema JSON (JSON Schema Draft 7) dos parâmetros aceitos pela skill.

        Returns:
            Dict[str, Any]: Estrutura com type, properties e required.
        """
        return {"type": "object", "properties": {}}

    @abstractmethod
    def execute(self, **kwargs: Any) -> Any:
        """
        Executa a ação da ferramenta com base nos argumentos fornecidos pelo LLM.

        Args:
            **kwargs: Parâmetros validados contra o schema da ferramenta.

        Returns:
            Any: Resposta textual ou estruturada para ser devolvida ao modelo.
        """
        pass
