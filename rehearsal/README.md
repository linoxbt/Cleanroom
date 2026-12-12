# Rehearsal kit (R0)

Toy material for Day-0 and practice runs (spec §12, R0). It lives in this factory repo only.
It is not in `SEED_MANIFEST` and never goes into the submission repo.

| File | Use |
|---|---|
| `toy-requirements.md` | A small service with one retry rule and one history rule, across three milestones. Deliberately unrelated to any real task |
| `dispatch.md` | The R0 dispatch: the toy requirements in the v1.1 dispatch template, sealed ratio 0.20 |
| `room.py` | A BAND stand-in: three OpenCode seats, @mention routing, a `cleanroom-transcript-v1` room file |

The previous edition's public repo also has an unscored toy track with a full test suite [P].
If it is reachable, use it for a second rehearsal or for R3.

Before an R0 run: `python3 -m pytest factory/tests/test_dryrun.py -s` proves the scripts
compose on this machine (scripted seats, no models). Then follow `docs/RUNBOOK.md` R0.

## Rehearsing without BAND (`room.py`)

```bash
python3 factory/setup_workspaces.py --root <scratch>/factory --repo <r0 repo> --human Lino --fresh \
    --models foreman=P/M,builder=P/M,examiner=P/M [--provider-config provider.json] \
    --attach-mandates mandates
python3 rehearsal/room.py --root <scratch>/factory --dispatch <filled dispatch> --out room.json
python3 factory/barrier_audit.py --transcript room.json --seats <scratch>/factory/ws-foreman/seats.json \
    --fingerprints-dir <scratch>/factory/artifacts/fp --root <scratch>/factory
```

Each seat is an `opencode run` session in its own workspace. A message reaches only the
seats it @mentions; one reply can hold several messages, each starting on its own line with
its @mention. Before the first turn, `room.py` starts every seat the way a turn does and
refuses to run unless it streams from its own model in its own directory.

It tests the mandates, the seat configs and the protocol with real models. It does **not**
test BAND: its UI, export format, approval prompts or Docker Sandboxes (seats here are fenced
by OpenCode rules only), and seats speak one at a time. Use a scratch root, never `/factory`
on the build machine, and never this repo as the product repo.
