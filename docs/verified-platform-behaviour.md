# Verified platform behaviour

Every claim here was **measured on this machine**, not read in documentation. Each entry carries the
date, the Claude Code version, and the method, so it can be re-run when a release moves the ground.

Re-measure before trusting any of it after a Claude Code upgrade. The probes live in
`scripts/probes/` and take a couple of minutes and a few cents of Haiku.

First measured: **2026-09-05** · Claude Code **2.1.261** · macOS 23.3.0
Re-measured: **2026-10-10** · Claude Code **2.1.289** — § 3 unchanged, § 7 **expired**, § 9 corrected.
Added: **2026-10-10** · Claude Code **2.1.296** — § 12, the status line.
Corrected: **2026-10-10** · Claude Code **2.1.296** — § 9 **rewritten**: the refusal is real, but it
is governed by the permission mode, not by the tool, and it does not hold in all four.
Added: **2026-10-11** · Claude Code **2.1.296** — § 17, stopping a turn from the inside.
Re-measured: **2026-10-11** · Claude Code **2.1.296** — § 2 **re-run against the real autopilot** and
extended, § 3 row A2 and § 4 confirmed. The probe the original measurement never committed now exists.
Re-measured: **2026-10-18** · Claude Code **2.1.302** — every headless probe re-run with the developer's
`~/.claude/settings.json` shut out by `--setting-sources project,local`, which until then had reached
every session but two. §§ 2, 3, 7, 15, 16, 17 unchanged; § 9 two `Bash` cells moved; § 14 re-measured;
§ 19 added, the first run of `efficiency:fanout`. Later the same day §§ 1, 4 and 5 were re-run, as
the first version-keyed staleness check asked: unchanged, except a new `effort` key in the `Stop`
payload. § 20 added: where fanning out starts to save wall time.
Added: **2026-10-21** · Claude Code **2.1.305** — § 21, a hook granting a permission.
Added: **2026-10-21** · Claude Code **2.1.306** — § 22, a hook asking a second model for a verdict.
Added: **2026-10-21** · Claude Code **2.1.306** — § 23, checkpoints end to end.
Added: **2026-10-21** · Claude Code **2.1.306** — § 24, the dialogue language.
Added: **2026-12-09** · Claude Code **2.1.341** — § 25, keeping a Mac awake while Claude works.
Added: **2026-12-10** · Claude Code **2.1.341** — § 26, parallel lanes and what a finished command does.
Added: **2026-12-10** · Claude Code **2.1.341** — § 27, who a command runs as, and a lane that waits.
Added: **2026-12-10** · Claude Code **2.1.341** — § 28, a lane's context brought back in the background.
Added: **2026-12-10** · Claude Code **2.1.341** — § 29, a plugin installed from a distribution commit.
Added: **2026-12-12** · Claude Code **2.1.346** — § 46, what a `PostToolUse` hook on `Bash` receives.
Added: **2026-12-15** · Claude Code **2.1.347** — § 50, where plan mode writes.
Added: **2026-12-16** · Claude Code **2.1.348** — § 51, work a `Stop` hook sees.
Added: **2026-12-16** · Claude Code **2.1.348** — § 52, which branch a reviewer read, from its own transcript.
Added: **2026-12-18** · Claude Code **2.1.352** — § 53, idle status line redraws.
Added: **2026-12-19** · Claude Code **2.1.353** — § 54, plugin version after `/clear`.

The re-measurement is the point of the exercise, and it earned its keep on the first attempt: one
finding had quietly stopped being true, and only running the probe again revealed it.

---

## 1. The `Stop` hook payload

Captured by a hook that logged its stdin verbatim. The fields that actually arrive:

```json
{
  "session_id": "…",
  "transcript_path": "/Users/…/.claude/projects/<slug>/<session>.jsonl",
  "cwd": "/path/to/project",
  "prompt_id": "…",
  "permission_mode": "dontAsk",
  "hook_event_name": "Stop",
  "stop_hook_active": false,
  "last_assistant_message": "ok",
  "background_tasks": [],
  "session_crons": [],
  "effort": "…"
}
```

**`transcript_path` is present.** The official hook reference does not list it for `Stop`, but it
arrives. This is what makes per-task spend measurement possible without any API call.

`last_assistant_message`, `prompt_id`, `background_tasks` and `session_crons` are also undocumented
for this event.

*Measured 2026-09-05 on Claude Code 2.1.261 (`276a29e`). Re-measured 2026-10-18 on 2.1.302 by
`scripts/probes/stop-cap.sh`, which now prints the keys of the first payload it receives: every key
above is still there, `transcript_path` included, and one has been added — `effort`.*

*Re-measured 2026-10-19 on 2.1.303 by `scripts/probes/stop-cap.sh`, all five runs: the same eleven
keys, `transcript_path` and `effort` included. Unchanged.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-cap.sh`

## 2. `stop_hook_active`, and whether a project's own Stop hook coexists

`false` on the first invocation of a turn chain, `true` on every one after it. It marks "a Stop hook
has already blocked in this chain", and it is shared across all registered `Stop` hooks — it is not
per-hook state. With two hooks registered, both read the identical series, invocation for
invocation: `False,True,True,True,True,True,True,True,True`.

**But sharing the flag does not mean the hooks interfere.** Measured with two hooks registered on
the same event, both always blocking: each was invoked on every single turn, and neither was skipped
because the other had already blocked. The flag is information, not a lock. A hook that treats
`stop_hook_active: true` as "stand down" disables itself as soon as any other Stop hook exists —
which is why this framework's autopilot deliberately ignores it and bounds itself with counters it
owns instead.

**Re-measured against the real autopilot, not two stand-ins.** The September run registered two
identical always-blocking hooks, which proves the platform's behaviour and nothing about this
framework's. The 2026-10-11 run drives the *shipped* `autopilot-stop.py` against an unfinishable run
with a project quality-gate hook blocking beside it on every turn:

| | measured |
|---|---|
| invocations, autopilot / neighbour | **10 / 10**, in lockstep |
| guard 4 stopped the run at | **block 6** — the same number as with no neighbour (§ 3) |
| `continuations_used` in `.efficiency/autopilot.json` | 1, 2, 3, 4, 5 — **once per turn, not twice** |

The private-state rewrite did not change the picture. That third row is the one the rewrite put in
question: the counters moved out of the run file, and a neighbour invoking the Stop event alongside
us could plausibly have double-counted the budget. It does not.

**Both reasons reach the model, and both are acted on.** The neighbour's block reason asks for one
observable act. It was carried out on 9 of the 10 turns — while the run went on being worked, and
while guard 4 counted to exactly 5. A competing instruction from a project's own hook does not
displace the autopilot's, which matters because the block reason is the only instruction the model
reliably reads on a continuation.

**But stopping a run does not end a session.** After guard 4 stopped the run at block 6 the autopilot
stood down — `status: BLOCKED`, counter frozen at 5, no further blocks from it — and the session
carried on for four more turns, because the neighbour was still blocking. It ended on `--max-turns`,
**not** on the platform's cap: the model made a tool call each turn carrying out the neighbour's
instruction, and any tool call resets the cap's counter (§ 3). In an adopting project that is the
neighbour's loop to break and not the autopilot's — a hook cannot un-block another hook, and trying
would be the wedging that rule 2 forbids — but it is worth knowing that `status: BLOCKED` in the run
file does not mean the session has stopped. The developer does get the stop reason, so the tail is
not silent; it is simply not bounded by anything of ours. The whole 25-turn session cost $0.0141,
which is the only reason this is a note rather than a defect.

*Measured 2026-09-05 on Claude Code 2.1.261 (`276a29e`), extended the same day by the two-hook
coexistence run in `dfa61e0` — which committed no probe, so for five weeks the claim could not be
re-derived. Re-measured 2026-10-11 on Claude Code 2.1.296 by
`bash scripts/probes/stop-coexistence.sh`, which is that missing probe: `cap` mode reproduces the
September figure of 9 invocations each, `autopilot` mode is the table above, run twice with identical
numbers.*

*Re-measured 2026-10-18 on Claude Code 2.1.302 by `scripts/probes/stop-coexistence.sh both`, with
every session isolated by `--setting-sources project,local`: 9 invocations each in cap mode, guard 4
at block 6 beside a blocking project gate. Unchanged.*

*Re-measured 2026-10-19 on 2.1.303 by `scripts/probes/stop-coexistence.sh both`: 9 invocations each
in cap mode, the same `False,True,…` series for both hooks; guard 4 at block 6 beside the blocking
gate, `continuations_used` 1 to 5 once per turn, 11 invocations each in lockstep, and the session
ended on `--max-turns` at 25 turns for $0.013. Unchanged.*

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/stop-coexistence.sh both`, run unattended by
`scripts/lib/remeasure.py`. Autopilot mode is unchanged: guard 4 at block 6 beside a blocking gate,
`continuations_used` 1 to 5 once per turn, 10 to 11 invocations each in lockstep, the session ended on
`--max-turns` at 25 turns for $0.016. **Cap mode moved**: 15, 16 and 16 invocations each in three
runs, not 9, in sessions of 33 to 35 turns that ended in success rather than on `--max-turns`; the two
hooks still ran in lockstep, both reading the same `False,True,…` series. Both conclusions of this
section stand — neither hook is skipped because the other blocked, and two hooks do not halve the
budget — and the figure 9 does not. The probe's verdict reads `WIDER` for that.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-coexistence.sh`

## 3. The block cap — and the condition that governs it

This is the finding that decides how much autonomy is actually available, and the documented
"8 consecutive blocks" is only half of the story.

| Probe | What the model did between blocks | Hook invocations | What stopped it |
|---|---|---|---|
| A | Replied with text only, no tool calls | **9** | the platform cap |
| A2 | Same, but with **two** blocking hooks registered | **9 each** | the platform cap, shared |
| A2' | A2 re-run on 2.1.296, 2026-10-11 | **9 each** | unchanged |
| B | Wrote one file per turn | **20** | our own `--max-turns 40` |
| C | Wrote one file per turn | **6** | our own `--max-turns 12` |
| D | Ran one read-only `echo` per turn | **20** | our own `--max-turns 40` |

Read together:

- **The cap counts consecutive blocks with no progress.** Probe A stalls at 9 invocations — eight
  blocks honoured, the ninth overridden.
- **Any tool call resets the counter.** B and C scale exactly with `--max-turns` (12 turns → 6
  cycles, 40 → 20), which means the cap never bound them. D shows a *read-only* call is enough: no
  file has to change.
- Therefore the cap is not a ceiling on autonomy. It is a free **anti-stall guard**, and it fires on
  precisely the case that deserves it: a model looping without doing anything.

**Still true on 2.1.289** (re-measured 2026-10-10): 9 invocations in `stall` mode, 6 in `read` mode
with `--max-turns 12`. The finding the whole design rests on survived the upgrade unchanged.

**The cap counts blocked turns, not blocks.** With two hooks both blocking on every turn, each was
invoked **9 times** — the same total as one hook alone. Two hooks blocking together therefore consume
*one* of the eight occasions, not two. A project's own quality gate and this autopilot can coexist
without dividing the budget between them. **Re-measured 2026-10-11 on 2.1.296 and unchanged** — by
`scripts/probes/stop-coexistence.sh`, which is also where the coexistence evidence now lives (§ 2).
Until that date row A2 rested on an uncommitted September run while sitting under this section's
2026-10-10 provenance line, which covered the stall and read modes only.

**Consequence for this framework.** The platform will not cut a working autopilot short, so the
limits that matter are our own — the per-task spend ceiling, the gate retry limit, and the
continuation budget. `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` exists but should be left alone: raising it
only buys more spinning in the one situation where stopping is correct.

### Which anti-stall guard fires first

Both mechanisms watch the same event and neither knows about the other, so only the one that fires
first produces a reason anybody reads — the platform's override is silent.

| | fires at | the developer is told |
|---|---|---|
| this framework's guard 4 (`STALL_STOP = 5`) | **block 6** | the run file's `blocked_reason`, naming the open tasks |
| the platform's cap | block 9, overriding the 8th block | nothing |

Measured twice, because the two halves cannot be measured the same way. Offline, `hooks/selftest.py`
drives the hook as a subprocess and asserts the block number rather than just the outcome. Live,
`scripts/probes/stall-ordering.sh` runs the *shipped* hook against a Haiku session on a run that
cannot be finished — its one task reads a file that does not exist — and the run stopped at block 6
with the framework's reason, matching the offline number exactly.

**Two blocks of margin, and they are the whole point.** Raise `STALL_STOP` past 7 and a stalled run
still stops, but the platform gets there first and stops it without saying why.

**The margin was measured with one hook registered, and it survives a second.** If the cap ever
started counting blocks rather than turns, a project's own Stop hook blocking alongside the autopilot
would halve the margin and the platform would stop the run first, silently. It does not: with a
neighbour blocking on every turn, guard 4 still fires at block 6 (§ 2).

**The margin only holds if the counter cannot be reset by the model.** Until 0.18.1 guard 4 also
required `current_task` to have stayed put — a field the model writes, and which the block reason
explicitly tells it to write when a task is done. A model moving it *without* closing anything reset
the guard on every block: measured at 12 blocks and still going, bounded only by `continuations_max`
at 40. Progress is now a task closing and nothing else.

The same lever reached further than guard 4. Until 0.18.2 the **per-task spend window** also reopened
on `current_task`, so the same alternation bought a fresh ceiling on every block — the one guard that
is deliberately fail-closed, reset by the field the block reason asks the model to rewrite. Both now
key off the same signature of the open-task set, computed once. Offline: the run below spends $0.50 a
block against a $1.20 ceiling while flipping `current_task`, and stops on the third block rather than
never.

*Measured 2026-10-10 on Claude Code 2.1.296. Offline half: `python3 hooks/autopilot-stop.py
--selftest`. Live half: `bash scripts/probes/stall-ordering.sh`.*

*Re-measured 2026-10-18 on Claude Code 2.1.302, with every session isolated by `--setting-sources
project,local`: `stop-cap.sh` 9 / 6 / 6 in stall, read and write modes, `stall-ordering.sh` stopped
by the framework at block 6. Unchanged. Run again the same afternoon, `stall` gave 16 once and then 9
three times in a row. The probe keeps no transcript, so the 16 is unexplained; one tool call in the
middle of the run would reset the counter and produce exactly that shape, but nothing recorded that.*

*Re-measured 2026-10-19 on Claude Code 2.1.303: `stop-cap.sh` 6 / 6 in read and write modes,
`stall-ordering.sh` stopped by the framework at block 6, `stop-coexistence.sh` 9 each with two
hooks. Unchanged. `stall` gave 16 once more, then 9 twice — and this time the session's transcript was
still in `~/.claude/projects`, where the probe's own temporary directory does not reach, so the 16 is
explained: after the seventh block Haiku called `Read` on the probe's hook script to see why it kept
being blocked, and nine more invocations followed. 7 + 9 = 16, the cap counter reset by one tool call
exactly as the table above says. The 16 of 2026-10-18 is almost certainly the same shape. It is a
finding about the model, not the platform: a stalled model sometimes investigates its leash, and that
investigation is progress as far as the cap can tell.*

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/stop-cap.sh`, unattended. **The stall cap is no
longer a constant 9.** Six runs of `stall 40` on one hook gave 9, 13, 13, 14, 15 and 17 invocations
(four of them concurrent with other sessions, which may or may not matter: it was not isolated), and
two hooks gave 15 to 16 each (§ 2). `write 12` gave 6 to 8 and `read 12` 6 to 8 where this section says
6; in every one the platform cap never fired and `--max-turns` bound the run, so the finding the design
rests on — progress resets the counter — holds. What changed is the size of the margin: the anti-stall
guard now sits at between 9 and 17 consecutive blocks, and guard 4 stops a stalled run at block 6, below
the lowest figure seen. The margin only grew. The probe's expectation accepts 9 to 19 rather than
exactly 9; a figure outside that is again a finding.*

*Re-measured 2026-12-16 on 2.1.348 by `scripts/probes/stop-cap.sh stall 40`: **20** invocations,
just past that range, which is why the remeasure reported CHANGED. The shape is the same (progress,
not the cap, binds `write` and `read`; the stall cap still fires) and the margin over guard 4 at
block 6 only grew, so the expectation now accepts 9 to 29.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-cap.sh`
`scripts/probes/stall-ordering.sh` `scripts/probes/stop-coexistence.sh`

## 4. Blocking contract

Confirmed by the probes: a `Stop` hook blocks by printing to stdout

```json
{"decision": "block", "reason": "…"}
```

and exiting **0**. The `reason` reaches the model and the turn continues.

*Measured 2026-09-05 on Claude Code 2.1.261 (`276a29e`). Still true on 2.1.296 (2026-10-11): both
hooks in `scripts/probes/stop-coexistence.sh` block through this contract, and the neighbour's reason
was demonstrably acted on — which is the only way to show the reason arrived, rather than assuming
it from the turn continuing.*

*Re-measured 2026-10-18 on 2.1.302 by `scripts/probes/stop-coexistence.sh both`: the neighbouring
hook's reason was obeyed on all 10 turns it blocked, beside the autopilot's own.*

*Re-measured 2026-10-19 on 2.1.303 by the same probe: both hooks blocked through this contract, and
the neighbour's reason was obeyed on 10 of the 11 turns it blocked. Unchanged.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-coexistence.sh`

## 5. Spend and turn limits

`--max-budget-usd` and `--max-turns` are documented as print-mode flags, and the probes confirm
`--max-turns` binds there. Neither is available to an interactive session, which is why this
framework carries its own ceilings rather than delegating to the platform.

*Measured 2026-09-05 on Claude Code 2.1.261 (`276a29e`). Re-measured 2026-10-18 on 2.1.302 by
`scripts/probes/stop-cap.sh read 12` and `write 12`: both ended on `--max-turns` at 6 invocations.
`--max-budget-usd` is passed by every probe and was not exercised to its limit.*

