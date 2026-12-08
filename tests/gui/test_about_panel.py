"""Testy okna „O programie" (kitowy ``AboutPanel`` + przycisk Pomoc, PySide6).

Sieć jest zawsze zamockowana: autouse fixture w ``tests/gui/conftest.py`` podmienia
``latest_github_release`` na wariant offline; testy tła/cyklu życia nadpisują go
blokującą atrapą sterowaną ``threading.Event``.
"""

from __future__ import annotations

import importlib
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from chodzkos_gui_kit.qt.widgets import AboutPanel as KitAboutPanel
from chodzkos_gui_kit.qt.widgets import AboutTexts
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from epubforge import __version__
from epubforge.gui import about_dialog as about_module
from epubforge.gui.about_dialog import GITHUB_URL, AboutDialog, UpdateCheck, about_texts
from epubforge.i18n import init_i18n

pytestmark = pytest.mark.gui

_RELEASES_URL = "https://github.com/chodzkos/epubforge/releases"


@pytest.fixture
def host(qtbot: QtBot) -> QWidget:
    """Rodzic dialogu żyjący przez cały test (inaczej GC usuwa go razem z dialogiem)."""
    parent = QWidget()
    qtbot.addWidget(parent)
    return parent


def _make_dialog(host: QWidget) -> AboutDialog:
    return AboutDialog(host, "dark")


def _label_texts(widget: QWidget) -> list[str]:
    return [label.text() for label in widget.findChildren(QLabel)]


class _BlockingRelease:
    """Atrapa ``latest_github_release`` blokująca do zwolnienia (symulacja wolnej sieci)."""

    def __init__(self, latest: str | None) -> None:
        self.latest = latest
        self.release = threading.Event()
        self.called = threading.Event()
        self.threads: list[threading.Thread] = []
        self.kwargs: dict[str, Any] = {}

    def __call__(self, owner: str, repo: str, **kwargs: Any) -> str | None:
        self.threads.append(threading.current_thread())
        self.kwargs = {"owner": owner, "repo": repo, **kwargs}
        self.called.set()
        self.release.wait(30)
        return self.latest


@pytest.fixture
def blocking_release(monkeypatch: pytest.MonkeyPatch) -> Iterator[_BlockingRelease]:
    fake = _BlockingRelease("99.0.0")
    monkeypatch.setattr(about_module, "latest_github_release", fake)
    yield fake
    fake.release.set()


# ── Parametry kitowego panelu ───────────────────────────────────────────────


