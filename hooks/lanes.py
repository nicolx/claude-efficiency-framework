#!/usr/bin/env python3
"""lanes.py — parallel lanes, and the team signature on every commit.

    python3 .efficiency/lanes.py open <name> --model <m> [--critical] -- "<brief>"
    python3 .efficiency/lanes.py status [--all]
    python3 .efficiency/lanes.py watch [--once] [--all]
    python3 .efficiency/lanes.py report [--peek|--sent]
    python3 .efficiency/lanes.py resume <name>
    python3 .efficiency/lanes.py close <name> [--abandon]
    python3 .efficiency/lanes.py integrate [<name>] [--wait] [--no-run] [--reviewed] [-m "<subject>"]
    python3 .efficiency/lanes.py level [<path>...]
    python3 .efficiency/lanes.py install-git-hook
    python3 .efficiency/lanes.py --help

A **team** is a Claude session. A **lane** is a background session the team
opens in its own worktree — `claude --bg --worktree <name>`, native since 2.1.341
(§ 26 of docs/verified-platform-behaviour.md) — to work beside it without
touching its files. The platform runs the lanes; this file adds what it does
not keep:

  * a registry, in the repository's common git directory (`efficiency/lanes/`),
    of who opened which lane, on which branch, with which model — the ORIGIN
    session is what a lane's work is resumed from once its worktree is gone;
  * a signature on every commit Claude makes. Installed as the repository's
    `prepare-commit-msg` hook, this same file adds `Claude-Session:` and, for a
    lane, `Claude-Lane:` and `Claude-Origin:` trailers. It reads
    `CLAUDE_CODE_SESSION_ID`, which every Bash command inherits and a subagent
    inherits from its parent (§ 27): the model has no part in it. A commit with
    no such variable — a person's — is left exactly as written;
  * "waiting for you": a lane stuck on a permission fires its own Notification
    hook (§ 27), which marks it in the registry, so the status line can say so
    without shelling out.

Merging a lane is not here. `close` refuses a lane whose work is not in the base
branch yet: integration is the release queue's job, and until it exists, a
person's.

Never fatal as a hook: the Notification and git-hook paths exit 0 on any failure.
A missing signature costs provenance; a failing commit hook costs the commit.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
HOOK_MARK = "# efficiency-lanes prepare-commit-msg"
POLICY = os.path.join(".efficiency", "policy.md")


# ── where things are ─────────────────────────────────────────────────────────

def git(*args, cwd=None):
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return p.returncode, p.stdout.strip()


def detach(argv, cwd=None):
    """ship.detach (a spawn that outlives its caller's process tree), plain Popen if ship.py is
    not beside us. True when the child started."""
    try:
        sys.path.insert(0, HERE)
        import ship
        return ship.detach(argv, cwd=cwd) is not None
    except Exception:
        pass
    try:
        subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        return True
    except (OSError, ValueError):
        return False


def common_dir(cwd):
    """Files only when ship.py is beside us (the status line must not shell out);
    `git` otherwise, which is the case inside .git/hooks."""
    try:
        sys.path.insert(0, HERE)
        import ship
        return ship.common_dir(cwd)
    except Exception:
        code, out = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)
        return out if code == 0 and out else None


def registry_dir(cwd):
    override = os.environ.get("EFFICIENCY_LANES_DIR")   # the selftest's sandbox
    if override:
        return override
    common = common_dir(cwd)
    return os.path.join(common, "efficiency", "lanes") if common else None


def main_checkout(cwd):
    common = common_dir(cwd)
    return os.path.dirname(common) if common else cwd


WORKTREES = os.path.join(".claude", "worktrees")


def session_worktree(cwd, project):
    """The worktree under `project/.claude/worktrees/` that `cwd` is inside, or None.

    A session that moved itself with EnterWorktree keeps CLAUDE_PROJECT_DIR on
    the main checkout while its hooks' `cwd` follows it (§ 31). Its run file,
    its gate and its spend belong to the worktree it works in, as a lane's do,
    where the platform sets CLAUDE_PROJECT_DIR to the worktree itself (§ 26).
    Path logic only — it runs before every tool call. A worktree's name may hold
    `/`, so the worktree is the first directory on the way up with a `.git`."""
    if not cwd or not project:
        return None
    root = os.path.join(os.path.realpath(project), WORKTREES)
    path = os.path.realpath(cwd)
    if not path.startswith(root + os.sep):
        return None
    while path != root and path.startswith(root + os.sep):
        if os.path.exists(os.path.join(path, ".git")):
            return path
        path = os.path.dirname(path)
    return None


def moves_dir(project):
    common = common_dir(project)
    return os.path.join(common, "efficiency", "sessions") if common else None


def remember_move(session_id, wt, project):
    """Record that `session_id` works in `wt`, so its subagents — whose cwd is
    their own worktree, or none — resolve to it too."""
    d = moves_dir(project)
    if not d or not session_id or "/" in session_id:
        return
    path = os.path.join(d, session_id + ".json")
    if (read(path) or {}).get("worktree") == wt:
        return
    try:
        os.makedirs(d, exist_ok=True)
        write(path, {"worktree": wt, "t": time.time()})
    except OSError:
        pass


# ── the plan file of a session in the main checkout ──────────────────────────
#
# A project may keep its plans in the repository (`plansDirectory`), and plan mode
# writes there before there is any work to isolate. The session plans where it is;
# the file is recorded, so it pauses nobody's queue, and follows the session into
# the worktree it implements in, where Claude Code looks for it under the same name
# (§ 50).

def plans_directory(main):
    """`plansDirectory` relative to `main`, or "" when plans live outside the repository.
    The nearest settings file that sets it wins, as in Claude Code."""
    for f in (os.path.join(main, ".claude", "settings.local.json"),
              os.path.join(main, ".claude", "settings.json"),
              os.path.expanduser("~/.claude/settings.json")):
        v = (read(f) or {}).get("plansDirectory")
        if v and isinstance(v, str):
            path = os.path.realpath(os.path.join(main, os.path.expanduser(v)))
            return os.path.relpath(path, main) if path.startswith(main + os.sep) else ""
    return ""


def plan_registry(cwd, session):
    common = common_dir(cwd)
    if not common or not session:
        return None
    return os.path.join(common, "efficiency", "plans", re.sub(r"[^A-Za-z0-9_-]", "_", session) + ".json")


def plan_records(cwd):
    """[(path, record)] for every session that wrote a plan in the main checkout."""
    common = common_dir(cwd)
    d = os.path.join(common, "efficiency", "plans") if common else ""
    try:
        names = os.listdir(d) if d else []
    except OSError:
        return []
    found = [(os.path.join(d, n), read(os.path.join(d, n))) for n in names if n.endswith(".json")]
    return [(p, r) for p, r in found if r]


def untracked_in(main, rel):
    """True when `rel` exists in `main` and git does not know it, not even staged."""
    return os.path.isfile(os.path.join(main, rel)) \
        and git("ls-files", "--error-unmatch", "--", rel, cwd=main)[0] != 0


def plan_files(main):
    """The recorded plan files waiting in the main checkout. Only untracked ones: the queue's
    rebase stops on a modified tracked file, and its reset would throw the change away."""
    return {f for f in {f for _, r in plan_records(main) for f in r.get("files", [])} if untracked_in(main, f)}


def session_plans(main, session):
    """[(path, record)] holding the plans of `session`: its own record, or else the one the same
    process wrote before a `/clear`. A session that planned for itself leaves an older plan
    of that terminal where it is."""
    mine = plan_registry(main, session)
    recs = plan_records(main) if mine else []
    own = [(p, r) for p, r in recs if p == mine]
    others = [(p, r) for p, r in recs if r.get("files")]
    if own or not others:
        return own
    process = session_process(session)
    return [(p, r) for p, r in others if process and r.get("process") == process]


def session_file(session):
    """What Claude Code's own session file says of `session` now, or {}.

    A session that crashed and was resumed can have two, and the dead one still says what it was
    doing: the file of a live process wins, whatever order they are listed in."""
    d = os.environ.get("EFFICIENCY_SESSIONS_DIR") or os.path.expanduser("~/.claude/sessions")
    try:
        names = os.listdir(d)
    except OSError:
        return {}
    stale = {}
    for n in names:
        s = read(os.path.join(d, n)) if n.endswith(".json") else None
        if s and s.get("sessionId") == session:
            if process_alive(s.get("pid")):
                return s
            stale = s
    return stale


def process_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:   # someone else's, and running
        return True
    except (OSError, TypeError, ValueError):
        return False


def session_process(session):
    """`<pid> <start>` of the process running `session`, or "". `/clear`, which approving a
    plan may do, gives the same process a new session id (§ 50)."""
    s = session_file(session)
    return "%s %s" % (s.get("pid"), s.get("procStart") or "") if s else ""


def plan_granted(main, session, rel):
    """May a session in plan mode write `rel` in the main checkout? Records it when so.

    Only a Markdown file directly in `plansDirectory`, and only one git does not track: a
    `plansDirectory` that also holds documents opens none of them, and a plan that has landed
    is revised on a branch (`plan_files` says why). The policy's own directory is never
    granted (rule 3)."""
    where = plans_directory(main)
    if not where or os.path.dirname(rel) != where or not rel.endswith(".md") \
            or rel.split(os.sep)[0] == ".efficiency":
        return False
    path = plan_registry(main, session)
    if not path or git("ls-files", "--error-unmatch", "--", rel, cwd=main)[0] == 0:
        return False
    old = read(path) or {}
    rec = {"session": session, "files": sorted(set(old.get("files", [])) | {rel}),
           "process": session_process(session)}   # again each time: a resumed session has a new one
    if rec == old:
        return True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, rec)
    except OSError:
        return False   # unrecorded, it would pause the queue
    return True


def carry_plan(main, wt, session):
    """`_carry_plan`, which must never stop the tool call it runs before (rule 2)."""
    try:
        _carry_plan(main, wt, session)
    except Exception:
        pass   # the plan is still in the main checkout, still recorded


def _carry_plan(main, wt, session):
    """Move this session's plan from the main checkout into the worktree it works in, and
    forget it: from there on it is work like any other. Runs before every tool call of a
    moved session, so a record with nothing left costs one directory listing. A different
    uncommitted file already there under that name is never overwritten."""
    import shutil
    for path, rec in session_plans(main, session):
        left = []
        for rel in rec.get("files", []):
            if not untracked_in(main, rel):
                continue   # moved, deleted, or landed
            dst = os.path.join(wt, rel)
            if os.path.exists(dst) and git("status", "--porcelain", "--", rel, cwd=wt) != (0, ""):
                left.append(rel)
                continue
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(os.path.join(main, rel), dst)
            except OSError:
                left.append(rel)   # still in the main checkout, still recorded
        if left != rec.get("files", []):
            write(path, dict(rec, files=left))


def is_lane_worktree(wt, project):
    """A lane's worktree is governed by the lane (CLAUDE_PROJECT_DIR is set to
    it, § 26), never by a session that happens to have a cwd there."""
    return any(os.path.realpath(r.get("worktree") or "") == wt for r in records(project))


def moved_session_worktree(payload, project):
    """The worktree a session moved itself into, for its own calls and its
    subagents'. Its own first call there records the move; until then, and for
    a lane's worktree, nothing."""
    d = moves_dir(project)
    sid = payload.get("session_id") or ""
    if d and sid and "/" not in sid:
        wt = (read(os.path.join(d, sid + ".json")) or {}).get("worktree")
        if wt and os.path.isdir(wt):
            return wt
    if payload.get("agent_id"):
        return None
    wt = session_worktree(payload.get("cwd") or "", project)
    if not wt or is_lane_worktree(wt, project):
        return None
    return wt