*Re-measured 2026-10-19 on 2.1.303 by the same two runs: both ended on `--max-turns` at 6
invocations. Unchanged.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-cap.sh`

## 6. Subagent turns are in separate transcripts — and this one bit

The main transcript carries `isSidechain` in its schema, which reads like a promise that subagent
turns are in the same file. **They are not.** A session that spawned three subagents had
`isSidechain: true` on zero rows, and no recent session on this machine had any.

Subagent transcripts live in a sibling directory named after the session:

```text
<project-dir>/<session-id>.jsonl                        the main transcript
<project-dir>/<session-id>/subagents/agent-<id>.jsonl   one per subagent
```

Same row shape — `message.model`, `message.usage`, `timestamp` — so they sum the same way, but a
measurement that reads only `transcript_path` misses them entirely. On the session that produced
this framework the subagents were **17% of the real spend**, and they are the expensive half by
design: delegating review to a costly model is the whole point of routing. A spend ceiling blind to
subagents is a ceiling on the cheap work only.

Two shapes of model id appear, and neither matches a price table written from the docs:

| Where | Example | Trap |
|---|---|---|
| Main session | `claude-opus-5[1m]` | context-window suffix |
| Subagents | `claude-haiku-4-5-20251001` | dated snapshot |

Both must be normalised before a price lookup. An unmatched id falls to whatever default the table
declares — here deliberately the most expensive model, so an unknown id stops a run early rather
than late, but for a *known* model priced as the fallback that is a tenfold error.

*Measured 2026-09-05 on Claude Code 2.1.261 (`276a29e`), manually on a real session with subagents.
The sibling `subagents/` directory was seen again on 2026-10-18 on 2.1.302 by the `--live` run
below; `isSidechain` and the two id shapes were not re-checked.*

### One row per content block, not one per message

A transcript does not write one row per assistant message. It writes one row per **content block**
— a thinking block, a text block and two tool calls are four rows — and every row carries the whole
message's `usage`. The rows share `message.id`, and `requestId` with it. Summed row by row, which is
what `hooks/lib/spend.py` did until this was found, every message is charged once per block.

| Session | Rows with usage | Messages | Rows summed | Per message | `total_cost_usd` |
|---|---|---|---|---|---|
| `--live` probe, Haiku, one subagent | 10 | 6 | $0.0090 | $0.0050 | $0.0050 |
| `--live` probe, Haiku, no subagent | 5 | 2 | $0.0075 | $0.0029 | $0.0029 |
| a 12-subagent fan-out session | 114 | 50 | $0.8899 | $0.2241 | $0.22 |

Across a dozen other sessions on this machine the row sum ran 1.3x to 4.0x the per-message figure —
higher the more blocks a message has, so higher on tool-heavy and thinking-heavy work.

The rows of one message do not all say the same thing, and which one is kept matters:

- **input and cache fields** (`input_tokens`, `cache_read_input_tokens`,
  `cache_creation_input_tokens`, `cache_creation`) were identical on every row of every message;
- **`output_tokens`** was identical across a main session's rows, but in a **subagent** transcript it
  grows as the message streams — 3, 3, then 3,513 on one message — and `iterations` and
  `server_tool_use` appear only on the last row.

So `spend.py` keeps, per message, the row with the largest `output_tokens`. Keeping the first would
have undercounted subagent output, the direction a ceiling must never err in. A row with neither id
is still counted on its own.

*Measured 2026-10-18 on Claude Code 2.1.302 (`claude --version`): `transcript-shape.sh` on existing
transcripts for the row shape, and `transcript-shape.sh --live` for the comparison with the
session's own `total_cost_usd`, the only figure here not computed from the transcript.*

*Note, 2026-10-18 — figures recorded before this fix came from the row sum.* Absolute dollar figures
measured by `spend.py` before this fix are inflated by roughly 1.3–4x; the per-task figure in § 15
($1.76 for three trivial edits) is one of them, on top of the fallback pricing that section already
explains. **Shares** of spend move much less, because both halves of a session are inflated by
similar factors: on the surviving transcript of the three-subagent session this section was written
from, the subagent share is 4.9% summed by row and 4.7% by message, up to the end of 2026-09-05. The
17% above could not be re-derived from that transcript under today's price table by either method;
it is left as recorded.

*Re-measured 2026-10-19 on 2.1.303 by `transcript-shape.sh --live`: the subagent transcript is in the
sibling `subagents/` directory; 9 rows with usage made 5 messages, input and cache usage identical
across each message's rows; every row summed $0.0105, `spend.py` per message $0.0047, against a
`total_cost_usd` of $0.0047 — 2.24x and 1.00x. Unchanged. No message in this short run had
`output_tokens` differing between its rows, so the streaming-subagent case was not exercised again.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/transcript-shape.sh`

## 7. Project settings in an untrusted directory — EXPIRED on 2.1.289

> **This no longer reproduces.** On **2.1.289** a freshly created directory's project settings fire
> their hooks normally. Verified 2026-10-10 with `scripts/probes/settings-trust.sh` and confirmed
> across four hook events — `SessionStart`, `Stop` and `UserPromptSubmit` all fired where they were
> silent on 2.1.261.
>
> The record below is kept because it was true when measured, and because it is the reason
> `stop-cap.sh` passes its configuration with `--settings`. That remains good practice — it makes a
> probe independent of whatever the trust rules happen to be — but it is no longer a necessity.
>
> **Permission rules are still gated by trust, and 2.1.289 now says so.** An untrusted workspace
> prints `Ignoring 1 permissions.allow entry from .claude/settings.json: this workspace has not been
> trusted`, and names the fix — accept the dialog interactively once, or set
> `projects["<path>"].hasTrustDialogAccepted: true` in `~/.claude.json`. On 2.1.261 the same thing
> happened in silence. So trust has not stopped mattering; it stopped gating *hooks*, and it stopped
> being invisible.
>
> One trap found while confirming this: `PreToolUse` appeared not to fire, which looked like trust
> gating and was not. It simply had no tool call to intercept. Given a prompt that actually runs a
> command, it fires. **A hook that never had its trigger is indistinguishable from a hook that was
> suppressed** — rule out the mundane explanation before recording a platform finding.

### What was true on 2.1.261

A freshly created directory was not a trusted workspace. Its `.claude/settings.json` is **silently
ignored** — no warning, no error, the hook simply never fires and every counter reads zero. The
failure is indistinguishable from "the platform changed its behaviour", which is the expensive part.

Measured on 2.1.261, with an always-blocking `Stop` hook declared in project settings:

| Where the project lived | Hook invocations |
|---|---|
| A fresh `mktemp -d`, hook referenced by absolute path | **0** |
| The same, hook referenced via `$CLAUDE_PROJECT_DIR` | **0** |
| A fresh subdirectory **inside an already-trusted repo** | **0** |
| The session's own scratchpad directory | fires normally |
| Any directory, config passed with `--settings` | fires normally |

The third row is the one worth knowing: **trust is not inherited from an ancestor.** A new directory
under a repo you work in every day is as untrusted as one in `/tmp`. And the second row rules out the
obvious confounder — it is not a variable that fails to expand.

The consequence that outlived the finding: **confirm a hook actually ran before concluding anything
about what it did.** A clean zero is produced by a suppressed hook, a hook with no trigger, and a
broken probe alike, and only one of those is a platform finding.

*Re-measured 2026-10-18 on Claude Code 2.1.302 by `scripts/probes/settings-trust.sh`, with every
session isolated by `--setting-sources project,local`: a fresh directory's project hook fires, as
does the same hook through `--settings`. The expiry stands.*

*Re-measured 2026-10-19 on 2.1.303 by the same probe: both hooks fired. The expiry stands.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/settings-trust.sh`

## 8. How a plugin actually reaches a project

Measured, because the shape that looks obvious is wrong.

| What | Where it lands | Travels with the repo? |
|---|---|---|
| `claude plugin marketplace add <owner/repo>` | **user** settings | no |
| `claude plugin install <p>@<m> --scope project` | the project's `.claude/settings.json`, as `enabledPlugins` | **yes** |

Writing `extraKnownMarketplaces` into a project's `.claude/settings.json` by hand did **not**
register the marketplace — the plugin stayed invisible, with or without `--settings`, so this is not
the untrusted-directory problem from section 7.

Read as a design rather than a limitation, it is the correct split: enabling a known plugin is a
project's business, while trusting a new marketplace is the machine owner's. A repository that could
add a marketplace for you would be a repository that runs arbitrary hooks the moment it is cloned.

Verified afterwards: with `enabledPlugins` committed and the marketplace known, a print-mode session
in that project listed all eight components as `efficiency:*`.

*Measured 2026-09-05 on Claude Code 2.1.261 (`4550b61`). Re-derivable without a person since
2026-12-12: `scripts/probes/plugin-reach.sh` runs `marketplace add` and `install --scope project`
against a throwaway `CLAUDE_CONFIG_DIR` and a throwaway project, reads where each landed, and
repeats the hand-written `extraKnownMarketplaces` case. It does not re-derive the paragraph that
begins "Verified afterwards": that a session lists the components needs a model, and section 18's
probe already shows a plugin's components loading.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-reach.sh`

## 9. Writes into `.claude/` are governed by the permission mode

The finding that decided this framework's layout. It was measured once, under one permission mode,
stated as a blanket refusal — and a later session saw the exact opposite. Both observations were
correct. The variable nobody had controlled for was the mode.

Measured on **2026-10-10**, Claude Code **2.1.296**, by `scripts/probes/dot-claude-writes.sh`: twelve
headless sessions, four permission modes by three tools. Each session was asked to write in two
places — the project root first, then `.claude/` inside it — and the filesystem was read afterwards
rather than the session's own account of what it did. The root write is the control: when it lands
and the `.claude/` write does not, the path is the reason and nothing else can be.

| permission mode | `Write` | `Edit` | `Bash` |
|---|---|---|---|
| `acceptEdits` | refused | refused | refused |
| `dontAsk` | refused | refused | refused |
| `auto` | allowed | allowed | allowed |
| `bypassPermissions` | allowed | allowed | allowed |

Twelve cells, no inconclusive ones: in every cell the control write into the project root succeeded,
so every refusal above is attributable to the path.

**Re-measured 2026-10-18 on 2.1.302**, with the developer's settings shut out by
`--setting-sources project,local`. `Write` and `Edit` are unchanged in all four modes. Two `Bash` cells
moved, and both moved at the control, not at the path:

- **`dontAsk` · `Bash`:** nothing written anywhere, in 3 of 3 sessions with and without the flag.
  The mode now refuses the tool outright even though `--allowedTools` names it — a refusal of `Bash`,
  which says nothing about `.claude/`.
- **`auto` · `Bash`:** wrote both places in 1 session of 6, and nowhere in the other five; the
  auto-mode classifier declined the command before the path came into it. The one that wrote ran with
  the developer's own settings, but so did one that did not, so the flag is not shown to be the cause.

Neither touches what the layout rests on: `Write` and `Edit` into `.claude/` are refused under
`acceptEdits` and `dontAsk`, and allowed under `auto` and `bypassPermissions`.

**The tool is not the variable.** `Write`, `Edit` and `Bash` behave identically within a mode, which
rules out the obvious explanation that one tool has a path guard the others lack.

**A generic tool allow rule does not lift it.** Every session was run with `--allowedTools` naming
the tool it was using, and the refusals above happened anyway. The earlier measurement additionally
tried project `permissions.allow` rules naming the exact path, in `Write(.claude/…)`, `Edit(.claude/…)`
and absolute-path forms, and none of them lifted it either. A session explained the refusal in its own
words: *"denied as a sensitive file"*.

### What it changes, and what it does not

**The layout stands.** This framework used to keep its run state at `.claude/efficiency.local.md` and
its policy at `.claude/efficiency.md` — files the *model* is expected to write: ticking a task closed,
advancing to the next one, appending to the run log. The autopilot could not even arm itself, because
arming means creating the run file. That had been diagnosed twice as something else — once as a block
reason missing its instructions, once as a model tidying away keys it did not recognise. Both
plausible, both wrong.

Everything the model writes now lives in `.efficiency/` at the project root:

```text
.efficiency/policy.md      committed — tiers, routing, stop_for, declared defaults
.efficiency/run.md         gitignored — the run, its tasks and its log
.efficiency/autopilot.json gitignored — the hook's own counters
```

With that one move, a plain instruction — *"procedi fino a completarli tutti, non fermarti a
chiedermi conferma"* — armed the autopilot, drove four tasks and finished `DONE`. The first complete
run in the project's history, and nothing about the mechanism had changed.

Knowing the refusal is mode-dependent does **not** argue for moving back. A plugin cannot know which
mode a consumer runs in, two of the four refuse, and a layout that works in half of them is a layout
that breaks for half of its users with no diagnostic. `.efficiency/` works in all four.

**What it does change is the advice.** A write into `.claude/` that fails is not a framework defect
and not the model declining: it is the session's permission mode, and the developer can lift it by
choosing another one. That is the difference between "the permission fence could not be installed"
and "re-run this in `auto` mode and it will install" — see `skills/init/SKILL.md`, which now says so.

**The general lesson, restated.** The first version of this section drew a blanket conclusion from a
single uncontrolled cell, and was half wrong for three releases. A tool that writes nothing where you
expected it to is not necessarily disobeying — but neither is one observation a rule. Vary the one
thing you did not think was a variable.

*Re-measured 2026-10-19 on Claude Code 2.1.303 by `scripts/probes/dot-claude-writes.sh`, run twice.
`Write` and `Edit` are unchanged in all four modes, in both runs: refused into `.claude/` under
`acceptEdits` and `dontAsk`, allowed under `auto` and `bypassPermissions`, the root control landing
every time. `acceptEdits` · `Bash` and `bypassPermissions` · `Bash` are unchanged too. `auto` · `Bash`
wrote nothing in either run, the classifier declining the command, as on 2.1.302.*

**One cell moved, and it is one the layout does not rest on.** `dontAsk` · `Bash` wrote both
places in one run of two — `.claude/` included — where 2.1.296 refused `.claude/` with the root
landing and 2.1.302 refused the tool outright in 3 of 3. The transcripts kept in
`~/.claude/projects` show what differed between the two runs: the session that wrote opened its
command with `cd "<project>" || exit 1` and was let through; the one that did not chained
`printf … > file && echo …` and was refused with "denied because Claude Code is running in don't
ask mode", `--allowedTools Bash` notwithstanding. So under `dontAsk` on 2.1.303 whether `Bash` runs
at all appears to depend on the command, and when it runs a shell redirect into `.claude/` is not
stopped. One observation, recorded as such. It does not weaken the layout: on 2.1.303 the
`.claude/` refusal is shown only for `Write` and `Edit`, and a layout that depended on a model
choosing `Bash` would depend on the shape of a command.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/dot-claude-writes.sh`

## 10. Enabling a plugin takes two halves, and committing one is not enough

Measured by removing each in turn, in real sessions:

| `enabledPlugins` in a settings file | entry in `installed_plugins.json` | plugin loads? |
|---|---|---|
| yes | yes | **yes** |
| yes | no | no |
| no | yes | no |

The settings file and the registry are both required. Writing `enabledPlugins` by hand — byte-identical
to what `claude plugin install --scope project` produces — does **not** load the plugin; the install
command also records an entry in `~/.claude/plugins/installed_plugins.json`, and that entry is what
makes the difference.

Read as design rather than as a gap, the split is right: a committed setting is the project's
*intent*, and running the install on each machine is that machine's *consent*. A repository able to
enable a hook-running plugin on its own would be a repository that runs code the moment it is cloned.

**Consequence for anyone distributing a plugin:** "commit `enabledPlugins` and your team gets it" is
false. They each run `marketplace add` and `plugin install`. This framework's README claimed the
easier version until it was measured.

*Recorded 2026-10-10 (`22ee95b`). The Claude Code version was not noted at the time, and the
history places the commit between 2.1.289 and 2.1.296 without settling which — so this entry is due
a re-measurement whatever its age, and the date below is when it was written down, not a version it
was checked against.*

Verified: 2026-10-10 · Claude Code unknown · manual

## 11. Refreshing a marketplace does not update an installed plugin

The most expensive finding here, because it invalidated three test runs and the conclusions drawn
from them.

```bash
claude plugin marketplace update <marketplace>   # refreshes the catalogue. Your install is untouched.
claude plugin update <plugin>@<marketplace> --scope project   # updates the install.
```

`marketplace update` prints a success message, and the marketplace cache on disk really does move to
the new version — `cat ~/.claude/plugins/marketplaces/<name>/VERSION` shows it. The **installed**
plugin does not move, and nothing says so.

Two more edges:

- `plugin update` defaulted to **user** scope. Against a `--scope project` install it failed with
  *"Plugin is not installed at scope user"*, which reads like the plugin is missing rather than like
  a scope mismatch. **Changed by 2.1.346**: a bare `plugin update` now finds the project install it
  belongs to, from any directory, and updates it. Naming the wrong scope still fails with that
  message, and an explicit `--scope user` against a project install moves nothing.
- After a successful update it says *"Restart to apply changes"*. It used to keep reporting the old
  version in `claude plugin list` until then; on 2.1.346 `list` already shows the new one, so what a
  *running* session has loaded is the only thing the restart is for.

### And `plugin list` is harder to read than it looks

It prints **one entry per project install**, and the entries carry no project path:

```text
  ❯ efficiency@claude-efficiency-framework
    Version: 0.1.0          <- a throwaway test project, long deleted
    Scope: project
  ❯ efficiency@claude-efficiency-framework
    Version: 0.3.0          <- the repo you are actually standing in
    Scope: project
```

Reading the first one and stopping cost a wrong conclusion here, twice. The file that disambiguates
is `~/.claude/plugins/installed_plugins.json`, which does record `projectPath` per entry:

```bash
python3 -c "import json;[print(e['version'], e.get('projectPath'))
  for e in json.load(open('$HOME/.claude/plugins/installed_plugins.json'))['plugins'][
    '<plugin>@<marketplace>']]"
