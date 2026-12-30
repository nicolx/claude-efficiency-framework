---
# The routing policy. Committed, because it is meant to travel with the repo —
# that is the whole point: routing stops being a choice you re-make every
# session and becomes a property of the project.
#
# Written by /efficiency:init, and edited by hand thereafter. The run STATE is a
# different file (.efficiency/run.md) and is gitignored.

# ── The oracle ───────────────────────────────────────────────────────────────
# The command a developer would run before committing. It is what makes autonomy
# safe rather than reckless, so /efficiency:run refuses to start without it.
# Prefer one scoped to the diff: it runs at the end of every turn that changed
# source. Its output on failure goes back to Claude, so prefer a gate that names
# files and lines.
gate: ""

# ── The dialogue language ───────────────────────────────────────────────────
# Replies to the developer are written in the operating system's language,
# detected by the hooks and restated on every prompt — not in the English of the
# code and the docs a session reads. Set it here to fix one language for the
# whole team whatever their machines say: a code (`it`, `en`) or a name.
# language: it

# ── The sources of information ──────────────────────────────────────────────
# Where an agent finds a fact instead of asking you: databases, servers, logs,
# error trackers, deploy status, analytics, MCP servers. By default that is
# .efficiency/sources.md, written by /efficiency:init. If the project already
# keeps such a catalogue, name it here and the framework will not make a second
# one: a path, or path#section.
# sources: .efficiency/sources.md

# ── The coding standards ────────────────────────────────────────────────────
# What good code means in THIS project. The framework owns none: the
# efficiency:reviewer agent checks that a diff does what its task said, and
# applies as well exactly the documents named here — a path, or path#section,
# one or a list. `none` declares that the project has none, and the review stays
# on the contract. /efficiency:init proposes it from where the project already
# writes its rules down (a CODING_STANDARDS, a CONTRIBUTING, a style guide, a
# section of CLAUDE.md). Lint rules belong in the gate, not here.
# standards: [CONTRIBUTING.md#code-style, STYLE.md]

# ── The reply style ─────────────────────────────────────────────────────────
# /efficiency:init sets the Signals output style for each developer. `off` here
# opts the whole team out, and init will not set it again.
# signals: off

# ── The ceilings ─────────────────────────────────────────────────────────────
budget:
  # Automatic continuations for the whole run, before run_multiplier below.
  continuations: 40

  # Repair attempts on the same red gate before the run stops and asks.
  gate_retries: 2

  # Spend ceiling for a SINGLE task — the guard that catches a task which keeps
  # looking productive and never closes. Measured from the session transcript,
  # subagents included, in US dollars at API list prices. That figure is a proxy
  # for plan allowance, not a bill: it is the only common unit a hook can
  # compute, and it moves in proportion to what the allowance is charged.
  #
  # basket: what a period of your usage is worth in the same unit. Leave 0 until
  # you have measured one: /efficiency:run-report reports real spend, so set
  # this from a measurement rather than a guess.
  basket_usd: 0

  # The ceiling as a share of the basket, once the basket is known.
  task_pct: 20

  # The ceiling for a STANDARD task, in dollars, used while basket_usd is 0.
  # Other tiers scale it by tier_multiplier below. Shipped switched ON, so a run
  # is protected from the first day rather than from the day you get around to
  # calibrating. Wide on purpose: it is a safety net for work that has run away,
  # and a run that is going well should never meet it.
  task_usd: 40.00

  # The ceiling exists to stop a task that loops while looking productive, not
  # to save money: the saving comes from routing. So it scales with the tier.
  # `hard` is the tag of a difficult task that no path pattern matches.
  # One flat figure either strangles critical work, which reads more and is
  # reviewed by opus, or lets a mechanical task loop for a long time before
  # anything notices. Each task's ceiling is the base above times its tier's
  # multiplier. The hook caps every multiplier at 10, a policy without this key
  # gets these defaults, and the multipliers are fixed when a run starts.
  tier_multiplier: { mechanical: 0.5, standard: 1, hard: 2, sensitive: 2, critical: 4 }

  # A larger run gets more room: this multiplies every task's ceiling AND the
  # continuations. The size comes from the approved list, read once at the start:
  # very_long from that many tasks, or when most of them (two at least) are hard
  # or critical; long from that many; else normal. The plan shows it, and `size:`
  # in the run file is the developer's own choice.
  run_multiplier: { normal: 1, long: 2, very_long: 4 }
  run_size: { long: 6, very_long: 16 }

  # What may be spent with no task closed and no file changed before the
  # supervisor below is asked whether the work is going anywhere: a percentage of
  # the task's own ceiling, by the model the plan gives it. The ceiling carries
  # the task's tier and the run's size, so a hard task in a long run has far more
  # room than a rename. No model named: Opus's share. 1 to 90. A long turn is held
  # to it too: at the figure it is ended, and judged there. For a figure in
  # dollars on top of it, add `idle_usd:`.
  idle_share: { haiku: 50, sonnet: 50, opus: 75 }

  # The ceilings above are checkpoints, not stops. When a task reaches its spend
  # ceiling, the run its continuation budget, a task its fifth continuation
  # without closing — or idle_share is spent with nothing closed and nothing
  # changed on disk — this model reads the diff and the tool calls and decides
  # whether the work is converging. Converging buys one more tranche of the same
  # size, with no limit on how many; anything else stops the run with its reason.
  # Two checkpoints in a row with no progress between them stop it without
  # asking. A verdict costs a cent or less and is charged to the run.
  # `off` restores the hard stops, and with them there is no idle check: the
  # first thing to stop a loop is then the ceiling. Fixed when a run starts.
  supervisor: sonnet

