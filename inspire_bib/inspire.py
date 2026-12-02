"""INSPIRE-HEP REST API client (https://github.com/inspirehep/rest-api-doc)."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests

from .bibtex import transform_inspire_bibtex
from .config import Config
from .matching import best_title_match, sanitize_search_keywords, sanitize_search_phrase
from .parser import ParsedQuery, QueryKind

logger = logging.getLogger(__name__)


class RateLimiter:
    """Sliding-window rate limiter (INSPIRE allows 15 requests per 5 seconds per IP)."""

    def __init__(self, max_requests: int = 14, window_seconds: float = 5.1) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._timestamps: deque[float] = deque()

    def wait(self) -> None:
        now = time.monotonic()
        while self._timestamps and (now - self._timestamps[0]) >= self.window_seconds:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_requests:
            sleep_for = self.window_seconds - (now - self._timestamps[0])
            if sleep_for > 0:
                logger.debug("Rate limit reached; sleeping %.2fs", sleep_for)
                time.sleep(sleep_for)
            now = time.monotonic()
            while self._timestamps and (now - self._timestamps[0]) >= self.window_seconds:
                self._timestamps.popleft()
        self._timestamps.append(time.monotonic())


@dataclass
class InspireMatch:
    """Resolved INSPIRE-HEP record with transformed BibTeX."""

    control_number: int
    inspire_url: str
    bibtex: str
    is_exact: bool
    score: float
    matched_title: str | None = None
    metadata: dict[str, Any] | None = None


class InspireClient:
    """Client for querying INSPIRE-HEP and retrieving official BibTeX."""

    def __init__(
        self,
        config: Config,
        *,
        session: requests.Session | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.config = config
        self.base_url = config.inspire_base_url.rstrip("/")
        self.web_url = config.inspire_web_url.rstrip("/")
        self.session = session or requests.Session()
        self.rate_limiter = rate_limiter or RateLimiter()

        headers = {"User-Agent": "inspire-bib/0.1.0 (+https://inspirehep.net)"}
        if config.inspire_api_key:
            headers["Authorization"] = f"Bearer {config.inspire_api_key}"
        self.session.headers.update(headers)

    def _request(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        accept: str = "application/json",
        max_retries: int = 3,
    ) -> requests.Response:
        """Perform a rate-limited GET request with HTTP 429 retry handling."""
        for attempt in range(max_retries + 1):
            self.rate_limiter.wait()
            resp = self.session.get(
                url,
                params=params,
                headers={"Accept": accept},
                timeout=self.config.timeout,
            )
            if resp.status_code == 429 and attempt < max_retries:
                retry_after = resp.headers.get("Retry-After")
                try:
                    delay = max(5.5, float(retry_after)) if retry_after else 5.5
                except ValueError:
                    delay = 5.5
                logger.warning("INSPIRE-HEP HTTP 429 rate limit; waiting %.1fs before retry", delay)
                time.sleep(delay)
                continue
            return resp
        return resp  # pragma: no cover

    def _get_json(self, url: str, *, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        resp = self._request(url, params=params, accept="application/json")
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    def fetch_bibtex(self, control_number: int) -> str:
        """Fetch official INSPIRE-HEP BibTeX for a literature record by control_number."""
        url = f"{self.base_url}/literature/{control_number}"
        resp = self._request(url, params={"format": "bibtex"}, accept="application/x-bibtex")
        resp.raise_for_status()
        return resp.text

    def _build_match(
        self,
        record: dict[str, Any],
        *,
        is_exact: bool,
        score: float,
    ) -> InspireMatch | None:
        metadata = record.get("metadata") or {}
        control_number = metadata.get("control_number")
        if control_number is None:
            raw_id = record.get("id")
            if raw_id is not None and str(raw_id).isdigit():
                control_number = int(raw_id)
        if control_number is None:
            return None
        control_number = int(control_number)

        raw_bibtex = self.fetch_bibtex(control_number)
        inspire_url = f"{self.web_url}/literature/{control_number}"
        transformed = transform_inspire_bibtex(
            raw_bibtex,
            inspire_url=inspire_url,
            inspire_metadata=metadata,
            max_authors=self.config.max_authors,
            arxiv_only_as_misc=self.config.arxiv_only_as_misc,
        )
        titles = [t.get("title", "") for t in (metadata.get("titles") or []) if t.get("title")]
        return InspireMatch(
            control_number=control_number,
            inspire_url=inspire_url,
            bibtex=transformed,
            is_exact=is_exact,
            score=score,
            matched_title=titles[0] if titles else None,
            metadata=metadata,
        )

    def lookup(self, query: ParsedQuery) -> InspireMatch | None:
        """Resolve a ParsedQuery on INSPIRE-HEP, returning an InspireMatch or None."""
        if query.kind == QueryKind.ARXIV:
            return self._lookup_arxiv(query.value)
        if query.kind == QueryKind.INSPIRE_RECID:
            return self._lookup_recid(query.value)
        if query.kind == QueryKind.INSPIRE_TEXKEY:
            return self._lookup_texkey(query.value)
        if query.kind == QueryKind.DOI:
            return self._lookup_doi(query.value)
        if query.kind == QueryKind.BIBCODE:
            return self._lookup_bibcode(query.value)
        return self._lookup_title(query.value)

    def _lookup_arxiv(self, arxiv_id: str) -> InspireMatch | None:
        # 1. Direct external identifier endpoint: /api/arxiv/{id}
        encoded = quote(arxiv_id, safe="/")
        record = self._get_json(f"{self.base_url}/arxiv/{encoded}")
        if record is not None:
            return self._build_match(record, is_exact=True, score=1.0)

        # 2. Fallback search via eprint field
        data = self._get_json(
            f"{self.base_url}/literature",
            params={"q": f'eprint:"{arxiv_id}"', "size": 5},
        )
        for hit in (data or {}).get("hits", {}).get("hits", []):
            eprints = [
                (e.get("value") or "").lower()
                for e in (hit.get("metadata", {}).get("arxiv_eprints") or [])
            ]
            if arxiv_id.lower() in eprints:
                return self._build_match(hit, is_exact=True, score=1.0)
        return None

    def _lookup_recid(self, recid: str) -> InspireMatch | None:
        record = self._get_json(f"{self.base_url}/literature/{recid}")
        if record is None:
            return None
        return self._build_match(record, is_exact=True, score=1.0)

    def _lookup_texkey(self, texkey: str) -> InspireMatch | None:
        data = self._get_json(
            f"{self.base_url}/literature",
            params={"q": f'texkey:"{texkey}"', "size": 5},
        )
        hits = (data or {}).get("hits", {}).get("hits", [])
        target = texkey.lower()
        for hit in hits:
            keys = [k.lower() for k in (hit.get("metadata", {}).get("texkeys") or [])]
            if target in keys:
                return self._build_match(hit, is_exact=True, score=1.0)
        return None

    def _lookup_doi(self, doi: str) -> InspireMatch | None:
        encoded = quote(doi, safe="/")
        record = self._get_json(f"{self.base_url}/doi/{encoded}")
        if record is not None:
            return self._build_match(record, is_exact=True, score=1.0)

        data = self._get_json(
            f"{self.base_url}/literature",
            params={"q": f'doi:"{doi}"', "size": 5},
        )
        target = doi.lower()
        for hit in (data or {}).get("hits", {}).get("hits", []):
            dois = [
                (d.get("value") or "").lower()
                for d in (hit.get("metadata", {}).get("dois") or [])
            ]
            if target in dois:
                return self._build_match(hit, is_exact=True, score=1.0)
        return None

    def _lookup_bibcode(self, bibcode: str) -> InspireMatch | None:
        data = self._get_json(
            f"{self.base_url}/literature",
            params={"q": f'external_system_identifiers.value:"{bibcode}"', "size": 5},
        )
        target = bibcode.lower()
        for hit in (data or {}).get("hits", {}).get("hits", []):
            ext_ids = [
                (item.get("value") or "").lower()
                for item in (hit.get("metadata", {}).get("external_system_identifiers") or [])
            ]
            if target in ext_ids:
                return self._build_match(hit, is_exact=True, score=1.0)
        return None

    @staticmethod
    def _record_priority_key(hit: dict[str, Any]) -> tuple[int, int, int]:
        """Tie-breaker favoring primary journal articles and higher citation counts."""
        md = hit.get("metadata") or {}
        doc_types = {str(dt).lower() for dt in (md.get("document_type") or [])}
        is_primary_article = 1 if ("article" in doc_types and "conference paper" not in doc_types) else 0
        has_journal = 1 if any(p.get("journal_title") for p in (md.get("publication_info") or [])) else 0
        cites = int(md.get("citation_count") or 0)
        return (is_primary_article, has_journal, cites)

    def _lookup_title(self, title: str) -> InspireMatch | None:
        phrase = sanitize_search_phrase(title)
        if not phrase:
            return None

        candidates_by_id: dict[str, dict[str, Any]] = {}

        # 1. Exact phrase search in titles
        exact_data = self._get_json(
            f"{self.base_url}/literature",
            params={"q": f't "{phrase}"', "size": 10},
        )
        for hit in (exact_data or {}).get("hits", {}).get("hits", []):
            candidates_by_id[str(hit.get("id"))] = hit

        exact_matches: list[dict[str, Any]] = []
        best_fuzzy: tuple[float, tuple[int, int, int], dict[str, Any]] | None = None

        def _evaluate(hits: list[dict[str, Any]]) -> None:
            nonlocal best_fuzzy
            for hit in hits:
                md = hit.get("metadata") or {}
                titles = [t.get("title", "") for t in (md.get("titles") or []) if t.get("title")]
                if not titles:
                    continue
                is_exact, score = best_title_match(title, titles)
                if is_exact:
                    exact_matches.append(hit)
                else:
                    prio = self._record_priority_key(hit)
                    if best_fuzzy is None or (round(score, 4), prio) > (round(best_fuzzy[0], 4), best_fuzzy[1]):
                        best_fuzzy = (score, prio, hit)

        _evaluate(list(candidates_by_id.values()))

        # 2. If no exact match yet, broaden search to keyword title search
        if not exact_matches:
            keywords = sanitize_search_keywords(title)
            if keywords:
                fuzzy_data = self._get_json(
                    f"{self.base_url}/literature",
                    params={"q": f"t {keywords}", "size": 10},
                )
                new_hits: list[dict[str, Any]] = []
                for hit in (fuzzy_data or {}).get("hits", {}).get("hits", []):
                    hid = str(hit.get("id"))
                    if hid not in candidates_by_id:
                        candidates_by_id[hid] = hit
                        new_hits.append(hit)
                _evaluate(new_hits)

        if exact_matches:
            exact_matches.sort(key=self._record_priority_key, reverse=True)
            winner = exact_matches[0]
            return self._build_match(winner, is_exact=True, score=1.0)

        if best_fuzzy is not None and best_fuzzy[0] >= self.config.similarity_threshold:
            score, _, winner = best_fuzzy
            return self._build_match(winner, is_exact=False, score=score)

        return None