def test_dialog_passes_epubforge_content_to_kit_panel(
    host: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dialog buduje kitowy AboutPanel z treścią EpubForge (nie lokalny widget)."""
    captured: dict[str, Any] = {}

    class _SpyPanel(KitAboutPanel):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(about_module, "AboutPanel", _SpyPanel)
    dialog = _make_dialog(host)

    assert isinstance(dialog.about_panel, KitAboutPanel)
    assert captured["app_name"] == "EpubForge"
    assert captured["version"] == __version__
    assert captured["description"] == "Narzędzie do walidacji, naprawy i konwersji plików EPUB"
    assert list(captured["links"]) == [("GitHub", GITHUB_URL)]
    assert GITHUB_URL == "https://github.com/chodzkos/epubforge"
    assert captured["license_name"] == "MIT"
    assert captured["releases_url"] == _RELEASES_URL
    assert isinstance(captured["check_update"], UpdateCheck)
    assert captured["texts"] == about_texts()


def test_dialog_shows_version_name_link_and_license(host: QWidget) -> None:
    """Widoczne etykiety: nazwa, wersja z __version__, link GitHub, licencja MIT."""
    dialog = _make_dialog(host)
    texts = _label_texts(dialog)
    assert any("EpubForge" in text for text in texts)
    assert f"Wersja {__version__}" in texts
    assert any(GITHUB_URL in text and "GitHub" in text for text in texts)
    assert "Licencja: MIT" in texts


def test_about_texts_polish_source_strings() -> None:
    """Pięć pól AboutTexts to dokładnie wybrane polskie msgidy (szablony zachowane)."""
    init_i18n("pl")
    assert about_texts() == AboutTexts(
        version_label="Wersja {version}",
        checking_update="Sprawdzanie aktualizacji…",
        up_to_date="Nie znaleziono nowszej wersji.",
        update_available="Dostępna aktualizacja: {version}",
        license_label="Licencja: {name}",
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            ("Version 1", "Checking for updates…", "Update available: 2", "License: MIT"),
        ),
        (
            "de",
            (
                "Version 1",
                "Suche nach Aktualisierungen…",
                "Aktualisierung verfügbar: 2",
                "Lizenz: MIT",
            ),
        ),
    ],
)
def test_about_texts_are_translated(language: str, expected: tuple[str, ...]) -> None:
    """Wszystkie pola idą przez gettext; przetłumaczone szablony nadal się formatują."""
    try:
        init_i18n(language)
        texts = about_texts()
        assert texts.version_label.format(version="1") == expected[0]
        assert texts.checking_update == expected[1]
        assert texts.update_available.format(version="2") == expected[2]
        assert texts.license_label.format(name="MIT") == expected[3]
        assert texts.up_to_date != "Nie znaleziono nowszej wersji."
    finally:
        init_i18n("pl")


# ── Logo z zasobów (źródła i bundel) ────────────────────────────────────────


def test_asset_path_source_tree() -> None:
    """Poza bundlem logo leży w ``epubforge/gui/assets`` obok modułów GUI."""
    expected = Path(about_module.__file__).resolve().parent / "assets" / "logo.png"
    assert about_module._asset_path("logo.png") == expected


def test_asset_path_frozen_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """W bundlu PyInstaller logo czytane jest spod ``sys._MEIPASS``."""
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    expected = tmp_path / "epubforge" / "gui" / "assets" / "logo.png"
    assert about_module._asset_path("logo.png") == expected


def test_logo_loaded_from_asset_path(
    host: QWidget, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Istniejący logo.png trafia do panelu; brak pliku → panel bez logo."""
    logo = tmp_path / "logo.png"
    pixmap = QPixmap(40, 20)
    pixmap.fill(QColor("red"))
    assert pixmap.save(str(logo))
    monkeypatch.setattr(about_module, "_asset_path", lambda name: tmp_path / name)

    dialog = _make_dialog(host)
    assert any(not label.pixmap().isNull() for label in dialog.findChildren(QLabel))

    monkeypatch.setattr(about_module, "_asset_path", lambda name: tmp_path / "missing.png")
    assert about_module._load_logo() is None


# ── Sprawdzanie aktualizacji (tło, offline) ─────────────────────────────────


def test_update_check_offline_is_harmless(monkeypatch: pytest.MonkeyPatch) -> None:
    """Brak sieci (``None``) → brak aktualizacji, bez wyjątku."""
    monkeypatch.setattr(about_module, "latest_github_release", lambda *a, **k: None)
    assert UpdateCheck()() == (False, "")


def test_update_check_compares_with_package_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Porównanie przez kitowy ``is_update_available`` względem ``__version__``."""
    monkeypatch.setattr(about_module, "latest_github_release", lambda *a, **k: "999.0.0")
    assert UpdateCheck()() == (True, "999.0.0")
    monkeypatch.setattr(about_module, "latest_github_release", lambda *a, **k: "999.0<test>")
    assert UpdateCheck()() == (True, "999.0&lt;test&gt;")
    monkeypatch.setattr(about_module, "latest_github_release", lambda *a, **k: __version__)
    assert UpdateCheck()() == (False, "")


def test_update_check_queries_repo_with_bounded_timeout(
    blocking_release: _BlockingRelease,
) -> None:
    """Zapytanie idzie do chodzkos/epubforge z jawnym limitem czasu."""
    blocking_release.release.set()
    UpdateCheck()()
    assert blocking_release.kwargs["owner"] == "chodzkos"
    assert blocking_release.kwargs["repo"] == "epubforge"
    assert 0 < blocking_release.kwargs["timeout"] <= 10


def test_update_check_cancel_returns_without_waiting_for_network(
    blocking_release: _BlockingRelease,
) -> None:
    """``cancel`` przerywa oczekiwanie na sieć — wywołanie wraca od razu."""
    check = UpdateCheck()
    result: list[tuple[bool, str]] = []
    caller = threading.Thread(target=lambda: result.append(check()))
    caller.start()
    assert blocking_release.called.wait(5)
    check.cancel()
    caller.join(2)
    assert not caller.is_alive()
    assert result == [(False, "")]


def test_offline_dialog_reports_no_newer_version(qtbot: QtBot, host: QWidget) -> None:
    """Domyślny (zamockowany offline) check kończy się neutralnym komunikatem."""
    dialog = _make_dialog(host)
    dialog.show()
    qtbot.waitUntil(lambda: "Nie znaleziono nowszej wersji." in _label_texts(dialog))
    dialog.reject()


def test_update_check_runs_in_background(
    qtbot: QtBot, host: QWidget, blocking_release: _BlockingRelease
) -> None:
    """Pokazanie okna nie czeka na sieć; wynik przychodzi później jako link do wydań."""
    dialog = _make_dialog(host)
    dialog.show()  # wraca mimo zablokowanej sieci
    assert blocking_release.called.wait(5)
    assert "Sprawdzanie aktualizacji…" in _label_texts(dialog)
    assert threading.main_thread() not in blocking_release.threads

    blocking_release.release.set()
    qtbot.waitUntil(lambda: any("Dostępna aktualizacja: 99.0.0" in t for t in _label_texts(dialog)))
    assert any(_RELEASES_URL in t for t in _label_texts(dialog))
    dialog.reject()


# ── Cykl życia: zamknięcie nie czeka na sieć ────────────────────────────────


@pytest.mark.parametrize("how", ["close", "reject"])
def test_closing_dialog_does_not_wait_for_network(
    host: QWidget, blocking_release: _BlockingRelease, how: str
) -> None:
    """Zamknięcie (X / Esc / „Zamknij") przy wiszącej sieci jest natychmiastowe i
    zatrzymuje wątek panelu (bez ``QThread: Destroyed while thread is still running``).
    """
    dialog = _make_dialog(host)
    dialog.show()
    assert blocking_release.called.wait(5)

    started = time.monotonic()
    if how == "close":
        dialog.close()
    else:
        dialog.reject()
    assert time.monotonic() - started < 2.0
    assert not dialog.isVisible()
    assert dialog.about_panel._worker is None


# ── Pomoc pod panelem ───────────────────────────────────────────────────────


def test_help_button_opens_offline_help(
    qtbot: QtBot, host: QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Przycisk „Pomoc" (pod panelem) otwiera HelpWindow z zakładkami EpubForge."""
    captured: dict[str, Any] = {"markdown": [], "html": []}

    class _FakeHelp:
        def __init__(self, parent: object, *, title: str) -> None:
            captured["title"] = title

        def add_markdown_section(self, title: str, source: object) -> None:
            captured["markdown"].append((title, source))

        def add_html_section(self, title: str, html: str) -> None:
            captured["html"].append(title)

        def exec(self) -> int:
            captured["exec"] = True
            return 0

    monkeypatch.setattr(about_module, "HelpWindow", _FakeHelp)
    dialog = _make_dialog(host)

    buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "Pomoc"]
    assert len(buttons) == 1
    assert buttons[0].parent() is not dialog.about_panel
    layout = dialog.layout()
    assert layout.indexOf(buttons[0]) > layout.indexOf(dialog.about_panel)

    qtbot.mouseClick(buttons[0], Qt.MouseButton.LeftButton)
    assert captured.get("exec") is True
    assert captured["title"] == "Pomoc — EpubForge"
    assert len(captured["markdown"]) == 9
    assert captured["html"] == ["Narzędzia zewnętrzne"]


# ── Brak lokalnej kopii panelu ──────────────────────────────────────────────


def test_local_about_panel_removed() -> None:
    """Lokalny ``AboutPanel`` usunięty — jedynym źródłem jest kit."""
    import epubforge.gui.widgets as widgets

    assert not hasattr(widgets, "AboutPanel")
    assert "AboutPanel" not in widgets.__all__
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("epubforge.gui.widgets.about_panel")
