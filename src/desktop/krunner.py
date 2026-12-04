"""
Atende ao KRunner pelo D-Bus: "kp: pergunta" vira um pedido ao assistente.

Usa o Gio, e não o QtDBus, porque o PySide6 não consegue montar a lista de estruturas que o KRunner espera. Os dois
compartilham o laço de eventos da GLib, então tudo aqui roda na thread da interface.
"""

import re
import sys
from typing import Any, Callable, List, Tuple

SERVICE = "io.github.marleys439.Kepler"
PATH = "/runner"
_PREFIX_RE = re.compile(r"\s*(?:kp|kepler)\s*:\s*", re.IGNORECASE)
_INTERFACE = """
<node><interface name="org.kde.krunner1">
  <method name="Actions"><arg type="a(sss)" direction="out"/></method>
  <method name="Match"><arg type="s" direction="in"/><arg type="a(sssida{sv})" direction="out"/></method>
  <method name="Run"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
  <method name="SetActivationToken"><arg type="s" direction="in"/></method>
  <method name="Teardown"/>
</interface></node>
"""
# Tipo do KRunner para o resultado que deve aparecer primeiro
_EXACT = 100

# Identificador, texto, ícone, tipo, relevância e propriedades
Match = Tuple[str, str, str, int, float, "dict[str, Any]"]


def find_matches(query: str) -> List[Match]:
    """Resultados para o que foi digitado no KRunner. Nada é executado aqui: isso só acontece com Enter."""
    prefix = _PREFIX_RE.match(query)
    if not prefix:
        return []
    question = query[prefix.end():].strip()
    if question:
        return [(f"ask:{question}", question, "kepler", _EXACT, 1.0, {"subtext": "Perguntar ao Kepler", "actions": ["window"]})]
    return [
        ("do:hint", "Escreva sua pergunta ou um pedido", "kepler", _EXACT, 1.0, {"subtext": "Exemplo: kp: coloque um timer de 10 minutos", "actions": []}),
        ("do:listen", "Falar com o Kepler", "audio-input-microphone", _EXACT, 0.9, {"subtext": "Ouve uma mensagem pelo microfone", "actions": []}),
        ("do:show", "Abrir a conversa", "dialog-messages", _EXACT, 0.8, {"actions": []}),
        ("do:skills", "Habilidades do Kepler", "preferences-plugin", _EXACT, 0.7, {"actions": []}),
    ]


def to_request(match: str, action: str, token: str = "") -> "dict[str, str]":
    """Converte o resultado escolhido em um pedido no formato de Desktop.handle()."""
    kind, _, value = match.partition(":")
    if kind == "ask":
        return {"action": "show" if action == "window" else "ask", "text": value, "token": token}
    return {"action": "show" if value == "hint" else value, "token": token}


def serve(handle: Callable[["dict[str, str]"], None]) -> Any:
    """
    Publica o serviço e passa cada escolha feita no KRunner para 'handle'.

    Returns:
        Objeto que precisa ser mantido enquanto o serviço existir, ou None se o sistema não tiver o PyGObject.
    """
    try:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except (ImportError, ValueError) as error:
        print(f"KRunner indisponível: {error}", file=sys.stderr)
        return None

    token = ""

    def variant(value: Any) -> Any:
        return GLib.Variant("as", value) if isinstance(value, list) else GLib.Variant("s", value)

    def called(_connection: Any, _sender: str, _path: str, _interface: str, method: str, args: Any, reply: Any) -> None:
        nonlocal token
        values = args.unpack()
        if method == "Match":
            rows = [(*row[:5], {key: variant(value) for key, value in row[5].items()}) for row in find_matches(values[0])]
            reply.return_value(GLib.Variant("(a(sssida{sv}))", (rows,)))
        elif method == "Actions":
            reply.return_value(GLib.Variant("(a(sss))", ([("window", "Responder na janela", "window")],)))
        else:
            # O KRunner não precisa esperar a resposta do assistente
            reply.return_value(None)
            if method == "SetActivationToken":
                token = values[0]
            elif method == "Run":
                handle(to_request(values[0], values[1], token))
                token = ""

    def connected(connection: Any, _name: str) -> None:
        interface = Gio.DBusNodeInfo.new_for_xml(_INTERFACE).interfaces[0]
        connection.register_object(PATH, interface, called, None, None)

    return Gio.bus_own_name(Gio.BusType.SESSION, SERVICE, Gio.BusNameOwnerFlags.NONE, connected, None, None)
