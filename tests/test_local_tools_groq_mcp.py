"""Testes de regressão: ferramentas no modelo local, MCP Lunacy (lunas/read-only/svg) e Groq (cota/retry)."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from actions.intent_router import RobustIntentRouter  # noqa: E402
from core import agent_rules, cloud, llm  # noqa: E402
from core.agent import Agent  # noqa: E402
from core.agent_types import AgentOutput, Reply  # noqa: E402
from core.llm import Chunk  # noqa: E402
from memory import memory  # noqa: E402
from skills.mcp import skill as mcp_skill  # noqa: E402


class LocalToolRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        memory.reset_history()
        RobustIntentRouter.add_dynamic(
            "mcp_lunacy_layers",
            {"lunacy", "lunancy", "lunas", "lunaci", "figma", "design", "prototipo", "wireframe", "layers"},
            "lunacy lunas figma design prototipo wireframe layers svg",
            weight=9,
        )
        RobustIntentRouter.add_dynamic(
            "mcp_lunacy_documents",
            {"lunacy", "lunancy", "lunas", "lunaci", "figma", "design", "documents"},
            "lunacy lunas figma design documents",
            weight=8,
        )

    def tearDown(self) -> None:
        RobustIntentRouter.remove_dynamic("mcp_lunacy_layers")
        RobustIntentRouter.remove_dynamic("mcp_lunacy_documents")
        memory.reset_history()

    def test_mcp_and_lunas_routing_not_wiped_by_svg_or_html(self) -> None:
        avail = ["browser", "filesystem", "mcp_lunacy_layers", "mcp_lunacy_documents"]
        self.assertIn("mcp_lunacy_layers", RobustIntentRouter.filter_skills("crie um design de app no lunas", avail))
        self.assertIn("mcp_lunacy_layers", RobustIntentRouter.filter_skills("cria um protótipo de app mobile em svg", avail))
        self.assertIn("mcp_lunacy_layers", RobustIntentRouter.filter_skills("ative o mcp", avail))
        self.assertIn("mcp_lunacy_layers", RobustIntentRouter.filter_skills("quais mcp estão ativos?", avail))
        # Sem MCP ativo, snippet SVG puro continua sem ferramentas
        self.assertEqual(RobustIntentRouter.filter_skills("cria um ícone simples em svg", ["filesystem", "terminal"]), [])

    def test_planned_search_strips_leading_store_preposition(self) -> None:
        term, eng = agent_rules.planned_search_spec(
            "Pesquisa no mercado livre uma capa de celular para meu Motorola moto Edge 70 fusion",
            {"browser"},
        )
        self.assertFalse(term.lower().startswith("no "))
        self.assertIn("mercado livre", term.lower())
        self.assertEqual(eng, "auto")
        term2, _ = agent_rules.planned_search_spec("pesquisa aí uma capa de celular", {"browser"})
        self.assertFalse(term2.lower().startswith("aí"))

    def test_claims_no_tools_triggers_retry_and_calls_tool(self) -> None:
        self.assertTrue(agent_rules.claims_no_tools("Desculpe, como assistente local sem acesso a ferramentas externas, não posso usar tools."))
        self.assertTrue(agent_rules.claims_no_tools("Não é possível criar designs sem usar ferramentas específicas como mcp_lunacy_components."))
        self.assertFalse(agent_rules.claims_no_tools("Você está no modo offline: use /online para pesquisar."))

        tools = [{"type": "function", "function": {"name": "browser", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["search"]}, "query": {"type": "string"}}}}}]
        reply = Reply()
        out = AgentOutput()
        calls_log = []

        def fake_stream(msgs, num_predict=700):
            calls_log.append(msgs)
            if len(calls_log) == 1:
                yield Chunk(text="Desculpe, não tenho acesso a ferramentas externas para pesquisar.")
                yield Chunk(done=True, tokens=10)
            else:
                yield Chunk(text='<tool_call>{"name":"browser","arguments":{"action":"search","query":"app de chat"}}</tool_call>')
                yield Chunk(done=True, tokens=14)

        ag = Agent()
        with patch("core.llm.stream_chat", side_effect=fake_stream):
            _content, calls = ag._generate_with_tool_guard(
                [{"role": "user", "content": "pesquise um app de chat"}], tools, out, reply, 0.0, 500, None
            )
        self.assertEqual(len(calls_log), 2)
        self.assertEqual(calls, [("browser", {"action": "search", "query": "app de chat"})])
        self.assertEqual(reply.text, "")


class LunacyMcpSkillTests(unittest.TestCase):
    def _make_skill(self, tool_name: str) -> mcp_skill.McpToolSkill:
        server = MagicMock()
        server.name = "Lunacy"
        server.label = "Lunacy"
        server.call.return_value = '{"ok": true}'
        return mcp_skill.McpToolSkill(server, {"name": tool_name, "description": "Lunacy tool", "inputSchema": {"type": "object"}})

    def test_lunacy_read_only_operations_skip_confirmation(self) -> None:
        docs = self._make_skill("documents")
        layers = self._make_skill("layers")
        with (
            patch("skills.policy.chosen", return_value=""),
            patch("skills.guardrails.confirm_user_action", return_value=False) as confirm_mock,
        ):
            self.assertEqual(docs.execute(request={"operation": "list"}), '{"ok": true}')
            self.assertEqual(layers.execute(request={"operation": "selected"}), '{"ok": true}')
            confirm_mock.assert_not_called()

    def test_lunacy_write_operation_requires_confirmation_with_readable_svg_summary(self) -> None:
        layers = self._make_skill("layers")
        svg = '<svg width="390" height="844" xmlns="http://www.w3.org/2000/svg"><rect width="390" height="844"/></svg>'
        with (
            patch("skills.policy.chosen", return_value=""),
            patch("skills.guardrails.confirm_user_action", return_value=False) as confirm_mock,
            patch("skills.guardrails.audit_log"),
        ):
            res = layers.execute(request=json.dumps({"svg": svg}))
        self.assertIn("não autorizou", res)
        confirm_mock.assert_called_once()
        detail = confirm_mock.call_args.args[1]
        self.assertIn("Operação: create_svg", detail)
        self.assertIn("390×844", detail)


class GroqQuotaAndRetryTests(unittest.TestCase):
    def test_groq_preferred_models_and_budget(self) -> None:
        self.assertEqual(cloud.PROVIDERS["groq"].preferred[0], "qwen/qwen3.8-27b")
        self.assertLessEqual(memory.PROVIDER_INPUT_BUDGETS["groq"], 3400)

    def test_parse_compound_go_durations(self) -> None:
        self.assertEqual(cloud._parse_retry_after({"x-ratelimit-reset-requests": "2h9m36s"}), 7776.0)
        self.assertEqual(cloud._parse_retry_after({"x-ratelimit-reset-requests": "57m36s"}), 3456.0)
        self.assertEqual(cloud._parse_retry_after({"x-ratelimit-reset-tokens": "1m12.5s"}), 72.5)
        self.assertEqual(cloud._parse_retry_after({"x-ratelimit-reset-tokens": "500ms"}), 1.0)

    def test_format_pause_is_accurate(self) -> None:
        self.assertEqual(llm._format_pause(15), "15 segundos")
        self.assertEqual(llm._format_pause(120), "2 minutos")
        self.assertEqual(llm._format_pause(60), "1 minuto")

    def test_openai_stream_reports_usage_tokens(self) -> None:
        sse = MagicMock(ok=True, status_code=200)
        sse.iter_lines.return_value = [
            b'data: {"choices":[{"delta":{"content":"ok"}}]}',
            b'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":15}}',
            b"data: [DONE]",
        ]
        sse.__enter__ = lambda self: self
        sse.__exit__ = lambda self, *args: None
        with patch.object(cloud.requests, "post", return_value=sse):
            chunks = list(cloud._openai(cloud.PROVIDERS["groq"], "k", "qwen/qwen3.8-27b", [{"role": "user", "content": "oi"}], 100, 0.2))
        self.assertTrue(chunks[-1].done)
        self.assertEqual(chunks[-1].tokens, 15)
        self.assertEqual(chunks[-1].cached_tokens, 120)


class LocalResultAndKonstelaFocusTests(unittest.TestCase):
    def test_spill_threshold_preserves_local_results_and_caps_groq(self) -> None:
        from memory.scratch_spill import spill_threshold_for, spill_tool_output

        self.assertEqual(spill_threshold_for("local"), 2800)
        self.assertEqual(spill_threshold_for("groq"), 900)
        payload = "resultado útil " * 130  # ~1950 chars
        local_out, local_ref = spill_tool_output("utest_loc", 1, "browser", payload, threshold=spill_threshold_for("local"))
        self.assertIsNone(local_ref)
        self.assertEqual(local_out, payload)

    def test_to_model_messages_guides_latest_tool_response(self) -> None:
        from core.tool_calls import to_model_messages

        msgs = to_model_messages([
            {"role": "user", "content": "pesquise python"},
            {"role": "tool", "content": "1. Python.org - site oficial"},
        ], current_turn_start=0)
        self.assertIn("DADOS ACIMA", msgs[-1]["content"])

        load_msgs = to_model_messages([
            {"role": "user", "content": "oi"},
            {"role": "tool", "content": "Ferramentas carregadas: browser."},
        ], current_turn_start=0)
        self.assertNotIn("DADOS ACIMA", load_msgs[-1]["content"])

    def test_focus_konstela_window_runs_kwin_script_and_cleans_up(self) -> None:
        from skills.konstela import skill as konstela_skill

        created_paths = []

        def fake_run(cmd, **kwargs):
            if any(".loadScript" in part for part in cmd):
                created_paths.append(Path(cmd[-2]))
            return MagicMock(returncode=0, stdout="0\n", stderr="")

        with (
            patch.object(konstela_skill.shutil, "which", side_effect=lambda name: "/usr/bin/qdbus6" if name == "qdbus6" else None),
            patch.object(konstela_skill.subprocess, "run", side_effect=fake_run) as run_mock,
        ):
            self.assertTrue(konstela_skill.focus_konstela_window())
        self.assertEqual(run_mock.call_count, 3)
        self.assertEqual(len(created_paths), 1)
        self.assertFalse(created_paths[0].exists())

    def test_browser_clean_query_and_relevance_filtering(self) -> None:
        from skills.browser.skill import BrowserSkill

        self.assertEqual(
            BrowserSkill._clean_search_query("Kepler, eu quero uma capinha preta da Motorola Edge 70 Fusion."),
            "capinha preta da Motorola Edge 70 Fusion",
        )
        b = BrowserSkill()
        batches = [
            ("Bing", [
                {"title": "Como fazer capa de trabalho ABNT", "snippet": "normas ABNT", "url": "https://www.todamateria.com.br/capa-abnt/"},
                {"title": "Modelos grátis de capa - Canva", "snippet": "capa revista", "url": "https://www.canva.com/capa/"},
            ]),
            ("DuckDuckGo", [
                {"title": "Capa Preta Motorola Edge 70 Fusion", "snippet": "anti impacto silicone", "url": "https://lista.mercadolivre.com.br/capa-edge-70-fusion"},
                {"title": "Capa Silicone Motorola Edge 70 Fusion", "snippet": "Amazon Brasil", "url": "https://www.amazon.com.br/capa-edge-70-fusion"},
            ]),
        ]
        merged = b._merge_mix_results(batches, query="capa preta Motorola Edge 70 Fusion")
        urls = [item["url"] for item in merged]
        self.assertEqual(len(urls), 2)
        self.assertIn("https://lista.mercadolivre.com.br/capa-edge-70-fusion", urls)
        self.assertNotIn("https://www.todamateria.com.br/capa-abnt/", urls)

    def test_format_page_response_prioritizes_controls_over_links(self) -> None:
        from skills.konstela.skill import _format_page_response

        elements = [{"index": i, "kind": "link", "label": f"Breadcrumb {i}", "href": f"https://loja.example/b{i}"} for i in range(1, 20)]
        elements.append({"index": 20, "kind": "input", "label": "Buscar produto"})
        elements.append({"index": 21, "kind": "select", "label": "Ordenar", "options": ["Menor preço"]})
        out = _format_page_response({"url": "https://loja.example", "title": "Loja", "elements": elements, "text": "R$ 49,90"})
        pos_input = out.index("[E20] input: Buscar produto")
        pos_select = out.index("[E21] select: Ordenar")
        pos_link = out.index("[E1] link: Breadcrumb 1")
        self.assertLess(pos_input, pos_link)
        self.assertLess(pos_select, pos_link)
        self.assertNotIn("Breadcrumb 19", out)


class GroqWhisperSttTests(unittest.TestCase):
    def test_groq_whisper_uses_small_as_local_fallback_and_handles_429(self) -> None:
        import numpy as np
        from audio import microphone
        from config import config

        audio = np.zeros(16000, dtype=np.float32)
        with patch.object(config, "WHISPER_MODEL_SIZE", "groq"), patch.object(config, "OFFLINE_MODE", False):
            self.assertEqual(config.local_whisper_model(), "small")

            # Sucesso no Groq: não carrega Whisper local
            ok_resp = MagicMock(ok=True, status_code=200)
            ok_resp.json.return_value = {"text": "Abra o Lunacy e crie um design."}
            with (
                patch.object(microphone, "_groq_stt_paused_until", 0.0),
                patch("core.cloud.key", return_value="gsk_test"),
                patch.object(microphone.requests, "post", return_value=ok_resp),
                patch.object(config.whisper, "get") as local_get,
            ):
                self.assertEqual(microphone.transcribe(audio), "Abra o Lunacy e crie um design.")
                local_get.assert_not_called()

            # Falha HTTP 429 no Groq: cai automaticamente no Whisper local 'small'
            fail_resp = MagicMock(ok=False, status_code=429)
            fake_seg = MagicMock(text="fallback ok")
            fake_model = MagicMock()
            fake_model.transcribe.return_value = ([fake_seg], None)
            with (
                patch.object(microphone, "_groq_stt_paused_until", 0.0),
                patch("core.cloud.key", return_value="gsk_test"),
                patch.object(microphone.requests, "post", return_value=fail_resp),
                patch.object(config, "whisper_needs_download", return_value=False),
                patch.object(config.whisper, "get", return_value=fake_model) as local_get,
                patch.object(microphone, "notice"),
            ):
                self.assertEqual(microphone.transcribe(audio), "fallback ok")
                local_get.assert_called_once()


class ContinuousVoiceStopTests(unittest.TestCase):
    def test_interrupt_stops_continuous_voice_mode(self) -> None:
        from config import config
        from ui.bridge import Bridge

        br = Bridge.__new__(Bridge)
        br._interrupt_lock = __import__("threading").Lock()
        br._busy = False
        br._can_interrupt = False
        br._interrupted_this_turn = False
        br._cancel_listen = False
        br._skip = __import__("threading").Event()
        br._messages = __import__("queue").Queue()
        emitted = []
        br.emit = lambda kind, **kw: emitted.append((kind, kw))
        br._keep_mode = lambda: None
        br.send_state = lambda: emitted.append(("state", {}))

        with patch.object(config, "LISTEN_ENABLED", True), patch.object(config, "SPEAK_ENABLED", True), patch.object(config, "set_mode") as set_mode:
            br._interrupt()
        set_mode.assert_called_once_with("hibrido")
        self.assertTrue(br._cancel_listen)


class KonstelaSplitAndDuplicatesTests(unittest.TestCase):
    def test_split_and_close_duplicates_actions(self) -> None:
        from skills.konstela import skill as konstela_skill

        host = MagicMock()
        host.request.return_value = None
        with patch.object(konstela_skill, "_HOST", host):
            sk = konstela_skill.KonstelaSkill()
            self.assertIn("lado a lado", sk.execute(action="tab", op="split", url="https://example.com", orientation="horizontal"))
            host.request.assert_called_with("split_tabs", op="split", url="https://example.com", orientation="horizontal")
            host.send_action.assert_called_with("tab", op="split", url="https://example.com", orientation="horizontal")
            self.assertIn("bloqueada", sk.execute(action="tab", op="split", url="http://127.0.0.1/admin"))
            self.assertIn("duplicadas", sk.execute(action="tab", op="close_duplicates"))
            host.send_action.assert_called_with("tab", op="close_duplicates")
            self.assertIn("Fechando", sk.execute(action="tab", op="split_close"))
            self.assertIn("Invertendo", sk.execute(action="tab", op="split_swap"))
            # Quando o Konstela confirma a divisão, relata os nomes reais ou erro real
            host.request.return_value = {"ok": True, "orientation": "horizontal", "first": "Google", "second": "YouTube"}
            self.assertEqual(sk.execute(action="tab", op="split"), "Abas lado a lado: 'Google' e 'YouTube'.")
            host.request.return_value = {"error": "Aba não encontrada para dividir."}
            self.assertEqual(sk.execute(action="tab", op="split", index=99), "Aba não encontrada para dividir.")

    def test_split_deterministic_and_no_youtube_hijack(self) -> None:
        from skills.konstela import requests as konstela_requests, skill as konstela_skill

        calls = []
        run = lambda name, **kw: calls.append((name, kw)) or "ok"
        with patch.object(konstela_skill, "_HOST", MagicMock()):
            self.assertEqual(konstela_requests.handle("abre em modo lado a lado", run), "ok")
            self.assertEqual(calls[-1], ("konstela", {"action": "tab", "op": "split", "orientation": "horizontal"}))
            self.assertEqual(konstela_requests.handle("fechar lado a lado", run), "ok")
            self.assertEqual(calls[-1], ("konstela", {"action": "tab", "op": "split_close"}))
            # Não pode sequestrar "coloca o youtube e o google lado a lado" como música no YouTube
            calls.clear()
            self.assertIsNone(konstela_requests.handle("coloca o youtube e o google lado a lado", run))
            self.assertEqual(calls, [])
            # Música explícita continua indo para YouTube
            self.assertEqual(konstela_requests.handle("coloca uma musica rock no youtube", run), "ok")
            self.assertEqual(calls[-1][1]["action"], "play")

    def test_simple_konstela_actions_short_circuit_and_limits(self) -> None:
        from core.agent import Agent, KONSTELA_MAX_TURNS, KONSTELA_INTERACTIVE_MAX_TURNS

        self.assertEqual(KONSTELA_MAX_TURNS, 5)
        self.assertEqual(KONSTELA_INTERACTIVE_MAX_TURNS, 8)
        self.assertTrue(Agent._is_final(
            "abre em modo lado a lado",
            [("konstela", {"action": "tab", "op": "split"})],
            ["Modo lado a lado ativado no Konstela (ação concluída)."],
        ))
        self.assertTrue(Agent._is_final(
            "fecha as abas duplicadas",
            [("konstela", {"action": "tab", "op": "close_duplicates"})],
            ["Fechando abas duplicadas e mantendo a aba atual."],
        ))
        self.assertTrue(Agent._is_final(
            "rola para baixo",
            [("konstela", {"action": "scroll", "direction": "down"})],
            ["Rolando para baixo."],
        ))
        # Listagem, erro, bloqueio e pedidos compostos voltam ao modelo
        self.assertFalse(Agent._is_final(
            "lista as abas",
            [("konstela", {"action": "tab", "op": "list"})],
            ["Abas abertas:\n1. A"],
        ))
        self.assertFalse(Agent._is_final(
            "abre em modo lado a lado",
            [("konstela", {"action": "tab", "op": "split", "url": "http://127.0.0.1"})],
            ["Navegação bloqueada por segurança."],
        ))
        self.assertFalse(Agent._is_final(
            "abre em modo lado a lado e resume a página",
            [("konstela", {"action": "tab", "op": "split"})],
            ["Modo lado a lado ativado no Konstela (ação concluída)."],
        ))

    def test_generate_konstela_respects_tokens_limit(self) -> None:
        from core.agent import Agent
        from core.agent_types import AgentOutput, Reply

        agent = Agent()
        out = AgentOutput()
        reply = Reply()
        with patch.object(agent, "_generate", return_value=("ok", [("konstela", {"action": "tab", "op": "split"})])) as gen:
            agent._generate_konstela([], [], out, reply, 0.0, None, tokens_limit=500)
        self.assertEqual(gen.call_args.args[5], 500)


if __name__ == "__main__":
    unittest.main()
