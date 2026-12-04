# Kepler: assistente de voz e texto para Linux

Um assistente que roda no seu próprio computador, dentro do terminal. Você fala ou digita em português, e ele responde em texto e em voz, abre programas, lê documentos, pesquisa na web, acha lugares no mapa e controla o sistema.

O modelo de IA ([Ollama](https://ollama.com)), a transcrição ([Faster-Whisper](https://github.com/SYSTRAN/faster-whisper)) e a voz ([Piper](https://github.com/OHF-Voice/piper1-gpl)) são locais. Não precisa de placa de vídeo, de conta nem de chave de API. A internet só é usada nas funções que dependem dela, e `/offline` desliga todas.

```
❯ farmácias perto de mim

✦ Kepler  ⚡ instantâneo
  Farmácias perto de você:
  • Drogaria São Paulo · 180 m · Avenida Paulista 1766
  • Drogasil · 350 m · Rua Pamplona 386 · 07:00-23:00

╭─ Kepler ───────────────────────────────────────────────────────────────╮
│ ❯                                                                      │
╰────────────────────────────────────────────────────────────────────────╯
  híbrido · qwen2.5:3b-instruct · online · contexto 3%   / comandos  Tab completa
```

**Conteúdo:** [Instalação](#instalação) · [Como usar](#como-usar) · [O que ele faz](#o-que-ele-faz) · [Comandos e teclas](#comandos-e-teclas) · [Privacidade e segurança](#privacidade-e-segurança) · [Desempenho](#desempenho) · [Configuração](#configuração) · [Desenvolvimento](#desenvolvimento) · [Licença](#licença)

## Instalação

```bash
curl -fsSL https://raw.githubusercontent.com/MarleyS439/kepler/master/install.sh | bash
```

Ou, a partir do código:

```bash
git clone https://github.com/MarleyS439/kepler.git
cd kepler
./install.sh
```

O instalador mostra o que vai fazer e pede confirmação. Ele instala só o que falta no sistema, usa um Python próprio e cria o comando `kepler` e um item no menu de aplicativos.

| Opção | O que faz |
| :--- | :--- |
| `--dry-run` | Só mostra o que seria feito |
| `--text` | Instala só o modo texto, sem voz nem microfone |
| `--model nome` | Escolhe o modelo do Ollama |
| `--no-model` | Não instala o Ollama nem baixa o modelo |
| `--dir pasta` | Muda a pasta de instalação (padrão: `~/.local/share/kepler`) |
| `--yes` | Não pede confirmação |

Com `curl`, as opções vão no fim: `... | bash -s -- --text`.

### Requisitos

- **Sistema:** Linux com glibc, em x86_64 ou ARM de 64 bits. O instalador conhece os pacotes de Debian, Ubuntu, Fedora, openSUSE, Arch, Void e derivados. Em Alpine e NixOS, use um distrobox.
- **RAM:** com menos de 6 GB, o instalador escolhe um modelo menor (`qwen2.5:1.5b-instruct`) no lugar do `qwen2.5:3b-instruct`.
- **Disco:** cerca de 1,5 GB para o assistente e até 6 GB para o Ollama com o modelo.

> [!NOTE]
> O assistente é usado no dia a dia só no CachyOS com KDE. O instalador ainda não foi testado por completo em outras distribuições. Se algo falhar, abra uma [issue](https://github.com/MarleyS439/kepler/issues) com o nome do sistema e o que ele listou como pendente.

### Opcionais

| Para | Instale |
| :--- | :--- |
| Ler páginas da web e consultar o Gemini sem chave | Chromium, Google Chrome, Brave ou Edge |
| Descrever fotos, além de ler o texto delas | `ollama pull moondream` |
| Capturar a tela fora do KDE | `gnome-screenshot`, `xfce4-screenshooter`, `grim` (Sway, Hyprland) ou `scrot` (X11) |

### Atualizar e remover

Para atualizar, execute o instalador de novo. Notas, conversas e preferências são mantidas.

Para remover, execute `~/.local/share/kepler/uninstall.sh`. Seus dados só são apagados se você confirmar, e o Ollama continua no sistema.

## Como usar

| Comando | Modo |
| :--- | :--- |
| `kepler` | Voz: você fala e ele responde falando. Também dá para digitar |
| `kepler --text` | Texto: digitar e ler, sem áudio |
| `kepler --hybrid` | Híbrido: digitar e ouvir a resposta |
| `kepler --wake` | Espera você dizer "Kepler" antes de ouvir |
| `kepler --offline-mode texto` | Sem internet. Aceita `voz`, `texto` ou `hibrido` |
| `kepler --model nome` | Usa outro modelo instalado no Ollama |
| `kepler "quanto é 15% de 80"` | Responde uma pergunta e encerra. Com `-y`, também fala |

Sem instalar o comando, use `./run.sh` na pasta do projeto com as mesmas opções. `start_terminal.sh` abre o assistente em uma janela própria.

Fale ou escreva naturalmente. Digite `/` para ver os comandos e `Tab` para completar.

A primeira resposta do modelo demora mais, porque ele está sendo carregado na RAM.

## O que ele faz

As habilidades marcadas com 🌐 usam a internet e são desligadas por `/offline`.

| Habilidade | O que faz | Exemplo |
| :--- | :--- | :--- |
| **Informação** | | |
| `browser` 🌐 | Pesquisa na web, lê páginas e abre resultados no navegador | *"Pesquise as novidades do Linux 7"* |
| `maps` 🌐 | Onde você está, lugares por perto, endereços e rotas; abre no Google Maps | *"Como chegar no MASP?"* |
| `weather` 🌐 | Clima atual e previsão dos próximos dias | *"Como está o tempo em Curitiba?"* |
| `gemini` 🌐 | Consulta o Google Gemini quando você pede ou autoriza | *"Pergunte ao Gemini como funciona X"* |
| **Arquivos e estudo** | | |
| `document` | Lê PDF, Word, planilha e texto pelo nome aproximado, sem precisar do formato. Edita planilhas e responde perguntas sobre o documento aberto | *"Analise o termo de aceite que está em Downloads"* |
| `knowledge` | Indexa uma pasta de materiais e responde com base neles | *"Estude o diretório ~/estudos"* |
| `filesystem` | Cria, lê, lista e procura arquivos na sua pasta pessoal | *"Crie um script Python em ~/Downloads"* |
| `vision` | Lê o texto de imagens e, com um modelo visual, descreve o que aparece | *"Analise o print erro.png"* |
| **Dia a dia** | | |
| `timer` | Temporizadores com som e notificação | *"Timer de 15 minutos para o café"* |
| `memory` | Notas e lembretes | *"Quais são minhas notas?"* |
| `media` | Controla música e vídeo de qualquer player | *"Pausa a música"* |
| `clipboard` | Lê e escreve na área de transferência | *"O que está copiado?"* |
| `notify` | Envia notificações na área de trabalho | *"Me mande uma notificação dizendo oi"* |
| **Computador** | | |
| `application` | Abre, fecha e lista programas | *"Abra o Firefox"* |
| `desktop` | Captura e analisa a tela, bloqueia a sessão e suspende. No KDE, escolhe o monitor | *"O que tem na minha tela?"* |
| `terminal` | CPU, RAM, disco, bateria, processos, serviços, volume e comandos | *"Aumente o volume para 80%"* |
| `network` | IP, latência, Wi-Fi e Bluetooth | *"Qual é o meu IP?"* |
| `ports` | Portas abertas e qual programa usa cada uma | *"Quem está usando a porta 11434?"* |
| `docker` | Lista, monitora, inicia e para containers | *"Quais containers estão rodando?"* |

### Mapas e localização

O jeito mais confiável é salvar seu endereço: `/local Rua Exemplo 100, Santos`.

Sem endereço salvo, ele pede permissão uma vez e estima a posição pelas redes Wi-Fi ao redor, com o serviço aberto [BeaconDB](https://beacondb.net). Onde não há cobertura, só se chega à região, e ele avisa em vez de listar lugares errados.

Os dados são do OpenStreetMap, um mapa colaborativo: pode faltar comércio em cidades menores, e não há avaliações nem trânsito.

### Quando ele não sabe responder

Com `/gemini perguntar` ou `/gemini auto`, uma resposta do tipo "não sei" é encaminhada ao Google Gemini. O padrão é `off`.

- **Sem chave de API:** usa a página do Gemini em um navegador invisível, com perfil próprio e sem a sua conta. A página pode mudar, pedir verificação ou limitar o uso.
- **Com chave:** para uso frequente, salve uma chave do Google AI Studio em `~/.voice_assistant/gemini.key`.
- **Limite:** depende de o modelo admitir que não sabe. Uma resposta errada dada com confiança não é detectada.

## Comandos e teclas

| Comando | O que faz |
| :--- | :--- |
| `/texto` `/hibrido` `/voz` | Muda o modo |
| `/wake on\|off` | Espera a palavra "Kepler" antes de ouvir |
| `/online` `/offline` | Libera ou bloqueia as funções de internet, sem perder a conversa |
| `/gemini auto\|perguntar\|off` | O que fazer quando o modelo local não souber |
| `/local endereço\|auto\|apagar` | Onde você está |
| `/modelo [nome]` | Lista ou troca o modelo de IA ✱ |
| `/desempenho [perfil]` | `economico` (padrão), `equilibrado` ou `maximo` ✱ |
| `/tema [nome]` | `kepler`, `ambar`, `matrix`, `dracula`, `nord` ou `claro` ✱ |
| `/nome [novo nome]` | Troca o nome do assistente ✱ |
| `/copiar` | Copia a última resposta |
| `/salvar [arquivo]` | Salva a conversa em Markdown |
| `/doc [limpar]` | Mostra ou fecha o documento aberto |
| `/compact` | Resume a conversa com o modelo, para liberar contexto |
| `/limpar` | Começa uma conversa nova |
| `/status` `/skills` `/ajuda` `/sair` | Estado do computador, habilidades, ajuda e encerrar |

✱ A escolha fica salva.

| Tecla | O que faz |
| :--- | :--- |
| `Tab` | Completa comandos, modelos, temas, caminhos (`~/` ou `@`) e frases prontas |
| `→` | Aceita a sugestão em cinza, tirada do seu histórico |
| `↑` `↓` `Ctrl+R` | Navega e busca no histórico |
| `PgUp` `PgDn` ou roda do mouse | Rola a conversa. `Ctrl+Home` e `Ctrl+End` vão ao começo e ao fim |
| Arrastar o mouse | Seleciona e copia. Com `Shift`, usa a seleção do próprio terminal |
| `Enter` | Envia. Durante a fala, interrompe a voz |
| `Alt+Enter` | Quebra de linha |
| `Shift+Tab` | Alterna entre texto e híbrido |
| `Ctrl+O` `Ctrl+T` | Escolhe o modelo e passa para o próximo tema |
| `Ctrl+C` | Cancela a resposta em andamento. Na linha vazia, encerra |

- A barra de digitação fica sempre visível. O que você enviar durante uma resposta entra em uma fila.
- Ao sair, a conversa volta para o histórico do terminal, até as últimas 4.000 linhas.
- Quando a conversa fica longa, as partes antigas são encurtadas sozinhas, sem usar o modelo: ficam o começo de cada pergunta e de cada resposta.
- Por voz, ele atende por "Kepler". Se você trocar o nome com `/nome`, a palavra de ativação só muda se houver um detector treinado para o nome novo (já existe um para "Jarvis").

## Privacidade e segurança

**O que sai do computador**, sempre só quando a função é usada:

| Função | O que é enviado | Para quem |
| :--- | :--- | :--- |
| Pesquisa e páginas | O texto da busca e o endereço da página | Buscadores e o site visitado |
| Clima | O nome da cidade e as coordenadas dela | OpenStreetMap e Open-Meteo |
| Mapas | O lugar buscado e a sua posição | OpenStreetMap e Photon |
| Localização automática | Identificadores e sinal dos roteadores próximos, sem os nomes das redes | BeaconDB |
| Gemini | Só o texto da pergunta, sem a conversa nem os documentos | Google |
| IP e teste de conexão | Uma consulta do seu IP público e o ping | ipify e o endereço testado |

O áudio do microfone nunca sai do computador. O teste de ping é o único que funciona também com `/offline`, e só se você pedir.

**O que ele pode fazer sozinho:**

- **Autorização:** é sempre digitada, nunca por voz, e vale "não" por padrão. Fechar programas, parar containers, sobrescrever arquivos e apagar notas pedem autorização.
- **Comandos:** só os de leitura rodam sem perguntar. Os destrutivos são bloqueados.
- **Arquivos:** chaves e `.env` são bloqueados. Outros arquivos ocultos pedem autorização.
- **Páginas:** passam por um proxy local que recusa endereços da rede interna. Links que você não escreveu e que não vieram de uma busca pedem autorização.
- **Registro:** as ações sensíveis ficam em `~/.voice_assistant/audit.log`.

**Onde ficam seus dados:**

```
~/.voice_assistant/
├── settings.json     # Tema, modelo, nome, local e outras preferências
├── input_history     # O que você digitou
├── notes.txt         # Notas e lembretes
├── knowledge.json    # Índice dos materiais de estudo
├── conversas/        # Conversas salvas com /salvar
├── screenshots/      # Capturas de tela
├── scratch/          # Arquivos temporários
├── audit.log         # Registro das ações sensíveis
├── gemini-profile/   # Perfil do navegador invisível usado com o Gemini
└── gemini.key        # Opcional: chave da API do Gemini
```

## Desempenho

O projeto foi feito para computadores sem placa de vídeo e com pouca RAM.

- **Respostas instantâneas:** hora, volume, timers, contas, programas, clima, mapas e outros pedidos comuns não passam pelo modelo.
- **Só as ferramentas necessárias:** cada ferramenta enviada ao modelo custa segundos. Perguntas conceituais não enviam nenhuma.
- **Resposta em tempo real:** o texto aparece e a voz começa enquanto o restante ainda é gerado.
- **Memória devolvida:** a voz e a transcrição saem da RAM após 3 minutos parados, e o modelo de IA após 10 minutos ou ao encerrar. Voltam quando você começa a digitar ou falar.

`/desempenho` define quantos núcleos o modelo usa. Medido em um i5-1035G1 (4 núcleos) com `qwen2.5:3b-instruct`:

| Perfil | Núcleos | CPU da máquina | Leitura do pedido | Escrita |
| :--- | :---: | :---: | :---: | :---: |
| `economico` | 2 | 25% | 54 tokens/s | 9,8 tokens/s |
| `equilibrado` | 3 | 37% | 76 tokens/s | 10,6 tokens/s |
| `maximo` | 4 | 49% | 97 tokens/s | 11,6 tokens/s |

Se faltar RAM, use um modelo menor com `/modelo` ou reduza `KEPLER_NUM_CTX` para `4096`. No serviço do Ollama, `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0` também reduzem a memória do contexto.

## Configuração

Quase tudo se ajusta pelos comandos. Estas variáveis de ambiente cobrem o resto:

| Variável | Padrão | Uso |
| :--- | :--- | :--- |
| `OLLAMA_URL` | `http://localhost:11434/api/chat` | Servidor do Ollama |
| `OLLAMA_MODEL` | última escolha ou `qwen2.5:3b-instruct` | Modelo de IA |
| `KEPLER_NUM_CTX` | `8192` | Tamanho do contexto, em tokens |
| `KEPLER_NUM_THREAD` | conforme `/desempenho` | Núcleos usados pelo modelo |
| `KEPLER_KEEP_ALIVE` | `600` | Segundos parado até o modelo sair da RAM |
| `KEPLER_AUDIO_IDLE` | `180` | Segundos parados até a voz e a transcrição saírem da RAM |
| `WHISPER_MODEL_SIZE` | `base` | Modelo de transcrição |
| `WHISPER_LANG` | `pt` | Idioma da transcrição |
| `PIPER_VOICE` | voz Cadu | Arquivo `.onnx` da voz |
| `GEMINI_API_KEY` | nenhuma | Chave do Gemini, no lugar do arquivo `gemini.key` |

## Desenvolvimento

```bash
./install.sh --dir .                              # Prepara o ambiente na própria pasta do projeto
.venv/bin/python -m unittest discover -s tests    # Testes, sem rede e sem modelo
```

```
main.py                   # Argumentos e ciclo da conversa
install.sh  uninstall.sh  # Instalador e desinstalador
piper-worker/             # Programa de voz separado, sob a GPL
src/
├── core/                 # Agente, contato com o Ollama, protocolo de ferramentas e preferências
├── actions/              # Respostas instantâneas, escolha de ferramentas e palavra de ativação
├── audio/                # Microfone, transcrição e voz
├── ui/                   # Tela, barra de digitação, comandos e temas
├── memory/               # Histórico, documento aberto e cache
├── config/               # Configuração e pastas
└── skills/               # Uma pasta por habilidade, mais as regras de segurança
```

Um pedido passa por três etapas, da mais barata à mais cara:

1. `actions/deterministic_router.py` responde na hora se a frase inteira casar com uma regra. *"Que horas são?"* é instantânea; *"que horas são em Tóquio?"* segue adiante.
2. `actions/intent_router.py` escolhe quais ferramentas o modelo vai receber.
3. `core/agent.py` conversa com o modelo, executa as ferramentas e transmite a resposta.

Dois cuidados ao mexer no contato com o modelo:

- **Parâmetros fixos:** o Ollama recarrega o modelo do disco quando `num_ctx` ou `num_thread` mudam entre chamadas. Por isso toda conversa passa por `core/llm.py`.
- **Ferramentas em texto:** o campo `tools` da API não é usado, porque o modelo padrão erra as chamadas e o servidor as descarta em silêncio. `core/tool_calls.py` envia o formato em texto, interpreta a resposta e corrige erros comuns.

Para ensinar outra palavra de ativação, use `scripts/train_wakeword.py`. Ele cria os exemplos com vozes sintéticas e leva alguns minutos:

```bash
.venv/bin/pip install onnx
.venv/bin/python scripts/train_wakeword.py Nome --test-voice voz-que-ficou-fora-do-treino.onnx
```

Para criar uma habilidade, herde de `skills/base.py`, registre em `skills/registry.py`, descreva em `TOOL_BRIEFS` (`config/config.py`) e ensine quando usá-la em `SKILL_RULES` (`actions/intent_router.py`). Se ela usar a internet, inclua em `ONLINE_SKILLS` (`config/config.py`).

## Licença

Software proprietário, © 2026 MarleyS439. Todos os direitos reservados.

Você pode instalar, usar, estudar e modificar para uso pessoal e não comercial. Vender, redistribuir, usar em empresas ou incorporar em outros produtos depende de autorização por escrito. Os termos completos estão em [LICENSE](LICENSE).

A pasta `piper-worker/` é uma exceção: está sob a GPL-3.0-or-later. Bibliotecas, modelos e vozes têm as próprias licenças, listadas em [LICENCAS-DE-TERCEIROS.md](LICENCAS-DE-TERCEIROS.md). O modelo de IA padrão, por exemplo, não permite uso comercial.
