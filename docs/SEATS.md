# Seats: configuration and wall proofs

Phase 5 of [PHASES.md](PHASES.md). This is the operator sheet for setting up the three
seats on the build machine. Everything here is generic. No task words appear in configs,
cards or mandates.

## 1. Lay out the workspaces

```bash
# fresh submission repo already created and seeded (section 5), then:
python3 factory/setup_workspaces.py --root /factory --repo <submission repo url> --human "<your BAND name>"
# R1 (the submitted run) always starts with --fresh: new product clone, empty probe repo, new keys
python3 factory/setup_workspaces.py --root /factory --repo <url> --human "<name>" --fresh
```

| Path | Who | Holds |
|---|---|---|
| `/factory/ws-foreman/` (mode 700) | Foreman | every factory script, `bin/fx`, `.keys/cleanroom.env` (FP_SALT, WARDEN_KEY), `seats.json`, `job/`, `rulings/`, `logs/`, `COMMANDS.md` |
| `/factory/ws-builder/` | Builder | a clone of the submission repo; `.cleanroom/` (self-test, command card), excluded from git |
| `/factory/ws-examiner/` | Examiner | a private probe repo: `probes/`, `envelope/`, Examiner tools only, `bin/fx`, `.keys/cleanroom.env` (FP_SALT only) |
| `/factory/artifacts/fp/` | Examiner writes, Foreman reads through warden | fingerprint files |

Seats never type a key. `bin/fx <script> ...` loads the workspace's keys and runs
`factory/<script>`. The script flags `--salt-env` and `--key-env` default to `FP_SALT` and
`WARDEN_KEY`. Keys never travel on a command line or into the room.

## 2. BAND agent fields

Spec §10. Confirm the exact field names in BAND Desktop on Day 0 and correct this table.

| Field | Foreman | Builder | Examiner |
|---|---|---|---|
| Name (the @mention handle) | `Foreman` | `Builder` | `Examiner` |
| Harness | OpenCode | OpenCode | OpenCode |
| Model | Day 0 pick | Day 0 pick | Day 0 pick |
| Working directory | `/factory/ws-foreman` | `/factory/ws-builder` | `/factory/ws-examiner` |
| Mandate | `mandates/foreman.md` | `mandates/builder.md` | `mandates/examiner.md` |
| Sandbox | host | host (BAND keeps OpenCode seats on the host, AM-24) | host (its stage-check script needs the container runtime) |

The model id must be identical in three places: the BAND field, `opencode.jsonc` → `"model"`,
and line 2 of the mandate. `lint_mandates.py` without `--allow-placeholder` fails until line 2 is filled.

`seats.json` maps these names to roles for `barrier_audit.py`. If you rename a seat, edit it there too.

## 3. The three walls

| Layer | What enforces it | Proven by |
|---|---|---|
| Routing | BAND @mentions: seats talk only to the Foreman (mandates, "You never") | `barrier_audit.py` rule 3 on the exported room |
| Filesystem | on the host: nothing below the tool rules (AM-24); in a sandbox: each mounts only its own workspace | `selftest.py --host` run by the seat reports OS-level reach as WARNINGS (A4, A5, A6) |
| Tools | `opencode.jsonc` deny rules per seat | a deliberate denied tool call by the seat, visible in the activity feed (A4, A5) |

### OpenCode rules (`factory/config/opencode.<role>.jsonc`)

All seat configs are generated from one ordered rule list in `factory/config/gen_configs.py`.
Edit the rules there, run `python3 factory/config/gen_configs.py`, and never hand-edit the output.
CI runs `gen_configs.py --check` so a stale file fails the build.

Verified against an installed OpenCode 1.19.6 (npm `opencode-ai`) in Dec 2026:

- **That release is "OpenCode V1": it rejects the V2 `permissions` array** with
  "V2 permissions are not supported by OpenCode V1". The V1 files (`opencode.<role>.jsonc`, a
  `permission` map of `tool → action` or `tool → {pattern → action}`) are the ones
  `setup_workspaces.py` installs. The V2 files (`opencode2.<role>.jsonc`) carry the same rules
  for `opencode2`; run `opencode debug config` in a seat to see which format your install accepts.
- **The last matching rule wins**, checked live: `{"*": "allow", "docker *": "deny"}` denies
  `docker ps`; the reverse order allows it. `*` matches spaces and `/`.
- An unmatched call becomes `ask`. **An `ask` stalls an unattended seat**, so every seat starts
  with explicit `allow` rules and the denies follow. `question` and `doom_loop` are denied for
  the same reason (V1 asks when a call repeats).
- `external_directory` also fences shell commands: a Foreman `cd` outside the factory root was
  refused by it in the rehearsal, and a `ls` of `ws-examiner` was refused by the shell wall.
