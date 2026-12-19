bump: patch

### Fixed

- **The policy upgrade no longer leaves the main checkout dirty.** Since 0.55.0 the session-start
  hook rewrote `.efficiency/policy.md` on disk at every session start and left it uncommitted. A
  dirty main checkout pauses the integration queue, so every delivery after it waited; sessions
  that pushed round the pause left the local base behind, and their worktrees were kept as holding
  an unmerged commit that was already on the remote (G-UPGRADE-DIRTY-CHECKOUT). The hook now
  rewrites only what it injects, and tells the session to write the file where it delivers from,
  with `python3 hooks/lib/policy_upgrade.py apply .efficiency/policy.md`; the notice repeats until
  the file is written.
