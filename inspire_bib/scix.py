"""SciX / NASA ADS API v1 fallback client (https://scixplorer.org/help/api)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import requests

from .bibtex import transform_scix_bibtex
from .config import Config
from .matching import best_title_match, sanitize_search_keywords, sanitize_search_phrase
from .parser import ParsedQuery, QueryKind

logger = logging.getLogger(__name__)


@dataclass
class SciXMatch:
    """Resolved SciX / NASA ADS record with transformed BibTeX."""

    bibcode: str
    scix_url: str
    bibtex: str
    is_exact: bool
    score: float
    matched_title: str | None = None


class SciXError(RuntimeError):
    """Raised when SciX API returns an authentication or service error."""


class SciXClient:
    """Client for querying SciX / NASA ADS and exporting BibTeX without abstracts."""

    SEARCH_FIELDS = "bibcode,title,author,pub,identifier,citation_count,doctype"

    def __init__(
        self,
        config: Config,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.config = config
        self.base_url = config.scix_base_url.rstrip("/")
        self.api_key = config.scix_api_key
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "inspire-bib/0.1.0"})

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _auth_headers(self) -> dict[str, str]:
        if not self.api_key:
            raise SciXError(
                "SciX API key is not configured. Pass --scix-api-key or set scix_api_key in config.toml."
            )
        return {"Authorization": f"Bearer {self.api_key}"}

    def _search(self, query_str: str, *, rows: int = 10) -> list[dict[str, Any]]:
        url = f"{self.base_url}/search/query"
        resp = self.session.get(
            url,
            params={"q": query_str, "fl": self.SEARCH_FIELDS, "rows": rows},
            headers=self._auth_headers(),
            timeout=self.config.timeout,
        )
        if resp.status_code in (401, 403):
            raise SciXError("SciX API authentication failed (HTTP 401/403). Check your scix_api_key.")
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("response", {}).get("docs", [])

    def export_bibtex(self, bibcode: str) -> str:
        """Export BibTeX from SciX `/v1/export/bibtex` (abstracts excluded)."""
        url = f"{self.base_url}/export/bibtex"
        payload: dict[str, Any] = {
            "bibcode": [bibcode],
            "sort": "no sort",
        }
        if self.config.max_authors > 0:
            payload["maxauthor"] = self.config.max_authors
            payload["authorcutoff"] = self.config.max_authors

        headers = self._auth_headers()
        headers["Content-Type"] = "application/json"
        resp = self.session.post(
            url,
            json=payload,
            headers=headers,
            timeout=self.config.timeout,
        )
        if resp.status_code in (401, 403):
            raise SciXError("SciX API authentication failed (HTTP 401/403). Check your scix_api_key.")
        resp.raise_for_status()
        data = resp.json()
        exported = (data.get("export") or "").strip()
        if not exported:
            raise SciXError(f"SciX export returned empty BibTeX for bibcode {bibcode}")
        return exported

    def _build_match(
        self,
        doc: dict[str, Any],
        *,
        is_exact: bool,
        score: float,
    ) -> SciXMatch | None:
        bibcode = doc.get("bibcode")
        if not bibcode:
            return None
        raw_bibtex = self.export_bibtex(bibcode)
        transformed = transform_scix_bibtex(
            raw_bibtex,
            max_authors=self.config.max_authors,
            arxiv_only_as_misc=self.config.arxiv_only_as_misc,
            exclude_abstract=self.config.exclude_scix_abstract,
        )
        titles = doc.get("title") or []
        return SciXMatch(
            bibcode=bibcode,
            scix_url=f"https://scixplorer.org/abs/{bibcode}",
            bibtex=transformed,
            is_exact=is_exact,
            score=score,
            matched_title=titles[0] if titles else None,
        )

    def lookup(self, query: ParsedQuery) -> SciXMatch | None:
        """Attempt to resolve a ParsedQuery on SciX / NASA ADS."""
        if not self.is_configured:
            return None

        if query.kind == QueryKind.ARXIV:
            return self._lookup_arxiv(query.value)
        if query.kind == QueryKind.DOI:
            return self._lookup_doi(query.value)
        if query.kind == QueryKind.BIBCODE:
            return self._lookup_bibcode(query.value)
        if query.kind == QueryKind.TITLE:
            return self._lookup_title(query.value)

        # INSPIRE recids and texkeys are INSPIRE-specific and not indexed on SciX
        return None

    def _lookup_arxiv(self, arxiv_id: str) -> SciXMatch | None:
        docs = self._search(f'identifier:"arXiv:{arxiv_id}" OR arXiv:"{arxiv_id}"', rows=5)
        if not docs:
            docs = self._search(f'identifier:"{arxiv_id}"', rows=5)
        target_variants = {arxiv_id.lower(), f"arxiv:{arxiv_id.lower()}"}
        for doc in docs:
            ids = {str(x).lower() for x in (doc.get("identifier") or [])}
            if ids & target_variants:
                return self._build_match(doc, is_exact=True, score=1.0)
        return None

    def _lookup_doi(self, doi: str) -> SciXMatch | None:
        docs = self._search(f'doi:"{doi}"', rows=5)
        if not docs:
            return None
        return self._build_match(docs[0], is_exact=True, score=1.0)

    def _lookup_bibcode(self, bibcode: str) -> SciXMatch | None:
        docs = self._search(f'bibcode:"{bibcode}"', rows=3)
        target = bibcode.lower()
        for doc in docs:
            if str(doc.get("bibcode", "")).lower() == target:
                return self._build_match(doc, is_exact=True, score=1.0)
        return None

    @staticmethod
    def _doc_priority_key(doc: dict[str, Any]) -> tuple[int, int]:
        doctype = str(doc.get("doctype") or "").lower()
        is_article = 1 if doctype == "article" else 0
        cites = int(doc.get("citation_count") or 0)
        return (is_article, cites)

    def _lookup_title(self, title: str) -> SciXMatch | None:
        phrase = sanitize_search_phrase(title)
        if not phrase:
            return None

        docs_by_bibcode: dict[str, dict[str, Any]] = {}
        exact_docs: list[dict[str, Any]] = []
        best_fuzzy: tuple[float, tuple[int, int], dict[str, Any]] | None = None

        def _evaluate(docs: list[dict[str, Any]]) -> None:
            nonlocal best_fuzzy
            for doc in docs:
                titles = doc.get("title") or []
                if not titles:
                    continue
                is_exact, score = best_title_match(title, titles)
                if is_exact:
                    exact_docs.append(doc)
                else:
                    prio = self._doc_priority_key(doc)
                    if best_fuzzy is None or (round(score, 4), prio) > (round(best_fuzzy[0], 4), best_fuzzy[1]):
                        best_fuzzy = (score, prio, doc)

        # 1. Exact phrase title search
        for doc in self._search(f'title:"{phrase}"', rows=10):
            bc = doc.get("bibcode")
            if bc:
                docs_by_bibcode[bc] = doc
        _evaluate(list(docs_by_bibcode.values()))

        # 2. Keyword title search if no exact match
        if not exact_docs:
            keywords = sanitize_search_keywords(title)
            if keywords:
                new_docs: list[dict[str, Any]] = []
                for doc in self._search(f"title:({keywords})", rows=10):
                    bc = doc.get("bibcode")
                    if bc and bc not in docs_by_bibcode:
                        docs_by_bibcode[bc] = doc
                        new_docs.append(doc)
                _evaluate(new_docs)

        if exact_docs:
            exact_docs.sort(key=self._doc_priority_key, reverse=True)
            return self._build_match(exact_docs[0], is_exact=True, score=1.0)

        if best_fuzzy is not None and best_fuzzy[0] >= self.config.similarity_threshold:
            score, _, winner = best_fuzzy
            return self._build_match(winner, is_exact=False, score=score)

        return None
