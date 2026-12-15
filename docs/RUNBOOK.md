# Runbooks

Spec §12, made concrete with the factory's commands. **The submitted run (R1) follows this file
exactly, with no improvisation.** Any human action after the dispatch is a deviation and is
listed in FACTORY.md §8.

Paths: factory repo at `~/cleanroom-factory` (F below), seats under `/factory`, the submission
repo clone at `~/submission` (S below).

---

## R0: Day-0 rehearsal (before kick-off; toy requirements)

1. Toy spec: `rehearsal/toy-requirements.md`, or the previous edition's public toy track [P].
2. Fresh setup: `python3 F/factory/setup_workspaces.py --root /factory --repo <throwaway repo> --human "<name>" --fresh`.
   New room with the three agents.
3. Paste `rehearsal/dispatch.md` (toy text filled in) as the only human message.
4. Watch, hands off, for the full loop: dispatch, gate, build, serve, findings, at least one ticket,
   at least one warden block, fix, sealed open, clean_check, ratchet, report.
5. Export the full transcript as `room-r0.json`, then:
   ```bash
   python3 F/factory/barrier_audit.py --transcript room-r0.json --seats /factory/ws-foreman/seats.json \
       --fingerprints-dir /factory/artifacts/fp --root /factory \
       --requirements F/rehearsal/toy-requirements.md     # must be leaks=0, violations=0, tickets_rechecked>0
   python3 F/factory/metrics.py --transcript room-r0.json --seats /factory/ws-foreman/seats.json --out r0-metrics.md
   ```
6. Fix every approval prompt (standing answers) and every stall. Repeat until a full rehearsal has
   zero human messages after the dispatch.
7. Record time and cost per milestone and set the budgets (spec §6).

---

## R1: Submitted run (after Mon Dec 14, 17:00 UTC only)

**Starfield x BAND (Dec 14 kit, AM-19 to AM-29).** The task is the kit's four stage files. The
banned list is the `task_terms.py` draft plus every term in the track's `vocabulary.json`; the
dispatch names the stage files instead of pasting them:
```bash
cat ~/kit/challenges/exposure/spec/stage-*.md > ~/exposure-task.md      # outside this repo
python3 F/factory/task_terms.py --task ~/exposure-task.md --out F/factory/banned_words.task.txt \
    --vocabulary ~/kit/challenges/exposure/vocabulary.json
python3 F/factory/lint_mandates.py F/mandates/*.md --banned F/factory/banned_words.txt \
    --banned F/factory/banned_words.task.txt
# after setup_workspaces.py (step 2, with --kit ~/kit --kit-python ~/kit-venv/bin/python --track exposure):
python3 F/factory/make_dispatch.py --spec-dir /factory/kit/challenges/exposure/spec --track exposure \
    --repo /factory/ws-builder --event "Starfield x BAND: Dark Factory" \
    --url https://github.com/band-ai/starfield-buildathon-2026 --milestones 1,2,3,4 \
    --notes F/docs/dispatch/exposure-notes.md --out ~/dispatch.md
```
The four sha256 values in the dispatch must match the kit's `kickoff-manifest.json`.

Generic form, for a task published as one text (keep it outside this repo, e.g. `~/task.md`):
```bash
python3 F/factory/task_terms.py --task ~/task.md --out F/factory/banned_words.task.txt
#   review the draft by hand: delete generic words, add task nouns it missed
python3 F/factory/lint_mandates.py F/mandates/*.md --banned F/factory/banned_words.txt \
    --banned F/factory/banned_words.task.txt --allow-placeholder
python3 F/factory/make_dispatch.py --task ~/task.md --event "<event name>" --url <task url> \
    --milestones <1,2,...> --out ~/dispatch.md [--clarifications ~/clarifications.md]
```
`task_terms.py` only proposes words the seed files never use, so the lint and `seed_export.py`
stay green with the draft; both scripts refuse to write anywhere git would commit.
Regenerate the dispatch if the organizers publish clarifications before you paste it.

Pre-flight, the day before (Thu Dec 17): factory frozen and tagged.
```bash
cd F && python3 -m pytest && python3 factory/lint_mandates.py mandates/*.md \
    --banned factory/banned_words.txt --banned factory/banned_words.task.txt && git tag factory-v1.0 && git push --tags
```

1. **Fresh repo.** Create a new, empty public GitHub repo: no README, no licence, no `.gitignore`
   (the seed brings all three; see the licence note at the end). Seed it from the tag, then push:
   ```bash
   python3 F/factory/seed_export.py --src F --ref factory-v1.0 --out ~/submission \
       --banned-task F/factory/banned_words.task.txt --init-git
   cd ~/submission && git remote add origin <new repo url> && git push -u origin HEAD
   ```
2. **Fresh seats.** New probe repo, new keys, fresh clone, new room with the three agents:
   ```bash
   python3 F/factory/setup_workspaces.py --root /factory --repo <new repo url> --human "<name>" --fresh
   ```
   Agents still point at the same workdirs and mandates. Re-run `docs/SEATS.md` §4 in a scratch
   room if anything changed since R0.
3. **Start screen recording** of the BAND Desktop room. The video must include it [V].
4. **Paste the dispatch** (`~/dispatch.md` from `make_dispatch.py`, template v1.1) as the only
   human message. Sealed ratio 0.30.
