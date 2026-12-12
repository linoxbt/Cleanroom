# Rehearsal kit (R0)

Toy material for Day-0 and practice runs (spec §12, R0). It lives in this factory repo only.
It is not in `SEED_MANIFEST` and never goes into the submission repo.

| File | Use |
|---|---|
| `toy-requirements.md` | A small service with one retry rule and one history rule, across three milestones. Deliberately unrelated to any real task |
| `dispatch.md` | The R0 dispatch: the toy requirements in the v1.1 dispatch template, sealed ratio 0.20 |

The previous edition's public repo also has an unscored toy track with a full test suite [P].
If it is reachable, use it for a second rehearsal or for R3.

Before an R0 run: `python3 -m pytest factory/tests/test_dryrun.py -s` proves the scripts
compose on this machine (scripted seats, no models). Then follow `docs/RUNBOOK.md` R0.
