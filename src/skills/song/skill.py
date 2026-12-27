"""
Reconhecer música: "que música é essa?".

Primeiro o que o próprio computador sabe: um player tocando informa a música pelo MPRIS, sem internet. Fora
disso, o Kepler ouve uns 10 segundos (do computador e do microfone) e reconhece pelo SongRec, de graça.
"""

import os
import subprocess
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional

from skills.base import Skill
from skills.song import listen
from skills.song.listen import Song, SongError

# Nos navegadores o título é o do vídeo, não o da música: vale mais ouvir
_BROWSERS = ("firefox", "chromium", "chrome", "brave", "edge", "vivaldi", "opera", "konstela", "plasma-browser-integration", "kdeconnect")
INSTALL = "Para reconhecer músicas eu preciso do SongRec, que é gratuito. Instale com: sudo pacman -S songrec"


class SongSkill(Skill):
    """Reconhece a música que está tocando."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        return "song"

    @property
    def description(self) -> str:
        return "Reconhece a música que está tocando no computador ou no ambiente (TV, rádio, celular) e diz o nome e o artista."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["recognize"], "description": "Ação."}},
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        from config import config

        if config.OFFLINE_MODE:
            playing = now_playing()
            if playing:
                return playing
            return "Para reconhecer uma música fora de um player eu preciso da internet, e o modo offline está ligado. Use /online."
        if not listen.available():
            playing = now_playing()
            if playing:
                return playing
            return INSTALL
        try:
            song = hear()
        except SongError as exc:
            playing = now_playing()
            if playing:
                return f"{playing} (Não consegui ouvir pelo reconhecimento de áudio: {exc})"
            return f"Erro: {exc}"
        if isinstance(song, str):
            playing = now_playing()
            if playing:
                return f"{song}\nPelos metadados do player: {playing}"
            return song
        _notify(song)
        return answer(song)


def hear() -> "Song | str":
    """Ouve e reconhece; sem sucesso, ouve mais um trecho e tenta com os dois juntos. Retorna a música, ou o que dizer."""
    earlier: Dict[str, bytes] = {}
    for _round in range(2):
        heard = [item for item in listen.record() if item[2] >= listen.SILENCE]
        if not heard and not earlier:
            return ("Não ouvi nenhuma música. Aumente o volume ou aproxime o som do microfone e peça de novo; "
                    f"eu ouço por uns {listen.SECONDS:g} segundos.")
        for source, audio, _level in heard:
            song = listen.recognize(earlier.get(source, b"") + audio, source)
            if song:
                return song
            earlier[source] = earlier.get(source, b"") + audio
    return "Ouvi algo, mas não reconheci a música. Tente num trecho com a melodia ou o refrão, sem conversa por cima."


def answer(song: Song) -> str:
    from config import config

    extra = ", ".join(part for part in (song.album and f"do álbum {song.album}", song.year) if part)
    text = f"É \"{song.title}\", de {song.artist}" + (f" ({extra})" if extra else "") + "."
    if config.RICH_REPLIES:
        text += f"\n\n[Ouvir no YouTube]({_youtube(song)}) · [Abrir no Spotify]({_spotify(song)})"
    return text


def now_playing() -> Optional[str]:
    """Música de um player tocando agora (menos navegadores), pelo MPRIS; None se não houver."""
    from skills.media.skill import MediaSkill

    media = MediaSkill()
    try:
        players = media._players()
    except Exception:
        return None
    for player in players:
        label = player.lower()
        if any(browser in label for browser in _BROWSERS) or media._property(player, "PlaybackStatus") != "Playing":
            continue
        metadata = media._property(player, "Metadata") or {}
        title = (metadata.get("xesam:title") or {}).get("data")
        artists = [a for a in (metadata.get("xesam:artist") or {}).get("data") or [] if a]
        if title:
            credit = f", de {', '.join(artists)}" if artists else ""
            return f"Está tocando no {media._label(player)}: \"{title}\"{credit}."
    return None


def _youtube(song: Song) -> str:
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(song.query)


def _spotify(song: Song) -> str:
    return "https://open.spotify.com/search/" + urllib.parse.quote(song.query)


def _notify(song: Song) -> None:
    """Notificação com a capa e botões para ouvir. A capa fica na pasta temporária da sessão."""
    threading.Thread(target=_send_notification, args=(song,), daemon=True, name="musica").start()


def _send_notification(song: Song) -> None:
    from core import notifications

    icon = _cover(song.cover) or "audio-x-generic"
    links = {"youtube": _youtube(song), "spotify": _spotify(song)}

    def open_link(action: str) -> None:
        if action in links:
            subprocess.Popen(["xdg-open", links[action]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    notifications.send(song.title, song.artist, icon=icon, category="x-kepler.music",
                       actions={"youtube": "YouTube", "spotify": "Spotify"}, on_action=open_link)


def _cover(url: str) -> str:
    if not url.startswith("https://"):
        return ""
    import requests

    from skills.guardrails import is_safe_url
    from skills.safe_proxy import proxy_url

    # A URL da capa vem de um serviço externo: valida contra IP privado/metadata e busca pelo proxy seguro
    ok, validated = is_safe_url(url, allow_local=False)
    if not ok:
        return ""
    url = validated

    path = listen._runtime_dir() / "kepler-capa.jpg"
    try:
        response = requests.get(url, timeout=5, proxies={"http": proxy_url(), "https": proxy_url()})
        if not response.ok or len(response.content) > 2_000_000:
            return ""
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(response.content)
    except (requests.exceptions.RequestException, OSError):
        return ""
    return str(Path(path))
