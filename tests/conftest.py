"""Shared fixtures: hand-built media, made with ffmpeg, only when ffmpeg exists."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FFMPEG = shutil.which("ffmpeg")
HAS_FFMPEG = FFMPEG is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")

_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def _two_pass_loudnorm(source: Path, target: Path) -> None:
    """Render a copy normalised to -14 LUFS so loudness checks pass deterministically."""
    measure = _run(
        [
            FFMPEG, "-nostdin", "-hide_banner", "-nostats", "-i", str(source),
            "-map", "0:a:0", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ]
    )
    blocks = _LOUDNORM_JSON.findall(measure.stderr)
    if not blocks:
        shutil.copyfile(source, target)
        return
    stats = json.loads(blocks[-1])
    af = (
        "loudnorm=I=-14:TP=-1.5:LRA=11:linear=true"
        ":measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s"
        % (
            stats.get("input_i"),
            stats.get("input_tp"),
            stats.get("input_lra"),
            stats.get("input_thresh"),
            stats.get("target_offset", "0"),
        )
    )
    rendered = _run(
        [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source)]
        + ["-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy", "-af", af, "-ar", "48000", str(target)]
    )
    if rendered.returncode != 0:
        shutil.copyfile(source, target)


@pytest.fixture(scope="session")
def clean_clip(tmp_path_factory) -> Path:
    """1080x1920, 20s, 30fps, audio normalised near -14 LUFS: should pass every check."""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    root = tmp_path_factory.mktemp("media")
    raw = root / "raw.mp4"
    out = root / "clean.mp4"
    proc = _run(
        [
            FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=20",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=20",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(raw),
        ]
    )
    if proc.returncode != 0:
        pytest.skip("could not render a test clip: %s" % proc.stderr[-300:])
    _two_pass_loudnorm(raw, out)
    return out


@pytest.fixture(scope="session")
def bad_clip(tmp_path_factory) -> Path:
    """640x640, 5s, no audio: should fail resolution and duration."""
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    root = tmp_path_factory.mktemp("media")
    out = root / "bad.mp4"
    proc = _run(
        [
            FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x640:rate=30:duration=5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out),
        ]
    )
    if proc.returncode != 0:
        pytest.skip("could not render a test clip: %s" % proc.stderr[-300:])
    return out
