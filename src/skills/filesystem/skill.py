"""
Skill de Sistema de Arquivos Local com Guardrails de Segurança.

Permite listar conteúdos de diretórios, ler arquivos de texto (repassando PDF/Excel
de forma transparente para a DocumentSkill), buscar arquivos via glob e gravar
novos arquivos no disco dentro dos limites estritos do diretório do usuário (~ ou /tmp).
"""

import difflib
import hashlib
import os
import time
from pathlib import Path
from typing import Any, Dict, Set, Tuple
from config.paths import BASE_DIR
from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action, is_private_path

UNDO_DIR: Path = BASE_DIR / "undo"
UNDO_INDEX: Path = UNDO_DIR / "last_edit.json"
from config.paths import SCRATCH_DIR


# A última pasta listada: (caminho, subpastas, total de itens, quando)
last_listing = None

class FileSystemSkill(Skill):
    """
    Controlador de manipulação de arquivos e diretórios locais com travas de segurança.
    """

    direct_actions = frozenset({"write"})

    # Guardrails de Segurança de Arquivos
    MAX_WRITE_SIZE: int = 5 * 1024 * 1024  # 5 MB máximo por escrita
    # Quanto de um arquivo de texto cabe na resposta: precisa bastar para analisar e editar código
    READ_CHARS: int = 6000
    # Linhas do diff mostradas depois de uma edição
    DIFF_LINES: int = 40
    PROTECTED_SYSTEM_DIRS: Set[str] = {
        "/", "/etc", "/usr", "/boot", "/bin", "/sbin", "/lib", "/lib64",
        "/var", "/sys", "/proc", "/dev", "/opt", "/root", "/run"
    }
    PROTECTED_USER_FILES: Set[str] = {
        ".bashrc", ".bash_profile", ".bash_login", ".profile",
        ".zshrc", ".zshenv", ".pam_environment", "authorized_keys"
    }
    PROTECTED_USER_DIRS: Set[str] = {".ssh", ".gnupg"}

    SCRATCH_DIR: Path = SCRATCH_DIR

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'filesystem'
        """
        return "filesystem"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional com destaque para gravação, scan e rascunho temporário.
        """
        return (
            "Gerencia arquivos locais: 'scan' (varre uma pasta e agrupa arquivos por tipo: imagens, PDFs, planilhas, códigos), "
            "'write' (cria arquivos no disco com 'path' e 'content'), 'edit' (troca em um arquivo existente o trecho exato "
            "'old' por 'new', depois de lê-lo), 'append' (acrescenta 'content' no fim), 'list' (lista pasta), "
            "'read' (lê arquivo, inclusive código inteiro para análise) "
            "e 'scratch' (gerencia rascunhos temporários com subaction='write'/'read'/'clear' para economizar tokens)."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('scan', 'write', 'list', 'read', 'search', 'scratch'), path, content e query.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["scan", "write", "edit", "append", "undo", "list", "read", "search", "scratch"],
                    "description": (
                        "Ação: 'scan' (inventário inteligente agrupando por imagens, PDFs, códigos e planilhas), "
                        "'write' (grava arquivo no disco com 'path' e 'content'), "
                        "'edit' (em arquivo existente, troca trecho único exato 'old' por 'new' com diff e backup; leia o arquivo antes), "
                        "'append' (acrescenta 'content' no fim do arquivo), "
                        "'undo' (reverte a última edição registrada), "
                        "'list' (listar pasta), 'read' (ler arquivo, inclusive código para análise) "
                        "ou 'scratch' (pasta temporária de rascunho para reduzir tokens)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do arquivo ou diretório (ex: '~/Downloads', '~/Downloads/script.py').",
                },
                "content": {
                    "type": "string",
                    "description": "Texto completo a gravar com 'write', ou o que acrescentar com 'append'.",
                },
                "old": {
                    "type": "string",
                    "description": "Trecho exato do arquivo que a ação 'edit' vai substituir; copie como está no arquivo.",
                },
                "new": {
                    "type": "string",
                    "description": "Trecho que entra no lugar de 'old' na edição; vazio remove o trecho.",
                },
                "subaction": {
                    "type": "string",
                    "enum": ["write", "read", "clear"],
                    "description": "Para 'scratch': 'write', 'read' ou 'clear'.",
                },
                "query": {
                    "type": "string",
                    "description": "Para 'search': parte do nome ou padrão, ex.: '*.java'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa operações de listagem, leitura, busca ou escrita de arquivos locais.

        Args:
            **kwargs: Dicionário contendo 'action', 'path', 'content' ou 'query'.

        Returns:
            str: Conteúdo do arquivo, lista de itens encontrados ou confirmação da escrita.
        """
        from config import config

        action = kwargs.get("action", "list")
        default_root = str(config.active_workspace()) if config.CODE_MODE else "~"
        raw_path = kwargs.get("path") or default_root
        expanded = Path(os.path.expanduser(str(raw_path)))
        if config.CODE_MODE and not expanded.is_absolute():
            p = (config.active_workspace() / expanded).resolve()
        else:
            p = expanded.resolve()

        if action == "scan":
            if not p.exists():
                return f"Caminho não existe: {raw_path}"
            if not p.is_dir():
                return f"{raw_path} é um arquivo, não um diretório para escanear."

            # Categoriza os arquivos presentes na pasta
            imgs, pdfs, sheets, codes, others = [], [], [], [], []
            img_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff"}
            code_exts = {".py", ".java", ".c", ".cpp", ".h", ".sh", ".bash", ".js", ".ts", ".html", ".css", ".json", ".sql"}
            sheet_exts = {".xlsx", ".xls", ".csv"}

            for item in sorted(p.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True):
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    others.append(f"[DIR] {item.name}/")
                    continue
                ext = item.suffix.lower()
                size_kb = max(1, item.stat().st_size // 1024)
                if ext in img_exts:
                    imgs.append(f"🖼️ {item.name} ({size_kb} KB)")
                elif ext == ".pdf":
                    pdfs.append(f"📄 {item.name} ({size_kb} KB)")
                elif ext in sheet_exts:
                    sheets.append(f"📊 {item.name} ({size_kb} KB)")
                elif ext in code_exts:
                    codes.append(f"💻 {item.name} ({size_kb} KB)")
                else:
                    others.append(f"📁 {item.name} ({size_kb} KB)")

            total_files = len(imgs) + len(pdfs) + len(sheets) + len(codes) + len(others)
            report = [
                f"📊 Inventário Completo da Pasta '{p.name}':",
                f"• Total de itens encontrados: {total_files}",
                f"• Imagens ({len(imgs)}): {', '.join(imgs[:6]) if imgs else 'Nenhuma'}",
                f"• Documentos PDF ({len(pdfs)}): {', '.join(pdfs[:5]) if pdfs else 'Nenhum'}",
                f"• Planilhas/CSV ({len(sheets)}): {', '.join(sheets[:5]) if sheets else 'Nenhuma'}",
                f"• Códigos/Scripts ({len(codes)}): {', '.join(codes[:6]) if codes else 'Nenhum'}",
            ]
            if len(imgs) > 6:
                report.append(f"  ... e mais {len(imgs) - 6} imagem(ns).")
            return "\n".join(report)

        elif action == "scratch":
            self.SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
            sub = kwargs.get("subaction", "read")
            raw_name = Path(kwargs.get("path") or "memo.txt").name
            if not raw_name or raw_name in (".", "..") or "/" in raw_name or "\\" in raw_name:
                return "Erro: nome de rascunho inválido."
            scratch_file = (self.SCRATCH_DIR / raw_name).resolve()
            if not scratch_file.is_relative_to(self.SCRATCH_DIR.resolve()):
                return "Erro: caminho de rascunho inválido."
            filename = raw_name

            if sub == "write":
                content = kwargs.get("content", "")
                if len(content.encode("utf-8")) > self.MAX_WRITE_SIZE:
                    return "Erro: rascunho excede o limite de tamanho (5 MB)."
                flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(scratch_file), flags, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                return f"Rascunho temporário salvo com sucesso em '{filename}' ({len(content)} caracteres)."
            elif sub == "clear":
                cleared = 0
                for f in self.SCRATCH_DIR.iterdir():
                    if f.is_file():
                        f.unlink()
                        cleared += 1
                return f"Pasta temporária de rascunhos limpa com sucesso ({cleared} arquivos removidos)."
            else:  # read
                if not scratch_file.exists():
                    available = [f.name for f in self.SCRATCH_DIR.iterdir() if f.is_file()]
                    return f"Rascunho '{filename}' não existe. Arquivos disponíveis: {available or 'Nenhum'}."
                return f"Conteúdo do rascunho temporário '{filename}':\n" + scratch_file.read_text(encoding="utf-8", errors="ignore")[:3000]

        elif action == "list":
            if not p.exists():
                return f"Caminho não existe: {raw_path}"
            if not p.is_dir():
                return f"{raw_path} é um arquivo, não um diretório."
            items, folders = [], []
            for item in sorted(p.iterdir()):
                t = "[DIR]" if item.is_dir() else "[ARQ]"
                items.append(f"{t} {item.name}")
                if item.is_dir():
                    folders.append(item)
            # Guardada para "e o que tem lá?" logo depois (ver deterministic_router._inside_last)
            global last_listing
            last_listing = (p, folders, len(items), time.monotonic())
            preview = items[:25]
            # O caminho inteiro, para o modelo poder listar uma subpasta sem adivinhar onde ela está
            res = f"Conteúdo de {p}:\n" + "\n".join(preview)
            if len(items) > 25:
                res += f"\n... e mais {len(items) - 25} itens."
            return res

        elif action == "read":
            safe_read, read_reason = self._is_safe_read_path(p)
            if not safe_read:
                audit_log("filesystem", "read", str(p), f"BLOCKED: {read_reason}")
                return f"🛡️ Bloqueio de Segurança: A leitura foi impedida ({read_reason})."

            if not p.exists():
                from skills.document import finder
                p, problem = finder.locate(raw_path)
                if problem:
                    return problem
                # O arquivo encontrado é outro e passa pela mesma verificação
                safe_read, read_reason = self._is_safe_read_path(p)
                if not safe_read:
                    audit_log("filesystem", "read", str(p), f"BLOCKED: {read_reason}")
                    return f"🛡️ Bloqueio de Segurança: A leitura foi impedida ({read_reason})."

            if p.is_dir():
                items = sorted([f for f in p.iterdir() if f.is_file()], key=lambda f: f.stat().st_mtime, reverse=True)
                if not items:
                    return f"A pasta '{p.name}' não contém nenhum arquivo."
                # Se houver PDF na pasta, delega automaticamente para leitura do PDF
                pdfs = [f for f in items if f.suffix.lower() == ".pdf"]
                if pdfs:
                    from skills.document.skill import DocumentSkill
                    return DocumentSkill().execute(action="read_pdf", path=str(pdfs[0]))
                # Se houver planilhas
                excels = [f for f in items if f.suffix.lower() in [".xlsx", ".xls", ".csv"]]
                if excels:
                    from skills.document.skill import DocumentSkill
                    return DocumentSkill().execute(action="read_excel", path=str(excels[0]))
                if len(items) == 1:
                    return self.execute(action="read", path=str(items[0]))
                else:
                    preview_files = ", ".join([f.name for f in items[:8]])
                    return f"'{raw_path}' é uma pasta com {len(items)} arquivos: {preview_files}. Especifique qual arquivo deseja ler."

            if not p.is_file():
                return f"Arquivo não encontrado: {raw_path}"

            # Se for PDF ou Excel, delega transparentemente para DocumentSkill
            ext = p.suffix.lower()
            if ext == ".pdf":
                from skills.document.skill import DocumentSkill
                return DocumentSkill().execute(action="read_pdf", path=str(p))
            elif ext in [".xlsx", ".xls", ".docx", ".odt"]:
                from skills.document.skill import DocumentSkill
                return DocumentSkill().execute(action="read_document", path=str(p))

            if is_private_path(p) and not confirm_user_action("filesystem:read", f"Ler arquivo privado: {p}"):
                audit_log("filesystem", "read", str(p), "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: A leitura de '{p.name}' foi cancelada."

            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
                try:
                    from memory.active_context import active_context
                    active_context.set_active_document(
                        name=p.name,
                        path=str(p),
                        doc_type="text",
                        full_text=text,
                    )
                except Exception:
                    pass
                if len(text) > self.READ_CHARS:
                    lines = text.count("\n") + 1
                    text = text[: self.READ_CHARS] + f"\n... [conteúdo truncado; o arquivo tem {lines} linhas]"
                return f"Conteúdo de {p.name}:\n{text}"
            except Exception as e:
                return f"Erro ao ler arquivo {raw_path}: {e}"

        elif action == "search":
            query = kwargs.get("query") or kwargs.get("path") or "*"
            search_dir = p if p.is_dir() else Path.home()
            if not any(c in query for c in "*?["):
                # Sem curingas é um nome, talvez incompleto ou mal transcrito
                from skills.document import finder
                found = finder.find_files(Path(query).name, None if search_dir == Path.home() else search_dir, extensions=None)
                found = [m for m in found if self._is_safe_read_path(m)[0]]
                if found:
                    return "Arquivos encontrados:\n" + "\n".join(str(m) for m in found[:10])
                return f"Nenhum arquivo com nome parecido com '{query}' em {search_dir}."
            matches = [m for m in search_dir.rglob(query) if self._is_safe_read_path(m)[0]][:10]
            if not matches:
                return f"Nenhum arquivo encontrado com o padrão '{query}' em {search_dir}."
            return "Arquivos encontrados:\n" + "\n".join(str(m) for m in matches)

        elif action in ("edit", "append"):
            return self._edit_file(p, raw_path, action, kwargs)

        elif action == "undo":
            return self._undo_last_edit()

        elif action == "write":
            content = kwargs.get("content", "")

            # Validação com Guardrails de Segurança
            safe, reason = self._is_safe_write_path(p, content)
            if not safe:
                audit_log("filesystem", "write", str(p), f"BLOCKED: {reason}")
                return f"🛡️ Bloqueio de Segurança: A gravação foi impedida ({reason})."

            code_approved = bool(kwargs.get("_code_approved", False))
            if config.CODE_MODE:
                from core import code_tools

                status, code_reason, _ = code_tools.check_write_safety(
                    str(p), config.active_workspace(), approval_mode=getattr(config, "CODE_APPROVAL", "ask")
                )
                if status == "block":
                    audit_log("filesystem", "write", str(p), f"BLOCKED_CODE_MODE: {code_reason}")
                    return f"🛡️ {code_reason}"
                if status == "confirm" and not code_approved and p.exists():
                    if not confirm_user_action("filesystem:write", f"Sobrescrever arquivo existente: {p}"):
                        audit_log("filesystem", "write", str(p), "DENIED_OVERWRITE")
                        return f"🛡️ Autorização Negada: A sobrescrita de '{p.name}' foi cancelada."
            else:
                if p.exists() and not confirm_user_action("filesystem:write", f"Sobrescrever arquivo existente: {p}"):
                    audit_log("filesystem", "write", str(p), "DENIED_OVERWRITE")
                    return f"🛡️ Autorização Negada: A sobrescrita de '{p.name}' foi cancelada."

                # Um arquivo novo em ~/.config ou ~/.local pode passar a ser executado no próximo login
                if not p.exists() and is_private_path(p) and not confirm_user_action("filesystem:write", f"Criar arquivo oculto: {p}"):
                    audit_log("filesystem", "write", str(p), "DENIED_BY_USER")
                    return f"🛡️ Autorização Negada: A criação de '{p.name}' foi cancelada."

            audit_log("filesystem", "write", str(p), "ALLOWED")

            try:
                if config.CODE_MODE:
                    from core import code_tools

                    existed = p.is_file()
                    old_text = p.read_text(encoding="utf-8", errors="replace") if existed else ""
                    code_tools.save_undo_snapshot(p, existed, old_text)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                return f"Arquivo {p.name} gravado com sucesso em {p.parent}."
            except Exception as e:
                return f"Erro ao gravar arquivo {raw_path}: {e}"

        return "Ação de arquivos não reconhecida."

    def _edit_file(self, p: Path, raw_path: str, action: str, kwargs: Dict[str, Any]) -> str:
        """
        Edita um arquivo existente sem reescrevê-lo inteiro: 'edit' troca um trecho exato e 'append'
        acrescenta no fim. A versão anterior fica guardada na pasta de rascunhos do assistente.

        Args:
            p: Caminho resolvido do arquivo a editar.
            raw_path: Caminho como veio do modelo, para mensagens de erro.
            action: 'edit' ou 'append'.
            kwargs: Argumentos do modelo ('old', 'new' ou 'content').

        Returns:
            str: Confirmação com um diff curto, ou erro dizendo o que faltou.
        """
        content = str(kwargs.get("content") or "")
        old, new = str(kwargs.get("old") or ""), str(kwargs.get("new") or "")
        if action == "append" and not content:
            return "Erro: a ação 'append' precisa do texto em 'content'."
        if action == "edit" and not old:
            return "Erro: a ação 'edit' precisa do trecho exato em 'old'; leia o arquivo antes de editar."

        safe, reason = self._is_safe_write_path(p, content or f"{old}->{new}")
        if not safe:
            audit_log("filesystem", action, str(p), f"BLOCKED: {reason}")
            return f"🛡️ Bloqueio de Segurança: A edição foi impedida ({reason})."
        if not p.exists() or p.is_dir():
            return f"Arquivo não encontrado: {raw_path}"

        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return f"Erro: {p.name} não é um arquivo de texto."
        except OSError as exc:
            return f"Erro ao ler {raw_path}: {exc}"

        if action == "append":
            changed = text + ("" if not content or text.endswith("\n") else "\n") + content + "\n"
            summary = "conteúdo acrescentado no fim"
        else:
            count = text.count(old)
            if count == 0:
                return (f"Erro: o trecho pedido não existe em {p.name}. Leia o arquivo de novo e copie o trecho "
                        "exato, com a mesma indentação, para 'old'.")
            if count > 1 and not kwargs.get("replace_all"):
                return (f"Erro: o trecho em 'old' aparece {count} vezes em {p.name}. Inclua mais linhas de contexto "
                        "para garantir substituição única.")
            changed = text.replace(old, new) if kwargs.get("replace_all") else text.replace(old, new, 1)
            summary = f"{count if kwargs.get('replace_all') else 1} trecho(s) substituído(s)"
        if changed == text:
            return "Nada mudou: o novo texto é igual ao atual."

        try:
            self._keep_backup(p, text)
            from config import config

            if config.CODE_MODE:
                from core import code_tools

                code_tools.save_undo_snapshot(p, True, text)
            p.write_text(changed, encoding="utf-8")
        except OSError as exc:
            return f"Erro ao gravar {raw_path}: {exc}"
        audit_log("filesystem", action, str(p), "ALLOWED")
        diff = "\n".join(list(difflib.unified_diff(text.splitlines(), changed.splitlines(), lineterm="", n=1))[: self.DIFF_LINES])
        return f"{p.name}: {summary}.\n{diff}" if diff else f"{p.name}: {summary}."

    def _keep_backup(self, p: Path, text: str) -> None:
        """Guarda backup para rollback em ~/.voice_assistant/undo/ e também na pasta de rascunhos."""
        import json as _json
        import time as _time

        folder = self.SCRATCH_DIR / "backups"
        name = f"{hashlib.sha1(str(p).encode()).hexdigest()[:10]}-{p.name}"
        target = folder / name
        if not target.exists():
            folder.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        UNDO_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(UNDO_DIR, 0o700)
        undo_file = UNDO_DIR / f"{int(_time.time() * 1000)}-{name}"
        fd = os.open(undo_file, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        idx_fd = os.open(UNDO_INDEX, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(idx_fd, "w", encoding="utf-8") as fh:
            _json.dump({"path": str(p), "backup": str(undo_file)}, fh, ensure_ascii=False)

    @staticmethod
    def _undo_last_edit() -> str:
        """Reverte a última edição registrada em ~/.voice_assistant/undo/."""
        import json as _json

        if not UNDO_INDEX.is_file():
            return "Não há edição anterior registrada para reverter."
        try:
            meta = _json.loads(UNDO_INDEX.read_text(encoding="utf-8"))
            target = Path(str(meta["path"])).resolve()
            backup = Path(str(meta["backup"])).resolve()
            if not backup.is_relative_to(UNDO_DIR.resolve()) or not backup.is_file():
                return "Arquivo de backup da última edição inválido ou não encontrado."
            restored = backup.read_text(encoding="utf-8")
            safe, reason = FileSystemSkill()._is_safe_write_path(target, restored)
            if not safe or is_private_path(target):
                audit_log("filesystem", "undo", str(target), f"BLOCKED: {reason or 'private_path'}")
                return "🛡️ Bloqueio de Segurança: reversão impedida para este caminho."
            target.write_text(restored, encoding="utf-8")
            backup.unlink(missing_ok=True)
            UNDO_INDEX.unlink(missing_ok=True)
            audit_log("filesystem", "undo", str(target), "ALLOWED")
            return f"Edição revertida com sucesso em {target.name}."
        except (OSError, KeyError, ValueError) as exc:
            return f"Erro ao reverter última edição: {exc}"

    def _is_safe_write_path(self, p: Path, content: str) -> Tuple[bool, str]:
        """
        Valida se o caminho de escrita respeita os limites de segurança da máquina.

        Args:
            p: Caminho resolvido do arquivo pretendido.
            content: Conteúdo a ser escrito.

        Returns:
            Tuple[bool, str]: (Permissão concedida?, Justificativa caso bloqueado).
        """
        resolved = p.resolve()
        p_str = str(resolved)

        # 1. Impede gravação fora do diretório do usuário ou /tmp
        if not (resolved.is_relative_to(Path.home().resolve()) or resolved.is_relative_to("/tmp")):
            return False, f"Tentativa de gravação fora da pasta do usuário ou /tmp ({p})"

        # 2. Impede gravação em diretórios de sistema
        for sys_dir in self.PROTECTED_SYSTEM_DIRS:
            if sys_dir != "/" and p_str.startswith(sys_dir):
                return False, f"O diretório '{sys_dir}' é reservado ao sistema operacional"

        # 3. Impede modificação de arquivos de inicialização de shell e chaves
        if p.name in self.PROTECTED_USER_FILES:
            return False, f"O arquivo '{p.name}' é um arquivo crítico de configuração do usuário"

        for part in p.parts:
            if part in self.PROTECTED_USER_DIRS:
                return False, f"Acesso de escrita bloqueado na pasta de segurança '{part}'"

        # 4. Limite de tamanho de escrita
        if len(content.encode("utf-8")) > self.MAX_WRITE_SIZE:
            return False, "Conteúdo excede o limite seguro de escrita (máximo 5 MB)"

        return True, ""

    def _is_safe_read_path(self, p: Path) -> Tuple[bool, str]:
        """
        Bloqueia leitura de chaves privadas, arquivos .env, credenciais e arquivos críticos de sistema.
        """
        resolved = p.resolve()
        p_str = str(resolved)
        name_lower = resolved.name.lower()

        for part in resolved.parts:
            if part in self.PROTECTED_USER_DIRS:
                return False, f"acesso a diretório sensível '{part}' bloqueado"

        if name_lower == ".env" or name_lower.startswith(".env."):
            return False, f"arquivo de segredos '{resolved.name}' bloqueado"

        if name_lower in (".netrc", ".pgpass") or name_lower.endswith((".pem", ".key", ".p12", ".pfx", ".kdbx")):
            return False, f"arquivo de credenciais '{resolved.name}' bloqueado"

        if any(tok in name_lower for tok in ("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials", "secret", "kwallet")):
            return False, f"arquivo potencialmente sensível '{resolved.name}' bloqueado"

        if p_str in {"/etc/shadow", "/etc/gshadow", "/etc/sudoers"} or p_str.startswith("/etc/sudoers.d/"):
            return False, "arquivo crítico de autenticação do sistema bloqueado"

        if p_str.startswith("/proc/") and p_str.endswith("/environ"):
            return False, "variáveis de ambiente de processo bloqueadas"

        return True, ""
