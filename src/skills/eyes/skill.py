"""
Kepler Eyes: o que a câmera está vendo, ao vivo, e uma descrição ou leitura sob demanda.

- look: o que o detector confirmou, na hora e sem modelo de linguagem.
- identify: o que a pessoa mostra ou segura. Primeiro os objetos que ela ensinou e o reconhecimento aberto
  (CLIP, centenas de nomes, menos de 1 s); se nada bater, o modelo visual, que demora mais.
- describe / activity: um quadro vai para o modelo visual, que descreve a cena ou diz o que a pessoa faz. Com um
  modelo que fala português (qwen2.5vl), a resposta já vem em português; com o moondream, vem em inglês e é traduzida.
- learn / forget / learned: ensina, esquece e lista objetos que o usuário mostra à câmera (guarda só o vetor).
- read: OCR (Tesseract) num quadro da câmera.
"""

import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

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
# Prompts em português, usados direto quando o modelo visual fala português (qwen2.5vl); sem tradução depois.
SCENE_PT = ("Descreva em no máximo duas frases, em português do Brasil, o que aparece nesta imagem de webcam. "
            "Não comente a qualidade, as cores ou o estilo da foto.")
ACTIVITY_PT = ("Em uma frase curta, em português do Brasil, diga o que a pessoa nesta imagem de webcam está fazendo. "
               "Se não houver nenhuma pessoa, diga só o que aparece.")
ACTIVITY_EN = "In one short sentence, say what the person in this webcam image is doing."
ACTIVITY_TASK = ("Traduza para o português do Brasil, em uma frase curta, esta descrição do que a pessoa está fazendo. "
                 "Não comente a qualidade, as cores ou o estilo da foto.")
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
        return ("Olhos pela webcam: 'look' diz que objetos estão à vista; 'identify' diz o que o usuário mostra ou segura; "
                "'describe' descreve a cena; 'activity' diz o que a pessoa está fazendo; 'read' lê um texto mostrado à "
                "câmera; 'ask' responde a pergunta em 'question' sobre o que a câmera mostra (aparência, roupa, cor do "
                "cabelo, gesto); 'photo' tira uma foto e salva em Imagens; 'portrait' descreve o usuário e gera uma "
                "imagem de como o Kepler o vê; 'learn' guarda o objeto mostrado com o nome em 'label' para reconhecê-lo depois; 'forget' "
                "esquece um objeto ensinado (nome em 'label', ou 'tudo'); 'learned' lista os objetos ensinados. Liga e desliga a câmera.")

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string",
                           "enum": ["look", "identify", "describe", "activity", "ask", "photo", "portrait", "read", "learn", "forget",
                                    "learned", "start", "stop"],
                           "description": "Ação."},
                "label": {"type": "string", "description": "Nome do objeto, para 'learn' e 'forget' (ex.: 'minha caneca')."},
                "question": {"type": "string", "description": "Em 'ask', a pergunta do usuário, como ele fez."},
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        name = str(kwargs.get("action") or "")
        if name not in ACTIONS and name not in ("learn", "forget"):
            return "Erro: ação dos olhos não reconhecida."
        try:
            question = str(kwargs.get("question") or "")
            if name == "start":
                return start(str(kwargs.get("then") or ""), question)
            if name == "learn":
                return learn(str(kwargs.get("label") or ""))
            if name == "forget":
                return forget(str(kwargs.get("label") or ""))
            if name in SEEING and not eyes.on:
                # Desligados, pergunta se pode ligar em vez de só recusar; o "sim" vem em requests
                from skills.eyes.requests import offer

                return offer(name, question)
            return ask(question) if name == "ask" else ACTIONS[name]()
        except EyesError as exc:
            return f"Erro: {exc}"