def isolation_mode(project):
    """`lanes.isolate_sessions` in the policy: `on` (the default), `off` or `auto`.

    `on` sends every session in the main checkout to a worktree. `auto` lets the
    first change decide (`in_place_allowed`): a session alone in its checkout, as
    in a clone of its own, works there. Anything unreadable is `on`."""
    v = (policy_value(project, "isolate_sessions") or "on").lower()
    if v in ("off", "false", "no"):
        return "off"
    return "auto" if v == "auto" else "on"


def isolation_on(project):
    """`lanes.isolate_sessions` in the policy: on unless it says off."""
    return isolation_mode(project) != "off"


def isolation_in_force(main):
    """Adopted, committed, and not switched off. A policy that is not yet in
    HEAD belongs to a project being set up, whose files must be writable."""
    if not os.path.isfile(os.path.join(main, POLICY)) or not isolation_on(main):
        return False
    return git("ls-files", "--error-unmatch", "--", POLICY, cwd=main)[0] == 0


def toplevel(cwd):
    code, out = git("rev-parse", "--show-toplevel", cwd=cwd)
    return os.path.realpath(out) if code == 0 and out else None


def in_main_checkout(cwd):
    """True when `cwd` is inside the repository's main checkout, not a linked worktree."""
    top = toplevel(cwd)
    return bool(top) and top == os.path.realpath(main_checkout(cwd))


def live_sessions(main, exclude=""):
    """Interactive Claude sessions working in the main checkout `main` right now.

    Claude Code keeps one `~/.claude/sessions/<pid>.json` per running session,
    with its current `cwd` — which follows EnterWorktree — and its kind (§ 31).
    A file whose pid is gone is a crashed session, not a live one. A session
    opened in a subdirectory records the subdirectory (§ 48), so it counts; one
    in a worktree under `.claude/worktrees/` does not. A headless `claude -p`
    session is recorded as `interactive` too (§ 48), and counts."""
    d = os.environ.get("EFFICIENCY_SESSIONS_DIR") or os.path.expanduser("~/.claude/sessions")
    main = os.path.realpath(main)
    found = []
    try:
        names = os.listdir(d)
    except OSError:
        return found
    for n in names:
        if not n.endswith(".json"):
            continue
        s = read(os.path.join(d, n))
        if not s or s.get("kind") != "interactive" or s.get("sessionId") == exclude:
            continue
        cwd = os.path.realpath(s.get("cwd") or "")
        if cwd != main and not cwd.startswith(main + os.sep):
            continue
        if cwd.startswith(os.path.join(main, ".claude", "worktrees") + os.sep):
            continue
        try:
            os.kill(int(s.get("pid")), 0)
        except (OSError, TypeError, ValueError):
            continue
        found.append(s)
    return found


def alone_in_checkout(main, session):
    """True when no other live session works in the checkout `main`.

    What tells a clone of the developer's own (one terminal, one directory) from
    the shared checkout several terminals are opened in: both are a main
    checkout to git, and only the sessions inside them differ. Sessions in its
    worktrees do not count; whether lanes or the queue still need the checkout
    clean is `in_place_allowed`'s question, not this one's."""
    return bool(session) and not live_sessions(main, exclude=session)


def isolation_text(project):
    """What a session in the main checkout is told, at start and on refusal."""
    return ("This session is in the repository's main checkout, which every session the developer "
            "opens here shares, and where the integration queue merges. Work in a worktree of your "
            "own instead (plan mode needs none: the plan file is written here and follows you):\n"
            "1. Call the EnterWorktree tool with a short lowercase name about the work "
            "(e.g. `auth-refresh`). Its branch is brought up to the local `%s` on your next tool "
            "call.\n"
            "2. Do everything there: edits, commits, focused tests, arming the autopilot.\n"
            "3. When the work is committed and its focused tests are green, deliver it yourself, without "
            "asking: `python3 .efficiency/lanes.py integrate --wait` rebases, gates, merges, pushes "
            "and runs the policy's steps after it (a deploy, a release), then says where it landed. "
            "A critical branch first passes the efficiency:reviewer agent, then `--reviewed`. "
            "Never merge into `%s` yourself, and never leave the developer a command to run."
            % tuple([policy_value(project, "queue_base") or "main"] * 2))


def tier_patterns(project, tier):
    """The path patterns the policy declares under `tiers: <tier>:`."""
    return policy_list(project, "tiers", tier)


def policy_list(project, parent, name):
    """The list the policy declares under `<parent>: <name>:`, inline or as `- item` lines."""
    found, section, inside = [], None, False
    try:
        with open(os.path.join(project, POLICY), errors="replace") as fh:
            if fh.readline().strip() != "---":
                return found
            for line in fh:
                if line.strip() == "---":
                    break
                body = line.split(" #", 1)[0].rstrip()
                if not body.strip() or body.lstrip().startswith("#"):
                    continue
                indent = len(body) - len(body.lstrip())
                if indent == 0:
                    section, inside = body.split(":", 1)[0].strip(), False
                elif section == parent and not body.lstrip().startswith("-"):
                    key, _, rest = body.strip().partition(":")
                    inside = key.strip() == name
                    rest = rest.strip()
                    if inside and rest.startswith("["):   # critical: ["a/**", "b"]
                        found += [x.strip().strip("\"'") for x in rest.strip("[]").split(",")]
                        inside = False
                elif section == parent and inside:
                    found.append(body.lstrip()[1:].strip().strip("\"'"))
    except OSError:
        pass
    return [p for p in found if p]


def strict_glob(pattern):
    """A path pattern as a regex where `*` and `?` stay inside one directory and only
    `**` crosses `/`. For a list that waives a check, where matching too much is the
    failure: fnmatch's `*` would let `*.md` waive `src/x/README.md` too."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def design_model(project, tier):
    """The `design:` the policy's routing gives `tier`, or "" when it asks for none."""
    try:
        with open(os.path.join(project, POLICY), errors="replace") as fh:
            front = fh.read().split("\n---", 1)[0]
    except OSError:
        return ""
    m = re.search(r"^\s+%s:\s*\{[^}\n]*\bdesign:\s*([\w.-]+)" % re.escape(tier), front, re.M)
    return m.group(1) if m and m.group(1).lower() not in ("none", "no", "false") else ""


def designs_dir(cwd):
    """Where the SubagentStop hook notes each session the efficiency:architect agent designed for."""
    common = common_dir(cwd)
    return os.path.join(common, "efficiency", "designs") if common else None


# ── the level of a piece of work ─────────────────────────────────────────────
#
# How much checking a change gets, decided from what it touches and how much of it there is:
#
#   small     only files the gate does not read, or at most `levels.small_lines` lines outside the
#             declared paths: the quick gate, when the policy names one, and no agent
#   complex   a path the policy declares critical: the review, the full gate
#   normal    everything else: the full gate, once
#
# Size alone never asks for a review: how many lines changed says nothing about what they can break.
# Beyond the declared paths a review is the developer's choice, made when the work is planned.
#
# A session asks before it starts, with the files it expects to touch. The queue asks again about
# the diff it was given, and its answer is the one that counts: a wrong guess, or a small change
# that grew, can only be checked more than was announced, never less.

SMALL_LINES = 50


def number(project, key, default):
    try:
        return int(policy_value(project, key) or default)
    except ValueError:
        return default


def changed(cwd, *revs):
    """({path: lines added and removed}, exact) of a git diff, or (None, False). Both sides of a
    rename are counted; a binary file has no line count, so the total is then not exact."""
    code, out = git("-c", "core.quotePath=false", "diff", "--numstat", "--no-renames", *revs, cwd=cwd)
    if code != 0:
        return None, False
    files, exact = {}, True
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        if parts[0].strip().isdigit() and parts[1].isdigit():
            files[parts[2]] = int(parts[0]) + int(parts[1])
        else:
            files[parts[2]], exact = 0, False
    return files, exact


