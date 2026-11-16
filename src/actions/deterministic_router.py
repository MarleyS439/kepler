"""
Módulo de Bypass Determinístico ('Zero-LLM' Fast Path).

Intercepta comandos utilitários puros de alta frequência (relógio, calendário, controle de volume,
limpeza de console) e os resolve diretamente via sistema operacional em menos de 5 milissegundos,
economizando 100% de CPU, VRAM e tokens de inferência do modelo Ollama.
"""

import os
import re
from datetime import datetime
from typing import Optional
from actions.intent_router import normalize_input


def handle_deterministic_command(query: str) -> Optional[str]:
    """
    Avalia se a solicitação do usuário é um comando determinístico de utilidade pura.
    Se for, executa a ação local e retorna a resposta formatada imediatamente.

    Args:
        query: Entrada de voz ou texto do usuário.

    Returns:
        Optional[str]: Resposta textual gerada ou None caso deva seguir para o fluxo de IA.
    """
    norm = normalize_input(query)

    # 1. Consulta de Horas
    if re.search(r"\b(que\s+horas?\s+(sao|e|tem)|hora\s+agora|me\s+diga\s+as\s+horas?)\b", norm):
        now = datetime.now()
        return f"Agora são {now.strftime('%H:%M')}."

    # 2. Consulta de Data / Dia
    if re.search(r"\b(que\s+dia\s+(e\s+hoje|de\s+hoje)|qual\s+a\s+data\s+(de\s+hoje)?|data\s+de\s+hoje)\b", norm):
        now = datetime.now()
        meses = [
            "janeiro", "fevereiro", "março", "abril", "maio", "junho",
            "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"
        ]
        dias_semana = [
            "segunda-feira", "terça-feira", "quarta-feira",
            "quinta-feira", "sexta-feira", "sábado", "domingo"
        ]
        dia_sem = dias_semana[now.weekday()]
        mes_nome = meses[now.month - 1]
        return f"Hoje é {dia_sem}, dia {now.day} de {mes_nome} de {now.year}."

    # 3. Controle de Volume de Áudio Direto
    if "volume" in norm or "som" in norm or "audio" in norm:
        from skills.terminal.skill import TerminalSkill
        terminal = TerminalSkill()

        # Mudo / Desmutar
        if re.search(r"\b(mudo|mutar|silenciar|tirar\s+o\s+som)\b", norm):
            return terminal.execute(action="volume", level="mute")
        if re.search(r"\b(desmutar|reativar\s+o\s+som)\b", norm):
            return terminal.execute(action="volume", level="unmute")

        # Percentual explícito (ex: "volume em 80%", "coloque o volume em 50")
        m_pct = re.search(r"\b(volume\s+(em|para|no)?\s*(\d{1,3})\s*%?)\b", norm)
        if m_pct:
            val = int(m_pct.group(3))
            return terminal.execute(action="volume", level=str(min(100, max(0, val))))

        # Aumentar volume
        if re.search(r"\b(aument(e|ar)|sub(a|ir)|mais\s+alto)\b", norm):
            return terminal.execute(action="volume", level="+10%")

        # Abaixar volume
        if re.search(r"\b(abaix(e|ar)|diminu(a|ir)|mais\s+baixo)\b", norm):
            return terminal.execute(action="volume", level="-10%")

    # 4. Limpar Terminal
    if re.search(r"\b(limpar\s+tela|limpe\s+a\s+tela|clear\s+screen)\b", norm):
        os.system("clear")
        return "Tela do terminal limpa com sucesso."

    # 5. Saudações e Chamadas de Wake Word ("Hey Jarvis", "Jarvis", "Oi Jarvis", "Olá")
    if re.search(r"^(hey\s+jarvis|jarvis|oi\s+jarvis|ola\s+jarvis|e\s+ai\s+jarvis|ola|oi|opa|fala\s+jarvis|bom\s+dia|boa\s+tarde|boa\s+noite)[!.,?]?$", norm):
        return "Sim! Estou aqui. Como posso te ajudar?"

    return None
