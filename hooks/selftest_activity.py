#!/usr/bin/env python3
"""Selftest for hooks/activity.py: what it shows, and above all what `stop` kills and leaves alone.

    python3 hooks/activity.py --selftest

Real queues in throwaway repositories (selftest_integrate's `Repo`), real runners, real gates that
take long enough to be caught in the act. Every process a case starts is its own.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import activity                    # noqa: E402
import selftest_integrate as si    # noqa: E402
import ship                        # noqa: E402

ACTIVITY = os.path.join(HERE, "activity.py")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), str(detail)))


def until(test, limit=30):
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(0.1)
    return False


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class Repo(si.Repo):
    def __init__(self, **kw):
        super().__init__(**kw)
        # no session of the developer's is ever read, and no shell of theirs is ever a candidate
        self.env["EFFICIENCY_SESSIONS_DIR"] = os.path.join(self.root, "sessions")
        self.env["EFFICIENCY_NO_NOTIFY"] = "1"
        self.env["EFFICIENCY_ACTIVITY_LEFTOVERS"] = "off"
        os.makedirs(self.env["EFFICIENCY_SESSIONS_DIR"])

    def act(self, *args):
        p = subprocess.run([sys.executable, ACTIVITY] + list(args), cwd=self.dir, env=self.env,
                           capture_output=True, text=True, timeout=120)
        return p.stdout + p.stderr

    def line(self):
        env = dict(self.env, CLAUDE_PROJECT_DIR=self.dir, NO_COLOR="1", COLUMNS="200")
        return subprocess.run([sys.executable, os.path.join(HERE, "statusline.py")], input="{}", env=env,
                              capture_output=True, text=True, timeout=30).stdout

    def runner(self):
        return subprocess.Popen([sys.executable, si.INTEGRATE, "run"], cwd=self.dir, env=self.env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, start_new_session=True)

    def lock(self):
        return os.path.exists(os.path.join(self.dir, ".git", "efficiency", "queue", "lock"))


def slow_gate(root):
    """A gate that writes its pid, waits while `hold` exists, and is green."""
    return ("echo $$ > %s/gate.pid; while [ -f %s/hold ]; do sleep 0.2; done; true" % (root, root))


def case_stop_during_the_gate():
    side = tempfile.mkdtemp(prefix="activity-selftest-")
    r = Repo(gate=slow_gate(side))
    p = None
    try:
        open(os.path.join(side, "hold"), "w").close()
        r.lane("a", {"a.txt": "a\n"})
        r.lane("b", {"b.txt": "b\n"})
        r.q("submit", "worktree-a", "--no-run")
        r.q("submit", "worktree-b", "--no-run")
        p = r.runner()
        pidfile = os.path.join(side, "gate.pid")
        until(lambda: os.path.exists(pidfile) and open(pidfile).read().strip())
        gate = int(open(pidfile).read())
        line = r.line()
        check("the status line names the branch, the step, how long, and who waits",
              "integrating worktree-a · gate " in line and "waiting: worktree-b" in line, line)
        shown = r.act()
        check("…and so does the command", "integrating worktree-a · gate " in shown, shown)
        out = r.act("stop")
        p.wait(timeout=20)
        e = r.entry("worktree-a")
        check("stop interrupts an integration in its gate, and says so", "interrupted, back in the queue" in out, out)
        check("…the gate's process is gone", not alive(gate))
        check("…the branch is queued again, with no repair spent on it and no session opened",
              e.get("status") == "queued" and not e.get("fix_attempts") and not r.claude_calls(), json.dumps(e))
        check("…the lock is free", not r.lock())
        line = r.line()
        check("the status line says the developer stopped it, and how it resumes",
              "stopped by you" in line and "resume" in line, line)
        os.remove(os.path.join(side, "hold"))
        subprocess.run([sys.executable, os.path.join(HERE, "prompt-reminder.py")], env=r.env,
                       input=json.dumps({"prompt": "hello", "cwd": r.dir}), capture_output=True, text=True, timeout=30)
        r.q("run")
        time.sleep(1)
        check("no prompt and no runner restarts a stopped queue", r.entry("worktree-a").get("status") == "queued")
        t = time.time()
        code, said = r.q("submit", "worktree-a", "--wait")
        check("a session that waits is told at once, and told not to resume it",
              code == 1 and "developer stopped" in said and time.time() - t < 10, said)
        out = r.act("resume")
        landed = until(lambda: r.entry("worktree-b").get("status") == "done", 60)
        check("resume lands everything that waited", landed and r.remote_has("work of a"), out)
        line = r.line()
        check("what landed is said on the status line", "✓" in line and "worktree-b landed" in line, line)
    finally:
        if p and p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_stop_leaves_a_delivery_to_finish():
    side = tempfile.mkdtemp(prefix="activity-selftest-")
    r = Repo(policy_extra='after:\n  - when: integrate\n    run: "touch %s/started; sleep 4; touch %s/deployed"\n'
             % (side, side))
    p = None
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.lane("b", {"b.txt": "b\n"})
        r.q("submit", "worktree-a", "--no-run")
        r.q("submit", "worktree-b", "--no-run")
        p = r.runner()
        until(lambda: os.path.exists(os.path.join(side, "started")))
        out = r.act("stop")
        p.wait(timeout=60)
        check("stop leaves a deploy in progress to finish", "left to finish" in out
              and os.path.exists(os.path.join(side, "deployed")) and r.entry("worktree-a").get("status") == "done", out)
        check("…and nothing after it starts", r.entry("worktree-b").get("status") == "queued",
              json.dumps(r.entry("worktree-b")))
    finally:
        if p and p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_leftover_waits():
    """Decided on a made-up process table: the real one holds the developer's own shells."""
    zsh = "/bin/zsh -c source /x/.claude/shell-snapshots/s.sh && eval '%s' < /dev/null && pwd"
    table = {
        10: (1, 9000, zsh % "until [ -f x ]; do sleep 5; done"), 11: (10, 3, "sleep 5"),
        20: (1, 9000, zsh % "npm start"), 21: (20, 9000, "node server.js"),
        30: (99, 9000, zsh % "sleep 900"), 31: (30, 9000, "sleep 900"),
        40: (1, 9000, "/bin/zsh -c my-own-script"), 41: (40, 1, "sleep 5"),
        50: (1, 9000, zsh % "true"),
        60: (1, 9000, zsh % "python3 x.py; sleep 3"), 61: (60, 9, "python3 x.py"), 62: (61, 1, "sleep 3"),
    }
    check("only a wait whose session is gone is a leftover: not a server, not a live session's wait, "
          "not a shell Claude did not start, not one with nothing under it, not one still computing",
          activity.leftover_waits(table) == [10], activity.leftover_waits(table))
    heredoc = "/bin/zsh -c source /x/.claude/shell-snapshots/s.sh && eval 'cat <<'\"'\"'E'\"'\"'\\012hi\\012E' && pwd -P"
    check("what a command runs is shown without its wrapping, a here-document's included",
          activity.said(table[20][2]) == "npm start" and activity.said(heredoc) == "cat <<'E' hi E",
          activity.said(heredoc))


