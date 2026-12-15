# Cleanroom Build Spec: amendments v1.0 → v1.1

These amendments fix gaps, contradictions and undefined details in
*Cleanroom Build Specification v1.0* (Mirror Labs, 2026-12-12, 28 pages).
Where an amendment conflicts with v1.0, the amendment wins. Page numbers refer
to the v1.0 PDF.

Source tags are the same as in v1.0. **[V]** means verified on the live event page
or official docs. **[P]** means the previous edition; it was re-read on 2026-12-12 at
`github.com/band-ai/dark-factory-wearedevs/blob/main/docs/participant-guide.md`.
**[VERIFY DAY 0]** means it must be tested on the real install.

| ID | Topic | v1.0 location | Kind |
|---|---|---|---|
| AM-01 | Ticket schema vs. warden stamp | §6 p.14 | contradiction |
| AM-02 | Schema validation without third-party packages | §6 p.14, §7 p.16 | gap |
| AM-03 | barrier_audit: filesystem checks for all three seats | §7 p.17, §9 p.19 | gap + contradiction |
| AM-04 | The Foreman's fingerprint oracle | §6 p.14, §4 p.10, §9 p.19 | residual risk |
| AM-05 | Factory repo vs. submission repo | §12 p.23, §13 p.24 | ambiguity |
| AM-06 | Who writes FACTORY.md and README.md | §12 p.23, §13 p.24 | ambiguity |
| AM-07 | Default answers to the kick-off open questions | §16 p.27 | gap |
| AM-08 | Task released before kick-off | §2 p.6, §14 p.25 | gap |
| AM-09 | Task nouns in banned_words.txt vs. the hard prohibition | §14 p.25, §15 p.26 | contradiction |
| AM-10 | The Examiner cannot run the reset command | §5 p.13, §7 p.17 | contradiction |
| AM-11 | Sealed ratio hard-coded in the Examiner mandate | §5 p.13 | gap |
| AM-12 | Shared definitions: canonical JSON, tokenizer, hashes | §6 p.14, §7 p.17 | underspecified |
| AM-13 | ratchet.py cannot run probes | §7 p.17, §6 p.15 | contradiction |
| AM-14 | "Exactly one human message" vs. dispatch rules | §7 p.17, §12 p.23 | ambiguity |
| AM-15 | The address svc.py prints must reach the Examiner | §7 p.17, §9 p.20 | gap |
| AM-16 | The Examiner's UI probes need an offline browser | §8 p.18, §9 p.19 | gap |
| AM-17 | Dangling reference to "the factory probe guide" | §5 p.13 | dangling reference |
| AM-18 | Acceptance criteria updated for the above | §15 p.26 | follow-on |

Files changed with these amendments:

- `factory/schema/ticket.schema.json`, for AM-01 and AM-02.
- `mandates/foreman.md`, `mandates/builder.md` and `mandates/examiner.md`, for AM-04, AM-10, AM-11, AM-13 and AM-17.
- `factory/probe-guide.md`, for AM-17.
- `.gitignore`, for AM-05 and AM-09.

---

## AM-01: Ticket schema vs. warden stamp

**Problem.** The v1.0 schema has `"additionalProperties": false` and no `stamp`
property. Warden rule 6 appends `"stamp"` to the ticket, so every stamped
ticket fails the schema, and `warden.py verify` cannot validate what it
verifies. The stamp's input (`canonical_json`) is also undefined.

**Fix (normative).**
1. The schema declares `stamp` as an optional property:
   `{"type":"string","pattern":"^WARDEN-OK v1 [0-9a-f]{64}$"}`.
2. `warden.py check` **rejects any draft that already contains `stamp`**: exit 2,
   rule `W0 pre-stamped`. A model can't forge its way past the warden.
3. Stamp = `"WARDEN-OK v1 " + HMAC-SHA256(WARDEN_KEY, canonical_json(ticket
   without "stamp")).hexdigest()`. `canonical_json` is defined in AM-12.
4. `warden.py verify` requires `stamp` and validates the whole ticket against
   the schema. It then removes `stamp`, recomputes the HMAC over the remainder and
   compares with `hmac.compare_digest`. Key order and whitespace in the posted
   ticket don't matter, because the HMAC is over the canonical form.
5. The schema itself now enforces two rules that v1.0 left to prose:
   - `example` is required when `level` is 2 and forbidden otherwise
     (`if`/`then`/`else`). Warden rule 1 is unchanged; the schema now says the same thing.
   - Every string field has `minLength: 1`.
6. New warden rule 1b: the milestone number inside `ticket_id`
   (`T-<milestone>-<seq>`) must equal the `milestone` field.

**Tests.** A pre-stamped draft is rejected. A stamped ticket with reordered keys
verifies. A ticket with one character changed after stamping fails verify.
`level: 1` with `example` fails, `level: 2` without `example` fails, and a
`ticket_id` and `milestone` that disagree fail.