def level(project, files, exact=True):
    """(`small` | `normal` | `complex`, why) for `files`: {path: changed lines}."""
    import integrate   # beside this file
    if not files:
        return "normal", "what it touches is not known"
    for f in sorted(files):
        if path_tier(project, f) == "critical":
            return "complex", "%s is a path the policy declares critical" % f
    if integrate.waived_files(project, sorted(files)):
        return "small", "only files the gate does not read"
    lines = sum(n for f, n in files.items() if not integrate.waived_files(project, [f]))
    size = "%d line(s) in %d file(s)" % (lines, len(files))
    for f in sorted(files):
        if path_tier(project, f):
            return "normal", "%s is a path the policy declares sensitive" % f
    if exact and lines <= number(project, "small_lines", SMALL_LINES):
        return "small", size + ", outside the declared paths"
    return "normal", size + ("" if exact else ", one of them binary")


def cmd_level(cwd, args):
    """`lanes.py level [path...]` — before the work, with the files it is expected to touch; or
    with none, of what this branch and its uncommitted changes hold so far."""
    import activity
    import integrate
    project = main_checkout(cwd)
    if args:   # as the tools name them, absolute or relative to here; the patterns are the root's
        top = os.path.realpath(toplevel(cwd) or project)
        files, exact = {os.path.relpath(os.path.realpath(os.path.join(cwd, a)), top): 0 for a in args}, True
    else:
        base = git("merge-base", integrate.setting(project, "queue_base", "main"), "HEAD", cwd=cwd)[1]
        files, exact = changed(cwd, base)
        for p in git("ls-files", "--others", "--exclude-standard", cwd=cwd)[1].splitlines():
            if p in FRAMEWORK_FILES or files is None:
                continue
            try:
                with open(os.path.join(toplevel(cwd) or cwd, p), "rb") as fh:
                    files[p] = fh.read().count(b"\n")
            except OSError:
                exact = False
    name, why = level(project, files, exact)
    gate, quick = integrate.queue_gate(project), policy_value(project, "quick_gate")
    if args:
        why = why.replace("0 line(s) in ", "") + (
            "; it stays small up to %d changed lines" % number(project, "small_lines", SMALL_LINES)
            if name == "small" and not integrate.waived_files(project, sorted(files)) else "")
    if name == "small" and integrate.waived_files(project, sorted(files or {})):
        checks = "none: the gate does not read these files"
    elif name == "small" and quick:
        checks = "the quick gate, once, at delivery: `%s`" % quick
    else:
        usual = activity.usual_gate(integrate.entries(integrate.qdir(project) or ""))
        checks = "the full gate, once, at delivery: `%s`%s" % (
            gate or "none declared", " (usually %s)" % activity.ago(usual) if usual else "")
    print("level: %s — %s\nchecks: %s\nagents: %s" % (
        name, why, checks, "efficiency:architect before, if the policy names a `design:`; "
        "efficiency:reviewer after" if name == "complex" else
        "none for checking; which model does the work is the routing's (hard work goes to Opus)"))
    return 0


def branch_tier(cwd, branch, base, project):
    """`critical` when the branch changes a file the policy declares critical: complex work, which
    is integrated after its review.

    A lane carries its tier from the plan that opened it; a session the
    developer opened by hand has no plan, so its branch is classified by what
    it touches — the same declared patterns, read at the moment it asks to be
    integrated, which then requires its review. `*` crosses `/` here, which
    errs towards critical."""
    import fnmatch
    patterns = tier_patterns(project, "critical")
    if not patterns:
        return ""
    files, _ = changed(cwd, "%s...%s" % (base, branch))   # both sides of a rename, names unquoted
    if files is None:
        return "critical"   # cannot tell what it touches: the safe answer
    for path in files:
        if any(fnmatch.fnmatch(path, p) for p in patterns):
            return "critical"
    return ""


SETUP_MARKER = os.path.join(".efficiency", ".worktree-setup")
SETUP_LABEL = "worktree setup"
SETUP_FRESH = 1800   # seconds a marker is worth a look: past it, a setup is over or never will be
SETUP_GRACE = 10     # seconds a fresh marker may go without its job record before it is given up on
SETUP_WAIT = 100     # seconds a Bash call waits for a running setup; hooks.json allows PreToolUse 120


def start_worktree_setup(wt, ship_py):
    """Run the policy's `worktree_setup` once in a new worktree — a lane's or a
    moved session's — through ship.py, detached, so a slow `npm ci` neither
    holds anything up nor loses its outcome if it fails.

    Once means once even when two hooks get here together — the PreToolUse hooks
    of parallel tool calls run concurrently — so the marker is created with
    O_EXCL, and only the process that created it starts the setup."""
    setup = policy_value(wt, "worktree_setup")
    if not setup:
        return
    marker = os.path.join(wt, SETUP_MARKER)
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except OSError:   # FileExistsError included: someone else has it
        return
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(setup + "\n")
        detach([sys.executable, ship_py, "--label", SETUP_LABEL, "--", setup], cwd=wt)
    except OSError:
        return


def worktree_root(cwd):
    """`<anything>/.claude/worktrees/<name>` that `cwd` is inside, or None."""
    real = os.path.realpath(cwd or "")
    key = os.sep + WORKTREES + os.sep
    i = real.find(key)
    if i < 0:
        return None
    name = real[i + len(key):].split(os.sep, 1)[0]
    return real[:i + len(key)] + name if name else None


def wait_for_setup(cwd, budget=None):
    """Hold a Bash call until the worktree's background `worktree_setup` has ended.

    The setup starts on the first tool call in a new worktree, and that call is
    often the session installing the dependencies itself: two `composer install`
    writing one vendor/ corrupt each other (measured in a consumer, 11 failures
    in 32). So while the setup runs, a command in that worktree waits for it.
    Bounded by `budget`, after which the call goes ahead: never fatal (rule 2).

    One stat per call once the marker is stale, and the marker is made stale on
    purpose once its setup is seen to have ended, so the job diary is read only
    while a setup may still be running. True when it waited."""
    wt = worktree_root(cwd)
    if not wt:
        return False
    marker = os.path.join(wt, SETUP_MARKER)
    try:
        born = os.stat(marker).st_mtime
    except OSError:
        return False
    if time.time() - born > SETUP_FRESH:
        return False
    if budget is None:
        try:
            budget = float(os.environ.get("EFFICIENCY_SETUP_WAIT") or SETUP_WAIT)
        except ValueError:
            budget = SETUP_WAIT
    sys.path.insert(0, HERE)
    import ship
    deadline, waited = time.time() + budget, False
    while True:
        mine = [r for r in ship.jobs(wt) if r.get("label") == SETUP_LABEL
                and os.path.realpath(r.get("cwd") or "") == wt]
        ended = bool(mine) and all(ship.state(r) != "running" for r in mine)
        if ended or (not mine and time.time() - born > SETUP_GRACE):
            try:
                os.utime(marker, (0, 0))   # stale from now on: no more diary reads
            except OSError:
                pass
            return waited
        if time.time() >= deadline:
            return waited
        time.sleep(0.25)
        waited = True


def catch_up(wt, project):
    """Bring a session's fresh worktree up to the local base, once.

    EnterWorktree cuts the branch from origin's default branch (§ 31), so a
    commit the developer has not pushed yet is missing from it. Only a branch
    with no work of its own, on a clean tree, strictly behind the base, is
    moved — a fast-forward, which cannot lose anything."""
    code, private = git("rev-parse", "--absolute-git-dir", cwd=wt)
    if code != 0 or not private:
        return
    marker = os.path.join(private, "efficiency-caught-up")   # the worktree's own git dir, not its tree
    if os.path.exists(marker):
        return
    try:
        open(marker, "w").write("")
    except OSError:
        return
    base = policy_value(project, "queue_base") or "main"
    if uncommitted(wt):
        return
    if git("merge-base", "--is-ancestor", "HEAD", base, cwd=wt)[0] == 0:
        git("merge", "--ff-only", "-q", base, cwd=wt)


def policy_value(project, key):
    """One `key: value` from the policy frontmatter, nested or not."""
    try:
        with open(os.path.join(project, POLICY), errors="replace") as fh:
            if fh.readline().strip() != "---":
                return None
            for line in fh:
                if line.strip() == "---":
                    return None
                k, _, v = line.partition(":")
                if k.strip() == key and not line.lstrip().startswith("#"):
                    v = v.split(" #", 1)[0].strip()
                    return v.strip("\"'") or None
    except OSError:
        return None
    return None


# ── the registry ─────────────────────────────────────────────────────────────

def write(path, record):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as fh:
        json.dump(record, fh, indent=1)
    os.replace(tmp, path)


