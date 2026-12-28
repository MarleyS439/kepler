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
import ssl
import struct
import subprocess
import sys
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
    """Sessão efêmera de pareamento estilo KDE Connect (PIN + código único por QR + sal criptográfico)."""

    pair_id: str
    pin: str
    code: str
    expires_at: float
    salt: str = ""
    nonce: str = ""
    used: bool = False

    def __post_init__(self) -> None:
        if not self.salt:
            self.salt = secrets.token_hex(16)
        if not self.nonce:
            self.nonce = secrets.token_hex(16)

    def is_valid(self) -> bool:
        return not self.used and time.time() < self.expires_at

    @property
    def pin_formatted(self) -> str:
        return f"{self.pin[:3]}-{self.pin[3:]}" if len(self.pin) == 6 else self.pin


def derive_pairing_key(pin: str, salt: str, pair_id: str) -> bytes:
    """Deriva uma chave criptográfica de 256 bits a partir do PIN e do sal da sessão (PBKDF2-HMAC-SHA256)."""
    clean_pin = pin.strip().replace("-", "")
    return hashlib.pbkdf2_hmac(
        "sha256",
        clean_pin.encode("utf-8"),
        f"{salt}:{pair_id}".encode("utf-8"),
        10_000,
        dklen=32,
    )


def compute_pairing_proof(key: bytes, pair_id: str, nonce: str, device_id: str) -> str:
    """Gera prova HMAC-SHA256 de posse do PIN sem expor o PIN em texto claro na rede."""
    msg = f"pair:{pair_id}:{nonce}:{device_id}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def encrypt_device_token(key: bytes, nonce: str, token: str) -> tuple[str, str]:
    """Cifra o token emitido usando fluxo derivado da chave do PIN e anexa MAC HMAC-SHA256."""
    raw = token.encode("utf-8")
    stream = bytearray()
    counter = 0
    while len(stream) < len(raw):
        block = hashlib.sha256(key + f":enc:{nonce}:{counter}".encode("utf-8")).digest()
        stream.extend(block)
        counter += 1
    cipher = bytes(b ^ stream[i] for i, b in enumerate(raw))
    enc_b64 = base64.urlsafe_b64encode(cipher).decode("ascii")
    mac = hmac.new(key, f"mac:{enc_b64}".encode("utf-8"), hashlib.sha256).hexdigest()
    return enc_b64, mac


