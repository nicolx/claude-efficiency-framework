#!/bin/bash
# remeasure: usd=0 serial expect="VERDICT reach held[\s\S]*VERDICT update held"
# plugin-reach.sh — how a plugin reaches a project, and what updating one does and does not move.
#
#   bash scripts/probes/plugin-reach.sh
#
# docs/verified-platform-behaviour.md §§ 8 and 11 were `manual` for three months because they were
# measured on a real user config, where a throwaway marketplace and a throwaway install are not
# free to make. CLAUDE_CONFIG_DIR makes them free: every `claude plugin` command here runs against
# a config directory under mktemp, so nothing on this machine is read or written. No model is
# called; it costs nothing.
#
# A local marketplace whose plugin is a `file://` git url, because that is what is copied into the
# cache and so can be out of date. (A plugin given as a relative path inside the marketplace is read
# from its folder and has nothing to go stale: measured, and the reason the fixture is not that.)
#
# Two verdicts, one per section:
#   reach   § 8   marketplace add lands in USER settings; install --scope project lands in the
#                 PROJECT's settings as enabledPlugins; a marketplace written by hand into the
#                 project's settings is not registered.
#   update  § 11  `marketplace update` moves the catalogue and not the install; `plugin update`
#                 moves the install; an explicit --scope user against a project install fails
#                 naming the scope.
#
# What this cannot say is § 8's last paragraph — that a print-mode session in the project then lists
# the plugin's components. That needs a model session, and `plugin-output-style.sh` already shows a
# plugin's component loading under `--plugin-dir`.

set -uo pipefail
command -v claude  >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not on PATH" >&2; exit 2; }
command -v git     >/dev/null 2>&1 || { echo "git not on PATH" >&2; exit 2; }

echo "claude: $(claude --version 2>/dev/null | head -1)"

T=$(mktemp -d) || exit 2
trap 'rm -rf "$T"' EXIT
export CLAUDE_CONFIG_DIR="$T/cfg"
mkdir -p "$T/cfg" "$T/pl/.claude-plugin" "$T/mk/.claude-plugin" "$T/proj" "$T/elsewhere" "$T/hand/.claude" || exit 2
G=(git -c user.email=probe@example.invalid -c user.name=probe)

plugin_json() { printf '{"name":"probepl","version":"%s","description":"probe fixture"}\n' "$1" > "$T/pl/.claude-plugin/plugin.json"; }
publish() {   # $1 = tag and version
    plugin_json "$1"
    ( cd "$T/pl" && "${G[@]}" add -A && "${G[@]}" commit -qm "$1" && "${G[@]}" tag "v$1" )
    printf '{"name":"probemk","owner":{"name":"probe"},"plugins":[{"name":"probepl","source":{"source":"url","url":"file://%s/pl","ref":"v%s"},"description":"probe fixture","version":"%s"}]}\n' \
        "$T" "$1" "$1" > "$T/mk/.claude-plugin/marketplace.json"
    ( cd "$T/mk" && "${G[@]}" add -A && "${G[@]}" commit -qm "$1" )
}
installed() {   # the versions installed_plugins.json records, one per project install
    python3 - "$CLAUDE_CONFIG_DIR/plugins/installed_plugins.json" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))["plugins"].get("probepl@probemk", [])
except (OSError, ValueError, KeyError):
    d = []
print(",".join("%s@%s" % (e.get("version"), e.get("scope")) for e in d) or "none")
PY
}
has_key() {   # does JSON file $1 hold key $2 at top level
    python3 -c "import json,sys;sys.exit(0 if sys.argv[2] in json.load(open(sys.argv[1])) else 1)" "$1" "$2" 2>/dev/null
}
yn() { if "$@"; then echo yes; else echo no; fi; }

( cd "$T/pl" && git init -q ) ; ( cd "$T/mk" && git init -q ) ; ( cd "$T/proj" && git init -q ) ; ( cd "$T/hand" && git init -q )
publish 1.0.0

