"""Sekcja profilu eksportu KFX (``standard`` / ``kindle-pl-kfx``) zakładki Kindle.

Widżet wyłącznie zbiera wybór użytkownika — logika profilu żyje w
:mod:`epubforge.converters.kfx_profile`. Profil ``kindle-pl-kfx`` nie ma Kindle
Previewer jako silnika: zakładka blokuje wtedy ten wybór (sygnał
:attr:`KfxProfileSection.profile_changed`).
"""

from __future__ import annotations

from typing import cast

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QLabel, QRadioButton, QVBoxLayout, QWidget

from epubforge.converters import KINDLE_PL_KFX
from epubforge.converters.to_kfx import KfxProfile
from epubforge.gui.widgets import Section
from epubforge.i18n import _


class KfxProfileSection(Section):
    """Wybór profilu KFX i opcji profilu ``kindle-pl-kfx``."""

    profile_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(_("Profil KFX"), parent)
        self.profile_group = QButtonGroup(self)
        standard = QRadioButton(_("Standardowy"))
        standard.setToolTip(_("Dotychczasowy eksport: wybrany silnik KFX bez dodatkowych kroków"))
        standard.setProperty("profile", "standard")
        standard.setChecked(True)
        polish = QRadioButton(_("kindle-pl-kfx — polska książka (calibre-debug + KFX Output)"))
        polish.setToolTip(
            _(
                "Tymczasowa kopia EPUB-a: dzielenie wyrazów Pyphen, lang=en dla Kindle, "
                'potem calibre-debug -r "KFX Output". Źródło nie jest modyfikowane.'
            )
        )
        polish.setProperty("profile", KINDLE_PL_KFX)
        for radio in (standard, polish):
            self.profile_group.addButton(radio)
            radio.toggled.connect(self._on_toggled)
            self.add_widget(radio)
        self.options_box = self._build_options_box()
        self.add_widget(self.options_box)
        self.options_box.setVisible(False)

    def _build_options_box(self) -> QWidget:
        """Opcje profilu ``kindle-pl-kfx`` (widoczne tylko dla tego profilu)."""
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(18, 0, 0, 0)
        self.hyphenate_check = QCheckBox(
            _("Dziel wyrazy (Pyphen) i zastosuj obejście językowe Kindle")
        )
        self.hyphenate_check.setChecked(True)
        self.hyphenate_check.setToolTip(
            _(
                "Miękkie łączniki + lang=en na body; obce fragmenty zachowują język, "
                "dc:language w OPF pozostaje polski. Wyłączenie pomija obejście."
            )
        )
        self.clean_invisible_check = QCheckBox(_("Usuń serie niewidocznych znaków (3 i więcej)"))
        self.repair_spaces_check = QCheckBox(_("Napraw spacje w nazwach zasobów"))
        self.previewer_note = QLabel(
            _(
                "Kindle Previewer jest wymagany przez wtyczkę KFX Output, ale jego "
                "dostępność potwierdza dopiero eksport. Brak wspólnej zależności "
                "przerywa wsad."
            )
        )
        self.previewer_note.setWordWrap(True)
        for widget in (
            self.hyphenate_check,
            self.clean_invisible_check,
            self.repair_spaces_check,
            self.previewer_note,
        ):
            layout.addWidget(widget)
        return box

    def profile(self) -> KfxProfile:
        """Aktualnie wybrany profil."""
        button = self.profile_group.checkedButton()
        return cast(KfxProfile, button.property("profile")) if button is not None else "standard"

    def set_profile(self, profile: KfxProfile) -> None:
        """Programowo wybiera profil."""
        for button in self.profile_group.buttons():
            if button.property("profile") == profile:
                button.setChecked(True)

    def option_kwargs(self) -> dict[str, object]:
        """Argumenty ``KfxOptions`` zależne od profilu."""
        if self.profile() != KINDLE_PL_KFX:
            return {"profile": "standard"}
        return {
            "profile": KINDLE_PL_KFX,
            "hyphenate": self.hyphenate_check.isChecked(),
            "clean_invisible": self.clean_invisible_check.isChecked(),
            "repair_spaces": self.repair_spaces_check.isChecked(),
        }

    def _on_toggled(self, checked: bool) -> None:
        """Pokazuje opcje profilu i powiadamia zakładkę."""
        if not checked:
            return
        profile = self.profile()
        self.options_box.setVisible(profile == KINDLE_PL_KFX)
        self.profile_changed.emit(profile)
