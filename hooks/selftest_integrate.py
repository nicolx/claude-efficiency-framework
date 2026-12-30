#!/usr/bin/env python3
"""Selftest for hooks/integrate.py, the integration queue.

    python3 hooks/integrate.py --selftest

Real git, a real bare remote, real worktrees, the real ship.py for the push and
its `after:` steps. Only `claude` is fake, first on PATH: it records its
arguments and says "backgrounded" for the forked resume that starts a fix.

A guard without a case that shows it firing is decorative (CLAUDE.md rule 4),
so every refusal below is made to happen.
"""

import hashlib
import json
import os

# A selftest must never raise a banner on the developer's screen; the cases that test the
# notifier name their own (EFFICIENCY_NOTIFIER) and clear this.
os.environ.setdefault("EFFICIENCY_NO_NOTIFY", "1")
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
INTEGRATE = os.path.join(HERE, "integrate.py")
LANES = os.path.join(HERE, "lanes.py")

RESULTS = []

FAKE_CLAUDE = r'''#!/bin/sh
echo "claude $*" >> "$FAKE_LOG"
case "$1" in
  --bg) echo "backgrounded · fe12ab34" ;;
  agents) echo "[]" ;;
  stop) echo "stopped $2"
    # What `claude stop` does to a session inside a Bash call (§ 26, stopkill): its whole
    # process tree dies. A test registers the session's pid in $FAKE_SESSIONS/<id>.pid.
    [ -n "$FAKE_SNAPSHOT" ] && cat "$FAKE_SNAPSHOT_FROM"/entry-*.json > "$FAKE_SNAPSHOT" 2>/dev/null
    if [ -n "$FAKE_SESSIONS" ] && [ -f "$FAKE_SESSIONS/$2.pid" ]; then
      python3 - "$(cat "$FAKE_SESSIONS/$2.pid")" <<'PY'
import os, signal, subprocess, sys
root = int(sys.argv[1])
kids = {}
for line in subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout.split("\n"):
    f = line.split()
    if len(f) == 2:
        kids.setdefault(int(f[1]), []).append(int(f[0]))
tree, todo = [], [root]
while todo:
    pid = todo.pop()
    tree.append(pid)
    todo += kids.get(pid, [])
me = os.getpid()
for pid in [x for x in tree if x not in (root, me)] + [root]:
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
PY
    fi ;;
  rm) echo "removed $2" ;;
esac
'''

POLICY = """---
gate: "true"
queue:
  queue_gate: "test ! -f red.txt"
  fix_retries: 2
%s---
"""


CASE = [""]   # the case running now, so a failure says where it came from


def check(name, ok, detail=""):
    RESULTS.append(("[%s] %s" % (CASE[0], name) if CASE[0] else name, bool(ok), detail))


def entry_detail(e):
    """What a failing check on a queue entry needs to say: its status and step, and every step
    that did not end ok, each with its whole detail. A blind 400-character cut of the entry cut the
    report before the gate step, so a flake under load said nothing of its cause."""
    try:
        steps = e.get("steps") or {}
        bad = ["%s=%s: %s" % (k, (v or {}).get("status"), (v or {}).get("detail") or "")
               for k, v in steps.items() if (v or {}).get("status") != "ok"]
        return "status=%s step=%s detail=%s | steps not ok: %s | done: %s" % (
            e.get("status"), e.get("step"), e.get("detail") or "", "; ".join(bad) or "none",
            ", ".join(k for k, v in steps.items() if (v or {}).get("status") == "ok") or "none")
    except Exception:
        return json.dumps(e)


class Repo:
    def __init__(self, policy_extra="", gate="test ! -f red.txt"):
        self.gate = gate
        self.root = tempfile.mkdtemp(prefix="integrate-selftest-")
        self.dir = os.path.join(self.root, "repo")
        self.remote = os.path.join(self.root, "remote.git")
        self.bin = os.path.join(self.root, "bin")
        os.makedirs(self.dir)
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "claude"), "w") as fh:
            fh.write(FAKE_CLAUDE)
        os.chmod(os.path.join(self.bin, "claude"), 0o755)
        self.log = os.path.join(self.root, "claude.log")
        self.env = dict(os.environ)
        for k in ("CLAUDE_CODE_SESSION_ID", "EFFICIENCY_LANES_DIR", "EFFICIENCY_SHIP_DIR",
                  "EFFICIENCY_QUEUE_DIR", "EFFICIENCY_QUEUE_HOLDER"):
            self.env.pop(k, None)
        self.env.update({
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", ""), "FAKE_LOG": self.log,
            "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "d@x", "GIT_COMMITTER_NAME": "Dev",
            "GIT_COMMITTER_EMAIL": "d@x",
        })
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.remote], check=True)
        self.git("init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.dir, ".efficiency"))
        self.policy(policy_extra)
        with open(os.path.join(self.dir, ".gitignore"), "w") as fh:
            fh.write(".claude/worktrees/\n")
        self.write("app.txt", "one\ntwo\nthree\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("remote", "add", "origin", self.remote)
        self.git("push", "-q", "origin", "main")

    def policy(self, extra=""):
        with open(os.path.join(self.dir, ".efficiency", "policy.md"), "w") as fh:
            fh.write(POLICY.replace("test ! -f red.txt", self.gate) % extra)

    def git(self, *args, cwd=None):
        p = subprocess.run(["git"] + list(args), cwd=cwd or self.dir, env=self.env,
                           capture_output=True, text=True)
        return p.stdout.strip()

    def write(self, rel, text, cwd=None):
        path = os.path.join(cwd or self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def lane(self, name, files, lane_record=None):
        """A branch with one commit, in its own worktree, like a lane leaves it."""
        wt = os.path.join(self.dir, ".claude", "worktrees", name)
        self.git("worktree", "add", "-q", wt, "-b", "worktree-" + name)
        for rel, text in files.items():
            self.write(rel, text, cwd=wt)
        self.git("add", "-A", cwd=wt)
        self.git("commit", "-q", "-m", "work of " + name, cwd=wt)
        if lane_record is not None:
            d = os.path.join(self.dir, ".git", "efficiency", "lanes")
            os.makedirs(d, exist_ok=True)
            rec = {"name": name, "id": "id" + name, "session": "sess-" + name, "branch": "worktree-" + name,
                   "worktree": wt, "base": "main", "model": "haiku", "status": "open",
                   "permission_mode": "auto"}
            rec.update(lane_record)
            with open(os.path.join(d, name + ".json"), "w") as fh:
                json.dump(rec, fh)
        return wt

    def q(self, *args, cwd=None):
        p = subprocess.run([sys.executable, INTEGRATE] + list(args), cwd=cwd or self.dir, env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        return p.returncode, p.stdout + p.stderr

    def entry(self, branch):
        path = os.path.join(self.dir, ".git", "efficiency", "queue",
                            "entry-" + branch.replace("/", "__") + ".json")
        try:
            with open(path) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def set_entry(self, branch, **changes):
        path = os.path.join(self.dir, ".git", "efficiency", "queue",
                            "entry-" + branch.replace("/", "__") + ".json")
        e = self.entry(branch)
        e.update(changes)
        with open(path, "w") as fh:
            json.dump(e, fh)

    def remote_has(self, text):
        return text in subprocess.run(["git", "--git-dir", self.remote, "log", "--format=%s", "main"],
                                      capture_output=True, text=True).stdout

    def claude_calls(self):
        try:
            return open(self.log).read()
        except OSError:
            return ""

    def frozen(self):
        return os.path.exists(os.path.join(self.dir, ".git", "efficiency", "queue", "frozen.json"))

    def review(self, wt, text="Nothing else to say.\n\n**PASS**", agent="efficiency:reviewer", transcript=""):
        """What the platform tells a SubagentStop hook when the reviewer finishes (§ 36); a
        background reviewer's report is in its transcript's last SubagentHandback (§ 40)."""
        payload = {"hook_event_name": "SubagentStop", "agent_type": agent, "cwd": wt,
                   "session_id": "s", "last_assistant_message": text, "agent_transcript_path": transcript}
        return subprocess.run([sys.executable, INTEGRATE, "--hook", "subagent-stop"], cwd=wt,
                              env=self.env, input=json.dumps(payload), capture_output=True, text=True).returncode

    def freeze_record(self):
        try:
            with open(os.path.join(self.dir, ".git", "efficiency", "queue", "frozen.json")) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def done(self):
        shutil.rmtree(self.root, ignore_errors=True)


def case_two_lanes_integrate_in_order():
    r = Repo()
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.lane("b", {"b.txt": "b\n"})
        r.q("submit", "worktree-a", "--no-run")
        time.sleep(0.01)
        r.q("submit", "worktree-b", "--no-run")
        code, out = r.q("run")
        check("two submitted lanes are both integrated by one run", code == 0 and
              r.entry("worktree-a").get("status") == "done" and
              r.entry("worktree-b").get("status") == "done", out)
        check("…the second was rebased onto the first, and the base fast-forwarded",
              os.path.exists(os.path.join(r.dir, "a.txt")) and os.path.exists(os.path.join(r.dir, "b.txt"))
              and r.git("rev-list", "--count", "main") == "3", r.git("log", "--oneline", "main"))
        check("…and the remote has both", r.remote_has("work of a") and r.remote_has("work of b"))
        check("…the push is in the shipping diary, labelled integrate",
              any(json.load(open(os.path.join(r.dir, ".git", "efficiency", "jobs", f))).get("label")
                  == "integrate" for f in os.listdir(os.path.join(r.dir, ".git", "efficiency", "jobs"))
                  if f.endswith(".json")))
    finally:
        r.done()


def case_lock():
    r = Repo()
    try:
        sys.path.insert(0, HERE)
        import integrate
        d = os.path.join(r.root, "qd")
        os.makedirs(d)
        ok1, _ = integrate.acquire(d)
        ok2, holder = integrate.acquire(d)
        check("a second runner cannot take a lock a live runner holds",
              ok1 and not ok2 and holder.get("pid") == os.getpid())
        integrate.release(d)
        dead = subprocess.Popen(["true"])
        dead.wait()
        with open(os.path.join(d, "lock"), "w") as fh:
            json.dump({"pid": dead.pid, "host": __import__("socket").gethostname(),
                       "entry": "worktree-x"}, fh)
        ok3, stale = integrate.acquire(d)
        check("a lock whose runner is dead is taken over, and the stale holder is reported",
              ok3 and stale and stale.get("entry") == "worktree-x", str(stale))
        integrate.release(d)
        open(os.path.join(d, "lock"), "w").close()   # created, not yet written
        ok4, _ = integrate.acquire(d)
        check("a lock just created and not yet written is not taken over as stale", not ok4)
        os.utime(os.path.join(d, "lock"), (time.time() - 60, time.time() - 60))
        ok5, _ = integrate.acquire(d)
        check("…but an old empty one is", ok5)
        integrate.release(d)
        # Two real runners racing: exactly one integrates the entry.
        r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        procs = [subprocess.Popen([sys.executable, INTEGRATE, "run"], cwd=r.dir, env=r.env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                 for _ in range(2)]
        for p in procs:
            p.wait(timeout=120)
        check("two runners started together integrate the entry once",
              r.entry("worktree-a").get("status") == "done" and r.git("rev-list", "--count", "main") == "2")
    finally:
        r.done()


def case_conflict_starts_a_fix_and_moves_on():
    r = Repo()
    try:
        r.lane("c", {"app.txt": "one\nLANE\nthree\n"}, lane_record={})
        r.write("app.txt", "one\nMAIN\nthree\n")
        r.git("commit", "-q", "-am", "main moved")
        r.lane("d", {"d.txt": "d\n"})
        r.q("submit", "worktree-c", "--no-run")
        time.sleep(0.01)
        r.q("submit", "worktree-d", "--no-run")
        code, out = r.q("run")
        e = r.entry("worktree-c")
        wt = os.path.join(r.dir, ".claude", "worktrees", "c")
        check("a rebase conflict does not stop the queue: the next lane integrates",
              r.entry("worktree-d").get("status") == "done", out)
        check("…the conflicting lane is being fixed, attempt 1, conflict named",
              e.get("status") == "fixing" and e.get("fix_attempts") == 1 and "app.txt" in e.get("detail", ""),
              entry_detail(e))
        check("…its rebase was aborted, leaving its worktree usable",
              not os.path.exists(os.path.join(r.git("rev-parse", "--git-path", "rebase-merge", cwd=wt)))
              and r.git("status", "--porcelain", cwd=wt) == "")
        calls = r.claude_calls()
        check("…by a forked resume of the lane's own session, in the background",
              "--bg --resume sess-c --fork-session" in calls and "integrate" in calls, calls[-400:])
        # The fix session's commits are the lane's (found live: signed with its id only).
        with open(os.path.join(r.root, "msg"), "w") as fh:
            fh.write("fix\n")
        subprocess.run([sys.executable, LANES, "--git-hook", os.path.join(r.root, "msg")], cwd=wt,
                       env=dict(r.env, CLAUDE_CODE_SESSION_ID="fe12ab34-0000-4000-8000-000000000000"))
        msg = open(os.path.join(r.root, "msg")).read()
        check("…whose commits are signed as the lane's, with its origin",
              "Claude-Lane: c" in msg and "Claude-Session: fe12ab34-" in msg, msg)
        # Resubmitting does not reset the count (rule 3); past the retries a person is needed.
        r.q("submit", "worktree-c", "--no-run")
        check("a resubmission keeps the fix count", r.entry("worktree-c").get("fix_attempts") == 1)
        r.q("run")
        n_calls = r.claude_calls().count("--fork-session")
        r.q("submit", "worktree-c", "--no-run")
        r.q("run")
        e = r.entry("worktree-c")
        check("past fix_retries the lane stops, and no further fix is started",
              e.get("status") == "waiting" and r.claude_calls().count("--fork-session") == n_calls
              and "stopped after" in e.get("detail", ""), json.dumps(e)[:300])
        check("…and main never received the conflicting work", "LANE" not in open(os.path.join(r.dir, "app.txt")).read())
        subprocess.run([sys.executable, LANES, "close", "c", "--abandon"], cwd=r.dir, env=r.env,
                       capture_output=True, text=True)
        check("closing the lane also stops the sessions started to fix it (found live: one outlived it)",
              "claude stop fe12ab34" in r.claude_calls() and "claude rm fe12ab34" in r.claude_calls(),
              r.claude_calls()[-300:])
    finally:
        r.done()


def case_red_gate():
    r = Repo()
    try:
        r.lane("red", {"red.txt": "x\n"}, lane_record={})
        r.q("submit", "worktree-red", "--no-run")
        r.q("run")
        e = r.entry("worktree-red")
        check("a red gate on the rebased tree keeps the lane out of main",
              e.get("steps", {}).get("gate", {}).get("status") == "failed"
              and not os.path.exists(os.path.join(r.dir, "red.txt")) and e.get("status") == "fixing",
              json.dumps(e)[:300])
    finally:
        r.done()


def case_freeze_and_thaw():
    r = Repo()
    try:
        hook = os.path.join(r.remote, "hooks", "pre-receive")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\necho rejected by remote; exit 1\n")
        os.chmod(hook, 0o755)
        r.lane("p", {"p.txt": "p\n"})
        r.lane("q", {"q.txt": "q\n"})
        r.q("submit", "worktree-p", "--no-run")
        time.sleep(0.01)
        r.q("submit", "worktree-q", "--no-run")
        r.q("run")
        check("a push failing after the merge freezes the queue",
              r.frozen() and r.entry("worktree-p").get("status") == "frozen")
        check("…and nothing else integrates while it is frozen",
              r.entry("worktree-q").get("status") == "queued" and not os.path.exists(os.path.join(r.dir, "q.txt")))
        r.lane("y", {"y.txt": "y\n"})
        t0 = time.time()
        code, out = r.q("submit", "worktree-y", "--wait")
        check("--wait behind a frozen queue returns at once, naming the freeze",
              code != 0 and "frozen after worktree-p" in out and time.time() - t0 < 30, out)
        r.q("drop", "worktree-y")
        code, out = r.q("approve", "worktree-q")
        check("approve refuses an entry that is not stopped", code != 0 and "not stopped" in out, out)
        # Still rejected: a retry fails again and freezes again, and the
        # retries are counted, so the agent cannot loop on a push forever.
        code, out = r.q("thaw", "--retry", "--wait")
        check("thaw --retry runs without a terminal, retries the push, and freezes again when it "
              "fails again", code != 0 and r.frozen() and r.entry("worktree-p").get("thaw_retries") == 1,
              out)
        r.q("thaw", "--retry", "--wait")
        code, out = r.q("thaw", "--retry")
        check("past fix_retries, thaw --retry refuses and the queue stays frozen",
              code != 0 and r.frozen() and "without --retry" in out, out)
        os.remove(hook)
        r.set_entry("worktree-p", thaw_retries=0)
        code, out = r.q("thaw", "--retry", "--wait")
        check("the cause fixed, thaw --retry pushes what was merged and finishes the entry",
              code == 0 and not r.frozen() and r.entry("worktree-p").get("status") == "done"
              and r.remote_has("work of p"), out)   # not main == remote: the queue moves on to q at once
        for _ in range(100):
            if r.entry("worktree-q").get("status") == "done":
                break
            time.sleep(0.1)
        check("…and the queue resumes, integrating what waited",
              r.entry("worktree-q").get("status") == "done", json.dumps(r.entry("worktree-q"))[:300])
        # The runner that integrated q may still hold the lock: z submitted under it
        # would be taken and integrated before the drop (seen under a loaded gate).
        lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
        for _ in range(100):
            if not os.path.exists(lock):
                break
            time.sleep(0.1)
        r.lane("z", {"z.txt": "z\n"})
        r.q("submit", "worktree-z", "--no-run")
        code, out = r.q("drop", "worktree-z")
        check("drop runs without a terminal and takes the entry out", code == 0 and not r.entry("worktree-z"),
              out)
    finally:
        r.done()


def with_notifier(r):
    """Route this repo's notifications to a log instead of the screen."""
    path = os.path.join(r.root, "notified.log")
    fake = os.path.join(r.root, "notifier.sh")
    with open(fake, "w") as fh:
        fh.write('#!/bin/sh\necho "$1 | $2" >> "%s"\n' % path)
    os.chmod(fake, 0o755)
    r.env.pop("EFFICIENCY_NO_NOTIFY", None)
    r.env["EFFICIENCY_NOTIFIER"] = fake
    return path


def read_log(path):
    for _ in range(50):          # the notifier is detached
        if os.path.exists(path) and open(path).read().strip():
            break
        time.sleep(0.1)
    return open(path).read() if os.path.exists(path) else ""


def case_notifications_on_landing_and_on_freeze():
    r = Repo(policy_extra='after:\n  - when: integrate\n    run: "exit 3"\n    label: deploy\n')
    try:
        log = with_notifier(r)
        r.lane("s", {"s.txt": "s\n"})
        r.q("submit", "worktree-s", "--no-run")
        r.q("run")
        got = read_log(log)
        check("a frozen integration raises a system notification naming the step",
              "integration frozen at push" in got and "worktree-s needs you" in got, got)
    finally:
        r.done()
    r = Repo()
    try:
        log = with_notifier(r)
        r.lane("t", {"t.txt": "t\n"})
        r.q("submit", "worktree-t", "--no-run")
        r.q("run")
        got = read_log(log)
        check("a landed integration raises a system notification",
              "worktree-t landed" in got and "merged into main" in got, got)
    finally:
        r.done()


def case_after_step_failure_freezes():
    r = Repo(policy_extra='after:\n  - when: integrate\n    run: "exit 3"\n    label: deploy\n')
    try:
        r.lane("s", {"s.txt": "s\n"})
        r.q("submit", "worktree-s", "--no-run")
        r.q("run")
        e = r.entry("worktree-s")
        check("an `after: when: integrate` step that fails freezes the queue",
              r.frozen() and e.get("status") == "frozen" and "deploy" in e.get("detail", ""),
              json.dumps(e)[:300])
    finally:
        r.done()


def case_one_deploy_for_the_whole_queue():
    side = tempfile.mkdtemp(prefix="deploy-selftest-")
    live = os.path.join(side, "live")
    r = Repo(policy_extra='after:\n  - when: integrate\n    label: deploy\n    batch: on\n'
                          '    run: "echo $EFFICIENCY_FROM..$EFFICIENCY_TO >> %s"\n' % live)
    took = lambda: open(live).read().split() if os.path.exists(live) else []
    try:
        first = r.git("rev-parse", "main")
        for n in "abc":
            r.lane(n, {n + ".txt": n})
            r.q("submit", "worktree-" + n, "--no-run")
        _, out = r.q("run")
        check("three queued branches land with one deploy, of everything since the first",
              took() == ["%s..%s" % (first, r.git("rev-parse", "main"))] and r.remote_has("work of c"),
              "%s %s" % (took(), out))
        os.remove(live)
        before = r.git("rev-parse", "main")
        r.lane("d", {"d.txt": "d"})
        r.lane("e", {"red.txt": "e"})   # the gate refuses it
        for n in "de":
            r.q("submit", "worktree-" + n, "--no-run")
        _, out = r.q("run")
        check("…and when the last of them does not land, what landed before it is deployed all the same",
              took() == ["%s..%s" % (before, r.git("rev-parse", "main"))] and not r.remote_has("work of e")
              and r.entry("worktree-d").get("status") == "done", "%s %s" % (took(), out))
        check("…and nothing stays put off", not os.path.exists(
            os.path.join(r.dir, ".git", "efficiency", "queue", "held-steps.json")))
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_steps_put_off_are_never_lost():
    side = tempfile.mkdtemp(prefix="deploy-selftest-")
    live, mark = os.path.join(side, "live"), os.path.join(side, "in")
    took = lambda: open(live).read().split() if os.path.exists(live) else []
    held = lambda r: os.path.join(r.dir, ".git", "efficiency", "queue", "held-steps.json")
    deploy = '  - when: integrate\n    label: deploy\n    batch: on\n    run: "%s"\n'

    def queue(r, **files):
        for n, f in files.items():
            r.lane(n, {f: n})
            r.q("submit", "worktree-" + n, "--no-run")

    def in_background(r):
        p = subprocess.Popen([sys.executable, INTEGRATE, "run"], cwd=r.dir, env=r.env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 60
        while not os.path.exists(mark) and time.time() < end:
            time.sleep(0.05)
        return p
    r = Repo(policy_extra='after:\n  - when: integrate\n    label: migrate\n    safe_if: "test ! -e drops"\n'
                          '    run: "true"\n' + deploy % ("echo $EFFICIENCY_FROM >> " + live))
    try:
        first = r.git("rev-parse", "main")
        queue(r, a="a.txt", b="drops")
        r.q("run")
        sys.path.insert(0, HERE)
        import ship as sh
        left = {x["label"]: x for x in sh.open_todos(sh.jobs(r.dir))}
        check("a step put off does not run when the one before it is then refused",
              took() == [] and set(left) == {"migrate", "deploy"} and left["deploy"].get("waits") == "migrate"
              and not os.path.exists(held(r)), "%s %s" % (took(), list(left)))
        wt = os.path.join(r.dir, ".claude", "worktrees", "c")
        r.git("worktree", "add", "-q", wt, "-b", "worktree-c")
        r.git("rm", "-q", "drops", cwd=wt)
        r.git("commit", "-qm", "undo", cwd=wt)
        r.q("submit", "worktree-c", "--no-run")
        r.q("run")
        check("…and when it does run, it is given what it never delivered", took() == [first], took())
        check("…and nothing is left open", sh.open_todos(sh.jobs(r.dir)) == [])
    finally:
        r.done()
        if os.path.exists(live):
            os.remove(live)
    r = Repo(policy_extra="after:\n" + deploy % ("touch %s; sleep 2; echo x >> %s" % (mark, live)))
    try:
        queue(r, a="a.txt", b="red.txt")
        p = in_background(r)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        # ship.py and its command are in the same group: nothing of that delivery is left running.
        check("a runner killed while delivering leaves the step owed", os.path.exists(held(r)) and took() == [])
        os.remove(mark)
        r.lane("a2", {"a2.txt": "a"})
        p = in_background(r)
        r.q("submit", "worktree-a2", "--no-run")
        p.wait(timeout=120)
        check("…the next one delivers it, then takes the branch submitted meanwhile",
              took() == ["x", "x"] and r.entry("worktree-a2").get("status") == "done",
              "%s %s" % (took(), r.entry("worktree-a2")))
        check("…and the branch that failed is still reported as failed",
              r.entry("worktree-b").get("status") == "waiting", r.entry("worktree-b"))
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)
    side = tempfile.mkdtemp(prefix="deploy-selftest-")
    live = os.path.join(side, "live")
    r = Repo(policy_extra="after:\n" + deploy % ("echo x >> " + live))
    try:
        call = lambda code: subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); " % HERE + code],
                                           cwd=r.dir, env=dict(r.env, EFFICIENCY_QUEUE_ENTRY="x"),
                                           capture_output=True, text=True).stdout.strip()
        queue(r, a="a.txt")
        waiting = "import ship; print(ship.others_waiting('.'))"
        before = call(waiting)
        sh.write(os.path.join(r.dir, ".git", "efficiency", "queue", "paused.json"), {"at": time.time()})
        check("a queue the developer stopped is not waited for", (before, call(waiting)) == ("1", "0"), before)
        os.remove(os.path.join(r.dir, ".git", "efficiency", "queue", "paused.json"))
        r.q("drop", "worktree-a")
        sh.write(held(r), {"from": "deploy", "at": time.time()})
        r.policy("after:\n" + deploy % ("echo x >> " + live) + '  - when: push\n    run: "true"\n')
        r.git("commit", "-qam", "policy")
        other = dict(r.env)
        subprocess.run([sys.executable, os.path.join(HERE, "ship.py"), "--label", "push", "--", "true"],
                       cwd=r.dir, env=other, capture_output=True)
        check("another session's push, with steps of its own, leaves what the queue owes", os.path.exists(held(r)))
        call("import integrate; integrate.kick('.')")
        end = time.time() + 30
        while os.path.exists(held(r)) and time.time() < end:
            time.sleep(0.1)
        check("a step still owed starts a runner at the next prompt, with no branch queued", took() == ["x"], took())
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)
    r = Repo(policy_extra="after:\n" + deploy % "test -e fixed")
    try:
        queue(r, a="a.txt", b="red.txt")
        r.q("run")
        frozen_ = r.frozen()
        r.write(".git/info/exclude", "fixed\n")
        r.write("fixed", "")
        code, out = r.q("thaw", "--retry", "--wait")
        check("a put-off step that fails freezes the queue, and `thaw --retry` runs it again",
              frozen_ and code == 0 and not r.frozen(), out)
    finally:
        r.done()


def case_the_question_survives_the_wait():
    r = Repo(policy_extra='after:\n  - when: integrate\n    label: deploy\n    run: "true"\n'
                          '    safe_if: "echo it drops the orders table; false"\n'
                          '  - when: integrate\n    label: second\n    run: "true"\n'
                          '  - when: integrate\n    label: third\n    run: "true"\n')
    try:
        r.lane("s", {"s.txt": "s"})
        _, out = r.q("submit", "worktree-s", "--wait")
        check("whoever waits for a refused step gets the reason and the command for a yes and for a no",
              "drops the orders table" in out and "--step" in out and "--dismiss" in out, out)
        import ship as sh
        ids = [next(x["id"] for x in sh.jobs(r.dir) if x.get("label") == n) for n in ("deploy", "second", "third")]
        at = [out.index("--step " + i) for i in ids]
        check("…and what follows it in the order declared", at == sorted(at), out)
        said = subprocess.run([sys.executable, os.path.join(HERE, "prompt-reminder.py")], cwd=r.dir,
                              env=dict(r.env, CLAUDE_PROJECT_DIR=r.dir), capture_output=True, text=True,
                              input=json.dumps({"prompt": "hello", "cwd": r.dir, "session_id": "x"})).stdout
        check("…and the developer's own session still hears it, when a lane was the one waiting",
              "drops the orders table" in said, said)
    finally:
        r.done()


def case_a_rolled_back_deploy_freezes():
    r = Repo(policy_extra='after:\n  - when: integrate\n    label: deploy\n    run: "true"\n'
                          '    verify: "test ! -e live-is-bad"\n    rollback: "true"\n')
    try:
        wt = r.lane("s", {"live-is-bad": "s\n"})
        code, out = r.q("submit", "worktree-s", "--wait")
        check("a deploy its `verify` refuses freezes the queue, so no later one lands on top, and says what is live",
              r.frozen() and "BROKEN" in r.entry("worktree-s").get("detail", "") and wt, out)
    finally:
        r.done()


def case_dirty_main_checkout_pauses():
    r = Repo()
    try:
        r.lane("w", {"w.txt": "w\n"})
        r.write("scratch.txt", "someone's work\n")
        r.q("submit", "worktree-w", "--no-run")
        r.q("run")
        e = r.entry("worktree-w")
        check("a dirty main checkout pauses the queue; nothing is merged onto it",
              e.get("status") == "queued" and "dirty" in e.get("detail", "")
              and not os.path.exists(os.path.join(r.dir, "w.txt")), json.dumps(e)[:300])
        os.remove(os.path.join(r.dir, "scratch.txt"))
        r.q("run")
        check("…and resumes once it is clean", r.entry("worktree-w").get("status") == "done")
        r.lane("v", {"v.txt": "v\n"})
        r.write(".claude/plans/p.md", "a plan\n")
        common = r.git("rev-parse", "--path-format=absolute", "--git-common-dir")
        os.makedirs(os.path.join(common, "efficiency", "plans"))
        with open(os.path.join(common, "efficiency", "plans", "S.json"), "w") as fh:
            json.dump({"session": "S", "files": [".claude/plans/p.md"]}, fh)
        r.q("submit", "worktree-v", "--no-run")
        r.q("run")
        check("a session's recorded plan file in the main checkout does not pause the queue",
              r.entry("worktree-v").get("status") == "done"
              and os.path.exists(os.path.join(r.dir, ".claude", "plans", "p.md")),
              json.dumps(r.entry("worktree-v"))[:300])
    finally:
        r.done()


def case_critical_integrates_without_a_person():
    r = Repo(policy_extra='tiers:\n  critical:\n    - "c.txt"\n')
    try:
        wt = r.lane("k", {"k.txt": "k\n"}, lane_record={"tier": "critical"})
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("a critical lane is refused until its own review, which the refusal says how to run",
              code != 0 and "efficiency:reviewer" in out and not r.entry("worktree-k"), out)
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--reviewed", "--wait")
        check("--reviewed is the submitting agent's word, and the queue does not take it",
              code != 0 and "no efficiency:reviewer PASS is recorded" in out
              and "does not stand in" in out and not r.entry("worktree-k"), out)
        r.review(wt, text="One finding, src/x:3.\n\n**CHANGES REQUESTED**")
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("a reviewer verdict of CHANGES REQUESTED is not a PASS", code != 0 and not r.entry("worktree-k"), out)
        r.review(wt, agent="reviewer")
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("a project's own agent called plain `reviewer` is not efficiency:reviewer", code != 0
              and not r.entry("worktree-k"), out)
        r.review(wt, agent="general-purpose")
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("a PASS from any other subagent is not the reviewer's", code != 0 and not r.entry("worktree-k"), out)
        r.review(wt, text="It would PASS if the test existed.\n\nCHANGES REQUESTED")
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("only the last line of the report is the verdict", code != 0 and not r.entry("worktree-k"), out)
        r.write("dirty.txt", "x\n", cwd=wt)
        r.review(wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "after the review", cwd=wt)
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("a PASS given with uncommitted changes, and a PASS for an older tip, are refused",
              code != 0 and not r.entry("worktree-k"), out)
        r.review(wt)
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--wait")
        check("…and with a recorded PASS for its current tip it is integrated without anyone approving it",
              code == 0 and r.entry("worktree-k").get("status") == "done"
              and os.path.exists(os.path.join(r.dir, "k.txt")) and "integrated into main" in out, out)
        wc = r.lane("c", {"c.txt": "c\n"})
        r.review(wc, text="")
        code, out = r.q("submit", "worktree-c", "--wait")
        check("a reviewer whose final text is not its report has recorded nothing yet",
              code != 0 and not r.entry("worktree-c"), out)
        hb = os.path.join(r.dir, ".git", "agent-hb.jsonl")   # outside the work tree: not dirt
        with open(hb, "w") as fh:
            for text in ("**CHANGES REQUESTED**", "Looked again, all fine.\n\n**PASS**"):
                fh.write(json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "SubagentHandback", "input": {"message": text}}]}}) + "\n")
                fh.write(json.dumps({"type": "user", "message": {"content": [
                    {"type": "tool_result", "content": "Report delivered to your caller."}]}}) + "\n")
        r.review(wc, text="", transcript=hb)
        code, out = r.q("submit", "worktree-c", "--wait")
        check("a background reviewer's PASS, handed back in a tool call, is recorded from its transcript; "
              "so is a reviewed branch touching a path the policy declares critical, with no flag at all",
              code == 0 and r.entry("worktree-c").get("status") == "done", out)
        # T1: a malformed row does not drop a later PASS; an empty last handback is not rescued by an earlier one.
        we = r.lane("e", {"e.txt": "e\n"}, lane_record={"tier": "critical"})
        ok = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": "**PASS**"}}]}}
        hb2 = os.path.join(r.dir, ".git", "agent-hb2.jsonl")
        with open(hb2, "w") as fh:
            fh.write('{"SubagentHandback": [1, 2\n')
            fh.write(json.dumps({"message": "SubagentHandback"}) + "\n")
            fh.write(json.dumps({"message": {"content": [{"type": "tool_use", "name": "SubagentHandback",
                                                          "input": "oops"}]}}) + "\n")
            fh.write(json.dumps(["SubagentHandback"]) + "\n")
            fh.write(json.dumps(ok) + "\n")
        rl = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", "hook.log")
        before = len(open(rl).read().splitlines()) if os.path.exists(rl) else 0
        r.review(we, text="", transcript=hb2)
        code, out = r.q("submit", "worktree-e", "--wait")
        check("a malformed transcript row does not drop a later PASS",
              code == 0 and r.entry("worktree-e").get("status") == "done", out)
        check("…and the hook.log line is written for it",
              len(open(rl).read().splitlines()) == before + 1 and "handback" in open(rl).read().splitlines()[-1])
        wf = r.lane("f", {"f.txt": "f\n"}, lane_record={"tier": "critical"})
        hb3 = os.path.join(r.dir, ".git", "agent-hb3.jsonl")
        with open(hb3, "w") as fh:
            for text in ("**PASS**", ""):
                fh.write(json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "SubagentHandback", "input": {"message": text}}]}}) + "\n")
            fh.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "SubagentHandback", "input": {}}]}}) + "\n")
        r.review(wf, text="", transcript=hb3)
        code, out = r.q("submit", "worktree-f", "--wait")
        check("an empty last handback does not let an earlier PASS stand",
              code != 0 and not r.entry("worktree-f"), out)
        check("…and the refusal says the hook ran and read no verdict, not that the hook is old",
              "no verdict could be read" in out and "old hook" not in out, out)
        os.remove(os.path.join(r.dir, ".git", "efficiency", "lanes", "f.json"))
        r.git("worktree", "remove", "--force", wf)
        r.git("branch", "-D", "worktree-f")
        check("a hook handed garbage records nothing and does not fail",
              subprocess.run([sys.executable, INTEGRATE, "--hook", "subagent-stop"], cwd=r.dir, env=r.env,
                             input="not json", capture_output=True, text=True).returncode == 0)
        # An entry left waiting by an older version is put back without a terminal.
        r.lane("o", {"o.txt": "o\n"})
        r.q("submit", "worktree-o", "--no-run")
        r.set_entry("worktree-o", status="waiting", detail="critical tier: a person approves")
        code, out = r.q("approve", "worktree-o")
        for _ in range(100):
            if r.entry("worktree-o").get("status") == "done":
                break
            time.sleep(0.1)
        check("approve, without a terminal, puts a waiting entry back and it integrates",
              code == 0 and r.entry("worktree-o").get("status") == "done", out)
    finally:
        r.done()