## AM-02: Schema validation without third-party packages

**Problem.** §7 asks for "Python 3.11+, standard library first", and §6 asks for
JSON Schema Draft 2020-12 validation. The standard library has no JSON Schema
validator, and v1.0 doesn't say whether to vendor one.

**Fix (normative).** Write `factory/schemalite.py`, a small validator that
supports **only** these keywords:

- `$schema`, `title`, `description` (ignored)
- `type`, `properties`, `required`
- `additionalProperties` (the value `false` only)
- `pattern`, `minLength`, `maxLength`, `minimum`
- `enum`, `const`
- `if`, `then`, `else`, `not`

It **fails closed**: if a schema uses any other keyword, it raises an error
instead of ignoring the keyword. String lengths are counted in code points, as in
Python's `len` and JSON Schema. `pattern` uses `re.search`, as JSON Schema does,
so every pattern in the schema must be anchored. Tests cover each keyword. If
the `jsonschema` package happens to be installed, a cross-check test compares the
two validators' results on the same fixtures; otherwise that test is skipped.
Nothing is vendored.

## AM-03: barrier_audit: filesystem checks for all three seats

**Problems.**
1. Check 2 forbids any Examiner tool-event path outside `ws-examiner`, but the
   Examiner must write fingerprint files to `/factory/artifacts/fp/`, which §9's
   permissions allow. A clean run would be flagged.
2. Only the Examiner's tool events are checked. A Builder that reads
   `ws-examiner` or `artifacts/fp` is the worst possible leak, and v1.0 doesn't check for it.
3. The CLI has no `--salt-env`, yet check 1 needs `FP_SALT` to fingerprint
   messages to the Builder.
4. Seat names in a BAND export are display names, so the audit needs a mapping
   from those names to roles.

**Fix (normative).** New CLI:

```
barrier_audit.py --transcript room.json --seats seats.json \
  --fingerprints-dir /factory/artifacts/fp --salt-env FP_SALT --key-env WARDEN_KEY \
  [--dispatches 1]
```

`seats.json` maps each display name to `foreman`, `builder`, `examiner` or
`human`. The tool-event checks below replace v1.0 check 2:

| Seat | Allowed paths in tool events | Always a violation |
|---|---|---|
| Examiner | `/factory/ws-examiner/**`; writes of `*.bin` under `/factory/artifacts/fp/` | Reading `/factory/ws-builder/**` or `/factory/ws-foreman/**`; any `docker`, `podman`, `skopeo`, `tar` or image command; web fetch |
| Builder | `/factory/ws-builder/**` | Any path under `/factory/ws-examiner/**`, `/factory/artifacts/**` or `/factory/ws-foreman/**` |
| Foreman | `/factory/ws-foreman/**`; read-only access to `/factory/ws-builder/**`; `/factory/artifacts/fp/**` **only as an argument to `warden.py`** (see AM-04) | Any path under `/factory/ws-examiner/**`; reading `FP_SALT` or `WARDEN_KEY` values (for example `printenv`, `env`, `echo $…`) |

Paths are taken from tool-event arguments and shell command strings. Relative
paths are resolved against the seat's working directory, and any `..` that leaves
the allowed root is a violation. The transcript format is still [VERIFY DAY 0],
so all parsing stays in one module. Output adds one count per seat:
`fs_violations={foreman:n,builder:n,examiner:n}`.

## AM-04: The Foreman's fingerprint oracle

**Problem.** The Foreman holds `FP_SALT` and can read the fingerprint files. It
can therefore hash any guessed phrase and test whether it appears in a probe.
`warden.py` is also an oracle: if its block message names the matching 4-gram,
it confirms probe wording. v1.0 doesn't mention this risk.

**Fix (normative), defence in depth.**
1. On a rule-5 block, `warden.py` prints **only** `BLOCK rule=5 fingerprint
   hits=<n>`. It never prints the matching n-grams, their positions or their hashes.
2. The Foreman reaches fingerprint data and `FP_SALT` **only through
   `warden.py`**. The §4 "Can read" cell for the Foreman becomes: "Its own
   workspace, the Builder repo (read-only), and the fingerprint folder through
   warden.py only." The Foreman mandate says this in generic words.
3. `config/opencode.foreman.jsonc` adds shell deny rules for `printenv*`, `env`,
   `set`, `echo $*`, `cat /factory/artifacts/*`, `xxd *`, `od *` and `hexdump *`.
   This is defence in depth only, since an interpreter can bypass it. The audit
   (AM-03) is the control that counts.
4. Ticket budget: after **3 rule-5 blocks on the same `ticket_id`**, the Foreman
   records the issue as a gap with evidence and moves on (Foreman mandate, Tickets).
   barrier_audit reports `fp_blocks_max_per_ticket`. More than 3 is a violation,
   because it looks like someone is querying the warden to learn probe wording.
