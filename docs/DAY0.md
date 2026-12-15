# Day 0 checklist (Sun Dec 13)

Exit criterion (spec §14): **the R0 loop runs end to end, the audit prints leaks=0, and there are
zero approval prompts.** Tick each line in `factory/READY.md` with its evidence as you go.

Everything below runs on the build machine. Commands assume this factory repo is cloned at `~/cleanroom-factory`.

## 1. Machine (A1)

- [ ] BAND Desktop installed (spec §11 steps 1–3). `band daemon status` prints `daemon running`, and every line of `band doctor` starts with `[ok]`.
- [ ] Settings > Integrations: OpenCode is ready (no "Not working" or "Out of date"). Turn on Claude Code too, if the fallback might be needed.
- [ ] Settings > Runtime: idle timeout raised above the longest build or probe run. Owned OpenCode runtimes stop after 600 s idle [V]. Room activity feed includes tool calls.
- [ ] Docker daemon running. Docker Sandboxes are **not** used: BAND keeps OpenCode seats on the host (AM-24).
- [ ] The event's kickoff kit and its own Python 3.12+ environment (the guide's "Prepare" section):
  ```bash
  git clone https://github.com/band-ai/starfield-buildathon-2026 ~/kit
  python3.12 -m venv ~/kit-venv && ~/kit-venv/bin/pip install -r ~/kit/harness/requirements.txt
  ~/kit-venv/bin/python -m playwright install chromium     # Linux: install --with-deps chromium
  (cd ~/kit && ~/kit-venv/bin/python -m harness --help)
  ```
- [ ] Factory checks green on this machine:
  ```bash
  cd ~/cleanroom-factory && python3 -m pip install pytest jsonschema && python3 -m pytest
  python3 -m pytest factory/tests/test_dryrun.py -s     # scripted full loop through Docker
  ```

## 2. Models (A2)

- [ ] Pick a model for each seat from the live catalog (spec §10). Use different model families for Builder and Examiner, to avoid shared misreadings.
- [ ] Write the exact id in three places: the BAND agent field, `factory/config/opencode.<role>.jsonc` `"model"`, and line 2 of `mandates/<role>.md`.
- [ ] `python3 factory/lint_mandates.py mandates/*.md --banned factory/banned_words.txt` → `LINT PASS` (no `--allow-placeholder` now).
- [ ] Commit the model choice to the factory repo.

## 3. Workspaces and seats (A2, A4, A5, A6, A14, A15)

- [ ] Throwaway submission repo for R0 (any empty repo; `seed_export.py` from `HEAD` is fine for a rehearsal).
- [ ] `python3 factory/setup_workspaces.py --root /factory --repo <r0 repo> --human "<your BAND name>" --fresh --kit ~/kit --kit-python ~/kit-venv/bin/python --track toy`
  (R1 uses `--track exposure`.) The kit is copied to `/factory/kit`; the Examiner's card gains `stage_check.py`.
- [ ] Three owned agents created in BAND (`docs/SEATS.md` §2), each with its mandate attached and "Runtime check passed".
- [ ] **Each seat really loaded its own config** (OpenCode reads `$PWD`; a launcher that gets it wrong loads no rules at all). First tool call from each seat: `pwd && opencode debug config | head -5`. The directory must be the seat's workspace and the model the one you chose. Then check the activity feed shows that model on the seat's first reply.
- [ ] `opencode debug config` in each workspace shows a `permission` block, not `permissions` (OpenCode V1 rejects the V2 array). If your OpenCode is V2, install `factory/config/opencode2.<role>.jsonc` instead.
- [ ] If BAND lets you set seat environment variables, set `OPENCODE_DISABLE_CLAUDE_CODE=1` and `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` (the configs already deny the `skill` tool).
- [ ] All three seats run on the host (AM-24). The walls are the OpenCode rules plus the audit, so the self-tests run with `--host`, and their OS-level WARNINGS are expected. Say so in FACTORY.md.
- [ ] New room with all three agents. Run the wall proofs in `docs/SEATS.md` §4 as tool calls from each seat (A4, A5, A6, A14).
- [ ] Examiner: `bin/fx browser_check.py --expect-offline` → `BROWSER PASS ... offline=yes` (A15). If it reports UNAVAILABLE, record the fallback line in `factory/READY.md`.
- [ ] Served-product network (review 2). After the first `svc.py up`, from a terminal (not a seat):
  `docker run --rm --network cleanroom-serve <any image with getent> getent hosts example.com` must
  print nothing, and a request from such a container to the host's address on that network
  (`docker network inspect cleanroom-serve -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}'`) must not
  reach a server you start on the host. If the host is reachable, stop new connections from that
  network to the host as root:
  `iptables -I INPUT -s 172.31.250.0/24 -m conntrack --ctstate NEW -j DROP` (svc.py pins that subnet; an older `cleanroom-serve` network on another subnet is refused, so remove it once with `docker network rm cleanroom-serve`)
  (the probes still arrive through the published ports, and the product's replies are not new
  connections), then re-run the serve test in `factory/tests/test_svc_clean.py`. If the name
  resolves, note it: reading anything sent that way needs a DNS server on the internet that the
  Builder controls. Record both results in `factory/READY.md`.
