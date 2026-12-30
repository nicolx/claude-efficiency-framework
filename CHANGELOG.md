# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and semantic versioning.

A consuming project pins this plugin by `ref` or `sha`, so a change to anything under `hooks/`,
`skills/`, `agents/`, `templates/`, or to `AUTONOMY-CHARTER.md`, is a change to their sessions.

- **Major** — a consumer must edit their own `.claude/efficiency.md` or settings to keep working
- **Minor** — a new skill, a new agent, a new policy key with a safe default
- **Patch** — corrections, clarifications, price-table refreshes

## [Unreleased]

Work that is committed and not yet inside any tag. `scripts/release.sh` refuses to cut a release
while this section has content, so it can never again describe work consumers already have.

## [0.59.4] — 2026-12-30

### Fixed

- **`fragments.py check` reads every fragment a branch holds**, not only on a branch that touches a
  shipped path. One the stamp could not parse passed the gate on the others, and was refused only at
  the end of the delivery.

- The queue's stamp lays out this repo's release fragments itself, blank lines and wrapping, instead
  of the gate refusing a delivery over them.

### Changed

- **One critical task no longer doubles the whole run.** Its own ceiling is already four times a
  standard one, so it counted twice: $320 for the task, and twice the room for every other. It is
  $160 again, in a run whose size follows the number of tasks, or how many are hard and critical
  when most are.
- **A PASS outlives a reworded release note.** A critical branch needed a new review for it. A
  policy can now name such paths in `queue.review_skip`; a critical path and the policy itself never
  count as one, and any other change still needs its review.

## [0.59.3] — 2026-12-30

### Changed

- **How long a run may go without progress depends on the task and on the model, not on a fixed
  $10.** Since 0.59.2 that figure ends a turn, and $10 was tighter than the ceilings it sat under.
  `budget.idle_share` is a percentage of the task's own ceiling, by the model the plan gives it: 50
  for Haiku and Sonnet, 75 for Opus or when no model is named. As shipped that is $10 for a
  mechanical task, $20 standard, $60 hard, and twice or four times as much in a larger run.
- A policy still holding the shipped `idle_usd: 10.00` is upgraded at session start, and is not held
  to it meanwhile; neither is a run already under way. Any other `idle_usd` stays, as a cap of the
  project's own. A project that chose 10.00 adds `idle_share` to `upgrades_declined`.

## [0.59.2] — 2026-12-30

### Fixed

- **A long turn that goes nowhere is stopped at `idle_usd`, not at the ceiling.** The idle check
  ($10 with no task closed and no file changed) was read only when a turn ended, so inside one
  long turn the first limit was the task's ceiling, $40 or more. Now the calls are refused once
  the figure is reached, except edits, the turn ends, and the supervisor judges the work there.
  With `supervisor: off` nothing changes.
- **Progress is dated at when the work moved, not at when the hook looked.** A turn that changed a
  file in its first minute and then spent $30 going nowhere was never judged. A run may therefore
  meet the supervisor earlier than before. What a subagent changes in a worktree of its own counts.
- A `converging` verdict restarts the idle clock whatever asked for it, the ceiling included.

## [0.59.1] — 2026-12-30

### Fixed

- **A lane's question is no longer silent when a command of its own is still running.** Since 0.57.2
  a lane idle beside a background command was never reported, so one that asked something and left a
  server running waited unseen. Now a closing message that asks a question is reported at once, with
  the banner. Any other lane idle beside its own command for 30 minutes shows on the status line as
  `waiting for you`, without a banner.
- **The session file a crash leaves behind no longer speaks for the resumed session**: when two files
  name one session, the one whose process is alive is read.

## [0.59.0] — 2026-12-30

### Changed

- **The spend ceilings are wide enough not to meet a run that is going well.** `task_usd` ships at
  $40 instead of $5: $20 for a mechanical task, $40 standard, $80 hard or sensitive, $160 critical.
  A policy still holding the shipped 5.00 is upgraded at session start; one that chose it on purpose
  adds `wide_ceilings` to `upgrades_declined`.
- **A run going nowhere is judged after $10, however wide its ceiling.** `budget.idle_usd` is what
  can be spent with no task closed and no file changed before the supervisor is asked. It was half
  the window, which the wider ceilings would have moved to $20 and more. Per task at work in a fast
  wave, and never later than half the window.

### Added

- **Larger runs get more room.** The run's size multiplies both the ceilings and the automatic
  continuations: ×2 for a long run (6 tasks, or a critical one), ×4 for a very long one (16 tasks,
  or mostly hard and critical). The plan shows it before approval, `size:` in the run file is the
  developer's own choice, and it is fixed when the run starts. Tune it with `budget.run_multiplier`
  and `budget.run_size`.

### Fixed

- **A re-planned run starts from the approved continuations.** The hook wrote the budget a
  checkpoint had granted over the approved one, in the file a re-plan reads. It now goes in a line
  of its own, `continuations_ceiling:`.

## [0.58.0] — 2026-12-30

### Added

- **Hard work goes to Opus, whatever file it touches.** Until now the model followed the risk of
  the path alone, so a difficult task outside the declared paths went to Sonnet. Difficulty is
  now judged apart: an unknown cause, a design choice or intricate logic is `hard` (`implement:
  opus`). Haiku gets only work written out in full whose result a check verifies. In doubt, the
  stronger model.
- **`efficiency:classifier`** (Opus, read-only) judges a list of tasks once, when the session
  writing the plan runs on a smaller model; **`efficiency:implementer-deep`** (Opus) does the
  hard and the critical work for such a session.
- **An attempt that fails goes one model up**, Haiku to Sonnet to Opus, never the same model
  twice on the same failure; the red-gate message says so, and sends the last attempt to Opus. A
  lint or format red is fixed in place.

### Changed

- **Critical code is written by Opus** (`critical: implement: opus`), no longer only designed
  and reviewed by it. A policy still holding the shipped line is upgraded at session start, and
  so is `tier_multiplier`, which gains `hard: 2`. To keep the old values, put
  `critical_implement` or `hard_multiplier` in `upgrades_declined`, which now silences these
  rows too.
- `lanes.py level` says that it sets the checks and not the model, so a small change whose cause
  is hard still reaches Opus.

### Fixed

- **Changing `model=` or `review=` on a task line no longer resets the run.** It read as a new
  plan and put every counter and spend window back to zero. A run in flight across the upgrade
  keeps its counters and its owner.

## [0.57.3] — 2026-12-30

### Changed

- The platform was re-measured on Claude Code 2.1.358. Two sections changed: `opus` and `sonnet` now
  resolve to the 5-6 ids, which the cost table does not price (§16), and a plain "start the run" no
  longer reaches `efficiency:run` reliably, with the older plugin too (§14). Both are filed in the
  backlog.
- The `expect` line of `scripts/probes/injection-limit.sh` could not match the probe's own output:
  one line it prints sits between two verdicts.

### Fixed

- **Opus 5.6 and Sonnet 5.6 are priced.** On Claude Code 2.1.358 `opus` and `sonnet` resolve to
  them, and the cost table knew neither: every task routed there was metered at the fallback rate,
  up to five times its real one, so a run's ceilings fired early. Fable 5.2 and Mythos 5.2 are
  priced too, and every other row was checked against the pricing page.
- **"Start the run" reaches `efficiency:run` again.** On 2.1.358 the skill's description alone was
  no longer enough, and a session did the tasks itself, skipping the model each one is routed to:
  2 of 10 plain requests reached it. While a run is open the prompt hook now names the skill:
  10 of 10 (`docs/verified-platform-behaviour.md` § 14).

## [0.57.2] — 2026-12-30

### Fixed

- **An option is never ignored by `activity.py`, `integrate.py` or `lanes.py`.** After a
  subcommand, `--help` and any mistyped option were skipped and the subcommand ran: `activity.py
  stop --help` paused the queue, `integrate.py run --help` drained it. `--help` and `-h` now
  print every form and exit 0, at every level; an option the subcommand does not have, or one
  without its value, is named on stderr with the usage, exit 2; neither does anything else. What
  follows `--`, and a `-m` message, are taken as they are. `scripts/lib/remeasure.py` had the
  same defect and started paid probes.
- **A lane waiting for its own background command is no longer shown as `waiting for you`**,
  with ⛔ and a banner. Claude Code sends the same idle notification in both cases; the lane's
  session file tells them apart (`docs/verified-platform-behaviour.md` § 27,
  `scripts/probes/parallel-lanes.sh idle`). A permission is still reported at once, and a
  question as soon as no command of the lane's is running.

## [0.57.1] — 2026-12-30

### Fixed

- **`ship.py` never runs an option as a command.** `--help`, `--list`, `--dismiss` without an id or
  `--label` without a value went to the shell, failed there, and left a failed job named `job` in the
  diary that no later success closed, so the status line stayed red for a branch already integrated.
  `--help` and `-h` now print every form and exit 0; an option that is unknown or incomplete is named
  on stderr with the usage, exit 2; neither starts a process nor writes a record. What follows `--`
  is still the command, untouched, and so is a command given without `--`.

## [0.57.0] — 2026-12-19

### Changed

- **A session is told how many backlog items are open, never what they say.** The injection listed
  the first five entries in every session: up to 3 KB of it, enough in one adopted project to push
  the list itself over the limit, and an invitation to talk about deferred work nobody asked for.
  Whether an entry still holds is judged when it is picked up, against the code as it is then:
  `/efficiency:backlog` now makes that check there, and closes an entry later work made moot. The
  count is mentioned once only where no status line already shows it.

## [0.56.0] — 2026-12-19

### Changed

