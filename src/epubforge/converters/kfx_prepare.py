"""Przygotowanie tymczasowej kopii EPUB-a przed eksportem KFX.

Źródło użytkownika jest otwierane TYLKO do odczytu — wszystkie zmiany trafiają do
nowego pliku ``target`` (``Epub.save(output_path)`` = zapis „obok", bez backupu i bez
modyfikacji wejścia). Kolejność kroków:

1. (opcjonalnie) podstawowy CSS fixer (``fix_epub_first``);
2. (opcjonalnie) czyszczenie serii ≥ 3 niewidocznych znaków — reguła
   ``clean_invisible`` fixera typografii (ta sama co ``epubforge typo --clean-invisible``);
3. (opcjonalnie) naprawa spacji w nazwach zasobów;
4. tylko profil ``kindle-pl-kfx`` (``kindle_pl``): SHY Pyphen + obejście językowe
   Kindle — gdy książka jest polska (``dc:language``); inaczej ostrzeżenie.

Całość jest idempotentna: ponowne przygotowanie przygotowanego pliku nic nie zmienia.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from epubforge.converters.to_epub import ConversionWarning
from epubforge.core import Epub
from epubforge.fixers import CssFixOptions, TypographyOptions, fix_css, fix_typography
from epubforge.fixers.kindle_lang import (
    KindleLangReport,
    apply_kindle_pl_workaround,
    book_language,
    is_polish,
)
from epubforge.fixers.resource_spaces import repair_resource_spaces
from epubforge.fixers.typography import RULE_INVISIBLE

logger = logging.getLogger(__name__)

WARNING_NOT_POLISH = "not_polish_book"
WARNING_SPACES_RENAMED = "resources_renamed"

# Tylko reguła niewidocznych znaków — reszta typografii zostaje bez zmian.
_INVISIBLE_ONLY = TypographyOptions(
    fix_quotes=False,
    fix_dashes=False,
    fix_ellipsis=False,
    nbsp_single_letters=False,
    nbsp_numbers_units=False,
    clean_invisible=True,
)


@dataclass(frozen=True)
class PrepareOptions:
    """Opcje przygotowania EPUB-a.

    Attributes:
        kindle_pl: SHY + obejście językowe Kindle (profil ``kindle-pl-kfx``).
        clean_invisible: usuwanie serii ≥ 3 niewidocznych znaków (bez U+00AD).
        repair_spaces: naprawa spacji w nazwach zasobów.
        fix_css_first: podstawowy CSS fixer na kopii.
    """

    kindle_pl: bool = False
    clean_invisible: bool = False
    repair_spaces: bool = False
    fix_css_first: bool = True


@dataclass
class PrepareReport:
    """Raport przygotowania: język, zastosowane kroki i ostrzeżenia."""

    book_language: str = ""
    workaround_applied: bool = False
    invisible_runs_removed: int = 0
    renamed: dict[str, str] = field(default_factory=dict)
    hyphenation: KindleLangReport | None = None
    warnings: list[ConversionWarning] = field(default_factory=list)


def prepare_kfx_epub(source: Path, target: Path, options: PrepareOptions) -> PrepareReport:
    """Tworzy ``target`` — przygotowaną kopię ``source`` (źródło pozostaje nietknięte).

    Raises:
        EpubError: gdy źródło nie jest poprawnym EPUB-em (podklasy z ``core.exceptions``).
    """
    report = PrepareReport()
    with Epub(Path(source)) as epub:
        if options.fix_css_first:
            fix_css(epub, CssFixOptions())
        if options.clean_invisible:
            totals = fix_typography(epub, _INVISIBLE_ONLY).totals()
            report.invisible_runs_removed = totals[RULE_INVISIBLE]
        if options.repair_spaces:
            report.renamed = repair_resource_spaces(epub)
            if report.renamed:
                report.warnings.append(
                    ConversionWarning(
                        WARNING_SPACES_RENAMED,
                        f"Zmieniono nazwy {len(report.renamed)} zasobów ze spacjami (tylko w kopii).",
                    )
                )
        report.book_language = book_language(epub)
        if options.kindle_pl:
            _apply_language_workaround(epub, report)
        epub.save(Path(target))
    return report


def _apply_language_workaround(epub: Epub, report: PrepareReport) -> None:
    """Stosuje obejście tylko dla polskiej książki; dla innej zapisuje ostrzeżenie."""
    if not is_polish(report.book_language):
        language = report.book_language or "?"
        report.warnings.append(
            ConversionWarning(
                WARNING_NOT_POLISH,
                f"Książka nie jest polska (dc:language={language}) — pominięto dzielenie "
                "wyrazów i obejście językowe Kindle.",
            )
        )
        return
    report.hyphenation = apply_kindle_pl_workaround(epub)
    report.workaround_applied = True


__all__ = ["PrepareOptions", "PrepareReport", "prepare_kfx_epub"]
