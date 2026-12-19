#!/bin/bash
# install-local.sh — bring the plugin installed on this machine up to the version just released.
#
#   bash scripts/install-local.sh
#
# A release is not finished while the machine that cut it still runs the
# previous one: the developer's next session would load the old hooks and the
# old charter. So this runs after release.sh, as the next `after: when:
# integrate` step in .efficiency/policy.md, and nobody types `/plugin update`.
# Measured in docs/verified-platform-behaviour.md § 33: the update runs with no
# terminal, and its --json result tells updated, up to date and failed apart.
#
# Quiet no-op when there is nothing to do: claude not installed here (CI), the
# plugin not installed here, or already at VERSION. Exit 1 only when an update
# was due and did not land on VERSION. Sessions already open keep the old
# version until they are resumed — `/clear` and `/compact` still run the old
# hooks (§ 54); that is the platform's, and is said, not hidden.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

command -v claude >/dev/null 2>&1 || { echo "claude is not on PATH here — nothing to install"; exit 0; }

VERSION=$(cat VERSION) || exit 2
ID=$(python3 -c '
import json
p = json.load(open(".claude-plugin/plugin.json"))["name"]
m = json.load(open(".claude-plugin/marketplace.json"))["name"]
print("%s@%s" % (p, m))') || exit 2
MARKET=${ID#*@}

installed() {
    claude plugin list --json </dev/null 2>/dev/null | python3 -c '
import json, sys
want = sys.argv[1]
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for p in (data if isinstance(data, list) else data.get("plugins", [])):
    if p.get("id") == want:
        print(p.get("version") or "")
        break' "$ID"
}

HAVE=$(installed)
if [ -z "$HAVE" ]; then
    printf '%s is not installed on this machine — nothing to update\n' "$ID"
    exit 0
fi
if [ "$HAVE" = "$VERSION" ]; then
    printf '%s is already at %s here\n' "$ID" "$VERSION"
    exit 0
fi

claude plugin marketplace update "$MARKET" </dev/null >/dev/null 2>&1 \
    || { printf 'could not refresh the marketplace %s\n' "$MARKET" >&2; exit 1; }
RESULT=$(claude plugin update "$ID" --json -y </dev/null 2>/dev/null | grep '^{' | tail -1)
NEW=$(printf '%s' "$RESULT" | python3 -c '
import json, sys
try:
    r = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
print(r.get("newVersion") or "" if r.get("outcome") == "ok" else "")')

if [ "$NEW" != "$VERSION" ]; then
    printf 'updating %s did not land on %s (now %s): %s\n' "$ID" "$VERSION" "${NEW:-?}" "$RESULT" >&2
    exit 1
fi
printf '%s updated here from %s to %s. Sessions already open run %s until resumed: `claude --resume` loads %s and keeps the conversation; /clear and /compact do not.\n' \
    "$ID" "$HAVE" "$VERSION" "$HAVE" "$VERSION"
