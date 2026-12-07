"""Jedyny potok eksportu EPUB → KFX: ``calibre-debug -r "KFX Output"`` (transakcyjnie).

Wszystkie warianty opcji (profil ``standard`` i ``kindle-pl-kfx``, każdy ``engine``)
oraz tryb synchroniczny i strumieniowy przechodzą TĘ SAMĄ drogę — różni je tylko
przygotowanie kopii EPUB-a (obejście językowe i SHY wyłącznie w ``kindle-pl-kfx``):

1. walidacja źródła i wspólnych zależności — wybrany ``calibre-debug``
   (:func:`~epubforge.core.kfx_detection.select_calibre_debug`) i stan wtyczki z
   rejestru TEJ instalacji (:func:`~epubforge.core.kfx_detection.query_kfx_plugin`).
   Każdy stan inny niż ``active`` (także nieudana sonda i timeout sondy) to
   :class:`KfxDependencyError` — bez zgadywania i bez zastępczego silnika. Wsad
   sonduje RAZ (:func:`resolve_kfx_context`) i przekazuje :class:`KfxConverterContext`
   do każdej książki; pojedynczy eksport bez kontekstu sonduje od nowa;
2. przygotowanie tymczasowego EPUB-a (:mod:`epubforge.converters.kfx_prepare`) w
   prywatnym, ukrytym katalogu W KATALOGU DOCELOWYM (ten sam FS → atomowy replace;
   wrapper Wine/Podman musi widzieć tylko ten katalog);
3. ``calibre-debug -r "KFX Output" -- input.epub output.kfx`` (wtyczka domyślnie tworzy
   dokument PDOC). Linie logu są analizowane NA BIEŻĄCO, więc przycięcie
   przechowywanego logu nie ukryje końcowego ``ERROR:``;
4. wynik jest przyjmowany tylko gdy: brak timeoutu, kod wyjścia 0, brak linii z
   ``ERROR:`` i NIEPUSTY plik; tuż przed ``os.replace`` jeszcze raz sprawdzamy anulowanie.

Błąd, timeout i anulowanie nie dotykają źródła ani istniejącego dobrego pliku KFX;
katalog roboczy jest zawsze sprzątany. Błędy niosą stabilną przyczynę ``cause``.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

from epubforge.converters.kfx_prepare import PrepareOptions, PrepareReport, prepare_kfx_epub
from epubforge.converters.to_epub import ConversionResult
from epubforge.core.exceptions import ConversionError, ConverterNotFoundError, EpubError
from epubforge.core.kfx_detection import PLUGIN_NAME, query_kfx_plugin, select_calibre_debug
from epubforge.core.process import (
    DEFAULT_PROCESS_LIMITS,
    CancelCheck,
    LineSink,
    ProcessResult,
    parse_calibre_percent,
    run_process_streaming,
)

if TYPE_CHECKING:
    from epubforge.converters.to_kfx import KfxOptions

ProgressSink = Callable[[int, int], None]

KINDLE_PL_KFX: Final = "kindle-pl-kfx"
ENGINE: Final = "calibre-debug"
# Ile logu konwersji trzymamy w ``result.log`` (analiza linii działa niezależnie).
EXPORT_LOG_BYTES: Final = 2 * 1024 * 1024

# Stabilne przyczyny błędów (kontrakt CLI ``--json`` — nie zmieniać bez wersjonowania).
CAUSE_SOURCE_NOT_FOUND: Final = "source_not_found"
CAUSE_INVALID_EPUB: Final = "invalid_epub"
CAUSE_CALIBRE_DEBUG_MISSING: Final = "calibre_debug_missing"
CAUSE_KFX_OUTPUT_MISSING: Final = "kfx_output_missing"
CAUSE_KFX_OUTPUT_DISABLED: Final = "kfx_output_disabled"
CAUSE_KFX_OUTPUT_PROBE_FAILED: Final = "kfx_output_probe_failed"
CAUSE_KFX_OUTPUT_PROBE_TIMEOUT: Final = "kfx_output_probe_timeout"
CAUSE_KINDLE_PREVIEWER_MISSING: Final = "kindle_previewer_missing"
CAUSE_WINE_SETUP_MISSING: Final = "wine_setup_missing"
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
        CAUSE_KFX_OUTPUT_PROBE_FAILED,
        CAUSE_KFX_OUTPUT_PROBE_TIMEOUT,
        CAUSE_KINDLE_PREVIEWER_MISSING,
        CAUSE_WINE_SETUP_MISSING,
    }
)
_PLUGIN_CAUSES: Final = {
    "no-calibre-debug": CAUSE_CALIBRE_DEBUG_MISSING,
    "missing": CAUSE_KFX_OUTPUT_MISSING,
    "disabled": CAUSE_KFX_OUTPUT_DISABLED,
    "probe-failed": CAUSE_KFX_OUTPUT_PROBE_FAILED,
    "probe-timeout": CAUSE_KFX_OUTPUT_PROBE_TIMEOUT,
}

_ERROR_LINE_RE = re.compile(r"\bERROR:")
# Dosłowne komunikaty wtyczki KFX Output (zaobserwowane w 2.23.0) — nie heurystyki.
_PREVIEWER_MISSING_RE = re.compile(r"Amazon Kindle Previewer was not found")
_WINE_MISSING_RE = re.compile(r"Wine registry file .* not found|Failed to locate wine within")


class KfxExportError(ConversionError):
    """Nieudany eksport KFX jednej książki (z przyczyną ``cause`` i logiem)."""

    def __init__(self, message: str, *, cause: str, log: str = "") -> None:
        super().__init__(message)
        self.cause = cause
        self.log = log


class KfxDependencyError(ConverterNotFoundError):
    """Brak wspólnej zależności — dalsze książki wsadu też by się nie udały."""

    def __init__(self, message: str, *, cause: str, log: str = "") -> None:
        super().__init__(message)
        self.cause = cause
        self.log = log


@dataclass(frozen=True)
class KfxConverterContext:
    """Zależności KFX rozwiązane RAZ dla jednego wsadu (niezmienne, picklowalne).

    Tworzy go :func:`resolve_kfx_context` na początku wsadu; wywołujący przekazuje go
    jawnie do każdej książki (także do procesów roboczych ``--jobs``), więc nie ma
    globalnego stanu ani cache. Bez kontekstu eksport sonduje zależności od nowa.

    Attributes:
        calibre_debug: wybrany ``calibre-debug`` z aktywną wtyczką KFX Output.
        plugin_version: wersja wtyczki zgłoszona przez rejestr (informacyjnie).
    """

    calibre_debug: Path
    plugin_version: str = ""


def resolve_kfx_context() -> KfxConverterContext:
    """Świeżo sonduje ``calibre-debug`` i rejestr wtyczki; zwraca kontekst wsadu.

    Raises:
        KfxDependencyError: brak ``calibre-debug``, wtyczka brakująca/wyłączona albo
            sonda rejestru nieudana/przekroczyła czas (każdy z osobną przyczyną).
    """
    tool = select_calibre_debug()
    plugin = query_kfx_plugin(tool)
    if plugin.active and tool.path is not None:
        return KfxConverterContext(tool.path, plugin.version)
    where = f" ({tool.path})" if tool.path is not None else ""
    detail = f" [{plugin.detail}]" if plugin.detail else ""
    raise KfxDependencyError(
        f"Wtyczka {PLUGIN_NAME} w wybranym calibre-debug{where}: {plugin.state}{detail}. "
        f"{plugin.hint}",
        cause=_PLUGIN_CAUSES[plugin.state],
    )


def check_kfx_dependencies() -> Path:
    """Zwraca ścieżkę wybranego ``calibre-debug`` z AKTYWNĄ wtyczką KFX Output.

    Raises:
        KfxDependencyError: jak :func:`resolve_kfx_context`.
    """
    return resolve_kfx_context().calibre_debug


def run_kfx_export(
    source: Path,
    target_dir: Path,
    options: KfxOptions,
    *,
    on_line: LineSink | None = None,
    on_progress: ProgressSink | None = None,
    should_cancel: CancelCheck | None = None,
    context: KfxConverterContext | None = None,
) -> ConversionResult:
    """Eksportuje ``source`` do ``target_dir/<stem>.kfx`` (wspólny potok sync/stream).

    Args:
        source: wejściowy EPUB (nigdy nie jest modyfikowany).
        target_dir: katalog wyniku ``<source.stem>.kfx``.
        options: opcje KFX (profil, dzielenie, czyszczenie, spacje, timeout).
        on_line: ``None`` = tryb synchroniczny (log w ``result.log``); inaczej streaming.
        on_progress: sink postępu ``(NN, 100)`` z linii ``NN%``.
        should_cancel: predykat anulowania (ubija całe drzewo procesu).
        context: kontekst wsadu z :func:`resolve_kfx_context` (bez ponownej sondy);
            ``None`` = świeża sonda zależności (pojedynczy eksport).

    Raises:
        KfxDependencyError: brak wspólnej zależności.
        KfxExportError: błąd wejścia, przygotowania, konwersji, timeout lub brak wyniku.
    """
    source = Path(source)
    target_dir = Path(target_dir)
    if not source.is_file():
        raise KfxExportError(f"Plik źródłowy nie istnieje: {source}", cause=CAUSE_SOURCE_NOT_FOUND)
    calibre_debug = (context if context is not None else resolve_kfx_context()).calibre_debug
    target = target_dir / f"{source.stem}.kfx"
    work = _make_work_dir(target_dir)
    try:
        # Previewer pod Wine tworzy własny katalog od nazwy pliku wejściowego.
        # Unikalna sama ścieżka nie chroni równoległych ani kolejnych eksportów.
        prepared = work / f"input-{work.name.removeprefix('.epubforge-kfx-')}.epub"
        report = _prepare(source, prepared, options, on_line)
        if should_cancel is not None and should_cancel():
            return _cancelled(target, report)
        temp_out = work / "output.kfx"
        command = [str(calibre_debug), "-r", PLUGIN_NAME, "--", str(prepared), str(temp_out)]
        scan = _execute(command, options.timeout, on_line, on_progress, should_cancel)
        if scan.result.cancelled:
            return _cancelled(target, report)
        _validate(scan, temp_out)
        if should_cancel is not None and should_cancel():
            return _cancelled(target, report)
        _install_output(temp_out, target)
        return ConversionResult(
            success=True,
            output_path=target,
            log=scan.result.output,
            engine=ENGINE,
            warnings=tuple(report.warnings),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _install_output(temp_out: Path, target: Path) -> None:
    """Atomowo podmienia wynik (``os.replace``) — istniejący KFX znika dopiero teraz."""
    try:
        os.replace(temp_out, target)
    except OSError as exc:
        raise KfxExportError(
            f"Nie udało się zapisać pliku KFX {target}: {exc}", cause=CAUSE_OUTPUT_WRITE_FAILED
        ) from exc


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


def _prepare(
    source: Path, prepared: Path, options: KfxOptions, on_line: LineSink | None
) -> PrepareReport:
    """Przygotowuje tymczasowy EPUB i loguje ostrzeżenia; błąd EPUB-a → ``invalid_epub``."""
    prepare_options = PrepareOptions(
        kindle_pl=options.profile == KINDLE_PL_KFX and options.hyphenate,
        clean_invisible=options.clean_invisible,
        repair_spaces=options.repair_spaces,
        fix_css_first=options.fix_epub_first,
    )
    try:
        report = prepare_kfx_epub(source, prepared, prepare_options)
    except EpubError as exc:
        raise KfxExportError(
            f"Nie udało się przygotować EPUB-a: {exc}", cause=CAUSE_INVALID_EPUB
        ) from exc
    if on_line is not None:
        for warning in report.warnings:
            on_line(f"WARNING: {warning.message}", "warn")
    return report


@dataclass
class _LogScan:
    """Fakty wyłuskane z KAŻDEJ linii logu (niezależnie od przycięcia ``output``)."""

    error_lines: list[str] = field(default_factory=list)
    previewer_missing: bool = False
    wine_missing: bool = False
    result: ProcessResult = field(default_factory=lambda: ProcessResult(returncode=-1))

    def feed(self, line: str) -> None:
        """Analizuje jedną linię logu konwersji."""
        if _ERROR_LINE_RE.search(line) and len(self.error_lines) < 20:
            self.error_lines.append(line.strip())
        self.previewer_missing = self.previewer_missing or bool(_PREVIEWER_MISSING_RE.search(line))
        self.wine_missing = self.wine_missing or bool(_WINE_MISSING_RE.search(line))


def _execute(
    command: list[str],
    timeout: float | None,
    on_line: LineSink | None,
    on_progress: ProgressSink | None,
    should_cancel: CancelCheck | None,
) -> _LogScan:
    """Uruchamia ``calibre-debug`` wspólnym runnerem, analizując linie na bieżąco."""
    limits = replace(DEFAULT_PROCESS_LIMITS, max_log_bytes=EXPORT_LOG_BYTES)
    if timeout is not None:
        limits = replace(limits, timeout=timeout)
    scan = _LogScan()
    if on_line is not None:
        on_line(" ".join(command), "cmd")

    def handle(text: str, level: str) -> None:
        scan.feed(text)
        if on_line is not None:
            on_line(text, level)
        percent = parse_calibre_percent(text)
        if on_progress is not None and percent is not None:
            on_progress(percent, 100)

    try:
        scan.result = run_process_streaming(
            command, handle, should_cancel=should_cancel, limits=limits
        )
    except FileNotFoundError as exc:
        raise KfxDependencyError(
            f"Nie udało się uruchomić calibre-debug: {command[0]}",
            cause=CAUSE_CALIBRE_DEBUG_MISSING,
        ) from exc
    except OSError as exc:
        raise KfxExportError(
            f"Nie udało się uruchomić calibre-debug: {exc}", cause=CAUSE_CONVERSION_FAILED
        ) from exc
    return scan


def _validate(scan: _LogScan, temp_out: Path) -> None:
    """Przyjmuje wynik tylko przy rc=0, braku ``ERROR:`` i niepustym pliku."""
    log = scan.result.output
    if scan.result.timed_out:
        raise KfxExportError(
            "Eksport KFX przekroczył limit czasu (proces ubity).", cause=CAUSE_TIMEOUT, log=log
        )
    if scan.wine_missing:
        raise KfxDependencyError(
            "KFX Output nie znalazł działającego Wine (prefiks/rejestr albo program wine). "
            "Ustaw WINEPREFIX/PATH dla calibre albo tweak kfx_output_wineprefix. "
            f"{_fragment(log)}",
            cause=CAUSE_WINE_SETUP_MISSING,
            log=log,
        )
    if scan.previewer_missing:
        raise KfxDependencyError(
            "Wtyczka KFX Output nie znalazła Kindle Previewer — zainstaluj go albo wskaż "
            "KP4_PATH / tweak kfx_output_previewer_path (pod Linuksem: ten sam prefiks Wine). "
            f"{_fragment(log)}",
            cause=CAUSE_KINDLE_PREVIEWER_MISSING,
            log=log,
        )
    if scan.result.returncode != 0:
        raise KfxExportError(
            f"calibre-debug zakończył się kodem {scan.result.returncode}: {_fragment(log)}",
            cause=CAUSE_CONVERSION_FAILED,
            log=log,
        )
    if scan.error_lines:
        raise KfxExportError(
            "KFX Output zgłosił błąd (ERROR:) mimo kodu 0 — wynik odrzucony: "
            + " | ".join(scan.error_lines),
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
    "CAUSE_KFX_OUTPUT_DISABLED",
    "CAUSE_KFX_OUTPUT_MISSING",
    "CAUSE_KFX_OUTPUT_PROBE_FAILED",
    "CAUSE_KFX_OUTPUT_PROBE_TIMEOUT",
    "CAUSE_KINDLE_PREVIEWER_MISSING",
    "CAUSE_NO_OUTPUT",
    "CAUSE_OUTPUT_WRITE_FAILED",
    "CAUSE_SOURCE_NOT_FOUND",
    "CAUSE_TIMEOUT",
    "CAUSE_WINE_SETUP_MISSING",
    "DEPENDENCY_CAUSES",
    "ENGINE",
    "KINDLE_PL_KFX",
    "KfxConverterContext",
    "KfxDependencyError",
    "KfxExportError",
    "check_kfx_dependencies",
    "resolve_kfx_context",
    "run_kfx_export",
]
