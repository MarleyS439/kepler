#!/usr/bin/env python3
"""
Treina o detector da palavra de ativação para qualquer nome, só com vozes sintéticas.

    .venv/bin/python scripts/train_wakeword.py Kepler --test-voice outra-voz.onnx

Gera src/actions/models/<nome>.onnx, que o assistente usa quando esse é o nome dele. Precisa do pacote 'onnx',
que não é necessário para usar o assistente: .venv/bin/pip install onnx
"""

import argparse
import re
import subprocess
import sys
import tempfile
import unicodedata
import wave
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import scipy.signal

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "src" / "actions" / "models"
VOICES = Path.home() / ".local/share/piper-voices"
RATE = 16000
# Cada janela do detector tem 16 quadros de 80 ms, e cada quadro resume 760 ms de som
HOP, FRAMES, CONTEXT = 1280, 16, 12160
# O mesmo limiar de actions/wakeword.py: o modelo é calibrado para ele
THRESHOLD = 0.68

POSITIVES = ("{0}", "{0}!", "{0}?", "Ei, {0}", "Oi, {0}")
# Palavras do dia a dia e nomes que não podem acordar o assistente
WORDS = (
    "computador assistente Alexa Siri Cortana Google Jarvis Gemini Claude terminal navegador internet código sistema volume música "
    "parar cancelar ajuda arquivo pasta documento janela tempo clima bateria memória sim não claro talvez obrigado "
    "papel hotel anel pincel quepe quepes quebra quebrar compra comprar completo complexo capela cabelo capa copo copa clero Kléber "
    "Heitor Kátia cateter repelir repele réplica aplicar apelo pelo ler pele pedra quero ver é pra ler quer pra ele quem pede "
    "tempero templo exemplo esquerda espera espelho kebab ketchup helicóptero cabra cobra Pedro Cléo quepler quer ler"
).split()
TALK = (
    "Bom dia, tudo bem com você? Eu cheguei agora do trabalho.", "Você viu o jogo de ontem? Foi muito bom, quase perdi o final.",
    "Preciso comprar pão, leite e café antes de o mercado fechar.", "Quero ler aquele livro que você me emprestou no mês passado.",
    "É pra ler o documento inteiro ou só a primeira página?", "Ele quebrou o copo e agora precisa de outro.",
    "A reunião ficou para quinta-feira às três da tarde.", "Pega o papel que está em cima da mesa, por favor.",
    "Que pena, ele não vai poder ir com a gente no sábado.", "Vou aplicar a tinta na parede e esperar secar.",
    "O helicóptero passou bem perto do prédio hoje cedo.", "Coloca mais tempero, porque a comida está sem gosto.",
    "Eu acho que a gente devia sair mais cedo para não pegar trânsito.", "Pedro quer ver o filme, mas Cléber prefere ficar em casa.",
)


def slug(name: str) -> str:
    """Nome do arquivo do modelo."""
    plain = unicodedata.normalize("NFD", name.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")


def prose(path: Path, name: str) -> List[str]:
    """Frases de um texto do projeto, para simular fala contínua."""
    text = re.sub(r"```.*?```|https?://\S+|[`*|#>\[\]()_]", " ", path.read_text(encoding="utf-8"), flags=re.S)
    sentences = (" ".join(s.split()) for s in re.split(r"(?<=[.:;])\s+|\n{2,}", text))
    # O próprio nome não pode entrar como exemplo do que ele não é
    return [s for s in sentences if 25 < len(s) < 220 and slug(name) not in slug(s)]


def synthesize(voice: Path, phrases: List[str], length: float = 1.0, noise: float = 0.667) -> List[np.ndarray]:
    """Fala cada frase com o Piper, que roda como programa separado, e devolve os áudios em 16 kHz."""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [str(Path(sys.executable).parent / "piper"), "-m", str(voice), "-d", tmp, "--length-scale", str(length), "--noise-scale", str(noise)],
            input="\n".join(phrases) + "\n", text=True, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        clips = []
        for file in sorted(Path(tmp).glob("*.wav")):
            with wave.open(str(file), "rb") as wav:
                audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float32)
                clips.append(scipy.signal.resample_poly(audio, RATE, wav.getframerate()))
    return clips


def trim(audio: np.ndarray) -> np.ndarray:
    """Tira o silêncio das pontas, para saber onde a palavra termina."""
    loud = np.flatnonzero(np.abs(audio) > 0.03 * np.abs(audio).max())
    return audio[loud[0]:loud[-1] + 1]


