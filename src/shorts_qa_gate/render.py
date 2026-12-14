"""Terminal rendering. Kept apart from the CLI so it can be tested on its own."""

from __future__ import annotations

import os
import sys
from typing import List

from .model import Report
from .frames import PRESETS

__all__ = ["render", "supports_color"]

_COLORS = {
    "pass": "\033[32m",
    "warn": "\033[33m",
    "fail": "\033[31m",
    "skip": "\033[2m",
    "info": "\033[36m",
    "dim": "\033[2m",
    "bold": "\033[1m",
    "reset": "\033[0m",
}

_LABELS = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "skip": "SKIP"}
_MARKS = {"error": "x", "warn": "!", "info": "i"}


def supports_color(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR") is not None:
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def _paint(text: str, key: str, color: bool) -> str:
    if not color or key not in _COLORS:
        return text
    return _COLORS[key] + text + _COLORS["reset"]


def _preset_label(name: str) -> str:
    zone = PRESETS.get(name)
    return "%s (%s)" % (name, zone.label) if zone else name


def _human_bytes(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return "%.0f %s" % (size, unit)
        size /= 1024.0
    return "%.0f B" % size


def render(report: Report, color: bool = False, verbose: bool = True) -> str:
    lines: List[str] = []
    media = report.media or {}
    lines.append(
        _paint("shorts-qa-gate", "bold", color)
        + " %s  %s" % (report.version, _paint(report.generated_at, "dim", color))
    )
    lines.append("input   " + report.path)
    details = [
        "%dx%d" % (media.get("width", 0), media.get("height", 0)),
        "%.2fs" % (media.get("duration") or 0.0),
    ]
    if media.get("fps"):
        details.append("%s fps" % media["fps"])
    codecs = "/".join(c for c in (media.get("video_codec"), media.get("audio_codec")) if c)
    if codecs:
        details.append(codecs)
    if media.get("size_bytes"):
        details.append(_human_bytes(media["size_bytes"]))
    lines.append("        " + ", ".join(details))
    lines.append("preset  %s" % _preset_label(report.preset))
    lines.append("")

    width = max((len(c.name) for c in report.checks), default=10)
    for check in report.checks:
        tag = _paint(_LABELS[check.status], check.status, color)
        name = check.name.ljust(width)
        line = "%-4s  %s  %s" % (tag, name, check.summary)
        lines.append(line.rstrip())
        if verbose:
            for issue in check.issues:
                mark = _MARKS.get(issue.severity, "-")
                lines.append(
                    "         %s %s %s"
                    % (
                        _paint(mark, "info" if issue.severity == "info" else issue.severity, color),
                        issue.message,
                        _paint("[%s]" % issue.code, "dim", color),
                    )
                )
                if issue.hint:
                    lines.append("           %s" % _paint("-> " + issue.hint, "dim", color))

    artifacts = [a for c in report.checks for a in c.artifacts]
    if artifacts:
        lines.append("")
        lines.append("artifacts")
        for path in artifacts:
            lines.append("  " + path)

    counts = report.counts()
    lines.append("")
    verdict = report.verdict.upper()
    tally = "%d error(s), %d warning(s)" % (counts["error"], counts["warn"])
    lines.append("verdict  %s  (%s)" % (_paint(verdict, report.verdict, color), tally))
    return "\n".join(lines)
