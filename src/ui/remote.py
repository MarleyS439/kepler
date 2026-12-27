"""
Gateway WebSocket remoto para o aplicativo Android do Kepler.

Implementa o protocolo RFC 6455 sobre asyncio da biblioteca padrão (sem dependências extras),
com autenticação por token pareado (Bearer ou query ?token=) e roteamento bidirecional:
  • Celular → PC: envia pedidos, confirmações (ask) e cancelamentos para a Bridge.
  • PC → Celular: transmite respostas em streaming e executa ações no aparelho (device_action).
"""

import asyncio
import base64
from dataclasses import dataclass
from datetime import datetime
import hashlib
import hmac
import json
import os
import secrets
import socket
import struct
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Union
from urllib.parse import parse_qs, quote, urlparse

from config.paths import BASE_DIR, SCRATCH_DIR
from core import wallet

_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_TOKEN_KEY = "remote-token"
_TOKEN_FILE = BASE_DIR / "remote_token"
_DEVICES_FILE = BASE_DIR / "remote_devices.json"


@dataclass
class PairingSession:
    """Sessão efêmera de pareamento estilo KDE Connect (PIN + código único por QR)."""

    pair_id: str
    pin: str
    code: str
    expires_at: float
    used: bool = False

    def is_valid(self) -> bool:
        return not self.used and time.time() < self.expires_at

    @property
    def pin_formatted(self) -> str:
        return f"{self.pin[:3]}-{self.pin[3:]}" if len(self.pin) == 6 else self.pin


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


