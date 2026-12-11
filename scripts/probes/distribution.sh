#!/bin/bash
# remeasure: usd=0.05 serial expect='holds only the distribution: yes[\s\S]*injects the charter: yes[\s\S]*deployed its scripts: yes[\s\S]*skills load: yes'
# distribution.sh — does a plugin install and run from a tag on a distribution
# commit: a tree reduced to the shipped files, on no branch? (§ 29)
#
#   bash scripts/probes/distribution.sh
#
# Clones this repository into a temporary directory, makes the distribution
# commit of HEAD with scripts/lib/distribution.py, tags it, and installs it at
# PROJECT scope, in a throwaway project, from a local marketplace whose source
# is a file:// git url. Then one headless Haiku session with the developer's
# user settings shut out (--setting-sources project,local), so only this copy
# of the plugin is enabled. Everything is uninstalled and deleted on exit.
# About a cent.

set -uo pipefail
REPO="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "not inside a git checkout" >&2; exit 2; }
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
claude --version
D=$(mktemp -d) || exit 2
MKT=probe-dist-$$
cleanup() {
    (cd "$D/proj" 2>/dev/null && claude plugin uninstall "efficiency@$MKT" --scope project >/dev/null 2>&1)
    claude plugin marketplace remove "$MKT" >/dev/null 2>&1
    rm -rf "$HOME/.claude/plugins/cache/$MKT" "$D"
}
trap cleanup EXIT

git clone -q "$REPO" "$D/src" && cd "$D/src" || exit 2
SHA=$(python3 "$REPO/scripts/lib/distribution.py" make vprobe) || exit 2
git tag vprobe "$SHA"
mkdir -p "$D/mkt/.claude-plugin" "$D/proj/.efficiency"
printf '{"name":"%s","owner":{"name":"probe"},"plugins":[{"name":"efficiency","source":{"source":"url","url":"file://%s","ref":"vprobe"}}]}\n' \
    "$MKT" "$D/src" > "$D/mkt/.claude-plugin/marketplace.json"
cd "$D/proj" && git init -q && printf -- '---\ngate: ""\n---\n' > .efficiency/policy.md
claude plugin marketplace add "$D/mkt" --scope project >/dev/null 2>&1 || { echo "marketplace add failed" >&2; exit 1; }
claude plugin install "efficiency@$MKT" --scope project >/dev/null 2>&1 || { echo "install failed" >&2; exit 1; }

INSTALLED=$(ls -d "$HOME/.claude/plugins/cache/$MKT/efficiency/"*/ 2>/dev/null | head -1)
echo "  installed: $(ls -A "$INSTALLED" | grep -v '^.in_use$' | tr '\n' ' ')"
ls -A "$INSTALLED" | grep -qE '^(CLAUDE.md|docs|scripts|\.github|\.efficiency|\.claude)$' \
    && echo "VERDICT the installed copy holds only the distribution: NO" \
    || echo "VERDICT the installed copy holds only the distribution: yes"

OUT=$(claude -p --model haiku --setting-sources project,local --output-format json -- \
    "No tools. Line 1: does your context contain a section titled 'The autonomy charter'? yes or no. Line 2: the names of the available skills starting with 'efficiency:', comma-separated." 2>&1)
RESULT=$(printf '%s' "$OUT" | python3 -c "import json,sys;print(json.load(sys.stdin).get('result',''))" 2>/dev/null)
echo "  session said: $(printf '%s' "$RESULT" | tr '\n' ' | ')"
printf '%s' "$RESULT" | head -1 | grep -qiE 'yes|sì|si' \
    && echo "VERDICT the SessionStart hook injects the charter: yes" \
    || echo "VERDICT the SessionStart hook injects the charter: NO"
[ -f .efficiency/ship.py ] && echo "VERDICT the SessionStart hook deployed its scripts: yes" \
    || echo "VERDICT the SessionStart hook deployed its scripts: NO"
printf '%s' "$RESULT" | grep -q 'efficiency:lanes' && echo "VERDICT the skills load: yes" \
    || echo "VERDICT the skills load: NO"
