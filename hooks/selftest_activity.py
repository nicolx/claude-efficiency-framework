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
import re
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import activity                    # noqa: E402
import selftest_integrate as si    # noqa: E402
from selftest_lanes import refuses_what_it_does_not_know  # noqa: E402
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


def quiet(r):
    """No shell of the developer's is a candidate, and no project of theirs is known."""
    r.env["EFFICIENCY_ACTIVITY_LEFTOVERS"] = "off"
    r.env["EFFICIENCY_ACTIVITY_DIR"] = os.path.join(r.root, "activity")


def act(r, *args, cwd=None):
    p = subprocess.run([sys.executable, ACTIVITY] + list(args), cwd=cwd or r.dir, env=r.env,
                       capture_output=True, text=True, timeout=120)
    return p.stdout + p.stderr


def start(r, *args):
    return subprocess.Popen([sys.executable, si.INTEGRATE] + list(args), cwd=r.dir, env=r.env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            start_new_session=True)


def end(*procs):
    for p in procs:
        if p and p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)



def seed_inventory(root):
    """Write the tools inventory session-start would otherwise detect, as selftest.py does.

    Without it, every case that runs session-start launches the real detection, detached: it asks
    each tool installed on this machine for its version (docling and marker take most of a minute
    of CPU each), and it outlives the case. Measured: up to 21 at once during these two suites.
    Excluded from git, so the repo's status is what the case made it.
    """
    with open(os.path.join(root, ".efficiency", "tools.md"), "w") as fh:
        fh.write("# Operational tools on this machine\n\nNone recorded: a selftest fixture.\n")
    exclude = os.path.join(root, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    with open(exclude, "a") as fh:
        fh.write("\n**/.efficiency/tools.md\n")

class Repo(si.Repo):
    def __init__(self, **kw):
        super().__init__(**kw)
        # no session of the developer's is ever read, and no shell of theirs is ever a candidate
        self.env["EFFICIENCY_SESSIONS_DIR"] = os.path.join(self.root, "sessions")
        self.env["EFFICIENCY_NO_NOTIFY"] = "1"
        quiet(self)
        os.makedirs(self.env["EFFICIENCY_SESSIONS_DIR"])
        seed_inventory(self.dir)

    def act(self, *args):
        return act(self, *args)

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


def case_options_before_the_command_runs():
    r = Repo()
    try:
        os.makedirs(os.path.join(r.dir, ".git", "efficiency", "queue"), exist_ok=True)
        paused = os.path.join(r.dir, ".git", "efficiency", "queue", "paused.json")
        refuses_what_it_does_not_know(check, activity, r)
        r.act("stop", "--everwhere")
        check("a mistyped `stop --everywhere` pauses nothing", not os.path.exists(paused))
        r.act("stop")
        r.act("resume", "--help")
        check("`resume --help` leaves a paused queue paused", os.path.exists(paused))
    finally:
        r.done()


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
        check("…and the time it was written, since an idle session never redraws it",
              re.search(r"· at \d\d:\d\d", line), line)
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
    zsh = lambda ms, what: ("/bin/zsh -c source /x/.claude/shell-snapshots/snapshot-zsh-%d-ab.sh && eval '%s' "
                            "< /dev/null && pwd" % (ms, what))
    old, new = 1700000000000, 1700000900000
    table = {
        5: (1, 100, "claude"),
        10: (1, 9000, zsh(old, "until [ -f x ]; do sleep 5; done")), 11: (10, 3, "sleep 5"),
        15: (1, 9000, zsh(new, "( sleep 300; do-something ) &")), 16: (15, 3, "sleep 300"),
        20: (1, 9000, zsh(old, "npm start")), 21: (20, 9000, "node server.js"),
        30: (5, 9000, zsh(old, "sleep 900")), 31: (30, 9000, "sleep 900"),
        40: (1, 9000, "/bin/zsh -c my-own-script"), 41: (40, 1, "sleep 5"),
        50: (1, 9000, zsh(old, "true")),
        60: (1, 9000, zsh(old, "python3 x.py; sleep 3")), 61: (60, 9, "python3 x.py"), 62: (61, 1, "sleep 3"),
    }
    real = activity.sessions
    try:
        activity.sessions = lambda: [{"pid": 5, "cwd": "/", "startedAt": 1700000500000}]
        found = activity.leftover_waits(table)
        check("only a wait older than every live session is a leftover: not a live session's detached "
              "wait, a server, a wait with a parent, a shell Claude did not start, one with nothing "
              "under it, or one still computing", found == [10], found)
        activity.sessions = lambda: [{"pid": 5, "cwd": "/"}]
        check("…and when a session's age is unknown, nothing is", activity.leftover_waits(table) == [])
        activity.sessions = lambda: []
        check("…nor when no session can be seen at all", activity.leftover_waits(table) == [])
    finally:
        activity.sessions = real
    heredoc = "/bin/zsh -c source /x/.claude/shell-snapshots/s.sh && eval 'cat <<'\"'\"'E'\"'\"'\\012hi\\012E' && pwd -P"
    check("what a command runs is shown without its wrapping, a here-document's included",
          activity.said(table[20][2]) == "npm start" and activity.said(heredoc) == "cat <<'E' hi E",
          activity.said(heredoc))


def case_one_full_gate_on_the_machine():
    side = tempfile.mkdtemp(prefix="turn-selftest-")
    log = os.path.join(side, "log")
    slow = "echo in-$NAME >> %s; sleep 3; echo out-$NAME >> %s" % (log, log)
    took = lambda: open(log).read().split() if os.path.exists(log) else []
    a = Repo(gate=slow)
    b = Repo(gate=slow, policy_extra='levels:\n  quick_gate: "echo quick-$NAME >> %s"\n  small_lines: 3\n' % log)
    for r, name in ((a, "a"), (b, "b")):
        r.env.update(NAME=name, EFFICIENCY_ACTIVITY_DIR=os.path.join(side, "machine"))
        r.env.pop("EFFICIENCY_GATE_TURN", None)   # this suite runs inside a gate that holds the real one

    def until(what, seconds=60):
        end = time.time() + seconds
        while not what() and time.time() < end:
            time.sleep(0.05)
        return what()
    try:
        a.lane("x", {"x.txt": "x\n" * 9})
        b.lane("y", {"y.txt": "y\n" * 9})
        a.q("submit", "worktree-x", "--no-run")
        b.q("submit", "worktree-y", "--no-run")
        pa = a.runner()
        until(lambda: "in-a" in took())
        pb = b.runner()
        name = os.path.basename(a.dir)
        check("a second project's full gate waits, and says for whom",
              until(lambda: "waiting for the gate of " + name in b.act("show"), 10), b.act("show"))
        pa.wait(timeout=60), pb.wait(timeout=60)
        check("…then runs, one after the other", took() == ["in-a", "out-a", "in-b", "out-b"], took())
        e = b.entry("worktree-y")
        check("…and the wait is not counted in how long its gate takes", 0 < activity.usual_gate([e]) < 5,
              activity.usual_gate([e]))

        os.remove(log)
        a.lane("x2", {"x2.txt": "x\n" * 9})
        b.lane("y2", {"y2.txt": "y\n"})
        a.q("submit", "worktree-x2", "--no-run")
        pa = a.runner()
        until(lambda: "in-a" in took())
        b.q("submit", "worktree-y2", "--wait")
        check("a quick gate does not wait", took()[:2] == ["in-a", "quick-b"], took())
        pa.wait(timeout=60)

        os.remove(log)
        a.lane("x3", {"x3.txt": "x\n" * 9})
        b.lane("y3", {"y3.txt": "y\n" * 9})
        a.q("submit", "worktree-x3", "--no-run")
        b.q("submit", "worktree-y3", "--no-run")
        pa = a.runner()
        until(lambda: "in-a" in took())
        pb = b.runner()
        until(lambda: "waiting for the gate" in b.act("show"), 10)
        b.act("stop")
        pb.wait(timeout=60)
        check("one that waits can be stopped like one that runs",
              b.entry("worktree-y3").get("status") == "queued" and "in-b" not in took(), b.entry("worktree-y3"))
        os.killpg(pa.pid, signal.SIGKILL)
        pa.wait()
        start = time.time()
        b.act("resume")
        check("a holder killed outright frees the turn at once",
              until(lambda: "in-b" in took(), 20) and time.time() - start < 10, took())
        until(lambda: b.entry("worktree-y3").get("status") == "done")

        import ship
        os.environ["EFFICIENCY_ACTIVITY_DIR"], held = os.path.join(side, "machine"), os.environ.pop(
            "EFFICIENCY_GATE_TURN", None)
        try:
            with ship.gate_turn("/p/one", 5) as env:
                check("a gate that starts gates of its own does not wait for itself",
                      env.get("EFFICIENCY_GATE_TURN") == "held")
                start = time.time()
                with ship.gate_turn("/p/two", 1):
                    check("past the wait it runs anyway", 1 <= time.time() - start < 5, time.time() - start)
        finally:
            os.environ.pop("EFFICIENCY_ACTIVITY_DIR")
            if held:
                os.environ["EFFICIENCY_GATE_TURN"] = held
    finally:
        a.done()
        b.done()
        shutil.rmtree(side, ignore_errors=True)


class Turn:
    """Somebody else's full gate, holding the turn of a machine made for the case."""

    def __init__(self, side, seconds):
        self.p = subprocess.Popen([sys.executable, "-c", (
            "import sys, time; sys.path.insert(0, %r); import ship\n"
            "with ship.gate_turn('/p/other', 5):\n    print('held', flush=True); time.sleep(%s)") % (HERE, seconds)],
            env=turn_env(side), stdout=subprocess.PIPE, text=True)
        self.p.stdout.readline()
        self.until = time.time() + seconds

    def end(self):
        self.p.kill()
        self.p.wait()
        self.p.stdout.close()


def turn_env(side, env=None):
    env = dict(env or os.environ, EFFICIENCY_ACTIVITY_DIR=os.path.join(side, "machine"))
    env.pop("EFFICIENCY_GATE_TURN", None)
    return env


def case_the_turn_only_delays():
    side = tempfile.mkdtemp(prefix="turn-selftest-")
    r = Repo(gate="echo x >> %s/ran" % side, policy_extra="  gate_wait: 0\n")
    r.env = turn_env(side, r.env)
    ran = lambda: os.path.exists(os.path.join(side, "ran"))
    stop = ("import importlib.util as u, sys, time; s = u.spec_from_file_location('a', %r); a = u.module_from_spec(s); "
            "s.loader.exec_module(a); a.STARTED -= float(sys.argv[2]); t = time.time(); "
            "print(a.run_gate(sys.argv[1], %%r)[0], int(time.time() - t))") % os.path.join(HERE, "autopilot-stop.py")

    def autopilot(cwd, used=0, gate="true", env=None):
        return subprocess.Popen([sys.executable, "-c", stop % cwd, gate, str(used)], env=env or r.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def said(p):
        return p.communicate(timeout=60)[0].split()
    try:
        other = Turn(side, 30)
        r.lane("z", {"z.txt": "z\n" * 9})
        start = time.time()
        r.q("submit", "worktree-z", "--wait")
        check("`gate_wait: 0` never waits, in the queue", ran() and time.time() - start < 20)
        check("…nor in the autopilot", said(autopilot(r.dir)) == ["True", "0"])
        r.policy("  gate_wait: soon\n")
        check("a wait that is not a number is the default one", subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, %r); import integrate; "
             "print(integrate.gate_wait('.'))" % HERE], cwd=r.dir, capture_output=True, text=True).stdout.strip() == "1800")
        r.policy("")
        check("an autopilot that has used its time does not wait, and its gate still has all of its own",
              said(autopilot(r.dir, used=240)) == ["True", "0"])
        wt = os.path.join(r.dir, ".claude", "worktrees", "lane-a")
        r.git("worktree", "add", "-q", wt, "-b", "lane-a")
        p = autopilot(wt)
        end = time.time() + 15
        while "autopilot · waiting for the gate of other" not in r.act("show") and time.time() < end:
            time.sleep(0.2)
        check("an autopilot that waits is in the view, under its project", "autopilot · waiting for the gate of other"
              in r.act("show"), r.act("show"))
        other.end()
        out = said(p)
        check("…and runs its gate when the turn is free", out[:1] == ["True"] and int(out[1]) >= 1, out)
        check("…and is gone from the view", "waiting for the gate" not in r.act("show"), r.act("show"))
        p = autopilot(wt, gate="sleep 4")
        lock = os.path.join(side, "machine", "gate.lock")
        time.sleep(2)
        check("the turn names the project, not the worktree it was taken from",
              (ship.read(lock) or {}).get("project") == os.path.basename(r.dir), ship.read(lock))
        said(p)

        hooks = json.load(open(os.path.join(HERE, "hooks.json")))["hooks"]["Stop"]
        declared = [h["timeout"] for g in hooks for h in g["hooks"] if h["command"].endswith('autopilot-stop.py"')]
        text = open(os.path.join(HERE, "autopilot-stop.py")).read()
        check("the autopilot's idea of its own timeout is the one hooks.json gives it",
              declared and "HOOK_TIMEOUT = %d " % declared[0] in text, declared)

        blocked = os.path.join(side, "file")
        open(blocked, "w").close()
        env = dict(r.env, EFFICIENCY_ACTIVITY_DIR=os.path.join(blocked, "machine"))
        check("a turn that cannot be taken stops no gate", said(autopilot(r.dir, env=env)) == ["True", "0"])
        check("…nor turns a red one green", said(autopilot(r.dir, gate="false", env=env))[:1] == ["False"])

        other = Turn(side, 30)
        nested = dict(r.env, EFFICIENCY_GATE_TURN="held")
        check("a gate inside a gate does not wait", said(autopilot(r.dir, env=nested)) == ["True", "0"])
        home = dict(r.env, CLAUDE_CONFIG_DIR=os.path.join(side, "home"))
        home.pop("EFFICIENCY_ACTIVITY_DIR")
        said(autopilot(r.dir, env=home))
        check("a throwaway project never touches the machine's turn", not os.path.exists(os.path.join(side, "home")))
        other.end()
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_waiting_behind_one_that_waits():
    side = tempfile.mkdtemp(prefix="turn-selftest-")
    r = Repo(gate="true", policy_extra="  wait_timeout: 4\n  exclusive_wait: 4\n")
    r.env = turn_env(side, r.env)
    try:
        other = Turn(side, 9)
        for n in "ab":
            r.lane(n, {n + ".txt": n * 9})
        r.q("submit", "worktree-a", "--no-run")
        p = r.runner()
        time.sleep(1)
        x = subprocess.Popen([sys.executable, si.INTEGRATE, "exclusive", "--label", "x", "--", "true"], cwd=r.dir,
                             env=r.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        code, out = r.q("submit", "worktree-b", "--wait")
        check("another project's gate does not use up the limit of a branch queued behind the one that waits",
              code == 0 and time.time() >= other.until - 1, out)
        text = x.communicate(timeout=60)[0]
        check("…nor that of a release waiting for the queue", x.returncode == 0, text)
        p.wait(timeout=60)
        other.end()
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_every_full_gate_takes_the_turn():
    """The two paths the other cases do not cross: an in-place delivery and a diverged base."""
    side = tempfile.mkdtemp(prefix="turn-selftest-")
    log = os.path.join(side, "log")
    turns = lambda: open(log).read().split() if os.path.exists(log) else []
    gate = "cat %s/machine/gate.lock | grep -c project >> %s; true" % (side, log)
    t = si.InPlace(gate=gate)
    t.r.env = turn_env(side, t.r.env)
    try:
        t.session("s1")
        t.alone(True)
        t.allow("s1", ["src/a.txt"])
        t.edit("src/a.txt", "a\n")
        code, out = t.deliver("s1")
        check("an in-place delivery gates with the turn taken", code == 0 and turns() == ["1"], "%s %s" % (turns(), out))
    finally:
        t.done()
    os.remove(log)
    shutil.rmtree(os.path.join(side, "machine"))
    r = Repo(gate=gate)
    r.env = turn_env(side, r.env)
    try:
        hook = si.reject_pushes(r)
        r.lane("p", {"p.txt": "p\n"})
        r.q("submit", "worktree-p", "--no-run")
        r.q("run")
        os.remove(hook)
        si.remote_moves_ahead(r, "one", {"theirs.txt": "t\n"})
        shutil.rmtree(os.path.join(side, "machine"))
        code, out = r.q("thaw", "--retry", "--wait")
        check("…and so does the gate after a diverged base", code == 0 and turns()[-1:] == ["1"] and len(turns()) > 1,
              "%s %s" % (turns(), out))
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)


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


