---
name: init
description: Set up the efficiency framework in this project — detect the stack, propose the quality gate, the criticality patterns and the declared defaults, then write .efficiency/policy.md and the permission fence. Run once per project. Use when the user asks to set up, configure or adopt the framework here — "set up the efficiency framework", "adopt this in my project", "configura il framework in questo progetto".
---

# init

Configure this project so routing and autonomy become properties of the repo
rather than choices someone re-makes every session.

You are writing two things into the project: a policy it will own and edit, and
permission rules it will keep. Both are the developer's files afterwards. Propose,
show, then write — never write first and report second.

## 0. Is this a migration?

If `.claude/efficiency.md` exists and `.efficiency/policy.md` does not, this
project was set up before 0.4.0 and **the framework is currently inert** — the
files moved because Claude Code refuses writes into `.claude/`, which had meant
the model could never tick a task closed or arm the autopilot at all.

Migrate before anything else, and say what you moved:

| From | To |
|---|---|
| `.claude/efficiency.md` | `.efficiency/policy.md` |
| `.claude/efficiency.local.md` | `.efficiency/run.md` |
| `.claude/.efficiency-autopilot.json` | `.efficiency/autopilot.json` |

Update `.gitignore` for the new paths, remove the old entries, then continue
below — the policy's content is still good, only its home changed.

## 0b. Is the policy older than the framework?

If `.efficiency/policy.md` already exists, this is a re-run, and the policy may have been written
before a release changed what its values mean. The framework carries its own upgrades: do not leave
the developer to find out, and do not file it as a backlog entry for them to read later. Check each
row, and put every one that applies into the single proposal of section 2 as a diff of the policy
(never a silent edit: the file is theirs, and a diff they can accept in the same exchange costs one
reply).

| Found in the policy | Since | Change | Why |
|---|---|---|---|
| `ask: before_done` on a tier in `routing` | 0.34.0 | `ask: on_review_blocked` | A critical task is approved by the `efficiency:reviewer` agent's pass, not by a person; `before_done` stopped every one at its gate |
| `critical_tier_gate` in `stop_for` | 0.34.0 | keep the line; note in the diff that it now means *a critical task whose review still blocks after one fix*, no longer *a critical task reaching its gate* | Same word, narrower stop: a developer who relied on the old meaning should know it moved |
| no `after:` step that delivers (`after: []`, or the key absent) and section 1 found how work reaches the place it is used | 0.35.0 | the `after: when: integrate` steps section 1 proposes | Done means landed (charter); a project adopted earlier has no steps, so every integration ends one command short |
| `signals: off` absent and no `outputStyle` set | after 0.35.0 | section 3 sets the Signals style | Readable at first glance |
| no `levels:` key | 0.50.0 | the `levels:` and `queue.gate_skip` section 1 proposes | Without a `quick_gate` a one-line change waits for the full gate, and a note does too without `gate_skip` |
| `critical` routed to `implement: sonnet` | after 0.57.3 | `implement: opus` | Critical code is written by the model that can judge it, not only designed and reviewed by it. The developer who prefers the saving keeps `sonnet` and adds `critical_implement` to `upgrades_declined` |
| `task_usd: 5.00` | after 0.58.0 | `task_usd: 40.00` | The ceiling is a safety net, not an obstacle: at $5 it stopped work that was going well. A project that chose 5.00 on purpose adds `wide_ceilings` to `upgrades_declined` |
| `idle_usd: 10.00` | 0.59.3 | `idle_share: { haiku: 50, sonnet: 50, opus: 75 }` | How long a run may go without progress depends on the task and its model; a fixed $10 was tighter than the ceilings it sat under. A project that chose 10.00 on purpose adds `idle_share` to `upgrades_declined` |
| `tier_multiplier` with no `hard` | after 0.57.3 | `hard: 2` | A hard task runs on Opus and needs the ceiling for it. Declined with `hard_multiplier` |
| no `hard` row in `routing` | after 0.57.3 | add the row when the block is edited anyway | Not required: its absence is read as the shipped row, `implement: opus, review: none` |
| `sensitive` routed to `review: opus` | 0.50.0 | `review: none, ask: never` | The full gate is its check; an agent on every sensitive change was most of the background load |
| `large_lines` under `levels:` | after 0.53.0 | remove the line | Nothing reads it any more: size alone no longer sends work to the reviewer, only a `critical` path or the developer's choice at plan approval does |
| an `after:` step that deploys with no `verify:`, or a deploy the session runs by hand | 0.51.0 | `paths`, `batch`, `safe_if`, `verify`, `rollback`, as section 1 proposes | A deploy can then run with nobody watching, and stops only before what cannot be undone |
| no `standards:` key | 0.46.0 | the `standards:` section 1 proposes, or `standards: none` | The reviewer applies only the standards the policy names; without the key it guesses a file name and says so in every report |

