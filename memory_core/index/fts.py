from __future__ import annotations

import math

from memory_core._icu import character_category, lowercase, normalize_nfc, normalize_nfd, uppercase
from memory_core.config import DECEMBER_VERSIONS, OpenClawVersion
from memory_core.index._sqlite_unicode61 import DIACRITIC, MARK
from memory_core.index.keywords import extract_keywords


def _unicode_word_tokens(raw: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    for char in raw:
        if char.isalnum() or char == "_":
            current.append(char)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return [token.strip() for token in tokens if token.strip()]


def unicode_word_tokens(text: str) -> list[str]:
    words = []
    current = []
    for char in text:
        category = character_category(char)
        # Unicode letters/numbers or "_" start a word. A combining mark may continue it.
        if (
            char == "_" or 1 <= category <= 5 or 9 <= category <= 11 or (current and 6 <= category <= 8)
        ):
            current.append(char)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def _simple_fold(character: str) -> str:
    upper = uppercase(character)
    folded = lowercase(upper if len(upper) == 1 else character)
    return folded if len(folded) == 1 else character


def _unicode61_key(term: str) -> str:
    key = []
    for char in term:
        if DIACRITIC.fullmatch(char):
            continue
        if MARK.fullmatch(char):
            key.append(" ")
            continue
        parts = normalize_nfd(char)
        if len(parts) == 2 and DIACRITIC.fullmatch(parts[1]):
            base = _simple_fold(parts[0])
            if "a" <= base <= "z":
                key.append(base)
                continue
        key.append(_simple_fold(char))
    # Query terms contain only Unicode letters, marks, numbers and underscores.
    return " ".join("".join(key).split())


def _unicode61_match_clause(term: str) -> str:
    forms: dict[str, str] = {}
    # Preserve the original spelling of the first equivalent form.
    for form in dict.fromkeys((term, normalize_nfc(term), normalize_nfd(term))):
        forms.setdefault(_unicode61_key(form), f'"{form}"')
    return next(iter(forms.values())) if len(forms) == 1 else "(" + " OR ".join(forms.values()) + ")"


def build_fts_query(raw: str, *, openclaw_version: OpenClawVersion = "v2026.9.9") -> str | None:
    if openclaw_version in DECEMBER_VERSIONS:
        terms = dict.fromkeys(unicode_word_tokens(raw))
        return " AND ".join(_unicode61_match_clause(term) for term in terms) or None
    tokens = _unicode_word_tokens(raw)
    if not tokens:
        return None
    double_quote = chr(34)
    quoted = [f"{double_quote}{token.replace(double_quote, '')}{double_quote}" for token in tokens]
    return " AND ".join(quoted)


def build_fallback_fts_query(query: str) -> str | None:
    """Build December's single OR query after both precise retrieval surfaces were empty."""
    terms = dict.fromkeys(unicode_word_tokens(query))

    def canonical_key(term: str) -> str:
        return "".join(_simple_fold(char) for char in normalize_nfc(term))

    keys = {canonical_key(term) for term in terms}
    expanded = extract_keywords(normalize_nfc(query))[:6]
    for term in unicode_word_tokens(" ".join(expanded)):
        key = canonical_key(term)
        if key not in keys:
            keys.add(key)
            terms[term] = None
    return " OR ".join(_unicode61_match_clause(term) for term in terms) or None


def bm25_rank_to_score(rank: float) -> float:
    if not math.isfinite(rank):
        return 1 / (1 + 999)
    if rank < 0:
        relevance = -rank
        return relevance / (1 + relevance)
    return 1 / (1 + rank)
