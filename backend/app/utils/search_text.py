"""Normalize text so that search ignores case and accents in every script."""

import unicodedata
from typing import Optional


def build_search_text(*parts: Optional[str]) -> str:
    """
    Join and normalize texts for searching.

    SQLite's ``lower()`` only knows ASCII, so this runs in Python: "КИНО" matches "Кино", "Bjork"
    matches "Björk" and "елка" matches "Ёлка".

    Args:
        parts: Texts to join, usually title, artist and album. Empty ones are skipped.

    Returns:
        The text in lower case and without accents.
    """
    text = unicodedata.normalize("NFKD", " ".join(part for part in parts if part))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()


def like_patterns(query: str) -> list[str]:
    r"""
    Return one LIKE pattern per word of a query, for use with ``ESCAPE '\'``.

    Args:
        query: What the user typed.
    """
    words = build_search_text(query).split()
    escaped = [w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") for w in words]
    return [f"%{word}%" for word in escaped]
