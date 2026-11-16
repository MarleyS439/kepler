# 🎙️ Assistente Local Inteligente (IA + CAVA + Piper + Ollama)

Assistente de inteligência artificial executado 100% localmente no terminal Linux (CachyOS/Arch/Wayland) com visualização de ondas sonoras em tempo real via **CAVA**, síntese de voz natural neural via **Piper TTS**, transcrição via **Faster-Whisper**, suporte a múltiplos monitores via **KDE Spectacle**, visão computacional e OCR efêmero via **Tesseract / Moondream**, isolamento de rede (**Modo Offline**) e gerenciamento de contexto ativo de documentos.

---

## 🚀 Como Executar

### 1. No terminal atual:
* **Modo padrão (Voz direta + CAVA):**
  ```bash
  cd ~/Downloads/voice-assistant
  ./run.sh
  ```
* **Modo Wake Word Hands-Free ('Hey Jarvis'):**
  ```bash
  ./run.sh --wake
  ```
* **Modo Texto Silencioso (Digitação no teclado, sem áudio):**
  ```bash
  ./run.sh --text
  ```
* **Modo Híbrido (Digitação no teclado, respostas faladas com CAVA):**
  ```bash
  ./run.sh --hybrid
  ```
* **Modo Offline (100% local, ferramentas de rede desativadas):**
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

## 🔀 Comandos e Alternância em Tempo Real

Durante a conversa, você pode digitar ou falar diretamente:
* `/wake on` -> Ativa a escuta sentinela por palavra de ativação ("Hey Jarvis").
* `/wake off` -> Pausa/desativa o Wake Word imediatamente para não ativar sem necessidade.
* `/texto` -> Silencia a voz e passa a responder apenas em texto.
* `/voz` -> Reativa o microfone e as respostas faladas com CAVA.
* `/hibrido` -> Digita pelo teclado e escuta a resposta falada.
* `/offline` -> Desativa conexões de rede em tempo real.
* `/online` -> Reativa ferramentas de internet (pesquisa e clima).
* `/compact` -> Compacta o histórico resumindo fatos essenciais e liberando até 80% dos tokens.
* `/limpar` -> Zera o histórico e o contexto da conversa.
* `/ajuda` -> Exibe a lista completa de comandos e skills disponíveis.

---

## 🛠️ Catálogo de Habilidades (17 Skills)

