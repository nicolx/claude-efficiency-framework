#!/usr/bin/env python3
"""Re-measure what the gate calls due, without a person, and update only what held.

    python3 scripts/lib/remeasure.py             # run the due, cheap, headless probes
    python3 scripts/lib/remeasure.py --dry-run   # say what would run and what it would cost
    python3 scripts/lib/remeasure.py --only plugin-reach   # only the due sections naming that probe
    python3 scripts/lib/remeasure.py --check     # every probe declares how it is re-run
    python3 scripts/lib/remeasure.py --selftest
    python3 scripts/lib/remeasure.py --help
    also: [--max-usd N] [--probe-usd N] [--timeout SECONDS] [--jobs N] [--retries N] [--root DIR]

`check-measurement-age.py` says which sections of `docs/verified-platform-behaviour.md` were measured
on another Claude Code than the one installed. Until this file existed the answer was a list of
commands for a person to type, which is the human step GOALS.md forbids when the step is mechanical.
This runs them, and the document's `Verified:` lines are rewritten by the same pass.

**A probe that ran is not a probe that confirmed.** Probes print verdicts and mostly exit 0 whatever
they found, so an exit status says nothing about whether the claim still holds. Each probe therefore
declares, in its own header, what a confirming run prints:

    # remeasure: usd=0.05 args="drift" expect="Italian.*\\n.*Italian"
    # remeasure: usd=0.30 serial exit=0,1 expect="VERDICT .* yes"
    # remeasure: manual — closing the lid needs a person

`usd` is the author's upper estimate for one run, and the only meter there is: a probe is a shell
script that starts its own sessions, so nothing here sees what they spend. The estimates are what the
cap counts, and `--max-usd` (total, default 6.00) and `--probe-usd` (one run, default 1.00) refuse to
start anything that would exceed them. `exit` lists the statuses the probe documents for a confirming run (default 0). `serial` marks a probe that touches state shared with another
(the plugin cache, background jobs, `caffeinate`), which then never runs beside another probe. A
probe with no `remeasure:` line is reported as unclassified, never guessed at and never run.

What each outcome does to the document:

  * the probe ran and printed what it expects  -> the section's `Verified:` line gets today's date and
    the installed version. Every probe the line names has to confirm, in every mode it declares.
  * it ran and did not  -> nothing is written, and the exit status is 4. That is a finding about the
    platform: the claim in the document may no longer be true, and deciding which of the two moved is
    not mechanical.
  * it is `manual`, over a cap, or unclassified  -> the line stays, and the reason is printed.

A section that cannot be re-measured here stays due, which is honest: the gate keeps naming it.

Exit codes: 0 nothing left due, 2 an argument it does not know (nothing was run), 3 something left due and nothing changed, 4 a behaviour changed.
"""

import concurrent.futures
import datetime
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import lanes   # noqa: E402 — option_fault and usage, shared with the hooks' own commands

HEADER = re.compile(r"^#\s*remeasure:\s*(.*)$", re.M)
LINE = re.compile(r"^(Verified: )(\S+)( · Claude Code )(\S+)( · .+)$", re.M)

DEFAULT_MAX_USD = 6.00
DEFAULT_PROBE_USD = 1.00
DEFAULT_TIMEOUT = 900


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"),
                                                  os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def declared(path):
    """What a probe says about re-running it: ('manual', reason) or ('auto', [invocation, ...])."""
    try:
        head = open(path, errors="replace").read(8000)
    except OSError:
        return "missing", []
    found = [m.group(1).strip() for m in HEADER.finditer(head)]
    if not found:
        return "unclassified", []
    runs = []
    for text in found:
        if text.startswith("manual"):
            return "manual", text
        try:
            words = shlex.split(text)
        except ValueError:
            return "unclassified", []
        opts = {"usd": None, "args": "", "expect": None, "serial": False, "exit": "0"}
        for w in words:
            if w == "serial":
                opts["serial"] = True
            elif "=" in w and w.split("=", 1)[0] in ("usd", "args", "expect", "exit"):
                k, v = w.split("=", 1)
                opts[k] = v
        try:
            opts["usd"] = float(opts["usd"])
        except (TypeError, ValueError):
            return "unclassified", []
        if not opts["expect"]:
            return "unclassified", []
        runs.append(opts)
    return "auto", runs


