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
an area's `sample = N` (or `--sample N`, for every area) tests one mutant in N, chosen by a hash of the mutant itself (its line's code, comments
left out, and its index on the line): the same mutants each run while the code is the same, and a score
that is an estimate of the whole one, printed with its 95% interval. `--sample 1` tests them all; an area with fewer than `--min-tested`
mutants tested (default 30) has no score. Nothing of an earlier run (a `.mutmut-cache`) is reused.

    scripts/mutation.sh [--area NAME]... [--sample N] [--min-tested N] [--jobs N] [--report DIR]

An area in critical.toml names, besides `name`, `why` and `paths` (what the doctor checks):
  mutate = the copy the unit tests run (one file); the area's other paths are reported as the same
           bytes (covered by this score) or as not mutated
  tests  = the unit test files (tests/test_*.py) that run it
  sample = test one mutant in N (default 1): dense enough that the interval's low end clears mutation_break
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEFAULT_BREAK = 70  # the doctor's default too (load_critical)

# The hook mutmut imports from its working directory (the scratch copy): which tests a mutant runs.
HOOK = '''
import functools, hashlib, io, json, os, shlex, tokenize, traceback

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


def code_of(line):
    """The line's tokens without its comment, so a comment edit moves no mutant in or out of the sample (ESC-432)."""
    kept = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(line.strip() + "\\n").readline):
            if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.ENDMARKER):
                kept.append(t.string)
    except (tokenize.TokenError, SyntaxError):  # a line inside a bracket or a string: the tokens read so far
        pass
    return " ".join(kept) or line.strip()


_seen = {}


def occurrence(context, line):
    """How many lines before this one have the same code: the copies of a repeated line (guard.py's `return None`
    ×31) are then sampled one by one, never all in or all out together, as the interval assumes (ESC-469)."""
    source = context.source
    if source not in _seen:
        _seen.clear()
        _seen[source] = [code_of(s) for s in context.source_by_line_number]
    return _seen[source][:context.current_line_index].count(line)


def choose(context):
    MAP = load()
    line_no = context.current_line_index + 1
    line = code_of(context.current_source_line)
    nth = occurrence(context, line)
    key = (f"{line}\\0{nth}\\0{context.mutation_id.index}" if nth else f"{line}\\0{context.mutation_id.index}").encode()
    digest = int(hashlib.sha256(key).hexdigest(), 16)
    shard, shards = MAP["shard"]
    # One mutant in `sample`, by the hash; among those, shard i of N takes the ones whose next digits say i: the
    # shards partition the sample exactly, and the checkout chooses neither.
    if digest % MAP["sample"] or (digest // MAP["sample"]) % shards != shard - 1:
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
    context.config.test_command = shlex.join([MAP["python"], "-I", MAP["script"], "--jobs", str(MAP["jobs"]),
                                              "--deadline", str(MAP["deadline"]), "--run-tests", MAP["tests_dir"], *tests])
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
    areas, names = [], set()
    for a in data.get("area", []):
        name = a.get("name")
        # --build-map finds its area by name: a second area of a name was scored from the first one's map (ESC-474).
        if not isinstance(name, str) or not name:
            die(".keelokit/critical.toml: every area has a `name`")
        if name in names:
            die(f"area '{name}' is named twice in .keelokit/critical.toml")
        names.add(name)
        mutate, tests = a.get("mutate"), a.get("tests")
        if not isinstance(mutate, str) or not mutate.endswith(".py"):
            die(f"area '{name}': `mutate` names the Python file its unit tests run")
        if (root / mutate).is_symlink():
            die(f"area '{name}': {mutate} is a symlink; the mutated file is a regular file (ESC-506)")
        if mutate not in a.get("paths", []):
            die(f"area '{name}': `mutate` ({mutate}) is not one of its paths")
        if not tests or not all(isinstance(t, str) and t.startswith("tests/test_") and t.endswith(".py") for t in tests):
            die(f"area '{name}': `tests` lists its unit test files (tests/test_*.py)")
        for p in [mutate, *tests]:
            if not (root / p).is_file():
                die(f"area '{name}': {p} does not exist")
        sample = a.get("sample", 1)
        if not isinstance(sample, int) or isinstance(sample, bool) or sample < 1:
            die(f"area '{name}': `sample` tests one mutant in N, a whole number from 1")
        areas.append(a)
    return areas, threshold


def scratch_copy(root: Path, dest: Path) -> None:
    """The work tree as it is (tracked and untracked files, not ignored ones) and its history: some tests ask git."""
    if (root / ".git").is_dir():
        shutil.copytree(root / ".git", dest / ".git", symlinks=True)
    elif (root / ".git").is_file():
        # A linked worktree: `.git` names its directory inside the main repo's. The copy gets the shared repo, this
        # worktree's HEAD and index, and no worktree list; else every test that asks git failed (ESC-479).
        def ask(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        common = Path(ask("rev-parse", "--path-format=absolute", "--git-common-dir"))
        shutil.copytree(common, dest / ".git", symlinks=True, ignore=shutil.ignore_patterns("worktrees"))
        branch = subprocess.run(["git", "symbolic-ref", "-q", "HEAD"], cwd=root, capture_output=True, text=True).stdout
        (dest / ".git/HEAD").write_text(f"ref: {branch.strip()}\n" if branch.strip() else ask("rev-parse", "HEAD") + "\n")
        index = Path(ask("rev-parse", "--path-format=absolute", "--git-path", "index"))
        (dest / ".git/index").unlink(missing_ok=True)
        if index.exists():
            shutil.copy2(index, dest / ".git/index")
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
    # mutmut 2 trusts its cache before the hook runs (a killed mutant stays killed), so a .mutmut-cache that came
    # with the checkout, committed or not, would decide the score (ESC-429). Nothing of an earlier run comes along.
    # Nor does mutmut's own config: it reads [tool.mutmut] from pyproject.toml (with toml 0.10, whose reading of some
    # files no other parser shares) and [mutmut] from setup.cfg, in the copy; a table a check could not see steered the
    # run (ESC-478, ESC-504). The copy has neither, so mutmut takes the options the script gives it, and nothing else.
    for leftover in (".mutmut-cache", "mutmut_config.py", ".mutation", "pyproject.toml", "setup.cfg"):
        path = dest / leftover
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)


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
    ids = out.stdout.split()
    broken = [i for i in ids if i.startswith("unittest.loader._FailedTest.")]
    if broken:  # a test module that does not import is a failing baseline, never fewer tests (ESC-434)
        die(f"a test module of the area does not load: {', '.join(i.rsplit('.', 1)[1] for i in broken)}")
    return [i for i in ids if not i.startswith("unittest.loader")]


def build_map(work: Path, area: dict, sample: int, jobs: int, shard: tuple[int, int] = (1, 1)) -> None:
    """mutmut's baseline: every test of the area under coverage; fails if one fails."""
    import time
    started = time.monotonic()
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
        "sample": sample, "shard": list(shard), "jobs": jobs, "deadline": round(5 * (time.monotonic() - started), 1), "python": sys.executable, "script": str(Path(__file__).resolve()),
        "tests_dir": str(work / "tests"),
        "tests": {str(n): sorted(t) for n, t in lines.items()}, "everywhere": everywhere,
        "stmt": {str(n): s for n, s in statement_starts(mutate.read_text()).items()},
    }))


def run_tests(tests_dir: str, jobs: int, deadline: float, ids: list[str]) -> int:
    """One mutant's tests, fail-fast across `jobs` workers: 1 when one fails (mutmut's "killed"), else 0.

    A failure counts as the baseline would see it, a test failing alone: each worker runs its share of the tests in
    one process, and when that fails, the first failing test runs again alone; if it passes alone (it failed only
    after another, on state they share), each test of the share runs alone, and the mutant is killed only if one of
    them fails (ESC-481).

    Each process leads its own process group, and every group is killed when this returns: what a test started (the
    copy of the guard it runs) goes too. A mutant still running at `deadline` seconds is a timeout, counted killed as
    mutmut counts its own; the deadline sits under mutmut's (10x the baseline), which would kill only this process
    and leave the workers running (ESC-431)."""
    import time
    chunks = [ids[i::jobs] for i in range(min(jobs, len(ids)))]
    # Each process's own TMPDIR, removed with it: a killed test never reaches its cleanup (ESC-438).
    tmp = Path(tempfile.mkdtemp(prefix="mutant-"))
    groups: list[int] = []
    end = time.monotonic() + deadline
    failed = False
    started = 0

    def start(which: list[str]) -> tuple[subprocess.Popen, Path]:
        nonlocal started
        started += 1
        (tmp / str(started)).mkdir()
        err = tmp / f"{started}.err"
        with open(err, "w") as out:
            proc = subprocess.Popen([sys.executable, "-m", "unittest", "-f", "-q", *which], cwd=tests_dir,
                                    start_new_session=True, env={**os.environ, "TMPDIR": str(tmp / str(started))},
                                    stdout=subprocess.DEVNULL, stderr=out)
        groups.append(proc.pid)
        return proc, err

    # A worker: its share, its process and that process's stderr, and the tests left to run alone (None: the share
    # runs together).
    workers: list[dict] = []
    try:
        for chunk in chunks:
            proc, err = start(chunk)
            workers.append({"chunk": chunk, "proc": proc, "err": err, "alone": None})
        while workers and not failed:
            if time.monotonic() > end:
                failed = True
                break
            for w in list(workers):
                rc = w["proc"].poll()
                if rc is None:
                    continue
                if rc != 0 and (w["alone"] is not None or len(w["chunk"]) == 1):
                    failed = True  # a test failed alone; a later worker that passed must not undo it (ESC-433)
                    break
                if rc != 0:
                    first = next((m for m in re.findall(r"(?m)^(?:FAIL|ERROR): \S+ \(([\w.]+)\)", w["err"].read_text(errors="replace"))
                                  if m in w["chunk"]), None)
                    w["alone"] = ([first] if first else []) + [i for i in w["chunk"] if i != first]
                if w["alone"]:
                    w["proc"], w["err"] = start([w["alone"].pop(0)])
                else:
                    workers.remove(w)
            if workers and not failed:
                try:
                    workers[0]["proc"].wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        for g in groups:
            try:
                os.killpg(g, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        for w in workers:
            w["proc"].wait()
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if failed else 0


def counts(cache: Path) -> dict[str, int]:
    if not cache.exists():
        return {}
    with sqlite3.connect(cache) as db:
        return dict(db.execute("SELECT status, COUNT(*) FROM Mutant GROUP BY status").fetchall())


def verdict(returncode: int, c: dict[str, int]) -> tuple[int, int, float] | None:
    """(killed, survived, score) of a finished run, or None: mutmut failed or was killed (its exit status has bit 1,
    or a signal), a mutant was never tested (the run stopped part way, ESC-430) or none was tested at all."""
    killed = sum(v for k, v in c.items() if k in KILLED)
    survived = sum(v for k, v in c.items() if k in SURVIVED)
    if returncode < 0 or returncode & 1 or c.get("untested") or not killed + survived:
        return None
    return killed, survived, 100.0 * killed / (killed + survived)


# Where an executable may be (the coordinator's call, the threat model's trusted locations): besides the directories of
# the area's own paths, the tests and the repo's tooling, reviewed like code (scripts/verify.sh and scripts/mutation.sh
# are risky paths). A guard test runs the hooks with a relative PATH, and their shell looked commands up in the copy
# before trusted.py cleaned the environment: a python3 at the root ran for every mutant (ESC-507, ESC-508).
# The test files, as unit_shard.py's shards and verify.sh's discovery name them (tests/test_scripts.py keeps the three
# one): the only files a mutation run's tests/ may hold.
TEST_PATTERN = "test_*.py"
TRUSTED_EXECUTABLE_DIRS = ("tests", ".githooks", "template/.githooks", "hooks", "scripts", "template/scripts")


def stray_executables(work: Path, area: dict) -> list[str]:
    """Executables (a symlink to one included) anywhere in the copy but the trusted places. Each is judged by the path
    a lookup would reach it by, so a directory reached through a symlink is walked under that name too (a root `bin`
    linked to scripts/ is not scripts/); a symlink back into its own ancestry is not followed."""
    allowed = set(TRUSTED_EXECUTABLE_DIRS) | {str(Path(p).parent) for p in area["paths"]}
    found = []

    def walk(directory: Path, rel: str, ancestry: frozenset) -> None:
        for entry in sorted(directory.iterdir()):
            name = f"{rel}/{entry.name}" if rel else entry.name
            if entry.is_dir():
                real = os.path.realpath(entry)
                if name != ".git" and real not in ancestry:
                    walk(entry, name, ancestry | {real})
            elif entry.is_file() and os.access(entry, os.X_OK) and rel not in allowed:
                found.append(name)

    walk(work, "", frozenset({os.path.realpath(work)}))
    return found


def importable(work: Path) -> list[str]:
    """What at the copy's root Python would import by name: a module file or a package. mutmut puts the root first on
    sys.path and imports toml, parso, click, glob2, pony and its config from it, so a committed toml.py replaced the
    hook (ESC-490). Every process this script starts runs with -I, so nothing else reads the root or scripts/."""
    found = []
    for entry in sorted(work.iterdir()):
        if entry.is_file() and entry.suffix in (".py", ".pyc", ".pyd", ".so"):
            found.append(entry.name)
        elif entry.is_dir() and any((entry / f"__init__{s}").exists() for s in (".py", ".pyc")):
            found.append(f"{entry.name}/")
    return found


def environments(work: Path) -> list[str]:
    """A Python environment anywhere in the copy (a .venv, venv or __pypackages__ directory, a pyvenv.cfg): uv took a
    .venv for the interpreter, with its .pth files (ESC-499); none is left there to be found (ESC-502)."""
    return sorted(str(p.relative_to(work)) for p in work.rglob("*")
                  if ".git" not in p.relative_to(work).parts
                  and ((p.is_dir() and p.name in (".venv", "venv", "__pypackages__")) or p.name == "pyvenv.cfg"))


def compiled_python(work: Path) -> list[str]:
    """Compiled code anywhere in the copy (a .pyc, a .pyo, a __pycache__, an extension module .so or .pyd): Python may
    load one without checking it against its source, and prefers an extension to a .py of the same name; a committed
    __pycache__/mutmut_config.*.pyc replaced the hook (ESC-494), and an extension named after a module got past the
    checks that read names (ESC-498). Ignored ones never
    come along; this is what a checkout tracks, or leaves untracked and unignored."""
    return sorted(str(p.relative_to(work)) for p in work.rglob("*")
                  if ".git" not in p.relative_to(work).parts
                  and (p.suffix in (".pyc", ".pyo", ".so", ".pyd") or p.name == "__pycache__"))


def not_plain_files(tests: Path) -> list[str]:
    """Whatever in tests/ is not a regular file (a directory, a symlink of any kind): every test process starts there,
    and a directory is a package to it, regular or namespace (ESC-498, ESC-505); a symlinked one got past a walk that
    does not follow it (ESC-506). Tests are regular files directly in tests/."""
    return sorted(f"tests/{p.name}" + ("/" if p.is_dir() else "") for p in tests.iterdir()
                  if p.is_symlink() or not p.is_file()) if tests.is_dir() else []


def not_test_modules(tests: Path) -> list[str]:
    """The files in tests/ not named `test_*.py`, by allowlist: every test process starts in tests/, so any module there
    can be imported in place of an optional one a library tries (the coordinator's final breaker, ESC-511: one named
    after a private module the standard library imports inside a try, not one this platform has, ran in the baseline
    and raised ImportError to keep it green). Data, helpers and anything else live outside tests/."""
    import fnmatch
    return sorted(f"tests/{p.name}" for p in tests.iterdir()
                  if not fnmatch.fnmatchcase(p.name, TEST_PATTERN)) if tests.is_dir() else []


def library_names(tests: Path) -> list[str]:
    """The modules in tests/ named after the standard library or a module this environment has (unittest, coverage):
    each test process starts in tests/, first on its path, so one stood in for the real one (ESC-495). This process runs
    with -I, so tests/ is not on its own path and find_spec sees only the real ones."""
    import importlib.util
    found = []
    for entry in sorted(tests.iterdir()) if tests.is_dir() else []:
        name = entry.stem if entry.is_file() and entry.suffix in (".py", ".pyd", ".so") else (
            entry.name if entry.is_dir() and (entry / "__init__.py").exists() else None)
        if name and (name in sys.stdlib_module_names or importlib.util.find_spec(name) is not None):
            found.append(entry.name)
    return found


def stop_group(proc: subprocess.Popen) -> None:
    """SIGTERM to the process's group, then SIGKILL to what is left of it after 30 seconds. The wait is for the whole
    group, not its leader: mutmut goes at once, and its runner, still cleaning up, must not be killed half way."""
    import time
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    end = time.monotonic() + 30
    while time.monotonic() < end:
        proc.poll()  # reap the leader, which would keep the group alive as a zombie
        try:
            os.killpg(proc.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def as_committed(root: Path, files: list[str]) -> str | None:
    """Why the area's code or tests may not run as committed, or None (ESC-503): a filter, working-tree-encoding or
    ident attribute converts a file between its blob and the bytes on disk, and any other conversion (eol, text) shows
    as a difference from the staged blob, which in CI is the committed one."""
    attrs = subprocess.run(["git", "check-attr", "filter", "working-tree-encoding", "ident", "--", *files], cwd=root,
                           capture_output=True, text=True, check=True).stdout.splitlines()
    if set_ := [line for line in attrs if not line.endswith((": unspecified", ": unset"))]:
        return f"{'; '.join(set_)}: a conversion between the committed file and what runs; remove the attribute"
    for path in files:
        blob = subprocess.run(["git", "cat-file", "blob", f":{path}"], cwd=root, capture_output=True)
        if blob.returncode or blob.stdout != (root / path).read_bytes():
            return f"{path} is not its committed (staged) blob byte for byte; commit or stage it as it is"
    return None


def run_area(root: Path, area: dict, args: argparse.Namespace) -> tuple[float | None, str]:
    """The area's score, or None and why not."""
    sample = args.sample or area.get("sample", 1)
    i, n = args.shard
    report = Path(args.report) / (f"{area['name']}.txt" if n == 1 else f"{area['name']}-{i}of{n}.txt") \
        if args.report else None
    if report:
        report.unlink(missing_ok=True)  # no earlier run's survivors beside this run's verdict (ESC-440)
    # mutmut makes no mutant on such a line (its test, verbatim): a comment would drop survivors unseen (ESC-437).
    # Lines as mutmut cuts them, at "\n" only: splitlines also breaks at a form feed or U+2028, which hid a pragma
    # split by one from this check while mutmut still read it (ESC-486).
    marked = [n for n, line in enumerate((root / area["mutate"]).read_text().split("\n"), 1)
              if "# pragma:" in line and "no mutate" in line.partition("# pragma:")[-1]]
    if marked:
        return None, (f"{area['mutate']} marks line{'s' if len(marked) > 1 else ''} {', '.join(map(str, marked))} "
                      "`# pragma: no mutate`, which hides them from the score; remove the pragma")
    if drift := as_committed(root, [area["mutate"], *area["tests"]]):
        return None, drift
    work = Path(tempfile.mkdtemp(prefix=f"mutation-{area['name']}-"))
    try:
        scratch_copy(root, work)
        if shadows := importable(work):
            return None, (f"{', '.join(shadows)} at the repository's root would be imported by mutmut, which runs there "
                          "with the root first on its path, in place of its own modules; move them")
        if envs := environments(work):
            return None, (f"{', '.join(envs[:5])} came with the checkout: a Python environment there could supply the "
                          "interpreter or its packages; remove it")
        if commands := stray_executables(work, area):
            return None, (f"{', '.join(commands[:5])}: an executable outside the trusted places (the area's directories, "
                          f"{', '.join(TRUSTED_EXECUTABLE_DIRS)}) can be a command a test's shell finds; remove it")
        if compiled := compiled_python(work):
            return None, (f"{', '.join(compiled[:5])} came with the checkout: Python loads compiled modules without "
                          "checking them against their source; remove them")
        if irregular := not_plain_files(work / "tests"):
            return None, (f"{', '.join(irregular[:5])} in tests/: a directory or a symlink there can be a package every "
                          "test process imports, namespace or not; tests/ holds regular files only")
        if others := not_test_modules(work / "tests"):
            return None, (f"{', '.join(others[:5])} in tests/: any module there can be imported by the test processes, "
                          f"which start there; tests/ holds {TEST_PATTERN} files only")
        if library := library_names(work / "tests"):
            return None, (f"{', '.join(library)} in tests/ would be imported by every test process, which starts there, "
                          "in place of the library of that name; rename them")
        # mutmut runs from a directory of its own, holding the hook and its cache only, and is given the mutated file
        # and the tests by their paths in the copy: it puts its working directory first on sys.path, and the copy's
        # root there let a namespace package (no __init__) run inside it through a library's optional import (ESC-505).
        view = work / ".mutation" / "mutmut"
        view.mkdir(parents=True)
        (view / "mutmut_config.py").write_text(HOOK)
        env = {**os.environ, "MUTATION_MAP": str(work / ".mutation/map.json")}
        me = Path(__file__).resolve()
        # mutmut splits it with shlex: quoted, a path with a space stays one argument (ESC-439).
        baseline = shlex.join([sys.executable, "-I", str(me), "--root", str(work), "--build-map", area["name"],
                               "--sample", str(sample), "--shard", "/".join(map(str, args.shard)),
                               "--jobs", str(args.jobs)])
        # mutmut leads its own group, with the runner it starts: whatever ends this run (SIGTERM to this process
        # alone, Ctrl-C, an error) passes SIGTERM to that group, so the runner stops its workers and removes their
        # TMPDIR, where killing mutmut alone left them running until the mutant's deadline (ESC-482).
        mutmut = subprocess.Popen([sys.executable, "-I", "-m", "mutmut", "run", "--paths-to-mutate",
                                   str(work / area["mutate"]), "--runner", baseline, "--tests-dir", str(work / "tests"),
                                   "--no-progress", "--simple-output"],
                                  cwd=view, env=env, text=True, start_new_session=True,
                                  stdout=None if args.verbose else subprocess.PIPE,
                                  stderr=None if args.verbose else subprocess.PIPE)
        try:
            out, err = mutmut.communicate()
        except BaseException:
            stop_group(mutmut)
            raise
        code = mutmut.returncode
        c = counts(view / ".mutmut-cache")
        notes = work / ".mutation"
        if (notes / "errors").exists():
            print((notes / "errors").read_text()[-3000:], file=sys.stderr)
            return None, "the mutant hook or the test runner failed (above)"
        result = verdict(code, c)
        if result is None:
            print((out or "")[-3000:] + (err or "")[-3000:], file=sys.stderr)
            return None, (f"mutmut did not finish (exit status {code}; {c.get('untested', 0)} mutants untested)"
                          if code < 0 or code & 1 or c.get("untested") else "no mutant tested")
        killed, survived, score = result
        total = sum(c.values())
        invalid = len((notes / "invalid").read_text().split()) if (notes / "invalid").exists() else 0
        if report:
            out = report
            out.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(view / ".mutmut-cache") as db:
                ids = [i for (i,) in db.execute("SELECT id FROM Mutant WHERE status = 'bad_survived' ORDER BY id")]
            shows = [subprocess.run([sys.executable, "-I", "-m", "mutmut", "show", str(i)], cwd=view, env=env,
                                    capture_output=True, text=True).stdout.replace(f"{work}/", "") for i in ids]
            out.write_text(f"{label(area, args)}: {len(ids)} survivors (sample 1 in {sample})\n\n" + "\n".join(shows))
        low, high = interval(killed, killed + survived)
        print(f"{label(area, args)}: {score:.1f}% (95%: {low:.1f}–{high:.1f}) — {killed} killed, {survived} survived, "
              f"{killed + survived} of {total} mutants of {area['mutate']} tested (sample 1 in {sample}"
              + (f"; {invalid} sampled did not compile, not counted" if invalid else "") + ")")
        for p in area["paths"]:
            if p == area["mutate"]:
                continue
            same = (root / p).is_file() and (root / p).read_bytes() == (root / area["mutate"]).read_bytes()
            print(f"  {p}: " + ("same bytes as the mutated copy" if same else
                                "differs from the mutated copy; no unit test runs it, so it is not mutated"))
        if killed + survived < args.min_tested:  # ESC-432: two mutants, both killed, is no estimate of 1935
            n = killed + survived
            return None, f"only {n} mutant{'s' if n != 1 else ''} tested, fewer than --min-tested {args.min_tested}"
        return score, ""
    finally:
        shutil.rmtree(work, ignore_errors=True)


def interval(killed: int, tested: int, z: float = 1.96) -> tuple[float, float]:
    """Where the whole file's score may sit, at 95%, from a sample's: the Wilson interval of a proportion, which
    is never zero wide (41 of 41 killed is not certainty) and stays inside 0–100, unlike the normal one (ESC-469)."""
    p = killed / tested
    centre = (p + z * z / (2 * tested)) / (1 + z * z / tested)
    half = z * math.sqrt(p * (1 - p) / tested + z * z / (4 * tested * tested)) / (1 + z * z / tested)
    return 100 * max(0.0, centre - half), 100 * min(1.0, centre + half)


GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
           "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE")


# The sample key is each line's code as this Python's tokenizer reads it, and tokenizing changed between versions
# (f-strings, 3.12): the same code gives the same sample, and score, on one Python only (ESC-475). The weekly job's.
PYTHON = (3, 12)


def terminate(*_) -> None:
    """SIGTERM: exit through the cleanups. uv passes the signal it got on to this process, so a second one can come
    while they run, and would stop the copy's removal half way (ESC-476's test, one run in six): it is ignored."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    sys.exit(128 + signal.SIGTERM)


def label(area: dict, args: argparse.Namespace) -> str:
    """The area's name, with its shard when the sample is split: each shard is scored on its own against the break."""
    i, n = args.shard
    return area["name"] if n == 1 else f"{area['name']} (shard {i}/{n})"


def shard_arg(text: str) -> tuple[int, int]:
    """`i/N`, 1 <= i <= N: the shard of the sample to measure. From the command line only (the workflow's matrix)."""
    m = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", text)
    if not m or int(m[1]) > int(m[2]):
        raise argparse.ArgumentTypeError(f"{text!r} is not i/N with 1 <= i <= N")
    return int(m[1]), int(m[2])


def main() -> int:
    for name in GIT_ENV:  # as scripts/mutation.sh, when this file is run by hand (ESC-470)
        os.environ.pop(name, None)
    if sys.version_info[:2] != PYTHON:
        die(f"the sample is drawn from Python's tokenizer, so this runs on Python {'.'.join(map(str, PYTHON))} "
            f"(the weekly job's, which scripts/mutation.sh picks), not {sys.version.split()[0]}")
    ap = argparse.ArgumentParser(prog="scripts/mutation.sh", description=__doc__.split("\n\n")[0])
    ap.add_argument("--area", action="append", help="only this area (repeatable)")
    ap.add_argument("--sample", type=int, help="test one mutant in N in every area (default: each area's `sample`, else 1)")
    ap.add_argument("--shard", type=shard_arg, default=(1, 1), metavar="I/N",
                    help="measure shard I of N of the sample, scored on its own (default 1/1, the whole sample)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2, help="parallel tests while mapping coverage")
    ap.add_argument("--min-tested", type=int, default=30, help="fail an area with fewer mutants tested (default 30)")
    ap.add_argument("--report", help="write each area's survivors to DIR/<area>.txt")
    ap.add_argument("--verbose", action="store_true", help="show mutmut's own output")
    ap.add_argument("--root", help=argparse.SUPPRESS)
    ap.add_argument("--build-map", help=argparse.SUPPRESS)
    ap.add_argument("--run-tests", nargs="+", help=argparse.SUPPRESS)
    ap.add_argument("--deadline", type=float, default=3600.0, help=argparse.SUPPRESS)
    args = ap.parse_args()
    # mutmut starts the tests with SIGINT ignored, which every child would inherit: a test that interrupts a hook
    # would then see it carry on. Python's own handler instead, reset to the default in each child.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    # SIGTERM (a cancelled job, `timeout`, `kill`) ends this process through its cleanups, as SIGINT does: the
    # workers lead their own sessions, so only run_tests' `finally` stops them, and only run_area's removes the copy
    # (ESC-476).
    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGHUP, terminate)  # a closed terminal: the same way out
    if args.run_tests:
        # mutmut reads exit status 1 as killed, and an uncaught exception exits 1: an error here instead goes to the
        # hook's error file, which fails the area, and exits 3, which no mutant's verdict counts (ESC-485).
        try:
            return run_tests(args.run_tests[0], args.jobs, args.deadline, args.run_tests[1:])
        except Exception:
            notes = Path(args.run_tests[0]).parent / ".mutation"
            notes.mkdir(parents=True, exist_ok=True)
            with open(notes / "errors", "a") as out:
                out.write(f"the test runner for {args.run_tests[0]} failed:\n{traceback.format_exc()}\n")
            return 3
    if (args.sample is not None and args.sample < 1) or args.jobs < 1 or args.min_tested < 1:
        die("--sample, --jobs and --min-tested are whole numbers from 1")
    root = Path(args.root or subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                                            text=True, check=True).stdout.strip())
    areas, threshold = load_areas(root)
    if args.build_map:
        build_map(root, next(a for a in areas if a["name"] == args.build_map), args.sample or 1, args.jobs, args.shard)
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
        print(f"▶ Mutating {label(area, args)} ({area['mutate']}; break under {threshold}%)", flush=True)
        score, why = run_area(root, area, args)
        if score is None:
            print(f"{label(area, args)}: FAILED — no score: {why}")
            status = 1
        elif score < threshold:
            print(f"{label(area, args)}: BELOW mutation_break ({score:.1f}% < {threshold}%)")
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
