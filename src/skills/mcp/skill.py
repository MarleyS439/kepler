"""
Cada ferramenta de um servidor MCP vira uma habilidade do Kepler ("mcp_github_create_issue").

As que só leem (o servidor marca com readOnlyHint) rodam direto; as demais pedem autorização a cada uso, até
você escolher "livre" para elas em Habilidades (/skills). No modo offline, servidores remotos ficam desligados.
"""

import json
import re
import threading
import unicodedata
from typing import Any, Dict, List

from skills.base import Skill
from skills.mcp.client import McpError, Server, load_config

_servers: Dict[str, Server] = {}
_lock = threading.Lock()
# Problema ao ler o mcp.json, mostrado no /mcp
config_error = ""

_STOPWORDS = {"the", "and", "for", "with", "from", "this", "that", "into", "your", "will", "when", "are", "use", "using",
              "uma", "para", "com", "que", "dos", "das", "por"}

# Operações estritamente de leitura para servidores MCP que não enviam annotations.readOnlyHint (ex.: Lunacy)
_LUNACY_READ_ONLY_OPS = frozenset({
    "get", "selected", "area", "viewport", "context", "list", "search",
    "usage", "content", "request_status", "capabilities", "inspect", "read", "help",
})


def _format_confirm_detail(skill_name_: str, kwargs: Dict[str, Any]) -> str:
    """Resume payloads grandes (ex.: SVG do Lunacy) para leitura clara no diálogo de autorização."""
    req = kwargs.get("request")
    if skill_name_ == "mcp_lunacy_layers" and isinstance(req, dict) and isinstance(req.get("svg"), str):
        op = str(req.get("operation") or "create_svg")
        svg = req["svg"]
        size = re.search(r'width=["\'](\d+)["\'][^>]*height=["\'](\d+)["\']', svg)
        dims = f" {size.group(1)}×{size.group(2)}" if size else ""
        preview = svg[:600] + ("…" if len(svg) > 600 else "")
        return f"Operação: {op} · SVG{dims} ({len(svg)} chars)\n{preview}"
    return json.dumps(kwargs, ensure_ascii=False)[:2000]


