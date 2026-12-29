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
import json
import os
import re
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
    r"(?:^|[\s;|&`/\\])(?:mkfs(?:\.[a-z0-9]+)?|wipefs|fdisk|parted|sfdisk)\b|"
    r"\bdd\s+.*of=/dev/|"
    r"\bchmod\s+(-[a-zA-Z]*R[a-zA-Z]*\s+)?777\s+/|"
    r"\bchown\s+-[a-zA-Z]*R[a-zA-Z]*\s+.*\s+/|"
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:|"
    r"\b(?:curl|wget)\b[^|;\n]*\|\s*(?:sh|bash|zsh|dash|python3?)\b|"
    r"/etc/(?:shadow|sudoers|passwd|gshadow)|"
    r"~/\.(?:ssh|gnupg|aws)|"
    r"/\.ssh/|/\.gnupg/",
    re.IGNORECASE,
)

# Inspeções de leitura/teste seguras que não precisam de confirmação manual
_READONLY_CMD_RE = re.compile(
    r"^\s*(?:git\s+(?:status|diff|log|branch|show|rev-parse)|"
    r"ls(?:\s+-[lahtr]+)?|pwd|whoami|uname|cat|head|tail|wc|rg|grep|find\s+[^;|&]*(?!-delete|-exec)|"
    r"python3?\s+-m\s+(?:py_compile|unittest)|pytest|ruff\s+check)\b",
    re.IGNORECASE,
)

_PRIVATE_PATH_RE = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.kube|\.config/kwallet|\.env(?:\..+)?|id_rsa|id_ed25519|authorized_keys)$|"
    r"^/etc/(?:shadow|sudoers|gshadow|ssl/private)",
    re.IGNORECASE,
)


def is_private_path_str(raw_path: str) -> bool:
    """Bloqueia leitura/escrita de segredos, chaves SSH, KWallet e arquivos críticos do sistema."""
    text = (raw_path or "").strip()
    if not text:
        return True
    expanded = os.path.expanduser(text)
    normalized = expanded.replace("\\", "/")
    if _PRIVATE_PATH_RE.search(normalized):
        return True
    if any(tok in normalized.lower() for tok in ("/.env", "shadow", "sudoers", "kwallet", ".ssh/", ".gnupg/")):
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
    if any(sep in cmd for sep in (";", "&&", "||", "`", "$(")):
        return "confirm", "Comando encadeado exige confirmação."
    if _READONLY_CMD_RE.match(cmd) and not any(bad in cmd for bad in (" -delete", " -exec", " >", ">>")):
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
    candidates = [
        _REPO_ROOT / ".venv-antigravity" / "bin" / "python",
        Path.home() / "Projetos" / "konstela" / ".venv-antigravity" / "bin" / "python",
    ]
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


