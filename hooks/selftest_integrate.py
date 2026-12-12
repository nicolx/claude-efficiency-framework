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

# A selftest must never raise a banner on the developer's screen; the cases that test the
# notifier name their own (EFFICIENCY_NOTIFIER) and clear this.
os.environ.setdefault("EFFICIENCY_NO_NOTIFY", "1")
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
        check("…and the refusal says a session started before the plugin update is the cause, and a fresh one fixes it",
              "before the plugin was updated" in out and "fresh session" in out, out)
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
    check("a `Verdict:` label, with markdown around it, still records the verdict, last line only",
          vals == ["PASS", "PASS", "PASS", "CHANGES REQUESTED", "CHANGES REQUESTED", None], repr(vals))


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
              json.dumps(e)[:400] + out)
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
        detail = json.dumps(e)[:400] + " | " + r.claude_calls()[-300:]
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
            # removed what it may; `prune` is the same sweep, asked for.
            code, out = r.q("prune")
            check("prune reports and succeeds", code == 0 and out.startswith("pruned"), out)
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
        check("a session whose branch landed is told to leave its worktree with keep",
              code == 0 and told(out) and 'action "keep"' in out and "integrate.py prune" in out, out)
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


def run():
    cases = [case_two_lanes_integrate_in_order, case_lock, case_conflict_starts_a_fix_and_moves_on,
             case_red_gate, case_freeze_and_thaw, case_after_step_failure_freezes, case_notifications_on_landing_and_on_freeze, case_wait_reports_a_stop,
             case_dirty_main_checkout_pauses, case_critical_integrates_without_a_person,
             case_resume_after_merge, case_uncommitted_lane_is_refused, case_lane_integrates_itself,
             case_close_does_not_kill_its_own_runner, case_verdict_label, case_resumed_runner_finds_the_lane_closed,
             case_surfaces, case_no_push_to_base_beside_the_queue, case_exclusive_waits_for_the_lock, case_release_trusts_the_queue_gate,
             case_prune_landed_worktrees, case_session_is_told_to_leave_a_landed_worktree, case_diverged_base_recovers,
             case_local_commits_are_not_the_queues_to_rebase]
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
