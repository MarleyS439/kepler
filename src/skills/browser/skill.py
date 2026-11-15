import json
import re
import subprocess
import urllib.parse
from bs4 import BeautifulSoup
import requests
from skills.base import Skill


class BrowserSkill(Skill):
    @property
    def name(self) -> str:
        return "browser"

    @property
    def description(self) -> str:
        return (
            "Acessa a internet via Chromium headless: realiza pesquisas na web "
            "ou visita páginas e URLs diretamente para extrair conteúdo atualizado."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["search", "visit"],
                    "description": "Ação a executar: 'search' para pesquisar na web ou 'visit' para abrir uma URL específica.",
                },
                "query": {
                    "type": "string",
                    "description": "Termo de busca quando a ação for 'search'.",
                },
                "url": {
                    "type": "string",
                    "description": "URL completa quando a ação for 'visit'.",
                },
            },
            "required": ["action"],
        }

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "search")
        if action == "visit" or kwargs.get("url"):
            url = kwargs.get("url") or kwargs.get("query")
            return self._visit_url(url)
        else:
            query = kwargs.get("query") or kwargs.get("url", "")
            return self._search_web(query)

    def _visit_url(self, url: str) -> str:
        if not url:
            return "Erro: Nenhuma URL fornecida."
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url

        cmd = [
            "chromium",
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--dump-dom",
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if proc.returncode != 0:
                return f"Falha ao carregar a página {url} via Chromium: {proc.stderr[:150]}"

            soup = BeautifulSoup(proc.stdout, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "svg", "aside"]):
                tag.decompose()

            title = soup.title.string.strip() if soup.title and soup.title.string else url
            text = " ".join(soup.stripped_strings)
            if len(text) > 2500:
                text = text[:2500] + "... [conteúdo truncado]"

            return f"Título da Página: {title}\nConteúdo Extraído:\n{text}"
        except subprocess.TimeoutExpired:
            return f"Tempo esgotado ao tentar acessar {url} via Chromium headless."
        except Exception as e:
            return f"Erro ao acessar {url}: {e}"

    def _search_web(self, query: str) -> str:
        if not query:
            return "Erro: Nenhuma busca informada."

        try:
            # 1. Tenta API do DuckDuckGo para resumos diretos
            ddg_api = f"https://api.duckduckgo.com/?q={urllib.parse.quote_plus(query)}&format=json&no_html=1&skip_disambig=1"
            resp = requests.get(ddg_api, timeout=8, headers={"User-Agent": "VoiceAssistant/1.0"}).json()
            abstract = resp.get("AbstractText", "")
            if abstract:
                return f"Resultado para '{query}':\n{abstract}"

            # 2. Busca na Wikipédia em português
            wiki_api = f"https://pt.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(query)}"
            wiki_resp = requests.get(wiki_api, timeout=8, headers={"User-Agent": "VoiceAssistant/1.0"})
            if wiki_resp.status_code == 200:
                data = wiki_resp.json()
                extract = data.get("extract", "")
                if extract:
                    return f"Resultado (Wikipédia) para '{query}':\n{extract}"

            # 3. Visita de busca via Chromium Headless
            search_url = f"https://pt.wikipedia.org/wiki/{urllib.parse.quote(query)}"
            return self._visit_url(search_url)
        except Exception as e:
            return f"Erro na pesquisa web: {e}"
