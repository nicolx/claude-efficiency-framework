#!/usr/bin/env python3
"""autopilot-stop.py — refuse to end the turn while an approved run has work left.

Wired as a `Stop` hook. It is the only thing in this plugin that removes the
structural interruption: Claude finishes a task and the turn ends, and the
developer has to type "continue" for work they already approved.

  bash/python3 autopilot-stop.py --selftest    verify the plumbing, change nothing

── When it does anything at all ─────────────────────────────────────────────

Only while a run exists. No `.efficiency/run.md` in the project means
this exits 0 in silence and Claude Code behaves exactly as it would without the
plugin. There is no switch to forget: the run file *is* the switch, which is the
activation pattern Claude Code documents for conditional hooks.

── The five guards, nested ──────────────────────────────────────────────────

  declared ceilings a run file that never names its ceilings does not run: a
                   ceiling that was never set is not a ceiling. An explicit 0 is
                   a decision and is honoured, but it is announced every turn
  spend_max        stops a task that keeps looking productive and never closes.
                   Its window opens when a task is CLOSED, not when the model
                   rewrites `current_task`: see "the model does not hold its own
                   leash" below. Each task's ceiling is the per-task one times
                   its tier's multiplier; in a fast run the window is a whole
                   wave, and its ceiling is the sum of its tasks'. This is the
                   verdict half only — the same ceiling is also held inside the
                   turn by autopilot-pretool.py, which refuses tool calls
                   rather than waiting for the boundary
  gate_retries_max stops repair attempts on the same red gate
  continuations_max stops the run as a whole
  the platform      overrides any Stop hook after 8 consecutive blocks WITHOUT
                    progress (measured — see docs/verified-platform-behaviour.md).
                    Any tool call resets that counter, so it never truncates a
                    run that is working; it is a free anti-stall guard.

The first four write a reason a human can read. The platform's does not — which
is why ours must fire first.

With `budget.supervisor` captured, the count-based guards — spend, continuations,
blocks without a task closing, and spend without progress — hold a checkpoint
instead of stopping: see "checkpoints" below and hooks/lib/supervisor.py.

── Rules it obeys ───────────────────────────────────────────────────────────

NEVER FATAL FOR ITS OWN DEFECTS. A broken hook must not stand between a
developer and their work: on any internal failure it reports and exits 0. The
one thing that authorises it to block is a live run with work left.

FAIL CLOSED ON A BLIND GUARD. If spend cannot be measured, the run is stopped
rather than continued — an unmeasured ceiling is not a ceiling. Stopping the run
is not the same as wedging the session: the turn still ends.

THE MODEL DOES NOT HOLD ITS OWN LEASH. Counters are read, incremented and
written by this script. A model that could edit them could grant itself an
unbounded run.
"""

import contextlib
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SPEND = os.path.join(HERE, "lib", "spend.py")
COSTS = os.path.join(HERE, "lib", "model-costs.json")

# The run state lives OUTSIDE .claude/ deliberately. Claude Code refuses writes
# into .claude/ under acceptEdits — measured: an identical write one directory up
# succeeds — and project permission rules do not override it. With the run file
# in there the autopilot could never arm itself, which is the whole mechanism.
RUN_FILE = os.path.join(".efficiency", "run.md")

# The hook's own state. Deliberately NOT the run file: a model told to update
# `current_task` rewrote that frontmatter and dropped every key it did not
# recognise, resetting the stall counter to zero and erasing two others. It was
# not evading anything — it simply did not know they mattered. Measured on this
# framework's own second run.
#
# So the counters and the ceilings live here, no skill mentions this file, and
# the charter forbids touching it. That is not a security boundary — anything
# with a shell can delete it — but it turns "erased while editing" into a
# deliberate, named act that shows up in the transcript.
STATE_FILE = os.path.join(".efficiency", "autopilot.json")

GATE_TIMEOUT = 900          # seconds; a test suite is allowed to be slow
GATE_OUTPUT_CHARS = 4000    # what goes back to the model on a red gate

# How many times the same task may be handed back before the wording escalates,
# and before the run stops. Both exist because of a measured failure: on this
# framework's first real run the autopilot blocked 12 times on one task, the work
# got done, the checkbox never got ticked, and the last continuations were spent
# narrating the counter instead of working. Nothing detected it.
STALL_WARN = 3
STALL_STOP = 5

TASK_RE = re.compile(r"^\s*-\s*\[(?P<mark>[ xX>])\]\s*(?P<text>.+?)\s*$")

# A task line may carry two scheduling annotations: `after=T1,T2`, the tasks
# that must close first, and `files=a.py,b.py`, what it will touch. They say
# *when* a task may run, not *what* it is, and they are kept out of every
# identity this hook computes — see `statement` below.
SCHED_RE = re.compile(r"\s+(?:after|files)=\S+")
# So are `model=` and `review=`: who does a task, not what it is. A failed
# attempt goes one model up, and a session that wrote that into the task line
# would otherwise have re-planned the run and zeroed every counter of it.
ROUTE_RE = re.compile(r"\s+(?:model|review)=\S+")
AFTER_RE = re.compile(r"(?:^|\s)after=(\S+)")
FILES_RE = re.compile(r"(?:^|\s)files=(\S+)")
MODEL_RE = re.compile(r"(?:^|\s)model=(\S+)")

# Where `parallel.max_agents` lives. Read once per run, on first sight.
POLICY_FILE = os.path.join(".efficiency", "policy.md")
# The value `templates/efficiency.md` ships. A policy written before 0.21 has
# no `parallel:` block at all, and the run skill reads that as this default too:
# the hook must size the same wave the skill dispatches, or the ceiling is wrong.
DEFAULT_MAX_AGENTS = 10

# A task's criticality tier, written after its id: `T2 [critical] ...`. It is
# kept out of every identity, like the scheduling annotations: relabelling a
# task must not be a re-plan, or `[critical]` would buy a fresh window at four
# times the ceiling. Any bracketed word in that position is a tag; one that
# names no known tier scales by 1.
TIER_TAG_RE = re.compile(r"^(\S+)\s+\[([^\]\s]+)\]")

# `budget.tier_multiplier` as `templates/efficiency.md` ships it. A policy
# written before 0.21 has no such key, and gets these, for the same reason as
# DEFAULT_MAX_AGENTS: the run skill plans with them, and the hook must agree.
DEFAULT_TIER_MULTIPLIER = {"mechanical": 0.5, "standard": 1.0,
                           "hard": 2.0, "sensitive": 2.0, "critical": 4.0}

# No multiplier is believed above this. The multiplier turns a per-task figure
# into a ceiling, and nothing else bounds it: a typo of `40` for `4.0`, or
# `1000` meant as a joke, would make the ceiling effectively infinite and the
# guard decorative, with nothing said. Ten times the base still lets the most
# expensive tier do real work; anything above it is more plausibly a mistake
# than a decision, and a decision that large belongs in `task_usd` itself.
MAX_TIER_MULTIPLIER = 10.0

# How large a run is, and what that does to its ceilings: the shipped values of
# `budget.run_multiplier` and `budget.run_size` (from how many tasks). The per-task figure and the continuations are both
# multiplied, once, when the run is captured (`run_size`, `scaled`).
DEFAULT_RUN_MULTIPLIER = {"normal": 1.0, "long": 2.0, "very_long": 4.0}
DEFAULT_RUN_SIZE = {"long": 6, "very_long": 16}

# The supervisor (hooks/lib/supervisor.py). A policy without `budget.supervisor`
# gets this model; `off` restores the hard stops. A project with no policy at
# all has not adopted the framework's defaults and keeps the hard stops too.
DEFAULT_SUPERVISOR = "sonnet"
SUPERVISOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$")

# The idle checkpoint: what may be spent since the last sign of progress — a task
# closing, or the working tree reaching a state it was never in before — before
# the supervisor is asked. A share of the task's own ceiling, which already
# carries its complexity and the size of the run; the share is the planned
# model's, because the stronger one is given the work that takes longer to show.
# A model that is not named, or not known here, has the widest.
DEFAULT_IDLE_SHARE = {"haiku": 50, "sonnet": 50, "opus": 75}
IDLE_PCT = 50        # where the share cannot be read, and for a run captured without one
IDLE_PCT_MAX = 90    # past this the ceiling always comes first: off, without saying so
OLD_IDLE_MAX = 10_000_000    # the fixed $10 shipped from 0.59.0 to 0.59.2; no run is held to it

# Checkpoints in a row with no progress between them, after which the run stops
# without asking. The supervisor judges the work; with no work to judge there
# is nothing for it to see, and a run that only talks is not a run that is
# nearly done. One barren checkpoint is allowed, because reading and diagnosis
# change nothing on disk and are still work.
BARREN_STOP = 2


# ── talking to Claude Code ───────────────────────────────────────────────────

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")


def allow_silently():
    sys.exit(0)


# A delivery and nothing else on the line: a loop, a chain or a comment that names one of these files
# is not one, and may never end.
DELIVERY = re.compile(r"""python3?[ \t]+(?:\S*/)?\.efficiency/
                          (?:lanes\.py[ \t]+integrate|integrate\.py[ \t]+(?:submit|run|exclusive|thaw)|ship\.py)
                          (?:[ \t]+(?:2>&1|(?:'[^']*'|"[^"$`]*"|\\[^\n]|[^\s;&|<>()$`'"\#\\])+))*""", re.X)
# Turns in a row that may end this way before the guards run all the same. Counted here, so a model
# that keeps starting something to wait for cannot keep a run away from its ceilings (rule 3).
WAITS_MAX = 10


def at_work(payload):
    """What of this session's background work will wake it when it ends, or "". A subagent, and a
    delivery through the framework's own tools; not any other shell, which may be a server that never
    ends. An unknown shape is no work: the guards then run as they always did."""
    tasks = payload.get("background_tasks")
    for t in tasks if isinstance(tasks, list) else []:
        if not isinstance(t, dict) or t.get("status") != "running":
            continue
        if t.get("type") == "subagent":
            return "subagent `%s`" % (t.get("description") or t.get("agent_type") or t.get("id"))
        if t.get("type") == "shell" and DELIVERY.fullmatch(str(t.get("command") or "").strip()):
            return "`%s`" % str(t["command"])[:120]
    return ""


def allow_with_note(note):
    emit({"systemMessage": note})
    sys.exit(0)


def block(reason):
    # The measured contract for Stop: a top-level decision, on stdout, exit 0.
    emit({"decision": "block", "reason": reason, "systemMessage": reason})
    sys.exit(0)


