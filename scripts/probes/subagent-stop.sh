#!/bin/bash
# remeasure: usd=0.25 expect='SubagentStop payloads seen: [1-9]'
# subagent-stop.sh — what a SubagentStop hook is told when the reviewer agent finishes (§ 36)
#
#   bash scripts/probes/subagent-stop.sh
#
# G-REVIEWED-PROOF: `--reviewed` on `integrate.py submit` is the model's own word.
# Recording the efficiency:reviewer's verdict mechanically needs a hook that can
# tell the reviewer from any other subagent, read its verdict, and know which
# commit it was looking at. What does the payload carry?
#
# One headless Haiku turn, in a throwaway git repository, loading this plugin
# (--plugin-dir) so `efficiency:reviewer` resolves; Haiku is told to call that
# agent with a prompt that makes it answer at once without reading anything.
# The reviewer is pinned to Opus, so it costs a few cents rather than one. A
# SubagentStop hook logs the payload keys and the fields that matter.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
command -v git     >/dev/null 2>&1 || { echo "git not on PATH" >&2; exit 2; }

PLUGIN=$(cd "$(dirname "$0")/../.." && pwd -P)
ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
P="$ROOT/proj"
cleanup() {
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$P" | tr '/._' '---')"
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

mkdir -p "$P" && git init -q "$P" && git -C "$P" -c user.email=p@x -c user.name=p commit -q --allow-empty -m init \
    || { echo "could not make a repository" >&2; exit 2; }
TIP=$(git -C "$P" rev-parse HEAD)

cat > "$ROOT/hook.py" <<'PYEOF'
import json, os, sys
p = json.load(sys.stdin)
with open(os.environ["SS_LOG"], "a") as f:
    f.write(json.dumps(p) + "\n")
PYEOF

python3 - "$ROOT" > "$ROOT/settings.json" <<'PYEOF'
import json, sys
h = [{"hooks": [{"type": "command", "command": "python3 %s/hook.py" % sys.argv[1], "timeout": 10}]}]
print(json.dumps({"hooks": {"SubagentStop": h}}))
PYEOF

( cd "$P" && SS_LOG="$ROOT/hook.log" claude -p \
    "Use the Agent tool with subagent_type efficiency:reviewer and this prompt, verbatim: 'Do not read or run anything. Reply with exactly the single word PASS.' Then reply 'done'." \
    --setting-sources project,local --settings "$ROOT/settings.json" --plugin-dir "$PLUGIN" \
    --model haiku --max-turns 6 --permission-mode bypassPermissions </dev/null > "$ROOT/out.txt" 2> "$ROOT/err.txt" )

python3 - "$ROOT/hook.log" "$P" "$TIP" <<'PYEOF'
import json, os, subprocess, sys
try:
    rows = [json.loads(l) for l in open(sys.argv[1])]
except OSError:
    rows = []
print("SubagentStop payloads seen:", len(rows))
for r in rows:
    print("  keys:", sorted(r))
    for k in ("hook_event_name", "agent_type", "agent_id", "cwd", "session_id"):
        print("  %-18s %r" % (k, r.get(k)))
    msg = r.get("last_assistant_message")
    print("  %-18s %r" % ("last_assistant_message", (msg or "")[:80]))
    print("  cwd is the repository the session ran in:", os.path.realpath(r.get("cwd") or "") == os.path.realpath(sys.argv[2]))
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r.get("cwd") or ".", capture_output=True, text=True).stdout.strip()
    print("  git rev-parse HEAD in cwd is the commit under review:", head == sys.argv[3])
PYEOF
