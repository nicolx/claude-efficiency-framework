#!/usr/bin/env python3
"""integrate.py — the integration queue: integrate lanes into the base branch, one at a time, under one lock.

    python3 .efficiency/integrate.py submit <branch> [--lane <name>] [--reviewed] [--wait]   # when the work is done
    python3 .efficiency/integrate.py run                               # drain the queue (started detached by submit)
    python3 .efficiency/integrate.py status
    python3 .efficiency/integrate.py exclusive --label release -- <cmd>   # a release/deploy, never beside an integration
    python3 .efficiency/integrate.py approve <branch>   # put an entry that stopped back in the queue
    python3 .efficiency/integrate.py thaw [--retry]     # a post-merge failure is dealt with; --retry pushes again
    python3 .efficiency/integrate.py drop <branch>      # take an entry out
    python3 .efficiency/integrate.py prune              # remove landed worktrees nobody is in (the runner does it too)

Lanes (hooks/lanes.py) work in parallel; integrating them must not. This is a
queue with one runner at a time, holding a lock in the repository's common git
directory, that takes each submitted branch through the same steps, writing
each one down before moving on so an interrupted runner resumes where it
stopped:

    check   the main checkout is on the base branch and clean — it is the
            integration point, and a merge never lands on someone's work
    fetch   the base is brought up to its remote, fast-forward only; when it
            has diverged (the push lost a race, the remote moved on) the local
            commits are rebased onto the remote and gated, a counted number of
            times (G-DIVERGED-BASE)
    rebase  the lane's branch onto the base, in the lane's own worktree
    gate    the policy's gate, on the rebased tree, in the lane's worktree
    merge   fast-forward the base in the main checkout
    push    through ship.py, labelled `integrate`, so the policy's `after:`
            steps (when: integrate) follow it and are recorded against it
    close   the lane is closed: session, worktree, branch

Two kinds of failure, and they are not alike:

  * BEFORE the merge (a conflict, a red gate) only the lane is affected. The
    runner moves on to the next entry, and starts the fix itself: a forked
    resume of the lane's own session (`claude --bg --resume … --fork-session`,
    measured in § 28), in the lane's worktree, told what failed and to submit
    again. The attempts are counted HERE, per branch, and a resubmission does
    not reset them (CLAUDE.md rule 3): past `queue.fix_retries` the entry stops
    and the session that owns the work is told why.
  * AFTER the merge (the push, an `after:` run step such as a deploy) everyone
    is affected. The queue FREEZES: nothing else integrates until the cause is
    fixed and it is thawed — `thaw --retry` to push and run the steps again,
    up to `queue.fix_retries` times.

No step here waits for a person. Until 0.34.0 a critical branch waited for
`approve`, and `approve`, `thaw` and `drop` refused to run without a terminal, so
work an agent had finished sat undelivered until the developer typed a command.
The developer who asked for parallel worktrees asked for delivered work. So a
critical branch is refused at submit until the efficiency:reviewer agent has
passed its current tip — recorded by a SubagentStop hook, not taken on the
submitting agent's word (G-REVIEWED-PROOF) — and the
queue's own guards are the gate, the retry counts and the freeze, all of which
that agent acts on.
"""

import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ship    # noqa: E402  the diary, the common dir, the job runner
import lanes   # noqa: E402  the lane registry, the policy reader, the framework's files

GATE_TIMEOUT = 1800
STEPS = ["check", "fetch", "rebase", "gate", "merge", "push", "close"]


# ── where things are ─────────────────────────────────────────────────────────

def qdir(cwd):
    override = os.environ.get("EFFICIENCY_QUEUE_DIR")   # the selftest's sandbox
    if override:
        return override
    common = ship.common_dir(cwd)
    return os.path.join(common, "efficiency", "queue") if common else None


def git(*args, cwd=None, timeout=120):
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True,
                           timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def setting(project, key, default):
    return lanes.policy_value(project, key) or default


def entry_path(d, branch):
    return os.path.join(d, "entry-" + branch.replace("/", "__") + ".json")


def entries(d):
    out = []
    try:
        names = os.listdir(d)
    except (OSError, TypeError):
        return []
    for n in names:
        if n.startswith("entry-") and n.endswith(".json"):
            e = ship.read(os.path.join(d, n))
            if e:
                e["_path"] = os.path.join(d, n)
                out.append(e)
    out.sort(key=lambda e: e.get("submitted", 0))
    return out


def save(e):
    path = e.pop("_path")
    ship.write(path, e)
    e["_path"] = path


def frozen(d):
    return ship.read(os.path.join(d, "frozen.json"))


# ── the lock ─────────────────────────────────────────────────────────────────

def acquire(d, entry=""):
    """(True, stale-or-None) when taken; (False, holder) when a live runner holds it.

    Created with O_EXCL, so two runners racing for it cannot both win. A lock
    whose process is dead is taken over — never silently: the caller gets the
    stale holder back, and the entry it held is resumed, not restarted."""
    path = os.path.join(d, "lock")
    me = {"pid": os.getpid(), "host": socket.gethostname(), "since": time.time(), "entry": entry,
          "session": os.environ.get("CLAUDE_CODE_SESSION_ID", "")}
    stale = None
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            holder = ship.read(path) or {}
            if holder and ship.alive(holder):
                return False, holder
            # An empty lock is one a runner has just created and not yet
            # written: O_EXCL and json.dump are two steps. Taking it over as
            # stale let two runners integrate at once — caught under load, by
            # the release gate's selftest. Only an old empty file is stale.
            if not holder:
                try:
                    if time.time() - os.path.getmtime(path) < 10:
                        return False, {}
                except OSError:
                    continue   # gone already: try again to take it
            stale = holder
            stale = holder
            try:
                os.remove(path)   # its runner is gone: take over, and say so
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w") as fh:
            json.dump(me, fh)
        return True, stale
    return False, stale or {}


