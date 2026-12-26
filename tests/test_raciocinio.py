"""Raciocínio antes de responder: só para modelos que têm o modo, com folga de tokens e fora da resposta."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import llm  # noqa: E402
from core.agent import Agent, AgentOutput, Reply  # noqa: E402
from core.llm import Chunk  # noqa: E402


class PayloadTest(unittest.TestCase):
    def payload(self, enabled, capabilities, **opts):
        with patch.object(config, "THINKING", enabled), patch.object(llm, "capabilities", return_value=frozenset(capabilities)):
            return llm._payload([], stream=True, **opts)

    def test_only_models_with_the_mode_are_asked_to_think(self):
        self.assertTrue(self.payload(True, {"tools", "thinking"}, num_predict=700)["think"])
        self.assertFalse(self.payload(True, {"tools"}, num_predict=700)["think"], "o Ollama recusa think num modelo sem o modo")
        self.assertFalse(self.payload(False, {"thinking"}, num_predict=700)["think"])

    def test_thinking_gets_its_own_token_budget(self):
        on = self.payload(True, {"thinking"}, num_predict=700)
        off = self.payload(False, {"thinking"}, num_predict=700)
        self.assertEqual(on["options"]["num_predict"], 700 + llm.THINKING_TOKENS)
        self.assertEqual(off["options"]["num_predict"], 700)

    def test_warmup_never_thinks(self):
        with patch.object(config, "THINKING", True), patch.object(llm, "capabilities", return_value=frozenset({"thinking"})), \
             patch.object(llm._session, "post") as post:
            llm.warmup()
        sent = post.call_args.kwargs["json"]
        self.assertFalse(sent["think"])
        self.assertEqual(sent["options"]["num_predict"], 1)

    def test_capabilities_are_asked_once(self):
        llm._capabilities.pop("modelo-de-teste", None)
        self.addCleanup(llm._capabilities.pop, "modelo-de-teste", None)
        with patch.object(llm._session, "post") as post:
            post.return_value.ok = True
            post.return_value.json.return_value = {"capabilities": ["completion", "thinking"]}
            self.assertTrue(llm.supports_thinking("modelo-de-teste"))
            self.assertTrue(llm.supports_thinking("modelo-de-teste"))
        self.assertEqual(post.call_count, 1)


class Recorder(AgentOutput):
    def __init__(self):
        self.labels, self.texts = [], []

    def thinking(self, label):
        self.labels.append(label)

    def text(self, delta):
        self.texts.append(delta)


class AgentThinkingTest(unittest.TestCase):
    def generate(self, chunks):
        out, reply = Recorder(), Reply()
        with patch.object(llm, "stream_chat", lambda *_a, **_k: (chunk for chunk in chunks)):
            Agent._generate([], [], out, reply, 0.0, 700)
        return out, reply

    def test_reasoning_stays_out_of_the_answer(self):
        out, reply = self.generate([Chunk(thinking="Vamos ver: 17 vezes 23..."), Chunk(thinking=" dá 391."),
                                    Chunk(text="391."), Chunk(done=True, tokens=3)])
        self.assertEqual(reply.text, "391.")
        self.assertNotIn("17 vezes", "".join(out.texts))
        self.assertEqual(out.labels, ["Raciocinando"])
        self.assertEqual(reply.thinking_tokens, 2)

    def test_explains_when_thinking_used_the_whole_budget(self):
        chunks = [Chunk(thinking="hmm ")] * 5 + [Chunk(done=True, truncated=True)]
        with patch.object(llm, "stream_chat", lambda *_a, **_k: (chunk for chunk in chunks)), \
             patch("core.agent.registry.to_ollama_tools", return_value=[]), patch("core.agent.HISTORY", [{"role": "user", "content": "x"}]):
            reply = Reply()
            Agent()._converse("x", AgentOutput(), reply, 0.0)
        self.assertIn("/thinking off", reply.text)


class CommandTest(unittest.TestCase):
    def test_phrases_and_command_switch_it(self):
        from ui import commands

        saved = {}
        with patch.object(config.settings, "save", lambda **values: saved.update(values)), \
             patch.object(config, "THINKING", False), patch.object(commands, "notice"), \
             patch.object(llm, "capabilities", return_value=frozenset({"thinking"})):
            self.assertTrue(commands.handle_command("ativar raciocínio"))
            self.assertTrue(config.THINKING)
            self.assertTrue(commands.handle_command("/thinking off"))
            self.assertFalse(config.THINKING)
            self.assertFalse(commands.handle_command("qual o raciocínio por trás disso?"))
        self.assertEqual(saved, {"thinking": False})


if __name__ == "__main__":
    unittest.main()
