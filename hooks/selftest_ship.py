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

# A selftest must never raise a banner on the developer's screen; the cases that test the
# notifier name their own (EFFICIENCY_NOTIFIER) and clear this.
os.environ.setdefault("EFFICIENCY_NO_NOTIFY", "1")
import shutil
import subprocess
import sys
import tempfile
import time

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
    def __init__(self, policy=True, after=""):
        self.root = tempfile.mkdtemp(prefix="ship-selftest-")
        self.dir = os.path.join(self.root, "repo")
        os.makedirs(self.dir)
        self.git("init", "-q", "-b", "main")
        if policy:   # committed, as in production, so every worktree has it
            os.makedirs(os.path.join(self.dir, ".efficiency"))
            with open(os.path.join(self.dir, ".efficiency", "policy.md"), "w") as fh:
                fh.write("---\ngate: \"true\"\n%s---\n" % after)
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


TIDY = '''after:
  # comments and blank lines inside the list are ignored
  - when: deploy
    run: "echo tidied > tidy.txt"
  - when: deploy
    task: "Prune the feature flags this deploy released"
'''


def by_label(r, label):
    return [x for x in r.records() if x.get("label") == label]


def case_after_run_step():
    r = Repo(after=TIDY)
    code, _, text = r.ship("echo deployed", label="deploy")
    parent = by_label(r, "deploy")[0]
    step = [x for x in r.records() if x.get("after") == parent["id"] and x.get("cmd")]
    check("after a successful job, its `run:` step runs as a job of its own, linked by `after`",
          code == 0 and os.path.exists(os.path.join(r.dir, "tidy.txt"))
          and len(step) == 1 and step[0]["status"] == "ok",
          "code=%s steps=%r text=%r" % (code, step, text[-300:]))
    todo = ship.open_todos(r.records())
    check("and its `task:` step is recorded todo, and named in the job's own output",
          len(todo) == 1 and todo[0]["after"] == parent["id"]
          and "Prune the feature flags" in text and "--done %s" % todo[0]["id"] in text,
          "todo=%r" % todo)
    r.done()


def case_after_not_on_failure():
    r = Repo(after=TIDY)
    code, _, text = r.ship("exit 4", label="deploy")
    check("a job that fails triggers none of its steps, and keeps its exit code",
          code == 4 and not os.path.exists(os.path.join(r.dir, "tidy.txt"))
          and len(r.records()) == 1 and "after `deploy`" not in text and "--done" not in text,
          "code=%s records=%r" % (code, r.records()))
    r.done()


def case_after_success_not_swallowed():
    r = Repo(after=TIDY)
    _, out, _ = r.ship("echo deployed", label="deploy")
    code, res = r.prompt(r.notification(out, "completed"))
    ctx = context(res)
    check("a success that left a step to do is not swallowed: the turn carries the step",
          code == 0 and res.get("decision") != "block" and ctx.count("Prune the feature flags") == 1
          and "already approved" in ctx, "res=%r" % res)
    code, res = r.prompt("next")
    check("a step delivered with its notification is not delivered a second time",
          "Prune the feature flags" not in context(res), "ctx=%r" % context(res)[:300])
    tid = ship.open_todos(r.records())[0]["id"]
    subprocess.run([sys.executable, SHIP, "--done", tid], cwd=r.dir, env=r.env,
                   capture_output=True, timeout=30)
    check("`--done` closes a task step", ship.open_todos(r.records()) == [])
    _, out, _ = r.ship("echo pushed", label="push")
    code, res = r.prompt(r.notification(out, "completed"))
    check("a job no step is declared after is still swallowed",
          res.get("decision") == "block", "res=%r" % res)
    r.done()