def read(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def records(cwd):
    d = registry_dir(cwd)
    out = []
    try:
        names = sorted(os.listdir(d))
    except (OSError, TypeError):
        return []
    for n in names:
        if n.endswith(".json"):
            r = read(os.path.join(d, n))
            if r:
                r["_path"] = os.path.join(d, n)
                out.append(r)
    return out


def lane(cwd, name):
    d = registry_dir(cwd)
    return read(os.path.join(d, name + ".json")) if d else None


def by_session(cwd, sid):
    """The lane this session works for: the lane's own session, or one the
    integration queue started to fix it (recorded by its short id, the prefix
    of the full id the environment carries)."""
    for r in records(cwd):
        if sid and (r.get("session") == sid
                    or any(f and sid.startswith(f) for f in r.get("fixers", []))):
            return r
    return None


COMMAND_PATIENCE = 30 * 60


def waiting(record):
    """What the lane waits on, or ''. A Notification marks it; any later
    activity in the lane's transcript clears it, with no hook needed for that.

    A lane idle beside its own command (`command`) waits for nobody, until COMMAND_PATIENCE has
    passed in silence: the command may be a server that never ends, and no other notification
    comes to say that the lane had asked something."""
    at = record.get("waiting_at")
    if not at or record.get("status") != "open":
        return ""
    t = record.get("transcript")
    try:
        if t and os.path.getmtime(t) > at + 2:
            return ""
    except OSError:
        pass
    if record.get("waiting") == "command":
        quiet = time.time() - at
        return "" if quiet < COMMAND_PATIENCE else "idle beside its own command for %d min" % (quiet // 60)
    return record.get("waiting") or "input"


# ── talking to claude ────────────────────────────────────────────────────────

def claude(*args, timeout=60, cwd=None):
    try:
        p = subprocess.run(["claude"] + list(args), capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, cwd=cwd)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def agents():
    code, out = claude("agents", "--json", "--all")
    try:
        return {a.get("id"): a for a in json.loads(out)} if code == 0 else {}
    except ValueError:
        return {}


# ── commands ─────────────────────────────────────────────────────────────────

def cmd_open(cwd, args):
    if len(args) < 4 or "--" not in args:
        return fail("usage: lanes.py open <name> --model <model> [--critical] -- \"<brief>\"")
    name = args[0]
    if not NAME.match(name):
        return fail("a lane name is lowercase letters, digits, '.', '_' or '-', at most 40")
    opts, brief = args[1:args.index("--")], " ".join(args[args.index("--") + 1:])
    model = opts[opts.index("--model") + 1] if "--model" in opts else None
    if not model or not brief.strip():
        return fail("a lane needs a --model and a brief")
    d = registry_dir(cwd)
    if not d:
        return fail("not inside a git repository: a lane is a worktree")
    os.makedirs(d, exist_ok=True)
    existing = lane(cwd, name)
    if existing and existing.get("status") == "open":
        return fail("lane %s is already open (session %s)" % (name, existing.get("session")))
    project = main_checkout(cwd)
    mode = policy_value(cwd, "lane_permission_mode") or "auto"
    # From the main checkout: `--worktree` creates the lane under the repository
    # it is started in, and a session that moved into a worktree of its own
    # would otherwise nest the lane inside that worktree, away from the path
    # recorded below.
    code, out = claude("--bg", "--worktree", name, "--model", model, "--permission-mode", mode,
                       "--", brief, timeout=120, cwd=project)
    m = re.search(r"backgrounded · (\w+)", out)
    if not m:
        return fail("claude did not start the lane:\n" + out.strip())
    short = m.group(1)
    session = ""
    for _ in range(20):
        a = agents().get(short)
        if a and a.get("sessionId"):
            session = a["sessionId"]
            break
        time.sleep(0.5)
    _, user = git("config", "user.name", cwd=cwd)
    record = {
        "name": name, "id": short, "session": session or short,
        "origin": os.environ.get("CLAUDE_CODE_SESSION_ID", ""),
        "branch": "worktree-" + name,
        "worktree": os.path.join(project, ".claude", "worktrees", name),
        "base": git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)[1] or "main",
        "model": model, "permission_mode": mode, "user": user, "host": socket.gethostname(),
        "created": time.time(), "status": "open", "brief": brief[:2000],
        # The routing policy decides the tier, and with it the review a critical
        # lane runs before it integrates; written here so the lane cannot lower it.
        "tier": "critical" if "--critical" in opts else "standard",
    }
    write(os.path.join(d, name + ".json"), record)
    print("lane %s open — session %s, branch %s, %s. `claude attach %s` to look in."
          % (name, record["session"], record["branch"], model, short))
    return 0


def cmd_status(cwd, args):
    live = agents()
    rows = [r for r in records(cwd) if r.get("status") == "open" or "--all" in args]
    if not rows:
        print("no lanes open")
        return 0
    for r in rows:
        a = live.get(r.get("id"), {})
        state = a.get("waitingFor") or a.get("state") or a.get("status") or (
            "closed" if r.get("status") == "closed" else "not running")
        w = waiting(r)
        if w and not a.get("waitingFor"):
            state = "waiting: " + w
        _, ahead = git("rev-list", "--count", "%s..%s" % (r.get("base"), r.get("branch")), cwd=cwd)
        print("%-20s %-22s %3s commit(s)  %-7s  session %s  from %s"
              % (r["name"], state, ahead or "?", r.get("model"), (r.get("session") or "")[:8],
                 (r.get("origin") or "-")[:8]))
    return 0


def cmd_resume(cwd, args):
    r = lane(cwd, args[0]) if args else None
    if not r:
        return fail("no lane %s" % (args[0] if args else "named"))
    print("cd %s && claude --resume %s --fork-session" % (main_checkout(cwd), r["session"]))
    return 0


def integrated_tip(cwd, r):
    """The tip of a lane's branch as the integration queue merged it, or None.

    The queue deletes the branch after merging it, so `close` can find nothing
    to check; its own entry for the branch (status `done`, with the tip it
    merged) is the evidence the work is on the base (G-LANE-CLOSE-MERGED)."""
    d = os.environ.get("EFFICIENCY_QUEUE_DIR")
    if not d:
        common = common_dir(cwd)
        d = os.path.join(common, "efficiency", "queue") if common else None
    try:
        names = os.listdir(d)
    except (OSError, TypeError):
        return None
    for n in sorted(names):
        if n.startswith("entry-") and n.endswith(".json"):
            e = read(os.path.join(d, n)) or {}
            if e.get("status") == "done" and (e.get("resubmitted") or e.get("submitted") or 0) >= (r.get("created") or 0) \
                    and (e.get("branch") == r.get("branch")
                         or (e.get("lane") and e.get("lane") == r.get("name"))):
                return e.get("tip") or git("rev-parse", r["base"], cwd=cwd)[1] or None
    return None


def cmd_close(cwd, args):
    r = lane(cwd, args[0]) if args else None
    if not r:
        return fail("no lane %s" % (args[0] if args else "named"))
    if r.get("status") != "open":
        return fail("lane %s is already %s" % (r["name"], r.get("status")))
    abandon = "--abandon" in args[1:]
    code, tip = git("rev-parse", r["branch"], cwd=cwd)
    tip = tip if code == 0 else r.get("tip", "")
    queued = None
    if not tip:
        queued = integrated_tip(cwd, r)
        tip = queued or ""
    if not tip:
        # Branch and worktree both removed by something else, nothing landed: no work is left for
        # --abandon to throw away, and refusing kept the record open for good. Only when git said
        # the branch is not there, and with no worktree: one still there may hold its commits.
        code, refs = git("for-each-ref", "--format=%(refname)", "refs/heads/" + r["branch"], cwd=cwd)
        if code != 0 or refs or os.path.lexists(r.get("worktree") or ""):
            return fail("lane %s has no branch %s left to check" % (r["name"], r["branch"]))
        if not abandon:
            return fail("lane %s has no branch %s left to check, nor a worktree, and nothing says it landed "
                        "in %s. Close it with --abandon." % (r["name"], r["branch"], r["base"]))
    merged = bool(queued) or git("merge-base", "--is-ancestor", tip, r["base"], cwd=cwd)[0] == 0
    if not merged and not abandon:
        return fail("lane %s: %s is not merged into %s yet. Merge it first — integration is "
                    "the release queue's job, not close's — or, to throw its work away, "
                    "close it with --abandon." % (r["name"], r["branch"], r["base"]))
    # Uncommitted work is never thrown away, abandoned or not: nobody decided to.
    # The framework's own state files are not work, and a project that adopted
    # before they were gitignored would otherwise see every lane as dirty.
    wt = r.get("worktree")
    if wt and os.path.isdir(wt) and uncommitted(wt):
        return fail("lane %s: its worktree %s has uncommitted changes (%s); nothing removed"
                    % (r["name"], wt, ", ".join(uncommitted(wt)[:5])))
    handoff = git("log", "-1", "--format=%B", tip, cwd=cwd)[1] if tip else ""
    # What the observer shows of a lane after its worktree is gone: how many tasks it had.
    run = run_summary(wt) if wt else None
    if run and run["tasks"]:
        r["progress"] = {"done": sum(1 for t in run["tasks"] if t["done"]), "total": len(run["tasks"])}
    # The lane's own session, and every session the queue started to fix it:
    # found live, a fix session outlived the lane it had fixed.
    for sid in [r["id"]] + list(r.get("fixers", [])):
        claude("stop", sid)
        claude("rm", sid)
    # Measured (§ 27): rm right after stop can say "removed" and leave the
    # worktree behind. Check, and finish the job.
    if wt and os.path.isdir(wt):
        git("worktree", "remove", "-f", "-f", wt, cwd=cwd)
    git("branch", "-d" if merged else "-D", r["branch"], cwd=cwd)
    if wt:
        try:
            sys.path.insert(0, HERE)
            import ship
            ship.close_dir(cwd, wt, "lane %s %s" % (r["name"], "closed" if merged else "abandoned"))
        except Exception:
            pass   # a red line left behind is not worth failing the close for
    r.update(status="closed" if merged else "abandoned", closed=time.time(), tip=tip,
             handoff=handoff[:4000])
    path = r.pop("_path", None) or os.path.join(registry_dir(cwd), r["name"] + ".json")
    write(path, r)
    if merged:
        print("lane %s closed — %s is in %s. Resume its context with: claude --resume %s --fork-session"
              % (r["name"], tip[:8], r["base"], r["session"]))
    elif not tip:
        print("lane %s abandoned — its branch and worktree were already gone. Its context: "
              "claude --resume %s --fork-session" % (r["name"], r["session"]))
    else:
        print("lane %s abandoned — its work is not in %s. Until git collects it, `git branch %s %s` "
              "brings it back; its context: claude --resume %s --fork-session"
              % (r["name"], r["base"], r["branch"], tip, r["session"]))
    return 0


# Written by the framework's hooks into a project, never by anyone's work. The
# list /efficiency:init gitignores; repeated here because a project adopted
# before an entry was added still has it untracked (midturn-cache.json was
# never in init's list until lanes found every lane "dirty" with it).
FRAMEWORK_FILES = {".efficiency/run.md", ".efficiency/autopilot.json", ".efficiency/tools.md",
                   ".efficiency/statusline.py", ".efficiency/ship.py", ".efficiency/lanes.py",
                   ".efficiency/midturn-cache.json", ".efficiency/.worktree-setup",
                   ".efficiency/integrate.py", ".efficiency/activity.py"}


def uncommitted(wt):
    """The changes that make a checkout dirty, for a decision to wait and for messages.

    In the main checkout a session's new plan file is not one (`plan_granted`): it waits
    there for the session to move, and no merge touches it. In a worktree it is work like
    any other, to be committed."""
    paths = dirty_paths(wt)
    if paths is None:
        return ["git status failed"]
    if paths and plan_records(wt) and in_main_checkout(wt):
        plans = plan_files(wt)
        paths = [p for p in paths if p not in plans]
    return paths


def last_lane_hint(cwd, rec):
    """The lane that lands last tells its session, which may be idle: `SendMessage`
    wakes an idle session (§ 34). With nobody to send to, the digest waits for the
    session's next prompt instead (hooks/prompt-reminder.py)."""
    origin = rec.get("origin") or ""
    name = origin_name(origin)
    if not name:
        return 0
    text = final_report(cwd, origin, mark=False)
    if text:
        notify(cwd, "efficiency · every lane has finished", "the final report is on its way to the session that opened them")
        print("[efficiency] You were the last of the lanes opened by session '%s'. Deliver its final report "
              "now: use the SendMessage tool, to='%s', with exactly this message, and once it is sent run "
              "`python3 .efficiency/lanes.py report --sent`. If you cannot send it, say nothing: the "
              "session is handed the digest at its next prompt.\n\n%s" % (name, name, text))
    return 0


def cmd_integrate(cwd, args):
    """The lane's last step: hand its branch to the integration queue.

    With no name, the lane is the one this session is (CLAUDE_CODE_SESSION_ID,
    § 27), so the brief can say the same words to every lane. In the main checkout,
    a session with in-place work delivers that instead (`-m <subject>` names it)."""
    msg = ""
    if "-m" in args:
        i = args.index("-m")
        msg = args[i + 1] if i + 1 < len(args) else ""
        args = args[:i] + args[i + 2:]
    flags = [a for a in args if a in ("--no-run", "--wait", "--reviewed")]
    name = next((a for a in args if not a.startswith("-")), None)
    rec = lane(cwd, name) if name else by_session(cwd, os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    import integrate   # beside this file
    if rec:
        code = integrate.cmd_submit(cwd, [rec["branch"], "--lane", rec["name"]] + flags)
        return code if code or "--wait" not in flags else last_lane_hint(cwd, rec)
    if name:
        return fail("no lane %s" % name)
    # Not a lane: a session the developer opened, which moved itself into a
    # worktree (§ 31). Its branch is the one checked out here.
    if in_main_checkout(cwd):
        sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        if sid and inplace_files(cwd, sid):   # work granted in place: delivered from here
            return integrate.deliver_in_place(cwd, sid, message=msg)
        return fail("this is the main checkout, not a worktree: there is no branch of yours to "
                    "integrate. Move into a worktree first (EnterWorktree), commit there, then run this")
    code, branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)
    if code != 0 or branch in ("", "HEAD"):
        return fail("no branch checked out here")
    code = integrate.cmd_submit(cwd, [branch] + flags)
    if "--wait" in flags:
        try:
            hint = leave_hint(cwd)
        except Exception:   # never fatal for its own defects: the delivery already happened
            hint = ""
        if hint:
            print(hint)
    return code


def leave_hint(cwd):
    """Tell a session whose worktree has wholly landed to leave it (G-SESSION-WORKTREE-EXIT).

    Left there, the session ends on Claude Code's keep-or-remove dialog, which
    counts the commits since the worktree was cut, not those missing from the
    base, so landed work reads as work about to be lost. `ExitWorktree remove`
    refuses on the same count; `keep` leaves nobody inside, and the hook on
    that call starts a prune, which removes only on evidence, and takes
    worktree and branch (measured, § 45). Said only when this worktree is one prune may take: under
    .claude/worktrees/, not an open lane's, nothing uncommitted, its branch an
    ancestor of the base, and no run with work left in it. Otherwise it says
    which of those kept it, so a worktree left behind is never a silent miss;
    "" only outside a session's own worktree."""
    top = toplevel(cwd)
    main = main_checkout(cwd)
    if not top or in_main_checkout(cwd):
        return ""
    if not os.path.realpath(top).startswith(os.path.join(os.path.realpath(main), WORKTREES) + os.sep):
        return ""
    if any(os.path.realpath(r.get("worktree") or "") == os.path.realpath(top)
           for r in records(main) if r.get("status") == "open"):
        return ""
    stays = "[efficiency] This worktree stays, because %s: end the session in it as usual."
    run = run_summary(top)
    if run and run.get("status") == "ACTIVE" and any(not t["done"] for t in run.get("tasks") or []):
        return stays % "its run has work left"
    dirty = uncommitted(top)
    if dirty:
        return stays % ("it holds uncommitted work (%s)" % ", ".join(dirty[:3]))
    base = policy_value(main, "queue_base") or git("rev-parse", "--abbrev-ref", "HEAD", cwd=main)[1] or "main"
    if git("merge-base", "--is-ancestor", "HEAD", base, cwd=top)[0] != 0:
        return stays % ("its branch is not wholly in `%s`" % base)
    return ("[efficiency] This worktree has wholly landed in `%s` and holds nothing uncommitted. Leave it "
            "now, without asking: call the ExitWorktree tool with action \"keep\". The worktree and "
            "its branch are then removed automatically once nobody is inside. Never action \"remove\": it counts commits since the worktree was cut, "
            "not commits missing from `%s`, and asks to discard work that has landed. Anything you are "
            "asked to change next goes in a new worktree." % (base, base))


def cmd_install_git_hook(cwd, args):
    code, hooks_path = git("config", "--get", "core.hooksPath", cwd=cwd)
    if code == 0 and hooks_path:
        return fail("core.hooksPath is %s — this repository has its own hook manager. Add a "
                    "prepare-commit-msg step there that runs: python3 .efficiency/lanes.py "
                    "--git-hook \"$1\" \"$2\"" % hooks_path)
    common = common_dir(cwd)
    if not common:
        return fail("not inside a git repository")
    dst = os.path.join(common, "hooks", "prepare-commit-msg")
    if os.path.exists(dst) and HOOK_MARK not in open(dst, errors="replace").read():
        return fail("%s already exists and is not ours. Add to it: python3 .efficiency/lanes.py "
                    "--git-hook \"$1\" \"$2\"" % dst)
    return 0 if install_hook(dst) else fail("could not write %s" % dst)


def install_hook(dst):
    """The hook is this very file, with a marker on its second line saying it is ours."""
    try:
        shebang, rest = open(os.path.abspath(__file__)).read().split("\n", 1)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w") as fh:
            fh.write("%s\n%s\n%s" % (shebang, HOOK_MARK, rest))
        os.chmod(dst, 0o755)
        return True
    except OSError:
        return False


def refresh_hook(project):
    """Bring an installed hook up to date with this file. Never installs one:
    that is the developer's decision, taken at /efficiency:init."""
    common = common_dir(project)
    if not common:
        return
    dst = os.path.join(common, "hooks", "prepare-commit-msg")
    try:
        current = open(dst, errors="replace").read()
    except OSError:
        return
    if HOOK_MARK in current.split("\n", 2)[1:2]:
        if current.replace("%s\n" % HOOK_MARK, "", 1) != open(os.path.abspath(__file__)).read():
            install_hook(dst)


# ── the observer ─────────────────────────────────────────────────────────────
#
# The developer's only window into autonomous work (G-OBSERVER). Everything here
# is read-only: a lane's `run.md` and `autopilot.json` in its worktree, the
# registry, the queue's entries, and the tail of the lane's transcript. Nothing
# it reads is something a model could use to extend a run, and nothing it does
# changes one (CLAUDE.md rule 3).

TASK_LINE = re.compile(r"^- \[([ xX])\] (\S+)(?: \[(\w+)\])?\s+(.*)$")
ANNOTATION = re.compile(r"\s+(?:model|after|files)=")
BAR_FULL, BAR_EMPTY = "▓", "░"


def run_summary(wt):
    """A worktree's run file as {status, current, reason, tasks, durations, started}, or None.

    `tasks` is [{id, done, text}] in file order, read afresh every time, so the
    list follows a run whose tasks are split or added. `durations` are the
    seconds the hook measured for each task that closed (`autopilot.json`)."""
    path = os.path.join(wt or "", ".efficiency", "run.md")
    try:
        lines = open(path, errors="replace").read().splitlines()
    except OSError:
        return None
    front, tasks, in_front, in_tasks = {}, [], False, False
    for n, line in enumerate(lines):
        if n == 0 and line.strip() == "---":
            in_front = True
            continue
        if in_front:
            if line.strip() == "---":
                in_front = False
            elif ":" in line:
                k, v = line.split(":", 1)
                front[k.strip()] = v.strip()
            continue
        if line.startswith("## "):
            in_tasks = line.strip().lower() == "## tasks"
            continue
        m = TASK_LINE.match(line) if in_tasks else None
        if m:
            tasks.append({"id": m.group(2), "done": m.group(1) != " ",
                          "text": ANNOTATION.split(m.group(4), 1)[0].strip()})
    state = read(os.path.join(wt, ".efficiency", "autopilot.json")) or {}
    state = state if isinstance(state, dict) else {}
    durations = state.get("task_durations")   # null in a run the hook has not timed yet
    durations = [d for d in (durations if isinstance(durations, list) else [])
                 if isinstance(d, (int, float)) and d > 0]
    return {"status": (front.get("status") or "").upper(), "current": front.get("current_task") or "",
            "reason": front.get("blocked_reason") or "", "tasks": tasks, "durations": durations,
            "started": parse_iso(state.get("task_started_at") or front.get("task_started_at"))}


def parse_iso(value):
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError):
        return None


