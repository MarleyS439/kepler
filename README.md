<img src="assets/icons/themes/breeze/apps/48/kepler.png" width="96" align="right" alt="">

# Kepler: assistente de voz e texto para Linux

Um assistente que roda no seu próprio computador, no terminal ou em uma janela do KDE Plasma. Você fala ou digita em português, e ele responde em texto e em voz, abre programas, lê documentos, pesquisa na web, acha lugares no mapa e controla o sistema.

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
  híbrido · qwen2.5:3b-instruct · online · v1.3.1   / comandos  Tab completa
```

**Site:** [marleys439.github.io/kepler](https://marleys439.github.io/kepler/) · **Segurança:** [SECURITY.md](SECURITY.md)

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

O instalador mostra o que vai fazer e pede confirmação. Ele instala só o que falta no sistema, usa um Python próprio e cria os comandos `kepler` e `kp` e um item no menu de aplicativos. No KDE Plasma, instala também a janela, o ícone na bandeja e o `kp:` do KRunner.

| Opção | O que faz |
| :--- | :--- |
| `--dry-run` | Só mostra o que seria feito |
| `--text` | Instala só o modo texto, sem voz nem microfone |
| `--model nome` | Escolhe o modelo do Ollama |
| `--no-model` | Não instala o Ollama nem baixa o modelo |
| `--no-desktop` | Não instala a janela do KDE Plasma |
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
| Ler páginas da web e abrir o Gemini na tela | Chromium, Google Chrome, Brave ou Edge |
| Descrever fotos, além de ler o texto delas, e a cena da câmera no Kepler Eyes. O `qwen2.5vl:3b` fala português e cabe em máquinas modestas; o `moondream` (mais leve, só inglês) serve de alternativa, com a pergunta e a descrição traduzidas. O Kepler usa o melhor que achar instalado | `ollama pull qwen2.5vl:3b` |
| Kepler Eyes (a webcam reconhece objetos) | `ffmpeg` e uma webcam |
| Reconhecer músicas | `songrec` (no Arch: `sudo pacman -S songrec`) |
| Capturar a tela fora do KDE | `gnome-screenshot`, `xfce4-screenshooter`, `grim` (Sway, Hyprland) ou `scrot` (X11) |

### Atualizar e remover

Para atualizar, execute o instalador de novo. Notas, conversas e preferências são mantidas.

Para remover, execute `~/.local/share/kepler/uninstall.sh`. Seus dados só são apagados se você confirmar, e o Ollama continua no sistema.

## Como usar

### No terminal

`kp` é um atalho de `kepler`: os dois aceitam os mesmos argumentos.

| Comando | Modo |
| :--- | :--- |
| `kepler` | Voz: você fala e ele responde falando. Também dá para digitar |
| `kepler --text` | Texto: digitar e ler, sem áudio |
| `kepler --hybrid` | Híbrido: digitar e ouvir a resposta |
| `kepler --wake` | Espera você dizer "Kepler" antes de ouvir |
| `kepler --offline-mode texto` | Sem internet. Aceita `voz`, `texto` ou `hibrido` |
| `kepler --model nome` | Usa outro modelo instalado no Ollama |
| `kp quanto é 15% de 80` | Responde uma pergunta e encerra. Com `-y`, também fala |
| `kp /status` | Executa um dos [comandos](#comandos-e-teclas) e encerra |
| `git diff \| kp resuma as mudanças` | Responde com base na saída de outro programa |
| `kp explique recursão > resposta.md` | Grava só o texto da resposta |

Use aspas se a pergunta tiver `?`, `*` ou outros símbolos que o seu shell interpreta.

Sem instalar o comando, use `./run.sh` na pasta do projeto com as mesmas opções. `start_terminal.sh` abre o assistente em uma janela própria.

Fale ou escreva naturalmente. Digite `/` para ver os comandos e `Tab` para completar.

A primeira resposta do modelo demora mais, porque ele está sendo carregado na RAM.

### No KDE Plasma

Abra o Kepler pelo menu de aplicativos ou com `kepler --desktop`. A janela tem tudo o que o terminal tem, com as cores do seu sistema, e aceita arquivos arrastados.

- **Respostas formatadas:** na janela, o Kepler responde em Markdown quando isso ajuda a leitura: listas para passos, **negrito** no essencial, `código` para comandos e caminhos (com fundo), tabelas com bordas para comparar opções, citações destacadas e blocos de código com as cores da linguagem e botão de copiar. Blocos com mais de 25 linhas aparecem recolhidos (**Mostrar tudo**), e dois botões quebram as linhas longas e numeram as linhas; a escolha fica guardada. O balão de voz mostra a mesma formatação, e a fala e as notificações leem só o texto. Por segurança, HTML e imagens nunca são carregados. No terminal, as respostas continuam em texto simples.
- **Links e caminhos clicáveis:** endereços (`https://…`) e caminhos de arquivos e pastas (`~/Downloads/doc.pdf`, `/home/…`) citados na resposta viram links. Na janela, um clique abre o site, a pasta ou o arquivo com o programa padrão; programas, scripts e atalhos `.desktop` nunca são executados por um link: abre a pasta onde estão, com o item selecionado. No terminal, viram hyperlinks (Ctrl+clique) em terminais que os aceitam, como Kitty, WezTerm, foot e GNOME Terminal; no Konsole, ligue **Configurações → Editar perfil → Mouse → Diversos → Permitir sequências de escape para links**.
- **Fila de mensagens:** pode escrever enquanto ele responde. A mensagem entra numa fila acima da barra de digitação e é enviada quando a resposta termina, voz incluída. Cada item pode ser editado (lápis, ou clique duplo) ou tirado da fila, e enquanto você edita nada sai da fila. **Parar** cancela só a resposta atual, e a fila continua; **Nova conversa** e **Excluir** limpam a fila.
- **Bandeja:** ao fechar a janela, ele continua na bandeja. Clique no ícone para abrir ou esconder e use o botão do meio para falar. O botão direito mostra as outras opções.
- **Palavra de ativação:** ligue em Configurações → Voz e fala, ou no menu da bandeja, e diga "Kepler" mesmo com a janela fechada. Um balão no canto da tela mostra o que ele ouviu e a resposta.
- **KRunner:** aperte `Alt+Espaço` e digite `kp:` seguido do pedido, como `kp: timer de 10 minutos`. A resposta aparece em um balão no alto da tela, onde dá para continuar perguntando.
- **Habilidades:** mostra o que cada uma pode fazer e deixa escolher entre *livre*, *perguntar* e *desligada*, para a habilidade inteira ou para cada ação.
- **Conversas guardadas:** a página com o relógio lista as conversas anteriores, com busca pelas perguntas. Clique numa delas para continuar de onde parou. Apagar uma pede confirmação.
- **Tela inicial:** com a conversa vazia, ele cumprimenta pelo seu nome conforme a hora e, com o KTasks ligado, mostra o cartão **Hoje no KTasks**. Embaixo, **Que tal…** sorteia seis ideias entre dezenas de exemplos, uma de cada assunto, só com as que funcionam agora (sem internet, as que precisam dela ficam de fora); **Outras ideias** sorteia de novo.
- **O que posso pedir:** na barra lateral ou na tela inicial, a lista completa de exemplos por assunto (seu dia, informação, lugares, computador, arquivos, mídia, criar, conversa), com busca. Clicar envia; os que terminam em "…" vão para a caixa de digitar. No terminal, `/examples`. Cada exemplo é conferido com o modelo de verdade antes de entrar na lista.
- **Mensagens e ferramentas:** cada resposta mostra o horário, e uma linha separa os dias ("Hoje", "Ontem", a data), também nas conversas reabertas. Enquanto ele trabalha, a própria conversa mostra cada etapa e há quanto tempo (*Consultando a memória… 3s*, *Escolhendo o caminho… 12s*, *Analisando o resultado… 8s*), e uma investigação pode encadear várias ferramentas em sequência antes da resposta final. Ao passar o mouse sobre uma pergunta sua aparecem o horário e os botões de copiar e de **editar e reenviar**, que põe o texto de volta na caixa de digitação. As ferramentas usadas aparecem pelo nome e ícone da habilidade e pelo que fizeram (*KTasks · Resumir o dia*), com um selo de sucesso ou erro; várias seguidas formam um grupo que abre ao clicar. Alguns avisos trazem um botão, como **Tentar de novo** ou **Voltar ao Claude agora**.
- **Buscar e navegar:** `Ctrl+F` busca na conversa (Enter vai ao próximo resultado, Shift+Enter ao anterior). Rolando para reler, um botão avisa quantas respostas novas chegaram; `Ctrl+End` volta ao fim.
- **Barra de digitação:** o nome do modelo, no canto, abre a escolha entre os modelos locais e os serviços na nuvem. O anel ao lado mostra quanto do contexto a conversa ocupa e, ao clicar, de onde vêm os tokens, com os botões de resumir e de nova conversa. O modo de conversa (texto, híbrido ou voz) fica ao lado do microfone.
- **Atalhos:** `F1` ou o menu ⋮ mostram as teclas da janela e as ações rápidas mais usadas.
- **Barra lateral:** arraste a borda com o mouse para deixá-la da largura que quiser; soltando estreita demais, ela recolhe e fica só com os ícones. Duplo clique na borda ou o botão no rodapé da barra alternam. A barra e a página se movem juntas, e a largura escolhida fica guardada.
- **Raciocínio:** com um modelo que raciocina (`/thinking on`), o que ele pensa aparece num bloco à parte, aberto enquanto ele pensa e recolhido ao terminar, com quanto tempo levou. Um clique abre ou fecha, e a última escolha vale para os próximos. O bloco tem altura limitada e rola sozinho, então um raciocínio longo não empurra a conversa.
- **Kepler Eyes:** a página com a câmera, na barra lateral, liga os olhos e mostra o que eles reconhecem, o consumo de CPU e memória e, se você quiser, a imagem em tons de cinza com as caixas do que foi reconhecido. Dela também saem os pedidos de descrever a cena e de ler um texto. O botão **Olhos** da conversa liga e desliga sem sair dela.
- **Notificações:** saem com o nome e o ícone do Kepler (antes o Plasma mostrava "notify-send" com um ícone de documento vazio). As de resposta pronta têm o botão **Abrir**, e as de temporizador têm **Mais 5 minutos** e **Dispensar**.
- **Continuar, refazer e resumir:** abaixo da última resposta há botões para pedir o resto de uma resposta que parou antes do fim, para responder de novo a mesma pergunta e para resumir uma resposta longa.
- **Avaliar as respostas:** os botões de resposta boa e ruim ficam abaixo de cada resposta (ou no balão). A página **Funcionamento** mostra as falhas e exporta um relatório.
- **Excluir a conversa:** no menu ⋮, no alto da janela.
- **Configurações:** divididas em Conversa, Inteligência, Conexões e Sistema. Cada categoria mostra o estado dela numa linha e abre os seus ajustes; os campos de chaves e contas só aparecem quando você pede para adicionar. Em **Memória** você vê e apaga o que ele anotou sobre você.
- **Início automático:** em Configurações → Janela e bandeja. O modelo de IA só vai para a memória quando você usar.