def pairing_uri(ip: str, port: int, token_or_session: Union[str, PairingSession], *, host_name: str = "") -> str:
    """URI compacto para pareamento via QR Code pelo aplicativo Android."""
    ws_url = f"ws://{ip}:{port}/ws"
    if isinstance(token_or_session, PairingSession):
        pair_ws = f"ws://{ip}:{port}/pair"
        host = host_name or socket.gethostname()
        return (
            f"kepler://pair?url={quote(ws_url, safe='')}"
            f"&pair_url={quote(pair_ws, safe='')}"
            f"&pair_id={quote(token_or_session.pair_id, safe='')}"
            f"&pin={quote(token_or_session.pin, safe='')}"
            f"&code={quote(token_or_session.code, safe='')}"
            f"&host={quote(host, safe='')}"
        )
    return f"kepler://pair?url={quote(ws_url, safe='')}&token={quote(token_or_session, safe='')}"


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

    def __init__(self, bridge: Any = None, host: str = "0.0.0.0", port: int = 8765,
                 pair_approver: Optional[Callable[[str, str], bool]] = None) -> None:
        self._bridge = bridge
        self.host = host
        self.port = port
        self._token = get_or_create_token()
        self._devices_lock = threading.Lock()
        self._devices: Dict[str, Dict[str, str]] = self._load_devices()
        self._pair_lock = threading.Lock()
        self._pair_session: Optional[PairingSession] = None
        self._pair_approver = pair_approver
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

    @staticmethod
    def _load_devices() -> Dict[str, Dict[str, str]]:
        if not _DEVICES_FILE.is_file():
            return {}
        try:
            data = json.loads(_DEVICES_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_devices(self) -> None:
        try:
            BASE_DIR.mkdir(parents=True, exist_ok=True)
            fd = os.open(_DEVICES_FILE, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._devices, fh, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def new_pairing_session(self, ttl: float = 180.0) -> PairingSession:
        """Gera uma nova sessão de pareamento (PIN + código único), invalidando a anterior."""
        with self._pair_lock:
            self._pair_session = PairingSession(
                pair_id=secrets.token_urlsafe(8),
                pin=f"{secrets.randbelow(1_000_000):06d}",
                code=secrets.token_urlsafe(16),
                expires_at=time.time() + ttl,
            )
            return self._pair_session

    def current_pairing_session(self) -> PairingSession:
        with self._pair_lock:
            if self._pair_session is None or not self._pair_session.is_valid():
                self._pair_session = PairingSession(
                    pair_id=secrets.token_urlsafe(8),
                    pin=f"{secrets.randbelow(1_000_000):06d}",
                    code=secrets.token_urlsafe(16),
                    expires_at=time.time() + 180.0,
                )
            return self._pair_session

    def list_devices(self) -> List[Dict[str, str]]:
        with self._devices_lock:
            return [
                {"id": did, "name": info.get("name", did), "paired_at": info.get("paired_at", "")}
                for did, info in self._devices.items()
            ]

    def unpair_device(self, ref: str) -> bool:
        needle = ref.strip().lower()
        with self._devices_lock:
            for did, info in list(self._devices.items()):
                if did.lower() == needle or str(info.get("name", "")).lower() == needle:
                    del self._devices[did]
                    self._save_devices()
                    return True
        return False

    def is_valid_token(self, provided: str) -> bool:
        if not provided:
            return False
        if hmac.compare_digest(provided, self._token):
            return True
        with self._devices_lock:
            return any(
                hmac.compare_digest(provided, str(info.get("token") or ""))
                for info in self._devices.values()
                if info.get("token")
            )

    def _approve_pairing(self, device_name: str, pin: str) -> bool:
        if self._pair_approver is not None:
            return bool(self._pair_approver(device_name, pin))
        if self._bridge is not None and hasattr(self._bridge, "confirm_remote_pair"):
            return bool(self._bridge.confirm_remote_pair(device_name, pin))
        return False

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

        parsed = urlparse(target)
        is_pair_endpoint = parsed.path.rstrip("/") == "/pair"
        auth = headers.get("authorization", "")
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        query_tok = (parse_qs(parsed.query).get("token") or [""])[0].strip()
        provided = bearer or query_tok
        if not is_pair_endpoint and not self.is_valid_token(provided):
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

        if is_pair_endpoint:
            await self._handle_pair_client(reader, writer)
            return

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

    async def _handle_pair_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            frame = await asyncio.wait_for(_read_frame(reader), timeout=20.0)
            if frame is None or frame[0] != 0x1:
                return
            msg = json.loads(frame[1].decode("utf-8", errors="replace"))
            if not isinstance(msg, dict) or msg.get("type") != "pair_request":
                return

            device_id = str(msg.get("device_id") or secrets.token_hex(6)).strip()[:64]
            device_name = str(msg.get("device_name") or "Android").strip()[:64]
            pin = str(msg.get("pin") or "").strip().replace("-", "")
            pair_id = str(msg.get("pair_id") or "").strip()
            code = str(msg.get("code") or "").strip()

            with self._pair_lock:
                session = self._pair_session
                valid_session = session is not None and session.is_valid()
                if valid_session and session is not None:
                    pin_ok = bool(pin) and hmac.compare_digest(pin, session.pin)
                    qr_ok = True
                    if pair_id or code:
                        qr_ok = (
                            hmac.compare_digest(pair_id, session.pair_id)
                            and hmac.compare_digest(code, session.code)
                        )
                    matched = pin_ok and qr_ok
                else:
                    matched = False

            if not matched or session is None:
                err = json.dumps({"type": "pair_rejected", "reason": "PIN ou QR Code inválido ou expirado."}, ensure_ascii=False)
                writer.write(_encode_frame(err.encode("utf-8"), 0x1))
                await writer.drain()
                return

            loop = asyncio.get_running_loop()
            approved = await loop.run_in_executor(None, self._approve_pairing, device_name, session.pin)
            if not approved:
                err = json.dumps({"type": "pair_rejected", "reason": "Pareamento negado no computador."}, ensure_ascii=False)
                writer.write(_encode_frame(err.encode("utf-8"), 0x1))
                await writer.drain()
                return

            device_token = secrets.token_urlsafe(24)
            with self._pair_lock:
                if self._pair_session is session:
                    session.used = True
                    # Gira imediatamente para o próximo QR Code ser diferente
                    self._pair_session = None
            with self._devices_lock:
                self._devices[device_id] = {
                    "name": device_name,
                    "token": device_token,
                    "paired_at": datetime.now().isoformat(timespec="seconds"),
                }
                self._save_devices()

            ok_msg = json.dumps(
                {
                    "type": "pair_accepted",
                    "token": device_token,
                    "host_name": socket.gethostname(),
                    "device_id": device_id,
                },
                ensure_ascii=False,
            )
            writer.write(_encode_frame(ok_msg.encode("utf-8"), 0x1))
            await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.write(_encode_frame(b"", 0x8))
                await writer.drain()
            except OSError:
                pass
            writer.close()


remote_gateway = RemoteGateway(port=int(os.getenv("KEPLER_REMOTE_PORT", "8765")))
