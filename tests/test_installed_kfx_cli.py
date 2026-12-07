"""Kontrakt dla automatyzacji: używamy zainstalowanego skryptu, nie importu CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
import sysconfig
from pathlib import Path

from tests._kindle_pl import install_fake_kfx_env, posix_only


@posix_only
def test_installed_console_script_roundtrip(tmp_path: Path) -> None:
    exe = shutil.which("epubforge", path=sysconfig.get_path("scripts"))
    assert exe is not None, "Test wymaga instalacji projektu (uv sync lub pip install -e .)"
    fake = install_fake_kfx_env(tmp_path)
    env = fake.env("ok") | {"XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    book = tmp_path / "Moja książka.epub"
    sample = Path(__file__).parent / "fixtures" / "Próba Kindle PL.epub"
    shutil.copyfile(sample, book)
    doctor = subprocess.run(
        [exe, "doctor", "--json"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=True,
    )
    kfx = json.loads(doctor.stdout)["kfx"]
    assert kfx["kfx_output"]["active"] and kfx["kindle_previewer"]["status"] == "unknown"
    out = tmp_path / "Gotowe pliki"
    argv = [exe, "kfx", str(book), "--profile", "kindle-pl-kfx", "--output-dir", str(out), "--json"]
    success = subprocess.run(
        argv,
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=True,
    )
    report = json.loads(success.stdout)
    target = out / "Moja książka.kfx"
    assert Path(report["output_path"]) == target
    assert report["success"] and report["engine"] == "calibre-debug" and report["warnings"] == []
    old_kfx = target.read_bytes()
    assert old_kfx
    error = subprocess.run(
        argv,
        cwd=tmp_path,
        env=env | {"FAKE_KFX_MODE": "previewer"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
    )
    report = json.loads(error.stdout)
    assert error.returncode == 2 and not report["success"]
    assert report["error"]["cause"] == "kindle_previewer_missing" and report["output_path"] is None
    assert target.read_bytes() == old_kfx and book.read_bytes() == sample.read_bytes()
