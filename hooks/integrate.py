#!/usr/bin/env python3
"""integrate.py — the integration queue: integrate lanes into the base branch, one at a time, under one lock.

    python3 .efficiency/integrate.py submit <branch> [--lane <name>] [--reviewed] [--wait] [--no-run]   # when the work is done
    python3 .efficiency/integrate.py run                               # drain the queue (started detached by submit)
    python3 .efficiency/integrate.py status [--all]
    python3 .efficiency/integrate.py exclusive --label release -- <cmd>   # a release/deploy, never beside an integration
    python3 .efficiency/integrate.py approve <branch>   # put an entry that stopped back in the queue
    python3 .efficiency/integrate.py thaw [--retry [--wait]]   # a post-merge failure is dealt with; --retry pushes again
    python3 .efficiency/integrate.py drop <branch>      # take an entry out
    python3 .efficiency/integrate.py prune              # remove landed worktrees nobody is in (the runner does it too;
                                                        # so do the ExitWorktree and SessionEnd hooks, once the session is out)
                                                        # and settle an entry whose branch and worktree were both removed
    python3 .efficiency/integrate.py --help
    Run by the framework itself: prune --after-session <worktree> --project <dir>; gate-proof;
    deliver-inplace --session <id> [--auto] [-m "<subject>"]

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
    stamp   only when the policy declares `queue.queue_stamp`: under the lock, on the
            rebased tip T, in a throwaway detached checkout outside the repository
            (`stamp_checkout_path`), never the lane's worktree. The command runs there and what it changes is
            committed as S (trailer `Efficiency-Stamp: <branch>`; no change, S = T).
            It is how files every branch would otherwise edit (a version, a changelog)
            are written once, by the queue, so two branches never collide on them
            (G-RELEASE-AT-QUEUE). The gate then runs in that same checkout, and the
            base is fast-forwarded to S. The lane's branch and worktree are touched
            by nothing but the rebase, so there is nothing to undo when the stamp,
            the gate or the merge fails, and nothing a lane edits can be lost.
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

The proof is keyed on the branch's own patch as well as on its tip: a clean
rebase gives the same changes a new sha, and the queue must not ask for the same
review again. A PASS recorded for a patch (`git patch-id --verbatim` of
base...tip, same base) holds for any tip carrying that patch; a changed hunk, an
added commit or a whitespace-only edit is another patch and has no proof, with
one exception (`review_id`): the paths of `queue.review_skip` (release notes) and
where the lines of a paragraph break in Markdown no critical pattern names. The
proof is kept in the repository of the branch the reviewer's diffs end in, which
is not always the one its session was in.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ship    # noqa: E402  the diary, the common dir, the job runner
import lanes   # noqa: E402  the lane registry, the policy reader, the framework's files

GATE_TIMEOUT = 1800
STEPS = ["check", "fetch", "rebase", "stamp", "gate", "merge", "push", "close"]
STAMP_TIMEOUT = 600
STAMP_TRAILER = "Efficiency-Stamp"


# ── where things are ─────────────────────────────────────────────────────────

def qdir(cwd):
    override = os.environ.get("EFFICIENCY_QUEUE_DIR")   # the selftest's sandbox
    if override:
        return override
    common = ship.common_dir(cwd)
    return os.path.join(common, "efficiency", "queue") if common else None


def git(*args, cwd=None, timeout=120):
    try:
        p = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, text=True, errors="replace",
                           timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def branch_tip(project, branch):
    """The commit the branch points at now, or "" when it is not there."""
    code, out = git("rev-parse", "--verify", "-q", "refs/heads/%s^{commit}" % branch, cwd=project)
    return out if code == 0 else ""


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


def braked(d):
    """The developer's brake, written and lifted by activity.py: while it is there no runner starts
    and none takes another entry. Not a freeze: nothing failed, so nobody is asked to fix it."""
    return ship.read(os.path.join(d, "paused.json"))


def postpone(d, session):
    """Remember an in-place delivery the brake held back: activity.py starts it on resume."""
    path = os.path.join(d, "paused-inplace.json")
    waiting = (ship.read(path) or {}).get("sessions") or []
    if session and session not in waiting:
        ship.write(path, {"sessions": waiting + [session]})


# ── the lock ─────────────────────────────────────────────────────────────────

def acquire(d, entry="", inplace=False):
    """(True, stale-or-None) when taken; (False, holder) when a live runner holds it.

    Created with O_EXCL, so two runners racing for it cannot both win. A lock
    whose process is dead is taken over — never silently: the caller gets the
    stale holder back, and the entry it held is resumed, not restarted."""
    path = os.path.join(d, "lock")
    me = {"pid": os.getpid(), "host": socket.gethostname(), "since": time.time(), "entry": entry,
          "session": os.environ.get("CLAUDE_CODE_SESSION_ID", "")}
    if inplace:
        me["inplace"] = True   # an in-place delivery: it never touches the working tree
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

def base_for(project, rec):
    """The branch an entry integrates into: the policy's, else the lane's, else main.
    One place, so the review hook and `submit` key a verdict on the same base."""
    return setting(project, "queue_base", None) or (rec or {}).get("base") or "main"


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
        "base": base_for(project, rec),
        "submitted": e.get("submitted") or time.time(), "resubmitted": time.time(),
        "fix_attempts": e.get("fix_attempts", 0),   # never reset by a resubmission
        "steps": {}, "step": None, "detail": "", "reported": False,
        "stamp_commit": None, "stamp_tip": None,
        "branch_tip": branch_tip(cwd, branch),   # what a vanished entry is judged by; empty overwrites an old one
    })
    # What a lane was opened as can be raised by what it turned out to touch, never lowered.
    critical = ((rec or {}).get("tier") == "critical"
                or lanes.branch_tier(cwd, branch, e["base"], project) == "critical")
    proof = None
    if critical:
        tip = git("rev-parse", branch, cwd=cwd)[1]
        proof = review_proof(d, tip, e["base"], cwd, project)
        if not proof:
            return fail("%s is critical-tier work (a lane opened --critical, or it touches a path the "
                        "policy declares critical), so it integrates only after its own review, and "
                        "the queue takes the reviewer's word, not yours: no efficiency:reviewer PASS "
                        "is recorded for its current tip %s%s. Delegate to the efficiency:reviewer "
                        "agent, from this branch's worktree, with `git diff %s...%s` and the task's "
                        "acceptance criteria; fix what it asks for and commit (a changed diff needs a "
                        "new review; a clean rebase, a re-wrapped paragraph or a queue.review_skip "
                        "file keeps it); on PASS submit again. Nobody else needs to approve it.%s"
                        % (branch, tip[:8], " (--reviewed does not stand in for it)"
                           if "--reviewed" in args else "", e["base"], branch,
                           review_diagnosis(d, branch, tip, e["base"])))
    e["status"] = "queued"
    e["reviewed"] = proof or False
    e["complex"] = critical   # a lane opened as critical keeps the full gate, however little it changed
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


def verdict_on(line, labelled):
    """The verdict one line states, or None. With `labelled`, only a line that
    carries the `Verdict` label counts. The word must end there: PASSABLE is not PASS."""
    s = line.strip().strip("*_`#>- ").upper()
    if s.startswith("VERDICT"):
        s = s[len("VERDICT"):].lstrip(" :*_`-")
    elif labelled:
        return None
    return next((v for v in VERDICTS if s.startswith(v) and (len(s) == len(v) or not s[len(v)].isalnum())),
                None)


def verdict_of(text):
    """The reviewer's verdict: the report ends with exactly one of the three
    (agents/reviewer.md), so its last non-empty line is read first — a "would PASS
    if" in the middle of a report is not a verdict. An optional `Verdict:` label,
    with markdown around it, may precede the word (G-VERDICT-LABEL).

    A reviewer sometimes opens with the verdict and ends on notes instead
    (`**Verdict: PASS.** The diff meets…`): three PASSes in a row went unrecorded
    that way. So when the last line has none, the first line counts — only with
    the `Verdict` label, since "Pass 1 of the review" is not a verdict, and only
    when no other labelled line disagrees with it (G-VERDICT-FIRST-LINE)."""
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    if not lines:
        return None
    v = verdict_on(lines[-1], False)
    if v or len(lines) < 2:
        return v
    first = verdict_on(lines[0], True)
    if first and all(verdict_on(ln, True) in (None, first) for ln in lines[1:]):
        return first
    return None


def reviews_dir(d):
    return os.path.join(d, "reviews")


OLD_HOOK = (" If the reviewer did answer PASS and nothing was recorded, this session started "
            "before the plugin was updated and still runs the old hook: resuming it with "
            "`claude --resume` fixes it (a /clear does not), and nobody has to write the proof "
            "by hand.")


def review_diagnosis(d, branch, tip, base):
    """The last sentence of a missing-review refusal: which cause the hook's own log
    points to. Wording only — it never makes or reads a proof, so a model writing to
    hook.log can change what a refusal says, never whether there is one. Lines from a
    hook older than the `branch` field say nothing and are skipped; any failure falls
    back to the old-session explanation."""
    try:
        last, other, away = None, None, None   # away: a run from or on this branch that read something else
        with open(os.path.join(reviews_dir(d), "hook.log"), errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or "branch" not in row:
                    continue
                if row.get("elsewhere"):
                    if branch in (row.get("about") or [branch]):
                        away = row
                    else:
                        other = row
                elif row.get("branch") == branch or (tip and row.get("sha") == tip):
                    last, away = row, None
                else:
                    other = row
        if away:
            return (" The reviewer's last run read %s, so its verdict was not recorded on %s: run "
                    "a new one whose diffs end in this branch only." % (away["elsewhere"], branch))
        if not last:
            if other and other.get("elsewhere"):   # the current hook runs: never "an old one"
                return (" The reviewer's last run here read %s, and no verdict was recorded on %s: "
                        "run one whose diffs end in this branch only." % (other["elsewhere"], branch))
            if other:   # the current hook runs, just not from this branch
                return (" The reviewer's last run was recorded on %s, not on %s: run it from this "
                        "branch's worktree." % (other.get("branch") if other.get("branch") not in ("", "HEAD")
                                               else "a detached HEAD", branch))
            return OLD_HOOK
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(last.get("at") or 0)))
        if not last.get("verdict"):
            return (" The reviewer ran (at %s) but no verdict could be read from its report, so "
                    "nothing was recorded: run it again and have it end with `Verdict: PASS` alone "
                    "on the last line." % when)
        sha = last.get("sha") or ""
        rec = (ship.read(os.path.join(reviews_dir(d), sha + ".json")) or {}) if sha else {}
        said = rec.get("verdict") or last["verdict"]
        if sha != tip:
            # Not "the change differs": a later verdict on the same change also withdraws a PASS.
            return (" The reviewer's latest verdict from this branch (%s, at %s) was given on %s, "
                    "not on the tip %s, and no PASS covers the tip's change, so it needs a new "
                    "review." % (said, when, sha[:8], tip[:8]))
        if said == "PASS" and not rec:
            # The hook wrote its log line, then failed before the record: not a withdrawal.
            return (" The review hook logged a PASS on this tip (at %s) but recorded nothing (no "
                    "reviews/%s.json): the hook failed after logging, so run the review again."
                    % (when, sha[:12]))
        if said == "PASS" and rec.get("base") and base and rec["base"] != base:
            return (" The reviewer's PASS on this tip (at %s) was given against %s, and this branch "
                    "now integrates onto %s, so it needs a new review." % (when, rec["base"], base))
        if said == "PASS":   # review_proof's other refusal: newest_verdict found a later non-PASS
            return (" The reviewer's PASS on this tip (at %s) was withdrawn by a later verdict on the "
                    "same change, given on another commit or branch, so it needs a new review." % when)
        return " The reviewer's latest verdict on this tip (at %s) was %s, which is not a PASS." % (when, said)
    except Exception:
        return OLD_HOOK


def patch_id(cwd, base, tip, paths=()):
    """The id of the patch `tip` adds to `base`, or None.

    Taken from the diff against the merge base, so a clean rebase of the same
    changes onto a moved base gives the same id and any other change does not.
    `--verbatim` keeps whitespace significant: without it an indentation-only edit
    (re-indented Python) would keep a PASS it never earned. The diff is spelled out
    so no user config (prefixes, external diff, textconv) can change what is hashed.
    With `paths`, only their part of it."""
    code, mb = git("merge-base", base, tip, cwd=cwd)
    if code != 0 or not mb:
        return None
    try:
        diff = subprocess.run(
            ["git", "--literal-pathspecs", "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false", "diff",
             "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--full-index",
             "--binary", "-U3", mb, tip, "--"] + list(paths), cwd=cwd, capture_output=True, timeout=120)
        if diff.returncode != 0 or not diff.stdout.strip():
            return None
        pid = subprocess.run(["git", "patch-id", "--verbatim"], cwd=cwd, input=diff.stdout,
                             capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    fields = pid.stdout.decode("utf-8", "replace").split()
    return fields[0] if pid.returncode == 0 and fields else None


# Constructs that hold lines the blank-line rule below would misread, tabs and CR included.
_OPAQUE = re.compile(r"[\r\t]|<(?:[!?]|pre|script|style|textarea)", re.I)
_FENCE = re.compile(r"( {0,3})(`{3,}(?=[^`]*$)|~{3,})")
_ITEM = re.compile(r" *(?:[-*+]|\d+[.)])(?: +|$)")
# What makes a line, or the content of a list item, something else than the text of a paragraph.
_NOT_TEXT = re.compile(r"$|[#<>=]|:::|\[[^\]]*\]:|(?:[-*_] *){2,}$|" + _ITEM.pattern)


def paragraphs(text):
    """Markdown as [(kind, lines)]: "text" for the lines of one paragraph or list item, whose breaks
    mean nothing; "line" for one line of anything else, blank ones included; "code" for a line where
    all whitespace may matter.

    It only has to be right when it says "text". So a block between two blank lines that holds one
    line of a table, a heading, a quote or HTML is "line" throughout, one that starts four spaces in
    is "code", and a file with a construct this does not follow to its end is "code" from top to
    bottom."""
    lines = text.split("\n")
    opaque = [("code", [l]) for l in lines]
    if _OPAQUE.search(text):
        return opaque
    out, block, fence, start = [], [], None, 0

    def close():
        if not block:
            return
        items = [_ITEM.match(l) for l in block]
        said = [l[m.end():] if m else l.strip() for l, m in zip(block, items)]
        if block[0].startswith("    "):
            out.extend(("code", [l]) for l in block)
        elif any("|" in l or _NOT_TEXT.match(t) or m and len(m.group(0)) - len(m.group(0).rstrip()) > 4
                 for l, t, m in zip(block, said, items)):
            out.extend(("line", [l]) for l in block)
        else:
            for line, item in zip(block, items):
                if out_block and not item and not out_block[-1][1][-1].endswith(("  ", "\\")):
                    out_block[-1][1].append(line)
                else:
                    out_block.append(("text", [line]))
            out.extend(out_block)
            out_block.clear()
        block.clear()
    out_block = []
    if lines[0].rstrip() == "---":      # frontmatter
        start = next((i + 1 for i, l in enumerate(lines[1:], 1) if l.rstrip() in ("---", "...")), 0)
        if not start:
            return opaque
        out.extend(opaque[:start])
    for line in lines[start:]:
        if fence:
            out.append(("code", [line]))
            if line.strip() and not line.startswith(fence[0]):
                return opaque            # the list item it was in has ended, and the fence with it
            if re.match(r" {0,3}%s+ *$" % re.escape(fence[1]), line):
                fence = None
            continue
        mark = _FENCE.match(line)
        if mark:
            close()
            fence = mark.groups()
            out.append(("code", [line]))
        elif "```" in line or "~~~" in line:
            return opaque
        elif not line.strip():
            close()
            out.append(("line", [line]))
        else:
            block.append(line)
    close()
    return out


def prose(text):
    """The text with each paragraph on one line: equal for two that differ only in where the lines
    of a paragraph break."""
    return "\n".join(" ".join([ls[0].rstrip() if len(ls) > 1 else ls[0]] + [l.strip() for l in ls[1:-1]]
                              + ([ls[-1].lstrip()] if len(ls) > 1 else [])) for _kind, ls in paragraphs(text))


def review_id(cwd, project, base, tip):
    """What a review of this change is about, as an id: `patch_id` less what needs no second look.

    Left out: the paths of `queue.review_skip`, and in Markdown no critical pattern names, where a
    paragraph's lines break. A re-wrapped paragraph and a reworded release note were each buying
    the whole review again. The patterns come from the main checkout, and are part of the id: a
    branch cannot exempt itself, nor a pattern added later reach back to an older PASS. None when
    nothing reviewable is left, or on any doubt: then only `patch_id` counts."""
    import fnmatch
    try:
        critical = lanes.tier_patterns(project, "critical")
        skip = lanes.policy_list(project, "queue", "review_skip")
        skipped = [lanes.strict_glob(p) for p in skip]
        # Git names files from the top and reads the names it is given from where it stands.
        code, cwd = git("rev-parse", "--show-toplevel", cwd=cwd)
        if code != 0 or not cwd:
            return None
        code, mb = git("merge-base", base, tip, cwd=cwd)
        if code != 0 or not mb:
            return None

        def read_git(*args):
            return subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True, timeout=120,
                                  check=True).stdout.decode("utf-8")

        def words(sha, mode):
            text = "absent" if mode == "000000" else "text " + prose(read_git("cat-file", "blob", sha))
            return hashlib.sha256(text.encode("utf-8")).hexdigest()
        fields = read_git("diff", "--raw", "-z", "--no-renames", "--no-abbrev", mb, tip).split("\0")
        verbatim, rows = [], []
        for row, path in zip(fields[::2], fields[1::2]):
            old, new, old_sha, new_sha, _status = row.lstrip(":").split()
            if path == lanes.POLICY or any(fnmatch.fnmatch(path, p) for p in critical):
                verbatim.append(path)
            elif any(p.match(path) for p in skipped):
                continue
            elif path.endswith(".md") and {old, new} <= {"000000", "100644", "100755"}:
                rows.append([path, old, new, words(old_sha, old), words(new_sha, new)])
            else:
                verbatim.append(path)
        rest = patch_id(cwd, base, tip, verbatim) if verbatim else ""
        if rest is None or not (verbatim or rows):
            return None
        return hashlib.sha256(json.dumps([rest, rows, critical, skip]).encode("utf-8")).hexdigest()
    except (OSError, subprocess.SubprocessError, ValueError, re.error):
        return None


def review_proof(d, tip, base=None, cwd=None, project=None):
    """The recorded PASS for this change, or None.

    A record for exactly this commit decides: a later verdict on the same commit
    replaces an earlier one. Failing that, a verdict recorded against the same
    patch on the same base counts (`via: "patch-id"`): a clean rebase makes a new
    tip of unchanged work, and three opus reviews per rebase were the cost of not
    knowing it. So does one on the same `review_id` (`via: "review-id"`).
    The newest verdict on either is the one that counts, so a later
    CHANGES REQUESTED withdraws an earlier PASS, on its own commit too. A record without a patch id (made
    before this existed) is good for its own commit only."""
    if not d or not tip:
        return None
    rec = ship.read(os.path.join(reviews_dir(d), tip + ".json"))
    if rec and rec.get("sha") == tip:
        if rec.get("verdict") != "PASS" or (rec.get("base") and base and rec["base"] != base):
            return None
        if rec.get("patch_id") or rec.get("review_id"):
            # A newer verdict on the same patch withdraws this one, whatever commit it was
            # given on: the branch may have been put back to this tip after it.
            newest = newest_verdict(d, rec.get("patch_id"), rec.get("review_id"), rec.get("base"))
            if newest and newest.get("verdict") != "PASS":
                return None
        return rec
    if not base or not cwd:
        return None
    pid = patch_id(cwd, base, tip)
    rid = review_id(cwd, project, base, tip) if project else None
    newest = newest_verdict(d, pid, rid, base)
    if newest and newest.get("verdict") == "PASS":
        return dict(newest, via="patch-id" if pid and newest.get("patch_id") == pid else "review-id")
    return None


def newest_verdict(d, pid, rid, base):
    """The latest recorded review, whatever its verdict, of this patch or this `review_id` on this
    base."""
    best = None
    try:
        names = os.listdir(reviews_dir(d))
    except OSError:
        return None
    for n in names:
        if not n.endswith(".json"):
            continue
        r = ship.read(os.path.join(reviews_dir(d), n))
        if not isinstance(r, dict) or r.get("base") != base:
            continue
        if not (pid and r.get("patch_id") == pid or rid and r.get("review_id") == rid):
            continue
        try:
            at = float(r.get("at") or 0)
        except (TypeError, ValueError):
            at = 0.0
        if best is None or at > best[0]:
            best = (at, r)
    return best[1] if best else None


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


# ── which branch a reviewer read ─────────────────────────────────────────────

SHELL_VAR = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
SHELL_LEAD = ("export", "if", "then", "else", "do", "while", "{", "!", "time")


def shell_lines(command):
    """The tokens of each line of a shell command. A quoted string that spans lines is one
    token, and a heredoc's body is left out: neither is commands, whatever it looks like."""
    lines, i = command.replace("\\\n", " ").splitlines(), 0
    while i < len(lines):
        tokens = []
        for j in range(i + 1, min(len(lines), i + 400) + 1):
            lexer = shlex.shlex("\n".join(lines[i:j]), posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            if j < len(lines) and j > i + 1 and not set(lines[j - 1]) & set("'\""):
                continue   # a line with no quote cannot close one: not worth parsing again
            try:
                tokens, i = list(lexer), j
                break
            except ValueError:   # a quote still open: the string goes on
                continue
        else:
            i += 1
        for at, token in enumerate(tokens[:-1]):
            end = tokens[at + 1].lstrip("-") if token == "<<" else None
            if end and end in (x.strip() for x in lines[i:]):   # `1<<2` has no end line: no body
                while lines[i].strip() != end:
                    i += 1
                i += 1
        yield tokens


def git_reads(command, cwd):
    """[(directory, args)] for each `git diff|log|show` a shell command runs; `args` starts
    with the subcommand. Follows cd, pushd, popd, `git -C`, NAME=value and ( ); a directory it
    cannot work out is None, never a guess."""
    out, env, stack, words = [], {}, [], []
    here, back, pushed = cwd, None, []   # where it is, where `cd -` goes, where popd goes

    def moved(base, to):
        to = os.path.expanduser(to)
        if "$" in to or "`" in to or not (base or os.path.isabs(to)):
            return None
        return os.path.normpath(os.path.join(base or "/", to))

    for tokens in shell_lines(command):
        for token in tokens + [";"]:
            if not token or set(token) - set("();<>|&"):
                words.append(token)
                continue
            w = [SHELL_VAR.sub(lambda m: env.get(m.group(1) or m.group(2), m.group(0)), x) for x in words]
            words = []
            while w and (w[0] in SHELL_LEAD or re.match(r"\w+=", w[0])):
                name, eq, value = w.pop(0).partition("=")
                if eq:
                    env[name] = value
            if w and w[0] in ("cd", "pushd", "popd"):
                to = next((x for x in w[1:] if x == "-" or not x.startswith("-")), "~" if w[0] == "cd" else "$")
                if w[0] == "pushd":
                    pushed.append(here)
                if w[0] == "popd":
                    here, back = pushed.pop() if pushed else None, here
                else:
                    here, back = back if to == "-" else moved(here, to), here
            elif w and w[0] == "git":
                at, i = here, 1
                while i < len(w) and w[i].startswith("-"):
                    if w[i] == "-C" and i + 1 < len(w):
                        at = moved(at, w[i + 1])
                    i += 2 if w[i] in ("-C", "-c") else 1
                if w[i:i + 1] and w[i] in ("diff", "log", "show"):
                    out.append((at, w[i:]))
            for c in token:
                if c == "(":
                    stack.append((here, back, list(pushed)))
                elif c == ")" and stack:
                    here, back, pushed = stack.pop()
    return out


def diff_end(args):
    """What a `git diff` compares up to: the right side of `A..B` or `A...B` (HEAD when empty),
    or the second of two revisions. "" for a diff of the working tree."""
    revs = [a for a in (args[:args.index("--")] if "--" in args else args)[1:] if not a.startswith("-")]
    for a in revs:
        if ".." in a and not a.startswith((".", "/")):
            return a.rpartition("..")[2] or "HEAD"
    return revs[1] if len(revs) > 1 else ""


def in_temp(path):
    return any(os.path.realpath(path).startswith(os.path.realpath(t) + os.sep)
               for t in (tempfile.gettempdir(), "/tmp"))


def reviewed_elsewhere(transcript, cwd, branch):
    """What the reviewer read, when that is evidently not the session's branch; None when it
    is, or when nothing says otherwise.

    {"common", "branch", "seen"}: the one branch its diffs end in, and when it last read that
    repository. {"why", "repos"}: not the session's, and not one branch either; `repos` maps
    each repository with a queue to the branches read there. The fact is the
    reviewer's own commands (§ 52), never what it or its caller says."""
    mine, named, homes, seen, ended = ship.common_dir(cwd), {}, {}, {}, False
    marked = lambda c: c == mine or os.path.isdir(os.path.join(c, "efficiency"))   # noqa: E731
    ends = {}

    def end_branch(common, at, end):
        """The local branch `end` names, or "": a commit id names none, the base is not reviewed."""
        if end == "HEAD":
            code, name = git("symbolic-ref", "-q", "--short", "HEAD", cwd=at)
            name = name if code == 0 else ""
        else:
            name = end if branch_tip(at, end) else ""
        return "" if name == base_for(os.path.dirname(common), None) else name

    try:
        fh = open(transcript or "", errors="replace")
    except OSError:
        return None
    with fh:
        for line in fh:
            if '"tool_use"' not in line:
                continue
            try:
                row = json.loads(line)
                if row["type"] != "assistant":   # a copy of an earlier request, not a call
                    continue
                for c in row["message"]["content"]:
                    if c["type"] != "tool_use":
                        continue
                    if c["name"] == "SubagentHandback":
                        ended = True   # what follows is another round, perhaps on another branch
                    if c["name"] != "Bash":
                        continue
                    for at, args in git_reads(c["input"]["command"], row["cwd"]):
                        common = ship.common_dir(at) if at and os.path.isdir(at) else None
                        if not common:
                            continue
                        homes.setdefault(common, at)
                        seen[common] = lanes.parse_iso(row.get("timestamp")) or 0
                        end = diff_end(args) if args[0] == "diff" and marked(common) else ""
                        if not end:
                            continue
                        if (at, end) not in ends:
                            ends[(at, end)] = end_branch(common, at, end)
                        if ends[(at, end)]:
                            if ended:
                                named, ended = {}, False
                            named[(common, ends[(at, end)])] = True
            except (ValueError, LookupError, TypeError, AttributeError):
                continue
    if (mine, branch) in named or (not named and (not homes or mine in homes)):
        return None
    if len(named) == 1:
        common, name = next(iter(named))
        return {"common": common, "branch": name, "seen": seen[common]}
    if named:
        return {"why": ", ".join("%s of %s" % (b, os.path.dirname(c)) for c, b in sorted(named)),
                "repos": {c: [b for k, b in named if k == c] for c, _ in named}}
    # Only commit ids, in other repositories. Neither a clone of the session's own work nor a
    # repository made in a temporary directory to try something out is one.
    other = {c for c, at in homes.items() if marked(c) or not in_temp(c) and
             git("cat-file", "-e", git("rev-parse", "HEAD", cwd=at)[1] + "^{commit}", cwd=cwd)[0] != 0}
    if not other:
        return None
    return {"why": "commits of %s, and no branch a queue there knows"
                   % ", ".join(sorted(os.path.dirname(c) for c in other)),
            "repos": {c: [] for c in other if marked(c)}}


def moved_since(project, branch, seen):
    """True unless the branch's reflog shows it has not moved after `seen`."""
    _, out = git("log", "-g", "-1", "--date=unix", "--format=%gd", "refs/heads/" + branch, "--", cwd=project)
    m = re.search(r"@\{(\d+)\}", out)
    return not m or int(m.group(1)) > seen


def log_review(d, row):
    os.makedirs(reviews_dir(d), exist_ok=True)
    with open(os.path.join(reviews_dir(d), "hook.log"), "a") as fh:
        fh.write(json.dumps(row) + "\n")


def hook_subagent_stop(payload):
    """`SubagentStop`: when the reviewer agent finishes, write down its verdict and the
    commit it is about (G-REVIEWED-PROOF; the payload is § 36): the session's HEAD, unless
    the reviewer's own commands read another branch, whose repository then gets the record
    (reviewed_elsewhere). When they read several others, or none by name, nobody does.

    Never fatal: a hook that cannot record leaves the branch unreviewed, which
    the queue then refuses and says why. A PASS given while the worktree has
    uncommitted changes is not recorded — the reviewer read a diff that does not
    match any commit the queue could be shown. Nor is one given on another branch that has
    moved since the reviewer last read its repository."""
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
    try:
        code, tip = git("rev-parse", "HEAD", cwd=cwd)
        tip = tip if code == 0 else ""
        branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)[1] if tip else ""
    except Exception:   # never fatal: the log line below must still be written
        tip, branch = "", ""
    try:
        other = reviewed_elsewhere(payload.get("agent_transcript_path"), cwd, branch)
    except Exception:   # never fatal, and no looser than before this existed: the session's HEAD
        other = None
    # Every firing is logged, verdict or not: whether this hook runs at all for a
    # given kind of subagent is the platform fact the proof rests on (§ 40). The
    # branch and commit let a refusal say which of its causes it was (review_diagnosis).
    row = {"at": time.time(), "agent_id": payload.get("agent_id") or "", "verdict": verdict or "",
           "from": "message" if verdict_of(report) else ("handback" if verdict else "none")}
    tree, late = cwd, False   # the working tree whose uncommitted changes the reviewer may have read
    if other and not other.get("branch"):
        about = {d: [branch]}   # in each queue, the branches that may ask why they have no verdict
        for c, names in other["repos"].items():
            about.setdefault(qdir(os.path.dirname(c)), []).extend(names)
        for q, names in about.items():
            log_review(q, dict(row, branch="", sha="", elsewhere=other["why"], about=names))
        return
    if other:
        cwd, mine, branch = os.path.dirname(other["common"]), branch, other["branch"]
        tip, tree = branch_tip(cwd, branch), branch_worktree(cwd, branch)
        late = moved_since(cwd, branch, other["seen"])
        log_review(d, dict(row, branch="", sha="", elsewhere="%s of %s" % (branch, cwd), about=[mine]))
        d = qdir(cwd)
    log_review(d, dict(row, branch=branch, sha=tip))
    if not verdict or not tip:
        return
    if verdict == "PASS" and late:
        verdict = "PASS-ON-AN-EARLIER-COMMIT"
    elif verdict == "PASS" and tree and lanes.uncommitted(tree):
        verdict = "PASS-WITH-UNCOMMITTED-CHANGES"
    project = lanes.main_checkout(cwd)
    rec = next((r for r in lanes.records(project) if r.get("branch") == branch and r.get("status") == "open"),
               None)
    base = base_for(project, rec)
    record = {"sha": tip, "verdict": verdict, "branch": branch,
              "agent": payload.get("agent_type"), "session": payload.get("session_id") or "",
              "at": time.time(), "base": base}
    if not verdict.startswith("PASS-"):   # the diff read is no commit's: no patch to key on
        pid = patch_id(cwd, base, tip)
        if pid:
            record["patch_id"] = pid
        rid = review_id(cwd, project, base, tip)
        if rid:
            record["review_id"] = rid
    ship.write(os.path.join(reviews_dir(d), tip + ".json"), record)


