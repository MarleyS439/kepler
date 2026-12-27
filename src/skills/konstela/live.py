"""
Controlador de navegação visual ao vivo ("Skydive-like") para PC e Android.

Gerencia estado de pausa/retomada/takeover/cancelamento, emite eventos `browser_step`
com throttling leve e opcional miniatura base64 (nunca enviada ao LLM de texto).
"""

import threading
import time
from typing import Any, Callable, Dict, Optional

EmitFn = Callable[..., None]


class LiveBrowserController:
    """Coordena execução passo a passo do navegador Konstela com controle ao vivo."""

    def __init__(self, emit: Optional[EmitFn] = None) -> None:
        self._emit = emit
        self._lock = threading.Lock()
        self._run_id = ""
        self._step = 0
        self._max_steps = 10
        self._paused = threading.Event()
        self._paused.set()  # set = rodando; clear = pausado
        self._cancelled = threading.Event()
        self._state = "idle"
        self._last_thumb_at = 0.0
        self._thumb_interval = 1.0  # segundos entre miniaturas

    def attach_emitter(self, emit: Optional[EmitFn]) -> None:
        self._emit = emit

    def start_run(self, run_id: str, max_steps: int = 10) -> None:
        with self._lock:
            self._run_id = run_id
            self._step = 0
            self._max_steps = max(1, int(max_steps))
            self._state = "running"
            self._last_thumb_at = 0.0
            self._cancelled.clear()
            self._paused.set()

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def pause(self, reason: str = "paused") -> None:
        with self._lock:
            self._state = reason
            self._paused.clear()
        self.emit_step(url="", title="", action=reason, summary=f"Navegação pausada ({reason}).", increment=False)

    def resume(self) -> None:
        with self._lock:
            self._state = "running"
            self._paused.set()
        self.emit_step(url="", title="", action="resume", summary="Navegação retomada.", increment=False)

    def takeover(self) -> None:
        """Pausa o agente e traz o Konstela para frente para o usuário resolver CAPTCHA/login."""
        self.pause("takeover")
        try:
            from skills.konstela.skill import current_host

            host = current_host()
            if host is not None:
                host.send_action("focus", hide_panel=True)
        except Exception:
            pass

    def cancel(self) -> None:
        with self._lock:
            self._state = "cancelled"
            self._cancelled.set()
            self._paused.set()  # destrava quem estiver esperando em wait_if_paused()
        self.emit_step(url="", title="", action="cancelled", summary="Navegação cancelada.", increment=False)

    def wait_if_paused(self, timeout: float = 0.05) -> bool:
        """
        Bloqueia enquanto pausado (ex.: captcha_paused) até resume() ou cancel().
        Retorna True se pode continuar, False se foi cancelado.
        """
        while not self._paused.is_set():
            if self._cancelled.is_set():
                return False
            self._paused.wait(timeout=timeout)
        return not self._cancelled.is_set()

    def emit_step(
        self,
        *,
        url: str,
        title: str,
        action: str,
        summary: str,
        thumb_b64: Optional[str] = None,
        increment: bool = True,
    ) -> Dict[str, Any]:
        """Emite evento `browser_step` (com throttling opcional da miniatura)."""
        now = time.monotonic()
        with self._lock:
            if increment:
                self._step += 1
            payload: Dict[str, Any] = {
                "run_id": self._run_id,
                "step": self._step,
                "max_steps": self._max_steps,
                "url": url,
                "title": title,
                "action": action,
                "summary": summary,
            }
            if thumb_b64 and (now - self._last_thumb_at) >= self._thumb_interval:
                self._last_thumb_at = now
                payload["thumb_b64"] = thumb_b64

        if self._emit is not None:
            self._emit("browser_step", **payload)
        else:
            try:
                from ui import events

                events.emit("browser_step", **payload)
            except Exception:
                pass
        return payload


live_browser = LiveBrowserController()