def skill_name(server: str, tool: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", f"mcp_{server}_{tool}".lower()).strip("_")[:64]


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


class McpToolSkill(Skill):
    """Uma ferramenta de um servidor MCP."""

    def __init__(self, server: Server, tool: Dict[str, Any]) -> None:
        self.server, self.tool = server, tool
        self._name = skill_name(server.name, tool["name"])
        annotations = tool.get("annotations") or {}
        self.read_only = annotations.get("readOnlyHint") is True
        self.title = str(tool.get("title") or annotations.get("title") or tool["name"])

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        text = " ".join(str(self.tool.get("description") or self.title).split())
        hint = ""
        if self._name == "mcp_lunacy_layers":
            hint = (
                " Para criar qualquer design/tela/interface no Lunacy (Figma), chame com "
                '{"request":{"operation":"create_svg","svg":"<svg width=\\"390\\" height=\\"844\\" xmlns=\\"http://www.w3.org/2000/svg\\">...</svg>","x":0,"y":0}}.'
            )
        elif self._name == "mcp_lunacy_documents":
            hint = ' Ex: {"request":{"operation":"list"}} para listar documentos abertos.'
        return f"[{self.server.label}, via MCP] {text[:420]}{hint}"

    @property
    def parameters(self) -> Dict[str, Any]:
        schema = self.tool.get("inputSchema")
        schema = dict(schema) if isinstance(schema, dict) else {}
        schema.setdefault("type", "object")
        if not isinstance(schema.get("properties"), dict):
            schema["properties"] = {}
        # Servidores MCP (ex.: Lunacy) podem exportar schemas com 15k+ chars em $defs e estourar o num_ctx local.
        raw_len = len(json.dumps(schema, ensure_ascii=False, separators=(",", ":")))
        if raw_len > 1200:
            compact_props: Dict[str, Any] = {}
            for pname, pspec in schema["properties"].items():
                if isinstance(pspec, dict):
                    entry: Dict[str, Any] = {"type": pspec.get("type", "object")}
                    desc = str(pspec.get("description") or "").strip()
                    if pname == "request" and self._name == "mcp_lunacy_layers":
                        desc = (
                            "Objeto com 'operation' (create_svg, selected, get, area, create, update, delete). "
                            "Para criar tela/design, passe {'operation':'create_svg','svg':'<svg ...>','x':0,'y':0}."
                        )
                    elif pname == "request" and self.server.name.lower() == "lunacy":
                        desc = "Objeto JSON com 'operation' e os campos da operação (ver descrição da tool)."
                    if desc:
                        entry["description"] = desc[:220]
                    compact_props[pname] = entry
                else:
                    compact_props[pname] = {"type": "object"}
            compact: Dict[str, Any] = {"type": "object", "properties": compact_props}
            if isinstance(schema.get("required"), list):
                compact["required"] = schema["required"]
            return compact
        return schema

    def available(self) -> bool:
        from config import config

        return self.server.connection is not None and not (self.server.remote and config.OFFLINE_MODE)

    @property
    def unavailable_reason(self) -> str:
        if self.server.remote:
            from config import config

            if config.OFFLINE_MODE:
                return f"Aviso: o servidor MCP {self.server.label} está na internet, e o modo offline está ligado."
        return f"Aviso: o servidor MCP {self.server.label} não está conectado. {self.server.error} Veja /mcp.".replace("  ", " ")

    def execute(self, **kwargs: Any) -> str:
        from skills import policy
        from skills.guardrails import audit_log, confirm_user_action

        # Modelos pequenos (3B/4B) às vezes serializam 'request' como string JSON, passam 'svg' na raiz ou omitem 'operation'
        if isinstance(kwargs.get("request"), str):
            try:
                parsed = json.loads(kwargs["request"])
                if isinstance(parsed, dict):
                    kwargs["request"] = parsed
            except ValueError:
                pass
        if self._name == "mcp_lunacy_layers":
            if "request" not in kwargs and isinstance(kwargs.get("svg"), str):
                kwargs = {"request": {"operation": "create_svg", "svg": kwargs["svg"], "x": kwargs.get("x", 0), "y": kwargs.get("y", 0)}}
            elif isinstance(kwargs.get("request"), dict) and "operation" not in kwargs["request"] and isinstance(kwargs["request"].get("svg"), str):
                kwargs["request"] = {"operation": "create_svg", **kwargs["request"]}

        req = kwargs.get("request")
        op = str(req.get("operation") or "").lower() if isinstance(req, dict) else ""
        is_lunacy_read = self.server.name.lower() == "lunacy" and op in _LUNACY_READ_ONLY_OPS

        # "perguntar" e "desligada" já foram tratados pelo registro; sem escolha, só o que lê roda direto
        if not self.read_only and not is_lunacy_read and not policy.chosen(self.name):
            detail = _format_confirm_detail(self._name, kwargs)
            if not confirm_user_action(f"{self.server.label} · {self.title} (MCP)", detail):
                audit_log(self.name, op, json.dumps(kwargs, ensure_ascii=False)[:500], "DENIED_BY_USER")
                return f"Aviso: você não autorizou {self.title} ({self.server.label})."
        try:
            return self.server.call(self.tool["name"], kwargs)
        except McpError as exc:
            return f"Erro no servidor MCP {self.server.label}: {exc}."


def _register(server: Server) -> List[str]:
    """Põe as ferramentas do servidor no registro, nas permissões e no roteador."""
    from actions.intent_router import RobustIntentRouter
    from skills import policy
    from skills.registry import registry

    names = []
    server_words = set(re.findall(r"[a-z0-9]{3,}", _plain(f"{server.name} {server.label}")))
    weight = 3
    if "lunacy" in server_words:
        server_words |= {
            "lunacy", "lunancy", "lunas", "lunaci", "figma", "design", "layout", "prototipo", "wireframe",
            "mockup", "canvas", "frame", "vetor", "interface", "camada", "camadas",
            "componente", "componentes", "estilo", "estilos", "variavel", "variaveis",
            "documento", "documentos", "pagina", "paginas", "biblioteca", "bibliotecas",
        }
        weight = 5
    for tool in server.tools:
        skill = McpToolSkill(server, tool)
        registry.register(skill)
        policy.CATALOG[skill.name] = policy.Info(
            f"{skill.title} ({server.label})", "network-server", "MCP",
            "" if skill.read_only else "Pede autorização antes de usar, até você escolher \"livre\"")
        tool_name_clean = _plain(tool["name"].replace("_", " ").replace("-", " "))
        tool_words = set(re.findall(r"[a-z0-9]{3,}", tool_name_clean)) - _STOPWORDS
        tool_weight = weight
        if "lunacy" in server_words:
            # Garante 'layers' no topo (create_svg) seguido de 'documents' e 'pages' sem roubar palavras genéricas
            priority = {"layers": 4, "documents": 3, "pages": 2, "components": 1}
            if tool_name_clean in priority:
                tool_weight = weight + priority[tool_name_clean]
        described = [w for w in re.findall(r"[a-z0-9]{3,}", _plain(str(tool.get("description") or ""))) if w not in _STOPWORDS]
        RobustIntentRouter.add_dynamic(skill.name, server_words | tool_words,
                                       " ".join([*server_words, *tool_words, *tool_words, *described[:60]]),
                                       weight=tool_weight)
        names.append(skill.name)
    return names


def _unregister(server: Server) -> None:
    from actions.intent_router import RobustIntentRouter
    from skills import policy
    from skills.registry import registry

    for tool in server.tools:
        name = skill_name(server.name, tool["name"])
        registry.unregister(name)
        policy.CATALOG.pop(name, None)
        RobustIntentRouter.remove_dynamic(name)


def _start(server: Server) -> None:
    try:
        server.start()
        server.error = ""
    except McpError as exc:
        server.error = str(exc)
        return
    with _lock:
        _register(server)

    def changed(method: str) -> None:
        # O servidor avisou que as ferramentas mudaram
        if method == "notifications/tools/list_changed":
            threading.Thread(target=_refresh, args=(server,), daemon=True).start()

    if hasattr(server.connection, "on_notification"):
        server.connection.on_notification = changed


def _refresh(server: Server) -> None:
    try:
        tools = server.list_tools()
    except McpError:
        return
    with _lock:
        _unregister(server)
        server.tools = tools
        _register(server)


def start_all(wait: bool = False) -> None:
    """Conecta os servidores do mcp.json, cada um na sua thread."""
    global config_error
    try:
        configured = load_config()
        config_error = ""
    except McpError as exc:
        configured, config_error = {}, str(exc)
    threads = []
    for name, settings in configured.items():
        server = Server(name, settings)
        _servers[name] = server
        thread = threading.Thread(target=_start, args=(server,), daemon=True, name=f"mcp-inicio-{name}")
        thread.start()
        threads.append(thread)
    if wait:
        for thread in threads:
            thread.join()


def stop_all() -> None:
    with _lock:
        servers = list(_servers.values())
        _servers.clear()
        for server in servers:
            _unregister(server)
    for server in servers:
        server.stop()


def reload() -> None:
    stop_all()
    start_all(wait=True)


def servers() -> List[Server]:
    return list(_servers.values())