def release(d):
    try:
        os.remove(os.path.join(d, "lock"))
    except OSError:
        pass


def held_by_other(cwd):
    """The lock's holder when someone other than this process tree holds it."""
    d = qdir(cwd)
    holder = ship.read(os.path.join(d, "lock")) if d else None
    if not holder or not ship.alive(holder):
        return None
    if os.environ.get("EFFICIENCY_QUEUE_HOLDER") == str(holder.get("pid")):
        return None
    return holder


# ── submit ───────────────────────────────────────────────────────────────────

def cmd_submit(cwd, args):
    if not args:
        return fail("usage: integrate.py submit <branch> [--lane <name>]")
    branch = args[0]
    lane_name = args[args.index("--lane") + 1] if "--lane" in args else None
    d = qdir(cwd)
    if not d:
        return fail("not inside a git repository")
    os.makedirs(d, exist_ok=True)
    if git("rev-parse", "--verify", "-q", branch, cwd=cwd)[0] != 0:
        return fail("no branch %s" % branch)
    rec = lanes.lane(cwd, lane_name) if lane_name else next(
        (r for r in lanes.records(cwd) if r.get("branch") == branch and r.get("status") == "open"), None)
    lane_name = lane_name or (rec or {}).get("name")
    worktree = (rec or {}).get("worktree") or branch_worktree(cwd, branch)
    if worktree and lanes.uncommitted(worktree):
        return fail("%s has uncommitted changes (%s): commit them, then submit"
                    % (worktree, ", ".join(lanes.uncommitted(worktree)[:5])))
    path = entry_path(d, branch)
    e = ship.read(path) or {}
    if e.get("status") in ("queued", "running"):
        print("%s is already in the queue (%s)" % (branch, e.get("status")))
        # Its runner may have died mid-way (a killed process, a sleeping Mac):
        # starting one resumes it, and is a no-op while a live one holds the lock.
        if "--no-run" not in args:
            start_runner(lanes.main_checkout(cwd))
        return wait_for(lanes.main_checkout(cwd), d, branch) if "--wait" in args else 0
    project = lanes.main_checkout(cwd)
    e.update({
        "branch": branch, "lane": lane_name, "worktree": worktree,
        "session": (rec or {}).get("session") or os.environ.get("CLAUDE_CODE_SESSION_ID", ""),
        "model": (rec or {}).get("model") or "sonnet",
        "permission_mode": (rec or {}).get("permission_mode") or "auto",
        "base": setting(project, "queue_base", None) or (rec or {}).get("base") or "main",
        "submitted": e.get("submitted") or time.time(), "resubmitted": time.time(),
        "fix_attempts": e.get("fix_attempts", 0),   # never reset by a resubmission
        "steps": {}, "step": None, "detail": "", "reported": False,
    })
    critical = ((rec or {}).get("tier") == "critical" if rec else
                lanes.branch_tier(cwd, branch, e["base"], project) == "critical")
    proof = None
    if critical:
        tip = git("rev-parse", branch, cwd=cwd)[1]
        proof = review_proof(d, tip)
        if not proof:
            return fail("%s is critical-tier work (a lane opened --critical, or it touches a path the "
                        "policy declares critical), so it integrates only after its own review, and "
                        "the queue takes the reviewer's word, not yours: no efficiency:reviewer PASS "
                        "is recorded for its current tip %s%s. Delegate to the efficiency:reviewer "
                        "agent, from this branch's worktree, with `git diff %s...%s` and the task's "
                        "acceptance criteria; fix what it asks for and commit (a new commit needs a "
                        "new review); on PASS submit again. Nobody else needs to approve it. If the "
                        "reviewer did answer PASS and nothing was recorded, this session started "
                        "before the plugin was updated and still runs the old hook: a fresh session "
                        "fixes it, and nobody has to write the proof by hand."
                        % (branch, tip[:8], " (--reviewed does not stand in for it)"
                           if "--reviewed" in args else "", e["base"], branch))
    e["status"] = "queued"
    e["reviewed"] = proof or False
    ship.write(path, e)
    print("%s queued%s" % (branch, " (critical, reviewed)" if critical else ""))
    if "--no-run" not in args:
        start_runner(project)
    if "--wait" in args:
        return wait_for(project, d, branch)
    return 0


# ── the reviewer's verdict, recorded by a hook ───────────────────────────────

# Only the prefixed name: a project's own agent called `reviewer` is not this one (§ 36).
REVIEWERS = ("efficiency:reviewer",)
VERDICTS = ("PASS", "CHANGES REQUESTED", "NEEDS A HUMAN")


def verdict_of(text):
    """The reviewer's verdict: the report ends with exactly one of the three
    (agents/reviewer.md), so only its last non-empty line is read — a "would PASS
    if" in the middle of a report is not a verdict."""
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    if not lines:
        return None
    last = lines[-1].strip().strip("*_`#>- ").upper()
    return next((v for v in VERDICTS if last.startswith(v)), None)


def reviews_dir(d):
    return os.path.join(d, "reviews")


def review_proof(d, tip):
    """The recorded PASS for exactly this commit, or None. A later verdict on the
    same commit replaces an earlier one, and a new commit has no verdict at all."""
    rec = ship.read(os.path.join(reviews_dir(d), tip + ".json")) if d and tip else None
    return rec if rec and rec.get("verdict") == "PASS" and rec.get("sha") == tip else None


