"""Versão: fonte única para o terminal, a janela e os relatórios."""

import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core import version  # noqa: E402


class VersionTest(unittest.TestCase):
    def test_version_follows_the_release(self):
        self.assertRegex(version.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(version.short(), f"v{version.VERSION}")
        data = version.info()
        self.assertEqual(data["version"], version.VERSION)
        self.assertEqual(data["label"], version.short())
        self.assertEqual(data["repository"], version.REPOSITORY)
        self.assertTrue(data["python"])
        self.assertTrue(data["system"])
        self.assertEqual(data["full"], version.full())

    def test_commit_is_read_from_the_repository(self):
        commit = version.commit()
        # Numa instalação sem .git o commit é vazio; no projeto, é o começo do HEAD
        if (Path(__file__).resolve().parent.parent / ".git").exists():
            self.assertRegex(commit, r"^[0-9a-f]{7}$")

    def test_terminal_command_shows_version(self):
        from rich.console import Console

        from ui import commands, theme

        console = Console(file=io.StringIO(), width=80, theme=theme._rich_theme(theme.palette()), highlight=False)
        with patch.object(commands, "console", console):
            self.assertTrue(commands.handle_command("/versao"))
        output = console.file.getvalue()
        self.assertIn(version.short(), output)
        self.assertIn(version.info()["system"], output)
        if version.commit():
            self.assertIn(version.commit(), output)

    def test_aliases_and_spoken_phrase(self):
        from ui.commands import COMMANDS, find_command

        for name in ("/versao", "/versão", "/version", "/sobre"):
            self.assertEqual(find_command(name).names[0], "/versao")
        command = next(item for item in COMMANDS if item.names[0] == "/versao")
        self.assertIn("qual e a sua versao", command.phrases)
