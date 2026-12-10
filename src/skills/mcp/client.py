"""
Cliente MCP (Model Context Protocol): o Kepler usa as ferramentas de servidores MCP como habilidades.

Os servidores ficam em ~/.voice_assistant/mcp.json, no mesmo formato do Claude Desktop:

    {"mcpServers": {
        "arquivos": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/eu/Documentos"]},
        "github": {"command": "github-mcp-server", "args": ["stdio"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "kwallet:github"}},
        "remoto": {"url": "https://exemplo.com/mcp", "headers": {"Authorization": "kwallet:remoto"}}
    }}

Segredos nunca ficam no arquivo: "kwallet:<nome>" é lido do KWallet (entrada "mcp-<nome>" da pasta Kepler),
guardado antes com /mcp segredo <nome> <valor>. Servidores locais conversam pela entrada e saída padrão; remotos,
por HTTP ("Streamable HTTP"). Servidores que exigem login OAuth não são suportados: use um token.
"""

import itertools
import json
import os
import shutil
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from config.paths import BASE_DIR
from core import wallet

CONFIG_FILE = BASE_DIR / "mcp.json"
LOG_DIR = BASE_DIR / "mcp-logs"
PROTOCOL = "2025-06-18"
START_SECONDS = 60
CALL_SECONDS = 120
SECRET_PREFIX = "kwallet:"


class McpError(RuntimeError):
    """Falha de um servidor MCP, com mensagem pronta para o usuário."""


def secret_entry(name: str) -> str:
    return f"mcp-{name}"


def _resolve(values: Dict[str, Any]) -> Dict[str, str]:
    """Troca "kwallet:<nome>" pelo segredo guardado. Raises McpError se faltar."""
    resolved = {}
    for key, value in (values or {}).items():
        text = str(value)
        if text.startswith(SECRET_PREFIX):
            name = text[len(SECRET_PREFIX):].strip()
            found = wallet.read(secret_entry(name))
            if not found:
                raise McpError(f"falta o segredo '{name}' no KWallet (guarde com /mcp segredo {name} <valor>)")
            text = found
        resolved[str(key)] = text
    return resolved


class Connection:
    """Um canal JSON-RPC com o servidor."""

    def request(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = CALL_SECONDS) -> Dict[str, Any]:
        raise NotImplementedError

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    @staticmethod
    def _result(message: Dict[str, Any]) -> Dict[str, Any]:
        if "error" in message:
            error = message["error"] or {}
            raise McpError(str(error.get("message") or error)[:300])
        result = message.get("result")
        return result if isinstance(result, dict) else {}


