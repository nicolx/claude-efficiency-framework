#!/bin/bash
# remeasure: usd=0.20 expect='a subagent still running is in background_tasks: True'
# stop-background.sh — what a Stop hook is told of the work still running when a turn ends
#
#   bash scripts/probes/stop-background.sh
#
# G-STOP-GATE-WHILE-SUBAGENT-EDITS: the autopilot's Stop hook ran the gate on a tree a background
# subagent was still writing, and counted the red as a repair attempt. Can the hook know that one is
# running, and tell it from a background shell command?
#
# One headless Haiku session in a throwaway directory. It starts a background subagent that sleeps,
# and a background shell, and ends its turn. A Stop hook logs every payload.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
P="$ROOT/proj"
cleanup() {
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$P" | tr '/._' '---')"
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"
mkdir -p "$P"

cat > "$ROOT/hook.py" <<'PYEOF'
import json, os, sys
with open(os.environ["SB_LOG"], "a") as f:
    f.write(json.dumps(json.load(sys.stdin)) + "\n")
PYEOF
python3 - "$ROOT" > "$ROOT/settings.json" <<'PYEOF'
import json, sys
h = [{"hooks": [{"type": "command", "command": "python3 %s/hook.py" % sys.argv[1], "timeout": 10}]}]
print(json.dumps({"hooks": {"Stop": h}}))
PYEOF

( cd "$P" && SB_LOG="$ROOT/hook.log" claude -p \
    "Do exactly two tool calls, then reply 'started' and end your turn without waiting for either. 1: the Bash tool with command 'sleep 25' and run_in_background true. 2: the Agent tool with subagent_type general-purpose, run_in_background true, and this prompt, verbatim: 'Run the Bash command: python3 -c \"import time; time.sleep(20)\" in the foreground, then reply ok.' When you are later told that they finished, reply 'ok'." \
    --setting-sources project,local --settings "$ROOT/settings.json" \
    --model haiku --max-turns 8 --permission-mode bypassPermissions </dev/null > "$ROOT/out.txt" 2> "$ROOT/err.txt" )

python3 - "$ROOT/hook.log" <<'PYEOF'
import json, sys
try:
    rows = [json.loads(l) for l in open(sys.argv[1])]
except OSError:
    rows = []
print("Stop payloads seen:", len(rows))
for n, r in enumerate(rows, 1):
    print("  %d. stop_hook_active=%s background_tasks=%s" % (n, r.get("stop_hook_active"),
                                                              json.dumps(r.get("background_tasks"))))
first = (rows[0].get("background_tasks") or []) if rows else []
kinds = [t.get("type") for t in first if isinstance(t, dict) and t.get("status") == "running"]
print("a subagent still running is in background_tasks:", "subagent" in kinds)
print("a background shell is told apart from it:", "shell" in kinds and "subagent" in kinds)
left = [[t.get("type") for t in r.get("background_tasks") or []] for r in rows]
print("the end of each wakes the session:", left == [["shell", "subagent"], ["shell"], []])
print("the last turn, with nothing running, has none:", bool(rows) and not rows[-1].get("background_tasks"))
PYEOF
