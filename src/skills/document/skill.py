"""
Skill de Processamento de Documentos e Planilhas (PDF, Word, Excel/CSV e texto).

Lê qualquer documento a partir do nome aproximado, sem que seja preciso dizer o formato, e
atualiza células ou acrescenta linhas em planilhas existentes (.xlsx).
"""

import csv
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any, List, Optional
from xml.etree import ElementTree
from skills.base import Skill
from skills.document import finder
from skills.guardrails import audit_log, confirm_user_action, is_private_path


class DocumentSkill(Skill):
    """
    Controlador para leitura de documentos e manipulação de planilhas eletrônicas.
    """

    MAX_WORD_XML: int = 30 * 1024 * 1024

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'document'
        """
        return "document"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para leitura de PDF e leitura/edição de Excel e CSV.
        """
        return (
            "Lê documentos locais (PDF, Word, planilhas e texto) pelo nome aproximado, sem precisar da extensão, "
            "e edita planilhas Excel (.xlsx)."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('read_document', 'edit_excel'), path e opções específicas.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["read_document", "edit_excel"],
                    "description": (
                        "Ação a executar: 'read_document' (ler um documento de qualquer formato) ou "
                        "'edit_excel' (adicionar linha ou alterar célula no Excel)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Pasta e nome do arquivo. O nome pode ser aproximado e sem extensão. Ex: '~/Downloads/termo de aceite'.",
                },
                "page": {
                    "type": "integer",
                    "description": "Número específico da página do PDF para ler (opcional, indexado em 1).",
                },
                "max_pages": {
                    "type": "integer",
                    "description": "Quantidade máxima de páginas a extrair do PDF (padrão: 5).",
                },
                "sheet": {
                    "type": "string",
                    "description": "Nome da aba da planilha Excel (opcional; padrão é a primeira aba ativa).",
                },
                "cell": {
                    "type": "string",
                    "description": "Coordenada da célula para editar (ex: 'A1', 'B2', 'C10').",
                },
                "value": {
                    "type": "string",
                    "description": "Valor a ser gravado na célula especificada em 'cell'.",
                },
                "row_data": {
                    "type": "string",
                    "description": (
                        "Dados de uma nova linha a adicionar na planilha, separados por vírgula "
                        "ou como JSON array. Ex: '2026-11-15, Supermercado, 150.00' ou '[\"A\", \"B\", 12]'"
                    ),
                },
                "max_rows": {
                    "type": "integer",
                    "description": "Número máximo de linhas para ler da planilha (padrão: 35).",
                },
            },
            "required": ["action", "path"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a operação de leitura ou edição documental.

        Args:
            **kwargs: Dicionário contendo os parâmetros validados.

        Returns:
            str: Conteúdo textual extraído ou confirmação da edição.
        """
        action = kwargs.get("action", "")
        raw_path = kwargs.get("path", "")
        if not raw_path:
            return "Erro: Nenhum caminho de arquivo fornecido."

        if action == "edit_excel":
            p = self._existing_sheet(raw_path)
        else:
            p, problem = finder.locate(raw_path, self._extensions(action))
            if problem:
                return problem
        if is_private_path(p) and not confirm_user_action(f"document:{action}", f"Acessar arquivo privado: {p}"):
            audit_log("document", action, str(p), "DENIED_BY_USER")
            return f"🛡️ Autorização Negada: O acesso a '{p.name}' foi cancelado."

        if action in ("read_document", "read", "read_pdf", "read_excel"):
            if p.is_dir():
                latest = finder.recent_files(p, 1, self._extensions(action))
                if not latest:
                    return f"Nenhum documento foi encontrado na pasta '{p.name}'."
                p = latest[0]
            # O formato vem do arquivo, e não do que o modelo supôs
            suffix = p.suffix.lower()
            action = "read_pdf" if suffix == ".pdf" else "read_excel" if suffix in finder.SHEETS else "read_text"

        if action == "read_text":
            if p.suffix.lower() in finder.WORD:
                return self._read_word(p)
            from skills.filesystem.skill import FileSystemSkill
            return FileSystemSkill().execute(action="read", path=str(p))

        elif action == "read_pdf":
            page = kwargs.get("page")
            max_pages = int(kwargs.get("max_pages") or 5)
            return self._read_pdf(p, page=page, max_pages=max_pages)

        elif action == "read_excel":
            sheet = kwargs.get("sheet")
            max_rows = int(kwargs.get("max_rows") or 35)
            return self._read_excel(p, sheet=sheet, max_rows=max_rows)

        elif action == "edit_excel":
            sheet = kwargs.get("sheet")
            cell = kwargs.get("cell")
            value = kwargs.get("value")
            row_data = kwargs.get("row_data")
            return self._edit_excel(p, sheet=sheet, cell=cell, value=value, row_data=row_data)

        return f"Erro: Ação de documento '{action}' não reconhecida. Use 'read_document' ou 'edit_excel'."

    @staticmethod
    def _extensions(action: str) -> frozenset:
        """Formatos procurados quando o nome não é exato. Só um pedido de planilha restringe a busca."""
        return finder.SHEETS if action == "read_excel" else finder.READABLE

    @staticmethod
    def _existing_sheet(raw_path: str) -> Path:
        """Planilha a editar. Aqui só vale o mesmo nome, a menos de acentos e maiúsculas: errar o arquivo alteraria outro."""
        path = Path(raw_path).expanduser().resolve()
        if not path.exists():
            found, problem = finder.locate(raw_path, frozenset({".xlsx"}))
            if not problem and found.is_file() and finder.same_name(path.stem, found.stem):
                return found
        return path

    def _read_word(self, path: Path) -> str:
        """Extrai o texto de um documento do Word (.docx) ou do LibreOffice (.odt)."""
        member = "word/document.xml" if path.suffix.lower() == ".docx" else "content.xml"
        try:
            with zipfile.ZipFile(path) as package:
                # Um arquivo pequeno pode se expandir até ocupar toda a memória
                if package.getinfo(member).file_size > self.MAX_WORD_XML:
                    return f"Erro: o documento '{path.name}' é grande demais para ser lido."
                root = ElementTree.fromstring(package.read(member))
        except (zipfile.BadZipFile, KeyError, OSError, ElementTree.ParseError) as e:
            return f"Erro ao ler '{path.name}': {e}"
        paragraphs = []
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] in ("p", "h"):
                pieces = []
                for node in element.iter():
                    tag = node.tag.rsplit("}", 1)[-1]
                    if tag in ("tab", "br", "line-break", "s"):
                        pieces.append(" ")
                    # No .docx o texto fica só em 't'; no .odt, em qualquer elemento
                    if node.text and (tag == "t" or path.suffix.lower() == ".odt"):
                        pieces.append(node.text)
                    if node.tail and node is not element and path.suffix.lower() == ".odt":
                        pieces.append(node.tail)
                paragraphs.append(re.sub(r"\s+", " ", "".join(pieces)).strip())
        text = "\n".join(p for p in paragraphs if p)
        if not text:
            return f"O documento '{path.name}' não tem texto."

        from memory.active_context import active_context
        active_context.set_active_document(name=path.name, path=str(path), doc_type="word", full_text=text)
        shown = text if len(text) <= 4200 else text[:4200] + "\n\n... [conteúdo truncado para economizar tokens]"
        return f"Documento: {path.name}\n\n{shown}"

    def _read_pdf(self, path: Path, page: Optional[int] = None, max_pages: int = 8) -> str:
        """
        Extrai texto de um arquivo PDF utilizando pypdf ou o utilitário do sistema pdftotext.
        Se um diretório for informado, localiza e lê automaticamente o arquivo .pdf mais recente na pasta.

        Args:
            path: Caminho do arquivo PDF ou diretório onde ele se encontra.
            page: Página específica para extração (1-indexada).
            max_pages: Limite máximo de páginas a ler (padrão: 8).

        Returns:
            str: Texto consolidado das páginas extraídas.
        """
        if not path.exists():
            return f"Erro: Arquivo ou pasta não encontrado: {path}"

        resolved_msg = ""
        if path.is_dir():
            pdfs = sorted(list(path.glob("*.pdf")) + list(path.glob("*/*.pdf")), key=lambda f: f.stat().st_mtime, reverse=True)
            if not pdfs:
                return f"Nenhum arquivo .pdf foi encontrado dentro da pasta '{path}'."
            resolved_msg = f"[Localizado automaticamente o arquivo '{pdfs[0].name}' na pasta '{path.name}']\n"
            path = pdfs[0]

        if not path.is_file():
            return f"Erro: O caminho {path} não é um arquivo."

        extracted_text: List[str] = []
        total_pages = 0

        # Tentativa primária: pypdf
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            total_pages = len(reader.pages)

            if total_pages == 0:
                return f"{resolved_msg}O arquivo PDF '{path.name}' está vazio."

            if page is not None:
                p_idx = int(page) - 1
                if 0 <= p_idx < total_pages:
                    text = reader.pages[p_idx].extract_text() or ""
                    return f"{resolved_msg}Documento PDF: {path.name} (Página {page} de {total_pages})\n\n{text.strip() or '[Página sem texto extraível]'}"
                else:
                    return f"{resolved_msg}Página {page} inválida. O PDF '{path.name}' possui {total_pages} página(s)."

            limit = min(total_pages, max_pages)
            for i in range(limit):
                p_text = reader.pages[i].extract_text() or ""
                p_clean = p_text.strip()
                if p_clean:
                    extracted_text.append(f"--- Página {i+1} ---\n{p_clean}")

        except Exception:
            # Fallback para utilitário pdftotext do sistema Linux
            if shutil.which("pdftotext"):
                try:
                    cmd = ["pdftotext"]
                    if page is not None:
                        cmd.extend(["-f", str(page), "-l", str(page)])
                    else:
                        cmd.extend(["-l", str(max_pages)])
                    cmd.extend([str(path), "-"])
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                    if res.returncode == 0 and res.stdout.strip():
                        return f"{resolved_msg}Documento PDF: {path.name} (extraído via pdftotext)\n\n{res.stdout.strip()[:3800]}"
                except Exception:
                    pass
            return f"{resolved_msg}Erro ao ler PDF '{path.name}': Instale o pacote python 'pypdf' ou a ferramenta de sistema 'poppler'."

        if not extracted_text:
            return f"{resolved_msg}Nenhum texto legível foi extraído do PDF '{path.name}'. O documento pode conter apenas imagens escaneadas."

        header = f"{resolved_msg}Documento PDF: {path.name} (Visualizando {len(extracted_text)} de {total_pages} páginas):\n\n"
        full = header + "\n\n".join(extracted_text)

        # Registra no ActiveContext (memória de trabalho + cache em disco)
        try:
            from memory.active_context import active_context
            active_context.set_active_document(
                name=path.name,
                path=str(path),
                doc_type="pdf",
                full_text="\n\n".join(extracted_text),
                pages=extracted_text,
            )
        except Exception:
            pass

        if len(full) > 4200:
            full = full[:4200] + "\n\n... [conteúdo truncado para economizar tokens]"
        return full

    def _read_excel(self, path: Path, sheet: Optional[str] = None, max_rows: int = 35) -> str:
        """
        Lê e formata dados tabulares de planilhas Excel (.xlsx, .xls) ou CSV.
        Se um diretório for informado, localiza e lê automaticamente a planilha mais recente na pasta.

        Args:
            path: Caminho da planilha, CSV ou diretório onde se encontra.
            sheet: Nome da aba (opcional).
            max_rows: Limite de linhas a carregar.

        Returns:
            str: Tabela textual formatada.
        """
        if not path.exists():
            return f"Erro: Arquivo ou pasta não encontrado: {path}"

        resolved_msg = ""
        # Aviso de qual arquivo foi escolhido quando a pessoa apontou uma pasta
        resolved_msg = ""
        if path.is_dir():
            excels = sorted(
                list(path.glob("*.xlsx")) + list(path.glob("*.xls")) + list(path.glob("*.csv")),
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            )
            if not excels:
                return f"Nenhum arquivo Excel (.xlsx, .xls) ou CSV foi encontrado na pasta '{path}'."
            resolved_msg = f"[Localizado automaticamente o arquivo '{excels[0].name}' na pasta '{path.name}']\n"
            path = excels[0]

        ext = path.suffix.lower()

        # Arquivos CSV
        if ext == ".csv":
            try:
                rows: List[List[str]] = []
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    reader = csv.reader(f)
                    for idx, r in enumerate(reader):
                        if idx >= max_rows:
                            break
                        rows.append(r)
                if not rows:
                    return f"A planilha CSV '{path.name}' está vazia."
                formatted = self._format_table(f"Planilha CSV: {path.name}", rows)
                try:
                    from memory.active_context import active_context
                    active_context.set_active_document(
                        name=path.name,
                        path=str(path),
                        doc_type="csv",
                        full_text=formatted,
                    )
                except Exception:
                    pass
                return resolved_msg + formatted
            except Exception as e:
                return f"Erro ao ler CSV '{path.name}': {e}"

        # Arquivos Excel (.xlsx, .xls)
        try:
            import openpyxl
            wb = openpyxl.load_workbook(str(path), data_only=True)
            active_sheet = wb[sheet] if sheet and sheet in wb.sheetnames else wb.active

            rows = []
            for r_idx, row in enumerate(active_sheet.iter_rows(values_only=True)):
                if r_idx >= max_rows:
                    break
                row_str = [str(c) if c is not None else "" for c in row]
                if any(row_str):
                    rows.append(row_str)

            if not rows:
                return f"A aba '{active_sheet.title}' da planilha '{path.name}' está vazia."

            sheets_info = f"(Abas disponíveis: {', '.join(wb.sheetnames)})"
            formatted = self._format_table(f"Planilha Excel: {path.name} | Aba: {active_sheet.title} {sheets_info}", rows)
            try:
                from memory.active_context import active_context
                active_context.set_active_document(
                    name=path.name,
                    path=str(path),
                    doc_type="excel",
                    full_text=formatted,
                )
            except Exception:
                pass
            return resolved_msg + formatted

        except ImportError:
            return "Erro: O pacote 'openpyxl' é necessário para ler arquivos Excel (.xlsx). Instale com: pip install openpyxl"
        except Exception as e:
            return f"Erro ao ler planilha Excel '{path.name}': {e}"

    def _edit_excel(
        self,
        path: Path,
        sheet: Optional[str] = None,
        cell: Optional[str] = None,
        value: Optional[str] = None,
        row_data: Optional[str] = None,
    ) -> str:
        """
        Edita uma célula ou adiciona uma nova linha em planilha Excel (.xlsx).

        Args:
            path: Caminho da planilha.
            sheet: Nome da aba.
            cell: Coordenada da célula (ex: 'B2').
            value: Valor a atribuir na célula.
            row_data: Dados da nova linha (separados por vírgula ou JSON array).

        Returns:
            str: Confirmação da alteração ou mensagem de erro.
        """
        if not path.suffix.lower() == ".xlsx":
            return "Edição direta no momento é suportada apenas em arquivos Excel .xlsx."

        try:
            import openpyxl
            if path.exists():
                wb = openpyxl.load_workbook(str(path))
            else:
                wb = openpyxl.Workbook()

            ws = wb[sheet] if sheet and sheet in wb.sheetnames else wb.active

            changes = []
            if cell and value is not None:
                ws[cell.upper()] = value
                changes.append(f"Célula {cell.upper()} alterada para '{value}'")

            if row_data:
                parsed_row: List[Any] = []
                if row_data.strip().startswith("[") and row_data.strip().endswith("]"):
                    try:
                        parsed_row = json.loads(row_data)
                    except Exception:
                        parsed_row = [x.strip() for x in row_data.split(",")]
                else:
                    parsed_row = [x.strip() for x in row_data.split(",")]

                ws.append(parsed_row)
                changes.append(f"Nova linha adicionada com {len(parsed_row)} coluna(s): {parsed_row}")

            if not changes:
                return "Nenhuma alteração informada. Forneça 'cell' e 'value' ou 'row_data'."

            wb.save(str(path))
            return f"Planilha '{path.name}' atualizada com sucesso!\nAlterações:\n• " + "\n• ".join(changes)

        except ImportError:
            return "Erro: O pacote 'openpyxl' é necessário para editar arquivos Excel. Instale com: pip install openpyxl"
        except Exception as e:
            return f"Erro ao editar planilha '{path.name}': {e}"

    def _format_table(self, title: str, rows: List[List[str]]) -> str:
        """Formata matriz de linhas e colunas em tabela ASCII alinhada."""
        if not rows:
            return f"{title}\n[Sem dados]"

        max_cols = max(len(r) for r in rows)
        norm_rows = [r + [""] * (max_cols - len(r)) for r in rows]

        col_widths = [0] * max_cols
        for r in norm_rows:
            for idx, c in enumerate(r):
                col_widths[idx] = max(col_widths[idx], len(str(c)[:25]))

        lines = [title, ""]
        for idx, r in enumerate(norm_rows):
            formatted_cells = [f"{str(c)[:25]:<{col_widths[i]}}" for i, c in enumerate(r)]
            lines.append(" | ".join(formatted_cells))
            if idx == 0 and len(norm_rows) > 1:
                lines.append("-+-".join("-" * col_widths[i] for i in range(max_cols)))

        return "\n".join(lines)
