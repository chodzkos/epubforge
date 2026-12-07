"""Testy potoku KFX: przygotowanie EPUB-a + ``calibre-debug -r "KFX Output"``.

Prawdziwy subprocess: atrapa ``calibre-debug`` (skrypt Pythona w ``PATH``) — bez Calibre,
wtyczki ani Kindle Previewer. Sprawdzamy dokładny argv, atomową podmianę wyniku,
zachowanie istniejącego dobrego KFX przy błędach, timeout i anulowanie oraz przyczyny
zależności rozpoznawane z dosłownych komunikatów wtyczki KFX Output 2.23.0.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from epubforge.converters import KfxOptions, kfx_profile, to_kfx, to_kfx_streaming
from epubforge.converters.kfx_prepare import PrepareOptions, prepare_kfx_epub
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

    # Przygotowany EPUB: obejście językowe + SHY tylko w polskim tekście, OPF nadal polski.
    chapter = read_member(fake.keep_file, "OEBPS/text/ch1.xhtml")
    assert 'lang="en"' in chapter and 'xml:lang="en"' in chapter
    assert SOFT_HYPHEN in chapter
    assert '<span lang="de">Schifffahrtsgesellschaft</span>' in chapter  # obcy tekst nietknięty
    assert HYPHENS_STYLE_ID in chapter
    assert "<dc:language>pl</dc:language>" in read_member(fake.keep_file, "OEBPS/content.opf")


def test_probe_and_export_use_same_calibre_debug(
    fake: FakeKfxEnv, book: Path, tmp_path: Path
) -> None:
    to_kfx(book, tmp_path / "out", PROFILE)
    probe = json.loads(fake.probe_argv_file.read_text(encoding="utf-8"))
    assert probe[0] == str(fake.calibre_debug)
    assert probe[1] == "-c"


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
    assert any("Software versions" in text for text, _level in lines)
    assert lines[0][1] == "cmd" and "-r KFX Output --" in lines[0][0]
    assert (50, 100) in progress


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


@pytest.mark.parametrize("streaming", [False, True])
def test_error_after_truncated_log_is_still_detected(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    streaming: bool,
) -> None:
    """Przechowywany log jest przycięty, ale ``ERROR:`` jest wykrywany linia po linii."""
    monkeypatch.setenv("FAKE_KFX_MODE", "error-late")
    monkeypatch.setattr(kfx_profile, "EXPORT_LOG_BYTES", 2048)
    out = tmp_path / "out"
    good = _existing_good(out)
    with pytest.raises(ConversionError) as info:
        if streaming:
            to_kfx_streaming(book, out, PROFILE, on_line=lambda text, level: None)
        else:
            to_kfx(book, out, PROFILE)
    assert getattr(info.value, "cause", None) == "conversion_error_reported"
    assert "late problem" in str(info.value)
    assert "late problem" not in getattr(info.value, "log", "")  # dowód przycięcia
    assert good.read_bytes() == b"GOOD-OLD-KFX"


@pytest.mark.parametrize(
    ("mode", "cause"),
    [
        ("previewer", "kindle_previewer_missing"),
        ("wine-registry", "wine_setup_missing"),
        ("wine-missing", "wine_setup_missing"),
    ],
)
def test_plugin_dependency_messages_are_dependency_errors(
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
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, out, PROFILE)
    assert getattr(info.value, "cause", None) == cause
    assert good.read_bytes() == b"GOOD-OLD-KFX"
    _assert_no_leftovers(out)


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


def test_cancel_after_successful_conversion_skips_replace(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ostatnie sprawdzenie anulowania jest tuż przed ``os.replace``."""
    out = tmp_path / "out"
    good = _existing_good(out)
    cancelled = {"now": False}
    real_validate = kfx_profile._validate

    def validate_then_cancel(*args: object) -> None:
        real_validate(*args)  # type: ignore[arg-type]
        cancelled["now"] = True

    monkeypatch.setattr(kfx_profile, "_validate", validate_then_cancel)
    result = to_kfx_streaming(
        book, out, PROFILE, on_line=lambda t, lvl: None, should_cancel=lambda: cancelled["now"]
    )
    assert result.cancelled is True
    assert good.read_bytes() == b"GOOD-OLD-KFX"
    _assert_no_leftovers(out)


