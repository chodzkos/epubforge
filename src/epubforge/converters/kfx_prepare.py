"""Przygotowanie tymczasowego EPUB-a dla profilu ``kindle-pl-kfx``.

Źródło użytkownika jest otwierane TYLKO do odczytu — wszystkie zmiany trafiają do
nowego pliku ``target`` (``Epub.save(output_path)`` = zapis „obok", bez backupu i bez
modyfikacji wejścia). Kolejność kroków:

1. (opcjonalnie) podstawowy CSS fixer — jak ``fix_epub_first`` w zwykłym eksporcie KFX;
2. (opcjonalnie) czyszczenie serii ≥ 3 niewidocznych znaków;
3. (opcjonalnie) naprawa spacji w nazwach zasobów;
4. dzielenie wyrazów Pyphen + obejście językowe Kindle — tylko gdy ``hyphenate`` jest
   włączone **i** książka jest polska (``dc:language``); w przeciwnym razie krok jest
   pomijany (z ostrzeżeniem dla niepolskiej książki).

Całość jest idempotentna: ponowne przygotowanie przygotowanego pliku nic nie zmienia.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from epubforge.converters.to_epub import ConversionWarning
from epubforge.core import Epub
from epubforge.fixers import CssFixOptions, fix_css
from epubforge.fixers.invisible_chars import clean_invisible
from epubforge.fixers.kindle_lang import (
    KindleLangOptions,
    KindleLangReport,
    apply_kindle_pl_workaround,
    book_language,
    is_polish,
)
from epubforge.fixers.resource_spaces import repair_resource_spaces

logger = logging.getLogger(__name__)

WARNING_NOT_POLISH = "not_polish_book"
WARNING_MISSING_DICTIONARY = "missing_hyphenation_dictionary"
WARNING_SPACES_RENAMED = "resources_renamed"


@dataclass(frozen=True)
class PrepareOptions:
    """Opcje przygotowania EPUB-a.

    Attributes:
        hyphenate: dzielenie wyrazów + obejście językowe (tylko polska książka).
        clean_invisible: usuwanie serii ≥ 3 niewidocznych znaków.
        repair_spaces: naprawa spacji w nazwach zasobów.
        fix_css_first: podstawowy CSS fixer na kopii.
    """

    hyphenate: bool = True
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


def prepare_kindle_pl_epub(source: Path, target: Path, options: PrepareOptions) -> PrepareReport:
    """Tworzy ``target`` — przygotowaną kopię ``source`` (źródło pozostaje nietknięte).

    Raises:
        EpubError: gdy źródło nie jest poprawnym EPUB-em (podklasy z ``core.exceptions``).
    """
    report = PrepareReport()
    with Epub(Path(source)) as epub:
        if options.fix_css_first:
            fix_css(epub, CssFixOptions())
        if options.clean_invisible:
            report.invisible_runs_removed = clean_invisible(epub)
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
        if options.hyphenate:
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
    lang_report = apply_kindle_pl_workaround(epub, KindleLangOptions())
    report.hyphenation = lang_report
    report.workaround_applied = True
    for language in sorted(lang_report.missing_dictionaries):
        report.warnings.append(
            ConversionWarning(
                WARNING_MISSING_DICTIONARY,
                f"Brak słownika Pyphen dla języka {language} — fragmenty w tym języku "
                "pozostały bez dzielenia.",
            )
        )


__all__ = ["PrepareOptions", "PrepareReport", "prepare_kindle_pl_epub"]
