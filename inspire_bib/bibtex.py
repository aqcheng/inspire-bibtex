"""Brace-aware BibTeX parsing, transformation, and formatting utilities."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class BibTeXEntry:
    """Structured representation of a single BibTeX entry preserving original field values."""

    entry_type: str
    cite_key: str
    fields: list[tuple[str, str]] = field(default_factory=list)

    def _find_field_index(self, name: str) -> int | None:
        target = name.lower()
        for idx, (fname, _) in enumerate(self.fields):
            if fname.lower() == target:
                return idx
        return None

    def has_field(self, name: str) -> bool:
        return self._find_field_index(name) is not None

    def get_raw_field(self, name: str) -> str | None:
        idx = self._find_field_index(name)
        return self.fields[idx][1] if idx is not None else None

    def get_field_text(self, name: str) -> str | None:
        raw = self.get_raw_field(name)
        if raw is None:
            return None
        return unwrap_bibtex_value(raw)

    def set_field(self, name: str, value_text: str, *, prefer_quotes: bool = True) -> None:
        """Set or insert a BibTeX field, formatting the value safely."""
        formatted = format_bibtex_value(value_text, prefer_quotes=prefer_quotes)
        idx = self._find_field_index(name)
        if idx is not None:
            existing_name = self.fields[idx][0]
            self.fields[idx] = (existing_name, formatted)
        else:
            self.fields.append((name, formatted))

    def remove_field(self, name: str) -> bool:
        """Remove all fields matching `name` (case-insensitive). Returns True if removed."""
        target = name.lower()
        original_len = len(self.fields)
        self.fields = [(k, v) for k, v in self.fields if k.lower() != target]
        return len(self.fields) < original_len

    def render(self, indent: str = "    ") -> str:
        """Render back to BibTeX in INSPIRE-HEP's standard formatting style."""
        lines = [f"@{self.entry_type}{{{self.cite_key},"]
        for idx, (fname, raw_val) in enumerate(self.fields):
            trailing_comma = "," if idx < len(self.fields) - 1 else ""
            lines.append(f"{indent}{fname} = {raw_val}{trailing_comma}")
        lines.append("}")
        return "\n".join(lines)


def format_bibtex_value(value_text: str, *, prefer_quotes: bool = True) -> str:
    """Wrap a BibTeX string value in `"..."` (INSPIRE default) or `{...}` if it contains `"`."""
    if prefer_quotes and '"' not in value_text:
        return f'"{value_text}"'
    return f"{{{value_text}}}"


def unwrap_bibtex_value(raw_value: str) -> str:
    """Remove a single outer pair of `{...}` or `"..."` delimiters from a BibTeX value."""
    s = raw_value.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "{" and s[-1] == "}")):
        return s[1:-1]
    return s


def parse_bibtex_entries(bibtex_text: str) -> list[BibTeXEntry]:
    """Parse one or more BibTeX entries from raw text using a brace/quote-aware scanner."""
    entries: list[BibTeXEntry] = []
    n = len(bibtex_text)
    i = 0

    while i < n:
        at_pos = bibtex_text.find("@", i)
        if at_pos == -1:
            break

        # Read entry type
        j = at_pos + 1
        while j < n and (bibtex_text[j].isalnum() or bibtex_text[j] in "_-"):
            j += 1
        entry_type = bibtex_text[at_pos + 1 : j].strip()
        if not entry_type:
            i = at_pos + 1
            continue

        # Skip whitespace before opening brace/paren
        while j < n and bibtex_text[j].isspace():
            j += 1
        if j >= n or bibtex_text[j] not in "{(":
            i = j + 1
            continue

        open_delim = bibtex_text[j]
        close_delim = "}" if open_delim == "{" else ")"

        # Skip @comment, @preamble, @string blocks cleanly
        body_start = j + 1
        body_end = _find_matching_delim(bibtex_text, j, open_delim, close_delim)
        if body_end == -1:
            break

        if entry_type.lower() in {"comment", "preamble", "string"}:
            i = body_end + 1
            continue

        body = bibtex_text[body_start:body_end]
        entry = _parse_entry_body(entry_type, body)
        if entry is not None:
            entries.append(entry)

        i = body_end + 1

    return entries


def parse_bibtex_entry(bibtex_text: str) -> BibTeXEntry:
    """Parse the first BibTeX entry from `bibtex_text`, raising ValueError if none found."""
    entries = parse_bibtex_entries(bibtex_text)
    if not entries:
        raise ValueError("No valid BibTeX entry found in text.")
    return entries[0]


def _find_matching_delim(text: str, start: int, open_delim: str, close_delim: str) -> int:
    """Find the index of the closing delimiter matching `text[start]`, respecting quotes/braces."""
    depth = 0
    in_quotes = False
    quote_brace_depth = 0
    n = len(text)
    i = start
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if in_quotes:
            if ch == "{":
                quote_brace_depth += 1
            elif ch == "}":
                quote_brace_depth = max(0, quote_brace_depth - 1)
            elif ch == '"' and quote_brace_depth == 0:
                in_quotes = False
        else:
            if ch == '"' and depth == 1:
                in_quotes = True
                quote_brace_depth = 0
            elif ch == open_delim:
                depth += 1
            elif ch == close_delim:
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return -1


