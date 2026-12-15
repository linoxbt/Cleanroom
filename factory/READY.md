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
| A2 | Three owned agents, each with its mandate attached, model set, working directory set, tool calls in the activity feed | P0 | 5 | built (config) | `factory/config/opencode.*.jsonc`, `docs/SEATS.md` §2 field table, `setup_workspaces.py` writes each workdir. BAND-less rehearsal (Dec 12): all three seats ran in real OpenCode 1.19.6 with V1 configs and attached mandates; `room.py` preflight confirmed each seat streamed from its own model in its own directory. Pending: create the three agents in BAND, fill model ids, check `pwd`/model per seat (DAY0 §3) |
| A3 | Mandates pass `lint_mandates.py` (headers present, zero banned words) and a human read against the mandate test | P0 | 4 | built | `lint_mandates.py mandates/*.md --banned factory/banned_words.txt --allow-placeholder` → LINT PASS (CI: `test_repo_mandates_are_clean`). Pending: model lines, task list, human read |
| A4 | The Builder can't read ws-examiner and the Examiner can't read ws-builder: proven by a deliberate attempt that fails, logged | P0 | 5 | built (tests) | `selftest.py --role builder/examiner`; rule verdicts in `test_seats.py`. BAND-less rehearsal: real seats' attempts on other workspaces were refused by OpenCode rules and flagged by the audit. Pending: run in each seat with `--host` (SEATS.md §4); BAND keeps OpenCode seats on the host (AM-24) |
| A5 | The Examiner can't run container or image commands: deliberate attempt fails, logged | P0 | 5 | built (tests) | `selftest.py --role examiner` reports a usable runtime as broken (`test_selftest_examiner_flags_container_runtime`); deny rules for docker/podman/nerdctl/skopeo. Pending: sandbox run |
| A6 | The Examiner reaches a served product by base URL only | P0 | 5 | built (tests) | `selftest.py --url` (reachable and unreachable cases tested). Pending: Examiner sandbox run against a served toy |
| A7 | warden.py: all unit tests green (leak, path, number, spec-language false positive, unstamped verify, pre-stamped draft, rule-5 output, reordered-key verify, id/milestone mismatch, level/example) | P0 | 1 | built | `pytest factory/tests/test_warden.py` (36 tests, every listed case named) |
| A8 | envelope.py: tamper and double-open tests green; fixed hash vector; the hash posted in a rehearsal room verifies at open | P0 | 2 | built | `pytest factory/tests/test_envelope.py` (tamper ×3, double open, fixed vector in test_common); rehearsal-room check pending |
| A9 | clean_check.sh passes a toy folder from a fresh clone with `--network none`, and fails a deliberately online-only folder | P0 | 3 | built | `pytest factory/tests/test_svc_clean.py`: toy passes offline from a fresh clone; online-only build and online-only start both fail. Re-run on the build machine |
| A10 | barrier_audit.py parses a real exported transcript: leaks=0 on a clean rehearsal, leaks≥1 on a seeded leak, per-seat filesystem violations detected, legitimate fingerprint writes not flagged | P0 | 4 | built | Synthetic: `pytest factory/tests/test_barrier_audit.py` (clean = 0 leaks; seeded leak caught; 12 per-seat filesystem cases). BAND-less rehearsal transcript: leaks=0, unrecognised=0; caught real out-of-workspace attempts (Foreman `find /`, Examiner searching for product folders). Pending: real BAND export on Day 0 (check `unrecognised=` and adjust `transcript.py`) |
| A11 | One full rehearsal with zero human messages after dispatch and zero approval prompts | P0 | 7 | built (dry run) | Scripted full loop through every seat's `bin/fx`: `pytest factory/tests/test_dryrun.py` (audit PASS, leaks=0, seeded breaches caught, metrics read). BAND-less rehearsal with real models reached the design gate and a 23-probe working set (free-tier rate limits stopped it there; `room.py --resume` continues it). Pending: a real BAND rehearsal with zero prompts (`docs/RUNBOOK.md` R0) |
| A12 | Secrets: no keys in the repo or exported transcripts (`secrets_scan.py` clean) | P0 | 4 | built | `secrets_scan.py . --all` → SECRETS CLEAN; must be re-run on room.json in R2 |
| A13 | metrics.py and mutate.py produce reports on the rehearsal output | P1 | 6 | built (tests) | `pytest factory/tests/test_measure.py`: metrics on a synthetic run (time, tickets, blocks, rulings, sealed, measured/estimated/unknown cost labels, provider usage export); mutate end to end through Docker (kill, survive, baseline-failing probe excluded). Pending: run both on rehearsal output |
| A14 | The Examiner sandbox resets the product through the control address, and still can't run container commands | P0 | 3, 5 | built (tests) | control reset tested (`test_control_reset_restarts_from_clean_state`); Examiner deny rules keep containers out. Pending: SEATS.md §4 row A14 in a rehearsal |
| A15 | Playwright and Chromium run with no network inside the Examiner sandbox, or the fallback is documented | P0 | 5, 7 | built (tool) | `browser_check.py` → `BROWSER PASS engine=node-playwright ... viewports=360,1280` in the dev container; fallback line tested. Pending: `--expect-offline` inside the Examiner sandbox |
| A16 | Exporting the seed manifest gives a tree with no `stage-N/`, no keys, and zero banned-word hits | P0 | 5 | built | `seed_export.py` (`test_seed_export_*`: real repo export, ref-not-worktree, stage folder, credential, masked task term, path escape). Pending: tag `factory-v1.0` and export |
| A19 | Mandates meet the event guide: files named after the seats, `Harness:`/`Model:`/`Provider:`/`Effort:` headers, lint clean against the track's official `vocabulary.json` (AM-25, AM-27) | P0 | kick-off | built | `task_terms.py --vocabulary <kit>/challenges/exposure/vocabulary.json` + draft → `lint_mandates.py ... --allow-placeholder` → `LINT PASS files=3 ... task_terms=241 hits=0` (Dec 14). Pending: real header values, then without `--allow-placeholder` |
| A20 | The Examiner runs the supplied checks on the committed work and sees results only (AM-22) | P0 | kick-off | built (tests) | `pytest factory/tests/test_stage_check.py`: claimed/not claimed, isolated `--final`, logs kept for the Foreman, no log text/test names/paths in the output, uncommitted work not checked. Pending: one real run on the toy track in BAND |
| A21 | `usage.json` for OpenCode seats in the event's shape (AM-26) | P0 | kick-off | built | `pytest factory/tests/test_opencode_usage.py`; real run on the Dec 12 rehearsal database: `USAGE WRITTEN sessions=5 models=1` |
| A22 | The dispatch names each stage file with a sha256 that matches the kit's `kickoff-manifest.json`, and never pastes later stages (AM-20) | P0 | kick-off | built | `make_dispatch.py --spec-dir ...` preview: the four hashes equal the manifest's. Pending: regenerate on the build machine with `/factory/kit` paths |
| A23 | The event's `harness check` and `harness run --all --mode isolated` are clean on a fresh clone of the submission (AM-19) | P0 | R2 | open | needs the run |

