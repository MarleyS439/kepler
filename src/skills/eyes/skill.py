"""
Kepler Eyes: o que a câmera está vendo, ao vivo, e uma descrição ou leitura sob demanda.

- look: o que o detector confirmou, na hora e sem modelo de linguagem.
- identify: o que a pessoa mostra ou segura. Primeiro o reconhecimento aberto (CLIP, centenas de nomes, menos de
  1 s); se ele não tiver certeza, o modelo visual, que demora mais. O detector só conhece 80 tipos de objeto.
- describe: um quadro vai para o modelo visual (moondream); a resposta é traduzida.
- read: OCR (Tesseract) num quadro da câmera.
"""

import os
import re
import threading
import time
from typing import Any, Callable, Dict

from eyes.manager import EyesError, eyes
from skills.base import Skill

OFF = "Os olhos estão desligados. Diga \"ligue os olhos\" ou use /eyes on."
# Quanto o modelo visual fica na memória depois de descrever: pedidos seguidos levam ~12 s em vez de ~38 s.
# Depois disso ele libera a RAM (cerca de 1,3 GB) sozinho.
VISUAL_KEEP = os.getenv("KEPLER_EYES_VLM_KEEP", "2m")
# O moondream responde só "urn" a perguntas que pedem resposta curta; descrevendo a imagem, ele acerta.
# Por isso a pergunta é sempre a mesma, e o que se quer saber sai da descrição, na tradução.
VISUAL_PROMPT = "Describe this image."
DESCRIBE_TASK = ("Traduza para o português do Brasil esta descrição de uma imagem da webcam, em no máximo duas frases. "
                 "Não comente a qualidade, as cores ou o estilo da foto.")
NAME_TASK = ("Translate the name of an everyday object from English to Brazilian Portuguese. "
             "Reply with only the Portuguese name, with an indefinite article (um/uma).")
# "holding up a spiral notebook in front of", "shows a smartphone to the camera"
_HELD = re.compile(
    r"\b(?:holding|holds|held|showing|shows|presenting|presents|displaying|displays)(?: up)? (?:an? |the |his |her |their |some )?"
    r"(?P<thing>[a-z][a-z -]{1,40}?)(?= (?:in|to|towards|toward|close|near|up|with|while|and|that|which|on|at|from|over|above)\b|[,.;]|$)"
)
_NOT_THINGS = {"camera", "hand", "hands", "head", "arm", "arms", "face", "breath", "it", "something"}


def held_object(description: str) -> str:
    """O objeto que a descrição diz que a pessoa segura ou mostra, em inglês; vazio se não houver."""
    for match in _HELD.finditer(description.lower()):
        thing = match["thing"].strip()
        if thing.split()[-1] not in _NOT_THINGS:
            return thing
    return ""


NOTHING = ("Não reconheço nenhum objeto agora. Conheço 80 tipos, como pessoas, celulares, copos, livros e teclados. "
           "Para uma descrição completa, diga \"descreva o que você vê\".")


