"""
Extrator estruturado de produtos (JSON-LD -> OpenGraph -> fallback textual).

Retorna um dicionário/JSON compacto (~150 tokens) com validação de código exato
(GTIN/EAN/SKU/modelo), variante e confiança ('confirmado' vs 'nao_confirmado').
"""

import json
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup

_GTIN_RE = re.compile(r"\b(\d{8}|\d{12}|\d{13}|\d{14})\b")
_PRICE_RE = re.compile(r"(?:R\$|\$|€)\s*([\d.]+,\d{2}|\d+(?:\.\d{2})?)")


def _parse_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    cleaned = re.sub(r"[^\d.,]", "", text)
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _norm_code(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _find_products(data: Any) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    if isinstance(data, list):
        for item in data:
            found.extend(_find_products(item))
    elif isinstance(data, dict):
        typ = data.get("@type")
        types = typ if isinstance(typ, list) else ([typ] if typ else [])
        if any(str(t).lower() == "product" for t in types):
            found.append(data)
        if "@graph" in data:
            found.extend(_find_products(data["@graph"]))
    return found


def _extract_offer(prod: Dict[str, Any]) -> Dict[str, Any]:
    offers = prod.get("offers")
    offer: Dict[str, Any] = {}
    if isinstance(offers, list) and offers:
        offer = next((o for o in offers if isinstance(o, dict)), {})
    elif isinstance(offers, dict):
        offer = offers
    price = _parse_float(offer.get("price") if offer.get("price") is not None else offer.get("lowPrice"))
    currency = str(offer.get("priceCurrency") or "").upper()
    avail_raw = str(offer.get("availability") or "")
    availability = avail_raw.rsplit("/", 1)[-1] if avail_raw else ""
    seller_raw = offer.get("seller")
    seller = str(seller_raw.get("name") or "") if isinstance(seller_raw, dict) else str(seller_raw or "")
    return {"price": price, "currency": currency, "availability": availability, "seller": seller}


def extract_product_data(
    html: str,
    url: str = "",
    *,
    expected_code: str = "",
    expected_variant: str = "",
) -> Dict[str, Any]:
    """
    Extrai dados estruturados de produto de um HTML:
    1) JSON-LD (`application/ld+json`, Product/Offer/AggregateOffer);
    2) OpenGraph (`og:title`, `product:price:amount`, `product:price:currency`);
    3) Fallback simples de preço no texto.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    result: Dict[str, Any] = {
        "title": "",
        "price": None,
        "currency": "",
        "availability": "",
        "seller": "",
        "gtin": "",
        "ean": "",
        "sku": "",
        "variant_match": None,
        "confidence": "nao_confirmado",
        "source": "fallback",
        "url": url,
    }

    # 1. JSON-LD
    products: List[Dict[str, Any]] = []
    for script in soup.find_all("script", type=re.compile(r"application/ld\+json", re.IGNORECASE)):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        products.extend(_find_products(payload))

    if products:
        prod = products[0]
        offer = _extract_offer(prod)
        gtin = str(prod.get("gtin13") or prod.get("gtin14") or prod.get("gtin12") or prod.get("gtin8") or prod.get("gtin") or "")
        ean = str(prod.get("gtin13") or prod.get("ean") or (gtin if len(_norm_code(gtin)) == 13 else ""))
        sku = str(prod.get("sku") or prod.get("mpn") or "")
        result.update(
            title=str(prod.get("name") or "").strip()[:160],
            price=offer["price"],
            currency=offer["currency"] or ("BRL" if offer["price"] is not None else ""),
            availability=offer["availability"],
            seller=offer["seller"][:80],
            gtin=gtin,
            ean=ean,
            sku=sku,
            source="json-ld",
        )
    else:
        # 2. OpenGraph
        def _meta(prop: str) -> str:
            tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            return str(tag.get("content") or "").strip() if tag else ""

        og_title = _meta("og:title") or (soup.title.string.strip() if soup.title and soup.title.string else "")
        og_price = _parse_float(_meta("product:price:amount") or _meta("og:price:amount"))
        og_curr = _meta("product:price:currency") or _meta("og:price:currency")
        if og_title or og_price is not None:
            result.update(
                title=og_title[:160],
                price=og_price,
                currency=og_curr.upper() or ("BRL" if og_price is not None else ""),
                source="opengraph",
            )
        # 3. Fallback textual mínimo
        if result["price"] is None:
            text = soup.get_text(" ", strip=True)
            m = _PRICE_RE.search(text)
            if m:
                result["price"] = _parse_float(m.group(1))
                result["currency"] = "BRL" if "R$" in m.group(0) else result["currency"]
            if not result["gtin"]:
                gm = _GTIN_RE.search(text)
                if gm:
                    result["gtin"] = gm.group(1)

    # Validação de código exato (GTIN/EAN/SKU) e variante
    codes_found = {_norm_code(result[k]) for k in ("gtin", "ean", "sku") if result.get(k)}
    want_code = _norm_code(expected_code)
    code_ok: Optional[bool] = None
    if want_code:
        code_ok = want_code in codes_found if codes_found else False

    if expected_variant:
        haystack = f"{result['title']} {url}".lower()
        tokens = [t for t in re.findall(r"[a-z0-9]+", expected_variant.lower()) if len(t) >= 2]
        result["variant_match"] = all(t in haystack for t in tokens) if tokens else None

    if result["price"] is not None:
        if code_ok is True and result["variant_match"] is not False:
            result["confidence"] = "confirmado"
        elif code_ok is False or result["variant_match"] is False:
            result["confidence"] = "nao_confirmado"
        elif result["source"] == "json-ld" and not want_code:
            result["confidence"] = "confirmado"
    return result


def format_product_compact(data: Dict[str, Any]) -> str:
    """Serializa o produto em JSON compacto (~150 tokens)."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
