#!/usr/bin/env python3
"""lanes.py — parallel lanes, and the team signature on every commit.

    python3 .efficiency/lanes.py open <name> --model <m> -- "<brief>"
    python3 .efficiency/lanes.py status
    python3 .efficiency/lanes.py resume <name>
    python3 .efficiency/lanes.py close <name>
    python3 .efficiency/lanes.py install-git-hook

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


def isolation_on(project):
    """`lanes.isolate_sessions` in the policy: on unless it says off."""
    return (policy_value(project, "isolate_sessions") or "on").lower() not in ("off", "false", "no")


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
    A file whose pid is gone is a crashed session, not a live one."""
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
        if os.path.realpath(s.get("cwd") or "") != main:
            continue
        try:
            os.kill(int(s.get("pid")), 0)
        except (OSError, TypeError, ValueError):
            continue
        found.append(s)
    return found


def isolation_text(project):
    """What a session in the main checkout is told, at start and on refusal."""
    return ("This session is in the repository's main checkout, which every session the developer "
            "opens here shares, and where the integration queue merges. Work in a worktree of your "
            "own instead:\n"
            "1. Call the EnterWorktree tool with a short lowercase name about the work "
            "(e.g. `auth-refresh`). Its branch is brought up to the local `%s` on your next tool "
            "call.\n"
            "2. Do everything there: edits, commits, the gate, arming the autopilot.\n"
            "3. When the work is committed and the gate is green, deliver it yourself, without "
            "asking: `python3 .efficiency/lanes.py integrate --wait` rebases, gates, merges, pushes "
            "and runs the policy's steps after it (a deploy, a release), then says where it landed. "
            "A critical branch first passes the efficiency:reviewer agent, then `--reviewed`. "
            "Never merge into `%s` yourself, and never leave the developer a command to run."
            % tuple([policy_value(project, "queue_base") or "main"] * 2))


def tier_patterns(project, tier):
    """The path patterns the policy declares under `tiers: <tier>:`."""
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
                elif section == "tiers" and not body.lstrip().startswith("-"):
                    key, _, rest = body.strip().partition(":")
                    inside = key.strip() == tier
                    rest = rest.strip()
                    if inside and rest.startswith("["):   # critical: ["a/**", "b"]
                        found += [x.strip().strip("\"'") for x in rest.strip("[]").split(",")]
                        inside = False
                elif section == "tiers" and inside:
                    found.append(body.lstrip()[1:].strip().strip("\"'"))
    except OSError:
        pass
    return [p for p in found if p]


def branch_tier(cwd, branch, base, project):
    """`critical` when the branch changes a file the policy declares critical.

    A lane carries its tier from the plan that opened it; a session the
    developer opened by hand has no plan, so its branch is classified by what
    it touches — the same declared patterns, read at the moment it asks to be
    integrated, which then requires its review. `*` crosses `/` here, which
    errs towards critical."""
    import fnmatch
    patterns = tier_patterns(project, "critical")
    if not patterns:
        return ""
    code, out = git("diff", "--name-only", "%s...%s" % (base, branch), cwd=cwd)
    if code != 0:
        return "critical"   # cannot tell what it touches: the safe answer
    for path in out.splitlines():
        if any(fnmatch.fnmatch(path, p) for p in patterns):
            return "critical"
    return ""


