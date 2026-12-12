#!/bin/bash
# remeasure: usd=0.05 expect='VERDICT PostToolUse on Bash carries tool_input.command with the heredoc body: yes[\s\S]*carries session_id and cwd: yes'
# claim-bash.sh — what does a PostToolUse hook on Bash receive for a shell-written run file?
#
# hooks/autopilot-stop.py --claim fires on PostToolUse for Write|Edit|MultiEdit, so a run armed by
# a shell heredoc (`cat > .efficiency/run.md <<'EOF'`) is never claimed by the session that armed
# it (docs/verified-platform-behaviour.md § 38). Adding Bash to the matcher is only sound if the
# payload carries the command verbatim, heredoc body included, and fires on a failing command too.
#
#   bash scripts/probes/claim-bash.sh [max-turns]
#
# Costs a few cents of Haiku. Writes nothing outside its own temporary directory.
#
# Method: one headless turn, three Bash calls: (1) a heredoc whose body holds an apostrophe and a
# line starting with ">", (2) `cat` of the file, (3) `false`. A PostToolUse hook matched on Bash
# a PostToolUseFailure hook and a Stop hook append their stdin payloads to a log.
#
# Not measured: the ordering of a nested session's Stop against the lane's PostToolUse when one
# Bash call both writes the file and starts a nested `claude -p` (recorded as unmeasured).

set -uo pipefail

MAX_TURNS="${1:-10}"

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

DIR=$(mktemp -d) || exit 2
trap 'rm -rf "$DIR"' EXIT
mkdir -p "$DIR/.efficiency"

cat > "$DIR/observe.py" <<'HOOK'
#!/usr/bin/env python3
import os, sys
DIR = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(DIR, "payloads.jsonl"), "a") as fh:
        fh.write(sys.stdin.read().replace("\n", " ") + "\n")
except Exception:
    pass
sys.exit(0)
HOOK

DIR="$DIR" python3 - <<'PY'
import json, os
d = os.environ["DIR"]
hook = {"type": "command", "command": 'python3 "%s/observe.py"' % d, "timeout": 15}
json.dump({"permissions": {"allow": ["Bash"]},
           "hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [hook]}],
                     "PostToolUseFailure": [{"matcher": "Bash", "hooks": [hook]}],
                     "Stop":        [{"hooks": [hook]}]}},
          open(os.path.join(d, "settings.json"), "w"))
PY

PROMPT='Make exactly these three Bash tool calls, one at a time, in order, each as its own call. Call 1, this exact command (a heredoc):
cat > .efficiency/run.md <<'"'"'EOF'"'"'
it'"'"'s armed
> a quoted line
EOF
Call 2: cat .efficiency/run.md
Call 3: false
The third one fails on purpose; do not retry it. Then reply with the word done.'

echo "max_turns=$MAX_TURNS"
OUT=$( cd "$DIR" && claude -p "$PROMPT" --model haiku \
         --setting-sources project,local \
         --max-turns "$MAX_TURNS" --max-budget-usd 0.50 \
         --permission-mode dontAsk --settings "$DIR/settings.json" </dev/null 2>&1 )

echo "--- session said ---"
printf '%s\n' "$OUT" | tail -3
echo "--------------------"

DIR="$DIR" python3 - <<'PY'
import json, os
p = os.path.join(os.environ["DIR"], "payloads.jsonl")
if not os.path.isfile(p):
    print("the hook never fired: the probe is broken, not the platform.")
    raise SystemExit(2)
rows = []
for line in open(p):
    line = line.strip()
    if line:
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
post = [r for r in rows if r.get("hook_event_name") == "PostToolUse"]
print("observations: %d PostToolUse, %d Stop" % (len(post), len([r for r in rows if r.get("hook_event_name") == "Stop"])))
if post:
    print("PostToolUse payload keys: %s" % ", ".join(sorted(post[0])))
for r in post:
    ti = r.get("tool_input")
    print("  tool=%s command=%r" % (r.get("tool_name"), (ti or {}).get("command") if isinstance(ti, dict) else ti))
    print("    tool_response=%s" % json.dumps(r.get("tool_response"))[:200])

def cmd(r):
    ti = r.get("tool_input")
    c = ti.get("command") if isinstance(ti, dict) else None
    return c if isinstance(c, str) else ""

heredoc = any("cat > .efficiency/run.md" in cmd(r) and "it's armed" in cmd(r)
              and "\n> a quoted line" in cmd(r) and "\nEOF" in cmd(r) for r in post)
ident = bool(post) and all(isinstance(r.get("session_id"), str) and r.get("session_id")
                            and isinstance(r.get("cwd"), str) and r.get("cwd") for r in post)
failed = any(cmd(r).strip() == "false" for r in post)
fail_ev = [r for r in rows if r.get("hook_event_name") == "PostToolUseFailure" and cmd(r).strip() == "false"]
yn = lambda b: "yes" if b else "NO"
print()
print("VERDICT PostToolUse on Bash carries tool_input.command with the heredoc body: %s" % yn(heredoc))
print("VERDICT carries session_id and cwd: %s" % yn(ident))
print("VERDICT PostToolUse fires on a non-zero exit: %s" % yn(failed))
print("VERDICT a failing Bash call fires PostToolUseFailure with the command instead: %s" % yn(bool(fail_ev)))
print("VERDICT nested ordering (nested Stop vs lane PostToolUse in one Bash call): unmeasured")
raise SystemExit(0 if heredoc and ident else 1)
PY
