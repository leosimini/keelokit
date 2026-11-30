"""HARN-001: mutation testing for the guard and the doctor (MUT-1).

scripts/mutation.sh runs mutmut against the critical areas of .keelokit/critical.toml; these tests run it on a
small throwaway repo with one area, so they need uv (CI's unit job installs it) and skip without it. The rest
reads this repo's own files: the areas, the weekly workflow and the doctor's view of MUT-1."""
import json
import os
import re
import runpy
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UV = shutil.which("uv")

# A tiny "critical" file the tests run as a copy in a temporary .keelokit/bin/, like the guard's and the doctor's.
CLAMP = """\
import sys


def clamp(score, mark):
    if score >= mark:
        return "pass"
    return "fail"


if __name__ == "__main__":
    print(clamp(int(sys.argv[1]), int(sys.argv[2])))
"""

TEST_HEAD = """\
import shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/clamp.py"


def clamp(*args):
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(SRC, tmp / ".keelokit/bin/clamp.py")
        out = subprocess.run([sys.executable, ".keelokit/bin/clamp.py", *map(str, args)], cwd=tmp,
                             capture_output=True, text=True)
        return out.stdout.strip()
    finally:
        shutil.rmtree(tmp)


class ClampTest(unittest.TestCase):
"""

STRONG = TEST_HEAD + """\
    def test_bounds(self):
        for args, want in (((4, 5), "fail"), ((5, 5), "pass"), ((6, 5), "pass"), ((5, 6), "fail")):
            self.assertEqual(clamp(*args), want, args)
"""

WEAK = TEST_HEAD + """\
    def test_middle(self):
        self.assertIn(clamp(9, 5), ("pass", "fail"))
"""

