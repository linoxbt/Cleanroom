# Cleanroom demo video

The source of the Cleanroom demo video: 3:38 at 1920×1080, 30 fps, narrated, scored and captioned.
Every frame and every sound is generated from the files here, so the video can be changed and rebuilt.
The finished MP4 (about 260 MB) is not committed: GitHub refuses files over 100 MB.

## What it is made of

| Part | Files | How |
|---|---|---|
| Narration | `script.json`, `tts.py`, `vo/` | Kokoro-82M (ONNX build), voice `af_heart`, speed 0.97. `vo/` holds the recorded lines, so a rebuild does not need the model. |
| Timing | `timeline.py` → `timeline.json` | Scene and line start times, from the recorded line lengths. Picture and sound both read it. |
| Picture | `web/index.html`, `web/app.js`, `render.js` | Ten scenes drawn as a pure function of time, rendered frame by frame in headless Chromium and encoded with x264 (CRF 15). |
| Sound | `sound.py` | Effects (whooshes, risers, impacts, typing, warden block, chimes, stamps) and a 92 BPM score, all synthesized; placed on the cue sheet the scenes export; voice compression, ducking, reverb; mastered to -14 LUFS, -1.2 dB peak. |
| Brand | `brand/`, `brand.js` | The Cleanroom mark (SVG, 1024 px PNG) and the 1920×1080 lockup. |

The terminal output shown on screen is real output from `warden.py`, `envelope.py` and `barrier_audit.py`,
run on demo data. The room messages and "Product A / Product B" are illustrative.

## The room recording (required)

The event rules disqualify a video without the BAND Desktop room recording. Scene 06 (2:05 to 2:39)
holds a frame for it, labelled as a placeholder until the recording is in:

```
./insert_room.sh room-recording.mp4 [clip-start-seconds] [clip-length-seconds] [out.mp4]
```

The chosen part of the recording is sped up or slowed to fill the 33-second slot, fitted into the
window and faded with the scene. The narration and music are not changed.

## Rebuilding

Needs Python 3, Node 18+, ffmpeg and Playwright's Chromium.

```
./build.sh            # picture, sound and the final cleanroom_demo.mp4 (about 15 minutes on 4 cores)
./build.sh --voice    # also re-record the narration after editing script.json
```

Fonts (Inter, JetBrains Mono, Space Grotesk) are installed from npm under the SIL Open Font License.