def test_missing_calibre_debug(book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "epubforge.core.kfx_detection.default_config_path", lambda: tmp_path / "cfg.json"
    )
    monkeypatch.setattr(Tools, "calibre_debug", staticmethod(lambda: Tool("calibre_debug", None)))
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, tmp_path / "out", PROFILE)
    assert getattr(info.value, "cause", None) == "calibre_debug_missing"


@pytest.mark.parametrize(
    ("state", "cause"),
    [
        ("missing", "kfx_output_missing"),
        ("disabled", "kfx_output_disabled"),
        ("crash", "kfx_output_probe_failed"),
        ("garbage", "kfx_output_probe_failed"),
    ],
)
def test_inactive_or_unknown_plugin_blocks_export(
    fake: FakeKfxEnv,
    book: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    cause: str,
) -> None:
    """Stan pochodzi z rejestru wybranego calibre; bez aktywnej wtyczki nie ma eksportu."""
    monkeypatch.setenv("FAKE_KFX_PLUGIN", state)
    out = tmp_path / "out"
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, out, PROFILE)
    assert getattr(info.value, "cause", None) == cause
    assert not fake.argv_file.exists()  # konwersji nie uruchomiono
    assert not out.exists() or not any(out.iterdir())


def test_probe_timeout_blocks_export(
    fake: FakeKfxEnv, book: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "hang")
    monkeypatch.setattr("epubforge.core.kfx_detection.PROBE_TIMEOUT_S", 0.5)
    with pytest.raises(ConverterNotFoundError) as info:
        to_kfx(book, tmp_path / "out", PROFILE)
    assert getattr(info.value, "cause", None) == "kfx_output_probe_timeout"
    assert not fake.argv_file.exists()


def test_source_not_found(fake: FakeKfxEnv, tmp_path: Path) -> None:
    with pytest.raises(ConversionError) as info:
        to_kfx(tmp_path / "missing.epub", tmp_path / "out", PROFILE)
    assert getattr(info.value, "cause", None) == "source_not_found"


def test_options_validation() -> None:
    # Dawne spellingi silnika są aliasami — także z nowym profilem.
    for engine in ("auto", "calibre", "kindle-previewer"):
        KfxOptions(profile="kindle-pl-kfx", engine=engine)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="profile"):
        KfxOptions(profile="bogus")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="engine"):
        KfxOptions(engine="ebook-convert")  # type: ignore[arg-type]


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
    options = PrepareOptions(kindle_pl=True, clean_invisible=True, repair_spaces=True)
    first = tmp_path / "p1.epub"
    second = tmp_path / "p2.epub"
    prepare_kfx_epub(source, first, options)
    prepare_kfx_epub(first, second, options)
    with zipfile.ZipFile(first) as a, zipfile.ZipFile(second) as b:
        assert sorted(a.namelist()) == sorted(b.namelist())
        for name in a.namelist():
            assert a.read(name) == b.read(name), name


def test_prepare_options_cleanup_and_spaces(tmp_path: Path) -> None:
    source = build_epub(
        tmp_path / "b.epub",
        {
            "text/ch 1.xhtml": xhtml('<p>a​​​b nie­zwykły</p><img src="../img/a%20b.png"/>'),
            "img/a b.png": b"\x89PNG",
        },
        manifest=[
            ("c1", "text/ch%201.xhtml", "application/xhtml+xml"),
            ("i1", "img/a%20b.png", "image/png"),
        ],
    )
    target = tmp_path / "prepared.epub"
    report = prepare_kfx_epub(
        source, target, PrepareOptions(clean_invisible=True, repair_spaces=True)
    )
    assert report.invisible_runs_removed == 1
    assert report.renamed == {
        "OEBPS/text/ch 1.xhtml": "OEBPS/text/ch_1.xhtml",
        "OEBPS/img/a b.png": "OEBPS/img/a_b.png",
    }
    chapter = read_member(target, "OEBPS/text/ch_1.xhtml")
    assert "<p>ab nie­zwykły</p>" in chapter and 'src="../img/a_b.png"' in chapter
    # Bez opcji: nic z tego się nie dzieje.
    plain = tmp_path / "plain.epub"
    report2 = prepare_kfx_epub(source, plain, PrepareOptions())
    assert report2.renamed == {} and report2.invisible_runs_removed == 0
