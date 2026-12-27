"""
Gateway WebSocket remoto para o aplicativo Android do Kepler.

Implementa o protocolo RFC 6455 sobre asyncio da biblioteca padrão (sem dependências extras),
com autenticação por token pareado (Bearer ou query ?token=) e roteamento bidirecional:
  • Celular → PC: envia pedidos, confirmações (ask) e cancelamentos para a Bridge.
  • PC → Celular: transmite respostas em streaming e executa ações no aparelho (device_action).
"""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import subprocess
import threading
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qs, quote, urlparse

from config.paths import BASE_DIR, SCRATCH_DIR
from core import wallet

_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_TOKEN_KEY = "remote-token"
_TOKEN_FILE = BASE_DIR / "remote_token"


def get_or_create_token(*, rotate: bool = False) -> str:
    """Lê ou cria o token de pareamento (guardado no KWallet ou em arquivo 0600)."""
    if not rotate:
        env_tok = os.getenv("KEPLER_REMOTE_TOKEN", "").strip()
        if env_tok:
            return env_tok
        stored = (wallet.read(_TOKEN_KEY) or "").strip()
        if stored:
            return stored
        if _TOKEN_FILE.is_file():
            try:
                file_tok = _TOKEN_FILE.read_text(encoding="utf-8").strip()
                if file_tok:
                    return file_tok
            except OSError:
                pass

    token = secrets.token_urlsafe(24)
    try:
        wallet.write(_TOKEN_KEY, token)
        if (wallet.read(_TOKEN_KEY) or "").strip() == token:
            return token
    except Exception:
        pass
    try:
        BASE_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(_TOKEN_FILE, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
    except OSError:
        pass
    return token


def local_ips() -> List[str]:
    """Endereços IPv4 locais/Tailscale prováveis para conectar o app Android."""
    ips: List[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.append(ip)
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips or ["127.0.0.1"]


def pairing_uri(ip: str, port: int, token: str) -> str:
    """URI compacto para pareamento via QR Code pelo aplicativo Android."""
    ws_url = f"ws://{ip}:{port}/ws"
    return f"kepler://pair?url={quote(ws_url, safe='')}&token={quote(token, safe='')}"


def render_qr_ascii(data: str) -> str:
    """Gera QR Code em blocos UTF-8 usando qrencode, ou vazio se indisponível."""
    try:
        proc = subprocess.run(
            ["qrencode", "-t", "UTF8", "-m", "1", "-o", "-", data],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        return proc.stdout.rstrip("\n") if proc.returncode == 0 and proc.stdout.strip() else ""
    except OSError:
        return ""


def render_qr_png(data: str) -> str:
    """Gera imagem PNG nítida do QR Code para exibição direta na interface gráfica."""
    try:
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        out_path = SCRATCH_DIR / "remote_qr.png"
        proc = subprocess.run(
            ["qrencode", "-t", "PNG", "-s", "8", "-m", "2", "-o", str(out_path), data],
            capture_output=True,
            timeout=2.5,
            check=False,
        )
        return str(out_path) if proc.returncode == 0 and out_path.is_file() else ""
    except OSError:
        return ""


def _ws_accept(client_key: str) -> str:
    digest = hashlib.sha1((client_key.strip() + _WS_MAGIC).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _encode_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    header = bytearray([0x80 | opcode])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


async def _read_frame(reader: asyncio.StreamReader) -> Optional[tuple[int, bytes]]:
    try:
        hdr = await reader.readexactly(2)
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    b1, b2 = hdr[0], hdr[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    if length > 2 * 1024 * 1024:
        return None
    mask = await reader.readexactly(4) if masked else b""
    data = bytearray(await reader.readexactly(length))
    if masked:
        for i in range(length):
            data[i] ^= mask[i & 3]
    return opcode, bytes(data)


class RemoteGateway:
    """Servidor WebSocket em thread própria integrado à Bridge do Kepler."""

    def __init__(self, bridge: Any = None, host: str = "0.0.0.0", port: int = 8765) -> None:
        self._bridge = bridge
        self.host = host
        self.port = port
        self._token = get_or_create_token()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server: Optional[asyncio.AbstractServer] = None
        self._clients: Set[asyncio.StreamWriter] = set()
        self._clients_lock = threading.Lock()
        self._ready = threading.Event()
        self._action_lock = threading.Lock()
        self._action_waiter: Optional[tuple[threading.Event, List[Dict[str, Any]]]] = None
        if bridge is not None and hasattr(bridge, "set_remote_gateway"):
            bridge.set_remote_gateway(self)

    @property
    def token(self) -> str:
        return self._token

    def rotate_token(self) -> str:
        self._token = get_or_create_token(rotate=True)
        return self._token

    def attach_bridge(self, bridge: Any) -> None:
        self._bridge = bridge
        if bridge is not None and hasattr(bridge, "set_remote_gateway"):
            bridge.set_remote_gateway(self)

    def connected_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)

    def start(self) -> int:
        """Inicia o servidor WebSocket em segundo plano e devolve a porta ativa."""
        if self._thread and self._thread.is_alive():
            return self.port
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="kepler-remote")
        self._thread.start()
        self._ready.wait(3.0)
        return self.port

    def stop(self) -> None:
        loop = self._loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(self._shutdown_loop, loop)
        if self._thread and self._thread.is_alive():
            self._thread.join(2.0)
        self._thread = None
        self._loop = None

    def _shutdown_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        for task in asyncio.all_tasks(loop):
            task.cancel()
        loop.stop()

    def broadcast(self, payload: Dict[str, Any]) -> None:
        """Envia um evento JSON para todos os celulares conectados."""
        loop = self._loop
        if not loop or not loop.is_running() or not self.connected_count():
            return
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        frame = _encode_frame(raw, 0x1)
        loop.call_soon_threadsafe(self._send_all, frame)

    def _send_all(self, frame: bytes) -> None:
        with self._clients_lock:
            writers = list(self._clients)
        for writer in writers:
            try:
                writer.write(frame)
            except OSError:
                pass

    def send_device_action(self, action: str, value: str, title: str = "", timeout: float = 8.0) -> Optional[Dict[str, Any]]:
        """Envia uma ação para o celular conectado e aguarda a confirmação dele."""
        if self.connected_count() == 0:
            return None
        done = threading.Event()
        box: List[Dict[str, Any]] = []
        with self._action_lock:
            self._action_waiter = (done, box)
        self.broadcast({"type": "device_action", "action": action, "value": value, "title": title})
        done.wait(timeout=timeout)
        with self._action_lock:
            self._action_waiter = None
        return box[0] if box else None

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            self._server = loop.run_until_complete(asyncio.start_server(self._handle_client, self.host, self.port))
            sockets = self._server.sockets or []
            if sockets:
                self.port = int(sockets[0].getsockname()[1])
            self._ready.set()
            loop.run_forever()
        except OSError as exc:
            self._ready.set()
            print(f"Gateway remoto: {exc}", flush=True)
        finally:
            if self._server is not None:
                self._server.close()
            with self._clients_lock:
                for w in self._clients:
                    w.close()
                self._clients.clear()
            loop.close()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_req = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
        except Exception:
            writer.close()
            return

        lines = raw_req.decode("utf-8", errors="replace").split("\r\n")
        req_line = lines[0] if lines else ""
        parts = req_line.split(" ")
        target = parts[1] if len(parts) > 1 else "/"
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        auth = headers.get("authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        query_tok = (parse_qs(urlparse(target).query).get("token") or [""])[0].strip()
        provided = bearer or query_tok
        if not hmac.compare_digest(provided, self._token):
            writer.write(b"HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()
            return

        ws_key = headers.get("sec-websocket-key", "")
        if not ws_key:
            writer.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()
            return

        resp = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {_ws_accept(ws_key)}\r\n\r\n"
        ).encode("ascii")
        writer.write(resp)
        await writer.drain()

        with self._clients_lock:
            self._clients.add(writer)
        try:
            if self._bridge is not None:
                self._bridge.send_state()
            while True:
                frame = await _read_frame(reader)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    writer.write(_encode_frame(b"", 0x8))
                    await writer.drain()
                    break
                if opcode == 0x9:
                    writer.write(_encode_frame(payload, 0xA))
                    await writer.drain()
                    continue
                if opcode != 0x1:
                    continue
                try:
                    msg = json.loads(payload.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "device_action_result":
                    with self._action_lock:
                        waiter = self._action_waiter
                    if waiter is not None:
                        done, box = waiter
                        box.append(msg)
                        done.set()
                    continue
                if self._bridge is not None:
                    self._bridge.dispatch_remote(msg)
        finally:
            with self._clients_lock:
                self._clients.discard(writer)
            writer.close()


remote_gateway = RemoteGateway(port=int(os.getenv("KEPLER_REMOTE_PORT", "8765")))
