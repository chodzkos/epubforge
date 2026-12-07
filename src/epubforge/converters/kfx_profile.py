"""Profil eksportu ``kindle-pl-kfx`` — polski EPUB → KFX przez ``calibre-debug``.

Jeden potok dla wariantu synchronicznego i strumieniowego (różni je tylko to, czy
log idzie na żywo do ``on_line``):

1. walidacja wejścia i zależności — ``calibre-debug`` + wtyczka KFX Output AKTYWNA
   w instalacji Calibre, którą wskazuje ``calibre-debug`` (pytanie przez
   ``calibre-debug -c``, :mod:`epubforge.core.kfx_detection`); **bez** zastępczego
   Kindle Previewer. Gdy Calibre nie odpowie na pytanie, eksport i tak rusza
   (ostrzeżenie ``plugin_state_unknown``) — rozstrzyga jego wynik;
2. przygotowanie tymczasowego EPUB-a (:mod:`epubforge.converters.kfx_prepare`);
3. ``calibre-debug -r "KFX Output" -- input.epub output.kfx`` (wtyczka domyślnie
   tworzy dokument typu PDOC); oba pliki leżą w prywatnym, ukrytym katalogu
   tymczasowym W KATALOGU DOCELOWYM — wrapper Wine/Podman musi widzieć tylko ten katalog;
4. wynik jest przyjmowany tylko gdy: kod wyjścia 0, w logu brak linii z ``ERROR:``
   i powstał NIEPUSTY plik; wtedy ``os.replace`` atomowo podmienia ``<stem>.kfx``.

Błąd, timeout i anulowanie nie dotykają źródła ani istniejącego dobrego pliku KFX;
katalog tymczasowy jest zawsze sprzątany. Błędy niosą stabilną przyczynę ``cause``.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

from epubforge.converters.kfx_prepare import PrepareOptions, PrepareReport, prepare_kindle_pl_epub
from epubforge.converters.to_epub import ConversionResult, ConversionWarning
from epubforge.core.detection import Tools
from epubforge.core.exceptions import ConversionError, ConverterNotFoundError, EpubError
from epubforge.core.kfx_detection import PLUGIN_NAME, query_kfx_plugin
from epubforge.core.process import (
    DEFAULT_PROCESS_LIMITS,
    CancelCheck,
    LineSink,
    ProcessResult,
    parse_calibre_percent,
    run_process,
    run_process_streaming,
)

if TYPE_CHECKING:
    from epubforge.converters.to_kfx import KfxOptions

ProgressSink = Callable[[int, int], None]

KINDLE_PL_KFX: Final = "kindle-pl-kfx"
ENGINE: Final = "calibre-debug"

# Stabilne przyczyny błędów (kontrakt CLI ``--json`` — nie zmieniać bez wersjonowania).
CAUSE_SOURCE_NOT_FOUND: Final = "source_not_found"
CAUSE_INVALID_EPUB: Final = "invalid_epub"
CAUSE_CALIBRE_DEBUG_MISSING: Final = "calibre_debug_missing"
CAUSE_KFX_OUTPUT_MISSING: Final = "kfx_output_missing"
CAUSE_KFX_OUTPUT_DISABLED: Final = "kfx_output_disabled"
CAUSE_KINDLE_PREVIEWER_MISSING: Final = "kindle_previewer_missing"
CAUSE_CONVERSION_FAILED: Final = "conversion_failed"
CAUSE_CONVERSION_ERROR_REPORTED: Final = "conversion_error_reported"
CAUSE_NO_OUTPUT: Final = "no_output"
CAUSE_TIMEOUT: Final = "timeout"
CAUSE_OUTPUT_WRITE_FAILED: Final = "output_write_failed"
DEPENDENCY_CAUSES: Final = frozenset(
    {
        CAUSE_CALIBRE_DEBUG_MISSING,
        CAUSE_KFX_OUTPUT_MISSING,
        CAUSE_KFX_OUTPUT_DISABLED,
        CAUSE_KINDLE_PREVIEWER_MISSING,
    }
)

WARNING_PLUGIN_STATE_UNKNOWN: Final = "plugin_state_unknown"

_ERROR_LINE_RE = re.compile(r"\bERROR:")
_PLUGIN_MISSING_RE = re.compile(
    r"no\s+plugin\s+(named|with\s+the\s+name|called)\s+['\"]?KFX\s+Output", re.IGNORECASE
)
_PREVIEWER_MISSING_RE = re.compile(
    r"kindle\s*previewer.{0,80}?(not\s+(be\s+)?(found|installed|located)|missing)"
    r"|(cannot|can't|could\s+not|unable\s+to)\s+(find|locate)\s+.{0,40}?kindle\s*previewer",
    re.IGNORECASE,
)


class KfxExportError(ConversionError):
    """Nieudany eksport profilu ``kindle-pl-kfx`` (z przyczyną ``cause`` i logiem)."""

    def __init__(self, message: str, *, cause: str, log: str = "") -> None:
        super().__init__(message)
        self.cause = cause
        self.log = log


class KfxDependencyError(ConverterNotFoundError):
    """Brak wspólnej zależności (``calibre-debug``, KFX Output, Kindle Previewer)."""

    def __init__(self, message: str, *, cause: str, log: str = "") -> None:
        super().__init__(message)
        self.cause = cause
        self.log = log


def check_kfx_dependencies() -> tuple[Path, list[ConversionWarning]]:
    """Sprawdza zależności znane PRZED eksportem.

    Returns:
        ``(ścieżka calibre-debug, ostrzeżenia)`` — ostrzeżenie, gdy Calibre nie
        odpowiedział na pytanie o stan wtyczki (eksport rozstrzygnie).

    Raises:
        KfxDependencyError: brak ``calibre-debug`` albo wtyczka KFX Output
            jednoznacznie niezarejestrowana/wyłączona w tej instalacji Calibre.
    """
    tool = Tools.calibre_debug()
    if not tool.available or tool.path is None:
        raise KfxDependencyError(
            "Nie znaleziono calibre-debug (Calibre). Zainstaluj Calibre albo dodaj "
            "wrapper calibre-debug do PATH.",
            cause=CAUSE_CALIBRE_DEBUG_MISSING,
        )
    plugin = query_kfx_plugin(tool)
    if plugin.state == "disabled":
        raise KfxDependencyError(
            f"Włącz wtyczkę {PLUGIN_NAME} w ustawieniach calibre ({tool.path}).",
            cause=CAUSE_KFX_OUTPUT_DISABLED,
        )
    if plugin.known_inactive:
        raise KfxDependencyError(
            f"Wtyczka Calibre {PLUGIN_NAME} nie jest aktywna w instalacji {tool.path} "
            f"(stan: {plugin.state}). Zainstaluj/włącz ją w tej instalacji Calibre.",
            cause=CAUSE_KFX_OUTPUT_MISSING,
        )
    warnings: list[ConversionWarning] = []
    if not plugin.active:
        warnings.append(
            ConversionWarning(
                WARNING_PLUGIN_STATE_UNKNOWN,
                f"Nie udało się ustalić stanu wtyczki {PLUGIN_NAME} ({plugin.detail}); "
                "eksport zweryfikuje ją sam.",
            )
        )
    return tool.path, warnings


def run_kindle_pl_kfx(
    source: Path,
    target_dir: Path,
    options: KfxOptions,
    *,
    on_line: LineSink | None = None,
    on_progress: ProgressSink | None = None,
    should_cancel: CancelCheck | None = None,
) -> ConversionResult:
    """Wykonuje profil ``kindle-pl-kfx`` (wspólny potok sync/stream).

    Args:
        source: wejściowy EPUB (nigdy nie jest modyfikowany).
        target_dir: katalog wyniku ``<source.stem>.kfx``.
        options: opcje KFX (profil, dzielenie, czyszczenie, spacje, timeout).
        on_line: ``None`` = tryb synchroniczny (log w ``result.log``); inaczej streaming.
        on_progress: sink postępu ``(NN, 100)`` z linii ``NN%``.
        should_cancel: predykat anulowania (ubija całe drzewo procesu).

    Raises:
        KfxDependencyError: brak wspólnej zależności.
        KfxExportError: błąd wejścia, przygotowania, konwersji, timeout lub brak wyniku.
    """
    source = Path(source)
    target_dir = Path(target_dir)
    if not source.is_file():
        raise KfxExportError(f"Plik źródłowy nie istnieje: {source}", cause=CAUSE_SOURCE_NOT_FOUND)
    calibre_debug, dependency_warnings = check_kfx_dependencies()
    target = target_dir / f"{source.stem}.kfx"
    work = _make_work_dir(target_dir)
    try:
        prepared = work / "input.epub"
        report = _prepare(source, prepared, options)
        report.warnings[:0] = dependency_warnings
        for warning in report.warnings:
            if on_line is not None:
                on_line(f"WARNING: {warning.message}", "warn")
        if should_cancel is not None and should_cancel():
            return _cancelled(target, report)
        temp_out = work / "output.kfx"
        command = [str(calibre_debug), "-r", PLUGIN_NAME, "--", str(prepared), str(temp_out)]
        if on_line is not None:
            on_line(" ".join(command), "cmd")
        result = _execute(command, options.timeout, on_line, on_progress, should_cancel)
        if result.cancelled:
            return _cancelled(target, report)
        _validate(result, temp_out)
        try:
            os.replace(temp_out, target)
        except OSError as exc:
            raise KfxExportError(
                f"Nie udało się zapisać pliku KFX {target}: {exc}", cause=CAUSE_OUTPUT_WRITE_FAILED
            ) from exc
        return ConversionResult(
            success=True,
            output_path=target,
            log=result.output,
            engine=ENGINE,
            warnings=tuple(report.warnings),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _make_work_dir(target_dir: Path) -> Path:
    """Tworzy ukryty katalog roboczy w katalogu docelowym (ten sam FS → atomowy replace)."""
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=".epubforge-kfx-", dir=target_dir))
    except OSError as exc:
        raise KfxExportError(
            f"Nie można użyć katalogu wyjściowego {target_dir}: {exc}",
            cause=CAUSE_OUTPUT_WRITE_FAILED,
        ) from exc


def _prepare(source: Path, prepared: Path, options: KfxOptions) -> PrepareReport:
    """Przygotowuje tymczasowy EPUB; błędy EPUB-a mapuje na ``invalid_epub``."""
    prepare_options = PrepareOptions(
        hyphenate=options.hyphenate,
        clean_invisible=options.clean_invisible,
        repair_spaces=options.repair_spaces,
        fix_css_first=options.fix_epub_first,
    )
    try:
        return prepare_kindle_pl_epub(source, prepared, prepare_options)
    except EpubError as exc:
        raise KfxExportError(
            f"Nie udało się przygotować EPUB-a: {exc}", cause=CAUSE_INVALID_EPUB
        ) from exc


def _execute(
    command: list[str],
    timeout: float | None,
    on_line: LineSink | None,
    on_progress: ProgressSink | None,
    should_cancel: CancelCheck | None,
) -> ProcessResult:
    """Uruchamia ``calibre-debug`` wspólnym runnerem (sync albo streaming)."""
    limits = (
        DEFAULT_PROCESS_LIMITS
        if timeout is None
        else replace(DEFAULT_PROCESS_LIMITS, timeout=timeout)
    )
    try:
        if on_line is None:
            return run_process(command, should_cancel=should_cancel, limits=limits)
        sink = on_line

        def handle(text: str, level: str) -> None:
            sink(text, level)
            percent = parse_calibre_percent(text)
            if on_progress is not None and percent is not None:
                on_progress(percent, 100)

        return run_process_streaming(command, handle, should_cancel=should_cancel, limits=limits)
    except FileNotFoundError as exc:
        raise KfxDependencyError(
            f"Nie udało się uruchomić calibre-debug: {command[0]}",
            cause=CAUSE_CALIBRE_DEBUG_MISSING,
        ) from exc
    except OSError as exc:
        raise KfxExportError(
            f"Nie udało się uruchomić calibre-debug: {exc}", cause=CAUSE_CONVERSION_FAILED
        ) from exc


def _validate(result: ProcessResult, temp_out: Path) -> None:
    """Przyjmuje wynik tylko przy rc=0, braku ``ERROR:`` i niepustym pliku."""
    log = result.output
    if result.timed_out:
        raise KfxExportError(
            "Eksport KFX przekroczył limit czasu (proces ubity).", cause=CAUSE_TIMEOUT, log=log
        )
    if _PREVIEWER_MISSING_RE.search(log):
        raise KfxDependencyError(
            "Wtyczka KFX Output nie znalazła Kindle Previewer — zainstaluj Kindle Previewer 3 "
            f"(pod Linuksem w tym samym prefiksie Wine co Calibre). {_fragment(log)}",
            cause=CAUSE_KINDLE_PREVIEWER_MISSING,
            log=log,
        )
    if _PLUGIN_MISSING_RE.search(log):
        raise KfxDependencyError(
            f"Calibre nie zna wtyczki {PLUGIN_NAME}: {_fragment(log)}",
            cause=CAUSE_KFX_OUTPUT_MISSING,
            log=log,
        )
    if result.returncode != 0:
        raise KfxExportError(
            f"calibre-debug zakończył się kodem {result.returncode}: {_fragment(log)}",
            cause=CAUSE_CONVERSION_FAILED,
            log=log,
        )
    if any(_ERROR_LINE_RE.search(line) for line in log.splitlines()):
        raise KfxExportError(
            f"KFX Output zgłosił błąd (ERROR:) mimo kodu 0 — wynik odrzucony: {_fragment(log)}",
            cause=CAUSE_CONVERSION_ERROR_REPORTED,
            log=log,
        )
    if not temp_out.is_file() or temp_out.stat().st_size == 0:
        raise KfxExportError(
            "calibre-debug zakończył się kodem 0, ale nie utworzył niepustego pliku KFX.",
            cause=CAUSE_NO_OUTPUT,
            log=log,
        )


def _cancelled(target: Path, report: PrepareReport) -> ConversionResult:
    """Wynik anulowania — istniejący ``target`` pozostaje nietknięty."""
    return ConversionResult(
        success=False,
        output_path=target,
        log="",
        engine=ENGINE,
        cancelled=True,
        warnings=tuple(report.warnings),
    )


def _fragment(log: str, limit: int = 1000) -> str:
    """Końcowy fragment logu do komunikatu błędu."""
    stripped = log.strip()
    if not stripped:
        return "brak logu procesu"
    return stripped if len(stripped) <= limit else f"...{stripped[-limit:]}"


__all__ = [
    "CAUSE_CALIBRE_DEBUG_MISSING",
    "CAUSE_CONVERSION_ERROR_REPORTED",
    "CAUSE_CONVERSION_FAILED",
    "CAUSE_INVALID_EPUB",
    "CAUSE_KFX_OUTPUT_MISSING",
    "CAUSE_KINDLE_PREVIEWER_MISSING",
    "CAUSE_NO_OUTPUT",
    "CAUSE_OUTPUT_WRITE_FAILED",
    "CAUSE_SOURCE_NOT_FOUND",
    "CAUSE_TIMEOUT",
    "DEPENDENCY_CAUSES",
    "ENGINE",
    "KINDLE_PL_KFX",
    "WARNING_PLUGIN_STATE_UNKNOWN",
    "KfxDependencyError",
    "KfxExportError",
    "check_kfx_dependencies",
    "run_kindle_pl_kfx",
]
