#!/bin/bash
# remeasure: usd=0.03 expect='keeps the session_id: True[\s\S]*gives a new session_id: True'
# session-identity.sh — what identifies a session to a hook, and does it survive
# a resume? (§ 32)
#
#   bash scripts/probes/session-identity.sh
#
# Three headless Haiku turns in one throwaway project, each hook event logged
# with its session_id, transcript_path and agent fields:
#   1. a fresh session that calls Bash itself, then has a subagent call Bash
#   2. the same session, --resume
#   3. the same session, --resume --fork-session
# The question is whether the Stop hook can tell the session that armed a run
# from a second session in the same directory, and keep telling it after a
# resume. About two cents of Haiku. Writes nothing outside its temporary
# directory except the transcripts Claude Code keeps, which it removes.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
P="$ROOT/proj"
mkdir -p "$P"
cleanup() {
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$P" | tr '/._' '---')"
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

cat > "$ROOT/hook.py" <<'EOF'
import json, os, sys
p = json.load(sys.stdin)
row = {k: p.get(k) for k in ("hook_event_name", "session_id", "transcript_path", "agent_id",
                             "agent_type", "tool_name")}
row["phase"] = os.environ.get("ID_PHASE")
with open(os.environ["ID_LOG"], "a") as f:
    f.write(json.dumps(row) + "\n")
EOF

python3 - "$ROOT" > "$ROOT/settings.json" <<'EOF'
import json, sys
h = [{"hooks": [{"type": "command", "command": "python3 %s/hook.py" % sys.argv[1], "timeout": 10}]}]
print(json.dumps({"hooks": {e: h for e in ["SessionStart", "PreToolUse", "Stop", "SubagentStop"]}}))
EOF

SID=$(python3 -c 'import uuid; print(uuid.uuid4())')
turn() {  # $1 = phase, rest = extra claude flags; prompt on stdin
    ( cd "$P" && ID_PHASE="$1" ID_LOG="$ROOT/hook.log" claude -p "$(cat)" "${@:2}" \
        --setting-sources project,local --settings "$ROOT/settings.json" --model haiku --max-turns 8 \
        --allowedTools "Bash(echo:*)" Task Agent </dev/null > "$ROOT/$1.out" 2> "$ROOT/$1.err" )
}

turn fresh --session-id "$SID" <<'EOF'
Run `echo one` with Bash. Then use the Agent tool (subagent_type general-purpose, model haiku) with the prompt "Run `echo two` with Bash and reply with its output." Reply with both outputs.
EOF
turn resume --resume "$SID" <<'EOF'
Run `echo three` with Bash and reply with its output.
EOF
turn fork --resume "$SID" --fork-session <<'EOF'
Run `echo four` with Bash and reply with its output.
EOF

python3 - "$ROOT/hook.log" "$SID" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
sid = sys.argv[2]
for r in rows:
    print("  %-6s %-13s %-6s sid=%s agent=%s/%s transcript=…%s" % (
        r["phase"], r["hook_event_name"], r["tool_name"] or "", (r["session_id"] or "-")[:8],
        (r["agent_id"] or "-")[:8], r["agent_type"] or "-", (r["transcript_path"] or "-")[-48:]))
def sids(phase, ev=None, sub=None):
    return {r["session_id"] for r in rows if r["phase"] == phase
            and (ev is None or r["hook_event_name"] == ev)
            and (sub is None or bool(r["agent_id"]) == sub)}
print("VERDICT --session-id is the hooks' session_id:", sids("fresh", "Stop") == {sid})
sub = sids("fresh", "PreToolUse", sub=True)
print("VERDICT a subagent's PreToolUse carries the parent's session_id:",
      (sub == {sid}) if sub else "no subagent tool call seen")
print("VERDICT --resume keeps the session_id:", sids("resume", "Stop") == {sid}, sorted(sids("resume")))
fork = sids("fork", "Stop")
print("VERDICT --fork-session gives a new session_id:", bool(fork) and sid not in fork, sorted(fork))
PY
