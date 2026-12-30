---
name: lanes
description: Open parallel lanes — background Claude sessions, each in its own git worktree and branch, working beside this one the way a team of people would — and watch, resume or close them. Costs one session per lane, so never open one unasked. Use when the developer asks to split work across parallel sessions or worktrees — "open lanes for these", "work on these in parallel sessions", "simulate a team on this", "apri delle corsie", "lavoriamo in parallelo su worktree diversi" — or asks how the lanes are doing, or wants one resumed or closed.
---

# lanes

A **team** is this session. A **lane** is a background session it opens in its own worktree
(`claude --bg --worktree`), on its own branch, with its own model, autopilot and spend ceiling. The
developer keeps talking to this session while the lanes work; nothing they do touches this
checkout. `.efficiency/lanes.py` is the tool; this skill is when and how to use it.

Lanes are not `efficiency:fanout`. Fan-out runs short, fully specified items as subagents that end
with the turn. A lane is a colleague: it lasts, it can be attached to (`claude attach`), and its
context survives it.

## Before opening any

1. **Group the work into lanes that cannot collide.** Two lanes must not touch the same files: use
   each task's `files=` from the run, as fast mode does. A task without `files=` gets a lane of its
   own or stays here. Prefer fewer, larger lanes: every lane is a session paid for in full, and
   every lane is a branch someone has to integrate.
2. **Route each lane** by its highest tier, exactly as `.efficiency/policy.md` routes a task, and
   open it on the strongest model any of its tasks needs: one hard task makes it an `opus` lane.
   Difficulty is judged as `plan-run` section 2 defines it, by the `efficiency:classifier` agent
   once for all the lanes when this session runs on a model smaller than Opus. Write each task's
   tier and model in the brief: the lane copies them and does not classify again.
3. **Show the developer the lanes** — name, tasks, model — and wait for the yes. That approval is
   the plan approval: do not ask again per lane. When a lane outside the critical paths is
   substantial enough to deserve the reviewer, ask in that same message whether they want it; for
   simple work do not ask, and no answer means no review.

## Opening

One command per lane, from the main checkout:

```bash
python3 .efficiency/lanes.py open <name> --model <model> -- "<brief>"
```

The name is the branch's suffix and the worktree's folder: short, lowercase, about the work
(`auth-refresh`, not `lane1`). The brief is everything the lane will ever know, so write it for a
colleague who has not heard this conversation:

- the tasks, each with its acceptance criteria, as a run would carry them;
- **"Carry this through to completion without checking in"** — that line arms its autopilot;
- the gate to run, and that it commits on its own branch and **never merges into the base branch
  itself**;
- that when the work is committed and the gate is green, its **last step** is
  `python3 .efficiency/lanes.py integrate --wait`, which hands the branch to the integration queue
  and waits until it is merged, pushed and every `after:` step has run — a critical lane passes
  the `efficiency:reviewer` agent first and adds `--reviewed`;
- that its last commit's message body is the **handoff**: what was done, what was not, what the
  next person must know. Whoever closes the lane copies it into the registry, and it is what
  survives once the transcript is gone.

The lane starts in the permission mode the policy names under `lanes.lane_permission_mode`
(default `auto`, whose classifier approves safe actions; in `acceptEdits` a lane stopped on the first
improvised command with a `$` in it, § 27). A lane that still stops on a
permission shows on the status line as **waiting for you**, and `claude attach <id>` answers it. So
does one that asks a question, or that has sat idle beside a command of its own for half an hour.

## Sessions the developer opens by hand

A developer who opens several terminals in this folder gets the same isolation without asking:
with `lanes.isolate_sessions` on (the default), each session moves into its own worktree with
`EnterWorktree` before its first change, and ends with `python3 .efficiency/lanes.py integrate
--wait`, which submits its current branch and returns once it has landed. Those sessions are not
lanes — nothing opened them, nothing closes them, and a failed integration goes back to them
instead of forking a fix. The hooks say all of
this to the session at the moment it matters; nothing here needs doing for them. Under
`isolate_sessions: auto` the first change decides instead: a session alone in its checkout (a clone
of its own) works there, and only one that would share it is moved.

## Watching, resuming

