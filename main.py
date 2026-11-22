#!/usr/bin/env python3
"""
Assistente Local (Jarvis) com CAVA Visualizer & Modo Híbrido Texto/Voz.

Ponto de entrada principal da aplicação, responsável pelo parsing de argumentos CLI,
orquestração do banner de inicialização, gerenciamento do loop de eventos e despacho
de comandos internos de modalidade (voz, texto, híbrido, offline e modelos).
"""

import argparse
import os
import sys
import threading
from pathlib import Path
from typing import Optional

try:
    import readline  # noqa: F401 - Habilita edição de linha (Delete, setas, Ctrl+L) no input()
except ImportError:
    pass

import numpy as np

# Adiciona o diretório 'src' ao sys.path para resolução de módulos internos
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from colorama import Fore, Style, init
from actions.interaction import Interaction
from config import config

init(autoreset=True)


def parse_args() -> argparse.Namespace:
    """
    Analisa os argumentos passados via linha de comando.

    Returns:
        argparse.Namespace: Objeto contendo os argumentos e opções parseados.
    """
    parser = argparse.ArgumentParser(description="Assistente Local de Voz e Texto (Jarvis)")
    parser.add_argument(
        "-m", "--model",
        type=str,
        default=None,
        help="Define o modelo do Ollama a ser utilizado (ex: 'bonsai-2:4b', 'bonsai-2:9b', 'qwen2.5:3b-instruct')",
    )
    parser.add_argument(
        "-t", "--text",
        action="store_true",
        help="Inicia diretamente em modo texto (digitação e resposta sem áudio)",
    )
    parser.add_argument(
        "-v", "--voice",
        action="store_true",
        help="Inicia diretamente em modo voz (microfone ativo e respostas com Piper + CAVA)",
    )
    parser.add_argument(
        "-y", "--hybrid",
        action="store_true",
        help="Inicia em modo híbrido (digitação no teclado e respostas faladas com CAVA)",
    )
    parser.add_argument(
        "--offline-mode",
        nargs="?",
        const="prompt",
        default=None,
        metavar="MODALIDADE",
        help="Executa totalmente offline (sem internet). Opcionalmente escolha a modalidade: 'voz', 'texto' ou 'hibrido'.",
    )
    parser.add_argument(
        "-w", "--wake", "--wakeword",
        action="store_true",
        dest="wakeword",
        help="Inicia com a detecção de palavra de ativação ('Jarvis') via openWakeWord",
    )
    return parser.parse_args()


