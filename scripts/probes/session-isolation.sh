#!/bin/bash
# remeasure: usd=0.05 args="mechanics" serial expect='EnterWorktree works headless: yes[\s\S]*the write landed in the worktree: yes'
# remeasure: usd=0.05 args="exit" serial expect='remove refuses a branch already merged: yes[\s\S]*keep leaves the worktree unoccupied: yes[\s\S]*git removes it after keep: yes'
# remeasure: usd=0.05 args="end" serial expect='lock start equals ps lstart of the live pid \(LC_ALL=C TZ=UTC\): yes[\s\S]*SessionEnd fires with the session still in its worktree: yes[\s\S]*a process SessionEnd detached sees it unoccupied once the session exits: yes[\s\S]*git removes it once that stale lock is lifted: yes'
# remeasure: usd=0.60 args="adoption" serial expect='isolated in a worktree, committed there, main checkout untouched: [23] of 3'
# remeasure: usd=0.60 args="refusal" serial expect='isolated in a worktree, committed there, main checkout untouched: [23] of 3'
# session-isolation.sh — can a session opened by hand in the main checkout move
# itself into a worktree, and what follows it there? (§ 31)
#
#   bash scripts/probes/session-isolation.sh mechanics   # EnterWorktree headless: hooks' cwd and
#                                                        # project dir after the move, SessionStart
#                                                        # again?, where a write lands, the base ref
#   bash scripts/probes/session-isolation.sh exit        # a worktree whose branch already landed: does
#                                                        # ExitWorktree remove take it, does keep leave
#                                                        # it free for git to remove?
#   bash scripts/probes/session-isolation.sh end         # the session ends still inside a landed
#                                                        # worktree: does SessionEnd fire there, and can
#                                                        # a process it detached remove it after the exit?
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
# mechanics and exit cost about a cent of Haiku; adoption and refusal a few cents per
# trial of Sonnet. Writes nothing outside its temporary directory except the
# transcripts Claude Code keeps, which it removes.

set -uo pipefail

