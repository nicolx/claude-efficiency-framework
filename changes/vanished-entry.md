bump: patch

### Fixed — an entry whose branch and worktree were removed no longer holds the status line

A session that removed its own worktree and branch (`git worktree remove` and `git branch -D`, or
`ExitWorktree` with `remove`) after its integration stopped left an entry nothing could act on: the
status line went on saying "integration stopped" for days, since only the queue's own prune ever
settled entries and it never looked at this one. The queue's prune now settles an entry that stopped
(`waiting` or `fixing`) once its branch and its worktree are both gone, on evidence only:

- The queue records the branch's tip on submission and again whenever an integration stops
  (`branch_tip`, apart from `tip`, which is the tip that landed and survives a resubmission). If that
  commit is in the base, as itself or as an equal patch, the entry becomes `done`.
- Otherwise it becomes `vanished`: the status line clears, and the model is told once, with the full
  sha and the `git branch` command that brings the commit back until git collects it. Nothing is
  asked of the developer.
- A branch git cannot be asked about, a worktree path that still exists, an in-place or frozen entry,
  or an entry resubmitted during the sweep is left as it is.

`ExitWorktree` `remove` now starts the same sweep as `keep` (it removes nothing the queue would, but
it can leave such an entry), and a `SessionEnd` whose working directory is the deleted worktree is no
longer ignored.
