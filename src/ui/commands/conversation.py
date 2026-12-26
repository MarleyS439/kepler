"""Comandos da conversa: documento ativo, histórico, memória, preferências e exportação."""

from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from rich.table import Table
from rich.text import Text

from actions.intent_router import normalize_input
from core import feedback
from memory import conversations, instructions, preferences
from memory.fast_cache import fast_cache
from memory.memory import (
    HISTORY, compact_history, get_history_token_estimate, reset_history,
)
from skills.registry import registry
from ui import events, render
from ui.render import activity

from . import _runtime as rt


def _document(arg: str) -> None:
    document = rt.active_context.get_active_document()
    if not document:
        rt.notice("Nenhum documento ativo. Peça para ler um PDF, planilha ou arquivo.", "dim2", "·")
    elif normalize_input(arg) in ("limpar", "fechar", "clear"):
        rt.active_context.clear()  # já emite state_refresh internamente
        rt.notice(f"'{document['name']}' deixou de ser o documento ativo.")
    else:
        rt.notice(f"{document['name']} ({document['type']}), {len(document.get('full_text', ''))} caracteres. Feche com /doc clear.")


def _last_answer() -> str:
    return next((m["content"] for m in reversed(HISTORY) if m["role"] == "assistant" and m.get("content")), "")


def _copy(_: str) -> None:
    answer = _last_answer()
    if not answer:
        rt.notice("Ainda não há resposta para copiar.", "dim2", "·")
        return
    result = str(registry.get("clipboard").execute(action="write", content=answer))
    if result.startswith("Erro"):
        rt.notice(result, "error", "✗")
    else:
        rt.notice("Última resposta copiada.")


def _redo(_: str) -> None:
    """Descarta a última resposta e faz a mesma pergunta de novo."""
    from actions.interaction import Interaction
    from ui.render import user_line

    starts = [i for i, message in enumerate(HISTORY) if message["role"] == "user"]
    if not starts:
        rt.notice("Ainda não há pergunta para refazer.", "dim2", "·")
        return
    question = str(HISTORY[starts[-1]].get("content") or "")
    del HISTORY[starts[-1]:]
    fast_cache.forget(question)
    conversations.drop_last()
    user_line(question)
    Interaction.ask(question)


def _conversations(arg: str) -> None:
    """Lista, busca, abre e apaga as conversas guardadas; on e off ligam e desligam o histórico."""
    action, _, rest = arg.strip().partition(" ")
    action, rest = normalize_input(action), rest.strip()
    if action in ("on", "off"):
        conversations.set_enabled(action == "on")
        rt.notice("As conversas serão guardadas." if action == "on" else "As conversas não serão mais guardadas. As que já estão continuam até você apagar.")
        return
    if action in ("abrir", "open", "apagar", "delete", "remove", "excluir"):
        found = _find_conversation(rest)
        if not found:
            rt.notice(f"Não achei a conversa \"{rest}\". Use /conversations para ver a lista.", "warn", "·")
        elif action in ("apagar", "delete", "remove", "excluir"):
            conversations.delete(found)
            rt.notice("Conversa apagada.")
        else:
            _open_conversation(found)
        return
    query = rest if action in ("buscar", "search", "procurar") else arg.strip()
    items = conversations.listing(query, limit=15)
    if not items:
        rt.notice("Nenhuma conversa encontrada." if query else "Ainda não há conversas guardadas.", "dim2", "·")
        return
    table = Table(box=None, padding=(0, 2), show_header=False)
    for number, item in enumerate(items, 1):
        when = item["updated"].replace("T", " ")[:16]
        table.add_row(str(number), when, item["title"], ("1 pergunta" if item["questions"] == 1 else f"{item['questions']} perguntas") + (" · atual" if item["current"] else ""))
    rt.console.print(table)
    rt.console.print(Text("  /conversations open N continua uma delas; /conversations delete N apaga.", "dim2"))


