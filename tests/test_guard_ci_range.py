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

    def test_HARN_050_S2_a_conflicted_path_is_judged_against_every_parent(self):
        self.write("src/a.test.ts", "it('a', () => {})\n")
        self.commit("a test")
        self.branch()
        self.write("src/a.test.ts", "it('c', () => {})\n")
        self.commit("branch")
        self.git("checkout", "-q", "main")
        self.write("src/a.test.ts", "it('b', () => {})\n")
        main = self.commit("main")
        self.git("checkout", "-q", "feature")
        branch = self.git("rev-parse", "HEAD")
        merge = self.merge_main_by_hand(lambda: self.write("src/a.test.ts", "it('c', () => {})\n" + SKIP))
        run = self.judge(main, merge)
        self.assertRefused(run, f"merge {merge[:12]} against its parent {branch[:12]}",
                           f"merge {merge[:12]} against its parent {main[:12]}", "QA-4")

    def test_HARN_050_S2_an_octopus_merge_is_refused(self):
        for name in ("one", "two"):
            self.git("checkout", "-q", "-B", name, "main")
            self.write(f"src/{name}.ts", "export const x = 1;\n")
            self.commit(name)
        main = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-B", "feature", "main")
        self.write("src/f.ts", "export const f = 1;\n")
        self.commit("feature")
        self.git("merge", "-q", "--no-edit", "one", "two")
        merge = self.git("rev-parse", "HEAD")
        self.assertRefused(self.judge(main, merge), f"merge {merge[:12]}", "octopus", "Failed: HARN-050")

    def test_HARN_050_S1_the_failure_names_the_rule_and_who_can_merge_past_it(self):
        self.branch()
        self.write("src/config.ts", f"const key = '{AWS_KEY}';\n")
        self.commit("oops")
        run = self.judge()
        self.assertRefused(run, "Failed: SEC-1.", "only the person can merge past this check")
        self.assertNotIn("guard-allow", run.stderr.split("Failed:")[1])  # no in-repo approval channel offered

    def test_HARN_050_S1_everyday_changes_next_to_each_tightened_rule_pass(self):
        os.symlink("README.md", self.repo / "README-link.md")
        self.commit("a landed link")
        changes = {
            "an example env file": {".env.example": "A=\n", "app/.env.ci": "A=\n", "config/Env.md": "prose\n"},
            "prose about hooks": {"docs/setup.md": "Run `git config core.hooksPath .githooks` once per clone.\n"},
            "ordinary tests": {"src/a.test.ts": "describe('a', () => {\n  it('works', () => {})\n  "
                                                "it.each([1])('each %s', () => {})\n})\n",
                               "src/iter.ts": "const it = list.values();\nit.skipWhile(x => x);\n"
                                              "const latest = {}; latest.only = 1;\n"},
            "a symlink to a normal file": {"docs/guide.md": "a guide\n"},
            "a normal file under a landed link": {"README.md": "hello again\n"},
            "a new migration": {"apps/api/prisma/migrations/0002_more/migration.sql": "select 2;\n"},
        }
        for label, files in changes.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", "main")
                for path, text in files.items():
                    self.write(path, text)
                if label == "a symlink to a normal file":
                    (self.repo / "src").mkdir(exist_ok=True)
                    os.symlink("../docs/guide.md", self.repo / "src/guide.test.ts")
                self.commit(label)
                self.assertPasses(self.judge())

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
        job = self.ci_job()
        self.assertNotIn("\n    if:", job)  # pull requests and pushes to main alike
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("+refs/heads/main:refs/keelokit/ci-base", job)  # GitHub's base ref, fetched now
        self.assertIn('cat-file blob "$base:.keelokit/bin/guard.py"', job)  # the base's copy, by object
        self.assertIn('env -i HOME=/nonexistent /usr/bin/python3 -I "$judge/guard.py" git-ci "$base" "$head"', job)
        self.assertNotRegex(job, r"python3?\s+\.keelokit/bin/guard\.py")  # never the work tree's copy
        self.assertNotIn("continue-on-error", job)
        self.assertNotIn("${{", self.ci_script())  # the event's values reach the script as variables only
        # The change's own copy only when the base's guard says it has no git-ci, read from its committed tree.
        self.assertIn('cat-file blob "$head:.keelokit/bin/guard.py"', job)
        self.assertNotIn("grep", job)

    # --- S4: the CI step itself, run as GitHub runs it ----------------------------------------------------------
    @staticmethod
    def ci_job() -> str:
        text = (REPO / ".github/workflows/ci.yml").read_text()
        return text.split("\n  commits:\n", 1)[1].split("\n\n  # ", 1)[0]

    def ci_script(self) -> str:
        block = self.ci_job().split("        run: |\n", 1)[1]
        return "".join(line[10:] if line.strip() else "\n" for line in block.splitlines(keepends=True))

    def ci_step(self, **env: str) -> subprocess.CompletedProcess:
        """The job's step, run by bash as GitHub runs it (`bash --noprofile --norc -eo pipefail`) in this
        repository, with origin a bare copy of main as it is now."""
        origin = self.repo / ".git/origin.git"
        if not origin.exists():
            subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
            self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "-f", "origin", "main:refs/heads/main")
        script = self.repo / ".git/ci-step.sh"
        script.write_text(self.ci_script())
        base_env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent"),
                    "GIT_CONFIG_NOSYSTEM": "1", "GITHUB_REF": "refs/heads/main"}
        return subprocess.run(["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=self.repo,
                              capture_output=True, text=True, env={**base_env, **env})

    def put_guard(self, text: str | None, message: str) -> str:
        """Commits `text` as .keelokit/bin/guard.py (None: the real guard) on the branch checked out."""
        f = self.repo / ".keelokit/bin/guard.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(GUARD.read_bytes() if text is None else text.encode())
        return self.commit(message)

    def pull_request(self, files: dict[str, str]) -> tuple[str, str]:
        """A branch with `files` off main, checked out as GitHub's merge of it; returns (main, the merge)."""
        main = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-B", "feature", "main")
        for path, text in files.items():
            self.write(path, text)
        head = self.commit("change")
        return main, self.github_merge(main, head)

    def pr_step(self, main: str, **env: str) -> subprocess.CompletedProcess:
        return self.ci_step(EVENT="pull_request", BASE_REF="main", EVENT_BASE=main, **env)

    def test_HARN_050_S4_the_step_judges_a_pull_request_with_the_bases_guard(self):
        self.git("checkout", "-q", "main")
        self.put_guard(None, "the guard")
        main, _ = self.pull_request({"src/a.ts": "export const a = 1;\n"})
        run = self.pr_step(main)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("Judged in", run.stdout)
        self.assertNotIn("NOT the base's guard", run.stdout)
        main, _ = self.pull_request({"src/config.ts": f"const key = '{AWS_KEY}';\n"})
        run = self.pr_step(main)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("SEC-1", run.stderr)
        self.assertIn("only the person can merge past", run.stdout)

    def test_HARN_050_S4_a_base_with_no_git_ci_is_judged_by_the_changes_guard_loudly(self):
        self.git("checkout", "-q", "main")
        self.put_guard("import sys\nprint('Keelokit guard: unknown mode git-ci (use --claude or git-pre-commit; "
                       "git-pre-merge-commit in that hook)', file=sys.stderr)\nsys.exit(2)\n", "an old guard")
        main = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-B", "feature", "main")
        self.put_guard(None, "the new guard")
        self.github_merge(main, self.git("rev-parse", "feature"))
        run = self.pr_step(main)
        self.assertIn("::warning title=Commit judge: NOT the base's guard::", run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.git("checkout", "-q", "feature")
        self.write("src/config.ts", f"const key = '{AWS_KEY}';\n")
        head = self.commit("a secret")
        self.github_merge(main, head)
        run = self.pr_step(main)
        self.assertIn("::warning title=Commit judge: NOT the base's guard::", run.stdout)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)  # the change's guard still judges it
        self.assertIn("SEC-1", run.stderr)

    def test_HARN_050_S4_a_probe_answer_the_job_does_not_know_fails_it(self):
        stubs = {
            "another line": "import sys\nprint('Keelokit guard: something else', file=sys.stderr)\nsys.exit(2)\n",
            "exit 0": "print('Keelokit guard: git-ci <base> <head> (full object names)')\n",
            "a traceback": "raise SystemError('broken')\n",
            "not python": "this is not python (\n",
        }
        for label, stub in stubs.items():
            with self.subTest(label):
                self.git("checkout", "-q", "main")
                self.put_guard(stub, label)
                main, _ = self.pull_request({"src/a.ts": "export const a = 1;\n"})
                run = self.pr_step(main)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn("is not one this job knows", run.stdout)
                self.assertNotIn("Judged in", run.stdout)
        with self.subTest("an old base whose change brings no guard that knows git-ci"):
            self.git("checkout", "-q", "main")
            old = ("import sys\nprint('Keelokit guard: unknown mode git-ci (use --claude or git-pre-commit; "
                   "git-pre-merge-commit in that hook)', file=sys.stderr)\nsys.exit(2)\n")
            self.put_guard(old, "an old guard")
            main, _ = self.pull_request({"src/a.ts": "export const b = 1;\n"})
            run = self.pr_step(main)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("is not one this job knows", run.stdout)
        with self.subTest("no guard at the base"):
            self.git("checkout", "-q", "main")
            self.git("rm", "-q", ".keelokit/bin/guard.py")
            self.commit("no guard")
            main, _ = self.pull_request({"src/a.ts": "export const c = 1;\n"})
            run = self.pr_step(main)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("could not be read", run.stdout)

    def test_HARN_050_S4_an_event_base_off_mains_history_fails(self):
        self.git("checkout", "-q", "main")
        self.put_guard(None, "the guard")
        main, _ = self.pull_request({"src/a.ts": "export const a = 1;\n"})
        stray = self.git("rev-parse", "feature")
        for label, event_base in {"not on main": stray, "not a name": "main", "empty": ""}.items():
            with self.subTest(label):
                run = self.pr_step(event_base)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertNotIn("Judged in", run.stdout)
        self.git("checkout", "-q", "main")
        self.write("README.md", "main moved after the event\n")
        self.commit("main moves")
        self.pull_request({"src/a.ts": "export const a = 2;\n"})
        run = self.pr_step(main)  # the event's base is behind main's tip: an ancestor is fine
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_HARN_050_S6_a_push_to_main_is_judged_unless_it_created_or_rewrote_main(self):
        self.git("checkout", "-q", "main")
        before = self.put_guard(None, "the guard")
        self.write("src/config.ts", f"const key = '{AWS_KEY}';\n")
        after = self.commit("a direct push")
        run = self.ci_step(EVENT="push", BEFORE=before, AFTER=after, FORCED="false")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("SEC-1", run.stderr)
        skips = {
            "main created": dict(BEFORE="0" * 40, AFTER=after, FORCED="false"),
            "before not in after's history": dict(BEFORE=self.git("rev-parse", f"{before}~1"), AFTER=after,
                                                  FORCED="false"),
            "before unknown": dict(BEFORE="1" * 40, AFTER=after, FORCED="false"),
        }
        self.git("checkout", "-q", "-B", "side", f"{before}~1")
        self.write("README.md", "side\n")
        side = self.commit("side")
        skips["before not in after's history"]["BEFORE"] = side
        self.git("checkout", "-q", "main")
        for label, env in skips.items():
            with self.subTest(label):
                run = self.ci_step(EVENT="push", **env)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("::notice title=Commit judge::", run.stdout)
                self.assertNotIn("Judged in", run.stdout)
        with self.subTest("a fast-forward is judged whatever the event says of force (breaker round 2)"):
            run = self.ci_step(EVENT="push", BEFORE=before, AFTER=after, FORCED="true")
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("SEC-1", run.stderr)
        with self.subTest("an ordinary push passes"):
            self.git("reset", "-q", "--hard", before)
            self.write("src/a.ts", "export const a = 1;\n")
            after = self.commit("ordinary")
            run = self.ci_step(EVENT="push", BEFORE=before, AFTER=after, FORCED="false")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("Judged in", run.stdout)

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


    # --- breaker round 1 ----------------------------------------------------------------------------------------
    def pre_commit(self) -> subprocess.CompletedProcess:
        """The pre-commit judge on what is staged, from a copy under .git as the hook's oracle."""
        judge = self.repo / ".git/keelokit-guard"
        judge.mkdir(exist_ok=True)
        shutil.copy(GUARD, judge / "guard.py")
        return subprocess.run(["/usr/bin/python3", "-I", str(judge / "guard.py"), "git-pre-commit"], cwd=self.repo,
                              capture_output=True, text=True, env={"HOME": "/nonexistent", "PATH": "/usr/bin:/bin"})

    def test_HARN_050_S1_a_clean_merge_joining_a_link_and_its_targets_skip_fails_even_undone(self):
        """Round 1: a side branch adds a test file that is a link to prose; the branch puts a skip in that prose (prose
        has no QA-4). Their merge is clean, so no path is its own, and a later commit drops the link. The pre-commit
        refuses the merge (the link's target, against HEAD): CI judges it as the hook did."""
        self.branch()
        self.write("docs/notes.md", "notes\n")
        self.commit("prose")
        self.git("checkout", "-q", "-b", "side")
        (self.repo / "src").mkdir(exist_ok=True)
        os.symlink("../docs/notes.md", self.repo / "src/n.test.ts")
        self.commit("side: a test file that is a link to the notes")
        self.git("checkout", "-q", "feature")
        self.write("docs/notes.md", "notes\n" + SKIP)
        self.commit("branch: the notes mention a skip")
        self.git("merge", "-q", "--no-edit", "--no-ff", "side")
        merge = self.git("rev-parse", "HEAD")
        (self.repo / "src/n.test.ts").unlink()
        self.commit("the link goes")
        self.assertRefused(self.judge(), f"merge {merge[:12]}", "QA-4", "src/n.test.ts")

    def test_HARN_050_S2_a_side_branch_merged_is_judged_with_the_merges_registry(self):
        """Round 1: main once let infra/x.env through and the person took the entry out. A side branch built on that
        old main adds the file; the branch merges it (clean) and deletes it after. Each side commit passes with its own
        tree's registry; the pre-commit refuses the merge (the staged registry has no entry): so does CI."""
        self.write(REGISTRY, "[[allow]]\nrule = \"SEC-2\"\npath = \"infra/x.env\"\nreason = \"placeholders\"\n"
                             "approver = \"P\"\nexpires = \"permanent\"\n")
        old = self.commit("the person's entry")
        self.write(REGISTRY, "# no entries\n")
        self.commit("the person takes it out")
        self.git("checkout", "-q", "-b", "side", old)
        self.write("infra/x.env", "PASSWORD=x\n")
        self.commit("side: the file the old entry let through")
        self.git("checkout", "-q", "-b", "feature", "main")
        self.git("merge", "-q", "--no-edit", "--no-ff", "side")
        merge = self.git("rev-parse", "HEAD")
        (self.repo / "infra/x.env").unlink()
        self.commit("gone")
        self.assertRefused(self.judge(), f"merge {merge[:12]}", "SEC-2", "infra/x.env")

    def test_HARN_050_S1_the_env_exemptions_stay_as_spelled(self):
        """Round 1: folding the exemptions too let `.env.EXAMPLE` and `.env.CI` through, which the hook refused."""
        for name, refused in ((".env.EXAMPLE", True), (".env.CI", True), (".ENV.example", False),
                              (".env.ci", False), ("app/x.env.example", False)):
            with self.subTest(name=name):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write(name, "A=\n")
                self.git("add", "-A")
                run = self.pre_commit()
                self.assertEqual(run.returncode, 1 if refused else 0, run.stderr)
                self.commit(name)
                (self.assertRefused if refused else self.assertPasses)(self.judge())

    def test_HARN_050_S1_a_link_is_followed_as_the_system_follows_it(self):
        """Round 1: through a directory link, a `..` after a link, and a link on the way retargeted and put back."""
        prose = {"docs/notes.md": SKIP, "docs/deep/x.md": "x\n", "src/notes.md": "clean\n"}
        cases = {
            "through a directory link": [("src/d", "../docs"), ("src/a.test.ts", "d/notes.md")],
            "a `..` after a link": [("src/s", "../docs/deep"), ("src/a.test.ts", "s/../notes.md")],
        }
        for label, links in cases.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", "main")
                for path, text in prose.items():
                    self.write(path, text)
                for path, target in links:
                    os.symlink(target, self.repo / path)
                self.commit(label)
                self.assertRefused(self.judge(), "QA-4", "src/a.test.ts")
        with self.subTest("a link on the way retargeted, then put back"):
            self.git("checkout", "-q", "-B", "feature", "main")
            self.write("docs/clean.txt", "clean\n")
            self.write("docs/notes.md", SKIP)
            (self.repo / "src").mkdir(exist_ok=True)
            os.symlink("../docs/clean.txt", self.repo / "src/x.md")
            os.symlink("x.md", self.repo / "src/c.test.ts")
            self.commit("a chain to clean text")
            for target in ("../docs/notes.md", "../docs/clean.txt"):
                (self.repo / "src/x.md").unlink()
                os.symlink(target, self.repo / "src/x.md")
                self.commit(f"retarget to {target}")
            self.assertRefused(self.judge(), "QA-4", "src/c.test.ts")

    def test_HARN_050_S1_a_pattern_an_added_line_completes_fails_even_undone(self):
        """Round 1: a split pattern whose halves no single commit adds: over two commits then undone, and with its
        first half already on main."""
        self.branch()
        self.write("src/a.test.ts", "it('a', () => {})\nit\n")
        self.commit("one")
        self.write("src/a.test.ts", "it('a', () => {})\nit\n  .only('x', () => {})\n")
        two = self.commit("two")
        self.write("src/a.test.ts", "it('a', () => {})\n")
        self.commit("undo")
        self.assertRefused(self.judge(), f"commit {two[:12]}", "QA-4", "src/a.test.ts")
        self.git("checkout", "-q", "main")
        self.write("src/b.test.ts", "const t = test\n")
        self.commit("main: a line ending in test")
        self.git("checkout", "-q", "-B", "feature", "main")
        self.write("src/b.test.ts", "const t = test\n  .only('x', () => {})\n")
        self.commit("the second half")
        self.assertRefused(self.judge(), "QA-4", "src/b.test.ts")
        self.git("checkout", "-q", "-B", "feature", "main")
        self.write("src/b.test.ts", "const t = test\n\nexport const other = 1;\n")
        self.commit("a line next to it")
        self.assertPasses(self.judge())

    def test_HARN_050_S5_githubs_merge_keeps_a_branchs_edit_of_an_escape_row(self):
        """Round 1: the branch fixes an existing escapes row (a renumbering, a moved test's citation) while main
        appends one: GitHub's clean merge holds main's new row and the branch's edit, and passes; dropping main's new
        row still fails (S2)."""
        rows = "| ESC-1 | a |\n| ESC-2 | b |\n| ESC-3 | c |\n"
        self.write(ESCAPES, rows)
        self.commit("three rows")
        self.branch()
        self.write(ESCAPES, rows.replace("| a |", "| a, fixed |"))
        head = self.commit("an escape's citation")
        self.git("checkout", "-q", "main")
        self.write(ESCAPES, rows + "| ESC-4 | main |\n")
        main = self.commit("main appends")
        merge = self.github_merge(main, head)
        self.assertEqual(self.git("show", f"{merge}:{ESCAPES}"),
                         (rows.replace("| a |", "| a, fixed |") + "| ESC-4 | main |").strip())
        self.assertPasses(self.judge(main, merge))
        self.git("checkout", "-q", "feature")
        dropped = self.merge_main_by_hand(lambda: self.write(ESCAPES, rows.replace("| a |", "| a, fixed |")))
        self.assertRefused(self.judge(main, dropped), f"merge {dropped[:12]}", "append-only")

    def test_HARN_050_S1_names_are_case_folded_as_a_file_system_folds_them(self):
        """Round 1, optional: casefold, not lower: a long s (U+017F) folds to `s` on a case-insensitive file system, so
        `.keelokit/\u017ftate.toml` is the state file; `.env` names fold too. Everyday names that merely hold such letters
        still pass."""
        refused = {".keelokit/\u017ftate.toml": "spelled like a protected file", "conf/x.ENV": "SEC-2"}
        for path, needle in refused.items():
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write(path, "x = 1\n")
                self.commit(path)
                self.assertRefused(self.judge(), needle)
        for path in ("docs/stra\u00dfe.md", "src/\u017fome.ts", ".keelokit/notes.toml", "config/env.ts"):
            with self.subTest(path=path):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write(path, "export const x = 1;\n")
                self.commit(path)
                self.assertPasses(self.judge())


    # --- breaker round 2 ----------------------------------------------------------------------------------------
    def test_HARN_050_S2_a_merged_old_main_commit_is_judged_with_the_registry_main_has_now(self):
        """Round 2: main once let infra/x.env through and the person took the entry out. A branch forked before the
        entry merges the OLD main commit that held it (a landed parent), adds the file under that entry, deletes it
        and merges main's tip. The pre-commit refuses the first merge (the registry it brings is not origin/main's
        now, so landed_same does not excuse it): so does CI. Merging main's tip with the person's new entry passes."""
        fork = self.git("rev-parse", "main")
        entry = ("[[allow]]\nrule = \"SEC-2\"\npath = \"infra/x.env\"\nreason = \"placeholders\"\n"
                 "approver = \"P\"\nexpires = \"permanent\"\n")
        self.write(REGISTRY, entry)
        old = self.commit("the person's entry")
        self.write(REGISTRY, "# no entries\n")
        tip = self.commit("the person takes it out")
        self.git("checkout", "-q", "-b", "feature", fork)
        self.write("src/a.ts", "export const a = 1;\n")
        self.commit("work")
        self.git("merge", "-q", "--no-edit", "--no-ff", old)
        merge = self.git("rev-parse", "HEAD")
        self.write("infra/x.env", "PASSWORD=x\n")
        self.commit("the file the revoked entry let through")
        (self.repo / "infra/x.env").unlink()
        self.commit("gone")
        self.git("merge", "-q", "--no-edit", "--no-ff", tip)
        self.assertRefused(self.judge(), f"merge {merge[:12]}", "QA-4", REGISTRY)
        with self.subTest("a merge of main's tip that brings the person's entry passes"):
            self.git("checkout", "-q", "-B", "feature2", fork)
            self.write("src/b.ts", "export const b = 1;\n")
            self.commit("work")
            self.git("checkout", "-q", "main")
            self.write(REGISTRY, entry)
            tip = self.commit("the person's entry again")
            self.git("checkout", "-q", "feature2")
            self.git("merge", "-q", "--no-edit", "--no-ff", tip)
            self.assertPasses(self.judge())
        with self.subTest("...and still passes once main adds another entry and changes the merged file again"):
            self.git("checkout", "-q", "main")
            self.write(REGISTRY, entry + entry.replace("infra/x.env", "infra/y.env"))
            self.write("src/a.ts", "export const a = 2;\n")
            self.commit("the person's second entry; main edits src/a.ts")
            self.assertPasses(self.judge(head=self.git("rev-parse", "feature2")))
        with self.subTest("an old main commit's delegating approval table, revoked since, is judged"):
            self.git("checkout", "-q", "main")
            state = ".keelokit/state.toml"
            self.write(state, "[ledger.approval]\nmode = \"delegated\"\n")
            old_state = self.commit("the person delegates")
            self.write(state, "[ledger.approval]\nmode = \"human\"\n")
            self.commit("the person takes it back")
            self.git("checkout", "-q", "-B", "feature3", fork)
            self.write("src/c.ts", "export const c = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-edit", "--no-ff", old_state)
            merge = self.git("rev-parse", "HEAD")
            self.git("merge", "-q", "--no-edit", "--no-ff", "main")
            self.assertRefused(self.judge(), f"merge {merge[:12]}", "[ledger.approval]")

    def test_HARN_050_S1_a_merge_of_main_joining_a_link_and_mains_prose_fails_even_undone(self):
        """Round 2: the branch adds a test file that is a link to prose; main puts a skip in that prose (prose has no
        QA-4). The branch's merge of main is clean and a later commit drops the link. The pre-commit refuses the merge
        (main's lines of the target are the link's additions; landed_same excuses only the prose's own problems): so
        does CI. The same merge with clean prose passes."""
        self.write("docs/notes.md", "notes\n")
        self.commit("main: notes")
        self.branch()
        (self.repo / "src").mkdir(exist_ok=True)
        os.symlink("../docs/notes.md", self.repo / "src/n.test.ts")
        self.commit("a test file that is a link to the notes")
        self.git("checkout", "-q", "main")
        self.write("docs/notes.md", "notes\nmore notes\n")
        clean = self.commit("main: more notes")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "--no-edit", "--no-ff", clean)
        self.assertPasses(self.judge())
        self.git("checkout", "-q", "main")
        self.write("docs/notes.md", "notes\nmore notes\n" + SKIP)
        self.commit("main: the notes mention a skip")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "--no-edit", "--no-ff", "main")
        merge = self.git("rev-parse", "HEAD")
        (self.repo / "src/n.test.ts").unlink()
        self.commit("the link goes")
        self.assertRefused(self.judge(), f"merge {merge[:12]}", "QA-4", "src/n.test.ts")

    def test_HARN_050_S6_push_runs_never_wait_in_one_concurrency_group(self):
        """Round 2: GitHub keeps one pending run per concurrency group and cancels it when another is queued; a push
        run cancelled so judges nothing, and the next push's run judges only its own before..after. Push runs get a
        group of their own commit; a pull request's newer run still replaces its older one."""
        text = (REPO / ".github/workflows/ci.yml").read_text()
        head = text.split("\njobs:\n", 1)[0]
        group = re.search(r"(?m)^concurrency:\n  group: (.+)\n  cancel-in-progress: (.+)$", head)
        self.assertIsNotNone(group, head)
        self.assertIn("github.sha", group[1])
        self.assertIn("github.event_name == 'push'", group[1])
        self.assertEqual(group[2], "${{ github.event_name == 'pull_request' }}")
        self.assertNotIn("FORCED", self.ci_job())  # rewrites are read from the graph, never from the event

    # --- breaker round 3 ----------------------------------------------------------------------------------------
    def crafted_merge(self, first: str, second: str, changes: dict[str, str | None]) -> str:
        """A merge commit of `first` and `second` whose tree is `first`'s with `changes` (path -> text, None: gone),
        written with plumbing as any client can write it (git's own merge writes no merge of a parent it has)."""
        env = {**os.environ, "GIT_INDEX_FILE": str(self.repo / ".git/crafted-index")}
        run = lambda *a, **kw: subprocess.run(["git", *a], cwd=self.repo, capture_output=True, text=True, env=env,
                                              check=True, **kw).stdout.strip()
        run("read-tree", first)
        for path, text in changes.items():
            if text is None:
                run("update-index", "--force-remove", "--", path)
            else:
                blob = run("hash-object", "-w", "--stdin", input=text)
                run("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        tree = run("write-tree")
        return self.git("commit-tree", tree, "-p", first, "-p", second, "-m", "crafted merge")

    def test_HARN_050_S2_a_merges_own_resolution_back_to_an_old_landed_copy_fails_even_undone(self):
        """Round 3: a path the merge resolved itself (no clean 3-way result gives it) that equals an old landed
        commit's copy, not main's now: a landed migration dropped, the person's correction row rolled back, a skip
        the person removed brought back, each put right by a later commit. The pre-commit refuses each merge
        (landed_same needs origin/main's tip to hold the copy): so does CI. A clean merge of main passes."""
        fork = self.git("rev-parse", "main")
        old_corrections = (self.repo / CORRECTIONS).read_text()
        self.write(CORRECTIONS, old_corrections + "[[row]]\nstory = \"A-2\"\n")
        self.write("src/z.test.ts", "describe('z', () => {\n" + SKIP + "})\n")
        newer = MIGRATION.replace("0001_init", "0002_more")
        self.write(newer, "select 2;\n")
        with_skip = self.commit("the person's row and skip; a second migration")
        self.write("src/z.test.ts", "describe('z', () => {\n})\n")
        self.commit("the person removes the skip")
        cases = {
            "a landed migration dropped": ({newer: None}, {newer: "select 2;\n"}, fork, "DB-1"),
            "the person's row rolled back": ({CORRECTIONS: old_corrections}, None, fork, "QA-4"),
            "a removed skip brought back": ({"src/z.test.ts": "describe('z', () => {\n" + SKIP + "})\n"},
                                            {"src/z.test.ts": "describe('z', () => {\n})\n"}, with_skip, "QA-4"),
        }
        for label, (bad, undo, landed, rule) in cases.items():
            with self.subTest(label):
                self.git("checkout", "-q", "-B", "feature", "main")
                self.write("src/a.ts", "export const a = 1;\n")
                work = self.commit("work")
                merge = self.crafted_merge(work, landed, bad)
                self.git("reset", "-q", "--hard", merge)
                if undo is None:  # put right by a second merge of a landed commit, resolved to main's copy
                    main_copy = self.git("show", f"main:{CORRECTIONS}") + "\n"
                    self.git("reset", "-q", "--hard", self.crafted_merge(merge, with_skip, {CORRECTIONS: main_copy}))
                else:
                    for path, text in undo.items():
                        self.write(path, text)
                    self.commit("put right")
                self.assertRefused(self.judge(), f"merge {merge[:12]}", rule)
        with self.subTest("a clean merge of main's tip, then main moves on, passes"):
            self.git("checkout", "-q", "-B", "feature", fork)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-edit", "--no-ff", "main")
            self.git("checkout", "-q", "main")
            self.write("README.md", "hello again\n")
            self.commit("main moves on")
            self.git("checkout", "-q", "feature")
            self.assertPasses(self.judge())

    def test_HARN_050_S6_only_a_before_absent_from_the_clone_skips_a_push(self):
        """Round 3 (N3): a push's BEFORE skips only when git says it is missing; one that names a blob or a tree, or
        that git can't unpack (git answers "missing" with exit 0 and an error), fails the step. Round 4: so does a
        BEFORE that is no object name (empty, uppercase, the wrong length); only all zeros skips as main created."""
        self.git("checkout", "-q", "main")
        before = self.put_guard(None, "the guard")
        self.write("src/a.ts", "export const a = 1;\n")
        after = self.commit("ordinary")
        blob = self.git("rev-parse", f"{after}:src/a.ts")
        broken = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, capture_output=True, text=True,
                                input="an object git will fail to unpack\n", check=True).stdout.strip()
        loose = self.repo / ".git/objects" / broken[:2] / broken[2:]
        loose.chmod(0o644)
        loose.write_bytes(b"not zlib data\n")
        for label, name in {"a blob": blob, "a tree": self.git("rev-parse", f"{after}^{{tree}}"),
                            "an object git can't unpack": broken, "empty (round 4)": "",
                            "uppercase (round 4)": before.upper(), "too short (round 4)": before[:39],
                            "too long (round 4)": before + "0"}.items():
            with self.subTest(label):
                run = self.ci_step(EVENT="push", BEFORE=name, AFTER=after)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn("::error title=Commit judge::", run.stdout)
                self.assertNotIn("::notice", run.stdout)
        with self.subTest("a commit is judged"):
            run = self.ci_step(EVENT="push", BEFORE=before, AFTER=after)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("Judged in", run.stdout)

    # --- breaker round 4 ----------------------------------------------------------------------------------------
    def test_HARN_050_S3_a_clean_merge_of_a_landed_commit_that_drops_a_landed_migration_fails_even_undone(self):
        """Round 4: main's history holds a story that added a migration, dropped it and added it back before it
        landed. A branch forked from the first of those commits merges the second with git's own merge, which drops
        main's landed migration cleanly (the merge base has it, the branch kept it, the landed commit dropped it); a
        later commit adds it back byte for byte. Or a story reworked a migration and set it back: git's clean merge
        of the reworked commit sets main's landed migration to the superseded copy. Or a story's .env file, merged past
        the red check and removed: git's clean merge of its commit brings it back. The pre-commit refuses each merge
        (DB-1, SEC-2): so does CI. A clean merge of main's tip passes, before and after main moves on."""
        fork = self.git("rev-parse", "main")
        newer = MIGRATION.replace("0001_init", "0002_more")
        self.git("checkout", "-q", "-b", "story")
        self.write(newer, "select 2;\n")
        s1 = self.commit("story: a migration")
        (self.repo / newer).unlink()
        s2 = self.commit("story: the migration out")
        self.write(newer, "select 2;\n")
        self.commit("story: the migration back")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "--no-edit", "story")
        with self.subTest("git's clean merge of the landed commit drops it"):
            self.git("checkout", "-q", "-b", "feature", s1)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-ff", "--no-edit", s2)
            merge = self.git("rev-parse", "HEAD")
            self.assertFalse((self.repo / newer).exists())
            self.write(newer, "select 2;\n")
            self.commit("the migration back")
            self.assertRefused(self.judge(), f"merge {merge[:12]}", "DB-1", newer)
        with self.subTest("git's clean merge of a landed commit sets it to a copy main superseded"):
            self.git("checkout", "-q", "main")
            self.git("checkout", "-q", "-b", "story2")
            later = MIGRATION.replace("0001_init", "0003_last")
            self.write(later, "select 3;\n")
            t1 = self.commit("story2: a migration")
            self.write(later, "select 33;\n")
            t2 = self.commit("story2: reworked")
            self.write(later, "select 3;\n")
            self.commit("story2: back to the first version")
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--no-ff", "--no-edit", "story2")
            self.git("checkout", "-q", "-B", "feature", t1)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-ff", "--no-edit", t2)
            merge = self.git("rev-parse", "HEAD")
            self.assertEqual((self.repo / later).read_text(), "select 33;\n")
            self.assertRefused(self.judge(), f"merge {merge[:12]}", "DB-1", later)
        with self.subTest("git's clean merge of a landed commit brings an .env file main no longer holds"):
            self.git("checkout", "-q", "main")
            self.git("checkout", "-q", "-b", "story3")
            self.write(".env", "X=1\n")
            u1 = self.commit("story3: an .env file (merged past the red check)")
            (self.repo / ".env").unlink()
            self.commit("story3: the .env file out")
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--no-ff", "--no-edit", "story3")
            self.git("checkout", "-q", "-B", "feature", fork)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-ff", "--no-edit", u1)
            merge = self.git("rev-parse", "HEAD")
            (self.repo / ".env").unlink()
            self.commit("the .env file out")
            self.assertRefused(self.judge(), f"merge {merge[:12]}", "SEC-2", ".env")
        with self.subTest("git's clean merge of a landed commit's migration_lock.toml is not held to main's copy"):
            lock = MIGRATION.replace("0001_init/migration.sql", "migration_lock.toml")
            self.git("checkout", "-q", "main")
            self.git("checkout", "-q", "-b", "story4")
            self.write(lock, 'provider = "postgresql"\n')
            v1 = self.commit("story4: a lock file")
            self.write(lock, 'provider = "postgresql"\n# reworked\n')
            self.commit("story4: the lock file reworked")
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--no-ff", "--no-edit", "story4")
            self.git("checkout", "-q", "-B", "feature", fork)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-ff", "--no-edit", v1)
            self.assertEqual((self.repo / lock).read_text(), 'provider = "postgresql"\n')
            self.assertPasses(self.judge())
        with self.subTest("a clean merge of main's tip passes, and after main moves on"):
            self.git("checkout", "-q", "-B", "feature", fork)
            self.write("src/a.ts", "export const a = 1;\n")
            self.commit("work")
            self.git("merge", "-q", "--no-ff", "--no-edit", "main")
            self.assertPasses(self.judge())
            self.git("checkout", "-q", "main")
            self.write("README.md", "hello again\n")
            self.commit("main moves on")
            self.git("checkout", "-q", "feature")
            self.assertPasses(self.judge())

if __name__ == "__main__":
    unittest.main()
