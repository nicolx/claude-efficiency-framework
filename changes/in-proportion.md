bump: patch

### Changed

- **One critical task no longer doubles the whole run.** Its own ceiling is already four times a
  standard one, so it counted twice: $320 for the task, and twice the room for every other. It is
  $160 again, in a run whose size follows the number of tasks, or how many are hard and critical
  when most are.
- **A PASS outlives a reworded release note.** A critical branch needed a new review for it. A policy
  can now name such paths in `queue.review_skip`; a critical path and the policy itself never count
  as one, and any other change still needs its review.

### Fixed

- The queue's stamp lays out this repo's release fragments itself, blank lines and wrapping, instead
  of the gate refusing a delivery over them.
