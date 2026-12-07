"""Zakładka GUI eksportu EPUB do formatów Kindle (KFX/MOBI/AZW3) — Qt.

Profil ``kindle-pl-kfx`` (sekcja :class:`KfxProfileSection`) korzysta z tego samego
strumieniowego potoku co CLI; log trafia do ``LogView``. Brak wspólnej zależności
(silnik, wtyczka, Kindle Previewer) przerywa wsad raz, błąd pojedynczej książki nie.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from epubforge.converters import (
    KINDLE_PL_KFX,
    KfxOptions,
    MobiOptions,
    to_kfx_streaming,
    to_mobi_streaming,
)
from epubforge.converters.to_kfx import KfxEngine
from epubforge.converters.to_mobi import MobiEngine, MobiFormat
from epubforge.core import Tool
from epubforge.core.config import Config
from epubforge.core.exceptions import ConverterNotFoundError
from epubforge.gui.output import remember_output_dir, remembered_output_dir, resolve_output_dir
from epubforge.gui.tabs.kfx_engines import kfx_engine_section, mobi_engine_section
from epubforge.gui.tabs.kfx_profile import KfxProfileSection
from epubforge.gui.tabs.kfx_texts import format_tooltip as _format_tooltip
from epubforge.gui.widgets import (
    FileList,
    LogView,
    PathEntry,
    Section,
    file_list_count_label,
    file_list_texts,
    make_scrollable,
    path_entry_texts,
)
from epubforge.gui.workers import EmitLine, EmitProgress, ShouldCancel, Worker
from epubforge.i18n import _, ngettext

logger = logging.getLogger(__name__)


class KfxTab(QWidget):
    """Zakładka batchowego eksportu EPUB do KFX/MOBI/AZW3."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        tools: dict[str, Tool] | None = None,
        config: Config | None = None,
    ) -> None:
        super().__init__(parent)
        self.tools = tools if tools is not None else {}
        self.config_data: Config = config if config is not None else {}
        self._running = False
        self._worker: Worker | None = None

        self._build_layout()
        self._on_format_change()

        remembered = remembered_output_dir(self.config_data)
        if remembered:
            self.output_dir.set(remembered)

    # ── Budowa UI ─────────────────────────────────────────────────────────────

    def _build_layout(self) -> None:
        """Buduje dwukolumnowy układ: pliki po lewej, opcje po prawej."""
        content = QWidget()
        outer = QVBoxLayout(content)
        outer.setContentsMargins(12, 12, 12, 12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(splitter, stretch=1)

        left = QWidget()
        self._build_file_list(left)
        right = QWidget()
        self._build_right(right)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)

        self._build_status(outer)
        outer.addStretch(1)

        root = QVBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(make_scrollable(content))
        self.setLayout(root)

    def _build_file_list(self, parent: QWidget) -> None:
        """Buduje listę plików EPUB."""
        layout = QVBoxLayout(parent)
        layout.setContentsMargins(0, 0, 10, 0)
        section = Section(_("Pliki EPUB"))
        layout.addWidget(section)
        self.file_list = FileList(
            extensions={".epub"},
            config=self.config_data,
            texts=file_list_texts(),
            count_label=file_list_count_label,
        )
        self.file_list.files_changed.connect(self._on_files_changed)
        section.add_widget(self.file_list)

    def _build_right(self, parent: QWidget) -> None:
        """Buduje kolumnę formatu, silników, opcji, logu i akcji."""
        layout = QVBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        self._build_format_section(layout)
        self._build_engine_sections(layout)
        self._build_options_section(layout)
        self._build_log(layout)
        self._build_actions(layout)

    def _build_format_section(self, layout: QVBoxLayout) -> None:
        """Buduje wybór formatu docelowego (KFX / MOBI / AZW3)."""
        section = Section(_("Format docelowy"))
        layout.addWidget(section)
        row = QHBoxLayout()
        self.format_group = QButtonGroup(self)
        for value, label in (("kfx", "KFX"), ("mobi", "MOBI"), ("azw3", "AZW3")):
            radio = QRadioButton(label)
            radio.setToolTip(_format_tooltip(value))
            radio.setProperty("fmt", value)
            if value == "kfx":
                radio.setChecked(True)
            radio.toggled.connect(self._on_format_change)
            self.format_group.addButton(radio)
            row.addWidget(radio)
        row.addStretch(1)
        section.content_layout().addLayout(row)

    def _build_engine_sections(self, layout: QVBoxLayout) -> None:
        """Buduje sekcje silników (KFX i MOBI) — widoczna jest jedna naraz — i profilu KFX."""
        self.kfx_engine_section = kfx_engine_section()
        self.kfx_engine_group = self.kfx_engine_section.group
        self.kp3_warning = self.kfx_engine_section.warning
        self._kfx_calibre_radio = self.kfx_engine_section.radios["calibre"]
        self._kfx_kp3_radio = self.kfx_engine_section.radios["kindle-previewer"]
        for radio in self.kfx_engine_section.radios.values():
            radio.toggled.connect(self._refresh_kp3_warning)
        self.mobi_engine_section = mobi_engine_section()
        self.mobi_engine_group = self.mobi_engine_section.group
        self.kindlegen_warning = self.mobi_engine_section.warning
        for radio in self.mobi_engine_section.radios.values():
            radio.toggled.connect(self._refresh_kindlegen_warning)
        self.profile_section = KfxProfileSection()
        self.profile_section.profile_changed.connect(self._on_profile_changed)
        layout.addWidget(self.kfx_engine_section)
        layout.addWidget(self.profile_section)
        layout.addWidget(self.mobi_engine_section)

    def _build_options_section(self, layout: QVBoxLayout) -> None:
        """Buduje pozostałe opcje konwersji."""
        section = Section(_("Opcje"))
        layout.addWidget(section)

        self.fix_epub_check = QCheckBox(_("Napraw EPUB przed konwersją"))
        self.fix_epub_check.setChecked(True)
        self.fix_epub_check.setToolTip(
            _("Przed eksportem uruchamia podstawową naprawę CSS (zalecane)")
        )
        section.add_widget(self.fix_epub_check)

        form = QFormLayout()
        section.content_layout().addLayout(form)
        self.output_dir = PathEntry(
            mode="dir",
            config=self.config_data,
            remember_key="last_output_dir",
            texts=path_entry_texts(),
        )
        self.output_dir.entry.setToolTip(
            _("Folder na pliki wynikowe; puste = zapis obok pliku źródłowego")
        )
        form.addRow(_("Folder wyjściowy"), self.output_dir)

    def _build_log(self, layout: QVBoxLayout) -> None:
        """Buduje pole logu konwersji."""
        section = Section(_("Log"))
        layout.addWidget(section, stretch=1)
        self.log_view = LogView()
        section.add_widget(self.log_view)

    def _build_actions(self, layout: QVBoxLayout) -> None:
        """Buduje przycisk konwersji."""
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.cancel_button = QPushButton(_("Anuluj"))
        self.cancel_button.setToolTip(_("Przerywa trwający eksport (kończy proces silnika)"))
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel)
        actions.addWidget(self.cancel_button)
        self.convert_button = QPushButton(_("Konwertuj"))
        self.convert_button.setToolTip(
            _(
                "Eksportuje wybrane pliki EPUB do wybranego formatu Kindle "
                "(KFX/MOBI/AZW3). Puste pole folderu = zapis obok źródła."
            )
        )
        self.convert_button.setEnabled(False)
        self.convert_button.clicked.connect(self._run_conversion)
        actions.addWidget(self.convert_button)
        layout.addLayout(actions)

    def _build_status(self, layout: QVBoxLayout) -> None:
        """Buduje pasek statusu i postępu batch processing."""
        row = QHBoxLayout()
        self.status_label = QLabel(_("Dodaj pliki EPUB"))
        row.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        row.addWidget(self.progress_bar, stretch=1)
        layout.addLayout(row)

    # ── Reakcje UI ──────────────────────────────────────────────────────────────

    def _current_format(self) -> str:
        """Zwraca wybrany format docelowy (kfx/mobi/azw3)."""
        button = self.format_group.checkedButton()
        return cast(str, button.property("fmt")) if button is not None else "kfx"

    def _on_format_change(self) -> None:
        """Pokazuje sekcję silnika właściwą dla wybranego formatu."""
        fmt = self._current_format()
        is_kfx = fmt == "kfx"
        self.kfx_engine_section.setVisible(is_kfx)
        self.profile_section.setVisible(is_kfx)
        self.mobi_engine_section.setVisible(not is_kfx)
        if is_kfx:
            self._refresh_kp3_warning()
        else:
            self._refresh_kindlegen_warning()
        self.convert_button.setText(_("Konwertuj do {format}").format(format=fmt.upper()))

    def _on_files_changed(self, files: list[Path]) -> None:
        """Aktualizuje przycisk i podpowiada katalog wyjściowy, gdy pole puste."""
        self.convert_button.setEnabled(bool(files) and not self._running)
        count = len(files)
        self._set_status(
            ngettext("Wybrano {n} plik EPUB", "Wybrano {n} plików EPUB", count).format(n=count)
        )
        if files and not self.output_dir.get().strip():
            self.output_dir.set(str(files[0].parent))

    def _kfx_engine(self) -> KfxEngine:
        """Zwraca wybrany silnik KFX."""
        button = self.kfx_engine_group.checkedButton()
        return cast(KfxEngine, button.property("engine")) if button is not None else "calibre"

    def _mobi_engine(self) -> MobiEngine:
        """Zwraca wybrany silnik MOBI/AZW3."""
        button = self.mobi_engine_group.checkedButton()
        return cast(MobiEngine, button.property("engine")) if button is not None else "calibre"

    def _refresh_kp3_warning(self) -> None:
        """Pokazuje porady przy eksperymentalnym KP3 (tylko w trybie KFX)."""
        self.kp3_warning.setVisible(
            self._current_format() == "kfx" and self._kfx_engine() == "kindle-previewer"
        )

    def _on_profile_changed(self, profile: str) -> None:
        """``kindle-pl-kfx`` nie używa Kindle Previewer jako silnika — blokuje ten wybór."""
        polish = profile == KINDLE_PL_KFX
        if polish and self._kfx_kp3_radio.isChecked():
            self._kfx_calibre_radio.setChecked(True)
        self._kfx_kp3_radio.setEnabled(not polish)
        self._refresh_kp3_warning()

    def _refresh_kindlegen_warning(self) -> None:
        """Pokazuje ostrzeżenie przy wybraniu wycofanego kindlegen."""
        self.kindlegen_warning.setVisible(
            self._current_format() != "kfx" and self._mobi_engine() == "kindlegen"
        )

    # ── Logika konwersji ─────────────────────────────────────────────────────────

    def _build_options_obj(self) -> KfxOptions:
        """Składa KfxOptions z aktualnego stanu formularza."""
        kwargs = self.profile_section.option_kwargs()
        engine = self._kfx_engine()
        if kwargs.get("profile") == KINDLE_PL_KFX and engine == "kindle-previewer":
            engine = "calibre"
        return KfxOptions(
            engine=engine,
            fix_epub_first=self.fix_epub_check.isChecked(),
            **kwargs,  # type: ignore[arg-type]
        )

    def _build_mobi_options(self) -> MobiOptions:
        """Składa MobiOptions z aktualnego stanu formularza."""
        return MobiOptions(
            fmt=cast(MobiFormat, self._current_format()),
            engine=self._mobi_engine(),
            fix_epub_first=self.fix_epub_check.isChecked(),
        )

    def _run_conversion(self) -> None:
        """Waliduje formularz i uruchamia konwersję w wątku roboczym."""
        if self._running:
            return
        files = self.file_list.files()
        if not files:
            self._set_status(_("Brak plików EPUB do konwersji"))
            return
        output = self.output_dir.get().strip()

        self._running = True
        self.convert_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.log_view.clear()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_status(_("Konwersja trwa..."))

        remember_output_dir(self.config_data, output)
        output_dir = Path(output) if output else None
        if self._current_format() == "kfx":
            self._worker = Worker(_run_kfx_worker, files, output_dir, self._build_options_obj())
        else:
            self._worker = Worker(_run_mobi_worker, files, output_dir, self._build_mobi_options())
        self._worker.line.connect(self.log_view.append_line)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._finish_conversion)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.start()

    def _cancel(self) -> None:
        """Zgłasza anulowanie trwającego eksportu (kooperacyjne)."""
        if self._worker is not None and self._running:
            self.cancel_button.setEnabled(False)
            self._set_status(_("Anulowanie…"))
            self._worker.cancel()

    def _on_progress(self, current: int, total: int) -> None:
        """Aktualizuje pasek postępu (procent silnika: current/total)."""
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(current)

    def _reset_after_run(self) -> None:
        """Przywraca stan przycisków po zakończeniu/przerwaniu pracy."""
        self._running = False
        self.convert_button.setEnabled(bool(self.file_list.files()))
        self.cancel_button.setEnabled(False)

    def _finish_conversion(self, result: object) -> None:
        """Aktualizuje UI po zakończeniu konwersji."""
        succeeded, total = cast(tuple[int, int], result)
        self._reset_after_run()
        self.progress_bar.setValue(self.progress_bar.maximum())
        self._set_status(_("Zakończono: {done}/{total} OK").format(done=succeeded, total=total))

    def _on_cancelled(self) -> None:
        """Obsługuje anulowanie eksportu przez użytkownika."""
        self._reset_after_run()
        self.progress_bar.setValue(0)
        self.log_view.append_line(_("Anulowano"), "warn")
        self._set_status(_("Anulowano"))

    def _on_failed(self, message: str) -> None:
        """Obsługuje nieoczekiwany błąd wątku konwersji."""
        self._reset_after_run()
        self.log_view.append_line(_("BŁĄD: {message}").format(message=message), "err")
        self._set_status(_("Konwersja przerwana błędem"))

    def _set_status(self, text: str) -> None:
        """Ustawia tekst paska statusu zakładki."""
        self.status_label.setText(text)


