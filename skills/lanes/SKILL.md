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
- the gate to run, and that it commits on its own branch through `.efficiency/ship.py` and
  **never merges into the base branch**;
- that its last commit's message body is the **handoff**: what was done, what was not, what the
  next person must know. Whoever closes the lane copies it into the registry, and it is what
  survives once the transcript is gone.

The lane starts in the permission mode the policy names under `lanes.lane_permission_mode`
(default `auto`, whose classifier approves safe actions; in `acceptEdits` a lane stopped on the first
improvised command with a `$` in it, § 27). A lane that still stops on a
permission shows on the status line as **waiting for you**, and `claude attach <id>` answers it.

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

## Closing

```bash
python3 .efficiency/lanes.py close <name>
```

It refuses a lane whose branch is not yet in the base branch: merging is integration, and it is not
this tool's job. Merge lanes **one at a time**, with the gate green after each, then close each one.
Closing stops the session, removes its worktree and branch, checks they really are gone, and keeps
the handoff and the session id in the registry.

`close <name> --abandon` throws a lane's committed work away, for a lane whose result is not wanted.
Only when the developer says so. Uncommitted changes still stop it, and the registry keeps the tip
sha, which brings the branch back until git collects it.
