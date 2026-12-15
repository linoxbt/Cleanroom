"""transcript.py: the one module that knows what a room export looks like.

Spec §7 build notes: "Keep the parser in one module so a format change is a
one-file fix." The BAND export format is [VERIFY DAY 0]. Two inputs are supported:

1. The normalised format, which tests use and which other tools can produce:

       {"format": "cleanroom-transcript-v1",
        "events": [
          {"kind": "message", "sender": "Foreman", "mentions": ["Builder"], "text": "..."},
          {"kind": "tool", "sender": "Examiner", "tool": "bash", "input": "...", "output": "..."}
        ]}

2. Anything else is walked heuristically. A dict counts as:
   * a message if it has a text-like key and a sender-like key;
   * a tool event if it has a tool-name-like key and an input-like key.

   Events are ordered by timestamp when every event has one, otherwise in walk
   order. Dicts that carry a type or kind field but match neither shape are
   counted as `unrecognised`. On Day 0, check that count against a real export
   and adjust the key lists below.

Mentions: explicit mention lists are used when present. Otherwise mentions are
parsed from "@Name" in the text against the known seat names.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

NORMALISED = "cleanroom-transcript-v1"

TEXT_KEYS = ("text", "content", "body", "message", "markdown")
SENDER_KEYS = ("sender", "author", "from", "agent", "user", "sender_name", "senderName", "author_name",
               "participant", "speaker")
NAME_KEYS = ("name", "display_name", "displayName", "handle", "username", "title")
TOOL_KEYS = ("tool", "tool_name", "toolName", "function", "command_name")
INPUT_KEYS = ("input", "args", "arguments", "parameters", "params", "command")
OUTPUT_KEYS = ("output", "result", "stdout", "response", "observation")
MENTION_KEYS = ("mentions", "mentioned", "recipients", "to")
USAGE_KEYS = ("usage", "token_usage", "tokens", "metrics")
USAGE_IN = ("input_tokens", "prompt_tokens", "inputTokens", "promptTokens", "input")
USAGE_OUT = ("output_tokens", "completion_tokens", "outputTokens", "completionTokens", "output")
USAGE_COST = ("cost_usd", "cost", "total_cost", "costUsd", "price")
TIME_KEYS = ("timestamp", "created_at", "createdAt", "ts", "time", "date")
TYPE_KEYS = ("type", "kind", "event", "event_type")


@dataclass
class Event:
    index: int
    kind: str  # "message" or "tool"
    sender: str
    text: str = ""
    tool: str = ""
    input: str = ""
    output: str = ""
    mentions: list[str] = field(default_factory=list)
    time: float | None = None          # epoch seconds, when the export carries a timestamp
    usage: dict | None = None          # {"input_tokens", "output_tokens", "cost_usd"} when present

    @property
    def all_text(self) -> str:
        return "\n".join(x for x in (self.text, self.input, self.output) if x)


@dataclass
class Transcript:
    events: list[Event]
    unrecognised: int = 0
    source_format: str = NORMALISED

    @property
    def messages(self) -> list[Event]:
        return [e for e in self.events if e.kind == "message"]

    @property
    def tools(self) -> list[Event]:
        return [e for e in self.events if e.kind == "tool"]


class TranscriptError(Exception):
    pass


# ------------------------------------------------------------------- parsing


def _stringify(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def _name_of(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for k in NAME_KEYS:
            if isinstance(v.get(k), str):
                return v[k]
    return ""


def _first(d: dict, keys: Iterable[str]) -> tuple[str | None, Any]:
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return k, d[k]
    return None, None


def parse_time(v: Any) -> float | None:
    """Epoch seconds from an epoch number (s or ms) or an ISO-8601 string; None if unknown."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) / 1000.0 if v > 1e11 else float(v)
    if isinstance(v, str):
        txt = v.strip()
        try:
            return parse_time(float(txt))
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return None


