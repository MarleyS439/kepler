"""
Kepler Eyes: o que a câmera está vendo, ao vivo, e uma descrição ou leitura sob demanda.

- look: o que o detector confirmou, na hora e sem modelo de linguagem.
- describe: um quadro vai para o modelo visual (moondream), que é descarregado em seguida; a resposta é traduzida.
- read: OCR (Tesseract) num quadro da câmera.
"""

import os
from typing import Any, Callable, Dict

from eyes.manager import EyesError, eyes
from skills.base import Skill

OFF = "Os olhos estão desligados. Diga \"ligue os olhos\" ou use /eyes on."
# Quanto o modelo visual fica na memória depois de descrever: pedidos seguidos levam ~12 s em vez de ~38 s.
# Depois disso ele libera a RAM (cerca de 1,3 GB) sozinho.
VISUAL_KEEP = os.getenv("KEPLER_EYES_VLM_KEEP", "2m")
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
        return "Diz o que a câmera está vendo agora, descreve a cena ou lê um texto mostrado à câmera. Liga e desliga os olhos."

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["look", "describe", "read", "start", "stop"], "description": "Ação."},
            },
            "required": ["action"],
        }

    def available(self) -> bool:
        # Desligados, os olhos não ocupam espaço na lista de ferramentas do modelo
        return eyes.on

    @property
    def unavailable_reason(self) -> str:
        return eyes.summary().get("error") or OFF

    def execute(self, **kwargs: Any) -> str:
        actions: Dict[str, Callable[[], str]] = {
            "look": look, "describe": describe, "read": read, "start": start, "stop": stop,
        }
        action = actions.get(str(kwargs.get("action") or ""))
        if not action:
            return "Erro: ação dos olhos não reconhecida."
        try:
            return action()
        except EyesError as exc:
            return f"Erro: {exc}"


def start() -> str:
    from config import config

    if eyes.on:
        return "Os olhos já estão ligados."
    eyes.start(offline=config.OFFLINE_MODE)
    return (f"Olhos ligados. Pergunte \"o que você está vendo?\". Eles desligam sozinhos depois de "
            f"{_minutes()} minutos sem uso, e nada é gravado.")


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


def describe() -> str:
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
    english = _ask_visual_model(model, image)
    if not english:
        return "Erro: o modelo visual não respondeu. Tente de novo."
    return _to_portuguese(english)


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
        "messages": [{"role": "user", "content": "Describe what you see in two short sentences.", "images": [image]}],
        "options": {"num_thread": config.NUM_THREAD, "num_predict": 120},
    }
    try:
        # A primeira vez inclui carregar o modelo do disco
        response = requests.post(config.OLLAMA_URL, json=payload, timeout=180)
        return response.json().get("message", {}).get("content", "").strip() if response.ok else ""
    except (requests.exceptions.RequestException, ValueError):
        return ""


def _to_portuguese(text: str) -> str:
    from core import llm

    try:
        translated = llm.complete([
            {"role": "system", "content": "Você traduz descrições de imagens para o português do Brasil. Responda só com a tradução."},
            {"role": "user", "content": text},
        ], num_predict=200)
    except llm.LLMError:
        translated = ""
    return translated or f"(em inglês) {text}"


def _minutes() -> str:
    from eyes import manager

    return f"{manager.IDLE_MINUTES:g}"