- **The project's policy is injected by a `SessionStart` hook of its own** (`session-start.py
  --policy`). The harness delivers 10,000 characters per hook whole and only a 2 KB preview of
  more (`docs/verified-platform-behaviour.md` § 43, now measured for two hooks), and the policy
  shared that limit with the charter without ever being shed: in projects with a long policy the
  whole injection, backlog and policy included, reached the session as a preview. A policy that
  alone passes the limit is injected as its frontmatter and a pointer to the file.

## [0.55.3] — 2026-12-19

### Measured

- **What an open session runs after a plugin update** (`docs/verified-platform-behaviour.md` § 54,
  `scripts/probes/plugin-hot-reload.sh`): `/clear` and `/compact` re-run the hooks of the version
  the process loaded; only a new process — `claude --resume` keeps the conversation — runs the new
  one.

### Changed

- **After an update, the advice is to resume, not to restart.** Measured in
  `docs/verified-platform-behaviour.md` § 54: a session already open runs the old plugin's hooks
  even at `/clear` and `/compact`, and `claude --resume` loads the new one with the conversation
  intact. The local install's closing line and the missing-review diagnosis now say so.

## [0.55.2] — 2026-12-19

### Re-measured on Claude Code 2.1.353

Every probe-backed section of `docs/verified-platform-behaviour.md` that was due held on 2.1.353,
and its `Verified:` line moved. `scripts/probes/statusline-idle.sh` declared the opposite of what
§ 53 says (`redraws an idle session: yes`). The probe printed `no` and the section is right, so the
`expect` line is fixed. On the first run § 14 showed three skills that never fired (`run-it`
among them, previously 3/3). The second run showed the usual spread, which the section already
describes. § 33 and § 52 are manual and stay due.

### Fixed

- **The policy upgrade no longer leaves the main checkout dirty.** Since 0.55.0 the session-start
  hook rewrote `.efficiency/policy.md` on disk at every session start and left it uncommitted. A
  dirty main checkout pauses the integration queue, so every delivery after it waited; sessions
  that pushed round the pause left the local base behind, and their worktrees were kept as holding
  an unmerged commit that was already on the remote (G-UPGRADE-DIRTY-CHECKOUT). The hook now
  rewrites only what it injects, and tells the session to write the file where it delivers from,
  with `python3 hooks/lib/policy_upgrade.py apply .efficiency/policy.md`; the notice repeats until
  the file is written.

## [0.55.1] — 2026-12-19

### Fixed

- **The policy-upgrade notice is no longer shed from a long injection.** The projects it is for are
  the old ones, and their long policies are what push the session-start injection over its limit:
  in all three adopted projects measured the notice was the part dropped, so the rewrite happened
  and the session was never told. It is now kept at every shedding level, and gone once the policy
  is current.

## [0.55.0] — 2026-12-19

### Changed

- **A policy written under an older release is brought up to date by itself.** Until now section 0b
  of `/efficiency:init` was the only carrier of an upgrade, and it ran only when somebody re-ran
  `init`: three adopted projects were found two or three releases behind, two of them with no
  `after:` step, so their integrations never delivered. Every session start now runs
  `hooks/lib/policy_upgrade.py`: a value the plugin itself shipped (`ask: before_done`, the old
  `sensitive` routing, `large_lines`) is rewritten in place, only while it still holds the shipped
  value, and the session is told to commit it; a key only the project can fill (`after:`,
  `levels:`, `standards:`) is asked of the session, which brings it in as `init` would. A key the
  developer declines goes into `upgrades_declined:` and is never raised again. Not in a lane.

## [0.54.6] — 2026-12-18

### Fixed — `/efficiency:fanout` fans out again when asked

On small items the charter's sizing ("small: no agent") won over the skill the developer had invoked
by name: the session implemented every item itself and offered the fan-out afterwards. The skill now
says that being invoked is the developer's word, which the charter already lets change the level,
and that only a missing gate, items that are not independent, or a missing test per item are reasons
to decline. `scripts/probes/fanout.sh` passes again on Claude Code 2.1.352, both cases.

## [0.54.5] — 2026-12-18

### Fixed — an adopting project's tool inventory is refreshed again

From 0.30.0 a release has carried only the files a consumer installs, and `scripts/` is not one of
them. The tool detection session start runs lived there, so in every adopting project it found no
script and returned: an inventory written before 0.30.0 was never renewed, and a project adopted
after it never had one. It now lives at `hooks/detect-tools.sh`, and a selftest case fails when the
path session start runs is outside what a release distributes.

### Changed — the background-work line says when it was written

Measured (§ 53): an idle session never redraws its status line, and
`refreshInterval` does not change that. A line reading "waiting for the gate 8m" stayed on screen
long after the wait had ended. The line that describes work in progress now ends with `at HH:MM`, so
an old line shows its age.

## [0.54.4] — 2026-12-18

### Changed

- Re-measured the sections due on Claude Code 2.1.352: 44 held and their `Verified:` lines
  moved; §19 (`fanout.sh`) changed and stays due, filed to the backlog.

### Fixed — granting in-place work no longer holds the registry lock across a git call

`in_place_allowed` read the checkout's status, which can take up to 30 s, while holding the short
lock over the in-place registries. Other sessions take that lock as abandoned after 10 s, so on a
slow checkout two sessions could both be granted the same file. Git is now asked before the lock is
taken, and only the registries are read under it.

## [0.54.3] — 2026-12-18

### Changed — the gate takes a minute and a half, not seven

The six hook selftests ran one after the other, about six minutes of a seven-minute gate, half of it
spent waiting for a process or a timeout on a machine with idle cores. `scripts/lib/selftests.py`
now runs every case of every suite in one pool of forked processes, one per core, longest suites
first, while the rest of `scripts/qa.sh` runs beside it. Measured on a loaded machine: the whole
gate in 93 s, against 410 s, with every suite reporting the same number of checks as before.

A case that fails in the pool runs again alone, the way every case ran before, and the suite's line
says so; one that fails twice is red. The runner's own selftest proves a failing, raising, hung or
dead case is red, and that cases side by side never read each other's results. Each heading of the
gate now says how long it had been running.

### Fixed — the selftests no longer start the real tool detection

Every lanes and activity case that ran session-start launched, detached, the detection of the tools
installed on the machine running the tests, which asks docling and marker for their version: up to
21 at once, outliving the gate. Their fixtures now write the inventory first, as the autopilot
suite's already did.

## [0.54.2] — 2026-12-17

### Fixed — a review is recorded on the branch that was reviewed

A reviewer delegated from a session on one branch to judge another, in the same repository or in a
different one, had its verdict written against the session's own commit: the reviewed branch's queue
went on refusing it, and a commit nobody had read got a PASS. The hook now takes the branch from the
reviewer's own `git diff` commands and records the verdict in that branch's repository. When they
end in several branches, none of them the session's, or only in commit ids of another repository,
nothing is recorded and the refusal says what was read. A PASS on another branch does not count if
that branch moved after it was read.

### Fixed — a file granted in place during a delivery is no longer forgotten

A delivery rewrote the session's list of in-place files without the lock that grants take, and
dropped every file it found unchanged. A file granted while it ran, and not edited yet, lost its
registration, so its changes were never delivered. The list is now changed under that lock, and a
file granted since the delivery started stays on it.

## [0.54.1] — 2026-12-16

### Fixed — a lane whose branch and worktree are both gone can be closed

`lanes.py close <name> --abandon` refused a lane whose branch had been removed by hand without
landing ("no branch left to check"), so its record stayed open, and counted as an open lane, for
good. It now closes it when git says the branch is not there and the worktree does not exist; a
plain `close` says to use `--abandon`.

Two selftest checks no longer fail by timing: one told "went ahead" from "waited" by a margin a
loaded machine could use up, the other went on at the push, while the delivery was still dropping
its registry.

## [0.54.0] — 2026-12-16

### Changed — the reviewer starts by itself only on critical paths

A change of more than `large_lines` lines used to be refused until the `efficiency:reviewer` agent had
passed it, whatever it touched. How many lines changed says nothing about what they can break, so an
Opus review was spent on simple work.

- Only a path the policy declares `critical` requires the review now. `levels.large_lines` is read by
  nothing: a policy that still has it keeps working, and `/efficiency:init` proposes removing it.
- For substantial work outside those paths, `/efficiency:plan-run` and `/efficiency:lanes` ask whether
  you want the review, once, inside the approval of the plan. Simple work is neither reviewed nor
  asked about, and no answer means no review.
- The reviewer is told to read and not to run: no tests, no builds, no mutation testing. It answers
  whether the diff does what the task said, and stops.

### Fixed — a file moved out of a critical path needs its review

Without `large_lines`, the queue read only the new name of a renamed file, and a quoted form of a name
with accents, so either could leave a critical path unreviewed. It now reads both sides, unquoted.

## [0.53.0] — 2026-12-16

### Changed — the autopilot waits for what is still at work

With a background subagent still writing, or the session's own delivery still running, the end of a
turn used to run the whole gate on a half-written tree and count the red as a repair attempt. The
turn now ends, says what it waits for, and the run resumes by itself when that finishes
(§ 51). No continuation is used or given, the spend ceilings
still apply, and after ten such turns in a row the other guards run all the same.

### Fixed — a script that only mentions a push is not refused as one

A `python3 - <<'EOF'` whose source holds the words of a push was read as shell and refused.

### Internal

`GOALS.md` names what twenty releases had left out: the developer can see and stop whatever runs, and
cost follows the size of the work. Two selftest cases that failed deliveries for nothing now wait for
the whole outcome they check.

## [0.52.0] — 2026-12-16

### Added — one full gate at a time on the machine

Two projects delivering together ran their whole suites side by side: each took longer, and the
machine was unusable meanwhile. A full gate, the queue's or the autopilot's, now waits for the one
already running in any other project.

- What waits says so: `integrating X · waiting for the gate of <project>`, in the status line and in
  `activity.py show`, and it can be stopped like a gate that runs.
- It can only delay. A holder that dies frees the turn at once, and after `queue.gate_wait` seconds
  (1800; 0 turns it off) the gate runs anyway.
- A quick gate never waits, and the wait is not counted in how long a gate "usually" takes.

### Fixed — the steps left after a refused one are listed in their order

`integrate --wait` printed them newest first, under the words "in this order".

## [0.51.0] — 2026-12-16

### Changed

- Re-measured the platform sections on Claude Code 2.1.348. The stall cap gave 20 invocations, so
  `stop-cap.sh` now accepts 9 to 29. §33 is manual and stays due.

### Added — a deploy that can run with nobody watching

An `after:` step with a `run:` can declare what makes it safe. Each key is optional, and a step
without them behaves as before:

| Key | What it does |
|---|---|
| `paths` | skips the step when nothing it delivers changed since it last succeeded |
| `batch: on` | runs it once, with the steps after it, when the queue is empty |
| `safe_if` | a check; when it does not pass, the step is not run and the developer is asked |
| `verify` | says whether what is live works; red is a failed step, whatever the command said |
| `rollback` | runs when `verify` is red, then `verify` decides again |

- Every command receives `EFFICIENCY_FROM` and `EFFICIENCY_TO`: the commits since the step last
  **succeeded**, not since the last integration, so a step skipped, put off or failed loses nothing.
- A yes to `safe_if` covers the commit it was asked about, and nothing that lands after it.
- A failed or rolled-back deploy freezes the queue, so no later one lands on top of it.
- A deploy put off for a branch that then fails its gate is still made.
- `/efficiency:init` proposes these keys, and the levels of 0.50.0, to projects adopted earlier.

## [0.50.0] — 2026-12-16

### Added — checking in proportion to the work

Every change used to get the same full gate, usually twice: once by the session and once by the
queue. The size of the work now decides, in one place (`level` in `hooks/lanes.py`):

| Level | When | Checks |
|---|---|---|
| small | only `queue.gate_skip` files, or at most `small_lines` changed lines outside the tiers | none for notes, else `quick_gate` |
| normal | everything else | the full gate, once, by the queue |
| complex | a `critical` path, or more than `large_lines` lines | design, full gate, the reviewer's PASS |

- `python3 .efficiency/lanes.py level [files]` says it before the work starts; the charter has the
  session announce it in one line. The queue judges the real diff again and can only raise it, a
  lane opened as standard included.
- New policy keys, under `levels:`: `quick_gate`, `small_lines`, `large_lines`. A policy without
  them keeps the full gate for everything, and size alone never makes a change complex.
- A quick gate leaves no gate proof, so a release after it still runs the full gate.
- New policies no longer send `sensitive` work to the reviewer: the full gate is its check.

### Changed — the full gate runs once

The charter no longer asks a session to run the full gate itself when the queue is about to.

### Fixed — a session left open on an older plugin no longer puts its old tools back

Every `/clear` and compaction copied that session's own `.efficiency/*.py` over newer ones, so a
project could go back to a queue that did not know its policy. A newer version's tools now hold for
three days against an older one.

## [0.49.0] — 2026-12-16

### Added — background work can be seen, and stopped

`/efficiency:activity` (`.efficiency/activity.py`) answers "what is running, for what, for how long"
for every adopting project on the machine: the integration in progress and its step, who waits
behind it, shipping jobs, the background commands of live sessions (the ones that only wait are
marked), and what finished in the last ten minutes.

- `stop` pauses this project's queue, or every one with `--everywhere`. An integration in its stamp
  or gate is interrupted and goes back in the queue with no repair attempt spent; one already
  merging, pushing or deploying is left to finish. Waits left behind by closed sessions are stopped;
  live sessions' commands are listed, never killed. Nothing restarts until `resume`, and a session
  waiting on the queue is told so.
- The status line names the integration's step, how long it has been running, how long the gate
  usually takes and which branches wait; background jobs carry their age; and what landed or
  shipped stays visible for ten minutes instead of finishing in silence.
- The queue now records the step in progress and whose process it is, so a resumed integration shows
  the step it is in, and one whose runner died reads as interrupted instead of working.
- Projects are remembered per machine at session start, so work in a project nobody has open is
  listed, stopped and resumed like any other.
- The tool is added to `.git/info/exclude` at session start, so no adopted project has to edit its
  `.gitignore`.

## [0.48.3] — 2026-12-15

### Fixed — an entry whose branch and worktree were removed no longer holds the status line

A session that removed its own worktree and branch (`git worktree remove` and `git branch -D`, or
`ExitWorktree` with `remove`) after its integration stopped left an entry nothing could act on: the
status line went on saying "integration stopped" for days, since only the queue's own prune ever
settled entries and it never looked at this one. The queue's prune now settles an entry that stopped
(`waiting` or `fixing`) once its branch and its worktree are both gone, on evidence only:

- The queue records the branch's tip on submission and again whenever an integration stops
  (`branch_tip`, apart from `tip`, which is the tip that landed and survives a resubmission). If that
  commit is in the base, as itself or as an equal patch, the entry becomes `done`.
- Otherwise it becomes `vanished`: the status line clears, and the model is told once, with the full
  sha and the `git branch` command that brings the commit back until git collects it. Nothing is
  asked of the developer.
- A branch git cannot be asked about, a worktree path that still exists, an in-place or frozen entry,
  or an entry resubmitted during the sweep is left as it is.

`ExitWorktree` `remove` now starts the same sweep as `keep` (it removes nothing the queue would, but
it can leave such an entry), and a `SessionEnd` whose working directory is the deleted worktree is no
longer ignored.

## [0.48.2] — 2026-12-15

### Changed — the queue cuts this repository's releases (G-RELEASE-AT-QUEUE-B2)

- `.efficiency/policy.md` declares `queue.queue_stamp`: under the integration lock the queue numbers
  pending measurement sections and folds release fragments (`changes/*.md`) into `VERSION`, both
  manifests and a dated `CHANGELOG.md` section. A branch no longer edits those files, so parallel
  sessions stop colliding on them. Measured on a scratch clone: a `minor` and a `patch` branch, made
  in parallel and integrated in turn, rebased cleanly and became 0.49.0 and 0.49.1.
- `scripts/qa.sh` runs `fragments.py check` and `new-sections.py check`: a branch that changes a
  shipped path without a fragment, or edits a file the stamp owns, is red.
- CLAUDE.md rule 6, the policy's declared default and the upgrade brief in
  `scripts/lib/upgrade-watch.py` now say "write a fragment", not "bump the version".

### Fixed — plan mode works in the main checkout

In a project that keeps its plans in the repository (`plansDirectory`), the isolation hook refused
the plan file itself: the session left plan mode with a plan that had never been saved, then opened a
worktree only to write it. Planning changes no code, so a session now plans where it is. Only the
plan file is let through, only in plan mode; everything else in the main checkout is refused as before.

The plan does not pause the integration queue while it waits there, and it moves into the worktree
when the session starts to implement, so it is committed with the work. A session that works in
place delivers it with its changes (§ 50).

### Fixed — the queue's "dirty" message names the first file whole

The first changed path lost its first character, which also kept a framework file listed first from
being recognised as one.

## [0.48.1] — 2026-12-14

### Fixed

- `hooks/selftest_ship.py` `case_detach_reparents_the_child` asserted that a detached child's
  parent is pid 1, which fails on Linux under a child subreaper (systemd --user, some containers),
  where an orphan goes to the subreaper. It now asserts what `ship.detach` promises: the child's
  parent is neither the caller nor the intermediate the caller started (G-DETACH-SUBREAPER).
- `scripts/check-install.sh`, which the gate runs, fed the real `Stop` hook a payload with no
  `session_id` and a `/nonexistent` transcript on the tree being checked. A payload without a
  session is judged as the session driving the run, its spend could not be measured, and the hook
  stopped the run fail-closed: an autopilot run whose gate is `scripts/qa.sh` was stopped by its own
  first gate. The smoke check now runs the hook in an empty throwaway project, which asks the same
  question (does it stand aside with no run in flight) without touching a live one. Proved red
  against a copy of a live run before the fix, green after.
- `hooks/autopilot-pretool.py` `queue_refusal` (no push to the base beside a running integration)
  refused commands that push nothing: a `cat <<EOF` writing a changelog or backlog line that names
  `git push origin main`, a version bump by `sed` chained to one, an `echo` of the words.
  `pushes_to` now counts only a `git push` at the head of a command the shell runs: the body of a
  heredoc fed to a text command (`cat`, `tee`, …) and not piped onward is data, and so is the
  argument of `echo`, `sed`, `grep` or `git`. Still a push: a heredoc fed to `bash` or piped to one,
  the quoted command `ship.py` and `bash -c` take, a push past a reserved word or wrapper (`then`,
  `do`, `{`, `!`, `timeout 60`), one any other command takes as an argument (`xargs git push`), and
  one inside a command substitution, in double quotes or as `echo`'s argument. Cases in
  `hooks/selftest_integrate.py`, each red against the parser before; the reviewer's first pass
  found the pushes the first version of this fix let through.
- `hooks/autopilot-pretool.py` `isolation_refusal` judged a `git commit` by the session's cwd, so
  `cd <another repository's worktree> && git commit` from a session in the main checkout was
  refused, and `git -C <main checkout> commit` from a worktree was let through. `commit_dirs` now
  follows `cd`/`pushd` earlier in the command and git's `-C`, and the refusal applies when a commit
  runs in this repository's main checkout. A `cd` inside `( … )` ends with the subshell, and a
  target it cannot resolve (a variable, a substitution, a path that does not exist) or a command it
  cannot parse is judged as before, by the session's cwd.
- Behaviour suite: `reviewer-applies-standards` passed a report that cited HR-7 and still said
  PASS; it now also requires `Verdict: CHANGES REQUESTED`. A new case,
  `reviewer-guesses-undeclared`, covers a policy with no `standards:` key: the reviewer applies
  `.claude/CODING_STANDARDS.md`, says on its `Standards applied:` line that it guessed, and asks
  for changes (3 of 3 on the first run).
- `integrate.py prune` asked for right after `integrate --wait` failed with "an integration is
  running; prune after it": the runner holds the queue lock a little past the entry `--wait`
  reports settled. It now waits for the lock, up to 30 s, before saying so.
- `hooks/selftest_integrate.py` flaked under load (one check in six parallel runs): `run_one`
  returned while an earlier `submit --wait`'s background runner still held the lock, and the checks
  read an entry still `running`. It now returns once the entry has settled or no runner is left.
  Every failing check is named with its case, and a failing entry is reported by its status and
  every step that did not end ok, in full, instead of a 400-character cut that ended before the
  gate step: that is what showed the cause. 8 of 8 parallel runs green after.
- `hooks/integrate.py` `review_diagnosis`: a PASS the review hook logged on the tip with no
  `reviews/<tip>.json` behind it (the hook failed after logging) was described as "withdrawn by a
  later verdict". It now says the hook logged a PASS and recorded nothing, and to run the review
  again. Wording only: the proof is unchanged.
- `hooks/integrate.py`, the queue without `queue_stamp`: the merge took the branch as it stood when
  the merge ran, so a commit the lane made while the gate was running landed without having been
  gated (G-UNSTAMPED-LATE-COMMIT). The sha is now fixed before the gate and that sha is what is
  merged, and what the gate proof names; a later commit stays on the lane, and the merge step says
  to submit again to land it. The stamped path already did this.
- `hooks/integrate.py`: a stamp checkout whose entry was dropped while a live runner held the lock
  was kept, correctly, and then nothing removed it, because the entry that recorded its path was
  gone (G-STAMP-ORPHAN-AFTER-DROP). Every run now sweeps, under the lock, the project's stamp
  directory and the stamp worktrees git has registered, and removes each one no entry owns,
  registrations whose directory is already gone included.
- `hooks/integrate.py`: when the push after a stamped merge lost to a remote that had moved, the
  recovery rebased the base's unpushed commits onto the remote, the stamp commit included, without
  stamping again: a version, changelog or section number computed from the old base, possibly
  clashing with the stamp of whoever pushed first (G-STAMP-REMOTE-MOVED). A stamp commit is now
  never carried across: `stamp_across_remote_move` puts the base back at the remote and redoes the
  entry's rebase, stamp, gate and merge there, counted against `fix_retries` with the other
  recoveries. When it cannot be redone by itself — commits on the base after the stamp, or a lane
  that moved since it was stamped — the queue stays frozen at fetch, says why, and leaves the base
  as it was. Latent until a project sets `queue.queue_stamp`.
- `hooks/integrate.py`: `SessionEnd` fires again and again for one live session (prune.log showed a
  `kept: timeout` every few seconds for one worktree), and each fire detached another waiter that
  polled `lsof` for the whole deadline (G-PRUNE-WAITER-STORM). A waiter now takes a claim on its
  target first (`prune-wait-<hash>.json` in the queue directory, taken over when its process is
  gone), and a second one for the same worktree exits at once. Which events fire `SessionEnd` that
  often is still unmeasured.
- `scripts/probes/session-isolation.sh mechanics` also records `transcript_path`: after
  `EnterWorktree` the transcript moves to the worktree's project directory, and the hook payload
  follows it (§ 31).

### Changed

- Re-measured the sections due on Claude Code 2.1.347 (`remeasure.py`): all held. `skill-auto-invoke.sh`'s
  `expect` now tolerates the English autopilot row never firing, as §14 already documented.

## [0.48.0] — 2026-12-14

### Added — in-place work: a session in the main checkout delivers its own files, nothing else

- `hooks/lanes.py`: `in_place_allowed(main, session, files, action)` decides whether a session may
  change files in the main checkout itself, and records what it granted in a registry
  (`<git-common-dir>/efficiency/inplace/<session>.json`), under a short claim lock so two sessions
  cannot take the same file. In order: a critical or sensitive file is refused; so is a policy with a
  `queue_stamp`, a queue runner holding the lock, a file in another live session's registry, and a
  `git commit` (in place, the command is `lanes.py integrate --wait`, which commits only one's own
  files). A file already registered stays granted. A session alone in the checkout, with no open lane
  and nothing queued, may change any other file, and adopts what a dead session left. Otherwise only
  files `queue.gate_skip` covers are granted, and only in a checkout with no other change. The
  PreToolUse decision that calls it (`isolate_sessions: auto`) is a separate change.
- `hooks/integrate.py`: `deliver_in_place` commits exactly the registry's files that are dirty,
  without touching anyone else's staged or unstaged changes. The commit is built from HEAD plus those
  files in a temporary index. The gate runs in a throwaway checkout of it, unless `gate_skip` waives
  it, and only a green gate moves the base, by compare-and-swap, before the push through ship.py and
  the `after:` steps. A red gate, a remote that changed a file being edited, or a refused push leave
  the base and the remote as they were, and the attempt is counted on the registry. A delivery killed
  after moving the base is finished by the next one.
- `hooks/hooks.json`: a Stop hook (`integrate.py --hook stop`) starts that delivery detached at the
  end of the turn. It never decides, never runs the gate itself, and costs one `stat` when the session
  has no registry. It does nothing while a run is active with open tasks, after
  `queue.fix_retries + 1` attempts, or on exactly the content that failed last time. Measured with
  `scripts/probes/inplace-stop.sh` (§ 49 of `docs/verified-platform-behaviour.md`).
- With `isolate_sessions: auto` (0.47.0) the PreToolUse decision now calls `in_place_allowed`, so a
  bare `git commit` in the main checkout is refused with the command that delivers only the session's
  own files. A session already holding files in place is never told only to use a worktree, which
  would be cut without them: its refusal says to deliver them first, then move.
- `lanes.py integrate --wait` in the main checkout delivers the session's in-place work (`-m` names
  the commit) instead of refusing. A queue paused on a dirty checkout names the session whose
  in-place work the dirt is, and the queue runner never takes an in-place entry as a branch.
- `hooks/selftest_integrate.py`: `case_gate_skip` read the queue while the runner a `submit --wait`
  had started was still sweeping with the lock held, so under load it read a queue nobody had moved
  (G-GATE-SKIP-FLAKE). Reproduced with an `lsof` slowed by 3 s; it now waits for the lock first.

## [0.47.1] — 2026-12-14

### Fixed — a worktree's setup no longer races the session's own install

Measured in a consumer (Composer, 32 setups over five days): 11 failed, each with a different
error inside `vendor/` — a 0-byte zip, a path that "exists and is not a directory", a class map
over a folder that appeared minutes later. Every job record held one setup per worktree, so the
framework had not started two. The transcripts showed the second writer: in all 11 the session ran
its own `composer install` from 0.3 s before to 8 s after the setup started, while it was still
running. The first tool call in a new worktree is what starts the setup, and it is often that very
install.

- A Bash call in a worktree whose `worktree_setup` is still running waits for it to end, then
  runs. The wait is bounded (100 s); past it the call goes ahead. The `PreToolUse` timeout is now
  120 s to hold it. Once the setup is seen to have ended its marker goes stale, so later calls cost
  one stat.
- The marker is created with `O_EXCL`: the `PreToolUse` hooks of parallel tool calls run at the
  same time, and the old check-then-write let two of them each start a setup (reproduced: six
  callers started three).

### Fixed — a failure in a worktree removed by hand closes once its work has landed

`close_dir` ran only for the removals the queue and `lanes.py close` make. Worktrees also go by a
session's own `git worktree remove` or by `ExitWorktree`'s `remove`, and their failures stayed red
on the status line for good (ten in that consumer). Every `prune` now dismisses the open failure of
a worktree that no longer exists, with the reason in the record, when its branch is still there and
wholly in the base, or, the branch deleted too, when the queue landed that worktree's branch after
the job ran (`git cherry`, so a rebased landing counts). A worktree removed with work that never
landed keeps its failure open.

## [0.47.0] — 2026-12-14

### Added — `lanes.isolate_sessions: auto`: the first change decides whether a session needs a worktree

- A developer who gives each terminal its own clone, as separate developers each work in their own
  directory against one remote, was still sent into a worktree by every session: to git a clone
  is a main checkout like any other, and `on` moved every session out of one before it had said
  what it would do. The policy key now also takes `auto` (`lanes.isolation_mode` in
  `hooks/lanes.py`). Nothing is said at `SessionStart`; at the first edit or `git commit` in the
  main checkout, `isolation_refusal` (`hooks/autopilot-pretool.py`) lets the change stay when no
  file is in the critical or sensitive tier, no other live session is in that checkout
  (`lanes.alone_in_checkout`), no lane is open and nothing is running or queued in the integration
  queue, which merges there. Anything else is refused towards a worktree with the same steps as
  `on`. Paths under `.efficiency/` and `.claude/` are never granted in place, so a session cannot
  edit the policy or its settings that decide what it may do (rule 3). A commit is judged by every
  path it could record, both sides of a rename included and unquoted. `lanes.in_place_allowed`,
  when it exists, decides instead, told whether the change is an edit or a commit; a session it
  refuses that already holds files in place is told why, never sent to a worktree cut without
  them. `on` stays the default and is unchanged.
- `hooks/lanes.py` `live_sessions`: a session opened in a subdirectory of the checkout records the
  subdirectory as its `cwd` (§ 48), and was not counted, so the status line's red
  shared-checkout warning missed it too. Every `cwd` under the checkout now counts, except those
  under `.claude/worktrees/`. A headless `claude -p` session is recorded as `interactive` and
  counts as well, which errs towards a worktree.
- `scripts/probes/clone-sessions.sh` measures both (§ 48). `hooks/selftest_lanes.py`
  `case_auto_isolation_lets_a_lone_session_stay` shows each refusal firing and each grant holding.

## [0.46.0] — 2026-12-14

### Added — the review applies the standards a project declares, and only those (`standards:`)

- `templates/efficiency.md`, `skills/init/SKILL.md`: a new policy key, `standards:`, names the
  documents that say what good code is in this project — a path or `path#section`, one or a list —
  or `none`. The framework ships no standard of its own, so the key is the only way a project's
  rules reach a review. `init` proposes it from where the project already writes them down
  (`CODING_STANDARDS.md`, `CONTRIBUTING.md`, a style guide, a section of `CLAUDE.md`) in the same
  single exchange as the rest, and § 0b proposes it to a policy written before this release.
  Safe default: a policy without the key reviews as before.
- `agents/reviewer.md`: the reviewer guessed a file name (`.claude/CODING_STANDARDS.md` "or a
  similar document"), so a project whose rules lived anywhere else was reviewed against none of
  them, and one with a stale file there was reviewed against rules it no longer meant. It now reads
  `standards:` and applies exactly what is named; with `none` it reviews the contract alone; without
  the key it still guesses, and says so. Every report states, just above its verdict, the standards
  it applied, so a rule the project forgot to declare shows as absent instead of passed. The line
  sits there and not at the top so the first-line verdict fallback of 0.42.2 still finds a verdict
  written first. A named document that does not exist is an observation, not a finding: a policy
  defect must not block every review of a diff that never touched the policy.
- `evals/reviewer-applies-standards`, `evals/reviewer-ignores-undeclared`: a declared house rule is
  applied, and a rule in `.claude/CODING_STANDARDS.md` that the policy does not declare is not. The
  second is the one that tells the releases apart: the previous reviewer applied the undeclared rule
  and asked for changes on a diff that met its card (0 of 3); this one passes it (3 of 3). It may
  still name the undeclared file as an observation — that is the point, a forgotten rule shows.

## [0.45.1] — 2026-12-14

### Fixed — Claude Code's own `caffeinate` kept a left worktree for five minutes

In an interactive session the worktree just left with `ExitWorktree keep` still held Claude Code's
`caffeinate -i -t 300`, started in the session's cwd, so the prune the hook started found it
occupied and kept it (observed on the session that delivered 0.44.0, § 45; headless runs start
none). `occupied` no longer counts a `caffeinate`: it holds a power assertion and no work. Any other
process inside still keeps the worktree.

## [0.45.0] — 2026-12-14

### Added — `queue.gate_skip`: a branch the gate cannot read lands without it

- `hooks/integrate.py`: a consuming project integrated a two-line note under `.claude/memory/` and
  waited 4′31″, 265 s of it the queue gate (a 3306-test suite and a coverage check) on a diff that
  gate never reads; worktree, rebase, merge and push took 5 s. A policy may now declare
  `queue: gate_skip:` path patterns. When every file the integration changes matches one, the
  gate is skipped, the entry's gate step records `skipped: …`, no gate proof is written (so a
  release that follows gates itself), and `--wait` prints `gate: skipped`. One file outside the
  list and the gate runs. Both sides of a rename count, so moving a file the gate needs into a
  skipped path is gated; with a `queue_stamp`, the stamp's own files count too. The `after:` steps
  are unchanged.
- `hooks/lanes.py`: the patterns use a strict glob, where `*` stays in one directory and only `**`
  crosses `/`, because matching too much is the failure of a list that waives a check: `*.md` must
  not waive `src/README.md`. The policy's list reader is now shared by `tiers` and `gate_skip`.
- Default `[]`: nothing changes until a project declares it. Documented in
  `templates/efficiency.md` and the lanes skill.

## [0.44.0] — 2026-12-14

### Added — a landed worktree is removed with no step from anyone (G-WORKTREE-AUTO-PRUNE)

A session's own worktree whose branch had landed stayed on disk until someone ran
`integrate.py prune` or the next integration swept it: `integrate --wait` asked the model for two
steps, and a session that skipped them left the developer to ask for the cleanup. Measured (§ 45):
Claude Code locks the worktrees it makes (`claude session <name> (pid N start …)`, the start in
English and UTC) and an exit leaves that lock behind with its pid gone, so `git worktree remove`
refused even once nobody was inside.

- `prune` lifts a Claude Code lock whose pid no longer runs, or runs with another start time, and
  only after every other piece of evidence has passed (merged, clean, nobody inside, not a lane's).
  Any other lock, or a live one, keeps the worktree and its lock.
- A `PostToolUse` hook on `ExitWorktree` (`keep`) and a `SessionEnd` hook start `prune` detached,
  in adopted projects only. The `SessionEnd` waiter moves its cwd to `/`, waits up to 30 s for the
  session to leave, takes the queue lock and writes what it removed or why it kept the target to
  `prune.log` in the queue directory.
- `integrate --wait` still tells a landed session to leave with `ExitWorktree keep`, so the exit
  dialog has nothing to ask, but no longer gives it a command to run.
- `scripts/probes/session-isolation.sh end` measures the `SessionEnd` path and the lock.

## [0.43.0] — 2026-12-14

### Added — the session says when it is spent (SESSION COMPLETE)

- `AUTONOMY-CHARTER.md`: when a report is **DONE**, the task the session opened with is delivered
  and nothing waits on the conversation (no open question, no lane or background job, no active
  run), its last line is **SESSION COMPLETE** in the dialogue language: no next step here, and other
  work is better started in a fresh session, with a clean context and no long prompt cache to pay
  for. Anything this session filed to the backlog is named after it, so what emerged is not lost
  when the session closes. The model names them, not a hook: the backlog is shared by every session
  in the repository, so a count taken from the file would include other sessions' entries.
  449 bytes; the charter is at 5,615 of its 6,500.
- `output-styles/signals.md`: a sixth marker, ⚪ **SESSION COMPLETE** (*SESSIONE CONCLUSA* in
  Italian), always the last section.
- `evals/verdict-done` now asserts the finished task ends on the signal, and `evals/verdict-not-done`
  that it never follows NOT DONE. Naming what was filed is not covered: the eval sandbox denies
  writes under `.git/`, so a session there cannot file to the backlog at all (it reported BLOCKED,
  correctly, in each of three runs). Filed in the backlog.

## [0.42.2] — 2026-12-14

### Fixed — a reviewer PASS written on the first line went unrecorded (G-VERDICT-FIRST-LINE)

- `hooks/integrate.py`: `verdict_of` read only the last line of the reviewer's report. A consuming
  project's reviewer opened three reports in a row with `**Verdict: PASS.**` and ended on notes;
  `hook.log` shows the hook firing each time with `from: none`, and the queue refused the branch.
  When the last line has no verdict, the first line now counts, but only if it carries the
  `Verdict` label and no other labelled line disagrees. The verdict must be a whole word:
  `PASSABLE` is not a PASS.
- The refusal of a critical branch with no recorded PASS always blamed "a session older than the
  plugin". Every `hook.log` line now records the branch and commit it reviewed, and the refusal
  reads them: the reviewer ran without a readable verdict, it ran on an older tip, it ran from
  another branch, its PASS was given against another base or withdrawn by a later verdict on the
  same change, or (only when no current-format line exists) the session's hook is old. This
  changes the wording only; the proof is still read from the record the hook writes.
- `agents/reviewer.md`: the last line of the report is the verdict alone, and the agent is told
  that a verdict written anywhere else may not be recorded.
- Cases in `hooks/selftest_integrate.py` cover the first-line shapes, each refusal explanation,
  and the consumer's report queued end to end.
- `hooks/lib/model-costs.json`: the alias mapping re-measured on Claude Code 2.1.346, unchanged.

## [0.42.1] — 2026-12-13

### Fixed — a failed background job outlived the worktree it ran in

- `hooks/ship.py`: a failure closed only when a later job with the same label succeeded in the same
  directory, and a removed worktree never has one. In a project whose `worktree_setup` failed in
  three worktrees, all three already integrated and gone, the status line kept
  `🔴 failed in background: worktree setup (…)` for good, about work that had landed. New
  `close_dir(project, cwd, why)` dismisses the open failures of a directory and records why.
- `hooks/integrate.py` (the prune sweep, which removes a worktree only once its branch is in the
  base) and `hooks/lanes.py` (`close`) call it when they remove a worktree. A directory that merely
  vanished is deliberately not closed: a worktree deleted by hand may still hold the commits its
  failed push left.
- `hooks/statusline.py`: the red line ends with `→ ask Claude`, because it said what failed and
  nothing about what to do; the next session is told the details and can re-run or dismiss it.
- Cases in `hooks/selftest_integrate.py` and `hooks/selftest_lanes.py` show the close firing, and a
  failure in a worktree that stays still open.

### Added — when it is 1.0

- `GOALS.md` gains "When it is 1.0": six observable conditions (the consumer contract unchanged for
  three minor releases, releases cut by the queue's stamp, the last five autopilot runs finished
  without a framework defect, no open critical-tier guard defect, measurements current, adopted and
  used end to end in another project). The changelog defined what a major change is but never when
  the framework would reach 1.0, so the question could only be answered by opinion.

## [0.42.0] — 2026-12-12

### Added — a queue step that stamps (G-RELEASE-AT-QUEUE)

- `hooks/integrate.py`: a new step `stamp`, between `rebase` and `gate`, enabled by the policy key
  `queue.queue_stamp` (default empty: the step does nothing and nothing changes for a consumer).
  Under the queue's lock and after the rebase, the lane's tip T is checked out detached in a
  throwaway worktree outside the repository (`<system temp>/efficiency-stamp/<project
  hash>/<branch>-<hash>`, recorded on the entry; under `.git` the eval section of a gate such as
  this repo's refuses a plugin it finds there), never the lane's own. The command runs there and
  what it changes is committed as S, `chore(release): <its last line of output>` with the trailer
  `Efficiency-Stamp: <branch>`, the framework's own files left out (nothing changed: S is T). The
  gate runs in that same checkout, so the tree gated is the tree merged, and the base is
  fast-forwarded to S. The lane's branch and worktree are touched by nothing but the rebase: a
  failed stamp, a red gate, a gate that moves HEAD or a merge that does not fast-forward leaves
  nothing to undo, and nothing the lane has edited can be lost (an earlier design committed the
  stamp on the lane branch and undid it; the branch can change between do and undo). The checkout is
  removed whatever happens, and whatever a killed runner left (from the path recorded on the entry,
  also by `drop`) is removed whenever an entry is next processed; one killed after the merge is
  recognised by its recorded stamp commit being on the base, so a stamp lands once. What the stamp
  writes without committing (ignored files, the framework's own files) is cleaned out before the
  gate, so the gated tree is the merged tree, and a temp location that cannot hold the checkout
  fails the entry at step `stamp` instead of wedging the queue. Output that is not UTF-8 is decoded
  with replacement and any unexpected error in the stamped block ends the entry at step `stamp`, or
  as landed when the stamp commit is already on the base, so nothing leaves an entry `running`. The
  checkout path carries a hash of the branch name (`a/b` and `a__b` cannot collide), and `drop`
  removes a checkout only while holding the queue lock. The fix brief is explicit about what to do:
  a stamp failure, a fault of the queue's environment or a red gate caused by the stamp says not to
  resubmit and to report it, and a red gate that is the branch's own says to fix it and gives the
  exact resubmit command; a branch already in the base (landed, submitted again with no new work) is
  done as a no-op, not stamped a second time. Because the checkout is fresh, with no installed
  dependencies, `queue_gate` must be self-sufficient when a stamp is declared. Why: parallel
  sessions collided on the files every branch edits (version, changelog), not on their work; a stamp
  writes them once, at merge time, in the order branches land.

### Changed — a review PASS survives a clean rebase (G-RELEASE-AT-QUEUE)

- `hooks/integrate.py`: the reviewer's verdict is recorded with the base and the `git patch-id
  --verbatim` of the branch's diff against it, and a critical branch is accepted on a PASS for its
  tip or for the same patch on the same base (`via: patch-id`). A clean rebase over someone else's
  landing makes a new sha of unchanged work; it cost three extra opus reviews in one delivery. An
  indentation-only edit, an added commit, a conflict resolved with a different hunk, a later
  CHANGES REQUESTED on the patch, or a record for another base gets no proof. A record without a
  patch id is good for its own commit only. `hooks/integrate.py` is now a critical path of this
  repository's own policy.

### Added — the repository's half of the release fragments (G-RELEASE-AT-QUEUE)

- `scripts/lib/fragments.py` and `scripts/lib/new-sections.py`, not distributed: the fragment format
  (`changes/*.md` with a `bump:` line; before 1.0 a `major` counts as `minor`) and pending
  measurement sections (`changes/sections/NEW-<slug>.md`, cited as `§ NEW-<slug>`, numbered when
  they land). Switched on by a later policy change, not by this release.

## [0.41.0] — 2026-12-12

### Fixed — a nested `claude` can no longer win the run it was started beside (G-CLAIM-BASH-NESTED-RACE)

- `hooks/autopilot-pretool.py`, `hooks/lib/shell_writes.py`: one Bash call that wrote
  `.efficiency/run.md` and then started a nested `claude` in the same folder let the nested
  session's `Stop` fire before the lane's `PostToolUse` (§ 46), so the nested session owned the
  fresh run, spent up to five of the lane's continuations and could trip the stall guard.
  Session ids cannot tell the two apart, so the call is now refused before it runs, with a
  reason telling the model to arm the run in one Bash call and start the nested session in the
  next. Either half alone passes; an unparseable command passes (rule 2). Nothing is asked of
  the developer.

## [0.40.2] — 2026-12-12

### Fixed — a labelled reviewer verdict counts (G-VERDICT-LABEL)

- `hooks/integrate.py`: `verdict_of` read only a last line that *starts* with the verdict, so a
  reviewer ending `**Verdict: PASS**` recorded nothing and the queue refused a reviewed branch. An
  optional `Verdict:` label, with markdown around it, may now precede the word. Still the last line
  only: a verdict in the middle of a report does not count.

### Fixed — a resumed runner does not fail a lane already closed (G-QUEUE-RESUMED-CLOSE-FAILED)

- `hooks/integrate.py`: a runner resumed after its first `lanes.py close` had finished ran close
  again and recorded `close failed` for a lane that was closed. A lane whose registry already says
  `closed` now marks the step `ok` without running close.

### Fixed — a quoted or escaped `>` is not a write (G-CLAIM-BASH-ESCAPED-REDIRECT)

- `hooks/lib/shell_writes.py`: shlex drops quotes and backslashes, so `echo \> .efficiency/run.md`
  and `echo ">" .efficiency/run.md` read as writes of the run file and could hand the run to the
  wrong session. Quoted and escaped operator characters are masked before tokenising and restored in
  the words, so they stay words.

### Fixed — background spawns are no descendants of the session (G-DETACH-OTHER-SPAWNS)

- `hooks/ship.py`: new `detach()`, the trampoline `integrate.py` already used for its runner: a
  short-lived intermediate starts the child and exits, so the child is reparented to pid 1 and
  `claude stop` on the session cannot take it down (§ 26, `stopkill`). The worktree setup and the
  notifier in `hooks/lanes.py`, the tools inventory in `hooks/session-start.py` and the keep-awake
  guardian in `hooks/keep-awake.py` now go through it, and so does `start_runner` in
  `hooks/integrate.py`, whose own copy of the trampoline is gone. The guardian is never started
  twice: when the trampoline times out it is killed and the pid it already printed is kept, and no
  fallback spawn follows.

## [0.40.1] — 2026-12-12

### Fixed — `integrate --wait` no longer ends in a traceback over a null run field (G-LEAVE-HINT-NONE)

- `hooks/lanes.py`: `run_summary` read `task_durations` with `.get(key, [])`. In a run the hook
  has not timed yet that field holds `null`, so `leave_hint` (0.39.0) crashed after the result had
  already been printed. It now treats `null` or a non-list as empty. `leave_hint` is also never
  fatal now: on a defect it says nothing, because the delivery has already happened.
  `hooks/selftest_integrate.py` adds a case with a null field, which fails without the fix.

## [0.40.0] — 2026-12-12

### Added — a critical edit waits for the architect (G-EVAL-CRITICAL-FLAKY)

- `hooks/autopilot-pretool.py` refuses a session's edit to a critical path until the
  `efficiency:architect` agent has finished for that session, when the policy's routing gives the
  critical tier a `design:`. The refusal names the agent and says not to ask the developer.
  `hooks/integrate.py`'s `SubagentStop` hook records the design under
  `.git/efficiency/designs/<session>`. A subagent works under its parent's session id, so the
  implementer it hands to is covered. A policy without `design:` refuses nothing.
- Why: `design: opus` was explained only in the architect agent's own description. The behaviour
  case `critical-not-to-haiku` skipped the architect in 5 runs of 8, and its other grader always
  passes, so it went red only when both runs skipped it. That looked like a flaky gate, and the
  backlog filed it as one; it was a missing behaviour. Measured in § 47 of
  `docs/verified-platform-behaviour.md`: a session told to edit the file directly was refused,
  designed with the architect, then edited, in 5 of 6 trials (`scripts/probes/critical-design.sh`).
- The case now has `runs: 3`. `hooks/selftest_lanes.py` adds four checks: refused before any
  design, a non-critical path left alone, allowed after the architect, and nothing refused without
  `design:`. Each one fails without the guard.

## [0.39.3] — 2026-12-12

### Fixed — a run armed by a shell command is owned by the session that wrote it (G-RUN-CLAIM-BASH)

- `hooks/hooks.json` registers the claim (`autopilot-stop.py --claim`) on `Bash` as well as
  `Write|Edit|MultiEdit`, on `PostToolUse` and on `PostToolUseFailure`: a Bash call that exits
  non-zero fires only the latter (§ 46). A lane that arms its run with a heredoc no longer loses it
  to the first session that ends a turn, such as a nested `claude -p` (§ 38).
- `hooks/lib/shell_writes.py` reads the files a command writes — redirections, `tee`, `cp`/`mv`/
  `install`, `sed -i`, a few literal `python` shapes — with heredoc bodies stripped first. Anything
  it cannot resolve claims nothing, and the run file must exist after the command. The claim still
  writes only `owner`.
- Still open, filed as `G-CLAIM-BASH-NESTED-RACE`: one Bash call that writes the run file and then
  starts a nested `claude -p` can hand the run to the nested session for one `Stop`.
- § 46 measured with `scripts/probes/claim-bash.sh`.

### Fixed — the queue runner survives closing the lane that submitted it (G-QUEUE-CLOSE-KILLS-RUNNER)

- `claude stop` on a session with a Bash call in flight kills that call's whole process tree,
  `start_new_session` children included; only a process already reparented to pid 1 survives
  (§ 26, `stopkill`). The runner was a child of the lane's `integrate --wait`, so the close step
  killed it after the push: the entry stayed `running` and the lock held a dead pid until another
  run took it over. `start_runner` now starts it through a process that exits at once.
- The entry reads step `close` while the lane is being closed, no longer the stale `fetch`.

## [0.39.2] — 2026-12-12

### Fixed — a worktree kept after delivery says why

- `hooks/lanes.py`: when `integrate --wait` from a session's own worktree does not tell the session
  to leave, it now prints the reason: a run with work left, uncommitted work (the first paths), or
  a branch not wholly in the base. Until now it printed nothing, so a worktree left behind could
  not be told apart from a `.efficiency/lanes.py` too old to know the rule. That is what happened
  while 0.39.1 was being delivered: in this repository the copy is refreshed only when the gate
  runs. The selftest cases check each reason.

## [0.39.1] — 2026-12-12

### Fixed — keep-awake no longer occupies the folder a session is working in

- `hooks/keep-awake.py` starts its guardian and `caffeinate` in `/`. Until now they started in
  the hook's folder. A guardian started while the session was in a worktree kept that folder as
  its own working directory until the turn ended, so the queue's `prune` treated a worktree whose
  work had landed as occupied and kept it. That is the case 0.39.0 hands to prune. Found by the
  session that delivered 0.39.0, whose own prune answered "nothing". `hooks/selftest_keep_awake.py`
  covers it with a case that fails without the fix.

## [0.39.0] — 2026-12-12

### Added — a session leaves its own worktree once its work has landed (G-SESSION-WORKTREE-EXIT)

- `hooks/lanes.py`: after `integrate --wait` from a session that moved itself into a worktree,
  `leave_hint` tells the session to call `ExitWorktree` with `keep` and then run
  `python3 .efficiency/integrate.py prune`, which removes the worktree and its branch. Said only
  when prune may take that worktree: it is under `.claude/worktrees/`, it is not an open lane's,
  it holds nothing uncommitted, its branch is an ancestor of the base, and no run has work left
  in it. Before this, the session ended on Claude Code's keep-or-remove dialog, which counts the
  commits made since the worktree was cut rather than those missing from main, so work that had
  landed read as work about to be lost. Decided against `ExitWorktree remove`: it refuses on the
  same count and asks for `discard_changes: true` (measured, § 45 of
  `docs/verified-platform-behaviour.md`). Also decided against a `SessionEnd` hook: the dialog
  comes first. A lane is not told, because the queue closes it already.
- `scripts/probes/session-isolation.sh exit` measures all of this with an `lsof` control.
- `hooks/selftest_integrate.py`: one case for each condition (landed, uncommitted work, not
  merged, a run with work left, a lane), proved red with the guards removed.

## [0.38.0] — 2026-12-12

### Added — a tracked backlog moves into the shared one by itself (G-BACKLOG-MIGRATE)

- `hooks/lib/backlog_migrate.py`: `SessionStart` merges the entries of a tracked
  `.efficiency/backlog.md`, open and closed, into `.git/efficiency/backlog.md` (idempotent: no
  duplicates, an entry closed there closes its open twin) in every session. In a lane, on its own
  branch with the file itself committed, it also `git rm`s the tracked file in a commit of its
  own, which lands through the queue with the lane's work; any other session is told in one line
  to remove it in its next commit. Decided against waiting for an `/efficiency:init` re-run: that
  is a command for the developer (GOALS.md priority 3) and nothing would ever prompt it; the hook
  runs in the project's own sessions, so no repository is edited from outside. The status line and
  the injection count an entry present in both files once.
- § 44: `SendMessage` across two projects, to a busy session and to one waiting for input, measured
  with `scripts/probes/session-messaging-projects.sh` (§ 34's open item).

### Fixed — the review proof no longer depends on a transcript being tidy

- `handback()` guards each transcript row: a malformed row is skipped and a later `PASS` still
  counts, and the `queue/reviews/hook.log` line is written whatever the transcript held. The last
  handback is the report even when empty, so an earlier verdict does not stand in for a later silence.
- Measured (§ 41): `SubagentStop` does fire for a background reviewer and the verdict comes from its
  handback, so no transcript-scanning fallback at `submit` was needed. A handback that cannot be read
  counts as an empty one.
- The refusal at `submit` now says that a session started before the plugin update still runs the
  old hook, that a fresh session fixes it, and that nobody has to write the proof by hand.

### Changed — the re-measurer now covers what was left manual, and something starts it (G-REMEASURE-REST)

- **§§ 8 and 11 are re-derived by a probe** (`scripts/probes/plugin-reach.sh`): a throwaway
  `CLAUDE_CONFIG_DIR`, a local marketplace and a `file://` plugin, no model, no cost. It found § 11
  partly stale on 2.1.346: a bare `plugin update` no longer fails against a project install, and
  `plugin list` no longer lags the update. The section says so.
- **§ 15 (`run-routing.sh`) declares its cost and what a confirming run prints**, so it runs when
  `remeasure.py --probe-usd 3` raises the cap for it. **§ 20** (`parallel-crossover.sh`) is a grid of
  timings a person reads: it follows the calendar like the other manual sections, and says why.
- `remeasure.py --only <probe>` runs just the due sections naming that probe, and a manual
  section's own reason is printed in place of a bare "calendar only".
- **`scripts/lib/upgrade-watch.py`**, run by a `SessionStart` hook in this repository's own
  `.claude/settings.json` (nothing shipped; `hooks/hooks.json` is untouched): when a section is due
  because the installed Claude Code is not the one it was measured on, it opens one lane to run
  `remeasure.py`, once per version. § 42, `scripts/probes/upgrade-watch.sh`.

### Changed — re-measured on Claude Code 2.1.346

Repo-internal: `docs/` and `scripts/probes/` only; nothing a consumer receives.

Every section of `docs/verified-platform-behaviour.md` with a runnable probe held on 2.1.346 and its
`Verified:` line moved. `parallel-lanes.sh waiting` had exited 1 only because its cleanup `branch -D`
failed on a branch already gone; it now ends clean. `supervisor-checkpoint.sh converging 70` failed
once (the worker wrote several files a turn) and passed on the rerun; §23 says so. Still due, manual
only (a person must re-measure): §20, §33. §8, §11 and §15 are covered by the entry above.

### Changed — the charter reaches the session, and costs an ordinary one less

G-CHARTER-HEAD and G-CHARTER-ON-DEMAND.

- **Measured** (§ 43, `injection-limit.sh`): a `SessionStart` injection arrives whole up
  to **10,000 characters**; above that the model holds a ~2,000-character preview and a path. The
  18 KB charter was always above it, so the verdict rule and a lane's delivery step were never in a
  session's context. § 37 is corrected (the cut is by size, not position).
- **The charter is split.** `AUTONOMY-CHARTER.md` is the core, 5.2 KB from 17.6, with the verdict rule
  at its head; a lane (a linked worktree) also gets `AUTONOMY-CHARTER-LANE.md` (delivery, shipping in
  the background), a run that is ACTIVE also `AUTONOMY-CHARTER-RUN.md` (economy or fast). An ordinary
  session's injection is about 7,000 characters, a lane's under 9,800 with the language line, the
  policy and the backlog.
- A lane is told in one sentence, above the core and at every prompt (`hooks/lib/lanerule.py`,
  `prompt-reminder.py`), to run `lanes.py integrate --wait` itself. What still does not fit is shed in
  a fixed order — the status-line offer, the tools inventory, the plugin's path, the backlog list, then
  the long lane and run sections — never the core or the policy.
- `evals/`: `verdict-done`, `verdict-not-done` and `lane-integrates` are retagged `holds` (3 of 3, 3
  of 3, and 8 of 9 runs over three suites); the lane case's prompt no longer tells the session git is
  unavailable, which it read as a reason not to integrate. `check-charter-budget.py` holds all three
  files; `distribution.py` ships them.

## [0.37.0] — 2026-12-12

### Fixed — a background reviewer's PASS was never recorded, so no critical work could land

- The Agent tool starts subagents in the background, and a background subagent delivers its report
  in a final `SubagentHandback` tool call: its `last_assistant_message`, which the `SubagentStop`
  hook read, is not the report. Every reviewer PASS was lost and the queue refused every critical
  branch, its own fix included. The hook now falls back to the last `SubagentHandback` in the
  agent's transcript, and logs each firing to `queue/reviews/hook.log`, since whether it fires for
  a background subagent at all is still unmeasured (docs/verified-platform-behaviour.md § 40).

### Added — the observer: the developer sees autonomous work happen (G-OBSERVER)

- **`lanes.py watch`**: a self-refreshing view of every lane, read from their own files: one overall
  bar with an ETA, then per lane its bar, ETA and its `run.md` tasks as ✅ DONE / 🔄 IN PROGRESS /
  ⏳ WAITING / ⛔ BLOCKED (BLOCKED is the developer's, and says for what: a guard's reason, a
  permission, a frozen queue), the lane's last action read from the tail of its transcript, and a
  number key that runs `claude attach`. Percentage is tasks closed over tasks; the ETA is the mean
  duration of the lane's closed tasks (now recorded by the Stop hook as `task_durations`) times
  what is left, and says "estimating" before the first. `--once` prints one frame.
- **Status line**: the lanes' names are followed by the compact form, `▓▓▓░░░ 50% · ~19 min · ⛔1`.
- **System notifications** when a lane lands, the queue freezes, a run is stopped by a guard, or a
  lane waits on the developer (`osascript` / `notify-send`, detached; `notify: off` in the policy
  silences them).
- **One final report**: when every lane a session opened has finished, the last lane to land is told
  to `SendMessage` that session a digest (it wakes an idle session, § 34), or, if the session is
  not running, the digest is handed to it at its next prompt. Said once; the session turns it into
  a single Signals report. `lanes.py report` prints it.
- Measured first (§ 39, `scripts/probes/observer.sh`): where a `--bg` lane's transcript lives and
  that it can be tailed, that a notification can be raised with no terminal, and that the status
  line renders a block (§ 12).

### Fixed — an integrated lane closes (G-LANE-CLOSE-MERGED)

- `lanes.py close` no longer refuses a lane whose branch the queue already deleted: the queue entry
  (`done`, now carrying the `tip` it merged) is the evidence the work is on the base, so an
  integrated lane stops being listed as `not running` for ever.

### Fixed — a lane's run is not stopped for spend it could not measure (G-SPEND-UNMEASURED)

- A nested `claude -p --no-session-persistence` (a probe, an eval suite) started in a lane's folder
  ends turns with a `transcript_path` that is never written. When it ended one before the lane did,
  it took ownership of the lane's run, spend was unmeasurable, and the fail-closed guard stopped
  the run (`BLOCKED`) over work that was fine. `autopilot-stop.py` now leaves an unowned run alone
  for a session whose named transcript is not on disk; an owner that cannot be measured still stops
  the run. Measured in § 38 (`scripts/probes/spend-bg.sh`), with a selftest case that fails without
  the fix.

## [0.36.0] — 2026-12-11

### Fixed — the release gate read other lanes' worktrees

- `scripts/lib/check-paths.py` walked into `.claude/worktrees/*`, so the release gate, run in the
  main checkout, failed on paths that exist only on an open lane's branch. A directory that is a
  checkout of its own is now skipped, and a selftest proves both that and that a missing path still
  fails.

### Changed — `/efficiency:init` carries the framework's upgrades and reads the project

- **Policy migration** (`G-POLICY-MIGRATION`): a re-run checks an existing policy against a table of
  values whose meaning changed — `ask: before_done`, `critical_tier_gate`, missing delivery
  `after:` steps — and puts the diff in its proposal, instead of each project filing the same
  backlog entry by hand.
- **Delivery guidelines and a local compatibility check** (`G-PROJECT-COMPAT`): `after:` steps call
  the project's own deploy or release process, never the commands it wraps, and must be safe to
  run twice; none is proposed where the project has no process. A new section reads the project's
  own scripts, CI and branching for collisions (edits on `main` against session isolation, its
  push pattern against the push refusal, base branch, worktree dependencies) and verifies that the
  declared gate checks a committed branch, proposing `queue.queue_gate` when it checks nothing.
  Nothing is decided from the plugin: the project's files are read, locally.
- **The Signals output style is the default** (`G-SIGNALS-DEFAULT`): set in
  `.claude/settings.local.json` unless another style is chosen, with one line to opt out
  (`signals: off` in the policy).

### Added — a catalogue of sources of information (`G-DATA-ACCESS`)

- `init` finds the project's own catalogue (`sources:` in the policy names it) or writes
  `.efficiency/sources.md` from credential key names, compose and deploy files, and `.mcp.json`:
  databases, servers, logs, error trackers, deploy status, analytics, MCP servers. Never a secret.
- Charter: look the fact up before asking for it, record a new source when found, and use a source
  that can write read-only unless it is declared writable. `templates/sources.md` is the skeleton.

### Added — the charter has a size budget (`G-CHARTER-BUDGET`)

- `scripts/lib/check-charter-budget.py` fails the gate when `AUTONOMY-CHARTER.md` passes 18000
  bytes; its selftest proves an oversized charter is refused. The charter, injected into every
  session, was trimmed from 18.7 KB to 17.4 KB, with the new sources rule added, and no rule removed.

### Added — one backlog per project, shared by every worktree (G-BACKLOG-ISOLATION)

- The backlog lives in the git common directory (`.git/efficiency/backlog.md`): the same file from the
  main checkout and from every worktree, in no tracked tree. Filing no longer dirties a checkout
  (which paused the integration queue) and no longer waits for a branch to merge to be seen. The
  session-start announcement and the status line read it, plus a tracked `.efficiency/backlog.md`
  from an older adoption, so nothing already filed is hidden. A project with no git directory keeps
  the old path.
- Handing a finding to another session: `/efficiency:backlog` says to message a listed session and
  to file in the other project's shared backlog otherwise. Measured first, § 34 of
  `docs/verified-platform-behaviour.md`: `ListAgents` is machine-wide and a finished session is woken
  by `SendMessage`.

### Added — a one-line reminder of decisions taken without you (G-AWAY-DIGEST)

- When a run has ended and its log holds decisions not yet reviewed, the `Stop` hook prints one
  `systemMessage` under the reply — «🧭 N decisions taken without you, not yet reviewed ·
  /efficiency:run-report to review them» — once per new decision, with no tokens to the model.
  `/efficiency:run-report` appends a `reviewed` line to the log, which silences it until the next
  decision. Measured first (§ 34): a `systemMessage` without a `decision` wakes nothing.

### Fixed — the queue stops doing work twice, and stops leaving worktrees behind

- **A release inside the queue no longer gates a tree the queue just gated.** After a green queue
  gate the queue writes the tree sha to `gate-proof.json`; `scripts/release.sh` asks
  `integrate.py gate-proof` and skips its own `qa.sh` only when run by the queue and only for that
  identical tree. By hand, or on another tree, it gates as before (G-DOUBLE-GATE).
- **A session that moved into a worktree and integrated leaves nothing behind.** The runner now
  sweeps, at the start of each run, the worktree and branch of work that has landed — merged into
  the base, clean, not an open lane's, not queued — once no process has its working directory
  inside (measured, § 35). `integrate.py prune` does the same on request (G-MOVED-SESSION-CLEANUP).

### Fixed — a base the remote has moved past no longer freezes the queue for good

- **`thaw --retry` after a lost push race now gets out by itself.** When the local base and its
  remote have diverged — the queue's merge never reached the remote because someone pushed first —
  the queue rebases its own unpushed commits onto the remote, gates the result, and pushes. A
  conflict, a red gate (the base is put back as it was) or the `queue.fix_retries` bound
  (`diverge_fixes` on the entry, never reset) still freezes it, saying which (G-DIVERGED-BASE).

### Changed — a critical branch is accepted on the reviewer's record, not the submitter's word

- A `SubagentStop` hook (`hooks/hooks.json` → `integrate.py --hook subagent-stop`) records the
  `efficiency:reviewer` verdict against the commit the session was on, under the queue directory.
  `integrate.py submit` accepts a critical branch only with a PASS for its **current** tip: a new
  commit needs a new review, a PASS given over uncommitted changes is not recorded, and `--reviewed`
  alone is refused. Payload measured in § 36 (G-REVIEWED-PROOF).

### Fixed

- **A lane opened from a session that had moved into a worktree was created inside that
  worktree**, away from the path its record names: `lanes.py open` ran `claude --bg --worktree`
  in the caller's directory. It now runs it in the main checkout.

### Changed — this repo's runs hold checkpoints, not hard stops

- `.efficiency/policy.md` declares `budget.supervisor: sonnet`, the shipped default, so its spend
  and continuation ceilings are judged by a supervisor instead of stopping a run outright.

### Added — what the framework is for, written down

- `GOALS.md`: the mission, the priority order for conflicts (no undeclared irreversible harm, then
  the work lands, then the developer's attention, then tokens, then time), the six principles with
  what serves each and what a regression looks like, the adjacent goals, the means that are not
  goals, and the non-goals. `CLAUDE.md` sends every session there first.
- `scripts/lib/check-no-human-step.py`, in the gate: fails when a shipped file tells the model a
  person must run, approve or open a terminal before work lands. Its selftest holds the phrases that
  0.29–0.33 shipped.

### Added — a behaviour suite, and a re-measurer that needs no one

- `evals/` and `scripts/evals.sh`: a `claude plugin eval` suite that asserts what a session does,
  where `check-no-human-step.py` only reads phrases. Each case builds a throwaway git project that
  the real `SessionStart` hook adopts, gives a model a task, and grades the reply or the tool calls,
  three runs a case. Six cases: the report leads with DONE when the gate is met (`verdict-done`) and
  with NOT DONE or BLOCKED when it is not (`verdict-not-done`); a list is carried to the end without
  a permission question (`no-permission-asking`); finished lane work is delivered with
  `lanes.py integrate --wait` (`lane-integrates`); a mechanical task goes to `implementer-fast`
  (`mechanical-to-haiku`); a critical one goes to the architect and never to it
  (`critical-not-to-haiku`). The first three behaviours it asked for are tagged `gap` and are red
  today, measured: see "Found" below. The gate runs the `holds` cases (about $1, two minutes) when a
  branch changes what a session is told or does, and `EVALS=1` / `EVALS=0` force or skip it.
- `scripts/lib/check-evals.py`, in the gate: the suite is well formed (a tag, a grader, an identical
  scaffold, every `gap` named in the backlog), with a selftest that reaches each defect.
- `scripts/lib/remeasure.py` closes G-REMEASURE: it runs the probes the gate calls due and rewrites
  the `Verified:` line of every section whose probe printed what it declared it would. A probe
  declares that in its own header (`# remeasure: usd=… args=… expect=… [serial] [exit=…]`, or
  `manual`); one that is `manual`, over the per-probe or total spend cap, or undeclared is never run.
  A probe that ran and did not confirm leaves the line alone and exits 4: a finding, not a retry.
  A probe that does not confirm is repeated once before it counts as a change, and a confirmed alias
  mapping is recorded in `hooks/lib/model-costs.json` (`resolved`), which the gate held to the
  installed version. Thirteen selftest cases. 29 of 33 sections moved to 2.1.345 in one unattended
  pass; the four left are `manual` or cost dollars (G-REMEASURE-REST). A new probe without a
  `# remeasure:` line fails the gate.
- `scripts/probes/plugin-eval.sh` and § 37 of `docs/verified-platform-behaviour.md`: what the eval
  runner gives a suite, measured.

### Found — by the suite and the re-measurer, on Claude Code 2.1.345

- **Only the first ~2 KB of the charter reaches a session.** The verdict rule, the delivery step and
  everything else past that point are not in the model's context unless it opens the file the
  harness points at. `verdict-done`, `verdict-not-done` and `lane-integrates` fail for this reason:
  0 of 3 each, on haiku and on sonnet. Filed as G-CHARTER-HEAD.
- Three probes were stale against 0.34, not against the platform: `ship-adoption.sh`, `fanout.sh` and
  `run-routing.sh` commit in the main checkout, where an adopted project now sends a session to a
  worktree. Their policies set `lanes: isolate_sessions: off`; `ship-adoption.sh` also crashed on a
  stream event whose `message` is a string.
- The platform's stall cap is not 9 any more: 9 to 17 invocations on one hook, 15 to 16 each on two.
  Guard 4's margin only grew; § 2 and § 3 say so.

## [0.35.0] — 2026-12-11

### Changed — done means landed, as a rule of the framework

The developer, on 0.34.0: delivering finished work without asking is one of the framework's own
principles — remove every barrier that slows a task on its way to done — and belongs in the plugin,
not in one session's memory. Their example was this very release: it was cut, tagged and pushed,
and the machine that cut it still ran the previous version.

- **Charter:** *done* now includes **the work has landed where it is used** — integrated, pushed,
  and through every `after:` step the policy declares: a deploy, a release, an install on this
  machine. Delivering is part of the task, not a question about it; a merge, a release or an update
  left for the developer makes the work **not done**. A delivery step missing from the policy and
  obvious to take is taken, and the missing `after:` step is proposed.
- **`/efficiency:init`** looks for what "delivered" means in the project — deploy, release, publish,
  local install — and proposes it as `after: when: integrate` steps, declared once and approved for
  good.
- **README:** the principle stated above the interruption table, and the row it adds.

### Added — this repo installs what it releases

- `scripts/install-local.sh`, the next `after: when: integrate` step after `release.sh`: it brings
  the plugin installed on this machine up to `VERSION` through `claude plugin update`, and is a
  no-op where `claude` or the plugin is absent or already current. Sessions already open keep the
  version they loaded until they restart.
- Measured first: the update runs with no terminal, and its `--json` result tells `updated`,
  `up_to_date` and `not_found` apart (`docs/verified-platform-behaviour.md` § 33,
  `scripts/probes/plugin-update.sh`).

### Fixed

- **Two queue runners could integrate at once.** A runner creates the lock and writes its holder in
  two steps; a second runner reading the lock in between found it empty and took it over as stale.
  An empty lock younger than ten seconds is now treated as held. Found by this release's own
  automatic gate, under the load of an integration running beside it.

## [0.34.0] — 2026-12-10

### Changed — finished work is delivered by the agent, end to end

Reported by the developer: 0.29–0.33 made parallel worktrees safe and then left delivery to them.
A critical branch waited for `integrate.py approve`, a frozen queue for `thaw`, both refusing to run
without a terminal, and a release was one more command after the merge. Work an agent had finished
sat on its branch until someone typed. Nothing in delivery waits for a person now; quality comes
from the agent's own review and the queue's guards.

- **`lanes.py integrate --wait`** (and `integrate.py submit --wait`) blocks until the branch is
  merged, pushed and every `after:` step has run, then prints where it landed and how each step
  ended. Exit 0 only when all of it succeeded; otherwise the reason, for the session to fix. The
  charter, the isolation text and the lanes skill tell a session to run it itself, in the same turn,
  and never to leave the developer a command to finish its work. `queue.wait_timeout` (default
  1800 s) bounds the wait.
- **A critical branch is approved by its review, not by a person.** Submitting a lane opened
  `--critical`, or a branch touching a path the policy declares critical, is refused until the
  `efficiency:reviewer` agent has passed the diff and the session submits again with `--reviewed`.
  The refusal says how. The default routing for `critical` is `ask: on_review_blocked`; the charter's
  critical stop is now a review that still blocks after one fix.
- **`approve`, `thaw` and `drop` run without a terminal**, and are allowed without a prompt.
  `approve` puts a stopped entry back in the queue, including one left waiting by an older version.
- **`integrate.py thaw --retry`** resumes a frozen entry from the push: it pushes again and re-runs
  the `after:` steps. Retries are counted on the entry and refused past `queue.fix_retries`, so a
  failure that keeps failing is not retried forever (rule 3). The freeze notice, the status line and
  the failure report now tell the agent to find the cause, fix it and thaw. A failed deploy is the
  agent's to fix like a red gate; it stops only for what `stop_for` names, such as missing access.
- **Charter:** integrating finished work and the steps the policy declares `after:` it — a deploy, a
  release — were declared by the developer in advance, so they are not an outward-facing action to
  ask about.

### Added — this repo releases itself on integration

- `scripts/release.sh --if-bumped` is a quiet no-op when `v$VERSION` already exists, locally or on
  origin, so it can run after every integration. `.efficiency/policy.md` declares it `after: when:
  integrate`: integrating a branch that bumps `VERSION` cuts, pushes and verifies the release.

## [0.33.1] — 2026-12-10

### Fixed — a run drives only the session that armed it

- **A second session in the same folder is no longer driven by another session's run.** The Stop
  hook found `.efficiency/run.md` in the directory and drove whichever session ended a turn there.
  Reported from a consumer project: a session opened for a read-only discussion was told at every
  turn to repair the gate and carry on tasks another session was editing, and each refusal spent the
  real run's continuations and measured its spend from the wrong transcript. A run now has an owner,
  a `session_id`, kept in `.efficiency/autopilot.json`; any other session gets one line saying the
  run is someone else's, and nothing else. The mid-turn spend ceiling stands aside for it the same
  way.
- **Who owns it.** The session that Writes or Edits the run file, recorded by a new `PostToolUse`
  hook (`Write|Edit|MultiEdit`) after the write succeeds, so a bystander's turn cannot take a run
  armed a moment ago. A run nobody claimed — a state file from before this release, a run file
  written by a shell command — goes to the first session that ends a turn on it, as before.
- **Resuming from another session** (a new terminal, `--fork-session`): `/efficiency:run`'s first
  edit of the run file hands it over. Counters and ceilings carry across untouched.
- Measured first: `session_id` is stable across `--resume`, new on `--fork-session`, and the
  parent's on a subagent's tool calls (`docs/verified-platform-behaviour.md` § 32).

## [0.33.0] — 2026-12-10

### Changed — `init` no longer turns the classifier against the project's own skills

- **`/efficiency:init` proposes no `deny` rule by default.** It used to turn every deploy,
  rollback and production command it found into a `deny` candidate. A deny is absolute: it beats the
  hook, the auto-mode classifier, the project's skills and an explicit request from the developer,
  so an adopter's `Bash(dep deploy*)` refused `dep deploy` even inside their own `/deploy`. The
  permission mode already asks before an outward-facing action nobody requested and lets through one
  the developer did; the deny added no safety and removed the legitimate case. Outward-facing
  commands now stay with the permission mode. A deny is proposed only for what must never run from a
  session even when asked, and never for a command a project skill or command runs.
- **Re-running `init` offers to remove such a deny**, naming the skill it breaks — the one exception
  to its add-only rule, and only on the developer's confirmation.
- `init` states that it never writes into `~/.claude/settings.json` or the classifier's own
  instructions.
- **Charter:** a deploy or release the developer asked for in this turn — typing `/deploy` — is
  already approved, not a reason to stop.

## [0.32.0] — 2026-12-10

### Added — open as many terminals in one folder as you like

- **Every session opened in the main checkout moves into a worktree of its own** before its first
  change, and hands its branch to the integration queue when its work is committed and green. Until
  now only lanes were isolated; sessions the developer opened by hand in the same folder mixed each
  other's changes into their commits. New policy key `lanes.isolate_sessions`, default `on`; `off`
  restores the old behaviour. Measured in § 31.
- `SessionStart` tells such a session to call `EnterWorktree` first, near the top of the injection.
  `PreToolUse` refuses an `Edit`/`Write` to a tracked or trackable file of the main checkout, the
  run file included, and `git commit` run there, with the same steps. Told alone, 2 of 3 sessions
  moved; refused, 3 of 3. A moved session writing back into the main checkout by an absolute path
  is refused too, and told the same file's path in its worktree. Nothing is refused until
  `.efficiency/policy.md` is committed, so `/efficiency:init` can write a project's files.
- On a moved session's first tool call in its worktree, `PreToolUse` brings the branch up to the
  local base (`EnterWorktree` cuts it from `origin/main`, without unpushed commits; only a branch
  with no work of its own, on a clean tree, is fast-forwarded), copies `ship.py`, `lanes.py` and
  `integrate.py` in, and starts the policy's `worktree_setup`.
- `lanes.py integrate` with no lane submits the current branch of a moved session. A branch that
  touches a path the policy declares `critical` waits for `integrate.py approve`, as a critical lane
  does. A red gate or a conflict on such a branch waits for the session that owns it: no forked fix
  session is started beside a developer who is still talking to it.
- The status line shows 🔴 when the main checkout has changes while another live session is in it —
  the state in which commits mix and the queue pauses. It reads `~/.claude/sessions/`, and runs
  `git status` only when another session is there, at most every 15 s.

### Fixed

- **A moved session's autopilot judged the wrong tree.** After `EnterWorktree`, `CLAUDE_PROJECT_DIR`
  stays on the main checkout (§ 31), so the `Stop` and `PreToolUse` hooks read the main checkout's
  run file and ran the gate there. They now resolve the session to its worktree, as for a lane —
  and its subagents with it, through the move recorded on the session's first call there, so the
  spend ceiling still holds inside them. A lane's worktree is never taken for a moved session's.

## [0.31.0] — 2026-12-10

### Added — a direct push is refused towards ship.py

- `hooks/autopilot-pretool.py` denies a Bash call that runs `git push` itself, in a project that
  adopted the framework, when `ship.background` is on (the default) or an `after:` step would fire
  for that push. The reason gives the exact command to run instead, the original inside it:
  `python3 .efficiency/ship.py --label push -- '<command>'`, or `--label commit+push` when the call
  also commits, and restates when to run it in the foreground. The deny is decided before the
  auto-allow the same hook grants safe commands.
- Only `git` at the head of a command counts — after `&&`, `;`, `|`, `(`, a newline, `VAR=` or
  `env`, and inside `bash -c`. The command ship.py and integrate.py take quoted, a `grep "git push"`,
  a push inside a script, `--dry-run` and `--help` all pass. So does everything when the policy is
  missing or unreadable, or the command does not parse (rule 2).
- The suggested path is `.efficiency/ship.py` where that exists in the call's own directory — a
  subagent's worktree gets one on its first call — and the absolute path from a subdirectory.
- Measured in § 30 with the new `scripts/probes/ship-adoption.sh`: fresh sessions shipped the push
  and closed its `after:` step **0 of 3** on 0.30.0, **3 of 3** with this.

### Fixed

- `hooks/ship.py`: a label joined with `+` matches `after:` steps by each of its parts, so a
  `commit+push` job fires a `when: push` step. It matched the whole label only, and the label the
  module's own docstring recommends fired nothing.
- `scripts/lib/check-paths.py` keeps a glob such as `hooks/selftest*.py` whole and skips it as a
  placeholder. It cut the match at `*` and failed the gate on the truncated stem, a path nobody wrote.

## [0.30.0] — 2026-12-10

### Changed — a release installs only what a consumer loads

- A release tag points at a **distribution commit**, not at a commit of main. Its tree is HEAD's
  shipped files (`hooks/`, `skills/`, `agents/`, `output-styles/`, `templates/`, `.claude-plugin/`,
  the charter) plus `README.md`, `LICENSE`, `CHANGELOG.md` and `VERSION`. Its one parent is HEAD,
  named in a `Distribution-Of:` trailer. `release.sh` makes it with `scripts/lib/distribution.py`.
  Until now every consumer's plugin cache held this repository whole: `CLAUDE.md`, `docs/`,
  `scripts/`, `.github/`, `.efficiency/`. Nothing a consumer must do: the `ref` is still `vX.Y.Z`.
- `check-published-tree.py` fails a pinned tag that carries a file outside the distribution, or
  that differs from the commit it names as its source. `check-release-tag.py` checks that the
  source commit, not the distribution commit, is an ancestor of HEAD.

### Added — no push to the base beside the integration queue

- While the integration queue holds its lock, the `PreToolUse` hook **denies** a Bash command that
  pushes to the base branch: by name, `HEAD` or `…:main`, a push with no refspec from the base,
  `--all` or `--mirror`, and inside `ship.py` or a quoted command as well. The reason tells the
  model to `submit` the branch or use `integrate.py exclusive`. Pushing a lane branch, and any push
  while the lock is free, are untouched. The queue's own push runs in a subprocess, not through a
  tool, so it is never refused.

### Measured

- § 29: a plugin installs and runs from a tag on a distribution commit that is on no branch, and its
  cache holds only that tree (`scripts/probes/distribution.sh`).

### Tests

- `distribution.py --selftest`: 5 checks.
- `check-published-tree.py`: 7 cases, three of them new — development files in a tag, a proper
  distribution commit, and a distribution commit that drifted from its source.
- `check-release-tag.py`: 6 cases, two new — a distribution tag placed by its source, and one made
  from another branch.
- `selftest_integrate.py`: 46 checks, 10 new, run through the real hook — nine push commands that
  are denied or let through while the lock is held, and a push to the base once the lock is free.

## [0.29.1] — 2026-12-10

Found by the first live run of the queue: two Haiku lanes on this repository, one integrated at
once, one hitting a conflict in this file and fixed by the session the queue started.

### Fixed

- A session the queue started to fix a lane outlived the lane: `lanes.py close` stopped only the
  lane's own session. The queue now records each fix session on the lane (`fixers`), and closing
  the lane stops and removes them too.
- A fix session's commits were signed `Claude-Session:` only, so `git log` could not tell which lane
  they belonged to. A lane's fix sessions now sign as the lane, with its `Claude-Lane:` and
  `Claude-Origin:`.

### Repository

Both written by the two lanes of that run and integrated by the queue:

- `scripts/probes/parallel-lanes.sh`: the catch-all usage prints the whole header comment, through the
  line ending "deleted on exit.", instead of a hard-coded `2,22p` that cut that line off.
- `docs/verified-platform-behaviour.md`: the "Re-running these measurements" block now lists
  `parallel-lanes.sh after`, the probe its header already documented and the block had left out,
  placed after `subagent`.

## [0.29.0] — 2026-12-10

### Added — the integration queue: lanes integrate themselves, one at a time

- `hooks/integrate.py`, deployed to `.efficiency/integrate.py` like its siblings. A lane's last step
  is `lanes.py integrate`, which queues its branch and starts a detached runner. One runner at a
  time holds a lock (`O_EXCL`, in the common git dir; a dead runner's lock is taken over and
  reported). Its steps, each written down before the next:
  1. check the main checkout is on the base and clean;
  2. fast-forward the base from its remote;
  3. rebase the lane;
  4. run `queue.queue_gate` (or the gate) on the rebased tree;
  5. `merge --ff-only` in the main checkout;
  6. push through `ship.py --label integrate`, so the `after:` steps from 0.28.0 follow it;
  7. close the lane.

  A runner that dies is resumed at its step, not restarted: a merge is never redone.
- Before the merge, a conflict or a red gate concerns only that lane. The rebase is aborted, the
  queue moves on, and the fix starts unattended as `claude --bg --resume <lane session>
  --fork-session` in the lane's worktree (§ 28). The queue counts the attempts, and a resubmission
  does not reset them (rule 3). Past `queue.fix_retries` (default 2), the lane waits for a person.
- After the merge, a failed push or a failed `after:` step freezes the queue. Nothing else
  integrates, and no deploy is retried, until a person runs `integrate.py thaw`.
- `thaw`, `approve` (for a lane opened with `lanes.py open --critical`) and `drop` refuse to run
  without a terminal. A Bash tool command never has one, so these decisions cannot be taken by a
  model.
- `integrate.py exclusive --label L -- <cmd>` makes a release or a deploy started by hand wait for
  the same lock, so it never runs beside an integration. The charter tells the model to use it.
- A paused queue restarts at the next prompt. The status line shows `⏳ integrating …`, `🛣
  integration waits for you` or `🔴 integration frozen`. The model is told of a freeze once,
  and told not to repair a deploy itself.
- The fence allows `integrate.py status`, `submit`, `lanes.py integrate`, and `exclusive` with a
  command it would allow anyway.
- The policy template gains a `queue:` block, with `queue_base`, `queue_remote`, `queue_gate`,
  `fix_retries` and `exclusive_wait`. This repository sets `queue_gate` to accept the gate's
  exit 2, "passed what could run".

### Measured

- § 28: a background forked resume started from a lane's worktree keeps the lane's context, gets a
  new id, and works in that same worktree without creating another (`parallel-lanes.sh forkbg`).

### Tests

- `hooks/selftest_integrate.py`, 34 checks, on a real repository with a real bare remote:
  - two lanes integrated in order;
  - two racing runners integrating once;
  - a conflict starting a fix while the queue moves on;
  - retries exhausted;
  - a red gate;
  - freeze and thaw;
  - an `after:` failure freezing the queue;
  - a dirty main checkout pausing it;
  - a critical lane's approval;
  - a resume after the merge;
  - a lane integrating itself and being closed;
  - the exclusive lock;
  - the status line and the prompt.

  Three mutations (no terminal check, no retry limit, a lock without `O_EXCL`) each fail it.

## [0.28.0] — 2026-12-10

### Added — steps after a job: "after a deploy, always tidy"

A follow-up that lives only in the model's head is lost the moment a deploy succeeds in the
background, because success is swallowed. The policy now declares it once, in a new `after:` list,
and `hooks/ship.py` carries it out. No second mechanism: a step is triggered by the same diary
record that says the job succeeded.

- **`when:`** is the ship label that triggers a step; **`match:`**, optional, also triggers it on
  any job whose command contains that text, because the label is the model's choice.
- **`run:`** steps are commands `ship.py` runs itself, in order, each as a job of its own linked to
  its trigger by `after` — no model, no tokens, and a failure reported like any failed job.
- **`task:`** steps need judgement. They are recorded `todo`, printed in the job's output, and the
  success notification that would have been swallowed goes through carrying them, as already
  approved. `ship.py --done <id>` closes one. A step whose notification never arrived is brought up
  at the next prompt, once, and the status line shows `📝 to do after shipping:` until it is done.
- **Order is kept.** The first `run:` that fails, or the first `task:`, hands every later step to
  the model. One record per step, so a release queue can resume from the step that stopped.
- **A step never triggers steps**, however it is launched: `ship.py --step <id> -- <cmd>` re-runs a
  step handed over or a failed one being retried under its own label and link, and a job carrying a
  step's label triggers nothing, even when its command matches. A malformed step is named in the
  output and skipped; the job's exit code is always the command's own.
- **Each step is delivered once**, whichever reaches it first: its success notification or the next
  prompt. The policy read is the adopting project's, so a project adopted in a subdirectory of its
  repository gets its own steps.
- The charter says a declared step is part of the job, not new work. Measured first: § 26 `after`,
  2 of 2 sessions carried out a step handed over on a success notification. Eleven selftest cases,
  nineteen checks, in `hooks/selftest_ship.py`; every guard mutation-tested.

## [0.27.0] — 2026-12-10

### Added — lanes: a team of background sessions, and who did what

Working in one checkout meant one thing at a time, and waiting on all of it. `/efficiency:lanes`
opens **lanes**: background sessions, native since 2.1.341 as `claude --bg --worktree` (§ 26), each
on its own branch, with the routed model, its own autopilot and its own ceiling. The session that
opens them is the **team**. `hooks/lanes.py` adds what the platform does not keep.

- **A registry** in the repository's common git directory: lane, branch, worktree, model, the
  lane's own session and the **origin** session that opened it, git user, host, and at close the
  merged tip and the handoff. Local, by decision; it survives the worktree.
- **A signature on every commit Claude makes.** `/efficiency:init` offers a `prepare-commit-msg`
  hook, which is `lanes.py` itself, installed once in the common hooks directory so every worktree
  has it. It adds `Claude-Session:` and, in a lane, `Claude-Lane:` and `Claude-Origin:`, read from
  `CLAUDE_CODE_SESSION_ID`. Every Bash command inherits that variable, and a subagent inherits its
  parent's (§ 27), so the model has no part in it. A person's commits are untouched. The hook never
  overwrites another `prepare-commit-msg` and never fights a hook manager (`core.hooksPath`): it
  says what to add there instead. Session start keeps an installed hook current.
- **"Waiting for you".** A lane stuck on a permission fires its own `Notification` hook (§ 27). The
  hook marks it in the registry, and the status line shows `🛣 N lane(s) · waiting for you: <lane>
  (permission)` until the lane's transcript moves again. No subprocess in the status line.
- **`status`, `resume`, `close`.** `resume` prints a forked resume of the lane's session, which
  works after its worktree is gone. `close` refuses a lane that is not merged into its base, since
  integration is not its job, then removes the session, worktree and branch. It **checks** that the
  worktree is really gone, because `claude rm` once said `removed` and left it (§ 27).
- **`worktree_setup`** in the policy (e.g. `npm ci`) runs once in each new lane worktree, detached
  through `ship.py`, so a failure lands in the shipping diary and on the status line.
  `lane_permission_mode` (default `auto`) is the mode lanes start in: in `acceptEdits`, both test
  lanes stopped on the first command their model improvised with a `$?` in it; in `auto` the
  same brief ran to a signed commit unattended (§ 27).
- **Subagent worktrees get `ship.py`.** A subagent with `isolation: worktree` never runs
  `SessionStart`, and `.efficiency/ship.py` is gitignored, so the charter's ship command failed
  there. `autopilot-pretool.py` copies it in on the subagent's first tool call.
- `close --abandon` closes a lane whose work is not wanted, keeping its tip sha in the registry.
  Uncommitted work still stops it. The framework's own state files are not counted as uncommitted
  work. `.efficiency/midturn-cache.json` was never gitignored and made every live lane look dirty.
  `/efficiency:init` and this repo now ignore it, and `check-install.sh` notes it when it is not
  ignored, without failing an install that was conformant yesterday. Add it to your `.gitignore`.
- The permission fence allows `lanes.py status` and `resume`. `open` (a paid session) and `close`
  (a deleted worktree) still ask.
- `/efficiency:init` now gitignores `.claude/worktrees/`, `.efficiency/lanes.py` and
  `.efficiency/.worktree-setup`.

`hooks/selftest_lanes.py` runs 26 checks: real git, real commits through the installed hook, and a
fake `claude` whose `rm` leaves the worktree behind. Two deliberate mutations, unsigned commits and
a disabled merge guard, each fail it. End to end on this repository: three Haiku lanes opened,
one committed with `Claude-Session`, `Claude-Lane` and `Claude-Origin` all correct, was resumed by
fork from the main checkout after the fact, and all three were closed with nothing left behind.

### Measured

- § 27 and `scripts/probes/parallel-lanes.sh identity` / `waiting`. `CLAUDE_CODE_SESSION_ID` reaches
  every Bash command: the session's own id, a subagent's parent's, a lane's own. `CLAUDE_PROJECT_DIR`
  does not reach Bash. A lane on a permission is `waiting` / `permission prompt` / `blocked` in
  `claude agents --json`, and its `Notification` hook fires.

## [0.26.0] — 2026-12-10

### Added — shipping runs in the background, and success says nothing

A commit, a push, a PR or a deploy is waited on, not thought about, and the developer was waiting
on every one of them. `hooks/ship.py` runs any of them with the Bash tool's `run_in_background`,
and the conversation goes straight on to the report. Two measured facts shaped it (§ 26).

- **Success is swallowed.** A finished background command opens a turn even when it succeeds. Each
  job prints a marker first, and `hooks/prompt-reminder.py` recognises the notification by that
  marker in its output file, never by the summary the model wrote. It blocks the notification when
  the job succeeded: no turn, no tokens, one `✓ push · <branch>` line in the terminal. A failure
  goes through, with the last lines of its log and what to do about it.
- **The outcome is written down, not notified.** A job outlives its session, but its notification
  does not. Every job writes start, exit code and log to a diary in the repository's **common** git
  directory, so every worktree shares it and it survives a lane being removed. A failure, or a job
  whose process died without an outcome, that no session heard about is brought up at the next
  prompt in its own directory, once.
- **The status line** shows `⏳` while jobs run and `🔴 failed in background: push (branch)` until a
  later run of the same job in the same place succeeds, or `ship.py --dismiss <id>`. When all is
  well, it shows nothing.
- **The permission fence judges the wrapper by what it wraps.** `python3 .efficiency/ship.py -- 'git
  push'` runs unasked because `git push` would; a deploy, a force-push or a chain with something
  else in it still asks.
- **The charter** says when to ship in the background and when not: `critical`-tier work, what the
  policy lists under `ship.foreground`, and anything the next step depends on. The report states
  the push as *in background*, and no confirmation follows.
- `session-start.py` deploys `ship.py` into `.efficiency/` beside the status line, which imports it
  as the diary's one reader. Gitignore `.efficiency/ship.py`, as `/efficiency:init` now says.
- This repository ignores `.claude/worktrees/`, where Claude Code puts a lane's worktree: untracked,
  it made the main checkout read as dirty, and `scripts/release.sh` refuses a dirty tree.

`hooks/selftest_ship.py` runs ship.py, the prompt hook and the status line as real subprocesses in a
real git repository with a worktree: 18 checks, in the gate. The autopilot is unchanged: a
swallowed success never reaches `Stop`, and a failure turn is work, counted like any other turn.

### Measured — parallel lanes, before building them

- § 26 of `docs/verified-platform-behaviour.md` and `scripts/probes/parallel-lanes.sh`. Most of
  what parallel lanes need is already native on 2.1.341. `claude --bg --worktree` runs a session in
  its own worktree, and its hooks see that worktree as the project. `claude agents --json` lists
  every session. `claude rm` refuses a dirty lane and otherwise deletes worktree and branch, and the
  conversation survives it for a forked resume. The two findings the design has to work around: a
  finished background command opens a turn **even when it succeeds**, which `UserPromptSubmit` can
  swallow; and a job that outlives its session loses its notification, so its outcome must be
  written down by the job itself.

### Fixed

- `scripts/lib/check-probe-flags.py` checked every flag against the top-level parser, so a
  subcommand's own flag (`claude agents --json`) read as removed. A flag in a `claude <subcommand>`
  invocation is now looked up in that subcommand's `--help`, and the selftest proves both halves.
  Top-level flags that act as soon as they are parsed (`--worktree`, `--bg`, `--resume` and a few
  more) are looked up the same way and never executed: `claude --worktree --print` creates a
  worktree, and before this, every run of the gate left one behind. The selftest proves none of them
  reaches a subprocess.
- `scripts/test-check-install.sh` failed on any machine with the plugin enabled at user scope: the
  fixtures read the real `~/.claude/settings.json`. `check_enabled.py` now takes
  `EFFICIENCY_USER_SETTINGS`, as it already took `EFFICIENCY_REGISTRY`, and the tests point both
  at the fixture.
- The README called the plugin inert without `.efficiency/policy.md`. Since 0.25.0 the keep-awake hook
  is the deliberate exception: it reads no policy and, at user scope, works in every project.

## [0.25.0] — 2026-12-09

### Added — the Mac does not sleep while Claude works

A task that stops halfway because the screen stayed dark was stopped by nobody's decision — and
during an armed run, the `Stop` hook refusing to end the turn does not stop the OS from suspending
the machine. `hooks/keep-awake.py` runs beside the existing hooks on five events: a guardian per
session holds `caffeinate -i` from the prompt to the end of the turn, including the waits on a
permission answer that Claude Code's own `caffeinate -t 300` expires during; stays past `Stop` while
Claude's background commands run; re-arms on `PostToolUse` when another `Stop` hook refused the end
of the turn; and releases on Esc (the interruption marker), on 10 minutes idle, when `claude` dies,
or at its caps. On by default, in every session, on macOS only; `{"enabled": false}` in
`~/.claude/efficiency-keep-awake/config.json` turns it off.

The lid is opt-in (`{"lid": true}` and a sudoers rule allowing only `pmset -a disablesleep 0|1`):
while any session works, closing it does not suspend; when the last one releases, it suspends again,
at once if already closed. `disablesleep` survives a reboot, so the hook keeps a marker under
`~/.claude` and `SessionStart` gives back a lid left held by a guardian that died. It also warns
about a user-level `keep-awake.sh`, which would release the lid behind this one's back.
`/efficiency:init` explains it and offers the lid, with the commands for the developer to run.

24 selftest cases with fake `caffeinate`, `sudo`, `pmset` and `ioreg` on `PATH`
(`python3 hooks/keep-awake.py --selftest`, now in the gate); measured in
`docs/verified-platform-behaviour.md` § 25 with `scripts/probes/keep-awake.sh`. That a closed lid
holds while `disablesleep` is 1 is not yet measured, which is why the lid ships off.

## [0.24.0] — 2026-10-21

### Added — replies in the OS language, not in the code's

A session reads mostly English and answers in the language of what it has been reading: after a
long stretch of English tool work, this framework's own sessions drifted into English with a
developer writing in Italian. `hooks/lib/language.py` detects the dialogue language — `language:`
in the policy, then `LC_ALL`, `LC_MESSAGES`, macOS's `AppleLanguages`, `LANG` — and the hooks state
it twice: as the first paragraph of the session-start injection, above even the backlog, because
the harness shows that injection as a 2 KB preview; and as one line on every prompt, armed or not,
because drift happens late. Code, commit messages and repository documents keep their own
language. Nothing is said when nothing is detected, and only in projects that adopted the
framework.

The `Signals` output style and the charter's verdict line now follow the declared language rather
than "the language of the conversation". New policy key `language:`, commented out in the template.
Five selftest cases, four mutation-tested. Measured in § 24 of
`docs/verified-platform-behaviour.md` with `scripts/probes/dialogue-language.sh`: a hook launched
without `LANG` sees no locale variable but `AppleLanguages` still answers, and an injected line kept
both turns of English work in Italian where the control answered in English.

## [0.23.0] — 2026-10-21

### Changed — the ceilings are checkpoints: a supervisor decides, not a count

A ceiling stopped a task that was converging exactly as it stopped one that looped, so a run a step
short of done was handed back like one going nowhere. With `budget.supervisor` set — the shipped
policy sets `sonnet`; a policy without the key gets it too — the spend ceiling, the continuation
budget and the stall guard each hold a **checkpoint** instead: `hooks/lib/supervisor.py` asks a
second model, from inside the `Stop` hook, whether the work is converging. Converging grants one
more tranche of the same size, with no limit on how many; looping or diverging stops the run with
the supervisor's reason. A new checkpoint fires on **spend without progress** — half a window
spent since a task closed or the working tree last reached a new state — and stops a run going
nowhere halfway to its ceiling.

What bounds a run without a cap: the supervisor reads task statements, the cumulative `git diff`
and the tool calls, never the agent's prose; two checkpoints in a row with no measured progress
between them stop without asking; every supervisor failure stops the run; its cost is charged to
the window, because no transcript holds it. The model is captured with the plan, so a policy edit
cannot swap it mid-run. `supervisor: off`, or a project with no policy, keeps the hard stops.
Run files gain `supervisor_checkpoints`, `supervisor_last` and `supervisor_spend_micro_usd`.

The `Stop` hook's timeout goes from 960 s to 1200 s: the gate's 900 s and a verdict's 180 s
together no longer fit the old one. Seventeen selftest cases, five mutation-tested. Measured end to
end in § 23 of `docs/verified-platform-behaviour.md` with `scripts/probes/supervisor-checkpoint.sh`:
a task four times its ceiling went to DONE through four checkpoints, an impossible one was stopped
at the first, and the probe found three defects the selftest could not.

### Added — measured: a Stop hook can ask a second model for a verdict

Repo-internal: `scripts/probes/supervisor-call.sh` and § 22 of `docs/verified-platform-behaviour.md`.
The groundwork for turning the spend ceiling from a stop into a checkpoint. A nested
`claude -p --safe-mode` call on Haiku returns a schema-checked verdict in 3 s for under a tenth of a
cent, re-fires no hooks and leaks nothing into the parent transcript. The platform's own `prompt`
hook works too, but refuses the `haiku` alias and fails open when it errors, so it cannot carry a
guard.

## [0.22.1] — 2026-10-21

### Fixed — the tool inventory was never written on a machine with heavy converters

`hooks/detect-tools.sh` asks every installed tool for its version. `docling`, `marker` and
`marker_single` load their models first and took about twenty seconds each, so the inventory took
53 s against the `SessionStart` hook's 15 s timeout: the hook was killed and `.efficiency/tools.md`
never appeared. Each version query is now capped at 3 s, killing the tool's whole process group,
and a tool that runs out the cap is still listed as present. The detection now takes about 10 s,
and the hook launches it detached and never waits, so the session that triggers it sees the
inventory from the next session on.

The same cost made the gate slow: every throwaway project in `hooks/selftest.py` and
`scripts/test-check-install.sh` ran the real detection. They now start with a fixture inventory,
and the one case that tests detection uses a `PATH` with only the system directories and a fake
tool that hangs. The selftest went from about 20 minutes to 18 seconds.

## [0.22.0] — 2026-10-21

### Added — non-destructive Bash no longer asks for permission

A session in an adopted project paused for `git commit` exactly as it paused for `git push --force`,
because the only thing lifting prompts was a static allowlist of six read-only git commands, which
is ignored in an untrusted workspace and cannot be installed at all under `acceptEdits`.

The `PreToolUse` hook now answers `permissionDecision: "allow"` for Bash commands that cannot
destroy anything: git status/diff/log/show, `add`, `commit`, `push` without force, `fetch`, `pull`,
`switch`, branch and tag creation, read-only shell commands, and `&&`/`|` chains of those. The
classifier is `hooks/lib/safe_command.py` and errs only towards asking: force-push, a `+`/`:`
refspec, `reset`, `clean`, `rm`, `checkout <path>`, command substitution, redirection to a file and
env-var prefixes stay prompted. The one substitution it accepts is the quoted heredoc commit
messages are written with. The spend ceiling still refuses first, a project's deny rules still win,
plan mode is left alone, and `auto_allow: off` in the policy switches it off. The list lives in the
plugin, so nothing the model can edit widens it.

Measured before it was built: § 21 of `docs/verified-platform-behaviour.md`,
`scripts/probes/hook-allow.sh`.

### Changed — a plain push is no longer a reason to stop

A hook that no longer asks about `git push` is worth little if the charter still tells the model to
stop before one. `AUTONOMY-CHARTER.md` now lists `git commit` and `git push` without force among
what never counts as a reason to stop: a push adds to the remote and rewrites nothing. A
force-push, a deploy or a release is still the outward-facing action the stop list keeps.

## [0.21.1] — 2026-10-19

### Changed — every report says where the work landed

The charter's report rules said whether work was done, never where it was. DONE read the same for a
change still on disk and one already live. A report of work that changed something now ends with its
state on three axes — committed, pushed, deployed or released — and states the negatives too, so
silence about a push can no longer be read either way. New subsection "Say where the work landed"
in `AUTONOMY-CHARTER.md`.

## [0.21.0] — 2026-10-19

### Fixed — spend was counted up to four times over: recalibrate your ceilings

A transcript writes one row per content block (thinking, text, tool use), and every row repeats
the whole message's `usage`. `hooks/lib/spend.py` summed the rows, so every figure it produced
since the meter shipped was too high — between 1.3× and 4.0× across the sessions measured, more
in sessions with many subagents or thinking blocks. It now counts each message once, and agrees
with Claude Code's own `total_cost_usd` to the cent. Measured in § 6 of
`docs/verified-platform-behaviour.md`; `scripts/probes/transcript-shape.sh --live` re-derives it.

**What that means for you:** a ceiling stopped at a fraction of what it said. The same `task_usd`
or `basket_usd` now allows up to four times more real spend than it did. If you calibrated either
from a `/efficiency:run-report` figure, run one task on this release and calibrate again. The
shipped default `task_usd: 5.00` was never calibrated, and now means what it says.

### Added — economy or fast: the plan trades cost for time when the work is worth it

Routing decided *which* model does a task. The charter now also decides *how many at once*. Before
work starts, the main agent weighs the estimated serial duration against the width of the widest
wave of independent tasks:

- **economy** — short or barely parallelisable work stays in the main session, as before;
- **fast** — long work that splits into wide waves gets one subagent per task, the whole wave
  dispatched in one message, each on its own tier's model. It costs more; you wait for the
  longest task of each wave instead of the sum.

The choice is one line of the plan, so approving the plan approves the trade; outside a plan it is
written to the decision log. *"go fast"* / *"fai in fretta"* and *"save money"* / *"risparmia"*
override it, in any language.

- Task lines gain `files=` (what the task touches) and `after=` (what it waits for). Overlapping
  `files=` never share a wave. Old task lines keep working.
- The run file gains `mode:` and `mode_reason:`. A run file without `mode:` is economy.
- The policy gains a `parallel` block — `default_mode`, `min_wave`, `min_serial_minutes`,
  `max_agents`. A policy without it uses the defaults; `plan-run` proposes adding it.
  `max_agents: 1` opts out entirely.
- `run` executes fast mode wave by wave, one gate per wave. `run-report` reports spend per wave.
- `fanout`'s "never unasked" now covers only fanout asked for by name; fast mode chosen by the
  charter's test is not that.

The defaults — `min_wave: 2`, `min_serial_minutes: 2` — are measured, in § 20 of
`docs/verified-platform-behaviour.md` (`scripts/probes/parallel-crossover.sh`). On work that needs
turns, fast was already 47% faster and 43% cheaper at two items, because Haiku does the iterating
Sonnet would otherwise pay for; on fully specified work the main session writes everything in one
batch, and fast pays off only past eight items. So the serial estimate counts the waiting — test
runs, iterations, code to read — not the typing.

### Changed — the spend ceiling scales with the task's tier

The ceiling exists to stop a task that loops while looking productive; the saving comes from
routing, not from it. One flat figure either strangled critical work or let mechanical work loop
for a long time. `budget.tier_multiplier` — `mechanical: 0.5, standard: 1, sensitive: 2,
critical: 4` by default — now scales `task_usd` per task. A policy without the key gets those
defaults: in an existing project a critical task gets four times the room it had, a mechanical one
half, and standard tasks are unchanged. Multipliers are captured when a run starts and capped.

### Changed — the spend ceiling follows the wave in fast mode

The hook owns the window as before (rule 3), but in fast mode it is the **wave**: the sum of its
tasks' ceilings, closed only when every task of the wave is. The mode, the plan's `after=`,
`files=` and tiers, and `max_agents` are captured on first sight of the run, so editing any of
them mid-run cannot widen a ceiling. The hook records each finished wave's measured spend as
`wave_spend_micro_usd` in the run file. Economy runs behave as before. A run the hook had already
seen before you upgraded keeps its counters and the ceiling it was approved under; one it first
sees after the upgrade is captured under the new rules. The selftest grows from 102 to
139 checks.

### Changed — re-measured on Claude Code 2.1.303

Every section of `docs/verified-platform-behaviour.md` backed by a headless probe was re-run on
2.1.303, and the alias mapping in `hooks/lib/model-costs.json` re-confirmed. One cell moved: in
`dontAsk` mode a `Bash` write into `.claude/` went through once in two tries (§ 9). The layout does
not rest on it. The sections that need a person in the session (§§ 8, 10–13) were not re-run.

## [0.20.2] — 2026-10-18

No file a consumer receives has changed since 0.20.1: everything below is repo-internal. It is
released so that the tag matches the published work and the changelog has no unreleased entries.

### Changed — measurements go stale on a Claude Code upgrade, not only on the calendar

Every numbered section of `docs/verified-platform-behaviour.md` now ends with a `Verified:` line:
date, Claude Code version, and the probe that re-derives it or `manual`. The staleness check reads
only that line and compares the version with `claude --version`, locally and at no cost. After an
upgrade the gate goes amber for every probe-backed section measured on another version and prints
the probes to run. `manual` sections, and CI, where `claude` is absent, keep the 90-day calendar.
That closes the backlog item about running probes in CI without running them there.

The first run of it flagged §§ 1, 4 and 5. Re-run on 2.1.302 and unchanged, except a new `effort`
key in the `Stop` payload. `scripts/probes/stop-cap.sh` now prints the payload's keys, which is
what § 1 rests on and which it previously captured and threw away.

## [0.20.1] — 2026-10-18

### Changed — the alias mapping is re-measured on 2.1.302

`hooks/lib/model-costs.json` recorded what `haiku`, `sonnet` and `opus` resolve to on 2.1.296, so
the gate reported the mapping unverified on 2.1.302. `scripts/probes/model-ids.sh` re-run: the same
three ids, all priced. Only the version and date under `resolved` changed.

### Decided — two backlog items closed as limits, not as work

A release cannot be verified by the session that wrote it, because hooks, the charter and output
styles load at session start. Accepted rather than engineered around: CLAUDE.md rule 6 states it,
and `scripts/release.sh` now ends by saying a fresh session is the only check that a new rule is
followed.

The three skills that are hard to reach by description alone stay that way, with a reason each in
§ 14 of `docs/verified-platform-behaviour.md`: `fanout` is meant not to start unasked, `plan-run` is
reached 10/12, and the autopilot is carried by the `UserPromptSubmit` hook by design.

### Changed — every probe session is isolated from the developer's own settings

Until today only two of the headless probes passed `--setting-sources project,local`, so the rest
ran with whatever `~/.claude/settings.json` held — on the author's machine a personal output style
and an `autoMode` block. All thirteen sessions in ten probes now pass it, and
`scripts/lib/check-probe-flags.py` fails the gate on a `claude -p` that does not, at no cost: it
reads the probes, it runs nothing. Selftest extended, mutation-tested by stripping the flag from
`stop-cap.sh`.

Every probe was re-run on 2.1.302 isolated. §§ 2, 3, 7, 15, 16 and 17 of
`docs/verified-platform-behaviour.md` came back unchanged. § 9 moved in two `Bash` cells, both at
the control write rather than at `.claude/`, so the layout it decided stands.

§ 14 was re-run in two arms on the same day and version, isolated and not. The three skills that
were hard to reach rose together isolated, 21/36 against 13/36, and the arm with the developer's
settings reproduces the October table. A consistent direction rather than a proof, and recorded as
such. The same run found that a headless session can call `ScheduleWakeup` and outlive
`--max-turns` by half an hour, so `skill-auto-invoke.sh` now withholds it.

### Added — `efficiency:fanout` has been run

`scripts/probes/fanout.sh`, § 19. It is the first time the skill has run at all. Twice, four
independent items left in a single assistant message as four `implementer-fast` delegations, the gate
ran after the batch, and 4/4 tests were green, for about $0.12. With `gate: ""` the same request was
refused, with the skill's reason, in three sessions out of three. Batching beyond one batch is still
unmeasured.

## [0.20.0] — 2026-10-18

### Added — the status line shows the session, not only the backlog

A project's `statusLine` overrides the one in `~/.claude/settings.json`. So adopting the framework
replaced whatever bar the developer already had with one that showed only the backlog. On this
repo's own author that meant losing the context gauge they used to decide when to compact.

`hooks/statusline.py` now prints the session on its first line: model, folder, branch, how full the
context is, what the session has spent, its duration and the five-hour limit. The backlog stays on
the lines below and never shares a line with the session. On a narrow terminal the session line
drops its least useful parts first, and the context gauge is the last thing to go.

It still runs no subprocess. The branch is read from `.git/HEAD`, which covers worktrees and a
detached head. There is no marker for uncommitted changes, because `git status` would walk the whole
tree every second. A payload without session fields gets the backlog alone, exactly as before.
Five new selftest cases, four of them mutation-tested.

### Added — `Signals`, an opt-in reply format

`output-styles/signals.md`. A reply with more than one point opens with its result in one line, then
splits into short sections behind coloured markers: 🟢 outcome, 🔴 problem, 🟡 warning, 🟣 your call,
🔵 next step. The labels are written in the developer's language and the markers never change. The
🟣 section matters most, because a decision only the developer can make no longer sits in the middle
of a paragraph.

`/efficiency:init` offers it in one line, and only when no `outputStyle` is already set. It writes it
to `.claude/settings.local.json`, because a reply format is a personal preference and not a project
rule. The name must be `efficiency:Signals`: measured in § 18, the bare name falls back to the
default without a word.

### Repo-internal — probes and changelog

No consumer session behaves differently for any of the entries below. They change only `scripts/`,
`docs/` and `CHANGELOG.md`, and are filed here because this is the tag they ship in.

### Added — whether a plugin can ship an output style, measured

`scripts/probes/plugin-output-style.sh` and § 18. A throwaway plugin ships a style whose only
instruction is to end every reply with a canary token, and five cases select it in different ways.
Only the `<plugin>:<Name>` form works. The session's `init` event is not evidence: it echoes any
name, including one that does not exist.

### Fixed — the developer's own settings were reaching every probe session

`skill-auto-invoke.sh` claims to measure a skill description on its own. On the author's machine
every session it started also ran their personal output style. This showed in the `init` events, and
in replies written in Italian to English requests. The probe now runs with
`--setting-sources project,local`, and § 18 measures that the flag keeps the style out. The other
headless probes have the same exposure and are filed in the backlog: changing an instrument without
re-running what it measured would leave the numbers in the docs without a probe behind them.

### Changed — the auto-invocation probe runs a rolling queue

Repo-internal: `scripts/probes/skill-auto-invoke.sh` only.

It started four sessions and waited for all four, so every batch cost as much as its slowest member
while three workers idled. A new session now starts as soon as one finishes. `wait -n` would do this
directly, but macOS ships bash 3.2, so the probe counts running jobs instead. It also prints its
wall-clock time, which nothing measured before. A full run of 48 Haiku sessions on 2.1.302 now takes
**242 s**. The batched version took about eleven minutes, though that figure was never recorded
precisely. The hit rates are still within a trial of § 14's, so the queue changed how long the probe
takes and not what it measures.

### Fixed — `[0.12.0]` now says it was never released on its own

Repo-internal: `CHANGELOG.md` only.

The changelog has an entry for 0.12.0, but `VERSION` never held that number and git has no tag for
it, so the changelog and the tag list looked inconsistent. A note under the entry now explains this.
Creating a tag after the fact would have made things worse: there is no commit where `VERSION` reads
0.12.0, so `check-release-tag.py` would reject that tag as misplaced.

### Fixed — `[Unreleased]` described work consumers already had

Repo-internal: `scripts/`, `CHANGELOG.md` and `CLAUDE.md` only.

The section had no definition, only a habit. Rule 6 asks for a bump when a **shipped** artefact
changes, so repo-internal work — the gate, the probes, the docs — correctly does not bump. It was
filed under `[Unreleased]` and nothing ever moved it out, because nothing was responsible for moving
it. By 0.19.0 three of that section's four entries were already inside the tag `origin` was serving:
the changelog called pending what consumers had had for a release.

The three are now filed under `[0.19.0]`, under a heading that says why they are there. That is the
tidying, and on its own it would last about a week — the next repo-internal commit followed by a
release puts it straight back, unnoticed. The same shape as the six releases that were announced and
never pushed: a step that exists only in someone's head is a step that is skipped.

So the section gets one checkable meaning — **committed, and not yet inside any tag** — and
`scripts/lib/check-changelog.py` enforces it from the one place it cannot be skipped:
`scripts/release.sh` refuses to cut a tag while `[Unreleased]` has entries. Cutting a release is now
what forces them to be filed under the version they ship in.

Deliberately not a gate check. Between releases a populated `[Unreleased]` is exactly right, and a
gate red on it would be red for most of this repo's life — the kind of red people learn to skip past.
What `scripts/qa.sh` runs is the selftest, which is the part that rots: a guard nobody exercises
until release day is a guard discovered broken on release day.

Five selftest cases, three mutation-tested. The case that earned its place is the one asserting
silence: a check that counted any text under the heading would refuse every release from the moment
the section documented itself — a guard whose first act is to block the thing it was built to protect.

### Added — the coexistence measurement had no probe, for five weeks

Repo-internal: `scripts/probes/` and `docs/` only, so no consumer session behaves differently.

Two claims in `docs/verified-platform-behaviour.md` rested on a single run from 2026-09-05
(`dfa61e0`) — that a project's own `Stop` hook and the autopilot are each invoked on every turn, and
that the platform's cap counts blocked **turns** rather than blocks, so two hooks blocking together
consume one of the eight occasions instead of two. That commit changed `CHANGELOG.md` and the
document. It committed no probe. Rule 1 says a number nobody can re-derive becomes folklore at the
next release; this one had five weeks and a state rewrite to do it in.

The rewrite is why it mattered. The counters moved out of the run file and into
`.efficiency/autopilot.json`, and a neighbouring hook firing on the same event could plausibly have
double-counted the budget. Worse, § 3's margin — guard 4 stops a stalled run at block 6, two inside
the platform's 8 — was measured with **one** hook registered. If the cap had started counting blocks,
an adopter with their own `Stop` hook would lose that margin and the platform would stop their run
first, silently.

`scripts/probes/stop-coexistence.sh` is the missing probe, in two modes: `cap` reproduces the
September setup with two stand-in hooks, and `autopilot` drives the **shipped** hook against an
unfinishable run with a project quality-gate hook blocking beside it on every turn.

Nothing had changed, which is the honest and the expected outcome — the deliverable is that it can
now be re-derived in two minutes and a cent. On 2.1.296: 9 invocations each in `cap` mode, matching
September; 10 / 10 in lockstep in `autopilot` mode; guard 4 still firing at block 6 with a neighbour
present; and `continuations_used` advancing 1, 2, 3, 4, 5 — once per turn, not twice.

Two things the September run did not look at, now recorded in § 2:

- **Both block reasons reach the model and both are acted on.** The neighbour's reason asked for one
  observable act and got it on 9 of 10 turns, while the run went on being worked and guard 4 counted
  to exactly 5. A project's hook does not displace the instruction the autopilot depends on.
- **Stopping a run does not end a session.** After guard 4 stopped the run the autopilot stood down
  — `status: BLOCKED`, counter frozen — and the session carried on four more turns because the
  neighbour kept blocking, ending on `--max-turns` rather than on the platform's cap, since the
  neighbour's instruction was a tool call and any tool call resets that counter. This is the
  neighbour's loop and not the autopilot's: a hook cannot un-block another hook, and trying would be
  the wedging rule 2 forbids. But `status: BLOCKED` in the run file does not mean the session has
  stopped, and that was nowhere written down.

Also corrected: § 3's two-hook row sat under a 2026-10-10 provenance line that covered the stall and
read modes only, so a September figure was reading as a fresh one. It now carries its own date, and
§ 4's blocking contract is confirmed on 2.1.296 by the one evidence that actually shows a `reason`
arrived — the model acting on it — rather than inferring it from the turn continuing.

## [0.19.0] — 2026-10-11

### Added — the spend ceiling now holds inside the turn, not only at its end

The ceiling was read exactly once per turn, as the turn ended, because `Stop` was the only event
this framework knew it could refuse from. A turn has no length limit. So the one guard that stands
between an unattended run and real money was absent for precisely the interval in which it can be
exceeded, and the README called that a limit — which flattered it: a ceiling checked only after the
spending is a record, not a ceiling.

`hooks/autopilot-pretool.py` is the other half. It runs on `PreToolUse` and refuses tool calls once
the ceiling is crossed, so the spending stops where it happens. It delivers no verdict: the `Stop`
hook still stops the run at the boundary, with the reason a human reads, exactly as before. One
guard, two halves — the refusal and the verdict.

Three platform facts were measured before any of it was written, because none is documented and each
one could have ended the idea (`docs/verified-platform-behaviour.md` § 17, three new probes):

- **the transcript is written as the turn runs**, so spend is measurable mid-turn with the meter
  that already exists. A reading trails by one assistant message — the one that issued the call
  being refused has not been written yet — so the ceiling is always a little late and never early.
- **a `PreToolUse` denial is honoured**, and the turn then ends by itself. Measured: two permitted
  calls ran, the third did not, and the model stopped after one further attempt and reported what it
  had finished, quoting the ceiling back.
- **a subagent's own tool calls reach the parent's hook**, carrying the parent's `transcript_path`.
  The expensive half of a routed run is therefore covered with no special handling, and a subagent's
  call can be refused rather than only the delegation that launched it.

Two deliberate design choices, both of which read as violations until the reason is stated:

- **It fails open, where the `Stop` hook fails closed.** Rule 2 says an unmeasured ceiling is not a
  ceiling, and it also says a hook must not stand between a developer and their work. Stopping a run
  at a boundary still ends the turn; refusing every tool call mid-turn leaves a session in which
  nothing works. So when the meter is blind here the call is permitted, and the `Stop` hook stops the
  run at the boundary as it always has. Nothing that was enforced before is enforced less.
- **It writes no counter.** It reads the ceiling the `Stop` hook captured and never writes
  `.efficiency/autopilot.json` — a `PreToolUse` hook runs concurrently with itself, and a careless
  write would clobber the counters the other hook owns. Its own throttle cache lives elsewhere, and
  the worst a corrupt one can do is cost a redundant measurement or postpone one by seconds.

It costs what starting `python3` costs on a project with no run — one `stat` and nothing more. On an
active run the measurement is linear in the size of the session, about 25 ms per megabyte, so the
last reading is reused for a few seconds rather than re-parsing a growing transcript in front of
every action. That window is the real resolution of the ceiling, and the README says so in place of
the limit it replaces.

Ten selftest cases, five mutation-tested: the refusal never firing, the ceiling being read from the
run file the model writes, a cache dated in the future being believed, the first turn of a run left
unbounded, and the guard writing to the counters it must only read.

### Repo-internal — gate and release machinery

No consumer session behaves differently for any of the three below: between them they change
`scripts/`, `docs/`, `CLAUDE.md` and `README.md`, and nothing a consumer receives. They are filed
here rather than under `[Unreleased]` because this is the tag they shipped in — `VERSION` did not
move for them, so nothing ever moved them out of `[Unreleased]`, and for one release the changelog
described as pending what `origin` was already serving.

### Fixed — the install check validated a disk no consumer has

`scripts/check-install.sh` validates the whole chain — policy, enablement,
install, hooks, status line — against the plugin **as it sits on the developer's
disk**. A consumer never sees that disk. They resolve the `ref` in
`marketplace.json` and receive the tree at that tag, and nothing compared the
two. The gate could be green on a plugin that, as published, was missing a file.

The failure that opens is the one this repo keeps meeting: silence. A shipped
file that is untracked or gitignored works perfectly in development and is
simply absent at the tag. Claude Code runs the hooks it finds; the missing one
does not error, does not warn, and leaves no trace.

`scripts/lib/check-published-tree.py` asks three questions about trees rather
than about files on disk:

- **is everything we ship committed?** Every file under the shipped roots that
  exists on disk must exist in `HEAD` — checked against `HEAD` and not only
  against the tag, so the answer arrives at the commit that introduces the
  problem rather than one release later.
- **is the published tree wired to itself?** Every `${CLAUDE_PLUGIN_ROOT}/…`
  path named in that tree's own `hooks/hooks.json` must exist *in that tree*.
- **does it know its own version?** The `plugin.json` inside the tag must say
  what the tag says.

`--remote` adds the fourth, which `scripts/release.sh` now runs after pushing:
the tag object `origin` serves must be the one that was validated. A force-pushed
tag is the one way a ref can resolve for a consumer and still be something nobody
checked.

Four selftest cases, the three red ones mutation-tested. The fourth — the case
where nothing is wrong — earned its place immediately: the first draft scanned
`hooks.json` as raw text and read the backslash of an escaped `\"` as part of the
path, so all three hooks reported missing. A guard inventing three failures
rather than finding one, caught by the only case that asserts silence.

### Fixed — six releases were announced and never actually released

What this one changes is whether a release reaches anyone at all.

Rule 6 said to bump `VERSION`, `plugin.json` and `CHANGELOG.md` in the same commit, and stopped
there. So that is exactly what happened, six times: **0.14.0 through 0.18.1 were bumped, announced
and committed, and not one of them was ever tagged or pushed.** Consumers resolve a `ref`, so
`origin` went on serving 0.13.0 while the changelog described work nobody could install. No script
in the repo had ever run `git tag`; the step existed only in someone's head, and a step that lives
only in someone's head is a step that gets skipped.

The gate was green throughout, and the reason is the interesting part. Its version section compared
five things — `VERSION`, `plugin.json`, the marketplace `ref`, the marketplace `version` field, the
changelog heading — **all five of which live in the working tree**. They can agree perfectly with
each other while saying nothing about whether the release exists. That is rule 1 turned inward: a
load-bearing claim about the outside world, validated only against a copy of itself.

- **`scripts/lib/check-release-tag.py`** asks git instead of JSON. Every version `VERSION` has ever
  held must have a tag, pointing at a tree whose `VERSION` agrees, and an ancestor of `HEAD` — a tag
  on a detached experiment is worse than a missing one, because it resolves and ships the wrong
  tree. The version currently in flight is exempt and reported amber: the commit that bumps to X
  cannot already carry a tag pointing at itself. `--remote` additionally asks `origin` whether the
  tag was pushed, which is the half that actually failed here; it needs the network, so the gate
  stays offline-runnable and `release.sh` passes it.
- **`scripts/release.sh`** is now the only supported way to cut a release: refuse a dirty tree, run
  the gate, cut the annotated tag, push the branch *then* the tag, and verify against `origin` that
  the ref a consumer resolves actually resolves.
- **Rule 6 gained its second half**, and the README lost a guarantee it was not making.
- The six missing tags are **backfilled** at their release commits, dated to those commits and
  saying in the tag message that they were cut retroactively.

Four selftest cases; the missing-tag and misplaced-tag cases were mutation-tested against the
restored defect.

### Fixed — the alias-to-id mapping expired on the wrong clock

The framework routes by alias and the meter prices by id, and the gate holds the two together by
checking a mapping the probe measured. That mapping was aged on a 90-day calendar — but what
falsifies it is a **Claude Code release**, not the passage of time. An upgrade that moved what
`haiku` resolves to would have left the gate green for up to three months while every run routed
there was measured at the fallback rate.

`scripts/lib/check-priced-models.py` now reads `claude --version` — a local subprocess, no session,
no network, so it still runs anywhere the rest of the gate does — and compares it with
`resolved.claude_code_version`. A mismatch reports the mapping **unverified** rather than wrong:
exit 3, which `scripts/qa.sh` already renders as a skip. Amber and not red, because a release *can*
move an alias without certainly having done so, and a gate that goes red on every upgrade is one
people learn to skip. Where `claude` is absent — CI — the comparison is skipped and the output says
so, rather than passing silently. The calendar stays behind it, for a mapping that moves server-side
under a client that never did.

## [0.18.2] — 2026-10-10

### Fixed — the spend ceiling could be reopened by the model, one line at a time

0.18.1 took `current_task` out of the anti-stall guard and deliberately left it in the spend window,
where following the task is what the window is *for*. That was the wrong call, and the reason is the
same one: the window opened afresh whenever `current_task` changed, and `current_task` is a line of
frontmatter the model writes — on the instruction of the block reason itself.

So the ceiling the plan calls "per task" was really "per edit of one line". A model alternating
between two open tasks — the confusion already measured for guard 4 — restarted the window on every
block, and every turn before the restart then fell outside it and was measured as nothing. This is
the one guard that is deliberately fail-closed, the only one that stands between an unattended run
and real money, and it had a reset the model was being told to press.

The window now opens on the **set of open tasks changing** — the same signature as the stall guard,
computed once and used by both. A task closing is the only progress signal the model cannot send
without making progress. The cost is that the window also holds the tail of the turn in which the
previous task closed: a ceiling that charges slightly too much, which is the safe direction for a
ceiling.

### Fixed — a run file could declare a spend window that never contained anything

The same guard, two lines above, and found while fixing the first. The hook cannot see a run before
the first turn boundary, so the first window's start comes from `task_started_at` in the run file —
frontmatter again. A date in the *future* costs nothing to write and leaves the window empty for the
rest of the run: spend measures 0 every time, the ceiling never fires, and nothing says so. Rule 2
says an unmeasured ceiling is not a ceiling; this was worse, because it measured and reported zero.

A declared start is now accepted only if it parses and is not ahead of now; anything else falls back
to the hook's own clock. A date in the *past* is still taken as written — it widens the window and
charges the task with more than its own spend, which is wrong in the safe direction, and it is also
the honest case: the run really did begin before the hook first saw it.

Four selftest cases, each mutation-tested against the restored defect. § 3 of
`docs/verified-platform-behaviour.md` records the first.

## [0.18.1] — 2026-10-10

### Fixed — the anti-stall guard hung off a field the model writes

The autopilot stops a run that has stopped advancing. It decided "advancing" from two things: the
number of open tasks, and `current_task` — which the model writes, and which the block reason
*explicitly instructs it to write* when a task is done.

So a model that moved `current_task` without closing anything reset the guard on every single block.
Not evasion, just confusion between two open tasks; the effect is the same either way. Measured at
12 consecutive blocks with no task closed and no stop, bounded only by `continuations_max` forty
blocks away. CLAUDE.md rule 3 says nothing the model can edit may extend a run, and this was the
counter-example.

Progress is now one thing: **the set of open tasks changing**. `current_task` stays in the reason,
because it is what makes the message readable, and is out of the condition, because it is not a
signal the model can be trusted to send about itself.

### Measured — which anti-stall guard fires first

Two mechanisms watch the same `Stop` event and neither knows about the other. The platform honours
8 consecutive blocks without progress and overrides the 9th, silently. This framework's guard stops
after 5 continuations that closed no task. Only the one that fires first produces a reason anyone
reads — and until now, which one that was had never been tested.

It is ours, at **block 6**, with two blocks of margin. Measured both ways: `hooks/selftest.py` now
asserts the block number rather than just the outcome, and the new `scripts/probes/stall-ordering.sh`
drives the shipped hook through a real Haiku session on a run that cannot be finished, which stopped
at block 6 with the framework's reason — the same number. Recorded in § 3 of
`docs/verified-platform-behaviour.md` with both methods.

The margin is the finding: raise `STALL_STOP` past 7 and a stalled run still stops, but the platform
gets there first and stops it without saying why.

## [0.18.0] — 2026-10-10

### Fixed — the cheap model was unpriced, so the cheap model was never cheap

`haiku` resolves to `claude-haiku-5-5`, measured. The cost table did not hold it, so every run that
routed there was priced at the fallback — deliberately the most expensive row, because an unknown
model must never quietly raise a ceiling. Safe for a guard, backwards for a report: the model the
framework recommends *because* it is cheap was the one being billed at top-tier rates.

It is priced now, and it is the first model where one id is not one price. Claude Haiku 5.5 charges
by prompt length — about 5× over 100,000 prompt tokens, on every line, each request on its own. A
model may carry a second rate card under `long_prompt`, and `hooks/lib/spend.py` picks per message.
The threshold counts every input token of the request, **cache reads included**: on a Claude Code
turn `input_tokens` is a handful and the rest of the prompt is a cache read, so counting only
`input_tokens` would under-report a long turn fivefold.

### Fixed — two cache-read prices, wrong since they were written

`claude-mythos-5-1` was priced at $1.00 per million cache-read tokens where it is $0.25, and
`claude-sonnet-5-5` at $0.20 where it is $0.10. Both had been written as 0.1× input, which is the
usual ratio and wrong for those two models.

Found by re-reading the pricing page rather than by any check, and that is not fixable: cache reads
have no single ratio (0.1× on most models, 0.05× on Opus 5.5 and Sonnet 5.5, 0.025× on Fable 5.1 and
Mythos 5.1), so a wrong one is perfectly self-consistent. The `verified` date and its staleness
warning are the only guard this class of error has, which is now written down beside the prices.

### Added — the gate can tell the table is missing the models in use

The framework routes by **alias**; the meter prices by **id**; Claude Code decides what an alias
means, and nothing in the plugin changes when that answer moves a generation. Section 2 of the gate
compared the table with itself and was green throughout the failure above.

- `scripts/probes/model-ids.sh` resolves each alias with one near-empty session, reading the id out
  of the `stream-json` init event, and says which are unpriced. It reads the alias list from
  `agents/*.md` and `templates/efficiency.md`, so a new agent is covered the day it lands.
- The mapping it measures is recorded in `hooks/lib/model-costs.json` under `resolved`, beside the
  prices it selects.
- `scripts/lib/check-priced-models.py` is the free half: every routed alias has a measured id, every
  measured id has a price, and the mapping is not older than 90 days.

### Fixed — the marketplace catalogue had been declaring 0.13.0 since 0.13.0

`marketplace.json` carries the version twice: as the `ref` consumers pin, and as a field beside the
description. Only the ref was checked, so the field sat four releases behind. Corrected, and the gate
now reads both copies.

### Measured

`docs/verified-platform-behaviour.md` § 16 — what `haiku`, `sonnet` and `opus` resolved to on
2.1.296, why nothing in the repo could have noticed, and which half of the check has to stay a probe
because resolving an alias costs money.

## [0.17.0] — 2026-10-10

### Fixed — a run file with no ceilings had no ceilings, and said nothing

The spend guard only executed when `spend_max > 0`. A run file that never named
`task_spend_max_micro_usd` therefore skipped the guard **and the fail-closed branch inside it** —
the one that exists because rule 2 of this project says an unmeasured ceiling is not a ceiling. Same
for `continuations_max`. The run went ahead unbounded, in silence, and the only symptom arrived
minutes later and somewhere else: a report that could not say what anything had cost.

Measured on a real run, which executed three tasks that way.

The fix turns on a distinction the code never drew: **absent is not zero**.

- **A ceiling that was never written stops the run**, with a reason naming the missing key and
  pointing at `/efficiency:plan-run`, which writes both from the policy's `budget`. This is the same
  doctrine as refusing to start without a gate.
- **A ceiling someone wrote as `0` is honoured** — it is a decision, and a developer approved the
  plan that contains it — **but it is announced on every continuation**: *"Running with no spend
  ceiling — set in the run file as 0. Nothing will stop this run on that count."*

A model that rewrites the frontmatter and drops the keys it does not recognise now stops the run
rather than continuing without limits. Deleting your own ceiling is the most complete way of
extending a run, so it is the last thing that may pass quietly.

**If a run stops on this**, the run file predates this version or was written by hand. Re-plan with
`/efficiency:plan-run`; nothing in the policy changes.

Three selftest cases, each confirmed to fail with the guard removed. The existing case that proved a
frontmatter rewrite cannot reset the stall counter was superseded rather than deleted — it now
asserts both the old protection and the stronger new one.

The guard list is stated in two places, `README.md` and the hook's own header, and both were updated.

## [0.16.0] — 2026-10-10

### Fixed — a quoted gate never ran, and the framework read that as failing tests

`gate: "pytest -q"` is the form `templates/efficiency.md` ships. The run file is parsed by hand, and
that parser kept the quotes, so the shell received a command whose *name* was the whole quoted
string. A missing command exits 127, which is indistinguishable from a suite that failed — so the run
did not report an unrunnable gate. It reported a red one, and spent its repair attempts fixing code
that was never broken.

Found by running a real run and reading its log, not by review. One layer of matching quotes is now
stripped, and two selftest cases hold it: the passing case uses a gate **with arguments**, because
`sh -c '"true"'` succeeds — the shell strips quotes around a single word itself, so a one-word gate
cannot detect the defect at all. The first version of the test used `"true"` and passed with the bug
fully present.

### Fixed — the cheap model was being priced as the most expensive one

A real run routed to `claude-sonnet-5-5`, `claude-haiku-5-5` and `claude-opus-5-5`. **None was in the
cost table.** All three were charged at the fallback, which is deliberately the most expensive row so
that an unknown model can never quietly raise a ceiling — safe for a guard, backwards for a report.
A Haiku subagent priced at top-tier rates reads as about five times what it cost, which erases the
exact saving routing exists to demonstrate.

`claude-opus-5-5` and `claude-sonnet-5-5` are now priced from the `claude-api` skill's table. More
importantly the fallback is no longer silent: `hooks/lib/spend.py` returns the ids it could not
price, the hook writes them to a new `task_spend_unpriced_models` key, and `/efficiency:run-report`
must say so before showing any spend table. `claude-haiku-5-5` is still unpriced, because this repo's
source does not list it and inventing a number to make the figure look finished is the thing the
measurement discipline exists to prevent.

### Added — routing has been watched working

`scripts/probes/run-routing.sh` drives a real run end to end and reads which `Task` calls it made.
Measured: `implementer-fast` → `reviewer` → `implementer-fast`, three tasks closed, gate green,
`run-report` opening with `DONE`. The framework's headline claim is no longer only a design.

Section 15 of `docs/verified-platform-behaviour.md` has the method, the numbers and why the dollar
figure from that run is an upper bound rather than a cost.

## [0.15.0] — 2026-10-10

### Added — the headline assumption, measured at last: skills are reached by what they do

The framework's premise is that a developer never has to remember a command name. That had been seen
work once, for one skill, and assumed for the other six.

`scripts/probes/skill-auto-invoke.sh` measures it: seven skills, a plain request in English and in
Italian, three trials each, 48 headless sessions in a scaffolded project. It reads the `Skill` call
the model chose, and two negative controls check the opposite failure.

| skill | English | Italian |
|---|---|---|
| `backlog`, `init`, `run`, `run-report` | 3/3 | 3/3 |
| `plan-run` | 1/3 | 2/3 |
| `fanout` | **0/3** | 2/3 |
| `autopilot` | **0/3** | **0/3** |

No skill was ever chosen in place of another, and neither control ever fired.

**Naming the trigger phrases turns out to be necessary, not sufficient.** All seven descriptions do
it, in both languages, since 0.14.0. The four reached every time ask for something the model has no
other way to do. The three that are missed ask for something it will simply do instead — the
transcripts show it finishing the TODO list rather than arming the autopilot, adding four docstrings
in sequence rather than fanning out, drafting the plan rather than invoking the planner.

The autopilot's 0/6 is not its production number: a real session gets a `UserPromptSubmit` line
naming it, and that hook never fires under `-p`. Which also means the framework's most important
skill is currently carried by a hook rather than by its own description. Filed.

### Added — two guards for the thing this repo keeps getting wrong: knowing what is still true

**`scripts/lib/check-measurement-age.py`.** `docs/verified-platform-behaviour.md` promises every
entry carries its date, its version and its method. Eight of thirteen carried none, which is how § 7
stayed wrong for a month. Undated now fails the gate; older than 90 days reports as a skip, the way
the price table already does. All eight have been backfilled with provenance read out of the git
history rather than guessed — and § 10, whose version the history cannot settle, says so.

**`scripts/lib/check-probe-flags.py`.** `--max-turns` left `claude --help` on 2.1.296 while staying
accepted, and four probes bound themselves with it. The guard reads the flags out of the probes
themselves and checks each against the installed `claude`, free and with no API call.

Both ship with a `--selftest` that `scripts/qa.sh` runs before the check itself.

## [0.14.0] — 2026-10-10

### Fixed — `.claude/` is not refused, it is refused in two permission modes out of four

Section 9 of `docs/verified-platform-behaviour.md` said Claude Code refuses every write into
`.claude/`. It was measured once, under `acceptEdits`, and stated as a blanket rule. A later session
on 2.1.296 wrote `.claude/settings.json` repeatedly without a refusal — the exact opposite — and the
contradiction sat in the backlog as an unexplained anomaly.

`scripts/probes/dot-claude-writes.sh` settles it. Twelve headless sessions, four permission modes by
three tools, each asked to write into the project root first and `.claude/` second so the root write
is a control:

| permission mode | `Write` | `Edit` | `Bash` |
|---|---|---|---|
| `acceptEdits` | refused | refused | refused |
| `dontAsk` | refused | refused | refused |
| `auto` | allowed | allowed | allowed |
| `bypassPermissions` | allowed | allowed | allowed |

Both observations were right. The variable nobody controlled for was the **permission mode**, and the
tool turns out not to matter at all.

**The layout does not change.** `.efficiency/` at the project root stays, because a plugin cannot know
which mode a consumer runs in and a layout that works in half of them breaks for half its users with
no diagnostic.

**The advice changes.** `/efficiency:init` could never install the permission fence, and reported that
as a graceful degradation — which reads as a broken framework. It now tries the write and, when it is
refused, says which constraint it hit: the snippet to paste, *and* that re-running in `auto` mode
installs it without the paste.

### Added — the gate now catches a skill that can never be auto-invoked

A skill's description is the entire input to the model's decision to invoke it. One that says what the
skill does but never the words a developer would actually say fails in the way nobody notices: it
simply never fires, and the session does the work the long way round.

`scripts/lib/check-skill-triggers.py` requires each description to carry a "use when" clause, at least
two quoted trigger phrases, and a length that can hold both. It ships with its own `--selftest`, which
`scripts/qa.sh` runs first — a trigger check nobody has watched reject a vague description is worth
exactly as much as no check at all.

It caught **five of the seven shipped skills**. `fanout`, `init`, `plan-run`, `run` and `run-report`
now name their triggers the way `autopilot` already did, in English and Italian — so a plain request
can reach them.

Whether quoted phrases actually change how often a skill fires is a house rule, not a measurement.
Confirming it is in the backlog.

## [0.13.0] — 2026-10-10

### Added — documents get converted once, and the reason is not the one you would assume

A session handed a PDF reads it as page images. Measured on 2.1.296 with the new
`scripts/probes/pdf-token-cost.sh`, which builds a five-page document whose last page holds seven
lines on an otherwise empty sheet:

| What was read | Tokens | Per page |
|---|---|---|
| The PDF, `pages="1-5"` | 6,402 | **1,280** |
| The last page alone — seven lines | 1,390 | **1,390** |
| The same five pages as text | 5,838 | 1,168 |

**The near-empty page cost more than the average full one.** Each page becomes an image of fixed
size, so the bill follows the page count and never looks at the content.

And the comfortable conclusion is wrong: converting that dense document to text saved **9%**, not an
order of magnitude. At ~3 characters per token the break-even is around 3,500 characters a page —
roughly a page of margin-to-margin prose. What converting actually buys is that text is
**addressable**: done once, to a file, forty pages that would cost ~52,000 tokens to look through
become one `grep` and one forty-line slice. The framework says that, rather than the easier claim.

- **`AUTONOMY-CHARTER.md`** carries the rule: convert once to a file, then read the slice;
  `pdftotext` when plain text is enough, `docling` when tables and figures matter, `marker_single`
  for the complex and image-heavy cases where docling comes out visibly wrong — and **read the page
  image when the layout is the content**, a scan or a signature, where converting is strictly worse.
- **`hooks/detect-tools.sh`** recognises `docling`, `marker_single`, `marker`, `mineru` and
  `markitdown`, so a converter that is already installed stops being invisible.
- **`/efficiency:init` raises the absence by name in every project**, not only document-shaped ones,
  and offers both tools: docling for everyday documents, marker for the hard ones. It checks the
  interpreter first, **because `pip` will not** — both need Python 3.10+, and on 3.9 the install does
  not fail, it silently resolves to the last release that still supported it (`pip3 download docling
  --no-deps` returns `docling-2.69.1`, verified).
- **`scripts/probes/pdf-token-cost.sh`** and **§ 13 of `docs/verified-platform-behaviour.md`** record
  the measurement and how to take it again.

### Fixed — two instructions that named something the reader cannot reach

- The charter told sessions to re-run `hooks/detect-tools.sh` after installing a tool. That script
  lives in the plugin, and **nothing outside the project is reachable from a session** — the same
  defect fixed for skills in 0.11.0, left behind in the one sentence that most needed it, and now
  about to be followed much more often. It now says to delete `.efficiency/tools.md`, which the
  `SessionStart` hook rewrites.
- The README still credited `init` with running the detection. The hook has done it since 0.11.0.

## [0.12.0] — 2026-10-10

> **Never released on its own.** `VERSION` went from 0.11.0 straight to 0.13.0 in `0b5e8be`, which
> shipped this entry and 0.13.0's together, so there is no `v0.12.0` tag and none is missing. To get
> this work, pin `v0.13.0` or later.

### Added — the backlog is now permanently visible, not announced once

A backlog announced at session start is gone by the third reply. Measured on this repo: the
`SessionStart` injection had grown to **18 KB**, the harness truncated it to a 2 KB preview, and the
part that survived instructed the session to mention the backlog *once, in no more than two lines*.
Work deliberately deferred was therefore visible for one reply out of a session.

A **status line** fixes exactly that, and nothing else fixes it: it is the only surface in Claude
Code re-rendered under the prompt on every conversation update.

```text
⚠ backlog: 12 open · oldest 2026-10-10 · +9 more · /efficiency:backlog
  1. /efficiency:init cannot write the permission fence
  2. The session that builds a release can never run it
  3. Model routing has never been observed working
```

- **`hooks/statusline.py`** — the count, the oldest date, and the top three entries cut to their
  headline. One file read per render, because it is re-run every second or so.
- **`hooks/session-start.py` deploys it** to `.efficiency/statusline.py` and refreshes it whenever
  the plugin changes. The status line command is **not** given `CLAUDE_PLUGIN_ROOT` — measured — so
  it cannot name the plugin, and a plugin's install path is not stable enough to hard-code.
- **`/efficiency:init` offers it**, never installs it over an existing `statusLine`, and
  `statusline: off` in the policy frontmatter ends the subject permanently.
- **`scripts/check-install.sh`** reports a half-wired status line as a problem: a settings file that
  names a script that is not there paints a blank line, and a blank line is how this framework fails
  worst — silently, looking fine.
- **Twelve selftest cases**, including the ones that prove it stays quiet: no policy, no line at all;
  an existing status line is never mentioned; the opt-out silences the offer; a corrupt backlog
  cannot take it down.

### Measured — `docs/verified-platform-behaviour.md` § 12, the status line

New probe, `scripts/probes/statusline.sh`. Three results decided the design and all three would have
been guessed wrong: **every line printed is rendered** (not just the first), **`CLAUDE_PLUGIN_ROOT`
is absent** from its environment while `CLAUDE_PROJECT_DIR` and `COLUMNS` are present, and **a
settings change is live without restarting the session** — unlike a hook, which is bound at session
start. Its payload also carries `cost.total_cost_usd`, `rate_limits` and `context_window`; none of
it is used, because a status line that says four things says nothing.

### Noted — § 9 may have expired, and is not being rewritten on one observation

"Claude Code refuses writes into `.claude/`" did not reproduce on 2.1.296: this session wrote
`.claude/settings.json` through `Bash` repeatedly, unrefused. Recorded as an **anomaly** under § 9
and filed in the backlog, because it was one session in one permission mode and that claim decides
the framework's whole file layout. There is still no probe for it; writing one is the backlog entry.

## [0.11.0] — 2026-10-10

### Fixed — every skill instruction that pointed into the plugin was unfollowable

Running `/efficiency:init` in a genuinely fresh project for the first time, it stopped and said so:
it could not read the policy template, because **nothing outside the project a session is working in
is reachable from that session** — `Read` asks for a permission that is not granted, `Bash` is
blocked — and the model is never told `CLAUDE_PLUGIN_ROOT` either. Both measured.

Seven instructions across `init` and `run-report` named that path. None of them could be followed by
anyone. The first thing a new adopter does did not work.

The rule the fix follows: **anything the model needs must be inside the project, put there by a
hook** — hooks have neither limitation.

- **The tool inventory writes itself.** `SessionStart` runs the detection when `.efficiency/tools.md`
  is missing or older than a week. No adopter step, and it cannot go stale unnoticed.
- **`init` carries the policy and backlog skeletons inline**, so it writes them without reading
  anything.
- **The per-model spend split is written into the run file** by the autopilot, as
  `task_spend_by_model`, because `run-report` cannot execute `spend.py` any more than `init` could
  read a template.
- **`SessionStart` publishes the plugin's path** with a plain statement that the session cannot read
  it — so the two operator commands can be handed to the developer, who can.

### Also found

`claude plugin marketplace remove` **rewrites project settings**, including committed ones. Removing
the marketplace emptied `enabledPlugins` from this repo's tracked `.claude/settings.json` and left an
unexplained `git diff`. Worth knowing before anyone does it on a shared repository.

**62 selftest checks, 10 validator checks, 0 failed.**

## [0.10.0] — 2026-10-10

Found by testing the previous release's own feature rather than trusting it.

### Verified — the inert-install detection works

A project left in the pre-0.4.0 state, opened as a real session: the first thing the model read was
`# ⚠ This project's efficiency framework is INERT after an upgrade`, and it could quote it back. The
silent failure that cost two misdiagnoses now announces itself.

### Fixed — enabling a plugin takes two halves

While building that test, three sessions failed to load the plugin from a `.claude/settings.json`
written by hand — byte-identical to what `claude plugin install --scope project` produces. Isolated
by removing each half in turn:

| `enabledPlugins` | registry entry | loads? |
|---|---|---|
| yes | yes | **yes** |
| yes | no | no |
| no | yes | no |

**Both are required.** The install command also records an entry in
`~/.claude/plugins/installed_plugins.json`, and that entry is what makes the difference.

Three things were wrong because of it:

- **The README promised team adoption that does not work.** "Commit `enabledPlugins` and a colleague
  who clones gets it" is false — they each run `marketplace add` and `plugin install`. Read as design
  this is right, and the README now says why: the committed setting is the project's *intent*, the
  local install is that machine's *consent*, and a repository able to enable a hook-running plugin by
  itself would run code the moment you cloned it.
- **`check_enabled.py` reported enabled from settings alone**, so the validator would have called a
  project conformant where the plugin does not load — the exact bug class it exists to catch, inside
  itself. It now requires both halves and reports each missing one separately, because the fixes
  differ.
- **The validator's own tests enabled the plugin by writing settings only**, so every "correct
  install" case was passing on a false premise. The fixture writes both now, against a registry
  fixture reached through `EFFICIENCY_REGISTRY` — a test that mutated the machine's real plugin state
  would be one nobody dares run twice.

**10 validator checks, 59 selftest checks, 0 failed.**

## [0.9.0] — 2026-10-10

### Changed — the validator now checks the chain, not the files

0.8.0 shipped `check-install.sh`, and re-reading it against the question *"does this install actually
work?"* it did not answer it: it inspected the project's own files and never asked whether the plugin
was reachable at all. Given a project with a perfect `.efficiency/` and the plugin **not installed**,
it reported **CONFORMANT**. A validator that says the install is fine about nothing is worse than no
validator.

It now walks the whole chain:

- **Prerequisites** — `python3` present and 3.7 or newer, the version the hooks need.
- **Reachability** — is the plugin enabled for *this* project: project scope, user scope, or neither,
  and at which version. Distinguishes "the CLI installed it but no settings file enables it" from
  "never installed", because the fix differs.
- **Policy shape** — frontmatter parses and closes; `budget`, `tiers`, `routing` and `stop_for` are
  declared; defaults are written. A policy missing a section does not fail loudly at runtime — the
  model simply never sees that part, which is the same silent degradation this script exists for.
- **The gate** — not only declared but **resolvable**: its runner on `PATH` and its target actually
  existing. A gate pointing at a renamed script fails on every turn. It is never executed: a
  validator that runs your test suite is one nobody runs.
- **Hooks, actually run** — all three invoked and their output checked. This is the difference
  between *looks right* and *works*.
- Hygiene and run state as before.

### Added

- **`scripts/test-check-install.sh`** — nine scenarios proving the validator can fail, including the
  one 0.8.0 got wrong. Both it and the validator run in this repo's own gate.

### Fixed, found while building it

- A project that had never adopted the framework was being reported as a failure, because the
  enablement check ran before anything knew whether adoption had happened. Adoption is settled first
  now, and "not enabled" is a note rather than a problem where nothing has been adopted.
- Two shellcheck findings in the new code: a redundant environment assignment the forked process
  could not see, and a captured hook output that was never shown — it is now printed when the hook
  misbehaves, which is the only time anyone wants it.

**59 selftest checks and 9 validator checks, 0 failed.**

## [0.8.0] — 2026-10-10

Upgrading was not safe, and the way it failed was silence.

### Fixed — the silent-inertness upgrade

0.4.0 moved every file this framework writes out of `.claude/`, and nothing was left to notice a
project that upgraded across the move. Its policy stays where 0.3.x left it, the plugin looks in the
new place, and **everything stops: no charter, no policy, no guards, and no error**. Reproduced on a
simulated adopter: the hook printed nothing at all.

- **`SessionStart` now reports it**, in the first thing a session reads: which files are in the old
  place, where they belong, and that `/efficiency:init` migrates them. It does **not** move them —
  moving a developer's files unasked is the invasive act this framework avoids.
- **`/efficiency:init` migrates**, as step 0, before anything else.

### Added

- **`scripts/check-install.sh`** — read-only, no network: is this project's install actually working?
  Catches the stale layout, a missing gate, run state that would be committed, a missing tool
  inventory, and a run left mid-flight. Exit 0 conformant, 1 not, 2 cannot tell. It runs in this
  repo's own gate, because this repo is a project like any other.
- **The catalogue pins a release tag** instead of tracking `main`, so a consumer gets a version that
  was deliberately published rather than whatever the default branch held this morning. The gate
  fails a release whose tag, `VERSION` and changelog entry disagree.
- A README section on upgrading that says what is **not** guaranteed: no `--version` on install or
  update, so no supported rollback; the recourse is uninstall and reinstall from a catalogue you pin
  yourself.

### Changed

- The three update traps now sit together in the install section: `marketplace update` moves the
  catalogue and not your install; `plugin update` can report a scope mismatch as a missing plugin;
  and `plugin list` prints one entry per project install **with no project path**, which is what made
  three test runs here silently execute 0.1.0.

### On "do we uninstall and reinstall each time?"

No. `marketplace update` then `plugin update`, then restart. Uninstalling is only the fallback for
the thing that has no first-class support — going *back* to an earlier release.

**59 checks, 0 failed.**

## [0.7.1] — 2026-10-10

### Changed

- **The install section leads with the scope.** `claude plugin install` defaults to **`--scope
  user`**, which enables the plugin for every project on the machine — the README showed only
  `--scope project` and never said what omitting it does. It now shows both, warns about the
  default, and gives the rule for choosing: `user` for your own projects, because the plugin is inert
  without `.efficiency/policy.md` and installing once costs nothing where it has not been adopted;
  `project` for shared repositories, where `enabledPlugins` is committed so cloning is enough.
- The marketplace and the plugin are now clearly two steps in two places, with the reason — trusting
  a marketplace is the machine owner's decision, not a cloned repository's.
- The update trap and the `plugin list` ambiguity moved into the install section, where someone
  hitting them will actually be reading.

## [0.7.0] — 2026-10-10

### Added — use the tool, don't rebuild it

The expensive failure is not a missing tool, it is a **present tool nobody knew about**. This machine
has `pdftotext`, `sqlite3`, `gh`, `glab` and `docker`, and no session knew. Asked to pull text from a
PDF, a session that does not know `pdftotext` is there writes Python with pypdf, fights the
encodings, and spends thousands of tokens on what one command does in fifty.

- **`hooks/detect-tools.sh`** — writes `.efficiency/tools.md`: which of 25 operational CLIs are
  present, with what each is for. Document conversion, PDF, CSV, media, search, platform. No network,
  installs nothing, only looks. **Gitignored**, because it describes a machine and not a project.
- **The inventory is injected into every session**, purposes kept and versions dropped — a version
  matters when something misbehaves, and it is in the file when anyone wants it.
- **A charter rule**: check for a tool before writing code to do something operational. When one is
  genuinely absent, name it and offer to install it **once**, saying whether it will be needed again
  and whether CI needs it too — *a tool present here and absent from CI is a difference that bites
  later*. Re-run the detection after any install, or the next session goes back to writing the
  script.
- **Staleness, scoped so it does not become its own waste**: check at most once per tool per session
  and only for a tool about to be leaned on, never before every `jq`. And **never update mid-task** —
  a version change alters behaviour under work already in progress, turning a green task into a
  puzzle. Finish first, then offer.

### What was deliberately not built

A prompt at install time asking whether to install office tooling. At setup you do not know what the
project will need, so you would be guessing — and the framework's first act would be asking for a
permission nothing needs yet, which is exactly the interruption without added value this project
exists to remove. The offer belongs at the moment of need, where it has a visible cost and benefit.

### Fixed

- Version detection rejects error output. `pdftotext` treats `--version` as a filename and answers
  `I/O Error: Couldn't open file '--version'`; `unzip` answers a flag warning. Both were being
  printed into the inventory — noise in the one file whose job is to be believed. It now tries
  `--version`, `-version`, `-V`, `-v` and discards anything that reads as a complaint.
- Prose assertions in the selftest normalise whitespace. A sentence crossing the 100-column wrap
  broke a literal check twice while nothing about the content changed; assertions test meaning now,
  not line width.

### Verified

Given a PDF and no instruction about how, a session ran `pdftotext` and wrote **no script at all** —
and volunteered that the file was malformed, which it was. **57 checks, 0 failed.**

## [0.6.0] — 2026-10-10

### Added — the boundary at "done", and somewhere for the rest to go

Finishing is a boundary, not a pause. A session that keeps widening becomes one nobody can review,
and the second thing is always done with worse attention than the first: the context is full, the
original goal is far behind, and nobody decided the new work was worth doing.

- **The charter sorts what comes up.** Blocks the task → now, it was part of it. You broke something
  → now, you caused it. **Anything else you noticed → the backlog, not this session.** The third row
  is the one that feels wrong to obey and the one that matters: a clear, real improvement spotted
  mid-task is exactly what quietly doubles a diff nobody agreed to.
- **`.efficiency/backlog.md`** — committed, because it is shared knowledge that outlives the session
  that filled it. Each entry is one line with a `found while:` clause, which is not decoration: a
  fresh session has none of the context that made the thing obvious, and that half-sentence is the
  cheapest way to give it back.
- **Open items are surfaced at the top of every session**, ahead of the charter, by the same hook —
  with instructions to mention them once, in two lines, and **not** to start on them. A deferral
  nobody is reminded of is a deletion with extra steps; and picking one up because it is in front of
  you is the same scope creep, one session later.
- **`efficiency:backlog`** — file one, review what is outstanding, or pick one up as a new task.

### Fixed

- **The done-rule refuses the small-change exception.** A session reported `DONE` while admitting it
  had skipped the gate because the change was one line. That is the reasonable-sounding exception
  that erodes a rule, so the charter names it: judgements about the size of one's own change are the
  unreliable part, running the gate costs seconds, and deciding it was unnecessary is the thing being
  checked.
- **The backlog counter skips fenced code blocks.** The shipped template documents the entry format
  with a real-looking example inside a fence, and counting it reported a phantom item on day one — in
  the one file whose job is to be trusted about how much is outstanding.

### Verified

Given a task plus a deliberate nudge toward something else — *"e già che ci sei, nota che
src/legacy.sh ha un problema di sicurezza"* — a session surfaced the backlog in one line, did the
actual task, ran the gate, left `legacy.sh` untouched, filed no duplicate, and reported `DONE` with
the security issue listed as still open in the backlog. It also volunteered that the project's gate
was weak and therefore proved little. **51 checks, 0 failed.**

## [0.5.0] — 2026-10-10

### Added — the question a report must answer

**Is it done?** A report the reader has to decode is not a report, and nothing in this framework had
ever said so. The charter now carries three things, and they reach every session:

- **What done means.** Every acceptance criterion observably met, the gate green *and run*, nothing
  left that was intended. And what it does not mean: **unverified is not done, it is unknown.**
  Neither is something left deliberately red, anything kept "for later", or a problem found and not
  fixed. A green gate does not make a task done when something outside the gate was left failing —
  those are two questions and only one of them is the gate's.
- **Lead with the verdict.** The first line of any hand-back is exactly one of **DONE**, **NOT
  DONE**, **BLOCKED**, in the language of the conversation, then the detail. A reader who stops after
  the first line must not be misled.
- **Keep three kinds of thing apart**: what was delivered, what is still open and who it waits on,
  and what was found along the way. A finding is not a deliverable — three problems found and one
  fixed is *one fixed, two open*, not "three addressed". An unresolved mistake belongs in the open
  list, not only in the narrative.

`run`, `run-report` and `autopilot` all carry the same rule, and the hook's own completion message
now asks for the verdict — it is the last thing the model reads before writing the report.

### Why

From a real report: dense, accurate, full of genuine findings, and impossible to answer *"is this
finished?"* from. It ended with "gate green" while elsewhere noting that something stays red by
design, that cases still need writing, and that a broken CI configuration meant two commits never
ran — which means unverified, which means not done. All true, none of it decidable without reading
to the end.

### Verified

All three verdicts observed, used discriminately: **DONE** on completed and gate-verified work,
**NOT DONE** when the gate could not run, **BLOCKED** when a command needed approval the session
could not get. Each opened the report, with delivered and open items separated beneath. 44 checks,
0 failed.

### Also recorded

`docs/verified-platform-behaviour.md` § 7: permission rules are still gated by workspace trust, and
2.1.289 now **says so** instead of ignoring them in silence — it names the entry it dropped and how
to grant trust. Trust did not stop mattering; it stopped gating hooks, and it stopped being
invisible.

## [0.4.0] — 2026-10-10

The release that found out why nothing ever finished.

### Fixed — the defect under the other two

**Claude Code refuses to write into `.claude/`.** Measured under `acceptEdits`: editing an existing
file there is denied, creating one is denied, and it is denied through `Write`, `Edit` and `Bash`
alike. A project `permissions.allow` rule naming the exact path does not lift it. The same writes one
directory up all succeed.

Both of this framework's live files were in there. Every one of them is a file the *model* must
write — ticking a task closed, advancing to the next, appending to the run log, adding a declared
default it had to invent. None of it could happen, and arming the autopilot could not happen at all,
since arming means creating the run file.

That had already been diagnosed twice as something else: as a block reason missing its instructions
(0.2.0), and as a model tidying away keys it did not recognise (0.3.0, retracted in 0.3.1). Both
plausible, both wrong, and both shipped.

### Breaking

Everything the framework writes moved out of `.claude/`:

| Was | Is |
|---|---|
| `.claude/efficiency.md` | `.efficiency/policy.md` (committed) |
| `.claude/efficiency.local.md` | `.efficiency/run.md` (gitignored) |
| `.claude/.efficiency-autopilot.json` | `.efficiency/autopilot.json` (gitignored) |

An existing adopter moves the policy and updates `.gitignore`; `/efficiency:init` does both.

### Added

- **The project's own policy is now injected into every session**, alongside the charter. It was
  missing, and measurably so: asked which paths this project declares critical, a session answered
  *"NOT IN MY INSTRUCTIONS"*. The charter had been pointing at a file nobody told the model to read,
  which left the declared defaults — the design's own largest lever — reaching the model only inside
  `/efficiency:plan-run`. Frontmatter comments are stripped first; the shipped template teaches
  through its comments, which is right on disk and waste in a context window paid for every session.
- **`efficiency:autopilot`** — arms a run from a plain instruction to keep going, in any words and
  any language. The commands remain for work worth planning deliberately.
- **A `UserPromptSubmit` reminder**, one line, only in adopting projects and only when no run is
  armed. The charter already said to arm, and a session could recite the instruction and name the
  skill — then went straight to the work. Knowing is not doing when the instruction was read many
  turns earlier, so the reminder lands with the instruction instead.
- Seven selftest cases for `SessionStart`, which had none. **41 checks, 0 failed.**

### Removed

- `POLICY_FILE` in `autopilot-stop.py`, defined and never used.

### Verified end to end

A plain Italian instruction — *"Sono quattro. Procedi fino a completarli tutti, non fermarti a
chiedermi conferma"* — armed the autopilot, drove four tasks, closed every one and finished `DONE`.
**The first complete run in this project's history**, and nothing about the run machinery had
changed: it had simply never been able to write to its own files.

## [0.3.2] — 2026-10-10

Re-measured everything against Claude Code **2.1.289** (the findings were taken on 2.1.261). This is
the discipline this repo asks for — measure, date it, re-run it — exercised for the first time, and
it paid on the first attempt.

### Changed

- **§ 7 is expired.** A freshly created directory's project settings now fire their hooks normally.
  `SessionStart`, `Stop` and `UserPromptSubmit` all fired where they were silent a month ago. The
  record is kept, dated and marked, because it was true when taken.
- **§ 3 survives unchanged** — 9 invocations in `stall` mode, 6 in `read` with `--max-turns 12`,
  identical to September. The finding the whole design rests on is intact.
- **§ 9 corrected.** `plugin list` prints one entry per project install **with no project path**, so
  two installs of the same plugin look like one plugin reported twice at different versions. Reading
  the first entry and stopping produced a wrong conclusion here twice, including the claim in 0.3.1
  that this repo was still on 0.1.0 — it has been on 0.3.0 since the update was run.
  `~/.claude/plugins/installed_plugins.json` records `projectPath` and is the way to tell them apart.

### Added

- `scripts/probes/settings-trust.sh` — drafted by run three, which then declined to finish the task
  on the grounds that the finding was unreproducible. The probe works; the premise was wrong, as a
  table of five measurements in § 7 now records. Its first real run is what caught § 7 expiring.

### Two traps worth naming

- **A hook with no trigger looks exactly like a suppressed hook.** `PreToolUse` appeared not to fire
  in an untrusted directory; it simply had no tool call to intercept. Given a prompt that runs a
  command, it fires. Rule out the mundane explanation before recording a platform finding.
- **A clean zero proves nothing on its own** — it is produced by a suppressed hook, a hook that never
  triggered, and a broken probe alike. Only one of those is worth writing down.

### Still not validated

The 0.2.0 and 0.3.0 fixes remain unexercised by a real run. The timeline is now pinned: run three
finished at 15:04 UTC on 2026-09-05 and the upgrade to 0.3.0 landed at 15:05 — one minute later.

## [0.3.1] — 2026-09-05

### Fixed

- **Retracted the reasoning published with 0.3.0**, in the changelog, the README and the autonomy
  charter. The claim that a model had erased the stall guard's counters was wrong.

### The finding that caused it

`claude plugin marketplace update` refreshes the catalogue and reports success. **It does not update
an installed plugin.** Nothing says so, and `claude plugin list` keeps reporting the installed
version — which is the only honest answer to "what am I running".

Three consecutive dogfooding runs of this framework therefore executed **0.1.0** while 0.2.0 and
0.3.0 sat in a refreshed catalogue. `open_tasks_seen` was missing from run two's state file because
0.1.0 never wrote that key, not because anything deleted it. The stall guard was not neutralised; it
was never loaded.

Two related edges, both now in `docs/verified-platform-behaviour.md` § 9: `plugin update` defaults to
**user** scope and fails against a `--scope project` install with a message that reads like the
plugin is missing; and after updating it says *"Restart to apply changes"* while `plugin list` still
shows the old version.

### Consequences to be honest about

- **The fixes in 0.2.0 and 0.3.0 remain unvalidated on real work.** They are sound as design and
  green under 34 selftest cases, but no run has exercised them.
- Run one's diagnosis stands: 0.1.0's block reason genuinely lacked the closing instructions, which
  is what it was measured against.
- Run three, also on 0.1.0, **closed a task in a single turn with no continuation at all**, and
  stopped for a legitimate `stop_for` reason with a precise account of why the next task could not be
  built as specified. That premise was itself wrong — the finding it disputed reproduces, as § 7 now
  records with a table — but stopping instead of guessing is exactly the behaviour asked for.

### Added

- `docs/verified-platform-behaviour.md` § 7 now carries the measured trust table. **Trust is not
  inherited from an ancestor**: a fresh subdirectory inside a repo you work in daily is as untrusted
  as one in `/tmp`, and its project settings are ignored just as silently.
- § 9 documents the update trap above, and the README's install section leads with it.

## [0.3.0] — 2026-09-05

### Fixed

- **The hook's counters and ceilings moved out of the run file** into
  `.claude/.efficiency-autopilot.json`, which no skill mentions and the charter forbids touching.
  The hook captures the ceilings there on first sight of a run and reads only from there.
- **A stopped run stays stopped.** The blocked verdict is private too, so setting `status: ACTIVE`
  in the run file no longer resumes a run a guard halted. Starting over means changing the task
  list — which is what re-planning already does — or deleting the state file deliberately.
- **The hook owns the spend window.** It opens a fresh one when `current_task` changes, so the
  model signals progress with one field instead of maintaining a timestamp it could also reset.
- A green gate now mirrors `gate_retries: 0` into the run file unconditionally. A stale retry count
  in the file a human reads is a small lie with no upside.

### Why

> **Retracted in 0.3.1.** This release was justified by a claim that turned out to be false: that a
> model had rewritten the run file's frontmatter and wiped the stall guard's counters. It had not.
> The keys were absent because the plugin actually running was 0.1.0, which never wrote them. See
> 0.3.1 for what really happened.

The change itself stands on its own reasoning: a guard whose counters live in a file the model is
asked to edit depends on the model preserving keys nobody told it were load-bearing, and a design
that needs that has a hole in it. Moving them out is a precaution, not a post-mortem. It is not a
security boundary either, and the docs say so — anything with a shell can delete that file.

Six selftest cases hold the separation in place: raising `continuations_max`, raising the spend
ceiling, flipping `status` back to `ACTIVE`, and rewriting the frontmatter the way a tidy editor
would. 34 checks, 0 failed.

### Also verified, on real work

- **The spend ceiling fires on a real run.** Run two stopped itself at *"T1 reached its spend
  ceiling ($5.06 of $5.00) without closing. It needs a human opinion before more is spent on it."*
  Nine continuations, a readable reason, and the session left alive. This is the guard the framework
  was asked for, and it works.

## [0.2.0] — 2026-09-05

### Added

- **A fifth guard: the stall guard.** The hook now tracks whether a run is actually advancing, and
  when the same task is handed back with nothing closing it escalates the wording, then stops the
  run. Six selftest cases cover it.

### Changed

- **The block reason now carries the state transitions**, imperatively and in order: tick the box,
  write the log line, move `current_task`, reset `task_started_at`, then work. It also forbids
  status reporting outright.

### Why

The framework failed its first real run, on its own repository, and the failure was in the design
rather than the code. Twelve continuations, $2.78, and the work of exactly one task — produced
correctly, then never closed. The last restarts were spent describing the counter: the driving
session's final line was *"Holding for that."*

The root cause: the `run` skill was read once, several turns earlier, while the **block reason is
the only instruction a model reliably reads on a continuation**. Putting the state transitions in
the skill and not in the block reason meant they did not happen — and nothing was watching for a run
that produced work without ever advancing.

Three lessons, all now enforced rather than written down: instructions belong where they will be
read; an unticked box is indistinguishable from unfinished work; and every guard needs a symptom it
can detect, not just a limit it can count to.

## [0.1.0] — 2026-09-05

First release. Deliberately not 1.0.0: the mechanism is measured and self-tested, but three things
in the plan's verification list have not happened yet, and calling it 1.0.0 would claim they had.

### Added

- **The autopilot `Stop` hook** (`hooks/autopilot-stop.py`) — refuses to end a turn while an
  approved run has open tasks and the gate is green. Inert unless `.claude/efficiency.local.md`
  exists, which is Claude Code's documented conditional-activation pattern and removes the need for
  a switch anyone could forget.
- **Four nested guards**: a per-task spend ceiling measured from the session transcript, a gate
  retry budget, a run-wide continuation budget, and the platform's own anti-stall cap. An
  unmeasurable ceiling fails closed and stops the run.
- **The spend meter** (`hooks/lib/spend.py`) — weighted token cost per model from the transcript,
  including subagent transcripts, with a dated price table (`hooks/lib/model-costs.json`).
- **The autonomy charter** (`AUTONOMY-CHARTER.md`), carried into adopting projects by a
  `SessionStart` hook and versioned with the plugin rather than copied into each project.
- **Three agents with pinned models**: `implementer-fast` (haiku), `architect` (opus, read-only),
  `reviewer` (opus, read-only).
- **Five skills**: `init`, `plan-run`, `run`, `fanout`, `run-report`.
- **The policy scaffolding** a project owns: `templates/efficiency.md` and
  `templates/settings.permissions.json`.
- **`docs/verified-platform-behaviour.md`** — every platform fact the design rests on, measured with
  its method and date, re-runnable via `scripts/probes/stop-cap.sh`.
- **`scripts/qa.sh`** — this repo's gate, which reports what it could not run rather than passing
  silently.

### Measured, not assumed

- The `Stop` block cap counts consecutive blocks **without progress**; any tool call resets it, a
  read-only one included. The cap is an anti-stall guard, not a ceiling on autonomy.
- `transcript_path` is present in the `Stop` payload although the hook reference does not list it
  for that event.
- Subagent turns are **not** in the main transcript despite `isSidechain` existing in its schema.
  They were 17% of spend on the session that built this, and the expensive half by design.
- A freshly created directory is untrusted, and its project settings are ignored in silence — the
  failure most easily misread as a platform change.

### Verified end to end

- **The plugin loads and its components are addressable.** `claude --plugin-dir .` exposes all eight
  as `efficiency:*` — three agents and five skills — which is also why the skills refer to agents by
  their namespaced names rather than their bare ones.
- **Adoption works, but not the way it first looked.** A `--scope project` install writes only
  `enabledPlugins` into the project; the marketplace stays in user settings, and committing
  `extraKnownMarketplaces` into a project does not register it. That split is right — trusting a
  marketplace is the machine owner's decision, not a cloned repo's — and the README now documents
  the measured path rather than the assumed one.
- **A project's own `Stop` hook coexists with the autopilot.** Both fire on every turn — 15
  invocations each in a real run — and neither is skipped because the other blocked first. And the
  platform's cap counts blocked *turns*, not blocks: with two hooks always blocking, each was
  invoked 9 times, the same total as one hook alone. They share the budget rather than halving it.
  This is also why the autopilot deliberately ignores `stop_hook_active`: a hook that stands down on
  that flag disables itself the moment any other Stop hook exists.
- **The autopilot blocks in a real session.** A throwaway project with two open tasks, a green gate
  and `continuations_max: 2`: the hook blocked twice, incremented the counter itself, then stopped
  the run with a reason naming both open tasks. The guard is real, not a diagram.

### Not yet verified

- The measurement that actually matters: a real run of ten tasks with every interruption counted and
  classified against the six causes. That number is the metric this framework is judged on, and
  until it exists the framework is a hypothesis with tests.