def queue_entry(cwd, r):
    """The integration queue's entry for a lane's branch, or {}."""
    d = os.environ.get("EFFICIENCY_QUEUE_DIR")
    if not d:
        common = common_dir(cwd)
        d = os.path.join(common, "efficiency", "queue") if common else None
    try:
        names = sorted(os.listdir(d))
    except (OSError, TypeError):
        return {}
    for n in names:
        if n.startswith("entry-") and n.endswith(".json"):
            e = read(os.path.join(d, n)) or {}
            if (e.get("branch") == r.get("branch") or (e.get("lane") and e.get("lane") == r.get("name"))) \
                    and (e.get("resubmitted") or e.get("submitted") or 0) >= (r.get("created") or 0):
                return e   # an older entry is an earlier lane's that reused the name
    return {}


def lane_view(cwd, r, now=None):
    """What the observer shows about one lane.

    Task states: done · doing · waiting · blocked. BLOCKED means the developer
    is needed, and says for what: a run stopped by a guard (its blocked_reason),
    a lane waiting on a permission or an answer, or a queue entry the developer
    has to thaw. Percentage is tasks closed over tasks; ETA is the mean duration
    of the lane's closed tasks times what is left, "estimating" before the first."""
    now = now or time.time()
    wt = r.get("worktree")
    run = run_summary(wt) if r.get("status") == "open" else None
    entry = queue_entry(cwd, r)
    landed = r.get("status") in ("closed",) or entry.get("status") == "done"
    view = {"name": r["name"], "id": r.get("id"), "branch": r.get("branch"), "landed": landed,
            "stage": "", "blocked": "", "tasks": [], "eta": None, "estimating": False}
    wait = waiting(r)
    if landed:
        view["stage"] = "landed"
    elif entry.get("status") in ("frozen",):
        view["blocked"] = "the queue froze it at %s: %s" % (entry.get("step") or "a step",
                                                            (entry.get("detail") or "").splitlines()[0][:80] if entry.get("detail") else "needs you")
    elif entry:
        view["stage"] = "integrating (%s)" % (entry.get("step") or entry.get("status") or "queued")
    if run:
        tasks = run["tasks"]
        open_ids = [t["id"] for t in tasks if not t["done"]]
        doing = run["current"] if run["current"] in open_ids else (open_ids[0] if open_ids else "")
        stopped = run["status"] in ("BLOCKED", "STOPPED") or bool(run["reason"])
        for t in tasks:
            if t["done"] or landed:
                st, why = "done", ""
            elif t["id"] == doing and (stopped or wait):
                st = "blocked"
                why = run["reason"] or ("waiting for you: %s" % wait if wait else "stopped")
            elif t["id"] == doing and run["status"] == "ACTIVE":
                st, why = "doing", ""
            else:
                st, why = "waiting", ""
            view["tasks"].append(dict(t, state=st, why=why))
        if stopped and not doing and not view["blocked"]:
            view["blocked"] = run["reason"] or "run stopped"
    elif r.get("status") == "open":
        # No run file: one lane, one piece of work, as far as anyone can tell.
        brief = " ".join((r.get("brief") or r["name"]).split())[:60]
        st = "blocked" if wait else "doing"
        view["tasks"].append({"id": "-", "done": False, "text": brief, "state": st,
                              "why": ("waiting for you: %s" % wait) if wait else ""})
    else:
        snap = r.get("progress") or {}
        total = max(1, snap.get("total", 1))
        for i in range(total):
            view["tasks"].append({"id": "T%d" % (i + 1), "done": i < snap.get("done", 1), "text": "",
                                  "state": "done" if i < snap.get("done", 1) else "waiting", "why": ""})
    view["done"] = sum(1 for t in view["tasks"] if t["state"] == "done")
    view["total"] = len(view["tasks"])
    view["pct"] = 100 if view["total"] == view["done"] and view["total"] else \
        int(100 * view["done"] / view["total"]) if view["total"] else 0
    if any(t["state"] == "blocked" for t in view["tasks"]) or view["blocked"]:
        view["state"] = "blocked"
    elif landed:
        view["state"] = "landed"
    else:
        view["state"] = "working"
    left = view["total"] - view["done"]
    if landed or not left:
        view["eta"] = 0 if (landed or not run) else None
    elif run and run["durations"]:
        mean = sum(run["durations"]) / len(run["durations"])
        spent = (now - run["started"]) if run["started"] else 0
        view["eta"] = max(0.0, mean * left - min(max(spent, 0), mean))
    else:
        view["estimating"] = True
    if not landed and not left and view["stage"]:
        view["eta"] = None
    return view