def case_after_failed_step():
    r = Repo(after='after:\n  - when: deploy\n    run: "echo tidy-broke; exit 7"\n'
                   '  - when: deploy\n    run: "echo second > second.txt"\n')
    code, out, _ = r.ship("echo deployed", label="deploy")
    todo = ship.open_todos(r.records())
    check("a failing `run:` step stops the chain: the job keeps exit 0, later steps wait for the model",
          code == 0 and not os.path.exists(os.path.join(r.dir, "second.txt"))
          and len(todo) == 1 and "second.txt" in todo[0].get("run", ""),
          "code=%s todo=%r" % (code, todo))
    code, res = r.prompt(r.notification(out, "completed"))
    ctx = context(res)
    check("and the success notification goes through carrying the step's failure and its log",
          res.get("decision") != "block" and "failed after `deploy` succeeded" in ctx
          and "tidy-broke" in ctx and "--step" in ctx, "ctx=%r" % ctx[:400])
    r.done()


def case_after_match_on_command():
    r = Repo(after='after:\n  - when: deploy\n    match: "deploy.sh"\n    task: "Tidy up"\n')
    r.ship("echo ./deploy.sh --prod", label="ship-it")
    check("`match:` triggers a step on the command, whatever label the model chose",
          len(ship.open_todos(r.records())) == 1, "records=%r" % r.records())
    r.done()


def case_after_steps_do_not_chain():
    r = Repo(after='after:\n  - when: deploy\n    match: "echo"\n    run: "echo again"\n')
    r.ship("echo deployed", label="deploy")
    check("a step never triggers steps of its own, even when its command matches",
          len(r.records()) == 2, "records=%r" % [x.get("label") for x in r.records()])
    r.done()


def case_after_unheard_and_malformed():
    r = Repo(after='after:\n  - when: deploy\n    task: "Tidy up"\n'
                   '  - when: deploy\n    run: "true"\n    task: "both"\n')
    code, _, text = r.ship("true", label="deploy")
    check("a malformed step is named, never fatal: the job still exits 0 and the good step stands",
          code == 0 and "after: step 2 needs" in text and len(ship.open_todos(r.records())) == 1,
          "code=%s text=%r" % (code, text[-300:]))
    line = r.statusline()
    check("an open step is on the status line", "📝 to do after shipping: deploy→Tidy up" in line,
          "line=%r" % line)
    _, first = r.prompt("hello")
    _, second = r.prompt("hello again")
    check("a step whose notification never arrived is brought up at the next prompt, once",
          "Tidy up" in context(first) and "Tidy up" not in context(second),
          "first=%r second=%r" % (context(first)[:300], context(second)[:300]))
    r.done()


def case_after_parser():
    r = Repo(after='after:\n  - when: deploy        # trigger\n    match: "fly deploy"   # net\n'
                   '    run: "echo quoted > q.txt"   # inline comment\n  -\n    when: deploy\n'
                   '    task: \'Tidy # not a comment\'\n')
    steps, problems = ship.after_steps(os.path.join(r.dir, ".efficiency", "policy.md"))
    check("the parser takes a quoted value with an inline comment, and a step opened by a bare dash",
          problems == [] and len(steps) == 2 and steps[0]["match"] == "fly deploy"
          and steps[0]["run"] == "echo quoted > q.txt" and steps[1]["task"] == "Tidy # not a comment",
          "steps=%r problems=%r" % (steps, problems))
    r.done()


def case_after_rerun_does_not_chain():
    r = Repo(after='after:\n  - when: deploy\n    match: "deploy"\n    run: "echo deploy-cleanup; exit 3"\n'
                   '  - when: deploy\n    run: "echo tidy"\n')
    r.ship("echo deployed", label="deploy")
    failed = [x for x in r.records() if x.get("status") == "failed"][0]
    n = len(r.records())
    done = subprocess.run([sys.executable, SHIP, "--step", failed["id"], "--", "echo deploy-cleanup"],
                          cwd=r.dir, env=r.env, capture_output=True, text=True, timeout=60)
    check("a failed step re-run with --step closes the failure and triggers no steps, though it matches",
          done.returncode == 0 and len(r.records()) == n + 1 and ship.open_failures(r.records()) == []
          and r.records()[0].get("after") == failed["after"],
          "records=%r" % [(x.get("label"), x.get("status")) for x in r.records()])
    r.ship("echo deploy-cleanup", label=failed["label"])
    check("and a step re-run under its own label by hand triggers none either",
          len(r.records()) == n + 2, "records=%r" % [(x.get("label"), x.get("status")) for x in r.records()])
    r.done()


