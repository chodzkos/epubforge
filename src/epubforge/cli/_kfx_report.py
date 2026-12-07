"""Raport wyniku ``epubforge kfx`` — jeden obiekt JSON (``--json``) i kody wyjścia.

Kontrakt maszynowy (schemat ``epubforge.kfx/1``)::

    {"schema": "epubforge.kfx/1", "success": bool,
     "status": "succeeded" | "failed" | "cancelled", "exit_code": int,
     "profile": "standard" | "kindle-pl-kfx", "source": str,
     "output_path": str | null, "engine": str | null,
     "warnings": [{"code": str, "message": str}],
     "error": null | {"cause": str, "message": str}}

``output_path`` to FAKTYCZNA (rozwiązana) ścieżka zapisanego pliku — tylko przy
sukcesie. ``error.cause`` jest stabilnym kodem (np. ``kindle_previewer_missing``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from epubforge.converters import ConversionResult, ConversionWarning

SCHEMA = "epubforge.kfx/1"
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_DEPENDENCY = 2
EXIT_CANCELLED = 130

CAUSE_CANCELLED = "cancelled"
CAUSE_DEPENDENCY = "dependency_missing"
CAUSE_CONVERSION = "conversion_failed"
CAUSE_INVALID_ARGUMENTS = "invalid_arguments"

Status = Literal["succeeded", "failed", "cancelled"]


@dataclass
class KfxReport:
    """Wynik jednego wywołania ``kfx`` niezależny od formatu wyjścia."""

    profile: str
    source: Path
    status: Status = "failed"
    exit_code: int = EXIT_FAILED
    output_path: Path | None = None
    engine: str | None = None
    warnings: list[ConversionWarning] = field(default_factory=list)
    cause: str | None = None
    message: str | None = None

    @classmethod
    def from_result(cls, profile: str, source: Path, result: ConversionResult) -> KfxReport:
        """Buduje raport z wyniku konwersji (sukces albo anulowanie)."""
        report = cls(profile, source, engine=result.engine, warnings=list(result.warnings))
        if result.cancelled:
            report.status = "cancelled"
            report.exit_code = EXIT_CANCELLED
            report.cause = CAUSE_CANCELLED
            report.message = "Eksport przerwany przez użytkownika."
            return report
        report.status = "succeeded"
        report.exit_code = EXIT_OK
        report.output_path = result.output_path
        return report

    @classmethod
    def failure(
        cls, profile: str, source: Path, *, cause: str, message: str, exit_code: int
    ) -> KfxReport:
        """Buduje raport obsłużonego błędu."""
        return cls(profile, source, cause=cause, message=message, exit_code=exit_code)

    def to_dict(self) -> dict[str, object]:
        """Słownik zgodny ze schematem ``epubforge.kfx/1``."""
        return {
            "schema": SCHEMA,
            "success": self.status == "succeeded",
            "status": self.status,
            "exit_code": self.exit_code,
            "profile": self.profile,
            "source": str(self.source.resolve(strict=False)),
            "output_path": (
                str(self.output_path.resolve(strict=False))
                if self.output_path is not None
                else None
            ),
            "engine": self.engine,
            "warnings": [{"code": w.code, "message": w.message} for w in self.warnings],
            "error": (
                None
                if self.status == "succeeded"
                else {"cause": self.cause or CAUSE_CONVERSION, "message": self.message or ""}
            ),
        }

    def to_json(self) -> str:
        """Jednoliniowy JSON (UTF-8, bez ASCII-escape)."""
        return json.dumps(self.to_dict(), ensure_ascii=False)


__all__ = [
    "CAUSE_CANCELLED",
    "CAUSE_CONVERSION",
    "CAUSE_DEPENDENCY",
    "CAUSE_INVALID_ARGUMENTS",
    "EXIT_CANCELLED",
    "EXIT_DEPENDENCY",
    "EXIT_FAILED",
    "EXIT_OK",
    "SCHEMA",
    "KfxReport",
]