# ── Criticality ──────────────────────────────────────────────────────────────
# Declared path patterns decide the tier. Where they are silent, Claude
# classifies, says so in one line, and proposes the pattern that would have
# decided it — so this map gets built by using it, not at a desk.
#
# Everything not matched here is "standard". List only the exceptions.
tiers:
  critical: []
    # things where being wrong is expensive and slow to discover, e.g.
    #   - "**/security/**"
    #   - "**/migrations/**"
    #   - "config/prod/**"
  sensitive: []
    # things with a contract someone else depends on, e.g.
    #   - "**/api/**"
    #   - "**/*Repository*"

# ── Levels ───────────────────────────────────────────────────────────────────
# How much checking a change gets, in proportion. Said in one line before the
# work starts (`lanes.py level <files>`), judged again by the queue on the real
# diff, which can only raise it:
#   small    only files in queue.gate_skip (no gate), or at most small_lines
#            changed lines outside the tiers above: the quick gate, no agent
#   complex  a critical path: design, full gate, and the reviewer's PASS before
#            it integrates. Size alone never asks for a review; for other work
#            worth one, the plan asks you once, when you approve it
#   normal   everything else: the full gate, once, no agent
levels:
  # The fast checks: what catches a broken small change in seconds (lint, types,
  # the tests beside the files). Empty: a small change gets the full gate.
  quick_gate: ""
  small_lines: 50

# ── Routing ──────────────────────────────────────────────────────────────────
# Risk picks the row, difficulty picks the model. A path cannot say how hard a
# task is, so `hard` is given by judgement: an unknown cause, a design choice, or
# intricate logic goes to opus whatever file it touches. haiku only for work
# written out in full whose result a check verifies. In doubt, the stronger
# model; and an attempt that fails goes one model up (haiku, sonnet, opus).
routing:
  mechanical: { implement: haiku,  review: none, ask: never }
  standard:   { implement: sonnet, review: none, ask: never }
  sensitive:  { implement: sonnet, review: none, ask: never }
  hard:       { implement: opus,   review: none, ask: never }   # by judgement, not by path
  critical:   { design: opus, implement: opus, review: opus, ask: on_review_blocked }

# ── Parallelism ──────────────────────────────────────────────────────────────
# Routing picks the model; this picks how many run at once. Fast mode buys the
# developer's time with money: every task of a wave gets its own subagent, so
# you wait for the longest task instead of the sum — and pay each subagent's
# context on top. Economy keeps the work in one session.
parallel:
  # auto: decided per piece of work, by its length and its widest wave.
  # economy / fast: the project has already decided, so do not re-judge it.
  # A verbal "go fast" or "save money" overrides this either way.
  default_mode: auto

  # Fast mode needs both: the widest wave holds at least min_wave tasks, AND the
  # work would take this session at least min_serial_minutes, as estimated
  # before starting. Estimate the waiting, not the typing: fully specified items
  # are written in one batch in seconds, however many there are, while items
  # that need turns (unfamiliar code, slow tests, failures to iterate on) cost
  # real minutes each and repay a subagent from the second one. Duration
  # separates the two cases far more than width does. The measurements behind
  # both values are in the plugin repo's docs/verified-platform-behaviour.md,
  # section 20.
  min_wave: 2
  min_serial_minutes: 2

  # The most subagents in one wave; a wider wave is split. It bounds how much a
  # single wave can spend at once. Set it to 1 to opt out of parallelism
  # entirely: every wave is then one task, and fast mode cannot happen.
  max_agents: 10