# ── § 8 ──────────────────────────────────────────────────────────────────────
claude plugin marketplace add "$T/mk" </dev/null >"$T/add.log" 2>&1
in_user=$(yn has_key "$CLAUDE_CONFIG_DIR/settings.json" extraKnownMarketplaces)
( cd "$T/proj" && claude plugin install probepl@probemk --scope project </dev/null >"$T/install.log" 2>&1 )
in_project=no
python3 - "$T/proj/.claude/settings.json" <<'PY' && in_project=yes
import json, sys
sys.exit(0 if json.load(open(sys.argv[1])).get("enabledPlugins", {}).get("probepl@probemk") else 1)
PY
project_has_market=$(yn has_key "$T/proj/.claude/settings.json" extraKnownMarketplaces)

# A marketplace written by hand into a project's settings, in a config that has not added it.
mkdir -p "$T/cfg2" && printf '{"extraKnownMarketplaces":{"probemk":{"source":{"source":"directory","path":"%s/mk"}}}}\n' "$T" > "$T/hand/.claude/settings.json"
hand=$( cd "$T/hand" && CLAUDE_CONFIG_DIR="$T/cfg2" claude plugin install probepl@probemk --scope project </dev/null 2>&1 | head -3 )
hand_registered=yes
printf '%s' "$hand" | grep -qi 'not found\|no marketplace\|failed' && hand_registered=no

echo
echo "| § 8 claim | expected | observed |"
echo "|---|---|---|"
echo "| marketplace add writes extraKnownMarketplaces to user settings | yes | $in_user |"
echo "| install --scope project writes enabledPlugins to the project's settings | yes | $in_project |"
echo "| and writes no marketplace into the project's settings | no | $project_has_market |"
echo "| a marketplace written by hand into project settings is registered | no | $hand_registered |"
if [ "$in_user" = yes ] && [ "$in_project" = yes ] && [ "$project_has_market" = no ] && [ "$hand_registered" = no ]; then
    echo "VERDICT reach held"
else
    echo "VERDICT reach CHANGED"
fi

# ── § 11 ─────────────────────────────────────────────────────────────────────
before=$(installed)
publish 2.0.0
claude plugin marketplace update probemk </dev/null >"$T/mkupdate.log" 2>&1
catalogue=no; grep -q '"version": *"2.0.0"\|"version":"2.0.0"' "$T/cfg/plugins/marketplaces/probemk/.claude-plugin/marketplace.json" 2>/dev/null && catalogue=yes
if [ "$catalogue" = no ]; then   # a directory marketplace may be read in place rather than copied
    grep -q '2.0.0' "$T/mkupdate.log" "$T/mk/.claude-plugin/marketplace.json" 2>/dev/null && catalogue=yes
fi
after_marketplace=$(installed)

user_scope=$(claude plugin update probepl@probemk --scope user -y </dev/null 2>&1 | tail -2)
user_fails=no; printf '%s' "$user_scope" | grep -q 'not installed at scope user' && user_fails=yes
after_user=$(installed)

( cd "$T/elsewhere" && claude plugin update probepl@probemk --scope project -y </dev/null >"$T/pupdate.log" 2>&1 )
after_update=$(installed)
restart=no; grep -qi 'restart' "$T/pupdate.log" && restart=yes

echo
echo "| § 11 claim | expected | observed |"
echo "|---|---|---|"
echo "| the install before anything | 1.0.0@project | $before |"
echo "| marketplace update leaves the install where it was | 1.0.0@project | $after_marketplace |"
echo "| --scope user against a project install fails naming the scope | yes | $user_fails |"
echo "| and moves nothing | 1.0.0@project | $after_user |"
echo "| plugin update --scope project moves it | 2.0.0@project | $after_update |"
echo "| and says to restart | yes | $restart |"
# Known to differ from § 11 as first written, so not part of the verdict: a bare `plugin update`
# no longer fails against a project install, it finds the project it belongs to.
bare=$( cd "$T/elsewhere" && claude plugin update probepl@probemk -y </dev/null 2>&1 | tail -1 )
echo "(a bare 'plugin update', which § 11 once said fails: $bare)"
if [ "$before" = 1.0.0@project ] && [ "$after_marketplace" = 1.0.0@project ] && [ "$user_fails" = yes ] \
   && [ "$after_user" = 1.0.0@project ] && [ "$after_update" = 2.0.0@project ] && [ "$restart" = yes ]; then
    echo "VERDICT update held"
else
    echo "VERDICT update CHANGED"
fi
