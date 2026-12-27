"""Reconhecer música: frases, leitura da resposta do SongRec, rodadas de escuta e o player antes de ouvir."""

import array
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from skills.song import listen, skill  # noqa: E402
from skills.song.listen import Song  # noqa: E402

SHAZAM = {
    "matches": [{"id": "1"}],
    "track": {
        "title": "Garota de Ipanema", "subtitle": "Tom Jobim",
        "images": {"coverart": "https://exemplo.com/capa.jpg"},
        "sections": [{"type": "SONG", "metadata": [{"title": "Album", "text": "The Composer of Desafinado"},
                                                    {"title": "Released", "text": "1963"}]}],
    },
}


class ParseTest(unittest.TestCase):
    def test_reads_title_artist_album_and_year(self):
        song = listen.parse("INFO alguma linha de registro\n" + json.dumps(SHAZAM), "microfone")
        self.assertEqual((song.title, song.artist, song.album, song.year), ("Garota de Ipanema", "Tom Jobim", "The Composer of Desafinado", "1963"))
        self.assertEqual(song.source, "microfone")

    def test_no_match(self):
        self.assertIsNone(listen.parse(json.dumps({"matches": [], "tagid": "x"})))
        self.assertIsNone(listen.parse("erro qualquer"))

    def test_loudness(self):
        self.assertEqual(listen.loudness(b""), 0.0)
        self.assertLess(listen.loudness(array.array("h", [0] * 1000).tobytes()), listen.SILENCE)
        self.assertGreater(listen.loudness(array.array("h", [3000, -3000] * 1000).tobytes()), listen.SILENCE)


class HearTest(unittest.TestCase):
    loud = array.array("h", [4000, -4000] * 100).tobytes()

    def test_tries_the_loudest_source_first(self):
        tried = []
        with patch.object(listen, "record", return_value=[("computador", self.loud, 3000.0), ("microfone", self.loud, 900.0)]), \
                patch.object(listen, "recognize", side_effect=lambda audio, source: tried.append(source) or Song("A", "B", source=source)):
            song = skill.hear()
        self.assertEqual(tried, ["computador"])
        self.assertEqual(song.source, "computador")

    def test_second_round_joins_both_takes(self):
        sizes = []
        with patch.object(listen, "record", return_value=[("microfone", self.loud, 900.0)]), \
                patch.object(listen, "recognize", side_effect=lambda audio, source: sizes.append(len(audio)) or None):
            answer = skill.hear()
        self.assertEqual(sizes, [len(self.loud), 2 * len(self.loud)])
        self.assertIn("não reconheci", answer)

    def test_silence(self):
        with patch.object(listen, "record", return_value=[("microfone", b"\0\0" * 100, 10.0)]), patch.object(listen, "recognize") as asked:
            self.assertIn("Não ouvi nenhuma música", skill.hear())
        asked.assert_not_called()


class SkillTest(unittest.TestCase):
    def test_listens_first_even_when_player_reports_metadata(self):
        from config import config

        with patch.object(config, "OFFLINE_MODE", False), \
                patch.object(listen, "available", return_value=True), \
                patch.object(skill, "now_playing", return_value="Está tocando no Spotify: \"X\", de Y."), \
                patch.object(skill, "hear", return_value=Song("Garota de Ipanema", "Tom Jobim")), \
                patch.object(skill, "_notify"):
            out = skill.SongSkill().execute(action="recognize")
        self.assertIn("Garota de Ipanema", out)
        self.assertIn("Tom Jobim", out)

    def test_falls_back_to_player_metadata_when_unrecognized(self):
        from config import config

        with patch.object(config, "OFFLINE_MODE", False), \
                patch.object(listen, "available", return_value=True), \
                patch.object(skill, "hear", return_value="Ouvi algo, mas não reconheci a música."), \
                patch.object(skill, "now_playing", return_value="Está tocando no Spotify: \"X\", de Y."):
            out = skill.SongSkill().execute(action="recognize")
        self.assertIn("Spotify", out)
        self.assertIn("metadados do player", out)

    def test_offline_and_missing_songrec(self):
        from config import config

        with patch.object(skill, "now_playing", return_value=None):
            with patch.object(config, "OFFLINE_MODE", True):
                self.assertIn("offline", skill.SongSkill().execute(action="recognize"))
            with patch.object(config, "OFFLINE_MODE", False), patch.object(listen, "available", return_value=False):
                self.assertEqual(skill.SongSkill().execute(action="recognize"), skill.INSTALL)

    def test_answer_with_links(self):
        from config import config

        song = Song("Garota de Ipanema", "Tom Jobim", album="Getz/Gilberto", year="1964")
        with patch.object(config, "RICH_REPLIES", False):
            self.assertEqual(skill.answer(song), "É \"Garota de Ipanema\", de Tom Jobim (do álbum Getz/Gilberto, 1964).")
        with patch.object(config, "RICH_REPLIES", True):
            self.assertIn("youtube.com/results?search_query=Tom+Jobim+Garota+de+Ipanema", skill.answer(song))

    def test_browsers_are_skipped(self):
        media = MagicMock()
        media._players.return_value = [
            "org.mpris.MediaPlayer2.firefox.instance1",
            "org.mpris.MediaPlayer2.konstela.instance2",
            "org.mpris.MediaPlayer2.spotify",
        ]
        media._property.side_effect = lambda player, prop: "Playing" if prop == "PlaybackStatus" else {
            "xesam:title": {"data": "Vídeo do YouTube" if ("firefox" in player or "konstela" in player) else "Envolver"},
            "xesam:artist": {"data": ["Anitta"]},
        }
        media._label.return_value = "Spotify"
        with patch("skills.media.skill.MediaSkill", return_value=media):
            self.assertEqual(skill.now_playing(), "Está tocando no Spotify: \"Envolver\", de Anitta.")


class RequestsTest(unittest.TestCase):
    def test_phrases(self):
        from actions.deterministic_router import handle_deterministic_command
        from skills.song import requests

        asked = [
            "que música é essa?",
            "Kepler, que música é essa",
            "qual é o nome dessa música?",
            "reconheça essa música",
            "identifica a música",
            "identifique esse som",
            "o que está tocando?",
            "o que tá tocando agora?",
            "Kepler O que que tá tocando agora",
            "o que é que está tocando no pc",
            "shazam",
            "quem canta essa?",
            "qual música está tocando agora?",
            "que som é esse que está tocando",
        ]
        for phrase in asked:
            self.assertEqual(requests.handle(phrase, lambda name, **args: name), "song", phrase)
        for phrase in ("toca uma música", "pausa a música", "gosto dessa música"):
            self.assertIsNone(requests.handle(phrase, lambda name, **args: name), phrase)
        with patch("actions.deterministic_router._run", side_effect=lambda name, **args: name):
            self.assertEqual(handle_deterministic_command("o que está tocando?"), "song", "escuta antes de recorrer ao player")


if __name__ == "__main__":
    unittest.main()
