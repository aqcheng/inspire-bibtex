"""Merge newly resolved citations into an existing BibTeX (.bib) file cleanly."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .bibtex import BibTeXEntry, _find_matching_delim, _parse_entry_body, parse_bibtex_entry
from .resolver import ResolutionReport, Source

_DIVIDER = "% " + "=" * 76
_DIVIDER_RE = re.compile(r"^%\s*={10,}\s*$")
_SECTION_EXACT_RE = re.compile(r"^%\s*Exact Matches\s*$", re.IGNORECASE)
_SECTION_BEST_FIT_RE = re.compile(r"^%\s*Best Fit Matches\s*$", re.IGNORECASE)
_SECTION_UNMATCHED_RE = re.compile(r"^%\s*Unmatched Queries\s*$", re.IGNORECASE)
_UNMATCHED_ITEM_RE = re.compile(r"^%\s*-\s*(.+?)\s*:\s*(.*)$")


@dataclass
class ExistingEntry:
    """An entry parsed from an existing `.bib` file along with any attached comments."""

    entry: BibTeXEntry
    raw_text: str
    leading_comments: list[str] = field(default_factory=list)


@dataclass
class ExistingBibFile:
    """Structured sections parsed from an existing `.bib` file."""

    preamble_blocks: list[str] = field(default_factory=list)
    exact_entries: list[ExistingEntry] = field(default_factory=list)
    best_fit_entries: list[ExistingEntry] = field(default_factory=list)
    unmatched_items: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class MergeStats:
    """Summary counts for a `.bib` file merge/update operation."""

    added_exact: int = 0
    updated_exact: int = 0
    promoted_to_exact: int = 0
    added_best_fit: int = 0
    updated_best_fit: int = 0
    skipped_already_exact: int = 0
    unmatched: int = 0


def entry_identifiers(entry: BibTeXEntry) -> set[str]:
    """Build normalized canonical identifiers to detect duplicate/updated BibTeX entries."""
    ids: set[str] = set()
    if entry.cite_key:
        ids.add(f"key:{entry.cite_key.strip().lower()}")

    url = entry.get_field_text("url")
    if url and url.strip():
        ids.add(f"url:{url.strip().rstrip('/').lower()}")

    adsurl = entry.get_field_text("adsurl")
    if adsurl and adsurl.strip():
        ids.add(f"url:{adsurl.strip().rstrip('/').lower()}")

    eprint = entry.get_field_text("eprint")
    if eprint and eprint.strip():
        clean_ep = re.sub(r"^arxiv\s*:\s*", "", eprint.strip(), flags=re.IGNORECASE)
        clean_ep = re.sub(r"v\d+$", "", clean_ep, flags=re.IGNORECASE)
        if clean_ep:
            ids.add(f"eprint:{clean_ep.lower()}")

    doi = entry.get_field_text("doi")
    if doi and doi.strip():
        clean_doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", doi.strip(), flags=re.IGNORECASE)
        if clean_doi:
            ids.add(f"doi:{clean_doi.lower()}")

    return ids


def _scan_raw_blocks(text: str) -> list[tuple[int, int, str, str]]:
    """Return `(start, end, entry_type, body)` for every top-level `@type{...}` block."""
    blocks: list[tuple[int, int, str, str]] = []
    n = len(text)
    i = 0
    while i < n:
        at_pos = text.find("@", i)
        if at_pos == -1:
            break
        # Ignore '@' inside comment lines (lines starting with '%')
        line_start = text.rfind("\n", 0, at_pos) + 1
        if text[line_start:at_pos].lstrip().startswith("%"):
            next_nl = text.find("\n", at_pos)
            i = n if next_nl == -1 else next_nl + 1
            continue

        j = at_pos + 1
        while j < n and (text[j].isalnum() or text[j] in "_-"):
            j += 1
        entry_type = text[at_pos + 1 : j].strip()
        if not entry_type:
            i = at_pos + 1
            continue

        while j < n and text[j].isspace():
            j += 1
        if j >= n or text[j] not in "{(":
            i = j + 1
            continue

        open_delim = text[j]
        close_delim = "}" if open_delim == "{" else ")"
        end_pos = _find_matching_delim(text, j, open_delim, close_delim)
        if end_pos == -1:
            break

        blocks.append((at_pos, end_pos + 1, entry_type, text[j + 1 : end_pos]))
        i = end_pos + 1
    return blocks


def _process_gap_text(
    gap: str,
    current_section: str,
    unmatched_items: list[tuple[str, str]],
) -> tuple[str, list[str]]:
    """Scan comment lines between entries for section banners, unmatched lines, and entry notes."""
    section = current_section
    pending_comments: list[str] = []

    for raw_line in gap.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _DIVIDER_RE.match(line):
            continue
        if _SECTION_EXACT_RE.match(line):
            section = "exact"
            pending_comments.clear()
            continue
        if _SECTION_BEST_FIT_RE.match(line):
            section = "best_fit"
            pending_comments.clear()
            continue
        if _SECTION_UNMATCHED_RE.match(line):
            section = "unmatched"
            pending_comments.clear()
            continue

        if section == "unmatched":
            m = _UNMATCHED_ITEM_RE.match(line)
            if m:
                unmatched_items.append((m.group(1).strip(), m.group(2).strip()))
            continue

        if line.startswith("%"):
            pending_comments.append(line)

    return section, pending_comments


def parse_existing_bib_file(text: str) -> ExistingBibFile:
    """Parse an existing `.bib` file into exact entries, best-fit entries, and unmatched items."""
    parsed = ExistingBibFile()
    if not text.strip():
        return parsed

    blocks = _scan_raw_blocks(text)
    section = "exact"
    cursor = 0

    for start, end, entry_type, body in blocks:
        gap = text[cursor:start]
        section, leading_comments = _process_gap_text(gap, section, parsed.unmatched_items)
        raw_block = text[start:end].strip()

        if entry_type.lower() in {"preamble", "string"}:
            parsed.preamble_blocks.append(raw_block)
        elif entry_type.lower() != "comment":
            entry = _parse_entry_body(entry_type, body)
            if entry is not None:
                item = ExistingEntry(
                    entry=entry,
                    raw_text=raw_block,
                    leading_comments=leading_comments,
                )
                if section == "best_fit":
                    parsed.best_fit_entries.append(item)
                else:
                    parsed.exact_entries.append(item)
        cursor = end

    # Process any trailing comments (including `% Unmatched Queries` at end of file)
    if cursor < len(text):
        _process_gap_text(text[cursor:], section, parsed.unmatched_items)

    return parsed


def _find_matching_index(entries: list[ExistingEntry], target_ids: set[str]) -> int | None:
    for idx, existing in enumerate(entries):
        if entry_identifiers(existing.entry) & target_ids:
            return idx
    return None


def merge_report_into_bibtex(
    existing_text: str,
    report: ResolutionReport,
    *,
    deduplicate: bool = True,
) -> tuple[str, MergeStats]:
    """Merge a `ResolutionReport` into existing `.bib` content and return `(merged_text, stats)`."""
    bib_file = parse_existing_bib_file(existing_text)
    stats = MergeStats()
    resolved_raw_queries: set[str] = set()

    # 1. Merge exact matches
    for res in report.exact_matches:
        if not res.bibtex:
            continue
        resolved_raw_queries.add(res.query.raw.strip().lower())
        new_entry = parse_bibtex_entry(res.bibtex)
        comments = ["% Source: SciX (fallback)"] if res.source == Source.SCIX else []
        new_item = ExistingEntry(
            entry=new_entry,
            raw_text=res.bibtex.strip(),
            leading_comments=comments,
        )

        if not deduplicate:
            bib_file.exact_entries.append(new_item)
            stats.added_exact += 1
            continue

        new_ids = entry_identifiers(new_entry)
        exact_idx = _find_matching_index(bib_file.exact_entries, new_ids)
        if exact_idx is not None:
            bib_file.exact_entries[exact_idx] = new_item
            stats.updated_exact += 1
            continue

        bf_idx = _find_matching_index(bib_file.best_fit_entries, new_ids)
        if bf_idx is not None:
            bib_file.best_fit_entries.pop(bf_idx)
            bib_file.exact_entries.append(new_item)
            stats.promoted_to_exact += 1
            continue

        bib_file.exact_entries.append(new_item)
        stats.added_exact += 1

    # 2. Merge best-fit matches
    for res in report.best_fit_matches:
        if not res.bibtex:
            continue
        resolved_raw_queries.add(res.query.raw.strip().lower())
        new_entry = parse_bibtex_entry(res.bibtex)
        src_label = "INSPIRE-HEP" if res.source == Source.INSPIRE else "SciX (fallback)"
        note = f'% Best fit for "{res.query.raw}" ({src_label}, similarity: {res.score:.2f})'
        new_item = ExistingEntry(
            entry=new_entry,
            raw_text=res.bibtex.strip(),
            leading_comments=[note],
        )

        if not deduplicate:
            bib_file.best_fit_entries.append(new_item)
            stats.added_best_fit += 1
            continue

        new_ids = entry_identifiers(new_entry)
        if _find_matching_index(bib_file.exact_entries, new_ids) is not None:
            stats.skipped_already_exact += 1
            continue

        bf_idx = _find_matching_index(bib_file.best_fit_entries, new_ids)
        if bf_idx is not None:
            bib_file.best_fit_entries[bf_idx] = new_item
            stats.updated_best_fit += 1
            continue

        bib_file.best_fit_entries.append(new_item)
        stats.added_best_fit += 1

    # 3. Merge unmatched items (remove any query that now succeeded; deduplicate by query)
    unmatched_map: dict[str, tuple[str, str]] = {}
    for q_text, reason in bib_file.unmatched_items:
        q_key = q_text.strip().lower()
        if q_key not in resolved_raw_queries:
            unmatched_map[q_key] = (q_text, reason)

    for res in report.unmatched:
        q_text = res.query.raw.strip()
        reason = res.error or "No match found"
        unmatched_map[q_text.lower()] = (q_text, reason)
        stats.unmatched += 1

    bib_file.unmatched_items = list(unmatched_map.values())
    return render_bib_file(bib_file), stats


def render_bib_file(bib_file: ExistingBibFile) -> str:
    """Render an `ExistingBibFile` with comment separators between exact and best-fit sections."""
    sections: list[str] = []

    if bib_file.preamble_blocks:
        sections.append("\n\n".join(bib_file.preamble_blocks))

    if bib_file.exact_entries:
        blocks = [f"{_DIVIDER}\n% Exact Matches\n{_DIVIDER}"]
        for item in bib_file.exact_entries:
            prefix = "\n".join(item.leading_comments) + "\n" if item.leading_comments else ""
            blocks.append(f"{prefix}{item.raw_text.strip()}")
        sections.append("\n\n".join(blocks))

    if bib_file.best_fit_entries:
        blocks = [f"{_DIVIDER}\n% Best Fit Matches\n{_DIVIDER}"]
        for item in bib_file.best_fit_entries:
            prefix = "\n".join(item.leading_comments) + "\n" if item.leading_comments else ""
            blocks.append(f"{prefix}{item.raw_text.strip()}")
        sections.append("\n\n".join(blocks))

    if bib_file.unmatched_items:
        lines = [_DIVIDER, "% Unmatched Queries", _DIVIDER]
        for q_text, reason in bib_file.unmatched_items:
            lines.append(f"% - {q_text}: {reason}")
        sections.append("\n".join(lines))

    if not sections:
        return ""
    return "\n\n".join(sections) + "\n"
