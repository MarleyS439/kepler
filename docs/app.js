(function () {
  const root = document.documentElement;
  const themeBtn = document.getElementById("themeToggle");
  const themeLabel = document.getElementById("themeLabel");
  const sunIcon = document.getElementById("themeIconSun");
  const moonIcon = document.getElementById("themeIconMoon");
  const langBtn = document.getElementById("langToggle");
  const langLabel = document.getElementById("langLabel");

  const previewImg = document.getElementById("previewImage");
  const lightbox = document.getElementById("lightbox");
  const lightboxImg = document.getElementById("lightboxImg");
  const lightboxClose = document.getElementById("lightboxClose");

  // English comes from the page itself; these are the texts that are not in
  // the markup, plus the Portuguese translation.
  const extra = {
    en: {
      themeLight: "Light",
      themeDark: "Dark",
      btnCopied: "Copied"
    },
    pt: {
      themeLight: "Claro",
      themeDark: "Escuro",
      btnCopied: "Copiado"
    }
  };

  const pt = {
    panelBadge: "Linux · KDE Plasma",
    navFeatures: "Recursos",
    navPrivacy: "Privacidade",
    navCompat: "Compatibilidade",
    navInstall: "Instalar",
    navApps: "Mais apps",
    heroKicker: "Assistente de voz e texto · roda no seu computador · v1.1.0",
    heroTitle: "Converse com o seu Linux, com uma IA que não sai do seu computador",
    heroLead: "Fale ou digite em português e o Kepler responde em texto e em voz. Ele abre programas, lê documentos, pesquisa na web, acha lugares no mapa e controla o sistema, no terminal ou em uma janela do KDE Plasma. Sem placa de vídeo, sem conta e sem chave de API.",
    ctaInstall: "Instalar",
    ctaSource: "Código-fonte",
    chipNoGpu: "Sem placa de vídeo",
    chipPlasma: "Terminal, Plasma e KRunner",
    chipOffline: "/offline bloqueia a internet",
    tabChat: "Conversa",
    tabSkills: "Habilidades",
    tabSettings: "Configurações",
    zoomHint: "Clique para ampliar",
    featEyebrow: "O que ele faz",
    featTitle: "Um assistente para o computador inteiro, não só uma caixa de conversa",
    featSub: "Mais de vinte habilidades, cada uma com as próprias permissões. Os pedidos comuns são respondidos na hora, sem esperar o modelo.",
    f1Title: "IA Local, Sem Placa de Vídeo",
    f1Desc: "O modelo (Ollama), a transcrição (Faster-Whisper) e a voz (Piper) rodam no seu computador. Feito para notebooks sem placa de vídeo e com pouca RAM.",
    f2Title: "Voz & Palavra de Ativação",
    f2Desc: "Diga “Kepler” mesmo com a janela fechada. A voz começa enquanto o resto da resposta ainda está sendo escrito, e o Enter interrompe a fala.",
    f3Title: "Respostas Instantâneas",
    f3Desc: "Hora, volume, timers, contas, programas, clima e mapas nem passam pelo modelo. Só o que precisa de IA vai para ela, só com as ferramentas necessárias, e perguntas simples têm respostas curtas: “continue” traz o resto. “Plote x² − 2x de 0 a 10” desenha um gráfico interativo, com a derivada e a integral se você pedir, e “desenhe uma esfera de raio 2” abre uma cena 3D que você gira com o mouse, maximiza para ocupar a tela e pergunta sobre (“qual a área dela?”). Pirâmides, prismas, poliedros e qualquer objeto montado por pontos também são desenhados, e as fórmulas em LaTeX aparecem desenhadas na janela.",
    f4Title: "Documentos & Estudo",
    f4Desc: "Lê PDF, Word, planilhas e texto pelo nome aproximado, responde perguntas sobre eles, estuda pastas e lê ou descreve imagens. E lembra o que você contou e o que já leu, com uma busca local de menos de 1 ms, sem gastar o modelo. Caminhos e sites citados viram links que abrem com um clique.",
    f5Title: "Web, Mapas & Notícias",
    f5Desc: "Pesquisa e lê páginas, acha lugares e rotas no OpenStreetMap, lê as últimas notícias e a previsão do tempo. O /offline desliga tudo isso.",
    f6Title: "Controla o Computador",
    f6Desc: "Abre e fecha programas, controla mídia, volume e área de transferência, tira capturas de tela, verifica a rede e as portas e gerencia containers Docker. As notificações saem com o nome e o ícone do Kepler.",
    f7Title: "Tarefas & Agenda",
    f7Desc: "Trabalha com as tarefas e a agenda do Nextcloud e com o KTasks. “Como está meu dia?” junta rotina, tarefas e agenda, e as tarefas novas vão direto para o KTasks. O diário nunca é lido.",
    f8Title: "Kepler Eyes",
    f8Desc: "A webcam reconhece objetos ao vivo (“o que você está vendo?”) com uns 4% de um núcleo, diz o que você segura entre mais de 600 nomes em menos de um segundo, descreve a cena, diz o que a pessoa faz e lê textos, sem gravar nenhuma imagem. Você também pode ensinar objetos (“guarde isto como minha caneca”), que ele guarda só como um vetor e reconhece depois. Escolhe a câmera sozinha, preferindo a webcam externa, e a solta quando a tela bloqueia ou o Howdy precisa dela.",
    f9Title: "Extras Online Opcionais",
    f9Desc: "Reconhece a música que está tocando e cria imagens, de graça. Com a sua própria chave do Gemini, do Claude ou do GPT (guardada no KWallet), um modelo na nuvem responde no lugar do local, e servidores MCP trazem ferramentas de outros programas.",
    evEyebrow: "Onde você estiver",
    evTitle: "Terminal, janela do Plasma, bandeja e KRunner",
    evSub: "O mesmo assistente em todo lugar, com a mesma conversa, comandos e permissões.",
    w1Title: "No Terminal",
    w1Desc: "<code>kepler</code> para voz, <code>kepler --text</code> para digitar. O <code>kp</code> responde uma pergunta e encerra, e lê o que outros programas mandam: <code>git diff | kp resuma as mudanças</code>.",
    w2Title: "Em uma Janela do KDE Plasma",
    w2Desc: "Respostas formatadas em Markdown (listas, tabelas e blocos de código com as cores da linguagem), o que ele está fazendo mostrado na própria conversa, busca com Ctrl+F, a escolha do modelo e o uso do contexto na barra de digitação, atalhos no F1, uma fila para as mensagens digitadas durante a resposta, com edição e cancelamento, conversas guardadas para buscar e reabrir, botões para continuar, refazer ou resumir uma resposta, as cores do seu sistema, arquivos arrastados para a janela, um ícone na bandeja que o deixa pronto e um balão de voz no canto da tela quando a janela está fechada.",
    w3Title: "Pelo KRunner",
    w3Desc: "Aperte <code>Alt+Espaço</code> e digite <code>kp:</code> seguido do pedido, como <code>kp: timer de 10 minutos</code>. A resposta aparece em um balão onde dá para continuar perguntando.",
    privEyebrow: "Privacidade e segurança",
    privTitle: "Local primeiro, e você decide o que ele pode fazer",
    p1Title: "O Microfone Fica Aqui",
    p1Desc: "O áudio nunca sai do seu computador. A internet só é usada pelas habilidades que dependem dela, só quando você as usa, e o /offline bloqueia todas sem perder a conversa.",
    p2Title: "Permissões por Habilidade",
    p2Desc: "Cada habilidade, e cada ação dela, pode ficar livre, pedir autorização sempre ou ser desligada. A autorização é sempre digitada ou clicada, nunca por voz, e vale “não” por padrão.",
    p3Title: "Proteções e Registro",
    p3Desc: "Só comandos de leitura rodam sem perguntar; os destrutivos são bloqueados. Chaves e arquivos <code>.env</code> ficam de fora, páginas passam por um proxy que recusa a rede interna e as ações sensíveis ficam em <code>~/.voice_assistant/audit.log</code>.",
    compatEyebrow: "Compatibilidade",
    compatTitle: "Roda em computadores modestos",
    cColComponent: "Requisito",
    cColDetails: "Suporte",
    cRowSysLabel: "Sistema",
    cRowSysVal: "Linux com glibc, em x86_64 ou ARM de 64 bits. O instalador conhece Debian, Ubuntu, Fedora, openSUSE, Arch, Void e derivados; é usado no dia a dia no CachyOS com KDE Plasma.",
    cRowHwLabel: "Hardware",
    cRowHwVal: "Não precisa de placa de vídeo. Com menos de 6 GB de RAM, o instalador escolhe um modelo menor (<code>qwen2.5:1.5b-instruct</code>). Cerca de 1,5 GB de disco, mais até 6 GB para o Ollama e o modelo.",
    cRowDeskLabel: "Ambiente",
    cRowDeskVal: "Terminal em qualquer ambiente. A janela, o ícone na bandeja, o balão de voz e o KRunner precisam do KDE Plasma 6.",
    cRowSpeedLabel: "Velocidade",
    cRowSpeedVal: "Em um Intel i5-1035G1 com qwen2.5:3b-instruct: cerca de 10 tokens/s de escrita, com 2 a 4 núcleos. A voz e a transcrição saem da memória após 3 minutos parados, e o modelo após 10.",
    cRowLangLabel: "Idioma",
    cRowLangVal: "O Kepler ouve, escreve e fala em português do Brasil.",
    cRowLicLabel: "Licença",
    cRowLicVal: "Proprietária: livre para instalar, usar e estudar para uso pessoal e não comercial. Modificar, redistribuir, vender ou usar em empresas depende de autorização por escrito. A pasta <code>piper-worker/</code> é GPL-3.0-or-later.",
    instEyebrow: "Instalação",
    instTitle: "Um comando, e ele mostra o que vai fazer",
    instSub: "O instalador lista o que falta, pede confirmação, usa um Python próprio e cria os comandos kepler e kp e um item no menu. Para atualizar, execute de novo.",
    tabScript: "Script de instalação",
    tabSource: "Pelo código",
    tabText: "Só texto",
    scriptTitle: "Instalar com curl",
    scriptNote: "Com --dry-run, ele só mostra o que seria feito. As opções vão no fim: | bash -s -- --text",
    btnReadScript: "Ler o script",
    sourceTitle: "Pelo repositório",
    sourceNote: "O mesmo instalador, a partir de uma cópia que você pode ler antes.",
    textTitle: "Modo texto, sem voz nem microfone",
    textNote: "Mais leve: sem transcrição nem voz. A janela e o KRunner continuam disponíveis no KDE Plasma.",
    btnCopy: "Copiar",
    footLicense: "Proprietário, livre para uso pessoal",
    footRepo: "Repositório",
    footSecurity: "Segurança",
    footLicenseLink: "Licença",
    footApps: "Todos os apps",
    footNote: "O Kepler é um projeto independente, não feito pelo KDE. KDE® e Plasma® são marcas registradas da KDE e.V."
  };

  // Snapshot of the English texts that ship in the markup.
  const en = {};
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    en[el.getAttribute("data-i18n")] = el.textContent.trim();
  });
  document.querySelectorAll("[data-i18n-html]").forEach((el) => {
    en[el.getAttribute("data-i18n-html")] = el.innerHTML.trim();
  });
  const strings = { en: en, pt: pt };

  let currentLang = "en";
  let currentScreen = "chat";

  function resolvedDark() {
    const mode = root.getAttribute("data-theme");
    if (mode === "dark") return true;
    if (mode === "light") return false;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  function shotSrc(name) {
    return "screenshots/" + name + (resolvedDark() ? "-dark" : "") + ".png";
  }

  function syncShots() {
    document.querySelectorAll("img[data-shot]").forEach((img) => {
      const src = shotSrc(img.getAttribute("data-shot"));
      if (img.getAttribute("src") !== src) img.setAttribute("src", src);
    });
  }

  function syncThemeUI() {
    const isDark = resolvedDark();
    sunIcon.style.display = isDark ? "block" : "none";
    moonIcon.style.display = isDark ? "none" : "block";
    themeLabel.textContent = isDark ? extra[currentLang].themeLight : extra[currentLang].themeDark;
    syncShots();
  }

  function applyLang(lang) {
    currentLang = lang;
    root.setAttribute("data-lang", lang);
    root.lang = lang === "pt" ? "pt-BR" : "en";
    langLabel.textContent = lang === "pt" ? "EN" : "PT";
    const dict = strings[lang];
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (dict[key] !== undefined) el.textContent = dict[key];
    });
    document.querySelectorAll("[data-i18n-html]").forEach((el) => {
      const key = el.getAttribute("data-i18n-html");
      if (dict[key] !== undefined) el.innerHTML = dict[key];
    });
    syncThemeUI();
  }

  themeBtn.addEventListener("click", () => {
    root.setAttribute("data-theme", resolvedDark() ? "light" : "dark");
    syncThemeUI();
  });

  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncThemeUI);
  }

  langBtn.addEventListener("click", () => {
    applyLang(currentLang === "pt" ? "en" : "pt");
  });

  document.querySelectorAll(".win-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentScreen = btn.getAttribute("data-screen");
      document.querySelectorAll(".win-tab").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      previewImg.setAttribute("data-shot", currentScreen);
      syncShots();
    });
  });

  document.querySelectorAll(".inst-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.getAttribute("data-install");
      document.querySelectorAll(".inst-tab").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      document.querySelectorAll(".install-pane").forEach((pane) => {
        pane.classList.toggle("active", pane.id === "pane-" + target);
      });
    });
  });

  document.querySelectorAll(".copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const codeEl = document.getElementById(btn.getAttribute("data-copy"));
      if (!codeEl) return;
      try {
        await navigator.clipboard.writeText(codeEl.textContent.trim());
        btn.textContent = extra[currentLang].btnCopied;
        setTimeout(() => {
          btn.textContent = strings[currentLang].btnCopy;
        }, 1600);
      } catch (_) {}
    });
  });

  document.querySelectorAll(".viewport-zoom").forEach((btn) => {
    btn.addEventListener("click", () => {
      const img = btn.querySelector("img");
      lightboxImg.src = img.src;
      lightboxImg.alt = img.alt;
      lightbox.hidden = false;
    });
  });

  lightboxClose.addEventListener("click", () => {
    lightbox.hidden = true;
  });

  lightbox.addEventListener("click", (e) => {
    if (e.target === lightbox) lightbox.hidden = true;
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !lightbox.hidden) lightbox.hidden = true;
  });

  const preferred = (navigator.languages && navigator.languages[0]) || navigator.language || "en";
  applyLang(preferred.toLowerCase().startsWith("pt") ? "pt" : "en");
})();