def case_wait_reports_a_stop():
    r = Repo()
    try:
        r.lane("r2", {"red.txt": "x\n"})
        code, out = r.q("submit", "worktree-r2", "--wait")
        check("--wait exits non-zero and says why when the entry stops before the merge",
              code != 0 and "waiting" in out and "gate" in out, out)
    finally:
        r.done()


def case_resume_after_merge():
    r = Repo()
    try:
        r.lane("m", {"m.txt": "m\n"})
        r.q("submit", "worktree-m", "--no-run")
        r.git("merge", "--ff-only", "-q", "worktree-m")
        r.set_entry("worktree-m", status="running", steps={"merge": {"status": "ok"}})
        code, out = r.q("run")
        check("a runner that died after the merge is resumed at the push, not redone",
              r.entry("worktree-m").get("status") == "done" and r.remote_has("work of m")
              and r.git("rev-list", "--count", "main") == "2", out)
    finally:
        r.done()


def case_uncommitted_lane_is_refused():
    r = Repo()
    try:
        wt = r.lane("u", {"u.txt": "u\n"})
        r.write("half.txt", "x\n", cwd=wt)
        code, out = r.q("submit", "worktree-u", "--no-run")
        check("submit refuses a lane with uncommitted work", code != 0 and "half.txt" in out, out)
    finally:
        r.done()


def case_lane_integrates_itself():
    r = Repo()
    try:
        wt = r.lane("self", {"self.txt": "s\n"}, lane_record={})
        env = dict(r.env, CLAUDE_CODE_SESSION_ID="sess-self")
        p = subprocess.run([sys.executable, LANES, "integrate"], cwd=wt, env=env,
                           capture_output=True, text=True, timeout=60)
        for _ in range(200):
            if r.entry("worktree-self").get("status") == "done":
                break
            time.sleep(0.1)
        check("`lanes.py integrate` with no name, inside a lane, submits it and the runner integrates it",
              r.entry("worktree-self").get("status") == "done" and r.remote_has("work of self"),
              p.stdout + p.stderr + json.dumps(r.entry("worktree-self"))[:300])
        check("…the entry keeps the tip it merged, so close can verify a deleted branch",
              bool(r.entry("worktree-self").get("tip")), json.dumps(r.entry("worktree-self"))[:300])
        check("…and the lane is closed afterwards",
              not os.path.isdir(wt) and "claude rm idself" in r.claude_calls(), r.claude_calls()[-300:])
    finally:
        r.done()


def case_verdict_label():
    sys.path.insert(0, HERE)
    import integrate
    got = {t: integrate.verdict_of(t) for t in (
        "x\n\n**Verdict: PASS**", "x\n\nVerdict: PASS", "x\n\n**Verdict:** PASS",
        "x\n\n**verdict: changes requested**", "Verdict: PASS\n\nCHANGES REQUESTED", "Verdict: PASS\n\nthanks")}
    vals = list(got.values())
    check("a `Verdict:` label, with markdown around it, still records the verdict, last line first",
          vals == ["PASS", "PASS", "PASS", "CHANGES REQUESTED", "CHANGES REQUESTED", "PASS"], repr(vals))
    # G-VERDICT-FIRST-LINE: the shape that went unrecorded three times in a row.
    first = [integrate.verdict_of(t) for t in (
        "**Verdict: PASS.** The diff meets all six criteria.\n\n## Criteria\n- met",
        "Pass 1 of the review: diff read.\n\nnotes",
        "PASS on the parser.\n\nnotes",
        "**Verdict: PASS.**\n\nnotes\n\nVerdict: CHANGES REQUESTED",
        "would PASS if the test ran\n\nVerdict: PASS\n\nnotes",
        "**Verdict: NEEDS A HUMAN** — no card.\n\nwhat I need",
        "Verdict: PASS\n\nVerdict: CHANGES REQUESTED after all\n\nnotes",
        "x\n\nVerdict: PASSABLE")]
    check("a labelled verdict on the first line counts when the last line has none; "
          "an unlabelled opener, a mid-report verdict, a disagreeing label and PASSABLE do not; "
          "the last line wins",
          first == ["PASS", None, None, "CHANGES REQUESTED", None, "NEEDS A HUMAN", None, None], repr(first))


def case_resumed_runner_finds_the_lane_closed():
    r = Repo()
    try:
        wt = r.lane("rc", {"rc.txt": "r\n"}, lane_record={})
        r.q("submit", "worktree-rc", "--lane", "rc", "--no-run")
        r.git("merge", "--ff-only", "-q", "worktree-rc")
        r.set_entry("worktree-rc", status="running", steps={"merge": {"status": "ok"}})
        # the first runner's close finished; the second one resumes after it
        r.git("worktree", "remove", "-f", "-f", wt)
        r.git("branch", "-d", "worktree-rc")
        path = os.path.join(r.dir, ".git", "efficiency", "lanes", "rc.json")
        rec = json.load(open(path))
        rec["status"] = "closed"
        json.dump(rec, open(path, "w"))
        code, out = r.q("run")
        e = r.entry("worktree-rc")
        check("a resumed runner finds its lane already closed: close is ok, not failed",
              e.get("status") == "done" and (e.get("steps", {}).get("close") or {}).get("status") == "ok",
              entry_detail(e) + out)
    finally:
        r.done()


def case_close_does_not_kill_its_own_runner():
    """A lane that integrates itself with --wait sits in a Bash call; `claude stop` on it kills
    that call's descendants (§ 26, stopkill). The runner must not be one of them."""
    r = Repo()
    try:
        sessions = os.path.join(r.root, "sessions")
        os.makedirs(sessions)
        snap = os.path.join(r.root, "entry-at-stop.json")
        r.env.update({"FAKE_SESSIONS": sessions, "FAKE_SNAPSHOT": snap,
                      "FAKE_SNAPSHOT_FROM": os.path.join(r.dir, ".git", "efficiency", "queue")})
        wt = r.lane("kill", {"kill.txt": "k\n"}, lane_record={})
        p = subprocess.Popen([sys.executable, LANES, "integrate", "--wait"], cwd=wt,
                             env=dict(r.env, CLAUDE_CODE_SESSION_ID="sess-kill"),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(os.path.join(sessions, "idkill.pid"), "w") as fh:
            fh.write(str(p.pid))
        for _ in range(600):
            if r.entry("worktree-kill").get("status") == "done" and not os.path.exists(
                    os.path.join(r.dir, ".git", "efficiency", "queue", "lock")):
                break
            time.sleep(0.1)
        e = r.entry("worktree-kill")
        detail = entry_detail(e) + " | " + r.claude_calls()[-300:]
        check("a lane that integrates itself with --wait: the runner survives the close's claude stop and finishes",
              e.get("status") == "done" and (e.get("steps", {}).get("close") or {}).get("status") == "ok", detail)
        check("…the queue lock is released, the worktree is gone, the remote has the work",
              not os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "lock"))
              and not os.path.isdir(wt) and r.remote_has("work of kill"), detail)
        check("…claude stop was called on the lane", "claude stop idkill" in r.claude_calls(), detail)
        try:
            at_stop = json.load(open(snap))
        except (OSError, ValueError):
            at_stop = {}
        check("…and while it closed, the entry said so: step close, not fetch",
              at_stop.get("step") == "close" and (at_stop.get("steps", {}).get("close") or {}).get("status") == "running",
              json.dumps(at_stop)[:300])
        p.kill()
    finally:
        r.done()


def case_surfaces():
    r = Repo()
    try:
        for name in ("statusline.py", "integrate.py", "lanes.py", "ship.py"):
            shutil.copy(os.path.join(HERE, name), os.path.join(r.dir, ".efficiency", name))
        hook = os.path.join(r.remote, "hooks", "pre-receive")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        r.lane("f", {"f.txt": "f\n"})
        r.q("submit", "worktree-f", "--no-run")
        r.q("run")
        env = dict(r.env, CLAUDE_PROJECT_DIR=r.dir, NO_COLOR="1", COLUMNS="200")
        sl = subprocess.run([sys.executable, os.path.join(r.dir, ".efficiency", "statusline.py")],
                            input="{}", env=env, capture_output=True, text=True).stdout
        check("the status line says the queue is frozen, and how to thaw it",
              "integration frozen after worktree-f" in sl and "thaw" in sl, sl)
        payload = json.dumps({"prompt": "hello", "cwd": r.dir})
        hook_py = os.path.join(HERE, "prompt-reminder.py")
        first = subprocess.run([sys.executable, hook_py], input=payload, env=env,
                               capture_output=True, text=True).stdout
        second = subprocess.run([sys.executable, hook_py], input=payload, env=env,
                                capture_output=True, text=True).stdout
        check("the model is told of the freeze once, and told to fix it and thaw --retry itself",
              "FROZEN" in first and "thaw --retry --wait" in first and "own terminal" not in first
              and "FROZEN" not in second,
              first[:500])
    finally:
        r.done()


def case_no_push_to_base_beside_the_queue():
    r = Repo()
    try:
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        os.makedirs(d, exist_ok=True)
        holder = subprocess.Popen(["sleep", "60"])
        with open(os.path.join(d, "lock"), "w") as fh:
            json.dump({"pid": holder.pid, "host": __import__("socket").gethostname(),
                       "entry": "worktree-x"}, fh)
        pretool = os.path.join(HERE, "autopilot-pretool.py")

        def denied(command):
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                                  "cwd": r.dir, "permission_mode": "default"})
            out = subprocess.run([sys.executable, pretool], input=payload, capture_output=True, text=True,
                                 env=dict(r.env, CLAUDE_PROJECT_DIR=r.dir)).stdout
            return '"deny"' in out and "integration queue" in out

        for c in ("git push origin main", "git push", "git -C . push origin HEAD:main",
                  "git push --force-with-lease origin +main", "make && git push origin main",
                  "python3 .efficiency/ship.py --label push -- 'git push origin main'"):
            check("while the queue holds its lock, `%s` is denied" % c, denied(c))
        for c in ("bash -c 'git push origin main'",
                  "cat > notes.md <<'EOF'\nrun git push origin main by hand\nEOF\ngit push origin main",
                  "cat <<-EOF > x\n\tgit push origin main\n\tEOF\ngit push",
                  "bash <<'EOF'\ngit push origin main\nEOF",
                  # Heads the parser must see past, and pushes hidden in what runs (review of 0.48.1).
                  "timeout 60 git push origin main", "if true; then git push origin main; fi",
                  "while true; do git push origin main; break; done", "{ git push origin main; }",
                  "! git push origin main", "cat <<'EOF' | bash\ngit push origin main\nEOF",
                  "echo main | xargs git push origin", "echo \"$(git push origin main)\"",
                  "echo `git push origin main`"):
            check("while the queue holds its lock, `%s` is denied" % c.replace("\n", "⏎"), denied(c))
        # Words are not a push (backlog: the refusal fired on a CHANGELOG heredoc and a sed bump).
        for c in ("git push origin worktree-a", "git push -u origin feat/x", "git status",
                  "cat >> CHANGELOG.md <<'EOF'\n- a session ran git push origin main beside the queue\nEOF",
                  "sed -i '' 's/0.46.0/0.46.1/' VERSION && cat >> backlog.md <<'EOF'\n- refused: git push origin main\nEOF",
                  "tee -a notes.md <<EOF\ngit push origin main\nEOF",
                  "sed -i '' 's/git push origin main/ship.py/' CHANGELOG.md",
                  "echo 'git push origin main' && git status",
                  "git tag -a v9 -m 'never git push origin main beside the queue'",
                  "sed -i '' 's/`git push origin main`/ship.py/' CHANGELOG.md"):
            check("while the queue holds its lock, `%s` is not" % c.replace("\n", "⏎"), not denied(c))
        holder.kill()
        holder.wait()
        check("with the lock free, a push to the base is not refused by the queue",
              not denied("git push origin main"))
    finally:
        r.done()


def case_options_before_the_command_runs():
    sys.path.insert(0, HERE)
    import integrate
    from selftest_lanes import refuses_what_it_does_not_know
    r = Repo()
    try:
        r.lane("opt", {"opt.txt": "x\n"})
        r.q("submit", "worktree-opt", "--no-run")
        queue = os.path.join(r.dir, ".git", "efficiency", "queue")
        with open(os.path.join(queue, "frozen.json"), "w") as fh:
            json.dump({"entry": "worktree-gone", "step": "push"}, fh)
        refuses_what_it_does_not_know(check, integrate, r)
        r.q("thaw", "--rety")
        check("a mistyped `thaw --retry` thaws nothing", r.frozen())
        os.remove(os.path.join(queue, "frozen.json"))
        r.q("run", "--help")
        r.q("drop", "worktree-opt", "--help")
        check("with the queue free, `run --help` and `drop <branch> --help` leave the entry queued",
              r.entry("worktree-opt").get("status") == "queued", r.entry("worktree-opt"))
        r.q("exclusive", "--label", "--", "touch", "ran.txt")
        check("`exclusive --label` without its value runs nothing", not os.path.exists(os.path.join(r.dir, "ran.txt")))
        code, out = r.q("exclusive", "--label", "x", "--", "echo", "got", "--help")
        check("after `--` the command keeps its own --help", code == 0 and "got --help" in out, out)
        code, out = r.q("prune", "--after-session", "", "--project", r.dir)
        check("the framework's own `prune --after-session` with an empty value is accepted", code == 0, out)
        p = subprocess.run([sys.executable, INTEGRATE, "--hook", "stop"], input="garbage", cwd=r.dir, env=r.env,
                           capture_output=True, text=True, timeout=60)
        check("a hook given garbage still exits 0, silent", (p.returncode, p.stdout, p.stderr) == (0, "", ""), p)
    finally:
        r.done()


def case_exclusive_waits_for_the_lock():
    r = Repo(policy_extra="  exclusive_wait: 1\n")
    try:
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        os.makedirs(d, exist_ok=True)
        holder = subprocess.Popen(["sleep", "30"])
        with open(os.path.join(d, "lock"), "w") as fh:
            json.dump({"pid": holder.pid, "host": __import__("socket").gethostname(),
                       "entry": "worktree-x"}, fh)
        code, out = r.q("exclusive", "--label", "release", "--", "touch", "released.txt")
        check("a release does not run beside an integration holding the lock",
              code != 0 and not os.path.exists(os.path.join(r.dir, "released.txt")) and "waited" in out, out)
        holder.kill()
        holder.wait()
        code, out = r.q("exclusive", "--label", "release", "--", "touch", "released.txt")
        check("…and runs once the lock is free, releasing it after",
              code == 0 and os.path.exists(os.path.join(r.dir, "released.txt"))
              and not os.path.exists(os.path.join(d, "lock")), out)
    finally:
        r.done()


