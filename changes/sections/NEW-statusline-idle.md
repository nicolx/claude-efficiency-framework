Added: **2026-12-18** · Claude Code **2.1.352** — § NEW-statusline-idle, idle status line redraws.

## NEW-statusline-idle. An idle session does not redraw its status line

Measured **2026-12-18** on **2.1.352** with `scripts/probes/statusline-idle.sh`, which opens a real
interactive session in a pseudo-terminal, with a recorder as its `statusLine` passed through
`--settings`, answers the trust question, submits nothing, and counts the recorder's runs while the
session sits idle for 20 seconds.

| Question | Measured |
|---|---|
| Runs while the session starts | **2–3** |
| Runs in 20 s idle, no `refreshInterval` | **0** |
| Runs in 20 s idle, `refreshInterval: 5` | **0** |
| Runs in 20 s idle, `refreshInterval: 5000` | **0** |

§ 12's "every 0.3–2.5 s" is the rate while the conversation moves. When it stops, the line stays as
it was last drawn, for as long as nobody types: a line that read "waiting for the gate of ntbot 8m"
was still on screen eight minutes after the wait had ended (G-STATUSLINE-STALE). No setting changes
that, so a line that describes work in progress says when it was written: `hooks/statusline.py`
ends the background-work line with `at HH:MM`.

Verified: 2026-12-18 · Claude Code 2.1.352 · `scripts/probes/statusline-idle.sh`