def overall(views):
    """One bar for everything watched: tasks closed over tasks, and the slowest ETA."""
    total = sum(v["total"] for v in views)
    done = sum(v["done"] for v in views)
    live = [v for v in views if not v["landed"]]
    blocked = sum(1 for v in views if v["state"] == "blocked")
    etas = [v["eta"] for v in live if v["eta"] is not None]
    estimating = any(v["estimating"] for v in live)
    eta = None if estimating or not etas else max(etas)
    return {"total": total, "done": done, "pct": int(100 * done / total) if total else 0,
            "blocked": blocked, "eta": eta, "estimating": estimating, "live": len(live)}


def fmt_eta(seconds, estimating=False):
    if estimating or seconds is None:
        return "estimating"
    if seconds < 90:
        return "~1 min" if seconds > 0 else "done"
    if seconds < 5400:
        return "~%d min" % round(seconds / 60)
    return "~%.1f h" % (seconds / 3600)


def bar(pct, width):
    full = max(0, min(width, round(width * pct / 100)))
    return BAR_FULL * full + BAR_EMPTY * (width - full)


def compact(views):
    """The status line's form: `▓▓▓▓░░ 62% · ~25 min · ⛔1`, or '' with nothing to watch."""
    live = [v for v in views if v["total"]]
    if not live:
        return ""
    o = overall(live)
    out = "%s %d%% · %s" % (bar(o["pct"], 6), o["pct"], fmt_eta(o["eta"], o["estimating"]) if o["live"] else "landed")
    if o["blocked"]:
        out += " · ⛔%d" % o["blocked"]
    return out


def tool_label(block):
    """`Edit hooks/lanes.py`, `Bash pytest -q` … what a tool call did, in a few words."""
    inp = block.get("input") or {}
    for key in ("file_path", "path", "notebook_path"):
        if inp.get(key):
            return "%s %s" % (block.get("name"), str(inp[key]))
    for key in ("command", "pattern", "query", "url", "description", "prompt"):
        if inp.get(key):
            return "%s %s" % (block.get("name"), " ".join(str(inp[key]).split())[:70])
    return block.get("name") or "?"


def transcript_candidates(r):
    home = os.environ.get("EFFICIENCY_PROJECTS_DIR") or os.path.expanduser("~/.claude/projects")
    wt = r.get("worktree") or ""
    folder = os.path.join(home, re.sub(r"[^A-Za-z0-9]", "-", wt))
    found = [r.get("transcript")] if r.get("transcript") else []
    for sid in [r.get("session")] + list(r.get("fixers", [])):
        if sid:
            try:
                found += [os.path.join(folder, n) for n in os.listdir(folder)
                          if n.startswith(sid) and n.endswith(".jsonl")]
            except OSError:
                pass
    return [p for p in found if p and os.path.isfile(p)]


def last_blocks(path):
    """The content blocks the model wrote at the end of a transcript, oldest first.

    Measured (§ 39): the transcript is appended a row at a time, so the last
    64 KB holds them; the file is never read whole."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - 65536))
            tail = fh.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return []
    blocks = []
    for line in tail:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        msg = row.get("message")
        if row.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list):
            blocks += [b for b in msg["content"] if isinstance(b, dict)]
    return blocks


def last_action(r):
    """The lane's last tool call (tool and file or command)."""
    paths = transcript_candidates(r)
    calls = [b for b in last_blocks(max(paths, key=os.path.getmtime)) if b.get("type") == "tool_use"] if paths else []
    return tool_label(calls[-1]) if calls else ""


# A question mark that ends a sentence: not the one of a URL's query, nor the shell's `$?`.
QUESTION = re.compile(r"(?<!\$)[?？](?=[\s\"'”’»)*_]|$)")


def ends_on_a_question(path):
    """Does the last paragraph of the lane's closing message ask something? Text a tool call
    follows closed nothing. A question put any other way is COMMAND_PATIENCE's to catch."""
    blocks = [b for b in last_blocks(path) if b.get("type") in ("text", "tool_use")]
    if not blocks or blocks[-1]["type"] != "text":
        return False
    paragraphs = re.split(r"\n\s*\n", (blocks[-1].get("text") or "").strip())
    return bool(QUESTION.search(paragraphs[-1]))


GLYPH = {"done": "✅ DONE", "doing": "🔄 IN PROGRESS", "waiting": "⏳ WAITING", "blocked": "⛔ BLOCKED"}


def observed(cwd, everything=False, now=None):
    """The lanes worth watching: open ones, and those that landed in the last two hours."""
    now = now or time.time()
    rows = []
    for r in records(cwd):
        recent = now - (r.get("closed") or 0) < 7200
        if r.get("status") == "open" or everything or (r.get("status") == "closed" and recent):
            rows.append(r)
    return rows