def print_banner() -> None:
    """
    Renderiza o banner informativo estilizado no terminal, exibindo o status da conexão,
    modalidade de interação ativa, modelo LLM em uso, sintetizador de voz e atalhos rápidos.
    """
    mode_desc = (
        f"{Fore.GREEN}🎙️ VOZ (Microfone + CAVA Ativo){Style.RESET_ALL}"
        if config.SPEAK_ENABLED and config.LISTEN_ENABLED
        else f"{Fore.YELLOW}⌨️ TEXTO (Silencioso){Style.RESET_ALL}"
        if not config.SPEAK_ENABLED
        else f"{Fore.CYAN}🔀 HÍBRIDO (Teclado + CAVA Falado){Style.RESET_ALL}"
    )

    offline_desc = (
        f"{Fore.RED}🔒 OFFLINE (100% Local - Sem Internet){Style.RESET_ALL}"
        if config.OFFLINE_MODE
        else f"{Fore.GREEN}🌐 ONLINE (Rede & Internet Habilitadas){Style.RESET_ALL}"
    )

    web_desc = (
        f"{Fore.LIGHTBLACK_EX}Desativada (Modo Offline){Style.RESET_ALL}"
        if config.OFFLINE_MODE
        else f"{Fore.GREEN}Chromium Headless / Bing / DDG{Style.RESET_ALL}"
    )

    wake_desc = (
        f"{Fore.GREEN}Ativo (ouvindo 'Jarvis'){Style.RESET_ALL}"
        if config.WAKEWORD_ENABLED
        else f"{Fore.LIGHTBLACK_EX}Desativado (escuta direta){Style.RESET_ALL}"
    )

    print(f"""{Fore.CYAN}
========================================================================
   🤖  ASSISTENTE LOCAL INTELIGENTE (IA + CAVA + CHROMIUM)
========================================================================{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Conexão        :{Style.RESET_ALL} {offline_desc}
{Fore.LIGHTBLACK_EX}• Modalidade     :{Style.RESET_ALL} {mode_desc}
{Fore.LIGHTBLACK_EX}• Wake Word      :{Style.RESET_ALL} {wake_desc}
{Fore.LIGHTBLACK_EX}• Modelo IA      :{Style.RESET_ALL} {Fore.GREEN}{config.OLLAMA_MODEL}{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Navegação Web  :{Style.RESET_ALL} {web_desc}
{Fore.LIGHTBLACK_EX}• Síntese Voz    :{Style.RESET_ALL} {Fore.GREEN}Piper TTS (pt_BR-cadu-medium){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Visualizador   :{Style.RESET_ALL} {Fore.GREEN}CAVA (Ondas de Frequência){Style.RESET_ALL}
{Fore.CYAN}------------------------------------------------------------------------{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}Comandos rápidos a qualquer momento:{Style.RESET_ALL}
  {Fore.YELLOW}/modelo [nome]{Style.RESET_ALL} -> Lista ou altera o modelo do Ollama (ex: /modelo bonsai-2:4b)
  {Fore.YELLOW}/wake [on/off]{Style.RESET_ALL}  -> Ativa ou desativa a escuta sentinela de 'Jarvis'
  {Fore.YELLOW}/texto{Style.RESET_ALL}         -> Alterna para modo texto silencioso
  {Fore.YELLOW}/voz{Style.RESET_ALL}           -> Alterna para modo voz com microfone e CAVA
  {Fore.YELLOW}/hibrido{Style.RESET_ALL}       -> Alterna para digitar e ouvir a resposta falada
  {Fore.YELLOW}/offline{Style.RESET_ALL}       -> Desativa conexões de rede (100% offline)
  {Fore.YELLOW}/online{Style.RESET_ALL}        -> Reativa ferramentas de internet
  {Fore.YELLOW}/compact{Style.RESET_ALL}       -> Compacta histórico resumindo fatos essenciais
  {Fore.YELLOW}/limpar{Style.RESET_ALL}        -> Zera o histórico e o contexto
  {Fore.YELLOW}/ajuda{Style.RESET_ALL}         -> Mostra as skills e comandos
  {Fore.YELLOW}sair{Style.RESET_ALL}           -> Encerra o assistente
{Fore.CYAN}========================================================================{Style.RESET_ALL}
""")