def handback(path):
    """The report a background subagent handed back. Such an agent ends with a
    `SubagentHandback` tool call whose `message` is its report, so its final text,
    `last_assistant_message`, is not the report at all: three reviewer PASSes in a
    lane were lost that way. Read from the agent's own transcript, its last one.

    Each row is guarded on its own: a row of an unexpected shape is skipped and a
    later PASS still counts. The last handback is the report even when it is empty,
    so an earlier verdict does not stand in for a later silence."""
    report = None
    try:
        with open(path or "", errors="replace") as fh:
            for line in fh:
                if "SubagentHandback" not in line:
                    continue
                try:
                    row = json.loads(line)
                    for c in (row["message"]["content"]):
                        if c["type"] == "tool_use" and c["name"] == "SubagentHandback":
                            report = ""   # a handback that cannot be read is an empty one
                            msg = c["input"]["message"]
                            report = msg if isinstance(msg, str) else ""
                except (ValueError, LookupError, TypeError, AttributeError):
                    continue
    except OSError:
        return None
    return report


ARCHITECTS = ("efficiency:architect",)


def note_design(payload):
    """The architect finished for this session: its edits to critical paths may go ahead.

    Read by the PreToolUse hook (`design_refusal` in autopilot-pretool.py), which
    refuses a session's first edit to a critical path until this exists, when
    the policy's routing gives that tier a `design:` (G-EVAL-CRITICAL-FLAKY). A
    subagent's tool calls carry the parent's session id (§ 26), so one design
    covers the implementer it then hands the work to."""
    sid = payload.get("session_id") or ""
    d = lanes.designs_dir(payload.get("cwd") or "")
    if not sid or not d or os.sep in sid:
        return
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, sid), "w") as fh:
        fh.write(json.dumps({"at": time.time(), "agent_id": payload.get("agent_id") or ""}) + "\n")


def hook_subagent_stop(payload):
    """`SubagentStop`: when the reviewer agent finishes, write down its verdict and the
    commit the session was on (G-REVIEWED-PROOF; the payload is § 36).

    Never fatal: a hook that cannot record leaves the branch unreviewed, which
    the queue then refuses and says why. A PASS given while the worktree has
    uncommitted changes is not recorded — the reviewer read a diff that does not
    match any commit the queue could be shown."""
    if payload.get("hook_event_name") == "SubagentStop" and payload.get("agent_type") in ARCHITECTS:
        note_design(payload)
        return
    if payload.get("hook_event_name") != "SubagentStop" or payload.get("agent_type") not in REVIEWERS:
        return
    cwd = payload.get("cwd") or ""
    d = qdir(cwd) if cwd and os.path.isdir(cwd) else None
    if not d:
        return
    report = payload.get("last_assistant_message")
    try:
        hb = handback(payload.get("agent_transcript_path"))
    except Exception:   # never fatal: the log line below must still be written
        hb = None
    verdict = verdict_of(report) or verdict_of(hb)
    # Every firing is logged, verdict or not: whether this hook runs at all for a
    # given kind of subagent is the platform fact the proof rests on (§ 40).
    os.makedirs(reviews_dir(d), exist_ok=True)
    with open(os.path.join(reviews_dir(d), "hook.log"), "a") as fh:
        fh.write(json.dumps({"at": time.time(), "agent_id": payload.get("agent_id") or "",
                             "verdict": verdict or "", "from": "message" if verdict_of(report) else
                             ("handback" if verdict else "none")}) + "\n")
    if not verdict:
        return
    code, tip = git("rev-parse", "HEAD", cwd=cwd)
    if code != 0:
        return
    if verdict == "PASS" and lanes.uncommitted(cwd):
        verdict = "PASS-WITH-UNCOMMITTED-CHANGES"
    os.makedirs(reviews_dir(d), exist_ok=True)
    ship.write(os.path.join(reviews_dir(d), tip + ".json"),
               {"sha": tip, "verdict": verdict, "branch": git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)[1],
                "agent": payload.get("agent_type"), "session": payload.get("session_id") or "",
                "at": time.time()})


SETTLED = ("done", "waiting", "frozen", "fixing")


def wait_for(project, d, branch):
    """Block until the entry is settled, and say where the work landed.

    So the session that submitted reports a delivery, not a hand-off: merged,
    pushed, the `after:` steps and how each ended. 0 only when it is done and
    every step after it succeeded."""
    limit = int(setting(project, "wait_timeout", "1800") or 1800)
    start = time.time()
    e, idle, stalled = {}, 0, ""
    while time.time() < start + limit:
        e = ship.read(entry_path(d, branch)) or {}
        status = e.get("status")
        if status in SETTLED:
            break
        f = frozen(d)
        if f:   # frozen by another entry: nothing will move until it is thawed
            stalled = ("the queue is frozen after %s at step %s: %s"
                       % (f.get("branch"), f.get("step"), (f.get("detail") or "")[:300]))
            break
        # No live runner for a few seconds — a dirty main checkout paused it, or
        # an entry ahead did: waiting longer changes nothing.
        idle = 0 if held_by_other(project) else idle + 1
        if idle >= 5:
            ahead = [x for x in entries(d) if x.get("status") == "queued" and x.get("detail")]
            stalled = (e.get("detail") or (ahead[0].get("detail") if ahead else "")
                       or "no runner is integrating it")
            break
        time.sleep(1)
    status = e.get("status")
    if status == "done":
        job = (e.get("steps", {}).get("push") or {}).get("detail", "")
        after = [r for r in ship.jobs(project) if job and r.get("after") == job]
        head = git("rev-parse", "--short", e.get("base") or "HEAD", cwd=project)[1]
        print("%s is integrated into %s at %s, and pushed." % (branch, e.get("base"), head))
        for r in after:
            print("  after: %s — %s%s" % (r.get("label"), r.get("status"),
                                         " (a task step: yours to do now)" if r.get("status") == "todo"
                                         else ""))
        return 1 if any(r.get("status") == "failed" for r in after) else 0
    if not status:
        print("%s: no entry in the queue" % branch)
    elif status in SETTLED:
        print("%s %s at step %s: %s" % (branch, status, e.get("step") or "-", e.get("detail") or ""))
    elif stalled:
        print("%s is %s and not moving: %s" % (branch, status, stalled))
    else:
        print("%s is still %s after %ds: %s" % (branch, status, limit, e.get("detail") or ""))
    return 1


