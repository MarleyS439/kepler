"""Testes da Fase 5: modo Skydive-like (browser_step, captcha_paused, resume, takeover e cancel)."""

import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from skills.konstela.live import LiveBrowserController  # noqa: E402
from ui.remote import CliRemoteAdapter, RemoteGateway  # noqa: E402


class Phase5LiveBrowserTests(unittest.TestCase):
    def test_browser_step_stream_pause_resume_and_cancel(self) -> None:
        emitted = []
        ctrl = LiveBrowserController(emit=lambda kind, **data: emitted.append({"type": kind, **data}))
        ctrl.start_run("run-42", max_steps=5)

        # Passo 1 com miniatura
        ctrl.emit_step(url="https://loja.example/a", title="Produto A", action="navigate", summary="Abrindo loja", thumb_b64="BASE64_1")
        # Miniatura throttled dentro do mesmo segundo
        ctrl.emit_step(url="https://loja.example/b", title="Produto B", action="inspect", summary="Lendo preços", thumb_b64="BASE64_2")
        self.assertEqual(emitted[0]["type"], "browser_step")
        self.assertEqual(emitted[0]["step"], 1)
        self.assertEqual(emitted[0]["thumb_b64"], "BASE64_1")
        self.assertNotIn("thumb_b64", emitted[1])

        # Pausa em captcha_paused e retoma via thread
        ctrl.pause("captcha_paused")
        self.assertEqual(ctrl.state, "captcha_paused")
        resumed_box = []

        def waiter():
            resumed_box.append(ctrl.wait_if_paused())

        t = threading.Thread(target=waiter)
        t.start()
        time.sleep(0.05)
        self.assertTrue(t.is_alive())
        ctrl.resume()
        t.join(1.0)
        self.assertEqual(resumed_box, [True])

        # Takeover foca janela no Konstela
        fake_host = MagicMock()
        with patch("skills.konstela.skill.current_host", return_value=fake_host):
            ctrl.takeover()
        fake_host.send_action.assert_called_once_with("focus", hide_panel=True)
        self.assertEqual(ctrl.state, "takeover")

        # Cancelar destrava espera e retorna False
        ctrl.cancel()
        self.assertTrue(ctrl.is_cancelled)
        self.assertFalse(ctrl.wait_if_paused())
        self.assertEqual(emitted[-1]["action"], "cancelled")

    def test_cli_remote_dispatches_browser_controls(self) -> None:
        gw = RemoteGateway(host="127.0.0.1", port=0)
        cli = CliRemoteAdapter(gw)
        with (
            patch("skills.konstela.live.live_browser.pause") as pause_mock,
            patch("skills.konstela.live.live_browser.resume") as resume_mock,
            patch("skills.konstela.live.live_browser.takeover") as takeover_mock,
        ):
            cli.dispatch_remote({"type": "browser_pause", "reason": "captcha_paused"})
            cli.dispatch_remote({"type": "browser_resume"})
            cli.dispatch_remote({"type": "browser_takeover"})
        pause_mock.assert_called_once_with("captcha_paused")
        resume_mock.assert_called_once()
        takeover_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
