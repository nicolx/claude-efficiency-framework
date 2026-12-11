#!/bin/bash
# remeasure: usd=0.30 serial expect='marker-b: (delivered|absent)'
# session-messaging.sh — what SendMessage / ListAgents between local sessions do across
# worktrees, and whether a message reaches a session that is not running (§ 34).
#
#   bash scripts/probes/session-messaging.sh
#
# Three background Haiku sessions, each in its own worktree of THIS repository, opened the way a
# lane is (`claude --bg --worktree`, permission mode auto, from the main checkout — a throwaway
# directory is not a trusted workspace and a background session refuses it):
#   B and C  reply and finish, so they are not running when A writes
#   A        lists the sessions, then sends B and C each a request to create a marker file.
# Observed: A's ListAgents rows (are B and C visible; are sessions of other projects on the
# machine visible too?), the state of B and C before and after the send, whether the markers
# appear, whether either session was woken. A few cents of Haiku, a few minutes. The worktrees,
# branches and background sessions it makes are removed on exit.

set -uo pipefail
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

MAIN=$(cd "$(git rev-parse --git-common-dir)/.." && pwd -P)
ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
TAG="msgprobe$$"
ids=()
cleanup() {
    for i in "${ids[@]:-}"; do [ -n "$i" ] && claude stop "$i" >/dev/null 2>&1; done
    for n in a b c; do
        git -C "$MAIN" worktree remove -f "$MAIN/.claude/worktrees/$TAG-$n" >/dev/null 2>&1
        git -C "$MAIN" branch -D "worktree-$TAG-$n" >/dev/null 2>&1
    done
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

start() {  # $1 unused  $2 name  $3 prompt -> prints short id
    ( cd "$MAIN" && claude --bg --worktree "$2" --name "$2" --model haiku --permission-mode auto -- "$3" 2>&1 ) \
        | sed -n 's/.*backgrounded · \([0-9a-f]*\).*/\1/p' | head -1
}
state() {  # $1 name
    claude agents --json --all 2>/dev/null | python3 -c '
import json, sys
for a in json.load(sys.stdin):
    if a.get("name") == sys.argv[1]:
        print(a.get("state") or a.get("status"))' "$1"
}
waitdone() {  # $1 name
    for _ in $(seq 1 60); do
        s=$(state "$1"); case "$s" in done|stopped|idle) return 0 ;; esac; sleep 3
    done; return 1
}

B=$(start x "$TAG-b" "Reply with the single word: ready"); ids+=("$B")
C=$(start x "$TAG-c" "Reply with the single word: ready"); ids+=("$C")
waitdone "$TAG-b"; waitdone "$TAG-c"
echo "before: B=$(state "$TAG-b") C=$(state "$TAG-c")"

A=$(start x "$TAG-a" "Call ListAgents and write its output to $ROOT/listing.txt. Then call SendMessage to the session named $TAG-b with the message: create the file $ROOT/marker-b.txt containing b. Then call SendMessage to the session named $TAG-c with the message: create the file $ROOT/marker-c.txt containing c. Write each tool result to $ROOT/send-result.txt. Reply done."); ids+=("$A")
waitdone "$TAG-a"
sleep 45
echo "after:  B=$(state "$TAG-b") C=$(state "$TAG-c") A=$(state "$TAG-a")"
echo "--- listing seen by A"; cat "$ROOT/listing.txt" 2>/dev/null || echo "(none)"
echo "--- send results"; cat "$ROOT/send-result.txt" 2>/dev/null || echo "(none)"
for m in b c; do [ -f "$ROOT/marker-$m.txt" ] && echo "marker-$m: delivered and acted on" || echo "marker-$m: absent"; done
