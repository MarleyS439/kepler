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
from typing import Any, List

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

# Conexões resilientes a redes com IPv6 quebrado (ver core/net_resilience).
# Antes de qualquer skill usar requests, para já valer na primeira chamada.
from core import net_resilience  # noqa: E402
net_resilience.install()

from config import config  # noqa: E402
from core import version  # noqa: E402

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
  kp /status                           executa um comando; /help lista todos
  git diff | kp resuma as mudanças     usa a saída de outro programa
  kp explique recursão > resposta.md   grava só o texto da resposta
  kp --desktop                         abre a janela do KDE Plasma (--desktop --help mostra as opções dela)
  kp --avaliar qwen2.5:3b qwen3.5:4b   compara modelos com os mesmos pedidos

navegador (abre na hora, sem esperar o modelo):
  kp kde.org                           abre o site no navegador (Konstela, se instalado)
  kp -d receita de pão                 pesquisa no DuckDuckGo (-g: Google)
  kp -b yt lofi                        pesquisa com um atalho de buscador do Konstela
  kp -p banco.com.br                   abre numa aba anônima (-o: abrir endereço explícito)

Use aspas se a pergunta tiver ?, *, ' ou outros símbolos que o seu shell interpreta.""",
    )
    parser.add_argument("pergunta", nargs="*", help="pergunta, pedido ou /comando: responde em texto e encerra")
    parser.add_argument("-V", "--versao", "--version", action="version", version=f"%(prog)s {version.full()}")
    parser.add_argument("-m", "--model", help="modelo do Ollama (ex: qwen2.5:3b-instruct)")
    parser.add_argument("--llamafile", metavar="ARQUIVO_OU_URL", help="usa um arquivo .llamafile/.gguf ou URL de servidor llamafile como motor local")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-t", "--text", dest="mode", action="store_const", const="texto", help="digitar e ler, sem áudio (padrão)")
    mode.add_argument("-v", "--voice", dest="mode", action="store_const", const="voz", help="falar e ouvir")
    mode.add_argument("-y", "--hybrid", dest="mode", action="store_const", const="hibrido", help="digitar e ouvir a resposta")
    parser.add_argument(
        "--offline-mode", nargs="?", const="", default=None, metavar="MODALIDADE",
        help="bloqueia ferramentas de internet; aceita a modalidade: voz, texto ou hibrido",
    )
    parser.add_argument(
        "--avaliar", nargs="*", metavar="MODELO",
        help="faz uma lista fixa de pedidos e confere as respostas, no modelo atual ou nos indicados",
    )
    parser.add_argument(
        "--importar-avaliacoes", action="store_true",
        help="copia as respostas avaliadas como ruins para os casos da avaliação, para você dizer o que esperava",
    )
    parser.add_argument("--bridge", action="store_true", help=argparse.SUPPRESS)  # Usado pela janela: ver src/ui/bridge.py
    parser.add_argument("--konstela", action="store_true", help=argparse.SUPPRESS)  # Painel embutido no navegador Konstela
    parser.add_argument("-w", "--wake", "--wakeword", dest="wakeword", action="store_true", help="espera você chamar pelo nome")
    parser.add_argument("--code", action="store_true", help="inicia explicitamente no modo kepler-code (codificação no terminal)")
    parser.add_argument("--no-code", action="store_true", help="desativa o modo kepler-code no terminal")
    parser.add_argument("--offline", action="store_true", help="modo 100%% offline em texto (sem internet, ideal com Ollama ou llamafile)")
    parser.add_argument(
        "--approval", choices=("ask", "auto-edit", "plan"), default=None,
        help="política de aprovação no kepler-code: ask, auto-edit ou plan",
    )
    parser.add_argument(
        "--engine", choices=("kepler", "antigravity"), default=None,
        help="escolhe o motor da sessão: kepler (Python, leve/offline) ou antigravity (SDK)",
    )
    parser.add_argument("--workspace", metavar="PASTA", help="diretório do projeto para o kepler-code")
    parser.add_argument("--anexar", metavar="ARQUIVO", help="abre a conversa (texto) já com o conteúdo do arquivo anexado como contexto")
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
    # Subcomando `kepler code [pedido...]` / `kp code [pedido...]`
    if getattr(args, "pergunta", None) and args.pergunta[0].lower() == "code":
        args.pergunta = args.pergunta[1:]
        args.code = True
    if getattr(args, "workspace", None):
        try:
            config.set_code_workspace(str(args.workspace))
        except FileNotFoundError as exc:
            sys.exit(str(exc))
    if getattr(args, "approval", None):
        try:
            config.set_code_approval(str(args.approval))
        except ValueError as exc:
            sys.exit(str(exc))
    if getattr(args, "llamafile", None):
        target = str(args.llamafile).strip()
        if target.startswith(("http://", "https://")):
            config.set_llamafile_url(target)
        else:
            try:
                config.set_llamafile_path(target)
            except FileNotFoundError as exc:
                sys.exit(str(exc))
        config.set_local_backend("llamafile")
    if args.model:
        message = config.set_model(args.model)
        if "não está instalado" in message:
            sys.exit(message)
    mode = args.mode
    if getattr(args, "offline", False):
        config.set_offline_mode(True)
        mode = mode or "texto"
    elif args.offline_mode is not None:
        config.set_offline_mode(True)
        mode = MODES.get(args.offline_mode.strip().lower()) or mode or ("texto" if (args.pergunta or getattr(args, "code", False)) else choose_mode())
    if args.pergunta:
        mode = mode if mode == "hibrido" else "texto"
    elif (args.anexar or getattr(args, "code", False)) and not mode:
        mode = "texto"
    if mode:
        config.set_mode(mode)
    if args.wakeword and not args.pergunta:
        config.set_wakeword(True)
    if getattr(args, "code", False) or (not args.bridge and not getattr(args, "no_code", False)):
        config.set_code_mode(True)
    if getattr(args, "engine", None):
        if config.CODE_MODE:
            config.set_code_engine_override(str(args.engine))
        else:
            config.set_engine(str(args.engine))


