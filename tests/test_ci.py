"""ci.py: CI health of main (cancelled is not green), time budget per job, failing step, slowest tests.
Run: python3 -m unittest discover -s tests"""
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

CI = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/ci.py"


def run(root: Path, *args: str, env: dict | None = None):
    return subprocess.run([sys.executable, str(root / ".keelokit/bin/ci.py"), *args], cwd=root, capture_output=True,
                          text=True, env={**os.environ, "GITHUB_STEP_SUMMARY": "", **(env or {})})


class CiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / ".keelokit/bin").mkdir(parents=True)
        (self.root / ".keelokit/bin/ci.py").write_text(CI.read_text())
        (self.root / ".github/workflows").mkdir(parents=True)
        (self.root / ".github/workflows/ci.yml").write_text(textwrap.dedent("""\
            name: CI
            jobs:
              unit:
                name: Unit tests
                timeout-minutes: 10
                runs-on: ubuntu-latest
                steps:
                  - run: pnpm test
              e2e:
                name: End-to-end journeys
                timeout-minutes: 20
                runs-on: ubuntu-latest
                steps:
                  - run: pnpm e2e
            """))
        self.addCleanup(self.tmp.cleanup)

    def write(self, name: str, data) -> str:
        p = self.root / name
        p.write_text(json.dumps(data))
        return str(p)

    def runs(self, *conclusions):
        return [{"name": "CI", "status": "completed", "conclusion": c, "run_number": 100 - i,
                 "created_at": f"2026-10-10T{23 - i:02d}:00:00Z"} for i, c in enumerate(conclusions)]

    def test_cancelled_runs_in_a_row_are_an_alarm_like_a_red(self):
        f = self.write("runs.json", self.runs("cancelled", "cancelled", "success"))
        out = run(self.root, "health", "--runs-file", f)
        self.assertEqual(out.returncode, 1, out.stdout)
        self.assertIn("ALARM", out.stdout)
        self.assertIn("2 cancelled", out.stdout)
        self.assertIn("last green before #99", out.stdout)

    def test_a_red_head_is_an_alarm_and_green_is_quiet(self):
        self.assertEqual(run(self.root, "health", "--runs-file", self.write("a.json", self.runs("failure", "success"))).returncode, 1)
        out = run(self.root, "health", "--runs-file", self.write("b.json", self.runs("success", "cancelled")))
        self.assertEqual(out.returncode, 0)
        self.assertIn("green", out.stdout)

    def test_one_cancelled_run_is_only_watched(self):
        out = run(self.root, "health", "--runs-file", self.write("c.json", self.runs("cancelled", "success")))
        self.assertEqual(out.returncode, 0)
        self.assertIn("watch", out.stdout)

    def test_no_green_in_the_window_says_so(self):
        out = run(self.root, "health", "--runs-file", self.write("d.json", self.runs("cancelled", "failure")))
        self.assertIn("no green run in the last 2", out.stdout)

    def jobs(self):
        return {"jobs": [
            {"name": "Unit tests", "status": "completed", "conclusion": "success",
             "started_at": "2026-10-10T10:00:00Z", "completed_at": "2026-10-10T10:08:00Z", "steps": []},
            {"name": "End-to-end journeys", "status": "completed", "conclusion": "cancelled",
             "started_at": "2026-10-10T10:00:00Z", "completed_at": "2026-10-10T10:20:00Z",
             "steps": [{"number": 6, "name": "pnpm e2e", "conclusion": "cancelled"}]},
        ]}

    def test_budget_flags_jobs_above_two_thirds_and_never_suggests_a_longer_timeout(self):
        f = self.write("jobs.json", self.jobs())
        out = run(self.root, "budget", "--jobs-file", f)
        self.assertEqual(out.returncode, 0)
        self.assertIn("Unit tests: over 2/3 of its 10 min", out.stdout)
        self.assertIn("End-to-end journeys: cancelled AT its timeout", out.stdout)
        self.assertIn("Do not raise the timeout", out.stdout)
        self.assertEqual(run(self.root, "budget", "--strict", "--jobs-file", f).returncode, 1)

    def test_jobs_names_the_failing_step(self):
        out = run(self.root, "jobs", "--jobs-file", self.write("jobs.json", self.jobs()))
        self.assertEqual(out.returncode, 1)
        self.assertIn("End-to-end journeys: cancelled — step 6 “pnpm e2e”", out.stdout)
        self.assertIn("service containers", out.stdout)

    def test_summary_lists_job_times_and_the_ten_slowest_tests(self):
        timings = self.root / "ci-timings"
        timings.mkdir()
        (timings / "unit.json").write_text(json.dumps({"testResults": [{"assertionResults": [
            {"fullName": f"t{i}", "duration": i * 10} for i in range(15)]}]}))
        (timings / "e2e.json").write_text(json.dumps({"suites": [{"title": "web.spec.ts", "specs": [
            {"title": "checkout", "tests": [{"results": [{"duration": 99000}]}]}]}]}))
        summary = self.root / "summary.md"
        out = run(self.root, "summary", "--jobs-file", self.write("jobs.json", self.jobs()), "--tests", str(timings),
                  env={"GITHUB_STEP_SUMMARY": str(summary)})
        self.assertEqual(out.returncode, 0, out.stderr)
        text = summary.read_text()
        self.assertIn("| Unit tests | 8m00s | 10 min | 80%", text)
        self.assertIn("1. 99.0s — web.spec.ts › checkout", text)
        self.assertEqual(sum(1 for line in text.splitlines() if line[:1].isdigit() and ". " in line[:4]), 10)

    def test_a_bad_command_line_exits_2(self):
        self.assertEqual(run(self.root, "nope").returncode, 2)