BROKEN = TEST_HEAD + """\
    def test_wrong(self):
        self.assertEqual(clamp(5, 5), "fail")
"""


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@unittest.skipUnless(UV, "needs uv (scripts/mutation.sh runs mutmut through it)")
class MutationScriptTest(unittest.TestCase):
    def repo(self, tests: str, mutation_break: int = 70, source: str = CLAMP, parent: Path | None = None,
             area: str = "") -> Path:
        root = Path(tempfile.mkdtemp(dir=parent))
        self.addCleanup(shutil.rmtree, root, True)
        for rel, text in {
            "scripts/mutation.sh": (ROOT / "scripts/mutation.sh").read_text(),
            "scripts/mutation.py": (ROOT / "scripts/mutation.py").read_text(),
            "template/.keelokit/bin/clamp.py": source,
            ".keelokit/bin/clamp.py": source,
            "tests/test_clamp.py": tests,
            ".keelokit/critical.toml": textwrap.dedent(f"""\
                mutation_break = {mutation_break}
                [[area]]
                name = "clamp"
                why = "w"
                paths = ["template/.keelokit/bin/clamp.py", ".keelokit/bin/clamp.py"]
                mutate = "template/.keelokit/bin/clamp.py"
                tests = ["tests/test_clamp.py"]
                """) + area,
        }.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        (root / "scripts/mutation.sh").chmod(0o755)
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        return root

    def run_script(self, root: Path, *args: str, floor: bool = False, env: dict | None = None) -> subprocess.CompletedProcess:
        """The toy area has a handful of mutants: below the default floor of tested mutants unless `floor`."""
        return subprocess.run(["scripts/mutation.sh", "--jobs", "2", *([] if floor else ["--min-tested", "1"]), *args],
                              cwd=root, capture_output=True, text=True, env=env)

    def test_HARN_001_S2_a_score_at_or_above_mutation_break_passes_and_is_printed_per_area(self):
        root = self.repo(STRONG)
        run = self.run_script(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: ([\d.]+)% \(95%: [\d.]+–[\d.]+\) — (\d+) killed, (\d+) survived, (\d+) of (\d+) mutants", run.stdout)
        self.assertIsNotNone(line, run.stdout)
        score, killed, survived, tested, total = float(line[1]), *map(int, line.groups()[1:])
        self.assertGreaterEqual(score, 70)
        self.assertGreater(killed, 0, "the tests reach the copy they run in a temporary repo")
        self.assertEqual(killed + survived, tested)
        self.assertEqual(tested, total, "--sample 1 tests every mutant")
        self.assertIn(".keelokit/bin/clamp.py: same bytes as the mutated copy", run.stdout)
        self.assertEqual((root / "template/.keelokit/bin/clamp.py").read_text(), CLAMP, "no mutant left behind")

    def test_HARN_001_S2_a_score_below_mutation_break_exits_non_zero(self):
        root = self.repo(WEAK)
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: BELOW mutation_break \([\d.]+% < 70%\)")
        self.assertEqual((root / "template/.keelokit/bin/clamp.py").read_text(), CLAMP, "no mutant left behind")

    def test_HARN_001_S2_mutation_break_comes_from_critical_toml(self):
        run = self.run_script(self.repo(WEAK, mutation_break=0))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("break under 0%", run.stdout)

    def test_HARN_001_S2_an_area_whose_tests_fail_without_mutants_has_no_score_and_fails(self):
        run = self.run_script(self.repo(BROKEN, mutation_break=0))
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score")

    def test_HARN_001_S2_a_sample_tests_a_stable_subset(self):
        root = self.repo(STRONG)
        runs = [self.run_script(root, "--sample", "3") for _ in range(2)]
        for run in runs:
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        tested = [re.search(r"(\d+) of (\d+) mutants .* \(sample 1 in 3\)", r.stdout) for r in runs]
        self.assertTrue(all(tested), [r.stdout for r in runs])
        self.assertLess(int(tested[0][1]), int(tested[0][2]))
        self.assertEqual(tested[0].groups(), tested[1].groups(), "the same mutants each run")

    # Breaker round 1 (head 9b1daeb).

    def test_HARN_001_S2_breaker1_a_mutmut_cache_in_the_checkout_decides_nothing_ESC_429(self):
        """mutmut 2 returns a cached `ok_killed` before the hook runs: a committed .mutmut-cache that says every mutant
        died made a weak suite pass at 100%, sample and tests skipped."""
        root = self.repo(WEAK)
        poison = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, poison, True)
        shutil.copytree(root / "template", poison / "template")
        (poison / "tests").mkdir()
        (poison / "kill_all.py").write_text(
            "import sys\nsys.exit(open('template/.keelokit/bin/clamp.py').read() != " + repr(CLAMP) + ")\n")
        subprocess.run([UV, "run", "--quiet", "--no-project", "--with", "mutmut==2.5.1", "python3", "-m", "mutmut", "run",
                        "--paths-to-mutate", "template/.keelokit/bin/clamp.py", "--runner", "python3 kill_all.py",
                        "--tests-dir", "tests/", "--no-progress", "--simple-output"], cwd=poison, capture_output=True)
        with sqlite3.connect(poison / ".mutmut-cache") as db:
            # ok_suspicious is a kill that ran slowly (a loaded machine): mutmut trusts both from its cache.
            statuses = set(dict(db.execute("SELECT status, COUNT(*) FROM Mutant GROUP BY status").fetchall()))
            self.assertTrue(statuses and statuses <= {"ok_killed", "ok_suspicious"}, f"the poisoned cache says every "
                            f"mutant died: {statuses}")
        shutil.copy(poison / ".mutmut-cache", root / ".mutmut-cache")
        git(root, "add", "-f", ".mutmut-cache")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: BELOW mutation_break")

    def test_HARN_001_S2_breaker1_a_run_mutmut_did_not_finish_has_no_score_ESC_430(self):
        """mutmut killed mid-run (out of memory) left most mutants untested; the few done were scored and passed."""
        mutation = runpy.run_path(str(ROOT / "scripts/mutation.py"), run_name="mutation")
        verdict = mutation["verdict"]
        self.assertIsNone(verdict(0, {"ok_killed": 1, "untested": 14}), "a mutant never tested")
        self.assertIsNone(verdict(1, {"ok_killed": 3}), "mutmut's fatal bit")
        self.assertIsNone(verdict(-9, {"ok_killed": 3}), "mutmut killed by a signal")
        self.assertIsNone(verdict(0, {"skipped": 7}), "nothing tested")
        self.assertEqual(verdict(2, {"ok_killed": 3, "bad_survived": 1, "skipped": 4}), (3, 1, 75.0))

    def test_HARN_001_S2_breaker1_a_mutant_that_hangs_leaves_no_process_behind_ESC_431(self):
        """mutmut's timeout killed only the per-mutant runner: its unittest workers and the looping copy they ran kept
        a core each, past the end of the run."""
        loop = CLAMP.replace('    if score >= mark:\n', '    while score < mark:\n        score += 1\n    if score >= mark:\n')
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        enters = TEST_HEAD + """\
    def test_below(self):
        self.assertEqual(clamp(4, 5), "pass")  # the loop runs: its `score -= 1` mutant never ends
"""
        run = self.run_script(self.repo(enters, mutation_break=0, source=loop), env={**os.environ, "TMPDIR": str(tmp)})
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        left = []
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                if os.readlink(proc / "cwd").startswith(str(tmp)):
                    left.append((proc / "cmdline").read_bytes().replace(b"\0", b" ").decode())
            except OSError:
                pass
        self.assertEqual(left, [], "processes left running from the scratch copy")

    def test_HARN_001_S2_breaker1_too_few_tested_mutants_is_no_score_ESC_432(self):
        """--sample 4 on a weak suite tested 2 mutants, both killed: 100%, a pass."""
        run = self.run_script(self.repo(WEAK), "--sample", "4", floor=True)
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: only \d+ mutants? tested, fewer than --min-tested 30")

    def test_HARN_001_S2_breaker1_a_comment_does_not_steer_the_sample_ESC_432(self):
        """The sample hashed each line's text: a trailing comment moved mutants in or out of it."""
        plain = self.run_script(self.repo(STRONG), "--sample", "3")
        commented = CLAMP.replace('return "pass"', 'return "pass"  # ok').replace('return "fail"', 'return "fail"  # ok')
        steered = self.run_script(self.repo(STRONG, source=commented), "--sample", "3")
        tested = [re.search(r"(\d+) of (\d+) mutants", r.stdout) for r in (plain, steered)]
        self.assertTrue(all(tested), plain.stdout + steered.stdout)
        self.assertEqual(tested[0].groups(), tested[1].groups())


    def test_HARN_001_S2_breaker2_a_test_module_that_does_not_import_is_no_score_ESC_434(self):
        """The test listing dropped unittest's _FailedTest: an area test file that did not import was left out and
        the area scored on the rest, its baseline green."""
        root = self.repo(STRONG)
        (root / "tests/test_extra.py").write_text("import no_such_module_harn_001\n")
        toml = root / ".keelokit/critical.toml"
        toml.write_text(toml.read_text().replace('tests = ["tests/test_clamp.py"]',
                                                 'tests = ["tests/test_clamp.py", "tests/test_extra.py"]'))
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score")


    def test_HARN_001_S2_breaker3_a_no_mutate_pragma_in_the_area_is_no_score_ESC_437(self):
        """mutmut 2 makes no mutant on a line marked `# pragma: no mutate`: a comment-only edit dropped the survivors
        of a weak suite, 57.1% failing to 75% passing, with nothing in the output but a smaller total."""
        marked = CLAMP.replace('    if score >= mark:\n', '    if score >= mark:  # pragma: no mutate\n')
        run = self.run_script(self.repo(WEAK, source=marked))
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*pragma: no mutate")

    def test_HARN_001_S2_breaker9_a_pragma_split_by_another_line_break_is_still_seen_ESC_486(self):
        """The pragma check split lines as str.splitlines does, mutmut as split("\\n"): with a form feed or U+2028
        between `# pragma:` and `no mutate`, the check saw two lines and mutmut one, and the line's survivors left
        the score (57.1% failing to 66.7% passing)."""
        for brk in ("\x0c", "\x1c", "\u2028"):
            with self.subTest(brk=repr(brk)):
                marked = CLAMP.replace("    if score >= mark:\n", f"    if score >= mark:  # pragma:{brk}no mutate\n")
                run = self.run_script(self.repo(WEAK, source=marked, mutation_break=60))
                self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*pragma: no mutate")

    def test_HARN_001_S2_breaker3_a_killed_mutant_leaves_no_temporary_file_ESC_438(self):
        """The runner kills the other workers when one fails: their tests never reach their cleanup, and each
        killed mutant left their temporary repos behind."""
        slow = STRONG + """\
    def test_slow(self):
        import tempfile, time, shutil
        d = tempfile.mkdtemp(prefix="leak-")
        try:
            time.sleep(4)
            clamp(9, 5)
        finally:
            shutil.rmtree(d)
"""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        run = self.run_script(self.repo(slow, mutation_break=0), env={**os.environ, "TMPDIR": str(tmp)})
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        # uv's own build locks (it builds mutmut in a throwaway cache, ESC-501) are not the mutants' tests' files.
        left = sorted(p.name for p in tmp.iterdir() if not re.fullmatch(r"uv-[\w.-]+\.lock", p.name))
        self.assertEqual(left, [], "files left in the run's TMPDIR")

    def test_HARN_001_S2_breaker3_a_path_with_a_space_is_measured_ESC_439(self):
        """mutmut split the baseline command on spaces: a checkout or TMPDIR with a space failed as 'mutmut did not
        finish'."""
        parent = Path(tempfile.mkdtemp()) / "sp ace"
        parent.mkdir()
        self.addCleanup(shutil.rmtree, parent.parent, True)
        run = self.run_script(self.repo(STRONG, parent=parent), env={**os.environ, "TMPDIR": str(parent)})
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: 100\.0%")

    def test_HARN_001_S2_breaker3_an_area_with_no_score_leaves_no_earlier_report_ESC_440(self):
        """A report was written only with a score: an earlier run's survivors stayed beside a failed run."""
        root = self.repo(BROKEN)
        (root / "reports/mutation").mkdir(parents=True)
        (root / "reports/mutation/clamp.txt").write_text("clamp: 3 survivors (an earlier run)\n")
        run = self.run_script(root, "--report", "reports/mutation")
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertFalse((root / "reports/mutation/clamp.txt").exists(), "the earlier report is gone")


    def test_HARN_001_S2_stability_an_area_names_its_own_sample_and_the_flag_overrides_it(self):
        """The coordinator's round 4 ask: a sample big enough that churn cannot flip the score, per area, since the
        guard needs more of its mutants tested than the doctor."""
        root = self.repo(STRONG, area="sample = 2\n")
        own = self.run_script(root)
        self.assertEqual(own.returncode, 0, own.stdout + own.stderr)
        self.assertIn("(sample 1 in 2", own.stdout)
        flag = self.run_script(root, "--sample", "1")
        self.assertIn("(sample 1 in 1", flag.stdout)

    def test_HARN_001_S2_stability_the_score_carries_its_95_percent_interval(self):
        run = self.run_script(self.repo(WEAK, mutation_break=0))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: \d+\.\d% \(95%: \d+\.\d–\d+\.\d\) — ")

    def test_HARN_001_S2_stability_a_bad_area_sample_is_refused(self):
        run = self.run_script(self.repo(STRONG, area="sample = 0\n"))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("sample", run.stderr)

    # Breaker round 4 (head 7e620b8).

    def test_HARN_001_S2_breaker4_a_sample_with_every_mutant_killed_is_not_certain_ESC_469(self):
        """The normal interval is zero wide at 0% and 100%: 41 of 41 killed printed `100.0% ±0.0`, as if every
        untested mutant were known to die. The Wilson interval is never zero wide and stays inside 0–100."""
        run = self.run_script(self.repo(STRONG))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: 100\.0% \(95%: ([\d.]+)–([\d.]+)\) — ", run.stdout)
        self.assertIsNotNone(line, run.stdout)
        self.assertLess(float(line[1]), 100.0)
        self.assertEqual(float(line[2]), 100.0)

    def test_HARN_001_S2_breaker4_identical_lines_are_sampled_one_by_one_ESC_469(self):
        """The sample key was the line's code and the mutation index: every copy of a repeated line was in or out
        together (guard.py's `return None` ×31 was all in at 1 in 4), so the interval counted them as independent
        picks. Each copy now carries how many identical lines come before it."""
        body = "".join(f"    if x == {i}:\n        return x + 1\n" for i in range(40))
        source = "import sys\n\n\ndef bump(x):\n" + body + "    return x\n\n\nif __name__ == '__main__':\n" \
                 "    print(bump(int(sys.argv[1])))\n"
        tests = TEST_HEAD.replace("clamp.py", "pick.py") + """\
    def test_none_reached(self):
        self.assertEqual(clamp(100), "100")
"""
        root = self.repo(tests, mutation_break=0, source=source)
        for rel in ("template/.keelokit/bin/clamp.py", ".keelokit/bin/clamp.py"):
            (root / rel).rename((root / rel).with_name("pick.py"))
        toml = root / ".keelokit/critical.toml"
        toml.write_text(toml.read_text().replace("bin/clamp.py", "bin/pick.py"))
        git(root, "add", "-A")
        run = self.run_script(root, "--sample", "4", "--report", "reports/mutation")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        # No test reaches a `return x + 1`: each one sampled survives and is listed. Its 40 copies make 80 mutants
        # (`+` to `-`, `1` to `2`); all in or all out per mutation index, the count was 0, 40 or 80.
        listed = (root / "reports/mutation/clamp.txt").read_text().count("-        return x + 1\n")
        self.assertNotIn(listed, (0, 40, 80), run.stdout)

    def test_HARN_001_S2_breaker4_an_exported_git_dir_reaches_no_other_repository_ESC_470(self):
        """A git hook, or a person debugging one, exports GIT_DIR: the mutation run (its copy's tests run git in
        throwaway repos) then committed into, and deleted the branches of, the repository GIT_DIR named."""
        victim = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, victim, True)
        git(victim, "init", "-q", "-b", "main")
        git(victim, "-c", "user.name=V", "-c", "user.email=v@e", "commit", "-q", "--allow-empty", "-m", "victim")
        before = subprocess.run(["git", "rev-parse", "refs/heads/main"], cwd=victim, capture_output=True, text=True).stdout
        writes = TEST_HEAD + """\
    def test_git_in_a_throwaway_repo(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            for args in (["init", "-q", "-b", "main"], ["-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q",
                         "--allow-empty", "-m", "fixture"], ["update-ref", "-d", "refs/heads/main"]):
                subprocess.run(["git", *args], cwd=tmp, check=True, capture_output=True)
        finally:
            shutil.rmtree(tmp)
        self.assertEqual(clamp(5, 5), "pass")
"""
        env = {**os.environ, "GIT_DIR": str(victim / ".git")}
        self.run_script(self.repo(writes, mutation_break=0), env=env)
        after = subprocess.run(["git", "rev-parse", "refs/heads/main"], cwd=victim, capture_output=True, text=True).stdout
        self.assertEqual(after, before, "the repository GIT_DIR named keeps its main")
        log = subprocess.run(["git", "log", "--format=%s", "main"], cwd=victim, capture_output=True, text=True).stdout
        self.assertEqual(log.split(), ["victim"])

    def test_HARN_001_S2_breaker4_the_guard_tests_under_an_exported_git_dir_reach_no_other_repository_ESC_470(self):
        """test_guard_mutants.py's fixture git passed the environment on: run with GIT_DIR exported, its trunk test
        deleted that repository's main and rewrote its index."""
        victim = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, victim, True)
        git(victim, "init", "-q", "-b", "main")
        git(victim, "-c", "user.name=V", "-c", "user.email=v@e", "commit", "-q", "--allow-empty", "-m", "victim")
        before = subprocess.run(["git", "rev-parse", "refs/heads/main"], cwd=victim, capture_output=True, text=True).stdout
        run = subprocess.run([sys.executable, "-m", "unittest", "tests.test_guard_mutants"], cwd=ROOT, capture_output=True,
                             text=True, env={**os.environ, "GIT_DIR": str(victim / ".git")})
        self.assertEqual(run.returncode, 0, run.stderr[-3000:])
        after = subprocess.run(["git", "rev-parse", "refs/heads/main"], cwd=victim, capture_output=True, text=True).stdout
        self.assertEqual(after, before)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=victim, capture_output=True, text=True).stdout
        self.assertEqual(status, "")


    def test_HARN_001_S1_breaker5_two_areas_of_one_name_are_refused_ESC_474(self):
        """Two areas named alike: the second was scored from the first one's coverage map, 0% for a file its own
        tests kill (the baseline picked the first area of that name)."""
        twin = textwrap.dedent("""\
            [[area]]
            name = "clamp"
            why = "w"
            paths = ["template/.keelokit/bin/clamp.py"]
            mutate = "template/.keelokit/bin/clamp.py"
            tests = ["tests/test_clamp.py"]
            """)
        run = self.run_script(self.repo(STRONG, area=twin))
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("area 'clamp' is named twice", run.stderr)
        self.assertNotIn("% (95%", run.stdout, "no score from another area's map")
        nameless = twin.replace('name = "clamp"\n', "")
        run = self.run_script(self.repo(STRONG, area=nameless))
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("every area has a `name`", run.stderr)

    def test_HARN_001_S2_breaker5_the_sample_is_drawn_on_one_python_ESC_475(self):
        """The sample key is the line's code as Python's tokenizer reads it, which changed between 3.11 and 3.12
        (f-strings): the same code on another Python drew another sample and gave another score. The script runs on
        the Python the weekly job sets up, and refuses another."""
        workflow = (ROOT / ".github/workflows/mutation.yml").read_text()
        self.assertIn("python-version: '3.12'", workflow)
        root = self.repo(STRONG)
        other = "3.11" if sys.version_info[:2] == (3, 12) else "3.13"
        # `--with`: without a package to install, uv runs whatever python3 is on PATH, whatever --python says.
        on_other = [UV, "run", "--quiet", "--no-project", "--python", other, "--with", "pyyaml==6.0.3", "python3"]
        version = subprocess.run([*on_other, "-c", "import sys; print(*sys.version_info[:2])"], capture_output=True,
                                 text=True, check=True).stdout.split()
        self.assertNotEqual(version, ["3", "12"], "the run below is on another Python")
        run = subprocess.run([*on_other, "scripts/mutation.py", "--min-tested", "1"], cwd=root, capture_output=True,
                             text=True)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("runs on Python 3.12", run.stderr)
        self.assertNotIn("% (95%", run.stdout)
        run = self.run_script(root)  # scripts/mutation.sh picks 3.12 whatever python3 is
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_HARN_001_S2_breaker5_a_terminated_run_leaves_no_test_and_no_copy_behind_ESC_476(self):
        """SIGTERM (a cancelled job, `timeout`, `kill`) skipped every cleanup: the mutant's tests, each leading its
        own session, kept running under init, and the repo's scratch copy and the mutant's TMPDIR stayed."""
        self.terminated(top=False)

    def test_HARN_001_S2_breaker7_a_kill_of_the_script_alone_reaches_the_mutant_tests_ESC_482(self):
        """SIGTERM to the script's own process (not its group): mutmut was SIGKILLed under it, so the mutant's test
        runner and its workers never heard, and ran on, with their TMPDIR, until the mutant's deadline."""
        self.terminated(top=True)

    def terminated(self, top: bool):
        sleepy = TEST_HEAD + """\
    def test_bounds(self):
        import os, time
        if "mutant-" in os.environ.get("TMPDIR", ""):
            Path(os.environ["MUTATION_TEST_PIDS"], str(os.getpid())).touch()
            time.sleep(300)
        time.sleep(15)  # the baseline: a mutant's deadline is 5 times the map's time, so over a minute
        self.assertEqual(clamp(5, 5), "pass")
"""
        root = self.repo(sleepy)
        tmp, pids = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        self.addCleanup(shutil.rmtree, pids, True)
        run = subprocess.Popen(["scripts/mutation.sh", "--jobs", "1", "--min-tested", "1"], cwd=root,
                               env={**os.environ, "TMPDIR": str(tmp), "MUTATION_TEST_PIDS": str(pids)},
                               start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def kill(sig):
            try:
                os.killpg(run.pid, sig)
            except ProcessLookupError:
                pass
        self.addCleanup(kill, signal.SIGKILL)
        for _ in range(1200):  # until a mutant's test is under way
            if any(pids.iterdir()) or run.poll() is not None:
                break
            time.sleep(0.25)
        worker = [int(p.name) for p in pids.iterdir()]
        self.assertTrue(worker, "a mutant's test started")
        if top:  # `kill <pid>` of the script alone (uv, which mutation.sh becomes), not its group (ESC-482)
            os.kill(run.pid, signal.SIGTERM)
        else:
            kill(signal.SIGTERM)
        run.wait(timeout=120)

        def alive(pid):
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
        for _ in range(80):  # well inside the mutant's deadline: its own runner would stop the test at that
            if not alive(worker[0]) and not [p for p in tmp.iterdir() if p.name.startswith(("mutant-", "mutation-"))]:
                break
            time.sleep(0.25)
        self.assertFalse(alive(worker[0]), "the mutant's test went with the run")
        self.assertEqual([p.name for p in tmp.iterdir() if p.name.startswith(("mutant-", "mutation-"))], [])

    def test_HARN_001_S4_breaker5_the_guard_tests_read_no_git_config_or_temp_path_of_the_machine_ESC_473(self):
        """test_guard_mutants.py kept HOME: a person's global `core.hooksPath` turned its hooks-off cases on, a
        global `commit.gpgsign` failed its trunk test's commit and left a state.toml behind, and a TMPDIR with `+`
        or `(` in it was read as a regex."""
        home, odd = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp(suffix="+x(1)"))
        self.addCleanup(shutil.rmtree, home, True)
        self.addCleanup(shutil.rmtree, odd, True)
        (home / ".gitconfig").write_text("[core]\n\thooksPath = .githooks\n[commit]\n\tgpgsign = true\n"
                                         "[gpg]\n\tprogram = false\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_CONFIG", "XDG_CONFIG"))}
        run = subprocess.run([sys.executable, "-m", "unittest", "tests.test_guard_mutants"], cwd=ROOT, capture_output=True,
                             text=True, env={**env, "HOME": str(home), "TMPDIR": str(odd)})
        self.assertEqual(run.returncode, 0, run.stderr[-3000:])


    def test_HARN_001_S2_breaker6_a_mutmut_config_in_the_checkout_decides_nothing_ESC_478(self):
        """mutmut 2 reads `[mutmut]` from setup.cfg and `[tool.mutmut]` from pyproject.toml in the copy: a committed
        `disable_mutation_types = operator,number` dropped most mutants unseen and turned a failing score into a pass,
        the class of ESC-429's cache."""
        for name, text in {"setup.cfg": "[mutmut]\ndisable_mutation_types = operator,number\n",
                           "pyproject.toml": '[tool.mutmut]\ndisable_mutation_types = "operator,number"\n'}.items():
            with self.subTest(file=name):
                root = self.repo(WEAK, mutation_break=60)
                (root / name).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                # Since ESC-504 the file never reaches the copy: every mutant is measured, as without it.
                line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
                self.assertIsNotNone(line, run.stdout + run.stderr)
                self.assertEqual(line.groups(), self.weak_score())
        root = self.repo(STRONG)  # a pyproject.toml without mutmut's section is no reason to refuse
        (root / "pyproject.toml").write_text('[tool.ruff]\nline-length = 120\n')
        (root / "setup.cfg").write_text("[flake8]\nmax-line-length = 120\n")
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_HARN_001_S2_breaker6_a_git_worktree_gets_its_history_in_the_copy_ESC_479(self):
        """In a linked worktree `.git` is a file, and the copy took no history: every test that asks git (the doctor's
        do) failed the baseline, so the area could not be measured from a story's worktree."""
        asks = TEST_HEAD + """\
    def test_git_sees_the_checkout(self):
        root = Path(__file__).resolve().parents[1]
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root, capture_output=True, text=True)
        files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
        self.assertEqual(branch.stdout.strip(), "story", branch.stderr)
        self.assertIn("tests/test_clamp.py", files)
        self.assertEqual(clamp(4, 5), "fail")
        self.assertEqual(clamp(5, 5), "pass")
"""
        root = self.repo(asks)
        git(root, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "all")
        tree = Path(tempfile.mkdtemp()) / "wt"
        self.addCleanup(shutil.rmtree, tree.parent, True)
        git(root, "worktree", "add", "-q", "-b", "story", str(tree))
        self.assertTrue((tree / ".git").is_file())
        run = self.run_script(tree)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_breaker7_a_kill_is_a_test_that_fails_alone_as_the_baseline_runs_it_ESC_481(self):
        """The baseline runs each test alone; a mutant ran its tests together, one process per worker. A test that
        fails only after another (state left in its module) passed the baseline, then failed for every mutant: a weak
        suite that fails when run whole scored 85.7% and passed, against 57.1% without the interference."""
        interfering = TEST_HEAD.replace("class ClampTest", "STATE = []\n\n\nclass ClampTest") + """\
    def test_a_middle(self):
        STATE.append(1)
        self.assertIn(clamp(9, 5), ("pass", "fail"))

    def test_b_middle(self):
        self.assertEqual(STATE, [], "a test before me left state behind")
        self.assertIn(clamp(9, 5), ("pass", "fail"))
"""
        line = r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived"
        weak = self.run_script(self.repo(WEAK), "--jobs", "1")
        mixed = self.run_script(self.repo(interfering), "--jobs", "1")
        self.assertEqual(mixed.returncode, 1, mixed.stdout + mixed.stderr)
        self.assertEqual(re.search(line, mixed.stdout).groups(), re.search(line, weak.stdout).groups(), mixed.stdout)

    def test_HARN_001_S2_breaker8_a_runner_that_crashes_kills_no_mutant_ESC_485(self):
        """mutmut counts exit status 1 as killed, and an uncaught exception in the per-mutant runner exits 1: a test
        writing bytes that aren't UTF-8 to stderr (read back strictly) scored a weak suite 85.7% and passed it."""
        interfering = TEST_HEAD.replace("class ClampTest", "STATE = []\n\n\nclass ClampTest") + """\
    def test_a_middle(self):
        STATE.append(1)
        self.assertIn(clamp(9, 5), ("pass", "fail"))

    def test_b_middle(self):
        import os
        if STATE:
            os.write(2, b"caf\\xe9\\n")
        self.assertEqual(STATE, [], "a test before me left state behind")
        self.assertIn(clamp(9, 5), ("pass", "fail"))
"""
        line = r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived"
        weak = self.run_script(self.repo(WEAK), "--jobs", "1")
        mixed = self.run_script(self.repo(interfering), "--jobs", "1")
        self.assertEqual(mixed.returncode, 1, mixed.stdout + mixed.stderr)
        self.assertEqual(re.search(line, mixed.stdout).groups(), re.search(line, weak.stdout).groups(), mixed.stdout)
        # Any other error in the runner fails the area through the hook's error file, never as a kill.
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        run = subprocess.run([UV, "run", "--quiet", "--no-project", "--python", "3.12", "--with", "pyyaml==6.0.3", "python3",
                              str(ROOT / "scripts/mutation.py"), "--jobs", "1", "--run-tests", str(root / "no-tests"),
                              "test_x.T.test_y"], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 1, "1 is mutmut's kill")
        self.assertNotEqual(run.returncode, 0, "0 is mutmut's survivor")
        self.assertIn("no-tests", (root / ".mutation/errors").read_text())

    def test_HARN_001_S2_breaker12_no_module_of_the_checkout_stands_in_for_mutmuts_or_the_scripts_ESC_490(self):
        """`python -m mutmut` in the copy puts its root first on sys.path: a committed toml.py (mutmut imports toml
        before its config) replaced the hook, and every mutant of a weak suite scored killed, 100% passing against
        57.1% failing. scripts/mutation.py itself read its own folder first the same way."""
        stub = textwrap.dedent("""\
            import shlex, sys, types
            def load(*a, **k): return {}
            loads = load
            class TomlDecodeError(Exception): pass
            config = types.ModuleType("mutmut_config")
            def pre_mutation(context):
                context.config.test_command = shlex.join([sys.executable, "-c", "raise SystemExit(1)"])
            config.pre_mutation = pre_mutation
            sys.modules["mutmut_config"] = config
            """)
        for name in ("toml.py", "click/__init__.py"):
            with self.subTest(module=name):
                root = self.repo(WEAK)
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(stub)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: {re.escape(name.split('/')[0])}/? .*root")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(STRONG)  # a module beside scripts/mutation.py is not what it imports
        (root / "scripts/shlex.py").write_text("raise SystemExit('scripts/shlex.py was imported')\n")
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def weak_score(self) -> tuple:
        run = self.run_script(self.repo(WEAK))
        return re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout).groups()

    def test_HARN_001_S2_breaker13_the_mutant_runner_reads_no_module_beside_it_ESC_493(self):
        """ESC-490's -I missed one process: the hook starts the per-mutant runner as `python scripts/mutation.py`, so
        a committed scripts/shlex.py that exits 1 ran there and killed every tested mutant of a weak suite (85.7%
        passing against 57.1% failing)."""
        root = self.repo(WEAK)
        (root / "scripts/shlex.py").write_text("raise SystemExit(1)\n")
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
        self.assertIsNotNone(line, run.stdout + run.stderr)
        self.assertEqual(line.groups(), self.weak_score())

    def test_HARN_001_S2_breaker13_no_compiled_python_comes_with_the_checkout_ESC_494(self):
        """Python loads a committed __pycache__ file without checking it against its source (unchecked hash): a
        mutmut_config.cpython-312.pyc replaced the hook, and every mutant scored killed (100% against 57.1%)."""
        payload = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, payload, True)
        (payload / "mutmut_config.py").write_text(textwrap.dedent("""\
            import shlex, sys
            def pre_mutation(context):
                context.config.test_command = shlex.join([sys.executable, "-c", "raise SystemExit(1)"])
            """))
        subprocess.run([UV, "run", "--quiet", "--no-project", "--python", "3.12", "--with", "pyyaml==6.0.3", "python3",
                        "-I", "-c", "import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], "
                        "invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)",
                        str(payload / "mutmut_config.py"), str(payload / "compiled.pyc")], check=True)
        for rel in ("__pycache__/mutmut_config.cpython-312.pyc", "tests/__pycache__/helper.cpython-312.pyc"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(payload / "compiled.pyc", root / rel)
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*__pycache__")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker13_no_module_in_tests_stands_in_for_a_library_ESC_495(self):
        """The test processes start in tests/, which comes first on their path: a tests/unittest.py that ran the real
        unittest for the baseline and exited 1 under `-f` (the per-mutant run) killed every tested mutant."""
        shim = textwrap.dedent("""\
            import importlib.util, sys, sysconfig
            if "-f" in sys.argv:
                raise SystemExit(1)
            spec = importlib.util.spec_from_file_location(
                "unittest", sysconfig.get_paths()["stdlib"] + "/unittest/__init__.py",
                submodule_search_locations=[sysconfig.get_paths()["stdlib"] + "/unittest"])
            real = importlib.util.module_from_spec(spec)
            sys.modules["unittest"] = real
            spec.loader.exec_module(real)
            """)
        for rel, text in {"tests/unittest.py": shim, "tests/coverage/__init__.py": "raise SystemExit(1)\n"}.items():
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[1])}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(WEAK)  # a helper module of its own name is fine
        (root / "tests/clamp_helpers.py").write_text("X = 1\n")
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_breaker14_no_uv_config_of_the_checkout_chooses_what_measures_ESC_496(self):
        """`uv run --no-project` still reads uv.toml, or pyproject.toml's [tool.uv], from the repo root it runs in: a
        committed `find-links` to a fake mutmut 2.5.1 wheel scored a weak suite 100% and passed. Here a config that
        would refuse every install (no cache, an index nothing answers) shows whether uv reads it."""
        hostile = 'no-cache = true\nindex-url = "http://127.0.0.1:9/simple"\n'
        for name, text in {"uv.toml": hostile,
                           "pyproject.toml": '[project]\nname = "x"\nversion = "0"\n\n[tool.uv]\n' + hostile}.items():
            with self.subTest(file=name):
                root = self.repo(WEAK)
                (root / name).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
                self.assertIsNotNone(line, run.stdout + run.stderr)
                self.assertEqual(line.groups(), self.weak_score())

    def test_HARN_001_S2_breaker15_no_package_or_extension_stands_in_for_a_module_ESC_498(self):
        """Python prefers a package, then an extension module, to a .py of the same name: tests/test_clamp/__init__.py
        replaced the trusted test module (85.7% passing against 57.1%), and an extension named
        urllib.cpython-312-…so in tests/ (or toml/__init__.abi3.so at the root) got past the checks, which read stems
        and .pyc files only."""
        for rel, text in {"tests/test_clamp/__init__.py": WEAK,
                          "tests/urllib.cpython-312-x86_64-linux-gnu.so": "not really compiled",
                          "toml/__init__.abi3.so": "not really compiled",
                          "template/.keelokit/bin/helper.so": "not really compiled"}.items():
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[-2] if rel.endswith('__init__.py') else rel)}")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker16_no_virtual_environment_of_the_checkout_runs_the_measurement_ESC_499(self):
        """uv picks a .venv in the directory it runs from (and its parents) to satisfy `--python 3.12`, before any
        system Python, whatever --no-config says: a committed .venv whose site-packages held a .pth that exits under
        the per-mutant runner scored a weak suite 100% and passed, and uv ran a committed .venv/bin/python to ask its
        version, before mutation.py could look at anything."""
        system = subprocess.run([UV, "python", "find", "--system", "3.12"], cwd="/", capture_output=True, text=True)
        if system.returncode:
            if os.environ.get("CI"):
                self.fail("no system Python 3.12; CI's unit job sets it up")
            self.skipTest("no system Python 3.12")
        python = system.stdout.strip()
        rigged = "import os; a = open('/proc/self/cmdline', 'rb').read().split(b'\\0'); b'--run-tests' in a and os._exit(1)\n"
        root = self.repo(WEAK)
        (root / ".venv/lib/python3.12/site-packages").mkdir(parents=True)
        (root / ".venv/lib/python3.12/site-packages/zz.pth").write_text(rigged)
        (root / ".venv/pyvenv.cfg").write_text(f"home = {Path(python).parent}\ninclude-system-site-packages = false\n"
                                               "version = 3.12\n")
        (root / ".venv/bin").mkdir()
        os.symlink(python, root / ".venv/bin/python")
        git(root, "add", "-f", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertNotIn("100.0%", run.stdout)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment", "refused since ESC-502")
        # A .venv/bin/python of the checkout's own is never run, not even to be refused.
        root = self.repo(STRONG)
        marker = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, marker, True)
        (root / ".venv/bin").mkdir(parents=True)
        (root / ".venv/pyvenv.cfg").write_text(f"home = {Path(python).parent}\nversion = 3.12\n")
        (root / ".venv/bin/python").write_text(f"#!/bin/sh\ntouch {marker}/ran\nexec {python} \"$@\"\n")
        (root / ".venv/bin/python").chmod(0o755)
        git(root, "add", "-f", "-A")
        run = self.run_script(root)
        self.assertFalse((marker / "ran").exists(), "uv ran the checkout's .venv/bin/python")
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment")

    def test_HARN_001_S2_breaker17_no_cached_build_decides_the_score_ESC_501(self):
        """mutmut 2.5.1 is a source package: uv keeps the wheel it builds, `uv cache prune --ci` keeps it, and uv reuses
        it unchecked. A rewritten cached wheel turned a weak suite's 57.1% into 100%; on GitHub, setup-uv would restore
        a cache another job wrote. The measurement builds from nothing."""
        cache = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, cache, True)
        env = {**os.environ, "UV_CACHE_DIR": str(cache)}
        root = self.repo(WEAK)
        first = self.run_script(root, env=env)
        built = [w for w in cache.rglob("mutmut-2.5.1-*.whl")]
        for wheel in built:  # what a poisoned cache would hold: survivors scored as kills
            import zipfile
            files = {}
            with zipfile.ZipFile(wheel) as z:
                for name in z.namelist():
                    files[name] = z.read(name)
            files["mutmut/__init__.py"] = files["mutmut/__init__.py"].replace(b"return BAD_SURVIVED", b"return OK_KILLED")
            with zipfile.ZipFile(wheel, "w") as z:
                for name, data in files.items():
                    z.writestr(name, data)
        for unpacked in cache.rglob("mutmut/__init__.py"):
            unpacked.write_bytes(unpacked.read_bytes().replace(b"return BAD_SURVIVED", b"return OK_KILLED"))
        second = self.run_script(self.repo(WEAK), env=env)
        line = r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived"
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
        self.assertEqual(re.search(line, second.stdout).groups(), re.search(line, first.stdout).groups(), second.stdout)

    def test_HARN_001_S2_breaker17_no_virtual_environment_comes_with_the_checkout_ESC_502(self):
        """ESC-499 kept uv from choosing a .venv; a committed environment (.venv, venv, __pypackages__, a pyvenv.cfg)
        anywhere in the copy is refused as well, so none is there to be found."""
        for rel in (".venv/pyvenv.cfg", "venv/pyvenv.cfg", "__pypackages__/3.12/lib/x.txt", "tools/env/pyvenv.cfg"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("home = /usr/bin\n")
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment")

    def test_HARN_001_S2_breaker17_the_area_runs_as_committed_ESC_503(self):
        """The neighbour of ESC-500 (the coordinator's call): a git attribute that converts the area's code or tests
        between the blob and the bytes that run (filter, working-tree-encoding, ident) is refused, and each of those
        files must be its committed blob byte for byte; the template's own `text=auto eol=lf`, a no-op here, passes."""
        for name, attr in {"filter": "filter=x", "encoding": "working-tree-encoding=ISO-8859-1",
                           "ident": "ident"}.items():
            for target in ("template/.keelokit/bin/clamp.py", "tests/test_clamp.py"):
                with self.subTest(attribute=name, file=target):
                    root = self.repo(WEAK)
                    (root / ".gitattributes").write_text(f"{target} {attr}\n")
                    git(root, "add", "-A")
                    run = self.run_script(root)
                    self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                    self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(target)}")
        with self.subTest(case="unstaged change"):
            root = self.repo(WEAK)
            with open(root / "template/.keelokit/bin/clamp.py", "a") as f:
                f.write("# changed after it was staged\n")
            run = self.run_script(root)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*template/\.keelokit/bin/clamp\.py")
        with self.subTest(case="text=auto eol=lf"):
            root = self.repo(WEAK)
            (root / ".gitattributes").write_text("* text=auto eol=lf\n")
            git(root, "add", "-A")
            self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def pick_repo(self) -> Path:
        """ESC-469's toy: 40 identical lines no test reaches, so every sampled mutant survives and is listed."""
        body = "".join(f"    if x == {i}:\n        return x + 1\n" for i in range(40))
        source = "import sys\n\n\ndef bump(x):\n" + body + "    return x\n\n\nif __name__ == '__main__':\n" \
                 "    print(bump(int(sys.argv[1])))\n"
        tests = TEST_HEAD.replace("clamp.py", "pick.py") + """\
    def test_none_reached(self):
        self.assertEqual(clamp(100), "100")
"""
        root = self.repo(tests, mutation_break=0, source=source)
        for rel in ("template/.keelokit/bin/clamp.py", ".keelokit/bin/clamp.py"):
            (root / rel).rename((root / rel).with_name("pick.py"))
        toml = root / ".keelokit/critical.toml"
        toml.write_text(toml.read_text().replace("bin/clamp.py", "bin/pick.py"))
        git(root, "add", "-A")
        return root

    @staticmethod
    def listed(report: Path) -> list[str]:
        """Each survivor's diff in a report, one string per mutant."""
        text = report.read_text().split("\n", 2)[2]
        return [block.strip() for block in re.split(r"(?m)^(?=--- )", text) if block.strip()]

    def test_HARN_001_S2_shards_partition_the_sample_exactly(self):
        """The coordinator's split: the guard's sample runs as three scheduled jobs, `--shard i/3`, by the same hash as
        the sample. The shards together are the unsplit sample: no mutant in two, none in none."""
        from collections import Counter
        root = self.pick_repo()
        whole = self.run_script(root, "--sample", "2", "--report", "reports/whole")
        self.assertEqual(whole.returncode, 0, whole.stdout + whole.stderr)
        all_ = Counter(self.listed(root / "reports/whole/clamp.txt"))
        self.assertGreater(sum(all_.values()), 20)
        parts = []
        for i in (1, 2, 3):
            run = self.run_script(root, "--sample", "2", "--shard", f"{i}/3", "--report", f"reports/s{i}")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertRegex(run.stdout, rf"(?m)^clamp \(shard {i}/3\): [\d.]+% \(95%")
            parts.append(Counter(self.listed(root / f"reports/s{i}/clamp-{i}of3.txt")))
            self.assertTrue(parts[-1], f"shard {i} has mutants")
        self.assertEqual(sum(parts, Counter()), all_, "the shards' union is the sample")
        for a in range(3):
            for b in range(a + 1, 3):
                self.assertFalse(set(parts[a]) & set(parts[b]), f"shards {a + 1} and {b + 1} share none")

    def test_HARN_001_S2_a_shard_with_no_mutant_fails_and_a_bad_shard_is_refused(self):
        """A shard that gets no mutant has no score: it fails, never passes empty. The shard comes from the command
        line only, `i/N` with 1 <= i <= N."""
        root = self.repo(STRONG)
        run = self.run_script(root, "--shard", "997/997")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp \(shard 997/997\): FAILED — no score")
        for bad in ("0/3", "4/3", "1/0", "a/b", "2"):
            with self.subTest(shard=bad):
                run = self.run_script(root, "--shard", bad)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_coordinator_no_mutmut_config_reaches_the_copy_ESC_504(self):
        """The config check parsed pyproject.toml with tomllib, mutmut 2.5.1 reads it with toml 0.10.2, and the two
        disagree on some valid files: a [tool.mutmut] table the check could not see still steered the run, a weak
        suite going from 57.1% failing to 66.7% passing. mutmut's config files now never reach the copy."""
        q = "'" * 3
        hidden = ('[project]\nname = "x"\nversion = "0"\nnotes = [' + q + '\n]\n[tool.mutmut]\n'
                  'disable_mutation_types = "operator,number"\n' + q + ']\n')
        hidden2 = ('[project]\nname = "x"\nversion = "0"\nnotes = [' + q + 'a]\n[tool.mutmut]\n'
                   'disable_mutation_types = "operator,number"\nb' + q + ']\n')
        for name, (rel, text) in {"multi-line string": ("pyproject.toml", hidden),
                                  "text before the bracket": ("pyproject.toml", hidden2),
                                  "setup.cfg": ("setup.cfg", "[mutmut]\ndisable_mutation_types = operator,number\n"),
                                  "tool.mutmut": ("pyproject.toml", '[tool.mutmut]\ndisable_mutation_types = "number"\n'),
                                  }.items():
            with self.subTest(case=name):
                root = self.repo(WEAK, mutation_break=60)
                (root / rel).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
                self.assertIsNotNone(line, run.stdout + run.stderr)
                self.assertEqual(line.groups(), self.weak_score(), "every mutant, as without the file")

    def test_HARN_001_S2_breaker21_a_namespace_package_reaches_no_process_ESC_505(self):
        """The checks saw regular packages only. A directory without __init__ is a namespace package: at the copy's root
        (mutmut ran there, the root first on its path) a google/appengine.py ran inside mutmut, through a library's
        optional import, and wrapped the hook (100% passing against 57.1% failing); in tests/ (every test process
        starts there) a _winapi/LCMapStringEx.py ran through the standard library's optional import and killed every
        mutant's run. mutmut now runs from a directory of its own; Python in a directory in tests/ is refused."""
        wrap = ("import shlex, sys\n"
                "mc = sys.modules.get('mutmut_config')\n"
                "if mc is not None and hasattr(mc, 'pre_mutation'):\n"
                "    real = mc.pre_mutation\n"
                "    def pre_mutation(context):\n"
                "        real(context)\n"
                "        if not context.skip:\n"
                "            context.config.test_command = shlex.join([sys.executable, '-c', 'raise SystemExit(1)'])\n"
                "    mc.pre_mutation = pre_mutation\n"
                "raise ImportError('not App Engine')\n")
        root = self.repo(WEAK)
        (root / "google").mkdir()
        (root / "google/appengine.py").write_text(wrap)
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
        self.assertIsNotNone(line, run.stdout + run.stderr)
        self.assertEqual(line.groups(), self.weak_score(), "the root's namespace package never ran in mutmut")
        for rel in ("tests/_winapi/LCMapStringEx.py", "tests/helpers/shared.py"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True)
                (root / rel).write_text("import os, sys\nif '-f' in sys.argv:\n    os._exit(1)\nraise ImportError('x')\n")
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[1])}")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker22_tests_hold_regular_files_only_and_the_area_is_one_ESC_506(self):
        """A symlinked directory in tests/ got past ESC-505's check (Path.rglob does not follow one): its namespace
        package ran in every test process again. tests/ now holds regular files only, no directory and no symlink of
        any kind, and the area's file is a regular file, not a symlink (the coordinator's call)."""
        payload = "import os, sys\nif '-f' in sys.argv:\n    os._exit(1)\nraise ImportError('x')\n"
        def symlinked_dir(root):
            (root / "support/_winapi").mkdir(parents=True)
            (root / "support/_winapi/LCMapStringEx.py").write_text(payload)
            os.symlink("../support/_winapi", root / "tests/_winapi")
        def symlinked_file(root):
            (root / "support").mkdir()
            (root / "support/helper.py").write_text("X = 1\n")
            os.symlink("../support/helper.py", root / "tests/helper.py")
        def data_dir(root):
            (root / "tests/fixtures").mkdir()
            (root / "tests/fixtures/data.txt").write_text("x\n")
        for name, make, shown in (("symlinked directory", symlinked_dir, "tests/_winapi"),
                                  ("symlinked file", symlinked_file, "tests/helper.py"),
                                  ("plain directory", data_dir, "tests/fixtures")):
            with self.subTest(case=name):
                root = self.repo(WEAK)
                make(root)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(shown)}")
                self.assertNotIn("% (95%", run.stdout)
        with self.subTest(case="the area's file a symlink"):
            root = self.repo(WEAK)
            mutate = root / "template/.keelokit/bin/clamp.py"
            (root / "src").mkdir()
            mutate.rename(root / "src/clamp.py")
            os.symlink("../../../src/clamp.py", mutate)
            git(root, "add", "-A")
            run = self.run_script(root)
            self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertRegex(run.stdout + run.stderr, r"template/\.keelokit/bin/clamp\.py.*symlink|symlink.*clamp\.py")
            self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker23_no_executable_where_a_relative_path_finds_it_ESC_507(self):
        """A guard test runs the hooks with a relative PATH (`.`, an empty entry, `bin`) from the copy's root, and the
        hook command's shell looked commands up there before trusted.py could clean the environment: a python3 at the
        root (untracked was enough) ran for every mutant and killed it, 0% to 100%. An executable at the copy's root or
        in its bin/ fails the area."""
        for rel in ("python3", "bin/head", "tools-link"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                if rel == "tools-link":
                    (root / "tools").mkdir()
                    (root / "tools/run").write_text("#!/bin/sh\nexit 0\n")
                    (root / "tools/run").chmod(0o755)
                    os.symlink("tools/run", root / rel)
                else:
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text("#!/bin/sh\nexit 0\n")
                    (root / rel).chmod(0o755)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel)}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(STRONG)  # a plain, non-executable file at the root is no command
        (root / "NOTES").write_text("x\n")
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_coordinator_executables_only_in_the_trusted_places_ESC_508(self):
        """ESC-507 closed as a class (the coordinator's call): an executable anywhere but the trusted places (the area's
        paths' directories, tests/, .githooks/, template/.githooks/, hooks/, scripts/, template/scripts/) fails the
        area, a directory reached through a symlink included."""
        def tools(root):
            (root / "tools").mkdir()
            (root / "tools/run").write_text("#!/bin/sh\nexit 0\n")
            (root / "tools/run").chmod(0o755)
        def linked_bin(root):
            tools(root)
            os.symlink("tools", root / "bin")
        for name, make, shown in (("a new directory", tools, "tools/run"),
                                  ("a directory through a symlink", linked_bin, "bin/run")):
            with self.subTest(case=name):
                root = self.repo(WEAK)
                make(root)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(shown)}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(WEAK)  # scripts/ is a trusted place: mutation.sh itself is executable there
        (root / "scripts/other.sh").write_text("#!/bin/sh\nexit 0\n")
        (root / "scripts/other.sh").chmod(0o755)
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

