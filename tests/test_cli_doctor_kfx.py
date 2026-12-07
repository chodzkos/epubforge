"""Testy ``epubforge doctor`` — sekcja KFX (tekst) i ``--json``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rich.console import Console

from epubforge.cli import doctor
from epubforge.cli.main import main
from epubforge.core import Tool
from tests._kindle_pl import FakeKfxEnv, install_fake_kfx_env, posix_only

pytestmark = posix_only


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeKfxEnv:
    env = install_fake_kfx_env(tmp_path, monkeypatch)
    tools = {
        "pandoc": Tool("pandoc", Path("/usr/bin/pandoc"), "3.1.11", True),
        "calibre_debug": Tool("calibre_debug", env.calibre_debug, "calibre-debug 7.99", True),
        "kindle_previewer": Tool("kindle_previewer", None, "", False),
    }
    monkeypatch.setattr(doctor, "detect_with_cache", lambda *a, **k: tools)
    monkeypatch.setattr(doctor, "console", Console(width=200))
    return env


def test_doctor_json_single_object(fake: FakeKfxEnv, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--json"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["schema"] == "epubforge.doctor/1"
    assert payload["tools"]["pandoc"] == {
        "available": True,
        "path": str(Path("/usr/bin/pandoc")),
        "version": "3.1.11",
    }
    kfx = payload["kfx"]
    assert kfx["calibre_debug"]["path"] == str(fake.calibre_debug)
    assert kfx["kfx_output"]["state"] == "active"
    assert kfx["kindle_previewer"]["status"] == "unknown"
    assert kfx["ready"] is True


def test_doctor_json_unregistered_plugin_not_ready(
    fake: FakeKfxEnv, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "not-registered")
    assert main(["doctor", "--json"]) == 0
    kfx = json.loads(capsys.readouterr().out)["kfx"]
    assert kfx["kfx_output"]["state"] == "not-registered"
    assert kfx["kfx_output"]["active"] is False
    assert kfx["ready"] is False


def test_doctor_text_has_kfx_section(
    fake: FakeKfxEnv, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "disabled")
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "kindle-pl-kfx" in out
    assert "calibre-debug" in out
    assert "KFX Output" in out
    assert "disabled" in out
    assert "Kindle Previewer" in out
    assert "nieznany" in out  # uczciwie: do czasu eksportu