def case_second_stop_spares_the_rebase():
    side = tempfile.mkdtemp(prefix="activity-selftest-")
    r = Repo(gate=slow_gate(side))
    hold, slow, pidfile = (os.path.join(side, n) for n in ("hold", "slow", "gate.pid"))
    p = None
    try:
        open(hold, "w").close()
        wt = r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        p = r.runner()
        until(lambda: os.path.exists(pidfile))
        r.act("stop")
        p.wait(timeout=20)
        r.write("moved.txt", "m\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "main moved")
        r.git("push", "-q", "origin", "main")
        hook = os.path.join(r.dir, ".git", "hooks", "pre-rebase")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\ntouch %s.seen\nwhile [ -f %s ]; do sleep 0.1; done\n" % (slow, slow))
        os.chmod(hook, 0o755)
        open(slow, "w").close()
        r.act("resume")
        until(lambda: os.path.exists(slow + ".seen"))
        line = r.line()
        check("a resumed integration shows the step it is in, not the one it had reached",
              "· rebase " in line, line)
        subprocess.Popen(["/bin/sh", "-c", "sleep 1.5; rm %s" % slow])
        out = r.act("stop")
        e = r.entry("worktree-a")
        check("a stop during the rebase waits for it, and interrupts the gate after it",
              "in its gate" in out and e.get("status") == "queued" and not e.get("fix_attempts"), out)
        check("…so the branch is never left mid-rebase", "rebase in progress" not in r.git("status", cwd=wt))
        os.remove(hold)
        r.act("resume")
        check("…and it lands on resume", until(lambda: r.entry("worktree-a").get("status") == "done", 60),
              json.dumps(r.entry("worktree-a")))
    finally:
        end(p)
        r.act("stop")
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_stop_spares_a_deploy_beside_a_dead_runners_entry():
    side = tempfile.mkdtemp(prefix="activity-selftest-")
    r = Repo()
    p = None
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        r.set_entry("worktree-a", status="running", doing={
            "step": "gate", "at": time.time(), "pid": 999999, "host": activity.ship.socket.gethostname()})
        check("an entry whose runner died is not shown as working", "interrupted" in r.line(), r.line())
        p = start(r, "exclusive", "--label", "deploy", "--",
                  "touch %s/started; sleep 3; touch %s/deployed" % (side, side))
        until(lambda: os.path.exists(os.path.join(side, "started")))
        out = r.act("stop")
        p.wait(timeout=60)
        check("stop never kills a deploy, whatever a dead runner's entry says",
              "`deploy` is left to finish" in out and p.returncode == 0
              and os.path.exists(os.path.join(side, "deployed")), out)
    finally:
        end(p)
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_everywhere_both_ways():
    a, b = Repo(), Repo()
    try:
        a.env["EFFICIENCY_ACTIVITY_DIR"] = b.env["EFFICIENCY_ACTIVITY_DIR"] = os.path.join(a.root, "activity")
        for r in (a, b):   # what session-start does, with no session left in either afterwards
            subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import activity; "
                            "activity.remember(%r)" % (HERE, r.dir)], env=r.env, timeout=30)
        b.lane("x", {"x.txt": "x\n"})
        b.q("submit", "worktree-x", "--no-run")
        held = lambda r: os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "paused.json"))
        a.act("stop", "--everywhere")
        check("stop --everywhere reaches a project nobody is in", held(a) and held(b))
        out = a.act("resume", "--everywhere")
        check("…and resume --everywhere reaches it too, and its work lands", not held(b)
              and until(lambda: b.entry("worktree-x").get("status") == "done", 60), out)
        job = subprocess.Popen([sys.executable, os.path.join(HERE, "ship.py"), "--label", "deploy", "--", "sleep 5"],
                               cwd=b.dir, env=b.env, stdout=subprocess.DEVNULL, start_new_session=True)
        seen = until(lambda: "deploy ·" in a.act(), 5)
        end(job)
        check("a deploy in a project with no session is listed from another one", seen)
    finally:
        a.done()
        b.done()


