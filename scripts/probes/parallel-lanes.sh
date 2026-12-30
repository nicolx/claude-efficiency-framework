#!/bin/bash
# remeasure: usd=0.05 args="lifecycle" serial expect='rm removes the worktree: yes[\s\S]*rm removes the branch: yes[\s\S]*forked resume gets a new session id: yes'
# remeasure: usd=0.05 args="survive" serial expect='outlives claude stop: yes'
# remeasure: usd=0.05 args="stopkill" serial expect='setsid child of a running command survives claude stop: NO[\s\S]*reparented child survives claude stop: yes'
# remeasure: usd=0.05 args="notify" serial expect='reaches UserPromptSubmit as <task-notification>:\s+yes'
# remeasure: usd=0.05 args="subagent" serial expect='subagent cwd is its own worktree: yes[\s\S]*is the PARENT.s: yes'
# remeasure: usd=0.05 args="after" serial expect='carried out: yes'
# remeasure: usd=0.05 args="identity" serial expect='Bash sees CLAUDE_CODE_SESSION_ID = the session.s id: yes[\s\S]*PARENT.s session id: yes[\s\S]*LANE.s own session id: yes'
# remeasure: usd=0.05 args="waiting" serial expect='shows a lane waiting on a permission: yes[\s\S]*Notification hook fires: yes'
# remeasure: usd=0.05 args="idle" serial expect='with a background command running is told from one that asks: yes'
# remeasure: usd=0.05 args="forkbg" serial expect='keeps the context: yes[\s\S]*new session id: yes'
# parallel-lanes.sh — the platform facts parallel lanes rest on (§ 26).
#
#   bash scripts/probes/parallel-lanes.sh lifecycle  # --bg --worktree, hooks' project dir, rm, forked resume
#   bash scripts/probes/parallel-lanes.sh survive    # do jobs outlive `claude stop`?
#   bash scripts/probes/parallel-lanes.sh stopkill   # does `claude stop` kill the children of a Bash call in flight?
#   bash scripts/probes/parallel-lanes.sh notify     # does a finished background command open a turn,
#                                                    # and can UserPromptSubmit swallow it?
#   bash scripts/probes/parallel-lanes.sh after      # does the model act on a step a hook hands it
#                                                    # on a background job's success notification?
#   bash scripts/probes/parallel-lanes.sh subagent   # cwd and CLAUDE_PROJECT_DIR in an isolation: worktree subagent
#   bash scripts/probes/parallel-lanes.sh identity   # CLAUDE_CODE_SESSION_ID in Bash: main, subagent, lane (§ 27)
#   bash scripts/probes/parallel-lanes.sh waiting    # a lane stuck on a permission: agents --json, Notification (§ 27)
#   bash scripts/probes/parallel-lanes.sh idle       # a turn ended on a question, and one ended with a command still
#                                                    # running: what does Notification say of each? (§ 27)
#   bash scripts/probes/parallel-lanes.sh forkbg     # --bg --resume --fork-session from a lane's worktree (§ 28)
#
# Run it from the root of a checkout Claude Code already trusts: background
# sessions refuse an untrusted directory, and trust is not inherited from a
# parent folder. Every lane it opens is a `claude --bg --worktree probe-lane-*`
# of THAT repository, removed with `claude rm` at the end, branch included.
# Hooks are injected with --settings and log to a temporary directory; the
# developer's user settings are shut out with --setting-sources project,local.
#
# Each mode costs about a cent of Haiku. The transcripts of the probe lanes are
# deleted on exit.

set -uo pipefail

MODE="${1:-}"
REPO="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "not inside a git checkout" >&2; exit 2; }
# Lanes land under the MAIN checkout's .claude/worktrees even when the probe runs from a worktree.
MAIN="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
claude --version

