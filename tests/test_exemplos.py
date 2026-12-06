"""Exemplos da tela inicial, perfil do usuário, escolha de monitor, conversões e raciocínio visível."""

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from actions.deterministic_router import handle_deterministic_command  # noqa: E402
from skills.registry import registry  # noqa: E402
from ui import examples  # noqa: E402


class ExamplesTest(unittest.TestCase):
    def test_every_example_names_real_skills(self):
        names = {skill.name for skill in registry.all()}
        for example in examples.EXAMPLES:
            self.assertTrue(set(example.skills) <= names, example.text)
            self.assertIn(example.group, examples.GROUP_ICONS, example.text)

    def test_many_ideas_for_the_home_screen(self):
        short = [e for e in examples.EXAMPLES if e.complete and len(e.text) <= 40]
        self.assertGreaterEqual(len(short), 40)
        self.assertEqual(len({e.text for e in examples.EXAMPLES}), len(examples.EXAMPLES), "exemplos repetidos")

    def test_offline_examples_are_marked(self):
        listed = examples.as_list({examples.ONLINE: False, examples.KTASKS: True})
        weather = next(item for item in listed if item["text"] == "como está o tempo agora?")
        self.assertFalse(weather["ready"])
        self.assertTrue(next(item for item in listed if item["text"] == "que horas são?")["ready"])

    def test_instant_examples_reach_their_skill(self):
        calls = []
        with patch.object(registry, "execute", side_effect=lambda name, **args: calls.append(name) or "ok"):
            for text in ("o que você estudou?", "quais monitores estão conectados?", "quais containers estão rodando?"):
                calls.clear()
                handle_deterministic_command(text)
                expected = next(e for e in examples.EXAMPLES if e.text == text).skills
                self.assertTrue(calls and calls[0] in expected, (text, calls))


class ConversionTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(handle_deterministic_command("converta 5 milhas para quilômetros"), "5 milhas = 8,05 km")
        self.assertEqual(handle_deterministic_command("quanto é 100 fahrenheit em celsius?"), "100 °F = 37,78 °C")
        self.assertEqual(handle_deterministic_command("2,5 litros em ml"), "2,5 litros = 2.500 ml")
        # Grandezas diferentes não se convertem
        self.assertIsNone(handle_deterministic_command("10 km em kg"))


class MonitorTest(unittest.TestCase):
    MONITORS = [{"name": "eDP-1", "geometry": (0, 0, 1366, 768), "priority": 1},
                {"name": "HDMI-A-1", "geometry": (1366, 0, 1920, 1080), "priority": 2}]

    def test_pick_by_words(self):
        from skills.desktop.skill import describe_monitor, pick_monitors

        names = lambda text: [m["name"] for m in pick_monitors(text, self.MONITORS) or []]  # noqa: E731
        self.assertEqual(names("o que tem na minha tela?"), [], "sem dizer qual: a pessoa escolhe a área")
        self.assertEqual(names("o que tem na tela do notebook?"), ["eDP-1"])
        self.assertEqual(names("print do monitor da direita"), ["HDMI-A-1"])
        self.assertEqual(names("monitor externo"), ["HDMI-A-1"])
        self.assertEqual(names("todos"), ["eDP-1", "HDMI-A-1"])
        self.assertIsNone(pick_monitors("3", self.MONITORS))
        self.assertEqual(describe_monitor(self.MONITORS[1], self.MONITORS), "monitor externo, à direita")

    def test_named_monitor_shows_the_frame_before_capturing(self):
        from skills.desktop import skill as desktop

        order = []
        with patch.object(desktop.DesktopSkill, "_get_active_monitors", return_value=self.MONITORS), \
                patch.object(desktop, "show_where", side_effect=lambda ms: order.append(("moldura", ms[0]["name"]))), \
                patch.object(desktop.DesktopSkill, "_capture_monitor", side_effect=lambda m, ms, path: order.append("captura") or path.write_bytes(b"x") or True):
            result = desktop.DesktopSkill().execute(action="screenshot", monitor="direita")
        self.assertEqual(order, [("moldura", "HDMI-A-1"), "captura"])
        self.assertIn("monitor externo, à direita", result)
        Path(result.split("salvei em ")[-1]).unlink(missing_ok=True)


class ProfileTest(unittest.TestCase):
    def test_typed_values_win_over_the_system(self):
        from memory import profile

        desktop = {"name": "Nome Do Sistema", "email": "sistema@exemplo.com", "avatar": "", "source": "teste"}
        with patch.object(profile, "from_desktop", return_value=dict(desktop)), \
                patch.object(profile.settings, "load", return_value={"profile": {"name": "Outro Nome"}}):
            loaded = profile.load()
        self.assertEqual(loaded["name"], "Outro Nome")
        self.assertEqual(loaded["first_name"], "Outro")
        self.assertEqual(loaded["email"], "sistema@exemplo.com")

    def test_email_never_goes_to_the_cloud(self):
        from core import cloud
        from memory import profile

        with patch.object(profile, "load", return_value={"name": "Ana", "email": "ana@exemplo.com"}):
            with patch.object(cloud, "active", return_value="gemini"):
                self.assertNotIn("ana@exemplo.com", profile.prompt_line())
            with patch.object(cloud, "active", return_value=""):
                self.assertIn("ana@exemplo.com", profile.prompt_line())

    def test_invalid_email_is_refused(self):
        from memory import profile

        with patch.object(profile.settings, "save") as save:
            self.assertTrue(profile.save(email="não é e-mail"))
        save.assert_not_called()


class ReasoningTest(unittest.TestCase):
    def test_terminal_shows_reasoning_in_grey_and_how_long(self):
        from rich.console import ColorSystem

        from actions.interaction import TerminalOutput
        from config import config
        from ui import render
        from ui.theme import console

        buffer = io.StringIO()
        with patch.object(console, "_file", buffer), patch.object(console, "_force_terminal", True), \
                patch.object(console, "_color_system", ColorSystem.TRUECOLOR), patch.object(render.events, "active", return_value=False), \
                patch("ui.events.emit", return_value=False), patch.object(config, "SHOW_REASONING", True), \
                patch.object(config, "SPEAK_ENABLED", False):
            out = TerminalOutput()
            out.reasoning("Primeiro vejo os dados. ")
            out.reasoning("Depois respondo.")
            out.text("Resposta.")
            out._close_text()
        import re

        plain = re.sub(r"\x1b\[[0-9;]*m", "", buffer.getvalue())
        self.assertIn("Raciocínio", plain)
        self.assertIn("Depois respondo.", plain)
        self.assertIn("raciocinou", plain)
        self.assertLess(plain.index("raciocinou"), plain.index("Resposta."))

    def test_window_receives_reasoning_apart_from_the_answer(self):
        from actions.interaction import TerminalOutput

        sent = []
        with patch("ui.events.emit", side_effect=lambda kind, **data: sent.append((kind, data)) or True), \
                patch("ui.events.active", return_value=True):
            out = TerminalOutput()
            out.reasoning("pensando")
            out._end_reasoning()
        self.assertEqual(sent[0], ("reasoning", {"delta": "pensando"}))
        self.assertEqual(sent[1][0], "reasoning_end")


if __name__ == "__main__":
    unittest.main()