# ── the away digest ──────────────────────────────────────────────────────────
# Decisions taken without the developer live in the run log (charter: "the log is the
# deal"). When a run has ended and some are not yet reviewed, say so in one line the
# model never sees: a `systemMessage` with no `decision` ends the turn as usual and
# wakes nothing (§ 34). `/efficiency:run-report` closes the loop by appending a
# `reviewed` line to the log, so nothing here needs the model to touch the hook's state.

# Log lines that record how a run was set up, not a choice made for the developer.
MECHANICAL_LOG = ("armed", "mode", "resumed", "run approved")


def unreviewed_decisions(run):
    """Log lines after the last `reviewed` one, without the mechanical ones."""
    count = 0
    in_log = False
    for line in run.body.split("\n"):
        if re.match(r"^#{1,6}\s+log\s*$", line.strip(), re.I):
            in_log = True
            continue
        if line.startswith("#"):
            in_log = False
        if not in_log or not line.lstrip().startswith(("- ", "* ")):
            continue
        text = line.lstrip()[2:].strip().lower()
        if text.startswith("reviewed"):
            count = 0
        elif not text.startswith(MECHANICAL_LOG):
            count += 1
    return count


def digest_note(run, priv):
    """The one-line reminder, once per new decision, or None. Never raises."""
    try:
        n = unreviewed_decisions(run)
        shown = priv.get_int("digest_shown")
        if n == shown:
            return None
        priv.set("digest_shown", n)
        priv.save()
        if n < shown or n == 0:
            return None
        return ("\U0001F9ED %d decision%s taken without you, not yet reviewed \u00b7 "
                "/efficiency:run-report to review %s" % (n, "" if n == 1 else "s",
                                                         "it" if n == 1 else "them"))
    except Exception:
        return None


def finish_quietly(run, priv):
    note = digest_note(run, priv)
    if note:
        allow_with_note(note)
    allow_silently()


# ── the run file ─────────────────────────────────────────────────────────────

def unquote(value):
    """Drop one layer of matching surrounding quotes.

    The frontmatter is read by hand rather than by a YAML parser — there is no
    dependency to install — and for a long time that reader kept the quotes.
    `gate: "pytest -q"` therefore reached the shell as a command whose *name*
    was the whole quoted string, and `/bin/sh` answered "command not found".

    That failure is worse than it sounds. A missing command exits 127, which is
    indistinguishable from a test suite that failed, so the run did not report an
    unrunnable gate: it reported a red one, and spent its repair attempts fixing
    code that was never broken. Measured, and the quoted form is exactly what
    `templates/efficiency.md` ships.
    """
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


class Run:
    """A run file: `key: value` frontmatter, then a task checklist, then a log.

    Only the frontmatter is machine-owned. The body is for the human who comes
    back in the morning, and is never rewritten by this script.
    """

    def __init__(self, path):
        self.path = path
        self.keys = []          # preserves order on write
        self.values = {}
        self.body = ""
        with open(path, errors="replace") as fh:
            text = fh.read()
            # When a box was last ticked, at the latest. Read here because this hook saves the file
            # itself, before it asks.
            self.written_at = os.fstat(fh.fileno()).st_mtime
        lines = text.split("\n")
        if lines and lines[0].strip() == "---":
            for i in range(1, len(lines)):
                if lines[i].strip() == "---":
                    self.body = "\n".join(lines[i + 1:])
                    break
                if ":" in lines[i]:
                    k, v = lines[i].split(":", 1)
                    k = k.strip()
                    self.keys.append(k)
                    self.values[k] = unquote(v.strip())
            else:
                raise ValueError("frontmatter is never closed")
        else:
            raise ValueError("no frontmatter")

    def get(self, key, default=""):
        return self.values.get(key, default)

    def has(self, key):
        """Was the key written at all? Not the same question as its value.

        A ceiling of 0 is a choice someone made and approved. A ceiling that was
        never written is an incomplete run file, and the two had been
        indistinguishable — which is how a run executed with every guard
        disabled and nothing said so.
        """
        return key in self.values

    def get_int(self, key, default=0):
        try:
            return int(self.get(key, "").strip() or default)
        except ValueError:
            return default

    def set(self, key, value):
        if key not in self.values:
            self.keys.append(key)
        self.values[key] = str(value)

    def save(self):
        """Write via a temp file in the same directory, then replace.

        os.replace is atomic on the same filesystem, so a crash mid-write leaves
        the previous run file intact rather than a truncated one that the next
        invocation would read as "no run".
        """
        out = ["---"]
        for k in self.keys:
            out.append("%s: %s" % (k, self.values[k]))
        out.append("---")
        text = "\n".join(out) + "\n" + self.body
        d = os.path.dirname(self.path) or "."
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".efficiency-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def tasks(self):
        """(mark, text) for every checklist line in the body."""
        found = []
        for line in self.body.split("\n"):
            m = TASK_RE.match(line)
            if m:
                found.append((m.group("mark").lower(), m.group("text")))
        return found

    def open_tasks(self):
        return [t for mark, t in self.tasks() if mark != "x"]

    def stop(self, reason):
        self.set("status", "BLOCKED")
        self.set("blocked_reason", reason)
        self.save()


class Private:
    """State the hook owns: counters, ceilings, and the blocked verdict.

    Two things are captured here on first sight of a run and read from here
    afterwards, never from the run file:

      * the ceilings, so a model cannot raise its own budget mid-run;
      * the blocked verdict, so setting `status: ACTIVE` in the run file does
        not resume a run that a guard stopped.

    A run is identified by the fingerprint of its task statements with the
    checkbox marks stripped, so ticking a box does not look like a new run but
    re-planning does — which is the one legitimate way to start over.
    """

    KEYS = ("fingerprint", "continuations_used", "continuations_max",
            "gate_retries", "gate_retries_max", "spend_max", "task_key",
            "task_started_at", "same_task_blocks", "open_tasks_sig",
            "blocked", "blocked_reason",
            # fast mode only — see "the spend window, per wave" in main()
            "mode", "task_spend_max", "deps", "files", "max_agents", "wave",
            "wave_history",
            # the per-task ceiling's tier scaling, captured with the plan
            "order", "tiers", "multipliers",
            # how large the run was found to be, and the idle checkpoint's figure
            "run_size", "run_factor", "idle_share", "idle_max",
            # the supervisor — see "checkpoints" below
            "supervisor", "base_head", "seen_states", "progress_open_sig",
            "progress_at", "progress_since_checkpoint", "barren_checkpoints",
            "checkpoints", "supervisor_window_micro", "supervisor_spend_micro",
            "continuations_tranche",
            # the session the run belongs to — see "whose run it is"
            "owner",
            # the away digest: how many unreviewed decisions were already announced
            "digest_shown")

    def __init__(self, path):
        self.path = path
        self.data = {}
        try:
            with open(path, errors="replace") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data = loaded
        except (OSError, ValueError):
            self.data = {}   # absent or corrupt reads as "no run seen yet"

    def get(self, key, default=None):
        return self.data.get(key, default)

    def get_int(self, key, default=0):
        try:
            return int(self.data.get(key, default))
        except (TypeError, ValueError):
            return default

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        d = os.path.dirname(self.path) or "."
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".autopilot-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(self.data, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def block_run(self, run, reason):
        """Stop the run in both places, so neither can contradict the other."""
        self.set("blocked", True)
        self.set("blocked_reason", reason)
        self.save()
        run.stop(reason)
        try:   # the developer finds out a run stopped without having to look (G-OBSERVER)
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import lanes
            lanes.notify(os.path.dirname(os.path.dirname(self.path)) or ".",
                         "efficiency · a run stopped and needs you", " ".join(reason.split())[:160])
        except Exception:
            pass   # never fatal (rule 2)


# The older rules `statement` can still compute, newest first (see there).
OLDER_RULES = ("routed", "tagged")


def statement(text, rule=""):
    """A task line without its scheduling and routing annotations or its tier tag.

    Both identities below hash this rather than the raw line. If they hashed
    `after=` as well, rewriting it would be a re-plan — every counter back to
    zero — and in an economy run it would also change the open-task signature
    and reopen the spend window, so a line of bookkeeping could buy a fresh
    ceiling. Rule 3 forbids both. The dependencies the hook sizes a ceiling
    from are captured once, on first sight, in the private state.

    The tier tag is dropped for the same reason: it scales the ceiling, so it
    is captured once and a relabel must not reach a fresh capture. `model=` and
    `review=` are dropped because escalation invites editing them (ROUTE_RE).

    A state file written under an older rule holds the fingerprint that rule
    gave: "routed" kept `model=` and `review=` (up to 0.57.3), "tagged" kept the
    tier tag as well (before 0.21). `carry_over` migrates a state file that
    matches either rather than reading the upgrade as a re-plan.

    A line with none of them is returned unchanged, so a run file written
    without them fingerprints exactly as it always did.
    """
    text = SCHED_RE.sub("", text)
    if rule == "tagged":
        return text
    text = TIER_TAG_RE.sub(r"\1", text, count=1)
    return text if rule == "routed" else ROUTE_RE.sub("", text)


def task_id(text):
    """The id a task line starts with: `T3` in `T3 [mechanical] ...`."""
    words = text.split(None, 1)
    return words[0].rstrip(":.)") if words else ""


def fingerprint(run, rule=""):
    """Identify a run by its task statements, ignoring the checkbox marks."""
    statements = "\n".join(statement(text, rule) for _mark, text in run.tasks())
    return hashlib.sha256(statements.encode("utf-8", "replace")).hexdigest()


def known_run(priv, run):
    """Has the hook already captured this run, under any fingerprint rule?"""
    return priv.get("fingerprint") in [fingerprint(run, r) for r in ("",) + OLDER_RULES]


def carry_over(priv, run):
    """Move a state file written under an older rule to today's, in memory.

    Same run, older rule: its counters, its window and its owner are carried
    across rather than the upgrade read as a re-plan. Before the owner is
    looked at, or a run in flight would belong to nobody at the first turn
    after an upgrade and any session in the folder could take it. Nothing is
    captured again: a run keeps exactly the ceilings it was approved under.
    Returns whether anything moved; the caller saves, if the run is its own.
    """
    now, moved = fingerprint(run), False
    for rule in OLDER_RULES:
        older = fingerprint(run, rule)
        if older == now:
            continue
        if priv.get("fingerprint") == older:
            priv.set("fingerprint", now)
            moved = True
        owner = priv.get("owner")
        if isinstance(owner, dict) and owner.get("fingerprint") == older:
            priv.set("owner", dict(owner, fingerprint=now))
            moved = True
        before = open_signature(run.open_tasks(), rule)
        for key in ("task_key", "open_tasks_sig", "progress_open_sig"):
            if priv.get(key) == before:
                priv.set(key, open_signature(run.open_tasks()))
                moved = True
    return moved