Para criar um atalho de teclado, abra Configurações do Sistema → Teclado → Atalhos, adicione o Kepler e escolha a tecla de "Falar agora" ou "Nova conversa". Pela linha de comando há `kepler --desktop --listen`, `--toggle`, `--ask "pergunta"`, `--quit` e outras opções (`kepler --desktop --help`).

## O que ele faz

As habilidades marcadas com 🌐 usam a internet e são desligadas por `/offline`.

| Habilidade | O que faz | Exemplo |
| :--- | :--- | :--- |
| **Informação** | | |
| `browser` 🌐 | Pesquisa na web, lê páginas e abre resultados no navegador. Quando o modelo local admite que não sabe a resposta, ele pesquisa sozinho e responde com o resultado (desligue com `KEPLER_WEB_FALLBACK=0`) | *"Pesquise as novidades do Linux 7"* |
| `maps` 🌐 | Onde você está, lugares por perto, endereços e rotas; abre no Google Maps | *"Como chegar no MASP?"* |
| `news` 🌐 | Últimas notícias, por assunto, tema ou site; conta mais sobre uma delas e abre sites de notícia | *"Quais são as últimas notícias?"*, *"Fala mais sobre a segunda"*, *"Abre o G1"* |
| `weather` 🌐 | Clima atual e previsão dos próximos dias. Sem cidade, usa o local salvo com `/location` | *"Como está o tempo em Curitiba?"* |
| `gemini` 🌐 | Consulta o Google Gemini quando você pede. Usa o mesmo modelo escolhido para o cérebro na nuvem (que se atualiza quando o Google tira um do ar) e mostra a causa real de uma falha | *"Pergunte ao Gemini como funciona X"* |
| **Arquivos e estudo** | | |
| `document` | Lê PDF, Word, planilha e texto pelo nome aproximado, sem precisar do formato. Edita planilhas e responde perguntas sobre o documento aberto | *"Analise o termo de aceite que está em Downloads"* |
| `knowledge` | Estuda uma pasta de materiais (até 300 arquivos e PDFs de até 400 páginas) e responde com base neles. Os trechos certos também acompanham as perguntas sozinhos, pela [memória](#memória) | *"Estude o diretório ~/estudos"* |
| `filesystem` | Cria, lê, lista, procura e **edita** arquivos na sua pasta pessoal: a edição troca só o trecho pedido, guarda uma cópia de segurança da versão anterior e mostra o diff; arquivos inteiros de código cabem na leitura, para análise e correção | *"Crie um script Python em ~/Downloads"*, *"Analise o main.py e corrija a função soma"* |
| `vision` | Lê o texto de imagens e, com um modelo visual, descreve o que aparece | *"Analise o print erro.png"* |
| **Dia a dia** | | |
| `timer` | Temporizadores com som e notificação | *"Timer de 15 minutos para o café"* |
| `ktasks` | Integração com o [KTasks](https://github.com/MarleyS439/ktasks): resumo do dia (rotina, tarefas e agenda do KOrganizer), tarefas pendentes, rotina de um dia e criação de tarefas. O diário fica de fora. Ligue com `/ktasks on` ou em Configurações → Internet e integrações | *"Como está meu dia?"*, *"Minha rotina de amanhã"*, *"Crie a tarefa pagar boleto amanhã às 9h"* |
| `nextcloud` 🌐 | Cria, lista e conclui tarefas, e cria e lista eventos na sua agenda. Conecte com `/nextcloud` | *"Marque dentista sexta às 15h"* |
| `memory` | Notas e lembretes | *"Quais são minhas notas?"* |
| Preferências | Lembra o que você pedir em todas as conversas, como o estilo de resposta ou os programas que usa. Veja com `/preferences` | *"Lembre que eu prefiro respostas em tópicos"* |
| Instruções personalizadas | Ajusta estilo, profundidade e formato em todas as conversas com `/prompt` ou Configurações → Você e o assistente | *"Seja mais detalhado e explique o porquê"* |
| `song` 🌐 | Reconhece a música que está tocando no computador ou no ambiente (TV, rádio, celular), de graça e sem chave. Com um player tocando, responde pelo player, sem internet | *"Que música é essa?"*, *"Quem canta essa?"* |
| `image` 🌐 | Gera imagens a partir de uma descrição, de graça: pela Cloudflare (FLUX.1) com uma conta gratuita, ou pelo Pollinations sem conta. A imagem aparece na conversa e fica em `~/Imagens/Kepler` | *"Gere uma imagem de um farol na tempestade"*, *"Faz outra"*, *"Agora em estilo aquarela"* |
| `plot` | Desenha gráficos interativos na conversa: funções de x, com derivada e integral, barras com valores e cenas 3D (formas, superfícies e curvas). No terminal, em braille | *"Plote x² - 2x de 0 a 10 com a derivada"* |
| `media` | Controla música e vídeo de qualquer player | *"Pausa a música"* |
| `clipboard` | Lê e escreve na área de transferência | *"O que está copiado?"* |
| `notify` | Envia notificações na área de trabalho | *"Me mande uma notificação dizendo oi"* |
| **Computador** | | |
| `application` | Abre, fecha e lista programas | *"Abra o Firefox"*, depois *"agora fecha"* |
| `desktop` | Captura e analisa a tela, bloqueia a sessão e suspende. Sem dizer qual monitor, você escolhe a área com a seleção do Spectacle (Esc cancela); dizendo (*"a tela do notebook"*, *"o monitor da direita"*, *"o externo"*, *"todas"*), uma moldura aparece por um instante nele antes da captura. A janela mostra a captura no cartão da habilidade | *"O que tem na minha tela?"*, *"Quais monitores estão conectados?"* |
| `terminal` | CPU, RAM, disco, bateria, processos, serviços, volume e comandos. Consultas de leitura, como `git status`, `git branch`, `git log`, `git diff`, `ls` e `cat`, rodam sem pedir autorização; escrever, apagar, instalar ou mexer em branches continua pedindo | *"Aumente o volume para 80%"*, *"Quais são as branches do repositório?"* |
| `network` | IP, latência, Wi-Fi e Bluetooth | *"Qual é o meu IP?"* |
| `ports` | Portas abertas e qual programa usa cada uma | *"Quem está usando a porta 11434?"* |
| `docker` | Lista, monitora, inicia e para containers | *"Quais containers estão rodando?"* |
| `eyes` | **Kepler Eyes:** a webcam reconhece objetos ao vivo, descreve a cena, diz o que a pessoa está fazendo, lê textos e aprende objetos que você mostra. Ligue com `/eyes on` ou *"ligue os olhos"* | *"O que você está vendo?"*, *"O que estou segurando?"*, *"Descreva o que você vê"*, *"O que estou fazendo?"*, *"Guarde isto como minha caneca"*, *"Leia o que estou mostrando"* |

### Memória

O Kepler aprende com o uso, sem gastar processamento: nenhum modelo extra, nenhuma chamada a mais ao modelo de IA. Tudo fica num banco SQLite com busca de texto (FTS5, o mesmo BM25 dos buscadores, escrito em C) em `~/.voice_assistant/memoria.db`, e uma busca leva menos de 1 ms.

- **O que você conta:** *"eu uso o Neovim"*, *"meu servidor de casa é o 192.168.0.50"*, *"prefiro respostas curtas"*. Fica guardado com as suas palavras. O modelo de IA nunca escreve na memória, então ela não guarda nada inventado.
- **O que já conversaram:** as perguntas e respostas de outros dias. As que usaram a internet, a tela ou a área de transferência ficam de fora, para nenhuma página plantar memórias.
- **O que ele leu:** os trechos dos últimos 60 arquivos abertos e das pastas estudadas.
- **Quando entra:** a cada pergunta, só o que tem bastante a ver com ela (no máximo uns 500 tokens) vai junto, e aparece como **Memória** entre as habilidades usadas, com o que foi lembrado. Se uma anotação já responde, ele responde direto, sem consultar o computador à toa: *"qual o IP do meu servidor de casa?"* sai em uns 5 s, em vez de 20.
- **Correções:** *"não, é a 8097"* ou *"errado"* logo depois de uma resposta tiram ela da memória e guardam a correção, que passa a valer o dobro. Avaliar uma resposta como ruim também a tira da memória.
- **Você controla:** `/memory` (ou *"o que você lembra sobre mim?"*) mostra o que ele anotou; `/memory delete N` esquece uma anotação, *"esquece isso"* esquece a última conversa e `/memory clear` esquece tudo, menos as pastas estudadas. Apagar uma conversa apaga o que veio dela, e `/conversations off` desliga o aprendizado também.

A busca é por palavras, com plurais e flexões: *"backup"* não acha *"cópia de segurança"*. Ela precisa cobrir mais da metade das palavras da pergunta (duas em comum, no mínimo; uma palavra rara basta para as anotações), e conversas com mais de 90 dias pesam metade. Um trecho que apenas divide uma palavra comum com a pergunta fica de fora: memória é socorro para o que já foi dito, e não enfeite para resposta sem relação.

### Personalizar o jeito de responder

O prompt padrão fica em `src/config/config.py`, na função `build_system_prompt`: ele define as regras de ferramentas, segurança, data, modo offline e o formato Markdown da janela. Para mudar estilo, profundidade ou formato sem mexer nelas, use `/prompt <texto>` (ou **Configurações → Você e o assistente → System prompt**), por exemplo:

- `/prompt Responda com mais detalhes, explique o porquê e dê exemplos quando o assunto exigir.`
- `/prompt Use listas curtas e tópicos em vez de parágrafos longos.`

As instruções ficam em `~/.voice_assistant/settings.json` (até 4.000 caracteres), entram em todas as conversas, valem a partir da próxima pergunta e são passadas ao modelo como parte do system prompt. `/prompt view` mostra as atuais; `/prompt clear` volta ao padrão. Elas valem para estilo e formato, mas não substituem as regras de ferramentas, autorização e privacidade.

### KTasks

Com `/ktasks on`, a frase *"ativar integração com o KTasks"* ou a chave em Configurações → Internet e integrações, o Kepler passa a usar o KTasks como central do dia:

- **Lê** tarefas, listas, a rotina (com o que você marcou como feito ou pulado) e os calendários do KOrganizer que o KTasks mostra. A leitura é direta no banco do KTasks, aberto **só para leitura**. O **diário nunca é lido**: nenhuma consulta toca nas tabelas dele.
- **Resume o dia** num cartão, na janela: progresso da rotina, o que está acontecendo agora ou o próximo compromisso, e uma linha do tempo colorida (verde feito, azul agora, laranja passou sem ser feito ou prioridade alta, vermelho atrasada). No terminal e na voz, numa linha (*"Hoje no KTasks: 7 blocos de rotina e 2 tarefas (1 atrasada)."*), diz o que está acontecendo agora ou o próximo compromisso e daqui a quanto tempo, e marca na rotina o que já passou sem ser feito. Para amanhã, diz a que horas o dia começa e termina.
- **Cria** tarefas pelo próprio KTasks (`ktasks --add`), que cuida da sincronização com o Nextcloud. O Kepler resolve a data antes ("sexta às 15h" vira `2026-12-11 15:00`) para os dois entenderem o mesmo, e confirma lendo a tarefa criada. Repetições como *"academia toda segunda às 7h"* ficam com o leitor do KTasks. Se o KTasks estiver fechado, ele abre na bandeja.
- **Ainda não conclui** tarefas: o KTasks só recebe tarefas novas de outros programas, e mexer no banco com ele aberto estragaria a sincronização. O Kepler diz qual tarefa marcar e abre o app se você pedir.
- Ligada, os pedidos de tarefas e agenda vão para o KTasks, e "me lembre de..." vira tarefa nele. Para usar o Nextcloud direto, cite-o na frase (*"minhas tarefas no Nextcloud"*). Desligada, tudo volta como antes.

O banco é procurado em `~/.local/share/ktasks/ktasks.db`; outro caminho vai em `KTASKS_DB`.

### Kepler Eyes

Com `/eyes on`, a frase *"ligue os olhos"*, o botão **Olhos** da conversa ou a página **Kepler Eyes** da janela, o Kepler passa a enxergar pela webcam:

- **Ao vivo:** um detector pequeno (YOLOX-Nano, 3,6 MB) reconhece 80 tipos de objeto, como pessoa, celular, copo, livro, teclado, garrafa e cadeira, e conta quantos há. *"O que você está vendo?"* responde na hora, sem passar pelo modelo de IA: *"Estou vendo uma pessoa e dois celulares."*
- **Leve:** a câmera é lida no formato dela mesma (YUYV), que o ffmpeg só repassa (0,7% de um núcleo, contra 2,7% pedindo cinza). O detector usa o cinza, que é um byte de cada pixel, a 4 quadros por segundo, e só é analisada quando algo se mexe (ou a cada 2,5 s com algo à vista, para confirmar). O detector roda em outro processo, com prioridade baixa e um núcleo. No i5-1035G1, parado, ele usa uns 4% de um núcleo e 80 MB de RAM; com movimento ou com a imagem aberta, 7 a 12%. Um objeto só entra ou sai da lista depois de aparecer em duas de três análises, para não piscar.
- **O que você mostra:** *"o que estou segurando?"*, *"veja o que estou exibindo"* ou, com os olhos ligados, *"o que é isso?"* vão primeiro para o reconhecimento aberto: o [CLIP](https://github.com/openai/CLIP) compara o centro da imagem com mais de 600 nomes de objetos e responde em menos de um segundo (*"Parece uma caneca, ou talvez um copo."*). Ele só é carregado no primeiro pedido e sai da memória (uns 480 MB) depois de 2 minutos sem uso, então os olhos ligados continuam leves. O modelo dele (352 MB) é baixado em segundo plano no primeiro pedido, e até lá responde o modelo visual. Para acrescentar nomes, edite `src/eyes/vocabulary.tsv` e rode `tools/clip_vocabulary.py`.
- **Ensine objetos seus:** mostre algo à câmera e diga *"guarde isto como minha caneca"* ou *"isto é meu crachá"*. O Kepler guarda **só o vetor do CLIP e o rótulo** (nenhuma imagem, no seu `~/.voice_assistant/`), reaproveitando o modelo já carregado. Depois, *"o que é isso?"* reconhece o que você ensinou, com prioridade sobre os nomes genéricos (*"Parece minha caneca."*). *"O que você aprendeu a reconhecer?"* lista, e *"esqueça minha caneca"* apaga.
- **Quando o CLIP não tem certeza:** o pedido vai para o modelo visual, porque o detector não conhece cadernos, canetas, remédios e muitos outros objetos (antes ele chutava "celular"). O modelo visual descreve a imagem, o Kepler pega dessa descrição o objeto que você segura e responde em português: *"Parece uma caneta azul."* Quando o modelo só fala inglês (como o `moondream`), a descrição vem em inglês (*"holding a blue pen"*) e o Kepler a traduz; os objetos mais comuns têm nome fixo em português, porque modelos pequenos traduzem mal nomes soltos ("pen" virava "pena"), e os outros vão com o nome em inglês entre parênteses.
- **Tela ou câmera:** pedidos que falam de tela, monitor, janela ou área de trabalho (*"o que está exibindo na tela?"*) vão para a captura de tela e nunca para a webcam; os que falam de câmera, webcam ou olhos nunca vão para a tela.
- **O modelo sabe o que os olhos veem:** com eles ligados, cada pergunta ao modelo leva uma nota curta com o que a câmera vê agora, sem entrar no histórico nem desfazer o cache. Assim *"essa pessoa de camiseta preta sou eu"* ou *"seus olhos estão ligados?"* recebem respostas certas, mesmo que a conversa tenha dito antes que estavam desligados. Com os olhos ligados, *"o que eu estou fazendo?"* e *"o que essa pessoa está fazendo?"* pedem ao modelo visual uma frase sobre a ação (a partir de um único quadro).
- **Desligados, ele oferece ligar:** um pedido para ver com os olhos desligados não é recusado. O Kepler pergunta *"Quer que eu ligue a câmera para ver?"*, e um *"sim"* liga e já responde (uns 2 s para *"o que você está vendo?"*).
- **Sob demanda:** *"descreva o que você vê"* manda um quadro **em cores** (convertido só nessa hora) para o modelo visual, que descreve a cena; com um modelo que fala português (`qwen2.5vl`) a resposta já vem em português, sem tradução. A primeira descrição leva mais tempo (carrega o modelo) e as seguintes são rápidas, e ele sai da memória 2 minutos depois (`KEPLER_EYES_VLM_KEEP`). *"Leia o que estou mostrando"* lê o texto de um papel com o Tesseract.
- **Perguntas sobre você:** *"qual a cor do meu cabelo?"*, *"estou de óculos?"*, *"estou acenando?"* ou *"como você me vê?"* vão com a pergunta exata para o modelo visual, que responde olhando o quadro atual. Desligados, ele oferece ligar a câmera e responde à mesma pergunta depois do *"sim"*.
- **Foto e retrato:** *"tire uma foto minha"* salva uma foto em `Imagens/Kepler` (só você pode abrir), porque você pediu. *"Me descreva e gere uma imagem de como você me vê"* descreve você pela câmera e gera a imagem a partir dessa descrição.
- **Ler o que você mostra:** *"leia o que estou mostrando"* tenta primeiro o OCR, que é rápido; quando ele não acha texto (papel torto, pouca luz, a resolução da webcam), o modelo visual lê.
- **Estável:** se o processo cair, ele volta sozinho (até 3 vezes em 2 minutos). Com a câmera ocupada por outro programa, o Kepler avisa em vez de insistir. Sem uso por 10 minutos, os olhos desligam e a câmera é solta; a página aberta conta como uso.
- **Convive com o Howdy e com a tela bloqueada:** com a tela bloqueada, os olhos pausam e soltam a câmera; ao desbloquear, voltam sozinhos. Quando o [Howdy](https://github.com/boltgolt/howdy) vai reconhecer seu rosto (na tela de bloqueio, no `sudo` ou no `howdy add`), os olhos percebem em até 50 ms e soltam a câmera na hora: o Howdy leva uns 0,25 s até abri-la, e se ela estivesse ocupada ele desistiria e pediria a senha. Quando ele termina, os olhos voltam. Vigiar isso custa menos de 1% de um núcleo, e só com os olhos ligados.
- **Privado:** nenhuma imagem é gravada em disco nem sai do computador, a não ser a foto que você pedir. A prévia da janela e o quadro para descrever ficam na pasta temporária da sessão (em memória, só do seu usuário) e são apagados logo depois. Os olhos sabem que há uma pessoa, não quem ela é. Desligados, não ocupam memória, e a ferramenta só é mostrada ao modelo de IA quando o pedido fala de ver, câmera ou olhos.

O modelo do detector é baixado na primeira vez que os olhos ligam, o do reconhecimento aberto no primeiro *"o que estou segurando?"*, e os dois são conferidos pelo SHA-256. A câmera é escolhida sozinha: entre os dispositivos `/dev/video*` que de fato capturam vídeo (os nós só de metadados são ignorados), o Kepler prefere uma webcam externa à embutida do notebook. Para fixar uma câmera, use `KEPLER_EYES_DEVICE`. Por enquanto o Eyes foi feito e medido para webcams comuns; câmeras infravermelhas ficam para depois.

### Reconhecer música

*"Que música é essa?"*, *"quem canta essa?"* ou *"reconheça essa música"*:

1. **Player primeiro:** se o Spotify, o Elisa ou outro player estiver tocando, a resposta vem dele, na hora e sem internet. Navegadores ficam de fora, porque mostram o título do vídeo, não o da música.
2. **Senão, ele ouve:** grava 6 segundos ao mesmo tempo do som que sai do computador (YouTube, jogos, vídeos) e do microfone (TV, rádio, celular), e tenta primeiro o mais alto. Sem reconhecer, ouve mais 6 segundos e tenta com os dois trechos juntos.
3. **Reconhece com o [SongRec](https://github.com/marin-m/SongRec):** ele calcula no computador a assinatura do áudio e manda só ela ao serviço do Shazam; o som não sai do computador. Não tem custo nem chave. A resposta traz título, artista, álbum e ano, e uma notificação com a capa e os botões **YouTube** e **Spotify**.

Medido com prévias de pop, sertanejo, funk e eletrônica: 5 segundos bastam, mesmo com ruído forte por cima, e a consulta leva menos de meio segundo. Música clássica com muito ruído falha. Do pedido à resposta são uns 7 segundos.

O SongRec usa o serviço do Shazam de forma não oficial: funciona há anos, mas pode parar sem aviso, e aí o Kepler diz que o serviço não respondeu. O trecho gravado fica na pasta temporária da sessão e é apagado logo depois.

### Gráficos

*"Plote x² - 2x de 0 a 10"*, *"gráfico de sen(x) com a derivada"*, *"desenhe x³ - 3x de -2 a 2 com a integral"*, *"gráfico dos gastos: jan 120, fev 80, mar 200"*, *"plote z = x² - y²"* ou *"desenhe uma cadeira em 3D"*:

- **Interativo na janela:** o gráfico aparece como um cartão na conversa, com as cores do tema. Passe o mouse para ver os valores de cada linha, role para aproximar, arraste para mover e dê um duplo clique para voltar ao gráfico inteiro. O botão **Maximizar** no canto do cartão abre o gráfico numa janela própria, do tamanho da tela, para interagir com espaço (Esc fecha).
- **Cálculo:** a derivada aparece tracejada e a integral pinta a área e diz quanto ela vale (regra de Simpson). Em explicações de cálculo, o modelo pode desenhar um exemplo.
- **Escrito como você escreve:** `x²`, `2x`, `3(x+1)`, `sen x`, `√x`, `ln x`, `e^-x`, `2,5x` e `pi` valem. Pedidos assim nem passam pelo modelo e saem na hora.
- **Pedidos sem fórmula:** *"faça um plot de uma função hiperbólica"*, *"quero visualizar a curva dela"* e, depois de uma conversa sobre gráfico, *"faz"* ou *"não plotou nada"* levam ao modelo, junto com a pergunta, a instrução de que o gráfico é renderizado pela ferramenta `plot`: ele escolhe a fórmula e chama a ferramenta. Se responder com código (matplotlib) ou só descrever o gráfico, essa resposta nem aparece e ele ouve o porquê e tenta de novo.
- **Seguro:** o modelo nunca escreve código para isso, só manda a função e o intervalo. A conta é feita pela árvore sintática, sem `eval` de texto livre: só passam números, `x`, operações e funções matemáticas. Pontos fora do domínio (log de negativo) e assíntotas (tan, 1/x) viram buracos na linha, e picos isolados não achatam a escala.
- **3D:** formas (esfera, cubo, caixa, cilindro, cone, toro, hélice, círculo, elipse), sólidos (pirâmides e prismas de n lados, tetraedro, octaedro, icosaedro, dodecaedro), objetos montados por pontos e faces, superfícies *z = f(x, y)* coloridas pela altura, superfícies paramétricas, curvas no espaço e pontos aparecem numa cena que você gira arrastando, aproxima com a roda e aponta para ler as coordenadas. Formas, curvas e pontos mantêm as proporções (a esfera fica redonda), e formas sem posição ficam lado a lado. Quando a frase traz a fórmula ou os dados, o gráfico sai na hora; formas e objetos (*"uma pirâmide"*, *"um gráfico 3D polinomial"*, *"uma cadeira em 3D"*) ficam com o modelo, que escolhe as peças e as medidas e monta a cena na ação `scene`, uma linha por item (`sphere: r=2`, `pyramid: n=4, h=2`, `mesh: pontos | faces`, `x = cos(t)` / `y = sin(t)` / `z = t/5`). Não há forma nem superfície padrão: o resultado depende do modelo, e modelos pequenos montam objetos compostos de forma grosseira. O mesmo formato vale no [KLLM](https://github.com/MarleyS439/kllm).
- **Contas sobre o desenho:** *"calcule a área dessa esfera"* e *"e o volume dela?"* usam as medidas da forma que acabou de aparecer; *"volume de um cilindro de raio 2 e altura 5"* usa as da frase. A resposta mostra a fórmula e o valor.
- **Contas com variáveis e funções:** *"se a = 3, b = 10 e c = a/(b − 3), quanto é (a + b + c)/2?"* e *"quanto é raiz de 90 vezes π?"* são calculadas na hora, mostrando cada valor. Para o que fugir dessas frases, o modelo usa a ação `calculate` em vez de fazer a conta de cabeça.
- **No terminal:** a mesma conta vira um gráfico em caracteres braille, e os valores, barras de texto; as cenas 3D viram uma vista inclinada em braille.
- **Leve e sem dependência nova:** os gráficos usam o QtQuick Shapes e as cenas 3D o Canvas do Qt Quick, que já fazem parte do Qt Quick. O QtCharts, o Qt Graphs e o Qt Quick 3D não são usados porque as versões abertas deles são só GPL.

### Gerar imagens

*"Gere uma imagem de um gato astronauta"*, *"desenhe uma paisagem ao pôr do sol"* ou *"me faz um wallpaper de uma cidade cyberpunk"*. Depois, *"faz outra"* gera outra versão e *"agora em estilo aquarela"* ou *"mude o céu para roxo"* altera a última (por 15 minutos).

O modelo local reescreve o pedido como um prompt em inglês, que os geradores entendem bem melhor. A imagem aparece na conversa (um clique abre no visualizador), sai uma notificação com o botão **Abrir**, e o arquivo fica em `~/Imagens/Kepler`. Sempre de graça, por um destes serviços:

| Serviço | Precisa de | Qualidade | Limite gratuito |
|---|---|---|---|
| **Cloudflare Workers AI** (FLUX.1 schnell) | Conta gratuita e um token | Boa, 1024×1024, sem marca, uns 3 s | 10.000 "neurons" por dia; cada imagem gasta uns 173, então dá umas 57 por dia; passando disso, falha até 21h (00:00 UTC) e nunca cobra |
| **Pollinations** | Nada | Menor, até 768×768, com a marca dele num canto | Uma imagem a cada 45 segundos; o Kepler espera sozinho quando falta pouco |

Sem a Cloudflare configurada, usa o Pollinations. Com ela, o Pollinations fica de reserva para quando a cota do dia acaba ou o token falha.

**Configurar a Cloudflare (uns 3 minutos, sem cartão):**

1. Crie uma conta em [dash.cloudflare.com](https://dash.cloudflare.com/sign-up) (só e-mail e senha).
2. Abra **AI → Workers AI** e clique em **Use REST API** (o Kepler usa só o modelo `flux-1-schnell`, que entra no plano gratuito; modelos como o FLUX.2 pedem plano pago). Ali aparece o **ID da conta** (32 letras e números).
3. Na mesma página, em **Create a Workers AI API Token**, crie o token. Ele vem com as permissões **Workers AI: Read** e **Edit**, e só serve para isso.
4. No Kepler, coloque os dois em **Configurações → Gerar imagens** e clique em **Conferir e salvar**. No terminal: `/images cloudflare <ID da conta> <token>`.

**Cota de consumo:** cada imagem da Cloudflare vem com os neurons que gastou (uns 173), e o Kepler soma o dia. A resposta, o `/images` e **Configurações → Gerar imagens** mostram algo como *"Cota de hoje na Cloudflare: 346 de 10.000 neurons (3%), dá umas 55 imagens até 21:00"*. Esse contador vê só o que o Kepler gerou. Para ele mostrar o total real da conta, incluindo o que você usar fora dele, edite o token em **My Profile → API Tokens** e acrescente a permissão **Account → Account Analytics → Read**. O Kepler passa a consultar as análises da Cloudflare (com um ou dois minutos de atraso) e usa o maior dos dois números.

O token é conferido antes de ser salvo e fica no **KWallet** (pasta *Kepler* da carteira do KDE), nunca em arquivo; não aparece na conversa nem no histórico das setas. Com a carteira fechada, o KDE pede a senha dela. `/images` mostra qual serviço está em uso; `/images exit` apaga a conta. Também dá para usar as variáveis `CLOUDFLARE_ACCOUNT_ID` e `CLOUDFLARE_API_TOKEN`.

### Mapas e localização

O jeito mais confiável é salvar seu endereço: `/location Rua Exemplo 100, Santos`.

Sem endereço salvo, ele pede permissão uma vez e estima a posição pelas redes Wi-Fi ao redor, com o serviço aberto [BeaconDB](https://beacondb.net). Onde não há cobertura, só se chega à região, e ele avisa em vez de listar lugares errados.

Os dados são do OpenStreetMap, um mapa colaborativo: pode faltar comércio em cidades menores, e não há avaliações nem trânsito.

### Consultas ao Gemini

O Kepler responde que não sabe quando não tem certeza e não encaminha perguntas ao Gemini por conta própria. Para consultar o Google Gemini, peça explicitamente, por exemplo: "pergunte ao Gemini como funciona X". Também dá para escolher o Gemini como cérebro na nuvem em **Configurações → Quem responde** ou com `/brain gemini`.

- **Precisa de chave:** guarde uma chave gratuita do Google AI Studio com `/key gemini <chave>` ou em **Configurações → Quem responde**. Ela fica no KWallet (o antigo `~/.voice_assistant/gemini.key` ainda funciona). Sem chave, nada é enviado: automatizar a página do Gemini contraria os termos de uso do Google.
- **Na tela:** "abra o Gemini" abre a página no navegador com a pergunta já copiada, para você colar.

### Cérebro na nuvem (opcional)

Por padrão, quem responde é o modelo local, no computador: de graça e sem enviar a conversa a ninguém. Quem quiser pode trocar por um serviço na nuvem, com a **própria chave de API**:

| Serviço | Custo | Onde criar a chave |
|---|---|---|
| **Gemini** (Google) | Tem cota gratuita | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| **Claude** (Anthropic) | Pago: cada mensagem é cobrada na sua conta | [console.anthropic.com](https://console.anthropic.com/settings/keys) |
| **GPT** (OpenAI) | Pago: cada mensagem é cobrada na sua conta | [platform.openai.com](https://platform.openai.com/api-keys) |

1. Ponha a chave em **Configurações → Quem responde** (**Adicionar uma chave**) ou com `/key gemini|claude|gpt <chave>`. Ela é conferida (listar os modelos não custa nada) e guardada no **KWallet**, nunca em arquivo, e não aparece na conversa nem no histórico das setas.
2. Escolha em **Quem responde**, no nome do modelo da barra de digitação ou com `/brain gemini|claude|gpt`. O modelo é escolhido sozinho (o de melhor custo-benefício que a conta tiver, como `claude-haiku-5-5`, `gemini-3.5-flash` ou `gpt-5-mini`); para outro, use a lista **Modelo** do serviço em Configurações → Quem responde, que mostra os modelos da sua conta, ou `/brain claude claude-sonnet-5-5`. As configurações mostram de onde vem cada chave (KWallet ou variável de ambiente) e o final dela. Se o serviço tirar do ar o modelo em uso, o Kepler troca sozinho pelo que o próprio serviço indica (ou o melhor que a conta tiver), avisa e responde, sem cair no modelo local.
3. `/brain` mostra as opções e `/brain local` volta ao modelo local. `/key claude exit` apaga a chave.

As habilidades funcionam igual. O modelo local fica de **reserva**: no modo offline, ou se o serviço falhar antes de responder (sem internet, conexão caída, resposta vazia, chave recusada, cota ou crédito esgotados), a resposta sai dele, com um aviso. Depois de uma falha, o serviço fica dois minutos de lado e a barra mostra *reserva do Claude*; o botão do aviso, ou `/brain claude`, tenta de novo na hora. Com um serviço na nuvem respondendo, o modelo local sai da RAM.

**O que muda na privacidade:** a conversa inteira, incluindo resultados das habilidades (o que estava na tela, arquivos lidos, o que os olhos viram), vai para o serviço escolhido.

### Servidores MCP

O Kepler é cliente do [Model Context Protocol](https://modelcontextprotocol.io): as ferramentas de servidores MCP (arquivos, GitHub, bancos de dados, Notion e muitos outros) viram habilidades dele. A configuração fica em `~/.voice_assistant/mcp.json`, no mesmo formato do Claude Desktop. `/mcp edit` abre o arquivo, que já vem com modelos comentados (arquivos, Git, páginas da web, hora, memória, SQLite e GitHub): basta tirar as `//` das linhas de um deles e usar `/mcp reload`. Comentários (`//` e `/* */`) e vírgulas sobrando são aceitos, e um erro de digitação aparece no `/mcp` com a linha. Um servidor ligado fica assim:

```json
{
  "mcpServers": {
    "arquivos": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/eu/Documentos"]},
    "github": {"command": "github-mcp-server", "args": ["stdio"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "kwallet:github"}},
    "remoto": {"url": "https://exemplo.com/mcp", "headers": {"Authorization": "kwallet:remoto"}}
  }
}
```

- **Segredos no KWallet:** no lugar de um token, escreva `"kwallet:<nome>"` e guarde o valor com `/mcp secret <nome> <valor>`. O valor não aparece na conversa nem no histórico.
- **Locais e remotos:** servidores locais rodam como processos do Kepler (stdio) e terminam com ele; remotos usam Streamable HTTP e ficam desligados no modo offline. Login por OAuth não é suportado: use um token.
- **Autorização:** ferramentas que o servidor marca como só leitura rodam direto; as demais pedem autorização a cada uso, até você escolher **livre** para elas em **Habilidades** (`/skills`). `"disabled": true` desliga um servidor sem apagar.
- `/mcp` mostra os servidores e as ferramentas; `/mcp reload` reconecta depois de editar. O que cada servidor escreve na saída de erro fica em `~/.voice_assistant/mcp-logs/`.

As ferramentas entram no mesmo roteador das outras habilidades: dizer o nome do servidor (*"no GitHub, abra uma issue..."*) ajuda o Kepler a escolher.

## Comandos e teclas

| Comando | O que faz |
| :--- | :--- |
| `/text` `/hybrid` `/voice` | Muda o modo |
| `/wake on\|off` | Espera a palavra "Kepler" antes de ouvir |
| `/online` `/offline` | Libera ou bloqueia as funções de internet, sem perder a conversa |
| `/brain [local\|gemini\|claude\|gpt] [model]` | Quem responde: o modelo local ou um serviço na nuvem com a sua chave |
| `/key gemini\|claude\|gpt <key>\|exit` | Guarda no KWallet (ou apaga) a chave de API de um serviço |
| `/mcp [reload\|edit\|secret <name> <value>]` | Servidores MCP: estado, reconectar, editar o `mcp.json` e guardar tokens no KWallet |
| `/location address\|auto\|forget` | Onde você está |
| `/nextcloud [address\|exit]` | Conecta suas tarefas e sua agenda. `/nextcloud tasks <list>` e `/nextcloud calendar <calendar>` escolhem onde salvar |
| `/model [name]` | Lista ou troca o modelo de IA ✱ |
| `/performance [profile]` | `economico`/`economic`, `equilibrado`/`balanced` (padrão) ou `maximo`/`maximum` ✱ |
| `/thinking [on\|off\|show\|hide]` | Raciocinar antes de responder, nos modelos que têm esse modo (como o qwen3). Desligado por padrão. `show` e `hide` decidem se o raciocínio aparece no terminal |
| `/images [cloudflare <account> <token>\|exit]` | Por onde as imagens são geradas: Pollinations, sem conta, ou Cloudflare, com uma conta gratuita |
| `/eyes [on\|off]` | Kepler Eyes: a webcam reconhece objetos ao vivo. Sem argumento, mostra o que está vendo e quanto consome |
| `/ktasks [on\|off]` | Liga ou desliga a integração com o KTasks: tarefas, rotina e agenda do dia |
| `/transcription [model]` | `base` (padrão, mais leve) ou `small` (entende melhor, três vezes mais lento) ✱ |
| `/theme [name]` | No terminal: `kepler`, `ambar`, `matrix`, `dracula`, `nord` ou `claro` ✱ |
| `/name [new name]` | Troca o nome do assistente ✱ |
| `/copy` | Copia a última resposta |
| `/redo` | Responde de novo a última pergunta, sem usar a resposta guardada |
| `/me [name <name>\|email <email>\|system]` | Seu nome e e-mail, lidos das Configurações do Sistema (Usuários) ou do perfil de e-mail do KDE. Dá para escrever outros, e `system` volta aos do sistema. O nome vai para o modelo; o e-mail, só para o modelo local |
| `/examples [subject]` | O que você pode pedir, por assunto |
| `/preferences [text\|delete N\|clear]` | O que ele deve lembrar sobre você em todas as conversas |
| `/prompt [text\|view\|clear]` | Instruções personalizadas acrescentadas ao system prompt em todas as conversas, como pedir mais detalhes ou outro formato. Também em Configurações → Você e o assistente. O prompt padrão fica em `src/config/config.py` (`build_system_prompt`) |
| `/memory [delete N\|that\|clear]` | O que ele aprendeu nas conversas e nos arquivos lidos, e como esquecer. `/forget` esquece a última conversa |
| `/conversations [search term\|open N\|delete N\|on\|off]` | Lista, busca, reabre e apaga as conversas guardadas |
| `/save [file]` | Salva a conversa em Markdown |
| `/doc [clear]` | Mostra ou fecha o documento aberto |
| `/compact` | Resume a conversa com o modelo, para liberar contexto |
| `/clear` | Começa uma conversa nova |
| `/delete` | Exclui a conversa, fecha o documento aberto e apaga as perguntas dela do histórico das setas. Pede confirmação e mantém o que você salvou com `/save` |
| `/good`, `/bad [reason] [comment]` | Diz se a última resposta funcionou e o que você esperava. Motivos, como na janela: `entendeu`/`misunderstood`, `ouviu`/`heard`, `acao`/`action`, `nao_fez`/`notdone`, `informacao`/`information`, `demorou`/`slow` (ex.: `/bad heard,slow pedi o clima de Recife`). `/rate good\|bad` também vale |
| `/ratings [export\|delete\|on\|off]` | Mostra como ele tem funcionado, salva um relatório ou controla o registro ✱ |
| `/skills [name] [action] [permission]` | Lista as habilidades, mostra uma delas ou muda a permissão: `/skills docker ask`, `/skills terminal exec off` ✱ |
| `/version` | Versão, commit e ambiente desta instalação. Na janela, fica em Configurações → Sobre o Kepler. Também `kepler --version`. Também `/about` |
| `/status` `/help` `/exit` | Estado do computador, ajuda e encerrar |

Os nomes dos comandos são sempre em inglês; a descrição e a ajuda de cada um (e os argumentos mostrados nela) seguem o idioma do sistema (`pt` ou `en`, com inglês como reserva). Os argumentos em português continuam sendo aceitos como sinônimos.

✱ A escolha fica salva.

No terminal:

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
- Por voz, ele atende por "Kepler". Se você trocar o nome com `/name`, a palavra de ativação só muda se houver um detector treinado para o nome novo (já existe um para "Jarvis").

## Privacidade e segurança

**O que sai do computador**, sempre só quando a função é usada:

| Função | O que é enviado | Para quem |
| :--- | :--- | :--- |
| Pesquisa e páginas | O texto da busca e o endereço da página | Buscadores e o site visitado |
| Notícias | O assunto pedido e o título da matéria que você quer ouvir | Google Notícias, G1, Bing, DuckDuckGo e o site da matéria |
| Clima | O nome da cidade e as coordenadas dela | OpenStreetMap e Open-Meteo |
| Mapas | O lugar buscado e a sua posição | OpenStreetMap e Photon |
| Localização automática | Identificadores e sinal dos roteadores próximos, sem os nomes das redes | BeaconDB |
| Gemini | Só o texto da pergunta, sem a conversa nem os documentos | Google |
| Reconhecer música | Uma assinatura calculada do trecho ouvido (não o áudio) | Shazam, pelo SongRec |
| Gerar imagens | O prompt em inglês escrito a partir do pedido | Cloudflare Workers AI, se configurada, ou Pollinations |
| Cérebro na nuvem (se você escolher) | A conversa inteira, com os resultados das habilidades, e o seu nome (o e-mail não vai) | Google, Anthropic ou OpenAI |
| Servidores MCP | Os argumentos das ferramentas chamadas | O servidor configurado (local ou remoto) |
| Nextcloud | As tarefas e os eventos que você criar ou consultar. Com ele conectado, "me lembra de..." também vira tarefa | Só o seu servidor |
| IP e teste de conexão | Uma consulta do seu IP público e o ping | ipify e o endereço testado |

O Kepler Eyes é local: as imagens da câmera ficam só na memória e nunca vão para a internet. A integração com o KTasks é local: o Kepler lê o banco do KTasks só para leitura, nunca o diário, e as tarefas novas passam pelo próprio KTasks. O áudio do microfone nunca sai do computador. O teste de ping é o único que funciona também com `/offline`, e só se você pedir.

**O que ele pode fazer sozinho:**

- **Permissões:** cada habilidade, e cada ação dela, pode ficar livre, pedir autorização sempre ou ser desligada. Isso só restringe: o que já pede autorização continua pedindo.
- **Autorização:** é sempre digitada ou clicada, nunca por voz, e vale "não" por padrão. Fechar programas, parar containers, sobrescrever arquivos e apagar notas pedem autorização.
- **Comandos:** só os de leitura rodam sem perguntar. Os destrutivos são bloqueados.
- **Arquivos:** chaves e `.env` são bloqueados. Outros arquivos ocultos pedem autorização.
- **Páginas:** passam por um proxy local que recusa endereços da rede interna. Links que você não escreveu e que não vieram de uma busca pedem autorização.
- **Registro:** as ações sensíveis ficam em `~/.voice_assistant/audit.log`. Veja também a [política de segurança](SECURITY.md).
- **Conversas guardadas:** as perguntas e respostas ficam em `~/.voice_assistant/historico`, legíveis só pelo seu usuário, para você reabrir depois. O que páginas, arquivos e outras habilidades devolveram não é guardado. Ficam as 200 conversas mais recentes; `/conversations delete` ou **Excluir** apagam uma conversa, e `/conversations off` deixa de guardar.
- **Memória:** fica em `~/.voice_assistant/memoria.db`, no computador. Só o que você mesmo disse vira anotação, e o que veio da internet, da tela ou da área de transferência não é guardado. Os trechos lembrados vão junto da pergunta marcados como consulta, nunca como ordem. Veja e apague com `/memory`.
- **Funcionamento:** cada pedido gera uma linha com as habilidades usadas, o tempo e as falhas, sem o texto da conversa. O pedido só é guardado quando você avalia a resposta; se a avaliação for ruim, vão junto a resposta e o que as habilidades devolveram. Nada é enviado, e `/ratings off` desliga o registro.

**Onde ficam seus dados:**

```
~/.voice_assistant/
├── settings.json     # Tema, modelo, nome, local, preferências e instruções personalizadas
├── input_history     # O que você digitou
├── notes.txt         # Notas e lembretes
├── memoria.db        # Memória: o que você contou, conversas, trechos de arquivos lidos e das pastas estudadas
├── conversas/        # Conversas salvas com /save
├── historico/        # Conversas guardadas para reabrir (só perguntas e respostas)
├── screenshots/      # Capturas de tela
├── scratch/          # Arquivos temporários
├── avaliacoes/       # Registro de funcionamento, avaliações e relatórios
├── audit.log         # Registro das ações sensíveis
├── nextcloud.json    # Endereço e senha de aplicativo do Nextcloud, se você conectar
├── mcp.json          # Servidores MCP (segredos ficam no KWallet)
├── mcp-logs/         # Saída de erro de cada servidor MCP
└── cloudflare_uso.json  # Neurons gastos hoje na Cloudflare
```

Chaves e tokens (Gemini, Claude, GPT, Cloudflare e segredos dos servidores MCP) ficam no **KWallet**, na pasta *Kepler*, e não em arquivos.

## Desempenho

O projeto foi feito para computadores sem placa de vídeo e com pouca RAM.

- **Respostas instantâneas:** hora, volume, timers, contas, conversões de unidade (*"5 milhas em km"*, *"100 °F em celsius"*), programas, clima, mapas e outros pedidos comuns não passam pelo modelo. *"O que tem de legal pra fazer em [cidade]?"* vai direto para a pesquisa na web, e *"busca"*, sozinho, pergunta o quê e pesquisa a frase seguinte.
- **Lugares sem "perto":** *"academias por aqui"*, *"academias no Centro de Ferraz"* e *"farmácias em Curitiba"* vão direto para o mapa (com tipos de lugar conhecidos, para *"arquivos no Downloads"* não virar mapa).
- **"E o que tem lá?":** logo depois de listar uma pasta que só tem uma subpasta, lista essa subpasta. A listagem mostra o caminho inteiro, para o modelo não precisar adivinhar.
- **Fórmulas desenhadas:** na janela, o LaTeX que o modelo escreve (`\(\frac{a}{b}\)`, `\[\int_0^1 x^2\,dx\]`, `\sqrt{90}`) aparece como fórmula de verdade: frações empilhadas, raízes, integrais e somatórios com limites, na cor do tema. Quem desenha é o mathtext do matplotlib, sem precisar de TeX; o instalador inclui o pacote. O que ele não conhece (matrizes, `cases`), e o terminal e a voz, recebem a fórmula em símbolos: a/b, √90, x². Preços como R$ 10 e trechos de código ficam como estão.
- **"Continue" não puxa conversa antiga:** palavras como *continue*, *ok* e *beleza*, ou uma palavra só, não trazem trechos de conversas antigas da memória.
- **Ferramenta fingida:** o modelo pequeno às vezes escreve *"Executando 'identify'..."* e inventa o resultado, sem usar a ferramenta. Quando isso acontece, um aviso logo abaixo diz que nada foi executado, e a página **Funcionamento** registra o caso.
- **Só as ferramentas necessárias:** cada ferramenta enviada ao modelo custa segundos. Perguntas conceituais não enviam nenhuma.
- **Resposta em tempo real:** o texto aparece e a voz começa enquanto o restante ainda é gerado.
- **Respostas breves:** numa pergunta simples, a resposta para no fim da frase depois de uns 700 caracteres e avisa que tem mais; "continue" traz o resto. Pedidos de explicação, passo a passo, comparação, listas ou código ficam inteiros. Na CPU, cada palavra a menos é tempo a menos.
- **Sem reescrever o que já está pronto:** o resultado de clima, notícias, mapas, timers e outras ações vai direto para a resposta, sem uma segunda passada pelo modelo.
- **Memória devolvida:** a voz (130 a 300 MB) e a transcrição só entram na RAM quando você começa a digitar ou falar, a tempo da resposta, e saem após 3 minutos parados; o modelo de IA sai após 10 minutos ou ao encerrar.
- **Ferramentas descritas em poucas palavras:** cada habilidade vai ao modelo sem os parâmetros que quase nunca mudam (como o motor de busca) e sem espaços no JSON. A busca na web, por exemplo, caiu de 1.668 para 1.168 caracteres, e a primeira palavra chega até 2 s antes nos pedidos com ferramenta, com os mesmos acertos na avaliação.
- **Resultados na medida:** o modelo lê até 3.000 caracteres do que uma habilidade devolve (4.400 de um documento). A memória e a base de estudo mandam só a parte de cada trecho com mais palavras da pergunta.

- **Janela separada:** a interface roda em outro processo e não trava enquanto o modelo trabalha. Escondida por um minuto e meio, ela sai da memória; na bandeja, o Kepler ocupa cerca de 150 MB, e mais 180 MB e um décimo de um núcleo com a palavra de ativação ligada.

**Raciocínio:** `/thinking on`, a frase *"ativar raciocínio"* ou a chave em Configurações fazem o modelo pensar antes de responder. Só vale para modelos que têm esse modo (o `qwen2.5:3b-instruct` padrão não tem). Ajuda em contas e problemas de vários passos, mas na CPU cada resposta passa a levar de dezenas de segundos a minutos: num teste com o `qwen3:1.7b`, a mesma pergunta levou 1,2 s sem raciocínio e 12,8 s com ele. O raciocínio não entra na resposta nem no histórico: aparece à parte (na janela, num bloco recolhível; no terminal, em cinza antes da resposta, ou oculto com `/thinking hide`), e o rodapé mostra quanto tempo ele levou.

`/performance` define quantos núcleos o modelo usa. O padrão é o `equilibrado`, que chega perto da velocidade do `maximo` e deixa um núcleo livre para o resto do computador. Medido em um i5-1035G1 (4 núcleos) com `qwen2.5:3b-instruct`:

| Perfil | Núcleos | CPU da máquina | Leitura do pedido | Escrita |
| :--- | :---: | :---: | :---: | :---: |
| `economico` | 2 | 25% | 54 tokens/s | 9,8 tokens/s |
| `equilibrado` | 3 | 37% | 76 tokens/s | 10,6 tokens/s |
| `maximo` | 4 | 49% | 97 tokens/s | 11,6 tokens/s |

Se faltar RAM, use um modelo menor com `/model` ou reduza `KEPLER_NUM_CTX` para `4096`. No serviço do Ollama, `OLLAMA_FLASH_ATTENTION=1` e `OLLAMA_KV_CACHE_TYPE=q8_0` também reduzem a memória do contexto (uns 140 MB com o padrão), sem mudar o que o Kepler responde.

**Modelos num HD:** se a pasta de modelos do Ollama estiver num disco mecânico, carregar o modelo leva uns 30 s; num SSD, poucos segundos. Isso acontece ao abrir e depois de 10 minutos parado.

## Configuração

Quase tudo se ajusta pelos comandos. Estas variáveis de ambiente cobrem o resto:

| Variável | Padrão | Uso |
| :--- | :--- | :--- |
| `OLLAMA_URL` | `http://localhost:11434/api/chat` | Servidor do Ollama |
| `OLLAMA_MODEL` | última escolha ou `qwen2.5:3b-instruct` | Modelo de IA |
| `KEPLER_NUM_CTX` | `8192` | Tamanho do contexto, em tokens |
| `KEPLER_NUM_THREAD` | conforme `/performance` | Núcleos usados pelo modelo |
| `KEPLER_KEEP_ALIVE` | `600` | Segundos parado até o modelo sair da RAM |
| `KEPLER_AUDIO_IDLE` | `180` | Segundos parados até a voz e a transcrição saírem da RAM |
| `WHISPER_MODEL_SIZE` | conforme `/transcription` | Modelo de transcrição |
| `WHISPER_LANG` | `pt` | Idioma da transcrição |
| `PIPER_VOICE` | voz Cadu | Arquivo `.onnx` da voz |
| `GEMINI_API_KEY` | nenhuma | Chave do Gemini, no lugar do KWallet |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | nenhuma | Chaves do Claude e do GPT, no lugar do KWallet |
| `KEPLER_SONG_SECONDS` | `6` | Segundos ouvidos em cada tentativa de reconhecer música |
| `KEPLER_IMAGE_STEPS` | `4` | Passos do FLUX.1 na Cloudflare (1 a 8): mais passos, mais detalhe e mais gasto da cota |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | — | Conta e token da Cloudflare para gerar imagens, no lugar de **Configurações → Gerar imagens** |
| `KEPLER_EYES_DEVICE` | *(detecta sozinho)* | Câmera do Kepler Eyes. Vazio: escolhe sozinho, preferindo a webcam externa |
| `KEPLER_EYES_MINUTES` | `10` | Minutos sem uso até os olhos desligarem sozinhos |
| `KEPLER_EYES_VLM_KEEP` | `2m` | Quanto o modelo visual fica na memória depois de descrever a cena |
| `KTASKS_DB` | `~/.local/share/ktasks/ktasks.db` | Banco do KTasks, para a integração |
| `KEPLER_THINKING_TOKENS` | `2048` | Tokens extras para o raciocínio, além dos da resposta |
| `GEMINI_MODEL` | `gemini-flash-latest` | Modelo da API do Gemini, tentado antes dos padrões |

## Desenvolvimento

```bash
./install.sh --dir .                              # Prepara o ambiente na própria pasta do projeto
.venv/bin/python -m unittest discover -s tests    # Testes, sem rede e sem modelo
python3 -m unittest tests.test_janela             # Testes da janela, com o PySide6 do sistema
.venv/bin/pip install ruff && .venv/bin/ruff check .   # Lint, o mesmo do CI (ruff.toml)
```

```
main.py                   # Argumentos e ciclo da conversa
install.sh  uninstall.sh  # Instalador e desinstalador
piper-worker/             # Programa de voz separado, sob a GPL
src/
├── core/                 # Agente, contato com o Ollama, protocolo de ferramentas e preferências
├── actions/              # Respostas instantâneas, escolha de ferramentas e palavra de ativação
├── audio/                # Microfone, transcrição e voz
├── ui/                   # Tela, barra de digitação, comandos, temas e a ligação com a janela (bridge.py)
├── desktop/              # Janela do KDE Plasma, bandeja e KRunner, com o Python e o Qt do sistema
├── memory/               # Histórico, documento aberto, cache e a memória pesquisável (recall.py)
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

### Avaliação automática

Os testes de unidade não dizem se o assistente ficou mais burro. Para isso há a avaliação: uma lista fixa de pedidos, em `tests/avaliacao/casos.json`, com o que se espera de cada resposta (a ferramenta certa, trechos que precisam aparecer, tamanho máximo). Ela usa o modelo de verdade, mas as ferramentas são simuladas: nada é aberto, apagado ou enviado.

```bash
kepler --avaliar                                   # Modelo atual
kepler --avaliar qwen2.5:3b-instruct qwen3.5:4b    # Compara modelos com os mesmos pedidos
kepler --importar-avaliacoes                       # Respostas avaliadas como ruins viram casos
```

Cada rodada mostra os acertos, o tempo até a primeira palavra e a velocidade, e salva os detalhes em `~/.voice_assistant/avaliacoes/resultados`. Os casos importados ficam em `~/.voice_assistant/avaliacoes/casos.json`, fora do projeto porque trazem as suas perguntas, e só contam depois que você diz o que esperava e muda `"revisar"` para `false`. Rode a avaliação antes e depois de trocar de modelo, de mexer no prompt ou no agente.

Para ensinar outra palavra de ativação, use `scripts/train_wakeword.py`. Ele cria os exemplos com vozes sintéticas e leva alguns minutos:

```bash
.venv/bin/pip install onnx
.venv/bin/python scripts/train_wakeword.py Nome --test-voice voz-que-ficou-fora-do-treino.onnx
```

A janela (`src/desktop/app.py`) inicia `main.py --bridge` e os dois trocam mensagens em JSON, uma por linha. O formato está no começo de `src/ui/bridge.py` e serve para qualquer outra interface. O que aparece na tela passa por `ui/render.py`, que escreve no terminal ou envia um evento.

Para criar uma habilidade, herde de `skills/base.py`, registre em `skills/registry.py`, apresente em `CATALOG` (`skills/policy.py`), descreva em `TOOL_BRIEFS` (`config/config.py`) e ensine quando usá-la em `SKILL_RULES` (`actions/intent_router.py`). Se ela usar a internet, inclua em `ONLINE_SKILLS` (`config/config.py`).

## Licença

Software proprietário, © 2026 MarleyS439. Todos os direitos reservados.

Você pode instalar, usar e estudar o código para uso pessoal e não comercial. Modificar, redistribuir, vender, usar em empresas ou reaproveitar o código em outros produtos depende de autorização por escrito; a exceção são alterações feitas só para propor contribuições ao repositório oficial. Os termos completos estão em [LICENSE](LICENSE).

A pasta `piper-worker/` é uma exceção: está sob a GPL-3.0-or-later. Bibliotecas, modelos e vozes têm as próprias licenças, listadas em [LICENCAS-DE-TERCEIROS.md](LICENCAS-DE-TERCEIROS.md). O modelo de IA padrão, por exemplo, não permite uso comercial.
