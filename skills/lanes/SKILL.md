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
2. **Route each lane** by its highest tier, exactly as `.efficiency/policy.md` routes a task.
3. **Show the developer the lanes** — name, tasks, model — and wait for the yes. That approval is
   the plan approval: do not ask again per lane.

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
  `python3 .efficiency/lanes.py integrate`, which hands the branch to the integration queue;
- that its last commit's message body is the **handoff**: what was done, what was not, what the
  next person must know. Whoever closes the lane copies it into the registry, and it is what
  survives once the transcript is gone.

The lane starts in the permission mode the policy names under `lanes.lane_permission_mode`
(default `auto`, whose classifier approves safe actions; in `acceptEdits` a lane stopped on the first
improvised command with a `$` in it, § 27). A lane that still stops on a
permission shows on the status line as **waiting for you**, and `claude attach <id>` answers it.

## Sessions the developer opens by hand

A developer who opens several terminals in this folder gets the same isolation without asking:
with `lanes.isolate_sessions` on (the default), each session moves into its own worktree with
`EnterWorktree` before its first change, and ends with `python3 .efficiency/lanes.py integrate`,
which submits its current branch. Those sessions are not lanes — nothing opened them, nothing
closes them, and a failed integration waits for them instead of forking a fix. The hooks say all of
this to the session at the moment it matters; nothing here needs doing for them.

## Watching, resuming

```bash
python3 .efficiency/lanes.py status    # state, commits ahead, model, session, origin
python3 .efficiency/lanes.py resume <name>
```

`resume` prints a forked resume of the lane's own session. It works after the lane's worktree is
gone (§ 26): the conversation, not the folder, is what carries the context. Fix a lane's failure
there rather than from here.

Every commit a lane makes is signed `Claude-Session:`, `Claude-Lane:` and `Claude-Origin:` by the
repository's commit hook, if `/efficiency:init` installed it. `git log` then answers which session
did what, and from which it is resumed.

Open a lane with `--critical` when the routing policy puts its work in the critical tier: the queue
then holds it until the developer runs `python3 .efficiency/integrate.py approve <branch>` in their
own terminal. That command refuses to run without one, so you cannot give the approval yourself.

## Integration

`lanes.py integrate` queues the branch and starts the runner in the background. One lane at a time,
under a lock, the runner rebases it onto the base, runs the gate on the rebased tree, fast-forwards
the base **in the main checkout**, pushes, runs the policy's `after:` steps for `integrate`, and
closes the lane. While lanes run, leave the main checkout clean: a dirty one pauses the queue rather
than merge onto someone's work.

```bash
python3 .efficiency/integrate.py status
```

- **A conflict or a red gate** concerns only that lane. The queue moves on, and a forked resume of
  the lane's own session is started to fix it (§ 28) and to integrate again. The attempts are
  counted by the queue, not by the lane. Past `queue.fix_retries`, the lane waits for the developer.
- **A failed push or a failed `after:` step** happened after the merge, so it concerns everyone: the
  queue **freezes**. Report it and stop. Only the developer thaws it, in their own terminal, with
  `python3 .efficiency/integrate.py thaw`; a deploy is never retried on its own.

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
