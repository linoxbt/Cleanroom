#!/usr/bin/env bash
# Put the BAND room recording into the room frame of the demo (scene "06 THE ROOM").
# Usage: ./insert_room.sh <room-recording.mp4> [clip-start-seconds] [clip-length-seconds] [out.mp4]
# The chosen clip (default: the whole recording) is sped up or slowed to fill the 33-second slot,
# scaled into the window, and faded in and out with the scene. Narration and music are untouched.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
src="$1"; ss="${2:-0}"
len="${3:-$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$src")}"
out="${4:-$here/cleanroom_demo_with_room.mp4}"
# room scene 124.70-159.46 s; the recording shows from 125.7 to 158.8 s
X=355; Y=150; W=1210; H=680; T0=125.7; SLOT=33.1
speed=$(python3 -c "print(${len}/${SLOT})")
echo "clip ${ss}s + ${len}s -> ${SLOT}s slot (x${speed})"
ffmpeg -y -loglevel error -stats -i "$here/cleanroom_demo.mp4" -ss "$ss" -t "$len" -i "$src" -filter_complex "
 [1:v]setpts=(PTS-STARTPTS)/${speed},fps=30,scale=${W}:${H}:force_original_aspect_ratio=decrease,
  pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2:color=0x070c17,format=yuva420p,
  fade=t=in:st=0:d=0.5:alpha=1,fade=t=out:st=$(python3 -c "print(${SLOT}-0.5)"):d=0.5:alpha=1,
  setpts=PTS+${T0}/TB[room];
 [0:v][room]overlay=${X}:${Y}:eof_action=pass:enable='between(t,${T0},${T0}+${SLOT})'[v]" \
 -map "[v]" -map 0:a -c:v libx264 -preset medium -crf 15 -pix_fmt yuv420p -c:a copy -movflags +faststart "$out"
echo "wrote $out"
