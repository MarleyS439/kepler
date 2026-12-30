"""
Motor opcional baseado no Google Antigravity SDK para o Kepler desktop e obrigatório no Kepler Code.

Características:
  • Mantém 100% do microfone (Whisper), voz (Piper), memória, KWallet e layout do Kepler intactos;
  • Roda o SDK em subprocesso isolado (`.venv-antigravity`) para não conflitar com as dependências do `.venv`;
  • No modo Código (`CODE_MODE=True` / `kepler --code`), é sempre o motor ativo e expõe ferramentas
    seguras de projeto, leitura/edição de arquivos e terminal com proteção rígida contra `sudo`,
    escalação de privilégio, comandos destrutivos e caminhos privados;
  • Suporta Ollama local, Gemini (via KWallet) e Groq/OpenAI via proxy local efêmero (`127.0.0.1`,
    chave exclusivamente em memória).
"""

from __future__ import annotations

import asyncio
import atexit
import hmac
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parents[2]
_STREAM_IDLE_TIMEOUT = 10.0
_FIRST_TOKEN_TIMEOUT = 40.0

# Bloqueios inegociáveis de escalação de privilégio e comandos destrutivos (igual ao harness seguro)
_HARD_BLOCK_CMD_RE = re.compile(
    r"(?:^|[\s;|&`/\\])(?:sudo|su|pkexec|doas|run0)\b|"
    r"(?:^|[\s;|&`/\\])r['\"]?m\s+.*(-[a-zA-Z]*[rfRF]|--recursive|--force)\s+(?:/|~|\$HOME|\$\{HOME\}|\.\.?)(?:\s|$|[;|&/])|"
    r"(?:^|[\s;|&`/\\])(?:mkfs(?:\.[a-z0-9]+)?|wipefs|fdisk|parted|sfdisk|shutdown|reboot|poweroff|halt)\b|"
    r"\bdd\s+.*of=/dev/|"
    r"\bchmod\s+(-[a-zA-Z]*R[a-zA-Z]*\s+)?0*777\s+/|"
    r"\bchown\s+-[a-zA-Z]*R[a-zA-Z]*\s+.*\s+/|"
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:|"
    r"\b(?:curl|wget)\b[^|;\n]*\|\s*(?:[a-z]*sh|python3?|perl|ruby|node)\b|"
    r"\b(?:bash|sh|zsh|dash)\s*<\s*\(\s*(?:curl|wget)\b|"
    r"\bfind\b.*\s-(?:delete|exec|execdir|ok|okdir|fprint|fprintf|fls)\b|"
    r"/etc/(?:shadow|sudoers|passwd|gshadow|ssl/private)|"
    r"/proc/(?:\d+|self)/environ\b|"
    r"(?:^|[\s/'\"])\.env(?:\.[A-Za-z0-9_-]+)?(?:\s|$|['\"/])|"
    r"~/\.(?:ssh|gnupg|aws|netrc|pgpass)|"
    r"/\.ssh/|/\.gnupg/|/\.netrc\b|/\.pgpass\b|kwallet|"
    r"\bgit\b.*\s(?:-c|--config-env)(?:\s|=)|"
    r"\bgit\b.*\s--(?:output|ext-diff|textconv)(?:\s|=)",
    re.IGNORECASE,
)

# Inspeções de leitura/teste seguras que não precisam de confirmação manual
_READONLY_CMD_RE = re.compile(
    r"^\s*(?:git\s+(?:status|diff|log|branch|show|rev-parse)|"
    r"ls(?:\s+-[lahtr]+)?|pwd|whoami|uname|cat|head|tail|wc|rg|grep|find|"
    r"python3?\s+-m\s+(?:py_compile|unittest)|pytest|ruff\s+check)\b",
    re.IGNORECASE,
)

_PRIVATE_PATH_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.kube|\.config/kwallet|\.env(?:\..+)?|"
    r"\.netrc|\.pgpass|\.bashrc|\.bash_profile|\.profile|\.zshrc|\.zshenv|"
    r"\.git/(?:hooks|config)|id_rsa|id_ed25519|id_ecdsa|id_dsa|authorized_keys)$|"
    r"\.(?:pem|p12|pfx|kdbx)$|"
    r"^/etc/(?:shadow|sudoers|passwd|gshadow|ssl/private)|"
    r"^/proc/(?:\d+|self)/environ$",
    re.IGNORECASE,
)

