"""Testes unitários do modo Kepler Code: guardrails, aprovações, diffs, undo, busca e CLI."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from config import config  # noqa: E402
from core import antigravity_engine, code_tools  # noqa: E402
from core.agent_types import AgentOutput, Reply  # noqa: E402


class KeplerCodeToolsTests(unittest.TestCase):
    def test_approval_modes_for_writes_and_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "app.py"
            target.write_text("x = 1\n", encoding="utf-8")

            # ask -> pede confirmação dentro do workspace
            st, _, fp = code_tools.check_write_safety("app.py", ws, approval_mode="ask")
            self.assertEqual(st, "confirm")
            self.assertEqual(fp, target.resolve())

            # auto-edit -> aprova automaticamente dentro do workspace
            st, _, _ = code_tools.check_write_safety("app.py", ws, approval_mode="auto-edit")
            self.assertEqual(st, "allow")

            # plan -> bloqueia escrita e comandos mutantes, libera leitura/teste
            st, _, _ = code_tools.check_write_safety("app.py", ws, approval_mode="plan")
            self.assertEqual(st, "block")
            self.assertEqual(code_tools.check_command_safety("git status", approval_mode="plan")[0], "allow")
            self.assertEqual(code_tools.check_command_safety("pytest tests/", approval_mode="plan")[0], "allow")
            self.assertEqual(code_tools.check_command_safety("mkdir nova", approval_mode="plan")[0], "block")

            # Fora do workspace e caminhos privados são SEMPRE bloqueados, mesmo em auto-edit
            self.assertEqual(code_tools.check_write_safety("../fora.py", ws, approval_mode="auto-edit")[0], "block")
            self.assertEqual(code_tools.check_write_safety(".env", ws, approval_mode="auto-edit")[0], "block")
            self.assertEqual(code_tools.check_command_safety("sudo rm -rf /", approval_mode="auto-edit")[0], "block")

    def test_read_file_lines_search_and_undo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            undo_dir = ws / "_undo"
            src = ws / "calc.py"
            src.write_text("def soma(a, b):\n    return a + b\n\ndef mult(a, b):\n    return a * b\n", encoding="utf-8")
            (ws / ".env").write_text("API_KEY=segredo_nunca_expor\n", encoding="utf-8")

            # Leitura com faixa de linhas
            chunk = code_tools.read_file_lines(ws, "calc.py", start_line=4, end_line=5)
            self.assertIn("4: def mult(a, b):", chunk)
            self.assertNotIn("1: def soma", chunk)
            self.assertIn("Bloqueado", code_tools.read_file_lines(ws, ".env"))

            # Busca no código encontra função e ignora .env
            found = code_tools.search_code(ws, "def mult")
            self.assertIn("calc.py:4:", found)
            secret = code_tools.search_code(ws, "segredo_nunca_expor")
            self.assertIn("Nenhuma ocorrência", secret)

            # Diff e undo (edição e criação)
            with (
                patch.object(code_tools, "UNDO_DIR", undo_dir),
                patch.object(code_tools, "CODE_UNDO_LOG", undo_dir / "code_history.json"),
            ):
                original = src.read_text(encoding="utf-8")
                updated = original.replace("a + b", "a + b + 1")
                diff = code_tools.unified_diff_preview("calc.py", original, updated)
                self.assertIn("-    return a + b", diff)
                self.assertIn("+    return a + b + 1", diff)

                code_tools.save_undo_snapshot(src, True, original)
                src.write_text(updated, encoding="utf-8")
                self.assertIn("revertida", code_tools.undo_last_edit(ws))
                self.assertEqual(src.read_text(encoding="utf-8"), original)

                # Arquivo recém-criado é removido no undo
                novo = ws / "novo.py"
                code_tools.save_undo_snapshot(novo, False, "")
                novo.write_text("print('oi')\n", encoding="utf-8")
                self.assertIn("removido", code_tools.undo_last_edit(ws))
                self.assertFalse(novo.exists())

    def test_workspace_summary_detects_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
            (ws / "main.py").write_text("pass\n", encoding="utf-8")
            summary = code_tools.workspace_summary(ws)
            self.assertIn("Python", summary)
            self.assertIn("main.py", summary)

    def test_cli_configure_code_offline_approval_and_engine(self) -> None:
        spec = importlib.util.spec_from_file_location("kepler_main_code_test", Path(__file__).resolve().parent.parent / "main.py")
        kepler_main = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(kepler_main)

        prev = (config.CODE_MODE, config.OFFLINE_MODE, config.CODE_APPROVAL, config.CODE_ENGINE_OVERRIDE)
        try:
            args = SimpleNamespace(
                model=None,
                llamafile=None,
                mode=None,
                offline=True,
                offline_mode=None,
                pergunta=["code", "revise", "o", "projeto"],
                anexar=None,
                wakeword=False,
                bridge=False,
                code=False,
                no_code=False,
                approval="plan",
                engine="kepler",
                workspace=None,
            )
            with patch.object(config, "set_mode"), patch("core.settings.save"):
                kepler_main.configure(args)
            self.assertTrue(config.CODE_MODE)
            self.assertTrue(config.OFFLINE_MODE)
            self.assertEqual(config.CODE_APPROVAL, "plan")
            self.assertEqual(config.CODE_ENGINE_OVERRIDE, "kepler")
            self.assertEqual(args.pergunta, ["revise", "o", "projeto"])
            self.assertFalse(antigravity_engine.should_use())
        finally:
            config.CODE_MODE, config.OFFLINE_MODE, config.CODE_APPROVAL, config.CODE_ENGINE_OVERRIDE = prev

    def test_antigravity_fallback_to_python_returns_false_on_incompatible_local_error(self) -> None:
        fake_proc = SimpleNamespace(
            stdin=type("In", (), {"write": lambda self, s: None, "flush": lambda self: None, "close": lambda self: None})(),
            stdout=['{"type":"error","message":"bad request","fallback_python":true}\n'],
            poll=lambda: None,
        )
        reply = Reply()
        out = AgentOutput()
        with (
            patch.object(antigravity_engine, "venv_python", return_value=Path("/usr/bin/python3")),
            patch.object(antigravity_engine, "_resolve_provider_credentials", return_value=("local", "qwen", "", "http://localhost:11434/v1")),
            patch.object(antigravity_engine._worker_pool, "acquire", return_value=fake_proc),
            patch.object(antigravity_engine._worker_pool, "reset"),
        ):
            handled = antigravity_engine.run_turn("oi", out, reply)
        self.assertFalse(handled)
        self.assertFalse(reply.error)

    def test_code_cache_classifies_readonly_and_mutating_terminal_commands(self) -> None:
        from core.code_cache import code_cache

        code_cache.invalidate()
        code_cache.put("terminal", {"action": "exec", "command": "git status"}, "k1", "clean")
        self.assertEqual(
            code_cache.get("terminal", {"action": "exec", "command": "git status"}, "k1"),
            "clean",
        )
        # Comando mutante invalida cache e não é cacheado
        code_cache.put("terminal", {"action": "exec", "command": "touch x.txt"}, "k2", "ok")
        self.assertIsNone(code_cache.get("terminal", {"action": "exec", "command": "touch x.txt"}, "k2"))
        self.assertIsNone(code_cache.get("terminal", {"action": "exec", "command": "git status"}, "k1"))
        # Edição via filesystem também invalida cache
        code_cache.put("filesystem", {"action": "read", "path": "a.py"}, "r1", "x = 1")
        self.assertEqual(code_cache.get("filesystem", {"action": "read", "path": "a.py"}, "r1"), "x = 1")
        code_cache.put("filesystem", {"action": "edit", "path": "a.py"}, "e1", "ok")
        self.assertIsNone(code_cache.get("filesystem", {"action": "read", "path": "a.py"}, "r1"))

    def test_registry_ask_mode_sends_diff_and_respects_denial(self) -> None:
        from skills.registry import registry

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "calc.py"
            target.write_text("return a - b\n", encoding="utf-8")
            prev = (config.CODE_MODE, config.CODE_APPROVAL, config.CODE_WORKSPACE)
            captured: list[str] = []

            def fake_confirm(action: str, detail: str, *, diff_preview: str = "") -> bool:
                captured.append(diff_preview)
                return False

            try:
                config.CODE_MODE = True
                config.CODE_APPROVAL = "ask"
                config.CODE_WORKSPACE = ws
                with patch("skills.registry.confirm_user_action", side_effect=fake_confirm):
                    res = registry.execute(
                        "filesystem",
                        action="edit",
                        path=str(target),
                        old="return a - b",
                        new="return a + b",
                    )
                self.assertIn("não autorizou", res)
                self.assertTrue(captured and "-return a - b" in captured[0] and "+return a + b" in captured[0])
                self.assertEqual(target.read_text(encoding="utf-8"), "return a - b\n")
            finally:
                config.CODE_MODE, config.CODE_APPROVAL, config.CODE_WORKSPACE = prev

    def test_terminal_and_filesystem_skills_respect_code_workspace_and_auto_edit(self) -> None:
        from skills.registry import registry

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            undo_dir = ws / "_undo"
            (ws / "calc.py").write_text("x = 1\n", encoding="utf-8")
            prev = (config.CODE_MODE, config.CODE_APPROVAL, config.CODE_WORKSPACE)
            try:
                config.CODE_MODE = True
                config.CODE_APPROVAL = "auto-edit"
                config.CODE_WORKSPACE = ws

                # Terminal em CODE_MODE executa no workspace ativo e libera comandos de leitura/teste sem prompt
                with patch("skills.terminal.skill.confirm_user_action", side_effect=AssertionError("Não deveria pedir confirmação")):
                    pwd_out = registry.execute("terminal", action="exec", command="pwd")
                self.assertIn(str(ws), pwd_out)

                # FileSystem em CODE_MODE resolve caminho relativo no workspace, não pede dupla confirmação em auto-edit e salva undo
                with (
                    patch.object(code_tools, "UNDO_DIR", undo_dir),
                    patch.object(code_tools, "CODE_UNDO_LOG", undo_dir / "code_history.json"),
                    patch("skills.filesystem.skill.confirm_user_action", side_effect=AssertionError("Não deveria pedir confirmação")),
                ):
                    write_out = registry.execute("filesystem", action="write", path="calc.py", content="x = 2\n")
                    self.assertIn("gravado com sucesso", write_out)
                    self.assertEqual((ws / "calc.py").read_text(encoding="utf-8"), "x = 2\n")
                    self.assertIn("revertida", code_tools.undo_last_edit(ws))
                    self.assertEqual((ws / "calc.py").read_text(encoding="utf-8"), "x = 1\n")
            finally:
                config.CODE_MODE, config.CODE_APPROVAL, config.CODE_WORKSPACE = prev

    def test_switching_to_local_model_from_gemini_updates_brain_and_engine_mid_session(self) -> None:
        from core import cloud
        from ui import commands

        prev = (
            config.CODE_MODE,
            config.BRAIN,
            config.LOCAL_BACKEND,
            config.OLLAMA_MODEL,
            config.CODE_ENGINE_OVERRIDE,
            config.OFFLINE_MODE,
        )
        try:
            config.CODE_MODE = True
            config.OFFLINE_MODE = False
            config.CODE_ENGINE_OVERRIDE = ""
            config.BRAIN = "gemini"
            config.LOCAL_BACKEND = "llamafile"
            self.assertEqual(config.active_engine(), "antigravity")

            with (
                patch.object(config, "get_available_models", return_value=["qwen2.5-coder:3b"]),
                patch("core.settings.save"),
                patch("core.llm.warmup_async"),
                patch("ui.commands._runtime.notice"),
            ):
                handled = commands.handle_command("/model qwen2.5-coder:3b")

            self.assertTrue(handled)
            self.assertEqual(config.BRAIN, "local")
            self.assertEqual(config.LOCAL_BACKEND, "ollama")
            self.assertEqual(config.OLLAMA_MODEL, "qwen2.5-coder:3b")
            self.assertEqual(cloud.answering(), "")
            self.assertEqual(config.active_engine(), "kepler")
        finally:
            (
                config.CODE_MODE,
                config.BRAIN,
                config.LOCAL_BACKEND,
                config.OLLAMA_MODEL,
                config.CODE_ENGINE_OVERRIDE,
                config.OFFLINE_MODE,
            ) = prev

    def test_code_mode_blocks_desktop_skills_and_avoids_tools_for_pure_snippets(self) -> None:
        from core.agent import Agent, _is_code_snippet_only
        from skills.registry import registry

        prev = config.CODE_MODE
        try:
            config.CODE_MODE = True
            # Skills de desktop (como 'image') nunca são executadas nem oferecidas no Kepler Code
            res_img = registry.execute("image", action="generate", prompt="codigo java")
            self.assertIn("Kepler Code", res_img)
            offered = {t["function"]["name"] for t in registry.to_ollama_tools(query="Gera um código java de alguma coisa")}
            self.assertNotIn("image", offered)
            self.assertTrue(offered <= set(config.CODE_SKILLS))

            # Atalhos determinísticos (ex.: 'gera um...' -> image) são ignorados no Kepler Code
            self.assertFalse(Agent._answer_instantly("Gera um código java de alguma coisa", AgentOutput(), Reply()))

            # Pedido puro de snippet não injeta tools; pedido sobre arquivo/projeto/teste injeta
            self.assertTrue(_is_code_snippet_only("Gera um código java de alguma coisa", ""))
            self.assertTrue(_is_code_snippet_only("Quero um código java para calcular media harmonica", ""))
            self.assertFalse(_is_code_snippet_only("Corrija o bug em calc.py e rode unittest", ""))
            self.assertFalse(_is_code_snippet_only("Crie um arquivo Main.java com a média harmônica", ""))
            self.assertFalse(_is_code_snippet_only("Analise este repositório e rode git status", ""))
        finally:
            config.CODE_MODE = prev


if __name__ == "__main__":
    unittest.main()