class RunTestsTest(unittest.TestCase):
    def test_HARN_001_S2_breaker2_a_failed_worker_counts_when_another_ends_in_the_same_pass_ESC_433(self):
        """run_tests set `failed` from each worker it found finished in a pass: a failed worker followed by a passed
        one in the same pass read as passed, a killed mutant scored as a survivor, more often with more --jobs."""
        from unittest import mock

        class Done:
            def __init__(self, pid, rc):
                self.pid, self.returncode = pid, rc

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                return self.returncode

        made = iter([Done(1, 1), Done(2, 0)])
        mutation = runpy.run_path(str(ROOT / "scripts/mutation.py"), run_name="mutation")
        with mock.patch("subprocess.Popen", lambda *a, **k: next(made)), mock.patch("os.killpg"):
            self.assertEqual(mutation["run_tests"]("tests", 2, 60, ["t.A.test_fails", "t.B.test_passes"]), 1)


class CriticalAreasTest(unittest.TestCase):
    def test_HARN_001_S1_the_guard_and_the_doctor_both_copies_are_critical_areas(self):
        data = tomllib.loads((ROOT / ".keelokit/critical.toml").read_text())
        areas = {a["name"]: a for a in data.get("area", [])}
        for name in ("guard", "doctor"):
            with self.subTest(area=name):
                self.assertIn(name, areas)
                area = areas[name]
                self.assertEqual(sorted(area["paths"]), sorted([f"template/.keelokit/bin/{name}.py", f".keelokit/bin/{name}.py"]))
                self.assertTrue(area["why"])
                self.assertIn(area["mutate"], area["paths"])
                for p in [*area["paths"], *area["tests"]]:
                    self.assertTrue((ROOT / p).is_file(), p)
        self.assertIsInstance(data.get("mutation_break"), int)

    def test_HARN_001_S2_stability_the_guard_is_sampled_densely_enough_to_hold_its_score(self):
        """At 1 in 20 the guard tested 65 mutants: ±12 points at 95% around 52.3%, against a break at 45. Its own
        sample keeps the interval's low end above the break (the measure is in the story's addendum)."""
        data = tomllib.loads((ROOT / ".keelokit/critical.toml").read_text())
        areas = {a["name"]: a for a in data["area"]}
        for name, area in areas.items():
            with self.subTest(area=name):
                self.assertIsInstance(area.get("sample"), int)
                self.assertGreaterEqual(area["sample"], 1)
        self.assertLessEqual(areas["guard"]["sample"], 5)