def warm_audio() -> None:
    """
    Carrega em segundo plano o detector da palavra de ativação. A voz (uns 130 a 300 MB) e o Whisper só carregam quando
    alguém começa a digitar ou a falar (core/llm.py, wake), a tempo da resposta.
    """

    def _run() -> None:
        try:
            if config.WAKEWORD_ENABLED:
                from actions.wakeword import wakeword_detector

                wakeword_detector._ensure_model()
        except Exception:
            # O carregamento é refeito, com mensagem de erro, no primeiro uso
            pass

    threading.Thread(target=_run, daemon=True).start()


def _run_command(text: str) -> bool:
    """Executa um comando interno. Um erro nele vira aviso, sem derrubar o assistente nem a janela."""
    import traceback

    from ui.commands import handle_command
    from ui.render import notice

    try:
        return handle_command(text)
    except Exception as exc:

        traceback.print_exc(file=sys.stderr)
        notice(f"O comando falhou ({exc.__class__.__name__}: {exc}). O Kepler continua funcionando.", "error", "✗")
        return True


def _handle_turn(text: str) -> bool:
    """Processa uma entrada do usuário; retorna True se ela pedir para encerrar."""
    from actions.interaction import Interaction
    from ui import events, prompt
    from ui.commands import is_exit

    with prompt.working():
        if is_exit(text):
            if not events.active():
                Interaction.talk("Até logo!")
            return True
        if not _run_command(text):
            Interaction.ask(text)
    return False


def conversation_loop(initial_question: str = "") -> None:
    """Lê mensagens e responde até o usuário encerrar."""
    from actions.interaction import Interaction
    from ui import prompt

    if initial_question and _handle_turn(initial_question):
        return

    while True:
        try:
            text = Interaction.read()
            if not text:
                continue
            if _handle_turn(text):
                return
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


def attach_context_file(path: str) -> None:
    """Anexa um arquivo como contexto desta sessão interativa (usado por --anexar)."""
    from memory.active_context import active_context
    from ui.render import notice

    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            text = file.read()
    except OSError as exc:
        notice(f"Não consegui ler o contexto de {path}: {exc}", "warn", "·")
        return
    if not text.strip():
        notice(f"O arquivo {path} está vazio.", "warn", "·")
        return
    active_context.attach(os.path.basename(path), text)
    notice("Contexto anexado a esta conversa. Pode perguntar sobre ele.", "ok", "·")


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


