"""Opcjonalna regresja na prawdziwym calibre z wtyczką (bez Kindle Previewera).

Ustaw EPUBFORGE_TEST_CALIBRE_BIN na katalog binariów, a EPUBFORGE_TEST_KFX_ZIP
na dystrybucję KFX Output. Nie czytamy i nie zmieniamy konfiguracji użytkownika.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform == "win32", reason="wrapper testowy wymaga shebang POSIX")
def test_doctor_queries_disabled_plugin_in_export_installation(tmp_path: Path) -> None:
    bin_dir = os.environ.get("EPUBFORGE_TEST_CALIBRE_BIN")
    plugin_zip = os.environ.get("EPUBFORGE_TEST_KFX_ZIP")
    if not bin_dir or not plugin_zip:
        pytest.skip("opcjonalna próba z rzeczywistym calibre i ZIP-em KFX Output")
    debug = Path(bin_dir) / "calibre-debug"
    customize = Path(bin_dir) / "calibre-customize"
    config = tmp_path / "calibre-test"
    env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(config))
    subprocess.run([customize, "-a", plugin_zip], env=env, check=True, timeout=60)
    subprocess.run([customize, "--disable-plugin", "KFX Output"], env=env, check=True, timeout=60)
    # Wersja portable / wrapper może wybierać inną konfigurację niż proces epubforge.
    wrapper = tmp_path / "calibre-debug"
    wrapper.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        f"os.environ['CALIBRE_CONFIG_DIRECTORY'] = {str(config)!r}\n"
        f"os.execv({str(debug)!r}, [{str(debug)!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    env.update(
        CALIBRE_CONFIG_DIRECTORY=str(tmp_path / "other-installation"),
        PATH=f"{tmp_path}{os.pathsep}{env['PATH']}",
        XDG_CONFIG_HOME=str(tmp_path / "xdg"),
    )
    help_run = subprocess.run(
        [wrapper, "-r", "KFX Output", "--", "--help"], env=env, capture_output=True, timeout=30
    )
    assert help_run.returncode == 0 and b"infile" in help_run.stdout
    doctor = subprocess.run(
        [sys.executable, "-m", "epubforge", "doctor", "--json"],
        env=env,
        capture_output=True,
        timeout=60,
        check=True,
    )
    kfx = json.loads(doctor.stdout)["kfx"]
    assert kfx["calibre_debug"]["path"] == str(wrapper)
    assert kfx["kfx_output"]["state"] == "disabled"
    assert kfx["kindle_previewer"]["status"] == "unknown"
    source = Path(__file__).parent / "fixtures" / "Próba Kindle PL.epub"
    export = subprocess.run(
        [
            sys.executable,
            "-m",
            "epubforge",
            "kfx",
            str(source),
            "--profile",
            "kindle-pl-kfx",
            "--output-dir",
            str(tmp_path / "out"),
            "--json",
        ],
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert export.returncode == 2
    assert json.loads(export.stdout)["error"]["cause"] == "kfx_output_disabled"