class Lab:
    """Mistura os áudios e extrai deles as características usadas pelo detector."""

    def __init__(self, seed: int) -> None:
        from openwakeword.utils import AudioFeatures

        self.random = np.random.default_rng(seed)
        self.features = AudioFeatures(ncpu=2)

    def vary(self, audio: np.ndarray) -> np.ndarray:
        """Muda tom e velocidade, para o detector não depender de uma voz."""
        return scipy.signal.resample(audio, int(len(audio) / self.random.uniform(0.82, 1.25)))

    def finish(self, audio: np.ndarray) -> np.ndarray:
        """Aplica volume, eco de sala e ruído de fundo aleatórios."""
        audio = audio / (np.abs(audio).max() + 1) * self.random.uniform(1500, 24000)
        if self.random.random() < 0.4:
            tail = np.exp(-np.arange(int(RATE * 0.25)) / (RATE * self.random.uniform(0.02, 0.08)))
            room = self.random.normal(0, 1, len(tail)) * tail * self.random.uniform(0.02, 0.12)
            room[0] = 1
            audio = scipy.signal.fftconvolve(audio, room)[:len(audio)]
        hiss = self.random.normal(0, 1, len(audio))
        if self.random.random() < 0.5:
            hiss = scipy.signal.lfilter([0.15], [1, -0.95], hiss)
        return np.clip(audio + hiss * self.random.uniform(5, 350), -32768, 32767).astype(np.int16)

    def windows(self, audio: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Janelas do detector e o instante, em amostras, em que cada uma termina."""
        frames = self.features._get_embeddings(audio).reshape(-1, 96)
        count = len(frames) - FRAMES + 1
        if count < 1:
            return np.empty((0, FRAMES * 96), np.float32), np.empty(0)
        stacked = np.stack([frames[i:i + FRAMES].reshape(-1) for i in range(count)]).astype(np.float32)
        return stacked, (np.arange(count) + FRAMES - 1) * HOP + CONTEXT

    def scene(self, word: np.ndarray, around: List[np.ndarray]) -> Tuple[np.ndarray, int]:
        """Coloca a palavra depois de silêncio ou de conversa, e devolve também onde ela termina."""

        def filler(low: float, high: float, talk: float) -> np.ndarray:
            size = int(RATE * self.random.uniform(low, high))
            if self.random.random() > talk:
                return np.zeros(size, np.float32)
            speech = around[self.random.integers(len(around))]
            start = self.random.integers(max(1, len(speech) - size))
            return speech[start:start + size] / (np.abs(speech).max() + 1) * np.abs(word).max() * self.random.uniform(0.2, 0.9)

        before = [filler(1.9, 2.6, 0.35), np.zeros(int(RATE * self.random.uniform(0.05, 0.4)), np.float32)]
        after = [np.zeros(int(RATE * self.random.uniform(0.2, 0.6)), np.float32), filler(0.6, 1.0, 0.3)]
        end = sum(map(len, before)) + len(word)
        return np.concatenate([*before, word, *after]), end


def join(clips: List[np.ndarray]) -> np.ndarray:
    """Emenda os áudios, com uma pausa curta entre eles."""
    return np.concatenate([part for clip in clips for part in (clip, np.zeros(int(RATE * 0.35), np.float32))])


def dataset(lab: Lab, name: str, voices: List[Path]) -> Dict[str, np.ndarray]:
    """Exemplos da palavra e de tudo que não é ela."""
    positive, negative = [], []
    speech_text = [*prose(ROOT / "README.md", name), *TALK]
    for voice in voices:
        print(f"  voz {voice.stem}", flush=True)
        speech = synthesize(voice, speech_text)
        words = synthesize(voice, [w + "." for w in WORDS if slug(w) != slug(name)])
        for length in (0.8, 0.95, 1.1, 1.3):
            for clip in synthesize(voice, [p.format(name) for p in POSITIVES] * 5, length, float(lab.random.uniform(0.5, 0.9))):
                for _ in range(3):
                    audio, end = lab.scene(lab.vary(trim(clip)), speech)
                    found, when = lab.windows(lab.finish(audio))
                    positive.append(found[(when >= end) & (when <= end + RATE * 0.35)])
                    # Meia palavra ainda não é a palavra: evita acordar com o que só começa igual
                    negative.append(found[when < end - RATE * 0.28][-5:])
        for _ in range(2):
            for group in np.array_split(np.arange(len(speech)), 12):
                negative.append(lab.windows(lab.finish(join([lab.vary(speech[i]) for i in group])))[0])
            for _ in range(2):
                negative.append(lab.windows(lab.finish(join([lab.vary(w) for w in words])))[0])
    for _ in range(20):
        negative.append(lab.windows(lab.finish(np.zeros(RATE * 6, np.float32)))[0])
    return {"positive": np.concatenate(positive), "negative": np.concatenate(negative)}


def train(data: Dict[str, np.ndarray]) -> "object":
    """Rede pequena, que custa quase nada para rodar o tempo todo."""
    from sklearn.neural_network import MLPClassifier

    x = np.concatenate([data["positive"], data["negative"]])
    y = np.concatenate([np.ones(len(data["positive"])), np.zeros(len(data["negative"]))])
    return MLPClassifier((64, 32), alpha=0.05, batch_size=256, early_stopping=True, n_iter_no_change=6, max_iter=60, random_state=7).fit(x, y)


def logits(net: "object", x: np.ndarray) -> np.ndarray:
    """Saída da rede antes da sigmoide."""
    for i, (weights, bias) in enumerate(zip(net.coefs_, net.intercepts_)):
        x = x @ weights + bias
        x = np.maximum(x, 0) if i < len(net.coefs_) - 1 else x
    return x[:, 0]


def export(net: "object", name: str, path: Path) -> None:
    """Grava o modelo no formato que o openWakeWord carrega."""
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    nodes, tensors, last = [helper.make_node("Flatten", ["x"], ["h0"], axis=1)], [], len(net.coefs_) - 1
    for i, (weights, bias) in enumerate(zip(net.coefs_, net.intercepts_)):
        tensors += [numpy_helper.from_array(weights.astype(np.float32), f"W{i}"), numpy_helper.from_array(bias.astype(np.float32), f"b{i}")]
        nodes.append(helper.make_node("Gemm", [f"h{i}", f"W{i}", f"b{i}"], [f"g{i}"]))
        nodes.append(helper.make_node("Sigmoid" if i == last else "Relu", [f"g{i}"], ["score" if i == last else f"h{i + 1}"]))
    graph = helper.make_graph(
        nodes, f"wakeword_{slug(name)}", [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, FRAMES, 96])],
        [helper.make_tensor_value_info("score", TensorProto.FLOAT, [1, 1])], tensors,
    )
    model = helper.make_model(graph, ir_version=8, opset_imports=[helper.make_opsetid("", 17)])
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def stream(path: Path, audio: np.ndarray) -> np.ndarray:
    """Pontuação a cada 80 ms, pelo mesmo caminho que o assistente usa com o microfone."""
    from openwakeword.model import Model

    model = Model(wakeword_model_paths=[str(path)])
    return np.array([max(model.predict(audio[i:i + HOP]).values()) for i in range(0, len(audio) - HOP, HOP)])


def evaluate(path: Path, name: str, voice: Path, seed: int = 99) -> None:
    """Mede acertos e alarmes falsos com uma voz e textos que não entraram no treino."""
    lab = Lab(seed)
    speech = synthesize(voice, prose(ROOT / "LICENSE", name) + prose(ROOT / "LICENCAS-DE-TERCEIROS.md", name))
    heard = total = 0
    for length in (0.85, 1.0, 1.2):
        for clip in synthesize(voice, [p.format(name) for p in POSITIVES] * 4, length):
            audio, end = lab.scene(lab.vary(trim(clip)), speech)
            scores = stream(path, lab.finish(audio))
            heard += bool((scores[max(0, end // HOP - 4):end // HOP + 9] >= THRESHOLD).any())
            total += 1
    talk = lab.finish(join(speech + synthesize(voice, [w + "." for w in WORDS if slug(w) != slug(name)])))
    hits = np.flatnonzero(stream(path, talk) >= THRESHOLD)
    alarms = int((np.diff(hits, prepend=-100) > 12).sum())
    print(f"{path.name}, voz nova ({voice.stem}): ouviu '{name}' em {heard} de {total}; "
          f"{alarms} alarme(s) falso(s) em {len(talk) / RATE / 60:.1f} min de fala", flush=True)


def main() -> None:
    """Treina, calibra, grava e avalia."""
    parser = argparse.ArgumentParser(description="Treina a palavra de ativação")
    parser.add_argument("name", help="nome do assistente")
    parser.add_argument("--voices", nargs="+", type=Path, default=sorted(VOICES.glob("pt_BR-*.onnx")), help="vozes do Piper para o treino")
    parser.add_argument("--test-voice", type=Path, help="voz que fica fora do treino, para medir o resultado")
    parser.add_argument("--evaluate-only", action="store_true", help="só mede um modelo que já existe")
    parser.add_argument("--output", type=Path, help="arquivo de saída")
    args = parser.parse_args()
    path = args.output or MODELS / f"{slug(args.name)}.onnx"

    if not args.evaluate_only:
        print("Gerando exemplos", flush=True)
        data = dataset(Lab(7), args.name, [v for v in args.voices if v != args.test_voice])
        print(f"Treinando com {len(data['positive'])} exemplos da palavra e {len(data['negative'])} de outros sons", flush=True)
        net = train(data)
        # O limiar do assistente passa a equivaler ao ponto em que 1 em cada 1.000 janelas sem a palavra seria aceita
        cut = max(np.quantile(logits(net, data["negative"]), 0.999), 0.0)
        net.intercepts_[-1] = net.intercepts_[-1] - cut + np.log(THRESHOLD / (1 - THRESHOLD))
        export(net, args.name, path)
        print(f"Modelo gravado em {path} ({path.stat().st_size // 1024} KB)", flush=True)
    if args.test_voice:
        evaluate(path, args.name, args.test_voice)


if __name__ == "__main__":
    main()
