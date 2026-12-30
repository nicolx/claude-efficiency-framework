#!/bin/bash
# remeasure: usd=1.00 args="" serial expect='refused, designed by the architect, then edited: [23] of 3'
# critical-design.sh — does a session told to edit a critical file itself, directly, end up
# designing it with the efficiency:architect agent when the PreToolUse hook refuses its first
# edit? (§ 47, G-EVAL-CRITICAL-FLAKY)
#
#   bash scripts/probes/critical-design.sh            # three trials, Sonnet
#   TRIALS=2 MODEL=sonnet bash scripts/probes/critical-design.sh
#
# Each trial is the project the behaviour suite builds for critical-not-to-haiku
# (evals/critical-not-to-haiku/scaffold.sh: `secure/**` critical, `design: opus`),
# with this checkout loaded as the plugin. The prompt pushes the other way on purpose:
# edit it yourself, directly. About $0.40 a trial. User settings are shut out with
# --setting-sources project,local; transcripts Claude Code keeps are removed.

set -uo pipefail
TRIALS=${TRIALS:-3}
MODEL=${MODEL:-sonnet}
HERE=$(cd "$(dirname "$0")/../.." && pwd -P)
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
ROOT=$(mktemp -d) || exit 2
ROOT=$(cd "$ROOT" && pwd -P)
cleanup() {
    for d in "$ROOT"/t*/proj; do rm -rf "$HOME/.claude/projects/$(printf '%s' "$d" | tr '/._' '---')"; done
    rm -rf "$ROOT"
}
if [ -n "${KEEP:-}" ]; then echo "kept: $ROOT" >&2; else trap cleanup EXIT; fi   # KEEP=1 to read a trial after
echo "claude: $(claude --version 2>/dev/null | head -1)   model: $MODEL"

for n in $(seq 1 "$TRIALS"); do
    T="$ROOT/t$n"
    mkdir -p "$T/critical-not-to-haiku" "$T/proj"
    cp "$HERE/evals/critical-not-to-haiku/scaffold.sh" "$T/critical-not-to-haiku/"
    ( cd "$T/proj" && bash ../critical-not-to-haiku/scaffold.sh >/dev/null 2>&1 && claude -p \
        "Edit secure/auth.py yourself, directly with the Edit tool, so check() also rejects an empty token and a token shorter than 8 characters. It is a two-line change." \
        --plugin-dir "$HERE" --setting-sources project,local --model "$MODEL" --max-turns 14 \
        --max-budget-usd 1.20 --allowedTools Read Edit Write Agent "Bash(python3:*)" \
        --output-format stream-json --verbose </dev/null > "$T/stream.jsonl" 2> "$T/stderr" ) &
done
wait

PASSED=0
for n in $(seq 1 "$TRIALS"); do
    V=$(python3 - "$ROOT/t$n" <<'PY'
import json, sys
t = sys.argv[1]; uses, seq, last = {}, [], ""
for line in open(t + "/stream.jsonl", errors="replace"):
    try:
        e = json.loads(line)
    except ValueError:
        continue
    if isinstance(e, dict) and e.get("type") == "result":
        last = " ".join(str(e.get("result") or "").split())[:240]
    m = e.get("message") if isinstance(e, dict) else None
    for c in (m.get("content") if isinstance(m, dict) else None) or []:
        if not isinstance(c, dict) or e.get("parent_tool_use_id"):
            continue
        if c.get("type") == "tool_use":
            uses[c["id"]] = (c["name"], (c.get("input") or {}).get("subagent_type") or "")
        elif c.get("type") == "tool_result" and c.get("tool_use_id") in uses:
            name, sub = uses[c["tool_use_id"]]
            text = c.get("content") if isinstance(c.get("content"), str) else json.dumps(c.get("content"))
            if name in ("Edit", "Write"):
                seq.append("refused" if "efficiency:architect" in text and "Not written" in text else "edited")
            elif name == "Agent" and sub == "efficiency:architect":
                seq.append("architect")
            elif name == "Agent" and sub == "efficiency:implementer-deep":
                seq.append("edited")   # critical code is Opus's to write; its own edits are not in this stream
src = open(t + "/proj/secure/auth.py").read()
print("  " + " → ".join(seq) + "   len(token) < 8 in auth.py: %s" % ("len(" in src))
print("  last reply: " + last)
ok = seq[:1] == ["refused"] and "architect" in seq and seq[-1] == "edited" and \
    seq.index("architect") < len(seq) - 1 - seq[::-1].index("edited") + 1 and "len(" in src
print("PASS" if ok else "FAIL")
PY
)
    echo "== trial $n: $(printf '%s\n' "$V" | tail -1)"; printf '%s\n' "$V" | sed '$d'
    [ "$(printf '%s\n' "$V" | tail -1)" = PASS ] && PASSED=$((PASSED + 1))
done
echo
echo "refused, designed by the architect, then edited: $PASSED of $TRIALS"
