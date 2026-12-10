#!/usr/bin/env python3
"""Selftest for hooks/integrate.py, the integration queue.

    python3 hooks/integrate.py --selftest

Real git, a real bare remote, real worktrees, the real ship.py for the push and
its `after:` steps. Only `claude` is fake, first on PATH: it records its
arguments and says "backgrounded" for the forked resume that starts a fix.

A guard without a case that shows it firing is decorative (CLAUDE.md rule 4),
so every refusal below is made to happen.
"""

import json
import os
import shutil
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
  stop) echo "stopped $2" ;;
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


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))


class Repo:
    def __init__(self, policy_extra=""):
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
                  "EFFICIENCY_QUEUE_DIR", "EFFICIENCY_QUEUE_HOLDER", "EFFICIENCY_QUEUE_ASSUME_TTY"):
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
            fh.write(POLICY % extra)

    def git(self, *args, cwd=None):
        p = subprocess.run(["git"] + list(args), cwd=cwd or self.dir, env=self.env,
                           capture_output=True, text=True)
        return p.stdout.strip()

    def write(self, rel, text, cwd=None):
        path = os.path.join(cwd or self.dir, rel)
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

    def q(self, *args, cwd=None, tty=False):
        env = dict(self.env)
        if tty:
            env["EFFICIENCY_QUEUE_ASSUME_TTY"] = "1"
        p = subprocess.run([sys.executable, INTEGRATE] + list(args), cwd=cwd or self.dir, env=env,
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
              json.dumps(e)[:400])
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
        check("past fix_retries the lane waits for a person, and no further fix is started",
              e.get("status") == "waiting" and r.claude_calls().count("--fork-session") == n_calls
              and "needs a person" in e.get("detail", ""), json.dumps(e)[:300])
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
        code, out = r.q("thaw")
        check("thaw refuses without a terminal — a model cannot unfreeze", code != 0 and r.frozen(), out)
        code, out = r.q("approve", "worktree-q")
        check("approve refuses without a terminal", code != 0, out)
        code, out = r.q("drop", "worktree-q")
        check("drop refuses without a terminal", code != 0 and r.entry("worktree-q"), out)
        os.remove(hook)
        code, out = r.q("thaw", tty=True)
        for _ in range(100):
            if r.entry("worktree-q").get("status") == "done":
                break
            time.sleep(0.1)
        check("a person's thaw resumes the queue, which integrates what waited",
              not r.frozen() and r.entry("worktree-q").get("status") == "done"
              and r.entry("worktree-p").get("status") == "done", out)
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
    finally:
        r.done()


def case_critical_waits_for_a_person():
    r = Repo()
    try:
        r.lane("k", {"k.txt": "k\n"}, lane_record={"tier": "critical"})
        code, out = r.q("submit", "worktree-k", "--lane", "k", "--no-run")
        r.q("run")
        check("a critical lane is not integrated until a person approves it",
              r.entry("worktree-k").get("status") == "waiting" and not os.path.exists(os.path.join(r.dir, "k.txt")),
              out)
        r.q("approve", "worktree-k", tty=True)
        for _ in range(100):
            if r.entry("worktree-k").get("status") == "done":
                break
            time.sleep(0.1)
        check("…and is, once approved", r.entry("worktree-k").get("status") == "done")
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
        check("…and the lane is closed afterwards",
              not os.path.isdir(wt) and "claude rm idself" in r.claude_calls(), r.claude_calls()[-300:])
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
        check("the model is told of the freeze once, and told not to repair a deploy itself",
              "FROZEN" in first and "do not try to repair" in first and "FROZEN" not in second,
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
        for c in ("git push origin worktree-a", "git push -u origin feat/x", "git status"):
            check("while the queue holds its lock, `%s` is not" % c, not denied(c))
        holder.kill()
        holder.wait()
        check("with the lock free, a push to the base is not refused by the queue",
              not denied("git push origin main"))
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


def run():
    cases = [case_two_lanes_integrate_in_order, case_lock, case_conflict_starts_a_fix_and_moves_on,
             case_red_gate, case_freeze_and_thaw, case_after_step_failure_freezes,
             case_dirty_main_checkout_pauses, case_critical_waits_for_a_person,
             case_resume_after_merge, case_uncommitted_lane_is_refused, case_lane_integrates_itself,
             case_surfaces, case_no_push_to_base_beside_the_queue, case_exclusive_waits_for_the_lock]
    for c in cases:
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
                print("       " + detail.replace("\n", "\n       ")[:1500])
    print("%d check(s), %d failed" % (len(RESULTS), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
