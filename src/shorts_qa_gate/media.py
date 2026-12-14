"""ffprobe wrapper. Everything here is pure parsing plus one subprocess call."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, asdict
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Optional

__all__ = ["MediaInfo", "MediaError", "probe", "parse_ffprobe", "require_ffmpeg"]


class MediaError(RuntimeError):
    """ffmpeg/ffprobe is missing, or the file could not be read."""


@dataclass(frozen=True)
class MediaInfo:
    path: str
    width: int
    height: int
    duration: float
    has_audio: bool
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    fps: Optional[float] = None
    rotation: int = 0
    size_bytes: Optional[int] = None

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height if self.height else 0.0

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["aspect_ratio"] = round(self.aspect_ratio, 4)
        return data


def require_ffmpeg(binary: str = "ffprobe") -> str:
    found = shutil.which(binary)
    if not found:
        raise MediaError(
            "%s not found on PATH. Install FFmpeg (https://ffmpeg.org/download.html) "
            "or pass --ffprobe/--ffmpeg." % binary
        )
    return found


def _to_float(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_fps(value: Any) -> Optional[float]:
    if not value or value in ("0/0", "N/A"):
        return None
    try:
        fps = float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError):
        return None
    return round(fps, 3) if fps > 0 else None


def _rotation_of(stream: Dict[str, Any]) -> int:
    """Display rotation in degrees, normalised to 0/90/180/270."""
    candidates = []
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            candidates.append(side["rotation"])
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        candidates.append(tags["rotate"])
    for raw in candidates:
        try:
            return int(round(float(raw))) % 360
        except (TypeError, ValueError):
            continue
    return 0


def parse_ffprobe(payload: str, path: str) -> MediaInfo:
    """Turn ``ffprobe -print_format json -show_format -show_streams`` output into MediaInfo."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise MediaError("could not parse ffprobe output: %s" % exc) from exc

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise MediaError("no video stream in %s" % path)

    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    rotation = _rotation_of(video)
    if rotation in (90, 270):
        width, height = height, width

    duration = _to_float(fmt.get("duration")) or _to_float(video.get("duration")) or 0.0
    size = _to_float(fmt.get("size"))

    return MediaInfo(
        path=path,
        width=width,
        height=height,
        duration=round(duration, 3),
        has_audio=audio is not None,
        video_codec=video.get("codec_name"),
        audio_codec=(audio or {}).get("codec_name"),
        fps=_parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        rotation=rotation,
        size_bytes=int(size) if size else None,
    )


def probe(path: Path, ffprobe: str = "ffprobe", timeout: float = 60.0) -> MediaInfo:
    if not Path(path).is_file():
        raise MediaError("no such file: %s" % path)
    require_ffmpeg(ffprobe)
    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise MediaError("ffprobe timed out after %.0fs on %s" % (timeout, path)) from exc
    if proc.returncode != 0:
        raise MediaError("ffprobe failed on %s: %s" % (path, (proc.stderr or "").strip()[:400]))
    return parse_ffprobe(proc.stdout, str(path))