def render(cwd, width=100, with_actions=True, everything=False, now=None):
    """The whole view as lines of text, and the lanes in the order the number keys address."""
    rows = observed(cwd, everything, now)
    views = [lane_view(cwd, r, now) for r in rows]
    if not views:
        return ["no lanes to watch"], []
    o = overall(views)
    out = ["OVERALL  %s %3d%%  %d/%d tasks · ETA %s%s"
           % (bar(o["pct"], 30), o["pct"], o["done"], o["total"],
              fmt_eta(o["eta"], o["estimating"]) if o["live"] else "all landed",
              "   ⛔ %d need you" % o["blocked"] if o["blocked"] else ""), ""]
    for n, (r, v) in enumerate(zip(rows, views), 1):
        eta = "landed" if v["landed"] else fmt_eta(v["eta"], v["estimating"])
        out.append("[%d] %s  %s %3d%%  %d/%d · %s%s" % (
            n, v["name"], bar(v["pct"], 20), v["pct"], v["done"], v["total"], eta,
            ("  · " + v["stage"]) if v["stage"] and not v["landed"] else ""))
        if v["blocked"]:
            out.append("      ⛔ BLOCKED  %s" % v["blocked"])
        for t in v["tasks"]:
            label = "%s  %s %s" % (GLYPH[t["state"]], t["id"], t["text"])
            if t["state"] == "blocked" and t["why"]:
                label += "  — needs you: %s" % t["why"]
            out.append("      " + label[:width])
            if t["state"] == "doing" and with_actions:
                act = last_action(r)
                if act:
                    out.append("            ↳ %s" % act[:width - 12])
        out.append("")
    return out, rows


def cmd_watch(cwd, args):
    """`lanes.py watch`: the self-refreshing view. A number key attaches to that
    lane (`claude attach`) and the view returns when it detaches; q quits."""
    everything = "--all" in args
    import select
    import termios
    import tty
    saved = None
    if "--once" not in args:
        try:
            fd = sys.stdin.fileno()
            saved = termios.tcgetattr(fd)    # fails when there is no terminal to read keys from
        except (termios.error, ValueError, OSError):
            saved = None
    if saved is None:
        lines, _ = render(cwd, everything=everything)
        print("\n".join(lines))
        return 0
    try:
        while True:
            width = max(60, shutil_columns())
            lines, rows = render(cwd, width=width, everything=everything)
            sys.stdout.write("\033[H\033[2J" + "\n".join(lines) +
                             "\n  %s · q quits · refreshes every 2 s\n"
                             % ("1-%d attach" % min(9, len(rows)) if rows else "nothing to attach to"))
            sys.stdout.flush()
            tty.setcbreak(fd)
            ready, _, _ = select.select([sys.stdin], [], [], 2.0)
            key = sys.stdin.read(1) if ready else ""
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            if key in ("q", "Q", "\x03"):
                return 0
            if key.isdigit() and 1 <= int(key) <= min(9, len(rows)):
                target = rows[int(key) - 1].get("id")
                if target:
                    sys.stdout.write("\033[H\033[2J")
                    subprocess.run(["claude", "attach", target])
    except KeyboardInterrupt:
        return 0
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def shutil_columns():
    try:
        return os.get_terminal_size().columns
    except OSError:
        return int(os.environ.get("COLUMNS", "100") or 100)


def notify(project, title, message):
    """A system notification, for what the developer would otherwise find out by asking.

    macOS: osascript, Linux: notify-send — raised from a process with no
    terminal, measured in § 39 (the banner itself is for a person to see).
    Detached and never waited for, never fatal: a missing notifier costs the
    banner, not the integration. `notify: off` in the policy, or
    EFFICIENCY_NO_NOTIFY (what the selftests set), silences it;
    EFFICIENCY_NOTIFIER names another command, called as `<cmd> title message`."""
    if os.environ.get("EFFICIENCY_NO_NOTIFY"):
        return False
    if (policy_value(project, "notify") or "on").lower() in ("off", "false", "no"):
        return False
    custom = os.environ.get("EFFICIENCY_NOTIFIER")
    if custom:
        cmd = [custom, title, message]
    elif sys.platform == "darwin":
        cmd = ["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) "
               "with title (item 1 of argv)", "-e", "end run", title, message]
    else:
        cmd = ["notify-send", title, message]
    return detach(cmd)


def final_report(cwd, session, mark=True):
    """The digest of every lane `session` opened, once they have all finished; else ''.

    Finished: landed, abandoned, or stopped waiting for the developer — nothing
    is still working. It is handed to the session that opened them (by the last
    lane, or at the session's next prompt) with the instruction to give the
    developer one final report, and said once: every lane's record is marked."""
    # Lanes already reported belong to an earlier batch; a later batch gets its own report.
    mine = [r for r in records(cwd) if session and r.get("origin") == session and not r.get("reported")]
    if not mine:
        return ""
    rows = []
    for r in mine:
        v = lane_view(cwd, r)
        if v["state"] == "working" and r.get("status") == "open":
            return ""
        rows.append((r, v))
    lines = []
    for r, v in rows:
        if r.get("status") == "abandoned":
            outcome = "abandoned — its work is NOT on the base"
        elif v["landed"]:
            first = (r.get("handoff") or "").strip().splitlines()
            outcome = "landed on %s%s" % (r.get("base"), (" — " + first[0][:100]) if first else "")
        else:
            outcome = "STOPPED, needs the developer: %s" % (
                v["blocked"] or next((t["why"] for t in v["tasks"] if t["state"] == "blocked"), "") or "see `lanes.py watch`")
        lines.append("- %s: %s · %d/%d tasks" % (r["name"], outcome, v["done"], v["total"]))
    text = ("[efficiency] Every lane you opened has finished. Give the developer ONE final report now, "
            "in the Signals format (OUTCOME, PROBLEM, WARNING, YOUR CALL, NEXT STEP, only the sections "
            "that apply) and in the dialogue language, opening with the result in one line. State of "
            "each lane:\n%s\nA lane that stopped is a decision for the developer: put it under YOUR CALL "
            "with your recommendation." % "\n".join(lines))
    if mark:
        now = time.time()
        for r, _ in rows:
            r["reported"] = now
            path = r.pop("_path", None)
            if path:
                try:
                    write(path, r)
                except OSError:
                    pass
    return text


def origin_name(origin):
    """How to address the session that opened the lanes: its name in `claude agents`, or ''."""
    a = next((a for a in agents().values() if a.get("sessionId") == origin), None) if origin else None
    return (a or {}).get("name") or ""


def cmd_report(cwd, args):
    """`lanes.py report`: the final digest for this session's lanes, if they are all done."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if "--sent" in args:   # the last lane delivered it: the origin's prompt need not repeat it
        origin = (by_session(cwd, sid) or {}).get("origin") or sid
        final_report(cwd, origin)
        return 0
    text = final_report(cwd, sid, mark="--peek" not in args)
    print(text or "not yet: some lane is still working, or the report was already given")
    return 0 if text else 1


def progress_line(cwd, exclude=""):
    """The status line's compact observer form for the lanes open here, or ''."""
    try:
        return compact([lane_view(cwd, r) for r in observed(cwd) if r.get("session") != exclude])
    except Exception:   # the status line never fails over this
        return ""


# ── in place ─────────────────────────────────────────────────────────────────
#
# A session may work in the main checkout itself, without a worktree, when the
# policy says `isolate_sessions: auto` and in_place_allowed() grants it. What it
# edits there is written down in a registry, one file per session, so that only
# those files are ever committed for it, and the integration queue can say whose
# dirt it is waiting for. Delivery is integrate.deliver_in_place().

INPLACE_CLAIM_STALE = 10


def inplace_dir(cwd):
    common = common_dir(cwd)
    return os.path.join(common, "efficiency", "inplace") if common else None


def inplace_registry(cwd, session):
    d = inplace_dir(cwd)
    return os.path.join(d, re.sub(r"[^A-Za-z0-9_-]", "_", session) + ".json") if d and session else None


def inplace_registries(cwd):
    """{session: registry} for every registry of this repository."""
    d, out = inplace_dir(cwd), {}
    try:
        names = os.listdir(d) if d else []
    except OSError:
        return out
    for n in names:
        if n.endswith(".json"):
            r = read(os.path.join(d, n))
            if r and r.get("session"):
                out[r["session"]] = r
    return out


def inplace_files(cwd, session):
    """The files this session has registered in place; [] when it has no registry."""
    path = inplace_registry(cwd, session)
    r = read(path) if path else None
    return sorted((r or {}).get("files", {}))


def session_alive(session):
    """False only when ~/.claude/sessions shows this session's process gone, or lists no
    such session (§ 31). An unreadable directory counts as alive: nothing is adopted on a
    guess."""
    d = os.environ.get("EFFICIENCY_SESSIONS_DIR") or os.path.expanduser("~/.claude/sessions")
    try:
        os.listdir(d)
    except OSError:
        return True
    return process_alive(session_file(session).get("pid"))


