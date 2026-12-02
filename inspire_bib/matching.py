"""Title normalization and similarity scoring for exact vs best-fit matching."""

from __future__ import annotations

import difflib
import re
import unicodedata


_LATEX_CMD_RE = re.compile(r"\\[a-zA-Z]+\s*")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_title(title: str) -> str:
    """Normalize a paper title for comparison (strips LaTeX braces/math, punctuation, case)."""
    if not title:
        return ""
    text = unicodedata.normalize("NFKD", title)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    # Remove LaTeX math delimiters and braces while preserving inner characters
    text = text.replace("$", "").replace("{", "").replace("}", "")
    # Replace common dash types with spaces so hyphenation differences match cleanly
    text = text.replace("---", " ").replace("--", " ").replace("—", " ").replace("–", " ").replace("-", " ")
    # Strip simple TeX formatting commands (e.g. \textrm, \emph)
    text = _LATEX_CMD_RE.sub(" ", text)
    text = text.lower()
    text = _NON_ALNUM_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def title_similarity(query: str, candidate: str) -> tuple[bool, float]:
    """Compare a query title to a candidate title.

    Returns:
        `(is_exact, score)` where `score` is in `[0.0, 1.0]`.
    """
    norm_q = normalize_title(query)
    norm_c = normalize_title(candidate)
    if not norm_q or not norm_c:
        return False, 0.0

    if norm_q == norm_c:
        return True, 1.0

    seq_ratio = difflib.SequenceMatcher(None, norm_q, norm_c).ratio()

    q_tokens = set(norm_q.split())
    c_tokens = set(norm_c.split())
    overlap = len(q_tokens & c_tokens)
    union = len(q_tokens | c_tokens)
    jaccard = overlap / union if union else 0.0

    # Reward high containment when the user provides a prefix/shortened title (at least 3 tokens)
    if len(q_tokens) >= 3 and overlap >= 2:
        containment = overlap / len(q_tokens)
        token_score = 0.55 * jaccard + 0.45 * containment
        score = max(seq_ratio, token_score)
    else:
        score = max(seq_ratio, jaccard)

    return False, min(score, 0.999)


def best_title_match(query: str, candidate_titles: list[str]) -> tuple[bool, float]:
    """Return the best `(is_exact, score)` across all title variants of a record."""
    best_exact = False
    best_score = 0.0
    for cand in candidate_titles:
        is_exact, score = title_similarity(query, cand)
        if is_exact:
            return True, 1.0
        if score > best_score:
            best_score = score
    return best_exact, best_score


def sanitize_search_phrase(text: str) -> str:
    """Clean a title string for safe use inside quoted API search queries."""
    cleaned = text.replace('"', " ").replace("\\", " ")
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def sanitize_search_keywords(text: str) -> str:
    """Extract clean alphanumeric search keywords for unquoted fallback queries."""
    norm = normalize_title(text)
    return norm
