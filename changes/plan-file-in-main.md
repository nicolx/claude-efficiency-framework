bump: patch

### Fixed — plan mode works in the main checkout

In a project that keeps its plans in the repository (`plansDirectory`), the isolation hook refused
the plan file itself: the session left plan mode with a plan that had never been saved, then opened a
worktree only to write it. Planning changes no code, so a session now plans where it is. Only the
plan file is let through, only in plan mode; everything else in the main checkout is refused as before.

The plan does not pause the integration queue while it waits there, and it moves into the worktree
when the session starts to implement, so it is committed with the work. A session that works in
place delivers it with its changes (§ NEW-plan-file).

### Fixed — the queue's "dirty" message names the first file whole

The first changed path lost its first character, which also kept a framework file listed first from
being recognised as one.
