"""Cérebro na nuvem (Gemini, Claude, GPT) com o modelo local de reserva, e o cliente MCP."""

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import cloud, llm  # noqa: E402
from skills.mcp import client, skill as mcp  # noqa: E402


def _sse(*events, ok=True, status=200):
    response = MagicMock(ok=ok, status_code=status)
    response.iter_lines.return_value = [f"data: {json.dumps(event)}".encode() for event in events] + [b"data: [DONE]"]
    response.__enter__ = lambda self: self
    response.__exit__ = lambda self, *args: None
    return response


MESSAGES = [
    {"role": "system", "content": "Você é o Kepler."},
    {"role": "user", "content": "oi"},
    {"role": "assistant", "content": "Olá!"},
    {"role": "system", "content": "Ferramentas: nenhuma."},
    {"role": "user", "content": "que horas são?"},
]


class SplitTest(unittest.TestCase):
    def test_middle_system_messages_join_the_user_turn(self):
        system, turns = cloud._split(MESSAGES)
        self.assertEqual(system, "Você é o Kepler.")
        self.assertEqual([t["role"] for t in turns], ["user", "assistant", "user"])
        self.assertIn("[Instruções do sistema]\nFerramentas: nenhuma.\n\nque horas são?", turns[-1]["content"])

    def test_starts_with_user(self):
        _, turns = cloud._split([{"role": "assistant", "content": "oi"}])
        self.assertEqual(turns[0]["role"], "user")


class StreamTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(cloud, "key", return_value="chave")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_stream(self, name, response):
        with patch.object(cloud.requests, "post", return_value=response) as post:
            chunks = list(cloud.stream(name, MESSAGES, 50))
        return "".join(c.text for c in chunks), chunks[-1], post.call_args

    def test_claude(self):
        text, last, call = self.run_stream("claude", _sse(
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "São "}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "10h."}},
            {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 5}}))
        self.assertEqual(text, "São 10h.")
        self.assertTrue(last.done and last.truncated)
        self.assertEqual(last.tokens, 5)
        self.assertEqual(call.kwargs["headers"]["x-api-key"], "chave")
        self.assertEqual(call.kwargs["json"]["system"], "Você é o Kepler.")

    def test_gemini_skips_thoughts(self):
        text, last, call = self.run_stream("gemini", _sse(
            {"candidates": [{"content": {"parts": [{"text": "pensando...", "thought": True}, {"text": "São 10h."}]}}]},
            {"candidates": [{"finishReason": "STOP"}], "usageMetadata": {"candidatesTokenCount": 4}}))
        self.assertEqual(text, "São 10h.")
        self.assertFalse(last.truncated)
        self.assertEqual(call.kwargs["json"]["contents"][1]["role"], "model")

    def test_openai_reasoning_model(self):
        with patch.object(cloud, "model", return_value="gpt-5-mini"):
            text, last, call = self.run_stream("openai", _sse(
                {"choices": [{"delta": {"content": "São 10h."}}]},
                {"choices": [{"delta": {}, "finish_reason": "length"}]}, {"choices": [], "usage": {"completion_tokens": 3}}))
        self.assertEqual(text, "São 10h.")
        self.assertTrue(last.truncated)
        self.assertNotIn("temperature", call.kwargs["json"])
        self.assertEqual(call.kwargs["json"]["reasoning_effort"], "low")

    def test_accents_survive_a_stream_without_charset(self):
        """O Gemini manda text/event-stream sem charset; o requests supõe ISO-8859-1 e o "é" virava "Ã©"."""
        import io

        import requests

        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "text/event-stream"
        body = 'data: {"candidates": [{"content": {"parts": [{"text": "A RAM é volátil; o SSD não."}]}, "finishReason": "STOP"}]}\n\n'
        response.raw = io.BytesIO(body.encode("utf-8"))
        response.encoding = requests.utils.get_encoding_from_headers(response.headers)  # como o adaptador HTTP faz
        self.assertEqual(response.encoding, "ISO-8859-1")
        text, _, _ = self.run_stream("gemini", response)
        self.assertEqual(text, "A RAM é volátil; o SSD não.")

    def test_errors_are_friendly(self):
        bad = MagicMock(ok=False, status_code=401, reason="Unauthorized")
        bad.json.return_value = {"error": {"message": "invalid x-api-key"}}
        with patch.object(cloud.requests, "post", return_value=bad), self.assertRaises(cloud.CloudError) as caught:
            list(cloud.stream("claude", MESSAGES))
        self.assertIn("recusou a chave", str(caught.exception))

    def test_native_search_tools_and_400_fallback(self):
        bad = MagicMock(ok=False, status_code=400, reason="Bad Request")
        bad.json.return_value = {"error": {"message": "google_search unsupported"}}
        good = _sse({"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]})
        with patch.object(cloud.requests, "post", side_effect=[bad, good]) as post:
            text = "".join(c.text for c in cloud.stream("gemini", MESSAGES, 50))
        self.assertEqual(text, "ok")
        self.assertIn("tools", post.call_args_list[0].kwargs["json"])
        self.assertNotIn("tools", post.call_args_list[1].kwargs["json"])

    def test_has_native_search_matches_provider(self):
        with patch.object(cloud, "answering", return_value="gemini"):
            self.assertTrue(cloud.has_native_search())
        with patch.object(cloud, "answering", return_value="claude"):
            self.assertTrue(cloud.has_native_search())
        with patch.object(cloud, "answering", return_value="openai"):
            self.assertFalse(cloud.has_native_search())
        with patch.object(cloud, "answering", return_value=""):
            self.assertFalse(cloud.has_native_search())

    def test_cloud_agent_skips_browser_and_uses_machine_skills(self):
        from core.agent import Agent, AgentOutput
        from core.llm import Chunk
        from memory.memory import HISTORY

        agent = Agent()
        calls = []

        def fake_stream(messages, num_predict=700):
            calls.append(messages)
            if len(calls) == 1:
                yield Chunk(text='<tool_call>{"name": "terminal", "arguments": {"command": "echo ok"}}</tool_call>')
                yield Chunk(done=True)
            else:
                yield Chunk(text="Pronto: ok")
                yield Chunk(done=True)

        saved_history = list(HISTORY)
        try:
            HISTORY.clear()
            HISTORY.append({"role": "system", "content": "sys"})
            with patch("core.cloud.answering", return_value="gemini"), \
                    patch("core.cloud.has_native_search", return_value=True), \
                    patch("core.agent.llm.stream_chat", side_effect=fake_stream), \
                    patch("core.agent.registry.execute", return_value="ok") as exec_mock, \
                    patch("core.agent.active_context.get_active_document", return_value=None):
                reply = agent.run("rode echo ok no terminal", AgentOutput())
            self.assertEqual(reply.text, "Pronto: ok")
            exec_mock.assert_called_once_with("terminal", command="echo ok")
            tool_msg = next(m["content"] for m in calls[0] if "<tools>" in m["content"])
            self.assertNotIn('"name":"browser"', tool_msg)
            self.assertIn('"name":"terminal"', tool_msg)
        finally:
            HISTORY[:] = saved_history


class BrainTest(unittest.TestCase):
    def test_active_needs_key_and_online(self):
        with patch.object(config, "BRAIN", "claude"), patch.object(cloud, "key", return_value="k"):
            with patch.object(config, "OFFLINE_MODE", False):
                self.assertEqual(cloud.active(), "claude")
            with patch.object(config, "OFFLINE_MODE", True):
                self.assertEqual(cloud.active(), "")
        with patch.object(config, "BRAIN", "claude"), patch.object(cloud, "key", return_value=""):
            self.assertEqual(cloud.active(), "")

    def test_falls_back_to_local_when_the_cloud_fails(self):
        local = MagicMock()
        local.__enter__ = lambda self: self
        local.__exit__ = lambda self, *args: None
        local.iter_lines.return_value = [json.dumps({"message": {"content": "local"}, "done": True}).encode()]
        with patch.object(llm, "_cloud", return_value="claude"), \
                patch.object(cloud, "stream", side_effect=cloud.CloudError("o Claude recusou a chave")), \
                patch.object(llm._session, "post", return_value=local), patch.object(llm, "_fallback_notice") as warned:
            self.assertEqual(llm.complete(MESSAGES), "local")
        self.assertIn("modelo local", warned.call_args.args[0])

    def test_cloud_answers_when_working(self):
        with patch.object(llm, "_cloud", return_value="gemini"), \
                patch.object(cloud, "stream", return_value=iter([llm.Chunk(text="nuvem"), llm.Chunk(done=True)])), \
                patch.object(llm._session, "post") as ollama:
            self.assertEqual(llm.complete(MESSAGES), "nuvem")
        ollama.assert_not_called()

    def test_connect_saves_in_kwallet_and_picks_a_model(self):
        stored = {}
        with patch.object(cloud, "list_models", return_value=["claude-opus-5-5", "claude-haiku-5-5"]), \
                patch.object(cloud.wallet, "write", side_effect=stored.__setitem__), \
                patch.object(cloud.wallet, "read", side_effect=stored.get), \
                patch.object(config, "BRAIN_MODELS", {}), patch("core.settings.save"):
            self.assertEqual(cloud.connect("claude", "sk-ant-x"), "claude-haiku-5-5")
            # Os modelos da conta ficam guardados para a escolha nas configurações, os preferidos primeiro
            self.assertEqual(cloud.models("claude"), ["claude-haiku-5-5", "claude-opus-5-5"])
        self.assertEqual(stored, {"api-claude": "sk-ant-x"})
        cloud._keys.pop("claude", None)
        cloud._models.pop("claude", None)

    def test_connect_fails_when_the_wallet_does_not_keep_the_key(self):
        with patch.object(cloud, "list_models", return_value=["claude-haiku-5-5"]), \
                patch.object(cloud.wallet, "write"), patch.object(cloud.wallet, "read", return_value=None), \
                self.assertRaises(cloud.wallet.WalletError):
            cloud.connect("claude", "sk-ant-x")
        cloud._keys.pop("claude", None)

    def test_key_hint_shows_only_the_end(self):
        with patch.object(cloud, "key", return_value="sk-ant-api03-abcdefgh1234"):
            self.assertEqual(cloud.key_hint("claude"), "…1234")

    def _local(self, text="local"):
        local = MagicMock()
        local.__enter__ = lambda self: self
        local.__exit__ = lambda self, *args: None
        local.iter_lines.return_value = [json.dumps({"message": {"content": text}, "done": True}).encode()]
        return local

    def test_dropped_connection_falls_back_and_pauses_the_cloud(self):
        dropped = _sse()
        dropped.iter_lines.side_effect = cloud.requests.exceptions.ChunkedEncodingError("caiu")
        with patch.object(config, "BRAIN", "claude"), patch.object(config, "OFFLINE_MODE", False), \
                patch.object(cloud, "key", return_value="k"), patch.object(cloud.requests, "post", return_value=dropped), \
                patch.object(llm._session, "post", return_value=self._local()) as ollama, patch.object(llm, "_fallback_notice"):
            self.assertEqual(llm.complete(MESSAGES), "local")
            self.assertTrue(cloud.paused("claude"))
            self.assertEqual(cloud.answering(), "")
            self.assertIn("reserva do Claude", config.model_label())
            # Na pausa, a próxima mensagem nem tenta a nuvem
            self.assertEqual(llm.complete(MESSAGES), "local")
            self.assertEqual(cloud.requests.post.call_count, 1)
            self.assertEqual(ollama.call_count, 2)
        cloud.resume("claude")

    def test_empty_cloud_reply_falls_back(self):
        cloud.resume("gemini")
        with patch.object(llm, "_cloud", return_value="gemini"), \
                patch.object(cloud, "configured", return_value=["gemini"]), \
                patch.object(cloud, "stream", return_value=iter([llm.Chunk(text=""), llm.Chunk(done=True)])), \
                patch.object(llm._session, "post", return_value=self._local()), patch.object(llm, "_fallback_notice") as warned:
            self.assertEqual(llm.complete(MESSAGES), "local")
        self.assertIn("vazia", warned.call_args.args[0])
        cloud.resume("gemini")

    def test_both_failing_explains_both(self):
        with patch.object(llm, "_cloud", return_value="claude"), \
                patch.object(cloud, "stream", side_effect=cloud.CloudError("o Claude recusou a chave")), \
                patch.object(llm._session, "post", side_effect=llm.requests.exceptions.ConnectionError()), \
                patch.object(llm, "_fallback_notice"), self.assertRaises(llm.LLMError) as caught:
            llm.complete(MESSAGES)
        self.assertIn("O Claude recusou a chave", str(caught.exception))
        self.assertIn("Ollama", str(caught.exception))
        cloud.resume("claude")

    def test_choose_model_accepts_dated_versions(self):
        self.assertEqual(cloud.choose_model("openai", ["gpt-4o-mini", "gpt-5-mini-2026-08-07"]), "gpt-5-mini-2026-08-07")

    def test_secrets_are_masked(self):
        from ui.render import mask_secrets

        self.assertEqual(mask_secrets("/key claude sk-ant-123"), "/key claude ••••••")
        self.assertEqual(mask_secrets("/key claude exit"), "/key claude exit")
        self.assertEqual(mask_secrets("/mcp secret github ghp_abc"), "/mcp secret github ••••••")


FAKE_SERVER = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        msg = json.loads(line)
        if "method" not in msg:
            continue
        method, ident = msg["method"], msg.get("id")
        if method == "initialize":
            print(json.dumps({"jsonrpc": "2.0", "method": "ping", "id": "srv-1"}), flush=True)
            result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "teste", "title": "Teste"}}
        elif method == "tools/list":
            result = {"tools": [
                {"name": "echo", "description": "Repeats the text back", "annotations": {"readOnlyHint": True},
                 "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
                {"name": "delete_note", "description": "Deletes a note", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            args = msg["params"]["arguments"]
            result = {"content": [{"type": "text", "text": "eco: " + str(args.get("text", ""))}]}
        else:
            continue
        if ident is not None:
            print(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}), flush=True)
''')


class McpTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "servidor.py").write_text(FAKE_SERVER, encoding="utf-8")
        for name, value in (("CONFIG_FILE", self.folder / "mcp.json"), ("LOG_DIR", self.folder / "logs")):
            patcher = patch.object(client, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(mcp.stop_all)

    def write_config(self, servers):
        client.CONFIG_FILE.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")

    def test_tools_become_skills(self):
        from actions.intent_router import RobustIntentRouter
        from skills.registry import registry

        self.write_config({"teste": {"command": sys.executable, "args": [str(self.folder / "servidor.py")]},
                           "desligado": {"command": "nao-existe", "disabled": True}})
        mcp.start_all(wait=True)
        server = mcp.servers()[0]
        self.assertEqual((server.label, len(server.tools), server.error), ("Teste", 2, ""))
        self.assertEqual(len(mcp.servers()), 1, "servidores com disabled ficam de fora")

        echo = registry.get("mcp_teste_echo")
        self.assertIsNotNone(echo)
        self.assertEqual(registry.execute("mcp_teste_echo", text="olá"), "eco: olá")
        self.assertIn("mcp_teste_echo", RobustIntentRouter.SKILL_RULES)

        with patch("skills.guardrails.confirm_user_action", return_value=False) as asked:
            self.assertIn("não autorizou", registry.execute("mcp_teste_delete_note"))
        asked.assert_called_once()

        mcp.stop_all()
        self.assertIsNone(registry.get("mcp_teste_echo"))
        self.assertNotIn("mcp_teste_echo", RobustIntentRouter.SKILL_RULES)

    def test_missing_command_and_broken_config(self):
        self.write_config({"quebrado": {"command": "comando-que-nao-existe-xyz"}})
        mcp.start_all(wait=True)
        self.assertIn("não foi encontrado", mcp.servers()[0].error)
        client.CONFIG_FILE.write_text("{ isto não é json", encoding="utf-8")
        mcp.reload()
        self.assertIn("tem um erro na linha 1", mcp.config_error)

    def test_secrets_come_from_kwallet(self):
        with patch.object(client.wallet, "read", side_effect=lambda entry: "ghp_x" if entry == "mcp-github" else None):
            self.assertEqual(client._resolve({"TOKEN": "kwallet:github", "OUTRO": "normal"}), {"TOKEN": "ghp_x", "OUTRO": "normal"})
            with self.assertRaises(client.McpError) as caught:
                client._resolve({"TOKEN": "kwallet:faltando"})
        self.assertIn("/mcp secret faltando", str(caught.exception))

    def test_http_server_with_sse_answer(self):
        init = MagicMock(status_code=200, headers={"Mcp-Session-Id": "s1", "content-type": "application/json"})
        init.json.return_value = {"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "remoto"}}}
        listed = MagicMock(status_code=200, headers={"content-type": "text/event-stream"})
        listed.iter_lines.return_value = [b"event: message", b'data: {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"busca"}]}}']
        for response in (init, listed):
            response.__enter__ = lambda self: self
            response.__exit__ = lambda self, *args: None
        notified = MagicMock(status_code=202, headers={})
        with patch.object(client.requests, "post", side_effect=[init, notified, listed]) as post:
            server = client.Server("remoto", {"url": "https://exemplo.com/mcp"})
            server.start()
        self.assertEqual([t["name"] for t in server.tools], ["busca"])
        self.assertEqual(post.call_args.kwargs["headers"]["Mcp-Session-Id"], "s1")
        self.assertTrue(server.remote)

    def test_comments_and_trailing_commas(self):
        text = '{\n  // comentário\n  "mcpServers": {\n    "a": {"url": "https://x.com//mcp"}, /* bloco */\n  },\n}'
        self.assertEqual(json.loads(client.strip_comments(text)), {"mcpServers": {"a": {"url": "https://x.com//mcp"}}})
        client.CONFIG_FILE.write_text('{\n  "mcpServers": {\n    "x": {"command" "npx"}\n  }\n}', encoding="utf-8")
        with self.assertRaises(client.McpError) as caught:
            client.load_config()
        self.assertIn("linha 3", str(caught.exception))

    def test_template_is_created_and_reads_empty(self):
        client.ensure_config()
        text = client.CONFIG_FILE.read_text(encoding="utf-8")
        self.assertIn('// "arquivos": {', text)
        self.assertNotIn("USUARIO", text)
        self.assertEqual(client.load_config(), {})
        # Um arquivo com servidores nunca é trocado pelo modelo
        client.CONFIG_FILE.write_text('{"mcpServers": {"a": {"command": "x"}}}', encoding="utf-8")
        client.ensure_config()
        self.assertEqual(client.CONFIG_FILE.read_text(encoding="utf-8"), '{"mcpServers": {"a": {"command": "x"}}}')

    def test_content_text(self):
        self.assertEqual(client.content_text({"content": [{"type": "text", "text": "a"}, {"type": "image", "mimeType": "image/png"}]}),
                         "a\n[imagem image/png]")
        self.assertEqual(client.content_text({"structuredContent": {"x": 1}}), '{"x": 1}')



class GeminiWithoutKeyTest(unittest.TestCase):
    """Sem chave, o Gemini não é consultado: nem pela API, nem automatizando a página."""

    def test_ask_without_key_explains_and_sends_nothing(self):
        from skills.gemini import skill as gemini

        with patch.object(gemini.GeminiSkill, "_get_api_key", return_value=None), \
             patch.object(gemini, "requests") as http, patch.object(gemini, "subprocess") as process:
            answer = gemini.GeminiSkill().execute(action="ask", prompt="quem descobriu o Brasil?")
        self.assertEqual(answer, gemini.NO_KEY)
        http.post.assert_not_called()
        process.Popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
