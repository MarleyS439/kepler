"""
Skill de Interpretação e Leitura de Imagens de Baixo Consumo (OCR Local + VLM Efêmero).

Permite ao assistente 'ler' e interpretar imagens locais (.png, .jpg, .jpeg, .webp, .bmp).
Combina OCR de alta performance e baixíssimo consumo via Tesseract nativo do sistema
com suporte a modelos visuais multimodais do Ollama com descarregamento imediato de memória.
"""

import base64
import io
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, List, Optional, Tuple
from skills.base import Skill


class VisionSkill(Skill):
    """
    Controlador para leitura, extração de texto (OCR) e descrição de imagens locais.
    """

    SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".gif"}
    TESSERACT_BIN = shutil.which("tesseract") or "/usr/bin/tesseract"

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'vision'
        """
        return "vision"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para OCR e interpretação visual de imagens locais.
        """
        return (
            "Lê, analisa e extrai texto de imagens locais (.png, .jpg, .webp, .bmp). "
            "Use sempre que o usuário pedir para ler prints, capturas de tela, fotos de documentos "
            "ou descrever imagens. Suporta caminho do arquivo ou diretório (localiza a imagem mais recente)."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('ocr', 'describe', 'auto'), path e prompt.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["auto", "ocr", "describe"],
                    "description": (
                        "Ação: 'auto' (detecta automaticamente), 'ocr' (extrai texto de prints e documentos) "
                        "ou 'describe' (descreve a imagem visualmente)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Caminho da imagem ou da pasta onde ela está (ex: '~/Downloads', '~/Imagens/foto.png').",
                },
                "prompt": {
                    "type": "string",
                    "description": "Pergunta ou instrução específica sobre a imagem (opcional).",
                },
            },
            "required": ["path"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a interpretação da imagem ou extração via OCR.

        Args:
            **kwargs: Dicionário contendo 'path', 'action' e 'prompt'.

        Returns:
            str: Texto extraído da imagem ou descrição semântica dos elementos visuais.
        """
        raw_path = kwargs.get("path", "")
        action = kwargs.get("action", "auto").lower()
        user_prompt = kwargs.get("prompt", "").strip()

        if not raw_path:
            return "Erro: Nenhum caminho de imagem ou diretório foi especificado."

        target_file, resolve_info = self._resolve_image_path(raw_path)
        if not target_file:
            return resolve_info

        # Determina a ação inteligente se for 'auto'
        if action == "auto":
            text_keywords = {"ler", "texto", "escrito", "diz", "print", "código", "erro", "ocr", "conteúdo"}
            has_text_intent = any(k in user_prompt.lower() for k in text_keywords)
            action = "ocr" if has_text_intent or not user_prompt else "describe"

        if action == "ocr" or not self._find_available_vlm():
            ocr_text = self._run_ocr(target_file)
            if not ocr_text.strip():
                return f"{resolve_info}Nenhum texto legível foi detectado na imagem '{target_file.name}'."
            context_hint = self._infer_context(ocr_text, target_file.name)
            return (
                f"{resolve_info}Análise da Imagem '{target_file.name}':\n"
                f"• Tipo/Contexto detectado: {context_hint}\n"
                f"• Texto completo extraído da imagem:\n"
                f"\"\"\"\n{ocr_text.strip()}\n\"\"\"\n\n"
                f"Orientações para o Assistente: Não copie o texto acima de forma crua. "
                f"Interprete o que essa imagem representa (ex: terminal, aplicação, conversa, erro), "
                f"resuma os pontos principais e explique de forma inteligente o conteúdo visual."
            )

        # Ação 'describe' ou análise multimodal via VLM
        return self._run_vlm(target_file, user_prompt, resolve_info)

    def _infer_context(self, text: str, filename: str) -> str:
        """
        Infere de forma inteligente o tipo e contexto da imagem baseado no texto e metadados.

        Args:
            text: Conteúdo textual extraído via OCR.
            filename: Nome do arquivo de imagem.

        Returns:
            str: Descrição contextual (ex: 'Captura de tela do terminal Linux com execução de assistente').
        """
        lower = text.lower()
        hints: List[str] = []
        if any(w in lower for w in ["konsole", "terminal", "bash", "zsh", "prompt", "assistente", "jarvis", "cachyos", "arch"]):
            hints.append("Captura de tela do terminal Linux/Konsole com execução de comandos")
        if any(w in lower for w in ["python", "def ", "class ", "import ", "public class", "void main"]):
            hints.append("Código-fonte ou script de programação")
        if any(w in lower for w in ["erro", "error", "traceback", "exception", "failed"]):
            hints.append("Mensagem de erro ou log de falha de sistema")
        if any(w in lower for w in ["http", "www", "aba", "guia", "browser", "navegador"]):
            hints.append("Navegador web ou janela de aplicativo")
        if not hints:
            if "captura" in filename.lower() or "screenshot" in filename.lower() or "print" in filename.lower():
                hints.append("Captura de tela de aplicativo de desktop")
            else:
                hints.append("Documento ou imagem contendo texto")
        return " | ".join(hints)

    def _resolve_image_path(self, raw_path: str) -> Tuple[Optional[Path], str]:
        """
        Localiza o arquivo de imagem no caminho fornecido ou seleciona o mais recente caso seja uma pasta.

        Args:
            raw_path: Caminho bruto digitado pelo usuário ou modelo.

        Returns:
            Tuple[Optional[Path], str]: (Caminho do arquivo de imagem, Mensagem de status ou erro).
        """
        p = Path(raw_path).expanduser().resolve()
        if not p.exists():
            # Fallback inteligente: se o arquivo não existe, mas a pasta pai existe (ex: o modelo chutou 'print.png' ou 'screenshot.png')
            if p.parent.exists() and p.parent.is_dir() and p.parent != Path.home():
                p = p.parent
            else:
                return None, f"Erro: Caminho não encontrado: '{raw_path}'."

        if p.is_file():
            if p.suffix.lower() in self.SUPPORTED_EXTS:
                return p, ""
            return None, f"Erro: O arquivo '{p.name}' não é um formato de imagem suportado ({', '.join(sorted(self.SUPPORTED_EXTS))})."

        # Se for um diretório, busca imagens recursivas de primeiro nível
        images: List[Path] = []
        for ext in self.SUPPORTED_EXTS:
            images.extend(p.glob(f"*{ext}"))
            images.extend(p.glob(f"*{ext.upper()}"))

        if not images:
            return None, f"Nenhuma imagem suportada foi encontrada na pasta '{p.name}'."

        # Ordena pela data de modificação mais recente
        images.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        selected = images[0]
        info = f"[Localizada automaticamente a imagem mais recente '{selected.name}' na pasta '{p.name}']\n"
        return selected, info

    def _run_ocr(self, img_path: Path) -> str:
        """
        Executa extração OCR utilizando o Tesseract com consumo mínimo de memória.

        Args:
            img_path: Caminho da imagem para processamento.

        Returns:
            str: Texto reconhecido pelo motor OCR.
        """
        if not os.path.exists(self.TESSERACT_BIN):
            return "Erro: O utilitário Tesseract OCR não foi encontrado no sistema."

        try:
            # Invoca o Tesseract com suporte aos idiomas português e inglês
            cmd = [self.TESSERACT_BIN, str(img_path), "stdout", "-l", "por+eng", "--psm", "3"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0:
                return res.stdout.strip()
            return f"Aviso do OCR: {res.stderr.strip()}"
        except Exception as e:
            return f"Erro ao executar OCR: {e}"

    def _run_vlm(self, img_path: Path, prompt: str, resolve_info: str) -> str:
        """
        Interpreta a imagem através de um modelo visual do Ollama com descarregamento imediato de RAM,
        com fallback transparente para OCR caso nenhum modelo de visão esteja carregado.

        Args:
            img_path: Caminho do arquivo de imagem.
            prompt: Pergunta ou instrução sobre a cena.
            resolve_info: Informações contextuais de localização de arquivos.

        Returns:
            str: Resposta da análise visual ou resultado do OCR com sugestão de modelo.
        """
        import requests

        vlm_model = self._find_available_vlm()
        effective_prompt = prompt or "Descreva detalhadamente o que há nesta imagem em português."

        if not vlm_model:
            # Fallback transparente para OCR
            ocr_text = self._run_ocr(img_path)
            res = (
                f"{resolve_info}Análise da Imagem '{img_path.name}':\n"
                f"[Modo OCR rápido ativado — Nenhum modelo VLM (ex: moondream) encontrado no Ollama local]\n\n"
            )
            if ocr_text.strip():
                res += f"Texto detectado na imagem:\n{ocr_text.strip()}"
            else:
                res += "Nenhum texto legível encontrado. Para descrever fotografias ou cenas visuais sem texto, instale um modelo multimodal (ex: 'ollama pull moondream')."
            return res

        # Prepara a imagem otimizada para envio em Base64
        b64_img = self._prepare_image_base64(img_path)
        if not b64_img:
            return f"Erro ao converter imagem '{img_path.name}' para processamento."

        try:
            # Executa com keep_alive: 0 para liberar a RAM imediatamente após a resposta
            payload = {
                "model": vlm_model,
                "prompt": effective_prompt,
                "images": [b64_img],
                "stream": False,
                "keep_alive": 0,
            }
            resp = requests.post("http://localhost:11434/api/generate", json=payload, timeout=60)
            if resp.status_code == 200:
                answer = resp.json().get("response", "").strip()
                return f"{resolve_info}Análise Visual ({vlm_model}) de '{img_path.name}':\n{answer}"
        except Exception as e:
            pass

        # Em caso de falha no modelo visual, faz fallback para OCR
        ocr_text = self._run_ocr(img_path)
        return (
            f"{resolve_info}Texto extraído da imagem '{img_path.name}':\n"
            f"{ocr_text if ocr_text.strip() else 'Nenhum texto detectado.'}"
        )

    def _find_available_vlm(self) -> Optional[str]:
        """
        Verifica se há algum modelo de visão multimodal instalado no Ollama local.

        Returns:
            Optional[str]: Nome do modelo multimodal disponível ou None.
        """
        try:
            import requests
            res = requests.get("http://localhost:11434/api/tags", timeout=3)
            if res.status_code == 200:
                models = [m.get("name", "") for m in res.json().get("models", [])]
                for vlm in ["moondream", "moondream:latest", "llava", "llava:latest", "llava-phi3", "minicpm-v"]:
                    for m in models:
                        if m.lower().startswith(vlm):
                            return m
        except Exception:
            pass
        return None

    def _prepare_image_base64(self, img_path: Path, max_dim: int = 1024) -> str:
        """
        Redimensiona a imagem para otimizar tempo de inferência e consumo de CPU, convertendo para Base64.

        Args:
            img_path: Caminho da imagem.
            max_dim: Dimensão máxima em pixels para largura ou altura.

        Returns:
            str: String Base64 da imagem codificada em JPEG.
        """
        try:
            from PIL import Image
            with Image.open(img_path) as img:
                img = img.convert("RGB")
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                img.save(buffer, format="JPEG", quality=85)
                return base64.b64encode(buffer.getvalue()).decode("utf-8")
        except Exception:
            # Fallback direto de leitura de bytes se Pillow falhar
            with open(img_path, "rb") as f:
                return base64.b64encode(f.read()).decode("utf-8")
