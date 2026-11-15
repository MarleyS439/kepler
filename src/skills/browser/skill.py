import json
import re
import subprocess
import urllib.parse
import requests
from bs4 import BeautifulSoup
from skills.base import Skill


class BrowserSkill(Skill):
    @property
    def name(self) -> str:
        return "browser"

    @property
    def description(self) -> str:
        return (
            "Pesquisa e navega na internet via Chromium headless e múltiplos motores de busca "
            "(Bing, Google, DuckDuckGo, Yahoo). Permite buscar qualquer assunto ou visitar URLs diretamente."
        )

    @property
    def parameters(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["search", "visit"],
                    "description": "Ação: 'search' para pesquisar na web ou 'visit' para abrir e ler uma URL específica.",
                },
                "query": {
                    "type": "string",
                    "description": "Termo ou pergunta a ser pesquisada na internet.",
                },
                "url": {
                    "type": "string",
                    "description": "URL completa para visitar (quando action for 'visit').",
                },
                "engine": {
                    "type": "string",
                    "enum": ["auto", "bing", "google", "duckduckgo", "yahoo"],
                    "description": "Motor de busca a utilizar. Padrão: 'auto' (usa Bing/Yahoo/Google com fallback automático).",
                },
                "lang": {
                    "type": "string",
                    "enum": ["pt", "en"],
                    "description": "Idioma da pesquisa ('pt' para português ou 'en' para inglês). Padrão: 'pt'.",
                },
            },
            "required": ["action"],
        }

    def _clean_query(self, query: str) -> str:
        """Limpa parâmetros espúrios que o LLM ou o usuário possam ter colado no query (ex: a=como fazer...)."""
        if not query:
            return ""
        # Remove prefixos como 'a=', 'q=', 'search=', etc.
        query = re.sub(r"^(?:a|q|query|search|termo)\s*=\s*", "", query, flags=re.IGNORECASE)
        # Remove pontuações desnecessárias no início ou fim
        return query.strip().strip("'\"")

    def execute(self, **kwargs) -> str:
        action = kwargs.get("action", "search")
        if action == "visit" or kwargs.get("url"):
            url = kwargs.get("url") or kwargs.get("query")
            return self._visit_url(url)
        else:
            raw_query = kwargs.get("query") or kwargs.get("url", "")
            query = self._clean_query(raw_query)
            engine = kwargs.get("engine", "auto").lower()
            lang = kwargs.get("lang", "pt").lower()
            return self._multi_search(query, engine=engine, lang=lang)

    def _visit_url(self, url: str) -> str:
        """Visita qualquer URL usando Chromium Headless e extrai o texto do DOM."""
        if not url:
            return "Erro: Nenhuma URL fornecida."
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url

        cmd = [
            "chromium",
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-software-rasterizer",
            "--disable-extensions",
            "--dump-dom",
            url,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if proc.returncode != 0:
                return f"Falha ao carregar {url} via Chromium: {proc.stderr[:150]}"

            soup = BeautifulSoup(proc.stdout, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "svg", "aside"]):
                tag.decompose()

            title = soup.title.string.strip() if soup.title and soup.title.string else url
            text = " ".join(soup.stripped_strings)
            if len(text) > 2500:
                text = text[:2500] + "... [conteúdo truncado]"

            return f"Título da Página: {title}\nConteúdo Extraído:\n{text}"
        except subprocess.TimeoutExpired:
            return f"Tempo limite esgotado ao acessar {url} via Chromium headless."
        except Exception as e:
            return f"Erro ao acessar {url}: {e}"

    def _multi_search(self, query: str, engine: str = "auto", lang: str = "pt") -> str:
        if not query:
            return "Erro: Nenhum termo de busca fornecido."

        results = []
        engine_used = ""

        # Mapeia tentativa de motores
        if engine == "bing":
            results = self._search_bing(query, lang)
            engine_used = "Bing"
        elif engine == "yahoo":
            results = self._search_yahoo(query, lang)
            engine_used = "Yahoo"
        elif engine == "google":
            results = self._search_google(query, lang)
            engine_used = "Google"
        elif engine == "duckduckgo":
            results = self._search_duckduckgo(query, lang)
            engine_used = "DuckDuckGo"
        else:
            # Modo AUTO: DuckDuckGo em primeiro (mais assertivo para frases naturais/receitas/notícias), seguido de Bing, Yahoo e Google
            for eng_name, eng_func in [
                ("DuckDuckGo", self._search_duckduckgo),
                ("Bing", self._search_bing),
                ("Yahoo", self._search_yahoo),
                ("Google", self._search_google),
            ]:
                try:
                    res = eng_func(query, lang)
                    if res:
                        results = res
                        engine_used = eng_name
                        break
                except Exception:
                    continue

        if not results:
            return f"Não foram encontrados resultados relevantes na internet para '{query}'."

        formatted = [f"Resultados da pesquisa na web para '{query}' (via {engine_used}):\n"]
        for idx, r in enumerate(results[:5], 1):
            formatted.append(f"{idx}. {r['title']}")
            if r.get("snippet"):
                formatted.append(f"   {r['snippet']}")
            if r.get("url"):
                formatted.append(f"   Link: {r['url']}")

        return "\n".join(formatted)

    def _search_duckduckgo(self, query: str, lang: str = "pt") -> list:
        """Busca no DuckDuckGo via parsing HTML direto (ultra-rápido, sem dependências ou bloqueios)."""
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7" if lang == "pt" else "en-US,en;q=0.9",
        }
        try:
            r = requests.get(url, headers=headers, timeout=8)
            if r.status_code != 200:
                return []
            soup = BeautifulSoup(r.text, "html.parser")
            items = []
            for res in soup.select(".result")[:5]:
                t = res.select_one(".result__title")
                s = res.select_one(".result__snippet")
                a = t.find("a") if t else None
                if t and a:
                    title = t.get_text(strip=True)
                    snippet = s.get_text(strip=True) if s else ""
                    raw_href = a.get("href", "")
                    clean_url = raw_href
                    if "uddg=" in raw_href:
                        m = re.search(r"uddg=([^&]+)", raw_href)
                        if m:
                            clean_url = urllib.parse.unquote(m.group(1))
                    items.append({"title": title, "snippet": snippet, "url": clean_url})
            return items
        except Exception:
            return []

    def _search_bing(self, query: str, lang: str = "pt") -> list:
        lang_param = "pt-br" if lang == "pt" else "en-us"
        url = f"https://www.bing.com/search?q={urllib.parse.quote_plus(query)}&setlang={lang_param}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7" if lang == "pt" else "en-US,en;q=0.9",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if r.status_code != 200:
            return []

        soup = BeautifulSoup(r.text, "html.parser")
        items = []
        for li in soup.select("li.b_algo"):
            h2 = li.select_one("h2")
            p = li.select_one(".b_caption p") or li.select_one("p")
            a = h2.find("a") if h2 else None
            if h2:
                title = h2.get_text(strip=True)
                snippet = p.get_text(strip=True) if p else ""
                link = a.get("href") if a else ""
                items.append({"title": title, "snippet": snippet, "url": link})
        return items

    def _search_yahoo(self, query: str, lang: str = "pt") -> list:
        base = "https://br.search.yahoo.com/search" if lang == "pt" else "https://search.yahoo.com/search"
        url = f"{base}?p={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7" if lang == "pt" else "en-US,en;q=0.9",
        }
        r = requests.get(url, headers=headers, timeout=8)
        if r.status_code != 200:
            return []

        soup = BeautifulSoup(r.text, "html.parser")
        items = []
        for div in soup.select("div.algo"):
            h3 = div.select_one("h3.title")
            p = div.select_one("div.compText") or div.select_one("p")
            a = h3.find("a") if h3 else None
            if h3:
                title = h3.get_text(strip=True)
                snippet = p.get_text(strip=True) if p else ""
                link = a.get("href") if a else ""
                items.append({"title": title, "snippet": snippet, "url": link})
        return items

    def _search_duckduckgo(self, query: str, lang: str = "pt") -> list:
        try:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            with DDGS() as ddgs:
                region = "br-pt" if lang == "pt" else "us-en"
                res = list(ddgs.text(query, region=region, max_results=5))
                return [{"title": r.get("title", ""), "snippet": r.get("body", ""), "url": r.get("href", "")} for r in res]
        except Exception:
            # Fallback para Instant Answer API
            api_url = f"https://api.duckduckgo.com/?q={urllib.parse.quote_plus(query)}&format=json&no_html=1"
            resp = requests.get(api_url, timeout=6).json()
            abstract = resp.get("AbstractText", "")
            if abstract:
                return [{"title": query, "snippet": abstract, "url": resp.get("AbstractURL", "")}]
            return []

    def _search_google(self, query: str, lang: str = "pt") -> list:
        hl = "pt-BR" if lang == "pt" else "en"
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}&hl={hl}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7" if lang == "pt" else "en-US,en;q=0.9",
        }
        try:
            r = requests.get(url, headers=headers, timeout=7)
            soup = BeautifulSoup(r.text, "html.parser")
            items = []
            for h3 in soup.select("h3"):
                parent_a = h3.find_parent("a")
                p = h3.find_next("div")
                if parent_a:
                    items.append({
                        "title": h3.get_text(strip=True),
                        "snippet": p.get_text(strip=True) if p else "",
                        "url": parent_a.get("href", ""),
                    })
            return items
        except Exception:
            return []
