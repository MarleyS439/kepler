"""Testes unitários do suporte a llamafile e das simplificações do agente/memória."""

import errno
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import llamafile, llm  # noqa: E402
from core.agent import Agent  # noqa: E402
from core.agent_types import AgentOutput  # noqa: E402
from memory import memory  # noqa: E402
from memory.active_context import ActiveDocumentManager  # noqa: E402


class LlamafileCommandAndDiscoveryTests(unittest.TestCase):
    def test_build_command_handles_executable_and_non_executable_llamafile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lf = Path(tmp) / "qwen3-4b.llamafile"
            lf.write_bytes(b"#!/bin/sh\necho ok\n")
            os.chmod(lf, 0o644)
            cmd_non_exec = llamafile.build_command(str(lf), port=8091, threads=6, ctx=4096)
            self.assertEqual(cmd_non_exec[:2], ["sh", str(lf)])
            self.assertIn("--server", cmd_non_exec)
            self.assertIn("--nobrowser", cmd_non_exec)
            self.assertIn("8091", cmd_non_exec)

            os.chmod(lf, stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)
            cmd_exec = llamafile.build_command(str(lf), port=8091, threads=6, ctx=4096)
            self.assertEqual(cmd_exec[0], str(lf))

            cmd_shell = llamafile.build_command(str(lf), via_shell=True)
            self.assertEqual(cmd_shell[:2], ["sh", str(lf)])

    def test_build_command_for_gguf_requires_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "model.gguf"
            gguf.write_bytes(b"GGUF")
            with patch.object(llamafile, "find_llamafile_binary", return_value=None):
                with self.assertRaises(RuntimeError):
                    llamafile.build_command(str(gguf))
            with patch.object(llamafile, "find_llamafile_binary", return_value="/usr/local/bin/llamafile"):
                cmd = llamafile.build_command(str(gguf), port=8085, threads=4, ctx=4096)
                self.assertEqual(cmd[:3], ["/usr/local/bin/llamafile", "-m", str(gguf)])

    def test_discover_files_finds_llamafile_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "tiny.llamafile"
            p2 = Path(tmp) / "other.gguf"
            p1.write_bytes(b"x" * 1024)
            p2.write_bytes(b"y" * 2048)
            with (
                patch.object(llamafile, "_SEARCH_DIRS", (Path(tmp),)),
                patch.object(llamafile, "find_llamafile_binary", return_value=None),
            ):
                found = llamafile.discover_files(str(p1))
                self.assertEqual([item["filename"] for item in found], ["tiny.llamafile"])
            with (
                patch.object(llamafile, "_SEARCH_DIRS", (Path(tmp),)),
                patch.object(llamafile, "find_llamafile_binary", return_value="/usr/bin/llamafile"),
            ):
                found = llamafile.discover_files(str(p1))
                self.assertEqual({item["filename"] for item in found}, {"tiny.llamafile", "other.gguf"})


class LlamafileRuntimeAndStreamTests(unittest.TestCase):
    def test_start_process_retries_with_sh_on_enoexec(self) -> None:
        mgr = llamafile.LlamafileManager()
        fake_proc = MagicMock()
        fake_proc.poll.return_value = None
        seen_cmds = []

        def fake_popen(cmd, **kwargs):
            seen_cmds.append(cmd)
            if len(seen_cmds) == 1:
                raise OSError(errno.ENOEXEC, "Exec format error")
            return fake_proc

        with tempfile.TemporaryDirectory() as tmp:
            lf = Path(tmp) / "demo.llamafile"
            lf.write_bytes(b"bin")
            os.chmod(lf, 0o755)
            with patch.object(llamafile.subprocess, "Popen", side_effect=fake_popen):
                mgr._start_process(str(lf), host="127.0.0.1", port=8099, setup=(str(lf), 4096, 4), active_url="http://127.0.0.1:8099")
            self.assertEqual(len(seen_cmds), 2)
            self.assertEqual(seen_cmds[0][0], str(lf))
            self.assertEqual(seen_cmds[1][:2], ["sh", str(lf)])
            mgr._proc = None

    def test_external_server_without_path_works_and_errors_cleanly_when_offline(self) -> None:
        mgr = llamafile.LlamafileManager()
        with (
            patch.object(config, "LLAMAFILE_PATH", ""),
            patch.object(config, "LLAMAFILE_URL", "http://127.0.0.1:8080"),
            patch.object(mgr, "is_healthy", return_value=True),
        ):
            self.assertEqual(mgr.ensure_running(), "http://127.0.0.1:8080")

        with (
            patch.object(config, "LLAMAFILE_PATH", ""),
            patch.object(config, "LLAMAFILE_URL", "http://127.0.0.1:8080"),
            patch.object(mgr, "is_healthy", return_value=False),
        ):
            with self.assertRaises(llm.LLMError):
                mgr.ensure_running()

    def test_stream_chat_parses_sse_and_reasoning(self) -> None:
        fake_resp = MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.raise_for_status.return_value = None
        fake_resp.iter_lines.return_value = [
            'data: {"choices":[{"delta":{"reasoning_content":"pensando"}}]}',
            'data: {"choices":[{"delta":{"content":"Olá "}}]}',
            'data: {"choices":[{"delta":{"content":"mundo!"},"finish_reason":"stop"}],"usage":{"completion_tokens":4}}',
            "data: [DONE]",
        ]
        with (
            patch.object(llamafile.manager, "ensure_running", return_value="http://127.0.0.1:8080"),
            patch.object(llamafile._session, "post", return_value=fake_resp) as post_mock,
            patch("core.llm._log_perf"),
        ):
            chunks = list(llamafile.stream_chat([{"role": "user", "content": "oi"}], num_predict=120))

        self.assertEqual("".join(c.text for c in chunks), "Olá mundo!")
        self.assertEqual("".join(c.thinking for c in chunks), "pensando")
        self.assertTrue(chunks[-1].done)
        self.assertEqual(chunks[-1].tokens, 4)
        self.assertTrue(post_mock.call_args.args[0].endswith("/v1/chat/completions"))

    def test_llm_dispatches_to_llamafile_and_adjusts_temperature(self) -> None:
        captured = {}

        def fake_lf_stream(messages, num_predict=700, temperature=0.6, repeat_penalty=1.08):
            captured["temperature"] = temperature
            captured["repeat_penalty"] = repeat_penalty
            yield llm.Chunk(text="ok")
            yield llm.Chunk(done=True, tokens=1)

        with (
            patch.object(config, "LOCAL_BACKEND", "llamafile"),
            patch.object(llm, "_cloud", return_value=""),
            patch.object(llamafile, "stream_chat", side_effect=fake_lf_stream),
        ):
            out = list(llm.stream_chat([{"role": "user", "content": "explique docker"}]))
            self.assertEqual("".join(c.text for c in out), "ok")
            self.assertEqual(captured["temperature"], 0.6)
            self.assertEqual(captured["repeat_penalty"], 1.08)

            list(llm.stream_chat([
                {"role": "system", "content": "<tools>\n{}\n</tools>"},
                {"role": "user", "content": "rode ls"},
            ]))
            self.assertEqual(captured["temperature"], 0.25)