Detect from the file itself, not from a version number: a policy carries none, and a project may have
edited the value on purpose. A value that differs from both the old and the new shipped one is the
developer's own — leave it and say so. A new row is added here by whoever changes the meaning of a
policy value, in the same commit that changes it, **and to `hooks/lib/policy_upgrade.py`**, which
carries it into every adopted project at its next session start without anyone re-running `init`:
the rows whose old value is the plugin's own are rewritten in what the session is given, and the
session writes the file where it delivers from (never the hook, which would leave the main
checkout dirty); the ones only the project can fill are asked of the session. This table explains
them; that file applies them.

## 1. Read the repo before asking anything

The point is to arrive with proposals, not a questionnaire. Find out for
yourself:

- **The gate.** Look for `package.json` scripts, `composer.json` scripts, a
  `Makefile`, `pyproject.toml`, `Justfile`, `bin/` or `scripts/` entry points,
  and the CI workflow — CI is the most honest statement of what this project
  considers "green", because it is what actually blocks a merge. Prefer a single
  command that already exists over a chain you invent.
- **What the code treats as dangerous.** Directories named for security, auth,
  permissions, payments, billing, migrations; production configuration; anything
  the CI treats specially. These become the `critical` patterns.
- **What has a contract.** Public API surfaces, repositories, published
  interfaces, serialisation formats. These become `sensitive`.
- **The quick gate.** The part of the gate that tells in seconds whether a small change broke
  something: lint and types on the changed files, the tests beside them. Use a mode the gate
  already has (`--quick`, `lint`, `test:unit`) and time it; when nothing shorter than the gate
  exists, leave it empty, and a small change gets the full one.
- **What the gate never reads.** Notes, memory, prose nothing checks: the `queue.gate_skip`
  patterns. A path a test or a linter opens does not qualify.
- **What a review need not see twice.** Release notes, if the project keeps them in files of their
  own: `queue.review_skip`, whose changes after a PASS do not call for another review.
- **Defaults the code already reveals.** Read a few recent, non-trivial commits
  and a couple of representative modules. Where the codebase consistently does
  something one way, that consistency is a default worth declaring — it is a
  question you will otherwise be asked mid-run.