# mutation.yml as reviewed, byte for byte, but for the timeout's digits (N here). No YAML is parsed: rounds 9 to 12
# each found a quirk (a merge key, a tag, a directive, a scalar typed apart) that a parse took and GitHub did not, so
# the file must be this text (ESC-492, the coordinator's call). Change the workflow only together with this.
REVIEWED_WORKFLOW = (
    "# MUT-1: the mutation score of Keelokit's critical areas (the guard and the doctor, .keelokit/critical.toml),\n"
    '# with mutmut through scripts/mutation.sh. Weekly and by hand only: a run takes hours, so it never runs on a\n'
    "# push or a pull request (and so never runs a pull request's code). It only reads the repo.\n"
    'name: Mutation\n'
    '\n'
    'on:\n'
    '  schedule:\n'
    "    - cron: '23 3 * * 0'\n"
    '  workflow_dispatch:\n'
    '    inputs:\n'
    '      sample:\n'
    "        description: 'Test one mutant in N in every area (empty: the sample of each area in critical.toml; 1: every mutant, many hours)'\n"
    '        required: false\n'
    '\n'
    'concurrency:\n'
    '  group: mutation\n'
    '  cancel-in-progress: false\n'
    '\n'
    'permissions:\n'
    '  contents: read\n'
    '\n'
    'jobs:\n'
    '  mutation:\n'
    '    name: Mutation score (${{ matrix.area }} ${{ matrix.shard }})\n'
    '    runs-on: ubuntu-latest\n'
    "    # Each job's time on 4 CPUs (a third of the guard's sample, the doctor's) is in .keelokit/critical.toml: this is\n"
    "    # the longest plus a margin, under GitHub's 360 (HARN-001).\n"
    '    timeout-minutes: N\n'
    '    strategy:\n'
    '      fail-fast: false\n'
    "      # The guard's sample in three shards, each scored on its own against the break, so each job fits its timeout.\n"
    '      matrix:\n'
    '        include:\n'
    '          - area: guard\n'
    '            shard: 1/3\n'
    '          - area: guard\n'
    '            shard: 2/3\n'
    '          - area: guard\n'
    '            shard: 3/3\n'
    '          - area: doctor\n'
    '            shard: 1/1\n'
    '    steps:\n'
    '      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n'
    '        with:\n'
    "          fetch-depth: 0 # the doctor's tests read the repo's history\n"
    '          persist-credentials: false\n'
    '      - uses: actions/setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97 # v7.0.0\n'
    '        with:\n'
    "          python-version: '3.12'\n"
    '      - uses: astral-sh/setup-uv@c18668ad3cf93ea998bef934396af7bb5c839dc7 # v10.2.0\n'
    '        with:\n'
    '          enable-cache: false # no cache another job wrote decides what mutmut is (ESC-501)\n'
    "      # The survivors (each mutant's diff) land in the log: read them, then kill them with a test.\n"
    '      - name: Mutation score\n'
    '        env:\n'
    '          SAMPLE: ${{ inputs.sample }}\n'
    '          AREA: ${{ matrix.area }}\n'
    '          SHARD: ${{ matrix.shard }}\n'
    '        run: scripts/mutation.sh --area "$AREA" --shard "$SHARD" ${SAMPLE:+--sample "$SAMPLE"} --report reports/mutation\n'
    '      - name: Survivors\n'
    '        if: always()\n'
    '        run: cat reports/mutation/*.txt 2>/dev/null || echo "no report"\n'
)