5. FACTORY.md §3, "what the wall does NOT prevent", states this residual risk
   explicitly next to semantic leakage.

## AM-05: Factory repo vs. submission repo

**Problem.** §13 names the repo `cleanroom-dark-factory`, while R1 step 1 creates a
*fresh* repo for the submitted run. This repo (`linoxbt/Cleanroom`) is neither,
and the spec doesn't say how files move from one to the other.

**Fix (normative).**

- **Factory repo: `linoxbt/Cleanroom` (this repo, public).** It holds everything
  written before kick-off:
  - `factory/` (scripts, tests, schema, config templates, probe guide)
  - `mandates/` and the `design/` templates
  - `docs/spec/`
  - toy-rehearsal (R0) reports
  
  It must **never** contain `stage-N/`, task text, task nouns, keys, or exports of
  dev runs on the real task. `.gitignore` enforces what it can.
- **Freeze.** On Thu Dec 17, tag the frozen state `factory-v1.0`.
- **Seed manifest.** `factory/SEED_MANIFEST` lists the paths copied into the
  submission repo:
  - `README.md` (a stub)
  - `LICENSE`, `.gitignore`
  - `mandates/`, `factory/`, `design/` templates
- **Submission repo: fresh, public, MIT, e.g. `cleanroom-dark-factory`.** In R1
  step 1, create it and copy in the manifest files from tag `factory-v1.0` as a
  single human commit, "seed from factory-v1.0". All later history comes from
  the seats.
- **Disclosure.** The submission README links to the factory repo tag as "our own
  earlier tools", which the event allows [V].

## AM-06: Who writes FACTORY.md and README.md

**Problem.** v1.0 marks this [P] without quoting the rule, and the build agent
could take the FACTORY.md template as permission to write the prose itself.

**Verified [P].** The previous edition said: "Write `README.md` and `FACTORY.md`
yourself." README covers "team, track, and how to read this repository".
FACTORY.md covers:
- "seat ownership and setup, your design choices and the reasons for them"
- "what you tried that failed, measured costs and time, and how your factory
  catches a bad result"
- enough detail "for another team to stand your factory up"

**Fix (normative).**
- **The build agent may write:** heading-only templates, and the tables
  generated from `reports/` (metrics, audit, clean_check, ratchet, mutation),
  which are machine output.
- **Humans write** all the prose in both files. Any drafting help from an
  assistant is disclosed in FACTORY.md §9, "reused tools".
- The tables carry a "generated by `<script>` from `<file>`" line, so judges can
  tell data from writing.

## AM-07: Default answers to the kick-off open questions

**Problem.** §16 lists 7 questions, but only Q1 has a fallback. If an answer
doesn't come, the factory needs a default that is safe either way. Defaults go in
the dispatch's operating parameters, never in the mandates.

| # | Question | Default if unanswered | What it changes |
|---|---|---|---|
| 1 | Small-model definition | Every seat small and open-weight (v1.0) | Model profile only |
| 2 | Build-step network | **[P] "Builds may fetch dependencies."** Products stay standard-library-only by default (Builder mandate), so the question rarely matters. clean_check builds with `--network none` first. If that fails but a networked build passes, the report says "needs build network", which counts as a failure only if organizers say builds are offline. | clean_check verdict wording |
| 3 | Stage structure and rules | Previous edition [P]: `stage-1/`…`stage-4/`; a folder counts only if it passes at least half of each suite up to its number; a folder that also passes the next stage's whole suite claims nothing; a folder counts only if every earlier folder counts | Dispatch parameters, ratchet thresholds |
| 4 | Official harness / practice track | If one exists, R0 uses its toy track and R2 runs its check command | Runbooks R0/R2 |
| 5 | Transcript export | The full download, never "Download filtered" [P]. Rename it to `room.json` and don't edit it, except replacing secrets with `[REDACTED]`. | R1 step 6 |
| 6 | Scoring weights | Record them; no change to the factory | — |
| 7 | One dispatch or one per stage | One dispatch with every milestone. Fallback: one dispatch per milestone, which [P] allows ("each stage separately or all four at once") | barrier_audit `--dispatches` (AM-14) |

## AM-08: Task released before kick-off

**Problem.** The task may drop "about 2 days before kick-off" [V], and v1.0 only
says "read the task if it has dropped".

**Fix (normative).** "Design the band before kick-off. The run you submit starts
at kick-off" [V].

**Before kick-off, allowed:**
- Reading the task.
- Drafting public clarification questions.
- Adding task nouns to the **local** banned list (AM-09).
- Choosing models.

