#!/usr/bin/env python3
"""MUT-1 for Keelokit's own Python: mutation scores of the critical areas in .keelokit/critical.toml.

Run it through scripts/mutation.sh, which provides mutmut and coverage (uv). For each area:

1. copy the repo (tracked and untracked, not ignored files) to a scratch directory, so a mutant never
   lands in the real checkout and an interrupted run leaves nothing behind;
2. run every test of the area's `tests` once, each under coverage (subprocesses too: the tests run the
   guard and the doctor as `python3 .keelokit/bin/<file>` copies in temporary repos), and keep which tests
   reach which line of the area's `mutate` file — mutmut's baseline run, so it fails if a test fails;
3. let mutmut 2 mutate that file; before each mutant, the hook below picks the tests that reach its line
   (fail-fast). A mutant on a line no test reaches survives without running anything;
4. score = killed (timeouts and slow kills included) / tested mutants, printed per area, the run exits
   non-zero when one is below `mutation_break` or an area can't be measured.

A full run of the guard or the doctor is thousands of mutants of a suite that takes minutes, so
`--sample N` tests one mutant in N, chosen by a hash of the mutant itself (its line's text and its
index on the line): the same mutants each run while the code is the same, and a score that is an
estimate of the whole one. `--sample 1` tests them all.

    scripts/mutation.sh [--area NAME]... [--sample N] [--jobs N] [--report DIR]

An area in critical.toml names, besides `name`, `why` and `paths` (what the doctor checks):
  mutate = the copy the unit tests run (one file); the area's other paths are reported as the same
           bytes (covered by this score) or as not mutated
  tests  = the unit test files (tests/test_*.py) that run it
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_BREAK = 70  # the doctor's default too (load_critical)

# The hook mutmut imports from its working directory (the scratch copy): which tests a mutant runs.
HOOK = '''
import functools, hashlib, json, os, shlex, traceback

# parso, mutmut 2's parser, refuses a few constructs Python takes (an rf-string with `\\{`, `f(x := y)`). In
# recovery mode it still round-trips the file byte for byte; a mutant that then does not compile is skipped.
# Patched here, on import: mutmut imports this file in each of its processes, before it parses anything.
import mutmut, parso
mutmut.parse = lambda source, error_recovery=False: parso.parse(source, error_recovery=True)


@functools.cache
def load():
    with open(os.environ["MUTATION_MAP"]) as f:  # written by the baseline run, after mutmut imports this
        return json.load(f)


def note(kind, text):
    with open(os.path.join(os.path.dirname(os.environ["MUTATION_MAP"]), kind), "a") as f:
        f.write(text + "\\n")


def compiles(context):
    with open(context.filename) as f:
        source = f.read()
    mutant = mutmut.Context(source=source, mutation_id=context.mutation_id, filename=context.filename,
                            dict_synonyms=context.dict_synonyms, config=context.config)
    try:
        compile(mutmut.mutate(mutant)[0], context.filename, "exec")
        return True
    except SyntaxError:
        return False


def pre_mutation(context):
    try:
        choose(context)
    except Exception:  # never let mutmut's worker die (its main process would wait forever): count it, fail the area
        note("errors", traceback.format_exc())
        context.skip = True


def choose(context):
    MAP = load()
    line_no = context.current_line_index + 1
    line = context.current_source_line.strip()
    key = f"{line}\\0{context.mutation_id.index}".encode()
    if int(hashlib.sha256(key).hexdigest(), 16) % MAP["sample"]:
        context.skip = True
        return
    if not compiles(context):
        note("invalid", str(line_no))
        context.skip = True
        return
    stmt = str(MAP["stmt"].get(str(line_no), 0))
    tests = sorted(set(MAP["tests"].get(str(line_no), [])) | set(MAP["tests"].get(stmt, [])) | set(MAP["everywhere"]))
    if not tests:
        context.config.test_command = shlex.join([MAP["python"], "-c", "pass"])  # no test reaches it: it survives
        return
    # mutmut runs the command without a shell (shlex.split) and counts exit status 1, and only 1, as killed.
    context.config.test_command = shlex.join([MAP["python"], MAP["script"], "--jobs", str(MAP["jobs"]),
                                              "--run-tests", MAP["tests_dir"], *tests])
'''

KILLED = {"ok_killed", "bad_timeout", "ok_suspicious"}
SURVIVED = {"bad_survived"}


def die(msg: str) -> None:
    print(f"mutation: {msg}", file=sys.stderr)
    sys.exit(2)


def load_areas(root: Path) -> tuple[list[dict], int]:
    path = root / ".keelokit/critical.toml"
    if not path.exists():
        return [], DEFAULT_BREAK
    data = tomllib.loads(path.read_text())
    threshold = data.get("mutation_break", DEFAULT_BREAK)
    if not isinstance(threshold, int) or isinstance(threshold, bool) or not 0 <= threshold <= 100:
        die(".keelokit/critical.toml: mutation_break must be a whole percentage (0-100)")
    areas = []
    for a in data.get("area", []):
        name = a.get("name", "?")
        mutate, tests = a.get("mutate"), a.get("tests")
        if not isinstance(mutate, str) or not mutate.endswith(".py"):
            die(f"area '{name}': `mutate` names the Python file its unit tests run")
        if mutate not in a.get("paths", []):
            die(f"area '{name}': `mutate` ({mutate}) is not one of its paths")
        if not tests or not all(isinstance(t, str) and t.startswith("tests/test_") and t.endswith(".py") for t in tests):
            die(f"area '{name}': `tests` lists its unit test files (tests/test_*.py)")
        for p in [mutate, *tests]:
            if not (root / p).is_file():
                die(f"area '{name}': {p} does not exist")
        areas.append(a)
    return areas, threshold


def scratch_copy(root: Path, dest: Path) -> None:
    """The work tree as it is (tracked and untracked files, not ignored ones) and its history: some tests ask git."""
    if (root / ".git").is_dir():
        shutil.copytree(root / ".git", dest / ".git", symlinks=True)
    files = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard"], cwd=root,
                           capture_output=True, check=True).stdout.decode().split("\0")
    for f in filter(None, files):
        src = root / f
        if src.is_file() and not src.is_symlink():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / f)
        elif src.is_symlink():
            (dest / f).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(os.readlink(src), dest / f)


def statement_starts(source: str) -> dict[int, int]:
    """Each line → the first line of the innermost statement holding it (coverage reports those)."""
    starts: dict[int, tuple[int, int]] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.stmt):
            span = node.end_lineno - node.lineno
            for n in range(node.lineno, node.end_lineno + 1):
                if n not in starts or span < starts[n][1]:
                    starts[n] = (node.lineno, span)
    return {n: s for n, (s, _) in starts.items()}


def test_ids(work: Path, tests: list[str]) -> list[str]:
    mods = [Path(t).stem for t in tests]
    code = ("import sys, unittest\n"
            "def walk(s):\n"
            "    for t in s:\n"
            "        yield from (walk(t) if isinstance(t, unittest.TestSuite) else [t.id()])\n"
            "print('\\n'.join(walk(unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]))))\n")
    out = subprocess.run([sys.executable, "-c", code, *mods], cwd=work / "tests", capture_output=True, text=True)
    if out.returncode:
        die(f"could not list the tests of {', '.join(tests)}:\n{out.stderr}")
    return [i for i in out.stdout.split() if i and not i.startswith("unittest.loader")]


def build_map(work: Path, area: dict, sample: int, jobs: int) -> None:
    """mutmut's baseline: every test of the area under coverage; fails if one fails."""
    mutate = work / area["mutate"]
    others = {str((work / p).resolve()) for p in area["paths"] if p != area["mutate"]}
    cov = work / ".mutation/cov"
    cov.mkdir(parents=True, exist_ok=True)
    rc = work / ".mutation/coveragerc"
    rc.write_text(f"[run]\npatch = subprocess\nparallel = true\ninclude = */{mutate.name}\n")
    ids = test_ids(work, area["tests"])

    def one(i: int, tid: str) -> tuple[str, int, str]:
        env = {**os.environ, "COVERAGE_FILE": str(cov / f"t{i}")}
        run = subprocess.run([sys.executable, "-m", "coverage", "run", f"--rcfile={rc}", "-m", "unittest", "-q", tid],
                             cwd=work / "tests", env=env, capture_output=True, text=True)
        return tid, run.returncode, run.stderr[-2000:]

    def plain(tid: str) -> tuple[int, str]:
        run = subprocess.run([sys.executable, "-m", "unittest", "-q", tid], cwd=work / "tests", capture_output=True, text=True)
        return run.returncode, run.stderr[-2000:]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(lambda a: one(*a), enumerate(ids)))
    # A test that fails only under coverage (a child killed by a signal, whose handler coverage replaces) still
    # counts: its lines are unknown, so it runs for every mutant.
    everywhere, failed = [], []
    for tid, code, err in results:
        if code:
            again, err = plain(tid)
            (failed.append((tid, err)) if again else everywhere.append(tid))
    if failed:
        print("\n".join(f"{t}:\n{err}" for t, err in failed[:3]), file=sys.stderr)
        die(f"area '{area['name']}': {len(failed)} test(s) fail without any mutant")

    import coverage  # provided by scripts/mutation.sh
    lines: dict[int, set[str]] = {}
    suffix = f"/.keelokit/bin/{mutate.name}" if "/.keelokit/bin/" in area["mutate"] else None
    for i, tid in enumerate(ids):
        for f in cov.glob(f"t{i}.*"):
            data = coverage.CoverageData(basename=str(f))
            data.read()
            for measured in data.measured_files():
                real = str(Path(measured).resolve())
                if real in others or not (real == str(mutate.resolve()) or (suffix and real.endswith(suffix))):
                    continue
                for n in data.lines(measured) or []:
                    lines.setdefault(n, set()).add(tid)
    (work / ".mutation/map.json").write_text(json.dumps({
        "sample": sample, "jobs": jobs, "python": sys.executable, "script": str(Path(__file__).resolve()),
        "tests_dir": str(work / "tests"),
        "tests": {str(n): sorted(t) for n, t in lines.items()}, "everywhere": everywhere,
        "stmt": {str(n): s for n, s in statement_starts(mutate.read_text()).items()},
    }))