def decrypt_device_token(key: bytes, nonce: str, enc_b64: str, mac: str) -> Optional[str]:
    """Verifica o MAC e decifra o token emitido pela sessão de pareamento."""
    expected_mac = hmac.new(key, f"mac:{enc_b64}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, expected_mac):
        return None
    try:
        cipher = base64.urlsafe_b64decode(enc_b64.encode("ascii"))
    except Exception:
        return None
    stream = bytearray()
    counter = 0
    while len(stream) < len(cipher):
        block = hashlib.sha256(key + f":enc:{nonce}:{counter}".encode("utf-8")).digest()
        stream.extend(block)
        counter += 1
    plain = bytes(b ^ stream[i] for i, b in enumerate(cipher))
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError:
        return None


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


def tailscale_ip() -> str:
    """Retorna o IPv4 da interface Tailscale (100.x.x.x) se disponível, senão vazio."""
    try:
        proc = subprocess.run(
            ["tailscale", "ip", "-4"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                ip = line.strip()
                if ip and ip.startswith("100."):
                    return ip
    except OSError:
        pass
    return ""


def lan_ip() -> str:
    """Retorna o IPv4 da rede local (Wi-Fi/Ethernet), ignorando loopback e Tailscale."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith(("127.", "100.")):
                return ip
        finally:
            s.close()
    except OSError:
        pass
    for ip in local_ips():
        if not ip.startswith(("127.", "100.")):
            return ip
    return "127.0.0.1"


def resolve_remote_host(use_tailscale: Optional[bool] = None) -> str:
    """
    Resolve o IP de bind do gateway Android:
    - Respeita KEPLER_REMOTE_HOST se definido explicitamente;
    - Com Tailscale ativo e selecionado: bind no IP tailscale0 (100.x.x.x);
    - Sem Tailscale (apenas local): bind no IP da rede local (LAN) ou loopback.
    """
    env_host = os.getenv("KEPLER_REMOTE_HOST", "").strip()
    if env_host:
        return env_host
    if use_tailscale is None:
        from config import config

        use_tailscale = bool(getattr(config, "REMOTE_USE_TAILSCALE", True))
    if use_tailscale:
        ts = tailscale_ip()
        if ts:
            return ts
    return lan_ip()


def local_ips() -> List[str]:
    """Endereços IPv4 locais/Tailscale prováveis para conectar o app Android."""
    ips: List[str] = []
    ts = tailscale_ip()
    if ts:
        ips.append(ts)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip not in ips:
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


def pairing_uri(
    ip: str,
    port: int,
    token_or_session: Union[str, PairingSession],
    *,
    host_name: str = "",
    tls: bool = False,
) -> str:
    """URI compacto para pareamento via QR Code pelo aplicativo Android."""
    scheme = "wss" if tls else "ws"
    ws_url = f"{scheme}://{ip}:{port}/ws"
    if isinstance(token_or_session, PairingSession):
        pair_ws = f"{scheme}://{ip}:{port}/pair"
        host = host_name or socket.gethostname()
        return (
            f"kepler://pair?url={quote(ws_url, safe='')}"
            f"&pair_url={quote(pair_ws, safe='')}"
            f"&pair_id={quote(token_or_session.pair_id, safe='')}"
            f"&salt={quote(token_or_session.salt, safe='')}"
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
    chunks: List[bytes] = []
    first_opcode: Optional[int] = None
    while True:
        try:
            hdr = await reader.readexactly(2)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return None
        b1, b2 = hdr[0], hdr[1]
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        try:
            if length == 126:
                length = struct.unpack("!H", await reader.readexactly(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", await reader.readexactly(8))[0]
            if length > 2 * 1024 * 1024:
                return None
            mask = await reader.readexactly(4) if masked else b""
            data = bytearray(await reader.readexactly(length))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return None
        if masked:
            for i in range(length):
                data[i] ^= mask[i & 3]
        # Quadros de controle (close/ping/pong) podem vir intercalados sem fragmentação
        if opcode >= 0x8:
            return opcode, bytes(data)
        if first_opcode is None:
            first_opcode = opcode
        chunks.append(bytes(data))
        if fin or sum(len(c) for c in chunks) > 2 * 1024 * 1024:
            return first_opcode, b"".join(chunks)


class RemoteGateway:
    """Servidor WebSocket em thread própria integrado à Bridge do Kepler."""

    def __init__(
        self,
        bridge: Any = None,
        host: Optional[str] = None,
        port: int = 8765,
        pair_approver: Optional[Callable[[str, str], bool]] = None,
        tls_cert: Optional[str] = None,
        tls_key: Optional[str] = None,
    ) -> None:
        self._bridge = bridge
        self.host = host if host is not None else os.getenv("KEPLER_REMOTE_HOST", "127.0.0.1")
        self.port = port
        self._tls_cert = (tls_cert if tls_cert is not None else os.getenv("KEPLER_REMOTE_TLS_CERT", "")).strip()
        self._tls_key = (tls_key if tls_key is not None else os.getenv("KEPLER_REMOTE_TLS_KEY", "")).strip()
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
        self._device_clients: Dict[str, Set[asyncio.StreamWriter]] = {}
        self._writer_devices: Dict[asyncio.StreamWriter, str] = {}
        self._clients_lock = threading.Lock()
        self._ready = threading.Event()
        self._action_lock = threading.Lock()
        self._action_waiter: Optional[tuple[threading.Event, List[Dict[str, Any]]]] = None
        if bridge is not None and hasattr(bridge, "set_remote_gateway"):
            bridge.set_remote_gateway(self)

    def _build_ssl_context(self) -> Optional[ssl.SSLContext]:
        if not (self._tls_cert and self._tls_key):
            return None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(certfile=self._tls_cert, keyfile=self._tls_key)
        return ctx

    @property
    def tls_enabled(self) -> bool:
        return bool(self._tls_cert and self._tls_key)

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

    def _close_device_writers(self, device_id: str) -> None:
        with self._clients_lock:
            writers = list(self._device_clients.pop(device_id, set()))
            for w in writers:
                self._clients.discard(w)
                self._writer_devices.pop(w, None)
        if not writers:
            return
        loop = self._loop

        def _drop() -> None:
            for w in writers:
                try:
                    w.write(_encode_frame(b"", 0x8))
                except OSError:
                    pass
                try:
                    w.close()
                except OSError:
                    pass

        if loop and loop.is_running():
            loop.call_soon_threadsafe(_drop)
        else:
            _drop()

    def unpair_device(self, ref: str) -> bool:
        needle = ref.strip().lower()
        removed_id: Optional[str] = None
        with self._devices_lock:
            for did, info in list(self._devices.items()):
                if did.lower() == needle or str(info.get("name", "")).lower() == needle:
                    del self._devices[did]
                    self._save_devices()
                    removed_id = did
                    break
        if removed_id is not None:
            self._close_device_writers(removed_id)
            return True
        return False

    def _device_for_token(self, provided: str) -> Optional[str]:
        """Retorna o device_id dono do token, ou None. Token global NÃO é mais aceito."""
        if not provided:
            return None
        with self._devices_lock:
            for did, info in self._devices.items():
                tok = str(info.get("token") or "")
                if tok and hmac.compare_digest(provided, tok):
                    return did
        return None

    def is_valid_token(self, provided: str) -> bool:
        return self._device_for_token(provided) is not None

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

    def start(self, host: Optional[str] = None) -> int:
        """Inicia o servidor WebSocket em segundo plano e devolve a porta ativa."""
        if host is not None:
            self.host = host
        if self._thread and self._thread.is_alive():
            return self.port
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="kepler-remote")
        self._thread.start()
        self._ready.wait(3.0)
        return self.port

    def restart(self, host: Optional[str] = None) -> int:
        """Reinicia o servidor (ex.: ao alternar entre Tailscale e apenas local)."""
        self.stop()
        return self.start(host=host)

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
        dead: List[asyncio.StreamWriter] = []
        for writer in writers:
            if writer.is_closing():
                dead.append(writer)
                continue
            try:
                writer.write(frame)
            except OSError:
                dead.append(writer)
        if dead:
            with self._clients_lock:
                for w in dead:
                    self._clients.discard(w)

    @staticmethod
    def _enable_tcp_keepalive(writer: asyncio.StreamWriter) -> None:
        sock = writer.get_extra_info("socket")
        if sock is None:
            return
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            if hasattr(socket, "TCP_KEEPIDLE"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 15)
            if hasattr(socket, "TCP_KEEPINTVL"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 5)
            if hasattr(socket, "TCP_KEEPCNT"):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3)
        except OSError:
            pass

    async def _heartbeat_loop(self) -> None:
        """Envia ping WebSocket periódico para evitar queda silenciosa de NAT/Wi-Fi."""
        ping_frame = _encode_frame(b"kp", 0x9)
        while True:
            await asyncio.sleep(15.0)
            if self.connected_count():
                self._send_all(ping_frame)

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
            ssl_ctx = self._build_ssl_context()
            self._server = loop.run_until_complete(
                asyncio.start_server(self._handle_client, self.host, self.port, ssl=ssl_ctx)
            )
            sockets = self._server.sockets or []
            if sockets:
                self.port = int(sockets[0].getsockname()[1])
            loop.create_task(self._heartbeat_loop())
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
        device_id = None if is_pair_endpoint else self._device_for_token(provided)
        if not is_pair_endpoint and device_id is None:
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

        self._enable_tcp_keepalive(writer)
        if is_pair_endpoint:
            await self._handle_pair_client(reader, writer)
            return

        with self._clients_lock:
            self._clients.add(writer)
            if device_id is not None:
                self._device_clients.setdefault(device_id, set()).add(writer)
                self._writer_devices[writer] = device_id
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
                dev = self._writer_devices.pop(writer, None)
                if dev is not None and dev in self._device_clients:
                    self._device_clients[dev].discard(writer)
                    if not self._device_clients[dev]:
                        self._device_clients.pop(dev, None)
            writer.close()

    async def _handle_pair_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            session = self.current_pairing_session()
            pair_info = json.dumps(
                {
                    "type": "pair_info",
                    "pair_id": session.pair_id,
                    "salt": session.salt,
                    "nonce": session.nonce,
                    "host_name": socket.gethostname(),
                },
                ensure_ascii=False,
            )
            writer.write(_encode_frame(pair_info.encode("utf-8"), 0x1))
            await writer.drain()

            frame = await asyncio.wait_for(_read_frame(reader), timeout=25.0)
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
            proof = str(msg.get("proof") or "").strip().lower()

            with self._pair_lock:
                session = self._pair_session
                valid_session = session is not None and session.is_valid()
                used_crypto = False
                via_qr = False
                matched = False
                key = b""
                if valid_session and session is not None:
                    id_ok = (not pair_id) or hmac.compare_digest(pair_id, session.pair_id)
                    if proof:
                        key = derive_pairing_key(session.pin, session.salt, session.pair_id)
                        expected = compute_pairing_proof(key, session.pair_id, session.nonce, device_id)
                        pin_ok = hmac.compare_digest(proof, expected)
                        used_crypto = pin_ok
                    else:
                        pin_ok = bool(pin) and hmac.compare_digest(pin, session.pin)
                    qr_ok = True
                    if code:
                        qr_ok = hmac.compare_digest(code, session.code)
                        via_qr = qr_ok and pin_ok and id_ok
                    matched = id_ok and pin_ok and qr_ok

            if not matched or session is None:
                err = json.dumps({"type": "pair_rejected", "reason": "PIN ou QR Code inválido ou expirado."}, ensure_ascii=False)
                writer.write(_encode_frame(err.encode("utf-8"), 0x1))
                await writer.drain()
                return

            # Sempre exige aprovação explícita no computador (inclusive para QR Code)
            loop = asyncio.get_running_loop()
            approved = await loop.run_in_executor(None, self._approve_pairing, device_name, session.pin)
            if not approved:
                err = json.dumps({"type": "pair_rejected", "reason": "Pareamento negado no computador."}, ensure_ascii=False)
                writer.write(_encode_frame(err.encode("utf-8"), 0x1))
                await writer.drain()
                return
            if via_qr and self._bridge is not None and hasattr(self._bridge, "notify_remote_paired"):
                self._bridge.notify_remote_paired(device_name, "QR Code")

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

            payload: Dict[str, Any] = {
                "type": "pair_accepted",
                "host_name": socket.gethostname(),
                "device_id": device_id,
            }
            if used_crypto and key:
                enc_tok, mac = encrypt_device_token(key, session.nonce, device_token)
                payload["encrypted_token"] = enc_tok
                payload["token_mac"] = mac
                payload["nonce"] = session.nonce
            else:
                payload["token"] = device_token

            ok_msg = json.dumps(payload, ensure_ascii=False)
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


class CliRemoteAdapter:
    """Ponte leve para o modo CLI / kp code conversar diretamente com o app Android."""

    def __init__(self, gw: RemoteGateway) -> None:
        self._gw = gw
        self._busy = False
        self._lock = threading.Lock()

    def set_remote_gateway(self, gw: RemoteGateway) -> None:
        self._gw = gw

    def send_state(self) -> None:
        from config import config
        from core import cloud

        active_brain = cloud.active()
        info = cloud.PROVIDERS.get(active_brain) if active_brain else None
        self._gw.broadcast(
            {
                "type": "state",
                "brain": info.label if info else "Local",
                "brain_name": active_brain or "local",
                "model": cloud.model(active_brain) if active_brain else config.OLLAMA_MODEL,
                "mode": "code" if config.CODE_MODE else "cli",
                "offline": config.OFFLINE,
            }
        )

    def send_remote_details(self) -> None:
        from config import config
        from core import cloud
        from memory import conversations

        self._gw.broadcast(
            {
                "type": "remote_details",
                "brain": cloud.active() or "local",
                "local_model": config.OLLAMA_MODEL,
                "local_models": list(config.get_model_sizes().keys()),
                "brains": [
                    {
                        "name": info.name,
                        "label": info.label,
                        "company": info.company,
                        "model": cloud.model(info.name),
                        "models": cloud.models(info.name),
                        "configured": bool(cloud.key(info.name)),
                        "paused": cloud.paused(info.name),
                    }
                    for info in cloud.PROVIDERS.values()
                ],
                "conversations": conversations.listing(limit=40),
            }
        )

    def confirm_remote_pair(self, device_name: str, pin: str) -> bool:
        """Exige confirmação explícita [s/N] no terminal; nega por padrão sem TTY."""
        if not sys.stdin or not sys.stdin.isatty():
            return False
        formatted = f"{pin[:3]}-{pin[3:]}" if len(pin) == 6 else pin
        try:
            answer = input(f"\nParear celular '{device_name}' (PIN {formatted})? [s/N]: ").strip().lower()
        except (EOFError, OSError):
            return False
        return answer in ("s", "sim", "y", "yes")

    def notify_remote_paired(self, device_name: str, via: str = "QR Code") -> None:
        from ui.render import notice

        notice(f"Celular '{device_name}' pareado via {via}.", "ok", "✓")

    def dispatch_remote(self, message: Dict[str, Any]) -> None:
        kind = str(message.get("type") or "")
        if kind == "get_details":
            self.send_state()
            threading.Thread(target=self.send_remote_details, daemon=True, name="cli-remote-details").start()
        elif kind == "send":
            text = str(message.get("text") or "").strip()
            if text:
                threading.Thread(target=self._run_prompt, args=(text,), daemon=True, name="cli-remote-ask").start()
        elif kind == "cancel":
            from core.agent import agent
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
        elif kind == "browser_pause":
            from skills.konstela.live import live_browser

            live_browser.pause(str(message.get("reason") or "paused"))
        elif kind == "browser_resume":
            from skills.konstela.live import live_browser

            live_browser.resume()
        elif kind == "browser_takeover":
            from skills.konstela.live import live_browser

            live_browser.takeover()
        elif kind == "new":
            from core.agent import agent
            from memory.memory import HISTORY
            from skills.konstela.live import live_browser

            live_browser.cancel()
            agent.cancel()
            HISTORY.clear()
            self._gw.broadcast({"type": "clear"})
            self.send_state()
            self.send_remote_details()
        elif kind == "set_brain":
            from core import cloud

            provider = str(message.get("provider") or "local").strip()
            cloud.use("" if provider == "local" else provider)
            self.send_state()
            self.send_remote_details()
        elif kind == "set_local_model":
            from config import config

            model = str(message.get("model") or "").strip()
            if model:
                config.set_model(model)
            self.send_state()
            self.send_remote_details()
        elif kind == "list_conversations":
            from memory import conversations

            q = str(message.get("query") or "").strip()
            self._gw.broadcast({"type": "conversations_list", "items": conversations.listing(query=q, limit=40)})
        elif kind == "open_conversation":
            from core.agent import agent
            from memory import conversations
            from memory.memory import HISTORY
            from skills.konstela.live import live_browser

            conv_id = str(message.get("id") or "").strip()
            if not conv_id:
                return
            live_browser.cancel()
            agent.cancel()
            try:
                data = conversations.open_conversation(conv_id, HISTORY)
            except (OSError, ValueError) as exc:
                self._gw.broadcast({"type": "notice", "text": str(exc), "style": "error"})
                return
            self._gw.broadcast({"type": "clear"})
            for turn in data.get("turns", []):
                role = turn.get("role")
                content = str(turn.get("content") or "")
                if not content:
                    continue
                if role == "user":
                    self._gw.broadcast({"type": "user", "text": content})
                elif role == "assistant":
                    self._gw.broadcast({"type": "reply", "note": ""})
                    self._gw.broadcast({"type": "text", "delta": content})
            self.send_state()
            self.send_remote_details()
        elif kind == "delete_conversation":
            from core.agent import agent
            from memory import conversations
            from memory.memory import reset_history
            from skills.konstela.live import live_browser

            conv_id = str(message.get("id") or "").strip()
            if conv_id:
                was_current = conv_id == conversations.current()
                if was_current:
                    live_browser.cancel()
                    agent.cancel()
                conversations.delete(conv_id)
                if was_current:
                    reset_history()
                    self._gw.broadcast({"type": "clear"})
                self._gw.broadcast({"type": "conversations_list", "items": conversations.listing(limit=40)})
                self.send_state()
                self.send_remote_details()

    def _run_prompt(self, text: str) -> None:
        from actions.interaction import TerminalOutput
        from core.agent import agent
        from ui.render import notice, user_line

        if not self._lock.acquire(blocking=False):
            self._gw.broadcast({"type": "notice", "text": "O Kepler no terminal está ocupado agora.", "style": "warn"})
            return
        gw = self._gw

        class _DualOutput(TerminalOutput):
            def __init__(self) -> None:
                super().__init__()
                self._started = False

            def thinking(self, label: str) -> None:
                super().thinking(label)
                gw.broadcast({"type": "status", "label": label})

            def text(self, delta: str) -> None:
                if not self._started:
                    self._started = True
                    gw.broadcast({"type": "reply", "note": self._note})
                gw.broadcast({"type": "text", "delta": delta})
                super().text(delta)

            def tool_end(self, name: str, result: str, seconds: float) -> None:
                gw.broadcast({"type": "tool", "name": name, "title": name, "detail": result[:180], "ok": True, "seconds": round(seconds, 1)})
                super().tool_end(name, result, seconds)

            def abort(self, *, quiet: bool = False) -> None:
                super().abort(quiet=quiet)
                gw.broadcast({"type": "notice", "text": "Interrompido.", "style": "warn"})

        try:
            user_line(f"📱 {text}")
            gw.broadcast({"type": "user", "text": text})
            gw.broadcast({"type": "busy", "value": True})
            out = _DualOutput()
            reply = agent.run(text, out)
            out.finish(reply)
        except Exception as exc:
            notice(f"Erro no pedido remoto: {exc}", "error", "✗")
            gw.broadcast({"type": "notice", "text": f"Erro: {exc}", "style": "error"})
        finally:
            gw.broadcast({"type": "busy", "value": False})
            self.send_state()
            self._lock.release()


remote_gateway = RemoteGateway(port=int(os.getenv("KEPLER_REMOTE_PORT", "8765")))
