"""
Quando rodar o detector e o que dar como visto, sem depender da câmera.

- Movimento: compara versões minúsculas dos quadros. Com a cena parada, o modelo não roda, a não ser de vez em quando
  para confirmar o que está à vista.
- Estabilidade: um objeto só aparece depois de visto em 2 das últimas 3 análises, e só some depois de faltar em 3.
  Assim, um engano de um quadro não vira resposta.
"""

from collections import Counter, deque
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np

# Diferença média, em tons de cinza (0 a 255), que conta como movimento
MOTION_LEVEL = 3.0
# Sem movimento, de quanto em quanto tempo o modelo confirma a cena (segundos)
CONFIRM_SECONDS = 2.5
IDLE_SECONDS = 5.0


class Motion:
    """Decide se vale analisar o quadro, pela mudança em relação ao último analisado."""

    def __init__(self, level: float = MOTION_LEVEL) -> None:
        self.level = level
        self._last: Optional[np.ndarray] = None
        self._last_time = float("-inf")

    @staticmethod
    def thumbnail(gray: np.ndarray) -> np.ndarray:
        """Versão de cerca de 80 × 60, barata de comparar e pouco sensível ao ruído da câmera."""
        step = max(1, gray.shape[1] // 80)
        return gray[::step, ::step].astype(np.int16)

    def should_analyze(self, gray: np.ndarray, now: float, something_in_view: bool) -> bool:
        small = self.thumbnail(gray)
        if self._last is None or self._last.shape != small.shape:
            return True
        moved = float(np.abs(small - self._last).mean()) >= self.level
        wait = CONFIRM_SECONDS if something_in_view else IDLE_SECONDS
        return moved or now - self._last_time >= wait

    def analyzed(self, gray: np.ndarray, now: float) -> None:
        self._last, self._last_time = self.thumbnail(gray), now


class Stable:
    """O que está à vista com segurança, e quantos de cada."""

    def __init__(self, window: int = 3, needed: int = 2) -> None:
        self._history: Deque[Counter] = deque(maxlen=window)
        self.needed = needed
        self.objects: Dict[str, int] = {}

    def update(self, names: Sequence[str]) -> bool:
        """Registra uma análise. Retorna True se o que está à vista mudou."""
        self._history.append(Counter(names))
        seen = Counter(name for counts in self._history for name in counts)
        objects = {}
        for name, times in seen.items():
            # Já à vista: fica enquanto aparecer em alguma das últimas análises
            if times >= self.needed or (name in self.objects and times >= 1):
                recent = [counts[name] for counts in self._history if counts[name]]
                objects[name] = sorted(recent)[len(recent) // 2]
        changed = objects != self.objects
        self.objects = objects
        return changed

    def listing(self) -> List[Tuple[str, int]]:
        return sorted(self.objects.items(), key=lambda item: (-item[1], item[0]))

    def names(self) -> List[str]:
        return [name for name, count in self.listing() for _ in range(count)]
