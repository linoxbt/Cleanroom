#!/usr/bin/env python3
"""opencode_usage.py: tokens per model from OpenCode's own database, as a usage.json.

    opencode_usage.py --out <submission repo>/usage.json [--workspace /factory ...]
                      [--db ~/.local/share/opencode/opencode.db] [--since ISO] [--until ISO]
                      [--exclude-session ID ...]

The event's `harness usage` reads only Claude Code and Codex session logs, so OpenCode seats
are missing from the usage.json it writes. This script writes the same shape from OpenCode's
database: model ids, token counts, session counts and times, never a transcript.

    {"workspace": ..., "sessions": N, "harness": "OpenCode",
     "models": {"<provider>/<model>": {"input", "cache_write", "cache_read", "output",
                                       "first", "last", "sessions", "reasoning", "cost_usd"}}}

A model key is "<provider>/<model>", as an OpenCode config and a mandate's Model: line name it.
Reasoning tokens are billed as output, so "output" includes them; "reasoning" repeats them
for reference. An assistant message counts when its working folder is inside one of the
--workspace folders (default /factory), and, with --since/--until, when it was created in
that window. Use the window to keep practice runs out of the submitted run's numbers.

Exit codes: 0 written, 1 nothing matched, 3 usage/IO error.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import cleanroom_common as cc

DEFAULT_DB = Path.home() / ".local" / "share" / "opencode" / "opencode.db"
FIELDS = ("input", "cache_write", "cache_read", "output")


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def _ms(text: str) -> int:
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise cc.CliError(f"not an ISO time: {text!r}") from exc
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return int(stamp.timestamp() * 1000)


def _inside(path: str, roots: list[str]) -> bool:
    return any(path == r or path.startswith(r.rstrip("/") + "/") for r in roots)


def collect(db: Path, roots: list[str], since: int | None = None, until: int | None = None,
            exclude: set[str] | None = None) -> dict:
    """The usage.json document for every matching assistant message in `db`."""
    if not db.is_file():
        raise cc.CliError(f"no OpenCode database at {db}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute("select session_id, time_created, data from message").fetchall()
    finally:
        con.close()
    models: dict[str, dict] = {}
    per_model_sessions: dict[str, set] = {}
    sessions: set[str] = set()
    for session_id, created, raw in rows:
        if session_id in (exclude or set()):
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if data.get("role") != "assistant" or not data.get("modelID"):
            continue
        where = (data.get("path") or {}).get("cwd") or (data.get("path") or {}).get("root") or ""
        at = int((data.get("time") or {}).get("created") or created or 0)
        if not _inside(where, roots) or (since and at < since) or (until and at > until):
            continue
        tokens = data.get("tokens") or {}
        cache = tokens.get("cache") or {}
        reasoning = int(tokens.get("reasoning") or 0)
        add = {"input": int(tokens.get("input") or 0), "cache_write": int(cache.get("write") or 0),
               "cache_read": int(cache.get("read") or 0),
               "output": int(tokens.get("output") or 0) + reasoning}
        if not any(add.values()):
            continue  # a failed call: nothing was billed
        key = f"{data.get('providerID')}/{data['modelID']}" if data.get("providerID") else data["modelID"]
        entry = models.setdefault(key, {**dict.fromkeys(FIELDS, 0), "first": at, "last": at,
                                        "reasoning": 0, "cost_usd": 0.0})
        for field in FIELDS:
            entry[field] += add[field]
        entry["reasoning"] += reasoning
        entry["cost_usd"] += float(data.get("cost") or 0)
        entry["first"], entry["last"] = min(entry["first"], at), max(entry["last"], at)
        per_model_sessions.setdefault(key, set()).add(session_id)
        sessions.add(session_id)
    for key, entry in models.items():
        entry["first"], entry["last"] = _iso(entry["first"]), _iso(entry["last"])
        entry["sessions"] = len(per_model_sessions[key])
        entry["cost_usd"] = round(entry["cost_usd"], 6)
    return {"workspace": roots[0] if len(roots) == 1 else roots, "sessions": len(sessions),
            "harness": "OpenCode", "models": dict(sorted(models.items()))}


def main(argv: list[str] | None = None) -> int:
    p = cc.Parser(description="Write usage.json from OpenCode's database.")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--workspace", action="append", help="a folder the seats worked in (default /factory)")
    p.add_argument("--since", help="ISO time: count only messages from then on")
    p.add_argument("--until", help="ISO time: count only messages up to then")
    p.add_argument("--exclude-session", action="append", default=[], metavar="ID")
    args = p.parse_args(argv)
    roots = [str(Path(w).absolute()) for w in (args.workspace or ["/factory"])]
    doc = collect(args.db, roots, _ms(args.since) if args.since else None,
                  _ms(args.until) if args.until else None, set(args.exclude_session))
    if not doc["models"]:
        cc.summary(f"USAGE EMPTY sessions=0 workspace={','.join(roots)}")
        return cc.EXIT_FAIL
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    total_out = sum(m["output"] for m in doc["models"].values())
    cc.summary(f"USAGE WRITTEN sessions={doc['sessions']} models={len(doc['models'])} "
               f"output_tokens={total_out} out={args.out}")
    for model, entry in doc["models"].items():
        print(f"  {model}: {entry['input']} in, {entry['output']} out, {entry['cache_read']} cached, "
              f"{entry['sessions']} session(s), {entry['first']} .. {entry['last']}")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
