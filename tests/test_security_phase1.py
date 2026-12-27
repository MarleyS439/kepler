"""Testes de segurança da Fase 1: revogação, token global, Nível 1/2, taint, SSRF e Agent.cancel()."""

import base64
import json
import os
import socket
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.agent import Agent  # noqa: E402
from skills import guardrails  # noqa: E402
from skills.terminal.skill import TerminalSkill  # noqa: E402
from ui.bridge import Bridge  # noqa: E402
from ui.remote import CliRemoteAdapter, RemoteGateway, pairing_uri  # noqa: E402


def _ws_handshake(port: int, token: str) -> tuple[socket.socket, str, bytes]:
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


def _ws_send_json(sock: socket.socket, payload: dict) -> None:
    raw = json.dumps(payload).encode("utf-8")
    mask = b"\x01\x02\x03\x04"
    header = bytearray([0x81])
    if len(raw) < 126:
        header.append(0x80 | len(raw))
    else:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", len(raw)))
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(raw))
    sock.sendall(bytes(header) + mask + masked)


class Phase1SecurityTests(unittest.TestCase):
    def tearDown(self) -> None:
        guardrails.reset_turn_taint()

    def test_global_token_rejected_and_default_bind_is_loopback(self) -> None:
        gw = RemoteGateway(port=0)
        self.assertEqual(gw.host, "127.0.0.1")
        self.assertFalse(gw.is_valid_token(gw.token))
        self.assertIn("wss%3A%2F%2F", pairing_uri("127.0.0.1", 8765, "tok", tls=True))

    def test_unpair_device_closes_active_websocket_immediately(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0)
        tok = "tok-revoke-live-1"
        gw._devices["dev-revoke"] = {"name": "Revoke Phone", "token": tok, "paired_at": "2026-12-27T18:00:00"}
        port = gw.start()
        try:
            sock, resp, _ = _ws_handshake(port, tok)
            self.assertIn("101 Switching Protocols", resp)
            time.sleep(0.05)
            self.assertEqual(gw.connected_count(), 1)
            self.assertTrue(gw.unpair_device("dev-revoke"))
            time.sleep(0.05)
            self.assertEqual(gw.connected_count(), 0)
            # Novo handshake com o mesmo token deve ser recusado com 401
            sock2, resp2, _ = _ws_handshake(port, tok)
            sock2.close()
            self.assertIn("401 Unauthorized", resp2)
            sock.close()
        finally:
            gw.stop()

    def test_remote_answer_blocked_for_level2_and_invalid_nonce(self) -> None:
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        os.close(w1)
        os.close(r2)
        bridge = Bridge(r1, w2)
        try:
            # Simula confirmação Nível 2 (terminal:exec) pendente
            bridge._ask_id = 7
            bridge._pending_asks[7] = {
                "level": guardrails.LEVEL_LOCAL_ONLY,
                "nonce": "nonce-l2",
                "expires_at": time.time() + 60,
                "label": "terminal:exec",
            }
            bridge.dispatch_remote({"type": "answer", "id": 7, "allow": True, "nonce": "nonce-l2"})
            self.assertTrue(bridge._answers.empty())

            # Simula confirmação Nível 1 com nonce errado e expirado
            bridge._pending_asks[8] = {
                "level": guardrails.LEVEL_REMOTE_APPROVABLE,
                "nonce": "nonce-real",
                "expires_at": time.time() + 60,
                "label": "filesystem:edit",
            }
            bridge.dispatch_remote({"type": "answer", "id": 8, "allow": True, "nonce": "nonce-errado"})
            self.assertTrue(bridge._answers.empty())

            # Nonce válido em Nível 1 deve ser aceito
            bridge.dispatch_remote({"type": "answer", "id": 8, "allow": True, "nonce": "nonce-real"})
            self.assertFalse(bridge._answers.empty())
            self.assertEqual(bridge._answers.get_nowait(), (8, True))

            # Nonce válido mas TTL expirado deve ser bloqueado
            bridge._pending_asks[9] = {
                "level": guardrails.LEVEL_REMOTE_APPROVABLE,
                "nonce": "nonce-exp",
                "expires_at": time.time() - 1,
                "label": "filesystem:edit",
            }
            bridge.dispatch_remote({"type": "answer", "id": 9, "allow": True, "nonce": "nonce-exp"})
            self.assertTrue(bridge._answers.empty())
        finally:
            for fh in (bridge._in, bridge._out):
                try:
                    fh.close()
                except OSError:
                    pass

    def test_ssrf_blocks_private_loopback_metadata_and_schemes(self) -> None:
        blocked_urls = [
            "http://127.0.0.1:11434/api/tags",
            "http://localhost:8765/ws",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://[::1]:11434/",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https://user:pass@example.com/",
        ]
        for url in blocked_urls:
            ok, reason = guardrails.is_safe_url(url, allow_local=False)
            self.assertFalse(ok, f"URL deveria ser bloqueada: {url} (retornou ok={ok}, {reason})")

    def test_private_paths_and_strict_read_only_shell(self) -> None:
        private_paths = [
            Path.home() / ".ssh" / "id_rsa",
            Path.home() / ".gnupg" / "pubring.kbx",
            Path.home() / ".voice_assistant" / "remote_devices.json",
            Path("/home/marley/Projetos/kepler/.env"),
            Path("/home/marley/Projetos/kepler/.env.local"),
            Path("/home/marley/Projetos/kepler/my_secret.txt"),
            Path("/home/marley/Projetos/kepler/api_token.json"),
            Path("/etc/passwd"),
        ]
        for p in private_paths:
            self.assertTrue(guardrails.is_private_path(p), f"Caminho deveria ser privado: {p}")

        term = TerminalSkill()
        for cmd in (
            "ls | grep foo",
            "ls; id",
            "ls && whoami",
            "echo hi > out.txt",
            "cat $(which ls)",
        ):
            self.assertFalse(term._is_read_only(cmd), f"Comando com metacaractere deveria exigir aprovação: {cmd}")
        self.assertTrue(term._is_read_only("git status"))

    def test_taint_untrusted_web_forces_level2_local_only(self) -> None:
        ws = Path.home() / "Projetos" / "kepler" / "README.md"
        # Sem taint, escrita dentro de workspace permitido é Nível 1
        guardrails.reset_turn_taint()
        self.assertEqual(
            guardrails.classify_permission_level("filesystem:edit", f"path: {ws}"),
            guardrails.LEVEL_REMOTE_APPROVABLE,
        )
        # Após ler web não confiável, mesma escrita sobe para Nível 2 (somente PC local)
        guardrails.mark_untrusted_web("browser")
        self.assertTrue(guardrails.is_turn_tainted())
        self.assertEqual(
            guardrails.classify_permission_level("filesystem:edit", f"path: {ws}"),
            guardrails.LEVEL_LOCAL_ONLY,
        )

    def test_agent_cancel_exists_terminates_proc_and_stops_konstela(self) -> None:
        ag = Agent()
        fake_proc = MagicMock()
        fake_proc.poll.return_value = None
        ag.register_process(fake_proc)
        fake_host = MagicMock()
        with patch("skills.konstela.skill.current_host", return_value=fake_host):
            ag.cancel()
        self.assertTrue(ag.is_cancelled())
        fake_proc.terminate.assert_called_once()
        fake_host.send_action.assert_called_once_with("tab", op="stop")
        ag.unregister_process(fake_proc)

    def test_cli_remote_confirm_pair_denies_without_tty(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0)
        cli = CliRemoteAdapter(gw)
        with patch.object(sys.stdin, "isatty", return_value=False):
            self.assertFalse(cli.confirm_remote_pair("Android", "123456"))

    def test_cli_remote_cancel_calls_agent_cancel_without_attribute_error(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0)
        cli = CliRemoteAdapter(gw)
        with patch("core.agent.agent.cancel") as cancel_mock:
            cli.dispatch_remote({"type": "cancel"})
        cancel_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
