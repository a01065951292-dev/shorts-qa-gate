#!/usr/bin/env bash
# Build a throwaway 9:16 clip so you can try the gate without hunting for footage.
# Requires FFmpeg. Usage: ./examples/make_demo_clip.sh [outdir]
set -euo pipefail

OUT="${1:-demo}"
mkdir -p "$OUT"

ffmpeg -nostdin -hide_banner -loglevel error -y \
  -f lavfi -i "testsrc2=size=1080x1920:rate=30:duration=20" \
  -f lavfi -i "sine=frequency=300:sample_rate=48000:duration=20" \
  -c:v libx264 -preset ultrafast -pix_fmt yuv420p \
  -c:a aac -b:a 128k -shortest "$OUT/raw.mp4"

# Two-pass loudness normalisation to -14 LUFS (what the gate wants to see).
stats=$(ffmpeg -nostdin -hide_banner -nostats -i "$OUT/raw.mp4" -map 0:a:0 \
  -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 |
  python3 -c 'import json,re,sys; b=re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", sys.stdin.read(), re.S); d=json.loads(b[-1]); print(d["input_i"], d["input_tp"], d["input_lra"], d["input_thresh"], d["target_offset"])')
read -r i tp lra thresh offset <<<"$stats"

ffmpeg -nostdin -hide_banner -loglevel error -y -i "$OUT/raw.mp4" -c:v copy \
  -af "loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:measured_I=$i:measured_TP=$tp:measured_LRA=$lra:measured_thresh=$thresh:offset=$offset" \
  -ar 48000 "$OUT/demo.mp4"
rm -f "$OUT/raw.mp4"

cat > "$OUT/demo.srt" <<'SRT'
1
00:00:00,600 --> 00:00:03,200
첫 번째 자막

2
00:00:03,400 --> 00:00:06,800
두 번째 자막

3
00:00:07,000 --> 00:00:10,000
세 번째 자막
SRT

echo "wrote $OUT/demo.mp4 and $OUT/demo.srt"
echo "now run: shorts-qa-gate check $OUT/demo.mp4"
