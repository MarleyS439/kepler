"""Catálogo de comandos internos, busca por nome e despacho de comandos."""

import difflib
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

from actions.intent_router import normalize_input
from config import config
from core import feedback
from skills.registry import registry
from ui import i18n, theme

from . import _runtime as rt
from .base import Command
from .conversation import (
    _compact, _conversations, _delete, _document, _examples, _export, _memory, _me,
    _preferences, _prompt, _redo, _reset,
)
from .modes import (
    _approval, _code, _diff, _engine, _llamafile, _llamafile_choices, _model, _model_names, _offline, _performance, _place, _set_mode, _thinking, _transcription, _undo, _wake, _workspace,
)
from .providers import _brain, _eyes, _images, _key, _ktasks, _mcp, _remote
from .rated import _rate, _ratings
from .skills import _skill_arguments, _skills
from .system import _help, _theme


def _t(pt: str, en: str) -> Dict[str, str]:
    """Descrição que acompanha o idioma do sistema."""
    return i18n.localized(pt, en)


def _value(pt_value: str, en_value: str) -> str:
    """Valor de argumento no idioma do sistema."""
    return pt_value if i18n.language() == "pt" else en_value


def _choice(pt_value: str, en_value: str, pt_label: str, en_label: str) -> Tuple[str, Dict[str, str]]:
    """Valor de argumento e texto de ajuda no idioma do sistema."""
    return _value(pt_value, en_value), _t(pt_label, en_label)


_GROUP_MODE = _t("Modo", "Mode")
_GROUP_MODEL = _t("Aparência e modelo", "Appearance & model")
_GROUP_CONVERSATION = _t("Conversa", "Conversation")
_GROUP_INFO = _t("Informações", "Information")

_CPU_PROFILE_EN: Dict[str, str] = {
    "economico": "half the cores: fewer spikes, heat and fan noise",
    "equilibrado": "leaves one core free for the rest of the computer",
    "maximo": "all cores: faster answers, with usage spikes",
}
_WHISPER_EN: Dict[str, str] = {
    "base": "faster and lighter, gets more names wrong",
    "small": "understands better, takes three times as long and uses about 700 MB more RAM",
}
_THEME_EN: Dict[str, str] = {
    "kepler": "Blue reactor",
    "ambar": "Amber terminal",
    "matrix": "Green phosphor",
    "dracula": "Dracula",
    "nord": "Nord",
    "claro": "Light terminal",
}
_THEME_VALUE_EN: Dict[str, str] = {"ambar": "amber", "claro": "light"}
_CPU_VALUE_EN: Dict[str, str] = {"economico": "economic", "equilibrado": "balanced", "maximo": "maximum"}
_FEEDBACK_VALUE_EN: Dict[str, str] = {
    "entendeu": "misunderstood", "ouviu": "heard", "acao": "action",
    "nao_fez": "notdone", "informacao": "information", "demorou": "slow",
}
_FEEDBACK_REASON_EN: Dict[str, str] = {
    "entendeu": "Did not understand the request",
    "ouviu": "Heard it wrong",
    "acao": "Did the wrong thing",
    "nao_fez": "Said it did it, but did not",
    "informacao": "Wrong information",
    "demorou": "Took too long",
}


