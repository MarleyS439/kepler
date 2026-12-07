"""Habilidade de gráficos: funções de x com segurança, derivada, integral, valores e os pedidos diretos."""

import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


class ExpressionTest(unittest.TestCase):
    def test_written_like_people_write(self):
        from skills.plot.expr import compile_function, pretty

        cases = {"x² - 2x": ("x**2-2*x", 0.0), "f(x) = 2sen(x)": ("2*sin(x)", 2 * math.sin(2)), "sen x": ("sin(x)", math.sin(2)),
                 "3x^3 - 2,5x": ("3*x**3-2.5*x", 19.0), "√(x+2)": ("sqrt(x+2)", 2.0), "x(x-1)(x+2)": ("x*(x-1)*(x+2)", 8.0),
                 "ln x": ("log(x)", math.log(2)), "e^-x": ("e**-x", math.exp(-2)), "y = 2x + 1": ("2*x+1", 5.0)}
        for text, (source, value) in cases.items():
            normalized, function = compile_function(text)
            self.assertEqual(normalized, source, text)
            self.assertAlmostEqual(function(2), value, msg=text)
        self.assertEqual(pretty("3*x**3-2.5*x"), "3x³ − 2,5x")

    def test_only_math_is_accepted(self):
        from skills.plot.expr import ExprError, compile_function

        for text in ("__import__('os')", "import os", "open(x)", "x.real", "lambda: 1", "[x]", "x if x else 1", "sin(x, 2)"):
            with self.assertRaises(ExprError, msg=text):
                compile_function(text)
        # Potência gigante estoura na hora, sem travar
        self.assertIsNone(compile_function("9^9^9")[1](1))

    def test_domain_holes_and_asymptotes(self):
        from skills.plot.expr import compile_function, sample

        _, log = compile_function("ln(x)")
        self.assertIsNone(log(-1))
        _, tan = compile_function("tan(x)")
        points = sample(tan, -3, 3)
        self.assertEqual(sum(y is None for _, y in points), 2)

    def test_calculus(self):
        from skills.plot.expr import compile_function, derivative, integral

        _, f = compile_function("x^2 - 2x")
        self.assertAlmostEqual(integral(f, 0, 100), 1_000_000 / 3 - 10_000, places=3)
        self.assertAlmostEqual(derivative(f, 10)(3), 4, places=4)


class SkillTest(unittest.TestCase):
    def test_window_gets_an_interactive_card(self):
        from skills.plot.skill import PlotSkill

        sent = []
        with patch("ui.events.active", return_value=True), patch("ui.events.emit", side_effect=lambda kind, **d: sent.append((kind, d))):
            text = PlotSkill().execute(action="function", expression="x^2 - 2x", x_min=0, x_max=10, derivative=True, integral=True)
        self.assertIn("integral de 0 a 10 é ≈ 233,33", text)
        self.assertNotIn("```", text)
        kind, data = sent[0]
        self.assertEqual(kind, "chart")
        self.assertEqual([s["role"] for s in data["chart"]["series"]], ["function", "derivative"])
        self.assertAlmostEqual(data["chart"]["shade"]["value"], 233.333333, places=3)

    def test_terminal_gets_braille_and_bars(self):
        from skills.plot.skill import PlotSkill

        with patch("ui.events.active", return_value=False):
            line = PlotSkill().execute(action="function", expression="sen(x)")
            bars = PlotSkill().execute(action="data", values="1.234,5; 80; 200", labels="jan, fev, mar", title="Gastos")
        self.assertTrue(any(0x2800 < ord(c) <= 0x28FF for c in line))
        self.assertIn("de x = -6,2832 a 6,2832", line)
        self.assertIn("total 1.514,5", bars)
        self.assertIn("jan █", bars)

    def test_problems_are_explained(self):
        from skills.plot.skill import PlotSkill

        with patch("ui.events.active", return_value=False):
            self.assertIn("Não consegui desenhar", PlotSkill().execute(action="function", expression="open(x)"))
            self.assertIn("não tem valores reais", PlotSkill().execute(action="function", expression="sqrt(x)", x_min=-5, x_max=-1))
            self.assertIn("não existe", PlotSkill().execute(action="function", expression="tan(x)", x_min=0, x_max=3, integral=True))


