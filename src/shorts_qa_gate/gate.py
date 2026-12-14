"""The gate itself: configuration, individual checks, and the run() entry point."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .frames import FrameSet, extract_frames, find_font, get_preset
from .loudness import measure as measure_loudness
from .media import MediaInfo, probe
from .model import CheckResult, Issue, Report
from .subs import analyze as analyze_subs
from .subs import parse_subtitles

__all__ = ["GateConfig", "run", "check_resolution", "check_duration", "check_loudness"]


@dataclass
class GateConfig:
    preset: str = "youtube"
    target_width: int = 1080
    target_height: int = 1920
    aspect_tolerance: float = 0.01  # 1% of the target ratio
    min_duration: float = 15.0
    max_duration: float = 58.0
    lufs_target: float = -14.0
    lufs_warn: float = 1.5
    lufs_fail: float = 3.5
    true_peak_max: float = -1.0
    max_cps: float = 12.0
    min_cue_duration: float = 0.6
    max_lines: int = 2
    subtitles: Optional[str] = None  # explicit path; "auto" finds a sidecar file
    sub_in_bottom_band: bool = True
    frames: bool = True
    frame_count: int = 6
    sheet_width: int = 640
    frames_dir: Optional[str] = None
    font: Optional[str] = None
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    measure_loudness_flag: bool = True


def check_resolution(info: MediaInfo, cfg: GateConfig) -> CheckResult:
    target = cfg.target_width / cfg.target_height
    actual = info.aspect_ratio
    issues: List[Issue] = []
    data: Dict[str, Any] = {
        "width": info.width,
        "height": info.height,
        "aspect_ratio": round(actual, 4),
        "target": "%dx%d" % (cfg.target_width, cfg.target_height),
        "summary": "%dx%d (%.3f:1)" % (info.width, info.height, actual),
    }
    if info.width > info.height:
        issues.append(
            Issue(
                "resolution-landscape",
                "error",
                "video is landscape (%dx%d), not 9:16" % (info.width, info.height),
                hint="vertical platforms letterbox landscape uploads; re-cut at 1080x1920",
            )
        )
    elif target and abs(actual - target) / target > cfg.aspect_tolerance:
        issues.append(
            Issue(
                "resolution-aspect",
                "error",
                "%dx%d is %.3f:1, not %.3f:1 (9:16)" % (info.width, info.height, actual, target),
                hint="crop or pad to a 9:16 frame; platform crops use the centre of the frame",
            )
        )
    elif info.width != cfg.target_width:
        issues.append(
            Issue(
                "resolution-below-target",
                "warn",
                "%dx%d is not the %dx%d master" % (info.width, info.height, cfg.target_width, cfg.target_height),
                hint="anything smaller is upscaled on upload and loses edge detail",
            )
        )
    if info.width % 2 or info.height % 2:
        issues.append(
            Issue("resolution-odd-dimensions", "warn", "odd frame dimension breaks yuv420p encoders")
        )
    return CheckResult("resolution", issues, data)


def check_duration(info: MediaInfo, cfg: GateConfig) -> CheckResult:
    issues: List[Issue] = []
    data: Dict[str, Any] = {
        "duration_seconds": round(info.duration, 3),
        "min": cfg.min_duration,
        "max": cfg.max_duration,
        "target": "%.0f–%.0fs" % (cfg.min_duration, cfg.max_duration),
        "summary": "%.2fs (%.0f–%.0fs)" % (info.duration, cfg.min_duration, cfg.max_duration),
    }
    if info.duration <= 0:
        issues.append(Issue("duration-unknown", "error", "could not read a duration from the file"))
    elif info.duration < cfg.min_duration:
        issues.append(
            Issue(
                "duration-too-short",
                "error",
                "clip is %.2fs, under the %.0fs floor" % (info.duration, cfg.min_duration),
                hint="very short clips lose retention loops and are often skipped by Shorts",
            )
        )
    elif info.duration > cfg.max_duration:
        issues.append(
            Issue(
                "duration-too-long",
                "error",
                "clip is %.2fs, over the %.0fs ceiling" % (info.duration, cfg.max_duration),
                hint="Shorts can run to 3 min, but the 58s cut keeps the loop and the feed ranking",
            )
        )
    elif info.duration > cfg.max_duration - 2 or info.duration < cfg.min_duration + 1:
        issues.append(
            Issue("duration-near-limit", "info", "clip sits within 2s of the window edge")
        )
    return CheckResult("duration", issues, data)


def check_loudness(info: MediaInfo, cfg: GateConfig, loudness: Optional[Any] = None) -> CheckResult:
    issues: List[Issue] = []
    data: Dict[str, Any] = {"target_lufs": cfg.lufs_target, "summary": "not measured"}
    if not info.has_audio:
        issues.append(
            Issue(
                "audio-missing",
                "warn",
                "no audio stream",
                hint="silent clips do not loop well in the feed; add a bed or ambience",
            )
        )
        data["summary"] = "no audio track"
        return CheckResult("loudness", issues, data)

    if loudness is None:
        return CheckResult("loudness", skipped=True, skip_reason="measurement disabled")

    integrated = loudness.integrated_lufs
    true_peak = loudness.true_peak_dbtp
    data["integrated_lufs"] = integrated
    data["true_peak_dbtp"] = true_peak
    data["loudness_range_lu"] = loudness.loudness_range_lu
    if integrated is None:
        issues.append(Issue("loudness-unmeasured", "warn", "ffmpeg returned no integrated loudness"))
        return CheckResult("loudness", issues, data)

    delta = integrated - cfg.lufs_target
    data["delta_lu"] = round(delta, 2)
    data["summary"] = "%.1f LUFS (%+.1f vs %.1f)" % (integrated, delta, cfg.lufs_target)
    if abs(delta) > cfg.lufs_fail:
        issues.append(
            Issue(
                "loudness-far",
                "error",
                "%.1f LUFS is %.1f LU from target %.1f"
                % (integrated, abs(delta), cfg.lufs_target),
                hint="normalise audio to %.1f LUFS, true peak %.1f dBTP" % (cfg.lufs_target, cfg.true_peak_max),
            )
        )
    elif abs(delta) > cfg.lufs_warn:
        issues.append(
            Issue(
                "loudness-off-target",
                "warn",
                "%.1f LUFS is %.1f LU from target %.1f"
                % (integrated, abs(delta), cfg.lufs_target),
                hint="platforms normalise on playback; a quiet master gets pumped up",
            )
        )
    if true_peak is not None and true_peak > cfg.true_peak_max:
        issues.append(
            Issue(
                "true-peak-high",
                "warn",
                "true peak %.1f dBTP is above %.1f dBTP" % (true_peak, cfg.true_peak_max),
                hint="AAC encoding adds inter-sample overs; leave headroom",
            )
        )
    return CheckResult("loudness", issues, data)


def _resolve_subtitles(info: MediaInfo, cfg: GateConfig) -> Optional[Path]:
    if cfg.subtitles and cfg.subtitles != "auto":
        return Path(cfg.subtitles)
    base = Path(info.path)
    for suffix in (".srt", ".vtt"):
        candidate = base.with_suffix(suffix)
        if candidate.is_file():
            return candidate
    return None


def check_subtitles(info: MediaInfo, cfg: GateConfig, zone_bottom_px_ratio: float) -> CheckResult:
    path = _resolve_subtitles(info, cfg)
    if path is None:
        return CheckResult("subtitles", skipped=True, skip_reason="no subtitle file supplied or found")
    if not path.is_file():
        return CheckResult(
            "subtitles",
            [Issue("subs-missing", "error", "subtitle file not found: %s" % path)],
            {"summary": "missing"},
        )
    try:
        cues = parse_subtitles(path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return CheckResult(
            "subtitles",
            [Issue("subs-unreadable", "error", "could not read %s: %s" % (path.name, exc))],
            {"summary": "unreadable"},
        )
    if not cues:
        return CheckResult(
            "subtitles",
            [Issue("subs-empty", "warn", "no cues parsed from %s" % path.name)],
            {"summary": "0 cues", "file": str(path)},
        )

    bottom_end = None
    if cfg.sub_in_bottom_band and zone_bottom_px_ratio:
        bottom_end = info.duration * (1.0 - zone_bottom_px_ratio)

    issues = analyze_subs(
        cues,
        video_duration=info.duration,
        max_cps=cfg.max_cps,
        min_cue_duration=cfg.min_cue_duration,
        max_lines=cfg.max_lines,
        bottom_safe_end=bottom_end,
    )
    total_chars = sum(len(c.plain_text) for c in cues)
    return CheckResult(
        "subtitles",
        issues,
        {
            "file": str(path),
            "cues": len(cues),
            "characters": total_chars,
            "first_cue": round(cues[0].start, 3),
            "last_cue_end": round(max(c.end for c in cues), 3),
            "summary": "%d cues, %d chars" % (len(cues), total_chars),
        },
    )


def check_frames(info: MediaInfo, cfg: GateConfig, outdir: Path) -> CheckResult:
    zone = get_preset(cfg.preset)
    try:
        frameset: FrameSet = extract_frames(
            media_path=Path(info.path),
            duration=info.duration,
            outdir=outdir,
            zone=zone,
            source_width=info.width,
            source_height=info.height,
            count=cfg.frame_count,
            width=cfg.sheet_width,
            font_path=find_font(cfg.font),
            ffmpeg=cfg.ffmpeg,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as a check result, not a crash
        return CheckResult(
            "safe-zone",
            [Issue("frames-failed", "warn", "could not render safe-zone stills: %s" % exc)],
            {"summary": "failed"},
        )

    issues = [Issue("frames-warning", "info", w) for w in frameset.warnings]
    data: Dict[str, Any] = {
        "preset": zone.name,
        "label": zone.label,
        "safe_zone_px": frameset.safe_zone.get("pixels"),
        "frame_count": len(frameset.frames),
        "timestamps": [f["timestamp"] for f in frameset.frames],
        "filter": frameset.filter,
        "summary": "%d stills + sheet" % len(frameset.frames),
    }
    artifacts = [f["path"] for f in frameset.frames]
    if frameset.sheet:
        artifacts.append(frameset.sheet)
    return CheckResult("safe-zone", issues, data, artifacts=artifacts)


def run(path: Path, cfg: Optional[GateConfig] = None) -> Report:
    """Probe a file, run every check, and collect the report."""
    cfg = cfg or GateConfig()
    info = probe(Path(path), ffprobe=cfg.ffprobe)

    checks: List[CheckResult] = [
        check_resolution(info, cfg),
        check_duration(info, cfg),
    ]

    if not info.has_audio:
        checks.append(check_loudness(info, cfg, None))
    elif not cfg.measure_loudness_flag:
        checks.append(CheckResult("loudness", skipped=True, skip_reason="measurement disabled"))
    else:
        try:
            loudness = measure_loudness(
                Path(path), ffmpeg=cfg.ffmpeg, target_lufs=cfg.lufs_target, true_peak=cfg.true_peak_max
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(
                CheckResult(
                    "loudness",
                    [Issue("loudness-failed", "warn", "loudness measurement failed: %s" % exc)],
                    {"summary": "failed"},
                )
            )
        else:
            checks.append(check_loudness(info, cfg, loudness))

    zone = get_preset(cfg.preset)
    checks.append(check_subtitles(info, cfg, zone.bottom))

    if cfg.frames:
        outdir = Path(cfg.frames_dir) if cfg.frames_dir else Path(path).with_suffix("").parent / (Path(path).stem + "_qa")
        checks.append(check_frames(info, cfg, outdir))
    else:
        checks.append(CheckResult("safe-zone", skipped=True, skip_reason="frame extraction disabled"))

    return Report(
        tool="shorts-qa-gate",
        version=__version__,
        path=str(path),
        preset=zone.name,
        checks=checks,
        media=info.to_dict(),
    )
