#!/usr/bin/env python3
"""make_dispatch.py: fill dispatch template v1.1 (AMENDMENTS-v1.1.md) for a run.

    python3 factory/make_dispatch.py --task task.md --event "<event name>" --url <task url> \\
        --milestones 1,2,3 --out ~/dispatch.md \\
        [--foreman Foreman] [--bar 90] [--ratio 0.30] [--clarifications clarifications.md]

    # staged material (AM-19): one requirements file per milestone, named, never pasted here
    python3 factory/make_dispatch.py --spec-dir /factory/kit/challenges/<track>/spec --track <track> \\
        --repo /factory/ws-builder --event "<event name>" --url <kit url> --milestones 1,2,3,4 \\
        --out ~/dispatch.md [--notes notes.md] [...]

With --spec-dir the job names each milestone's file (stage-<N>.md in that folder) with its
sha256 instead of pasting the text, as the event allows: the Foreman opens a milestone's file
only when that milestone starts and pastes it into that milestone's handoffs. --notes adds
further instructions for the band, verbatim (task-level detail belongs there, never in a mandate).

The dispatch is the run's only human message, so it is built, not typed:
  * the task text goes in byte for byte (checked after rendering), with its sha256 printed
    so the pasted copy can be compared later;
  * the parameters are validated: milestones are positive and ascending, the bar is a
    percentage, the ratio is in (0, 1);
  * "Public clarifications" is "none" unless a file is given, pasted verbatim.

The output holds the task text, so it must not land in the factory repo: the script refuses
a path inside a git work tree unless git ignores it.

Exit codes: 0 written, 3 usage or I/O error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cleanroom_common as cc  # noqa: E402
from task_terms import ensure_ignored  # noqa: E402

TEMPLATE = """@{foreman} JOB
Source: {event}, task as published at {url}, retrieved {retrieved}.
Below is the complete task, every milestone, verbatim. After it: operating parameters.

{task}

Operating parameters
- Milestones to attempt: {milestones}.
- Working-set bar for the current milestone: {bar}%. Threshold for every earlier milestone: 50%.
- Sealed ratio: {ratio}. Split seed: the milestone number.
- Product folders: {folders} at the repo root, each self-contained with Dockerfile and RUN.md.
- Product limits: one image, no outbound network, 2 vCPU, 2 GiB.
- Public clarifications published by the organizers before this dispatch: {clarifications}
"""


TEMPLATE_STAGED = """@{foreman} JOB
Source: {event}, kickoff kit at {url}, retrieved {retrieved}. Track: {track}.
This job has {count} milestones, one per stage. Each milestone's complete requirements are in its
own file, listed below with its sha256. Open a milestone's file only when that milestone starts,
after the folder of the milestone before it is frozen, and paste its complete text into every
handoff for that milestone. Never open, quote or summarise a later milestone's file early.

{files}

Operating parameters
- Milestones to attempt: {milestones}, in order. Stop at the first one that cannot be accepted and
  report it with its evidence.
- Result repository: {repo}. Product folders: {folders} at its root. Each folder is a complete
  service with its own Dockerfile, RUN.md and source. Start each folder as a copy of the frozen one
  before it, without the copy's version-control folder, and never change a frozen folder.
- Working-set bar for the current milestone: {bar}%. Threshold for every earlier milestone: 50%.
- Sealed ratio: {ratio}. Split seed: the milestone number.
- Supplied checks: the event's check command runs through the Examiner's stage-check script, one
  run at a time. A folder is accepted only if its final (isolated) run claims its milestone.
- Product limits: one image, no outbound network at run time, 2 vCPU, 3 GiB.
- Public clarifications published by the organizers before this dispatch: {clarifications}
{notes}"""


def parse_milestones(spec: str) -> list[int]:
    try:
        ms = [int(x) for x in spec.split(",") if x.strip()]
    except ValueError as exc:
        raise cc.CliError(f"--milestones takes numbers like 1,2,3 (got {spec!r})") from exc
    if not ms or ms[0] < 1 or any(b <= a for a, b in itertools.pairwise(ms)):
        raise cc.CliError(f"--milestones must be positive and ascending (got {spec!r})")
    return ms


def folders(ms: list[int]) -> str:
    if len(ms) == 1:
        return f"stage-{ms[0]}/"
    if ms == list(range(ms[0], ms[-1] + 1)):
        return f"stage-{ms[0]}/ ... stage-{ms[-1]}/"
    return ", ".join(f"stage-{m}/" for m in ms)


def render(task: str, event: str, url: str, ms: list[int], foreman: str, bar: int, ratio: float,
           clarifications: str | None, retrieved: str) -> str:
    return TEMPLATE.format(
        foreman=foreman, event=event, url=url, retrieved=retrieved, task=task.strip("\n"),
        milestones=", ".join(map(str, ms)), bar=bar, ratio=cc.format_ratio(ratio), folders=folders(ms),
        clarifications=("\n" + clarifications.strip("\n")) if clarifications and clarifications.strip() else "none.")


def spec_files(spec_dir: Path, ms: list[int]) -> list[tuple[int, Path, str]]:
    """(milestone, file, sha256) for each milestone's stage-<N>.md in spec_dir."""
    out = []
    for m in ms:
        path = spec_dir / f"stage-{m}.md"
        if not path.is_file():
            raise cc.CliError(f"no requirements file for milestone {m}: {path}")
        out.append((m, path, hashlib.sha256(path.read_bytes()).hexdigest()))
    return out


