"""Wspólne fixtures testów GUI (PySide6 / pytest-qt).

Wymusza platformę ``offscreen`` (brak displaya w CI) jeszcze zanim pytest-qt
utworzy ``QApplication`` — ustawienie zmiennej środowiskowej na poziomie importu
modułu wykonuje się w fazie zbierania testów, przed pierwszym użyciem fixture.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Bazowa instalacja (bez extra ``gui``) nie ma PySide6 — pomijamy cały katalog
# testów GUI zamiast wywalać kolekcję na ImportError. Testy GUI biegają w torze
# z zainstalowanym PySide6 (job ``test`` matrycy).
if importlib.util.find_spec("PySide6") is None:  # pragma: no cover - zależne od środowiska
    collect_ignore_glob = ["*.py"]
elif os.environ.get("EPUBFORGE_TEST_WEBENGINE") != "1":
    # Marker pytest działa dopiero po imporcie modułu. Te pliki importują
    # QtWebEngineCore podczas kolekcji, co na lekkim runnerze bez bibliotek
    # Chromium kończyłoby suite przed zastosowaniem `-m "not webengine"`.
    # Dedykowany job ustawia flagę i uruchamia wszystkie poniższe testy.
    collect_ignore = [
        "test_css_inspector_webengine.py",
        "test_preview_webengine_download.py",
        "test_preview_webengine_runtime.py",
        "test_preview_webengine_security.py",
    ]

from epubforge.core import Tool


@pytest.fixture(autouse=True)
def _no_update_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Okno „O programie" nigdy nie pyta GitHuba w testach — domyślnie „offline".

    Dotyczy każdego testu otwierającego ``AboutDialog`` (też przez ``MainWindow``).
    Testy tła/cyklu życia nadpisują atrapę własną.
    """
    monkeypatch.setattr("epubforge.gui.about_dialog.latest_github_release", lambda *_a, **_k: None)


@pytest.fixture
def tools() -> dict[str, Tool]:
    """Zestaw wykrytych narzędzi: część dostępna, część nie (do testów stanu UI)."""
    return {
        "pandoc": Tool("pandoc", None, available=False),
        "calibre_ebook_convert": Tool(
            "calibre_ebook_convert", Path("/bin/ebook-convert"), available=True
        ),
        "calibre_viewer": Tool("calibre_viewer", Path("/bin/ebook-viewer"), available=True),
        "calibre_editor": Tool("calibre_editor", None, available=False),
        "sigil": Tool("sigil", Path("/bin/sigil"), available=True),
        "kindle_previewer": Tool("kindle_previewer", None, available=False),
    }


@pytest.fixture
def fake_worker() -> type:
    """Zwraca atrapę ``Worker`` rejestrującą wywołania bez startowania wątku.

    Pozwala testować, że zakładka poprawnie składa argumenty workera i podpina
    sygnały, nie uruchamiając realnego ``QThread`` (logikę workerów testujemy
    osobno, wołając funkcje robocze wprost).
    """

    class _Signal:
        def connect(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    class FakeWorker:
        captured: ClassVar[list[tuple[Callable[..., Any], tuple[Any, ...], dict[str, Any]]]] = []

        def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
            FakeWorker.captured.append((fn, args, kwargs))
            self.line = _Signal()
            self.progress = _Signal()
            self.done = _Signal()
            self.failed = _Signal()
            self.cancelled = _Signal()

        def start(self) -> None:
            return None

        def cancel(self) -> None:
            return None

    return FakeWorker