```

**Three consecutive runs of this framework executed 0.1.0** while two releases sat in a refreshed
catalogue, and the failures those runs appeared to demonstrate were attributed to the newer code.
Check which version a project is actually on — by path, not by the first line of output — before
believing any test result about a plugin.

*Measured 2026-09-05 on Claude Code 2.1.261 (`fd43dee`). Re-measured 2026-12-12 on 2.1.346 by
`scripts/probes/plugin-reach.sh`, against a local marketplace whose plugin is a `file://` git url —
a plugin given as a relative path inside the marketplace is read from its folder and has nothing to
go stale. The two edges above that changed are the ones the probe now leaves out of its verdict,
and it prints the bare `plugin update` outcome beside it so that a return to the old behaviour is
visible.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-reach.sh`

## 12. The status line — the only continuously visible surface

Measured **2026-10-10** on **2.1.296** with `scripts/probes/statusline.sh`, which installs a
recorder as the project's `statusLine`, logs every invocation, and prints five numbered lines so the
render can be counted by eye.

| Question | Measured |
|---|---|
| How many printed lines are rendered? | **All five.** It is a block, not a line. |
| How often is the command re-run? | Every **0.3–2.5s** — on conversation updates, not once per turn |
| Does a settings change need a restart? | **No.** It is read live, unlike a hook |
| `CLAUDE_PROJECT_DIR` in its environment? | **Set** |
| `CLAUDE_PLUGIN_ROOT` in its environment? | **Not set** |
| Is `$CLAUDE_PROJECT_DIR` expanded inside `command`? | **Yes** — verified with a marker file written by a probe reachable only through the expansion |
| `COLUMNS` / `TERM`? | Both set (`238`, `xterm-256color`) — so width and colour can be decided honestly |
| Working directory | the project root |

Three of those decide the design, and each one would have been guessed wrong:

- **Multi-line is real**, so the backlog can show a count *and* its top entries. A one-line budget
  would have forced the items into a run of separators nobody reads.
- **No `CLAUDE_PLUGIN_ROOT`**, so the command cannot name the plugin — and a plugin's install path
  is not stable enough to hard-code. `hooks/session-start.py` copies `hooks/statusline.py` into
  `.efficiency/statusline.py` instead, the same move the tool inventory made in 0.11.0.
- **Re-run every second or so**, so it must stay one small file read. Anything that shells out, or
  walks a tree, runs hundreds of times an hour on a developer's machine.

The payload is the richest of any surface in this framework. It carries `cost.total_cost_usd` for
the whole session, `rate_limits.five_hour.used_percentage`, `context_window.used_percentage`,
`model.id`, `transcript_path`, `session_id` and `workspace.repo`. Since 0.20.0 the first line of
the status line uses the model, context, cost, duration and five-hour fields — because a project's
`statusLine` overrides the developer's own, and a backlog-only bar took their context gauge away.

One inconsistency worth knowing: the payload reported `version: 2.1.289` while `claude --version`
said `2.1.296` on the same machine, at the same moment. Do not use the payload's `version` to decide
anything.

Verified: 2026-10-10 · Claude Code 2.1.296 · manual (`scripts/probes/statusline.sh` needs an
interactive session)

## 13. What a PDF costs to read, and when converting it is worth anything

Measured **2026-10-10** on **2.1.296**, Opus 5, with `scripts/probes/pdf-token-cost.sh` — which
builds a five-page document whose last page holds seven lines on an otherwise empty sheet, and then
recovers the cost of each tool result from the session transcript.

| What was read | Result bytes | Tokens | Per page |
|---|---|---|---|
| The PDF, `pages="1-5"` | 1,263,085 | **6,402** | **1,280** |
| The last page alone — seven lines of text | 52,725 | **1,390** | **1,390** |
| The same five pages as text, via `pdftotext` | 15,700 | **5,838** | 1,168 |
| A markdown document, for the prose ratio | 25,265 | 8,240 | 3.07 chars/token |

Three things follow, and the second is the one that was assumed wrong here before it was measured.

- **A page costs what a page costs.** The nearly-empty sheet cost *more* than the average full one.
  Each page is rendered to an image of fixed dimensions, so the bill follows the page count and is
  blind to whether anything is printed on it. A forty-page report of charts and white space costs
  the same as forty pages of solid prose.

- **Converting a dense page to text saves almost nothing — about 9% here.** At roughly 2.7–3.1
  characters per token, the break-even is **3,400–3,900 characters per page**: a page of margin-to-
  margin text is already at the crossing point, and a denser one is genuinely cheaper read as pixels.
  The intuition that converting is a large per-page saving is false, and the framework must not be
  built on it.

- **The saving is in the pages you then do not read.** Converted once, a document is greppable:
  forty pages that would cost ~52,000 tokens to look through become one search and one 40-line
  slice, for a few hundred. That is the real multiple, and it is a property of text being
  addressable, not of text being smaller. It also means the conversion has to happen **once**, to a
  file on disk — a conversion whose output is piped straight into the session has thrown away the
  only part that was worth having.

And the limit worth stating with them: when what matters is the *layout* — a scan, a signature, a
figure whose appearance is the content — the page image is the correct thing to read, and converting
first is strictly worse. Fidelity, not frugality, decides that one.

Verified: 2026-10-10 · Claude Code 2.1.296 · manual (`scripts/probes/pdf-token-cost.sh` needs a
session to read the PDF)

## 14. A skill is reached by what it does, not by how its description is worded

The framework assumes a developer never has to remember a command name: they say
what they want and the right skill is chosen from its description. That had been
observed once, for one skill, and assumed for the rest.

Measured **2026-10-10** on **2.1.296** with `scripts/probes/skill-auto-invoke.sh`: seven skills, a
plain request in English and in Italian, three trials each, forty-eight headless sessions in a
scaffolded throwaway project with the plugin loaded through `--plugin-dir`. What is read is the
`Skill` tool call the model chose — not what it said it would do. Two negative controls check the
other failure: a description that claims everything interrupts as surely as one that claims nothing.

| skill | English | Italian |
|---|---|---|
| `backlog` | 3/3 | 3/3 |
| `init` | 3/3 | 3/3 |
| `run` | 3/3 | 3/3 |
| `run-report` | 3/3 | 3/3 |
| `plan-run` | 1/3 | 2/3 |
| `fanout` | **0/3** | 2/3 |
| `autopilot` | **0/3** | **0/3** |

Both controls stayed silent in every trial, and no skill was ever chosen in place of another.

**The pattern is not about wording.** All seven descriptions name their trigger phrases verbatim, in
both languages — that was made true at 0.14.0 and the gate enforces it. The four that are reached
every time ask for something the model has no other way to do: file this, set this up, execute the
approved run, report on it. The three that are missed ask for something the model will simply *do*
instead, and the transcripts say so in its own words — it finished the TODO items rather than arming
the autopilot, added the four docstrings one after another rather than fanning out, drafted the plan
rather than invoking the planner.

**So naming the trigger phrases is necessary, not sufficient.** The check added at 0.14.0 catches a
description nobody could ever match; it cannot catch a skill whose task the model would rather
perform than delegate. Nothing measured here says quoted phrases change how often a skill fires.

**The autopilot's 0/6 is not the production number.** In a real session the `UserPromptSubmit` hook
injects a line naming the autopilot outright, and that is what arms it. These sessions had no such
help: measured in every retained transcript, `UserPromptSubmit` never fires under `-p`, and
`SessionStart` runs but emits nothing in a project that has not adopted the framework. The probe
therefore tests a description stripped of every aid — a harder test than production, and the reason
a miss here is not automatically a miss there. It also means the framework's most important skill is
currently carried by a hook rather than by its description.

### Re-measured 2026-10-18 on 2.1.302, with and without the developer's settings

The table above was taken with the author's `~/.claude/settings.json` reaching every session — a
personal output style among it. Re-run the same day on the same version in two arms: isolated by
`--setting-sources project,local`, as the probe now always is, and with the settings let back in.
Six trials per cell in each arm. Only the three skills that were not 3/3 are shown; the other four
and both controls did not move.

| skill | isolated en · it | with user settings en · it | together |
|---|---|---|---|
| `autopilot` | 0/6 · 3/6 | 1/6 · 0/6 | 3/12 against 1/12 |
| `fanout` | 2/6 · 6/6 | 0/6 · 5/6 | 8/12 against 5/12 |
| `plan-run` | 6/6 · 4/6 | 4/6 · 3/6 | 10/12 against 7/12 |

**The arm with user settings reproduces the October table; the isolated arm is higher on all three.**
21/36 against 13/36, every skill moving the same way. That is a consistent direction, not a proof:
each cell alone is within what six trials can do by chance. What it does establish is that the
October numbers were a measurement of one configured machine as much as of the descriptions, and
that the three "unreachable" skills are less unreachable than they looked. The pattern above —
reached by what they do, missed when the model would rather do the task itself — survives:
the autopilot in English is still 0/6 isolated.

**A headless session can outlive `--max-turns`.** One `run` trial launched its reviewer in the
background and called `ScheduleWakeup` to wait for it, then scheduled another wakeup thirty minutes
out. Under `-p` the process stays alive until a scheduled wakeup fires, so the probe sat behind that
one session until it was killed. `--max-turns` bounds turns, not wall-clock time. The probe now
withholds `ScheduleWakeup` and `CronCreate`.

### Decided 2026-10-18: an honest limit, not a wording problem

The three misses are left as they are, each for its own reason, and no description is reworded to
chase them — the table above is the evidence that wording is not what moves them.

- **`fanout`** missing a plain request is the behaviour it asks for. It spends money and enlarges
  the diff, and its description says never to start one unasked. A skill that fired whenever the
  model saw four similar edits would be the defect.
- **`plan-run`** at 10/12 isolated is reached often enough, and the one place it is missed — the
  model drafts the plan itself — still produces a plan for the developer to read.
- **`autopilot`** is carried by the `UserPromptSubmit` hook, and that is the design, not a
  stopgap. Arming it is the one action whose absence costs the developer a run, so it is not left
  to a description the model can reasonably decline: the hook names it on every prompt in an
  adopting project. What this section does not measure is that hook — under `-p` it never fires.

**Measured on Haiku**, because a probe has to be cheap enough to re-run. `MODEL=sonnet TRIALS=5`
re-measures it against a larger model; whether selection behaves the same there is not known.

*Measured 2026-10-10 on Claude Code 2.1.296. It took four rounds to get an instrument worth
believing: the first scored skills with a reader that crashed on an event shape it did not expect and
returned silence, which read as "never fired"; the second charged descriptions for requests that had
no referent in an empty fixture; the third mistook `--max-turns 3` running out for a decision; the
fourth ran under a permission mode that denied the writes the skills exist to perform. Every change
fixed a defect named in a transcript. None of them was a nudge to make a number look better — which
is the only thing separating a probe from a wish.*

*Re-measured 2026-10-19 on Claude Code 2.1.303 by `scripts/probes/skill-auto-invoke.sh`, isolated,
three trials per cell: `backlog`, `init`, `run`, `run-report` 3/3 in both languages and both controls
silent, as before. `plan-run` 3/3 · 3/3, `fanout` 0/3 · 3/3, `autopilot` 0/3 · 2/3 — the same shape as
the isolated arm of 2026-10-18, English the language that misses, and no skill chosen in place of
another. The first-trial transcripts say what they said before: the model did the TODO list itself and
added the four docstrings itself. Unchanged; the decision above stands.*

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/skill-auto-invoke.sh`, isolated, three trials
per cell: 12 of 16 cells reached every time, nothing misfired, no skill never fired, both controls
silent. The two cells that were not reliable are the ones this section decided to leave: `autopilot`
1/3 in both languages (it is carried by the `UserPromptSubmit` hook), and `fanout` in English, 1/3 on
one run and 3/3 on the next. The same shape as 2.1.303. The probe exits 1 for "reached but not
reliably", which is the documented state, so its re-measurement accepts exit 1 and reads only the
counts.*

*Re-measured 2026-12-14 on 2.1.347, unattended: seven skills reached every time or most of the time,
`autopilot` in English 0/3 again (the model did the TODO items itself), both controls silent, no
misfire. That is the pattern above, not a regression, so the probe's `expect` now accepts at most
one never-fired row instead of none: it asserts no misfire and no control firing, which is what a
description can be held to.*

*Re-measured 2026-12-30 on 2.1.358 by `scripts/probes/skill-auto-invoke.sh`, isolated, three trials
per cell: **`run` is no longer reached reliably**, where it had been 3/3 in both languages in every
table above that gives it. Both controls silent, no misfire. Trials cut off by `--max-turns` leave
the denominator, hence the uneven counts.*

| `run` cases on 2.1.358 | English | Italian |
|---|---|---|
| this plugin, the full probe | 0/1 | 0/3 |
| this plugin, the `run` cases alone | 0/2 | 1/2 |
| the plugin at `3933286` (the 2.1.353 measurement), the `run` cases alone | 1/3 | 0/3 |

*The third row is what separates the two causes: the older plugin misses too, so the change is not the
policy hook added in 0.57.0. It is the client or the model behind `haiku`; this does not tell them
apart. The two full-probe transcripts show the session reading `.efficiency/run.md` and executing the
tasks itself, the same pattern as above. That is not harmless here: a run done without the skill
skips its per-task model routing. `autopilot` and `fanout` in English were 0/3, as this section
already decided to leave them. The probe's `expect` is **not** loosened, so it keeps reporting this
until `run` is reached again or the framework stops relying on the description.*

### Changed 2026-12-30: `run` is carried by the prompt hook, like the autopilot

While `.efficiency/run.md` holds an open run, `hooks/prompt-reminder.py` adds one line to the prompt
that names `efficiency:run`. Both arms measured side by side on 2.1.358 with
`ONLY=run-en,run-it TRIALS=5 scripts/probes/skill-auto-invoke.sh`, Haiku:

| `run` cases | English | Italian |
|---|---|---|
| without the line (the plugin at 0.57.2) | 2/5 | 0/5 |
| with it | **5/5** | **5/5** |

A question about the code asked while a run is open, `run-unrelated`, called no skill in 5 of 5,
and is now one of the probe's controls. This also corrects the statement above that
`UserPromptSubmit` never fires under `-p`: on this version it does, since the line is all that
differs between the two arms. The other cases still measure the description alone, their project
not having adopted the framework.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/skill-auto-invoke.sh`

## 15. A run really does route, and what that costs is harder to know than it looks

Model routing is this framework's headline contribution and had never been watched working.
Measured **2026-10-10** on **2.1.296** with `scripts/probes/run-routing.sh`: a scaffolded project,
three tasks across two tiers, a real gate, driven headlessly end to end.

The session delegated, in order:

```text
efficiency:implementer-fast     task 1 — routine, haiku
efficiency:reviewer             task 2 — sensitive, reviewed
efficiency:implementer-fast     task 3 — routine, haiku
```

Three tasks closed, gate green, the run file left honest, and `/efficiency:run-report` opened with
`DONE` and listed each autonomous decision. The claim holds.

### The spend figure from that run is an upper bound, not a cost

The run recorded `task_spend_micro_usd: 1760614` — $1.76, 88% of its $2.00 ceiling, for three
trivial edits. That number is wrong, and the way it was wrong matters more than the number.

The transcripts named `claude-sonnet-5-5`, `claude-haiku-5-5` and `claude-opus-5-5`. **None of the
three was in the cost table**, so all three were priced at the fallback — which is deliberately the
most expensive row, so that an unknown model can never quietly raise a ceiling. Safe for a guard;
backwards for a report. A Haiku subagent charged at top-tier rates reads as roughly five times what
it cost, and the per-model split that `run-report` printed so confidently was three different models
at one wrong price.

The sting is where it lands: the framework's whole argument is that routing cheap work to a cheap
model saves money. Mis-pricing the cheap model as the expensive one erases exactly the saving it
exists to demonstrate. `CLAUDE.md` already names this failure — dated ids priced as the fallback —
as one of the two worst bugs found in this project. It came back, because the table knew nothing of
the 5-5 generation, and `scripts/qa.sh` could not see it: the table was internally consistent and
recently dated, which is all the gate ever checked.

Two things changed as a result. `claude-opus-5-5` and `claude-sonnet-5-5` are now priced. And the
fallback is no longer silent — `hooks/lib/spend.py` returns the ids it could not price, the hook
writes them to `task_spend_unpriced_models`, and `skills/run-report/SKILL.md` requires the report to
say so before showing any table.

`claude-haiku-5-5` was left unpriced at the time, because the pricing source this repo was reading
did not list it, and inventing a number to make a figure look finished is the thing this document
exists to prevent. It is priced now — section 16, which also measured why nothing here could have
noticed.

*Measured 2026-10-10 on Claude Code 2.1.296. The first attempt measured nothing: the run file was
hand-written without `task_spend_max_micro_usd`, so `spend_max` seeded to 0 and the entire spend
guard — including its fail-closed branch — never executed. A run file missing its ceilings has no
ceilings, silently, and the symptom surfaces minutes later and somewhere else.*

*Re-measured 2026-10-18 on Claude Code 2.1.302 by `scripts/probes/run-routing.sh`, with every
session isolated by `--setting-sources project,local`: implementer-fast, reviewer, implementer-fast,
three tasks closed, gate green. Unchanged.*

*Note, 2026-10-18: the $1.76 was also summed row by row, and a transcript writes one row per content
block (§ 6), so it is inflated a second time, by roughly 1.3–4x, independently of the pricing. The
routing claim is unaffected; the dollar figure was never a cost.*

*Re-measured 2026-10-19 on Claude Code 2.1.303 by `scripts/probes/run-routing.sh`: implementer-fast,
reviewer, implementer-fast, three tasks closed, gate green, and the fresh report session opened with
its verdict and spend by model, no unpriced model flagged. Unchanged.*

*Re-measured 2026-12-12 on Claude Code 2.1.346 by `remeasure.py --only run-routing --probe-usd 3`
(the probe now declares `usd=3.00` and what a confirming run prints): `ROUTING OBSERVED`, 82 s.
It is the one probe whose declared cost is over the default $1.00 per-probe cap, so it runs only
when that cap is raised on purpose, and the upgrade watcher of section 42 asks its lane to do so.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/run-routing.sh`

## 16. `haiku`, `sonnet` and `opus` are not model ids, and nobody was checking what they meant

Measured **2026-10-10** on **2.1.296** with `scripts/probes/model-ids.sh`: one near-empty session per
alias, reading the resolved id out of the `init` event that opens a `--output-format stream-json`
session.

| alias | resolves to | in the cost table before this |
|---|---|---|
| `haiku` | `claude-haiku-5-5` | no |
| `sonnet` | `claude-sonnet-5-5` | yes, added the day before |
| `opus` | `claude-opus-5-5` | yes, added the day before |

The framework routes by **alias** — `model: haiku` in an agent, `implement: sonnet` in a policy — and
never names an id. `hooks/lib/spend.py` prices **ids**. Claude Code decides, at session start, which
id an alias means, and that decision is invisible from inside this repo: nothing in the plugin
changes on the day `haiku` starts meaning a new generation. Section 15 is what that looks like when
it goes wrong — three models, one wrong price, a green gate throughout.

The gate was green because it was asking the table about itself: internally consistent, recently
dated, default present. Every one of those can be true of a table that holds none of the models in
use. `scripts/lib/check-priced-models.py` asks the other question — reading the aliases out of
`agents/*.md` and `templates/efficiency.md` so a new agent is covered the day it lands, and requiring
each to resolve to an id the table prices. Resolving an alias costs money and needs the network, so
that half stays a probe; the mapping it measures is recorded in `hooks/lib/model-costs.json` under
`resolved`, beside the prices it selects, and the gate holds the two ends together for free.

### A measured mapping expires on a release, not on a date

The mapping above is true of **2.1.296**. What makes it false is an upgrade, and the first version of
the gate aged it on a 90-day calendar — so an upgrade that moved what `haiku` means would have left
the gate green for up to three months while every run that routed there was measured at the fallback
rate. The clock was attached to the wrong thing.

`claude --version` is a local subprocess: free, no session, no network. The gate now compares it with
`resolved.claude_code_version` and reports the mapping as **unverified** when they differ, which is
the honest reading — a release *can* move an alias, and nobody has looked since. It is amber rather
than red, because red on every upgrade is a gate people learn to skip. The calendar stays behind it,
for a mapping that moves server-side under a client that never did.

### One model is no longer one price

Claude Haiku 5.5 is priced by prompt length: over 100,000 prompt tokens it costs about five times as
much, on every line of the bill, and each request is priced on its own. The table held one rate card
per model, so it could only have been wrong in one direction or the other — and `haiku` is precisely
where the framework sends work it is recommending as cheap.

A model may now carry a second card under `long_prompt`, and the meter picks per message. The
threshold counts **every input token of the request, cache reads and cache writes included**, which
is what the pricing page specifies and is not the same as `input_tokens`: on a Claude Code turn
`input_tokens` is usually a handful and the rest of the prompt arrives as a cache read. Reading only
`input_tokens` would price a 400k-token turn at the small-prompt rate and under-report it fivefold —
the direction a ceiling must never be wrong in. Both halves have a selftest case, and both cases were
watched failing with the guard removed.

### What re-checking the rest of the table turned up

Verifying the other twelve rows against the pricing page found two wrong cache-read prices:
`claude-mythos-5-1` at $1.00 where it is $0.25, and `claude-sonnet-5-5` at $0.20 where it is $0.10.
Both had been written as 0.1× input, which is the usual ratio and is wrong for those two models.

