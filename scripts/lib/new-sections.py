#!/usr/bin/env python3
"""Pending measurement sections, numbered at integration instead of on the branch.

Usage, from the repository root:
    python3 scripts/lib/new-sections.py apply      # number the pending sections, rewrite references
    python3 scripts/lib/new-sections.py check      # every reference resolves, every file is well formed
    python3 scripts/lib/new-sections.py --selftest

Why: a branch that records a measurement used to take the next section number of
docs/verified-platform-behaviour.md, so two parallel branches always collided on it. A branch
now writes its section as a file of its own and refers to it by a slug; the integration queue
runs `apply` under its lock, which is the one place numbers are handed out.

The pending-file format (the only definition of it):

    changes/sections/NEW-<slug>.md      <slug> is lowercase words joined by hyphens
        Added: **<date>** · Claude Code **<version>** — § NEW-<slug>, <what it measured>.
        <blank line>
        ## NEW-<slug>. <Title>
        <body, containing exactly one `Verified:` line in the document's own format>

References anywhere in a tracked text file are written as the section sign, a space, `NEW-` and
the slug. `apply` numbers the files in filename order from the highest numbered section plus one,
inserts each section before the `## Re-running these measurements` heading, appends its `Added:`
line after the last one in the document's header, rewrites every reference to the number,
and deletes the pending files. Everything is computed in memory first; on any error nothing is
written and the exit status is 1.

The `Verified:` and heading grammars are not redefined here: they are loaded from
scripts/lib/check-measurement-age.py, which is what audits the result.
"""

import datetime
import glob
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
PENDING_DIR = "changes/sections"
DOC = "docs/verified-platform-behaviour.md"
TAIL = "## Re-running these measurements"

S = "\u00a7 NE" + "W-"  # the reference prefix, built so this file holds no reference of its own
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
REF = re.compile(r"§ NEW-(%s)" % SLUG)
FILE = re.compile(r"^NEW-(%s)\.md$" % SLUG)
HEADING = re.compile(r"^## NEW-(%s)\.\s*(\S.*)$" % SLUG, re.M)


