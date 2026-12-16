bump: patch

### Fixed — a lane whose branch and worktree are both gone can be closed

`lanes.py close <name> --abandon` refused a lane whose branch had been removed by hand without
landing ("no branch left to check"), so its record stayed open, and counted as an open lane, for
good. It now closes it when git says the branch is not there and the worktree does not exist; a
plain `close` says to use `--abandon`.

Two selftest checks no longer fail by timing: one told "went ahead" from "waited" by a margin a
loaded machine could use up, the other went on at the push, while the delivery was still dropping
its registry.
