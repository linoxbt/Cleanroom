# Cleanroom build plan: 8 phases

This plan splits the build spec (v1.0, amended by `docs/spec/AMENDMENTS-v1.1.md`)
into eight phases. Each phase leaves the repo in a working, tested state and
names the acceptance criteria (A1–A16) it closes.

The plan covers the **factory only**. Nothing here writes product code, and no phase
creates `stage-N/` (spec §15, hard prohibition).

| Phase | Name | Spec sections | Delivers | Closes | Where it runs |
|---|---|---|---|---|---|
| 0 | Foundations | §6, §7, AM-02, AM-05, AM-09, AM-12 | `cleanroom_common.py`, `schemalite.py`, CLI conventions, test harness and CI, generic banned words, seed manifest, design templates, READY tracker | — (base for all) | here |
| 1 | Ticket pipeline | §6 warden rules, AM-01, AM-04 | `warden.py` (check, verify), `fingerprint.py` (export) | A7 | here |
| 2 | Sealed-set integrity | §6, §7, AM-11, AM-12 | `envelope.py` (split, commit, open) | A8 | here |
| 3 | Serving and clean builds | §7, §9, AM-10, AM-13, AM-15 | `svc.py` (up, reset, down, control listener), `clean_check.sh`, `ratchet.py` | A9, A14 (part) | here (Docker), then your machine |
| 4 | Barrier audit and hygiene | §7, §9, AM-03, AM-14 | `barrier_audit.py` with a separate transcript adapter, `lint_mandates.py`, `secrets_scan.py` | A3, A10 (synthetic), A12 | here; real transcript on Day 0 |
| 5 | Seat configuration | §4, §9, §10, §11 | per-seat `opencode.*.jsonc`, Claude Code fallback settings, `setup_workspaces.py` (per-seat command cards, `bin/fx` key wrapper), `docs/SEATS.md`, key generation, isolation self-tests, seed export | A2, A4, A5, A6, A16 | here (scripts); your machine (BAND) |
| 6 | Measurement | §7, §8, §10 | `metrics.py`, `mutate.py` (P1) | A13 | here |
| 7 | Rehearsal and submission kit | §12, §13, §14 | toy requirements for R0 (`rehearsal/`), an offline dry run of the full protocol (`test_dryrun.py`), `browser_check.py`, `package_check.py`, Day-0 checklist (`docs/DAY0.md`), runbooks (`docs/RUNBOOK.md`), heading-only FACTORY.md and README templates | A1, A11, A15 (checklists) | here; R0 on your machine |

## Engineering conventions (all phases)

- **Language.** Python 3.11+, standard library only at runtime. `pytest` is the
  one dev-only dependency. Shell is used only where the spec names a `.sh`
  script.
- **Output.** Every script prints a one-line summary first, so its result is
  readable in the room's tool events.
- **Exit codes.** These are the same for every script. `argparse` errors exit 3,
  not 2, so a typo is never mistaken for a warden BLOCK.

| Code | Meaning |
|---|---|
| 0 | pass |
| 1 | check failed or violation found |
| 2 | BLOCK (warden only) |
| 3 | usage or I/O error |

- **One definition of every hash, tokenizer and canonical form**, in
  `factory/cleanroom_common.py` (AM-12). No script re-implements them.
- **Secrets** come from environment variables only and are never printed.
  Keys shorter than 32 characters are refused.
- **Tests** sit next to the code in `factory/tests/`, one file per script, and
  every acceptance criterion maps to named tests. CI runs them on Python 3.11
  and 3.13.
- **No task vocabulary** anywhere in the repo. `lint_mandates.py` and the CI
  test enforce this for the mandates.
- **Every phase is a commit** on `claude/exciting-faraday-cmjd1c`, with
  `factory/READY.md` updated as it goes.
