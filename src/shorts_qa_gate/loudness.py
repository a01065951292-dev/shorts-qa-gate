"""Integrated loudness (LUFS) and true peak measurement through ffmpeg's loudnorm.

Short-form platforms normalise playback to roughly -14 LUFS. A clip that is much
quieter gets turned up (and then pumps); a clip that is louder gets turned down and
loses its punch. Measuring before upload is the only way to know.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .media import MediaError

__all__ = ["Loudness", "measure", "parse_loudnorm_output"]

# loudnorm writes its measurement as a JSON object near the end of stderr.
_JSON_BLOCK = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


@dataclass(frozen=True)
class Loudness:
    integrated_lufs: Optional[float]
    true_peak_dbtp: Optional[float]
    loudness_range_lu: Optional[float]
    threshold_lufs: Optional[float]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _num(value: Any) -> Optional[float]:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    # loudnorm reports -inf (or "nan") for silence: not a usable measurement.
    return number if math.isfinite(number) else None


def parse_loudnorm_output(stderr: str) -> Loudness:
    blocks = _JSON_BLOCK.findall(stderr or "")
    if not blocks:
        return Loudness(None, None, None, None)
    try:
        data = json.loads(blocks[-1])
    except json.JSONDecodeError:
        return Loudness(None, None, None, None)
    return Loudness(
        integrated_lufs=_num(data.get("input_i")),
        true_peak_dbtp=_num(data.get("input_tp")),
        loudness_range_lu=_num(data.get("input_lra")),
        threshold_lufs=_num(data.get("input_thresh")),
    )


def measure(
    path: Path,
    ffmpeg: str = "ffmpeg",
    target_lufs: float = -14.0,
    true_peak: float = -1.5,
    timeout: float = 300.0,
) -> Loudness:
    """Measure a file's integrated loudness. Caller checks ``has_audio`` first."""
    if not shutil.which(ffmpeg):
        raise MediaError("ffmpeg not found on PATH: %s" % ffmpeg)
    loudnorm = "loudnorm=I=%s:TP=%s:LRA=11:print_format=json" % (target_lufs, true_peak)
    cmd = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-i", str(path),
        "-map", "0:a:0",
        "-af", loudnorm,
        "-f", "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise MediaError("loudness measurement timed out after %.0fs" % timeout) from exc
    if proc.returncode != 0:
        raise MediaError("loudness measurement failed: %s" % (proc.stderr or "").strip()[:400])
    return parse_loudnorm_output(proc.stderr)
