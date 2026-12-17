bump: patch

### Changed — the gate takes a minute and a half, not seven

The six hook selftests ran one after the other, about six minutes of a seven-minute gate, half of it
spent waiting for a process or a timeout on a machine with idle cores. `scripts/lib/selftests.py`
now runs every case of every suite in one pool of forked processes, one per core, longest suites
first, while the rest of `scripts/qa.sh` runs beside it. Measured on a loaded machine: the whole
gate in 93 s, against 410 s, with every suite reporting the same number of checks as before.

A case that fails in the pool runs again alone, the way every case ran before, and the suite's line
says so; one that fails twice is red. The runner's own selftest proves a failing, raising, hung or
dead case is red, and that cases side by side never read each other's results. Each heading of the
gate now says how long it had been running.

### Fixed — the selftests no longer start the real tool detection

Every lanes and activity case that ran session-start launched, detached, the detection of the tools
installed on the machine running the tests, which asks docling and marker for their version: up to
21 at once, outliving the gate. Their fixtures now write the inventory first, as the autopilot
suite's already did.
