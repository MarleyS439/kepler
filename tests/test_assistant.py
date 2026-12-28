import sys
import time
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from actions.deterministic_router import handle_deterministic_command
from actions.intent_router import RobustIntentRouter, normalize_input
from actions.speech_normalizer import normalize_for_speech
from memory.fast_cache import FastTTLCache
from skills.registry import SkillRegistry


class TestIntentRouter(unittest.TestCase):
    ALL_SKILLS = [
        "weather", "terminal", "application", "filesystem", "memory",
        "document", "knowledge", "vision", "timer", "network",
        "clipboard", "notify", "docker", "ports", "desktop",
        "browser", "gemini",
    ]

    def test_normalize_input(self):
        self.assertEqual(normalize_input("  Olá,   Previsão! "), "ola, previsao!")

    def test_conversational_returns_empty(self):
        self.assertEqual(RobustIntentRouter.filter_skills("oi tudo bem", self.ALL_SKILLS), [])

    def test_weather_online_vs_offline(self):
        online = RobustIntentRouter.filter_skills("Como está o tempo em Curitiba hoje?", self.ALL_SKILLS, is_offline=False)
        self.assertIn("weather", online)
        offline = RobustIntentRouter.filter_skills("Como está o tempo em Curitiba hoje?", self.ALL_SKILLS, is_offline=True)
        self.assertNotIn("weather", offline)
        self.assertNotIn("browser", offline)

    def test_terminal_and_gemini_routing(self):
        ram = RobustIntentRouter.filter_skills("Qual o uso de memória RAM?", self.ALL_SKILLS)
        self.assertIn("terminal", ram)
        gem = RobustIntentRouter.filter_skills("Pergunte ao Gemini sobre o kernel", self.ALL_SKILLS)
        self.assertIn("gemini", gem)

    def test_unknown_query_sends_no_tools(self):
        # Schemas "por via das dúvidas" custavam mais de 20 s de processamento em CPU
        for offline in (False, True):
            self.assertEqual(RobustIntentRouter.filter_skills("xyzzy foobar baz", self.ALL_SKILLS, is_offline=offline), [])


class TestFastTTLCache(unittest.TestCase):
    def test_store_retrieve_and_expire(self):
        cache = FastTTLCache(ttl=0.05)
        cache.set("Qual o IP local?", "Seu IP local é 192.168.0.10.")
        self.assertEqual(cache.get("qual o ip local?"), "Seu IP local é 192.168.0.10.")
        time.sleep(0.06)
        self.assertIsNone(cache.get("qual o ip local?"))

    def test_skips_non_cacheable_and_short(self):
        cache = FastTTLCache(ttl=30.0)
        cache.set("abra o firefox", "Abrindo Firefox agora.")
        self.assertIsNone(cache.get("abra o firefox"))
        cache.set("oi", "ok")
        self.assertIsNone(cache.get("oi"))


class TestSpeechNormalizer(unittest.TestCase):
    def test_strips_markdown_urls_and_celsius(self):
        raw = "## Título\n- **Negrito** com `codigo` em https://example.com/a/b a 25 °C"
        out = normalize_for_speech(raw)
        self.assertNotIn("**", out)
        self.assertNotIn("`", out)
        self.assertNotIn("##", out)
        self.assertIn("no site example.com", out)
        self.assertIn("25 graus célsius", out)


class TestDeterministicRouter(unittest.TestCase):
    def test_time_and_date(self):
        t_resp = handle_deterministic_command("Que horas são?")
        self.assertIsNotNone(t_resp)
        self.assertTrue(t_resp.startswith("Agora são "))
        d_resp = handle_deterministic_command("Qual a data de hoje?")
        self.assertIsNotNone(d_resp)
        self.assertTrue(d_resp.startswith("Hoje é "))

    def test_non_deterministic_returns_none(self):
        self.assertIsNone(handle_deterministic_command("Explique o que é uma árvore binária"))


