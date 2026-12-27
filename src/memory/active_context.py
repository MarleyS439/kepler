"""
Módulo de Gerenciamento de Contexto Ativo e Cache de Documentos e Mídias.

Armazena em memória de trabalho (RAM) e em cache temporário no disco (~/.voice_assistant_scratch)
o último documento ou conjunto de dados lidos pelo assistente (PDFs, planilhas, arquivos de texto, OCR).
Permite responder instantaneamente a perguntas de acompanhamento do usuário com consumo mínimo de tokens
e sem dispersão de atenção do LLM por chamadas desnecessárias de ferramentas.
"""

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from config.paths import SCRATCH_DIR, ACTIVE_DOC_FILE

# Arquivos de cache temporário local
CACHE_FILE = ACTIVE_DOC_FILE
CACHE_TEXT_FILE = SCRATCH_DIR / "active_document.txt"

# Quanto do documento acompanha cada pergunta (cerca de mil tokens) e quanto de um texto enviado pela entrada padrão
CONTEXT_CHARS = 3500
ATTACHED_CHARS = 7000


class ActiveDocumentManager:
    """
    Gerenciador singleton de documento ativo em sessão.
    Mantém dados estruturados em RAM e persiste em cache leve no disco.
    """

    # O texto veio junto com a pergunta (kp com '|'): ela é sobre ele, seja qual for a frase
    attached: bool = False

    # Palavras de parada para ignorar na verificação de match léxico
    STOP_WORDS: Set[str] = {
        "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
        "em", "no", "na", "nos", "nas", "por", "pelo", "pela", "pelos", "pelas",
        "para", "pra", "pro", "com", "sem", "sob", "sobre", "e", "ou", "mas", "que",
        "se", "como", "qual", "quais", "quem", "quando", "onde", "porque", "porquê",
        "ele", "ela", "eles", "elas", "esse", "essa", "esses", "essas", "este", "esta",
        "isto", "isso", "aquilo", "aquele", "aquela", "ali", "aqui", "lá", "tem", "há",
        "foi", "era", "são", "ser", "estar", "está", "estão", "me", "te", "lhe", "nos",
        "você", "voce", "seu", "sua", "seus", "suas", "meu", "minha", "meus", "minhas",
        "diga", "fale", "mostre", "conte", "explique", "analise", "resuma", "saber"
    }

    # Palavras que indicam explicitamente referência ao documento ou conversa recente
    DOC_REFERENCE_TERMS: Set[str] = {
        "documento", "doc", "pdf", "planilha", "excel", "csv", "arquivo", "texto",
        "relatorio", "relatório", "termo", "contrato", "acordo", "clausula", "cláusula",
        "pagina", "página", "paginas", "páginas", "assinatura", "assinaturas", "assinado",
        "beneficiario", "beneficiário", "aluno", "alunos", "ra", "matricula", "matrícula",
        "nele", "nela", "neles", "nelas", "ali em cima", 
        "leu", "lido", "consta", "diz ali", "está escrito", "esta escrito",
        "no que você leu", "no que voce leu", "que você abriu", "que voce abriu"
    }

    _REFERENCE_RE = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, DOC_REFERENCE_TERMS), key=len, reverse=True)) + r")\b")

    # Padrões que indicam intenção de disparar ferramenta externa (ação do sistema)
    ACTION_PATTERNS = [
        re.compile(r"\b(crie|criar|grave|gravar|salve|salvar|escreva|escrever|gere|gerar|programe|programar)\b.*\b(arquivo|pasta|código|script|doc|\.txt|\.py|\.java|\.sh)\b", re.IGNORECASE),
        re.compile(r"\b(abra|abrir|feche|fechar|inicie|iniciar|execute|executar)\b.*\b(app|programa|firefox|kate|terminal|konsole|navegador)\b", re.IGNORECASE),
        re.compile(r"\b(pesquis(e|ar|ando)|busc(ar|ando|que)|procur(e|ar|ando)|google|bing|duckduckgo|internet|web|online)\b", re.IGNORECASE),
        re.compile(r"\b(clima|tempo|previsão|temperatura|vai chover)\b", re.IGNORECASE),
        re.compile(r"\b(diagnostique|diagnóstico|memória ram|consumo de cpu|serviço|volume|docker|porta|portas|socket|sockets|print|screenshot)\b", re.IGNORECASE),
        re.compile(r"\b(leia|ler|analise|analisar|avalie|avaliar|veja|ver|verifique|verificar|abra|abrir|escaneie|escanear)\b.*(\~|\/|downloads|documentos|desktop|pasta|diretório|\.pdf|\.xlsx|\.csv|\.png|\.jpg)", re.IGNORECASE),
        re.compile(r"(\~|\/home|\/tmp|downloads\/|\.pdf\b|\.xlsx\b|\.csv\b|\.png\b|\.jpg\b)", re.IGNORECASE),
    ]

    def __init__(self) -> None:
        self._current_doc: Optional[Dict[str, Any]] = None
        self._load_from_cache()

    def _load_from_cache(self) -> None:
        """Tenta recuperar o documento ativo a partir do cache em disco — só dentro da mesma sessão.

        O TTL curto (5 min) evita que um arquivo aberto ontem apareça como documento ativo numa
        sessão nova. O cache continua útil para sobreviver a uma reinicialização acidental do
        processo durante a mesma conversa.
        """
        if not CACHE_FILE.exists():
            return
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            # Só carrega se o cache for de até 5 minutos atrás (mesma sessão)
            if time.time() - data.get("timestamp", 0) < 300:
                self._current_doc = data
        except Exception:
            self._current_doc = None

    def set_active_document(
        self,
        name: str,
        path: str,
        doc_type: str,
        full_text: str,
        pages: Optional[List[str]] = None,
        summary: str = "",
    ) -> None:
        """
        Registra e persiste o documento ativo no cache e na memória rápida.

        Args:
            name: Nome do arquivo (ex: 'TERMO DE COOPERAÇÃO INICIAL - GRUPO8.pdf').
            path: Caminho completo do arquivo.
            doc_type: 'pdf', 'excel', 'text', 'ocr'.
            full_text: Texto integral extraído.
            pages: Lista opcional de textos por página ou bloco.
            summary: Resumo opcional dos principais pontos.
        """
        # Extrai palavras-chave únicas do documento para match léxico instantâneo
        words = re.findall(r"\b[A-Za-zÀ-ÖØ-öø-ÿ0-9]{3,}\b", full_text.lower())
        keywords = list(set(w for w in words if w not in self.STOP_WORDS))

        fact_card = self._extract_fact_card(full_text)

        doc_data = {
            "name": name,
            "path": path,
            "type": doc_type,
            "full_text": full_text,
            "pages": pages or [],
            "summary": summary,
            "keywords": keywords[:1500],  # Limite seguro para cache JSON rápido
            "fact_card": fact_card,
            "timestamp": time.time(),
        }

        self._current_doc = doc_data
        if self.attached:
            return
        self._remember(path, doc_type, full_text)

        try:
            SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
            CACHE_FILE.write_text(json.dumps(doc_data, ensure_ascii=False, indent=2), encoding="utf-8")
            CACHE_TEXT_FILE.write_text(full_text, encoding="utf-8")
        except Exception:
            pass

    @staticmethod
    def _remember(path: str, doc_type: str, full_text: str) -> None:
        """
        Arquivos locais lidos entram na memória pesquisável (memory/recall.py), para perguntas de outro dia
        acharem o trecho sem reabrir o arquivo. Texto de tela (OCR) fica de fora: pode ser de qualquer página.
        Desligar o "guardar conversas" desliga isso também.
        """
        if not path or doc_type in ("ocr", "web") or not full_text.strip():
            return
        try:
            from config import config

            if config.KONSTELA_MODE:
                return
            from memory import conversations
            from memory.recall import recall

            if conversations.enabled():
                recall.index_document(path, full_text)
        except Exception:
            pass

    def attach(self, name: str, text: str) -> None:
        """Usa um texto como documento só nesta execução, sem gravar em disco nem trocar o documento aberto."""
        self.attached = True
        self.set_active_document(name, "", "text", text)

    def get_active_document(self) -> Optional[Dict[str, Any]]:
        """Retorna os dados do documento atualmente ativo, se houver."""
        return self._current_doc

    def clear(self) -> None:
        """Limpa o documento ativo atual e notifica a interface para atualizar o indicador."""
        self._current_doc = None
        try:
            if CACHE_FILE.exists():
                CACHE_FILE.unlink()
            if CACHE_TEXT_FILE.exists():
                CACHE_TEXT_FILE.unlink()
        except Exception:
            pass
        # Atualiza o estado na janela (remove o indicador "doc X") sem esperar o próximo pedido
        try:
            from ui import events
            events.emit("state_refresh")
        except Exception:
            pass

    def is_query_related(self, query: str) -> bool:
        """
        Determina em milissegundos se a pergunta do usuário se refere ao documento ativo.

        Args:
            query: Pergunta ou fala do usuário.

        Returns:
            bool: True se a pergunta for sobre o documento recente.
        """
        if not self._current_doc:
            return False
        if self.attached:
            return True

        q_lower = query.lower()

        # 0. Trava de Segurança: Se a solicitação expressa intenção externa (internet, pesquisa web, docker, portas, etc)
        # NUNCA sequestrar para o documento local, a menos que mencione expressamente o documento/pdf
        external_intent_pattern = re.compile(
            r"\b(internet|web|online|google|bing|duckduckgo|noticia|noticias|tempo|clima|previsao|docker|socket|porta|portas|print|screenshot)\b|"
            r"\b(pesquis(e|ar|ando)|busc(ar|ando|que)|procur(e|ar|ando))\b",
            re.IGNORECASE
        )
        if external_intent_pattern.search(q_lower):
            doc_explicit = any(t in q_lower for t in ["no documento", "no pdf", "na planilha", "no arquivo", "no doc", "no texto"])
            if not doc_explicit:
                return False

        # 1. Menção direta a termos de referência a documentos ou histórico recente
        #    (palavra inteira: 'ra' não pode casar dentro de 'para', 'hora' ou 'escreva')
        if self._REFERENCE_RE.search(q_lower):
            return True

        # 2. Menção ao próprio nome do arquivo ou parte dele
        doc_name_lower = self._current_doc.get("name", "").lower()
        doc_stem = Path(doc_name_lower).stem.lower()
        if doc_stem and len(doc_stem) > 4 and doc_stem in q_lower:
            return True

        # 3. Match de termos raros/entidades específicas contidas no texto do documento
        query_words = set(re.findall(r"\b[A-Za-zÀ-ÖØ-öø-ÿ0-9]{4,}\b", q_lower))
        significant_query_words = query_words - self.STOP_WORDS

        if not significant_query_words:
            return False

        # Verifica se corresponde a entidades estruturadas do Fact-Card (pessoas, RAs, registros)
        fact_card = self._current_doc.get("fact_card", {})
        for cat, items in fact_card.items():
            for item in items:
                if significant_query_words.intersection(re.findall(r"\w+", item.lower())):
                    return True

        # Se não for entidade direta, exige pelo menos 2 palavras-chave coincidentes
        # para evitar que uma única palavra comum (ex: 'engenharia') sequestre uma dúvida genérica
        doc_keywords = set(self._current_doc.get("keywords", []))
        matched = significant_query_words.intersection(doc_keywords)
        if len(matched) >= 2:
            return True

        return False

    def has_action_intent(self, query: str) -> bool:
        """
        Detecta se a mensagem do usuário requer a invocação de ferramentas de ação do sistema
        (ex: gravar arquivo, abrir app, buscar na web, clima, etc).

        Args:
            query: Texto do comando do usuário.

        Returns:
            bool: True se exigir tools do sistema.
        """
        for pattern in self.ACTION_PATTERNS:
            if pattern.search(query):
                return True
        return False

    def _extract_fact_card(self, text: str) -> Dict[str, List[str]]:
        """
        Extrai de forma ultra-rápida (Zero-LLM) entidades-chave estruturadas do documento:
        nomes de pessoas, números de RA/matrícula, datas/prazos e registros (CNPJ/CPF).

        Args:
            text: Conteúdo textual do documento.

        Returns:
            Dict[str, List[str]]: Dicionário categorizado com fatos identificados.
        """
        facts: Dict[str, List[str]] = {
            "pessoas": [],
            "ras": [],
            "datas": [],
            "documentos_oficiais": [],
        }

        # 1. Extração de RAs e matrículas
        ras = re.findall(r"\b0\d{7,8}\b|\bRA:?\s*(\d{5,9})\b", text, re.IGNORECASE)
        facts["ras"] = sorted(list(set(r if isinstance(r, str) else r[0] for r in ras if r)))[:10]

        # 2. Extração de Datas e Prazos
        datas = re.findall(r"\b\d{1,2}\s+de\s+[a-zA-ZçÇ]+\s+de\s+\d{4}\b|\b\d{2}/\d{2}/\d{4}\b", text, re.IGNORECASE)
        facts["datas"] = sorted(list(set(datas)))[:8]

        # 3. Extração de CNPJ e CPF
        docs = re.findall(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", text)
        facts["documentos_oficiais"] = sorted(list(set(docs)))[:5]

        # 4. Extração de Nomes Notáveis (Linhas de nomes em maiúsculas com RA ou após palavras de vínculo)
        lines = text.splitlines()
        ignored_headers = {
            "TERMO DE COOPERACAO", "PESQUISA E INOVACAO", "PROJETO DE EXTENSAO",
            "SEGURANCA DA INFORMACAO", "LICENCA DO PROJETO", "RECURSOS E APOIO",
            "ASSINATURAS DE INICIO", "SAO PAULO TECH SCHOOL"
        }
        for line in lines:
            clean_l = line.strip()
            # Identifica linhas como 'JOAO DA SILVA, 01234567;'
            m_student = re.search(r"^([A-ZÁÉÍÓÚÂÊÎÔÛÃÕÇ\s]{8,50}),?\s*(\d{6,9})?", clean_l)
            if m_student:
                name_candidate = m_student.group(1).strip()
                norm_c = re.sub(r"[^A-Z\s]", "", name_candidate).strip()
                if norm_c and not any(h in norm_c for h in ignored_headers) and len(norm_c.split()) >= 2:
                    entry = name_candidate
                    if m_student.group(2):
                        entry += f" (RA: {m_student.group(2)})"
                    if entry not in facts["pessoas"]:
                        facts["pessoas"].append(entry)

        return facts

    def get_surgical_context(self, query: str, max_chars: int = 0) -> str:
        """
        Extrai cirurgicamente os trechos mais pertinentes do documento para a pergunta do usuário,
        economizando tokens e mantendo a alta relevância.
        """
        if not self._current_doc:
            return ""
        max_chars = max_chars or (ATTACHED_CHARS if self.attached else CONTEXT_CHARS)

        full_text = self._current_doc.get("full_text", "")
        pages = self._current_doc.get("pages", [])
        doc_name = self._current_doc.get("name", "Documento")
        fact_card = self._current_doc.get("fact_card") or {}

        # Constrói o cabeçalho com Cartão de Fatos se disponível
        fact_card_lines = []
        if fact_card.get("pessoas"):
            fact_card_lines.append(f"• Pessoas/Envolvidos: {', '.join(fact_card['pessoas'][:8])}")
        if fact_card.get("ras"):
            fact_card_lines.append(f"• RAs/Matrículas: {', '.join(fact_card['ras'][:6])}")
        if fact_card.get("datas"):
            fact_card_lines.append(f"• Datas/Prazos: {', '.join(fact_card['datas'][:5])}")
        if fact_card.get("documentos_oficiais"):
            fact_card_lines.append(f"• Documentos/CNPJ: {', '.join(fact_card['documentos_oficiais'])}")

        fact_card_block = ""
        if fact_card_lines:
            fact_card_block = "[CARTÃO DE FATOS RÁPIDOS DO DOCUMENTO]:\n" + "\n".join(fact_card_lines) + "\n\n"

        # Se o texto for pequeno, repassa na íntegra com o fact card
        if len(full_text) <= max_chars:
            return f"{fact_card_block}[DOCUMENTO ATIVO: '{doc_name}']:\n{full_text.strip()}"

        # Sem divisão por páginas, o texto vira janelas de umas 180 palavras que se sobrepõem
        if not pages:
            from memory.recall import chunks

            pages = chunks(full_text)
        selected = self._best_pages(query, pages, max_chars - len(fact_card_block))
        if not selected:
            return fact_card_block + f"[DOCUMENTO ATIVO: '{doc_name}']: \n{full_text[:max_chars].strip()}..."
        # Uma página sozinha maior que o orçamento entra cortada
        budget = max(500, max_chars - len(fact_card_block))
        body = "\n\n".join(f"--- Página/Trecho {idx} ---\n{pages[idx - 1].strip()[:budget]}" for idx in selected)
        return fact_card_block + f"[DOCUMENTO ATIVO: '{doc_name}' - Trechos Relevantes]:\n" + body

    def _best_pages(self, query: str, pages: List[str], budget: int) -> List[int]:
        """
        Números (a partir de 1) das páginas mais ligadas à pergunta, em ordem de leitura, dentro do orçamento.
        Cada palavra da pergunta vale mais quanto mais rara for no documento (o IDF do BM25): "multa" numa
        página pesa mais que "contrato", que está em todas. Plurais e flexões contam pelo radical.
        """
        from memory.recall import fold, terms

        wanted = terms(query)
        folded = [fold(page) for page in pages]
        weights = {}
        for term in wanted:
            pattern = re.compile(rf"\b{re.escape(term)}")
            df = sum(1 for page in folded if pattern.search(page))
            if df:
                weights[pattern] = math.log(1 + (len(pages) - df + 0.5) / (df + 0.5))
        scored = []
        for idx, page in enumerate(folded, 1):
            score = sum(weight * min(3, len(pattern.findall(page))) ** 0.5 for pattern, weight in weights.items())
            scored.append((score, -idx))
        scored.sort(reverse=True)

        chosen, used = [], 0
        for score, neg_idx in scored:
            idx = -neg_idx
            size = len(pages[idx - 1])
            if chosen and (used + size > budget or score <= 0):
                break
            chosen.append(idx)
            used += size
        return sorted(chosen)


# Instância global singleton
active_context = ActiveDocumentManager()
