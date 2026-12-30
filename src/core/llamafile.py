"""
Cliente e gerenciador de processo local para llamafile.

Suporta dois modos sem fricção:
  1. Arquivo `.llamafile` (ou `.gguf` com o binário `llamafile` no PATH) gerenciado pelo Kepler:
     sobe o servidor HTTP local (`--server --nobrowser`) em 127.0.0.1, respeitando os núcleos
     (CPU_PROFILE) e o tamanho de contexto (NUM_CTX), e encerra ao sair.
  2. Servidor llamafile externo já em execução em uma URL local (padrão http://127.0.0.1:8080).

A conversa usa a API compatível com OpenAI (`/v1/chat/completions`) com streaming SSE.
"""

from __future__ import annotations

import atexit
import errno
import json
import os
import shlex
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from config import config
from config.paths import BASE_DIR

DEFAULT_URL = "http://127.0.0.1:8080"
START_TIMEOUT = float(os.getenv("KEPLER_LLAMAFILE_START_TIMEOUT", "60"))
REQUEST_TIMEOUT = (5, 300)

_SEARCH_DIRS = (
    BASE_DIR / "modelos",
    Path.home() / ".local" / "share" / "llamafiles",
    Path.home() / ".llamafile",
    Path.home() / "Modelos",
    Path.home() / "Models",
    Path.home() / "Downloads",
)

_session = requests.Session()


def find_llamafile_binary() -> Optional[str]:
    """Localiza o binário `llamafile` no PATH ou em ~/.local/bin (necessário para rodar .gguf)."""
    found = shutil.which("llamafile")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / "llamafile",
        Path("/usr/local/bin/llamafile"),
        Path("/usr/bin/llamafile"),
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _is_model_file(path: Path, allow_gguf: bool) -> bool:
    if not path.is_file():
        return False
    low = path.name.lower()
    if low.endswith(".llamafile"):
        return True
    if allow_gguf and low.endswith(".gguf"):
        return True
    return False


def discover_files(extra_path: str = "") -> List[Dict[str, Any]]:
    """Lista arquivos .llamafile (e .gguf se o binário llamafile existir) encontrados nas pastas padrão."""
    allow_gguf = find_llamafile_binary() is not None
    dirs: List[Path] = []
    env_dir = os.getenv("KEPLER_LLAMAFILE_DIR", "").strip()
    if env_dir:
        dirs.append(Path(os.path.expanduser(env_dir)))
    if extra_path:
        p = Path(os.path.expanduser(extra_path))
        if p.is_file():
            dirs.append(p.parent)
        elif p.is_dir():
            dirs.append(p)
    dirs.extend(_SEARCH_DIRS)

    seen: set = set()
    found: List[Dict[str, Any]] = []
    for folder in dirs:
        try:
            if not folder.is_dir():
                continue
            for entry in sorted(folder.iterdir()):
                if not _is_model_file(entry, allow_gguf):
                    continue
                resolved = str(entry.resolve())
                if resolved in seen:
                    continue
                seen.add(resolved)
                size_gb = entry.stat().st_size / 1e9
                found.append(
                    {
                        "name": _friendly_name(entry),
                        "filename": entry.name,
                        "path": str(entry),
                        "size": f"{size_gb:.1f} GB".replace(".", ","),
                        "size_gb": round(size_gb, 2),
                        "kind": "gguf" if entry.name.lower().endswith(".gguf") else "llamafile",
                    }
                )
        except OSError:
            continue

    # Garante que o arquivo atualmente selecionado apareça mesmo fora das pastas padrão
    if extra_path:
        ep = Path(os.path.expanduser(extra_path))
        try:
            if ep.is_file() and str(ep.resolve()) not in seen:
                size_gb = ep.stat().st_size / 1e9
                found.insert(
                    0,
                    {
                        "name": _friendly_name(ep),
                        "filename": ep.name,
                        "path": str(ep),
                        "size": f"{size_gb:.1f} GB".replace(".", ","),
                        "size_gb": round(size_gb, 2),
                        "kind": "gguf" if ep.name.lower().endswith(".gguf") else "llamafile",
                    },
                )
        except OSError:
            pass

    found.sort(key=lambda item: (item["size_gb"], item["name"].lower()))
    return found


