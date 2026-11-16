"""
Skill de Navegação Web e Motores de Busca com Chromium Headless.

Realiza buscas na internet através de múltiplos motores (Bing, DuckDuckGo, Yahoo e Google)
com fallback automático, e visita páginas web renderizando seu DOM via Chromium Headless
para extração de texto limpo e leitura de conteúdos completos.
"""

import json
import re
import subprocess
import urllib.parse
from typing import Any, Dict, List, Optional
import requests
from bs4 import BeautifulSoup
from skills.base import Skill


class BrowserSkill(Skill):
    """
    Controlador de pesquisa e navegação na internet para o assistente.
    """

    @property
    def name(self) -> str:
        """
        Identificador único da ferramenta.

        Returns:
            str: 'browser'
        """
        return "browser"

    def __init__(self) -> None:
        self._last_search_results: List[Dict[str, str]] = []

    @property
    def description(self) -> str:
        """
        Descrição da ferramenta para o LLM.

        Returns:
            str: Resumo funcional para busca na web, leitura headless e abertura no navegador visual.
        """
        return (
            "Pesquisa e navega na internet via múltiplos motores de busca (Bing, Google, DuckDuckGo, Yahoo). "
            "Ações: 'search' para pesquisar e listar resultados, 'visit' para ler texto da página sem abrir janela, "
            "ou 'open' para abrir o site ou link da última pesquisa diretamente no navegador gráfico padrão do usuário."
        )

    @property
    def parameters(self) -> dict:
        """
        Schema dos parâmetros aceitos pela ferramenta.

        Returns:
            dict: Schema com action ('search', 'visit', 'open'), query, url, index, engine e lang.
        """
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["search", "visit", "open"],
                    "description": (
                        "Ação: 'search' para pesquisar na web, 'visit' para ler o texto da página via headless, "
                        "ou 'open' para abrir a URL (ou o site da pesquisa recente) na tela do navegador do usuário."
                    ),
                },
                "query": {
                    "type": "string",
                    "description": "Termo ou pergunta a ser pesquisada na internet.",
                },
                "url": {
                    "type": "string",
                    "description": "URL completa para visitar ou abrir no navegador (quando action for 'visit' ou 'open').",
                },
                "index": {
                    "type": "integer",
                    "description": "Número do link da pesquisa anterior para abrir (ex: 1 para o primeiro resultado, 2 para o segundo).",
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
        """
        Limpa parâmetros espúrios ou prefixos que o LLM ou usuário possam colar (ex: a=como fazer...).

        Args:
            query: Termo bruto da busca.

        Returns:
            str: Termo sanitizado sem prefixos indevidos.
        """
        if not query:
            return ""
        query = re.sub(r"^(?:a|q|query|search|termo)\s*=\s*", "", query, flags=re.IGNORECASE)
        return query.strip().strip("'\"")

    def execute(self, **kwargs: Any) -> str:
        """
        Executa pesquisa, visita headless ou abertura no navegador visual do sistema.

        Args:
            **kwargs: Dicionário contendo 'action', 'query', 'url', 'index', 'engine' ou 'lang'.

        Returns:
            str: Resultados formatados da pesquisa, texto extraído ou confirmação de abertura.
        """
        action = kwargs.get("action", "search").lower()
        if action == "open":
            return self._open_in_desktop_browser(
                url=kwargs.get("url"),
                index=kwargs.get("index"),
                query=kwargs.get("query"),
            )
        elif action == "visit":
            url = kwargs.get("url") or kwargs.get("query")
            return self._visit_url(url)
        else:
            raw_query = kwargs.get("query") or kwargs.get("url", "")
            query = self._clean_query(raw_query)
            engine = kwargs.get("engine", "auto").lower()
            lang = kwargs.get("lang", "pt").lower()
            return self._multi_search(query, engine=engine, lang=lang)

    def _open_in_desktop_browser(
        self,
        url: Optional[str] = None,
        index: Optional[Any] = None,
        query: Optional[str] = None,
    ) -> str:
        """
        Abre a página solicitada diretamente na janela gráfica do navegador padrão do usuário via xdg-open.

        Args:
            url: Endereço web específico.
            index: Índice do resultado da pesquisa anterior (1-indexado).
            query: Termo para abrir caso nenhuma URL seja fornecida.

        Returns:
            str: Confirmação da abertura no navegador.
        """
        target_url = ""
        target_title = ""

        # 1. Se informou um índice da última pesquisa (ex: 1 para o primeiro link)
        if index is not None and self._last_search_results:
            try:
                idx = int(index) - 1
                if 0 <= idx < len(self._last_search_results):
                    item = self._last_search_results[idx]
                    target_url = item.get("url", "")
                    target_title = item.get("title", "")
            except (ValueError, TypeError):
                pass

        # 2. Se informou uma URL direta
        if not target_url and url:
            target_url = url.strip()
            target_title = target_url

        # 3. Se nenhuma URL nem índice foi passado, mas temos resultados da pesquisa anterior
        if not target_url and self._last_search_results:
            item = self._last_search_results[0]
            target_url = item.get("url", "")
            target_title = item.get("title", "")

        # 4. Fallback: se passou uma query nova para abrir direto
        if not target_url and query:
            clean_q = self._clean_query(query)
            target_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(clean_q)}"
            target_title = clean_q

        if not target_url:
            return "Nenhum site ou resultado recente encontrado para abrir no navegador. Faça uma pesquisa primeiro ou forneça a URL."

        if not target_url.startswith("http://") and not target_url.startswith("https://"):
            target_url = "https://" + target_url

        try:
            subprocess.Popen(
                ["xdg-open", target_url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            title_info = f"'{target_title}'" if target_title else target_url
            return f"🌐 Aberto no seu navegador padrão: {title_info} ({target_url})"
        except Exception as e:
            return f"Erro ao abrir navegador com xdg-open: {e}"

    def _visit_url(self, url: str) -> str:
        """
        Visita qualquer URL utilizando o Chromium Headless e extrai o texto do DOM.

        Args:
            url: Endereço completo da página a visitar.

        Returns:
            str: Título e conteúdo textual filtrado da página.
        """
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
            # 1. Remove elementos estruturais, scripts, banners e anúncios
            junk_tags = ["script", "style", "nav", "footer", "header", "noscript", "svg", "aside", "form", "iframe"]
            for tag in soup(junk_tags):
                tag.decompose()

            # 2. Remove caixas de cookies e popups conhecidos
            for selector in [".cookie", ".consent", ".banner", ".advertisement", ".ad-container", "#cookie-notice"]:
                for el in soup.select(selector):
                    el.decompose()

            title = soup.title.string.strip() if soup.title and soup.title.string else url
            text = " ".join(soup.stripped_strings)
            # Remove múltiplos espaços em branco
            text = re.sub(r"\s+", " ", text).strip()

            if len(text) > 2500:
                text = text[:2500] + "... [conteúdo truncado para economia de tokens]"

            return f"Título da Página: {title}\nConteúdo Textual Sanitizado:\n{text}"
        except subprocess.TimeoutExpired:
            return f"Tempo limite esgotado ao acessar {url} via Chromium headless."
        except Exception as e:
            return f"Erro ao acessar {url}: {e}"

    def _multi_search(self, query: str, engine: str = "auto", lang: str = "pt") -> str:
        """
        Executa pesquisa com fallback automático entre múltiplos motores de busca.

        Args:
            query: Termo a pesquisar.
            engine: Motor específico ('bing', 'yahoo', 'duckduckgo', 'google', 'auto').
            lang: Código de idioma ('pt' ou 'en').

        Returns:
            str: Lista formatada com os melhores resultados encontrados.
        """
        if not query:
            return "Erro: Nenhum termo de busca fornecido."

        results: List[Dict[str, str]] = []
        engine_used = ""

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
            for eng_name, eng_func in [
                ("Bing", self._search_bing),
                ("DuckDuckGo", self._search_duckduckgo),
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

        self._last_search_results = results

        formatted = [f"Resultados da pesquisa na web para '{query}' (via {engine_used}):\n"]
        for idx, r in enumerate(results[:5], 1):
            formatted.append(f"{idx}. {r['title']}")
            if r.get("snippet"):
                formatted.append(f"   {r['snippet']}")
            if r.get("url"):
                formatted.append(f"   Link: {r['url']}")

        return "\n".join(formatted)

    def _search_bing(self, query: str, lang: str = "pt") -> List[Dict[str, str]]:
        """Busca resultados via Bing Search."""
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

    def _search_duckduckgo(self, query: str, lang: str = "pt") -> List[Dict[str, str]]:
        """Busca no DuckDuckGo via parsing HTML direto."""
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

    def _search_yahoo(self, query: str, lang: str = "pt") -> List[Dict[str, str]]:
        """Busca resultados via Yahoo Search."""
        base = "https://br.search.yahoo.com/search" if lang == "pt" else "https://search.yahoo.com/search"
        url = f"{base}?p={urllib.parse.quote_plus(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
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

    def _search_google(self, query: str, lang: str = "pt") -> List[Dict[str, str]]:
        """Busca básica de fallback via Google Search."""
        hl = "pt-BR" if lang == "pt" else "en"
        url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}&hl={hl}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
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
