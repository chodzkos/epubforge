"""Czyszczenie serii niewidocznych znaków w tekście (czysta funkcja).

Używane przez regułę ``clean_invisible`` fixera typografii
(:mod:`epubforge.fixers.typography`, ``epubforge typo --clean-invisible``, opcja
eksportu KFX). Usuwa serie **co najmniej trzech** kolejnych znaków z wybranego
zbioru (:data:`INVISIBLE_CHARS`) — zwykle śmieci po konwersjach (np. wielokrotne
U+200B/U+FEFF). Celowo zachowujemy:

* **miękki łącznik U+00AD** — NIGDY nie należy do zbioru ani do usuwanej serii
  (rozdziela serie, więc ``ZWSP SHY ZWSP`` zostaje bez zmian);
* **pojedyncze i podwójne** znaki — np. ZWJ w sekwencjach emoji;
* **emoji** — seria stojąca MIĘDZY dwoma znakami emoji, zawierająca ZWJ, jest
  zwijana do jednego ZWJ (sekwencja emoji pozostaje złączona);
* selektory wariantu (U+FE0F) i znaki kierunku (LRM/RLM) — nie należą do zbioru.

Pomijanie ``style``/``script``/``code`` i atrybutów zapewnia przejście fixera typografii.
"""

from __future__ import annotations

import re

INVISIBLE_CHARS = frozenset(
    {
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


__all__ = ["INVISIBLE_CHARS", "MIN_RUN", "clean_invisible_runs"]
