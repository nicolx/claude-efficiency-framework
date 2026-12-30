bump: minor

### Changed

- **The spend ceilings are wide enough not to meet a run that is going well.** `task_usd` ships at
  $40 instead of $5: $20 for a mechanical task, $40 standard, $80 hard or sensitive, $160 critical.
  A policy still holding the shipped 5.00 is upgraded at session start; one that chose it on purpose
  adds `wide_ceilings` to `upgrades_declined`.
- **A run going nowhere is judged after $10, however wide its ceiling.** `budget.idle_usd` is what
  can be spent with no task closed and no file changed before the supervisor is asked. It was half
  the window, which the wider ceilings would have moved to $20 and more. Per task at work in a fast
  wave, and never later than half the window.

### Added

- **Larger runs get more room.** The run's size multiplies both the ceilings and the automatic
  continuations: ×2 for a long run (6 tasks, or a critical one), ×4 for a very long one (16 tasks,
  or mostly hard and critical). The plan shows it before approval, `size:` in the run file is the
  developer's own choice, and it is fixed when the run starts. Tune it with `budget.run_multiplier`
  and `budget.run_size`.

### Fixed

- **A re-planned run starts from the approved continuations.** The hook wrote the budget a
  checkpoint had granted over the approved one, in the file a re-plan reads. It now goes in a line
  of its own, `continuations_ceiling:`.
