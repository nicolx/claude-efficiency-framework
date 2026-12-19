#!/usr/bin/env python3
"""session-start.py — carry the charter AND the project's policy into every session.

A plugin has no CLAUDE.md and no `instructions` field, so a SessionStart hook is
the only way to ship always-on guidance. That makes restraint part of the design:
this fires in every session of every project where the plugin is enabled, and
whatever it prints is paid for on every one of them.

So it prints nothing unless the project actually opted in, which it signals by
having a policy at .efficiency/policy.md. A project that has never run
/efficiency:init sees nothing and pays no tokens for it.

Two documents go in, and the second was missing until 0.4.0:

  * the charter — the behavioural contract, versioned with the plugin;
  * the project's own policy — its criticality tiers, its routing table, its
    stop_for list and its declared defaults.

The charter without the policy was a measurable hole. Asked which paths this
project declares critical, a session answered "NOT IN MY INSTRUCTIONS": the
charter kept pointing at a file nobody had told the model to read. The declared
defaults are, by the design's own argument, the largest source of avoidable
interruptions — and they were reaching the model only inside /efficiency:plan-run,
which reads the file explicitly.

They go in from two hooks, the same file run twice (hooks/hooks.json): the charter
and everything else from the first, the policy alone from the second (`--policy`).
The harness delivers 10,000 characters of each hook whole and only a 2 KB preview
of more (§ 43), so one hook carrying both cut the policy of every project whose
policy was long, and the backlog with it.

Comments are stripped from the policy's frontmatter before injection. The shipped
template teaches through its comments, which is right on disk and pure waste in a
context window paid for at every session of every adopting project.

Never fatal: on any failure it prints nothing and exits 0. A session that starts
without this is worse than one that starts with it; a session that does not start
at all is worse than both.
"""

import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)
CHARTER = os.path.join(PLUGIN_ROOT, "AUTONOMY-CHARTER.md")
# Sections only some sessions need (§ 43): delivery and background shipping for a lane or a run,
# the economy/fast trade for a run that is active. An ordinary session is not charged for them.
CHARTER_LANE = os.path.join(PLUGIN_ROOT, "AUTONOMY-CHARTER-LANE.md")
CHARTER_RUN = os.path.join(PLUGIN_ROOT, "AUTONOMY-CHARTER-RUN.md")

# The harness hands the model a SessionStart injection whole up to 10,000 characters (characters,
# not bytes) and, above that, a preview of about 2,000 characters and a path (§ 43). The margin
# is for the harness's own framing of the text.
INJECTION_LIMIT = 9800

POLICY = os.path.join(".efficiency", "policy.md")
RUN = os.path.join(".efficiency", "run.md")
BACKLOG = os.path.join(".efficiency", "backlog.md")
TOOLS = os.path.join(".efficiency", "tools.md")
STATUSLINE = os.path.join(".efficiency", "statusline.py")

# Both files Claude Code merges project settings from. A status line declared in
# either one is installed, and only a project that has neither gets offered one.
SETTINGS = [os.path.join(".claude", "settings.json"),
            os.path.join(".claude", "settings.local.json")]

# Where these files lived before 0.4.0, when they were still under .claude/ and
# could therefore never be written by the model. An install that upgraded across
# that move has its policy in the old place and the plugin looking in the new
# one, which makes the framework go INERT without saying a word — the worst way
# for anything to fail. Detected here, loudly, and never migrated silently:
# moving a developer's files unasked is the invasive act this framework avoids.
LEGACY = [
    (os.path.join(".claude", "efficiency.md"), ".efficiency/policy.md"),
    (os.path.join(".claude", "efficiency.local.md"), ".efficiency/run.md"),
    (os.path.join(".claude", ".efficiency-autopilot.json"), ".efficiency/autopilot.json"),
]


def load_language():
    sys.path.insert(0, os.path.join(HERE, "lib"))
    import language
    return language


def frontmatter_value(path, key):
    """One frontmatter value, without pulling in a YAML parser for four lines."""
    try:
        with open(path, errors="replace") as fh:
            if fh.readline().strip() != "---":
                return None
            for line in fh:
                if line.strip() == "---":
                    return None
                if line.split(":", 1)[0].strip() == key:
                    return line.split(":", 1)[1].strip()
    except (OSError, IndexError):
        return None
    return None


