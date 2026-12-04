# 🎙️ Assistente Local Inteligente (Ollama + Whisper + Piper)

Assistente de inteligência artificial executado 100% localmente no terminal Linux com onda da voz em uma linha, síntese de voz natural neural via **Piper TTS**, transcrição via **Faster-Whisper**, suporte a múltiplos monitores no KDE, visão computacional e OCR efêmero via **Tesseract / Moondream**, isolamento de rede (**Modo Offline**) e gerenciamento de contexto ativo de documentos.

---

## 📦 Instalação

```bash
curl -fsSL https://raw.githubusercontent.com/MarleyS439/voice-assistant/master/install.sh | bash
```

Ou, com o projeto já baixado, `./install.sh`. O instalador mostra o que vai fazer e pede confirmação. Depois, abra com `jarvis` ou pelo menu de aplicativos.

| Opção | O que faz |
| :--- | :--- |
| `--text` | Instala só o modo texto, sem voz nem microfone |
| `--model nome` | Escolhe o modelo do Ollama. O padrão depende da sua RAM |
| `--no-model` | Não instala o Ollama nem baixa o modelo |
| `--dir pasta` | Muda a pasta de instalação (padrão: `~/.local/share/voice-assistant`) |
| `--dry-run` | Só mostra o que seria feito |
| `--yes` | Não pede confirmação |

Com `curl`, as opções vão no fim: `... | bash -s -- --text`.

* **Sistemas previstos:** Debian, Ubuntu, Fedora, openSUSE, Arch, Void e derivados, em x86_64 ou ARM de 64 bits. Por enquanto, o uso real foi só no CachyOS. Alpine e NixOS não servem: use um distrobox.
* **Espaço:** cerca de 1,5 GB para o assistente e até 6 GB para o Ollama com o modelo.
* **Atualizar:** execute o instalador de novo. Suas conversas e preferências são mantidas.
* **Remover:** `~/.local/share/voice-assistant/uninstall.sh`. Seus dados só são apagados se você confirmar.
* **Fora do KDE:** a captura de tela pega sempre a tela inteira e usa o programa do seu ambiente (`gnome-screenshot`, `grim`, `xfce4-screenshooter` ou `scrot`).

## 🚀 Como Executar

Instalado, use `jarvis` no lugar de `./run.sh` nos exemplos abaixo.

### 1. No terminal atual:
* **Modo padrão (falar e ouvir):**
  ```bash
  cd ~/Projetos/voice-assistant
  ./run.sh
  ```
* **Modo Wake Word Hands-Free ('Jarvis'):**
  ```bash
  ./run.sh --wake
  ```
* **Modo Texto Silencioso (Digitação no teclado, sem áudio):**
  ```bash
  ./run.sh --text
  ```
* **Modo Híbrido (Digitação no teclado, respostas faladas):**
  ```bash
  ./run.sh --hybrid
  ```
* **Modo Offline (100% local, ferramentas de rede desativadas):**
  ```bash
  # Escolhendo interativamente no menu:
  ./run.sh --offline-mode

  # Ou especificando a modalidade diretamente:
  ./run.sh --offline-mode voz       # Microfone ativo + respostas faladas
  ./run.sh --offline-mode texto     # Digitação e respostas silenciosas
  ./run.sh --offline-mode hibrido   # Teclado + respostas faladas
  ```

### 2. Em uma janela própria:
```bash
~/Projetos/voice-assistant/start_terminal.sh
# Suporta também os mesmos parâmetros, ex:
~/Projetos/voice-assistant/start_terminal.sh --offline-mode
```

---

### 3. Uma pergunta direto do shell
```bash
./run.sh "quanto é 15% de 80"
./run.sh -y "como está o tempo em Curitiba?"   # com resposta falada
```

---

## ⌨️ Comandos, Tab e Atalhos

Digite `/` para abrir o menu de comandos. `/ajuda` mostra a lista completa.