def _find_conversation(reference: str) -> Optional[str]:
    """Uma conversa pelo número na lista ou pelo identificador."""
    items = conversations.listing(limit=conversations.MAX_CONVERSATIONS)
    if reference.isdigit() and 1 <= int(reference) <= len(items):
        return items[int(reference) - 1]["id"]
    return next((item["id"] for item in items if item["id"] == reference), None)


def _open_conversation(conversation: str) -> None:
    """Põe a conversa no lugar da atual e mostra as perguntas e respostas dela."""
    try:
        data = conversations.open_conversation(conversation, HISTORY)
    except (OSError, ValueError) as exc:
        rt.notice(str(exc), "error", "✗")
        return
    fast_cache.clear()
    events.emit("clear")
    turns = data.get("turns", [])
    # Conversas guardadas antes da hora de cada turno ficam com a data do começo
    started = data.get("started", "")
    for question, answer in zip(turns[::2], turns[1::2]):
        render.user_line(question["content"], question.get("at") or started)
        render.assistant_header("guardada", answer.get("at") or started)
        writer = render.StreamRenderer()
        writer.feed(answer["content"])
        writer.close()
        render.footer([])
    rt.notice(f"Conversa de {data.get('started', '')[:10]} aberta. As próximas perguntas continuam nela.")


def _preferences(arg: str) -> None:
    """Lista, guarda e apaga as preferências que entram em todas as conversas."""
    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    if folded in ("apagar", "esquecer", "delete", "remove", "forget") and rest.strip().isdigit():
        removed = preferences.remove(int(rest))
        rt.notice("Preferência apagada." if removed else "Não há preferência com esse número.", "ok" if removed else "warn", "✓" if removed else "·")
    elif folded in ("limpar", "esquecer", "clear", "forget") and not rest.strip():
        preferences.clear()
        rt.notice("Esqueci todas as preferências.")
    elif arg.strip() and folded not in ("lista", "listar", "ver", "list", "show", "view"):
        rt.notice(preferences.add(rest if folded in ("adicionar", "guardar", "add", "store", "save") else arg))
    else:
        items = preferences.load()
        if not items:
            rt.notice("Nenhuma preferência guardada. Diga, por exemplo, \"lembre que eu prefiro respostas curtas\".", "dim2", "·")
            return
        for number, item in enumerate(items, 1):
            rt.console.print(Text(f"  {number}  {item}"))
        rt.console.print(Text("  /preferences delete N esquece uma; /preferences clear esquece todas.", "dim2"))
        return
    from memory.memory import refresh_system_prompt

    refresh_system_prompt()


def _prompt(arg: str) -> None:
    """Instruções personalizadas acrescentadas ao system prompt (memory/instructions.py)."""
    from memory.memory import refresh_system_prompt

    text = arg.strip()
    parts = text.split(None, 1)
    word = parts[0] if parts else ""
    rest = parts[1] if len(parts) > 1 else ""
    folded = normalize_input(word)
    if not text or (folded in ("ver", "mostrar", "lista", "listar", "view", "show", "list") and not rest.strip()):
        current = instructions.load()
        if not current:
            rt.notice(
                "Nenhuma instrução personalizada. Use /prompt <texto>, por exemplo: "
                "/prompt Responda com mais detalhes e explique o porquê.",
                "dim2", "·",
            )
            return
        rt.console.print(Text("Instruções personalizadas (system prompt):", "heading"))
        rt.console.print(Text(current))
        rt.console.print(Text("  /prompt <texto> substitui; /prompt clear apaga.", "dim2"))
        return
    if folded in ("limpar", "apagar", "esquecer", "resetar", "reset", "clear", "delete", "forget", "remove") and not rest.strip():
        instructions.clear()
        refresh_system_prompt()
        rt.notice("Instruções personalizadas removidas. Voltei ao prompt padrão.")
        return
    try:
        saved = instructions.save(text)
    except ValueError as exc:
        rt.notice(str(exc), "error", "✗")
        return
    refresh_system_prompt()
    rt.notice(f"Instruções personalizadas salvas ({len(saved)} caracteres).")


