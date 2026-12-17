#!/usr/bin/env python3
"""Every hook selftest, in one pool of processes.

    python3 scripts/lib/selftests.py             all the suites, one line each
    python3 scripts/lib/selftests.py lanes ship  only these
    python3 scripts/lib/selftests.py --slowest   and the cases that took longest
    python3 scripts/lib/selftests.py --selftest

EFFICIENCY_SELFTEST_JOBS sets how many cases run at once (default: one per core).

Run one after the other the suites took six minutes, half of it spent waiting for a process to end
or a timeout to pass, on a machine with idle cores. Their cases are independent (each builds its
own throwaway project), so they all go into one pool: a case is a forked child, which also keeps
what it does to `os.environ` away from the others.

A case that fails in the pool is run again alone, after it: some measure time, and a loaded machine
is not the defect they look for. Alone is how every case ran before the pool, so this accepts
nothing that was not accepted then. It is said on the suite's line, never hidden. A case that fails
both times is red.
"""

import importlib
import json
import os
import shutil
import signal
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOKS = os.path.join(ROOT, "hooks")

# What the gate calls it, and the module that holds its cases.
SUITES = [("autopilot", "selftest"), ("keep-awake", "selftest_keep_awake"), ("ship", "selftest_ship"),
          ("lanes", "selftest_lanes"), ("integration queue", "selftest_integrate"),
          ("activity", "selftest_activity")]

# The order cases start in: the suites whose cases run longest first, so the last minute of the
# pool is not one slow case begun last. Their lines are printed in SUITES' order.
START = ["integration queue", "activity", "lanes", "autopilot", "ship", "keep-awake"]

# No case comes near this. One that does is hung, and a hung case is a red one, not a hung gate.
CASE_TIMEOUT = 180


def workers():
    """One per core. Twice that was measured slower (190s against 109s): a case spawns processes,
    and past the cores they only queue for the scheduler."""
    try:
        return max(1, int(os.environ["EFFICIENCY_SELFTEST_JOBS"]))
    except (KeyError, ValueError):
        return os.cpu_count() or 4


def normal(result):
    """(ok, name, detail): two suites keep the name first, the others the verdict."""
    a, b, detail = result
    return (a, b, str(detail)) if isinstance(a, bool) else (bool(b), a, str(detail))