# ── whose run it is ──────────────────────────────────────────────────────────
#
# A run file lives in a directory, and every session opened in that directory
# fires this hook. Until 0.34 any of them was driven by it: a second session
# opened for a read-only question was told, turn after turn, to repair the gate
# and carry on someone else's tasks, and every refusal spent the real run's
# continuations and measured spend from the wrong transcript. So a run has an
# owner, a `session_id` (§ 32: stable across --resume, new on --fork-session,
# the parent's on a subagent's calls), kept in the private state as
# {"session": id, "fingerprint": fp or None}.
#
#   * `autopilot-stop.py --claim` (PostToolUse) claims it for the session that
#     Writes, Edits or shell-writes the run file — arming, re-planning, or
#     resuming it from another session — with fingerprint None: "being written,
#     not yet seen".
#   * The first Stop of the owner stamps the fingerprint it sees.
#   * A run with no owner, or whose task list changed under a stamped owner with
#     no claim (a shell write the recogniser does not see), goes to the first
#     session that ends a turn on it: the behaviour before 0.34, for that run only.
#
# Changing the owner never raises a ceiling, so it is not the model holding its
# own leash (rule 3): it only says which session the leash is on.

def run_owner(priv, fp):
    """The session that owns the run with fingerprint `fp`, or None when nobody does."""
    owner = priv.get("owner")
    if not isinstance(owner, dict) or not owner.get("session"):
        return None
    if owner.get("fingerprint") and owner.get("fingerprint") != fp:
        return None   # a different run than the one claimed: stale
    return owner["session"]


def record_task_durations(priv, open_now):
    """Keep how long each task took, for the observer's ETA (`lanes.py watch`).

    Written only here, by the hook, and read by nothing that decides whether a
    run continues: it is bookkeeping, so a model editing it extends nothing.
    A window that closed several tasks at once shares its time between them."""
    from datetime import datetime, timezone
    before = priv.get("open_count")
    started = priv.get("task_started_at")
    if not isinstance(before, int) or before <= open_now or not started:
        return
    try:
        began = datetime.fromisoformat(started.replace("Z", "+00:00"))
        if began.tzinfo is None:
            began = began.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - began).total_seconds()
    except (ValueError, AttributeError):
        return   # bookkeeping: never worth a failed turn (rule 2)
    closed = before - open_now
    if elapsed > 0:
        done = priv.get("task_durations")
        done = list(done) if isinstance(done, list) else []
        priv.set("task_durations", (done + [round(elapsed / closed)] * closed)[-50:])


def claimable(payload):
    """May this session become the owner of a run nobody owns yet?

    Not one whose transcript is named but absent. A nested `claude -p` — a
    probe, an eval suite — started in the lane's own folder shares its
    CLAUDE_PROJECT_DIR, and with --no-session-persistence its Stop payload
    names a transcript that is never written (§ 38). Taking the run first, it
    was measured for spend, found unmeasurable, and the fail-closed guard
    stopped a lane whose own work was fine (G-SPEND-UNMEASURED). Standing aside
    costs nothing: the lane's own first Stop claims the run. A payload with no
    transcript_path at all is not this case and is judged as before.
    """
    transcript = payload.get("transcript_path")
    return not transcript or os.path.exists(transcript)


def bystander(priv, fp, session):
    """Is `session` a different session than the one that owns this run?"""
    owner = run_owner(priv, fp)
    return bool(session and owner and owner != session)


def open_signature(open_tasks, rule=""):
    """Identify the *state* of a run: which of its tasks are still open.

    This is the only progress signal the model cannot move without actually
    making progress — ticking a box is a claim it has to live with, where
    `current_task` is a line the block reason tells it to rewrite every time.
    Both the spend window and the stall guard key off this, for that reason.
    """
    joined = "\n".join(statement(t, rule) for t in open_tasks)
    return hashlib.sha256(joined.encode("utf-8", "replace")).hexdigest()


def run_mode(run):
    """`fast` only when the run file says so; anything else is today's economy."""
    return "fast" if run.get("mode").strip().lower() == "fast" else "economy"


def task_deps(run):
    """{id: [ids it waits for]}, as the run file declares them right now."""
    deps = {}
    for _mark, text in run.tasks():
        found = AFTER_RE.search(text)
        deps[task_id(text)] = [d for d in found.group(1).split(",") if d] if found else []
    return deps


def task_files(run):
    """{id: [paths or globs]}, or None for a task that declared none."""
    files = {}
    for _mark, text in run.tasks():
        found = FILES_RE.search(text)
        paths = [f for f in found.group(1).split(",") if f] if found else []
        files[task_id(text)] = paths or None
    return files


def policy_front(project):
    """The policy's frontmatter lines, or None when there is none to read."""
    try:
        text = open(os.path.join(project, POLICY_FILE), errors="replace").read()
    except OSError:
        return None
    return front_lines(text)


def front_lines(text):
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    return lines[1:end]