def branch_worktree(cwd, branch):
    _, out = git("worktree", "list", "--porcelain", cwd=cwd)
    path = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[9:]
        elif line == "branch refs/heads/%s" % branch:
            return path
    return None


def start_runner(project):
    """Detached, so the lane that submitted can end its turn while the gate runs.

    Through a trampoline that starts the runner and exits at once: the runner is
    then a child of pid 1, not of the submitter. `claude stop` on the lane (the
    close step) kills the process tree of the Bash call in flight, `setsid` or
    not, and the submitter sits in that call with `--wait` (§ 26, `stopkill`)."""
    spawn = ("import subprocess, sys; subprocess.Popen(sys.argv[1:], start_new_session=True, "
             "close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
             "stderr=subprocess.DEVNULL)")
    try:
        own = os.path.join(project, ".efficiency", "integrate.py")
        script = own if os.path.isfile(own) else os.path.abspath(__file__)
        p = subprocess.Popen([sys.executable, "-c", spawn, sys.executable, script, "run"], cwd=project,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        p.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


# ── run ──────────────────────────────────────────────────────────────────────

def cmd_run(cwd, args):
    project = lanes.main_checkout(cwd)
    d = qdir(project)
    if not d or not os.path.isdir(d):
        return 0
    while True:
        if frozen(d):
            return 0
        ok, holder = acquire(d)
        if not ok:
            return 0   # a live runner is draining the queue already
        if holder:
            print("took over a stale lock from pid %s (%s)" % (holder.get("pid"), holder.get("entry")))
        os.environ["EFFICIENCY_QUEUE_HOLDER"] = str(os.getpid())
        try:
            try:
                prune(project, d)
            except Exception:   # a sweep must never stop an integration
                pass
            todo = [e for e in entries(d) if e.get("status") == "running"] or \
                   [e for e in entries(d) if e.get("status") == "queued"]
            if not todo:
                return 0
            e = todo[0]
            if e.get("status") == "running":
                e["resumed"] = time.time()   # its runner died mid-way: resume, do not restart
            e["status"] = "running"
            save(e)
            paused = integrate(project, d, e)
            if paused:
                return 0
        finally:
            release(d)


def occupied(wt):
    """True when a process has its working directory inside `wt` — a session still
    working there (measured, § 35). Unknown (no lsof) counts as occupied: a
    worktree is only ever removed on evidence that nobody is in it."""
    try:
        p = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fn"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("n")]
    if p.returncode != 0 or not lines:
        return True   # lsof always sees its own cwd: nothing listed means it could not look
    root = os.path.realpath(wt)
    for line in lines:
        if line.startswith("n"):
            path = line[1:]
            if path == root or path.startswith(root + os.sep):
                return True
    return False


def prune(project, d):
    """Remove the worktree and branch of work that has landed and whose session has gone.

    A session that moved itself into a worktree (§ 31) and integrated leaves both
    behind — only a lane is closed by the queue (G-MOVED-SESSION-CLEANUP). Taken
    only on evidence, every one of them required: the worktree is under
    .claude/worktrees/, it is not an open lane's, its branch is merged into the
    base (and was integrated, or has moved past it: a branch still AT the base is
    a worktree just made), nothing uncommitted, nothing queued for it, and no
    process has its working directory inside. Returns the branches removed."""
    base = setting(project, "queue_base", None) or git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)[1]
    root = os.path.join(os.path.realpath(project), lanes.WORKTREES) + os.sep
    open_lanes = {os.path.realpath(r.get("worktree") or "") for r in lanes.records(project)
                  if r.get("status") == "open"}
    queued = {e["branch"] for e in entries(d) if e.get("status") != "done"}
    done = {e["branch"] for e in entries(d) if e.get("status") == "done"}
    _, out = git("worktree", "list", "--porcelain", cwd=project)
    removed, path, branch = [], None, None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            path, branch = line[9:], None
        elif line.startswith("branch refs/heads/"):
            branch = line[18:]
        elif line == "" and path:
            wt, br, path = os.path.realpath(path), branch, None
            if not br or not wt.startswith(root) or wt in open_lanes or br in queued or br == base:
                continue
            if git("merge-base", "--is-ancestor", br, base, cwd=project)[0] != 0:
                continue
            if br not in done and git("rev-parse", br, cwd=project)[1] == git("rev-parse", base, cwd=project)[1]:
                continue
            if lanes.uncommitted(wt) or occupied(wt):
                continue
            if git("worktree", "remove", wt, cwd=project)[0] == 0:
                git("branch", "-d", br, cwd=project)
                removed.append(br)
    return removed


