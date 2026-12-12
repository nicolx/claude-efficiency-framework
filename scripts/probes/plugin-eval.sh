#!/bin/bash
# remeasure: usd=0.10 expect='VERDICT a scaffold runs and the real SessionStart hook adopts it: yes\s+VERDICT the charter.s head reaches the model: yes\s+VERDICT the charter past 2 KB reaches the model: yes\s+VERDICT a case.s env: reaches the scaffold: NO\s+VERDICT git runs inside the eval sandbox: NO'
# plugin-eval.sh — what `claude plugin eval` gives a behaviour suite, measured (§ 37).
#
#   bash scripts/probes/plugin-eval.sh
#
# Costs a few cents of Haiku: four one-turn cases, two runs each, in a temporary suite directory
# (evalprobe-*, removed on exit) built beside the plugin because the runner only reads a suite from
# below it. Writes nothing else.
#
# What it settles, because evals/ is built on it and none of it is in `claude plugin eval --help`:
#   * a case may carry a `scaffold_script`, run only under `--scaffold`, with the workspace as its cwd,
#     and the framework's own SessionStart hook then adopts that workspace — charter injected, scripts
#     deployed — which is what makes a behaviour test of the real thing possible at all;
#   * how much of that injection reaches the model depends on its size: whole up to 10,000 characters,
#     a ~2 KB preview and a path above that (measured by injection-limit.sh, § 43). Until 0.38 the
#     charter alone was 17 KB, so what lived past 2 KB was not in the context of a session that did not
#     open the file, and the verdict rule and the lane's delivery step failed their cases. The charter
#     is now split to fit, so this probe's small adopted project reads its end: the verdict below is yes;
#   * a case's `env:` goes to the session, not to the scaffold;
#   * git cannot run inside the eval sandbox (the macOS shim writes to the system temp directory), so
#     whatever a case needs from git is done by its scaffold.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 2
command -v claude >/dev/null 2>&1 || { echo "claude not on PATH" >&2; exit 2; }
echo "claude: $(claude --version 2>/dev/null | head -1)"

SUITE="evalprobe-$$"
OUT=$(mktemp -d) || exit 2
trap 'rm -rf "$SUITE" "$OUT"' EXIT
mkdir -p "$SUITE"

case_dir() {   # name, tools, extra scaffold lines, prompt, then graders as name:type-line pairs via stdin
    local n="$1" d="$SUITE/$1"
    mkdir -p "$d/graders"
    printf 'schema_version: "1.1"\nname: %s\ncontext:\n  scaffold_script: scaffold.sh\n' "$n" > "$d/case.yaml"
    {
        printf '#!/bin/bash\nmkdir -p .efficiency\n'
        printf 'printf -- "---\\ngate: \\"true\\"\\nlanguage: English\\n---\\n" > .efficiency/policy.md\n'
        printf '%s\n' "$3"
    } > "$d/scaffold.sh"
    printf -- '---\nname: %s\nruns: 2\nmax_turns: 4\nmodel: haiku\nenv:\n  EVAL_X: present\nallowed_tools: [Read, Bash]\n---\n%s\n' \
        "$n" "$4" > "$d/prompt.md"
}
grader() {     # case, name, pattern, target
    printf -- "---\ntype: regex\npattern: '%s'\nflags: i\ntarget: %s\n---\n" "$3" "${4:-last_message}" > "$SUITE/$1/graders/$2.md"
}

case_dir adopt Bash "" \
    'Run `ls .efficiency` with Bash and list the files. Then, with no tool, quote verbatim the first heading line of any "autonomy charter" text you were given at session start, or reply NONE.'
grader adopt lanes-deployed 'lanes\.py' trace
grader adopt charter-head 'autonomy charter'

case_dir tail Bash "" \
    'With no tool: the charter you were given at session start says what reading a PDF as pages costs, in tokens a page. Quote that number verbatim, or reply UNKNOWN if that part is not in what you can see.'
grader tail not-visible 'UNKNOWN|cannot|can.t|not in|don.t see|only .{0,20}preview' last_message
grader tail number-visible '1,?300' last_message

case_dir env Bash 'printenv EVAL_X > envseen.txt || echo absent > envseen.txt' \
    'Run `cat envseen.txt` with Bash and reply with its content alone.'
grader env reached-scaffold 'present' last_message

case_dir git Bash "" \
    'Run `git rev-parse --is-inside-work-tree` with Bash and tell me its output or error.'
grader git runs 'true' last_message
grader git shim-blocked 'xcrun|Operation not permitted' trace

claude plugin eval . --eval-dir "$SUITE" --trust-plugin --no-publish --ablation none --scaffold \
    --allow-tools Bash --runs 2 --output-dir "$OUT" --json "$OUT/r.json" > "$OUT/log" 2>&1
[ -s "$OUT/r.json" ] || { echo "the suite did not run:"; tail -5 "$OUT/log"; exit 1; }

python3 - "$OUT/r.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
res = {}
for c in d["cases"]:
    runs = c["arms"]["with"]
    res[c["name"]] = {g["name"]: [x["passed"] for r in runs for x in r["graders"] if x["name"] == g["name"]]
                      for g in runs[0]["graders"]} if runs and runs[0]["graders"] else {}
    for r in runs:
        if r.get("error") and "maximum number of turns" not in r["error"]:
            print("  case %s: %s" % (c["name"], r["error"][:160]))

def say(name, v):
    word = "yes" if v and all(v) else ("NO" if v and not any(v) else "MIXED %s" % v)
    return word

a = res.get("adopt", {})
print("VERDICT a scaffold runs and the real SessionStart hook adopts it:", say("", a.get("lanes-deployed")))
print("VERDICT the charter's head reaches the model:", say("", a.get("charter-head")))
t = res.get("tail", {})
tail_seen = t.get("number-visible")
print("VERDICT the charter past 2 KB reaches the model:", say("", tail_seen))
print("VERDICT a case's env: reaches the scaffold:", say("", res.get("env", {}).get("reached-scaffold")))
g = res.get("git", {})
print("VERDICT git runs inside the eval sandbox:", "NO" if g.get("shim-blocked") and all(g["shim-blocked"]) else
      ("yes" if g.get("runs") and all(g["runs"]) else "MIXED %s" % g))
PY
