# Cleanroom: factory development repo

Mirror Labs' entry for the Starfield Labs × BAND Dark Factory Hackathon (Dec 14–21, 2026).
Three seats in a BAND room (Foreman, Builder, Examiner) build a product while the Builder
never sees a single test, and the factory proves it.

This repo holds the **factory**: the human-written parts that are frozen and tagged before
the submitted run. The submission repo is a fresh repo seeded from the tag `factory-v1.0`
(`factory/seed_export.py`). No product code lives here, and no `stage-N/` folder ever will.

| Start here | |
|---|---|
| `docs/spec/AMENDMENTS-v1.1.md` | v1.1 amendments to the build spec (they win over the PDF) |
| `docs/PHASES.md` | the eight build phases and the conventions every script follows |
| `docs/DAY0.md` | Day-0 checklist for the build machine |
| `docs/SEATS.md` | seat configuration, the three walls, how to prove them |
| `docs/RUNBOOK.md` | R0 rehearsal, R1 submitted run, R2 post-run, R3 reusability rerun |
| `factory/READY.md` | acceptance criteria A1–A16 with their evidence |
| `mandates/` | the three seat mandates (generic; linted against banned vocabulary) |
| `factory/` | the scripts, their tests and the seat configs |
| `rehearsal/` | toy requirements and dispatch for R0 |

```bash
python3 -m pip install pytest jsonschema   # dev only; the scripts use the standard library
python3 -m pytest                          # Docker-backed tests skip without a daemon
```
