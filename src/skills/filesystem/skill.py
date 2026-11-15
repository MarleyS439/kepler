import os
from pathlib import Path
from skills.base import Skill


class FileSystemSkill(Skill):
    @property
    def name(self) -> str:
        return "filesystem"

    @property
    def description(self) -> str:
        return "Acessa o sistema de arquivos local: lista pastas, lê o conteúdo de arquivos de texto ou busca arquivos."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list", "read", "search", "write"],
                    "description": "Ação: 'list' (listar diretório), 'read' (ler arquivo), 'search' (procurar arquivo) ou 'write' (escrever).",
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do diretório ou arquivo (suporta ~). Ex: '~/Downloads', '~/Desktop'.",
                },
                "query": {
                    "type": "string",
                    "description": "Padrão de busca para ação 'search' (ex: '*.java', '*.txt').",
                },
                "content": {
                    "type": "string",
                    "description": "Conteúdo a escrever caso a ação seja 'write'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs) -> str:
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
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
                return f"Arquivo {p.name} gravado com sucesso."
            except Exception as e:
                return f"Erro ao gravar arquivo {raw_path}: {e}"

        return "Ação de arquivos não reconhecida."