5. **Hands off.** Don't type in the room. Don't touch the workspaces. If a seat crashes, the
   factory's retry rules apply. A human restart is steering: log the time and reason for FACTORY.md §8.
6. **After `FINAL-REPORT`:** stop recording. Band console: the room's ⋮ > Download > **Download
   full session** (never "filtered"). Save it unchanged as `room.json` at the repo root.
7. **Usage:** `python3 F/factory/opencode_usage.py --out <repo>/usage.json --workspace /factory
   --since <dispatch time, ISO UTC>` (the event's `harness usage` cannot see OpenCode seats).

---

## R2: Post-run (Sat Dec 19)

```bash
cd ~ && rm -rf check && git clone <submission repo url> check && cd check
mkdir -p reports rulings examiner-evidence
cp ~/room.json . && cp /factory/ws-foreman/rulings/RULINGS.md rulings/
```

1. **Secrets.** `python3 F/factory/secrets_scan.py room.json . --all --env-values FP_SALT,WARDEN_KEY`
   (with the run's keys in the environment). Rotate anything found and replace it in place with
   `--redact`. Redaction is the only edit allowed to room.json.
2. **Evidence**, each saved into `reports/`:
   ```bash
   set -a; . /factory/ws-foreman/.keys/cleanroom.env; set +a
   python3 F/factory/barrier_audit.py --transcript room.json --seats /factory/ws-foreman/seats.json \
       --fingerprints-dir /factory/artifacts/fp --root /factory \
       --requirements ~/exposure-task.md > reports/audit.txt   # the task text the seats were given
   for n in 1 2 3; do bash F/factory/clean_check.sh . stage-$n; done > reports/clean_check.txt
   python3 F/factory/ratchet.py check --repo . --upto <N> --frozen /factory/ws-foreman/logs/frozen.json \
       --counts "<from FINAL-REPORT>" > reports/ratchet.txt
   python3 F/factory/metrics.py --transcript room.json --seats /factory/ws-foreman/seats.json \
       --usage <provider usage export> --prices <prices.json> --claimed <claimed list> \
       --json reports/metrics.json --out reports/metrics.md
   ```
   Then run the mutation test on the last accepted folder. It is post-run only, because it reads
   code and probes together:
   ```bash
   python3 F/factory/mutate.py run --folder stage-<N> --probes /factory/ws-examiner/probes \
       --out /tmp/mutants --max 20 && cp /tmp/mutants/report.md reports/mutation.txt
   ```
3. **Publish the probe evidence** after the fact:
   `cp -r /factory/ws-examiner/probes /factory/ws-examiner/envelope examiner-evidence/`
   (never `.keys`, never `bin/`).
4. **Rulings.** `rulings/RULINGS.md` is copied in by hand from the Foreman's workspace. During the
   run the Foreman may not write to the Builder's repo (AM-04 tool rules). This is a deliberate
   v1.1 departure from the spec's repo tree; state it in FACTORY.md.
5. **Humans write** FACTORY.md and README.md from `docs/templates/` [P]. Cut the video (spec §13
   beats) and the eight slides into `docs/slides.pdf`.
6. Commit and push as a human ("post-run evidence"). Then, from a **fresh clone**:
   ```bash
   python3 F/factory/package_check.py --repo <fresh clone> --stages <N> --mandates-from F/mandates
   ```
   `PACKAGE PASS` is the Sunday exit criterion. Then the event's own checks, from the same fresh clone:
   ```bash
   cd ~/kit && ~/kit-venv/bin/python -m harness check <fresh clone> --track exposure
   ~/kit-venv/bin/python -m harness run --track exposure --repo <fresh clone> --all --mode isolated
   ```
   Both must be clean: a `harness check` problem keeps the entry out of the ranking (AM-19).

---

## R3: Reusability rerun (P1; only if R1 claimed every milestone)

Same mandates byte for byte, a different requirements document: the previous edition's public
track, or `rehearsal/toy-requirements.md`. Use a new room and a new repo (R1 steps 1–6 with the
other document). Report milestones claimed, time and cost next to R1.
`package_check.py --mandates-from` proves the mandates are identical.

---

## Incidents during R1 (what the human may do)

| Situation | Action | Steering? |
|---|---|---|
| A seat goes idle mid-build | nothing; the idle timeout was raised on Day 0; BAND restarts the runtime on the next message | no |
| An approval prompt appears | answer it once (Allow always / Deny always, as R0 decided), note the time | **yes**: FACTORY.md §8 |
| A seat crashes and does not come back | restart that agent only, note the time and reason | **yes** |
| The provider is down for a model | wait; if over an hour, switch to the fallback model, note it | **yes** |
| Barrier breach seen live (probe text or commit id crosses) | do not intervene; the audit will report it; disclose it | no (but disclose) |
| The deadline is close and the factory is still working | nothing; budgets force close-with-gaps; export whatever exists at the end | no |

## Licence note

The spec (R1 step 1, AM-05) says the submission repo is MIT, and the event asks for MIT-compliant
submissions. This factory repo stays Apache 2.0, the kit's licence. `SEED_MANIFEST` maps
`docs/templates/LICENSE.MIT` to the submission's `LICENSE` (AM-29), so every seed is MIT and
`package_check.py` passes with its default `--licence MIT`.
