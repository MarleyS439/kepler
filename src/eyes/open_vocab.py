"""
Reconhecimento aberto dos Olhos: o CLIP (OpenAI, licença MIT) compara o centro da imagem com centenas de nomes
(src/eyes/vocabulary.tsv), muito além dos 80 tipos de objeto do detector.

Os vetores dos nomes vêm prontos (vocabulary.npz, gerado por tools/clip_vocabulary.py); em uso, só roda o modelo
de imagem, em uns 30 a 100 ms por análise na CPU. Ele não desenha caixas: diz o que parece estar no centro.
"""

import hashlib
from collections import deque
from pathlib import Path
from typing import Deque, List, Optional, Tuple

import numpy as np

from config.paths import BASE_DIR

MODEL_ID = "Xenova/clip-vit-base-patch32@6b7c523703ae26e39be4b03774966f8571c7f523"
REPOSITORY = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6b7c523703ae26e39be4b03774966f8571c7f523"
VISION_URL = f"{REPOSITORY}/onnx/vision_model.onnx"
VISION_SHA256 = "fd6e1402a588279d1723c7534d4bcba5bc0b14b47dfab0e46f8c47b8270d7d40"
VISION_FILE = BASE_DIR / "modelos" / "clip-vit-b32-imagem.onnx"
VOCABULARY = Path(__file__).resolve().parent / "vocabulary.tsv"
VOCABULARY_VECTORS = Path(__file__).resolve().parent / "vocabulary.npz"

SIZE = 224
_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
_STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
# A escala de confiança do próprio CLIP
SCALE = 100.0
# Leituras somadas antes de anunciar (evita trocar de nome a cada quadro) e a confiança mínima
WINDOW = 3
THRESHOLD = 0.30


def read_vocabulary(path: Path = VOCABULARY) -> List[Tuple[str, str, bool]]:
    """(inglês, português, é fundo) de cada linha do vocabulário."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        english, _, portuguese = line.partition("\t")
        portuguese = portuguese.strip()
        rows.append((english.strip(), portuguese.lstrip("!"), portuguese.startswith("!")))
    return rows


def model_ready() -> bool:
    return VISION_FILE.is_file() and VOCABULARY_VECTORS.is_file()


def download(progress=None) -> Path:
    """Baixa o modelo de imagem do CLIP (352 MB) e confere. Raises RuntimeError."""
    import requests

    if VISION_FILE.is_file():
        return VISION_FILE
    VISION_FILE.parent.mkdir(parents=True, exist_ok=True)
    partial = VISION_FILE.with_suffix(".parcial")
    digest = hashlib.sha256()
    try:
        with requests.get(VISION_URL, stream=True, timeout=(5, 120)) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            done = 0
            with partial.open("wb") as handle:
                for block in response.iter_content(1 << 20):
                    handle.write(block)
                    digest.update(block)
                    done += len(block)
                    if progress and total:
                        progress(done / total)
    except requests.exceptions.RequestException as exc:
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"não consegui baixar o modelo do reconhecimento aberto ({exc.__class__.__name__})") from None
    if digest.hexdigest() != VISION_SHA256:
        partial.unlink(missing_ok=True)
        raise RuntimeError("o modelo do reconhecimento aberto veio diferente do esperado e foi descartado")
    partial.replace(VISION_FILE)
    return VISION_FILE


def prepare(image) -> np.ndarray:
    """Recorte quadrado do centro, 224×224, normalizado como no treino do CLIP."""
    from PIL import Image

    width, height = image.size
    side = min(width, height)
    left, top = (width - side) // 2, (height - side) // 2
    square = image.crop((left, top, left + side, top + side)).resize((SIZE, SIZE), Image.BICUBIC)
    pixels = (np.asarray(square.convert("RGB"), np.float32) / 255 - _MEAN) / _STD
    return pixels.transpose(2, 0, 1)[None]


class Recognizer:
    """O modelo de imagem e os vetores dos nomes."""

    def __init__(self, model: Path = VISION_FILE, vectors: Path = VOCABULARY_VECTORS, threads: int = 1) -> None:
        import onnxruntime as ort

        data = np.load(vectors)
        self.vectors = data["vectors"].astype(np.float32)
        self.names: List[str] = [str(name) for name in data["names"]]
        self.background = data["background"].astype(bool)
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])

    def probabilities(self, image) -> np.ndarray:
        found = self.session.run(None, {"pixel_values": prepare(image)})[0][0]
        found /= np.linalg.norm(found)
        logits = SCALE * (self.vectors @ found)
        weights = np.exp(logits - logits.max())
        return weights / weights.sum()


class Center:
    """O que está no centro, somando as últimas leituras; só muda quando a soma muda de ideia."""

    def __init__(self, names: List[str], background: np.ndarray) -> None:
        self.names, self.background = names, background
        self.recent: Deque[np.ndarray] = deque(maxlen=WINDOW)
        self.current: Optional[Tuple[str, float, List[str]]] = None

    def update(self, probabilities: np.ndarray) -> bool:
        """Soma a leitura; True se o que está no centro mudou."""
        self.recent.append(probabilities)
        average = np.mean(self.recent, axis=0)
        objects = np.where(self.background, 0.0, average)
        best = int(np.argmax(objects))
        # Nada no centro quando ganha um fundo (parede, rosto, mão vazia) ou ninguém tem confiança
        if objects[best] < THRESHOLD or average[int(np.argmax(average))] > objects[best] * 1.5:
            found = None
        else:
            others = [self.names[i] for i in np.argsort(-objects)[1:3] if objects[i] >= objects[best] / 4]
            found = (self.names[best], float(objects[best]), others)
        changed = (found and found[0]) != (self.current and self.current[0])
        self.current = found
        return bool(changed)
