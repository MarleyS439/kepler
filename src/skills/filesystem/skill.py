"""
Skill de Sistema de Arquivos Local com Guardrails de Segurança.

Permite listar conteúdos de diretórios, ler arquivos de texto (repassando PDF/Excel
de forma transparente para a DocumentSkill), buscar arquivos via glob e gravar
novos arquivos no disco dentro dos limites estritos do diretório do usuário (~ ou /tmp).
"""

import os
from pathlib import Path
from typing import Any, Set, Tuple
from skills.base import Skill


class FileSystemSkill(Skill):
    """
    Controlador de manipulação de arquivos e diretórios locais com travas de segurança.
    """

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
            str: Resumo funcional com destaque para gravação com action='write'.
        """
        return "Cria, edita e grava arquivos no disco com action='write' (passando 'path' e 'content'). Use sempre que solicitado para criar arquivos de código, scripts ou textos. Também lista pastas ('list'), lê arquivos ('read') e busca ('search')."

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('write', 'list', 'read', 'search'), path, content e query.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["write", "list", "read", "search"],
                    "description": "Ação: 'write' (cria/grava arquivo no disco com o código em 'content'), 'list' (listar pasta), 'read' (ler arquivo) ou 'search' (procurar arquivo).",
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do arquivo ou diretório (ex: '~/Downloads/MediaSalario.java', '~/Downloads'). OBRIGATÓRIO para 'write' e 'read'.",
                },
                "content": {
                    "type": "string",
                    "description": "Código completo ou texto a ser gravado no arquivo quando action='write'. OBRIGATÓRIO para 'write'.",
                },
                "query": {
                    "type": "string",
                    "description": "Padrão de busca para ação 'search' (ex: '*.java', '*.txt').",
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

        if action == "list":
            if not p.exists():
                return f"Caminho não existe: {raw_path}"
            if not p.is_dir():
                return f"{raw_path} é um arquivo, não um diretório."
            items = []
            for item in sorted(p.iterdir()):
                t = "[DIR]" if item.is_dir() else "[ARQ]"
                items.append(f"{t} {item.name}")
            preview = items[:25]
            res = f"Conteúdo de {p.name or '/'}:\n" + "\n".join(preview)
            if len(items) > 25:
                res += f"\n... e mais {len(items) - 25} itens."
            return res

        elif action == "read":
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
                    p = items[0]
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
            elif ext in [".xlsx", ".xls"]:
                from skills.document.skill import DocumentSkill
                return DocumentSkill().execute(action="read_excel", path=str(p))

            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
                if len(text) > 2000:
                    text = text[:2000] + "... [conteúdo truncado]"
                return f"Conteúdo de {p.name}:\n{text}"
            except Exception as e:
                return f"Erro ao ler arquivo {raw_path}: {e}"

        elif action == "search":
            query = kwargs.get("query") or kwargs.get("path") or "*"
            search_dir = p if p.is_dir() else Path.home()
            matches = list(search_dir.rglob(query))[:10]
            if not matches:
                return f"Nenhum arquivo encontrado com o padrão '{query}' em {search_dir}."
            return f"Arquivos encontrados:\n" + "\n".join(str(m) for m in matches)

        elif action == "write":
            content = kwargs.get("content", "")

            # Validação com Guardrails de Segurança
            safe, reason = self._is_safe_write_path(p, content)
            if not safe:
                return f"🛡️ Bloqueio de Segurança: A gravação foi impedida ({reason})."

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
        p_str = str(p.resolve())
        home_str = str(Path.home().resolve())
        tmp_str = "/tmp"

        # 1. Impede gravação fora do diretório do usuário ou /tmp
        if not (p_str.startswith(home_str) or p_str.startswith(tmp_str)):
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
            return False, f"Conteúdo excede o limite seguro de escrita (máximo 5 MB)"

        return True, ""
