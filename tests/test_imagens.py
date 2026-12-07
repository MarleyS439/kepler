"""Gerar imagens: frases, provedores (Cloudflare com reserva no Pollinations), segredos e o Markdown da janela."""

import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
for folder in (SRC_DIR, SRC_DIR / "desktop"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from skills.image import providers, requests, skill  # noqa: E402
from skills.image.providers import ProviderError  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 20


def _response(status=200, json_data=None, content=b"", content_type="application/json", text=""):
    response = MagicMock(status_code=status, ok=200 <= status < 300, content=content, text=text)
    response.headers = {"content-type": content_type}
    response.json.return_value = json_data if json_data is not None else {}
    if json_data is None and content_type != "application/json":
        response.json.side_effect = ValueError
    return response


class RequestsTest(unittest.TestCase):
    def route(self, text, recent=False):
        calls = []
        with patch.object(skill, "recent", return_value=recent):
            requests.handle(text, lambda name, **args: calls.append(args) or "ok")
        return calls[0] if calls else None

    def test_generate(self):
        self.assertEqual(self.route("gere uma imagem de um gato astronauta"),
                         {"action": "generate", "description": "imagem de um gato astronauta"})
        self.assertEqual(self.route("Kepler, desenhe uma paisagem ao pôr do sol")["description"], "uma paisagem ao pôr do sol")
        # Em 3D é uma cena do gráfico, montada pelo modelo; "imagem 3D" continua sendo imagem
        self.assertIsNone(self.route("desenhe uma cadeira em 3d"))
        self.assertEqual(self.route("gere uma imagem 3d de um robô")["action"], "generate")
        self.assertEqual(self.route("me faz um wallpaper de uma cidade cyberpunk")["description"], "wallpaper de uma cidade cyberpunk")
        for phrase in ("gere um relatório de vendas", "crie uma tarefa para amanhã", "faz uma imagem", "desenhe"):
            self.assertIsNone(self.route(phrase), phrase)

    def test_follow_ups_only_after_an_image(self):
        self.assertEqual(self.route("faz outra", recent=True), {"action": "again"})
        self.assertIsNone(self.route("faz outra"))
        self.assertEqual(self.route("agora em estilo aquarela", recent=True), {"action": "change", "description": "estilo aquarela"})
        self.assertEqual(self.route("mude o céu para roxo", recent=True)["description"], "mude o céu para roxo")
        self.assertIsNone(self.route("mude o volume para 50", recent=True))


class ProvidersTest(unittest.TestCase):
    def setUp(self):
        # O uso do dia vai para uma pasta temporária, nunca para a do usuário
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(providers, "USAGE_FILE", Path(folder.name) / "uso.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cloudflare_image(self):
        body = {"success": True, "result": {"image": base64.b64encode(JPEG).decode(), "usage": {"neurons": 172.8}}}
        with patch.object(providers.requests, "post", return_value=_response(json_data=body)) as post:
            self.assertEqual(providers.cloudflare("a cat", "a" * 32, "token"), JPEG)
        self.assertEqual(post.call_args.kwargs["headers"], {"Authorization": "Bearer token"})
        self.assertAlmostEqual(providers._load_usage()["neurons"], 172.8)

    def test_quota_adds_up_and_prefers_the_account_total(self):
        providers.record(172.8)
        providers.record(172.8)
        with patch.object(providers, "credentials", return_value=("a" * 32, "t")):
            with patch.object(providers, "account_usage", return_value=None):
                local = providers.quota()
            with patch.object(providers, "account_usage", return_value=1000.0):
                remote = providers.quota()
            with patch.object(providers, "account_usage", return_value=100.0):
                lagging = providers.quota()
        self.assertEqual((round(local.used, 1), local.source, local.left), (345.6, "kepler", 55))
        self.assertIn("Conta só o que o Kepler gerou", providers.describe(local))
        self.assertEqual((remote.used, remote.source), (1000.0, "conta"))
        self.assertEqual(lagging.source, "kepler", "as análises atrasadas não escondem as imagens recentes")
        self.assertIn("346 de 10.000 neurons (3%), dá umas 55 imagens até", providers.describe(local))

    def test_usage_resets_each_day_and_fills_when_exhausted(self):
        providers.record(500)
        with patch.object(providers, "_today", return_value="2999-01-01"):
            self.assertEqual(providers._load_usage(), {})
        providers.mark_exhausted()
        self.assertEqual(providers._load_usage()["neurons"], providers.DAILY_NEURONS)

    def test_account_usage_without_permission(self):
        denied = _response(json_data={"data": None, "errors": [{"message": "not authorized for that account"}]})
        with patch.object(providers, "_remote", None), patch.object(providers.requests, "post", return_value=denied):
            self.assertIsNone(providers.account_usage("a" * 32, "t"))
        allowed = _response(json_data={"data": {"viewer": {"accounts": [{"aiInferenceAdaptiveGroups": [
            {"sum": {"totalNeurons": 400.5}}, {"sum": {"totalNeurons": 100}}]}]}}})
        with patch.object(providers, "_remote", None), patch.object(providers.requests, "post", return_value=allowed):
            self.assertEqual(providers.account_usage("a" * 32, "t"), 500.5)

    def test_cloudflare_errors(self):
        cases = [(_response(401), "auth"), (_response(429), "limit"),
                 (_response(400, {"errors": [{"message": "You have used up your daily free allocation of 10,000 neurons"}]}), "limit"),
                 (_response(500, {"errors": [{"message": "boom"}]}), "other")]
        for response, kind in cases:
            with patch.object(providers.requests, "post", return_value=response), self.assertRaises(ProviderError) as caught:
                providers.cloudflare("a cat", "a" * 32, "token")
            self.assertEqual(caught.exception.kind, kind)

    def test_pollinations_limit_says_when_to_retry(self):
        limited = _response(402, text='{"error":{"code":"FREE_LIMIT","message":"Free limit reached. Retry after 20s"}}')
        with patch.object(providers.requests, "get", return_value=limited), self.assertRaises(ProviderError) as caught:
            providers.pollinations("a cat")
        self.assertEqual((caught.exception.kind, caught.exception.retry), ("limit", 20.0))

    def test_falls_back_to_pollinations(self):
        with patch.object(providers, "credentials", return_value=("a" * 32, "t")), \
                patch.object(providers, "cloudflare", side_effect=ProviderError("a cota gratuita do dia na Cloudflare acabou", "limit")), \
                patch.object(providers, "pollinations", return_value=JPEG):
            image, provider, note = skill._make("a cat")
        self.assertEqual((image, provider), (JPEG, "Pollinations"))
        self.assertIn("cota", note)

    def test_waits_once_for_the_free_limit(self):
        attempts = [ProviderError("espere", "limit", 3.0), JPEG]

        def pollinations(prompt):
            result = attempts.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        with patch.object(providers, "credentials", return_value=None), patch.object(providers, "pollinations", side_effect=pollinations), \
                patch.object(skill.time, "sleep") as sleep:
            self.assertEqual(skill._make("a cat")[0], JPEG)
        sleep.assert_called_once_with(4.0)

    def test_credentials_live_in_kwallet(self):
        stored = {}
        with patch.object(providers.wallet, "write", side_effect=stored.__setitem__), \
                patch.object(providers.wallet, "read", side_effect=stored.get), \
                patch.object(providers.wallet, "remove", side_effect=lambda key: stored.pop(key, None) is not None), \
                patch.object(providers, "_cached", None), \
                patch.dict("os.environ", {"CLOUDFLARE_ACCOUNT_ID": "", "CLOUDFLARE_API_TOKEN": ""}):
            providers.save_credentials("a" * 32, "segredo")
            self.assertEqual(list(stored), ["cloudflare"])
            providers._cached = None
            self.assertEqual(providers.credentials(), ("a" * 32, "segredo"))
            self.assertTrue(providers.forget_credentials())
            self.assertIsNone(providers.credentials())

    def test_wallet_value_goes_through_stdin(self):
        from core import wallet

        with patch.object(wallet.shutil, "which", return_value="/usr/bin/kwallet-query"), \
                patch.object(wallet, "_wallet", return_value="kdewallet"), \
                patch.object(wallet.subprocess, "run", return_value=MagicMock(returncode=0)) as run:
            wallet.write("cloudflare", "segredo")
        self.assertNotIn("segredo", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["input"], "segredo")

    def test_verify_rejects_a_bad_account_without_calling(self):
        with patch.object(providers.requests, "get") as get:
            self.assertIn("32", providers.verify("minha-conta", "t"))
        get.assert_not_called()


class SkillTest(unittest.TestCase):
    def setUp(self):
        skill._last = None

    def test_generate_saves_and_remembers(self):
        from config import config

        with tempfile.TemporaryDirectory() as folder, patch.object(skill, "images_dir", return_value=Path(folder) / "Kepler"), \
                patch.object(skill, "_write", return_value="a lighthouse in a storm"), patch.object(skill, "_notify"), \
                patch.object(skill, "_make", return_value=(JPEG, "Pollinations", "")), patch.object(config, "OFFLINE_MODE", False), \
                patch.object(config, "RICH_REPLIES", True):
            answer = skill.ImageSkill().execute(action="generate", description="um farol na tempestade")
            saved = list((Path(folder) / "Kepler").iterdir())
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0].name.endswith("_um-farol-na-tempestade.jpg"))
        self.assertIn("![Imagem gerada](file://", answer)
        self.assertEqual(skill._last["prompt"], "a lighthouse in a storm")
        self.assertTrue(skill.recent())

    def test_follow_up_without_image_and_offline(self):
        from config import config

        with patch.object(config, "OFFLINE_MODE", False):
            self.assertIn("Ainda não gerei", skill.ImageSkill().execute(action="again"))
        with patch.object(config, "OFFLINE_MODE", True):
            self.assertIn("offline", skill.ImageSkill().execute(action="generate", description="um gato"))


class SecretsAndWindowTest(unittest.TestCase):
    def test_token_is_masked(self):
        from ui.render import mask_secrets

        self.assertEqual(mask_secrets("/imagens cloudflare abc123 tok-SECRETO"), "/imagens cloudflare abc123 ••••••")
        self.assertEqual(mask_secrets("gere uma imagem de um gato"), "gere uma imagem de um gato")

    def test_only_kepler_images_survive_markdown(self):
        from markdown import safe_markdown

        kept = "![Imagem gerada](file:///home/u/Imagens/Kepler/2026-12-05_164250_farol.jpg)"
        self.assertIn(kept, safe_markdown(f"Pronto!\n\n{kept}"))
        unsafe = safe_markdown("![x](https://site.com/rastreio.png) ![y](file:///etc/segredo.png)")
        self.assertNotIn("![", unsafe)


if __name__ == "__main__":
    unittest.main()
