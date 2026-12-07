"""Testy CLI ``epubforge kfx`` (w tym prawdziwy subprocess + JSON).

Kontrakt ``--json``: na stdout ląduje DOKŁADNIE jeden obiekt JSON (także przy
obsłużonych błędach i niepoprawnych wartościach opcji), logi idą na stderr. Kody
wyjścia: 0 sukces, 1 błąd konwersji lub wejścia, 2 brak wspólnej zależności albo
błędne argumenty, 130 anulowanie (Ctrl+C).
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from epubforge.cli import kfx as cli_kfx
from epubforge.cli.main import main
from epubforge.converters import ConversionResult, KfxDependencyError, KfxOptions
from tests._kindle_pl import FakeKfxEnv, build_epub, install_fake_kfx_env, posix_only, xhtml

BODY = "<p>Konstantynopolitańczykowianeczka</p>"
SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")


def _cli(
    fake: FakeKfxEnv, mode: str, *args: str, plugin: str = "active"
) -> subprocess.CompletedProcess[str]:
    env = fake.env(mode, plugin)
    env["PYTHONPATH"] = SRC_DIR
    return subprocess.run(
        [sys.executable, "-m", "epubforge", "kfx", *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def _single_json(stdout: str) -> dict[str, Any]:
    """stdout musi zawierać dokładnie jeden dokument JSON i nic więcej."""
    payload = json.loads(stdout)
    assert isinstance(payload, dict)
    assert stdout.strip().count("\n") == 0
    return payload


@pytest.fixture
def book(tmp_path: Path) -> Path:
    return build_epub(tmp_path / "in dir" / "Żółw.epub", {"text/ch1.xhtml": xhtml(BODY)})


@posix_only
def test_subprocess_json_success(tmp_path: Path, book: Path) -> None:
    fake = install_fake_kfx_env(tmp_path)
    out = tmp_path / "out dir"
    proc = _cli(
        fake, "ok", str(book), "--profile", "kindle-pl-kfx", "--output-dir", str(out), "--json"
    )
    assert proc.returncode == 0, proc.stderr
    payload = _single_json(proc.stdout)
    target = out / "Żółw.kfx"
    assert payload["success"] is True
    assert payload["status"] == "succeeded"
    assert payload["exit_code"] == 0
    assert payload["profile"] == "kindle-pl-kfx"
    assert payload["engine"] == "calibre-debug"
    assert payload["output_path"] == str(target.resolve())
    assert payload["source"] == str(book.resolve())
    assert payload["warnings"] == []
    assert payload["error"] is None
    assert target.read_bytes() == b"KFX-CONTENT"
    assert "Software versions" in proc.stderr  # log na stderr, nie w JSON
    argv = json.loads(fake.argv_file.read_text(encoding="utf-8"))
    assert argv[:3] == ["-r", "KFX Output", "--"]


@posix_only
@pytest.mark.parametrize(
    ("mode", "code", "cause"),
    [
        ("noout", 1, "no_output"),
        ("error-with-output", 1, "conversion_error_reported"),
        ("fail", 1, "conversion_failed"),
        ("previewer", 2, "kindle_previewer_missing"),
        ("wine-registry", 2, "wine_setup_missing"),
    ],
)
def test_subprocess_json_failures_keep_existing_kfx(
    tmp_path: Path, book: Path, mode: str, code: int, cause: str
) -> None:
    fake = install_fake_kfx_env(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    existing = out / "Żółw.kfx"
    existing.write_bytes(b"GOOD")
    proc = _cli(
        fake, mode, str(book), "--profile", "kindle-pl-kfx", "--output-dir", str(out), "--json"
    )
    assert proc.returncode == code
    payload = _single_json(proc.stdout)
    assert payload["success"] is False
    assert payload["status"] == "failed"
    assert payload["exit_code"] == code
    assert payload["output_path"] is None
    assert payload["error"]["cause"] == cause
    assert payload["error"]["message"]
    assert existing.read_bytes() == b"GOOD"


@posix_only
@pytest.mark.parametrize(
    ("plugin", "cause"),
    [("disabled", "kfx_output_disabled"), ("missing", "kfx_output_missing")],
)
@pytest.mark.parametrize("profile", ["standard", "kindle-pl-kfx"])
def test_subprocess_json_inactive_plugin(
    tmp_path: Path, book: Path, plugin: str, cause: str, profile: str
) -> None:
    fake = install_fake_kfx_env(tmp_path)
    proc = _cli(fake, "ok", str(book), "--profile", profile, "--json", plugin=plugin)
    assert proc.returncode == 2
    error = _single_json(proc.stdout)["error"]
    assert error["cause"] == cause
    assert "calibre-customize" in error["message"]  # wskazówka naprawcza
    assert not fake.argv_file.exists()


@posix_only
def test_subprocess_json_missing_source(tmp_path: Path) -> None:
    fake = install_fake_kfx_env(tmp_path)
    proc = _cli(fake, "ok", str(tmp_path / "nope.epub"), "--profile", "kindle-pl-kfx", "--json")
    assert proc.returncode == 1
    payload = _single_json(proc.stdout)
    assert payload["error"]["cause"] == "source_not_found"


@posix_only
def test_subprocess_sigint_cancels_and_keeps_existing(tmp_path: Path, book: Path) -> None:
    fake = install_fake_kfx_env(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    existing = out / "Żółw.kfx"
    existing.write_bytes(b"GOOD")
    env = fake.env("sleep")
    env["PYTHONPATH"] = SRC_DIR
    proc = subprocess.Popen(
        [sys.executable, "-m", "epubforge", "kfx", str(book), "--profile", "kindle-pl-kfx",
         "--output-dir", str(out), "--json"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )  # fmt: skip
    assert proc.stderr is not None
    deadline = time.monotonic() + 60
    for line in proc.stderr:
        if "50%" in line or time.monotonic() > deadline:
            break
    proc.send_signal(signal.SIGINT)
    stdout, _stderr = proc.communicate(timeout=60)
    assert proc.returncode == 130
    payload = _single_json(stdout)
    assert payload["status"] == "cancelled"
    assert payload["success"] is False
    assert payload["error"]["cause"] == "cancelled"
    assert existing.read_bytes() == b"GOOD"
    assert not [p for p in out.iterdir() if p.name.startswith(".epubforge")]


def test_json_standard_profile_dependency_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--json`` działa też dla profilu standard; brak zależności = kod 2."""

    def fake_streaming(source: Path, target_dir: Path, options: KfxOptions, **kwargs: Any) -> Any:
        raise KfxDependencyError("Brak calibre-debug.", cause="calibre_debug_missing")

    monkeypatch.setattr(cli_kfx, "to_kfx_streaming", fake_streaming)
    source = tmp_path / "book.epub"
    source.write_bytes(b"x")
    assert main(["kfx", str(source), "--json"]) == 2
    captured = capsys.readouterr()
    payload = _single_json(captured.out)
    assert payload["profile"] == "standard"
    assert payload["error"] == {"cause": "calibre_debug_missing", "message": "Brak calibre-debug."}


