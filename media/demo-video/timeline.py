"""Scene and voice timing for the Cleanroom demo. Everything else (visuals, SFX, music) reads timeline.json."""
import json
dur = json.load(open("vo/durations.json"))
script = json.load(open("script.json"))
# scene: (lead-in, gap between lines, tail after last line, minimum length)
plan = {"open": (1.0, 0.7, 5.2, 12), "problem": (0.9, 0.9, 1.6, 0), "band": (0.9, 0.7, 2.0, 0),
        "wall": (0.9, 0.6, 2.2, 0), "ticket": (0.9, 1.3, 2.2, 0), "sealed": (0.9, 0.8, 2.0, 0),
        "room": (1.6, 1.5, 17.0, 0), "audit": (0.9, 1.1, 2.2, 0), "proof": (0.9, 0.8, 2.4, 0),
        "close": (0.9, 1.4, 6.5, 0)}
order = list(plan)
t, scenes, lines = 0.0, [], []
for name in order:
    lead, gap, tail, mn = plan[name]
    start, cur = t, t + lead
    for sc, lid, text in script:
        if sc != name:
            continue
        g = 0.6 if lid == "L23" else gap
        lines.append({"id": lid, "scene": name, "start": round(cur, 3), "dur": dur[lid], "text": text})
        cur += dur[lid] + g
    end = max(cur - g + tail, start + mn)
    scenes.append({"name": name, "start": round(start, 3), "end": round(end, 3)})
    t = end
json.dump({"fps": 30, "total": round(t, 3), "scenes": scenes, "lines": lines}, open("timeline.json", "w"), indent=1)
for s in scenes:
    print(f"{s['name']:8s} {s['start']:7.2f} -> {s['end']:7.2f} ({s['end']-s['start']:5.1f}s)")
print("total", round(t, 2))
