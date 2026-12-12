# READY: kick-off acceptance tracker

Spec §15, amended by AM-18. The factory is ready for kick-off when every P0 line
is **done**. Evidence must be a command and its output, or a log file; a claim
alone is not evidence.

Status values:
- **open**: not started.
- **built**: the code exists and its tests pass in CI, but it has not been verified on the real install.
- **done**: verified, with evidence.

| # | Criterion | P | Phase | Status | Evidence |
|---|---|---|---|---|---|
| A1 | BAND Desktop installed; `band doctor` all [ok]; OpenCode integration ready; idle timeout raised | P0 | 7 (checklist) | checklist ready | `docs/DAY0.md` §1. Pending: your machine |
| A2 | Three owned agents, each with its mandate attached, model set, working directory set, tool calls in the activity feed | P0 | 5 | built (config) | `factory/config/opencode.*.jsonc`, `docs/SEATS.md` §2 field table, `setup_workspaces.py` writes each workdir. Pending: create the three agents in BAND, fill model ids |
| A3 | Mandates pass `lint_mandates.py` (headers present, zero banned words) and a human read against the mandate test | P0 | 4 | built | `lint_mandates.py mandates/*.md --banned factory/banned_words.txt --allow-placeholder` → LINT PASS (CI: `test_repo_mandates_are_clean`). Pending: model lines, task list, human read |
| A4 | The Builder can't read ws-examiner and the Examiner can't read ws-builder: proven by a deliberate attempt that fails, logged | P0 | 5 | built (tests) | `selftest.py --role builder/examiner`; rule verdicts in `test_seats.py`. Pending: run inside each seat's sandbox (SEATS.md §4) |
| A5 | The Examiner can't run container or image commands: deliberate attempt fails, logged | P0 | 5 | built (tests) | `selftest.py --role examiner` reports a usable runtime as broken (`test_selftest_examiner_flags_container_runtime`); deny rules for docker/podman/nerdctl/skopeo. Pending: sandbox run |
| A6 | The Examiner reaches a served product by base URL only | P0 | 5 | built (tests) | `selftest.py --url` (reachable and unreachable cases tested). Pending: Examiner sandbox run against a served toy |
| A7 | warden.py: all unit tests green (leak, path, number, spec-language false positive, unstamped verify, pre-stamped draft, rule-5 output, reordered-key verify, id/milestone mismatch, level/example) | P0 | 1 | built | `pytest factory/tests/test_warden.py` (36 tests, every listed case named) |
| A8 | envelope.py: tamper and double-open tests green; fixed hash vector; the hash posted in a rehearsal room verifies at open | P0 | 2 | built | `pytest factory/tests/test_envelope.py` (tamper ×3, double open, fixed vector in test_common); rehearsal-room check pending |
| A9 | clean_check.sh passes a toy folder from a fresh clone with `--network none`, and fails a deliberately online-only folder | P0 | 3 | built | `pytest factory/tests/test_svc_clean.py`: toy passes offline from a fresh clone; online-only build and online-only start both fail. Re-run on the build machine |
| A10 | barrier_audit.py parses a real exported transcript: leaks=0 on a clean rehearsal, leaks≥1 on a seeded leak, per-seat filesystem violations detected, legitimate fingerprint writes not flagged | P0 | 4 | built | Synthetic: `pytest factory/tests/test_barrier_audit.py` (clean = 0 leaks; seeded leak caught; 12 per-seat filesystem cases). Pending: real BAND export on Day 0 (check `unrecognised=` and adjust `transcript.py`) |
| A11 | One full rehearsal with zero human messages after dispatch and zero approval prompts | P0 | 7 | built (dry run) | Scripted full loop through every seat's `bin/fx`: `pytest factory/tests/test_dryrun.py` (audit PASS, leaks=0, seeded breaches caught, metrics read). Pending: a real BAND rehearsal with zero prompts (`docs/RUNBOOK.md` R0) |
| A12 | Secrets: no keys in the repo or exported transcripts (`secrets_scan.py` clean) | P0 | 4 | built | `secrets_scan.py . --all` → SECRETS CLEAN; must be re-run on room.json in R2 |
| A13 | metrics.py and mutate.py produce reports on the rehearsal output | P1 | 6 | built (tests) | `pytest factory/tests/test_measure.py`: metrics on a synthetic run (time, tickets, blocks, rulings, sealed, measured/estimated/unknown cost labels, provider usage export); mutate end to end through Docker (kill, survive, baseline-failing probe excluded). Pending: run both on rehearsal output |
| A14 | The Examiner sandbox resets the product through the control address, and still can't run container commands | P0 | 3, 5 | built (tests) | control reset tested (`test_control_reset_restarts_from_clean_state`); Examiner deny rules keep containers out. Pending: SEATS.md §4 row A14 in a rehearsal |
| A15 | Playwright and Chromium run with no network inside the Examiner sandbox, or the fallback is documented | P0 | 5, 7 | built (tool) | `browser_check.py` → `BROWSER PASS engine=node-playwright ... viewports=360,1280` in the dev container; fallback line tested. Pending: `--expect-offline` inside the Examiner sandbox |
| A16 | Exporting the seed manifest gives a tree with no `stage-N/`, no keys, and zero banned-word hits | P0 | 5 | built | `seed_export.py` (`test_seed_export_*`: real repo export, ref-not-worktree, stage folder, credential, masked task term, path escape). Pending: tag `factory-v1.0` and export |
