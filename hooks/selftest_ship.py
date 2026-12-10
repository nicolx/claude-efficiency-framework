#!/usr/bin/env python3
"""Selftest for hooks/ship.py and the two readers of its diary.

    python3 hooks/ship.py --selftest

Every case runs the real scripts as subprocesses — ship.py as the model would
launch it, prompt-reminder.py with the payload Claude Code sends, statusline.py
as Claude Code renders it — and asserts on what they printed AND on the diary
they left behind. The notification payloads have the shape measured in § 26 of
docs/verified-platform-behaviour.md. Each project is a real git repository in a
temporary directory, so the diary lands where it lands in production: in the
repository's common git directory.

A guard without a case that shows it firing is decorative (CLAUDE.md rule 4).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHIP = os.path.join(HERE, "ship.py")
PROMPT = os.path.join(HERE, "prompt-reminder.py")
STATUSLINE = os.path.join(HERE, "statusline.py")

sys.path.insert(0, HERE)
import ship  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))


class Repo:
    def __init__(self, policy=True):
        self.root = tempfile.mkdtemp(prefix="ship-selftest-")
        self.dir = os.path.join(self.root, "repo")
        os.makedirs(self.dir)
        self.git("init", "-q", "-b", "main")
        if policy:   # committed, as in production, so every worktree has it
            os.makedirs(os.path.join(self.dir, ".efficiency"))
            with open(os.path.join(self.dir, ".efficiency", "policy.md"), "w") as fh:
                fh.write("---\ngate: \"true\"\n---\n")
            self.git("add", ".efficiency/policy.md")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i")
        self.env = dict(os.environ, CLAUDE_PROJECT_DIR=self.dir, NO_COLOR="1", COLUMNS="160")
        self.env.pop("EFFICIENCY_SHIP_DIR", None)

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), cwd=cwd or self.dir, capture_output=True,
                              text=True, timeout=30)

    def worktree(self, name):
        path = os.path.join(self.root, name)
        self.git("worktree", "add", "-q", path, "-b", name)
        return path

    def ship(self, command, label="push", cwd=None):
        """Run ship.py and keep its stdout in a file, as run_in_background does."""
        out = os.path.join(self.root, "task-%d.output" % len(os.listdir(self.root)))
        with open(out, "w") as fh:
            done = subprocess.run([sys.executable, SHIP, "--label", label, "--", command],
                                  cwd=cwd or self.dir, stdout=fh, stderr=subprocess.STDOUT,
                                  env=self.env, timeout=60)
        return done.returncode, out, open(out).read()

    def notification(self, out, status):
        return ("<task-notification>\n<task-id>b1</task-id>\n<tool-use-id>toolu_1</tool-use-id>\n"
                "<output-file>%s</output-file>\n<status>%s</status>\n<summary>Background command "
                "\"push it\" %s</summary>\n</task-notification>" % (out, status, status))

    def prompt(self, text, cwd=None):
        payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s", "prompt": text,
                   "cwd": cwd or self.dir}
        env = dict(self.env, CLAUDE_PROJECT_DIR=cwd or self.dir)
        done = subprocess.run([sys.executable, PROMPT], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=30)
        try:
            return done.returncode, json.loads(done.stdout) if done.stdout.strip() else {}
        except ValueError:
            return done.returncode, {"_raw": done.stdout}

    def statusline(self):
        done = subprocess.run([sys.executable, STATUSLINE],
                              input=json.dumps({"cwd": self.dir}), capture_output=True,
                              text=True, env=self.env, timeout=30)
        return done.stdout

    def records(self):
        return ship.jobs(self.dir)

    def done(self):
        shutil.rmtree(self.root, ignore_errors=True)


def context(out):
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def case_runs_and_records():
    r = Repo()
    code, _, text = r.ship("echo hello-from-job")
    rec = r.records()
    check("a successful job exits 0, prints the marker first, and is recorded ok",
          code == 0 and text.startswith(ship.MARKER + " ") and "hello-from-job" in text
          and len(rec) == 1 and rec[0]["status"] == "ok" and rec[0]["branch"] == "main",
          "code=%s text=%r rec=%r" % (code, text[:120], rec))
    check("the job's output is kept in its log",
          rec and "hello-from-job" in open(rec[0]["log"]).read())
    code, _, _ = r.ship("echo nope; exit 3")
    rec = r.records()
    check("a failing job keeps the command's exit code and is recorded failed",
          code == 3 and rec[0]["status"] == "failed" and rec[0]["exit"] == 3,
          "code=%s rec=%r" % (code, rec[:1]))
    r.done()


def case_diary_is_shared_by_worktrees():
    r = Repo()
    lane = r.worktree("lane-a")
    r.ship("true", cwd=lane)
    main_view = r.records()
    check("a job run in a worktree lands in the repository's common diary",
          len(main_view) == 1 and os.path.realpath(main_view[0]["cwd"]) == os.path.realpath(lane)
          and main_view[0]["branch"] == "lane-a"
          and os.path.realpath(ship.jobs_dir(lane)) == os.path.realpath(ship.jobs_dir(r.dir)),
          "records=%r" % main_view)
    r.done()


def case_diary_never_changes_the_exit_code():
    r = Repo()
    blocker = os.path.join(r.root, "not-a-dir")
    open(blocker, "w").close()
    r.env["EFFICIENCY_SHIP_DIR"] = os.path.join(blocker, "jobs")   # cannot be created
    code, _, text = r.ship("echo still-runs; exit 5")
    check("an unwritable diary still runs the command and keeps its exit code",
          code == 5 and "still-runs" in text, "code=%s text=%r" % (code, text))
    r.done()


def case_success_notification_is_swallowed():
    r = Repo()
    _, out, _ = r.ship("echo ok")
    code, res = r.prompt(r.notification(out, "completed"))
    check("a successful ship job's notification is blocked, with a ✓ line as the reason",
          code == 0 and res.get("decision") == "block" and res.get("reason", "").startswith("✓ push"),
          "res=%r" % res)
    check("and it is marked reported", r.records()[0].get("reported") is True)
    r.done()


def case_failure_notification_goes_through():
    r = Repo()
    _, out, _ = r.ship("echo rejected-by-remote; exit 1")
    code, res = r.prompt(r.notification(out, "failed"))
    ctx = context(res)
    check("a failed ship job's notification is not blocked, and carries the log",
          code == 0 and res.get("decision") != "block" and "rejected-by-remote" in ctx
          and "`push` failed" in ctx, "res=%r" % res)
    code, res = r.prompt("what's next?")
    check("a failure delivered by its notification is not delivered a second time",
          "`push`" not in context(res), "ctx=%r" % context(res)[:200])
    r.done()


def case_foreign_notification_is_untouched():
    r = Repo()
    out = os.path.join(r.root, "foreign.output")
    with open(out, "w") as fh:
        fh.write("some test runner output\nall green\n")
    code, res = r.prompt(r.notification(out, "completed"))
    check("a background command that is not a ship job is never swallowed",
          code == 0 and res.get("decision") != "block" and "background job" not in context(res),
          "res=%r" % res)
    r.done()


def case_unheard_failure_is_brought_up_once():
    r = Repo()
    r.ship("exit 2")   # no notification ever arrives: its session had ended
    code, res = r.prompt("hello")
    first = context(res)
    code, res = r.prompt("hello again")
    check("a failure no session heard about is brought up at the next prompt, once",
          "failed while no session was listening" in first and "`push`" not in context(res),
          "first=%r second=%r" % (first[:200], context(res)[:200]))
    r.done()


def case_interrupted_job():
    r = Repo()
    d = ship.jobs_dir(r.dir)
    os.makedirs(d)
    dead = subprocess.Popen(["true"])
    dead.wait()
    import socket
    import time
    ship.write(os.path.join(d, "x.json"), {
        "id": "x", "label": "deploy", "cmd": "./deploy.sh", "cwd": r.dir, "branch": "main",
        "host": socket.gethostname(), "pid": dead.pid, "started": time.time(), "status": "running",
        "log": ""})
    code, res = r.prompt("hello")
    check("a job whose process died without an outcome reads as interrupted, and is reported",
          "was interrupted before it finished" in context(res) and "`deploy`" in context(res),
          "ctx=%r" % context(res)[:300])
    r.done()


def case_other_lanes_failure_stays_there():
    r = Repo()
    lane = r.worktree("lane-b")
    r.ship("exit 1", cwd=lane)
    code, res = r.prompt("hello")
    check("a live lane's failure is not reported in another lane's session",
          "`push`" not in context(res), "ctx=%r" % context(res)[:200])
    code, res = r.prompt("hello", cwd=lane)
    check("and it is reported in its own", "`push`" in context(res), "ctx=%r" % context(res)[:200])
    r.done()


def case_superseded_and_dismissed():
    r = Repo()
    r.ship("exit 1", label="push")
    r.ship("true", label="push")
    check("a failure is closed by a later success of the same job in the same place",
          ship.open_failures(r.records()) == [])
    r.ship("exit 1", label="deploy")
    jid = r.records()[0]["id"]
    subprocess.run([sys.executable, SHIP, "--dismiss", jid], cwd=r.dir, env=r.env,
                   capture_output=True, timeout=30)
    check("a dismissed failure is no longer open", ship.open_failures(r.records()) == [])
    r.done()


def case_status_line():
    r = Repo()
    quiet = r.statusline()
    r.ship("exit 1", label="push")
    red = r.statusline()
    r.ship("true", label="push")
    after = r.statusline()
    check("the status line says nothing about shipping when all is well, and names a failure",
          "background" not in quiet and "🔴 failed in background: push (main)" in red
          and "background" not in after, "quiet=%r red=%r after=%r" % (quiet, red, after))
    r.done()


def case_no_policy_no_noise():
    r = Repo(policy=False)
    r.ship("exit 1")
    code, res = r.prompt("hello")
    check("in a project that never adopted the framework, an unheard failure is not raised",
          code == 0 and res == {}, "res=%r" % res)
    r.done()


CASES = [case_runs_and_records, case_diary_is_shared_by_worktrees,
         case_diary_never_changes_the_exit_code, case_success_notification_is_swallowed,
         case_failure_notification_goes_through, case_foreign_notification_is_untouched,
         case_unheard_failure_is_brought_up_once, case_interrupted_job,
         case_other_lanes_failure_stays_there, case_superseded_and_dismissed, case_status_line,
         case_no_policy_no_noise]


def run():
    for c in CASES:
        try:
            c()
        except Exception as exc:   # a crashing case is a failing case, not a crashing suite
            check(c.__name__, False, "raised %r" % exc)
    failed = [r for r in RESULTS if not r[1]]
    for name, ok, detail in RESULTS:
        print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "\n      " + detail))
    print("%d check(s), %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
