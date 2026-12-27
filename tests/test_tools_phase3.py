"""Testes da Fase 3: descoberta de tools em 2 estágios, edição segura com undo e extrator JSON-LD."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.agent import Agent  # noqa: E402
from core.agent_types import AgentOutput, Reply  # noqa: E402
from core.llm import Chunk  # noqa: E402
from memory import memory  # noqa: E402
from skills.browser.product_extract import extract_product_data, format_product_compact  # noqa: E402
from skills.filesystem import skill as fs_mod  # noqa: E402


class Phase3ToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        memory.reset_history()

    def tearDown(self) -> None:
        memory.reset_history()

    def test_tool_call_outside_turn_tools_is_rejected(self) -> None:
        # Só oferece 'weather'; o modelo tenta chamar 'terminal' (fora de turn_tools)
        offered = [{"type": "function", "function": {"name": "weather", "parameters": {"type": "object", "properties": {}}}}]
        reply = Reply()
        out = AgentOutput()

        def fake_stream(_msgs, num_predict=700):
            yield Chunk(text='<tool_call>{"name":"terminal","arguments":{"action":"status"}}</tool_call>')
            yield Chunk(done=True, tokens=10)

        with patch("core.llm.stream_chat", side_effect=fake_stream):
            _content, calls = Agent._generate([], offered, out, reply, 0.0, 700)
        self.assertEqual(calls, [])
        self.assertIn("terminal", reply.rejected)

    def test_load_tool_loads_schema_for_next_turn(self) -> None:
        ag = Agent()
        calls_log = []

        def fake_stream(messages, num_predict=700):
            calls_log.append(messages)
            if len(calls_log) == 1:
                yield Chunk(text='<tool_call>{"name":"load_tool","arguments":{"names":["timer"]}}</tool_call>')
                yield Chunk(done=True, tokens=8)
            else:
                # Verifica se 'timer' passou a estar no bloco de tools do próximo passo
                joined = "\n".join(str(m.get("content") or "") for m in messages)
                self.assertIn('"name":"timer"', joined)
                yield Chunk(text="Ferramenta timer carregada e pronta.")
                yield Chunk(done=True, tokens=6)

        with (
            patch("core.llm.stream_chat", side_effect=fake_stream),
            patch("skills.registry.registry.to_ollama_tools", return_value=[
                {"type": "function", "function": {"name": "weather", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["current"]}}}}},
                {"type": "function", "function": {"name": "timer", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["set"]}}}}},
            ]),
        ):
            # Simula início com só 'weather' no filtro
            with patch("core.agent.Agent._recall", side_effect=lambda q, qq, r, o=None: qq):
                reply = ag.run("qual o clima hoje?")
        self.assertGreaterEqual(len(calls_log), 2)
        self.assertIn("carregada", reply.text)

    def test_json_ld_product_validation_and_divergence(self) -> None:
        html_ok = """
        <html><head>
          <script type="application/ld+json">
          {
            "@context": "https://schema.org/",
            "@type": "Product",
            "name": "Notebook Kepler Pro 16GB Bivolt",
            "gtin13": "7891234567895",
            "sku": "KP-PRO-16",
            "offers": {
              "@type": "Offer",
              "price": "4599.90",
              "priceCurrency": "BRL",
              "availability": "https://schema.org/InStock",
              "seller": {"@type": "Organization", "name": "Loja Oficial"}
            }
          }
          </script>
        </head><body></body></html>
        """
        ok_data = extract_product_data(
            html_ok,
            url="https://loja.example/notebook-kepler-pro-16gb",
            expected_code="7891234567895",
            expected_variant="16gb bivolt",
        )
        self.assertEqual(ok_data["source"], "json-ld")
        self.assertEqual(ok_data["price"], 4599.90)
        self.assertEqual(ok_data["currency"], "BRL")
        self.assertEqual(ok_data["confidence"], "confirmado")
        self.assertTrue(ok_data["variant_match"])
        compact = format_product_compact(ok_data)
        self.assertLess(len(compact), 600)
        self.assertEqual(json.loads(compact)["sku"], "KP-PRO-16")

        # SKU divergente deve marcar nao_confirmado
        div_data = extract_product_data(
            html_ok,
            url="https://loja.example/notebook-kepler-pro-16gb",
            expected_code="OUTRO-SKU-999",
        )
        self.assertEqual(div_data["confidence"], "nao_confirmado")
        self.assertNotEqual(div_data["sku"], "OUTRO-SKU-999")

    def test_filesystem_edit_unique_diff_and_undo(self) -> None:
        fs = fs_mod.FileSystemSkill()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            target = tmp_path / "app.py"
            target.write_text("alpha = 1\nbeta = 2\nalpha = 1\n", encoding="utf-8")
            with (
                patch.object(fs, "_is_safe_write_path", return_value=(True, "")),
                patch.object(fs_mod, "UNDO_DIR", tmp_path / "undo"),
                patch.object(fs_mod, "UNDO_INDEX", tmp_path / "undo" / "last_edit.json"),
                patch.object(fs, "SCRATCH_DIR", tmp_path / "scratch"),
            ):
                # Ocorrência duplicada deve falhar pedindo mais contexto
                dup_res = fs._edit_file(target, str(target), "edit", {"old": "alpha = 1", "new": "alpha = 9"})
                self.assertIn("2 vezes", dup_res)

                # Ocorrência única deve editar, gerar diff e criar backup
                ok_res = fs._edit_file(target, str(target), "edit", {"old": "beta = 2", "new": "beta = 42"})
                self.assertIn("-beta = 2", ok_res)
                self.assertIn("+beta = 42", ok_res)
                self.assertIn("beta = 42", target.read_text(encoding="utf-8"))

                # Undo restaura conteúdo original exato
                undo_res = fs._undo_last_edit()
                self.assertIn("revertida", undo_res)
                self.assertEqual(target.read_text(encoding="utf-8"), "alpha = 1\nbeta = 2\nalpha = 1\n")


if __name__ == "__main__":
    unittest.main()
