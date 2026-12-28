"""
Protocolo de ferramentas em texto: apresentação ao modelo, leitura das chamadas e filtro da saída.

Não usa o campo 'tools' da API do Ollama de propósito. O template do qwen2.5 no Ollama escreve a
ferramenta sem rótulos ("{browser Pesquisa na web..."), o modelo confunde o nome com a descrição e
o servidor descarta a chamada em silêncio. Aqui o schema vai em JSON, no formato em que esses
modelos foram treinados, e pequenos erros da resposta são corrigidos antes de executar.
"""

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

ToolCall = Tuple[str, Dict[str, Any]]

_OPENERS = ("certamente", "com certeza", "com prazer", "claro", "ótima pergunta", "boa pergunta")
_OPENER_RE = re.compile(rf"^\s*(?:{'|'.join(_OPENERS)})\s*[!.,]+\s*", re.IGNORECASE)
_CALL_START_RE = re.compile(r'<tool_call|<think>|\{\s*"(?:name|tool|action)"\s*:')
_PARTIAL_CALL_RE = re.compile(r'\{\s*(?:"\w*"?\s*)?|<[a-z_]{0,9}')
# Anotação do modelo para a memória (memory/recall.py): sai do texto e nunca é exibida nem falada
# Aceita as grafias que o modelo pequeno erra (<lembra>, <lembre>) e engole a pontuação solta que sobraria
_NOTE_RE = re.compile(r"[ \t]*<lembr\w{0,3}>(.*?)</lembr\w{0,3}>(?:[ \t]*[.!](?=\s|$))?", re.S | re.I)
# O que sobra quando a anotação estava entre parênteses
_EMPTY_PARENS_RE = re.compile(r"[ \t]*\(\s*\)")
_NOTE_OPEN_RE = re.compile(r"<lembr\w{0,3}>", re.I)
# O modelo pequeno às vezes escreve a anotação sem as marcas: "lembrar: uso o Neovim", até o fim da linha
_PLAIN_NOTE_RE = re.compile(r"(?:^|(?<=\n)|(?<=[.!?…] ))\(?lembrar\s*:\s*([^\n]*?)\)?\s*(?:\n|$)", re.I)
_PLAIN_NOTE_START_RE = re.compile(r"(?:^|(?<=\n)|(?<=[.!?…] ))\(?lembrar\s*:", re.I)
# Final que ainda pode virar "lembrar:"
_PLAIN_NOTE_PARTIAL_RE = re.compile(r"(?:^|(?<=\n)|(?<=[.!?…] ))\(?l(?:e(?:m(?:b(?:r(?:a(?:r\s*)?)?)?)?)?)?$", re.I)


_INSTRUCTIONS = """# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{tools}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{{"name": <function-name>, "arguments": <args-json-object>}}
</tool_call>

Se o próximo pedido depende de uma dessas funções, responda SOMENTE com o <tool_call>, sem explicar como fazer. Essas ferramentas ESTÃO ativas agora — nunca diga que não há ferramentas ou que não tem acesso. Caso contrário, responda normalmente."""


def render_tools(tools: List[Dict[str, Any]], extra_names: Optional[Iterable[str]] = None) -> str:
    """Descreve as ferramentas disponíveis para o modelo."""
    # Sem os espaços depois de ',' e ':', o mesmo JSON custa menos tokens
    rendered = _INSTRUCTIONS.format(tools="\n".join(json.dumps(tool, ensure_ascii=False, separators=(",", ":")) for tool in tools))
    extras = [name for name in (extra_names or ()) if name]
    if extras:
        rendered += (
            "\nOutras habilidades disponíveis neste PC (chame `load_tool` com os nomes em `names` para carregar antes de usar): "
            f"{', '.join(sorted(extras))}."
        )
    return rendered


def render_call(name: str, args: Dict[str, Any]) -> str:
    """Escreve uma chamada já feita, para o histórico enviado ao modelo."""
    return f'<tool_call>\n{json.dumps({"name": name, "arguments": args}, ensure_ascii=False)}\n</tool_call>'


_COMPACT_TOOL_CHARS = 380


