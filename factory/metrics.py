#!/usr/bin/env python3
"""metrics.py: what a run cost and how it went, from the exported room (spec §12, A13).

    metrics.py --transcript room.json --seats seats.json
               [--prices prices.json] [--usage provider-usage.json ...]
               [--claimed 1,2,3] [--out metrics.md] [--json metrics.json]

Every number in the report is labelled with where it came from:

  measured   read directly from the transcript or a provider usage export
  estimated  derived from text length (chars / 4). Output tokens only, so it is a lower
             bound and is labelled that way. Use only when nothing measured exists.
  unknown    no source; the report says so rather than printing a zero

prices.json   {"<seat name or role>": {"input_per_mtok": 0.15, "output_per_mtok": 0.60}}
usage files   a JSON list (or {"rows": [...]}) of {"seat": <name or role>,
              "input_tokens": n, "output_tokens": n, "cost_usd": x}. A provider export
              that carries cost_usd wins over everything else for that seat.

Milestones: events count toward milestone 1 until the Examiner posts
`[SEALED-OPEN] milestone=1`, then milestone 2, and so on. That is the milestone in
progress, the right bucket for time and cost.

Exit codes: 0 report written, 3 usage/IO error.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import barrier_audit as ba
import cleanroom_common as cc
import transcript as tx

SEALED_HASH = re.compile(r"\[SEALED-HASH\]\s+milestone=(\d+).*?count=(\d+)")
SEALED_OPEN = re.compile(r"\[SEALED-OPEN\]\s+milestone=(\d+).*?sealed_pass=(\d+)/(\d+)")
WARDEN_LINE = re.compile(r"WARDEN (PASS|BLOCK)(?: rule=(\S+))?")
RULING_ID = re.compile(r"\bRL-(\d+)\b")
COMMIT_ID = re.compile(r"\b[0-9a-f]{7,40}\b")
SEATS = ("foreman", "builder", "examiner")


@dataclass
class SeatCost:
    input_tokens: float | None = None
    output_tokens: float | None = None
    cost_usd: float | None = None
    source: str = "unknown"


@dataclass
class Metrics:
    source_format: str = ""
    events: int = 0
    unrecognised: int = 0
    time_source: str = "unknown"
    wall_seconds: float | None = None
    milestone_seconds: dict = field(default_factory=dict)
    messages: Counter = field(default_factory=Counter)
    tools: Counter = field(default_factory=Counter)
    human_messages: int = 0
    tickets: int = 0
    tickets_stamped: int = 0
    tickets_level2: int = 0
    tickets_retried: int = 0
    tickets_by_milestone: Counter = field(default_factory=Counter)
    warden_pass: int = 0
    warden_block: Counter = field(default_factory=Counter)
    rulings: int = 0
    serves: int = 0
    handoffs_by_milestone: Counter = field(default_factory=Counter)
    sealed_hash: dict = field(default_factory=dict)
    sealed_open: dict = field(default_factory=dict)
    seat_cost: dict = field(default_factory=dict)
    cost_by_milestone: dict = field(default_factory=dict)
    claimed: list = field(default_factory=list)

    def total_cost(self) -> tuple[float | None, str]:
        costs = [c for c in self.seat_cost.values() if c.cost_usd is not None]
        if not costs:
            return None, "unknown"
        sources = {c.source for c in costs}
        label = "measured" if sources == {"measured"} else \
            "estimated" if "measured" not in sources else "mixed"
        if len(costs) < len(SEATS):
            label += " (partial)"
        return sum(c.cost_usd for c in costs), label


def load_usage(paths: list[Path]) -> list[dict]:
    rows = []
    for p in paths:
        data = cc.load_json_file(p)
        if isinstance(data, dict):
            data = data.get("rows", [])
        if not isinstance(data, list):
            raise cc.CliError(f"{p}: expected a list of usage rows")
        for r in data:
            if not isinstance(r, dict) or "seat" not in r:
                raise cc.CliError(f"{p}: every row needs a seat")
            rows.append(r)
    return rows


def price_for(prices: dict, seats: ba.Seats, role: str) -> dict | None:
    for name in seats.names_for(role) + [role]:
        for key, val in prices.items():
            if key.lower() == name.lower():
                return val
    return None


def cost_of(tin: float | None, tout: float | None, price: dict | None) -> float | None:
    if price is None or (tin is None and tout is None):
        return None
    return ((tin or 0) * price.get("input_per_mtok", 0) + (tout or 0) * price.get("output_per_mtok", 0)) / 1e6


def compute(t: tx.Transcript, seats: ba.Seats, prices: dict, usage_rows: list[dict],
            claimed: list[int]) -> Metrics:
    m = Metrics(source_format=t.source_format, events=len(t.events), unrecognised=t.unrecognised,
                claimed=claimed)
    milestone = 1
    started: dict[int, float] = {}
    measured: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0])  # in, out, cost, n
    chars: dict[str, int] = Counter()
    chars_by_ms: dict[tuple[int, str], int] = Counter()
    measured_by_ms: dict[tuple[int, str], float] = Counter()
    ruling_ids: set[str] = set()
    first_dispatch: float | None = None
    last_time: float | None = None

    for e in t.events:
        role = seats.role(e.sender)
        if e.time is not None:
            started.setdefault(milestone, e.time)
            last_time = e.time
        if e.kind == "message":
            m.messages[role] += 1
            if role == "human":
                m.human_messages += 1
                if first_dispatch is None:
                    first_dispatch = e.time
        else:
            m.tools[role] += 1
        if role in SEATS:
            n = len(e.text) + len(e.input)  # what the seat produced; tool output is input to it
            chars[role] += n
            chars_by_ms[(milestone, role)] += n
            if e.usage:
                acc = measured[role]
                acc[0] += e.usage.get("input_tokens", 0)
                acc[1] += e.usage.get("output_tokens", 0)
                acc[2] += e.usage.get("cost_usd", 0)
                acc[3] += 1
                cost = e.usage.get("cost_usd")
                if cost is None:
                    cost = cost_of(e.usage.get("input_tokens"), e.usage.get("output_tokens"),
                                   price_for(prices, seats, role))
                measured_by_ms[(milestone, role)] += cost or 0

        text = e.all_text
        if role == "foreman" and e.kind == "message":
            for ticket in ba.extract_tickets(e.text):
                if not isinstance(ticket, dict):
                    continue
                m.tickets += 1
                m.tickets_stamped += "stamp" in ticket
                m.tickets_level2 += ticket.get("level") == 2
                m.tickets_retried += isinstance(ticket.get("attempt"), int) and ticket["attempt"] > 1
                ms = ticket.get("milestone")
                m.tickets_by_milestone[ms if isinstance(ms, int) else "?"] += 1
        if role == "foreman":
            ruling_ids.update(RULING_ID.findall(text))
        if e.kind == "tool" and "warden.py" in e.input and " check" in e.input:
            w = WARDEN_LINE.search(e.output)
            if w and w.group(1) == "PASS":
                m.warden_pass += 1
            elif w:
                m.warden_block[w.group(2) or "?"] += 1
        if e.kind == "tool" and "SVC UP" in e.output:
            m.serves += 1
        if role == "builder" and e.kind == "message" and COMMIT_ID.search(e.text):
            m.handoffs_by_milestone[milestone] += 1
        if role == "examiner" and e.kind == "message":
            for ms, count in SEALED_HASH.findall(e.text):
                m.sealed_hash[int(ms)] = int(count)
            for ms, ok, total in SEALED_OPEN.findall(e.text):
                m.sealed_open[int(ms)] = (int(ok), int(total))
                if e.time is not None and int(ms) in started:
                    m.milestone_seconds[int(ms)] = e.time - started[int(ms)]
                milestone = int(ms) + 1
    m.rulings = len(ruling_ids)

    if first_dispatch is not None and last_time is not None:
        m.wall_seconds, m.time_source = last_time - first_dispatch, "measured"
    elif last_time is not None:
        m.time_source = "measured (no human dispatch found)"

    # cost per seat: provider export > transcript usage > estimate
    by_seat_rows: dict[str, list[dict]] = defaultdict(list)
    for r in usage_rows:
        role = seats.role(str(r["seat"])) if seats.role(str(r["seat"])) in SEATS else str(r["seat"]).lower()
        by_seat_rows[role].append(r)
    for role in SEATS:
        price = price_for(prices, seats, role)
        rows = by_seat_rows.get(role)
        if rows:
            tin = sum(r.get("input_tokens", 0) for r in rows)
            tout = sum(r.get("output_tokens", 0) for r in rows)
            cost = sum(r["cost_usd"] for r in rows) if all("cost_usd" in r for r in rows) else cost_of(tin, tout, price)
            m.seat_cost[role] = SeatCost(tin, tout, cost, "measured")
        elif measured[role][3]:
            tin, tout, c, _ = measured[role]
            m.seat_cost[role] = SeatCost(tin, tout, c or cost_of(tin, tout, price), "measured")
        elif chars[role]:
            tout = chars[role] / 4
            m.seat_cost[role] = SeatCost(None, tout, cost_of(None, tout, price), "estimated")
        else:
            m.seat_cost[role] = SeatCost()

    # cost per milestone in progress: measured per-event where possible, else estimated share
    for (ms, role), n in sorted(chars_by_ms.items()):
        sc = m.seat_cost[role]
        if sc.cost_usd is None:
            continue
        if sc.source == "measured" and measured[role][3] and not by_seat_rows.get(role):
            share = measured_by_ms[(ms, role)]
        else:  # spread the seat's cost by its share of produced text in that milestone
            share = sc.cost_usd * n / chars[role] if chars[role] else 0
        m.cost_by_milestone[ms] = m.cost_by_milestone.get(ms, 0) + share
    return m


def hours(seconds: float | None) -> str:
    return "unknown" if seconds is None else f"{seconds / 3600:.2f} h"


def money(x: float | None) -> str:
    return "unknown" if x is None else f"${x:.2f}"


def render(m: Metrics) -> str:
    total, label = m.total_cost()
    lines = ["# Run metrics", "",
             f"Source: {m.source_format} export, {m.events} events, {m.unrecognised} unrecognised.", "",
             "## Time", "",
             f"- Dispatch to last event: {hours(m.wall_seconds)} ({m.time_source})"]
    for ms, sec in sorted(m.milestone_seconds.items()):
        lines.append(f"- Milestone {ms} (first event to sealed open): {hours(sec)} (measured)")
    lines += ["", "## Traffic (measured)", "", "| Seat | Messages | Tool calls |", "|---|---|---|"]
    for role in SEATS + ("human", "unknown"):
        if m.messages[role] or m.tools[role]:
            lines.append(f"| {role} | {m.messages[role]} | {m.tools[role]} |")
    lines += ["", f"- Human messages: {m.human_messages}",
              f"- Tickets sent: {m.tickets} (stamped {m.tickets_stamped}, level 2: {m.tickets_level2}, "
              f"retried: {m.tickets_retried}); by milestone: "
              + (", ".join(f"{k}: {v}" for k, v in sorted(m.tickets_by_milestone.items(), key=str)) or "none"),
              f"- Warden: {m.warden_pass} pass, {sum(m.warden_block.values())} block"
              + (" (" + ", ".join(f"rule {k}: {v}" for k, v in sorted(m.warden_block.items())) + ")"
                 if m.warden_block else ""),
              f"- Rulings: {m.rulings}",
              f"- Serves: {m.serves}",
              "- Handoffs by milestone: "
              + (", ".join(f"{k}: {v}" for k, v in sorted(m.handoffs_by_milestone.items())) or "none")]
    if m.sealed_hash or m.sealed_open:
        lines += ["", "## Sealed sets (measured)", "", "| Milestone | Sealed count | Sealed pass |", "|---|---|---|"]
        for ms in sorted(set(m.sealed_hash) | set(m.sealed_open)):
            op = m.sealed_open.get(ms)
            lines.append(f"| {ms} | {m.sealed_hash.get(ms, '?')} | {f'{op[0]}/{op[1]}' if op else 'not opened'} |")
    lines += ["", "## Cost", "", "| Seat | Input tokens | Output tokens | Cost | Source |", "|---|---|---|---|---|"]
    for role in SEATS:
        c = m.seat_cost.get(role, SeatCost())
        fmt = lambda v: "unknown" if v is None else f"{v:,.0f}"
        src = c.source + (" (output only, lower bound)" if c.source == "estimated" else "")
        lines.append(f"| {role} | {fmt(c.input_tokens)} | {fmt(c.output_tokens)} | {money(c.cost_usd)} | {src} |")
    lines += ["", f"- Total: {money(total)} ({label})"]
    for ms, c in sorted(m.cost_by_milestone.items()):
        lines.append(f"- Milestone {ms} in progress: {money(c)}")
    if m.claimed and total is not None:
        lines.append(f"- Per claimed milestone ({len(m.claimed)} claimed: {','.join(map(str, m.claimed))}): "
                     f"{money(total / len(m.claimed))} ({label})")
    elif not m.claimed:
        lines.append("- Per claimed milestone: pass --claimed after ratchet.py says which folders count")
    return "\n".join(lines) + "\n"


def as_json(m: Metrics) -> dict:
    total, label = m.total_cost()
    return {"wall_seconds": m.wall_seconds, "time_source": m.time_source,
            "milestone_seconds": m.milestone_seconds, "messages": dict(m.messages), "tools": dict(m.tools),
            "human_messages": m.human_messages, "tickets": m.tickets, "tickets_stamped": m.tickets_stamped,
            "tickets_level2": m.tickets_level2, "tickets_retried": m.tickets_retried,
            "tickets_by_milestone": {str(k): v for k, v in m.tickets_by_milestone.items()},
            "warden_pass": m.warden_pass, "warden_block": dict(m.warden_block), "rulings": m.rulings,
            "serves": m.serves, "handoffs_by_milestone": dict(m.handoffs_by_milestone),
            "sealed_hash": m.sealed_hash, "sealed_open": {k: list(v) for k, v in m.sealed_open.items()},
            "seat_cost": {k: vars(v) for k, v in m.seat_cost.items()},
            "cost_by_milestone": m.cost_by_milestone, "total_cost_usd": total, "cost_label": label,
            "claimed": m.claimed}


def main(argv: list[str] | None = None) -> int:
    parser = cc.Parser(prog="metrics.py", description="Time, traffic and cost of a run.")
    parser.add_argument("--transcript", required=True, type=Path)
    parser.add_argument("--seats", required=True, type=Path)
    parser.add_argument("--prices", type=Path)
    parser.add_argument("--usage", type=Path, action="append", default=[])
    parser.add_argument("--claimed", default="", help="comma-separated milestones that count, e.g. 1,2")
    parser.add_argument("--root", default="/factory")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)

    seats = ba.Seats(cc.load_json_file(args.seats), args.root)
    prices = cc.load_json_file(args.prices) if args.prices else {}
    try:
        claimed = sorted({int(x) for x in args.claimed.split(",") if x.strip()})
    except ValueError as exc:
        raise cc.CliError("--claimed must be comma-separated milestone numbers") from exc
    try:
        t = tx.load(args.transcript, seats.names)
    except tx.TranscriptError as exc:
        raise cc.CliError(str(exc)) from exc
    m = compute(t, seats, prices, load_usage(args.usage), claimed)
    total, label = m.total_cost()
    cc.summary(f"METRICS OK time={hours(m.wall_seconds).replace(' ', '')} human={m.human_messages} "
               f"tickets={m.tickets} blocks={sum(m.warden_block.values())} rulings={m.rulings} "
               f"cost={money(total)} cost_source={label.replace(' ', '_')}")
    report = render(m)
    if args.out:
        args.out.write_text(report)
        print(f"report: {args.out}")
    else:
        print(report, end="")
    if args.json:
        args.json.write_text(json.dumps(as_json(m), indent=2, sort_keys=True) + "\n")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
