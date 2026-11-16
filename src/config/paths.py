"""
Módulo Central de Estrutura de Diretórios e Persistência do Assistente de Voz.

Padroniza todos os caminhos onde dados, arquivos temporários, rascunhos,
capturas de tela, notas e bases de conhecimento são salvos:
  ~/.voice_assistant/
  ├── scratch/       -> Rascunhos rápidos, caches efêmeros e active_document.json
  ├── screenshots/   -> Capturas de tela (KDE Spectacle / multi-monitores)
  ├── notes.txt      -> Lembretes e notas rápidas do usuário
  └── knowledge.json -> Base vetorial/léxica RAG de matérias e estudos
"""

import shutil
from pathlib import Path

# Diretório raiz unificado do assistente
BASE_DIR: Path = Path.home() / ".voice_assistant"

# Subdiretórios padronizados
SCRATCH_DIR: Path = BASE_DIR / "scratch"
SCREENSHOTS_DIR: Path = BASE_DIR / "screenshots"

# Arquivos de dados persistentes
NOTES_FILE: Path = BASE_DIR / "notes.txt"
KNOWLEDGE_FILE: Path = BASE_DIR / "knowledge.json"
ACTIVE_DOC_FILE: Path = SCRATCH_DIR / "active_document.json"


def ensure_directories() -> None:
    """
    Garante que toda a árvore de diretórios exista e migra automaticamente
    quaisquer arquivos legados espalhados na home do usuário.
    """
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Migração de ~/.voice_assistant_notes.txt
    legacy_notes = Path.home() / ".voice_assistant_notes.txt"
    if legacy_notes.exists() and not NOTES_FILE.exists():
        try:
            shutil.copy2(legacy_notes, NOTES_FILE)
            legacy_notes.unlink()
        except Exception:
            pass

    # 2. Migração de ~/.voice_assistant_knowledge.json
    legacy_knowledge = Path.home() / ".voice_assistant_knowledge.json"
    if legacy_knowledge.exists() and not KNOWLEDGE_FILE.exists():
        try:
            shutil.copy2(legacy_knowledge, KNOWLEDGE_FILE)
            legacy_knowledge.unlink()
        except Exception:
            pass

    # 3. Migração de ~/.voice_assistant_scratch
    legacy_scratch = Path.home() / ".voice_assistant_scratch"
    if legacy_scratch.exists() and legacy_scratch.is_dir():
        try:
            for item in legacy_scratch.iterdir():
                dest = SCRATCH_DIR / item.name
                if not dest.exists():
                    shutil.move(str(item), str(dest))
            # Remove a pasta legada se ficou vazia
            try:
                legacy_scratch.rmdir()
            except Exception:
                pass
        except Exception:
            pass


# Inicializa as pastas na importação
ensure_directories()
