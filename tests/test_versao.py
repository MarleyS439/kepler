"""Versão: fonte única para o terminal, a janela e os relatórios."""

import sys
import unittest
from pathlib import Path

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

    def test_version_command_removed_from_slash_catalog(self):
        from ui.commands import find_command

        for name in ("/version", "/about", "/status", "/copy", "/name", "/preview", "/nextcloud"):
            self.assertIsNone(find_command(name), f"{name} deveria ter sido removido")
