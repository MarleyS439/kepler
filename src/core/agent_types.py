"""
Tipos de entrada e saída do agente: eventos de transmissão (AgentOutput) e resultado de um pedido (Reply).
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class AgentOutput:
    """Destino dos eventos do agente. A implementação padrão ignora tudo."""

    def thinking(self, label: str) -> None:
        """O modelo está processando e ainda não há texto."""

    def text(self, delta: str) -> None:
        """Novo trecho da resposta."""

    def reasoning(self, delta: str) -> None:
        """Novo trecho do raciocínio do modelo (só modelos com raciocínio, com /thinking on). Não entra na resposta."""

    def tool_start(self, name: str, args: Dict[str, Any]) -> None:
        """Uma ferramenta vai ser executada (pode pedir autorização no terminal)."""

    def tool_end(self, name: str, result: str, seconds: float) -> None:
        """A ferramenta terminou."""

    def instant(self, source: str) -> None:
        """A resposta virá sem passar pelo modelo."""


@dataclass
class Reply:
    """Resultado de um pedido ao agente."""

    text: str = ""
    tools: List[str] = field(default_factory=list)
    tokens: int = 0
    tokens_per_second: float = 0.0
    seconds: float = 0.0
    first_token_seconds: Optional[float] = None
    instant: bool = False
    # De onde veio a resposta: modelo, instantâneo, cache ou arquivos
    route: str = "modelo"
    truncated: bool = False
    # Parou no fim de uma frase para ser breve; o resto vem com "continue"
    shortened: bool = False
    # Raciocínio do modelo, quando ligado: quanto tempo levou e quantos fragmentos teve
    thinking_seconds: float = 0.0
    thinking_tokens: int = 0
    error: bool = False
    # Anotações <lembrar> que o modelo escreveu por conta própria: só servem de sinal (memory/recall.py)
    notes: List[str] = field(default_factory=list)
    # A pergunta foi junto com conteúdo de arquivos ou trechos guardados: as anotações dela não valem
    outside: bool = False
    # O modelo escreveu que executou uma ferramenta ("Executando 'identify'...") sem chamá-la
    pretended: bool = False
    # Quantos trechos da memória acompanharam a pergunta
    recalled: int = 0
    # Uma anotação cobre a pergunta quase inteira: a resposta está na memória
    from_memory: bool = False
    # Ferramentas que o modelo tentou chamar mas não existem ou não estão disponíveis agora
    rejected: List[str] = field(default_factory=list)
