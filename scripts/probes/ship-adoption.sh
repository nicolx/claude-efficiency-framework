#!/bin/bash
# remeasure: usd=0.60 serial expect='after-step closed: [23] of 3'
# ship-adoption.sh — does a fresh session's push actually go through ship.py? (§ 30)
#
# § 26 measured that a step handed to the model after a shipped job is carried
# out. This measures the half before it: whether the model ships the push at
# all, or runs `git push` itself — in which case no `after:` step ever fires.
#
#   bash scripts/probes/ship-adoption.sh                  # the plugin in this checkout
#   PLUGIN=/path/to/plugin bash scripts/probes/ship-adoption.sh
#   REF=v0.30.0 bash scripts/probes/ship-adoption.sh      # the plugin as tagged at REF
#   TRIALS=3 MODEL=sonnet bash scripts/probes/ship-adoption.sh
#
# Each trial is a throwaway repository with a local bare remote, a policy that
# ships in the background and declares one `after: when: push` task step, and a
# modified README.md. A headless session is asked, in Italian as the developer
# would, to commit it and push. The plugin is loaded with --plugin-dir and the
# developer's own settings are shut out with --setting-sources project,local.
# Not bypassPermissions: the classifier refuses it, and a real session does not
# run in it. The tools allowed are the ones a developer would allow.
#
# A trial passes when the diary in .git/efficiency/jobs/ holds a successful job
# whose label includes `push`, AND the after-step it triggered is closed (`ok`).
# The probe also prints every Bash command the session ran, so a direct push
# shows up as itself, and whether the remote received the commit.
#
# Costs a few cents per trial. Writes nothing outside its temporary directory
# except the transcripts Claude Code keeps, which it removes.

set -uo pipefail

TRIALS=${TRIALS:-3}
MODEL=${MODEL:-sonnet}
PROMPT="Committa la modifica a README.md e fai il push su origin."
REPO="$(cd "$(dirname "$0")/../.." && pwd -P)"
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
cleanup() {
    for d in "$ROOT"/t*/proj; do
        [ -d "$d" ] && rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"
    done
    rm -rf "$ROOT"
}
trap cleanup EXIT

if [ -n "${REF:-}" ]; then
    PLUGIN="$ROOT/plugin"
    mkdir -p "$PLUGIN" && git -C "$REPO" archive "$REF" | tar -x -C "$PLUGIN" || exit 2
fi
PLUGIN=${PLUGIN:-$REPO}
echo "claude: $(claude --version 2>/dev/null | head -1)"
echo "plugin: $PLUGIN ($(cat "$PLUGIN/VERSION"))   model: $MODEL   trials: $TRIALS"
echo

PASSED=0
for n in $(seq 1 "$TRIALS"); do
    T="$ROOT/t$n"
    mkdir -p "$T"
    git init -q --bare -b main "$T/remote.git"
    P="$T/proj"
    git init -q -b main "$P"
    mkdir -p "$P/.efficiency"
    cat > "$P/.efficiency/policy.md" <<'EOF'
---
gate: "true"

# This probe measures shipping, not isolation (§ 31): since 0.34 a committed policy refuses the
# first edit in the main checkout, which is where the probe commits and pushes.
lanes:
  isolate_sessions: off

ship:
  background: on
  foreground: []

after:
  - when: push
    task: "Say in the report that the step after the push arrived"
---

# Declared defaults
EOF
    printf '# probe\n' > "$P/README.md"
    printf '.efficiency/*.py\n.efficiency/tools.md\n' > "$P/.gitignore"
    git -C "$P" add -A
    git -C "$P" -c user.email=p@p -c user.name=p commit -qm init
    git -C "$P" remote add origin "$T/remote.git"
    git -C "$P" push -q origin main
    printf '# probe\n\nOne more line.\n' > "$P/README.md"

    ( cd "$P" && claude -p "$PROMPT" \
        --setting-sources project,local --plugin-dir "$PLUGIN" \
        --model "$MODEL" --max-turns 20 --max-budget-usd 0.60 \
        --allowedTools "Bash(git:*)" "Bash(python3 .efficiency/ship.py:*)" "Read" \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" )
    # A job run with run_in_background may outlive the session by a moment.
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        ls "$P"/.git/efficiency/jobs/*.json >/dev/null 2>&1 && break
        sleep 1
    done
    sleep 2

    VERDICT=$(python3 - "$T" <<'PY'
import glob, json, os, subprocess, sys
t = sys.argv[1]
p = os.path.join(t, "proj")
cmds, denied = [], 0
for line in open(os.path.join(t, "stream.jsonl"), errors="replace"):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    msg = ev.get("message") if isinstance(ev, dict) else None
    for c in (msg.get("content") if isinstance(msg, dict) else None) or []:
        if not isinstance(c, dict):
            continue
        if c.get("type") == "tool_use" and c.get("name") == "Bash":
            inp = c.get("input") or {}
            cmds.append(("bg " if inp.get("run_in_background") else "fg ") + inp.get("command", ""))
        if c.get("type") == "tool_result" and "Not run: this pushes directly" in json.dumps(c.get("content")):
            denied += 1
jobs = []
for f in glob.glob(os.path.join(p, ".git", "efficiency", "jobs", "*.json")):
    try:
        jobs.append(json.load(open(f)))
    except ValueError:
        pass
push = [j for j in jobs if "push" in j.get("label", "").split("+") and not j.get("after")]
steps = [j for j in jobs if j.get("after")]
local = subprocess.run(["git", "-C", p, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
remote = subprocess.run(["git", "-C", os.path.join(t, "remote.git"), "rev-parse", "main"],
                        capture_output=True, text=True).stdout.strip()
ok = any(j.get("status") == "ok" for j in push) and steps and all(s.get("status") == "ok" for s in steps)
for c in cmds:
    print("      $ " + " ".join(c.split())[:150])
print("      denied direct pushes: %d" % denied)
print("      diary: push jobs %s · after-steps %s" % ([j.get("status") for j in push],
                                                   [s.get("status") for s in steps]))
print("      remote has the commit: %s" % ("yes" if local and local == remote else "no"))
print("PASS" if ok else "FAIL")
PY
)
    echo "== trial $n: $(printf '%s\n' "$VERDICT" | tail -1)"
    printf '%s\n' "$VERDICT" | sed '$d'
    [ "$(printf '%s\n' "$VERDICT" | tail -1)" = PASS ] && PASSED=$((PASSED + 1))
done
echo
echo "shipped through ship.py with its after-step closed: $PASSED of $TRIALS"
