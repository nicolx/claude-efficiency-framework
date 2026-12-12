#!/bin/bash
# remeasure: usd=0.05 expect='VERDICT PostToolUse on Bash carries tool_input.command with the heredoc body: yes[\s\S]*carries session_id and cwd: yes'
# remeasure: usd=0.30 args=nested expect='VERDICT nested Stop fires before the outer PostToolUse of the same Bash call: yes[\s\S]*nested Stop hook.s env CLAUDE_CODE_SESSION_ID is: equals the payload.s session_id[\s\S]*refused by permissions.deny fires: PreToolUse\n'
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
# `nested` mode (bash claim-bash.sh nested, about $0.20) measures the nested ordering and the
# environment each hook sees (G-CLAIM-BASH-NESTED-RACE, docs/verified-platform-behaviour.md § 46).

set -uo pipefail

MAX_TURNS="${1:-10}"

# -- nested mode --------------------------------------------------------------------------------
# What does a hook see when one Bash call writes the run file and starts a nested `claude -p`
# (G-CLAIM-BASH-NESTED-RACE)? Three legs, all Haiku, about a quarter of a dollar:
#   (a) the ordering of the nested Stop against the outer PostToolUse, and what each hook's
#       environment says (CLAUDE_CODE_SESSION_ID, CLAUDECODE, ancestry);
#   (b) a Bash call refused by permissions.deny: which hook events fire;
#   (c) a `claude --bg` session started from a session's Bash: its own Stop hook's environment.
if [ "${1:-}" = nested ]; then
    REPO="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")"
    DIR=$(mktemp -d) || exit 2; DIR=$(cd "$DIR" && pwd -P)
    IDS=()
    cleanup() {
        for i in "${IDS[@]:-}"; do [ -n "$i" ] && { claude stop "$i" >/dev/null 2>&1; claude rm "$i" >/dev/null 2>&1; }; done
        W="$REPO/.claude/worktrees/probe-nested"
        git -C "$REPO" worktree remove -f -f "$W" 2>/dev/null; git -C "$REPO" branch -D worktree-probe-nested >/dev/null 2>&1
        rm -rf "$HOME/.claude/projects/$(printf '%s' "$W" | tr '/._' '---')" "$DIR"
    }
    trap cleanup EXIT
    echo "claude: $(claude --version 2>/dev/null | head -1)"
    mkdir -p "$DIR/.efficiency" "$DIR/.claude"
    LOG="$DIR/events.jsonl"

    cat > "$DIR/log.py" <<'HOOK'
import json, os, subprocess, sys, time
DIR = os.path.dirname(os.path.abspath(__file__))
try:
    p = json.load(sys.stdin)
except Exception:
    p = {}
table = {}
try:
    for line in subprocess.run(["ps", "-Ao", "pid=,ppid=,comm="], capture_output=True, text=True).stdout.splitlines():
        a = line.split(None, 2)
        table[int(a[0])] = (int(a[1]), a[2] if len(a) > 2 else "")
except Exception:
    pass
chain, pid = [], os.getpid()
while pid > 1 and pid in table and pid not in [c[0] for c in chain]:
    chain.append((pid, os.path.basename(table[pid][1])))
    pid = table[pid][0]
