import csv
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional
from skills.base import Skill


class DocumentSkill(Skill):
    @property
    def name(self) -> str:
        return "document"

    @property
    def description(self) -> str:
        return (
            "Manipula e lê documentos locais: lê e extrai texto de arquivos PDF (.pdf), "
            "e lê ou edita planilhas eletrônicas Excel (.xlsx, .xls, .csv)."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["read_pdf", "read_excel", "edit_excel"],
                    "description": (
                        "Ação a executar: 'read_pdf' (ler texto de PDF), "
                        "'read_excel' (ler planilha Excel/CSV) ou "
                        "'edit_excel' (adicionar linha ou alterar célula no Excel)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do arquivo (suporta ~). Ex: '~/Downloads/relatorio.pdf', '~/planilha.xlsx'.",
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

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "")
        raw_path = kwargs.get("path", "")
        if not raw_path:
            return "Erro: Nenhum caminho de arquivo fornecido."

        p = Path(raw_path).expanduser().resolve()

        if action == "read_pdf":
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

        return f"Erro: Ação de documento '{action}' não reconhecida. Use 'read_pdf', 'read_excel' ou 'edit_excel'."

    # -------------------------------------------------------------
    # PDF
    # -------------------------------------------------------------
    def _read_pdf(self, path: Path, page: Optional[int] = None, max_pages: int = 5) -> str:
        if not path.exists():
            return f"Erro: Arquivo PDF não encontrado: {path}"
        if not path.is_file():
            return f"Erro: O caminho {path} não é um arquivo."

        extracted_text = []
        total_pages = 0

        # Tentativa primária: pypdf
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            total_pages = len(reader.pages)

            if total_pages == 0:
                return f"O arquivo PDF '{path.name}' está vazio."

            if page is not None:
                p_idx = int(page) - 1
                if 0 <= p_idx < total_pages:
                    text = reader.pages[p_idx].extract_text() or ""
                    return f"Documento PDF: {path.name} (Página {page} de {total_pages})\n\n{text.strip() or '[Página sem texto extraível]'}"
                else:
                    return f"Página {page} inválida. O PDF '{path.name}' possui {total_pages} página(s)."

            limit = min(total_pages, max_pages)
            for i in range(limit):
                p_text = reader.pages[i].extract_text() or ""
                p_clean = p_text.strip()
                if p_clean:
                    extracted_text.append(f"--- Página {i+1} ---\n{p_clean}")

        except Exception as e:
            # Fallback para utilitário pdftotext do sistema Linux
            pdftotext = shutil.which("pdftotext")
            if pdftotext:
                try:
                    cmd = [pdftotext, "-f", "1", "-l", str(max_pages), str(path), "-"]
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                    if res.returncode == 0 and res.stdout.strip():
                        return f"Documento PDF: {path.name} (via pdftotext):\n\n{res.stdout[:3000]}"
                except Exception:
                    pass
            return f"Erro ao ler PDF '{path.name}': {e}"

        if not extracted_text:
            # Tenta pdftotext se pypdf não achou texto (ex: fontes especiais)
            pdftotext = shutil.which("pdftotext")
            if pdftotext:
                try:
                    cmd = [pdftotext, "-f", "1", "-l", str(max_pages), str(path), "-"]
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                    if res.returncode == 0 and res.stdout.strip():
                        return f"Documento PDF: {path.name} (via pdftotext):\n\n{res.stdout[:3000]}"
                except Exception:
                    pass
            return f"Não foi possível extrair texto legível de '{path.name}' (pode ser uma imagem digitalizada)."

        joined = "\n\n".join(extracted_text)
        if len(joined) > 3500:
            joined = joined[:3500] + "\n... [Texto truncado para limites de resposta]"

        header = f"Documento PDF: {path.name} (Total de páginas: {total_pages} | Lidas: {min(total_pages, max_pages)})\n\n"
        return header + joined

    # -------------------------------------------------------------
    # EXCEL: LEITURA
    # -------------------------------------------------------------
    def _read_excel(self, path: Path, sheet: Optional[str] = None, max_rows: int = 35) -> str:
        if not path.exists():
            return f"Erro: Arquivo não encontrado: {path}"

        suffix = path.suffix.lower()

        # CSV / TSV
        if suffix in [".csv", ".tsv"]:
            try:
                delimiter = "\t" if suffix == ".tsv" else ","
                with open(path, mode="r", encoding="utf-8", errors="replace") as f:
                    reader = csv.reader(f, delimiter=delimiter)
                    rows = []
                    for i, r in enumerate(reader):
                        if i >= max_rows:
                            break
                        rows.append(" | ".join(str(c).strip() for c in r))
                return f"Planilha CSV: {path.name} (Exibindo até {len(rows)} linhas):\n" + "\n".join(rows)
            except Exception as e:
                return f"Erro ao ler CSV '{path.name}': {e}"

        # XLSX / XLS
        try:
            import openpyxl

            wb = openpyxl.load_workbook(str(path), data_only=True)
            sheet_names = wb.sheetnames

            if sheet and sheet in sheet_names:
                ws = wb[sheet]
                sheet_used = sheet
            else:
                ws = wb.active
                sheet_used = ws.title

            rows = []
            for row in ws.iter_rows(values_only=True):
                # Pula linhas totalmente vazias
                if not any(row):
                    continue
                row_str = " | ".join("" if cell is None else str(cell) for cell in row)
                rows.append(row_str)
                if len(rows) >= max_rows:
                    break

            if not rows:
                return f"A planilha '{path.name}' (aba '{sheet_used}') está vazia."

            info = [
                f"Planilha Excel: {path.name}",
                f"Aba ativa: '{sheet_used}' (Abas disponíveis: {', '.join(sheet_names)})",
                f"Total de linhas exibidas: {len(rows)}\n",
            ]
            info.extend(rows)
            return "\n".join(info)

        except Exception as e:
            return f"Erro ao ler planilha Excel '{path.name}': {e}"

    # -------------------------------------------------------------
    # EXCEL: EDIÇÃO
    # -------------------------------------------------------------
    def _edit_excel(
        self,
        path: Path,
        sheet: Optional[str] = None,
        cell: Optional[str] = None,
        value: Optional[str] = None,
        row_data: Optional[str] = None,
    ) -> str:
        # Guardrail de Segurança: apenas pastas do usuário ou /tmp
        p_str = str(path.resolve())
        home_str = str(Path.home().resolve())
        if not (p_str.startswith(home_str) or p_str.startswith("/tmp")):
            return f"🛡️ Bloqueio de Segurança: Não é permitido criar ou editar planilhas fora da sua pasta de usuário ({path})."

        try:
            import openpyxl

            # Carrega ou cria novo arquivo
            is_new = not path.exists()
            if is_new:
                path.parent.mkdir(parents=True, exist_ok=True)
                wb = openpyxl.Workbook()
                ws = wb.active
                if sheet:
                    ws.title = sheet
            else:
                wb = openpyxl.load_workbook(str(path))
                if sheet:
                    if sheet in wb.sheetnames:
                        ws = wb[sheet]
                    else:
                        ws = wb.create_sheet(title=sheet)
                else:
                    ws = wb.active

            changes = []

            # 1. Modificar célula específica
            if cell:
                # Converte tipos básicos se aplicável
                parsed_val = self._parse_cell_value(value)
                ws[cell] = parsed_val
                changes.append(f"Célula {cell} definida para '{parsed_val}'")

            # 2. Adicionar nova linha
            if row_data:
                parsed_row = self._parse_row_data(row_data)
                ws.append(parsed_row)
                changes.append(f"Linha adicionada: {parsed_row}")

            if not changes:
                return "Aviso: Nenhuma alteração especificada (forneça 'cell' e 'value', ou 'row_data')."

            wb.save(str(path))
            action_desc = "criado e atualizado" if is_new else "atualizado"
            return (
                f"Sucesso: Arquivo Excel '{path.name}' {action_desc} na aba '{ws.title}'.\n"
                f"Alterações realizadas: {'; '.join(changes)}."
            )

        except Exception as e:
            return f"Erro ao editar planilha Excel '{path.name}': {e}"

    @staticmethod
    def _parse_cell_value(val: Any) -> Any:
        if val is None:
            return ""
        s = str(val).strip()
        # Tenta converter int
        try:
            if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
                return int(s)
        except ValueError:
            pass
        # Tenta converter float
        try:
            return float(s.replace(",", "."))
        except ValueError:
            pass
        # Booleano
        if s.lower() in ("true", "verdadeiro"):
            return True
        if s.lower() in ("false", "falso"):
            return False
        return s

    @staticmethod
    def _parse_row_data(raw: str) -> List[Any]:
        raw = raw.strip()
        # Tenta JSON array
        if raw.startswith("[") and raw.endswith("]"):
            try:
                arr = json.loads(raw)
                return [DocumentSkill._parse_cell_value(item) for item in arr]
            except Exception:
                pass

        # CSV split
        reader = csv.reader([raw])
        for row in reader:
            return [DocumentSkill._parse_cell_value(col) for col in row]
        return [raw]
