"""Optymalizacja wsadu KFX: zależności ``calibre-debug`` sprawdzane RAZ na wsad.

Wsad (CLI ``run`` z ``--jobs`` 1/N, także ``spawn``) rozwiązuje kontekst konwertera
(:class:`KfxConverterContext`) raz i przekazuje go do każdej książki: 1x ``--version``,
1x sonda rejestru ``-c`` i Nx eksport ``-r``. Pojedynczy ``kfx`` i każdy osobno
uruchomiony wsad sondują od nowa (bez globalnego cache).
"""

from __future__ import annotations

import dataclasses
import functools
import json
import multiprocessing
import pickle
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from epubforge.cli.main import main
from epubforge.converters.kfx_profile import KfxConverterContext, resolve_kfx_context
from tests._kfx_counting import install_counting_kfx_env
from tests._kindle_pl import build_epub, posix_only, xhtml

pytestmark = posix_only


def _books(tmp_path: Path, count: int = 3) -> list[Path]:
    return [
        build_epub(tmp_path / "in" / f"b{i}.epub", {"text/ch1.xhtml": xhtml("<p>książka</p>")})
        for i in range(count)
    ]


def _once_per_batch(exports: int) -> dict[str, int]:
    return {"--version": 1, "-c": 1, "-r": exports}


@pytest.mark.parametrize("jobs", ["1", "2"])
def test_cli_run_probes_dependencies_once_per_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], jobs: str
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    out = tmp_path / "out"
    books = _books(tmp_path)
    code = main(["run", "kindle-pl-kfx", *map(str, books), "--out-dir", str(out), "--jobs", jobs])
    capsys.readouterr()
    assert code == 0
    assert env.counts() == _once_per_batch(3)
    assert sorted(p.name for p in out.glob("*.kfx")) == ["b0.kfx", "b1.kfx", "b2.kfx"]
    exports = [argv for argv in env.calls() if argv[0] == "-r"]
    assert all(argv[:3] == ["-r", "KFX Output", "--"] for argv in exports)
    # Previewer pod Wine nazywa swój katalog roboczy od NAZWY EPUB-a, nie ścieżki.
    assert len({Path(argv[3]).name for argv in exports}) == 3


def test_cli_run_spawn_workers_reuse_batch_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    spawn = functools.partial(ProcessPoolExecutor, mp_context=multiprocessing.get_context("spawn"))
    monkeypatch.setattr("epubforge.cli._batch.ProcessPoolExecutor", spawn)
    out = tmp_path / "out"
    books = _books(tmp_path)
    code = main(["run", "kindle-pl-kfx", *map(str, books), "--out-dir", str(out), "--jobs", "3"])
    capsys.readouterr()
    assert code == 0
    assert env.counts() == _once_per_batch(3)
    assert len(list(out.glob("*.kfx"))) == 3


def test_cli_run_bad_epub_then_good_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    bad = tmp_path / "in" / "bad.epub"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not a zip")
    good = _books(tmp_path, 2)
    out = tmp_path / "out"
    code = main(["run", "kindle-pl-kfx", str(bad), *map(str, good), "--out-dir", str(out)])
    captured = capsys.readouterr()
    assert code == 1
    assert "invalid_epub" in captured.out
    assert env.counts() == _once_per_batch(2)
    assert sorted(p.name for p in out.glob("*.kfx")) == ["b0.kfx", "b1.kfx"]


def test_separate_cli_batches_probe_afresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    books = _books(tmp_path)
    for _round in range(2):
        args = ["run", "kindle-pl-kfx", *map(str, books), "--out-dir", str(tmp_path / "out")]
        assert main([*args, "--force"]) == 0
    capsys.readouterr()
    assert env.counts() == {"--version": 2, "-c": 2, "-r": 6}


def test_standalone_kfx_probes_afresh_each_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    book = _books(tmp_path, 1)[0]
    for expected in (1, 2):
        assert main(["kfx", str(book), "--profile", "kindle-pl-kfx", "--json"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["success"] is True and report["engine"] == "calibre-debug"
        assert env.counts() == {"--version": expected, "-c": expected, "-r": expected}


def test_context_is_immutable_and_serializable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = install_counting_kfx_env(tmp_path, monkeypatch)
    context = resolve_kfx_context()
    assert isinstance(context, KfxConverterContext)
    assert context.calibre_debug.name == "calibre-debug"
    assert context.plugin_version == "2.23.0"
    assert pickle.loads(pickle.dumps(context)) == context
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.calibre_debug = Path("/elsewhere")  # type: ignore[misc]
    assert env.counts() == {"--version": 1, "-c": 1, "-r": 0}
    resolve_kfx_context()
    assert env.counts() == {"--version": 2, "-c": 2, "-r": 0}  # brak cache
