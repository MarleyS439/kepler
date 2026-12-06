"""O que o modelo lê a cada pedido (schemas, resultados, memória) e o que fica na RAM sem uso."""

import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from config import config  # noqa: E402
from core import agent as agent_module  # noqa: E402
from core.lazy_model import LazyModel  # noqa: E402
from core.tool_calls import render_tools  # noqa: E402
from memory.recall import excerpt  # noqa: E402
from skills.registry import _brief_description, registry  # noqa: E402


class SchemaTest(unittest.TestCase):
    def test_rare_optional_parameters_are_hidden(self):
        browser = registry._compact_schema(registry.get("browser"))["parameters"]
        self.assertNotIn("engine", browser["properties"])
        self.assertNotIn("lang", browser["properties"])
        self.assertIn("query", browser["properties"])
        # O que é obrigatório nunca some, mesmo se alguém listar
        with patch.dict(config.TOOL_HIDDEN_PARAMS, {"document": ("path",)}):
            self.assertIn("path", registry._compact_schema(registry.get("document"))["parameters"]["properties"])

    def test_hidden_parameters_still_work_with_their_defaults(self):
        for name, hidden in config.TOOL_HIDDEN_PARAMS.items():
            skill = registry.get(name)
            self.assertIsNotNone(skill, name)
            self.assertFalse(set(hidden) & set(skill.parameters.get("required", [])), name)

    def test_descriptions_lose_defaults_and_optional_notes(self):
        self.assertEqual(_brief_description("Nome da aba (opcional; padrão é a primeira aba ativa)."), "Nome da aba.")
        self.assertEqual(_brief_description("Urgência. Padrão: 'normal'."), "Urgência.")
        self.assertEqual(_brief_description("Conteúdo a ser copiado quando action='write'."), "Conteúdo a ser copiado.")
        self.assertEqual(_brief_description("O que analisar (usado com 'screenshot')."), "O que analisar.")
        # Exemplos ficam: ensinam o formato ao modelo pequeno
        self.assertIn("ex.:", _brief_description("Duração, ex.: '10m'."))

    def test_rendered_tools_are_compact_json(self):
        text = render_tools(registry.to_ollama_tools(query="pesquise o preço do RTX 5060"))
        line = next(line for line in text.splitlines() if line.startswith('{"type"'))
        self.assertNotIn('", "', line)
        self.assertNotIn('": ', line)
        self.assertEqual(json.loads(line)["function"]["name"], "browser")

    def test_every_schema_got_smaller_or_equal(self):
        for skill in registry.all():
            original = json.dumps(skill.parameters, ensure_ascii=False)
            compact = json.dumps(registry._compact_schema(skill)["parameters"], ensure_ascii=False, separators=(",", ":"))
            self.assertLessEqual(len(compact), len(original), skill.name)


class ResultLimitTest(unittest.TestCase):
    def run_tool(self, name, result):
        reply = agent_module.Reply()
        with patch.object(registry, "execute", return_value=result), patch.object(agent_module, "HISTORY", []):
            return agent_module.Agent._execute(name, {}, agent_module.AgentOutput(), reply)

    def test_most_results_are_cut_at_3000_characters(self):
        self.assertTrue(self.run_tool("browser", "x" * 9000).startswith("x" * 3000 + "\n..."))
        self.assertEqual(self.run_tool("ports", "pequeno"), "pequeno")

    def test_documents_keep_more_text(self):
        result = self.run_tool("document", "y" * 9000)
        self.assertTrue(result.startswith("y" * 4400 + "\n..."))


class ExcerptTest(unittest.TestCase):
    def test_keeps_the_sentence_that_matters_in_the_middle(self):
        text = " ".join(f"palavra{i}" for i in range(150)) + " A multa por rescisão antecipada é de vinte por cento. " + \
            " ".join(f"fim{i}" for i in range(100))
        piece = excerpt(text, "qual a multa de rescisão?", 200)
        self.assertIn("A multa por rescisão antecipada é de vinte por cento.", piece)
        self.assertLess(len(piece), 260)
        self.assertTrue(piece.startswith("…") and piece.endswith("…"))

    def test_short_text_is_untouched(self):
        self.assertEqual(excerpt("texto  curto", "x", 100), "texto curto")


class VoiceTest(unittest.TestCase):
    def test_typing_or_speaking_loads_the_voice_once(self):
        from core import llm

        loads = []
        started = threading.Event()

        def slow_loader():
            started.set()
            time.sleep(0.2)
            loads.append(1)
            return object()

        voice = LazyModel(slow_loader, 60)
        with patch.object(config, "piper", voice), patch.object(config, "SPEAK_ENABLED", True), patch.object(llm, "warmup_async"):
            for _ in range(10):
                llm.wake()
            started.wait(2)
            time.sleep(0.4)
        self.assertEqual(loads, [1])
        self.assertTrue(voice.loaded)
        voice.release()

    def test_text_mode_does_not_load_the_voice(self):
        from core import llm

        voice = LazyModel(lambda: object(), 60)
        with patch.object(config, "piper", voice), patch.object(config, "SPEAK_ENABLED", False), patch.object(llm, "warmup_async"):
            llm.wake()
            time.sleep(0.1)
        self.assertFalse(voice.loaded)

    def test_opening_does_not_load_the_voice(self):
        root = str(Path(__file__).resolve().parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        import main

        with patch.object(config, "piper") as voice, patch.object(config, "SPEAK_ENABLED", True), \
                patch.object(config, "WAKEWORD_ENABLED", False):
            main.warm_audio()
            time.sleep(0.1)
        voice.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
