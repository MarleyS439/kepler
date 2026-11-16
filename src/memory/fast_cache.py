"""
Módulo de Cache Efêmero em Memória RAM com TTL (Time-To-Live).

Armazena em memória volátil respostas de consultas recentes e idênticas (ou quase idênticas),
permitindo retorno instantâneo em 0ms sem necessidade de acionar novamente o modelo LLM ou ferramentas,
economizando 100% de CPU para perguntas repetidas ou reafirmações imediatas.
"""

import time
from typing import Dict, Optional, Tuple
from actions.intent_router import normalize_input


class FastTTLCache:
    """
    Cache volátil em RAM para consultas imediatas com controle de expiração por TTL.
    """

    DEFAULT_TTL: float = 45.0  # 45 segundos de validade

    # Padrões que NÃO devem ser cacheados (ações com efeito colateral no sistema)
    NON_CACHEABLE_TERMS = {
        "abra", "abrir", "feche", "fechar", "crie", "criar", "grave", "gravar",
        "salve", "salvar", "escreva", "escrever", "mate", "matar", "volume", "ajuste"
    }

    def __init__(self, ttl: float = DEFAULT_TTL) -> None:
        self.ttl = ttl
        self._store: Dict[str, Tuple[float, str]] = {}

    def get(self, query: str) -> Optional[str]:
        """
        Recupera uma resposta do cache se ainda for válida e dentro do TTL.

        Args:
            query: Texto original da pergunta.

        Returns:
            Optional[str]: Resposta cacheada ou None.
        """
        key = normalize_input(query)
        if key not in self._store:
            return None

        cached_time, response = self._store[key]
        if time.time() - cached_time > self.ttl:
            del self._store[key]
            return None

        return response

    def set(self, query: str, response: str) -> None:
        """
        Armazena a resposta de uma consulta em cache.

        Args:
            query: Pergunta original.
            response: Resposta gerada.
        """
        if not response or len(response.strip()) < 5:
            return

        key = normalize_input(query)

        # Não armazena ações de efeito colateral
        words = set(key.split())
        if words.intersection(self.NON_CACHEABLE_TERMS):
            return

        self._store[key] = (time.time(), response)

    def clear(self) -> None:
        """Limpa o cache em memória."""
        self._store.clear()


# Instância global singleton
fast_cache = FastTTLCache()