SETTLED = ("done", "waiting", "frozen", "fixing", "vanished")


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
        if braked(d) and status != "running":
            stalled = ("the developer stopped background work here. The branch keeps its place in the "
                       "queue and integrates when they resume it: do not submit it again, do not resume "
                       "it yourself, and report it as not landed yet")
            break
        # No live runner for a few seconds — a dirty main checkout paused it, or
        # an entry ahead did: waiting longer changes nothing.
        idle = 0 if held_by_other(project) else idle + 1
        if waits_for_gate(d):   # this entry, or the one ahead of it
            start += 1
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
        gate = (e.get("steps", {}).get("gate") or {}).get("detail", "")
        if gate:
            print("  gate: " + gate)
        for r in after:
            print("  after: %s — %s%s" % (r.get("label"), r.get("status"),
                                         " (%s)" % r["note"] if r.get("note") else
                                         " (NOT run: it cannot be undone, the developer decides; ask them)"
                                         if r.get("confirm") else
                                         " (NOT run: it comes after `%s`)" % r["waits"] if r.get("waits") else
                                         " (a task step: yours to do now)" if r.get("status") == "todo"
                                         else ""))
        left = [r for r in after if r.get("confirm") or r.get("waits")]
        if any(r.get("confirm") for r in left):
            # Whole: the reason, and what a yes and a no run. Not marked as told: a lane waiting here
            # has nobody to ask, and the developer's own session hears it at its next prompt.
            print(ship.todo_text("integrate", sorted(left, key=lambda r: r.get("started", 0))))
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
    own = os.path.join(project, ".efficiency", "integrate.py")
    script = own if os.path.isfile(own) else os.path.abspath(__file__)
    ship.detach([sys.executable, script, "run"], cwd=project)


