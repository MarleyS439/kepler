"""Modelo visual que só fala inglês (moondream) e modelo da nuvem que saiu do ar."""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import cloud  # noqa: E402
from skills.vision import skill as vision  # noqa: E402


class LanguageTest(unittest.TestCase):
    def test_detects_english(self):
        self.assertTrue(vision.looks_english("The image shows a man sitting at a desk with a computer and a lamp."))
        self.assertFalse(vision.looks_english("A imagem mostra um homem sentado em uma mesa com um computador."))
        self.assertFalse(vision.looks_english("RTX 5060"))

    def test_moondream_gets_english_and_answers_in_portuguese(self):
        sent = {}

        def post(url, json, timeout):
            sent.update(json)
            return MagicMock(status_code=200, json=lambda: {"message": {"content": "The image shows a red car on the street."}})

        translations = {vision.TO_ENGLISH: "What color is the car?", vision.TO_PORTUGUESE: "A imagem mostra um carro vermelho na rua."}
        with patch.object(vision.VisionSkill, "_find_available_vlm", return_value="moondream:latest"), \
                patch.object(vision.VisionSkill, "_prepare_image_base64", return_value="aGk="), \
                patch("requests.post", side_effect=post), \
                patch.object(vision, "translate", side_effect=lambda text, task: translations[task]):
            result = vision.VisionSkill()._run_vlm(Path("/tmp/carro.jpg"), "qual a cor do carro?", "")
        self.assertEqual(sent["messages"][0]["content"], "What color is the car?")
        self.assertIn("carro vermelho", result)


class ModelGoneTest(unittest.TestCase):
    def setUp(self):
        cloud._gone.clear()

    def test_switches_to_the_suggested_model_and_retries(self):
        calls = []

        def fake(name, messages, num_predict, temperature, **_kwargs):
            calls.append(cloud.model(name))
            if len(calls) == 1:
                raise cloud.ModelGone("saiu do ar", "gemini-3.5-flash-lite")
            yield cloud.Chunk(text="ok")
            yield cloud.Chunk(done=True)

        models = {"gemini": "gemini-2.5-flash"}
        with patch.object(cloud, "_stream", side_effect=fake), patch.object(cloud, "model", side_effect=lambda n: models[n]), \
                patch.object(cloud, "set_model", side_effect=lambda n, m: models.__setitem__(n, m)), \
                patch.dict(cloud._models, {"gemini": ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"]}), \
                patch("core.llm._fallback_notice"):
            text = "".join(chunk.text for chunk in cloud.stream("gemini", []))
        self.assertEqual(text, "ok")
        self.assertEqual(calls, ["gemini-2.5-flash", "gemini-3.5-flash-lite"])
        self.assertNotEqual(cloud.choose_model("gemini", ["gemini-2.5-flash"]), "gemini-2.5-flash")

    def test_reads_the_suggestion_from_the_error(self):
        response = MagicMock(ok=False, status_code=404, reason="Not Found")
        response.json.return_value = {"error": {"message": "This model models/gemini-2.5-flash is no longer available to new "
                                                           "users. Please update your code to use models/gemini-3.5-flash-lite for"}}
        with self.assertRaises(cloud.ModelGone) as caught:
            cloud._raise_for(response, cloud.PROVIDERS["gemini"])
        self.assertEqual(caught.exception.suggested, "gemini-3.5-flash-lite")


if __name__ == "__main__":
    unittest.main()