class TestSkillRegistry(unittest.TestCase):
    def test_defaults_registered(self):
        reg = SkillRegistry()
        for name in ("terminal", "filesystem", "document", "weather", "browser", "gemini", "desktop"):
            self.assertIsNotNone(reg.get(name), f"Skill '{name}' deveria estar registrada")


class TestOptimizations(unittest.TestCase):
    ALL_SKILLS = TestIntentRouter.ALL_SKILLS

    def test_offline_excludes_gemini_from_router(self):
        offline = RobustIntentRouter.filter_skills("Pergunte ao Gemini sobre o kernel", self.ALL_SKILLS, is_offline=True)
        self.assertNotIn("gemini", offline)
        self.assertNotIn("browser", offline)
        self.assertNotIn("weather", offline)

    def test_bm25_fallback_finds_non_core_skills(self):
        res = RobustIntentRouter.filter_skills("quanto espaco livre no ssd?", self.ALL_SKILLS, is_offline=True)
        self.assertIn("terminal", res)

    def test_system_prompt_is_slim_and_stable(self):
        from unittest.mock import patch

        from config import config
        with patch("memory.instructions.load", return_value=""):
            prompt = config.build_system_prompt(is_offline=False)
            self.assertLess(len(prompt), 2800)
            self.assertEqual(prompt, config.build_system_prompt(is_offline=False))
            self.assertIn("OFFLINE", config.build_system_prompt(is_offline=True))

    def test_split_complete_sentences(self):
        from audio.tts import split_complete_sentences
        sents, rem = split_complete_sentences("A versão é 3.14 agora. Tudo certo! E depois")
        self.assertEqual(sents, ["A versão é 3.14 agora.", "Tudo certo!"])
        self.assertEqual(rem, "E depois")

    def test_internet_validation_routes_to_network(self):
        online = RobustIntentRouter.filter_skills("Valida se minha internet está ok.", self.ALL_SKILLS, is_offline=False)
        offline = RobustIntentRouter.filter_skills("Valida se minha internet está ok.", self.ALL_SKILLS, is_offline=True)
        self.assertIn("network", online)
        self.assertIn("network", offline)

    def test_strips_and_extracts_text_tool_calls(self):
        from core.tool_calls import extract_text_tool_calls, strip_tool_calls
        self.assertEqual(strip_tool_calls('<tool_call>\n{"name": "terminal"}\n</tool_call>\nTudo ok.'), "Tudo ok.")
        self.assertEqual(strip_tool_calls('{"name": "terminal", "arguments": {"action": "status"}}'), "")
        extracted = extract_text_tool_calls(
            '<tool_call>{"name": "network", "arguments": {"action": "ping"}}</tool_call>\n'
            '<tool_call>{"name": "terminal", "arguments": {"action": "status"}}</tool_call>'
        )
        self.assertEqual(
            extracted,
            [("network", {"action": "ping"}), ("terminal", {"action": "status"})],
        )

    def test_browser_mix_search_deduplicates_and_ranks_consensus(self):
        from unittest.mock import patch
        from skills.browser.skill import BrowserSkill

        skill = BrowserSkill()
        g_res = [
            {"title": "Resultado Exclusivo Google teste mix", "snippet": "Detalhe A", "url": "https://a.com/x"},
            {"title": "Consenso teste mix", "snippet": "Curto", "url": "https://consenso.com/artigo/"},
        ]
        d_res = [
            {"title": "Consenso DDG teste mix", "snippet": "Snippet mais completo sobre o assunto", "url": "http://www.consenso.com/artigo"},
            {"title": "Resultado DDG teste mix", "snippet": "X" * 250, "url": "https://b.com/y"},
        ]

        with patch.object(skill, "_search_google", return_value=g_res), \
             patch.object(skill, "_search_duckduckgo", return_value=d_res), \
             patch.object(skill, "_search_ddgs", return_value=[]), \
             patch.object(skill, "_search_bing", return_value=[]), \
             patch.object(skill, "_search_brave", return_value=[]), \
             patch.object(skill, "_search_yahoo", return_value=[]), \
             patch.object(skill, "_excerpt", return_value="Trecho da página"):
            out = skill._multi_search("teste mix", engine="all")

        self.assertIn("Google", out)
        self.assertIn("DuckDuckGo", out)
        self.assertIn("Trecho da página", out)
        # Consenso deve subir para 1º lugar e não duplicar
        self.assertTrue(out.index("Consenso") < out.index("Resultado Exclusivo Google"))
        self.assertEqual(len(skill._last_search_results), 3)
        # Snippet longo truncado para economizar tokens
        self.assertIn("...", out)

    def test_terminal_blocks_rm_rf_and_variations(self):
        from skills.terminal.skill import TerminalSkill

        skill = TerminalSkill()
        blocked_cmds = [
            "rm -rf .",
            "rm -rf ./",
            "rm -r .",
            "rm -f .",
            "rm .",
            "rm *",
            "rm ./*",
            "rm -rf /",
            "rm -rf ~",
            "/bin/rm -rf .",
            "find . -delete",
            "python3 -c \"import shutil; shutil.rmtree('.')\"",
        ]
        for cmd in blocked_cmds:
            safe, _ = skill._is_safe_command(cmd)
            self.assertFalse(safe, f"Deveria bloquear comando perigoso: {cmd}")
            res = skill.execute(action="exec", command=cmd)
            self.assertIn("Bloqueio de Segurança", res)

    def test_terminal_requires_authorization_for_destructive_exec(self):
        from unittest.mock import patch
        from skills.terminal.skill import TerminalSkill

        skill = TerminalSkill()
        with patch.object(skill, "_confirm_destructive_command", return_value=False):
            res = skill.execute(action="exec", command="rm arquivo_temporario.txt")
        self.assertIn("Autorização Negada", res)

    def test_typed_text_sanitizes_ansi_and_control_chars(self):
        from actions.interaction import sanitize_typed

        cleaned = sanitize_typed("\x1b[3~\x1b[3~\x0c/clear")
        self.assertEqual(cleaned, "/clear")

    def test_application_docker_desktop_guardrails(self):
        from unittest.mock import patch
        from skills.application.running import RunningApp
        from skills.application.skill import ApplicationsSkill
        from skills.docker.skill import DockerSkill
        from skills.desktop.skill import DesktopSkill

        app_skill = ApplicationsSkill()
        self.assertIn("Bloqueio de Segurança", app_skill.execute(action="close", application="plasmashell"))
        opened = RunningApp("Firefox", "firefox", [])
        with patch("skills.application.skill.confirm_user_action", return_value=False), \
             patch("skills.application.running.find_running", return_value=opened), patch("skills.application.running.close") as close:
            self.assertIn("Autorização Negada", app_skill.execute(action="close", application="firefox"))
            close.assert_not_called()

        docker_skill = DockerSkill()
        with patch("shutil.which", return_value="/usr/bin/docker"), \
             patch("skills.docker.skill.confirm_user_action", return_value=False):
            self.assertIn("Autorização Negada", docker_skill.execute(action="stop", container="api"))

        desktop_skill = DesktopSkill()
        with patch("shutil.which", return_value="/usr/bin/systemctl"), \
             patch("skills.desktop.skill.confirm_user_action", return_value=False):
            self.assertIn("Autorização Negada", desktop_skill.execute(action="suspend"))

    def test_filesystem_read_secrets_blocked_and_overwrite_requires_auth(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from skills.filesystem.skill import FileSystemSkill

        fs = FileSystemSkill()
        self.assertIn("Bloqueio de Segurança", fs.execute(action="read", path="~/.ssh/id_rsa"))
        self.assertIn("Bloqueio de Segurança", fs.execute(action="read", path="/etc/shadow"))

        with tempfile.TemporaryDirectory(dir="/tmp") as tmpdir:
            env_file = Path(tmpdir) / ".env"
            env_file.write_text("SECRET=123", encoding="utf-8")
            self.assertIn("Bloqueio de Segurança", fs.execute(action="read", path=str(env_file)))

            target = Path(tmpdir) / "existente.txt"
            target.write_text("original", encoding="utf-8")
            with patch("skills.filesystem.skill.confirm_user_action", return_value=False):
                res = fs.execute(action="write", path=str(target), content="novo")
            self.assertIn("Autorização Negada", res)
            self.assertEqual(target.read_text(encoding="utf-8"), "original")

    def test_browser_url_guardrails(self):
        from unittest.mock import patch
        from skills.guardrails import is_safe_url
        from skills.browser.skill import BrowserSkill

        self.assertFalse(is_safe_url("file:///etc/passwd", allow_local=False)[0])
        self.assertFalse(is_safe_url("javascript:alert(1)", allow_local=True)[0])
        self.assertFalse(is_safe_url("http://169.254.169.254/latest/meta-data", allow_local=False)[0])
        self.assertFalse(is_safe_url("http://127.0.0.1:11434", allow_local=False)[0])
        with patch("skills.guardrails.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.215.14", 0))]):
            self.assertTrue(is_safe_url("https://example.com", allow_local=False)[0])

        b = BrowserSkill()
        self.assertIn("Bloqueio de Segurança", b.execute(action="visit", url="file:///etc/passwd"))