def case_small_readers():
    check("elapsed times are read as ps writes them",
          [activity.seconds(x) for x in ("00:07", "02:03:04", "04-02:25:07")] == [7, 7384, 354307])
    done = lambda took, why="": {"status": "done", "done": 1, "steps": {
        "rebase": {"at": 100}, "stamp": {"at": 100}, "gate": {"at": 100 + took, "detail": why}}}
    check("the usual gate is the median, and a skipped gate is not one",
          activity.usual_gate([done(60), done(300), done(900), done(1, "skipped: x")]) == 300
          and activity.usual_gate([]) == 0)
    r = Repo()
    try:
        check("an idle machine says nothing on the status line", "⏳" not in r.line() and "✓ " not in
              r.line().replace("✓ backlog", ""), r.line())
        check("resume without a stop says so", "was not paused" in r.act("resume"))
        subprocess.run([sys.executable, os.path.join(HERE, "session-start.py")], cwd=r.dir,
                       env=dict(r.env, CLAUDE_PROJECT_DIR=r.dir, CLAUDE_PLUGIN_ROOT=os.path.dirname(HERE)),
                       input=json.dumps({"cwd": r.dir, "session_id": "s", "source": "startup"}),
                       capture_output=True, text=True, timeout=60)
        check("a project adopted before this release gets the tool, and not an untracked file",
              os.path.exists(os.path.join(r.dir, ".efficiency", "activity.py"))
              and "activity.py" not in r.git("status", "--short", "-uall"), r.git("status", "--short", "-uall"))
    finally:
        r.done()


CASES = [case_small_readers, case_leftover_waits, case_stop_during_the_gate,
         case_stop_leaves_a_delivery_to_finish]


def run():
    for c in CASES:
        try:
            c()
        except Exception as exc:
            check(c.__name__, False, "raised %r" % exc)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "\n      " + detail))
    print("%d check(s), %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