def parse_usage(v: Any) -> dict | None:
    if not isinstance(v, dict):
        return None
    out = {}
    for name, keys in (("input_tokens", USAGE_IN), ("output_tokens", USAGE_OUT), ("cost_usd", USAGE_COST)):
        val = _first(v, keys)[1]
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            out[name] = val
    return out or None


def _mention_list(v: Any) -> list[str]:
    if isinstance(v, list):
        return [n for n in (_name_of(x) for x in v) if n]
    if isinstance(v, str):
        return [v]
    return []


def parse_mentions(text: str, names: Iterable[str]) -> list[str]:
    """Seat names mentioned as @Name, in order of first appearance."""
    found = []
    for name in set(names):
        m = re.search(r"(?<![\w@])@" + re.escape(name) + r"(?![\w-])", text, re.IGNORECASE)
        if m:
            found.append((m.start(), name))
    return [name for _, name in sorted(found)]


def _from_normalised(data: dict) -> Transcript:
    events = []
    raw_events = data.get("events", [])
    if not isinstance(raw_events, list):
        raise TranscriptError("events must be a list")
    for i, raw in enumerate(raw_events):
        if not isinstance(raw, dict):
            raise TranscriptError(f"event {i}: not an object")
        kind = raw.get("kind")
        if kind not in ("message", "tool"):
            raise TranscriptError(f"event {i}: kind must be message or tool")
        events.append(Event(index=i, kind=kind, sender=str(raw.get("sender", "")),
                            text=_stringify(raw.get("text")), tool=str(raw.get("tool", "")),
                            input=_stringify(raw.get("input")), output=_stringify(raw.get("output")),
                            mentions=[str(m) for m in raw.get("mentions", [])],
                            time=parse_time(_first(raw, TIME_KEYS)[1]),
                            usage=parse_usage(_first(raw, USAGE_KEYS)[1])))
    return Transcript(events)


def _tool_shape(node: dict) -> dict | None:
    """Known nested tool-call shapes, flattened to {tool, input, output, id}:
    OpenCode parts ({"type": "tool", "tool": "bash", "state": {"input", "output"}}) and
    OpenAI-style calls ({"id", "function": {"name", "arguments"}})."""
    state = node.get("state")
    if isinstance(node.get("tool"), str) and isinstance(state, dict) and "input" in state:
        return {"tool": node["tool"], "input": state.get("input"), "output": state.get("output"),
                "id": node.get("callID") or node.get("id")}
    fn = node.get("function")
    if isinstance(fn, dict) and isinstance(fn.get("name"), str) and "arguments" in fn:
        return {"tool": fn["name"], "input": fn.get("arguments"), "output": node.get("output"),
                "id": node.get("id")}
    return None


def _walk(node: Any, out: list, counters: dict, parent_sender: str = "") -> None:
    """Collect (kind, node, time, inherited sender). A tool call nested inside a message
    belongs to that message's sender unless it names its own."""
    if isinstance(node, dict):
        shaped = _tool_shape(node)
        if shaped is not None:
            sender_v = _first(node, SENDER_KEYS)[1]
            shaped.update({k: node[k] for k in SENDER_KEYS + TIME_KEYS if k in node})
            out.append(("tool", shaped, _first(node, TIME_KEYS)[1], _name_of(sender_v) or parent_sender))
            return
        if isinstance(node.get("tool_call_id"), str) and _first(node, TEXT_KEYS)[0]:
            out.append(("tool_result", node, _first(node, TIME_KEYS)[1], parent_sender))
            return
        tool_k, tool_v = _first(node, TOOL_KEYS)
        in_k, in_v = _first(node, INPUT_KEYS)
        text_k, text_v = _first(node, TEXT_KEYS)
        sender_k, sender_v = _first(node, SENDER_KEYS)
        ts = _first(node, TIME_KEYS)[1]
        if tool_k and in_k:
            out.append(("tool", node, ts, parent_sender))
            return
        if text_k and sender_k and isinstance(text_v, str):
            out.append(("message", node, ts, parent_sender))
            # tool events can be nested inside messages
            own = _name_of(sender_v) or parent_sender
            for k, v in node.items():
                if k not in (text_k, sender_k):
                    _walk(v, out, counters, own)
            return
        own = _name_of(sender_v) if sender_k else ""
        parent_sender = own or parent_sender
        if _first(node, TYPE_KEYS)[0] is not None and not any(isinstance(v, (dict, list)) for v in node.values()):
            counters["unrecognised"] += 1
        elif tool_k and isinstance(tool_v, str):
            counters["unrecognised"] += 1   # names a tool but in no shape this adapter reads
        for v in node.values():
            _walk(v, out, counters, parent_sender)
    elif isinstance(node, list):
        for v in node:
            _walk(v, out, counters, parent_sender)


