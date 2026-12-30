# Goals

What this framework is for. Read it before deciding what to build, and when two good ideas pull in
different directions. `CLAUDE.md` says how to work on this repo; this says why the work exists, and
it wins when they disagree.

Written on 2026-12-11, after five releases (0.29–0.33) that each followed every rule in `CLAUDE.md`
and together moved the framework away from its purpose: worktrees in parallel, and then a person at
a terminal to approve, thaw and release what the agents had finished. Every one of those barriers
was locally reasonable. Nothing written said what they cost.

Revised on 2026-12-16, after twenty more releases that each served "the work lands" and together
took the developer's hands off the system: hours of checks in the background for a note, agents
nobody had asked for, a machine always waiting on something that could not be seen or stopped. The
priorities below did not name any of that, so nothing lost to it. Now they do.

## The mission

**Turn a task handed to an agent into work that has landed — merged, released, deployed,
installed — with as little of the developer's attention, and as few tokens, as it takes.**

## Priorities, for when goals conflict

In this order. A higher one wins; a lower one is never a reason to give up a higher one.

1. **No undeclared irreversible harm.** Nothing that acts on the world and does not undo, unless the
   developer declared it (an `after:` step, a policy entry) or asked for it.
2. **The developer can see it and stop it.** Whatever runs says that it runs, what it is doing and
   for how long, and one command stops it. Seeing and stopping are theirs to use when they like: this
   is never a reason to ask them something.
3. **The work lands.** Done means in use, not committed.
4. **The developer's attention.** Every question, confirmation and command left for them is a cost.
5. **Cost in proportion to the work.** Tokens, minutes and the load on their machine follow the size
   and the risk of the change. Spend that buys priority 3 or 4 is not waste; the same checks for a
   note and for a migration are.

The test this gives, for any proposal: **a stop or a human step is allowed only when it protects a
decision nobody but the developer can take.** Anything else that can go wrong is handled by
recovery the agent performs itself, bounded by a count it cannot raise (`CLAUDE.md` rule 3). "Ask
to be safe" loses to "recover, bounded" every time priority 1 is not at stake.

## Principles

Each says what it is, what serves it today, and what a regression looks like — because a principle
whose regression nobody can see is the one that erodes.

| Principle | Served by | A regression looks like |
|---|---|---|
| **Reach the end, without barriers.** No pause, confirmation or leftover command between an approved task and landed work. | the charter, the autopilot `Stop` hook, the integration queue, `after:` steps | a task that needs the developer to type or confirm something to finish |
| **In proportion.** A small change is quick and has no agents; a complex one is designed, checked whole and reviewed. | `lanes.py level`, the quick gate, `gate_skip`, one full gate per change | minutes of checks for one line; an agent on work nobody called complex |
| **Seen and stoppable.** One view of everything in the background, one command to stop it. | `activity.py`, the status line, one full gate at a time on the machine | a process the developer finds with `ps`; a wait with no end |
| **Parallel work.** Independent work runs at once, in isolation, and integrates itself. | lanes, worktree isolation, the queue | sessions that collide, or wait on each other for no reason |
| **The right model for each task.** Cost follows difficulty, decided by the policy, not by mood; in doubt the stronger model, because a wrong answer costs more than the saving. | tiers, routing, pinned-model agents, the classifier, one model up after a failure | mechanical work on Opus; critical or hard work on a model too small for it; the same model tried twice on the same failure |
| **Readable at first glance.** The verdict first, then only what the developer needs. | the Signals output style, DONE / NOT DONE / BLOCKED, "where the work landed" | a report that has to be read twice to know whether it finished |
| **Defer what is not now.** Findings that are not the task go to a backlog, not into the diff. | `/efficiency:backlog` | a session that widens into work nobody asked for |
| **Agents that reach their data.** Databases, analytics, servers configured once, so an agent finds out for itself instead of asking. | `init`'s tool detection, `.efficiency/tools.md` — still partial | an agent asking the developer for something it could have read |

## Adjacent goals

Not asked for in so many words, but each of the principles above depends on them.

- **Predictable spend.** Ceilings per task, the spend meter, `run-report`. Autonomy without a ceiling
  is a liability, so this is what makes priority 4 affordable.
- **The framework costs less than it saves.** The charter is injected into every session, so every
  line in it is paid for again and again (18 KB on 2026-12-11). Growth there needs a reason.
- **Recovery, bounded.** A red gate, a conflict, a failed push or deploy is fixed by the agent, a
  counted number of times, and only then stops. This is what replaces a human gate.
- **Traceable autonomy.** The run log, commits signed by session and lane. Not asking the developer
  is acceptable because they can always see what was decided without them.
- **Continuity across sessions.** Resume, the handoff in the last commit, the backlog. Context does
  not live only in one session's head.
- **Adoption at near-zero cost.** One `init`, any stack, no packages.

## Means, not goals

Measuring the platform (rule 1), failing closed on a blind guard (rule 2), a test for every guard
(rule 4), versioning and releasing (rule 6). They exist to make the goals above reliable. **None of
them is a reason to add a stop.** When one seems to require a human step, the design is wrong:
find the bounded, automatic version.

## Non-goals

- **Code quality.** Whatever standards a project declares; `agents/reviewer.md` checks only that a
  diff does what its task said (rule 5).
- **Product decisions.** What to build stays the developer's. The framework removes the questions
  that are not decisions, never the ones that are.
- **A security sandbox.** The permission mode and the platform's classifier do that job.
- **Zero questions.** The goal is that every remaining question is one only the developer could
  answer.

## When it is 1.0

1.0 says to a consumer: what you pin now will not move under you. It is the developer's decision,
taken on purpose: before 1.0 a release fragment's `bump: major` counts as minor
(`scripts/lib/fragments.py`), so no branch can reach it by accident. These conditions make the
decision a check rather than an opinion. All of them hold at once, observed, not expected:

1. **The consumer contract has stopped moving.** No change of the changelog's *major* kind (a
   consumer must edit their config to keep working) and no renamed or removed policy key, template
   field, skill or agent in the last three minor releases.
2. **Releases cut themselves.** The queue's stamp is switched on in this repo (`G-RELEASE-AT-QUEUE`,
   phase B2), and the last three releases were written by it, with no version file edited by hand.
3. **Unattended runs finish.** The last five autopilot runs here ended DONE or on a declared
   `stop_for`; none was stopped by a defect of the framework itself (an unmeasured spend, a gate run
   on a half-written tree, a guard firing on the wrong session).
4. **No open guard defect on the critical tier.** The backlog holds no open item against a path the
   policy lists as `critical`.
5. **The measurements are current.** The gate reports no section due for re-measurement on the
   installed Claude Code.
6. **It works somewhere else.** At least one other project has adopted the framework and landed
   autonomous work end to end with it.

The numbers are a starting point; changing them is a decision like any other, made here, in
writing, before the release and not for it.

## How the gate holds this

`scripts/lib/check-no-human-step.py` fails the gate when a shipped file tells the model that a
person must run a command, open a terminal or approve before work can land. Rule 4's tests prove
that a guard stops something; this is the check in the other direction, that delivery is not
stopped by one. A reviewer asked to judge a change to this repo also asks: **does it add a stop, a
confirmation or a command for the developer — and if so, which decision of theirs alone does it
protect? And does it start work in the background — and if so, where does the developer see it, how
do they stop it, and what makes it as small as the change?**