_CRITICAL_WRITE_NAMES = frozenset({
    ".bashrc", ".bash_profile", ".bash_login", ".profile",
    ".zshrc", ".zshenv", ".pam_environment", "authorized_keys",
})


def is_private_path_str(raw_path: str) -> bool:
    """Bloqueia leitura/escrita de segredos, chaves SSH, KWallet e arquivos críticos do sistema."""
    text = (raw_path or "").strip()
    if not text or "\x00" in text:
        return True
    expanded = os.path.expanduser(text)
    normalized = expanded.replace("\\", "/")
    if _PRIVATE_PATH_RE.search(normalized):
        return True
    parts_low = {p.lower() for p in normalized.split("/") if p}
    if parts_low & {".ssh", ".gnupg", ".aws", ".kube", "kwallet"}:
        return True
    if "/.git/hooks/" in normalized.lower() or normalized.lower().endswith("/.git/config"):
        return True
    return False


def _is_critical_write_target(fp: Path) -> bool:
    if fp.name in _CRITICAL_WRITE_NAMES:
        return True
    norm = str(fp).replace("\\", "/").lower()
    if "/.git/hooks/" in norm or norm.endswith("/.git/config") or norm.endswith("/.git/hooks"):
        return True
    return False


def check_command_safety(command: str) -> Tuple[str, str]:
    """Classifica um comando shell em ('block' | 'confirm' | 'allow', motivo).

    'block': recusado imediatamente (sudo, destrutivo, pipe remoto para shell, arquivos críticos).
    'allow': inspeção de leitura ou teste automatizado seguro.
    'confirm': requer autorização explícita do usuário antes de rodar.
    """
    cmd = (command or "").strip()
    if not cmd:
        return "block", "Comando vazio."
    if _HARD_BLOCK_CMD_RE.search(cmd):
        return "block", "Comando bloqueado por segurança (escalação de privilégio, comando destrutivo ou caminho sensível)."
    if any(sep in cmd for sep in (";", "&&", "||", "`", "$(", "<(", ">(", "\n", "\r")):
        return "confirm", "Comando encadeado exige confirmação."
    if any(ch in cmd for ch in (">", "<", "|")):
        return "confirm", "Redirecionamento ou pipe exige confirmação."
    if _READONLY_CMD_RE.match(cmd):
        if re.search(r"\bfind\b", cmd, re.IGNORECASE) and re.search(r"\s-(?:delete|exec|execdir|ok|okdir|fprint|fprintf|fls)\b", cmd, re.IGNORECASE):
            return "block", "Opção perigosa em find bloqueada."
        return "allow", "Inspeção/teste seguro."
    return "confirm", "Execução de comando exige confirmação."


def friendly_api_error(exc: Any, *, brain: str = "", model: str = "") -> str:
    """Converte erros técnicos de API em mensagem curta, clara e sem alarde."""
    raw = str(exc or "").strip()
    low = raw.lower()
    if any(k in low for k in ("429", "rate limit", "quota", "resource_exhausted", "too many requests")):
        return "Limite temporário do provedor atingido. Aguarde alguns segundos ou troque para outro modelo."
    if any(k in low for k in ("401", "403", "api_key", "api key", "invalid key", "unauthorized", "permission")):
        return "A chave de acesso deste provedor não foi aceita. Revise a chave em Configurações → Quem responde."
    if any(k in low for k in ("404", "not found", "model_not_found", "does not exist")):
        return f"O modelo {model or brain} não está disponível neste provedor. Selecione outro modelo."
    if any(k in low for k in ("timeout", "timed out", "deadline")):
        return "O modelo demorou mais do que o esperado para responder. Tente novamente ou escolha um modelo mais rápido."
    if any(k in low for k in ("connection", "connect", "unreachable", "dns", "network", "offline", "eof")):
        if brain == "local":
            return "Não consegui falar com o Ollama local. Verifique se ele está rodando (`ollama serve`)."
        return "Sem conexão com o provedor agora. Confira a internet ou use o modelo local."
    if "anthropic" in low or "claude" in low:
        return "O Claude ainda usa apenas o motor Kepler padrão. Troque o motor ou escolha Gemini, Groq ou local."
    return "Não foi possível concluir esta resposta agora. Tente novamente em instantes."