**Before kick-off, not allowed:**
- Product design notes, DESIGN drafts, prototypes, probes or example requests.
- Any edit to mandates, scripts or config that uses task words.
- Committing task text to either repo.

Dev runs on the real task are still scheduled for Dec 15–16. They use throwaway
rooms and repos and are never committed to the factory repo.

## AM-09: Task nouns in banned_words.txt vs. the hard prohibition

**Problem.** The schedule (p.25) adds task nouns to `factory/banned_words.txt`.
The hard prohibition (p.26) bans task vocabulary in "mandates, scripts or
config", and `factory/` is committed and seeded into the submission repo.

**Fix (normative).** Use two lists:
- **`factory/banned_words.txt` (committed, generic).** Language and framework
  names, HTTP methods and status codes, path-like patterns (`/word`), data-format
  and database names.
- **`factory/banned_words.task.txt` (gitignored, local only).** Task nouns,
  created at kick-off.

Matching is whole-word and case-insensitive, except for HTTP method names,
which match only in upper case (`POST`, `DELETE`). That way ordinary verbs in the
mandates, such as "post a report" or "fix or delete it", are not flagged.
`lint_mandates.py` accepts `--banned` more than once. The committed report
`reports/lint.txt` records only the counts, for example "0 hits against N
generic + M task terms", never the task terms themselves.

## AM-10: The Examiner cannot run the reset command

**Problem.** The Examiner mandate says "reset product state between probes with
the reset command you were given". But `svc.py reset` runs docker in the Foreman
workspace, and the Examiner is forbidden from running container commands and
can't see that workspace. The SERVE envelope also sends a commit SHA to the
Examiner, which goes beyond "a base URL only".

**Fix (normative).**
1. `svc.py up` also starts a **control listener** from the Foreman workspace on a
   second port (default product port + 1). `POST <control>/reset` performs
   down + up of the same image and returns `204` once the product answers its
   start-up probe. It returns `409` while a reset is in progress. It accepts
   nothing else and never echoes build output. A random per-serve token goes in
   the path: `POST <control>/<token>/reset`.
2. `svc.py up` prints exactly two lines, `url=<base>` and `reset=<control
   url>`. `svc.py down` stops both the product and the control listener.
3. The SERVE message sent to the Examiner carries no SHA. It uses an opaque serve id:
   `[SERVE] milestone=N serve=<id> url=<base url> reset=<control url|none>`.
   The Foreman keeps the serve-id-to-SHA mapping in `ws-foreman/logs/serves.json`.
4. Mandates: the Foreman sends "only the two addresses the serve script prints",
   and the Examiner resets "with the reset address you were given, if any".

## AM-11: Sealed ratio hard-coded in the Examiner mandate

**Problem.** The Examiner mandate hard-codes "one probe in five sealed during
rehearsal runs, three in ten in the submitted run". The Examiner can't know which
kind of run it is in, and the mandates must be byte-identical across R0, R1 and
R3 (the reusability claim).

**Fix (normative).** The mandate says to use "the sealed ratio given in the job's
operating parameters". The dispatch already carries `Sealed ratio: 0.30`, and R0
dispatches carry `0.20`. The split seed is the milestone number. This makes the
split reproducible without any choice by the Examiner; integrity still comes from
committing the hash before any feedback.

## AM-12: Shared definitions: canonical JSON, tokenizer, hashes

**Problem.** Several things are named but not defined: `canonical_json`,
"tokenizes … split on non-alphanumerics", "whitespace normalization", and
"sha256 over (sorted ids + file bytes)". If warden.py, fingerprint.py and
barrier_audit.py implement them differently, the fingerprint check silently
misses leaks.

**Fix (normative).** All of these live in one module,
`factory/cleanroom_common.py`, and every script imports it.

| Name | Definition |
|---|---|
| `canonical_json(obj)` | `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")` |
| `normalize_ws(s)` | `re.sub(r"\s+", " ", s).strip()`, used by warden rule 2 on both the quote and the requirements |
| `tokens(s)` | `[t for t in re.split(r"[^0-9a-z]+", s.lower()) if t]`; any non-ASCII character is a separator |
| `grams(s)` | Consecutive 4-tuples of `tokens(s)`, each joined with a single space |
| `fp(gram)` | `HMAC-SHA256(key=FP_SALT.encode(), msg=gram.encode()).digest()`, 32 bytes |
| Fingerprint file | The sorted, de-duplicated 32-byte digests concatenated, with no header; file length is a multiple of 32 |
| Requirements exclusion | `fingerprint.py` drops every gram in `grams(requirements)` before hashing; warden excludes the same set |
| Probe id | The `id:` value in the probe file's header (header lines may start with `#`, `//`, `--` or `;`), ASCII `[A-Za-z0-9._-]`, sorted by byte value |
| Sealed commit hash | SHA-256 of the UTF-8 text: `"cleanroom-envelope v1\n"` + `"milestone=<N>\nratio=<r, two decimals>\nseed=<s>\n"` + one line per sealed probe in id order, `"<id> <sha256-hex of file bytes>\n"` |

