"""
Módulo de Roteamento de Intenções Léxicas com Validação Robusta.

Analisa a entrada textual do usuário aplicando normalização Unicode (sem acentos/diacríticos),
tokenização com lematização leve e avaliação de padrões semânticos de alta cobertura para selecionar
apenas as ferramentas estritamente pertinentes para o turno do assistente.

Cada schema enviado ao modelo custa segundos de processamento em CPU. Por isso, perguntas sem indício
de ferramenta seguem sem nenhuma, e as demais recebem apenas as mais prováveis.
"""

import re
import unicodedata
from typing import Dict, List

from actions.intent_rules import (
    _CAMERA_RE, _COLLOQUIAL, _COLLOQUIAL_RE, _SCREEN_RE, SKILL_PROFILES, SKILL_RULES,
)
from config import config


def fold(text: str) -> str:
    """Remove acentos e maiúsculas sem alterar o comprimento, preservando as posições."""
    return "".join((unicodedata.normalize("NFKD", c)[0].lower() or c)[0] for c in text)


def canonical_name(text: str) -> str:
    """Troca o nome escolhido pelo usuário pelo nome padrão quando ele abre a frase, para as regras reconhecerem."""
    text = unicodedata.normalize("NFC", text)
    greeting = r"\s*(?:(?:hey|ei|oi|ola|e ai|fala|opa|ok|bom dia|boa tarde|boa noite),?\s+)?"
    match = re.match(rf"({greeting}){re.escape(fold(config.ASSISTANT_NAME))}\b", fold(text))
    return text[:match.end(1)] + config.DEFAULT_NAME + text[match.end():] if match else text


def normalize_input(text: str) -> str:
    """
    Normaliza a string removendo acentos gráficos, cedilhas e pontuações excessivas,
    preservando apenas caracteres alfanuméricos e espaços simples em minúsculas.

    Args:
        text: String original em português.

    Returns:
        str: Texto plano normalizado para correspondência determinística.
    """
    text = text.lower().strip()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[\s\t\n]+", " ", text)
    return text


