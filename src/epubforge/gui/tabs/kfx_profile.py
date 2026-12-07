"""Sekcja profilu eksportu KFX (``standard`` / ``kindle-pl-kfx``) zakładki Kindle.

Widżet wyłącznie zbiera wybór użytkownika — logika żyje w
:mod:`epubforge.converters.kfx_profile`. Oba profile używają tego samego potoku
``calibre-debug -r "KFX Output"``; ``kindle-pl-kfx`` dodaje przygotowanie polskiej
książki. Wyboru silnika KFX nie ma (wtyczka sama uruchamia Kindle Previewer).
"""

from __future__ import annotations

from typing import cast

from PySide6.QtWidgets import QButtonGroup, QCheckBox, QLabel, QRadioButton, QVBoxLayout, QWidget

from epubforge.converters import KINDLE_PL_KFX
from epubforge.converters.to_kfx import KfxOptions, KfxProfile
from epubforge.gui.widgets import Section
from epubforge.i18n import _


class KfxProfileSection(Section):
    """Wybór profilu KFX i opcji profilu ``kindle-pl-kfx``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(_("Profil KFX"), parent)
        self.profile_group = QButtonGroup(self)
        standard = QRadioButton(_("Standardowy"))
        standard.setToolTip(
            _("calibre-debug + KFX Output, bez dzielenia wyrazów i obejścia językowego")
        )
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
        self.previewer_note = QLabel(
            _(
                "Kindle Previewer jest wymagany przez wtyczkę KFX Output, ale jego "
                "dostępność potwierdza dopiero eksport. Brak wspólnej zależności "
                "przerywa wsad."
            )
        )
        self.previewer_note.setWordWrap(True)
        self.add_widget(self.previewer_note)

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
        for widget in (
            self.hyphenate_check,
            self.clean_invisible_check,
            self.repair_spaces_check,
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

    def build_options(self, *, fix_epub_first: bool) -> KfxOptions:
        """Składa :class:`KfxOptions` z wybranego profilu i jego opcji.

        Opcje ``kindle-pl-kfx`` trafiają do wyniku tylko dla tego profilu; profil
        ``standard`` zostawia domyślne wartości :class:`KfxOptions`.
        """
        if self.profile() != KINDLE_PL_KFX:
            return KfxOptions(fix_epub_first=fix_epub_first, profile="standard")
        return KfxOptions(
            fix_epub_first=fix_epub_first,
            profile=KINDLE_PL_KFX,
            hyphenate=self.hyphenate_check.isChecked(),
            clean_invisible=self.clean_invisible_check.isChecked(),
            repair_spaces=self.repair_spaces_check.isChecked(),
        )

    def _on_toggled(self, checked: bool) -> None:
        """Pokazuje opcje profilu ``kindle-pl-kfx`` tylko dla tego profilu."""
        if checked:
            self.options_box.setVisible(self.profile() == KINDLE_PL_KFX)
