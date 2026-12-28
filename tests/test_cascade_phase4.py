"""Testes da Fase 4: modelo local padrão, Retry-After/circuit breaker, fallback cloud->local e script NVMe."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import cloud, llm  # noqa: E402
from core.llm import Chunk  # noqa: E402


class Phase4CascadeTests(unittest.TestCase):
    def tearDown(self) -> None:
        cloud.resume("gemini")
        cloud.resume("groq")

    def test_default_models_and_gemini_lite_priority(self) -> None:
        self.assertEqual(config.DEFAULT_MODEL, "qwen3:4b-instruct-2507-q4_K_M")
        self.assertEqual(config.DEFAULT_VISION_MODEL, "qwen3-vl:4b-instruct")
        self.assertIn("gemini-3.5-flash-lite", cloud.PROVIDERS["gemini"].preferred[:2])
        self.assertIn("gemini-3.1-flash-lite", cloud.PROVIDERS["gemini"].preferred[:2])

    def test_parse_retry_after_and_429_fallback_to_local(self) -> None:
        self.assertEqual(cloud._parse_retry_after({"retry-after": "37"}), 37.0)
        self.assertEqual(cloud._parse_retry_after({"x-ratelimit-reset-tokens": "1500ms"}), 1.5)

        fake_resp = MagicMock()
        fake_resp.ok = False
        fake_resp.status_code = 429
        fake_resp.reason = "Too Many Requests"
        fake_resp.headers = {"retry-after": "45"}
        fake_resp.json.return_value = {"error": {"message": "Rate limit exceeded"}}
        with self.assertRaises(cloud.CloudError) as ctx:
            cloud._raise_for(fake_resp, cloud.PROVIDERS["gemini"])
        self.assertEqual(ctx.exception.retry_after, 45.0)

        def fake_local(_msgs, _num_predict):
            yield Chunk(text='<tool_call>{"name":"timer","arguments":{"action":"status"}}</tool_call>')
            yield Chunk(done=True, tokens=12, cached_tokens=42)

        with (
            patch.object(llm, "_cloud", return_value="gemini"),
            patch("core.cloud.configured", return_value=["gemini"]),
            patch("core.cloud.stream", side_effect=cloud.CloudError("429 quota", retry_after=30.0)),
            patch.object(llm, "_stream_local", side_effect=fake_local) as local_mock,
            patch.object(llm, "_fallback_notice"),
        ):
            chunks = list(llm.stream_chat([{"role": "user", "content": "status do timer"}]))
        local_mock.assert_called_once()
        self.assertTrue(any("timer" in c.text for c in chunks))
        self.assertTrue(cloud.paused("gemini"))

    def test_groq_over_budget_routes_directly_to_local(self) -> None:
        huge_messages = [{"role": "user", "content": "x" * 20000}]  # ~5714 tok > 3400

        def fake_local(_msgs, _num_predict):
            yield Chunk(text="resposta local", done=True, tokens=2)

        with (
            patch.object(llm, "_cloud", return_value="groq"),
            patch("core.cloud.configured", return_value=["groq"]),
            patch("core.cloud.stream") as cloud_stream,
            patch.object(llm, "_stream_local", side_effect=fake_local) as local_mock,
        ):
            chunks = list(llm.stream_chat(huge_messages))
        cloud_stream.assert_not_called()
        local_mock.assert_called_once()
        self.assertEqual("".join(c.text for c in chunks), "resposta local")

    def test_auto_cascade_groq_to_gemini_to_local(self) -> None:
        tried = []

        def fake_stream(prov, _msgs, _num_predict, temperature=0.25, *, model_override=None):
            mdl = model_override or cloud.model(prov)
            tried.append((prov, mdl))
            if prov == "groq":
                raise cloud.CloudError("o Groq pediu para esperar (429)", retry_after=20.0)
            yield Chunk(text="veio do gemini")
            yield Chunk(done=True, tokens=5, cached_tokens=40)

        cloud._model_paused.clear()
        with (
            patch.object(llm, "_cloud", return_value="groq"),
            patch("core.cloud.configured", return_value=["groq", "gemini"]),
            patch("core.cloud.stream", side_effect=fake_stream),
            patch.object(llm, "_stream_local") as local_mock,
            patch.object(llm, "_fallback_notice"),
        ):
            chunks = list(llm.stream_chat([{"role": "user", "content": "oi"}]))
        self.assertEqual("".join(c.text for c in chunks), "veio do gemini")
        self.assertTrue(any(p == "groq" for p, _ in tried))
        self.assertTrue(any(p == "gemini" for p, _ in tried))
        local_mock.assert_not_called()
        cloud._model_paused.clear()

    def test_migration_script_never_deletes_hd_backup(self) -> None:
        script = Path(__file__).resolve().parent.parent / "scripts" / "migrate_ollama_to_nvme.sh"
        self.assertTrue(script.is_file())
        content = script.read_text(encoding="utf-8")
        self.assertIn("/opt/ollama-models", content)
        self.assertIn("/mnt/hd/ollama-models", content)
        self.assertNotIn("rm -rf", content)
        self.assertNotIn("rm -r", content)


if __name__ == "__main__":
    unittest.main()
