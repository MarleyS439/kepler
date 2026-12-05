"""Histórico de conversas: gravar, buscar, reabrir e apagar."""

import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from memory import conversations  # noqa: E402


class ConversationsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "conversas"
        for target in (patch.object(conversations, "FOLDER", self.folder),
                       patch.object(conversations.settings, "load", return_value={})):
            target.start()
            self.addCleanup(target.stop)
        conversations.new_conversation()
        self.addCleanup(conversations.new_conversation)

    def test_records_every_exchange_in_one_private_file(self):
        first = conversations.record("como instalo o docker?", "Use o gerenciador de pacotes.")
        second = conversations.record("e no Fedora?", "Com dnf install docker.")
        self.assertEqual(first, second)
        data = conversations.load(first)
        self.assertEqual(len(data["turns"]), 4)
        self.assertEqual(data["title"], "como instalo o docker?")
        path = self.folder / f"{first}.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)

    def test_each_message_keeps_its_time(self):
        from datetime import datetime

        asked = datetime(2026, 12, 4, 23, 59, 30)
        data = conversations.load(conversations.record("pergunta", "resposta", asked))
        question, answer = data["turns"]
        self.assertEqual(question["at"], "2026-12-04T23:59:30")
        # A resposta fica com a hora em que terminou
        self.assertGreater(datetime.fromisoformat(answer["at"]), asked)
        # Sem a hora da pergunta, as duas ficam com a de agora
        _, plain = conversations.load(conversations.record("outra", "ok"))["turns"][2:]
        self.assertTrue(plain["at"])

    def test_new_conversation_starts_another_file(self):
        first = conversations.record("a", "b")
        conversations.new_conversation()
        self.assertNotEqual(first, conversations.record("c", "d"))
        self.assertEqual(len(conversations.listing()), 2)

    def test_search_finds_words_in_any_question(self):
        conversations.record("como instalo o docker?", "ok")
        conversations.record("e o podman?", "ok")
        conversations.new_conversation()
        conversations.record("receita de bolo", "ok")
        self.assertEqual(len(conversations.listing("podman")), 1)
        self.assertEqual(len(conversations.listing("PÓDMAN docker")), 1)
        self.assertEqual(conversations.listing("kubernetes"), [])

    def test_open_replaces_history_and_continues_the_same_file(self):
        saved = conversations.record("pergunta antiga", "resposta antiga")
        conversations.new_conversation()
        history = [{"role": "system", "content": "prompt"}, {"role": "user", "content": "outra coisa"}]
        conversations.open_conversation(saved, history)
        self.assertEqual([m["content"] for m in history], ["prompt", "pergunta antiga", "resposta antiga"])
        self.assertEqual(conversations.record("e agora?", "agora sim"), saved)
        self.assertEqual(len(conversations.load(saved)["turns"]), 4)

    def test_redo_replaces_the_last_exchange(self):
        saved = conversations.record("p", "resposta ruim")
        conversations.drop_last()
        conversations.record("p", "resposta nova")
        self.assertEqual([t["content"] for t in conversations.load(saved)["turns"]], ["p", "resposta nova"])

    def test_delete_and_disabled(self):
        saved = conversations.record("p", "r")
        conversations.delete_current()
        self.assertEqual(conversations.listing(), [])
        self.assertIsNone(conversations.current())
        with patch.object(conversations.settings, "load", return_value={"conversations": False}):
            self.assertIsNone(conversations.record("p", "r"))
        self.assertFalse(conversations.delete(saved))

    def test_rejects_paths_outside_the_folder(self):
        with self.assertRaises(ValueError):
            conversations.load("../../etc/passwd")

    def test_keeps_only_the_most_recent(self):
        with patch.object(conversations, "MAX_CONVERSATIONS", 3):
            for number in range(5):
                conversations.new_conversation()
                with patch.object(conversations.secrets, "token_hex", return_value=f"{number:06x}"):
                    conversations.record(f"pergunta {number}", "r")
        self.assertEqual(len(list(self.folder.glob("*.json"))), 3)


if __name__ == "__main__":
    unittest.main()
