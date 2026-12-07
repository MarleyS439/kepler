"""Avaliações de 07/12 à tarde: gráficos 3D, polinômios, poliedros e contas (área da esfera, variáveis)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core.evaluation import fold  # noqa: E402
from skills.plot import requests as plot_requests  # noqa: E402
from skills.plot import scene, skill  # noqa: E402
from skills.plot.skill import PlotSkill  # noqa: E402


def run(name, **args):
    return PlotSkill().execute(**args)


def ask(text):
    return plot_requests.handle(text, run)


class SceneTest(unittest.TestCase):
    def test_several_shapes_on_one_line(self):
        # O modelo escreveu assim e a cena falhava com "unknown name 'r'"
        spec = scene.parse("sphere: r=2, cone: r=1, h=2")
        self.assertEqual(spec.objects, ["sphere", "cone"])
        self.assertEqual(scene.parse("esfera: r=1 e cubo: size=2").objects, ["sphere", "cube"])

    def test_polyhedra(self):
        for name, faces in (("tetraedro", 4), ("octahedron", 8), ("icosaedro", 20), ("poliedro", 20), ("pyramid: h=3", 6),
                            ("dodecaedro", 36), ("prisma: n=3", 8), ("piramide: n=6", 10)):
            with self.subTest(name=name):
                self.assertEqual(len(scene.parse(name).surfaces), faces)

    def test_any_object_from_points(self):
        # O mesmo formato do KLLM (solids.py é o mesmo código nos dois)
        self.assertEqual(scene.parse("polyhedron: (0,0,0) (2,0,0) (0,2,0) (0,0,2)").kind, "3d")
        mesh = scene.parse("mesh: (0,0,0) (1,0,0) (1,1,0) (0,1,0) (0.5,0.5,1) | 0 1 4, 1 2 4, 2 3 4, 3 0 4, 0 1 2 3")
        self.assertEqual(len(mesh.surfaces), 6)
        self.assertEqual(scene.parse("line: (0,0,0) (1,2,3)").kind, "3d")
        with self.assertRaisesRegex(scene.PlotError, "no vertex 5"):
            scene.parse("mesh: (0,0,0) (1,0,0) (0,1,0) | 0 1 5")


class ThreeDRequestTest(unittest.TestCase):
    def setUp(self):
        skill.last_function.clear()
        skill.last_shapes.clear()

    def test_generic_3d_draws_a_surface(self):
        self.assertIn("z = sen(x)·cos(y)", ask("Gere um gŕafico 3d"))
        self.assertIn("x² − y²", ask("Monta um grafico polinomial 3d"))

    def test_now_in_3d_uses_the_last_function(self):
        ask("plote x² - 3x + 2")
        self.assertIn("f(x) + f(y)", ask("Faz agora 3d."))

    def test_polyhedron_is_drawn_not_an_image(self):
        self.assertIn("icosaedro", ask("Gera um poliedro"))
        self.assertIn("pirâmide", ask("Gera uma pirâmide"))
        self.assertIsNone(ask("gera uma imagem de um cubo"))


class GeometryTest(unittest.TestCase):
    def setUp(self):
        skill.last_shapes.clear()

    def test_area_of_the_sphere_just_drawn(self):
        ask("Gere uma esfera de raio 2")
        self.assertIn("≈ 50,2655", ask("Calcular a área dessa esfera."))

    def test_measures_in_the_sentence(self):
        self.assertIn("≈ 62,8319", ask("qual o volume de um cilindro de raio 2 e altura 5?"))
        self.assertIn("≈ 54", ask("área do cubo de lado 3"))

    def test_follow_up_without_naming_the_shape(self):
        ask("Gera uma pirâmide")
        self.assertIn("≈ 1,3333", ask("e o volume dela?"))  # base quadrada de lado √2 (raio 1) e altura 2
        self.assertIn("≈ 4", ask("volume da pirâmide de lado 2 e altura 3"))

    def test_not_geometry(self):
        for text in ("quero ver a área de trabalho", "qual o volume do som?", "volume 50%"):
            self.assertIsNone(ask(text), text)


class AlgebraTest(unittest.TestCase):
    def test_variables_from_the_rating(self):
        from actions.algebra import solve

        answer = solve(fold("Se a=3, b- 10, c = a / (b - 3) e d = sqrt(90), então quanto é (a + b + c)/(1/a . d)?"))
        self.assertIn("b = 10", answer)
        self.assertIn("≈ 4,2465", answer)

    def test_functions_and_simple_sums(self):
        from actions.algebra import solve

        self.assertIn("≈ 29,8038", solve(fold("quanto é raiz de 90 vezes pi?")))
        self.assertIsNone(solve(fold("quanto é 2 + 2")))  # fica com a calculadora
        self.assertIsNone(solve(fold("se chover amanhã, quanto é o ingresso?")))

    def test_deterministic_router_answers(self):
        from actions.deterministic_router import handle_deterministic_command

        self.assertIn("≈ 19", handle_deterministic_command("sendo x = 2 e y = 5, quanto vale x^2 + 3y?"))

    def test_calculate_tool_for_the_model(self):
        self.assertIn("≈ 50,2655", PlotSkill().execute(action="calculate", expression="4*pi*2^2"))
        self.assertIn("≈ 4,2465", PlotSkill().execute(action="calculate", expression="a=3; b=10; c=a/(b-3); d=sqrt(90); (a+b+c)/(1/a*d)"))


class PretendTest(unittest.TestCase):
    def test_chart_claimed_without_the_tool(self):
        from core.agent import pretends_tool_use

        self.assertTrue(pretends_tool_use("Executando o plot da função polinomial em 3D:"))
        self.assertTrue(pretends_tool_use("Este é o gráfico interativo que você solicitou."))
        self.assertFalse(pretends_tool_use("O gráfico de x² é uma parábola."))


if __name__ == "__main__":
    unittest.main()
