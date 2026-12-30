bump: patch

### Fixed

- **An option is never ignored by `activity.py`, `integrate.py` or `lanes.py`.** After a
  subcommand, `--help` and any mistyped option were skipped and the subcommand ran: `activity.py
  stop --help` paused the queue, `integrate.py run --help` drained it. `--help` and `-h` now
  print every form and exit 0, at every level; an option the subcommand does not have, or one
  without its value, is named on stderr with the usage, exit 2; neither does anything else. What
  follows `--`, and a `-m` message, are taken as they are. `scripts/lib/remeasure.py` had the
  same defect and started paid probes.
- **A lane waiting for its own background command is no longer shown as `waiting for you`**,
  with ⛔ and a banner. Claude Code sends the same idle notification in both cases; the lane's
  session file tells them apart (`docs/verified-platform-behaviour.md` § 27,
  `scripts/probes/parallel-lanes.sh idle`). A permission is still reported at once, and a
  question as soon as no command of the lane's is running.
