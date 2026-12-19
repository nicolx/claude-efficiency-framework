Added: **2026-12-19** · Claude Code **2.1.353** — § NEW-plugin-hot-reload, plugin version after `/clear`.

## NEW-plugin-hot-reload. Which plugin version an open session runs after an update

Measured **2026-12-19** on **2.1.353** with
`scripts/probes/plugin-hot-reload.sh`: a throwaway plugin whose `SessionStart` hook logs its version,
its `source` and `CLAUDE_PLUGIN_ROOT`, installed at 0.0.1 at project scope; a headless Haiku
session kept open on stream-json input; 0.0.2 installed by `claude plugin update` while it ran.

| Event in the session, after the update | `SessionStart` fires? | Version that ran |
|---|---|---|
| `/clear` | yes, `source: clear` | **0.0.1**, from the 0.0.1 cache directory |
| `/compact` | yes, `source: compact` | **0.0.1** |
| the session ended and `--resume`d | yes, `source: resume` | **0.0.2**, from the 0.0.2 cache directory |

So nothing short of a new process reconfigures a session: `/clear` and `/compact` re-run the hooks of
the version the process loaded, whose cache directory stays on disk. Resuming the same conversation
(`claude --resume`, or `/resume` from a new `claude`) is enough, and keeps its history. A
stream-json session does not end when its stdin closes; the probe ends it.

Verified: 2026-12-19 · Claude Code 2.1.353 · `scripts/probes/plugin-hot-reload.sh`