The `[SEALED-HASH]` envelope adds `ratio=<r> seed=<s>`, so anyone can recompute
the hash later from `examiner-evidence/`.

## AM-13: ratchet.py cannot run probes

**Problem.** `ratchet.py check` "re-runs each frozen folder's own acceptance
evidence" and warns if "folder N passes the Examiner's milestone N+1 working
set". But ratchet runs in the Foreman workspace and the probes exist only in the
Examiner's. Also, milestone N+1's probes don't exist yet when milestone N closes.

**Fix (normative).** The work is split by who can do it:

- **ratchet.py (Foreman, structural).**
  - Frozen folders are unchanged (tree hash vs. `factory/frozen.json`).
  - No symlinks and no nested `.git`.
  - Diff stats from `stage-(N-1)` to `stage-N`.
  - A clean_check result exists for every folder.
  - Per-milestone thresholds are applied to the Examiner's reported counts
    (next bullet).
- **Cumulative counts (Examiner).** For folder N, the working set already covers
  milestones 1..N (Examiner mandate), so FINDINGS reports counts per milestone:
  `[FINDINGS] milestone=N run=<k> pass=1:x/y,2:x/y,…,N:x/y`. ratchet.py reads
  these from the transcript and checks:
  - our acceptance bar (default ≥ 90%) on milestone N;
  - ≥ 50% on every earlier milestone, the [P] half-of-each rule.
- **Claims-nothing (late re-check).** Once milestone N+1's working set exists,
  the Foreman serves the frozen `stage-N/` and sends
  `[RECHECK] milestone=N+1 folder=N url=… reset=…`. The Examiner replies
  `[RECHECK-RESULT] milestone=N+1 folder=N pass=x/y` with counts only. If x = y,
  the Foreman records a `claims-nothing risk` gap for folder N in the milestone
  report. Frozen folders are never unfrozen.

## AM-14: "Exactly one human message" vs. dispatch rules

**Problem.** barrier_audit check 4 requires exactly one human message. The
previous edition allowed one dispatch per stage [P], and v1.0 lets *handoffs* be
split into numbered messages. Nothing allows a human to split a dispatch. A long
task could hit a message-size limit, which is [VERIFY DAY 0].

**Fix (normative).**
- The human never splits a dispatch.
- `--dispatches K` (default 1) sets the expected count. Every human message must
  start with `@foreman JOB`, and there must be exactly K of them. Any other human
  message is a violation.
- On Day 0, test the largest realistic dispatch in a rehearsal room. If BAND
  truncates or rejects it, switch to per-milestone dispatch (AM-07 Q7) and set `K`
  to match.

## AM-15: The address svc.py prints must reach the Examiner

**Problem.** §9 Options A and B require different hosts in the URL (the host's
gateway name vs. a LAN or tailnet address), but `svc.py up` has no way to choose
the host.

**Fix (normative).** Add `svc.py up … --bind <ip> --advertise-host <name>`:
- Option A: `--bind 127.0.0.1` or the docker bridge address, with
  `--advertise-host` set to the gateway name the Examiner sandbox resolves
  [VERIFY DAY 0].
- Option B: `--bind <tailnet ip> --advertise-host <tailnet ip>`.

The same flags apply to the control listener (AM-10). Never bind `0.0.0.0` on a
machine with a public interface.

## AM-16: The Examiner's UI probes need an offline browser

**Problem.** UI-state and UI-responsive probes use Playwright, but the Examiner's
web fetch is denied and its sandbox has only its own workspace mounted. A
browser can't be downloaded mid-run, and an install prompt would count as
steering.

**Fix (normative).** On Day 0, the Examiner sandbox gets Python 3.11+,
Playwright and Chromium **preinstalled**, and a smoke test must pass with no
network: open the hello-world container's URL at 390 px and 1280 px and take a
screenshot. If that can't be done, the probe guide says to run UI probes through
stdlib HTTP checks of the served markup only, and FACTORY.md records the reduced
coverage.

## AM-17: Dangling reference to "the factory probe guide"

**Problem.** The Examiner mandate says "Cover every probe class in the factory
probe guide", but no such file exists. The classes are only in §8 of the PDF,
which the Examiner can't read.

**Fix (normative).** Add `factory/probe-guide.md`, which is generic, with no task
words. It holds the 12 probe classes, the probe file header format, runner
rules and the report formats. R1 step 2 copies it into `ws-examiner/`.

## AM-18: Acceptance criteria updated

The §15 criteria change as follows. All are P0 unless marked.

