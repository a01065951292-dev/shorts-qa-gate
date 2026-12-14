from __future__ import annotations

import json
import shutil

import pytest

from shorts_qa_gate.cli import EXIT_ERROR, EXIT_FAIL, EXIT_PASS, main

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def test_version_exits_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "shorts-qa-gate" in capsys.readouterr().out


def test_presets_table(capsys):
    assert main(["presets"]) == EXIT_PASS
    out = capsys.readouterr().out
    for line in ("youtube", "tiktok", "reels"):
        assert line in out


def test_presets_bad_size(capsys):
    assert main(["presets", "--size", "huge"]) == EXIT_ERROR


def test_missing_input_file(tmp_path, capsys):
    assert main(["check", str(tmp_path / "nope.mp4")]) == EXIT_ERROR
    assert "no such file" in capsys.readouterr().err


def test_no_subcommand_prints_help(capsys):
    assert main([]) == EXIT_ERROR
    assert "usage" in capsys.readouterr().out.lower()


@needs_ffmpeg
def test_check_writes_json_and_artifacts(clean_clip, tmp_path, capsys):
    out_json = tmp_path / "report.json"
    frames = tmp_path / "frames"
    code = main(
        [
            "check", str(clean_clip),
            "--json", str(out_json),
            "--frames-dir", str(frames),
            "--frame-count", "3",
            "--sheet-width", "240",
        ]
    )
    assert code == EXIT_PASS, capsys.readouterr().out
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["verdict"] == "pass"
    assert payload["preset"] == "youtube"
    assert (frames / "contact_sheet.png").is_file()


@needs_ffmpeg
def test_quiet_mode_prints_one_line(clean_clip, tmp_path, capsys):
    code = main(["check", str(clean_clip), "--no-frames", "--no-loudness", "-q"])
    out = capsys.readouterr().out.strip()
    assert code == EXIT_PASS
    assert len(out.splitlines()) == 1
    assert out.startswith("PASS")


@needs_ffmpeg
def test_warning_only_run_passes_unless_strict(clean_clip, tmp_path, tmp_path_factory):
    subs = tmp_path / "short_cue.srt"
    subs.write_text("1\n00:00:01,000 --> 00:00:01,200\n짧음\n", encoding="utf-8")
    args = ["check", str(clean_clip), "--no-frames", "--no-loudness", "--subs", str(subs)]
    assert main(args) == EXIT_PASS
    assert main(args + ["--strict"]) == EXIT_FAIL


@needs_ffmpeg
def test_bad_clip_fails(bad_clip, capsys):
    code = main(["check", str(bad_clip), "--no-frames"])
    out = capsys.readouterr().out
    assert code == EXIT_FAIL
    assert "FAIL" in out
    assert "resolution" in out
