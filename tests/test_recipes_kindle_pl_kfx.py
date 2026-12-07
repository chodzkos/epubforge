"""Testy receptury ``kindle-pl-kfx`` i rozróżnienia błędów wsadu.

* receptura wbudowana ``kindle-pl-kfx`` = krok ``to_kfx`` z ``profile = "kindle-pl-kfx"``;
  ``kindle-pl`` pozostaje eksportem MOBI;
* brak wspólnej zależności (calibre-debug / KFX Output) przerywa wsad RAZ, przed
  przetwarzaniem plików (kod 2), zamiast powtarzać ten sam błąd per plik — dla KAŻDEGO
  profilu KFX; brak zależności wykryty w trakcie (Previewer, Wine) też przerywa wsad;
* błąd pojedynczej książki nie zatrzymuje pozostałych (kod 1).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from epubforge.cli.main import main
from epubforge.converters import KfxOptions
from epubforge.recipes import discover_recipes
from tests._kindle_pl import build_epub, install_fake_kfx_env, posix_only, xhtml


def _recipes() -> dict[str, object]:
    return {recipe.name: recipe for recipe in discover_recipes(Path("/nonexistent-user-dir"))}


def test_builtin_kindle_pl_kfx_recipe() -> None:
    recipes = _recipes()
    recipe = recipes["kindle-pl-kfx"]
    steps = recipe.steps  # type: ignore[attr-defined]
    assert [step.op for step in steps] == ["to_kfx"]
    options = steps[0].options
    assert isinstance(options, KfxOptions)
    assert options.profile == "kindle-pl-kfx"
    assert options.hyphenate is True
    assert options.engine in {"auto", "calibre"}


def test_kindle_pl_remains_mobi() -> None:
    recipe = _recipes()["kindle-pl"]
    ops = [step.op for step in recipe.steps]  # type: ignore[attr-defined]
    assert ops[-1] == "to_mobi"
    assert "to_kfx" not in ops


@posix_only
def test_run_recipe_exports_kfx_without_touching_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_fake_kfx_env(tmp_path, monkeypatch)
    book = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml("<p>niezwykłość</p>")})
    original = book.read_bytes()
    out = tmp_path / "out"
    assert main(["run", "kindle-pl-kfx", str(book), "--out-dir", str(out)]) == 0
    assert (out / "b.kfx").read_bytes() == b"KFX-CONTENT"
    assert book.read_bytes() == original
    assert not (tmp_path / "b.epub.bak").exists()


@posix_only
def test_common_dependency_failure_stops_batch_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "missing")
    books = [
        build_epub(tmp_path / f"b{i}.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")}) for i in range(3)
    ]
    code = main(["run", "kindle-pl-kfx", *map(str, books), "--out-dir", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert "kfx_output_missing" in captured.err
    assert captured.err.count("kfx_output_missing") == 1
    assert not (tmp_path / "out").exists()


@posix_only
def test_individual_failure_does_not_stop_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_fake_kfx_env(tmp_path, monkeypatch)
    good = build_epub(tmp_path / "good.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")})
    broken = tmp_path / "broken.epub"
    broken.write_bytes(b"not a zip")
    out = tmp_path / "out"
    code = main(["run", "kindle-pl-kfx", str(broken), str(good), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 1
    assert (out / "good.kfx").read_bytes() == b"KFX-CONTENT"
    assert "invalid_epub" in captured.out


@posix_only
@pytest.mark.parametrize("jobs", ["1", "2"])
def test_dependency_found_during_export_stops_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], jobs: str
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_MODE", "previewer")
    books = [
        build_epub(tmp_path / f"b{i}.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")}) for i in range(3)
    ]
    out = tmp_path / "out"
    code = main(["run", "kindle-pl-kfx", *map(str, books), "--out-dir", str(out), "--jobs", jobs])
    captured = capsys.readouterr()
    assert code == 2
    assert "kindle_previewer_missing" in captured.out
    assert "wspólna zależność" in captured.out
    assert "Przerwano wsad" in captured.err
    if jobs == "1":
        assert "pominięto plików: 2" in captured.err
        assert captured.out.count("kindle_previewer_missing") == 1
    assert fake.argv_file.exists()


@posix_only
def test_standard_kfx_recipe_also_checks_dependencies_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "disabled")
    recipe = tmp_path / "kfx.toml"
    recipe.write_text('name = "kfx"\n[[steps]]\nop = "to_kfx"\n', encoding="utf-8")
    book = build_epub(tmp_path / "b.epub", {"text/ch1.xhtml": xhtml("<p>x</p>")})
    code = main(["run", str(recipe), str(book), "--out-dir", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert code == 2
    assert captured.err.count("kfx_output_disabled") == 1
    assert "--enable-plugin" in captured.err