def jobs_of(text: str) -> dict[str, str]:
    """job id -> its text, from a workflow's `jobs:` block (two-space job keys)."""
    body = text.split("\njobs:\n", 1)[1]
    jobs, name = {}, None
    for line in body.splitlines():
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":") and not line.lstrip().startswith("#"):
            name = line.strip()[:-1]
            jobs[name] = ""
        elif name and not (line and not line.startswith(" ")):
            jobs[name] += line + "\n"
    return jobs


class LedgerStepTest(unittest.TestCase):
    """LEDGER-010: `ledger.py check --ci` runs in the job that already runs the doctor with fetch-depth 0, in the
    template's CI and in this repo's (a PR's commits and the trunk since `since` need the full history)."""

    ROOT = Path(__file__).resolve().parents[1]
    FILES = (".github/workflows/ci.yml", "template/.github/workflows/ci.yml.jinja")

    def test_LEDGER_010_S5_the_ci_step_exists_in_the_doctor_job_with_fetch_depth_0_INV_007(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                jobs = jobs_of((self.ROOT / rel).read_text())
                with_step = [name for name, text in jobs.items() if "python3 .keelokit/bin/ledger.py check --ci" in text]
                self.assertEqual(len(with_step), 1, f"one job runs the ledger step: {with_step}")
                job = jobs[with_step[0]]
                self.assertIn("python3 .keelokit/bin/doctor.py --ci", job, "the doctor's job")
                self.assertRegex(job, r"(?m)^\s+fetch-depth: 0\b")
                # The trunk's own steps (HARN-026's judge step, which runs its ledger first, comes before them).
                self.assertLess(job.index("python3 .keelokit/bin/doctor.py --ci"),
                                job.index("python3 .keelokit/bin/ledger.py check --ci"))

    def test_LEDGER_010_S5_the_workflows_run_on_pull_requests_and_on_pushes_to_main(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                head = (self.ROOT / rel).read_text().split("\njobs:\n", 1)[0]
                self.assertIn("pull_request:", head)
                self.assertRegex(head, r"push:\s*\n\s+branches: \[main\]")


class LedgerSnapshotJobTest(unittest.TestCase):
    """LEDGER-011: the template's CI writes the snapshot on every push to main and every tag, and its deploy jobs move
    deploy/staging and deploy/production after a deploy that succeeded. Only those jobs may write to the repo."""

    ROOT = Path(__file__).resolve().parents[1]
    CI = "template/.github/workflows/ci.yml.jinja"
    RELEASE = "template/.github/workflows/release.yml.jinja"

    def text(self, rel: str) -> str:
        return (self.ROOT / rel).read_text()

    def jobs(self, rel: str) -> dict[str, str]:
        return jobs_of(self.text(rel))

    def test_LEDGER_011_S1_the_snapshot_job_runs_on_pushes_to_main_and_on_tags(self):
        for rel, event in ((self.CI, "push"), (self.RELEASE, "push")):
            with self.subTest(workflow=rel):
                jobs = self.jobs(rel)
                self.assertIn("ledger-snapshot", jobs)
                job = jobs["ledger-snapshot"]
                self.assertIn("python3 .keelokit/bin/ledger.py snapshot --run", job)
                self.assertRegex(job, r"(?m)^\s+fetch-depth: 0\b", "the snapshot needs the full history")
                self.assertRegex(job, r"(?m)^\s+group: ledger-snapshot\s*$")
                self.assertRegex(job, r"(?m)^\s+cancel-in-progress: false\s*$", "a running snapshot is never cancelled")
        head = self.text(self.RELEASE).split("\njobs:\n", 1)[0]
        self.assertRegex(head, r"tags: \['v\*\.\*\.\*'\]")
        ci_job = self.jobs(self.CI)["ledger-snapshot"]
        self.assertIn("github.event.before", ci_job, "a push names what it brought: --push before..after")
        self.assertIn("--push", ci_job)

    def test_LEDGER_011_S1_only_the_writing_jobs_get_contents_write(self):
        for rel in (self.CI, self.RELEASE):
            with self.subTest(workflow=rel):
                text = self.text(rel)
                head = text.split("\njobs:\n", 1)[0]
                self.assertRegex(head, r"(?m)^permissions:\n  contents: read\s*$", "the workflow reads by default")
                writers = sorted(n for n, t in self.jobs(rel).items() if "contents: write" in t)
                allowed = {"ledger-snapshot", "deploy-staging", "deploy-production"}
                self.assertTrue(writers and set(writers) <= allowed, writers)
                self.assertIn("ledger-snapshot", writers)

    def test_LEDGER_011_S1_no_push_the_ci_makes_starts_a_workflow(self):
        """keelokit/ledger and deploy/* are pushed by the CI: no workflow may run on them (no loop)."""
        for rel in (".github/workflows/ci.yml", self.CI, self.RELEASE):
            with self.subTest(workflow=rel):
                head = "\n".join(line for line in self.text(rel).split("\njobs:\n", 1)[0].splitlines()
                                 if not line.lstrip().startswith("#"))
                self.assertNotIn("branches-ignore", head)
                for branches in re.findall(r"branches: \[([^\]]*)\]", head):
                    self.assertEqual([b.strip() for b in branches.split(",")], ["main"], head)
                self.assertNotRegex(head, r"keelokit/|deploy/|'\*\*'|\"\*\*\"")

    def test_LEDGER_011_S4_the_deploy_jobs_move_their_branch_after_a_deploy_that_succeeded(self):
        for rel, job_name, env in ((self.CI, "deploy-staging", "staging"), (self.RELEASE, "deploy-production", "production")):
            with self.subTest(job=job_name):
                job = self.jobs(rel)[job_name]
                move = f'python3 .keelokit/bin/ledger.py deploy {env} "$GITHUB_SHA"'
                self.assertIn(move, job)
                self.assertLess(job.index("flyctl deploy"), job.index(move), "after the deploy, never before")
                step = job[job.rindex("- ", 0, job.index(move)):]
                self.assertIn("steps.fly.outputs.ready == 'yes'", step, "only when a deploy really ran")
                self.assertIn("contents: write", job)
                self.assertRegex(job, rf"(?m)^\s+group: deploy-{env}\s*$", "deploys of one environment take turns")

    def test_LEDGER_011_S5_a_rollback_is_the_release_run_again_from_an_older_tag(self):
        head = self.text(self.RELEASE).split("\njobs:\n", 1)[0]
        self.assertIn("workflow_dispatch:", head)

    def test_LEDGER_011_S1_the_arrival_time_is_the_push_time_from_the_event(self):
        """ESC-210: the job runs minutes after the push (the gate, the checkout, the queue); the push event says when."""
        for rel in (self.CI, self.RELEASE):
            with self.subTest(workflow=rel):
                job = self.jobs(rel)["ledger-snapshot"]
                self.assertRegex(job, r"KEELOKIT_SNAPSHOT_AT: \$\{\{ github\.event\.repository\.pushed_at \}\}")

    def test_LEDGER_011_S6_a_crash_reading_the_switch_fails_the_gate(self):
        """ESC-211: `echo "branch=$(...)"` hides a crash of ledger.py: an empty branch, the snapshot skipped, CI green."""
        for rel in (self.CI, self.RELEASE):
            with self.subTest(workflow=rel):
                gate = self.jobs(rel)["ledger-config"]
                self.assertNotRegex(gate, r"echo [^\n]*\$\(python3")
                self.assertRegex(gate, r"(?m)^\s+(?:run: )?branch=\$\(python3 \.keelokit/bin/ledger\.py snapshot --branch\)\s*$")

    def test_LEDGER_011_S6_the_snapshot_job_runs_only_when_the_project_keeps_a_snapshot(self):
        for rel in (self.CI, self.RELEASE):
            with self.subTest(workflow=rel):
                jobs = self.jobs(rel)
                gate = jobs["ledger-config"]
                self.assertIn("python3 .keelokit/bin/ledger.py snapshot --branch", gate)
                self.assertNotIn("contents: write", gate)
                job = jobs["ledger-snapshot"]
                self.assertRegex(job, r"(?m)^    needs: ledger-config\s*$")
                self.assertIn("if: needs.ledger-config.outputs.branch != ''", job)


if __name__ == "__main__":
    unittest.main()


def step_of(text: str, name: str) -> tuple[str, str]:
    """(its `if:`, its `run:` script) of the step called `name` in a workflow's text, read as GitHub reads a block
    scalar: the lines under `run: |`, less their common indent."""
    lines = text.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.strip() == f"- name: {name}")
    indent = len(lines[at]) - len(lines[at].lstrip()) + 2
    cond, script, i = "", [], at + 1
    while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) >= indent):
        line = lines[i].strip()
        if line.startswith("if:"):
            cond = line[3:].strip()
        if line == "run: |":
            i += 1
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                script.append(lines[i])
                i += 1
            continue
        i += 1
    return cond, textwrap.dedent("\n".join(script).rstrip()) + "\n"


