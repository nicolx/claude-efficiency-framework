bump: patch

### Changed

- **How long a run may go without progress depends on the task and on the model, not on a fixed
  $10.** Since 0.59.2 that figure ends a turn, and $10 was tighter than the ceilings it sat under.
  `budget.idle_share` is a percentage of the task's own ceiling, by the model the plan gives it: 50
  for Haiku and Sonnet, 75 for Opus or when no model is named. As shipped that is $10 for a
  mechanical task, $20 standard, $60 hard, and twice or four times as much in a larger run.
- A policy still holding the shipped `idle_usd: 10.00` is upgraded at session start, and is not held
  to it meanwhile; neither is a run already under way. Any other `idle_usd` stays, as a cap of the
  project's own. A project that chose 10.00 adds `idle_share` to `upgrades_declined`.
