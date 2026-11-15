# 🎙️ Assistente de Voz Local (IA + CAVA)

Assistente de inteligência artificial executado localmente no terminal com visualização de ondas sonoras em tempo real via **CAVA**, síntese de voz natural via **Piper**, transcrição via **Whisper** e navegação na web via **Chromium Headless**.

---

## 🚀 Como Executar

### 1. Diretamente no terminal atual:
```bash
cd ~/Downloads/voice-assistant
./run.sh
```

### 2. Em uma janela dedicada no Konsole:
```bash
~/Downloads/voice-assistant/start_terminal.sh
```

---

## 🛠️ Skills Implementadas

| Skill | Descrição | Exemplo de comando / pergunta |
| :--- | :--- | :--- |
| **`browser`** | Pesquisa na web e lê páginas via **Chromium Headless** | *"Pesquise o que é CachyOS"* ou *"Acesse a página do Linux na Wikipédia"* |
| **`weather`** | Consulta previsão do tempo e clima em tempo real | *"Como está o clima em São Paulo hoje?"* |
| **`application`** | Abre, fecha ou lista programas no Linux | *"Abra o Kate"* ou *"Feche o Firefox"* |
| **`filesystem`** | Lista diretórios, lê e busca arquivos no disco | *"Quais arquivos estão na pasta Downloads?"* |
| **`terminal`** | Consulta CPU, RAM, data/hora e ajusta o volume do áudio | *"Qual o status do computador?"* ou *"Aumente o volume"* |
| **`memory`** | Salva e consulta lembretes e anotações pessoais | *"Anote que tenho reunião amanhã às 15h"* |

---

## 🌊 Visualizador de Ondas Sonoras (CAVA)
Sempre que o assistente sintetiza a fala (via Piper TTS), o **CAVA** é ativado automaticamente na janela do terminal para projetar as ondas e frequências da voz em tempo real. Ao término da fala, o cursor e o terminal são restaurados imediatamente.