def _age_module():
    spec = importlib.util.spec_from_file_location(
        "check_measurement_age", os.path.join(HERE, "check-measurement-age.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


AGE = _age_module()
PROVENANCE, SECTION = AGE.PROVENANCE, AGE.SECTION


class Refused(Exception):
    pass


def pending_files(root):
    return sorted(glob.glob(os.path.join(root, PENDING_DIR, "NEW-*.md")))


def tracked_text(root):
    """Every tracked file that decodes as text, plus the pending files, as {relpath: text}."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True)
    if out.returncode != 0:
        raise Refused("git ls-files failed: %s" % out.stderr.decode(errors="replace").strip())
    names = {n for n in out.stdout.decode().split("\0") if n}
    names |= {os.path.relpath(p, root) for p in pending_files(root)}
    files = {}
    for name in sorted(names):
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                files[name] = fh.read()
        except UnicodeDecodeError:
            continue
    return files


def lineno(text, pos):
    return text.count("\n", 0, pos) + 1


def problems(root, files):
    """Defects as 'file:line: message' strings."""
    bad = []
    slugs = set()
    for name, text in files.items():
        m = FILE.match(os.path.basename(name))
        if os.path.dirname(name) != PENDING_DIR or not m:
            continue
        slug = m.group(1)
        slugs.add(slug)
        lines = text.split("\n")
        first = next((i for i, l in enumerate(lines) if l.strip()), None)
        if first is None or not lines[first].startswith("Added: "):
            bad.append("%s:%d: the first line must be `Added: …`" % (name, (first or 0) + 1))
            continue
        heads = list(HEADING.finditer(text))
        if len(heads) != 1 or heads[0].group(1) != slug:
            bad.append("%s:1: needs exactly one `## NEW-%s. Title` heading" % (name, slug))
            continue
        body = text[heads[0].end():]
        found = PROVENANCE.findall(body)
        if len(found) != 1:
            bad.append("%s:%d: %s" % (name, lineno(text, heads[0].start()),
                                      "no valid `Verified:` line" if not found
                                      else "%d `Verified:` lines, expected one" % len(found)))
            continue
        try:
            datetime.date.fromisoformat(found[0][0])
        except ValueError:
            bad.append("%s:%d: `%s` is not a date" % (name, lineno(text, heads[0].start()), found[0][0]))
    for name, text in files.items():
        for m in REF.finditer(text):
            if m.group(1) not in slugs:
                bad.append("%s:%d: § NEW-%s has no pending file %s/NEW-%s.md"
                           % (name, lineno(text, m.start()), m.group(1), PENDING_DIR, m.group(1)))
    return bad


def plan(root):
    """The whole result in memory: ({relpath: new text}, [relpaths to delete])."""
    files = tracked_text(root)
    bad = problems(root, files)
    if bad:
        raise Refused("\n".join(bad))
    pend = sorted(n for n in files if os.path.dirname(n) == PENDING_DIR and FILE.match(os.path.basename(n)))
    if not pend:
        return {}, []
    if DOC not in files:
        raise Refused("%s: cannot read the measurements document" % DOC)
    doc = files[DOC]
    nums = [int(m.group(1)) for m in SECTION.finditer(doc)]
    if not nums:
        raise Refused("%s:1: no numbered section found" % DOC)
    number = {}
    for i, name in enumerate(pend):
        number[FILE.match(os.path.basename(name)).group(1)] = max(nums) + 1 + i

    def rewrite(text):
        text = REF.sub(lambda m: "§ %d" % number[m.group(1)], text)
        return HEADING.sub(lambda m: "## %d. %s" % (number[m.group(1)], m.group(2)), text)

    out = {n: rewrite(t) for n, t in files.items() if n not in pend and rewrite(t) != t}
    doc = out.get(DOC, doc)

    tail = doc.find("\n" + TAIL)
    if tail < 0:
        raise Refused("%s:1: no `%s` heading to insert before" % (DOC, TAIL))
    added, sections = [], []
    for name in pend:
        text = rewrite(files[name])
        head = re.search(r"^## \d+\. ", text, re.M)
        added.append(text[:head.start()].strip())
        sections.append(text[head.start():].strip())
    doc = doc[:tail + 1] + "".join(s + "\n\n" for s in sections) + doc[tail + 1:]

    # The last `Added:` line of the header, with the lines it wraps onto.
    first_section = SECTION.search(doc)
    lines = doc[:first_section.start()].split("\n")
    last = max((i for i, l in enumerate(lines) if l.startswith("Added: ")), default=None)
    if last is None:
        raise Refused("%s:1: no `Added:` line in the header to append to" % DOC)
    end = last + 1
    while end < len(lines) and lines[end].strip():
        end += 1
    start = sum(len(l) + 1 for l in lines[:end])
    doc = doc[:start] + "".join(a + "\n" for a in added) + doc[start:]
    out[DOC] = doc
    return out, pend


def apply(root):
    out, gone = plan(root)
    staged = []
    for name, text in out.items():
        path = os.path.join(root, name)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".new-sections-")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        shutil_mode(path, tmp)
        staged.append((tmp, path))
    for tmp, path in staged:
        os.replace(tmp, path)
    for name in gone:
        os.remove(os.path.join(root, name))
    return len(gone)


def shutil_mode(src, dst):
    os.chmod(dst, os.stat(src).st_mode & 0o7777)


def run(argv, root="."):
    cmd = argv[0] if argv else ""
    try:
        if cmd == "check":
            bad = problems(root, tracked_text(root))
            if bad:
                print("\n".join(bad), file=sys.stderr)
                return 1
            print("pending sections ok (%d)" % len(pending_files(root)))
            return 0
        if cmd == "apply":
            n = apply(root)
            print("numbered %d pending section(s)" % n)
            return 0
    except Refused as e:
        print(str(e), file=sys.stderr)
        return 1
    except OSError as e:
        print("new-sections: %s" % e, file=sys.stderr)
        return 1
    print(__doc__.split("\n\n")[0] + "\n" + "Usage: apply | check | --selftest", file=sys.stderr)
    return 2


# ---------------------------------------------------------------- selftest

def _doc(top):
    probes = "`scripts/probes/y.sh`"
    sec = lambda n: ("## %d. Old %d\n\nBody.\n\nVerified: 2026-12-01 · Claude Code 2.1.346 · %s\n\n" % (n, n, probes))
    return ("# Verified platform behaviour\n\nFirst measured: **2026-09-05**\n"
            "Added: **2026-12-10** · Claude Code **2.1.341** — § %d, wrapped\n  onto a second line.\n"
            "Added: **2026-12-11** · Claude Code **2.1.341** — § %d, latest.\n\nIntro.\n\n---\n\n"
            % (top - 1, top)
            + "".join(sec(n) for n in range(top - 1, top + 1))
            + TAIL + "\n\nEvery numbered section ends with a Verified line.\n")


def _pending(slug, verified=True):
    ver = "Verified: 2026-12-12 · Claude Code 2.1.346 · `scripts/probes/y.sh`\n" if verified else ""
    return ("Added: **2026-12-12** · Claude Code **2.1.346** — %s%s, about %s.\n\n"
            "## NEW-%s. Title of %s\n\nSee %s%s for itself.\n\n%s" % (S, slug, slug, slug, slug, S, slug, ver))


def _repo(tmp, top=47, pendings=(("alpha", True), ("beta", True)), refs=True):
    def put(rel, text, mode=None):
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)
    sh = lambda *a: subprocess.run(a, cwd=tmp, check=True, capture_output=True)
    sh("git", "init", "-q")
    put(DOC, _doc(top))
    put("scripts/probes/y.sh", "#!/bin/sh\n")
    for slug, ok in pendings:
        put("%s/NEW-%s.md" % (PENDING_DIR, slug), _pending(slug, ok))
    if refs:
        put("hooks/x.py", "# see " + S + "alpha and " + S + "beta.\n")
        put("changes/foo.md", "- measured in " + S + "beta\n")
        put("scripts/probes/y.sh", "#!/bin/sh\n# " + S + "alpha\n")
    put("bin.dat", "")
    with open(os.path.join(tmp, "bin.dat"), "wb") as fh:
        fh.write(b"\xff\xfe" + (S + "alpha").encode())
    sh("git", "add", "-A")
    return tmp


def _hash(tmp):
    h = hashlib.sha256()
    for d, dirs, names in os.walk(tmp):
        dirs[:] = [x for x in dirs if x != ".git"]
        for n in sorted(names):
            p = os.path.join(d, n)
            h.update(os.path.relpath(p, tmp).encode())
            h.update(open(p, "rb").read())
    return h.hexdigest()


def _cli(tmp, *argv):
    return subprocess.run([sys.executable, os.path.join(HERE, "new-sections.py")] + list(argv),
                          cwd=tmp, capture_output=True, text=True)


def selftest():
    failed = []

    def ok(cond, what):
        print(("ok   " if cond else "FAIL ") + what)
        if not cond:
            failed.append(what)

    def tracked_has_new(tmp):
        for name in subprocess.run(["git", "ls-files"], cwd=tmp, capture_output=True,
                                   text=True).stdout.split():
            try:
                if "NEW-" in open(os.path.join(tmp, name), encoding="utf-8").read():
                    return True
            except (UnicodeDecodeError, OSError):
                pass
        return False

    with tempfile.TemporaryDirectory() as tmp:
        _repo(tmp)
        before = AGE.audit(tmp, None)
        r = _cli(tmp, "check")
        ok(r.returncode == 0, "check passes on a well-formed tree: %s" % r.stderr.strip())
        r = _cli(tmp, "apply")
        ok(r.returncode == 0, "apply succeeds: %s" % r.stderr.strip())
        doc = open(os.path.join(tmp, DOC)).read()
        ok("## 48. Title of alpha" in doc and "## 49. Title of beta" in doc,
           "the two sections are numbered 48 and 49")
        ok(doc.index("## 49.") < doc.index(TAIL), "sections land before the closing heading")
        ok("— § 48, about alpha." in doc and "— § 49, about beta." in doc, "Added lines carry the numbers")
        ok(doc.index("— § 47, latest.") < doc.index("— § 48,") < doc.index("Intro."),
           "Added lines follow the last existing one")
        ok(doc.index("See § 48 for itself.") > doc.index("## 48."), "references inside a section follow")
        ok("§ 48 and § 49" in open(os.path.join(tmp, "hooks/x.py")).read(), "hooks/x.py reference follows")
        ok("§ 49" in open(os.path.join(tmp, "changes/foo.md")).read(), "changes/foo.md reference follows")
        ok("§ 48" in open(os.path.join(tmp, "scripts/probes/y.sh")).read(), "probes/y.sh reference follows")
        ok(not tracked_has_new(tmp) and not pending_files(tmp), "no NEW- remains and the pending files are gone")
        after = AGE.audit(tmp, None)
        ok(before and after and after[0] == before[0] + 2 and not after[1],
           "check-measurement-age counts 2 more sections and finds no defect: %s" % (after and after[1]))
        ok(b"\xff\xfe" in open(os.path.join(tmp, "bin.dat"), "rb").read(), "a binary file is left alone")
        h = _hash(tmp)
        r = _cli(tmp, "apply")
        ok(r.returncode == 0 and _hash(tmp) == h, "no pending files: exit 0, no change (idempotent)")
        ok(_cli(tmp, "check").returncode == 0, "check passes afterwards")

    with tempfile.TemporaryDirectory() as tmp:
        _repo(tmp, pendings=(("alpha", True),))  # beta is referenced and has no file
        h = _hash(tmp)
        for cmd in ("apply", "check"):
            r = _cli(tmp, cmd)
            ok(r.returncode == 1 and "hooks/x.py:1:" in r.stderr and "NEW-beta" in r.stderr,
               "%s: a reference with no pending file exits 1 naming file:line" % cmd)
        ok(_hash(tmp) == h, "the tree is unchanged after the refusal")

    with tempfile.TemporaryDirectory() as tmp:
        _repo(tmp, pendings=(("alpha", True), ("beta", False)))
        h = _hash(tmp)
        r = _cli(tmp, "apply")
        ok(r.returncode == 1 and "NEW-beta.md:" in r.stderr and "Verified" in r.stderr,
           "a pending file without a Verified line exits 1 naming file:line")
        ok(_hash(tmp) == h, "the tree is unchanged after that refusal")

    with tempfile.TemporaryDirectory() as tmp:
        _repo(tmp, pendings=(), refs=False)
        h = _hash(tmp)
        r = _cli(tmp, "apply")
        ok(r.returncode == 0 and _hash(tmp) == h, "an empty queue changes nothing")

    print("%d failure(s)" % len(failed) if failed else "all ok")
    return 1 if failed else 0


def main():
    if "--selftest" in sys.argv[1:]:
        return selftest()
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