def test_text_mode_profile_passes_options_and_output_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def fake_streaming(
        source: Path, target_dir: Path, options: KfxOptions, **kwargs: Any
    ) -> ConversionResult:
        seen.update(source=source, target_dir=target_dir, options=options)
        kwargs["on_line"]("log line", "info")
        return ConversionResult(True, target_dir / "book.kfx", "", "calibre-debug")

    monkeypatch.setattr(cli_kfx, "to_kfx_streaming", fake_streaming)
    source = tmp_path / "book.epub"
    out = tmp_path / "out"
    code = main(
        ["kfx", str(source), "--profile", "kindle-pl-kfx", "--output-dir", str(out),
         "--no-hyphenate", "--clean-invisible", "--repair-spaces", "--timeout", "90"]
    )  # fmt: skip
    assert code == 0
    options = seen["options"]
    assert seen["target_dir"] == out
    assert options == KfxOptions(
        engine="auto",
        profile="kindle-pl-kfx",
        hyphenate=False,
        clean_invisible=True,
        repair_spaces=True,
        timeout=90.0,
    )
    captured = capsys.readouterr()
    assert "log line" in captured.err
    assert "log line" not in captured.out
    assert str(out / "book.kfx") in captured.out


@pytest.mark.parametrize("value", ["abc", "0", "-5", "nan"])
def test_json_invalid_timeout_is_single_json_object(
    value: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["kfx", str(tmp_path / "b.epub"), "--timeout", value, "--json"])
    captured = capsys.readouterr()
    assert code == 2
    payload = _single_json(captured.out)
    assert payload["exit_code"] == 2
    assert payload["error"]["cause"] == "invalid_arguments"
    assert "--timeout" in payload["error"]["message"]
    assert captured.err == ""


def test_text_invalid_timeout_reports_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kfx", str(tmp_path / "b.epub"), "--timeout", "0"]) == 2
    captured = capsys.readouterr()
    assert "--timeout" in captured.err
    assert captured.out == ""


def test_kindle_previewer_engine_is_alias_for_kfx_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def fake_streaming(source: Path, target_dir: Path, options: KfxOptions, **kwargs: Any) -> Any:
        seen["options"] = options
        return ConversionResult(True, target_dir / "book.kfx", "", "calibre-debug")

    monkeypatch.setattr(cli_kfx, "to_kfx_streaming", fake_streaming)
    args = ["kfx", str(tmp_path / "book.epub"), "--profile", "kindle-pl-kfx"]
    assert main([*args, "--engine", "kindle-previewer", "--json"]) == 0
    assert seen["options"].engine == "kindle-previewer"
    assert _single_json(capsys.readouterr().out)["engine"] == "calibre-debug"
