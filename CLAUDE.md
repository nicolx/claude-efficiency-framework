# Working ON claude-efficiency-framework

Instructions for Claude Code when the task is **developing this plugin**, not using it.

If you are in a project that has *adopted* the framework, this file is not what applies: read
`.efficiency/policy.md` for the policy and let the `SessionStart` hook supply the charter.

**Read `GOALS.md` first.** It says what the framework is for and which goal wins when two conflict.
The rules below say how to work; they serve those goals and never justify a stop of their own. When
a rule here seems to require a person at a terminal or a confirmation before work lands, the design
is wrong, not the goal.

## What this repo is

A Claude Code **plugin**, distributed through its own marketplace manifest. It ships documents,
skills, agents, its Python hooks and the status line they deploy — no application code.

| Path | Audience | Role |
|---|---|---|
| `AUTONOMY-CHARTER.md` (+ `-LANE`, `-RUN`) | consumers | The core is injected into every adopting session by `hooks/session-start.py`; the lane and run sections only into a lane or an active run. Loaded constantly, so every line is paid for repeatedly. |
| `agents/*.md` | consumers | Pinned-model subagents. The `model:` field is the framework's whole premise. |
| `skills/*/SKILL.md` | consumers | Invoked as `/efficiency:<name>`. |
| `output-styles/*.md` | consumers | Selected as `efficiency:<Name>`, never by bare name. Opt-in, offered by `init`. |
| `hooks/` | consumers | The autopilot, the charter carrier, the spend meter, the backlog status line, keep-awake. The only executable code here. `statusline.py` is not a hook: `session-start.py` copies it into the project, because the status line command is never told where the plugin is. |
| `templates/` | consumers | Scaffolding the **project** owns once written. Never overwritten. |
| `docs/verified-platform-behaviour.md` | this repo | The measured facts the design rests on. |
| `scripts/probes/` | this repo | How to measure them again. |
| `scripts/release.sh` | this repo | The only supported way to cut a release. Rule 6's second half. |
| `scripts/install-local.sh` | this repo | Brings this machine's installed plugin up to the release just cut. |
| `GOALS.md` | this repo | The mission, the priority order, the principles and how a regression on each shows. |
| `CLAUDE.md` | this repo | This file. It never travels into a consumer session. |

## Rules

### 1. Measure the platform, do not cite it

Every load-bearing claim about Claude Code in this repo was measured on a real session, and the
probe that measured it is committed. The documentation was wrong or silent on three facts that
decide the design — the block cap's progress condition, `transcript_path` on `Stop`, and where
subagent turns live.

So: before building on a platform behaviour, probe it. Then record the result in
`docs/verified-platform-behaviour.md` **with its date and method**, and add the probe to
`scripts/probes/`. A number nobody can re-derive becomes folklore at the next release.

Re-measuring is not a task for a person. When the gate says sections are due after a Claude Code
upgrade, run `python3 scripts/lib/remeasure.py`: it runs the cheap headless probes under a spend cap
and moves the `Verified:` line of each one that confirmed. A section it reports `CHANGED` is the
platform telling you the document is wrong, and fixing it is the work. Every probe declares how to
re-run it in a `# remeasure:` header line (or `manual`, which is never run); a new probe needs one.
The behaviour suite in `evals/` is the same idea one level up: `bash scripts/evals.sh`.

### 2. The hook is never fatal for its own defects

A broken hook must not stand between a developer and their work. On any internal failure it reports
and exits 0. The single thing that authorises it to block is a live run with work left.

The one deliberate exception is **fail-closed on a blind guard**: if spend cannot be measured, the
run stops. An unmeasured ceiling is not a ceiling. Note that stopping a run is not the same as
wedging a session — the turn still ends.

### 3. The model does not hold its own leash

Counters are read, incremented and written by `hooks/autopilot-stop.py`. Nothing that a model can
edit may extend a run. If a change would let the model raise its own budget, it is wrong however
convenient.

### 4. Every guard needs a test that proves it stops something

`hooks/selftest.py` invokes the hook as a real subprocess against a throwaway project and asserts on
what it printed *and* what it wrote back. A new guard without a case that shows it firing is
decorative — and the two worst bugs found so far (subagent spend invisible, dated model ids priced
as the fallback) were both caught by a case, not by reading.

### 5. This is not a quality framework

It answers *who does the work, on which model, and when is the human needed*. It does not define
what good code is. If a proposal is review doctrine or a coding principle, it belongs in whatever
standards document a project declares, not here. `agents/reviewer.md` measures one thing: does the
diff do what the task said, and only that.

### 6. Version every change to a shipped artefact — and then actually release it