def strip_comments(text):
    """Drop whole-line `#` comments from the policy's YAML frontmatter.

    Only the frontmatter: the markdown body holds the declared defaults, where a
    line starting with `#` is a heading and load-bearing. An inline `# ...` after
    a value is left alone too — quoting rules make stripping it unsafe for the
    sake of a few characters.
    """
    out, in_front, seen_fence = [], False, False
    for line in text.split("\n"):
        if line.strip() == "---" and not seen_fence:
            in_front, seen_fence = True, True
            out.append(line)
            continue
        if in_front and line.strip() == "---":
            in_front = False
            out.append(line)
            continue
        if in_front:
            stripped = line.strip()
            if stripped.startswith("#") or not stripped:
                continue
        out.append(line)
    return "\n".join(out)


def shared_backlog(project):
    """The project's one backlog, shared by every worktree and session of the repository.

    It lives in the git common directory (`<repo>/.git/efficiency/backlog.md`): the same file
    from the main checkout and from every worktree, in no tracked tree, so filing an entry
    never dirties a checkout and never waits for a branch to be integrated. A project with no
    git directory (or an unreadable one) falls back to the file the framework used before 0.36:
    `.efficiency/backlog.md`. `hooks/statusline.py` holds the same resolver, because it is
    copied into the project and cannot import this one; the selftest asserts they agree.
    """
    legacy = os.path.join(project, ".efficiency", "backlog.md")
    try:
        dotgit = os.path.join(project, ".git")
        if os.path.isdir(dotgit):
            common = dotgit
        else:
            with open(dotgit, errors="replace") as fh:
                first = fh.readline().strip()
            if not first.startswith("gitdir:"):
                return legacy
            gitdir = first[len("gitdir:"):].strip()
            if not os.path.isabs(gitdir):
                gitdir = os.path.join(project, gitdir)
            try:
                with open(os.path.join(gitdir, "commondir"), errors="replace") as fh:
                    common = os.path.join(gitdir, fh.read().strip())
            except OSError:
                common = gitdir   # a submodule's git directory is its own common directory
        return os.path.join(os.path.realpath(common), "efficiency", "backlog.md")
    except OSError:
        return legacy


def migrate_backlog(project, legacy, shared, lane):
    """Move a tracked `.efficiency/backlog.md` into the shared backlog. Returns a note for the model.

    Always merges (idempotent, touches no git state). Removes the file only where that is safe to do
    unasked: a lane, whose branch goes through the queue. Never fatal.
    """
    try:
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import backlog_migrate
        backlog_migrate.merge(legacy, shared)
        if not backlog_migrate.tracked(project, BACKLOG):
            return ""
        if lane and not backlog_migrate.retire(project, BACKLOG):
            return ""
        return ("The tracked `.efficiency/backlog.md` has been moved into the shared one: remove it in "
                "your next commit (`git rm .efficiency/backlog.md`), so the removal lands with your "
                "work through the queue. Nothing in it is lost.\n\n")
    except Exception:  # never fatal: the entries are read from both files either way
        return ""


def display_path(project, path):
    """A path as the developer reads it: relative to the project when it is inside it."""
    rel = os.path.relpath(path, project)
    return path if rel.startswith("..") else rel


def open_backlog(path):
    """(count, one-line summaries) of unclosed backlog entries.

    Fenced code blocks are skipped. The shipped template documents the entry
    format with a real-looking example inside a fence, and counting it reported a
    phantom item on day one — in a file whose only job is to be trusted about how
    much is outstanding.
    """
    items, fenced = [], False
    try:
        with open(path, errors="replace") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped.startswith("```"):
                    fenced = not fenced
                    continue
                if not fenced and stripped.startswith("- [ ]"):
                    items.append(stripped[5:].strip())
    except OSError:
        return 0, []
    return len(items), items


TOOLS_MAX_AGE_DAYS = 7
# The detection, relative to the plugin root. Under hooks/, because a release carries only the
# distributed roots (scripts/lib/distribution.py): from 0.30.0 to 0.54.3 it sat in scripts/, which
# no consumer receives, so no adopting project's inventory was ever refreshed.
DETECT_TOOLS = os.path.join("hooks", "detect-tools.sh")