def start(then: str = "", question: str = "") -> str:
    """Liga os olhos. Com 'then', espera a câmera e já faz o que foi pedido antes do "sim". Ligado
    por comando ou pela interface (sem 'then'), atende sozinho um pedido que ficou à espera do "sim"."""
    from config import config

    already_on = eyes.on
    if not already_on:
        eyes.start(offline=config.OFFLINE_MODE)
    if not then:
        # Ligado por outro caminho: se um pedido esperava o "sim", atende agora em vez de só avisar
        from skills.eyes.requests import take_pending

        pending = take_pending()
        if pending:
            then, question = pending
    if not then:
        return "Os olhos já estão ligados." if already_on else (
            f"Olhos ligados. Pergunte \"o que você está vendo?\". Eles desligam sozinhos depois de "
            f"{_minutes()} minutos sem uso, e nada é gravado.")
    if then in SEEING:
        _wait_ready(needs_sight=then == "look")
        return f"Liguei os olhos. {ask(question) if then == 'ask' else ACTIONS[then]()}"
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


def _recognize() -> Optional[Dict[str, Any]]:
    """O que o reconhecimento aberto vê agora (name, others, embedding). None se o modelo ainda não foi baixado."""
    from eyes import open_vocab

    if not open_vocab.model_ready():
        _download_in_background()
        return None
    return eyes.identify()


def _format_quick(reply: Dict[str, Any]) -> str:
    """A frase 'Parece ...' a partir do reconhecimento aberto; vazia se ele não teve certeza."""
    name = reply.get("name") or ""
    if not name:
        return ""
    others = [other for other in reply.get("others") or [] if other != name]
    maybe = f", ou talvez {others[0]}" if others else ""
    return f"Parece {name}{maybe}."


def _taught_name(embedding: Any) -> str:
    """O rótulo de um objeto que o usuário ensinou, se o vetor bater; vazio caso contrário."""
    from eyes import open_vocab

    match = open_vocab.Taught().match(embedding)
    return match[0] if match else ""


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
    reply = _recognize()
    if reply is not None:
        # Um objeto que o usuário ensinou tem prioridade: é específico dele, ao contrário dos nomes genéricos
        taught = _taught_name(reply.get("embedding"))
        if taught:
            return f"Parece {taught}."
        quick = _format_quick(reply)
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
    """Descreve a cena da câmera."""
    return _scene(SCENE_PT, VISUAL_PROMPT, DESCRIBE_TASK)


def activity() -> str:
    """Diz o que a pessoa diante da câmera está fazendo (a partir de um único quadro)."""
    return _scene(ACTIVITY_PT, ACTIVITY_EN, ACTIVITY_TASK)


APPEARANCE = "Descreva a aparência da pessoa: cabelo, rosto, roupa, o que ela está fazendo e o que aparece ao fundo."
ASK_TASK = ("Traduza para o português do Brasil, em no máximo duas frases, esta resposta sobre uma imagem da webcam. "
            "Não comente a qualidade, as cores ou o estilo da foto.")


def ask(question: str) -> str:
    """Responde uma pergunta exata sobre o quadro atual ("qual a cor do meu cabelo?", "estou de óculos?")."""
    question = " ".join(question.split()) or "O que aparece nesta imagem?"
    pt_prompt = (f"Olhe esta imagem de webcam e responda em português do Brasil, em no máximo duas frases: {question} "
                 "Quem pergunta é a pessoa que aparece na imagem; fale com ela por \"você\". Se a resposta não estiver "
                 "visível, diga isso. Não comente a qualidade da foto.")
    # O moondream só entende inglês: a pergunta vai traduzida, e a resposta volta para o português
    en_question = _to_portuguese(question, "Translate this question to English. Reply with only the translation.")
    en_prompt = f"Look at this webcam image and answer briefly: {en_question or question}"
    return _scene(pt_prompt, en_prompt, ASK_TASK)


def _pictures() -> Path:
    """A pasta de imagens do usuário (xdg-user-dir), com a subpasta do Kepler."""
    import subprocess

    try:
        found = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        found = ""
    base = Path(found) if found and Path(found) != Path.home() else Path.home() / "Imagens"
    return base / "Kepler"


