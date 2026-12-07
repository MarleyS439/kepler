"""
Skill de Interpretação e Leitura de Imagens de Baixo Consumo (OCR Local + VLM Efêmero).

Permite ao assistente 'ler' e interpretar imagens locais (.png, .jpg, .jpeg, .webp, .bmp).
Combina OCR de alta performance e baixíssimo consumo via Tesseract nativo do sistema
com suporte a modelos visuais multimodais do Ollama com descarregamento imediato de memória.
"""

import base64
import io
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, List, Optional, Tuple
from config import config
from skills.base import Skill
from config.paths import SCRATCH_DIR



# Modelos visuais que só falam inglês
ENGLISH_ONLY_MODELS = ("moondream",)
TO_ENGLISH = "Translate this question about an image to English. Reply with only the translation."
TO_PORTUGUESE = ("Traduza para o português do Brasil esta descrição de uma imagem, sem acrescentar nada. "
                 "Mantenha nomes próprios e textos que aparecem na imagem como estão.")
_ENGLISH_WORDS = frozenset("the a an is are of with and in on this there image shows it its to has".split())
_PORTUGUESE_WORDS = frozenset("o a os as um uma de do da dos das com e em no na é são há imagem mostra que para".split())


def looks_english(text: str) -> bool:
    """Se a resposta do modelo visual veio em inglês, contando palavras comuns de cada língua."""
    words = re.findall(r"[a-zà-ú]+", text.lower())
    english = sum(word in _ENGLISH_WORDS for word in words)
    portuguese = sum(word in _PORTUGUESE_WORDS and word not in _ENGLISH_WORDS for word in words)
    return english >= 3 and english > portuguese * 2