def case_after_prompt_before_notification():
    r = Repo(after=TIDY)
    _, out, _ = r.ship("echo deployed", label="deploy")
    _, first = r.prompt("hi")
    code, res = r.prompt(r.notification(out, "completed"))
    check("a step delivered at a prompt before its notification is not delivered again, "
          "and the notification is swallowed", "Prune the feature flags" in context(first)
          and res.get("decision") == "block", "first=%r res=%r" % (context(first)[:200], res))
    r.done()


def case_after_policy_in_subdirectory():
    r = Repo(policy=False)
    app = os.path.join(r.dir, "app", ".efficiency")
    os.makedirs(app)
    with open(os.path.join(app, "policy.md"), "w") as fh:
        fh.write('---\nafter:\n  - when: deploy\n    task: "Tidy app"\n---\n')
    r.ship("true", label="deploy", cwd=os.path.dirname(app))
    check("a project adopted in a subdirectory of its repository has its own policy's steps",
          len(ship.open_todos(r.records())) == 1, "records=%r" % r.records())
    r.done()


PRETOOL = os.path.join(HERE, "autopilot-pretool.py")
AFTER_PUSH = 'after:\n  - when: push\n    task: "Note it"\n'


def pretool(r, command, cwd=None, mode="default"):
    """The PreToolUse hook on a Bash call, as Claude Code invokes it: its decision, or None."""
    payload = {"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash",
               "tool_input": {"command": command}, "cwd": cwd or r.dir, "permission_mode": mode}
    done = subprocess.run([sys.executable, PRETOOL], input=json.dumps(payload), capture_output=True,
                          text=True, env=r.env, timeout=30)
    try:
        out = json.loads(done.stdout)["hookSpecificOutput"]
        return out["permissionDecision"], out.get("permissionDecisionReason", "")
    except (ValueError, KeyError):
        return None, done.stdout + done.stderr


def ship_policy_repo(ship_block="ship:\n  background: on\n", after=""):
    # These cases are about where a push goes, in a repository that is its own
    # main checkout: session isolation (§ 31) would answer `git commit` there
    # first, and is covered in selftest_lanes.py.
    return Repo(after=ship_block + after + "lanes:\n  isolate_sessions: off\n")


def case_direct_push_is_routed_to_ship():
    r = ship_policy_repo()
    decision, reason = pretool(r, "git push origin main")
    check("a direct `git push` is denied where the policy ships in the background",
          decision == "deny", "decision=%r reason=%r" % (decision, reason))
    check("the refusal gives the ship.py command with the original one inside it",
          "python3 .efficiency/ship.py --label push -- 'git push origin main'" in reason
          and "run_in_background" in reason and "ship.foreground" in reason, reason)
    decision, reason = pretool(r, "git add -A && git commit -m 'it'\"'\"'s done' && git push")
    check("a commit and push together is denied with the label commit+push, quoting intact",
          decision == "deny" and "--label commit+push -- 'git add -A && git commit -m '\\''it'\\''"
          in reason, reason)
    for command in ("cd sub && git push", "(git fetch; git push)", "FOO=1 git -C . push origin HEAD",
                    "bash -c 'git push origin HEAD'", "echo hi\ngit push",
                    "env GIT_TRACE=1 git push"):
        decision, reason = pretool(r, command)
        check("a push as a command is recognised: %r" % command, decision == "deny", reason)
    r.done()