def child(module, fn, out):
    """Run one case and leave its results in `out`. Never returns."""
    os.setpgid(0, 0)
    try:
        sink = os.open(out + ".log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.dup2(sink, 1)
        os.dup2(sink, 2)
        del module.RESULTS[:]
        try:
            fn()
        except Exception as exc:   # a crashing case is a failing case, named
            module.RESULTS.append((False, getattr(fn, "__name__", "case"), "raised %r" % exc))
        with open(out + ".tmp", "w") as fh:
            json.dump([normal(r) for r in module.RESULTS], fh)
        os.rename(out + ".tmp", out)
    finally:
        os._exit(0)


def pool(jobs, size, timeout=CASE_TIMEOUT):
    """{key: (results, seconds)} of `jobs`, [(key, module, case)], at most `size` at a time."""
    work, done, live = tempfile.mkdtemp(prefix="efficiency-selftests-"), {}, {}
    queue = list(enumerate(jobs))
    try:
        while queue or live:
            while queue and len(live) < size:
                n, (key, module, fn) = queue.pop(0)
                out = os.path.join(work, "%d" % n)   # its own file: a shared one hands a case another's results
                pid = os.fork()
                if pid == 0:
                    child(module, fn, out)
                live[pid] = (key, out, time.time())
            for pid in list(live):
                key, out, began = live[pid]
                ended = os.waitpid(pid, os.WNOHANG)[0]
                late = not ended and time.time() - began > timeout
                if late:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                if ended or late:
                    del live[pid]
                    try:
                        with open(out) as fh:
                            results = [tuple(r) for r in json.load(fh)]
                    except (OSError, ValueError):
                        results = [(False, "the case left no result",
                                    "still running after %ds" % timeout if late else "its process died")]
                    done[key] = (results, time.time() - began)
            time.sleep(0.01)
    finally:
        for pid in live:
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass
        shutil.rmtree(work, ignore_errors=True)
    return done


def red(results):
    return [r for r in results if not r[0]]


def verdicts(jobs, size, timeout=CASE_TIMEOUT):
    """(what `pool` returns, the keys that held only alone)."""
    done = pool(jobs, size, timeout)
    alone = []
    for job in jobs:
        if red(done[job[0]][0]):
            again = pool([job], 1, timeout)[job[0]]
            if not red(again[0]):
                alone.append(job[0])
            done[job[0]] = again
    return done, alone


def selftest():
    """The runner turns every kind of bad case red, and says which held only alone."""
    import types
    side = tempfile.mkdtemp(prefix="efficiency-selftests-own-")
    flaky = os.path.join(side, "seen")

    def suite(*fns):
        m = types.ModuleType("fake")
        m.RESULTS, m.CASES = [], []
        for fn in fns:
            def case(fn=fn):
                m.RESULTS.append(fn())
            case.__name__ = fn.__name__
            m.CASES.append(case)
        return m

    def passes():
        return ("passes", True, "")

    def fails():
        return (False, "fails", "it said no")

    def crashes():
        raise ValueError("boom")

    def hangs():
        time.sleep(30)

    def dies():
        os._exit(3)

    def leaks():
        os.environ["EFFICIENCY_SELFTESTS_LEAK"] = "1"
        return ("leaks", True, "")

    def sees_no_leak():
        return ("sees no leak", "EFFICIENCY_SELFTESTS_LEAK" not in os.environ, "")

    def flaky_case():
        if os.path.exists(flaky):
            return ("flaky", True, "")
        open(flaky, "w").close()
        return ("flaky", False, "only the first time")

    def named(i):
        def fn():
            time.sleep(0.01 * (i % 5))
            return ("case %d" % i, True, "")
        fn.__name__ = "named_%d" % i
        return fn

    m = suite(passes, fails, crashes, hangs, dies, leaks, sees_no_leak, flaky_case)
    jobs = [(i, m, fn) for i, fn in enumerate(m.CASES)]
    many = suite(*[named(i) for i in range(40)])
    try:
        began = time.time()
        done, alone = verdicts(jobs, 1, timeout=1)
        took = time.time() - began
        side_by_side = pool([(i, many, fn) for i, fn in enumerate(many.CASES)], 8)
    finally:
        shutil.rmtree(side, ignore_errors=True)
    checks = [
        ("a passing case is green", not red(done[0][0])),
        ("a failing case is red, both times", red(done[1][0]) and 1 not in alone),
        ("a case that raises is red and named", red(done[2][0]) and "boom" in done[2][0][0][2]),
        ("a hung case is stopped and red", red(done[3][0]) and "still running" in done[3][0][0][2]),
        ("a hung case does not hang the run", took < 15),
        ("a case whose process dies is red", red(done[4][0]) and "died" in done[4][0][0][2]),
        ("what one case does to os.environ, the next never sees", not red(done[6][0])
         and "EFFICIENCY_SELFTESTS_LEAK" not in os.environ),
        ("a case that held only alone is green, and said", not red(done[7][0]) and alone == [7]),
        ("cases side by side each get their own results, not another's",
         all(side_by_side[i][0] == [(True, "case %d" % i, "")] for i in range(40))),
    ]
    bad = [name for name, ok in checks if not ok]
    for name in bad:
        print("FAIL " + name)
    print("selftest: %d case(s) — red, raising, hung and dead cases are red, a case is alone, "
          "a retry alone is said" % len(checks) if not bad else "%d of %d failed" % (len(bad), len(checks)))
    return 1 if bad else 0


def main(argv):
    names = [a for a in argv if not a.startswith("--")]
    unknown = [n for n in names if n not in dict(SUITES)]
    if unknown:
        print("no such suite: %s (they are: %s)" % (", ".join(unknown), ", ".join(dict(SUITES))))
        return 2
    if "--selftest" in argv:
        return selftest()
    sys.path.insert(0, HOOKS)
    jobs, module = [], dict(SUITES)
    for name in START:
        if not names or name in names:
            m = importlib.import_module(module[name])
            jobs += [((name, i), m, fn) for i, fn in enumerate(m.CASES)]
    began = time.time()
    done, alone = verdicts(jobs, workers())
    failed = False
    for name, _ in SUITES:
        mine = [k for k in done if k[0] == name]
        if not mine:
            continue
        results = [r for k in sorted(mine) for r in done[k][0]]
        bad = red(results)
        failed = failed or bool(bad)
        again = [done[k][0][0][1] for k in alone if k[0] == name and done[k][0]]
        print("%s %s selftest: %d checks, %d failed%s" % (
            "FAIL" if bad else "ok  ", name, len(results), len(bad),
            "; held only when run alone: %s" % "; ".join(again) if again else ""))
        for _, what, detail in bad:
            print("       %s\n         %s" % (what, detail[:3000].replace("\n", "\n         ")))
    if "--slowest" in argv:
        print("%d cases in %.1fs, %d at a time" % (len(jobs), time.time() - began, workers()))
        for key in sorted(done, key=lambda k: -done[k][1])[:25]:
            first = done[key][0][0][1] if done[key][0] else "?"
            print("  %5.1fs  %s: %s" % (done[key][1], key[0], first[:110]))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
