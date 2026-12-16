Added: **2026-12-16** · Claude Code **2.1.348** — § NEW-reviewer-transcript, which branch a reviewer read, from its own transcript.

## NEW-reviewer-transcript. Which branch a reviewer read, from its own transcript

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

Verified: 2026-12-16 · Claude Code 2.1.348 · `scripts/probes/reviewer-transcript.sh`