- **What "delivered" means here.** How finished work reaches the place it is used:
  the deploy command, a release script, a package publish, an install on this
  machine. These become `after: when: integrate` steps, so a session that
  integrates its work also delivers it, with nobody asked and nothing left to
  type. Propose them; a step the developer declares here is approved for good. **The plugin never
  decides a project's release or deploy from here** — it writes down what the project already does,
  under these rules:
  - **call the project's own process, never the raw commands it wraps**: its `/deploy` skill or
    command, its `bin/release` or `make release`, not the `git tag && git push && fly deploy` inside
    it. Migrations, hotfix rules, version bumps and push order stay in that process, which knows
    them; a step that re-types them forks the procedure in two
  - **every step must be safe to run twice**: `integrate.py thaw --retry` re-runs the steps from the
    push after a failure. Read the process for what it does on a second run (a tag that exists, a
    migration already applied, a release already published). If it is not idempotent, propose the
    step with a guard in front of it (`--if-bumped`-style) rather than as it stands, and say which
    part is the risk
  - **a deploy runs with nobody watching, so propose what makes that safe**, from what the project
    has: `paths:` (what production is built from), `batch: on` when a deploy takes longer than a few
    seconds, `verify:` (a health URL, a smoke test, the version the site reports, workers running
    again), `rollback:` (the process's own). When the project has migrations, `safe_if:` is a check
    that reads the ones between `EFFICIENCY_FROM` and `EFFICIENCY_TO` and fails on one that deletes
    or transforms data, or when `EFFICIENCY_FROM` is empty and it cannot tell: propose writing it
    as a small script of the project. Without a `verify:` say plainly that a broken deploy will go
    unnoticed; without a `rollback:`, that it will stay live and stop the queue. The template
    documents each key
  - **no process found, no step proposed.** A project with no deploy or release has nothing to
    deliver beyond the merge; do not invent one
- **Where this project writes down what good code is.** A `CODING_STANDARDS.md`, the code-style part
  of `CONTRIBUTING.md`, a style or architecture guide under `docs/`, the conventions section of
  `CLAUDE.md`, ADRs a change is expected to respect. These become `standards:`, the documents the
  `efficiency:reviewer` agent applies on top of the task's contract — **the framework ships no
  standard of its own**, so a rule this project wrote down and the key does not name is a rule no
  review checks. Name a section (`path#heading`) when the rest of the file is not about code. What a
  linter or formatter enforces is the gate's, not a standard. Nothing written down: propose
  `standards: none`, and say that the review will check the contract only.
- **The irreversible levers.** Deploy and rollback scripts, anything that writes
  to production, destructive data commands. These are **not** `deny` candidates
  by default — see *What a deny is for* below. Note which of them a project
  skill or command already runs: read `.claude/skills/` and `.claude/commands/`.

### What a deny is for

A `deny` rule is absolute. It beats the plugin's hook, the auto-mode classifier,
the project's own skills, and an explicit request from the developer typed in
the same turn. Deny `dep deploy` and `/deploy` can no longer deploy.

Guarding outward-facing commands is already done, and done better, by the
permission mode: the classifier asks before a deploy nobody requested and lets
through one the developer did. A deny adds no safety on top of that; it only
removes the legitimate case. So:

- **propose no deny by default.** Deploy, rollback and release stay with the
  permission mode
- propose one only for a command the developer says must **never** run from a
  session, not even at their own request — a kill switch with `--execute`, a
  production data wipe. Say, with it, that it blocks them and their skills too
- **never deny a command a project skill or command runs.** If a candidate
  appears in `.claude/skills/` or `.claude/commands/`, drop it and say why
- never write into `~/.claude/settings.json`, and never touch the
  classifier's own instructions there: they are the developer's, not the
  project's

## 1b. Check where the plugin could collide with this project

The plugin ships defaults that suit a project with no habits of its own. This project has some.
Read its scripts, commands, CI and branching rules, and report **where a default could collide with
them** — locally, here, from this project's own files. You report; the decision stays in the
project, and nothing is changed on the plugin's account.

Look at:

- **Work on the main branch.** Does the project edit or commit on `main` on purpose — a docs-only
  flow, a bot that commits, a release branch, trunk-based habits? Session isolation
  (`lanes.isolate_sessions: on`) refuses file edits and `git commit` in the main checkout and moves
  the session into a worktree. Name the scripts, commands or CI jobs that would be refused. Where
  the project works that way by design, the fit is `isolate_sessions: off`, or a narrower flow; say
  so and let the developer choose. A developer who gives each terminal its own clone rather than
  several terminals one folder fits `isolate_sessions: auto`: a session alone in its checkout works
  there, and anything that would share one is still moved into a worktree.
- **How the project pushes.** Does it push through a script, a `make` target, a hook, a signed
  push, a branch-naming rule, or a protected branch? With `ship.background: on`, a raw
  `git push` from a session is refused towards `ship.py`; the queue pushes the base itself. Where a
  project's own push pattern would collide with that, name it.
- **The base branch and remote.** `queue.queue_base` (default `main`) and `queue.queue_remote`
  (default `origin`) against what the project really uses: a `master`, a `develop`, a fork remote.
- **Dependencies a fresh worktree lacks.** A lane starts in a new worktree with nothing installed;
  `lanes.worktree_setup` is where `npm ci` or the equivalent goes.
- **The gate against a committed branch.** The integration queue runs the gate on the rebased
  branch **after it is committed**, in a clean tree. A gate that checks only uncommitted changes
  (`git diff` with no base, `git status`, a staged-files scope) finds nothing to check there and
  passes. **Verify it, do not assume it:** read the gate command's script for what it scopes to and,
  where it is safe to run, run it once on a clean tree and see whether it reports checking
  anything. If it checks nothing, find the project's own form that compares the branch to its base
  (a `bin/qa` against a `bin/qa --base main` is the case that showed it) and propose
  it as `queue.queue_gate`, keeping `gate` as the developer's own pre-commit command. If the project
  has no such form, say so plainly: the queue's gate would be decorative.

Put what you found in the proposal of section 2 as a short list — each item the collision, the
file it comes from, and the setting that resolves it — and nothing for a check that came out clean.

## 1c. Find the sources of information an agent can reach

An agent that cannot reach a fact asks the developer for it, and every such question is one the
developer should not have been asked (GOALS.md: agents that reach their data). The inventory in
`.efficiency/tools.md` lists **CLI tools** on this machine. This is the other half: every **source
of information** — a database, a server over SSH, logs, an error tracker, deploy status, analytics,
a report, an MCP server — and how to reach it.

**One fact, one place.** Look for a catalogue the project already keeps before writing one: a
section on production access or data sources in `.claude/`, `docs/` or the README, an `/access-map`
style command's output, a runbook. One may keep one — a *Production access* block in a project
document. If you find one, **use it**: declare it in the policy
frontmatter as `sources: <path>` (`#section` after the path if it is a block of a larger file) and
write nothing else. Do not copy it into a second file.

If there is none, create **`.efficiency/sources.md`**, committed, from what the project reveals:

- the **key names** in `.env*` files, `docker-compose*`, CI variables and deploy config — names
  only, never the values. Never `cat` or Read these files: extract the names with a pattern that
  prints nothing but the name, `grep -ohE '^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*[=:]'
  <files> | tr -d ' =:'` — a `cut` would print a multi-line value's lines whole. A `DATABASE_URL`
  is a database, a `SENTRY_DSN` an error tracker, a `STRIPE_*` a payment API
- `.mcp.json`, by server names and the **names** of each `env` key only — it often holds inline
  tokens, so list it with `python3 -c` over its keys, never Read it — and the MCP servers the
  session already has
- deploy and infrastructure files (`fly.toml`, `Procfile`, `serverless.yml`, Terraform, Kubernetes
  manifests, SSH hosts in `deploy` scripts or docs), log shippers, analytics snippets
- what the docs and runbooks say about where to look when something breaks

Write each source as one entry, in this shape, and nothing longer:

```markdown
# Sources

Where an agent finds a fact instead of asking. One entry per source. **Never a secret**: say where
the credential lives, not what it is.

- **<name>** (<kind: database | server | logs | errors | deploy | analytics | report | mcp | api>)
  — answers: <what question this settles>. Reach: <the command, URL or MCP tool>. Credential:
  <where it lives, e.g. `DATABASE_URL` in `.env.production`, or "ssh agent">. Access: read-only
  | writable.
```

`Access` defaults to **read-only**. A source that can write is catalogued with its true access,
and is **used read-only** unless the developer declared it writable in this file or the policy
(GOALS.md priority 1: nothing that acts on the world and does not undo, unless declared). Say in
the proposal which sources you found writable, so the developer can declare one.

Show the catalogue in the proposal of section 2 with the rest. A source you could not verify from
a file goes in marked `unverified`, rather than left out or presented as certain.

## 2. Propose, in one pass

Show the developer, compactly:

- the gate command you propose, and why that one
- the `critical` and `sensitive` patterns, each with the reason it qualifies
- the `levels:`: the quick gate with its measured time beside the full gate's, and the paths that
  need no gate
- the `standards:` the review will apply, each with where you found it, or `none`
- five to ten **declared defaults**, each actionable without context. These are
  the single biggest lever in the whole framework — most questions a developer
  gets asked are not decisions, they are defaults nobody wrote down — and they
  are also what a developer would never sit down and write unprompted. Propose
  them from what the code already does, concretely enough to act on
- the `after:` steps that deliver integrated work, from *What "delivered" means
  here*
- where the plugin could collide with this project, from section 1b, and the gate that actually
  checks a committed branch
- the policy migration, if section 0b found one
- the sources of information an agent can reach, from section 1c
- the `deny` rules, if any survived *What a deny is for* — usually none — and
  the outward-facing commands you found and left to the permission mode
- the spend ceiling: `task_usd` stays at its shipped value until a run has been
  measured — say so rather than inventing a number. It is a safety net, wide on
  purpose. It is a standard task's; `tier_multiplier` scales it for the other
  tiers, and `run_multiplier` for a long or very long run
- the `parallel` block, at its shipped values: it decides when a run trades
  cost for time by running a wave of independent tasks as parallel subagents.
  `default_mode: auto` lets each plan decide; `max_agents: 1` opts the project
  out of parallel runs altogether

Ask for corrections **once**, in a single exchange. If the developer confirms or
says nothing needs changing, proceed. Do not walk them through the file field by
field: that is the interruption this framework exists to remove, and doing it
during setup sets the wrong expectation for everything after.

**A gate you cannot find is the one thing worth blocking on.** Without it
`/efficiency:run` refuses to start, by design. If the project genuinely has no
gate command, say plainly that autonomy is unavailable until it has one, and
offer to help write the smallest real one — a type check, or the test command
that already exists.

## 3. Write

**`.efficiency/policy.md`** — write it from the skeleton below, with your
proposals filled in. If it already exists, **do not overwrite it**: show a diff of
what you would change and let the developer choose. This file is theirs.

The skeleton is written out here rather than copied from the plugin's own
`templates/` on purpose. **A session cannot read anything outside the project it
is working in**, and is never told where the plugin lives — so an instruction to
copy a template from there is one nobody could follow. Measured, on the first
adopter who tried.

````markdown
---
gate: "<the command a developer runs before committing>"
standards: [<path or path#section>, ...]   # or: none — what the reviewer applies beyond the contract

budget:
  continuations: 40          # automatic restarts for the whole run
  gate_retries: 2            # repair attempts on the same red gate
  basket_usd: 0              # a period's worth of usage; 0 until measured
  task_pct: 20               # per-task ceiling, as a share of the basket
  task_usd: 40.00            # standard task's ceiling while basket_usd is 0
  tier_multiplier: { mechanical: 0.5, standard: 1, hard: 2, sensitive: 2, critical: 4 }
  run_multiplier: { normal: 1, long: 2, very_long: 4 }   # a larger run gets more, of both
  run_size: { long: 6, very_long: 16 }                   # from this many tasks
  idle_share: { haiku: 50, sonnet: 50, opus: 75 }        # % of the task's ceiling, by model, before asking if it goes anywhere

parallel:
  default_mode: auto         # auto | economy | fast
  min_wave: 2                # fast needs a wave this wide...
  min_serial_minutes: 2      # ...and this much serial work, waiting included
  max_agents: 10             # 1 opts out of parallel runs

tiers:                       # only the exceptions; everything else is "standard"
  critical: []               # being wrong here is expensive and slow to discover
  sensitive: []              # has a contract someone else depends on

levels:                      # how much checking a change gets, judged again on the real diff
  quick_gate: ""             # small changes run this; empty: they get the full gate
  small_lines: 50            # outside the tiers above

queue:
  gate_skip: []              # paths no check reads: they land with no gate
  review_skip: []            # release notes: changing one after a PASS keeps it

routing:
  mechanical: { implement: haiku,  review: none, ask: never }
  standard:   { implement: sonnet, review: none, ask: never }
  sensitive:  { implement: sonnet, review: none, ask: never }
  hard:       { implement: opus,   review: none, ask: never }   # by judgement, not by path
  critical:   { design: opus, implement: opus, review: opus, ask: on_review_blocked }

stop_for:                    # the ONLY legitimate interruptions
  - irreversible_or_outward_facing
  - critical_tier_gate
  - undeclared_decision_that_changes_the_deliverable
  - gate_red_after_retries
  - missing_secret_or_access
---

# Declared defaults

The answers to questions you would otherwise be asked mid-run. A default earns
its place only if it is **actionable without context**.

- <one per line, read off what this repo already does>
````

**`.claude/settings.json`** — merge in the permission rules. Most prompts are
already gone without them: the plugin's `PreToolUse` hook allows non-destructive
Bash itself (`git commit`, `git push` without force, read-only commands) in any
project with a policy, unless the policy says `auto_allow: off`. What the fence
still adds is the project's own rules, and above all its **deny** list, which
beats the hook. This is the only invasive write the framework makes, so treat it
that way:

- read the existing file first; never clobber it
- add only; never remove or rewrite an existing rule — with one exception: a
  `deny` that blocks a command a project skill or command runs (often written by
  an earlier `init`, before 0.33.0). Name each one with the skill it breaks and
  offer to remove it; remove only the ones the developer confirms
- report every rule you added, one per line, with the reason
- **expect the write to be refused, and know why.** Writes into `.claude/` are
  governed by the session's permission mode: refused under `acceptEdits` and
  `dontAsk`, allowed under `auto` and `bypassPermissions` — measured across
  `Write`, `Edit` and `Bash` alike, which rules out working around it by
  switching tool. This is the one thing in the whole setup you cannot do for the
  developer in every session. So:

  - try the write
  - if it is refused, **say which of the two it is**: print the exact JSON to
    paste, *and* say that re-running `/efficiency:init` in `auto` mode will
    install it without the paste. A developer told only "I could not write it"
    reads a broken framework; one told "your permission mode forbids this
    directory, here are both ways out" reads a constraint with a handle on it
  - either way, do not stop setting up. The fence is the one artefact the
    framework can live without having installed automatically — everything else
    it writes lives in `.efficiency/` precisely so it never depends on this
- **also offer the status line**, in the same pass and in one line: it keeps the
  backlog count and its top three items permanently under the prompt, instead of
  announced once at session start and gone. Add it **only if `statusLine` is
  absent** — a developer who already has one has made the decision this is
  arguing for, and replacing it would be rude. If they decline, put
  `statusline: off` in the policy frontmatter so nothing raises it again.

  ```json
  {
    "statusLine": {
      "type": "command",
      "command": "python3 \"$CLAUDE_PROJECT_DIR/.efficiency/statusline.py\"",
      "padding": 0
    }
  }
  ```

  Unlike everything else here, **this one is live the moment it is saved** — a
  status line is read per render, not bound at session start. The script it
  names is written by the `SessionStart` hook, so it appears from the next
  session on; say that if the line is blank at first.

  The first line it prints is the session itself: model, branch, how full the
  context is, what the session has spent, the five-hour limit. Say so when
  offering it, because a project's `statusLine` overrides the developer's own
  in `~/.claude/settings.json` — if they already have a personal bar, this one
  replaces it here, and they should know what it shows before saying yes.
- **set the `Signals` output style by default**, and say so in one line that also says how to
  opt out: replies open with the result, then split into short sections behind coloured markers
  — outcome, problem, warning, the developer's call, next step — so the one decision they are
  needed for cannot hide in a paragraph (GOALS.md: readable at first glance). The labels are
  written in the developer's language. It is a personal preference, not a project rule, so it
  goes in **`.claude/settings.local.json`**, which is not committed:

  ```json
  { "outputStyle": "efficiency:Signals" }
  ```

  The opt-out is one line, and you say it in the same breath: *"Replies use the Signals style;
  say `no signals` and I remove it."* On that reply, delete the key and put `signals: off` in
  the policy frontmatter so a re-run of `init` does not set it again — that line is in a committed
  file, so it opts out the whole team: say so. Do not ask first: setting
  a default and offering the way out costs the developer nothing, asking costs them a turn.

  The name needs the `efficiency:` prefix — without it the platform resolves
  nothing and falls back to the default silently. Set it **only if no
  `outputStyle` is set** in either project settings file and the policy does not say
  `signals: off`: a developer who chose another style has made the decision this is
  arguing for. It applies from the next session: a style is part of the system prompt,
  which is fixed when the session starts.
- **on macOS, say what keep-awake does, and offer the lid** — in the same pass, in
  a few lines. Nothing to install: the plugin's keep-awake hook is already on, in
  every session, and keeps the Mac from sleeping on idle while Claude works, on
  mains or battery, until the turn and its background commands end. Its diary is
  `~/.claude/efficiency-keep-awake/log`. Check `~/.claude/settings.json` for a
  hook naming `keep-awake.sh`: if one is there, say it must go, because two
  keep-awakes give the lid back behind each other's back.

  Two things are the developer's, never yours — they touch system settings and
  privileges, and a session cannot write outside the project anyway. Give the
  commands, run none of them:

  - power settings that keep the lid out of it when not needed: no idle sleep on
    mains, the usual saving on battery —
    `sudo pmset -c sleep 0` and `sudo pmset -b displaysleep 5 sleep 15`;
  - **the lid, opt-in**: while Claude works, closing the lid does not suspend; when
    the last session finishes, closing it suspends again, and a lid already closed
    suspends at once. It needs a sudoers rule allowing exactly
    `pmset -a disablesleep 0` and `1`, and a config file:

    ```bash
    echo "$USER ALL=(root) NOPASSWD: /usr/bin/pmset -a disablesleep 0, /usr/bin/pmset -a disablesleep 1" \
      | sudo tee /etc/sudoers.d/claude-pmset >/dev/null \
      && sudo chmod 440 /etc/sudoers.d/claude-pmset && sudo visudo -c -f /etc/sudoers.d/claude-pmset
    mkdir -p ~/.claude/efficiency-keep-awake && echo '{"lid": true}' > ~/.claude/efficiency-keep-awake/config.json
    ```

    State the risks with it, plainly: a fanless laptop closed in a bag under load
    heats up and throttles — fine between rooms, not for hours in a backpack; with
    the lid closed it drains the battery like an open one; and a session left
    halfway through a turn holds it for 10 more minutes of silence — or, if a
    command of Claude's is still running, until that command ends, 8 hours at most.
    `{"enabled": false}` in the same file turns keep-awake off entirely.
- if the file has rules that conflict with what you would add, say so and let
  the developer resolve it

**`.efficiency/tools.md`** — nothing to do. The `SessionStart` hook writes it
itself, and refreshes it when it ages past a week. It lists the operational tools
this machine has, and every session is told to use them instead of writing a
script. **Gitignored**: it describes a machine, not a project.

It will be there from the next session on. Mention that, and if something
obviously useful for this project's stack is missing — a document pipeline
without `pandoc`, media work without `ffmpeg` — say so once and offer to install
it. Do not install anything unasked.

**One absence is worth raising by name, in every project: a PDF-to-Markdown
converter.** Unlike the rest of the inventory this is not stack-specific. A
session handed a PDF with nothing installed reads it as page images at about
**1,300 tokens per page, whatever is printed on them** — a near-empty page costs
the same as a full one, measured. Two tools, and the project wants both, because
they are not alternatives:

```bash
command -v docling marker_single          # either one is enough to start
python3 -c 'import sys; print(sys.version_info[:2])'   # 3.10+ is required
```

- **`pip install docling`** — the default, for everyday documents. MIT, runs on
  CPU, keeps tables and figures.
- **`pip install marker-pdf`** — the second opinion, for complex tables,
  formulas and image-heavy pages, where docling's output comes out visibly
  wrong. Heavier, slower, GPL-3.0, and it wants a GPU to be quick — which is why
  it is the one you reach for second, not the one you standardise on.

**Check the Python version before offering either, because pip will not.** Both
need 3.10 or newer, and a Mac's `/usr/bin/python3` is frequently older. On 3.9
the install does not fail: it silently resolves to the last release that still
supported 3.9 — `pip3 download docling --no-deps` returns `docling-2.69.1` — and
the developer ends up with an old converter nobody mentioned. Where the
interpreter is too old, say that the real prerequisite is a newer Python
(`brew install python@3.12`, or `uv`/`pipx`), and that it is a bigger ask than
one line. Then let them decide.

**`.efficiency/sources.md`** (or the project's own catalogue, named by `sources:` in the policy) —
write it from section 1c, committed: unlike `tools.md` it describes the project, not a machine.

**The backlog** — write this if neither the shared file nor a tracked `.efficiency/backlog.md`
exists. It goes to `$(git rev-parse --path-format=absolute --git-common-dir)/efficiency/backlog.md`
(`.efficiency/backlog.md` outside git): **not committed**, and shared by every worktree of the
repository, so filing an entry never dirties a checkout. `/efficiency:backlog` explains why.
A project that still tracks `.efficiency/backlog.md` needs nothing from `init`: the `SessionStart`
hook moves its entries into the shared file by itself and removes the tracked one in a lane's own
commit (`hooks/lib/backlog_migrate.py`).

````markdown
# Backlog

Things found while doing something else. **Each entry is work for a fresh
session**, not for the one that found it.

## Open

<!-- - [ ] YYYY-MM-DD · what, in one line · found while: what you were doing -->

## Closed
````

**`.gitignore`** — add `.efficiency/run.md`, `.efficiency/autopilot.json`,
`.efficiency/tools.md`, `.efficiency/statusline.py`, `.efficiency/ship.py`,
`.efficiency/lanes.py`, `.efficiency/integrate.py`, `.efficiency/activity.py`,
`.efficiency/midturn-cache.json`,
`.efficiency/.worktree-setup` and `.claude/worktrees/` — where Claude Code puts every lane's
worktree.
The policy travels with the repo; the run state and the hook's own counters do
not.

**Not `.claude/`, and not `CLAUDE.md`.** Everything this framework writes lives
in `.efficiency/` at the project root, because **whether Claude Code accepts a
write into `.claude/` depends on the session's permission mode** — refused under
`acceptEdits` and `dontAsk`, allowed under `auto` and `bypassPermissions`,
identically across `Write`, `Edit` and `Bash`, and not liftable by naming the
tool in an allow rule. Files the model has to update every session cannot live
somewhere that works in half of them. And the policy is injected into every
session by the `SessionStart` hook, so there is nothing to `@`-include and no
copy to drift.

**The commit signature** — offer it in one line: *"Sign Claude's commits with the session that
made them? It installs a `prepare-commit-msg` hook; your own commits are untouched."* On yes, run
`python3 .efficiency/lanes.py install-git-hook` once `.efficiency/lanes.py` exists (it appears at
the next session start). It refuses, and says what to add instead, when the repository already has
a `prepare-commit-msg` hook or a hook manager (`core.hooksPath`): never work around that.

## 4. Say what happens next

Four things, briefly:

- **From the next session on, `.efficiency/policy.md` is loaded automatically** —
  the tiers, the routing, the `stop_for` list and the declared defaults all reach
  every session alongside the autonomy charter. Nothing to `@`-include, nothing
  in their `CLAUDE.md` to keep in step. Editing the policy changes the next
  session; it costs roughly 2,000 tokens per session, so keep it lean.
- **Hooks load at session start**, so none of this is live until Claude Code is
  restarted. Say it explicitly — a run that silently fails to continue looks like
  a broken framework rather than an unrestarted session.
- **Offer the two verification commands for the developer to run**, using the
  plugin path given to you at session start — you cannot run them yourself, since
  nothing outside this project is reachable from a session:
  `check-install.sh .` for the install, and `autopilot-stop.py --selftest` for the
  autopilot's plumbing. The second is also what to run after any upgrade, because
  the way this framework breaks is silently.
- **Work found along the way goes to the shared backlog** (`/efficiency:backlog`), not into the
  session that found it. Open items are announced at the start of every session
  afterwards and, if they took the status line, stay under the prompt for as
  long as they are open. Say this: it is the habit that keeps a session
  reviewable, and the status line is what stops a deferral becoming a deletion.
- **They do not have to learn the commands.** Telling Claude to carry work
  through to the end — in any words, in any language — arms the same machinery
  that `/efficiency:plan-run` does. The commands are there for work worth
  planning deliberately.