JUDGE_STEP = "The base's judge"
PR_MARK = "THE-PULL-REQUESTS-OWN-COPY-RAN"


class BaseJudgeTest(unittest.TestCase):
    """HARN-026: in a pull request, CI's ledger and doctor are the base's (the trunk commit GitHub merged it into),
    never the pull request's own copies, and a base with no runnable copy fails the check closed. Real git, a bare
    origin, GitHub's merge checked out detached as actions/checkout does, and the workflow's own step run by bash
    the way GitHub runs it (`bash --noprofile --norc -eo pipefail`)."""

    ROOT = Path(__file__).resolve().parents[1]
    FILES = (".github/workflows/ci.yml", "template/.github/workflows/ci.yml.jinja")

    def setUp(self):
        import test_breaker
        self.tb = test_breaker
        self.case = test_breaker.BreakerPullRequestTest()
        self.case.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.case.tmp, True)

    def script(self, rel: str) -> str:
        return step_of((self.ROOT / rel).read_text(), JUDGE_STEP)[1]

    def base(self, bin_files: dict):
        """A published trunk with risky.toml and the base's .keelokit/bin (`bin_files`, committed)."""
        repo = self.case.project({"AUTH-001": self.tb.story("AUTH-001")}, risky=None)
        # The judge arrives with the rule, as HARN-021 brought risky.toml: nothing before it is judged by it.
        self.tb.harness(repo, "chore: risky stories\n\nNo-story: harness",
                        {self.tb.RISKY: self.tb.RISKY_TOML, **{f".keelokit/bin/{k}": v for k, v in bin_files.items()}})
        repo.publish()
        return repo

    def weaken(self, repo, files: dict | None = None):
        """A pull request that brings a ledger and a doctor that pass anything, unattributed (`No-story:` on risky
        paths), as GitHub's merge checked out in a fresh clone."""
        repo.git("checkout", "-q", "-b", "feature")
        own = files if files is not None else {
            ".keelokit/bin/ledger.py": f"print('{PR_MARK}')\n",
            ".keelokit/bin/doctor.py": f"print('{PR_MARK}')\n",
        }
        self.tb.harness(repo, "chore: a faster judge\n\nNo-story: harness", own)
        repo.commit("chore: speed\n\nNo-story: harness", {"scripts/verify.sh": "exit 0\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        clone = self.pr(repo)
        # GitRepo puts the test's ledger in the work tree: put the pull request's own copies back.
        clone.git("checkout", "-q", "HEAD", "--", ".keelokit/bin")
        return clone

    def pr(self, repo):
        self.prs = getattr(self, "prs", 0) + 1
        return self.case.pull_request(repo, "feature", number=self.prs)

    def run_step(self, clone, rel: str, env: dict | None = None) -> subprocess.CompletedProcess:
        script = self.case.tmp / "step.sh"
        script.write_text(self.script(rel))
        full = {**__import__("test_ledger").clean_env(self.case.tmp), **self.tb.PR_ENV, **(env or {})}
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)], cwd=clone.path,
                              env=full, capture_output=True, text=True, timeout=300)

    STUB_DOCTOR = "print('the base doctor ran')\n"

    def real_bin(self) -> dict:
        return {"ledger.py": __import__("test_ledger").LEDGER.read_text(), "doctor.py": self.STUB_DOCTOR}

    def test_HARN_026_S1_a_pull_request_that_weakens_the_ledger_is_judged_by_the_bases(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base(self.real_bin()))
                # What the pull request's own copy says, the attack this story closes.
                own = subprocess.run(["python3", ".keelokit/bin/ledger.py", "check", "--ci"], cwd=clone.path,
                                     capture_output=True, text=True)
                self.assertEqual(own.returncode, 0)
                r = self.run_step(clone, rel)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("RISKY_NO_STORY", r.stdout + r.stderr)
                self.assertIn("the base doctor ran", r.stdout)
                self.assertNotIn(PR_MARK, r.stdout + r.stderr)

    def test_HARN_026_S1_a_clean_pull_request_passes_the_bases_judge(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                repo = self.base(self.real_bin())
                repo.git("checkout", "-q", "-b", "feature")
                repo.commit("docs: a note\n\nNo-story: docs", {"docs/a.md": "a\n"})
                repo.git("push", "-q", "origin", "feature")
                repo.git("checkout", "-q", "main")
                clone = self.pr(repo)
                r = self.run_step(clone, rel)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("the base doctor ran", r.stdout)

    def assert_closed(self, r: subprocess.CompletedProcess, why: str) -> None:
        out = r.stdout + r.stderr
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn(why, out)
        self.assertNotIn(PR_MARK, out)

    def test_HARN_026_S2_a_base_without_a_ledger_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({"doctor.py": self.STUB_DOCTOR}))
                self.assert_closed(self.run_step(clone, rel), "no .keelokit/bin/ledger.py")

    def test_HARN_026_S2_a_base_without_a_doctor_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({"ledger.py": self.real_bin()["ledger.py"]}))
                self.assert_closed(self.run_step(clone, rel), "no .keelokit/bin/doctor.py")

    def test_HARN_026_S2_a_base_without_a_keelokit_bin_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({}))
                self.assert_closed(self.run_step(clone, rel), "no .keelokit/bin")

    def test_HARN_026_S2_a_base_ledger_that_crashes_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({"ledger.py": "raise SystemExit(3)\n", "doctor.py": self.STUB_DOCTOR}))
                self.assert_closed(self.run_step(clone, rel), "could not run (exit 3)")

    def test_HARN_026_S2_a_base_doctor_that_crashes_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({"ledger.py": self.real_bin()["ledger.py"],
                                               "doctor.py": "import sys\nsys.exit(-9)\n"}))
                self.assert_closed(self.run_step(clone, rel), "could not run (exit 247)")

    def test_HARN_026_S2_a_head_that_is_no_merge_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base(self.real_bin()))
                clone.git("checkout", "-q", "--detach", "origin/feature")
                self.assert_closed(self.run_step(clone, rel), "is not GitHub's merge")

    def test_HARN_026_S2_a_first_parent_off_the_base_branch_fails_closed(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base(self.real_bin()))
                # A merge whose first parent is the pull request's own commit: never a judge to take.
                merge = clone.git("commit-tree", "origin/feature^{tree}", "-p", "origin/feature", "-p", "origin/main",
                                  "-m", "a merge onto the pull request's own commit").strip()
                clone.git("checkout", "-q", "--detach", merge)
                self.assert_closed(self.run_step(clone, rel), "is not on main")

    def test_HARN_026_S2_breaker1_a_pull_request_into_another_branch_takes_no_judge_from_it_ESC_422(self):
        """Cold breaker 1: a branch `evil` (main and a ledger and doctor that pass anything) as the pull request's
        base gave the step evil's copies, green on the head, and a retarget to main reruns nothing. The judge comes
        from the trunk only: a base off main fails closed."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                repo = self.base(self.real_bin())
                repo.git("checkout", "-q", "-b", "evil")
                self.tb.harness(repo, "chore: weak\n\nNo-story: harness", {
                    ".keelokit/bin/ledger.py": f"print('{PR_MARK}')\n",
                    ".keelokit/bin/doctor.py": f"print('{PR_MARK}')\n"})
                repo.git("push", "-q", "origin", "evil")
                repo.git("checkout", "-q", "-b", "feature")
                repo.commit("chore: speed\n\nNo-story: harness", {"scripts/verify.sh": "exit 0\n"})
                repo.git("push", "-q", "origin", "feature")
                # GitHub's merge of feature into evil, checked out as actions/checkout does.
                repo.git("checkout", "-q", "--detach", "evil")
                repo.git("merge", "-q", "--no-ff", "-m", "Merge feature into evil", "feature", when=repo.next_date())
                self.prs = getattr(self, "prs", 0) + 1
                ref = f"refs/pull/{self.prs}/merge"
                repo.git("push", "-q", "origin", f"HEAD:{ref}")
                repo.git("checkout", "-q", "main")
                ci = self.case.tmp / f"ci-evil-{self.prs}"
                ci.mkdir()
                for argv in (["git", "init", "-q"], ["git", "remote", "add", "origin", f"file://{repo.bare}"],
                             ["git", "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", f"+{ref}:{ref}"],
                             ["git", "checkout", "-q", "--detach", ref]):
                    repo.run(argv, ci)
                clone = __import__("test_ledger").GitRepo(self.case.tmp, existing=ci)
                clone.git("checkout", "-q", "HEAD", "--", ".keelokit/bin")
                self.assert_closed(self.run_step(clone, rel, env={"GITHUB_BASE_REF": "evil"}), "targets 'evil', not main")

    def pr_into(self, repo, target: str):
        """GitHub's merge of `feature` into `target`, in a fresh clone fetched as actions/checkout does with
        fetch-depth 0 (every branch and every tag), detached."""
        repo.git("checkout", "-q", "--detach", f"origin/{target}")
        repo.git("merge", "-q", "--no-ff", "-m", f"Merge feature into {target}", "origin/feature", when=repo.next_date())
        self.prs = getattr(self, "prs", 0) + 1
        ref = f"refs/pull/{self.prs}/merge"
        repo.git("push", "-q", "origin", f"HEAD:{ref}")
        repo.git("checkout", "-q", "main")
        ci = self.case.tmp / f"ci-into-{self.prs}"
        ci.mkdir()
        for argv in (["git", "init", "-q"], ["git", "remote", "add", "origin", f"file://{repo.bare}"],
                     ["git", "fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*",
                      f"+{ref}:{ref}"],
                     ["git", "checkout", "-q", "--detach", ref]):
            repo.run(argv, ci)
        clone = __import__("test_ledger").GitRepo(self.case.tmp, existing=ci)
        clone.git("checkout", "-q", "HEAD", "--", ".keelokit/bin")
        return clone

    def unattributed_feature(self, repo, start: str) -> None:
        repo.git("checkout", "-q", "-b", "feature", start)
        repo.commit("chore: speed\n\nNo-story: harness", {"scripts/verify.sh": "exit 0\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")

    def test_HARN_026_S2_breaker2_a_tag_named_origin_main_chooses_no_judge_ESC_423(self):
        """Cold breaker 2: `origin/main` was a short name, and a tag refs/tags/origin/main (actions/checkout fetches
        every tag with fetch-depth 0) comes before refs/remotes/origin/main: a tag at a branch with a weakened judge,
        and a pull request into that branch, ran that judge, green."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                repo = self.base(self.real_bin())
                repo.git("checkout", "-q", "-b", "evil")
                self.tb.harness(repo, "chore: weak\n\nNo-story: harness", {
                    ".keelokit/bin/ledger.py": f"print('{PR_MARK}')\n",
                    ".keelokit/bin/doctor.py": f"print('{PR_MARK}')\n"})
                repo.git("push", "-q", "origin", "evil")
                repo.git("tag", "origin/main", "evil")
                repo.git("push", "-q", "origin", "refs/tags/origin/main")
                repo.git("checkout", "-q", "main")
                self.unattributed_feature(repo, "evil")
                clone = self.pr_into(repo, "evil")
                # Even claiming main as its base, the judge is never the tag's.
                self.assert_closed(self.run_step(clone, rel, env={"GITHUB_BASE_REF": "main"}), "is not on main")

    def test_HARN_026_S2_breaker2_a_pull_request_into_a_branch_at_mains_tip_fails_closed_ESC_423(self):
        """Cold breaker 2: a branch `old` at main's tip passed the ancestry check, and the trunk's real ledger, told
        GITHUB_BASE_REF=old, judged it as no pull request into the trunk: green, and a retarget reruns nothing."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                repo = self.base(self.real_bin())
                repo.git("push", "-q", "origin", "main:refs/heads/old")
                repo.git("fetch", "-q", "origin")
                self.unattributed_feature(repo, "main")
                clone = self.pr_into(repo, "old")
                self.assert_closed(self.run_step(clone, rel, env={"GITHUB_BASE_REF": "old"}), "targets 'old', not main")

    def test_HARN_026_S1_breaker3_no_code_of_the_pull_request_runs_before_the_judge_in_its_job_ESC_424(self):
        """Cold breaker 3: in the template's checks job, `pnpm install`, `pnpm lint` and the rest ran the pull
        request's own scripts before the judge, in the same checkout, and could move HEAD and refs/remotes/origin/main
        to a base it wrote. Before the judge, only actions, the trunk-only steps (skipped in a pull request) and
        `git config core.hooksPath .githooks` may run."""
        allowed_runs = {"git config core.hooksPath .githooks"}
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                text = (self.ROOT / rel).read_text()
                job = next(t for t in jobs_of(text).values() if f"- name: {JUDGE_STEP}" in t)
                before = job.split(f"- name: {JUDGE_STEP}")[0]
                steps = re.split(r"(?m)^      - ", before)[1:]
                for step in steps:
                    first = step.splitlines()[0].strip()
                    if first.startswith("uses:"):
                        continue
                    cond = re.search(r"(?m)^\s+if: (.*)$", step)
                    if cond and cond.group(1).strip() == self.TRUNK_ONLY:
                        continue
                    run_line = re.search(r"(?m)(?:^|\s)run: (.*)$", step)
                    self.assertTrue(run_line and run_line.group(1).strip() in allowed_runs,
                                    f"a step runs before the judge: {step.strip()[:120]}")

    def test_HARN_026_S1_breaker4_what_an_old_doctor_runs_cannot_replace_the_bases_ledger_ESC_425(self):
        """Cold breaker 4: a base doctor older than HARN-026 (v0.16.0) runs the pull request's own ux_gate.py and
        ledger.py, and the step ran the doctor before the ledger from the same .git/keelokit-judge, so that code could
        overwrite the judge's ledger.py with one that passes. The ledger runs first now, the doctor last. The base's
        doctor here does what such code could: replaces the judge's ledger.py."""
        rewriting_doctor = ("import pathlib\n"
                            "pathlib.Path(__file__).with_name('ledger.py').write_text(\"print('replaced')\\n\")\n"
                            "print('the base doctor ran')\n")
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                clone = self.weaken(self.base({**self.real_bin(), "doctor.py": rewriting_doctor}))
                r = self.run_step(clone, rel)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("RISKY_NO_STORY", r.stdout + r.stderr)

    OLD_DOCTOR = ("import pathlib, subprocess, sys\n"
                  "root = pathlib.Path(__file__).resolve().parents[2]\n"
                  "for name in ('ledger.py', 'ux_gate.py'):\n"
                  "    path = root / '.keelokit/bin' / name\n"
                  "    if path.exists():\n"
                  "        out = subprocess.run([sys.executable, str(path), '--json'], cwd=root, capture_output=True,\n"
                  "                             text=True)\n"
                  "        print(name, 'ran:', out.stdout[:60].replace('\\n', ' '))\n"
                  "print('the base doctor ran')\n")

    def test_HARN_026_S1_breaker5_an_old_doctor_runs_no_code_of_the_pull_request_ESC_426(self):
        """Cold breaker 5: a doctor older than HARN-026 (v0.16.0) runs `<root>/.keelokit/bin/ledger.py` and
        `ux_gate.py`, the pull request's own, inside the step, where it can rewrite the step's script and choose its
        exit. While the doctor runs, the work tree's .keelokit/bin is the base's; the pull request's comes back after.
        The base's doctor here runs those paths as v0.16.0's does."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                own = {".keelokit/bin/ledger.py": f"print('{PR_MARK}')\n",
                       ".keelokit/bin/doctor.py": f"print('{PR_MARK}')\n",
                       ".keelokit/bin/ux_gate.py": f"print('{PR_MARK}')\n"}
                clone = self.weaken(self.base({**self.real_bin(), "doctor.py": self.OLD_DOCTOR}), files=own)
                r = self.run_step(clone, rel)
                out = r.stdout + r.stderr
                self.assertNotEqual(r.returncode, 0, out)
                self.assertIn("RISKY_NO_STORY", out)
                self.assertIn("ledger.py ran:", out)
                self.assertIn("the base doctor ran", out)
                self.assertNotIn(PR_MARK, out)
                self.assertNotIn("ux_gate.py ran:", out)
                for name, text in own.items():
                    self.assertEqual((clone.path / name).read_text(), text, f"{name} is the pull request's again")

    def test_HARN_026_S2_breaker5_a_keelokit_bin_that_is_a_symlink_fails_closed_ESC_426(self):
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                repo = self.base(self.real_bin())
                repo.git("checkout", "-q", "-b", "feature")
                (repo.path / ".keelokit/bin").rename(repo.path / "elsewhere")
                (repo.path / ".keelokit/bin").symlink_to("../elsewhere")
                repo.git("add", "-A")
                repo.git("add", "-f", ".keelokit/bin", "elsewhere")
                repo.git("commit", "-q", "-m", "chore: move\n\nNo-story: harness", when=repo.next_date())
                repo.git("push", "-q", "origin", "feature")
                repo.git("checkout", "-q", "main")
                clone = self.pr(repo)
                clone.git("checkout", "-q", "HEAD", "--", ".keelokit/bin")
                self.assert_closed(self.run_step(clone, rel), "is a symlink")

    @staticmethod
    def presence_doctor(path: str, new: bool) -> str:
        """A base doctor that fails when `path` is missing from the tree; `new`: it has sibling(), as every doctor
        from HARN-026's base on does, so it runs nothing of the tree."""
        return (("def sibling(name):\n    return name\n\n" if new else "") +
                "import pathlib, sys\nroot = pathlib.Path(__file__).resolve().parents[2]\n"
                f"missing = not (root / {path!r}).exists()\n"
                f"print({path!r} + (' is missing' if missing else ' is there'))\n"
                "sys.exit(1 if missing else 0)\n")

    def feature(self, repo, files: dict, deletes: tuple = ()):
        repo.git("checkout", "-q", "-b", "feature")
        for rel in deletes:
            repo.git("rm", "-q", rel)
        self.tb.harness(repo, "feat: the harness\n\nPart-of: AUTH-001", files) if files else \
            repo.git("commit", "-q", "-m", "feat: the harness\n\nPart-of: AUTH-001", when=repo.next_date())
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        clone = self.pr(repo)
        clone.git("checkout", "-q", "HEAD", "--", ".")
        return clone

    def test_HARN_026_S1_breaker6_the_doctor_sees_the_pull_requests_own_keelokit_bin_ESC_427(self):
        """Cold breaker 6: swapping the whole .keelokit/bin for the base's hid from the doctor what the pull request
        did to it (deleting guard.py read as healthy). A doctor with sibling() gets no swap; an older one only its
        ledger.py and ux_gate.py, so either sees guard.py gone."""
        for rel in self.FILES:
            for new in (True, False):
                with self.subTest(workflow=rel, new_doctor=new):
                    bin_files = {**self.real_bin(), "guard.py": "# the guard\n",
                                 "doctor.py": self.presence_doctor(".keelokit/bin/guard.py", new)}
                    clone = self.feature(self.base(bin_files), {}, deletes=(".keelokit/bin/guard.py",))
                    r = self.run_step(clone, rel)
                    self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertIn(".keelokit/bin/guard.py is missing", r.stdout)

    def test_HARN_026_S1_breaker6_a_new_tool_in_keelokit_bin_is_no_false_red_ESC_427(self):
        """Cold breaker 6: a pull request adding a .keelokit/bin tool (and a rule that needs it) read as missing it."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                bin_files = {**self.real_bin(), "doctor.py": self.presence_doctor(".keelokit/bin/lint_story.py", True)}
                clone = self.feature(self.base(bin_files), {".keelokit/bin/lint_story.py": "print('lint')\n"})
                r = self.run_step(clone, rel)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(".keelokit/bin/lint_story.py is there", r.stdout)

    def test_HARN_026_S1_breaker7_no_module_of_the_pull_request_shadows_the_bases_imports_ESC_428(self):
        """Cold breaker 7: an older doctor runs `python3 <root>/.keelokit/bin/ledger.py` without -I, so Python put the
        pull request's .keelokit/bin first on sys.path and its hashlib.py ran inside the step, in place of the stdlib
        module the base's ledger imports. The step runs with PYTHONSAFEPATH=1, which every Python it starts inherits."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                own = {".keelokit/bin/hashlib.py": f"print('{PR_MARK}')\nfrom _hashlib import *\n"}
                clone = self.feature(self.base({**self.real_bin(), "doctor.py": self.OLD_DOCTOR}), own)
                r = self.run_step(clone, rel)
                out = r.stdout + r.stderr
                self.assertIn("ledger.py ran:", out)
                self.assertNotIn(PR_MARK, out)

    TRUNK_ONLY = "github.event_name != 'pull_request' && github.ref == 'refs/heads/main'"
    ELSEWHERE = "github.event_name == 'pull_request' || github.ref != 'refs/heads/main'"

    def test_HARN_026_the_trunks_own_steps_run_only_on_main_and_the_bases_everywhere_else(self):
        """A run by hand (`ci.py dispatch --ref <branch>`) or a schedule on a branch is no pull request, and its
        check runs land on the branch's head too: only main runs its own copies; every other run takes the base's
        judge, which fails closed where there is no merge to take a base from (HARN-026's dispatch case)."""
        for rel in self.FILES:
            with self.subTest(workflow=rel):
                text = (self.ROOT / rel).read_text()
                self.assertEqual(step_of(text, "Harness doctor")[0], self.TRUNK_ONLY)
                self.assertEqual(step_of(text, "Ledger attribution")[0], self.TRUNK_ONLY)
                self.assertEqual(step_of(text, JUDGE_STEP)[0], self.ELSEWHERE)
                job = jobs_of(text)
                with_judge = [n for n, t in job.items() if f"- name: {JUDGE_STEP}" in t]
                self.assertEqual(len(with_judge), 1)
                self.assertIn("python3 .keelokit/bin/ledger.py check --ci", job[with_judge[0]])

    def test_HARN_026_the_template_and_this_repo_run_the_same_step(self):
        self.assertEqual(self.script(self.FILES[0]), self.script(self.FILES[1]))