def render_staged(files: list[tuple[int, Path, str]], track: str, repo: str, event: str, url: str,
                  ms: list[int], foreman: str, bar: int, ratio: float, clarifications: str | None,
                  notes: str | None, retrieved: str) -> str:
    return TEMPLATE_STAGED.format(
        foreman=foreman, event=event, url=url, retrieved=retrieved, track=track, count=len(ms),
        files="\n".join(f"- Milestone {m}: {p} (sha256 {h})" for m, p, h in files),
        milestones=", ".join(map(str, ms)), repo=repo, folders=folders(ms), bar=bar,
        ratio=cc.format_ratio(ratio),
        clarifications=("\n" + clarifications.strip("\n")) if clarifications and clarifications.strip() else "none.",
        notes=("\nFurther instructions\n" + notes.strip("\n") + "\n") if notes and notes.strip() else "")


def main(argv: list[str] | None = None) -> int:
    ap = cc.Parser(description="Fill the v1.1 dispatch template.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--task", type=Path, help="the complete task text, pasted verbatim")
    src.add_argument("--spec-dir", type=Path, help="folder holding stage-<N>.md per milestone (named, not pasted)")
    ap.add_argument("--track", help="with --spec-dir: the event track")
    ap.add_argument("--repo", help="with --spec-dir: the result repository's absolute path")
    ap.add_argument("--notes", type=Path, help="with --spec-dir: further instructions, verbatim")
    ap.add_argument("--event", required=True, help="event name, as published")
    ap.add_argument("--url", required=True, help="where the task was published")
    ap.add_argument("--milestones", required=True, help="e.g. 1,2,3")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--foreman", default="Foreman", help="the Foreman's @mention handle in the room")
    ap.add_argument("--bar", type=int, default=90, help="working-set pass bar for the current milestone, percent")
    ap.add_argument("--ratio", type=float, default=0.30, help="sealed ratio (rehearsals: 0.20)")
    ap.add_argument("--clarifications", type=Path, help="organizers' public clarifications, pasted verbatim")
    ap.add_argument("--retrieved", help="retrieval time (default: now, UTC)")
    args = ap.parse_args(argv)

    if not re.fullmatch(r"\w+", args.foreman):
        raise cc.CliError("--foreman is a single @mention handle")
    if not 0 < args.bar <= 100:
        raise cc.CliError("--bar is a percentage in 1..100")
    if not 0 < args.ratio < 1:
        raise cc.CliError("--ratio must be between 0 and 1")
    if not re.match(r"https?://\S+$", args.url):
        raise cc.CliError("--url must be the http(s) address the task was published at")
    ms = parse_milestones(args.milestones)
    clar = cc.read_text(args.clarifications) if args.clarifications else None
    retrieved = args.retrieved or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if args.spec_dir:
        if not args.track or not re.fullmatch(r"[a-z0-9_-]+", args.track):
            raise cc.CliError("--spec-dir needs --track <name>")
        if not args.repo or not args.repo.startswith("/"):
            raise cc.CliError("--spec-dir needs --repo <absolute path of the result repository>")
        files = spec_files(args.spec_dir.absolute(), ms)
        notes = cc.read_text(args.notes) if args.notes else None
        ensure_ignored(args.out)
        text = render_staged(files, args.track, args.repo, args.event, args.url, ms, args.foreman,
                             args.bar, args.ratio, clar, notes, retrieved)
        if notes and notes.strip("\n") not in text:
            raise cc.CliError("the rendered dispatch does not contain the notes verbatim")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
        cc.summary(f"DISPATCH OK staged milestones={','.join(map(str, ms))} ratio={cc.format_ratio(args.ratio)} "
                   f"bar={args.bar} chars={len(text)} files={len(files)} out={args.out}")
        return cc.EXIT_OK
    if args.track or args.repo or args.notes:
        raise cc.CliError("--track, --repo and --notes go with --spec-dir")
    task = cc.read_text(args.task)
    if not task.strip():
        raise cc.CliError(f"{args.task} is empty")
    ensure_ignored(args.out)
    text = render(task, args.event, args.url, ms, args.foreman, args.bar, args.ratio, clar, retrieved)
    if task.strip("\n") not in text:  # the whole point: the task goes in unchanged
        raise cc.CliError("the rendered dispatch does not contain the task verbatim")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    sha = hashlib.sha256(task.strip("\n").encode()).hexdigest()
    cc.summary(f"DISPATCH OK milestones={','.join(map(str, ms))} ratio={cc.format_ratio(args.ratio)} "
               f"bar={args.bar} chars={len(text)} task_sha256={sha[:16]} out={args.out}")
    return cc.EXIT_OK


if __name__ == "__main__":
    sys.exit(cc.run_main(main))
