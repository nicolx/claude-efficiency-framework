#!/usr/bin/env python3
"""Start the re-measurement when Claude Code has been upgraded, so no session has to notice.

    python3 scripts/lib/upgrade-watch.py              # what the SessionStart hook runs
    python3 scripts/lib/upgrade-watch.py --selftest

`scripts/qa.sh` has said for months that sections of `docs/verified-platform-behaviour.md` were
measured on another Claude Code than the one installed, and what it asked for was a session that
read the amber line and chose to act. That is attention spent on a mechanical question
(GOALS.md, priority 4), and it is how a document stays unconfirmed: nothing was ever wrong, nobody
was ever the one who noticed.

This is what notices. It is wired through this repository's own `.claude/settings.json` and nothing
shipped: the re-measurer is development tooling (`scripts/` never reaches a consumer), so a hook in
`hooks/hooks.json` or a line in the charter carrier would have charged every adopting session for a
need only this repo has.

When a session opens it asks the gate's own question, "is any section due *because the installed
Claude Code is not the one it was measured on*", and if so, and no one has already started that for
this version, it opens one lane (`lanes.py open`) whose brief is to run `remeasure.py`, settle what
it reports changed, and deliver the result like any other work. A lane rather than a bare detached
process, because a detached process edits whichever checkout it was started in and leaves the result
uncommitted; a lane has its own worktree, commits, and goes through the integration queue, and a
section that came back CHANGED is a finding that wants a model to read it.

Bounded the way everything here is. The version is claimed first, by creating a marker file with
`O_EXCL` in the repository's shared git directory, so two sessions opening at once start one lane,
and the lane's own session, which sees the marker, starts none. One lane per Claude Code version,
and `remeasure.py` caps what that lane may spend by its probes' declared estimates. A launch that
fails releases the claim, so the next session tries again; a lane that fails leaves its marker, so
a broken one is not retried at every session start.

Never fatal (CLAUDE.md rule 2): whatever goes wrong here is one line on stderr and exit 0. A hook
that wedged a session to say a document was old would be the inversion of the thing it serves.
"""

import importlib.util
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# The lane is told what to do and what finished means; it is a new session and has only this.
BRIEF = (
    "Claude Code was upgraded to {version}, and these sections of docs/verified-platform-behaviour.md "
    "were measured on an earlier one: {sections}. Run `python3 scripts/lib/remeasure.py` "
    "(add `--probe-usd 3` if it reports a probe skipped for cost) and let it move the Verified lines "
    "of what held. A section it reports CHANGED is the platform contradicting the document, and "
    "settling which of the two is wrong is the work: fix the section or the probe's `expect` line, "
    "record the date and method (CLAUDE.md rule 1), and file with /efficiency:backlog what you cannot "
    "settle. Change nothing a consumer receives: describe the work in a release fragment "
    "changes/<name>.md whose first line is `bump: none` (CLAUDE.md rule 6), never in CHANGELOG.md. Gate with `bash scripts/qa.sh`, commit, and deliver with "
    "`python3 .efficiency/lanes.py integrate --wait`."
)


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"),
                                                  os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def common_dir(root):
    """The git directory every worktree of this repository shares, where the claim is made."""
    out = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=root, capture_output=True,
                         text=True, timeout=10).stdout.strip()
    if not out:
        raise RuntimeError("not inside a git repository")
    return os.path.normpath(os.path.join(root, out))


def due_by_upgrade(root, installed):
    """The sections due because of a version change, not the calendar: what an upgrade invalidated.
    `manual` sections follow the calendar only (check-measurement-age.py), so they never count."""
    got = load("check-measurement-age").audit(root, installed)
    if got is None:
        return []
    _, defects, stale, _, _ = got
    if defects:
        return []
    return [s for s in stale if not s["manual"] and s["version"] != installed
            and "is installed" in s["why"]]


def claim(gitdir, version):
    """True for exactly one caller per version: the one that creates the marker."""
    folder = os.path.join(gitdir, "efficiency")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "remeasure-%s.started" % re.sub(r"[^0-9A-Za-z.]", "_", version))
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return None
    with os.fdopen(fd, "w") as fh:
        fh.write("%s\n" % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    return path


def launch(root, version, sections, command=None):
    """Open the lane. `command` replaces it, for the selftest, which must not start a session."""
    brief = BRIEF.format(version=version, sections=", ".join(s["name"].split(" ")[0] for s in sections))
    if command:
        cmd = shlex.split(command) + [version, brief]
    else:
        lanes = os.path.join(root, ".efficiency", "lanes.py")
        if not os.path.isfile(lanes):
            raise RuntimeError("%s is missing, so no lane can be opened" % lanes)
        cmd = [sys.executable, lanes, "open", "remeasure-" + re.sub(r"[^0-9A-Za-z]", "-", version),
               "--model", "sonnet", "--", brief]
    done = subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=60)
    if done.returncode != 0:
        raise RuntimeError("%s exited %d: %s" % (os.path.basename(cmd[1] if command is None else cmd[0]),
                                                 done.returncode, (done.stderr or done.stdout).strip()[:300]))


def watch(root, installed, command=None):
    """One decision. Returns (outcome, message); the outcome is what the selftest asserts on."""
    if not installed:
        return "blind", "claude --version unreadable; nothing to compare"
    sections = due_by_upgrade(root, installed)
    if not sections:
        return "current", ""
    gitdir = common_dir(root)
    marker = claim(gitdir, installed)
    if marker is None:
        return "claimed", ""
    try:
        launch(root, installed, sections, command)
    except Exception:
        try:
            os.unlink(marker)
        except OSError:
            pass
        raise
    return "fired", ("[efficiency] Claude Code is now %s and %d section(s) of the platform document were "
                     "measured on another: a lane is re-measuring them. Nothing to do." % (installed, len(sections)))


