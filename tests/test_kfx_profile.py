"""Testy profilu ``kindle-pl-kfx``: przygotowanie EPUB-a + ``calibre-debug -r "KFX Output"``.

Prawdziwy subprocess: atrapa ``calibre-debug`` (skrypt Pythona w ``PATH``) — bez Calibre,
wtyczki ani Kindle Previewer. Sprawdzamy dokładny argv, atomową podmianę wyniku,
zachowanie istniejącego dobrego KFX przy błędach, timeout i anulowanie.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from epubforge.converters import ConversionResult, KfxOptions, kfx_profile, to_kfx, to_kfx_streaming
from epubforge.converters.kfx_prepare import PrepareOptions, prepare_kindle_pl_epub
from epubforge.core import Epub
from epubforge.core.detection import Tool, Tools
from epubforge.core.exceptions import ConversionError, ConverterNotFoundError
from epubforge.fixers import HyphenationOptions, hyphenate
from epubforge.fixers.hyphenator import SOFT_HYPHEN
from epubforge.fixers.kindle_lang import HYPHENS_STYLE_ID
from tests._kindle_pl import (
    FakeKfxEnv,
    build_epub,
    install_fake_kfx_env,
    posix_only,
    read_member,
    xhtml,
)

pytestmark = posix_only

PROFILE = KfxOptions(profile="kindle-pl-kfx")
BODY = '<p>Konstantynopolitańczykowianeczka i <span lang="de">Schifffahrtsgesellschaft</span>.</p>'


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeKfxEnv:
    return install_fake_kfx_env(tmp_path, monkeypatch)


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return build_epub(tmp_path / "src" / "Pan Tadeusz.epub", {"text/ch1.xhtml": xhtml(BODY)})


def _existing_good(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    good = out / "Pan Tadeusz.kfx"
    good.write_bytes(b"GOOD-OLD-KFX")
    return good


def _assert_no_leftovers(out: Path) -> None:
    assert [p.name for p in out.iterdir() if p.name.startswith(".epubforge")] == []


def test_profile_runs_calibre_debug_with_exact_argv(
    fake: FakeKfxEnv, book: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    original = book.read_bytes()
    result = to_kfx(book, out, PROFILE)

    target = out / "Pan Tadeusz.kfx"
    assert result.success is True
    assert result.output_path == target
    assert result.engine == "calibre-debug"
    assert target.read_bytes() == b"KFX-CONTENT"
    assert book.read_bytes() == original  # źródło nietknięte
    assert not (book.parent / "Pan Tadeusz.epub.bak").exists()
    argv = json.loads(fake.argv_file.read_text(encoding="utf-8"))
    assert argv[:3] == ["-r", "KFX Output", "--"]
    assert len(argv) == 5
    prepared, temp_out = Path(argv[3]), Path(argv[4])
    assert prepared.suffix == ".epub" and prepared != book
    assert temp_out.suffix == ".kfx" and temp_out != target
    assert temp_out.parent.parent == out  # tymczasowy wynik w katalogu docelowym (atomowy replace)
    _assert_no_leftovers(out)

    # Przygotowany EPUB: obejście językowe + miękkie łączniki, OPF nadal polski.
    chapter = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert 'lang="en"' in chapter and 'xml:lang="en"' in chapter
    assert SOFT_HYPHEN in chapter
    assert 'lang="de"' in chapter
    assert HYPHENS_STYLE_ID in chapter
    assert "<dc:language>pl</dc:language>" in read_member(fake.keep_file, "OEBPS/content.opf")


def test_streaming_uses_same_pipeline(fake: FakeKfxEnv, book: Path, tmp_path: Path) -> None:
    lines: list[tuple[str, str]] = []
    progress: list[tuple[int, int]] = []
    result = to_kfx_streaming(
        book,
        tmp_path / "out",
        PROFILE,
        on_line=lambda text, level: lines.append((text, level)),
        on_progress=lambda cur, total: progress.append((cur, total)),
    )
    assert result.success is True
    assert result.engine == "calibre-debug"
    assert (tmp_path / "out" / "Pan Tadeusz.kfx").read_bytes() == b"KFX-CONTENT"
    assert any("KFX Output: converting" in text for text, _level in lines)
    assert (50, 100) in progress
    argv = json.loads(fake.argv_file.read_text(encoding="utf-8"))
    assert argv[:3] == ["-r", "KFX Output", "--"]


@pytest.mark.parametrize(
    ("mode", "cause"),
    [
        ("noout", "no_output"),
        ("empty", "no_output"),
        ("error-with-output", "conversion_error_reported"),
        ("fail", "conversion_failed"),
    ],
)
def test_failures_keep_existing_good_kfx(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    cause: str,
) -> None:
    monkeypatch.setenv("FAKE_KFX_MODE", mode)
    out = tmp_path / "out"
    good = _existing_good(out)
    with pytest.raises(ConversionError) as info:
        to_kfx(book, out, PROFILE)
    assert not isinstance(info.value, ConverterNotFoundError)
    assert getattr(info.value, "cause", None) == cause
    assert good.read_bytes() == b"GOOD-OLD-KFX"
    _assert_no_leftovers(out)


def test_missing_previewer_is_dependency_error(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KFX_MODE", "previewer")
    out = tmp_path / "out"
    good = _existing_good(out)
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, out, PROFILE)
    assert getattr(info.value, "cause", None) == "kindle_previewer_missing"
    assert good.read_bytes() == b"GOOD-OLD-KFX"


def test_timeout_keeps_existing_kfx(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KFX_MODE", "sleep")
    out = tmp_path / "out"
    good = _existing_good(out)
    with pytest.raises(ConversionError) as info:
        to_kfx(book, out, KfxOptions(profile="kindle-pl-kfx", timeout=1.0))
    assert getattr(info.value, "cause", None) == "timeout"
    assert good.read_bytes() == b"GOOD-OLD-KFX"
    _assert_no_leftovers(out)


def test_cancellation_keeps_existing_kfx(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KFX_MODE", "sleep")
    out = tmp_path / "out"
    good = _existing_good(out)
    seen: list[str] = []
    result = to_kfx_streaming(
        book,
        out,
        PROFILE,
        on_line=lambda text, level: seen.append(text),
        should_cancel=lambda: any("50%" in line for line in seen),
    )
    assert result.cancelled is True
    assert result.success is False
    assert good.read_bytes() == b"GOOD-OLD-KFX"
    assert book.exists()
    _assert_no_leftovers(out)


def test_missing_calibre_debug(book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Tools, "calibre_debug", staticmethod(lambda: Tool("calibre_debug", None)))
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, tmp_path / "out", PROFILE)
    assert getattr(info.value, "cause", None) == "calibre_debug_missing"


@pytest.mark.parametrize("state", ["not-registered", "disabled"])
def test_inactive_plugin(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
) -> None:
    """Stan wtyczki pochodzi z instalacji Calibre wskazanej przez calibre-debug."""
    monkeypatch.setenv("FAKE_KFX_PLUGIN", state)
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, tmp_path / "out", PROFILE)
    expected = "kfx_output_disabled" if state == "disabled" else "kfx_output_missing"
    assert getattr(info.value, "cause", None) == expected
    assert not fake.argv_file.exists()  # konwersji nie uruchomiono


def test_unknown_plugin_state_warns_and_export_decides(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "crash")
    result = to_kfx(book, tmp_path / "out", PROFILE)
    assert result.success is True
    assert [w.code for w in result.warnings] == ["plugin_state_unknown"]


def test_source_not_found(fake: FakeKfxEnv, tmp_path: Path) -> None:
    with pytest.raises(ConversionError) as info:
        to_kfx(tmp_path / "missing.epub", tmp_path / "out", PROFILE)
    assert getattr(info.value, "cause", None) == "source_not_found"


def test_profile_rejects_kindle_previewer_engine() -> None:
    with pytest.raises(ValueError, match="kindle-pl-kfx"):
        KfxOptions(profile="kindle-pl-kfx", engine="kindle-previewer")
    with pytest.raises(ValueError, match="profile"):
        KfxOptions(profile="bogus")  # type: ignore[arg-type]


def test_profile_never_falls_back_to_previewer(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brak wtyczki nie przełącza na bezpośredni Kindle Previewer (w odróżnieniu od auto)."""
    monkeypatch.setattr(
        Tools,
        "kindle_previewer",
        staticmethod(lambda: Tool("kindle_previewer", Path("/kp3"), "", True)),
    )
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "not-registered")
    with pytest.raises(ConverterNotFoundError):
        to_kfx(book, tmp_path / "out", KfxOptions(profile="kindle-pl-kfx", engine="auto"))