# ── run ──────────────────────────────────────────────────────────────────────

def cmd_run(cwd, args):
    project = lanes.main_checkout(cwd)
    d = qdir(project)
    if not d or not os.path.isdir(d):
        return 0
    while True:
        if frozen(d) or braked(d):
            return 0
        ok, holder = acquire(d)
        if not ok:
            return 0   # a live runner is draining the queue already
        if holder:
            print("took over a stale lock from pid %s (%s)" % (holder.get("pid"), holder.get("entry")))
        os.environ["EFFICIENCY_QUEUE_HOLDER"] = str(os.getpid())
        try:
            if braked(d):   # again with the lock in hand: the brake may have come meanwhile
                return 0
            try:
                prune(project, d)
            except Exception:   # a sweep must never stop an integration
                pass
            try:
                sweep_orphan_stamp_checkouts(project, d)
            except Exception:
                pass
            branches = [e for e in entries(d) if e.get("kind") != "inplace"]   # delivered by their own
            todo = [e for e in branches if e.get("status") == "running"] or \
                   [e for e in branches if e.get("status") == "queued"]
            if not todo:
                if deliver_held(project, d):
                    continue   # a branch submitted meanwhile found the lock busy: it is ours to take
                return 0
            e = todo[0]
            if e.get("status") == "running":
                e["resumed"] = time.time()   # its runner died mid-way: resume, do not restart
            e["status"] = "running"
            doing(e, "check")
            paused = integrate(project, d, e)
            if paused:
                return 0
        finally:
            release(d)


HELD_ENTRY = "steps-put-off"


def deliver_held(project, d):
    """Run the steps put off while other branches waited (`batch:`), now that none does. True when
    they were, and the queue may hold something new.

    Not left to the last branch: it may have failed, or been dropped, and what landed before it would
    never be delivered. Its own entry, never a branch's, whose outcome is its own."""
    path = os.path.join(d, "held-steps.json")
    base = setting(project, "queue_base", "main")
    if not os.path.exists(path) or lanes.uncommitted(project) \
            or git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)[1] != base:
        return False   # kept for when the checkout is clean and on it: the steps run in its tree
    e = {"branch": HELD_ENTRY, "base": base, "status": "running", "submitted": time.time(),
         "steps": {s: {"status": "ok", "at": time.time()} for s in ("merge", "push", "close")},
         "_path": entry_path(d, HELD_ENTRY)}
    remote = setting(project, "queue_remote", "origin")
    has_remote = git("remote", "get-url", remote, cwd=project)[0] == 0
    if has_remote and git("fetch", "-q", remote, base, cwd=project, timeout=300)[0] == 0:
        git("merge", "--ff-only", "-q", "%s/%s" % (remote, base), cwd=project)
    doing(e, "push")
    _, failure = push_step(project, e, remote, base, has_remote, only_held=True)
    try:
        os.remove(path)   # only now: a runner that dies above leaves it, and the next one delivers
    except OSError:
        pass
    if failure:
        freeze(d, e, "push", failure)
        return True
    e.update(status="done", done=time.time())
    save(e)
    return True