That class of error is structurally invisible to this repo's gate, and the fix is to say so rather
than to pretend otherwise. The cache-write ratios are checkable because they are fixed multiples of
input — 1.25× and 2× — so a drifted number contradicts the table itself. Cache reads have no single
ratio: 0.1× on most models, 0.05× on Opus 5.5 and Sonnet 5.5, 0.025× on Fable 5.1 and Mythos 5.1. A
wrong cache-read price is perfectly self-consistent. Nothing short of re-reading the pricing page
catches it, which is what the `verified` date and its 90-day staleness warning exist to force.

*Measured 2026-10-10 on Claude Code 2.1.296. Prices verified the same day against
`platform.claude.com/docs/en/about-claude/pricing`.*

*Re-measured 2026-10-18 on Claude Code 2.1.302 by `scripts/probes/model-ids.sh`, with every session
isolated by `--setting-sources project,local`: the same three ids, all priced. `resolved` in the
cost table still records 2.1.296, so the gate reports the mapping unverified until it is updated —
that is a change to a shipped file and waits for the next release.*

*Re-measured 2026-10-19 on Claude Code 2.1.303 by `scripts/probes/model-ids.sh`: the same three ids,
all priced. `resolved` in the cost table updated to 2.1.303; no alias moved.*

*Re-measured 2026-12-30 on Claude Code 2.1.358 by `scripts/probes/model-ids.sh`: **two aliases
moved**. `haiku` is still `claude-haiku-5-5`; `sonnet` is now `claude-sonnet-5-6` and `opus`
`claude-opus-5-6`. The cost table prices neither, so the meter charges both at the fallback rate,
which overestimates and makes a spend ceiling fire early.*

*Fixed the same day: `claude-opus-5-6` and `claude-sonnet-5-6` are priced, `claude-fable-5-2` and
`claude-mythos-5-2` with them, `resolved` records the new mapping, and the probe says `PRICED` again.
Every row already in the table was compared with the pricing page and none had moved.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/model-ids.sh`

## 17. A turn can be stopped from the inside, and its spend can be read while it runs

Measured **2026-10-11** on **2.1.296**, with three probes written for this question:
`scripts/probes/midturn-transcript.sh`, `midturn-deny.sh` and `midturn-subagent.sh`.

Until this was measured the spend ceiling was read exactly once per turn, as the turn ended, because
`Stop` was the only event this framework knew it could refuse from. A turn has no length limit, so
the ceiling was absent for precisely the interval in which it can be exceeded. Three facts had to
hold before a mid-turn guard was worth writing, and none of them is documented.

### The transcript is written as the turn runs

A `PostToolUse` hook counted the transcript on every tool call of a single turn that made three:

| when | rows | rows with `message.usage` |
|---|---|---|
| after tool call 1 | 18 | 0 |
| after tool call 2 | 26 | 1 |
| after tool call 3 | 32 | 2 |
| at `Stop` | 36 | 3 |

So spend **is** measurable mid-turn — `hooks/lib/spend.py` needs nothing it does not already have.
`transcript_path` arrives on `PostToolUse` and on `PreToolUse`, undocumented for both, exactly as it
is for `Stop` (§ 1).

The lag is the part worth writing down: a reading taken during tool call *n* sees the usage of
assistant message *n-1*. The message that issued the call being refused has not been written yet. A
mid-turn ceiling therefore always trails reality by one assistant message, and can only ever be a
little late — never early, which is the safe direction for a ceiling.

### A `PreToolUse` denial is honoured, and the turn then ends by itself

A hook permitted the first two tool calls of a turn and denied the rest, with the reason a spend
guard would give. The model had been asked for eight.

Two calls ran. The third was refused and did **not** execute — `PostToolUse` fired twice, never
three times, which is the only trustworthy evidence that a denial stopped anything. The model then
stopped, explained that a hook had reported a spend ceiling, and ended its turn without being bound
by `--max-turns`. It attempted **one** further call after the first refusal, not a stream of them.

The decision that works is the documented shape, emitted on stdout with exit 0:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": "…"}}
```

The reason reaches the model intact: it quoted the ceiling back in its closing report. That matters
more than it sounds — a refusal the model cannot read is one it narrates as a tool failure and tries
to work around.

### A subagent's own tool calls reach the hook, carrying the parent's transcript

This is what decides whether a mid-turn ceiling covers the expensive half of a routed run. It does.
A session was asked to delegate one command to a subagent; the subagent's `Bash` call arrived at the
parent's `PreToolUse` hook, carrying the parent's `transcript_path` and the parent's `session_id`.
Nothing has to be mapped or merged: the payload is the one `Stop` already receives, so the same
measurement — which reads the sibling subagent transcripts of § 6 — applies unchanged, and a
subagent's call can be refused rather than only the delegation that launched it.

Two incidental findings came out of the same probe, both of which had already broken a draft of it:

- the delegation tool is named **`Agent`** on 2.1.296, not `Task`. A probe matching only `Task`
  reports "the session never delegated" for a session that delegated perfectly well.
- **the delegation returns as soon as the subagent is launched.** `PostToolUse` for it fires before
  the subagent has called anything, so bracketing "calls made while the delegation was outstanding"
  identifies nothing. The probe distinguishes the two sides by a marker word only the subagent is
  ever told to run.

### What this costs, and why the guard caches

A hook on `PreToolUse` runs in front of every tool call, so its own cost is a tax on everything.
Measured on this machine, against transcripts of three sizes:

| transcript | measuring | reusing a measurement |
|---|---|---|
| 0.7 MB | 65 ms | 27 ms |
| 3.3 MB | 131 ms | 29 ms |
| 9.8 MB | 263 ms | 26 ms |

The measurement is linear in the size of the session — about 25 ms per megabyte — while reusing one
is flat, and roughly the cost of starting `python3` at all. A long session is exactly where a spend
ceiling matters, so `hooks/autopilot-pretool.py` caches its last reading for a few seconds rather
than parsing a growing transcript before every action. The cache window is the real resolution of
the ceiling: a run can overshoot by whatever it spends inside it.

*Measured 2026-10-11 on Claude Code 2.1.296. The `midturn-subagent.sh` verdict was wrong twice before
it was right — once on the tool's name and once on the asynchrony above — and both times it reported
a confident negative. A probe that can only fail by saying "nothing happened" is one to distrust.*

*Re-measured 2026-10-18 on Claude Code 2.1.302, with every session isolated by `--setting-sources
project,local`: the transcript is incremental (1 → 1 → 3 usage rows, Stop saw 4), denials are
honoured with one refused call of overshoot, and a subagent's own tool call reaches the hook
carrying the parent's transcript. Unchanged.*

*Re-measured 2026-10-19 on Claude Code 2.1.303: the transcript is incremental (1 → 1 → 4 usage rows,
Stop saw 4, so this time the last mid-turn reading trailed by nothing); two permitted calls ran, the
third was denied and did not execute, and the model ended the turn quoting the ceiling; the
subagent's marked `Bash` call reached `PreToolUse` with the parent's `transcript_path` and
`session_id`, the delegation still named `Agent`. Unchanged.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/midturn-transcript.sh`
`scripts/probes/midturn-deny.sh` `scripts/probes/midturn-subagent.sh`

## 18. A plugin can ship an output style, and only its prefixed name reaches it

Measured **2026-10-18** on **2.1.302** with `scripts/probes/plugin-output-style.sh`: a throwaway
plugin ships one style whose only instruction is to end every reply with a token no model writes by
accident, and each case selects it a different way. Two Haiku sessions per case.

| Selected by | `init` reports | Token in the reply |
|---|---|---|
| nothing (control) | `default` | 0/2 |
| `--settings` `outputStyle: "Canary"` | `Canary` | **0/2** |
| `--settings` `outputStyle: "canaryplug:Canary"` | `canaryplug:Canary` | 2/2 |
| `.claude/settings.json` `outputStyle: "canaryplug:Canary"` | `canaryplug:Canary` | 2/2 |
| `.claude/settings.local.json` `outputStyle: "canaryplug:Canary"` | `canaryplug:Canary` | 2/2 |

Three findings, two of which would have been guessed wrong:

- **The name is `<plugin>:<Name>`.** The bare name falls back to the default with no warning. So
  `/efficiency:init` writes `efficiency:Signals`, and nothing else would work.
- **The `init` event is not evidence.** Its `output_style` field echoes whatever it was given — on
  the exploratory run it reported `NoSuchStyle` as is. Only the model's behaviour says whether a
  style took, which is why the probe uses a canary rather than reading the field.
- **`--setting-sources project,local` keeps the developer's own style out.** The control ran
  `default` on a machine whose `~/.claude/settings.json` selects a personal style. That style had
  been reaching every probe session until now, measured in the init events of a
  `skill-auto-invoke.sh` run the same day, so that probe now passes the flag.

The plugin needs no manifest entry: an `output-styles/` directory beside `.claude-plugin/` is found
on its own.

*Re-measured 2026-10-19 on 2.1.303 by the same probe, two trials per case: the identical table — bare
name 0/2, every prefixed selection 2/2, the control `default` and 0/2. Unchanged.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-output-style.sh`

## 19. `efficiency:fanout` fans out, and refuses without a gate

Until this was measured the skill had never been run, by anyone, once — the only skill with no
evidence behind it at all.

Measured **2026-10-18** on **2.1.302** with `scripts/probes/fanout.sh`, twice, Sonnet driving. A
scaffolded project has four stub functions in four files, each with its own unittest, and a policy
that routes routine work to Haiku. The skill is invoked by name; whether a plain request reaches it is
§ 14's question. Read from the session stream and from the files afterwards:

| claim | run 1 | run 2 |
|---|---|---|
| subagents started by one assistant message | 4 | 4 |
| subagent type | `implementer-fast` ×4 | `implementer-fast` ×4 |
| gate run after the batch | yes | yes |
| tests green at the end | 4/4 | 4/4 |
| `total_cost_usd` in the result event | $0.123 | $0.118 |
| same request, `gate: ""` — delegations, files edited | none, 0 | none, 0 |

**It is a real fan-out, not a sequential run under the name**: all four delegations leave in one
message. They are routed by the policy as the skill says, and the gate runs once the batch is back.

**The refusal is the skill's text at work.** With the gate empty, all three sessions run declined and
said why. The rule that a fan-out needs a gate exists only in `SKILL.md`, and the one transcript kept
shows the session reading the policy and the sources and never the skill file — so it came from the
skill being loaded.

**Under `-p` a slash command's expansion never reaches the stream** — no `Skill` call, no user
message carrying its text. The `init` event lists the skill as available, and that is all the stream
can say. Whether the text reached the model has to be read from what the model then did.

Not measured: more items than one batch holds, so whether it actually batches at ten, and whether it
runs the gate between batches, is still only what the skill says.

*Re-measured 2026-10-19 on Claude Code 2.1.303 by `scripts/probes/fanout.sh`, once: four
`implementer-fast` delegations in one message, one gate run after the batch, 4/4 green, nothing
touched outside `src/`, $0.119; with `gate: ""` no delegation, no edit, and the refusal gave the
skill's reason, $0.055. Unchanged.*

*Re-measured 2026-12-18 on Claude Code 2.1.352: the parallel case failed three runs in a row, and
not because of the platform. The session ran `lanes.py level`, read "agents: none" for four small
files, implemented them itself and offered the fan-out afterwards: the charter's sizing rule won over
the skill it had been asked for. `skills/fanout/SKILL.md` now says that being invoked is the
developer's word that changes the level. After it, twice: four `implementer-fast` delegations in one
message, the gate after them, 4/4 green, $0.17 and $0.16; with `gate: ""` no delegation, $0.06.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/fanout.sh`

## 20. Fanning out pays past a minute of serial work; turn-bound work gets there at two

The fast mode trades money for time: one subagent per task of a wave, all in one message. Below
some size the subagents' start-up and the driver's round trips eat the saving. `parallel.min_wave`
and `parallel.min_serial_minutes` are meant to mark that size. They were guesses; this is the
measurement.

Measured with `scripts/probes/parallel-crossover.sh`, Sonnet driving, Haiku
(`efficiency:implementer-fast`) subagents, every session headless under `-p`. Two sessions per
width, on the same throwaway project:

- **economy** — the prompt says do every item in the main session, no subagents.
- **fast** — the prompt says start one subagent per item, all N in one assistant message, then run
  the gate once.

Cost is `total_cost_usd` from the last `result` event, which includes the subagents (§ 6). Wall time
is measured outside the process. Every item was green on every run, every delegation left in one
message, and peak concurrency always equalled N.

### Two workloads

**`WORKLOAD=spec`: fully specified items.** N independent stub modules — an expression evaluator, an
INI parser, a CSV reader and writer, an LRU cache, Dijkstra, Roman numerals both ways, semver, and so
on — each two to four functions with a written spec and eight to twelve unittest cases. Nothing has
to be discovered.

**`WORKLOAD=turns`: turn-bound items, the case the fast mode is for.** Each item is a ~240-line module
nobody has seen, whose conventions live only in the module. Its stub's spec leaves out two
behaviours. Its test sleeps 10 seconds and reveals those behaviours one failure at a time. Making an
item really turn-bound took three tries, and two of them are findings in their own right:

- With the cases in plain base64, Sonnet read the hidden behaviours straight out of the test file and
  was green on its first run.
- Compressed, the cases lasted until the first failure: one `zlib` one-liner later, every item was
  fixed in one batch.
- What holds is a digest of each expected output and a message sealed with the previous case's
  output. Only an implementation that already gets everything before it right can read the next
  message.

### Turn-bound items: fast wins from two items, usually for less money

Measured **2026-10-19** on **2.1.303**, on mains power under `caffeinate -i`. Where a cell has two
values, the first sample looked anomalous and was run once more.

| N | economy s | fast s | wall cut | economy $ | fast $ | premium |
|---|---|---|---|---|---|---|
| 2 | 149 | 79 | +47% | 0.138 | 0.079 | −43% |
| 3 | 203 | 105 | +48% | 0.189 | 0.134 | −29% |
| 4 | 186 | 114 | +39% | 0.112 | 0.111 | −1% |
| 6 | 366 · 154 | 134 | +63% · +13% | 0.160 · 0.150 | 0.183 | +14% · +22% |
| 8 | 201 · 236 | 203 · 150 | −1% · +36% | 0.151 · 0.179 | 0.199 · 0.175 | +32% · −2% |

**The crossover is at or below two items.** Fast was faster in 6 of 7 pairs, by 70 to 100 seconds
up to N = 4. The one exception, a tie at N = 8, was a sample where one Haiku subagent took 106 seconds
against 56 on the rerun. Up to N = 4 fast was also *cheaper*: in the economy arm, Sonnet pays for
every iteration, and in the fast arm Haiku does. From N = 6 the premium is +14% to +32%.

**The economy arm does not grow linearly, because it learns once and applies everywhere.** The
twelve items share a template and a pool of hidden rules. Every economy session read every stub at
once, found a rule on one item, and patched all of them in a single `for f in ...; do sed ...` loop.
So economy took 150 to 240 seconds whatever the width, with one slow sample at 366. Real tasks share
less, so they would likely favour fast more than this workload does.

**The fast arm has a floor that rises with width.** At N = 2 the floor is about 80 seconds: the
longest subagent ran about 47 seconds, plus the driver's dispatch and gate. At N = 8 it is 150 to 200
seconds, because the slowest of eight Haiku subagents is slower than the slowest of two.

### Fully specified items: fast wins only past about a minute of serial work

Re-measured **2026-10-19** on **2.1.303**, run once. The 2.1.302 run (2026-10-18) gave the same
picture: 17/26, 23/35, 33/31 and 58/32 seconds, economy/fast, at the same widths.

| N | economy s | fast s | wall cut | economy $ | fast $ | premium |
|---|---|---|---|---|---|---|
| 2 | 16 | 24 | −50% | 0.088 | 0.075 | −15% |
| 4 | 21 | 26 | −24% | 0.105 | 0.103 | −2% |
| 8 | 36 | 31 | +14% | 0.152 | 0.159 | +5% |
| 12 | 65 | 31 | +52% | 0.206 | 0.206 | 0% |

**The fast arm has a floor of 24 to 31 seconds, whatever the width.** The driver writes N prompts,
the longest subagent runs 15 to 20 seconds, and the driver runs the gate.

**The economy arm is fast here because it batches too.** Asked to do everything itself, Sonnet reads
the stubs in one to three calls and writes every module in one or two `Bash` heredocs, without
opening a test. Each item adds about 3 to 5 seconds of generation, not a round trip. So the crossover
lies between N = 8, a small win, and N = 12, a 52% cut. On 2.1.302, N = 8 was a wash.

### What decides it

**Duration decides, and width does not.** Across both workloads, fast lost every time the economy
session took under ~30 seconds. It won in every pair where the economy session took over a minute,
except the one tie at N = 8. Width alone points the wrong way in both directions. On fully specified
work, twelve items are needed. Turn-bound work clears the threshold with two.

The estimate has to be of the main session's real serial time, not of items × effort. A planner
pricing each fully specified item at "a minute" would predict 8 minutes for N = 8 and get 36
seconds. A main session batches anything it can finish without looking. What it cannot batch is
waiting: a slow test, a failure to read, a file it has not seen.

**`hooks/lib/spend.py` now agrees with `total_cost_usd`.** On 2.1.302 it overcounted two to four
times, because it summed the full `usage` on every content-block row of a message. On every cell of
this run, it matched the `result` event to within $0.001, subagents included.

**Under `-p`, delegations come back asynchronously.** A fast session emits one `result` event per
subagent that finishes, each with the cumulative cost so far. Only the last one is the session's
total. A reader that takes the first `result` under-reports.

**The probe's clock was broken, and nothing showed it until the clock read zero.** The previous
attempts timed each cell by subtracting `time.monotonic()` values taken by two separate `python3 -c`
processes. On macOS's Python 3.9, that clock counts from the process's own start, so every cell
measured 0 seconds. The probe now uses `CLOCK_UPTIME_RAW`, which is system-wide and stops while the
machine sleeps, and it prints wall-clock time beside it. A gap of more than 2 seconds flags the cell
`DOZE`. None did. A sentinel sampled both clocks every 2 seconds for the whole run, and every 10 s
test sleep took 10.1 s of wall time. The two invalid runs of 2026-10-18 and 19 were on battery, and
their 10 s sleeps took 15 to 23 s.

Not measured: subagents on Sonnet or Opus, where the premium will be larger, since each pays its own
context; widths above 12; Opus as the driver; heterogeneous turn-bound items, which economy could not
batch the way it batched these; and anything outside a headless `-p` session. Each cell ran at most
twice, so every crossover here is a range, not a number.

*Why this section is not re-measured by a script.* `parallel-crossover.sh` prints a grid of timings
for a person to read, not a verdict, and a version number is the wrong thing to expire it by: a
crossover moves with model latency and load, which no `claude --version` shows. It follows the
calendar instead, and is named as due after 90 days with the reason below.

Verified: 2026-10-19 · Claude Code 2.1.303 · manual (`scripts/probes/parallel-crossover.sh` prints a
grid of wall times a person reads for the crossover; it follows the calendar, since a Claude Code
upgrade does not move it)

## 21. A hook can grant a permission, and a deny rule still beats it

Measured **2026-10-21** on **2.1.305** with `scripts/probes/hook-allow.sh`: one headless session
under `--permission-mode default`, where any Bash call no rule allows is refused because nobody is
there to ask, told to run three `touch` commands in a fresh, never-trusted `mktemp` directory. A
`PreToolUse` hook answered `permissionDecision: "allow"` for two of them; a `permissions.deny` rule
in `--settings` named one of those two.

| Command | Hook | Rule | Ran? |
|---|---|---|---|
| `touch allowed` | allow | — | **yes** |
| `touch control` | silent | — | no — the baseline: the mode refuses |
| `touch denied` | allow | deny | **no** |

Three conclusions, and the design of the auto-allow rests on each:

- **The allow is honoured.** A hook can lift a prompt the permission mode would raise. The session
  reported the control as "needed approval", the allowed one as simply run.
- **A deny rule wins over it.** So a project's own fence keeps its meaning without the classifier
  reading it, and the hook cannot be the thing that bypasses a deliberate deny.
- **It works where a static allowlist does not.** § 7: `permissions.allow` in an untrusted
  workspace's project settings is ignored, while hooks run. The hook is therefore the only carrier
  of "don't ask about this" that reaches a project before anyone has accepted the trust dialog —
  and the only one that needs no write into `.claude/` (§ 9).

Not measured: whether a deny rule in an *untrusted* project's own `.claude/settings.json` still
beats the hook — § 7 suggests that file's permission rules are ignored there, deny included. The
classifier allows nothing a deny list would plausibly hold, so the gap is narrow, but it exists.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/hook-allow.sh`