class EyesSkill(Skill):
    """Olhos do assistente pela webcam."""

    direct_actions = frozenset({"*"})

    @property
    def name(self) -> str:
        return "eyes"

    @property
    def description(self) -> str:
        return ("Olhos pela webcam: 'look' diz o que está à vista, 'identify' diz o que o usuário mostra ou segura, "
                "'describe' descreve a cena, 'read' lê um texto mostrado à câmera. Liga e desliga a câmera.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["look", "identify", "describe", "read", "start", "stop"], "description": "Ação."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        name = str(kwargs.get("action") or "")
        action = ACTIONS.get(name)
        if not action:
            return "Erro: ação dos olhos não reconhecida."
        try:
            if name == "start":
                return start(str(kwargs.get("then") or ""))
            if name in SEEING and not eyes.on:
                # Desligados, pergunta se pode ligar em vez de só recusar; o "sim" vem em requests
                from skills.eyes.requests import offer

                return offer(name)
            return action()
        except EyesError as exc:
            return f"Erro: {exc}"


def start(then: str = "") -> str:
    """Liga os olhos. Com 'then', espera a câmera e já faz o que foi pedido antes do "sim"."""
    from config import config

    if not eyes.on:
        eyes.start(offline=config.OFFLINE_MODE)
    elif not then:
        return "Os olhos já estão ligados."
    if then in SEEING:
        _wait_ready(needs_sight=then == "look")
        return f"Liguei os olhos. {ACTIONS[then]()}"
    return (f"Olhos ligados. Pergunte \"o que você está vendo?\". Eles desligam sozinhos depois de "
            f"{_minutes()} minutos sem uso, e nada é gravado.")


def _wait_ready(needs_sight: bool, limit: float = 6.0) -> None:
    """Espera a câmera abrir e, para dizer o que vê, as primeiras análises confirmarem algo."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        state = eyes.summary()
        if not state["on"] or state.get("paused") or (state["ready"] and (not needs_sight or state["sentence"])):
            return
        time.sleep(0.2)


def stop() -> str:
    if not eyes.on:
        return "Os olhos já estão desligados."
    eyes.stop()
    return "Olhos desligados. A câmera foi solta."


def look() -> str:
    state = eyes.summary()
    if not state["on"]:
        return state.get("error") or OFF
    eyes.touch()
    if state.get("paused"):
        return f"Os olhos estão pausados porque {state['paused']}. Eles voltam sozinhos em seguida."
    if state.get("error"):
        return state["error"]
    if not state.get("ready"):
        return "Ainda estou abrindo a câmera. Pergunte de novo em um instante."
    if not state.get("sentence"):
        return NOTHING
    return f"Estou vendo {state['sentence']}."


_download_lock = threading.Lock()
_downloading = False


def _quick_identify() -> str:
    """O nome pelo reconhecimento aberto; vazio se ele não estiver pronto ou não tiver certeza."""
    from eyes import open_vocab

    if not open_vocab.model_ready():
        _download_in_background()
        return ""
    found = eyes.identify()
    name = found.get("name") or ""
    if not name:
        return ""
    others = [other for other in found.get("others") or [] if other != name]
    maybe = f", ou talvez {others[0]}" if others else ""
    return f"Parece {name}{maybe}."


def _download_in_background() -> None:
    """Baixa o modelo do reconhecimento aberto (352 MB, uma vez só) sem fazer a pessoa esperar."""
    global _downloading
    from config import config

    with _download_lock:
        if _downloading or config.OFFLINE_MODE:
            return
        _downloading = True

    def run() -> None:
        global _downloading
        from eyes import open_vocab

        try:
            open_vocab.download()
        except RuntimeError:
            pass
        finally:
            _downloading = False

    threading.Thread(target=run, daemon=True, name="baixa-clip").start()


def identify() -> str:
    quick = _quick_identify()
    if quick:
        return quick
    english = _look_closely()
    if english.startswith(("Erro", "Para descrever")):
        return english
    thing = held_object(english)
    if not thing:
        return f"Não vi você mostrando nenhum objeto. {_to_portuguese(english, DESCRIBE_TASK)}"
    from eyes.names import portuguese

    name = portuguese(thing) or _translate_name(thing)
    return f"Parece {name[0].lower()}{name[1:]}."


def describe() -> str:
    english = _look_closely()
    if english.startswith(("Erro", "Para descrever")):
        return english
    return _to_portuguese(english, DESCRIBE_TASK)


def _look_closely() -> str:
    """Descrição em inglês do quadro atual, pelo modelo visual; ou a mensagem de erro."""
    from skills.vision.skill import VisionSkill

    vision = VisionSkill()
    model = vision._find_available_vlm()
    if not model:
        return "Para descrever a cena eu preciso de um modelo visual. Instale com: ollama pull moondream"
    path = eyes.snapshot()
    try:
        image = vision._prepare_image_base64(path, max_dim=640)
    finally:
        path.unlink(missing_ok=True)
    if not image:
        return "Erro: não consegui preparar a imagem da câmera."
    return _ask_visual_model(model, image) or "Erro: o modelo visual não respondeu. Tente de novo."


def read() -> str:
    from skills.vision.skill import VisionSkill

    path = eyes.snapshot()
    try:
        text = VisionSkill()._run_ocr(path).strip()
    finally:
        path.unlink(missing_ok=True)
    if text.startswith(("Erro", "Aviso do OCR")):
        return text
    if len(text) < 3:
        return "Não consegui ler nenhum texto. Aproxime o papel da câmera, deixe-o bem iluminado e parado."
    return f"Li isto:\n{text[:1500]}"


def _ask_visual_model(model: str, image: str) -> str:
    """O moondream descreve bem em inglês e mal em português; a tradução vem depois. Fica na memória por VISUAL_KEEP."""
    import requests

    from config import config

    payload = {
        "model": model, "stream": False, "keep_alive": VISUAL_KEEP,
        "messages": [{"role": "user", "content": VISUAL_PROMPT, "images": [image]}],
        "options": {"num_thread": config.NUM_THREAD, "num_predict": 110, "temperature": 0},
    }
    try:
        # A primeira vez inclui carregar o modelo do disco
        response = requests.post(config.OLLAMA_URL, json=payload, timeout=180)
        return response.json().get("message", {}).get("content", "").strip() if response.ok else ""
    except (requests.exceptions.RequestException, ValueError):
        return ""


def _to_portuguese(text: str, task: str) -> str:
    from core import llm

    try:
        translated = llm.complete([
            {"role": "system", "content": f"{task} Responda só com o resultado."},
            {"role": "user", "content": text},
        ], num_predict=160)
    except llm.LLMError:
        translated = ""
    return translated or f"(em inglês) {text}"


ACTIONS: Dict[str, Callable[[], str]] = {"look": look, "identify": identify, "describe": describe, "read": read, "stop": stop,
                                         "start": start}
SEEING = frozenset({"look", "identify", "describe", "read"})


def _translate_name(thing: str) -> str:
    """Objeto fora do dicionário: o modelo traduz, com o contexto de alguém mostrando-o à câmera."""
    from core import llm

    try:
        name = llm.complete([{"role": "system", "content": NAME_TASK},
                             {"role": "user", "content": f"A person is holding up {thing} to the webcam. Object: {thing}"}], num_predict=30)
    except llm.LLMError:
        name = ""
    name = name.strip(" .\"'").splitlines()[0] if name.strip() else ""
    # A tradução do modelo pode errar; o nome em inglês do modelo visual vai junto
    return f"{name} ({thing})" if name and len(name.split()) <= 6 and name.lower() != thing else thing


def _minutes() -> str:
    from eyes import manager

    return f"{manager.IDLE_MINUTES:g}"