def occupied(wt):
    """True when a process has its working directory inside `wt` — a session still
    working there (measured, § 35). Unknown (no lsof) counts as occupied: a
    worktree is only ever removed on evidence that nobody is in it.

    `caffeinate` does not count: Claude Code starts its own (`caffeinate -i -t 300`)
    in the session's cwd and leaves it there for five minutes after the session has
    moved out (observed, § 45). It holds a power assertion and touches no file, so
    it would keep a worktree nobody works in for the length of its timer."""
    try:
        p = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fcn"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return True
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith("n")]
    if p.returncode != 0 or not lines:
        return True   # lsof always sees its own cwd: nothing listed means it could not look
    root = os.path.realpath(wt)
    command = ""
    for line in p.stdout.splitlines():
        if line.startswith("p"):
            command = ""
        elif line.startswith("c"):
            command = line[1:]
        elif line.startswith("n") and command != "caffeinate":
            path = line[1:]
            if path == root or path.startswith(root + os.sep):
                return True
    return False


CLAUDE_LOCK = re.compile(r"^claude session (.+) \(pid (\d+) start (.+)\)$")


def process_start(pid):
    """`ps`'s start time of `pid` as Claude Code writes it into its lock (whitespace
    collapsed, C locale, UTC: measured, § 45), "" when it cannot be read."""
    try:
        p = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=10, env=dict(os.environ, LC_ALL="C", TZ="UTC"))
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(p.stdout.split()) if p.returncode == 0 else ""


def claude_lock_stale(reason):
    """Whether the lock Claude Code put on a worktree it created is a dead session's.

    True: the pid is not running, or it is running and started at another time
    than the lock says (the pid was reused). False: that process is alive, or is
    running and its start cannot be read — the lock stays. None: not Claude Code's
    lock (a bare one, someone else's reason): it is never ours to lift."""
    m = CLAUDE_LOCK.match((reason or "").strip())
    if not m:
        return None
    pid, start = int(m.group(2)), " ".join(m.group(3).split())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OverflowError:
        return None   # no pid Claude Code could have written: not its lock
    except OSError:
        pass   # EPERM: it exists, owned by someone else
    seen = process_start(pid)
    return bool(seen) and seen != start


def worktree_locks(project):
    """{realpath of worktree: lock reason} for every locked worktree ("" for a bare lock)."""
    _, out = git("worktree", "list", "--porcelain", cwd=project)
    locks, path = {}, None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = os.path.realpath(line[9:])
        elif line == "locked" or line.startswith("locked "):
            locks[path] = line[7:]
    return locks


def prune(project, d):
    """Remove the worktree and branch of work that has landed and whose session has gone.

    A session that moved itself into a worktree (§ 31) and integrated leaves both
    behind — only a lane is closed by the queue (G-MOVED-SESSION-CLEANUP). Taken
    only on evidence, every one of them required: the worktree is under
    .claude/worktrees/, it is not an open lane's, its branch is merged into the
    base (and was integrated, or has moved past it: a branch still AT the base is
    a worktree just made), nothing uncommitted, nothing queued for it, and no
    process has its working directory inside. A worktree Claude Code locked is
    unlocked, and only then removed, once all of that holds and the lock is a
    dead session's (claude_lock_stale); any other lock keeps it. Then the entries
    whose branch and worktree are both gone are settled (settle_vanished). Returns
    the branches removed."""
    base = setting(project, "queue_base", None) or git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)[1]
    root = os.path.join(os.path.realpath(project), lanes.WORKTREES) + os.sep
    open_lanes = {os.path.realpath(r.get("worktree") or "") for r in lanes.records(project)
                  if r.get("status") == "open"}
    queued = {e["branch"] for e in entries(d) if e.get("status") not in ("done", "vanished")}
    done = {e["branch"] for e in entries(d) if e.get("status") == "done"}
    _, out = git("worktree", "list", "--porcelain", cwd=project)
    removed, path, branch, lock = [], None, None, None
    for line in out.splitlines() + [""]:
        if line.startswith("worktree "):
            path, branch, lock = line[9:], None, None
        elif line == "locked" or line.startswith("locked "):
            lock = line[7:]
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
            if lock is not None:
                if not claude_lock_stale(lock) or git("worktree", "unlock", wt, cwd=project)[0] != 0:
                    continue
            if git("worktree", "remove", wt, cwd=project)[0] == 0:
                git("branch", "-d", br, cwd=project)
                ship.close_dir(project, wt, "worktree removed: %s landed in %s" % (br, base))
                removed.append(br)
    settle_vanished(project, base, d)
    close_vanished(project, base, root, d)
    return removed


def branch_gone(project, branch):
    """True only when git answered and the branch is not there; a git that failed is not evidence."""
    ref = "refs/heads/" + branch
    code, out = git("for-each-ref", "--format=%(refname)", ref, cwd=project)
    return code == 0 and ref not in out.splitlines()


def commit_present(project, sha):
    """True or False when git answered, None when it could not: a commit it collected is an answer."""
    code, out = git("rev-list", "--no-walk", "--ignore-missing", sha, cwd=project)
    return None if code != 0 else sha in out.split()


def settle_vanished(project, base, d):
    """Settle the entries that stopped (`waiting`, `fixing`) and whose branch and worktree were both removed.

    Nobody is left to act on them, yet the status line kept saying "integration stopped". A session
    removes its own worktree and branch with `git worktree remove` and `branch -D`, or with
    ExitWorktree's `remove`, and nothing of the queue's sees it. The entry becomes `done` when the
    last commit it recorded (`branch_tip`, never `tip`, which is an earlier landing's after a
    resubmission) is in the base, else `vanished`, which says so once (`attention`) and leaves the
    status line. Taken only on evidence: the branch is not there and git said so, the worktree path
    does not exist; undetermined leaves the entry as it is. `submit` takes no queue lock, so the
    entry is read again before it is written, and a resubmission wins."""
    for e in entries(d):
        br, wt = e.get("branch"), e.get("worktree")
        if e.get("kind") == "inplace" or e.get("status") not in ("waiting", "fixing") or not br:
            continue
        if (wt and os.path.lexists(wt)) or not branch_gone(project, br):
            continue
        into = e.get("base") or base
        sha = e.get("branch_tip") or ""
        present = commit_present(project, sha) if sha else False
        landed = landed_in(project, sha, into) if present else False
        if present is None or landed is None:
            continue   # git did not answer: the next sweep asks again
        now = ship.read(e["_path"]) or {}
        if now.get("status") != e.get("status") or now.get("resubmitted") != e.get("resubmitted") \
                or not branch_gone(project, br):
            continue
        if landed:
            e.update(status="done", tip=sha, done=time.time(),
                     detail="landed in %s outside the queue; branch and worktree removed" % into)
        else:
            if not sha:
                last = ("The queue recorded no commit for it (an entry written by an older version); "
                        "`git fsck --lost-found` lists unreachable commits if the work is needed.")
            elif present:
                last = ("The last commit the queue saw is `%s`: if the work is still needed, `git branch %s %s` "
                        "brings it back until git collects it, then submit it again from a worktree."
                        % (sha, br, sha))
            else:
                last = "The last commit the queue saw, `%s`, is no longer in the repository." % sha
            e.update(status="vanished", reported=False,
                     detail="Integration of %s is closed without landing: it had stopped at step %s, then its "
                            "branch and worktree were both removed, and %s does not hold its commits as they "
                            "were. %s If that work reached %s in another form or was abandoned, nothing is "
                            "left to do. Mention it to the developer in one line; there is nothing for them "
                            "to run." % (br, e.get("step") or "-", into, last, into))
        save(e)


def landed_in(project, tip, base):
    """Every commit of `tip` is in `base`, as itself or as an equal patch — the queue rebases
    before it merges, so the commits that landed are not the ones a job ran on. None when git
    could not answer, which is not evidence either way."""
    code, out = git("cherry", base, tip, cwd=project)
    return None if code != 0 else not any(line.startswith("+") for line in out.splitlines())


def close_vanished(project, base, root, d):
    """Dismiss the open failures of worktrees removed by something other than the queue.

    close_dir covers the removals this file and `lanes.py close` make. A worktree
    also goes by `git worktree remove` run by a session, or by ExitWorktree's
    `remove`, and neither closes its failures: they stayed red for good.
    So a failure whose directory under .claude/worktrees/ no longer exists is
    closed here, on evidence that the worktree's work landed: its branch, if it
    is still there, is wholly in the base; if it is gone, the queue landed the
    branch of that same worktree after the job ran, and that tip is in the base.
    Not the commit the job ran on: a setup runs on the commit the worktree was
    cut from, always in the base, whatever was committed after it. A worktree
    deleted by hand with work that never landed keeps its failure open. Returns
    how many."""
    landed = [e for e in entries(d) if e.get("status") == "done" and e.get("tip")]
    n = 0
    for r in ship.open_failures(ship.jobs(project)):
        cwd = os.path.realpath(r.get("cwd") or "")
        if not cwd.startswith(root) or os.path.exists(cwd):
            continue
        br = r.get("branch") or ""
        if br and git("rev-parse", "-q", "--verify", "refs/heads/" + br, cwd=project)[0] == 0:
            if not landed_in(project, br, base):
                continue
        elif not any(os.path.realpath(e.get("worktree") or "") == cwd and e.get("branch") == br
                     and (e.get("done") or 0) >= (r.get("started") or 0)
                     and landed_in(project, e["tip"], base) for e in landed):
            continue
        why = "worktree removed outside the queue: %s landed in %s" % (br, base)
        if ship.update(r["_path"], dismissed=why) is not None:
            n += 1
    return n

PRUNE_WAIT = 30   # seconds a session's own worktree is given to be left, once it has said it is done


def wait_unoccupied(project, wt, deadline):
    """Poll until `wt` is gone, or nobody is inside and its Claude lock is absent or stale.
    True when so, False at the deadline."""
    while True:
        if not os.path.exists(wt):
            return True
        lock = worktree_locks(project).get(os.path.realpath(wt))
        if not occupied(wt) and (lock is None or claude_lock_stale(lock)):
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.5)


def prune_after_session(project, wt):
    """The worker behind the ExitWorktree and SessionEnd hooks: wait for the session to
    be out of `wt`, take the queue lock, prune, and write down what it did (prune.log).
    Never fatal (CLAUDE.md rule 2)."""
    d = qdir(project)
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    try:
        wait = float(os.environ.get("EFFICIENCY_PRUNE_WAIT") or PRUNE_WAIT)
    except ValueError:
        wait = PRUNE_WAIT
    deadline = time.time() + wait
    # One waiter per worktree. SessionEnd fires again and again for one live session (seen in
    # prune.log: a `kept: timeout` every few seconds for one target), and each fire detached
    # another waiter polling lsof for the whole deadline (G-PRUNE-WAITER-STORM). A waiter already
    # on this target will do what this one would; this one leaves no line, which is the storm.
    claim = waiter_claim(d, wt) if wt else None
    if wt and not claim:
        return
    try:
        prune_waited(project, d, wt, deadline)
    finally:
        if claim:
            try:
                os.remove(claim)
            except OSError:
                pass


def waiter_claim(d, wt):
    """Take the one-waiter claim on `wt`: the claim file's path, or None when a live waiter
    holds it. A claim whose process is gone is taken over."""
    path = os.path.join(d, "prune-wait-%s.json" % hashlib.sha256(
        os.path.realpath(wt).encode()).hexdigest()[:12])
    me = {"pid": os.getpid(), "host": socket.gethostname(), "target": os.path.realpath(wt)}
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            holder = ship.read(path) or {}
            if holder and ship.alive(holder):
                return None
            if not holder:   # just created, not yet written: a live waiter, unless it is old
                try:
                    if time.time() - os.path.getmtime(path) < 10:
                        return None
                except OSError:
                    continue
            try:
                os.remove(path)
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w") as fh:
            json.dump(me, fh)
        return path
    return None


def prune_waited(project, d, wt, deadline):
    """Wait for `wt` to be left, then prune under the queue lock; prune.log says what came of it."""
    gone, why = [], ""
    ready = wait_unoccupied(project, wt, deadline) if wt else True
    if not ready:
        why = "timeout"
    else:
        while True:
            ok, _ = acquire(d, entry="prune")
            if ok:
                try:
                    gone = prune(project, d)
                finally:
                    release(d)
                break
            if time.time() >= deadline:
                why = "queue busy"
                break
            time.sleep(1)
    if wt and os.path.exists(wt) and not why:
        why = "occupied" if occupied(wt) else "kept"
    log_prune(d, wt, gone, why)