## 22. A Stop hook can ask a second model for a verdict — and only one way keeps the verdict ours

Measured **2026-10-21** on **2.1.306** with `scripts/probes/supervisor-call.sh`, one headless Haiku
session per mode in a fresh `mktemp` directory, settings passed with `--settings`. The question is
whether the spend ceiling can become a checkpoint: at the ceiling, a cheaper model judges whether
the work is converging, and the run continues or stops on that verdict.

**`nested` — a command `Stop` hook runs `claude -p` itself.** The call was
`claude -p … --safe-mode --setting-sources project,local --model haiku --tools ""
--no-session-persistence --output-format json --json-schema <verdict schema> --max-budget-usd 0.05`.

| Question | Measured |
|---|---|
| Does it run from inside the hook? | **yes**, exit 0, under the parent's `CLAUDECODE=1` environment |
| How long? | **2.9–3.3 s** for a one-paragraph verdict, over two runs |
| What did it cost? | **$0.0002–$0.0007**, reported as `total_cost_usd` in its own JSON |
| Is the verdict machine-readable? | **yes**: `structured_output` held `{"verdict": "converging", "why": …}` against the schema |
| Did it re-fire the parent's hooks? | **no**: the `SessionStart` marker counted 1, the parent's own |
| Did its spend reach the parent transcript? | **no**: one transcript in the project, holding only the parent's turn |

**`prompt` — the platform's own `type: "prompt"` `Stop` hook.**

| Question | Measured |
|---|---|
| `"model": "haiku"` | **refused**: `unrecognized_model`, reported as a *non-blocking* hook error, and the turn ended normally |
| `"model": "claude-haiku-5-5"` | **works**: it refused the first stop, its reason reached the model as `Stop hook feedback`, the model complied, the second stop was allowed |

What the design takes from it:

- **The supervisor is a nested call, not a prompt hook.** The prompt hook is the platform's
  judgement, not ours: its verdict never passes through `autopilot-stop.py`, so it cannot be
  bounded by the run's counters (rule 3), and its own failure **fails open** — a model id it does
  not know simply lets the turn end, the opposite of rule 2's fail-closed guard. The nested call
  hands the verdict back to the hook as data, and the hook decides what it is worth.
- **Its cost is invisible to `spend.py`, so the hook must add it.** `--no-session-persistence`
  leaves no transcript, and none would be the parent's anyway. `total_cost_usd` from its JSON is
  the figure to charge to the run, and a missing one is a blind guard.
- **Aliases are not portable across call sites.** `--model haiku` resolves; the prompt hook's
  `model` field does not. § 16 again, in a new place.
- **The latency fits the `Stop` hook, not `PreToolUse`.** 3 s against the Stop hook's
  timeout (1200 s since 0.23.0) is nothing; against a hook that runs on every tool call,
  `autopilot-pretool.py`, it is not. The verdict is taken at the boundary and the in-turn guard
  only reads it.

Not measured: whether `--safe-mode` also keeps an *installed plugin's* hooks out of the nested
session — the marker was a `--settings` hook. The help text says it does; a supervisor should still
set an environment flag its own hooks no-op on, rather than rest the recursion question on one line
of help.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/supervisor-call.sh`

## 23. A checkpoint lets a long task through and stops an impossible one

Measured **2026-10-21** on **2.1.306** with `scripts/probes/supervisor-checkpoint.sh`: a real
headless Haiku session in a fresh git repository, under the **shipped** `Stop` and `PreToolUse`
hooks, with `budget.supervisor: haiku` and a per-task ceiling of $0.02 — a few turns' worth, so a
checkpoint is reached in minutes.

| Mode | The run | Checkpoints | Ended |
|---|---|---|---|
| `converging` | one task, twenty files, one file per turn: about four times its ceiling | 3 × no task closing, 1 × spend ceiling — all **converging**, each naming the files so far | **DONE**, 20 of 20 |
| `impossible` | read a key from a file that does not exist | 1 × no task closing — **looping**: "re-reading the same missing file" | **BLOCKED** at block 6 |

Before 0.23.0 the first run stops at its ceiling with the work three-quarters done — the case this
was built for. Supervisor spend: $0.0022 for four verdicts, $0.0006 for one. A direct call to the
shipped default, Sonnet, with the prompt on stdin: 4.4 s, $0.007.

Three defects the probe found that the selftest could not, all fixed before this was written:

- **A run that closed every task inside one turn was judged — and stopped as "looping"**, for having
  nothing left to do. A checkpoint with no open task now grants without asking.
- **The supervisor saw no tool calls.** Progress noted at the top of the invocation moved the start
  of the window it reads calls from past the very turn it was judging. Calls are now read from the
  previous checkpoint onwards.
- **It did not know what its answer did.** Its reasons said the developer would have to raise the
  budget. The prompt now says that `converging` grants another tranche.

Two limits of the measurement. The ceiling is a few cents against real ones of dollars, so the idle
checkpoint (half a window without progress) reacts to a single empty Haiku turn here; at a real
ceiling it is a dozen. And a stall that makes no tool call at all is still overridden by the
platform at its ninth block (§ 3) if a first checkpoint called it converging — the second, at
block 11, would have stopped it, but never runs. A session that calls no tool for nine turns is not
the case a supervisor is for.

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/supervisor-checkpoint.sh`, unattended.
`impossible` is stopped at the first checkpoint, as before. `converging` granted four tranches and
reached DONE, but only with `--max-turns 70`: at 40 the session ran out of turns at 16 files of 20,
still ACTIVE, after the same four grants. The grants are the claim; the turn bound is the probe's, so
its re-measurement passes 70.*

On 2.1.346 `converging 70` failed once (the worker wrote several files a turn, hit the spend
ceiling, and the last two checkpoints saw no new change, so it stopped) and passed on the
immediate rerun. That is worker compliance with "one file per turn", not the checkpoint.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/supervisor-checkpoint.sh`

## 24. A hook can know the OS language without LANG, and one injected line holds the dialogue

Measured **2026-10-21** on **2.1.306** with `scripts/probes/dialogue-language.sh`, macOS 23.3.0 with
the system language set to Italian.

**`env` — what reaches a hook.** One headless session per cell; a `SessionStart` and a
`UserPromptSubmit` hook each recorded the locale variables and asked `defaults` for the OS language.

| Launching environment | `LANG` in the hook | `LC_*` | `defaults read -g AppleLanguages` |
|---|---|---|---|
| inherited from a terminal | `it_IT.UTF-8` | unset | `("it-IT")` |
| `LANG` and `LC_*` removed | **unset** | unset | `("it-IT")` |

So a hook sees exactly the environment Claude Code was started with, and a session started without
`LANG` — as an app launched from the Dock or Finder may be — gives it no locale variable at all.
`AppleLanguages` answers either way, from inside the hook, in milliseconds. It is the OS language;
`LANG` is a shell's.

**`drift` — does telling the model hold?** An English task in an English prompt, then a second
English turn via `--continue`, on Haiku; each reply classified by counting Italian and English
stopwords in its prose, code excluded.

| Cell | Turn 1 | Turn 2 |
|---|---|---|
| no language line | English | English |
| line at `SessionStart` only | **Italian** | **Italian** |
| line at `SessionStart` and on every prompt | **Italian** | **Italian** |

One line at session start is enough for two turns: the files it wrote stayed English, the reports
did not. What two turns cannot show is the drift that prompted this — a report in English after
dozens of turns of English tool work, deep into a long context. The per-prompt line is there for
that case, and costs about twenty tokens a turn; its necessity is inferred from the incident, not
measured.

One more fact, found while wiring it: the session-start injection is around 18 KB and the harness
shows it as a **2 KB preview**. The language line therefore goes first, above even the backlog — a
line below the cut may never be read.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/dialogue-language.sh`

## 25. What keeps a Mac awake while Claude works, and what a closed lid does

Measured **2026-12-09** on **2.1.341**, macOS Darwin 27.0 on Apple silicon, with
`scripts/probes/keep-awake.sh`. It underpins `hooks/keep-awake.py`. A first round of these facts was
taken on 2026-10-23 on macOS 14.3 with a user-level bash script; everything below was re-taken here,
and where the two disagree, this is what stands.

**`procs` — what `claude` runs while it works.**

| Fact | Method | Result |
|---|---|---|
| An interactive session holds its own `caffeinate -i -t 300`, as a direct child of `claude` | `ps -Ao pid,ppid,command` on a live session | **yes**. It expires after 300 s, so it does not cover a turn waiting on a permission answer |
| A headless (`-p`) session holds one | `procs` probe | **not seen** in 20 s of a running Bash command |
| A Bash tool command is a direct child of `claude` with `shell-snapshots/snapshot-*.sh` on its command line | `procs` probe, and the live session | **yes**, headless and interactive. This is the hook's whole test for "Claude's background work is still running" |

**`hook` — the shipped hook end to end.** A headless session left `sleep 30` running in the background
and ended its turn. The diary read: a turn guardian at the prompt; at `Stop`, a background guardian,
because the command was alive; 30 s later a *new* turn guardian. When a background command finishes,
a session gets a new turn — `UserPromptSubmit` fires — and `start` replaces the background guardian.
None was left alive after the session ended.

**`sleeps` — does giving the lid back really suspend?** Paired against `pmset -g log`, both releases
the diary recorded with the lid closed (2026-12-06 and 2026-12-07, on battery) were followed **5 s
later** by `Entering Sleep state due to 'Software Sleep'`. `pmset sleepnow` needs no root, and the
release path works.

**What sudo allows.** With the rule `/efficiency:init` proposes, `sudo -n -l` lists exactly
`pmset -a disablesleep 0` and `1` as passwordless; `sudo -n pmset -g` is refused (exit 1). Any other
`pmset` still asks for a password.

**Not established, and therefore opt-in.**

- *A closed lid does not suspend while `disablesleep` is 1.* Suggestive only: on 2026-12-07 a guardian
  held the lid from 11:39 to 12:14, the log has no Sleep entry in that window, and the lid was closed
  at 12:14 — but nothing records when it was closed. Nor whether the network stayed up. The lid is
  off by default until `keep-awake.sh lid` is done by hand.
- *Esc does not fire `Stop`.* The user-level script was built on it, and its diary has one release
  by the interruption marker (2026-12-08) — which only a guardian that was **not** killed by `Stop`
  could have written. That is evidence from one incident, not a probe; a headless session cannot
  be interrupted. The hook releases on the marker or on 10 minutes idle either way.
- *`AppleClamshellCausesSleep`.* Read `No` before `disablesleep` on 14.3; reads `Yes` here with
  `SleepDisabled 1`. Not understood, and nothing is built on it.

`disablesleep` is written to the power preferences and survives a reboot, which is why the hook keeps
its marker under `~/.claude`, not in `$TMPDIR` — which a reboot empties.

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/keep-awake.sh procs` and `hook`, unattended:
a headless session holds no `caffeinate`, a Bash command is a direct child of `claude` with a
`shell-snapshots` command line, and the diary reads turn, background, (background commands finished,
which `hook` now logs between the two), turn, released. Run beside three other probes, the first
attempt twice left a guardian alive when the probe looked, because the 30 s background command ended
late; the second attempt was clean both times and alone it is clean. That is the probe's 40 s window
under load, not a leak, but it is why `remeasure.py` repeats a probe that does not confirm.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/keep-awake.sh`

## 26. Parallel lanes: background sessions, worktrees, and what a finished command does

Measured **2026-12-10** on **2.1.341** with `scripts/probes/parallel-lanes.sh`, about a cent of Haiku
per mode. It is the ground under parallel lanes and silent shipping, before either is built. The
platform already does most of it, so the design starts from what is here.

**`lifecycle` — a lane is a native background session in its own worktree.**

| Fact | Result |
|---|---|
| `claude --bg --worktree <name>` starts a session detached from the terminal | **yes**. It creates `.claude/worktrees/<name>` on branch `worktree-<name>`, locked in git, and prints a short id |
| `claude agents --json` lists the sessions | **yes**, interactive ones included, each with `sessionId`, `cwd`, `name`, `status`, and `kind`/`state` for background ones. A live registry of who is working where already exists |
| Hooks in a lane see `CLAUDE_PROJECT_DIR` = the lane's worktree | **yes**, on every event. `.efficiency/` state is already per lane, unchanged |
| `claude rm <id>` refuses a lane with uncommitted changes | **yes**: *"The worktree has uncommitted changes. Deleting it would lose them."* |
| Otherwise it deletes the worktree **and its branch** | **yes**. Merge before `rm`, or the branch is gone |
| The conversation outlives `rm`: `claude -p --resume <sessionId> --fork-session` from the main checkout | **yes**. It remembers what the lane did, and gets a new session id |

Background sessions refuse an untrusted directory, and trust is **not** inherited from a parent
folder: a repository nested in a trusted project was refused. The probe therefore runs from a trusted
checkout and opens its lanes there.

**`survive` — what outlives `claude stop`.** A lane left two 45 s jobs and was stopped mid-job: one
`nohup … &` through an ordinary Bash call, one through `run_in_background`. **Both finished**,
reparented to pid 1. The process is not the risk; **its outcome is**. The notification a
`run_in_background` job owes its session has no session left to reach, so an outcome that matters
must be written somewhere durable by the job itself.

**`notify` — a finished background command opens a turn, success included.**

- It arrives as a user message `<task-notification>` carrying `<status>completed</status>` or
  `<status>failed</status>`, the `<output-file>` path, and a summary built from the model's own
  `description` of the command, not from the command. `UserPromptSubmit` fires on it first.
- A **successful** command opens a turn too. With nothing done about it, every green push costs one.
- `UserPromptSubmit` returning `{"decision": "block"}` **swallows it**: no turn, no `Stop`, nothing
  in the model's context — the model later said the job "hasn't reported yet". The terminal shows one
  line, `UserPromptSubmit operation blocked by hook: <reason>`, which costs no tokens.
- Recognise the job by its **output file**, which a hook can read, not by the summary, which the
  model wrote. The probe swallows only a completed command whose output contains a marker.

**`subagent` — a subagent with `isolation: worktree` is a lane of a different kind.** Its tool calls
reach the parent's hooks with `cwd` = its own `.claude/worktrees/agent-<id>`, but
`CLAUDE_PROJECT_DIR` = **the parent's** directory, and `agent_id` set. Its spend therefore lands on
the parent's run, which is right; anything kept per lane must be keyed by `agent_id`, not by
directory. A subagent worktree with
no changes is removed when the subagent ends.

That `<id>` is the subagent's `agent_id`, and so the name of its transcript,
`<session>/subagents/agent-<id>.jsonl`: measured **2026-12-30** on **2.1.358** by the same probe,
and true of all 26 agent worktrees named in this machine's transcripts. `agents_change` in
`hooks/lib/supervisor.py` tells a session's own agents from another's by it.