- **A7** (warden) adds:
  - a pre-stamped draft is rejected;
  - a rule-5 block prints no n-gram text;
  - a stamp still verifies after its keys are reordered;
  - `ticket_id` and `milestone` disagreeing fails;
  - the `level`/`example` coupling is enforced by the schema.
- **A8** (envelope) adds a fixed test vector for the sealed commit hash (AM-12).
- **A10** (barrier_audit) adds seeded violations for each seat's filesystem
  rule, and the Examiner's legitimate write to `artifacts/fp` is **not** flagged.
- **A14 (new).** The Examiner sandbox resets the product through the control
  address, and still can't run any container command.
- **A15 (new).** Playwright and Chromium run with no network inside the Examiner
  sandbox (AM-16). Otherwise the fallback is documented.
- **A16 (new).** Exporting the seed manifest from the tag gives a tree with:
  - no `stage-N/`;
  - no keys (secrets_scan clean);
  - zero hits from a lint of every file against both banned lists.

---

## Dispatch template v1.1 (replaces p.23)

```
@foreman  JOB
Source: <event name>, task as published at <url>, retrieved <timestamp>.
Below is the complete task, every milestone, verbatim. After it: operating parameters.

<paste the complete task text, all milestones, verbatim>

Operating parameters
- Milestones to attempt: <list>.
- Working-set bar for the current milestone: <x>%. Threshold for every earlier milestone: 50%.
- Sealed ratio: 0.30 (rehearsals: 0.20). Split seed: the milestone number.
- Product folders: stage-1/ ... stage-N/ at the repo root, each self-contained with Dockerfile and RUN.md.
- Product limits: one image, no outbound network, 2 vCPU, 2 GiB.
- Public clarifications published by the organizers before this dispatch: <paste verbatim, or "none">.
```

---

## Official kickoff kit reconciliation (AM-19 to AM-31, Dec 14–15)

The organizers published the kickoff kit at kick-off: `band-ai/starfield-buildathon-2026`, commit
`4c87496` (2026-12-14), with `docs/participant-guide.md`, which calls itself "the authoritative
rules". These amendments bring the factory in line with it. Where the guide and this spec
disagree, **the guide wins**. The task material itself stays outside this repo.

| # | The guide says | Was | Now |
|---|---|---|---|
| AM-19 | The guide is authoritative. Four gates; any failure is disqualification. | spec v1.0/v1.1 | Gates mapped to factory checks below; `harness check` and `harness run --mode isolated` are the final word before submitting. |
| AM-20 | "No seat reads or receives a stage's spec ... until the folder before it is final"; judges mark every point where a later spec reached the room early. | Foreman lookahead gate: the design was checked against every later milestone, and the whole job was sent to both seats. | Foreman opens one milestone's material at a time, only after freezing the previous folder. The design gate checks the current and earlier milestones only, and blocks designs built for requirements not yet given. Builder: "build for, or guess at, a milestone you have not been given" is now a never. `make_dispatch.py --spec-dir` names each milestone's file and its sha256 instead of pasting all of them. |
| AM-21 | "A coordinator must paste the complete task and spec into each delegated handoff." | The whole job, once. | The job plus the current milestone's complete material, pasted, in every milestone's first handoff to each seat; never a pointer to a file or an earlier message. |
| AM-22 | "The reviewer independently runs the checks." | The Examiner ran only its own probes. | `factory/stage_check.py` (Examiner command card): exports the committed HEAD, runs the kit's `harness run`, keeps the full run in `artifacts/checks/` for the Foreman, and prints results only: claimed, highest stage, per-suite rate and file counts. No logs, test names or product paths reach the Examiner. `--final` runs isolated mode, as judged. A folder is accepted only if its final run claims the milestone. |
| AM-23 | The kit holds specs, sample tests and simulators, opened stage by stage. | No kit. | `setup_workspaces.py --kit <checkout> --kit-python <venv python> --track <track>` copies it to `/factory/kit`. Walls: the Builder cannot reach it; the Examiner reads `kit/challenges/`; the Foreman reads requirements but not `kit/challenges/*/test/` or `kit/harness/`. The Foreman reads `artifacts/checks/`; the Examiner cannot. |
| AM-24 | "OpenCode seats, and any session you started yourself, stay on the host" (Docker Sandboxes are only for Claude Code, Codex, Copilot and Cursor seats). | Builder and Examiner in Docker Sandboxes. | With OpenCode seats, the walls are the OpenCode permission rules plus `barrier_audit.py` only. `selftest.py` reports the filesystem wall as tool-rules-only. Use Claude Code seats in sandboxes (`claude.<role>.settings.json`) only if a stronger filesystem wall is worth the model change. |
| AM-25 | Mandate file named after the seat as the room shows it; it starts with `Harness:`, `Model:`, and optionally `Effort:` and `Provider:` lines. | `Harness:` and `Model:` only. | Lines 3–4 are `Provider:` and `Effort:`. `lint_mandates.py` flags their placeholders and does not scan header lines. Seat names must stay exactly `Foreman`, `Builder`, `Examiner`. |
| AM-26 | Repository layout: `README.md`, `FACTORY.md`, `mandates/`, `room.json` (Band console: Download full session, unchanged), `usage.json`, `stage-N/`. `harness usage` reads only Claude Code and Codex logs. | `usage.json` not produced. | `factory/opencode_usage.py` writes `usage.json` in the event's shape from OpenCode's database, limited to `/factory` and to the run's time window. `package_check.py` requires it. FACTORY.md still reports model, tokens, time and spend in prose. |
| AM-27 | `harness check` scans mandates against the track's `vocabulary.json`, "identical to the list the organizers audit against". | Task nouns drafted by `task_terms.py` only. | `factory/banned_words.task.txt` (gitignored) = the `task_terms.py` draft + every `vocabulary.json` term. The mandates lint clean against it. `task_terms.py` now drops punctuation-only quoted fragments. |
| AM-28 | Standing instructions from outside the room (a global `CLAUDE.md`/`AGENTS.md`, skills) count as mandate; memory from practice runs is human input. | Partly covered (skill tool denied). | Day 0: set `OPENCODE_DISABLE_CLAUDE_CODE=1`, no global AGENTS.md, empty OpenCode sessions for R1 (`--fresh`, fresh room). |

