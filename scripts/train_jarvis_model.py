#!/usr/bin/env python3
"""
Script Ultrarrápido de Treinamento e Exportação do Modelo ONNX de Wake Word 'Jarvis'.

Gera centenas de variações de 'Jarvis' e palavras negativas usando Piper em lote (Batch),
extrai embeddings de áudio (16x96) do openWakeWord e treina uma MLP calibrada
exportando para 'src/actions/models/jarvis.onnx'.
"""

import os
import shutil
import subprocess
import random
import glob
import wave
import numpy as np
import scipy.signal
import onnx
from onnx import helper, TensorProto
import onnxruntime as ort
from sklearn.neural_network import MLPClassifier
from sklearn.metrics import classification_report
import openwakeword
from openwakeword.model import AudioFeatures

VOICES = [
    ("/home/marley/.local/share/piper-voices/pt_BR-cadu-medium.onnx", "pt"),
    ("/home/marley/.local/share/piper-voices/pt_BR-faber-medium.onnx", "pt"),
    ("/home/marley/.local/share/piper-voices/en_US-lessac-medium.onnx", "en"),
]

TMP_DIR = "/tmp/jarvis_train_batch"
MODEL_OUTPUT_DIR = "/home/marley/Downloads/voice-assistant/src/actions/models"
MODEL_OUTPUT_PATH = os.path.join(MODEL_OUTPUT_DIR, "jarvis.onnx")

POSITIVE_PHRASES = [
    "Jarvis", "Járvis", "Djarvis", "Jarvis!", "Jarvis?", "Jarvis.", "Ei Jarvis", "Hey Jarvis"
]

NEGATIVE_PHRASES = [
    "computador", "assistente", "olá", "oi", "fala", "me diga",
    "pesquisar", "abrir", "fechar", "terminal", "navegador", "internet",
    "google", "bing", "código", "python", "sistema", "horas", "data",
    "volume", "mudo", "música", "parar", "cancelar", "ajuda", "arquivo",
    "pasta", "documento", "pdf", "texto", "leia", "mostre", "janela",
    "tempo", "clima", "temperatura", "previsão", "alexa", "siri",
    "cortana", "bixby", "chatgpt", "gemini", "copilot", "claude",
    "ollama", "qwen", "mistral", "llama", "deepseek", "teste",
    "microfone", "áudio", "som", "ligar", "desligar", "reiniciar",
    "status", "memória", "processador", "bateria", "um", "dois",
    "três", "quatro", "cinco", "dez", "cem", "sim", "não", "claro",
    "com certeza", "talvez", "por favor", "obrigado", "de nada",
    "bom dia", "boa tarde", "boa noite", "tudo bem", "como vai",
    "quem é você", "o que você faz", "executar", "digitar", "clicar",
    "tela", "janela", "pasta", "disco", "rede", "porta", "docker"
]


