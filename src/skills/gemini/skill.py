"""
Skill de Consulta ao Google Gemini.

Dois caminhos:
1. 'ask' usa a API oficial, com a chave da pessoa (ambiente, KWallet, ~/.voice_assistant/gemini.key ou .env).
   Sem chave, não consulta: automatizar a página do Gemini contraria os termos de uso do Google.
2. 'open' abre a página na tela, com a pergunta copiada para a área de transferência.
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
from skills.chromium import find_chromium
from skills.guardrails import audit_log

# Pasta do projeto (src/skills/gemini/skill.py → quatro níveis acima)
PROJECT_DIR = Path(__file__).resolve().parents[3]


NO_KEY = (
    "Para perguntar ao Gemini, preciso de uma chave gratuita do Google AI Studio "
    "(aistudio.google.com/apikey): guarde com /chave gemini <chave> ou em Configurações → Quem responde. "
    "Sem chave, posso abrir o Gemini na tela com a pergunta copiada: peça \"abra o Gemini\"."
)


class GeminiSkill(Skill):
    """
    Consultor sênior via Google Gemini (API oficial com a chave da pessoa, ou a página aberta na tela).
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
        return NO_KEY

    def has_key(self) -> bool:
        return bool(self._get_api_key())

    def _get_api_key(self) -> Optional[str]:
        """Recupera a chave da API do Gemini do ambiente, do KWallet, de ~/.voice_assistant/gemini.key ou do .env."""
        # 1. Variável de ambiente ou KWallet (onde Configurações → Quem responde guarda)
        from core import cloud

        key = cloud.key("gemini")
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

        # Primeiro o modelo pedido em GEMINI_MODEL, depois o escolhido para o cérebro na nuvem (que se atualiza quando
        # o Google tira um modelo do ar) e por fim os nomes de reserva
        from core import cloud

        wanted = os.environ.get("GEMINI_MODEL", "").strip()
        models = list(dict.fromkeys(m for m in (wanted, cloud.model("gemini"), *self.API_MODELS) if m))
        problem = "não foi possível falar com a API do Gemini. Verifique sua conexão com a internet"
        # O erro mostrado é o primeiro que não seja "modelo inexistente": um 404 do último nome de reserva não pode
        # esconder que a conexão caiu ou demorou demais na primeira tentativa
        first_problem = ""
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
                first_problem = first_problem or problem
                continue
            try:
                data = resp.json()
            except ValueError:
                problem = f"a API do Gemini respondeu algo inválido (HTTP {resp.status_code})"
                first_problem = first_problem or problem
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
                first_problem = first_problem or problem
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

        return f"Erro: {first_problem or problem}."

    def _open_in_chromium(self, prompt: str) -> str:
        """
        Abre o Gemini no Chromium com o prompt já copiado para o clipboard do usuário.
        """
        # Copia o prompt para a área de transferência Wayland (wl-copy)
        self._copy_to_clipboard(prompt)

        # Lança Chromium
        gemini_url = "https://gemini.google.com/app"
        try:
            browser = find_chromium()
            if browser:
                cmd = [browser, f"--app={gemini_url}"]
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.Popen(["xdg-open", gemini_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            # Notificação no desktop
            from core import notifications

            notifications.send("Gemini aberto no navegador", "A pergunta já está copiada: cole com Ctrl+V.", transient=True)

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
