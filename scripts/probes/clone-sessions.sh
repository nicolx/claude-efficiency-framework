#!/bin/bash
# remeasure: usd=0.05 args="record" serial expect='a headless session has its own sessions file: yes[\s\S]*its kind: interactive[\s\S]*a session opened in a subdirectory records the subdirectory as cwd: yes'
# clone-sessions.sh — what a hook can see of the sessions that share a checkout, when the
# developer gives each terminal its own clone (§ 48)
#
#   bash scripts/probes/clone-sessions.sh record   # one headless Haiku turn, opened in a
#                                                  # subdirectory of clone A while clone B sits
#                                                  # beside it: is the session in
#                                                  # ~/.claude/sessions, with which kind and cwd?
#
# `lanes.alone_in_checkout` counts the live interactive sessions whose cwd is inside a
# checkout. Two things decide whether that count is right: whether a session opened in a
# subdirectory records the subdirectory (then a match on the toplevel alone misses it),
# and whether a headless `claude -p` session appears there at all (then a probe or a lane
# could make a lone developer look accompanied). About a cent of Haiku.

set -uo pipefail

MODE="${1:-}"
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
case "$MODE" in record) ;; *) sed -n '3,8p' "$0" >&2; exit 2;; esac

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
cleanup() {
    for d in "$ROOT"/a "$ROOT"/a/src "$ROOT"/b; do
        rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"
    done
    rm -rf "$ROOT"
}
if [ -n "${KEEP:-}" ]; then echo "kept: $ROOT" >&2; else trap cleanup EXIT; fi
echo "claude: $(claude --version 2>/dev/null | head -1)   mode: $MODE"

git init -q --bare "$ROOT/origin.git"
git clone -q "$ROOT/origin.git" "$ROOT/seed" 2>/dev/null
mkdir -p "$ROOT/seed/src" && echo hi > "$ROOT/seed/src/a.txt"
git -C "$ROOT/seed" -c user.email=p@p -c user.name=p add -A
git -C "$ROOT/seed" -c user.email=p@p -c user.name=p commit -qm seed
git -C "$ROOT/seed" push -q origin HEAD:main 2>/dev/null
git clone -q -b main "$ROOT/origin.git" "$ROOT/a" 2>/dev/null
git clone -q -b main "$ROOT/origin.git" "$ROOT/b" 2>/dev/null

cat > "$ROOT/hook.py" <<'EOF'
import json, os, sys
p = json.load(sys.stdin)
sid = p.get("session_id") or ""
d = os.path.expanduser("~/.claude/sessions")
own = None
for n in os.listdir(d):
    if n.endswith(".json"):
        try:
            s = json.load(open(os.path.join(d, n)))
        except (OSError, ValueError):
            continue
        if s.get("sessionId") == sid:
            own = {k: s.get(k) for k in ("kind", "cwd", "status")}
with open(os.environ["CS_LOG"], "a") as f:
    f.write(json.dumps({"ev": p.get("hook_event_name"), "cwd": p.get("cwd"), "own": own}) + "\n")
EOF

cat > "$ROOT/settings.json" <<EOF
{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 $ROOT/hook.py"}]}]}}
EOF

LOG="$ROOT/log.jsonl"
(cd "$ROOT/a/src" && CS_LOG="$LOG" claude -p "Run the shell command: ls" --model haiku \
    --settings "$ROOT/settings.json" --setting-sources project,local \
    --allowedTools "Bash(ls)" --max-turns 3 >/dev/null 2>&1 < /dev/null)

python3 - "$LOG" "$ROOT/a/src" <<'EOF'
import json, os, sys
rows = [json.loads(l) for l in open(sys.argv[1])] if os.path.exists(sys.argv[1]) else []
pre = [r for r in rows if r["ev"] == "PreToolUse"]
if not pre:
    print("no PreToolUse fired: inconclusive"); sys.exit(1)
own = pre[0]["own"]
print("hook payload cwd:", pre[0]["cwd"])
print("own record:", json.dumps(own))
print("a headless session has its own sessions file:", "yes" if own else "no")
if own:
    print("its kind:", own.get("kind"))
    sub = os.path.realpath(own.get("cwd") or "") == os.path.realpath(sys.argv[2])
    print("a session opened in a subdirectory records the subdirectory as cwd:", "yes" if sub else "no")
else:
    print("a session opened in a subdirectory records the subdirectory as cwd: no (no record)")
EOF