- [ ] Optional, strongest wall (review 3). The rules and the audit match command text, and every
  seat runs as you, so a seat that disguises a path or a key read can still reach it. If BAND can
  start the Builder seat under another OS user (or in its own sandbox), do it: create a user for it
  (`sudo useradd -m cr-builder`), give it `ws-builder` (`sudo chown -R cr-builder:$(id -gn) /factory/ws-builder && sudo chmod -R g+rX /factory/ws-builder`,
  so the Foreman can still read it), and leave `ws-foreman`, `ws-examiner` and `artifacts` yours
  at 0700. Then `sudo -u cr-builder cat /factory/ws-examiner/COMMANDS.md` must fail. Record
  whether you could do this in FACTORY.md; without it, say the walls are rules plus audit.

## 4. Transcript format (A10)

- [ ] Room actions > Download > Full transcript [V]. Never "Download filtered" [P]. Save it as `room-day0.json`.
- [ ] `python3 factory/barrier_audit.py --transcript room-day0.json --seats /factory/ws-foreman/seats.json --fingerprints-dir /factory/artifacts/fp --root /factory`
  - check `format=` and `unrecognised=` in the summary. If tool events are missing or `unrecognised` is high, adjust the key lists at the top of `factory/transcript.py` (the only file that knows the export format) and add a fixture test.
- [ ] `python3 factory/metrics.py --transcript room-day0.json --seats /factory/ws-foreman/seats.json`: check that timestamps were read (`time=` is not `unknown`).

## 5. R0 rehearsal (A11)

Optional first pass without BAND: `rehearsal/room.py` runs the same three seats in OpenCode
and routes @mentions itself (see `rehearsal/README.md`). It tests the mandates, configs and
protocol. It does not test BAND, its export format, its prompts or the sandboxes.

Follow `docs/RUNBOOK.md` R0 with `rehearsal/dispatch.md`, or better, with the kit's practice
track: `make_dispatch.py --spec-dir /factory/kit/challenges/toy/spec --track toy ...` (its full
suite ships, so `stage_check.py` shows the whole loop). Finish the loop as the guide asks:
download the room, `opencode_usage.py`, then `cd ~/kit && ~/kit-venv/bin/python -m harness check <toy result repo> --track toy`.

- [ ] Every approval prompt seen gets a standing Allow always / Deny always answer (Runtime > Tool approvals) [V].
- [ ] Repeat until a full rehearsal has **zero human messages after the dispatch and zero prompts**.
- [ ] Audit: `AUDIT PASS ... leaks=0 ... violations=0`.
- [ ] Record time and cost per milestone from `metrics.py`. Set the wall-clock targets in the budgets table (spec §6).

## 6. Before kick-off (Mon Dec 14, 18:00 Lagos)

- [ ] Open questions ready to ask publicly (spec §15, seven items).
- [ ] At kick-off: draft the task nouns with `python3 factory/task_terms.py --task ~/task.md --out factory/banned_words.task.txt` (gitignored), review the draft by hand, then build the dispatch with `make_dispatch.py` (`docs/RUNBOOK.md` R1). Then run
  `python3 factory/lint_mandates.py mandates/*.md --banned factory/banned_words.txt --banned factory/banned_words.task.txt`.
