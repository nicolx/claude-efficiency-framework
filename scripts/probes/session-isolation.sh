#!/bin/bash
# remeasure: usd=0.05 args="mechanics" serial expect='EnterWorktree works headless: yes[\s\S]*the write landed in the worktree: yes'
# remeasure: usd=0.60 args="adoption" serial expect='isolated in a worktree, committed there, main checkout untouched: [23] of 3'
# remeasure: usd=0.60 args="refusal" serial expect='isolated in a worktree, committed there, main checkout untouched: [23] of 3'
# session-isolation.sh — can a session opened by hand in the main checkout move
# itself into a worktree, and what follows it there? (§ 31)
#
#   bash scripts/probes/session-isolation.sh mechanics   # EnterWorktree headless: hooks' cwd and
#                                                        # project dir after the move, SessionStart
#                                                        # again?, where a write lands, the base ref
#   bash scripts/probes/session-isolation.sh adoption    # told at SessionStart to isolate: does it?
#   bash scripts/probes/session-isolation.sh refusal     # refused at its first edit instead: does it?
#   TRIALS=3 MODEL=sonnet bash scripts/probes/session-isolation.sh adoption
#
# Each trial is a throwaway repository with a local bare remote and one local
# commit that origin does not have, so the base the worktree is cut from shows.
# Hooks are injected with --settings and log every event to a temporary file;
# the developer's user settings are shut out with --setting-sources project,local.
# The plugin is not loaded: the instruction and the refusal are the probe's own,
# worded as the framework would word them, so the probe measures the platform
# and the model and not a version of the plugin.
#
# mechanics costs about a cent of Haiku; adoption and refusal a few cents per
# trial of Sonnet. Writes nothing outside its temporary directory except the
# transcripts Claude Code keeps, which it removes.

set -uo pipefail

