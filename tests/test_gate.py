from __future__ import annotations

import shutil

import pytest

from shorts_qa_gate.gate import (
    GateConfig,
    check_duration,
    check_loudness,
    check_resolution,
    check_subtitles,
    run,
)
from shorts_qa_gate.loudness import Loudness
from shorts_qa_gate.media import MediaInfo

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def make_info(**overrides) -> MediaInfo:
    base = dict(
        path="clip.mp4",
        width=1080,
        height=1920,
        duration=22.0,
        has_audio=True,
        video_codec="h264",
        audio_codec="aac",
        fps=30.0,
    )
    base.update(overrides)
    return MediaInfo(**base)


def codes(result):
    return {i.code for i in result.issues}


def test_resolution_pass():
    result = check_resolution(make_info(), GateConfig())
    assert result.status == "pass"
    assert result.summary.startswith("1080x1920")


def test_resolution_landscape_fails():
    result = check_resolution(make_info(width=1920, height=1080), GateConfig())
    assert result.status == "fail"
    assert "resolution-landscape" in codes(result)


def test_resolution_non_9_16_fails():
    result = check_resolution(make_info(width=1080, height=1080), GateConfig())
    assert result.status == "fail"
    assert "resolution-aspect" in codes(result)


def test_resolution_small_but_correct_ratio_warns():
    result = check_resolution(make_info(width=720, height=1280), GateConfig())
    assert result.status == "warn"
    assert "resolution-below-target" in codes(result)


def test_duration_window():
    cfg = GateConfig()
    assert check_duration(make_info(duration=22.0), cfg).status == "pass"
    assert "duration-too-short" in codes(check_duration(make_info(duration=9.0), cfg))
    assert "duration-too-long" in codes(check_duration(make_info(duration=61.0), cfg))
    assert check_duration(make_info(duration=57.5), cfg).status == "pass"  # info only


def test_duration_near_limit_is_info_only():
    result = check_duration(make_info(duration=57.6), GateConfig())
    assert result.status == "pass"
    assert "duration-near-limit" in codes(result)


def test_loudness_on_target_passes():
    stats = Loudness(-13.9, -1.4, 5.0, -24.0)
    assert check_loudness(make_info(), GateConfig(), stats).status == "pass"


def test_loudness_off_target_warns_and_fails():
    cfg = GateConfig()
    warn = check_loudness(make_info(), cfg, Loudness(-16.5, -2.0, 5.0, -26.0))
    assert warn.status == "warn"
    assert "loudness-off-target" in codes(warn)
    fail = check_loudness(make_info(), cfg, Loudness(-20.0, -2.0, 5.0, -30.0))
    assert fail.status == "fail"
    assert "loudness-far" in codes(fail)


def test_loudness_true_peak_warns():
    result = check_loudness(make_info(), GateConfig(), Loudness(-14.0, -0.2, 5.0, -24.0))
    assert "true-peak-high" in codes(result)


def test_silent_video_warns():
    result = check_loudness(make_info(has_audio=False), GateConfig(), None)
    assert result.status == "warn"
    assert "audio-missing" in codes(result)


def test_subtitles_skipped_when_absent():
    result = check_subtitles(make_info(), GateConfig(subtitles="auto"), 0.18)
    assert result.status == "skip"


def test_subtitles_found_next_to_video(tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"")
    (tmp_path / "clip.srt").write_text(
        "1\n00:00:01,000 --> 00:00:03,000\n안녕하세요\n", encoding="utf-8"
    )
    result = check_subtitles(make_info(path=str(video)), GateConfig(subtitles="auto"), 0.18)
    assert result.status == "pass"
    assert result.data["cues"] == 1


def test_subtitles_overlap_reported(tmp_path):
    srt = tmp_path / "c.srt"
    srt.write_text(
        "1\n00:00:01,000 --> 00:00:04,000\n첫 자막\n\n2\n00:00:03,000 --> 00:00:05,000\n둘째 자막\n",
        encoding="utf-8",
    )
    result = check_subtitles(make_info(), GateConfig(subtitles=str(srt)), 0.18)
    assert result.status == "fail"
    assert "sub-overlap" in codes(result)


def test_subtitles_missing_file(tmp_path):
    result = check_subtitles(make_info(), GateConfig(subtitles=str(tmp_path / "nope.srt")), 0.18)
    assert result.status == "fail"
    assert "subs-missing" in codes(result)


@needs_ffmpeg
def test_run_clean_clip_passes(clean_clip, tmp_path):
    cfg = GateConfig(frames_dir=str(tmp_path / "frames"), sheet_width=320, measure_loudness_flag=True)
    report = run(clean_clip, cfg)
    assert report.verdict == "pass", [i.message for i in report.issues()]
    names = [c.name for c in report.checks]
    assert names == ["resolution", "duration", "loudness", "subtitles", "safe-zone"]


@needs_ffmpeg
def test_run_bad_clip_fails(bad_clip, tmp_path):
    cfg = GateConfig(frames_dir=str(tmp_path / "frames"), sheet_width=240)
    report = run(bad_clip, cfg)
    assert report.verdict == "fail"
    assert report.counts()["error"] >= 2


@needs_ffmpeg
def test_report_json_roundtrip(clean_clip, tmp_path):
    import json

    report = run(clean_clip, GateConfig(frames=False))
    payload = json.loads(report.to_json())
    assert payload["verdict"] == "pass"
    assert payload["media"]["width"] == 1080
    assert len(payload["checks"]) == 5
