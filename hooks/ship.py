#!/usr/bin/env python3
"""ship.py — run a commit, push, PR or deploy in the background, and write down how it ended.

    python3 .efficiency/ship.py --label push -- git push origin HEAD
    python3 .efficiency/ship.py --label "commit+push" -- 'git commit -qm "..." && git push'
    python3 .efficiency/ship.py --dismiss <id>      # a failure the developer has dealt with
    python3 .efficiency/ship.py --done <id>         # an `after:` task step the model has carried out
    python3 .efficiency/ship.py --step <id> -- cmd  # (re-)run an `after:` step: its label, never more steps
    python3 .efficiency/ship.py --help              # this text; jobs under way: .efficiency/activity.py

Only what is on this list is an option. Anything else before `--` that starts with `-` is refused
and nothing runs; without `--`, the command starts at the first word that is not an option.

Launched with the Bash tool's `run_in_background`, it lets the conversation move
on while the push runs. Two platform facts shape it — § 26 of
docs/verified-platform-behaviour.md:

  * a finished background command opens a turn **even when it succeeds**, so a
    green push would cost a turn and an unwanted message. The notification is
    recognised by the marker this script prints first, and
    hooks/prompt-reminder.py swallows it when it succeeded;
  * a job outlives its session, but its notification does not. So the outcome
    is never left to the notification: this script writes it to a diary, and
    the hooks and the status line read the diary.

The diary lives in the repository's **common** git directory, `efficiency/jobs/`,
so every worktree of the repository writes to the same one and it survives a
lane's worktree being removed. Outside git it falls back to `.efficiency/jobs/`.

The same file is the reader the hooks and the status line use: one format, one
place (CLAUDE.md rule 7). session-start.py copies it into `.efficiency/` beside
the status line, because neither the model nor the status line is told where
the plugin lives. Nothing here imports anything outside the standard library,
and the readers never shell out — the status line calls them on every render.

A job that succeeds can have steps declared after it, in the policy's `after:`
list — "after a deploy, always tidy". A `run:` step is a command this script
runs itself, as a job of its own in the same diary: no model, no tokens. A
`task:` step needs judgement, so it is written to the diary as `todo` and handed
to the model, here in the output and through hooks/prompt-reminder.py when the
job ran in the background. Steps run in the order declared; the first step that
fails, or the first `task:`, ends what this script does alone, and everything
from there on is the model's, in order. One record per step, linked to the job
that triggered it by `after`, so a release queue can resume from the step that
stopped.

The exit code is the command's own. A defect of the diary never changes it: a
broken record costs a report, a changed exit code would lie about the push.
"""

import contextlib
import fnmatch
import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time

MARKER = "efficiency-ship"
KEEP_DAYS = 7
TAIL = 30   # log lines quoted back to the model when a job fails


# ── detached spawns ──────────────────────────────────────────────────────────

_DETACH = ("import subprocess, sys; "
           "p = subprocess.Popen(sys.argv[1:], start_new_session=True, close_fds=True, "
           "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
           "sys.stdout.write(str(p.pid)); sys.stdout.flush()")