def invoke(root, probe, args, timeout):
    """Run one probe invocation; return (exit, output, seconds)."""
    started = time.time()
    cmd = ["bash", os.path.join(root, probe)] + shlex.split(args)
    try:
        p = subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, p.stdout + p.stderr, time.time() - started
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
        return 124, out + "\n[timed out after %ds]" % timeout, time.time() - started


def confirms(code, output, expect, accepted="0"):
    """Held: an exit status the probe documents (0 unless it says otherwise) and its verdict text."""
    return (str(code) in accepted.split(",")
            and re.search(expect, output, re.M | re.S) is not None)


def only_named(stale, names):
    """The due sections whose provenance line names one of `names` (a substring of the probe path).
    A section re-measured by itself is how a probe whose cost was declared over the default cap is
    run once, on purpose, without running everything else that is due beside it."""
    if not names:
        return stale
    return [s for s in stale if any(n in p for p in s["probes"] for n in names)]


def why_manual(s):
    """What the section's own line says about why it is not re-run here, so a person reading the
    output is told the reason and not only the fact."""
    rest = re.sub(r"^manual\s*", "", s.get("how", "")).strip(" ()\n")
    rest = re.sub(r"\s+", " ", rest)
    return "manual — " + (rest if rest else "calendar only, a person must re-measure")


def plan(root, stale):
    """Per due section: what can be run, and what stops it. Pure, so it can be tested."""
    sections, wanted = [], {}
    for s in stale:
        entry = {"s": s, "blocked": None, "runs": []}
        if s["manual"]:
            entry["blocked"] = why_manual(s)
        for p in s["probes"]:
            if entry["blocked"]:
                break
            kind, info = declared(os.path.join(root, p))
            if kind == "manual":
                entry["blocked"] = "%s is %s" % (p, info)
            elif kind != "auto":
                entry["blocked"] = "%s has no `# remeasure:` line (%s)" % (p, kind)
            else:
                for r in info:
                    entry["runs"].append((p, r["args"]))
                    wanted[(p, r["args"])] = r
        sections.append(entry)
    return sections, wanted


def rewrite(text, num, today, version):
    """Move one section's `Verified:` line to today and the installed version."""
    marks = list(re.finditer(r"^## (\d+)\.", text, re.M))
    for i, m in enumerate(marks):
        if m.group(1) != num:
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end]
        new, n = LINE.subn(lambda x: x.group(1) + today + x.group(3) + version + x.group(5), body)
        if n != 1:
            return text, False
        return text[:m.end()] + new + text[end:], True
    return text, False


COSTS = os.path.join("hooks", "lib", "model-costs.json")
RESOLVED = re.compile(r'("resolved":\s*\{.*?"measured":\s*")[^"]*(".*?"claude_code_version":\s*")[^"]*(")', re.S)


def record_aliases(root, output, today, version):
    """`model-ids.sh` ends by printing the mapping to record in the price table. The gate holds the
    table to the installed version (check-priced-models.py), so a confirmed mapping is recorded here,
    and a moved one is left for a person: it changes what a model name means. Returns a message, or
    None when there is nothing to say."""
    path = os.path.join(root, COSTS)
    m = re.search(r'\{\s*"measured":.*?"aliases":\s*(\{.*?\})\s*\}', output, re.S)
    try:
        seen = json.loads(m.group(1))
        text = open(path).read()
        held = json.loads(text)["resolved"]["aliases"]
    except (AttributeError, ValueError, KeyError, OSError):
        return "model-ids.sh printed no mapping this can read, so %s was not touched" % COSTS
    if seen != held:
        return "the alias mapping MOVED (%s, was %s): record it by hand in %s" % (seen, held, COSTS)
    new, n = RESOLVED.subn(lambda x: x.group(1) + today + x.group(2) + version + x.group(3), text, count=1)
    if n:
        open(path, "w").write(new)
    return None


