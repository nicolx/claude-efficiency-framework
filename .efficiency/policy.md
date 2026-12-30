---
gate: "bash scripts/qa.sh"
standards: none           # CLAUDE.md rule 5: this repo is not a quality framework
upgrades_declined: [levels]   # no quicker gate than qa.sh exists here: every change runs it whole

lanes:
  isolate_sessions: auto     # a session alone in its checkout works there; otherwise a worktree
  lane_permission_mode: auto
queue:
  # This gate exits 2 for "passed what could run" (skips it cannot run here,
  # such as the release tag in flight); integration accepts that, not a failure.
  queue_gate: "bash scripts/qa.sh; test $? -eq 0 -o $? -eq 2"
  # The release is written here, under the lock, never on a branch: pending
  # measurement sections get their numbers, release fragments (changes/*.md)
  # become the version and the CHANGELOG section (CLAUDE.md rule 6).
  queue_stamp: "python3 scripts/lib/new-sections.py apply && python3 scripts/lib/fragments.py apply"
  review_skip: ["changes/**"]   # a release note reworded after the PASS is not a new review

# What "delivered" means here. An integration whose stamp bumps VERSION releases
# it — tag, push, verify on origin (CLAUDE.md rule 6) — and then brings the
# plugin installed on this machine up to it. Any other integration is a no-op
# for both steps.
after:
  - when: integrate
    run: "bash scripts/release.sh --if-bumped"
    label: release
  - when: integrate
    run: "bash scripts/install-local.sh"
    label: install

budget:
  continuations: 40
  gate_retries: 2
  basket_usd: 0
  task_pct: 20
  task_usd: 40.00
  # The ceilings above are checkpoints judged by this model, not hard stops
  # (GOALS.md: recovery, bounded, over a stop). The shipped default.
  supervisor: sonnet

tiers:
  critical:
    # The autopilot decides when a run keeps going and when it stops. A defect
    # here spends money unattended or wedges a session, and neither shows up
    # until it has already happened.
    - "hooks/autopilot-stop.py"
    # Holds the review proof: what decides whether a critical branch may integrate.
    - "hooks/integrate.py"
    - "hooks/lib/spend.py"
    - "hooks/hooks.json"
  sensitive:
    # Contracts other projects depend on: prices the ceiling is computed from,
    # scaffolding a consumer owns after first write, and text injected into
    # every adopting session.
    - "hooks/lib/model-costs.json"
    - "templates/**"
    - "AUTONOMY-CHARTER.md"
    - "hooks/session-start.py"

# No `levels:` quick_gate: everything here ships, and the paid suite already runs only when its inputs change.

routing:
  mechanical: { implement: haiku,  review: none, ask: never }
  standard:   { implement: sonnet, review: none, ask: never }
  sensitive:  { implement: sonnet, review: none, ask: never }
  hard:       { implement: opus,   review: none, ask: never }   # by judgement, not by path
  critical:   { design: opus, implement: opus, review: opus, ask: on_review_blocked }

stop_for:
  - irreversible_or_outward_facing
  - critical_tier_gate
  - undeclared_decision_that_changes_the_deliverable
  - gate_red_after_retries
  - missing_secret_or_access
---

# Declared defaults

Read from what this repo already does, so the same question does not get asked
twice.

- **Measure the platform, never cite it.** Before relying on a Claude Code
  behaviour, write a probe under `scripts/probes/`, run it, and record the
  result in `docs/verified-platform-behaviour.md` with its date and method.
- **A new guard needs a case that shows it firing.** Add it to
  `hooks/selftest.py`, which invokes the hook as a real subprocess against a
  throwaway project. A guard without such a case is decorative.
- **A check that cannot fail is not a check.** When adding one to
  `scripts/qa.sh`, prove it red once before leaving it green.
- **The hook is never fatal for its own defects** — report and exit 0. The sole
  exception is a blind guard, which fails closed and stops the run.
- **Nothing a model can edit may extend a run.** Counters belong to the hook.
- **Shipped documents are in English**, whatever language the conversation uses.
- **Python only, standard library only.** No package to install.
- **A shipped change carries a release fragment, never a version**, and a new
  measurement a pending section: the queue's stamp numbers both. Formats and the
  files the stamp owns: `scripts/lib/fragments.py` and `scripts/lib/new-sections.py`.
- **Prefer extending an existing file over adding a parallel one**, and match the
  comment density and idiom already in it.
