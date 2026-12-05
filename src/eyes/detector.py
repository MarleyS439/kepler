"""
Detecção de objetos em imagens em tons de cinza, com o YOLOX-Nano (Apache 2.0) no onnxruntime.

Leve de propósito: um núcleo, sem reserva extra de memória, cerca de 18 ms por quadro neste tipo de máquina.
O modelo foi treinado com imagens coloridas; o cinza é repetido nos três canais.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SIZE = 416
STRIDES = (8, 16, 32)
# Cor do preenchimento usada no treino do YOLOX
PAD = 114.0

# As 80 classes do COCO, na ordem do modelo, com o artigo para montar frases
LABELS: Tuple[Tuple[str, str], ...] = (
    ("uma", "pessoa"), ("uma", "bicicleta"), ("um", "carro"), ("uma", "moto"), ("um", "avião"), ("um", "ônibus"), ("um", "trem"),
    ("um", "caminhão"), ("um", "barco"), ("um", "semáforo"), ("um", "hidrante"), ("uma", "placa de pare"), ("um", "parquímetro"),
    ("um", "banco"), ("um", "pássaro"), ("um", "gato"), ("um", "cachorro"), ("um", "cavalo"), ("uma", "ovelha"), ("uma", "vaca"),
    ("um", "elefante"), ("um", "urso"), ("uma", "zebra"), ("uma", "girafa"), ("uma", "mochila"), ("um", "guarda-chuva"),
    ("uma", "bolsa"), ("uma", "gravata"), ("uma", "mala"), ("um", "frisbee"), ("um", "esqui"), ("um", "snowboard"), ("uma", "bola"),
    ("uma", "pipa"), ("um", "taco de beisebol"), ("uma", "luva de beisebol"), ("um", "skate"), ("uma", "prancha de surfe"),
    ("uma", "raquete"), ("uma", "garrafa"), ("uma", "taça"), ("um", "copo"), ("um", "garfo"), ("uma", "faca"), ("uma", "colher"),
    ("uma", "tigela"), ("uma", "banana"), ("uma", "maçã"), ("um", "sanduíche"), ("uma", "laranja"), ("um", "brócolis"),
    ("uma", "cenoura"), ("um", "cachorro-quente"), ("uma", "pizza"), ("um", "donut"), ("um", "bolo"), ("uma", "cadeira"),
    ("um", "sofá"), ("um", "vaso de planta"), ("uma", "cama"), ("uma", "mesa"), ("um", "vaso sanitário"), ("uma", "TV"),
    ("um", "notebook"), ("um", "mouse"), ("um", "controle remoto"), ("um", "teclado"), ("um", "celular"), ("um", "micro-ondas"),
    ("um", "forno"), ("uma", "torradeira"), ("uma", "pia"), ("uma", "geladeira"), ("um", "livro"), ("um", "relógio"), ("um", "vaso"),
    ("uma", "tesoura"), ("um", "ursinho de pelúcia"), ("um", "secador de cabelo"), ("uma", "escova de dentes"),
)


@dataclass(frozen=True)
class Detection:
    """Objeto encontrado: classe, confiança e caixa em frações da imagem (x, y, largura, altura)."""

    label: int
    score: float
    box: Tuple[float, float, float, float]

    @property
    def name(self) -> str:
        return LABELS[self.label][1]


def _grids() -> Tuple[np.ndarray, np.ndarray]:
    """Posição de cada candidato na grade e o passo dela, na ordem das saídas do modelo."""
    cells, steps = [], []
    for stride in STRIDES:
        side = SIZE // stride
        ys, xs = np.meshgrid(np.arange(side), np.arange(side), indexing="ij")
        cells.append(np.stack((xs, ys), axis=-1).reshape(-1, 2))
        steps.append(np.full((side * side, 1), stride))
    return np.concatenate(cells).astype(np.float32), np.concatenate(steps).astype(np.float32)


GRID, GRID_STEP = _grids()


def prepare(gray: np.ndarray) -> Tuple[np.ndarray, float]:
    """Imagem em cinza (altura × largura, uint8) no formato do modelo, e a escala usada."""
    height, width = gray.shape
    ratio = min(SIZE / height, SIZE / width)
    resized = Image.fromarray(gray).resize((max(1, int(width * ratio)), max(1, int(height * ratio))), Image.BILINEAR)
    canvas = np.full((SIZE, SIZE), PAD, dtype=np.float32)
    canvas[: resized.height, : resized.width] = np.asarray(resized, dtype=np.float32)
    return np.broadcast_to(canvas, (1, 3, SIZE, SIZE)).copy(), ratio


def decode(output: np.ndarray, ratio: float, width: int, height: int, threshold: float = 0.45, overlap: float = 0.45) -> List[Detection]:
    """Converte a saída do modelo (1 × 3549 × 85) em detecções, já sem caixas repetidas."""
    raw = output[0]
    centers = (raw[:, :2] + GRID) * GRID_STEP
    sizes = np.exp(np.clip(raw[:, 2:4], -10, 10)) * GRID_STEP
    classes = raw[:, 5:]
    best = classes.argmax(axis=1)
    scores = raw[:, 4] * classes[np.arange(len(best)), best]
    keep = scores >= threshold
    if not keep.any():
        return []
    centers, sizes, best, scores = centers[keep], sizes[keep], best[keep], scores[keep]
    corners = np.concatenate((centers - sizes / 2, centers + sizes / 2), axis=1) / ratio
    found = []
    for index in _suppress(corners, scores, best, overlap):
        x1, y1, x2, y2 = (float(value) for value in corners[index])
        x1, x2 = max(0.0, x1) / width, min(float(width), x2) / width
        y1, y2 = max(0.0, y1) / height, min(float(height), y2) / height
        if x2 > x1 and y2 > y1:
            found.append(Detection(int(best[index]), float(scores[index]), (round(x1, 4), round(y1, 4), round(x2 - x1, 4), round(y2 - y1, 4))))
    return found


def _suppress(boxes: np.ndarray, scores: np.ndarray, classes: np.ndarray, overlap: float) -> List[int]:
    """Supressão de não máximos por classe: das caixas muito sobrepostas, fica a mais confiante."""
    kept: List[int] = []
    for label in np.unique(classes):
        indexes = np.where(classes == label)[0]
        order = indexes[np.argsort(-scores[indexes])]
        while order.size:
            first, rest = order[0], order[1:]
            kept.append(int(first))
            x1 = np.maximum(boxes[first, 0], boxes[rest, 0])
            y1 = np.maximum(boxes[first, 1], boxes[rest, 1])
            x2 = np.minimum(boxes[first, 2], boxes[rest, 2])
            y2 = np.minimum(boxes[first, 3], boxes[rest, 3])
            inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
            area = lambda b: (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])  # noqa: E731
            union = area(boxes[first]) + area(boxes[rest]) - inter
            order = rest[inter / np.maximum(union, 1e-6) < overlap]
    return sorted(kept, key=lambda i: -scores[i])


class Detector:
    """Sessão do onnxruntime limitada a um núcleo, sem reserva de memória para não crescer com o tempo."""

    def __init__(self, model: Path, threads: int = 1) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name

    def detect(self, gray: np.ndarray, threshold: float = 0.45) -> List[Detection]:
        image, ratio = prepare(gray)
        output = self._session.run(None, {self._input: image})[0]
        return decode(output, ratio, gray.shape[1], gray.shape[0], threshold)


def describe(names: Sequence[str]) -> str:
    """Lista de objetos em português: "uma pessoa, dois celulares e um copo"."""
    counts: dict = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    parts = [_count(name, count) for name, count in counts.items()]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1] if parts else ""


_ARTICLE = {name: article for article, name in LABELS}
_NUMBERS = {2: ("dois", "duas"), 3: ("três", "três"), 4: ("quatro", "quatro"), 5: ("cinco", "cinco")}


def _count(name: str, count: int) -> str:
    article = _ARTICLE.get(name, "um")
    if count == 1:
        return f"{article} {name}"
    number = _NUMBERS.get(count, (str(count), str(count)))[article == "uma"]
    return f"{number} {_plural(name)}"


_IRREGULAR = {"cachorro-quente": "cachorros-quentes", "guarda-chuva": "guarda-chuvas", "micro-ondas": "micro-ondas",
              "secador de cabelo": "secadores de cabelo", "placa de pare": "placas de pare"}


def _plural(name: str) -> str:
    """Plural simples, suficiente para os nomes das classes; compostos mudam só a primeira palavra."""
    if name in _IRREGULAR:
        return _IRREGULAR[name]
    first, _, rest = name.partition(" ")
    if first in ("TV", "brócolis", "ônibus", "lápis") or first.endswith("s"):
        word = first
    elif first.endswith("ão"):
        word = first[:-2] + "ões"
    elif first.endswith(("r", "z")):
        word = first + "es"
    elif first.endswith("l"):
        word = first[:-1] + "is"
    else:
        word = first + "s"
    return f"{word} {rest}".strip()


def find_model(folder: Path) -> Optional[Path]:
    path = folder / "yolox_nano.onnx"
    return path if path.is_file() else None
