"""
Skill de Integração com Área de Transferência (Clipboard) para Linux (Wayland e X11).

Permite ao assistente ler o texto atualmente copiado no sistema ou copiar respostas,
códigos e trechos para a área de transferência via 'wl-copy'/'wl-paste' ou 'xclip'.
"""

import shutil
import subprocess
from typing import Any
from skills.base import Skill


class ClipboardSkill(Skill):
    """
    Controlador de leitura e escrita na área de transferência do desktop.
    """

    direct_actions = frozenset({"write"})

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'clipboard'
        """
        return "clipboard"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para copiar e ler a área de transferência.
        """
        return (
            "Manipula a área de transferência (clipboard) do computador: 'read' para ler "
            "o texto ou código atualmente copiado, e 'write' para copiar um texto especificado."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('read', 'write') e content.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["read", "write"],
                    "description": "Ação: 'read' para ler o clipboard ou 'write' para copiar texto para a área de transferência.",
                },
                "content": {
                    "type": "string",
                    "description": "Conteúdo a ser copiado quando action='write'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa operação de leitura ou escrita no clipboard.

        Args:
            **kwargs: Dicionário contendo 'action' e 'content'.

        Returns:
            str: Conteúdo lido ou confirmação de cópia.
        """
        action = kwargs.get("action", "read").lower()

        if action == "write":
            content = kwargs.get("content", "")
            return self._write_clipboard(content)

        return self._read_clipboard()

    def _write_clipboard(self, content: str) -> str:
        """Copia texto para a área de transferência."""
        if not content:
            return "Nenhum conteúdo informado para copiar para a área de transferência."

        # Tentativa 1: Wayland nativo (wl-copy)
        if shutil.which("wl-copy"):
            try:
                proc = subprocess.run(["wl-copy"], input=content.encode("utf-8"), check=True, timeout=3)
                if proc.returncode == 0:
                    return f"📋 Conteúdo ({len(content)} caracteres) copiado com sucesso para a área de transferência!"
            except Exception:
                pass

        # Tentativa 2: X11 (xclip)
        if shutil.which("xclip"):
            try:
                proc = subprocess.run(["xclip", "-selection", "clipboard"], input=content.encode("utf-8"), check=True, timeout=3)
                if proc.returncode == 0:
                    return f"📋 Conteúdo copiado com sucesso via xclip!"
            except Exception:
                pass

        return "Erro: Utilitários de clipboard ('wl-copy' ou 'xclip') não puderam gravar o conteúdo."

    def _read_clipboard(self) -> str:
        """Lê o texto armazenado na área de transferência."""
        # Tentativa 1: Wayland nativo (wl-paste)
        if shutil.which("wl-paste"):
            try:
                res = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout.strip()
                    preview = text if len(text) <= 2000 else text[:2000] + "... [conteúdo truncado]"
                    return f"📋 Conteúdo atual da área de transferência:\n{preview}"
            except Exception:
                pass

        # Tentativa 2: X11 (xclip)
        if shutil.which("xclip"):
            try:
                res = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, text=True, timeout=3)
                if res.returncode == 0 and res.stdout:
                    text = res.stdout.strip()
                    preview = text if len(text) <= 2000 else text[:2000] + "... [conteúdo truncado]"
                    return f"📋 Conteúdo atual da área de transferência:\n{preview}"
            except Exception:
                pass

        return "A área de transferência está vazia ou os utilitários de clipboard não conseguiram acessá-la."