def venv_python() -> Optional[Path]:
    """Encontra o interpretador Python do ambiente isolado com google-antigravity."""
    candidates: List[Path] = []
    env_py = os.getenv("KEPLER_ANTIGRAVITY_PYTHON", "").strip()
    if env_py:
        candidates.append(Path(os.path.expanduser(env_py)))
    candidates.append(_REPO_ROOT / ".venv-antigravity" / "bin" / "python")
    for path in candidates:
        if path.is_file():
            return path
    return None


def is_available() -> bool:
    """Indica se o runtime isolado do motor avançado está instalado."""
    return venv_python() is not None


def should_use() -> bool:
    """Decide se o turno atual deve rodar no motor avançado.

    No modo Código (`CODE_MODE=True`), o uso é obrigatório. Fora dele, respeita `config.ENGINE`.
    """
    from config import config

    if config.CODE_MODE:
        return is_available()
    return getattr(config, "ENGINE", "kepler") == "antigravity" and is_available()


_ALLOWED_PROXY_BASES = frozenset({
    "https://api.groq.com/openai/v1",
    "https://api.openai.com/v1",
})
_ALLOWED_PROXY_PATHS = frozenset({
    "/chat/completions",
    "/responses",
    "/models",
    "/embeddings",
})
_MAX_PROXY_BODY_BYTES = 8 * 1024 * 1024
_SECRET_ENV_KEYS = frozenset({
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
})


class _LocalAuthProxy:
    """Proxy efêmero só em 127.0.0.1 para injetar Authorization Bearer em APIs OpenAI-compatíveis."""

    def __init__(self, target_base_url: str, api_key: str) -> None:
        normalized = (target_base_url or "").strip().rstrip("/")
        if normalized not in _ALLOWED_PROXY_BASES:
            raise ValueError(f"Destino de proxy não permitido: {target_base_url}")
        self._target_base = normalized
        self._api_key = api_key
        self._token = secrets.token_urlsafe(24)
        self._prefix = f"/{self._token}/v1"
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def _send_json_error(self, code: int, message: str) -> None:
                msg = json.dumps({"error": {"message": message}}).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)

            def do_POST(self) -> None:
                port = parent._server.server_address[1]
                host_hdr = (self.headers.get("Host") or "").strip().lower()
                if host_hdr not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                    self._send_json_error(403, "Forbidden host")
                    return
                if "?" in self.path or "#" in self.path or "\\" in self.path or ".." in self.path or "%2e" in self.path.lower() or "%2f" in self.path.lower():
                    self._send_json_error(400, "Invalid path")
                    return
                if not self.path.startswith(parent._prefix + "/"):
                    self._send_json_error(403, "Unauthorized")
                    return
                tok_part = self.path[1:].split("/", 1)[0]
                if not hmac.compare_digest(tok_part, parent._token):
                    self._send_json_error(403, "Unauthorized")
                    return
                suffix = self.path[len(parent._prefix):]
                if suffix not in _ALLOWED_PROXY_PATHS:
                    self._send_json_error(404, "Endpoint not allowed")
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    self._send_json_error(400, "Invalid Content-Length")
                    return
                if length < 0 or length > _MAX_PROXY_BODY_BYTES:
                    self._send_json_error(413, "Payload too large")
                    return
                body = self.rfile.read(length)
                url = parent._target_base + suffix
                req = urllib.request.Request(
                    url,
                    data=body,
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {parent._api_key}",
                        "User-Agent": "kepler/1.0",
                    },
                )
                try:
                    with urllib.request.urlopen(req, timeout=40) as resp:
                        data = resp.read(_MAX_PROXY_BODY_BYTES)
                        self.send_response(resp.status)
                        self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                except urllib.error.HTTPError as exc:
                    data = exc.read(1024 * 1024)
                    self.send_response(exc.code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception:
                    self._send_json_error(502, "Upstream request failed")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}{self._prefix}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="kp-auth-proxy")
        self._thread.start()

    def close(self) -> None:
        try:
            self._server.shutdown()
            self._server.server_close()
        except Exception:
            pass


