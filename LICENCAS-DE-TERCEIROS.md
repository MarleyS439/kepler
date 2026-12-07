# Licenças de terceiros

O assistente usa programas, bibliotecas, modelos e vozes de outros autores. Cada um continua sob a própria licença, que prevalece sobre a do projeto no que diz respeito a ele.

Só a pasta `piper-worker/`, os modelos `kepler.onnx` e `jarvis.onnx`, os vetores `src/eyes/vocabulary.npz` (calculados com o CLIP) e o tokenizador `tools/clip_tokenizer.py` (adaptado do CLIP) vêm neste repositório. O restante é baixado das fontes originais durante a instalação ou o uso.

## Programa de voz (GPL)

| Componente | Licença |
| :--- | :--- |
| `piper-worker/`, incluído neste repositório | GPL-3.0-or-later, em [`piper-worker/LICENSE`](piper-worker/LICENSE) |
| [piper-tts](https://github.com/OHF-Voice/piper1-gpl), com o espeak-ng | GPL-3.0-or-later |

O [SongRec](https://github.com/marin-m/SongRec) (GPL-3.0), usado para reconhecer músicas, também é um programa à parte: vem do sistema (`pacman -S songrec`), não acompanha o Kepler e é executado em outro processo, recebendo só um arquivo de áudio. Ele consulta o serviço do Shazam de forma não oficial, sujeita aos termos de uso desse serviço.

O `piper-worker` é um programa independente. O assistente o executa em outro processo e troca com ele apenas texto e arquivos de áudio. Nenhum outro código do projeto importa o Piper, e um teste automático confere isso.

## Bibliotecas usadas diretamente

| Licença | Bibliotecas |
| :--- | :--- |
| MIT | beautifulsoup4, ddgs, faster-whisper, onnxruntime, openpyxl, rich, sounddevice |
| BSD | numpy, prompt_toolkit, psutil, pypdf |
| Apache-2.0 | openwakeword (código), requests |
| MIT-CMU | Pillow |

A janela do KDE Plasma usa os pacotes do próprio sistema, sem incluí-los nem modificá-los: PySide6 e Qt (inclusive o QtQuick Shapes e o Canvas do Qt Quick, que desenham os gráficos e as cenas 3D), Kirigami, Kirigami Addons, qqc2-desktop-style, LayerShellQt e PyGObject, sob a LGPL. A licença do Kepler não impede substituir essas bibliotecas por outras versões compatíveis, inclusive modificadas, nem a engenharia reversa necessária para depurar essas modificações.

As dependências delas usam licenças permissivas (MIT, BSD, Apache-2.0, PSF) ou MPL-2.0 (certifi e tqdm), que vale só para os arquivos dessas bibliotecas.

## Modelos e vozes

| Componente | Licença | Uso comercial |
| :--- | :--- | :--- |
| Qwen2.5 3B, o modelo de IA padrão | [Qwen Research License](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct/blob/main/LICENSE) | **Não**, só com licença da Alibaba Cloud |
| Qwen2.5 1.5B, usado com pouca RAM | Apache-2.0 | Sim |
| Whisper `base` e `small`, transcrição | MIT | Sim |
| [YOLOX-Nano](https://github.com/Megvii-BaseDetection/YOLOX), detector do Kepler Eyes, baixado no primeiro uso | Apache-2.0, © 2021 Megvii | Sim. O Kepler só executa o modelo, sem modificá-lo |
| [CLIP ViT-B/32](https://github.com/openai/CLIP), reconhecimento aberto do Kepler Eyes, na [conversão ONNX de Xenova](https://huggingface.co/Xenova/clip-vit-base-patch32), baixado no primeiro uso. Os vetores de `src/eyes/vocabulary.npz` saem do modelo de texto dele, e `tools/clip_tokenizer.py` é adaptado do tokenizador original | MIT, © 2021 OpenAI | Sim, mantendo o aviso de copyright e de licença, que está no tokenizador |
| Moondream, descrição de imagens, opcional | Apache-2.0 | Sim |
| Voz `pt_BR-cadu-medium` | Gravações em CC0. [O Piper não licencia as vozes](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) | Confira a versão: cópias antigas partiram de uma voz com restrições |
| Modelos de áudio que acompanham o openWakeWord | CC BY-NC-SA 4.0 | **Não** |
| `kepler.onnx`, palavra de ativação, incluído neste repositório | CC BY-NC-SA 4.0 | **Não**. Treinado com vozes `pt_BR` do Piper (cadu, faber e jeff) e com o openWakeWord |
| `jarvis.onnx`, palavra de ativação alternativa, incluído neste repositório | CC BY-NC-SA 4.0 | **Não**. Treinado com vozes do Piper, uma delas com licença própria (`en_US-lessac`), e com o openWakeWord |

Os modelos `kepler.onnx` e `jarvis.onnx` foram treinados com os dados e os modelos de áudio do openWakeWord, que estão sob CC BY-NC-SA 4.0. Por isso, esses dois arquivos são distribuídos sob a mesma licença, e não sob a do projeto: você pode copiá-los e adaptá-los para fins não comerciais, dando o crédito e mantendo a mesma licença (<https://creativecommons.org/licenses/by-nc-sa/4.0/deed.pt_BR>). O nome "Jarvis" é usado só como palavra de ativação, sem vínculo com os donos da marca.

Outros modelos que você baixar no Ollama têm as próprias licenças.

## Serviços

Pesquisa, mapas, clima, localização e Gemini usam serviços externos, com os próprios termos. Os dados de mapa são © colaboradores do [OpenStreetMap](https://www.openstreetmap.org/copyright), sob a ODbL.

*Levantamento feito em dezembro de 2026 a partir das informações publicadas por cada projeto. Não é aconselhamento jurídico.*
