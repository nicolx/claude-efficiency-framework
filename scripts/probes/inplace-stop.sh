#!/bin/bash
# remeasure: usd=0.05 expect='verdict: LANDED'
# inplace-stop.sh — does in-place work registered for a session land after that session's turn ends?
#
# In-place delivery rests on two platform behaviours, measured here end to end:
#   1. the `session_id` a Stop hook receives is the session's own id, the one its
#      registry is filed under (here fixed in advance with --session-id);
#   2. a process the Stop hook detaches (ship.detach) outlives the session's exit:
#      the headless session returns, and the delivery it started still commits and pushes.
# § 45 measured detaching from PostToolUse and SessionEnd only; this is the Stop case.
#
#   bash scripts/probes/inplace-stop.sh
#
# Costs a cent or two of Haiku and under a minute. Writes nothing outside its temporary
# directory. The Stop hook is passed with --settings, as stop-cap.sh explains.

set -uo pipefail

command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

HOOKS="$(cd "$(dirname "$0")/../../hooks" && pwd)"
DIR=$(mktemp -d) || exit 2
trap 'rm -rf "$DIR"' EXIT
SID=$(python3 -c 'import uuid; print(uuid.uuid4())')

git init -q --bare -b main "$DIR/remote.git"
git init -q -b main "$DIR/repo"
cd "$DIR/repo" || exit 2
mkdir -p .efficiency notes
printf -- '---\ngate: "false"\nqueue:\n  gate_skip: ["notes/**"]\n---\n' > .efficiency/policy.md
echo one > app.txt
git add -A && git -c user.name=p -c user.email=p@x commit -qm init
git remote add origin "$DIR/remote.git"
git push -q origin main

# The session's in-place work, registered under the id it will be started with.
echo "probe note" > notes/probe.md
python3 - "$HOOKS" "$DIR/repo" "$SID" <<'PY'
import os, sys
sys.path.insert(0, sys.argv[1])
import lanes
os.makedirs(lanes.inplace_dir(sys.argv[2]), exist_ok=True)
lanes.write(lanes.inplace_registry(sys.argv[2], sys.argv[3]),
            {"session": sys.argv[3], "files": {"notes/probe.md": {"since": 0, "by": "probe"}}, "attempts": 0})
PY

python3 - "$DIR" "$HOOKS" <<'PY'
import json, os, sys
d, hooks = sys.argv[1], sys.argv[2]
json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "timeout": 10,
                                          "command": 'python3 "%s/integrate.py" --hook stop' % hooks}]}]}},
          open(os.path.join(d, "settings.json"), "w"))
PY

OUT=$(claude -p "Reply with the single word: ok" --setting-sources project,local --model haiku \
        --session-id "$SID" --max-turns 2 --max-budget-usd 0.20 \
        --permission-mode dontAsk --settings "$DIR/settings.json" </dev/null 2>&1)
echo "the session exited: $(printf '%s' "$OUT" | tail -1)"

for _ in $(seq 1 60); do
    git --git-dir "$DIR/remote.git" ls-tree -r --name-only main | grep -qx notes/probe.md && break
    sleep 0.5
done
BODY=$(git --git-dir "$DIR/remote.git" log -1 --format=%B main 2>/dev/null)
if git --git-dir "$DIR/remote.git" ls-tree -r --name-only main | grep -qx notes/probe.md \
        && printf '%s' "$BODY" | grep -q "Claude-Session: $SID"; then
    echo "verdict: LANDED — the Stop hook saw the session's own id, and the delivery it detached"
    echo "         committed and pushed after the session exited."
elif [ -f "$(git rev-parse --path-format=absolute --git-common-dir)/efficiency/inplace/$SID.json" ]; then
    echo "verdict: NOT STARTED — the registry is still there: the Stop hook did not fire, or saw"
    echo "         another session id, or its detached child died with the session."
else
    echo "verdict: UNEXPECTED — the registry is gone but nothing landed on the remote."
    echo "$BODY"
fi
