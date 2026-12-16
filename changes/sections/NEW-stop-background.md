Added: **2026-12-16** · Claude Code **2.1.348** — § NEW-stop-background, work a `Stop` hook sees.

## NEW-stop-background. What a `Stop` hook is told of the work still running when a turn ends

The autopilot ran its gate at every turn end, also while a background subagent was still writing in
the tree it judged. Whether a hook can know that one is running had never been measured: § 1 saw
`background_tasks` only empty.

One headless Haiku session started a background shell and a background subagent, then ended its turn.

| Question | Measured |
|---|---|
| What `background_tasks` holds | one object per task: `id`, `type` (`shell` or `subagent`), `status` (`running`), `description`; a shell also has `command`, a subagent `agent_type` |
| Is a running subagent told apart from a shell | **yes**, by `type` |
| Does the session wake when the subagent ends | **yes**: a new turn, and at its end a second `Stop` payload without it |
| And when the shell ends | **yes**: a third turn and payload, with the list empty |
| What is left when nothing runs | an empty list |

So a hook can let the turn end while a subagent works and lose nothing: the next `Stop` comes by
itself. `hooks/autopilot-stop.py` does that for subagents and for the framework's own deliveries, and
not for other shells, which may never end.

Verified: 2026-12-16 · Claude Code 2.1.348 · `scripts/probes/stop-background.sh`