def detach(argv, cwd=None, env=None, timeout=10):
    """Start `argv` so that it outlives, and is no descendant of, the caller. Returns its pid, or
    None if it could not be started. Never raises: a hook must not die of its own spawn.

    `start_new_session` alone leaves the child a child of the caller while the caller lives, and
    `claude stop` kills the process tree of the Bash call in flight, setsid or not (§ 26,
    `stopkill`). So a short-lived intermediate starts the child and exits at once: the child is
    reparented to pid 1. stdio of the child is /dev/null."""
    argv = [str(a) for a in argv]
    try:
        p = subprocess.Popen([sys.executable, "-c", _DETACH] + argv, cwd=cwd, env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Never leave a child nobody knows about: stop the intermediate, then take the pid it
            # may already have printed. A caller that gets None starts nothing in its place.
            p.kill()
            out, _ = p.communicate()
        return int(out.decode().strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


# ── where the diary is ───────────────────────────────────────────────────────

def common_dir(project):
    """The repository's common git directory, read from files only.

    A worktree's `.git` is a file naming its private git dir, which holds a
    `commondir` file pointing at the shared one. No `git` subprocess: the status
    line calls this on every render."""
    path = os.path.realpath(project or ".")
    while True:
        dotgit = os.path.join(path, ".git")
        if os.path.isdir(dotgit):
            return dotgit
        if os.path.isfile(dotgit):
            try:
                line = open(dotgit).read().strip()
            except OSError:
                return None
            if not line.startswith("gitdir:"):
                return None
            gitdir = line.split(":", 1)[1].strip()
            if not os.path.isabs(gitdir):
                gitdir = os.path.join(path, gitdir)
            try:
                rel = open(os.path.join(gitdir, "commondir")).read().strip()
            except OSError:
                return os.path.realpath(gitdir)
            return os.path.realpath(rel if os.path.isabs(rel) else os.path.join(gitdir, rel))
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def jobs_dir(project):
    override = os.environ.get("EFFICIENCY_SHIP_DIR")   # the selftest's sandbox
    if override:
        return override
    common = common_dir(project)
    if common:
        return os.path.join(common, "efficiency", "jobs")
    return os.path.join(os.path.realpath(project or "."), ".efficiency", "jobs")


def branch_of(cwd):
    """The branch checked out in `cwd`, read from HEAD, or ''."""
    path = os.path.realpath(cwd)
    while True:
        dotgit = os.path.join(path, ".git")
        head = None
        if os.path.isdir(dotgit):
            head = os.path.join(dotgit, "HEAD")
        elif os.path.isfile(dotgit):
            try:
                line = open(dotgit).read().strip()
                gitdir = line.split(":", 1)[1].strip()
                if not os.path.isabs(gitdir):
                    gitdir = os.path.join(path, gitdir)
                head = os.path.join(gitdir, "HEAD")
            except (OSError, IndexError):
                return ""
        if head:
            try:
                ref = open(head).read().strip()
            except OSError:
                return ""
            return ref[len("ref: refs/heads/"):] if ref.startswith("ref: refs/heads/") else ref[:8]
        parent = os.path.dirname(path)
        if parent == path:
            return ""
        path = parent


# ── the record ───────────────────────────────────────────────────────────────

def write(path, record):
    """Atomic: a reader never sees half a record."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as fh:
        json.dump(record, fh)
    os.replace(tmp, path)


def read(path):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def update(path, **changes):
    record = read(path)
    if record is None:
        return None
    record.update(changes)
    try:
        write(path, record)
    except OSError:
        pass
    return record


def alive(record):
    """Is the job's own process still there? Only answerable on its own host."""
    if record.get("host") != socket.gethostname():
        return True   # another machine's job: assume it is, rather than call it dead
    try:
        os.kill(int(record.get("pid", 0)), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def state(record):
    """ok, failed, running, todo, or interrupted — the last is derived, never written."""
    s = record.get("status")
    if s == "running" and not alive(record):
        return "interrupted"
    return s


def jobs(project):
    """Every record, newest first. Empty on any failure: the caller is a status line."""
    d = jobs_dir(project)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".json")]
    except OSError:
        return []
    out = []
    for n in names:
        r = read(os.path.join(d, n))
        if r:
            r["_path"] = os.path.join(d, n)
            out.append(r)
    out.sort(key=lambda r: r.get("started", 0), reverse=True)
    return out


def open_failures(records):
    """Failed or interrupted jobs nothing has superseded.

    A failure stays open until a LATER job with the same label in the same
    directory succeeds — the push that failed is closed by the push that worked —
    or until it is dismissed. That is the whole lifecycle: no timer quietly
    hides a red push."""
    out, closed = [], set()
    for r in sorted(records, key=lambda r: r.get("started", 0), reverse=True):
        key = (r.get("label"), r.get("cwd"))
        s = state(r)
        if s == "ok":
            closed.add(key)
        elif s in ("failed", "interrupted") and key not in closed and not r.get("dismissed"):
            out.append(r)
    return out


def close_dir(project, cwd, why):
    """Dismiss the open failures of a directory that is being removed. Returns how many.

    A failure is otherwise closed only by a later success in the same directory,
    and a removed worktree never has one: its red line would stay on the status
    line for good. So whoever removes a worktree on evidence that its work is
    settled — landed, or a lane deliberately closed — calls this, and the record
    keeps why it was closed. A directory that merely vanished is not closed here:
    a worktree deleted by hand may still hold the commits its failed push left."""
    target = os.path.realpath(cwd or "")
    n = 0
    for r in open_failures(jobs(project)):
        if r.get("cwd") and os.path.realpath(r["cwd"]) == target:
            if update(r["_path"], dismissed=why) is not None:
                n += 1
    return n


def open_todos(records):
    """`after:` steps handed to the model and not yet done.

    Closed the way a failure is: by a LATER job with the same label in the same
    directory that succeeds — a `run:` step the model re-ran through ship.py —
    by `--done`, or by `--dismiss`."""
    out, closed = [], set()
    for r in sorted(records, key=lambda r: r.get("started", 0), reverse=True):
        key = (r.get("label"), r.get("cwd"))
        if state(r) == "ok":
            closed.add(key)
        elif state(r) == "todo" and key not in closed and not r.get("dismissed"):
            out.append(r)
    out.reverse()   # oldest first: the order the policy declared them in
    return out


def summary(project):
    records = jobs(project)
    running = [r for r in records if state(r) == "running"]
    return running, open_failures(records)


def log_tail(record, n=TAIL):
    try:
        with open(record.get("log", ""), errors="replace") as fh:
            return "".join(fh.readlines()[-n:])
    except OSError:
        return ""


def prune(d):
    """Records older than KEEP_DAYS go, open failures included: a week-old red
    push nobody looked at is history, not news."""
    cutoff = time.time() - KEEP_DAYS * 86400
    try:
        for n in os.listdir(d):
            p = os.path.join(d, n)
            if os.path.getmtime(p) < cutoff:
                os.remove(p)
    except OSError:
        pass


# ── one full gate at a time on this machine ─────────────────────────────────

def machine_dir():
    """What every project on this machine shares: the list of them, and the turn for a full gate."""
    return os.environ.get("EFFICIENCY_ACTIVITY_DIR") or os.path.join(
        os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"),
        "efficiency-activity")


@contextlib.contextmanager
def gate_turn(project, wait, told=None, who=""):
    """Hold this machine's turn for a full gate, waiting for whoever has it up to `wait` seconds.

    Two suites side by side take longer than one after the other, and leave the developer no machine
    to work on. It can only ever delay: past `wait`, or when the turn cannot be taken at all, the gate
    runs anyway. The lock is the kernel's (flock), so a holder that dies, however it dies, frees it.
    `told(name)` is called once, when there is someone to wait for, and `who` names a caller with no
    queue entry to show itself by: its wait is written beside the lock, for `activity.py`. Yields the environment for the
    gate: one that starts gates of its own (this plugin's does) must not wait for itself."""
    env = dict(os.environ, EFFICIENCY_GATE_TURN="held")
    # A throwaway project (a selftest, an eval) never queues with the developer's real ones.
    throwaway = os.path.realpath(project).startswith(os.path.realpath(tempfile.gettempdir()) + os.sep)
    fd, note = None, os.path.join(machine_dir(), "gate-wait-%d.json" % os.getpid())
    if wait > 0 and not os.environ.get("EFFICIENCY_GATE_TURN") \
            and (os.environ.get("EFFICIENCY_ACTIVITY_DIR") or not throwaway):
        try:
            import fcntl
            os.makedirs(machine_dir(), exist_ok=True)
            fd = os.open(os.path.join(machine_dir(), "gate.lock"), os.O_RDWR | os.O_CREAT, 0o644)
            end, said = time.time() + wait, False
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    os.ftruncate(fd, 0)
                    os.pwrite(fd, json.dumps({"project": os.path.basename(project), "at": time.time(),
                                              "pid": os.getpid()}).encode(), 0)
                    break
                except BlockingIOError:
                    if time.time() > end:
                        break
                if not said:
                    said = True
                    try:
                        name = json.loads(os.pread(fd, 4096, 0)).get("project") or "another project"
                    except ValueError:
                        name = "another project"
                    if told:
                        told(name)
                    if who:
                        write(note, {"who": who, "root": os.path.realpath(project), "for": name,
                                     "at": time.time(), "pid": os.getpid(), "host": socket.gethostname()})
                time.sleep(1)
        except (ImportError, OSError):
            pass
        finally:
            if who:
                try:
                    os.remove(note)
                except OSError:
                    pass
    try:
        yield env
    finally:
        if fd is not None:
            os.close(fd)   # and with it the lock, when it was ours


# ── the steps declared after a job ───────────────────────────────────────────

def project_root(cwd):
    """The adopting project `cwd` is in: the nearest directory holding a policy,
    stopping at the checkout's root (the directory holding `.git`).

    A worktree has its own copy of the committed policy, so the policy that
    applies is the one of the checkout the job ran in; a project adopted in a
    subdirectory of its repository has its policy there, not at the root."""
    path = os.path.realpath(cwd)
    while True:
        if os.path.exists(os.path.join(path, ".efficiency", "policy.md")):
            return path
        if os.path.exists(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return os.path.realpath(cwd)
        path = parent


def _scalar(value):
    """A YAML scalar: quoted up to its closing quote, or bare up to ` #`."""
    value = value.strip()
    if value[:1] in ("\"", "'"):
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    return value.split(" #", 1)[0].strip()


def after_steps(policy_path):
    """(steps, problems) from the policy frontmatter's `after:` list.

    A flat list of mappings, parsed by hand like every other policy key here:

        after:
          - when: deploy              # the ship label that triggers it
            match: "fly deploy"       # optional: or a command containing this
            run: "make tidy"          # a command this script runs, or
            task: "Prune flags"       # a step for the model
            label: tidy               # optional: its own label in the diary

    What makes a deploy safe to run with nobody watching, each optional and only for a `run`:

            paths: "src/** config/**" # only when one of these changed since it last succeeded
            batch: on                 # once, with the steps after it, when the queue is empty
            safe_if: "bin/additive"   # exit 0: go on; anything else: the developer decides
            verify: "bin/smoke"       # did it work? red: the step failed, whatever `run` said
            rollback: "bin/undo"      # run when `verify` is red

    Every command finds the commits it is about in EFFICIENCY_FROM (empty when unknown) and
    EFFICIENCY_TO. A step without `when`, or without exactly one of `run` and `task`, is left
    out and named in `problems` — never fatal (CLAUDE.md rule 2)."""
    steps, problems = [], []
    try:
        with open(policy_path, errors="replace") as fh:
            lines = fh.read().split("\n")
    except OSError:
        return steps, problems
    if not lines or lines[0].strip() != "---":
        return steps, problems
    inside, item = False, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        bare = line.strip()
        if not bare or bare.startswith("#"):
            continue
        if not line[0].isspace():
            if item is not None:
                steps.append(item)
                item = None
            inside = line.split(":", 1)[0].strip() == "after"
            continue
        if not inside:
            continue
        if bare == "-" or bare.startswith("- "):
            if item is not None:
                steps.append(item)
            item, bare = {}, bare[1:].strip()
        if item is None or ":" not in bare:
            continue
        key, _, value = bare.partition(":")
        item[key.strip()] = _scalar(value)
    if item is not None:
        steps.append(item)
    good = []
    for n, step in enumerate(steps, 1):
        if not step.get("when") or (("run" in step) == ("task" in step)):
            problems.append("after: step %d needs `when` and exactly one of `run` or `task`" % n)
            continue
        if step.get("rollback") and not step.get("verify"):
            problems.append("after: step %d declares a `rollback` and no `verify` to decide on it" % n)
        good.append(step)
    return good, problems


def triggered(steps, label, command):
    """The steps a job with this label and command triggers, in declared order.

    The label is the model's choice, so `match` is the safety net for a deploy
    launched under the wrong one. A label joined with `+`, like `commit+push`,
    is each of its parts: `when: push` fires on it."""
    parts = set(label.split("+"))
    return [s for s in steps
            if s["when"] in parts or (s.get("match") and s["match"] in command)]


def step_label(step, label):
    if step.get("label"):
        return step["label"]
    what = step.get("run") or step.get("task") or ""
    return "%s→%s" % (label, what if len(what) <= 24 else what[:23] + "…")


# ── a step that reaches the world: when it runs, and whether it worked ───────

SAFETY = ("paths", "batch", "safe_if", "verify", "rollback")


def on(value):
    return str(value or "").lower() in ("on", "true", "yes")


def _git(cwd, *args):
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def delivered_path(cwd):
    common = common_dir(cwd)
    return os.path.join(common, "efficiency", "delivered.json") if common else None


def baseline(cwd, names):
    """Write down, before any step runs, where each step that has never succeeded starts from: what
    the remote held before this push, or "" when nobody can tell (then: everything is new).

    Before any, because a step refused, failed or put off leaves the ones after it unreached, and by
    the next push what the remote holds already includes the change they never delivered."""
    path = delivered_path(cwd)
    known = (read(path) or {}) if path else {}
    before = os.environ.get("EFFICIENCY_BEFORE", "")
    if before == _git(cwd, "rev-parse", "HEAD"):
        before = ""   # a retry: the push already happened
    for name in names:
        if name not in known:
            delivered(cwd, name, before)


def span(cwd, name):
    """(from, to): the commit the step `name` last succeeded on, and the one it would run on."""
    path = delivered_path(cwd)
    return ((read(path) or {}) if path else {}).get(name) or "", _git(cwd, "rev-parse", "HEAD") or ""


def delivered(cwd, name, to):
    path = delivered_path(cwd)
    if not path or to is None:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, dict(read(path) or {}, **{name: to}))
    except OSError:
        pass


def concerns(cwd, step, since, to):
    """True unless every change since the last success is outside the step's `paths`."""
    patterns = [p.strip("\"'") for p in re.split(r"[\s,]+", step.get("paths", "").strip("[]")) if p.strip("\"'")]
    if not patterns or not since:
        return True
    out = _git(cwd, "-c", "core.quotePath=false", "diff", "--name-only", "--no-renames", since, to)
    if out is None:
        return True   # cannot tell what changed: run it
    # fnmatch, whose `*` crosses `/`: here matching too little is the failure, a change never deployed.
    return any(fnmatch.fnmatch(f, p) for f in out.splitlines() for p in patterns)


def note_record(cwd, label, parent, status, **fields):
    """A record of a step that did not run, so whoever waits is told why."""
    d = jobs_dir(cwd)
    job_id = "%s-%04x" % (time.strftime("%Y%m%d-%H%M%S"), random.getrandbits(16))
    record = dict({"id": job_id, "label": label, "cwd": cwd, "branch": branch_of(cwd),
                   "host": socket.gethostname(), "pid": 0, "started": time.time(), "status": status,
                   "after": parent, "log": ""}, **fields)
    try:
        os.makedirs(d, exist_ok=True)
        write(os.path.join(d, job_id + ".json"), record)
    except OSError:
        pass
    return record


def supersede(cwd, name):
    """Close what was left open for this step: it is asked, or handed over, again."""
    for r in open_todos(jobs(cwd)):
        if r.get("label") == name and r.get("run"):
            update(r["_path"], dismissed="left again, with what landed since")


def held_path(cwd):
    common = common_dir(cwd)
    return os.path.join(common, "efficiency", "queue", "held-steps.json") if common else None


def others_waiting(cwd):
    """How many branches the queue will still integrate after this one, when it is the queue asking."""
    if not os.environ.get("EFFICIENCY_QUEUE_ENTRY") or os.environ.get("EFFICIENCY_ONLY_HELD"):
        return 0   # what was put off once is not put off again, whoever joined the queue meanwhile
    try:
        import integrate
        d = integrate.qdir(cwd)
        if integrate.braked(d):
            return 0   # nobody is coming: do not wait for them
        return len([e for e in integrate.entries(d) if e.get("status") == "queued" and e.get("kind") != "inplace"])
    except Exception:
        return 0


def put_off(cwd, name):
    """Leave the steps from `name` on to the queue, for when it is empty. False when that could not be
    written down: then they run now, since a step put off and forgotten is never delivered."""
    try:
        write(held_path(cwd), {"from": name, "at": time.time()})
        return True
    except (OSError, TypeError):
        return False


def settle_held(cwd):
    """Nothing is put off any more: each step has run, or is in the diary for someone to run."""
    try:
        os.remove(held_path(cwd))
    except (OSError, TypeError):
        pass


SAFE_IF_LIMIT = 600   # a check that hangs would hold the integration lock: past this it has failed


def ask(command, cwd, env):
    """(passed, what it printed) of a `safe_if`. Fails closed: a check that crashed, or never
    answered, has not said that the change can be undone."""
    limit = float(os.environ.get("EFFICIENCY_SAFE_IF_LIMIT") or SAFE_IF_LIMIT)
    p = subprocess.Popen(command, shell=True, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out = p.communicate(timeout=limit)[0].decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass   # it has gone, and something it left behind still holds its output
        p.stdout.close()
        p.wait()
        return False, "`%s` did not answer in %ds" % (command, limit)
    return p.returncode == 0, out or "`%s` exited %d" % (command, p.returncode)


def perform(step, name, parent, cwd):
    """Run one `run:` step with whatever safety it declares. (exit code, record left to the model or None);
    the code is None when the step was put off.

    Green is `run` green and then `verify` green; only then is the commit written down as delivered.
    When `run` fails, `verify` still says whether what is live works, and so whether to go back."""
    since, to = span(cwd, name)
    if not concerns(cwd, step, since, to):
        note_record(cwd, name, parent, "skipped", note="nothing it delivers changed since %s" % since[:8])
        return 0, None
    waiting = others_waiting(cwd) if on(step.get("batch")) else 0
    if waiting and put_off(cwd, name):
        note_record(cwd, name, parent, "skipped", note="put off: it runs once, after the %d branch(es) still "
                    "waiting in the queue" % waiting)
        return None, None
    env = {"EFFICIENCY_FROM": since, "EFFICIENCY_TO": to}
    keep = {k: step[k] for k in SAFETY if k in step}
    # A yes is about one commit: what landed after it was asked was not in the question.
    approved = bool(to) and step.get("approved") == to
    if approved:
        keep["approved"] = to
    if step.get("safe_if") and not approved:
        passed, said = ask(step["safe_if"], cwd, dict(os.environ, **env))
        if not passed:
            supersede(cwd, name)
            return 1, note_record(cwd, name, parent, "todo", run=step["run"], confirm=True, to=to,
                                  why=said[-1500:], **keep)
    job_id = "%s-%04x" % (time.strftime("%Y%m%d-%H%M%S"), random.getrandbits(16))
    code = run(name, step["run"], after=parent, job_id=job_id, env=env, keep=dict(keep, run=step["run"]))
    note = ""
    if step.get("verify"):
        good = run(name + " · verify", step["verify"], after=parent, env=env) == 0
        if good and code != 0:
            note = "it failed, but what is live passes `verify`"
        elif not good and step.get("rollback"):
            back = run(name + " · rollback", step["rollback"], after=parent, env=env) == 0
            good = back and run(name + " · verify", step["verify"], after=parent, env=env) == 0
            note = ("`verify` was red, so it was rolled back, and what is live passes `verify` again" if good else
                    "`verify` was red and the rollback did not fix it: WHAT IS LIVE IS BROKEN")
            code = code or 1
        elif not good:
            note = "`verify` is red and no `rollback` is declared: WHAT IS LIVE IS BROKEN"
            code = code or 1
        # These two speak through the step's own record: one failure, said once.
        for r in jobs(cwd):
            if r.get("after") == parent and r.get("label") in (name + " · verify", name + " · rollback"):
                update(r["_path"], dismissed="told by `%s`" % name)
    d = jobs_dir(cwd)
    if note or code:
        update(os.path.join(d, job_id + ".json"), status="failed" if code else "ok", note=note)
    if code == 0:
        delivered(cwd, name, to)
    return code, None


def follow(parent, label, command):
    """Carry out the steps declared after a job that succeeded.

    `run:` steps run here, each as its own job, until one fails or a `task:` is
    reached; from there every remaining step is recorded `todo` for the model,
    in order. Returns the lines that tell the model what is left."""
    cwd = os.getcwd()
    steps, problems = after_steps(os.path.join(project_root(cwd), ".efficiency", "policy.md"))
    if label in {step_label(s, s["when"]) for s in steps}:
        return []   # a step the model re-ran under its own label: steps never chain
    steps = triggered(steps, label, command)
    if os.environ.get("EFFICIENCY_ONLY_HELD"):   # the queue came back for what it had put off
        first = (read(held_path(cwd)) or {}).get("from")
        names = [step_label(s, label) for s in steps]
        steps = steps[names.index(first):] if first in names else steps
    lines = ["[efficiency] %s" % p for p in problems]
    if not steps:
        return lines
    d = jobs_dir(cwd)
    handed = []
    baseline(cwd, [step_label(s, label) for s in steps if "run" in s])
    for step in steps:
        name = step_label(step, label)
        if not handed and "run" in step:
            print("[efficiency] after `%s`: %s" % (label, step["run"]), flush=True)
            code, left = perform(step, name, parent, cwd)
            if code is None:
                return lines   # put off, and with it what follows: the order declared is kept
            if code == 0:
                continue
            handed.append(left)   # None: the failure reports itself; what follows waits for the model
            continue
        job_id = "%s-%04x" % (time.strftime("%Y%m%d-%H%M%S"), random.getrandbits(16))
        record = {
            "id": job_id, "label": name, "cwd": cwd, "branch": branch_of(cwd),
            "host": socket.gethostname(), "pid": 0, "started": time.time(), "status": "todo",
            "after": parent, "log": "",
        }
        record["run" if "run" in step else "task"] = step.get("run") or step.get("task")
        if "run" in step:   # run later with `--step`, it keeps what makes it safe
            record.update({k: step[k] for k in SAFETY if k in step and k != "batch"})
            supersede(cwd, name)
        if handed and handed[0] and handed[0].get("confirm"):
            record["waits"] = handed[0]["label"]
        try:
            os.makedirs(d, exist_ok=True)
            write(os.path.join(d, job_id + ".json"), record)
        except OSError:
            pass
        handed.append(record)
    if os.environ.get("EFFICIENCY_QUEUE_ENTRY"):   # what the queue put off, only the queue settles
        settle_held(cwd)
    todo = [r for r in handed if r]
    if todo:
        lines.append(todo_text(label, todo))
    return lines


def todo_text(label, records):
    """What the model is told about steps left to it. One wording, two readers:
    this script's own output and hooks/prompt-reminder.py."""
    items = []
    for n, r in enumerate(records, 1):
        if r.get("confirm"):
            items.append("%d. `%s` was NOT run: it would do something that cannot be undone, and that is "
                         "the developer's decision. Say what it is in plain words, ask them, and on a yes "
                         "run `python3 .efficiency/ship.py --step %s -- %s`; on a no, `python3 "
                         ".efficiency/ship.py --dismiss %s`. What its check said: %s"
                         % (n, r.get("label"), r.get("id"), _quote(r["run"]), r.get("id"), r.get("why")))
        elif r.get("run"):
            items.append("%d. run `python3 .efficiency/ship.py --step %s -- %s`%s"
                         % (n, r.get("id"), _quote(r["run"]),
                            ", only once `%s` has run" % r["waits"] if r.get("waits") else ""))
        else:
            items.append("%d. %s — then `python3 .efficiency/ship.py --done %s`"
                         % (n, r.get("task"), r.get("id")))
    return ("[efficiency] After `%s`, the policy declares these steps. They are already approved "
            "and part of the work, not new work: do them now, in this order, and include them in your report. "
            "The exception is a step marked NOT run: it, and what comes after it, waits for their answer.\n%s"
            % (label, "\n".join(items)))


# ── the notification ─────────────────────────────────────────────────────────

def from_notification(prompt):
    """(status, record) when `prompt` is a <task-notification> for a ship job.

    The job is recognised by the marker in its OUTPUT FILE, which this script
    wrote, never by the notification's summary, which the model wrote."""
    if "<task-notification>" not in prompt or "<output-file>" not in prompt:
        return None
    try:
        out = prompt.split("<output-file>", 1)[1].split("</output-file>", 1)[0].strip()
        status = prompt.split("<status>", 1)[1].split("</status>", 1)[0].strip()
    except IndexError:
        return None
    try:
        with open(out, errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return None
    for line in head.splitlines()[:5]:
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[0] == MARKER:
            record = read(parts[2])
            if record is not None:
                record["_path"] = parts[2]
                return status, record
    return None


# ── running a job ────────────────────────────────────────────────────────────

def run(label, command, after=None, job_id=None, env=None, keep=None):
    cwd = os.getcwd()
    d = jobs_dir(cwd)
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = None
    job_id = job_id or "%s-%04x" % (time.strftime("%Y%m%d-%H%M%S"), random.getrandbits(16))
    path = os.path.join(d, job_id + ".json") if d else None
    record = {
        "id": job_id, "label": label, "cmd": command, "cwd": cwd, "branch": branch_of(cwd),
        "host": socket.gethostname(), "pid": os.getpid(), "started": time.time(),
        "status": "running", "log": os.path.join(d, job_id + ".log") if d else "",
    }
    record.update(keep or {})
    if after:
        record["after"] = after
    if path:
        try:
            write(path, record)
            prune(d)
        except OSError:
            path = None
    # The marker goes first, before any output of the command, so the hook finds
    # it in the head of the output file.
    print("%s %s %s" % (MARKER, job_id, path or "-"), flush=True)

    def finish(code):
        if path:
            update(path, status="ok" if code == 0 else "failed", exit=code, ended=time.time())

    def on_signal(signum, _frame):
        finish(128 + signum)
        sys.exit(128 + signum)

    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, on_signal)

    at = _git(cwd, "rev-parse", "HEAD") if after is None else ""   # what it runs on: HEAD may move meanwhile
    try:
        log = open(record["log"], "w") if record["log"] else None
    except OSError:
        log = None
    proc = subprocess.Popen(command, shell=True, cwd=cwd, env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace")
        sys.stdout.write(line)
        sys.stdout.flush()
        if log:
            try:
                log.write(line)
                log.flush()
            except OSError:
                log = None
    code = proc.wait()
    if log:
        log.close()
    finish(code)
    if code == 0 and after is None:
        try:   # run by hand under a step's own label: that delivered it too
            steps, _ = after_steps(os.path.join(project_root(cwd), ".efficiency", "policy.md"))
            # …from the main checkout: a worktree's HEAD is not what the queue will deliver next.
            if any(step_label(s, s["when"]) == label for s in steps) and _git(cwd, "rev-parse", "--absolute-git-dir") \
                    == os.path.realpath(common_dir(cwd) or ""):
                delivered(cwd, label, at)
        except Exception:
            pass
        try:   # a step is never triggered by a step: no chains of chains
            for line in follow(job_id, label, command):
                print(line, flush=True)
        except Exception as exc:   # rule 2: a defect here never changes the exit code
            print("[efficiency] after-steps skipped: %r" % exc, flush=True)
    return code


def still_waits(record):
    """The step this one follows, when that one was refused and has not run since."""
    name = record.get("waits")
    if not name or any(r.get("label") == name and state(r) == "ok"
                       and r.get("ended", 0) >= record.get("started", 0) for r in jobs(os.getcwd())):
        return ""
    return name


def again(record, label, after, command):
    """A step with safety, run again or run on the developer's yes: where it was declared to run (the
    main checkout, not the worktree the model is in), and never beside the queue."""
    if os.path.isdir(record.get("cwd") or ""):
        os.chdir(record["cwd"])
    step = dict({k: record[k] for k in SAFETY if k in record and k != "batch"}, run=command,
                approved=record.get("to") if record.get("confirm") else record.get("approved"))
    import integrate
    d = integrate.qdir(os.getcwd())
    holder = (read(os.path.join(d, "lock")) if d else None) or {}
    if holder and alive(holder) and os.environ.get("EFFICIENCY_QUEUE_HOLDER") == str(holder.get("pid")):
        d = None   # run by whoever holds the lock
    if d:
        os.makedirs(d, exist_ok=True)
        end = time.time() + int(integrate.setting(os.getcwd(), "exclusive_wait", "1800") or 1800)
        while not integrate.acquire(d, entry=label)[0]:
            end += 2 if integrate.waits_for_gate(d) else 0
            if time.time() > end:
                print("`%s` waited for the integration lock and did not get it; not run" % label, file=sys.stderr)
                return 1
            time.sleep(2)
    try:
        code, left = perform(step, label, after, os.getcwd())
        if left:
            print(todo_text(label, [left]), flush=True)
        return code
    finally:
        if d:
            integrate.release(d)
            integrate.kick(os.getcwd())


def dismiss(job_id, **changes):
    d = jobs_dir(os.getcwd())
    p = os.path.join(d, job_id + ".json")
    if update(p, **(changes or {"dismissed": True})) is None:
        print("no job %s in %s" % (job_id, d), file=sys.stderr)
        return 1
    return 0


def close(opt, job_id):
    """`--done` and `--dismiss`. A no to a step that asked closes what was waiting for it too."""
    if opt == "--done":
        return dismiss(job_id, status="ok", ended=time.time())
    mine = read(os.path.join(jobs_dir(os.getcwd()), job_id + ".json")) or {}
    for r in jobs(os.getcwd()) if mine.get("confirm") else []:
        if r.get("waits") == mine.get("label") and r.get("after") == mine.get("after"):
            update(r["_path"], dismissed="the developer said no to `%s`" % mine["label"])
    return dismiss(job_id)


HELP = ("--help", "-h")


def usage(error=""):
    """Every form: on stdout when asked for, on stderr after the error that names what is wrong."""
    out = sys.stderr if error else sys.stdout
    if error:
        print("ship.py: %s; nothing was run\n" % error, file=out)
    print("\n\n".join(__doc__.split("\n\n")[1:3]), file=out)
    return 2 if error else 0


def main(argv):
    if argv[1:2] == ["--selftest"]:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import selftest_ship
        return selftest_ship.run()
    args, label, after, step = argv[1:], "job", None, {}
    opt = args[0] if args[:1] != ["--"] and args and args[0].startswith("-") else ""
    known = opt in ("--label", "--step", "--dismiss", "--done")
    value = args[1] if known and len(args) > 1 else ""
    if known and value not in HELP:
        if len(args) < 2 or value.startswith("-"):
            return usage("%s needs %s" % (opt, "a value" if opt == "--label" else "a job id"))
        args = args[2:]
    # Refused here, before anything is read or recorded: an option run as a command is a
    # failed job nobody can close.
    if value in HELP or args[:1] and args[0] in HELP:
        return usage()
    if opt in ("--dismiss", "--done"):
        if args:
            return usage("%s takes one job id, not also `%s`" % (opt, args[0]))
        return close(opt, value)
    if args[:1] == ["--"]:
        args = args[1:]
    elif args and args[0].startswith("-"):
        return usage("unexpected option `%s`" % args[0])
    if not args:
        return usage("no command to run")
    if opt == "--label":
        label = value
    elif opt == "--step":
        # A step handed to the model, or a failed one it is retrying: the job
        # takes the step's label, so its success closes it, and its `after`, so
        # it can never trigger steps of its own.
        step = read(os.path.join(jobs_dir(os.getcwd()), value + ".json")) or {}
        label, after = step.get("label") or "step", step.get("after") or value
    command = args[0] if len(args) == 1 else " ".join(_quote(a) for a in args)
    blocked = still_waits(step) if after else ""
    if blocked:
        print("`%s` comes after `%s`, which waits for the developer's answer: not run" % (label, blocked),
              file=sys.stderr)
        return 1
    if after and any(k in step for k in SAFETY):   # re-run, or approved: with the same safety
        return again(step, label, after, command)
    return run(label, command, after=after)


def _quote(arg):
    import shlex
    return shlex.quote(arg)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