def start_worktree_setup(wt, ship_py):
    """Run the policy's `worktree_setup` once in a new worktree — a lane's or a
    moved session's — through ship.py, detached, so a slow `npm ci` neither
    holds anything up nor loses its outcome if it fails."""
    setup = policy_value(wt, "worktree_setup")
    marker = os.path.join(wt, ".efficiency", ".worktree-setup")
    if not setup or os.path.exists(marker):
        return
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        open(marker, "w").write(setup + "\n")
        subprocess.Popen([sys.executable, ship_py, "--label", "worktree setup", "--", setup],
                         cwd=wt, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        return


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


def waiting(record):
    """What the lane waits on, or ''. A Notification marks it; any later
    activity in the lane's transcript clears it, with no hook needed for that."""
    at = record.get("waiting_at")
    if not at or record.get("status") != "open":
        return ""
    t = record.get("transcript")
    try:
        if t and os.path.getmtime(t) > at + 2:
            return ""
    except OSError:
        pass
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
            if e.get("status") == "done" and (e.get("branch") == r.get("branch")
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
        return fail("lane %s has no branch %s left to check" % (r["name"], r["branch"]))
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
    _, handoff = git("log", "-1", "--format=%B", tip, cwd=cwd)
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
    r.update(status="closed" if merged else "abandoned", closed=time.time(), tip=tip,
             handoff=handoff[:4000])
    path = r.pop("_path", None) or os.path.join(registry_dir(cwd), r["name"] + ".json")
    write(path, r)
    if merged:
        print("lane %s closed — %s is in %s. Resume its context with: claude --resume %s --fork-session"
              % (r["name"], tip[:8], r["base"], r["session"]))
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
                   ".efficiency/integrate.py"}


def uncommitted(wt):
    _, out = git("status", "--porcelain", "--untracked-files=all", cwd=wt)
    paths = [line[3:].strip() for line in out.splitlines() if line.strip()]
    return [p for p in paths if p not in FRAMEWORK_FILES]


def cmd_integrate(cwd, args):
    """The lane's last step: hand its branch to the integration queue.

    With no name, the lane is the one this session is (CLAUDE_CODE_SESSION_ID,
    § 27), so the brief can say the same words to every lane."""
    flags = [a for a in args if a in ("--no-run", "--wait", "--reviewed")]
    name = next((a for a in args if not a.startswith("-")), None)
    rec = lane(cwd, name) if name else by_session(cwd, os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    import integrate   # beside this file
    if rec:
        return integrate.cmd_submit(cwd, [rec["branch"], "--lane", rec["name"]] + flags)
    if name:
        return fail("no lane %s" % name)
    # Not a lane: a session the developer opened, which moved itself into a
    # worktree (§ 31). Its branch is the one checked out here.
    if in_main_checkout(cwd):
        return fail("this is the main checkout, not a worktree: there is no branch of yours to "
                    "integrate. Move into a worktree first (EnterWorktree), commit there, then run this")
    code, branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)
    if code != 0 or branch in ("", "HEAD"):
        return fail("no branch checked out here")
    return integrate.cmd_submit(cwd, [branch] + flags)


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


# ── the two hook entry points ────────────────────────────────────────────────

def git_hook(msgfile, source=""):
    """prepare-commit-msg: sign Claude's commits. Exit 0 whatever happens."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid or not msgfile:
        return 0
    trailers = ["Claude-Session: %s" % sid]
    r = by_session(os.getcwd(), sid)
    if r:
        trailers.append("Claude-Lane: %s" % r["name"])
        if r.get("origin"):
            trailers.append("Claude-Origin: %s" % r["origin"])
    args = ["interpret-trailers", "--in-place", "--if-exists", "addIfDifferent"]
    for t in trailers:
        args += ["--trailer", t]
    git(*(args + [msgfile]))
    return 0


def notification_hook():
    """A lane waits on a permission or for input: mark it in the registry."""
    try:
        p = json.load(sys.stdin)
    except ValueError:
        return 0
    cwd = p.get("cwd") or os.getcwd()
    r = by_session(cwd, p.get("session_id"))
    if not r or r.get("status") != "open":
        return 0
    msg = (p.get("message") or "").lower()
    r.update(waiting="permission" if "permission" in msg else "input",
             waiting_at=time.time(), transcript=p.get("transcript_path") or r.get("transcript"))
    path = r.pop("_path")
    try:
        write(path, r)
    except OSError:
        pass
    return 0


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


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
    commands = {"open": cmd_open, "status": cmd_status, "resume": cmd_resume,
                "close": cmd_close, "integrate": cmd_integrate,
                "install-git-hook": cmd_install_git_hook}
    if len(argv) < 2 or argv[1] not in commands:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    return commands[argv[1]](os.getcwd(), argv[2:])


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