def handle_commands(user_text: str) -> bool:
    """
    Processa comandos de controle de modalidade, modelos ou utilitários inseridos pelo usuário.

    Args:
        user_text: Texto inserido ou transcrito da fala do usuário.

    Returns:
        bool: True se o texto corresponde a um comando interno manipulado com sucesso, False caso contrário.
    """
    cmd = user_text.lower().strip()

    if cmd.startswith("/modelo") or cmd.startswith("/model"):
        parts = user_text.strip().split(maxsplit=1)
        if len(parts) > 1:
            target_model = parts[1].strip()
            msg = config.set_model(target_model)
            print(f"\n{Fore.GREEN}✔ {msg}{Style.RESET_ALL}")
        else:
            available = config.get_available_models()
            print(f"\n{Fore.CYAN}--- MODELOS OLLAMA DISPONÍVEIS ---{Style.RESET_ALL}")
            for m in available:
                active_mark = f" {Fore.GREEN}(em uso){Style.RESET_ALL}" if m == config.OLLAMA_MODEL else ""
                print(f"  • {Fore.YELLOW}{m}{Style.RESET_ALL}{active_mark}")
            print(f"{Fore.LIGHTBLACK_EX}Para trocar de modelo, use: /modelo <nome> (ex: /modelo bonsai-2:4b){Style.RESET_ALL}")
        return True

    elif cmd in ("/wake", "/wakeword", "/wake on", "/wakeword on", "ativar wake", "ativar wakeword"):
        msg = config.set_wakeword(True)
        print(f"\n{Fore.GREEN}✔ {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/wake off", "/wakeword off", "desativar wake", "desativar wakeword", "parar wake", "parar wakeword"):
        msg = config.set_wakeword(False)
        print(f"\n{Fore.YELLOW}⏹️  {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/texto", "/text", "modo texto", "ativar modo texto"):
        msg = config.set_mode("texto")
        print(f"\n{Fore.YELLOW}✔ {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/voz", "/voice", "modo voz", "ativar modo voz"):
        msg = config.set_mode("voz")
        print(f"\n{Fore.GREEN}✔ {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/hibrido", "/hybrid", "modo hibrido"):
        msg = config.set_mode("hibrido")
        print(f"\n{Fore.CYAN}✔ {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/offline", "modo offline", "ativar modo offline"):
        msg = config.set_offline_mode(True)
        print(f"\n{Fore.RED}🔒 {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/online", "modo online", "desativar modo offline"):
        msg = config.set_offline_mode(False)
        print(f"\n{Fore.GREEN}🌐 {msg}{Style.RESET_ALL}")
        return True

    elif cmd in ("/compact", "/compactar", "compactar contexto"):
        from memory.memory import compact_history, get_history_token_estimate
        tokens_before = get_history_token_estimate()
        ok, res = compact_history()
        if ok:
            tokens_after = get_history_token_estimate()
            savings = max(0, tokens_before - tokens_after)
            pct = int((savings / max(1, tokens_before)) * 100)
            print(f"\n{Fore.GREEN}📦 Contexto compactado com sucesso!{Style.RESET_ALL}")
            print(f"{Fore.LIGHTBLACK_EX}   Tokens antes: ~{tokens_before} | Depois: ~{tokens_after} (Economia de ~{pct}% / {savings} tokens){Style.RESET_ALL}")
            print(f"{Fore.CYAN}   Resumo preservado:\n{Style.RESET_ALL}{res}")
        else:
            print(f"\n{Fore.YELLOW}ℹ️ {res}{Style.RESET_ALL}")
        return True

    elif cmd in ("/limpar", "/clear", "/reset", "limpar conversa"):
        from memory.memory import reset_history
        reset_history()
        print(f"\n{Fore.GREEN}🧹 Contexto e histórico limpos com sucesso. Tokens liberados!{Style.RESET_ALL}")
        return True

    elif cmd in ("/ajuda", "/help"):
        print(f"""
{Fore.CYAN}--- SKILLS DISPONÍVEIS ---{Style.RESET_ALL}
1.  {Fore.GREEN}Documentos & Planilhas:{Style.RESET_ALL} "Leia o PDF manual.pdf", "Edite a planilha gastos.xlsx" (100% Offline)
2.  {Fore.GREEN}Arquivos e Códigos:{Style.RESET_ALL} "Crie um script python em ~/Downloads", "Liste a pasta Downloads" (100% Offline)
3.  {Fore.GREEN}Visão e Imagens (OCR / Moondream):{Style.RESET_ALL} "Analise o print print.png", "O que tem nesta imagem?" (100% Offline)
4.  {Fore.GREEN}Sistema e Volume:{Style.RESET_ALL} "Qual o status do PC?", "Aumente o volume", "Que horas são?" (100% Offline)
5.  {Fore.GREEN}Temporizadores & Pomodoro:{Style.RESET_ALL} "Coloque um timer de 15 minutos para o café", "Status do timer" (100% Offline)
6.  {Fore.GREEN}Diagnóstico de Rede:{Style.RESET_ALL} "Qual é o meu IP?", "Faça um teste de ping", "Status do Wi-Fi" (100% Offline)
7.  {Fore.GREEN}Área de Transferência:{Style.RESET_ALL} "Copie a resposta para o clipboard", "O que está copiado?" (100% Offline)
8.  {Fore.GREEN}Notificações Desktop:{Style.RESET_ALL} "Me avise na tela quando terminar" (100% Offline)
9.  {Fore.GREEN}Aplicativos Locais:{Style.RESET_ALL} "Abra o Firefox", "Feche o Dolphin" (100% Offline)
10. {Fore.GREEN}Lembretes / Memória:{Style.RESET_ALL} "Lembre-me de pagar a conta", "Quais são meus lembretes?" (100% Offline)
11. {Fore.GREEN}Navegação Web e Abertura no Navegador:{Style.RESET_ALL} "Pesquise sobre X", "Abra o site pesquisado no navegador" (Requer Online)
12. {Fore.GREEN}Clima em Tempo Real:{Style.RESET_ALL} "Como está o tempo em São Paulo?" (Requer Online)
13. {Fore.GREEN}Base de Estudo (RAG Local):{Style.RESET_ALL} "Estude o diretório ~/estudos", "Tire dúvidas sobre a matéria" (100% Offline)
14. {Fore.GREEN}Containers Docker:{Style.RESET_ALL} "Quais containers estão rodando?", "Docker stats", "Reinicie o container api" (100% Offline)
15. {Fore.GREEN}Portas & Sockets (ss/lsof):{Style.RESET_ALL} "Quais portas estão abertas?", "Quem está usando a porta 11434?" (100% Offline)
16. {Fore.GREEN}Desktop Wayland & Print:{Style.RESET_ALL} "Tire um print da tela e me diga o que vê", "Bloqueie a tela", "Suspenda o PC" (100% Offline)
17. {Fore.GREEN}Consultor Google Gemini:{Style.RESET_ALL} "Pergunte ao Gemini como funciona X", "Abra o Gemini no Chromium" (Requer Online)
""")
        return True

    return False


