"""Input text parsing and citation query classification."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class QueryKind(str, Enum):
    """Detected type of a user-supplied citation identifier or query."""

    ARXIV = "arxiv"
    INSPIRE_TEXKEY = "inspire_texkey"
    INSPIRE_RECID = "inspire_recid"
    DOI = "doi"
    BIBCODE = "bibcode"
    TITLE = "title"


@dataclass(frozen=True)
class ParsedQuery:
    """A single parsed input item with its normalized identifier value."""

    raw: str
    kind: QueryKind
    value: str


# Matches arXiv URLs: https://arxiv.org/abs/1207.7214v2 or /pdf/hep-th/9711200.pdf
_ARXIV_URL_RE = re.compile(
    r"^https?://(?:www\.)?arxiv\.org/(?:abs|pdf|e-print)/([^\s?#]+?)(?:\.pdf)?/?$",
    re.IGNORECASE,
)

# New-style arXiv ID: YYMM.NNNN or YYMM.NNNNN (optional vN)
_ARXIV_NEW_RE = re.compile(
    r"^(?:arxiv\s*:\s*)?(\d{4}\.\d{4,5})(?:v\d+)?$",
    re.IGNORECASE,
)

# Old-style arXiv ID: archive(.class)?/YYMMNNN (optional vN)
_ARXIV_OLD_ARCHIVES = (
    "astro-ph|cond-mat|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math-ph|"
    "nlin|nucl-ex|nucl-th|physics|quant-ph|math|cs|q-bio|q-fin|stat|eess|econ|alg-geom|dg-ga|q-alg|funct-an|chao-dyn|adap-org|comp-gas|patt-sol|solv-int|acc-phys|ao-sci|atom-ph|bayes-an|chem-ph|mtrl-th|plasm-ph|supr-con"
)
_ARXIV_OLD_RE = re.compile(
    rf"^(?:arxiv\s*:\s*)?(({_ARXIV_OLD_ARCHIVES})(?:\.[A-Za-z-]+)?/\d{{7}})(?:v\d+)?$",
    re.IGNORECASE,
)

# INSPIRE literature URL: https://inspirehep.net/literature/451647
_INSPIRE_URL_RE = re.compile(
    r"^https?://(?:www\.)?inspirehep\.net/(?:api/)?(?:literature|record)/(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)

# Explicit INSPIRE recid prefix or bare numeric ID
_INSPIRE_RECID_PREFIX_RE = re.compile(
    r"^(?:inspire|inspirehep|recid)\s*:\s*(\d+)$",
    re.IGNORECASE,
)
_BARE_INT_RE = re.compile(r"^\d{1,10}$")

# INSPIRE TeX key (e.g. Maldacena:1997re, CMS:2012qbp, O'Raifeartaigh:1975nky, Super-Kamiokande:1998kpq)
_INSPIRE_TEXKEY_RE = re.compile(
    r"^(?:texkey\s*:\s*)?([A-Za-z][A-Za-z0-9._'-]*:\d{4}[a-z]{2,4})$"
)

# DOI URL or prefixed/bare DOI
_DOI_RE = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)?(10\.\d{4,9}/\S+)$",
    re.IGNORECASE,
)

# SciX / NASA ADS URL or 19-char bibcode (e.g. 2015ApJS..219...21Z)
_SCIX_URL_RE = re.compile(
    r"^https?://(?:ui\.adsabs\.harvard\.edu|scixplorer\.org)/abs/([12]\d{3}[A-Za-z0-9.&]{14}[A-Za-z])(?:[/?#].*)?$",
    re.IGNORECASE,
)
_BIBCODE_RE = re.compile(
    r"^(?:bibcode\s*:\s*)?((?:18|19|20)\d{2}[A-Za-z0-9.&]{14}[A-Za-z])$"
)

# Lowercase continuation starters indicating a comma is part of a title rather than a separator
_PROSE_CONTINUATION_RE = re.compile(
    r"^(?:and|or|but|for|nor|with|without|from|into|onto|of|in|on|at|to|by|via|as|the|a|an|its|their|their|which|that|where|when|how|part|vol\.?|volume|ii|iii|iv)\b",
    re.IGNORECASE,
)


def classify_query(raw: str) -> ParsedQuery:
    """Classify a single trimmed citation string into a ParsedQuery."""
    text = raw.strip()

    # 1. INSPIRE URL
    m = _INSPIRE_URL_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.INSPIRE_RECID, value=m.group(1))

    # 2. SciX / ADS URL
    m = _SCIX_URL_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.BIBCODE, value=m.group(1))

    # 3. arXiv URL
    m = _ARXIV_URL_RE.match(text)
    if m:
        inner = m.group(1).strip()
        inner_clean = re.sub(r"v\d+$", "", inner, flags=re.IGNORECASE)
        return ParsedQuery(raw=text, kind=QueryKind.ARXIV, value=inner_clean)

    # 4. DOI (checked before arXiv so DOIs like 10.48550/arXiv.2401.12345 aren't misread)
    m = _DOI_RE.match(text)
    if m:
        doi_val = m.group(1).rstrip(".,;")
        # Special case: arXiv-minted DOI -> still a valid DOI, keep as DOI
        return ParsedQuery(raw=text, kind=QueryKind.DOI, value=doi_val)

    # 5. arXiv new-style ID
    m = _ARXIV_NEW_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.ARXIV, value=m.group(1))

    # 6. arXiv old-style ID
    m = _ARXIV_OLD_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.ARXIV, value=m.group(1))

    # 7. INSPIRE TeX key
    m = _INSPIRE_TEXKEY_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.INSPIRE_TEXKEY, value=m.group(1))

    # 8. INSPIRE numeric record ID
    m = _INSPIRE_RECID_PREFIX_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.INSPIRE_RECID, value=m.group(1))
    if _BARE_INT_RE.match(text):
        return ParsedQuery(raw=text, kind=QueryKind.INSPIRE_RECID, value=text)

    # 9. ADS / SciX bibcode
    m = _BIBCODE_RE.match(text)
    if m:
        return ParsedQuery(raw=text, kind=QueryKind.BIBCODE, value=m.group(1))

    # 10. Fallback: treat as paper title
    return ParsedQuery(raw=text, kind=QueryKind.TITLE, value=text)


def _is_structured_identifier(token: str) -> bool:
    return classify_query(token).kind != QueryKind.TITLE


def _split_csv_line(line: str) -> list[str]:
    reader = csv.reader(io.StringIO(line), skipinitialspace=True)
    parts: list[str] = []
    for row in reader:
        for cell in row:
            cell = cell.strip()
            if cell:
                parts.append(cell)
    return parts


def _looks_like_single_title_with_commas(parts: list[str], *, multiline_input: bool) -> bool:
    """Heuristic: determine if comma-separated prose parts belong to one paper title."""
    if len(parts) <= 1:
        return True
    # If any part starts lowercase or with a prose conjunction/preposition, it's one title
    for part in parts[1:]:
        if not part:
            continue
        if part[0].islower() or _PROSE_CONTINUATION_RE.match(part):
            return True
    # In a multi-line file where none of the parts are identifiers, each line is usually one title
    if multiline_input:
        return True
    return False


def parse_input_text(
    text: str,
    *,
    delimiter: str = "auto",
) -> list[ParsedQuery]:
    """Parse comma- or line-separated input text into a list of ParsedQuery objects.

    Args:
        text: Raw input containing arXiv IDs, INSPIRE codes, DOIs, bibcodes, or titles.
        delimiter: One of "auto" (default), "line", or "comma".
            - "auto": Handles line-separated and comma-separated lists, quote-aware CSV
              items (e.g. '"Title, with comma", 1207.7214'), and preserves unquoted titles
              containing commas when appropriate.
            - "line": Treats each non-empty, non-comment line as a single entry.
            - "comma": Splits on both newlines and commas (respecting double quotes).
    """
    if delimiter not in {"auto", "line", "comma"}:
        raise ValueError(f"Unsupported delimiter mode: {delimiter!r}. Expected 'auto', 'line', or 'comma'.")

    raw_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not raw_lines:
        return []

    multiline_input = len(raw_lines) > 1
    items: list[str] = []

    for line in raw_lines:
        if delimiter == "line":
            items.append(line)
            continue

        if delimiter == "comma":
            items.extend(_split_csv_line(line))
            continue

        # delimiter == "auto"
        if "," not in line:
            # Strip surrounding quotes if the entire line was quoted
            if len(line) >= 2 and line[0] == '"' and line[-1] == '"':
                items.extend(_split_csv_line(line))
            else:
                items.append(line)
            continue

        # If the line contains quotes, use quote-aware CSV splitting
        if '"' in line:
            items.extend(_split_csv_line(line))
            continue

        parts = [p.strip() for p in line.split(",") if p.strip()]
        if not parts:
            continue

        # If any comma-separated token is a structured identifier (arXiv, texkey, recid, DOI, etc.),
        # split the line on commas.
        if any(_is_structured_identifier(p) for p in parts):
            items.extend(parts)
        elif _looks_like_single_title_with_commas(parts, multiline_input=multiline_input):
            items.append(line)
        else:
            items.extend(parts)

    return [classify_query(item) for item in items if item.strip()]


def parse_input_items(items: Iterable[str]) -> list[ParsedQuery]:
    """Classify a pre-split iterable of citation strings."""
    return [classify_query(item) for item in items if item and item.strip()]
