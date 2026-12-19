---
name: backlog
description: File something for a later session, or review what is already filed. Use it when you notice work that is not the task at hand — "that should be refactored", "there's a bug over there", "this could be faster" — and when the developer asks what is outstanding, what was deferred, or wants to pick an item up and start on it.
---

# backlog

The project's backlog holds work found while doing something else. Every entry
is for a **fresh session**, which is the entire reason it is written down instead
of acted on.

## Where it lives

One file per project, shared by every worktree and session of it, in no tracked tree:

```bash
B="$(git rev-parse --path-format=absolute --git-common-dir)/efficiency/backlog.md"
```

It is the same file from the main checkout and from any worktree, so an entry is visible the moment
it is written and filing one never dirties a checkout (a tracked backlog did both wrong: filed from
the main checkout it paused the integration queue; filed from a worktree it stayed invisible until
that branch merged). If it does not exist, create it with `# Backlog`, `## Open` and `## Closed`.

A project adopted before this may still track `.efficiency/backlog.md`. The `SessionStart` hook
moves its entries into `$B` by itself (and, in a lane, removes the tracked file in a commit that
lands through the queue); until that has happened it is read too, so nothing filed there is hidden.
If you are told to remove it, `git rm .efficiency/backlog.md` in your next commit. File new entries
in `$B`.
Not a git project: `.efficiency/backlog.md`.

## Filing something

One line, appended under `## Open` of that file:

```text
- [ ] 2026-10-10 · <what, in one line> · found while: <what you were doing>
```

Then say in one line that you filed it, and go back to the task.

**Write it so a stranger can act on it**, because that is what a fresh session is.
Name the file or the symbol. "Refactor the parser" is not an entry; "`parse_line`
in `hooks/lib/spend.py` silently drops a malformed row — decide whether that
should be loud" is.

The **found while** clause is not decoration. The reader has none of the context
that made the thing obvious to you, and that half-sentence is the cheapest way to
give it back.

## What belongs here, and what does not

| | |
|---|---|
| It **blocks** the current task | **Not** the backlog. It is part of the task; do it. |
| You **broke** something that worked | **Not** the backlog. You caused it; fix it. |
| Anything else you noticed | The backlog. |

The third row is the one that feels wrong to obey, and it is the one that matters:
a clear, real improvement spotted mid-task is exactly the thing that quietly
doubles a diff nobody agreed to.

## Handing something to another session or project

A finding that belongs to a session already running — another worktree, or another project on
this machine — can be handed over live (measured, § 34 of `docs/verified-platform-behaviour.md`):

1. `ListAgents` shows every session on the machine by name; find the one that works on the target.
2. Listed, even idle: `SendMessage` to it, first line a self-contained sentence. It is delivered
   and an idle session is woken by it.
3. Not listed, or the send is refused: file it in the **target project's** shared backlog
   (`<its repository>/.git/efficiency/backlog.md`), with `found while:` naming this project.
   The next session there is told at start.

Never both: a message that was delivered is not also filed.

## Reviewing

When the developer asks what is outstanding, read the file and give them the open
entries, oldest first — age is information, and something filed three months ago
and never picked up is either not worth doing or genuinely blocked.

Group them if there are many, by the file or area they touch. Do not editorialise
about which matter: the point of the backlog is that the decision belongs to the
person with a clear head, not to the session that happened to notice.

## Picking one up

When they choose one, that is a **new task** — treat it as one. Read the entry,
re-establish the context it names, and **check it still holds before working on
it**: the code moves and an entry does not. This is the one place that check is
made — a session is given the count of open entries, never their text, precisely
so that it is made against the code as it is when the work starts. If later work
has already done it or made it moot, close it with that reason instead, say so in
one line, and ask which to take next.

Close it by moving the line to `## Closed`, flipping `- [ ]` to `- [x]`, and
appending the date. Keep closed entries: they are the record of what was deferred
and then actually done, which is the only evidence that filing things here is not
the same as discarding them.

## Never start on an entry uninvited

Including at the start of a session, when you are told how many there are. Do not
open the file to see what they are either, unless the developer asks. Those items
were set aside on purpose. Picking one up because it is in front of you is exactly
the scope creep the deferral existed to prevent — the same mistake, one session
later.