def refresh_tools(project, plugin_root):
    """Write .efficiency/tools.md when it is missing or stale.

    The inventory used to be the adopter's job, via a script in the plugin's own
    directory. Measured: a session cannot read or execute anything outside the
    project it is working in, and it is never told where the plugin lives — so
    that instruction could not be followed by anyone.

    A hook has neither limitation. It knows CLAUDE_PLUGIN_ROOT and runs outside
    the model's permission surface, so the inventory writes itself and no adopter
    has to remember. Conditional on age because the detection shells out around
    twenty-five times, which is pointless at every session start.

    Launched DETACHED and never waited for. Measured 2026-10-21: on a machine
    with docling and marker installed the detection took 53 s, against this
    hook's 15 s timeout, so the hook was killed and the inventory never written.
    Capped per tool it takes about 11 s, still most of the budget, and a session
    start should not wait on it at all. The cost is that the session which writes
    the inventory does not see it; the next one does.
    """
    out = os.path.join(project, TOOLS)
    try:
        if os.path.exists(out):
            age = time.time() - os.path.getmtime(out)
            if age < TOOLS_MAX_AGE_DAYS * 86400:
                return
        script = os.path.join(plugin_root, DETECT_TOOLS)
        if not os.path.exists(script):
            return
        sys.path.insert(0, os.path.join(plugin_root, "hooks"))
        import lanes
        lanes.detach(["bash", script, project])
    except Exception:
        return  # never fatal: a missing inventory costs tokens, not the session


def refresh_statusline(project, plugin_root):
    """Copy hooks/statusline.py into the project, replacing an older copy.

    The status line is the framework's only continuously visible surface, and the
    command that paints it cannot name the plugin: measured, its environment has
    `CLAUDE_PROJECT_DIR` but **no `CLAUDE_PLUGIN_ROOT`**, and a plugin's install
    path is not stable enough to hard-code into a developer's settings anyway.

    So the script travels into the project, by the same rule that moved the tool
    inventory here: anything outside the project is unreachable from a session,
    and a hook is the one thing that can see both sides. Copied on content, not
    on age — a plugin upgrade must reach the status line the next session, and
    the file is small enough that comparing it costs nothing.
    """
    # ship.py travels with it, for the same reason and one more: the status line
    # imports it to read the shipping diary, and the model runs it to ship in the
    # background. Neither can name the plugin.
    if outdated(project, plugin_root) and os.path.exists(os.path.join(project, ".efficiency", "activity.py")):
        return
    copy_into(project, plugin_root, "statusline.py")
    copy_into(project, plugin_root, "ship.py")
    copy_into(project, plugin_root, "lanes.py")
    copy_into(project, plugin_root, "integrate.py")
    copy_into(project, plugin_root, "activity.py")
    exclude_tool(project, "activity.py")
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import activity
        activity.remember(project)
    except Exception:
        pass  # never fatal: the project is still found while a session is in it


def exclude_tool(project, name):
    """Keep a copied tool out of `git status` and of `git add -A`.

    `init` writes the `.gitignore` once, so a tool added by a later release is in no adopted
    project's list. `.git/info/exclude` is git's own place for a rule of this machine's: shared
    by every worktree, committed by nobody."""
    rule = "**/.efficiency/" + name   # a project may be adopted in a subdirectory
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ship
        common = ship.common_dir(project)
        if not common:
            return
        path = os.path.join(common, "info", "exclude")
        text = open(path, errors="replace").read() if os.path.exists(path) else ""
        if rule in text.splitlines():
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as fh:   # a last line with no newline is a rule of the developer's
            fh.write(("\n" if text and not text.endswith("\n") else "") + rule + "\n")
    except Exception:
        return  # never fatal: an untracked file is a nuisance, not a broken session


def isolation_line(project, plugin_root):
    """Tell a session opened in the main checkout to move into a worktree.

    The developer opens several sessions in the same folder; in one checkout
    their edits and commits mix (§ 31). Said here, near the top, because the
    harness shows the model a 2 KB preview of this injection; the PreToolUse
    hook refuses the first edit with the same steps, which is what measured
    3 of 3 where this alone measured 2 of 3. A lane, already in its worktree,
    is never told."""
    try:
        sys.path.insert(0, os.path.join(plugin_root, "hooks"))
        import lanes
        if not lanes.in_main_checkout(project) or not lanes.isolation_in_force(project):
            return ""
        if lanes.isolation_mode(project) == "auto":
            # Nothing to tell before the work is known: the first change decides
            # (PreToolUse), and a refusal carries the same steps as below.
            return ""
        return "# Work in a worktree of your own\n\n%s\n\n---\n\n" % lanes.isolation_text(project)
    except Exception:
        return ""