def _call_sender(entry) -> str:
    _kind, node, _ts, inherited = entry
    return _name_of(_first(node, SENDER_KEYS)[1]) or inherited


def _from_heuristic(data: Any) -> Transcript:
    found: list = []
    counters = {"unrecognised": 0}
    _walk(data, found, counters)
    times = [parse_time(ts) for _, _, ts, _ in found]
    if found and all(t is not None for t in times):
        order = sorted(range(len(found)), key=lambda i: times[i])  # stable: ties keep walk order
        found = [found[i] for i in order]
    # Tool results posted separately (OpenAI "role": "tool" messages) join the nearest earlier
    # call with that id that has no output yet. Ids repeat across seats and sessions (call_1 in
    # every one), so a result never reaches back past a closer call of the same id; a result
    # with no such call is counted as unrecognised.
    open_calls: dict[str, list[int]] = {}
    joined: list = []
    unmatched = 0
    for kind, node, ts, inherited in found:
        if kind == "tool_result":
            waiting = open_calls.get(node["tool_call_id"]) or []
            by = _name_of(_first(node, SENDER_KEYS)[1]) or inherited
            if by:      # the result says whose it is: only that seat's calls
                mine = [i for i in waiting if _call_sender(joined[i]) == by]
            elif len({_call_sender(joined[i]) for i in waiting}) == 1:
                mine = waiting
            else:       # open calls of this id from several seats and no sender: do not guess
                mine = []
            if not mine:
                unmatched += 1
                continue
            at = mine[-1]
            waiting.remove(at)
            k, call, cts, cinh = joined[at]
            joined[at] = (k, {**call, "output": _stringify(_first(node, TEXT_KEYS)[1])}, cts, cinh)
            continue
        if kind == "tool" and isinstance(node.get("id"), str) and not node.get("output"):
            open_calls.setdefault(node["id"], []).append(len(joined))
        joined.append((kind, node, ts, inherited))
    found = joined
    events = []
    for i, (kind, node, ts, inherited) in enumerate(found):
        sender = _name_of(_first(node, SENDER_KEYS)[1]) or inherited
        extra = {"time": parse_time(ts), "usage": parse_usage(_first(node, USAGE_KEYS)[1])}
        if kind == "tool":
            events.append(Event(index=i, kind="tool", sender=sender,
                                tool=_name_of(_first(node, TOOL_KEYS)[1]) or _stringify(_first(node, TOOL_KEYS)[1]),
                                input=_stringify(_first(node, INPUT_KEYS)[1]),
                                output=_stringify(_first(node, OUTPUT_KEYS)[1]), **extra))
        else:
            events.append(Event(index=i, kind="message", sender=sender, text=_first(node, TEXT_KEYS)[1],
                                mentions=_mention_list(_first(node, MENTION_KEYS)[1]), **extra))
    return Transcript(events, counters["unrecognised"] + unmatched, "heuristic")


def load(path: Path, seat_names: Iterable[str] = ()) -> Transcript:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TranscriptError(f"{path}: not JSON ({exc.msg})") from exc
    if isinstance(data, dict) and data.get("format") == NORMALISED:
        t = _from_normalised(data)
    else:
        t = _from_heuristic(data)
    names = list(seat_names)
    for e in t.events:
        if e.kind == "message" and not e.mentions:
            e.mentions = parse_mentions(e.text, names)
    return t