def _friendly_name(path: Path) -> str:
    name = path.name
    for suffix in (".llamafile", ".gguf"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return name


def _parse_host_port(url: str) -> Tuple[str, int]:
    parsed = urlparse(url or DEFAULT_URL)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 8080)
    return host, port


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def _pick_free_port(preferred: int) -> int:
    if not _port_open("127.0.0.1", preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def build_command(
    file_path: str,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    threads: int = 4,
    ctx: int = 8192,
    via_shell: bool = False,
) -> List[str]:
    """Monta a linha de comando segura do servidor llamafile."""
    path = Path(os.path.expanduser(file_path))
    is_gguf = path.name.lower().endswith(".gguf")
    if is_gguf:
        binary = find_llamafile_binary()
        if not binary:
            raise RuntimeError(
                "Para executar arquivos .gguf diretamente, instale o binário 'llamafile' no PATH "
                "(ou use um arquivo .llamafile autocontido)."
            )
        base_cmd = [binary, "-m", str(path)]
    elif via_shell or not os.access(path, os.X_OK):
        # No Linux sem binfmt_misc APE (comum no Arch/CachyOS), `sh arquivo.llamafile` é o método oficial
        base_cmd = ["sh", str(path)]
    else:
        base_cmd = [str(path)]

    args = [
        "--server",
        "--nobrowser",
        "--host",
        host,
        "--port",
        str(port),
        "-t",
        str(max(1, int(threads))),
        "-c",
        str(max(512, int(ctx))),
    ]
    extra = os.getenv("KEPLER_LLAMAFILE_ARGS", "").strip()
    if extra:
        try:
            args.extend(shlex.split(extra))
        except ValueError:
            pass
    return base_cmd + args


class LlamafileManager:
    """Gerencia a conexão e o ciclo de vida opcional de um servidor llamafile local."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[Any]] = None
        self._setup: Tuple[Any, ...] = ()
        self._active_url: str = ""
        self._last_error: str = ""
        self._cached_model_id: str = ""

    def configured_url(self) -> str:
        return (getattr(config, "LLAMAFILE_URL", DEFAULT_URL) or DEFAULT_URL).strip().rstrip("/")

    def configured_path(self) -> str:
        return (getattr(config, "LLAMAFILE_PATH", "") or "").strip()

    def effective_url(self) -> str:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._active_url:
                return self._active_url
        return self.configured_url()

    def is_managed_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_healthy(self, url: str = "", timeout: float = 1.5) -> bool:
        base = (url or self.effective_url()).rstrip("/")
        for endpoint in (f"{base}/health", f"{base}/v1/models"):
            try:
                resp = _session.get(endpoint, timeout=timeout)
                if resp.ok:
                    return True
            except requests.exceptions.RequestException:
                continue
        return False

    def list_models(self, url: str = "", timeout: float = 2.0) -> List[str]:
        """Consulta /v1/models do servidor llamafile ativo."""
        base = (url or self.effective_url()).rstrip("/")
        try:
            resp = _session.get(f"{base}/v1/models", timeout=timeout)
            if not resp.ok:
                return []
            data = resp.json().get("data") or []
            names = [str(item.get("id") or "") for item in data if item.get("id")]
            if names:
                self._cached_model_id = names[0]
            return names
        except (requests.exceptions.RequestException, ValueError):
            return []

    def model_label(self) -> str:
        """Nome legível do modelo llamafile ativo para a barra e /status."""
        path = self.configured_path()
        if path:
            return _friendly_name(Path(os.path.expanduser(path)))
        if self._cached_model_id:
            return Path(self._cached_model_id).name
        models = self.list_models(timeout=1.0)
        if models:
            return Path(models[0]).name
        return "llamafile"

    def _current_setup(self) -> Tuple[Any, ...]:
        return (self.configured_path(), config.NUM_CTX, config.NUM_THREAD)

    def is_loading(self) -> bool:
        """Indica se a próxima chamada ainda precisa subir o processo llamafile."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._setup == self._current_setup():
                return False
        return not self.is_healthy(timeout=0.5)

    def ensure_running(self, timeout: float = START_TIMEOUT) -> str:
        """Garante que o servidor llamafile está pronto e retorna a base URL (ex: http://127.0.0.1:8080)."""
        from core.llm import LLMError

        with self._lock:
            path_str = self.configured_path()
            setup = self._current_setup()

            # Processo gerenciado já está rodando com a mesma configuração
            if self._proc is not None and self._proc.poll() is None:
                if self._setup == setup and self.is_healthy(self._active_url, timeout=1.5):
                    return self._active_url
                self.stop()

            # Sem arquivo configurado: tenta conectar a um servidor llamafile já aberto na URL configurada
            if not path_str:
                url = self.configured_url()
                if self.is_healthy(url, timeout=2.0):
                    self._last_error = ""
                    return url
                raise LLMError(
                    f"Nenhum llamafile configurado e não há servidor respondendo em {url}. "
                    "Escolha um arquivo .llamafile em Configurações → Modelo local ou use /llamafile <caminho>."
                )

            target = Path(os.path.expanduser(path_str))
            if not target.is_file():
                raise LLMError(f"Arquivo llamafile não encontrado: {target}")

            pref_host, pref_port = _parse_host_port(self.configured_url())
            # Só gerenciamos processos locais em loopback
            host = "127.0.0.1" if pref_host in ("localhost", "127.0.0.1", "::1") else "127.0.0.1"
            port = _pick_free_port(pref_port)
            active_url = f"http://{host}:{port}"

            self._start_process(str(target), host=host, port=port, setup=setup, active_url=active_url)

        # Aguarda o servidor responder fora do lock para não travar chamadas de status da UI
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                proc = self._proc
                if proc is None or proc.poll() is not None:
                    code = proc.returncode if proc is not None else -1
                    self._last_error = f"llamafile encerrou ao iniciar (código {code})"
                    raise LLMError(
                        f"O llamafile encerrou antes de ficar pronto (código {code}). "
                        "Teste rodá-lo no terminal para conferir permissões ou memória disponível."
                    )
            if self.is_healthy(active_url, timeout=1.5):
                self._last_error = ""
                self.list_models(active_url, timeout=2.0)
                return active_url
            time.sleep(0.35)

        self.stop()
        self._last_error = "tempo limite ao iniciar o llamafile"
        raise LLMError("O llamafile demorou demais para iniciar. Tente um modelo menor ou verifique a RAM disponível.")

    def _start_process(
        self,
        file_path: str,
        *,
        host: str,
        port: int,
        setup: Tuple[Any, ...],
        active_url: str,
    ) -> None:
        from core.llm import LLMError

        try:
            cmd = build_command(
                file_path,
                host=host,
                port=port,
                threads=config.NUM_THREAD,
                ctx=config.NUM_CTX,
                via_shell=False,
            )
        except RuntimeError as exc:
            raise LLMError(str(exc)) from exc

        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "start_new_session": True,
        }
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except OSError as exc:
            if exc.errno in (errno.ENOEXEC, errno.EACCES):
                fallback_cmd = build_command(
                    file_path,
                    host=host,
                    port=port,
                    threads=config.NUM_THREAD,
                    ctx=config.NUM_CTX,
                    via_shell=True,
                )
                try:
                    proc = subprocess.Popen(fallback_cmd, **popen_kwargs)
                except OSError as exc2:
                    raise LLMError(f"Não consegui executar o llamafile: {exc2}") from exc2
            else:
                raise LLMError(f"Não consegui executar o llamafile: {exc}") from exc

        self._proc = proc
        self._setup = setup
        self._active_url = active_url
        self._cached_model_id = ""
        self._last_error = ""

    def stop(self) -> None:
        """Encerra o processo llamafile gerenciado pelo Kepler (não toca em servidores externos)."""
        with self._lock:
            proc = self._proc
            self._proc = None
            self._setup = ()
            self._active_url = ""
            self._cached_model_id = ""
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except OSError:
                pass
        except OSError:
            pass

    def status(self) -> Dict[str, Any]:
        managed = self.is_managed_running()
        url = self.effective_url()
        running = managed or self.is_healthy(url, timeout=0.6)
        return {
            "running": running,
            "managed": managed,
            "url": url,
            "path": self.configured_path(),
            "model": self.model_label(),
            "error": self._last_error,
            "binary": bool(find_llamafile_binary()),
        }


