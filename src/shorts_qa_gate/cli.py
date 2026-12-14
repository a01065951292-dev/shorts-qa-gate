"""Command line interface: ``shorts-qa-gate check clip.mp4``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .frames import PRESETS
from .gate import GateConfig, run
from .media import MediaError
from .model import Report
from .render import render, supports_color

__all__ = ["main", "build_parser", "config_from_args"]

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shorts-qa-gate",
        description="Pre-flight QA for vertical short-form video: aspect, duration, loudness, "
        "safe-zone stills, subtitle timing.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="run every check on one or more clips")
    check.add_argument("inputs", nargs="+", metavar="VIDEO", help="video file(s) to inspect")
    check.add_argument("-p", "--preset", default="youtube", choices=sorted(PRESETS), help="platform safe-zone preset")
    check.add_argument("--subs", default="auto", help="subtitle file (.srt/.vtt) or 'auto' to look next to the video")
    check.add_argument("--json", metavar="PATH", help="write the full report as JSON")
    check.add_argument("--frames-dir", metavar="DIR", help="where to write safe-zone stills (per clip)")
    check.add_argument("--no-frames", action="store_true", help="skip still frames and contact sheet")
    check.add_argument("--frame-count", type=int, default=6, help="how many stills to sample")
    check.add_argument("--sheet-width", type=int, default=640, help="width of each still in the contact sheet")
    check.add_argument("--min-duration", type=float, default=15.0, help="shortest acceptable clip, seconds")
    check.add_argument("--max-duration", type=float, default=58.0, help="longest acceptable clip, seconds")
    check.add_argument("--target-width", type=int, default=1080)
    check.add_argument("--target-height", type=int, default=1920)
    check.add_argument("--lufs-target", type=float, default=-14.0)
    check.add_argument("--lufs-warn", type=float, default=1.5, help="deviation that warns, LU")
    check.add_argument("--lufs-fail", type=float, default=3.5, help="deviation that fails, LU")
    check.add_argument("--max-cps", type=float, default=12.0, help="max subtitle reading speed, chars/second")
    check.add_argument("--min-cue-duration", type=float, default=0.6)
    check.add_argument("--max-lines", type=int, default=2, help="max lines per subtitle cue")
    check.add_argument("--no-subs-in-bottom-band", action="store_true", help="do not flag subtitles inside the bottom UI band")
    check.add_argument("--no-loudness", action="store_true", help="skip the LUFS measurement")
    check.add_argument("--font", help="TTF used to label the overlay (auto-detected by default)")
    check.add_argument("--ffmpeg", default="ffmpeg")
    check.add_argument("--ffprobe", default="ffprobe")
    check.add_argument("--strict", action="store_true", help="treat warnings as failures")
    check.add_argument("-q", "--quiet", action="store_true", help="print only the verdict line")
    check.add_argument("--no-color", action="store_true", help="disable ANSI colour")

    presets = sub.add_parser("presets", help="list safe-zone presets and their band sizes")
    presets.add_argument("--size", default="1080x1920", help="frame size to show in pixels")

    return parser


def config_from_args(args: argparse.Namespace) -> GateConfig:
    return GateConfig(
        preset=args.preset,
        target_width=args.target_width,
        target_height=args.target_height,
        min_duration=args.min_duration,
        max_duration=args.max_duration,
        lufs_target=args.lufs_target,
        lufs_warn=args.lufs_warn,
        lufs_fail=args.lufs_fail,
        max_cps=args.max_cps,
        min_cue_duration=args.min_cue_duration,
        max_lines=args.max_lines,
        subtitles=args.subs,
        sub_in_bottom_band=not args.no_subs_in_bottom_band,
        frames=not args.no_frames,
        frame_count=args.frame_count,
        sheet_width=args.sheet_width,
        frames_dir=args.frames_dir,
        font=args.font,
        ffmpeg=args.ffmpeg,
        ffprobe=args.ffprobe,
        measure_loudness_flag=not args.no_loudness,
    )


def _print_presets(size: str) -> int:
    from .frames import get_preset, safe_zone_pixels

    try:
        width, height = (int(x) for x in size.lower().split("x"))
    except ValueError:
        print("--size must look like 1080x1920", file=sys.stderr)
        return EXIT_ERROR
    print("%-9s %-19s %-40s %s" % ("PRESET", "PLATFORM", "UI BANDS (px)", "TITLE-SAFE AREA (px)"))
    for name in sorted(PRESETS):
        zone = get_preset(name)
        px = safe_zone_pixels(zone, width, height)
        bands = "top %d, bottom %d, right %d" % (px["top"], px["bottom"], px["right"])
        if px["left"]:
            bands += ", left %d" % px["left"]
        print(
            "%-9s %-19s %-40s %dx%d (%d%%)"
            % (
                zone.name,
                zone.label,
                bands,
                px["safe_width"],
                px["safe_height"],
                round(100 * px["safe_width"] * px["safe_height"] / float(width * height)),
            )
        )
    return EXIT_PASS


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command in (None, "check") and args.command is None:
        parser.print_help()
        return EXIT_ERROR
    if args.command == "presets":
        return _print_presets(args.size)

    cfg = config_from_args(args)
    color = (not args.no_color) and supports_color(sys.stdout)
    reports: List[Report] = []
    failed_hard = False

    for raw in args.inputs:
        path = Path(raw)
        try:
            report = run(path, cfg)
        except MediaError as exc:
            print("error: %s" % exc, file=sys.stderr)
            failed_hard = True
            continue
        reports.append(report)
        if args.quiet:
            counts = report.counts()
            print("%s  %s  (%d error, %d warn)" % (report.verdict.upper(), path, counts["error"], counts["warn"]))
        else:
            if len(args.inputs) > 1:
                print()
            print(render(report, color=color))

    if args.json and reports:
        payload = reports[0].to_dict() if len(reports) == 1 else {"reports": [r.to_dict() for r in reports]}
        target = Path(args.json)
        if target.parent and str(target.parent) not in ("", "."):
            target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.quiet:
            print("\njson report -> %s" % target)

    if failed_hard and not reports:
        return EXIT_ERROR
    if any(r.verdict == "fail" for r in reports):
        return EXIT_FAIL
    if args.strict and any(r.verdict == "warn" for r in reports):
        return EXIT_FAIL
    return EXIT_PASS


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
