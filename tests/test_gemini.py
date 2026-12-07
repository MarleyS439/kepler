"""API do Gemini: erros com a causa certa, troca de modelo e a chave lida do lugar certo."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from skills.gemini import skill as gemini  # noqa: E402


def response(status, body):
    answer = MagicMock(status_code=status)
    answer.json.return_value = body
    return answer


OK = response(200, {"candidates": [{"content": {"parts": [{"text": "Resposta."}]}}]})


class GeminiApiTest(unittest.TestCase):
    def ask(self, *answers, env=None, cloud_model=None):
        from core import cloud

        # Por padrão, o cérebro na nuvem usa o primeiro nome de reserva: a lista fica só com os de reserva
        with patch.dict(os.environ, env or {}, clear=False), \
             patch.object(cloud, "model", return_value=cloud_model or gemini.GeminiSkill.API_MODELS[0]), \
             patch.object(gemini.requests, "post", side_effect=list(answers)) as post:
            text = gemini.GeminiSkill()._query_gemini_api("pergunta", "chave")
        return text, [call.args[0].split("/models/")[1].split(":")[0] for call in post.call_args_list]

    def test_tries_the_next_model_when_one_is_gone(self):
        text, models = self.ask(response(404, {"error": {"message": "not found"}}), OK)
        self.assertTrue(text.endswith("Resposta."))
        self.assertEqual(models, gemini.GeminiSkill.API_MODELS[:2])

    def test_bad_key_and_quota_stop_right_away(self):
        text, models = self.ask(response(403, {"error": {"message": "API key not valid"}}))
        self.assertIn("API key not valid", text)
        self.assertEqual(len(models), 1)
        text, _ = self.ask(response(429, {"error": {"message": "quota"}}))
        self.assertIn("cota", text)

    def test_reports_the_real_cause(self):
        down = requests.exceptions.ConnectionError("sem rede")
        text, _ = self.ask(down, down)
        self.assertIn("conexão", text)
        text, _ = self.ask(response(500, {"error": {"message": "interno"}}), response(500, {"error": {"message": "interno"}}))
        self.assertIn("HTTP 500", text)
        text, _ = self.ask(response(200, {"candidates": [{"finishReason": "SAFETY", "content": {}}]}),
                           response(200, {"promptFeedback": {"blockReason": "OTHER"}}))
        self.assertIn("OTHER", text)

    def test_cloud_brain_model_comes_before_the_fallbacks(self):
        """O modelo escolhido para o cérebro na nuvem se atualiza sozinho; os nomes fixos são só reserva."""
        _, models = self.ask(OK, cloud_model="gemini-3.5-flash-lite")
        self.assertEqual(models, ["gemini-3.5-flash-lite"])

    def test_a_late_404_does_not_hide_a_timeout(self):
        """Na avaliação: a 1ª tentativa estourou o tempo e a 2ª deu 404; o erro mostrado era só o do 404."""
        slow = requests.exceptions.ReadTimeout("demorou")
        text, _ = self.ask(slow, response(404, {"error": {"message": "not found"}}))
        self.assertIn("ReadTimeout", text)
        self.assertNotIn("não está disponível", text)

    def test_chosen_model_goes_first(self):
        _, models = self.ask(OK, env={"GEMINI_MODEL": "gemini-3-flash"})
        self.assertEqual(models, ["gemini-3-flash"])

    def test_key_comes_from_the_project_env_not_the_current_folder(self):
        skill = gemini.GeminiSkill()
        with tempfile.TemporaryDirectory() as project, tempfile.TemporaryDirectory() as elsewhere:
            Path(elsewhere, ".env").write_text("GEMINI_API_KEY=chave-de-outro-projeto\n")
            Path(project, ".env").write_text("GEMINI_API_KEY=chave-certa\n")
            here = os.getcwd()
            os.chdir(elsewhere)
            try:
                # cloud.key leria a chave do ambiente ou do KWallet; aqui zeramos essa origem para testar
                # só a precedência do .env do projeto sobre o da pasta atual.
                with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("core.cloud.key", return_value=""), \
                     patch.object(gemini, "PROJECT_DIR", Path(project)), \
                     patch.object(gemini.GeminiSkill, "KEY_FILE", Path(project, "nao-existe.key")):
                    self.assertEqual(skill._get_api_key(), "chave-certa")
            finally:
                os.chdir(here)


if __name__ == "__main__":
    unittest.main()
