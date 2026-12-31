"""
tax_rag_web.py
Web research for TaxSathi (Google results via Serper.dev, or Brave).

NOTE: Google's own Custom Search JSON API is closed to new customers and ends on
1 Jan 2027, so it is not used. Serper.dev returns Google search results as JSON.

Accuracy / safety design
 * Official-first: the query is first run restricted to Indian government tax sites;
   open-web results are only added if too few official ones are found.
 * Only OFFICIAL pages (.gov.in, .nic.in, NSDL/Protean TIN) are fetched; everything
   else is snippet-only and labelled UNVERIFIED.
 * Privacy: queries are scrubbed of PAN/TAN/phone/email/long numbers before leaving.
 * Web text is untrusted data (the answer prompts tell the LLM to ignore instructions in it).
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional, Tuple

from tax_rag_chunker import chunk_text
from tax_rag_retriever import TaxRetriever

OFFICIAL_SUFFIXES = (".gov.in", ".nic.in")
OFFICIAL_HOSTS = ("tin-nsdl.com", "protean-tinpan.com")
OFFICIAL_SITE_FILTER = "(site:incometax.gov.in OR site:incometaxindia.gov.in OR site:indiacode.nic.in)"


def is_official(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host.endswith(OFFICIAL_SUFFIXES) or any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS)


# ---- privacy scrub -------------------------------------------------------
# Policy: NUMBERS the user mentions (salary, tax paid, deductions) are kept, because the web
# answer needs them. Anything that identifies a PERSON is removed.
_NAME = r"[A-Z][a-zA-Z.']+(?:\s+[A-Z][a-zA-Z.']+){0,3}"
_SCRUBS = [
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),                          # PAN
    re.compile(r"\b[A-Z]{4}\d{5}[A-Z]\b"),                          # TAN
    re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][A-Z\d]\b"),        # GSTIN
    re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),                        # IFSC
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),                        # email
    re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),                      # Aadhaar
    re.compile(r"(?:\+91[\s-]?)?\b\d{5}[\s-]?\d{5}\b"),              # phone (10 digits, optional space)
    re.compile(r"\b\d{9,}\b"),                                       # account numbers / long ids
    re.compile(r"(?i)\b(pin\s*code|pincode|pin)\s*[:\-]?\s*\d{6}\b"), # PIN code (only when labelled)
    re.compile(r"(?i)\b(?:address|residing at|resident of|lives? at|lives? in|staying at)\b[:\s-]*[^,.;\n]{0,80}"),
    re.compile(r"(?:\b[Mm]y name is|\b[Nn]ame\s*(?:is|:)|\b[Ii] am|\b[Ii]'m|\b[Tt]his is)\s+" + _NAME),
    re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Shri|Smt|Dr|Sri|Shrimati)\.?\s+" + _NAME),
    re.compile(r"(?i:\b(?:work(?:ing)?\s+(?:at|for)|employer\s+is|employed\s+(?:at|by)|company\s+is)\b)\s+" + _NAME),
]
_COMMON_WORDS = {"private", "limited", "ltd", "pvt", "india", "technologies", "services", "solutions", "the",
                 "and", "company", "corporation", "industries", "enterprises", "road", "street", "nagar"}


def sanitize_query(q: str, extra_terms=()) -> Tuple[str, bool]:
    """Remove identifiers from a web query. `extra_terms` = this user's own name/employer/address
    strings (see extract_pii_terms); they are removed case-insensitively."""
    clean = q
    for pat in _SCRUBS:
        clean = pat.sub(" ", clean)
    for term in sorted({t for t in extra_terms if t and len(t) >= 4}, key=len, reverse=True):
        clean = re.sub(re.escape(term), " ", clean, flags=re.I)
    clean = re.sub(r"\s{2,}", " ", clean).strip(" ,;:-")
    return clean, clean != q.strip()


_PII_LABEL = re.compile(
    r"(?i)\b(?:name(?:\s+and\s+address)?\s+of\s+(?:the\s+)?(?:employee|employer|deductor|assessee|taxpayer|person)"
    r"|(?:employee|employer|deductor|assessee)\s+name|(?:name|address)(?:\s+of\s+\w+)?|(?:full\s+)?name)\b"
    r"[^:|\n]{0,25}[:|]\s*([^|\n]{3,120})")
_PAN_TAN = re.compile(r"\b(?:[A-Z]{5}\d{4}[A-Z]|[A-Z]{4}\d{5}[A-Z])\b")


def extract_pii_terms(texts) -> list:
    """Collect this user's own identifying strings from their parsed Form 16 / 26AS text
    (names, employer, address parts, PAN/TAN) so they can be stripped from web queries."""
    terms = set()
    for text in texts:
        for m in _PAN_TAN.finditer(text):
            terms.add(m.group(0))
        for m in _PII_LABEL.finditer(text):
            value = m.group(1).strip(" .*")
            if len(value) >= 4:
                terms.add(value)
            for part in re.split(r"[,/\n]", value):
                part = part.strip(" .*")
                if len(part) >= 4:
                    terms.add(part)
                for w in part.split():
                    if len(w) >= 4 and w.lower() not in _COMMON_WORDS and not w.isdigit():
                        terms.add(w)
    return sorted(terms, key=len, reverse=True)


# ---- providers -----------------------------------------------------------
def _http_json(url: str, data=None, headers=None, timeout: int = 10):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {}, method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class SerperSearch:
    """Google results as JSON (https://serper.dev)."""
    def __init__(self, api_key: str, http: Callable = _http_json):
        self.key, self.http = api_key, http

    def search(self, query: str, num: int = 8) -> List[Dict]:
        d = self.http("https://google.serper.dev/search", data={"q": query, "gl": "in", "hl": "en", "num": num},
                      headers={"X-API-KEY": self.key, "Content-Type": "application/json"})
        return [{"title": r.get("title", ""), "url": r.get("link", ""), "snippet": r.get("snippet", "")}
                for r in d.get("organic", []) if r.get("link")]


class BraveSearch:
    """Independent index (https://brave.com/search/api)."""
    def __init__(self, api_key: str, http: Callable = _http_json):
        self.key, self.http = api_key, http

    def search(self, query: str, num: int = 8) -> List[Dict]:
        url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(
            {"q": query, "country": "in", "count": num})
        d = self.http(url, headers={"X-Subscription-Token": self.key, "Accept": "application/json"})
        return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
                for r in d.get("web", {}).get("results", []) if r.get("url")]