# ── Shipping ─────────────────────────────────────────────────────────────────
# Commit, push, PR and deploy run in the background through .efficiency/ship.py,
# so the conversation moves on while they run. What runs, and for how long, is on
# the status line; a success stays there for ten minutes; a failure comes back with
# its log, as a new turn or at the next prompt, and stays until a later run of the
# same job succeeds. /efficiency:activity shows everything at once and stops it.
ship:
  # off: wait for every commit and push in the foreground, as before.
  background: on
  # Always waited on, whatever the tier: labels or commands whose outcome the
  # next step depends on, e.g. [deploy, "npm publish"]. Critical-tier tasks are
  # always shipped in the foreground.
  foreground: []

# ── Lanes ────────────────────────────────────────────────────────────────────
# /efficiency:lanes opens background sessions in their own worktrees. The first
# key is about the sessions you open yourself; the other two shape every lane.
lanes:
  # Open as many terminals in this folder as you like: each session moves into
  # a worktree of its own before its first edit, and hands its branch to the
  # queue below when its work is committed and green. Without it, sessions in
  # one checkout mix each other's changes into their commits. A file edit or a
  # `git commit` in the main checkout is refused with the steps. A branch that
  # touches a critical path is integrated once the efficiency:reviewer agent
  # has passed it, as a critical lane is.
  # Nothing is refused until this file is committed. Only you can turn it off:
  # this file is in the main checkout, which a session may not edit.
  # off: every session works in the main checkout, as before.
  # auto: the first change decides. A session alone in its checkout — a clone
  # of its own, one terminal per directory, as separate developers work — stays
  # there for any change outside the critical and sensitive tiers, as long as
  # no lane is open and the queue is idle. This file and .claude/ are never
  # edited in place, plan mode's own plan file aside. Anything else is refused
  # towards a worktree, as with on.
  isolate_sessions: on
  # A lane runs unattended, so a permission prompt is dead time nobody sees
  # until the status line says "waiting for you". auto lets Claude Code's
  # classifier approve safe actions; measured, a lane in acceptEdits stopped on
  # the first command it improvised with a `$` in it. If your plan does not
  # offer auto mode, `open` fails saying so: use acceptEdits.
  lane_permission_mode: auto
  # Run once in each new lane worktree, in the background, e.g. "npm ci". A
  # fresh worktree has no dependencies installed. Empty: nothing runs.
  worktree_setup: ""

# ── Integration queue ────────────────────────────────────────────────────────
# A lane that finishes hands its branch to the queue (lanes.py integrate). One
# runner at a time, under a lock, rebases it onto the base, runs the gate on the
# rebased tree, fast-forwards the base in the MAIN checkout, pushes, and runs
# the `after:` steps declared `when: integrate`. The main checkout is the
# integration point: nobody works in it — a dirty main checkout pauses the queue.
#   A failure BEFORE the merge (conflict, red gate) touches only that lane: a
#   forked resume of its own session fixes it, up to fix_retries times.
#   A failure AFTER the merge (push, deploy step) touches everyone: the queue
#   freezes until Claude fixes the cause and runs `integrate.py thaw --retry`.
# A critical branch is accepted once the efficiency:reviewer agent passed it
# (`--reviewed`). No step waits for a person: delivering is the agent's job.
#   wait_timeout: how long `lanes.py integrate --wait` waits, in seconds (1800).
queue:
  queue_base: main
  queue_remote: origin
  # What integration requires, if not the gate above (exit 0 is green).
  queue_gate: ""
  # A command the queue runs after the rebase and before the gate, in a throwaway checkout of the
  # rebased tip (never the lane's worktree); what it changes is committed by the queue there (empty:
  # no stamp step). The gate then runs in that same fresh checkout, with no installed dependencies,
  # so queue_gate must be self-sufficient (e.g. `npm ci && npm test`). Cut at ` #` like every value.
  queue_stamp: ""
  # Paths the gate never reads (notes, memory, docs nothing checks). When EVERY file a branch
  # changes matches one, the queue skips the gate and records `skipped` on the entry; one file
  # outside, or a stamp that writes outside, and it runs. `*` stays in one directory, `**`
  # crosses them; both sides of a rename count. Declare only what your gate truly ignores.
  gate_skip: []
  # Path patterns whose changes after a review do not call for another one: release
  # notes, for instance. Re-wrapping a paragraph of Markdown never does. A path
  # that is critical, and this file, always do. Read from the main checkout.
  review_skip: []
  # One full gate at a time on this machine, across every project: how long one waits for
  # another's, in seconds, before running anyway. 0: never wait. A quick gate never does.
  gate_wait: 1800
  fix_retries: 2
  # How long a release or deploy run through `integrate.py exclusive` waits
  # for a running integration, in seconds, before giving up.
  exclusive_wait: 1800

