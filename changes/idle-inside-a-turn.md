bump: patch

### Fixed

- **A long turn that goes nowhere is stopped at `idle_usd`, not at the ceiling.** The idle check ($10
  with no task closed and no file changed) was read only when a turn ended, so inside one long turn
  the first limit was the task's ceiling, $40 or more. Now the calls are refused once the figure is
  reached, except edits, the turn ends, and the supervisor judges the work there. With
  `supervisor: off` nothing changes.
- **Progress is dated at when the work moved, not at when the hook looked.** A turn that changed a
  file in its first minute and then spent $30 going nowhere was never judged. A run may therefore
  meet the supervisor earlier than before. What a subagent changes in a worktree of its own counts.
- A `converging` verdict restarts the idle clock whatever asked for it, the ceiling included.
