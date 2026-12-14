"""Safe-zone aware still frames.

Vertical platforms paint their own UI over the video: the channel row and search bar
on top, the title/caption block and the action rail on the bottom and right. Text or
a product shot placed there disappears on a real phone even though it looks fine in
the editor. This module samples the clip, burns the platform's UI bands onto each
sample as a red overlay, keeps the remaining "title safe" rectangle in green, and
tiles the samples into one contact sheet you can eyeball in five seconds.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .media import MediaError

__all__ = [
    "SafeZone",
    "PRESETS",
    "ZoneOverlayError",
    "get_preset",
    "safe_zone_pixels",
    "overlay_filter",
    "frame_timestamps",
    "extract_frames",
    "FrameSet",
]


@dataclass(frozen=True)
class SafeZone:
    """UI intrusion measured as a fraction of the frame, per edge.

    ``top`` / ``bottom`` are fractions of the height, ``left`` / ``right`` of the width.
    Values are deliberately a little conservative: it is cheaper to keep text 20px too
    far inside than to have a caption sit under a like button.
    """

    name: str
    label: str
    top: float
    bottom: float
    right: float
    left: float = 0.0


PRESETS: Dict[str, SafeZone] = {
    "youtube": SafeZone("youtube", "YouTube Shorts", top=0.075, bottom=0.170, right=0.140, left=0.030),
    "tiktok": SafeZone("tiktok", "TikTok", top=0.095, bottom=0.220, right=0.140, left=0.030),
    "reels": SafeZone("reels", "Instagram Reels", top=0.090, bottom=0.200, right=0.140, left=0.030),
    "generic": SafeZone("generic", "Generic 9:16", top=0.080, bottom=0.180, right=0.120, left=0.030),
}

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


class ZoneOverlayError(RuntimeError):
    """Frame extraction failed."""


def get_preset(name: str) -> SafeZone:
    key = (name or "").strip().lower()
    if key not in PRESETS:
        raise KeyError("unknown preset %r (choose from: %s)" % (name, ", ".join(sorted(PRESETS))))
    return PRESETS[key]


def find_font(explicit: Optional[str] = None) -> Optional[str]:
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    env = os.environ.get("SHORTS_QA_FONT")
    if env and os.path.isfile(env):
        return env
    for candidate in _FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def safe_zone_pixels(zone: SafeZone, width: int, height: int) -> Dict[str, int]:
    """Edge sizes in pixels for a given frame size."""
    def span(fraction: float, total: int) -> int:
        return max(0, min(total, int(round(fraction * total))))

    top = span(zone.top, height)
    bottom = span(zone.bottom, height)
    left = span(zone.left, width)
    right = span(zone.right, width)
    return {
        "top": top,
        "bottom": bottom,
        "left": left,
        "right": right,
        "safe_width": max(0, width - left - right),
        "safe_height": max(0, height - top - bottom),
    }


def _escape_path(path: str) -> str:
    """Escape a font path for use inside an ffmpeg filtergraph."""
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def overlay_filter(
    zone: SafeZone,
    width: int,
    height: int,
    font_path: Optional[str] = None,
    band_opacity: float = 0.30,
    line_width: int = 3,
) -> str:
    """ffmpeg filter chain that draws the UI bands, the title-safe box and labels."""
    px = safe_zone_pixels(zone, width, height)
    parts: List[str] = []

    red = "0xFF3B30"
    bands = [
        ("top", 0, 0, width, px["top"]),
        ("bottom", 0, height - px["bottom"], width, px["bottom"]),
        ("right", width - px["right"], 0, px["right"], height),
        ("left", 0, 0, px["left"], height),
    ]
    for _name, x, y, w, h in bands:
        if w <= 0 or h <= 0:
            continue
        parts.append(
            "drawbox=x=%d:y=%d:w=%d:h=%d:color=%s@%.2f:t=fill" % (x, y, w, h, red, band_opacity)
        )
        parts.append("drawbox=x=%d:y=%d:w=%d:h=%d:color=%s@0.9:t=%d" % (x, y, w, h, red, line_width))

    parts.append(
        "drawbox=x=%d:y=%d:w=%d:h=%d:color=0x32D74B@0.85:t=%d"
        % (px["left"], px["top"], px["safe_width"], px["safe_height"], line_width)
    )

    if font_path and px["safe_width"] > 0 and px["safe_height"] > 0:
        size = max(13, int(round(height * 0.020)))
        font = _escape_path(font_path)
        labels = [
            ("TOP UI", 10, max(2, px["top"] - size - 6)),
            ("BOTTOM UI", 10, min(height - size - 4, height - px["bottom"] + 6)),
            ("RIGHT UI", max(2, width - px["right"] - size * 6), height // 2),
        ]
        for text, x, y in labels:
            parts.append(
                "drawtext=fontfile='%s':text='%s':x=%d:y=%d:fontsize=%d:fontcolor=white@0.95"
                ":box=1:boxcolor=black@0.45:boxborderw=4"
                % (font, text, x, y, size)
            )
    return ",".join(parts)


def frame_timestamps(duration: float, count: int = 6, head: float = 0.06, tail: float = 0.94) -> List[float]:
    """Evenly spaced sample times, skipping the very start and end of the clip."""
    if duration <= 0:
        return [0.0]
    count = max(1, int(count))
    if count == 1:
        return [round(duration / 2, 3)]
    first = max(0.0, duration * min(head, 0.4))
    last = max(first, duration * min(max(tail, 0.5), 0.98))
    step = (last - first) / (count - 1)
    return [round(min(last, first + step * i), 3) for i in range(count)]


@dataclass
class FrameSet:
    frames: List[Dict[str, Any]] = field(default_factory=list)
    sheet: Optional[str] = None
    filter: str = ""
    safe_zone: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    directory: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _run(cmd: List[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ZoneOverlayError("ffmpeg timed out: %s" % " ".join(cmd[:6])) from exc


def extract_frames(
    media_path: Path,
    duration: float,
    outdir: Path,
    zone: SafeZone,
    source_width: int,
    source_height: int,
    count: int = 6,
    width: int = 640,
    font_path: Optional[str] = None,
    ffmpeg: str = "ffmpeg",
    labels: bool = True,
) -> FrameSet:
    """Write one overlaid still per timestamp plus a contact sheet."""
    if not shutil.which(ffmpeg):
        raise ZoneOverlayError("ffmpeg not found on PATH: %s" % ffmpeg)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    scaled_w = max(180, int(width))
    scaled_h = int(round(scaled_w * (source_height / source_width if source_width else 16 / 9)))
    scaled_h += scaled_h % 2  # yuv420p needs even dimensions

    overlay = overlay_filter(zone, scaled_w, scaled_h, font_path if labels else None)
    chain = "scale=%d:%d:flags=lanczos,%s" % (scaled_w, scaled_h, overlay)

    result = FrameSet(filter=chain, safe_zone={**asdict(zone), "pixels": safe_zone_pixels(zone, scaled_w, scaled_h)}, directory=str(outdir))
    used_labels = labels

    for i, ts in enumerate(frame_timestamps(duration, count), start=1):
        target = outdir / ("frame_%02d.png" % i)
        cmd = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", "%.3f" % ts, "-i", str(media_path),
            "-frames:v", "1", "-vf", chain, str(target),
        ]
        proc = _run(cmd)
        if proc.returncode != 0 and used_labels:
            # Some builds lack drawtext (no libfreetype). Retry without labels.
            used_labels = False
            chain = "scale=%d:%d:flags=lanczos,%s" % (
                scaled_w, scaled_h, overlay_filter(zone, scaled_w, scaled_h, None)
            )
            result.filter = chain
            result.warnings.append("drawtext unavailable; labels omitted from overlay")
            cmd[cmd.index("-vf") + 1] = chain
            proc = _run(cmd)
        if proc.returncode != 0:
            raise ZoneOverlayError(
                "frame extraction failed at %.2fs: %s" % (ts, (proc.stderr or "").strip()[:300])
            )
        result.frames.append({"index": i, "timestamp": ts, "path": str(target)})

    (outdir / "frames.json").write_text(
        json.dumps({"safe_zone": result.safe_zone, "filter": chain, "frames": result.frames}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if result.frames:
        sheet = outdir / "contact_sheet.png"
        columns = 3 if len(result.frames) > 2 else len(result.frames)
        rows = (len(result.frames) + columns - 1) // columns
        tile = "tile=%dx%d:padding=10:margin=10:color=0x111111" % (columns, rows)
        cmd = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", "1", "-i", str(outdir / "frame_%02d.png"),
            "-vf", tile, "-frames:v", "1", str(sheet),
        ]
        proc = _run(cmd)
        if proc.returncode == 0 and sheet.is_file():
            result.sheet = str(sheet)
        else:
            result.warnings.append("contact sheet could not be built: %s" % (proc.stderr or "").strip()[:200])
    return result