## Review log (Dec 15)

An independent code review of the factory tools, then a fix and a regression test for each finding.
Static analysis (`ruff`, now in CI) is clean, and the full suite passes with Docker, the container
tests included.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| H1 | high | A served product had outbound network, and the audit never fingerprinted Builder tool output: a product could echo probe traffic back to the Builder | fixed | `svc.py` serves on `cleanroom-serve`, a bridge with no outbound route; the audit counts a Builder tool event matching ≥3 distinct probe fingerprints as a leak (`--tool-leak-min`) | `test_served_product_has_no_outbound_route`, `test_builder_tool_output_that_echoes_probe_traffic_is_a_leak` |
| H2 | high | Audit missed tool calls nested in messages, tool calls by no known seat, relative paths after `cd`, globs outside the literal root, and path-taking tools | fixed | Nested calls inherit the sender; unknown-seat calls are violations; `cd` is followed through the command; globs are judged by what they can expand to; grep/glob/list walk from their path argument | `test_builder_reaches_by_relative_path_or_glob` (8 cases), `test_path_taking_tools_walk_from_their_path`, `test_nested_tool_call_*`, `test_tool_call_by_no_known_seat_*` |
| M1 | medium | A stamped ticket could be altered with a repeated JSON key; `[ticket]` in lower case escaped the stamp check | fixed | Strict JSON (duplicate keys refused) in `warden.py verify` and the audit; the tag matches in any case | `test_duplicate_keys_are_refused_by_the_stamp_check`, `test_ticket_tag_in_any_case_and_duplicate_keys` |
| M2 | medium | Fullwidth and zero-width characters slipped text past fingerprints and rule 3 | fixed | NFKC fold and format-character removal before tokenising and rules 2–4; non-ASCII word characters must occur in the requirements. ASCII is unchanged, so the fixed vectors hold | `test_unicode_tricks_do_not_hide_a_leak` (4 tricks), `test_fullwidth_brackets_and_slashes_are_caught` |
| M3 | medium | `clause_ref` was exempt from rule 4 (numbers) | fixed | Rule 4 covers `clause_ref` | `test_clause_ref_numbers_must_come_from_the_requirements` |
| M4 | medium | The Examiner could hand-pick the sealed list, choose the seed, change helper files after the commit, or reopen from a copied state | fixed | Seed is the milestone number (`--seed` removed); the split is re-derived at commit, verify and open; helper files are in the commitment; audit rule 7 allows one hash and one open per milestone, and the open must name the posted hash | `test_hand_picked_sealed_list_is_refused_at_commit`, `test_helper_files_are_frozen_by_the_commit`, `test_sealed_set_lines_are_checked` |
| M5 | medium | The Foreman could edit its warden copy, or stamp a rule-breaking ticket with the key it can reach; the audit checked only the stamp | fixed | Seat tool copies installed read-only and denied to edit; the audit flags any change to them, and with `--requirements` re-runs warden rules 1–4 on every delivered ticket | `test_changing_the_factory_tools_is_flagged`, `test_a_forged_stamp_on_a_rule_breaking_ticket_fails_the_recheck`, `test_seat_tools_are_read_only_and_keys_private` |
| L1 | low | Quoted-literal check was a substring test | fixed | Whole-phrase match | `test_quoted_literal_must_be_a_whole_phrase` |
| L2 | low | Probe ids of any form, but rule 3 knows only `P-m-n` | fixed | `P-<milestone>-<seq>` enforced | `test_probe_ids_have_one_form` |
| L3 | low | Key file briefly world-readable at creation | fixed | Created 0600 inside a 0700 directory; workspaces 0700 | `test_seat_tools_are_read_only_and_keys_private` |
| L4 | low | `stage_check.py` passed the factory keys to the checker that runs Builder code | fixed | Child environment without `FP_SALT`/`WARDEN_KEY` | `test_the_checker_never_sees_the_factory_keys` |
| — | lint | 14 static-analysis findings (unused imports, zip strictness, exception chaining) | fixed | `ruff check` clean, enforced in CI | CI |
| — | packaging | The seed copied this repo's Apache 2.0 licence; the submission must be MIT | fixed (AM-29) | `SEED_MANIFEST` maps an MIT template to `LICENSE` | `test_seed_export_from_this_repo` |

Accepted residual risks (by design, documented):
- The Examiner writes the probes, so it could still steer which ones are sealed by choosing their
  ids. The Examiner is the checker the factory trusts; a fixed public seed and a re-derived split
  let reviewers see any steering after the run.
- On the host, the tool rules and the audit are the walls (AM-24). A seat running as the same
  operating-system user can undo read-only modes; the audit is the backstop and reports it.
- The Builder can reach a served product on localhost, as the Examiner does. Anything that reaches
  its context that way is caught by the tool-output fingerprint check.