| Comando | O que faz |
| :--- | :--- |
| `/texto` `/hibrido` `/voz` | Muda a modalidade |
| `/wake on\|off` | Espera a palavra "Jarvis" antes de ouvir |
| `/online` `/offline` | Libera ou bloqueia ferramentas de internet (a conversa é mantida) |
| `/gemini auto\|perguntar\|off` | O que fazer quando o modelo local não souber responder (padrão: `off`) |
| `/local endereço\|auto\|apagar` | Onde você está, para buscas por perto e rotas |
| `/modelo [nome]` | Lista ou troca o modelo. A escolha fica salva |
| `/desempenho [perfil]` | Quanto da CPU o modelo usa: `economico` (padrão), `equilibrado` ou `maximo`. A escolha fica salva |
| `/tema [nome]` | `jarvis`, `ambar`, `matrix`, `dracula`, `nord` ou `claro`. A escolha fica salva |
| `/nome [novo nome]` | Troca o nome do assistente. Também por voz: *"mude seu nome para Íris"* |
| `/copiar` | Copia a última resposta |
| `/salvar [arquivo]` | Salva a conversa em Markdown (padrão: `~/.voice_assistant/conversas/`) |
| `/doc [limpar]` | Mostra ou fecha o documento ativo |
| `/status` | CPU, RAM, disco, contexto usado, modelo e Ollama |
| `/skills` | O que o Jarvis sabe fazer |
| `/compact` `/limpar` | Resume com o modelo ou zera a conversa. Quando ela fica longa, as partes antigas são encurtadas sozinhas, sem usar o modelo |

| Tecla | O que faz |
| :--- | :--- |
| `Tab` | Completa comandos, modelos, temas, caminhos (`~/` ou `@`) e frases prontas |
| `→` | Aceita a sugestão em cinza, tirada do seu histórico |
| `↑` `↓` `Ctrl+R` | Navega e busca no histórico, que persiste entre sessões |
| `Shift+Tab` | Alterna entre texto e híbrido |
| `Ctrl+O` | Abre a lista de modelos na barra, com o tamanho de cada um |
| `Ctrl+T` | Passa para o próximo tema. Com `/tema ` + `Tab`, cada tema é mostrado antes de escolher |
| `Alt+Enter` | Quebra de linha |
| `PgUp` `PgDn` ou roda do mouse | Rola a conversa; `Ctrl+Home` e `Ctrl+End` vão ao começo e ao fim |
| Arrastar o mouse | Seleciona e copia. Com `Shift`, usa a seleção do próprio terminal |
| `Ctrl+C` | Cancela só a resposta em andamento; na linha vazia, encerra |
| `Enter` | Durante a fala, interrompe a voz |

A barra de digitação fica sempre visível, em todos os modos, inclusive enquanto você rola a conversa. O que você enviar durante uma resposta entra em uma fila.

A conversa ocupa a tela inteira e guarda as últimas 4.000 linhas. Ao sair, ela volta para o histórico do terminal.

A palavra de ativação por voz é sempre "Jarvis", mesmo com outro nome: o detector foi treinado só para ela.

### Onde você está
O jeito mais confiável é salvar o endereço: `/local Rua Exemplo 100, Santos`. Ele fica em `~/.voice_assistant/settings.json`, que só você pode ler.

