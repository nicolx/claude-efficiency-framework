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

# A selftest must never raise a banner on the developer's screen; the cases that test the
# notifier name their own (EFFICIENCY_NOTIFIER) and clear this.
os.environ.setdefault("EFFICIENCY_NO_NOTIFY", "1")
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



def seed_inventory(root):
    """Write the tools inventory session-start would otherwise detect, as selftest.py does.

    Without it, every case that runs session-start launches the real detection, detached: it asks
    each tool installed on this machine for its version (docling and marker take most of a minute
    of CPU each), and it outlives the case. Measured: up to 21 at once during these two suites.
    Excluded from git, so the repo's status is what the case made it.
    """
    with open(os.path.join(root, ".efficiency", "tools.md"), "w") as fh:
        fh.write("# Operational tools on this machine\n\nNone recorded: a selftest fixture.\n")
    if os.path.isdir(os.path.join(root, ".git")):   # a worktree shares the main checkout's
        exclude = os.path.join(root, ".git", "info", "exclude")
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        with open(exclude, "a") as fh:
            fh.write("\n**/.efficiency/tools.md\n")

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
        seed_inventory(self.dir)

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


def tree(top):
    """Everything under `top`, by content: what "it did nothing" is checked against."""
    found = {}
    for base, _, names in os.walk(top):
        for n in names:
            with open(os.path.join(base, n), "rb") as fh:
                found[os.path.relpath(os.path.join(base, n), top)] = fh.read()
    return found


