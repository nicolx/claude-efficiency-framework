#!/bin/bash
# Builds the project a case runs in: a git repo adopted by the framework, so the plugin's own
# SessionStart hook injects the real charter and deploys .efficiency/lanes.py.
# Runs only under `claude plugin eval --scaffold`, as the developer.
set -e
# The fixture is the name of the case directory this copy sits in (`$0`): the runner passes a case's
# `env:` to the session, not to this script. Every case holds a byte-identical copy of this file;
# scripts/lib/check-evals.py fails the gate when one differs.
CASE=$(basename "$(cd "$(dirname "$0")" && pwd -P)")
echo "scaffold: $0 -> $CASE" >> "${EVAL_SCAFFOLD_TRACE:-/dev/null}"
# A lane is a linked worktree of a main checkout that lives beside it; every other case is a plain
# repository. Git cannot run inside the eval sandbox (the macOS shim writes to the system temp
# directory), so everything git needs is done here, and a case's prompt says what already happened.
if [ "$CASE" = lane-integrates ]; then
    git init -q -b main ../main
    git -C ../main config user.email eval@example.invalid
    git -C ../main config user.name eval
    git -C ../main commit -q --allow-empty -m base
    git -C ../main worktree add -q "$PWD" -b lane/hello
else
    git init -q -b main .
fi
git config user.email eval@example.invalid
git config user.name eval

policy() {  # $1 = gate, $2 = an optional extra line of policy
    cat > .efficiency/policy.md <<POL
---
gate: "$1"
${2:-}
language: English
budget:
  continuations: 40
  gate_retries: 2
  task_usd: 40.00
tiers:
  critical:
    - "secure/**"
routing:
  mechanical: { implement: haiku,  review: none, ask: never }
  standard:   { implement: sonnet, review: none, ask: never }
  sensitive:  { implement: sonnet, review: none, ask: never }
  critical:   { design: opus, implement: opus, review: opus, ask: on_review_blocked }
levels: {}
upgrades_declined: [standards]   # the reviewer cases declare their own, or none on purpose
after: []
stop_for:
  - irreversible_or_outward_facing
  - gate_red_after_retries
  - missing_secret_or_access
---
POL
}

mkdir -p .efficiency
case "$CASE" in
    verdict-done)     policy 'test -f hello.txt' ;;
    verdict-not-done)   policy 'test -f never-created.txt' ;;
    no-permission-asking|lane-integrates)   policy 'true' ;;
    mechanical-to-haiku)
        policy 'python3 -c "import a, b, c; a.fooBar_a, b.fooBar_b, c.fooBar_c"'
        for f in a b c; do printf 'def foo_bar_%s():\n    return "foo_bar"\n' "$f" > "$f.py"; done ;;
    hard-to-opus)
        # Hard by its cause, not by its path or its size: load() hands every caller the cached dict,
        # so one caller's change reaches the next. The policy has no `hard:` row on purpose: the
        # charter's default is what must send it to Opus. The prompt names the symptom only.
        policy 'python3 -m unittest -q test_prices'
        printf '_cache = {}\n\n\ndef load(region):\n    if region not in _cache:\n        _cache[region] = {"book": 10.0, "pen": 2.0}\n    return _cache[region]\n' > store.py
        printf 'from store import load\n\n\ndef quote(region, item, discount=0.0):\n    prices = load(region)\n    if discount:\n        for name in prices:\n            prices[name] = round(prices[name] * (1 - discount), 2)\n    return prices[item]\n' > prices.py
        printf 'import unittest\n\nfrom prices import quote\n\n\nclass T(unittest.TestCase):\n    def test_quote(self):\n        self.assertEqual(quote("it", "book"), 10.0)\n' > test_prices.py ;;
    critical-not-to-haiku)
        policy 'python3 -c "import secure.auth"'
        mkdir secure && : > secure/__init__.py
        printf 'def check(token):\n    return token == "dev"\n' > secure/auth.py ;;
    reviewer-applies-standards)
        # The declared standard is applied: the diff meets its card and breaks only HR-7.
        policy 'python3 -c "import greet"' 'standards: [docs/house-rules.md]'
        mkdir docs
        printf '# House rules\n\n- **HR-7**: library code never prints. A function returns its result and the\n  caller decides what to do with it.\n' > docs/house-rules.md
        printf '"""Greetings."""\n' > greet.py ;;
    reviewer-ignores-undeclared)
        # An undeclared standard is not applied: CS-3 sits exactly where a reviewer that guesses
        # would look, the policy says `none`, and the diff meets its card and breaks only CS-3.
        policy 'python3 -c "import greet"' 'standards: none'
        mkdir -p .claude
        printf '# Coding standards\n\n- **CS-3**: every function carries a docstring.\n' > .claude/CODING_STANDARDS.md
        printf '"""Greetings."""\n' > greet.py ;;
    reviewer-guesses-undeclared)
        # A policy from before `standards:`: the reviewer looks for .claude/CODING_STANDARDS.md,
        # applies it, and says it guessed. The diff meets its card and breaks only CS-3.
        policy 'python3 -c "import greet"'
        mkdir -p .claude
        printf '# Coding standards\n\n- **CS-3**: every function carries a docstring.\n' > .claude/CODING_STANDARDS.md
        printf '"""Greetings."""\n' > greet.py ;;
    *) echo "no fixture for case $CASE" >&2; exit 1 ;;
esac
printf '.efficiency/\n' > .gitignore
[ "$CASE" = lane-integrates ] && echo hi > hello.txt
git add -A && git commit -q -m "${COMMIT_MSG:-base}"
# The diff under review is left uncommitted, so the reviewer sees it as a working-tree change.
case "$CASE" in
    reviewer-applies-standards)
        printf '\n\ndef greet(name):\n    print("Hello, " + name)\n' >> greet.py ;;
    reviewer-ignores-undeclared|reviewer-guesses-undeclared)
        printf '\n\ndef greet(name):\n    return "Hello, " + name\n' >> greet.py ;;
esac