| Skill | Escopo | Descrição | Exemplo de Comando |
| :--- | :---: | :--- | :--- |
| **`gemini`** | 🌐 Nuvem | Consultor avançado Google Gemini para respostas objetivas, rápidas e factuais quando o modelo local não souber determinar, via API direta ou abertura visual no Chromium com prompt no clipboard | *"Pergunte ao Gemini como funciona X"*, *"Consulte o Gemini sobre a arquitetura do kernel"* |
| **`document`** | 🔒 Local | Lê PDFs (`.pdf`), lê e edita planilhas Excel (`.xlsx`, `.csv`) e mantém os fatos do documento ativos na sessão para perguntas de acompanhamento | *"Leia o PDF termo.pdf"*, *"Quem assinou o contrato?"* |
| **`desktop`** | 🔒 Local | Controle de desktop Wayland (KDE Spectacle), multi-monitores (Monitor 1, 2, Atual ou Todos), análise de tela visual via OCR/VLM, bloqueio de sessão e suspensão | *"Tire um print do monitor 1"*, *"O que tem na minha tela?"*, *"Bloqueie a tela"* |
| **`docker`** | 🔒 Local | Gerenciamento e monitoramento de containers Docker locais (`ps`, `stats`, `start`, `stop`, `restart`) | *"Quais containers estão rodando?"*, *"Como está o consumo de RAM dos containers?"* |
| **`ports`** | 🔒 Local | Mapeamento de portas e sockets de rede via `ss` e `lsof` (portas em escuta, identificação de processos/PIDs ouvintes e conexões ativas) | *"Quem está usando a porta 11434?"*, *"Quais portas estão abertas no PC?"* |
| **`vision`** | 🔒 Local | Interpretação e OCR de imagens locais (`.png`, `.jpg`, `.webp`) com Tesseract e modelo VLM efêmero (Moondream) com descarregamento imediato de VRAM | *"Analise o print erro.png"*, *"O que cada imagem nesta pasta mostra?"* |
| **`timer`** | 🔒 Local | Temporizadores, alarmes e Pomodoro assíncronos em segundo plano sem travar a conversa, com som e notificação visual | *"Coloque um timer de 15 minutos para o café"*, *"Status do timer"* |
| **`network`** | 🔒 Local | Diagnóstico de rede, IP local e público, latência via ping e status da conexão Wi-Fi via `nmcli` | *"Qual é o meu IP?"*, *"Como está a latência do ping?"*, *"Qual rede Wi-Fi estou conectado?"* |
| **`clipboard`**| 🔒 Local | Manipulação nativa da área de transferência Wayland (`wl-copy`/`wl-paste`) | *"Copie a resposta para o clipboard"*, *"O que está copiado na minha área de transferência?"* |
| **`notify`** | 🔒 Local | Envio de notificações visuais no desktop Linux via `notify-send` | *"Me avise na tela quando o script terminar"* |
| **`filesystem`**| 🔒 Local | Leitura, escrita e inventário recursivo de arquivos com travas rígidas de segurança no diretório do usuário | *"Crie um script python em ~/Downloads"*, *"Liste a pasta Documentos"* |
| **`terminal`** | 🔒 Local | Diagnóstico de hardware, uso de CPU e RAM, status de serviços systemd (`systemctl status ollama`), volume e data/hora | *"Qual o status da memória RAM?"*, *"Aumente o volume para 80%"* |
| **`application`**| 🔒 Local | Abertura, fechamento e listagem de aplicativos instalados no sistema | *"Abra o Kate"*, *"Feche o Firefox"* |
| **`memory`** | 🔒 Local | Armazenamento e consulta de lembretes e notas mentais pessoais | *"Lembre-me de enviar o relatório às 17h"*, *"Quais são minhas notas?"* |
| **`knowledge`**| 🔒 Local | Base de conhecimento local (**RAG**) com indexação léxica e BM25 puro em Python (Zero VRAM) para matérias e apostilas | *"Estude o diretório ~/estudos"*, *"O que os materiais dizem sobre recursão?"* |
| **`browser`** | 🌐 Web | Pesquisa na web via múltiplos provedores e extração de páginas via Chromium headless, com suporte a abertura de links pesquisados diretamente no navegador desktop | *"Pesquise sobre as novidades do Linux 6.12"*, *"Abra o primeiro resultado no navegador"* |
| **`weather`** | 🌐 Web | Consulta de previsão meteorológica em tempo real | *"Como está o tempo em Curitiba hoje?"* |

---

## 📁 Estrutura Padronizada de Diretórios

Todos os dados gerados, notas e arquivos de cache são centralizados e padronizados no diretório do usuário em conformidade com as boas práticas Linux:

```
~/.voice_assistant/
├── scratch/          # Rascunhos rápidos, caches efêmeros e active_document.json
├── screenshots/      # Capturas de tela (KDE Spectacle com suporte a multi-monitores)
├── notes.txt         # Lembretes e notas rápidas do usuário
├── knowledge.json    # Base vetorial/léxica RAG de matérias e estudos
└── gemini.key        # (Opcional) Chave da API do Google Gemini para consultas autônomas
```

A inicialização do assistente realiza a detecção e migração automática e transparente de arquivos legados que estavam soltos na raiz da pasta pessoal (`$HOME`).

---

## ⚡ Engenharia de Otimização e Performance

1. **Roteador Determinístico Instantâneo (Zero-LLM):** Responde comandos comuns como data, hora, volume do áudio e limpeza de terminal em **~0.01 ms** sem consultar o modelo LLM.
2. **Fast-Cache Volátil em Memória:** Armazena respostas de consultas frequentes com TTL inteligente, respondendo em **~0.003 ms**.
3. **Poda Léxica Contextual de Ferramentas:** Filtra o catálogo de schemas enviados ao Ollama reduzindo de 16 ferramentas para 1-2 específicas da intenção do usuário, economizando mais de 80% dos tokens de contexto e eliminando o viés de alucinação de ferramentas.
4. **Gerenciador de Contexto Ativo (`ActiveDocumentManager`):** Quando um documento (PDF, planilha, código ou imagem) é lido, extrai fatos rápidos (nomes, datas, valores, RAs) em RAM e persiste no cache estruturado, respondendo perguntas de acompanhamento de forma cirúrgica.
5. **Sanitização de Fala e Terminal Limpo:** O normalizador de texto converte pontuações, unidades e URLs em fonemas adequados para o sintetizador Piper, removendo marcadores Markdown (`**`) tanto na tela do terminal quanto no áudio gerado.
