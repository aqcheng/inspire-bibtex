"""INSPIRE-HEP BibTeX generator with SciX / NASA ADS fallback."""

from .bibtex import (
    BibTeXEntry,
    is_arxiv_only_without_publisher,
    parse_bibtex_entries,
    parse_bibtex_entry,
    transform_inspire_bibtex,
    transform_scix_bibtex,
)
from .config import Config, load_config, write_starter_config
from .inspire import InspireClient, InspireMatch
from .merge import (
    ExistingBibFile,
    ExistingEntry,
    MergeStats,
    merge_report_into_bibtex,
    parse_existing_bib_file,
)
from .parser import ParsedQuery, QueryKind, classify_query, parse_input_items, parse_input_text
from .resolver import (
    CitationResolver,
    CitationResult,
    MatchType,
    ResolutionReport,
    Source,
    format_bibtex_report,
    generate_bibtex,
    resolve_citations,
    update_bibtex_file,
)
from .scix import SciXClient, SciXError, SciXMatch

__all__ = [
    "BibTeXEntry",
    "CitationResolver",
    "CitationResult",
    "Config",
    "ExistingBibFile",
    "ExistingEntry",
    "InspireClient",
    "InspireMatch",
    "MatchType",
    "MergeStats",
    "ParsedQuery",
    "QueryKind",
    "ResolutionReport",
    "SciXClient",
    "SciXError",
    "SciXMatch",
    "Source",
    "classify_query",
    "format_bibtex_report",
    "generate_bibtex",
    "is_arxiv_only_without_publisher",
    "load_config",
    "merge_report_into_bibtex",
    "parse_bibtex_entries",
    "parse_bibtex_entry",
    "parse_existing_bib_file",
    "parse_input_items",
    "parse_input_text",
    "resolve_citations",
    "transform_inspire_bibtex",
    "transform_scix_bibtex",
    "update_bibtex_file",
    "write_starter_config",
]