def _resolve_provider_credentials() -> Tuple[str, str, str, str]:
    """Lê provedor ativo, modelo, chave e base_url diretamente da configuração/KWallet do Kepler."""
    from config import config
    from core import cloud

    active = cloud.answering()
    if not active or config.OFFLINE_MODE:
        if getattr(config, "LOCAL_BACKEND", "ollama") == "llamafile":
            from core import llamafile

            base = llamafile.manager.ensure_running().rstrip("/")
            model_id = llamafile.manager._cached_model_id or llamafile.manager.model_label()
            return "local", model_id, "", base + "/v1"
        ollama_base = getattr(config, "OLLAMA_BASE", "http://localhost:11434").rstrip("/")
        return "local", config.OLLAMA_MODEL, "", ollama_base + "/v1"
    base_urls = {
        "groq": "https://api.groq.com/openai/v1",
        "openai": "https://api.openai.com/v1",
    }
    return active, cloud.model(active), cloud.key(active), base_urls.get(active, "")


def _recent_history_block(max_turns: int = 4, max_chars: int = 2400) -> str:
    """Compacta os últimos turnos da conversa atual para manter continuidade sem inflar o contexto."""
    try:
        from memory.memory import HISTORY
    except Exception:
        return ""
    # Exclui o system prompt (0) e a pergunta atual (último item user)
    prior = [m for m in HISTORY[1:-1] if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()]
    if not prior:
        return ""
    recent = prior[-(max_turns * 2):]
    lines: List[str] = []
    used = 0
    for msg in recent:
        role = "Usuário" if msg["role"] == "user" else "Assistente"
        text = " ".join(str(msg.get("content") or "").split())[:500]
        line = f"{role}: {text}"
        if used + len(line) > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


