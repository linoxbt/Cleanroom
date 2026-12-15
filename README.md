# Cleanroom

**A dark software factory in which the agent that writes the code never sees the tests that judge it, and every run proves it.**

Cleanroom is Mirror Labs' entry for the Starfield Labs × BAND Dark Factory Hackathon (December 14–21, 2026). Three AI agents share one BAND room. A **Foreman** coordinates, a **Builder** writes the product, and an **Examiner** writes and runs the checks. One human message starts the run. After that, no person touches the product, and nothing the Examiner knows about its checks reaches the Builder.

This repository holds the **factory**: the mandates, seat configurations, enforcement tooling and operating procedures. It holds no product code. The submission repository is created fresh for each run and seeded from a frozen tag of this one; the seats build the product there.

---

## Contents

- [Why Cleanroom](#why-cleanroom)
- [How it works](#how-it-works)
- [The information barrier](#the-information-barrier)
- [Repository layout](#repository-layout)
- [Toolchain](#toolchain)
- [Getting started](#getting-started)
- [Running the factory](#running-the-factory)
- [Engineering conventions](#engineering-conventions)
- [Testing and continuous integration](#testing-and-continuous-integration)
- [Security and hygiene](#security-and-hygiene)
- [Documentation](#documentation)
- [Project status](#project-status)
- [License](#license)

---

## Why Cleanroom

When the agent that writes code can also see the tests, it tends to satisfy the tests rather than the requirements. Passing scores then say little about whether the product is correct. Cleanroom addresses this structurally rather than by instruction:

- **Separation of knowledge.** The Builder works only from the published requirements and from findings the Foreman translates into tickets. It never sees a probe, a probe's inputs or expected outputs, or the Examiner's workspace.
- **Mechanical enforcement.** Every ticket passes through a warden script that checks it against the requirements and against salted fingerprints of the Examiner's private material. A ticket that would leak is blocked before it is sent.
- **Evidence, not assertion.** After the run, an audit of the exported room transcript re-checks every message and tool call. A held-back sealed set of probes, committed by hash before the code exists, measures how well the product generalises beyond the checks the Builder was told about.

## How it works

| Seat | Owns | Never |
|---|---|---|
| **Foreman** | Planning milestones, gating design before code, translating findings into tickets, acceptance and freezing, the final report | Writes product code or probes; reads fingerprint or key material directly; mentions the Builder and the Examiner in the same message |
| **Builder** | Design notes and product code for the current milestone only, in the submission repository | Sees probes or the Examiner's workspace; builds for milestones not yet given; changes a frozen folder |
| **Examiner** | Writing probes from the requirements, running them and the event's supplied checks, reporting pass counts | Sees source code, build output or commit ids; shares probe content |

A milestone runs as follows:

```mermaid
sequenceDiagram
    participant H as Human (one dispatch)
    participant F as Foreman
    participant B as Builder
    participant E as Examiner
    H->>F: JOB: requirements and operating parameters
    F->>B: Current milestone, in full
    F->>E: Current milestone, in full
    E->>E: Write probes, seal a held-back subset, post its hash
    B->>F: Design note
    F->>B: Gate: approve or block
    B->>F: Handoff: committed folder
    F->>E: Address of the running build (never the source)
    E->>F: Findings and pass counts
    F->>F: warden.py check on every ticket
    F->>B: Stamped tickets
    Note over F,E: Repeat until the bar is met, then open the sealed set once
    F->>F: Freeze the folder, start the next milestone
```

Each milestone is delivered as a self-contained `stage-N/` folder in the submission repository that builds and serves from a clean container. Frozen folders are verified by tree hash and never change again.

## The information barrier

The barrier is held in layers, so that no single control is trusted on its own.

1. **Workspaces and tool rules.** Each seat runs in its own working directory with a generated OpenCode permission set (`factory/config/`). Reads, searches and shell access outside a seat's own area are denied, and the rules are ordered so the most specific match wins. The factory scripts each seat runs are installed read-only, and its rules deny editing them. The keys reach only the three scripts that use them: `bin/fx` loads them for the warden, the fingerprint export and the audit, and runs every script in a clean environment under the interpreter fixed at setup, so nothing a seat sets can run beside the keys. Factory scripts read the Builder's repository through a private mirror, so nothing its git configuration names runs either. All seats run as one OS user (AM-24), so these walls are rules and an audit rather than operating-system permissions; `docs/DAY0.md` §3 describes running the Builder as its own user.
2. **The warden.** `warden.py` validates every ticket against a JSON Schema, requires a verbatim quote from the requirements, rejects code, literals and numbers that do not appear in the requirements, and blocks any 4-gram that matches the Examiner's salted fingerprints. Text is Unicode-normalised first, so look-alike or invisible characters cannot hide a phrase, and a ticket that repeats a JSON key is refused. Accepted tickets carry an HMAC stamp; the Builder acts only on stamped tickets.
3. **The sealed set.** `envelope.py` assigns a deterministic share of the Examiner's probes to a sealed set, seeded by the milestone number, and publishes its SHA-256 commitment before any code is written. The commitment covers the sealed probes and every helper file beside them; the split is re-derived at each step, so a hand-picked set is refused. The set can be opened exactly once, after the hash is re-verified.
4. **Serving without source.** `svc.py` builds a committed folder in a container and hands the Examiner only an address, never a path, file or commit id. The product runs on a network with no outbound route, so it cannot pass what it is asked to anyone, and the Builder's rules deny the serve ports.
5. **The audit.** `barrier_audit.py` replays the exported room: fingerprint hits in anything the Builder received, by message or through its own tools; tickets with a bad stamp, re-checked against the warden's rules; out-of-bounds tool calls, followed through `cd`, subshells and `sh -c`, including relative paths, globs, tree walks and path-taking tools; Builder contact with the served product; sealed probes run before the open; changes to the factory scripts; key-file reads; cross-mentions; extra human messages; leaked commit ids; and a sealed set posted or opened more than once. A clean run reports `leaks=0` and no violations.

Where a control relies on the host rather than the operating system (BAND keeps OpenCode seats on the host), the documentation says so and the audit covers the gap. See `docs/SEATS.md` and `docs/spec/AMENDMENTS-v1.1.md` (AM-24).

## Repository layout

```
.
├── mandates/                 Seat mandates: foreman.md, builder.md, examiner.md (generic, linted)
├── factory/
│   ├── *.py, *.sh            Enforcement, serving, measurement and packaging tools
│   ├── config/               Generated per-seat OpenCode configs and Claude Code fallbacks
│   ├── schema/               Ticket JSON Schema
│   ├── templates/            Templates seeded into the submission repository
│   ├── tests/                Test suite, one file per tool
│   ├── banned_words.txt      Generic vocabulary the mandates must never contain
│   ├── SEED_MANIFEST         Exactly what is copied into a submission repository
│   └── READY.md              Acceptance criteria and their evidence
├── design/                   Design-note template for the Builder
├── docs/
│   ├── spec/                 Build-spec amendments (v1.1); they take precedence over the v1.0 PDF
│   ├── PHASES.md             The eight build phases and their conventions
│   ├── DAY0.md               Build-machine setup checklist
│   ├── SEATS.md              Seat configuration and how to prove each wall
│   ├── RUNBOOK.md            Rehearsal, submitted run, post-run and rerun procedures
│   ├── dispatch/             Operating notes appended to a dispatch
│   └── templates/            README and FACTORY.md stubs for the submission
├── rehearsal/                Toy requirements, a sample dispatch and room.py (a BAND stand-in)
└── .github/workflows/        CI
```

## Toolchain

All tools live in `factory/` and share one module, `cleanroom_common.py`, for hashing, tokenising, canonical JSON and exit codes.

| Area | Tool | Purpose |
|---|---|---|
| Tickets | `warden.py` | Validate, sanitise, fingerprint-check and stamp every ticket; verify stamps |
| | `fingerprint.py` | Export the Examiner's salted 4-gram fingerprints |
| | `schemalite.py` | Dependency-free JSON Schema validator (Draft 2020-12 subset) |
| Probes | `probe_runner.py` | Generic runner for the Examiner's probes |
| | `envelope.py` | Sealed split, commit-reveal hash and one-time open |
| | `stage_check.py` | Run the event's supplied checks on a committed folder; report results only |
| Serving | `svc.py` | Build a committed folder, run it, hand out addresses only |
| | `clean_check.sh` | Prove a folder builds and starts in a clean, offline container |
| | `ratchet.py` | Freeze folders, re-check structure and enforce pass-count thresholds |
| Audit | `barrier_audit.py` | Prove from the exported room that the barrier held |
| | `transcript.py` | The single adapter for the room export format |
| | `selftest.py` | Deliberate barrier-crossing attempts that must fail |
| | `lint_mandates.py` | Check mandate headers and scan for banned vocabulary |
| | `secrets_scan.py` | Scan the repository and room export for credentials before any push |
| Setup | `setup_workspaces.py` | Lay out `/factory` for a run: workspaces, keys, command cards, event kit |
| | `config/gen_configs.py` | Generate every seat config from one ordered rule list |
| | `task_terms.py` | Draft the task's banned-vocabulary list at kick-off (written to a git-ignored file) |
| | `make_dispatch.py` | Build the single human dispatch from the template, with checksums |
| Measurement | `metrics.py` | Cost and flow of a run, from the exported room |
| | `mutate.py` | Mutation testing: how much behaviour the probes actually pin down |
| | `opencode_usage.py` | Per-model token usage from OpenCode's database, as `usage.json` |
| Packaging | `seed_export.py` | Build a submission repository's first commit from a factory tag |
| | `package_check.py` | Verify the submission repository is complete |
| | `browser_check.py` | Confirm the Examiner can drive a headless browser offline |

Every Python tool documents its usage in its module docstring and supports `--help`.

## Getting started

**Requirements**

- Python 3.11 or later. The tools use the standard library only.
- `pytest` and `jsonschema` for development.
- Docker, for the serving, clean-build and stage-check tools and their tests.
- For a real run: BAND Desktop, OpenCode and the event's kickoff kit (see `docs/DAY0.md`).

**Install and test**

```bash
git clone https://github.com/linoxbt/Cleanroom.git
cd Cleanroom
python3 -m pip install pytest jsonschema
python3 -m pytest                  # Docker-backed tests are skipped when no daemon is running
```

**Verify the factory**

```bash
python3 factory/config/gen_configs.py --check          # seat configs match their rule source
python3 factory/lint_mandates.py mandates/*.md --banned factory/banned_words.txt --allow-placeholder
python3 factory/secrets_scan.py .
```

## Running the factory

The full procedure is in `docs/RUNBOOK.md`. In outline:

1. **Prepare the build machine** with `docs/DAY0.md`: BAND Desktop, OpenCode, the event kit and its Python environment, and the model choice for each seat.
2. **Create the submission repository** and seed it from the frozen factory tag with `seed_export.py`.
3. **Draft the task vocabulary** with `task_terms.py`, review it, and lint the mandates against it. The list stays out of version control.
4. **Lay out the workspaces** with `setup_workspaces.py --fresh`, which generates new keys, the command cards and the event-kit copy.
5. **Create the three seats** in BAND, named exactly `Foreman`, `Builder` and `Examiner`, and run the self-tests from inside each seat.
6. **Build the dispatch** with `make_dispatch.py` and paste it into the room as the only human message.
7. **After the run**, export the full session, then run `barrier_audit.py`, `opencode_usage.py`, `secrets_scan.py` and `package_check.py`, and the event's own checker on a fresh clone.

`rehearsal/room.py` routes messages between three local OpenCode seats without BAND, for rehearsing the protocol on a toy task.

## Engineering conventions

- **One summary line first.** Every tool prints its result on the first line, so it reads cleanly in the room's tool events.
- **Uniform exit codes.**

  | Code | Meaning |
  |---|---|
  | 0 | Pass |
  | 1 | Check failed or violation found |
  | 2 | Block (warden only) |
  | 3 | Usage or I/O error |

- **One definition of every format.** Hashes, tokenisation, canonical JSON and stamps are defined once, in `cleanroom_common.py`, and pinned by fixed test vectors.
- **Committed state only.** Checks read the committed tree at a given ref, never the working tree, so what is verified is what is judged.
- **Generic by construction.** Mandates, configs and scripts contain no task vocabulary; this is enforced by lint and by the seed export.

## Testing and continuous integration

The suite in `factory/tests/` has one file per tool and covers each acceptance criterion in `factory/READY.md` with named tests. It includes an offline dry run of the whole protocol through the real scripts (`test_dryrun.py`), and container tests that build and serve real images when Docker is available.

CI (`.github/workflows/factory-tests.yml`) runs the suite on Python 3.11 and 3.13.

## Security and hygiene

- **Keys** (`FP_SALT`, `WARDEN_KEY`) are generated per run, held only in the owning workspace, loaded through a wrapper, and never printed or passed on a command line. Keys shorter than 32 characters are refused.
- **Task material** (the task text and its vocabulary list) is git-ignored and never committed here.
- **Stage folders** (`stage-N/`) are never created in this repository; product code exists only in the submission repository and only as the seats wrote it.
- **Before any push**, `secrets_scan.py` checks the repository and the room export for credential patterns.

## Documentation

| Document | Contents |
|---|---|
| `docs/spec/AMENDMENTS-v1.1.md` | Amendments AM-01 to AM-32 to the v1.0 build spec, including the reconciliation with the official kickoff kit |
| `docs/PHASES.md` | The eight build phases, what each delivers and which criteria it closes |
| `docs/DAY0.md` | Build-machine setup checklist |
| `docs/SEATS.md` | Seat fields, workspace layout, wall proofs |
| `docs/RUNBOOK.md` | R0 rehearsal, R1 submitted run, R2 post-run, R3 reusability rerun |
| `factory/READY.md` | Acceptance criteria and the evidence for each |
| `factory/probe-guide.md` | How the Examiner writes and runs probes |

## Project status

All eight build phases are complete and tested. The remaining work runs on the build machine and is tracked in `factory/READY.md`: installing BAND, confirming seat configuration in the live app, proving the walls from inside each seat, rehearsing end to end, and the submitted run itself.

## License

Released under the Apache License 2.0. See [LICENSE](LICENSE).
