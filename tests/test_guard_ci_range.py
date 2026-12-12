"""HARN-050: CI judges every commit a pull request brings with the pre-commit's rules. Run: python3 -m unittest
discover -s tests

Each test builds a trunk and a branch in a scratch repository with no hooks (as a clone without core.hooksPath, or
GitHub's web editor, makes them), then runs `guard.py git-ci <base> <head>` the way the CI job does: from a copy under
.git/, with no environment. Fixtures are built by concatenation, so this file holds no secret or QA-4 pattern."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GUARD = REPO / "template/.keelokit/bin/guard.py"
AWS_KEY = "AKIA" + "1234567890ABCDEF"
SKIP = "it" + ".skip('x', () => {})\n"
MIGRATION = "apps/api/prisma/migrations/0001_init/migration.sql"
ESCAPES = "docs/escapes.md"
CORRECTIONS = "backlog/ledger-corrections.toml"
REGISTRY = ".keelokit/guard-allow.toml"


class CIRangeTest(unittest.TestCase):
    """HARN-050. INV-002: the judge ends in 0, 1 or 2 (it can't judge), never a traceback."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.write(MIGRATION, "select 1;\n")
        self.write(ESCAPES, "| ESC-1 | a |\n")
        self.write(CORRECTIONS, "[[row]]\nstory = \"A-1\"\n")
        self.write("README.md", "hello\n")
        self.commit("init")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    # --- helpers ------------------------------------------------------------------------------------------------
    def git(self, *args: str, check: bool = True) -> str:
        run = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True)
        if check and run.returncode:
            raise AssertionError(f"git {' '.join(args)}: {run.stderr}")
        return run.stdout.strip()

    def write(self, path: str, text: str) -> None:
        f = self.repo / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def branch(self, name: str = "feature") -> str:
        """A branch off main; returns the base commit."""
        base = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-b", name)
        return base

    def judge(self, base: str | None = None, head: str | None = None, env: dict | None = None,
              guard: Path = GUARD) -> subprocess.CompletedProcess:
        """`git-ci` as the CI job runs it: the guard copied under .git, `env -i`, /usr/bin/python3 -I."""
        judge = self.repo / ".git/keelokit-guard"
        judge.mkdir(exist_ok=True)
        shutil.copy(guard, judge / "guard.py")
        base = base or self.git("rev-parse", "main")
        head = head or self.git("rev-parse", "HEAD")
        return subprocess.run(["/usr/bin/python3", "-I", str(judge / "guard.py"), "git-ci", base, head],
                              cwd=self.repo, capture_output=True, text=True, env=env or {"HOME": "/nonexistent"})

    def assertRefused(self, run: subprocess.CompletedProcess, *needles: str) -> None:
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        for needle in needles:
            self.assertIn(needle, run.stderr)

    def assertPasses(self, run: subprocess.CompletedProcess) -> None:
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def github_merge(self, base: str, head: str) -> str:
        """The commit GitHub checks out for a pull request (refs/pull/N/merge): base merged with head, no fast-forward."""
        self.git("checkout", "-q", "--detach", base)
        self.git("merge", "-q", "--no-ff", "--no-edit", head)
        return self.git("rev-parse", "HEAD")

    # --- S1 -----------------------------------------------------------------------------------------------------
    def test_HARN_050_S1_a_secret_undone_later_still_fails_naming_its_commit(self):
        self.branch()
        self.write("src/a.ts", "export const k = 1;\n")
        self.commit("code")
        self.write("src/config.ts", f"const key = '{AWS_KEY}';\n")
        bad = self.commit("oops")
        (self.repo / "src/config.ts").unlink()
        self.commit("undo")
        self.assertRefused(self.judge(), f"commit {bad[:12]}", "SEC-1", "src/config.ts")

    def test_HARN_050_S1_an_env_file_in_any_case_fails(self):
        for name in (".ENV", "app/x.Env", ".Env.local"):
            with self.subTest(name=name):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write(name, "A=1\n")
                self.commit("env")
                self.assertRefused(self.judge(), "SEC-2")
        self.git("checkout", "-q", "-B", "feature", "main")
        self.write(".ENV.example", "A=\n")
        self.commit("example")
        self.assertPasses(self.judge())

    def test_HARN_050_S1_a_test_tamper_pattern_directly_split_over_lines_or_through_a_symlink(self):
        cases = {
            "direct": {"src/a.test.ts": SKIP},
            "split over lines": {"src/a.test.ts": "it\n  .skip('x', () => {})\n"},
        }
        for label, files in cases.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", "main")
                for path, text in files.items():
                    self.write(path, text)
                self.commit(label)
                self.assertRefused(self.judge(), "QA-4", "src/a.test.ts")
        with self.subTest("a symlink to prose QA-4 doesn't read"):
            self.git("checkout", "-q", "-B", "feature", "main")
            self.write("docs/notes.md", SKIP)
            (self.repo / "src").mkdir(exist_ok=True)
            os.symlink("../docs/notes.md", self.repo / "src/b.test.ts")
            self.commit("link")
            self.assertRefused(self.judge(), "QA-4", "src/b.test.ts")
        with self.subTest("prose changed under a link that already landed"):
            self.git("checkout", "-q", "main")
            self.write("docs/notes.md", "nothing\n")
            (self.repo / "src").mkdir(exist_ok=True)
            os.symlink("../docs/notes.md", self.repo / "src/c.test.ts")
            self.commit("landed link")
            self.git("checkout", "-q", "-B", "feature", "main")
            self.write("docs/notes.md", "nothing\n" + SKIP)
            self.commit("prose")
            self.assertRefused(self.judge(), "QA-4", "src/c.test.ts")

    def test_HARN_050_S1_a_pattern_split_over_two_commits_fails_as_the_whole_change(self):
        self.branch()
        self.write("src/a.test.ts", "it\n")
        self.commit("one")
        self.write("src/a.test.ts", "it\n.skip('x', () => {})\n")
        self.commit("two")
        self.assertRefused(self.judge(), "the whole change", "QA-4")

    def test_HARN_050_S1_protected_files_and_landed_migrations(self):
        changes = {
            "registry": (REGISTRY, "[[allow]]\nrule = \"SEC-2\"\npath = \"x.env\"\nreason = \"r\"\napprover = \"p\"\n"),
            "registry, case-folded": (".keelokit/Guard-Allow.toml", "x\n"),
            "corrections": (CORRECTIONS, "[[row]]\nstory = \"B-1\"\n"),
            "landed migration": (MIGRATION, "select 2;\n"),
        }
        for label, (path, text) in changes.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write(path, text)
                self.commit(label)
                self.assertRefused(self.judge())

    # --- S2 -----------------------------------------------------------------------------------------------------
    def merge_main_by_hand(self, resolve) -> str:
        """main moves on; the branch merges it and `resolve()` edits the result before the merge commit."""
        self.git("merge", "-q", "--no-commit", "--no-ff", "main", check=False)
        resolve()
        self.git("add", "-A")
        self.git("commit", "-q", "--no-edit")
        return self.git("rev-parse", "HEAD")

    def test_HARN_050_S2_a_merge_that_drops_mains_new_migration_corrections_or_escapes_fails(self):
        new_migration = "apps/api/prisma/migrations/0002_more/migration.sql"
        drops = {
            "migration": lambda: self.git("rm", "-qf", new_migration),
            "corrections row": lambda: self.write(CORRECTIONS, "[[row]]\nstory = \"A-1\"\n"),
            "escapes line": lambda: self.write(ESCAPES, "| ESC-1 | a |\n| ESC-3 | branch |\n"),
        }
        for label, resolve in drops.items():
            with self.subTest(label):
                self.setUp()
                base = self.branch()
                self.write(ESCAPES, "| ESC-1 | a |\n| ESC-3 | branch |\n")
                self.commit("branch work")
                self.git("checkout", "-q", "main")
                self.write(new_migration, "select 3;\n")
                self.write(CORRECTIONS, "[[row]]\nstory = \"A-1\"\n[[row]]\nstory = \"A-2\"\n")
                self.write(ESCAPES, "| ESC-1 | a |\n| ESC-2 | main |\n")
                self.commit("main moves")
                main = self.git("rev-parse", "HEAD")
                self.git("checkout", "-q", "feature")
                merge = self.merge_main_by_hand(resolve)
                self.assertRefused(self.judge(main, merge), f"merge {merge[:12]}")
                self.assertNotEqual(base, main)

    def test_HARN_050_S2_a_merges_own_resolution_adding_a_secret_fails_a_clean_one_passes(self):
        self.branch()
        self.write("src/a.ts", "export const a = 1;\n")
        self.commit("branch")
        self.git("checkout", "-q", "main")
        self.write("src/b.test.ts", "x\n")  # main's own landed file, with a pattern a person allowed
        self.commit("main")
        self.write("src/b.test.ts", "x\n" + SKIP)
        self.commit("main, the person's yes")
        main = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertPasses(self.judge(main))  # the clean merge brings main's file: not the branch's
        self.git("reset", "-q", "--hard", "HEAD^")
        merge = self.merge_main_by_hand(lambda: self.write("src/a.ts", f"export const a = '{AWS_KEY}';\n"))
        self.assertRefused(self.judge(main, merge), f"merge {merge[:12]}", "SEC-1")

    # --- S3 -----------------------------------------------------------------------------------------------------
    def test_HARN_050_S3_an_add_at_a_landed_migration_path_fails_unless_byte_for_byte(self):
        new = "apps/api/prisma/migrations/0002_more/migration.sql"
        fork = self.git("rev-parse", "main")
        self.write(new, "select 2;\n")
        main = self.commit("main lands 0002")
        cases = {"other content": (new, "select 99;\n", True),
                 "case-folded": (new.replace("migrations", "Migrations"), "select 2;\n", True),
                 "byte for byte": (new, "select 2;\n", False)}
        for label, (path, text, refused) in cases.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", fork)
                self.write(path, text)
                self.commit(label)
                run = self.judge(main)
                if refused:
                    self.assertRefused(run, "DB-1")
                else:
                    self.assertNotIn("DB-1", run.stderr)
        run = self.judge("main", "HEAD")
        self.assertEqual(run.returncode, 2)  # names, not object ids: nothing judged (INV-002)

    # --- S4 -----------------------------------------------------------------------------------------------------
    def test_HARN_050_S4_the_environment_chooses_no_program_and_no_repository(self):
        self.branch()
        self.write("src/config.ts", f"const key = '{AWS_KEY}';\n")
        self.commit("oops")
        fake = self.repo / ".git/fake-bin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\nexit 0\n")
        (fake / "git").chmod(0o755)
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere, True)
        subprocess.run(["git", "init", "-q", str(elsewhere)], check=True)
        env = {"HOME": "/nonexistent", "PATH": str(fake), "GIT_EXEC_PATH": str(fake), "GIT_DIR": str(elsewhere / ".git"),
               "GIT_CONFIG_PARAMETERS": "'diff.external'='true'", "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(fake),
               "GIT_CONFIG_GLOBAL": str(fake / "cfg")}
        (fake / "cfg").write_text("[core]\n\tuseReplaceRefs = true\n")
        self.assertRefused(self.judge(env=env), "SEC-1")

    def test_HARN_050_S4_a_forged_object_or_a_shallow_clone_is_not_judged(self):
        self.branch()
        self.write("src/a.ts", "export const a = 1;\n")
        head = self.commit("code")
        blob = self.git("rev-parse", "HEAD:src/a.ts")
        loose = self.repo / ".git/objects" / blob[:2] / blob[2:]
        loose.chmod(0o644)
        import zlib
        loose.write_bytes(zlib.compress(b"blob 5\0wrong"))
        run = self.judge()
        self.assertIn(run.returncode, (1, 2), run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertNotEqual(run.returncode, 0)
        shallow = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, shallow, True)
        clone = subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-local", f"file://{self.repo}", str(shallow / "c")],
                               capture_output=True, text=True)
        if clone.returncode == 0:
            self.repo, keep = shallow / "c", self.repo
            try:
                run = self.judge(head=self.git("rev-parse", "HEAD"))
                self.assertEqual(run.returncode, 2, run.stderr)
            finally:
                self.repo = keep
        self.assertTrue(head)

    def test_HARN_050_S4_the_ci_job_runs_the_bases_guard_with_no_environment(self):
        text = (REPO / ".github/workflows/ci.yml").read_text()
        job = text.split("\n  commits:\n", 1)[1].split("\n\n  # ", 1)[0]
        self.assertIn("if: github.event_name == 'pull_request'", job)
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("+refs/heads/main:refs/keelokit/ci-base", job)  # GitHub's base ref, fetched now
        self.assertIn('cat-file blob "$base:.keelokit/bin/guard.py"', job)  # the base's copy, by object
        self.assertIn('env -i HOME=/nonexistent /usr/bin/python3 -I "$judge/guard.py" git-ci "$base" "$head"', job)
        self.assertNotRegex(job, r"python3?\s+\.keelokit/bin/guard\.py")  # never the work tree's copy
        self.assertNotIn("continue-on-error", job)
        # The pull request's own copy only when the base has no git-ci, read from its committed tree.
        self.assertIn('grep -q \'^def git_ci(\' "$judge/guard.py"', job)
        self.assertIn('cat-file blob "HEAD:.keelokit/bin/guard.py"', job)

    def test_HARN_050_S4_the_two_guard_copies_are_identical(self):
        self.assertEqual((REPO / ".keelokit/bin/guard.py").read_bytes(), GUARD.read_bytes())

    # --- S5 -----------------------------------------------------------------------------------------------------
    def test_HARN_050_S5_an_ordinary_pull_request_with_merges_of_main_passes(self):
        self.branch()
        self.write("backlog/stories/X-1-a-story.md", "+++\nid = \"X-1\"\n+++\n## Context\nprose naming .env and it.skip\n")
        self.write("src/a.ts", "export const a = 1;\n")
        self.write("tests/a.test.ts", "it('works', () => {})\n")
        self.commit("story")
        self.git("checkout", "-q", "main")
        self.write("apps/api/prisma/migrations/0002_more/migration.sql", "select 2;\n")
        self.write(ESCAPES, "| ESC-1 | a |\n| ESC-2 | main |\n")
        self.commit("main moves")
        self.git("checkout", "-q", "feature")
        self.write(ESCAPES, "| ESC-1 | a |\n| ESC-3 | branch |\n")
        self.commit("an escape")
        merge = self.merge_main_by_hand(lambda: self.write(ESCAPES, "| ESC-1 | a |\n| ESC-2 | main |\n| ESC-3 | branch |\n"))
        self.write("apps/api/prisma/migrations/0003_branch/migration.sql", "select 3;\n")
        head = self.commit("a new migration")
        main = self.git("rev-parse", "main")
        self.assertPasses(self.judge(main, head))
        self.assertPasses(self.judge(main, self.github_merge(main, head)))
        self.assertTrue(merge)

    def test_HARN_050_S5_usage_errors_end_in_2(self):
        for args in ([], ["main"], ["main", "HEAD"], ["0" * 40, "HEAD"]):
            with self.subTest(args=args):
                run = subprocess.run(["/usr/bin/python3", "-I", str(GUARD), "git-ci", *args], cwd=self.repo,
                                     capture_output=True, text=True, env={"HOME": "/nonexistent"})
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
                self.assertTrue(re.search(r"git-ci|can't be judged", run.stderr), run.stderr)


if __name__ == "__main__":
    unittest.main()
