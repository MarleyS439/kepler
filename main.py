#!/usr/bin/env python3
"""
Kepler: assistente local de voz e texto.

Ponto de entrada: interpreta os argumentos, prepara os modelos em segundo plano e
conduz o loop de conversa.
"""

import argparse
import os
import stat
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from config import config  # noqa: E402

# O que cabe no contexto do modelo é bem menos; o excesso só serviria para a busca do trecho relevante
MAX_PIPED_BYTES = 400_000

MODES = {
    "voz": "voz", "voice": "voz", "1": "voz",
    "texto": "texto", "text": "texto", "2": "texto",
    "hibrido": "hibrido", "híbrido": "hibrido", "hybrid": "hibrido", "3": "hibrido",
}


def parse_args() -> argparse.Namespace:
    """Analisa os argumentos da linha de comando."""
    parser = argparse.ArgumentParser(
        prog=os.getenv("KEPLER_COMMAND") or "kepler",
        description="Kepler: assistente local de voz e texto. Sem argumentos, abre a conversa no terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""exemplos:
  kp que horas são                     responde e encerra
  kp /status                           executa um comando; /ajuda lista todos
  git diff | kp resuma as mudanças     usa a saída de outro programa
  kp explique recursão > resposta.md   grava só o texto da resposta
  kp --desktop                         abre a janela do KDE Plasma (--desktop --help mostra as opções dela)

Use aspas se a pergunta tiver ?, *, ' ou outros símbolos que o seu shell interpreta.""",
    )
    parser.add_argument("pergunta", nargs="*", help="pergunta, pedido ou /comando: responde em texto e encerra")
    parser.add_argument("-m", "--model", help="modelo do Ollama (ex: qwen2.5:3b-instruct)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-t", "--text", dest="mode", action="store_const", const="texto", help="digitar e ler, sem áudio")
    mode.add_argument("-v", "--voice", dest="mode", action="store_const", const="voz", help="falar e ouvir (padrão)")
    mode.add_argument("-y", "--hybrid", dest="mode", action="store_const", const="hibrido", help="digitar e ouvir a resposta")
    parser.add_argument(
        "--offline-mode", nargs="?", const="", default=None, metavar="MODALIDADE",
        help="bloqueia ferramentas de internet; aceita a modalidade: voz, texto ou hibrido",
    )
    parser.add_argument("--bridge", action="store_true", help=argparse.SUPPRESS)  # Usado pela janela: ver src/ui/bridge.py
    parser.add_argument("-w", "--wake", "--wakeword", dest="wakeword", action="store_true", help="espera você chamar pelo nome")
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
    """Carrega em segundo plano a voz e o detector da palavra de ativação. O Whisper só carrega quando alguém fala."""

    def _run() -> None:
        try:
            if config.SPEAK_ENABLED:
                config.piper.get()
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
    from ui import events, prompt
    from ui.commands import handle_command, is_exit

    while True:
        try:
            text = Interaction.read()
            if not text:
                continue
            with prompt.working():
                if is_exit(text):
                    if not events.active():
                        Interaction.talk("Até logo!")
                    return
                if not handle_command(text):
                    Interaction.ask(text)
        except KeyboardInterrupt:
            # Com a barra, Ctrl+C só chega aqui para cancelar o pedido atual; sair é com a linha vazia
            if not prompt.is_active():
                raise


def piped_input() -> str:
    """Texto que outro programa ou um arquivo mandou pela entrada padrão; vazio se ela for o terminal."""
    try:
        mode = os.fstat(sys.stdin.fileno()).st_mode
    except (AttributeError, OSError, ValueError):
        return ""
    if not (stat.S_ISFIFO(mode) or stat.S_ISREG(mode)):
        return ""
    data = sys.stdin.buffer.read(MAX_PIPED_BYTES + 1)
    if len(data) > MAX_PIPED_BYTES:
        print(f"A entrada é longa: usei só os primeiros {MAX_PIPED_BYTES // 1000} kB.", file=sys.stderr)
    return data[:MAX_PIPED_BYTES].decode("utf-8", errors="replace").strip()


def answer_once(question: str) -> int:
    """Responde a uma pergunta, ou executa um comando, e devolve o código de saída do programa."""
    from actions.interaction import Interaction, PlainOutput
    from core.agent import agent
    from memory.active_context import ATTACHED_CHARS, active_context
    from ui.commands import handle_command

    attached = piped_input()
    if attached:
        # Vira o documento aberto só desta execução: a pergunta é respondida com base nele
        active_context.attach("entrada do terminal", attached)
        if len(attached) > ATTACHED_CHARS:
            print("O texto é longo: o modelo vai ler só os trechos mais ligados à pergunta.", file=sys.stderr)
    elif handle_command(question):
        return 0
    if sys.stdout.isatty():
        return 0 if Interaction.ask(question) else 1
    reply = agent.run(question, PlainOutput())
    print()
    return 1 if reply.error else 0


def serve_window() -> None:
    """Atende a janela (src/desktop), que conversa com este processo pela entrada e saída padrão."""
    from core import llm
    from ui import bridge

    window = bridge.start()
    warm_audio()
    try:
        conversation_loop()
    finally:
        window.stop()
        llm.unload()


def main() -> None:
    """Inicia o assistente."""
    args = parse_args()
    configure(args)
    if args.bridge:
        serve_window()
        return

    from core import llm
    from ui import prompt
    from ui.render import banner

    try:
        if args.pergunta:
            sys.exit(answer_once(" ".join(args.pergunta)))
        llm.warmup_async()
        warm_audio()
        prompt.start()
        try:
            banner()
            conversation_loop()
        finally:
            prompt.stop()
            llm.unload()
    except KeyboardInterrupt:
        print()
        sys.exit(130 if args.pergunta else 0)


if __name__ == "__main__":
    main()