def _run_kfx_worker(
    emit_line: EmitLine,
    emit_progress: EmitProgress,
    should_cancel: ShouldCancel,
    files: list[Path],
    target_dir: Path | None,
    options: KfxOptions,
) -> tuple[int, int]:
    """Konwertuje pliki do KFX po kolei. Zwraca ``(udane, łącznie)``.

    Brak wspólnej zależności (``ConverterNotFoundError``) przerywa wsad — kolejne
    pliki i tak by się nie udały; błąd pojedynczej książki nie zatrzymuje reszty.
    """
    succeeded = 0
    total = len(files)
    for index, source in enumerate(files):
        if should_cancel():
            break
        emit_line(f"→ {source.name}", "cmd")
        emit_progress(0, 100)
        try:
            result = to_kfx_streaming(
                source,
                resolve_output_dir(target_dir, source),
                options,
                on_line=emit_line,
                on_progress=emit_progress,
                should_cancel=should_cancel,
            )
        except ConverterNotFoundError as exc:
            cause = getattr(exc, "cause", "dependency_missing")
            emit_line(
                _("BŁĄD wspólnej zależności [{cause}]: {error}").format(cause=cause, error=exc),
                "err",
            )
            emit_line(
                _("Przerwano wsad — pominięto plików: {n}").format(n=total - index - 1), "warn"
            )
            break
        except Exception as exc:
            logger.exception("Błąd konwersji KFX: %s", source)
            cause = getattr(exc, "cause", None)
            prefix = f"[{cause}] " if cause else ""
            emit_line(_("BŁĄD: {error}").format(error=f"{prefix}{exc}"), "err")
            continue
        if result.cancelled:
            break
        emit_line(
            _("OK [{engine}]: {name}").format(engine=result.engine, name=result.output_path.name),
            "ok",
        )
        succeeded += 1
    return succeeded, total


def _run_mobi_worker(
    emit_line: EmitLine,
    emit_progress: EmitProgress,
    should_cancel: ShouldCancel,
    files: list[Path],
    target_dir: Path | None,
    options: MobiOptions,
) -> tuple[int, int]:
    """Konwertuje pliki do MOBI/AZW3 po kolei. Zwraca ``(udane, łącznie)``."""
    succeeded = 0
    total = len(files)
    for source in files:
        if should_cancel():
            break
        emit_line(f"→ {source.name}", "cmd")
        emit_progress(0, 100)
        target = resolve_output_dir(target_dir, source) / f"{source.stem}.{options.fmt}"
        try:
            result = to_mobi_streaming(
                source,
                target,
                options,
                on_line=emit_line,
                on_progress=emit_progress,
                should_cancel=should_cancel,
            )
        except Exception as exc:
            logger.exception("Błąd konwersji MOBI/AZW3: %s", source)
            emit_line(_("BŁĄD: {error}").format(error=exc), "err")
            continue
        if result.cancelled:
            break
        emit_line(
            _("OK [{engine}]: {name}").format(engine=result.engine, name=result.output_path.name),
            "ok",
        )
        succeeded += 1
    return succeeded, total