def translate(text: str, task: str) -> str:
    """Traduz com o modelo principal; se ele falhar, devolve o original, avisando a língua."""
    from core import llm

    try:
        translated = llm.complete([{"role": "system", "content": task}, {"role": "user", "content": text}],
                                  num_predict=min(600, 40 + len(text) // 2))
    except llm.LLMError:
        translated = ""
    if translated:
        return translated
    return text if task == TO_ENGLISH else f"(em inglês, não consegui traduzir) {text}"

class VisionSkill(Skill):
    """
    Controlador para leitura, extração de texto (OCR) e descrição de imagens locais.
    """

    SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".gif"}
    TESSERACT_BIN = shutil.which("tesseract") or "/usr/bin/tesseract"
    MAX_BATCH_IMAGES = 5
    SCRATCH_DIR = SCRATCH_DIR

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
            str: Resumo funcional para OCR, contagem e interpretação de imagens individuais ou em lote.
        """
        return (
            "Lê, analisa e extrai texto de imagens locais (.png, .jpg, .webp, .bmp). "
            "Suporta análise de arquivo individual ou varredura de múltiplos prints/fotos em uma pasta, "
            "informando a quantidade total e interpretando o conteúdo de cada uma em etapas."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('auto', 'ocr', 'describe', 'batch'), path e prompt.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["auto", "ocr", "describe", "batch"],
                    "description": (
                        "Ação: 'auto' (detecta automaticamente), 'batch' (analisa todas as imagens de uma pasta), "
                        "'ocr' (extrai texto de prints) ou 'describe' (descreve a imagem visualmente)."
                    ),
                },
                "path": {
                    "type": "string",
                    "description": "Imagem ou pasta de imagens, ex.: '~/Imagens/foto.png'.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Pergunta ou instrução específica sobre as imagens (opcional).",
                },
            },
            "required": ["path"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a interpretação da imagem individual ou varredura em lote com contagem e cache temporário.

        Args:
            **kwargs: Dicionário contendo 'path', 'action' e 'prompt'.

        Returns:
            str: Relatório com total de imagens, contexto e texto extraído de cada uma.
        """
        raw_path = kwargs.get("path", "")
        action = kwargs.get("action", "auto").lower()
        user_prompt = kwargs.get("prompt", "").strip()

        if not raw_path:
            return "Erro: Nenhum caminho de imagem ou diretório foi especificado."

        p = Path(raw_path).expanduser().resolve()
        if not p.exists():
            if p.parent.exists() and p.parent.is_dir() and p.parent != Path.home():
                p = p.parent
            else:
                return f"Erro: Caminho não encontrado: '{raw_path}'."

        # Se for um diretório (ou action='batch'), executa análise multi-imagem em lote
        if p.is_dir():
            return self._execute_batch(p, user_prompt)

        # Se for um arquivo individual
        if p.is_file():
            if p.suffix.lower() not in self.SUPPORTED_EXTS:
                return f"Erro: O arquivo '{p.name}' não é um formato de imagem suportado."
            return self._execute_single(p, action, user_prompt)

        return f"Erro: Caminho inválido: '{raw_path}'."

    def _execute_batch(self, dir_path: Path, prompt: str) -> str:
        """
        Processa todas as imagens encontradas em uma pasta de forma segura, mantendo cache em rascunho temporário.

        Args:
            dir_path: Diretório a ser varrido.
            prompt: Pergunta ou instrução do usuário.

        Returns:
            str: Relatório estruturado com contagem e análise individual de cada imagem.
        """
        images: List[Path] = []
        for ext in self.SUPPORTED_EXTS:
            images.extend(dir_path.glob(f"*{ext}"))
            images.extend(dir_path.glob(f"*{ext.upper()}"))

        if not images:
            return f"Nenhuma imagem suportada foi encontrada na pasta '{dir_path.name}'."

        # Ordena da mais recente para a mais antiga
        images.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        total_found = len(images)
        batch_to_process = images[: self.MAX_BATCH_IMAGES]

        self.SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        results = [
            f"📸 Varredura de Imagens na Pasta '{dir_path.name}':",
            f"• Total de imagens encontradas: {total_found} arquivo(s)",
            f"• Analisando as {len(batch_to_process)} imagens mais recentes em ordem cronológica:\n",
        ]

        from datetime import datetime

        for idx, img in enumerate(batch_to_process, 1):
            mtime_str = datetime.fromtimestamp(img.stat().st_mtime).strftime("%H:%M:%S")
            size_kb = max(1, img.stat().st_size // 1024)
            ocr_text = self._run_ocr(img)
            context = self._infer_context(ocr_text, img.name)

            # Salva o texto bruto integral na pasta temporária de rascunhos para economizar tokens
            scratch_file = self.SCRATCH_DIR / f"ocr_{img.stem}.txt"
            try:
                scratch_file.write_text(ocr_text, encoding="utf-8")
            except Exception:
                pass

            # Amostra condensada para o LLM
            lines = [l.strip() for l in ocr_text.splitlines() if l.strip()]
            sample_preview = " | ".join(lines[:4]) if lines else "Sem texto legível."
            if len(sample_preview) > 220:
                sample_preview = sample_preview[:220] + "..."

            results.append(
                f"[{idx}/{len(batch_to_process)}] Arquivo: '{img.name}' ({mtime_str}, {size_kb} KB)\n"
                f"   • Contexto Visual: {context}\n"
                f"   • Conteúdo identificado: {sample_preview}\n"
            )

        if total_found > self.MAX_BATCH_IMAGES:
            results.append(f"... e mais {total_found - self.MAX_BATCH_IMAGES} imagem(ns) antigas não inclusas neste lote.")

        results.append(
            "\nOrientações para o Assistente: Responda informando a quantidade total de imagens encontradas, "
            "descreva o que cada uma delas representa em etapas cronológicas e explique o contexto do que o usuário estava fazendo."
        )

        res_text = "\n".join(results)
        try:
            from memory.active_context import active_context
            active_context.set_active_document(
                name=f"Varredura de Imagens ({dir_path.name})",
                path=str(dir_path),
                doc_type="ocr_batch",
                full_text=res_text,
            )
        except Exception:
            pass

        return res_text

    def _execute_single(self, img_path: Path, action: str, prompt: str) -> str:
        """Processa um arquivo individual de imagem."""
        if action == "auto":
            text_keywords = {"ler", "texto", "escrito", "diz", "print", "código", "erro", "ocr", "conteúdo"}
            has_text_intent = any(k in prompt.lower() for k in text_keywords)
            action = "ocr" if has_text_intent or not prompt else "describe"

        if action == "ocr" or not self._find_available_vlm():
            ocr_text = self._run_ocr(img_path)
            if not ocr_text.strip():
                return f"Nenhum texto legível foi detectado na imagem '{img_path.name}'."
            context_hint = self._infer_context(ocr_text, img_path.name)
            res_str = (
                f"Análise da Imagem '{img_path.name}':\n"
                f"• Tipo/Contexto detectado: {context_hint}\n"
                f"• Texto extraído da imagem:\n"
                f"\"\"\"\n{ocr_text.strip()[:2000]}\n\"\"\"\n\n"
                f"Orientações para o Assistente: Não copie o texto acima de forma crua. "
                f"Interprete o que essa imagem representa e explique seu significado."
            )
            try:
                from memory.active_context import active_context
                active_context.set_active_document(
                    name=img_path.name,
                    path=str(img_path),
                    doc_type="ocr",
                    full_text=ocr_text,
                )
            except Exception:
                pass
            return res_str

        return self._run_vlm(img_path, prompt, "")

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
        if any(w in lower for w in ["konsole", "terminal", "bash", "zsh", "prompt", "assistente", "kepler", "cachyos", "arch"]):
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
            from skills.document import finder
            found, problem = finder.locate(raw_path, frozenset(self.SUPPORTED_EXTS))
            if not problem:
                p = found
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
        # O moondream só entende e responde em inglês: a pergunta vai traduzida, e a resposta volta traduzida
        if vlm_model and vlm_model.lower().startswith(ENGLISH_ONLY_MODELS):
            effective_prompt = translate(prompt, TO_ENGLISH) if prompt else "Describe this image in detail."

        if not vlm_model:
            # Fallback transparente para OCR
            ocr_text = self._run_ocr(img_path)
            res = (
                f"{resolve_info}Análise da Imagem '{img_path.name}':\n"
                f"[Modo OCR rápido ativado — Nenhum modelo VLM (ex: qwen2.5vl) encontrado no Ollama local]\n\n"
            )
            if ocr_text.strip():
                res += f"Texto detectado na imagem:\n{ocr_text.strip()}"
            else:
                res += "Nenhum texto legível encontrado. Para descrever fotografias ou cenas visuais sem texto, instale um modelo multimodal (ex: 'ollama pull qwen2.5vl:3b')."
            return res

        # Prepara a imagem otimizada para envio em Base64
        b64_img = self._prepare_image_base64(img_path)
        if not b64_img:
            return f"Erro ao converter imagem '{img_path.name}' para processamento."

        try:
            # Executa com keep_alive: 0 via chat API para liberar a RAM imediatamente após a resposta
            chat_payload = {
                "model": vlm_model,
                "messages": [
                    {
                        "role": "user",
                        "content": effective_prompt,
                        "images": [b64_img],
                    }
                ],
                "stream": False,
                "keep_alive": 0,
            }
            resp = requests.post(config.OLLAMA_URL, json=chat_payload, timeout=60)
            if resp.status_code == 200:
                answer = resp.json().get("message", {}).get("content", "").strip()
                if answer and looks_english(answer):
                    answer = translate(answer, TO_PORTUGUESE)
                if answer:
                    return f"{resolve_info}Análise Visual ({vlm_model}) de '{img_path.name}':\n{answer}"
        except Exception:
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
            res = requests.get(f"{config.OLLAMA_BASE}/api/tags", timeout=3)
            if res.status_code == 200:
                models = [m.get("name", "") for m in res.json().get("models", [])]
                # Ordem de preferência: os melhores e que falam português primeiro; moondream é o último recurso.
                # (qwen2.5vl é a tag do Ollama; qwen2.5-vl cobre quem apelidou o modelo com hífen.)
                for vlm in ["qwen2.5vl", "qwen2.5-vl", "minicpm-v", "llava-phi3", "llava", "moondream"]:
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
