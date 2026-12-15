# Probe guide

This guide is for the Examiner seat. It is generic and contains no task words.
Copy it into the Examiner's workspace before every run.

## Probe classes
Every milestone's suite covers each class the requirements make testable. If a
class has nothing testable in this milestone, say so in the suite's index.

| Class | What a probe does |
|---|---|
| idempotency | Repeats the same write with the same retry key, then sends a different body under the same key. |
| atomicity | Sends a multi-item change where one item is invalid. Nothing may apply. |
| lost_response | Times out on the client side and retries. The product must not apply the change twice. |
| stale_state | Acts on an outdated version. Expects a conflict or a safe merge, whichever the requirements say. |
| temporal | Checks rules that take effect from a point in time, and corrections to the past. History stays truthful. |
| bulk_change | Changes many existing records at once. All-or-nothing; history stays intact. |
| validation | Violates each stated constraint, one at a time. |
| concurrency | Sends conflicting writes in parallel. Every invariant still holds. |
| export_import | Exports and re-imports. The round trip preserves state exactly. |
| ui_state | Uses a headless browser to reach the loading, empty, error and success states. |
| ui_responsive | Runs the same flows at 390 px and 1280 px wide. No overflow, and every control is usable. |
| startup | Starts the product from clean; the first request succeeds within the limit the requirements state. |

## Probe file header
Every probe is one file. Its first lines are this header. Each line may start with a
comment marker (`#`, `//`, `--` or `;`) so the file stays valid code:

```
id: P-<milestone>-<seq>
requirement: <clause reference>
class: <one class from the table>
interpretation: none | <the reading you chose, in one sentence>
```

## Runner rules
- HTTP probes use only the Python standard library. UI probes use the browser
  that is preinstalled in this workspace. Never install anything during a run.
- Every probe starts from a known state. If you were given a reset address, call
  it before each probe that depends on state.
- A probe passes or fails. It never retries until it passes.
- On failure, a probe prints one plain sentence as its last line of output, then
  exits non-zero. That sentence is what reaches the room. Never put inputs or
  expected values in it. Assertion messages and tracebacks are never reported,
  only the exception type.

## Helper files and the sealed set
- Files under the probe directory that are not probes (fixtures, shared modules) are
  frozen by the sealed commit: the envelope script hashes every one that exists when
  you commit, and refuses to open if any of them changed or a new one appeared.
- Notes (`.md` files such as the suite index) and hidden files are not frozen.
- Put a later milestone's helpers in its own folder, `m<k>/`. Never edit or remove a
  helper after a commit.
- Probe ids have one form: `P-<milestone>-<seq>`. A file whose `id:` line has any other
  form is refused, never skipped.

## Reports
- Findings report: first the pass counts for each milestone, then one line per
  failure: `<probe id> | <requirement> | <class> | <one plain sentence>`.
- Re-check report: pass counts only.
- Sealed report: working and sealed pass rates, then the sealed failures in the
  findings format.
