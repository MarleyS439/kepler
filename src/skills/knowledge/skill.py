"""
Skill de Base de Conhecimento Local e RAG via BM25 (Zero VRAM / 100% Offline).

Indexa documentos locais (.txt, .md, .pdf, scripts de código, notas de aula)
em chunks de texto usando algoritmo BM25 puro em Python. Permite pesquisa
semântica rápida, sem sobrecarga de modelos pesados de embeddings ou uso de GPU.
"""

import json
import math
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List
from skills.base import Skill
from skills.guardrails import is_private_path
from config.paths import KNOWLEDGE_FILE

# A pasta do próprio assistente não é documento do usuário
PROJECT_DIR: Path = Path(__file__).resolve().parents[3]


def normalize_text(text: str) -> str:
    """
    Remove acentos, caracteres diacríticos e converte texto para minúsculas.

    Args:
        text: Texto de entrada.

    Returns:
        str: Texto normalizado em formato plano.
    """
    text = text.lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text


def tokenize(text: str) -> List[str]:
    """
    Segmenta o texto em palavras e bigramas compostos para correspondência de busca.

    Args:
        text: Texto bruto.

    Returns:
        List[str]: Lista de tokens individuais e bigramas.
    """
    clean = normalize_text(text)
    words = re.findall(r"\b\w{2,}\b", clean)
    bigrams = [f"{words[i]}_{words[i+1]}" for i in range(len(words) - 1)]
    return words + bigrams