class TestMarkdownReplies(unittest.TestCase):
    """Respostas em Markdown na janela do KDE, e só nela."""

    def setUp(self):
        from unittest.mock import patch
        from config import config
        self.config = config
        patcher = patch.object(config, "RICH_REPLIES", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        prompt_patcher = patch("memory.instructions.load", return_value="")
        prompt_patcher.start()
        self.addCleanup(prompt_patcher.stop)

    def test_prompt_asks_for_markdown_only_in_the_window(self):
        plain = self.config.build_system_prompt(is_offline=False)
        self.assertNotIn("Markdown", plain)
        self.config.RICH_REPLIES = True
        rich = self.config.build_system_prompt(is_offline=False)
        self.assertIn("Markdown", rich)
        # O começo é o mesmo; muda só o LaTeX: a janela desenha as fórmulas, o terminal e a voz não
        self.assertEqual(rich[:rich.index("REGRAS")], plain[:plain.index("REGRAS")])
        self.assertIn("Nunca use LaTeX", plain)
        self.assertNotIn("Nunca use LaTeX", rich)
        self.assertIn("desenha LaTeX", rich)
        self.assertLess(len(rich), 3600)
        self.assertEqual(rich, self.config.build_system_prompt(is_offline=False))

    def test_gemini_keeps_bold_only_in_the_window(self):
        from unittest.mock import MagicMock, patch
        from skills.gemini.skill import GeminiSkill
        response = MagicMock(status_code=200)
        response.json.return_value = {"candidates": [{"content": {"parts": [{"text": "Use **isto**."}]}}]}
        skill = GeminiSkill()
        with patch("skills.gemini.skill.requests.post", return_value=response) as post:
            self.assertTrue(skill._query_gemini_api("p", "chave").endswith("Use isto."))
            self.assertIn("asteriscos", post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"])
            self.config.RICH_REPLIES = True
            self.assertTrue(skill._query_gemini_api("p", "chave").endswith("Use **isto**."))
            self.assertIn("Markdown", post.call_args.kwargs["json"]["contents"][0]["parts"][0]["text"])

    def test_notification_excerpt_has_no_markup(self):
        sys.path.insert(0, str(SRC_DIR / "desktop"))
        self.addCleanup(sys.path.pop, 0)
        import markdown
        text = "## Passos\n\n- **Rode** `ls`\n- veja o [manual](https://x.y)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```sh\nls\n```\n2*3*4"
        self.assertEqual(markdown.excerpt(text), "Passos Rode ls veja o manual a b 1 2 [código] 2*3*4")


if __name__ == "__main__":
    unittest.main()
