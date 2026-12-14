from __future__ import annotations

import shutil

import pytest

from shorts_qa_gate.frames import (
    PRESETS,
    extract_frames,
    frame_timestamps,
    get_preset,
    overlay_filter,
    safe_zone_pixels,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def test_preset_lookup():
    assert get_preset("YouTube").name == "youtube"
    assert get_preset("tiktok").bottom > get_preset("youtube").bottom
    with pytest.raises(KeyError):
        get_preset("myspace")


def test_safe_zone_pixels_scale_with_frame():
    zone = get_preset("youtube")
    small = safe_zone_pixels(zone, 540, 960)
    large = safe_zone_pixels(zone, 1080, 1920)
    assert large["top"] == pytest.approx(2 * small["top"], abs=2)
    assert large["safe_width"] == 1080 - large["left"] - large["right"]
    assert large["safe_height"] > 0


def test_overlay_filter_draws_bands_and_safe_box():
    chain = overlay_filter(get_preset("tiktok"), 1080, 1920)
    assert chain.count("drawbox") == 9  # 4 bands x (fill + border) + title-safe box
    assert "0xFF3B30" in chain
    assert "0x32D74B" in chain
    assert "drawtext" not in chain  # no font passed in


def test_overlay_filter_with_font_adds_labels(tmp_path):
    font = tmp_path / "f.ttf"
    font.write_bytes(b"\x00")
    chain = overlay_filter(get_preset("reels"), 540, 960, font_path=str(font))
    assert chain.count("drawtext") == 3
    assert "TOP UI" in chain and "BOTTOM UI" in chain and "RIGHT UI" in chain


def test_frame_timestamps_inside_the_clip():
    stamps = frame_timestamps(20.0, 6)
    assert len(stamps) == 6
    assert stamps == sorted(stamps)
    assert stamps[0] > 0 and stamps[-1] < 20.0


def test_frame_timestamps_short_clip_and_single_frame():
    assert len(frame_timestamps(1.0, 6)) == 6
    assert frame_timestamps(0, 6) == [0.0]
    assert frame_timestamps(10.0, 1) == [5.0]


@needs_ffmpeg
def test_extract_frames_end_to_end(clean_clip, tmp_path):
    zone = get_preset("youtube")
    result = extract_frames(
        media_path=clean_clip,
        duration=20.0,
        outdir=tmp_path / "frames",
        zone=zone,
        source_width=1080,
        source_height=1920,
        count=6,
        width=360,
    )
    assert len(result.frames) == 6
    assert all((tmp_path / "frames" / ("frame_%02d.png" % i)).is_file() for i in range(1, 7))
    assert result.sheet and result.sheet.endswith("contact_sheet.png")
    assert (tmp_path / "frames" / "frames.json").is_file()
    assert result.safe_zone["pixels"]["safe_width"] < 360
