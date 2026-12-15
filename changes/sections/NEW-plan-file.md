Added: **2026-12-15** · Claude Code **2.1.347** — § NEW-plan-file, the plan file of a session in the main checkout.

## NEW-plan-file. Where plan mode writes, and what becomes of the plan in a worktree

Measured **2026-12-15** on **2.1.347** with `scripts/probes/plan-file.sh` (Sonnet, about $0.13).
A project that sets `plansDirectory` inside the repository has plan mode writing a trackable file
in the main checkout. The isolation refusal stopped that write; the session left plan mode anyway,
and its plan had never been saved. Letting the write through rests on this:

| Question | Measured |
|---|---|
| Can a hook tell that a write is made in plan mode? | **Yes.** `PreToolUse` on the plan's `Write` carries `permission_mode: plan`; after `ExitPlanMode` it is the session's mode again. |
| Where is the plan written? | Directly in `plansDirectory`, resolved against the session's checkout, as a `.md` file. |
| After `EnterWorktree`, where does plan mode look for the same plan? | **In the worktree**, under the same name: `plansDirectory` is resolved again. With the file moved there, the session read it, edited it and left plan mode. |
| Does `/clear` change who the session is? | The `session_id` changes; the process, with its file under `~/.claude/sessions`, stays. |
| Can a headless session leave plan mode? | Only with somebody to approve: plain `claude -p` is not offered `ExitPlanMode`. The probe answers through `--permission-prompt-tool stdio`. |

So `lanes.plan_granted` lets the plan be written where the session is and records it, the queue does
not count a recorded plan as a dirty checkout, and `lanes.carry_plan` moves it on the session's
first call in its worktree, where it is committed with the work.

Verified: 2026-12-15 · Claude Code 2.1.347 · `scripts/probes/plan-file.sh`
