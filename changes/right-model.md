bump: minor

### Added

- **Hard work goes to Opus, whatever file it touches.** Until now the model followed the risk of
  the path alone, so a difficult task outside the declared paths went to Sonnet. Difficulty is
  now judged apart: an unknown cause, a design choice or intricate logic is `hard` (`implement:
  opus`). Haiku gets only work written out in full whose result a check verifies. In doubt, the
  stronger model.
- **`efficiency:classifier`** (Opus, read-only) judges a list of tasks once, when the session
  writing the plan runs on a smaller model; **`efficiency:implementer-deep`** (Opus) does the
  hard and the critical work for such a session.
- **An attempt that fails goes one model up**, Haiku to Sonnet to Opus, never the same model
  twice on the same failure; the red-gate message says so, and sends the last attempt to Opus. A
  lint or format red is fixed in place.

### Changed

- **Critical code is written by Opus** (`critical: implement: opus`), no longer only designed
  and reviewed by it. A policy still holding the shipped line is upgraded at session start, and
  so is `tier_multiplier`, which gains `hard: 2`. To keep the old values, put
  `critical_implement` or `hard_multiplier` in `upgrades_declined`, which now silences these
  rows too.
- `lanes.py level` says that it sets the checks and not the model, so a small change whose cause
  is hard still reaches Opus.

### Fixed

- **Changing `model=` or `review=` on a task line no longer resets the run.** It read as a new
  plan and put every counter and spend window back to zero. A run in flight across the upgrade
  keeps its counters and its owner.
