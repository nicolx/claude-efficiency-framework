#!/usr/bin/env python3
"""No shipped file may make delivery wait on a person at a terminal.

GOALS.md, priority 3: the developer's attention. Rule 4 of CLAUDE.md asks every
guard for a test that shows it stopping something; nothing asked for the test in
the other direction, and 0.29 through 0.33 each added a barrier with its test
green — `approve` and `thaw` refusing without a TTY, a critical branch waiting
for a person, a release left for someone to run — until finished work sat on its
branch waiting for the developer to type. This is that test, at the level where
it is cheap: the words a shipped file says to the model or does in code.

It reads every file a consumer installs (scripts/lib/distribution.py decides
which) and fails on a phrase or a call that hands a delivery step to a person.
A line that genuinely needs one — a decision only the developer can take —
carries `human-step-ok` and the reason, on the same line, where a reviewer sees
it.

    python3 scripts/lib/check-no-human-step.py [root]
    python3 scripts/lib/check-no-human-step.py --selftest
"""

import os
import re
import subprocess
import sys

PATTERNS = [
    (re.compile(r"\bisatty\s*\("), "a terminal check in code"),
    (re.compile(r"\b(?:in|from) (?:their|your) own (?:terminal|shell)\b", re.I), "a command for a person's terminal"),
    (re.compile(r"\b(?:needs|requires) a terminal\b", re.I), "a step that needs a terminal"),
    (re.compile(r"\b(?:until|unless|once) a person (?:runs|approves|types|thaws)\b", re.I), "work waiting on a person"),
    (re.compile(r"\b(?:waits|waiting) for (?:a person|the developer's approval|your approval)\b", re.I),
     "work waiting on a person"),
    (re.compile(r"\bonly the developer (?:thaws|approves|can run|can release|can merge)\b", re.I),
     "a delivery step reserved to the developer"),
    (re.compile(r"\bcannot be run by Claude\b", re.I), "a command the model is barred from"),
]
MARK = "human-step-ok"
# "No step here waits for a person" states the goal; it does not break it. A
# negation earlier in the same sentence turns a match off.
NEGATED = re.compile(r"\b(?:no|nothing|never|not|nobody|none)\b", re.I)
SKIP_SUFFIX = (".png", ".jpg", ".gif", ".ico")


def shipped(root):
    """The files a consumer's sessions load, as distribution.py's SHIPPED defines them.

    Its DOCUMENTS (README, CHANGELOG) are left out: the changelog records the
    barriers that were removed, in the words they were written in."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import distribution
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, timeout=60)
    except (ImportError, OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    roots = distribution.SHIPPED
    return [f for f in out.stdout.splitlines()
            if any(f == r or f.startswith(r + "/") for r in roots)] or None


def scan(path, text):
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if MARK in line:
            continue
        for rx, why in PATTERNS:
            m = rx.search(line)
            if m and not NEGATED.search(line[:m.start()].rsplit(".", 1)[-1]):
                hits.append("%s:%d %s — %s" % (path, n, why, line.strip()[:120]))
                break
    return hits


def selftest():
    bad = [
        "Only the developer thaws it, in their own terminal.",
        "the queue then holds it until a person approves it",
        "if sys.stdin.isatty():",
        "critical tier: waits for your approval",
        "`integrate.py thaw` needs a terminal",
        "it cannot be run by Claude, by design.",
        "Nothing else integrates. Then it waits for a person to approve.",
    ]
    good = [
        "Run `integrate.py thaw --retry --wait` once the cause is fixed.",
        "a person's commit is left exactly as written",
        "the plan the developer approved minutes ago",
        "if sys.stdin.isatty():  # human-step-ok: the probe's own prompt",
        "No step here waits for a person. Until 0.34.0 it did.",
        "# (`--reviewed`). No step waits for a person: delivering is the agent's job.",
    ]
    fails = [s for s in bad if not scan("x", s)] + [s for s in good if scan("x", s)]
    if fails:
        print("selftest failed on: %s" % fails)
        return 1
    print("selftest: %d case(s) — barriers caught, ordinary prose and marked lines left alone"
          % (len(bad) + len(good)))
    return 0


def main(argv):
    if argv[1:2] == ["--selftest"]:
        return selftest()
    root = argv[1] if len(argv) > 1 else "."
    files = shipped(root)
    if files is None:
        print("could not list the shipped files (git ls-files, scripts/lib/distribution.py SHIPPED)")
        return 2
    hits = []
    for rel in files:
        if rel.endswith(SKIP_SUFFIX):
            continue
        try:
            with open(os.path.join(root, rel), errors="replace") as fh:
                hits += scan(rel, fh.read())
        except OSError:
            continue
    if hits:
        print("%d place(s) hand a delivery step to a person (GOALS.md):\n%s" % (len(hits), "\n".join(hits)))
        return 1
    print("%d shipped file(s): nothing makes delivery wait on a person" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
