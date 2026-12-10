#!/usr/bin/env python3
"""Selftest for hooks/lanes.py and everything that reads its registry.

    python3 hooks/lanes.py --selftest

Each case runs the real scripts as subprocesses in a real git repository. Only
`claude` is fake, first on PATH: it records its arguments, creates the worktree
and branch `claude --bg --worktree` creates, answers `agents --json` from a
fixture, and — as measured once in § 27 — its `rm` leaves the worktree behind,
so `close` has to notice. Git is real, so the commit signature is tested by
committing.

A guard without a case that shows it firing is decorative (CLAUDE.md rule 4).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LANES = os.path.join(HERE, "lanes.py")
STATUSLINE = os.path.join(HERE, "statusline.py")
PRETOOL = os.path.join(HERE, "autopilot-pretool.py")
SESSION_START = os.path.join(HERE, "session-start.py")

RESULTS = []

FAKE_CLAUDE = r'''#!/bin/sh
echo "claude $*" >> "$FAKE_LOG"
case "$1" in
  --bg)
    name=""; prev=""
    for a in "$@"; do [ "$prev" = "--worktree" ] && name="$a"; prev="$a"; done
    git worktree add -q ".claude/worktrees/$name" -b "worktree-$name" >/dev/null 2>&1
    echo "backgrounded · ab12cd34"
    ;;
  agents) cat "$FAKE_AGENTS" 2>/dev/null || echo "[]" ;;
  stop) echo "stopped $2" ;;
  rm) echo "removed $2" ;;
esac
'''


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))


class Repo:
    def __init__(self, policy_extra=""):
        self.root = tempfile.mkdtemp(prefix="lanes-selftest-")
        self.dir = os.path.join(self.root, "repo")
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.dir)
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "claude"), "w") as fh:
            fh.write(FAKE_CLAUDE)
        os.chmod(os.path.join(self.bin, "claude"), 0o755)
        self.log = os.path.join(self.root, "claude.log")
        self.agents_file = os.path.join(self.root, "agents.json")
        self.env = dict(os.environ)
        for k in ("CLAUDE_CODE_SESSION_ID", "EFFICIENCY_LANES_DIR", "EFFICIENCY_SHIP_DIR"):
            self.env.pop(k, None)
        self.env.update({
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_LOG": self.log, "FAKE_AGENTS": self.agents_file,
            "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "d@x", "GIT_COMMITTER_NAME": "Dev",
            "GIT_COMMITTER_EMAIL": "d@x", "CLAUDE_PROJECT_DIR": self.dir, "NO_COLOR": "1",
            "COLUMNS": "200",
        })
        self.git("init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.dir, ".efficiency"))
        with open(os.path.join(self.dir, ".efficiency", "policy.md"), "w") as fh:
            fh.write("---\ngate: \"true\"\nlanes:\n  lane_permission_mode: default\n%s---\n" % policy_extra)
        with open(os.path.join(self.dir, ".gitignore"), "w") as fh:
            fh.write(".claude/worktrees/\n.efficiency/ship.py\n.efficiency/lanes.py\n"
                     ".efficiency/statusline.py\n.efficiency/.worktree-setup\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "init")

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.dir, capture_output=True,
                              text=True, env=self.env, timeout=30)

    def lanes(self, *args, cwd=None, sid=None):
        env = dict(self.env)
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        p = subprocess.run([sys.executable, LANES] + list(args), cwd=cwd or self.dir,
                           capture_output=True, text=True, env=env, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def agents(self, rows):
        with open(self.agents_file, "w") as fh:
            json.dump(rows, fh)

    def record(self, name):
        common = self.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
        try:
            return json.load(open(os.path.join(common, "efficiency", "lanes", name + ".json")))
        except (OSError, ValueError):
            return None

    def open_lane(self, name="alpha", sid="ORIGIN-1"):
        self.agents([{"id": "ab12cd34", "sessionId": "LANE-%s" % name, "kind": "background",
                      "status": "busy", "state": "working"}])
        return self.lanes("open", name, "--model", "sonnet", "--", "do the thing", sid=sid)

    def statusline(self, sid=None):
        env = dict(self.env)
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        return subprocess.run([sys.executable, STATUSLINE], input=json.dumps({"cwd": self.dir}),
                              capture_output=True, text=True, env=env, timeout=30).stdout

    def notify(self, session, message, transcript):
        payload = {"hook_event_name": "Notification", "session_id": session, "message": message,
                   "transcript_path": transcript, "cwd": self.dir}
        return subprocess.run([sys.executable, LANES, "--hook", "notification"],
                              input=json.dumps(payload), capture_output=True, text=True,
                              env=self.env, timeout=30)

    def done(self):
        subprocess.run(["git", "worktree", "prune"], cwd=self.dir, capture_output=True)
        shutil.rmtree(self.root, ignore_errors=True)


def case_open():
    r = Repo()
    code, out = r.open_lane()
    rec = r.record("alpha")
    calls = open(r.log).read()
    check("open starts a --bg --worktree session with the routed model and the policy's permission mode",
          code == 0 and "claude --bg --worktree alpha --model sonnet --permission-mode default -- do the thing" in calls,
          "code=%s out=%r calls=%r" % (code, out, calls))
    check("open registers the lane with its own session and the ORIGIN session that opened it",
          rec and rec["session"] == "LANE-alpha" and rec["origin"] == "ORIGIN-1"
          and rec["branch"] == "worktree-alpha" and rec["status"] == "open" and rec["base"] == "main",
          "rec=%r" % rec)
    code, out = r.open_lane()
    check("a lane that is already open is not opened twice", code != 0 and "already open" in out, out)
    code, out = r.lanes("open", "Bad Name", "--model", "sonnet", "--", "x")
    check("a lane name that is not a safe branch name is refused", code != 0, out)
    r.done()


def case_waiting_and_status_line():
    r = Repo()
    r.open_lane()
    transcript = os.path.join(r.root, "lane.jsonl")
    open(transcript, "w").close()
    os.utime(transcript, (time.time() - 60, time.time() - 60))
    quiet = r.statusline(sid="ORIGIN-1")
    r.notify("LANE-alpha", "Claude needs your permission to use Bash", transcript)
    loud = r.statusline(sid="ORIGIN-1")
    rec = r.record("alpha")
    check("a lane's Notification marks it waiting on a permission",
          rec.get("waiting") == "permission" and rec.get("transcript") == transcript, "rec=%r" % rec)
    check("the status line says which lane waits for the developer, and on what",
          "🛣 1 lane(s): alpha" in quiet and "waiting for you: alpha (permission)" in loud,
          "quiet=%r loud=%r" % (quiet, loud))
    later = time.time() + 30
    os.utime(transcript, (later, later))
    check("activity in the lane's transcript after the notification clears the waiting mark",
          "waiting for you" not in r.statusline(sid="ORIGIN-1"))
    r.notify("SOMEONE-ELSE", "Claude needs your permission", transcript)
    check("a Notification from a session that is not a lane writes nothing",
          r.record("alpha").get("waiting_at") == rec.get("waiting_at"))
    r.done()


def case_close():
    r = Repo()
    r.open_lane()
    wt = os.path.join(r.dir, ".claude", "worktrees", "alpha")
    with open(os.path.join(wt, "feature.txt"), "w") as fh:
        fh.write("x\n")
    r.git("add", "feature.txt", cwd=wt)
    r.git("commit", "-q", "-m", "feat: the thing\n\nDone: feature.txt. Left: nothing.", cwd=wt)
    code, out = r.lanes("close", "alpha")
    check("close refuses a lane whose branch is not merged into its base",
          code != 0 and "not merged" in out and os.path.isdir(wt), out)
    r.git("merge", "-q", "--ff-only", "worktree-alpha")
    code, out = r.lanes("close", "alpha")
    rec = r.record("alpha")
    check("close of a merged lane removes the worktree even when rm left it behind (§ 27)",
          code == 0 and not os.path.isdir(wt)
          and r.git("rev-parse", "-q", "--verify", "worktree-alpha").returncode != 0, out)
    check("close records the tip, the base and the handoff from the last commit",
          rec["status"] == "closed" and "Left: nothing." in rec["handoff"] and rec["tip"],
          "rec=%r" % rec)
    code, out = r.lanes("resume", "alpha")
    check("resume prints a forked resume of the lane's session, from the main checkout",
          code == 0 and "claude --resume LANE-alpha --fork-session" in out, out)
    r.done()


def case_abandon():
    r = Repo()
    r.open_lane("beta")
    wt = os.path.join(r.dir, ".claude", "worktrees", "beta")
    with open(os.path.join(wt, "draft.txt"), "w") as fh:
        fh.write("x\n")
    code, out = r.lanes("close", "beta", "--abandon")
    check("even --abandon never throws away uncommitted work",
          code != 0 and os.path.exists(os.path.join(wt, "draft.txt")), out)
    r.git("add", "draft.txt", cwd=wt)
    r.git("commit", "-q", "-m", "draft", cwd=wt)
    # The framework's own cache, untracked in a project adopted before it was
    # gitignored, is not work: it must not hold a lane open (found live).
    with open(os.path.join(wt, ".efficiency", "midturn-cache.json"), "w") as fh:
        fh.write("{}")
    tip = r.git("rev-parse", "worktree-beta").stdout.strip()
    code, out = r.lanes("close", "beta", "--abandon")
    rec = r.record("beta")
    check("--abandon closes an unmerged lane, keeps its tip and says how to get it back",
          code == 0 and rec["status"] == "abandoned" and rec["tip"] == tip and tip in out
          and not os.path.isdir(wt), out)
    r.done()


def case_git_hook():
    r = Repo()
    code, out = r.lanes("install-git-hook")
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    hook = os.path.join(common, "hooks", "prepare-commit-msg")
    check("install-git-hook installs the signer in the common hooks directory",
          code == 0 and os.access(hook, os.X_OK), out)
    r.open_lane()
    wt = os.path.join(r.dir, ".claude", "worktrees", "alpha")

    def commit(cwd, sid, name):
        env = dict(r.env)
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        with open(os.path.join(cwd, name), "w") as fh:
            fh.write(name)
        subprocess.run(["git", "add", name], cwd=cwd, env=env, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "change " + name], cwd=cwd, env=env, capture_output=True)
        return subprocess.run(["git", "log", "-1", "--format=%B"], cwd=cwd, env=env,
                              capture_output=True, text=True).stdout

    lane_msg = commit(wt, "LANE-alpha", "a.txt")
    check("a lane's commit is signed with its session, its lane and its origin",
          "Claude-Session: LANE-alpha" in lane_msg and "Claude-Lane: alpha" in lane_msg
          and "Claude-Origin: ORIGIN-1" in lane_msg, lane_msg)
    team_msg = commit(r.dir, "ORIGIN-1", "b.txt")
    check("a team's own commit is signed with its session only",
          "Claude-Session: ORIGIN-1" in team_msg and "Claude-Lane" not in team_msg, team_msg)
    human_msg = commit(r.dir, None, "c.txt")
    check("a person's commit is left exactly as written", "Claude-" not in human_msg, human_msg)
    r.done()


def case_git_hook_respects_others():
    r = Repo()
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    hook = os.path.join(common, "hooks", "prepare-commit-msg")
    with open(hook, "w") as fh:
        fh.write("#!/bin/sh\necho theirs\n")
    code, out = r.lanes("install-git-hook")
    check("install-git-hook never overwrites someone else's prepare-commit-msg",
          code != 0 and open(hook).read() == "#!/bin/sh\necho theirs\n", out)
    os.remove(hook)
    r.git("config", "core.hooksPath", ".husky")
    code, out = r.lanes("install-git-hook")
    check("with core.hooksPath set, it installs nothing and says what to add instead",
          code != 0 and "core.hooksPath" in out and not os.path.exists(hook), out)
    r.done()


def case_hook_refresh():
    r = Repo()
    r.lanes("install-git-hook")
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    hook = os.path.join(common, "hooks", "prepare-commit-msg")
    first, second = open(hook).read().split("\n", 2)[:2]
    with open(hook, "w") as fh:
        fh.write("%s\n%s\n# an older version\n" % (first, second))
    sys.path.insert(0, HERE)
    import lanes
    cwd = os.getcwd()
    os.chdir(r.dir)
    try:
        lanes.refresh_hook(r.dir)
    finally:
        os.chdir(cwd)
    check("an outdated signer of ours is refreshed to the plugin's version",
          "an older version" not in open(hook).read() and "def git_hook" in open(hook).read())
    r.done()


def case_subagent_worktree_is_equipped():
    r = Repo()
    agent_wt = os.path.join(r.dir, ".claude", "worktrees", "agent-a1")
    r.git("worktree", "add", "-q", agent_wt, "-b", "agent-a1")
    payload = {"hook_event_name": "PreToolUse", "session_id": "S", "agent_id": "a1",
               "tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": agent_wt,
               "transcript_path": os.path.join(r.root, "t.jsonl")}
    subprocess.run([sys.executable, PRETOOL], input=json.dumps(payload), capture_output=True,
                   text=True, env=r.env, timeout=30)
    shipped = os.path.join(agent_wt, ".efficiency", "ship.py")
    check("a subagent's worktree gets ship.py on its first tool call",
          os.path.exists(shipped) and open(shipped).read() == open(os.path.join(HERE, "ship.py")).read())
    own = dict(payload, agent_id=None, cwd=r.dir)
    subprocess.run([sys.executable, PRETOOL], input=json.dumps(own), capture_output=True,
                   text=True, env=r.env, timeout=30)
    check("the session's own tool calls copy nothing",
          not os.path.exists(os.path.join(r.dir, ".efficiency", "lanes.py")))
    r.done()


def case_worktree_setup():
    r = Repo(policy_extra="  worktree_setup: \"echo set-up > setup-ran.txt\"\n")
    wt = os.path.join(r.dir, ".claude", "worktrees", "beta")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-beta")
    env = dict(r.env, CLAUDE_PROJECT_DIR=wt)
    jobs = os.path.join(r.root, "jobs")
    env["EFFICIENCY_SHIP_DIR"] = jobs

    def start():
        subprocess.run([sys.executable, SESSION_START], input=json.dumps({"cwd": wt}),
                       capture_output=True, text=True, env=env, timeout=30)
    start()
    end = time.time() + 10
    while time.time() < end and not os.path.exists(os.path.join(wt, "setup-ran.txt")):
        time.sleep(0.2)
    time.sleep(0.5)
    ran = os.path.exists(os.path.join(wt, "setup-ran.txt"))
    recorded = [n for n in os.listdir(jobs) if n.endswith(".json")] if os.path.isdir(jobs) else []
    check("a new lane's worktree runs worktree_setup once, through ship.py",
          ran and len(recorded) == 1, "ran=%s jobs=%r" % (ran, recorded))
    start()
    time.sleep(1)
    again = [n for n in os.listdir(jobs) if n.endswith(".json")] if os.path.isdir(jobs) else []
    check("and never twice", len(again) == 1, "jobs=%r" % again)
    main_env = dict(r.env, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "jobs-main"))
    subprocess.run([sys.executable, SESSION_START], input=json.dumps({"cwd": r.dir}),
                   capture_output=True, text=True, env=main_env, timeout=30)
    time.sleep(1)
    check("the main checkout is never set up as a lane",
          not os.path.exists(os.path.join(r.root, "jobs-main")))
    r.done()


CASES = [case_open, case_waiting_and_status_line, case_close, case_abandon, case_git_hook,
         case_git_hook_respects_others, case_hook_refresh, case_subagent_worktree_is_equipped,
         case_worktree_setup]


def run():
    for c in CASES:
        try:
            c()
        except Exception as exc:   # a crashing case is a failing case, not a crashing suite
            check(c.__name__, False, "raised %r" % exc)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "\n      " + str(detail)[:600]))
    print("%d check(s), %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