def test_disabled_hyphenation_skips_workaround(
    fake: FakeKfxEnv, book: Path, tmp_path: Path
) -> None:
    result = to_kfx(book, tmp_path / "out", KfxOptions(profile="kindle-pl-kfx", hyphenate=False))
    assert result.success
    chapter = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert SOFT_HYPHEN not in chapter
    assert 'lang="en"' not in chapter
    assert HYPHENS_STYLE_ID not in chapter


def test_non_polish_book_warns_and_skips(fake: FakeKfxEnv, tmp_path: Path) -> None:
    source = build_epub(tmp_path / "en.epub", {"text/ch1.xhtml": xhtml(BODY)}, language="en")
    result = to_kfx(source, tmp_path / "out", PROFILE)
    assert result.success
    assert [w.code for w in result.warnings] == ["not_polish_book"]
    assert 'lang="en"' not in read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")


def test_reprocess_previously_hyphenated_book(fake: FakeKfxEnv, tmp_path: Path) -> None:
    """EPUB po wcześniejszym ``epubforge hyphenate`` (SHY + CSS auto) — ponowne przetworzenie."""
    source = build_epub(
        tmp_path / "b.epub",
        {
            "text/ch1.xhtml": xhtml(BODY, head='<link rel="stylesheet" href="../s.css"/>'),
            "s.css": "p { margin: 0 }\n",
        },
    )
    with Epub(source) as epub:
        hyphenate(epub, HyphenationOptions(method="soft-hyphen"))
        hyphenate(epub, HyphenationOptions(method="css"))
        epub.save()
    before = read_member(source, "OEBPS/text/ch1.xhtml")
    assert "hyphens: auto" in read_member(source, "OEBPS/s.css")

    out = tmp_path / "out"
    to_kfx(source, out, PROFILE)
    first = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert "hyphens: auto" not in read_member(fake.keep_file, "OEBPS/s.css")
    # Istniejące SHY zachowane (słowo nie jest dzielone ponownie).
    match = re.search(f"Kon[\\w{SOFT_HYPHEN}]+", before)
    assert match is not None and SOFT_HYPHEN in match.group(0)
    assert match.group(0) in first

    # Drugi eksport do tego samego katalogu podmienia wynik atomowo.
    (out / "b.kfx").write_bytes(b"STALE")
    to_kfx(source, out, PROFILE)
    assert (out / "b.kfx").read_bytes() == b"KFX-CONTENT"
    _assert_no_leftovers(out)