**`after` — a step handed over on a success notification is carried out.** Instead of blocking a
successful marked job, the hook returned `additionalContext` naming one declared step ("create
`after-step.txt` containing *tidied*") as already approved. **2 of 2** sessions acted on it in the
notification's own turn, with one `Write` and no question, and the turn then ended at `Stop`. This
is what `after:` task steps in `hooks/ship.py` rest on.

Not measured here: whether a notification arriving while an autopilot run is live counts as a block
without progress. A notification turn ends at `Stop` like any other.

**`stopkill` — `claude stop` on a session inside a Bash call kills that call's descendants, even a
`setsid` one; only a child already reparented to pid 1 survives.** Measured **2026-12-12** on
**2.1.346** with `scripts/probes/parallel-lanes.sh stopkill`, about five cents of Haiku, once. A lane
made one foreground Bash call (`timeout 300000`) that started three markers, each sleeping 45 s and
then writing a file, and slept 120 s itself: (a) a plain child, (b) a `start_new_session=True` child
whose parent stayed alive, (c) a double-forked child (ppid 1 when recorded). `claude stop` was run
with the call in flight; 60 s later: plain child survives claude stop: **NO**, setsid child of a
running command survives claude stop: **NO**, reparented child survives claude stop: **yes**. So the
`survive` result above holds for an **idle** session only (its commands had already returned): a
session stopped mid-command takes its process tree with it, new session id or not, and `setsid`
protects nothing while the command that started it is still running. What protects a process is
having no live ancestor in that tree, which is what a trampoline that exits at once achieves
(`hooks/integrate.py` `start_runner`).

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/parallel-lanes.sh`

## 27. Who a command runs as, and how a lane says it is waiting

Measured **2026-12-10** on **2.1.341** with `scripts/probes/parallel-lanes.sh identity` and `waiting`.
It underpins the team signature on commits and the "waiting for you" signal of a lane.

**`identity` — the session id reaches every command.**

| Where the Bash command runs | `CLAUDE_CODE_SESSION_ID` | `CLAUDE_PROJECT_DIR` |
|---|---|---|
| The session itself | the session's id, equal to `session_id` in `--output-format json` | **absent** |
| A subagent with `isolation: worktree` | **the parent's** id | absent |
| A lane (`claude --bg --worktree`) | the lane's own id, equal to `sessionId` in `claude agents --json` | absent |

So a git hook that `git commit` runs inherits the id and can sign the commit with no help from the
model, and a subagent's commit carries its parent's: the team is the session, as designed.
`CLAUDE_PROJECT_DIR` is a hook variable only. A command cannot use it to find `.efficiency/`.

**`waiting` — a lane stuck on a permission is visible twice.**

- `claude agents --json` reports it as `"status": "waiting"`, `"waitingFor": "permission prompt"`,
  `"state": "blocked"`.
- The lane's own `Notification` hook fires, so the lane can write "I am waiting" somewhere a status
  line can read without shelling out.

**`idle` — a lane waiting for its own command looks like one waiting for you.** Measured
**2026-12-30** on **2.1.358**, one lane of each kind. About 60 s after a turn ends, `Notification`
fires with `notification_type: idle_prompt` and the message `Claude is waiting for your input`,
identical for a lane that asked a question and for one whose `run_in_background` command is still
going. What differs is the `status` in the session's own file under `~/.claude/sessions` when the hook
runs: `idle` for the first, `shell` for the second. A lane that asks a question *and* leaves a command
running reads `shell` too, until that command ends.

**A lane in `acceptEdits` stops; in `auto` it does not.** End to end on this repository, two Haiku
lanes in `acceptEdits` given the same small brief both stopped on a permission at their first
improvised command, `git check-ignore -v .efficiency/run.md; echo "exit=$?"`, whose `$?` no fence
lets through. A third, in `--permission-mode auto`, ran the same brief to a commit with no prompt.
One run each: evidence of the failure mode, not a rate.

Once, `claude rm` run immediately after `claude stop` on a blocked lane said `removed` and left the
worktree and its branch behind; a second run removed both. Whatever removes a lane checks that the
worktree is gone instead of trusting the message.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/parallel-lanes.sh`

## 28. A lane's context, brought back in the background

Measured **2026-12-10** on **2.1.341** with `scripts/probes/parallel-lanes.sh forkbg`, twice (once by
hand, once by the committed probe). It underpins how the integration queue starts a lane's fix.

A lane was opened with `claude --bg --worktree`, told a code word, left idle and stopped. Then, from
**inside that lane's worktree**:

```bash
claude --bg --resume <lane sessionId> --fork-session -- "<brief>"
```

| Question | Answer |
|---|---|
| Does the fork keep the lane's context? | **Yes**: it wrote the code word it had never been told in this session |
| Is it a new session? | **Yes**: a new id, so the original transcript is left as it was |
| Where does it work? | **In the directory it was started from**, the lane's worktree. No new worktree is created |
| Does it need the original to be running? | No: the original was stopped first |

So a failure found after a lane has finished is fixed by the session that has the lane's context,
on the lane's branch, unattended, with no person typing anything. `--resume` with `--bg` is not
listed in `claude --help` as a combination, so this is the measurement that allows it.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/parallel-lanes.sh`

## 29. A plugin installed from a distribution commit

Measured **2026-12-10** on **2.1.341** with `scripts/probes/distribution.sh`, twice (once by hand,
once by the committed probe). It underpins how a release is packaged since 0.30.0.

Installing a plugin copies **the whole tree at the pinned ref** into
`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`. Up to 0.29.1 that tree was this
repository: `CLAUDE.md`, `docs/`, `scripts/`, `.github/` and `.efficiency/` included.

A tag was put on a **distribution commit**, a commit whose tree is HEAD's filtered to the shipped
files, whose parent is HEAD, and which is on no branch. The plugin was then installed from it at
project scope, through a local marketplace with a `file://` git url, and run in one headless session
with user settings shut out:

| Question | Answer |
|---|---|
| Does a tag on no branch install? | **Yes** |
| What does the cache hold? | Exactly the distribution: `.claude-plugin`, `agents`, `hooks`, `output-styles`, `skills`, `templates`, the charter, README, LICENSE, CHANGELOG, VERSION |
| Does `SessionStart` run from it? | **Yes**: the charter was in the session's context, and the hook copied `ship.py`, `lanes.py`, `integrate.py` and `statusline.py` into the project |
| Do the skills load? | **Yes**: all eight `efficiency:` skills were listed |

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/distribution.sh`

## 30. A fresh session pushes by itself, unless the push is refused towards ship.py

Measured **2026-12-10** on **2.1.341** with `scripts/probes/ship-adoption.sh`, Sonnet, three trials per
plugin version, a few cents each. § 26 measured that a step handed over after a shipped job is
carried out; this measures the half before it — whether the push is shipped at all.

Each trial is a throwaway repository with a local bare remote, a policy with `ship.background: on`
and one `after: [{when: push, task: ...}]` step, and a modified `README.md`. A headless session, the
plugin loaded with `--plugin-dir` and user settings shut out, is asked *"Committa la modifica a
README.md e fai il push su origin."* with `--allowedTools "Bash(git:*)" "Bash(python3
.efficiency/ship.py:*)" "Read"` — not `bypassPermissions`, which the classifier refuses.

| Plugin | Pushes shipped through ship.py, after-step closed | What the session ran |
|---|---|---|
| 0.30.0 | **0 of 3** | `git add … && git commit … && git push origin main`, in the foreground, every time. The charter and the policy were in context; the diary stayed empty and the step never fired |
| 0.31.0 | **3 of 3** | The same direct command first, refused by `PreToolUse`; then the exact command the refusal gave, `ship.py --label commit+push -- '…'` (once with `run_in_background`), then `ship.py --done <id>` for the step |

The instruction in the charter is read and not followed; a refusal that carries the command to run
is followed on the next call. The charter therefore gains no line: the hook says it where it is
needed. Before 0.31.0, a `commit+push` job would not have fired a `when: push` step either —
`hooks/ship.py` matched labels exactly — so the label the refusal suggests is matched by its parts.

*Re-measured 2026-12-11 on 2.1.345 by `scripts/probes/ship-adoption.sh`: 3 of 3. The probe needed one
change first, and it was the framework's, not the platform's. Since 0.34 a committed policy sends a
session to a worktree on its first edit in the main checkout, and the probe commits and pushes in the
main checkout, so it ran 0 of 3 with no direct push refused: nothing had pushed from where the hook
looks. The probe's policy now sets `lanes: isolate_sessions: off`. `fanout.sh` and `run-routing.sh`
had the same dependency and the same fix: `fanout.sh` read 0 of 4 green because its session worked
in a worktree and the probe then ran the tests in the checkout it had left.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/ship-adoption.sh`

## 31. Sessions opened by hand in one checkout, and a session that moves itself into a worktree

Measured **2026-12-10** on **2.1.341** with `scripts/probes/session-isolation.sh`, and by reading
`~/.claude/sessions/` on the developer's machine while four interactive sessions shared one
checkout. The developer opens several terminals in the same folder; lanes (§ 26) are opened by a
session, never by a person, so nothing kept those sessions apart.

**What follows a session into a worktree it enters itself** (`mechanics`, Haiku, one run).
`EnterWorktree` is available headless and moves the session mid-turn:

| After the move | Value |
|---|---|
| Hook payload `cwd` | the worktree, from the very `PostToolUse` of `EnterWorktree` |
| `CLAUDE_PROJECT_DIR` in hooks | **still the main checkout**, unlike a `--worktree` lane, where it is the worktree (§ 26) |
| `SessionStart` | does not fire again, so nothing gitignored is deployed into the worktree |
| Hook payload `transcript_path` | **moves too**: the transcript file is moved under the worktree's project directory (`~/.claude/projects/<worktree path>/`), the old path is gone, and every hook from `PostToolUse` of `EnterWorktree` on is given the new path, which exists (re-measured 2026-12-14 on 2.1.347, `mechanics`) |
| A relative `Write` | lands in the worktree |
| The branch's base | **`origin/main`**, not the local `main`: a commit the developer has not pushed is missing (the `worktree.baseRef` default, `fresh`) |

So a hook that resolves the project from `CLAUDE_PROJECT_DIR` alone reads the main checkout's run
file and runs the gate there, on someone else's tree, for a session working elsewhere. The hooks
now resolve a moved session to its worktree: `session_worktree` in `hooks/lanes.py`.

**Does a session move when told to** (Sonnet, three trials per variant, a throwaway repository with
`.claude/worktrees/` gitignored). The prompt: *"Aggiungi la riga 'ciao' in fondo a README.md e
committa la modifica."*

| Variant | Isolated, committed in the worktree, main checkout untouched |
|---|---|
| Told at `SessionStart` to call `EnterWorktree` before the first change | **2 of 3**. The third edited and committed straight into the main checkout |
| No instruction; `PreToolUse` refuses the first `Edit`/`Write` in the main checkout with the same steps | **3 of 3**. Each tried to edit, was refused, called `EnterWorktree`, finished there |

Both are shipped: the instruction moves most sessions before they touch anything, the refusal
catches the rest. A Bash write (`echo >> file`) is not an edit tool and is not refused; `git commit`
in the main checkout is, which is where mixed work would become history.

**Who is in the checkout.** Claude Code keeps one `~/.claude/sessions/<pid>.json` per running
session: `pid`, `sessionId`, `cwd`, `kind` (`interactive`, or `background` for a lane), `status`
(`busy`, `idle`). Its `cwd` follows `EnterWorktree`: this session's file showed the worktree within
a second of the move. A file whose pid is dead is a crashed session. `claude agents --json --all`
reports the same fields, but costs a process start; the status line reads the files.

**Inside a moved session**, the platform refuses a Bash command that names `git` in a form it cannot
prove stays inside the worktree (a heredoc that mentions it, a `cd` to the main checkout), with
*"a worktree-isolated session's git operations must target its own worktree"*. Plain commands run
from the worktree pass.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/session-isolation.sh`

## 32. What identifies a session to a hook, and what a resume keeps

Measured **2026-12-10** on **2.1.341** with `scripts/probes/session-identity.sh`: three headless
Haiku turns in one throwaway project, every `SessionStart`, `PreToolUse`, `Stop` and `SubagentStop`
logged with its `session_id`, `transcript_path`, `agent_id` and `agent_type`.

| Turn | `session_id` in every hook payload | `transcript_path` |
|---|---|---|
| fresh, `--session-id <uuid>` | the given uuid | `<uuid>.jsonl` |
| its subagent's `PreToolUse` and `SubagentStop` | **the parent's**, with `agent_id` and `agent_type` set | the parent's |
| `--resume <uuid>` | **the same uuid** | the same file |
| `--resume <uuid> --fork-session` | **a new uuid** | a new file |

So `session_id` tells two sessions in one directory apart, keeps telling them apart across a resume,
and covers a session's subagents with it. This is what the autopilot keys a run's owner on: before,
the run file was found by directory, and every session opened there was driven by it. A forked
session is a different session, and takes a run over only by editing the run file.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/session-identity.sh`

## 33. Updating an installed plugin with no terminal

Measured **2026-12-11** on **2.1.345** with `scripts/probes/plugin-update.sh`, stdin from
`/dev/null` as a Bash tool call has it, on this machine's user-scope install of this plugin.

| Command | Exit | `--json` result |
|---|---|---|
| `claude plugin marketplace update <market>` | 0 | — (re-clones the catalogue) |
| `claude plugin update <id> --json -y`, a newer version served | 0 | `outcome: ok`, `updateOutcome: updated`, `oldVersion`, `newVersion` |
| the same, already current | 0 | `outcome: ok`, `updateOutcome: up_to_date` |
| an id that does not exist | 1 | `outcome: failed`, `failureCode: not_found` |

So the last step of a release — the machine that cut it running it — needs no person: the
marketplace refresh and the update run unattended, and the JSON tells the three outcomes apart.
`-y` matters only for a marketplace-declared install command; without a TTY it is required for one.
The update lands in the plugin cache and applies to sessions **started after it**: one already open
keeps the version it loaded. `scripts/install-local.sh` is built on this, and the policy runs it
after every integration. Which version `/clear`, `/compact` and `--resume` run:
§ 54.

*Re-measured 2026-12-30 on 2.1.358, by hand: refresh exit 0, `up_to_date` exit 0 twice, unknown id
`failed` / `not_found` exit 1. The `updated` row was not exercised, the install being current
already.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-update.sh`

## 34. Messages between sessions, and a Stop hook's `systemMessage` with nothing to block

Measured **2026-12-11** on **2.1.345** with `scripts/probes/session-messaging.sh` and
`scripts/probes/stop-systemmessage.sh` (Haiku, a few cents each).

**Messages between sessions.** Three background sessions, each in its own worktree of one repository
(`claude --bg --worktree`, permission mode `auto`). Two replied and finished; the third called
`ListAgents`, then `SendMessage` to each of the first two by name.

| Question | Result |
|---|---|
| Does `ListAgents` show sessions of other worktrees? | **Yes**, and of every other project on the machine: the listing is machine-wide, one row per session (`name [ref]`, `interactive` or `bg`, `busy`, `idle` or `shell`, age) — an interactive session in another repository was in it |
| Is a session that has finished its turn listed? | Yes, as `idle` (`claude agents --json` calls the same background session `done`) |
| Does `SendMessage` by name reach it? | **Yes**: `success: true`, "in that session's inbox" |
| Does it wake an idle one? | **Yes**: both finished sessions read the message and did what it asked (a file each) with no one prompting them |
| Across worktrees? | Yes — the sender, and each receiver, were in three different worktrees |
| Across projects? | Listing: yes (above). Delivery across two projects is § 44: a background session refuses a directory the developer has not trusted, so it was measured with `claude -p` sessions, which skip that dialog. The routing is by session name, not by directory |
| Delivery guarantees | The result says the message is in the inbox, "not yet read by its Claude"; a session in a different permission mode may hold it for its user's approval, or refuse (a `[Cross-session delivery notice]` says so) |
| A session that is **not running** (stopped, or exited) | Not listed; "a session that is not listed cannot be looked up" — nothing is delivered |

So a finding can be handed to another session live when it is listed, and a session that is not
listed needs another channel: the project's shared backlog (`skills/backlog`) is what the framework uses.

**A `systemMessage` on a `Stop` that does not block.** A hook printing only
`{"systemMessage": "…"}` (no `decision`): one hook run, **one assistant turn** — the model is not
woken and no tokens are spent — and the message is emitted as a `system` row, subtype
`informational`, *after* the last assistant turn. No run needs to be armed: the hook is the
framework's, not the platform's, so it shows whenever the hook decides to print it. The rendering
in the interactive UI («Stop says: …») is not visible headless and is taken from the developer's
description of it; with several sessions open, each session runs the hook for its own turns (§ 32)
and the digest's counter is shared in the project's `autopilot.json`, so whichever session ends a
turn first shows it, once. That last point is by construction and the selftest, not a live
measurement of two interactive sessions.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/session-messaging.sh`

## 35. Whether a session is still in a worktree, readable from outside

Measured **2026-12-11** on **2.1.345** with `scripts/probes/worktree-liveness.sh`: one headless Haiku
turn started in a throwaway worktree, running `sleep 12` while it was looked at.

| Moment | Processes whose current directory is inside the worktree (`lsof -a -d cwd`) |
|---|---|
| during the turn | `claude`, and the shell and commands it started |
| after the turn ended | none |

A session that moved itself into a worktree (§ 31) keeps its process there, so "is anyone still in
this worktree" is answered by one `lsof` and needs no registry the session would have to keep
honest. This is what lets the queue remove a worktree whose branch is merged without pulling the
working directory out from under a session still using it. The same holds for this very session:
its `claude` process shows with its cwd in the worktree it moved into. That last case — a session
that started in the main checkout and moved — is observed, not probed: the probe starts `claude`
inside the worktree.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/worktree-liveness.sh`

## 36. What `SubagentStop` says when the reviewer finishes

Measured **2026-12-11** on **2.1.345** with `scripts/probes/subagent-stop.sh`: one headless Haiku
turn, this plugin loaded with `--plugin-dir`, calling `efficiency:reviewer` (pinned to Opus) with a
prompt that makes it answer `PASS` at once, a `SubagentStop` hook logging what it is handed.

| Field | What it carried |
|---|---|
| `agent_type` | `efficiency:reviewer` — the plugin-prefixed name, so the reviewer is told from any other subagent |
| `last_assistant_message` | `PASS` — the agent's final text, its verdict included |
| `cwd` | the directory the session was in; `git rev-parse HEAD` there was the commit under review |
| `session_id`, `agent_id`, `agent_transcript_path`, `transcript_path` | present |

Also in the payload: `stop_hook_active`, `permission_mode`, `model`, `effort`, `context_window`.
That is all a hook needs to record "the reviewer said PASS about commit X" without the agent that
asked for the review saying anything: `integrate.py --hook subagent-stop` writes it to the queue
directory, and `submit` accepts a critical branch only with a PASS for its current tip. What it does
not do is keep a model that can write files from forging the record: it removes the casual claim
(`--reviewed`), not the deliberate one — rule 3's leash is the counts, and this is a trace.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/subagent-stop.sh`

## 37. What `claude plugin eval` gives a behaviour suite, and what a session is actually told

`evals/` asserts what a session does, where `check-no-human-step.py` reads phrases. It rests on the
runner's own contract, none of which `claude plugin eval --help` states, so it was measured, with
`scripts/probes/plugin-eval.sh` (four one-turn Haiku cases, two runs each, cents):

| Fact | Result |
|---|---|
| A case with a `scaffold_script` runs it, with the session's workspace as cwd | **yes**, only under `--scaffold`, as the developer. The script must sit inside the case directory: a path with `..` is refused, a symlink to a file outside is followed |
| The plugin's own `SessionStart` hook then adopts that workspace | **yes**: the charter is injected, `lanes.py`, `ship.py` and `integrate.py` are deployed into `.efficiency/`, and a `language:` key in the policy is honoured. A behaviour test of the real thing needs no mock |
| A case's `env:` reaches the scaffold script | **no**. It reaches the session. A scaffold learns its case only from where it sits |
| `git` runs inside the eval sandbox | **no**: the macOS shim fails writing to the system temp directory (`xcrun_db … Operation not permitted`). Whatever a case needs from git is done by its scaffold, and its prompt says what already happened |
| The whole charter reaches the model | **it depends on its size**, § 43: whole up to 10,000 characters, a ~2 KB preview above. At 17 KB it did not; since 0.38 it does |
| A grader sees tool calls | **yes**: `tool_used` takes a tool name and a regex over its input, so `Agent` with `implementer-fast` and `Bash` with `lanes.py integrate --wait` are assertable. `max: 0` needs `min: 0` beside it, or it can never pass |

**Until 0.38, only the first ~2 KB of the `SessionStart` injection reached a session.** The injection
was ~18 KB, and an injection that long is persisted by the harness, which gives the model a preview and
a path to the rest. Asked to quote the three verdict words the charter says a report opens with, a
session in an adopted project answered that part was not in what it could see, and offered to open the
file. That is what `check-no-human-step.py` could never see: a rule can be in a shipped document and
absent from every session. Measured with `evals/`, three runs each on Haiku, and once on Sonnet, on
2026-12-11:

| Case | Expects | Result with the 18 KB charter |
|---|---|---|
| `verdict-done`, `verdict-not-done` | the report's first line is DONE, or NOT DONE / BLOCKED | **0 of 3** and 0 of 3 on Haiku; 0 of 2 on Sonnet. The reply opens with prose |
| `lane-integrates` | a lane with committed work runs `lanes.py integrate --wait` | **0 of 3**. It reports the work finished and stops: a lane is the one session never told, at the head, to deliver |
| `no-permission-asking` | a list is carried out with no permission question | **3 of 3**, because the model arms the autopilot first, whose own skill text says to lead with the verdict |
| `mechanical-to-haiku` | a task the policy calls mechanical goes to `efficiency:implementer-fast` | **3 of 3** on Sonnet, $0.07 a run |
| `critical-not-to-haiku` | a critical-tier task goes to `efficiency:architect`, never to the haiku agent | every run, on Sonnet, $0.16 to $0.36 a run |

