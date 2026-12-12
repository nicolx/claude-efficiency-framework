#!/bin/bash
# remeasure: usd=0.10 expect="VERDICT upgrade-watch held"
# upgrade-watch.sh — does a SessionStart hook in a project's own .claude/settings.json run, with
# CLAUDE_PROJECT_DIR set, in a headless session — and is what it prints reachable by the model?
#
#   bash scripts/probes/upgrade-watch.sh
#
# docs/verified-platform-behaviour.md § 42 rests on this. `scripts/lib/upgrade-watch.py` is run by
# a hook in this repository's committed `.claude/settings.json` (not in hooks/hooks.json, which is
# shipped and critical tier), so the whole mechanism depends on three things this measures:
#
#   fired     the hook ran at all, in a session started with `-p`
#   env       CLAUDE_PROJECT_DIR was the project, not the plugin and not the cwd of the shell
#   context   a line the hook prints on stdout reaches the model, so a session can be told what
#             was started on its behalf without a second channel
#
# A few cents of Haiku. Writes nothing outside its own temporary directory.

set -uo pipefail
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }

echo "claude: $(claude --version 2>/dev/null | head -1)"
T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
P="$T/proj"; mkdir -p "$P/.claude" || exit 2
( cd "$P" && git init -q )
TOKEN="UPGRADEWATCH-$RANDOM$RANDOM"

cat > "$P/hook.py" <<EOF
import os, sys
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen"), "w").write(os.environ.get("CLAUDE_PROJECT_DIR", "") + "\n")
print("[probe] the token is $TOKEN")
EOF
cat > "$P/.claude/settings.json" <<'EOF'
{ "hooks": { "SessionStart": [ { "hooks": [ { "type": "command",
  "command": "python3 \"$CLAUDE_PROJECT_DIR/hook.py\"", "timeout": 15 } ] } ] } }
EOF

OUT=$( cd "$P" && claude -p "What is the token in the [probe] line you were given at the start of this session? Reply with the token only." \
    --setting-sources project,local --model haiku --max-turns 3 --max-budget-usd 0.50 \
    --permission-mode bypassPermissions </dev/null 2>&1 )

fired=no; [ -f "$P/seen" ] && fired=yes
seen=$(cat "$P/seen" 2>/dev/null)
env=no
[ "$(cd "$P" && pwd -P)" = "$(cd "${seen:-/nonexistent}" 2>/dev/null && pwd -P)" ] && env=yes
context=no; printf '%s' "$OUT" | grep -q "$TOKEN" && context=yes

echo
echo "| claim | expected | observed |"
echo "|---|---|---|"
echo "| a project's SessionStart hook runs in a -p session | yes | $fired |"
echo "| CLAUDE_PROJECT_DIR is the project directory | yes | $env |"
echo "| a line the hook prints on stdout reaches the model | yes | $context |"
if [ "$fired" = yes ] && [ "$env" = yes ] && [ "$context" = yes ]; then
    echo "VERDICT upgrade-watch held"
else
    echo "VERDICT upgrade-watch CHANGED"
    printf '%s\n' "$OUT" | head -10
fi
