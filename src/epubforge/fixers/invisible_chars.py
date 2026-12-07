"""Opcjonalne czyszczenie serii niewidocznych znaków (profil ``kindle-pl-kfx``).

Usuwa serie **co najmniej trzech** kolejnych znaków z wybranego zbioru
(:data:`INVISIBLE_CHARS`) z tekstu dokumentów XHTML. Takie serie to zwykle śmieci
po konwersjach (np. wielokrotne U+200B/U+FEFF), które psują łamanie linii i
wyszukiwanie na Kindle. Celowo zachowujemy:

* **pojedyncze i podwójne** znaki — m.in. pojedynczy miękki łącznik U+00AD (dzielenie
  wyrazów) czy ZWJ w sekwencjach emoji;
* **emoji** — seria stojąca MIĘDZY dwoma znakami emoji, zawierająca ZWJ, jest
  zwijana do jednego ZWJ (sekwencja emoji pozostaje złączona);
* selektory wariantu (U+FE0F) i znaki kierunku (LRM/RLM) — nie należą do zbioru;
* atrybuty, ``style`` i ``script`` — nie są ruszane.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urldefrag

from lxml import etree

from epubforge.core import Epub
from epubforge.core._xml_safe import parse_untrusted_document, serialize_document
from epubforge.core.publication_href import read_publication_member, resolve_publication_member

INVISIBLE_CHARS = frozenset(
    {
        "­",  # SOFT HYPHEN
        "᠎",  # MONGOLIAN VOWEL SEPARATOR
        "​",  # ZERO WIDTH SPACE
        "‌",  # ZERO WIDTH NON-JOINER
        "‍",  # ZERO WIDTH JOINER
        "⁠",  # WORD JOINER
        "⁡",  # FUNCTION APPLICATION
        "⁢",  # INVISIBLE TIMES
        "⁣",  # INVISIBLE SEPARATOR
        "⁤",  # INVISIBLE PLUS
        "﻿",  # ZERO WIDTH NO-BREAK SPACE / BOM
    }
)
MIN_RUN = 3
_ZWJ = "‍"
_RUN_RE = re.compile("[" + "".join(sorted(INVISIBLE_CHARS)) + "]{" + str(MIN_RUN) + ",}")
_SKIP_TAGS = frozenset({"style", "script"})
_HTML_MEDIA_TYPES = {"application/xhtml+xml", "text/html"}
# Zakresy piktogramów/emoji (przybliżenie Extended_Pictographic bez zależności).
_EMOJI_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x2300, 0x23FF),
    (0x2B00, 0x2BFF),
    (0xFE0F, 0xFE0F),
)


def _is_emoji(char: str) -> bool:
    """Czy znak należy do (przybliżonego) zakresu emoji/piktogramów."""
    code = ord(char)
    return any(low <= code <= high for low, high in _EMOJI_RANGES)


def clean_invisible_runs(text: str) -> tuple[str, int]:
    """Usuwa serie ≥ 3 wybranych niewidocznych znaków; zwraca ``(tekst, liczba_serii)``."""
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        start, end = match.span()
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        joined_emoji = before and after and _is_emoji(before) and _is_emoji(after)
        if joined_emoji and _ZWJ in match.group(0):
            return _ZWJ
        return ""

    cleaned = _RUN_RE.sub(replace, text)
    return cleaned, count


def clean_invisible(epub: Epub) -> int:
    """Czyści serie niewidocznych znaków w tekstach XHTML; zwraca liczbę usuniętych serii."""
    total = 0
    for item in epub.manifest:
        suffix = Path(urldefrag(item.href)[0]).suffix.lower()
        if item.media_type not in _HTML_MEDIA_TYPES and suffix not in {".xhtml", ".html"}:
            continue
        path = resolve_publication_member(epub.opf_path, item.href)
        original = read_publication_member(epub, path)
        if not _RUN_RE.search(original.decode("utf-8", errors="replace")):
            continue
        try:
            root, doctype = parse_untrusted_document(original)
        except (ValueError, etree.XMLSyntaxError):
            continue
        removed = _clean_tree(root)
        if removed:
            epub.write_file(path, serialize_document(root, doctype))
            total += removed
    return total


def _clean_tree(root: etree._Element) -> int:
    """Czyści ``text``/``tail`` w drzewie, pomijając ``style``/``script``."""
    removed = 0
    for element in root.iter():
        # Komentarze/PI: treść nietykalna, ale ich ``tail`` to zwykły tekst dokumentu.
        is_element = isinstance(element.tag, str)
        skip = not is_element or etree.QName(element.tag).localname.lower() in _SKIP_TAGS
        if element.text and not skip:
            element.text, count = clean_invisible_runs(element.text)
            removed += count
        if element.tail:
            element.tail, count = clean_invisible_runs(element.tail)
            removed += count
    return removed


__all__ = ["INVISIBLE_CHARS", "MIN_RUN", "clean_invisible", "clean_invisible_runs"]
