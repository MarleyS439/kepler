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
from ui.remote import (  # noqa: E402
    CliRemoteAdapter,
    RemoteGateway,
    compute_pairing_proof,
    decrypt_device_token,
    derive_pairing_key,
    pairing_uri,
    remote_gateway,
    render_qr_ascii,
    render_qr_png,
)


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


def _ws_recv_text(sock: socket.socket, initial: bytes = b"") -> tuple[str, bytes]:
    buf = bytearray(initial)
    while len(buf) < 2:
        chunk = sock.recv(4096)
        if not chunk:
            return "", b""
        buf.extend(chunk)
    pos = 2
    length = buf[1] & 0x7F
    if length == 126:
        while len(buf) < 4:
            buf.extend(sock.recv(4096))
        length = struct.unpack("!H", bytes(buf[2:4]))[0]
        pos = 4
    while len(buf) < pos + length:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf.extend(chunk)
    text = bytes(buf[pos:pos + length]).decode("utf-8")
    return text, bytes(buf[pos + length:])


def _handshake(port: int, token: str) -> tuple[socket.socket, str, bytes]:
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
    head, sep, leftover = buf.partition(b"\r\n\r\n")
    return sock, (head + sep).decode("ascii", errors="replace"), leftover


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
            # Token inválido ou token global antigo deve retornar 401
            bad_sock, bad_resp, _ = _handshake(port, "token-errado")
            bad_sock.close()
            self.assertIn("401 Unauthorized", bad_resp)
            glob_sock, glob_resp, _ = _handshake(port, gw.token)
            glob_sock.close()
            self.assertIn("401 Unauthorized", glob_resp)

            # Registra aparelho com token único
            dev_token = "tok-device-test-1"
            gw._devices["test-dev-1"] = {"name": "Test Phone", "token": dev_token, "paired_at": "2026-12-27T18:00:00"}

            # Token válido do aparelho conecta e recebe 'state' inicial
            sock, ok_resp, leftover = _handshake(port, dev_token)
            self.assertIn("101 Switching Protocols", ok_resp)
            first_raw, leftover = _ws_recv_text(sock, leftover)
            first = json.loads(first_raw)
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
            outgoing_raw, leftover = _ws_recv_text(sock, leftover)
            outgoing = json.loads(outgoing_raw)
            self.assertEqual(outgoing["type"], "device_action")
            self.assertEqual(outgoing["action"], "open_url")
            self.assertEqual(outgoing["value"], "https://kde.org")
            _ws_send_text(sock, json.dumps({"type": "device_action_result", "action": "open_url", "ok": True, "detail": "Aberto no celular"}))
            t.join(2.0)
            self.assertTrue(result_box and result_box[0]["ok"])

            sock.close()
        finally:
            gw.unpair_device("test-dev-1")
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
            leftover = buf.split(b"\r\n\r\n", 1)[1]
            info_raw, leftover = _ws_recv_text(sock, leftover)
            info = json.loads(info_raw)
            self.assertEqual(info["type"], "pair_info")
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
            reply_raw, _ = _ws_recv_text(sock, leftover)
            reply = json.loads(reply_raw)
            sock.close()
            self.assertEqual(reply["type"], "pair_accepted")
            self.assertTrue(gw.is_valid_token(reply["token"]))
        finally:
            gw.unpair_device("moto-test-1")
            gw.stop()

    def test_cryptographic_pin_pairing_and_cli_adapter(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0, pair_approver=lambda _name, _pin: True)
        cli = CliRemoteAdapter(gw)
        gw.attach_bridge(cli)
        session = gw.new_pairing_session()

        port = gw.start()
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=3.0)
            key_hdr = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET /pair HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Upgrade: websocket\r\n"
                f"Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key_hdr}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            sock.sendall(req.encode("ascii"))
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += sock.recv(4096)
            leftover = buf.split(b"\r\n\r\n", 1)[1]
            info_raw, leftover = _ws_recv_text(sock, leftover)
            info = json.loads(info_raw)
            self.assertEqual(info["type"], "pair_info")

            # Deriva chave a partir do PIN e envia apenas prova HMAC (sem PIN em texto claro)
            derived = derive_pairing_key(session.pin, info["salt"], info["pair_id"])
            proof = compute_pairing_proof(derived, info["pair_id"], info["nonce"], "cli-android-1")
            _ws_send_text(
                sock,
                json.dumps({
                    "type": "pair_request",
                    "device_id": "cli-android-1",
                    "device_name": "Pixel Test",
                    "pair_id": info["pair_id"],
                    "proof": proof,
                }),
            )
            reply_raw, _ = _ws_recv_text(sock, leftover)
            reply = json.loads(reply_raw)
            sock.close()
            self.assertEqual(reply["type"], "pair_accepted")
            self.assertNotIn("token", reply)
            decrypted = decrypt_device_token(derived, reply["nonce"], reply["encrypted_token"], reply["token_mac"])
            self.assertIsNotNone(decrypted)
            self.assertTrue(gw.is_valid_token(decrypted or ""))
        finally:
            gw.unpair_device("cli-android-1")
            gw.stop()


if __name__ == "__main__":
    unittest.main()
