"""Correções das avaliações da madrugada de 07/12: academias, "o que tem lá?", fórmulas e "continue"."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "desktop"))


class NearbyTest(unittest.TestCase):
    def test_places_without_perto(self):
        from actions.deterministic_router import handle_deterministic_command
        from skills.registry import registry

        calls = []
        with patch.object(registry, "execute", side_effect=lambda name, **args: calls.append(args) or "ok"):
            for text in ("Academias por perto aqui", "tem academia por aqui?", "academias no Centro de Ferraz de Vasconcelos",
                         "farmácias em Curitiba", "restaurante aqui"):
                calls.clear()
                handle_deterministic_command(text)
                self.assertEqual(calls[0]["action"] if calls else None, "nearby", text)
            self.assertEqual(calls[0]["near"], "")
            for text in ("tem algo aqui", "o que tem no Downloads", "musicas no spotify"):
                calls.clear()
                handle_deterministic_command(text)
                self.assertFalse(any(c.get("action") == "nearby" for c in calls), text)


class InsideTest(unittest.TestCase):
    def test_what_is_there_lists_the_only_subfolder(self):
        from actions.deterministic_router import handle_deterministic_command
        from skills.filesystem.skill import FileSystemSkill

        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "Grupo08").mkdir()
            (Path(folder) / "Grupo08" / "planilha.xlsx").write_bytes(b"x")
            first = FileSystemSkill().execute(action="list", path=folder)
            self.assertIn(folder, first)
            with patch("skills.registry.registry.execute", side_effect=lambda name, **a: FileSystemSkill().execute(**a)):
                self.assertIn("planilha.xlsx", handle_deterministic_command("E o que tem lá?"))
                # Com várias coisas na pasta, "lá" é ambíguo e fica com o modelo
                (Path(folder) / "outra").mkdir()
                FileSystemSkill().execute(action="list", path=folder)
                self.assertIsNone(handle_deterministic_command("E o que tem lá?"))


class LatexTest(unittest.TestCase):
    def test_formulas_become_symbols(self):
        from latex import readable_math

        self.assertEqual(readable_math(r"\( C = \frac{A}{B - 3} \) e \( D = \sqrt{90} \approx 9,49 \)"), "C = A/(B − 3) e D = √90 ≈ 9,49")
        self.assertEqual(readable_math(r"\[ x^2 + y^{10} = r_1^2 \]"), "\nx² + y¹⁰ = r₁²\n")
        self.assertEqual(readable_math(r"\( \left(\frac{1}{a} \cdot d\right) \)"), "(1/a · d)")
        self.assertEqual(readable_math(r"\( \int_{a}^{b} (x^2 - 2x) \, dx \)"), "∫ (de a até b) (x² − 2x) dx")
        self.assertEqual(readable_math(r"\( \int_0^{100} x\,dx \)"), "∫₀¹⁰⁰ x dx")
        for text in ("Custa R$ 10 ou R$ 20.", "texto comum", "use `\\frac` no código"):
            self.assertEqual(readable_math(text), text)

    def test_window_markdown_keeps_code_untouched(self):
        from markdown import safe_markdown

        out = safe_markdown(r"Resultado: \( \sqrt{90} \) e `\frac{a}{b}`")
        self.assertIn("√90", out)
        self.assertIn(r"`\frac{a}{b}`", out)


class ContinueMemoryTest(unittest.TestCase):
    def test_continue_does_not_bring_old_conversations(self):
        from memory import recall

        with tempfile.TemporaryDirectory() as folder:
            store = recall.Recall(Path(folder) / "m.db")
            store.remember_turn("continue", "O Palmeiras está disponível no momento dentro da base de dados atual.")
            store.remember_turn("Palmeiras jogou?", "O Palmeiras venceu o Athletico por 3 a 1 no sábado.")
            self.assertEqual(recall.terms("continue"), [])
            self.assertEqual(store.context_for("continue")[0], "")
            self.assertEqual(store.context_for("Palmeiras?")[0], "")
            self.assertTrue(store.context_for("Palmeiras venceu o Athletico?")[0])
            store.close()
