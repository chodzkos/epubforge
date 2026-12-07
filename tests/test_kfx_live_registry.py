"""Regresja: wyłączona wtyczka KFX Output mimo działającego ``-r "KFX Output" -- --help``.

* ``test_doctor_queries_disabled_plugin_in_export_installation`` — opcjonalna próba na
  PRAWDZIWYM calibre (bez Kindle Previewera). Ustaw ``EPUBFORGE_TEST_CALIBRE_BIN`` na
  katalog binariów calibre, a ``EPUBFORGE_TEST_KFX_ZIP`` na dystrybucję KFX Output.
  Konfiguracja calibre powstaje w ``tmp_path`` — nie czytamy i nie zmieniamy
  konfiguracji użytkownika;
* ``test_ci_disabled_plugin_with_working_help`` — ten sam przebieg w zwykłym CI z atrapą
  calibre-debug (``tests._kindle_pl``), która tak jak calibre odpowiada na ``--help``
  także przy wyłączonej wtyczce.

W obu wariantach ``doctor --json`` i eksport muszą zapytać rejestr wtyczek TEJ
instalacji, którą wskazuje wrapper w ``PATH`` (z własnym ``CALIBRE_CONFIG_DIRECTORY``),
a nie konfiguracji procesu epubforge.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests._kindle_pl import install_fake_kfx_env

FIXTURE = Path(__file__).parent / "fixtures" / "Próba Kindle PL.epub"
posix_wrapper = pytest.mark.skipif(
    sys.platform == "win32", reason="wrapper testowy wymaga shebang POSIX"
)


def _write_wrapper(path: Path, target: Path, config: Path) -> Path:
    """Wrapper ``calibre-debug`` wymuszający własną konfigurację calibre (jak wersja portable)."""
    path.write_text(
        f"#!{sys.executable}\nimport os, sys\n"
        f"os.environ['CALIBRE_CONFIG_DIRECTORY'] = {str(config)!r}\n"
        f"os.execv({str(target)!r}, [{str(target)!r}, *sys.argv[1:]])\n",
        encoding="utf-8",
    )
    path.chmod(0o700)
    return path


def _assert_disabled_everywhere(wrapper: Path, env: dict[str, str], out: Path) -> None:
    """``--help`` działa, ale doctor i eksport raportują ``disabled`` z tej instalacji."""
    help_run = subprocess.run(
        [wrapper, "-r", "KFX Output", "--", "--help"], env=env, capture_output=True, timeout=60
    )
    assert help_run.returncode == 0 and b"infile" in help_run.stdout
    doctor = subprocess.run(
        [sys.executable, "-m", "epubforge", "doctor", "--json"],
        env=env,
        capture_output=True,
        timeout=180,
        check=True,
    )
    kfx = json.loads(doctor.stdout)["kfx"]
    assert kfx["calibre_debug"]["path"] == str(wrapper)
    assert kfx["kfx_output"]["state"] == "disabled"
    assert "--enable-plugin" in kfx["kfx_output"]["hint"]
    assert kfx["kindle_previewer"]["status"] == "unknown"
    assert kfx["export_ready"] is False
    export = subprocess.run(
        [sys.executable, "-m", "epubforge", "kfx", str(FIXTURE), "--profile", "kindle-pl-kfx",
         "--output-dir", str(out), "--json"],
        env=env,
        capture_output=True,
        timeout=180,
    )  # fmt: skip
    assert export.returncode == 2, export.stderr
    assert json.loads(export.stdout)["error"]["cause"] == "kfx_output_disabled"
    assert not (out / "Próba Kindle PL.kfx").exists()


@posix_wrapper
def test_doctor_queries_disabled_plugin_in_export_installation(tmp_path: Path) -> None:
    bin_dir = os.environ.get("EPUBFORGE_TEST_CALIBRE_BIN")
    plugin_zip = os.environ.get("EPUBFORGE_TEST_KFX_ZIP")
    if not bin_dir or not plugin_zip:
        pytest.skip("opcjonalna próba z rzeczywistym calibre i ZIP-em KFX Output")
    debug = Path(bin_dir) / "calibre-debug"
    customize = Path(bin_dir) / "calibre-customize"
    config = tmp_path / "calibre-test"
    env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(config))
    subprocess.run([customize, "-a", plugin_zip], env=env, check=True, timeout=120)
    subprocess.run([customize, "--disable-plugin", "KFX Output"], env=env, check=True, timeout=120)
    wrapper_dir = tmp_path / "bin"
    wrapper_dir.mkdir()
    wrapper = _write_wrapper(wrapper_dir / "calibre-debug", debug, config)
    env.update(
        CALIBRE_CONFIG_DIRECTORY=str(tmp_path / "other-installation"),
        PATH=f"{wrapper_dir}{os.pathsep}{env['PATH']}",
        XDG_CONFIG_HOME=str(tmp_path / "xdg"),
    )
    _assert_disabled_everywhere(wrapper, env, tmp_path / "out")


@posix_wrapper
def test_ci_disabled_plugin_with_working_help(tmp_path: Path) -> None:
    fake = install_fake_kfx_env(tmp_path)
    wrapper_dir = tmp_path / "bin"
    wrapper_dir.mkdir()
    wrapper = _write_wrapper(wrapper_dir / "calibre-debug", fake.calibre_debug, tmp_path / "cfg")
    env = fake.env("ok", plugin="disabled")
    env.update(
        PATH=f"{wrapper_dir}{os.pathsep}{env['PATH']}",
        PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"),
    )
    _assert_disabled_everywhere(wrapper, env, tmp_path / "out")
    assert not fake.argv_file.exists()  # konwersja nie wystartowała
