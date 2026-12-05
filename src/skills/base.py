"""
Definição da Classe Abstrata Base para Ferramentas (Skills).

Todas as habilidades do assistente (filesystem, document, browser, etc.) herdam
desta classe, implementando nome, descrição, schema JSON e método execute.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, FrozenSet


class Skill(ABC):
    """
    Classe base para criação de ferramentas executáveis pelo assistente local.
    """

    # Ações cujo retorno já é a resposta final para o usuário. O agente as exibe sem pedir ao
    # modelo que reescreva o texto, economizando uma geração inteira. "*" vale para todas.
    direct_actions: FrozenSet[str] = frozenset()

    def available(self) -> bool:
        """Se a habilidade pode ser usada agora. As integrações que o usuário desliga devolvem False."""
        return True

    @property
    def unavailable_reason(self) -> str:
        """O que dizer quando a habilidade é chamada sem estar disponível; vazio usa a mensagem padrão."""
        return ""

    def is_direct(self, action: str) -> bool:
        """Indica se o resultado da ação pode ser entregue ao usuário sem nova síntese."""
        return "*" in self.direct_actions or action in self.direct_actions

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