def test_prepare_is_idempotent(tmp_path: Path) -> None:
    source = build_epub(
        tmp_path / "b.epub",
        {
            "text/ch1.xhtml": xhtml(
                BODY + '<div lang="de"><p>Schifffahrt</p><p lang="pl-PL">niezwykłość</p></div>'
            )
        },
    )
    options = PrepareOptions(clean_invisible=True, repair_spaces=True)
    first = tmp_path / "p1.epub"
    second = tmp_path / "p2.epub"
    prepare_kindle_pl_epub(source, first, options)
    prepare_kindle_pl_epub(first, second, options)
    with zipfile.ZipFile(first) as a, zipfile.ZipFile(second) as b:
        assert sorted(a.namelist()) == sorted(b.namelist())
        for name in a.namelist():
            assert a.read(name) == b.read(name), name


def test_prepare_options_cleanup_and_spaces(tmp_path: Path) -> None:
    source = build_epub(
        tmp_path / "b.epub",
        {
            "text/ch 1.xhtml": xhtml('<p>a​​​b</p><img src="../img/a%20b.png"/>'),
            "img/a b.png": b"\x89PNG",
        },
        manifest=[
            ("c1", "text/ch%201.xhtml", "application/xhtml+xml"),
            ("i1", "img/a%20b.png", "image/png"),
        ],
    )
    target = tmp_path / "prepared.epub"
    report = prepare_kindle_pl_epub(
        source, target, PrepareOptions(hyphenate=False, clean_invisible=True, repair_spaces=True)
    )
    assert report.invisible_runs_removed == 1
    assert report.renamed == {
        "OEBPS/text/ch 1.xhtml": "OEBPS/text/ch_1.xhtml",
        "OEBPS/img/a b.png": "OEBPS/img/a_b.png",
    }
    chapter = read_member(target, "OEBPS/text/ch_1.xhtml")
    assert "<p>ab</p>" in chapter and 'src="../img/a_b.png"' in chapter
    # Bez opcji: nic z tego się nie dzieje.
    plain = tmp_path / "plain.epub"
    report2 = prepare_kindle_pl_epub(source, plain, PrepareOptions(hyphenate=False))
    assert report2.renamed == {} and report2.invisible_runs_removed == 0


def test_standard_profile_unchanged(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Domyślny profil nie dotyka nowego potoku (zachowane dotychczasowe wywołania)."""
    import importlib

    to_kfx_module = importlib.import_module("epubforge.converters.to_kfx")

    def boom(*args: object, **kwargs: object) -> ConversionResult:
        raise AssertionError("profil standard nie może wołać potoku kindle-pl-kfx")

    monkeypatch.setattr(to_kfx_module, "run_kindle_pl_kfx", boom)
    monkeypatch.setattr(kfx_profile, "run_kindle_pl_kfx", boom)
    monkeypatch.setattr(Tools, "calibre_kfx_plugin", staticmethod(lambda: True))
    monkeypatch.setattr(
        Tools,
        "calibre_ebook_convert",
        staticmethod(lambda: Tool("calibre_ebook_convert", Path("/bin/ebook-convert"), "", True)),
    )
    seen: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> object:
        from epubforge.core.process import ProcessResult

        seen.append(command)
        return ProcessResult(returncode=0, output="ok")

    monkeypatch.setattr(to_kfx_module, "run_process", fake_run)
    assert KfxOptions().profile == "standard"
    result = to_kfx(
        tmp_path / "b.epub", tmp_path, KfxOptions(engine="calibre", fix_epub_first=False)
    )
    assert result.engine == "calibre"
    assert seen[0][0] == str(Path("/bin/ebook-convert"))
