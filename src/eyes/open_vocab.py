"""
Reconhecimento aberto dos Olhos: o CLIP (OpenAI, licença MIT) compara o centro da imagem com centenas de nomes
(src/eyes/vocabulary.tsv), muito além dos 80 tipos de objeto do detector.

Os vetores dos nomes vêm prontos (vocabulary.npz, gerado por tools/clip_vocabulary.py); em uso, só roda o modelo
de imagem, em uns 30 a 100 ms por análise na CPU. Ele não desenha caixas: diz o que parece estar no centro.
"""

import hashlib
import os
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

    def embedding(self, image) -> np.ndarray:
        """O vetor do CLIP para a imagem, normalizado. É ele que se guarda ao ensinar um objeto."""
        found = self.session.run(None, {"pixel_values": prepare(image)})[0][0]
        return found / np.linalg.norm(found)

    def probabilities_from(self, found: np.ndarray) -> np.ndarray:
        """As probabilidades dos nomes do vocabulário a partir de um vetor já pronto (evita rodar o CLIP de novo)."""
        logits = SCALE * (self.vectors @ found)
        weights = np.exp(logits - logits.max())
        return weights / weights.sum()

    def probabilities(self, image) -> np.ndarray:
        return self.probabilities_from(self.embedding(image))


# Onde ficam os objetos que o usuário ensinou: só o vetor do CLIP e o rótulo, nada de imagem
TAUGHT_FILE = BASE_DIR / "objetos_ensinados.npz"
# Objeto ensinado é comparado imagem×imagem (cosseno costuma ser alto): limiar próprio, à parte do vocabulário de texto
TAUGHT_THRESHOLD = 0.75
MAX_TAUGHT = 100


class Taught:
    """
    Os objetos que o usuário ensinou mostrando à câmera.

    Guarda apenas o vetor do CLIP (normalizado) e o rótulo em português, no disco do usuário — nenhuma imagem.
    Não carrega nenhum modelo: só compara vetores, então serve também com a câmera desligada (listar, esquecer).
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or TAUGHT_FILE
        self.vectors = np.zeros((0, 0), np.float32)
        self.labels: List[str] = []
        if self.path.is_file():
            try:
                data = np.load(self.path, allow_pickle=False)
                self.vectors = data["vectors"].astype(np.float32)
                self.labels = [str(name) for name in data["labels"]]
            except (OSError, ValueError, KeyError):
                pass

    def match(self, vector) -> Optional[Tuple[str, float]]:
        """O objeto ensinado mais parecido com o vetor dado, se passar do limiar; None caso contrário."""
        if vector is None or not self.labels:
            return None
        found = np.asarray(vector, np.float32).ravel()
        norm = np.linalg.norm(found)
        if not norm or found.shape[0] != self.vectors.shape[1]:
            return None
        scores = self.vectors @ (found / norm)
        best = int(np.argmax(scores))
        return (self.labels[best], float(scores[best])) if scores[best] >= TAUGHT_THRESHOLD else None

    def add(self, label: str, vector) -> None:
        """Guarda (ou atualiza) um objeto com esse rótulo e salva. O mais antigo sai se passar de MAX_TAUGHT."""
        label = " ".join(label.split())
        found = np.asarray(vector, np.float32).ravel()
        found = found / np.linalg.norm(found)
        keep = [i for i, name in enumerate(self.labels) if name.lower() != label.lower()]
        labels = [self.labels[i] for i in keep]
        vectors = self.vectors[keep] if labels else np.zeros((0, found.shape[0]), np.float32)
        if len(labels) >= MAX_TAUGHT:
            labels, vectors = labels[1:], vectors[1:]
        self.vectors = np.vstack([vectors, found[None]])
        self.labels = labels + [label]
        self._save()

    def remove(self, label: str) -> bool:
        """Esquece o objeto com esse rótulo. True se havia um para esquecer."""
        keep = [i for i, name in enumerate(self.labels) if name.lower() != " ".join(label.split()).lower()]
        if len(keep) == len(self.labels):
            return False
        self.labels = [self.labels[i] for i in keep]
        self.vectors = self.vectors[keep] if keep else np.zeros((0, self.vectors.shape[1]), np.float32)
        self._save()
        return True

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            np.savez(handle, vectors=self.vectors, labels=np.array(self.labels))
        os.replace(temporary, self.path)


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
