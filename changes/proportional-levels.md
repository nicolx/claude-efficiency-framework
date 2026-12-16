bump: minor

### Added — checking in proportion to the work

Every change used to get the same full gate, usually twice: once by the session and once by the
queue. The size of the work now decides, in one place (`level` in `hooks/lanes.py`):

| Level | When | Checks |
|---|---|---|
| small | only `queue.gate_skip` files, or at most `small_lines` changed lines outside the tiers | none for notes, else `quick_gate` |
| normal | everything else | the full gate, once, by the queue |
| complex | a `critical` path, or more than `large_lines` lines | design, full gate, the reviewer's PASS |

- `python3 .efficiency/lanes.py level [files]` says it before the work starts; the charter has the
  session announce it in one line. The queue judges the real diff again and can only raise it, a
  lane opened as standard included.
- New policy keys, under `levels:`: `quick_gate`, `small_lines`, `large_lines`. A policy without
  them keeps the full gate for everything, and size alone never makes a change complex.
- A quick gate leaves no gate proof, so a release after it still runs the full gate.
- New policies no longer send `sensitive` work to the reviewer: the full gate is its check.

### Changed — the full gate runs once

The charter no longer asks a session to run the full gate itself when the queue is about to.

### Fixed — a session left open on an older plugin no longer puts its old tools back

Every `/clear` and compaction copied that session's own `.efficiency/*.py` over newer ones, so a
project could go back to a queue that did not know its policy. A newer version's tools now hold for
three days against an older one.