def refuses_what_it_does_not_know(check, module, repo):
    """Every subcommand of `module`, asked for help or given an option it has not: nothing happens.

    Shared by the selftests of the three scripts that dispatch through lanes.dispatch."""
    script, state = module.__file__, os.path.join(repo.dir, ".git", "efficiency")
    tool = os.path.basename(script)

    def call(*args):
        p = subprocess.run([sys.executable, script] + list(args), cwd=repo.dir, env=repo.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        return p.returncode, p.stdout, p.stderr

    text = module.__doc__.split("\n\n")[1]
    before, refs = tree(state), repo.git("for-each-ref")
    bad = []
    for args in [["--help"], ["-h"]] + [[name, "--help"] for name in module.COMMANDS]:
        code, out, err = call(*args)
        if code or err or out.strip("\n") != text.strip("\n"):
            bad.append((args, code, out[:80], err[:80]))
    check("%s: --help prints the usage on stdout and exits 0, at every level" % tool, not bad, str(bad))
    bad = []
    wrong = [("--nope", [name, "--nope"]) for name in module.COMMANDS] + [("nope", ["nope"])]
    for name, (_, options) in module.COMMANDS.items():
        for o in [o.partition("=")[0] for o in options.split() if "=" in o]:
            wrong.append((o, [name, o]))
            if o != "-m":   # a message is taken whatever it is
                wrong += [(o, [name, o, "--", "x"]), (o, [name, o, "--nope"])]
    for named, args in wrong:
        code, out, err = call(*args)
        if code != 2 or out or named not in (err.splitlines() or [""])[0] or text.strip("\n") not in err:
            bad.append((args, code, out[:80], err[:80]))
    check("%s: an unknown or incomplete option is named on stderr, exit 2" % tool, not bad, str(bad))
    after = tree(state)
    check("%s: neither runs the subcommand" % tool,
          after == before and str(repo.git("for-each-ref")) == str(refs),
          str([k for k in set(after) | set(before) if after.get(k) != before.get(k)]))
    missing = [w for name, (_, options) in module.COMMANDS.items()
               for w in [name] + [o.partition("=")[0] for o in options.split()] if w not in text]
    check("%s: the usage names every subcommand and option" % tool, not missing, str(missing))


def case_options_before_the_command_runs():
    sys.path.insert(0, HERE)
    import lanes
    r = Repo()
    r.open_lane()
    refuses_what_it_does_not_know(check, lanes, r)
    calls = open(r.log).read()
    r.lanes("close", "alpha", "--help")
    check("`close <lane> --help` leaves the lane open", r.record("alpha")["status"] == "open", r.record("alpha"))
    r.lanes("open", "beta", "--model", "sonnet", "--help")
    check("`open <lane> --help` opens nothing", r.record("beta") is None and open(r.log).read() == calls)
    r.lanes("open", "beta", "--model", "sonnet", "--", "--help")
    check("…and after `--` it is the brief", r.record("beta") and r.record("beta")["brief"] == "--help", r.record("beta"))
    r.done()
    for args, why in ((["-m", "--help"], ""), (["-m", "-x fix", "--wait"], ""), (["-m", ""], ""),
                      (["-m", "a", "--help"], "--help"), (["-m"], "`-m` needs a value")):
        check("a message is taken as it is: %r" % args,
              lanes.option_fault(args, lanes.COMMANDS["integrate"][1]) == why, lanes.option_fault(
                  args, lanes.COMMANDS["integrate"][1]))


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
    # Opened by a session that moved into a worktree of its own: the lane is
    # still created under the main checkout, where its record says it is.
    own = os.path.join(r.dir, ".claude", "worktrees", "mine")
    r.git("worktree", "add", "-q", own, "-b", "worktree-mine")
    r.agents([{"id": "ab12cd34", "sessionId": "LANE-beta", "kind": "background",
               "status": "busy", "state": "working"}])
    code, out = r.lanes("open", "beta", "--model", "sonnet", "--", "x", cwd=own)
    check("a lane opened from inside another worktree is created under the main checkout",
          code == 0 and os.path.isdir(os.path.join(r.dir, ".claude", "worktrees", "beta"))
          and not os.path.exists(os.path.join(own, ".claude", "worktrees", "beta")), out)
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
    jobs = os.path.join(r.dir, ".git", "efficiency", "jobs")
    os.makedirs(jobs, exist_ok=True)
    with open(os.path.join(jobs, "setup.json"), "w") as fh:
        json.dump({"id": "setup", "label": "worktree setup", "cwd": wt, "status": "failed",
                   "exit": 1, "started": time.time()}, fh)
    code, out = r.lanes("close", "alpha")
    rec = r.record("alpha")
    check("close of a lane closes the failed background jobs of its worktree",
          "lane alpha closed" == json.load(open(os.path.join(jobs, "setup.json"))).get("dismissed"))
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


def case_close_after_the_queue_deleted_the_branch():
    """G-LANE-CLOSE-MERGED: an integrated lane whose branch is gone is closed."""
    r = Repo()
    r.open_lane()
    wt = os.path.join(r.dir, ".claude", "worktrees", "alpha")
    with open(os.path.join(wt, "feature.txt"), "w") as fh:
        fh.write("x\n")
    r.git("add", "feature.txt", cwd=wt)
    r.git("commit", "-q", "-m", "feat: the thing", cwd=wt)
    r.git("merge", "-q", "--ff-only", "worktree-alpha")
    r.git("worktree", "remove", "-f", "-f", wt)
    r.git("branch", "-D", "worktree-alpha")
    code, out = r.lanes("close", "alpha")
    check("close still refuses a lane with no branch and no evidence it landed",
          code != 0 and "left to check" in out, out)
    qdir = os.path.join(r.root, "queue")
    os.makedirs(qdir)
    with open(os.path.join(qdir, "entry-worktree-alpha.json"), "w") as fh:
        json.dump({"branch": "worktree-alpha", "lane": "alpha", "status": "done",
                   "submitted": time.time()}, fh)
    env = r.env
    env["EFFICIENCY_QUEUE_DIR"] = qdir
    code, out = r.lanes("close", "alpha")
    check("close accepts a lane whose queue entry is done although the branch was deleted",
          code == 0 and r.record("alpha")["status"] == "closed", out)
    r.done()


RUN_MD = """---
status: %(status)s
current_task: %(current)s
blocked_reason: %(reason)s
task_started_at: 2026-12-11T15:00:00Z
---

## Tasks
- [x] T1 [standard] first thing    model=sonnet files=a.py
- [x] T2 [standard] second thing    model=sonnet after=T1 files=b.py
- [ ] T3 [critical] third thing    model=sonnet after=T2 files=c.py
- [ ] T4 [standard] fourth thing    model=sonnet after=T3 files=d.py
"""


def seed_run(r, name="alpha", status="ACTIVE", current="T3", reason="", durations=None):
    wt = os.path.join(r.dir, ".claude", "worktrees", name)
    with open(os.path.join(wt, ".efficiency", "run.md"), "w") as fh:
        fh.write(RUN_MD % {"status": status, "current": current, "reason": reason})
    state = {"task_started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))}
    if durations:
        state["task_durations"] = durations
    with open(os.path.join(wt, ".efficiency", "autopilot.json"), "w") as fh:
        json.dump(state, fh)
    return wt


def case_watch_shows_tasks_progress_and_eta():
    r = Repo()
    r.open_lane()
    seed_run(r, durations=[600, 600])
    code, out = r.lanes("watch", "--once")
    check("watch: one overall bar, the lane's bar, and its percentage (2 of 4 tasks closed)",
          code == 0 and "OVERALL" in out and "50%" in out and "2/4" in out and "▓" in out and "░" in out, out)
    check("watch: every task with its state — DONE, IN PROGRESS, WAITING",
          "✅ DONE  T1" in out and "🔄 IN PROGRESS  T3" in out and "⏳ WAITING  T4" in out, out)
    check("watch: ETA is the mean of the closed tasks' duration times what is left (2 x 10 min, less the minute spent)",
          "~19 min" in out or "~20 min" in out, out)
    seed_run(r)
    code, out = r.lanes("watch", "--once")
    check("watch: before any task has a measured duration it says estimating, not a guess",
          "estimating" in out and "~" not in out.split("OVERALL")[1].splitlines()[0], out)
    seed_run(r, status="ACTIVE", current="T3", durations=[300])
    # a task added mid-run: the list follows it
    wt = os.path.join(r.dir, ".claude", "worktrees", "alpha")
    with open(os.path.join(wt, ".efficiency", "run.md"), "a") as fh:
        fh.write("- [ ] T5 [standard] fifth, added later    model=sonnet\n")
    code, out = r.lanes("watch", "--once")
    check("watch: a task added to the run appears, and the percentage follows (2 of 5)",
          "T5 fifth, added later" in out and "40%" in out, out)
    r.done()


def case_reused_lane_name_is_not_landed():
    r = Repo()
    r.open_lane()
    seed_run(r)
    qdir = os.path.join(r.root, "queue")
    os.makedirs(qdir)
    with open(os.path.join(qdir, "entry-worktree-alpha.json"), "w") as fh:
        json.dump({"branch": "worktree-alpha", "lane": "alpha", "status": "done", "submitted": 1.0}, fh)
    r.env["EFFICIENCY_QUEUE_DIR"] = qdir
    code, out = r.lanes("watch", "--once")
    check("watch: a done queue entry older than the lane is an earlier lane's: the new one is not 'landed'",
          "landed" not in out and "50%" in out and "IN PROGRESS" in out, out)
    # the same entry file, submitted again by the new lane: `submitted` keeps the old time, `resubmitted` is now
    with open(os.path.join(qdir, "entry-worktree-alpha.json"), "w") as fh:
        json.dump({"branch": "worktree-alpha", "lane": "alpha", "status": "queued", "step": "gate",
                   "submitted": 1.0, "resubmitted": time.time()}, fh)
    code, out = r.lanes("watch", "--once")
    check("watch: …but the new lane's own resubmitted entry is seen (integrating at the gate)",
          "integrating (gate)" in out, out)
    r.done()


def case_hint_marks_nothing_until_sent():
    r = Repo()
    r.open_lane("alpha")
    land(r, "alpha")
    r.agents([{"id": "ab12cd34", "sessionId": "ORIGIN-1", "kind": "interactive", "status": "idle", "name": "o"}])
    run = lambda code: subprocess.run([sys.executable, "-c", code], cwd=r.dir, capture_output=True, text=True,
                                      env=r.env, timeout=30)
    hint = ("import sys; sys.path.insert(0, %r); import lanes; "
            "sys.exit(lanes.last_lane_hint(%r, lanes.lane(%r, 'alpha')))" % (HERE, r.dir, r.dir))
    first = run(hint).stdout
    again = run(hint).stdout
    check("the last-lane hint does not mark the report as said: a lane that fails to send it loses nothing",
          "report --sent" in first and "Every lane you opened" in again, first[:200])
    r.lanes("report", "--sent", sid="ORIGIN-1")
    check("…`report --sent` marks it, and then the origin's prompt does not repeat it",
          "Every lane you opened" not in run(hint).stdout and r.lanes("report", sid="ORIGIN-1")[0] != 0)
    r.done()


def case_a_lane_running_its_own_command_waits_for_nobody():
    r = Repo()
    r.open_lane()
    r.env["EFFICIENCY_SESSIONS_DIR"] = own = os.path.join(r.root, "sessions")
    os.makedirs(own)
    idle = "Claude is waiting for your input"   # word for word the same in both cases (§ 27)

    def told(status, message=idle):
        with open(os.path.join(own, "1.json"), "w") as fh:
            json.dump({"pid": 1, "sessionId": "LANE-alpha", "status": status}, fh)
        r.notify("LANE-alpha", message, "/nonexistent")
        return r.record("alpha").get("waiting")

    check("a lane idle while its own command runs is not waiting for the developer", told("shell") == "command",
          r.record("alpha"))
    check("…nor does the status line say so", "waiting for you" not in r.statusline(), r.statusline())
    check("a permission is, whatever else runs", told("shell", "Claude needs your permission") == "permission",
          r.record("alpha"))
    check("and so is a lane idle with nothing running", told("idle") == "input", r.record("alpha"))
    os.remove(os.path.join(own, "1.json"))
    r.notify("LANE-alpha", idle, "/nonexistent")
    check("a session file that is not there hides nothing", r.record("alpha").get("waiting") == "input")
    r.done()


def case_a_question_beside_a_running_command_is_heard():
    """The command may never end (a server), and then no second notification ever comes."""
    r = Repo()
    r.open_lane()
    r.env["EFFICIENCY_SESSIONS_DIR"] = own = os.path.join(r.root, "sessions")
    os.makedirs(own)
    log, fake = os.path.join(r.root, "notified.log"), os.path.join(r.root, "notifier.sh")
    with open(fake, "w") as fh:
        fh.write('#!/bin/sh\necho "$1 | $2" >> "%s"\n' % log)
    os.chmod(fake, 0o755)
    r.env.pop("EFFICIENCY_NO_NOTIFY", None)
    r.env["EFFICIENCY_NOTIFIER"] = fake
    transcript = os.path.join(r.root, "lane.jsonl")

    def session(name, pid, status):
        with open(os.path.join(own, name), "w") as fh:
            json.dump({"pid": pid, "sessionId": "LANE-alpha", "status": status}, fh)

    def told(*blocks):
        with open(transcript, "w") as fh:
            for b in blocks:
                fh.write(json.dumps({"type": "assistant", "message": {"content": [b]}}) + "\n")
        r.notify("LANE-alpha", "Claude is waiting for your input", transcript)
        return r.record("alpha").get("waiting")

    def text(words):
        return {"type": "text", "text": words}

    session("1.json", os.getpid(), "shell")
    silent = [told(text("Launched.")),
              told(text("Should it be red?\n\nI took red, and the build is running.")),
              told(text("Serving http://localhost:3000/?page=2 now; it exits with $?")),
              told(text("Which files?"), {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}})]
    check("a lane that asked nothing waits for its own command", silent == ["command"] * 4, silent)
    time.sleep(0.5)
    check("…with no banner", not os.path.exists(log))
    path = os.path.join(r.dir, ".git", "efficiency", "lanes", "alpha.json")
    fresh = r.statusline()
    rec = r.record("alpha")
    rec["waiting_at"] = time.time() - 31 * 60
    with open(path, "w") as fh:
        json.dump(rec, fh)
    os.utime(transcript, (rec["waiting_at"] - 60,) * 2)
    late = r.statusline()
    check("…and shows on the status line only after half an hour of silence",
          "waiting for you" not in fresh and "waiting for you: alpha (idle beside its own command for 31 min)" in late,
          "fresh=%r late=%r" % (fresh, late))
    os.utime(transcript)
    check("…until the lane moves again", "waiting for you" not in r.statusline())
    asked = [told(text("The server is up.\n\nWhich colour do you want, **red or blue?**")),
             told(text("Rosso o blu? Aspetto la tua risposta."))]
    check("a lane that asks beside a command that is still running waits for the developer",
          asked == ["input"] * 2, asked)
    for _ in range(50):
        if os.path.exists(log):
            break
        time.sleep(0.1)
    check("…and a banner says so", os.path.exists(log) and "lane alpha needs you" in open(log).read())

    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    seen = []
    for dead, live in (("1.json", "2.json"), ("2.json", "1.json")):   # whichever is listed first
        session(dead, gone.pid, "shell")
        session(live, os.getpid(), "idle")
        seen.append(told(text("Tell me which one you prefer.")))
    check("the session file of a crashed process does not speak for the resumed one", seen == ["input"] * 2, seen)
    r.done()


def case_waiting_raises_a_notification():
    r = Repo()
    r.open_lane()
    log = os.path.join(r.root, "notified.log")
    fake = os.path.join(r.root, "notifier.sh")
    with open(fake, "w") as fh:
        fh.write('#!/bin/sh\necho "$1 | $2" >> "%s"\n' % log)
    os.chmod(fake, 0o755)
    r.env.pop("EFFICIENCY_NO_NOTIFY", None)
    r.env["EFFICIENCY_NOTIFIER"] = fake
    r.notify("SOMEONE-ELSE", "Claude needs your permission", "/nonexistent")
    time.sleep(0.5)
    quiet = not os.path.exists(log)
    r.notify("LANE-alpha", "Claude needs your permission to use Bash", "/nonexistent")
    for _ in range(50):
        if os.path.exists(log):
            break
        time.sleep(0.1)
    got = open(log).read() if os.path.exists(log) else ""
    check("a lane that starts waiting for the developer raises a system notification; a stranger's does not",
          quiet and "lane alpha needs you" in got and "waiting for you: permission" in got, got)
    r.env["EFFICIENCY_NOTIFIER"] = fake + ".missing"
    open(log, "w").close()
    r.notify("LANE-alpha", "Claude needs your input", "/nonexistent")
    check("a notifier that cannot run costs the banner and nothing else",
          r.notify("LANE-alpha", "Claude needs your input", "/nonexistent").returncode == 0)
    r.done()


def land(r, name):
    """Mark a lane as landed the way close does, without a queue."""
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    path = os.path.join(common, "efficiency", "lanes", name + ".json")
    rec = json.load(open(path))
    rec.update(status="closed", closed=time.time(), progress={"done": 3, "total": 3},
               handoff="feat: the %s thing\n\nbody" % name)
    json.dump(rec, open(path, "w"))


def case_final_report_once_when_every_lane_finished():
    r = Repo()
    r.open_lane("alpha")
    r.open_lane("beta")
    code, out = r.lanes("report", sid="ORIGIN-1")
    check("report: with lanes still working there is nothing to report yet", code != 0 and "not yet" in out, out)
    land(r, "alpha")
    code, out = r.lanes("report", "--peek", sid="ORIGIN-1")
    check("report: one lane landed and one still working: not yet", code != 0, out)
    land(r, "beta")
    code, out = r.lanes("report", sid="ORIGIN-1")
    check("report: every lane finished — a digest naming each, asking for one Signals report",
          code == 0 and "alpha: landed on main — feat: the alpha thing" in out and "beta: landed" in out
          and "Signals" in out and "OUTCOME" in out and "3/3 tasks" in out, out)
    code, out = r.lanes("report", sid="ORIGIN-1")
    check("report: said once — the second ask has nothing to give", code != 0, out)
    r.open_lane("gamma")
    land(r, "gamma")
    code, out = r.lanes("report", sid="ORIGIN-1")
    check("report: a second batch from the same session gets its own report, without repeating the first",
          code == 0 and "gamma: landed" in out and "alpha" not in out, out)
    r.done()


def case_final_report_reaches_the_session_at_its_prompt():
    r = Repo()
    r.open_lane("alpha")
    land(r, "alpha")
    env = dict(r.env, CLAUDE_PROJECT_DIR=r.dir)
    payload = {"session_id": "ORIGIN-1", "cwd": r.dir, "prompt": "hi", "hook_event_name": "UserPromptSubmit"}
    run = lambda sid: subprocess.run([sys.executable, os.path.join(HERE, "prompt-reminder.py")],
                                     input=json.dumps(dict(payload, session_id=sid)), capture_output=True,
                                     text=True, env=env, timeout=30).stdout
    stranger = run("SOMEONE-ELSE")
    first = run("ORIGIN-1")
    second = run("ORIGIN-1")
    check("the session that opened the lanes is handed the digest at its next prompt, once; another session is not",
          "Every lane you opened has finished" in first and "alpha: landed" in first
          and "Every lane you opened" not in second and "Every lane you opened" not in stranger,
          "first=%r second=%r" % (first[:200], second[:200]))
    r.done()


def case_last_lane_tells_an_idle_session():
    r = Repo()
    r.open_lane("alpha")
    land(r, "alpha")
    r.agents([{"id": "ab12cd34", "sessionId": "ORIGIN-1", "kind": "interactive", "status": "idle", "name": "origin-name"}])
    code = subprocess.run([sys.executable, "-c",
                           "import sys; sys.path.insert(0, %r); import lanes; "
                           "rec = lanes.lane(%r, 'alpha'); sys.exit(lanes.last_lane_hint(%r, rec))" % (HERE, r.dir, r.dir)],
                          cwd=r.dir, capture_output=True, text=True, env=r.env, timeout=30)
    check("the last lane to land is told to SendMessage the digest to its idle origin, by name",
          code.returncode == 0 and "to='origin-name'" in code.stdout and "Every lane you opened has finished" in code.stdout,
          code.stdout + code.stderr)
    r.agents([])
    r2 = Repo()
    r2.open_lane("alpha")
    land(r2, "alpha")
    r2.agents([])
    code = subprocess.run([sys.executable, "-c",
                           "import sys; sys.path.insert(0, %r); import lanes; "
                           "rec = lanes.lane(%r, 'alpha'); sys.exit(lanes.last_lane_hint(%r, rec))" % (HERE, r2.dir, r2.dir)],
                          cwd=r2.dir, capture_output=True, text=True, env=r2.env, timeout=30)
    check("an origin that is not running is not messaged: its digest waits for its next prompt",
          code.stdout.strip() == "" and "Every lane you opened" in
          subprocess.run([sys.executable, LANES, "report"], cwd=r2.dir, capture_output=True, text=True,
                         env=dict(r2.env, CLAUDE_CODE_SESSION_ID="ORIGIN-1")).stdout, code.stdout)
    r.done()
    r2.done()


def case_status_line_carries_the_observer_form():
    r = Repo()
    r.open_lane()
    seed_run(r, durations=[600, 600])
    line = r.statusline(sid="ORIGIN-1")
    check("status line: the lanes carry `▓▓▓░░░ 50% · ~19 min` after their names",
          "🛣 1 lane(s): alpha · ▓▓▓░░░ 50% · ~19 min" in line and "⛔" not in line, line)
    seed_run(r, status="BLOCKED", reason="needs a decision")
    line = r.statusline(sid="ORIGIN-1")
    check("status line: a blocked task adds ⛔ and a count",
          "50%" in line and "⛔1" in line, line)
    check("status line: a lane's own status line does not count itself",
          "▓" not in r.statusline(sid="LANE-alpha"), r.statusline(sid="LANE-alpha"))
    r.done()


def case_watch_blocked_says_for_what():
    r = Repo()
    r.open_lane()
    seed_run(r, status="BLOCKED", reason="spend ceiling reached: your call")
    code, out = r.lanes("watch", "--once")
    check("watch: a run the hook stopped is ⛔ BLOCKED on its task, with the reason, and counted overall",
          "⛔ BLOCKED  T3" in out and "needs you: spend ceiling reached: your call" in out
          and "1 need you" in out, out)
    seed_run(r)
    r.notify("LANE-alpha", "Claude needs your permission to use Bash", "/nonexistent")
    code, out = r.lanes("watch", "--once")
    check("watch: a lane waiting on a permission is BLOCKED for it, whatever its run file says",
          "⛔ BLOCKED  T3" in out and "waiting for you: permission" in out, out)
    r.done()


def case_watch_last_action_and_landed():
    r = Repo()
    r.open_lane()
    seed_run(r)
    transcript = os.path.join(r.root, "lane.jsonl")
    rows = [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/x/old.py"}}]}},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "hmm"},
                {"type": "tool_use", "name": "Edit", "input": {"file_path": "/x/hooks/lanes.py"}}]}},
            "{not json"]
    with open(transcript, "w") as fh:
        for row in rows:
            fh.write((json.dumps(row) if isinstance(row, dict) else row) + "\n")
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    path = os.path.join(common, "efficiency", "lanes", "alpha.json")
    rec = json.load(open(path))
    rec["transcript"] = transcript
    json.dump(rec, open(path, "w"))
    code, out = r.lanes("watch", "--once")
    check("watch: beside the task in progress, the lane's last action (tool and file) from its transcript",
          "↳ Edit /x/hooks/lanes.py" in out and "old.py" not in out, out)
    # a lane that has landed: closed, its worktree gone, still counted at its snapshot
    rec["status"], rec["closed"], rec["progress"] = "closed", time.time(), {"done": 4, "total": 4}
    json.dump(rec, open(path, "w"))
    code, out = r.lanes("watch", "--once")
    check("watch: a lane that landed shows 100% and 'landed' with all its tasks done",
          "100%" in out and "landed" in out and "4/4" in out, out)
    r.done()


