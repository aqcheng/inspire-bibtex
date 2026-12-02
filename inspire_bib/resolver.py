"""Orchestrates INSPIRE-HEP lookup, SciX fallback, grouping, and BibTeX output assembly."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable

import requests

from .config import Config, load_config
from .inspire import InspireClient
from .parser import ParsedQuery, parse_input_items, parse_input_text
from .scix import SciXClient, SciXError

logger = logging.getLogger(__name__)


class MatchType(str, Enum):
    EXACT = "exact"
    BEST_FIT = "best_fit"
    UNMATCHED = "unmatched"


class Source(str, Enum):
    INSPIRE = "inspire"
    SCIX = "scix"
    NONE = "none"


@dataclass
class CitationResult:
    """Resolution outcome for a single input query."""

    query: ParsedQuery
    match_type: MatchType
    source: Source
    bibtex: str | None = None
    canonical_id: str | None = None
    url: str | None = None
    score: float = 0.0
    matched_title: str | None = None
    error: str | None = None


@dataclass
class ResolutionReport:
    """Grouped citation resolution results."""

    exact_matches: list[CitationResult] = field(default_factory=list)
    best_fit_matches: list[CitationResult] = field(default_factory=list)
    unmatched: list[CitationResult] = field(default_factory=list)

    def to_bibtex(self) -> str:
        """Render grouped results into a BibTeX string with section comment separators."""
        return format_bibtex_report(self)


class CitationResolver:
    """Resolves parsed queries via INSPIRE-HEP first, falling back to SciX."""

    def __init__(
        self,
        config: Config | None = None,
        *,
        inspire_client: InspireClient | None = None,
        scix_client: SciXClient | None = None,
    ) -> None:
        self.config = config or load_config()
        self.inspire = inspire_client or InspireClient(self.config)
        self.scix = scix_client or SciXClient(self.config)

    def resolve_one(self, query: ParsedQuery) -> CitationResult:
        """Resolve a single ParsedQuery against INSPIRE-HEP, falling back to SciX."""
        # 1. Try INSPIRE-HEP first
        try:
            inspire_match = self.inspire.lookup(query)
        except requests.RequestException as exc:
            logger.warning("INSPIRE-HEP request failed for %r: %s", query.raw, exc)
            inspire_match = None
            inspire_error = f"INSPIRE-HEP error: {exc}"
        else:
            inspire_error = None

        if inspire_match is not None:
            return CitationResult(
                query=query,
                match_type=MatchType.EXACT if inspire_match.is_exact else MatchType.BEST_FIT,
                source=Source.INSPIRE,
                bibtex=inspire_match.bibtex,
                canonical_id=str(inspire_match.control_number),
                url=inspire_match.inspire_url,
                score=inspire_match.score,
                matched_title=inspire_match.matched_title,
            )

        # 2. Fall back to SciX when there is no match on INSPIRE-HEP
        if not self.scix.is_configured:
            reason = (
                f"{inspire_error}; SciX fallback skipped (no scix_api_key configured)"
                if inspire_error
                else "Not found on INSPIRE-HEP; SciX fallback skipped (no scix_api_key configured)"
            )
            logger.warning("%s: %r", reason, query.raw)
            return CitationResult(
                query=query,
                match_type=MatchType.UNMATCHED,
                source=Source.NONE,
                error=reason,
            )

        try:
            scix_match = self.scix.lookup(query)
        except (SciXError, requests.RequestException) as exc:
            reason = f"Not found on INSPIRE-HEP; SciX fallback error: {exc}"
            logger.warning("%s (query=%r)", reason, query.raw)
            return CitationResult(
                query=query,
                match_type=MatchType.UNMATCHED,
                source=Source.NONE,
                error=reason,
            )

        if scix_match is not None:
            return CitationResult(
                query=query,
                match_type=MatchType.EXACT if scix_match.is_exact else MatchType.BEST_FIT,
                source=Source.SCIX,
                bibtex=scix_match.bibtex,
                canonical_id=scix_match.bibcode,
                url=scix_match.scix_url,
                score=scix_match.score,
                matched_title=scix_match.matched_title,
            )

        reason = (
            f"{inspire_error}; not found on SciX"
            if inspire_error
            else "Not found on INSPIRE-HEP or SciX"
        )
        logger.warning("%s: %r", reason, query.raw)
        return CitationResult(
            query=query,
            match_type=MatchType.UNMATCHED,
            source=Source.NONE,
            error=reason,
        )

    def resolve_queries(self, queries: Iterable[ParsedQuery]) -> ResolutionReport:
        """Resolve an iterable of ParsedQuery objects and group into Exact / Best Fit / Unmatched."""
        raw_results = [self.resolve_one(q) for q in queries]
        return group_results(raw_results, deduplicate=self.config.deduplicate)

    def resolve_text(self, text: str, *, delimiter: str = "auto") -> ResolutionReport:
        """Parse raw comma/line-separated text and resolve all citations."""
        queries = parse_input_text(text, delimiter=delimiter)
        return self.resolve_queries(queries)


def group_results(
    results: Iterable[CitationResult],
    *,
    deduplicate: bool = True,
) -> ResolutionReport:
    """Group CitationResults into exact matches, best-fit matches, and unmatched queries."""
    report = ResolutionReport()
    seen_exact: set[tuple[Source, str]] = set()
    seen_best_fit: set[tuple[Source, str]] = set()

    # Collect exact matches first so deduplication always prefers exact over best-fit
    all_results = list(results)
    for res in all_results:
        if res.match_type == MatchType.EXACT:
            key = (res.source, res.canonical_id or "")
            if deduplicate and res.canonical_id and key in seen_exact:
                continue
            if res.canonical_id:
                seen_exact.add(key)
            report.exact_matches.append(res)

    for res in all_results:
        if res.match_type == MatchType.BEST_FIT:
            key = (res.source, res.canonical_id or "")
            if deduplicate and res.canonical_id and (key in seen_exact or key in seen_best_fit):
                continue
            if res.canonical_id:
                seen_best_fit.add(key)
            report.best_fit_matches.append(res)
        elif res.match_type == MatchType.UNMATCHED:
            report.unmatched.append(res)

    return report


_DIVIDER = "% " + "=" * 76


def format_bibtex_report(report: ResolutionReport) -> str:
    """Format a ResolutionReport as a `.bib` file separated by comments between exact and best-fit."""
    sections: list[str] = []

    if report.exact_matches:
        blocks = [
            f"{_DIVIDER}\n% Exact Matches\n{_DIVIDER}",
        ]
        for res in report.exact_matches:
            prefix = "% Source: SciX (fallback)\n" if res.source == Source.SCIX else ""
            if res.bibtex:
                blocks.append(f"{prefix}{res.bibtex.strip()}")
        sections.append("\n\n".join(blocks))

    if report.best_fit_matches:
        blocks = [
            f"{_DIVIDER}\n% Best Fit Matches\n{_DIVIDER}",
        ]
        for res in report.best_fit_matches:
            src_label = "INSPIRE-HEP" if res.source == Source.INSPIRE else "SciX (fallback)"
            note = f'% Best fit for "{res.query.raw}" ({src_label}, similarity: {res.score:.2f})'
            if res.bibtex:
                blocks.append(f"{note}\n{res.bibtex.strip()}")
        sections.append("\n\n".join(blocks))

    if report.unmatched:
        lines = [
            _DIVIDER,
            "% Unmatched Queries",
            _DIVIDER,
        ]
        for res in report.unmatched:
            reason = res.error or "No match found"
            lines.append(f"% - {res.query.raw}: {reason}")
        sections.append("\n".join(lines))

    if not sections:
        return ""
    return "\n\n".join(sections) + "\n"


def resolve_citations(
    source: str | Iterable[str],
    *,
    config: Config | None = None,
    config_path: str | None = None,
    scix_api_key: str | None = None,
    inspire_api_key: str | None = None,
    delimiter: str = "auto",
) -> ResolutionReport:
    """High-level Python API: resolve a text block or iterable of queries into a ResolutionReport."""
    cfg = config or load_config(
        config_path=config_path,
        scix_api_key=scix_api_key,
        inspire_api_key=inspire_api_key,
    )
    resolver = CitationResolver(cfg)
    if isinstance(source, str):
        return resolver.resolve_text(source, delimiter=delimiter)
    queries = parse_input_items(source)
    return resolver.resolve_queries(queries)


def generate_bibtex(
    source: str | Iterable[str],
    *,
    config: Config | None = None,
    config_path: str | None = None,
    scix_api_key: str | None = None,
    inspire_api_key: str | None = None,
    delimiter: str = "auto",
) -> str:
    """High-level Python API: resolve citations and return the formatted BibTeX string."""
    report = resolve_citations(
        source,
        config=config,
        config_path=config_path,
        scix_api_key=scix_api_key,
        inspire_api_key=inspire_api_key,
        delimiter=delimiter,
    )
    return report.to_bibtex()


def update_bibtex_file(
    source: str | Iterable[str],
    output_path: str | Path | None = None,
    *,
    config: Config | None = None,
    config_path: str | None = None,
    scix_api_key: str | None = None,
    inspire_api_key: str | None = None,
    delimiter: str = "auto",
    overwrite: bool = False,
) -> tuple[Path, ResolutionReport, "MergeStats"]:
    """Resolve citations and create or merge-update a `.bib` file (default from config: `bib.bib`)."""
    from .merge import MergeStats, merge_report_into_bibtex

    cfg = config or load_config(
        config_path=config_path,
        scix_api_key=scix_api_key,
        inspire_api_key=inspire_api_key,
    )
    target_path = Path(output_path if output_path is not None else cfg.output_file).expanduser()
    report = resolve_citations(source, config=cfg, delimiter=delimiter)

    if target_path.is_file() and not overwrite:
        existing_text = target_path.read_text(encoding="utf-8")
        merged_text, stats = merge_report_into_bibtex(
            existing_text,
            report,
            deduplicate=cfg.deduplicate,
        )
    else:
        merged_text = report.to_bibtex()
        stats = MergeStats(
            added_exact=len(report.exact_matches),
            added_best_fit=len(report.best_fit_matches),
            unmatched=len(report.unmatched),
        )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(merged_text, encoding="utf-8")
    return target_path, report, stats
