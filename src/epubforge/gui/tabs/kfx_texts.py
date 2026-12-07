"""Teksty (tooltipy, ostrzeżenia) zakładki Kindle — literały gettext dla Babel."""

from __future__ import annotations

from epubforge.i18n import _


def format_tooltip(value: str) -> str:
    """Zwraca tooltip formatu docelowego jako literal gettext dla Babel."""
    if value == "mobi":
        return _("MOBI — starszy, uniwersalny format Kindle")
    if value == "azw3":
        return _("AZW3 — format Kindle KF8 (Calibre)")
    return _("KFX — nowoczesny format Kindle (Calibre + wtyczka KFX Output)")


def kp3_warning() -> str:
    """Zwraca ostrzeżenie dla Kindle Previewer 3."""
    return _(
        "Kindle Previewer 3 jest eksperymentalny i bardziej wrażliwy na błędy EPUB. "
        "Przed konwersją usuń niestandardowe fonty, uprość CSS, unikaj wymuszonych "
        "marginesów i zostaw włączoną naprawę EPUB. Jeśli konwersja się nie powiedzie, "
        "wróć do silnika Calibre + wtyczka KFX Output."
    )


def kindlegen_warning() -> str:
    """Zwraca ostrzeżenie dla kindlegen."""
    return _(
        "kindlegen jest oficjalnie wycofany przez Amazon (utknął na wersji 2.9) i nie "
        "jest już rozwijany. Nadal tworzy poprawne pliki MOBI, ale zalecanym, "
        "nowocześniejszym silnikiem jest Calibre ebook-convert."
    )
