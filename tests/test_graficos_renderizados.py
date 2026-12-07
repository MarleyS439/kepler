"""Pedidos de gráfico com instrução ao modelo para renderizar, e fórmulas em LaTeX desenhadas na janela."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


class ChartRequestTest(unittest.TestCase):
    OFFER = [{"role": "assistant", "content": "Posso gerar um gráfico de uma função hiperbólica, como f(x) = k/x. Quer?"},
             {"role": "user", "content": "..."}]
    OTHER = [{"role": "assistant", "content": "Paris é a capital da França."}, {"role": "user", "content": "..."}]

    def test_requests_from_the_conversations(self):
        from core.agent import chart_request

        for query in ("Preciso que você faça um plot de uma função hyperbólica.", "Plota uma função hiperbolica",
                      "desenhe uma função exponencial", "Então, sobre essa função hyperbólica, eu queria que você "
                      "conseguisse portar isso para que eu consiga visualizar como que é a curva do gráfico dela."):
            self.assertTrue(chart_request(query, self.OTHER), query)
        for query in ("O que é uma função hyperbólica?", "O que é um gráfico de barras?",
                      "Kepler, eu preciso que você gere uma imagem de um polietro de pirâmide."):
            self.assertFalse(chart_request(query, self.OTHER), query)

    def test_short_follow_ups_only_after_a_chart(self):
        from core.agent import chart_request

        for query in ("Faz", "pode sim", "sim", "Não plotou nada aqui.", "cadê o gráfico?"):
            self.assertTrue(chart_request(query, self.OFFER), query)
        for query in ("Faz", "pode sim", "sim"):
            self.assertFalse(chart_request(query, self.OTHER), query)

    def test_plot_code_is_recognized(self):
        from core.agent import has_plot_code

        self.assertTrue(has_plot_code("```python\nimport matplotlib.pyplot as plt\nplt.plot(x, y)\n```"))
        self.assertFalse(has_plot_code("A função f(x) = 1/x tem assíntotas nos eixos."))


class ChartRetryTest(unittest.TestCase):
    """Sem a chamada da ferramenta, a resposta errada não aparece e o modelo ouve por que, uma vez."""

    def _run(self, answers):
        from core import agent as module

        shown, calls_seen = [], []

        class Out(module.AgentOutput):
            def text(self, delta):
                shown.append(delta)

        def fake_generate(messages, tools, out, reply, started, num_predict, brief=None):
            calls_seen.append(messages)
            text, calls = answers[len(calls_seen) - 1]
            reply.text += text
            out.text(text)
            return text, calls

        with patch.object(module.Agent, "_generate", staticmethod(fake_generate)):
            reply = module.Reply()
            result = module.Agent()._generate_chart([{"role": "user", "content": "plote a hiperbólica"}], [{}], Out(), reply, 0.0, None)
        return result, reply, shown, calls_seen

    def test_code_answer_is_discarded_and_retried(self):
        code = "```python\nimport matplotlib.pyplot as plt\nplt.plot(x, [1/i for i in x])\n```"
        call = [("plot", {"action": "function", "expression": "1/x"})]
        (_, calls), reply, shown, seen = self._run([(code, []), ("", call)])
        self.assertEqual(calls, call)
        self.assertNotIn(code, "".join(shown))
        self.assertNotIn("matplotlib", reply.text)
        self.assertIn("código de gráfico não é executado", seen[1][-1]["content"])
        self.assertEqual(seen[1][-1]["role"], "user")

    def test_a_call_on_the_first_try_shows_as_is(self):
        call = [("plot", {"action": "function", "expression": "1/x"})]
        (_, calls), _, _, seen = self._run([("", call)])
        self.assertEqual(calls, call)
        self.assertEqual(len(seen), 1)


@unittest.skipUnless(__import__("importlib").util.find_spec("matplotlib"), "sem matplotlib")
class FormulaImageTest(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "src" / "desktop"))

    def test_formulas_become_transparent_images(self):
        import tempfile

        import mathimage

        with tempfile.TemporaryDirectory() as folder, patch.object(mathimage, "CACHE", Path(folder)):
            marked = mathimage.mark(r"A hipérbole é \( y = \frac{k}{x} \), e custa R$ 10 ou R$ 20. \[ \int_1^e \frac{1}{x}\,dx = 1 \]")
            self.assertNotIn("\\frac", marked)
            self.assertIn("R$ 10 ou R$ 20", marked)
            html = mathimage.to_html(f"<p>{marked}</p>", "#eff0f1")
            images = [line for line in html.split("<img")[1:]]
            self.assertEqual(len(images), 2)
            png = next(Path(folder).glob("*.png")).read_bytes()
            # PNG com canal alfa (cor tipo 6) e o canto transparente: nada de caixa branca no tema escuro
            self.assertEqual(png[25], 6)

    def test_unknown_latex_falls_back_to_symbols(self):
        import mathimage

        marked = mathimage.mark(r"\[ \begin{cases} x & x > 0 \\ -x & x < 0 \end{cases} \]")
        html = mathimage.to_html(marked, "#000000")
        self.assertNotIn("<img", html)
        self.assertNotIn("", html)

    def test_qml_color_with_alpha(self):
        import mathimage

        marked = mathimage.mark(r"\( x^2 \)")
        self.assertIn("<img", mathimage.to_html(marked, "#ffeff0f1"))


if __name__ == "__main__":
    unittest.main()