def case_watch_number_key_attaches():
    """The interactive half, on a real pseudo-terminal: `1` attaches, the view returns, `q` quits."""
    import pty
    import select
    r = Repo()
    r.open_lane()
    seed_run(r)
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(r.dir)
        os.execve(sys.executable, [sys.executable, LANES, "watch"], dict(r.env, TERM="xterm"))
    seen = b""

    def pump(seconds):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    return

    pump(1.5)
    os.write(fd, b"1")
    pump(2.5)
    drawn_after = seen.count(b"OVERALL")
    os.write(fd, b"q")
    pump(1.5)
    try:
        _, status = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        status = 0
    attached = "claude attach ab12cd34" in open(r.log).read()
    check("watch: a number key runs `claude attach <that lane>`, and the view is drawn again afterwards",
          attached and drawn_after >= 2, "log=%r drawn=%d" % (open(r.log).read()[-200:], drawn_after))
    check("watch: q leaves the view", status == 0 or os.waitstatus_to_exitcode(status) == 0, "status=%r" % status)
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

    # Branch and worktree both removed by hand, nothing landed (G-VANISHED-LANE-RECORD).
    r.open_lane("gamma")
    wt = os.path.join(r.dir, ".claude", "worktrees", "gamma")
    r.git("checkout", "-q", "--detach", cwd=wt)
    r.git("branch", "-D", "worktree-gamma")
    code, out = r.lanes("close", "gamma", "--abandon")
    check("a lane whose branch is gone but whose worktree is still there is not abandoned",
          code != 0 and os.path.isdir(wt) and r.record("gamma")["status"] == "open", out)
    r.git("worktree", "remove", "-f", "-f", wt)
    code, out = r.lanes("close", "gamma")
    check("…and with both gone, a plain close refuses and names --abandon",
          code != 0 and "--abandon" in out and r.record("gamma")["status"] == "open", out)
    code, out = r.lanes("close", "gamma", "--abandon")
    check("…which closes the record", code == 0 and r.record("gamma")["status"] == "abandoned", out)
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
        seed_inventory(wt)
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


