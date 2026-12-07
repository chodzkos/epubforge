"""Licznik wywołań atrapy ``calibre-debug`` dla testów optymalizacji wsadu KFX.

Wrapper ``calibre-debug`` (pierwszy w ``PATH``) dopisuje argv każdego wywołania jako
linię JSON do pliku ``FAKE_KFX_CALLS`` (``O_APPEND`` — bezpieczne także dla
równoległych procesów) i podmienia się (``execv``) na atrapę z
:func:`tests._kindle_pl.install_fake_kfx_env`. Licznik działa więc na PRAWDZIWYCH
argumentach przekazanych przez EpubForge, także z procesów roboczych ``spawn``.
"""

from __future__ import annotations

import json
import stat
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests._kindle_pl import FakeKfxEnv, install_fake_kfx_env

_WRAPPER = r"""
import json, os, sys

record = os.environ["FAKE_KFX_CALLS"]
line = (json.dumps(sys.argv[1:]) + "\n").encode("utf-8")
fd = os.open(record, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
try:
    os.write(fd, line)
finally:
    os.close(fd)
target = os.environ["FAKE_KFX_TARGET"]
os.execv(target, [target, *sys.argv[1:]])
"""


@dataclass(frozen=True)
class CountingKfxEnv:
    """Atrapa KFX z licznikiem wywołań."""

    fake: FakeKfxEnv
    calls_file: Path

    def calls(self) -> list[list[str]]:
        """argv wszystkich dotychczasowych wywołań (w kolejności dopisania)."""
        if not self.calls_file.exists():
            return []
        lines = self.calls_file.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]

    def counts(self) -> dict[str, int]:
        """Liczba sond ``--version``, sond rejestru ``-c`` i eksportów ``-r``."""
        kinds = Counter(argv[0] if argv else "" for argv in self.calls())
        return {"--version": kinds["--version"], "-c": kinds["-c"], "-r": kinds["-r"]}


def install_counting_kfx_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CountingKfxEnv:
    """Instaluje atrapę KFX (wtyczka aktywna, eksport OK) z licznikiem wywołań."""
    fake = install_fake_kfx_env(tmp_path, monkeypatch)
    count_dir = tmp_path / "countbin"
    count_dir.mkdir()
    wrapper = count_dir / "calibre-debug"
    wrapper.write_text(f"#!{sys.executable}\n{_WRAPPER}", encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    calls_file = tmp_path / "fake-calls.jsonl"
    monkeypatch.setenv("FAKE_KFX_CALLS", str(calls_file))
    monkeypatch.setenv("FAKE_KFX_TARGET", str(fake.calibre_debug))
    monkeypatch.setenv("PATH", f"{count_dir}:{fake.env()['PATH']}")
    # Izolacja configu także w procesach ``spawn`` (monkeypatch funkcji ich nie dosięga).
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    return CountingKfxEnv(fake=fake, calls_file=calls_file)