def log_prune(d, wt, gone, why):
    with open(os.path.join(d, "prune.log"), "a") as fh:
        fh.write(json.dumps({"at": time.time(), "target": wt or "", "removed": gone, "kept": why}) + "\n")


def hook_prune(payload, event):
    """`PostToolUse` ExitWorktree and `SessionEnd`: start a detached prune for the worktree
    the session is leaving (§ 45), on `keep` and on `remove` alike: `remove` takes nothing the
    queue would, but it can leave an entry with neither branch nor worktree, which the sweep
    settles. Parses, gates and spawns, nothing else: at SessionEnd claude is still inside, so the
    worker polls until it is not. A SessionEnd whose cwd is the deleted worktree still sweeps. Only
    an adopted project is swept — one with .efficiency/policy.md — and the worker runs from "/", for a
    process started inside the worktree would be what occupies it."""
    cwd = payload.get("cwd") or ""
    if not cwd or (not os.path.isdir(cwd) and not lanes.worktree_root(cwd)):
        return
    if event == "exit-worktree" and (payload.get("tool_input") or {}).get("action") not in ("keep", "remove"):
        return
    project = lanes.main_checkout(cwd)
    if not project or not os.path.isfile(os.path.join(project, ".efficiency", "policy.md")):
        return
    wt = lanes.session_worktree(cwd, project) if event == "session-end" else None
    ship.detach([sys.executable, os.path.abspath(__file__), "prune", "--after-session", wt or "",
                 "--project", project], cwd="/", timeout=5)


def cmd_prune(cwd, args):
    if "--after-session" in args:
        try:
            wt = args[args.index("--after-session") + 1]
            project = args[args.index("--project") + 1] if "--project" in args else lanes.main_checkout(cwd)
            prune_after_session(project, wt)
        except Exception as exc:   # never fatal for its own defects (CLAUDE.md rule 2), never silent
            try:
                log_prune(qdir(project), wt, [], "error: %s" % exc)
            except Exception:
                pass
        return 0
    project = lanes.main_checkout(cwd)
    d = qdir(project)
    if not d:
        return fail("not inside a git repository")
    os.makedirs(d, exist_ok=True)
    # A runner holds the lock a little past the entry `--wait` reports settled (its after:
    # steps, the next entry's sweep), so a prune asked for right after one is given that
    # long, bounded, before it says the queue is busy (G-SELFTEST-INTEGRATE-FLAKES).
    deadline = time.time() + PRUNE_WAIT
    while True:
        ok, _ = acquire(d, entry="prune")
        if ok:
            break
        if time.time() >= deadline:
            return fail("an integration is running; prune after it")
        time.sleep(0.5)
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


def doing(e, step):
    """Write down the step that starts now, and whose process it is.

    `steps` holds how each one ended, and a resumed entry carries the ends of its earlier attempt,
    so it cannot say what is in progress. Who stops an integration decides on this and nothing else."""
    e["doing"] = {"step": step, "at": time.time(), "pid": os.getpid(), "host": socket.gethostname()}
    save(e)


def integrate(project, d, e):
    """Take one entry through its steps. True when the queue must pause."""
    base, branch, wt = e["base"], e["branch"], e.get("worktree")
    done = {s for s, v in e.get("steps", {}).items() if v.get("status") == "ok"}
    drop_leftover_checkouts(project, e)   # a runner killed after the merge never reached its `finally`

    # check — every time, even when resuming: the checkout may have moved since.
    code, head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)
    dirty = lanes.uncommitted(project)
    if head != base or dirty:
        e["status"] = "queued"
        e["detail"] = ("paused: the main checkout is %s" %
                       ("on %s, not %s" % (head, base) if head != base else
                        "dirty (%s)%s" % (", ".join(dirty[:5]), inplace_owners(project))))
        save(e)
        return True
    mark(e, "check", "ok")

    remote = setting(project, "queue_remote", "origin")
    has_remote = git("remote", "get-url", remote, cwd=project)[0] == 0
    doing(e, "fetch")
    if has_remote:
        code, out = git("fetch", "-q", remote, base, cwd=project, timeout=300)
        if code != 0:
            return freeze(d, e, "fetch", "cannot fetch %s/%s: %s" % (remote, base, out))
        if git("merge-base", "--is-ancestor", "%s/%s" % (remote, base), base, cwd=project)[0] != 0:
            code, out = git("merge", "--ff-only", "-q", "%s/%s" % (remote, base), cwd=project)
            if code != 0 and "merge" not in done:
                return freeze(d, e, "fetch", "%s and %s/%s have diverged: %s" % (base, remote, base, out))
            if code != 0:
                redo = stamp_across_remote_move(project, e, remote, base, branch)
                if isinstance(redo, str):
                    return freeze(d, e, "fetch", redo)
                if redo:
                    done -= {"rebase", "stamp", "gate", "merge"}
                else:
                    stuck = rebase_onto_remote(project, d, e, remote, base, out)
                    if stuck:
                        return freeze(d, e, "fetch", stuck)
    mark(e, "fetch", "ok")

    stamping = bool(setting(project, "queue_stamp", ""))
    if "merge" not in done and e.get("stamp_commit") and e.get("stamp_tip") \
            and git("rev-parse", branch, cwd=project)[1] == e["stamp_tip"] \
            and git("merge-base", "--is-ancestor", e["stamp_commit"], base, cwd=project)[0] == 0:
        # A runner died after the merge, before writing it down: the stamp commit is already
        # on the base, and stamping again would land a second one.
        e["tip"] = e["stamp_tip"]
        mark(e, "merge", "ok", "merged by an earlier runner")
        done.add("merge")

    if "merge" not in done:
        doing(e, "rebase")
        if not wt or not os.path.isdir(wt):
            return premerge(project, d, e, "rebase", "the branch's worktree %s is gone" % wt)
        if lanes.uncommitted(wt):
            return premerge(project, d, e, "rebase", "uncommitted changes in %s: %s"
                            % (wt, ", ".join(lanes.uncommitted(wt)[:5])))
        if git("merge-base", "--is-ancestor", base, branch, cwd=wt)[0] != 0:
            code, out = git("rebase", base, cwd=wt, timeout=300)
            if code != 0:
                _, files = git("diff", "--name-only", "--diff-filter=U", cwd=wt)
                git("rebase", "--abort", cwd=wt)
                return premerge(project, d, e, "rebase", "rebasing %s onto %s conflicts in: %s\n%s"
                                % (branch, base, files.replace("\n", ", ") or "?", out))
        mark(e, "rebase", "ok")

        tip = git("rev-parse", branch, cwd=project)[1]
        if git("merge-base", "--is-ancestor", tip, base, cwd=project)[0] == 0:
            # Nothing to integrate (a landed branch submitted again with no new work): stamping
            # it would land a second stamp on work the base already holds.
            e["tip"] = tip
            mark(e, "merge", "ok", "nothing to integrate: %s is already in %s" % (branch, base))
            done.add("merge")

    if "merge" not in done:
        gate = queue_gate(project)
        if stamping:
            e.pop("stamp_commit", None)
            e.pop("stamp_subject", None)
            e["stamp_tip"] = tip
            save(e)
            tmp, sha = None, None
            try:
                try:
                    tmp = stamp_checkout_path(project, branch)
                    if e.get("stamp_checkout") and e["stamp_checkout"] != tmp:
                        drop_stamp_checkout(project, e["stamp_checkout"])
                    e["stamp_checkout"] = tmp   # recorded: a resumed runner drops what an earlier one made
                    save(e)
                    drop_stamp_checkout(project, tmp)   # a killed runner's leftover
                    os.makedirs(os.path.dirname(tmp), exist_ok=True)
                except Exception as exc:   # an unusable temp location must not wedge the queue head
                    return premerge(project, d, e, "stamp", "the stamp checkout could not be prepared at %s: %s.%s"
                                    % (tmp or "<system temp>/efficiency-stamp", exc, QUEUE_FAULT), again=False)
                code, out = git("worktree", "add", "-f", "--detach", tmp, tip, cwd=project)
                if code != 0:
                    return premerge(project, d, e, "stamp", "could not make the stamp checkout: %s.%s" % (out[-800:], QUEUE_FAULT),
                                    again=False)
                doing(e, "stamp")
                failure, sha = run_stamp(project, e, tmp)
                if failure:
                    return premerge(project, d, e, "stamp", failure, again=False)
                e["stamp_commit"] = sha
                save(e)   # before the merge: a runner that dies after it can then tell it happened
                mark(e, "stamp", "ok", e.get("stamp_subject") or "")
                gate, waived = gate_for(project, gate, base, sha, e.get("complex"))
                if gate:
                    code, log = run_gate(d, e, gate, tmp, project, quick=bool(waived))
                    if code != 0:
                        if sha != tip:
                            _, changed = git("diff", "--name-only", tip, sha, cwd=project)
                            why = ("The gate was red on `%s` plus the queue's stamp commit `%s`, which "
                                   "changed: `%s`. Log: `%s`. Run the gate on your branch. If it is red "
                                   "there, the cause is your own commit: fix it, commit, and submit again "
                                   "with `%s`. If it is green there, the red comes from the stamp: that is "
                                   "a stamp or script bug, not yours to fix by editing what the stamp "
                                   "writes; do not change the branch, report it in your handback and do "
                                   "not resubmit."
                                   % (branch, e.get("stamp_subject") or "", changed.replace("\n", ", "), log,
                                      resubmit_command(e)))
                        else:
                            why = ("the gate `%s` exited %s on the rebased %s. Log: %s"
                                   % (gate, code, branch, log))
                        return premerge(project, d, e, "gate", why + "\n" + ship.log_tail({"log": log}, 25),
                                        again=sha == tip)
                    if git("rev-parse", "HEAD", cwd=tmp)[1] != sha:
                        return premerge(project, d, e, "gate", "The gate moved HEAD of the stamp checkout although it was "
                                        "green: the gate command commits or checks out in its working tree. "
                                        "That is a defect of the gate or its script, not of the branch: do "
                                        "not change the branch, report it in your handback, and do not "
                                        "resubmit.", again=False)
                mark(e, "gate", "ok", waived)
                if gate and not waived:   # a quick gate proves nothing to a release
                    record_gate_proof(d, e, tmp, gate, tree=git("rev-parse", sha + "^{tree}", cwd=project)[1])
                doing(e, "merge")
                code, out = git("merge", "--ff-only", "-q", sha, cwd=project)
                if code != 0:
                    return premerge(project, d, e, "merge", "%s (stamped) does not fast-forward onto %s: %s"
                                    % (branch, base, out))
                e["tip"] = tip   # what close needs once the branch is gone: the lane's own tip
                mark(e, "merge", "ok")
            except Exception as exc:   # nothing unexpected may escape and leave the entry `running`
                if sha and git("merge-base", "--is-ancestor", sha, base, cwd=project)[0] == 0:
                    # The stamp is already on the base: the merge happened, only what followed failed.
                    e["tip"] = tip
                    mark(e, "merge", "ok", "landed; an error followed: %r" % (exc,))
                else:
                    return premerge(project, d, e, "stamp", "unexpected error in the stamped integration: %r.%s"
                                    % (exc, QUEUE_FAULT), again=False)
            finally:
                if tmp:
                    drop_stamp_checkout(project, tmp)
        else:
            mark(e, "stamp", "ok", "")
            # The sha the gate judges, fixed before it runs: a commit the lane makes while the
            # gate runs was never gated, so it is not what lands (G-UNSTAMPED-LATE-COMMIT).
            gate, waived = gate_for(project, gate, base, tip, e.get("complex"))
            if gate:
                code, log = run_gate(d, e, gate, wt, project, quick=bool(waived))
                # The autopilot's rule, one rule in one place: green is exit 0.
                if code != 0:
                    return premerge(project, d, e, "gate", "the gate `%s` exited %s on the rebased %s. Log: %s\n%s"
                                    % (gate, code, branch, log, ship.log_tail({"log": log}, 25)))
            mark(e, "gate", "ok", waived)
            moved = git("rev-parse", branch, cwd=project)[1] != tip
            # The proof names the gated tree, not whatever the worktree holds by now.
            record_gate_proof(d, e, wt, "" if waived else gate, tree=git("rev-parse", tip + "^{tree}", cwd=project)[1])

            doing(e, "merge")
            code, out = git("merge", "--ff-only", "-q", tip, cwd=project)
            if code != 0:
                return premerge(project, d, e, "merge", "%s does not fast-forward onto %s: %s" % (branch, base, out))
            # What close needs once the branch is gone (G-LANE-CLOSE-MERGED).
            e["tip"] = tip
            mark(e, "merge", "ok", "merged %s, the commit the gate ran on; %s has moved on since and "
                 "its later commits are not in %s: submit again to land them" % (tip[:8], branch, base)
                 if moved else "")

    if "push" not in done:
        doing(e, "push")
        pushed, failure = push_step(project, e, remote, base, has_remote)
        if failure:
            return freeze(d, e, "push", failure if pushed else
                          "the push of %s failed after the merge:\n%s" % (base, failure))

    # A resumed runner meets a lane its first close already closed: that is ok, not failed
    # (G-QUEUE-RESUMED-CLOSE-FAILED).
    if e.get("lane") and (lanes.lane(project, e["lane"]) or {}).get("status") == "closed":
        mark(e, "close", "ok")
    elif e.get("lane"):
        doing(e, "close")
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


