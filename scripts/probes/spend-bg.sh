#!/bin/bash
# remeasure: usd=0.15 expect='VERDICT the Stop payload of a --bg lane names a transcript that exists: yes[\s\S]*does not exist: yes'
# spend-bg.sh — is spend readable from a --bg lane's Stop hook? (G-SPEND-UNMEASURED, § 38)
#
#   bash scripts/probes/spend-bg.sh
#
# A lane's run ended BLOCKED with "spend could not be measured" (the guard fails closed when
# measure_spend() gets no usable transcript). This starts a throwaway `claude --bg --worktree`
# lane with a Stop hook that records, for every Stop, the payload's transcript_path, whether it
# exists, and what hooks/lib/spend.py makes of it; the lane also runs a nested `claude -p`, the
# way a probe or an eval does, with and without --no-session-persistence's transcript, so that
# session's own Stop payload is recorded beside the lane's. Then a
# forked resume of the lane (how the queue starts a fixer) is recorded the same way.
# About fifteen cents of Haiku. Run it from a checkout Claude Code already trusts. Its worktree, branch,
# transcripts and log are deleted on exit.

set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
SPEND="$HERE/../../hooks/lib/spend.py"; COSTS="$HERE/../../hooks/lib/model-costs.json"
for c in claude git python3; do command -v $c >/dev/null 2>&1 || { echo "$c not on PATH" >&2; exit 2; }; done

# Background sessions refuse an untrusted directory, so the lane is a worktree of THIS repository
# (run it from a checkout Claude Code already trusts), under the main checkout, removed on exit.
REPO="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
D=$(mktemp -d); D=$(cd "$D" && pwd -P); LOG="$D/stop.log"
IDS=()
cleanup() {
    for i in "${IDS[@]:-}"; do [ -n "$i" ] && { claude stop "$i" >/dev/null 2>&1; claude rm "$i" >/dev/null 2>&1; }; done
    W="$REPO/.claude/worktrees/probe-spend"
    git -C "$REPO" worktree remove -f -f "$W" 2>/dev/null; git -C "$REPO" branch -D worktree-probe-spend >/dev/null 2>&1
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$W" | tr '/._' '---')" "$D"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

cat > "$D/stop.py" <<PY
import json, os, subprocess, sys, time
p = json.load(sys.stdin)
t = p.get("transcript_path")
r = subprocess.run([sys.executable, "$SPEND", t or "/nonexistent", "2000-01-01T00:00:00Z", "$COSTS"],
                   capture_output=True, text=True)
with open("$LOG", "a") as f:
    f.write(json.dumps({"sid": p.get("session_id"), "cwd": p.get("cwd"), "pdir": os.environ.get("CLAUDE_PROJECT_DIR"),
        "tp": t, "exists": bool(t) and os.path.exists(t), "spend_rc": r.returncode, "spend": r.stdout.strip(),
        "err": r.stderr.strip()[:200], "bg": os.environ.get("CLAUDE_CODE_ENTRYPOINT")}) + "\n")
PY
python3 - "$D" > "$D/settings.json" <<'PY'
import json, sys
d = sys.argv[1]
print(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 %s/stop.py" % d, "timeout": 10}]}]}}))
PY

rows() { python3 - "$LOG" "$1" <<'PY'
import json, sys
for l in open(sys.argv[1]) if __import__("os").path.exists(sys.argv[1]) else []:
    j = json.loads(l)
    if (j["sid"] or "").startswith(sys.argv[2]) or sys.argv[2] == "*":
        print("  sid=%s exists=%s spend_rc=%s spend=%s tp=%s pdir=%s cwd=%s" % (
            (j["sid"] or "")[:8], j["exists"], j["spend_rc"], j["spend"], (j["tp"] or "")[-60:], j["pdir"], j["cwd"]))
PY
}
idle() { for _ in $(seq 1 60); do claude agents --json --all | python3 -c "import json,sys;sys.exit(0 if any(a.get('id')=='$1' and a.get('status')=='idle' for a in json.load(sys.stdin)) else 1)" && return 0; sleep 2; done; return 1; }

ID=$(cd "$REPO" && claude --bg --worktree probe-spend --model haiku --setting-sources project,local --settings "$D/settings.json" \
    --permission-mode acceptEdits --allowedTools "Bash" -- "Reply: done." 2>&1 | sed -n 's/.*backgrounded · //p')
[ -n "$ID" ] || { echo "VERDICT could not start a background lane" >&2; exit 1; }
IDS+=("$ID")
idle "$ID" || echo "note: the lane did not go idle in time"
sleep 3
SID=$(claude agents --json --all | python3 -c "import json,sys;print(next((a.get('sessionId') for a in json.load(sys.stdin) if a.get('id')=='$ID'),''))")
echo "lane session ${SID:0:8}; every Stop recorded:"; rows "*"
LANE_OK=$(python3 - "$LOG" "$SID" <<'PY'
import json, os, sys
rows = [json.loads(l) for l in open(sys.argv[1])] if os.path.exists(sys.argv[1]) else []
mine = [r for r in rows if r["sid"] == sys.argv[2]]
print("yes" if mine and all(r["exists"] and r["spend_rc"] == 0 for r in mine) else "no")
PY
)
echo "VERDICT the Stop payload of a --bg lane names a transcript that exists: $LANE_OK"

W="$REPO/.claude/worktrees/probe-spend"
claude stop "$ID" >/dev/null 2>&1
: > "$LOG"
FID=$(cd "$W" && claude --bg --resume "$SID" --fork-session --model haiku --setting-sources project,local --settings "$D/settings.json" \
    --permission-mode acceptEdits -- "Reply: forked." 2>&1 | sed -n 's/.*backgrounded · //p'); IDS+=("$FID")
idle "$FID" || echo "note: the fork did not go idle in time"
for _ in 1 2 3 4 5 6; do [ -s "$LOG" ] && break; sleep 1; done
echo "forked resume, every Stop recorded:"; rows "*"
FORK_OK=$(python3 - "$LOG" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
print("yes" if rows and all(r["exists"] and r["spend_rc"] == 0 for r in rows) else "no")
PY
)
echo "VERDICT the Stop payload of a forked resume names a transcript that exists: $FORK_OK"

# A probe's or an eval's nested headless session, started from a lane's Bash tool in the lane's folder:
: > "$LOG"
NID=$(cd "$W" && claude --bg --resume "$SID" --fork-session --model haiku --setting-sources project,local --settings "$D/settings.json" \
    --permission-mode acceptEdits --allowedTools "Bash" -- "Run this one shell command, then reply done: claude -p --no-session-persistence --model haiku --max-turns 1 --setting-sources project,local --settings $D/settings.json 'say ok'" 2>&1 \
    | sed -n 's/.*backgrounded · //p'); IDS+=("$NID")
idle "$NID" || echo "note: the nested run did not go idle in time"
sleep 3
echo "a lane that runs a nested headless session, every Stop recorded:"; rows "*"
python3 - "$LOG" "$W" <<'PY'
import json, os, sys
rows = [json.loads(l) for l in open(sys.argv[1])] if os.path.exists(sys.argv[1]) else []
blind = [r for r in rows if not r["exists"] and r["pdir"] == sys.argv[2]]
print("VERDICT a nested headless --no-session-persistence session in a lane's folder fires the lane's Stop hook "
      "with the lane's project dir and a transcript_path that does not exist: %s" % ("yes" if blind else "NO"))
PY
