#!/bin/bash
# remeasure: usd=0.05 serial expect='VERDICT /clear after an update runs: v?\d[\s\S]*VERDICT --resume after an update runs: v?\d'
# plugin-hot-reload.sh — once a plugin is updated, which version do the hooks of a session that was
# already open run: at /clear, at /compact, and when the session is resumed? (§ 33)
#
#   bash scripts/probes/plugin-hot-reload.sh
#
# A throwaway plugin `hotprobe` whose only hook is SessionStart, writing "<version> <source>
# <plugin root>" to a log. v1 is installed at PROJECT scope in a throwaway project from a local
# marketplace (a file:// git url, as distribution.sh does), and a headless Haiku session is opened
# with stream-json input, so it stays alive between messages. While it is open, v2 is published and
# `claude plugin update` installs it. Then the same session is sent `/clear`, a prompt, `/compact`,
# and closed; then resumed with `--resume`. The log says which version answered each event.
# User settings are shut out (--setting-sources project,local), so only this plugin loads.
# About a cent; everything is uninstalled and deleted on exit.

set -uo pipefail
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
claude --version
D=$(mktemp -d) || exit 2
MKT=probe-hot-$$
LOG="$D/hooks.log"
SPID=
cleanup() {
    [ -n "$SPID" ] && kill "$SPID" 2>/dev/null
    exec 3>&- 2>/dev/null
    (cd "$D/proj" 2>/dev/null && claude plugin uninstall "hotprobe@$MKT" --scope project >/dev/null 2>&1)
    claude plugin marketplace remove "$MKT" >/dev/null 2>&1
    rm -rf "$HOME/.claude/plugins/cache/$MKT" "$D"
}
trap cleanup EXIT

publish() {   # publish <version>: the plugin at that version, tagged, and the catalogue pointing at it
    local v=$1
    mkdir -p "$D/src/.claude-plugin" "$D/src/hooks"
    printf '{"name":"hotprobe","version":"%s","description":"probe"}\n' "$v" > "$D/src/.claude-plugin/plugin.json"
    cat > "$D/src/hooks/log.py" <<EOF
import json, os, sys
p = json.load(sys.stdin)
with open(os.environ["HOTPROBE_LOG"], "a") as fh:
    fh.write("$v %s %s\n" % (p.get("source"), os.environ.get("CLAUDE_PLUGIN_ROOT", "-")))
EOF
    printf '{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"python3 ${CLAUDE_PLUGIN_ROOT}/hooks/log.py"}]}]}}\n' \
        > "$D/src/hooks/hooks.json"
    (cd "$D/src" && git add -A && git commit -qm "v$v" && git tag "v$v")
    printf '{"name":"%s","owner":{"name":"probe"},"plugins":[{"name":"hotprobe","version":"%s","source":{"source":"url","url":"file://%s","ref":"v%s"}}]}\n' \
        "$MKT" "$v" "$D/src" "$v" > "$D/mkt/.claude-plugin/marketplace.json"
}

mkdir -p "$D/src" "$D/mkt/.claude-plugin" "$D/proj"
(cd "$D/src" && git init -q)
publish 0.0.1
cd "$D/proj" && git init -q
claude plugin marketplace add "$D/mkt" --scope project >/dev/null 2>&1 || { echo "marketplace add failed" >&2; exit 1; }
claude plugin install "hotprobe@$MKT" --scope project >/dev/null 2>&1 || { echo "install failed" >&2; exit 1; }

say() {   # one user message on the open session's stdin
    python3 -c 'import json,sys;print(json.dumps({"type":"user","message":{"role":"user","content":sys.argv[1]}}))' "$1" >&3
}
wait_results() {   # wait until the stream holds at least N result lines
    local n=$1 i
    for i in $(seq 1 120); do
        [ "$(grep -c '"type":"result"' "$D/stream.jsonl" 2>/dev/null)" -ge "$n" ] && return 0
        sleep 1
    done
    echo "  (timed out waiting for result $n)"
}
logged() { tr '\n' '|' < "$LOG" 2>/dev/null; }

mkfifo "$D/in"
HOTPROBE_LOG="$LOG" claude -p --model haiku --setting-sources project,local \
    --input-format stream-json --output-format stream-json --verbose \
    < "$D/in" > "$D/stream.jsonl" 2> "$D/stderr" &
SPID=$!
exec 3> "$D/in"
say "Reply with the single word: one."
wait_results 1
echo "  after start:    $(logged)"

publish 0.0.2
claude plugin marketplace update "$MKT" </dev/null >/dev/null 2>&1
echo "  update: $(claude plugin update "hotprobe@$MKT" --scope project --json -y </dev/null 2>&1 | tail -1)"

say "/clear"
wait_results 2
say "Reply with the single word: two."
wait_results 3
echo "  after /clear:   $(logged)"
say "/compact"
wait_results 4
echo "  after /compact: $(logged)"
SID=$(python3 -c '
import json,sys
ids=[]
for l in open(sys.argv[1]):
    try: ids.append(json.loads(l).get("session_id"))
    except ValueError: pass
print([i for i in ids if i][-1])' "$D/stream.jsonl" 2>/dev/null)
exec 3>&-
# A stream-json session does not end when its stdin closes (measured here): give it a moment, then end it.
for i in $(seq 1 15); do kill -0 "$SPID" 2>/dev/null || break; sleep 1; done
kill "$SPID" 2>/dev/null; wait "$SPID" 2>/dev/null; SPID=

HOTPROBE_LOG="$LOG" claude -p --model haiku --setting-sources project,local --resume "$SID" \
    "Reply with the single word: three." </dev/null >/dev/null 2>&1
echo "  after resume:   $(logged)"
echo
echo "  log:"; sed 's/^/    /' "$LOG" 2>/dev/null

verdict() {   # verdict <label> <source>: the version of the last line logged for that source
    local v
    v=$(awk -v s="$2" '$2==s {v=$1} END {print v}' "$LOG" 2>/dev/null)
    echo "VERDICT $1 runs: ${v:-no SessionStart}"
}
verdict "startup" startup
verdict "/clear after an update" clear
verdict "/compact after an update" compact
verdict "--resume after an update" resume