def batch_synthesize(phrases, voice_path, out_dir):
    """Sintetiza uma lista de frases em um único processo batch do Piper."""
    os.makedirs(out_dir, exist_ok=True)
    input_text = "\n".join(phrases) + "\n"
    cmd = [
        "/home/marley/Downloads/voice-assistant/.venv/bin/piper",
        "--model", voice_path,
        "-d", out_dir,
        "--output-dir-naming", "timestamp"
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.communicate(input_text.encode("utf-8"))


def load_wav_16k(wav_path: str) -> np.ndarray:
    """Carrega arquivo WAV gerado pelo Piper e converte para 16kHz int16 mono."""
    with wave.open(wav_path, "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    audio = np.frombuffer(raw, dtype=np.int16)
    if framerate != 16000:
        num_samples = int(len(audio) * 16000 / framerate)
        audio = scipy.signal.resample(audio, num_samples).astype(np.int16)
    return audio


def augment_clip(audio: np.ndarray, is_positive: bool, preprocessor: AudioFeatures):
    """Gera variações acústicas e extrai janelas de 16 frames."""
    features_list = []
    num_variants = 6 if is_positive else 2

    for _ in range(num_variants):
        # 1. Escala de Volume
        vol = random.uniform(0.6, 1.25)
        aug = np.clip(audio.astype(float) * vol, -32768, 32767).astype(np.int16)

        # 2. Ruído ambiente suave
        noise = np.random.normal(0, random.uniform(20, 300), len(aug)).astype(np.int16)
        aug = np.clip(aug + noise, -32768, 32767).astype(np.int16)

        # 3. Silêncio antes e depois com deslocamentos randômicos
        pad_before = np.zeros(random.randint(1600, 9600), dtype=np.int16)
        pad_after = np.zeros(random.randint(3200, 11200), dtype=np.int16)
        clip = np.concatenate([pad_before, aug, pad_after])

        # Reset buffer
        preprocessor.feature_buffer = np.zeros((120, 96), dtype=np.float32)

        clip_feats = []
        for i in range(0, len(clip) - 1280, 1280):
            preprocessor(clip[i:i + 1280])
            clip_feats.append(preprocessor.get_features(16).flatten())

        if is_positive:
            # Pega frames próximos ao final da palavra (onde o padrão de Jarvis se consolida)
            start_idx = len(pad_before) // 1280
            end_idx = start_idx + (len(aug) // 1280) + 2
            features_list.extend(clip_feats[start_idx:end_idx])
        else:
            step = max(1, len(clip_feats) // 3)
            features_list.extend(clip_feats[::step])

    return features_list


def main():
    if os.path.exists(TMP_DIR):
        shutil.rmtree(TMP_DIR)
    os.makedirs(TMP_DIR, exist_ok=True)
    os.makedirs(MODEL_OUTPUT_DIR, exist_ok=True)

    print("Gerando áudios via Piper Batch...")
    pos_dir = os.path.join(TMP_DIR, "pos")
    neg_dir = os.path.join(TMP_DIR, "neg")

    # Para cada voz, sintetiza múltiplas cópias das frases positivas e negativas
    for voice_path, lang in VOICES:
        v_name = os.path.basename(voice_path).replace(".onnx", "")
        # Positivos
        v_pos = os.path.join(pos_dir, v_name)
        phrases_pos = POSITIVE_PHRASES * 4
        batch_synthesize(phrases_pos, voice_path, v_pos)

        # Negativos
        v_neg = os.path.join(neg_dir, v_name)
        batch_synthesize(NEGATIVE_PHRASES, voice_path, v_neg)

    print("Áudios sintetizados! Extraindo vetores de características openWakeWord...")
    preprocessor = AudioFeatures()

    X, y = [], []

    # Extrai positivos
    pos_wavs = glob.glob(os.path.join(pos_dir, "*", "*.wav"))
    for w in pos_wavs:
        aud = load_wav_16k(w)
        feats = augment_clip(aud, is_positive=True, preprocessor=preprocessor)
        for f in feats:
            X.append(f)
            y.append(1)

    print(f"Total de amostras positivas: {len([l for l in y if l == 1])}")

    # Extrai negativos
    neg_wavs = glob.glob(os.path.join(neg_dir, "*", "*.wav"))
    for w in neg_wavs:
        aud = load_wav_16k(w)
        feats = augment_clip(aud, is_positive=False, preprocessor=preprocessor)
        for f in feats:
            X.append(f)
            y.append(0)

    # Silêncio e ruído branco adicional
    for _ in range(200):
        noise = np.random.normal(0, random.uniform(5, 400), 16000 * 2).astype(np.int16)
        preprocessor.feature_buffer = np.zeros((120, 96), dtype=np.float32)
        for i in range(0, len(noise) - 1280, 1280):
            preprocessor(noise[i:i + 1280])
        X.append(preprocessor.get_features(16).flatten())
        y.append(0)

    print(f"Total de amostras negativas: {len([l for l in y if l == 0])}")

    X = np.array(X, dtype=np.float32)
    y = np.array(y, dtype=np.int32)

    # Embaralha
    idx = np.arange(len(X))
    np.random.seed(42)
    np.random.shuffle(idx)
    X = X[idx]
    y = y[idx]

    split = int(len(X) * 0.85)
    X_tr, X_te = X[:split], X[split:]
    y_tr, y_te = y[:split], y[split:]

    print(f"\nTreinando Rede Neural MLPClassifier (1536 -> 96 -> 32 -> 1)...")
    clf = MLPClassifier(
        hidden_layer_sizes=(96, 32),
        activation="relu",
        solver="adam",
        alpha=0.0005,
        learning_rate_init=0.001,
        max_iter=300,
        random_state=42,
        early_stopping=True,
        validation_fraction=0.15,
        n_iter_no_change=15
    )
    clf.fit(X_tr, y_tr)

    y_pred = clf.predict(X_te)
    print("\nDesempenho no conjunto de teste:")
    print(classification_report(y_te, y_pred, target_names=["Outros", "Jarvis"]))

    # Extrai pesos e vieses treinados
    W1, b1 = clf.coefs_[0].astype(np.float32), clf.intercepts_[0].astype(np.float32)
    W2, b2 = clf.coefs_[1].astype(np.float32), clf.intercepts_[1].astype(np.float32)
    W3, b3 = clf.coefs_[2].astype(np.float32), clf.intercepts_[2].astype(np.float32)

    # Constrói grafo ONNX
    input_tensor = helper.make_tensor_value_info("x.1", TensorProto.FLOAT, [1, 16, 96])
    output_tensor = helper.make_tensor_value_info("53", TensorProto.FLOAT, [1, 1])

    t_W1 = helper.make_tensor("W1", TensorProto.FLOAT, W1.shape, W1.flatten())
    t_b1 = helper.make_tensor("b1", TensorProto.FLOAT, b1.shape, b1.flatten())
    t_W2 = helper.make_tensor("W2", TensorProto.FLOAT, W2.shape, W2.flatten())
    t_b2 = helper.make_tensor("b2", TensorProto.FLOAT, b2.shape, b2.flatten())
    t_W3 = helper.make_tensor("W3", TensorProto.FLOAT, W3.shape, W3.flatten())
    t_b3 = helper.make_tensor("b3", TensorProto.FLOAT, b3.shape, b3.flatten())

    node_flat = helper.make_node("Flatten", ["x.1"], ["flat"], axis=1)
    node_gemm1 = helper.make_node("Gemm", ["flat", "W1", "b1"], ["dense1"])
    node_relu1 = helper.make_node("Relu", ["dense1"], ["relu1"])
    node_gemm2 = helper.make_node("Gemm", ["relu1", "W2", "b2"], ["dense2"])
    node_relu2 = helper.make_node("Relu", ["dense2"], ["relu2"])
    node_gemm3 = helper.make_node("Gemm", ["relu2", "W3", "b3"], ["dense3"])
    node_sig = helper.make_node("Sigmoid", ["dense3"], ["53"])

    graph = helper.make_graph(
        [node_flat, node_gemm1, node_relu1, node_gemm2, node_relu2, node_gemm3, node_sig],
        "jarvis_wakeword_model",
        [input_tensor],
        [output_tensor],
        [t_W1, t_b1, t_W2, t_b2, t_W3, t_b3]
    )

    onnx_model = helper.make_model(
        graph,
        producer_name="voice-assistant-jarvis",
        ir_version=8,
        opset_imports=[helper.make_opsetid("", 17)]
    )
    onnx.checker.check_model(onnx_model)
    onnx.save(onnx_model, MODEL_OUTPUT_PATH)

    print(f"\n✔ Modelo 'jarvis.onnx' exportado com sucesso: {MODEL_OUTPUT_PATH} ({os.path.getsize(MODEL_OUTPUT_PATH)/1024:.1f} KB)")

    # Limpeza dos temporários
    shutil.rmtree(TMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
