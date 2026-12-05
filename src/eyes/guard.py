"""
Quando os olhos precisam soltar a câmera: tela bloqueada e reconhecimento facial do Howdy.

O Howdy usa a mesma webcam para desbloquear a tela e autorizar o sudo. Entre começar e abrir a câmera ele
leva uns 0,25 s, e se ela estiver ocupada desiste e pede a senha. Por isso os processos novos são olhados
a cada 50 ms, e quem usa isto (o gerente) solta a câmera encerrando o processo dos olhos de uma vez.
"""

import os
import subprocess
import threading
from typing import Callable, Optional, Set

HOWDY_MARKS = ("howdy/compare.py", "howdy/cli.py", "/usr/bin/howdy")
SCAN_SECONDS = 0.05
LOCK, HOWDY = "lock", "howdy"


def is_howdy(command_line: bytes) -> bool:
    """Se a linha de comando (de /proc/PID/cmdline) é do Howdy reconhecendo um rosto ou da ferramenta dele."""
    arguments = command_line.decode(errors="replace").split("\0")[:3]
    return any(mark in argument for argument in arguments for mark in HOWDY_MARKS)


def _command_line(pid: str) -> bytes:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            return handle.read(512)
    except OSError:
        return b""


def screen_locked() -> bool:
    try:
        out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.ScreenSaver", "--object-path",
                              "/ScreenSaver", "--method", "org.freedesktop.ScreenSaver.GetActive"],
                             capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "true" in out


class Guard:
    """Avisa 'pause(motivo)' e 'resume(motivo)'; os motivos são LOCK e HOWDY."""

    def __init__(self, pause: Callable[[str], None], resume: Callable[[str], None]) -> None:
        self._pause, self._resume = pause, resume
        self._stop = threading.Event()
        self._monitor: Optional[subprocess.Popen] = None
        self._known: Set[str] = set()
        self._howdy: Set[str] = set()

    def start(self) -> None:
        """Começa a vigiar. Se a tela já estiver bloqueada ou o Howdy rodando, avisa antes de voltar."""
        self._stop.clear()
        self._known = {pid for pid in os.listdir("/proc") if pid.isdigit()}
        self._howdy = {pid for pid in self._known if is_howdy(_command_line(pid))}
        if self._howdy:
            self._pause(HOWDY)
        if screen_locked():
            self._pause(LOCK)
        threading.Thread(target=self._scan, daemon=True, name="olhos-howdy").start()
        threading.Thread(target=self._watch_lock, daemon=True, name="olhos-bloqueio").start()

    def stop(self) -> None:
        self._stop.set()
        monitor, self._monitor = self._monitor, None
        if monitor:
            monitor.kill()
            monitor.wait()

    def _scan(self) -> None:
        while not self._stop.wait(SCAN_SECONDS):
            try:
                current = {pid for pid in os.listdir("/proc") if pid.isdigit()}
            except OSError:
                continue
            started = {pid for pid in current - self._known if is_howdy(_command_line(pid))}
            self._known = current
            before = bool(self._howdy)
            self._howdy = (self._howdy | started) & current
            if self._howdy and not before:
                self._pause(HOWDY)
            elif before and not self._howdy:
                self._resume(HOWDY)

    @property
    def howdy_running(self) -> bool:
        return bool(self._howdy)

    def _watch_lock(self) -> None:
        """O Plasma avisa pelo D-Bus quando a tela bloqueia e desbloqueia."""
        try:
            self._monitor = subprocess.Popen(
                ["gdbus", "monitor", "--session", "--dest", "org.freedesktop.ScreenSaver", "--object-path", "/ScreenSaver"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            return
        monitor = self._monitor
        assert monitor.stdout
        for line in monitor.stdout:
            if self._stop.is_set():
                break
            if "ActiveChanged" in line:
                (self._pause if "true" in line else self._resume)(LOCK)
