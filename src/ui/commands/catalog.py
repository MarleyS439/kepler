"""Catálogo de comandos internos, busca por nome e despacho de comandos."""

import difflib
import re
from pathlib import Path
from typing import Optional, Tuple

from actions.intent_router import normalize_input
from config import config
from core import feedback
from skills.registry import registry
from ui import theme

from . import _runtime as rt
from .base import Command
from .conversation import (
    _compact, _conversations, _copy, _delete, _document, _examples, _export, _memory, _me,
    _preferences, _prompt, _redo, _reset,
)
from .modes import (
    _model, _model_names, _offline, _performance, _place, _preview, _set_mode, _thinking, _transcription, _wake,
)
from .providers import _brain, _eyes, _images, _key, _ktasks, _mcp, _nextcloud
from .rated import _rate, _ratings
from .skills import _skill_arguments, _skills
from .system import _about, _help, _name, _status, _theme

COMMANDS: Tuple[Command, ...] = (
    Command(("/texto", "/text"), "digitar e ler, sem áudio", _set_mode("texto"), "Modo", phrases=("modo texto", "ativar modo texto")),
    Command(("/hibrido", "/híbrido", "/hybrid"), "digitar e ouvir a resposta", _set_mode("hibrido"), "Modo", phrases=("modo hibrido", "ativar modo hibrido")),
    Command(("/voz", "/voice"), "falar e ouvir", _set_mode("voz"), "Modo", phrases=("modo voz", "ativar modo voz")),
    Command(("/wake", "/wakeword"), "esperar a palavra de ativação antes de ouvir", _wake, "Modo", "on|off",
            lambda: (("on", "ativar"), ("off", "desativar"))),
    Command(("/offline",), "bloquear ferramentas que usam internet", _offline(True), "Modo", phrases=("modo offline", "ativar modo offline")),
    Command(("/online",), "liberar pesquisa, mapas, clima, Nextcloud e Gemini", _offline(False), "Modo", phrases=("modo online", "desativar modo offline")),
    Command(("/local",), "onde você está, para buscas por perto e rotas", _place, "Modo", "endereço|auto|apagar",
            lambda: (("auto", "detectar pelas redes Wi-Fi"), ("apagar", "esquecer o local e a permissão")),
            pattern=r"meu (?:endere[cç]o|local) (?:[eé]|agora [eé]) (.+)"),
    Command(("/nextcloud",), "conectar suas tarefas e sua agenda", _nextcloud, "Modo", "[endereço|tarefas|agenda|sair]",
            lambda: (("tarefas ", "escolher a lista das tarefas novas"), ("agenda ", "escolher o calendário dos eventos novos"), ("sair", "desconectar"))),
    Command(("/modelo", "/model"), "ver ou trocar o modelo de IA", _model, "Aparência e modelo", "[nome]",
            _model_names,
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar) (?:o |de )?modelo para (?:o )?(\S+)"),
    Command(("/cerebro",), "quem responde: o modelo local ou Gemini, Claude ou GPT com a sua chave", _brain, "Modo",
            "[local|gemini|claude|gpt] [modelo]",
            lambda: (("local", "modelo local, no computador"), ("gemini", "Google Gemini"), ("claude", "Anthropic Claude"), ("gpt", "OpenAI GPT"))),
    Command(("/chave",), "guarda no KWallet a chave de API do Gemini, do Claude ou do GPT", _key, "Modo", "<serviço> <chave>|sair"),
    Command(("/mcp",), "servidores MCP: ferramentas de outros programas como habilidades", _mcp, "Modo",
            "[recarregar|editar|segredo <nome> <valor>]",
            lambda: (("recarregar", "reconectar depois de editar"), ("editar", "abrir o mcp.json"), ("segredo", "guardar um token no KWallet"))),
    Command(("/imagens",), "por onde as imagens são geradas (Pollinations ou Cloudflare, de graça)", _images, "Modo",
            "[cloudflare <conta> <token>|sair]"),
    Command(("/eyes", "/olhos"), "Kepler Eyes: a câmera reconhece objetos ao vivo", _eyes, "Modo", "[on|off]",
            lambda: (("on", "ligar os olhos"), ("off", "desligar os olhos")),
            pattern=r"((?:lig|abr|ativ|deslig|fech|desativ)\w*) (?:os (?:seus |teus )?olhos|o kepler eyes|kepler eyes)"),
    Command(("/ktasks",), "integração com o KTasks: tarefas, rotina e agenda do dia", _ktasks, "Modo", "[on|off]",
            lambda: (("on", "ligar a integração"), ("off", "desligar a integração")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:a )?(?:integra[cç][aã]o (?:com |do )?(?:o )?)?k ?tasks"),
    Command(("/pensar", "/raciocinio", "/raciocínio", "/thinking"), "raciocinar antes de responder, nos modelos que têm esse modo",
            _thinking, "Aparência e modelo", "[on|off|mostrar|ocultar]",
            lambda: (("on", "pensar antes de responder"), ("off", "responder direto"), ("mostrar", "ver o raciocínio no terminal"),
                     ("ocultar", "esconder o raciocínio no terminal")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:o )?(?:modo de |modo )?(?:racioc[ií]nio|pensar|pensamento|thinking)"),
    Command(("/desempenho", "/cpu"), "quanto da CPU o modelo pode usar", _performance, "Aparência e modelo", "[perfil]",
            lambda: [(name, text) for name, (_, text) in config.CPU_PROFILES.items()]),
    Command(("/preview", "/previa", "/prévia"), "ver título e descrição do site ao passar o mouse sobre um link, na janela",
            _preview, "Aparência e modelo", "[on|off]",
            lambda: (("on", "mostrar o preview"), ("off", "não mostrar"))),
    Command(("/transcricao", "/transcrição"), "modelo que entende a sua fala", _transcription, "Aparência e modelo", "[base|small]",
            lambda: list(config.WHISPER_MODELS.items())),
    Command(("/tema", "/theme"), "ver ou trocar as cores", _theme, "Aparência e modelo", "[nome]",
            lambda: [(name, p.label) for name, p in theme.PALETTES.items()],
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?tema para (?:o )?(.+)"),
    Command(("/nome", "/name"), "ver ou trocar o nome do assistente", _name, "Aparência e modelo", "[nome]",
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?(?:seu nome|nome do assistente) para (.+)"),
    Command(("/copiar", "/copy"), "copiar a última resposta", _copy, "Conversa", phrases=("copie a resposta", "copia a resposta", "copiar a resposta")),
    Command(("/conversas", "/historico", "/histórico"), "abrir, buscar ou apagar conversas guardadas", _conversations, "Conversa",
            "[buscar termo|abrir N|apagar N|on|off]",
            lambda: (("buscar", "procurar nas conversas"), ("abrir", "continuar uma conversa"), ("apagar", "apagar uma conversa"),
                     ("on", "guardar as conversas"), ("off", "não guardar mais")), phrases=("minhas conversas", "historico de conversas")),
    Command(("/eu",), "seu nome e e-mail (lidos do sistema)", _me, "Conversa", "[nome <nome>|email <e-mail>|sistema]",
            lambda: (("nome ", "escrever outro nome"), ("email ", "escrever outro e-mail"), ("sistema", "usar o do sistema")),
            phrases=("qual e o meu nome", "quem sou eu", "meu nome e meu email")),
    Command(("/exemplos",), "o que você pode me pedir, por assunto", _examples, "Informações", "[assunto]",
            phrases=("o que voce pode fazer", "o que voce sabe fazer", "o que posso pedir", "me de exemplos", "quais sao suas habilidades")),
    Command(("/preferencias", "/preferências", "/lembrar"), "o que devo lembrar sobre você em todas as conversas", _preferences, "Conversa",
            "[texto|apagar N|limpar]",
            lambda: (("apagar ", "esquecer uma preferência"), ("limpar", "esquecer todas")),
            phrases=("minhas preferencias", "o que voce sabe sobre mim"),
            pattern=r"(?:lembr[ea](?:-se)?|guard[ea]|memoriz[ea]|saiba) (?:que |de que )((?:eu |meu |minha |meus |minhas ).{3,160})"),
    Command(("/prompt", "/instrucoes", "/instruções"), "instruções personalizadas acrescentadas ao system prompt", _prompt, "Conversa",
            "[texto|ver|limpar]",
            lambda: (("ver", "mostrar as instruções atuais"), ("limpar", "voltar ao prompt padrão")),
            phrases=("ver minhas instrucoes personalizadas", "minhas instrucoes personalizadas", "meu system prompt")),
    Command(("/memoria", "/memória"), "o que aprendi nas conversas e nos documentos lidos", _memory, "Conversa",
            "[apagar N|isso|limpar]",
            lambda: (("apagar ", "esquecer uma anotação"), ("isso", "esquecer a última conversa"), ("limpar", "esquecer tudo")),
            phrases=("o que voce lembra sobre mim", "o que voce lembra de mim", "o que voce aprendeu sobre mim", "sua memoria")),
    Command(("/esquecer",), "esquecer a última conversa", lambda _: _memory("isso"), "Conversa",
            phrases=("esquece isso", "esqueca isso", "esquece o que eu disse", "esqueca o que eu disse")),
    Command(("/refazer", "/redo"), "responder de novo a última pergunta", _redo, "Conversa",
            phrases=("refaca a resposta", "responda de novo", "refazer a resposta")),
    Command(("/salvar", "/export"), "salvar a conversa em Markdown", _export, "Conversa", "[arquivo]"),
    Command(("/doc", "/documento"), "ver ou fechar o documento ativo", _document, "Conversa", "[limpar]", lambda: (("limpar", "fechar documento"),)),
    Command(("/compact", "/compactar"), "resumir o que já foi conversado", _compact, "Conversa", phrases=("compactar contexto",)),
    Command(("/limpar", "/clear", "/reset"), "começar uma conversa nova", _reset, "Conversa", phrases=("limpar conversa", "nova conversa")),
    Command(("/excluir", "/apagar", "/delete"), "excluir a conversa e o que ela deixou no histórico", _delete, "Conversa",
            phrases=tuple(f"{verb} {what}" for verb in ("excluir", "exclua", "exclui", "apagar", "apague", "apaga", "deletar", "delete", "deleta")
                          for what in ("conversa", "a conversa", "esta conversa", "essa conversa"))),
    Command(("/status",), "computador, modelo, versão e uso do contexto", _status, "Informações"),
    Command(("/versao", "/versão", "/version", "/sobre"), "versão, commit e ambiente desta instalação", _about, "Informações",
            phrases=("qual e a sua versao", "qual a versao do kepler", "que versao e essa", "sobre o kepler")),
    Command(("/avaliar",), "dizer se a última resposta funcionou", _rate, "Informações", "boa|ruim [motivo] [o que você esperava]",
            lambda: (("boa", "funcionou"), ("ruim ", "algo deu errado"))),
    Command(("/bom", "/boa"), "a última resposta funcionou", lambda arg: _rate(f"boa {arg}"), "Informações", "[comentário]"),
    Command(("/ruim",), "a última resposta deu errado", lambda arg: _rate(f"ruim {arg}"), "Informações", "[motivo] [o que você esperava]",
            lambda: tuple(feedback.REASONS.items())),
    Command(("/avaliacoes", "/avaliações"), "como tenho funcionado e o que deu errado", _ratings, "Informações", "[exportar|apagar|on|off]",
            lambda: (("exportar", "salvar um relatório"), ("apagar", "apagar o registro e as avaliações"), ("on", "ligar o registro automático"), ("off", "desligar"))),
    Command(("/skills",), "ver o que o assistente sabe fazer e limitar cada habilidade", _skills, "Informações", "[nome] [permissão]", _skill_arguments,
            phrases=("liste suas skills", "lista suas skills", "listar skills", "quais sao suas skills", "quais skills voce tem",
                     "o que voce pode fazer", "o que voce sabe fazer")),
    Command(("/ajuda", "/help"), "esta lista", _help, "Informações"),
    Command(("/sair", "/exit", "/quit"), "encerrar", lambda _: None, "Informações"),
)


EXIT_WORDS = frozenset({"sair", "encerrar", "tchau", "fechar", "exit", "quit", "/sair", "/exit", "/quit"})


def find_command(name: str) -> Optional[Command]:
    """Localiza um comando por qualquer um dos seus nomes."""
    wanted = normalize_input(name)
    return next((c for c in COMMANDS if wanted in map(normalize_input, c.names)), None)


def is_exit(text: str) -> bool:
    """Indica se o usuário pediu para encerrar."""
    word = normalize_input(text).strip(" .!")
    if word == "fechar" and registry.get("application").last_opened:
        # Logo depois de abrir um programa, é ele que a pessoa quer fechar
        return False
    return word in EXIT_WORDS


def handle_command(text: str) -> bool:
    """
    Executa o texto se ele for um comando interno.

    Returns:
        bool: True se foi tratado aqui (inclusive comando desconhecido), False se deve ir ao agente.
    """
    spoken = normalize_input(text).strip(" .!?")
    by_phrase = next((c for c in COMMANDS if spoken in c.phrases), None)
    if by_phrase:
        by_phrase.run("")
        return True

    for command in COMMANDS:
        asked = command.pattern and re.fullmatch(command.pattern, text.strip(" .!"), re.IGNORECASE)
        if asked:
            command.run(asked[1])
            return True

    # '/home/...' é um caminho, não um comando
    match = re.fullmatch(r"(/[^\s/]+)(?:\s+(.*))?", text.strip(), re.DOTALL)
    if not match or (Path(match[1]).exists() and not find_command(match[1])):
        return False
    command = find_command(match[1])
    if command:
        command.run((match[2] or "").strip())
        return True
    close = difflib.get_close_matches(match[1], [n for c in COMMANDS for n in c.names], n=1)
    rt.notice(f"Comando '{match[1]}' não existe." + (f" Você quis dizer {close[0]}?" if close else " Veja /ajuda."), "warn", "·")
    return True