def case_deny_beats_auto_allow():
    r = ship_policy_repo()
    decision, _ = pretool(r, "git status")
    allowed = decision == "allow"
    decision, _ = pretool(r, "git push")
    check("the refusal wins over the allow the same hook gives safe Bash commands",
          allowed and decision == "deny", "status allowed=%r push=%r" % (allowed, decision))
    r.done()


def case_shipped_and_mentioned_pushes_pass():
    r = ship_policy_repo(after=AFTER_PUSH)
    for command in ("python3 .efficiency/ship.py --label push -- 'git push origin HEAD'",
                    "python3 .efficiency/ship.py --step 20261210-000000-abcd 'git push'",
                    "python3 .efficiency/ship.py --label push -- git push origin HEAD",
                    "python3 .efficiency/integrate.py exclusive --label release -- 'git push --tags'",
                    'grep "git push" README.md', "bash scripts/release.sh", "echo git push",
                    "git push --dry-run origin main", "git log --grep push",
                    "python3.12 - <<'PY'\nx = (\ngit push origin main\n)\nPY",
                    "python3 - <<'PY'\ncommand = (\ngit push origin main\n)\nPY"):
        decision, reason = pretool(r, command)
        check("not a direct push, passes: %r" % command, decision != "deny", reason)
    r.done()


def case_push_in_a_heredoc_the_shell_runs():
    r = ship_policy_repo(after=AFTER_PUSH)
    for command in ("bash <<'SH'\ngit push origin main\nSH", "python3 - <<'PY'\nx = 1\nPY\ngit push origin main"):
        decision, _reason = pretool(r, command)
        check("a push the shell runs is still caught: %r" % command, decision == "deny")
    r.done()


def case_push_passes_when_nothing_wants_it_shipped():
    r = ship_policy_repo(ship_block="ship:\n  background: off\n")
    decision, reason = pretool(r, "git push origin main")
    check("with ship.background off and no after: step, a push passes",
          decision != "deny", reason)
    r.done()
    r = ship_policy_repo(ship_block="ship:\n  background: off\n",
                         after='after:\n  - when: deploy\n    task: "Tidy"\n')
    decision, reason = pretool(r, "git push origin main")
    check("an after: step for another label does not catch a push",
          decision != "deny", reason)
    r.done()
    r = ship_policy_repo(ship_block="ship:\n  background: off\n", after=AFTER_PUSH)
    decision, reason = pretool(r, "git push origin main")
    check("with ship.background off, an after: step on push still routes it",
          decision == "deny" and "1 step(s) after a push" in reason, reason)
    r.done()
    r = ship_policy_repo(ship_block="ship:\n  background: off\n",
                         after='after:\n  - when: deploy\n    match: "origin prod"\n    run: "true"\n')
    decision, reason = pretool(r, "git push origin prod")
    check("an after: step whose match: is in the command routes it",
          decision == "deny", reason)
    r.done()
    r = Repo(after="lanes:\n  background: off\nship:\n  background: on\n")
    decision, reason = pretool(r, "git push")
    check("only ship.background counts, not a `background:` key of another block",
          decision == "deny", reason)
    r.done()


def case_push_passes_without_a_readable_policy():
    r = Repo(policy=False)
    decision, reason = pretool(r, "git push origin main")
    check("without a policy a push passes", decision != "deny", reason)
    r.done()
    r = ship_policy_repo()
    path = os.path.join(r.dir, ".efficiency", "policy.md")
    os.chmod(path, 0)
    decision, reason = pretool(r, "git push origin main")
    os.chmod(path, 0o644)
    check("with an unreadable policy a push passes", decision != "deny", reason)
    r.done()
    r = ship_policy_repo()
    decision, reason = pretool(r, "git push 'unbalanced")
    check("a command that does not parse passes", decision != "deny", reason)
    r.done()