class RobustIntentRouter:
    """
    Roteador léxico de alta precisão com suporte a pontuação cumulativa,
    e detecção multi-ferramenta.
    """

    # Mesmos objetos mutáveis de actions.intent_rules (add_dynamic/remove_dynamic atualizam ambos)
    SKILL_RULES = SKILL_RULES
    SKILL_PROFILES = SKILL_PROFILES
    _OFFLINE_BLOCKED = config.ONLINE_SKILLS

    @classmethod
    def _bm25_skill_scores(cls, norm_q: str, available_skills: List[str]) -> Dict[str, float]:
        """Pontua skills por similaridade léxica TF-IDF/BM25 leve sobre perfis semânticos."""
        import math
        q_tokens = set(re.findall(r"\b[a-z0-9_\-]{2,}\b", norm_q))
        if not q_tokens:
            return {}

        docs = {s: cls.SKILL_PROFILES[s].split() for s in available_skills if s in cls.SKILL_PROFILES}
        n_docs = len(docs)
        if n_docs == 0:
            return {}

        avg_len = sum(len(t) for t in docs.values()) / n_docs
        df: Dict[str, int] = {}
        for tokens in docs.values():
            for t in set(tokens):
                df[t] = df.get(t, 0) + 1

        k1, b = 1.2, 0.75
        scores: Dict[str, float] = {}
        for skill, tokens in docs.items():
            doc_len = len(tokens)
            score = 0.0
            for qt in q_tokens:
                tf = tokens.count(qt)
                if tf == 0:
                    continue
                idf = math.log(1 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
                score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * (doc_len / avg_len)))
            # Uma única palavra em comum é coincidência, não intenção
            if len(q_tokens.intersection(tokens)) >= 2:
                scores[skill] = score
        return scores

    # Perguntas conceituais e pedidos de texto: o modelo responde sozinho, sem ferramentas
    _KNOWLEDGE_RE = re.compile(
        r"^(?:kepler,?\s+)?(?:me\s+)?(?:expli(?:ca|que|car)|defin(?:a|e|ir)|ensin(?:a|e|ar)|traduz(?:a|ir)?|cont(?:a|e|ar)|"
        r"o\s+que\s+(?:e|sao|significa)|qual\s+(?:e\s+)?a\s+(?:diferenca|capital)|como\s+funciona|por\s*que|"
        r"(?:escrev(?:a|e)|cri(?:a|e)|faca|faz)\s+(?:um|uma)\s+(?:poema|historia|piada|texto|email|e-mail|mensagem|frase|resumo|legenda))\b"
    )
    # Sinais de que a pergunta é sobre esta máquina, um arquivo, MCP ou dados atuais
    _CONCRETE_RE = re.compile(
        r"\b(?:meu|minha|meus|minhas|neste|nesta|nesse|nessa|aqui|agora|hoje|atual|salv\w+|arquivo|pasta|tela|pesquis\w+|internet|mcp|lunacy|lunancy|lunas|figma)\b|[~/]|\.\w{2,4}\b"
    )
    # Pedido para gerar um exemplo de página/jogo/componente web na resposta (não deve abrir shell/arquivo)
    _WEB_SNIPPET_RE = re.compile(
        r"\b(?:ger[ae]\w*|cri[ae]\w*|fa[zc]a?|mostr\w*|escrev\w*|exempl\w+)\b.*\b(?:html|css|js|javascript|svg)\b",
        re.IGNORECASE,
    )
    _FILE_SAVE_RE = re.compile(
        r"\b(?:salv\w+|grav\w+|arquivo|pasta|diretorio|no disco|em \S+\.\w+)\b|[~/]|/\w",
        re.IGNORECASE,
    )
    _MCP_HINT_RE = re.compile(
        r"\b(?:mcp|lunacy|lunancy|lunas|lunaci|figma|prototipo|wireframe|mockup|canvas)\b",
        re.IGNORECASE,
    )

    @classmethod
    def add_dynamic(cls, skill: str, keywords: set, profile: str, weight: int = 3) -> None:
        """Regras de uma habilidade que só existe em tempo de execução (ferramentas de servidores MCP)."""
        cls.SKILL_RULES[skill] = {"keywords": set(keywords), "patterns": [], "weight": weight}
        cls.SKILL_PROFILES[skill] = profile

    @classmethod
    def remove_dynamic(cls, skill: str) -> None:
        cls.SKILL_RULES.pop(skill, None)
        cls.SKILL_PROFILES.pop(skill, None)

    @classmethod
    def filter_skills(cls, query: str, available_skills: List[str], is_offline: bool = False) -> List[str]:
        """
        Determina o subconjunto ideal de ferramentas candidatas para a solicitação.

        Combina correspondência léxica/regex de alta precisão com desempate BM25 leve
        sobre o catálogo de skills.
        """
        norm_q = normalize_input(canonical_name(query))
        # Avalia as duas formas: "pesquisa" e "busca" também são substantivos nas regras
        norm_q = f"{norm_q} {_COLLOQUIAL_RE.sub(lambda m: _COLLOQUIAL[m[1]], norm_q)}" if _COLLOQUIAL_RE.search(norm_q) else norm_q
        words = set(re.findall(r"\b[a-z0-9_\-]{2,}\b", norm_q))

        scores: Dict[str, int] = {s: 0 for s in available_skills}

        for skill, rule in cls.SKILL_RULES.items():
            if skill not in scores:
                continue

            matching_keywords = words.intersection(rule["keywords"])
            scores[skill] += len(matching_keywords) * rule["weight"]

            for pattern in rule["patterns"]:
                if pattern.search(norm_q):
                    scores[skill] += 5

        if is_offline:
            for blocked in cls._OFFLINE_BLOCKED:
                if blocked in scores:
                    scores[blocked] = 0

        if cls._KNOWLEDGE_RE.search(norm_q) and not cls._CONCRETE_RE.search(norm_q):
            return []
        has_mcp_intent = bool(cls._MCP_HINT_RE.search(norm_q)) and any(s.startswith("mcp_") for s in available_skills)
        if cls._WEB_SNIPPET_RE.search(norm_q) and not cls._FILE_SAVE_RE.search(norm_q) and not has_mcp_intent:
            return []

        # Expressões com mais de uma palavra não aparecem na tokenização e são buscadas na frase
        for skill, rule in cls.SKILL_RULES.items():
            if scores.get(skill) is not None and not (is_offline and skill in cls._OFFLINE_BLOCKED):
                scores[skill] += rule["weight"] * sum(1 for k in rule["keywords"] if " " in k and k in norm_q)

        # Tela é captura de tela, câmera é olhos: "o que está exibindo na tela" nunca vai para a webcam
        screen, camera = _SCREEN_RE.search(norm_q), _CAMERA_RE.search(norm_q)
        if screen and not camera and "eyes" in scores:
            scores["eyes"] = 0
        elif camera and not screen and "desktop" in scores:
            scores["desktop"] = 0

        # No Konstela (painel embutido), captura/leitura de tela usa a janela aberta (não Spectacle), e navegação na web combina 'konstela' e 'browser'
        from config import config

        if "konstela" in scores and config.KONSTELA_MODE:
            explicit_desktop = bool(re.search(r"\b(?:monitor|monitores|desktop|area de trabalho|spectacle|externo)\b", norm_q))
            if screen and not camera and not explicit_desktop:
                scores["desktop"] = 0
                if not re.search(r"(\~|\/|\.(?:png|jpg|jpeg|webp|bmp)\b)", norm_q):
                    scores["vision"] = 0
                scores["konstela"] = max(scores["konstela"], 6)
            if not is_offline and re.search(r"\b(?:pesquis\w*|busc\w*|procur\w*|naveg\w*|abr[aeir]+|entr[aeir]+|acess\w*|site|link|cliqu\w*)\b", norm_q):
                scores["konstela"] = max(scores["konstela"], 4)
                if "browser" in scores:
                    scores["browser"] = max(scores["browser"], 3)

        positive_skills = [(s, score) for s, score in scores.items() if score > 0]

        # 1. Padrões Conversacionais Puros (economiza tokens e evita tool-calling desnecessário)
        conversational_patterns = [
            re.compile(r"^(oi|ola|hey|e\s+ai|opa|fala|bom\s+dia|boa\s+tarde|boa\s+noite|tudo\s+bem|como\s+vai|como\s+voce\s+esta|quem\s+e\s+voce|o\s+que\s+voce\s+faz|qual\s+seu\s+nome|obrigado|obrigada|valeu|beleza|show|perfeito|tchau|adeus)\b"),
            re.compile(r"\b(me\s+conte\s+uma\s+piada|conte\s+uma\s+historia|o\s+que\s+acha|qual\s+sua\s+opiniao|voce\s+e\s+humano|voce\s+e\s+uma\s+ia)\b"),
        ]
        if not positive_skills and any(p.search(norm_q) for p in conversational_patterns):
            return []

        # Se o usuário citou explicitamente MCP e nenhuma tool específica pontuou, expõe as principais tools MCP conectadas
        if not positive_skills and re.search(r"\bmcp\b", norm_q):
            mcp_skills = [
                (s, cls.SKILL_RULES.get(s, {}).get("weight", 1))
                for s in available_skills
                if s.startswith("mcp_")
            ]
            if mcp_skills:
                mcp_skills.sort(key=lambda x: (-x[1], x[0]))
                return [s for s, _ in mcp_skills[:3]]

        # 2. Desempate BM25 quando nenhuma skill pontuou ou a pontuação foi fraca
        if not positive_skills or (max(s for _, s in positive_skills) < 3 and len(positive_skills) <= 1):
            bm25 = cls._bm25_skill_scores(norm_q, available_skills)
            if is_offline:
                for blocked in cls._OFFLINE_BLOCKED:
                    bm25.pop(blocked, None)
            if bm25:
                ranked = sorted(bm25.items(), key=lambda x: x[1], reverse=True)
                selected_bm25 = [s for s, _ in ranked[:2]]
                # Garante que skills lexicais fracas ainda sejam consideradas se couberem
                for s, _ in positive_skills:
                    if s not in selected_bm25:
                        selected_bm25.append(s)
                return selected_bm25[:3]
            # Nenhum indício de ferramenta: é conversa. Enviar schemas "por via das dúvidas" custava
            # mais de 20 segundos de processamento e induzia chamadas sem sentido.
            return []

        positive_skills.sort(key=lambda x: x[1], reverse=True)
        max_score = positive_skills[0][1]

        selected = [s for s, score in positive_skills if score >= max(2, int(max_score * 0.5))]
        is_compound = bool(re.search(r"\b(e\s+depois|depois|tambem|alem\s+disso|entao)\b|,", norm_q)) or (
            " e " in norm_q and len(positive_skills) >= 2
        )
        limit = 5 if is_compound else 3
        return selected[:limit]


# Instância global singleton do roteador
intent_router = RobustIntentRouter()