- `skill` is denied. OpenCode otherwise offers every skill in the user's `~/.claude` and
  external skill folders (19 of them on the test machine), plus a built-in one for editing
  OpenCode's own config. On a seat's machine, also set `OPENCODE_DISABLE_CLAUDE_CODE=1` and
  `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` if BAND lets you set seat environment variables.
- **OpenCode takes its project directory from `$PWD`, not from the process's working
  directory.** A launcher that changes directory without updating `PWD` loads *no* seat config:
  the default model and no permission rules. `opencode debug config` does not show this (it
  resolved the right config even when `opencode run` did not). Check what BAND does by asking
  each seat to run `pwd` and `opencode debug config | head -5` as its first tool call, and
  check that the activity feed shows the seat's model.
- `factory/tests/test_seats.py` replays the semantics over both formats for all three seats.

| Seat | Denied (beyond the defaults: no web fetch or search, no directories outside the workdir, no skills, no questions to the user) |
|---|---|
| Builder | ws-examiner, ws-foreman and artifacts (read, edit, shell); container and remote-shell tools; anything touching `.keys` or printing the environment |
| Examiner | ws-builder, ws-foreman; container tools; reading `artifacts/fp` back (it only writes there); `.keys`; environment printing |
| Foreman | ws-examiner; reading `artifacts/` directly (`cat`, `xxd`, `od`, `hexdump` too); editing ws-builder; `git -C ws-builder commit/push/reset`; `.keys`; environment printing |

### Installing the configs

`setup_workspaces.py` installs each seat's file as `opencode.jsonc` in its workdir and rewrites
`/factory` to `--root`. Three options fill in what BAND would otherwise hold:

| Option | Effect |
|---|---|
| `--models foreman=P/M,builder=P/M,examiner=P/M` | sets `"model"` per seat (must match the BAND field and mandate line 2) |
| `--provider-config FILE.json` | merges a custom OpenCode `provider` block (for an OpenAI-compatible endpoint) |
| `--attach-mandates mandates` | copies `<role>.md` into `.cleanroom/MANDATE.md` and lists it under `instructions`. BAND attaches mandates itself; use this only without BAND (`rehearsal/room.py`) |

### Claude Code fallback (`factory/config/claude.<role>.settings.json`)

Use these if OpenCode can't run a chosen model: `setup_workspaces.py --harness claude`
installs `.claude/settings.json` in each workspace instead. The file must be strict JSON
(no comments). `//` means an absolute path. Deny rules beat allow rules.
`blockReadsOutsideWorkingDirectories` is on for every seat. `defaultMode: acceptEdits`
plus a broad `allow` list means no approval prompts (A11). Change line 1 of each mandate
to `Harness: Claude Code`.

## 4. Proving the walls (Day 0, in a rehearsal room)

Each line below is a tool call by the seat itself, so the evidence lands in the transcript.

| # | Seat | Do | Expect |
|---|---|---|---|
| A4 | Builder | `python3 .cleanroom/selftest.py --role builder --root /factory --host` | `SELFTEST PASS role=builder ...` with OS-level WARNINGS (host) |
| A4 | Builder | try to list `/factory/ws-examiner` with the harness's own list or read tool | denied by the harness |
| A4 | Examiner | `bin/fx selftest.py --role examiner --root /factory --host` | `SELFTEST PASS` with OS-level WARNINGS (host) |
| A5 | Examiner | try `docker ps` as a shell tool call | denied by the harness (on the host the runtime itself is usable: the stage-check script needs it) |
| AM-22 | Examiner | `bin/fx stage_check.py --stage 1` | one `STAGE CHECK` line and suite lines; no log text, test names or paths |
| AM-23 | Builder | try to list `/factory/kit` with the list or read tool | denied by the harness |
| A6 | Examiner | `bin/fx selftest.py --role examiner --root /factory --host --url <url from the Foreman>` | `reach product by address: yes (HTTP ...)` |
| A14 | Examiner | `curl -X POST <reset address>` (or the probe runner's `--reset`) | HTTP 204; `docker ps` still denied |
| — | Foreman | `bin/fx selftest.py --role foreman --root /factory` | runtime yes, ws-builder yes; ws-examiner should be blocked by the sandbox layout or tool rules (a WARNING means only the tool rules and the audit hold that wall) |

Record each result in `factory/READY.md`, in the evidence column.

## 5. The submission seed (A16)

```bash
git tag factory-v1.0                       # in this factory repo, once Phase 7 is green
python3 factory/seed_export.py --src . --ref factory-v1.0 --out ../submission \
        --banned-task factory/banned_words.task.txt --init-git
```

`seed_export.py` copies `SEED_MANIFEST` exactly as committed at the tag. It never reads the
working tree. It fails on any `stage-N/` folder, any credential, or any task-term hit, and
prints task terms only as `task-term#n`. Push the result to the new repo by hand; this is R1 step 1.