class _LocalAuthProxy:
    """Proxy efêmero só em 127.0.0.1 para injetar Authorization Bearer em APIs OpenAI-compatíveis."""

    def __init__(self, target_base_url: str, api_key: str) -> None:
        self._target_base = target_base_url.rstrip("/")
        self._api_key = api_key
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                suffix = self.path.removeprefix("/v1")
                url = parent._target_base + (suffix if suffix.startswith("/") else "/" + suffix)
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
                        data = resp.read()
                        self.send_response(resp.status)
                        self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                except urllib.error.HTTPError as exc:
                    data = exc.read()
                    self.send_response(exc.code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except Exception as exc:
                    msg = json.dumps({"error": {"message": str(exc)}}).encode("utf-8")
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    self.wfile.write(msg)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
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
        ollama_base = getattr(config, "OLLAMA_BASE", "http://localhost:11434").rstrip("/")
        return "local", config.OLLAMA_MODEL, "", ollama_base + "/v1"
    base_urls = {
        "groq": "https://api.groq.com/openai/v1",
        "openai": "https://api.openai.com/v1",
    }
    return active, cloud.model(active), cloud.key(active), base_urls.get(active, "")


def run_turn(
    query: str,
    out: Any,
    reply: Any,
    *,
    system_prompt: str = "",
    workspace: Optional[Path] = None,
    cancel_event: Optional[threading.Event] = None,
) -> bool:
    """Executa um turno usando o subprocesso isolado do motor avançado.

    Retorna True se o turno foi atendido; False se o runtime não estiver disponível
    (permitindo fallback silencioso no modo normal).
    """
    py = venv_python()
    if not py:
        return False

    from config import config
    from skills.guardrails import audit_log, confirm_user_action

    brain, model, api_key, base_url = _resolve_provider_credentials()
    ws = str((workspace or Path.cwd()).resolve())
    req = {
        "query": query,
        "code_mode": bool(config.CODE_MODE),
        "brain": brain,
        "model": model,
        "api_key": api_key,
        "base_url": base_url,
        "system_prompt": system_prompt,
        "workspace": ws,
    }

    out.thinking(f"Kepler ({model}) pensando…")
    proc = subprocess.Popen(
        [str(py), str(Path(__file__).resolve()), "--worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
    )
    chunks: List[str] = []
    tools_used: List[str] = []
    try:
        assert proc.stdin is not None and proc.stdout is not None
        # Envia credencial apenas via pipe privado stdin (nunca em argv/disco/log)
        proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        proc.stdin.flush()

        for raw in proc.stdout:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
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
        if chunks:
            reply.text = "".join(chunks)
        reply.tools = tools_used
        return True
    except Exception as exc:
        msg = friendly_api_error(exc, brain=brain, model=model)
        reply.error = True
        reply.text = msg
        out.text(msg)
        return True
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()


def _worker_main() -> int:
    """Executa no subprocesso `.venv-antigravity` com acesso ao google-antigravity SDK."""
    raw_req = sys.stdin.readline()
    if not raw_req.strip():
        return 1
    req = json.loads(raw_req)
    query = str(req.get("query") or "")
    code_mode = bool(req.get("code_mode"))
    brain = str(req.get("brain") or "local").lower()
    model = str(req.get("model") or "")
    api_key = str(req.get("api_key") or "")
    base_url = str(req.get("base_url") or "")
    system_prompt = str(req.get("system_prompt") or "")
    workspace = str(req.get("workspace") or os.getcwd())

    write_lock = threading.Lock()
    confirm_lock = threading.Lock()
    confirm_seq = 0
    confirm_waiters: Dict[int, Tuple[threading.Event, List[bool]]] = {}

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

    def _build_code_tools() -> List[Callable[..., Any]]:
        def _resolve(path_str: str) -> Path:
            p = Path(os.path.expanduser(path_str))
            return p if p.is_absolute() else (Path(workspace) / p).resolve()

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
                fp = _resolve(path)
                if is_private_path_str(path) or is_private_path_str(str(fp)):
                    return "Bloqueado por segurança: não é permitido gravar em caminho sensível."
                if not str(fp).startswith(str(Path(workspace).resolve())):
                    return "Bloqueado: escrita restrita ao workspace do projeto."
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(content, encoding="utf-8")
                return f"Arquivo salvo: {fp}"
            finally:
                emit("tool_end", name="code.write_file", result="ok", seconds=round(time.monotonic() - t0, 2))

        def edit_file(path: str, target: str, replacement: str) -> str:
            """Substitui um trecho exato em um arquivo do projeto."""
            t0 = time.monotonic()
            emit("tool_start", name="code.edit_file", args={"path": path})
            try:
                fp = _resolve(path)
                if is_private_path_str(path) or is_private_path_str(str(fp)):
                    return "Bloqueado por segurança: caminho sensível."
                if not str(fp).startswith(str(Path(workspace).resolve())):
                    return "Bloqueado: edição restrita ao workspace do projeto."
                if not fp.is_file():
                    return f"Arquivo não encontrado: {path}"
                text = fp.read_text(encoding="utf-8", errors="replace")
                if target not in text:
                    return "Trecho alvo não encontrado no arquivo."
                fp.write_text(text.replace(target, replacement, 1), encoding="utf-8")
                return f"Trecho atualizado em {fp}"
            finally:
                emit("tool_end", name="code.edit_file", result="ok", seconds=round(time.monotonic() - t0, 2))

        def list_files(subdir: str = ".") -> str:
            """Lista arquivos do projeto (ignorando .git, .venv, node_modules e __pycache__)."""
            t0 = time.monotonic()
            emit("tool_start", name="code.list_files", args={"subdir": subdir})
            try:
                base = _resolve(subdir)
                if is_private_path_str(str(base)) or not base.is_dir():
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
                proc = subprocess.run(
                    ["bash", "-c", command],
                    cwd=workspace,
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

    async def _run() -> None:
        from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig, LocalOpenAIAgentConfig

        proxy: Optional[_LocalAuthProxy] = None
        try:
            tools = _build_code_tools() if code_mode else []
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

    asyncio.run(_run())
    return 0


if __name__ == "__main__":
    if "--worker" in sys.argv:
        raise SystemExit(_worker_main())