def run_tests(tests_dir: str, jobs: int, ids: list[str]) -> int:
    """One mutant's tests, fail-fast across `jobs` workers: 1 when one fails (mutmut's "killed"), else 0."""
    chunks = [ids[i::jobs] for i in range(min(jobs, len(ids)))]
    procs = [subprocess.Popen([sys.executable, "-m", "unittest", "-f", "-q", *chunk], cwd=tests_dir,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for chunk in chunks]
    failed = False
    try:
        while procs and not failed:
            for p in list(procs):
                if p.poll() is not None:
                    procs.remove(p)
                    failed = p.returncode != 0
            if procs and not failed:
                try:
                    procs[0].wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        for p in procs:
            p.kill()
            p.wait()
    return 1 if failed else 0


def counts(cache: Path) -> dict[str, int]:
    if not cache.exists():
        return {}
    with sqlite3.connect(cache) as db:
        return dict(db.execute("SELECT status, COUNT(*) FROM Mutant GROUP BY status").fetchall())


def score_of(c: dict[str, int]) -> tuple[int, int, float | None]:
    killed = sum(v for k, v in c.items() if k in KILLED)
    survived = sum(v for k, v in c.items() if k in SURVIVED)
    tested = killed + survived
    return killed, survived, (100.0 * killed / tested if tested else None)


def run_area(root: Path, area: dict, args: argparse.Namespace) -> float | None:
    work = Path(tempfile.mkdtemp(prefix=f"mutation-{area['name']}-"))
    try:
        scratch_copy(root, work)
        (work / "mutmut_config.py").write_text(HOOK)
        env = {**os.environ, "MUTATION_MAP": str(work / ".mutation/map.json")}
        me = Path(__file__).resolve()
        baseline = (f"{sys.executable} {me} --root {work} --build-map {area['name']}"
                    f" --sample {args.sample} --jobs {args.jobs}")
        run = subprocess.run([sys.executable, "-m", "mutmut", "run", "--paths-to-mutate", area["mutate"],
                              "--runner", baseline, "--tests-dir", "tests/", "--no-progress", "--simple-output"],
                             cwd=work, env=env, capture_output=not args.verbose, text=True)
        c = counts(work / ".mutmut-cache")
        if run.returncode and not c:
            print((run.stdout or "")[-3000:] + (run.stderr or "")[-3000:], file=sys.stderr)
            return None
        killed, survived, score = score_of(c)
        total = sum(c.values())
        notes = work / ".mutation"
        invalid = len((notes / "invalid").read_text().split()) if (notes / "invalid").exists() else 0
        if (notes / "errors").exists():
            print((notes / "errors").read_text()[-3000:], file=sys.stderr)
            print(f"{area['name']}: the mutant hook failed (above)", file=sys.stderr)
            return None
        if args.report:
            out = Path(args.report) / f"{area['name']}.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(work / ".mutmut-cache") as db:
                ids = [i for (i,) in db.execute("SELECT id FROM Mutant WHERE status = 'bad_survived' ORDER BY id")]
            shows = [subprocess.run([sys.executable, "-m", "mutmut", "show", str(i)], cwd=work, env=env,
                                    capture_output=True, text=True).stdout for i in ids]
            out.write_text(f"{area['name']}: {len(ids)} survivors (sample 1 in {args.sample})\n\n" + "\n".join(shows))
        print(f"{area['name']}: {'n/a' if score is None else f'{score:.1f}%'} — {killed} killed, {survived} survived, "
              f"{killed + survived} of {total} mutants of {area['mutate']} tested (sample 1 in {args.sample}"
              + (f"; {invalid} sampled did not compile, not counted" if invalid else "") + ")")
        for p in area["paths"]:
            if p == area["mutate"]:
                continue
            same = (root / p).is_file() and (root / p).read_bytes() == (root / area["mutate"]).read_bytes()
            print(f"  {p}: " + ("same bytes as the mutated copy" if same else
                                "differs from the mutated copy; no unit test runs it, so it is not mutated"))
        return score
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(prog="scripts/mutation.sh", description=__doc__.split("\n\n")[0])
    ap.add_argument("--area", action="append", help="only this area (repeatable)")
    ap.add_argument("--sample", type=int, default=1, help="test one mutant in N (default 1: all)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2, help="parallel tests while mapping coverage")
    ap.add_argument("--report", help="write each area's survivors to DIR/<area>.txt")
    ap.add_argument("--verbose", action="store_true", help="show mutmut's own output")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    ap.add_argument("--build-map", help=argparse.SUPPRESS)
    ap.add_argument("--run-tests", nargs="+", help=argparse.SUPPRESS)
    args = ap.parse_args()
    # mutmut starts the tests with SIGINT ignored, which every child would inherit: a test that interrupts a hook
    # would then see it carry on. Python's own handler instead, reset to the default in each child.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    if args.run_tests:
        return run_tests(args.run_tests[0], args.jobs, args.run_tests[1:])
    if args.sample < 1 or args.jobs < 1:
        die("--sample and --jobs are whole numbers from 1")
    root = Path(args.root or subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                                            text=True, check=True).stdout.strip())
    areas, threshold = load_areas(root)
    if args.build_map:
        build_map(root, next(a for a in areas if a["name"] == args.build_map), args.sample, args.jobs)
        return 0
    if args.area:
        if unknown := set(args.area) - {a["name"] for a in areas}:
            die(f"no critical area named {', '.join(sorted(unknown))} in .keelokit/critical.toml")
        areas = [a for a in areas if a["name"] in args.area]
    if not areas:
        print("No critical area to mutate (.keelokit/critical.toml).")
        return 0
    status = 0
    for area in areas:
        print(f"▶ Mutating {area['name']} ({area['mutate']}; break under {threshold}%)", flush=True)
        score = run_area(root, area, args)
        if score is None:
            print(f"{area['name']}: FAILED — no score (see above)")
            status = 1
        elif score < threshold:
            print(f"{area['name']}: BELOW mutation_break ({score:.1f}% < {threshold}%)")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
