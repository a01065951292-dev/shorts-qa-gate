"""Small data model shared by every check: issues, check results, the report."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

__all__ = ["Issue", "CheckResult", "Report", "SEVERITY_RANK"]

# Higher rank wins when a check's status is derived from its issues.
SEVERITY_RANK = {"info": 0, "warn": 1, "error": 2}


@dataclass(frozen=True)
class Issue:
    """One finding. ``code`` is stable and machine readable (``duration-too-long``)."""

    code: str
    severity: str  # "info" | "warn" | "error"
    message: str
    hint: Optional[str] = None

    def __post_init__(self) -> None:
        if self.severity not in SEVERITY_RANK:
            raise ValueError("unknown severity: %r" % (self.severity,))

    def to_dict(self) -> Dict[str, Any]:
        data = {"code": self.code, "severity": self.severity, "message": self.message}
        if self.hint:
            data["hint"] = self.hint
        return data


@dataclass
class CheckResult:
    """Outcome of a single check (resolution, duration, loudness, ...)."""

    name: str
    issues: List[Issue] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)
    artifacts: List[str] = field(default_factory=list)
    skipped: bool = False
    skip_reason: Optional[str] = None

    @property
    def status(self) -> str:
        if self.skipped:
            return "skip"
        worst = max((SEVERITY_RANK[i.severity] for i in self.issues), default=-1)
        if worst >= SEVERITY_RANK["error"]:
            return "fail"
        if worst == SEVERITY_RANK["warn"]:
            return "warn"
        return "pass"

    @property
    def summary(self) -> str:
        """One short line for the human report, taken from the check's own data."""
        if self.skipped:
            return self.skip_reason or "skipped"
        return str(self.data.get("summary", ""))

    def counts(self) -> Dict[str, int]:
        out = {"error": 0, "warn": 0, "info": 0}
        for issue in self.issues:
            out[issue.severity] += 1
        return out

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "name": self.name,
            "status": self.status,
            "issues": [i.to_dict() for i in self.issues],
        }
        if self.skipped:
            data["skip_reason"] = self.skip_reason
        else:
            data["data"] = self.data
        if self.artifacts:
            data["artifacts"] = self.artifacts
        return data


@dataclass
class Report:
    """Full run report: what was checked, what was found, what was written out."""

    tool: str
    version: str
    path: str
    preset: str
    checks: List[CheckResult]
    media: Dict[str, Any] = field(default_factory=dict)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    )

    @property
    def verdict(self) -> str:
        statuses = {c.status for c in self.checks}
        if "fail" in statuses:
            return "fail"
        if "warn" in statuses:
            return "warn"
        return "pass"

    def counts(self) -> Dict[str, int]:
        total = {"error": 0, "warn": 0, "info": 0}
        for check in self.checks:
            for key, value in check.counts().items():
                total[key] += value
        return total

    def issues(self, severity: Optional[str] = None) -> Iterable[Issue]:
        for check in self.checks:
            for issue in check.issues:
                if severity is None or issue.severity == severity:
                    yield issue

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool": self.tool,
            "version": self.version,
            "generated_at": self.generated_at,
            "input": self.path,
            "preset": self.preset,
            "verdict": self.verdict,
            "counts": self.counts(),
            "media": self.media,
            "checks": [c.to_dict() for c in self.checks],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)