class EngineSimplificationTests(unittest.TestCase):
    def setUp(self) -> None:
        memory.reset_history()

    def tearDown(self) -> None:
        memory.reset_history()

    def test_normal_question_does_not_announce_memory_lookup_or_pollute_prompt(self) -> None:
        steps = []
        shown = []

        class SpyOut(AgentOutput):
            def thinking(self, label: str) -> None:
                steps.append(label)

            def text(self, delta: str) -> None:
                shown.append(delta)

        def fake_stream(_msgs, num_predict=700):
            yield llm.Chunk(text="Você pode tentar reiniciar o serviço.")
            yield llm.Chunk(done=True, tokens=7)

        ag = Agent()
        with (
            patch("core.antigravity_engine.should_use", return_value=False),
            patch("core.agent.active_context.is_query_related", return_value=False),
            patch("core.agent.llm.stream_chat", side_effect=fake_stream) as stream_mock,
            patch("core.agent.Agent._recall") as recall_mock,
        ):
            reply = ag.run("como arrumo um erro no meu código python?", SpyOut())

        self.assertNotIn("Consultando a memória", steps)
        recall_mock.assert_not_called()
        # Não descarta resposta legítima que diz "Você pode tentar..." em fluxo normal
        self.assertEqual(stream_mock.call_count, 1)
        self.assertIn("Você pode tentar reiniciar o serviço.", reply.text)
        self.assertEqual("".join(shown), reply.text)

    def test_active_context_ignores_unrelated_generic_words(self) -> None:
        mgr = ActiveDocumentManager()
        mgr._current_doc = {
            "name": "relatorio_vendas.pdf",
            "path": "/tmp/relatorio_vendas.pdf",
            "type": "pdf",
            "full_text": "Relatório trimestral de faturamento e margem operacional.",
            "pages": [],
            "summary": "",
            "keywords": ["relatorio", "trimestral", "faturamento", "margem", "operacional"],
            "fact_card": {},
            "timestamp": 9999999999.0,
        }
        self.assertFalse(mgr.is_query_related("como formatar um texto em python?"))
        self.assertFalse(mgr.is_query_related("o que significa faturamento?"))
        self.assertTrue(mgr.is_query_related("qual a margem operacional no documento?"))

    def test_gui_and_terminal_slash_completion_separation(self) -> None:
        from prompt_toolkit.completion import CompleteEvent
        from prompt_toolkit.document import Document
        from ui.commands import find_command
        from ui.completion import AssistantCompleter

        for removed in ("/status", "/version", "/about", "/copy", "/name", "/preview", "/nextcloud"):
            self.assertIsNone(find_command(removed))

        gui_cmds = {
            c.display_text.strip()
            for c in AssistantCompleter(gui=True).get_completions(Document("/"), CompleteEvent(completion_requested=True))
        }
        term_cmds = {
            c.display_text.strip()
            for c in AssistantCompleter(gui=False).get_completions(Document("/"), CompleteEvent(completion_requested=True))
        }

        self.assertIn("/clear", gui_cmds)
        self.assertIn("/llamafile", gui_cmds)
        self.assertIn("/model", gui_cmds)
        self.assertNotIn("/theme", gui_cmds)
        self.assertNotIn("/code", gui_cmds)
        self.assertNotIn("/rate", gui_cmds)
        # No terminal (Kepler Code), os comandos de fluxo continuam disponíveis
        self.assertIn("/code", term_cmds)
        self.assertIn("/theme", term_cmds)
        self.assertIn("/llamafile", term_cmds)


if __name__ == "__main__":
    unittest.main()
