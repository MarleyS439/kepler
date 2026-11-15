"""
Skill de Memória Persistente e Lembretes do Usuário.

Permite salvar notas rápidas, compromissos e lembretes em arquivo local (~/.voice_assistant_notes.txt),
listá-los com carimbo de data/hora ou limpar todo o histórico de notas.
"""

from datetime import datetime
import os
from pathlib import Path
from typing import Any
from skills.base import Skill

NOTES_FILE: Path = Path.home() / ".voice_assistant_notes.txt"


class MemorySkill(Skill):
    """
    Gerenciador de anotações persistentes no sistema de arquivos do usuário.
    """

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'memory'
        """
        return "memory"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para adição, listagem e limpeza de notas.
        """
        return "Gerencia lembretes e notas mentais rápidas do usuário (ex: 'lembre-me de ligar amanhã'). NUNCA use para criar arquivos, códigos ou scripts no disco."

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Parâmetros suportados (action, note).
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "list", "clear"],
                    "description": "'add' (adicionar lembrete rápido), 'list' (listar lembretes) ou 'clear' (limpar lembretes).",
                },
                "note": {
                    "type": "string",
                    "description": "Texto do lembrete ou anotação pessoal para salvar.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a ação solicitada sobre as anotações.

        Args:
            **kwargs: Dicionário contendo 'action' e opcionalmente 'note'.

        Returns:
            str: Mensagem de confirmação ou listagem das notas existentes.
        """
        action = kwargs.get("action", "list")

        if action == "add":
            note = kwargs.get("note", "").strip()
            if not note:
                return "Informe o que deseja salvar na nota."
            timestamp = datetime.now().strftime("%d/%m/%Y %H:%M")
            with open(NOTES_FILE, "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] {note}\n")
            return f"Anotação salva com sucesso: '{note}'."

        elif action == "list":
            if not NOTES_FILE.exists():
                return "Você ainda não tem nenhuma anotação ou lembrete salvo."
            content = NOTES_FILE.read_text(encoding="utf-8").strip()
            if not content:
                return "Você não tem nenhuma anotação salva no momento."
            return f"Suas anotações salvas:\n{content}"

        elif action == "clear":
            if NOTES_FILE.exists():
                NOTES_FILE.unlink()
            return "Todas as anotações foram removidas com sucesso."

        return "Ação de memória não reconhecida."
