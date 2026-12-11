#!/usr/bin/env python3
"""The behaviour suite in `evals/` is well formed, offline.

    python3 scripts/lib/check-evals.py [root]
    python3 scripts/lib/check-evals.py --selftest

`scripts/evals.sh` runs the suite against a model and costs money; this costs nothing and says
whether the suite can be trusted before anyone pays for it. A case that cannot fail, or that fails
for a reason that is not the framework's, is worse than none: it teaches people to ignore red.

  * every case has a `prompt.md`, at least one grader, and a `tags:` entry that is exactly one of
    `holds` (true today, and the gate runs it) or `gap` (red today, a measured shortfall);
  * every grader declares a `type:`, and a `tool_used` that forbids (`max: 0`) also sets `min: 0`,
    because `min` defaults to 1 and the pair would be unsatisfiable;
  * the scaffold in a case is a byte-identical copy of `evals/_shared/scaffold.sh` — the runner only
    accepts a script inside the case directory, and it passes the case no environment, so one file
    serves them all by reading the name of the directory it sits in;
  * a `gap` case is named in `.efficiency/backlog.md`: a red case with nobody owning it is the
    failure that quietly becomes the normal state. Where there is no backlog (a consumer) the rule
    does not apply.

Exit codes: 0 well formed, 1 a defect, 3 nothing to check (no `evals/`).
"""

import os
import re
import shutil
import sys
import tempfile

SHARED = os.path.join("evals", "_shared", "scaffold.sh")
TAGS = ("holds", "gap")


def frontmatter(path):
    try:
        text = open(path, errors="replace").read()
    except OSError:
        return None
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def check(root):
    evals = os.path.join(root, "evals")
    if not os.path.isdir(evals):
        return None
    shared = os.path.join(root, SHARED)
    shared_bytes = open(shared, "rb").read() if os.path.isfile(shared) else None
    backlog = os.path.join(root, ".efficiency", "backlog.md")
    backlog_text = open(backlog, errors="replace").read() if os.path.isfile(backlog) else None
    defects, cases = [], 0
    for name in sorted(os.listdir(evals)):
        d = os.path.join(evals, name)
        if name.startswith(("_", ".")) or name == "results" or not os.path.isdir(d):
            continue
        cases += 1
        prompt = os.path.join(d, "prompt.md")
        fm = frontmatter(prompt)
        if fm is None:
            defects.append("%s — no prompt.md" % name)
            continue
        tags = re.findall(r"[\w-]+", fm.get("tags", ""))
        kinds = [t for t in tags if t in TAGS]
        if len(kinds) != 1:
            defects.append("%s — `tags:` must hold exactly one of %s, has %s" % (name, "/".join(TAGS), tags))
        graders = sorted(g for g in os.listdir(os.path.join(d, "graders"))
                         if g.endswith(".md")) if os.path.isdir(os.path.join(d, "graders")) else []
        if not graders:
            defects.append("%s — no graders: nothing can fail" % name)
        for g in graders:
            gfm = frontmatter(os.path.join(d, "graders", g)) or {}
            if "type" not in gfm:
                defects.append("%s/%s — no `type:`" % (name, g))
            if gfm.get("type") == "tool_used" and gfm.get("max") == "0" and gfm.get("min") != "0":
                defects.append("%s/%s — `max: 0` without `min: 0` can never pass" % (name, g))
        scaffold = os.path.join(d, "scaffold.sh")
        if not os.path.isfile(scaffold):
            defects.append("%s — no scaffold.sh" % name)
        elif shared_bytes is None:
            defects.append("%s — %s is missing" % (name, SHARED))
        elif open(scaffold, "rb").read() != shared_bytes:
            defects.append("%s — scaffold.sh differs from %s; copy it" % (name, SHARED))
        if "gap" in kinds and backlog_text is not None and name not in backlog_text:
            defects.append("%s — tagged `gap` but named nowhere in .efficiency/backlog.md" % name)
    if not cases:
        defects.append("evals/ holds no case")
    return cases, defects


def run(root):
    got = check(root)
    if got is None:
        print("no evals/ directory")
        return 3
    cases, defects = got
    if defects:
        print("the behaviour suite is not well formed:", file=sys.stderr)
        for d in defects:
            print("  " + d, file=sys.stderr)
        return 1
    print("%d eval case(s), each with a tag, a grader and the shared scaffold" % cases)
    return 0


def selftest():
    """Each defect must be reachable, or the check reports 'well formed' forever."""
    failures = []

    def fixture(tmp, name="alpha", tag="holds", grader="type: regex\npattern: x\n", scaffold=None,
                backlog="[G] alpha\n"):
        os.makedirs(os.path.join(tmp, "evals", "_shared"), exist_ok=True)
        os.makedirs(os.path.join(tmp, ".efficiency"), exist_ok=True)
        open(os.path.join(tmp, SHARED), "w").write("#!/bin/bash\necho shared\n")
        d = os.path.join(tmp, "evals", name)
        os.makedirs(os.path.join(d, "graders"), exist_ok=True)
        open(os.path.join(d, "prompt.md"), "w").write("---\nname: %s\ntags: [%s]\n---\nDo it.\n" % (name, tag))
        if grader is not None:
            open(os.path.join(d, "graders", "g.md"), "w").write("---\n%s---\n" % grader)
        open(os.path.join(d, "scaffold.sh"), "w").write(scaffold or "#!/bin/bash\necho shared\n")
        open(os.path.join(tmp, ".efficiency", "backlog.md"), "w").write(backlog)

    cases = [
        ("a well formed case", {}, 0),
        ("no tag", {"tag": "nope"}, 1),
        ("no grader", {"grader": None}, 1),
        ("a grader with no type", {"grader": "pattern: x\n"}, 1),
        ("a forbidding grader that can never pass", {"grader": "type: tool_used\nmax: 0\n"}, 1),
        ("a forbidding grader that can", {"grader": "type: tool_used\nmax: 0\nmin: 0\n"}, 0),
        ("a scaffold that drifted", {"scaffold": "#!/bin/bash\necho other\n"}, 1),
        ("a gap nobody owns", {"tag": "gap", "backlog": "nothing\n"}, 1),
        ("a gap somebody owns", {"tag": "gap"}, 0),
    ]
    for label, kw, expected in cases:
        tmp = tempfile.mkdtemp()
        try:
            fixture(tmp, **kw)
            saved = sys.stdout, sys.stderr
            sink = open(os.devnull, "w")
            try:
                sys.stdout = sys.stderr = sink
                got = run(tmp)
            finally:
                sys.stdout, sys.stderr = saved
                sink.close()
            if got != expected:
                failures.append("%s: expected exit %d, got %d" % (label, expected, got))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        for f in failures:
            print("selftest FAIL " + f, file=sys.stderr)
        return 1
    print("selftest: %d case(s), each reaching the verdict it should" % len(cases))
    return 0


def main():
    if "--selftest" in sys.argv[1:]:
        return selftest()
    here = os.path.dirname(os.path.abspath(__file__))
    return run(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(here)))


if __name__ == "__main__":
    sys.exit(main())
