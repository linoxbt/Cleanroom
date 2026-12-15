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
- The Builder could reach a served product on localhost in host mode. Superseded by review 2: its
  tool rules deny the serve ports and the audit flags any contact.

## Review log, second pass (Dec 15)

A second independent review re-tested every earlier fix and looked for regressions, running setup
as an unprivileged user and replaying the real rehearsal room. Each finding below has a fix and a
regression test that fails on the old code. The full suite passes with Docker (577 tests); `ruff`,
the config check, the mandate lint (generic and task lists), the secrets scan and the seed export
are clean. Replaying the Dec 12 rehearsal room removes 6 false positives and keeps its 8 real
breaches.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| B1 | critical | Setup failed for any non-root user: the Builder's tool folder was sealed read-only before its command card was written | fixed | `.cleanroom` is made writable at the start of a run and sealed after the card and mandate are in place | `test_setup_runs_and_reruns_as_an_unprivileged_user` (runs as `nobody`: setup, re-run with mandates, `--fresh`) |
| B2 | high | Git run inside the Builder's repository (freeze, serve, stage check) ran programs its `.git/config` names (fsmonitor, hooks, filters) in processes holding the keys | fixed | Factory scripts read the Builder's repository only through a private `clone --mirror --no-local` with program-running settings overridden and keys scrubbed; the freeze note hashes worktree bytes instead of `git status`; `bin/fx` loads keys only for the warden, fingerprint and audit scripts | `test_builder_git_config_never_runs_in_factory_scripts` (4 paths), `test_fx_wrapper_loads_keys_without_exposing_them` |
| B3 | high | The tool-output leak check failed ordinary Builder work: its own tests share stock idioms with probes | fixed | Only tool output is scored, minus wording the Builder wrote itself | `test_builder_own_code_is_not_a_tool_leak`, `test_builder_writing_probe_like_code_is_judged_by_output_only` |
| B4 | high | The audit flagged reads the seats are told to make (Foreman: kit and check logs; Examiner: kit challenges); requirements could not span files | fixed | The audit mirrors the seats' tool rules; `--requirements` takes several files or folders | `test_reads_the_seats_are_told_to_make_are_allowed` (6), `test_reads_outside_the_seats_rules_stay_flagged` (5), `test_requirements_can_come_from_several_files_and_folders` |
| B5 | high | Shell forms hid reach: subshells, `{ }`, `cd --`, `sh -c`, walks after `cd` with no path | fixed | Commands are parsed into simple commands with the directory each runs in; shell `-c` and `eval` bodies are followed; a walk with no path starts at the current directory | `test_builder_reach_through_shell_forms_is_flagged` (13), `test_builder_ordinary_shell_work_is_not_flagged` (6) |
| H1 rest | high | The Builder could contact the served product directly in host mode | fixed | Builder tool rules deny the serve ports; the audit learns served ports from the room and flags any Builder contact; the Builder's card names the ports | `test_builder_contacting_the_served_product_is_flagged` (3), `test_served_ports_are_learned_from_the_room`, config verdicts |
| B6 | medium | Tamper rule false positives: `sed -n`/`perl -ne` reads, copies out of the tools folder | fixed | Copy destination by position (`-t` aware); sed/perl count only with `-i`; inline interpreter writes are caught | `test_tamper_rule_ignores_ordinary_reads_and_copies` (7), `test_tamper_rule_catches_changes_in_any_form` (8) |
| B7 | medium | Code content (relative imports) in a written file read as a path breach | fixed | Write/edit tools are judged by their target path | `test_builder_writing_relative_imports_is_not_a_path_breach` |
| B8 | medium | Untagged tickets escaped the stamp check | fixed | Any JSON object with a `ticket_id` or `stamp` in a message to the Builder is checked; mandate and card say to tag | `test_untagged_tickets_are_checked_too`, `test_extract_tickets_finds_tagged_untagged_and_broken` |
| B9 | medium | Every non-probe file was frozen (an edited index blocked the open); a malformed probe id was skipped | fixed | Notes, hidden files and caches are not helpers; a new helper is refused unless it is in a later milestone's `m<k>/`; a malformed id is refused | `test_helper_files_are_frozen_by_the_commit`, `test_malformed_probe_id_is_refused_not_skipped` |
| B10 | medium | OpenCode tool parts and OpenAI tool calls were dropped silently | fixed | Both shapes are read (results joined by call id); an unreadable tool-shaped object counts as unrecognised | `test_opencode_and_openai_tool_shapes_are_read` |
| B11 | low | Odd room text crashed the audit | fixed | Bad ratios are reported as violations; malformed events are a clean error | `test_odd_room_text_is_reported_not_crashed`, `test_malformed_normalised_events_are_a_clean_error` |
| M2/L2 rest | low | Grapheme joiner and variation selectors split words; Unicode dashes hid probe ids; `«»` quotes were not literals | fixed | The fold drops combining marks and maps every dash to `-`; ten quote styles are literals | `test_unicode_tricks_do_not_hide_a_leak` (6), `test_probe_ids_with_unicode_dashes_are_caught` (4), `test_other_quote_styles_are_literals_too` (5) |
| M4 rest | low | Sealed probes could be run before the open | fixed | The audit flags a probe run on `mN.sealed` before that milestone's `[SEALED-OPEN]` | `test_running_sealed_probes_before_the_open_is_flagged` |

