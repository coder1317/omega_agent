"""
WebSearch — DuckDuckGo (no API key) + trafilatura page extraction.

Grounding helper: search(query) -> top results, then fetch/extract the
best pages so the model can answer with real citations (spec v2).
All failures degrade gracefully to "no context" (Section 7 error matrix).
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Optional

import requests

from config import Config
from core.logger import get_logger

log = get_logger("web_search")

SEARCH_TIMEOUT = 15


def _with_timeout(fn, timeout: int):
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(fn)
        try:
            return fut.result(timeout=timeout)
        except FutureTimeout:
            fut.cancel()
            raise TimeoutError(f"operation exceeded {timeout}s")


class WebSearch:
    def __init__(self, backend: str | None = None, max_results: int | None = None):
        self.backend = (backend or Config.SEARCH_BACKEND).lower()
        self.max_results = max_results or Config.SEARCH_MAX_RESULTS
        self._ddgs: Optional[object] = None

    @property
    def enabled(self) -> bool:
        return self.backend not in ("none", "", "off")

    def _get_ddgs(self):
        if self._ddgs is None:
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            self._ddgs = DDGS()
        return self._ddgs

    def search(self, query: str) -> list[dict]:
        """Return up to max_results entries: {title, url, snippet}."""
        if not self.enabled:
            return []
        if self.enabled:
            try:
                def _run():
                    raw = list(self._get_ddgs().text(query, max_results=self.max_results, backend=self.backend))
                    if raw:
                        return raw
                    time.sleep(1.5)  # engines rate-limit bursts; one retry rescues intermittent empties
                    return list(self._get_ddgs().text(query, max_results=self.max_results, backend=self.backend))
                raw = _with_timeout(_run, SEARCH_TIMEOUT)
                out = []
                for r in raw:
                    title = r.get("title", "")
                    link = r.get("href") or r.get("url") or ""
                    body = r.get("body", "")
                    if link and re.match(r"https?://", link):
                        out.append({"title": title, "url": link, "snippet": body})
                return out[: self.max_results]
            except Exception as e:
                log.warning("%s search failed (%s)", self.backend, type(e).__name__)
                return []
        log.warning("unknown search backend %r", self.backend)
        return []

    @staticmethod
    def fetch_text(url: str, timeout: int = 12) -> str:
        """Download a page and extract main text via trafilatura."""
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 omega-agent"})
            resp.raise_for_status()
            import trafilatura
            text = trafilatura.extract(str(resp.text))
            return (text or "").strip()
        except Exception as e:
            log.debug("fetch failed (%s)", type(e).__name__)
            return ""

    def ground(self, query: str, depth: int = 3) -> tuple[str, list[str]]:
        """Search + fetch top pages. Returns (grounding_context, source_urls).

        Context is capped: small local models degrade badly (and take minutes per
        call) when handed very long prompts, so each page is truncated and the
        total budget is enforced before returning.
        """
        if not self.enabled:
            return "", []
        results = self.search(query)
        sections: list[str] = []
        sources: list[str] = []
        budget = Config.GROUND_MAX_CHARS
        for r in results[:depth]:
            if budget <= 0:
                break
            url = r["url"]
            excerpt = self.fetch_text(url)
            body = excerpt[:Config.GROUND_PAGE_CHARS] if excerpt else r.get("snippet", "")[:300]
            section = f"## {r.get('title', 'Source')}\nURL: {url}\n{body}"
            if len(section) > budget:
                section = section[:budget]
            budget -= len(section)
            sections.append(section)
            sources.append(url)
        return "\n\n".join(sections), sources

    def suggest(self, query: str, depth: int = 3) -> list[str]:
        """Cheap: return just titles+urls, no body fetch. Used for hints."""
        return [f"{r['title']} — {r['url']}" for r in self.search(query)[:depth]]