def run_evaluation(models: List[str]) -> int:
    """Roda a avaliação automática e mostra o resultado de cada caso e a comparação entre os modelos."""
    from rich.table import Table

    from core import evaluation
    from ui.theme import console

    for model in models:
        message = config.set_model(model)
        if "não está instalado" in message:
            console.print(f"[error]{message}[/]")
            return 1
    models = models or [config.OLLAMA_MODEL]
    cases = evaluation.load_cases()
    waiting = len(evaluation.load_cases(include_review=True)) - len(cases)
    thinking = "ligado, nos modelos que têm" if config.THINKING else "desligado"
    console.print(f"\n  {len(cases)} casos em {', '.join(models)}, com {config.NUM_THREAD} núcleos e raciocínio {thinking}. "
                  "As ferramentas são simuladas.")
    if waiting:
        console.print(f"  [dim2]{waiting} casos importados esperam revisão em {evaluation.USER_CASES}[/]")

    def show(model: str, result: Any) -> None:
        mark = "[ok]✓[/]" if result.ok else "[error]✗[/]"
        first = f"{result.first_token:.1f}s" if result.first_token is not None else "-"
        detail = "; ".join(result.problems) if result.problems else ", ".join(result.tools)
        console.print(f"  {mark} {result.id:<20} {result.seconds:>5.1f}s  1ª palavra {first:>6}  [dim2]{detail}[/]")

    summaries = evaluation.evaluate(models, cases, show)
    table = Table(title="Resumo", title_justify="left", box=None, padding=(0, 2))
    for column in ("modelo", "acertos", "tempo (mediana)", "1ª palavra (mediana)", "tokens/s"):
        table.add_column(column)
    for model, summary in summaries.items():
        table.add_row(model, f"{summary['passed']}/{summary['total']}", f"{summary['median_seconds']}s",
                      f"{summary['median_first_token']}s", str(summary["median_speed"]))
    console.print()
    console.print(table)
    console.print(f"\n  [dim2]Detalhes em {evaluation.RESULTS_DIR}[/]")
    return 0


def serve_window(*, konstela: bool = False) -> None:
    """Atende a janela (src/desktop ou Konstela), que conversa com este processo pela entrada e saída padrão."""
    from core import llm
    from ui import bridge

    from skills.mcp import skill as mcp

    window = bridge.start(konstela=konstela)
    # No painel do navegador priorizamos baixo uso de memória e escopo dedicado ao browser
    if not konstela:
        warm_audio()
        mcp.start_all()
    try:
        conversation_loop()
    finally:
        if not konstela:
            mcp.stop_all()
        window.stop()
        llm.unload()


def main() -> None:
    """Inicia o assistente."""
    args = parse_args()
    configure(args)
    if args.bridge:
        serve_window(konstela=bool(getattr(args, "konstela", False)))
        return
    if args.importar_avaliacoes:
        from core import evaluation

        added = evaluation.import_ratings()
        print(f"{added} respostas ruins viraram casos. Diga o que esperava de cada uma em {evaluation.USER_CASES} "
              "e mude \"revisar\" para false para elas contarem na avaliação.")
        return
    if args.avaliar is not None:
        sys.exit(run_evaluation(args.avaliar))

    from core import llm
    from ui import prompt
    from ui.remote import CliRemoteAdapter, remote_gateway
    from ui.render import banner

    try:
        if args.pergunta and not args.anexar:
            sys.exit(answer_once(" ".join(args.pergunta)))
        from skills.mcp import skill as mcp

        llm.warmup_async()
        warm_audio()
        if not config.OFFLINE_MODE:
            mcp.start_all()
        remote_gateway.attach_bridge(CliRemoteAdapter(remote_gateway))
        if config.REMOTE_ENABLED and not config.OFFLINE_MODE:
            remote_gateway.start()
        prompt.start()
        try:
            banner()
            if args.anexar:
                attach_context_file(args.anexar)
            conversation_loop(" ".join(args.pergunta) if args.pergunta else "")
        finally:
            from core import antigravity_engine

            prompt.stop()
            remote_gateway.stop()
            mcp.stop_all()
            antigravity_engine.shutdown()
            llm.unload()
    except KeyboardInterrupt:
        print()
        sys.exit(130 if args.pergunta else 0)


if __name__ == "__main__":
    main()
