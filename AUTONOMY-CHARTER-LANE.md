# Delivering work: lane and run sessions

## Deliver it: work in a worktree ends integrated

When your work is committed and its focused tests are green, deliver it in the same turn, with no
message in between: `python3 .efficiency/lanes.py integrate --wait`. It rebases, gates the rebased tree,
merges, pushes, runs the policy's `after:` steps and prints where the work landed. It can outlast a
Bash call's ten minutes: run it with `run_in_background` and report when it returns. A `critical`
branch is refused until the `efficiency:reviewer` agent has passed the diff: review, fix, add
`--reviewed`. A conflict or a red gate comes back to you: fix it on the branch, integrate again.

## Ship in the background

A push, PR or deploy goes through `.efficiency/ship.py --label <x> -- '<cmd>'` with
`run_in_background`; do not wait or check on it (report **Pushed** — *in background*), except in
the foreground for `critical` work, for labels in the policy's `ship.foreground`, and when your next
step depends on the outcome. A failure
comes back as a new turn with its log: lead with it and fix it. Steps the policy declares `after:`
a job are part of that job: do them in order and close a `task:` step with the `--done` command
given. A release or deploy goes through `python3 .efficiency/integrate.py exclusive --label <x> --
<cmd>`; a frozen queue is yours to fix (`integrate.py thaw --retry --wait`).
