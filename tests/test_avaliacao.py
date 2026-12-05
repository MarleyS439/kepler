"""Avaliação automática: conferência das respostas, ferramentas simuladas e casos importados das avaliações."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core import evaluation  # noqa: E402
from core.evaluation import Case, check  # noqa: E402


class CheckTest(unittest.TestCase):
    def test_accepts_answer_without_accents_or_case(self):
        case = Case(id="x", pergunta="?", algum=["Camberra", "Canberra"], contem=["capital"])
        self.assertEqual(check(case, "A CAPITAL é Canberra.", []), [])

    def test_reports_each_problem(self):
        case = Case(id="x", pergunta="?", ferramenta="weather", proibidas=["terminal"], contem=["chuva"], nao_contem=["sol"],
                    max_chars=10)
        problems = check(case, "Vai fazer sol o dia todo.", ["terminal"])
        self.assertEqual(len(problems), 5, problems)

    def test_tool_alternatives_and_none(self):
        self.assertEqual(check(Case(id="x", pergunta="?", ferramenta=["news", "browser"]), "ok", ["browser"]), [])
        self.assertTrue(check(Case(id="x", pergunta="?", ferramenta="nenhuma"), "ok", ["browser"]))

    def test_foreign_script_and_empty_answers_fail(self):
        case = Case(id="x", pergunta="?")
        self.assertTrue(check(case, "A resposta é 你好", []))
        self.assertTrue(check(case, "   ", []))

    def test_project_cases_are_valid(self):
        cases = evaluation.load_cases([evaluation.PROJECT_CASES])
        self.assertGreaterEqual(len(cases), 15)
        self.assertEqual(len({c.id for c in cases}), len(cases), "ids repetidos")
        for case in cases:
            self.assertTrue(case.pergunta.strip(), case.id)
            self.assertFalse(case.revisar, case.id)


class FakeToolsTest(unittest.TestCase):
    def test_records_calls_and_fills_the_result(self):
        calls = []
        execute = evaluation._fake_execute(calls)
        self.assertIn("Curitiba", execute("weather", city="Curitiba"))
        self.assertIn("169 GB", execute("terminal", action="status"))
        self.assertEqual(execute("desconhecida"), "Feito.")
        self.assertEqual(calls, ["weather", "terminal", "desconhecida"])


class ImportRatingsTest(unittest.TestCase):
    def test_bad_ratings_become_cases_waiting_for_review(self):
        from core import feedback

        with tempfile.TemporaryDirectory() as folder:
            ratings, cases = Path(folder) / "avaliacoes.jsonl", Path(folder) / "casos.json"
            ratings.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (
                {"id": "a1", "verdict": "ruim", "question": "qual a cotação do dólar?", "reasons": ["errou"], "comment": "valor velho"},
                {"id": "a2", "verdict": "boa", "question": "que horas são?"},
            )) + "\n", encoding="utf-8")
            with patch.object(feedback, "RATINGS_FILE", ratings), patch.object(evaluation, "USER_CASES", cases):
                self.assertEqual(evaluation.import_ratings(), 1)
                self.assertEqual(evaluation.import_ratings(), 0, "não pode duplicar")
                saved = json.loads(cases.read_text(encoding="utf-8"))
                self.assertEqual(saved[0]["pergunta"], "qual a cotação do dólar?")
                self.assertTrue(saved[0]["revisar"])
                self.assertIn("valor velho", saved[0]["comentario"])
                self.assertEqual(evaluation.load_cases([cases]), [], "casos à espera de revisão não contam")


if __name__ == "__main__":
    unittest.main()
