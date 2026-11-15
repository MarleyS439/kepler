import json
import math
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional
from skills.base import Skill


def normalize_text(text: str) -> str:
    """Remove acentos e pontuações e converte para minúsculas."""
    text = text.lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text


def tokenize(text: str) -> List[str]:
    """Tokeniza texto em palavras e bigramas para melhor correspondência."""
    clean = normalize_text(text)
    words = re.findall(r"\b\w{2,}\b", clean)
    # Adiciona bigramas para capturar termos compostos
    bigrams = [f"{words[i]}_{words[i+1]}" for i in range(len(words) - 1)]
    return words + bigrams


class BM25Index:
    """Implementação leve e rápida de BM25 para RAG local sem dependências externas pesadas."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus_size = 0
        self.avg_doc_len = 0.0
        self.doc_lens = []
        self.doc_frequencies = {}
        self.inverted_index = {}
        self.documents = []  # Lista de dicts {file, chunk_idx, text}

    def build(self, documents: List[Dict[str, Any]]):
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

            term_counts = {}
            for t in tokens:
                term_counts[t] = term_counts.get(t, 0) + 1

            for term, count in term_counts.items():
                if term not in self.inverted_index:
                    self.inverted_index[term] = []
                self.inverted_index[term].append((doc_id, count))
                self.doc_frequencies[term] = self.doc_frequencies.get(term, 0) + 1

        self.avg_doc_len = total_len / self.corpus_size if self.corpus_size > 0 else 0.0

    def query(self, query_str: str, top_k: int = 4) -> List[Dict[str, Any]]:
        if self.corpus_size == 0:
            return []

        q_tokens = tokenize(query_str)
        if not q_tokens:
            return []

        scores = {}
        for term in q_tokens:
            if term not in self.inverted_index:
                continue

            df = self.doc_frequencies[term]
            # IDF clássico do BM25
            idf = math.log((self.corpus_size - df + 0.5) / (df + 0.5) + 1.0)

            for doc_id, freq in self.inverted_index[term]:
                doc_len = self.doc_lens[doc_id]
                numerator = freq * (self.k1 + 1.0)
                denominator = freq + self.k1 * (1.0 - self.b + self.b * (doc_len / (self.avg_doc_len or 1.0)))
                term_score = idf * (numerator / denominator)
                scores[doc_id] = scores.get(doc_id, 0.0) + term_score

        if not scores:
            return []

        sorted_docs = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        results = []
        for doc_id, score in sorted_docs:
            doc = self.documents[doc_id].copy()
            doc["score"] = round(score, 3)
            results.append(doc)
        return results


class KnowledgeSkill(Skill):
    STORAGE_FILE = Path.home() / ".voice_assistant_knowledge.json"
    SUPPORTED_EXTS = {
        ".txt", ".md", ".markdown", ".pdf", ".py", ".java", ".c", ".cpp",
        ".h", ".hpp", ".js", ".ts", ".html", ".css", ".json", ".csv",
        ".rst", ".sh", ".bash", ".zsh", ".tex", ".env", ".yaml", ".yml"
    }

    # Guardrails de Memória e Segurança
    MAX_FILE_SIZE = 2 * 1024 * 1024       # 2 MB por arquivo individual
    MAX_FILES_PER_STUDY = 150              # Limite de arquivos por sessão de estudo
    MAX_TOTAL_CHUNKS = 2500                # Limite máximo de trechos em memória (~2 MB de RAM)
    MAX_WALK_DEPTH = 5                     # Profundidade máxima de pastas
    FORBIDDEN_ROOTS = {
        "/", "/etc", "/usr", "/boot", "/bin", "/sbin", "/lib", "/lib64",
        "/var", "/sys", "/proc", "/dev", "/opt", "/run", "/tmp"
    }
    IGNORED_DIRS = {
        ".git", ".venv", "venv", "node_modules", "__pycache__", ".cache",
        ".local", "build", "dist", "target", ".idea", ".vscode"
    }

    def __init__(self):
        self.index = BM25Index()
        self.sources = {}
        self._load_from_disk()

    @property
    def name(self) -> str:
        return "knowledge"

    @property
    def description(self) -> str:
        return (
            "Base de conhecimento local (RAG): estuda e indexa diretórios de arquivos (.txt, .md, .pdf, código, etc.) "
            "e busca trechos relevantes nos documentos estudados para responder perguntas com precisão."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["study", "query", "list", "clear"],
                    "description": (
                        "Ação: 'study' (estuda e indexa um diretório), "
                        "'query' (pesquisa trechos nos documentos estudados), "
                        "'list' (lista os diretórios/arquivos estudados), "
                        "ou 'clear' (limpa a base de conhecimento)."
                    ),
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

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "")

        if action == "study":
            raw_path = kwargs.get("path")
            if not raw_path:
                return "Erro: Nenhum diretório fornecido para estudo. Forneça o parâmetro 'path'."
            return self._study_directory(raw_path)

        elif action == "query":
            question = kwargs.get("question") or kwargs.get("query")
            if not question:
                return "Erro: Nenhuma pergunta ou termo fornecido. Forneça o parâmetro 'question'."
            top_k = int(kwargs.get("top_k") or 4)
            return self._query_knowledge(question, top_k=top_k)

        elif action == "list":
            return self._list_sources()

        elif action == "clear":
            return self._clear_knowledge()

        return f"Ação '{action}' não reconhecida na skill de conhecimento. Use 'study', 'query', 'list' ou 'clear'."

    def _study_directory(self, raw_path: str) -> str:
        import psutil

        # 1. Guardrail de Memória RAM disponível do sistema
        avail_ram_mb = psutil.virtual_memory().available // (1024 * 1024)
        if avail_ram_mb < 350:
            return f"🛡️ Bloqueio de Memória: O sistema possui apenas {avail_ram_mb} MB de RAM livre. Operação de estudo cancelada para evitar OOM."

        p = Path(raw_path).expanduser().resolve()
        if not p.exists():
            return f"Erro: O diretório {raw_path} não foi encontrado."
        if not p.is_dir():
            return f"Erro: {raw_path} é um arquivo, não um diretório. Indique a pasta onde estão os arquivos de estudo."

        # 2. Guardrail de Diretórios Críticos / Raiz
        if str(p) in self.FORBIDDEN_ROOTS or p == Path.home():
            return (
                f"🛡️ Bloqueio de Segurança: Não é permitido estudar diretórios de sistema ou a raiz completa do usuário ({p}). "
                f"Por favor, indique uma pasta específica de estudos (ex: '~/Downloads/estudos')."
            )

        found_files = []
        for root, dirs, files in os.walk(p, followlinks=False):
            # Filtra pastas indesejadas e evita descer em loops
            dirs[:] = [d for d in dirs if d not in self.IGNORED_DIRS and not d.startswith(".")]

            # Verifica limite de profundidade
            rel_depth = len(Path(root).relative_to(p).parts)
            if rel_depth >= self.MAX_WALK_DEPTH:
                dirs.clear()
                continue

            for file in files:
                if len(found_files) >= self.MAX_FILES_PER_STUDY:
                    break
                fpath = Path(root) / file
                if fpath.suffix.lower() in self.SUPPORTED_EXTS and not file.startswith("."):
                    # Checagem de tamanho de arquivo individual
                    try:
                        if fpath.stat().st_size <= self.MAX_FILE_SIZE:
                            found_files.append(fpath)
                    except OSError:
                        pass

            if len(found_files) >= self.MAX_FILES_PER_STUDY:
                break

        if not found_files:
            return f"Nenhum documento válido ou dentro do limite seguro (até 2MB) foi encontrado em {p.name}."

        new_chunks = []
        indexed_files = []
        limit_reached = False

        for fpath in found_files:
            if len(new_chunks) >= self.MAX_TOTAL_CHUNKS:
                limit_reached = True
                break

            try:
                text = self._extract_text(fpath)
                if not text or len(text.strip()) < 10:
                    continue

                chunks = self._chunk_text(text, chunk_size=700, overlap=120)
                rel_path = str(fpath.relative_to(p)) if fpath.is_relative_to(p) else fpath.name

                for idx, ch in enumerate(chunks):
                    if len(new_chunks) >= self.MAX_TOTAL_CHUNKS:
                        limit_reached = True
                        break
                    new_chunks.append({
                        "file": str(fpath),
                        "rel_file": rel_path,
                        "chunk_idx": idx,
                        "text": ch,
                    })

                indexed_files.append(rel_path)
            except Exception as e:
                print(f"[Aviso] Erro ao ler {fpath.name}: {e}")

        if not new_chunks:
            return f"Não foi possível extrair conteúdo textual dos arquivos encontrados em {p.name}."

        # Adiciona ou atualiza os chunks da pasta nas fontes conhecidas
        key = str(p)
        self.sources[key] = {
            "path": str(p),
            "files_count": len(indexed_files),
            "chunks_count": len(new_chunks),
            "files": indexed_files[:15],
            "chunks": new_chunks,
        }

        # Reconstrói o índice BM25 global com todos os chunks de todas as fontes
        all_chunks = []
        for src in self.sources.values():
            all_chunks.extend(src.get("chunks", []))
            if len(all_chunks) >= self.MAX_TOTAL_CHUNKS:
                all_chunks = all_chunks[:self.MAX_TOTAL_CHUNKS]
                break

        self.index.build(all_chunks)
        self._save_to_disk()

        aviso_limite = f"\n⚠️ [Proteção de Memória]: Limite máximo seguro atingido ({len(new_chunks)} trechos)." if limit_reached else ""

        return (
            f"✅ Diretório estudado com sucesso: '{p.name}' ({p})\n"
            f"- Arquivos indexados: {len(indexed_files)}\n"
            f"- Trechos de conhecimento gerados: {len(new_chunks)}\n"
            f"- Amostra de arquivos estudados: {', '.join(indexed_files[:8])}{aviso_limite}\n"
            f"Agora você pode fazer perguntas sobre os temas desses documentos!"
        )

    def _query_knowledge(self, question: str, top_k: int = 4) -> str:
        if not self.sources or self.index.corpus_size == 0:
            return (
                "A base de conhecimento está vazia no momento. "
                "Peça para o assistente estudar uma pasta primeiro (ex: 'estude a pasta ~/Downloads/estudos')."
            )

        matches = self.index.query(question, top_k=top_k)
        if not matches:
            return f"Não foram encontradas passagens relevantes na base de conhecimento sobre: '{question}'."

        formatted = [f"Informações encontradas na base de conhecimento para '{question}':\n"]
        for idx, m in enumerate(matches, 1):
            formatted.append(f"--- Trecho {idx} (Arquivo: {m.get('rel_file', m.get('file'))}, Relevância: {m.get('score')}) ---")
            formatted.append(m.get("text", "").strip())
            formatted.append("")

        return "\n".join(formatted)

    def _list_sources(self) -> str:
        if not self.sources:
            return "Nenhum diretório foi estudado ainda. A base de conhecimento está vazia."

        lines = ["📚 Diretórios e fontes estudadas na Base de Conhecimento:"]
        for path_str, data in self.sources.items():
            lines.append(f"\n• Pasta: {path_str}")
            lines.append(f"  - Total de arquivos: {data.get('files_count', 0)}")
            lines.append(f"  - Total de trechos: {data.get('chunks_count', 0)}")
            files_sample = data.get("files", [])
            if files_sample:
                lines.append(f"  - Arquivos: {', '.join(files_sample[:10])}")

        return "\n".join(lines)

    def _clear_knowledge(self) -> str:
        self.sources = {}
        self.index.build([])
        if self.STORAGE_FILE.exists():
            try:
                self.STORAGE_FILE.unlink()
            except Exception:
                pass
        return "Base de conhecimento local limpa com sucesso."

    def _extract_text(self, fpath: Path) -> str:
        suffix = fpath.suffix.lower()
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
                reader = PdfReader(str(fpath))
                pages_text = []
                for p in reader.pages[:20]:  # até 20 páginas por PDF de estudo
                    t = p.extract_text() or ""
                    if t.strip():
                        pages_text.append(t.strip())
                return "\n\n".join(pages_text)
            except Exception:
                # fallback pdftotext
                import shutil
                import subprocess
                pdftotext = shutil.which("pdftotext")
                if pdftotext:
                    res = subprocess.run([pdftotext, str(fpath), "-"], capture_output=True, text=True, timeout=8)
                    return res.stdout
                return ""

        # Arquivos de texto e código
        try:
            return fpath.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""

    def _chunk_text(self, text: str, chunk_size: int = 700, overlap: int = 120) -> List[str]:
        # Divide preferencialmente por quebras de linha duplas / parágrafos
        paragraphs = text.split("\n\n")
        chunks = []
        current = ""

        for p in paragraphs:
            p = p.strip()
            if not p:
                continue

            if len(current) + len(p) + 2 <= chunk_size:
                current = f"{current}\n\n{p}".strip() if current else p
            else:
                if current:
                    chunks.append(current)
                # Se o parágrafo em si for maior que chunk_size, fatia ele
                if len(p) > chunk_size:
                    start = 0
                    while start < len(p):
                        end = start + chunk_size
                        chunks.append(p[start:end])
                        start += chunk_size - overlap
                    current = ""
                else:
                    current = p

        if current:
            chunks.append(current)

        return chunks

    def _save_to_disk(self):
        try:
            data = {
                "sources": self.sources
            }
            self.STORAGE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            print(f"[Aviso] Falha ao persistir base de conhecimento: {e}")

    def _load_from_disk(self):
        if not self.STORAGE_FILE.exists():
            return
        try:
            data = json.loads(self.STORAGE_FILE.read_text(encoding="utf-8"))
            self.sources = data.get("sources", {})
            all_chunks = []
            for src in self.sources.values():
                all_chunks.extend(src.get("chunks", []))
            self.index.build(all_chunks)
        except Exception as e:
            print(f"[Aviso] Falha ao carregar base de conhecimento do disco: {e}")
