#!/usr/bin/env python3
"""
Jarvis: assistente local de voz e texto.

Ponto de entrada: interpreta os argumentos, prepara os modelos em segundo plano e
conduz o loop de conversa.
"""

import argparse
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from config import config  # noqa: E402

MODES = {
    "voz": "voz", "voice": "voz", "1": "voz",
    "texto": "texto", "text": "texto", "2": "texto",
    "hibrido": "hibrido", "híbrido": "hibrido", "hybrid": "hibrido", "3": "hibrido",
}


def parse_args() -> argparse.Namespace:
    """Analisa os argumentos da linha de comando."""
    parser = argparse.ArgumentParser(description="Jarvis: assistente local de voz e texto")
    parser.add_argument("pergunta", nargs="*", help="faz uma única pergunta, responde em texto e encerra")
    parser.add_argument("-m", "--model", help="modelo do Ollama (ex: qwen2.5:3b-instruct)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-t", "--text", dest="mode", action="store_const", const="texto", help="digitar e ler, sem áudio")
    mode.add_argument("-v", "--voice", dest="mode", action="store_const", const="voz", help="falar e ouvir (padrão)")
    mode.add_argument("-y", "--hybrid", dest="mode", action="store_const", const="hibrido", help="digitar e ouvir a resposta")
    parser.add_argument(
        "--offline-mode", nargs="?", const="", default=None, metavar="MODALIDADE",
        help="bloqueia ferramentas de internet; aceita a modalidade: voz, texto ou hibrido",
    )
    parser.add_argument("-w", "--wake", "--wakeword", dest="wakeword", action="store_true", help="espera a palavra 'Jarvis'")
    return parser.parse_args()


def choose_mode() -> str:
    """Pergunta a modalidade quando o modo offline é iniciado sem uma."""
    from ui.theme import console

    console.print("\n  [accent]1[/] voz      falar e ouvir\n  [accent]2[/] texto    digitar e ler\n  [accent]3[/] híbrido  digitar e ouvir\n")
    try:
        return MODES.get(input("  Modalidade [1]: ").strip().lower(), "voz")
    except (EOFError, KeyboardInterrupt):
        return "voz"


def configure(args: argparse.Namespace) -> None:
    """Aplica os argumentos à configuração da sessão."""
    if args.model:
        message = config.set_model(args.model)
        if "não está instalado" in message:
            sys.exit(message)
    mode = args.mode
    if args.offline_mode is not None:
        config.set_offline_mode(True)
        mode = MODES.get(args.offline_mode.strip().lower()) or mode or ("texto" if args.pergunta else choose_mode())
    if args.pergunta:
        mode = mode if mode == "hibrido" else "texto"
    if mode:
        config.set_mode(mode)
    if args.wakeword and not args.pergunta:
        config.set_wakeword(True)


def warm_audio() -> None:
    """Carrega em segundo plano os modelos de fala e escuta da modalidade ativa."""

    def _run() -> None:
        try:
            if config.SPEAK_ENABLED:
                config.get_piper_voice()
            if config.LISTEN_ENABLED:
                config.get_whisper()
            if config.WAKEWORD_ENABLED:
                from actions.wakeword import wakeword_detector

                wakeword_detector._ensure_model()
        except Exception:
            # O carregamento é refeito, com mensagem de erro, no primeiro uso
            pass

    threading.Thread(target=_run, daemon=True).start()


def conversation_loop() -> None:
    """Lê mensagens e responde até o usuário encerrar."""
    from actions.interaction import Interaction
    from ui import prompt
    from ui.commands import handle_command, is_exit

    while True:
        try:
            text = Interaction.read()
            if not text:
                continue
            with prompt.working():
                if is_exit(text):
                    Interaction.talk("Até logo!")
                    return
                if not handle_command(text):
                    Interaction.ask(text)
        except KeyboardInterrupt:
            # Com a barra, Ctrl+C só chega aqui para cancelar o pedido atual; sair é com a linha vazia
            if not prompt.is_active():
                raise


def main() -> None:
    """Inicia o assistente."""
    args = parse_args()
    configure(args)

    from actions.interaction import Interaction
    from core import llm
    from ui import prompt
    from ui.render import banner

    try:
        if args.pergunta:
            Interaction.ask(" ".join(args.pergunta))
            return
        banner()
        llm.warmup_async()
        warm_audio()
        prompt.start()
        try:
            conversation_loop()
        finally:
            prompt.stop()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
