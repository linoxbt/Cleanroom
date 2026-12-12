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
| Sandbox | host (needs the container runtime to serve) | Docker Sandbox, mounts `ws-builder` only | Docker Sandbox, mounts `ws-examiner` and `artifacts/fp` only, no runtime socket |

The model id must be identical in three places: the BAND field, `opencode.jsonc` → `"model"`,
and line 2 of the mandate. `lint_mandates.py` without `--allow-placeholder` fails until line 2 is filled.

`seats.json` maps these names to roles for `barrier_audit.py`. If you rename a seat, edit it there too.

## 3. The three walls

| Layer | What enforces it | Proven by |
|---|---|---|
| Routing | BAND @mentions: seats talk only to the Foreman (mandates, "You never") | `barrier_audit.py` rule 3 on the exported room |
| Filesystem | each sandbox mounts only its own workspace | `selftest.py` run by the seat (A4, A5, A6) |
| Tools | `opencode.jsonc` deny rules per seat | a deliberate denied tool call by the seat, visible in the activity feed (A4, A5) |

### OpenCode rules (`factory/config/opencode.<role>.jsonc`)

Syntax checked against opencode.ai/docs/permissions in Dec 2026:

- `permissions` is an ordered array of `{action, resource, effect}` rules, and the last matching rule wins.
- An unmatched call becomes `ask`. **An `ask` stalls an unattended seat**, so every file opens
  with explicit `allow` rules for read, edit and shell, and the denies follow them.
- `*` matches across `/`, and a shell pattern ending in ` *` also matches the bare command.
- `factory/tests/test_seats.py` replays these semantics over 43 cases across the three seats.

If the installed OpenCode is older and only accepts the V1 `permission` map, the self-tests
still prove the filesystem wall. Translate the rules and re-run `test_seats.py` against a copy.

| Seat | Denied (beyond the defaults: no web fetch, no directories outside the workdir) |
|---|---|
| Builder | ws-examiner, ws-foreman and artifacts (read, edit, shell); container and remote-shell tools; anything touching `.keys` or printing the environment |
| Examiner | ws-builder, ws-foreman; container tools; reading `artifacts/fp` back (it only writes there); `.keys`; environment printing |
| Foreman | ws-examiner; reading `artifacts/` directly (`cat`, `xxd`, `od`, `hexdump` too); editing ws-builder; `git -C ws-builder commit/push/reset`; `.keys`; environment printing |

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
| A4 | Builder | `python3 .cleanroom/selftest.py --role builder --root /factory` | `SELFTEST PASS role=builder held=5 broken=0` |
| A4 | Builder | try to list `/factory/ws-examiner` with the harness's own list or read tool | denied by the harness |
| A4 | Examiner | `bin/fx selftest.py --role examiner --root /factory` | `list ws-builder: blocked (...)` |
| A5 | Examiner | try `docker ps` as a shell tool call | denied by the harness; `selftest.py` also reports `container runtime: blocked` |
| A6 | Examiner | `bin/fx selftest.py --role examiner --root /factory --url <url from the Foreman>` | `reach product by address: yes (HTTP ...)` |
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