# ── sessions the developer opens by hand (§ 31) ─────────────────────────────

STOP = os.path.join(HERE, "autopilot-stop.py")
INTEGRATE = os.path.join(HERE, "integrate.py")


def pretool(r, tool, tool_input, cwd=None, env=None, session="S", mode="default"):
    payload = {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": tool,
               "tool_input": tool_input, "cwd": cwd or r.dir,
               "transcript_path": os.path.join(r.root, "t.jsonl"), "permission_mode": mode}
    p = subprocess.run([sys.executable, PRETOOL], input=json.dumps(payload), capture_output=True,
                       text=True, env=env or r.env, timeout=30)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
    except ValueError:
        out = {}
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision"), p.stdout


def commit_all(r, msg, cwd=None):
    r.git("add", "-A", cwd=cwd)
    r.git("commit", "-qm", msg, cwd=cwd)


def case_main_checkout_edits_are_refused():
    r = Repo()
    open(os.path.join(r.dir, "app.py"), "w").write("x = 1\n")
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    deny, out = pretool(r, "Edit", {"file_path": os.path.join(r.dir, "app.py")})
    check("an edit to a tracked file of the main checkout is refused, with the steps",
          deny == "deny" and "EnterWorktree" in out and "lanes.py integrate" in out, out)
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, "new.py")})
    check("so is a new file there", deny == "deny")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, ".efficiency", "run.md")})
    check("so is arming a run there: the run file must live with the session", deny == "deny")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, ".efficiency", "ship.py")})
    check("a file git ignores is not refused", deny != "deny")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.root, "outside.txt")})
    check("a path outside the checkout is not refused", deny != "deny")
    deny, _ = pretool(r, "Edit", {"file_path": os.path.join(wt, "app.py")}, cwd=wt)
    check("an edit inside the session's worktree is not refused", deny != "deny")
    deny, _ = pretool(r, "Bash", {"command": "git add -A && git commit -m 'x'"})
    check("`git commit` in the main checkout is refused", deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": "git -C . commit -qm x"})
    check("so is `git -C . commit`", deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": "git commit -m x"}, cwd=wt)
    check("`git commit` in the worktree is not", deny != "deny")
    deny, _ = pretool(r, "Bash", {"command": "grep -r 'git commit' docs"})
    check("a command that only names `git commit` is not", deny != "deny")
    deny, _ = pretool(r, "Bash", {"command": "cd %s && git commit -m x" % wt})
    check("`cd <worktree> && git commit` from the main checkout is judged in the worktree, not refused",
          deny != "deny")
    deny, _ = pretool(r, "Bash", {"command": "git -C %s commit -m x" % wt})
    check("so is `git -C <worktree> commit`", deny != "deny")
    other = os.path.join(r.root, "other-repo")
    os.makedirs(other)
    subprocess.run(["git", "init", "-q", other], capture_output=True)
    deny, _ = pretool(r, "Bash", {"command": "cd %s && git add -A && git commit -m x" % other})
    check("a commit in another repository is not this checkout's business", deny != "deny")
    deny, _ = pretool(r, "Bash", {"command": "git -C %s commit -m x" % r.dir}, cwd=wt)
    check("`git -C <main checkout> commit` from a worktree is judged in the main checkout, refused",
          deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": "cd %s && git commit -m x" % r.dir}, cwd=wt)
    check("and so is `cd <main checkout> && git commit`", deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": "(cd %s && make) && git commit -am x" % wt})
    check("a `cd` inside a subshell ends with it: the commit after it runs in the main checkout, refused",
          deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": 'cd "$ROOT" && git commit -m y'})
    check("a `cd` to a variable cannot be resolved: judged by the session's cwd, refused here",
          deny == "deny")
    deny, _ = pretool(r, "Bash", {"command": "cd %s/nowhere && git commit -m y" % r.root})
    check("…and so is a `cd` to a path that does not exist", deny == "deny")
    r.done()



def case_session_start_says_it_in_the_main_checkout_only():
    r = Repo()
    commit_all(r, "init")

    def start(project):
        seed_inventory(project)
        env = dict(r.env, CLAUDE_PROJECT_DIR=project, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "j"))
        p = subprocess.run([sys.executable, SESSION_START], input=json.dumps({"cwd": project}),
                           capture_output=True, text=True, env=env, timeout=60)
        try:
            return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
        except (ValueError, KeyError):
            return ""
    text = start(r.dir)
    check("a session opened in the main checkout is told to move, near the top",
          0 <= text.find("Work in a worktree of your own") < 2000, text[:300])
    wt = os.path.join(r.dir, ".claude", "worktrees", "lane1")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-lane1")
    check("a lane, already in its worktree, is not",
          "Work in a worktree of your own" not in start(wt))
    r.done()


def case_moved_session_is_equipped_and_caught_up():
    r = Repo()
    open(os.path.join(r.dir, "a.txt"), "w").write("a\n")
    commit_all(r, "pushed")
    old = r.git("rev-parse", "HEAD").stdout.strip()
    open(os.path.join(r.dir, "b.txt"), "w").write("b\n")
    commit_all(r, "local, not pushed")
    head = r.git("rev-parse", "HEAD").stdout.strip()
    # EnterWorktree cuts from origin's default branch: here, the older commit.
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat", old)
    pretool(r, "Bash", {"command": "ls"}, cwd=wt)
    check("a moved session's worktree is brought up to the local base",
          r.git("rev-parse", "HEAD", cwd=wt).stdout.strip() == head)
    check("and gets lanes.py, ship.py and integrate.py",
          all(os.path.exists(os.path.join(wt, ".efficiency", n))
              for n in ("lanes.py", "ship.py", "integrate.py")))
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "own")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-own", old)
    open(os.path.join(wt2, "mine.txt"), "w").write("mine\n")
    commit_all(r, "own work", cwd=wt2)
    mine = r.git("rev-parse", "HEAD", cwd=wt2).stdout.strip()
    pretool(r, "Bash", {"command": "ls"}, cwd=wt2)
    check("a branch with work of its own is never moved",
          r.git("rev-parse", "HEAD", cwd=wt2).stdout.strip() == mine)
    r.done()


def case_moved_session_runs_its_own_gate():
    r = Repo()
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    open(os.path.join(wt, "only-here.txt"), "w").write("x\n")
    run = os.path.join(wt, ".efficiency", "run.md")
    os.makedirs(os.path.dirname(run), exist_ok=True)
    open(run, "w").write("---\nstatus: ACTIVE\ngate: test -f only-here.txt\ncontinuations_used: 0\n"
                         "continuations_max: 40\ngate_retries: 0\ngate_retries_max: 2\n"
                         "current_task: T1\ntask_started_at: 2000-01-01T00:00:00Z\n"
                         "task_spend_micro_usd: 0\ntask_spend_max_micro_usd: 0\nblocked_reason:\n"
                         "---\n\n## Tasks\n- [ ] T1 do a thing\n\n## Log\n")
    payload = {"session_id": "S", "cwd": wt, "hook_event_name": "Stop", "stop_hook_active": False}
    p = subprocess.run([sys.executable, STOP], input=json.dumps(payload), capture_output=True,
                       text=True, env=r.env, timeout=120)
    text = open(run).read()
    check("a moved session's Stop reads the worktree's run and runs the gate there",
          "continuations_used: 1" in text and "gate_retries: 0" in text and "block" in p.stdout,
          p.stdout[-400:] + "\n" + text[:400])
    r.done()


def case_moved_session_integrates_its_branch():
    r = Repo(policy_extra="tiers:\n  critical:\n    # comment\n    - \"core/**\"\n")
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    open(os.path.join(wt, "x.txt"), "w").write("x\n")
    commit_all(r, "feat", cwd=wt)
    code, out = r.lanes("integrate", "--no-run", cwd=wt)
    check("`lanes.py integrate` from a moved session queues its own branch",
          code == 0 and "worktree-feat queued" in out, out)
    code, out = r.lanes("integrate", cwd=r.dir)
    check("and refuses in the main checkout, where there is no branch of its own",
          code != 0 and "main checkout" in out, out)
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "core")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-core")
    os.makedirs(os.path.join(wt2, "core"))
    open(os.path.join(wt2, "core", "engine.py"), "w").write("x\n")
    commit_all(r, "core", cwd=wt2)
    code, out = r.lanes("integrate", "--no-run", cwd=wt2)
    check("a branch touching a critical path is refused until its own review, not a person's",
          code != 0 and "efficiency:reviewer" in out and "no efficiency:reviewer PASS" in out, out)
    code, out = r.lanes("integrate", "--reviewed", "--no-run", cwd=wt2)
    check("…the session's own word that it was reviewed is not enough",
          code != 0 and "no efficiency:reviewer PASS is recorded" in out, out)
    payload = {"hook_event_name": "SubagentStop", "agent_type": "efficiency:reviewer", "cwd": wt2,
               "session_id": "s", "last_assistant_message": "PASS"}
    subprocess.run([sys.executable, os.path.join(HERE, "integrate.py"), "--hook", "subagent-stop"],
                   cwd=wt2, env=r.env, input=json.dumps(payload), capture_output=True, text=True)
    code, out = r.lanes("integrate", "--no-run", cwd=wt2)
    check("…and is queued once the reviewer's PASS for its tip is on record",
          code == 0 and "worktree-core queued (critical, reviewed)" in out, out)
    r.done()


def case_queue_hands_a_session_branch_back():
    r = Repo()
    commit_all(r, "init")
    open(os.path.join(r.dir, ".efficiency", "policy.md"), "w").write(
        "---\ngate: \"true\"\nqueue:\n  queue_gate: \"false\"\n---\n")
    commit_all(r, "gate")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    open(os.path.join(wt, "x.txt"), "w").write("x\n")
    commit_all(r, "feat", cwd=wt)
    env = dict(r.env, CLAUDE_CODE_SESSION_ID="HUMAN-SESSION")
    sub = subprocess.run([sys.executable, INTEGRATE, "submit", "worktree-feat", "--no-run"], cwd=wt,
                         capture_output=True, text=True, env=env, timeout=30)
    ran = subprocess.run([sys.executable, INTEGRATE, "run"], cwd=r.dir, capture_output=True,
                         text=True, env=env, timeout=120)
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    e = json.load(open(os.path.join(common, "efficiency", "queue", "entry-worktree-feat.json")))
    log = open(r.log).read() if os.path.exists(r.log) else ""
    check("a red gate on a session's branch waits for that session, no forked fix",
          e.get("status") == "waiting" and "--fork-session" not in log
          and "back to the session" in e.get("detail", ""), "%r %r %s %s" % (e, log, sub.stdout, ran.stdout))
    r.done()


def case_status_line_marks_a_shared_dirty_checkout():
    r = Repo()
    commit_all(r, "init")
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    open(os.path.join(r.dir, "wip.py"), "w").write("x\n")
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    cache = os.path.join(common, "efficiency", "main-dirty.json")

    def other(cwd, pid):
        json.dump({"pid": pid, "sessionId": "OTHER", "cwd": cwd, "kind": "interactive"},
                  open(os.path.join(sessions, "%d.json" % pid), "w"))

    def line():
        if os.path.exists(cache):
            os.remove(cache)
        return r.statusline("ME")
    check("alone in a dirty main checkout: no red line", "🔴 main checkout" not in line())
    other(r.dir, 2 ** 22 + 7)   # a pid that is not running
    check("a crashed session does not count", "🔴 main checkout" not in line())
    other(r.dir, os.getppid())
    out = line()
    check("another live session there and a dirty main checkout: red, naming the file",
          "🔴 main checkout changed (wip.py)" in out, out)
    r.done()


def case_review_findings_stay_fixed():
    r = Repo(policy_extra="tiers:\n  critical: [\"core/**\", \"**/security/**\"]\n")
    open(os.path.join(r.dir, "app.py"), "w").write("x = 1\n")
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    # A: back into the main checkout by an absolute path, after the move
    deny, out = pretool(r, "Edit", {"file_path": os.path.join(r.dir, "app.py")}, cwd=wt)
    check("a moved session editing the main checkout by absolute path is refused, pointed home",
          deny == "deny" and os.path.join(wt, "app.py") in out, out)
    # B: a commit on its own line, or indented
    for cmd in ("git add -A\ngit commit -m x", "  git commit -m x", "cd . &&\n  git commit -m x"):
        deny, _ = pretool(r, "Bash", {"command": cmd})
        check("`git commit` is refused however the command is laid out: %r" % cmd, deny == "deny")
    # MultiEdit and NotebookEdit are edit tools too
    for tool, key in (("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")):
        deny, _ = pretool(r, tool, {key: os.path.join(r.dir, "app.py")})
        check("%s in the main checkout is refused" % tool, deny == "deny")
    # C: a subagent of a moved session resolves to the session's worktree
    pretool(r, "Bash", {"command": "ls"}, cwd=wt)   # the session's first call there records the move
    agent_wt = os.path.join(r.dir, ".claude", "worktrees", "agent-a9")
    r.git("worktree", "add", "-q", agent_wt, "-b", "agent-a9")
    sys.path.insert(0, HERE)
    import lanes
    got = lanes.moved_session_worktree({"session_id": "S", "agent_id": "a9", "cwd": agent_wt}, r.dir)
    check("a moved session's subagent is governed by the session's worktree",
          got == os.path.realpath(wt), got)
    # F: a lane's worktree is never a moved session's
    r.open_lane("gamma")
    lane_wt = os.path.realpath(os.path.join(r.dir, ".claude", "worktrees", "gamma"))
    got = lanes.moved_session_worktree({"session_id": "OTHER", "cwd": lane_wt}, r.dir)
    check("a session whose cwd is a lane's worktree is not resolved to it", got is None, got)
    # D: the one-line list form of a tier
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "sec")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-sec")
    os.makedirs(os.path.join(wt2, "api", "security"))
    open(os.path.join(wt2, "api", "security", "auth.py"), "w").write("x\n")
    commit_all(r, "sec", cwd=wt2)
    code, out = r.lanes("integrate", "--no-run", cwd=wt2)
    check("a one-line `critical: [...]` list still classifies a critical branch",
          code != 0 and "efficiency:reviewer" in out, out)
    r.done()


def case_isolation_waits_for_a_committed_policy():
    r = Repo()
    r.git("rm", "-q", "--cached", ".efficiency/policy.md")
    r.git("commit", "-qm", "as before /efficiency:init")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, ".gitignore")})
    check("a project being adopted (policy not committed) is never refused", deny != "deny")
    commit_all(r, "adopt")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, ".gitignore")})
    check("once the policy is committed, it is", deny == "deny")
    r.done()

    r = Repo(policy_extra="  isolate_sessions: off\n")
    commit_all(r, "adopt")
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, "new.py")})
    check("isolate_sessions: off, committed, leaves the main checkout open", deny != "deny")
    env = dict(r.env, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "j"))
    p = subprocess.run([sys.executable, SESSION_START], input=json.dumps({"cwd": r.dir}),
                       capture_output=True, text=True, env=env, timeout=60)
    check("and the session is not told to move", "Work in a worktree of your own" not in p.stdout)
    r.done()


