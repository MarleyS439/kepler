"""
Modelos de áudio que só ocupam memória enquanto são usados.
"""

import ctypes
import gc
import threading
from typing import Any, Callable, Optional


class LazyModel:
    """Carrega no primeiro uso e libera depois de um tempo parado. Pode ser usado por várias threads."""

    def __init__(self, loader: Callable[[], Any], idle_seconds: float) -> None:
        self._loader = loader
        self._idle_seconds = idle_seconds
        self._lock = threading.Lock()
        self._model: Any = None
        self._timer: Optional[threading.Timer] = None
        # Uma pré-carga em andamento: várias teclas seguidas não abrem várias threads
        self._loading = False

    @property
    def loaded(self) -> bool:
        """Indica se o modelo está na memória."""
        return self._model is not None

    def get(self) -> Any:
        """Devolve o modelo, carregando se preciso, e adia a liberação."""
        with self._lock:
            if self._model is None:
                self._model = self._loader()
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self._idle_seconds, self.release)
            self._timer.daemon = True
            self._timer.start()
            return self._model

    def preload(self) -> None:
        """Começa a carregar em segundo plano, quando já se sabe que o modelo será usado em seguida."""
        if not self.loaded and not self._loading:
            self._loading = True
            threading.Thread(target=self._try_get, daemon=True).start()

    def _try_get(self) -> None:
        try:
            self.get()
        except Exception:
            # O uso de verdade repete a tentativa e mostra o erro
            pass
        finally:
            self._loading = False

    def release(self) -> None:
        """Libera a memória. Quem estiver usando o modelo neste momento termina normalmente."""
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if self._model is None:
                return
            self._model = None
        free_memory()


def free_memory() -> None:
    """Devolve ao sistema a memória que o Python já não usa."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
