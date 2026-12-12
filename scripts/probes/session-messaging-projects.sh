#!/bin/bash
# remeasure: usd=0.20 serial expect='busy-marker: (delivered|absent)'
# session-messaging-projects.sh — SendMessage between sessions of DIFFERENT projects, to a session
# that is busy and to one that is idle waiting for input (§ 44).
#
#   bash scripts/probes/session-messaging-projects.sh
#
# § 34 could not measure this: a background session (`--bg`) refuses a directory nobody trusted, so
# a throwaway project could not host one. `claude -p` skips the trust dialog, and a `-p` session is
# listed by `ListAgents` like any other, so the probe uses those:
#   two throwaway git repositories under a temp dir, P1 and P2, each with a session of its own
#   BUSY  in P1: runs `sleep` as a background command and ends its turn, then keeps its process
#         alive until the marker shows (it is told to create a file if a message asks it to)
#   IDLE  in P1: `-p --input-format stream-json` with stdin held open after its first turn — a
#         session that finished its turn and waits for the next input, as an interactive one does
#   SEND  in P2: ListAgents, then SendMessage to each by name; a marker file per receiver.
# Observed: whether the rows of P1's sessions show in P2's listing and in which state, the send
# result, and whether each marker appears (read, and acted on, with nobody typing). A few cents of
# Haiku, about two minutes. Everything it starts is stopped and removed on exit.

set -uo pipefail
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
TAG="xproj$$"
pids=()
cleanup() {
    # `exec claude` below makes each pid the session itself, so killing it ends the session
    for p in "${pids[@]:-}"; do [ -n "$p" ] && kill "$p" >/dev/null 2>&1; done
    exec 3>&- 2>/dev/null
    rm -rf "$ROOT"
}
trap cleanup EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

for p in p1 p2; do
    mkdir "$ROOT/$p" && git -C "$ROOT/$p" init -q && git -C "$ROOT/$p" commit -q --allow-empty -m init
done
ASK="If a message from another session asks you to create a file, create it exactly as asked."

# BUSY: a turn that is still running when the message arrives.
( cd "$ROOT/p1" && exec claude -p --setting-sources project,local --name "$TAG-busy" --model haiku --permission-mode auto \
    "Start the shell command 'sleep 80' in the background, then wait for it to finish. $ASK" \
    > "$ROOT/busy.out" 2>&1 ) &
pids+=($!)

# IDLE: one turn, then stdin stays open and nothing more is typed.
mkfifo "$ROOT/in"
( cd "$ROOT/p1" && exec claude -p --setting-sources project,local --name "$TAG-idle" --model haiku --permission-mode auto \
    --input-format stream-json --output-format stream-json --verbose < "$ROOT/in" \
    > "$ROOT/idle.out" 2>&1 ) &
pids+=($!)
exec 3> "$ROOT/in"
printf '%s\n' '{"type":"user","message":{"role":"user","content":"Reply with the single word: ready. '"$ASK"'"}}' >&3
for _ in $(seq 1 40); do grep -q '"type":"result"' "$ROOT/idle.out" 2>/dev/null && break; sleep 2; done
grep -q '"type":"result"' "$ROOT/idle.out" 2>/dev/null && echo "idle session finished its first turn" || echo "idle session never finished its turn"
sleep 5

( cd "$ROOT/p2" && claude -p --setting-sources project,local --model haiku --permission-mode auto \
    "Call ListAgents and write its output verbatim to $ROOT/listing.txt. Then call SendMessage to the session named $TAG-busy with the message: create the file $ROOT/marker-busy.txt containing busy. Then call SendMessage to the session named $TAG-idle with the message: create the file $ROOT/marker-idle.txt containing idle. Write each tool result verbatim to $ROOT/send-result.txt. Reply done." \
    > "$ROOT/send.out" 2>&1 )
for _ in $(seq 1 30); do [ -f "$ROOT/marker-busy.txt" ] && [ -f "$ROOT/marker-idle.txt" ] && break; sleep 3; done

echo "--- rows of P1's sessions as P2 saw them"; grep -E "$TAG" "$ROOT/listing.txt" 2>/dev/null || echo "(not listed)"
echo "--- send results"; cat "$ROOT/send-result.txt" 2>/dev/null || echo "(none)"
for m in busy idle; do [ -f "$ROOT/marker-$m.txt" ] && echo "$m-marker: delivered" || echo "$m-marker: absent"; done
