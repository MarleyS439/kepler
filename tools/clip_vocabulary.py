"""
Gera src/eyes/vocabulary.npz, os vetores dos nomes que o reconhecimento aberto dos Olhos (CLIP) conhece.

Só é preciso rodar depois de editar src/eyes/vocabulary.tsv. Baixa o modelo de texto do CLIP (254 MB, licença MIT)
para a pasta de modelos do Kepler; em uso, o Kepler só precisa do modelo de imagem.

Uso: .venv/bin/python tools/clip_vocabulary.py
"""

import hashlib
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clip_tokenizer import Tokenizer  # noqa: E402
from config.paths import BASE_DIR  # noqa: E402
from eyes import open_vocab  # noqa: E402

FILES = {
    "text_model.onnx": "3f6571f5bad13a97c469c1622e1cfc4d9aef78b79fdbfcff804ca357bfada8cc",
    "vocab.json": "",
    "merges.txt": "",
}
FOLDER = BASE_DIR / "modelos" / "clip-texto"
# Frases-modelo: a média delas descreve melhor um objeto mostrado à webcam do que um nome solto
TEMPLATES = ("a photo of a {}.", "a webcam photo of a {}.", "a photo of a person holding a {}.", "a close-up photo of a {}.")


def download() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        path = FOLDER / name
        if not path.is_file():
            print(f"Baixando {name}...")
            folder = "onnx/" if name.endswith(".onnx") else ""
            url = f"{open_vocab.REPOSITORY}/{folder}{name}"
            with requests.get(url, stream=True, timeout=(5, 120)) as response:
                response.raise_for_status()
                with path.open("wb") as handle:
                    for block in response.iter_content(1 << 20):
                        handle.write(block)
        if digest and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            path.unlink()
            sys.exit(f"{name} veio diferente do esperado e foi apagado.")


def main() -> None:
    download()
    rows = open_vocab.read_vocabulary()
    tokenizer = Tokenizer(FOLDER / "vocab.json", FOLDER / "merges.txt")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(FOLDER / "text_model.onnx"), options, providers=["CPUExecutionProvider"])
    started = time.monotonic()
    vectors = np.zeros((len(rows), 512), np.float32)
    for template in TEMPLATES:
        ids = np.array([tokenizer.encode(template.format(english))[0] for english, _, _ in rows], np.int64)
        for start in range(0, len(ids), 128):
            found = session.run(None, {"input_ids": ids[start:start + 128]})[0]
            vectors[start:start + 128] += found / np.linalg.norm(found, axis=1, keepdims=True)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    np.savez_compressed(open_vocab.VOCABULARY_VECTORS, vectors=vectors.astype(np.float16),
                        names=np.array([name for _, name, _ in rows]), background=np.array([bg for _, _, bg in rows]),
                        model=np.array(open_vocab.MODEL_ID))
    print(f"{len(rows)} nomes em {time.monotonic() - started:.0f} s → {open_vocab.VOCABULARY_VECTORS}")


if __name__ == "__main__":
    main()
