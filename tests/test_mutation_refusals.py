"""HARN-001: the breaker rounds' refusals of scripts/mutation.sh (rounds 1 to 9), each on a throwaway repo.

Split off test_mutation.py, whose repo and run helpers they share, so no module outgrows a CI shard. They
need uv, like the rest, and skip without it."""
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from test_mutation import MutationRepo, BROKEN, CLAMP, ROOT, STRONG, TEST_HEAD, UV, WEAK, git


@unittest.skipUnless(UV, "needs uv (scripts/mutation.sh runs mutmut through it)")
class MutationRefusalTest(MutationRepo):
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


if __name__ == "__main__":
    unittest.main()
