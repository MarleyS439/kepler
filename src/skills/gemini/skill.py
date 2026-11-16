"""
Skill de Consulta ao Google Gemini (API de Alta Velocidade + Integração com Chromium).

Permite ao assistente consultar o modelo Google Gemini diretamente na nuvem
para obter respostas objetivas, avançadas e de alta precisão quando o modelo local
não puder determinar uma resposta ou quando o usuário solicitar expressamente.

Suporta:
1. Consulta direta via API REST do Gemini (gemini-2.0-flash / gemini-1.5-flash)
   quando houver GEMINI_API_KEY configurada (no ambiente, .env ou ~/.voice_assistant/gemini.key).
2. Lançamento rápido no navegador Chromium em 'https://gemini.google.com/app'
   com o prompt objetivo copiado automaticamente para a área de transferência (clipboard).
"""

import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional
import requests

from skills.base import Skill
from config.paths import BASE_DIR


class GeminiSkill(Skill):
    """
    Consultor sênior via Google Gemini (API de alta velocidade ou interface web via Chromium).
    """

    KEY_FILE: Path = BASE_DIR / "gemini.key"
    API_MODELS = ["gemini-2.0-flash", "gemini-1.5-flash"]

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

        # Ação 'ask'
        api_key = self._get_api_key()
        if api_key:
            return self._query_gemini_api(prompt, api_key, style=style)

        # Sem API key: executa o fallback elegante via Chromium
        return self._fallback_chromium_flow(prompt)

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
            except Exception:
                pass

        # 3. Arquivo .env local
        env_file = Path(".env")
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    if line.startswith("GEMINI_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass

        return None

    def _query_gemini_api(self, prompt: str, api_key: str, style: str = "direto") -> str:
        """
        Envia a consulta via REST para a API oficial do Google Gemini com prompt estrito de objetividade.
        """
        system_instruction = (
            "Você é um consultor técnico sênior para o assistente local Jarvis no Linux. "
            "Responda estritamente de forma direta, concisa, objetiva e factual. "
            "PROIBIDO usar introduções vazias, saudações repetitivas ou rodeios. "
            "Vá direto ao ponto central na primeira frase. "
            "Não utilize formatação com asteriscos duplos (**)."
        )
        if style == "direto":
            system_instruction += " Mantenha a resposta em no máximo 2 ou 3 frases claras e objetivas."

        user_content = f"{prompt}"

        for model_name in self.API_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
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
                resp = requests.post(url, json=payload, timeout=20)
                if resp.status_code == 200:
                    data = resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        raw_text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "").strip()
                        if raw_text:
                            # Remove marcadores ** de negrito
                            cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", raw_text).replace("**", "")
                            return f"✨ Gemini ({model_name}):\n{cleaned}"
                elif resp.status_code in (400, 403):
                    # Erro de chave inválida
                    err_msg = resp.json().get("error", {}).get("message", "Chave inválida.")
                    return f"Erro na API do Gemini: {err_msg}. Verifique a GEMINI_API_KEY."
            except Exception as e:
                continue

        return "Não foi possível obter resposta da API do Gemini no momento. Verifique sua conexão com a internet."

    def _open_in_chromium(self, prompt: str) -> str:
        """
        Abre o Gemini no Chromium com o prompt já copiado para o clipboard do usuário.
        """
        # Copia o prompt para a área de transferência Wayland (wl-copy)
        self._copy_to_clipboard(prompt)

        # Lança Chromium
        gemini_url = "https://gemini.google.com/app"
        try:
            if shutil.which("chromium"):
                cmd = ["chromium", f"--app={gemini_url}"]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["xdg-open", gemini_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            # Notificação no desktop
            if shutil.which("notify-send"):
                subprocess.run(
                    ["notify-send", "-a", "Jarvis", "-i", "chromium", "Gemini Aberto no Chromium", "O prompt já foi copiado para a sua área de transferência (Ctrl+V)!"],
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

    def _fallback_chromium_flow(self, prompt: str) -> str:
        """
        Fluxo quando não há API Key: abre no Chromium e explica como ativar a API direta.
        """
        open_msg = self._open_in_chromium(prompt)
        tip = (
            f"\n\n💡 Dica de Autonomia Direta:\n"
            f"Para que eu consulte o Gemini e fale a resposta diretamente no terminal sem abrir o navegador, "
            f"adicione sua chave gratuita do Google AI Studio em:\n"
            f"  echo 'SUA_CHAVE_AQUI' > ~/.voice_assistant/gemini.key"
        )
        return open_msg + tip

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
