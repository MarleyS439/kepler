"""Nomes dos comandos em inglês; descrições e ajuda conforme o idioma do sistema."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ui import i18n  # noqa: E402


class LocaleTest(unittest.TestCase):
    def test_locale_precedence_and_fallback(self):
        self.assertEqual(i18n.language({"LANG": "pt_BR.UTF-8"}), "pt")
        self.assertEqual(i18n.language({"LANG": "en_US.UTF-8"}), "en")
        self.assertEqual(i18n.language({"LANG": "fr_FR.UTF-8"}), "en")
        self.assertEqual(i18n.language({"LANG": "pt_BR.UTF-8", "LANGUAGE": "en_US:pt_BR"}), "en")
        self.assertEqual(i18n.language({"LANG": "en_US.UTF-8", "LC_MESSAGES": "pt_BR.UTF-8"}), "pt")
        self.assertEqual(i18n.language({"LANG": "pt_BR.UTF-8", "LC_ALL": "en_US.UTF-8"}), "en")
        self.assertEqual(i18n.language({"LANGUAGE": "de_DE:pt_BR", "LANG": "en_US.UTF-8"}), "pt")
        self.assertEqual(i18n.language({"LANG": "fr_FR.UTF-8"}), i18n.FALLBACK)


class CommandsLocaleTest(unittest.TestCase):
    def env(self, value):
        return patch.dict(os.environ, {"LC_ALL": value}, clear=True)

    def test_help_and_usage_follow_the_locale(self):
        from ui.commands import find_command

        with self.env("pt_BR.UTF-8"):
            self.assertEqual(find_command("/help").help, "esta lista")
            location = find_command("/location")
            self.assertEqual(location.usage, "endereço|auto|apagar")
            self.assertIn(("apagar", "esquecer o local e a permissão"), location.arguments())
        with self.env("en_US.UTF-8"):
            self.assertEqual(find_command("/help").help, "this list")
            location = find_command("/location")
            self.assertEqual(location.usage, "address|auto|forget")
            self.assertIn(("forget", "forget the location and permission"), location.arguments())
        with self.env("fr_FR.UTF-8"):
            self.assertEqual(find_command("/help").help, "this list")

    def test_argument_suggestions_follow_the_locale(self):
        from ui.commands import find_command

        with self.env("pt_BR.UTF-8"):
            self.assertIn(("ambar", "Terminal âmbar"), find_command("/theme").arguments())
            self.assertIn(("economico", "metade dos núcleos: menos picos, calor e ventoinha"), find_command("/performance").arguments())
            self.assertIn(("ouviu", "Ouviu errado"), find_command("/bad").arguments())
            self.assertIn(("clipboard livre", "usa quando você pedir; ações de impacto continuam pedindo autorização"),
                          find_command("/skills").arguments())
        with self.env("en_US.UTF-8"):
            self.assertIn(("amber", "Amber terminal"), find_command("/theme").arguments())
            self.assertIn(("economic", "half the cores: fewer spikes, heat and fan noise"), find_command("/performance").arguments())
            self.assertIn(("heard", "Heard it wrong"), find_command("/bad").arguments())
            self.assertIn(("clipboard free", "use when you ask; impactful actions still ask for authorization"),
                          find_command("/skills").arguments())

    def test_command_names_are_english(self):
        from ui.commands import COMMANDS, find_command

        for command in COMMANDS:
            for name in command.names:
                self.assertRegex(name, r"^/[a-z]+$")
        self.assertIsNotNone(find_command("/theme"))
        self.assertIsNone(find_command("/tema"))


if __name__ == "__main__":
    unittest.main()
