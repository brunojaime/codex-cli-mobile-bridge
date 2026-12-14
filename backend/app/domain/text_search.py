"""Forgiving text search shared by project and chat lists.

Ignores case, accents, spaces, hyphens and underscores, and matches every
word of the query independently: "nienfos gestión" finds "nienfos-gestion".
"""

from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.casefold()


def search_key(text: str | None) -> str:
    """Compact form of ``text``: folded, only letters and digits."""
    return _NON_ALNUM.sub("", _fold(text or ""))


def search_terms(query: str | None) -> list[str]:
    """Words of ``query`` in compact form; empty words are dropped."""
    return [term for term in _NON_ALNUM.split(_fold(query or "")) if term]


def matches_search(query: str | None, *fields: str | None) -> bool:
    terms = search_terms(query)
    if not terms:
        return True
    haystack = search_key(" ".join(field or "" for field in fields))
    return all(term in haystack for term in terms)
