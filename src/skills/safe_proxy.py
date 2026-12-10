"""
Proxy HTTP local por onde passam todas as páginas lidas pelo assistente.

Conferir só a URL inicial não basta: redirecionamentos, recursos da página e scripts podem apontar
para a rede local, e um domínio pode mudar de IP entre a checagem e o acesso. Aqui cada conexão
resolve o nome, recusa endereços não públicos e conecta exatamente no IP conferido.
"""

import select
import socket
import socketserver
import threading
import urllib.parse
from typing import List, Optional

from skills.guardrails import resolve_public_host

_TIMEOUT = 20.0
_MAX_HEAD = 64 * 1024


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(_TIMEOUT)
        try:
            self._serve()
        except (OSError, ValueError):
            pass

    def _serve(self) -> None:
        head = b""
        while b"\r\n\r\n" not in head:
            data = self.request.recv(8192)
            if not data or len(head) > _MAX_HEAD:
                return
            head += data
        head, _, rest = head.partition(b"\r\n\r\n")
        request_line, *headers = head.decode("latin-1").split("\r\n")
        method, target, version = request_line.split(" ", 2)

        tunnel = method == "CONNECT"
        parsed = urllib.parse.urlsplit(f"//{target}" if tunnel else target)
        if not parsed.hostname or (not tunnel and parsed.scheme != "http"):
            return self._refuse()
        port = parsed.port or (443 if tunnel else 80)
        # Só tráfego web: evita usar o proxy para falar protocolos arbitrários (SMTP, SSH, Redis...) em hosts públicos
        if port not in (80, 443):
            return self._refuse()
        try:
            addresses = resolve_public_host(parsed.hostname)
        except ValueError:
            return self._refuse()

        with self._connect(addresses, port) as upstream:
            if tunnel:
                self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
                # Sem keep-alive: cada conexão serve um único destino, que é o que foi conferido
                kept = [h for h in headers if h.split(":", 1)[0].lower() not in ("connection", "proxy-connection")]
                lines = [f"{method} {path} {version}", *kept, "Connection: close"]
                upstream.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n")
            if rest:
                upstream.sendall(rest)
            self._relay(upstream)

    @staticmethod
    def _connect(addresses: List[str], port: int) -> socket.socket:
        """Tenta cada IP conferido; IPv4 primeiro, porque nem toda rede tem rota IPv6."""
        for address in sorted(set(addresses), key=lambda a: ":" in a):
            try:
                return socket.create_connection((address, port), timeout=5)
            except OSError:
                continue
        raise OSError("nenhum endereço respondeu")

    def _refuse(self) -> None:
        self.request.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    def _relay(self, upstream: socket.socket) -> None:
        other = {self.request: upstream, upstream: self.request}
        while True:
            ready, _, _ = select.select(list(other), [], [], _TIMEOUT)
            if not ready:
                return
            for source in ready:
                data = source.recv(65536)
                if not data:
                    return
                other[source].sendall(data)


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 64


_server: Optional[_Server] = None
_lock = threading.Lock()


def proxy_url() -> str:
    """Endereço do proxy, iniciado no primeiro uso."""
    global _server
    with _lock:
        if _server is None:
            _server = _Server(("127.0.0.1", 0), _Handler)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_server.server_address[1]}"