class Stdio(Connection):
    """Servidor local: um processo filho que fala JSON-RPC, uma mensagem por linha."""

    def __init__(self, name: str, command: str, args: List[str], env: Dict[str, str], cwd: str = "") -> None:
        if not shutil.which(command) and not Path(command).is_file():
            raise McpError(f"o comando '{command}' não foi encontrado")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        # O stderr do servidor pode conter tokens resolvidos do KWallet: log restrito ao dono (0600)
        _log_fd = os.open(LOG_DIR / f"{name}.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        self._log = os.fdopen(_log_fd, "ab")  # noqa: SIM115 - fica aberto enquanto o servidor rodar
        try:
            self.process = subprocess.Popen(
                [command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log,
                env={**os.environ, **env}, cwd=cwd or None, start_new_session=True,
            )
        except OSError as exc:
            self._log.close()
            raise McpError(f"não consegui iniciar '{command}': {exc.strerror or exc}") from None
        self._ids = itertools.count(1)
        self._pending: Dict[int, Tuple[threading.Event, List[Dict[str, Any]]]] = {}
        self._write_lock = threading.Lock()
        self.on_notification: Optional[Callable[[str], None]] = None
        threading.Thread(target=self._read, daemon=True, name=f"mcp-{name}").start()

    def _write(self, message: Dict[str, Any]) -> None:
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode()
        with self._write_lock:
            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
            except (OSError, ValueError):
                raise McpError("o servidor fechou") from None

    def _read(self) -> None:
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message:
                self._answer_server(message)
            elif message.get("id") in self._pending:
                event, holder = self._pending[message["id"]]
                holder.append(message)
                event.set()
        # O processo terminou: ninguém fica esperando à toa
        for event, holder in list(self._pending.values()):
            holder.append({"error": {"message": "o servidor fechou"}})
            event.set()

    def _answer_server(self, message: Dict[str, Any]) -> None:
        """Pedidos e avisos que o servidor faz ao cliente."""
        method, ident = message["method"], message.get("id")
        if ident is None:
            if self.on_notification:
                self.on_notification(method)
            return
        if method == "ping":
            reply: Dict[str, Any] = {"result": {}}
        elif method == "roots/list":
            reply = {"result": {"roots": []}}
        else:
            reply = {"error": {"code": -32601, "message": "o Kepler não oferece isso"}}
        try:
            self._write({"jsonrpc": "2.0", "id": ident, **reply})
        except McpError:
            pass

    def request(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = CALL_SECONDS) -> Dict[str, Any]:
        ident = next(self._ids)
        event, holder = threading.Event(), []
        self._pending[ident] = (event, holder)
        try:
            self._write({"jsonrpc": "2.0", "id": ident, "method": method, **({"params": params} if params is not None else {})})
            if not event.wait(timeout):
                raise McpError(f"o servidor não respondeu em {timeout:.0f} s")
            return self._result(holder[0])
        finally:
            self._pending.pop(ident, None)

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        self._write({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def close(self) -> None:
        try:
            self.process.stdin.close()
            self.process.wait(timeout=2)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except OSError:
                    pass
        try:
            self.process.stdout.close()
        except (OSError, ValueError):
            pass
        self._log.close()


class Http(Connection):
    """Servidor remoto por Streamable HTTP: cada mensagem é um POST; a resposta vem em JSON ou em SSE."""

    def __init__(self, url: str, headers: Dict[str, str]) -> None:
        self.url, self.headers = url, headers
        self.session: str = ""
        self._ids = itertools.count(1)
        self._initialized = False

    def _post(self, message: Dict[str, Any], timeout: float) -> requests.Response:
        headers = {**self.headers, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self._initialized:
            headers["MCP-Protocol-Version"] = PROTOCOL
        try:
            response = requests.post(self.url, json=message, headers=headers, stream=True, timeout=(10, timeout))
        except requests.exceptions.RequestException as exc:
            raise McpError(f"o servidor não respondeu ({exc.__class__.__name__})") from None
        self.session = response.headers.get("Mcp-Session-Id", self.session)
        if response.status_code in (401, 403):
            raise McpError("o servidor recusou o acesso (confira o token)")
        if response.status_code >= 400:
            raise McpError(f"o servidor respondeu com erro {response.status_code}")
        return response

    def request(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = CALL_SECONDS) -> Dict[str, Any]:
        ident = next(self._ids)
        message = {"jsonrpc": "2.0", "id": ident, "method": method, **({"params": params} if params is not None else {})}
        with self._post(message, timeout) as response:
            if "text/event-stream" in response.headers.get("content-type", ""):
                # SSE é sempre UTF-8; sem charset no cabeçalho, o requests decodificaria como ISO-8859-1
                for raw in response.iter_lines():
                    line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
                    if line and line.startswith("data:"):
                        try:
                            data = json.loads(line[5:].strip())
                        except ValueError:
                            continue
                        if isinstance(data, dict) and data.get("id") == ident and ("result" in data or "error" in data):
                            return self._result(data)
                raise McpError("o servidor encerrou sem responder")
            try:
                data = response.json()
            except ValueError:
                raise McpError("o servidor respondeu algo que não é JSON") from None
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("id") == ident:
                if method == "initialize":
                    self._initialized = True
                return self._result(item)
        raise McpError("o servidor respondeu sem o resultado pedido")

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        self._post({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}, 15).close()
        if method == "notifications/initialized":
            self._initialized = True

    def close(self) -> None:
        if self.session:
            try:
                requests.delete(self.url, headers={**self.headers, "Mcp-Session-Id": self.session}, timeout=3)
            except requests.exceptions.RequestException:
                pass


class Server:
    """Um servidor configurado: conexão, ferramentas e o último problema."""

    def __init__(self, name: str, settings: Dict[str, Any]) -> None:
        self.name, self.settings = name, settings
        self.connection: Optional[Connection] = None
        self.tools: List[Dict[str, Any]] = []
        self.error = ""
        self.label = str(settings.get("title") or name)

    @property
    def remote(self) -> bool:
        return bool(self.settings.get("url"))

    def start(self) -> None:
        """Conecta, faz o aperto de mão e lista as ferramentas. Raises McpError."""
        settings = self.settings
        if settings.get("url"):
            self.connection = Http(str(settings["url"]), _resolve(settings.get("headers") or {}))
        elif settings.get("command"):
            self.connection = Stdio(self.name, str(settings["command"]), [str(a) for a in settings.get("args") or []],
                                    _resolve(settings.get("env") or {}), str(settings.get("cwd") or ""))
        else:
            raise McpError("falta 'command' (servidor local) ou 'url' (servidor remoto)")
        try:
            info = self.connection.request("initialize", {
                "protocolVersion": PROTOCOL, "capabilities": {},
                "clientInfo": {"name": "Kepler", "version": "1.0"},
            }, START_SECONDS)
            self.connection.notify("notifications/initialized")
            self.label = str(settings.get("title") or (info.get("serverInfo") or {}).get("title") or self.name)
            self.tools = self.list_tools()
        except McpError:
            self.stop()
            raise

    def list_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        cursor = None
        for _ in range(20):
            result = self.connection.request("tools/list", {"cursor": cursor} if cursor else {}, START_SECONDS)
            tools.extend(tool for tool in result.get("tools") or [] if isinstance(tool, dict) and tool.get("name"))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call(self, tool: str, arguments: Dict[str, Any]) -> str:
        """Chama uma ferramenta e devolve o resultado em texto. Raises McpError."""
        if not self.connection:
            raise McpError(f"o servidor {self.label} não está conectado" + (f": {self.error}" if self.error else ""))
        result = self.connection.request("tools/call", {"name": tool, "arguments": arguments}, CALL_SECONDS)
        text = content_text(result)
        return f"Erro: {text}" if result.get("isError") else text

    def stop(self) -> None:
        if self.connection:
            self.connection.close()
        self.connection = None


def content_text(result: Dict[str, Any]) -> str:
    """O conteúdo de um resultado de ferramenta, como texto para o modelo."""
    parts = []
    for item in result.get("content") or []:
        kind = item.get("type")
        if kind == "text":
            parts.append(str(item.get("text", "")))
        elif kind == "resource":
            resource = item.get("resource") or {}
            parts.append(str(resource.get("text") or f"[arquivo: {resource.get('uri', '')}]"))
        elif kind == "resource_link":
            parts.append(f"[{item.get('name') or 'link'}: {item.get('uri', '')}]")
        elif kind in ("image", "audio"):
            parts.append(f"[{'imagem' if kind == 'image' else 'áudio'} {item.get('mimeType', '')}]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts).strip() or "(sem conteúdo)"


def strip_comments(text: str) -> str:
    """
    JSON com comentários (// e /* */) e vírgulas sobrando, como nos arquivos de configuração do VS Code, vira JSON
    puro. Os comentários viram espaços e as quebras de linha ficam, para o erro apontar a linha certa do arquivo.
    """
    out: List[str] = []
    i, size, in_string = 0, len(text), False
    while i < size:
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < size:
                out.append(text[i + 1])
                i += 1
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
            out.append(char)
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = size if end < 0 else end
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = size if end < 0 else end + 2
            out.append("".join(c if c == "\n" else " " for c in text[i:end]))
            i = end
            continue
        elif char in "}]":
            # Vírgula antes de fechar: tira a última, ignorando espaços
            j = len(out) - 1
            while j >= 0 and out[j].isspace():
                j -= 1
            if j >= 0 and out[j] == ",":
                out[j] = " "
            out.append(char)
        else:
            out.append(char)
        i += 1
    return "".join(out)


def load_config() -> Dict[str, Dict[str, Any]]:
    """Os servidores do mcp.json; os marcados com "disabled": true ficam de fora. Raises McpError se o arquivo estiver quebrado."""
    try:
        data = json.loads(strip_comments(CONFIG_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise McpError(f"o {CONFIG_FILE.name} tem um erro na linha {exc.lineno}, coluna {exc.colno} ({exc.msg})") from None
    except (OSError, ValueError) as exc:
        raise McpError(f"não consegui ler o {CONFIG_FILE.name}: {exc}") from None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return {}
    return {str(name): value for name, value in servers.items() if isinstance(value, dict) and not value.get("disabled")}


TEMPLATE = """\
// Servidores MCP do Kepler. Mesmo formato do Claude Desktop, mas aqui comentários (//) e vírgulas sobrando valem.
//
// Para ligar um modelo: tire as // do começo das linhas dele, salve e use /mcp recarregar. /mcp mostra o resultado.
// Tokens e senhas nunca ficam aqui: escreva "kwallet:<nome>" e guarde o valor com /mcp segredo <nome> <valor>.
//
// Campos de um servidor local: "command" (obrigatório), "args", "env", "cwd".
// Campos de um servidor remoto: "url" (obrigatório), "headers". Login por OAuth não é suportado: use um token.
// Em qualquer um: "title" (nome mostrado) e "disabled": true (desliga sem apagar).
// Servidores em Node rodam com npx; em Python, com uvx (vem com o uv).
{
  "mcpServers": {

    // Arquivos: ler, listar, buscar e escrever, só dentro das pastas indicadas
    // "arquivos": {
    //   "command": "npx",
    //   "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/USUARIO/Documentos"]
    // },

    // Git: histórico, diferenças e commits de um repositório local
    // "git": {
    //   "command": "uvx",
    //   "args": ["mcp-server-git", "--repository", "/home/USUARIO/Projetos/meu-projeto"]
    // },

    // Buscar páginas: baixa uma página da web e devolve o texto
    // "paginas": {
    //   "command": "uvx",
    //   "args": ["mcp-server-fetch"]
    // },

    // Hora e fusos horários
    // "hora": {
    //   "command": "uvx",
    //   "args": ["mcp-server-time", "--local-timezone", "America/Sao_Paulo"]
    // },

    // Memória em grafo: guarda fatos e relações entre conversas
    // "memoria": {
    //   "command": "npx",
    //   "args": ["-y", "@modelcontextprotocol/server-memory"]
    // },

    // Banco SQLite: consultas e tabelas de um arquivo .db
    // "banco": {
    //   "command": "uvx",
    //   "args": ["mcp-server-sqlite", "--db-path", "/home/USUARIO/dados.db"]
    // },

    // GitHub pelo Docker (issues, pull requests, código). Antes: /mcp segredo github <token do GitHub>
    // "github": {
    //   "title": "GitHub",
    //   "command": "docker",
    //   "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN", "ghcr.io/github/github-mcp-server"],
    //   "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "kwallet:github"}
    // },

    // GitHub remoto, sem instalar nada. Antes: /mcp segredo github-remoto Bearer <token do GitHub>
    // "github-remoto": {
    //   "title": "GitHub",
    //   "url": "https://api.githubcopilot.com/mcp/",
    //   "headers": {"Authorization": "kwallet:github-remoto"}
    // },

    // Qualquer outro servidor remoto com token
    // "remoto": {
    //   "url": "https://exemplo.com/mcp",
    //   "headers": {"Authorization": "kwallet:remoto"},
    //   "disabled": true
    // },
  }
}
"""


def ensure_config() -> Path:
    """
    Cria o mcp.json com os modelos comentados, se ainda não houver, e devolve o caminho. Um arquivo que ainda é o
    vazio antigo ({"mcpServers": {}}, sem nada escrito) ganha os modelos.
    """
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        current = CONFIG_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        current = None
    except OSError:
        return CONFIG_FILE
    try:
        untouched = current is not None and "//" not in current and json.loads(current) == {"mcpServers": {}}
    except ValueError:
        untouched = False
    if current is None or untouched:
        CONFIG_FILE.write_text(TEMPLATE.replace("USUARIO", Path.home().name), encoding="utf-8")
    return CONFIG_FILE