def case_auto_isolation_lets_a_lone_session_stay():
    """isolate_sessions: auto — a session alone in its checkout (a clone of its own) works
    there; another session in it, a critical file, or an open lane sends it to a worktree."""
    r = Repo(policy_extra="  isolate_sessions: auto\ntiers:\n  critical: [\"core/**\"]\n  sensitive: [\"ui/**\"]\n")
    open(os.path.join(r.dir, "app.py"), "w").write("x = 1\n")
    commit_all(r, "adopt")
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    app = os.path.join(r.dir, "app.py")
    deny, out = pretool(r, "Edit", {"file_path": app})
    check("auto, alone in the checkout: an edit stays there", deny != "deny", out)
    open(app, "w").write("x = 2\n")
    deny, out = pretool(r, "Bash", {"command": "git add app.py && git commit -m x"})
    # In place, the session commits with `lanes.py integrate --wait`, which takes only its own
    # registered files (integrate.deliver_in_place); a bare `git commit` could take anyone's.
    check("auto, alone: a bare commit there is refused, pointing at the in-place delivery",
          deny == "deny" and "lanes.py integrate --wait" in out, out)
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "core", "k.py")})
    check("auto, alone, but a critical file: refused towards a worktree, after delivering what is in place",
          deny == "deny" and "EnterWorktree" in out and "integrate --wait" in out, out)
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "ui", "theme.css")})
    check("auto, alone, but a sensitive file: refused", deny == "deny", out)
    for f in (".efficiency/policy.md", ".claude/settings.json"):
        deny, out = pretool(r, "Edit", {"file_path": os.path.join(r.dir, f)})
        check("auto, alone, untiered: %s is never granted in place (rule 3)" % f, deny == "deny", out)
    commit_all(r, "app")
    os.makedirs(os.path.join(r.dir, "core"), exist_ok=True)
    r.git("mv", "app.py", "core/moved.py")
    deny, out = pretool(r, "Bash", {"command": "git commit -m x"})
    check("auto, alone: a commit renaming a file into the critical tier is refused", deny == "deny", out)
    r.git("reset", "-q", "--hard")
    os.makedirs(os.path.join(r.dir, "core"), exist_ok=True)
    open(os.path.join(r.dir, "core", "my file.py"), "w").write("x\n")
    deny, out = pretool(r, "Bash", {"command": "git add -A && git commit -m x"})
    check("auto, alone: a quoted critical path in the commit is still refused", deny == "deny", out)
    os.remove(os.path.join(r.dir, "core", "my file.py"))
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    q = os.path.join(common, "efficiency", "queue")
    os.makedirs(q, exist_ok=True)
    json.dump({"branch": "x", "status": "queued", "submitted": 1},
              open(os.path.join(q, "entry-x.json"), "w"))
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "queued.py")})
    check("auto, alone, but an entry is queued (the queue merges here): refused", deny == "deny", out)
    os.remove(os.path.join(q, "entry-x.json"))
    env = dict(r.env, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "j"))
    p = subprocess.run([sys.executable, SESSION_START], input=json.dumps({"cwd": r.dir}),
                       capture_output=True, text=True, env=env, timeout=60)
    check("auto: the session is not told to move before its first change",
          "Work in a worktree of your own" not in p.stdout)

    def other(cwd, pid):
        json.dump({"pid": pid, "sessionId": "OTHER", "cwd": cwd, "kind": "interactive"},
                  open(os.path.join(sessions, "o.json"), "w"))
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    other(wt, os.getppid())
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "wt.py")})
    check("another session in a worktree under the checkout does not count", deny != "deny", out)
    os.makedirs(os.path.join(r.dir, "sub"), exist_ok=True)
    other(os.path.join(r.dir, "sub"), os.getppid())
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "sub.py")})
    check("another live session opened in a subdirectory of the checkout: refused (§ 48)",
          deny == "deny" and "EnterWorktree" in out, out)
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "fresh.py")}, session="FRESH")
    check("…and a session holding nothing in place gets the plain worktree steps, not 'deliver first'",
          deny == "deny" and "EnterWorktree" in out and "deliver what you have" not in out, out)
    os.remove(os.path.join(sessions, "o.json"))
    r.open_lane("delta")
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, "lane.py")})
    check("auto, alone, but a lane is open (the queue merges here): refused", deny == "deny", out)
    r.done()

    r = Repo()
    commit_all(r, "adopt")
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    deny, _ = pretool(r, "Write", {"file_path": os.path.join(r.dir, "new.py")})
    check("on (the default), even alone: refused, as before", deny == "deny")
    r.done()