| AM-30 | Independent code review, Dec 15 (11 findings: 2 high, 5 medium, 4 low). | See `factory/READY.md`, Review log. | Served products have no outbound route; the audit fingerprints Builder tool output, follows `cd` and globs, re-checks delivered tickets against the warden rules, flags changes to seat tools and repeated sealed lines; the warden folds Unicode and refuses repeated JSON keys; the sealed split is re-derived and covers helper files; seat tools are read-only. |
| AM-31 | Second independent review, Dec 15 (1 critical, 4 high, 6 medium, 2 low, plus residuals of earlier findings). | See `factory/READY.md`, second-pass review log. | Setup works for any user; factory scripts never run git inside the Builder's repository; keys reach only the scripts that use them; the audit parses real shell forms, mirrors the seats' tool rules, scores only foreign tool output, checks untagged tickets, reads OpenCode and OpenAI tool shapes, and flags Builder contact with the served product; the Builder's rules deny the serve ports. |
| AM-32 | Third independent review, Dec 15 (2 high, 5 medium, 4 low, plus residuals of earlier findings). | See `factory/READY.md`, third-pass review log. | The audit follows subshell and background `cd`, links and workspace names, and judges served-product contact on network commands (computed ports and container addresses included); the Builder's rules deny workspace names, links and container addresses; `bin/fx` runs scripts in a clean environment under a fixed interpreter with keys loaded last; setup never follows a planted link; the Builder's repository mirror refuses include and partial-clone sources; tool results join the nearest open call; the freeze note reads files without following links or blocking. The OS-level wall (the Builder as its own user) stays a Day-0 option. |
| AM-33 | Fourth independent review, Dec 15 (3 high, 6 medium, 7 low). | See `factory/READY.md`, fourth-pass review log. | The audit reads the command inside structured tool inputs; served-product contact is any served address outside plain-text commands; `ln -t` and inline-code links are flagged; the audit flags any key material in the room; `bin/fx` runs privileged (`bash -p`) and refuses to run through a shell; the serve network is pinned to 172.31.250.0/24; the Claude Code fallback configs carry the same denies. |
| AM-34 | Fifth review, verifying the fourth pass, Dec 15 (3 high caused by it, 2 earlier false positives). | See `factory/READY.md`, fifth-pass review log. | Inline code is judged by the path arguments of its link, chdir, walk and glob calls; a served port anywhere in a Builder command that is not plain text is contact; no script accepts abbreviated flags; the key folder is matched as a path, never `.keys(`. |
| AM-35 | Verification of the fifth pass, Dec 15 (3 high regressions, 1 earlier hole widened). | See `factory/READY.md`, verification of the fifth pass. | Tool rules deny any `.keys`; the audit ignores `.keys` only as a method call. Path literals in inline code that leave the seat's workspace count. A command substitution is never plain text. The Foreman's fingerprint exemption needs an actual run of warden.py or barrier_audit.py. |
| AM-29 | The event asks for MIT-compliant submissions; the spec makes the submission repo MIT. | The seed copied this repo's Apache 2.0 `LICENSE` as-is, so `package_check.py` failed on every seed. | `SEED_MANIFEST` maps `docs/templates/LICENSE.MIT` to `LICENSE`. This factory repo stays Apache 2.0, the kit's licence. Test: `test_seed_export_from_this_repo`. |

Gate map, before submitting (R2):

