"""Notificações com a identidade do Kepler: nome, ícone e atalho, e botões que chegam numa função."""

import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core import notifications  # noqa: E402


class CommandTest(unittest.TestCase):
    def test_carries_name_icon_and_desktop_entry(self):
        args = notifications.command("Título", "Corpo")
        # Sem estes dois, o Plasma mostra "notify-send" com um ícone de documento vazio
        self.assertIn("string:desktop-entry:kepler", args)
        self.assertEqual(args[args.index("--app-name") + 1], notifications.config.ASSISTANT_NAME)
        self.assertIn(args[args.index("--icon") + 1], ("kepler", str(notifications._ICON_FILE)))
        self.assertEqual(args[-3:], ["--", "Título", "Corpo"])

    def test_title_starting_with_dash_is_not_an_option(self):
        args = notifications.command("-u critical", "x")
        self.assertEqual(args[args.index("--") + 1], "-u critical")

    def test_unknown_urgency_falls_back(self):
        args = notifications.command("a", urgency="altíssima")
        self.assertEqual(args[args.index("--urgency") + 1], "normal")

    def test_icon_file_when_theme_icon_missing(self):
        with patch.object(notifications, "_icon_installed", return_value=False):
            self.assertTrue(notifications.kepler_icon().endswith("assets/icons/themes/breeze/apps/48/kepler.png"))
            self.assertTrue(Path(notifications.kepler_icon()).is_file())


class ActionTest(unittest.TestCase):
    def test_chosen_button_reaches_the_callback(self):
        process = MagicMock()
        process.communicate.return_value = ("snooze\n", "")
        done = threading.Event()
        chosen = []

        def on_action(name):
            chosen.append(name)
            done.set()

        with patch.object(notifications, "available", return_value=True), \
             patch.object(notifications.subprocess, "Popen", return_value=process) as popen:
            self.assertTrue(notifications.send("Fim", actions={"snooze": "Mais 5 minutos"}, on_action=on_action))
        self.assertTrue(done.wait(2))
        self.assertEqual(chosen, ["snooze"])
        self.assertIn("snooze=Mais 5 minutos", popen.call_args.args[0])

    def test_without_notify_send(self):
        with patch.object(notifications, "available", return_value=False):
            self.assertFalse(notifications.send("x"))


class TimerTest(unittest.TestCase):
    def test_snooze_button_starts_five_more_minutes(self):
        from skills.timer.skill import TimerSkill

        timer = TimerSkill()
        with patch.object(notifications, "send") as send, patch.object(timer, "execute") as execute, \
             patch("skills.timer.skill.shutil.which", return_value=None):
            timer._notify_completion("Café", "10 minutos")
            options = send.call_args.kwargs
            self.assertEqual(options["urgency"], "critical")
            self.assertIn("snooze", options["actions"])
            options["on_action"]("snooze")
        execute.assert_called_once_with(action="set", duration="5m", label="Café")


if __name__ == "__main__":
    unittest.main()