def case_release_trusts_the_queue_gate():
    """G-DOUBLE-GATE: a step after the integration is told the queue already gated
    this tree, and only this tree, and only inside the queue."""
    r = Repo()
    try:
        probe = os.path.join(r.root, "probe.sh")
        out = os.path.join(r.root, "proof.out")
        with open(probe, "w") as fh:
            fh.write('python3 "%s" gate-proof > "%s" 2>&1; echo $? >> "%s"\n' % (INTEGRATE, out, out))
        r.policy('after:\n  - when: integrate\n    run: "sh %s"\n    label: probe\n' % probe)
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "policy")
        r.git("push", "-q", "origin", "main")
        r.lane("g", {"g.txt": "g\n"})
        code, text = r.q("submit", "worktree-g", "--wait")
        try:
            said = open(out).read()
        except OSError:
            said = ""
        check("a step after an integration is told the queue's gate was green on this tree",
              code == 0 and said.strip().endswith("0") and "was green on tree" in said, text + said)
        code, said = r.q("gate-proof")
        check("run outside the queue, the proof is not trusted: the caller gates itself",
              code == 1 and "gate it yourself" in said, said)
        env = r.env
        r.env = dict(env, EFFICIENCY_QUEUE_HOLDER="1")
        code, said = r.q("gate-proof")
        r.env = env
        check("a release run by hand through `exclusive` (another holder, same tree) gates for itself",
              code == 1 and "no queue gate on this tree" in said, said)
        r.write("later.txt", "later\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "a different tree")
        env = r.env
        r.env = dict(env, EFFICIENCY_QUEUE_HOLDER="1")
        code, said = r.q("gate-proof")
        r.env = env
        check("inside the queue but on a tree it did not gate, the proof is refused",
              code == 1 and "no queue gate on this tree" in said, said)
        with open(os.path.join(HERE, "..", "scripts", "release.sh")) as fh:
            rel = fh.read()
        check("release.sh asks for the proof before running its own gate",
              "integrate.py gate-proof" in rel and rel.index("gate-proof") < rel.index("bash scripts/qa.sh"))
    finally:
        r.done()


def prune_when_free(r):
    """`prune`, once the runner a `--wait` returned from has finished its last sweep and
    let the queue lock go: until then prune refuses, as it should."""
    code, out = r.q("prune")
    end = time.time() + 30
    while "an integration is running" in out and time.time() < end:
        time.sleep(0.5)
        code, out = r.q("prune")
    return code, out


def case_prune_landed_worktrees():
    """G-MOVED-SESSION-CLEANUP: a session's own worktree is removed once its work has
    landed and nobody is in it — and only then."""
    r = Repo()
    try:
        landed = r.lane("landed", {"landed.txt": "l\n"})
        occupied_wt = r.lane("occupied", {"occupied.txt": "o\n"})
        dirty = r.lane("dirty", {"dirty.txt": "d\n"})
        unmerged = r.lane("unmerged", {"unmerged.txt": "u\n"})
        openlane = r.lane("openlane", {"openlane.txt": "x\n"}, lane_record={})
        # A setup that failed in two of them: only the one whose worktree goes is closed.
        jobs = os.path.join(r.dir, ".git", "efficiency", "jobs")
        os.makedirs(jobs, exist_ok=True)
        for n, wt in (("landed", landed), ("unmerged", unmerged)):
            with open(os.path.join(jobs, "setup-%s.json" % n), "w") as fh:
                json.dump({"id": "setup-" + n, "label": "worktree setup", "cwd": wt,
                           "status": "failed", "exit": 1, "started": time.time()}, fh)
        sitter = subprocess.Popen(["sleep", "60"], cwd=occupied_wt)
        try:
            for n in ("landed", "occupied"):
                code, out = r.q("submit", "worktree-" + n, "--wait")
                check("%s: a session's branch (no lane) integrates" % n, code == 0, out)
            # Merged by hand, base moved on, then work left uncommitted in it: the runner
            # would have swept it clean, so it is made dirty after the last run.
            r.git("merge", "-q", "--ff-only", "worktree-dirty")
            r.write("next.txt", "n\n")
            r.git("add", "-A")
            r.git("commit", "-q", "-m", "base moves on")
            r.write("scratch.txt", "not committed\n", cwd=dirty)
            r.git("worktree", "add", "-q", os.path.join(r.dir, ".claude", "worktrees", "fresh"),
                  "-b", "worktree-fresh")
            # The runner sweeps at the start of every run, so by now it has already
            # removed what it may; `prune` is the same sweep, asked for — once the runner
            # that `--wait` returned from has finished its last sweep and let the lock go.
            code, out = prune_when_free(r)
            check("prune reports and succeeds", code == 0 and out.startswith("pruned"), out)
            job = lambda n: json.load(open(os.path.join(jobs, "setup-%s.json" % n)))
            check("removing a landed worktree closes its failed background jobs, saying why",
                  "landed in main" in str(job("landed").get("dismissed")), job("landed"))
            check("…while a failure in a worktree that stays is still open",
                  not job("unmerged").get("dismissed"), job("unmerged"))
            check("a landed worktree nobody is in is removed, with its branch",
                  not os.path.isdir(landed) and not r.git("branch", "--list", "worktree-landed"), out)
            check("a worktree with a process in it is kept", os.path.isdir(occupied_wt)
                  and bool(r.git("branch", "--list", "worktree-occupied")), out)
            check("a worktree with uncommitted work is kept", os.path.isdir(dirty), out)
            check("a worktree whose branch is not merged is kept", os.path.isdir(unmerged)
                  and bool(r.git("branch", "--list", "worktree-unmerged")), out)
            check("an open lane's worktree is left to the lane", os.path.isdir(openlane), out)
            check("a worktree just made, still at the base, is kept",
                  os.path.isdir(os.path.join(r.dir, ".claude", "worktrees", "fresh")), out)
        finally:
            sitter.kill()
            sitter.wait()
        code, out = r.q("prune")
        check("…and once the session has gone, the worktree it was in is removed",
              not os.path.isdir(occupied_wt) and "worktree-occupied" in out, out)
        check("…while the one with uncommitted work still stays", os.path.isdir(dirty), out)
    finally:
        r.done()


def case_prune_closes_failures_of_worktrees_removed_by_hand():
    """A worktree removed by something other than the queue — a session's own `git worktree
    remove`, ExitWorktree's `remove` — still has its failures closed, once its work has landed;
    one removed with work that never landed keeps them open, though its setup ran on the base."""
    r = Repo()
    try:
        ship_py = os.path.join(HERE, "ship.py")
        jobs = os.path.join(r.dir, ".git", "efficiency", "jobs")

        def fresh_with_failed_setup(name):
            # As in life: the setup runs on the commit the worktree was cut from, and the
            # session's work is committed after it.
            wt = os.path.join(r.dir, ".claude", "worktrees", name)
            r.git("worktree", "add", "-q", wt, "-b", "worktree-" + name)
            subprocess.run([sys.executable, ship_py, "--label", "worktree setup", "--", "exit 1"],
                           cwd=wt, env=r.env, capture_output=True, timeout=30)
            r.write(name + ".txt", name + "\n", cwd=wt)
            r.git("add", "-A", cwd=wt)
            r.git("commit", "-q", "-m", "work of " + name, cwd=wt)
            return wt, [p for p in os.listdir(jobs) if p.endswith(".json")
                        and json.load(open(os.path.join(jobs, p))).get("cwd") == os.path.realpath(wt)][0]
        landed, job_landed = fresh_with_failed_setup("handgone")
        lost, job_lost = fresh_with_failed_setup("lost")
        kept, job_kept = fresh_with_failed_setup("keptbranch")
        rec = lambda n: json.load(open(os.path.join(jobs, n)))
        # Integrated through the queue while the session is still inside, so the queue's own
        # prune leaves it; then the session removes it and its branch by hand, as in ntbot.
        sitter = subprocess.Popen(["sleep", "60"], cwd=landed)
        try:
            code, out = r.q("submit", "worktree-handgone", "--wait")
            check("the branch integrates while its session is inside", code == 0 and os.path.isdir(landed), out)
        finally:
            sitter.kill()
            sitter.wait()
        # The runner --wait returned from may still be sweeping, and a sweep after the removal
        # below would dismiss the first failure before the check that it is open.
        sys.path.insert(0, HERE)
        import integrate
        _until(lambda: not integrate.held_by_other(r.dir), 30)
        r.git("worktree", "remove", landed)
        r.git("branch", "-D", "worktree-handgone")
        r.git("worktree", "remove", "-f", "-f", lost)
        r.git("branch", "-D", "worktree-lost")
        r.git("worktree", "remove", "-f", "-f", kept)
        check("all three failures are still open before a prune",
              not any(rec(j).get("dismissed") for j in (job_landed, job_lost, job_kept)))
        code, out = prune_when_free(r)
        why = str(rec(job_landed).get("dismissed"))
        check("a failure in a worktree removed by hand after it landed is dismissed, saying why",
              code == 0 and "outside the queue" in why and "landed in main" in why, rec(job_landed))
        check("…while one removed by hand with work that never landed stays open",
              not rec(job_lost).get("dismissed"), rec(job_lost))
        check("…and so does one whose unmerged branch is still there",
              not rec(job_kept).get("dismissed"), rec(job_kept))
    finally:
        r.done()


def case_prune_waits_for_a_runner_finishing():
    """A runner holds the lock a little past the entry `--wait` reported settled: a prune
    asked for then waits for it, bounded, instead of failing at once."""
    r = Repo()
    try:
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        os.makedirs(d, exist_ok=True)
        lock = os.path.join(d, "lock")
        holder = subprocess.Popen([sys.executable, "-c",
            "import json,os,socket,sys,time; p=sys.argv[1]; "
            "json.dump({'pid': os.getpid(), 'host': socket.gethostname(), 'entry': 'x'}, open(p, 'w')); "
            "time.sleep(2); os.remove(p); time.sleep(5)", lock])
        try:
            _until(lambda: os.path.exists(lock), 5)
            start = time.time()
            code, out = r.q("prune")
            took = time.time() - start
            check("prune waits for a runner that is finishing, then prunes",
                  code == 0 and out.startswith("pruned") and took >= 1, "%.1fs: %s" % (took, out))
        finally:
            holder.kill()
            holder.wait()
    finally:
        r.done()


def case_session_is_told_to_leave_a_landed_worktree():
    """G-SESSION-WORKTREE-EXIT: once a session's own branch has landed, `integrate --wait`
    tells it to leave with ExitWorktree keep — whose remove counts commits since the cut,
    not commits missing from the base (§ 45) — and prune then takes the worktree. Never
    for work that is not wholly in the base, a run with work left, or a lane."""
    r = Repo()
    def integrate(wt, sid=""):
        env = dict(r.env, CLAUDE_CODE_SESSION_ID=sid)
        p = subprocess.run([sys.executable, LANES, "integrate", "--wait"], cwd=wt, env=env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        return p.returncode, p.stdout + p.stderr
    told = lambda out: "ExitWorktree" in out
    stays = lambda out, why: "This worktree stays, because " + why in out
    try:
        landed = r.lane("landed", {"landed.txt": "l\n"})
        code, out = integrate(landed)
        check("a session whose branch landed is told to leave its worktree with keep, and that the "
              "removal follows by itself", code == 0 and told(out) and 'action "keep"' in out
              and "integrate.py prune" not in out and "automatically" in out, out)
        # The runner that landed it may still hold the queue for a moment after `--wait` returns.
        _until(lambda: r.q("prune")[1].startswith("pruned"), 30)
        code, out = r.q("prune")
        check("…and once it has, prune removes the worktree and its branch",
              not os.path.isdir(landed) and not r.git("branch", "--list", "worktree-landed"), out)

        dirty = r.lane("dirty", {"dirty.txt": "d\n"})
        r.write("scratch.txt", "not committed\n", cwd=dirty)
        code, out = integrate(dirty)
        check("a worktree with uncommitted work is never told to leave, and is told why",
              not told(out) and stays(out, "it holds uncommitted work (scratch.txt)"), out)

        red = r.lane("red", {"red.txt": "the queue gate fails on this\n"})
        code, out = integrate(red)
        check("a branch the queue did not merge is never told to leave, and is told why",
              not told(out) and r.entry("worktree-red").get("status") != "done"
              and stays(out, "its branch is not wholly in `main`"), out)

        running = r.lane("running", {"running.txt": "r\n"})
        os.makedirs(os.path.join(running, ".efficiency"), exist_ok=True)
        r.write(".efficiency/run.md", "---\nstatus: ACTIVE\n---\n\n## Tasks\n- [x] T1 one\n- [ ] T2 two\n",
                cwd=running)
        code, out = integrate(running)
        check("a session with a run that has work left is not told to leave, and is told why",
              not told(out) and stays(out, "its run has work left"), out)

        done_run = r.lane("donerun", {"donerun.txt": "d\n"})
        os.makedirs(os.path.join(done_run, ".efficiency"), exist_ok=True)
        r.write(".efficiency/run.md", "---\nstatus: DONE\n---\n\n## Tasks\n- [x] T1 one\n", cwd=done_run)
        r.write(".efficiency/autopilot.json", '{"task_durations": null}', cwd=done_run)
        code, out = integrate(done_run)
        check("a finished run whose state holds null fields is told to leave, without a traceback",
              told(out) and "Traceback" not in out, out)

        own = r.lane("ownlane", {"ownlane.txt": "o\n"}, lane_record={})
        code, out = integrate(own, sid="sess-ownlane")
        check("a lane, which the queue closes itself, is not told to leave",
              not told(out) and "worktree stays" not in out, out)
    finally:
        r.done()


def remote_moves_ahead(r, name, files):
    """Someone else pushes to the remote's base, behind the queue's back."""
    other = os.path.join(r.root, "other-" + name)
    subprocess.run(["git", "clone", "-q", r.remote, other], check=True, env=r.env)
    for rel, text in files.items():
        r.write(rel, text, cwd=other)
    r.git("add", "-A", cwd=other)
    r.git("commit", "-q", "-m", "someone else: " + name, cwd=other)
    r.git("push", "-q", "origin", "main", cwd=other)


def reject_pushes(r):
    hook = os.path.join(r.remote, "hooks", "pre-receive")
    with open(hook, "w") as fh:
        fh.write("#!/bin/sh\necho rejected by remote; exit 1\n")
    os.chmod(hook, 0o755)
    return hook


def case_diverged_base_recovers():
    """G-DIVERGED-BASE: the push failed after the merge, the remote moved on, and the queue
    gets out of it by itself — rebase, gate, push — a counted number of times."""
    r = Repo()
    try:
        hook = reject_pushes(r)
        wt = r.lane("p", {"p.txt": "p\n"}, lane_record={})
        r.q("submit", "worktree-p")
        for _ in range(100):
            if r.frozen():
                break
            time.sleep(0.1)
        check("setup: the push is rejected after the merge and the queue freezes at push",
              r.frozen() and r.freeze_record().get("step") == "push", json.dumps(r.freeze_record())[:300])
        os.remove(hook)
        remote_moves_ahead(r, "one", {"theirs.txt": "t\n"})
        r.write("later.txt", "committed after the merge\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "later work", cwd=wt)
        code, out = r.q("thaw", "--retry", "--wait")
        check("thaw --retry on a base the remote has moved past rebases it, gates, pushes, and finishes",
              code == 0 and not r.frozen() and r.entry("worktree-p").get("status") == "done"
              and r.remote_has("work of p") and r.remote_has("someone else: one"), out)
        check("…the attempt is counted on the entry", r.entry("worktree-p").get("diverge_fixes") == 1,
              json.dumps(r.entry("worktree-p"))[:300])
        check("…and a commit made on the branch since the merge is not reset away",
              r.git("log", "-1", "--format=%s", "worktree-p") == "later work", r.git("branch", "-a"))
    finally:
        r.done()
    # A conflict with what the remote gained: the queue says so and stays frozen, base untouched.
    r = Repo()
    try:
        hook = reject_pushes(r)
        r.lane("c", {"app.txt": "ours\n"})
        r.q("submit", "worktree-c")
        for _ in range(100):
            if r.frozen():
                break
            time.sleep(0.1)
        os.remove(hook)
        before = r.git("rev-parse", "main")
        remote_moves_ahead(r, "clash", {"app.txt": "theirs\n"})
        code, out = r.q("thaw", "--retry", "--wait")
        check("a rebase that conflicts freezes at fetch and names the files, base as it was",
              code != 0 and r.frozen() and r.freeze_record().get("step") == "fetch"
              and "conflicts in: app.txt" in (r.freeze_record().get("detail") or "")
              and r.git("rev-parse", "main") == before and not r.git("status", "--porcelain"), out)
    finally:
        r.done()
    # A rebase the gate refuses is undone, and the attempts are bounded.
    r = Repo()
    try:
        hook = reject_pushes(r)
        r.lane("g", {"g.txt": "g\n"})
        r.q("submit", "worktree-g")
        for _ in range(100):
            if r.frozen():
                break
            time.sleep(0.1)
        os.remove(hook)
        before = r.git("rev-parse", "main")
        remote_moves_ahead(r, "red", {"red.txt": "makes the gate fail\n"})
        code, out = r.q("thaw", "--retry", "--wait")
        check("a rebase whose gate is red is put back, and the queue stays frozen at fetch",
              code != 0 and r.frozen() and r.freeze_record().get("step") == "fetch"
              and "put back as it was" in (r.freeze_record().get("detail") or "")
              and r.git("rev-parse", "main") == before, out + json.dumps(r.freeze_record())[:300])
        r.set_entry("worktree-g", diverge_fixes=2, thaw_retries=0)
        code, out = r.q("thaw", "--retry", "--wait")
        check("past fix_retries the queue no longer rebases: it says it tried, and does not touch the base",
              code != 0 and r.frozen() and "tried 2 time(s) already" in (r.freeze_record().get("detail") or "")
              and r.git("rev-parse", "main") == before, json.dumps(r.freeze_record())[:300])
    finally:
        r.done()


def case_local_commits_are_not_the_queues_to_rebase():
    """A divergence met BEFORE this entry's merge is the developer's own unpushed commit:
    the queue freezes there, as it always did, and rewrites nothing."""
    r = Repo()
    try:
        r.write("mine.txt", "unpushed\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "my own unpushed commit")
        remote_moves_ahead(r, "away", {"theirs.txt": "t\n"})
        before = r.git("rev-parse", "main")
        r.lane("z", {"z.txt": "z\n"})
        code, out = r.q("submit", "worktree-z", "--wait")
        check("diverged before the merge: frozen at fetch, the developer's commit not rewritten",
              code != 0 and r.frozen() and r.git("rev-parse", "main") == before
              and r.freeze_record().get("step") == "fetch", out)
        check("…and no rebase was counted", not r.entry("worktree-z").get("diverge_fixes"))
    finally:
        r.done()


# ── the stamp step and the patch-keyed review proof (G-RELEASE-AT-QUEUE) ─────

TOY_STAMP = "echo x >> STAMPED && echo 1.2.3"


def stamp_repo(stamp=TOY_STAMP, gate="test ! -f red.txt"):
    return Repo(policy_extra='  queue_stamp: "%s"\n' % stamp, gate=gate)


def trailers(r, ref="main"):
    return r.git("log", "--format=%B", ref).count("Efficiency-Stamp:")


def lock_free(r, timeout=60):
    """Wait for the runner a `submit --wait` started to let go of the lock.

    After landing, that runner goes round once more and sweeps (prune, which runs
    `lsof` and is slow under load) with the lock held. A `run` or `prune` started
    meanwhile returns at once, and the check after it reads a queue nobody moved."""
    lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
    end = time.time() + timeout
    while os.path.exists(lock) and time.time() < end:
        time.sleep(0.05)


def run_one(r, branch):
    """Submit and run, and return once the entry has settled. `run` returns at once when a
    live runner holds the lock, and an earlier `submit --wait` leaves its background runner
    holding it a little past the entry it reported; the checks that follow read the entry,
    so they must not read it mid-run (G-SELFTEST-INTEGRATE-FLAKES: `status=running`)."""
    r.q("submit", branch, "--no-run")
    out = r.q("run")
    _until(lambda: r.entry(branch).get("status") in ("done", "waiting", "frozen", "fixing")
           or not lock_held(r), 60)
    return out


def lock_held(r):
    """A live process holds the queue lock (an entry left `queued` with none is paused, not busy)."""
    try:
        pid = int(json.load(open(os.path.join(r.dir, ".git", "efficiency", "queue", "lock")))["pid"])
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def stamp_dir(r):
    key = hashlib.sha256(os.path.realpath(r.dir).encode()).hexdigest()[:12]
    return os.path.join(tempfile.gettempdir(), "efficiency-stamp", key)


def stamp_path(r, branch):
    name = "%s-%s" % (branch.replace("/", "__"), hashlib.sha256(branch.encode()).hexdigest()[:8])
    return os.path.join(stamp_dir(r), name)


def tmp_gone(r, branch):
    tmp = stamp_path(r, branch)
    return not os.path.exists(tmp) and os.path.realpath(tmp) not in \
        r.git("worktree", "list", "--porcelain").replace("worktree ", "")


def dep(r, wt):
    """An ignored dependency directory in the lane: nothing the queue does may lose it."""
    with open(os.path.join(r.dir, ".git", "info", "exclude"), "a") as fh:
        fh.write("node_modules/\n")
    os.makedirs(os.path.join(wt, "node_modules"), exist_ok=True)
    r.write("node_modules/x", "dep\n", cwd=wt)


def lane_snapshot(r, wt, br):
    """Everything about a lane a queue run must leave alone: its tip, its git status (ignored
    files included) and the bytes of every file in its worktree."""
    sums = {}
    if not os.path.isdir(wt):
        return ("worktree gone", r.git("rev-parse", br), sums)
    for root, dirs, files in os.walk(wt):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            path = os.path.join(root, f)
            if f == ".git" and root == wt:
                continue
            with open(path, "rb") as fh:
                sums[os.path.relpath(path, wt)] = hashlib.sha256(fh.read()).hexdigest()
    return (r.git("rev-parse", br),
            r.git("status", "--porcelain", "--untracked-files=all", "--ignored", cwd=wt), sums)


def case_no_stamp_declared():
    r = Repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        tip = r.git("rev-parse", "worktree-a")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("no queue_stamp: the step is a no-op, nothing is committed, the branch lands as it was",
              e.get("status") == "done" and e["steps"]["stamp"]["status"] == "ok" and trailers(r) == 0
              and r.git("rev-parse", "main") == tip and r.git("rev-list", "--count", "main") == "2",
              out + json.dumps(e)[:300])
        check("…and no stamp checkout was made: no directory for it, no worktree of it",
              not os.path.exists(stamp_dir(r)) and "efficiency-stamp" not in r.git("worktree", "list"), out)
    finally:
        r.done()


def case_stamp_commits_once():
    # The gate demands the stamp's file: it is the stamped tree that is gated, and merged.
    r = stamp_repo(gate="test -f STAMPED && test ! -f red.txt")
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        dep(r, wt)
        work = r.git("rev-parse", "worktree-a")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        tree = r.git("rev-parse", "main^{tree}")
        proof = json.load(open(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json")))
        check("a toy stamp: the base tip is one commit carrying the trailer, on top of the work",
              e.get("status") == "done" and trailers(r) == 1 and r.git("rev-parse", "main~1") == work
              and r.git("log", "-1", "--format=%s", "main") == "chore(release): 1.2.3"
              and "Efficiency-Stamp: worktree-a" in r.git("log", "-1", "--format=%B", "main")
              and r.git("rev-list", "--count", "main") == "3"
              and open(os.path.join(r.dir, "STAMPED")).read() == "x\n", out + r.git("log", "--oneline", "main"))
        # (the landed branch may already be pruned: its tip is an ancestor of main)
        check("…the lane's branch is the work (or pruned as landed), carries no trailer, and has no STAMPED",
              r.git("rev-parse", "--verify", "-q", "worktree-a") in ("", work) and trailers(r, "worktree-a") == 0
              and not os.path.exists(os.path.join(wt, "STAMPED")), r.git("log", "--oneline", "worktree-a"))
        check("…the stamp checkout is gone, from git's list and from disk", tmp_gone(r, "worktree-a"),
              r.git("worktree", "list"))
        check("…the gate ran on the stamped tree (it needs STAMPED) and its proof is that merged tree",
              proof.get("tree") == tree and e["steps"]["gate"]["status"] == "ok", json.dumps(proof))
        check("…and the stamp commit is on the remote too", r.remote_has("chore(release): 1.2.3"))
    finally:
        r.done()


def case_gate_skip():
    """`queue: gate_skip:` waives the gate only when every changed file matches it.
    The gate here is `false`: any case that runs it is refused, so a landing proves
    the gate was skipped and a refusal proves it ran."""
    skip = '  gate_skip: ["*.md", "memory/**"]\n'
    r = Repo(policy_extra=skip, gate="false")
    try:
        r.lane("notes", {"memory/deep/why.md": "x\n", "NOTES.md": "y\n"})
        code, out = run_one(r, "worktree-notes")
        e = r.entry("worktree-notes")
        gate = e.get("steps", {}).get("gate", {})
        check("a diff wholly inside queue.gate_skip lands without running the gate",
              e.get("status") == "done" and gate.get("status") == "ok"
              and gate.get("detail", "").startswith("skipped") and r.remote_has("work of notes"),
              entry_detail(e))
        check("…and leaves no gate proof behind, since no gate ran",
              not os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json")))
        r.lane("wait", {"memory/w.md": "w\n"})
        r.q("submit", "worktree-wait", "--no-run")
        code, out = r.q("submit", "worktree-wait", "--wait", cwd=os.path.join(r.dir, ".claude", "worktrees", "wait"))
        check("…and the waiting session is told the gate was skipped", "gate: skipped" in out, out)
        # (G-GATE-SKIP-FLAKE) the next `run` must not find the waiter's runner still in.
        lock_free(r)

        r.lane("mixed", {"memory/m.md": "m\n", "app.txt": "changed\n"})
        run_one(r, "worktree-mixed")
        e = r.entry("worktree-mixed")
        check("one changed file outside the list and the gate runs (and here refuses)",
              e.get("steps", {}).get("gate", {}).get("status") == "failed" and e.get("status") != "done",
              entry_detail(e))

        # Commits that cancel out: the branch is not in main, yet its diff is empty, and
        # all() of nothing is True. An empty list must run the gate, never waive it.
        wt = r.lane("noop", {"app.txt": "changed\n"})
        r.git("revert", "--no-edit", "HEAD", cwd=wt)
        run_one(r, "worktree-noop")
        e = r.entry("worktree-noop")
        check("a branch whose diff is empty is gated, not waived",
              e.get("steps", {}).get("gate", {}).get("status") == "failed", entry_detail(e))

        r.lane("deep", {"src/README.md": "r\n"})
        run_one(r, "worktree-deep")
        e = r.entry("worktree-deep")
        check("`*.md` waives only the top directory: src/README.md is gated",
              e.get("steps", {}).get("gate", {}).get("status") == "failed", entry_detail(e))
    finally:
        r.done()
    # Block-list form, and a rename INTO a skipped path: git would list only the new
    # side, inside the list, and the file the gate needs would vanish ungated.
    r = Repo(policy_extra="  gate_skip:\n    - \"memory/**\"\n", gate="test -f src/keep.md")
    try:
        r.write("src/keep.md", "k\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "a file the gate needs")
        r.git("push", "-q", "origin", "main")
        wt = r.lane("mv", {"memory/n.md": "n\n"})
        os.makedirs(os.path.join(wt, "memory"), exist_ok=True)
        r.git("mv", "src/keep.md", "memory/keep.md", cwd=wt)
        r.git("commit", "-q", "-m", "move it", cwd=wt)
        run_one(r, "worktree-mv")
        e = r.entry("worktree-mv")
        check("a rename into a skipped path is gated: both sides count (block-list form read too)",
              e.get("steps", {}).get("gate", {}).get("status") == "failed"
              and os.path.exists(os.path.join(r.dir, "src", "keep.md")), entry_detail(e))
        r.lane("ok", {"memory/fine.md": "f\n"})
        run_one(r, "worktree-ok")
        check("…while a plain note in the block-list form is skipped",
              r.entry("worktree-ok").get("steps", {}).get("gate", {}).get("detail", "").startswith("skipped"),
              json.dumps(r.entry("worktree-ok"))[:400])
    finally:
        r.done()
    # Stamped: the stamp's own files are part of what lands, and they are not in the list.
    r = Repo(policy_extra='  queue_stamp: "%s"\n  gate_skip: ["memory/**"]\n' % TOY_STAMP, gate="false")
    try:
        r.lane("st", {"memory/s.md": "s\n"})
        run_one(r, "worktree-st")
        e = r.entry("worktree-st")
        check("a stamp that writes outside the list gets the stamped tree gated",
              e.get("steps", {}).get("gate", {}).get("status") == "failed", entry_detail(e))
    finally:
        r.done()
    sys.path.insert(0, HERE)
    import lanes
    g = lanes.strict_glob
    check("strict_glob: `*` stays in a directory, `**/` spans any depth including none",
          g("*.md").match("A.md") and not g("*.md").match("a/b.md") and g("**/*.md").match("a.md")
          and g("**/*.md").match("a/b/c.md") and g("memory/**").match("memory/x/y")
          and not g("memory/**").match("memoryx/y") and not g("a.md").match("a.mdx")
          and g("a?b").match("a.b") and not g("a?b").match("a/b"))
    # A diff git cannot list must run the gate: its error text is not a file list,
    # and under `*` every line of it would otherwise match.
    r = Repo(policy_extra='  gate_skip: ["*"]\n')
    try:
        import integrate
        check("a diff git cannot list runs the gate",
              integrate.gate_waived(r.dir, "main", "no-such-ref") == ""
              and integrate.gate_waived(r.dir, "main~0", "main~0") == "",
              integrate.gate_waived(r.dir, "main", "no-such-ref"))
    finally:
        r.done()


def case_gate_is_proportional():
    """Which gate ran is read from the files each one leaves, not from what the queue says."""
    side = tempfile.mkdtemp(prefix="level-selftest-")
    extra = ('levels:\n  quick_gate: "echo q >> %s/quick"\n  small_lines: 5\n  large_lines: 40\n'   # large_lines: an older policy's key, read by nothing
             'tiers:\n  critical:\n    - "core/**"\n  sensitive:\n    - "api/**"\n' % side)
    r = Repo(policy_extra=extra, gate="echo f >> %s/full" % side)

    def ran():
        out = tuple(len(open(p).read().split()) if os.path.exists(p) else 0
                    for p in (os.path.join(side, "quick"), os.path.join(side, "full")))
        for n in os.listdir(side):
            os.remove(os.path.join(side, n))
        return out

    def land(name, files, *args):
        r.lane(name, files)
        code, out = r.q("submit", "worktree-" + name, "--wait", *args)
        return code, out, ran()
    try:
        proof = os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json")
        code, out, got = land("s", {"a.txt": "1\n2\n"})
        check("a small change lands on the quick gate alone, and says so",
              code == 0 and got == (1, 0) and "quick: 2 line(s)" in out, "%r %s" % (got, out))
        check("…and leaves no proof a release could take for the full gate", not os.path.exists(proof))
        code, out, got = land("n", {"b.txt": "x\n" * 6})
        check("one line over small_lines gets the full gate", code == 0 and got == (0, 1), "%r %s" % (got, out))
        code, out, got = land("p", {"api/x.txt": "1\n"})
        check("a single line in a sensitive path gets the full gate, and no reviewer",
              code == 0 and got == (0, 1), "%r %s" % (got, out))
        code, out, got = land("b", {"logo.bin": "\0\1\2"})
        check("a binary file has no size, so it is not small", code == 0 and got == (0, 1), "%r %s" % (got, out))
        code, out, got = land("c", {"core/x.txt": "1\n"}, "--reviewed")
        check("a critical path is refused without its review, however small", code == 1 and got == (0, 0)
              and "critical-tier" in out, out)
        code, out, got = land("l", {"big.txt": "x\n" * 41})
        check("size alone asks for no review: past an older policy's large_lines it lands on the full gate",
              code == 0 and got == (0, 1), "%r %s" % (got, out))
        r.write("core/old.txt", "kept\n" * 9)
        r.write("core/\u00e9.txt", "1\n")
        r.git("add", "-A")
        r.git("commit", "-qm", "critical files")
        r.git("push", "-q", "origin", "main")
        wt = r.lane("mv", {"mv.txt": "1\n"})
        r.git("mv", "core/old.txt", "moved.txt", cwd=wt)
        r.git("commit", "-qm", "move", cwd=wt)
        code, out = r.q("submit", "worktree-mv", "--no-run")
        check("a file moved out of a critical path still needs the review", code == 1 and "critical-tier" in out, out)
        r.lane("acc", {"core/\u00e9.txt": "2\n"})
        code, out = r.q("submit", "worktree-acc", "--no-run")
        check("a critical path git would quote still needs the review", code == 1 and "critical-tier" in out, out)
        r.lane("k", {"core/y.txt": "1\n"}, lane_record={"tier": "standard"})
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--no-run")
        check("a lane opened as standard that touched a critical path is raised", code == 1
              and "critical-tier" in out, out)

        def told(*args, cwd=None):
            return subprocess.run([sys.executable, os.path.join(HERE, "lanes.py"), "level"] + list(args),
                                  cwd=cwd or r.dir, env=r.env, capture_output=True, text=True).stdout
        wt = r.lane("o", {"o.txt": "1\n"}, lane_record={"tier": "critical"})
        r.review(wt)
        code, out = r.q("submit", "worktree-o", "--lane", "o", "--wait", "--reviewed")
        got = ran()
        check("a lane opened as critical keeps the full gate, however little it changed",
              r.entry("worktree-o").get("status") == "done" and got == (0, 1), "%r %s" % (got, out))
        os.makedirs(os.path.join(r.dir, "core"), exist_ok=True)
        check("`level` reads a path as any tool writes it: relative to here, dotted or absolute",
              all("level: complex" in told(p) for p in ("./core/x", os.path.join(r.dir, "core", "x")))
              and "level: complex" in told("x", cwd=os.path.join(r.dir, "core")),
              told("./core/x") + told(os.path.join(r.dir, "core", "x")))
        check("before the work, `level` says what the named files will get",
              "level: small" in told("a.txt") and "quick gate" in told("a.txt")
              and "level: normal" in told("api/x.txt") and "level: complex" in told("a.txt", "core/z"),
              told("a.txt") + told("api/x.txt") + told("a.txt", "core/z"))
        check("`level` sets the checks and leaves the model to the routing: small is not 'no Opus'",
              "agents: none for checking" in told("a.txt") and "hard work goes to Opus" in told("api/x.txt"),
              told("a.txt") + told("api/x.txt"))
        wt = r.lane("u", {"u.txt": "1\n"})
        r.write("more.txt", "x\n" * 9, cwd=wt)
        check("…and during it, what the branch and its uncommitted files hold so far",
              "level: normal — 10 line(s) in 2 file(s)" in told(cwd=wt), told(cwd=wt))
    finally:
        r.done()
        shutil.rmtree(side, ignore_errors=True)


def case_quick_gate_on_the_other_two_paths():
    """A stamped integration and an in-place delivery, each with the gate that leaves its own file."""
    side = tempfile.mkdtemp(prefix="level-selftest-")
    count = lambda n: len(open(os.path.join(side, n)).read().split()) if os.path.exists(os.path.join(side, n)) else 0
    levels = 'levels:\n  quick_gate: "echo q >> %s/quick"\n  small_lines: 20\n  large_lines: 40\n' % side
    has_proof = lambda r: os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json"))
    r = stamp_repo(gate="echo f >> %s/full" % side)
    try:
        with open(os.path.join(r.dir, ".efficiency", "policy.md")) as fh:
            text = fh.read()
        r.write(".efficiency/policy.md", text.replace("---\n", "---\n" + levels, 1))
        r.git("commit", "-qam", "levels")
        r.git("push", "-q", "origin", "main")
        dep(r, r.lane("a", {"a.txt": "a\n"}))
        code, out = run_one(r, "worktree-a")
        check("stamped: a small change lands on the quick gate alone, and leaves no proof",
              r.entry("worktree-a").get("status") == "done" and (count("quick"), count("full")) == (1, 0)
              and not has_proof(r), "%s %s %s" % (count("quick"), count("full"), out))
    finally:
        r.done()
    t = InPlace(extra=levels, gate="echo f >> %s/full" % side)
    try:
        t.session("s1")
        t.alone(True)
        t.allow("s1", ["src/a.txt"])
        t.edit("src/a.txt", "a\n")
        code, out = t.deliver("s1")
        check("in place: a small change lands on the quick gate alone, says so, and leaves no proof",
              code == 0 and (count("quick"), count("full")) == (2, 0) and "quick:" in out and not has_proof(t.r), out)
        t.allow("s1", ["src/big.txt"])
        t.edit("src/big.txt", "x\n" * 41)
        code, out = t.deliver("s1")
        check("in place: a large change outside the critical paths lands on the full gate, with no review",
              code == 0 and "src/big.txt" in t.remote_files() and count("full") == 1, out)
        t.allow("s1", ["core/x.txt"])
        t.edit("core/x.txt", "x\n")
        # An edit of a critical path is refused up front: only one declared after it gets this far.
        policy = os.path.join(t.r.dir, ".efficiency", "policy.md")
        with open(policy) as fh:
            text = fh.read()
        t.r.write(".efficiency/policy.md", text.replace("---\n", '---\ntiers:\n  critical:\n    - "core/**"\n', 1))
        t.r.git("commit", "-qm", "tiers", "--", ".efficiency/policy.md")
        t.r.git("push", "-q", "origin", "main")
        code, out = t.deliver("s1")
        check("in place: a path declared critical since is refused towards a branch, and nothing lands",
              code == 1 and "critical-tier now" in out and "core/x.txt" not in t.remote_files()
              and count("full") == 1, out)
    finally:
        t.done()
        shutil.rmtree(side, ignore_errors=True)


def case_stamp_fails():
    r = stamp_repo(stamp="echo x >> STAMPED; echo y >> app.txt; echo boom >&2; exit 1")
    try:
        wt = r.lane("a", {"a.txt": "a\n"}, lane_record={})
        dep(r, wt)
        snap = lane_snapshot(r, wt, "worktree-a")
        main = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a stamp that exits 1 fails the entry at step stamp, with its output and what to do",
              e.get("status") in ("fixing", "waiting") and e["steps"]["stamp"]["status"] == "failed"
              and "boom" in e["steps"]["stamp"]["detail"] and "throwaway checkout" in e["steps"]["stamp"]["detail"]
              and "do not resubmit" in e["steps"]["stamp"]["detail"] and not e["steps"].get("gate"),
              json.dumps(e)[:600])
        check("…the base is unchanged, the lane is byte-identical, and the stamp checkout is gone",
              r.git("rev-parse", "main") == main and lane_snapshot(r, wt, "worktree-a") == snap
              and tmp_gone(r, "worktree-a") and not r.frozen(), out)
        check("…and the fix session's brief carries the stamp's instruction without telling it to submit again",
              "Step `stamp` failed" in r.claude_calls() and "do not resubmit" in r.claude_calls()
              and "submit it again" not in r.claude_calls(), r.claude_calls()[-600:])
        code, out = r.q("submit", "worktree-a", "--no-run")
        check("…so the next submit is not refused for uncommitted changes", code == 0 and "uncommitted" not in out, out)
    finally:
        r.done()


def case_gate_red_after_stamp():
    # The gate runs in the throwaway checkout: what it edits and creates is thrown away with it.
    r = stamp_repo(gate="touch artifact.log; echo edited >> app.txt; test ! -f STAMPED")
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        dep(r, wt)
        snap = lane_snapshot(r, wt, "worktree-a")
        main = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a gate that is red on the stamped tree fails the entry at step gate, naming the stamp's files and the log",
              e["steps"]["gate"]["status"] == "failed" and e["steps"]["stamp"]["status"] == "ok"
              and "chore(release): 1.2.3" in e["steps"]["gate"]["detail"]
              and "STAMPED" in e["steps"]["gate"]["detail"] and "gate-worktree-a.log" in e["steps"]["gate"]["detail"],
              json.dumps(e)[:600])
        check("…the lane is byte-identical (no stamp commit, no edit, no artifact), the base untouched, the checkout gone",
              lane_snapshot(r, wt, "worktree-a") == snap and trailers(r, "worktree-a") == 0
              and r.git("rev-parse", "main") == main and tmp_gone(r, "worktree-a"), out)
        check("…and the gate log survives the checkout",
              os.path.exists(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-worktree-a.log")))
    finally:
        r.done()


def case_merge_failure_leaves_lane_untouched():
    # The base moves while the gate runs, so the merge is not a fast-forward.
    r = stamp_repo(gate="git -C $(git rev-parse --git-common-dir)/.. commit -q --allow-empty -m moved")
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        dep(r, wt)
        snap = lane_snapshot(r, wt, "worktree-a")
        before = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a merge that does not fast-forward fails at step merge and leaves the lane byte-identical",
              e["steps"]["merge"]["status"] == "failed" and lane_snapshot(r, wt, "worktree-a") == snap
              and trailers(r) == 0 and r.git("log", "-1", "--format=%s", "main") == "moved"
              and r.git("rev-parse", "main~1") == before and tmp_gone(r, "worktree-a"), json.dumps(e)[:500])
    finally:
        r.done()


def case_lane_untouched_on_every_failure():
    variants = [
        ("a stamp that exits 1", dict(stamp="echo boom >&2; exit 1"), None),
        ("a red gate", dict(gate="echo edited >> app.txt; touch artifact.log; test ! -f STAMPED"), None),
        ("a merge that is not a fast-forward",
         dict(gate="git -C $(git rev-parse --git-common-dir)/.. commit -q --allow-empty -m moved"), "moved"),
        ("a gate that commits in the stamp checkout", dict(gate="git commit -q --allow-empty -m sneaky"), None),
    ]
    for label, kw, moved in variants:
        r = stamp_repo(**kw)
        try:
            wt = r.lane("a", {"a.txt": "a\n"})
            dep(r, wt)
            snap = lane_snapshot(r, wt, "worktree-a")
            main = r.git("rev-parse", "main")
            code, out = run_one(r, "worktree-a")
            e = r.entry("worktree-a")
            after = r.git("rev-parse", "main~1") if moved else r.git("rev-parse", "main")
            check("%s: the lane is byte-identical, no trailer on the branch, main is as it was, the checkout is gone"
                  % label,
                  lane_snapshot(r, wt, "worktree-a") == snap and trailers(r, "worktree-a") == 0
                  and trailers(r) == 0 and after == main and tmp_gone(r, "worktree-a")
                  and e.get("status") != "done" and r.git("log", "--format=%s", "main").count("sneaky") == 0,
                  json.dumps(e)[:500])
            if "commits in" in label:
                check("…and a gate that moved HEAD is reported as the gate's defect, not to be resubmitted",
                      "do not resubmit" in e["steps"]["gate"]["detail"] and "defect of the gate" in e["steps"]["gate"]["detail"],
                      e["steps"]["gate"]["detail"][:300])
        finally:
            r.done()


def case_stamp_without_changes():
    r = stamp_repo(stamp="echo nothing to do")
    try:
        r.lane("a", {"a.txt": "a\n"})
        work = r.git("rev-parse", "worktree-a")
        code, out = run_one(r, "worktree-a")
        check("a stamp that changes nothing makes no commit",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 0
              and r.git("rev-parse", "main") == work and tmp_gone(r, "worktree-a"),
              out + r.git("log", "--oneline", "main"))
    finally:
        r.done()


def case_resume_killed_mid_stamp():
    r = stamp_repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        tip = r.git("rev-parse", "worktree-a")
        # A runner killed inside the stamp checkout: it is still registered, with a junk commit.
        tmp = stamp_path(r, "worktree-a")
        os.makedirs(stamp_dir(r), exist_ok=True)
        r.git("worktree", "add", "-q", "-f", "--detach", tmp, tip)
        r.write("JUNK", "junk\n", cwd=tmp)
        r.git("add", "-A", cwd=tmp)
        r.git("commit", "-q", "-m", "junk stamp", "-m", "Efficiency-Stamp: worktree-a", cwd=tmp)
        junk = r.git("rev-parse", "HEAD", cwd=tmp)
        r.set_entry("worktree-a", status="running", stamp_commit=junk, stamp_tip=tip,
                    steps={s: {"status": "ok"} for s in ("check", "fetch", "rebase", "stamp", "gate")})
        land_on_main(r, "other.txt")   # the base moved while the runner was down
        code, out = r.q("run")
        check("a runner killed mid-stamp, base moved: one trailer on main, fresh stamp on the new base, no junk",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 1
              and r.git("rev-list", "--count", "main") == "4"
              and r.git("log", "-1", "--format=%s", "main~1") == "work of a"
              and open(os.path.join(r.dir, "STAMPED")).read() == "x\n"
              and not os.path.exists(os.path.join(r.dir, "JUNK")) and tmp_gone(r, "worktree-a"),
              out + r.git("log", "--oneline", "main"))
    finally:
        r.done()


def case_resume_killed_after_merge():
    r = stamp_repo()
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        tip = r.git("rev-parse", "worktree-a")
        # The runner died right after the merge: the real checkout is still registered and on disk.
        tmp = stamp_path(r, "worktree-a")
        os.makedirs(stamp_dir(r), exist_ok=True)
        r.git("worktree", "add", "-q", "-f", "--detach", tmp, tip)
        r.write("STAMPED", "x\n", cwd=tmp)
        r.git("add", "-A", cwd=tmp)
        r.git("commit", "-q", "-m", "chore(release): 1.2.3", "-m", "Efficiency-Stamp: worktree-a", cwd=tmp)
        stamp = r.git("rev-parse", "HEAD", cwd=tmp)
        r.git("merge", "--ff-only", "-q", stamp)
        check("(setup) the checkout is on disk and registered",
              os.path.isdir(tmp) and "efficiency-stamp" in r.git("worktree", "list"))
        r.set_entry("worktree-a", status="running", stamp_commit=stamp, stamp_tip=tip, stamp_checkout=tmp,
                    steps={s: {"status": "ok"} for s in ("check", "fetch", "rebase", "stamp", "gate")})
        code, out = r.q("run")
        e = r.entry("worktree-a")
        check("a runner killed after the merge: the entry is done, and main carries exactly one stamp",
              e.get("status") == "done" and trailers(r) == 1 and r.git("rev-list", "--count", "main") == "3"
              and e["steps"]["merge"]["status"] == "ok" and e.get("tip") == tip,
              out + json.dumps(e)[:300] + r.git("log", "--oneline", "main"))
        check("…and the checkout it left is removed, from disk and from git's list",
              tmp_gone(r, "worktree-a") and "efficiency-stamp" not in r.git("worktree", "list"),
              r.git("worktree", "list"))
    finally:
        r.done()


def case_unusable_temp_location_fails_the_step():
    r = stamp_repo()
    try:
        r.lane("a", {"a.txt": "a\n"})
        td = os.path.join(r.root, "td")
        os.makedirs(td)
        with open(os.path.join(td, "efficiency-stamp"), "w") as fh:
            fh.write("not a directory")
        r.env["TMPDIR"] = td
        r.env["EFFICIENCY_GATE_TURN"] = "held"   # no longer recognised as throwaway: keep off the real turn
        wt = os.path.join(r.dir, ".claude", "worktrees", "a")
        dep(r, wt)
        snap = lane_snapshot(r, wt, "worktree-a")
        main = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a temp location that cannot hold the checkout fails the entry at step stamp, and the runner exits cleanly",
              code == 0 and "Traceback" not in out and e["steps"]["stamp"]["status"] == "failed"
              and e.get("status") != "running" and "efficiency-stamp" in e["steps"]["stamp"]["detail"]
              and "do not resubmit" in e["steps"]["stamp"]["detail"],
              out + json.dumps(e)[:500])
        check("…the lane is untouched, main is unchanged, and the queue is not wedged",
              lane_snapshot(r, wt, "worktree-a") == snap and r.git("rev-parse", "main") == main
              and not r.frozen(), out)
        os.remove(os.path.join(td, "efficiency-stamp"))
        r.set_entry("worktree-a", status="queued", steps={})
        code, out = r.q("run")
        check("…and once the location is usable the same entry lands", r.entry("worktree-a").get("status") == "done"
              and trailers(r) == 1, out)
    finally:
        r.done()


def case_non_utf8_stamp_output():
    r = stamp_repo(stamp="printf 'caf\\351\\n'; echo x >> STAMPED; printf 'v\\351\\n'; echo 1.2.3")
    try:
        r.lane("a", {"a.txt": "a\n"})
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a stamp that prints non-UTF-8 does not crash the runner or wedge the queue: the entry lands",
              code == 0 and "Traceback" not in out and e.get("status") == "done" and trailers(r) == 1,
              out + json.dumps(e)[:300])
    finally:
        r.done()
    r = stamp_repo(stamp="printf 'caf\\351\\n' >&2; exit 1")
    try:
        r.lane("a", {"a.txt": "a\n"})
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("…and one that fails printing non-UTF-8 fails its step, with the runner exiting cleanly",
              code == 0 and "Traceback" not in out and e["steps"]["stamp"]["status"] == "failed"
              and e.get("status") != "running", out + json.dumps(e)[:300])
    finally:
        r.done()


def case_gate_red_on_the_lanes_own_commit_gets_the_command():
    # The lane's own commit breaks the gate (red.txt); a stamp ran too. The fixer must be told to
    # fix and resubmit, with the exact command.
    r = stamp_repo()
    try:
        r.lane("a", {"red.txt": "r\n"}, lane_record={})
        code, out = run_one(r, "worktree-a")
        calls = r.claude_calls()
        check("a red gate caused by the lane's own commit, under a stamp, tells the fixer the resubmit command",
              r.entry("worktree-a")["steps"]["gate"]["status"] == "failed"
              and "python3 .efficiency/lanes.py integrate a --wait" in calls
              and "If it is red there" in calls, calls[-900:])
    finally:
        r.done()


def case_unexpected_error_in_the_stamped_block():
    # The queue's gate proof cannot be written (its path is a directory): an exception inside the block.
    r = stamp_repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        dep(r, wt)
        r.q("submit", "worktree-a", "--no-run")
        os.makedirs(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json"))
        snap = lane_snapshot(r, wt, "worktree-a")
        main = r.git("rev-parse", "main")
        code, out = r.q("run")
        e = r.entry("worktree-a")
        check("an unexpected error before the merge ends at a stamp-fault step: runner exits 0, entry not running",
              code == 0 and "Traceback" not in out and e.get("status") in ("fixing", "waiting")
              and e["steps"]["stamp"]["status"] == "failed" and "unexpected error" in e["steps"]["stamp"]["detail"],
              out + json.dumps(e)[:500])
        check("…the checkout is gone, main unchanged, the lane byte-identical",
              tmp_gone(r, "worktree-a") and r.git("rev-parse", "main") == main
              and lane_snapshot(r, wt, "worktree-a") == snap, out)
    finally:
        r.done()
    # The same error, after the merge (the gate itself fast-forwards the base to the stamp commit, then
    # the proof write fails): the stamp is on the base, so the entry is landed, not a stamp fault.
    r = stamp_repo(gate="git -C $(git rev-parse --git-common-dir)/.. merge -q --ff-only $(git rev-parse HEAD)")
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        os.makedirs(os.path.join(r.dir, ".git", "efficiency", "queue", "gate-proof.json"))
        code, out = r.q("run")
        e = r.entry("worktree-a")
        check("…an error after the stamp is already on the base lands the entry, with one stamp",
              code == 0 and e.get("status") == "done" and trailers(r) == 1
              and "landed; an error followed" in e["steps"]["merge"]["detail"] and tmp_gone(r, "worktree-a"),
              out + json.dumps(e)[:500])
    finally:
        r.done()


def case_drop_waits_for_the_lock():
    r = stamp_repo()
    try:
        r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        tmp = stamp_path(r, "worktree-a")
        os.makedirs(tmp)
        r.write("x", "x\n", cwd=tmp)
        r.set_entry("worktree-a", status="running", stamp_checkout=tmp)
        lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
        with open(lock, "w") as fh:   # a live runner (this process) holds the lock
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "entry": "worktree-a",
                       "since": time.time()}, fh)
        code, out = r.q("drop", "worktree-a")
        check("drop does not remove a stamp checkout while a live runner holds the lock",
              code == 0 and os.path.isdir(tmp) and not r.entry("worktree-a"), out)
        os.remove(lock)
        r.set_entry("worktree-a", status="running", stamp_checkout=tmp)
        code, out = r.q("drop", "worktree-a")
        check("…and removes it once the lock is free", code == 0 and not os.path.exists(tmp), out)
    finally:
        r.done()


def case_checkout_path_is_injective():
    sys.path.insert(0, HERE)
    import integrate
    check("branches a/b and a__b get different stamp checkouts",
          integrate.stamp_checkout_path("/p", "a/b") != integrate.stamp_checkout_path("/p", "a__b"))


def case_untracked_stamp_output_is_not_gated():
    # The stamp writes a gitignored file; the gate would pass on it here and fail on the merged tree.
    r = stamp_repo(stamp="echo GEN > gen.out; echo x >> STAMPED; echo 1", gate="test -f gen.out")
    try:
        with open(os.path.join(r.dir, ".gitignore"), "a") as fh:
            fh.write("gen.out\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "ignore gen.out")
        r.git("push", "-q", "origin", "main")
        wt = r.lane("a", {"a.txt": "a\n"})
        dep(r, wt)
        snap = lane_snapshot(r, wt, "worktree-a")
        main = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("an ignored file the stamp wrote is not in the gated tree: the gate is red, nothing merges",
              e["steps"]["gate"]["status"] == "failed" and r.git("rev-parse", "main") == main
              and lane_snapshot(r, wt, "worktree-a") == snap and tmp_gone(r, "worktree-a"),
              json.dumps(e)[:500])
    finally:
        r.done()


def case_resubmit_after_landing_restamps():
    r = stamp_repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        run_one(r, "worktree-a")
        check("(setup) the first submission landed with one stamp",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 1)
        # Landing pruned the worktree and the branch: it comes back at its old tip with new work.
        tip = r.git("rev-parse", "main~1")
        r.git("worktree", "prune")
        r.git("worktree", "add", "-q", wt, "-B", "worktree-a", tip)
        r.write("more.txt", "m\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "more work", cwd=wt)
        code, out = run_one(r, "worktree-a")
        check("the same branch resubmitted with new work: the new work is merged and stamped again",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 2
              and os.path.exists(os.path.join(r.dir, "more.txt"))
              and open(os.path.join(r.dir, "STAMPED")).read() == "x\nx\n", out + r.git("log", "--oneline", "main"))
    finally:
        r.done()


def case_lane_commit_during_gate_not_merged():
    r = Repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        r.gate = "git -C %s commit -q --allow-empty -m late" % wt
        r.policy('  queue_stamp: "%s"\n' % TOY_STAMP)
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "policy")
        # the policy file is tracked: the lane must carry it to rebase cleanly
        r.git("rebase", "main", cwd=wt)
        tip = r.git("rev-parse", "worktree-a")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a commit the lane makes while the gate runs is not merged, and the lane keeps it",
              e.get("status") == "done" and trailers(r) == 1 and r.git("rev-parse", "main~1") == tip
              and "late" not in r.git("log", "--format=%s", "main")
              and r.git("log", "-1", "--format=%s", "worktree-a") == "late"
              and tmp_gone(r, "worktree-a"), out + r.git("log", "--oneline", "--all"))
    finally:
        r.done()


def case_unstamped_lane_commit_during_gate_not_merged():
    """G-UNSTAMPED-LATE-COMMIT: with no stamp, a commit the lane makes while the gate runs
    was merged ungated, since the merge took the branch as it stood then. The gated sha lands;
    the late commit stays on the lane, and the entry says so."""
    r = Repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        tip = r.git("rev-parse", "worktree-a")
        r.gate = "git -C %s commit -q --allow-empty -m late" % wt
        r.policy("")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "policy")
        r.git("rebase", "main", cwd=wt)
        tip = r.git("rev-parse", "worktree-a")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("unstamped: a commit the lane makes while the gate runs is not merged, the gated tip is",
              e.get("status") == "done" and r.git("rev-parse", "main") == tip
              and "late" not in r.git("log", "--format=%s", "main")
              and r.git("log", "-1", "--format=%s", "worktree-a") == "late"
              and "submit again" in (e.get("steps", {}).get("merge", {}).get("detail") or ""),
              entry_detail(e) + " | " + r.git("log", "--oneline", "--all"))
    finally:
        r.done()


def case_orphan_stamp_checkout_is_swept():
    """G-STAMP-ORPHAN-AFTER-DROP: a stamp checkout no entry owns (its entry dropped while a
    live runner held the lock) is removed at the next run, registration included; one an
    entry owns is kept."""
    r = Repo(policy_extra='  queue_stamp: "%s"\n' % TOY_STAMP)
    try:
        orphan = stamp_path(r, "worktree-gone")
        os.makedirs(os.path.dirname(orphan), exist_ok=True)
        r.git("worktree", "add", "-q", "--detach", orphan, "main")
        r.lane("kept", {"k.txt": "k\n"})
        r.q("submit", "worktree-kept", "--no-run")
        owned = stamp_path(r, "worktree-kept")
        r.git("worktree", "add", "-q", "--detach", owned, "main")
        sys.path.insert(0, HERE)
        import integrate
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        n = integrate.sweep_orphan_stamp_checkouts(r.dir, d)
        listed = r.git("worktree", "list")
        check("an orphan stamp checkout is removed, with its registration",
              n == 1 and not os.path.exists(orphan) and orphan not in listed
              and os.path.realpath(orphan) not in listed, "n=%s %s" % (n, listed))
        check("…while one a queue entry owns is kept", os.path.isdir(owned), listed)
        # A registration whose directory is already gone is cleared too.
        r.git("worktree", "add", "-q", "--detach", orphan, "main")
        shutil.rmtree(orphan)
        integrate.sweep_orphan_stamp_checkouts(r.dir, d)
        listed = r.git("worktree", "list")
        check("…and so is a registration whose directory is already gone",
              "worktree-gone" not in listed, listed)
        drop = integrate.drop_stamp_checkout
        drop(r.dir, owned)
    finally:
        r.done()


def case_stamp_is_redone_across_a_remote_move():
    """G-STAMP-REMOTE-MOVED: the push after a stamped merge lost to a remote that moved. The
    stamp commit is not rebased onto the remote: the integration is redone there, stamped
    afresh and gated, once and counted; or, when it cannot be, the queue stays frozen and
    the base is left as it was."""
    r = stamp_repo(stamp="echo x >> STAMPED && wc -l < STAMPED")
    try:
        hook = reject_pushes(r)
        r.lane("s", {"s.txt": "s\n"})
        r.q("submit", "worktree-s")
        _until(r.frozen, 30)
        first = r.entry("worktree-s").get("stamp_commit")
        check("setup: a stamped merge whose push is rejected freezes at push",
              r.frozen() and r.freeze_record().get("step") == "push" and bool(first),
              json.dumps(r.freeze_record())[:300])
        os.remove(hook)
        remote_moves_ahead(r, "one", {"theirs.txt": "t\n", "STAMPED": "x\n"})
        code, out = r.q("thaw", "--retry", "--wait")
        e = r.entry("worktree-s")
        check("thaw --retry redoes the stamped integration on the moved remote and lands it",
              code == 0 and e.get("status") == "done" and r.remote_has("work of s")
              and r.remote_has("someone else: one"), out + entry_detail(e))
        check("…with a new stamp commit, not the old one rebased, and exactly one stamp on main",
              e.get("stamp_commit") and e.get("stamp_commit") != first and trailers(r) == 1
              and first not in r.git("log", "--format=%H", "main"), r.git("log", "--oneline", "main"))
        check("…computed from the new base: the stamp saw the remote's file",
              open(os.path.join(r.dir, "STAMPED")).read().count("x") == 2,
              open(os.path.join(r.dir, "STAMPED")).read())
        check("…counted on the entry", e.get("diverge_fixes") == 1, entry_detail(e))
    finally:
        r.done()
    # The lane moved after it was stamped: what it gained was never submitted. Frozen, base kept.
    r = stamp_repo()
    try:
        hook = reject_pushes(r)
        wt = r.lane("m", {"m.txt": "m\n"})
        r.q("submit", "worktree-m")
        _until(r.frozen, 30)
        os.remove(hook)
        before = r.git("rev-parse", "main")
        remote_moves_ahead(r, "two", {"theirs.txt": "t\n"})
        r.write("later.txt", "later\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "later work", cwd=wt)
        code, out = r.q("thaw", "--retry", "--wait")
        detail = r.freeze_record().get("detail") or ""
        check("a lane that moved after its stamp is not redone: frozen at fetch, saying why, base kept",
              code != 0 and r.frozen() and r.freeze_record().get("step") == "fetch"
              and "never rebased across a remote move" in detail and "has moved since" in detail
              and r.git("rev-parse", "main") == before, out + detail)
    finally:
        r.done()


def case_resubmit_with_no_new_work_is_a_noop():
    r = stamp_repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        run_one(r, "worktree-a")
        tip = r.git("rev-parse", "main~1")
        r.git("worktree", "prune")
        r.git("worktree", "add", "-q", wt, "-B", "worktree-a", tip)   # the landed branch, nothing new on it
        main = r.git("rev-parse", "main")
        code, out = run_one(r, "worktree-a")
        e = r.entry("worktree-a")
        check("a landed branch resubmitted with no new work is done as a no-op: one trailer, main unchanged",
              e.get("status") == "done" and trailers(r) == 1 and r.git("rev-parse", "main") == main
              and "nothing to integrate" in e["steps"]["merge"]["detail"] and tmp_gone(r, "worktree-a"),
              out + entry_detail(e) + r.git("log", "--oneline", "main"))
        r.git("worktree", "prune")
        r.git("worktree", "add", "-q", wt, "-B", "worktree-a", tip)
        r.set_entry("worktree-a", status="queued", steps={})   # and again, from a record that says it was stamped
        r.set_entry("worktree-a", stamp_commit=main, stamp_tip=tip)
        code, out = r.q("run")
        check("…also when the entry still holds the old stamp record",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 1, out)
    finally:
        r.done()


def case_stamp_base_moved_during_resume():
    r = stamp_repo()
    try:
        wt = r.lane("a", {"a.txt": "a\n"})
        r.q("submit", "worktree-a", "--no-run")
        work = r.git("rev-parse", "worktree-a")
        r.set_entry("worktree-a", status="running", stamp_commit=work, stamp_tip=work,
                    steps={s: {"status": "ok"} for s in ("check", "fetch", "rebase", "stamp", "gate")})
        land_on_main(r, "other.txt")   # the base moved while the runner was down
        code, out = r.q("run")
        check("the base moved during a resume: one stamp commit, on the new base, made once",
              r.entry("worktree-a").get("status") == "done" and trailers(r) == 1
              and r.git("rev-list", "--count", "main") == "4"
              and r.git("log", "-1", "--format=%s", "main~1") == "work of a"
              and open(os.path.join(r.dir, "STAMPED")).read() == "x\n"
              and os.path.exists(os.path.join(r.dir, "other.txt")), out + r.git("log", "--oneline", "main"))
    finally:
        r.done()


def case_two_stamped_lanes_either_order():
    bump = "n=$(($(cat VERSION)+1)); echo $n > VERSION; echo $n"
    for first, second in (("a", "b"), ("b", "a")):
        r = stamp_repo(stamp=bump)
        try:
            r.write("VERSION", "1\n")
            r.git("add", "-A")
            r.git("commit", "-q", "-m", "version 1")
            r.git("push", "-q", "origin", "main")
            r.lane("a", {"a.txt": "a\n"})
            r.lane("b", {"b.txt": "b\n"})
            r.q("submit", "worktree-" + first, "--no-run")
            time.sleep(0.01)
            r.q("submit", "worktree-" + second, "--no-run")
            code, out = r.q("run")
            subjects = r.git("log", "--format=%s", "main")
            check("two lanes with a version-bumping stamp, %s then %s: both land, versions 2 then 3, no conflict"
                  % (first, second),
                  r.entry("worktree-a").get("status") == "done" and r.entry("worktree-b").get("status") == "done"
                  and open(os.path.join(r.dir, "VERSION")).read().strip() == "3" and trailers(r) == 2
                  and subjects.index("chore(release): 3") < subjects.index("chore(release): 2")
                  and not r.frozen(), out + subjects)
            check("…and neither lane's branch carries a stamp trailer",
                  trailers(r, "worktree-a") == 0 and trailers(r, "worktree-b") == 0)
        finally:
            r.done()


def review_lane(r, name="k", files=None):
    wt = r.lane(name, files or {"code.py": "def f():\n    return 1\n"}, lane_record={"tier": "critical"})
    return wt, "worktree-" + name


def land_on_main(r, name):
    r.write(name, "o\n")
    r.git("add", "-A")
    r.git("commit", "-q", "-m", "landed " + name)


def set_at(r, sha, at):
    """Order verdicts by a number the test chooses: the clock is not what is under test."""
    path = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", sha + ".json")
    rec = json.load(open(path))
    rec["at"] = at
    json.dump(rec, open(path, "w"))


def submit_critical(r, name="k"):
    return r.q("submit", "worktree-" + name, "--lane", name, "--no-run")


def case_review_survives_a_clean_rebase():
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        t = r.git("rev-parse", br)
        rec = json.load(open(os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", t + ".json")))
        check("the hook records the base and the patch id with the verdict",
              rec.get("base") == "main" and len(rec.get("patch_id") or "") >= 40 and rec.get("verdict") == "PASS",
              json.dumps(rec))
        land_on_main(r, "unrelated.txt")
        r.git("rebase", "main", cwd=wt)
        t2 = r.git("rev-parse", br)
        code, out = submit_critical(r)
        e = r.entry(br)
        check("a PASS on tip T holds after an unrelated commit landed and a clean rebase made T' != T",
              t2 != t and code == 0 and e.get("status") == "queued" and (e.get("reviewed") or {}).get("via") == "patch-id"
              and (e.get("reviewed") or {}).get("sha") == t, "%s %s %s" % (out, t, t2))
    finally:
        r.done()


DOC = """---
name: x
tools:
  - a
---

# Title

A paragraph of words that
goes on for two lines.

- an item that also
  goes on
  - nested

```yaml
key:
  sub: 1
```

| a | b |
|---|---|
"""


def case_review_outlives_layout_and_release_notes():
    """After a PASS, where a paragraph's lines break and a release note's words are not what was
    reviewed. Everything else is, whitespace that means something included."""
    extra = '  review_skip: ["changes/**"]\ntiers:\n  critical: ["code.py", "core/**", "changes/core.md"]\n'
    r = Repo(policy_extra=extra)
    try:
        for n, text in (("old.md", DOC), ("core/rules.md", DOC), ("changes/core.md", "a note\n"),
                        ("changes/gone.md", "x\n")):
            os.makedirs(os.path.dirname(os.path.join(r.dir, n)), exist_ok=True)
            r.write(n, text)
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "docs")
        files = {"code.py": "def f():\n    return 1\n", "new.md": DOC, "old.md": DOC + "\nMore.\n",
                 "core/rules.md": DOC + "\nMore.\n", "changes/n.md": "a note\n", "changes/core.md": "a note, two\n"}
        wt, br = review_lane(r, files=files)
        r.review(wt)
        t = r.git("rev-parse", br)
        main_policy = open(os.path.join(r.dir, ".efficiency", "policy.md")).read()

        def tried(edits, main=None):
            """How the PASS on `t` covers `t` plus `edits`: the entry's `via`, or refused."""
            r.git("reset", "-q", "--hard", t, cwd=wt)
            for n, change in edits.items():
                path = os.path.join(wt, n)
                if change is None:
                    os.remove(path)
                    continue
                os.makedirs(os.path.dirname(path), exist_ok=True)
                old = open(path).read() if os.path.exists(path) else ""
                new = change if isinstance(change, str) else old.replace(*change)
                assert new != old, n
                with open(path, "w") as fh:
                    fh.write(new)
            r.git("add", "-A", cwd=wt)
            r.git("commit", "-q", "-m", "after the review", cwd=wt)
            if main:
                r.write(".efficiency/policy.md", main)
            code, _out = submit_critical(r)
            via = (r.entry(br).get("reviewed") or {}).get("via") if code == 0 else "refused"
            r.write(".efficiency/policy.md", main_policy)
            if code == 0:
                os.remove(os.path.join(r.dir, ".git", "efficiency", "queue", "entry-%s.json" % br))
            return via
        wrap, item = ("words that\ngoes", "words\nthat goes"), ("also\n  goes on", "also goes\n  on")
        wider = main_policy.replace('"changes/**"', '"changes/**", "app.txt"')
        kept = {"a paragraph": {"old.md": wrap}, "a list item, in a new file": {"new.md": item},
                "a note reworded": {"changes/n.md": "another\n"}, "a note added": {"changes/m.md": "x\n"},
                "a note removed": {"changes/gone.md": None}}
        got = dict((n, tried(e)) for n, e in kept.items())
        check("a PASS outlives a re-wrapped paragraph and a release note",
              all(v == "review-id" for v in got.values()), got)
        lost = {"a word": {"old.md": ("two lines", "three lines")},
                "frontmatter": {"old.md": ("tools:\n  - a", "tools:\n    - a")},
                "code in a fence": {"old.md": ("  sub: 1", "    sub: 1")},
                "a nested item's indent": {"old.md": ("  - nested", "- nested")},
                "a table's row": {"old.md": ("| a | b |\n|", "| a | b | |")},
                "a critical document re-wrapped": {"core/rules.md": wrap},
                "a critical note": {"changes/core.md": "other\n"},
                "code, beside a note": {"changes/n.md": "another\n", "code.py": "def f():\n\treturn 1\n"},
                "a file nobody saw": {"app.txt": "four\n"},
                "a branch that exempts itself": {".efficiency/policy.md": wider, "app.txt": "four\n"}}
        got = dict((n, tried(e)) for n, e in lost.items())
        got["a pattern added after the PASS"] = tried({"changes/n.md": "another\n", "app.txt": "four\n"}, main=wider)
        check("…and nothing else", all(v == "refused" for v in got.values()), got)

        # The newest verdict counts whichever id it matches, on the way back to the reviewed tip too.
        r.git("reset", "-q", "--hard", t, cwd=wt)
        with open(os.path.join(wt, "changes", "n.md"), "w") as fh:
            fh.write("another\n")
        r.git("commit", "-qam", "reword", cwd=wt)
        r.review(wt, text="No.\n\n**CHANGES REQUESTED**")
        set_at(r, t, 100)
        set_at(r, r.git("rev-parse", br), 200)
        there = submit_critical(r)[0]
        r.git("reset", "-q", "--hard", t, cwd=wt)
        check("a later CHANGES REQUESTED on the reworded change withdraws the PASS on the first",
              there != 0 and submit_critical(r)[0] != 0)
        # A record from a hook that knew no review id.
        path = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", t + ".json")
        for n in os.listdir(os.path.dirname(path)):
            if n.endswith(".json") and n != t + ".json":
                os.remove(os.path.join(os.path.dirname(path), n))
        rec = json.load(open(path))
        rec.pop("review_id")
        json.dump(rec, open(path, "w"))
        check("a record with no review id is good for its own change only", tried({"old.md": wrap}) == "refused")
    finally:
        r.done()
    r = Repo(policy_extra=extra)
    try:
        wt, br = review_lane(r, files={"changes/n.md": "a note\n"})
        r.review(wt)
        with open(os.path.join(wt, "changes", "n.md"), "w") as fh:
            fh.write("another\n")
        r.git("commit", "-qam", "reword", cwd=wt)
        check("a critical lane that is nothing but a note has nothing else to match on", submit_critical(r)[0] != 0)
    finally:
        r.done()


def case_review_id_from_a_subdirectory():
    """Git names the changed files from the top and reads names from where it stands: same-named
    files in the two places made the id of a change hold only one of them."""
    r = Repo(policy_extra='  review_skip: ["changes/**"]\ntiers:\n  critical: ["pkg/src/**"]\n')
    try:
        wt, br = review_lane(r, files={"a.json": "1\n", "pkg/a.json": "1\n", "pkg/src/pay.py": "x = 1\n",
                                       "changes/n.md": "a note\n"})
        sub = os.path.join(wt, "pkg")
        r.review(sub)

        def tried(name, text):
            with open(os.path.join(wt, name), "w") as fh:
                fh.write(text)
            r.git("commit", "-qam", "after", cwd=wt)
            code = subprocess.run([sys.executable, INTEGRATE, "submit", br, "--lane", "k", "--no-run"], cwd=sub,
                                  env=r.env, capture_output=True, text=True).returncode
            r.git("reset", "-q", "--hard", "HEAD^", cwd=wt)
            return code == 0
        code_kept = tried("pkg/src/pay.py", "x = 2\n")
        note_kept = tried("changes/n.md", "another\n")
        check("from a subdirectory too, code is reviewed again and a note is not",
              (code_kept, note_kept) == (False, True), "code kept=%s note kept=%s" % (code_kept, note_kept))
    finally:
        r.done()


def case_review_id_when_a_file_cannot_be_read():
    r = Repo(policy_extra='  review_skip: ["changes/**"]\n')
    try:
        wt, br = review_lane(r, files={"code.py": "x\n", "changes/n.md": "a note\n"})
        with open(os.path.join(wt, "latin.md"), "wb") as fh:
            fh.write(b"perch\xe9\n")
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-qm", "latin", cwd=wt)
        r.review(wt)
        own = submit_critical(r)[0]
        os.remove(os.path.join(r.dir, ".git", "efficiency", "queue", "entry-%s.json" % br))
        with open(os.path.join(wt, "changes", "n.md"), "w") as fh:
            fh.write("another\n")
        r.git("commit", "-qam", "reword", cwd=wt)
        check("a change that cannot be read keeps its PASS on itself, and only there",
              own == 0 and submit_critical(r)[0] != 0)
    finally:
        r.done()


def case_prose_joins_paragraphs_only():
    sys.path.insert(0, HERE)
    import integrate
    f = "`" * 3
    same = [("a b\nc d", "a b c\nd"), ("- a b\n  c", "- a\n  b c"), ("a\nb\n\nc", "a b\n\nc"),
            ("1. a\n   b", "1. a b"), ("> q\n\na\nb", "> q\n\na b"), ("- a\n  - b\n    c", "- a\n  - b c"),
            (f + "\nx\n" + f + "\n\na\nb", f + "\nx\n" + f + "\n\na b"), ("---\nk: 1\n---\n\na\nb", "---\nk: 1\n---\n\na b")]
    differ = [("a  \nb", "a b"), ("a\\\nb", "a\\ b"), ("a\n\nb", "a b"), ("a\n\n    b\n    c", "a\n\n    b c"),
              ("> a\nb\nc", "> a\nb c"), ("a\n# b", "a # b"), ("a\n- b", "a - b"), ("a\n---\nb", "a ---\nb"),
              ("a | b\nc", "a | b c"), ("```\na\nb\n```", "```\na b\n```"), ("- ```\n  a\n  b\n  ```", "- ```\n  a b\n  ```"),
              ("````\n```\na\nb\n````", "````\n```\na b\n````"), ("```\na\nb", "```\na b"), ("<div>\na\nb\n</div>", "<div>\na b\n</div>"),
              ("<pre>\n\na\nb\n</pre>", "<pre>\n\na b\n</pre>"), ("---\na: 1\nb: 2\n---", "---\na: 1 b: 2\n---"),
              ("[x]: http://a\nb", "[x]: http://a b"), ("a b", "a  b"), ("a\n1. b", "a 1. b"),
              # code that looks like a list, a table's rows with no pipe, blocks on an item's own line
              ("x\n\n    - run: x\n      with: y", "x\n\n    - run: x\n    with: y"),
              ("x\n\n    - run: x\n      with: y", "x\n\n    - run: x with: y"),
              ("|a|\n|-|\nc\nd", "|a|\n|-|\nc d"), ("- # h\n  t", "- # h t"), ("- <div>\n  a\n  b", "- <div>\n  a b"),
              ("-     code\n      more", "-     code more"), ("- a\n  - > q\n    r", "- a\n  - > q r"),
              # fences that are not, before one that is; one that its list item ends
              ("%sx%s is a literal\n\n%s\nif a:\n  b\n%s" % (f, f, f, f), "%sx%s is a literal\n\n%s\nif a: b\n%s" % (f, f, f, f)),
              ("x\n\n    %s\n\n%s\nif a:\n  b\n%s" % (f, f, f), "x\n\n    %s\n\n%s\nif a: b\n%s" % (f, f, f)),
              ("- a\n  %s\n  c\nb\n\n%s\nif a:\n  b\n%s" % (f, f, f), "- a\n  %s\n  c\nb\n\n%s\nif a: b\n%s" % (f, f, f)),
              ("a  \r\nb", "a b"), ("a\\\r\nb", "a\\ b"), ("-\ta\n\tb", "-\ta b")]
    bad = [p for p in same if integrate.prose(p[0]) != integrate.prose(p[1])]
    bad += [p for p in differ if integrate.prose(p[0]) == integrate.prose(p[1])]
    check("prose joins the lines of a paragraph and touches nothing whose whitespace means something",
          not bad, bad)


def case_review_refusal_says_why():
    """G-VERDICT-FIRST-LINE: the refusal used to blame an old hook whatever happened,
    while hook.log said the hook ran and read no verdict. Now it says which."""
    r = Repo()
    try:
        wt, br = review_lane(r)
        log = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", "hook.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a") as fh:   # a line from a hook older than the branch field says nothing
            fh.write(json.dumps({"at": 1, "agent_id": "x", "verdict": "", "from": "none"}) + "\n")
        code, out = submit_critical(r)
        check("never reviewed by the current hook: the refusal keeps the old-session explanation",
              code != 0 and "old hook" in out, out)
        r.review(wt, text="The diff meets all six criteria.\n\n## Notes\n- one\n- two")
        row = json.loads(open(log).read().splitlines()[-1])
        check("the hook.log line names the branch and the commit it reviewed",
              row.get("branch") == br and row.get("sha") == r.git("rev-parse", br) and row.get("verdict") == "",
              json.dumps(row))
        code, out = submit_critical(r)
        check("a review with no readable verdict is refused, and the refusal says so, not that the hook is old",
              code != 0 and not r.entry(br) and "no verdict could be read" in out and "old hook" not in out, out)
        consumer = "**Verdict: PASS.** The diff meets all six criteria.\n\n## Criteria\n- met\n- met"
        r.review(wt, text=consumer)
        r.write("more.txt", "m\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "more", cwd=wt)
        code, out = submit_critical(r)
        check("a PASS on an older tip: the refusal says the tip changed",
              code != 0 and "needs a new review" in out and "old hook" not in out, out)
        r.review(wt, text=consumer)
        code, out = submit_critical(r)
        check("the report shape that went unrecorded, a labelled PASS on the first line, is now queued",
              code == 0 and r.entry(br).get("status") == "queued", out)
    finally:
        r.done()
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(r.dir)   # delegated from the main checkout, not the lane's worktree
        code, out = submit_critical(r)
        check("a review run from another branch: the refusal says where to run it",
              code != 0 and "run it from this branch's worktree" in out and "old hook" not in out, out)
        r.git("checkout", "-q", "--detach", cwd=r.dir)
        r.review(r.dir)
        code, out = submit_critical(r)
        check("…and a review run on a detached HEAD is called that", "recorded on a detached HEAD" in out, out)
        # A PASS logged on the tip whose record is missing: the hook failed after logging.
        tip = r.git("rev-parse", br)
        with open(os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", "hook.log"), "a") as fh:
            fh.write(json.dumps({"at": time.time(), "agent_id": "y", "verdict": "PASS", "from": "last",
                                 "branch": br, "sha": tip}) + "\n")
        code, out = submit_critical(r)
        check("a PASS logged with no record: the refusal says the hook recorded nothing, not that it "
              "was withdrawn", code != 0 and "recorded nothing" in out and "withdrawn" not in out, out)
    finally:
        r.done()


def case_review_refused_when_the_patch_changed():
    # indentation only: the same words in a different layout is a different change
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        r.write("code.py", "def f():\n        return 1\n", cwd=wt)
        r.git("commit", "-aq", "-m", "reindent", cwd=wt)
        code, out = submit_critical(r)
        check("an indentation-only change after the PASS is refused", code != 0 and not r.entry(br)
              and "no efficiency:reviewer PASS" in out, out)
    finally:
        r.done()
    # an added commit
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        r.write("more.txt", "m\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "one more", cwd=wt)
        code, out = submit_critical(r)
        check("an added commit after the PASS is refused", code != 0 and not r.entry(br), out)
    finally:
        r.done()
    # a conflict resolved with a different hunk
    r = Repo()
    try:
        wt, br = review_lane(r, files={"app.txt": "one\nTWO\nthree\n"})
        r.review(wt)
        r.write("app.txt", "one\n2\nthree\n")
        r.git("commit", "-aq", "-m", "main changes the same line")
        p = subprocess.run(["git", "rebase", "main"], cwd=wt, env=r.env, capture_output=True, text=True)
        r.write("app.txt", "one\nTWO!\nthree\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        subprocess.run(["git", "rebase", "--continue"], cwd=wt, env=dict(r.env, GIT_EDITOR="true"),
                       capture_output=True, text=True)
        code, out = submit_critical(r)
        check("a rebase whose conflict was resolved with a different hunk is refused",
              "CONFLICT" in p.stdout + p.stderr and code != 0 and not r.entry(br), out)
    finally:
        r.done()
    # a later CHANGES REQUESTED on the same patch withdraws the PASS
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        set_at(r, r.git("rev-parse", br), 1000)
        land_on_main(r, "m1.txt")
        r.git("rebase", "main", cwd=wt)
        r.review(wt, text="A finding.\n\n**CHANGES REQUESTED**")
        set_at(r, r.git("rev-parse", br), 2000)
        land_on_main(r, "m2.txt")
        r.git("rebase", "main", cwd=wt)
        code, out = submit_critical(r)
        check("a later CHANGES REQUESTED on the same patch is not overridden by the earlier PASS",
              code != 0 and not r.entry(br), out)
    finally:
        r.done()
    # the exact tip's PASS, withdrawn by a later CHANGES REQUESTED given to the same patch on a rebased tip
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        t = r.git("rev-parse", br)
        set_at(r, t, 1000)
        land_on_main(r, "m5.txt")
        r.git("rebase", "main", cwd=wt)
        r.review(wt, text="A finding.\n\n**CHANGES REQUESTED**")
        set_at(r, r.git("rev-parse", br), 2000)
        r.git("reset", "-q", "--hard", t, cwd=wt)
        code, out = submit_critical(r)
        check("a PASS on its own tip is withdrawn by a later CHANGES REQUESTED on the same patch",
              code != 0 and not r.entry(br), out)
        check("…and the refusal does not claim the change differs, only that no PASS covers it",
              "no PASS covers the tip's change" in out and "differs" not in out, out)
    finally:
        r.done()
    # the exact tip's PASS, recorded for another base
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        r.git("branch", "develop", "main")
        path = os.path.join(r.dir, ".git", "efficiency", "lanes", "k.json")
        rec = json.load(open(path))
        rec["base"] = "develop"
        json.dump(rec, open(path, "w"))
        code, out = submit_critical(r)
        check("a PASS on the exact tip, recorded for another base, does not count", code != 0 and not r.entry(br), out)
        check("…and the refusal names both bases", "given against main" in out and "onto develop" in out, out)
    finally:
        r.done()
    # the exact tip's PASS, withdrawn by a later verdict on the same patch from another branch
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        t = r.git("rev-parse", br)
        set_at(r, t, 1000)
        wt2 = os.path.join(r.root, "wt2")
        r.git("worktree", "add", "-q", "-b", "copy", wt2, t)
        r.git("commit", "-q", "--amend", "-m", "same patch, other message", cwd=wt2)
        r.review(wt2, text="A finding.\n\n**CHANGES REQUESTED**")
        set_at(r, r.git("rev-parse", "copy"), 2000)
        code, out = submit_critical(r)
        check("a PASS on the exact tip withdrawn from another branch: the refusal says withdrawn, not another base",
              code != 0 and not r.entry(br) and "withdrawn by a later verdict" in out
              and "given against" not in out, out)
    finally:
        r.done()
    # a record made for another base
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        r.git("branch", "develop", "main")
        path = os.path.join(r.dir, ".git", "efficiency", "lanes", "k.json")
        rec = json.load(open(path))
        rec["base"] = "develop"
        json.dump(rec, open(path, "w"))
        land_on_main(r, "m3.txt")
        r.git("rebase", "main", cwd=wt)
        code, out = submit_critical(r)
        check("a PASS recorded against another base does not count", code != 0 and not r.entry(br), out)
    finally:
        r.done()
    # a record made before patch ids existed
    r = Repo()
    try:
        wt, br = review_lane(r)
        r.review(wt)
        t = r.git("rev-parse", br)
        path = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews", t + ".json")
        rec = json.load(open(path))
        rec.pop("patch_id"), rec.pop("base")
        json.dump(rec, open(path, "w"))
        land_on_main(r, "m4.txt")
        r.git("rebase", "main", cwd=wt)
        code, out = submit_critical(r)
        check("an old-format record (no patch id) is not accepted for a rebased tip", code != 0 and not r.entry(br), out)
        r.git("reset", "-q", "--hard", t, cwd=wt)
        code, out = submit_critical(r)
        check("…but still for its own commit", code == 0 and r.entry(br).get("status") == "queued"
              and not (r.entry(br).get("reviewed") or {}).get("via"), out)
    finally:
        r.done()



def _landed(r, name, files=None):
    """A session's branch that has landed in the base, which has since moved on."""
    wt = r.lane(name, files or {name + ".txt": name + "\n"})
    r.git("merge", "-q", "--ff-only", "worktree-" + name)
    r.write("after-" + name + ".txt", "n\n")
    r.git("add", "-A")
    r.git("commit", "-q", "-m", "base moves on after " + name)
    return wt


def _lock(r, wt, reason=None):
    r.git("worktree", "lock", *(["--reason", reason] if reason is not None else []), wt)


def _locked(r, wt):
    out, path = r.git("worktree", "list", "--porcelain"), None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = os.path.realpath(line[9:])
        elif line.startswith("locked") and path == os.path.realpath(wt):
            return True
    return False


def _lstart(pid):
    p = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                       env=dict(os.environ, LC_ALL="C", TZ="UTC"))
    return " ".join(p.stdout.split())


def _claude_reason(pid, start):
    return "claude session x (pid %d start %s)" % (pid, start)


def _dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


def _until(fn, secs):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.2)
    return bool(fn())


def _hook(r, event, payload, env=None, raw=None, cwd=None):
    p = subprocess.run([sys.executable, INTEGRATE, "--hook", event], cwd=cwd or r.dir, env=env or r.env,
                       input=raw if raw is not None else json.dumps(payload), capture_output=True,
                       text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def _prune_log(r):
    try:
        with open(os.path.join(r.dir, ".git", "efficiency", "queue", "prune.log")) as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]
    except (OSError, ValueError):
        return []


def case_prune_lifts_only_a_dead_claude_lock():
    """A worktree Claude Code locked is removed only when its lock is a dead session's and every
    other piece of evidence has already passed; any other lock, or a live session's, keeps it."""
    r = Repo()
    live = subprocess.Popen(["sleep", "60"], cwd="/")
    sitter = None
    try:
        a = _landed(r, "a")
        _lock(r, a, _claude_reason(_dead_pid(), "Mon Dec 14 16:10:56 2026"))
        code, out = r.q("prune")
        check("a landed worktree whose Claude lock names a dead pid is unlocked and removed, with its branch",
              not os.path.isdir(a) and not r.git("branch", "--list", "worktree-a"), out)

        b = _landed(r, "b")
        _lock(r, b, _claude_reason(live.pid, _lstart(live.pid)))
        code, out = r.q("prune")
        check("a Claude lock whose pid runs, started when the lock says, is kept and stays locked",
              os.path.isdir(b) and _locked(r, b), out)

        c = _landed(r, "c")
        _lock(r, c, _claude_reason(live.pid, "Mon Jan  1 00:00:00 2001"))
        r.git("worktree", "unlock", b)
        code, out = r.q("prune")
        check("a pid that runs but started at another time (reused) is a stale lock: removed",
              not os.path.isdir(c) and not r.git("branch", "--list", "worktree-c"), out)
        check("…the one before it, now unlocked, goes too", not os.path.isdir(b), out)

        d1, d2 = _landed(r, "foreign"), _landed(r, "bare")
        _lock(r, d1, "mine")
        _lock(r, d2)
        code, out = r.q("prune")
        check("a lock that is not Claude Code's, with a reason or bare, is never lifted",
              os.path.isdir(d1) and os.path.isdir(d2) and _locked(r, d1) and _locked(r, d2), out)

        # `ps` unreadable (not on PATH): a live pid whose start cannot be checked keeps its lock,
        # even with a start that would read as reused.
        e = _landed(r, "unread")
        _lock(r, e, _claude_reason(live.pid, "Mon Jan  1 00:00:00 2001"))
        nops = os.path.join(r.dir, ".git", "nops-bin")
        os.makedirs(nops, exist_ok=True)
        for tool in ("git", "lsof"):
            found = shutil.which(tool)
            if found and not os.path.exists(os.path.join(nops, tool)):
                os.symlink(found, os.path.join(nops, tool))
        saved = r.env.get("PATH", "")
        r.env["PATH"] = nops
        try:
            code, out = r.q("prune")
        finally:
            r.env["PATH"] = saved
        check("a live pid whose start ps cannot read is never taken for stale: kept and still locked",
              os.path.isdir(e) and _locked(r, e), out)
        r.git("worktree", "unlock", e)

        stale = _claude_reason(_dead_pid(), "x")
        dirty = _landed(r, "dirty")
        r.write("scratch.txt", "not committed\n", cwd=dirty)
        unmerged = r.lane("unmerged", {"unmerged.txt": "u\n"})
        busy = _landed(r, "busy")
        sitter = subprocess.Popen(["sleep", "60"], cwd=busy)
        for wt in (dirty, unmerged, busy):
            _lock(r, wt, stale)
        code, out = r.q("prune")
        check("a stale Claude lock does not release a dirty, unmerged or occupied worktree: kept and still locked",
              all(os.path.isdir(w) and _locked(r, w) for w in (dirty, unmerged, busy)), out)
    finally:
        live.kill()
        live.wait()
        if sitter:
            sitter.kill()
            sitter.wait()
        r.done()


def case_exit_worktree_hook_prunes():
    """PostToolUse ExitWorktree with action keep starts a detached prune; nothing else does."""
    r = Repo()
    try:
        wt = _landed(r, "x")
        _lock(r, wt, _claude_reason(_dead_pid(), "x"))
        code, out = _hook(r, "exit-worktree", {"tool_input": {"action": "discard"}, "cwd": r.dir})
        time.sleep(2)
        check("an unknown or missing action does nothing", code == 0 and out == "" and os.path.isdir(wt), out)
        code, out = _hook(r, "exit-worktree", {"cwd": r.dir})
        time.sleep(1)
        check("…nor does no action at all", code == 0 and out == "" and os.path.isdir(wt), out)
        code, out = _hook(r, "exit-worktree", {"tool_input": {"action": "keep"}, "cwd": r.dir})
        check("action keep exits 0 and prints nothing", code == 0 and out == "", out)
        # All of it, then look: the directory goes first, the branch and the log line after it, and a
        # check between two of them failed deliveries for nothing (G-EXIT-PRUNE-QUEUE-FLAKE).
        gone = lambda: (not os.path.isdir(wt), not r.git("branch", "--list", "worktree-x"), bool(_prune_log(r)))
        check("…and the landed worktree is removed by itself", _until(lambda: all(gone()), 60),
              "(directory gone, branch gone, logged) = %s" % (gone(),))
        check("…and one line in prune.log says so",
              any("worktree-x" in e.get("removed", []) for e in _prune_log(r)), _prune_log(r))

        other = _landed(r, "y")
        os.remove(os.path.join(r.dir, ".efficiency", "policy.md"))
        code, out = _hook(r, "exit-worktree", {"tool_input": {"action": "keep"}, "cwd": r.dir})
        time.sleep(3)
        check("a project that has not adopted the framework is never swept",
              code == 0 and out == "" and os.path.isdir(other), out)
    finally:
        r.done()


def case_session_end_hook_waits_for_the_session():
    """At SessionEnd claude is still inside: the worker waits until nobody is, up to a deadline."""
    r = Repo()
    kids = []
    def sitter(wt):
        k = subprocess.Popen(["sleep", "60"], cwd=wt)
        kids.append(k)
        _lock(r, wt, _claude_reason(k.pid, _lstart(k.pid)))
        return k
    try:
        # Generous: under the full gate lsof alone can take seconds a poll
        r.env["EFFICIENCY_PRUNE_WAIT"] = "60"
        wt = _landed(r, "s")
        k = sitter(wt)
        # Claude Code runs the hook with its cwd in the worktree (§ 45): a worker that kept it
        # would occupy its own target and wait out the deadline.
        code, out = _hook(r, "session-end", {"cwd": wt}, cwd=wt)
        time.sleep(3)
        check("session-end exits 0, prints nothing, and the worktree stays while the session lives",
              code == 0 and out == "" and os.path.isdir(wt) and _locked(r, wt), out)
        k.kill()
        k.wait()
        check("…and once it is gone (its lock now stale) the worktree and its branch are removed",
              _until(lambda: not os.path.isdir(wt) and not r.git("branch", "--list", "worktree-s"), 55),
              "directory there: %s, branch: %r, log: %s" % (
                  os.path.isdir(wt), r.git("branch", "--list", "worktree-s"), _prune_log(r)))

        r.env["EFFICIENCY_PRUNE_WAIT"] = "2"
        wt2 = _landed(r, "t")
        k = sitter(wt2)
        code, out = _hook(r, "session-end", {"cwd": wt2})
        check("a session that outlives the deadline leaves its worktree, and prune.log says why",
              _until(lambda: any(e.get("target") == os.path.realpath(wt2) for e in _prune_log(r)), 12)
              and os.path.isdir(wt2) and _locked(r, wt2)
              and [e for e in _prune_log(r) if e["target"] == os.path.realpath(wt2)][-1]["kept"] == "timeout",
              _prune_log(r))

        # SessionEnd fired three times for one live session: one waiter, one line, not three.
        r.env["EFFICIENCY_PRUNE_WAIT"] = "3"
        wt3 = _landed(r, "u")
        sitter(wt3)
        for _ in range(3):
            _hook(r, "session-end", {"cwd": wt3})
        mine = lambda: [e for e in _prune_log(r) if e.get("target") == os.path.realpath(wt3)]
        _until(mine, 15)
        time.sleep(4)   # long enough for a second waiter, had one started, to time out too
        check("repeated SessionEnd for one worktree runs one waiter, not one per fire",
              len(mine()) == 1 and mine()[0]["kept"] == "timeout", mine())
        qd = os.path.join(r.dir, ".git", "efficiency", "queue")
        check("…and its claim is gone once it is done",
              not [n for n in os.listdir(qd) if n.startswith("prune-wait-")], os.listdir(qd))
    finally:
        for k in kids:
            k.kill()
            k.wait()
        r.done()


def case_prune_worker_gives_up_when_the_queue_is_busy():
    """The worker takes the queue lock like any runner; a live holder for the whole deadline
    means it removes nothing and leaves."""
    r = Repo()
    holder = subprocess.Popen(["sleep", "60"], cwd="/")
    try:
        wt = _landed(r, "q")
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "lock"), "w") as fh:
            json.dump({"pid": holder.pid, "host": socket.gethostname(), "since": time.time(),
                       "entry": "x"}, fh)
        r.env["EFFICIENCY_PRUNE_WAIT"] = "2"
        t0 = time.time()
        code, out = r.q("prune", "--after-session", "")
        check("a queue held for the whole deadline: nothing removed, the worker exits 0 and logs it",
              code == 0 and os.path.isdir(wt) and time.time() - t0 < 30
              and _prune_log(r) and _prune_log(r)[-1]["kept"] == "queue busy"
              and os.path.exists(os.path.join(d, "lock")), out)
    finally:
        holder.kill()
        holder.wait()
        r.done()


def case_prune_ignores_caffeinate():
    """Claude Code leaves its own `caffeinate -i -t 300` in the worktree a session has just left
    (§ 45): it holds no work, so it does not keep the worktree. Any other process still does."""
    real = shutil.which("caffeinate")
    if not real:   # macOS only, as Claude Code's own; lsof names the real binary, so no stand-in will do
        return
    r = Repo()
    kids = []
    try:
        wt = _landed(r, "awake")
        kids.append(subprocess.Popen([real, "-i", "-t", "60"], cwd=wt))
        other = _landed(r, "working")
        kids.append(subprocess.Popen(["sleep", "60"], cwd=other))
        time.sleep(0.5)
        check("(control) caffeinate is running, inside the worktree", kids[0].poll() is None)
        code, out = r.q("prune")
        check("a worktree whose only occupant is caffeinate is removed, with its branch",
              not os.path.isdir(wt) and not r.git("branch", "--list", "worktree-awake"), out)
        check("…while one with any other process inside is kept", os.path.isdir(other), out)
    finally:
        for k in kids:
            k.kill()
            k.wait()
        r.done()


def case_prune_hooks_survive_garbage():
    r = Repo()
    try:
        for ev in ("exit-worktree", "session-end"):
            for raw in ("{not json", "", "[]", '{"cwd": 5, "tool_input": 3}'):
                code, out = _hook(r, ev, None, raw=raw)
                check("%s: input %r is ignored without a word" % (ev, raw), code == 0 and out == "", out)
    finally:
        r.done()



# ── in place ─────────────────────────────────────────────────────────────────

SKIP_POLICY = '  gate_skip: ["notes/**"]\n'


class InPlace:
    """A Repo with a fake ~/.claude/sessions, and lanes/integrate imported in-process for the
    decision; delivery always runs as the real subprocess."""

    def __init__(self, extra="", gate="test ! -f red.txt"):
        self.r = Repo(policy_extra=SKIP_POLICY + extra, gate=gate)
        self.sessions = os.path.join(self.r.root, "sessions")
        os.makedirs(self.sessions)
        self.r.env["EFFICIENCY_SESSIONS_DIR"] = self.sessions
        self._old = os.environ.get("EFFICIENCY_SESSIONS_DIR")
        os.environ["EFFICIENCY_SESSIONS_DIR"] = self.sessions
        sys.path.insert(0, HERE)
        import lanes
        self.lanes = lanes
        self._alone = getattr(lanes, "alone_in_checkout", None)

    def session(self, sid, alive=True):
        if alive:
            pid = os.getpid()
        else:
            p = subprocess.Popen(["true"])
            p.wait()
            pid = p.pid
        with open(os.path.join(self.sessions, "%s.json" % sid), "w") as fh:
            json.dump({"pid": pid, "sessionId": sid, "cwd": self.r.dir, "kind": "interactive"}, fh)

    def alone(self, value):
        if value is None:
            if self._alone:
                self.lanes.alone_in_checkout = self._alone
            elif hasattr(self.lanes, "alone_in_checkout"):
                del self.lanes.alone_in_checkout
        else:
            self.lanes.alone_in_checkout = lambda main, session: value

    def allow(self, sid, files, action="edit"):
        return self.lanes.in_place_allowed(self.r.dir, sid, files, action=action)

    def edit(self, rel, text):
        self.r.write(rel, text)

    def deliver(self, sid, *extra):
        env = dict(self.r.env, CLAUDE_CODE_SESSION_ID=sid)
        p = subprocess.run([sys.executable, INTEGRATE, "deliver-inplace", "--session", sid] + list(extra),
                           cwd=self.r.dir, env=env, capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout + p.stderr

    def registry(self, sid):
        return self.lanes.read(self.lanes.inplace_registry(self.r.dir, sid)) or {}

    def remote_files(self):
        return subprocess.run(["git", "--git-dir", self.r.remote, "ls-tree", "-r", "--name-only", "main"],
                              capture_output=True, text=True).stdout.split()

    def done(self):
        self.alone(None)
        if self._old is None:
            os.environ.pop("EFFICIENCY_SESSIONS_DIR", None)
        else:
            os.environ["EFFICIENCY_SESSIONS_DIR"] = self._old
        self.r.done()


def case_in_place_decision():
    t = InPlace(extra="", gate="test ! -f red.txt")
    try:
        r = t.r
        t.session("s1")
        t.session("s2")
        t.alone(False)
        with open(os.path.join(r.dir, ".efficiency", "policy.md")) as fh:
            policy = fh.read()
        with open(os.path.join(r.dir, ".efficiency", "policy.md"), "w") as fh:
            fh.write(policy.replace("queue:\n", "tiers:\n  critical:\n    - \"core/**\"\n  sensitive: [\"notes/secret.md\"]\nqueue:\n", 1))
        r.git("commit", "-qam", "tiers")
        ok, why = t.allow("s1", ["core/x.py"])
        check("in place: a critical file is refused, and nothing is registered",
              not ok and "critical" in why and not t.registry("s1"), why)
        check("…and a session holding nothing in place is not told to deliver first",
              "deliver what you have" not in why, why)
        ok, why = t.allow("s1", ["notes/secret.md"])
        check("…a sensitive file too, even inside gate_skip", not ok and "sensitive" in why, why)

        ok, why = t.allow("s1", ["notes/a.md"])
        check("not alone, every file in gate_skip, a clean checkout: granted and registered",
              ok and t.lanes.inplace_files(r.dir, "s1") == ["notes/a.md"], why)
        ok, why = t.allow("s1", ["src/README.md"])
        check("…a file outside gate_skip is refused", not ok and "gate_skip" in why, why)
        t.edit("notes/a.md", "mine\n")
        t.edit("stray.txt", "someone else's\n")
        ok, why = t.allow("s1", ["notes/b.md"])
        check("…a gate_skip file is refused while another change is in the checkout",
              not ok and "stray.txt" in why, why)
        ok, why = t.allow("s1", ["notes/a.md"])
        check("…but a file already registered stays granted", ok and "already" in why, why)
        os.remove(os.path.join(r.dir, "stray.txt"))
        ok, why = t.allow("s1", ["core/y.py"])
        check("a session holding files in place is told to deliver them before moving to a worktree",
              not ok and "critical" in why and "deliver what you have" in why and "EnterWorktree" in why, why)
        t.edit("stray.txt", "someone else's\n")
        ok, why = t.allow("s1", ["notes/z.md"])
        check("…on every refusal, here other changes in the checkout",
              not ok and "stray.txt" in why and "deliver what you have" in why, why)
        os.remove(os.path.join(r.dir, "stray.txt"))
        ok, why = t.allow("s2", ["notes/a.md"])
        check("a file in another live session's registry is refused",
              not ok and "another session" in why, why)
        ok, why = t.allow("s1", ["notes/a.md"], action="commit")
        check("a `git commit` in place is refused with the command that commits only one's own files",
              not ok and "lanes.py integrate --wait" in why, why)

        t.alone(True)
        ok, why = t.allow("s2", ["src/app.py"])
        check("alone in the checkout: any non-tiered file is granted", ok and "alone" in why, why)
        os.makedirs(os.path.join(r.dir, ".git", "efficiency", "lanes"), exist_ok=True)
        with open(os.path.join(r.dir, ".git", "efficiency", "lanes", "l.json"), "w") as fh:
            json.dump({"name": "l", "status": "open", "branch": "worktree-l"}, fh)
        ok, why = t.allow("s2", ["src/other.py"])
        check("…but not while a lane is open: the queue merges into this checkout",
              not ok, why)
        os.remove(os.path.join(r.dir, ".git", "efficiency", "lanes", "l.json"))

        t.session("dead", alive=False)
        reg = t.lanes.inplace_registry(r.dir, "dead")
        t.lanes.write(reg, {"session": "dead", "files": {"src/left.py": {"since": 1, "by": "alone"}}})
        ok, why = t.allow("s2", ["src/left.py"])
        check("a file a dead session left is adopted by a session alone in the checkout",
              ok and "src/left.py" in t.lanes.inplace_files(r.dir, "s2")
              and "src/left.py" not in t.lanes.inplace_files(r.dir, "dead"), why)

        lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w") as fh:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "entry": "worktree-x"}, fh)
        ok, why = t.allow("s1", ["notes/c.md"])
        check("refused while a queue runner holds the lock", not ok and "merging" in why, why)
        with open(lock, "w") as fh:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "entry": "inplace-x", "inplace": True}, fh)
        ok, why = t.allow("s1", ["notes/a.md"])
        check("…but not while an in-place delivery holds it", ok, why)
        os.remove(lock)
    finally:
        t.done()
    t = InPlace(extra='  queue_stamp: "true"\n')
    try:
        t.session("s1")
        t.alone(True)
        ok, why = t.allow("s1", ["notes/a.md"])
        check("refused when the queue stamps what lands", not ok and "stamp" in why, why)
    finally:
        t.done()


def case_in_place_delivery():
    t = InPlace(gate="test ! -f red.txt")
    try:
        r = t.r
        t.session("s1")
        t.alone(True)
        check("setup: granted", t.allow("s1", ["src/a.txt", "gone.txt"])[0] and t.allow("s1", ["app.txt"])[0])
        t.edit("src/a.txt", "a\n")
        t.edit("app.txt", "one\ntwo\nthree\nfour\n")
        t.edit("other.txt", "not mine\n")
        r.git("add", "other.txt")
        t.edit("unstaged-other.txt", "not mine either\n")
        code, out = t.deliver("s1")
        head = r.git("log", "-1", "--format=%B", "main")
        check("delivery commits exactly the registry's dirty files, signed with the session",
              code == 0 and sorted(r.git("show", "--name-only", "--format=", "main").split())
              == ["app.txt", "src/a.txt"] and "Claude-Session: s1" in head, out + head)
        check("…pushes them", "src/a.txt" in t.remote_files(), out)
        st = r.git("status", "--porcelain")
        check("…and leaves the other session's staged and unstaged changes exactly as they were",
              "A  other.txt" in st and "?? unstaged-other.txt" in st and "app.txt" not in st, st)
        check("…and the registry is gone once its files are clean", not t.registry("s1"), json.dumps(t.registry("s1")))
        check("…and the gate ran (src/ is not in gate_skip)",
              not r.entry("inplace-s1").get("steps", {}).get("gate", {}).get("detail"),
              json.dumps(r.entry("inplace-s1")))
        r.git("reset", "-q")
        os.remove(os.path.join(r.dir, "other.txt"))
        os.remove(os.path.join(r.dir, "unstaged-other.txt"))

        t.allow("s1", ["red.txt"])
        t.edit("red.txt", "x\n")
        before = r.git("rev-parse", "main")
        code, out = t.deliver("s1")
        check("a red gate leaves the base and the remote where they were, and the file dirty",
              code == 1 and r.git("rev-parse", "main") == before and "red.txt" not in t.remote_files()
              and "?? red.txt" in r.git("status", "--porcelain"), out)
        check("…and the attempt is counted on the registry", t.registry("s1").get("attempts") == 1,
              json.dumps(t.registry("s1")))
        code, out = t.deliver("s1", "--auto")
        check("an automatic delivery does not run the gate again on exactly what failed",
              code == 1 and t.registry("s1").get("attempts") == 1 and "gate" not in out, out)
        reg = t.registry("s1")
        reg["attempts"] = 3
        t.lanes.write(t.lanes.inplace_registry(r.dir, "s1"), reg)
        t.edit("red.txt", "changed\n")
        code, out = t.deliver("s1", "--auto")
        check("…nor past queue.fix_retries + 1 attempts, even on new content",
              code == 1 and t.registry("s1").get("attempts") == 3, out)
        code, out = t.deliver("s1")
        check("…while a delivery asked for by hand still tries", t.registry("s1").get("attempts") == 4, out)
        os.remove(os.path.join(r.dir, "red.txt"))
        code, out = t.deliver("s1")
        check("a registered file that is clean again is not committed, and the registry goes",
              code == 0 and not t.registry("s1") and r.git("rev-parse", "main") == before, out)
    finally:
        t.done()


def case_in_place_gate_skip_and_remote():
    t = InPlace(gate="false")
    try:
        r = t.r
        t.session("s1")
        t.alone(False)
        t.allow("s1", ["notes/n.md"])
        t.edit("notes/n.md", "n\n")
        code, out = t.deliver("s1")
        check("a delivery wholly in gate_skip lands without the gate (here `false`)",
              code == 0 and "notes/n.md" in t.remote_files() and "gate: skipped" in out, out)

        # The remote moved: the base catches up first, and the commit lands on top.
        other = os.path.join(r.root, "other")
        subprocess.run(["git", "clone", "-q", r.remote, other], env=r.env, check=True)
        r.write("theirs.txt", "t\n", cwd=other)
        r.git("add", "-A", cwd=other)
        r.git("commit", "-q", "-m", "theirs", cwd=other)
        r.git("push", "-q", "origin", "main", cwd=other)
        t.allow("s1", ["notes/m.md"])
        t.edit("notes/m.md", "m\n")
        code, out = t.deliver("s1")
        check("the remote moved: the base catches up, and the in-place commit lands on top",
              code == 0 and "theirs.txt" in t.remote_files() and "notes/m.md" in t.remote_files()
              and r.git("log", "-1", "--format=%s", "main~1") == "theirs", out)

        # The remote changed a file being edited here: nothing is touched.
        r.git("pull", "-q", cwd=other)
        r.write("notes/m.md", "remote edit\n", cwd=other)
        r.git("commit", "-qam", "remote edit", cwd=other)
        r.git("push", "-q", "origin", "main", cwd=other)
        t.allow("s1", ["notes/m.md"])
        t.edit("notes/m.md", "local edit\n")
        before = r.git("rev-parse", "main")
        code, out = t.deliver("s1")
        check("the remote changed a file edited here: refused, counted, nothing local changed",
              code == 1 and r.git("rev-parse", "main") == before
              and open(os.path.join(r.dir, "notes/m.md")).read() == "local edit\n"
              and t.registry("s1").get("attempts") == 1, out)
    finally:
        t.done()


def case_in_place_push_refused_and_resume():
    t = InPlace(gate="true")
    try:
        r = t.r
        t.session("s1")
        t.alone(True)
        hook = os.path.join(r.remote, "hooks", "pre-receive")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        t.allow("s1", ["src/p.txt"])
        t.edit("src/p.txt", "p\n")
        before = r.git("rev-parse", "main")
        code, out = t.deliver("s1")
        check("a refused push puts the base back, the file dirty again, the index level",
              code == 1 and r.git("rev-parse", "main") == before
              and r.git("status", "--porcelain", "-uall").strip() == "?? src/p.txt",
              out + r.git("status", "--porcelain", "-uall"))
        os.remove(hook)

        # Killed between moving the base and levelling the index: the next delivery finishes it.
        tree, _ = __import__("integrate").inplace_snapshot(r.dir, ["src/p.txt"])
        c = subprocess.run(["git", "commit-tree", tree, "-p", before, "-m", "half"], cwd=r.dir,
                           capture_output=True, text=True).stdout.strip()
        r.git("update-ref", "refs/heads/main", c, before)
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        e = r.entry("inplace-s1")
        e.update(step="advancing", c=c, old=before, files=["src/p.txt"])
        with open(os.path.join(d, "entry-inplace-s1.json"), "w") as fh:
            json.dump(e, fh)
        code, out = t.deliver("s1")
        check("a delivery killed after moving the base is finished: index levelled, pushed",
              code == 0 and r.git("status", "--porcelain").strip() == "" and "src/p.txt" in t.remote_files()
              and r.git("rev-parse", "main") == c, out + r.git("log", "--oneline", "-3", "main"))
    finally:
        t.done()


def case_in_place_stop_hook_and_integrate():
    t = InPlace(gate="true")
    try:
        r = t.r
        t.session("s1")
        t.alone(False)

        def stop(payload):
            return subprocess.run([sys.executable, INTEGRATE, "--hook", "stop"], cwd=r.dir, env=r.env,
                                  input=payload, capture_output=True, text=True, timeout=30)

        shim = os.path.join(r.root, "shim")
        os.makedirs(shim)
        log = os.path.join(r.root, "git-calls")
        with open(os.path.join(shim, "git"), "w") as fh:
            fh.write("#!/bin/sh\necho x >> %s\nexec %s \"$@\"\n" % (log, shutil.which("git")))
        os.chmod(os.path.join(shim, "git"), 0o755)
        p = subprocess.run([sys.executable, INTEGRATE, "--hook", "stop"], cwd=r.dir, capture_output=True,
                           text=True, input=json.dumps({"session_id": "nobody", "cwd": r.dir}),
                           env=dict(r.env, PATH=shim + os.pathsep + r.env["PATH"]), timeout=30)
        check("Stop with no registry: exit 0, no output, no git call",
              p.returncode == 0 and not p.stdout.strip() and not os.path.exists(log), p.stdout + p.stderr)
        for bad in ("not json", json.dumps({"session_id": "s1", "cwd": "/nonexistent"})):
            p = stop(bad)
            check("Stop never fails for its own defects (%s)" % bad[:12], p.returncode == 0 and not p.stdout.strip(),
                  p.stdout + p.stderr)

        t.allow("s1", ["notes/s.md"])
        t.edit("notes/s.md", "s\n")
        p = stop(json.dumps({"session_id": "s1", "cwd": r.dir}))
        landed = False
        # Landed is the push seen AND the registry settled: the delivery drops it after the push, and
        # the next `allow` written in between went with it (the case then failed once in a while).
        for _ in range(240):
            if "notes/s.md" in t.remote_files() and not t.registry("s1"):
                landed = True
                break
            time.sleep(0.5)
        check("Stop with a registry starts the delivery detached, prints no decision, and the work lands",
              p.returncode == 0 and "decision" not in p.stdout and landed, p.stdout + p.stderr)

        with open(os.path.join(r.dir, ".efficiency", "run.md"), "w") as fh:
            fh.write("---\nstatus: active\n---\n\n## Tasks\n\n- [ ] t1 one\n")
        t.allow("s1", ["notes/r.md"])
        t.edit("notes/r.md", "r\n")
        stop(json.dumps({"session_id": "s1", "cwd": r.dir}))
        time.sleep(3)
        check("…but not while a run is active with tasks open: the autopilot continues the turn",
              "notes/r.md" not in t.remote_files() and t.registry("s1"), "")
        os.remove(os.path.join(r.dir, ".efficiency", "run.md"))

        env = dict(r.env, CLAUDE_CODE_SESSION_ID="s1")
        p = subprocess.run([sys.executable, LANES, "integrate", "--wait", "-m", "docs: a note"], cwd=r.dir,
                           env=env, capture_output=True, text=True, timeout=300)
        check("`lanes.py integrate --wait` in the main checkout delivers the session's in-place work",
              p.returncode == 0 and "notes/r.md" in t.remote_files()
              and r.git("log", "-1", "--format=%s", "main") == "docs: a note", p.stdout + p.stderr)
        p = subprocess.run([sys.executable, LANES, "integrate", "--wait"], cwd=r.dir,
                           env=dict(r.env, CLAUDE_CODE_SESSION_ID="nobody"), capture_output=True, text=True)
        check("…and with no in-place work it still refuses in the main checkout",
              p.returncode != 0 and "main checkout" in p.stdout + p.stderr, p.stdout + p.stderr)
    finally:
        t.done()


def case_in_place_names_the_owner_of_a_pause():
    t = InPlace()
    try:
        r = t.r
        t.session("s1")
        t.session("gone", alive=False)
        t.alone(True)
        t.allow("s1", ["src/x.txt"])
        t.edit("src/x.txt", "x\n")
        t.lanes.write(t.lanes.inplace_registry(r.dir, "gone"), {"session": "gone", "files": {"y.txt": {}}})
        t.edit("y.txt", "y\n")
        r.lane("a", {"a.txt": "a\n"})
        run_one(r, "worktree-a")
        detail = r.entry("worktree-a").get("detail", "")
        check("a queue paused on in-place dirt names its live owner and its dead one",
              "in-place work of session s1" in detail and "left in place by session gone" in detail, detail)
    finally:
        t.done()



def case_in_place_entries_are_not_the_runners():
    t = InPlace()
    try:
        r = t.r
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        os.makedirs(d, exist_ok=True)
        entry = {"branch": "inplace-s9", "kind": "inplace", "session": "s9", "base": "main",
                 "status": "queued", "submitted": time.time(), "steps": {}}
        with open(os.path.join(d, "entry-inplace-s9.json"), "w") as fh:
            json.dump(entry, fh)
        r.q("run")
        e = r.entry("inplace-s9")
        check("a queue runner never takes an in-place entry as a branch to integrate",
              e.get("status") == "queued" and not e.get("steps"), json.dumps(e))
    finally:
        t.done()


def case_in_place_after_step_freezes_and_thaws():
    t = InPlace(extra='after:\n  - when: integrate\n    run: "test -f ../ok.flag"\n', gate="true")
    try:
        r = t.r
        t.session("s1")
        t.alone(False)
        t.allow("s1", ["notes/f.md"])
        t.edit("notes/f.md", "f\n")
        code, out = t.deliver("s1")
        check("an `after:` step failing after an in-place delivery freezes the queue; the work stays landed",
              code == 1 and r.frozen() and "notes/f.md" in t.remote_files(), out)
        open(os.path.join(r.root, "ok.flag"), "w").close()
        code, out = r.q("thaw", "--retry")
        check("…and `thaw --retry` runs the push and its steps again, and unfreezes",
              code == 0 and not r.frozen() and r.entry("inplace-s1").get("status") == "done", out)
    finally:
        t.done()



def case_in_place_review_findings():
    # A registered name is a file name, never a pattern: `src/[1].txt` must not take `src/1.txt`.
    t = InPlace(gate="true")
    try:
        r = t.r
        t.session("s1")
        t.alone(True)
        check("setup: a bracketed name is granted", t.allow("s1", ["src/[1].txt"])[0])
        t.edit("src/[1].txt", "mine\n")
        t.edit("src/1.txt", "someone else's\n")
        r.git("add", "src/1.txt")   # staged by its owner: a glob reset would unstage it
        code, out = t.deliver("s1")
        committed = r.git("show", "--name-only", "--format=", "main").split()
        check("a registered name with glob characters commits only that file, not what it would match",
              code == 0 and committed == ["src/[1].txt"]
              and "A  src/1.txt" in r.git("status", "--porcelain", "-uall"), out + " ".join(committed))
        r.git("rm", "-q", "--cached", "src/1.txt")
        os.remove(os.path.join(r.dir, "src/1.txt"))

        # An in-place entry left `running` by a killed delivery is not a branch being integrated.
        d = os.path.join(r.dir, ".git", "efficiency", "queue")
        with open(os.path.join(d, "entry-inplace-zz.json"), "w") as fh:
            json.dump({"branch": "inplace-zz", "kind": "inplace", "session": "zz", "status": "running",
                       "submitted": time.time(), "steps": {}}, fh)
        ok, why = t.allow("s1", ["src/new.txt"])
        check("a stale in-place entry does not cost every session the `alone` grant", ok, why)
        os.remove(os.path.join(d, "entry-inplace-zz.json"))
    finally:
        t.done()

    # The base moves while the in-place commit is being gated: it is never overwritten.
    t = InPlace(gate="")
    try:
        r = t.r
        t.session("s1")
        t.alone(True)
        script = os.path.join(r.root, "move-base.sh")
        with open(script, "w") as fh:
            fh.write('cd "%s" && git update-ref refs/heads/main '
                     '"$(git commit-tree "HEAD^{tree}" -p HEAD -m moved-meanwhile)"\n' % r.dir)
        with open(os.path.join(r.dir, ".efficiency", "policy.md")) as fh:
            text = fh.read()
        with open(os.path.join(r.dir, ".efficiency", "policy.md"), "w") as fh:
            fh.write(text.replace('queue_gate: ""', 'queue_gate: "sh %s"' % script, 1))
        r.git("commit", "-qam", "a gate that moves the base")
        r.git("push", "-q", "origin", "main")
        t.allow("s1", ["src/c.txt"])
        t.edit("src/c.txt", "c\n")
        code, out = t.deliver("s1")
        check("the base moved during the gate: the delivery stops and overwrites nothing",
              code == 1 and r.git("log", "-1", "--format=%s", "main") == "moved-meanwhile"
              and "?? src/c.txt" in r.git("status", "--porcelain", "-uall")
              and t.registry("s1").get("attempts") == 1, out + r.git("log", "--oneline", "-3", "main"))
    finally:
        t.done()

    # thaw --retry of an in-place entry takes the integration lock like any push.
    t = InPlace(extra='  exclusive_wait: 1\nafter:\n  - when: integrate\n    run: "test -f ../ok.flag"\n', gate="true")
    try:
        r = t.r
        t.session("s1")
        t.alone(False)
        t.allow("s1", ["notes/f.md"])
        t.edit("notes/f.md", "f\n")
        t.deliver("s1")
        open(os.path.join(r.root, "ok.flag"), "w").close()
        lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
        with open(lock, "w") as fh:
            json.dump({"pid": os.getpid(), "host": socket.gethostname(), "entry": "worktree-x"}, fh)
        code, out = r.q("thaw", "--retry")
        check("thaw --retry of an in-place entry waits for the lock, and stays frozen while it is held",
              code != 0 and r.frozen() and r.entry("inplace-s1").get("status") == "frozen", out)
        os.remove(lock)
    finally:
        t.done()


# ── an entry whose branch and worktree were both removed ─────────────────────

def _sline(r):
    """The status line as a session sees it, from the project's own copy of the scripts."""
    for name in ("statusline.py", "integrate.py", "lanes.py", "ship.py", "activity.py"):
        shutil.copy(os.path.join(HERE, name), os.path.join(r.dir, ".efficiency", name))
    env = dict(r.env, CLAUDE_PROJECT_DIR=r.dir, NO_COLOR="1", COLUMNS="200")
    return subprocess.run([sys.executable, os.path.join(r.dir, ".efficiency", "statusline.py")],
                          input="{}", env=env, capture_output=True, text=True).stdout


def _attention(r):
    """What the prompt hook tells the model: `integrate.attention`, in a process of its own."""
    code = ("import json, sys; sys.path.insert(0, %r); import integrate; "
            "print(json.dumps(integrate.attention(sys.argv[1])))" % HERE)
    p = subprocess.run([sys.executable, "-c", code, r.dir], env=r.env, capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return [p.stdout + p.stderr]


def _stopped(r, name, lane_record=None, main_moves=True):
    """A branch whose rebase conflicts: its entry waits (no lane) or is being fixed (a lane)."""
    wt = r.lane(name, {"app.txt": "one\nLANE %s\nthree\n" % name}, lane_record=lane_record)
    if main_moves:
        r.write("app.txt", "one\nMAIN %s\nthree\n" % name)
        r.git("commit", "-q", "-am", "main moved for " + name)
    r.q("submit", "worktree-" + name, "--no-run")
    r.q("run")
    return wt


def _remove_both(r, wt, name):
    r.git("worktree", "remove", "-f", "-f", wt)
    r.git("branch", "-D", "worktree-" + name)


def case_vanished_entry_that_landed_is_settled():
    r = Repo()
    try:
        wt = _stopped(r, "a")
        sha = r.git("rev-parse", "worktree-a")
        jobs = os.path.join(r.dir, ".git", "efficiency", "jobs")
        os.makedirs(jobs, exist_ok=True)
        jp = os.path.join(jobs, "setup-a.json")
        with open(jp, "w") as fh:
            json.dump({"id": "setup-a", "label": "worktree setup", "cwd": wt, "branch": "worktree-a",
                       "status": "failed", "exit": 1, "started": time.time() - 100}, fh)
        check("control: the entry waits and the status line says integration stopped",
              r.entry("worktree-a").get("status") == "waiting" and "integration stopped" in _sline(r),
              entry_detail(r.entry("worktree-a")))
        # The work reaches main by another road, as the same patch, and the session removes both.
        r.git("reset", "-q", "--hard", "HEAD~1")
        r.git("cherry-pick", "worktree-a")
        _remove_both(r, wt, "a")
        code, out = prune_when_free(r)
        e = r.entry("worktree-a")
        check("a vanished entry whose last commit is in the base is done, with that commit as its tip",
              code == 0 and e.get("status") == "done" and e.get("tip") == sha == e.get("branch_tip"),
              entry_detail(e))
        check("…said to have landed outside the queue", "outside the queue" in e.get("detail", ""), e.get("detail"))
        check("…the status line says nothing and the model is told nothing",
              "integration stopped" not in _sline(r) and _attention(r) == [], _sline(r))
        check("…and the failed setup of that worktree is dismissed in the same pass",
              "landed in main" in str(json.load(open(jp)).get("dismissed")), open(jp).read())
    finally:
        r.done()


def case_vanished_entry_that_did_not_land_is_said_once():
    r = Repo()
    try:
        wt = _stopped(r, "b")
        sha = r.git("rev-parse", "worktree-b")
        _remove_both(r, wt, "b")
        prune_when_free(r)
        e = r.entry("worktree-b")
        check("an entry whose work is not in the base becomes vanished, not done",
              e.get("status") == "vanished" and not e.get("tip"), entry_detail(e))
        check("…and leaves the status line", "integration stopped" not in _sline(r), _sline(r))
        first, second = _attention(r), _attention(r)
        text = "\n".join(first)
        check("…the model is told once, with the full sha and the command that brings it back",
              sha in text and "git branch worktree-b %s" % sha in text and "nothing for them to run" in text
              and second == [], json.dumps([first, second]))
        r.git("branch", "worktree-b", sha)
        check("…and that command does bring the commit back", r.git("rev-parse", "worktree-b") == sha)
        code, out = r.q("status")
        code2, out2 = r.q("status", "--all")
        check("status hides it once said, and status --all shows it",
              "worktree-b" not in out and "worktree-b" in out2 and "vanished" in out2, out + out2)
    finally:
        r.done()


def _prune_patched(r, patch):
    """`prune` in a process of its own, with `patch` run on the module first: what git answers, or
    what happens in the middle of the sweep."""
    code = ("import json, os, subprocess, sys, time; sys.path.insert(0, %r); import integrate, ship\n"
            "project, d = sys.argv[1], sys.argv[2]\n%s\nintegrate.prune(project, d)\n" % (HERE, patch))
    qd = os.path.join(r.dir, ".git", "efficiency", "queue")
    p = subprocess.run([sys.executable, "-c", code, r.dir, qd], env=r.env, capture_output=True, text=True)
    check("(the patched sweep ran)", p.returncode == 0, p.stderr[-800:])


def case_vanished_waits_for_git_to_answer():
    """A git that fails says neither "landed" nor "lost", and `vanished` is never looked at again."""
    r = Repo()
    try:
        wt = _stopped(r, "s")
        r.git("reset", "-q", "--hard", "HEAD~1")
        r.git("cherry-pick", "worktree-s")
        _remove_both(r, wt, "s")
        for verb in ("cherry", "rev-list"):
            _prune_patched(r, "real = integrate.git\n"
                              "integrate.git = lambda *a, **k: (1, 'timed out') if a[0] == %r else real(*a, **k)" % verb)
            check("an entry is left as it is when `git %s` does not answer" % verb,
                  r.entry("worktree-s").get("status") == "waiting", entry_detail(r.entry("worktree-s")))
        prune_when_free(r)
        check("…and the next sweep, with git answering, finds it landed",
              r.entry("worktree-s").get("status") == "done", entry_detail(r.entry("worktree-s")))
        # A commit git has collected is an answer: the entry settles, and offers no command that would fail.
        qd = os.path.join(r.dir, ".git", "efficiency", "queue")
        with open(os.path.join(qd, "entry-ghost.json"), "w") as fh:
            json.dump({"branch": "ghost", "worktree": None, "base": "main", "submitted": 1, "status": "waiting",
                       "branch_tip": "1" * 40, "detail": "x"}, fh)
        prune_when_free(r)
        text = "\n".join(_attention(r))
        check("an entry whose commit was collected is vanished, and says so without a restore command",
              r.entry("ghost").get("status") == "vanished" and "no longer in the repository" in text
              and "git branch ghost" not in text, text)
    finally:
        r.done()


def case_vanished_entry_ignores_an_earlier_landing():
    """The observed case: an earlier landing's `tip` is in the base, and must not prove that the work
    since then landed."""
    r = Repo()
    try:
        wt = r.lane("o", {"o.txt": "o\n"})
        sitter = subprocess.Popen(["sleep", "60"], cwd=wt)
        try:
            code, out = r.q("submit", "worktree-o", "--wait")
        finally:
            sitter.kill()
            sitter.wait()
        old = r.entry("worktree-o").get("tip")
        check("the first submission lands", code == 0 and old, out)
        r.write("app.txt", "one\nMAIN\nthree\n")
        r.git("commit", "-q", "-am", "main moved")
        r.write("app.txt", "one\nLANE\nthree\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "more work", cwd=wt)
        r.q("submit", "worktree-o", "--no-run")
        r.q("run")
        e = r.entry("worktree-o")
        check("control: the resubmission conflicts and waits, with the old tip still on it",
              e.get("status") == "waiting" and e.get("tip") == old, entry_detail(e))
        path = os.path.join(r.dir, ".git", "efficiency", "queue", "entry-worktree-o.json")
        e.pop("branch_tip", None)   # an entry an older version wrote
        with open(path, "w") as fh:
            json.dump(e, fh)
        _remove_both(r, wt, "o")
        prune_when_free(r)
        e = r.entry("worktree-o")
        text = "\n".join(_attention(r))
        check("an earlier landing does not settle it: vanished, with no commit recorded",
              e.get("status") == "vanished" and "recorded no commit" in text and old not in text,
              entry_detail(e) + text)
    finally:
        r.done()


def case_branch_tip_is_recorded_and_refreshed():
    r = Repo()
    try:
        r.lane("t", {"t.txt": "t\n"})
        r.q("submit", "worktree-t", "--no-run")
        check("submit records the branch's tip",
              r.entry("worktree-t").get("branch_tip") == r.git("rev-parse", "worktree-t"), entry_detail(r.entry("worktree-t")))
        _stopped(r, "c")
        e = r.entry("worktree-c")
        check("after a conflict it is still the branch's tip, and `tip` is not set",
              e.get("branch_tip") == r.git("rev-parse", "worktree-c") and not e.get("tip"), entry_detail(e))
        # A clean rebase onto a moved base, then a red gate: the branch is at a new sha.
        wt = r.lane("g", {"red.txt": "x\n"})
        before = r.git("rev-parse", "worktree-g")
        r.write("other.txt", "o\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "main moves on")
        r.q("submit", "worktree-g", "--no-run")
        r.q("run")
        e, now = r.entry("worktree-g"), r.git("rev-parse", "worktree-g")
        check("after a rebase and a red gate it is the rebased sha, not the submitted one",
              e.get("status") == "waiting" and now != before and e.get("branch_tip") == now and not e.get("tip"),
              entry_detail(e) + " before=%s now=%s tip=%s" % (before, now, e.get("branch_tip")))
        # Work committed after the submission and before the run.
        wt = r.lane("h", {"app.txt": "one\nLANE h\nthree\n"})
        r.write("app.txt", "one\nMAIN2\nthree\n")
        r.git("commit", "-q", "-am", "main moved again")
        r.q("submit", "worktree-h", "--no-run")
        submitted = r.entry("worktree-h").get("branch_tip")
        r.write("late.txt", "late\n", cwd=wt)
        r.git("add", "-A", cwd=wt)
        r.git("commit", "-q", "-m", "late", cwd=wt)
        r.q("run")
        e = r.entry("worktree-h")
        check("a commit made while it was queued is the one recorded on failure",
              e.get("status") == "waiting" and e.get("branch_tip") == r.git("rev-parse", "worktree-h")
              != submitted, entry_detail(e))
        # A worktree outside the project, already removed: its path no longer leads to the repository.
        wt = os.path.join(r.root, "outside")
        r.git("worktree", "add", "-q", wt, "-b", "outside")
        r.git("commit", "-q", "--allow-empty", "-m", "c1", cwd=wt)
        r.q("submit", "outside", "--no-run")
        r.git("commit", "-q", "--allow-empty", "-m", "c2", cwd=wt)
        r.git("worktree", "remove", "-f", wt)
        r.q("run")
        e = r.entry("outside")
        check("…also when its worktree was outside the project and is gone",
              e.get("status") == "waiting" and e.get("branch_tip") == r.git("rev-parse", "outside"), entry_detail(e))
    finally:
        r.done()


def case_vanished_needs_both_gone():
    r = Repo()
    try:
        w1 = _stopped(r, "p1")
        w2 = _stopped(r, "p2")
        w3 = _stopped(r, "p3")
        r.git("worktree", "remove", "-f", "-f", w1)                    # the branch is kept
        r.git("checkout", "-q", "--detach", cwd=w2)                    # the directory is kept
        r.git("branch", "-D", "worktree-p2")
        subprocess.run(["git", "rebase", "main"], cwd=w3, env=r.env, capture_output=True)   # mid-rebase
        prune_when_free(r)
        st = {n: r.entry("worktree-" + n).get("status") for n in ("p1", "p2", "p3")}
        check("each stays waiting while the branch or the worktree is still there",
              st == {"p1": "waiting", "p2": "waiting", "p3": "waiting"}, str(st))
        check("…and the status line still says so", "integration stopped" in _sline(r), _sline(r))
        sys.path.insert(0, HERE)
        import integrate
        check("git failing is not evidence that a branch is gone",
              integrate.branch_gone("/nonexistent/nowhere", "x") is False)
        check("…while git answering with no such branch is", integrate.branch_gone(r.dir, "no-such-branch") is True)
    finally:
        r.done()


def case_vanished_leaves_other_entries_alone():
    r = Repo()
    try:
        wt = _stopped(r, "l", lane_record={})
        e = r.entry("worktree-l")
        check("control: a lane's conflict is being fixed, and the status line says so",
              e.get("status") == "fixing" and "a session is repairing: worktree-l" in _sline(r), entry_detail(e))
        qd = os.path.join(r.dir, ".git", "efficiency", "queue")
        ghosts = (("ip", {"status": "waiting", "kind": "inplace"}), ("fr", {"status": "frozen"}),
                  ("qu", {"status": "queued"}), ("ru", {"status": "running"}))
        for n, extra in ghosts:
            with open(os.path.join(qd, "entry-ghost-%s.json" % n), "w") as fh:
                json.dump(dict({"branch": "ghost-" + n, "worktree": None, "base": "main", "submitted": 1,
                                "branch_tip": "0" * 40, "detail": "x"}, **extra), fh)
        _remove_both(r, wt, "l")
        prune_when_free(r)
        check("in-place, frozen, queued and running entries with nothing left are untouched",
              all(r.entry("ghost-" + n).get("status") == extra["status"] for n, extra in ghosts),
              str({n: r.entry("ghost-" + n).get("status") for n, _ in ghosts}))
        check("a lane's fixing entry with both gone becomes vanished and leaves the status line",
              r.entry("worktree-l").get("status") == "vanished" and "worktree-l" not in _sline(r), _sline(r))
        # The name is used again by a worktree whose work landed: the old entry does not keep it.
        os.remove(os.path.join(r.dir, ".git", "efficiency", "lanes", "l.json"))
        wt = _landed(r, "l")
        prune_when_free(r)
        check("…and does not keep a later, landed worktree of that name", not os.path.exists(wt))
    finally:
        r.done()


def case_vanished_loses_to_a_resubmission():
    r = Repo()
    try:
        wt = _stopped(r, "m")
        _remove_both(r, wt, "m")
        # `submit` takes no queue lock, so the sweep looks again before it writes. Each half of that
        # look alone: the entry resubmitted (its branch not seen back yet), then only the branch back.
        racing = ("real = integrate.landed_in\n"
                  "def racing(project, tip, base):\n"
                  "    out = real(project, tip, base)\n"
                  "    path = os.path.join(d, 'entry-worktree-m.json')\n"
                  "    %s\n"
                  "    return out\n"
                  "integrate.landed_in = racing")
        path = os.path.join(r.dir, ".git", "efficiency", "queue", "entry-worktree-m.json")
        before = r.entry("worktree-m")
        for what, change in (("queued again", {"status": "queued"}), ("stopped again", {"resubmitted": 1})):
            _prune_patched(r, racing % ("e = ship.read(path); e.update(%r); ship.write(path, e)" % change))
            e = r.entry("worktree-m")
            check("an entry %s during the sweep stays as the resubmission made it" % what,
                  all(e.get(k) == v for k, v in change.items()) and e.get("status") != "vanished", entry_detail(e))
            before.pop("_path", None)
            with open(path, "w") as fh:
                json.dump(before, fh)
        _prune_patched(r, racing % "subprocess.run(['git', 'branch', 'worktree-m', tip], cwd=project)")
        check("…and so does one whose branch is back", r.entry("worktree-m").get("status") == "waiting",
              entry_detail(r.entry("worktree-m")))
        # Separately: a vanished entry whose branch is restored goes through the queue again.
        _stopped(r, "n")
        wt2 = os.path.join(r.dir, ".claude", "worktrees", "n")
        _remove_both(r, wt2, "n")
        prune_when_free(r)
        e = r.entry("worktree-n")
        fixes = e.get("fix_attempts")
        check("control: it is vanished", e.get("status") == "vanished", entry_detail(e))
        r.git("worktree", "add", "-q", wt2, "-b", "worktree-n", "main")
        r.write("n2.txt", "n2\n", cwd=wt2)
        r.git("add", "-A", cwd=wt2)
        r.git("commit", "-q", "-m", "n again", cwd=wt2)
        code, out = r.q("submit", "worktree-n", "--wait")
        e = r.entry("worktree-n")
        check("a vanished entry whose branch is restored can be submitted and lands, its fix count kept",
              code == 0 and e.get("status") == "done" and e.get("fix_attempts") == fixes, out + entry_detail(e))
    finally:
        r.done()


def case_vanished_while_queued_ends_the_wait():
    r = Repo()
    try:
        wt = r.lane("q", {"q.txt": "q\n"})
        r.q("submit", "worktree-q", "--no-run")
        sha = r.git("rev-parse", "worktree-q")
        _remove_both(r, wt, "q")
        r.q("run")
        e = r.entry("worktree-q")
        check("a queued entry with both gone ends vanished in one run, still naming the submitted commit",
              e.get("status") == "vanished" and e.get("branch_tip") == sha and sha in e.get("detail", ""),
              entry_detail(e))
        sys.path.insert(0, HERE)
        import integrate
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            t0 = time.time()
            rc = integrate.wait_for(r.dir, os.path.join(r.dir, ".git", "efficiency", "queue"), "worktree-q")
        check("…and a wait on it returns 1 at once, printing why",
              rc == 1 and time.time() - t0 < 5 and "closed without landing" in buf.getvalue()
              and "not moving" not in buf.getvalue(), buf.getvalue())
    finally:
        r.done()


def case_remove_and_session_end_settle_a_vanished_entry():
    r = Repo()
    try:
        wt = _stopped(r, "x1")
        _remove_both(r, wt, "x1")
        code, out = _hook(r, "exit-worktree", {"tool_input": {"action": "remove"}, "cwd": r.dir})
        check("ExitWorktree remove settles a vanished entry with no other command",
              code == 0 and out == "" and _until(lambda: r.entry("worktree-x1").get("status") == "vanished", 20),
              entry_detail(r.entry("worktree-x1")))
        wt2 = _stopped(r, "x2")
        _remove_both(r, wt2, "x2")
        code, out = _hook(r, "session-end", {"cwd": wt2})
        check("SessionEnd whose cwd is the deleted worktree settles it too",
              code == 0 and out == "" and _until(lambda: r.entry("worktree-x2").get("status") == "vanished", 20),
              entry_detail(r.entry("worktree-x2")))
    finally:
        r.done()


def read_by(r, cwd, *rounds, at=None):
    """A reviewer's transcript (§ 52): per round, its Bash commands then its
    handback, all PASS; then the copies of the first round's calls the platform appends."""
    from datetime import datetime, timezone
    path = os.path.join(r.root, "reviewer.jsonl")
    ts = datetime.fromtimestamp(at or time.time(), timezone.utc).isoformat().replace("+00:00", "Z")

    def call(name, value, **row):
        return json.dumps(dict(row, message={"content": [{"type": "tool_use", "name": name, "input": value}]})) + "\n"

    with open(path, "w") as fh:
        for commands in rounds:
            for c in commands:
                fh.write(call("Bash", {"command": c}, type="assistant", cwd=cwd, timestamp=ts))
            fh.write(call("SubagentHandback", {"message": "Verdict: PASS"}, type="assistant", cwd=cwd, timestamp=ts))
        for c in rounds[0]:
            fh.write(call("Bash", {"command": c}, type="api-request-blob"))
    return path


def verdicts(r):
    d = os.path.join(r.dir, ".git", "efficiency", "queue", "reviews")
    out = set()
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if n.endswith(".json"):
            with open(os.path.join(d, n)) as fh:
                rec = json.load(fh)
            if rec["sha"] + ".json" != n:
                out.add("misfiled " + n)
            out.add((rec["branch"][len("worktree-"):], rec["verdict"]))
    return out


def case_verdict_goes_where_the_branch_lives():
    """G-REVIEW-OTHER-REPO: the session sits in A, the branch it had reviewed may not."""
    a, b = Repo(), Repo()
    try:
        x, _ = review_lane(a, "x")
        y, _ = review_lane(a, "y", {"y.py": "1\n"})
        z, _ = review_lane(b, "z", {"z.py": "1\n"})
        w, _ = review_lane(b, "w", {"w.py": "1\n"})

        def judge(cwd, *rounds, at=None):
            """(verdicts in A, verdicts in B) of one review, from a clean slate."""
            for r in (a, b):
                shutil.rmtree(os.path.join(r.dir, ".git", "efficiency", "queue", "reviews"), ignore_errors=True)
            code = a.review(cwd, text="", transcript=read_by(a, cwd, *rounds, at=at))
            return (verdicts(a), verdicts(b)) if code == 0 else "exit %s" % code

        ok = lambda name: {(name, "PASS")}
        got = judge(x, ["cd %s && git diff main...worktree-z 2>/dev/null | head" % z, "cd /tmp; ls"])
        check("a branch of another repository: its verdict is recorded there, not on the session's commit",
              got == (set(), ok("z")), got)
        code, out = submit_critical(a, "x")
        check("…the session's own branch is refused, and told what was read instead",
              code != 0 and "worktree-z of" in out and "old hook" not in out, out)
        code, out = submit_critical(b, "z")
        check("…and the reviewed branch is accepted by its queue", code == 0, out)
        b.q("drop", "worktree-z")

        got = judge(x, ["git -C '%s' diff --stat main...HEAD" % z])
        check("git -C and HEAD name the branch checked out there", got == (set(), ok("z")), got)
        got = judge(x, ["W=%s; cd \"$W\"\ngit diff main...HEAD -- z.py" % z])
        check("…so does a directory held in a variable", got == (set(), ok("z")), got)
        got = judge(x, ["git diff main...worktree-y"])
        check("another branch of the same repository gets the verdict, not the session's",
              got == (ok("y"), set()), got)
        got = judge(a.dir, ["git diff main...HEAD", "git diff main...worktree-x"])
        check("a session on the base records on the branch it had reviewed", got == (ok("x"), set()), got)
        got = judge(x, ["git diff main...HEAD"], ["cd %s && git diff main...HEAD" % z])
        check("a later round on another branch counts for that one, whatever the replayed rows say",
              got == (set(), ok("z")), got)

        got = judge(x, ["git diff main...HEAD", "cd %s && git diff main...HEAD" % z])
        check("the session's branch among those read keeps the verdict", got == (ok("x"), set()), got)
        got = judge(x, ["(cd %s && git log -1); git diff main...HEAD" % z])
        check("…a subshell's cd does not outlive it", got == (ok("x"), set()), got)
        for what, command in (
                ("popd goes back", "pushd %s && git log -1 && popd && git diff main...HEAD" % z),
                ("cd - goes back", "cd %s && git log -1; cd -; git diff main...HEAD" % z),
                ("a heredoc's body is not commands", "cat > /dev/null <<'E'\ncd %s\nit's\nE\ngit diff main...HEAD" % z),
                ("nor is a string over several lines", "echo \"\ncd %s\n\"\ngit diff main...HEAD" % z)):
            got = judge(x, [command])
            check("…" + what, got == (ok("x"), set()), got)
        got = judge(x, ["export B=%s; cd $B && git diff main...HEAD" % z])
        check("…and an exported variable is followed", got == (set(), ok("z")), got)
        got = judge(x, ["cd %s && git log -1; cd -; echo $((1<<2)); grep -n '<<' f\ngit diff main...HEAD" % z])
        check("…a << that opens no heredoc hides nothing after it", got == (ok("x"), set()), got)
        got = judge(x, ["ls", "git diff --stat"])
        check("…and so does a review with no range at all", got == (ok("x"), set()), got)
        clone = os.path.join(a.root, "clone")
        subprocess.run(["git", "clone", "-q", "-b", "worktree-x", a.dir, clone], check=True)
        got = judge(x, ["cd %s && git diff origin/main...HEAD" % clone])
        check("a scratch clone of the session's work does not take the verdict", got == (ok("x"), set()), got)
        tried = os.path.join(a.root, "tried")
        subprocess.run(["git", "init", "-q", tried], check=True)
        a.git("commit", "-q", "--allow-empty", "-m", "t", cwd=tried)
        got = judge(x, ["cd %s && git log" % tried])
        check("…nor does a repository made in a temporary directory", got == (ok("x"), set()), got)
        import integrate
        temp, integrate.in_temp = integrate.in_temp, lambda path: False
        try:
            e = integrate.reviewed_elsewhere(read_by(a, x, ["cd %s && git log" % tried]), x, "worktree-x")
        finally:
            integrate.in_temp = temp
        check("…but one anywhere else is evidence the session's commit was not what was read",
              e and not e.get("branch") and tried in e["why"], e)

        got = judge(x, ["cd %s && git diff main...HEAD" % z, "cd %s && git diff main...HEAD" % w])
        check("two branches, neither the session's: recorded on none", got == (set(), set()), got)
        for r, name in ((a, "x"), (b, "z")):
            code, out = submit_critical(r, name)
            check("…and the refusal of %s says so" % name,
                  code != 0 and "worktree-w of" in out and "diffs end in this branch only" in out, out)
        judge(x, ["git diff main...HEAD"])
        a.write("code.py", "def f():\n    return 2\n", cwd=x)
        a.git("commit", "-qam", "a fix", cwd=x)
        for what, commands in (("another repository's branch", ["cd %s && git diff main...HEAD" % z]),
                               ("another branch here", ["git diff main...worktree-y"])):
            a.review(x, text="", transcript=read_by(a, x, commands))
            code, out = submit_critical(a, "x")
            check("a review that read %s is what the refusal names, whatever came before it" % what,
                  code != 0 and "last run read worktree-" in out, out)
            code, out = submit_critical(a, "y")
            check("…and only to the branch it was asked from, which is not told of an old hook either",
                  "last run read" not in out and "old hook" not in out, out)
            a.q("drop", "worktree-y")
        judge(a.dir, ["git show %s" % a.git("rev-parse", "worktree-x"), "cd %s && git diff main...HEAD" % z])
        code, out = submit_critical(a, "x")
        check("a review asked from the base names what it read to a branch it was not about",
              code != 0 and "read worktree-z of" in out and "old hook" not in out, out)
        got = judge(x, ["cd %s && git show %s" % (z, b.git("rev-parse", "worktree-z"))])
        check("another repository read by commit id only: recorded on none", got == (set(), set()), got)

        got = judge(x, ["cd %s && git diff main...HEAD" % z], at=time.time() - 3600)
        check("a branch that moved after it was read has no PASS",
              got == (set(), {("z", "PASS-ON-AN-EARLIER-COMMIT")}) and submit_critical(b, "z")[0] != 0, got)
        b.write("stray.py", "s\n", cwd=z)
        got = judge(x, ["cd %s && git diff main...HEAD" % z])
        check("…nor has one whose own worktree holds uncommitted changes",
              got == (set(), {("z", "PASS-WITH-UNCOMMITTED-CHANGES")}) and submit_critical(b, "z")[0] != 0, got)
        b.git("worktree", "remove", "--force", z)
        b.write("stray.txt", "s\n")
        got = judge(x, ["cd %s && git diff main...worktree-z" % b.dir])
        check("a branch with no worktree is not held to what the main checkout holds",
              got == (set(), ok("z")), got)

        bad = os.path.join(a.root, "bad.jsonl")
        with open(bad, "w") as fh:
            fh.write('{"tool_use"\n["tool_use"]\n{"type":"assistant","message":{"content":[{"type":"tool_use",'
                     '"name":"Bash","input":{}}, 7]}}\n{"type":"assistant","cwd":3,"message":{"content":['
                     '{"type":"tool_use","name":"Bash","input":{"command":"git diff a..b"}}]}}\n')
        for path in (bad, os.path.join(a.root, "missing.jsonl")):
            shutil.rmtree(os.path.join(a.dir, ".git", "efficiency", "queue", "reviews"), ignore_errors=True)
            code = a.review(x, transcript=path)
            check("%s: recorded on the session's commit, as ever" % os.path.basename(path),
                  code == 0 and verdicts(a) == ok("x"), verdicts(a))
    finally:
        a.done()
        b.done()


def case_in_place_claim_holds_no_git():
    """G-CLAIM-HELD-BY-GIT: git is asked before the claim. A status that takes longer than the
    claim is trusted for (INPLACE_CLAIM_STALE) would let a second session take it as abandoned."""
    t = InPlace()
    try:
        lanes, r = t.lanes, t.r
        t.session("s1")
        t.session("s2")
        t.alone(False)
        d = lanes.inplace_dir(r.dir)
        os.makedirs(d, exist_ok=True)
        real = {n: getattr(lanes, n) for n in ("dirty_paths", "plan_files", "untracked_in")}
        held = []

        def probe(name):
            def call(*args):
                claim = os.path.join(d, ".claim")
                held.append((name, os.path.exists(claim)))
                return real[name](*args)
            return call
        for n in real:
            setattr(lanes, n, probe(n))
        try:
            ok, why = t.allow("s1", ["notes/a.md"])
        finally:
            for n, f in real.items():
                setattr(lanes, n, f)
        check("in place: no git call is made while the claim is held",
              ok and held and not any(h for _, h in held), (why, held))
        ok2, why2 = t.allow("s2", ["notes/a.md"])
        check("…and a file granted to a live session is still refused to another",
              not ok2 and "s1" in why2, why2)
    finally:
        t.done()


def case_in_place_grant_during_delivery():
    """G-INPLACE-PRUNE-RACE: a grant comes before its edit, so it must outlive a delivery that
    finds the file clean."""
    t = InPlace()
    try:
        r = t.r
        r.gate = "sh %s/grant.sh" % r.root
        r.policy(SKIP_POLICY)
        r.git("commit", "-qam", "gate")
        r.git("push", "-q", "origin", "main")
        with open(os.path.join(r.root, "grant.sh"), "w") as fh:
            fh.write("%s -c \"import sys; sys.path.insert(0, '%s'); import lanes\n"
                     "for f in ('notes/g.md', 'src/x.txt'): print(lanes.in_place_allowed('%s', 's1', [f]))\" > %s/said 2>&1\n"
                     % (sys.executable, HERE, r.dir, r.root))
        t.session("s1")
        t.alone(True)
        t.allow("s1", ["src/x.txt", "notes/never-edited.md"])
        t.edit("src/x.txt", "x\n")
        # The subprocess decides for itself: both are granted as its own or as gate_skip's.
        code, out = t.deliver("s1")
        said = open(os.path.join(r.root, "said")).read()
        check("in place: the delivery lands while two files are granted under it",
              code == 0 and "src/x.txt" in t.remote_files() and said.count("(True") == 2, out + said)
        check("…both stay registered, the delivered one too; a clean file granted before it goes",
              sorted(t.registry("s1").get("files", {})) == ["notes/g.md", "src/x.txt"], t.registry("s1"))
    finally:
        t.done()

    t = InPlace()
    try:
        import integrate
        r, lanes = t.r, t.lanes
        path = lanes.inplace_registry(r.dir, "s1")
        t.session("s1")
        t.alone(True)
        t.allow("s1", ["notes/a.md"])
        real = {n: getattr(lanes, n) for n in ("dirty_paths", "read", "_claim")}
        started = time.time()

        def status_then_grant(wt):
            out = real["dirty_paths"](wt)
            lanes.dirty_paths = real["dirty_paths"]
            t.allow("s1", ["notes/b.md"])
            return out
        lanes.dirty_paths = status_then_grant
        try:
            integrate.inplace_prune(r.dir, path, started)
        finally:
            lanes.dirty_paths = real["dirty_paths"]
        check("a file granted after the status was read survives the prune",
              sorted(t.registry("s1").get("files", {})) == ["notes/b.md"], t.registry("s1"))

        import threading
        import contextlib
        import io
        threads = []

        def read_and_grant(p):
            out = real["read"](p)
            if p == path and not threads:
                threads.append(threading.Thread(target=t.allow, args=("s1", ["notes/c.md"])))
                threads[0].start()
                threads[0].join(1)   # without the claim it is done by now, and then overwritten
            return out

        def failed():
            with contextlib.redirect_stdout(io.StringIO()):
                integrate.inplace_fail(r.dir, path, integrate.inplace_entry(integrate.qdir(r.dir), "s1", "main"),
                                       "why", True, "t")
        os.makedirs(integrate.qdir(r.dir), exist_ok=True)
        lanes.read = read_and_grant
        try:
            failed()
        finally:
            lanes.read = real["read"]
        threads[0].join(20)
        reg = t.registry("s1")
        check("a file granted while a failure is written down stays, and the failure is counted",
              "notes/c.md" in reg.get("files", {}) and reg.get("attempts") == 1, reg)

        before = open(path).read()
        lanes._claim = lambda d: None
        try:
            integrate.inplace_prune(r.dir, path, time.time() + 60)
            failed()
        finally:
            lanes._claim = real["_claim"]
        check("with no claim to be had the registry is left as it was", open(path).read() == before)
        integrate.inplace_prune(r.dir, path, time.time() + 60)
        check("…and with it, clean files granted before the delivery go, and the registry with them",
              not os.path.exists(path) and not os.path.exists(os.path.join(os.path.dirname(path), ".claim")))
    finally:
        t.done()


CASES = [case_options_before_the_command_runs, case_two_lanes_integrate_in_order, case_lock, case_conflict_starts_a_fix_and_moves_on,
         case_red_gate, case_freeze_and_thaw, case_after_step_failure_freezes, case_notifications_on_landing_and_on_freeze, case_wait_reports_a_stop,
         case_dirty_main_checkout_pauses, case_critical_integrates_without_a_person,
         case_resume_after_merge, case_uncommitted_lane_is_refused, case_lane_integrates_itself,
         case_close_does_not_kill_its_own_runner, case_verdict_label, case_resumed_runner_finds_the_lane_closed,
         case_surfaces, case_no_push_to_base_beside_the_queue, case_exclusive_waits_for_the_lock, case_release_trusts_the_queue_gate,
         case_prune_landed_worktrees, case_prune_closes_failures_of_worktrees_removed_by_hand,
         case_prune_waits_for_a_runner_finishing, case_prune_lifts_only_a_dead_claude_lock,
         case_exit_worktree_hook_prunes, case_session_end_hook_waits_for_the_session,
         case_prune_worker_gives_up_when_the_queue_is_busy, case_prune_hooks_survive_garbage,
         case_prune_ignores_caffeinate,
         case_session_is_told_to_leave_a_landed_worktree, case_diverged_base_recovers,
         case_local_commits_are_not_the_queues_to_rebase,
         case_no_stamp_declared, case_stamp_commits_once, case_gate_skip, case_gate_is_proportional, case_one_deploy_for_the_whole_queue, case_the_question_survives_the_wait, case_steps_put_off_are_never_lost, case_a_rolled_back_deploy_freezes, case_quick_gate_on_the_other_two_paths, case_stamp_fails, case_gate_red_after_stamp,
         case_stamp_without_changes, case_resubmit_with_no_new_work_is_a_noop, case_stamp_base_moved_during_resume,
         case_two_stamped_lanes_either_order, case_review_survives_a_clean_rebase, case_review_outlives_layout_and_release_notes,
         case_review_id_from_a_subdirectory, case_review_id_when_a_file_cannot_be_read,
         case_prose_joins_paragraphs_only,
         case_review_refused_when_the_patch_changed,
         case_review_refusal_says_why,
         case_merge_failure_leaves_lane_untouched, case_lane_untouched_on_every_failure,
         case_resume_killed_mid_stamp, case_resume_killed_after_merge,
         case_unusable_temp_location_fails_the_step, case_non_utf8_stamp_output,
         case_unexpected_error_in_the_stamped_block, case_drop_waits_for_the_lock, case_checkout_path_is_injective,
         case_gate_red_on_the_lanes_own_commit_gets_the_command, case_untracked_stamp_output_is_not_gated,
         case_resubmit_after_landing_restamps, case_lane_commit_during_gate_not_merged,
         case_in_place_decision, case_in_place_delivery, case_in_place_gate_skip_and_remote,
         case_in_place_push_refused_and_resume, case_in_place_stop_hook_and_integrate,
         case_in_place_names_the_owner_of_a_pause, case_in_place_entries_are_not_the_runners,
         case_in_place_after_step_freezes_and_thaws, case_in_place_review_findings,
         case_unstamped_lane_commit_during_gate_not_merged,
         case_orphan_stamp_checkout_is_swept,
         case_stamp_is_redone_across_a_remote_move,
         case_vanished_entry_that_landed_is_settled, case_vanished_entry_that_did_not_land_is_said_once,
         case_vanished_waits_for_git_to_answer,
         case_vanished_entry_ignores_an_earlier_landing, case_branch_tip_is_recorded_and_refreshed,
         case_vanished_needs_both_gone, case_vanished_leaves_other_entries_alone,
         case_vanished_loses_to_a_resubmission, case_vanished_while_queued_ends_the_wait,
         case_remove_and_session_end_settle_a_vanished_entry,
         case_verdict_goes_where_the_branch_lives, case_in_place_grant_during_delivery,
             case_in_place_claim_holds_no_git]


def run():
    for c in CASES:
        CASE[0] = c.__name__
        try:
            c()
        except Exception as exc:   # a crashing case is a failing case, named
            check(c.__name__ + " crashed", False, repr(exc))
    failed = 0
    for name, ok, detail in RESULTS:
        print("%s %s" % ("ok  " if ok else "FAIL", name))
        if not ok:
            failed += 1
            if detail:
                print("       " + detail.replace("\n", "\n       ")[:6000])
    print("%d check(s), %d failed" % (len(RESULTS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
