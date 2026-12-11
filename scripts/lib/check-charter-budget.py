#!/usr/bin/env python3
"""The charter has a size budget, and the gate holds it.

GOALS.md: the framework costs less than it saves. AUTONOMY-CHARTER.md is injected into
every session of every adopting project, so each byte in it is paid for again at every
session start (18.6 KB on 2026-12-11, a few thousand tokens). Nothing bounded it, so it
only ever grew — each addition reasonable, none of them priced.

The budget below is the line. Growing past it is allowed, in one commit that says why:
raise BUDGET_BYTES here and put the reason in the changelog. What this removes is the
growth nobody decided on.

    python3 scripts/lib/check-charter-budget.py [charter]
    python3 scripts/lib/check-charter-budget.py --selftest
"""

import os
import sys
import tempfile

CHARTER = "AUTONOMY-CHARTER.md"
# Bytes. Set on 2026-12-11 after trimming the charter from 18.7 KB to 17.4 KB, after adding a section, with room for
# a little growth rather than for none.
BUDGET_BYTES = 18000


def check(path=CHARTER, budget=BUDGET_BYTES):
    try:
        size = os.path.getsize(path)
    except OSError as e:
        print("cannot read %s: %s" % (path, e), file=sys.stderr)
        return 1
    if size > budget:
        print("%s is %d bytes, over its budget of %d (+%d). It is injected into every session, "
              "so trim it, or raise BUDGET_BYTES in scripts/lib/check-charter-budget.py in the "
              "same commit and say why in the changelog."
              % (path, size, budget, size - budget), file=sys.stderr)
        return 1
    print("%s: %d of %d bytes" % (path, size, budget))
    return 0


def selftest():
    failures = []
    with tempfile.TemporaryDirectory() as d:
        big = os.path.join(d, "big.md")
        small = os.path.join(d, "small.md")
        with open(big, "w") as fh:
            fh.write("x" * 101)
        with open(small, "w") as fh:
            fh.write("x" * 100)
        devnull = open(os.devnull, "w")
        saved = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = devnull
        try:
            over = check(big, 100)
            under = check(small, 100)
            missing = check(os.path.join(d, "nope.md"), 100)
        finally:
            sys.stdout, sys.stderr = saved
        if over != 1:
            failures.append("a charter one byte over budget was accepted")
        if under != 0:
            failures.append("a charter exactly at budget was refused")
        if missing != 1:
            failures.append("an unreadable charter was accepted")
    for f in failures:
        print("selftest FAIL " + f, file=sys.stderr)
    if failures:
        return 1
    print("selftest: 3 case(s) — a charter over its budget fails the gate, one within it does not")
    return 0


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    return check(args[0] if args else CHARTER)


if __name__ == "__main__":
    sys.exit(main())