def select_interaction_mode_interactive() -> str:
    """
    Apresenta um menu interativo para escolha de modalidade caso não informada via CLI.

    Returns:
        str: Modalidade selecionada ('voz', 'texto' ou 'hibrido').
    """
    print(f"""{Fore.YELLOW}
╔══════════════════════════════════════════════════════════════════════╗
║  🔒 MODO OFFLINE ATIVADO (100% Local / Sem Acesso à Internet)        ║
╚══════════════════════════════════════════════════════════════════════╝{Style.RESET_ALL}
Escolha a modalidade de interação:
  {Fore.GREEN}[1] 🎙️  Voz{Style.RESET_ALL}     -> Microfone ativo e respostas faladas com CAVA
  {Fore.YELLOW}[2] ⌨️  Texto{Style.RESET_ALL}   -> Digitação no teclado e respostas silenciosas
  {Fore.CYAN}[3] 🔀  Híbrido{Style.RESET_ALL} -> Digitação no teclado e respostas faladas com CAVA
""")
    try:
        choice = input(f"{Fore.LIGHTCYAN_EX}Selecione a opção [1-3] (padrão: 1): {Style.RESET_ALL}").strip()
        if choice in ("2", "texto", "text"):
            return "texto"
        elif choice in ("3", "hibrido", "hybrid"):
            return "hibrido"
        return "voz"
    except (EOFError, KeyboardInterrupt):
        return "voz"


