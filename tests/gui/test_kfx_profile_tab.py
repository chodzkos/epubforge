"""Testy GUI profilu ``kindle-pl-kfx`` w zakładce Kindle (PySide6)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from epubforge.converters import (
    ConversionResult,
    KfxConverterContext,
    KfxDependencyError,
    KfxExportError,
    KfxOptions,
)
from epubforge.converters.kfx_profile import CAUSE_KFX_OUTPUT_MISSING, CAUSE_NO_OUTPUT
from epubforge.core import Tool
from epubforge.gui.tabs import kfx as kfx_module
from epubforge.gui.tabs.kfx import KfxTab, _run_kfx_worker
from epubforge.gui.tabs.kfx_profile import KfxProfileSection
from epubforge.gui.widgets import LogView

pytestmark = pytest.mark.gui


def _stub_batch_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zależności wsadu rozwiązane (bez sondy); testy podmieniają sam eksport."""
    context = KfxConverterContext(Path("/bin/calibre-debug"))
    monkeypatch.setattr(kfx_module, "resolve_kfx_context", lambda: context)


def _tab(qtbot: QtBot) -> KfxTab:
    tab = KfxTab(tools={"kindle_previewer": Tool("kindle_previewer", None)})
    qtbot.addWidget(tab)
    return tab


def test_profile_defaults_to_standard(qtbot: QtBot) -> None:
    tab = _tab(qtbot)
    assert tab.profile_section.profile() == "standard"
    assert tab._build_options_obj().profile == "standard"
    assert tab.profile_section.options_box.isHidden() is True
    assert isinstance(tab.log_view, LogView)


def test_selecting_kindle_pl_kfx_builds_options(qtbot: QtBot) -> None:
    tab = _tab(qtbot)
    tab.profile_section.set_profile("kindle-pl-kfx")
    tab.profile_section.clean_invisible_check.setChecked(True)
    tab.profile_section.repair_spaces_check.setChecked(True)
    tab.profile_section.hyphenate_check.setChecked(False)

    options = tab._build_options_obj()
    assert options == KfxOptions(
        fix_epub_first=True,
        profile="kindle-pl-kfx",
        hyphenate=False,
        clean_invisible=True,
        repair_spaces=True,
    )
    assert tab.profile_section.options_box.isHidden() is False
    assert tab.profile_section.previewer_note.isHidden() is False

    tab.profile_section.set_profile("standard")
    assert tab.profile_section.options_box.isHidden() is True
    assert tab._build_options_obj() == KfxOptions()


def test_worker_stops_batch_on_common_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Path] = []

    def fake(
        source: Path, target_dir: Path, options: KfxOptions, **kwargs: object
    ) -> ConversionResult:
        calls.append(source)
        raise KfxDependencyError(
            "Wtyczka KFX Output nie jest aktywna", cause=CAUSE_KFX_OUTPUT_MISSING
        )

    _stub_batch_context(monkeypatch)
    monkeypatch.setattr(kfx_module, "to_kfx_streaming", fake)
    lines: list[tuple[str, str]] = []
    files = [tmp_path / f"b{i}.epub" for i in range(3)]
    result = _run_kfx_worker(
        lambda text, level: lines.append((text, level)),
        lambda c, t: None,
        lambda: False,
        files,
        tmp_path,
        KfxOptions(profile="kindle-pl-kfx"),
    )
    assert result == (0, 3)
    assert calls == [files[0]]  # wspólna zależność — nie powtarzamy dla kolejnych plików
    text = "\n".join(t for t, _level in lines)
    assert CAUSE_KFX_OUTPUT_MISSING in text
    assert "2" in text  # liczba pominiętych plików w komunikacie


def test_worker_continues_after_individual_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake(
        source: Path, target_dir: Path, options: KfxOptions, **kwargs: object
    ) -> ConversionResult:
        if source.name == "bad.epub":
            raise KfxExportError("brak pliku KFX", cause=CAUSE_NO_OUTPUT)
        return ConversionResult(True, target_dir / f"{source.stem}.kfx", "", "calibre-debug")

    _stub_batch_context(monkeypatch)
    monkeypatch.setattr(kfx_module, "to_kfx_streaming", fake)
    lines: list[tuple[str, str]] = []
    files = [tmp_path / "bad.epub", tmp_path / "good.epub"]
    result = _run_kfx_worker(
        lambda text, level: lines.append((text, level)),
        lambda c, t: None,
        lambda: False,
        files,
        tmp_path,
        KfxOptions(profile="kindle-pl-kfx"),
    )
    assert result == (1, 2)
    errors = [t for t, level in lines if level == "err"]
    assert any(CAUSE_NO_OUTPUT in t for t in errors)


def test_recipe_worker_stops_on_shared_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from epubforge.gui.tabs import fixer as fixer_module
    from epubforge.recipes import Recipe

    calls: list[Path] = []

    def fake_run_recipe(recipe: object, path: Path, *args: object, **kwargs: object) -> tuple:
        calls.append(path)
        if path.name == "bad.epub":
            raise KfxExportError("zła książka", cause=CAUSE_NO_OUTPUT)
        raise KfxDependencyError("brak wtyczki", cause=CAUSE_KFX_OUTPUT_MISSING)

    monkeypatch.setattr(fixer_module, "run_recipe", fake_run_recipe)
    lines: list[tuple[str, str]] = []
    files = [tmp_path / "bad.epub", tmp_path / "b1.epub", tmp_path / "b2.epub"]
    result = fixer_module._run_recipe_worker(
        lambda text, level: lines.append((text, level)),
        lambda c, t: None,
        Recipe(name="r", description="", steps=(), path=tmp_path / "r.toml"),
        files,
    )
    assert result == (0, 3)
    assert calls == files[:2]  # błąd książki nie przerywa, wspólna zależność tak
    text = "\n".join(t for t, _level in lines)
    assert CAUSE_KFX_OUTPUT_MISSING in text
    assert "pominięto plików: 1" in text


def test_build_options_ignores_polish_options_for_standard_profile(qtbot: QtBot) -> None:
    """Opcje ``kindle-pl-kfx`` nie przeciekają do profilu ``standard``."""
    section = KfxProfileSection()
    qtbot.addWidget(section)
    section.set_profile("kindle-pl-kfx")
    section.repair_spaces_check.setChecked(True)
    section.clean_invisible_check.setChecked(True)
    section.set_profile("standard")
    assert section.build_options(fix_epub_first=False) == KfxOptions(fix_epub_first=False)
