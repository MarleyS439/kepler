"""
Consulta ao Gemini pela página web, com o Chromium em segundo plano.

Controla o navegador pelo protocolo de depuração (CDP) através de um pipe: não abre porta de rede nem
exige dependências. Usa um perfil próprio, sem a conta nem os cookies do navegador do usuário.
"""

import fcntl
import json
import os
import select
import shutil
import signal
import subprocess
import time
from typing import Any, Dict, Optional

from config.paths import BASE_DIR
from skills.safe_proxy import proxy_url

PROFILE_DIR = BASE_DIR / "gemini-profile"
URL = "https://gemini.google.com/app"

_EDITOR = "document.querySelector('rich-textarea [contenteditable=true], [contenteditable=true][role=textbox]')"
_STATE_JS = """(() => {
  const answers = [...document.querySelectorAll('message-content')];
  const last = answers[answers.length - 1];
  return {
    url: location.href,
    text: last ? last.innerText.trim() : '',
    busy: !!document.querySelector('[aria-busy=true], button.stop, .stop-icon'),
  };
})()"""


class GeminiPageError(Exception):
    """A página não respondeu como esperado; a mensagem pode ser mostrada ao usuário."""


def find_chromium() -> Optional[str]:
    """Navegador baseado no Chromium; o nome do binário muda conforme a distribuição."""
    names = ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "brave-browser", "brave", "microsoft-edge")
    return next(filter(None, map(shutil.which, names)), None)


class _Browser:
    """Chromium headless com uma aba."""

    def __init__(self) -> None:
        binary = find_chromium()
        if not binary:
            raise GeminiPageError("Preciso do Chromium ou do Google Chrome, e nenhum está instalado.")
        PROFILE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        child_in, self._out = os.pipe()
        self._in, child_out = os.pipe()
        self._buffer = b""
        self._id = 0
        self._session: Optional[str] = None

        def connect_pipes() -> None:
            # O Chromium lê comandos no descritor 3 e responde no 4
            read_end, write_end = (fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in (child_in, child_out))
            os.dup2(read_end, 3)
            os.dup2(write_end, 4)

        self._process = subprocess.Popen(
            [
                binary, "--headless=new", "--remote-debugging-pipe", f"--user-data-dir={PROFILE_DIR}",
                "--disable-gpu", "--no-first-run", "--disable-extensions", "--mute-audio", "--lang=pt-BR",
                f"--proxy-server={proxy_url()}", "--proxy-bypass-list=<-loopback>", "about:blank",
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=False, preexec_fn=connect_pipes, start_new_session=True,
        )
        os.close(child_in)
        os.close(child_out)

    def open(self, url: str) -> None:
        """Abre a aba que receberá os comandos seguintes."""
        target = self.call("Target.createTarget", url=url)["targetId"]
        self._session = self.call("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]

    def call(self, method: str, **params: Any) -> Dict[str, Any]:
        """Envia um comando e espera a resposta dele."""
        self._id += 1
        message: Dict[str, Any] = {"id": self._id, "method": method, "params": params}
        if self._session:
            message["sessionId"] = self._session
        try:
            os.write(self._out, json.dumps(message).encode() + b"\0")
        except OSError:
            raise GeminiPageError("O Chromium encerrou inesperadamente.") from None
        limit = time.monotonic() + 15
        while True:
            while b"\0" in self._buffer:
                raw, self._buffer = self._buffer.split(b"\0", 1)
                answer = json.loads(raw)
                if answer.get("id") == self._id:
                    if "error" in answer:
                        raise GeminiPageError(f"Falha no Chromium: {answer['error'].get('message')}")
                    return answer.get("result", {})
            if not select.select([self._in], [], [], max(0.0, limit - time.monotonic()))[0]:
                raise GeminiPageError("O Chromium não respondeu a tempo.")
            data = os.read(self._in, 1 << 16)
            if not data:
                raise GeminiPageError("O Chromium encerrou inesperadamente.")
            self._buffer += data

    def evaluate(self, expression: str) -> Any:
        """Avalia JavaScript na página e devolve o valor."""
        return self.call("Runtime.evaluate", expression=expression, returnByValue=True).get("result", {}).get("value")

    def close(self) -> None:
        """Encerra o navegador e todos os seus processos auxiliares."""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self._process.pid, sig)
                self._process.wait(3)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
        os.close(self._in)
        os.close(self._out)


def ask(prompt: str, timeout: float = 60.0) -> str:
    """
    Envia uma pergunta ao Gemini, em uma conversa nova, e devolve a resposta em texto.

    Raises:
        GeminiPageError: A página pediu login ou verificação, mudou de formato ou não respondeu a tempo.
    """
    limit = time.monotonic() + timeout
    browser = _Browser()
    try:
        browser.open(URL)
        while not browser.evaluate(f"!!{_EDITOR}"):
            address = str(browser.evaluate("location.href") or "")
            if "accounts.google.com" in address or "/sorry/" in address:
                raise GeminiPageError("O Google pediu login ou verificação humana.")
            if time.monotonic() > limit - timeout / 2:
                raise GeminiPageError("A página do Gemini não carregou o campo de mensagem.")
            time.sleep(0.3)

        browser.evaluate(f"{_EDITOR}.focus()")
        browser.call("Input.insertText", text=prompt)
        time.sleep(0.4)
        for kind in ("keyDown", "keyUp"):
            browser.call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r" if kind == "keyDown" else "")

        previous, stable_since, wrote = "", time.monotonic(), False
        while time.monotonic() < limit:
            time.sleep(0.4)
            state = browser.evaluate(_STATE_JS) or {}
            if "/sorry/" in state.get("url", "") or "accounts.google.com" in state.get("url", ""):
                raise GeminiPageError("O Google pediu login ou verificação humana.")
            wrote = wrote or bool(state.get("busy"))
            # O indicador de escrita some quando a resposta termina; sem ele, vale o texto parar de mudar
            patience = 6.0 if state.get("busy") else 0.5 if wrote else 2.5
            if state.get("text") != previous:
                previous, stable_since = state.get("text", ""), time.monotonic()
            elif previous and time.monotonic() - stable_since > patience:
                return previous
        if previous:
            return previous
        raise GeminiPageError("O Gemini não respondeu a tempo.")
    finally:
        browser.close()
