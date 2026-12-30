bump: patch

### Changed

- **One critical task no longer doubles the whole run.** Its own ceiling is already four times a
  standard one, so it counted twice: $320 for the task, and twice the room for every other. It is
  $160 again, in a run whose size follows the number of tasks, or how many are hard and critical
  when most are.
- **A PASS outlives a re-wrapped paragraph and a reworded release note.** A critical branch needed a
  new review for either. Where the lines of a paragraph break in Markdown no longer counts, unless
  the file is critical; nor do the paths of the new `queue.review_skip`. Words, code, frontmatter,
  tables and indentation still do.

### Fixed

- The queue's stamp lays out this repo's release fragments itself, blank lines and wrapping, instead
  of the gate refusing a delivery over them.
