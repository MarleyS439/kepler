"""
Módulo de Cache Efêmero em Memória RAM com TTL (Time-To-Live).

Guarda por alguns minutos respostas de consultas idênticas que dependeram só de ferramentas de
leitura (pesquisa, clima, base de estudo), evitando repetir a busca e a geração do modelo.
"""

import time
from typing import Dict, Iterable, Optional, Tuple
from actions.intent_router import normalize_input


class FastTTLCache:
    """
    Cache volátil em RAM para consultas imediatas com controle de expiração por TTL.
    """

    DEFAULT_TTL: float = 300.0

    # Só é seguro repetir uma resposta quando ela veio de consultas sem efeito colateral e cujo
    # dado não muda em minutos. Timers, notas, prints ou telemetria precisam executar de novo.
    CACHEABLE_TOOLS = frozenset({"weather", "browser", "knowledge", "gemini"})

    # Ações dessas mesmas ferramentas que agem no computador ou dependem da tela/aba aberta
    NON_CACHEABLE_TERMS = {
        "abra", "abre", "abrir", "feche", "fechar", "crie", "criar", "grave", "gravar",
        "salve", "salvar", "escreva", "escrever", "mate", "matar", "volume", "ajuste",
        "estude", "estudar", "aprenda", "limpe", "apague",
        "tela", "janela", "aba", "abas", "pagina", "site", "link", "links",
        "capturar", "capture", "print", "screenshot", "resuma", "resumir",
        "leia", "ler", "clique", "clicar", "navegue", "navegar", "copie", "copiar",
    }

    def __init__(self, ttl: float = DEFAULT_TTL) -> None:
        self.ttl = ttl
        self._store: Dict[str, Tuple[float, str]] = {}

    def store_if_safe(self, query: str, response: str, tools_used: Iterable[str]) -> None:
        """Armazena apenas respostas baseadas exclusivamente em ferramentas de consulta."""
        used = set(tools_used)
        if used and used <= self.CACHEABLE_TOOLS:
            self.set(query, response)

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

    def forget(self, query: str) -> None:
        """Descarta a resposta guardada para uma pergunta, para que ela seja respondida de novo."""
        self._store.pop(normalize_input(query), None)

    def clear(self) -> None:
        """Limpa o cache em memória."""
        self._store.clear()


# Instância global singleton
fast_cache = FastTTLCache()
