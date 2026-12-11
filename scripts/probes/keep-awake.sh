#!/bin/bash
# remeasure: usd=0.05 args="hook" serial expect='guardian turn[\s\S]*guardian background[\s\S]*turn ended: released[\s\S]*live guardians for this probe\s+\(none\)'
# remeasure: usd=0.05 args="procs" serial expect='VERDICT no caffeinate child of claude seen\s+VERDICT Bash command is a direct child with shell-snapshots: yes'
# keep-awake.sh — the platform facts hooks/keep-awake.py rests on (§ 25).
#
#   bash scripts/probes/keep-awake.sh procs        # what claude runs while it works
#   bash scripts/probes/keep-awake.sh hook         # the shipped hook, end to end, headless
#   bash scripts/probes/keep-awake.sh sleeps [diary] [since]
#                                                  # did every "sleeping now" really sleep?
#   bash scripts/probes/keep-awake.sh lid          # manual: does a closed lid hold while working?
#
# procs  Runs one headless Haiku session that executes `sleep 20` with the Bash
#        tool, and watches the process table from outside meanwhile. Verdicts:
#        does claude hold its own `caffeinate`, with which arguments, and are
#        Bash tool commands direct children of claude carrying `shell-snapshots`
#        on their command line? The second fact is the whole criterion the hook
#        uses to tell "Claude's background work is still running".
# hook   The shipped hook on all five events, its state in a temporary directory,
#        a session that leaves `sleep 30` running in the background and ends its
#        turn. Prints the hook's diary: a turn guardian at the prompt, a
#        background guardian at Stop, and why it released.
# sleeps Reads the hook's diary and `pmset -g log`, and pairs every
#        "lid closed: sleeping now" with the Sleep entry that followed it. Free.
# lid    Prints the manual procedure for the one fact no script can produce:
#        closing the lid, which needs a person.
#
# procs and hook cost a cent or two of Haiku each. Nothing outside a temporary
# directory is written; the lid is never touched (the hook's lid is opt-in and
# the probe does not opt in).

set -uo pipefail

MODE="${1:-}"
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
HOOK="$HERE/hooks/keep-awake.py"
STATE="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/efficiency-keep-awake"

[ "$(uname)" = Darwin ] || { echo "macOS only: caffeinate, pmset and ioreg exist nowhere else" >&2; exit 2; }

D=""
cleanup() {
    [ -n "$D" ] || return
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$D" | tr '/._' '---')" "$D"
}
trap cleanup EXIT

need_claude() {
    command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
    claude --version
}

case "$MODE" in
procs)
    need_claude
    D=$(mktemp -d) || exit 2
    echo '{}' > "$D/settings.json"
    ( cd "$D" && exec claude -p "Run this exact Bash command and wait for it: sleep 20. Then reply: done" \
        --setting-sources project,local --model haiku --max-turns 4 --max-budget-usd 0.10 \
        --allowedTools Bash --settings "$D/settings.json" </dev/null >/dev/null 2>&1 ) &
    CLAUDE=$!
    CAF="" SNAP=""
    for _ in $(seq 1 60); do
        kill -0 "$CLAUDE" 2>/dev/null || break
        T=$(ps -Ao pid=,ppid=,command=)
        c=$(printf '%s\n' "$T" | awk -v p="$CLAUDE" '$2==p && $3 ~ /caffeinate$/' | head -1)
        s=$(printf '%s\n' "$T" | awk -v p="$CLAUDE" '$2==p && /shell-snapshots/' | head -1)
        [ -n "$c" ] && CAF="$c"
        [ -n "$s" ] && SNAP="$s"
        [ -n "$CAF" ] && [ -n "$SNAP" ] && break
        sleep 1
    done
    wait "$CLAUDE" 2>/dev/null
    echo "claude pid $CLAUDE ($(ps -o comm= -p "$CLAUDE" 2>/dev/null || echo exited))"
    if [ -n "$CAF" ]; then echo "VERDICT caffeinate held by claude: $(printf '%s' "$CAF" | cut -d' ' -f3-)"
    else echo "VERDICT no caffeinate child of claude seen"; fi
    if [ -n "$SNAP" ]; then echo "VERDICT Bash command is a direct child with shell-snapshots: yes"
    else echo "VERDICT no child of claude carried shell-snapshots — the hook's background criterion is BROKEN"; fi
    ;;
hook)
    need_claude
    D=$(mktemp -d) || exit 2
    H="python3 \\\"$HOOK\\\""
    ev() { printf '"%s":[{"hooks":[{"type":"command","command":"%s %s","timeout":10}]}]' "$1" "$H" "$2"; }
    printf '{"hooks":{%s,%s,%s,%s,%s}}' "$(ev UserPromptSubmit start)" "$(ev PostToolUse arm)" \
        "$(ev Stop stop)" "$(ev SessionStart sweep)" "$(ev SessionEnd end)" > "$D/settings.json"
    ( cd "$D" && EFFICIENCY_KEEP_AWAKE_DIR="$D/state" EFFICIENCY_KEEP_AWAKE_STEP=2 \
        claude -p "Use the Bash tool with run_in_background set to true to run: sleep 30. Do not wait for it. Then reply: done" \
        --setting-sources project,local --model haiku --max-turns 4 --max-budget-usd 0.10 \
        --allowedTools Bash --settings "$D/settings.json" </dev/null >/dev/null 2>&1 )
    echo "session ended; waiting 40 s for the background command and the guardian"
    sleep 40
    echo "── diary"
    cat "$D/state/log" 2>/dev/null || echo "(empty — the hook never ran)"
    echo "── live guardians for this probe"
    ps -Ao pid=,command= | grep -F "$HOOK guard" | grep -v grep || echo "(none)"
    ;;
sleeps)
    DIARY="${2:-$STATE/log}"
    SINCE="${3:-}"
    [ -f "$DIARY" ] || { echo "no diary at $DIARY" >&2; exit 2; }
    LOG=$(pmset -g log)
    grep -E "lid closed: sleeping now|coperchio chiuso: sospendo" "$DIARY" | while read -r day time _; do
        [ -n "$SINCE" ] && [[ "$day $time" < "$SINCE" ]] && continue
        t0=$(date -j -f "%Y-%m-%d %H:%M:%S" "$day $time" +%s)
        hit=$(printf '%s\n' "$LOG" | awk -v d="$day" '$1==d && $4=="Sleep"' | while read -r d2 t2 _ rest; do
            t=$(date -j -f "%Y-%m-%d %H:%M:%S" "$d2 $t2" +%s)
            [ $((t - t0)) -ge 0 ] && [ $((t - t0)) -le 30 ] && { echo "+$((t - t0))s $(printf '%s' "$rest" | cut -c1-90)"; break; }
        done)
        echo "$day $time  ${hit:-NO SLEEP within 30 s}"
    done
    ;;
lid)
    cat <<EOF
Manual — needs a person and the lid. Opt in first:
  echo '{"lid": true}' > "$STATE/config.json"   (and the sudoers rule from /efficiency:init)
1. In a Claude session, on battery, ask: "run sleep 600 in the foreground".
2. Note the time, close the lid for 3 minutes, open it.
3. Run:  pmset -g log | awk '\$1" "\$2 >= "<noted time>"' | grep -E ' (Sleep|Wake|DarkWake) '
   Holding = no Sleep entry until the task ended. Then read $STATE/log.
4. Close the lid again before the task ends, and leave it closed for a minute after:
   bash scripts/probes/keep-awake.sh sleeps   pairs the release with the Sleep that followed.
EOF
    ;;
*)
    sed -n '2,25p' "$0"; exit 2 ;;
esac