def photo() -> str:
    """Tira uma foto pela câmera, porque o usuário pediu, e salva na pasta de imagens (só ele pode ler)."""
    import shutil
    from datetime import datetime

    path = eyes.snapshot()
    folder = _pictures()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"foto-{datetime.now():%Y-%m-%d-%H%M%S}.jpg"
    shutil.move(str(path), target)
    target.chmod(0o600)
    return f"Tirei a foto e salvei em {target}"


def portrait() -> str:
    """Descreve a pessoa diante da câmera e gera uma imagem de como o Kepler a vê."""
    from skills.registry import registry

    seen = ask(APPEARANCE)
    if seen.startswith(("Erro", "Para descrever")):
        return seen
    image = registry.execute("image", action="generate", description=f"Retrato de uma pessoa, a partir desta descrição: {seen}")
    return f"Vejo você assim: {seen}\n\n{image}"


def _scene(pt_prompt: str, en_prompt: str, en_task: str) -> str:
    """
    Pede ao modelo visual uma descrição em português do quadro atual.

    Com um modelo que fala português (qwen2.5vl), pergunta direto em PT e devolve a resposta; com o moondream
    (só inglês), pergunta em inglês e traduz. Devolve a mensagem de erro, se houver.
    """
    from skills.vision.skill import ENGLISH_ONLY_MODELS, VisionSkill

    vision = VisionSkill()
    model = vision._find_available_vlm()
    if not model:
        return "Para descrever a cena eu preciso de um modelo visual. Instale com: ollama pull qwen2.5vl:3b"
    path = eyes.snapshot()
    try:
        image = vision._prepare_image_base64(path, max_dim=640)
    finally:
        path.unlink(missing_ok=True)
    if not image:
        return "Erro: não consegui preparar a imagem da câmera."
    english_only = model.lower().startswith(ENGLISH_ONLY_MODELS)
    answer = _ask_visual_model(model, image, en_prompt if english_only else pt_prompt)
    if not answer:
        return "Erro: o modelo visual não respondeu. Tente de novo."
    return _to_portuguese(answer, en_task) if english_only else answer


def _look_closely() -> str:
    """Descrição em inglês do quadro atual, pelo modelo visual; ou a mensagem de erro. (Usada para identificar objetos.)"""
    from skills.vision.skill import VisionSkill

    vision = VisionSkill()
    model = vision._find_available_vlm()
    if not model:
        return "Para descrever a cena eu preciso de um modelo visual. Instale com: ollama pull qwen2.5vl:3b"
    path = eyes.snapshot()
    try:
        image = vision._prepare_image_base64(path, max_dim=640)
    finally:
        path.unlink(missing_ok=True)
    if not image:
        return "Erro: não consegui preparar a imagem da câmera."
    # Sempre em inglês: é da descrição em inglês que held_object extrai o objeto segurado
    return _ask_visual_model(model, image, VISUAL_PROMPT) or "Erro: o modelo visual não respondeu. Tente de novo."


READ_PT = ("Transcreva exatamente o texto visível nesta imagem de webcam, linha por linha, sem traduzir nem comentar. "
           "Se não houver texto legível, responda só: SEM TEXTO")
READ_EN = "Transcribe exactly the text visible in this image, line by line. If there is no readable text, reply only: NO TEXT"


