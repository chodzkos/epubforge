"""Konwersja EPUB do KFX — jeden transakcyjny potok przez wtyczkę Calibre KFX Output.

Każde wywołanie (:func:`to_kfx`, :func:`to_kfx_streaming`, GUI, receptury) idzie
przez :func:`epubforge.converters.kfx_profile.run_kfx_export`:
``calibre-debug -r "KFX Output" -- input.epub output.kfx`` z atomową podmianą wyniku.
Wtyczka sama steruje Kindle Previewerem — EpubForge NIE wywołuje Previewera
bezpośrednio i NIE używa ``ebook-convert`` jako drogi do KFX.

Zgodność wsteczna: ``engine`` (``auto``/``calibre``/``kindle-previewer``) jest
akceptowany jako alias i nie zmienia potoku. Profil ``kindle-pl-kfx`` dodaje
przygotowanie polskiej książki (SHY + obejście językowe); ``standard`` go nie robi.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from epubforge.converters._streaming import ProgressSink
from epubforge.converters.kfx_profile import KINDLE_PL_KFX, KfxConverterContext, run_kfx_export
from epubforge.converters.to_epub import ConversionResult
from epubforge.core.streaming import CancelCheck, LineSink

KfxEngine = Literal["calibre", "kindle-previewer", "auto"]
KfxProfile = Literal["standard", "kindle-pl-kfx"]
KFX_ENGINE_ALIASES: tuple[KfxEngine, ...] = ("auto", "calibre", "kindle-previewer")
_PROFILES = ("standard", KINDLE_PL_KFX)


@dataclass
class KfxOptions:
    """Opcje konwersji EPUB do KFX.

    Attributes:
        engine: alias zgodności wstecznej (``auto``/``calibre``/``kindle-previewer``) —
            każda wartość używa ``calibre-debug`` + KFX Output (wtyczka sama
            uruchamia Kindle Previewer).
        fix_epub_first: podstawowy CSS fixer na tymczasowej KOPII (źródło nietknięte).
        profile: ``standard`` albo ``kindle-pl-kfx`` (dodatkowo SHY Pyphen + obejście
            językowe dla polskiej książki).
        hyphenate: ``kindle-pl-kfx`` — ``False`` pomija SHY i obejście językowe.
        clean_invisible: usuń serie ≥ 3 niewidocznych znaków (reguła fixera typografii).
        repair_spaces: napraw spacje w nazwach zasobów kopii.
        timeout: limit czasu konwersji w sekundach (``None`` = domyślny limit runnera).
    """

    engine: KfxEngine = "auto"
    fix_epub_first: bool = True
    profile: KfxProfile = "standard"
    hyphenate: bool = True
    clean_invisible: bool = False
    repair_spaces: bool = False
    timeout: float | None = None

    def __post_init__(self) -> None:
        if self.profile not in _PROFILES:
            raise ValueError(
                f"Nieznany profile {self.profile!r}; dozwolone: {', '.join(_PROFILES)}"
            )
        if self.engine not in KFX_ENGINE_ALIASES:
            raise ValueError(
                f"Nieznany engine {self.engine!r}; dozwolone: {', '.join(KFX_ENGINE_ALIASES)}"
            )
        if self.timeout is not None and self.timeout <= 0:
            raise ValueError("timeout musi być dodatni")


def to_kfx(
    source: Path,
    target_dir: Path,
    options: KfxOptions | None = None,
    *,
    context: KfxConverterContext | None = None,
) -> ConversionResult:
    """Konwertuje EPUB do ``target_dir/<stem>.kfx`` (log w ``result.log``).

    ``context`` (z :func:`~epubforge.converters.kfx_profile.resolve_kfx_context`)
    pomija ponowną sondę zależności we wsadzie; ``None`` = świeża sonda.

    Raises:
        KfxDependencyError: brak wspólnej zależności (podklasa ``ConverterNotFoundError``).
        KfxExportError: błąd tej książki (podklasa ``ConversionError``).
    """
    actual = options if options is not None else KfxOptions()
    return run_kfx_export(source, target_dir, actual, context=context)


def to_kfx_streaming(
    source: Path,
    target_dir: Path,
    options: KfxOptions | None = None,
    *,
    on_line: LineSink,
    on_progress: ProgressSink | None = None,
    should_cancel: CancelCheck | None = None,
    context: KfxConverterContext | None = None,
) -> ConversionResult:
    """Strumieniowy wariant :func:`to_kfx` — log na żywo, postęp i anulowanie."""
    actual = options if options is not None else KfxOptions()
    return run_kfx_export(
        source,
        target_dir,
        actual,
        on_line=on_line,
        on_progress=on_progress,
        should_cancel=should_cancel,
        context=context,
    )
