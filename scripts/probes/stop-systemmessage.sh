#!/bin/bash
# remeasure: usd=0.05 expect='hook runs: [1-9]'
# stop-systemmessage.sh — what a Stop hook's `systemMessage` does when it does not block (§ 34).
#
#   bash scripts/probes/stop-systemmessage.sh
#
# One headless Haiku turn, a Stop hook that prints {"systemMessage": "..."} and nothing else (no
# `decision`). Observed in the stream-json output: where the message appears, whether the model is
# woken (a second assistant turn after the Stop) and how many times the hook ran. How the message
# is *rendered* in the interactive UI («Stop says: ...») cannot be seen headless: that part stays a
# manual observation and is recorded as one. A cent of Haiku. Writes only to its temporary directory.

set -uo pipefail
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
DIR=$(mktemp -d) || exit 2
trap 'rm -rf "$DIR"' EXIT
echo "claude: $(claude --version 2>/dev/null | head -1)"

cat > "$DIR/hook.py" <<'PY'
import json, os, sys
json.load(sys.stdin)
with open(os.path.join(os.path.dirname(__file__), "count"), "a") as f:
    f.write("x")
print(json.dumps({"systemMessage": "PROBE-SYSTEM-MESSAGE 3 decisions taken without you"}))
PY
python3 - "$DIR" <<'PY'
import json, sys
d = sys.argv[1]
json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3 %s/hook.py" % d, "timeout": 10}]}]}},
          open(d + "/settings.json", "w"))
PY
( cd "$DIR" && claude -p "Reply with the single word: ok" --model haiku --setting-sources project,local \
    --settings "$DIR/settings.json" --output-format stream-json --verbose --max-turns 3 </dev/null > "$DIR/out.jsonl" 2> "$DIR/err" )
echo "hook runs: $(wc -c < "$DIR/count" | tr -d ' ')"
python3 - "$DIR/out.jsonl" <<'PY'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip().startswith("{")]
assistant = [i for i, r in enumerate(rows) if r.get("type") == "assistant"]
print("assistant turns:", len(assistant))
for i, r in enumerate(rows):
    s = json.dumps(r)
    if "PROBE-SYSTEM-MESSAGE" in s:
        print("row %d: type=%s subtype=%s hook_event=%s%s" % (
            i, r.get("type"), r.get("subtype"), r.get("hook_event"),
            " (after the last assistant turn)" if i > assistant[-1] else ""))
print("result:", next((r.get("result") for r in rows if r.get("type") == "result"), None))
PY