def inplace_owners(project):
    """What a pause on a dirty checkout says about dirt that is someone's in-place work."""
    try:
        owners = {}
        for path in lanes.dirty_paths(project) or []:
            sid, alive = lanes.in_place_owner(project, path)
            if sid:
                owners[sid] = alive
        return "".join(": in-place work of session %s, delivered at its turn end" % sid[:8] if alive else
                       ": left in place by session %s, no longer running" % sid[:8]
                       for sid, alive in sorted(owners.items()))
    except Exception:   # a message must never stop the queue
        return ""


def resubmit_command(e):
    return "python3 .efficiency/lanes.py integrate %s --wait" % (e.get("lane") or e["branch"])


QUEUE_FAULT = (" This is a fault of the queue's environment or of the stamp script, not of the branch: "
               "do not change the branch, report it in your handback, and do not resubmit.")


def drop_leftover_checkouts(project, e):
    """Remove the stamp checkout a killed runner left, from the path recorded on the entry (the
    computed one too, when a stamp is declared). The lock is held, so no live runner owns it."""
    paths = [e.get("stamp_checkout")]
    try:
        if setting(project, "queue_stamp", ""):
            paths.append(stamp_checkout_path(project, e["branch"]))
    except Exception:
        pass
    for path in dict.fromkeys(p for p in paths if p):
        drop_stamp_checkout(project, path)


def stamp_checkout_path(project, branch):
    """Where the throwaway stamp checkout lives: deterministic per (project, branch), and outside
    the repository. Under `.git` a tool that fences `.git` refuses a plugin there (the gate of this
    very repo runs `claude plugin eval`), so a gate run in the checkout must not sit inside it."""
    key = hashlib.sha256(os.path.realpath(project).encode()).hexdigest()[:12]
    name = "%s-%s" % (branch.replace("/", "__"), hashlib.sha256(branch.encode()).hexdigest()[:8])
    return os.path.join(tempfile.gettempdir(), "efficiency-stamp", key, name)   # injective: a/b != a__b


def sweep_orphan_stamp_checkouts(project, d):
    """Remove the stamp checkouts no queue entry owns. Called with the lock held, so no live
    runner is using one. `drop` keeps the checkout of an entry a live runner holds, and removing
    the entry then left nothing that remembered the path (G-STAMP-ORPHAN-AFTER-DROP): a leftover
    under the system temp directory, and a stale `git worktree` registration. Returns how many."""
    root = os.path.dirname(stamp_checkout_path(project, "x"))
    owned = set()
    for e in entries(d):
        for path in (e.get("stamp_checkout"), stamp_checkout_path(project, e.get("branch") or "")):
            if path:
                owned.add(os.path.realpath(path))
    found = {}   # by real path: the temp dir is reached through a symlink on macOS
    try:
        for n in os.listdir(root):
            found.setdefault(os.path.realpath(os.path.join(root, n)), os.path.join(root, n))
    except OSError:
        pass
    _, out = git("worktree", "list", "--porcelain", cwd=project)
    real_root = os.path.realpath(root)
    for line in out.splitlines():
        if line.startswith("worktree ") and os.path.realpath(line[9:]).startswith(real_root + os.sep):
            found.setdefault(os.path.realpath(line[9:]), line[9:])   # registered, its directory or not
    n = 0
    for real, path in sorted(found.items()):
        if real not in owned:
            drop_stamp_checkout(project, path)
            n += 1
    return n


def drop_stamp_checkout(project, tmp):
    """Remove the throwaway stamp checkout, whatever state it is in. Never `worktree prune`:
    that is repo-wide and would touch other worktrees' records."""
    git("worktree", "remove", "-f", "-f", tmp, cwd=project)
    shutil.rmtree(tmp, ignore_errors=True)


