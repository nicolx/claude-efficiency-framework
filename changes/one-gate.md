bump: minor

### Added — one full gate at a time on the machine

Two projects delivering together ran their whole suites side by side: each took longer, and the
machine was unusable meanwhile. A full gate, the queue's or the autopilot's, now waits for the one
already running in any other project.

- What waits says so: `integrating X · waiting for the gate of <project>`, in the status line and in
  `activity.py show`, and it can be stopped like a gate that runs.
- It can only delay. A holder that dies frees the turn at once, and after `queue.gate_wait` seconds
  (1800; 0 turns it off) the gate runs anyway.
- A quick gate never waits, and the wait is not counted in how long a gate "usually" takes.

### Fixed — the steps left after a refused one are listed in their order

`integrate --wait` printed them newest first, under the words "in this order".
