#!/usr/bin/env bash
# Rebuild the Cleanroom demo video from source. Needs python3, node 18+, ffmpeg and Playwright's Chromium.
#   ./build.sh            render picture, sound and the final cleanroom_demo.mp4
#   ./build.sh --voice    also re-record the narration (downloads the Kokoro-82M model, ~330 MB)
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x tts/bin/python ]; then
  python3 -m venv tts
  tts/bin/pip install -q kokoro-onnx soundfile numpy scipy pyloudnorm
fi
if [ "${1:-}" = "--voice" ]; then
  mkdir -p model
  hf=https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main
  [ -f model/model.onnx ] || curl -sSfL -o model/model.onnx "$hf/onnx/model.onnx"
  [ -f model/af_heart.bin ] || curl -sSfL -o model/af_heart.bin "$hf/voices/af_heart.bin"
  tts/bin/python tts.py
fi
( cd web && npm install --silent && mkdir -p fonts &&
  cp node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2 fonts/inter.woff2 &&
  cp node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2 fonts/mono.woff2 &&
  cp node_modules/@fontsource-variable/space-grotesk/files/space-grotesk-latin-wght-normal.woff2 fonts/grotesk.woff2 )
python3 timeline.py
(echo -n "window.TL = "; cat timeline.json; echo ";") > web/timeline.js
node render.js cues
N=$(python3 -c "import json,math; print(math.ceil(json.load(open('timeline.json'))['total']*30))")
mkdir -p segs
A=$((N / 3)); B=$((2 * N / 3))
node render.js frames 0 "$A" segs/s1.mp4 & node render.js frames "$A" "$B" segs/s2.mp4 & node render.js frames "$B" "$N" segs/s3.mp4 & wait
printf "file 's1.mp4'\nfile 's2.mp4'\nfile 's3.mp4'\n" > segs/list.txt
ffmpeg -y -loglevel error -f concat -safe 0 -i segs/list.txt -c copy video_only.mp4
tts/bin/python sound.py
DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 video_only.mp4)
ffmpeg -y -loglevel error -i video_only.mp4 -i mix.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 320k -ar 48000 -t "$DUR" -movflags +faststart cleanroom_demo.mp4
echo "wrote $(pwd)/cleanroom_demo.mp4"
