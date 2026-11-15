#!/usr/bin/env python3
"""
Assistente de Voz Local (Jarvis) com CAVA Visualizer & Chromium Headless
Executado diretamente no terminal.
"""

import os
import sys
from pathlib import Path

# Adiciona o diretório 'src' ao sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from colorama import Fore, Style, init
from actions.interaction import Interaction
from config import config

init(autoreset=True)

BANNER = f"""{Fore.CYAN}
========================================================================
   🎙️  ASSISTENTE DE VOZ LOCAL COM IA & CAVA (LINUX / CACHYOS)
========================================================================{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Modelo IA      :{Style.RESET_ALL} {Fore.GREEN}{config.OLLAMA_MODEL}{Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Navegação Web  :{Style.RESET_ALL} {Fore.GREEN}Chromium Headless (Ativo){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Voz & TTS      :{Style.RESET_ALL} {Fore.GREEN}Piper (pt_BR-faber-medium){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Visualizador   :{Style.RESET_ALL} {Fore.GREEN}CAVA (Ondas Sonoras){Style.RESET_ALL}
{Fore.LIGHTBLACK_EX}• Skills Ativas  :{Style.RESET_ALL} {Fore.GREEN}browser, weather, application, filesystem, terminal, memory{Style.RESET_ALL}
{Fore.CYAN}========================================================================{Style.RESET_ALL}
{Fore.YELLOW}Dica: Pressione ENTER para falar ou digite seu texto diretamente.{Style.RESET_ALL}
{Fore.YELLOW}Para sair, fale ou digite 'sair' ou pressione Ctrl+C.{Style.RESET_ALL}
"""


def main() -> None:
    print(BANNER)

    # Saudação inicial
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
                print(f"{Fore.LIGHTBLACK_EX}(Nenhum áudio ou texto detectado, tente novamente...){Style.RESET_ALL}")
                continue

            print(f"\n{Fore.LIGHTGREEN_EX}👤 Você:{Style.RESET_ALL} {user_text}")

            if user_text.lower().strip() in ("sair", "encerrar", "tchau", "fechar", "exit", "quit"):
                Interaction.talk("Até logo! Tenha um ótimo dia.")
                break

            # Processa raciocínio e ferramentas com Ollama
            response = Interaction.ask(user_text)

            # Fala a resposta e transmite as ondas no CAVA
            Interaction.talk(response)

    except KeyboardInterrupt:
        print(f"\n{Fore.YELLOW}Encerrando assistente de voz... Até mais!{Style.RESET_ALL}")
        sys.exit(0)


if __name__ == "__main__":
    main()