class SceneTest(unittest.TestCase):
    def test_scene_goes_to_the_window_with_meshes(self):
        from skills.plot.skill import PlotSkill
        sent = []
        with patch("ui.events.active", return_value=True), patch("ui.events.emit", side_effect=lambda kind, **d: sent.append((kind, d))):
            reply = PlotSkill().execute(action="scene", scene="esfera: r=2\ncone: r=1, h=2\nhelix: r=1")
        self.assertIn("esfera, cone, hélice", reply)
        chart = sent[0][1]["chart"]
        self.assertEqual((chart["kind"], chart["objects"]), ("scene", ["esfera", "cone", "hélice"]))
        self.assertTrue(chart["surfaces"][0]["fine"] and chart["surfaces"][0]["coarse"])
        self.assertEqual(len(chart["curves"]), 1)
        # Formas sem posição ficam lado a lado
        middles = [sum(p[0] for row in s["fine"] for p in row if p) / sum(1 for row in s["fine"] for p in row if p) for s in chart["surfaces"][:2]]
        self.assertLess(middles[0], middles[1])

    def test_terminal_and_flat_curves(self):
        from skills.plot.skill import PlotSkill
        with patch("ui.events.active", return_value=False):
            sphere = PlotSkill().execute(action="scene", scene="sphere: r=1")
            circle = PlotSkill().execute(action="scene", scene="circle: r=2")
            parabola = PlotSkill().execute(action="scene", scene="y = x^2")
            broken = PlotSkill().execute(action="scene", scene="x = cos(t)")
        self.assertIn("```", sphere)
        self.assertIn("z = 0 a 0", circle)
        self.assertIn("f(x) = x²", parabola)  # só funções de x: o gráfico 2D de sempre
        self.assertIn("Não consegui", broken)

    def test_requests(self):
        from skills.plot.requests import handle
        calls = []
        run = lambda name, **args: calls.append(args) or "ok"
        handle("desenhe uma esfera de raio 2", run)
        handle("mostre um cubo de lado 3 e um cone de raio 1 e altura 2", run)
        handle("plote z = x² - y²", run)
        self.assertEqual([c["scene"] for c in calls], ["sphere: r=2", "cube: size=3\ncone: r=1, h=2", "z = x² - y²"])
        for text in ("mostre a caixa de entrada", "desenhe uma bola de futebol", "desenhe um cubo de gelo",
                     "calcule o volume de um cone de raio 2", "desenhe um gato"):
            calls.clear()
            handle(text, run)
            self.assertFalse(any("scene" in c for c in calls), text)


class RequestsTest(unittest.TestCase):
    def route(self, text):
        from actions.deterministic_router import handle_deterministic_command
        from skills.registry import registry

        calls = []
        with patch.object(registry, "execute", side_effect=lambda name, **args: calls.append((name, args)) or "ok"):
            handle_deterministic_command(text)
        return calls[0] if calls else None

    def test_direct_requests(self):
        self.assertEqual(self.route("plote x² - 2x de 0 a 10"),
                         ("plot", {"action": "function", "expression": "x² - 2x", "x_min": 0.0, "x_max": 10.0}))
        self.assertEqual(self.route("desenhe o gráfico de x^3 - 3x de -2 a 2 com a derivada e a integral")[1],
                         {"action": "function", "expression": "x^3 - 3x", "x_min": -2.0, "x_max": 2.0, "derivative": True, "integral": True})
        self.assertAlmostEqual(self.route("plote sen x de 0 a 2pi")[1]["x_max"], 2 * math.pi)
        self.assertEqual(self.route("Faz um gráfico dos gastos: jan 120, fev 80, mar 200")[1],
                         {"action": "data", "values": "120; 80; 200", "labels": "jan, fev, mar", "title": "Gastos"})

    def test_everything_else_stays_with_the_model_or_images(self):
        for text in ("gráfico de vendas", "como funciona o gráfico de pizza?", "plote", "o que é uma curva de aprendizado",
                     "Como funciona calculo diferencial integral? Consegue gerar um plot aqui?"):
            self.assertIsNone(self.route(text), text)
        self.assertEqual(self.route("desenhe um gato")[0], "image")
