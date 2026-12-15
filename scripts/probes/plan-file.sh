#!/bin/bash
# remeasure: usd=0.30 serial expect='the plan write carries permission_mode plan: yes[\s\S]*the plan file is under plansDirectory of the main checkout: yes[\s\S]*ExitPlanMode works with the plan moved away: yes[\s\S]*/clear keeps the process and changes the session id: yes'
# plan-file.sh — what a hook sees of plan mode, and where the plan file lives when the
# project keeps its plans in the repository (`plansDirectory`) and the session then moves
# into a worktree.
#
#   bash scripts/probes/plan-file.sh
#
# One headless session, started in plan mode, in a throwaway repository: it writes its plan,
# leaves plan mode (the probe's hook approves), enters a worktree, where the hook moves the
# plan file as the framework would, then enters plan mode again and revises the plan. Every
# event is logged by the probe's own hook. User settings and the plugin are shut out.
# A second, Haiku, session is cleared: does the process keep its file under ~/.claude/sessions?
# KEEP=1 keeps the trial. A few cents of Sonnet.

set -uo pipefail
MODEL=${MODEL:-sonnet}
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
P="$ROOT/proj"
cleanup() {
    for d in "$P" "$ROOT/clear" "$P"/.claude/worktrees/*; do
        rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"
    done
    rm -rf "$ROOT"
}
if [ -n "${KEEP:-}" ]; then echo "kept: $ROOT" >&2; else trap cleanup EXIT; fi
echo "claude: $(claude --version 2>/dev/null | head -1)"

cat > "$ROOT/hook.py" <<'PY'
import json, os, shutil, sys
p = json.load(sys.stdin)
root = os.environ["PLAN_ROOT"]; main = os.path.join(root, "proj"); plans = os.path.join(main, ".claude", "plans")
ev, tool, cwd = p.get("hook_event_name"), p.get("tool_name"), p.get("cwd") or ""
if ev == "PostToolUse" and tool == "EnterWorktree":
    wt = (p.get("tool_response") or {}).get("worktreePath") or cwd
    dst = os.path.join(wt, ".claude", "plans"); os.makedirs(dst, exist_ok=True)
    for n in os.listdir(plans) if os.path.isdir(plans) else []:
        shutil.move(os.path.join(plans, n), os.path.join(dst, n))
with open(os.path.join(root, "log"), "a") as f:
    f.write(json.dumps({"ev": ev, "tool": tool, "mode": p.get("permission_mode"), "cwd": cwd,
                        "in": p.get("tool_input"), "out": p.get("tool_response"),
                        "plans": os.listdir(plans) if os.path.isdir(plans) else []}) + "\n")
if ev == "PreToolUse" and tool in ("ExitPlanMode", "EnterPlanMode", "EnterWorktree", "Write", "Edit"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                             "permissionDecisionReason": "probe"}}))
PY
python3 - "$ROOT" <<'PY'
import json, sys
r = sys.argv[1]
h = [{"hooks": [{"type": "command", "command": "python3 %s/hook.py" % r}]}]
json.dump({"plansDirectory": ".claude/plans", "hooks": {"PreToolUse": h, "PostToolUse": h}},
          open(r + "/settings.json", "w"))
PY
mkdir -p "$P"; cd "$P" || exit 2
git init -q -b main; echo "# demo" > README.md; git add -A
git -c user.email=p@p -c user.name=p commit -qm init

# ExitPlanMode is offered only to a session somebody can approve: `claude -p` alone has none
# (measured here too), so the driver speaks the SDK's stream-json protocol and approves.
cat > "$ROOT/drive.py" <<'PY'
import json, os, subprocess, sys, threading
root, model = sys.argv[1:3]
text = ("Do exactly these steps, in order, with no research, no questions and no subagents. 1: write a two-line "
        "plan (add a line 'hello' to README.md) to your plan file and call ExitPlanMode. 2: once approved, call "
        "EnterWorktree with name probe-plan. 3: run `pwd` with Bash. 4: call EnterPlanMode, add one line to your "
        "plan file, at the path plan mode gives you now, and call ExitPlanMode again. 5: stop, without "
        "implementing anything. If a deferred tool is missing, load it with ToolSearch.")
p = subprocess.Popen(["claude", "-p", "--model", model, "--permission-mode", "plan", "--setting-sources",
                      "project,local", "--settings", root + "/settings.json", "--max-budget-usd", "0.60",
                      "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                      "--permission-prompt-tool", "stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=open(root + "/err", "w"), text=True, env=dict(os.environ, PLAN_ROOT=root))
threading.Timer(300, p.kill).start()
def send(o):
    p.stdin.write(json.dumps(o) + "\n"); p.stdin.flush()
send({"type": "user", "message": {"role": "user", "content": text}})
for line in p.stdout:
    with open(root + "/stream", "a") as f:
        f.write(line)
    o = json.loads(line)
    if o.get("type") == "control_request":
        r = o["request"]
        send({"type": "control_response", "response": {"subtype": "success", "request_id": o["request_id"],
              "response": {"behavior": "allow", "updatedInput": r.get("input") or {}}}})
    if o.get("type") == "result":
        json.dump(o, open(root + "/out.json", "w"))
        p.stdin.close()
        break
p.wait()
os._exit(0)
PY
python3 "$ROOT/drive.py" "$ROOT" "$MODEL"

python3 - "$ROOT" <<'PY'
import json, os, sys
root = sys.argv[1]; main = root + "/proj"; wt = main + "/.claude/worktrees/probe-plan"
try:
    rows = [json.loads(l) for l in open(root + "/log")]
except OSError:
    rows = []
yn = lambda b: "yes" if b else "no"
name = lambda r: "%s %s" % (r["ev"], r["tool"])
for r in rows:
    i = r["in"] or {}
    print("  %-26s mode=%-18s cwd=%s  %s" % (name(r), r["mode"], r["cwd"].replace(root, ""),
          str(i.get("file_path") or i.get("planFilePath") or i.get("name") or "").replace(root, "")))
moved = next((n for n, r in enumerate(rows) if name(r) == "PostToolUse EnterWorktree"), len(rows))
w = [r for r in rows[:moved] if r["ev"] == "PreToolUse" and r["tool"] in ("Write", "Edit")]
w2 = [r for r in rows[moved:] if r["ev"] == "PreToolUse" and r["tool"] in ("Write", "Edit")]
x = [r for r in rows if r["tool"] == "ExitPlanMode" and r["ev"] == "PreToolUse"]
x2 = [r for r in rows[moved:] if name(r) == "PostToolUse ExitPlanMode"]
print("the plan write carries permission_mode plan: %s" % yn(w and all(r["mode"] == "plan" for r in w)))
print("the plan file is under plansDirectory of the main checkout: %s" % yn(
    w and all(r["in"]["file_path"].startswith(main + "/.claude/plans/") for r in w)))
print("ExitPlanMode input keys: %s" % (sorted(x[0]["in"]) if x else "never called"))
print("after the move the plan path is in: %s" % (
    "no write seen" if not w2 else "the worktree" if w2[0]["in"]["file_path"].startswith(wt) else
    "the main checkout" if w2[0]["in"]["file_path"].startswith(main) else w2[0]["in"]["file_path"]))
print("ExitPlanMode works with the plan moved away: %s" % yn(x2))
for d in (main, wt):
    q = d + "/.claude/plans"
    print("  %s: %s" % (q.replace(root, ""), os.listdir(q) if os.path.isdir(q) else "absent"))
try:
    o = json.load(open(root + "/out.json")); print("cost: $%.3f" % o.get("total_cost_usd", 0)); print((o.get("result") or "")[:600])
except (OSError, ValueError):
    print(open(root + "/err").read()[-500:])
PY

mkdir -p "$ROOT/clear" && cd "$ROOT/clear" && python3 - <<'PY'
import json, os, subprocess
p = subprocess.Popen(["claude", "-p", "--model", "haiku", "--setting-sources", "project,local", "--input-format",
                      "stream-json", "--output-format", "stream-json", "--verbose"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def ask(text):
    p.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
    p.stdin.flush()
    for line in p.stdout:
        if json.loads(line).get("type") == "result":
            break
    try:
        s = json.load(open(os.path.expanduser("~/.claude/sessions/%d.json" % p.pid)))
    except (OSError, ValueError):
        s = {}
    return s.get("sessionId"), s.get("procStart")
a, b = ask("say ok"), ask("/clear")
p.stdin.close(); p.wait()
print("/clear keeps the process and changes the session id: %s" % (
    "yes" if a[0] and b[0] and a[0] != b[0] and a[1] == b[1] else "no  %s %s" % (a, b)))
PY
