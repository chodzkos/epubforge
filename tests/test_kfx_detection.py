"""Testy uczciwej detekcji środowiska KFX (``calibre-debug``, wtyczka KFX Output, Previewer).

Stan wtyczki pochodzi WYŁĄCZNIE z rejestru wtyczek instalacji Calibre wskazanej przez
``calibre-debug``: argv ``[ścieżka, "-c", PROBE_CODE]`` + linia-sentinel. Nie czytamy
plików konfiguracji Calibre, nie wnioskujemy z ZIP-a ani z ``--help``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from epubforge.core import detection, kfx_detection
from epubforge.core.config import save_config
from epubforge.core.detection import Tool, Tools
from epubforge.core.kfx_detection import (
    PROBE_CODE,
    PROBE_SENTINEL,
    probe_kfx_environment,
    query_kfx_plugin,
    select_calibre_debug,
)
from epubforge.core.process import ProcessResult
from tests._kindle_pl import install_fake_kfx_env, posix_only


def _debug(path: Path) -> Tool:
    return Tool("calibre_debug", path, "calibre-debug 9.20", True)


def test_probe_code_is_constant_single_line_registry_query() -> None:
    assert "\n" not in PROBE_CODE
    assert PROBE_CODE.startswith("from calibre.customize.ui import find_plugin, is_disabled; ")
    assert "find_plugin('KFX Output')" in PROBE_CODE
    assert "'missing' if p is None" in PROBE_CODE
    assert "'disabled' if is_disabled(p)" in PROBE_CODE
    assert PROBE_SENTINEL in PROBE_CODE
    # Żadnego czytania konfiguracji Calibre ani plików wtyczek.
    for forbidden in ("customize.py.json", ".zip", "open(", "--help"):
        assert forbidden not in PROBE_CODE


@posix_only
@pytest.mark.parametrize("state", ["active", "disabled", "missing"])
def test_query_reports_registry_state_with_exact_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", state)
    status = query_kfx_plugin(_debug(fake.calibre_debug))
    assert status.state == state
    assert status.active is (state == "active")
    assert status.version == ("" if state == "missing" else "2.23.0")
    assert json.loads(fake.probe_argv_file.read_text("utf-8")) == [
        str(fake.calibre_debug),
        "-c",
        PROBE_CODE,
    ]
    assert bool(status.hint) is (state != "active")


@posix_only
def test_disabled_plugin_is_reported_even_though_help_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regresja: ``-r "KFX Output" -- --help`` działa też przy wyłączonej wtyczce."""
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "disabled")
    help_run = subprocess.run(
        [str(fake.calibre_debug), "-r", "KFX Output", "--", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert help_run.returncode == 0 and "infile" in help_run.stdout
    status = query_kfx_plugin(_debug(fake.calibre_debug))
    assert status.state == "disabled"
    assert "--enable-plugin" in status.hint


@posix_only
@pytest.mark.parametrize("failure", ["crash", "garbage"])
def test_invalid_probe_is_reported_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", failure)
    status = query_kfx_plugin(_debug(fake.calibre_debug))
    assert status.state == "probe-failed"
    assert status.active is False
    assert status.hint


@posix_only
def test_probe_timeout_is_reported_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_KFX_PLUGIN", "hang")
    status = query_kfx_plugin(_debug(fake.calibre_debug), timeout=0.5)
    assert status.state == "probe-timeout"
    assert "0.5" in status.detail


def test_probe_uses_short_timeout_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(command: list[str], on_line: Any, **kwargs: Any) -> ProcessResult:
        seen["command"] = command
        seen["timeout"] = kwargs["limits"].timeout
        on_line(f"{PROBE_SENTINEL}active;2.23.0", "info")
        return ProcessResult(0, output="")

    monkeypatch.setattr(kfx_detection, "run_process_streaming", fake_run)
    assert query_kfx_plugin(_debug(Path("/x"))).state == "active"
    assert seen["command"] == [str(Path("/x")), "-c", PROBE_CODE]
    assert 0 < seen["timeout"] <= 60


def test_sentinel_is_required_on_its_own_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(command: list[str], on_line: Any, **kwargs: Any) -> ProcessResult:
        on_line(f"echo {PROBE_SENTINEL}active;1", "info")  # nie od początku linii
        return ProcessResult(0, output="")

    monkeypatch.setattr(kfx_detection, "run_process_streaming", fake_run)
    assert query_kfx_plugin(_debug(Path("/x"))).state == "probe-failed"


def test_sentinel_with_nonzero_exit_is_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(command: list[str], on_line: Any, **kwargs: Any) -> ProcessResult:
        on_line(f"{PROBE_SENTINEL}active;1", "info")
        return ProcessResult(1, output="")

    monkeypatch.setattr(kfx_detection, "run_process_streaming", fake_run)
    status = query_kfx_plugin(_debug(Path("/x")))
    assert status.state == "probe-failed"
    assert "exit code 1" in status.detail


def test_probe_start_error_is_invalid_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> ProcessResult:
        raise OSError("exec format error")

    monkeypatch.setattr(kfx_detection, "run_process_streaming", boom)
    status = query_kfx_plugin(_debug(Path("/x")))
    assert status.state == "probe-failed"
    assert "exec format error" in status.detail


def test_query_without_calibre_debug() -> None:
    status = query_kfx_plugin(Tool("calibre_debug", None))
    assert status.state == "no-calibre-debug"
    assert status.hint


def test_select_calibre_debug_honours_config_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Eksport i ``doctor`` wybierają TĘ SAMĄ instalację — także przy override w configu."""
    wrapper = tmp_path / "my-calibre-debug"
    wrapper.write_text("#!/bin/sh\necho 'calibre-debug (calibre 9.20)'\n", encoding="utf-8")
    wrapper.chmod(0o755)
    config = tmp_path / "config.json"
    save_config(config, {"overrides": {"calibre_debug": str(wrapper)}})
    monkeypatch.setattr(detection.Tools, "calibre_debug", staticmethod(lambda: pytest.fail()))
    tool = select_calibre_debug(config)
    assert tool.path == wrapper
    assert tool.available is True


def test_select_calibre_debug_without_override_uses_live_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = Tool("calibre_debug", Path("/opt/calibre/calibre-debug"), "x", True)
    monkeypatch.setattr(detection.Tools, "calibre_debug", staticmethod(lambda: live))
    assert select_calibre_debug(tmp_path / "missing.json") == live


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


def test_zip_based_plugin_guess_is_gone() -> None:
    """Obecność ZIP-a w katalogu wtyczek niczego nie dowodzi — nie ma takiej detekcji."""
    assert not hasattr(Tools, "calibre_kfx_plugin")
    assert not hasattr(detection, "_calibre_plugins_dir")


@posix_only
def test_environment_never_claims_full_readiness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    monkeypatch.setenv("KP4_PATH", "/opt/kp")
    monkeypatch.delenv("WINEPREFIX", raising=False)
    debug = _debug(fake.calibre_debug)
    hint = Tool("kindle_previewer", None, "", False)
    env = probe_kfx_environment(calibre_debug=debug, previewer_hint=hint)
    data = env.to_dict()
    assert data["calibre_debug"] == {
        "available": True,
        "path": str(fake.calibre_debug),
        "version": "calibre-debug 9.20",
    }
    assert data["kfx_output"]["state"] == "active"
    assert data["kfx_output"]["active"] is True
    # Previewer: KFX Output szuka go sam (też pod Wine) — status znany dopiero przy eksporcie.
    assert data["kindle_previewer"]["status"] == "unknown"
    assert data["kindle_previewer"]["hint_path"] is None
    assert data["kindle_previewer"]["environment"] == {"KP4_PATH": "/opt/kp", "WINEPREFIX": None}
    assert data["prerequisites_met"] is True
    assert data["export_ready"] == "unknown"
    assert "ready" not in data
    json.dumps(data)  # serializowalne


def test_environment_blocked_without_calibre_debug() -> None:
    env = probe_kfx_environment(
        calibre_debug=Tool("calibre_debug", None),
        previewer_hint=Tool("kindle_previewer", Path("/kp3"), "", True),
    )
    data = env.to_dict()
    assert data["prerequisites_met"] is False
    assert data["export_ready"] is False
    assert data["kfx_output"]["state"] == "no-calibre-debug"
    assert data["kindle_previewer"]["status"] == "unknown"
    assert data["kindle_previewer"]["hint_path"] == str(Path("/kp3"))


def test_calibre_debug_stays_available_when_version_probe_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wolny start Calibre (Wine) przekracza 5 s sondy ``--version`` — to NIE brak narzędzia."""
    monkeypatch.setattr(
        detection,
        "find_tool",
        lambda name, extra: (
            "/opt/calibre/calibre-debug" if name.startswith("calibre-debug") else None
        ),
    )
    monkeypatch.setattr(
        detection, "probe_tool", lambda name, **kwargs: {"available": False, "version": ""}
    )
    tool = Tools.calibre_debug()
    assert tool == Tool("calibre_debug", Path("/opt/calibre/calibre-debug"), "", True)
    # Sonda rejestru wtyczki dostaje więc ścieżkę zamiast stanu ``no-calibre-debug``.
    assert tool.available and tool.path is not None


def test_calibre_debug_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(detection, "find_tool", lambda name, extra: None)
    monkeypatch.setattr(detection, "probe_tool", lambda name, **kwargs: pytest.fail())
    assert Tools.calibre_debug() == Tool("calibre_debug", None, "", False)
