"""Uczciwa detekcja środowiska eksportu KFX (profil ``kindle-pl-kfx``).

Trzy niezależne fakty, raportowane osobno (``doctor`` tekstowo i ``--json``):

* **calibre-debug** — wykrywany przez :meth:`Tools.calibre_debug` (``find_tool`` +
  ``probe_tool`` z pakietu ``chodzkos-detection``);
* **wtyczka KFX Output** — stan pytamy TĘ SAMĄ instalację Calibre, która wykona
  eksport: ``calibre-debug -c`` z ``calibre.customize.ui.find_plugin``/``is_disabled``.
  Dzięki temu wrapper (Wine/Podman, wersja portable, własny
  ``CALIBRE_CONFIG_DIRECTORY``) raportuje swój faktyczny rejestr wtyczek. EpubForge
  NIE czyta ani nie zmienia plików konfiguracji Calibre — sam ZIP w katalogu
  ``plugins`` niczego nie dowodzi;
* **Kindle Previewer** — wtyczka szuka go sama (własne ścieżki, także w prefiksie
  Wine), więc z zewnątrz jego dostępność jest **nieznana do czasu eksportu**. Raport
  podaje jedynie podpowiedź (``hint_path``) ze standardowej lokalizacji.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from epubforge.core.detection import Tool, Tools
from epubforge.core.process import DEFAULT_PROCESS_LIMITS, ProcessLimits, run_process

logger = logging.getLogger(__name__)

PLUGIN_NAME = "KFX Output"
PluginState = Literal["active", "disabled", "not-registered", "query-failed", "no-calibre-debug"]
PreviewerStatus = Literal["unknown"]

QUERY_MARKER = "EPUBFORGE-KFX-PLUGIN "
# Jednolinijkowy kod wykonywany WEWNĄTRZ Calibre (calibre-debug -c). Bez ``\n`` —
# bezpieczny w argv także na Windows. Wypisuje jedną linię z markerem i JSON-em.
QUERY_CODE = (
    "import json; from calibre.customize.ui import find_plugin, is_disabled; "
    f"p = find_plugin({PLUGIN_NAME!r}); "
    "s = 'not-registered' if p is None else ('disabled' if is_disabled(p) else 'active'); "
    "v = '.'.join(str(x) for x in (getattr(p, 'version', None) or ())); "
    f"print({QUERY_MARKER!r} + json.dumps("
    "{'state': s, 'path': getattr(p, 'plugin_path', None), 'version': v}))"
)
# Start Calibre (zwłaszcza pod Wine) bywa wolny — osobny, ograniczony limit sondy.
QUERY_LIMITS = replace(DEFAULT_PROCESS_LIMITS, timeout=120.0, max_log_bytes=256 * 1024)


@dataclass(frozen=True)
class KfxPluginStatus:
    """Stan wtyczki KFX Output w instalacji Calibre wskazanej przez ``calibre-debug``."""

    state: PluginState
    path: Path | None = None
    version: str = ""
    detail: str = ""

    @property
    def active(self) -> bool:
        """Czy Calibre faktycznie załaduje wtyczkę."""
        return self.state == "active"

    @property
    def known_inactive(self) -> bool:
        """Czy Calibre JEDNOZNACZNIE odpowiedział, że wtyczka nie jest aktywna."""
        return self.state in {"disabled", "not-registered", "no-calibre-debug"}


@dataclass(frozen=True)
class KfxEnvironment:
    """Zbiorczy, uczciwy obraz środowiska eksportu ``kindle-pl-kfx``."""

    calibre_debug: Tool
    plugin: KfxPluginStatus
    previewer_hint: Tool
    previewer_status: PreviewerStatus = "unknown"

    @property
    def ready(self) -> bool:
        """``calibre-debug`` + aktywna wtyczka; Previewer weryfikuje dopiero eksport."""
        return self.calibre_debug.available and self.plugin.active

    def to_dict(self) -> dict[str, object]:
        """Serializacja do JSON (``doctor --json``)."""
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
                "path": str(self.plugin.path) if self.plugin.path is not None else None,
                "version": self.plugin.version,
                "detail": self.plugin.detail,
            },
            "kindle_previewer": {
                "status": self.previewer_status,
                "hint_path": str(hint.path) if hint.available and hint.path is not None else None,
                "note": "verified only during export (KFX Output locates Kindle Previewer itself)",
            },
            "ready": self.ready,
        }


def query_kfx_plugin(calibre_debug: Tool, limits: ProcessLimits = QUERY_LIMITS) -> KfxPluginStatus:
    """Pyta instalację Calibre (przez ``calibre-debug -c``) o stan wtyczki KFX Output."""
    if not calibre_debug.available or calibre_debug.path is None:
        return KfxPluginStatus("no-calibre-debug", detail="calibre-debug not found")
    command = [str(calibre_debug.path), "-c", QUERY_CODE]
    try:
        result = run_process(command, limits=limits)
    except OSError as exc:
        return KfxPluginStatus("query-failed", detail=f"cannot start calibre-debug: {exc}")
    if result.timed_out:
        return KfxPluginStatus("query-failed", detail="calibre-debug query timed out")
    status = _parse_query_output(result.output)
    if status is None:
        tail = result.output.strip()[-300:]
        return KfxPluginStatus(
            "query-failed", detail=f"exit code {result.returncode}; no answer: {tail}"
        )
    return status


def probe_kfx_environment(
    *,
    calibre_debug: Tool | None = None,
    previewer_hint: Tool | None = None,
) -> KfxEnvironment:
    """Składa :class:`KfxEnvironment`; brakujące narzędzia wykrywa na żywo."""
    debug = calibre_debug if calibre_debug is not None else Tools.calibre_debug()
    hint = previewer_hint if previewer_hint is not None else Tools.kindle_previewer()
    return KfxEnvironment(debug, query_kfx_plugin(debug), hint)


def _parse_query_output(output: str) -> KfxPluginStatus | None:
    """Wyłuskuje odpowiedź z linii z markerem (Calibre bywa „gadatliwy" na starcie)."""
    for line in reversed(output.splitlines()):
        index = line.find(QUERY_MARKER)
        if index < 0:
            continue
        try:
            data = json.loads(line[index + len(QUERY_MARKER) :])
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        state = data.get("state")
        if state not in {"active", "disabled", "not-registered"}:
            return None
        raw_path = data.get("path")
        version = data.get("version")
        return KfxPluginStatus(
            state=state,
            path=Path(raw_path) if isinstance(raw_path, str) and raw_path else None,
            version=version if isinstance(version, str) else "",
        )
    return None


__all__ = [
    "PLUGIN_NAME",
    "QUERY_CODE",
    "QUERY_MARKER",
    "KfxEnvironment",
    "KfxPluginStatus",
    "PluginState",
    "probe_kfx_environment",
    "query_kfx_plugin",
]