def _parse_entry_body(entry_type: str, body: str) -> BibTeXEntry | None:
    """Parse `cite_key, field1 = val1, field2 = val2` from inside an entry's braces."""
    comma_idx = body.find(",")
    if comma_idx == -1:
        cite_key = body.strip()
        return BibTeXEntry(entry_type=entry_type, cite_key=cite_key, fields=[]) if cite_key else None

    cite_key = body[:comma_idx].strip()
    fields: list[tuple[str, str]] = []

    i = comma_idx + 1
    n = len(body)

    while i < n:
        # Skip whitespace and stray commas
        while i < n and (body[i].isspace() or body[i] == ","):
            i += 1
        if i >= n:
            break

        # Read field name
        name_start = i
        while i < n and body[i] not in "=,} \t\r\n":
            i += 1
        field_name = body[name_start:i].strip()
        if not field_name:
            break

        # Skip whitespace up to '='
        while i < n and body[i].isspace():
            i += 1
        if i >= n or body[i] != "=":
            break
        i += 1  # consume '='

        # Skip whitespace before value
        while i < n and body[i].isspace():
            i += 1
        if i >= n:
            break

        raw_val, i = _read_field_value(body, i)
        fields.append((field_name, raw_val.strip()))

    return BibTeXEntry(entry_type=entry_type, cite_key=cite_key, fields=fields)


def _read_field_value(body: str, start: int) -> tuple[str, int]:
    """Read a BibTeX field value (supporting `{...}`, `"..."`, bare tokens, and `#` concat)."""
    n = len(body)
    i = start
    chunks: list[str] = []

    while i < n:
        while i < n and body[i].isspace():
            i += 1
        if i >= n:
            break

        ch = body[i]
        if ch == "{":
            val_start = i
            depth = 0
            while i < n:
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            chunks.append(body[val_start:i])
        elif ch == '"':
            val_start = i
            i += 1  # consume opening quote
            brace_depth = 0
            while i < n:
                c = body[i]
                if c == "\\" and i + 1 < n:
                    i += 2
                    continue
                if c == "{":
                    brace_depth += 1
                elif c == "}":
                    brace_depth = max(0, brace_depth - 1)
                elif c == '"' and brace_depth == 0:
                    i += 1
                    break
                i += 1
            chunks.append(body[val_start:i])
        else:
            val_start = i
            while i < n and body[i] not in ",# \t\r\n":
                i += 1
            chunks.append(body[val_start:i])

        # Check for BibTeX string concatenation `#`
        j = i
        while j < n and body[j].isspace():
            j += 1
        if j < n and body[j] == "#":
            chunks.append(" # ")
            i = j + 1
            continue
        break

    return "".join(chunks), i


def split_bibtex_authors(author_field_text: str) -> list[str]:
    """Split a BibTeX `author` string on top-level `and` (ignoring `and` inside `{...}`)."""
    text = re.sub(r"\s+", " ", author_field_text).strip()
    if not text:
        return []

    authors: list[str] = []
    brace_depth = 0
    token_start = 0
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        if ch == "{":
            brace_depth += 1
            i += 1
            continue
        if ch == "}":
            brace_depth = max(0, brace_depth - 1)
            i += 1
            continue

        if brace_depth == 0:
            # Look for whitespace-bounded "and" (case-insensitive)
            if (
                i > token_start
                and text[i - 1].isspace()
                and text[i : i + 3].lower() == "and"
                and (i + 3 < n and text[i + 3].isspace())
            ):
                segment = text[token_start:i].strip()
                if segment:
                    authors.append(segment)
                i += 3
                while i < n and text[i].isspace():
                    i += 1
                token_start = i
                continue
        i += 1

    last = text[token_start:].strip()
    if last:
        authors.append(last)
    return authors


_ARXIV_JOURNAL_PLACEHOLDER_RE = re.compile(
    r"^\s*(?:arXiv(?:\s+e-?prints|\s+preprint)?)\s*$",
    re.IGNORECASE,
)

_PUBLISHED_DOC_TYPES = {
    "book",
    "book chapter",
    "conference paper",
    "proceedings",
    "thesis",
}