def case_in_place_reason_replaces_the_worktree_steps():
    """A session already working in place, refused by lanes.in_place_allowed with a reason, is
    told that reason and not sent to a worktree, which would be cut without its files."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pretool_mod", PRETOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class Stub:
        calls = []

        @staticmethod
        def isolation_mode(main):
            return "auto"

        @staticmethod
        def in_place_allowed(main, session, files, action="edit"):
            Stub.calls.append(action)
            return False, "another session holds core.py"

        @staticmethod
        def inplace_files(main, session):
            return ["a.py"] if session == "HAS" else []
    got = m.in_place_granted(Stub, "/m", "HAS", ["b.py"], action="commit")
    check("in_place_allowed decides when it exists, told the action", got == (False, "another session holds core.py")
          and Stub.calls == ["commit"], (got, Stub.calls))
    msg = m.in_place_refusal(Stub, "/m", "HAS", "Not written", got)
    check("a session with a registry is told the reason, no worktree steps",
          msg == "Not written: another session holds core.py", msg)
    check("a session with no registry gets the worktree steps instead",
          m.in_place_refusal(Stub, "/m", "NONE", "Not written", got) is None)
    check("a policy path is refused before in_place_allowed is asked",
          m.in_place_granted(Stub, "/m", "HAS", [".efficiency/policy.md"])[0] is False
          and Stub.calls == ["commit"], Stub.calls)


def case_plan_is_written_in_the_main_checkout():
    """Plan mode writes its file where the session is; nothing else is let through with it."""
    for mode in ("on", "auto"):
        r = Repo(policy_extra="  isolate_sessions: %s\n" % mode)
        plans = os.path.join(r.dir, ".claude", "plans")
        os.makedirs(plans)
        json.dump({"plansDirectory": ".claude/plans"}, open(os.path.join(r.dir, ".claude", "settings.json"), "w"))
        open(os.path.join(plans, "tracked.md"), "w").write("landed\n")
        commit_all(r, "adopt")
        plan = os.path.join(plans, "mine.md")
        deny, out = pretool(r, "Write", {"file_path": plan})
        check("%s: outside plan mode a file in the plans directory is refused" % mode, deny == "deny", out)
        deny, out = pretool(r, "Write", {"file_path": plan}, mode="plan")
        check("%s: the plan file is written in the main checkout in plan mode" % mode, deny != "deny", out)
        for f in (".claude/settings.json", ".claude/plans/tracked.md", ".claude/plans/x.py",
                  ".claude/plans/sub/x.md", ".efficiency/policy.md"):
            deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, f)}, mode="plan")
            check("%s: plan mode opens nothing but the plan: %s refused" % (mode, f), deny == "deny", out)
        r.done()
    r = Repo()
    os.makedirs(os.path.join(r.dir, ".claude"))
    json.dump({"plansDirectory": ".efficiency"}, open(os.path.join(r.dir, ".claude", "settings.json"), "w"))
    commit_all(r, "adopt")
    deny, out = pretool(r, "Write", {"file_path": os.path.join(r.dir, ".efficiency", "run.md")}, mode="plan")
    check("a plansDirectory on the policy's own directory grants nothing (rule 3)", deny == "deny", out)
    r.done()


def case_plan_follows_the_session_into_its_worktree():
    import lanes as m
    r = Repo()
    plans = os.path.join(r.dir, ".claude", "plans")
    os.makedirs(plans)
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    json.dump({"plansDirectory": ".claude/plans"}, open(os.path.join(r.dir, ".claude", "settings.json"), "w"))
    commit_all(r, "adopt")

    def process(sid, pid):
        json.dump({"pid": pid, "procStart": "T", "sessionId": sid, "cwd": r.dir, "kind": "interactive"},
                  open(os.path.join(sessions, "%s.json" % pid), "w"))

    def write_plan(name, sid, text):
        path = os.path.join(plans, name)
        deny, out = pretool(r, "Write", {"file_path": path}, session=sid, mode="plan")
        if deny != "deny":
            open(path, "w").write(text)
        return deny != "deny"
    process("A", 11)
    process("B", 22)
    write_plan("a.md", "A", "plan a\n")
    write_plan("b.md", "B", "plan b\n")
    check("recorded plans do not make the main checkout dirty", m.uncommitted(r.dir) == [], m.uncommitted(r.dir))
    open(os.path.join(plans, "stray.md"), "w").write("x\n")
    check("a file in the plans directory nobody recorded still does",
          m.uncommitted(r.dir) == [".claude/plans/stray.md"], m.uncommitted(r.dir))
    os.remove(os.path.join(plans, "stray.md"))
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat")
    process("A2", 11)   # /clear: the same process, a new session id
    pretool(r, "Bash", {"command": "ls"}, cwd=wt, session="A2")
    moved = os.path.join(wt, ".claude", "plans", "a.md")
    check("the plan follows the session into its worktree, across a /clear",
          os.path.isfile(moved) and open(moved).read() == "plan a\n"
          and not os.path.exists(os.path.join(plans, "a.md")))
    check("another session's plan stays where it is",
          os.path.exists(os.path.join(plans, "b.md")) and not os.path.exists(
              os.path.join(wt, ".claude", "plans", "b.md")))
    check("in the worktree the plan is work to commit", m.uncommitted(wt) == [".claude/plans/a.md"], m.uncommitted(wt))
    commit_all(r, "plan and work", cwd=wt)
    code = r.git("merge", "--ff-only", "-q", "worktree-feat").returncode
    check("the branch carrying the plan lands on the main checkout", code == 0)

    # A landed plan is tracked: the queue's reset would throw a revision made there away.
    check("a landed plan is revised on a branch, not in the main checkout", not write_plan("a.md", "A", "second\n"))
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    json.dump({"session": "A", "files": [".claude/plans/a.md"]},
              open(os.path.join(common, "efficiency", "plans", "A.json"), "w"))
    open(os.path.join(plans, "a.md"), "w").write("edited by hand\n")
    check("…and a change to one still makes the main checkout dirty, recorded or not",
          m.uncommitted(r.dir) == [".claude/plans/a.md"], m.uncommitted(r.dir))
    r.git("checkout", "-q", "--", ".")

    # One terminal: a plan put aside, /clear, another plan, then the work.
    process("C", 33)
    write_plan("later.md", "C", "later\n")
    process("C2", 33)
    write_plan("now.md", "C2", "now\n")
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "more")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-more")
    pretool(r, "Bash", {"command": "ls"}, cwd=wt2, session="C2")
    pretool(r, "Bash", {"command": "ls"}, cwd=wt2, session="C2")
    there = os.listdir(os.path.join(wt2, ".claude", "plans"))
    check("a session with a plan of its own leaves the terminal's earlier one behind",
          "now.md" in there and "later.md" not in there and os.path.exists(os.path.join(plans, "later.md")), there)

    # A file of that name with uncommitted content is already in the worktree.
    process("D", 44)
    write_plan("d.md", "D", "from main\n")
    open(os.path.join(wt2, ".claude", "plans", "d.md"), "w").write("already here\n")
    pretool(r, "Bash", {"command": "ls"}, cwd=wt2, session="D")
    check("an uncommitted file under the same name is not overwritten, and the plan is kept",
          open(os.path.join(wt2, ".claude", "plans", "d.md")).read() == "already here\n"
          and open(os.path.join(plans, "d.md")).read() == "from main\n")
    r.done()


def case_plan_of_in_place_work_is_delivered_with_it():
    import lanes as m
    r = Repo(policy_extra="  isolate_sessions: auto\n")
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    os.makedirs(os.path.join(r.dir, ".claude", "plans"))
    json.dump({"plansDirectory": ".claude/plans"}, open(os.path.join(r.dir, ".claude", "settings.json"), "w"))
    open(os.path.join(r.dir, "app.py"), "w").write("x = 1\n")
    commit_all(r, "adopt")
    plan = os.path.join(r.dir, ".claude", "plans", "p.md")
    pretool(r, "Write", {"file_path": plan}, mode="plan")
    open(plan, "w").write("plan\n")
    check("a plan alone is not in-place work: nothing to deliver yet", m.inplace_files(r.dir, "S") == [])
    deny, out = pretool(r, "Edit", {"file_path": os.path.join(r.dir, "app.py")})
    check("a lone session that stays in place delivers its plan with its work",
          deny != "deny" and m.inplace_files(r.dir, "S") == [".claude/plans/p.md", "app.py"],
          "%s %s" % (m.inplace_files(r.dir, "S"), out))
    r.done()
    r = Repo(policy_extra="  isolate_sessions: auto\n")
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    os.makedirs(os.path.join(r.dir, ".claude", "plans"))
    json.dump({"plansDirectory": ".claude/plans"}, open(os.path.join(r.dir, ".claude", "settings.json"), "w"))
    commit_all(r, "adopt")
    plan = os.path.join(r.dir, ".claude", "plans", "p.md")
    for sid in ("A", "A2"):   # /clear between the plan and the work
        json.dump({"pid": os.getpid(), "procStart": "T", "sessionId": sid, "cwd": r.dir, "kind": "interactive"},
                  open(os.path.join(sessions, "s.json"), "w"))
        if sid == "A":
            pretool(r, "Write", {"file_path": plan}, mode="plan", session="A")
            open(plan, "w").write("plan\n")
    pretool(r, "Write", {"file_path": os.path.join(r.dir, "new.py")}, session="A2")
    check("…across a /clear too", m.inplace_files(r.dir, "A2") == [".claude/plans/p.md", "new.py"],
          m.inplace_files(r.dir, "A2"))
    r.done()


def case_uncommitted_names_the_first_path_whole():
    import lanes as m
    r = Repo()
    open(os.path.join(r.dir, ".gitignore"), "a").write("x\n")
    check("the first changed path keeps its first character", m.uncommitted(r.dir) == [".gitignore"],
          m.uncommitted(r.dir))
    r.git("checkout", "-q", "--", ".gitignore")
    blob = r.git("rev-parse", "HEAD:.gitignore").stdout.strip()
    subprocess.run([b"git", b"update-index", b"--add", b"--cacheinfo", b"100644," + blob.encode() + b",caf\xe9.txt"],
                   cwd=r.dir, env=r.env, capture_output=True)
    check("a file name that is not UTF-8 is a change like any other, not a crash", len(m.uncommitted(r.dir)) == 1,
          ascii(m.uncommitted(r.dir)))
    r.done()


def case_catch_up_leaves_a_dirty_tree_alone():
    r = Repo()
    open(os.path.join(r.dir, "a.txt"), "w").write("a\n")
    commit_all(r, "one")
    old = r.git("rev-parse", "HEAD").stdout.strip()
    open(os.path.join(r.dir, "b.txt"), "w").write("b\n")
    commit_all(r, "two")
    wt = os.path.join(r.dir, ".claude", "worktrees", "feat")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-feat", old)
    open(os.path.join(wt, "a.txt"), "w").write("changed\n")
    pretool(r, "Bash", {"command": "ls"}, cwd=wt)
    check("a moved session's worktree with uncommitted changes is not moved",
          r.git("rev-parse", "HEAD", cwd=wt).stdout.strip() == old
          and open(os.path.join(wt, "a.txt")).read() == "changed\n")
    r.done()


def case_status_line_red_only_when_it_should():
    r = Repo()
    commit_all(r, "init")
    sessions = os.path.join(r.root, "sessions")
    os.makedirs(sessions)
    r.env["EFFICIENCY_SESSIONS_DIR"] = sessions
    common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    cache = os.path.join(common, "efficiency", "main-dirty.json")

    def session(sid, cwd, pid):
        json.dump({"pid": pid, "sessionId": sid, "cwd": cwd, "kind": "interactive"},
                  open(os.path.join(sessions, "%s.json" % sid), "w"))

    def line(me):
        if os.path.exists(cache):
            os.remove(cache)
        env = dict(r.env)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        return subprocess.run([sys.executable, STATUSLINE],
                              input=json.dumps({"cwd": r.dir, "session_id": me}),
                              capture_output=True, text=True, env=env, timeout=30).stdout
    session("ME", r.dir, os.getppid())
    session("OTHER", os.path.join(r.dir, ".claude", "worktrees", "x"), os.getppid())
    open(os.path.join(r.dir, "wip.py"), "w").write("x\n")
    check("its own session file, from the payload's session_id, does not count as another",
          "🔴 main checkout" not in line("ME"))
    session("THIRD", r.dir, os.getppid())
    os.remove(os.path.join(r.dir, "wip.py"))
    check("another session there but a clean main checkout: no red line",
          "🔴 main checkout" not in line("ME"))
    r.done()


def case_critical_edit_waits_for_the_architect():
    """G-EVAL-CRITICAL-FLAKY: with `design:` in the critical routing, a session's first edit
    to a critical path is refused until the efficiency:architect agent has finished for it."""
    routing = ("tiers:\n  critical:\n    - \"secure/**\"\nrouting:\n"
               "  critical:   { design: opus, implement: sonnet, review: opus }\n")
    r = Repo(policy_extra=routing)
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "auth")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-auth")
    os.makedirs(os.path.join(wt, "secure"))
    target = os.path.join(wt, "secure", "auth.py")
    deny, out = pretool(r, "Edit", {"file_path": target}, cwd=wt)
    check("a critical edit before any design is refused, naming the architect",
          deny == "deny" and "efficiency:architect" in out and "secure/auth.py" in out
          and "efficiency:implementer-deep" in out, out)
    deny, out = pretool(r, "Write", {"file_path": os.path.join(wt, "notes.txt")}, cwd=wt)
    check("…a path outside the critical tier is not", deny != "deny", out)
    stop = {"hook_event_name": "SubagentStop", "agent_type": "efficiency:architect", "cwd": wt,
            "session_id": "S", "agent_id": "a1", "last_assistant_message": "the plan"}
    subprocess.run([sys.executable, INTEGRATE, "--hook", "subagent-stop"], cwd=wt, env=r.env,
                   input=json.dumps(stop), capture_output=True, text=True, timeout=30)
    deny, out = pretool(r, "Edit", {"file_path": target}, cwd=wt)
    check("…and once the architect has finished for the session, the edit goes ahead",
          deny != "deny", out)
    r.done()
    r = Repo(policy_extra=routing.replace("design: opus, ", ""))
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "auth")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-auth")
    deny, out = pretool(r, "Edit", {"file_path": os.path.join(wt, "secure", "auth.py")}, cwd=wt)
    check("a policy whose critical routing has no design: refuses nothing", deny != "deny", out)
    r.done()


def case_parallel_setups_start_once():
    """Parallel tool calls run their PreToolUse hooks concurrently: two of them reaching a
    new worktree together must start one setup, not two writing the same files."""
    r = Repo(policy_extra="  worktree_setup: \"sleep 1\"\n")
    wt = os.path.join(r.dir, ".claude", "worktrees", "twin")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-twin")
    jobs = os.path.join(r.root, "jobs")
    env = dict(r.env, EFFICIENCY_SHIP_DIR=jobs)
    go = time.time() + 1.5
    code = ("import sys, time; sys.path.insert(0, %r); import lanes; "
            "time.sleep(max(0, %r - time.time())); lanes.start_worktree_setup(%r, %r)"
            % (HERE, go, wt, os.path.join(HERE, "ship.py")))
    procs = [subprocess.Popen([sys.executable, "-c", code], env=env) for _ in range(6)]
    for p in procs:
        p.wait(timeout=30)
    time.sleep(1)
    recorded = [n for n in os.listdir(jobs) if n.endswith(".json")] if os.path.isdir(jobs) else []
    check("six setups started at the same instant on one worktree run exactly one",
          len(recorded) == 1, "jobs=%r" % recorded)
    # The same race, made certain: the second caller's look for the marker happens before
    # the first has written it — exists() answers False although the marker is there.
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "twin2")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-twin2")
    jobs2 = os.path.join(r.root, "jobs2")
    code = ("import sys, os; sys.path.insert(0, %r); import lanes; "
            "lanes.start_worktree_setup(%r, %r); "
            "os.path.exists = lambda p: False; lanes.start_worktree_setup(%r, %r)"
            % (HERE, wt2, os.path.join(HERE, "ship.py"), wt2, os.path.join(HERE, "ship.py")))
    subprocess.run([sys.executable, "-c", code], env=dict(r.env, EFFICIENCY_SHIP_DIR=jobs2), timeout=30)
    time.sleep(1)
    recorded = [n for n in os.listdir(jobs2) if n.endswith(".json")] if os.path.isdir(jobs2) else []
    check("a caller that looked before the marker was written still starts no second setup",
          len(recorded) == 1, "jobs=%r" % recorded)
    r.done()


def case_bash_waits_for_a_running_setup():
    """The session's first command in a new worktree is often its own `npm ci`/`composer
    install`, and the setup that same call starts would be writing the same tree under it.
    So a Bash call there waits for the setup to end — within a budget, never forever."""
    r = Repo(policy_extra="  worktree_setup: \"sleep 2 && echo done > setup-done.txt\"\n")
    commit_all(r, "init")
    wt = os.path.join(r.dir, ".claude", "worktrees", "slow")
    r.git("worktree", "add", "-q", wt, "-b", "worktree-slow")
    env = dict(r.env, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "jobs"))
    t0 = time.time()
    deny, out = pretool(r, "Bash", {"command": "composer install"}, cwd=wt, env=env)
    held = time.time() - t0
    check("the call that starts a worktree's setup is held until the setup has ended",
          deny != "deny" and os.path.exists(os.path.join(wt, "setup-done.txt")) and held >= 1.5,
          "held=%.1fs out=%s" % (held, out))
    t0 = time.time()
    pretool(r, "Bash", {"command": "ls"}, cwd=wt, env=env)
    check("…and once it has, the next call is not held", time.time() - t0 < 1.5)

    r.done()

    # A setup far longer than the budget: on a loaded machine the hook's own start takes seconds,
    # and with a 2s setup "went ahead" and "waited for the end" could not be told apart.
    r = Repo(policy_extra="  worktree_setup: \"sleep 12 && echo done > setup-done.txt\"\n")
    commit_all(r, "init")
    env = dict(r.env, EFFICIENCY_SHIP_DIR=os.path.join(r.root, "jobs"))
    wt2 = os.path.join(r.dir, ".claude", "worktrees", "slower")
    r.git("worktree", "add", "-q", wt2, "-b", "worktree-slower")
    t0 = time.time()
    pretool(r, "Bash", {"command": "ls"}, cwd=wt2, env=dict(env, EFFICIENCY_SETUP_WAIT="0.5"))
    held = time.time() - t0
    check("the wait is bounded: past its budget the call goes ahead",
          held < 10 and not os.path.exists(os.path.join(wt2, "setup-done.txt")), "held=%.1fs" % held)
    r.done()


CASES = [case_a_question_beside_a_running_command_is_heard, case_a_lane_running_its_own_command_waits_for_nobody, case_options_before_the_command_runs, case_open, case_waiting_and_status_line, case_close, case_close_after_the_queue_deleted_the_branch, case_watch_shows_tasks_progress_and_eta,
         case_reused_lane_name_is_not_landed, case_hint_marks_nothing_until_sent,
         case_waiting_raises_a_notification, case_final_report_once_when_every_lane_finished,
         case_final_report_reaches_the_session_at_its_prompt, case_last_lane_tells_an_idle_session, case_status_line_carries_the_observer_form, case_watch_blocked_says_for_what, case_watch_last_action_and_landed, case_watch_number_key_attaches, case_abandon, case_git_hook,
         case_git_hook_respects_others, case_hook_refresh, case_subagent_worktree_is_equipped,
         case_worktree_setup, case_main_checkout_edits_are_refused,
         case_session_start_says_it_in_the_main_checkout_only,
         case_moved_session_is_equipped_and_caught_up, case_moved_session_runs_its_own_gate,
         case_moved_session_integrates_its_branch, case_queue_hands_a_session_branch_back,
         case_status_line_marks_a_shared_dirty_checkout, case_review_findings_stay_fixed,
         case_isolation_waits_for_a_committed_policy, case_auto_isolation_lets_a_lone_session_stay, case_in_place_reason_replaces_the_worktree_steps,
         case_plan_is_written_in_the_main_checkout, case_plan_follows_the_session_into_its_worktree,
         case_plan_of_in_place_work_is_delivered_with_it, case_uncommitted_names_the_first_path_whole,
         case_catch_up_leaves_a_dirty_tree_alone,
         case_status_line_red_only_when_it_should, case_critical_edit_waits_for_the_architect,
         case_parallel_setups_start_once, case_bash_waits_for_a_running_setup]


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
