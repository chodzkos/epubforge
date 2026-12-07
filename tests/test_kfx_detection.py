"""Testy uczciwej detekcji środowiska KFX (``calibre-debug``, wtyczka KFX Output, Previewer).

Stan wtyczki pochodzi z instalacji Calibre wskazanej przez ``calibre-debug``
(``calibre-debug -c`` + ``find_plugin``/``is_disabled``) — nie z plików konfiguracji.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from epubforge.core import detection, kfx_detection
from epubforge.core.detection import Tool, Tools
from epubforge.core.kfx_detection import (
    QUERY_CODE,
    probe_kfx_environment,
    query_kfx_plugin,
)
from epubforge.core.process import ProcessResult
from tests._kindle_pl import install_fake_kfx_env, posix_only


def _debug(path: Path) -> Tool:
    return Tool("calibre_debug", path, "calibre-debug 7.99", True)


def test_query_code_is_single_line_and_uses_calibre_registry() -> None:
    assert "\n" not in QUERY_CODE
    assert "find_plugin('KFX Output')" in QUERY_CODE
    assert "is_disabled" in QUERY_CODE


@posix_only
@pytest.mark.parametrize("state", ["active", "disabled", "not-registered"])
def test_query_reports_state_from_calibre(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", state)
    status = query_kfx_plugin(_debug(fake.calibre_debug))
    assert status.state == state
    assert status.active is (state == "active")
    if state == "not-registered":
        assert status.path is None
    else:
        assert status.path == Path("/cfg/plugins/KFX Output.zip")
        assert status.version == "2.17.1"


@posix_only
def test_query_failure_is_honest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "crash")
    status = query_kfx_plugin(_debug(fake.calibre_debug))
    assert status.state == "query-failed"
    assert status.active is False
    assert status.known_inactive is False
    assert "ImportError" in status.detail


def test_query_without_calibre_debug() -> None:
    status = query_kfx_plugin(Tool("calibre_debug", None))
    assert status.state == "no-calibre-debug"
    assert status.known_inactive is True


def test_query_start_error_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> ProcessResult:
        raise OSError("exec format error")

    monkeypatch.setattr(kfx_detection, "run_process", boom)
    assert query_kfx_plugin(_debug(Path("/x"))).state == "query-failed"
    monkeypatch.setattr(
        kfx_detection, "run_process", lambda *a, **k: ProcessResult(-9, timed_out=True)
    )
    status = query_kfx_plugin(_debug(Path("/x")))
    assert status.state == "query-failed"
    assert "timed out" in status.detail


def test_query_ignores_garbage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        kfx_detection,
        "run_process",
        lambda *a, **k: ProcessResult(0, output='EPUBFORGE-KFX-PLUGIN {"state": "maybe"}\n'),
    )
    assert query_kfx_plugin(_debug(Path("/x"))).state == "query-failed"


def test_calibre_debug_uses_find_tool_and_probe_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Detekcja ``calibre-debug`` idzie przez find_tool/probe_tool (pakiet chodzkos-detection)."""
    calls: dict[str, Any] = {"find": [], "probe": []}

    def fake_find(name: str, extra: list[Path]) -> str | None:
        calls["find"].append(name)
        return "/opt/calibre/calibre-debug" if name.startswith("calibre-debug") else None

    def fake_probe(name: str, **kwargs: Any) -> dict[str, Any]:
        calls["probe"].append((name, kwargs))
        return {"available": True, "version": "calibre-debug (calibre 7.20)"}

    monkeypatch.setattr(detection, "find_tool", fake_find)
    monkeypatch.setattr(detection, "probe_tool", fake_probe)
    tool = Tools.calibre_debug()
    assert tool == Tool(
        "calibre_debug", Path("/opt/calibre/calibre-debug"), "calibre-debug (calibre 7.20)", True
    )
    assert any(name.startswith("calibre-debug") for name in calls["find"])
    name, kwargs = calls["probe"][0]
    assert name == "calibre_debug"
    assert kwargs["version_args"] == ["--version"]
    assert kwargs["executable"] == str(Path("/opt/calibre/calibre-debug"))


def test_detect_all_includes_calibre_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detection, "_make_tool", lambda name, *a, **k: Tool(name, None))
    monkeypatch.setattr(detection, "_detect_java", lambda override=None: Tool("java", None))
    monkeypatch.setattr(
        detection, "_detect_epubcheck", lambda override=None: Tool("epubcheck", None)
    )
    assert "calibre_debug" in Tools.detect_all()


@posix_only
def test_environment_reports_previewer_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    debug = _debug(fake.calibre_debug)
    hint = Tool("kindle_previewer", None, "", False)
    env = probe_kfx_environment(calibre_debug=debug, previewer_hint=hint)
    assert env.ready is True
    data = env.to_dict()
    assert data["calibre_debug"] == {
        "available": True,
        "path": str(fake.calibre_debug),
        "version": "calibre-debug 7.99",
    }
    assert data["kfx_output"]["state"] == "active"
    assert data["kfx_output"]["active"] is True
    # Previewer: KFX Output szuka go sam (też pod Wine) — status znany dopiero przy eksporcie.
    assert data["kindle_previewer"]["status"] == "unknown"
    assert data["kindle_previewer"]["hint_path"] is None
    assert data["ready"] is True
    json.dumps(data)  # serializowalne


def test_environment_not_ready_without_calibre_debug() -> None:
    env = probe_kfx_environment(
        calibre_debug=Tool("calibre_debug", None),
        previewer_hint=Tool("kindle_previewer", Path("/kp3"), "", True),
    )
    assert env.ready is False
    data = env.to_dict()
    assert data["ready"] is False
    assert data["kfx_output"]["state"] == "no-calibre-debug"
    assert data["kindle_previewer"] == {
        "status": "unknown",
        "hint_path": str(Path("/kp3")),
        "note": "verified only during export (KFX Output locates Kindle Previewer itself)",
    }