class BM25Index:
    """
    Motor de indexação invertida BM25 leve para RAG em memória.
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        """
        Inicializa os hiperparâmetros de relevância do BM25.

        Args:
            k1: Parâmetro de saturação de frequência do termo.
            b: Parâmetro de penalização por comprimento do documento.
        """
        self.k1 = k1
        self.b = b
        self.corpus_size = 0
        self.avg_doc_len = 0.0
        self.doc_lens: List[int] = []
        self.doc_frequencies: Dict[str, int] = {}
        self.inverted_index: Dict[str, List[tuple]] = {}
        self.documents: List[Dict[str, Any]] = []

    def build(self, documents: List[Dict[str, Any]]) -> None:
        """
        Constrói o índice invertido a partir da lista de chunks de documentos.

        Args:
            documents: Lista de dicionários contendo metadados e 'text'.
        """
        self.documents = documents
        self.corpus_size = len(documents)
        self.doc_lens = []
        self.doc_frequencies = {}
        self.inverted_index = {}

        if self.corpus_size == 0:
            self.avg_doc_len = 0.0
            return

        total_len = 0
        for doc_id, doc in enumerate(documents):
            tokens = tokenize(doc.get("text", ""))
            doc_len = len(tokens)
            self.doc_lens.append(doc_len)
            total_len += doc_len

            term_counts: Dict[str, int] = {}
            for t in tokens:
                term_counts[t] = term_counts.get(t, 0) + 1

            for term, count in term_counts.items():
                if term not in self.inverted_index:
                    self.inverted_index[term] = []
                self.inverted_index[term].append((doc_id, count))
                self.doc_frequencies[term] = self.doc_frequencies.get(term, 0) + 1

        self.avg_doc_len = total_len / self.corpus_size if self.corpus_size > 0 else 0.0

    def query(self, query_text: str, top_k: int = 4) -> List[Dict[str, Any]]:
        """
        Calcula o ranking de relevância dos chunks para a consulta do usuário.

        Args:
            query_text: Pergunta ou termo de pesquisa.
            top_k: Número máximo de trechos mais relevantes a retornar.

        Returns:
            List[Dict[str, Any]]: Documentos com score BM25 ordenados decrescentemente.
        """
        if self.corpus_size == 0:
            return []

        query_tokens = tokenize(query_text)
        if not query_tokens:
            return []

        scores: Dict[int, float] = {}

        for term in set(query_tokens):
            if term not in self.inverted_index:
                continue

            df = self.doc_frequencies.get(term, 0)
            # Cálculo de IDF (Inverted Document Frequency) com suavização
            idf = math.log(1.0 + (self.corpus_size - df + 0.5) / (df + 0.5))

            for doc_id, tf in self.inverted_index[term]:
                doc_len = self.doc_lens[doc_id]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (doc_len / (self.avg_doc_len or 1.0)))
                term_score = idf * ((tf * (self.k1 + 1.0)) / denom)
                scores[doc_id] = scores.get(doc_id, 0.0) + term_score

        if not scores:
            return []

        ranked_doc_ids = sorted(scores.keys(), key=lambda did: scores[did], reverse=True)[:top_k]

        results = []
        for did in ranked_doc_ids:
            doc_data = dict(self.documents[did])
            doc_data["score"] = round(scores[did], 3)
            results.append(doc_data)

        return results


class KnowledgeSkill(Skill):
    """
    Controlador de Base de Conhecimento RAG Local sem consumo de VRAM.
    """

    DB_FILE: Path = KNOWLEDGE_FILE

    # Guardrails de Proteção de Memória e Escopo
    MAX_INDEX_FILES: int = 150
    MAX_CHUNKS: int = 2500
    MAX_FILE_BYTES: int = 25 * 1024 * 1024  # 25 MB por arquivo (suporta apostilas e PDFs de aulas)
    MAX_DIR_DEPTH: int = 5
    CHUNK_SIZE: int = 700
    CHUNK_OVERLAP: int = 100

    BLOCKED_ROOT_DIRS: set = {
        "/", "/etc", "/var", "/usr", "/sys", "/proc", "/dev", "/boot",
        str(Path.home().resolve()),  # Impede varrer o $HOME inteiro acidentalmente
    }

    def __init__(self) -> None:
        """Inicializa a skill e carrega os chunks persistidos no disco."""
        self.index = BM25Index()
        self._load_and_rebuild()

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

        chunks = self._load_data().get("chunks", [])
        existing_sources = set(self._load_data().get("sources", []))

        chunks = [c for c in chunks if not c.get("file", "").startswith(str(p))]

        new_chunks_count = 0
        indexed_files_count = 0
        summaries = []

        for fp in found_files:
            text = self._extract_text(fp)
            if not text or len(text.strip()) < 30:
                continue

            file_chunks = self._chunk_text(text, str(fp))
            if len(chunks) + len(file_chunks) > self.MAX_CHUNKS:
                break

            chunks.extend(file_chunks)
            new_chunks_count += len(file_chunks)
            indexed_files_count += 1

            if len(summaries) < 6:
                first_lines = [l.strip() for l in text.splitlines() if l.strip() and len(l.strip()) > 3][:3]
                sample = " | ".join(first_lines)
                if len(sample) > 180:
                    sample = sample[:180] + "..."
                summaries.append(f"  • {fp.name}: {sample}")

        existing_sources.add(str(p))

        self._save_data({"sources": sorted(list(existing_sources)), "chunks": chunks})
        self.index.build(chunks)

        files_summary_text = "\n".join(summaries) if summaries else "Nenhum detalhe extraível."

        return (
            f"✅ Estudo concluído com sucesso para '{p.name}'!\n"
            f"• Arquivos indexados ({indexed_files_count} arquivo(s)):\n{files_summary_text}\n"
            f"• Trechos de conhecimento gerados: {new_chunks_count} fragmentos\n"
            f"• Total acumulado na base: {len(chunks)} trechos de {len(existing_sources)} pasta(s).\n"
            f"Agora você pode fazer perguntas específicas sobre esses documentos!"
        )

    def _query_knowledge(self, question: str, top_k: int = 4) -> str:
        """Consulta os trechos mais relevantes indexados na base."""
        if not self.index.documents:
            return (
                "A base de conhecimento local ainda está vazia. "
                "Peça para estudar uma pasta de arquivos primeiro (ex: 'Estude a pasta ~/estudos')."
            )

        results = self.index.query(question, top_k=top_k)
        if not results:
            return f"Não foram encontrados trechos relevantes nos documentos estudados para: '{question}'."

        formatted = [f"Resultados dos documentos estudados para '{question}':\n"]
        for idx, r in enumerate(results, 1):
            fname = Path(r.get("file", "")).name
            snippet = r.get("text", "").replace("\n", " ")
            if len(snippet) > 350:
                snippet = snippet[:350] + "..."
            formatted.append(f"[{idx}] Arquivo: {fname} (relevância: {r.get('score', 0)})\n   \"{snippet}\"")

        return "\n\n".join(formatted)

    def _list_sources(self) -> str:
        """Lista as pastas e arquivos presentes na base de conhecimento."""
        data = self._load_data()
        sources = data.get("sources", [])
        total_chunks = len(data.get("chunks", []))
        if not sources:
            return "A base de conhecimento local está vazia no momento."
        lines = [f"Base de Conhecimento Local ({total_chunks} fragmentos indexados):"]
        for s in sources:
            lines.append(f" • {s}")
        return "\n".join(lines)

    def _clear_knowledge(self) -> str:
        """Limpa todo o índice e arquivos da base de conhecimento."""
        if self.DB_FILE.exists():
            self.DB_FILE.unlink()
        self.index = BM25Index()
        return "A base de conhecimento local foi totalmente limpa."

    def _extract_text(self, fp: Path) -> str:
        """Extrai texto puro de arquivos suportados."""
        ext = fp.suffix.lower()
        if ext == ".pdf":
            try:
                from skills.document.skill import DocumentSkill
                res = DocumentSkill().execute(action="read_pdf", path=str(fp), max_pages=15)
                return res if not res.startswith("Erro") else ""
            except Exception:
                return ""
        try:
            return fp.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""

    def _chunk_text(self, text: str, file_path: str) -> List[Dict[str, Any]]:
        """Divide o texto em janelas deslizantes (chunks)."""
        words = text.split()
        chunks = []
        step = max(50, self.CHUNK_SIZE - self.CHUNK_OVERLAP)

        for i in range(0, len(words), step):
            chunk_words = words[i : i + self.CHUNK_SIZE]
            if len(chunk_words) < 25:
                continue
            chunk_str = " ".join(chunk_words)
            chunks.append({
                "file": file_path,
                "chunk_idx": len(chunks),
                "text": chunk_str,
            })
            if len(chunks) >= 200:
                break

        return chunks

    def _load_data(self) -> Dict[str, Any]:
        """Lê os chunks armazenados em JSON."""
        if not self.DB_FILE.exists():
            return {"sources": [], "chunks": []}
        try:
            with open(self.DB_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"sources": [], "chunks": []}

    def _save_data(self, data: Dict[str, Any]) -> None:
        """Grava dados no disco de forma segura."""
        try:
            with open(self.DB_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception:
            pass

    def _load_and_rebuild(self) -> None:
        """Reconstrói o índice invertido em memória ao inicializar."""
        data = self._load_data()
        chunks = data.get("chunks", [])
        if chunks:
            self.index.build(chunks)
