"""
Skill de Sistema de Arquivos Local com Guardrails de Segurança.

Permite listar conteúdos de diretórios, ler arquivos de texto (repassando PDF/Excel
de forma transparente para a DocumentSkill), buscar arquivos via glob e gravar
novos arquivos no disco dentro dos limites estritos do diretório do usuário (~ ou /tmp).
"""

import time
from pathlib import Path
from typing import Any, Set, Tuple
from skills.base import Skill
from skills.guardrails import audit_log, confirm_user_action, is_private_path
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
            "'write' (cria arquivos no disco com 'path' e 'content'), 'list' (lista pasta), 'read' (lê arquivo) "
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
                    "enum": ["scan", "write", "list", "read", "search", "scratch"],
                    "description": (
                        "Ação: 'scan' (inventário inteligente agrupando por imagens, PDFs, códigos e planilhas), "
                        "'write' (grava arquivo no disco com 'path' e 'content'), 'list' (listar pasta), "
                        "'read' (ler arquivo) ou 'scratch' (pasta temporária de rascunho para reduzir tokens)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do arquivo ou diretório (ex: '~/Downloads', '~/Downloads/script.py').",
                },
                "content": {
                    "type": "string",
                    "description": "Código completo ou texto a ser gravado no arquivo quando action='write'.",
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
        action = kwargs.get("action", "list")
        raw_path = kwargs.get("path", "~")
        p = Path(raw_path).expanduser().resolve()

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
            filename = Path(kwargs.get("path") or "memo.txt").name
            scratch_file = self.SCRATCH_DIR / filename

            if sub == "write":
                content = kwargs.get("content", "")
                scratch_file.write_text(content, encoding="utf-8")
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
                if len(text) > 2000:
                    text = text[:2000] + "... [conteúdo truncado]"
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

        elif action == "write":
            content = kwargs.get("content", "")

            # Validação com Guardrails de Segurança
            safe, reason = self._is_safe_write_path(p, content)
            if not safe:
                audit_log("filesystem", "write", str(p), f"BLOCKED: {reason}")
                return f"🛡️ Bloqueio de Segurança: A gravação foi impedida ({reason})."

            if p.exists() and not confirm_user_action("filesystem:write", f"Sobrescrever arquivo existente: {p}"):
                audit_log("filesystem", "write", str(p), "DENIED_OVERWRITE")
                return f"🛡️ Autorização Negada: A sobrescrita de '{p.name}' foi cancelada."

            # Um arquivo novo em ~/.config ou ~/.local pode passar a ser executado no próximo login
            if not p.exists() and is_private_path(p) and not confirm_user_action("filesystem:write", f"Criar arquivo oculto: {p}"):
                audit_log("filesystem", "write", str(p), "DENIED_BY_USER")
                return f"🛡️ Autorização Negada: A criação de '{p.name}' foi cancelada."

            audit_log("filesystem", "write", str(p), "ALLOWED")

            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                return f"Arquivo {p.name} gravado com sucesso em {p.parent}."
            except Exception as e:
                return f"Erro ao gravar arquivo {raw_path}: {e}"

        return "Ação de arquivos não reconhecida."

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

        if any(tok in name_lower for tok in ("id_rsa", "id_ed25519", "id_ecdsa", "credentials", "secret")):
            return False, f"arquivo potencialmente sensível '{resolved.name}' bloqueado"

        if p_str in {"/etc/shadow", "/etc/gshadow", "/etc/sudoers"} or p_str.startswith("/etc/sudoers.d/"):
            return False, "arquivo crítico de autenticação do sistema bloqueado"

        return True, ""
