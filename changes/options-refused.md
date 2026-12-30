bump: patch

### Fixed

- **An option is never ignored by `activity.py`, `integrate.py` or `lanes.py`.** After a subcommand,
  `--help` and any mistyped option were skipped and the subcommand ran: `activity.py stop --help`
  paused the queue, `integrate.py run --help` drained it. `--help` and `-h` now print every form and
  exit 0, at every level; an option the subcommand does not have, or one without its value, is named on
  stderr with the usage, exit 2; neither does anything else. What follows `--`, and a `-m` message, are
  taken as they are. `scripts/lib/remeasure.py` had the same defect and started paid probes.
