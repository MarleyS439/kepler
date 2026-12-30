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
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from core import code_tools  # noqa: E402
from core.code_tools import (  # noqa: E402
    check_command_safety as check_command_safety,
    is_private_path_str as is_private_path_str,
)

_STREAM_IDLE_TIMEOUT = 10.0
_FIRST_TOKEN_TIMEOUT = 40.0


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
    """Decide se o turno atual deve rodar no motor Antigravity SDK.

    No modo Código (`CODE_MODE=True`), respeita `config.active_engine()`:
    usa Antigravity SDK por padrão para APIs na nuvem (Gemini/Groq/OpenAI) e
    Kepler Python nativo para modelos locais offline (salvo `/engine antigravity`).
    """
    from config import config

    if config.CODE_MODE:
        return config.active_engine() == "antigravity" and is_available()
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
    ws = str((workspace or config.active_workspace()).resolve())
    history_block = _recent_history_block()
    prompt_query = (
        f"[Contexto recente da conversa]\n{history_block}\n\n[Pedido atual]\n{query}"
        if history_block
        else query
    )
    approval_mode = getattr(config, "CODE_APPROVAL", "ask")
    req = {
        "type": "turn",
        "query": prompt_query,
        "code_mode": bool(config.CODE_MODE),
        "approval_mode": approval_mode,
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
                req_kind = str(ev.get("kind") or "command")
                diff_preview = str(ev.get("diff_preview") or "")
                always_edit = False
                if req_kind == "command":
                    cmd = str(ev.get("command") or "")
                    status, reason = check_command_safety(cmd, approval_mode=getattr(config, "CODE_APPROVAL", "ask"))
                    if status == "block":
                        allowed = False
                        audit_log("code", "exec", cmd, f"BLOCKED: {reason}")
                    elif status == "allow":
                        allowed = True
                        audit_log("code", "exec", cmd, "ALLOWED_READONLY")
                    else:
                        allowed = bool(confirm_user_action("Executar comando no projeto", cmd))
                        audit_log("code", "exec", cmd, "ALLOWED" if allowed else "DENIED_BY_USER")
                else:
                    label = str(ev.get("label") or f"Alterar arquivo ({req_kind})")
                    detail = str(ev.get("detail") or "")
                    if getattr(config, "CODE_APPROVAL", "ask") == "auto-edit":
                        allowed = True
                    else:
                        from ui import prompt as ui_prompt

                        if hasattr(ui_prompt, "confirm_code_action"):
                            decision = ui_prompt.confirm_code_action(label, detail, diff_preview=diff_preview, allow_always=True)
                            allowed = decision in ("allow", "always")
                            always_edit = decision == "always"
                            if always_edit:
                                config.set_code_approval("auto-edit")
                        else:
                            allowed = bool(confirm_user_action(label, detail, diff_preview=diff_preview))
                    audit_log("code", req_kind, detail, "ALLOWED" if allowed else "DENIED_BY_USER")
                proc.stdin.write(
                    json.dumps({"type": "confirm_response", "id": req_id, "allow": allowed, "always_edit": always_edit}) + "\n"
                )
                proc.stdin.flush()
            elif kind == "error":
                # Se o modelo local ou provedor não for compatível com o SDK (ex: Claude ou HTTP 400 em tool call),
                # cai automaticamente para o motor padrão Python sem perder o pedido do usuário.
                if ev.get("fallback_python") and not chunks and not tools_used:
                    return False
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
    confirm_waiters: Dict[int, Tuple[threading.Event, List[Tuple[bool, bool]]]] = {}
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
                    box[0] = (bool(msg.get("allow")), bool(msg.get("always_edit")))
                    evt.set()
            else:
                turn_queue.put(msg)
        turn_queue.put(None)

    threading.Thread(target=_stdin_loop, daemon=True).start()

    def _ask_confirm(
        *,
        kind: str = "command",
        command: str = "",
        label: str = "",
        detail: str = "",
        diff_preview: str = "",
    ) -> Tuple[bool, bool]:
        nonlocal confirm_seq
        evt = threading.Event()
        box: List[Tuple[bool, bool]] = [(False, False)]
        with confirm_lock:
            confirm_seq += 1
            rid = confirm_seq
            confirm_waiters[rid] = (evt, box)
        emit(
            "confirm_request",
            id=rid,
            kind=kind,
            command=command,
            label=label,
            detail=detail,
            diff_preview=diff_preview,
        )
        evt.wait(timeout=180.0)
        with confirm_lock:
            confirm_waiters.pop(rid, None)
        return box[0]

    def _build_code_tools(workspace: str, approval_mode: str) -> List[Callable[..., Any]]:
        ws_root = Path(workspace).resolve()
        state = {"approval": approval_mode}

        def read_file(path: str, start_line: int = 1, end_line: int = 0, max_chars: int = 16000) -> str:
            """Lê um arquivo do projeto com números de linha (use start_line/end_line em arquivos grandes)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.read_file", args={"path": path})
            res = "ok"
            try:
                out_text = code_tools.read_file_lines(
                    ws_root, path, start_line=start_line, end_line=end_line, max_chars=max_chars
                )
                if out_text.startswith(("Bloqueado", "Arquivo não encontrado", "Erro")):
                    res = out_text
                return out_text
            finally:
                emit("tool_end", name="code.read_file", result=res, seconds=round(time.monotonic() - t0, 2))

        def search_code(query: str, glob: str = "", max_results: int = 40) -> str:
            """Busca rápida por texto ou regex no código do workspace (ignora .git, .venv, node_modules e segredos)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.search_code", args={"query": query, **({"glob": glob} if glob else {})})
            try:
                return code_tools.search_code(ws_root, query, glob=glob, max_results=max_results)
            finally:
                emit("tool_end", name="code.search_code", result="ok", seconds=round(time.monotonic() - t0, 2))

        def write_file(path: str, content: str) -> str:
            """Cria ou sobrescreve um arquivo dentro do workspace (com diff, backup para undo e aprovação)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.write_file", args={"path": path})
            tool_res = "ok"
            try:
                status, reason, fp = code_tools.check_write_safety(path, ws_root, approval_mode=state["approval"])
                if status == "block" or fp is None:
                    tool_res = f"🛡️ {reason}"
                    return tool_res
                existed = fp.is_file()
                old_text = fp.read_text(encoding="utf-8", errors="replace") if existed else ""
                rel = str(fp.relative_to(ws_root))
                diff_txt = code_tools.unified_diff_preview(rel, old_text, content)
                if status == "confirm":
                    allowed, always_edit = _ask_confirm(
                        kind="write",
                        label=f"{'Sobrescrever' if existed else 'Criar'} arquivo",
                        detail=rel,
                        diff_preview=diff_txt,
                    )
                    if always_edit:
                        state["approval"] = "auto-edit"
                    if not allowed:
                        tool_res = "Escrita negada pelo usuário."
                        return tool_res
                code_tools.save_undo_snapshot(fp, existed, old_text)
                fp.parent.mkdir(parents=True, exist_ok=True)
                flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(fp), flags, 0o644)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                tool_res = f"Arquivo salvo: {rel}\n{diff_txt}"
                return tool_res
            finally:
                emit("tool_end", name="code.write_file", result=tool_res, seconds=round(time.monotonic() - t0, 2))

        def edit_file(path: str, target: str, replacement: str) -> str:
            """Substitui um trecho exato e único em um arquivo do projeto (com diff, backup para undo e aprovação)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.edit_file", args={"path": path})
            tool_res = "ok"
            try:
                status, reason, fp = code_tools.check_write_safety(path, ws_root, approval_mode=state["approval"])
                if status == "block" or fp is None:
                    tool_res = f"🛡️ {reason}"
                    return tool_res
                if not fp.is_file():
                    tool_res = f"Erro: arquivo não encontrado: {path}"
                    return tool_res
                old_text = fp.read_text(encoding="utf-8", errors="replace")
                occurrences = old_text.count(target)
                if occurrences == 0:
                    tool_res = "Erro: trecho alvo não encontrado no arquivo. Leia o arquivo novamente para conferir."
                    return tool_res
                if occurrences > 1:
                    tool_res = f"Erro: trecho alvo aparece {occurrences} vezes; inclua mais linhas de contexto para ser único."
                    return tool_res
                new_text = old_text.replace(target, replacement, 1)
                rel = str(fp.relative_to(ws_root))
                diff_txt = code_tools.unified_diff_preview(rel, old_text, new_text)
                if status == "confirm":
                    allowed, always_edit = _ask_confirm(
                        kind="edit",
                        label="Editar arquivo",
                        detail=rel,
                        diff_preview=diff_txt,
                    )
                    if always_edit:
                        state["approval"] = "auto-edit"
                    if not allowed:
                        tool_res = "Edição negada pelo usuário."
                        return tool_res
                code_tools.save_undo_snapshot(fp, True, old_text)
                flags = os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(fp), flags)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(new_text)
                tool_res = f"Editado: {rel}\n{diff_txt}"
                return tool_res
            finally:
                emit("tool_end", name="code.edit_file", result=tool_res, seconds=round(time.monotonic() - t0, 2))

        def undo_edit() -> str:
            """Reverte a última edição ou criação de arquivo feita no workspace."""
            t0 = time.monotonic()
            emit("tool_start", name="code.undo_edit", args={})
            tool_res = "ok"
            try:
                tool_res = code_tools.undo_last_edit(ws_root)
                return tool_res
            finally:
                emit("tool_end", name="code.undo_edit", result=tool_res, seconds=round(time.monotonic() - t0, 2))

        def list_files(subdir: str = ".") -> str:
            """Lista arquivos do projeto (ignorando .git, .venv, node_modules e __pycache__)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.list_files", args={"subdir": subdir})
            try:
                return code_tools.list_project_files(ws_root, subdir)
            finally:
                emit("tool_end", name="code.list_files", result="ok", seconds=round(time.monotonic() - t0, 2))

        def run_command(command: str) -> str:
            """Executa um comando no workspace do projeto. Leitura/testes rodam direto; comandos mutantes pedem aprovação; sudo e destrutivos são bloqueados."""
            t0 = time.monotonic()
            emit("tool_start", name="code.run_command", args={"command": command[:100]})
            tool_res = "ok"
            try:
                status, reason = check_command_safety(command, approval_mode=state["approval"])
                if status == "block":
                    tool_res = f"🛡️ {reason}"
                    return tool_res
                if status == "confirm":
                    allowed, _ = _ask_confirm(kind="command", command=command)
                    if not allowed:
                        tool_res = "Comando negado pelo usuário."
                        return tool_res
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
                if proc.returncode != 0:
                    tool_res = f"Erro [exit {proc.returncode}]"
                return f"[exit {proc.returncode}]\n{out_text}" if out_text else f"[exit {proc.returncode}]"
            except subprocess.TimeoutExpired:
                tool_res = "Erro: comando excedeu o tempo limite (60s)."
                return tool_res
            finally:
                emit("tool_end", name="code.run_command", result=tool_res, seconds=round(time.monotonic() - t0, 2))

        return [read_file, search_code, list_files, edit_file, write_file, undo_edit, run_command]

    async def _run_one(req: Dict[str, Any]) -> None:
        query = str(req.get("query") or "")
        code_mode = bool(req.get("code_mode"))
        approval_mode = str(req.get("approval_mode") or "ask")
        brain = str(req.get("brain") or "local").lower()
        model = str(req.get("model") or "")
        api_key = str(req.get("api_key") or "")
        base_url = str(req.get("base_url") or "")
        system_prompt = str(req.get("system_prompt") or "")
        workspace = str(req.get("workspace") or os.getcwd())

        proxy: Optional[_LocalAuthProxy] = None
        try:
            tools = _build_code_tools(workspace, approval_mode) if code_mode else []
            caps = CapabilitiesConfig(enabled_tools=[], enable_subagents=False)
            instructions = (
                system_prompt
                or "Você é o Kepler, assistente inteligente e versátil em português brasileiro. "
                   "Dê respostas completas, claras e bem estruturadas, sem cortar explicações importantes."
            )
            if code_mode:
                instructions += (
                    f"\nVocê está no modo Kepler Code no workspace: {workspace}. "
                    "Trabalhe de forma fluida e objetiva: inspecione (list_files/search_code/read_file), implemente (edit_file/write_file), "
                    "desfaça se errar (undo_edit) e valide (run_command) em sequência sempre que fizer sentido. "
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
                emit("error", message="anthropic_unsupported", fallback_python=True)
                return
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
                first_timeout = 180.0 if brain == "local" else _FIRST_TOKEN_TIMEOUT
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
            low = str(exc).lower()
            fallback_py = brain == "local" and any(k in low for k in ("400", "bad request", "tool", "does not support"))
            emit("error", message=friendly_api_error(exc, brain=brain, model=model), fallback_python=fallback_py)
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
