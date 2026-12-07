"""Sekcje wyboru silnika (KFX, MOBI/AZW3) zakładki Kindle."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QRadioButton, QWidget

from epubforge.gui.tabs.kfx_texts import kindlegen_warning, kp3_warning
from epubforge.gui.widgets import Section
from epubforge.i18n import _


@dataclass(frozen=True)
class EngineChoice:
    """Jeden silnik do wyboru: wartość, etykieta, badge i tooltip."""

    value: str
    label: str
    badge: str
    tooltip: str


class EngineSection(Section):
    """Sekcja radiobuttonów silników + etykieta ostrzeżenia (pierwszy silnik domyślny)."""

    def __init__(
        self,
        title: str,
        choices: list[EngineChoice],
        warning_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        self.group = QButtonGroup(self)
        self.radios: dict[str, QRadioButton] = {}
        for index, choice in enumerate(choices):
            radio = QRadioButton(choice.label)
            radio.setToolTip(choice.tooltip)
            radio.setProperty("engine", choice.value)
            radio.setChecked(index == 0)
            self.group.addButton(radio)
            self.radios[choice.value] = radio
            row = QHBoxLayout()
            row.addWidget(radio)
            row.addWidget(QLabel(choice.badge))
            row.addStretch(1)
            self.content_layout().addLayout(row)
        self.warning = QLabel(warning_text)
        self.warning.setWordWrap(True)
        self.add_widget(self.warning)


def kfx_engine_section() -> EngineSection:
    """Sekcja silników KFX: Calibre + KFX Output (zalecane) i KP3 (eksperymentalne)."""
    return EngineSection(
        _("Silnik KFX"),
        [
            EngineChoice(
                "calibre",
                _("Calibre + wtyczka KFX"),
                _("ZALECANE"),
                _("Zalecany silnik KFX — Calibre z wtyczką KFX Output"),
            ),
            EngineChoice(
                "kindle-previewer",
                "Kindle Previewer 3",
                _("EKSPERYMENTALNE - wrażliwe na formatowanie"),
                _(
                    "Eksperymentalny silnik KFX — wrażliwy na nieidealny EPUB. "
                    "Preferuj Calibre + wtyczkę KFX Output."
                ),
            ),
        ],
        kp3_warning(),
    )


def mobi_engine_section() -> EngineSection:
    """Sekcja silników MOBI/AZW3: Calibre (zalecane) i wycofany kindlegen."""
    return EngineSection(
        _("Silnik MOBI/AZW3"),
        [
            EngineChoice(
                "calibre",
                "Calibre ebook-convert",
                _("ZALECANE"),
                _("Zalecany silnik MOBI/AZW3 — nowoczesny i aktywnie rozwijany"),
            ),
            EngineChoice(
                "kindlegen",
                "kindlegen",
                _("WYCOFANY - opcjonalny"),
                _(
                    "Wycofany przez Amazon (utknął na 2.9). Działa do MOBI, ale "
                    "zalecany jest Calibre ebook-convert."
                ),
            ),
        ],
        kindlegen_warning(),
    )
