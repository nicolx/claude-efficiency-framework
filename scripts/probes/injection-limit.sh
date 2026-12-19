#!/bin/bash
# remeasure: usd=0.05 expect='VERDICT whole at 10000 characters: yes\s+VERDICT cut at 10400 characters: yes\s+VERDICT the cut leaves a preview of about 2 KB: yes\s+VERDICT the limit counts characters, not bytes: yes\s+VERDICT two hooks of 9800 characters each both arrive whole: yes'
# injection-limit.sh — how much of a SessionStart `additionalContext` reaches the model (§ 43).
#
#   bash scripts/probes/injection-limit.sh
#
# Costs a few cents of Haiku: four one-turn sessions, run together, in a throwaway plugin (removed on
# exit) whose SessionStart hook prints N numbered lines (`MARK-0001 …`) and nothing else. The session
# is asked, with no tools, for the highest MARK number it can see; the answer says where the text was
# cut. Tools are off, so a session cannot open the file the harness persists the rest to: what it
# reports is what the context holds.
#
# What it settles, because the charter was split to fit it (docs/verified-platform-behaviour.md § 43):
#   * up to 10,000 characters arrive whole; above that the harness persists the output to a file and
#     shows about 2,000 characters of it, with a path;
#   * the unit is characters, not bytes: 9,800 characters of 3-byte text (19.5 KB) arrive whole;
#   * the limit is per hook, not for the event: two SessionStart hooks of 9,800 characters each (19,600
#     together) both arrive whole — which is why the policy is injected by a hook of its own.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
echo "claude: $(claude --version 2>/dev/null | head -1)"

DIR=$(mktemp -d) || exit 2
trap 'rm -rf "$DIR"' EXIT
mkdir -p "$DIR/plugin/.claude-plugin" "$DIR/plugin/hooks" "$DIR/work"
echo '{"name":"injection-limit-probe","version":"0.0.1","description":"probe"}' > "$DIR/plugin/.claude-plugin/plugin.json"
cat > "$DIR/plugin/hooks/hooks.json" <<'JSON'
{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"python3 ${CLAUDE_PLUGIN_ROOT}/hooks/fill.py MARK"}]},
                          {"hooks":[{"type":"command","command":"python3 ${CLAUDE_PLUGIN_ROOT}/hooks/fill.py SECOND"}]}]}}
JSON
cat > "$DIR/plugin/hooks/fill.py" <<'PY'
import json, os, sys
prefix = sys.argv[1]
if prefix == "SECOND" and not os.environ.get("PROBE_SECOND"):   # the second hook is silent unless asked
    sys.exit(0)
n = int(os.environ["PROBE_SECOND"] if prefix == "SECOND" else os.environ["PROBE_CHARS"])
filler = "—— " * 10 if os.environ.get("PROBE_WIDE") else "filler " * 5   # 3-byte or 1-byte characters
out, i = "", 0
while len(out) < n:
    i += 1
    out += "%s-%04d %s\n" % (prefix, i, filler.strip())
print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": out[:n]}}))
PY

ask() {   # name, chars, wide, [second hook's chars], [question]
    ( cd "$DIR/work" && PROBE_CHARS="$2" PROBE_WIDE="$3" PROBE_SECOND="${4:-}" claude -p --plugin-dir "$DIR/plugin" --model haiku \
        --tools "" --max-turns 2 --output-format text --setting-sources project,local \
        "${5:-With no tool: the highest MARK-NNNN number visible in your session-start context. Answer with that one token.}" \
        < /dev/null > "$DIR/$1.out" 2>&1 )
}
ask whole 10000 "" &
ask cut 10400 "" &
ask wide 9800 1 &
ask two 9800 "" 9800 "With no tool: the highest MARK-NNNN number and the highest SECOND-NNNN number visible in your session-start context. Answer with those two tokens." &
wait

python3 - "$DIR" <<'PY'
import re, sys
d = sys.argv[1]
def top(name, prefix="MARK"):
    found = [int(x) for x in re.findall(prefix + r"-(\d+)", open("%s/%s.out" % (d, name)).read())]
    return max(found) if found else 0
whole, cut, wide = top("whole"), top("cut"), top("wide")
LINE = len("MARK-0001 filler filler filler filler filler\n")        # 44 characters
WIDE = len("MARK-0001 " + "—— " * 9 + "——\n")      # 41 characters
print("highest MARK seen: whole=%d cut=%d wide=%d" % (whole, cut, wide))
print("VERDICT whole at 10000 characters:", "yes" if whole >= 10000 // LINE - 2 else "NO")
print("VERDICT cut at 10400 characters:", "yes" if 0 < cut < 10400 // LINE - 20 else "NO")
print("VERDICT the cut leaves a preview of about 2 KB:",
      "yes" if 1700 <= cut * LINE <= 2400 else "NO (%d characters)" % (cut * LINE))
print("VERDICT the limit counts characters, not bytes:", "yes" if wide >= 9800 // WIDE - 2 else "NO")
two_a, two_b = top("two"), top("two", "SECOND")
print("highest seen with two hooks of 9800: MARK=%d SECOND=%d" % (two_a, two_b))
SECOND_LINE = LINE + 2                                               # "SECOND-" is two longer than "MARK-"
# A cut would leave ~2,000 characters, about line 45; a model reading 180 numbered lines sometimes
# answers a few short of the last, so "whole" here is within 5% of it.
print("VERDICT two hooks of 9800 characters each both arrive whole:",
      "yes" if two_a >= 0.95 * 9800 // LINE and two_b >= 0.95 * 9800 // SECOND_LINE else "NO")
PY