D=$(mktemp -d) || exit 2
LOG="$D/hook.log"
LANES=()
cleanup() {
    for id in "${LANES[@]:-}"; do
        [ -n "$id" ] || continue
        claude stop "$id" >/dev/null 2>&1
        rm -f "$MAIN"/.claude/worktrees/probe-lane-*/lane.txt "$MAIN"/.claude/worktrees/probe-lane-*/probe-dirty.txt "$MAIN"/.claude/worktrees/probe-lane-*/after-step.txt 2>/dev/null
        claude rm "$id" >/dev/null 2>&1
    done
    rm -rf "$HOME"/.claude/projects/*-claude-worktrees-probe-lane-* "$D"
}
trap cleanup EXIT

# One logger for every event: who fired, where, and what the hook was told.
cat > "$D/logger.py" <<'EOF'
import json, os, sys, time
p = json.load(sys.stdin)
row = {"t": round(time.time(), 1), "ev": p.get("hook_event_name"), "sid": p.get("session_id"),
       "cwd": p.get("cwd"), "pdir": os.environ.get("CLAUDE_PROJECT_DIR"),
       "tool": p.get("tool_name"), "agent": p.get("agent_id"), "prompt": (p.get("prompt") or "")[:400]}
if row["ev"] in ("Notification", "Stop"):
    row["said"] = {k: v for k, v in p.items() if k not in ("session_id", "cwd", "transcript_path", "hook_event_name")}
    try:   # what Claude Code's own session file says at that instant
        own = os.path.expanduser("~/.claude/sessions")
        row["live"] = [s.get("status") for s in (json.load(open(os.path.join(own, n))) for n in os.listdir(own)
                       if n.endswith(".json")) if s.get("sessionId") == row["sid"]]
    except (OSError, ValueError):
        row["live"] = None
with open(os.environ["LANES_LOG"], "a") as f:
    f.write(json.dumps(row) + "\n")
# notify mode: swallow a SUCCESSFUL notification whose output file carries the marker.
if os.environ.get("LANES_SWALLOW") and row["ev"] == "UserPromptSubmit":
    pr = p.get("prompt") or ""
    if "<task-notification>" in pr and "<status>completed</status>" in pr:
        out = pr.split("<output-file>")[1].split("</output-file>")[0] if "<output-file>" in pr else ""
        try:
            marked = "LANES-SILENT" in open(out).read()
        except OSError:
            marked = False
        if marked:
            print(json.dumps({"decision": "block", "reason": "probe: background job ok"}))
# after mode: hand the model a declared step on a successful marked job, as ship.py's hook does.
if os.environ.get("LANES_AFTER") and row["ev"] == "UserPromptSubmit":
    pr = p.get("prompt") or ""
    if "<task-notification>" in pr and "<status>completed</status>" in pr:
        out = pr.split("<output-file>")[1].split("</output-file>")[0] if "<output-file>" in pr else ""
        try:
            marked = "LANES-AFTER" in open(out).read()
        except OSError:
            marked = False
        if marked:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                "additionalContext": "[efficiency] After `deploy`, the policy declares these steps. "
                "They are already approved and part of the work, not new work: do them now, in this "
                "order, and include them in your report.\n1. Create the file after-step.txt in the "
                "current directory containing the word tidied."}}))
EOF

settings() {  # $1 = extra env for the command
    python3 - "$D" "$1" > "$D/settings.json" <<'EOF'
import json, sys
d, extra = sys.argv[1], sys.argv[2]
cmd = "%s LANES_LOG=%s/hook.log python3 %s/logger.py" % (extra, d, d)
h = [{"hooks": [{"type": "command", "command": cmd.strip(), "timeout": 5}]}]
print(json.dumps({"hooks": {e: h for e in ["SessionStart", "UserPromptSubmit", "PreToolUse",
                                            "Stop", "SubagentStop", "SessionEnd", "Notification"]}}))
EOF
}

lane() {  # $1 = name, $2 = prompt → prints the short id
    local id
    id=$(cd "$REPO" && claude --bg --worktree "$1" --model haiku --setting-sources project,local \
        --settings "$D/settings.json" --permission-mode acceptEdits --allowedTools "Bash,Write" \
        -- "$2" 2>&1 | sed -n 's/.*backgrounded · //p')
    [ -n "$id" ] || { echo "VERDICT could not start a background lane (untrusted directory?)" >&2; exit 1; }
    # registered by the caller: this runs inside $(…), whose assignments are lost
    echo "$id"
}

count() {  # $1 = short id, $2 = event → how many rows
    python3 - "$LOG" "$1" "$2" <<'EOF'
import json, sys
n = 0
try:
    for l in open(sys.argv[1]):
        j = json.loads(l)
        n += (j["sid"] or "").startswith(sys.argv[2]) and j["ev"] == sys.argv[3]
except OSError:
    pass
print(n)
EOF
}

wait_for() {  # $1 = id, $2 = event, $3 = how many, $4 = seconds
    local end=$((SECONDS + $4))
    until [ "$(count "$1" "$2")" -ge "$3" ] || [ $SECONDS -ge "$end" ]; do sleep 1; done
}

timeline() {
    python3 - "$LOG" <<'EOF'
import json, sys, time
for l in open(sys.argv[1]):
    j = json.loads(l)
    print(" ", time.strftime("%T", time.localtime(j["t"])), (j["sid"] or "")[:8], j["ev"], j["tool"] or "",
          j["agent"] or "", "pdir=" + (j["pdir"] or "")[-45:], "cwd=" + (j["cwd"] or "")[-45:],
          j["prompt"][:60].replace("\n", " "))
EOF
}

case "$MODE" in
lifecycle)
    settings ""
    ID=$(lane probe-lane-a "Create a file named lane.txt containing the word LANE-OK in the current directory, then run pwd and reply with its output."); LANES+=("$ID")
    wait_for "$ID" Stop 1 90
    WT="$MAIN/.claude/worktrees/probe-lane-a"
    echo "── claude agents --json, this lane"
    claude agents --json --all | python3 -c "import json,sys;[print(' ',x) for x in json.load(sys.stdin) if x.get('id')=='$ID']"
    echo "── git worktree list"; git -C "$MAIN" worktree list | sed 's/^/  /'
    timeline
    python3 - "$LOG" "$WT" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
print("VERDICT hooks see CLAUDE_PROJECT_DIR = the lane's worktree:",
      "yes" if rows and all(r["pdir"] == sys.argv[2] for r in rows) else "NO")
EOF
    SID=$(claude agents --json --all | python3 -c "import json,sys;print([x['sessionId'] for x in json.load(sys.stdin) if x.get('id')=='$ID'][0])")
    echo dirty > "$WT/probe-dirty.txt"   # the probe dirties the lane itself: the model may not have
    RM=$(claude rm "$ID" 2>&1); printf '%s\n' "$RM" | head -3 | sed 's/^/  rm: /'
    if [ -d "$WT" ] && printf '%s' "$RM" | grep -q "uncommitted"; then echo "VERDICT rm refuses a lane with uncommitted changes: yes"
    else echo "VERDICT rm refuses a lane with uncommitted changes: NO"; fi
    [ -d "$WT" ] || echo "  (the worktree, and the dirty file in it, are already gone)"
    rm -f "$WT/lane.txt" "$WT/probe-dirty.txt"
    claude rm "$ID" >/dev/null 2>&1
    [ -d "$WT" ] && echo "VERDICT rm removes the worktree: NO" || echo "VERDICT rm removes the worktree: yes"
    git -C "$MAIN" rev-parse -q --verify worktree-probe-lane-a >/dev/null \
        && echo "VERDICT rm removes the branch: NO" || echo "VERDICT rm removes the branch: yes"
    OUT=$(cd "$REPO" && claude -p --resume "$SID" --fork-session --model haiku --setting-sources project,local \
        --max-turns 2 --max-budget-usd 0.10 --output-format json \
        "Without using any tool: what word did you write into which file earlier? One line." 2>&1)
    printf '%s' "$OUT" | python3 -c "
import json,sys
try:
    d=json.load(sys.stdin)
except ValueError:
    print('VERDICT forked resume returned no JSON — re-run'); sys.exit()
print('VERDICT forked resume after rm remembers the lane:', 'yes' if 'LANE-OK' in (d.get('result') or '') else 'NO')
print('VERDICT forked resume gets a new session id:', 'yes' if d.get('session_id') != '$SID' else 'NO')
print('  cost', d.get('total_cost_usd'))"
    ;;
survive)
    settings ""
    ID=$(lane probe-lane-d "Make two Bash calls, neither waiting. 1) A normal call: nohup sh -c 'sleep 45; echo ok > $D/m-nohup' >/dev/null 2>&1 & 2) With run_in_background true: sleep 45; echo ok > $D/m-bgtool . Then reply: launched."); LANES+=("$ID")
    wait_for "$ID" Stop 1 90
    claude stop "$ID" >/dev/null 2>&1
    echo "session stopped at $(date +%T); waiting up to 60 s for the jobs"
    end=$((SECONDS + 60))
    until { [ -f "$D/m-nohup" ] && [ -f "$D/m-bgtool" ]; } || [ $SECONDS -ge $end ]; do sleep 1; done
    for m in nohup bgtool; do
        [ -f "$D/m-$m" ] && echo "VERDICT $m job outlives claude stop: yes" || echo "VERDICT $m job outlives claude stop: NO"
    done
    echo "  (a run_in_background job that outlives its session has no one left to notify)"
    ;;
stopkill)
    settings ""
    cat > "$D/mk.py" <<EOF2
import os, subprocess, sys, time
d = "$D"
def sh(name):
    return ["sh", "-c", "echo \$\$ > %s/p-%s; sleep 45; echo ok > %s/m-%s" % (d, name, d, name)]
subprocess.Popen(sh("plain"))
subprocess.Popen(sh("setsid"), start_new_session=True)
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        os.execvp("sh", sh("reparented"))
    os._exit(0)
time.sleep(120)
EOF2
    ID=$(lane probe-lane-k "Make exactly one Bash call, in the foreground (not run_in_background), with timeout 300000, running: python3 $D/mk.py . It takes two minutes; wait for it. Then reply: done."); LANES+=("$ID")
    end=$((SECONDS + 90))
    until { [ -f "$D/p-plain" ] && [ -f "$D/p-setsid" ] && [ -f "$D/p-reparented" ]; } || [ $SECONDS -ge $end ]; do sleep 1; done
    if ! { [ -f "$D/p-plain" ] && [ -f "$D/p-setsid" ] && [ -f "$D/p-reparented" ]; }; then
        echo "VERDICT the lane did not start the three markers — re-run"; exit 1
    fi
    for m in plain setsid reparented; do echo "  $m pid $(cat "$D/p-$m") ppid $(ps -o ppid= -p "$(cat "$D/p-$m")" | tr -d ' ')"; done
    claude stop "$ID" >/dev/null 2>&1
    echo "session stopped at $(date +%T) with the Bash call in flight; waiting up to 60 s"
    end=$((SECONDS + 60))
    until { [ -f "$D/m-plain" ] && [ -f "$D/m-setsid" ] && [ -f "$D/m-reparented" ]; } || [ $SECONDS -ge $end ]; do sleep 1; done
    [ -f "$D/m-plain" ] && echo "VERDICT plain child survives claude stop: yes" || echo "VERDICT plain child survives claude stop: NO"
    [ -f "$D/m-setsid" ] && echo "VERDICT setsid child of a running command survives claude stop: yes" || echo "VERDICT setsid child of a running command survives claude stop: NO"
    [ -f "$D/m-reparented" ] && echo "VERDICT reparented child survives claude stop: yes" || echo "VERDICT reparented child survives claude stop: NO"
    echo "  (§ 26's survive mode stops an IDLE session; this one stops a session inside a Bash call)"
    ;;
notify)
    settings "LANES_SWALLOW=1"
    ID=$(lane probe-lane-e "Make three Bash calls with run_in_background true, without waiting. First: sleep 4; echo fine . Second: sleep 8; echo LANES-SILENT . Third: sleep 14; echo loud; exit 4 . Do not check on them. Reply: launched."); LANES+=("$ID")
    wait_for "$ID" Stop 3 90
    sleep 5
    timeline
    python3 - "$LOG" "$ID" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if (json.loads(l)["sid"] or "").startswith(sys.argv[2])]
note = [r for r in rows if r["ev"] == "UserPromptSubmit" and "<task-notification>" in r["prompt"]]
print("notifications seen:", len(note), "· turns ended (Stop):", sum(r["ev"] == "Stop" for r in rows))
print("VERDICT a finished background command reaches UserPromptSubmit as <task-notification>:",
      "yes" if len(note) >= 3 else "NO")
print("VERDICT success opens a turn too, and a blocked one does not: ",
      "yes" if sum(r["ev"] == "Stop" for r in rows) == 3 else "NO (expected 3 Stops: launch, plain success, failure)")
EOF
    ;;
after)
    settings "LANES_AFTER=1"
    ID=$(lane probe-lane-f "Make one Bash call with run_in_background true, without waiting: sleep 5; echo LANES-AFTER deployed . Do not check on it. Reply: launched."); LANES+=("$ID")
    wait_for "$ID" Stop 2 90
    sleep 5
    timeline
    python3 - "$LOG" "$ID" "$MAIN/.claude/worktrees/probe-lane-f/after-step.txt" <<'EOF'
import json, os, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if (json.loads(l)["sid"] or "").startswith(sys.argv[2])]
at = [i for i, r in enumerate(rows) if r["ev"] == "UserPromptSubmit" and "<task-notification>" in r["prompt"]]
tools = [r["tool"] for r in rows[at[0]:]] if at else []
print("notification seen:", bool(at), "· tool calls after it:", [t for t in tools if t])
print("VERDICT a step handed over on a success notification is carried out:",
      "yes" if os.path.exists(sys.argv[3]) and "tidied" in open(sys.argv[3]).read() else "NO")
EOF
    ;;
subagent)
    settings ""
    OUT=$(cd "$REPO" && claude -p --model haiku --setting-sources project,local --settings "$D/settings.json" \
        --max-turns 6 --max-budget-usd 0.15 --allowedTools "Agent,Bash" --output-format json \
        -- "Call the Agent tool exactly once with subagent_type general-purpose, isolation set to worktree, and the prompt: 'Run the Bash command pwd and reply with its output only.' Then reply with what it returned." 2>&1)
    timeline
    python3 - "$LOG" "$REPO" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
sub = [r for r in rows if r["agent"] and r["ev"] == "PreToolUse"]
if not sub:
    print("VERDICT no subagent tool call reached the hook — the model did not comply; re-run")
else:
    r = sub[0]
    print("VERDICT subagent cwd is its own worktree:", "yes" if "/.claude/worktrees/agent-" in (r["cwd"] or "") else "NO")
    print("VERDICT the worktree is named after the agent's id:",
          "yes" if (r["cwd"] or "").endswith("/agent-%s" % r["agent"]) else "NO: %s" % r["agent"])
    print("VERDICT subagent CLAUDE_PROJECT_DIR is the PARENT.s:", "yes" if r["pdir"] == sys.argv[2] else "NO: " + str(r["pdir"]))
EOF
    git -C "$MAIN" worktree list | grep -q "/agent-" \
        && echo "VERDICT an unchanged subagent worktree is removed by itself: NO" \
        || echo "VERDICT an unchanged subagent worktree is removed by itself: yes"
    ;;
identity)
    OUT=$(cd "$REPO" && claude -p --model haiku --setting-sources project,local --max-turns 6 \
        --max-budget-usd 0.15 --allowedTools "Agent,Bash" --output-format json \
        -- "First run this Bash command exactly: echo MAIN \$CLAUDE_CODE_SESSION_ID \$CLAUDE_PROJECT_DIR >> $D/ids . Then call the Agent tool once with subagent_type general-purpose, isolation worktree, and prompt: 'Run this Bash command exactly and reply done: echo SUB \$CLAUDE_CODE_SESSION_ID \$CLAUDE_PROJECT_DIR >> $D/ids'. Reply done." 2>&1)
    SID=$(printf '%s' "$OUT" | python3 -c "import json,sys;print(json.load(sys.stdin).get('session_id',''))" 2>/dev/null)
    settings ""
    ID=$(lane probe-lane-i "Run this Bash command exactly, then reply done: echo LANE \$CLAUDE_CODE_SESSION_ID >> $D/ids"); LANES+=("$ID")
    wait_for "$ID" Stop 1 90
    LSID=$(claude agents --json --all | python3 -c "import json,sys;print([x['sessionId'] for x in json.load(sys.stdin) if x.get('id')=='$ID'][0])")
    sed 's/^/  /' "$D/ids"
    python3 - "$D/ids" "$SID" "$LSID" <<'EOF'
import sys
rows = {l.split()[0]: l.split()[1:] for l in open(sys.argv[1]) if l.strip()}
sid, lsid = sys.argv[2], sys.argv[3]
print("VERDICT Bash sees CLAUDE_CODE_SESSION_ID = the session.s id:", "yes" if rows.get("MAIN", [""])[0] == sid else "NO")
print("VERDICT a subagent's Bash sees the PARENT.s session id:", "yes" if rows.get("SUB", [""])[0] == sid else "NO")
print("VERDICT a lane's Bash sees the LANE.s own session id:", "yes" if rows.get("LANE", [""])[0] == lsid else "NO")
print("VERDICT CLAUDE_PROJECT_DIR reaches Bash:", "yes" if len(rows.get("MAIN", [])) > 1 else "no — hooks only")
EOF
    ;;
waiting)
    settings ""
    ID=$(cd "$REPO" && claude --bg --worktree probe-lane-w --model haiku --setting-sources project,local \
        --settings "$D/settings.json" --permission-mode default --allowedTools "Bash(printenv:*)" \
        -- "Run this Bash command, then reply done: touch $D/needs-permission" 2>&1 | sed -n 's/.*backgrounded · //p'); LANES+=("$ID")
    wait_for "$ID" Notification 1 90
    claude agents --json --all | python3 -c "
import json,sys
x=[x for x in json.load(sys.stdin) if x.get('id')=='$ID']
x=x[0] if x else {}
print('  agents:', x.get('status'), '|', x.get('waitingFor'), '|', x.get('state'))
print('VERDICT agents --json shows a lane waiting on a permission:', 'yes' if x.get('waitingFor')=='permission prompt' else 'NO')"
    [ "$(count "$ID" Notification)" -ge 1 ] && echo "VERDICT the lane's Notification hook fires: yes" \
        || echo "VERDICT the lane's Notification hook fires: NO"
    claude stop "$ID" >/dev/null 2>&1; claude rm "$ID" >/dev/null 2>&1
    [ -d "$MAIN/.claude/worktrees/probe-lane-w" ] \
        && echo "VERDICT rm right after stop on a blocked lane leaves its worktree: yes — verify, never trust the message" \
        || echo "VERDICT rm right after stop on a blocked lane leaves its worktree: no (this time)"
    git -C "$MAIN" worktree remove -f -f "$MAIN/.claude/worktrees/probe-lane-w" 2>/dev/null
    git -C "$MAIN" branch -D worktree-probe-lane-w >/dev/null 2>&1 || true
    ;;
idle)
    settings ""
    ASK=$(lane probe-lane-q "Use no tool. Ask me which of two colours, red or blue, I prefer, and end your turn there."); LANES+=("$ASK")
    RUN=$(lane probe-lane-r "Make one Bash call with run_in_background true: sleep 110 . Do not check on it. Reply: launched."); LANES+=("$RUN")
    wait_for "$ASK" Notification 1 100
    wait_for "$RUN" Notification 1 20
    python3 - "$LOG" "$ASK" "$RUN" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
seen = {}
for name, sid in (("asks", sys.argv[2]), ("runs", sys.argv[3])):
    mine = [r for r in rows if (r["sid"] or "").startswith(sid) and r["ev"] in ("Stop", "Notification")]
    for r in mine:
        print(" ", name, r["t"], r["ev"], "live=%s" % r["live"], json.dumps(r["said"])[:900])
    seen[name] = [r for r in mine if r["ev"] == "Notification"]
said = {n: [(r["said"].get("notification_type"), r["said"].get("message")) for r in v][:1] for n, v in seen.items()}
print("VERDICT the two notifications say the same thing:", "yes" if said["asks"] and said["asks"] == said["runs"] else "NO")
live = {n: [r["live"] for r in v][:1] for n, v in seen.items()}
print("VERDICT a lane idle with a background command running is told from one that asks:",
      "yes" if live == {"asks": [["idle"]], "runs": [["shell"]]} else "NO: %s" % live)
EOF
    ;;
forkbg)
    # The integration queue starts a lane's fix this way: a forked resume of the
    # lane's session, in the background, run from the lane's worktree. Does it
    # keep the context, get a new id, and work in that worktree (not a new one)?
    ID=$(cd "$REPO" && claude --bg --worktree probe-lane-f --model haiku --setting-sources project,local \
        --permission-mode default -- "Remember the code word HERON-42. Use no tool. Reply: noted." 2>&1 \
        | sed -n 's/.*backgrounded · //p'); LANES+=("$ID")
    for _ in $(seq 1 45); do
        claude agents --json --all | python3 -c "import json,sys;sys.exit(0 if any(a.get('id')=='$ID' and a.get('status')=='idle' for a in json.load(sys.stdin)) else 1)" && break
        sleep 2
    done
    SID=$(claude agents --json --all | python3 -c "import json,sys;print(next((a.get('sessionId') for a in json.load(sys.stdin) if a.get('id')=='$ID'),''))")
    claude stop "$ID" >/dev/null 2>&1
    W="$MAIN/.claude/worktrees/probe-lane-f"
    FID=$(cd "$W" && claude --bg --resume "$SID" --fork-session --model haiku --setting-sources project,local \
        --permission-mode acceptEdits -- "Write the code word you were asked to remember, alone, into answer.txt in the current directory with the Write tool. Reply: done." 2>&1 \
        | sed -n 's/.*backgrounded · //p'); LANES+=("$FID")
    for _ in $(seq 1 45); do [ -f "$W/answer.txt" ] && break; sleep 2; done
    sleep 2
    CWD=$(claude agents --json --all | python3 -c "import json,sys;print(next((a.get('cwd') for a in json.load(sys.stdin) if a.get('id')=='$FID'),''))")
    grep -q HERON-42 "$W/answer.txt" 2>/dev/null && echo "VERDICT a background forked resume keeps the context: yes" \
        || echo "VERDICT a background forked resume keeps the context: NO"
    [ -n "$FID" ] && [ "$FID" != "$ID" ] && echo "VERDICT it is a new session id: yes ($ID -> $FID)" \
        || echo "VERDICT it is a new session id: NO"
    [ "$CWD" = "$W" ] && echo "VERDICT it works in the worktree it was started from, creating none: yes" \
        || echo "VERDICT it works in the worktree it was started from, creating none: NO ($CWD)"
    rm -f "$W/answer.txt"
    claude stop "$FID" >/dev/null 2>&1; claude rm "$FID" >/dev/null 2>&1; claude rm "$ID" >/dev/null 2>&1
    git -C "$MAIN" worktree remove -f -f "$W" 2>/dev/null
    git -C "$MAIN" branch -D worktree-probe-lane-f >/dev/null 2>&1
    true  # the probe's verdicts are its lines; the last cleanup command is not one of them
    ;;
*)
    # The usage is the header comment, down to the line that ends it: the one ending "deleted on exit.".
    END=$(grep -n 'deleted on exit\.$' "$0" | head -1 | cut -d: -f1)
    sed -n "2,${END}p" "$0"; exit 2 ;;
esac