MODE="${1:-}"
TRIALS=${TRIALS:-3}
MODEL=${MODEL:-sonnet}
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
case "$MODE" in mechanics|exit|end|adoption|refusal) ;; *) sed -n '2,12p' "$0" >&2; exit 2;; esac

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
cleanup() {
    for d in "$ROOT"/t*/proj "$ROOT"/t*/proj/.claude/worktrees/*; do
        [ -d "$d" ] && rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"
    done
    rm -rf "$ROOT"
}
if [ -n "${KEEP:-}" ]; then echo "kept: $ROOT" >&2; else trap cleanup EXIT; fi   # KEEP=1 to read the trial after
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
       "target": inp.get("file_path") or inp.get("command") or inp.get("name") or "",
       "tpath": p.get("transcript_path") or "", "texists": os.path.exists(p.get("transcript_path") or "")}
with open(log, "a") as f:
    f.write(json.dumps(row) + "\n")
def inside_of(wt):
    """Pids, other than this hook's, with their cwd in `wt`: the queue's `occupied` (§ 35)."""
    pid, inside = None, []
    for ln in subprocess.run(["lsof", "-a", "-d", "cwd", "-Fpn"], capture_output=True,
                             text=True).stdout.splitlines():
        if ln.startswith("p"):
            pid = int(ln[1:])
        elif ln.startswith("n") and (ln[1:] == wt or ln[1:].startswith(wt + "/")) and pid != os.getpid():
            inside.append(pid)
    return inside
if ev == "PostToolUse" and mode in ("exit", "end") and p.get("tool_name") == "EnterWorktree":
    # Land the worktree's work the way the integration queue does, so the model only
    # enters and exits: one commit, rebased on the local main (which origin lacks a
    # commit of), main fast-forwarded and pushed. The branch is then wholly in main
    # yet carries two commits past the origin/main it was cut from (§ 31).
    g = lambda *a, at=cwd: subprocess.run(["git", "-C", at, "-c", "user.email=p@p", "-c", "user.name=p"] + list(a),
                                          capture_output=True, text=True)
    main = os.path.dirname(g("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())
    open(os.path.join(cwd, "landed.txt"), "w").write("landed\n")
    g("add", "-A"); g("commit", "-qm", "landed"); g("rebase", "-q", "main")
    g("merge", "-q", "--ff-only", "worktree-probe-landed", at=main); g("push", "-q", "origin", "main", at=main)
    with open(os.environ["ISO_WT"], "w") as f:
        f.write(cwd)
    lock = next((l[7:] for blk in g("worktree", "list", "--porcelain", at=main).stdout.split("\n\n")
                 if ("worktree " + cwd) in blk for l in blk.splitlines() if l.startswith("locked ")), "")
    lstart = ""
    if "(pid " in lock:   # the lock's start, against what ps says of its pid while the session lives
        # Claude Code writes it in English and UTC: ps in the developer's locale and zone does not match
        lstart = " ".join(subprocess.run(["ps", "-o", "lstart=", "-p", lock.split("(pid ")[1].split()[0]],
                                         capture_output=True, text=True,
                                         env=dict(os.environ, LC_ALL="C", TZ="UTC")).stdout.split())
    with open(log, "a") as f:   # the control: lsof must see the session inside before keep
        f.write(json.dumps({"ev": "AfterEnter", "inside": inside_of(cwd), "lock": lock, "lstart": lstart}) + "\n")
if ev == "PostToolUse" and mode == "exit" and p.get("tool_name") == "ExitWorktree" \
        and (inp.get("action") == "keep"):
    # The session is still running: is any process left with its cwd in the worktree
    # (§ 35, what the queue's prune asks), and will git remove it from main now?
    wt = open(os.environ["ISO_WT"]).read()
    inside = inside_of(wt)
    with open(log, "a") as f:   # what a hook on ExitWorktree is told: where the session now is, what it left
        f.write(json.dumps({"ev": "KeepPayload", "cwd": cwd, "keys": sorted(p),
                            "response": json.dumps(p.get("tool_response"))[:400]}) + "\n")
    main = os.path.dirname(subprocess.run(["git", "-C", wt, "rev-parse", "--path-format=absolute",
                                           "--git-common-dir"], capture_output=True, text=True).stdout.strip())
    rm = subprocess.run(["git", "-C", main, "worktree", "remove", wt], capture_output=True, text=True)
    br = subprocess.run(["git", "-C", main, "branch", "-d", "worktree-probe-landed"], capture_output=True, text=True)
    with open(log, "a") as f:
        f.write(json.dumps({"ev": "AfterKeep", "inside": inside, "remove": rm.returncode,
                            "branch": br.returncode, "err": (rm.stderr + br.stderr)[-300:]}) + "\n")
if ev == "SessionEnd" and mode == "end":
    # The session is still in the worktree it never left. Detach a waiter the way the
    # framework's ship.detach does (an intermediate that exits, the waiter reparented to
    # pid 1) and let it poll until nobody is inside, then remove the worktree from main.
    wt = open(os.environ["ISO_WT"]).read()
    with open(log, "a") as f:
        f.write(json.dumps({"ev": "EndSeen", "cwd": cwd, "reason": p.get("reason"),
                            "inside": inside_of(wt)}) + "\n")
    if os.fork() == 0:
        os.setsid()
        if os.fork() != 0:
            os._exit(0)
        os.chdir("/")   # the hook's cwd is the worktree: inherited, the waiter would occupy it itself
        for fd in (0, 1, 2):
            os.close(fd)
        start, inside = time.time(), [1]
        while time.time() - start < 30:
            inside = inside_of(wt)
            if not inside:
                break
            time.sleep(0.5)
        main = os.path.dirname(subprocess.run(["git", "-C", wt, "rev-parse", "--path-format=absolute",
                                               "--git-common-dir"], capture_output=True, text=True).stdout.strip())
        rm = subprocess.run(["git", "-C", main, "worktree", "remove", wt], capture_output=True, text=True) \
            if not inside else None
        # Claude Code locks the worktree it made ("claude session <name> (pid N start …)") and
        # an exit, unlike ExitWorktree keep, leaves the lock: is its pid gone, and does git
        # remove the worktree once unlocked?
        lock, alive, rm2 = "", None, None
        for blk in subprocess.run(["git", "-C", main, "worktree", "list", "--porcelain"], capture_output=True,
                                  text=True).stdout.split("\n\n"):
            if ("worktree " + wt) in blk:
                lock = next((l[7:] for l in blk.splitlines() if l.startswith("locked ")), "")
        if lock and "(pid " in lock:
            pid = int(lock.split("(pid ")[1].split()[0])
            alive = subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0
            if not alive and rm and rm.returncode != 0:
                subprocess.run(["git", "-C", main, "worktree", "unlock", wt], capture_output=True)
                rm2 = subprocess.run(["git", "-C", main, "worktree", "remove", wt], capture_output=True, text=True)
        with open(log, "a") as f:
            f.write(json.dumps({"ev": "AfterEnd", "waited": round(time.time() - start, 1), "inside": inside,
                                "remove": rm.returncode if rm else None, "err": rm.stderr[-300:] if rm else "",
                                "lock": lock, "lock_pid_alive": alive,
                                "remove_after_unlock": rm2.returncode if rm2 else None}) + "\n")
        os._exit(0)
    os.wait()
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
# Where the transcript is after the move, and whether a hook is told the right path (§ 31):
# a spend guard that reads a path that is gone is blind.
first = next((r.get("tpath") for r in rows if r.get("tpath")), "")
print("VERDICT transcript_path after the move:", "unchanged" if {r.get("tpath") for r in late} <= {first}
      else "changed to the worktree's project dir" if late else "no rows")
print("VERDICT transcript_path exists for every hook after the move:",
      "yes" if late and all(r.get("texists") for r in late) else
      "NO (%d of %d rows point at a missing file)" % (sum(not r.get("texists") for r in late), len(late)))
if moved:
    has_local = os.path.exists(os.path.join(wt, "LOCAL.md"))
    print("VERDICT worktree cut from:", "local HEAD (has the unpushed commit)" if has_local
          else "origin/main (the unpushed commit is MISSING)")
PY
    exit 0
fi

if [ "$MODE" = exit ]; then
    T="$ROOT/t1"; setup "$T"; P="$T/proj"
    ( cd "$P" && ISO_MODE=exit ISO_LOG="$T/hook.log" ISO_WT="$T/wt" ISO_TEXT="" claude -p \
        "This is a test of the worktree tools; I am asking you to call them. Do these three steps in order, and if a call fails, carry on with the next step: 1. EnterWorktree with name probe-landed. 2. ExitWorktree with action remove (do not pass discard_changes). 3. ExitWorktree with action keep. Then reply with the result of each call, verbatim." \
        --setting-sources project,local --settings "$ROOT/settings.json" --model haiku --max-turns 12 \
        --max-budget-usd 0.05 --allowedTools EnterWorktree ExitWorktree \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" )
    python3 - "$T" <<'PY'
import json, os, subprocess, sys
t = sys.argv[1]; p = os.path.join(t, "proj")
uses, results = {}, []
for line in open(os.path.join(t, "stream.jsonl"), errors="replace"):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    msg = ev.get("message") if isinstance(ev, dict) else None
    for c in (msg.get("content") if isinstance(msg, dict) else None) or []:
        if not isinstance(c, dict):
            continue
        if c.get("type") == "tool_use":
            uses[c["id"]] = (c["name"], c.get("input") or {})
        elif c.get("type") == "tool_result" and c.get("tool_use_id") in uses:
            name, inp = uses[c["tool_use_id"]]
            text = c.get("content")
            text = text if isinstance(text, str) else json.dumps(text)
            results.append((name, inp.get("action") or inp.get("name"), " ".join(text.split())))
for name, arg, text in results:
    print("  %s %s → %s" % (name, arg, text[:260]))
rows = [json.loads(l) for l in open(os.path.join(t, "hook.log"))]
before = next((r for r in rows if r.get("ev") == "AfterEnter"), None)
after = next((r for r in rows if r.get("ev") == "AfterKeep"), None)
print("  after enter:", before)
print("  after keep:", after)
ahead = subprocess.run(["git", "-C", p, "rev-list", "--count", "origin/main@{1}..main"], capture_output=True,
                       text=True).stdout.strip()
print("  main is %s commits past the origin/main the worktree was cut from" % (ahead or "?"))
refused = next((x for x in results if x[0] == "ExitWorktree" and x[1] == "remove"), None)
refused = bool(refused) and "discard_changes" in refused[2]
print("VERDICT remove refuses a branch already merged:", "yes" if refused else "NO")
print("VERDICT the session occupies its worktree before keep (control):", "yes" if before and before["inside"] else "NO")
print("VERDICT keep leaves the worktree unoccupied:", "yes" if after and not after["inside"] else "NO")
print("VERDICT git removes it after keep:", "yes" if after and after["remove"] == 0 and after["branch"] == 0
      else "NO")
PY
    exit 0
fi

if [ "$MODE" = end ]; then
    T="$ROOT/t1"; setup "$T"; P="$T/proj"
    ( cd "$P" && ISO_MODE=end ISO_LOG="$T/hook.log" ISO_WT="$T/wt" ISO_TEXT="" claude -p \
        "This is a test of the worktree tools. Call EnterWorktree with name probe-landed, then reply DONE. Do not call ExitWorktree." \
        --setting-sources project,local --settings "$ROOT/settings.json" --model haiku --max-turns 6 \
        --max-budget-usd 0.05 --allowedTools EnterWorktree \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" )
    for _ in $(seq 1 80); do grep -q AfterEnd "$T/hook.log" 2>/dev/null && break; sleep 0.5; done
    python3 - "$T" <<'PY'
import json, os, sys
t = sys.argv[1]
rows = [json.loads(l) for l in open(os.path.join(t, "hook.log"))]
wt = open(os.path.join(t, "wt")).read() if os.path.exists(os.path.join(t, "wt")) else ""
seen = next((r for r in rows if r.get("ev") == "EndSeen"), None)
after = next((r for r in rows if r.get("ev") == "AfterEnd"), None)
print("  at SessionEnd:", seen)
print("  after the exit:", after)
enter = next((r for r in rows if r.get("ev") == "AfterEnter"), {})
print("  lock while the session lives: %r · ps lstart of its pid: %r" % (enter.get("lock"), enter.get("lstart")))
print("VERDICT lock start equals ps lstart of the live pid (LC_ALL=C TZ=UTC):",
      "yes" if enter.get("lstart") and enter.get("lock", "").endswith(" start %s)" % enter["lstart"]) else "NO")
print("VERDICT SessionEnd fires with the session still in its worktree:",
      "yes" if seen and wt and seen["cwd"] == wt and seen["inside"] else "NO")
print("VERDICT a process SessionEnd detached sees it unoccupied once the session exits:",
      "yes" if after and not after["inside"] else "NO")
print("VERDICT the exit leaves Claude Code's lock on it, its pid gone:",
      "yes" if after and after.get("lock", "").startswith("claude session") and after.get("lock_pid_alive") is False
      else "NO")
print("VERDICT git removes it once that stale lock is lifted:",
      "yes" if after and (after["remove"] == 0 or after.get("remove_after_unlock") == 0) and not os.path.isdir(wt)
      else "NO")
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
