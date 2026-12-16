bump: minor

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
