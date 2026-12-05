"""
Gerar imagens pela internet, de graça: "gere uma imagem de um gato astronauta".

O pedido vira um prompt em inglês (os geradores entendem muito melhor inglês), a imagem é feita na Cloudflare
(FLUX.1 schnell) se ela estiver configurada, ou no Pollinations, e fica salva em ~/Imagens/Kepler.
"""

import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from skills.base import Skill
from skills.image import providers
from skills.image.providers import ProviderError

# O último pedido, para "faz outra" e "agora em aquarela"
_last: Optional[Dict[str, Any]] = None
FOLLOW_UP_SECONDS = 15 * 60

WRITER = (
    "You write prompts for an image generator. Turn the user's request (usually in Portuguese) into one English prompt "
    "of at most 60 words: keep every detail they asked for (subject, style, colors, mood, framing) and add only what "
    "makes the picture clearer, like lighting or composition. Do not add text or letters to the image unless asked. "
    "Reply with the prompt only."
)
CHANGER = (
    "You edit prompts for an image generator. Given the previous English prompt and a change requested in Portuguese, "
    "write the new English prompt of at most 60 words, keeping everything not affected by the change. Reply with the prompt only."
)


class ImageSkill(Skill):
    """Gera imagens a partir de uma descrição."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        return "image"

    @property
    def description(self) -> str:
        return ("Gera uma imagem a partir de uma descrição (desenho, foto, ilustração, papel de parede, logo). "
                "'again' faz outra versão da última; 'change' altera a última (estilo, cores, detalhes).")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["generate", "again", "change"], "description": "Ação."},
                "description": {"type": "string", "description": "O que desenhar, ou a mudança pedida, nas palavras do usuário."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        from config import config

        if config.OFFLINE_MODE:
            return "Para gerar imagens eu preciso da internet, e o modo offline está ligado. Use /online."
        action = str(kwargs.get("action") or "generate")
        description = " ".join(str(kwargs.get("description") or "").split())
        recent = _last if _last and time.monotonic() - _last["at"] < FOLLOW_UP_SECONDS else None
        if action in ("again", "change") and not recent:
            return "Ainda não gerei nenhuma imagem nesta conversa. Diga o que quer, como \"gere uma imagem de um farol na tempestade\"."
        if action == "again":
            request, prompt = recent["request"], recent["prompt"]
        elif action == "change":
            if not description:
                return "Diga o que mudar, como \"agora em aquarela\" ou \"com o céu roxo\"."
            request = f"{recent['request']}, {description}"
            prompt = _write(CHANGER, f"Previous prompt: {recent['prompt']}\nChange: {description}") or f"{recent['prompt']}, {description}"
        else:
            if len(description) < 3:
                return "O que você quer que eu desenhe?"
            request, prompt = description, _write(WRITER, description) or description
        return generate(request, prompt)


def generate(request: str, prompt: str) -> str:
    global _last
    started = time.monotonic()
    try:
        image, provider, note = _make(prompt)
    except ProviderError as exc:
        return f"Erro: não consegui gerar a imagem: {exc}."
    path = _save(image, request)
    _last = {"request": request, "prompt": prompt, "path": path, "at": time.monotonic()}
    _notify(path, request)
    return answer(path, provider, time.monotonic() - started, note)


def _make(prompt: str) -> Tuple[bytes, str, str]:
    """A imagem, quem a fez e um aviso; a Cloudflare primeiro, se configurada. Raises ProviderError."""
    keys = providers.credentials()
    note = ""
    if keys:
        try:
            return providers.cloudflare(prompt, *keys), "Cloudflare (FLUX.1)", ""
        except ProviderError as exc:
            if exc.kind == "blocked":
                raise
            note = f"Usei o Pollinations porque {exc}" + (". Confira com /imagens." if exc.kind == "auth" else ".")
    try:
        return providers.pollinations(prompt), "Pollinations", note
    except ProviderError as exc:
        # Sem conta, o Pollinations faz uma imagem a cada 45 s: espera curta vale mais que um erro
        if exc.kind != "limit" or not 0 < exc.retry <= 45:
            raise
        time.sleep(exc.retry + 1)
        return providers.pollinations(prompt), "Pollinations", note


def answer(path: Path, provider: str, seconds: float, note: str = "") -> str:
    from config import config

    shown = str(path).replace(str(Path.home()), "~", 1)
    text = f"Pronto! Gerei com {provider} em {seconds:.0f} s e salvei em {shown}."
    if note:
        text += f" {note}"
    if provider.startswith("Cloudflare"):
        quota = providers.quota()
        if quota:
            text += f" {providers.describe(quota)}"
    if config.RICH_REPLIES:
        # A janela mostra a imagem no lugar desta linha
        text += f"\n\n![Imagem gerada]({path.as_uri()})"
    return text


def images_dir() -> Path:
    """~/Imagens/Kepler (a pasta de imagens do usuário, no idioma do sistema)."""
    folder = ""
    try:
        folder = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    base = Path(folder) if folder and folder != str(Path.home()) else Path.home() / "Imagens"
    return base / "Kepler"


def _save(image: bytes, request: str) -> Path:
    folder = images_dir()
    folder.mkdir(parents=True, exist_ok=True)
    slug = unicodedata.normalize("NFKD", request).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:40] or "imagem"
    extension = ".png" if image[:4] == b"\x89PNG" else ".webp" if image[8:12] == b"WEBP" else ".jpg"
    path = folder / f"{time.strftime('%Y-%m-%d_%H%M%S')}_{slug}{extension}"
    path.write_bytes(image)
    return path


def _write(system: str, text: str) -> str:
    from core import llm

    try:
        prompt = llm.complete([{"role": "system", "content": system}, {"role": "user", "content": text}], num_predict=120)
    except llm.LLMError:
        return ""
    prompt = prompt.strip().strip("\"'").splitlines()[0].strip() if prompt.strip() else ""
    return prompt if 3 <= len(prompt) <= 600 else ""


def _notify(path: Path, request: str) -> None:
    from core import notifications

    def open_image(action: str) -> None:
        if action == "open":
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    threading.Thread(target=notifications.send, args=("Imagem pronta", request[:120]), daemon=True, name="imagem",
                     kwargs={"icon": str(path), "actions": {"open": "Abrir"}, "on_action": open_image}).start()


def recent() -> bool:
    """Se há uma imagem recente para "faz outra" e "agora em aquarela"."""
    return bool(_last and time.monotonic() - _last["at"] < FOLLOW_UP_SECONDS)

