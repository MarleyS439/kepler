"""Preferências lembradas em todas as conversas, e o local salvo como cidade padrão do clima."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import settings  # noqa: E402
from memory import instructions, preferences  # noqa: E402


class FakeSettings:
    """Preferências em memória, no lugar do settings.json."""

    def __init__(self):
        self.data = {}

    def load(self):
        return dict(self.data)

    def save(self, **values):
        self.data.update(values)


class PreferencesTest(unittest.TestCase):
    def setUp(self):
        self.store = FakeSettings()
        for target in (patch.object(settings, "load", self.store.load), patch.object(settings, "save", self.store.save)):
            target.start()
            self.addCleanup(target.stop)

    def test_add_list_remove_and_limits(self):
        self.assertIn("Vou lembrar", preferences.add("eu prefiro respostas curtas."))
        self.assertIn("Já sei", preferences.add("Eu prefiro respostas curtas"))
        self.assertEqual(preferences.load(), ["Eu prefiro respostas curtas"])
        for number in range(preferences.MAX_ITEMS):
            preferences.add(f"preferência {number}")
        self.assertEqual(len(preferences.load()), preferences.MAX_ITEMS)
        self.assertTrue(preferences.remove(1))
        self.assertFalse(preferences.remove(99))
        preferences.clear()
        self.assertEqual(preferences.load(), [])

    def test_prompt_carries_preferences_and_stays_stable(self):
        plain = config.build_system_prompt()
        self.assertNotIn("PREFERÊNCIAS", plain)
        preferences.add("eu uso o editor Kate")
        prompt = config.build_system_prompt()
        self.assertIn("- Eu uso o editor Kate", prompt)
        self.assertTrue(prompt.startswith(plain))
        self.assertEqual(prompt, config.build_system_prompt())

    def test_phrase_and_command(self):
        from ui import commands

        with patch.object(commands, "notice"), patch("memory.memory.refresh_system_prompt"):
            self.assertTrue(commands.handle_command("lembre que eu moro em Ferraz de Vasconcelos"))
            self.assertTrue(commands.handle_command("/preferencias prefiro respostas em tópicos"))
            self.assertEqual(preferences.load(), ["Eu moro em Ferraz de Vasconcelos", "Prefiro respostas em tópicos"])
            self.assertTrue(commands.handle_command("/preferencias apagar 1"))
            self.assertEqual(preferences.load(), ["Prefiro respostas em tópicos"])
            # Lembrete continua sendo lembrete
            self.assertFalse(commands.handle_command("me lembre de comprar pão"))


class InstructionsTest(unittest.TestCase):
    """Instruções personalizadas: limpeza, limite, prompt e comandos."""

    def setUp(self):
        self.store = FakeSettings()
        for target in (patch.object(settings, "load", self.store.load), patch.object(settings, "save", self.store.save)):
            target.start()
            self.addCleanup(target.stop)

    def test_saves_cleans_and_limits(self):
        saved = instructions.save("  Responda com mais detalhes.  \n\n\n\nExplique o porquê.\r\n")
        self.assertEqual(saved, "Responda com mais detalhes.\n\nExplique o porquê.")
        self.assertEqual(instructions.load(), saved)
        with self.assertRaises(ValueError):
            instructions.save("x" * (instructions.MAX_CHARS + 1))
        self.assertEqual(instructions.load(), saved, "o erro não pode alterar o que já estava salvo")
        instructions.clear()
        self.assertEqual(instructions.load(), "")

    def test_prompt_carries_instructions_and_command_refreshes_history(self):
        from memory import memory
        from ui import commands

        previous = memory.HISTORY[0]["content"]
        self.addCleanup(memory.HISTORY[0].__setitem__, "content", previous)
        plain = config.build_system_prompt()
        self.assertNotIn("AJUSTES DO USUÁRIO", plain)
        with patch.object(commands, "notice") as notice, patch.object(commands, "console"):
            self.assertTrue(commands.handle_command("/prompt Responda com mais detalhes\nE dê exemplos."))
            self.assertEqual(instructions.load(), "Responda com mais detalhes\nE dê exemplos.")
            self.assertIn("Responda com mais detalhes", config.build_system_prompt())
            self.assertTrue(config.build_system_prompt().startswith(plain))
            self.assertIn("Responda com mais detalhes\nE dê exemplos.", memory.HISTORY[0]["content"])
            self.assertTrue(commands.handle_command("/prompt ver"))
            printed = " ".join(str(call.args[0]) for call in commands.console.print.call_args_list)
            self.assertIn("Responda com mais detalhes", printed)
            self.assertTrue(commands.handle_command("/prompt limpar"))
            self.assertEqual(instructions.load(), "")
            self.assertNotIn("AJUSTES DO USUÁRIO", memory.HISTORY[0]["content"])
            self.assertIn("removidas", notice.call_args.args[0])

    def test_too_long_command_reports_error_without_saving(self):
        from ui import commands

        with patch.object(commands, "notice") as notice:
            self.assertTrue(commands.handle_command("/prompt " + "x" * (instructions.MAX_CHARS + 1)))
        self.assertIn("máximo", notice.call_args.args[0])
        self.assertEqual(instructions.load(), "")


class WeatherSavedPlaceTest(unittest.TestCase):
    def test_uses_saved_place_without_looking_up_a_city(self):
        from skills.maps.location import Place
        from skills.weather.skill import WeatherSkill

        forecast = MagicMock(status_code=200)
        forecast.json.return_value = {"current": {"temperature_2m": 20, "weather_code": 0}, "daily": {}}
        place = Place("Ferraz de Vasconcelos, São Paulo", -23.56, -46.37)
        with patch("skills.weather.skill.location.saved_place", return_value=place), \
             patch("skills.weather.skill.requests.get", return_value=forecast) as get:
            answer = WeatherSkill().execute(city="")
        self.assertIn("Ferraz de Vasconcelos", answer)
        self.assertEqual(get.call_count, 1, "com o local salvo não precisa buscar o nome da cidade")
        self.assertEqual(get.call_args.kwargs["params"]["latitude"], -23.56)


if __name__ == "__main__":
    unittest.main()