def case_refusal_names_a_ship_py_that_exists():
    r = ship_policy_repo()
    sub = os.path.join(r.dir, "app")
    os.makedirs(sub)
    shipped = os.path.join(r.dir, ".efficiency", "ship.py")
    shutil.copy(SHIP, shipped)
    decision, reason = pretool(r, "git push", cwd=sub)
    check("from a subdirectory the refusal names ship.py by its absolute path",
          decision == "deny" and "python3 %s --label push" % os.path.realpath(shipped) in reason,
          reason)
    wt = os.path.join(r.dir, ".claude", "worktrees", "agent-x")
    r.git("worktree", "add", "-q", wt, "-b", "agent-x")
    payload_env = dict(r.env)
    payload = {"hook_event_name": "PreToolUse", "session_id": "s", "tool_name": "Bash",
               "tool_input": {"command": "git push"}, "cwd": wt, "agent_id": "x",
               "permission_mode": "default"}
    done = subprocess.run([sys.executable, PRETOOL], input=json.dumps(payload), capture_output=True,
                          text=True, env=payload_env, timeout=30)
    check("in a subagent's worktree ship.py is put in place and named relatively",
          os.path.isfile(os.path.join(wt, ".efficiency", "ship.py"))
          and "python3 .efficiency/ship.py --label push" in done.stdout, done.stdout)
    r.done()


def case_combined_label_triggers_its_parts():
    r = Repo(after=AFTER_PUSH)
    r.ship("true", label="commit+push")
    check("a commit+push job fires a `when: push` step",
          len(ship.open_todos(r.records())) == 1, "records=%r" % r.records())
    r.done()