def dirty_paths(wt):
    """Every path with a change, staged or not, tracked or not, both sides of a rename,
    unquoted; None when git cannot say. `uncommitted()` is for messages; this is for
    deciding what to commit."""
    try:
        p = subprocess.run(["git", "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"],
                           cwd=wt, capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    out = {rec[3:] for rec in p.stdout.split("\0") if len(rec) > 3}
    return sorted(x for x in out if x not in FRAMEWORK_FILES)


def path_tier(project, path):
    """`critical`, `sensitive` or "" for one path. fnmatch, whose `*` crosses `/`: in a
    list that forbids, matching too much is the safe side."""
    import fnmatch
    for tier in ("critical", "sensitive"):
        if any(fnmatch.fnmatch(path, p) for p in tier_patterns(project, tier)):
            return tier
    return ""


def in_place_owner(cwd, path):
    """(session, alive) of the registry holding `path`, or (None, False)."""
    for sid, r in inplace_registries(cwd).items():
        if path in r.get("files", {}):
            return sid, session_alive(sid)
    return None, False


def queue_lock_holder(main):
    """The integration lock's holder while a live process holds it, else None. Unreadable
    counts as held."""
    try:
        sys.path.insert(0, HERE)
        import ship
        h = ship.read(os.path.join(common_dir(main) or "", "efficiency", "queue", "lock"))
        return h if h and ship.alive(h) else None
    except Exception:
        return {"pid": "?"}


def _claim(d):
    """A short O_EXCL lock over the registries: deciding and recording are one step."""
    path = os.path.join(d, ".claim")
    for _ in range(50):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return path
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(path) > INPLACE_CLAIM_STALE:
                    os.remove(path)
                    continue
            except OSError:
                continue
            time.sleep(0.1)
        except OSError:
            return None
    return None


def _in_place_verdict(main, session, files, action, registries, dirty, plans):
    """(granted, why, how) with no side effect; `how` names the rule that granted it."""
    import integrate   # beside this file
    if not session:
        return False, "no session id to register the files under", ""
    mine = set(registries.get(session, {}).get("files", {}))
    # A session already holding files here is never told only "use a worktree": one cut now
    # would not have them. It delivers them first.
    then = ""
    if mine:
        then = ("; deliver what you have in place first (`python3 .efficiency/lanes.py integrate "
                "--wait`), then move into a worktree (EnterWorktree) for this")
    for f in files:
        tier = path_tier(main, f)
        if tier:
            return False, "%s is %s-tier work, which is reviewed on a branch%s" % (f, tier, then), ""
    if policy_value(main, "queue_stamp"):
        return False, "the queue stamps what lands (queue.queue_stamp), and in-place delivery does not", ""
    holder = queue_lock_holder(main)
    if holder and not holder.get("inplace"):
        return False, "the integration queue is merging into this checkout right now", ""
    for sid, r in registries.items():
        theirs = set(files) & set(r.get("files", {}))
        if sid != session and theirs and session_alive(sid):
            return False, "another session (%s) is working on %s in place" % (
                sid[:8], ", ".join(sorted(theirs)[:3])), ""
    if action == "commit":
        return False, ("in place, commit and push with `python3 .efficiency/lanes.py integrate --wait`, "
                       "which commits only your own files"), ""
    if files and set(files) <= mine:
        return True, "already yours in place", "registered"
    alone = globals().get("alone_in_checkout")
    if alone and alone(main, session):
        lanes_open = [r for r in records(main) if r.get("status") == "open"]
        _, running, queued, _ = integrate.summary(main)
        branches = [e for e in running + queued if e.get("kind") != "inplace"]
        if not lanes_open and not branches:
            return True, "alone in this checkout", "alone"
    if dirty is None:
        return False, "cannot read this checkout's status" + then, ""
    others = [p for p in dirty if p not in mine and p not in files and p not in plans]
    if others:
        return False, "other changes are in this checkout (%s)%s" % (", ".join(others[:3]), then), ""
    if files and integrate.waived_files(main, files):
        return True, "every file is one the gate does not read (queue.gate_skip)", "gate_skip"
    return False, "not alone in this checkout, and not every file is in queue.gate_skip" + then, ""


def in_place_allowed(main, session, files, action="edit"):
    """(granted, why): may `session` change `files` in the main checkout `main`?

    Decides and records in one step, under a short claim lock, so two sessions cannot
    both take the same file. Granted files join the session's registry. A dead session's
    files are adopted only by a session alone in the checkout."""
    files = sorted({os.path.normpath(f) for f in files if f})
    d = inplace_dir(main)
    if not d:
        return False, "no git directory"
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        return False, "cannot write the in-place registry"
    # Git is asked before the claim: a status can take 30 s, and a claim older than
    # INPLACE_CLAIM_STALE is taken as abandoned. Only the registries are read under it.
    dirty, plans = dirty_paths(main), plan_files(main)
    own_plans = [f for _, r in session_plans(main, session) for f in r.get("files", [])
                 if untracked_in(main, f) and not path_tier(main, f)]
    claim = _claim(d)
    if not claim:
        return False, "the in-place registry is busy"
    try:
        regs = inplace_registries(main)
        granted, why, how = _in_place_verdict(main, session, files, action, regs, dirty, plans)
        if not granted:
            return False, why
        now = time.time()
        if how == "alone":
            for sid, r in regs.items():
                taken = set(files) & set(r.get("files", {}))
                if sid != session and taken and not session_alive(sid):
                    for f in taken:
                        r["files"].pop(f, None)
                    write(inplace_registry(main, sid), r)
        rec = regs.get(session) or {"session": session, "created": now, "files": {}, "attempts": 0}
        # Work that stays in place is delivered from here, and its plan with it.
        for f in files + own_plans:
            rec["files"].setdefault(f, {"since": now, "by": how})["granted"] = now   # the latest grant
        rec["updated"] = now
        write(inplace_registry(main, session), rec)
        return True, why
    finally:
        try:
            os.remove(claim)
        except OSError:
            pass


def trailers(session):
    """The trailers that sign a commit of `session`; prepare-commit-msg adds the same."""
    out = ["Claude-Session: %s" % session] if session else []
    r = by_session(os.getcwd(), session) if session else None
    if r:
        out.append("Claude-Lane: %s" % r["name"])
        if r.get("origin"):
            out.append("Claude-Origin: %s" % r["origin"])
    return out


# ── the two hook entry points ────────────────────────────────────────────────

def git_hook(msgfile, source=""):
    """prepare-commit-msg: sign Claude's commits. Exit 0 whatever happens."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid or not msgfile:
        return 0
    args = ["interpret-trailers", "--in-place", "--if-exists", "addIfDifferent"]
    for t in trailers(sid):
        args += ["--trailer", t]
    git(*(args + [msgfile]))
    return 0


def notification_hook():
    """A lane waits on a permission or for input: mark it in the registry.

    A lane whose turn ended with a command of its own still running gets the same idle notification,
    word for word, and only its session file tells the two apart (`shell`, § 27). It waits for the
    developer when its closing message asks something. Otherwise it is marked `command`, with no
    banner: the command's end opens its next turn, and `waiting` speaks up if that never comes."""
    try:
        p = json.load(sys.stdin)
    except ValueError:
        return 0
    cwd = p.get("cwd") or os.getcwd()
    r = by_session(cwd, p.get("session_id"))
    if not r or r.get("status") != "open":
        return 0
    msg = (p.get("message") or "").lower()
    permission = "permission" in msg
    transcript = p.get("transcript_path") or r.get("transcript")
    own = (not permission and session_file(p.get("session_id")).get("status") == "shell"
           and not ends_on_a_question(transcript))
    r.update(waiting="permission" if permission else "command" if own else "input",
             waiting_at=time.time(), transcript=transcript)
    path = r.pop("_path")
    try:
        write(path, r)
    except OSError:
        pass
    if own:
        return 0
    notify(cwd, "efficiency · lane %s needs you" % r["name"],
           "waiting for you: %s" % r.get("waiting"))
    return 0


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


# ── the command line ─────────────────────────────────────────────────────────
#
# Shared by integrate.py, activity.py and scripts/lib/remeasure.py. It lives here because
# this file is the one that must work with nothing beside it (.git/hooks).

HELP = ("--help", "-h")


def option_fault(args, options):
    """Why `args` must not run: "" when they may, "--help" when help is asked for, else what is wrong.

    `options`: "--flag", "--name=value" (the value may be empty, never start with `-`) or
    "-m=text" (the next word is the text, whatever it is). Nothing after `--` is looked at."""
    takes = dict(o.partition("=")[::2] for o in options.split())
    why, i = "", 0
    while i < len(args) and args[i] != "--":
        a, i = args[i], i + 1
        if a in HELP:
            return HELP[0]
        if a.startswith("-") and a not in takes:
            why = why or "unexpected option `%s`" % a
        elif takes.get(a):
            if i < len(args) and (takes[a] == "text" or not args[i].startswith("-")):
                i += 1
            else:
                why = why or "`%s` needs a value" % a
    return why


def usage(tool, doc, why):
    """Every form: on stdout when asked for (0), on stderr after what is wrong (2)."""
    asked = why == HELP[0]
    out = sys.stdout if asked else sys.stderr
    if not asked:
        print("%s: %s; nothing was run\n" % (tool, why), file=out)
    print(doc.split("\n\n")[1], file=out)
    return 0 if asked else 2


def dispatch(argv, doc, commands, default=""):
    """Run `argv`'s subcommand, only once every option before `--` is one it knows: an option
    that is ignored is a command run by someone who asked for something else."""
    name = argv[1] if len(argv) > 1 else default
    run, options = commands.get(name, (None, ""))
    if name in HELP:
        why = HELP[0]
    elif not run:
        why = "unknown command `%s`" % name if name else "no command"
    else:
        why = option_fault(argv[2:], options)
    if why:
        return usage(os.path.basename(argv[0]), doc, why)
    return run(os.getcwd(), argv[2:])


# Each subcommand, and the options it reads (`option_fault` says how they are written).
COMMANDS = {
    "open": (cmd_open, "--model=value --critical"),
    "status": (cmd_status, "--all"),
    "watch": (cmd_watch, "--once --all"),
    "resume": (cmd_resume, ""),
    "close": (cmd_close, "--abandon"),
    "integrate": (cmd_integrate, "--no-run --wait --reviewed -m=text"),
    "report": (cmd_report, "--sent --peek"),
    "level": (cmd_level, ""),
    "install-git-hook": (cmd_install_git_hook, ""),
}


def main(argv):
    if os.path.basename(argv[0]) == "prepare-commit-msg":
        return git_hook(argv[1] if len(argv) > 1 else "", argv[2] if len(argv) > 2 else "")
    if argv[1:2] == ["--git-hook"]:
        return git_hook(argv[2] if len(argv) > 2 else "", argv[3] if len(argv) > 3 else "")
    if argv[1:3] == ["--hook", "notification"]:
        return notification_hook()
    if argv[1:2] == ["--selftest"]:
        sys.path.insert(0, HERE)
        import selftest_lanes
        return selftest_lanes.run()
    return dispatch(argv, __doc__, COMMANDS)


if __name__ == "__main__":
    try:
        code = main(sys.argv)
    except Exception as exc:
        hook = os.path.basename(sys.argv[0]) == "prepare-commit-msg" or sys.argv[1:2] in (["--hook"], ["--git-hook"])
        if not hook:
            raise
        print("efficiency lanes: %s" % exc, file=sys.stderr)
        code = 0
    sys.exit(code)