```bash
python3 .efficiency/lanes.py status    # state, commits ahead, model, session, origin
python3 .efficiency/lanes.py resume <name>
python3 .efficiency/lanes.py watch     # the live view the developer keeps open: every lane's tasks, bar and ETA
```

`watch` is the developer's window into the lanes, for them to look at when they like: an overall bar,
then per lane its tasks from its `run.md` (DONE, IN PROGRESS, WAITING, BLOCKED with what it needs),
the lane's last action, and a number key that attaches to it. It reads the lanes' own files, so
keeping the run file's task list accurate (a task split or added goes in the file) is what keeps it
true. The status line carries the same figures in one short form. A system notification says when a
lane lands, a run stops, or a lane waits on the developer, and when every lane a session opened has
finished that session is handed one digest to turn into the final report: you are not asked to
write progress messages in between.

`resume` prints a forked resume of the lane's own session. It works after the lane's worktree is
gone (§ 26): the conversation, not the folder, is what carries the context. Fix a lane's failure
there rather than from here.

Every commit a lane makes is signed `Claude-Session:`, `Claude-Lane:` and `Claude-Origin:` by the
repository's commit hook, if `/efficiency:init` installed it. `git log` then answers which session
did what, and from which it is resumed.

Open a lane with `--critical` when its work touches a path the policy declares critical, or when the
developer chose a review for it. Its
branch, like any branch touching a path the policy declares critical, is refused at submit until
the `efficiency:reviewer` agent has passed the diff: a hook records its PASS against the branch's tip,
and the queue accepts only that record (`--reviewed` alone is refused; a new commit needs a new
review). That review is the whole approval: nothing waits for the developer.

## Integration

`lanes.py integrate` queues the branch and starts the runner in the background. One lane at a time,
under a lock, the runner rebases it onto the base, runs the gate on the rebased tree, fast-forwards
the base **in the main checkout**, pushes, runs the policy's `after:` steps for `integrate`, and
closes the lane. While lanes run, leave the main checkout clean: a dirty one pauses the queue rather
than merge onto someone's work.

```bash
python3 .efficiency/integrate.py status
```

- A policy may declare `queue.queue_stamp`: a command the queue runs after the rebase and before the
  gate, in a throwaway checkout of the rebased tip, and commits there (`Efficiency-Stamp:` trailer).
  The lane's branch and worktree are never touched by it. When set, the gate also runs in that fresh
  checkout with no installed dependencies, so `queue_gate` must be self-sufficient (e.g.
  `npm ci && npm test`).
- A policy may declare `queue.gate_skip`, path patterns its gate never reads: a branch whose every
  changed file matches one lands without the gate, and `--wait` says `gate: skipped`.
- After a critical branch's PASS, re-wrapping a paragraph of Markdown or changing a file that matches
  `queue.review_skip` (release notes) keeps it. Any other change needs a new review.
- **A conflict or a red gate** concerns only that lane. The queue moves on, and a forked resume of
  the lane's own session is started to fix it (§ 28) and to integrate again. The attempts are
  counted by the queue, not by the lane. Past `queue.fix_retries`, the entry stops and says why:
  fix it on its branch and integrate again, or `integrate.py drop <branch>` if it is abandoned.
- **A failed push or a failed `after:` step** happened after the merge, so it concerns everyone: the
  queue **freezes**. Find the cause, fix it, and run `python3 .efficiency/integrate.py thaw --retry
  --wait`, which pushes and runs the steps again — up to `queue.fix_retries` times. Plain `thaw`
  when you completed the failed step yourself.

A release or a deploy run outside the queue still takes its lock, so it never runs beside an
integration:

```bash
python3 .efficiency/integrate.py exclusive --label release -- bash scripts/release.sh
```

## Closing

The queue closes a lane it has integrated. By hand:

```bash
python3 .efficiency/lanes.py close <name>
```

It refuses a lane whose branch is not yet in the base branch. Closing stops the session, removes its
worktree and branch, checks they really are gone, and keeps the handoff and the session id in the
registry.

`close <name> --abandon` throws a lane's committed work away, for a lane whose result is not wanted.
Only when the developer says so. Uncommitted changes still stop it, and the registry keeps the tip
sha, which brings the branch back until git collects it.