def run_stamp(project, e, tmp):
    """Run `queue.queue_stamp` in the stamp checkout `tmp` and commit what it changed.

    (failure, sha): `failure` is None when it worked (nothing changed, or committed), else
    why not; `sha` is HEAD of `tmp` afterwards (the commit, or the tip when nothing changed).
    The commit is made here, not by the command: the framework's own files are left out of
    it, and the trailer marks it as the queue's stamp. Its subject is the command's last
    line of output. `tmp` is thrown away by the caller, so a failure leaves nothing to
    revert, and the lane's branch and worktree are never touched."""
    cmd = setting(project, "queue_stamp", "")
    head = git("rev-parse", "HEAD", cwd=tmp)[1]
    if not cmd:
        return None, head
    env = dict(os.environ, EFFICIENCY_STAMP_BRANCH=e["branch"], EFFICIENCY_STAMP_BASE=e["base"])
    try:
        p = subprocess.run(cmd, shell=True, cwd=tmp, env=env, capture_output=True, text=True,
                           errors="replace",
                           timeout=STAMP_TIMEOUT)
        code, out = p.returncode, (p.stdout or "")
        err = (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        code, out, err = -1, "", "timed out after %ds" % STAMP_TIMEOUT
    except OSError as exc:
        code, out, err = -1, "", str(exc)
    if code != 0:
        return ("The queue's stamp `%s` exited %s on `%s` rebased onto `%s`. It ran in a throwaway "
                "checkout that has been removed; your branch and worktree were not touched. Do not "
                "edit the files the stamp writes (VERSION, CHANGELOG...) on this branch. If the output "
                "names an input your branch provides (e.g. a release fragment), fix that and submit "
                "again with `%s`. Otherwise this is a bug in the stamp script: say so in your handback and do "
                "not resubmit.\n%s" % (cmd, code, e["branch"], e["base"], resubmit_command(e), err[-1500:])), head
    if not lanes.uncommitted(tmp):
        return settle(tmp, None, head)
    git("add", "-A", "--", ".", *[":(exclude)" + f for f in sorted(lanes.FRAMEWORK_FILES)], cwd=tmp)
    if git("diff", "--cached", "--quiet", cwd=tmp)[0] == 0:
        return settle(tmp, None, head)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    subject = "chore(release): %s" % (lines[-1] if lines else "stamp")
    code, msg = git("commit", "-q", "-m", subject[:200], "-m", "%s: %s" % (STAMP_TRAILER, e["branch"]), cwd=tmp)
    if code != 0:
        return "committing the stamp of `%s` failed: %s.%s" % (cmd, msg[-800:], QUEUE_FAULT), head
    e["stamp_subject"] = subject[:200]
    return settle(tmp, None, git("rev-parse", "HEAD", cwd=tmp)[1])


def settle(tmp, failure, sha):
    """The gate must see exactly the tree that will be merged. The checkout is ours alone, so
    whatever the stamp wrote and did not commit (ignored files, the framework's own files left
    out of the commit) is removed; if anything is still there, the stamp is refused."""
    if failure:
        return failure, sha
    git("clean", "-fdxq", cwd=tmp)
    left = git("status", "--porcelain", "--ignored", cwd=tmp)[1]
    if left:
        lines = left.splitlines()
        tracked = [ln[3:] for ln in lines if not ln.startswith(("??", "!!"))]
        return ("the stamp left changes that its commit does not carry, so the gate would run on a tree "
                "that is not the one merged. Paths left: %s.%s%s"
                % (", ".join(ln[3:] for ln in lines[:8]),
                   (" A tracked file the stamp modified and the queue does not commit (a framework "
                    "file) is the cause: %s." % ", ".join(tracked[:5])) if tracked else "",
                   QUEUE_FAULT)), sha
    return None, sha


def queue_gate(project):
    """queue_gate, when set, is what integration requires; else the gate."""
    return setting(project, "queue_gate", "") or setting(project, "gate", "")


def gate_waived(project, base, ref):
    """Why the queue's gate is not run on `ref`, or "" when it must be.

    A two-line note under `.claude/memory/` cost 265 s of test suite and coverage
    to land, for a diff the gate never reads. The project, which alone knows what
    its gate reads, declares those paths in `queue: gate_skip:`; when every file
    the integration changes matches one, the gate is skipped and the entry says
    so. One file outside the list, or a diff git cannot list, and the gate runs.
    Both sides of a rename are counted, so moving a file out of a skipped path
    is gated. The `after:` steps are not affected: they keep their own conditions."""
    if not lanes.policy_list(project, "queue", "gate_skip"):
        return ""
    code, out = git("diff", "--name-only", "--no-renames", base, ref, cwd=project)
    return waived_files(project, out.splitlines() if code == 0 else [])


def gate_for(project, gate, base, ref, announced_complex=False):
    """(the command to run on `ref`, what to say when it is not the full gate).

    Proportional to the change (`lanes.level`): none for files the gate does not read, the policy's
    `quick_gate` for a small one, the full gate for everything else and whenever no quick one is
    declared, or the work was opened as complex. Judged on the diff that lands, the stamp's own
    files included."""
    if not gate:
        return "", ""
    waived = gate_waived(project, base, ref)
    if waived:
        return "", waived
    quick = setting(project, "quick_gate", "")
    if quick and not announced_complex:
        files, exact = lanes.changed(project, base, ref)
        name, why = lanes.level(project, files, exact)
        if name == "small":
            return quick, "quick: %s, so `%s` ran instead of the full gate" % (why, quick)
    return gate, ""


def waived_files(project, files):
    """gate_waived's rule for a list of paths: "" unless every one matches queue.gate_skip.
    An empty list is gated: nothing listed is not the same as nothing changed."""
    patterns = [lanes.strict_glob(p) for p in lanes.policy_list(project, "queue", "gate_skip")]
    if not patterns or not files or not all(any(p.match(f) for p in patterns) for f in files):
        return ""
    return "skipped: all %d changed file(s) match queue.gate_skip" % len(files)


WAITS_FOR_GATE = "waiting for the gate of "


def waits_for_gate(d):
    """True while the entry in progress waits for another project's gate: whoever waits for this queue
    does not count that time as the queue being slow."""
    return any(str((e.get("doing") or {}).get("step")).startswith(WAITS_FOR_GATE)
               for e in entries(d) if e.get("status") == "running")


def gate_wait(project):
    """How long a full gate waits for its turn on this machine, in seconds. 0: not at all."""
    try:
        return max(0, int(setting(project, "gate_wait", "1800")))
    except ValueError:
        return 1800


def run_gate(d, e, gate, cwd, project, quick=False):
    """(exit code, log path) of the gate run in `cwd`. A full one waits for the turn of this machine
    (ship.gate_turn), for as long as `queue.gate_wait` says; a quick one never does."""
    log = os.path.join(d, "gate-%s.log" % e["branch"].replace("/", "__"))
    wait = 0 if quick else gate_wait(project)
    try:
        with open(log, "w") as fh, ship.gate_turn(project, wait, lambda who: doing(e, WAITS_FOR_GATE + who)) as env:
            e["gate_began"] = time.time()
            doing(e, "quick gate" if quick else "gate")
            p = subprocess.run(gate, shell=True, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT,
                               timeout=GATE_TIMEOUT)
        code = p.returncode
    except subprocess.TimeoutExpired:
        code = -1
    except OSError as exc:
        code = -1
        open(log, "a").write(str(exc))
    return code, log


def stamp_across_remote_move(project, e, remote, base, branch):
    """The base holds this entry's stamp commit, the push lost to a remote that moved, and the
    base must now be rebased onto the remote. A stamp commit is never carried across: its
    version, changelog and section numbers were computed from the old base, and rebased they
    would be stale or would clash with the stamp of whoever pushed first (G-STAMP-REMOTE-MOVED).

    None when there is no unpushed stamp of this entry: the ordinary recovery applies. True
    when the integration is redone instead: the base is put back at the remote, and the
    entry's rebase, stamp, gate and merge run again on it, so the stamp is computed afresh and
    gated. Only when nothing else is in the way, and counted against `fix_retries` with the
    other recoveries (CLAUDE.md rule 3). Otherwise a string: why the queue stays frozen."""
    sha = e.get("stamp_commit")
    if not sha or git("merge-base", "--is-ancestor", sha, base, cwd=project)[0] != 0:
        return None   # not on the base: nothing of this entry's stamp to carry
    if git("merge-base", "--is-ancestor", sha, "%s/%s" % (remote, base), cwd=project)[0] == 0:
        return None   # the remote already has it
    limit = int(setting(project, "fix_retries", "2") or 2)
    head = git("rev-parse", base, cwd=project)[1]
    why = ("%s holds the queue's stamp commit %s for %s, which %s/%s does not have, and the remote has "
           "moved on. A stamp is never rebased across a remote move, because what it wrote was "
           "computed from the old base. " % (base, sha[:8], branch, remote, base))
    if e.get("diverge_fixes", 0) >= limit:
        return why + "Redoing the integration on the remote was tried %d time(s) already." % e.get(
            "diverge_fixes", 0)
    if head != sha:
        return why + ("It cannot be redone by itself: %s has commits after the stamp (%s), "
                      "which are not the queue's to move." % (base, head[:8]))
    if git("rev-parse", branch, cwd=project)[1] != e.get("stamp_tip"):
        return why + ("It cannot be redone by itself: %s has moved since it was stamped, and what "
                      "it has gained was not part of what was submitted. Submit it again once "
                      "the base is back at %s/%s." % (branch, remote, base))
    e["diverge_fixes"] = e.get("diverge_fixes", 0) + 1
    code, out = git("reset", "--hard", "-q", "%s/%s" % (remote, base), cwd=project)
    if code != 0:
        return why + "Putting %s back at %s/%s failed: %s" % (base, remote, base, out)
    for step in ("rebase", "stamp", "gate", "merge"):
        e.get("steps", {}).pop(step, None)
    for key in ("stamp_commit", "stamp_subject", "stamp_tip"):
        e.pop(key, None)
    save(e)
    return True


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
        code, log = run_gate(d, e, gate, project, project)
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


def record_gate_proof(d, e, wt, gate, tree=None):
    """Write down that the gate was green on this exact tree.

    A release that follows the integration runs the same gate on the same tree,
    ~2 minutes for nothing (G-DOUBLE-GATE). The merge is a fast-forward, so the
    tree gated in the lane's worktree IS the tree the base now holds; a tree
    sha is what makes the claim checkable rather than trusted."""
    if not gate:
        return
    code = 0
    if tree is None:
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


def premerge(project, d, e, step, detail, again=True):
    """Only this lane is affected: record, start its fix, move on. `again=False` when the detail
    itself says not to submit again (a stamp failure, a red gate the stamp caused)."""
    doing(e, "repair")   # first: a step that failed is no longer one to interrupt
    mark(e, step, "failed", detail)
    # The tip the entry is judged by if its branch and worktree are both removed (settle_vanished);
    # every way a branch entry becomes waiting or fixing passes here.
    e["branch_tip"] = branch_tip(project, e["branch"]) or e.get("branch_tip") or ""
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
    if again:
        how = ("Fix it on this branch, in this worktree: rebase onto %s yourself if the failure was a "
               "conflict, make the gate green, commit. Then submit it again with "
               "`python3 .efficiency/lanes.py integrate %s --wait`. " % (e["base"], e.get("lane") or e["branch"]))
    else:
        how = "Follow the instructions above; they say whether to submit again. "
    brief = ("The integration queue could not take branch %s into %s. Step `%s` failed:\n\n%s\n\n%s"
             "Do not merge into %s yourself. Carry this through to completion without checking in."
             % (e["branch"], e["base"], step, detail[:3000], how, e["base"]))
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
    if not d or frozen(d) or braked(d) or held_by_other(cwd):
        return False
    if any(e.get("status") == "queued" for e in entries(d)) or os.path.exists(os.path.join(d, "held-steps.json")):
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
        end += 2 if waits_for_gate(d) else 0
        time.sleep(2)
    try:
        env = dict(os.environ, EFFICIENCY_QUEUE_HOLDER=str(os.getpid()))
        return subprocess.run([sys.executable, os.path.join(HERE, "ship.py"), "--label", label, "--"]
                              + command, cwd=cwd, env=env).returncode
    finally:
        release(d)
        kick(project)


def push_step(project, e, remote, base, has_remote, only_held=False):
    """Push the base through ship.py, labelled `integrate`, so the `after:` steps run.

    (pushed, failure): failure is "" when the push and every step after it succeeded;
    with pushed False it is the push's own output, with pushed True the failed step."""
    env = dict(os.environ, EFFICIENCY_QUEUE_HOLDER=str(os.getpid()), EFFICIENCY_QUEUE_ENTRY=e["branch"])
    if has_remote:
        code, before = git("rev-parse", "--verify", "-q", "%s/%s" % (remote, base), cwd=project)
        env["EFFICIENCY_BEFORE"] = before if code == 0 else ""
    if only_held:
        env["EFFICIENCY_ONLY_HELD"] = "1"
    command = "git push %s %s" % (remote, base) if has_remote else "true"
    p = subprocess.run([sys.executable, os.path.join(HERE, "ship.py"), "--label", "integrate",
                        "--", command], cwd=project, env=env, capture_output=True, text=True)
    job = next((line.split()[1] for line in p.stdout.splitlines()
                if line.startswith(ship.MARKER + " ")), "")
    if p.returncode != 0:
        return False, (p.stdout + p.stderr)[-1500:] or "exit %s" % p.returncode
    failed = [r for r in ship.jobs(project) if r.get("after") == job and r.get("status") == "failed"]
    if failed:
        failed.sort(key=lambda r: not r.get("note"))   # the step itself says what its verify found
        return True, ("after the integration, the step `%s` failed%s. Log: %s"
                      % (failed[0].get("label"), ": " + failed[0]["note"] if failed[0].get("note") else "",
                         failed[0].get("log")))
    mark(e, "push", "ok", job)
    return True, ""


# ── in place ─────────────────────────────────────────────────────────────────
#
# A session granted in-place work (lanes.in_place_allowed) delivers it here, at
# the end of its turn (the Stop hook starts this detached) or when it runs
# `lanes.py integrate --wait` itself. The shared checkout holds other people's
# edits, so nothing here touches its working tree: the commit C is built off to
# the side from HEAD plus the registry's files (a temporary index), the gate runs
# in a throwaway checkout of C, and only a green or waived gate moves the base,
# by compare-and-swap, after which the index is brought level for those files
# alone. Every failure before that leaves the base where it was: nothing to undo.

def inplace_entry(d, session, base):
    branch = "inplace-" + re.sub(r"[^A-Za-z0-9_-]", "_", session)[:8]   # a name, not a git branch
    path = entry_path(d, branch)
    e = ship.read(path) or {"branch": branch, "kind": "inplace", "session": session,
                            "base": base, "submitted": time.time(), "steps": {}}
    e["_path"] = path
    return e


def inplace_update(reg_path, change):
    """Apply `change` to a session's registry, under the claim `lanes.in_place_allowed` grants
    under, so a file granted meanwhile is not lost. False, and nothing written, when the claim
    cannot be had: a registration kept too long is dropped next time, a lost one never lands."""
    d = os.path.dirname(reg_path)
    # Each try waits about 5 s: three outlast lanes.INPLACE_CLAIM_STALE, so a dead holder's goes.
    claim = lanes._claim(d) or lanes._claim(d) or lanes._claim(d)
    if not claim:
        return False
    try:
        reg = lanes.read(reg_path)
        if reg:
            change(reg)
            if reg.get("files"):
                lanes.write(reg_path, reg)
            else:
                os.remove(reg_path)
        return True
    except OSError:
        return False
    finally:
        try:
            os.remove(claim)
        except OSError:
            pass


def inplace_fail(project, reg_path, e, why, counted, tree=""):
    """Write down why delivery stopped. A counted failure raises the registry's
    attempts (read and written here only), and remembers what it failed on."""
    def note(reg):
        if counted:
            reg.update(attempts=reg.get("attempts", 0) + 1, failed_hash=tree)
        reg["last_failure"] = why

    inplace_update(reg_path, note)
    e.update(status="waiting", detail=why, reported=False)
    save(e)
    print("not delivered: " + why)
    return 1


def inplace_snapshot(project, files):
    """The tree HEAD plus `files` would make, without touching the real index: (tree, error)."""
    d = qdir(project)
    index = os.path.join(d, "inplace-index-%d" % os.getpid())
    env = dict(os.environ, GIT_INDEX_FILE=index)
    try:
        for args in (["read-tree", "HEAD"], ["--literal-pathspecs", "add", "-A", "--"] + files,
                     ["write-tree"]):
            p = subprocess.run(["git"] + args, cwd=project, env=env, capture_output=True, text=True,
                               timeout=120)
            if p.returncode != 0:
                return "", (p.stdout + p.stderr).strip()[-800:]
        return p.stdout.strip(), ""
    except (OSError, subprocess.SubprocessError) as exc:
        return "", str(exc)
    finally:
        try:
            os.remove(index)
        except OSError:
            pass


def deliver_in_place(project, session, auto=False, message=""):
    """Commit, gate and push what `session` registered in place. 0 landed or nothing
    to land; 1 not landed, and why is printed and written on the registry.

    `auto` (the Stop hook) gives up at once when attempts have reached
    queue.fix_retries + 1, or when the files are exactly what failed last time: a
    red gate is not run again on every turn end. Run by hand it always tries once."""
    started = time.time()   # before the wait for the lock: see inplace_prune
    project = lanes.main_checkout(project)
    reg_path = lanes.inplace_registry(project, session)
    reg = lanes.read(reg_path) if reg_path else None
    if not reg or not reg.get("files"):
        return 0
    limit = int(setting(project, "fix_retries", "2") or 2) + 1
    if auto and reg.get("attempts", 0) >= limit:
        return 1
    d = qdir(project)
    os.makedirs(d, exist_ok=True)
    wait = int(setting(project, "exclusive_wait", "1800") or 1800)
    end = time.time() + wait
    os.environ["CLAUDE_CODE_SESSION_ID"] = session
    while True:
        ok = not braked(d) and acquire(d, entry="inplace-" + session[:8], inplace=True)[0]
        if braked(d):   # looked at again with the lock in hand: the brake may have come meanwhile
            if ok:
                release(d)
            postpone(d, session)
            print("not delivered: the developer stopped background work here. The changes stay in the "
                  "checkout and are delivered when they resume it; do not resume it yourself")
            return 1
        if ok:
            break
        if time.time() > end:
            print("not delivered: the integration lock stayed busy for %ds" % wait)
            return 1
        time.sleep(2)
    os.environ["EFFICIENCY_QUEUE_HOLDER"] = str(os.getpid())
    try:
        return _deliver_in_place(project, d, session, reg_path, auto, message, started)
    finally:
        release(d)
        kick(project)


def _deliver_in_place(project, d, session, reg_path, auto, message, started):
    base = setting(project, "queue_base", "main")
    remote = setting(project, "queue_remote", "origin")
    has_remote = git("remote", "get-url", remote, cwd=project)[0] == 0
    e = inplace_entry(d, session, base)
    reg = lanes.read(reg_path) or {}

    # A delivery killed between moving the base and levelling the index: finish it.
    if e.get("step") == "advancing" and e.get("c") and git("rev-parse", base, cwd=project)[1] == e["c"]:
        git("--literal-pathspecs", "reset", "-q", "--", *e.get("files", []), cwd=project)
        return _push_in_place(project, d, e, reg_path, remote, base, has_remote, started)

    code, head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=project)
    if head != base:
        return inplace_fail(project, reg_path, e, "the main checkout is on %s, not %s" % (head, base), False)
    if frozen(d):
        return inplace_fail(project, reg_path, e, "the integration queue is frozen", False)
    dirty = lanes.dirty_paths(project)
    if dirty is None:
        return inplace_fail(project, reg_path, e, "cannot read the checkout's status", False)
    files = sorted(set(reg.get("files", {})) & set(dirty))
    if not files:
        inplace_prune(project, reg_path, started)
        return 0
    for f in files:
        tier = lanes.path_tier(project, f)
        if tier:
            return inplace_fail(project, reg_path, e, "%s is %s-tier now: deliver it on a branch" % (f, tier),
                                True)
    e.update(status="running", detail="", files=files)
    doing(e, "prepare")

    if has_remote:
        code, out = git("fetch", "-q", remote, base, cwd=project, timeout=300)
        if code != 0:
            return inplace_fail(project, reg_path, e, "cannot fetch %s/%s: %s" % (remote, base, out), False)
        upstream = "%s/%s" % (remote, base)
        if git("merge-base", "--is-ancestor", upstream, base, cwd=project)[0] != 0:
            if git("merge-base", "--is-ancestor", base, upstream, cwd=project)[0] != 0:
                return inplace_fail(project, reg_path, e, "%s has commits %s does not, and the remote has "
                                    "commits it does not: not rewritten in place" % (base, upstream), True)
            code, out = git("merge", "--ff-only", "-q", upstream, cwd=project)
            if code != 0:
                return inplace_fail(project, reg_path, e, "the remote changed a file being edited here, so "
                                    "%s cannot catch up with it: %s" % (base, out[-600:]), True)
    old = git("rev-parse", base, cwd=project)[1]
    tree, err = inplace_snapshot(project, files)
    if not tree:
        return inplace_fail(project, reg_path, e, "could not build the commit: " + err, True)
    if auto and reg.get("failed_hash") == tree:
        e.update(status="waiting")
        save(e)
        return 1   # exactly what failed last time: nothing changed since, nothing to try
    subject = message or reg.get("message") or "chore: in-place changes (%s)" % ", ".join(files[:3])
    body = subject + "\n\n" + "\n".join(lanes.trailers(session)) + "\n"
    p = subprocess.run(["git", "commit-tree", tree, "-p", old], cwd=project, input=body,
                       capture_output=True, text=True)
    c = p.stdout.strip()
    if p.returncode != 0 or not c:
        return inplace_fail(project, reg_path, e, "could not commit: " + p.stderr[-600:], True, tree)

    gate = queue_gate(project)
    size, exact = lanes.changed(project, old, c)
    name, why = lanes.level(project, size, exact)
    if name == "complex":   # the reviewer's word is taken on a branch, and nowhere else
        return inplace_fail(project, reg_path, e, "this is complex work (%s), which integrates after its "
                            "review: move it to a branch in a worktree and deliver it from there" % why, True, tree)
    gate, waived = gate_for(project, gate, old, c)
    if gate:
        tmp = stamp_checkout_path(project, e["branch"])
        e["stamp_checkout"] = tmp
        save(e)
        drop_stamp_checkout(project, tmp)
        try:
            os.makedirs(os.path.dirname(tmp), exist_ok=True)
            code, out = git("worktree", "add", "-f", "--detach", tmp, c, cwd=project)
            if code != 0:
                return inplace_fail(project, reg_path, e, "could not check out the commit to gate it: "
                                    + out[-600:], True, tree)
            setup = setting(project, "worktree_setup", "")
            if setup:
                subprocess.run(setup, shell=True, cwd=tmp, capture_output=True, timeout=GATE_TIMEOUT)
            code, log = run_gate(d, e, gate, tmp, project, quick=bool(waived))
            if code != 0:
                return inplace_fail(project, reg_path, e, "the gate `%s` exited %s. Log: %s\n%s"
                                    % (gate, code, log, ship.log_tail({"log": log}, 25)), True, tree)
            if git("rev-parse", "HEAD", cwd=tmp)[1] != c:
                return inplace_fail(project, reg_path, e, "the gate moved HEAD of its checkout: a defect "
                                    "of the gate, not of the change", True, tree)
        finally:
            drop_stamp_checkout(project, tmp)
    mark(e, "gate", "ok", waived or "")
    if gate and not waived:
        record_gate_proof(d, e, project, gate, tree=tree)

    e.update(step="advancing", c=c, old=old)
    doing(e, "merge")
    code, out = git("update-ref", "refs/heads/" + base, c, old, cwd=project)
    if code != 0:
        return inplace_fail(project, reg_path, e, "%s moved while this was being gated: %s" % (base, out),
                            True, tree)
    # The index level with C, for these files only; a name is a name, never a glob pattern.
    git("--literal-pathspecs", "reset", "-q", "--", *files, cwd=project)
    mark(e, "merge", "ok")
    return _push_in_place(project, d, e, reg_path, remote, base, has_remote, started)


