"""Wsady GUI (zakładka Kindle i receptury w Napraw) sondują ``calibre-debug`` RAZ.

Prawdziwe ścieżki wykonania (``_run_kfx_worker`` → ``to_kfx_streaming``,
``_run_recipe_worker`` → ``run_recipe``) z liczącą atrapą ``calibre-debug``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests._kfx_counting import install_counting_kfx_env
from tests._kindle_pl import build_epub, posix_only, xhtml

from epubforge.converters import KfxOptions
from epubforge.gui.tabs.fixer import _run_recipe_worker
from epubforge.gui.tabs.kfx import _run_kfx_worker
from epubforge.recipes import resolve_recipe

pytestmark = [pytest.mark.gui, posix_only]


def _books(tmp_path: Path, count: int = 3) -> list[Path]:
    return [
        build_epub(tmp_path / "in" / f"b{i}.epub", {"text/ch1.xhtml": xhtml("<p>książka</p>")})
        for i in range(count)
    ]


def _bad(tmp_path: Path) -> Path:
    bad = tmp_path / "in" / "bad.epub"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"not a zip")
    return bad


def _kindle(files: list[Path], out: Path, lines: list[tuple[str, str]]) -> tuple[int, int]:
    return _run_kfx_worker(
        lambda text, level: lines.append((text, level)),
        lambda c, t: None,
        lambda: False,
        files,
        out,
        KfxOptions(profile="kindle-pl-kfx"),
    )


def test_kindle_worker_probes_once_per_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    lines: list[tuple[str, str]] = []
    assert _kindle(_books(tmp_path), tmp_path / "out", lines) == (3, 3)
    assert env.counts() == {"--version": 1, "-c": 1, "-r": 3}
    assert len(list((tmp_path / "out").glob("*.kfx"))) == 3


def test_kindle_worker_bad_then_good_and_fresh_per_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    lines: list[tuple[str, str]] = []
    files = [_bad(tmp_path), *_books(tmp_path, 2)]
    assert _kindle(files, tmp_path / "out", lines) == (2, 3)
    assert any("invalid_epub" in text for text, level in lines if level == "err")
    assert env.counts() == {"--version": 1, "-c": 1, "-r": 2}
    assert _kindle(files, tmp_path / "out", lines) == (2, 3)  # osobny wsad = świeża sonda
    assert env.counts() == {"--version": 2, "-c": 2, "-r": 4}


def test_recipe_worker_probes_once_per_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    recipe = resolve_recipe("kindle-pl-kfx")
    lines: list[tuple[str, str]] = []
    files = [_bad(tmp_path), *_books(tmp_path)]
    emit = lambda text, level: lines.append((text, level))  # noqa: E731
    assert _run_recipe_worker(emit, lambda c, t: None, recipe, files) == (3, 4)
    assert env.counts() == {"--version": 1, "-c": 1, "-r": 3}
    assert len(list((tmp_path / "in").glob("*.kfx"))) == 3
    assert _run_recipe_worker(emit, lambda c, t: None, recipe, files) == (3, 4)
    assert env.counts() == {"--version": 2, "-c": 2, "-r": 6}


def test_kindle_worker_missing_plugin_probes_once_and_aborts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "missing")
    lines: list[tuple[str, str]] = []
    assert _kindle(_books(tmp_path), tmp_path / "out", lines) == (0, 3)
    assert env.counts() == {"--version": 1, "-c": 1, "-r": 0}
    text = "\n".join(t for t, _level in lines)
    assert text.count("kfx_output_missing") == 1
    assert "pominięto plików: 2" in text