Sem endereço salvo, o assistente pede permissão uma vez e estima a posição pelas redes Wi-Fi ao redor, com o serviço aberto [BeaconDB](https://beacondb.net). São enviados os identificadores dos roteadores e a intensidade do sinal, sem os nomes das redes. Onde o BeaconDB não tem cobertura, só se chega à região, e o assistente avisa em vez de listar lugares errados. `/local apagar` esquece o local e a permissão.

Endereços pesquisados e a sua posição são enviados aos serviços do OpenStreetMap. O mapa é colaborativo: pode faltar comércio em cidades menores, e não há avaliações nem trânsito.

### Quando ele não sabe: Gemini
Com `/gemini auto` ou `/gemini perguntar`, uma resposta do tipo "não sei" encaminha a pergunta ao Gemini. Sem chave de API, a consulta usa a página do Gemini em um Chromium headless, com perfil próprio e sem a sua conta. *"Pergunte ao Gemini ..."* funciona em qualquer modo online.

- Só o texto da pergunta é enviado ao Google. Conversa, documentos e resultados de ferramentas ficam no computador.
- A página pode mudar, pedir verificação ou limitar o uso automatizado. Para uso frequente, prefira uma chave do Google AI Studio em `~/.voice_assistant/gemini.key`.
- O encaminhamento depende de o modelo admitir que não sabe. Uma resposta errada dada com confiança não é detectada.

---

## 🛠️ Catálogo de Habilidades (19 Skills)

| Skill | Escopo | Descrição | Exemplo de Comando |
| :--- | :---: | :--- | :--- |
| **`gemini`** | 🌐 Nuvem | Consultor avançado Google Gemini para respostas objetivas, rápidas e factuais quando o modelo local não souber determinar, via API direta ou abertura visual no Chromium com prompt no clipboard | *"Pergunte ao Gemini como funciona X"*, *"Consulte o Gemini sobre a arquitetura do kernel"* |
| **`document`** | 🔒 Local | Lê PDFs (`.pdf`), lê e edita planilhas Excel (`.xlsx`, `.csv`) e mantém os fatos do documento ativos na sessão para perguntas de acompanhamento | *"Leia o PDF termo.pdf"*, *"Quem assinou o contrato?"* |
| **`desktop`** | 🔒 Local | Captura de tela, com escolha do monitor no KDE (Monitor 1, 2, Atual ou Todos), análise de tela visual via OCR/VLM, bloqueio de sessão e suspensão | *"Tire um print do monitor 1"*, *"O que tem na minha tela?"*, *"Bloqueie a tela"* |
| **`docker`** | 🔒 Local | Gerenciamento e monitoramento de containers Docker locais (`ps`, `stats`, `start`, `stop`, `restart`) | *"Quais containers estão rodando?"*, *"Como está o consumo de RAM dos containers?"* |
| **`ports`** | 🔒 Local | Mapeamento de portas e sockets de rede via `ss` e `lsof` (portas em escuta, identificação de processos/PIDs ouvintes e conexões ativas) | *"Quem está usando a porta 11434?"*, *"Quais portas estão abertas no PC?"* |
| **`vision`** | 🔒 Local | Interpretação e OCR de imagens locais (`.png`, `.jpg`, `.webp`) com Tesseract e modelo VLM efêmero (Moondream) com descarregamento imediato de VRAM | *"Analise o print erro.png"*, *"O que cada imagem nesta pasta mostra?"* |
| **`timer`** | 🔒 Local | Temporizadores, alarmes e Pomodoro assíncronos em segundo plano sem travar a conversa, com som e notificação visual | *"Coloque um timer de 15 minutos para o café"*, *"Status do timer"* |
| **`network`** | 🔒 Local | Diagnóstico de rede, IP local e público, latência via ping e status da conexão Wi-Fi via `nmcli` | *"Qual é o meu IP?"*, *"Como está a latência do ping?"*, *"Qual rede Wi-Fi estou conectado?"* |
| **`clipboard`**| 🔒 Local | Manipulação nativa da área de transferência Wayland (`wl-copy`/`wl-paste`) | *"Copie a resposta para o clipboard"*, *"O que está copiado na minha área de transferência?"* |
| **`notify`** | 🔒 Local | Envio de notificações visuais no desktop Linux via `notify-send` | *"Me avise na tela quando o script terminar"* |
| **`media`** | 🔒 Local | Controla música e vídeo de qualquer player (Spotify, Firefox, VLC...) via MPRIS | *"Pausa a música"*, *"O que está tocando?"* |
| **`filesystem`**| 🔒 Local | Leitura, escrita e inventário recursivo de arquivos com travas rígidas de segurança no diretório do usuário | *"Crie um script python em ~/Downloads"*, *"Liste a pasta Documentos"* |
| **`terminal`** | 🔒 Local | Diagnóstico de hardware, uso de CPU e RAM, status de serviços systemd (`systemctl status ollama`), volume e data/hora | *"Qual o status da memória RAM?"*, *"Aumente o volume para 80%"* |
| **`application`**| 🔒 Local | Abertura, fechamento e listagem de aplicativos instalados no sistema | *"Abra o Kate"*, *"Feche o Firefox"* |
| **`memory`** | 🔒 Local | Armazenamento e consulta de lembretes e notas mentais pessoais | *"Lembre-me de enviar o relatório às 17h"*, *"Quais são minhas notas?"* |
| **`knowledge`**| 🔒 Local | Base de conhecimento local (**RAG**) com indexação léxica e BM25 puro em Python (Zero VRAM) para matérias e apostilas | *"Estude o diretório ~/estudos"*, *"O que os materiais dizem sobre recursão?"* |
| **`browser`** | 🌐 Web | Pesquisa na web via múltiplos provedores e extração de páginas via Chromium headless, com suporte a abertura de links pesquisados diretamente no navegador desktop | *"Pesquise sobre as novidades do Linux 6.12"*, *"Abra o primeiro resultado no navegador"* |
| **`maps`** | 🌐 Web | Onde você está, lugares por perto, endereços e rotas (OpenStreetMap, sem chave). Abre a busca ou a rota no Google Maps | *"Farmácias perto de mim"*, *"Como chegar no MASP?"*, *"O que tem por perto?"* |
| **`weather`** | 🌐 Web | Clima atual e previsão para os próximos dias | *"Como está o tempo em Curitiba hoje?"* |

---

## 📁 Estrutura Padronizada de Diretórios

Todos os dados gerados, notas e arquivos de cache são centralizados e padronizados no diretório do usuário em conformidade com as boas práticas Linux:

```
~/.voice_assistant/
├── scratch/          # Rascunhos rápidos, caches efêmeros e active_document.json
├── screenshots/      # Capturas de tela
├── conversas/        # Conversas exportadas com /salvar
├── settings.json     # Tema e modelo escolhidos
├── input_history     # Histórico do que foi digitado (somente você pode ler)
├── notes.txt         # Lembretes e notas rápidas do usuário
├── knowledge.json    # Base vetorial/léxica RAG de matérias e estudos
└── gemini.key        # (Opcional) Chave da API do Google Gemini para consultas autônomas
```

A inicialização do assistente realiza a detecção e migração automática e transparente de arquivos legados que estavam soltos na raiz da pasta pessoal (`$HOME`).

---

## 🧩 Arquitetura

```
main.py                        # Argumentos e loop de conversa
src/
├── core/
│   ├── agent.py               # Decide, executa ferramentas e transmite a resposta (não conhece terminal nem áudio)
│   ├── llm.py                 # Único ponto de contato com o modelo de conversa no Ollama
│   ├── tool_calls.py          # Protocolo de ferramentas em texto e filtro de saída
│   └── settings.py            # Preferências persistentes
├── actions/                   # Roteadores (instantâneo e de intenção), calculadora, wake word, fachada
├── audio/                     # Microfone + Whisper e Piper em streaming
├── ui/                        # Temas, prompt, Tab, comandos e renderização
├── memory/                    # Histórico, documento ativo e cache
└── skills/                    # Uma pasta por habilidade
```

Testes: `.venv/bin/python -m unittest discover -s tests`

---

## ⚡ Como ele fica rápido sem GPU

1. **Parâmetros de carregamento fixos.** O Ollama recarrega o modelo do disco quando `num_ctx` ou `num_thread` mudam entre chamadas, o que custa dezenas de segundos. Por isso toda conversa passa por `core/llm.py`.
2. **Respostas instantâneas.** Hora, volume, timers, notas, contas, apps, portas, Docker, clima e mídia são resolvidos sem o modelo. Os padrões precisam casar com a frase inteira: "que horas são?" é instantânea, "que horas são em Tóquio?" vai para o modelo.
3. **Só as ferramentas necessárias.** Cada schema custa segundos de processamento. Perguntas conceituais não enviam nenhum.
4. **Cache de prefixo.** O system prompt não muda entre turnos, e as ferramentas entram logo antes da pergunta, então o Ollama reaproveita a conversa já processada.
5. **Streaming de ponta a ponta.** O texto aparece e a voz começa enquanto a resposta ainda é gerada.

### Uso da CPU
Medido em um i5-1035G1 (4 núcleos) com `qwen2.5:3b-instruct`:

| Perfil | Núcleos | CPU da máquina | Leitura do pedido | Escrita |
| :--- | :--- | :--- | :--- | :--- |
| `economico` | 2 | 25% | 54 tokens/s | 9,8 tokens/s |
| `equilibrado` | 3 | 37% | 76 tokens/s | 10,6 tokens/s |
| `maximo` | 4 | 49% | 97 tokens/s | 11,6 tokens/s |

### Memória
- **Onda da voz:** calculada do próprio áudio gerado, sem captura de som nem programa externo.
- **Whisper e Piper:** só ficam na RAM enquanto são usados. Saem após 3 minutos parados e voltam enquanto você fala ou o modelo pensa. Trocar para o modo texto os libera na hora.
- **Modelo de linguagem:** sai da RAM após 10 minutos parado e ao encerrar. Começar a digitar ou falar já o traz de volta.
- **Cache de contexto menor (opcional):** no serviço do Ollama, `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0` reduzem a memória do contexto sem diminuir a janela.

### Ferramentas em texto
O campo `tools` da API não é usado. O template do `qwen2.5` no Ollama escreve a ferramenta sem rótulos, o modelo confunde nome com descrição e o servidor descarta a chamada em silêncio. `core/tool_calls.py` envia o schema em JSON, interpreta a resposta e corrige erros comuns.

### Variáveis de ambiente

| Variável | Padrão | Uso |
| :--- | :--- | :--- |
| `OLLAMA_URL` | `http://localhost:11434/api/chat` | Servidor Ollama |
| `OLLAMA_MODEL` | última escolha ou `qwen2.5:3b-instruct` | Modelo |
| `JARVIS_NUM_CTX` | `8192` | Janela de contexto. Reduza para `4096` se faltar RAM |
| `JARVIS_NUM_THREAD` | conforme `/desempenho` | Threads de inferência |
| `JARVIS_KEEP_ALIVE` | `600` | Segundos até o modelo de linguagem sair da RAM |
| `JARVIS_AUDIO_IDLE` | `180` | Segundos até Whisper e Piper saírem da RAM |
| `WHISPER_MODEL_SIZE` | `base` | Modelo de transcrição |
| `PIPER_VOICE` | voz Cadu | Arquivo `.onnx` da voz |

---

## 🛡️ Segurança

- **Shell:** só comandos de leitura rodam sem perguntar. Variáveis, curingas, encadeamento e arquivos ocultos ou sensíveis pedem autorização. Os destrutivos são bloqueados.
- **Arquivos:** chaves e `.env` são bloqueados. Ler ou criar outros arquivos ocultos (`~/.config`, histórico do shell) pede autorização, assim como sobrescrever.
- **Páginas:** toda leitura passa por um proxy local (`skills/safe_proxy.py`) que recusa endereços da rede interna, inclusive em redirecionamentos e recursos da página.
- **Vazamento por URL:** endereços que você não escreveu e que não vieram de uma busca pedem autorização.
- **Autorização:** é sempre digitada, nunca por voz, e vale "não" por padrão. Fechar apps, parar containers e apagar notas também pedem.
- **Offline:** pesquisa, mapas, clima, Gemini e consulta de IP público ficam desligados. Só o teste de ping, se você pedir, sai da máquina.
- **Auditoria:** `~/.voice_assistant/audit.log`.
