"""HARN-029: in a pull request the base's doctor reads its own switches from the trunk, and asks whether a sibling tool
exists next to itself, never in the pull request's tree. Each test builds a trunk, a pull request branch, GitHub's merge
of it (a detached HEAD whose first parent is refs/remotes/origin/main) and the judge as CI's step "The base's judge"
makes it (`git archive <base>:.keelokit/bin` into .git/keelokit-judge/), then runs that judge as a pull request and, as
the control, the same merge as a local run (which reads the tree, as before).
Run: python3 -m unittest discover -s tests"""
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "template/.keelokit/bin"
PR_ENV = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main", "CI": "true"}
CAPTURED_UX = '[gate]\nsurfaces = ["desktop"]\nthemes = ["light"]\n[gate.widths]\ndesktop = [1280]\n'
STORY = """\
+++
id = "{sid}"
epic = "APP"
title = "t"
wave = 1
depends_on = []
touches = [{touches}]
dimensions = ["api"]
+++
```gherkin
Scenario: [S1] works
```
"""


def rule(rid: str, enforcer: str, needs: str = "") -> str:
    return (f'[[rule]]\nid = "{rid}"\nlevel = "MUST"\nrule = "r"\nwhy = "w"\nenforced_by = ["{enforcer}"]\n'
            + (f'needs = ["{needs}"]\n' if needs else ""))


def exception(rid: str) -> str:
    return f'[[exception]]\nrule = "{rid}"\nreason = "r"\napprover = "someone"\nexpires = "permanent"\n'


class SwitchesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for name in ("doctor.py", "ledger.py", "ux_gate.py"):
            self.write(f".keelokit/bin/{name}", (BIN / name).read_text())
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["ui", "web"]\n')
        self.write("apps/web/src/home.tsx", "export {}\n")
        for f in ("product", "domain", "constraints", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_"))}
        self.env.pop("CI", None)
        for cmd in (("init", "-q", "-b", "main"), ("config", "user.email", "t@example.com"), ("config", "user.name", "T")):
            self.git(*cmd)

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def git(self, *args: str) -> str:
        out = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, f"git {' '.join(args)}: {out.stderr}")
        return out.stdout.strip()

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")

    def pull_request(self) -> None:
        """The trunk is committed; the next writes are the pull request's, made by `merge()`."""
        self.commit("trunk")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-qb", "feature")

    def merge(self) -> None:
        """Commit the pull request, check out GitHub's merge of it and lay out the base's judge."""
        self.commit("the pull request")
        self.git("checkout", "-q", "--detach", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        judge = self.root / ".git/keelokit-judge"
        judge.mkdir()
        archive = subprocess.run(["git", "archive", "refs/remotes/origin/main:.keelokit/bin"], cwd=self.root,
                                 capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(judge)], input=archive, check=True)

    def judge(self, pull_request: bool = True) -> str:
        """The base's doctor --ci on the merge: as CI's pull-request step runs it, or (the control) as a local run."""
        env = {**self.env, **PR_ENV} if pull_request else self.env
        out = subprocess.run(["python3", ".git/keelokit-judge/doctor.py", "--ci"], cwd=self.root, env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", out.stdout + out.stderr)
        return out.stdout

    @staticmethod
    def errors(out: str, prefix: str) -> list[str]:
        return [line for line in out.splitlines() if line.startswith(f"  ERROR {prefix}")]

    def ui_change(self) -> None:
        self.write("apps/web/src/home.tsx", "export const changed = 1\n")

    # --- the scenarios of the story ---------------------------------------------------------------------------------
    def test_HARN_029_S1_pull_request_turning_the_ux_gate_off_is_judged_with_it_on(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.pull_request()
        self.write(".keelokit/ux.toml", CAPTURED_UX.replace("[gate]\n", "[gate]\nenabled = false\n"))
        self.ui_change()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"), "the trunk's gate is on")
        self.assertFalse(self.errors(self.judge(pull_request=False), "UX-3:"), "a local run reads the tree's switch")

    def test_HARN_029_S2_pull_request_deleting_ux_gate_is_still_gated(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.pull_request()
        (self.root / ".keelokit/bin/ux_gate.py").unlink()
        self.ui_change()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"), "the judge's own ux_gate.py decides that the gate exists")

    # --- every other switch the doctor reads (the story's audit) ----------------------------------------------------
    def test_HARN_029_S3_pull_request_cannot_narrow_the_ux_gate(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.pull_request()
        self.write(".keelokit/ux.toml", CAPTURED_UX.replace("[gate]\n", '[gate]\nui_paths = ["nothing/**"]\n'))
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["web"]\n')
        self.ui_change()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"), "the trunk's ui_paths decide what is interface")

    def test_HARN_029_S4_ui_trait_on_either_side_makes_the_gate_apply(self):
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["ui", "web"]\n')
        self.pull_request()
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["web"]\n')
        self.ui_change()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"), "the trunk's `ui` trait applies the gate")
        self.assertFalse(self.errors(self.judge(pull_request=False), "UX-3:"))

    def test_HARN_029_S5_pull_request_cannot_excuse_its_own_rule(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.pull_request()
        self.write(".keelokit/exceptions.toml", exception("LOC-1"))
        self.merge()
        out = self.judge()
        self.assertTrue(self.errors(out, "rule LOC-1:"), out)
        self.assertIn("exception for LOC-1 is not in force in this pull request", out)
        self.assertFalse(self.errors(self.judge(pull_request=False), "rule LOC-1:"), "a local run reads the tree's")

    def test_HARN_029_S6_an_exception_the_trunk_holds_still_excuses(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.write(".keelokit/exceptions.toml", exception("LOC-1"))
        self.pull_request()
        self.write("README.md", "docs\n")
        self.merge()
        out = self.judge()
        self.assertFalse(self.errors(out, "rule LOC-1:"), out)
        self.assertTrue([line for line in out.splitlines()
                         if line.startswith("  warn  rule LOC-1:") and line.endswith("(excepted)")], out)

    def test_HARN_029_S7_pull_request_cannot_drop_or_remap_a_rule(self):
        self.write("checks/a.test.ts", "// LOC-1 LOC-2\nit('a', () => {})\n")
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:checks/a.test.ts")
                   + rule("LOC-2", "test:checks/a.test.ts"))
        self.pull_request()
        self.write("checks/b.test.ts", "// LOC-2\nit('b', () => {})\n")
        (self.root / "checks/a.test.ts").unlink()
        self.write(".keelokit/rules.local.toml", rule("LOC-2", "test:checks/b.test.ts"))
        self.merge()
        out = self.judge()
        self.assertTrue(self.errors(out, "rule LOC-1:"), f"the dropped rule is the trunk's:\n{out}")
        self.assertTrue(self.errors(out, "rule LOC-2:"), f"the remapped rule is checked the trunk's way:\n{out}")
        local = self.judge(pull_request=False)
        self.assertFalse(self.errors(local, "rule LOC-1:") + self.errors(local, "rule LOC-2:"), local)

    def test_HARN_029_S8_pull_request_cannot_drop_a_trait_a_rule_needs(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts", needs="web"))
        self.pull_request()
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["ui"]\n')
        self.merge()
        self.assertTrue(self.errors(self.judge(), "rule LOC-1:"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "rule LOC-1:"))

    def test_HARN_029_S9_pull_request_cannot_shrink_a_critical_area(self):
        self.write("apps/web/src/pay.ts", "export {}\n")
        self.write(".keelokit/critical.toml",
                   '[[area]]\nname = "payments"\nwhy = "money"\npaths = ["apps/web/src/pay.ts"]\n')
        self.pull_request()
        (self.root / ".keelokit/critical.toml").unlink()
        self.write("backlog/stories/APP-001-pay.md", STORY.format(sid="APP-001", touches='"apps/web/src/pay.ts"'))
        self.merge()
        self.assertTrue(self.errors(self.judge(), "story APP-001: touches critical area payments"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "story APP-001: touches critical area"))

    def test_HARN_029_S10_pull_request_cannot_declare_its_new_job_ci_only(self):
        self.write("scripts/verify.sh", "step 'Unit' true\n")
        self.write(".github/workflows/ci.yml", "on: [push, pull_request]\njobs:\n  unit:\n    runs-on: x\n"
                                               "    steps:\n      - run: pnpm test\n")
        self.write(".keelokit/verify-map.toml", '[jobs.unit]\nstep = "Unit"\nwhen = "always"\n')
        self.pull_request()
        self.write(".github/workflows/ci.yml", (self.root / ".github/workflows/ci.yml").read_text()
                   + "  deploy:\n    runs-on: x\n    steps:\n      - run: pnpm deploy\n")
        self.write(".keelokit/verify-map.toml", 'ci_only = ["deploy"]\n[jobs.unit]\nstep = "Unit"\nwhen = "always"\n')
        self.merge()
        out = self.judge()
        self.assertTrue(any("CI job 'deploy'" in line for line in self.errors(out, "CI-2:")), out)
        self.assertFalse(self.errors(self.judge(pull_request=False), "CI-2:"))

    def test_HARN_029_S11_pull_request_cannot_switch_the_snapshot_check_off(self):
        self.write(".keelokit/harness/rules.toml", rule("LEDGER-1", "ci:checks"))
        self.write(".github/workflows/ci.yml",
                   "on: [push, pull_request]\njobs:\n  checks:\n    runs-on: x\n    steps:\n"
                   "      - run: python3 .keelokit/bin/ledger.py check --ci\n")
        self.write(".keelokit/state.toml", '[ledger]\nsnapshot = ""\n')
        self.pull_request()
        self.write(".keelokit/state.toml", '[ledger]\nsnapshot = "keelokit/ledger"\n')
        self.write("README.md", "a\n")
        self.merge()
        trunk_off = [line for line in self.judge().splitlines() if "snapshot" in line and "LEDGER-1" in line]
        self.assertTrue(trunk_off, "on in the pull request: checked (the stricter side wins)")
        # and the other way round: the trunk's snapshot is on, the pull request switches it off
        self.git("checkout", "-q", "-B", "main2", "refs/remotes/origin/main")
        self.write(".keelokit/state.toml", '[ledger]\nsnapshot = "keelokit/ledger"\n')
        self.commit("trunk: snapshot on")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-qb", "feature2")
        self.write(".keelokit/state.toml", '[ledger]\nsnapshot = ""\n')
        self.commit("the pull request switches it off")
        self.git("checkout", "-q", "--detach", "main2")
        self.git("merge", "-q", "--no-ff", "-m", "Merge feature2", "feature2")
        out = self.judge()
        self.assertTrue([line for line in out.splitlines() if "snapshot" in line and "ERROR rule LEDGER-1" in line], out)
        self.assertFalse([line for line in self.judge(pull_request=False).splitlines()
                          if "snapshot" in line and "ERROR rule LEDGER-1" in line])

    def test_HARN_029_S12_ledger_is_asked_next_to_the_judge(self):
        self.write("backlog/stories/APP-001-a.md", STORY.format(sid="APP-001", touches='"apps/web/src/home.tsx"'))
        self.pull_request()
        (self.root / ".keelokit/bin/ledger.py").unlink()
        self.merge()
        self.assertNotIn("no .keelokit/bin/ledger.py to read story states from", self.judge())
        self.assertIn("no .keelokit/bin/ledger.py to read story states from", self.judge(pull_request=False))

    # --- fail closed ------------------------------------------------------------------------------------------------
    def test_HARN_029_S13_unreadable_trunk_switches_count_at_their_strictest(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.write(".keelokit/exceptions.toml", "not = valid = toml\n")
        self.write(".keelokit/ux.toml", "[gate\n")
        self.pull_request()
        self.write(".keelokit/exceptions.toml", exception("LOC-1"))
        self.write(".keelokit/ux.toml", CAPTURED_UX.replace("[gate]\n", "[gate]\nenabled = false\n"))
        self.ui_change()
        self.merge()
        out = self.judge()
        self.assertTrue(self.errors(out, "rule LOC-1:"), out)
        self.assertIn("the trunk's .keelokit/exceptions.toml can't be read", out)
        self.assertTrue(self.errors(out, "UX-3:"), f"an unreadable trunk ux.toml: the gate on\n{out}")

    def test_HARN_029_S14_no_trunk_commit_to_read_from_counts_every_switch_at_its_strictest(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.write(".keelokit/exceptions.toml", exception("LOC-1"))
        self.write(".keelokit/ux.toml", CAPTURED_UX.replace("[gate]\n", "[gate]\nenabled = false\n"))
        self.pull_request()
        self.ui_change()
        self.merge()
        self.git("reset", "-q", "--hard", "feature")  # HEAD is no merge: nothing says which trunk commit to read
        out = self.judge()
        self.assertIn("no trunk commit to read the doctor's switches from", out)
        self.assertTrue(self.errors(out, "rule LOC-1:"), out)
        self.assertTrue(self.errors(out, "UX-3:"), out)

    def test_HARN_029_S15_a_trunk_switch_that_is_a_link_is_unreadable(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.write("excuse.toml", exception("LOC-1"))
        (self.root / ".keelokit/exceptions.toml").symlink_to("../excuse.toml")
        self.pull_request()
        self.write("README.md", "a\n")
        self.merge()
        out = self.judge()
        self.assertTrue(self.errors(out, "rule LOC-1:"), out)
        self.assertIn("the trunk's .keelokit/exceptions.toml can't be read", out)


if __name__ == "__main__":
    unittest.main()