def cmd_prune(cwd, args):
    project = lanes.main_checkout(cwd)
    d = qdir(project)
    if not d:
        return fail("not inside a git repository")
    os.makedirs(d, exist_ok=True)
    ok, _ = acquire(d, entry="prune")
    if not ok:
        return fail("an integration is running; prune after it")
    try:
        gone = prune(project, d)
    finally:
        release(d)
    print("pruned: %s" % (", ".join(gone) if gone else "nothing"))
    return 0


def mark(e, step, status, detail=""):
    e.setdefault("steps", {})[step] = {"status": status, "at": time.time(), "detail": detail[-2000:]}
    e["step"] = step
    save(e)


def integrate(project, d, e):
    """Take one entry through its steps. True when the queue must pause."""
    base, branch, wt = e["base"], e["branch"], e.get("worktree")
    done = {s for s, v in e.get("steps", {}).items() if v.get("status") == "ok"}

    # check — every time, even when resuming: the checkout may have moved since.
    code, head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)
    dirty = lanes.uncommitted(project)
    if head != base or dirty:
        e["status"] = "queued"
        e["detail"] = ("paused: the main checkout is %s" %
                       ("on %s, not %s" % (head, base) if head != base else
                        "dirty (%s)" % ", ".join(dirty[:5])))
        save(e)
        return True
    mark(e, "check", "ok")

    remote = setting(project, "queue_remote", "origin")
    has_remote = git("remote", "get-url", remote, cwd=project)[0] == 0
    if has_remote:
        code, out = git("fetch", "-q", remote, base, cwd=project, timeout=300)
        if code != 0:
            return freeze(d, e, "fetch", "cannot fetch %s/%s: %s" % (remote, base, out))
        if git("merge-base", "--is-ancestor", "%s/%s" % (remote, base), base, cwd=project)[0] != 0:
            code, out = git("merge", "--ff-only", "-q", "%s/%s" % (remote, base), cwd=project)
            if code != 0 and "merge" not in done:
                return freeze(d, e, "fetch", "%s and %s/%s have diverged: %s" % (base, remote, base, out))
            if code != 0:
                stuck = rebase_onto_remote(project, d, e, remote, base, out)
                if stuck:
                    return freeze(d, e, "fetch", stuck)
    mark(e, "fetch", "ok")

    if "merge" not in done:
        if not wt or not os.path.isdir(wt):
            return premerge(d, e, "rebase", "the branch's worktree %s is gone" % wt)
        if lanes.uncommitted(wt):
            return premerge(d, e, "rebase", "uncommitted changes in %s: %s"
                            % (wt, ", ".join(lanes.uncommitted(wt)[:5])))
        if git("merge-base", "--is-ancestor", base, branch, cwd=wt)[0] != 0:
            code, out = git("rebase", base, cwd=wt, timeout=300)
            if code != 0:
                _, files = git("diff", "--name-only", "--diff-filter=U", cwd=wt)
                git("rebase", "--abort", cwd=wt)
                return premerge(d, e, "rebase", "rebasing %s onto %s conflicts in: %s\n%s"
                                % (branch, base, files.replace("\n", ", ") or "?", out))
        mark(e, "rebase", "ok")

        gate = queue_gate(project)
        if gate:
            code, log = run_gate(d, e, gate, wt)
            # The autopilot's rule, one rule in one place: green is exit 0.
            if code != 0:
                return premerge(d, e, "gate", "the gate `%s` exited %s on the rebased %s. Log: %s\n%s"
                                % (gate, code, branch, log, ship.log_tail({"log": log}, 25)))
        mark(e, "gate", "ok")
        record_gate_proof(d, e, wt, gate)

        code, out = git("merge", "--ff-only", "-q", branch, cwd=project)
        if code != 0:
            return premerge(d, e, "merge", "%s does not fast-forward onto %s: %s" % (branch, base, out))
        # What close needs once the branch is gone (G-LANE-CLOSE-MERGED).
        e["tip"] = git("rev-parse", branch, cwd=project)[1]
        mark(e, "merge", "ok")

    if "push" not in done:
        env = dict(os.environ, EFFICIENCY_QUEUE_HOLDER=str(os.getpid()))
        command = "git push %s %s" % (remote, base) if has_remote else "true"
        p = subprocess.run([sys.executable, os.path.join(HERE, "ship.py"), "--label", "integrate",
                            "--", command], cwd=project, env=env, capture_output=True, text=True)
        job = next((line.split()[1] for line in p.stdout.splitlines()
                    if line.startswith(ship.MARKER + " ")), "")
        if p.returncode != 0:
            return freeze(d, e, "push", "the push of %s failed after the merge:\n%s"
                          % (base, (p.stdout + p.stderr)[-1500:]))
        failed = [r for r in ship.jobs(project) if r.get("after") == job and r.get("status") == "failed"]
        if failed:
            return freeze(d, e, "push", "after the integration, the step `%s` failed. Log: %s"
                          % (failed[0].get("label"), failed[0].get("log")))
        mark(e, "push", "ok", job)

    if e.get("lane"):
        mark(e, "close", "running")   # a death inside `lanes.py close` then reads as close, not fetch
        code = subprocess.run([sys.executable, os.path.join(HERE, "lanes.py"), "close", e["lane"]],
                              cwd=project, capture_output=True, text=True).returncode
        mark(e, "close", "ok" if code == 0 else "failed")
    e["status"] = "done"
    e["done"] = time.time()
    save(e)
    lanes.notify(project, "efficiency · %s landed" % (e.get("lane") or e["branch"]),
                 "merged into %s%s" % (base, ", and the policy's steps ran" if has_remote else ""))
    return False