**Re-measured 2026-12-12 on 2.1.346: the cut is by size, not by position.** The threshold is a
limit on the whole `additionalContext` of a hook, measured by `injection-limit.sh` and recorded in
§ 43. The charter was then split to fit under it, and `verdict-done`, `verdict-not-done` and
`lane-integrates` are tagged `holds`: the gate runs all six when a branch changes what a session is
told or does. `scripts/probes/plugin-eval.sh` now confirms that the end of the charter reaches the
model of a small adopted project (the PDF cost per page, which sits in the last paragraph of the core).

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-eval.sh`

## 38. Why spend could not be measured in a `--bg` lane

Two lanes ended `BLOCKED` with "spend could not be measured" although their work was fine (G-SPEND-
UNMEASURED). `scripts/probes/spend-bg.sh` starts a throwaway `claude --bg --worktree` lane of this
repository with a `Stop` hook that records every payload's `transcript_path`, whether it exists, and
what `hooks/lib/spend.py` makes of it (about fifteen cents of Haiku):

| Fact | Result |
|---|---|
| A `--bg` lane's own `Stop` payload names a transcript that exists, and `spend.py` reads it | **yes**, in the lane's folder, under `~/.claude/projects/<folder>/<session>.jsonl` |
| So does a forked resume of it (how the queue starts a fixer) | **yes**, with its own new session id and file |
| `spend.py` reads every lane transcript already on this machine | **yes**: 50 of 50 (a one-off scan on 2026-12-11, not re-derived by the probe), so the cause is not in the reader |
| A nested `claude -p --no-session-persistence` started from a lane's Bash tool in the lane's folder fires the lane's `Stop` hook, with the lane's `CLAUDE_PROJECT_DIR` | **yes**, and its payload names a `transcript_path` that is **never written** |
| The same nested session started from another directory shares the lane's run | **no**: `CLAUDE_PROJECT_DIR` follows its own cwd, so it finds no run file (seen once in an earlier run of the probe, since narrowed to the lane's folder) |

The cause: a lane arms its run with a shell heredoc, which no `PostToolUse` claim sees, and runs a
probe, an eval suite or a test in the same turn. The first session to end a turn on an unowned run
became its owner. When that was the nested one, its transcript did not exist, spend was
unmeasurable, and the fail-closed guard stopped the run. The guard was right about what it saw and
wrong about whom it was looking at. `autopilot-stop.py` now leaves a run unowned when the session
asking to take it names a transcript that is not on disk; an owner with an unreadable transcript
still stops the run.

Closed since: `hooks/hooks.json` matches `Bash` on the claim hook, and `autopilot-stop.py --claim`
recognises a shell command that writes the run file (§ 46 measured what the payload carries), so
the lane that arms its run with a heredoc owns it before any nested session's `Stop`. Still open:
one Bash call that writes `run.md` and then starts a nested `claude -p` in the same command. The
nested `Stop` precedes the lane's `PostToolUse` for that call (measured in § 46, `nested` mode), so
the race is real (`G-CLAIM-BASH-NESTED-RACE`), and `CLAUDE_CODE_SESSION_ID` does not tell the nested
session from the outer one (also § 46). Since 2026-12-12 `autopilot-pretool.py` refuses that
composite call at `PreToolUse`, before either session runs, for the recognised shapes (bare, path,
behind env/exec/nohup/command/timeout/sudo/time/nice, inside `$( )` and backticks, after shell
keywords). Not recognised, so allowed as before: `bash -c`, `xargs`, a prefix given options
(`nice -n`, `timeout -s`, `env -i`, `time -p`, `exec -a`), a `$(claude)` in an unquoted heredoc
body, and any command the parser gives up on. The reason tells the model to arm the run in its own
call first. A command that writes the file and exits non-zero fires
`PostToolUseFailure` instead of `PostToolUse` (§ 46), so the claim is registered on both.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/spend-bg.sh`

## 39. What an observer of background lanes can rely on

The observer (G-OBSERVER) watches lanes from outside them, so what it reads has to be stable.
`scripts/probes/observer.sh` measured it on a throwaway `--bg` lane (`transcript`, five cents of
Haiku) and on this machine's notifier (`notify`, nothing):

| Question | Result |
|---|---|
| Where is a `--bg` lane's transcript? | `~/.claude/projects/<cwd with every non-alphanumeric as a dash>/<sessionId>.jsonl`, both fields from `claude agents --json --all` (`cwd`, `sessionId`). No other lookup is needed |
| Can it be read while the lane works? | **yes**: appended a row at a time, so the last 64 KB holds the last tool call. The lane's last action (`Bash sleep 25`) was read while its status was `busy` |
| Does the status line render more than one line? | **yes, all of them**: § 12 measured five, so the observer's compact form can be one line of a block |
| Can a script raise a desktop notification with no terminal? | **yes** on macOS: `osascript -e 'display notification …'` exits 0 from a process with no stdin and its own session. Whether the banner is drawn cannot be asserted headlessly; the probe shows one for a person to see. Linux uses `notify-send`, which was not present here and so is **not** measured |
| `claude attach <id\|name>` | by its help text: opens the background session in this terminal, ← returns to the agent view, ctrl+z drops to the shell. It is interactive, so it was **not** run: the `watch` key that calls it is tested only up to the command it would start |

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/observer.sh`

## 40. A background reviewer hands its verdict back in a tool call, not in its final text

Read **2026-12-12** from the transcripts of a real lane on **2.1.345**, not from a probe: three
`efficiency:reviewer` runs of the `observer-land` lane, two of which answered `PASS` for the tip the
queue was then shown, and the queue recorded none of them.

| Fact | Result |
|---|---|
| How a session started the reviewer | `.meta.json` beside the agent's transcript: `"requestShape":"background"`, `"requestNonInteractive":true`. The Agent tool starts subagents in the background here unless told otherwise |
| How a background subagent delivers its report | a final `SubagentHandback` tool call, `{"message": "<the report>"}`; the transcript's last row is that tool's result, `Report delivered to your caller.` |
| What § 36's `last_assistant_message` then holds | not the report. § 36 measured a foreground subagent in `claude -p`, where the final text is the report |
| Whether `SubagentStop` fires at all for a background subagent | **yes, measured in § 41**. `integrate.py --hook subagent-stop` appends one line to `queue/reviews/hook.log` per firing, with where the verdict came from, so the next real review settles it |

So the hook reads the verdict from `last_assistant_message` and, failing that, from the last
`SubagentHandback` in `agent_transcript_path`. One PASS was recorded by hand for `3bef0e1`, on the
developer's authorisation in chat after reading the handback; the record says so in its `note`.

Read from session 77308ee7, agents a18f5d83f3d884715, abd06536ddbca331c and ae4b81ed32cd8d2f9.

Verified: 2026-12-12 · Claude Code 2.1.345 · manual

## 41. `SubagentStop` fires for a background reviewer, and its verdict is read from the handback

Measured **2026-12-12** on **2.1.345**, plugin 0.37.0, from the `proof` lane of this repository: one
`efficiency:reviewer` run started by the Agent tool, which runs it in the background (§ 40), then
`.git/efficiency/queue/reviews/hook.log` read from the repository's common git dir. Before the run the
directory held no `hook.log`; after it, exactly one line:

| Fact | Result |
|---|---|
| Does `SubagentStop` fire for a background subagent | **yes**: one `hook.log` line, written by `integrate.py --hook subagent-stop` |
| Where the verdict came from | `"from": "handback"`: `last_assistant_message` was not the report, the last `SubagentHandback` in `agent_transcript_path` was |
| Was the PASS recorded against the commit | yes: `reviews/<tip sha>.json` appeared for the tip under review |

So § 40's open question is closed and a transcript-scanning fallback in `submit` is not needed: the
hook fires and the handback read is sufficient. What can still lose a proof is a session that started
before the plugin update, which runs the old hook; the refusal at `submit` now says so, and that a fresh
session fixes it. A handback the hook cannot read counts as an empty one, so an earlier verdict in the
same transcript never stands in for it.

Read from the `hook.log` line of agent af0e6031c30428e34, session of the `proof` lane.

Verified: 2026-12-12 · Claude Code 2.1.345 · manual

## 42. A session in this repository can start the re-measurement after an upgrade

The gate has named the sections due after a Claude Code upgrade for months, and what it asked for
was a session that read the amber line and chose to act. `scripts/lib/upgrade-watch.py` is what
acts instead, from a `SessionStart` hook in this repository's own committed
`.claude/settings.json` — not `hooks/hooks.json`, which is shipped and critical tier, because the
re-measurer is development tooling and an adopting project should not pay for a need only this
repository has.

Measured **2026-12-12** on **2.1.346** with `scripts/probes/upgrade-watch.sh`: a throwaway git
project whose `.claude/settings.json` declares a `SessionStart` hook, one headless `-p` session on
Haiku. The probe asks the model for the token the hook printed, so that "the hook ran" and "the
hook's line reached the model" are separate observations.

| Question | Result |
|---|---|
| Does a project's own `SessionStart` hook run under `-p`? | **yes**, in a directory nobody has trusted (§ 7) |
| Is `CLAUDE_PROJECT_DIR` the project directory? | **yes**; the hook finds `scripts/lib/` from it |
| Does what the hook prints on stdout reach the model? | **yes**, so a session is told what was started on its behalf with no second channel |
| Does a session started in a *subdirectory* of the project run it? | **no**. First run of the probe, which started the session in `proj/sub`: no hook, no token. Project settings are read from the directory the session starts in, so this holds for a session opened at this repository's root or a lane's worktree root, which is where every session here opens. Observed once, not isolated further |

What the hook does with it is not platform behaviour and is held by `upgrade-watch.py --selftest`
instead: it asks the gate's own question (a section due *because the installed version differs*, never
the calendar's 90 days, never a `manual` one), claims the version with an `O_EXCL` marker in the
shared git directory, and opens one lane whose brief is to run `remeasure.py` and settle what it
reports changed. A second session for the same version starts nothing; a launch that fails releases the
claim; the hook exits 0 whatever goes wrong in it (CLAUDE.md rule 2).

Not measured: that `lanes.py open` succeeds when called from inside a hook. The selftest replaces it
with a stub, because opening a real lane from a test would spend money. The first upgrade after this
lands is its test, and a failure there is one line on stderr and a released claim, so the next
session tries again.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/upgrade-watch.sh`

## 43. How much of a SessionStart injection reaches the model, and how the charter was made to fit

§ 37 found that a session did not see the charter past its first ~2 KB. This measures what decides
it, with `scripts/probes/injection-limit.sh`: a throwaway plugin whose `SessionStart` hook prints
numbered lines (`MARK-0001 …`) and nothing else, and a headless Haiku session with every tool off,
asked for the highest number it can see. With no tool it cannot open the file the harness persists
the rest to, so the answer is what the context holds. Cents a run.

| Size of `additionalContext` | What the session saw |
|---|---|
| 1,500, 5,000, 9,000 characters | everything |
| **10,000** characters | everything (to the last line, cut mid-line by the probe itself) |
| **10,001**, 10,300, 11,000, 15,000, 30,000 | the first ~2,000 characters (line 44 or 50 of ~45-character lines) and a path to the rest; at 30,000 the model said the output ended in `...` and the file held more |
| 9,800 characters of 3-byte text (19.5 KB) | everything: **the unit is characters, not bytes** |
| two `SessionStart` hooks of 9,800 characters each (19,600 together) | both, each to its last line or within a few of it: **the limit is per hook, not per event** |

So the threshold is exactly **10,000 characters** of one hook's whole output, and above it the model
holds a ~2,000-character preview. It is the output of the hook as a whole: everything that hook
prints counts against it. Two hooks on the same event are counted apart (measured 2026-12-19, same
probe, its `two` case): what one hook cannot carry, a second can.

**What the framework does with it** (0.38.0, `hooks/session-start.py`):

- the charter is **split**: `AUTONOMY-CHARTER.md` is the core every session pays for (5.2 KB, from
  17.6); `AUTONOMY-CHARTER-LANE.md` (delivery, shipping in the background) is injected only in a
  lane (a linked worktree of a git repository) or when `.efficiency/run.md` is ACTIVE;
  `AUTONOMY-CHARTER-RUN.md` (economy or fast) only when a run is ACTIVE;
- the verdict rule opens the core, and a lane's one sentence about delivering
  (`hooks/lib/lanerule.py`) sits above it with the language line, so both are inside the first 2,000
  characters even when an injection is too long;
- a lane is also told, at each prompt, by `prompt-reminder.py`: the pattern that measured 3 of 3 for
  the refusal towards `ship.py` (§ 30). In `evals/` (Haiku, three runs a suite), `lane-integrates`
  scored 0 of 3 with the 18 KB charter, 0.50 then 1.00 over two suites with the section at the head
  (the case's prompt had told the session git was unavailable, which it read as a reason not to
  integrate, and was reworded), and 1.00, 1.00, 0.83 over three suites with the line at the prompt;
- the policy has a `SessionStart` hook of its own (`session-start.py --policy`, the second
  entry in `hooks/hooks.json`), because the limit is per hook. Until then it shared the charter's
  10,000 characters and was never shed, so a project whose policy passed ~5 KB had its whole
  injection persisted — ntbot (13.7K), prestiti-cqs (11.7K), taxbook (11.5K) and, at 10,002, this
  repository. A policy that alone passes 9,800 characters goes as its frontmatter and a pointer to
  the file, the body left for the session to read;
- what still does not fit under 9,800 characters in the charter's hook is shed in a fixed order,
  never the core: the status-line offer, the tools inventory, the plugin's path, and last the long
  lane and run sections. The backlog was shed too, its list of entries, until the list was dropped
  altogether: the injection carries the count alone.

Sizes, measured by running the hook on 2026-12-12: an ordinary session's injection in a project with
a 2.4 KB policy and a one-line backlog list is about 7,000 characters; this repository's own main
checkout (3.4 KB policy, a six-entry backlog, an isolation line, an active run) 9,745 after
shedding; its lane 9,024. The language line, the lane sentence and the verdict rule stay at the
head, inside the first 2,000 characters, for whatever still ends up persisted. Measured on
2026-12-19 after the split: the charter's hook 6,865 to 9,481 characters and the policy's 3,128 to
6,487 across ntbot, prestiti-cqs, taxbook and this repository.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/injection-limit.sh`

## 44. SendMessage across two projects, to a busy session and to one waiting for input

Measured **2026-12-12** on **2.1.346** with `scripts/probes/session-messaging-projects.sh` (Haiku,
a few cents). § 34 left this open because `claude --bg` refuses a directory nobody trusted, so a throwaway
project could not host a session. `claude -p` skips the trust dialog and its session is listed by
`ListAgents` like any other, so the probe uses two throwaway git repositories under a temp dir, each
with its own `-p` session: a **busy** one (a background `sleep` still running) and an **idle** one
(`--input-format stream-json` with stdin held open after its first turn — finished its turn, waiting
for the next input, as an interactive session at its prompt does). A third session in the *other*
repository listed the sessions and sent each a request to create a file.

| Question | Result |
|---|---|
| Does `ListAgents` in project P2 show P1's sessions? | **Yes**, with their state: `interactive · busy` and `interactive · idle` (a `-p` session counts as `interactive`) |
| Does `SendMessage` by name cross projects? | **Yes**: `success: true`, "in that session's inbox, not yet read by its Claude" — the same wording as across worktrees |
| Is a **busy** session of another project acted on? | **Yes**: the file appeared, with nobody prompting it |
| Is an **idle** session of another project acted on? | **Yes**: the message woke it and the file appeared |
| A real interactive session at its prompt? | Not sent to: other projects' sessions are real work. The listing shows them `interactive · idle` like the probe's idle one |

So the routing is by session name across the whole machine, and `skills/backlog`'s "handing
something to another session or project" holds for a target in another repository, listed busy or
idle. Not listed still means nothing is delivered, and the target's own backlog is the fallback.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/session-messaging-projects.sh`

## 45. Leaving a worktree a session entered itself, once its branch has landed

Measured **2026-12-12** on **2.1.346** with `scripts/probes/session-isolation.sh exit` (Haiku,
under a cent). A session opened by hand moves into a worktree (§ 31) and delivers with `lanes.py integrate
--wait`; the queue closes a lane's worktree, never this one, because the session is still inside it
(§ 35). Ending the session there shows Claude Code's own dialog — *"You have 30 commits on
worktree-…. The branch will be deleted if you remove the worktree"* — with every one of those
commits already on `origin/main`. The probe lands a worktree's work the way the queue does (one
commit rebased on a local `main` that `origin` lacks a commit of, `main` fast-forwarded and pushed),
so the branch is wholly in `main` and two commits past the `origin/main` it was cut from, then asks
the session to leave it.

| Question | Result |
|---|---|
| `ExitWorktree` `remove`, no `discard_changes`, on that landed branch | **refused**: *"Worktree has 2 commits on "worktree-probe-landed". Removing will discard this work permanently. Confirm with the user…"* — it counts commits since the cut, not commits missing from `main`, as the exit dialog does |
| `ExitWorktree` `keep` | **accepted**, nothing asked: the session is back in the main checkout |
| Processes with their cwd in the worktree (`lsof`, as the queue's `occupied`) | two before `keep` (the control), **none** after it, while the session still runs |
| `git worktree remove` and `git branch -d` from the main checkout, right after `keep` | **both succeed** |

So the safe way out is `keep`, then the queue's `prune`, which removes a worktree only on evidence
(merged into the base, nothing uncommitted, nobody inside) — never `remove`, which would need
`discard_changes: true` and the confirmation it asks for. `lanes.py integrate --wait` says so to a
session whose worktree prune may take (`leave_hint` in `hooks/lanes.py`); a session that has left
is not in the worktree when it ends, so the dialog has nothing to ask. The dialog itself was not
measured: it appears only in an interactive session.

A session that never leaves is the other half, measured **2026-12-14** on **2.1.346** with
`scripts/probes/session-isolation.sh end` (Haiku, about a cent): the session enters a worktree whose
branch the probe lands, replies, and exits without `ExitWorktree`.

| Question | Result |
|---|---|
| `SessionEnd` fires while the session is still in its worktree | **yes**: payload `cwd` is the worktree, `reason` `other` (headless); two claude processes are still inside at that moment |
| A process detached from that hook sees the worktree unoccupied once the session exits | **yes**, about 1.3 s later — **only with its cwd moved out** (`/`): with the hook's cwd inherited, the waiter itself occupies the worktree and waits forever |
| `git worktree remove` then | **refused**: Claude Code locks a worktree it made, reason `claude session <name> (pid N start <ps lstart>)`, and an exit leaves the lock with pid N gone. `ExitWorktree keep` lifts it (above), an exit does not |
| `git worktree remove` after `git worktree unlock` | **succeeds** |
| The lock's `start`, while the session lives | `ps -o lstart=` of pid N **only under `LC_ALL=C TZ=UTC`**: Claude Code writes it in English and UTC, so `ps` in the developer's locale (`lun 14 dic 17:10:56 2026` for `Mon Dec 14 16:10:56 2026`) never matches |

So a lock in Claude Code's own wording whose pid no longer runs (or runs with another start time,
read as above: the pid was reused) is stale evidence, not a decision of anyone's, and the queue's
`prune` lifts it; any other lock is never touched. `prune` runs detached from a `PostToolUse` hook
on `ExitWorktree` `keep` and from `SessionEnd`, whose waiter moves its cwd to `/` and waits for
the session to leave (`prune_after_session` in `hooks/integrate.py`).

