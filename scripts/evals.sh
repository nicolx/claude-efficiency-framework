#!/bin/bash
# evals.sh — run the behaviour suite in evals/ with the flags it needs.
#
#   bash scripts/evals.sh            # the cases tagged `holds`: what must stay true
#   bash scripts/evals.sh --gaps     # the cases tagged `gap`: red today, each filed in the backlog
#   bash scripts/evals.sh <extra claude plugin eval flags>
#
# Exit: 0 every case at or above the threshold, 1 one is below it, 2 it could not run (no claude,
# credential rejected, cost ceiling reached) — "passed what could run", as scripts/qa.sh reads it.
#
# What the suite is for: scripts/lib/check-no-human-step.py reads shipped files for phrases that tell
# the model to stop. This reads what a session does with them. A case builds a throwaway project the
# real SessionStart hook adopts (evals/_shared/scaffold.sh), gives the model a task, and asserts on
# the reply or on the tool calls. Each case repeats (`runs:`) because a model is not deterministic,
# and the threshold tolerates one run in three going the other way: a case that fails twice in
# three is a regression, one that fails once is weather.
#
# Cost: a cent or two per run for the haiku cases, ~$0.10 for the sonnet ones, about $1.50 for the
# whole `holds` set. --max-cost-usd bounds it. Why `--scaffold` and `--allow-tools`: see § 37 of
# docs/verified-platform-behaviour.md. The scaffold is ours (a case runs it as you), so granting
# it is not a risk the suite takes on anyone's behalf.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }

TAG=holds
if [ "${1:-}" = "--gaps" ]; then TAG=gap; shift; fi
OUT=$(mktemp -d) || exit 2

claude plugin eval . --trust-plugin --no-publish --ablation none --scaffold \
    --allow-tools Bash Write Edit Agent \
    --tag "$TAG" --threshold 0.6 --max-cost-usd "${EVAL_MAX_USD:-4}" -j 3 \
    --output-dir "$OUT" --json "$OUT/result.json" "$@" > "$OUT/log.txt" 2>&1
RC=$?

python3 - "$OUT/result.json" "$TAG" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    print("no result file: the suite did not run"); sys.exit(0)
for c in d.get("cases", []):
    a = c["aggregates"]
    failed = [g["name"] for r in c["arms"]["with"] for g in r["graders"] if not g["passed"]]
    runs = c["arms"]["with"]
    errs = [r["error"] for r in runs if r.get("error")]
    print("  %-26s %.2f  %d run(s)  $%.3f%s%s" % (
        c["name"], a["score"], len(runs), sum(r["costUsd"] for r in runs),
        ("  failed: " + ", ".join(sorted(set(failed)))) if failed else "",
        ("  error: " + errs[0][:100]) if errs else ""))
print("  suite $%.3f in %ds, tag %s" % (d.get("costUsd", 0), d.get("durationSeconds", 0), sys.argv[2]))
PY
# No result file means the runner never got to run a case (login rejected, no network): a skip.
[ -s "$OUT/result.json" ] || { echo "  the suite did not run"; tail -3 "$OUT/log.txt" | sed 's/^/  /'; exit 2; }
# Nor did a suite where the server was never reached: no session answered, so none disobeyed. Only
# when every failed run failed that way; one real failure beside them is still a failure.
if [ "$RC" -ne 0 ] && python3 scripts/lib/check-evals.py --offline "$OUT/result.json"; then
    echo "  the suite did not run: the API could not be reached"; exit 2
fi
[ "$RC" -ne 0 ] && { tail -3 "$OUT/log.txt" | sed 's/^/  /'; }
echo "  details: $OUT"
[ "$TAG" = gap ] && exit 0
exit "$RC"
