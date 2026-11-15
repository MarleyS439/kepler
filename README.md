# 🎙️ Assistente Local Inteligente (IA + CAVA + Chromium)

Assistente de inteligência artificial executado localmente no terminal com visualização de ondas sonoras em tempo real via **CAVA**, síntese de voz natural via **Piper**, transcrição via **Whisper**, navegação na web via **Chromium Headless** e **Modo Texto Silencioso**.

---

## 🚀 Como Executar

### 1. No terminal atual:
* **Modo padrão (Voz + CAVA):**
  ```bash
  cd ~/Downloads/voice-assistant
  ./run.sh
  ```
* **Modo Texto Silencioso (Digitação no teclado, sem áudio):**
  ```bash
  ./run.sh --text
  ```
* **Modo Híbrido (Digitação no teclado, respostas faladas com CAVA):**
  ```bash
  ./run.sh --hybrid
  ```
* **Modo Offline (100% local, sem acesso à internet):**
  ```bash
  # Escolhendo interativamente no menu:
  ./run.sh --offline-mode

  # Ou especificando a modalidade diretamente:
  ./run.sh --offline-mode voz       # Microfone ativo + fala com CAVA
  ./run.sh --offline-mode texto     # Digitação e respostas silenciosas
  ./run.sh --offline-mode hibrido   # Teclado + fala com CAVA
  ```

### 2. Em uma janela dedicada no Konsole:
```bash
~/Downloads/voice-assistant/start_terminal.sh
# Suporta também os mesmos parâmetros, ex:
~/Downloads/voice-assistant/start_terminal.sh --offline-mode
```

---

## 🔀 Alternância de Modalidade em Tempo Real
Durante a conversa, basta digitar ou falar:
* `/texto` -> Silencia a voz e passa a responder apenas em texto.
* `/voz` -> Reativa o microfone e as respostas faladas com CAVA.
* `/hibrido` -> Digita pelo teclado e escuta a resposta falada.
* `/offline` -> Desativa conexões de rede em tempo real.
* `/online` -> Reativa ferramentas de internet (pesquisa e clima).
* `/compact` -> Compacta o histórico resumindo fatos essenciais e liberando até 80% dos tokens.
* `/limpar` -> Zera o histórico e o contexto da conversa.
* `/ajuda` -> Exibe a lista de comandos e skills.

---

## 🛠️ Skills Implementadas

| Skill | Descrição | Exemplo de comando / pergunta |
| :--- | :--- | :--- |
| **`browser`** | Pesquisa na web e lê páginas via **Chromium Headless** | *"Pesquise o que é CachyOS"* ou *"Acesse a página do Linux na Wikipédia"* |
| **`weather`** | Consulta previsão do tempo e clima em tempo real | *"Como está o clima em São Paulo hoje?"* |
| **`application`** | Abre, fecha ou lista programas no Linux | *"Abra o Kate"* ou *"Feche o Firefox"* |
| **`filesystem`** | Lista diretórios, lê e busca arquivos no disco | *"Quais arquivos estão na pasta Downloads?"* |
| **`knowledge`** | Base de conhecimento local (**RAG**): estuda pastas inteiras e responde perguntas sobre os documentos | *"Estude a pasta ~/Downloads/estudos"* ou *"O que os arquivos estudados dizem sobre X?"* |
| **`document`** | Lê PDFs (`.pdf`), lê e edita planilhas Excel (`.xlsx`, `.csv`) | *"Leia a página 1 do relatório em PDF"* ou *"Adicione um gasto de R$ 50 na planilha"* |
| **`terminal`** | Consulta CPU, RAM, data/hora e ajusta o volume do áudio | *"Qual o status do computador?"* ou *"Aumente o volume"* |
| **`memory`** | Salva e consulta lembretes e anotações pessoais | *"Anote que tenho reunião amanhã às 15h"* |

---

## 🌊 Visualizador de Ondas Sonoras (CAVA)
Sempre que o assistente sintetiza a fala no modo de voz, o **CAVA** é ativado automaticamente na janela do terminal para projetar as ondas e frequências da voz em tempo real. Ao término da fala, o cursor e o terminal são restaurados imediatamente.