# ── Steps after a job ────────────────────────────────────────────────────────
# "After a deploy, always tidy." A step runs only after a job that SUCCEEDED,
# in the order listed. `when` is the ship.py label that triggers it; `match`, if
# set, also triggers it on any job whose command contains that text, in case the
# label was not the expected one. A `run:` step is a command ship.py runs itself,
# as a job of its own — no model, no tokens. A `task:` step needs judgement: it
# is handed to Claude as already approved, and closed with `ship.py --done <id>`.
# The first `run:` that fails, or the first `task:`, hands everything after it
# to Claude, in order. Open steps stay on the status line until done.
after: []
#  - when: deploy
#    match: "fly deploy"
#    run: "make tidy"
#  - when: deploy
#    task: "Remove the feature flags this deploy released"
# A `run:` step that reaches production can also declare what makes it safe with
# nobody watching. Each is optional; leaving one out only loses what it gives.
# Every command finds the commits being delivered in EFFICIENCY_FROM (empty when
# unknown: then assume everything is new) and EFFICIENCY_TO.
#  - when: integrate
#    label: deploy
#    run: "bin/deploy"
#    paths: "src/** config/** migrations/**"  # skip it when nothing here changed since
#                                             # it last succeeded; `*` crosses `/`
#    batch: on                # once for the whole queue, with the steps after it
#    safe_if: "bin/reversible"  # exit 0: deploy. Anything else: not run, and you are
#                             # asked, with what it printed. For a migration that
#                             # deletes or transforms data; the only confirmation
#    verify: "bin/smoke"      # is what is live working? Red: the deploy failed
#    rollback: "bin/rollback" # run when `verify` is red, then `verify` again. A failed
#                             # deploy freezes the queue: no later one lands on top

# ── Permission prompts ───────────────────────────────────────────────────────
# The plugin's PreToolUse hook answers "allow" for Bash commands that cannot
# destroy anything — git status/diff/log, add, commit, push without force,
# fetch, switch, branch and tag creation, read-only shell commands, and chains
# of them — so a session stops pausing to ask. Force-push, reset, clean, rm,
# substitution and redirection to a file still ask. Your own deny rules in
# .claude/settings.json still win. The list lives in the plugin, so editing this
# file can only switch it off, never widen it.
auto_allow: on

# ── The only legitimate interruptions ────────────────────────────────────────
# Anything not on this list is a confirmation, not a decision, and the charter
# forbids asking for it.
stop_for:
  - irreversible_or_outward_facing
  - critical_tier_gate
  - undeclared_decision_that_changes_the_deliverable
  - gate_red_after_retries
  - missing_secret_or_access
---

# Declared defaults

The answers to questions you would otherwise be asked mid-run. This is the
largest and least obvious source of interruptions: most questions are not
decisions, they are defaults nobody ever wrote down.

A default earns its place here only if it is **actionable without context**.
"Prefer extending an existing type over adding a parallel one" is a default.
"Write clean code" is not.

`/efficiency:init` proposes a starting set by reading what this repo already
does, and every run proposes another whenever it has to decide something this
list does not cover.

<!-- - example: new behaviour ships with a test at the level of the code it touches -->