def parent_of(pid):
    """The parent pid of `pid`, from ps; None when it cannot be read (gone, no ps)."""
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        return int(out) if out else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def case_detach_reparents_the_child():
    """ship.detach must leave the child a child of pid 1, not of the caller or of any intermediate
    that is still alive (§ 26 `stopkill`: `claude stop` kills the tree of the Bash call)."""
    tmp = tempfile.mkdtemp(prefix="detach-")
    try:
        out = os.path.join(tmp, "ppid")
        prog = ("import os, time; time.sleep(1); "
                "open(%r, 'w').write('%%d %%d' %% (os.getpid(), os.getppid()))" % out)
        pid = ship.detach([sys.executable, "-c", prog], cwd=tmp)
        for _ in range(100):
            if os.path.exists(out) and open(out).read().strip().count(" "):
                break
            time.sleep(0.1)
        got = open(out).read().split() if os.path.exists(out) else []
        child, ppid = (int(got[0]), int(got[1])) if len(got) == 2 else (None, None)
        check("detach: starts the child and returns its pid", pid is not None and pid == child,
              "pid=%r child=%r" % (pid, child))
        check("detach: the child is not a child of the caller", ppid is not None and ppid != os.getpid(),
              "ppid=%r caller=%r" % (ppid, os.getpid()))
        # Not "ppid == 1": under a child subreaper (systemd --user, some containers) an orphan
        # goes to the subreaper. What matters is that its parent is no descendant of the caller,
        # i.e. neither the caller nor the intermediate the caller started (G-DETACH-SUBREAPER).
        grand = parent_of(ppid) if ppid and ppid > 1 else None
        check("detach: the child's parent is not the intermediate", ppid is not None
              and (ppid <= 1 or grand != os.getpid()), "ppid=%r its parent=%r caller=%r"
              % (ppid, grand, os.getpid()))
        check("detach: a command that cannot start returns None, never raises",
              ship.detach(["/nonexistent/binary-xyz"], cwd=tmp) is None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def world(extra="", **kw):
    """A repo whose `deploy` step appends to live.txt, with what each case declares on top."""
    r = Repo(after='after:\n  - when: integrate\n    label: deploy\n    run: "echo $EFFICIENCY_FROM..$EFFICIENCY_TO '
                   '>> $LIVE"\n' + "".join("    %s: %s\n" % kv for kv in kw.items()) + extra)
    r.live = r.env["LIVE"] = os.path.join(r.root, "live.txt")
    return r


def lines_of(path):
    return open(path).read().split() if os.path.exists(path) else []


def commit(r, name, text="x\n"):
    os.makedirs(os.path.dirname(os.path.join(r.dir, name)), exist_ok=True)
    with open(os.path.join(r.dir, name), "w") as fh:
        fh.write(text)
    r.git("add", "-A")
    r.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", name)
    return r.git("rev-parse", "HEAD").stdout.strip()


def last(r, label):
    return max((x for x in r.records() if x.get("label") == label), key=lambda x: x["started"])


def case_step_paths_and_span():
    r = world(paths='"src/** Makefile"')
    a = commit(r, "src/a.txt")
    r.ship("true", label="integrate")
    check("with nothing delivered yet the step runs, and is told it does not know since when",
          lines_of(r.live) == [".." + a], lines_of(r.live))
    commit(r, "notes/n.md")
    _, _, text = r.ship("true", label="integrate")
    check("a change outside `paths` does not deploy, and the diary says why",
          len(lines_of(r.live)) == 1 and last(r, "deploy")["status"] == "skipped", text)
    b = commit(r, "src/deep/b.txt")
    r.ship("true", label="integrate")
    check("the next one that does is given everything since the last SUCCESS",
          lines_of(r.live)[1:] == ["%s..%s" % (a, b)], lines_of(r.live))
    r.done()


def case_step_verify_and_rollback():
    r = world(verify='"test ! -e broken"', rollback='"rm broken; echo back >> $LIVE"')
    commit(r, "broken")
    r.ship("true", label="integrate")
    rec = last(r, "deploy")
    check("a deploy its `verify` refuses is rolled back, and is a failure though its command was green",
          lines_of(r.live)[-1:] == ["back"] and rec["status"] == "failed" and "rolled back" in rec.get("note", ""), rec)
    check("…reported once, not once per command", [x["label"] for x in ship.open_failures(r.records())] == ["deploy"],
          ship.open_failures(r.records()))
    check("…and what it carried is still undelivered", not (ship.read(os.path.join(
        r.dir, ".git", "efficiency", "delivered.json")) or {}).get("deploy"))
    r.done()
    r = world(verify='"false"')
    r.ship("true", label="integrate")
    check("with no `rollback` a red `verify` says what is live is broken",
          "BROKEN" in last(r, "deploy").get("note", "") and last(r, "deploy")["status"] == "failed", r.records())
    r.done()
    r = world(verify='"false"', rollback='"true"')
    r.ship("true", label="integrate")
    check("a rollback that does not bring `verify` back is not called one",
          "BROKEN" in last(r, "deploy").get("note", ""), last(r, "deploy"))
    r.done()
    r = world(rollback='"true"')
    _, _, text = r.ship("true", label="integrate")
    check("a `rollback` with nothing to decide on it is named", "no `verify`" in text, text)
    r.done()


def case_step_that_cannot_be_undone():
    r = world(safe_if='"! test -e drops || { echo it drops the orders table; false; }"',
              extra='  - when: integrate\n    label: tidy\n    run: "echo tidy >> $LIVE"\n')
    commit(r, "src/a.txt")
    r.ship("true", label="integrate")
    check("what can be undone deploys with nobody asked", len(lines_of(r.live)) == 2, lines_of(r.live))
    commit(r, "drops")
    _, _, text = r.ship("true", label="integrate")
    asked = last(r, "deploy")
    check("what cannot is not run, nor is what follows it, and the developer is asked with the check's words",
          len(lines_of(r.live)) == 2 and "was NOT run" in text and "drops the orders table" in text
          and asked.get("confirm") and last(r, "tidy")["status"] == "todo", text)

    def step(rec, cwd):
        p = subprocess.run([sys.executable, SHIP, "--step", rec["id"], "--", rec["run"]], cwd=cwd, env=r.env,
                           capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr
    commit(r, "drops", "and the invoices")
    tidy = last(r, "tidy")
    code, out = step(tidy, r.dir)
    check("what follows it is refused too, until it has run", code != 0 and len(lines_of(r.live)) == 2, out)
    code, out = step(asked, r.dir)
    check("a yes does not cover what landed after the question: it is asked again",
          code != 0 and len(lines_of(r.live)) == 2 and "was NOT run" in out, out)
    asked = last(r, "deploy")
    wt = r.worktree("elsewhere")
    with open(os.path.join(wt, "n"), "w") as fh:
        fh.write("n")
    r.git("add", "-A", cwd=wt)
    r.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "n", cwd=wt)
    code, out = step(asked, wt)
    head = r.git("rev-parse", "HEAD").stdout.strip()
    check("the yes runs it from the main checkout, though the session is in a worktree",
          code == 0 and lines_of(r.live)[-1].endswith(".." + head), "%s %s" % (out, lines_of(r.live)))
    code, out = step(tidy, wt)
    check("…and then what follows it runs", code == 0 and lines_of(r.live)[-1] == "tidy", out)
    check("…and closes the question", not [x for x in ship.open_todos(r.records()) if x.get("confirm")],
          ship.open_todos(r.records()))
    r.done()


def case_step_left_for_later_keeps_its_safety():
    r = world(safe_if='"false"', extra='  - when: integrate\n    label: site\n    verify: "false"\n'
              '    run: "echo site-$PWD >> $LIVE"\n')
    r.ship("true", label="integrate")
    asked, site = last(r, "deploy"), last(r, "site")
    subprocess.run([sys.executable, SHIP, "--done", asked["id"]], cwd=r.dir, env=r.env, timeout=60)
    wt = r.worktree("w")
    lock = os.path.join(r.dir, ".git", "efficiency", "queue", "lock")
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    holder = subprocess.Popen(["sleep", "3"])
    ship.write(lock, {"pid": holder.pid, "host": __import__("socket").gethostname(), "since": time.time()})
    p = subprocess.Popen([sys.executable, SHIP, "--step", site["id"], "--", site["run"]], cwd=wt, env=r.env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    waited = lines_of(r.live)
    holder.wait()
    code = p.wait(timeout=60)
    check("a step run later waits for the integration lock", waited == [], waited)
    check("…runs in the main checkout, and its `verify` still decides",
          lines_of(r.live) == ["site-" + os.path.realpath(r.dir)] and code != 0
          and "BROKEN" in last(r, "site").get("note", ""), "%s %s" % (lines_of(r.live), code))
    r.done()
    r = world(safe_if='"sleep 30"', extra='  - when: integrate\n    label: site\n    run: "true"\n')
    r.env["EFFICIENCY_SAFE_IF_LIMIT"] = "1"
    start = time.time()
    r.ship("true", label="integrate")
    check("a check that never answers has not passed", time.time() - start < 20 and lines_of(r.live) == []
          and "did not answer" in last(r, "deploy").get("why", ""), last(r, "deploy"))
    subprocess.run([sys.executable, SHIP, "--dismiss", last(r, "deploy")["id"]], cwd=r.dir, env=r.env, timeout=60)
    check("a no closes the step and what follows it", ship.open_todos(r.records()) == [], r.records())
    r.done()


def case_question_reaches_a_session_in_a_worktree():
    r = world(safe_if='"false"')
    r.ship("true", label="integrate")
    out = r.prompt("hello", cwd=r.worktree("w")) if hasattr(r, "prompt") else None
    check("the question reaches whichever session speaks next, in a worktree too", out and "was NOT run" in str(out), out)
    r.done()


def case_options_are_never_run_as_commands():
    r = Repo()
    r.ship("true")   # a record to dismiss, and a diary that is not empty

    def call(*args):
        p = subprocess.run([sys.executable, SHIP] + list(args), cwd=r.dir, env=r.env,
                           capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def diary():
        d = ship.jobs_dir(r.dir)
        return {n: open(os.path.join(d, n)).read() for n in sorted(os.listdir(d))}

    before, ran = diary(), os.path.join(r.dir, "ran")
    forms = ("--label", "--step", "--dismiss", "--done", "--help", "activity.py")
    for args in (["--help"], ["-h"], ["--label", "push", "--help"], ["--label", "--help"],
                 ["--step", "x", "-h"], ["--dismiss", "--help"], ["--done", "-h"],
                 ["--help", "--", "touch ran"]):
        code, out, err = call(*args)
        check("%s prints every form on stdout, exits 0 and leaves the diary alone" % " ".join(args),
              code == 0 and all(f in out for f in forms) and not err and diary() == before
              and not os.path.exists(ran), "code=%s out=%r err=%r" % (code, out[:200], err[:200]))
    for named, args in (("--list", ["--list"]), ("-x", ["-x", "--", "touch ran"]),
                        ("--dismiss", ["--dismiss"]), ("--done", ["--done"]),
                        ("--dismiss", ["--dismiss", "a", "b"]), ("--done", ["--done", "--"]),
                        ("--label", ["--label"]), ("--label", ["--label", "--", "touch ran"]),
                        ("--step", ["--step"]), ("--step", ["--step", "--", "touch ran"]),
                        ("--list", ["--label", "push", "--list"]),
                        ("--force", ["--step", "x", "--force", "touch ran"]),
                        ("no command", ["--label", "push"]), ("no command", ["--"]), ("no command", [])):
        code, out, err = call(*args)
        first = (err.splitlines() or [""])[0]
        check("%s is refused by name with the usage on stderr, exit 2, and nothing runs"
              % (" ".join(args) or "(no argument)"),
              code == 2 and named in first and all(f in err for f in forms) and not out
              and diary() == before and not os.path.exists(ran),
              "code=%s out=%r err=%r" % (code, out[:200], err[:200]))

    code, out, _ = call("--", "git", "push", "--help")
    check("what follows `--` is the command, its own --help included",
          r.records()[0]["cmd"] == "git push --help" and code == r.records()[0]["exit"]
          and len(r.records()) == 2, "code=%s rec=%r" % (code, r.records()[:1]))
    for args, command in ((["--label", "push", "echo plain"], "echo plain"),
                          (["echo", "a", "--help"], "echo a --help"),
                          (["--label", "push", "--", "echo", "--list"], "echo --list")):
        code, out, _ = call(*args)
        rec = r.records()[0]
        check("still runs: %s" % " ".join(args),
              code == 0 and rec["cmd"] == command and rec["status"] == "ok", "code=%s rec=%r" % (code, rec))
    r.done()


CASES = [case_options_are_never_run_as_commands, case_push_in_a_heredoc_the_shell_runs, case_step_left_for_later_keeps_its_safety, case_question_reaches_a_session_in_a_worktree,
         case_step_paths_and_span, case_step_verify_and_rollback, case_step_that_cannot_be_undone,
         case_direct_push_is_routed_to_ship, case_deny_beats_auto_allow,
         case_shipped_and_mentioned_pushes_pass, case_push_passes_when_nothing_wants_it_shipped,
         case_push_passes_without_a_readable_policy, case_refusal_names_a_ship_py_that_exists,
         case_combined_label_triggers_its_parts,
         case_after_parser, case_after_rerun_does_not_chain, case_after_prompt_before_notification,
         case_after_policy_in_subdirectory, case_after_run_step, case_after_not_on_failure, case_after_success_not_swallowed,
         case_after_failed_step, case_after_match_on_command, case_after_steps_do_not_chain,
         case_after_unheard_and_malformed,
         case_runs_and_records, case_diary_is_shared_by_worktrees,
         case_diary_never_changes_the_exit_code, case_success_notification_is_swallowed,
         case_failure_notification_goes_through, case_foreign_notification_is_untouched,
         case_unheard_failure_is_brought_up_once, case_interrupted_job,
         case_other_lanes_failure_stays_there, case_superseded_and_dismissed, case_status_line,
         case_no_policy_no_noise, case_detach_reparents_the_child]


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