| Gate | Factory check |
|---|---|
| 1 seats + mandates | `lint_mandates.py` (no placeholders), mandate names = seat names, `harness check` |
| 2 reciprocal @handles | the room itself; `harness check` |
| 3 stage-1 builds clean | `stage_check.py --stage 1 --final`; `harness run --repo <fresh clone> --all --mode isolated` |
| 4 generic mandates, spec not tests | `lint_mandates.py` with the task list; the barrier (the Builder never sees tests or probes) |

## Mandate change log (v1.0 → v1.1)

The mandates are saved in `mandates/`. Every change below is generic: no task
words, endpoints, fields, codes, languages or framework names.

| File | Change | Amendment |
|---|---|---|
| foreman.md | "commit ids" added to what is never forwarded to the Examiner | AM-10 |
| foreman.md | New "never": read fingerprint data or key material directly | AM-04 |
| foreman.md | Serve: send only the two addresses the serve script prints | AM-10 |
| foreman.md | Tickets: never write a stamp; rewrite from the requirements, not by trial and error; at most 3 fingerprint blocks per ticket | AM-01, AM-04 |
| foreman.md | New "Re-checks" section: counts per milestone; late re-check of the previous frozen folder | AM-13 |
| foreman.md | Accept: earlier-milestone threshold; ratchet wording is now structural | AM-13 |
| builder.md | "Vendor every dependency" → "Prefer the standard library. If a dependency is unavoidable, vendor it." | AM-07 Q2 |
| foreman.md | "a JSON object" → "a structured object" (the v1.0 wording used a data-format name, which the generic banned list now bans) | AM-09 |
| builder.md | "commit SHA" → "commit id" (no behaviour change) | — |
| examiner.md | Never accept commit ids; "addresses" (plural) | AM-10 |
| examiner.md | "factory probe guide" → "the probe guide in your workspace" | AM-17 |
| examiner.md | Sealed ratio comes from the operating parameters; seed = milestone number | AM-11 |
| examiner.md | Reset through the reset address; counts per milestone first; new re-check duty | AM-10, AM-13 |
| all three | New line under the heading: "The command card in your workspace gives the exact command for every factory tool you use." (the cards are written by `setup_workspaces.py`; mandates stay free of script names and paths) | Phase 5 |
| all three | New "never": look at, list or search anything outside the seat's own workspace (the Foreman: also the Builder's repository; other paths only through the factory scripts). The rehearsal Foreman ran `find /` and the Examiner searched for the product's folders | Rehearsal |
| foreman.md | Lookahead gate removed: the design is checked against the current and earlier milestones only; designs for requirements not yet given are blocked. One milestone's material is opened at a time; a frozen folder never changes | AM-20 |
| foreman.md | Each milestone's complete material is pasted into its handoffs; acceptance needs a claiming final stage-check run | AM-21, AM-22 |
| builder.md | "Design for later milestones" → never build for or guess at a milestone not yet given; copies leave out the version-control folder; the full commit id goes to the Foreman | AM-20 |
| examiner.md | Runs the job's supplied check command through the stage-check script on every handoff; reports its summary lines, never asks for logs | AM-22 |
| all three | Header lines 3–4: `Provider:` and `Effort:` | AM-25 |
| foreman.md | Design gate: when the milestone has a user interface, block a design that leaves out its loading, empty, error or success states, or its narrow or wide layout | AM-30 |
| examiner.md | The split seed is the milestone number, taken by the script itself (the `--seed` flag is gone) | AM-30 |
| foreman.md | Post each ticket as `[TICKET]` followed by the warden's stamped output | AM-31 |

## Rehearsal findings (BAND-less run, Dec 12)

Found by running the toy rehearsal through `rehearsal/room.py` with real models. These are
changes to configs and tools, not to the mandates.

| Finding | Change |
|---|---|
| The installed OpenCode (1.19.6, "V1") rejects the V2 `permissions` array | Seat configs are generated in both formats by `factory/config/gen_configs.py`; V1 is installed by default; CI checks they are current |
| OpenCode offers every skill in `~/.claude` and external skill folders to a seat | `skill` denied in every seat config; `OPENCODE_DISABLE_CLAUDE_CODE` and `OPENCODE_DISABLE_EXTERNAL_SKILLS` set for seats |
| OpenCode takes its project directory from `$PWD`; a stale `PWD` loads no seat config (default model, no rules) | `room.py` sets `PWD` and `--dir` and refuses to start unless each seat streams from its own model in its own directory; DAY0 adds the same check for BAND seats |
| The hub must send separate messages to two seats in one turn | `room.py` splits a reply at each line that starts with an @mention (BAND seats can post several messages) |

Run `factory/lint_mandates.py` against both banned lists after any edit (AM-09).
The `Model:` lines stay as placeholders until models are chosen on Day 0.