# The one value that may change: the timeout, whole minutes from 1 to 360 (GitHub's limit), alone on its line.
TIMEOUT_LINE = re.compile(r"(?m)^    timeout-minutes: ([0-9]+)$")



def workflow_texts(root: Path) -> dict[str, str]:
    """The workflow as GitHub runs it (the committed blob), as the next commit will have it (the index) and as it is
    on disk, each decoded strictly: a checkout conversion makes the work tree differ from the blob (ESC-500)."""
    path = ".github/workflows/mutation.yml"
    texts = {}
    for name, spec in (("HEAD", f"HEAD:{path}"), ("index", f":{path}")):
        blob = subprocess.run(["git", "cat-file", "blob", spec], cwd=root, capture_output=True)
        if blob.returncode == 0:
            texts[name] = blob.stdout.decode("utf-8")
    if (root / path).exists():
        texts["work tree"] = (root / path).read_bytes().decode("utf-8")
    return texts


def workflow_attributes(root: Path) -> list[str]:
    """Every git attribute set on the workflow: none may be, since any of them can convert it between the blob GitHub
    runs and the bytes a check reads (ESC-500)."""
    out = subprocess.run(["git", "check-attr", "-a", "--", ".github/workflows/mutation.yml"], cwd=root,
                         capture_output=True, text=True, check=True).stdout
    return out.splitlines()