def policy_max_agents(project):
    """`parallel.max_agents` from the project's policy.

    A policy without a `parallel:` block, or a block without the key, predates
    it and gets the shipped default. A policy that is missing, unreadable, or
    holds a value that is not a whole number gets 1 — the safe reading, not a
    guess: every wave becomes one task wide and the ceiling is economy's.
    """
    front = policy_front(project)
    if front is None:
        return 1
    try:
        start = next(i for i, l in enumerate(front) if re.match(r"parallel:\s*(#.*)?$", l))
    except StopIteration:
        return DEFAULT_MAX_AGENTS
    for line in front[start + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            break              # the block ended without naming the key
        key, _, value = line.strip().partition(":")
        if key.strip() == "max_agents":
            value = value.split("#", 1)[0].strip()
            return max(1, int(value)) if value.isdigit() else 1
    return DEFAULT_MAX_AGENTS


def sane_multiplier(value):
    """A multiplier as a number in (0, MAX_TIER_MULTIPLIER], or 1.

    Anything that is not a positive finite number — text, zero, a negative, a
    NaN, a boolean — scales by 1, which is the ceiling the plan would have had
    without tiers at all. Used on the policy and again on the captured state,
    which a person can edit.
    """
    if isinstance(value, bool):
        return 1.0
    try:
        m = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(m) or m <= 0:
        return 1.0
    return min(m, MAX_TIER_MULTIPLIER)


def _multiplier_entries(front, start, indent):
    """`key: value` pairs of a `tier_multiplier:` written as an indented block."""
    entries = []
    for line in front[start + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        entries.append(line.split("#", 1)[0].strip())
    return entries


def policy_tier_multipliers(project):
    """`budget.tier_multiplier` from the project's policy, one number per tier.

    A policy without the key — no `budget:` block, or a block that does not
    name it — predates it and gets DEFAULT_TIER_MULTIPLIER. A policy that is
    missing, has no readable frontmatter, or writes the key in a shape that
    cannot be read gets 1 for every tier: today's flat ceiling, not a guess.
    A tier the map does not name, or names with something that is not a
    positive number, gets 1 on its own. Every value is capped.
    """
    found = _budget_value(policy_front(project), "tier_multiplier")
    if found is None:
        return dict(DEFAULT_TIER_MULTIPLIER)
    return _multipliers(found, DEFAULT_TIER_MULTIPLIER)


def _multipliers(found, names):
    """One multiplier per name from a map `_budget_value` read; 1 where it says nothing usable."""
    found = found if isinstance(found, dict) else {}
    return dict((n, sane_multiplier(found[n]) if n in found else 1.0) for n in names)


def _budget_value(front, key):
    """`budget.<key>`: a dict for a map, a string for a scalar, None when the policy predates it.

    "" when there is no policy at all, or it writes the key in a shape that cannot be read: not
    None, because an unreadable value must never be answered with a default that enlarges anything.
    """
    if front is None:
        return ""
    try:
        start = next(i for i, l in enumerate(front) if re.match(r"budget:\s*(#.*)?$", l))
    except StopIteration:
        return None
    for i in range(start + 1, len(front)):
        line = front[i]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            break              # the block ended without naming the key
        name, _, value = line.strip().partition(":")
        if name.strip() != key:
            continue
        value = value.split("#", 1)[0].strip()
        if not value:
            entries = _multiplier_entries(front, i, len(line) - len(line.lstrip()))
        elif value.startswith("{") and value.endswith("}"):
            entries = [e.strip() for e in value[1:-1].split(",") if e.strip()]
        else:
            return unquote(value)
        found = {}
        for entry in entries:
            if ":" not in entry:
                return ""
            name, _, number = entry.partition(":")
            found[unquote(name.strip()).lower()] = unquote(number.strip())
        return found or ""
    return None


def policy_run_multipliers(project):
    """`budget.run_multiplier`: how much a run of each size scales its ceilings and continuations.
    Read as `tier_multiplier` is: absent is the shipped default, unreadable is 1 for every size."""
    found = _budget_value(policy_front(project), "run_multiplier")
    if found is None:
        return dict(DEFAULT_RUN_MULTIPLIER)
    return _multipliers(found, DEFAULT_RUN_MULTIPLIER)


def policy_run_sizes(project):
    """`budget.run_size`: from how many tasks a run is long, and very long. A count that is not a
    whole number above 0, or a map that cannot be read, never makes a run larger: None."""
    found = _budget_value(policy_front(project), "run_size")
    if found is None:
        return dict(DEFAULT_RUN_SIZE)
    if not isinstance(found, dict):
        return dict((n, None) for n in DEFAULT_RUN_SIZE)
    sizes = {}
    for name, default in DEFAULT_RUN_SIZE.items():
        value = found.get(name, str(default))
        sizes[name] = int(value) if re.match(r"[1-9][0-9]*$", value) else None
    return sizes


def policy_idle_shares(project):
    """`budget.idle_share`: per model, the percentage of a task's ceiling that may go by idle.

    What the policy does not name has the shipped share. What it names and cannot be read has
    IDLE_PCT: a typo never widens the check, and nothing switches it off."""
    found = _budget_value(policy_front(project), "idle_share")
    if found is None:
        return dict(DEFAULT_IDLE_SHARE)
    if not isinstance(found, dict):
        return dict((n, IDLE_PCT) for n in DEFAULT_IDLE_SHARE)
    shares = {}
    for name, default in DEFAULT_IDLE_SHARE.items():
        value = re.match(r"([1-9][0-9]*)\s*%?$", found.get(name, str(default)))
        shares[name] = min(int(value.group(1)[:9]), IDLE_PCT_MAX) if value else IDLE_PCT
    return shares


def task_idle_shares(run, project):
    """{id: percentage}, from the model each task is planned for. Captured resolved, so neither an
    edit of `model=` nor one of the policy moves a run that has started."""
    shares, by_task = policy_idle_shares(project), {}
    for _mark, text in run.tasks():
        found = MODEL_RE.search(text)
        model = found.group(1).lower() if found else ""
        by_task[task_id(text)] = shares[next((n for n in shares if n in model), "opus")]
    return by_task


def policy_idle_max(project):
    """`budget.idle_usd` in micro-dollars: a cap a project chose for itself, 0 for none.

    Read from the policy as upgraded: the 10.00 that was shipped is no choice of the project's,
    and stays in the file until a session delivers the rewrite."""
    try:
        with open(os.path.join(project, POLICY_FILE), errors="replace") as fh:
            text = fh.read()
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import policy_upgrade
        micro = float(_budget_value(front_lines(policy_upgrade.upgraded(text)[0]), "idle_usd")) * 1000000
    except (OSError, TypeError, ValueError):
        return 0
    return max(1, int(round(micro))) if math.isfinite(micro) and micro > 0 else 0


def run_size(run, plan, project):
    """(size, factor, why): how large the run is, from the whole list the developer approved.

    A `size:` in the run file is their own choice and wins. Otherwise every task counts, ticked or
    not: the fingerprint ignores the marks too, and a run whose first turn closed a task would
    otherwise be one size to the PreToolUse hook and another at the first Stop. "Mostly" hard or
    critical is more than half and at least two, or a single critical task would be a very long run.
    One critical task does not make a run longer: its own ceiling is already four times a standard one.
    """
    factors = policy_run_multipliers(project)
    named = re.sub(r"[\s-]+", "_", run.get("size").strip().lower())
    if named in factors:
        return named, factors[named], "declared"
    limits = policy_run_sizes(project)
    total = len(run.tasks())
    tiers = [str(t).lower() for t in plan["tiers"].values()]
    heavy = tiers.count("critical") + tiers.count("hard")
    if (limits["very_long"] and total >= limits["very_long"]) or (heavy >= 2 and heavy * 2 > total):
        size = "very_long"
    elif limits["long"] and total >= limits["long"]:
        size = "long"
    else:
        size = "normal"
    return size, factors[size], "%d tasks, %d hard or critical" % (total, heavy)


def scaled(base, factor):
    """`base` times `factor`, whole. 0 stays 0, a decision to have no ceiling; a positive base never
    rounds down to it."""
    return 0 if base <= 0 else max(1, int(round(base * factor)))


def policy_supervisor(project):
    """`budget.supervisor`: the model that holds the checkpoints, or "" for off.

    No policy file reads as off — the hard stops this hook has always had. A
    policy that does not name the key predates it and gets DEFAULT_SUPERVISOR.
    A value that does not look like a model name is read as off, not as the
    default: a typo must not be what decides to keep spending.
    """
    front = policy_front(project)
    if front is None:
        return ""
    try:
        start = next(i for i, l in enumerate(front) if re.match(r"budget:\s*(#.*)?$", l))
    except StopIteration:
        return DEFAULT_SUPERVISOR
    for line in front[start + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[:1].isspace():
            break
        key, _, value = line.strip().partition(":")
        if key.strip() != "supervisor":
            continue
        value = unquote(value.split("#", 1)[0].strip())
        if value.lower() in ("", "off", "false", "no", "none"):
            return ""
        return value if SUPERVISOR_RE.match(value) else ""
    return DEFAULT_SUPERVISOR


def task_tiers(run):
    """{id: tier} for every task, "" for a task line with no tier tag."""
    tiers = {}
    for _mark, text in run.tasks():
        found = TIER_TAG_RE.match(text)
        tiers[task_id(text)] = found.group(2).lower() if found else ""
    return tiers


def task_plan(run, project):
    """Everything a window's ceiling is computed from, to be captured once."""
    return {"deps": task_deps(run), "files": task_files(run),
            "max_agents": policy_max_agents(project),
            "order": [task_id(text) for _mark, text in run.tasks()],
            "tiers": task_tiers(run),
            "idle_share": task_idle_shares(run, project),
            "multipliers": policy_tier_multipliers(project)}


def tier_scale(plan, tid):
    """The captured multiplier of one task's captured tier.

    Read from what was captured, never from the run file or the policy, so
    relabelling a task `[critical]` or raising a multiplier mid-run moves
    nothing. A state without tiers — written before they existed, or edited
    into another shape — scales every task by 1, which is today's ceiling.
    """
    tiers = plan.get("tiers") if isinstance(plan.get("tiers"), dict) else {}
    mults = plan.get("multipliers") if isinstance(plan.get("multipliers"), dict) else {}
    tier = tiers.get(tid)
    if not isinstance(tier, str) or tier not in mults:
        return 1.0
    return sane_multiplier(mults.get(tier))


def first_open(run, plan):
    """An economy window's task: the first open one, in the captured order."""
    order = plan.get("order")
    if not isinstance(order, list):
        order = [task_id(text) for _mark, text in run.tasks()]
    closed = closed_ids(run)
    for tid in order:
        if str(tid) not in closed:
            return [str(tid)]
    return []


def closed_ids(run):
    return {task_id(text) for mark, text in run.tasks() if mark == "x"}


WILDCARDS = "*?[{"


def _stem(pattern):
    """The literal part of a path or glob, before its first wildcard.

    `{` counts although fnmatch does not know it: `src/{a,b}.py` is a brace
    pattern to every shell and glob library a task is likely to be written for.
    """
    cut = min([i for i in (pattern.find(c) for c in WILDCARDS) if i >= 0] or [len(pattern)])
    return pattern[:cut]


def _norm(path):
    """One spelling per path: `./src//A.py` and `src/a.py` are the same file.

    Lower-cased because the default macOS filesystem is case-insensitive, and
    a false "same" only splits a wave.
    """
    path = os.path.normpath(str(path).strip().replace("\\", "/"))
    while path.startswith("./"):
        path = path[2:]
    return path.lower()


def _pair_overlaps(x, y):
    import fnmatch
    x, y = _norm(x), _norm(y)
    if x.startswith("/") != y.startswith("/"):
        # One absolute, one relative, and no project root to resolve against.
        # The same file only if the absolute one ends with the relative one;
        # with a wildcard or a `..` in sight, nobody can tell, so: overlap.
        absolute, relative = (x, y) if x.startswith("/") else (y, x)
        if relative.startswith("..") or any(c in x + y for c in WILDCARDS):
            return True
        return absolute.endswith("/" + relative)
    if x == y or fnmatch.fnmatch(x, y) or fnmatch.fnmatch(y, x):
        return True
    sx, sy = _stem(x), _stem(y)
    if (sx != x and y.startswith(sx)) or (sy != y and x.startswith(sy)):
        return True
    return x.startswith(y.rstrip("/") + "/") or y.startswith(x.rstrip("/") + "/")


def files_overlap(a, b):
    """Could two `files=` lists touch the same path? Says yes when unsure.

    Globs are compared by matching each against the other and by the literal
    stem before their first wildcard, so `src/**` and `src/a.py` overlap and so
    do `src/a*` and `src/ab*`. A false "yes" splits a wave in two, which costs
    time and narrows the ceiling; a false "no" would widen it.
    """
    return any(_pair_overlaps(x, y) for x in a for y in b)


def current_wave(run, plan):
    """The wave the run skill would dispatch next, by the same three rules.

    The open tasks whose `after=` dependencies are all closed; then, in list
    order, a task joins only if its `files=` overlap no task already in, and a
    task with no `files=` runs alone; then no more than `max_agents`.

    A dependency naming a task that does not exist never closes, so its task
    never joins a wave. That, like every other doubt here, leaves the ceiling
    narrower than intended, which is the safe direction to be wrong in.
    """
    # The plan normally comes from the hook's own state file, which a person can
    # edit. Any shape other than the one written reads in the narrow direction:
    # a dependency that is not a list never closes, a `files=` that is not a
    # list touches everything.
    deps = plan.get("deps") if isinstance(plan.get("deps"), dict) else {}
    files = plan.get("files") if isinstance(plan.get("files"), dict) else {}

    def waits_for(tid):
        d = deps.get(tid)
        if d is None:
            return []
        return [str(x) for x in d] if isinstance(d, list) else [None]

    def touches(tid):
        f = files.get(tid)
        return [str(x) for x in f] if isinstance(f, list) and f else None
    try:
        cap = max(1, int(plan.get("max_agents", 1)))
    except (TypeError, ValueError):
        cap = 1
    closed = closed_ids(run)
    wave = []
    for mark, text in run.tasks():
        tid = task_id(text)
        if mark == "x" or tid in wave:
            continue
        if not all(d in closed for d in waits_for(tid)):
            continue
        mine = touches(tid)
        if not mine:
            if not wave:
                wave.append(tid)
                break          # touches everything: it runs alone
            continue           # it will lead a wave of its own later
        if any(not touches(o) or files_overlap(mine, touches(o)) for o in wave):
            continue
        wave.append(tid)
        if len(wave) >= cap:
            break
    return wave


def window_ceiling(per_task, mode, ids, plan):
    """The spend ceiling of one window.

    Each task's ceiling is the per-task figure times its tier's multiplier. An
    economy window holds one task, the first of `ids`; a fast window holds the
    whole wave and its ceiling is the sum of its tasks'. With no task to price
    — a wave nothing is ready for — it is the per-task figure, unscaled.
    """
    if mode != "fast":
        ids = ids[:1]
    if not ids:
        return per_task
    return sum(int(round(per_task * tier_scale(plan, tid))) for tid in ids)


def window_ids(run, plan, mode):
    """The tasks the window open now is spent on: a wave, or one task."""
    return current_wave(run, plan) if mode == "fast" else first_open(run, plan)


def first_window(run, project):
    """What a run is held to from its first window on, as captured: figures, plan and wave.

    For main(), which captures it, and for autopilot-pretool.py, which bounds the first turn from
    the run file because nothing has been captured yet. In a fast run that turn dispatches the
    whole first wave, so the per-task figure alone would refuse it early.

    The run's size multiplies the approved figures here and nowhere else: what is stored is the
    result, so no later reader can forget the factor or apply it twice. The run file keeps the
    base ones, because a re-plan reads them again.
    """
    mode = run_mode(run)
    plan = task_plan(run, project)
    size, factor, why = run_size(run, plan, project)
    per_task = scaled(run.get_int("task_spend_max_micro_usd", 0), factor)
    started = window_start(run)
    return dict(plan, **{
        "mode": mode, "run_size": size, "run_factor": factor,
        "idle_max": policy_idle_max(project),
        # `spend_max` is the ceiling of the window open NOW, which is what
        # autopilot-pretool.py reads; `task_spend_max` is the approved (and sized)
        # per-task figure it is computed from. In economy they are equal.
        "spend_max": window_ceiling(per_task, mode, window_ids(run, plan, mode), plan),
        "task_spend_max": per_task,
        "wave": current_wave(run, plan) if mode == "fast" else [],
        "task_started_at": started,
        # Nobody saw the list before this turn, so a box already ticked was ticked, at the latest,
        # when the file was last written.
        "progress_at": later(started, run.written_at) if closed_ids(run) else started,
    }), why


def window_start(run):
    """When a fresh run's first spend window opens.

    Taken from the run file, because the hook does not see the run until the
    first turn boundary and the work of that first turn has to be inside the
    window. But `task_started_at` is frontmatter, so the model writes it: a date
    in the *future* leaves `measure_spend` an empty window for the rest of the
    run, the ceiling never fires, and nothing says so — a guard that is blind
    without announcing it, which is exactly what rule 2 forbids.

    A date in the past only widens the window and charges the task with more
    than its own spend, so it is taken as written: wrong in the safe direction.
    Unparseable or still ahead of now falls back to now.
    """
    from datetime import datetime, timezone
    declared = (run.get("task_started_at") or "").strip()
    if not declared:
        return iso_now()
    try:
        when = datetime.fromisoformat(declared.replace("Z", "+00:00"))
    except ValueError:
        return iso_now()
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return declared if when <= datetime.now(timezone.utc) else iso_now()


# ── the guards ───────────────────────────────────────────────────────────────

def measure_spend(transcript, since, by_model=False):
    """Micro-dollars spent since `since`, or None when it cannot be measured.

    With by_model, returns the parsed breakdown instead. The breakdown is written
    into the run file because a session cannot execute spend.py itself: it lives
    in the plugin's directory, and nothing outside the project is reachable from
    a session. Anything the model needs has to be put inside the project by a
    hook, and this is that.
    """
    if not transcript or not since or not os.path.exists(transcript):
        return None
    cmd = [sys.executable, SPEND, transcript, since, COSTS]
    if by_model:
        cmd.append("--by-model")
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        return json.loads(done.stdout) if by_model else int(done.stdout.strip())
    except ValueError:
        return None


HOOK_TIMEOUT = 1200    # this hook's own, in hooks.json: past it the gate is killed with no verdict
STARTED = time.time()


def run_gate(command, cwd):
    """(ok, output). `ok` is None when the gate itself could not be run."""
    try:
        sys.path.insert(0, HERE)
        import integrate
        import lanes
        import ship
        root = lanes.main_checkout(cwd)
        # Whatever this hook has used so far (the supervisor may take minutes) comes out of the wait,
        # never out of the gate.
        spare = HOOK_TIMEOUT - GATE_TIMEOUT - 60 - (time.time() - STARTED)
        turn = ship.gate_turn(root, min(integrate.gate_wait(root), spare), who="autopilot")
    except Exception:   # rule 2: no turn to wait for is no reason not to run the gate
        turn = contextlib.nullcontext(None)
    try:
        with turn as env:
            done = subprocess.run(command, shell=True, cwd=cwd, env=env,
                                  capture_output=True, text=True, timeout=GATE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, "the gate did not finish within %ds" % GATE_TIMEOUT
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    out = ((done.stdout or "") + (done.stderr or "")).strip()
    return done.returncode == 0, out[-GATE_OUTPUT_CHARS:]


def usd(micro):
    return "$%.2f" % (micro / 1_000_000.0)


def iso_now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def instant(text):
    """The epoch an ISO timestamp names, or None. Compared as numbers: as text, a fraction of a
    second sorts before the whole one it follows."""
    from datetime import datetime, timezone
    try:
        when = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def iso_at(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(int(epoch), timezone.utc).isoformat().replace("+00:00", "Z")


def later(iso, *epochs):
    """`iso`, or the latest of `epochs` when that is after it; never after now."""
    newest = min(max(epochs or (0,)), time.time())
    known = instant(iso)
    return iso_at(newest) if known is None or int(newest) > known else iso


# ── checkpoints ──────────────────────────────────────────────────────────────
#
# Four guards used to stop a run on a count: the spend ceiling, the
# continuations ceiling, and the stall guard — plus a fourth, new with them,
# that fires on spend since the last sign of progress. With a supervisor
# captured, each of them holds a checkpoint instead: a second model reads the
# work and says whether it is converging. If it is, the guard grants one more
# tranche of the same size and the run goes on; if not, the run stops with the
# supervisor's reason. There is no cap on tranches, deliberately — a run that
# keeps producing keeps going — so what bounds a run is the verdict, and two
# conditions the verdict cannot override:
#
#   * BARREN_STOP checkpoints in a row with no progress between them stop the
#     run without asking. Progress is measured here, not reported: a task
#     closing, or the working tree reaching a state it has never been in.
#   * Every failure of the supervisor — not on PATH, timed out, no verdict, no
#     cost — stops the run. A checkpoint nobody answered is not a checkpoint.
#
# What still stops a run outright, by design: the gate red after its retries,
# spend that cannot be measured, and the supervisor's own failures.

_SUPERVISOR = None
_GRANTED = None     # one verdict per invocation: several guards may ask at once
_NOTES = []         # what the checkpoints decided, for the block reason


def load_supervisor():
    global _SUPERVISOR
    if _SUPERVISOR is None:
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import supervisor
        _SUPERVISOR = supervisor
    return _SUPERVISOR


def note_progress(priv, project, run, open_sig):
    """Record whether the work moved since the last invocation.

    A task closing counts, and so does the working tree reaching a state never
    seen in this run — never seen, not merely different, so an edit undone and
    redone is not progress twice. Only with a supervisor captured: without one,
    nothing reads it, and the git calls are not free.

    Dated at when it happened, not at when this hook looked: a turn that changed a file in its
    first minute and then went nowhere for an hour has been idle for an hour.
    """
    if not priv.get("supervisor"):
        return
    moved = []
    if priv.get("progress_open_sig") != open_sig:
        priv.set("progress_open_sig", open_sig)
        moved.append(run.written_at)
    sig = load_supervisor().state_signature(project)
    if sig:
        seen = priv.get("seen_states")
        seen = [x for x in seen if isinstance(x, str)] if isinstance(seen, list) else []
        if sig not in seen:
            seen.append(sig)
            priv.set("seen_states", seen[-500:])
            try:
                moved.append(load_supervisor().last_change(project) or time.time())
            except Exception:
                moved.append(time.time())
    if moved:
        priv.set("progress_at", later(priv.get("progress_at") or priv.get("task_started_at"), *moved))
        priv.set("progress_since_checkpoint", True)
    priv.save()


def idle_threshold(priv, run):
    """What may be spent with no sign of progress before somebody asks.

    Each task at work brings its own ceiling times its own share. Never from `spend_max`, which
    grows with every tranche. `idle_usd` caps it only where a project wrote a figure of its own.
    """
    per_task = priv.get_int("task_spend_max", priv.get_int("spend_max", 0))
    ids, shares, cap = window_tasks(priv, run), priv.get("idle_share"), priv.get_int("idle_max", 0)
    if not isinstance(shares, dict):      # captured before the shares existed
        shares, cap = {}, 0 if cap == OLD_IDLE_MAX else cap

    def share(tid):
        try:
            return min(IDLE_PCT_MAX, max(1, int(shares.get(tid, IDLE_PCT))))
        except (TypeError, ValueError):
            return IDLE_PCT
    threshold = sum(window_ceiling(per_task, "economy", [i], priv.data) * share(i) // 100 for i in ids) \
        if ids else per_task * IDLE_PCT // 100
    if per_task > 0:
        threshold = max(1, threshold)
    return min(threshold, cap * max(1, len(ids))) if cap > 0 else threshold


def idle_spend(priv, project, transcript, spent, threshold, since):
    """Micro-dollars spent since `since`, the last sign of progress; None when it cannot be measured.

    One definition for both halves, the turn's end and the middle of it: a call refused there for
    being idle has to find the supervisor asked here. `spent` is the open window's figure. What
    this session's agents changed in worktrees of their own is looked up only when it decides.
    """
    def measured(since):
        started = priv.get("task_started_at")
        return spent if instant(since) == instant(started) else measure_spend(transcript, since)
    idle = measured(since)
    if idle is None or threshold <= 0 or idle < threshold:
        return idle
    moved = later(since, load_supervisor().agents_change(project, transcript))
    return idle if moved == since else measured(moved)


def checkpoint_stop(priv, run, kind, reason):
    priv.block_run(run, "checkpoint (%s): %s" % (kind, reason))
    allow_with_note("efficiency autopilot: stopped at a checkpoint (%s) — %s" % (kind, reason))


def checkpoint(priv, run, project, payload, kind, situation):
    """Ask the supervisor whether the run may go on. Returns only if it may.

    None when no supervisor was captured: the caller stops the run exactly as
    it always has. Otherwise it either returns the verdict, and the caller
    grants its tranche, or it stops the run and does not return.
    """
    global _GRANTED
    model = priv.get("supervisor")
    if not model:
        return None
    if _GRANTED is not None:
        _NOTES.append("%s: covered by the verdict above" % kind)
        return _GRANTED
    if not run.open_tasks():
        # Every task is closed: the turn is ending, nothing further is asked
        # for, and there is no work left for a verdict to be about. Found by
        # scripts/probes/supervisor-checkpoint.sh — a run that finished all its
        # tasks inside its first turn was stopped as "looping" for having
        # nothing left to do.
        _GRANTED = {"verdict": "converging", "why": "no task is open"}
        return _GRANTED

    progressed = bool(priv.get("progress_since_checkpoint"))
    barren = 0 if progressed else priv.get_int("barren_checkpoints", 0) + 1
    priv.set("progress_since_checkpoint", False)
    priv.set("barren_checkpoints", barren)
    priv.save()
    history = priv.get("checkpoints")
    history = [h for h in history if isinstance(h, dict)] if isinstance(history, list) else []

    if barren >= BARREN_STOP:
        checkpoint_stop(priv, run, kind,
                        "%s. %d checkpoints in a row with no task closed and no new change "
                        "in the working tree, so there was no work for the supervisor to "
                        "judge. It needs a human to look." % (situation, barren))

    lib = load_supervisor()
    tasks = run.tasks()
    question = lib.prompt(
        kind, situation,
        [t for mark, t in tasks if mark != "x"], [t for mark, t in tasks if mark == "x"],
        lib.diff_evidence(project, priv.get("base_head") or ""),
        # Since the previous checkpoint, not since the last progress: progress
        # noted at the top of this very invocation would otherwise move the
        # start past the turn being judged, and the supervisor would see none
        # of the calls it is asked about. Measured in the live probe.
        lib.tool_calls(payload.get("transcript_path"),
                       history[-1].get("at") if history else priv.get("task_started_at")),
        [{"kind": h.get("kind"), "verdict": h.get("verdict"), "why": h.get("why")}
         for h in history[-10:]])
    answer = lib.ask(model, question)

    cost = answer.get("cost_micro")
    if cost is None:
        checkpoint_stop(priv, run, kind,
                        "%s. The supervisor (%s) gave no cost the run could be charged "
                        "(%s), and a checkpoint whose spend cannot be measured is a blind "
                        "guard." % (situation, model, answer.get("error") or "no reply"))
    priv.set("supervisor_window_micro", priv.get_int("supervisor_window_micro", 0) + cost)
    priv.set("supervisor_spend_micro", priv.get_int("supervisor_spend_micro", 0) + cost)
    run.set("supervisor_spend_micro_usd", priv.get_int("supervisor_spend_micro", 0))

    if answer.get("error"):
        priv.save()
        checkpoint_stop(priv, run, kind, "%s. The supervisor (%s) %s, so nobody judged the "
                                         "work." % (situation, model, answer["error"]))

    history.append({"at": iso_now(), "kind": kind, "verdict": answer["verdict"],
                    "why": answer["why"], "cost_micro": cost, "progressed": progressed})
    priv.set("checkpoints", history[-100:])
    priv.save()
    run.set("supervisor_checkpoints", len(history))
    run.set("supervisor_last", "%s: %s — %s" % (kind, answer["verdict"], answer["why"]))
    run.save()

    if answer["verdict"] != "converging":
        checkpoint_stop(priv, run, kind, "%s. The supervisor judged the run %s: %s"
                                         % (situation, answer["verdict"], answer["why"]))
    # Judged now, whatever asked: the idle clock starts again, or the next turn's first call would
    # be refused over spend that has just been found worth it.
    priv.set("progress_at", iso_now())
    priv.save()
    _GRANTED = answer
    _NOTES.append("%s: converging — %s" % (kind, answer["why"]))
    return answer


def window_tranche(priv, run):
    """One more window's worth of spend: the ceiling the open window started with."""
    per_task = priv.get_int("task_spend_max", priv.get_int("spend_max", 0))
    return window_ceiling(per_task, priv.get("mode"), window_tasks(priv, run), priv.data)


def window_tasks(priv, run):
    """The ids the open window is spent on, as captured: a wave, or one task."""
    if priv.get("mode") != "fast":
        return first_open(run, priv.data)
    wave = priv.get("wave")
    return [str(i) for i in wave] if isinstance(wave, list) else []


# ── main ─────────────────────────────────────────────────────────────────────

def session_worktree(payload, project):
    try:
        sys.path.insert(0, HERE)
        import lanes
        return lanes.moved_session_worktree(payload, project)
    except Exception:
        return None


def claim_main():
    """PostToolUse on Write|Edit|MultiEdit|Bash, PostToolUseFailure on Bash: the session that wrote the run file owns it.

    A Write or Edit names the file. A Bash call is read for the files its command
    writes (hooks/lib/shell_writes.py, a short list of recognised shapes, claiming
    nothing when unsure) and claims only if one of them is the run file and the
    file exists afterwards: § 38's race, a lane arming its run by heredoc while a
    nested session ends a turn first. A command that exits non-zero fires
    PostToolUseFailure instead of PostToolUse (§ 46), with the same command, so
    the claim is registered on both: a heredoc that wrote the file is a write
    whatever the rest of the command did, and the file must still exist.

    After the tool, not before it: a write the developer refused must not move
    the run. Never fatal (rule 2), and silent: this is bookkeeping, not a verdict.
    """
    try:
        payload = json.load(sys.stdin)
        session = payload.get("session_id") or ""
        tool_input = payload.get("tool_input") or {}
        cwd = payload.get("cwd") or ""
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        bash = payload.get("tool_name") == "Bash"
        command = tool_input.get("command") if bash else None
        if bash and not (isinstance(command, str) and "run.md" in command):
            allow_silently()    # before any heavy import: this fires on every Bash call
        target = "" if bash else tool_input.get("file_path") or ""
        if not (session and (target or bash) and project and os.path.isdir(project)):
            allow_silently()
        project = os.path.realpath(project)
        project = session_worktree(payload, project) or project
        run_path = os.path.join(project, RUN_FILE)
        if bash:
            sys.path.insert(0, os.path.join(HERE, "lib"))
            import shell_writes
            written = shell_writes.written_paths(command, cwd or project, os.environ) or []
            mine = os.path.realpath(run_path)
            if not (os.path.isfile(run_path)
                    and any(os.path.realpath(w) == mine for w in written)):
                allow_silently()
        elif os.path.realpath(os.path.join(cwd or project, target)) != os.path.realpath(run_path):
            allow_silently()
        if os.path.dirname(os.path.realpath(run_path)) != os.path.join(project, ".efficiency"):
            allow_silently()   # confinement, as in main()
        priv = Private(os.path.join(project, STATE_FILE))
        if (priv.get("owner") or {}).get("session") != session:
            priv.set("owner", {"session": session, "fingerprint": None})
            priv.save()
    except Exception as exc:   # rule 2
        allow_with_note("efficiency autopilot: could not record which session owns %s (%s)."
                        % (RUN_FILE, exc))
    allow_silently()


def main():
    # The supervisor's own session. It runs in an empty directory and would find
    # no run here anyway; this says so without looking.
    if os.environ.get("EFFICIENCY_SUPERVISOR"):
        allow_silently()
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        allow_with_note("efficiency autopilot: unreadable Stop payload, standing aside.")

    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""
    if not project or not os.path.isdir(project):
        allow_with_note("efficiency autopilot: no project directory, standing aside.")

    project = os.path.realpath(project)
    # A session that moved itself into a worktree keeps CLAUDE_PROJECT_DIR on
    # the main checkout while its cwd follows it (§ 31). Its run file and its
    # gate are the worktree's, as a lane's are: otherwise the gate would judge
    # the main checkout — someone else's tree — and call this session's work green.
    project = session_worktree(payload, project) or project
    run_path = os.path.join(project, RUN_FILE)

    # No run, no autopilot. The common case, and it must cost nothing.
    if not os.path.exists(run_path):
        allow_silently()

    # Confinement: the run file must really live inside this project, not be a
    # link pointing out of it. A hook that writes outside the project it was
    # invoked for is the one failure worth being paranoid about.
    if os.path.dirname(os.path.realpath(run_path)) != os.path.join(project, ".efficiency"):
        allow_with_note("efficiency autopilot: %s resolves outside the project, "
                        "standing aside." % RUN_FILE)

    try:
        run = Run(run_path)
    except (OSError, ValueError) as exc:
        allow_with_note("efficiency autopilot: cannot read %s (%s), standing aside."
                        % (RUN_FILE, exc))

    priv = Private(os.path.join(project, STATE_FILE))
    now = fingerprint(run)
    carried = carry_over(priv, run)

    # Another session's run: stand aside before touching a counter. Only a live
    # run is worth a line; a finished or stopped one is nobody's business here.
    # A payload without a session_id is judged as before 0.34: driven.
    session = payload.get("session_id") or ""
    if session and not run_owner(priv, now) and not claimable(payload):
        allow_silently()
    if bystander(priv, now, session):
        if run.get("status").upper() == "ACTIVE" and not priv.get("blocked"):
            allow_with_note("efficiency autopilot: the run in %s belongs to another session "
                            "(%s), so this one is not driven by it."
                            % (RUN_FILE, run_owner(priv, now)[:8]))
        # The decisions are the project's, whoever ran the run: a later session shows the digest.
        finish_quietly(run, priv)
    if session and priv.get("owner") != {"session": session, "fingerprint": now}:
        priv.set("owner", {"session": session, "fingerprint": now})
        priv.save()

    # Written under an older identity rule, and this session's: keep it migrated.
    # A state file from before 0.21 captured no tiers, so every task keeps
    # scaling by 1 — exactly the ceiling it was approved under.
    if carried:
        priv.save()

    if priv.get("fingerprint") != now:
        # A different task list: a fresh run, or one that was re-planned. This is
        # the only legitimate way counters go back to zero, and it cannot happen
        # by editing the frontmatter — only by changing the work itself.
        #
        # The mode, the `after=` and `files=` of every task, and the policy's
        # `parallel.max_agents` are captured here with the ceilings, and for the
        # same reason: each of them sizes the spend ceiling of a fast run, so each
        # is read once, when the developer has just approved the plan, and never
        # again. Flipping `mode:` to fast, deleting an `after=`, splitting a
        # `files=` or raising `max_agents` mid-run changes nothing the hook reads.
        # Every task's tier, and the policy's multiplier per tier, are captured
        # the same way: they scale every window's ceiling, in either mode.
        window, size_why = first_window(run, project)
        factor = window["run_factor"]
        priv.data = dict(window, **{
            "fingerprint": now,
            # Not a counter: who the run belongs to survives the re-plan that
            # resets everything else, because it was settled just above.
            "owner": priv.get("owner"),
            # Observer bookkeeping, like the owner: a task added to the run is a
            # re-plan, and it must not erase how long the finished ones took.
            "task_durations": priv.get("task_durations"),
            "open_count": priv.get("open_count"),
            "continuations_used": 0,
            "continuations_max": scaled(run.get_int("continuations_max", 0), factor),
            "gate_retries": 0,
            "gate_retries_max": run.get_int("gate_retries_max", 2),
            # Two keys that hold the same kind of hash and must NOT be collapsed
            # into one. `task_key` is the open-task set as of when the current
            # spend window opened, seeded with the real signature so a fresh run
            # keeps the window start below rather than restarting it at the first
            # block. `open_tasks_sig` is what the *previous* block saw, seeded
            # empty so that first block counts as progress and the stall counter
            # starts at zero — the measured block-6 stop depends on it.
            "task_key": open_signature(run.open_tasks()),
            "same_task_blocks": 0,
            "open_tasks_sig": "",
            "blocked": False,
            "blocked_reason": "",
        })
        # The supervisor is captured with the ceilings, like everything else a
        # checkpoint's outcome depends on: switching it off mid-run only makes
        # the run stricter, but pointing it at a weaker model would not.
        model = policy_supervisor(project)
        if model:
            lib = load_supervisor()
            # The tree as it is now goes into `seen_states`, so what this first turn changed is
            # dated here: `note_progress` will find nothing new in it.
            try:
                moved = lib.last_change(project) or 0
            except Exception:
                moved = time.time()
            since = later(window["progress_at"], moved)
            priv.data.update({
                "supervisor": model,
                "base_head": lib.head(project),
                "seen_states": [s for s in [lib.state_signature(project)] if s],
                "progress_open_sig": open_signature(run.open_tasks()),
                "progress_at": since,
                "progress_since_checkpoint": since != window["task_started_at"],
                "barren_checkpoints": 0,
                "checkpoints": [],
                "supervisor_window_micro": 0,
                "supervisor_spend_micro": 0,
                "continuations_tranche": priv.data["continuations_max"],
            })
        priv.save()
        if run.get("status").upper() == "ACTIVE":
            run.set("run_size", "%s x%g (%s)" % (window["run_size"], factor, size_why))
            run.set("continuations_ceiling", priv.get_int("continuations_max", 0))
            run.save()

    # ── guard 0: the run file must actually declare its ceilings ────────────
    # Rule 2 of this project says an unmeasured ceiling is not a ceiling, and the
    # spend guard already fails closed when it cannot measure. But it only runs
    # at all when `spend_max > 0`, so a run file that never named a ceiling
    # skipped the guard *and* its fail-closed branch together, and the run went
    # ahead unbounded without a word. Measured: a hand-written run file executed
    # three tasks with spend_max and continuations_max both 0, and the only
    # symptom was a report three minutes later that could not say what anything
    # cost.
    #
    # An explicit 0 is left alone. Someone wrote it and a developer approved the
    # plan that contains it, so it is a decision — but it is announced below
    # rather than kept quiet.
    missing = [k for k in ("task_spend_max_micro_usd", "continuations_max") if not run.has(k)]
    if missing:
        priv.block_run(run, "the run file does not declare %s, so the run would have no %s at all. "
                            "A ceiling that was never set is not a ceiling. Re-plan with "
                            "/efficiency:plan-run, which writes them from the policy's budget."
                            % (" or ".join(missing),
                               "ceilings" if len(missing) > 1 else "ceiling"))
        allow_with_note("efficiency autopilot: stopped — %s missing from the run file, so the run "
                        "had no ceiling. /efficiency:plan-run writes them from the policy."
                        % " and ".join(missing))

    # The private verdict wins. A run file flipped back to ACTIVE does not
    # resume a run a guard stopped; only re-planning or deleting the state file
    # does, and both are deliberate.
    if priv.get("blocked"):
        if run.get("status").upper() == "ACTIVE":
            run.stop(priv.get("blocked_reason") or "stopped by a guard")
            allow_with_note(
                "efficiency autopilot: this run is stopped — %s\nRe-plan the work, or "
                "delete %s to resume deliberately."
                % (priv.get("blocked_reason") or "no reason recorded", STATE_FILE))
        finish_quietly(run, priv)

    if run.get("status").upper() != "ACTIVE":
        finish_quietly(run, priv)

    task = run.get("current_task") or "the current task"
    remaining = run.open_tasks()
    open_sig = open_signature(remaining)

    # The hook owns the spend window, and until 0.18.2 it opened a fresh one
    # whenever `current_task` changed — a field the model writes, and which the
    # block reason below explicitly tells it to write on every task it closes.
    # So the ceiling the plan calls "per task" was really "per edit of one line
    # of frontmatter": a model alternating between two open tasks, the confusion
    # already measured in guard 4, reopened a clean window on every block and
    # could spend the whole ceiling again each time.
    #
    # Rule 3 again: the window follows the one signal the model cannot fake,
    # which is a task closing. The cost is that the window now also holds the
    # tail of the turn in which the previous task closed — a ceiling that
    # charges slightly too much, which is the safe direction for a ceiling.
    #
    # ── the spend window, per wave ──────────────────────────────────────────
    # A fast run works a whole wave at once, one subagent per task, and every
    # subagent's spend lands in this one session's transcript. Keyed per task,
    # the window was wrong twice over: N tasks' spend measured against one
    # task's ceiling, and each closure reopening the window and erasing the
    # spend of the wave's tasks still running.
    #
    # So in fast mode the window belongs to the wave: the ids that were ready
    # when it opened, held in the private state, never re-derived from the run
    # file while any of them is open. It closes only when all of them have, and
    # its ceiling is the sum of its tasks' tier-scaled ceilings. The wave is the
    # one the run skill dispatches — dependencies, then file conflicts, then
    # `max_agents` — computed from what was captured on first sight. A model
    # that widens it mid-flight, by editing `after=`, `files=` or the policy, or
    # by adding a task, moves nothing: the edits are ignored, and a new task is
    # a re-plan, which is the existing, visible way to start over.
    #
    # `current_task` is a label here as in economy: the run skill points it at
    # the wave's first id, and nothing below keys on it.
    #
    # A state file from before fast mode existed has no `mode`, and reads as
    # economy: exactly the behaviour it was written under.
    spent_on = task
    if priv.get("mode") == "fast":
        # Hand-edited into another shape, this state reads as an empty wave,
        # which reopens the window at the next one — a report, not a crash.
        wave = priv.get("wave")
        wave = [str(i) for i in wave] if isinstance(wave, list) else []
        if all(i in closed_ids(run) for i in wave):
            following = current_wave(run, priv.data)
            if following != wave:
                # What the closing wave cost, measured here — the one moment its
                # window is known to be complete — so run-report reads a figure
                # this hook wrote rather than one the model copied. None when it
                # cannot be measured; the guard below is what fails closed.
                if wave:
                    history = priv.get("wave_history")
                    history = [h for h in history if isinstance(h, dict)] \
                        if isinstance(history, list) else []
                    history.append({"wave": wave,
                                    "started_at": priv.get("task_started_at"),
                                    "spent": measure_spend(payload.get("transcript_path"),
                                                           priv.get("task_started_at"))})
                    priv.set("wave_history", history)
                    run.set("wave_spend_micro_usd", "; ".join(
                        "%s=%s" % (",".join(str(i) for i in h.get("wave"))
                                   if isinstance(h.get("wave"), list) else "?",
                                   "unmeasured" if h.get("spent") is None else h["spent"])
                        for h in history))
                    run.save()
                record_task_durations(priv, len(remaining))
                wave = following
                priv.set("wave", wave)
                priv.set("spend_max", window_ceiling(
                    priv.get_int("task_spend_max", priv.get_int("spend_max", 0)),
                    "fast", wave, priv.data))
                priv.set("task_started_at", iso_now())
                priv.set("supervisor_window_micro", 0)
                priv.save()
        spent_on = "the wave %s" % (", ".join(wave) or "(no task ready)")
    elif priv.get("task_key") != open_sig:
        # A task closed, so the window moves to the next one in captured order,
        # at that task's tier. A state from before tiers has no per-task figure
        # of its own: its ceiling is the per-task one, so record that first.
        if "task_spend_max" not in priv.data:
            priv.set("task_spend_max", priv.get_int("spend_max", 0))
        priv.set("spend_max", window_ceiling(priv.get_int("task_spend_max", 0), "economy",
                                             first_open(run, priv.data), priv.data))
        record_task_durations(priv, len(remaining))
        priv.set("task_key", open_sig)
        priv.set("task_started_at", iso_now())
        priv.set("supervisor_window_micro", 0)
        priv.save()
    priv.set("open_count", len(remaining))

    note_progress(priv, project, run, open_sig)

    # ── guard 1: spend on the current task ───────────────────────────────────
    spend_max = priv.get_int("spend_max", 0)
    started = priv.get("task_started_at")

    if spend_max > 0:
        spent = measure_spend(payload.get("transcript_path"), started)
        if spent is None:
            priv.block_run(run, "spend could not be measured, so the ceiling was not "
                                "enforced. An unmeasured ceiling is not a ceiling: the run "
                                "stopped instead of continuing blind.")
            allow_with_note(
                "efficiency autopilot: stopped — spend could not be measured for %s. "
                "Check transcript_path and hooks/lib/spend.py." % spent_on)
        run.set("task_spend_micro_usd", spent)
        # The per-model split as well, so /efficiency:run-report can read it from
        # the project instead of running a script it has no way to reach.
        breakdown = measure_spend(payload.get("transcript_path"), started, by_model=True)
        if isinstance(breakdown, dict):
            by = breakdown.get("by_model") or {}
            run.set("task_spend_by_model",
                    ", ".join("%s=%s" % (m, v) for m, v in by.items() if v))
            # A model the table does not price is charged at the fallback, which
            # is the most expensive row on purpose. That is the safe direction
            # for a ceiling and the wrong one for a report: it makes the cheap
            # model look like the expensive one, which is precisely the claim
            # routing exists to support. Say which ids it happened to, so the
            # figure can be read as the upper bound it is.
            unpriced = breakdown.get("unpriced_models") or []
            if unpriced:
                run.set("task_spend_unpriced_models", ", ".join(unpriced))
        run.save()
        # What the supervisor cost in this window is spend too, and spend.py
        # cannot see it (§ 22): the hook adds what it was charged.
        spent += priv.get_int("supervisor_window_micro", 0)
        if spent >= spend_max:
            situation = ("%s reached its spend ceiling (%s of %s) without closing"
                         % (spent_on, usd(spent), usd(spend_max)))
            if checkpoint(priv, run, project, payload, "spend ceiling", situation) is None:
                priv.block_run(run, "%s. It needs a human opinion before more is spent on it."
                                    % situation)
                allow_with_note(
                    "efficiency autopilot: stopped — %s spent %s against a ceiling of %s "
                    "without closing. Your call on what to do with it."
                    % (spent_on, usd(spent), usd(spend_max)))
            # One more tranche, counted from what is already spent: a single
            # long turn can overshoot the ceiling, and the next window must not
            # start in debt.
            spend_max = spent + window_tranche(priv, run)
            priv.set("spend_max", spend_max)
            priv.save()
        elif priv.get("supervisor"):
            # ── the idle checkpoint ───────────────────────────────────────────
            # Spend since the last sign of progress. The other half is in
            # autopilot-pretool.py, which ends a turn that reaches the figure.
            threshold = idle_threshold(priv, run)
            try:
                idle = idle_spend(priv, project, payload.get("transcript_path"), spent, threshold,
                                  priv.get("progress_at") or started)
            except Exception:   # an agent's worktree git cannot read: judged, not excused
                idle = spent
            if idle is None:
                priv.block_run(run, "spend since the last progress could not be measured, so "
                                    "the idle checkpoint was not enforced. The run stopped "
                                    "instead of continuing blind.")
                allow_with_note("efficiency autopilot: stopped — spend could not be measured "
                                "for %s." % spent_on)
            if threshold > 0 and idle >= threshold:
                checkpoint(priv, run, project, payload, "spend without progress",
                           "%s spent %s since the last task closed or the working tree last "
                           "changed; the check is at %s" % (spent_on, usd(idle), usd(threshold)))

    # ── the turn ended because something is still at work ────────────────────
    # A subagent writing in this tree, or this session's own delivery: the platform wakes the session
    # when it ends (§ 51), and that turn's end comes back here. Until then a gate
    # would judge a half-written tree, spend a repair attempt on it, and load the machine for nothing
    # (G-STOP-GATE-WHILE-SUBAGENT-EDITS). Nothing is granted: no continuation is used or given, and
    # the spend guards above have already had their say.
    busy = at_work(payload)
    waits = priv.get_int("waits", 0)
    if bool(busy) or waits:
        priv.set("waits", waits + 1 if busy and waits < WAITS_MAX else 0)
        priv.save()
    if busy and waits < WAITS_MAX:
        allow_with_note("efficiency autopilot: the run goes on when this ends — %s." % busy)

    # ── guard 2: continuations for the whole run ─────────────────────────────
    used = priv.get_int("continuations_used", 0)
    used_max = priv.get_int("continuations_max", 0)
    if used_max > 0 and used >= used_max:
        situation = ("the run used all %d automatic continuations. Still open: %s"
                     % (used_max, ", ".join(run.open_tasks()) or "nothing"))
        if checkpoint(priv, run, project, payload, "continuations", situation) is None:
            priv.block_run(run, situation + ".")
            allow_with_note("efficiency autopilot: stopped — %d continuations used." % used_max)
        used_max = used + max(1, priv.get_int("continuations_tranche", used_max))
        priv.set("continuations_max", used_max)
        priv.save()
        # Not `continuations_max`: that one is the approved base, and a re-plan
        # would read the grown figure back and multiply it again.
        run.set("continuations_ceiling", used_max)
        run.save()

    # ── guard 3: the gate ────────────────────────────────────────────────────
    gate = run.get("gate")
    if gate:
        ok, out = run_gate(gate, project)
        if ok is None:
            priv.block_run(run, "the gate command could not be run (%s). Autonomy without a "
                                "working gate is unsupervised drift, so the run stopped." % out)
            allow_with_note("efficiency autopilot: stopped — the gate could not be run.")
        if not ok:
            tries = priv.get_int("gate_retries", 0)
            tries_max = priv.get_int("gate_retries_max", 2)
            if tries < tries_max:
                priv.set("gate_retries", tries + 1)
                priv.save()
                run.set("gate_retries", tries + 1)
                run.save()
                last = ("This is the last attempt: unless the failure is mechanical, give it to "
                        "Opus. " if tries + 1 == tries_max else "")
                block("The gate is red, so this work is not done. Repair attempt %d of %d "
                      "on %s. If the failure is purely mechanical (lint, format, a line too "
                      "long), fix it here. Otherwise the repair goes one model up from the one "
                      "whose work failed (haiku, then sonnet, then opus; Opus is the "
                      "efficiency:implementer-deep agent, or this session if it already runs on "
                      "Opus): one agent, given the output below, and wait for it. %sDo not edit "
                      "the task's line. Then continue the run — do not ask whether to proceed."
                      "\n\n$ %s\n%s"
                      % (tries + 1, tries_max, task, last, gate, out))
            priv.block_run(run, "the gate stayed red after %d repair attempts on %s.\n\n$ %s\n%s"
                                % (tries_max, task, gate, out))
            allow_with_note("efficiency autopilot: stopped — the gate is still red after "
                            "%d attempts on %s." % (tries_max, task))
        if priv.get_int("gate_retries", 0):
            priv.set("gate_retries", 0)
            priv.save()
        # Mirror unconditionally: a green gate that leaves a stale retry count in
        # the file the human reads is a small lie with no upside.
        if run.get("gate_retries") != "0":
            run.set("gate_retries", 0)
            run.save()

    # ── continue, or finish ──────────────────────────────────────────────────
    if not remaining:
        priv.set("blocked", False)
        priv.save()
        run.set("status", "DONE")
        run.set("blocked_reason", "")
        run.save()
        allow_with_note("efficiency autopilot: run complete — every task closed and the gate "
                        "green. Report it to the developer starting with the verdict on its own "
                        "line (DONE / NOT DONE / BLOCKED), then the detail. If any task was closed "
                        "whose criteria you cannot confirm, the honest verdict is NOT DONE.")

    # ── guard 4: is the run actually advancing? ──────────────────────────────
    # A task whose work is finished but whose box is never ticked looks identical
    # to a task still in progress, and the autopilot will hand it back forever.
    # Measured on this framework's own first run: 12 blocks, one task's work, no
    # box ticked, no log line.
    #
    # What counts as advancing is the set of OPEN tasks changing — deliberately
    # not `current_task`, which the model writes and which the block reason
    # below explicitly tells it to write. Until 0.18.1 the counter also required
    # `current_task` to have stayed put, so a model alternating between two open
    # tasks reset this guard on every single block and the run was bounded only
    # by continuations_max, forty blocks away. Rule 3: the leash cannot hang off
    # a field the model holds. Closing a task is the one progress signal it
    # cannot fake without actually making progress — which is why, as of 0.18.2,
    # the spend window keys off this same signature, computed once above.
    open_now = len(remaining)
    same = priv.get_int("same_task_blocks", 0)
    if priv.get("open_tasks_sig") == open_sig:
        same += 1
    else:
        same = 0
    priv.set("same_task_blocks", same)
    priv.set("open_tasks_sig", open_sig)
    priv.save()
    run.set("same_task_blocks", same)

    if same >= STALL_STOP:
        situation = ("%d continuation(s) in a row closed no task, and %d task(s) are still "
                     "open (currently %s)" % (same, open_now, task))
        if checkpoint(priv, run, project, payload, "no task closing", situation) is None:
            priv.block_run(run,
                     "the run stopped advancing: %s. Either the work is blocked on something "
                     "undeclared, or finished work is not being closed. Both need a human to "
                     "look." % situation)
            allow_with_note("efficiency autopilot: stopped — %d continuation(s) without a "
                            "task closing, on %s." % (same, task))
        same = 0
        priv.set("same_task_blocks", 0)
        priv.save()
        run.set("same_task_blocks", 0)

    priv.set("continuations_used", used + 1)
    priv.save()
    run.set("continuations_used", used + 1)
    run.save()

    # The block reason is the only instruction the model reliably reads on a
    # continuation — the skill's text was read once, several turns ago. So the
    # state transitions the autopilot depends on have to be spelled out here,
    # imperatively, or they do not happen.
    steps = (
        "Do this now, in order:\n"
        "1. If %(task)s's acceptance criteria are met and the gate is green, mark its "
        "line `- [x]`, append ONE line to `## Log` saying what you decided and why, and "
        "set `current_task` to the next task's id. Change nothing else in the "
        "frontmatter — the counters and the spend window belong to the hook.\n"
        "2. Then start the next task's actual work.\n"
        "3. If %(task)s is NOT finished, keep working on it — do not report progress.\n\n"
        "Do not summarise, do not describe the counters, and do not ask whether to "
        "proceed: the run was approved, and a status report costs a continuation without "
        "advancing anything."
    ) % {"task": task}

    warning = ""
    if same >= STALL_WARN:
        warning = ("\n\nATTENTION: %d continuation(s) in a row have closed no task, with "
                   "the same %d still open. If %s's work is done, what is missing is the "
                   "`- [x]` and the log line — do that first. If it cannot be finished, "
                   "say why instead of trying again; this run stops on its own after %d. "
                   "Moving `current_task` is not progress and does not reset this.\n"
                   % (same, open_now, task, STALL_STOP))
        if priv.get("supervisor"):
            warning = warning.replace(
                "this run stops on its own after %d" % STALL_STOP,
                "after %d a supervisor reads the work and decides whether the run goes on"
                % STALL_STOP)

    # A ceiling someone deliberately set to zero is honoured, but not hidden. It
    # is a real decision with a real consequence — the run is unbounded in that
    # dimension — and the developer reading the transcript afterwards should not
    # have to infer it from the absence of a number.
    unbounded = []
    if priv.get_int("spend_max", 0) <= 0:
        unbounded.append("no spend ceiling")
    if priv.get_int("continuations_max", 0) <= 0:
        unbounded.append("no limit on continuations")
    note = ""
    if unbounded:
        note = ("\n\nRunning with %s — set in the run file as 0. Nothing will stop this run "
                "on that count.\n" % " and ".join(unbounded))

    # A checkpoint that let the run go on is said, not hidden: the developer
    # reading the transcript later should see every tranche and why.
    granted = ""
    if _NOTES:
        granted = ("\n\nSupervisor checkpoint — the run continues. %s\n"
                   % " · ".join(_NOTES))

    block("%d task(s) still open, gate green. Current task: %s.\n\n%s%s%s%s\nNext open task: %s"
          % (open_now, task, steps, warning, note, granted, remaining[0]))


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        # Import by absolute location rather than relying on the caller's cwd
        # being this directory — the whole point of --selftest is that it works
        # when invoked from anywhere.
        sys.path.insert(0, HERE)
        import selftest
        sys.exit(selftest.run())
    if "--claim" in sys.argv[1:]:
        claim_main()
    main()