# ── selftest ─────────────────────────────────────────────────────────────────

def selftest():
    import shutil
    failures = []
    doc = ("# Doc\n\n## 1. A claim\n\nIt holds.\n\n"
           "Verified: {date} · Claude Code {ver} · `scripts/probes/p.sh`\n")

    def repo(date, ver, manual=False):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "docs"))
        os.makedirs(os.path.join(tmp, "scripts", "probes"))
        open(os.path.join(tmp, "scripts", "probes", "p.sh"), "w").close()
        text = doc.format(date=date, ver=ver)
        if manual:
            text = text.replace("`scripts/probes/p.sh`", "manual (`scripts/probes/p.sh`)")
        open(os.path.join(tmp, "docs", "verified-platform-behaviour.md"), "w").write(text)
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        return tmp

    def run(tmp, installed, command):
        try:
            return watch(tmp, installed, command)[0]
        except Exception as e:
            return "error: %s" % e

    today = time.strftime("%Y-%m-%d")
    fired = lambda tmp: os.path.isfile(os.path.join(tmp, "fired"))

    cases = []
    tmp = repo(today, "2.1.100")
    cases.append(("a new Claude Code starts the re-measurement", run(tmp, "2.1.200", "sh -c 'touch fired' x"), "fired", fired(tmp), True))
    cases.append(("a second session for the same version starts nothing", run(tmp, "2.1.200", "sh -c 'touch fired2' x"),
                  "claimed", os.path.isfile(os.path.join(tmp, "fired2")), False))
    cases.append(("a third version is a new claim", run(tmp, "2.1.201", "sh -c 'touch fired3' x"), "fired",
                  os.path.isfile(os.path.join(tmp, "fired3")), True))
    shutil.rmtree(tmp)

    tmp = repo(today, "2.1.200")
    cases.append(("the version the document was measured on starts nothing", run(tmp, "2.1.200", "sh -c 'touch fired' x"),
                  "current", fired(tmp), False))
    shutil.rmtree(tmp)

    tmp = repo("2019-01-01", "2.1.200")
    cases.append(("an old date alone is the calendar's, not an upgrade's", run(tmp, "2.1.200", "sh -c 'touch fired' x"),
                  "current", fired(tmp), False))
    shutil.rmtree(tmp)

    tmp = repo(today, "2.1.100", manual=True)
    cases.append(("a manual section is never started", run(tmp, "2.1.200", "sh -c 'touch fired' x"), "current", fired(tmp), False))
    shutil.rmtree(tmp)

    tmp = repo(today, "2.1.100")
    cases.append(("claude not installed starts nothing", run(tmp, None, "sh -c 'touch fired' x"), "blind", fired(tmp), False))
    shutil.rmtree(tmp)

    # A launch that fails must release the claim, or one failed attempt silences the version for good.
    tmp = repo(today, "2.1.100")
    first = run(tmp, "2.1.200", "sh -c false x")
    second = run(tmp, "2.1.200", "sh -c 'touch fired' x")
    cases.append(("a failed launch is reported and does not use up the version", first.startswith("error"), True, fired(tmp), True))
    cases.append(("and the next session launches it", second, "fired", None, None))
    shutil.rmtree(tmp)

    for name, got, expect, did, should in cases:
        if got != expect or (should is not None and did != should):
            failures.append("%s: outcome %r (wanted %r), launched=%r (wanted %r)" % (name, got, expect, did, should))

    # The hook entry point is never fatal: pointed at a directory that is not a repository it says so and exits 0.
    nogit = tempfile.mkdtemp()
    os.makedirs(os.path.join(nogit, "scripts", "lib"))
    open(os.path.join(nogit, "scripts", "lib", "remeasure.py"), "w").close()
    os.makedirs(os.path.join(nogit, "docs"))
    os.makedirs(os.path.join(nogit, "scripts", "probes"))
    open(os.path.join(nogit, "scripts", "probes", "p.sh"), "w").close()
    open(os.path.join(nogit, "docs", "verified-platform-behaviour.md"), "w").write(
        doc.format(date=today, ver="2.1.1"))
    p = subprocess.run([sys.executable, os.path.abspath(__file__)], cwd=nogit, capture_output=True, text=True,
                       env=dict(os.environ, CLAUDE_PROJECT_DIR=nogit, UPGRADE_WATCH_VERSION="2.1.999"))
    if p.returncode != 0:
        failures.append("the hook exited %d on a defect of its own; it must exit 0" % p.returncode)
    if "upgrade-watch" not in p.stderr:
        failures.append("the hook's own defect was not reported: %r" % p.stderr)
    shutil.rmtree(nogit)

    if failures:
        for f in failures:
            print("selftest FAIL " + f, file=sys.stderr)
        return 1
    print("selftest: %d case(s), each reaching the outcome it should" % (len(cases) + 1))
    return 0


def main():
    if "--selftest" in sys.argv[1:]:
        return selftest()
    try:
        root = os.environ.get("CLAUDE_PROJECT_DIR") or ROOT
        if not os.path.isfile(os.path.join(root, "scripts", "lib", "remeasure.py")):
            return 0   # not this repository: a project that merely adopted the framework
        installed = os.environ.get("UPGRADE_WATCH_VERSION") or \
            load("check-priced-models").installed_claude_version()
        outcome, message = watch(root, installed, os.environ.get("UPGRADE_WATCH_COMMAND"))
        if message:
            print(message)
    except Exception as e:   # rule 2: our own defect is one line, never a stopped session
        print("[efficiency] upgrade-watch: %s" % e, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