manager = LlamafileManager()
atexit.register(manager.stop)


def stream_chat(
    messages: List[Dict[str, Any]],
    num_predict: int = 700,
    temperature: float = 0.6,
    repeat_penalty: float = 1.08,
) -> Iterator[Any]:
    """Conversa em streaming SSE com o servidor llamafile (/v1/chat/completions)."""
    from core.llm import Chunk, LLMError, _log_perf

    base_url = manager.ensure_running()
    model_id = manager._cached_model_id or manager.model_label()
    payload: Dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "stream": True,
        "max_tokens": num_predict,
        "temperature": temperature,
        "top_p": 0.9,
        "repeat_penalty": repeat_penalty,
    }

    started = time.monotonic()
    first_token_at: Optional[float] = None
    tokens = 0
    truncated = False
    try:
        with _session.post(
            f"{base_url}/v1/chat/completions",
            json=payload,
            stream=True,
            timeout=REQUEST_TIMEOUT,
            headers={"Authorization": "Bearer no-key"},
        ) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    data = json.loads(data_str)
                except ValueError:
                    continue
                if data.get("error"):
                    err = data["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise LLMError(f"O llamafile interrompeu a resposta: {msg}")
                choices = data.get("choices") or []
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta") or {}
                text = str(delta.get("content") or "")
                thinking = str(delta.get("reasoning_content") or "")
                if choice.get("finish_reason") == "length":
                    truncated = True
                if text or thinking:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    tokens += 1
                    yield Chunk(text=text, thinking=thinking)
                usage = data.get("usage")
                if isinstance(usage, dict) and usage.get("completion_tokens"):
                    tokens = int(usage["completion_tokens"])
    except LLMError:
        raise
    except requests.exceptions.ConnectionError as exc:
        raise LLMError(f"O servidor llamafile não respondeu em {base_url}.") from exc
    except requests.exceptions.Timeout as exc:
        raise LLMError("O llamafile demorou demais para responder. Tente um modelo menor.") from exc
    except requests.exceptions.RequestException as exc:
        detail = ""
        resp = getattr(exc, "response", None)
        if resp is not None:
            try:
                err = resp.json().get("error")
                detail = err.get("message") if isinstance(err, dict) else str(err or "")
            except ValueError:
                detail = (resp.text or "")[:160]
        raise LLMError(f"Falha ao falar com o llamafile: {detail or exc}") from exc

    gen_secs = (time.monotonic() - (first_token_at or started))
    tps = tokens / gen_secs if gen_secs > 0 and tokens else 0.0
    _log_perf("llamafile", manager.model_label(), tokens=tokens)
    yield Chunk(done=True, truncated=truncated, tokens=tokens, tokens_per_second=tps)