def provider_from_env():
    if os.environ.get("SERPER_API_KEY"):
        return SerperSearch(os.environ["SERPER_API_KEY"])
    if os.environ.get("BRAVE_API_KEY"):
        return BraveSearch(os.environ["BRAVE_API_KEY"])
    return None


# ---- page fetch (official sites only) ------------------------------------
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}

    def __init__(self):
        super().__init__()
        self.skip, self.parts = 0, []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def fetch_page_text(url: str, timeout: int = 10, max_bytes: int = 1_500_000, opener=urllib.request.urlopen) -> str:
    if not url.startswith("https://") or not is_official(url):
        raise ValueError("only https official government pages are fetched")
    req = urllib.request.Request(url, headers={"User-Agent": "TaxSathi/1.0"})
    with opener(req, timeout=timeout) as r:
        if not is_official(r.geturl()):  # redirect left the allowlist
            raise ValueError("redirected to a non-official host")
        if "html" not in (r.headers.get("Content-Type", "") or "").lower():
            raise ValueError("not an HTML page (PDF etc. not supported)")
        raw = r.read(max_bytes).decode("utf-8", "replace")
    p = _Text()
    p.feed(raw)
    lines = [re.sub(r"\s+", " ", l).strip() for l in "".join(p.parts).splitlines()]
    return "\n\n".join(l for l in lines if len(l) > 1)


# ---- orchestration -------------------------------------------------------
class WebResearcher:
    def __init__(self, provider, fetch: Callable[[str], str] = fetch_page_text,
                 fetch_top: int = 2, passages_per_page: int = 3, max_passages: int = 8):
        self.provider, self.fetch = provider, fetch
        self.fetch_top, self.passages_per_page, self.max_passages = fetch_top, passages_per_page, max_passages

    def research(self, query: str) -> Dict:
        error, results = None, []
        try:
            results = self.provider.search(f"{query} {OFFICIAL_SITE_FILTER}")
            results = [r for r in results if is_official(r["url"])]  # filter may be loosely honoured
            if len(results) < 3:
                results += self.provider.search(query)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
        seen, merged = set(), []
        for r in results:
            if r["url"] not in seen:
                seen.add(r["url"])
                merged.append({**r, "official": is_official(r["url"])})
        merged.sort(key=lambda r: not r["official"])  # stable: official first

        page_passages, snippet_passages = [], []
        for r in [r for r in merged if r["official"]][: self.fetch_top]:
            try:
                text = self.fetch(r["url"])
                idx = TaxRetriever(chunk_text(text, r["url"], "web"))
                for h in idx.search(query, top_k=self.passages_per_page):
                    page_passages.append({"text": h["text"], "source": r["url"], "title": r["title"],
                                          "official": True, "location": "page text"})
            except Exception:
                pass  # fall back to the snippet below
        for r in merged:
            if r["snippet"]:
                snippet_passages.append({"text": f"{r['title']}: {r['snippet']}", "source": r["url"],
                                         "title": r["title"], "official": r["official"],
                                         "location": "search snippet"})
        passages = (page_passages + snippet_passages)[: self.max_passages]
        return {"query": query, "results": merged, "passages": passages, "error": error}