def read() -> str:
    """
    Lê o texto mostrado à câmera. O OCR é rápido, mas falha com a imagem de uma webcam (pouca resolução, papel
    torto, reflexo); quando ele não acha nada, o modelo visual tenta ler.
    """
    from skills.vision.skill import ENGLISH_ONLY_MODELS, VisionSkill

    vision = VisionSkill()
    path = eyes.snapshot()
    try:
        text = vision._run_ocr(path).strip()
        if len(text) < 3 or text.startswith(("Erro", "Aviso do OCR")):
            model = vision._find_available_vlm()
            image = vision._prepare_image_base64(path, max_dim=1024) if model else ""
            if model and image:
                english_only = model.lower().startswith(ENGLISH_ONLY_MODELS)
                seen = _ask_visual_model(model, image, READ_EN if english_only else READ_PT).strip()
                if seen and not re.fullmatch(r"\W*(?:sem texto|no text)\W*", seen, re.IGNORECASE):
                    text = seen
    finally:
        path.unlink(missing_ok=True)
    if text.startswith(("Erro", "Aviso do OCR")):
        return text
    if len(text) < 3:
        return "Não consegui ler nenhum texto. Aproxime o papel da câmera, deixe-o bem iluminado e parado."
    return f"Li isto:\n{text[:1500]}"


def _clean_label(label: str) -> str:
    return " ".join(str(label).split()).strip(" .\"'").lower()


def learn(label: str) -> str:
    """Guarda o objeto que a pessoa mostra à câmera com o nome dado, para reconhecê-lo depois."""
    name = " ".join(str(label).split()).strip(" .\"'")
    if not name:
        return "Diga como quer que eu chame o objeto, por exemplo: \"guarde isto como minha caneca\"."
    reply = _recognize()
    if reply is None:
        return ("Para aprender objetos eu uso o reconhecimento visual, que ainda está sendo baixado. "
                "Tente de novo em instantes.")
    embedding = reply.get("embedding")
    if not embedding:
        return "Não consegui captar o objeto. Mostre-o à câmera, bem enquadrado e parado, e tente de novo."
    from eyes import open_vocab

    open_vocab.Taught().add(name, embedding)
    return f"Guardei! Vou reconhecer {name} quando você mostrar à câmera de novo."


def forget(label: str) -> str:
    """Esquece um objeto ensinado, ou todos."""
    from eyes import open_vocab

    store = open_vocab.Taught()
    cleaned = _clean_label(label)
    if cleaned in ("", "tudo", "todos", "todas", "tudo o que aprendeu", "o que aprendeu", "todos os objetos"):
        if not store.labels:
            return "Não há objetos ensinados para esquecer."
        total = len(store.labels)
        for name in list(store.labels):
            store.remove(name)
        return f"Esqueci os {total} objetos que você tinha me ensinado." if total > 1 else "Esqueci o único objeto que você tinha me ensinado."
    name = " ".join(str(label).split()).strip(" .\"'")
    return f"Pronto, esqueci {name}." if store.remove(name) else f"Não tenho nenhum objeto chamado {name} para esquecer."


def learned() -> str:
    """Lista os objetos que o usuário ensinou."""
    from eyes import open_vocab

    labels = open_vocab.Taught().labels
    if not labels:
        return "Você ainda não me ensinou nenhum objeto. Mostre algo e diga, por exemplo, \"guarde isto como minha caneca\"."
    return "Objetos que você me ensinou a reconhecer: " + ", ".join(labels) + "."


def _ask_visual_model(model: str, image: str, prompt: str = VISUAL_PROMPT) -> str:
    """Manda a imagem e o prompt ao modelo visual do Ollama. Ele fica na memória por VISUAL_KEEP e depois a libera."""
    import requests

    from config import config

    payload = {
        "model": model, "stream": False, "keep_alive": VISUAL_KEEP,
        "messages": [{"role": "user", "content": prompt, "images": [image]}],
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


ACTIONS: Dict[str, Callable[[], str]] = {"look": look, "identify": identify, "describe": describe, "activity": activity,
                                         "read": read, "learned": learned, "stop": stop, "start": start, "photo": photo,
                                         "portrait": portrait, "ask": lambda: ask("")}
# Ações que precisam da câmera ligada (desligada, o Kepler oferece ligar). 'learn' precisa, mas é tratada à parte
# porque carrega um rótulo; 'forget' e 'learned' não precisam da câmera.
SEEING = frozenset({"look", "identify", "describe", "activity", "read", "ask", "photo", "portrait"})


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
