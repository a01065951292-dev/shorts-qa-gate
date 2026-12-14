from __future__ import annotations

import pytest

from shorts_qa_gate.loudness import parse_loudnorm_output

STDERR = """
[Parsed_loudnorm_0 @ 0x7f8] 
{
	"input_i" : "-13.82",
	"input_tp" : "-1.20",
	"input_lra" : "4.30",
	"input_thresh" : "-24.10",
	"output_i" : "-13.99",
	"output_tp" : "-1.50",
	"output_lra" : "4.10",
	"output_thresh" : "-24.30",
	"normalization_type" : "dynamic",
	"target_offset" : "0.02"
}
"""


def test_parse_measurement():
    stats = parse_loudnorm_output(STDERR)
    assert stats.integrated_lufs == pytest.approx(-13.82)
    assert stats.true_peak_dbtp == pytest.approx(-1.2)
    assert stats.loudness_range_lu == pytest.approx(4.3)
    assert stats.threshold_lufs == pytest.approx(-24.1)


def test_silence_reports_no_value():
    stderr = '{\n "input_i" : "-inf",\n "input_tp" : "-inf",\n "input_lra" : "0.00",\n "input_thresh" : "-inf"\n}'
    stats = parse_loudnorm_output(stderr)
    assert stats.integrated_lufs is None
    assert stats.true_peak_dbtp is None
    assert stats.loudness_range_lu == pytest.approx(0.0)


def test_missing_block_returns_empty_measurement():
    stats = parse_loudnorm_output("no json here")
    assert stats.integrated_lufs is None


def test_broken_json_returns_empty_measurement():
    stats = parse_loudnorm_output('{"input_i": "-14.0",')
    assert stats.integrated_lufs is None
