#!/usr/bin/env python3
"""Every path written in a shipped document must exist.

A path in prose is a live reference: a consumer resolves it at session start, so
a stale one is a broken feature rather than a typo. When a file moves, this is
what catches the stragglers.

Written in Python rather than as a shell one-liner because the match must not
start mid-word — a naive regex pulls "agents/agent-" out of
"subagents/agent-<id>.jsonl" and fails on a path nobody ever claimed.
"""

import os
import re
import sys

# `*` is taken into the match so a glob stays whole and is skipped as a
# placeholder: stopping at it turned `hooks/selftest*.py` into `hooks/selftest`.
PATTERN = re.compile(r"(?<![\w/.-])(?:hooks|skills|agents|templates|scripts|docs)/[\w./*-]+")
PLACEHOLDER = set("<>*$")

# The most load-bearing references are the ones a consuming session resolves at
# runtime, and they are written against the plugin root. Strip that prefix so
# the path after it is matched at a boundary instead of being skipped for having
# a slash in front of it — which silently left them unchecked.
PLUGIN_ROOT = re.compile(r"\$\{?CLAUDE_PLUGIN_ROOT\}?/")


def selftest():
    import subprocess, tempfile
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "scripts"))
        open(os.path.join(d, "scripts", "real.sh"), "w").close()
        open(os.path.join(d, "doc.md"), "w").write("see scripts/real.sh\n")
        lane = os.path.join(d, ".claude", "worktrees", "lane")
        os.makedirs(lane)
        open(os.path.join(lane, ".git"), "w").write("gitdir: elsewhere\n")
        open(os.path.join(lane, "doc.md"), "w").write("see scripts/only-on-the-lane.sh\n")
        run = lambda: subprocess.run([sys.executable, __file__, d], capture_output=True, text=True)
        ok1 = run().returncode == 0
        open(os.path.join(d, "doc.md"), "a").write("and scripts/missing.sh\n")
        ok2 = run().returncode == 1
    if ok1 and ok2:
        print("selftest: 2 case(s) — a missing path fails, a lane worktree's own paths are not read")
        return 0
    print("selftest failed: worktree skipped=%s, missing caught=%s" % (ok1, ok2), file=sys.stderr)
    return 1


def main():
    if sys.argv[1:] == ["--selftest"]:
        return selftest()
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    os.chdir(root)

    found = set()
    for dirpath, dirnames, filenames in os.walk("."):
        # A directory holding its own `.git` is another checkout: a lane's worktree
        # under .claude/worktrees, whose documents name files on its branch, not
        # on this one. Walking into it failed the release gate of a clean main.
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules")
                       and not os.path.exists(os.path.join(dirpath, d, ".git"))]
        for name in filenames:
            if not name.endswith((".md", ".json")):
                continue
            # A run's own state file is gitignored local scratch, not a shipped
            # document (skills/init/SKILL.md tells consumers to ignore it) — its
            # task list is allowed to name a deliverable a later task hasn't
            # written yet, which is a plan, not a broken link.
            if name.endswith(".local.md"):
                continue
            with open(os.path.join(dirpath, name), errors="replace") as fh:
                text = PLUGIN_ROOT.sub(" ", fh.read())
                for ref in PATTERN.findall(text):
                    found.add(ref.rstrip(".,)`\"'"))

    checked = [r for r in sorted(found) if not (PLACEHOLDER & set(r))]
    broken = [r for r in checked if not os.path.exists(r)]

    if broken:
        print("referenced but missing: " + ", ".join(broken), file=sys.stderr)
        return 1
    print("%d referenced path(s), all present" % len(checked))
    return 0


if __name__ == "__main__":
    sys.exit(main())
