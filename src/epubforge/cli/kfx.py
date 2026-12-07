"""Subkomenda CLI ``epubforge kfx``.

Profil ``standard`` (domyślny) zachowuje dotychczasowe zachowanie. Profil
``kindle-pl-kfx`` uruchamia potok polskiego eksportu (``calibre-debug -r "KFX Output"``)
z logiem na żywo na **stderr** i obsługą Ctrl+C (kooperacyjne anulowanie, kod 130).

``--json`` wypisuje na stdout DOKŁADNIE jeden obiekt JSON (także przy obsłużonych
błędach) — patrz :mod:`epubforge.cli._kfx_report`. Kody wyjścia: 0 sukces, 1 błąd
konwersji/wejścia, 2 brak zależności, 130 anulowanie.
"""

from __future__ import annotations

import argparse
import contextlib
import signal
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import FrameType
from typing import cast

from epubforge.cli._kfx_report import (
    CAUSE_CONVERSION,
    CAUSE_DEPENDENCY,
    EXIT_DEPENDENCY,
    EXIT_FAILED,
    KfxReport,
)
from epubforge.converters import KINDLE_PL_KFX, KfxOptions, to_kfx, to_kfx_streaming
from epubforge.converters.to_kfx import KfxEngine, KfxProfile
from epubforge.core import ConversionError, ConverterNotFoundError
from epubforge.core.exceptions import EpubError
from epubforge.i18n import _


def add_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Rejestruje subkomendę ``kfx`` w głównym parserze argparse."""
    parser = subparsers.add_parser("kfx", help=_("Konwertuj EPUB do KFX"))
    parser.add_argument("file", type=Path, help=_("Plik EPUB do konwersji"))
    parser.add_argument(
        "--engine",
        choices=("auto", "calibre", "kindle-previewer"),
        default="auto",
        help=_("Silnik KFX; domyślnie auto: Calibre+KFX Output, potem Kindle Previewer"),
    )
    parser.add_argument(
        "--no-fix",
        dest="fix_epub_first",
        action="store_false",
        default=True,
        help=_("Nie uruchamiaj CSS fixera przed konwersją"),
    )
    parser.add_argument(
        "--profile",
        choices=("standard", KINDLE_PL_KFX),
        default="standard",
        help=_(
            "Profil eksportu: standard albo kindle-pl-kfx (polski EPUB, calibre-debug + "
            "KFX Output, bez Kindle Previewer jako silnika)"
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=_("Katalog wyniku; domyślnie katalog pliku źródłowego"),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=_("Wypisz na stdout jeden obiekt JSON z wynikiem (logi na stderr)"),
    )
    _add_profile_arguments(parser)
    parser.set_defaults(func=run, kfx_parser=parser)


def _add_profile_arguments(parser: argparse.ArgumentParser) -> None:
    """Opcje profilu ``kindle-pl-kfx``."""
    parser.add_argument(
        "--no-hyphenate",
        dest="hyphenate",
        action="store_false",
        default=True,
        help=_("kindle-pl-kfx: bez dzielenia wyrazów i obejścia językowego"),
    )
    parser.add_argument(
        "--clean-invisible",
        action="store_true",
        help=_("kindle-pl-kfx: usuń serie co najmniej 3 niewidocznych znaków"),
    )
    parser.add_argument(
        "--repair-spaces",
        action="store_true",
        help=_("kindle-pl-kfx: napraw spacje w nazwach zasobów (kopia tymczasowa)"),
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=None,
        help=_("kindle-pl-kfx: limit czasu konwersji w sekundach"),
    )


def run(args: argparse.Namespace) -> int:
    """Uruchamia konwersję EPUB do KFX z argumentów CLI."""
    parser = cast(argparse.ArgumentParser, args.kfx_parser)
    profile = cast(KfxProfile, args.profile)
    try:
        options = KfxOptions(
            engine=cast(KfxEngine, args.engine),
            fix_epub_first=args.fix_epub_first,
            profile=profile,
            hyphenate=args.hyphenate,
            clean_invisible=args.clean_invisible,
            repair_spaces=args.repair_spaces,
            timeout=args.timeout,
        )
    except ValueError as exc:
        parser.error(str(exc))
    source = Path(args.file)
    target_dir = Path(args.output_dir) if args.output_dir is not None else source.parent
    report = _convert(source, target_dir, options, as_json=args.json)
    if args.json:
        print(report.to_json())
    else:
        _print_text(report)
    return report.exit_code


def _convert(source: Path, target_dir: Path, options: KfxOptions, *, as_json: bool) -> KfxReport:
    """Wykonuje konwersję i mapuje obsłużone błędy na :class:`KfxReport`."""
    profile = options.profile
    try:
        if profile == KINDLE_PL_KFX:
            with _sigint_cancel() as cancel:
                result = to_kfx_streaming(
                    source, target_dir, options, on_line=_stderr_line, should_cancel=cancel.is_set
                )
        else:
            result = to_kfx(source, target_dir, options)
            if result.log:
                print(result.log, file=sys.stderr if as_json else sys.stdout)
    except ConverterNotFoundError as exc:
        cause = str(getattr(exc, "cause", CAUSE_DEPENDENCY))
        return KfxReport.failure(
            profile, source, cause=cause, message=str(exc), exit_code=EXIT_DEPENDENCY
        )
    except ConversionError as exc:
        cause = str(getattr(exc, "cause", CAUSE_CONVERSION))
        return KfxReport.failure(
            profile, source, cause=cause, message=str(exc), exit_code=EXIT_FAILED
        )
    except (EpubError, OSError) as exc:
        return KfxReport.failure(
            profile, source, cause=CAUSE_CONVERSION, message=str(exc), exit_code=EXIT_FAILED
        )
    return KfxReport.from_result(profile, source, result)


def _print_text(report: KfxReport) -> None:
    """Tekstowy wynik: sukces na stdout, ostrzeżenia i błędy na stderr."""
    for warning in report.warnings:
        print(_("Ostrzeżenie: {message}").format(message=warning.message), file=sys.stderr)
    if report.status == "succeeded":
        print(_("Utworzono KFX: {path}").format(path=report.output_path))
    elif report.status == "cancelled":
        print(_("Anulowano"), file=sys.stderr)
    else:
        print(_("Błąd: {error}").format(error=report.message), file=sys.stderr)


def _stderr_line(text: str, level: str) -> None:
    """Sink logu konwertera — zawsze stderr (stdout zostaje dla wyniku/JSON)."""
    print(text, file=sys.stderr, flush=True)


@contextlib.contextmanager
def _sigint_cancel() -> Iterator[threading.Event]:
    """Na czas eksportu zamienia Ctrl+C w kooperacyjne anulowanie (ubicie drzewa procesu)."""
    event = threading.Event()
    if threading.current_thread() is not threading.main_thread():
        yield event
        return

    def handler(signum: int, frame: FrameType | None) -> None:
        event.set()

    previous = signal.signal(signal.SIGINT, handler)
    try:
        yield event
    finally:
        signal.signal(signal.SIGINT, previous)


def _positive_float(value: str) -> float:
    """Parsuje dodatnią liczbę sekund dla argparse."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(_("--timeout musi być liczbą sekund")) from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError(_("--timeout musi być większe od zera"))
    return parsed
