from __future__ import annotations

import pytest

from shorts_qa_gate.subs import (
    Cue,
    analyze,
    chars_per_second,
    detect_format,
    parse_srt,
    parse_subtitles,
    parse_timestamp,
    parse_vtt,
)

SRT = """1
00:00:00,500 --> 00:00:02,000
첫 번째 자막입니다

2
00:00:02,500 --> 00:00:05,000
두 번째 자막

3
00:00:06,000 --> 00:00:08,000
세 번째
두 줄입니다
"""

VTT = """WEBVTT

NOTE made by hand

intro
00:00.500 --> 00:02.000 align:start position:10%
첫 번째 자막입니다

00:02.500 --> 00:05.000
두 번째 자막
"""


def test_parse_timestamp_variants():
    assert parse_timestamp("00:00:01,500") == 1.5
    assert parse_timestamp("01:02,250") == 62.25
    assert parse_timestamp("1:02:03.5") == 3723.5


def test_parse_srt_basic():
    cues = parse_srt(SRT)
    assert [c.index for c in cues] == [1, 2, 3]
    assert cues[0].start == pytest.approx(0.5)
    assert cues[0].text == "첫 번째 자막입니다"
    assert cues[2].line_count == 2


def test_parse_srt_handles_crlf_and_bom():
    cues = parse_srt("\ufeff" + SRT.replace("\n", "\r\n"))
    assert len(cues) == 3


def test_parse_srt_without_index_numbers():
    text = "00:00:01,000 --> 00:00:02,000\n한 줄\n\n00:00:03,000 --> 00:00:04,000\n다음\n"
    cues = parse_srt(text)
    assert len(cues) == 2
    assert cues[0].start == pytest.approx(1.0)


def test_parse_srt_ignores_malformed_blocks():
    text = "1\n00:00:01,000 --> 00:00:02,000\nok\n\nnot a cue at all\n\n"
    assert len(parse_srt(text)) == 1


def test_parse_vtt_header_notes_and_settings():
    cues = parse_vtt(VTT)
    assert len(cues) == 2
    assert cues[0].text == "첫 번째 자막입니다"
    assert cues[0].start == pytest.approx(0.5)
    assert cues[1].start == pytest.approx(2.5)


def test_detect_format():
    assert detect_format("a.vtt") == "vtt"
    assert detect_format("a.srt") == "srt"
    assert detect_format("a.txt", "WEBVTT\n\n00:01.000 --> 00:02.000\nhi") == "vtt"


def test_parse_subtitles_reads_file(tmp_path):
    path = tmp_path / "ko.vtt"
    path.write_text(VTT, encoding="utf-8")
    assert len(parse_subtitles(path)) == 2


def test_plain_text_strips_markup_and_speaker():
    cue = Cue(1, 0.0, 1.0, "<i>지수</i>: 안녕하세요", 1)
    assert cue.plain_text == "안녕하세요"


def test_chars_per_second_ignores_whitespace():
    cue = Cue(1, 0.0, 2.0, "가 나 다 라", 1)
    assert chars_per_second(cue) == pytest.approx(2.0)


def test_overlap_is_an_error():
    cues = [Cue(1, 0.0, 2.0, "a", 1), Cue(2, 1.5, 3.0, "b", 5)]
    issues = analyze(cues)
    overlap = [i for i in issues if i.code == "sub-overlap"]
    assert len(overlap) == 1
    assert overlap[0].severity == "error"
    assert "0.50s" in overlap[0].message


def test_clean_cues_produce_no_issues():
    cues = [Cue(1, 0.0, 1.0, "짧은 문장", 1), Cue(2, 1.2, 2.4, "다음 문장", 5)]
    assert analyze(cues) == []


def test_negative_duration_and_short_cue():
    cues = [Cue(1, 2.0, 1.0, "거꾸로", 1), Cue(2, 2.5, 2.8, "짧음", 5)]
    codes = {i.code for i in analyze(cues)}
    assert "sub-negative-duration" in codes
    assert "sub-cue-too-short" in codes


def test_reading_speed_warns():
    long_text = "가" * 60
    cues = [Cue(1, 0.0, 1.0, long_text, 1)]
    issues = analyze(cues, max_cps=12.0)
    assert [i.code for i in issues] == ["sub-reading-speed"]


def test_too_many_lines():
    cues = [Cue(1, 0.0, 3.0, "하나\n둘\n셋", 1)]
    assert "sub-too-many-lines" in {i.code for i in analyze(cues)}


def test_cue_past_video_end():
    cues = [Cue(1, 9.0, 12.0, "끝", 1)]
    codes = {i.code for i in analyze(cues, video_duration=10.0)}
    assert "sub-past-video-end" in codes
    cues = [Cue(1, 11.0, 12.0, "끝", 1)]
    codes = {i.code for i in analyze(cues, video_duration=10.0)}
    assert "sub-after-video-end" in codes


def test_bottom_band_flag():
    cues = [Cue(1, 0.0, 1.0, "위", 1), Cue(2, 8.0, 9.0, "아래", 5)]
    codes = {i.code for i in analyze(cues, video_duration=10.0, bottom_safe_end=7.5)}
    assert "sub-in-bottom-ui" in codes


def test_empty_cue_warns():
    assert "sub-empty-cue" in {i.code for i in analyze([Cue(1, 0.0, 1.0, "   ", 1)])}
