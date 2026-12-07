"""Testy konwersji EPUB do KFX — jeden potok dla wszystkich wariantów opcji.

Dawne silniki (``ebook-convert`` z KFX Output, bezpośredni Kindle Previewer 3) zostały
usunięte: ``engine`` i profil ``standard`` to aliasy zgodności, a każde wywołanie
(sync, streaming, CLI) idzie przez ``calibre-debug -r "KFX Output"``. Atrapa
``calibre-debug`` — bez Calibre i Previewera w CI.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from epubforge.cli.main import main
from epubforge.converters import ConversionResult, KfxOptions, to_kfx, to_kfx_streaming
from epubforge.core.detection import Tools
from epubforge.fixers.hyphenator import SOFT_HYPHEN
from tests._kindle_pl import FakeKfxEnv, build_epub, install_fake_kfx_env, posix_only, read_member

pytestmark = posix_only

BODY = "<p>Konstantynopolitańczykowianeczka</p>"


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeKfxEnv:
    env = install_fake_kfx_env(tmp_path, monkeypatch)

    def forbidden() -> None:
        raise AssertionError("KFX nie może używać ebook-convert ani bezpośrednio Previewera")

    monkeypatch.setattr(Tools, "calibre_ebook_convert", staticmethod(forbidden))
    monkeypatch.setattr(Tools, "kindle_previewer", staticmethod(forbidden))
    return env


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return build_epub(
        tmp_path / "src" / "book.epub", {"text/ch1.xhtml": f"<html><body>{BODY}</body></html>"}
    )


def _sync(source: Path, out: Path, options: KfxOptions | None) -> ConversionResult:
    return to_kfx(source, out, options)


def _stream(source: Path, out: Path, options: KfxOptions | None) -> ConversionResult:
    return to_kfx_streaming(source, out, options, on_line=lambda text, level: None)


RUNNERS: list[Callable[[Path, Path, KfxOptions | None], ConversionResult]] = [_sync, _stream]
OPTIONS: list[KfxOptions | None] = [
    None,
    KfxOptions(),
    KfxOptions(engine="calibre"),
    KfxOptions(engine="kindle-previewer"),
    KfxOptions(engine="auto", profile="standard"),
    KfxOptions(engine="kindle-previewer", profile="kindle-pl-kfx"),
]


@pytest.mark.parametrize("runner", RUNNERS)
@pytest.mark.parametrize("options", OPTIONS)
def test_every_option_uses_direct_kfx_output_pipeline(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    runner: Callable[[Path, Path, KfxOptions | None], ConversionResult],
    options: KfxOptions | None,
) -> None:
    out = tmp_path / "out"
    result = runner(book, out, options)
    assert result.success is True
    assert result.engine == "calibre-debug"
    assert result.output_path == out / "book.kfx"
    assert (out / "book.kfx").read_bytes() == b"KFX-CONTENT"
    argv = json.loads(fake.argv_file.read_text(encoding="utf-8"))
    assert argv[:3] == ["-r", "KFX Output", "--"]
    assert Path(argv[3]).parent.parent == out  # transakcyjny katalog roboczy
    assert [p.name for p in out.iterdir()] == ["book.kfx"]


def test_only_kindle_pl_profile_applies_language_and_shy(
    fake: FakeKfxEnv, book: Path, tmp_path: Path
) -> None:
    to_kfx(book, tmp_path / "a", KfxOptions(profile="standard"))
    standard = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert SOFT_HYPHEN not in standard and 'lang="en"' not in standard
    to_kfx(book, tmp_path / "b", KfxOptions(profile="kindle-pl-kfx"))
    polish = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert SOFT_HYPHEN in polish and 'lang="en"' in polish


def test_fix_epub_first_works_on_copy(fake: FakeKfxEnv, tmp_path: Path) -> None:
    source = build_epub(
        tmp_path / "book.epub",
        {"text/ch1.xhtml": f"<html><body>{BODY}</body></html>", "s.css": "p { margin: 0 }\n"},
    )
    original = source.read_bytes()
    to_kfx(source, tmp_path / "out", KfxOptions(fix_epub_first=True))
    assert source.read_bytes() == original
    assert not (tmp_path / "book.epub.bak").exists()


def test_legacy_modules_paths_are_gone() -> None:
    import epubforge.converters.to_kfx as module

    for name in (
        "_resolve_engine",
        "_convert_with_kindle_previewer",
        "_kp3_streaming",
        "_fix_epub",
    ):
        assert not hasattr(module, name), name


@pytest.mark.parametrize("engine", ["auto", "calibre", "kindle-previewer"])
def test_cli_engine_spellings_are_aliases(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    engine: str,
) -> None:
    out = tmp_path / "out"
    code = main(["kfx", str(book), "--engine", engine, "--no-fix", "--output-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert f"Utworzono KFX: {out / 'book.kfx'}" in captured.out
    argv = json.loads(fake.argv_file.read_text(encoding="utf-8"))
    assert argv[:3] == ["-r", "KFX Output", "--"]
