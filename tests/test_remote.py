"""Testes do gateway WebSocket remoto e da skill Android bidirecional."""

import base64
import json
import os
import socket
import struct
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from skills.android.skill import AndroidSkill  # noqa: E402
from ui.bridge import Bridge  # noqa: E402
from ui.remote import RemoteGateway, pairing_uri, remote_gateway, render_qr_ascii, render_qr_png  # noqa: E402


def _ws_send_text(sock: socket.socket, text: str) -> None:
    payload = text.encode("utf-8")
    mask = b"\x12\x34\x56\x78"
    header = bytearray([0x81])
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    else:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    sock.sendall(bytes(header) + mask + masked)


def _ws_recv_text(sock: socket.socket) -> str:
    hdr = sock.recv(2)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", sock.recv(2))[0]
    data = b""
    while len(data) < length:
        chunk = sock.recv(length - len(data))
        if not chunk:
            break
        data += chunk
    return data.decode("utf-8")


def _handshake(port: int, token: str) -> tuple[socket.socket, str]:
    sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET /ws HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"Authorization: Bearer {token}\r\n\r\n"
    )
    sock.sendall(req.encode("ascii"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    return sock, buf.decode("ascii", errors="replace")


class RemoteGatewayTest(unittest.TestCase):
    def test_auth_rejection_and_bidirectional_roundtrip(self) -> None:
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        os.close(w1)
        os.close(r2)
        bridge = Bridge(r1, w2)
        gw = RemoteGateway(bridge=bridge, host="127.0.0.1", port=0)
        port = gw.start()
        try:
            # Token inválido deve retornar 401
            bad_sock, bad_resp = _handshake(port, "token-errado")
            bad_sock.close()
            self.assertIn("401 Unauthorized", bad_resp)

            # Token válido conecta e recebe 'state' inicial
            sock, ok_resp = _handshake(port, gw.token)
            self.assertIn("101 Switching Protocols", ok_resp)
            first = json.loads(_ws_recv_text(sock))
            self.assertEqual(first["type"], "state")

            # Celular -> Desktop: mensagem chega na fila da Bridge
            _ws_send_text(sock, json.dumps({"type": "message", "text": "olá do android", "quiet": False}))
            self.assertEqual(bridge.get(2.0), "olá do android")

            # Desktop -> Celular: send_device_action envia device_action e recebe device_action_result
            result_box = []

            def run_action():
                result_box.append(gw.send_device_action("open_url", "https://kde.org", title="KDE"))

            t = threading.Thread(target=run_action)
            t.start()
            outgoing = json.loads(_ws_recv_text(sock))
            self.assertEqual(outgoing["type"], "device_action")
            self.assertEqual(outgoing["action"], "open_url")
            self.assertEqual(outgoing["value"], "https://kde.org")
            _ws_send_text(sock, json.dumps({"type": "device_action_result", "action": "open_url", "ok": True, "detail": "Aberto no celular"}))
            t.join(2.0)
            self.assertTrue(result_box and result_box[0]["ok"])

            sock.close()
        finally:
            gw.stop()
            for fh in (bridge._in, bridge._out):
                try:
                    fh.close()
                except OSError:
                    pass

    def test_android_skill_delegates_to_remote_gateway(self) -> None:
        skill = AndroidSkill()
        with patch.object(remote_gateway, "connected_count", return_value=0):
            self.assertFalse(skill.available())
            self.assertIn("Nenhum aplicativo", skill.execute(action="status"))
        with (
            patch.object(remote_gateway, "connected_count", return_value=1),
            patch.object(remote_gateway, "send_device_action", return_value={"ok": True, "detail": "Aberto no celular"}) as send_mock,
        ):
            self.assertTrue(skill.available())
            out = skill.execute(action="open_url", value="https://kde.org")
        send_mock.assert_called_once_with("open_url", "https://kde.org", title="")
        self.assertIn("Aberto no celular", out)

    def test_pairing_uri_and_qr_generation(self) -> None:
        uri = pairing_uri("192.168.1.10", 8765, "tok_abc")
        self.assertIn("kepler://pair?", uri)
        self.assertIn("ws%3A%2F%2F192.168.1.10%3A8765%2Fws", uri)
        self.assertIn("token=tok_abc", uri)
        qr = render_qr_ascii(uri)
        if qr:
            self.assertGreater(len(qr.splitlines()), 10)
        png = render_qr_png(uri)
        if png:
            self.assertTrue(Path(png).is_file())

    def test_kde_connect_pairing_session_and_unique_qr(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0, pair_approver=lambda _name, _pin: True)
        s1 = gw.new_pairing_session()
        s2 = gw.new_pairing_session()
        self.assertNotEqual(s1.pair_id, s2.pair_id)
        self.assertNotEqual(pairing_uri("127.0.0.1", 8765, s1), pairing_uri("127.0.0.1", 8765, s2))

        port = gw.start()
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET /pair HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += sock.recv(4096)
            self.assertIn(b"101 Switching Protocols", buf)
            _ws_send_text(
                sock,
                json.dumps({
                    "type": "pair_request",
                    "device_id": "moto-test-1",
                    "device_name": "Motorola Test",
                    "pair_id": s2.pair_id,
                    "pin": s2.pin,
                    "code": s2.code,
                }),
            )
            reply = json.loads(_ws_recv_text(sock))
            sock.close()
            self.assertEqual(reply["type"], "pair_accepted")
            self.assertTrue(gw.is_valid_token(reply["token"]))
        finally:
            gw.unpair_device("moto-test-1")
            gw.stop()


if __name__ == "__main__":
    unittest.main()
