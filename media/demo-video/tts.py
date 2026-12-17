"""Narration: every line of script.json spoken by Kokoro-82M (ONNX), voice af_heart. Writes vo/<id>.wav and vo/durations.json."""
import json
import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

v = np.fromfile("model/af_heart.bin", dtype=np.float32).reshape(-1, 1, 256)
np.savez("model/voices.npz", af_heart=v)
k = Kokoro("model/model.onnx", "model/voices.npz")
out = {}
for scene, lid, text in json.load(open("script.json")):
    a, sr = k.create(text, voice="af_heart", speed=0.97, lang="en-us")
    sf.write(f"vo/{lid}.wav", a, sr)
    out[lid] = round(len(a) / sr, 3)
json.dump(out, open("vo/durations.json", "w"), indent=0)
print("total", round(sum(out.values()), 1), "s")
