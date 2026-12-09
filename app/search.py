from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings

USER_AGENT = "JOSEPH-AI/0.11 (+https://github.com/otisjosh/joseph-ai)"


class SearchError(RuntimeError):
    """Raised when a search provider cannot return usable results."""


def web_search_ready(settings: Settings) -> bool:
    """Return whether the configured web provider has what it needs."""
    if settings.joseph_search_provider == "tavily":
        return bool(settings.joseph_search_api_key)
    if settings.joseph_search_provider == "searxng":
        return bool(settings.joseph_search_base_url)
    return False


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str


def web_search(query: str, settings: Settings) -> list[SearchResult]:
    provider = settings.joseph_search_provider
    if provider == "tavily":
        return _tavily(query, settings)
    if provider == "searxng":
        return _searxng(query, settings)
    raise SearchError("Web search is not configured.")


def academic_search(query: str, settings: Settings) -> list[SearchResult]:
    base = settings.joseph_academic_base_url.rstrip("/")
    if not base:
        raise SearchError("Academic search has no endpoint configured.")
    data = _request(
        "GET",
        f"{base}/graph/v1/paper/search",
        settings=settings,
        params={
            "query": query,
            "limit": settings.joseph_search_results,
            "fields": "title,authors,year,url,abstract,venue,paperId",
        },
    )
    papers = data.get("data")
    if not isinstance(papers, list):
        raise SearchError("The academic service returned an unexpected response.")

    results: list[SearchResult] = []
    for paper in papers:
        if not isinstance(paper, dict):
            continue
        authors = ", ".join(
            str(author.get("name"))
            for author in paper.get("authors") or []
            if isinstance(author, dict) and author.get("name")
        )
        year = paper.get("year")
        byline = authors or ""
        if year:
            byline = f"{byline} ({year})" if byline else str(year)
        snippet = str(paper.get("abstract") or paper.get("venue") or "")
        url = str(paper.get("url") or "")
        if not url and paper.get("paperId"):
            url = f"https://www.semanticscholar.org/paper/{paper['paperId']}"
        results.append(
            SearchResult(
                title=str(paper.get("title") or "Untitled")[:200],
                url=url[:500],
                snippet=f"{byline}. {snippet}".strip(" .")[:800],
            )
        )
    return results


def _tavily(query: str, settings: Settings) -> list[SearchResult]:
    if not settings.joseph_search_api_key:
        raise SearchError("Web search needs an API key.")
    base = (settings.joseph_search_base_url or "https://api.tavily.com").rstrip("/")
    data = _request(
        "POST",
        f"{base}/search",
        settings=settings,
        json={
            "api_key": settings.joseph_search_api_key,
            "query": query,
            "max_results": settings.joseph_search_results,
            "search_depth": "basic",
            "include_answer": False,
        },
    )
    return _parse_results(data.get("results"), "content")


def _searxng(query: str, settings: Settings) -> list[SearchResult]:
    base = settings.joseph_search_base_url.rstrip("/")
    if not base:
        raise SearchError("SearXNG needs a base URL.")
    data = _request(
        "GET",
        f"{base}/search",
        settings=settings,
        params={"q": query, "format": "json"},
    )
    return _parse_results(data.get("results"), "content")


def _parse_results(raw: object, snippet_key: str) -> list[SearchResult]:
    if not isinstance(raw, list):
        raise SearchError("The search service returned an unexpected response.")
    results: list[SearchResult] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        results.append(
            SearchResult(
                title=str(item.get("title") or "Untitled")[:200],
                url=str(item.get("url") or "")[:500],
                snippet=str(item.get(snippet_key) or item.get("snippet") or "")[:800],
            )
        )
    return results


def _request(
    method: str, url: str, *, settings: Settings, **kwargs: Any
) -> dict[str, Any]:
    try:
        with httpx.Client(
            timeout=settings.joseph_search_timeout_seconds,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            response = client.request(method, url, **kwargs)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        raise SearchError(
            f"The search service returned HTTP {exc.response.status_code}."
        ) from exc
    except httpx.HTTPError as exc:
        raise SearchError("The search service could not be reached.") from exc
    except ValueError as exc:
        raise SearchError("The search service returned invalid JSON.") from exc
    if not isinstance(data, dict):
        raise SearchError("The search service returned an unexpected response.")
    return data
