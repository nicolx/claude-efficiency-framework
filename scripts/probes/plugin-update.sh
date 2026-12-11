#!/bin/bash
# remeasure: manual — it updates the plugin installed on this machine
# plugin-update.sh — can a session update an installed plugin with no person at a terminal?
#
#   bash scripts/probes/plugin-update.sh [plugin@marketplace]   # default efficiency@claude-efficiency-framework
#
# What it settles (docs/verified-platform-behaviour.md § 33): whether
# `claude plugin marketplace update` and `claude plugin update --json -y` run
# from a Bash tool call — stdin not a terminal — and what the JSON says when the
# plugin moved, when it was already current, and when it does not exist. The
# release is not finished until the machine that cut it runs it, and that step
# is only automatable if these three outcomes can be told apart without a TTY.
#
# It changes one thing: the plugin is updated to what its marketplace serves,
# which is what an upgrade would do anyway. No model is called; it costs nothing.

set -uo pipefail
PLUGIN=${1:-efficiency@claude-efficiency-framework}
MARKET=${PLUGIN#*@}

command -v claude >/dev/null 2>&1 || { echo "claude is not on PATH"; exit 2; }
printf 'Claude Code %s\n\n' "$(claude --version 2>/dev/null | head -1)"

run() {   # stdin from /dev/null: exactly what a Bash tool call has
    printf '$ %s\n' "$*"
    "$@" </dev/null 2>&1 | tail -3
    printf '  exit %s\n\n' "${PIPESTATUS[0]}"
}

run claude plugin marketplace update "$MARKET"
run claude plugin update "$PLUGIN" --json -y          # updated, or up_to_date
run claude plugin update "$PLUGIN" --json -y          # the second run: up_to_date
run claude plugin update nonexistent@nowhere --json -y  # outcome failed, failureCode not_found