Accepted after the second pass (documented, low):
- Numbers spelled out in words pass rule 4. Rule 5 still fingerprints the sentence they sit in.
- `envelope.py open --runner` runs the command the Examiner names; the command is in the room.
- Open on the run machine until checked (medium): a served product has no route to the internet,
  but it may still resolve names through Docker's DNS and reach listeners on the host through its
  network's gateway. The seats run on the host (AM-24), so a Builder that planted code in the
  product and ran a listener could receive probe traffic. Doing so takes deliberate code in two
  places, which the room record shows, and anything the Builder then reads back is scored by the
  tool-output check. The Day-0 checklist (`docs/DAY0.md` §3) tests both paths on the real machine
  and gives the host firewall rule that closes them. This container could not run that test.

## Review log, third pass (Dec 15)

A third independent review re-tested the second-pass fixes (B1, B3, B4, B7 and B11 held; B2, B5,
B6 and the H1 and M4 residuals were partly fixed) and found the items below. Each has a fix and a
regression test. The full suite passes with Docker (642 tests); `ruff`, the config check, the
mandate lint (generic and task lists), the secrets scan and the seed export are clean. Replaying
the Dec 12 rehearsal room gives the same findings as the second-pass code.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| B-1 | high | Reach the audit and rules missed: a link to the root (`ln -s /factory f`), `os.chdir` in inline code, a `cd` inside `( )` or before `&` treated as lasting | fixed | Subshell and background `cd` no longer move the base; links to the root or into a forbidden workspace are flagged; a forbidden workspace's name anywhere in a tool call is flagged; the Builder's rules deny that name anywhere in a command, and `ln` | `test_third_review_reach_forms_are_flagged` (6), `test_third_review_ordinary_shell_work_stays_clean` (3), config verdicts (7) |
| B-2 | high | The served product reached by a computed port (`$((18079+1))`, `${P}0`) or a container address (172.16/12) | fixed | Network commands naming a bridge address or a computed address count as contact; the Builder's rules deny bridge addresses | `test_computed_and_container_addresses_count_as_contact` (4), config verdicts |
| B-3 | medium | `bin/fx` passed the caller's environment (PYTHONPATH, PATH, BASH_ENV, LD_PRELOAD) to processes holding keys; the kit settings file was sourced after the keys and could replace them; tamper gaps (`sed -Ei`, `&>`, `>|`, `find -exec`, `python3 - <<EOF`, a tool moved out of its folder) | fixed | `bin/fx` runs each script under `env -i` with an allow-list, the interpreter and search path fixed at setup, and `python3 -E -s`; the settings file is read line by line, only `CLEANROOM_*` names, before the keys; every seat's `.cleanroom` is sealed; the tamper rule covers the forms listed and loader variables; Foreman and Examiner rules deny loader variables | `test_fx_runs_scripts_in_a_clean_fixed_environment`, `test_third_review_tamper_forms_are_flagged` (9), `test_third_review_ordinary_work_is_not_tampering` (5) |
| B-4 | medium | Setup followed a link a seat planted (its `.cleanroom` pointing at the Examiner's probes): it wrote, copied and chmodded there | fixed | Setup removes any link between the factory root and each path before writing, copying or changing modes | `test_setup_does_not_follow_links_a_seat_planted` |
| B-5 | medium | The mirror relied on git's own fix for lazy fetches from a partial-clone source | fixed | `GIT_NO_LAZY_FETCH=1`; a source whose config uses include, a promisor remote or partial clone, or whose `.git` is a pointer or link, is refused | `test_mirror_refuses_a_source_that_pulls_in_other_config_or_remotes` (4), `test_mirror_refuses_a_git_pointer_file` |
| B-6 | medium | Tool results joined by call id across the whole room: repeated ids (`call_1` in every session) put one seat's output on another's call | fixed | A result joins the nearest earlier call with that id that has no output; an unmatched result counts as unrecognised | `test_repeated_call_ids_join_the_nearest_open_call` |
| B-7 | medium | The freeze note's worktree read hung on a FIFO and followed a folder swapped for a link | fixed | Files are read with `O_NOFOLLOW` and `O_NONBLOCK`, regular files only, size-capped; a link on the way counts as a change | `test_freeze_check_does_not_block_or_follow_links_in_the_worktree` |
| B-8 | low | A multi-line error message made the summary line raise | fixed | Summary lines fold line breaks to ` \| ` | `test_summary_folds_line_breaks_from_tool_output` |
| B-9 | low | The port check fired on a port number in plain text (a note, a grep, code written to a file) | fixed | Only network commands, or inline code that opens a connection, count; edit tools never do | `test_a_port_number_without_a_network_command_is_not_contact` (3) |
| B-10 | low | Ticket extraction was quadratic on deeply nested text; a bare `{"stamp": "<date>"}` counted as a ticket | fixed | Decoding is tried only at a tag or near a ticket key, capped per message; an untagged object needs a `ticket_id`, or a stamp with two other ticket fields | `test_ticket_extraction_is_bounded_and_ignores_plain_dates` |
| B-11 | low | A relative `cd` from an unknown directory was resolved from `/` | fixed | The directory stays unknown | `test_third_review_ordinary_shell_work_stays_clean` |
| M4 rest | low | A probe run with no `--list` (or `--milestone` at or past a closed set) included sealed probes | fixed | The audit flags such a run while a posted sealed set is unopened | `test_running_all_probes_while_a_sealed_set_is_closed_is_flagged` |
| M2 rest | low | Hangul fillers and the braille blank split words | fixed | The fold drops them | `test_fold_drops_blank_letters` (5) |

Accepted after the third pass (documented, low):
- B-12: git refuses a repository it calls of dubious ownership, and an amended commit that is no
  longer reachable from a ref cannot be served. Both stop the step with a clear error.
- B-13: notes (`.md`) and hidden files in the probe folder are not hashed into the sealed set, and
  a later milestone's helper (`m<k>/`) can be imported by an earlier probe. Neither changes which
  probes are sealed or what they check.

What the third pass does not change (stated plainly): the seats run on the host as one OS user
(AM-24). Tool rules match command text and the audit reads the room afterwards, so a seat that
deliberately disguises a path or a key read (building a name from pieces, writing a script that
does it and then running the script) can still do it; the audit records the tool calls, but cannot
prove what a disguised one did. File modes do not stop a process running as the same user. The
wall that closes this is the OS: run the Builder seat as its own user, or in its own sandbox, so
the 0700 workspaces and key files are out of its reach. `docs/DAY0.md` §3 describes the option.

## Review log, fourth pass (Dec 15)

A fourth independent review checked the third-pass fixes and found 3 high, 6 medium and 7 low
items. Each high and medium item, and each low item marked fixed, has a fix and a regression test
(31 of the 33 new audit tests fail on the third-pass code; the other 2 confirm cases it already
got right). The full suite passes with Docker (688 tests); `ruff`, the config check, the mandate
lint (generic and task lists), the secrets scan and the seed export are clean. Replaying the
Dec 12 rehearsal room gives the same findings as before.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| H1 | high | Real exports carry a shell command inside an object (`{"command": ..., "description": ...}`); the new shell-parsed checks read the object and found nothing, and the served-port check regressed | fixed | Every check reads a shell tool's command (run from its `workdir`), never the free-text description; a web tool's URL is judged too | `test_structured_tool_input_is_checked_as_a_command` (7), `test_free_text_in_a_tool_input_does_not_name_a_workspace` |
| H2 | high | A root link by `/usr/bin/ln -s -t . /factory` or `ln -st`, or by `symlinkSync`/`os.chdir` in inline code, passed the rules and the audit | fixed | The audit reads `ln -t`; inline code that links, changes into, lists or globs the root or another workspace is flagged; the Builder's rules deny `*/ln *`, `*\ln *` and `*symlink*` | `test_links_and_code_that_reach_the_root_are_flagged` (4), config verdicts |
| H3 | high | The network-only port check missed literal served addresses in `node -e`, `xargs curl`, `ruby`, `php`, `git ls-remote` | fixed | A served port in an address counts in any command except one made only of text commands; a bare port counts after a network tool; a Builder file write that holds the served address is flagged | `test_literal_served_addresses_count_in_any_command` (5), `test_a_served_address_written_into_a_builder_file_is_flagged` |
| M1 | medium | The Builder testing its own server (`localhost:$PORT`, `${APP_PORT:-3000}`, `$((i+1))` in a path) was flagged | fixed | A computed port counts only when it works out to a served port (simple arithmetic, or a variable set in the same command) | `test_the_builders_own_server_is_not_the_served_product` (4) |
| M2 | medium | `bash -x bin/fx`, `SHELLOPTS=xtrace` and an exported `exec` function printed the keys | fixed | `bin/fx` runs as `#!/bin/bash -p` (no imported functions, BASH_ENV or SHELLOPTS), refuses to run through a shell, switches tracing off, fixes PATH and IFS; the audit flags any 16 characters of a key anywhere in the room, and these overrides; Foreman and Examiner rules deny them | `test_fx_refuses_to_run_through_a_shell`, `test_key_material_anywhere_in_the_room_is_flagged`, `test_shell_start_up_overrides_are_flagged` (2), config verdicts |
| M3 | medium | Ticket decoding could be used up by decoy braces before a tagged ticket; a ticket key far from its brace was missed | fixed | Tagged starts are always decoded; untagged candidates are the braces just before each ticket key; an exhausted budget counts as a broken ticket | `test_tickets_behind_decoys_or_long_fields_are_still_found` |
| M4 | medium | `probe_runner.py run --help` counted as running sealed probes; a listed run excused an unlisted one in the same line | fixed | Each command is judged on its own; only a `run` with `--url` and no `--list` counts | `test_sealed_run_check_reads_each_command` (3) |
| M5 | medium | Setup still copied through a link planted inside a tool folder | fixed | Every link inside a tool folder is removed before copying | `test_setup_does_not_follow_links_a_seat_planted` (extended) |
| M6 | medium | The serve network's addresses were Docker's choice and could fall outside 172.16/12 | fixed | `svc.py` pins `172.31.250.0/24` and refuses an existing network on another subnet; the Day-0 firewall rule names it | `test_served_product_has_no_outbound_route` (asserts the subnet) |
| L1 | low | A description or to-do item naming another workspace counted as reaching it | fixed | Only command lines are searched for workspace names | `test_free_text_in_a_tool_input_does_not_name_a_workspace` |
| L2 | low | With interleaved calls of one id, a result with no sender went to the wrong seat | fixed | A result joins a call of its own sender; with several seats and no sender it is not guessed | `test_interleaved_calls_with_one_id_are_not_guessed` |
| L3 | low | A linked worktree's `commondir` hid partial-clone settings; the clean-build clone was not hardened | fixed | `commondir` is refused; `clean_check.sh` clones with the same overrides and refusals | `test_mirror_refuses_a_linked_worktree_common_dir`, clean-check suite |
| L4 | low | `find ... \| xargs sed -i` and `-exec sh -c 'sed -i ...'` escaped the tamper rule; `-empty -delete` and copies out of the tree were flagged | fixed | Piped and shell `-exec` changes count; empty-only walks and copies out do not | `test_find_walks_that_change_tools` (4) |
| L5 | low | The Claude Code fallback configs lacked the new rules | fixed | They carry every shell deny and tool-folder edit deny of the OpenCode rules; bridge address blocks are spelled out without `?` | config check |
| L6 | low | `env -i` dropped proxy, CA, Docker TLS, `NODE_PATH` and `CLEAN_CHECK_PROBE_IMAGE` settings | fixed | Added to the allow-list | `test_fx_runs_scripts_in_a_clean_fixed_environment` |
| L7 | low | `* ln *` also denies harmless text such as a commit message containing " ln " | accepted | A denied command fails visibly and the seat rewords it | — |

The limit stated after the third pass still applies: seats run as one OS user, so a deliberately
disguised command can still reach what the rules and the audit look for by name. The Day-0 option
to run the Builder as its own user closes it.

## Review log, fifth pass (Dec 15)

A fifth review verified the fourth pass. It confirmed H1, H2, M1, M2 and M4 to M6 and all low
items closed, ran every script on the command cards through `bin/fx` from each workspace, and
found 3 high items caused by the fourth pass plus 2 earlier false positives. Each has a fix
and a regression test (all 14 new tests fail on the fourth-pass code). The full suite passes
with Docker (706 tests); `ruff`, the config check, the mandate lint (generic and task lists), the
secrets scan and the seed export are clean; the Dec 12 replay gives the same findings.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| R5-1 | high | The inline-code check flagged ordinary one-liners (a `'/'` anywhere in code using glob, walk or readdir) | fixed | Only the path argument of a link, chdir, walk, list or glob call counts, matched on word boundaries | `test_ordinary_one_liners_are_clean` (6) |
| R5-2 | high | A served port given apart from its host (`socket.create_connection(('127.0.0.1', 18080))`, `{port: 18080}`) was not contact | fixed | A served port anywhere in a Builder command that is not plain text counts (the Builder's rules already deny such commands); `cd`, `pwd`, `ls` count as plain text | `test_a_bare_served_port_in_code_counts` (4), `test_a_text_only_command_with_a_workdir_is_not_contact` |
| R5-3 | high | Abbreviated flags (`--ur` for `--url`) hid a sealed run from the audit | fixed | No script accepts an abbreviated flag | `test_flags_are_never_abbreviated` |
| R5-4 | high (earlier) | `Object.keys(` and `d.keys()` counted as reading the key folder, in the audit and the tool rules | fixed | The key folder is matched as a path (`.keys/`, `.keys` before a space, quote or the end, `cleanroom.env`) | `test_ordinary_one_liners_are_clean`, config verdicts |
| R5-5 | medium (earlier) | The Foreman running the audit as its card shows counted as touching the fingerprint folder | fixed | The audit script is allowed there, like the warden | `test_the_foreman_running_the_audit_on_its_card_is_clean` |
| M3 rest | medium | A ticket whose first field holds many `{` was missed | fixed | Up to 64 braces before each ticket key are tried | `test_a_ticket_with_braces_in_a_field_is_still_found` |

### Verification of the fifth pass (Dec 15)

A scoped review of the fifth-pass commit alone, high severity only, found 3 regressions it
caused and 1 earlier hole it widened. Each has a fix and regression tests (16 of the new tests
fail on the fifth-pass code). The full suite passes with Docker (745 tests); `ruff`, the config
check, the mandate lint (both lists), the secrets scan and the seed export are clean; the Dec 12
replay gives the same findings on the fifth-pass and the current code.

| # | Severity | Finding | Status | Fix | Tests |
|---|---|---|---|---|---|
| V5-1 | high | `cd .keys` + newline + `(rev *)` read a key file past both the tool rules and the audit (a newline before `(` looked like `d.keys (`) | fixed | Tool rules deny any `.keys` again (inline `Object.keys(` is refused; seats put such code in a file). The audit ignores `.keys` only as a method call: after a name and straight before `(` | `test_the_key_folder_in_any_shell_form_is_a_key_read` (16), config verdicts |
| V5-2 | high | Builder inline code reading another workspace through `Path('..')`, `os.path.join('..', ...)`, `r='/factory'` or `'ws-'+'examiner'` was no longer flagged | fixed | Any path literal in inline code that resolves to the root, or to or into another seat's workspace, counts, and so does a literal that starts another seat's workspace name; paths inside the seat's workspace stay clean | `test_inline_code_naming_a_path_outside_the_workspace_counts` (5), `test_inline_code_inside_the_workspace_stays_clean` (3) |
| V5-3 | high | `ls "$(curl -s localhost:18080/...)"` counted as a plain-text command, so contact went unflagged (also `cd`, `pwd`, `echo` with a substitution) | fixed | A command with `$(`, a backtick, `<(` or `>(` is never plain text | `test_a_substitution_inside_a_text_command_is_contact` (5) |
| V5-4 | high (earlier, widened) | The Foreman read fingerprints unflagged by naming `warden.py` or `barrier_audit.py` in a comment | fixed | The exemption holds only when every command naming the fingerprint folder is a run of one of those scripts, with no substitution | `test_the_foreman_naming_a_script_does_not_excuse_a_fingerprint_read` (5), `test_the_foreman_card_check_with_fingerprints_is_clean` |

Checked and not high: bare served-port false positives (`git checkout a18080f`) are possible but
the Builder's tool rules already refuse any command with a served port; no command card or doc
uses an abbreviated flag; 64 braces per ticket key is a constant-factor cost (capped decodes).
