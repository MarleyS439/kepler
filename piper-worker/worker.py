#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Programa independente que transforma texto em áudio com o Piper (GPL-3.0-or-later).

Copyright (C) 2026 MarleyS439

Este programa é software livre: você pode redistribuí-lo e modificá-lo sob os termos da GNU General Public
License, versão 3 ou posterior, conforme o arquivo LICENSE desta pasta. Ele é distribuído SEM NENHUMA GARANTIA.

Uso: worker.py voz.onnx [threads]
Escreve "pronto" ao carregar a voz. Depois, para cada linha {"text": "...", "path": "saida.wav"} recebida,
grava o arquivo e responde "ok" ou "erro: motivo". Encerra quando a entrada é fechada.
"""

import json
import sys
import wave

import onnxruntime
from piper import PiperVoice
from piper.config import PiperConfig, SynthesisConfig


def load(path: str, threads: int) -> PiperVoice:
    """Carrega a voz com poucas threads e sem reserva de memória, para pesar pouco no computador."""
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    options.enable_cpu_mem_arena = False
    # Sem isto as threads ficam girando em espera e gastam CPU sem produzir nada
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = onnxruntime.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])
    with open(f"{path}.json", encoding="utf-8") as file:
        return PiperVoice(config=PiperConfig.from_dict(json.load(file)), session=session)


def main() -> None:
    """Atende um pedido por linha."""
    voice = load(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 2)
    default_scale = 0.95
    print("pronto", flush=True)
    for line in sys.stdin:
        try:
            request = json.loads(line)
            scale = float(request.get("length_scale") or default_scale)
            scale = max(0.6, min(1.6, scale))
            style = SynthesisConfig(length_scale=scale, noise_scale=0.667, noise_w_scale=0.8)
            with wave.open(request["path"], "wb") as wav:
                voice.synthesize_wav(request["text"], wav, syn_config=style)
            print("ok", flush=True)
        except Exception as exc:
            print("erro:", " ".join(str(exc).split()), flush=True)


if __name__ == "__main__":
    main()