def to_model_messages(
    history: List[Dict[str, Any]],
    compact_old_tools: bool = True,
    compact_chars: int = _COMPACT_TOOL_CHARS,
    current_turn_start: int = 0,
) -> List[Dict[str, str]]:
    """Converte o histórico interno para mensagens de texto simples, aceitas por qualquer modelo."""
    last_tool_index = max((i for i, msg in enumerate(history) if msg.get("role") == "tool"), default=-1)
    messages = []
    for i, msg in enumerate(history):
        role, content = msg["role"], msg.get("content") or ""
        if role == "tool":
            # Turnos de pedidos anteriores são compactados com força para não desviar o foco de um pedido novo
            limit = min(compact_chars, 200) if i < current_turn_start else compact_chars
            if compact_old_tools and i < last_tool_index and len(content) > limit + 120:
                content = content[:limit] + "\n... [saída anterior resumida]"
            guide = ""
            if i == last_tool_index and i >= current_turn_start and not content.startswith("Ferramentas carregadas:"):
                guide = (
                    "\n[DADOS ACIMA: responda diretamente ao usuário usando estes dados; "
                    "só chame outra ferramenta se faltar informação ou o resultado for irrelevante.]"
                )
            role, content = "user", f"<tool_response>\n{content}\n</tool_response>{guide}"
        for name, args in msg.get("tool_calls", ()):
            content = f"{content}\n{render_call(name, args)}".strip()
        messages.append({"role": role, "content": content})
    return messages


def resolve_call(name: str, args: Dict[str, Any], tools: List[Dict[str, Any]]) -> Optional[ToolCall]:
    """
    Associa a chamada a uma das ferramentas oferecidas.

    Modelos pequenos costumam trocar a ferramenta pela ação: 'wifi_scan' em vez de 'network' com
    action='wifi_scan'. Quando só uma ferramenta tem essa ação, a intenção é inequívoca.
    """
    functions = {tool["function"]["name"]: tool["function"]["parameters"] for tool in tools}
    if name in functions:
        required = functions[name].get("required", [])
        actions = functions[name]["properties"].get("action", {}).get("enum", [])
        if "action" in required and args.get("action") not in actions:
            # 'action' ausente ou trocada por uma chave com o nome da ação: {"close": "firefox"}
            named = [key for key in args if key in actions]
            if len(named) == 1:
                value = args[named[0]]
                others = [p for p in functions[name]["properties"] if p != "action"]
                args = {k: v for k, v in args.items() if k != named[0]}
                args["action"] = named[0]
                if isinstance(value, str) and others and others[0] not in args:
                    args[others[0]] = value
        return name, args
    if len(functions) == 1:
        # Nome inventado, mas com uma ação válida da única ferramenta disponível
        only, schema = next(iter(functions.items()))
        if args.get("action") in schema["properties"].get("action", {}).get("enum", []):
            return only, args
    owners = [n for n, p in functions.items() if name in p["properties"].get("action", {}).get("enum", [])]
    return (owners[0], {**args, "action": name}) if len(owners) == 1 else None