A branch that changes a shipped artefact adds a **release fragment**, `changes/<name>.md`: a
`bump: patch|minor|major` line, then its `### Added/Fixed/Changed` entries. It never writes the
number. `VERSION`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and the
`CHANGELOG.md` section belong to the integration queue: its stamp (`queue.queue_stamp` in
`.efficiency/policy.md`) runs `scripts/lib/fragments.py apply` under the lock, on the rebased branch,
and commits the release there. A new measurement is the same: it is written as
`changes/sections/NEW-<slug>.md` and referred to as `§ NEW-<slug>`, and
`scripts/lib/new-sections.py apply` gives it its number. The format of each is defined in that
script's docstring, nowhere else.

Before this, every branch bumped all three files itself, and two sessions in parallel collided on
them whatever their work was: rebases, renamed versions, renumbered sections and a fresh review for
every new tip. `scripts/qa.sh` runs `fragments.py check`, which fails a branch that changes a shipped
path with no fragment or edits a file the stamp owns, because a consumer pins by ref and a silent
change is a change to their sessions.

Bumping used to be the whole rule, and that cost six releases. 0.14.0 through 0.18.1 were
bumped, announced and committed exactly as the rule then said, and not one of them was ever tagged or
pushed: consumers resolve `ref`, so `origin` went on serving 0.13.0 while the changelog described
work nobody could install. Nothing caught it, because the gate compared five copies of the version
inside the working tree and never asked git whether the release existed.

So the rule has a second half. A version is not released by committing it:

```bash
bash scripts/release.sh          # gate, changelog, tag, push, then verify the ref on origin
```

Nobody runs it by hand any more. `.efficiency/policy.md` declares it `after: when: integrate` with
`--if-bumped`, so an integration whose stamp bumped `VERSION` releases it, and any other
integration leaves it a no-op. The next step, `scripts/install-local.sh`, updates the plugin installed on this
machine, because a release this machine does not run is not finished. Deliver a release the way you
deliver any work: `python3 .efficiency/lanes.py integrate --wait` from your worktree.

The tag it cuts points at a **distribution commit**, made by `scripts/lib/distribution.py`: the files
a consumer installs and nothing else, as a child of HEAD. That file is where "what is distributed"
is defined.

`scripts/lib/check-release-tag.py` holds the invariant between releases — every version `VERSION`
has ever held has a tag, at a tree whose `VERSION` agrees. The version currently in flight is exempt,
because the commit that bumps to X cannot already carry a tag pointing at itself; that leaves one
release's worth of hole, and `release.sh` is what closes it.

Not every change is a release, and that is the hole the rule leaves. Work under `scripts/`, `docs/`
or in this file changes nothing a consumer receives, so it does not bump — its fragment says
`bump: none`, and the stamp files it under `[Unreleased]`, then moves it into the next release it
cuts. When that section was written by hand nothing was responsible for moving it out. By 0.19.0
three of that section's four entries were already inside the tag `origin` was serving. So
`[Unreleased]` now has one checkable meaning, **committed and not yet inside any tag**, and
`scripts/lib/check-changelog.py` makes `release.sh` refuse to cut a tag while it has entries. Only
its selftest runs at the gate: between releases a full `[Unreleased]` is exactly right.

`scripts/lib/check-published-tree.py` holds the other half: that the tree at that tag is the one the
gate checked. `check-install.sh` validates this disk, and nobody installs this disk. A shipped file
that is untracked or gitignored works here and is absent there, and the hook it belongs to leaves no
trace when it does not run.

What no script can close: the session that writes a release never runs it. Hooks, the charter and
output styles load at session start, so a rule added today is followed only by a session opened
after it. That is accepted rather than engineered around — a headless session could prove the
charter is injected, not that it is obeyed — and `release.sh` ends by saying so. Watch one reply in
a fresh session before announcing a release that changes behaviour.

### 7. One fact, one place

A path written in prose is a live reference. A statement duplicated in two files will be wrong in
one of them after the next change. `scripts/lib/check-paths.py` catches the paths; the rest is
discipline.

## Gate

```bash
bash scripts/qa.sh
```

Green before every commit. It exits **2** for "passed what could run" rather than 0, because a check
that did not run looks exactly like a check that passed.

A review of a change to this repo asks one question beyond the task's criteria: **does it add a
stop, a confirmation or a command for the developer — and if so, which decision of theirs alone
does it protect?** No answer means the change is a regression on `GOALS.md`, however good it is.

## Conventions

- **Language:** every shipped document is in English, whatever language the conversation is in.
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`).
- **Dependencies:** `python3` only. No packages to install.
- **Dogfooding:** this repo should be able to adopt its own framework. Where it cannot, that is a
  finding about the framework.