def is_lane(project, plugin_root):
    """True in a linked worktree of a git repository: a lane, or a session that moved into one.

    The main checkout and a folder with no git are not lanes. A lane is the session that has to
    deliver its own work, so it is the one that gets the delivery section (§ 43)."""
    try:
        sys.path.insert(0, os.path.join(plugin_root, "hooks"))
        import lanes
        return bool(lanes.toplevel(project)) and not lanes.in_main_checkout(project)
    except Exception:
        return False


def read_text(path):
    try:
        with open(path, errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def prepare_lane(project, plugin_root):
    """Keep the commit-signing hook current, and set a new lane's worktree up.

    The git hook is refreshed only if it is already ours: installing one is the
    developer's decision, taken at /efficiency:init. A lane's worktree is a fresh
    checkout with no dependencies installed, so the policy's `worktree_setup`
    runs once per worktree — through ship.py, detached, so a slow `npm ci`
    neither holds the session start nor loses its outcome if it fails."""
    try:
        sys.path.insert(0, os.path.join(plugin_root, "hooks"))
        import lanes
        lanes.refresh_hook(project)
        if os.sep + os.path.join(".claude", "worktrees") + os.sep in project + os.sep:
            lanes.start_worktree_setup(project, os.path.join(plugin_root, "hooks", "ship.py"))
    except Exception:
        return  # never fatal: an unset-up lane fails its gate loudly enough


def version_of(plugin_root):
    try:
        with open(os.path.join(plugin_root, ".claude-plugin", "plugin.json")) as fh:
            return [int(n) for n in json.load(fh)["version"].split(".")]
    except Exception:
        return []


def outdated(project, plugin_root):
    """True when a newer plugin has already put its tools in this project, within the last days.

    A session keeps the plugin it was opened with, and runs this again at every /clear and
    compaction: one left open for a day wrote its old tools over the new ones, and the queue went
    back to rules the project had moved past. Bounded in time, so a plugin rolled back on purpose
    gets its own tools again."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ship
        mine, common = version_of(plugin_root), ship.common_dir(project)
        if not mine or not common:
            return False
        key = hashlib.sha1(os.path.realpath(project).encode()).hexdigest()[:12]
        path = os.path.join(common, "efficiency", "tools-%s.json" % key)
        seen = ship.read(path) or {}
        if (seen.get("version") or []) > mine and time.time() - seen.get("at", 0) < 3 * 86400:
            return True
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ship.write(path, {"version": mine, "at": time.time()})
    except Exception:
        pass
    return False


def copy_into(project, plugin_root, name):
    src = os.path.join(plugin_root, "hooks", name)
    dst = os.path.join(project, ".efficiency", name)
    try:
        wanted = open(src, "rb").read()
    except OSError:
        return
    try:
        if os.path.exists(dst) and open(dst, "rb").read() == wanted:
            return
        with open(dst, "wb") as fh:
            fh.write(wanted)
        os.chmod(dst, 0o755)
    except OSError:
        return  # never fatal: a stale status line is better than a dead session


def statusline_declared(project):
    """True when either settings file already declares a `statusLine`.

    An existing one is never touched. A developer who has built their own status
    line has made exactly the decision this framework otherwise argues for, and
    overwriting it to say the same thing differently would be the rudest possible
    way to deliver a reminder.
    """
    for name in SETTINGS:
        try:
            with open(os.path.join(project, name), errors="replace") as fh:
                if json.load(fh).get("statusLine"):
                    return True
        except (OSError, ValueError):
            continue
    return False


def available_tools(path):
    """The `name — purpose` half of each available tool, versions dropped.

    Only the "Available" section, and only up to "Not installed": what is absent
    is worth knowing when something needs it, not worth paying for at the start
    of every session. Versions are dropped for the same reason — they are in the
    file when anyone wants them.
    """
    lines, inside = [], False
    try:
        with open(path, errors="replace") as fh:
            for line in fh:
                if line.startswith("## Available"):
                    inside = True
                    continue
                if line.startswith("## "):
                    inside = False
                    continue
                if inside and line.startswith("- `"):
                    lines.append(line.rstrip().split(" · ")[0])
    except OSError:
        return []
    return lines


def fit_policy(policy, limit=INJECTION_LIMIT):
    """The policy block, whole when it fits one hook's output, its frontmatter and a pointer when not.

    The policy has a SessionStart hook of its own because the harness counts its 10,000 characters
    per hook (§ 43): this one carries nothing else, so only a policy that alone passes the limit
    gets here. Its frontmatter is what a session decides with (tiers, routing, gate, stop reasons);
    the body is prose that a session can read when it needs it, rather than lose entirely to a
    2 KB preview.
    """
    head = ("# This project's efficiency policy\n\n"
            "From `.efficiency/policy.md`: its tiers, routing, the only reasons it accepts "
            "for stopping, and the defaults that answer questions you would otherwise ask.\n\n")
    whole = head + policy
    if len(whole) <= limit:
        return whole
    parts = policy.split("\n---", 1) if policy.lstrip().startswith("---") else ["", policy]
    front = parts[0] + "\n---\n" if parts[0] else ""
    pointer = ("\n**Only the frontmatter is above**: the whole policy is %d characters, over what one "
               "injection carries whole. Its body (declared defaults and prose) is in "
               "`.efficiency/policy.md`; **read it before a decision it might answer**.\n" % len(policy))
    text = head + front + pointer
    if len(text) > limit:   # a frontmatter alone over the limit: its head, and the pointer
        text = head + front[:limit - len(head) - len(pointer) - 40] + "\n…(cut)\n" + pointer
    return text


def emit_policy(project):
    """`--policy`: print the project's policy and nothing else, and touch nothing.

    The second SessionStart hook in hooks.json. It runs beside the first, so it has no side effect
    of its own: the backlog migration, the status line and the tools inventory are the first one's.
    A policy written under an older release is injected as upgraded (hooks/lib/policy_upgrade.py),
    except in a lane, whose diff is its brief's; the notice that asks for the rewrite is the first
    hook's. The policy is the project's own file, so a failure to read it costs nothing else.
    """
    try:
        policy = open(os.path.join(project, POLICY), errors="replace").read()
    except OSError:
        return 0
    if not is_lane(project, PLUGIN_ROOT):
        try:
            sys.path.insert(0, os.path.join(HERE, "lib"))
            import policy_upgrade
            policy = policy_upgrade.upgraded(policy)[0]
        except Exception:
            pass  # never fatal: an old policy still works as it did
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": fit_policy(strip_comments(policy)),
    }}))
    return 0


def main():
    policy_only = "--policy" in sys.argv[1:]
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        payload = {}

    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""
    if not project or not os.path.isdir(project):
        return 0

    if not os.path.exists(os.path.join(project, POLICY)):
        stale = [(old, new) for old, new in LEGACY
                 if os.path.exists(os.path.join(project, old))]
        if stale and not policy_only:
            moves = "\n".join("  - `%s` → `%s`" % (old, new) for old, new in stale)
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": (
                    "# ⚠ This project's efficiency framework is INERT after an upgrade\n\n"
                    "It was set up before 0.4.0, when these files lived under `.claude/`. They moved "
                    "because **Claude Code refuses writes into `.claude/`**, which meant the model "
                    "could never tick a task closed, append to the run log, or arm the autopilot at "
                    "all.\n\n"
                    "Found in the old place:\n\n%s\n\n"
                    "Until they move, nothing fires: no charter, no policy, no guards, and no "
                    "warning other than this one. **Tell the developer in your first reply**, and "
                    "offer to run `/efficiency:init`, which migrates them. Do not move their files "
                    "without asking." % moves),
            }}))
        return 0  # not adopted here, or adopted at a version whose files have moved

    core = read_text(CHARTER)
    if not core:
        return 0
    if policy_only:
        return emit_policy(project)

    # Which sections this session is charged for (§ 43). A lane delivers its own work; a run that
    # is active trades money for time; every other session gets the core and nothing it will not use.
    run_path = os.path.join(project, RUN)
    run_status = (frontmatter_value(run_path, "status") or "").upper() if os.path.exists(run_path) else ""
    lane = is_lane(project, PLUGIN_ROOT)
    delivery = read_text(CHARTER_LANE) if (lane or run_status == "ACTIVE") else ""
    economy = read_text(CHARTER_RUN) if run_status == "ACTIVE" else ""
    # The core goes first, with the verdict rule at its head. A lane's one sentence about delivering
    # (hooks/lib/lanerule.py) sits above it, with the language line, so both essentials are inside
    # the 2 KB preview a too-long injection is cut to; the long sections follow.
    lane_head = ""
    if lane:
        try:
            sys.path.insert(0, os.path.join(HERE, "lib"))
            import lanerule
            lane_head = "# This session is a lane\n\n%s\n\n---\n\n" % lanerule.LANE_RULE
        except ImportError:
            pass

    # A policy written under an older release is brought up to date here, not by a re-run of init
    # nobody makes (hooks/lib/policy_upgrade.py) — in what is injected, never on disk: a file this
    # hook rewrote sat uncommitted in the main checkout, and a dirty main checkout pauses the
    # integration queue for every session (G-UPGRADE-DIRTY-CHECKOUT). The session writes it where
    # it delivers from. Not in a lane: its diff is its brief's, and the main checkout's session
    # carries the upgrade.
    upgrade_block = ""
    if not lane:
        try:
            sys.path.insert(0, os.path.join(HERE, "lib"))
            import policy_upgrade
            policy_path = os.path.join(project, POLICY)
            _text, applied = policy_upgrade.upgraded(open(policy_path, errors="replace").read())
            upgrade_block = policy_upgrade.notice(
                applied, policy_upgrade.due(policy_path), POLICY,
                "python3 %s" % os.path.join(HERE, "lib", "policy_upgrade.py"))
        except Exception:
            upgrade_block = ""  # never fatal: an old policy still works as it did


    # The backlog goes FIRST and loudly. Its whole purpose is work deferred to a
    # fresh session, and a deferral nobody is reminded of is just a deletion with
    # extra steps. The model is asked to surface it once, briefly, rather than
    # left to decide whether it is worth mentioning.
    # Two files can hold entries: the shared one, and `.efficiency/backlog.md` in a project that
    # adopted before the backlog moved out of the tracked tree. Both are read; new entries go to
    # the shared one.
    shared = shared_backlog(project)
    legacy = os.path.join(project, BACKLOG)
    # A tracked backlog is moved into the shared one by this hook, with no one asked: the
    # entries are merged in every session, and the file is removed — a commit that goes through
    # the queue with the lane's own work — only in a lane, on its own branch, with the file itself committed.
    # Anywhere else the session is told to remove it in its next commit.
    retire_note = ""
    if os.path.realpath(legacy) != os.path.realpath(shared) and os.path.exists(legacy):
        retire_note = migrate_backlog(project, legacy, shared, lane)
    count, items = open_backlog(shared)
    if os.path.realpath(legacy) != os.path.realpath(shared):
        n, more_items = open_backlog(legacy)
        # entries already merged are in both files, open or closed in the shared one: count each once
        try:
            sys.path.insert(0, os.path.join(HERE, "lib"))
            import backlog_migrate
            seen = {backlog_migrate.key(l) for _c, l in backlog_migrate.entries(shared)}
            more_items = [i for i in more_items if backlog_migrate.key("- [ ] " + i) not in seen]
        except ImportError:
            more_items = [i for i in more_items if i not in items]
        count, items = count + len(more_items), items + more_items

    def backlog_block(compact):
        if not count:
            return ""
        if compact:
            # Over the injection limit: the count and the instruction stay, the list is left to the
            # status line and to the file (§ 43).
            shown, more = "", ""
        else:
            shown = "\n".join("  - %s" % i for i in items[:5]) + "\n\n"
            more = "\n  …and %d more" % (count - 5) if count > 5 else ""
        return ("# ⚠ %d open backlog item(s) in this project\n\n"
                "From `%s` (shared by every worktree) — work earlier sessions deliberately deferred so it "
                "could be done with a clear head:\n\n%s%s\n\n"
                "**Tell the developer this once, in your first reply, in no more than two lines.** "
                "Do not start on any of it unless they ask: these were set aside on purpose, and "
                "picking one up uninvited is the scope creep the deferral existed to prevent.\n\n"
                "%s---\n\n" % (count, display_path(project, shared), shown, more, retire_note))

    # The dialogue language goes above everything, the backlog included: it decides the language of
    # every reply in the session.
    head = (load_language().session_line(project) + isolation_line(project, PLUGIN_ROOT)
            + lane_head)

    # The backlog is also published continuously, under the prompt, by a status
    # line — because announcing it here once is demonstrably not enough. The script is refreshed
    # unconditionally; wiring it into settings stays the developer's call.
    refresh_statusline(project, PLUGIN_ROOT)
    prepare_lane(project, PLUGIN_ROOT)
    statusline_offer = ""
    if (not statusline_declared(project)
            and (frontmatter_value(os.path.join(project, POLICY), "statusline")
                 or "").lower() != "off"):
        statusline_offer = ("\n\n---\n\n# The backlog is not permanently visible here\n\n"
                 "This project has no `statusLine`, so the backlog above is announced once per "
                 "session and then scrolls away. `.efficiency/statusline.py` is already in place "
                 "and prints the open count and the top three items under the prompt, re-rendered "
                 "on every update.\n\n"
                 "**Offer it once, in one line, then drop the subject.** It takes effect "
                 "immediately — a status line is read live, unlike a hook. To install, merge into "
                 "`.claude/settings.json`:\n\n"
                 "```json\n"
                 "{\n"
                 "  \"statusLine\": {\n"
                 "    \"type\": \"command\",\n"
                 "    \"command\": \"python3 \\\"$CLAUDE_PROJECT_DIR/.efficiency/statusline.py\\\"\",\n"
                 "    \"padding\": 0\n"
                 "  }\n"
                 "}\n"
                 "```\n\n"
                 "If they decline, add `statusline: off` to the frontmatter of "
                 "`.efficiency/policy.md` so this is never raised again.\n")

    refresh_tools(project, PLUGIN_ROOT)
    tools = available_tools(os.path.join(project, TOOLS))
    tools_block = ""
    if tools:
        tools_block = ("\n\n---\n\n# Operational tools already on this machine\n\n"
                 "From `.efficiency/tools.md`. **Use these instead of writing a script to do the "
                 "same thing**; a tool not listed here is not installed.\n\n" + "\n".join(tools) + "\n")

    where_block = ("\n\n---\n\n# Where this plugin lives\n\n`%s`\n\n"
             "You cannot read or execute anything in there (outside the directory this session may "
             "touch); the path is for commands you hand the developer: "
             "`bash %s/scripts/check-install.sh .` checks this project's install. Everything you "
             "need yourself is inside the project, put there by these hooks.\n"
             % (PLUGIN_ROOT, PLUGIN_ROOT))

    run_block = ""
    if run_status == "ACTIVE":
        task = frontmatter_value(run_path, "current_task") or "unknown"
        run_block = ("\n\n## A run is active right now\n\n"
                     "`.efficiency/run.md` holds an approved run, currently on **%s**. "
                     "The autopilot will refuse to end the turn while tasks remain open and the "
                     "gate is green, so keep working through the list.\n" % task)
    elif run_status == "BLOCKED":
        reason = frontmatter_value(run_path, "blocked_reason") or "no reason recorded"
        run_block = ("\n\n## A run is BLOCKED and needs the developer\n\n"
                     "`.efficiency/run.md` stopped on its own: %s\n\n"
                     "Do not resume it silently — this is one of the interruptions the charter "
                     "says is genuinely theirs.\n" % reason)

    # Whole up to the harness's limit, a 2 KB preview above it (§ 43): so what does not fit is
    # shed in a fixed order, cheapest to lose first, never the core or the run. The policy is not
    # here: the limit is per hook, so it is carried by a hook of its own (`--policy`, emit_policy).
    # The upgrade notice is never shed: the projects it is for are the old ones, and it is gone once
    # they are current.
    def assemble(level):
        # Last resort (5): the long lane and run sections go; a lane keeps its one sentence at the
        # head and at every prompt, and the refusal of a bare push carries the ship.py command.
        sections = "" if level >= 5 else "".join("\n\n---\n\n" + t for t in (delivery, economy) if t)
        return (head + backlog_block(level >= 4) + upgrade_block + core + sections
                + ("" if level >= 1 else statusline_offer)
                + ("" if level >= 2 else tools_block)
                + ("" if level >= 3 else where_block) + run_block)

    level = 0
    text = assemble(level)
    while len(text) > INJECTION_LIMIT and level < 5:
        level += 1
        text = assemble(level)

    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart",
        "additionalContext": text,
    }}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
