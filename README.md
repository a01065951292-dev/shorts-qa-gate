# shorts-qa-gate

**Pre-flight QA for vertical short-form video.** One command checks a clip against the
things that actually decide whether a Short / Reel / TikTok performs: aspect ratio,
length, loudness, whether your text sits under the platform's UI, and whether the
subtitles overlap or flash past.

```
$ shorts-qa-gate check out/final.mp4 --subs out/final.srt
shorts-qa-gate 0.1.0  2026-12-15T00:10:12+09:00
input   out/final.mp4
        1080x1920, 20.00s, 30.0 fps, h264/aac, 37 MB
preset  youtube (YouTube Shorts)

PASS  resolution  1080x1920 (0.562:1)
PASS  duration    20.00s (15–58s)
PASS  loudness    -13.9 LUFS (+0.1 vs -14.0)
PASS  subtitles   6 cues, 84 chars
PASS  safe-zone   6 stills + sheet

artifacts
  out/final_qa/frame_01.png
  ...
  out/final_qa/contact_sheet.png

verdict  PASS  (0 error(s), 0 warning(s))
```

Exit code `1` means "do not upload yet", so the same check runs in CI or a pre-render
hook without anyone reading the output.

- **No Python dependencies.** FFmpeg (with `ffprobe`) is the only requirement.
- **Nothing leaves your machine.** No API keys, no upload, no telemetry.
- **Python 3.10+**, Linux / macOS / Windows.

---

## Install

```bash
# FFmpeg is required
brew install ffmpeg            # macOS
sudo apt install ffmpeg        # Debian/Ubuntu
winget install Gyan.FFmpeg     # Windows

pipx install shorts-qa-gate    # or: pip install shorts-qa-gate
```

From a checkout:

```bash
git clone https://github.com/<you>/shorts-qa-gate.git
cd shorts-qa-gate
pip install -e .
```

## Quick start

```bash
shorts-qa-gate check final.mp4
shorts-qa-gate check final.mp4 --subs captions.srt --json qa.json
shorts-qa-gate check ep01.mp4 ep02.mp4 ep03.mp4        # batch, exit 1 if any clip fails
shorts-qa-gate check final.mp4 --preset tiktok --frame-count 8
shorts-qa-gate presets                                  # safe-zone numbers per platform
```

`--subs` defaults to `auto`, which looks for `final.srt` / `final.vtt` next to the
video — the usual CapCut / Premiere export layout.

## What it checks

| Check | Severity | Rule (defaults) |
| --- | --- | --- |
| `resolution` | error | 9:16 within 1%, portrait. Landscape output is an error. |
| `resolution-below-target` | warn | correct ratio but not 1080x1920 (uploaded upscales lose detail) |
| `resolution-odd-dimensions` | warn | odd width/height breaks `yuv420p` encoders |
| `duration` | error | must sit inside 15–58 s (`--min-duration`, `--max-duration`) |
| `duration-near-limit` | info | within 2 s of either bound |
| `loudness` | error / warn | measured integrated LUFS vs `-14`; >1.5 LU off warns, >3.5 LU fails |
| `true-peak-high` | warn | true peak above `-1.0 dBTP` (AAC overshoot) |
| `audio-missing` | warn | no audio stream at all |
| `subtitles` | error / warn | cue overlap, zero-length cue, unreadable reading speed, >2 lines, cue past the end, cue inside the bottom UI band |
| `safe-zone` | always pass | renders 6 stills plus a contact sheet with the platform's UI bands burned in |

All thresholds are flags, so a channel with different rules can encode them in CI.
`--strict` turns warnings into a non-zero exit for teams that want a hard gate.

### Subtitle checks

Reading speed is counted on non-space characters (Korean and other CJK text are
dense per glyph), default `--max-cps 12`. A cue that overlaps the next one is always
an error: platforms render both, and the second one covers the first.

### Safe zones

Each still is drawn at `--sheet-width` (640 px by default) with the platform's UI
bands in red and the remaining title-safe rectangle in green:

| preset | UI bands at 1080x1920 | title-safe |
| --- | --- | --- |
| `youtube` — YouTube Shorts | 144 top / 326 bottom / 151 right / 32 left | 897x1450 (63%) |
| `tiktok` — TikTok | 182 top / 422 bottom / 151 right / 32 left | 897x1316 (57%) |
| `reels` — Instagram Reels | 173 top / 384 bottom / 151 right / 32 left | 897x1363 (59%) |
| `generic` — any 9:16 | 154 top / 346 bottom / 130 right / 32 left | 918x1420 (63%) |