def case_in_place_waits_for_the_resume():
    t = si.InPlace(gate="true")
    try:
        r = t.r
        quiet(r)
        t.session("s1")
        t.alone(True)
        t.allow("s1", ["src/a.txt"])
        t.edit("src/a.txt", "a\n")
        act(r, "stop")
        code, out = t.deliver("s1", "--auto")
        check("an in-place delivery does not push past the brake, and it costs no attempt",
              code == 1 and "developer stopped" in out and "src/a.txt" not in t.remote_files()
              and not t.registry("s1").get("attempts"), out)
        t.r.policy('after:\n  - when: integrate\n    run: "sleep 4"\n')
        r.git("commit", "-qam", "policy")
        act(r, "resume")
        shown = []
        until(lambda: shown.append(act(r)) or "inplace-s1 · push" in shown[-1], 20)
        check("an in-place delivery shows its push as a push", "inplace-s1 · push" in shown[-1], shown[-1])
        check("…and resume delivers it, with no turn of its session needed",
              until(lambda: "src/a.txt" in t.remote_files(), 30))
        until(lambda: not os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "lock")), 10)
    finally:
        t.done()


def case_exclude_keeps_the_last_rule():
    r = Repo()
    try:
        path = os.path.join(r.dir, ".git", "info", "exclude")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("secrets.env")   # no final newline
        for _ in range(2):
            subprocess.run([sys.executable, os.path.join(HERE, "session-start.py")], cwd=r.dir,
                           env=dict(r.env, CLAUDE_PROJECT_DIR=r.dir, CLAUDE_PLUGIN_ROOT=os.path.dirname(HERE)),
                           input=json.dumps({"cwd": r.dir, "session_id": "s", "source": "startup"}),
                           capture_output=True, text=True, timeout=60)
        text = open(path).read()
        check("the exclude rule is added once, and never joined to the developer's last one",
              text == "secrets.env\n**/.efficiency/activity.py\n", repr(text))
    finally:
        r.done()


