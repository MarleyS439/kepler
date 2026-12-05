"""
Skill de Consulta ao Google Gemini.

Três caminhos:
1. API REST, se houver GEMINI_API_KEY (ambiente, .env ou ~/.voice_assistant/gemini.key). É o mais rápido.
2. Sem chave, a página do Gemini em um Chromium headless (ver headless.py).
3. 'open' abre a página na tela, com a pergunta copiada para a área de transferência.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional
import requests

from config import config
from config.paths import BASE_DIR
from skills.base import Skill
from skills.gemini import headless
from skills.guardrails import audit_log

# Pasta do projeto (src/skills/gemini/skill.py → quatro níveis acima)
PROJECT_DIR = Path(__file__).resolve().parents[3]


class GeminiSkill(Skill):
    """
    Consultor sênior via Google Gemini (API de alta velocidade ou interface web via Chromium).
    """

    direct_actions = frozenset({"*"})

    KEY_FILE: Path = BASE_DIR / "gemini.key"
    MAX_PROMPT = 4000
    # O apelido acompanha a versão atual do Flash; os modelos com número saem do ar com o tempo.
    # GEMINI_MODEL escolhe outro, que é tentado primeiro.
    API_MODELS = ["gemini-flash-latest", "gemini-2.5-flash"]

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'gemini'
        """
        return "gemini"

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para consulta ao Gemini.
        """
        return (
            "Consulta o Google Gemini para obter respostas objetivas, análises aprofundadas ou raciocínio complexo: "
            "use action='ask' com 'prompt' para consultar diretamente e obter uma resposta enxuta e factual no terminal, "
            "ou action='open' para abrir a interface web do Gemini no Chromium com o prompt já engatilhado no clipboard."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('ask', 'open'), prompt e style.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["ask", "open"],
                    "description": "Ação: 'ask' para consultar e receber resposta direta no terminal, ou 'open' para abrir o Gemini no Chromium.",
                },
                "prompt": {
                    "type": "string",
                    "description": "Pergunta, dúvida ou instrução técnica a ser enviada ao Gemini.",
                },
                "style": {
                    "type": "string",
                    "enum": ["direto", "detalhado"],
                    "description": "Estilo da resposta: 'direto' (padrão, conciso de 1-3 frases) ou 'detalhado' (análise completa).",
                },
            },
            "required": ["prompt"],
        }

    def execute(self, **kwargs: Any) -> str:
        """
        Executa a consulta ao Gemini ou abertura no Chromium.

        Args:
            **kwargs: Dicionário contendo 'action', 'prompt' e 'style'.

        Returns:
            str: Resposta do Gemini ou status de abertura no navegador.
        """
        action = kwargs.get("action", "ask").lower()
        prompt = kwargs.get("prompt", "").strip()
        style = kwargs.get("style", "direto").lower()

        if not prompt:
            return "Erro: Forneça a pergunta ou prompt a ser consultado no Gemini."

        if action == "open":
            return self._open_in_chromium(prompt)

        prompt = prompt[:self.MAX_PROMPT]
        audit_log("gemini", "ask", prompt, "SENT")
        api_key = self._get_api_key()
        if api_key:
            return self._query_gemini_api(prompt, api_key, style=style)
        return self._query_page(prompt, style)

    def _query_page(self, prompt: str, style: str) -> str:
        """Consulta a página do Gemini em segundo plano."""
        size = "em no máximo 3 frases" if style == "direto" else "com os detalhes necessários"
        try:
            answer = headless.ask(f"Responda em português do Brasil, {size}, sem introdução:\n{prompt}")
        except headless.GeminiPageError as exc:
            return (
                f"Erro ao consultar o Gemini: {exc} Você pode pedir \"abra o Gemini\" para usá-lo na tela, ou salvar "
                f"uma chave gratuita do Google AI Studio em {self.KEY_FILE}."
            )
        return f"✨ Gemini:\n{answer}"

    def _get_api_key(self) -> Optional[str]:
        """Recupera a chave da API do Gemini do ambiente, .env ou ~/.voice_assistant/gemini.key."""
        # 1. Variável de ambiente
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if key:
            return key

        # 2. Arquivo ~/.voice_assistant/gemini.key
        if self.KEY_FILE.exists():
            try:
                content = self.KEY_FILE.read_text(encoding="utf-8").strip()
                if content:
                    return content
            except (OSError, UnicodeDecodeError):
                pass

        # 3. Arquivo .env do projeto (e não o da pasta em que o terminal está, que pode ser de outro projeto)
        env_file = PROJECT_DIR / ".env"
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    if line.startswith("GEMINI_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'") or None
            except (OSError, UnicodeDecodeError):
                pass

        return None

    def _query_gemini_api(self, prompt: str, api_key: str, style: str = "direto") -> str:
        """
        Envia a consulta via REST para a API oficial do Google Gemini com prompt estrito de objetividade.
        """
        system_instruction = (
            "Você é um consultor técnico sênior para um assistente local no Linux. "
            "Responda estritamente de forma direta, concisa, objetiva e factual. "
            "PROIBIDO usar introduções vazias, saudações repetitivas ou rodeios. "
            "Vá direto ao ponto central na primeira frase. "
            + (
                # A janela do KDE mostra Markdown; o terminal e a voz ficam melhores sem marcação
                "Pode usar Markdown simples (listas, **negrito** e `código`), sem HTML nem imagens."
                if config.RICH_REPLIES else
                "Não utilize formatação com asteriscos duplos (**)."
            )
        )
        if style == "direto":
            system_instruction += " Mantenha a resposta em no máximo 2 ou 3 frases claras e objetivas."

        user_content = f"{prompt}"

        wanted = os.environ.get("GEMINI_MODEL", "").strip()
        models = [wanted] + [m for m in self.API_MODELS if m != wanted] if wanted else self.API_MODELS
        problem = "não foi possível falar com a API do Gemini. Verifique sua conexão com a internet"
        for model_name in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            payload = {
                "contents": [
                    {
                        "role": "user",
                        "parts": [{"text": f"[Instrução do Sistema]: {system_instruction}\n\n[Pergunta do Usuário]: {user_content}"}],
                    }
                ],
                "generationConfig": {
                    "temperature": 0.2,
                    "maxOutputTokens": 600 if style == "direto" else 1500,
                },
            }

            try:
                resp = requests.post(url, json=payload, headers={"x-goog-api-key": api_key}, timeout=20)
            except requests.exceptions.RequestException as exc:
                problem = f"falha de conexão com a API do Gemini ({type(exc).__name__})"
                continue
            try:
                data = resp.json()
            except ValueError:
                problem = f"a API do Gemini respondeu algo inválido (HTTP {resp.status_code})"
                continue
            message = (data.get("error") or {}).get("message", "") if isinstance(data, dict) else ""
            if resp.status_code in (400, 401, 403):
                # A chave é a mesma para todos os modelos: não adianta tentar o próximo
                return f"Erro na API do Gemini: {message or 'chave recusada'}. Verifique a GEMINI_API_KEY."
            if resp.status_code == 429:
                return "Erro: a cota gratuita da API do Gemini acabou por agora. Tente de novo mais tarde."
            if resp.status_code == 404:
                # Modelo fora do ar ou com outro nome: tenta o seguinte
                problem = f"o modelo {model_name} não está disponível na API"
                continue
            if resp.status_code != 200:
                problem = f"a API do Gemini recusou o pedido (HTTP {resp.status_code}{': ' + message if message else ''})"
                continue
            candidates = data.get("candidates") or []
            parts = (candidates[0].get("content") or {}).get("parts") or [{}] if candidates else [{}]
            raw_text = "".join(str(part.get("text") or "") for part in parts).strip()
            if not raw_text:
                reason = candidates[0].get("finishReason", "") if candidates else (data.get("promptFeedback") or {}).get("blockReason", "")
                problem = f"o Gemini não devolveu texto{f' ({reason})' if reason else ''}"
                continue
            # Remove marcadores ** de negrito, menos na janela, que mostra Markdown
            cleaned = raw_text if config.RICH_REPLIES else re.sub(r"\*\*([^*]+)\*\*", r"\1", raw_text).replace("**", "")
            return f"✨ Gemini ({model_name}):\n{cleaned}"

        return f"Erro: {problem}."

    def _open_in_chromium(self, prompt: str) -> str:
        """
        Abre o Gemini no Chromium com o prompt já copiado para o clipboard do usuário.
        """
        # Copia o prompt para a área de transferência Wayland (wl-copy)
        self._copy_to_clipboard(prompt)

        # Lança Chromium
        gemini_url = "https://gemini.google.com/app"
        try:
            browser = headless.find_chromium()
            if browser:
                cmd = [browser, f"--app={gemini_url}"]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["xdg-open", gemini_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            # Notificação no desktop
            if shutil.which("notify-send"):
                subprocess.run(
                    ["notify-send", "-a", config.ASSISTANT_NAME, "-i", "chromium", "Gemini Aberto no Chromium", "O prompt já foi copiado para a sua área de transferência (Ctrl+V)!"],
                    timeout=3
                )

            return (
                f"🌐 Gemini aberto no Chromium!\n"
                f"• URL: {gemini_url}\n"
                f"• Prompt copiado no Clipboard: \"{prompt}\"\n"
                f"• Basta pressionar Ctrl+V no campo de mensagem do Gemini."
            )
        except Exception as e:
            return f"Erro ao abrir Chromium com Gemini: {e}"

    def _copy_to_clipboard(self, text: str) -> None:
        """Copia texto para a área de transferência do Linux (wl-copy ou xclip)."""
        if shutil.which("wl-copy"):
            try:
                subprocess.run(["wl-copy"], input=text, text=True, check=True, timeout=3)
                return
            except Exception:
                pass
        if shutil.which("xclip"):
            try:
                subprocess.run(["xclip", "-selection", "clipboard"], input=text, text=True, check=True, timeout=3)
                return
            except Exception:
                pass
