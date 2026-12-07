"""Uczciwa detekcja środowiska eksportu KFX (``calibre-debug`` + wtyczka KFX Output).

Trzy niezależne fakty, raportowane osobno (``doctor`` tekstowo i ``--json``):

* **calibre-debug** — :func:`select_calibre_debug`: override ``calibre_debug`` z sekcji
  ``overrides`` configu albo detekcja na żywo (:meth:`Tools.calibre_debug`). Ten SAM
  wybór stosują ``doctor`` i eksport;
* **wtyczka KFX Output** — pytamy rejestr wtyczek DOKŁADNIE tej instalacji:
  argv ``[ścieżka, "-c", PROBE_CODE]`` (stały kod, bez powłoki), krótki limit czasu,
  odpowiedź tylko z linii-sentinela. Stany: ``active``, ``disabled``, ``missing`` oraz
  osobno ``probe-failed`` (brak/niepoprawna odpowiedź), ``probe-timeout`` i
  ``no-calibre-debug``. EpubForge NIE czyta ``customize.py.json``, nie wnioskuje z
  ZIP-a w katalogu ``plugins`` ani z ``-r "KFX Output" -- --help`` (pomoc działa także
  przy WYŁĄCZONEJ wtyczce);
* **Kindle Previewer** — wtyczka szuka go sama (``KP4_PATH``, tweak
  ``kfx_output_previewer_path``, prefiks Wine), więc z zewnątrz jego dostępność jest
  **nieznana do czasu eksportu**. Raport podaje tylko podpowiedź ścieżki i zmienne
  środowiska dziedziczone przez ``calibre-debug``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final, Literal

from epubforge.core.config import default_config_path, load_config
from epubforge.core.detection import Tool, Tools, override_tool
from epubforge.core.process import DEFAULT_PROCESS_LIMITS, run_process_streaming

PLUGIN_NAME: Final = "KFX Output"
PluginState = Literal[
    "active", "disabled", "missing", "probe-failed", "probe-timeout", "no-calibre-debug"
]

PROBE_SENTINEL: Final = "EPUBFORGE_KFX_PLUGIN_STATE="
# Stały, jednolinijkowy kod wykonywany WEWNĄTRZ wybranego Calibre (``calibre-debug -c``).
# Bez ``\n`` — bezpieczny w argv także na Windows; nic nie interpoluje danych z zewnątrz.
PROBE_CODE: Final = (
    "from calibre.customize.ui import find_plugin, is_disabled; "
    "p = find_plugin('KFX Output'); "
    "s = 'missing' if p is None else ('disabled' if is_disabled(p) else 'active'); "
    "v = '' if p is None else '.'.join(str(x) for x in p.version); "
    f"print('{PROBE_SENTINEL}' + s + ';' + v, flush=True)"
)
# Start Calibre bywa wolny (zwłaszcza pod Wine), ale sonda nie może blokować GUI/CLI.
PROBE_TIMEOUT_S: Final = 30.0
PREVIEWER_ENV_VARS: Final = ("KP4_PATH", "WINEPREFIX")

_SENTINEL_RE = re.compile(
    rf"^{re.escape(PROBE_SENTINEL)}(?P<state>active|disabled|missing);(?P<version>[\w.+-]*)$"
)
_HINTS: Final[dict[str, str]] = {
    "active": "",
    "disabled": (
        "Enable the plugin in this calibre installation: "
        'calibre-customize --enable-plugin "KFX Output" (or Preferences > Plugins).'
    ),
    "missing": (
        "Install KFX Output into this calibre installation (Preferences > Plugins > "
        'Get new plugins, or calibre-customize -a "KFX Output.zip").'
    ),
    "probe-failed": (
        "calibre-debug -c gave no valid answer; check that this calibre-debug (or its "
        "wrapper) passes arguments unchanged and runs calibre."
    ),
    "probe-timeout": (
        "calibre-debug did not answer in time; check the calibre/Wine startup of this installation."
    ),
    "no-calibre-debug": (
        "Install calibre or put a calibre-debug wrapper on PATH (or set the calibre_debug "
        "override)."
    ),
}


@dataclass(frozen=True)
class KfxPluginStatus:
    """Stan wtyczki KFX Output w instalacji Calibre wskazanej przez ``calibre-debug``."""

    state: PluginState
    version: str = ""
    detail: str = ""

    @property
    def active(self) -> bool:
        """Czy rejestr wybranego Calibre zgłasza wtyczkę jako aktywną."""
        return self.state == "active"

    @property
    def hint(self) -> str:
        """Wskazówka naprawcza dla użytkownika (pusta dla ``active``)."""
        return _HINTS[self.state]


@dataclass(frozen=True)
class KfxEnvironment:
    """Zbiorczy, uczciwy obraz środowiska eksportu KFX."""

    calibre_debug: Tool
    plugin: KfxPluginStatus
    previewer_hint: Tool

    @property
    def prerequisites_met(self) -> bool:
        """``calibre-debug`` + aktywna wtyczka. NIE oznacza gotowości eksportu."""
        return self.calibre_debug.available and self.plugin.active

    @property
    def previewer_environment(self) -> dict[str, str | None]:
        """Zmienne, które ``calibre-debug`` dziedziczy, a wtyczka czyta (KP4_PATH, WINEPREFIX)."""
        return {name: os.environ.get(name) for name in PREVIEWER_ENV_VARS}

    def to_dict(self) -> dict[str, object]:
        """Serializacja do JSON (``doctor --json``).

        ``export_ready`` to ``False`` (znany bloker) albo ``"unknown"`` — Previewer
        potwierdza dopiero eksport, więc nigdy nie raportujemy ``True``.
        """
        debug = self.calibre_debug
        hint = self.previewer_hint
        return {
            "calibre_debug": {
                "available": debug.available,
                "path": str(debug.path) if debug.path is not None else None,
                "version": debug.version,
            },
            "kfx_output": {
                "state": self.plugin.state,
                "active": self.plugin.active,
                "version": self.plugin.version,
                "detail": self.plugin.detail,
                "hint": self.plugin.hint,
            },
            "kindle_previewer": {
                "status": "unknown",
                "hint_path": str(hint.path) if hint.available and hint.path is not None else None,
                "environment": self.previewer_environment,
                "note": "verified only during export (KFX Output locates Kindle Previewer itself)",
            },
            "prerequisites_met": self.prerequisites_met,
            "export_ready": "unknown" if self.prerequisites_met else False,
        }


def select_calibre_debug(config_path: Path | None = None) -> Tool:
    """Wybiera ``calibre-debug`` tak jak ``doctor``: override z configu, inaczej detekcja."""
    config = load_config(config_path if config_path is not None else default_config_path())
    overrides = config.get("overrides")
    raw = overrides.get("calibre_debug") if isinstance(overrides, dict) else None
    if isinstance(raw, str) and raw:
        return override_tool("calibre_debug", Path(raw))
    return Tools.calibre_debug()


def query_kfx_plugin(calibre_debug: Tool, timeout: float | None = None) -> KfxPluginStatus:
    """Pyta rejestr wtyczek wybranej instalacji Calibre o stan KFX Output.

    ``timeout`` (sekundy) domyślnie :data:`PROBE_TIMEOUT_S`.
    """
    if timeout is None:
        timeout = PROBE_TIMEOUT_S
    if not calibre_debug.available or calibre_debug.path is None:
        return KfxPluginStatus("no-calibre-debug", detail="calibre-debug not found")
    command = [str(calibre_debug.path), "-c", PROBE_CODE]
    answers: list[re.Match[str]] = []

    def collect(line: str, _level: str) -> None:
        match = _SENTINEL_RE.match(line.strip())
        if match is not None:
            answers.append(match)

    limits = replace(DEFAULT_PROCESS_LIMITS, timeout=timeout, max_log_bytes=64 * 1024)
    try:
        result = run_process_streaming(command, collect, limits=limits)
    except OSError as exc:
        return KfxPluginStatus("probe-failed", detail=f"cannot start calibre-debug: {exc}")
    if result.timed_out:
        return KfxPluginStatus("probe-timeout", detail=f"no answer within {timeout:g} s")
    if result.returncode != 0 or len(answers) != 1:
        tail = result.output.strip()[-300:]
        return KfxPluginStatus(
            "probe-failed",
            detail=f"exit code {result.returncode}; {len(answers)} answer line(s): {tail}",
        )
    state: PluginState = answers[0]["state"]  # type: ignore[assignment]
    return KfxPluginStatus(state, version=answers[0]["version"])


def probe_kfx_environment(
    *,
    calibre_debug: Tool | None = None,
    previewer_hint: Tool | None = None,
) -> KfxEnvironment:
    """Składa :class:`KfxEnvironment`; brakujące narzędzia wykrywa na żywo."""
    debug = calibre_debug if calibre_debug is not None else select_calibre_debug()
    hint = previewer_hint if previewer_hint is not None else Tools.kindle_previewer()
    return KfxEnvironment(debug, query_kfx_plugin(debug), hint)


__all__ = [
    "PLUGIN_NAME",
    "PROBE_CODE",
    "PROBE_SENTINEL",
    "PROBE_TIMEOUT_S",
    "KfxEnvironment",
    "KfxPluginStatus",
    "PluginState",
    "probe_kfx_environment",
    "query_kfx_plugin",
    "select_calibre_debug",
]
