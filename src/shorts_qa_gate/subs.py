"""SRT / WebVTT parsing and subtitle timing QA.

The checks that actually catch broken subtitles in vertical video:

* two cues on screen at once (overlap),
* a cue that ends before it starts, or lasts a single frame,
* text that flashes by faster than a person can read,
* a cue that runs past the end of the video,
* subtitle lines that sit inside the platform's bottom UI band.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from .model import Issue

__all__ = [
    "Cue",
    "parse_srt",
    "parse_vtt",
    "parse_subtitles",
    "analyze",
    "detect_format",
    "chars_per_second",
]

_TIMESTAMP = r"(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3}"
_TIMING_LINE = re.compile(r"^\s*(%s)\s*-->\s*(%s)" % (_TIMESTAMP, _TIMESTAMP))
_SETTINGS = re.compile(r"(?:align|line|position|size|region|vertical):\S+")


@dataclass(frozen=True)
class Cue:
    index: int
    start: float
    end: float
    text: str
    line: int  # 1-based line number in the source file, for reporting

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def plain_text(self) -> str:
        """Cue text with markup and speaker labels removed."""
        text = re.sub(r"<[^>]+>", "", self.text)
        text = re.sub(r"\{\\[^}]*\}", "", text)
        text = re.sub(r"^[-\s]*[A-Za-z가-힣]{1,10}\s*:\s*", "", text)  # "지수: ..."
        return text.strip()

    @property
    def line_count(self) -> int:
        return len([ln for ln in self.plain_text.splitlines() if ln.strip()])


def parse_timestamp(raw: str) -> float:
    """``00:01:02,500`` / ``01:02.500`` / ``1:02:03.5`` -> seconds."""
    text = raw.strip().replace(",", ".")
    parts = text.split(":")
    if len(parts) == 3:
        hours, minutes, seconds = parts
    elif len(parts) == 2:
        hours, (minutes, seconds) = "0", parts
    else:
        raise ValueError("bad timestamp: %r" % raw)
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def detect_format(name: str, content: Optional[str] = None) -> str:
    suffix = Path(name).suffix.lower()
    if suffix == ".vtt":
        return "vtt"
    if suffix in (".srt", ".smi"):
        return "srt"
    if content and content.lstrip().upper().startswith("WEBVTT"):
        return "vtt"
    return "srt"


def _blocks(lines: Sequence[str]) -> Iterable[Tuple[int, List[str]]]:
    start = 0
    buffer: List[str] = []
    for number, line in enumerate(lines, start=1):
        if line.strip() == "":
            if buffer:
                yield start, buffer
            buffer = []
            start = number + 1
        else:
            if not buffer:
                start = number
            buffer.append(line)
    if buffer:
        yield start, buffer


def _cue_from_block(block: List[str], first_line: int) -> Optional[Cue]:
    index = first_line  # fallback: position-based numbering
    body = list(block)

    # An SRT block normally starts with a numeric cue id.
    if body and re.fullmatch(r"\d+", body[0].strip()) and len(body) > 1 and "-->" in body[1]:
        index = int(body[0].strip())
        body = body[1:]

    if not body:
        return None
    timing = _TIMING_LINE.match(body[0])
    if not timing:
        return None

    start = parse_timestamp(timing.group(1))
    end = parse_timestamp(timing.group(2))
    text_lines = [ln for ln in body[1:]]
    text = "\n".join(text_lines).strip()
    return Cue(index=index, start=start, end=end, text=text, line=first_line)


def parse_srt(content: str) -> List[Cue]:
    content = content.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    cues: List[Cue] = []
    for first_line, block in _blocks(content.split("\n")):
        cue = _cue_from_block(block, first_line)
        if cue is not None:
            cues.append(cue)
    return cues


def parse_vtt(content: str) -> List[Cue]:
    content = content.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = content.split("\n")
    cues: List[Cue] = []
    for first_line, block in _blocks(lines):
        head = block[0].strip()
        if head.upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION", "X-TIMESTAMP")):
            continue
        body = list(block)
        # VTT allows an optional cue identifier on its own line.
        if "-->" not in body[0] and len(body) > 1 and "-->" in body[1]:
            body = body[1:]
        timing = _TIMING_LINE.match(body[0] if body else "")
        if not timing:
            continue
        text = _SETTINGS.sub("", "\n".join(body[1:])).strip()
        cues.append(
            Cue(
                index=int(first_line),
                start=parse_timestamp(timing.group(1)),
                end=parse_timestamp(timing.group(2)),
                text=text,
                line=first_line,
            )
        )
    return cues


def parse_subtitles(path: Path, content: Optional[str] = None) -> List[Cue]:
    text = content if content is not None else Path(path).read_text(encoding="utf-8-sig")
    fmt = detect_format(str(path), text)
    return parse_vtt(text) if fmt == "vtt" else parse_srt(text)


def chars_per_second(cue: Cue) -> float:
    """Reading speed over the non-space characters of a cue."""
    chars = len(re.sub(r"\s+", "", cue.plain_text))
    if cue.duration <= 0:
        return float("inf")
    return chars / cue.duration


def analyze(
    cues: Sequence[Cue],
    video_duration: Optional[float] = None,
    max_cps: float = 12.0,
    min_cue_duration: float = 0.6,
    max_lines: int = 2,
    bottom_safe_end: Optional[float] = None,
) -> List[Issue]:
    """Return issues found in a cue list. ``bottom_safe_end`` is in seconds:
    cues starting after it sit inside the platform's bottom UI band."""
    issues: List[Issue] = []
    ordered = sorted(cues, key=lambda c: (c.start, c.end))

    for i, cue in enumerate(ordered):
        tag = "#%d (line %d)" % (cue.index, cue.line)
        if not cue.plain_text:
            issues.append(Issue("sub-empty-cue", "warn", "cue %s has no text" % tag))
        if cue.duration <= 0:
            issues.append(
                Issue(
                    "sub-negative-duration",
                    "error",
                    "cue %s ends at %.2fs, before it starts (%.2fs)" % (tag, cue.end, cue.start),
                )
            )
        elif cue.duration < min_cue_duration:
            issues.append(
                Issue(
                    "sub-cue-too-short",
                    "warn",
                    "cue %s lasts only %.2fs (< %.2fs)" % (tag, cue.duration, min_cue_duration),
                    hint="merge with the neighbouring cue or extend it",
                )
            )

        cps = chars_per_second(cue)
        if cps > max_cps and cue.duration > 0:
            issues.append(
                Issue(
                    "sub-reading-speed",
                    "warn",
                    "cue %s is %.1f chars/s (> %.1f)" % (tag, cps, max_cps),
                    hint="shorten the text or lengthen the cue",
                )
            )
        if cue.line_count > max_lines:
            issues.append(
                Issue(
                    "sub-too-many-lines",
                    "warn",
                    "cue %s has %d lines (> %d)" % (tag, cue.line_count, max_lines),
                )
            )
        if video_duration and cue.start >= video_duration:
            issues.append(
                Issue(
                    "sub-after-video-end",
                    "error",
                    "cue %s starts at %.2fs but the video ends at %.2fs"
                    % (tag, cue.start, video_duration),
                )
            )
        elif video_duration and cue.end > video_duration + 0.05:
            issues.append(
                Issue(
                    "sub-past-video-end",
                    "warn",
                    "cue %s ends at %.2fs, %.2fs past the end of the video"
                    % (tag, cue.end, cue.end - video_duration),
                )
            )
        if bottom_safe_end is not None and cue.duration > 0 and cue.start >= bottom_safe_end:
            issues.append(
                Issue(
                    "sub-in-bottom-ui",
                    "warn",
                    "cue %s starts at %.2fs, inside the bottom UI band (starts %.2fs)"
                    % (tag, cue.start, bottom_safe_end),
                    hint="lift the subtitle or raise the bottom safe-zone setting",
                )
            )

    for current, following in zip(ordered, ordered[1:]):
        overlap = current.end - following.start
        if overlap > 1e-6:
            issues.append(
                Issue(
                    "sub-overlap",
                    "error",
                    "cue #%d and #%d overlap by %.2fs (%.2f–%.2f / %.2f–%.2f)"
                    % (
                        current.index,
                        following.index,
                        overlap,
                        current.start,
                        current.end,
                        following.start,
                        following.end,
                    ),
                    hint="trim the earlier cue's end time",
                )
            )
    return issues


def format_timestamp(seconds: float) -> str:
    """Seconds -> ``MM:SS.mmm`` for reports."""
    minutes, rest = divmod(max(seconds, 0.0), 60)
    return "%02d:%06.3f" % (int(minutes), rest)
