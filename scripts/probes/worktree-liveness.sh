#!/bin/bash
# remeasure: usd=0.05 expect='RESULT: a live session shows as a process'
# worktree-liveness.sh — can the queue tell that no session is left in a worktree? (§ 36)
#
#   bash scripts/probes/worktree-liveness.sh
#
# G-MOVED-SESSION-CLEANUP: a session that moved into a worktree and integrated
# leaves the worktree behind, and removing it under a session that is still
# there would pull its working directory away. The signal tried: a process
# whose current directory is inside the worktree (`lsof -a -d cwd`).
#
# One headless Haiku turn started in a throwaway worktree, asked to run
# `sleep 12`. While it runs, a process of `claude` must show with its cwd in the
# worktree; once it has exited, none may. About a cent of Haiku. Writes nothing
# outside its temporary directory except the transcript Claude Code keeps, which
# it removes.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v lsof    >/dev/null 2>&1 || { echo "lsof not on PATH" >&2; exit 2; }
command -v git     >/dev/null 2>&1 || { echo "git not on PATH" >&2; exit 2; }

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
WT="$ROOT/wt"
cleanup() {
    rm -rf "$HOME/.claude/projects/$(printf '%s' "$WT" | tr '/._' '---')"
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

git init -q "$ROOT/repo" && git -C "$ROOT/repo" -c user.email=p@x -c user.name=p commit -q --allow-empty -m init \
    && git -C "$ROOT/repo" worktree add -q "$WT" -b probe || { echo "could not make a worktree" >&2; exit 2; }

inside() {   # the commands of processes whose cwd is in the worktree, one per line
    lsof -a -d cwd -Fcn 2>/dev/null | awk -v w="$WT" '/^c/{c=substr($0,2)} /^n/{ if (index(substr($0,2), w)==1) print c }'
}

( cd "$WT" && claude -p --setting-sources project,local --model haiku --max-turns 4 --permission-mode bypassPermissions \
    "Run this one shell command and then reply 'done': sleep 12" >"$ROOT/out.txt" 2>&1 ) &
PID=$!
sleep 7
DURING=$(inside | sort -u | tr '\n' ' ')
wait "$PID"
AFTER=$(inside | sort -u | tr '\n' ' ')
echo "during the turn: [${DURING}]"
echo "after it ended:  [${AFTER}]"
if [ -n "$DURING" ] && [ -z "$AFTER" ]; then
    echo "RESULT: a live session shows as a process with its cwd in the worktree; a finished one leaves none"
    exit 0
fi
echo "RESULT: the signal does not separate a live session from a finished one" >&2
exit 1