def remeasure(root, installed, max_usd, probe_usd, timeout, jobs, dry, out, log, retries=1, only=()):
    age = load("check-measurement-age")
    got = age.audit(root, installed)
    if got is None:
        return 1
    count, defects, stale, manual, rerun = got
    if defects:
        log("provenance defects, nothing to re-measure until they are fixed:")
        for d in defects:
            log("  " + d)
        return 1
    if not stale:
        log("nothing due: %d section(s), each verified" % count)
        return 0
    if not installed:
        log("claude is not on PATH: there is nothing to re-measure against")
        return 3
    stale = only_named(stale, only)
    if not stale:
        log("nothing due names %s" % ", ".join(only))
        return 0

    sections, wanted = plan(root, stale)

    # What may run: within the per-probe figure, then in document order within the total.
    spent, cleared, skipped = 0.0, {}, {}
    for key, r in wanted.items():
        if r["usd"] > probe_usd:
            skipped[key] = "declared $%.2f is over the $%.2f per-probe cap" % (r["usd"], probe_usd)
    for entry in sections:
        for key in entry["runs"]:
            if key in cleared or key in skipped:
                continue
            usd = wanted[key]["usd"]
            if spent + usd > max_usd:
                skipped[key] = "would take the total to $%.2f, over the $%.2f cap" % (spent + usd, max_usd)
            else:
                spent += usd
                cleared[key] = wanted[key]

    log("%d section(s) due; %d probe run(s) cleared, at most $%.2f by their declared estimates"
        % (len(sections), len(cleared), spent))
    for key, why in skipped.items():
        log("  not run: %s %s — %s" % (key[0], key[1], why))
    if dry:
        for key in cleared:
            log("  would run: bash %s %s" % key)
        for entry in sections:
            if entry["blocked"]:
                log("  cannot run: %s — %s" % (entry["s"]["name"], entry["blocked"]))
        return 3

    results = {}
    updated, left, changed = [], [], []
    meter = threading.Lock()
    charged = [spent]   # what the cleared runs are declared to cost, plus any retry taken

    def one(key):
        # A model is not deterministic and neither is the machine under load: a probe that does not
        # confirm is run once more before it is called a change, and a pass on the second go says so.
        r = cleared[key]
        for attempt in range(1 + max(0, retries)):
            if attempt:
                # A retry is spend too, and the cap is the whole point of the estimates.
                with meter:
                    if charged[0] + r["usd"] > max_usd:
                        output += "\n[not repeated: another run would take the total over $%.2f]\n" % max_usd
                        break
                    charged[0] += r["usd"]
            code, output, secs = invoke(root, key[0], key[1], timeout)
            ok = confirms(code, output, r["expect"], r["exit"])
            if ok:
                if attempt:
                    output += "\n[held on attempt %d: the first did not confirm]\n" % (attempt + 1)
                break
        return key, code, output, secs, ok

    # Probes that share machine state go one at a time, after the rest; the others in parallel.
    parallel = [k for k, r in cleared.items() if not r["serial"]]
    serial = [k for k, r in cleared.items() if r["serial"]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for key, code, output, secs, ok in pool.map(one, parallel):
            results[key] = (code, output, secs, ok)
    for key in serial:
        _, code, output, secs, ok = one(key)
        results[key] = (code, output, secs, ok)

    for key, (code, output, secs, ok) in results.items():
        name = ("%s-%s" % (os.path.basename(key[0]), key[1])).replace(" ", "_").replace("/", "_")
        with open(os.path.join(out, name + ".log"), "w") as fh:
            fh.write(output)
        log("  %s  %s %s  (exit %s, %ds)" % ("held   " if ok else "CHANGED", key[0], key[1], code, secs))

    for key, (code, output, secs, ok) in results.items():
        if ok and os.path.basename(key[0]) == "model-ids.sh":
            note = record_aliases(root, output, datetime.date.today().isoformat(), installed)
            if note:
                log("  CHANGED  " + note)
                changed.append(note)

    docpath = os.path.join(root, age.DOC)
    text = open(docpath, errors="replace").read()
    today = datetime.date.today().isoformat()
    for entry in sections:
        s = entry["s"]
        label = s["name"]
        if entry["blocked"]:
            left.append("%s — %s" % (label, entry["blocked"]))
            continue
        missing = [k for k in entry["runs"] if k not in results]
        if missing:
            left.append("%s — %s" % (label, "; ".join(
                "%s %s: %s" % (k[0], k[1], skipped.get(k, "not run")) for k in missing)))
            continue
        bad = [k for k in entry["runs"] if not results[k][3]]
        if bad:
            changed.append("%s — %s" % (label, ", ".join("%s %s" % k for k in bad)))
            continue
        text, ok = rewrite(text, s["num"], today, installed)
        (updated if ok else left).append(label if ok else "%s — its Verified line would not rewrite" % label)
    if updated:
        with open(docpath, "w") as fh:
            fh.write(text)

    log("")
    log("updated %d section(s) to %s on Claude Code %s" % (len(updated), today, installed))
    for u in updated:
        log("  ok       " + u)
    for c in changed:
        log("  CHANGED  " + c)
    for l in left:
        log("  still due  " + l)
    log("probe output kept in " + out)
    if changed:
        log("A CHANGED section is a finding, not a failure to retry: the platform now does something "
            "other than its section says, or the probe's `expect` is stale. Read its log, then fix "
            "the section or the expectation. File what you cannot settle with /efficiency:backlog.")
        return 4
    return 3 if left else 0


SELFTEST_DOC = "# Doc\n\n## 1. A claim\n\nIt holds.\n\nVerified: 2026-01-01 · Claude Code 2.1.100 · `scripts/probes/%s`\n"


def check(root):
    """Every probe says how it is re-run, or that it is not: an undeclared one is a probe the
    re-measurer will never run, which is how a section stays due forever."""
    import glob
    bad = []
    for path in sorted(glob.glob(os.path.join(root, "scripts", "probes", "*.sh"))):
        kind, info = declared(path)
        if kind not in ("auto", "manual"):
            bad.append("%s — %s" % (os.path.relpath(path, root), "no valid `# remeasure:` line"))
    if bad:
        print("probes the re-measurer cannot classify:", file=sys.stderr)
        for b in bad:
            print("  " + b, file=sys.stderr)
        return 1
    print("every probe declares how it is re-measured")
    return 0


def selftest():
    """Each outcome, against a throwaway repo whose probes are shell scripts that print a verdict."""
    import shutil
    failures = []

    def case(name, header, body, expect_rc, expect_line, **kw):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "docs"))
            os.makedirs(os.path.join(tmp, "scripts", "probes"))
            with open(os.path.join(tmp, "scripts", "probes", "p.sh"), "w") as fh:
                fh.write("#!/bin/bash\n%s\n%s\n" % (header, body))
            doc = os.path.join(tmp, "docs", "verified-platform-behaviour.md")
            with open(doc, "w") as fh:
                fh.write(SELFTEST_DOC % "p.sh")
            lines = []
            rc = remeasure(tmp, "2.1.200", kw.get("max_usd", 4.0), kw.get("probe_usd", 1.0), 30, 1,
                           False, tmp, lines.append)
            after = open(doc).read()
            moved = "Claude Code 2.1.200" in after
            if rc != expect_rc:
                failures.append("%s: expected exit %d, got %d\n%s" % (name, expect_rc, rc, "\n".join(lines)))
            if moved != expect_line:
                failures.append("%s: Verified line %s, expected %s" % (
                    name, "moved" if moved else "unchanged", "moved" if expect_line else "unchanged"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    ok_head = '# remeasure: usd=0.01 expect="VERDICT holds"'
    case("a probe that prints what it expects", ok_head, "echo 'VERDICT holds'", 0, True)
    case("a probe that ran and printed something else", ok_head, "echo 'VERDICT NOT REPRODUCED'", 4, False)
    case("a probe that failed outright", ok_head, "echo 'VERDICT holds'; exit 1", 4, False)
    case("a probe that fails once and then holds", ok_head,
         "if [ -f .ran ]; then echo 'VERDICT holds'; else touch .ran; echo 'VERDICT flaked'; fi", 0, True)
    case("an exit status the probe documents", '# remeasure: usd=0.01 exit=0,1 expect="VERDICT holds"',
         "echo 'VERDICT holds'; exit 1", 0, True)
    case("an exit status it does not document", ok_head, "echo 'VERDICT holds'; exit 1", 4, False)
    case("a retry the total cap does not allow",
         '# remeasure: usd=0.50 expect="VERDICT holds"',
         "if [ -f .ran ]; then echo 'VERDICT holds'; else touch .ran; echo 'VERDICT flaked'; fi", 4, False,
         max_usd=0.60)
    case("a manual probe is never run", "# remeasure: manual — needs a person", "echo 'VERDICT holds'; touch RAN", 3, False)
    case("an unclassified probe is never run", "# nothing declared", "echo 'VERDICT holds'", 3, False)
    case("a probe over the per-probe cap", '# remeasure: usd=2.00 expect="holds"', "echo holds", 3, False)
    case("a probe over the total cap", '# remeasure: usd=0.50 expect="holds"', "echo holds", 3, False, max_usd=0.10)

    # The alias mapping: a confirmed one is recorded, a moved one is not touched and says so.
    for label, aliases, expect_note, expect_moved in (
            ("a confirmed alias mapping", '"haiku": "h-1"', False, True),
            ("a moved alias mapping", '"haiku": "h-2"', True, False)):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "hooks", "lib"))
            path = os.path.join(tmp, COSTS)
            open(path, "w").write('{"resolved": {"measured": "2020-01-01", "claude_code_version": "1.0.0", '
                                  '"aliases": {"haiku": "h-1"}}}')
            out = 'x\n{\n  "measured": "d",\n  "claude_code_version": "v",\n  "aliases": {%s}\n}\nverdict' % aliases
            note = record_aliases(tmp, out, "2026-12-11", "2.1.345")
            moved = "2.1.345" in open(path).read()
            if bool(note) != expect_note or moved != expect_moved:
                failures.append("%s: note=%r moved=%s" % (label, note, moved))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # Selecting by probe, and the reason a manual section gives for staying due.
    due = [{"probes": ["scripts/probes/a.sh"], "manual": False}, {"probes": ["scripts/probes/b.sh"], "manual": False}]
    if only_named(due, ["b.sh"]) != [due[1]] or only_named(due, []) != due or only_named(due, ["zzz"]):
        failures.append("--only did not select the section naming the probe, and only it")
    if why_manual({"how": "manual (`scripts/probes/x.sh` prints a grid a person reads)"}) != \
            "manual — `scripts/probes/x.sh` prints a grid a person reads":
        failures.append("a manual section's own reason was not carried into the output")
    if "calendar only" not in why_manual({"how": "manual"}):
        failures.append("a bare `manual` lost its default reason")

    # An argument it does not know starts nothing: this is the one script here that spends money.
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "docs"))
        os.makedirs(os.path.join(tmp, "scripts", "probes"))
        with open(os.path.join(tmp, "scripts", "probes", "p.sh"), "w") as fh:
            fh.write("#!/bin/bash\n%s\ntouch '%s/RAN'; echo 'VERDICT holds'\n" % (ok_head, tmp))
        with open(os.path.join(tmp, "docs", "verified-platform-behaviour.md"), "w") as fh:
            fh.write(SELFTEST_DOC % "p.sh")
        for args, want in ((["--help"], 0), (["-h"], 0), (["--dryrun"], 2), (["--only"], 2), (["p.sh"], 2),
                           (["--"], 2), (["--max-usd", "--dry-run"], 2)):
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "--root", tmp] + args,
                               capture_output=True, text=True, timeout=60)
            said = p.stderr if want else p.stdout
            if p.returncode != want or "remeasure.py --only" not in said or os.path.exists(os.path.join(tmp, "RAN")) \
                    or (want and args[0] not in said.splitlines()[0]):
                failures.append("%s: exit %d, ran=%s: %s" % (args, p.returncode, os.path.exists(
                    os.path.join(tmp, "RAN")), (p.stdout + p.stderr)[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        for f in failures:
            print("selftest FAIL " + f, file=sys.stderr)
        return 1
    print("selftest: 23 case(s), each reaching the outcome it should")
    return 0


OPTIONS = ("--dry-run --check --selftest --only=value --root=value --max-usd=value --probe-usd=value "
           "--timeout=value --jobs=value --retries=value")


def fault(argv):
    """What is wrong with the command line, or "". Checked before anything else, because a run
    started by mistake spends money: a bare word is refused too, being a forgotten `--only`."""
    why = lanes.option_fault(argv, OPTIONS)
    takes = [o.partition("=")[0] for o in OPTIONS.split() if "=" in o]
    stray = [a for i, a in enumerate(argv)
             if (a == "--" or not a.startswith("-")) and (i == 0 or argv[i - 1] not in takes)]
    return why or ("unexpected argument `%s`" % stray[0] if stray else "")


def main():
    argv = sys.argv[1:]
    why = fault(argv)
    if why:
        return lanes.usage("remeasure.py", __doc__, why)
    if "--selftest" in argv:
        return selftest()
    if "--check" in argv:
        return check(ROOT)

    def opt(name, default, cast):
        if name in argv:
            return cast(argv[argv.index(name) + 1])
        return default

    only = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--only"]

    root = opt("--root", ROOT, str)
    installed = None
    try:
        installed = load("check-priced-models").installed_claude_version()
    except Exception:
        pass
    out = tempfile.mkdtemp(prefix="remeasure-")
    return remeasure(root, installed, opt("--max-usd", DEFAULT_MAX_USD, float),
                     opt("--probe-usd", DEFAULT_PROBE_USD, float), opt("--timeout", DEFAULT_TIMEOUT, int),
                     opt("--jobs", 3, int), "--dry-run" in argv, out, print,
                     opt("--retries", 1, int), only)


if __name__ == "__main__":
    sys.exit(main())