class _PersistentWorker:
    """Mantém o subprocesso .venv-antigravity aquecido entre turnos, eliminando cold-start por mensagem."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._py: Optional[Path] = None

    def acquire(self, py: Path) -> subprocess.Popen[str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._py == py:
                return self._proc
            self._kill_locked()
            proc = subprocess.Popen(
                [str(py), str(Path(__file__).resolve()), "--worker", "--persistent"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            self._proc = proc
            self._py = py
            return proc

    def reset(self) -> None:
        with self._lock:
            self._kill_locked()

    def _kill_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._py = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except OSError:
                    pass
            except OSError:
                pass


_worker_pool = _PersistentWorker()
atexit.register(_worker_pool.reset)


def shutdown() -> None:
    """Encerra o worker persistente do Antigravity SDK (se ativo)."""
    _worker_pool.reset()


def run_turn(
    query: str,
    out: Any,
    reply: Any,
    *,
    system_prompt: str = "",
    workspace: Optional[Path] = None,
    cancel_event: Optional[threading.Event] = None,
) -> bool:
    """Executa um turno usando o worker persistente isolado do Antigravity SDK.

    Retorna True se o turno foi atendido; False se o runtime não estiver disponível
    (permitindo fallback silencioso no modo normal).
    """
    py = venv_python()
    if not py:
        return False

    from config import config
    from core.llm import LLMError
    from skills.guardrails import audit_log, confirm_user_action

    try:
        brain, model, api_key, base_url = _resolve_provider_credentials()
    except LLMError as exc:
        reply.error = True
        reply.text = str(exc)
        out.text(reply.text)
        return True
    ws = str((workspace or Path.cwd()).resolve())
    history_block = _recent_history_block()
    prompt_query = (
        f"[Contexto recente da conversa]\n{history_block}\n\n[Pedido atual]\n{query}"
        if history_block
        else query
    )
    req = {
        "type": "turn",
        "query": prompt_query,
        "code_mode": bool(config.CODE_MODE),
        "brain": brain,
        "model": model,
        "api_key": api_key,
        "base_url": base_url,
        "system_prompt": system_prompt,
        "workspace": ws,
    }

    out.thinking(f"Kepler ({model}) pensando…")
    proc = _worker_pool.acquire(py)
    chunks: List[str] = []
    tools_used: List[str] = []
    dirty = False
    try:
        assert proc.stdin is not None and proc.stdout is not None
        # Envia credencial apenas via pipe privado stdin (nunca em argv/disco/log)
        try:
            proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        except BrokenPipeError:
            _worker_pool.reset()
            proc = _worker_pool.acquire(py)
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        for raw in proc.stdout:
            if cancel_event and cancel_event.is_set():
                dirty = True
                break
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            kind = ev.get("type")
            if kind == "text":
                delta = str(ev.get("delta") or "")
                if delta:
                    chunks.append(delta)
                    out.text(delta)
            elif kind == "thinking":
                out.thinking(str(ev.get("label") or "Analisando…"))
            elif kind == "tool_start":
                name = str(ev.get("name") or "")
                tools_used.append(name)
                out.tool_start(name, ev.get("args") or {})
            elif kind == "tool_end":
                out.tool_end(
                    str(ev.get("name") or ""),
                    str(ev.get("result") or ""),
                    float(ev.get("seconds") or 0.0),
                )
            elif kind == "confirm_request":
                req_id = int(ev.get("id") or 0)
                cmd = str(ev.get("command") or "")
                status, reason = check_command_safety(cmd)
                if status == "block":
                    allowed = False
                    audit_log("code", "exec", cmd, f"BLOCKED: {reason}")
                elif status == "allow":
                    allowed = True
                    audit_log("code", "exec", cmd, "ALLOWED_READONLY")
                else:
                    allowed = bool(confirm_user_action("Executar comando no projeto", cmd))
                    audit_log("code", "exec", cmd, "ALLOWED" if allowed else "DENIED_BY_USER")
                proc.stdin.write(json.dumps({"type": "confirm_response", "id": req_id, "allow": allowed}) + "\n")
                proc.stdin.flush()
            elif kind == "error":
                msg = str(ev.get("message") or "Não foi possível concluir a resposta agora.")
                reply.error = True
                reply.text = msg
                out.text(msg)
                return True
            elif kind == "done":
                break
        else:
            dirty = True
        if chunks:
            reply.text = "".join(chunks)
        reply.tools = tools_used
        return True
    except Exception as exc:
        dirty = True
        msg = friendly_api_error(exc, brain=brain, model=model)
        reply.error = True
        reply.text = msg
        out.text(msg)
        return True
    finally:
        if dirty or proc.poll() is not None:
            _worker_pool.reset()


def _worker_main(persistent: bool = False) -> int:
    """Executa no subprocesso `.venv-antigravity` com acesso ao google-antigravity SDK."""
    # Pré-importa o SDK uma única vez para que os próximos turnos comecem imediatamente
    from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig, LocalOpenAIAgentConfig

    write_lock = threading.Lock()
    confirm_lock = threading.Lock()
    confirm_seq = 0
    confirm_waiters: Dict[int, Tuple[threading.Event, List[bool]]] = {}
    turn_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()

    def emit(event_type: str, **payload: Any) -> None:
        line = json.dumps({"type": event_type, **payload}, ensure_ascii=False) + "\n"
        with write_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    def _stdin_loop() -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("type") == "confirm_response":
                rid = int(msg.get("id") or 0)
                with confirm_lock:
                    waiter = confirm_waiters.get(rid)
                if waiter:
                    evt, box = waiter
                    box[0] = bool(msg.get("allow"))
                    evt.set()
            else:
                turn_queue.put(msg)
        turn_queue.put(None)

    threading.Thread(target=_stdin_loop, daemon=True).start()

    def _ask_confirm(command: str) -> bool:
        nonlocal confirm_seq
        evt = threading.Event()
        box = [False]
        with confirm_lock:
            confirm_seq += 1
            rid = confirm_seq
            confirm_waiters[rid] = (evt, box)
        emit("confirm_request", id=rid, command=command)
        evt.wait(timeout=120.0)
        with confirm_lock:
            confirm_waiters.pop(rid, None)
        return box[0]

    def _build_code_tools(workspace: str) -> List[Callable[..., Any]]:
        ws_root = Path(workspace).resolve()

        def _resolve(path_str: str) -> Path:
            p = Path(os.path.expanduser(path_str))
            return (p if p.is_absolute() else (ws_root / p)).resolve()

        def _inside_workspace(fp: Path) -> bool:
            try:
                return fp.is_relative_to(ws_root)
            except ValueError:
                return False

        def read_file(path: str, max_chars: int = 16000) -> str:
            """Lê o conteúdo de um arquivo do projeto (bloqueia arquivos privados como .ssh, .env e /etc/shadow)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.read_file", args={"path": path})
            try:
                if is_private_path_str(path):
                    return "Bloqueado por segurança: arquivo sensível/privado."
                fp = _resolve(path)
                if is_private_path_str(str(fp)) or not fp.is_file():
                    return f"Arquivo não encontrado ou bloqueado: {path}"
                return fp.read_text(encoding="utf-8", errors="replace")[:max_chars]
            finally:
                emit("tool_end", name="code.read_file", result="ok", seconds=round(time.monotonic() - t0, 2))

        def write_file(path: str, content: str) -> str:
            """Cria ou sobrescreve um arquivo dentro do workspace do projeto."""
            t0 = time.monotonic()
            emit("tool_start", name="code.write_file", args={"path": path})
            try:
                raw_target = Path(os.path.expanduser(path))
                candidate = raw_target if raw_target.is_absolute() else (ws_root / raw_target)
                fp = candidate.resolve()
                if is_private_path_str(path) or is_private_path_str(str(fp)) or _is_critical_write_target(fp):
                    return "Bloqueado por segurança: não é permitido gravar em caminho sensível."
                if not _inside_workspace(fp):
                    return "Bloqueado: escrita restrita ao workspace do projeto."
                if candidate.is_symlink() and not _inside_workspace(candidate.resolve()):
                    return "Bloqueado: link simbólico aponta para fora do workspace."
                fp.parent.mkdir(parents=True, exist_ok=True)
                flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(fp), flags, 0o644)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                return f"Arquivo salvo: {fp}"
            finally:
                emit("tool_end", name="code.write_file", result="ok", seconds=round(time.monotonic() - t0, 2))

        def edit_file(path: str, target: str, replacement: str) -> str:
            """Substitui um trecho exato em um arquivo do projeto."""
            t0 = time.monotonic()
            emit("tool_start", name="code.edit_file", args={"path": path})
            try:
                fp = _resolve(path)
                if is_private_path_str(path) or is_private_path_str(str(fp)) or _is_critical_write_target(fp):
                    return "Bloqueado por segurança: caminho sensível."
                if not _inside_workspace(fp):
                    return "Bloqueado: edição restrita ao workspace do projeto."
                if not fp.is_file():
                    return f"Arquivo não encontrado: {path}"
                text = fp.read_text(encoding="utf-8", errors="replace")
                if target not in text:
                    return "Trecho alvo não encontrado no arquivo."
                flags = os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(fp), flags)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text.replace(target, replacement, 1))
                return f"Trecho atualizado em {fp}"
            finally:
                emit("tool_end", name="code.edit_file", result="ok", seconds=round(time.monotonic() - t0, 2))

        def list_files(subdir: str = ".") -> str:
            """Lista arquivos do projeto (ignorando .git, .venv, node_modules e __pycache__)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.list_files", args={"subdir": subdir})
            try:
                base = _resolve(subdir)
                if is_private_path_str(subdir) or is_private_path_str(str(base)) or not base.is_dir():
                    return f"Diretório inválido: {subdir}"
                items: List[str] = []
                skip = {".git", ".venv", ".venv-antigravity", "__pycache__", "node_modules"}
                for root, dirs, files in os.walk(base):
                    dirs[:] = sorted(d for d in dirs if d not in skip)
                    for fn in sorted(files):
                        rel = os.path.relpath(os.path.join(root, fn), base)
                        items.append(rel)
                        if len(items) >= 200:
                            return "\n".join(items) + "\n… (truncado)"
                return "\n".join(items) if items else "(vazio)"
            finally:
                emit("tool_end", name="code.list_files", result="ok", seconds=round(time.monotonic() - t0, 2))

        def run_command(command: str) -> str:
            """Executa um comando no workspace do projeto. `sudo`, `su`, `pkexec`, `doas` e comandos destrutivos são bloqueados."""
            t0 = time.monotonic()
            emit("tool_start", name="code.run_command", args={"command": command[:100]})
            try:
                status, reason = check_command_safety(command)
                if status == "block":
                    return f"Bloqueado por segurança: {reason}"
                if status == "confirm" and not _ask_confirm(command):
                    return "Comando negado pelo usuário."
                clean_env = {k: v for k, v in os.environ.items() if k not in _SECRET_ENV_KEYS}
                proc = subprocess.run(
                    ["bash", "-c", command],
                    cwd=str(ws_root),
                    env=clean_env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                out_text = (proc.stdout + proc.stderr).strip()
                if len(out_text) > 12000:
                    out_text = out_text[:12000] + "\n… (truncado)"
                return f"[exit {proc.returncode}]\n{out_text}" if out_text else f"[exit {proc.returncode}]"
            except subprocess.TimeoutExpired:
                return "Erro: comando excedeu o tempo limite (60s)."
            finally:
                emit("tool_end", name="code.run_command", result="ok", seconds=round(time.monotonic() - t0, 2))

        return [read_file, write_file, edit_file, list_files, run_command]

    async def _run_one(req: Dict[str, Any]) -> None:
        query = str(req.get("query") or "")
        code_mode = bool(req.get("code_mode"))
        brain = str(req.get("brain") or "local").lower()
        model = str(req.get("model") or "")
        api_key = str(req.get("api_key") or "")
        base_url = str(req.get("base_url") or "")
        system_prompt = str(req.get("system_prompt") or "")
        workspace = str(req.get("workspace") or os.getcwd())

        proxy: Optional[_LocalAuthProxy] = None
        try:
            tools = _build_code_tools(workspace) if code_mode else []
            caps = CapabilitiesConfig(enabled_tools=[], enable_subagents=False)
            instructions = (
                system_prompt
                or "Você é o Kepler, assistente inteligente e versátil em português brasileiro. "
                   "Dê respostas completas, claras e bem estruturadas, sem cortar explicações importantes."
            )
            if code_mode:
                instructions += (
                    f"\nVocê está no modo Kepler Code no workspace: {workspace}. "
                    "Trabalhe de forma fluida e objetiva: inspecione (list_files/read_file), implemente (edit_file/write_file) "
                    "e valide (run_command) em sequência sempre que fizer sentido. "
                    "Use SEMPRE as ferramentas reais — nunca simule saídas ou JSON de ferramentas no texto. "
                    "Ao final, resuma brevemente o que mudou e como foi verificado. "
                    "Nunca tente usar sudo, su, pkexec, doas ou alterar arquivos de sistema/credenciais."
                )

            if brain == "gemini":
                if not api_key:
                    raise RuntimeError("Chave do Gemini ausente.")
                cfg: Any = LocalAgentConfig(
                    model=model or "gemini-3.5-flash-lite",
                    api_key=api_key,
                    system_instructions=instructions,
                    capabilities=caps,
                    tools=tools,
                    workspaces=[workspace] if code_mode else None,
                )
            elif brain in ("groq", "openai"):
                if not api_key:
                    raise RuntimeError(f"Chave do provedor {brain} ausente.")
                proxy = _LocalAuthProxy(base_url, api_key)
                cfg = LocalOpenAIAgentConfig(
                    model=model,
                    base_url=proxy.base_url,
                    system_instructions=instructions,
                    capabilities=caps,
                    tools=tools,
                    workspaces=[workspace] if code_mode else None,
                ).lightweight()
            elif brain == "claude":
                raise RuntimeError("anthropic_unsupported")
            else:
                cfg = LocalOpenAIAgentConfig(
                    model=model,
                    base_url=base_url or "http://localhost:11434/v1",
                    system_instructions=instructions,
                    capabilities=caps,
                    tools=tools,
                    workspaces=[workspace] if code_mode else None,
                ).lightweight()

            async with Agent(cfg) as agent:
                resp = await agent.chat(query)
                it = resp.__aiter__()
                started = False
                first_timeout = 90.0 if brain == "local" else _FIRST_TOKEN_TIMEOUT
                while True:
                    timeout = _STREAM_IDLE_TIMEOUT if started else first_timeout
                    try:
                        delta = await asyncio.wait_for(it.__anext__(), timeout=timeout)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        if not started:
                            emit("error", message=friendly_api_error("timeout", brain=brain, model=model))
                            return
                        break
                    if delta:
                        started = True
                        emit("text", delta=delta)
            emit("done")
        except Exception as exc:
            emit("error", message=friendly_api_error(exc, brain=brain, model=model))
        finally:
            if proxy is not None:
                proxy.close()

    while True:
        req = turn_queue.get()
        if req is None:
            break
        asyncio.run(_run_one(req))
        if not persistent:
            break
    return 0


if __name__ == "__main__":
    if "--worker" in sys.argv:
        raise SystemExit(_worker_main(persistent="--persistent" in sys.argv))