def parse_arguments(raw: Any) -> Dict[str, Any]:
    """Aceita argumentos como dicionário ou como JSON em texto."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _as_tool_call(obj: Any) -> Optional[ToolCall]:
    if not isinstance(obj, dict):
        return None
    name_key = next((k for k in ("name", "tool", "action") if isinstance(obj.get(k), str)), None)
    if not name_key:
        return None
    name = obj[name_key]
    args = next((obj[k] for k in ("arguments", "args", "input", "params", "parameters") if k in obj), None)
    if args is None:
        # Aceita argumentos planos escritos no mesmo nível do JSON (ex: {"name": "terminal", "command": "ls"})
        extra = {k: v for k, v in obj.items() if k != name_key}
        return name, extra
    return name, parse_arguments(args or {})


def _scan(text: str) -> Tuple[List[ToolCall], str]:
    """Percorre o texto separando as chamadas de ferramenta do restante."""
    decoder = json.JSONDecoder(strict=False)  # aceita quebras de linha dentro de strings
    calls: List[ToolCall] = []
    rest: List[str] = []
    idx = 0
    while True:
        brace = text.find("{", idx)
        if brace == -1:
            rest.append(text[idx:])
            return calls, "".join(rest)
        rest.append(text[idx:brace])
        try:
            obj, end = decoder.raw_decode(text, brace)
            call = _as_tool_call(obj)
        except ValueError:
            call = None
        if call:
            calls.append(call)
            idx = end
        else:
            rest.append("{")
            idx = brace + 1


def _salvage(block: str) -> Optional[ToolCall]:
    """
    Recupera uma chamada completa cujo JSON está malformado, caso comum quando o modelo escreve
    código dentro de 'content' e erra um escape. O conteúdo vai até a última aspa do bloco.
    """
    name = re.search(r'"name"\s*:\s*"(\w+)"', block)
    if not name or not block.rstrip().endswith("}"):
        return None
    body, args = block[name.end():], {}
    content = re.search(r'"content"\s*:\s*"([\s\S]*)"\s*\}*\s*$', body)
    if content:
        raw = content[1]
        args["content"] = re.sub(
            r'\\(["\\/nt])', lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), raw
        )
        body = body[: content.start()]
    for key, value in re.findall(r'"(\w+)"\s*:\s*"((?:[^"\\]|\\.)*)"', body):
        args.setdefault(key, value)
    return (name[1], args) if args else None


def extract_text_tool_calls(content: str) -> List[ToolCall]:
    """Extrai chamadas escritas em texto, dando preferência aos blocos <tool_call>."""
    blocks = re.findall(r"<tool_call>\s*([\s\S]*?)\s*(?:</tool_call>|$)", content or "")
    if not blocks:
        return _scan(content or "")[0]
    calls: List[ToolCall] = []
    for block in blocks:
        found = _scan(block)[0]
        salvaged = None if found else _salvage(block)
        calls.extend(found or ([salvaged] if salvaged else []))
    return calls


def strip_tool_calls(text: str) -> str:
    """Remove chamadas de ferramenta, raciocínio interno e frases de abertura vazias."""
    if not text:
        return ""
    text = re.sub(r"<(tool_call|think)>[\s\S]*?(?:</\1>|$)", "", text)
    text = re.sub(r"\s*<lembr\w{0,3}>[\s\S]*?(?:</lembr\w{0,3}>|$)", "", text, flags=re.I)
    cleaned = _scan(text)[1]
    cleaned = re.sub(r"```(?:json|tool_call)?\s*```", "", cleaned, flags=re.I)
    return _OPENER_RE.sub("", cleaned).strip()


class ToolTextFilter:
    """
    Filtro de streaming: libera o texto assim que é seguro exibi-lo e retém o que parecer uma
    chamada de ferramenta ou uma frase de abertura vazia.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._started = False
        self.suppressed = False
        # O que o modelo anotou com <lembrar>, para a memória
        self.notes: List[str] = []

    def _take_notes(self, final: bool = False) -> None:
        def keep(match: "re.Match[str]") -> str:
            note = " ".join(match.group(1).split())
            if note:
                self.notes.append(note)
            return ""

        cleaned = _NOTE_RE.sub(keep, self._buffer)
        self._buffer = _EMPTY_PARENS_RE.sub("", cleaned) if cleaned != self._buffer else cleaned
        # Sem as marcas, só quando a linha terminou (ou no fim da resposta)
        start = _PLAIN_NOTE_START_RE.search(self._buffer)
        if start and (final or "\n" in self._buffer[start.end():]):
            self._buffer = _PLAIN_NOTE_RE.sub(keep, self._buffer).rstrip(" ") if final else _PLAIN_NOTE_RE.sub(keep, self._buffer)
        if final:
            # Anotação cortada no fim da resposta: some sem virar memória
            opened = _NOTE_OPEN_RE.search(self._buffer)
            if opened:
                self._buffer = self._buffer[:opened.start()].rstrip()

    def feed(self, delta: str) -> str:
        """Recebe um fragmento e devolve a parte que já pode ser exibida."""
        self._buffer += delta
        self._take_notes()
        if self.suppressed:
            return ""

        call = _CALL_START_RE.search(self._buffer)
        if call:
            ready, self._buffer = self._buffer[: call.start()], self._buffer[call.start():]
            self.suppressed = True
            return self._begin(ready, final=True)

        # Segura apenas o final que ainda pode se tornar o início de uma chamada
        hold = len(self._buffer)
        opened = _NOTE_OPEN_RE.search(self._buffer)
        if opened:
            hold = opened.start()
        plain = _PLAIN_NOTE_START_RE.search(self._buffer) or _PLAIN_NOTE_PARTIAL_RE.search(self._buffer)
        if plain:
            hold = min(hold, plain.start())
        for pos in (self._buffer.rfind("{"), self._buffer.rfind("<")):
            if pos != -1 and _PARTIAL_CALL_RE.fullmatch(self._buffer, pos):
                hold = min(hold, pos)
        ready, self._buffer = self._buffer[:hold], self._buffer[hold:]
        return self._begin(ready)

    def flush(self, known_tools: Iterable[str] = ()) -> str:
        """
        Encerra o fluxo e devolve o que restou, exceto chamadas de ferramenta.
        Um JSON comum (ex: {"name": "Ana"}) pedido pelo usuário é devolvido intacto.
        """
        self._take_notes(final=True)
        rest, self._buffer = self._buffer, ""
        if not self.suppressed:
            return self._begin(rest, final=True)
        calls = _scan(rest)[0]
        if calls and "<tool_call" not in rest and not any(name in known_tools for name, _ in calls):
            return rest
        return strip_tool_calls(rest)

    def _begin(self, ready: str, final: bool = False) -> str:
        """Descarta espaços e frases de abertura no começo da resposta."""
        if self._started:
            return ready
        head = ready.lstrip()
        low = head.lower()
        undecided = any(o.startswith(low) or (low.startswith(o) and len(low) <= len(o) + 2) for o in _OPENERS)
        if not final and (not head or undecided):
            self._buffer = ready + self._buffer
            return ""
        head = _OPENER_RE.sub("", head)
        self._started = bool(head)
        return head[:1].upper() + head[1:] if head != ready.lstrip() else head