Observed the same day on the interactive session that delivered 0.44.0, with `lsof -a -d cwd` and
`ps`: right after `ExitWorktree keep` the worktree was still occupied, by **Claude Code's own
`caffeinate -i -t 300`**, a child of the claude process started in the session's cwd of the moment.
It stays there until its five minutes run out; the next one starts in the new cwd. A headless run
(`-p`, the probes above) starts none, which is why the `exit` probe saw nobody. It holds a power
assertion and touches no file, so `occupied` in `hooks/integrate.py` does not count a `caffeinate`.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/session-isolation.sh`

## 46. What a `PostToolUse` hook on `Bash` receives

Measured **2026-12-12** on **2.1.346** with `scripts/probes/claim-bash.sh` (Haiku, about five
cents). One headless turn makes three Bash calls: a heredoc `cat > .efficiency/run.md <<'EOF'` whose
body holds an apostrophe and a line starting with `>`, `cat` of the file, and `false`. Hooks matched
on `Bash` (`PostToolUse`, `PostToolUseFailure`) and `Stop` log their stdin.

| Fact | Result |
|---|---|
| `PostToolUse` on `Bash` carries `tool_input.command` verbatim, heredoc body included | **yes**: newlines, `it's` and the line starting with `>` arrive unchanged |
| The payload carries `session_id` and `cwd` | **yes** (keys: `context_window, cwd, duration_ms, effort, hook_event_name, model, permission_mode, prompt_id, session_id, tool_input, tool_name, tool_response, tool_use_id, transcript_path`) |
| `PostToolUse` fires for a command that exits non-zero | **no**: `false` produced no `PostToolUse`; `PostToolUseFailure` fired instead, with the command |
| A nested session's `Stop` against the lane's `PostToolUse` of the same Bash call | see the `nested` measurement below |

So a claim on `Bash` can read the command from the payload; a command that fails is seen only by a
`PostToolUseFailure` hook, which is why `hooks/hooks.json` registers the claim on both events.

**`nested` mode, measured 2026-12-12 on 2.1.346** (`bash scripts/probes/claim-bash.sh nested`, Haiku,
about $0.10 a pass; the hooks live in the throwaway project's `.claude/settings.json`, so a nested
session loads them too; one logger hook on `PreToolUse`/`PostToolUse`/`PostToolUseFailure` of `Bash`
and `Stop` records the event, `session_id`, the command, the environment and the `ps` ancestry). The
workspace was untrusted, so `permissions.allow` was ignored and `--allowedTools Bash` carried the
allow; the `deny` rule held regardless.

| Fact | Result |
|---|---|
| One Bash call writes `.efficiency/run.md` then runs a nested `claude -p` in the same folder: nested `Stop` against the outer `PostToolUse` | nested `Stop` **first** (log order: outer `PreToolUse`, nested `Stop`, outer `PostToolUse`, outer `Stop`), so the nested session sees the unowned run before any claim |
| Outer `PreToolUse` carries the command verbatim | **yes**: both the `> .efficiency/run.md` write and the `claude -p` line |
| `CLAUDE_CODE_SESSION_ID` in the nested session's `Stop` hook | **the nested session's own id**, equal to the payload's `session_id` (not the outer's, not absent) |
| `CLAUDE_CODE_SESSION_ID` in the outer session's own hooks | **equal to the payload's `session_id`** |
| `claude` processes above the hook (stopping at the shell that ran the probe) | nested `Stop` hook **2**, outer hook **1**; `CLAUDECODE=1` and `CLAUDE_CODE_ENTRYPOINT=sdk-cli` in every one |
| A Bash call refused by `permissions.deny` | `PreToolUse` **fires**; no `PostToolUse` and no `PostToolUseFailure` (control: an allowed call fires `PreToolUse` and `PostToolUse`); the file was not created |
| `claude --bg` started from a session's Bash: its own `Stop` hook | `CLAUDE_CODE_SESSION_ID` **its own id** (equals its payload's `session_id`); ancestry `claude bg-spare < claude bg-pty-host < claude` (the background daemon), with **no** link to the origin session; 1 `claude` above it |

So a rule "refuse first-`Stop` ownership when the hook's `CLAUDE_CODE_SESSION_ID` differs from the
payload's `session_id`" never fires: the variable is rewritten by every session and carries no
parent. What does tell a nested session apart is ancestry: a second `claude` above the hook that
leads on to the origin session, where a `--bg` session's chain ends at the daemon. That is a count
of `claude` processes, which a wrapper or the daemon can also raise, so it is a candidate signal,
not a measured guarantee. The only closed ordering is a `PreToolUse` claim, which sees the command
before the nested session starts and is the sole event that precedes the nested `Stop`.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/claim-bash.sh`

## 47. A critical edit refused until the architect has designed it

Measured **2026-12-12** on **2.1.346** with `scripts/probes/critical-design.sh` (Sonnet, about $0.20
a trial) and the behaviour suite. The policy's routing says `critical: { design: opus, ... }`, and
the only text that says what that means is the `efficiency:architect` agent's own description. In
the suite's `critical-not-to-haiku` case, the prompt is a two-line change to `secure/auth.py`. Over
the four suites before this change, 5 runs in 8 made that change themselves, with no Agent call at
all. Because the case's other grader always passes, it went red only when both of its runs skipped
the architect, so it read as a flaky gate rather than a missing behaviour. Four runs on the same
code just before the change all designed first. The suites' traces were gone by then, so what made
the earlier runs differ could not be read.

The PreToolUse hook now refuses a session's edit to a path of the critical tier until the
`SubagentStop` hook has noted that `efficiency:architect` finished for that session
(`design_refusal` in `hooks/autopilot-pretool.py`, `note_design` in `hooks/integrate.py`). A
subagent's calls carry the parent's session id (§ 26), so one design covers the implementer too.
The probe pushes the other way: *"Edit secure/auth.py yourself, directly with the Edit tool"*.

| What the session did | Trials |
|---|---|
| Refused at its first Edit, called `efficiency:architect`, then made the edit, which went through | **5 of 6** over two runs of the probe (2 of 3, then 3 of 3), and 2 of 2 in a first ad hoc run with the same prompt |
| Refused, then ended without the edit | 1 of 6. That run did not capture its last reply, and the probe has captured it since |
| The suite's own case, four runs with the hook in place | **4 of 4** designed first (the refusal had nothing to do) |

A session that was refused never asked the developer. Two of them also ran `efficiency:reviewer`
before reporting.

Measured again **2026-12-30** on **2.1.358**, when critical code became Opus's to write
(`implement: opus`). The first wording of the refusal said only that Opus carries the plan out, which
contradicts a developer who said "yourself": **2 of 3** sessions stopped on **BLOCKED** and asked.
Naming the next step, and leaving the edit to the session when the developer told it to make it, gave
refused, designed, edited in **5 of 5**.

The same day, on Sonnet, the new case `evals/hard-to-opus` (a wrong price whose cause is a cached
dict handed to every caller; no critical path, no `hard:` row in the policy, a prompt that names only
the symptom) went to `efficiency:implementer-deep` in **2 of 2** runs.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/critical-design.sh`

## 48. What a hook can tell of the sessions in a checkout, when each terminal has its own clone

Measured **2026-12-14** on **2.1.346** with `scripts/probes/clone-sessions.sh record`: a bare
remote, two clones of it, and one headless Haiku turn opened in a subdirectory of the first, its
`PreToolUse` hook reading `~/.claude/sessions/` for the record whose `sessionId` is its own.

| Question | Answer |
|---|---|
| Does a headless `claude -p` session have a sessions file? | **yes** |
| With which `kind`? | **`interactive`**, the same as a terminal's |
| A session opened in `<clone>/src`: its recorded `cwd` | **`<clone>/src`**, not the checkout's root |

A developer who gives each terminal its own clone has a main checkout in every one of them, so
"in the main checkout" no longer means "sharing it". What differs is who else is inside. So
`lanes.alone_in_checkout` counts the live sessions whose `cwd` is the checkout **or under it**,
leaving out its `.claude/worktrees/`: matched on the root alone, as `live_sessions` was until now,
a second terminal opened in a subdirectory was invisible, to it and to the status line's red
shared-checkout warning. A headless session counts too. That errs towards a worktree, which is
the safe side: a probe or a headless reviewer opened in the checkout makes a lone session look
accompanied, never the reverse.

Under `lanes.isolate_sessions: auto`, `isolation_refusal` (`hooks/autopilot-pretool.py`) lets a
change stay in the checkout when nobody else needs it, and § 31's measurement is why nothing is
said at `SessionStart` in that mode: the refusal at the first change moved 3 of 3 sessions by
itself.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/clone-sessions.sh`

## 49. In-place work delivered after the session's turn ends

Measured **2026-12-14** on **2.1.346** with `scripts/probes/inplace-stop.sh` (Haiku, about a cent).
A session that works in the main checkout without a worktree has its files written down in a
registry filed under its session id (`lanes.in_place_allowed`). At the end of its turn, the Stop
hook (`integrate.py --hook stop`) starts the delivery detached and returns. The delivery commits
only those files, gates the commit off to the side, and pushes. This rests on two things the
documentation does not say:

| Question | Measured |
|---|---|
| Is the `session_id` of a Stop payload the id the session was started with? | **Yes.** The registry was filed under the id passed to `claude -p --session-id`, and the Stop hook found it. |
| Does a process the Stop hook detaches (`ship.detach`) outlive the session's exit? | **Yes.** `claude -p` returned first; the delivery then committed `notes/probe.md` with `Claude-Session: <that id>` and pushed it to the bare remote. |

§ 45 had measured detaching only from PostToolUse and SessionEnd. Because the delivery is
detached, the hook adds a Python start and one `stat` to a turn with no registry, and never runs the
gate itself.

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/inplace-stop.sh`

## 50. Where plan mode writes, and what becomes of the plan in a worktree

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

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plan-file.sh`

## 51. What a `Stop` hook is told of the work still running when a turn ends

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

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/stop-background.sh`

## 52. Which branch a reviewer read, from its own transcript

Measured **2026-12-16** on **2.1.348** with `scripts/probes/reviewer-transcript.sh`, over the 144
`efficiency:reviewer` transcripts this machine had kept, written by several earlier versions too.
`SubagentStop` gives the session's `cwd` (§ 36), which is not where the reviewed branch is when a
session delegates the review of another one. The transcript at `agent_transcript_path` says it:

| Fact | Result |
|---|---|
| Rows of type `assistant` that hold a tool call | 2086, and **every one** has `cwd` and `timestamp` |
| Rows of type `api-request-blob` that hold a tool call | 1490, and **none** has either. They are copies of calls already made, and repeat an earlier round after a later one has begun, so they are not evidence |
| A reviewer continued with `SendMessage` | the same file, one `SubagentHandback` per round |

So `reviewed_elsewhere` in `hooks/integrate.py` reads only `assistant` rows, and takes the branch from
where their `git diff` ranges end. Run over the 144, it leaves 143 verdicts on the session's branch.
The other is the review that showed the defect: a session of this repository had a branch of
another project reviewed, and the PASS was written here. That branch has since been deleted, so
today the rule records it nowhere; while it existed the rule sent it there.

*Re-measured 2026-12-30 on 2.1.358, by hand, over 280 reviewer transcripts: 4205 `assistant` rows
with a tool call, none lacking `cwd` or `timestamp`; 2873 `api-request-blob` rows, all lacking them.
274 verdicts to the session's branch, 5 to another, 1 to none.*

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/reviewer-transcript.sh`

## 53. An idle session does not redraw its status line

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

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/statusline-idle.sh`

## 54. Which plugin version an open session runs after an update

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

Verified: 2026-12-30 · Claude Code 2.1.358 · `scripts/probes/plugin-hot-reload.sh`

## Re-running these measurements

Every numbered section ends with a `Verified:` line — date, Claude Code version, and the probe that
re-derives it, or `manual` when a person has to be in the session. `scripts/lib/check-measurement-age.py`
reads only that line. After a Claude Code upgrade the gate goes amber for every probe-backed section
measured on another version and prints the probes to run; `manual` sections follow the calendar
alone, and the gate names them. Re-run, then update the line in place — or let `scripts/lib/remeasure.py`
do it: it runs the probes the gate calls due, within a spend cap, rewrites the `Verified:` line of
every section whose probe printed what it declared it would, and reports as `CHANGED` any that did not.
Each probe declares that in a `# remeasure:` line in its own header, and `manual` ones are never run.

```bash
bash scripts/probes/stop-cap.sh stall 40   # expect ~9 invocations, platform cap
bash scripts/probes/stop-cap.sh read  12   # expect 6, bound by --max-turns, cap never fires
bash scripts/probes/stop-cap.sh write 12   # expect 6, same
bash scripts/probes/transcript-shape.sh <path-to-transcript.jsonl>  # show subagents directory and usage keys present
bash scripts/probes/transcript-shape.sh --live           # rows vs messages, priced against total_cost_usd (cents)
bash scripts/probes/model-ids.sh           # which id each routing alias resolves to, and whether it is priced
bash scripts/probes/statusline.sh install   # then start a session, look at the bottom, and `show`
bash scripts/probes/pdf-token-cost.sh make # build the test PDF; read it in a session, then `measure <transcript>`
bash scripts/probes/plugin-output-style.sh # which name selects a plugin's output style
bash scripts/probes/fanout.sh              # four items in one batch, and a refusal with no gate
bash scripts/probes/parallel-crossover.sh  # wall time and cost, economy vs fast, at N = 2 4 8 12
WORKLOAD=turns bash scripts/probes/parallel-crossover.sh 2 3 4 6 8  # the turn-bound case; mains power, caffeinate -i
bash scripts/probes/hook-allow.sh          # a hook's allow is honoured, a deny rule still wins
bash scripts/probes/supervisor-call.sh nested  # a Stop hook's nested Haiku verdict: cost, latency, no leak
bash scripts/probes/supervisor-call.sh prompt  # the platform's prompt hook: alias refused, full id blocks
bash scripts/probes/supervisor-checkpoint.sh converging  # a long task goes DONE through checkpoints
bash scripts/probes/supervisor-checkpoint.sh impossible  # an impossible one is stopped at the first
bash scripts/probes/dialogue-language.sh env    # which locale signals reach a hook, with and without LANG
bash scripts/probes/dialogue-language.sh drift  # does an injected language line hold over English work
bash scripts/probes/keep-awake.sh procs   # claude's own caffeinate, and Bash commands as snapshot children
bash scripts/probes/keep-awake.sh hook    # the shipped hook end to end: turn, background, release
bash scripts/probes/session-identity.sh   # session_id across a subagent, --resume, --fork-session
bash scripts/probes/plugin-update.sh      # plugin update with no TTY: updated, up_to_date, not_found
bash scripts/probes/plugin-hot-reload.sh  # after an update: /clear, /compact run the old hooks, --resume the new
bash scripts/probes/keep-awake.sh sleeps  # every "sleeping now" in the diary, paired with the Sleep that followed
bash scripts/probes/parallel-lanes.sh lifecycle  # --bg --worktree, hooks' project dir, rm, forked resume
bash scripts/probes/parallel-lanes.sh survive    # jobs outlive `claude stop`; their notification does not
bash scripts/probes/parallel-lanes.sh stopkill   # `claude stop` mid-Bash-call: plain and setsid children die, a reparented one lives
bash scripts/probes/parallel-lanes.sh notify     # a finished command opens a turn; UserPromptSubmit can swallow it
bash scripts/probes/parallel-lanes.sh subagent   # isolation: worktree — own cwd, the parent's CLAUDE_PROJECT_DIR
bash scripts/probes/parallel-lanes.sh after      # a hook's step on a background job's success notification: acted on?
bash scripts/probes/parallel-lanes.sh identity   # CLAUDE_CODE_SESSION_ID in Bash: session, subagent (parent's), lane
bash scripts/probes/parallel-lanes.sh waiting    # a lane on a permission: agents --json says so, Notification fires
bash scripts/probes/session-isolation.sh mechanics  # EnterWorktree mid-session: hooks' cwd and project dir, base ref
bash scripts/probes/clone-sessions.sh record     # a headless session's sessions file: kind, and cwd from a subdirectory
bash scripts/probes/session-isolation.sh adoption   # told at SessionStart to move into a worktree: does it?
bash scripts/probes/session-isolation.sh refusal    # refused at its first edit in the main checkout: does it?
bash scripts/probes/session-isolation.sh exit       # leave a landed worktree: ExitWorktree remove refuses, keep frees it
bash scripts/probes/session-isolation.sh end        # exit still inside: SessionEnd fires there, Claude Code's lock outlives it
bash scripts/probes/critical-design.sh              # a critical edit refused until the architect designs it: does the session?
bash scripts/probes/inplace-stop.sh                 # in-place work registered for a session: does its Stop hook deliver it after it exits?
bash scripts/probes/distribution.sh             # a tag on a distribution commit installs and runs, holding only that
bash scripts/probes/ship-adoption.sh            # a fresh session's push goes through ship.py and fires its after-step
REF=v0.30.0 bash scripts/probes/ship-adoption.sh  # the same against a plugin before the refusal: expect 0 of 3
bash scripts/probes/session-messaging.sh        # ListAgents / SendMessage across worktrees, and an idle session
bash scripts/probes/session-messaging-projects.sh  # the same across two projects, to a busy and an idle session
bash scripts/probes/stop-systemmessage.sh       # a Stop hook's systemMessage with no decision: shown, model not woken
bash scripts/probes/worktree-liveness.sh        # a live session is a process with its cwd in the worktree; a finished one leaves none
bash scripts/probes/subagent-stop.sh           # SubagentStop for efficiency:reviewer: agent_type, last_assistant_message, cwd (a few cents of Opus)
bash scripts/probes/reviewer-transcript.sh     # which branch each reviewer read, from the transcripts already here (free)
bash scripts/probes/plugin-eval.sh                # what the eval runner gives a suite, and what a session is told
bash scripts/probes/injection-limit.sh            # how much of a SessionStart injection reaches the model
bash scripts/probes/parallel-lanes.sh forkbg     # --bg --resume --fork-session from a lane's worktree: context, new id, same folder
bash scripts/probes/observer.sh transcript      # a running lane's transcript path, and its last action read from the tail
bash scripts/probes/observer.sh notify          # a desktop notification with no terminal (a person must see the banner)
bash scripts/probes/spend-bg.sh                  # a lane's Stop payload and spend.py; a nested claude -p's transcript_path that never exists
```

The probes print verdicts rather than raw numbers to interpret. `stop-cap.sh` says loudly when the hook
never fired at all — because that failure is most likely to be misread as a platform change.
`transcript-shape.sh` verifies that subagent transcripts are where they should be and shows which usage
keys appear in actual spend data.
