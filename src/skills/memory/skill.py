from datetime import datetime
import os
from pathlib import Path
from skills.base import Skill

NOTES_FILE = Path.home() / ".voice_assistant_notes.txt"


class MemorySkill(Skill):
    @property
    def name(self) -> str:
        return "memory"

    @property
    def description(self) -> str:
        return "Gerencia anotações, lembretes e memória do usuário."

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "list", "clear"],
                    "description": "'add' (adicionar anotação/lembrete), 'list' (listar notas salvas) ou 'clear' (limpar notas).",
                },
                "note": {
                    "type": "string",
                    "description": "Texto do lembrete ou anotação para salvar.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs) -> str:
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
