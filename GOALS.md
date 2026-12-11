# Goals

What this framework is for. Read it before deciding what to build, and when two good ideas pull in
different directions. `CLAUDE.md` says how to work on this repo; this says why the work exists, and
it wins when they disagree.

Written on 2026-12-11, after five releases (0.29–0.33) that each followed every rule in `CLAUDE.md`
and together moved the framework away from its purpose: worktrees in parallel, and then a person at
a terminal to approve, thaw and release what the agents had finished. Every one of those barriers
was locally reasonable. Nothing written said what they cost.

## The mission

**Turn a task handed to an agent into work that has landed — merged, released, deployed,
installed — with as little of the developer's attention, and as few tokens, as it takes.**

## Priorities, for when goals conflict

In this order. A higher one wins; a lower one is never a reason to give up a higher one.

1. **No undeclared irreversible harm.** Nothing that acts on the world and does not undo, unless the
   developer declared it (an `after:` step, a policy entry) or asked for it.
2. **The work lands.** Done means in use, not committed.
3. **The developer's attention.** Every question, confirmation and command left for them is a cost.
4. **Tokens and money.** Spend that buys nothing is waste; spend that buys priority 2 or 3 is not.
5. **Wall-clock time.**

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
| **Parallel work.** Independent work runs at once, in isolation, and integrates itself. | lanes, worktree isolation, the queue | sessions that collide, or wait on each other for no reason |
| **The right model for each task.** Cost follows difficulty, decided by the policy, not by mood. | tiers, routing, pinned-model agents | mechanical work on Opus, critical work on Haiku |
| **Readable at first glance.** The verdict first, then only what the developer needs. | the Signals output style, DONE / NOT DONE / BLOCKED, "where the work landed" | a report that has to be read twice to know whether it finished |
| **Defer what is not now.** Findings that are not the task go to a backlog, not into the diff. | `/efficiency:backlog` | a session that widens into work nobody asked for |
| **Agents that reach their data.** Databases, analytics, servers configured once, so an agent finds out for itself instead of asking. | `init`'s tool detection, `.efficiency/tools.md` — still partial | an agent asking the developer for something it could have read |

## Adjacent goals

Not asked for in so many words, but each of the principles above depends on them.

- **Predictable spend.** Ceilings per task, the spend meter, `run-report`. Autonomy without a ceiling
  is a liability, so this is what makes priority 3 affordable.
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

## How the gate holds this

`scripts/lib/check-no-human-step.py` fails the gate when a shipped file tells the model that a
person must run a command, open a terminal or approve before work can land. Rule 4's tests prove
that a guard stops something; this is the check in the other direction, that delivery is not
stopped by one. A reviewer asked to judge a change to this repo also asks: **does it add a stop, a
confirmation or a command for the developer — and if so, which decision of theirs alone does it
protect?**