COMMANDS: Tuple[Command, ...] = (
    Command(("/text",), _t("digitar e ler, sem áudio", "type and read, without audio"), _set_mode("texto"), _GROUP_MODE,
            phrases=("modo texto", "ativar modo texto")),
    Command(("/hybrid",), _t("digitar e ouvir a resposta", "type and hear the answer"), _set_mode("hibrido"), _GROUP_MODE,
            phrases=("modo hibrido", "ativar modo hibrido")),
    Command(("/voice",), _t("falar e ouvir", "speak and hear"), _set_mode("voz"), _GROUP_MODE,
            phrases=("modo voz", "ativar modo voz")),
    Command(("/wake", "/wakeword"), _t("esperar a palavra de ativação antes de ouvir", "wait for the wake word before listening"),
            _wake, _GROUP_MODE, "on|off",
            lambda: (_choice("on", "on", "ativar", "turn on"), _choice("off", "off", "desativar", "turn off"))),
    Command(("/offline",), _t("bloquear ferramentas que usam internet", "block tools that use the internet"), _offline(True), _GROUP_MODE,
            phrases=("modo offline", "ativar modo offline"), gui=True),
    Command(("/online",), _t("liberar pesquisa, mapas, clima e Gemini",
                             "allow search, maps, weather and Gemini"), _offline(False), _GROUP_MODE,
            phrases=("modo online", "desativar modo offline"), gui=True),
    Command(("/location",), _t("onde você está, para buscas por perto e rotas",
                               "where you are, for nearby searches and directions"), _place, _GROUP_MODE,
            _t("endereço|auto|apagar", "address|auto|forget"),
            lambda: (_choice("auto", "auto", "detectar pelas redes Wi-Fi", "detect from Wi-Fi networks"),
                     _choice("apagar", "forget", "esquecer o local e a permissão", "forget the location and permission")),
            pattern=r"meu (?:endere[cç]o|local) (?:[eé]|agora [eé]) (.+)"),
    Command(("/model",), _t("ver ou trocar o modelo de IA", "see or change the AI model"), _model, _GROUP_MODEL,
            _t("[nome]", "[name]"), _model_names,
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar) (?:o |de )?modelo para (?:o )?(\S+)", gui=True),
    Command(("/llamafile",), _t("executar modelos locais via llamafile (.llamafile/.gguf ou servidor)",
                                "run local models via llamafile (.llamafile/.gguf or server)"),
            _llamafile, _GROUP_MODEL, _t("[caminho|url|start|stop|ollama]", "[path|url|start|stop|ollama]"),
            _llamafile_choices, gui=True),
    Command(("/brain",), _t("quem responde: o modelo local ou Gemini, Claude ou GPT com a sua chave",
                             "who answers: the local model or Gemini, Claude or GPT with your key"), _brain, _GROUP_MODE,
            _t("[local|ollama|llamafile|gemini|claude|gpt] [modelo]", "[local|ollama|llamafile|gemini|claude|gpt] [model]"),
            lambda: (_choice("local", "local", "modelo local, no computador", "local model, on this computer"),
                     _choice("gemini", "gemini", "Google Gemini", "Google Gemini"),
                     _choice("claude", "claude", "Anthropic Claude", "Anthropic Claude"),
                     _choice("gpt", "gpt", "OpenAI GPT", "OpenAI GPT")), gui=True),
    Command(("/key",), _t("guarda no KWallet a chave de API do Gemini, do Claude ou do GPT",
                          "store the Gemini, Claude or GPT API key in KWallet"), _key, _GROUP_MODE,
            _t("<serviço> <chave>|sair", "<service> <key>|exit")),
    Command(("/mcp",), _t("servidores MCP: ferramentas de outros programas como habilidades",
                          "MCP servers: tools from other programs as skills"), _mcp, _GROUP_MODE,
            _t("[recarregar|editar|segredo <nome> <valor>]", "[reload|edit|secret <name> <value>]"),
            lambda: (_choice("recarregar", "reload", "reconectar depois de editar", "reconnect after editing"),
                     _choice("editar", "edit", "abrir o mcp.json", "open mcp.json"),
                     _choice("segredo", "secret", "guardar um token no KWallet", "store a token in KWallet")), gui=True),
    Command(("/images",), _t("por onde as imagens são geradas (Pollinations ou Cloudflare, de graça)",
                             "where images are generated (Pollinations or Cloudflare, for free)"), _images, _GROUP_MODE,
            _t("[cloudflare <conta> <token>|sair]", "[cloudflare <account> <token>|exit]")),
    Command(("/eyes",), _t("Kepler Eyes: a câmera reconhece objetos ao vivo",
                           "Kepler Eyes: the camera recognizes objects live"), _eyes, _GROUP_MODE, "[on|off]",
            lambda: (_choice("on", "on", "ligar os olhos", "turn eyes on"),
                     _choice("off", "off", "desligar os olhos", "turn eyes off")),
            pattern=r"((?:lig|abr|ativ|deslig|fech|desativ)\w*) (?:os (?:seus |teus )?olhos|o kepler eyes|kepler eyes)"),
    Command(("/remote",), _t("pareamento WebSocket com o aplicativo Android do Kepler",
                             "WebSocket pairing with the Kepler Android app"), _remote, _GROUP_MODE, "[on|off|rotate]",
            lambda: (_choice("on", "on", "ligar e mostrar URL/token", "turn on and show URL/token"),
                     _choice("off", "off", "desligar o gateway remoto", "turn remote gateway off"),
                     _choice("rotate", "rotate", "gerar novo token de pareamento", "generate a new pairing token"))),
    Command(("/ktasks",), _t("integração com o KTasks: tarefas, rotina e agenda do dia",
                             "KTasks integration: tasks, routine and today's schedule"), _ktasks, _GROUP_MODE, "[on|off]",
            lambda: (_choice("on", "on", "ligar a integração", "enable the integration"),
                     _choice("off", "off", "desligar a integração", "disable the integration")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:a )?(?:integra[cç][aã]o (?:com |do )?(?:o )?)?k ?tasks"),
    Command(("/code",), _t("modo de programação no terminal (kepler-code)", "terminal coding mode (kepler-code)"),
            _code, _GROUP_MODE, "[on|off]",
            lambda: (_choice("on", "on", "ativar o modo kepler-code", "enable kepler-code mode"),
                     _choice("off", "off", "desativar o modo kepler-code", "disable kepler-code mode"))),
    Command(("/approval",), _t("política de aprovação de edições/comandos no kepler-code",
                               "approval policy for edits/commands in kepler-code"),
            _approval, _GROUP_MODE, "[ask|auto-edit|plan]",
            lambda: (_choice("ask", "ask", "pedir aprovação com diff antes de alterar", "ask with diff before editing"),
                     _choice("auto-edit", "auto-edit", "editar no workspace direto, aprovar só shell", "auto-approve workspace edits"),
                     _choice("plan", "plan", "somente leitura e planejamento", "read-only planning mode"))),
    Command(("/engine",), _t("alternar motor entre Kepler Python (offline/leve) e Antigravity SDK",
                             "switch engine between Kepler Python (offline/light) and Antigravity SDK"),
            _engine, _GROUP_MODE, "[kepler|antigravity]",
            lambda: (_choice("kepler", "kepler", "motor Python padrão (ideal para modelos locais/offline)", "default Python engine (great offline/local)"),
                     _choice("antigravity", "antigravity", "Antigravity SDK otimizado", "optimized Antigravity SDK"))),
    Command(("/diff",), _t("ver alterações Git no workspace atual", "show Git changes in current workspace"),
            _diff, _GROUP_CONVERSATION),
    Command(("/undo",), _t("desfazer a última edição de arquivo no kepler-code", "undo the last file edit in kepler-code"),
            _undo, _GROUP_CONVERSATION),
    Command(("/workspace", "/cd"), _t("ver ou trocar o diretório do projeto no kepler-code",
                                      "view or change project workspace in kepler-code"),
            _workspace, _GROUP_MODE, _t("[pasta]", "[folder]")),
    Command(("/thinking",), _t("raciocinar antes de responder, nos modelos que têm esse modo",
                               "reason before answering, on models that have this mode"), _thinking, _GROUP_MODEL,
            _t("[on|off|mostrar|ocultar]", "[on|off|show|hide]"),
            lambda: (_choice("on", "on", "pensar antes de responder", "think before answering"),
                     _choice("off", "off", "responder direto", "answer directly"),
                     _choice("mostrar", "show", "ver o raciocínio no terminal", "show the reasoning in the terminal"),
                     _choice("ocultar", "hide", "esconder o raciocínio no terminal", "hide the reasoning in the terminal")),
            pattern=r"((?:ativ|lig|desativ|deslig)\w*) (?:o )?(?:modo de |modo )?(?:racioc[ií]nio|pensar|pensamento|thinking)", gui=True),
    Command(("/performance", "/cpu"), _t("quanto da CPU o modelo pode usar", "how much CPU the model may use"),
            _performance, _GROUP_MODEL, _t("[perfil]", "[profile]"),
            lambda: [(_value(name, _CPU_VALUE_EN.get(name, name)), _t(text, _CPU_PROFILE_EN.get(name, text)))
                     for name, (_, text) in config.CPU_PROFILES.items()]),
    Command(("/transcription",), _t("modelo que entende a sua fala", "model that understands your speech"),
            _transcription, _GROUP_MODEL, "[base|small]",
            lambda: [(name, _t(text, _WHISPER_EN.get(name, text))) for name, text in config.WHISPER_MODELS.items()]),
    Command(("/theme",), _t("ver ou trocar as cores", "see or change the colors"), _theme, _GROUP_MODEL,
            _t("[nome]", "[name]"),
            lambda: [(_value(name, _THEME_VALUE_EN.get(name, name)), _t(p.label, _THEME_EN.get(name, p.label)))
                     for name, p in theme.PALETTES.items()],
            pattern=r"(?:mud|troc|troqu|alter)(?:e|a|ar|que) (?:o )?tema para (?:o )?(.+)"),
    Command(("/conversations", "/history"), _t("abrir, buscar ou apagar conversas guardadas",
                                               "open, search or delete saved conversations"), _conversations,
            _GROUP_CONVERSATION, _t("[buscar termo|abrir N|apagar N|on|off]", "[search term|open N|delete N|on|off]"),
            lambda: (_choice("buscar", "search", "procurar nas conversas", "search through conversations"),
                     _choice("abrir", "open", "continuar uma conversa", "continue a conversation"),
                     _choice("apagar", "delete", "apagar uma conversa", "delete a conversation"),
                     _choice("on", "on", "guardar as conversas", "save conversations"),
                     _choice("off", "off", "não guardar mais", "stop saving them")),
            phrases=("minhas conversas", "historico de conversas")),
    Command(("/me",), _t("seu nome e e-mail (lidos do sistema)", "your name and e-mail (read from the system)"), _me,
            _GROUP_CONVERSATION, _t("[nome <nome>|email <e-mail>|sistema]", "[name <name>|email <e-mail>|system]"),
            lambda: (_choice("nome ", "name ", "escrever outro nome", "write another name"),
                     _choice("email ", "email ", "escrever outro e-mail", "write another e-mail"),
                     _choice("sistema", "system", "usar o do sistema", "use the system one")),
            phrases=("qual e o meu nome", "quem sou eu", "meu nome e meu email")),
    Command(("/examples",), _t("o que você pode me pedir, por assunto", "what you can ask me, by subject"), _examples,
            _GROUP_INFO, _t("[assunto]", "[subject]"),
            phrases=("o que voce pode fazer", "o que voce sabe fazer", "o que posso pedir", "me de exemplos", "quais sao suas habilidades")),
    Command(("/preferences",), _t("o que devo lembrar sobre você em todas as conversas",
                                  "what I should remember about you in every conversation"), _preferences,
            _GROUP_CONVERSATION, _t("[texto|apagar N|limpar]", "[text|delete N|clear]"),
            lambda: (_choice("apagar ", "delete ", "esquecer uma preferência", "forget a preference"),
                     _choice("limpar", "clear", "esquecer todas", "forget them all")),
            phrases=("minhas preferencias", "o que voce sabe sobre mim"),
            pattern=r"(?:lembr[ea](?:-se)?|guard[ea]|memoriz[ea]|saiba) (?:que |de que )((?:eu |meu |minha |meus |minhas ).{3,160})"),
    Command(("/prompt",), _t("instruções personalizadas acrescentadas ao system prompt",
                             "custom instructions added to the system prompt"), _prompt, _GROUP_CONVERSATION,
            _t("[texto|ver|limpar]", "[text|view|clear]"),
            lambda: (_choice("ver", "view", "mostrar as instruções atuais", "show the current instructions"),
                     _choice("limpar", "clear", "voltar ao prompt padrão", "return to the default prompt")),
            phrases=("ver minhas instrucoes personalizadas", "minhas instrucoes personalizadas", "meu system prompt")),
    Command(("/memory",), _t("o que aprendi nas conversas e nos documentos lidos",
                             "what I learned in conversations and from documents read"), _memory, _GROUP_CONVERSATION,
            _t("[apagar N|isso|limpar]", "[delete N|that|clear]"),
            lambda: (_choice("apagar ", "delete ", "esquecer uma anotação", "forget a note"),
                     _choice("isso", "that", "esquecer a última conversa", "forget the last conversation"),
                     _choice("limpar", "clear", "esquecer tudo", "forget everything")),
            phrases=("o que voce lembra sobre mim", "o que voce lembra de mim", "o que voce aprendeu sobre mim", "sua memoria"), gui=True),
    Command(("/forget",), _t("esquecer a última conversa", "forget the last conversation"),
            lambda _: _memory("that"), _GROUP_CONVERSATION,
            phrases=("esquece isso", "esqueca isso", "esquece o que eu disse", "esqueca o que eu disse"), gui=True),
    Command(("/redo",), _t("responder de novo a última pergunta", "answer the last question again"), _redo, _GROUP_CONVERSATION,
            phrases=("refaca a resposta", "responda de novo", "refazer a resposta"), gui=True),
    Command(("/save", "/export"), _t("salvar a conversa em Markdown", "save the conversation as Markdown"), _export,
            _GROUP_CONVERSATION, _t("[arquivo]", "[file]")),
    Command(("/doc",), _t("ver ou fechar o documento ativo", "view or close the active document"), _document,
            _GROUP_CONVERSATION, _t("[limpar]", "[clear]"),
            lambda: (_choice("limpar", "clear", "fechar documento", "close document"),), gui=True),
    Command(("/compact",), _t("resumir o que já foi conversado", "summarize what has been said so far"), _compact,
            _GROUP_CONVERSATION, phrases=("compactar contexto",), gui=True),
    Command(("/clear", "/reset"), _t("começar uma conversa nova", "start a new conversation"), _reset, _GROUP_CONVERSATION,
            phrases=("limpar conversa", "nova conversa"), gui=True),
    Command(("/delete",), _t("excluir a conversa e o que ela deixou no histórico",
                             "delete the conversation and what it left in history"), _delete, _GROUP_CONVERSATION,
            phrases=tuple(f"{verb} {what}" for verb in ("excluir", "exclua", "exclui", "apagar", "apague", "apaga", "deletar", "delete", "deleta")
                          for what in ("conversa", "a conversa", "esta conversa", "essa conversa"))),
    Command(("/rate",), _t("dizer se a última resposta funcionou", "say whether the last answer worked"), _rate,
            _GROUP_INFO, _t("boa|ruim [motivo] [o que você esperava]", "good|bad [reason] [what you expected]"),
            lambda: (_choice("boa", "good", "funcionou", "it worked"),
                     _choice("ruim ", "bad ", "algo deu errado", "something went wrong"))),
    Command(("/good",), _t("a última resposta funcionou", "the last answer worked"),
            lambda arg: _rate(f"boa {arg}"), _GROUP_INFO, _t("[comentário]", "[comment]")),
    Command(("/bad",), _t("a última resposta deu errado", "the last answer went wrong"),
            lambda arg: _rate(f"ruim {arg}"), _GROUP_INFO,
            _t("[motivo] [o que você esperava]", "[reason] [what you expected]"),
            lambda: tuple((_value(name, _FEEDBACK_VALUE_EN.get(name, name)), _t(text, _FEEDBACK_REASON_EN.get(name, text)))
                          for name, text in feedback.REASONS.items())),
    Command(("/ratings",), _t("como tenho funcionado e o que deu errado", "how I have been working and what went wrong"),
            _ratings, _GROUP_INFO, _t("[exportar|apagar|on|off]", "[export|delete|on|off]"),
            lambda: (_choice("exportar", "export", "salvar um relatório", "save a report"),
                     _choice("apagar", "delete", "apagar o registro e as avaliações", "delete the log and ratings"),
                     _choice("on", "on", "ligar o registro automático", "enable automatic logging"),
                     _choice("off", "off", "desligar", "disable it"))),
    Command(("/skills",), _t("ver o que o assistente sabe fazer e limitar cada habilidade",
                             "see what the assistant can do and limit each skill"), _skills, _GROUP_INFO,
            _t("[nome] [permissão]", "[name] [permission]"), _skill_arguments,
            phrases=("liste suas skills", "lista suas skills", "listar skills", "quais sao suas skills", "quais skills voce tem",
                     "o que voce pode fazer", "o que voce sabe fazer"), gui=True),
    Command(("/help",), _t("esta lista", "this list"), _help, _GROUP_INFO, gui=True),
    Command(("/exit", "/quit"), _t("encerrar", "quit"), lambda _: None, _GROUP_INFO),
)


EXIT_WORDS = frozenset({"sair", "encerrar", "tchau", "fechar", "exit", "quit", "/exit", "/quit"})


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
    if i18n.language() == "pt":
        message = f"Comando '{match[1]}' não existe." + (f" Você quis dizer {close[0]}?" if close else " Veja /help.")
    else:
        message = f"Command '{match[1]}' does not exist." + (f" Did you mean {close[0]}?" if close else " See /help.")
    rt.notice(message, "warn", "·")
    return True