def queue_gate(project):
    """queue_gate, when set, is what integration requires; else the gate."""
    return setting(project, "queue_gate", "") or setting(project, "gate", "")


def run_gate(d, e, gate, cwd):
    """(exit code, log path) of the gate run in `cwd`."""
    log = os.path.join(d, "gate-%s.log" % e["branch"].replace("/", "__"))
    try:
        with open(log, "w") as fh:
            p = subprocess.run(gate, shell=True, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT,
                               timeout=GATE_TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        code = -1
    except OSError as exc:
        code = -1
        open(log, "a").write(str(exc))
    return code, log


def rebase_onto_remote(project, d, e, remote, base, why):
    """The base and its remote have diverged: what is ahead locally is the queue's own
    merge that the push never delivered, because the remote moved first
    (G-DIVERGED-BASE). Recovery, bounded: rebase the local base onto the remote,
    gate the result, and leave the push to the step that follows. None when it
    worked; otherwise why the queue must stay frozen.

    Counted on the entry in `diverge_fixes`, never reset, against `queue.fix_retries`
    (CLAUDE.md rule 3). Nothing already pushed is rewritten: only commits the
    remote does not have are rebased."""
    limit = int(setting(project, "fix_retries", "2") or 2)
    if e.get("diverge_fixes", 0) >= limit:
        return ("%s and %s/%s have diverged, and rebasing it onto the remote was tried %d time(s) "
                "already: %s" % (base, remote, base, e.get("diverge_fixes", 0), why))
    e["diverge_fixes"] = e.get("diverge_fixes", 0) + 1
    save(e)
    before = git("rev-parse", base, cwd=project)[1]
    code, out = git("rebase", "%s/%s" % (remote, base), cwd=project, timeout=300)
    if code != 0:
        _, files = git("diff", "--name-only", "--diff-filter=U", cwd=project)
        git("rebase", "--abort", cwd=project)
        return ("%s and %s/%s have diverged, and rebasing %s onto the remote conflicts in: %s\n%s"
                % (base, remote, base, base, files.replace("\n", ", ") or "?", out[-800:]))
    gate = queue_gate(project)
    if gate:
        code, log = run_gate(d, e, gate, project)
        if code != 0:
            git("reset", "--hard", "-q", before, cwd=project)   # the base as it was: nothing half-done
            return ("%s and %s/%s had diverged; %s rebased onto the remote, but the gate `%s` exited %s "
                    "there, so the base was put back as it was. Log: %s\n%s"
                    % (base, remote, base, base, gate, code, log, ship.log_tail({"log": log}, 25)))
        record_gate_proof(d, e, project, gate)
    # The branch was merged before the base was rebased: its commits are now other
    # commits with the same changes. Bring it to the base, so that closing the
    # lane and pruning still see it as landed.
    wt = e.get("worktree")
    # Only a branch still at what was merged: a commit made since is work, not a
    # copy of what the base holds, and a reset would drop it.
    if e.get("steps", {}).get("merge", {}).get("status") == "ok" and wt and os.path.isdir(wt) \
            and not lanes.uncommitted(wt) \
            and git("merge-base", "--is-ancestor", e["branch"], before, cwd=project)[0] == 0:
        git("reset", "--hard", "-q", base, cwd=wt)
    return None


def record_gate_proof(d, e, wt, gate):
    """Write down that the gate was green on this exact tree.

    A release that follows the integration runs the same gate on the same tree,
    ~2 minutes for nothing (G-DOUBLE-GATE). The merge is a fast-forward, so the
    tree gated in the lane's worktree IS the tree the base now holds; a tree
    sha is what makes the claim checkable rather than trusted."""
    if not gate:
        return
    code, tree = git("rev-parse", "HEAD^{tree}", cwd=wt)
    if code == 0:
        ship.write(os.path.join(d, "gate-proof.json"),
                   {"tree": tree, "gate": gate, "branch": e["branch"], "at": time.time(),
                    "runner": str(os.getpid())})


def cmd_gate_proof(cwd, args):
    """`integrate.py gate-proof` — exit 0 when the queue already gated HEAD's tree.

    For a step that would otherwise gate again (scripts/release.sh). Trusted only
    inside the queue (EFFICIENCY_QUEUE_HOLDER, set for the `after:` steps) and
    only for the identical tree; anywhere else the caller runs its own gate."""
    if not os.environ.get("EFFICIENCY_QUEUE_HOLDER"):
        print("not run by the queue: gate it yourself")
        return 1
    d = qdir(cwd)
    proof = ship.read(os.path.join(d, "gate-proof.json")) if d else None
    code, tree = git("rev-parse", "HEAD^{tree}", cwd=cwd)
    # Written by the runner that is running this step: `exclusive` sets the same
    # variable for a release run by hand, and must not inherit an old proof.
    if not proof or code != 0 or proof.get("tree") != tree \
            or proof.get("runner") != os.environ.get("EFFICIENCY_QUEUE_HOLDER"):
        print("no queue gate on this tree: gate it yourself")
        return 1
    print("the queue's gate (%s) was green on tree %s, branch %s" % (proof.get("gate"), tree[:10],
                                                                      proof.get("branch")))
    return 0


def premerge(d, e, step, detail):
    """Only this lane is affected: record, start its fix, move on."""
    mark(e, step, "failed", detail)
    project = lanes.main_checkout(e.get("worktree") or os.getcwd())
    retries = int(setting(project, "fix_retries", "2") or 2)
    e["fix_attempts"] = e.get("fix_attempts", 0) + 1
    e["detail"] = detail
    # A branch that is not a lane belongs to a session the developer opened and
    # is still talking to (§ 31): a forked fix would work in the same worktree
    # beside it. It waits, and the status line says so.
    if e["fix_attempts"] > retries or not e.get("lane") or not e.get("session") \
            or not e.get("worktree") or not os.path.isdir(e.get("worktree") or ""):
        e["status"] = "waiting"
        e["detail"] = (("back to the session that owns it, in %s: %s"
                        % (e.get("worktree"), detail.splitlines()[0])) if not e.get("lane") else
                       "stopped after %d fix attempt(s): %s"
                       % (e["fix_attempts"] - 1, detail.splitlines()[0]))
        save(e)
        return False
    brief = ("The integration queue could not take branch %s into %s. Step `%s` failed:\n\n%s\n\n"
             "Fix it on this branch, in this worktree: rebase onto %s yourself if the failure was a "
             "conflict, make the gate green, commit. Then submit it again with "
             "`python3 .efficiency/lanes.py integrate %s --wait`. Do not merge into %s yourself. "
             "Carry this through to completion without checking in."
             % (e["branch"], e["base"], step, detail[:3000], e["base"], e.get("lane") or e["branch"],
                e["base"]))
    code, out = claude_bg(e["worktree"], e["session"], e.get("model"), e.get("permission_mode"), brief)
    e["status"] = "fixing" if code == 0 else "waiting"
    e["fix_session"] = out if code == 0 else ""
    if code == 0 and e.get("lane"):
        # Recorded on the lane, so its commits are signed as the lane's and
        # closing the lane stops it too.
        rec = lanes.lane(project, e["lane"])
        if rec is not None:
            rec.setdefault("fixers", []).append(out)
            lanes.write(os.path.join(lanes.registry_dir(project), e["lane"] + ".json"), rec)
    if code != 0:
        e["detail"] = "could not start the fix (%s): %s" % (out, detail.splitlines()[0])
    save(e)
    return False


def claude_bg(cwd, session, model, mode, brief):
    """A forked resume of the lane's session, in the lane's worktree, in the
    background (§ 28). (0, short id) or (1, why)."""
    import re
    args = ["claude", "--bg", "--resume", session, "--fork-session", "--permission-mode", mode or "auto"]
    if model:
        args += ["--model", model]
    try:
        p = subprocess.run(args + ["--", brief], cwd=cwd, capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    m = re.search(r"backgrounded · (\w+)", (p.stdout or "") + (p.stderr or ""))
    return (0, m.group(1)) if m else (1, ((p.stdout or "") + (p.stderr or "")).strip()[:300])


def freeze(d, e, step, detail):
    """Everyone is affected: stop the queue until the cause is fixed and it is thawed."""
    mark(e, step, "failed", detail)
    e["status"] = "frozen"
    e["detail"] = detail
    save(e)
    lanes.notify(os.getcwd(), "efficiency · integration frozen at %s" % step,
                 "%s needs you: %s" % (e["branch"], (detail.splitlines() or [""])[0][:120]))
    ship.write(os.path.join(d, "frozen.json"), {"branch": e["branch"], "step": step,
                                                "detail": detail, "at": time.time(),
                                                "reported": False})
    return True


def kick(cwd):
    """Start a runner when entries wait, no runner holds the lock and nothing is
    frozen. A queue paused on a dirty main checkout resumes this way, at the
    next prompt of any session in the repository — a few file reads."""
    d = qdir(cwd)
    if not d or frozen(d) or held_by_other(cwd):
        return False
    if any(e.get("status") == "queued" for e in entries(d)):
        start_runner(lanes.main_checkout(cwd))
        return True
    return False


def cmd_exclusive(cwd, args):
    """`integrate.py exclusive --label release -- bash scripts/release.sh`

    A release or a deploy run outside the queue still must not run beside an
    integration, or beside another one: it takes the same lock, waiting for it
    up to `exclusive_wait` seconds, and runs through ship.py so it is in the
    diary and its `after:` steps follow."""
    if "--" not in args:
        return fail("usage: integrate.py exclusive [--label L] -- <command>")
    opts, command = args[:args.index("--")], args[args.index("--") + 1:]
    label = opts[opts.index("--label") + 1] if "--label" in opts else "exclusive"
    project = lanes.main_checkout(cwd)
    d = qdir(project)
    if not d:
        return fail("not inside a git repository")
    os.makedirs(d, exist_ok=True)
    wait = int(setting(project, "exclusive_wait", "1800") or 1800)
    end = time.time() + wait
    while True:
        ok, holder = acquire(d, entry=label)
        if ok:
            break
        if time.time() > end:
            return fail("`%s` waited %ds for the integration lock, held by pid %s (%s); not run"
                        % (label, wait, holder.get("pid"), holder.get("entry") or "a queue runner"))
        time.sleep(2)
    try:
        env = dict(os.environ, EFFICIENCY_QUEUE_HOLDER=str(os.getpid()))
        return subprocess.run([sys.executable, os.path.join(HERE, "ship.py"), "--label", label, "--"]
                              + command, cwd=cwd, env=env).returncode
    finally:
        release(d)
        kick(project)


# ── putting a stopped entry back ─────────────────────────────────────────────

def cmd_approve(cwd, args):
    """An entry that stopped (or waited for approval before 0.34.0) goes back in the queue."""
    d = qdir(cwd)
    e = ship.read(entry_path(d, args[0])) if args and d else None
    if not e:
        return fail("no entry %s" % (args[0] if args else ""))
    if e.get("status") != "waiting":
        return fail("%s is %s, not stopped: nothing to put back" % (args[0], e.get("status")))
    e.update(approved=True, status="queued", detail="")
    ship.write(entry_path(d, args[0]), e)
    start_runner(lanes.main_checkout(cwd))
    print("%s approved and queued" % args[0])
    return 0


def cmd_thaw(cwd, args):
    """Resume a frozen queue. Its merge stands either way.

    Plain: what failed after the merge was dealt with, and the entry is done.
    --retry: the cause is fixed, so push and run the `after:` steps again, from
    the push. Retries are counted on the entry, and past `queue.fix_retries`
    --retry refuses: the same failure again and again is not fixed (rule 3)."""
    d = qdir(cwd)
    f = frozen(d) if d else None
    if not f:
        print("the queue is not frozen")
        return 0
    project = lanes.main_checkout(cwd)
    path = entry_path(d, f["branch"])
    e = ship.read(path)
    retry = "--retry" in args and e and e.get("status") == "frozen"
    if retry:
        limit = int(setting(project, "fix_retries", "2") or 2)
        if e.get("thaw_retries", 0) >= limit:
            return fail("%s was retried %d time(s) after the merge and failed each time. Deal with "
                        "the failure, then run `integrate.py thaw` without --retry"
                        % (f["branch"], e.get("thaw_retries", 0)))
    if e and e.get("status") == "frozen":
        if retry:
            steps = e.get("steps", {})
            steps.pop("push", None)
            e.update(status="running", steps=steps, detail="", reported=False,
                     thaw_retries=e.get("thaw_retries", 0) + 1)
        else:
            e.update(status="done", detail="thawed after: " + f.get("detail", "")[:300], done=time.time())
        ship.write(path, e)
    os.remove(os.path.join(d, "frozen.json"))   # after the entry: a runner sees the retry first
    start_runner(project)
    print("thawed%s; the queue resumes" % (", retrying the push and its steps" if retry else ""))
    if retry and "--wait" in args:
        return wait_for(project, d, f["branch"])
    return 0


def cmd_drop(cwd, args):
    d = qdir(cwd)
    p = entry_path(d, args[0]) if args and d else ""
    if not os.path.exists(p):
        return fail("no entry %s" % (args[0] if args else ""))
    os.remove(p)
    print("%s dropped from the queue" % args[0])
    return 0


# ── reading ──────────────────────────────────────────────────────────────────

def summary(cwd):
    """(frozen, running, queued, waiting) — files only, for the status line."""
    d = qdir(cwd)
    es = entries(d) if d else []
    return (frozen(d) if d else None, [e for e in es if e.get("status") == "running"],
            [e for e in es if e.get("status") in ("queued", "fixing")],
            [e for e in es if e.get("status") == "waiting"])


def attention(cwd):
    """Lines for the model about what stopped, each said once: the model acts on them."""
    d = qdir(cwd)
    if not d:
        return []
    lines = []
    f = frozen(d)
    if f and not f.get("reported"):
        lines.append("[efficiency] The integration queue is FROZEN: after %s was merged, step `%s` "
                     "failed — %s. Nothing else integrates until it is thawed. Find the cause and fix "
                     "it (a code fix goes through a worktree and the queue like any other), then run "
                     "`python3 .efficiency/integrate.py thaw --retry --wait` to push and run the "
                     "steps again. Plain `thaw` only if you completed the failed step yourself. "
                     "Lead your reply with what failed and what you did about it."
                     % (f["branch"], f["step"], f["detail"][:600]))
        f["reported"] = True
        ship.write(os.path.join(d, "frozen.json"), f)
    for e in entries(d):
        if e.get("status") == "waiting" and not e.get("reported"):
            lines.append("[efficiency] Integration of %s stopped: %s. Fix it on that branch, in its "
                         "worktree, and submit it again with `python3 .efficiency/lanes.py integrate "
                         "--wait` from there; `integrate.py drop %s` if the work is abandoned."
                         % (e["branch"], e.get("detail", "")[:400], e["branch"]))
            e["reported"] = True
            save(e)
    return lines


def cmd_status(cwd, args):
    d = qdir(cwd)
    f = frozen(d) if d else None
    if f:
        print("FROZEN after %s at %s: %s" % (f["branch"], f["step"], f["detail"][:300]))
    es = [e for e in (entries(d) if d else []) if e.get("status") != "done" or "--all" in args]
    if not es and not f:
        print("the queue is empty")
    for e in es:
        print("%-28s %-9s step %-7s fixes %d  %s"
              % (e["branch"], e.get("status"), e.get("step") or "-", e.get("fix_attempts", 0),
                 (e.get("detail") or "").splitlines()[0][:80] if e.get("detail") else ""))
    return 0


def fail(msg):
    print(msg, file=sys.stderr)
    return 1


def main(argv):
    if argv[1:2] == ["--selftest"]:
        import selftest_integrate
        return selftest_integrate.run()
    if argv[1:3] == ["--hook", "subagent-stop"]:
        try:
            hook_subagent_stop(json.load(sys.stdin))
        except Exception:   # never fatal for its own defects (CLAUDE.md rule 2)
            pass
        return 0
    commands = {"submit": cmd_submit, "run": cmd_run, "status": cmd_status, "approve": cmd_approve,
                "thaw": cmd_thaw, "drop": cmd_drop, "exclusive": cmd_exclusive,
                "gate-proof": cmd_gate_proof, "prune": cmd_prune}
    if len(argv) < 2 or argv[1] not in commands:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    return commands[argv[1]](os.getcwd(), argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