def _me(arg: str) -> None:
    """Nome e e-mail do usuário: lidos do sistema, com a opção de escrever outros (memory/profile.py)."""
    from memory import profile

    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    if folded in ("nome", "name") and rest.strip():
        error = profile.save(name=rest)
    elif folded in ("email", "e-mail") and rest.strip():
        error = profile.save(email=rest)
    elif folded in ("sistema", "desktop", "padrao", "system", "default"):
        error = profile.save(name="", email="")
    elif arg.strip():
        rt.notice("Use /me name <seu nome>, /me email <seu e-mail> ou /me system (volta ao das Configurações do Sistema).", "dim2", "·")
        return
    else:
        current = profile.load()
        table = Table.grid(padding=(0, 2))
        table.add_column(style="dim2", justify="right")
        table.add_column()
        table.add_row("Nome", (current.get("name") or "não sei") + ("  (escrito no Kepler)" if current.get("name_custom") else ""))
        table.add_row("E-mail", (current.get("email") or "não sei") + ("  (escrito no Kepler)" if current.get("email_custom") else ""))
        table.add_row("Vem de", current.get("source", ""))
        rt.console.print()
        rt.console.print(table)
        rt.console.print(Text("  /me name <nome> ou /me email <e-mail> escreve outro; /me system volta ao do sistema. "
                           "O e-mail só vai para o modelo local, nunca para a nuvem.", "dim2"))
        return
    if error:
        rt.notice(error, "error", "✗")
        return
    from memory.memory import refresh_system_prompt

    refresh_system_prompt()
    current = profile.load()
    rt.notice(f"Agora sei: {current.get('name') or 'sem nome'}" + (f", {current['email']}" if current.get("email") else "") + ".")


def _examples(arg: str) -> None:
    """Tudo o que dá para pedir, por assunto (ui/examples.py)."""
    from ui.examples import EXAMPLES

    wanted = normalize_input(arg)
    groups: Dict[str, List[str]] = {}
    for example in EXAMPLES:
        if not wanted or wanted in normalize_input(example.group) or wanted in normalize_input(example.text):
            groups.setdefault(example.group, []).append(example.text.strip() + ("…" if not example.complete else ""))
    if not groups:
        rt.notice("Nenhum exemplo com essa palavra. /examples sem nada mostra todos.", "dim2", "·")
        return
    for group, items in groups.items():
        rt.console.print(Text(f"\n  {group}", "heading"))
        for item in items:
            rt.console.print(Text(f"    • {item}"))
    rt.console.print(Text("\n  Escreva do seu jeito: não precisa ser igual. /examples <assunto> filtra, como /examples lugares.", "dim2"))


def _memory(arg: str) -> None:
    """Mostra e apaga o que a memória pesquisável aprendeu (memory/recall.py)."""
    from memory.recall import DOC, FACT, STUDY, TURN, recall

    action, _, rest = arg.strip().partition(" ")
    folded = normalize_input(action)
    facts = recall.facts()
    if folded in ("apagar", "esquecer", "delete", "forget", "remove") and rest.strip().isdigit():
        number = int(rest)
        removed = 1 <= number <= len(facts) and recall.forget(facts[number - 1][0])
        rt.notice("Esqueci essa." if removed else "Não há anotação com esse número.", "ok" if removed else "warn", "✓" if removed else "·")
    elif folded in ("isso", "ultima", "esquecer", "that", "last", "forget") and not rest.strip():
        if recall.forget_last():
            rt.notice("Esqueci a última conversa e o que anotei dela.")
        else:
            rt.notice("Não guardei nada da última resposta.", "dim2", "·")
    elif folded in ("limpar", "clear", "reset") and not rest.strip():
        recall.clear((TURN, FACT, DOC))
        rt.notice("Esqueci as conversas, as anotações e os documentos lidos. As pastas estudadas continuam (/memory study clear).")
    elif folded in ("estudo", "study") and normalize_input(rest) in ("limpar", "clear", "forget", "esquecer"):
        recall.clear((STUDY,))
        rt.notice("Esqueci as pastas estudadas.")
    else:
        if not conversations.enabled():
            rt.notice("O aprendizado está desligado junto com o guardar conversas (/conversations on liga).", "warn", "·")
        if facts:
            rt.console.print(Text("  O que anotei sobre você:", "dim2"))
            for number, (_, text) in enumerate(facts, 1):
                rt.console.print(Text(f"  {number}  {text}"))
        else:
            rt.notice("Ainda não anotei nada sobre você. Conte, por exemplo, \"eu uso o Neovim\".", "dim2", "·")
        rt.console.print(Text(
            f"  Também lembro de {recall.count(TURN)} perguntas, {recall.count(DOC)} trechos de documentos lidos "
            f"e {recall.count(STUDY)} de pastas estudadas.", "dim2"))
        folders = recall.studied()
        if folders:
            rt.console.print(Text("  Pastas estudadas: " + ", ".join(folders) + " (/memory study clear esquece).", "dim2"))
        rt.console.print(Text("  /memory delete N esquece uma anotação; /memory that, a última conversa; /memory clear, tudo.", "dim2"))