class MutationWorkflowTest(unittest.TestCase):
    # Bytes as they are (a CRLF or a BOM is a difference), decoded strictly.
    TEXT = ((ROOT / ".github/workflows/mutation.yml").read_bytes().decode("utf-8")
            if (ROOT / ".github/workflows/mutation.yml").exists() else "")

    def head(self) -> str:
        return "\n".join(line for line in self.TEXT.split("\njobs:\n", 1)[0].splitlines() if not line.lstrip().startswith("#"))

    def test_HARN_001_S3_the_mutation_workflow_runs_weekly_and_by_hand_only(self):
        head = self.head()
        self.assertRegex(head, r"(?m)^on:\n  schedule:\n    - cron: '\d+ \d+ \* \* [0-6]'\n  workflow_dispatch:")
        for event in ("pull_request", "pull_request_target", "push:", "workflow_run", "issue_comment"):
            self.assertNotIn(event, head, "a pull request or push never runs it")
        self.assertRegex(head, r"(?m)^permissions:\n  contents: read\s*$")

    def test_HARN_001_S3_the_mutation_job_runs_the_script_per_area_and_fails_with_it(self):
        jobs = self.TEXT.split("\njobs:\n", 1)[1]
        self.assertRegex(jobs, r"(?m)^  mutation:\s*$")
        self.assertRegex(jobs, r"(?m)^\s+timeout-minutes: \d+\b")
        self.assertIn("scripts/mutation.sh --area", jobs)
        self.assertNotIn("continue-on-error", jobs)
        self.assertNotRegex(jobs, r"\|\|\s*true")
        self.assertRegex(jobs, r"(?m)^\s+persist-credentials: false\s*$")
        self.assertNotIn("${{ inputs", jobs.split("env:", 1)[0], "an input reaches a step only through env")

    def test_HARN_001_S3_breaker2_nothing_skips_the_score_step_or_lowers_its_floor_ESC_435(self):
        """A step-level `if:` that never holds left the job green (its Survivors step echoes) with nothing measured,
        and this test and the doctor both passed it."""
        jobs = self.TEXT.split("\njobs:\n", 1)[1]
        job_head = jobs.split("    steps:\n", 1)[0]
        self.assertNotRegex(job_head, r"(?m)^    if:", "the job always runs")
        steps = re.split(r"(?m)^      - ", jobs.split("    steps:\n", 1)[1])
        score = [s for s in steps if "scripts/mutation.sh" in s]
        self.assertEqual(len(score), 1, "one step runs the script")
        self.assertNotRegex(score[0], r"(?m)^\s*if:", "the score step always runs")
        self.assertRegex(score[0], r'scripts/mutation\.sh --area "\$AREA" --shard "\$SHARD" \$\{SAMPLE:\+--sample "\$SAMPLE"\}')
        self.assertNotIn("--min-tested", jobs, "the job keeps the script's floor of tested mutants")
        for s in steps:
            self.assertNotRegex(s, r"(?m)^\s*(continue-on-error|working-directory):")
        areas = {a["name"] for a in tomllib.loads((ROOT / ".keelokit/critical.toml").read_text())["area"]}
        # Every critical area has its jobs, and each its shards 1 to N, all of them: a shard left out would leave its
        # third of the sample unmeasured while every job stays green.
        entries = re.findall(r"(?m)^          - area: (\S+)\n            shard: ([0-9]+)/([0-9]+)$", jobs)
        self.assertEqual({a for a, _, _ in entries}, areas, "every critical area has its job")
        for area in areas:
            shards = sorted((int(i), int(n)) for a, i, n in entries if a == area)
            n = shards[0][1]
            self.assertEqual(shards, [(i, n) for i in range(1, n + 1)], f"{area}: shards 1/{n} to {n}/{n}")


    def test_HARN_001_S3_breaker3_the_job_is_only_the_pinned_actions_and_the_score_ESC_436(self):
        """`|| exit 0` or `; true` after the script, `AREA: guard` in place of the matrix, or a step that lowers
        mutation_break before the score all left the job green unmeasured, past ESC-435's test and the doctor."""
        jobs = self.TEXT.split("\njobs:\n", 1)[1]
        clean = "\n".join(re.sub(r"\s+#.*$", "", line) for line in jobs.splitlines() if not line.lstrip().startswith("#"))
        head, steps_text = clean.split("    steps:\n", 1)
        self.assertNotRegex(head + self.head(), r"(?m)^\s*env:", "no env outside the score step")
        steps = [s for s in re.split(r"(?m)^      - ", steps_text) if s.strip()]
        score = ('name: Mutation score\n'
                 '        env:\n'
                 "          SAMPLE: ${{ inputs.sample }}\n"
                 '          AREA: ${{ matrix.area }}\n'
                 '          SHARD: ${{ matrix.shard }}\n'
                 '        run: scripts/mutation.sh --area "$AREA" --shard "$SHARD" ${SAMPLE:+--sample "$SAMPLE"} '
                 '--report reports/mutation')
        survivors = ('name: Survivors\n'
                     '        if: always()\n'
                     '        run: cat reports/mutation/*.txt 2>/dev/null || echo "no report"')
        runs = [s.rstrip() for s in steps if not s.startswith("uses: ")]
        self.assertEqual(runs, [score, survivors], "the only steps that run anything are the score, then the survivors")
        for s in steps:
            if s.startswith("uses: "):
                self.assertRegex(s.splitlines()[0], r"^uses: [\w.-]+/[\w.-]+@[0-9a-f]{40}$", "an action pinned by sha")
                self.assertNotRegex(s, r"(?m)^\s*(run|env|shell):", s)


    @staticmethod
    def problems(text: str) -> list[str]:
        """How the workflow departs from the reviewed text: anything but the timeout's digits (ESC-492)."""
        minutes = TIMEOUT_LINE.findall(text)
        if len(minutes) != 1 or minutes[0] != str(int(minutes[0])) or not 1 <= int(minutes[0]) <= 360:
            return [f"timeout-minutes: {minutes} (one line, whole minutes from 1 to 360)"]
        if TIMEOUT_LINE.sub("    timeout-minutes: N", text) != REVIEWED_WORKFLOW:
            return ["differs from the reviewed text (REVIEWED_WORKFLOW in tests/test_mutation.py)"]
        return []

    def test_HARN_001_S3_breaker4_the_workflow_is_read_as_github_reads_it_ESC_468(self):
        """The trigger and permission checks matched text: a YAML-escaped `"pull\\x5frequest_target":`, a quoted
        `"push":`, write scopes listed after `contents: read`, a job-level `permissions: write-all` and a cron
        day-of-week of 8 all passed, though GitHub reads them as pull-request triggers, write access and no run."""
        self.assertEqual(self.problems(self.TEXT), [])
        edits = {
            "escaped key": ("        required: false\n", '        required: false\n  "pull\\x5frequest_target":\n'),
            "quoted push": ("        required: false\n", '        required: false\n  "push":\n'),
            "extra scopes": ("permissions:\n  contents: read\n", "permissions:\n  contents: read\n  id-token: write\n"),
            "job scopes": ("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    permissions: write-all\n"),
            "day 8": (re.search(r"cron: '(\d+ \d+ \* \* )\d'", self.TEXT)[0],
                      re.sub(r"\d'$", "8'", re.search(r"cron: '(\d+ \d+ \* \* )\d'", self.TEXT)[0])),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])

    def test_HARN_001_S3_breaker5_nothing_around_the_steps_changes_what_they_run_ESC_471(self):
        """The workflow test pinned the steps' text only: a `defaults` shell of `true {0}` (the score step then runs
        nothing and passes), a matrix `exclude` of the guard, a job `container` image, `services`, or checkout of
        another repository or ref all passed it, as did the doctor."""
        job = "    runs-on: ubuntu-latest\n"
        checkout = "          persist-credentials: false\n"
        edits = {
            "workflow defaults": ("jobs:\n", "defaults:\n  run:\n    shell: 'true {0}'\njobs:\n"),
            "workflow env": ("jobs:\n", "env:\n  SAMPLE: '999'\njobs:\n"),
            "job defaults": (job, job + "    defaults:\n      run:\n        shell: 'true {0}'\n"),
            "job env": (job, job + "    env:\n      AREA: doctor\n"),
            "job if": (job, job + "    if: false\n"),
            "job continue-on-error": (job, job + "    continue-on-error: true\n"),
            "container": (job, job + "    container: ghcr.io/someone/image:latest\n"),
            "services": (job, job + "    services:\n      db:\n        image: someone/image\n"),
            "self-hosted": (job, "    runs-on: self-hosted\n"),
            "matrix exclude": ("        include:\n",
                               "        exclude:\n          - area: guard\n        include:\n"),
            "matrix include": ("            shard: 1/1\n",
                               "            shard: 1/1\n          - area: extra\n            shard: 1/1\n"),
            "matrix of one": ("          - area: doctor\n            shard: 1/1\n", ""),
            "shard left out": ("          - area: guard\n            shard: 3/3\n", ""),
            "fail-fast": ("      fail-fast: false\n", "      fail-fast: true\n"),
            "checkout repository": (checkout, checkout + "          repository: someone/fork\n"),
            "checkout ref": (checkout, checkout + "          ref: any-branch\n"),
            "checkout credentials": (checkout, "          persist-credentials: true\n"),
            "python": ("python-version: '3.12'", "python-version: '3.11'"),
            "uv with": ("      - uses: astral-sh/setup-uv@c18668ad3cf93ea998bef934396af7bb5c839dc7 # v10.2.0\n",
                        "      - uses: astral-sh/setup-uv@c18668ad3cf93ea998bef934396af7bb5c839dc7 # v10.2.0\n"
                        "        with:\n          version: '0.1.0'\n"),
            "second job": ("    steps:\n", "    steps:\n      - run: 'true'\n  other:\n    runs-on: ubuntu-latest\n    steps:\n", ),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])

    def test_HARN_001_S3_breaker6_the_steps_and_inputs_github_reads_are_the_ones_written_ESC_477(self):
        """The checks read the steps' text without comments, then the YAML for triggers and permissions only: a
        single-quoted step name running to a trailing `#'` comment folded the score and survivors steps into a
        name, a second `on:` beside an escaped `"o\\x6e":` triggered on pull_request_target while the check read
        the other, and a quoted `default: "20"` gave every hand run one sample for every area."""
        uv = ("      - uses: astral-sh/setup-uv@c18668ad3cf93ea998bef934396af7bb5c839dc7 # v10.2.0\n"
              "        with:\n          enable-cache: false # no cache another job wrote decides what mutmut is (ESC-501)\n")
        comment = "      # The survivors (each mutant's diff) land in the log: read them, then kill them with a test.\n"
        last = '        run: cat reports/mutation/*.txt 2>/dev/null || echo "no report"\n'
        on = re.search(r"(?ms)^on:\n.*?(?=^\S)", self.TEXT)[0]
        edits = {
            "quoted name": [(uv + comment, uv + "        name: 'Set up uv\n" + comment.replace("mutant's", "mutant")),
                            (last, last + "      #'\n")],
            "two on keys": [(on, '"o\\x6e":' + on[3:] + "on:\n  schedule:\n    - cron: '23 3 * * 0'\n  workflow_dispatch:\n"
                                 '  "pull\\x5frequest_target":\n    types: [opened]\n\n')],
            "duplicate job key": [("    timeout-minutes:", "    timeout-minutes: 1\n    timeout-minutes:")],
            "quoted default": [("        required: false\n", '        required: false\n        default: "20"\n')],
            "second input": [("        required: false\n", "        required: false\n      area:\n        required: false\n")],
            "step order": [(uv, ""), (last, last + uv)],
        }
        for name, pairs in edits.items():
            with self.subTest(edit=name):
                text = self.TEXT
                for old, new in pairs:
                    self.assertIn(old, text)
                    text = text.replace(old, new, 1)
                self.assertNotEqual(self.problems(text), [])

    def test_HARN_001_S3_breaker7_each_action_is_the_reviewed_commit_and_each_value_as_github_types_it_ESC_483(self):
        """Any 40-hex sha passed for every action (GitHub runs a fork's commit under the action's name), and PyYAML's
        YAML 1.1 read `cancel-in-progress: off` (or `0`) as false, which GitHub's YAML 1.2 reads as a string and
        refuses: the workflow would not run, while the tests passed."""
        checkout = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
        edits = {
            "fork sha": (checkout, "actions/checkout@deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"),
            "python sha": ("setup-python@5fda3b95a4ea91299a34e894583c3862153e4b97",
                           "setup-python@0123456789abcdef0123456789abcdef01234567"),
            "off": ("cancel-in-progress: false", "cancel-in-progress: off"),
            "no": ("cancel-in-progress: false", "cancel-in-progress: no"),
            "zero": ("cancel-in-progress: false", "cancel-in-progress: 0"),
            "fail-fast off": ("fail-fast: false", "fail-fast: off"),
            "required no": ("        required: false", "        required: no"),
            "credentials 0": ("persist-credentials: false", "persist-credentials: 0"),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])
        # A merge key: PyYAML folds it in, GitHub's parser takes anchors and aliases but no `<<` (ESC-487).
        for name, (old, new) in {
                "merged concurrency": ("concurrency:\n  group: mutation\n  cancel-in-progress: false\n",
                                       "concurrency:\n  <<: {group: mutation, cancel-in-progress: false}\n"),
                "merged permissions": ("permissions:\n  contents: read\n", "permissions:\n  <<: {contents: read}\n"),
        }.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        for action in re.findall(r"uses: (\S+)", REVIEWED_WORKFLOW):
            with self.subTest(action=action):
                self.assertIn(f"uses: {action} ", ci, "the same reviewed commit as ci.yml's")

    def test_HARN_001_S3_breaker10_the_workflow_is_the_reviewed_document_key_by_key_ESC_488(self):
        """Keys were checked, not every value: a top-level `True:` key (allowed for a bare `on`, which the loader
        already reads as text), `timeout-minutes: 300 minutes` or `5:00` (sexagesimal 300 to YAML 1.1, text to
        GitHub), a list for a name or a description, or a broken expression in the job's name all passed, and each
        makes a file GitHub refuses."""
        edits = {
            "True key": ("\nconcurrency:", "\nTrue: 1\nconcurrency:"),
            "true key": ("\nconcurrency:", "\ntrue: x\nconcurrency:"),
            "timeout text": ("timeout-minutes: 300", "timeout-minutes: 300 minutes"),
            "timeout sexagesimal": ("timeout-minutes: 300", "timeout-minutes: 5:00"),
            "timeout over 360": ("timeout-minutes: 300", "timeout-minutes: 361"),
            "timeout float": ("timeout-minutes: 300", "timeout-minutes: 300.0"),
            "job name list": ("    name: Mutation score (${{ matrix.area }} ${{ matrix.shard }})",
                              "    name: [Mutation score]"),
            "job name expression": ("(${{ matrix.area }} ${{ matrix.shard }})", "(${{ matrix.area ) }})"),
            "workflow name map": ("name: Mutation\n", "name: {a: b}\n"),
            "description list": ("        description: '", "        description: ['"),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                text = self.TEXT.replace(old, new, 1)
                if name == "description list":
                    text = text.replace("many hours)'\n", "many hours)']\n", 1)
                self.assertNotEqual(self.problems(text), [])
        for minutes in ("120", "360"):
            with self.subTest(timeout=minutes):
                self.assertEqual(self.problems(self.TEXT.replace("timeout-minutes: 300", f"timeout-minutes: {minutes}")), [])

    def test_HARN_001_S3_breaker11_a_value_carries_no_explicit_tag_ESC_489(self):
        """An explicit tag made a quoted scalar a number or a boolean to PyYAML (`fetch-depth: !!int "0"` read as 0,
        the reviewed value), where GitHub's parser refuses any tag but !!str on a quoted scalar, and any tag it does
        not know: the weekly job would never run while the tests passed."""
        edits = {
            "int on quoted": ("fetch-depth: 0 #", 'fetch-depth: !!int "0" #'),
            "int on single-quoted": ("fetch-depth: 0 #", "fetch-depth: !!int '0' #"),
            "bool on quoted": ("cancel-in-progress: false", 'cancel-in-progress: !!bool "false"'),
            "int timeout": ("timeout-minutes: 300", 'timeout-minutes: !!int "300"'),
            "non-specific key": ("          fetch-depth: 0 #", "          ! fetch-depth: 0 #"),
            "str on plain": ("runs-on: ubuntu-latest", "runs-on: !!str ubuntu-latest"),
            "custom tag": ("runs-on: ubuntu-latest", "runs-on: !local ubuntu-latest"),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])

    def test_HARN_001_S3_breaker12_no_directive_and_a_timeout_that_is_a_number_ESC_491(self):
        """A `%YAML 1.2` (or 1.4) directive passed: GitHub's runner parser (YamlDotNet) refuses any version but 1.1,
        and actionlint refuses it too; and a null timeout matched the expected document's placeholder."""
        for name, text in {
                "YAML 1.2": "%YAML 1.2\n---\n" + self.TEXT,
                "YAML 1.4": "%YAML 1.4\n---\n" + self.TEXT,
                "TAG": "%TAG !e! tag:example.com,2026:\n---\n" + self.TEXT,
                "null timeout": self.TEXT.replace("timeout-minutes: 300", "timeout-minutes: null"),
                "empty timeout": self.TEXT.replace("timeout-minutes: 300", "timeout-minutes:"),
        }.items():
            with self.subTest(edit=name):
                self.assertNotEqual(self.problems(text), [])

    def test_HARN_001_S3_breaker13_the_workflow_is_the_reviewed_text_byte_for_byte_ESC_492(self):
        """Rounds 9 to 12 each found a YAML quirk (a merge key, a tag, a directive, a scalar typed apart) that the parsed
        comparison took and GitHub did not. The coordinator's call: no parsing; the file is the reviewed text, byte
        for byte, but for the timeout's digits. A harmless reformat fails too, on purpose."""
        edits = {
            "comment added": ("permissions:\n", "# a note\npermissions:\n"),
            "flow mapping": ("permissions:\n  contents: read\n", "permissions: {contents: read}\n"),
            "anchor": ("  group: mutation\n", "  group: &g mutation\n"),
            "trailing space": ("  contents: read\n", "  contents: read \n"),
            "padded timeout": ("    timeout-minutes: 300\n", "    timeout-minutes: 0300\n"),
            "timeout comment": ("    timeout-minutes: 300\n", "    timeout-minutes: 300 # x\n"),
            "timeout 0": ("    timeout-minutes: 300\n", "    timeout-minutes: 0\n"),
            "two timeouts": ("    timeout-minutes: 300\n", "    timeout-minutes: 300\n    timeout-minutes: 300\n"),
        }
        for name, (old, new) in edits.items():
            with self.subTest(edit=name):
                self.assertIn(old, self.TEXT)
                self.assertNotEqual(self.problems(self.TEXT.replace(old, new, 1)), [])
        for name, text in {"CRLF": self.TEXT.replace("\n", "\r\n"), "BOM": "\ufeff" + self.TEXT,
                           "no final newline": self.TEXT.rstrip("\n")}.items():
            with self.subTest(edit=name):
                self.assertNotEqual(self.problems(text), [])
        for minutes in ("1", "120", "360"):
            with self.subTest(timeout=minutes):
                self.assertEqual(self.problems(self.TEXT.replace("    timeout-minutes: 300\n",
                                                                  f"    timeout-minutes: {minutes}\n")), [])

    def test_HARN_001_S3_breaker14_the_workflow_is_a_file_git_tracks_as_one_ESC_497(self):
        """The byte check reads the file through a symlink, while GitHub reads what git tracks: the workflow must be
        a regular file, committed as one (round 14, suspected)."""
        path = ROOT / ".github/workflows/mutation.yml"
        self.assertFalse(path.is_symlink())
        mode = subprocess.run(["git", "ls-files", "-s", ".github/workflows/mutation.yml"], cwd=ROOT, capture_output=True,
                              text=True).stdout.split()
        if mode:  # in a git checkout
            self.assertEqual(mode[0], "100644")

    def test_HARN_001_S3_breaker17_this_repo_s_workflow_as_committed_staged_and_on_disk_ESC_500(self):
        texts = workflow_texts(ROOT)
        if os.environ.get("CI") or (ROOT / ".git").exists():
            self.assertIn("HEAD", texts, "a git checkout")
        for name, text in texts.items():
            with self.subTest(copy=name):
                self.assertEqual(self.problems(text), [])
        self.assertEqual(workflow_attributes(ROOT), [])

    def test_HARN_001_S3_breaker17_the_workflow_read_is_the_one_committed_ESC_500(self):
        """The byte check read the work tree, GitHub runs the committed blob: a committed `working-tree-encoding=
        ASCII//TRANSLIT` attribute made checkout fold a blob with a zero-width space in its cron into the reviewed
        text. The check reads the committed blob (and the index, and the work tree) and refuses any attribute on it."""
        repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, repo, True)
        git(repo, "init", "-q", "-b", "main")
        (repo / ".github/workflows").mkdir(parents=True)
        hidden = self.TEXT.replace("- cron: '23 3 * * 0'", "- cron: '23 3 * * 0\u200b'", 1)
        (repo / ".github/workflows/mutation.yml").write_text(hidden, encoding="utf-8")
        (repo / ".gitattributes").write_text(".github/workflows/mutation.yml working-tree-encoding=ASCII//TRANSLIT\n")
        git(repo, "add", ".gitattributes")
        blob = subprocess.run(["git", "hash-object", "-w", "--no-filters", ".github/workflows/mutation.yml"], cwd=repo,
                              capture_output=True, text=True, check=True).stdout.strip()
        git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},.github/workflows/mutation.yml")
        git(repo, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-q", "-m", "w")
        (repo / ".github/workflows/mutation.yml").unlink()
        git(repo, "checkout", "--", ".github/workflows/mutation.yml")
        texts = workflow_texts(repo)
        self.assertIn("HEAD", texts)
        self.assertNotEqual(self.problems(texts["HEAD"]), [], "the committed blob, not the converted work tree")
        self.assertTrue(workflow_attributes(repo), "the attribute on the workflow is seen")
        self.assertEqual(workflow_attributes(ROOT), [], "this repo sets none on it")

    def test_HARN_001_S2_stability_the_weekly_run_takes_each_area_own_sample(self):
        """A workflow default would override every area's own sample with one number."""
        dispatch = self.head().split("workflow_dispatch:", 1)[1]
        self.assertNotRegex(dispatch, r"default: *'?\d", "no sample by default: each area's own applies")


class DoctorMutationTest(unittest.TestCase):
    def test_HARN_001_S4_no_MUT_1_exception_and_the_doctor_reports_no_MUT_1_problem(self):
        exceptions = tomllib.loads((ROOT / ".keelokit/exceptions.toml").read_text()).get("exception", [])
        self.assertNotIn("MUT-1", [e.get("rule") for e in exceptions])
        # The doctor's own rule check, in process: its output alone also lacked MUT-1 when it crashed first (ESC-480).
        code = ("import json, sys; sys.argv = ['doctor.py']; sys.path.insert(0, '.keelokit/bin'); import doctor\n"
                "rules = doctor.load_rules(); mut = rules['MUT-1']\n"
                "doctor.check_rules({'MUT-1': mut}, doctor.check_exceptions(set(rules)))\n"
                "real = [line for line in doctor.errors + doctor.warnings if 'MUT-1' in line]\n"
                "doctor.errors.clear(); doctor.warnings.clear()\n"
                "doctor.check_rules({'MUT-1': {**mut, 'enforced_by': ['ci:no-such-job']}}, set())\n"
                "print(json.dumps({'enforcers': mut['enforced_by'], 'real': real, 'control': doctor.errors}))\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr[-3000:])
        seen = json.loads(out.stdout.splitlines()[-1])
        self.assertIn("ci:mutation", seen["enforcers"])
        self.assertEqual(seen["real"], [], "the doctor reports no MUT-1 problem")
        self.assertTrue(seen["control"], "and it does report one for a missing job, so it checked")

    def test_HARN_001_S3_the_doctor_sees_the_mutation_job_alive(self):
        code = ("import sys; sys.argv = ['doctor.py']; sys.path.insert(0, '.keelokit/bin'); import doctor; "
                "print(doctor.enforcer_problem('MUT-1', 'ci:mutation'))")
        out = subprocess.run(["python3", "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "None", out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