def case_an_old_session_does_not_downgrade_the_tools():
    r = Repo()
    old = os.path.join(r.root, "old-plugin")
    try:
        shutil.copytree(os.path.dirname(HERE), old, ignore=lambda d, names: [
            n for n in names if n.startswith(".") and n != ".claude-plugin" or n == "docs"])
        manifest = os.path.join(old, ".claude-plugin", "plugin.json")
        data = json.load(open(manifest))
        data["version"] = "0.0.1"
        json.dump(data, open(manifest, "w"))
        with open(os.path.join(old, "hooks", "ship.py"), "a") as fh:
            fh.write("# old\n")
        tool = os.path.join(r.dir, ".efficiency", "ship.py")

        def session(plugin):
            subprocess.run([sys.executable, os.path.join(plugin, "hooks", "session-start.py")], cwd=r.dir,
                           env=dict(r.env, CLAUDE_PROJECT_DIR=r.dir, CLAUDE_PLUGIN_ROOT=plugin),
                           input=json.dumps({"cwd": r.dir, "session_id": "s", "source": "clear"}),
                           capture_output=True, text=True, timeout=60)
            return open(tool).read().endswith("# old\n")
        check("an older plugin alone puts its own tools in", session(old))
        check("…a newer one replaces them", not session(os.path.dirname(HERE)))
        check("…and a session still open on the old one does not put them back", not session(old))
        d = os.path.join(r.dir, ".git", "efficiency")
        seen = os.path.join(d, next(n for n in os.listdir(d) if n.startswith("tools-")))
        ship.write(seen, dict(ship.read(seen), at=time.time() - 4 * 86400))
        check("…while a plugin rolled back on purpose gets its tools again after three days", session(old))
    finally:
        r.done()


CASES = [case_options_before_the_command_runs, case_one_full_gate_on_the_machine, case_the_turn_only_delays,
         case_waiting_behind_one_that_waits, case_every_full_gate_takes_the_turn,
         case_an_old_session_does_not_downgrade_the_tools, case_exclude_keeps_the_last_rule, case_in_place_waits_for_the_resume, case_everywhere_both_ways,
         case_stop_spares_a_deploy_beside_a_dead_runners_entry, case_second_stop_spares_the_rebase,
         case_small_readers, case_leftover_waits, case_stop_during_the_gate,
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
