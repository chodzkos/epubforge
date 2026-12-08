"""Okno „O programie" — kitowy ``AboutPanel`` z treścią EpubForge + przycisk Pomoc.

Za wygląd panelu (logo, nazwa, wersja, status aktualizacji, opis, linki, licencja)
odpowiada chodzkos-gui-kit; tu zostaje wiedza o EpubForge: treść, tłumaczenia
(:func:`about_texts`) i przerywalne sprawdzanie aktualizacji (:class:`UpdateCheck`).

Cykl życia wątku: kit przy ``Close`` okna woła ``QThread.wait()`` bez limitu, więc
dialog najpierw przerywa :class:`UpdateCheck` (własny filtr zdarzeń, wołany przed
filtrem panelu) — zamknięcie nie czeka na sieć. Samo żądanie HTTP biegnie w wątku
daemon i kończy się po limicie czasu niezależnie od okna.
"""

from __future__ import annotations

import logging
import sys
import threading
from html import escape
from pathlib import Path

from chodzkos_gui_kit.qt.theme import ThemeName
from chodzkos_gui_kit.qt.titlebar import sync_titlebar
from chodzkos_gui_kit.qt.widgets import AboutPanel, AboutTexts, HelpWindow
from chodzkos_gui_kit.release import github_releases_url, is_update_available, latest_github_release
from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QPixmap, QShowEvent
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPushButton, QVBoxLayout, QWidget

from epubforge import __version__
from epubforge.gui.help_window import HELP_TITLE, populate_help_window
from epubforge.i18n import _

logger = logging.getLogger(__name__)

GITHUB_OWNER = "chodzkos"
GITHUB_REPO = "epubforge"
GITHUB_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"

# Limit pojedynczego żądania do GitHub API (s); oczekiwanie na wynik ma mały zapas.
_UPDATE_TIMEOUT_S = 5.0
_UPDATE_WAIT_MARGIN_S = 1.0


def _asset_path(name: str) -> Path:
    """Zwraca ścieżkę do zasobu z ``gui/assets`` — działa też w bundlu PyInstaller.

    W spakowanym ``.exe`` zasoby leżą pod ``sys._MEIPASS`` (z zachowaniem
    struktury pakietu), w trybie deweloperskim — obok modułu.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / "epubforge" / "gui" / "assets" / name
    return Path(__file__).resolve().parent / "assets" / name


def _load_logo() -> QPixmap | None:
    """Wczytuje ``logo.png`` z zasobów; brak pliku / błąd odczytu → ``None`` (bez logo)."""
    path = _asset_path("logo.png")
    if not path.is_file():
        return None
    pixmap = QPixmap(str(path))
    if pixmap.isNull():
        logger.warning("Nie udało się wczytać logo %s", path)
        return None
    return pixmap


def about_texts() -> AboutTexts:
    """Przetłumaczone (gettext) etykiety kitowego ``AboutPanel``.

    Wołane przy budowie okna, więc ``_()`` rozwiązuje się po załadowaniu locale.
    """
    return AboutTexts(
        version_label=_("Wersja {version}"),
        checking_update=_("Sprawdzanie aktualizacji…"),
        up_to_date=_("Nie znaleziono nowszej wersji."),
        update_available=_("Dostępna aktualizacja: {version}"),
        license_label=_("Licencja: {name}"),
    )


class UpdateCheck:
    """Przerywalny callback ``check_update`` dla kitowego ``AboutPanel``.

    Wywołanie (w wątku panelu) odpala żądanie w wątku daemon i czeka na wynik
    najwyżej ``timeout`` + zapas albo do :meth:`cancel` — wtedy wraca od razu
    z „brak aktualizacji". Brak sieci jest nieszkodliwy: ``(False, "")``.
    """

    def __init__(self, timeout: float = _UPDATE_TIMEOUT_S) -> None:
        self._timeout = timeout
        self._wake = threading.Event()
        self._latest: list[str | None] = []

    def cancel(self) -> None:
        """Przerywa oczekiwanie na sieć (bezpieczne z dowolnego wątku, wielokrotnie)."""
        self._wake.set()

    def __call__(self) -> tuple[bool, str]:
        """Zwraca ``(dostępna, wersja)`` wg kitowego ``is_update_available``."""
        if self._wake.is_set():
            return False, ""
        threading.Thread(target=self._fetch, name="epubforge-update-check", daemon=True).start()
        self._wake.wait(self._timeout + _UPDATE_WAIT_MARGIN_S)
        if not self._latest:
            return False, ""
        available, version = is_update_available(__version__, self._latest[0])
        return available, escape(version)  # kit wstawia tag do etykiety rich text

    def _fetch(self) -> None:
        """Pobiera tag najnowszego wydania (``None`` offline) i budzi oczekującego."""
        try:
            self._latest.append(
                latest_github_release(GITHUB_OWNER, GITHUB_REPO, timeout=self._timeout)
            )
        finally:
            self._wake.set()


class AboutDialog(QDialog):
    """Małe okno „O programie": kitowy ``AboutPanel``, pod nim „Pomoc" i „Zamknij"."""

    def __init__(self, parent: QWidget, mode: ThemeName) -> None:
        super().__init__(parent)
        self._mode = mode
        self._update_check = UpdateCheck()
        self.setWindowTitle(_("O programie"))
        layout = QVBoxLayout(self)

        self.about_panel = AboutPanel(
            app_name="EpubForge",
            version=__version__,
            description=_("Narzędzie do walidacji, naprawy i konwersji plików EPUB"),
            links=(("GitHub", GITHUB_URL),),
            license_name="MIT",
            logo=_load_logo(),
            check_update=self._update_check,
            releases_url=github_releases_url(GITHUB_OWNER, GITHUB_REPO),
            texts=about_texts(),
        )
        layout.addWidget(self.about_panel)

        help_button = QPushButton(_("Pomoc"))
        help_button.setToolTip(_("Otwórz pomoc offline (zakładki per funkcja)"))
        help_button.clicked.connect(self._open_help)
        layout.addWidget(help_button)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        if close_button is not None:
            close_button.setText(_("Zamknij"))
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.resize(440, 380)

    def set_mode(self, mode: ThemeName) -> None:
        """Aktualizuje motyw okna i ustawia pasek tytułu na ten motyw."""
        self._mode = mode
        sync_titlebar(self, mode)

    def done(self, result: int) -> None:
        """Przy każdym zamknięciu (Esc/„Zamknij"/X) przerywa i zatrzymuje sprawdzanie."""
        self._update_check.cancel()
        self.about_panel.stop_update_check()
        super().done(result)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 — Qt API
        """Ustawia pasek tytułu; filtr ``Close`` instaluje PO filtrze panelu.

        Qt woła filtry od ostatnio zainstalowanego, a panel instaluje swój w
        ``showEvent`` dziecka (przed rodzicem) — nasz ``cancel`` biegnie więc przed
        kitowym ``wait()`` i zamknięcie nie czeka na sieć.
        """
        super().showEvent(event)
        self.installEventFilter(self)
        sync_titlebar(self, self._mode)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 — Qt API
        """Przerywa sprawdzanie aktualizacji, zanim kitowy panel zacznie czekać."""
        if watched is self and event.type() == QEvent.Type.Close:
            self._update_check.cancel()
        return super().eventFilter(watched, event)

    def _open_help(self) -> None:
        """Otwiera offline okno pomocy (kitowy ``HelpWindow`` + zakładki EpubForge)."""
        window = HelpWindow(self, title=HELP_TITLE)
        populate_help_window(window)
        window.exec()