The numbers are deliberately conservative: the UI shifts with app version, font
size and device, and it is cheaper to keep a caption 20 px too far inside than to
have a like button sit on your price tag. Override a preset in code with
`safe_zone_pixels()` / `overlay_filter()` if your channel needs different bands.

Output layout:

```
final_qa/
├── frame_01.png … frame_06.png   # stills with the overlay, timestamped
├── contact_sheet.png             # all stills tiled (3 columns)
└── frames.json                   # timestamps, exact filter graph, safe-zone pixels
```

## Options worth knowing

```
-p, --preset {youtube,tiktok,reels,generic}   safe-zone preset
--subs PATH|auto                              subtitle file
--json PATH                                   machine readable report
--frames-dir DIR                              where stills go (default: <video>_qa/)
--no-frames                                   skip stills (fast mode)
--frame-count N                               stills to sample (default 6)
--sheet-width N                               still width in px (default 640)
--min-duration / --max-duration SECONDS
--lufs-target / --lufs-warn / --lufs-fail
--max-cps N  --min-cue-duration S  --max-lines N
--no-subs-in-bottom-band                      do not flag subtitles in the UI band
--strict                                      warnings fail the run
-q, --quiet                                   one verdict line per clip
```

Run `shorts-qa-gate check -h` for the full list.

## In CI

```yaml
- name: QA the render
  run: |
    sudo apt-get install -y ffmpeg
    pip install shorts-qa-gate
    shorts-qa-gate check build/final.mp4 --subs build/final.srt --json qa/report.json
```

```yaml
# pre-commit style hook in package.json / Makefile
qa:
	shorts-qa-gate check out/*.mp4 --json out/qa/report.json
```

## JSON report

```json
{
  "tool": "shorts-qa-gate",
  "version": "0.1.0",
  "generated_at": "2026-12-15T00:10:12+09:00",
  "input": "out/final.mp4",
  "preset": "youtube",
  "verdict": "warn",
  "counts": { "error": 0, "warn": 1, "info": 0 },
  "media": { "width": 1080, "height": 1920, "duration": 20.0, "fps": 30.0, "has_audio": true, "...": "..." },
  "checks": [
    {
      "name": "loudness",
      "status": "warn",
      "issues": [
        { "code": "loudness-off-target", "severity": "warn",
          "message": "-12.0 LUFS is 2.0 LU from target -14.0",
          "hint": "platforms normalise on playback; a quiet master gets pumped up" }
      ],
      "data": { "integrated_lufs": -12.0, "delta_lu": 2.0 }
    }
  ]
}
```

`status` is `pass` / `warn` / `fail` / `skip`; every `code` is stable, so dashboards
can key on it.

## Exit codes

| code | meaning |
| --- | --- |
| 0 | pass, or warnings only (unless `--strict`) |
| 1 | at least one error, or a warning under `--strict` |
| 2 | usage error, missing file, or FFmpeg unavailable |

## Library use

```python
from shorts_qa_gate import GateConfig, run

report = run("final.mp4", GateConfig(preset="tiktok", min_duration=12))
print(report.verdict)
for issue in report.issues():
    print(issue.severity, issue.code, issue.message)
```

Individual pieces are importable too: `shorts_qa_gate.media.probe`,
`shorts_qa_gate.loudness.measure`, `shorts_qa_gate.subs.parse_subtitles`,
`shorts_qa_gate.subs.analyze`, `shorts_qa_gate.frames.extract_frames`.

## Limitations

- Loudness is EBU R128 integrated LUFS, not the platform's exact normaliser. A clip
  at -14 LUFS measures the same on every platform; whether a platform leaves it
  alone depends on their current policy.
- Safe-zone geometry is an approximation of the current UIs, not an official spec.
- Subtitle reading speed is a heuristic; `--max-cps` tunes it per language.
- The tool reads, it never re-encodes. Fix the master, re-run, ship.

## Development

```bash
pip install -e ".[dev]"
pytest            # 60 tests, media fixtures are generated with ffmpeg
```

Tests that need FFmpeg skip cleanly when it is absent.

## License

MIT — see [LICENSE](LICENSE).
