#!/bin/bash
# remeasure: usd=0.05 args="transcript" expect='VERDICT the last action of a running lane is readable from its transcript: yes'
# observer.sh — what the observer can rely on to watch background lanes (G-OBSERVER, § 39)
#
#   bash scripts/probes/observer.sh transcript   # a running --bg lane: where its transcript is, can it be tailed
#   bash scripts/probes/observer.sh notify       # a desktop notification raised with no terminal
#
# transcript: starts a throwaway `claude --bg --worktree probe-observer` lane of THIS repository
#   (run it from a checkout Claude Code already trusts), asks it for a shell command that takes a
#   few seconds, and while it is busy finds its transcript at ~/.claude/projects/<folder>/<session>.jsonl
#   from `claude agents --json` alone, then reads the last tool call off the end of the file. About
#   five cents of Haiku. The lane, its worktree, branch and transcript are removed on exit.
# notify: raises one notification the way the framework would — osascript on macOS, notify-send on
#   Linux — from a process with no controlling terminal, and prints the exit code. Whether it was
#   *drawn* cannot be asserted headlessly: a person has to see the banner. It shows one, titled
#   "efficiency probe". Costs nothing.
#
# The status line's multi-line rendering is § 12 (scripts/probes/statusline.sh) and is not repeated.

set -uo pipefail
MODE="${1:-}"

case "$MODE" in
transcript)
    for c in claude git python3; do command -v $c >/dev/null 2>&1 || { echo "$c not on PATH" >&2; exit 2; }; done
    REPO="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
    W="$REPO/.claude/worktrees/probe-observer"
    ID=""
    cleanup() {
        [ -n "$ID" ] && { claude stop "$ID" >/dev/null 2>&1; claude rm "$ID" >/dev/null 2>&1; }
        git -C "$REPO" worktree remove -f -f "$W" 2>/dev/null; git -C "$REPO" branch -D worktree-probe-observer >/dev/null 2>&1
        rm -rf "$HOME/.claude/projects/$(printf '%s' "$W" | tr '/._' '---')"
    }
    trap cleanup EXIT
    echo "claude: $(claude --version 2>/dev/null | head -1)"
    ID=$(cd "$REPO" && claude --bg --worktree probe-observer --model haiku --setting-sources project,local \
        --permission-mode acceptEdits --allowedTools "Bash" \
        -- "Run this one shell command, then reply done: sleep 25" 2>&1 | sed -n 's/.*backgrounded · //p')
    [ -n "$ID" ] || { echo "VERDICT could not start a background lane" >&2; exit 1; }
    SEEN=""; WHERE=""
    for _ in $(seq 1 30); do
        ROW=$(claude agents --json --all | python3 -c "
import json, sys
for a in json.load(sys.stdin):
    if a.get('id') == '$ID':
        print(a.get('sessionId') or '', a.get('cwd') or '', a.get('status') or '', a.get('state') or '')")
        read -r SID CWD STATUS STATE <<<"$ROW"
        if [ -n "$SID" ] && [ -n "$CWD" ]; then
            # the folder name Claude Code gives a project: every non-alphanumeric character becomes a dash
            T="$HOME/.claude/projects/$(printf '%s' "$CWD" | sed 's/[^A-Za-z0-9]/-/g')/$SID.jsonl"
            if [ -f "$T" ]; then
                WHERE="$T"
                LAST=$(python3 - "$T" <<'PY'
import json, os, sys
f = sys.argv[1]
size = os.path.getsize(f)
with open(f, "rb") as fh:                       # the end of the file only: it is never read whole
    fh.seek(max(0, size - 65536))
    tail = fh.read().decode("utf-8", "replace").splitlines()
last = ""
for line in tail:
    try:
        r = json.loads(line)
    except ValueError:
        continue
    m = r.get("message")
    if r.get("type") == "assistant" and isinstance(m, dict):
        for b in m.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                last = "%s %s" % (b.get("name"), json.dumps(b.get("input"))[:80])
print(last)
PY
)
                if [ -n "$LAST" ] && [ "$STATE" != "idle" ] && [ "$STATUS" != "idle" ]; then SEEN="$LAST (status=$STATUS)"; break; fi
            fi
        fi
        sleep 1
    done
    echo "transcript: ${WHERE:-not found}"
    echo "last action while busy: ${SEEN:-none seen}"
    [ -n "$WHERE" ] && echo "VERDICT the transcript of a --bg lane is at ~/.claude/projects/<cwd, non-alphanumerics as dashes>/<sessionId>.jsonl: yes" \
        || echo "VERDICT the transcript of a --bg lane is at ~/.claude/projects/<cwd, non-alphanumerics as dashes>/<sessionId>.jsonl: NO"
    [ -n "$SEEN" ] && echo "VERDICT the last action of a running lane is readable from its transcript: yes" \
        || echo "VERDICT the last action of a running lane is readable from its transcript: NO"
    ;;
notify)
    case "$(uname -s)" in
    Darwin) CMD=(osascript -e 'on run argv' -e 'display notification (item 2 of argv) with title (item 1 of argv)' -e 'end run' "efficiency probe" "efficiency observer probe") ;;
    Linux)  command -v notify-send >/dev/null 2>&1 || { echo "VERDICT no notifier on this Linux (notify-send)"; exit 1; }
            CMD=(notify-send "efficiency probe" "efficiency observer probe") ;;
    *) echo "VERDICT no notifier known for $(uname -s)"; exit 1 ;;
    esac
    # No controlling terminal, no stdin: the way a hook or a detached queue runner calls it.
    OUT=$(python3 - "${CMD[@]}" <<'PY'
import subprocess, sys
p = subprocess.run(sys.argv[1:], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                   start_new_session=True, timeout=15)
print(p.returncode, (p.stdout + p.stderr).strip())
PY
)
    echo "notifier ${CMD[0]}, no terminal: exit ${OUT%% *} ${OUT#* }"
    [ "${OUT%% *}" = "0" ] && echo "VERDICT a notification can be raised with no terminal (exit 0; a person must see the banner): yes" \
        || echo "VERDICT a notification can be raised with no terminal (exit 0; a person must see the banner): NO"
    ;;
*)
    END=$(grep -n '^# The status line' "$0" | head -1 | cut -d: -f1)
    sed -n "2,${END}p" "$0"; exit 2 ;;
esac