ti = p.get("tool_input")
row = {"ev": p.get("hook_event_name"), "sid": p.get("session_id"),
       "cmd": ti.get("command") if isinstance(ti, dict) else None,
       "mono": time.monotonic(), "wall": time.time(),
       "env": {k: os.environ.get(k) for k in ("CLAUDE_CODE_SESSION_ID", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR")},
       "chain": chain}
try:
    with open(os.path.join(DIR, "events.jsonl"), "a") as fh:
        fh.write(json.dumps(row) + "\n")
except Exception:
    pass
sys.exit(0)
HOOK
    DIR="$DIR" python3 - <<'PY'
import json, os
d = os.environ["DIR"]
hook = {"type": "command", "command": 'python3 "%s/log.py"' % d, "timeout": 15}
m = [{"matcher": "Bash", "hooks": [hook]}]
json.dump({"permissions": {"allow": ["Bash"], "deny": ["Bash(touch denied-marker*)"]},
           "hooks": {"PreToolUse": m, "PostToolUse": m, "PostToolUseFailure": m, "Stop": [{"hooks": [hook]}]}},
          open(os.path.join(d, ".claude", "settings.json"), "w"))
PY
    outer() { ( cd "$DIR" && claude -p "$1" --model haiku --setting-sources project,local --max-turns 4 \
                  --max-budget-usd 0.30 --permission-mode dontAsk --allowedTools Bash </dev/null 2>&1 | tail -2 ); }

    echo "== leg a: one Bash call writes run.md then starts a nested headless session =="
    outer 'Make exactly one Bash tool call, with this exact command (two lines), then reply done:
printf "armed\n" > .efficiency/run.md
claude -p "reply ok" --model haiku --setting-sources project,local --max-turns 1'
    cp "$LOG" "$DIR/leg-a.jsonl" 2>/dev/null; : > "$LOG"

    echo "== leg b: a Bash call refused by permissions.deny =="
    outer 'Make exactly two Bash tool calls, one at a time. Call 1: echo allowed-marker. Call 2: touch denied-marker. If a call is refused, do not retry it; then reply done.'
    cp "$LOG" "$DIR/leg-b.jsonl" 2>/dev/null; : > "$LOG"

    echo "== leg c: a claude --bg session started from a session's Bash =="
    LEGC=unmeasured
    if claude --help 2>&1 | grep -q -- '--bg'; then
        outer "Make exactly one Bash tool call, with this exact command, then reply done: cd $REPO && claude --bg --worktree probe-nested --model haiku --setting-sources project,local --settings $DIR/.claude/settings.json --permission-mode acceptEdits --allowedTools Bash -- 'Reply: done.'"
        ID=$(claude agents --json --all 2>/dev/null | python3 -c "
import json,sys
a=[x for x in json.load(sys.stdin) if 'probe-nested' in json.dumps(x)]
print(a[0].get('id','') if a else '')")
        [ -n "$ID" ] && IDS+=("$ID")
        for _ in $(seq 1 60); do
            [ -n "$ID" ] && claude agents --json --all | python3 -c "import json,sys;sys.exit(0 if any(a.get('id')=='$ID' and a.get('status')=='idle' for a in json.load(sys.stdin)) else 1)" && break
            sleep 2
        done
        sleep 3
        [ -n "$ID" ] && LEGC=ran
    fi
    cp "$LOG" "$DIR/leg-c.jsonl" 2>/dev/null

    PROBE_PID=$$ DIR="$DIR" LEGC="$LEGC" python3 - <<'PY'
import json, os
d = os.environ["DIR"]
def rows(n):
    p = os.path.join(d, n)
    return [json.loads(l) for l in open(p) if l.strip()] if os.path.exists(p) else []
def cl(r):
    n = 0
    for pid, name in r["chain"]:
        if pid == int(os.environ["PROBE_PID"]): break
        n += name == "claude"
    return n
def show(r):
    print("  %-18s sid=%s mono=%.3f env.SID=%s CLAUDECODE=%s ENTRY=%s claude-procs=%d cmd=%r" % (
        r["ev"], (r["sid"] or "")[:8], r["mono"], (r["env"]["CLAUDE_CODE_SESSION_ID"] or "-")[:8], r["env"]["CLAUDECODE"],
        r["env"]["CLAUDE_CODE_ENTRYPOINT"], cl(r), (r["cmd"] or "")[:70]))
    print("      chain: %s" % " < ".join("%s:%d" % (c[1], c[0]) for c in r["chain"]))
yn = lambda b: "yes" if b else "NO"
a = rows("leg-a.jsonl")
print("leg a events:"); [show(r) for r in a]
pre = [r for r in a if r["ev"] == "PreToolUse" and "reply ok" in (r["cmd"] or "")]
post = [r for r in a if r["ev"] in ("PostToolUse", "PostToolUseFailure") and "reply ok" in (r["cmd"] or "")]
outer_sid = pre[0]["sid"] if pre else None
stops = [r for r in a if r["ev"] == "Stop"]
nstop = [r for r in stops if r["sid"] != outer_sid]
print()
print("VERDICT nested Stop fires before the outer PostToolUse of the same Bash call: %s" %
      yn(bool(nstop and post and a.index(nstop[0]) < a.index(post[0]))))
print("VERDICT outer PreToolUse carries the command verbatim (run.md write and the nested session): %s" %
      yn(bool(pre and "> .efficiency/run.md" in pre[0]["cmd"] and "reply ok" in pre[0]["cmd"])))
def idrel(r, other="the outer session's id"):
    v = r["env"]["CLAUDE_CODE_SESSION_ID"]
    return "absent" if not v else ("equals the payload's session_id" if v == r["sid"] else
            (other if v == outer_sid else "another id"))
if nstop: print("VERDICT in the nested Stop hook's env CLAUDE_CODE_SESSION_ID is: %s" % idrel(nstop[0]))
else:     print("VERDICT in the nested Stop hook's env CLAUDE_CODE_SESSION_ID is: unmeasured (no nested Stop)")
if pre:   print("VERDICT in the outer session's own hooks CLAUDE_CODE_SESSION_ID is: %s" % idrel(pre[0]))
print("VERDICT claude processes above the hook: nested Stop %s, outer hook %s" % (
      cl(nstop[0]) if nstop else "n/a", cl(pre[0]) if pre else "n/a"))
b = rows("leg-b.jsonl")
print("leg b events:"); [show(r) for r in b]
bev = sorted({r["ev"] for r in b if "denied-marker" in (r["cmd"] or "")})
print("  control, an allowed call fires: %s" % ", ".join(sorted({r["ev"] for r in b if "allowed-marker" in (r["cmd"] or "")})))
print("  the denied file was created: %s" % yn(os.path.exists(os.path.join(d, "denied-marker"))))
print("VERDICT a Bash call refused by permissions.deny fires: %s" % (", ".join(bev) or "no hook event"))
c = rows("leg-c.jsonl")
print("leg c events:"); [show(r) for r in c]
if os.environ["LEGC"] != "ran":
    print("VERDICT a --bg session's own Stop hook CLAUDE_CODE_SESSION_ID: unmeasured")
else:
    origin = next((r["sid"] for r in c if r["ev"] == "PreToolUse"), None)
    outer_sid = origin
    bg = [r for r in c if r["ev"] == "Stop" and r["sid"] != origin]
    if bg:
        print("VERDICT a --bg session's own Stop hook CLAUDE_CODE_SESSION_ID is: %s; claude processes above it: %d" % (idrel(bg[0], "the origin's id"), cl(bg[0])))
    else:
        print("VERDICT a --bg session's own Stop hook CLAUDE_CODE_SESSION_ID: unmeasured (no Stop recorded)")
PY
    exit 0
fi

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
print("(nested ordering: run with the `nested` argument)")
raise SystemExit(0 if heredoc and ident else 1)
PY