def _export(arg: str) -> None:
    turns = [m for m in HISTORY if m["role"] in ("user", "assistant") and m.get("content")]
    if not turns:
        rt.notice("A conversa está vazia.", "dim2", "·")
        return
    now = datetime.now()
    path = Path(arg).expanduser() if arg else rt.package().EXPORT_DIR / f"{now:%Y-%m-%d_%H%M%S}.md"
    if path.exists():
        rt.notice(f"{path} já existe; escolha outro nome.", "error", "✗")
        return
    body = "\n\n".join(f"**{'Você' if m['role'] == 'user' else rt.config.ASSISTANT_NAME}:** {m['content']}" for m in turns)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# Conversa de {now:%d/%m/%Y %H:%M}\n\n{body}\n", encoding="utf-8")
    except OSError as exc:
        rt.notice(f"Não foi possível salvar: {exc}", "error", "✗")
        return
    rt.package()._saved_copies.append(path)
    rt.notice(f"Conversa salva em {path}")


def _compact(_: str) -> None:
    before = get_history_token_estimate()
    activity.start("Resumindo a conversa")
    try:
        ok, result = compact_history()
    finally:
        activity.stop()
    if not ok:
        rt.notice(result, "warn", "·")
        return
    rt.notice(f"Conversa compactada: ~{before} → ~{get_history_token_estimate()} tokens.")
    rt.console.print(Text(result, "dim2"))


def _reset(_: str) -> None:
    from ui import prompt

    reset_history()
    fast_cache.clear()
    conversations.new_conversation()
    rt.package()._saved_copies.clear()
    prompt.new_conversation()
    events.emit("clear")
    rt.notice("Conversa zerada.")


def _delete(arg: str) -> None:
    """Exclui a conversa. A janela já confirmou no próprio diálogo quando envia 'sim'."""
    from ui import prompt

    if normalize_input(arg) not in ("sim", "yes") and not rt.guardrails.confirm_user_action(
        "Excluir a conversa", "As mensagens, o documento aberto e as perguntas no histórico serão apagados. Não dá para desfazer."
    ):
        rt.notice("A conversa foi mantida.", "dim2", "·")
        return
    conversations.delete_current()
    reset_history()
    fast_cache.clear()
    rt.active_context.clear()
    rt.guardrails.forget_session()
    feedback.forget_session()
    registry.get("news").forget()
    copies = [str(path) for path in rt.package()._saved_copies if path.exists()]
    rt.package()._saved_copies.clear()
    rt.screen.clear()
    try:
        prompt.new_conversation(forget=True)
    except OSError as exc:
        rt.notice(f"A conversa foi excluída, mas não consegui limpar o histórico de digitação: {exc}", "error", "✗")
        return
    rt.notice("Conversa excluída." + (f" A cópia que você salvou continua em {', '.join(copies)}" if copies else ""))
