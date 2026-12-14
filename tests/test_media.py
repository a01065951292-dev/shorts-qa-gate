from __future__ import annotations

import pytest

from shorts_qa_gate.media import MediaError, parse_ffprobe

PORTRAIT = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1080,
            "height": 1920,
            "avg_frame_rate": "30000/1001",
        },
        {"codec_type": "audio", "codec_name": "aac"},
    ],
    "format": {"duration": "21.345", "size": "5123456"},
}

LANDSCAPE_ROTATED = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "hevc",
            "width": 1920,
            "height": 1080,
            "r_frame_rate": "30/1",
            "side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}],
        }
    ],
    "format": {"duration": "30.0"},
}

SILENT = {"streams": [{"codec_type": "video", "width": 720, "height": 1280}], "format": {}}


def test_portrait_metadata():
    info = parse_ffprobe(__import__("json").dumps(PORTRAIT), "a.mp4")
    assert (info.width, info.height) == (1080, 1920)
    assert info.duration == pytest.approx(21.345)
    assert info.has_audio is True
    assert info.fps == pytest.approx(29.97)
    assert info.aspect_ratio == pytest.approx(0.5625)
    assert info.size_bytes == 5123456


def test_rotation_swaps_dimensions():
    info = parse_ffprobe(__import__("json").dumps(LANDSCAPE_ROTATED), "b.mp4")
    assert (info.width, info.height) == (1080, 1920)
    assert info.rotation == 270


def test_missing_duration_is_zero_and_no_audio():
    info = parse_ffprobe(__import__("json").dumps(SILENT), "c.mp4")
    assert info.duration == 0.0
    assert info.has_audio is False
    assert info.fps is None


def test_no_video_stream_raises():
    with pytest.raises(MediaError):
        parse_ffprobe('{"streams": [{"codec_type": "audio"}], "format": {}}', "d.mp3")


def test_bad_json_raises():
    with pytest.raises(MediaError):
        parse_ffprobe("not json", "e.mp4")
