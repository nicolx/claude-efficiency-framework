#!/bin/bash
# remeasure: manual — it reads the reviewer transcripts this machine already has; nothing to pay for
#
# reviewer-transcript.sh — what a reviewer's transcript says about the branch it read.
#
# `hook_subagent_stop` (hooks/integrate.py) records a verdict where the reviewed branch lives,
# taken from the reviewer's own git commands. That rests on the shape of the transcript: which
# rows are tool calls and which are copies of them, and that each call carries its directory
# and its time. This reads every efficiency:reviewer transcript under ~/.claude/projects.
#
#   bash scripts/probes/reviewer-transcript.sh
#
# Never prints conversation content.

set -uo pipefail
HERE=$(cd "$(dirname "$0")/../.." && pwd)
python3 - "$HERE" <<'PY'
import collections, glob, json, os, sys
sys.path.insert(0, os.path.join(sys.argv[1], "hooks"))
import integrate
rows, bare, went, n = collections.Counter(), collections.Counter(), collections.Counter(), 0
for meta in glob.glob(os.path.expanduser("~/.claude/projects/*/*/subagents/agent-*.meta.json")):
    try:
        if "efficiency:reviewer" not in open(meta, errors="replace").read():
            continue
        path = meta[:-len(".meta.json")] + ".jsonl"
        lines = open(path, errors="replace").read().splitlines()
    except OSError:
        continue
    n, cwd, branch = n + 1, "", ""
    for line in lines:
        try:
            row = json.loads(line)
            cwd, branch = cwd or row.get("cwd") or "", branch or row.get("gitBranch") or ""
            if any(c.get("type") == "tool_use" for c in row["message"]["content"]):
                rows[row.get("type")] += 1
                bare[row.get("type")] += not (row.get("cwd") and row.get("timestamp"))
        except (ValueError, LookupError, TypeError, AttributeError):
            continue
    try:
        e = integrate.reviewed_elsewhere(path, cwd, branch)
    except Exception as exc:
        e = {"why": "ERROR " + repr(exc)}
    went["the session's branch" if not e else "another branch" if e.get("branch") else "nowhere"] += 1
    if e:
        print("  %s: %s" % (os.path.basename(path), e.get("branch") or e.get("why")))
print("%d reviewer transcripts" % n)
for t in rows:
    print("rows of type %-18s with a tool call: %5d, lacking cwd or timestamp: %d" % (t, rows[t], bare[t]))
for k, v in went.items():
    print("verdict to %s: %d" % (k, v))
PY