def main() -> None:
    """
    Ponto de entrada do loop de execução principal.
    Inicializa parâmetros, descarrega modelos ociosos da RAM e escuta as entradas do usuário.
    """
    args = parse_args()

    # Configuração de Modelo Ollama personalizado via CLI
    if args.model:
        config.set_model(args.model)

    # Configuração de Modo Offline
    if args.offline_mode is not None:
        config.set_offline_mode(True)
        raw_mode = args.offline_mode.lower().strip()

        if raw_mode in ("texto", "text", "2"):
            config.set_mode("texto")
        elif raw_mode in ("voz", "voice", "1"):
            config.set_mode("voz")
        elif raw_mode in ("hibrido", "hybrid", "3"):
            config.set_mode("hibrido")
        elif args.text:
            config.set_mode("texto")
        elif args.hybrid:
            config.set_mode("hibrido")
        elif args.voice:
            config.set_mode("voz")
        else:
            chosen = select_interaction_mode_interactive()
            config.set_mode(chosen)
    else:
        if args.text:
            config.set_mode("texto")
        elif args.hybrid:
            config.set_mode("hibrido")
        elif args.voice:
            config.set_mode("voz")

    if args.wakeword:
        config.set_wakeword(True)

    print_banner()

    # Limpa outros modelos da RAM e mantém apenas o modelo ativo
    config.unload_inactive_models(keep_model=config.OLLAMA_MODEL)

    # Pré-aquece Ollama, Whisper, Piper e WakeWord em segundo plano para resposta instantânea
    def _warmup_models() -> None:
        """Pré-carrega modelos ativos na RAM em paralelo ao início da sessão."""
        def _warm_ollama() -> None:
            try:
                import requests
                requests.post(
                    "http://localhost:11434/api/chat",
                    json={
                        "model": config.OLLAMA_MODEL,
                        "messages": [{"role": "user", "content": "1"}],
                        "options": {"num_predict": 1},
                        "keep_alive": "30m",
                    },
                    timeout=15,
                )
            except Exception:
                pass

        def _warm_audio() -> None:
            try:
                if config.SPEAK_ENABLED:
                    config.get_piper_voice()
                if config.LISTEN_ENABLED:
                    config.get_whisper()
                if config.WAKEWORD_ENABLED:
                    from actions.wakeword import wakeword_detector
                    wakeword_detector._ensure_model()
            except Exception:
                pass

        threading.Thread(target=_warm_ollama, daemon=True).start()
        threading.Thread(target=_warm_audio, daemon=True).start()

    _warmup_models()

    # Saudação inicial (falada se modo voz, apenas texto se modo texto)
    try:
        Interaction.talk("Assistente pronto. Como posso ajudar você hoje?")
    except Exception as e:
        print(f"{Fore.YELLOW}[Aviso inicial: {e}]{Style.RESET_ALL}")

    try:
        while True:
            audio_or_text = Interaction.record()
            if audio_or_text is None:
                continue
            if isinstance(audio_or_text, str) and not audio_or_text.strip():
                continue
            if isinstance(audio_or_text, np.ndarray) and audio_or_text.size == 0:
                continue

            user_text = Interaction.transcribe(audio_or_text)
            if not user_text:
                continue

            # Processa comandos internos de modalidade
            if handle_commands(user_text):
                continue

            # Exibe a transcrição apenas quando a entrada não foi digitada diretamente no prompt do terminal
            if not (isinstance(audio_or_text, str) and audio_or_text.startswith("__TEXT_PROMPTED__:")):
                print(f"\n{Fore.LIGHTGREEN_EX}👤 Você:{Style.RESET_ALL} {user_text}")

            if user_text.lower().strip() in ("sair", "encerrar", "tchau", "fechar", "exit", "quit"):
                Interaction.talk("Até logo! Tenha um ótimo dia.")
                break

            # Processa raciocínio e ferramentas com Ollama (com streaming + Piper TTS por sentença)
            Interaction.ask_and_talk(user_text)

    except KeyboardInterrupt:
        print(f"\n{Fore.YELLOW}Encerrando assistente de voz... Até mais!{Style.RESET_ALL}")
        sys.exit(0)


if __name__ == "__main__":
    main()