def _push_in_place(project, d, e, reg_path, remote, base, has_remote, started):
    doing(e, "push")
    pushed, failure = push_step(project, e, remote, base, has_remote)
    if failure and not pushed:
        # Put the base back, only if it is still ours: the files are dirty again, nothing lost.
        if git("rev-parse", base, cwd=project)[1] == e.get("c") and e.get("old"):
            git("update-ref", "refs/heads/" + base, e["old"], e["c"], cwd=project)
            git("--literal-pathspecs", "reset", "-q", "--", *e.get("files", []), cwd=project)
        e.update(step="push")
        return inplace_fail(project, reg_path, e, "the push of %s was refused: %s" % (base, failure), True)
    inplace_prune(project, reg_path, started)
    if failure:
        freeze(d, e, "push", failure)
        print("delivered, but " + failure)
        return 1
    e.update(status="done", step="push", detail="", done=time.time())
    save(e)
    head = git("rev-parse", "--short", base, cwd=project)[1]
    print("your in-place changes are committed on %s at %s, and pushed." % (base, head))
    if (e.get("steps", {}).get("gate") or {}).get("detail"):
        print("  gate: " + e["steps"]["gate"]["detail"])
    return 0


def inplace_prune(project, reg_path, started):
    """Drop from the registry every file that is no longer dirty; the registry itself once
    empty. A file edited again during delivery stays, and goes next time.

    A grant comes before its edit, so a clean file granted since the delivery `started` is
    one about to be edited, and stays. That also makes the status safe to read before the
    claim, which a slow git must not hold."""
    dirty = lanes.dirty_paths(project)
    if dirty is None:   # unreadable: keep everything
        return

    def drop(reg):
        reg["files"] = {f: v for f, v in reg.get("files", {}).items()
                        if f in dirty or (v.get("granted") or v.get("since") or 0) >= started}
        reg.update(attempts=0, failed_hash="", last_failure="")

    inplace_update(reg_path, drop)


def hook_stop(payload):
    """Stop: start delivering this session's in-place work, detached, and return at once.

    Never a decision, never the gate in the hook: a turn end costs one stat when the
    session has no registry. Skipped while a run is active with tasks open, because
    the autopilot is continuing the turn and the next real turn end delivers. The cap
    on attempts is the delivery's (`--auto`), checked there and only there."""
    sid = payload.get("session_id") or ""
    cwd = payload.get("cwd") or os.getcwd()
    reg_path = lanes.inplace_registry(cwd, sid)
    if not reg_path or not os.path.exists(reg_path):
        return
    main = lanes.main_checkout(cwd)
    if braked(qdir(main) or ""):
        postpone(qdir(main), sid)
        return
    run = lanes.run_summary(main)
    if run and run.get("status") == "ACTIVE" and any(not t.get("done") for t in run.get("tasks", [])):
        return
    ship.detach([sys.executable, os.path.join(HERE, "integrate.py"), "deliver-inplace", "--session", sid,
                 "--auto"], cwd=main, env=dict(os.environ, CLAUDE_CODE_SESSION_ID=sid))


def cmd_deliver_inplace(cwd, args):
    sid = args[args.index("--session") + 1] if "--session" in args else os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    msg = args[args.index("-m") + 1] if "-m" in args else ""
    if not sid:
        return fail("no session: pass --session <id>")
    return deliver_in_place(cwd, sid, auto="--auto" in args, message=msg)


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
    if e and e.get("status") == "frozen" and e.get("kind") == "inplace" and retry:
        # No runner resumes an in-place entry: the retry of its push happens here, under
        # the lock, so no runner and no release can run beside it.
        end = time.time() + int(setting(project, "exclusive_wait", "1800") or 1800)
        while True:
            ok, holder = acquire(d, entry=f["branch"], inplace=True)
            if ok:
                break
            if time.time() > end:
                return fail("the integration lock stayed busy (pid %s); still frozen" % holder.get("pid"))
            time.sleep(2)
        os.environ["EFFICIENCY_QUEUE_HOLDER"] = str(os.getpid())
        try:
            e["_path"] = path
            e["thaw_retries"] = e.get("thaw_retries", 0) + 1
            remote = setting(project, "queue_remote", "origin")
            has_remote = git("remote", "get-url", remote, cwd=project)[0] == 0
            _, failure = push_step(project, e, remote, e.get("base") or "main", has_remote)
            if failure:
                freeze(d, e, "push", failure)
                print("still failing: " + failure)
                return 1
            os.remove(os.path.join(d, "frozen.json"))
            e.update(status="done", detail="", done=time.time())
            save(e)
        finally:
            release(d)
        print("thawed; the push and its steps ran again and succeeded")
        start_runner(project)
        return 0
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
    project = lanes.main_checkout(cwd)
    e = ship.read(p) or {}
    os.remove(p)
    if e.get("stamp_checkout"):
        # Only with the lock: a live runner owns its checkout (and removes it itself).
        ok, _ = acquire(d, entry="drop")
        if ok:
            try:
                drop_stamp_checkout(project, e["stamp_checkout"])
            finally:
                release(d)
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
        if e.get("status") == "waiting" and not e.get("reported") and e.get("kind") == "inplace":
            lines.append("[efficiency] In-place changes of session %s were not delivered: %s. Fix them "
                         "where they are, in the main checkout, and run `python3 .efficiency/lanes.py "
                         "integrate --wait` from that session." % (e.get("session", "")[:8],
                                                                   e.get("detail", "")[:400]))
            e["reported"] = True
            save(e)
        elif e.get("status") == "waiting" and not e.get("reported"):
            lines.append("[efficiency] Integration of %s stopped: %s. Fix it on that branch, in its "
                         "worktree, and submit it again with `python3 .efficiency/lanes.py integrate "
                         "--wait` from there; `integrate.py drop %s` if the work is abandoned."
                         % (e["branch"], e.get("detail", "")[:400], e["branch"]))
            e["reported"] = True
            save(e)
        elif e.get("status") == "vanished" and not e.get("reported"):
            lines.append("[efficiency] " + e.get("detail", ""))
            e["reported"] = True
            save(e)
    return lines


def cmd_status(cwd, args):
    d = qdir(cwd)
    f = frozen(d) if d else None
    if f:
        print("FROZEN after %s at %s: %s" % (f["branch"], f["step"], f["detail"][:300]))
    es = [e for e in (entries(d) if d else [])
          if "--all" in args or not (e.get("status") == "done" or (e.get("status") == "vanished" and e.get("reported")))]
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


COMMANDS = {   # the options are written as lanes.option_fault reads them
    "submit": (cmd_submit, "--lane=value --no-run --wait --reviewed"),
    "run": (cmd_run, ""),
    "status": (cmd_status, "--all"),
    "approve": (cmd_approve, ""),
    "thaw": (cmd_thaw, "--retry --wait"),
    "drop": (cmd_drop, ""),
    "exclusive": (cmd_exclusive, "--label=value"),
    "gate-proof": (cmd_gate_proof, ""),
    "prune": (cmd_prune, "--after-session=value --project=value"),
    "deliver-inplace": (cmd_deliver_inplace, "--session=value --auto -m=text"),
}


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
    if argv[1:3] == ["--hook", "stop"]:
        try:
            hook_stop(json.load(sys.stdin))
        except Exception:   # never fatal for its own defects (CLAUDE.md rule 2)
            pass
        return 0
    if argv[1:3] in (["--hook", "exit-worktree"], ["--hook", "session-end"]):
        try:
            hook_prune(json.load(sys.stdin), argv[2])
        except Exception:   # never fatal for its own defects (CLAUDE.md rule 2)
            pass
        return 0
    return lanes.dispatch(argv, __doc__, COMMANDS)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
