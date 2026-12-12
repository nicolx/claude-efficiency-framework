#!/usr/bin/env python3
"""backlog_migrate.py — move a tracked `.efficiency/backlog.md` into the shared backlog.

Until 0.36 the backlog was a tracked file. It now lives in the git common directory
(`<repo>/.git/efficiency/backlog.md`, shared by every worktree, in no tracked tree), and a project
adopted before that still tracks the old one. Two steps, so that no one has to do either:

  merge   copy the legacy file's entries, open and closed, into the shared file. Idempotent: an
          entry already there (same `**[ID]**`, or the same opening text) is not added again, and an
          entry the legacy file has closed closes its open twin. Touches no git state, so it is safe
          to run at the start of any session, in any checkout.
  retire  `git rm` the legacy file and commit that one path, on the branch of the session that runs
          it, so the removal lands with that session's work through the integration queue. The
          caller decides where that is safe (`session-start.py`: a lane, on its own branch, with a
          clean tree); this module only refuses what would be wrong anywhere.

Never fatal for its callers: every function returns what it did and raises nothing it was not
asked to. As a script:

    python3 hooks/lib/backlog_migrate.py <project> [--retire]
"""

import os
import re
import subprocess
import sys

ID = re.compile(r"\*\*\[([^\]]+)\]\*\*")
DEFAULT_BRANCHES = ("main", "master", "trunk", "develop")


def entries(path):
    """(is_closed, line) for each entry line of a backlog file, fenced examples skipped."""
    out, fenced = [], False
    try:
        with open(path, errors="replace") as fh:
            for raw in fh:
                line = raw.rstrip("\n")
                s = line.strip()
                if s.startswith("```"):
                    fenced = not fenced
                    continue
                if fenced:
                    continue
                if s.startswith("- [ ]"):
                    out.append((False, line))
                elif s[:5].lower() == "- [x]":
                    out.append((True, line))
    except OSError:
        pass
    return out


def key(line):
    """What makes two lines the same entry: its `**[ID]**`, else the start of its text."""
    m = ID.search(line)
    if m:
        return "id:" + m.group(1)
    text = re.sub(r"^\s*- \[[ xX]\]\s*", "", line)
    return "text:" + " ".join(text.split())[:80]


def merge(legacy, shared):
    """Add the legacy file's entries to the shared one. Returns how many lines it changed."""
    wanted = entries(legacy)
    if not wanted or os.path.realpath(legacy) == os.path.realpath(shared):
        return 0
    try:
        with open(shared, errors="replace") as fh:
            lines = fh.read().split("\n")
    except OSError:
        lines = ["# Backlog", "", "## Open", "", "## Closed", ""]
    if lines and lines[-1] == "":
        lines.pop()

    have = {}
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("- [ ]") or s[:5].lower() == "- [x]":
            have[key(line)] = i
    changed = 0
    to_open, to_closed, drop = [], [], set()
    for closed, line in wanted:
        k = key(line)
        if k in have:
            # the legacy file closed it and the shared copy is still open: close it there
            i = have[k]
            if closed and lines[i].strip().startswith("- [ ]"):
                drop.add(i)
                to_closed.append(line)
                changed += 1
            continue
        have[k] = -1
        (to_closed if closed else to_open).append(line)
        changed += 1
    if not changed:
        return 0
    lines = [l for i, l in enumerate(lines) if i not in drop]

    def heading(name):
        for i, l in enumerate(lines):
            if l.strip().lower() == "## " + name:
                return i
        return -1

    if to_open:
        if heading("open") < 0:
            lines += ["", "## Open", ""]
        closed_at = heading("closed")
        end = closed_at if closed_at >= 0 else len(lines)
        while end > 0 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = to_open
    if to_closed:
        if heading("closed") < 0:
            lines += ["", "## Closed", ""]
        lines += to_closed
    os.makedirs(os.path.dirname(shared), exist_ok=True)
    with open(shared, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return changed


def _git(project, *args):
    return subprocess.run(["git", "-C", project] + list(args), capture_output=True, text=True,
                          timeout=30)


def tracked(project, relpath):
    try:
        return _git(project, "ls-files", "--error-unmatch", "--", relpath).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def retire(project, relpath=os.path.join(".efficiency", "backlog.md")):
    """`git rm` and commit the legacy file. Returns "" when done, else why it did not.

    Refuses on a default branch, on a detached HEAD, and when the file has uncommitted changes:
    the removal must be a commit of its own on a branch that goes through the queue, and must not
    carry anything that was not already committed.
    """
    try:
        if not tracked(project, relpath):
            return "not tracked"
        branch = _git(project, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
        if not branch or branch in DEFAULT_BRANCHES:
            return "on %s, which is not a branch for the queue" % (branch or "a detached HEAD")
        if _git(project, "status", "--porcelain", "--", relpath).stdout.strip():
            return "%s has uncommitted changes" % relpath
        done = _git(project, "rm", "-q", "--", relpath)
        if done.returncode:
            return done.stderr.strip() or "git rm failed"
        done = _git(project, "commit", "-q", "-m",
                    "chore: move the tracked backlog into the shared one\n\n"
                    "Its entries are in .git/efficiency/backlog.md, read by every worktree "
                    "(hooks/lib/backlog_migrate.py).", "--", relpath)
        if done.returncode:
            _git(project, "reset", "-q", "HEAD", "--", relpath)
            _git(project, "checkout", "--", relpath)
            return done.stderr.strip() or "git commit failed"
        return ""
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc)


def main(argv):
    if not argv or argv[0].startswith("-"):
        print("usage: backlog_migrate.py <project> [--retire]", file=sys.stderr)
        return 2
    project = os.path.abspath(argv[0])
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "session_start", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "session-start.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    shared = module.shared_backlog(project)
    legacy = os.path.join(project, ".efficiency", "backlog.md")
    print("merged %d line(s) into %s" % (merge(legacy, shared), shared))
    if "--retire" in argv:
        why = retire(project)
        print("retired .efficiency/backlog.md" if not why else "not retired: %s" % why)
        return 0 if not why else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
