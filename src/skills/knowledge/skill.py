"""
Skill de Base de Conhecimento Local (RAG offline, sem GPU e sem modelo de embeddings).

Estuda pastas de arquivos (.txt, .md, .pdf, código, notas de aula): divide o texto em trechos que se sobrepõem e
os guarda na memória pesquisável do Kepler (memory/recall.py, SQLite FTS5 com BM25). O índice fica em disco e
cresce sem ser refeito, e os trechos relevantes também acompanham as perguntas sozinhos, sem chamar a skill.
"""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, List, Tuple

from skills.base import Skill
from skills.guardrails import is_private_path
from config.paths import KNOWLEDGE_FILE
from memory.recall import STUDY, recall

# A pasta do próprio assistente não é documento do usuário
PROJECT_DIR: Path = Path(__file__).resolve().parents[3]


class KnowledgeSkill(Skill):
    """
    Controlador de Base de Conhecimento RAG Local sem consumo de VRAM.
    """

    # Base antiga, em JSON: migrada para a memória pesquisável na primeira vez
    LEGACY_FILE: Path = KNOWLEDGE_FILE

    # Guardrails de Proteção de Memória e Escopo
    MAX_INDEX_FILES: int = 300
    MAX_FILE_BYTES: int = 25 * 1024 * 1024  # 25 MB por arquivo (suporta apostilas e PDFs de aulas)
    MAX_DIR_DEPTH: int = 5
    MAX_PDF_PAGES: int = 400
    # Quanto de cada trecho a consulta mostra ao modelo
    SNIPPET_CHARS: int = 1100

    BLOCKED_ROOT_DIRS: set = {
        "/", "/etc", "/var", "/usr", "/sys", "/proc", "/dev", "/boot",
        str(Path.home().resolve()),  # Impede varrer o $HOME inteiro acidentalmente
    }

    def __init__(self) -> None:
        """Inicializa a skill; uma base antiga em JSON vai para a memória pesquisável."""
        try:
            recall.migrate_knowledge(self.LEGACY_FILE)
        except Exception:
            pass

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'knowledge'
        """
        return "knowledge"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional de estudo e consulta documental local.
        """
        return (
            "Base de conhecimento local (RAG). "
            "Use action='study' com 'path' para estudar e indexar uma pasta de arquivos de estudo locais (.txt, .md, .pdf, código, etc.). "
            "Use action='query' com 'question' para responder dúvidas com base nos documentos estudados."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('study', 'query', 'list', 'clear'), path, question e top_k.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["study", "query", "list", "clear"],
                    "description": "Ação: 'study' (estuda e indexa um diretório), 'query' (pesquisa trechos nos documentos estudados), 'list' (lista os diretórios/arquivos estudados), ou 'clear' (limpa a base de conhecimento).",
                },
                "path": {
                    "type": "string",
                    "description": "Caminho do diretório a ser estudado (quando action='study'). Suporta ~.",
                },
                "question": {
                    "type": "string",
                    "description": "Pergunta ou termo de pesquisa na base de conhecimento (quando action='query').",
                },
                "top_k": {
                    "type": "integer",
                    "description": "Quantidade de trechos relevantes a retornar (padrão: 4).",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa comandos de estudo, consulta ou limpeza da base de conhecimento.

        Args:
            **kwargs: Dicionário contendo os argumentos validados da skill.

        Returns:
            str: Trechos encontrados ou mensagem descritiva da operação.
        """
        action = kwargs.get("action", "query")

        if action == "study":
            raw_path = kwargs.get("path")
            if not raw_path:
                return "Erro: Forneça o caminho da pasta para estudar (ex: '~/Documentos/estudos')."
            return self._study_directory(raw_path)

        elif action == "query":
            q = kwargs.get("question") or kwargs.get("query") or ""
            if not q:
                return "Erro: Forneça a pergunta ou termo para consultar nos arquivos estudados."
            top_k = int(kwargs.get("top_k") or 4)
            return self._query_knowledge(q, top_k=top_k)

        elif action == "list":
            return self._list_sources()

        elif action == "clear":
            return self._clear_knowledge()

        return f"Ação de conhecimento '{action}' não reconhecida. Use 'study', 'query', 'list' ou 'clear'."

    def _study_directory(self, raw_path: str) -> str:
        """Indexa recursivamente arquivos de texto e PDF de um diretório seguro."""
        p = Path(raw_path).expanduser().resolve()
        if not p.exists():
            return f"Erro: O caminho informado não existe: {p}"
        if not p.is_dir():
            return f"Erro: O caminho {p} não é uma pasta/diretório."

        if is_private_path(p):
            return f"🛡️ Bloqueio de Segurança: '{p}' é uma pasta oculta ou sensível e não pode ser indexada."

        if str(p) in self.BLOCKED_ROOT_DIRS:
            return (
                f"🛡️ Bloqueio de Segurança: A pasta raiz '{p}' é abrangente demais. "
                "Especifique uma subpasta específica (ex: '~/estudos', '~/Downloads/apostila')."
            )

        supported_exts = {
            ".txt", ".md", ".pdf", ".py", ".java", ".c", ".cpp", ".h",
            ".html", ".css", ".js", ".ts", ".json", ".csv", ".rst",
        }

        found_files: List[Path] = []
        if p.is_file():
            if p.suffix.lower() in supported_exts and p.stat().st_size <= self.MAX_FILE_BYTES:
                found_files.append(p)
        else:
            for root, dirs, files in os.walk(p):
                rel_depth = len(Path(root).relative_to(p).parts)
                if rel_depth > self.MAX_DIR_DEPTH:
                    dirs[:] = []
                    continue
                # Ignora diretórios de dependências, builds e projetos de código-fonte
                dirs[:] = [
                    d for d in dirs
                    if not d.startswith(".")
                    and d not in {
                        "node_modules", "target", "build", "dist", ".git", ".venv",
                        "__pycache__",
                    }
                    and (Path(root) / d).resolve() != PROJECT_DIR
                ]
                # Ordena arquivos priorizando PDFs e documentos primeiro
                doc_files = [f for f in files if Path(f).suffix.lower() in {".pdf", ".md", ".txt", ".csv"}]
                other_files = [f for f in files if f not in doc_files]
                for file in doc_files + other_files:
                    if file.startswith("."):
                        continue
                    fp = Path(root) / file
                    if fp.suffix.lower() in supported_exts:
                        try:
                            if fp.stat().st_size <= self.MAX_FILE_BYTES:
                                found_files.append(fp)
                        except Exception:
                            pass
                    if len(found_files) >= self.MAX_INDEX_FILES:
                        break
                if len(found_files) >= self.MAX_INDEX_FILES:
                    break

        if not found_files:
            return f"Nenhum arquivo de texto ou documento suportado foi encontrado em '{p}'."

        recall.drop_source_prefix(STUDY, str(p))

        new_chunks_count = 0
        indexed_files_count = 0
        partial: List[str] = []
        summaries = []

        for fp in found_files:
            text, pages_cut = self._extract_text(fp)
            if not text or len(text.strip()) < 30:
                continue

            count, cut = recall.index_document(str(fp), text, STUDY)
            if not count:
                continue
            new_chunks_count += count
            indexed_files_count += 1
            if cut or pages_cut:
                partial.append(fp.name)

            if len(summaries) < 6:
                first_lines = [l.strip() for l in text.splitlines() if l.strip() and len(l.strip()) > 3][:3]
                sample = " | ".join(first_lines)
                if len(sample) > 180:
                    sample = sample[:180] + "..."
                summaries.append(f"  • {fp.name}: {sample}")

        recall.add_studied(str(p))
        files_summary_text = "\n".join(summaries) if summaries else "Nenhum detalhe extraível."
        warning = (
            f"• Grandes demais para entrar inteiros (só o começo foi estudado): {', '.join(partial[:5])}"
            + (f" e mais {len(partial) - 5}" if len(partial) > 5 else "") + "\n"
        ) if partial else ""
        limit = (
            f"• Parei em {self.MAX_INDEX_FILES} arquivos; estude as subpastas restantes separadamente.\n"
            if len(found_files) >= self.MAX_INDEX_FILES else ""
        )

        return (
            f"✅ Estudo concluído com sucesso para '{p.name}'!\n"
            f"• Arquivos indexados ({indexed_files_count} arquivo(s)):\n{files_summary_text}\n"
            f"• Trechos de conhecimento gerados: {new_chunks_count} fragmentos\n"
            f"{warning}{limit}"
            f"• Total acumulado na base: {recall.count(STUDY)} trechos de {len(recall.studied())} pasta(s).\n"
            f"Agora você pode fazer perguntas específicas sobre esses documentos!"
        )

    def _query_knowledge(self, question: str, top_k: int = 4) -> str:
        """Consulta os trechos mais relevantes indexados na base."""
        if not recall.count(STUDY):
            return (
                "A base de conhecimento local ainda está vazia. "
                "Peça para estudar uma pasta de arquivos primeiro (ex: 'Estude a pasta ~/estudos')."
            )

        results = recall.search(question, kinds=(STUDY,), limit=max(1, min(top_k, 8)), strict=False)
        if not results:
            return f"Não foram encontrados trechos relevantes nos documentos estudados para: '{question}'."

        formatted = [f"Resultados dos documentos estudados para '{question}':\n"]
        for idx, hit in enumerate(results, 1):
            snippet = " ".join(hit.text.split())
            if len(snippet) > self.SNIPPET_CHARS:
                snippet = snippet[:self.SNIPPET_CHARS].rsplit(" ", 1)[0] + "..."
            formatted.append(f"[{idx}] Arquivo: {Path(hit.source).name}\n   \"{snippet}\"")

        return "\n\n".join(formatted)

    def _list_sources(self) -> str:
        """Lista as pastas e arquivos presentes na base de conhecimento."""
        sources = recall.studied()
        if not sources:
            return "A base de conhecimento local está vazia no momento."
        lines = [f"Base de Conhecimento Local ({recall.count(STUDY)} fragmentos indexados):"]
        for source in sources:
            lines.append(f" • {source}")
        return "\n".join(lines)

    def _clear_knowledge(self) -> str:
        """Limpa todo o índice e arquivos da base de conhecimento."""
        recall.clear((STUDY,))
        return "A base de conhecimento local foi totalmente limpa."

    def _extract_text(self, fp: Path) -> Tuple[str, bool]:
        """Texto puro de um arquivo suportado e se ele foi cortado (PDF com páginas demais)."""
        if fp.suffix.lower() == ".pdf":
            return self._pdf_text(fp)
        try:
            return fp.read_text(encoding="utf-8", errors="ignore"), False
        except Exception:
            return "", False

    def _pdf_text(self, fp: Path) -> Tuple[str, bool]:
        """Lê o PDF direto, sem passar pela skill de documentos: estudar uma pasta não troca o documento aberto."""
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(fp))
            total = len(reader.pages)
            pages = [(reader.pages[i].extract_text() or "").strip() for i in range(min(total, self.MAX_PDF_PAGES))]
            return "\n\n".join(page for page in pages if page), total > self.MAX_PDF_PAGES
        except Exception:
            pass
        if shutil.which("pdftotext"):
            try:
                res = subprocess.run(["pdftotext", "-l", str(self.MAX_PDF_PAGES), str(fp), "-"],
                                     capture_output=True, text=True, timeout=60)
                if res.returncode == 0:
                    return res.stdout, False
            except Exception:
                pass
        return "", False