def is_arxiv_only_without_publisher(
    entry: BibTeXEntry,
    *,
    inspire_metadata: dict[str, Any] | None = None,
) -> bool:
    """Return True if the entry is on arXiv and has no publisher / published venue."""
    eprint = entry.get_field_text("eprint")
    archive_prefix = (entry.get_field_text("archivePrefix") or "").strip().lower()
    has_arxiv_bib = bool(eprint) and (not archive_prefix or archive_prefix == "arxiv")

    has_arxiv_meta = bool(inspire_metadata and inspire_metadata.get("arxiv_eprints"))
    if not (has_arxiv_bib or has_arxiv_meta):
        return False

    # Check BibTeX fields for any publisher or real publication venue
    for pub_field in ("publisher", "booktitle", "school", "institution"):
        val = entry.get_field_text(pub_field)
        if val and val.strip():
            return False

    journal = entry.get_field_text("journal")
    if journal and journal.strip() and not _ARXIV_JOURNAL_PLACEHOLDER_RE.match(journal):
        return False

    # Check INSPIRE metadata for publisher / publication info if available
    if inspire_metadata:
        for pub in inspire_metadata.get("publication_info") or []:
            if any(
                pub.get(k)
                for k in (
                    "journal_title",
                    "pubinfo_freetext",
                    "parent_record",
                    "parent_isbn",
                    "conference_record",
                )
            ):
                return False
        for imprint in inspire_metadata.get("imprints") or []:
            if imprint.get("publisher"):
                return False
        if inspire_metadata.get("book_series"):
            return False
        doc_types = {str(dt).lower() for dt in (inspire_metadata.get("document_type") or [])}
        if doc_types & _PUBLISHED_DOC_TYPES:
            return False

    return True


def _extract_inspire_authors(inspire_metadata: dict[str, Any]) -> list[str]:
    """Extract author full names from INSPIRE JSON metadata (excluding pure editors/supervisors)."""
    names: list[str] = []
    for author in inspire_metadata.get("authors") or []:
        roles = author.get("inspire_roles")
        if roles and "author" not in roles:
            continue
        full_name = (author.get("full_name") or "").strip()
        if full_name:
            names.append(full_name)
    return names


def truncate_entry_authors(
    entry: BibTeXEntry,
    *,
    max_authors: int = 10,
    inspire_metadata: dict[str, Any] | None = None,
) -> None:
    """Enforce author truncation at `max_authors` + `and others` (BibTeX for "et al.").

    Note: INSPIRE-HEP's native BibTeX truncates papers with >10 authors down to just
    1 author (`First, A. and others`). When `inspire_metadata` is supplied and contains
    more than `max_authors` authors, we restore the first `max_authors` authors from
    the JSON metadata followed by `and others`.
    """
    if max_authors <= 0:
        return

    # Case 1: INSPIRE JSON metadata gives us the full author list
    if inspire_metadata is not None:
        json_authors = _extract_inspire_authors(inspire_metadata)
        if len(json_authors) > max_authors:
            truncated = " and ".join(json_authors[:max_authors]) + " and others"
            entry.set_field("author", truncated, prefer_quotes=True)
            return
        if json_authors:
            # <= max_authors: preserve INSPIRE's native BibTeX author string verbatim
            return

    # Case 2: No INSPIRE metadata (e.g. SciX fallback or standalone BibTeX transform)
    raw_author = entry.get_field_text("author")
    if not raw_author:
        return

    authors = split_bibtex_authors(raw_author)
    if not authors:
        return

    had_others = authors[-1].strip().lower() == "others"
    real_authors = authors[:-1] if had_others else authors

    if len(real_authors) > max_authors:
        truncated = " and ".join(real_authors[:max_authors]) + " and others"
        # Preserve brace style if original used braces (common on SciX)
        raw_token = entry.get_raw_field("author") or ""
        prefer_quotes = raw_token.startswith('"')
        entry.set_field("author", truncated, prefer_quotes=prefer_quotes)


def transform_inspire_bibtex(
    bibtex_text: str,
    *,
    inspire_url: str,
    inspire_metadata: dict[str, Any] | None = None,
    max_authors: int = 10,
    arxiv_only_as_misc: bool = True,
) -> str:
    """Apply all INSPIRE-HEP BibTeX rules while preserving INSPIRE's native formatting.

    Rules applied:
    1. Keep all native INSPIRE BibTeX fields and formatting.
    2. Set/insert `url` to the INSPIRE-HEP record link.
    3. Use `@misc` if the entry has no publisher (only on arXiv).
    4. Truncate papers with more than `max_authors` authors to `max_authors` + `and others`.
    """
    entry = parse_bibtex_entry(bibtex_text)

    if arxiv_only_as_misc and is_arxiv_only_without_publisher(
        entry, inspire_metadata=inspire_metadata
    ):
        entry.entry_type = "misc"

    truncate_entry_authors(
        entry,
        max_authors=max_authors,
        inspire_metadata=inspire_metadata,
    )

    entry.set_field("url", inspire_url, prefer_quotes=True)
    return entry.render()


def transform_scix_bibtex(
    bibtex_text: str,
    *,
    max_authors: int = 10,
    arxiv_only_as_misc: bool = True,
    exclude_abstract: bool = True,
) -> str:
    """Transform a SciX / NASA ADS BibTeX entry cleanly.

    Rules applied:
    1. Exclude `abstract` field if present.
    2. Use `@misc` if the entry has no publisher (only on arXiv).
    3. Truncate papers with more than `max_authors` authors to `max_authors` + `and others`.
    """
    entry = parse_bibtex_entry(bibtex_text)

    if exclude_abstract:
        entry.remove_field("abstract")

    if arxiv_only_as_misc and is_arxiv_only_without_publisher(entry):
        entry.entry_type = "misc"

    truncate_entry_authors(entry, max_authors=max_authors)
    return entry.render()
