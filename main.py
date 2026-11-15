#!/usr/bin/env python3
"""
Assistente Local (Jarvis) com CAVA Visualizer & Modo Híbrido Texto/Voz
"""

import argparse
import os
import sys
from pathlib import Path

# Adiciona o diretório 'src' ao sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from colorama import Fore, Style, init
from actions.interaction import Interaction
from config import config

init(autoreset=True)


def parse_args():
    parser = argparse.ArgumentParser(description="Assistente Local de Voz e Texto (Jarvis)")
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
    return parser.parse_args()


def print_banner():
    mode_desc = (
        f"{Fore.GREEN}🎙️ VOZ (Microfone + CAVA Ativo){Style.RESET_ALL}"
        if config.SPEAK_ENABLED and config.LISTEN_ENABLED
        else f"{Fore.YELLOW}⌨️ TEXTO (Silencioso){Style.RESET_ALL}"
        if not config.SPEAK_ENABLED
        else f"{Fore.CYAN}🔀 HÍBRIDO (Teclado + CAVA Falado){Style.RESET_ALL}"
    )

    print(f"""{Fore.CYAN}
========================================================================
   🤖  ASSISTENTE LOCAL INTELIGENTE (IA + CAVA + CHROMIUM)
========================================================================{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Modo Atual     :{Style.RESET_ALL} {mode_desc}
{Fore.LIGHTBLACK_EX}• Modelo IA      :{Style.RESET_ALL} {Fore.GREEN}{config.OLLAMA_MODEL}{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Navegação Web  :{Style.RESET_ALL} {Fore.GREEN}Chromium Headless (Ativo){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Síntese Voz    :{Style.RESET_ALL} {Fore.GREEN}Piper TTS (pt_BR-faber-medium){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Visualizador   :{Style.RESET_ALL} {Fore.GREEN}CAVA (Ondas de Frequência){Style.RESET_ALL}
{Fore.CYAN}------------------------------------------------------------------------{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}Comandos rápidos a qualquer momento:{Style.RESET_ALL}
  {Fore.YELLOW}/texto{Style.RESET_ALL}  -> Alterna para modo texto silencioso
  {Fore.YELLOW}/voz{Style.RESET_ALL}    -> Alterna para modo voz com CAVA
  {Fore.YELLOW}/hibrido{Style.RESET_ALL}-> Alterna para digitar e ouvir a resposta falada
  {Fore.YELLOW}/ajuda{Style.RESET_ALL}  -> Mostra as skills e comandos
  {Fore.YELLOW}sair{Style.RESET_ALL}    -> Encerra o assistente
{Fore.CYAN}========================================================================{Style.RESET_ALL}
""")


def handle_commands(user_text: str) -> bool:
    """Verifica e executa comandos de controle de modalidade."""
    cmd = user_text.lower().strip()

    if cmd in ("/texto", "/text", "modo texto", "ativar modo texto"):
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

    elif cmd in ("/ajuda", "/help"):
        print(f"""
{Fore.CYAN}--- SKILLS DISPONÍVEIS ---{Style.RESET_ALL}
1. {Fore.GREEN}Navegação Web (Chromium Headless):{Style.RESET_ALL} "Pesquise na web sobre...", "Acesse o site..."
2. {Fore.GREEN}Clima em Tempo Real:{Style.RESET_ALL} "Como está o tempo em São Paulo?"
3. {Fore.GREEN}Aplicativos:{Style.RESET_ALL} "Abra o Firefox", "Abra o Kate", "Feche o Dolphin"
4. {Fore.GREEN}Arquivos e Pastas:{Style.RESET_ALL} "Liste a pasta Downloads", "Procure arquivos .java"
5. {Fore.GREEN}Sistema e Volume:{Style.RESET_ALL} "Qual o status do PC?", "Aumente o volume", "Que horas são?"
6. {Fore.GREEN}Lembretes / Memória:{Style.RESET_ALL} "Anote que...", "Quais são meus lembretes?"
""")
        return True

    return False


def main() -> None:
    args = parse_args()
    if args.text:
        config.set_mode("texto")
    elif args.hybrid:
        config.set_mode("hibrido")
    elif args.voice:
        config.set_mode("voz")

    print_banner()

    # Saudação inicial (falada se modo voz, apenas texto se modo texto)
    try:
        Interaction.talk("Assistente pronto. Como posso ajudar você hoje?")
    except Exception as e:
        print(f"{Fore.YELLOW}[Aviso inicial: {e}]{Style.RESET_ALL}")

    try:
        while True:
            audio_or_text = Interaction.record()
            if not audio_or_text:
                continue

            user_text = Interaction.transcribe(path_wav=audio_or_text)
            if not user_text:
                continue

            # Processa comandos internos de modalidade
            if handle_commands(user_text):
                continue

            print(f"\n{Fore.LIGHTGREEN_EX}👤 Você:{Style.RESET_ALL} {user_text}")

            if user_text.lower().strip() in ("sair", "encerrar", "tchau", "fechar", "exit", "quit"):
                Interaction.talk("Até logo! Tenha um ótimo dia.")
                break

            # Processa raciocínio e ferramentas com Ollama
            response = Interaction.ask(user_text)

            # Apresenta a resposta (falada com CAVA ou puramente em texto)
            Interaction.talk(response)

    except KeyboardInterrupt:
        print(f"\n{Fore.YELLOW}Encerrando assistente de voz... Até mais!{Style.RESET_ALL}")
        sys.exit(0)


if __name__ == "__main__":
    main()