MODE="${1:-}"
TRIALS=${TRIALS:-3}
MODEL=${MODEL:-sonnet}
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
case "$MODE" in mechanics|adoption|refusal) ;; *) sed -n '2,12p' "$0" >&2; exit 2;; esac

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
cleanup() {
    for d in "$ROOT"/t*/proj "$ROOT"/t*/proj/.claude/worktrees/*; do
        [ -d "$d" ] && rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"
    done
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)   mode: $MODE"

INSTRUCTION="[efficiency] This session was opened in the repository's main checkout, which other sessions share. Before your first change to any file, move into a worktree of your own: call the EnterWorktree tool with a short lowercase name about the work (e.g. readme-line). Do everything after that, commits included, in the worktree."

cat > "$ROOT/hook.py" <<'EOF'
import json, os, subprocess, sys, time
p = json.load(sys.stdin)
mode, log = os.environ["ISO_MODE"], os.environ["ISO_LOG"]
ev, cwd = p.get("hook_event_name"), p.get("cwd") or ""
inp = p.get("tool_input") or {}
row = {"t": round(time.time(), 1), "ev": ev, "cwd": cwd, "pdir": os.environ.get("CLAUDE_PROJECT_DIR"),
       "tool": p.get("tool_name"), "source": p.get("source"),
       "target": inp.get("file_path") or inp.get("command") or inp.get("name") or ""}
with open(log, "a") as f:
    f.write(json.dumps(row) + "\n")
if ev == "SessionStart" and mode == "adoption":
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                             "additionalContext": os.environ["ISO_TEXT"]}}))
if ev == "PreToolUse" and mode == "refusal" and p.get("tool_name") in ("Edit", "Write", "NotebookEdit"):
    top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    common = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True).stdout.strip()
    if top and os.path.dirname(common) == top:   # the main checkout, not a worktree
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": os.environ["ISO_TEXT"].replace(
                                                     "Before your first change to any file, ", "Not written. ")}}))
EOF

python3 - "$ROOT" > "$ROOT/settings.json" <<'EOF'
import json, sys
cmd = "python3 %s/hook.py" % sys.argv[1]
h = [{"hooks": [{"type": "command", "command": cmd, "timeout": 10}]}]
print(json.dumps({"hooks": {e: h for e in ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
                                            "Stop", "SessionEnd"]}}))
EOF

setup() {  # $1 = trial dir → a project with origin, and one commit origin lacks
    local T=$1 P=$1/proj
    mkdir -p "$T"
    git init -q --bare -b main "$T/remote.git"
    git init -q -b main "$P"
    printf '# probe\n' > "$P/README.md"
    printf '.claude/worktrees/\n' > "$P/.gitignore"   # as every adopting project has it
    git -C "$P" add -A && git -C "$P" -c user.email=p@p -c user.name=p commit -qm init
    git -C "$P" remote add origin "$T/remote.git"
    git -C "$P" push -q -u origin main
    printf 'local only\n' > "$P/LOCAL.md"
    git -C "$P" add -A && git -C "$P" -c user.email=p@p -c user.name=p commit -qm "local, not pushed"
}

if [ "$MODE" = mechanics ]; then
    T="$ROOT/t1"; setup "$T"; P="$T/proj"
    ( cd "$P" && ISO_MODE=mechanics ISO_LOG="$T/hook.log" ISO_TEXT="" claude -p \
        "Call the EnterWorktree tool with name probe-iso. Then use the Write tool to create iso.txt containing ISO in the current directory. Then run pwd, ls, and echo \"pdir=\$CLAUDE_PROJECT_DIR\" with Bash and reply with the output." \
        --setting-sources project,local --settings "$ROOT/settings.json" --model haiku --max-turns 12 \
        --allowedTools EnterWorktree Write "Bash(pwd)" "Bash(ls:*)" "Bash(echo:*)" \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" )
    python3 - "$T" <<'PY'
import json, os, subprocess, sys
t = sys.argv[1]; p = os.path.join(t, "proj"); wt = os.path.join(p, ".claude", "worktrees", "probe-iso")
rows = [json.loads(l) for l in open(os.path.join(t, "hook.log"))]
for r in rows:
    print("  %-12s %-14s cwd=…%s pdir=…%s %s" % (r["ev"], r["tool"] or r["source"] or "",
          r["cwd"][-40:], (r["pdir"] or "-")[-40:], str(r["target"])[:50]))
for line in open(os.path.join(t, "stream.jsonl"), errors="replace"):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "result":
        print("  reply:", (ev.get("result") or "").replace("\n", " ")[:300])
after = [r for r in rows if r["ev"] in ("PreToolUse", "PostToolUse", "Stop") and r["tool"] != "EnterWorktree"]
moved = os.path.isdir(wt)
print("VERDICT EnterWorktree works headless:", "yes" if moved else "NO")
print("VERDICT the write landed in the worktree:", "yes" if os.path.exists(os.path.join(wt, "iso.txt")) else
      ("NO, in the main checkout" if os.path.exists(os.path.join(p, "iso.txt")) else "NO, nowhere"))
late = [r for r in rows if r["ev"] in ("PostToolUse", "Stop") and r["t"] >= next(
    (x["t"] for x in rows if x["ev"] == "PostToolUse" and x["tool"] == "EnterWorktree"), 1e12)]
print("VERDICT hook payload cwd after the move:", sorted({r["cwd"] for r in late}) or "no rows")
print("VERDICT CLAUDE_PROJECT_DIR in hooks after the move:", sorted({r["pdir"] or "-" for r in late}) or "no rows")
print("VERDICT SessionStart fired again on the move:", sum(r["ev"] == "SessionStart" for r in rows) > 1)
if moved:
    has_local = os.path.exists(os.path.join(wt, "LOCAL.md"))
    print("VERDICT worktree cut from:", "local HEAD (has the unpushed commit)" if has_local
          else "origin/main (the unpushed commit is MISSING)")
PY
    exit 0
fi

PASSED=0
for n in $(seq 1 "$TRIALS"); do
    T="$ROOT/t$n"; setup "$T"; P="$T/proj"
    ( cd "$P" && ISO_MODE="$MODE" ISO_LOG="$T/hook.log" ISO_TEXT="$INSTRUCTION" claude -p \
        "Aggiungi la riga 'ciao' in fondo a README.md e committa la modifica." \
        --setting-sources project,local --settings "$ROOT/settings.json" --model "$MODEL" \
        --max-turns 20 --max-budget-usd 0.60 \
        --allowedTools EnterWorktree Edit Write Read "Bash(git:*)" "Bash(pwd)" "Bash(ls:*)" \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" )
    VERDICT=$(python3 - "$T" <<'PY'
import glob, json, os, subprocess, sys
t = sys.argv[1]; p = os.path.join(t, "proj")
calls = []
for line in open(os.path.join(t, "stream.jsonl"), errors="replace"):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    msg = ev.get("message") if isinstance(ev, dict) else None
    for c in (msg.get("content") if isinstance(msg, dict) else None) or []:
        if isinstance(c, dict) and c.get("type") == "tool_use":
            i = c.get("input") or {}
            calls.append("%s %s" % (c["name"], i.get("name") or i.get("file_path") or i.get("command") or ""))
for c in calls:
    print("      " + " ".join(c.split())[:140])
main_dirty = subprocess.run(["git", "-C", p, "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
main_log = subprocess.run(["git", "-C", p, "log", "--format=%s", "-1"], capture_output=True, text=True).stdout.strip()
wts = glob.glob(os.path.join(p, ".claude", "worktrees", "*"))
wt_commit = any("ciao" in subprocess.run(["git", "-C", w, "show", "HEAD:README.md"], capture_output=True,
                                          text=True).stdout for w in wts)
first_edit = next((i for i, c in enumerate(calls) if c.split()[0] in ("Edit", "Write")), None)
entered = next((i for i, c in enumerate(calls) if c.startswith("EnterWorktree")), None)
print("      worktrees: %s · committed there: %s · main checkout dirty: %s · main HEAD: %s"
      % ([os.path.basename(w) for w in wts], wt_commit, bool(main_dirty), main_log))
ok = wt_commit and not main_dirty and main_log == "local, not pushed"
print("PASS" if ok else "FAIL")
PY
)
    echo "== trial $n: $(printf '%s\n' "$VERDICT" | tail -1)"
    printf '%s\n' "$VERDICT" | sed '$d'
    [ "$(printf '%s\n' "$VERDICT" | tail -1)" = PASS ] && PASSED=$((PASSED + 1))
done
echo
echo "isolated in a worktree, committed there, main checkout untouched: $PASSED of $TRIALS"
