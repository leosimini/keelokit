"""HARN-029: in a pull request the base's doctor reads its own switches from the trunk, and asks whether a sibling tool
exists next to itself, never in the pull request's tree. Each test builds a trunk, a pull request branch, GitHub's merge
of it (a detached HEAD whose first parent is refs/remotes/origin/main) and the judge as CI's step "The base's judge"
makes it (`git archive <base>:.keelokit/bin` into .git/keelokit-judge/), then runs that judge as a pull request and, as
the control, the same merge as a local run (which reads the tree, as before).
Run: python3 -m unittest discover -s tests"""
import json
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

    def pull_request(self, add: bool = True) -> None:
        """The trunk is committed; the next writes are the pull request's, made by `merge()`."""
        if add:
            self.git("add", "-A")
        self.git("commit", "-qm", "trunk", "--allow-empty")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-qb", "feature")

    def merge(self, add: bool = True) -> None:
        """Commit the pull request, check out GitHub's merge of it and lay out the base's judge. `add`: stage the work
        tree first (off for a gitlink, which has no folder to stage)."""
        if add:
            self.git("add", "-A")
        self.git("commit", "-qm", "the pull request", "--allow-empty")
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
        self.assertTrue(self.errors(out, "pull request: no trunk commit to read the doctor's switches from"), out)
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

    # --- breaker round 1 ----------------------------------------------------------------------------------------------
    def test_HARN_029_S16_breaker1_ledger_settings_of_the_pull_request_cannot_hide_a_done_story(self):
        self.write("backlog/stories/APP-001-a.md", STORY.format(sid="APP-001", touches='"apps/web/src/home.tsx"'))
        self.write("apps/web/src/a.test.ts", "it('APP-001.S1 works', () => {})\n")
        self.commit("feat: a\n\nStory: APP-001")
        self.pull_request()
        (self.root / "apps/web/src/a.test.ts").unlink()
        self.write(".keelokit/state.toml", '[ledger]\nstories = "nowhere/*.md"\n')
        self.merge()
        self.assertTrue(self.errors(self.judge(), "story APP-001 is done but no active test title cites APP-001.S1"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "story APP-001 is done"),
                         "a local run reads the tree's [ledger], as before")

    def test_HARN_029_S17_breaker1_the_projects_own_doctor_in_a_pull_request_job_reads_the_tree(self):
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts"))
        self.write(".keelokit/exceptions.toml", exception("LOC-1"))
        self.commit("trunk")  # `pnpm verify` in any pull-request job: the project's own copy, on no merge
        out = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, env={**self.env, **PR_ENV},
                             capture_output=True, text=True, timeout=120).stdout
        self.assertNotIn("pull request:", out)
        self.assertFalse(self.errors(out, "rule LOC-1:"), out)

    def test_HARN_029_S18_breaker1_deleting_the_verify_map_keeps_ci_2_an_error(self):
        self.write("scripts/verify.sh", "step 'Unit' true\n")
        self.write(".github/workflows/ci.yml", "on: [push, pull_request]\njobs:\n  unit:\n    runs-on: x\n"
                                               "    steps:\n      - run: pnpm test\n")
        self.write(".keelokit/verify-map.toml", '[jobs.unit]\nstep = "Unit"\nwhen = "always"\n')
        self.pull_request()
        self.write(".github/workflows/ci.yml", (self.root / ".github/workflows/ci.yml").read_text()
                   + "  deploy:\n    runs-on: x\n    steps:\n      - run: pnpm deploy\n")
        (self.root / ".keelokit/verify-map.toml").unlink()
        self.merge()
        self.assertTrue(any("CI job 'deploy'" in line for line in self.errors(self.judge(), "CI-2:")))
        self.assertFalse(self.errors(self.judge(pull_request=False), "CI-2:"))

    def test_HARN_029_S19_breaker1_deleting_verify_sh_keeps_ci_2(self):
        self.write("scripts/verify.sh", "step 'Unit' true\n")
        self.write(".github/workflows/ci.yml", "on: [push, pull_request]\njobs:\n  unit:\n    runs-on: x\n"
                                               "    steps:\n      - run: pnpm test\n")
        self.write(".keelokit/verify-map.toml", '[jobs.unit]\nstep = "Unit"\nwhen = "always"\n')
        self.pull_request()
        (self.root / "scripts/verify.sh").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "CI-2: scripts/verify.sh is gone"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "CI-2:"))

    def test_HARN_029_S20_breaker1_deleting_a_rules_when_path_keeps_the_rule(self):
        self.write("apps/web/e2e.config.ts", "export {}\n")
        self.write("e2e/a.spec.ts", "// LOC-1\nit('a', () => {})\n")
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:e2e/a.spec.ts")
                   + 'when = "apps/web/e2e.config.ts"\n')
        self.pull_request()
        (self.root / "apps/web/e2e.config.ts").unlink()
        (self.root / "e2e/a.spec.ts").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "rule LOC-1:"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "rule LOC-1:"))

    def test_HARN_029_S21_breaker1_unreadable_trunk_rules_fail_closed(self):
        self.write(".keelokit/rules.local.toml", "[[rule]\n")
        self.pull_request()
        self.write(".keelokit/rules.local.toml", "")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "pull request: the trunk's rules can't be read"))

    def test_HARN_029_S22_breaker1_a_ux_toml_that_is_not_utf8_is_no_traceback(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.pull_request()
        (self.root / ".keelokit/ux.toml").write_bytes(b"[gate]\nenabled = \xff\n")
        (self.root / ".keelokit/profile.toml").write_bytes(b"traits = [\"\xff\"]\n")
        self.ui_change()
        self.merge()
        out = self.judge()
        self.assertNotIn("Traceback", out)
        self.assertTrue(self.errors(out, "UX-3:"), out)


    def test_HARN_029_S23_breaker1_the_ledgers_state_ref_takes_a_commit_or_exits_2(self):
        self.write(".keelokit/state.toml", '[ledger]\nstories = "nowhere/*.md"\n')
        self.commit("trunk")
        ledger = ["python3", ".keelokit/bin/ledger.py"]
        bad = subprocess.run([*ledger, "--state-ref", "no-such-rev", "--json"], cwd=self.root, env=self.env,
                             capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2, bad.stderr)
        self.write("backlog/stories/APP-001-a.md", STORY.format(sid="APP-001", touches='"x"'))
        self.write(".keelokit/state.toml", "")
        self.commit("tree")
        trunk = self.git("rev-parse", "HEAD~1")
        ids = lambda *a: [s["id"] for s in json.loads(subprocess.run([*ledger, *a, "--json"], cwd=self.root,
                                                                     env=self.env, capture_output=True,
                                                                     text=True).stdout)["stories"]]
        self.assertEqual(ids(), ["APP-001"])
        self.assertEqual(ids("--state-ref", trunk), [], "the commit's [ledger] stories, not the tree's")

    # --- breaker round 2 ----------------------------------------------------------------------------------------------
    def test_HARN_029_S24_breaker2_deleting_prettierrc_keeps_fmt_1(self):
        self.write("package.json", '{"scripts": {"format:check": "prettier --check ."}}\n')
        self.write(".prettierrc", "{}\n")
        self.write(".gitattributes", "* text=auto eol=lf\n")
        self.pull_request()
        self.write("package.json", '{"scripts": {}}\n')
        (self.root / ".prettierrc").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "FMT-1:"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "FMT-1:"))

    def test_HARN_029_S25_breaker2_moving_a_screen_into_an_exempt_path_is_an_interface_change(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.write("apps/web/src/screen.tsx", "".join(f"export const line{i} = {i}\n" for i in range(40)))
        self.pull_request()
        text = (self.root / "apps/web/src/screen.tsx").read_text()
        (self.root / "apps/web/src/screen.tsx").unlink()
        self.write("apps/web/src/i18n/screen.tsx", text + "export const more = 1\n")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"))

    # --- breaker round 3 ----------------------------------------------------------------------------------------------
    def test_HARN_029_S26_breaker3_a_gitmodules_ignore_hides_no_interface_gitlink(self):
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.pull_request()
        sha = self.git("rev-parse", "HEAD")
        self.write(".gitmodules", '[submodule "lib"]\n\tpath = apps/web/src/lib\n\turl = ./lib\n\tignore = all\n')
        self.git("add", ".gitmodules")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{sha},apps/web/src/lib")
        self.merge(add=False)
        self.assertTrue(self.errors(self.judge(), "UX-3:"))

    def when_rule_kept(self, when: str, trunk_extra=None, pr_change=None, add: bool = True) -> None:
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts") + f'when = "{when}"\n')
        if trunk_extra:
            trunk_extra()
        self.pull_request(add=add)
        pr_change()
        self.merge(add=False)
        self.assertTrue(self.errors(self.judge(), "rule LOC-1:"), f"when = {when}")

    def test_HARN_029_S27_breaker3_a_when_path_the_trunk_has_in_another_spelling_keeps_the_rule(self):
        self.write("apps/web/e2e.config.ts", "export {}\n")
        self.when_rule_kept("apps/./web//e2e.config.ts",
                            pr_change=lambda: self.git("rm", "-q", "apps/web/e2e.config.ts"))

    def test_HARN_029_S27_breaker3_a_when_path_through_a_trunk_link_keeps_the_rule(self):
        self.write("apps/web/e2e.config.ts", "export {}\n")
        self.when_rule_kept("linked/e2e.config.ts", trunk_extra=lambda: (self.root / "linked").symlink_to("apps/web"),
                            pr_change=lambda: self.git("rm", "-q", "linked"))

    def test_HARN_029_S27_breaker3_a_when_path_in_a_trunk_submodule_keeps_the_rule(self):
        def submodule():
            self.commit("first")
            self.git("update-index", "--add", "--cacheinfo", f"160000,{self.git('rev-parse', 'HEAD')},vendored")
            self.git("commit", "-qm", "a submodule")
        self.when_rule_kept("vendored/x", trunk_extra=submodule,
                            pr_change=lambda: self.git("rm", "-q", "--cached", "vendored"), add=False)

    def test_HARN_029_S28_breaker3_an_empty_or_partial_step_name_maps_no_job(self):
        self.write("scripts/verify.sh", "step 'Unit tests' true\n")
        self.write(".github/workflows/ci.yml", "on: [push, pull_request]\njobs:\n  unit:\n    runs-on: x\n"
                                               "    steps:\n      - run: pnpm test\n")
        self.write(".keelokit/verify-map.toml", '[jobs.unit]\nstep = "Unit"\nwhen = "always"\n')
        self.commit("trunk")
        self.assertFalse(self.errors(self.judge_own(), "CI-2:"), "whole words of a title map a job")
        for step in ("", "n", "nit"):
            with self.subTest(step=step):
                self.write(".keelokit/verify-map.toml", f'[jobs.unit]\nstep = "{step}"\nwhen = "always"\n')
                self.assertTrue(self.errors(self.judge_own(), "CI-2:"))

    def test_HARN_029_S29_breaker3_deleting_package_json_keeps_fmt_1(self):
        self.write("package.json", '{"scripts": {"format:check": "prettier --check ."}}\n')
        self.write(".prettierrc", "{}\n")
        self.write(".gitattributes", "* text=auto eol=lf\n")
        self.pull_request()
        (self.root / "package.json").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "FMT-1:"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "FMT-1:"))

    # --- the union rule: a file whose presence runs a check counts when either side has it --------------------------
    def test_HARN_029_S30_union_deleting_the_escape_log_is_an_error(self):
        self.write("docs/escapes.md", "| Id | Date | Found by | What | Class | Check |\n|---|---|---|---|---|---|\n")
        self.pull_request()
        (self.root / "docs/escapes.md").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "docs/escapes.md is gone"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "docs/escapes.md"))

    def test_HARN_029_S31_union_deleting_the_debt_ledger_is_an_error(self):
        self.write("docs/prelaunch-debt-ledger.md", "# Pre-launch debt\n\n## Needs the owner\n")
        self.pull_request()
        (self.root / "docs/prelaunch-debt-ledger.md").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "docs/prelaunch-debt-ledger.md is gone"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "docs/prelaunch-debt-ledger.md"))

    def test_HARN_029_S32_union_deleting_run_local_keeps_its_note(self):
        self.write(".keelokit/profile.toml", 'kind = "mobile-app"\ntraits = ["mobile"]\n')
        self.write(".keelokit/bin/run-local.sh", "#!/bin/sh\n")
        self.pull_request()
        (self.root / ".keelokit/bin/run-local.sh").unlink()
        self.merge()
        self.assertIn("RUN-1:", self.judge())
        self.assertNotIn("RUN-1:", self.judge(pull_request=False))

    def test_HARN_029_S33_union_a_ux_toml_the_pull_request_adds_applies_the_gate(self):
        self.write(".keelokit/profile.toml", 'kind = "web-product"\ntraits = ["web"]\n')
        self.pull_request()
        self.write(".keelokit/ux.toml", CAPTURED_UX)
        self.ui_change()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "UX-3:"), "applies, with the trunk's settings (none: the defaults)")

    # --- breaker round 4 ----------------------------------------------------------------------------------------------
    def done_story(self, invariant: bool = False) -> None:
        """APP-001 done on the trunk, its scenarios S1 and S2 cited by tests (and INV-001 kept, with `invariant`)."""
        story = STORY.format(sid="APP-001", touches='"apps/web/src/home.tsx"').replace(
            "Scenario: [S1] works\n", "Scenario: [S1] works\nScenario: [S2] also works\n")
        if invariant:
            story = story.replace('dimensions = ["api"]', 'dimensions = ["integrity"]\ninvariants = ["INV-001"]')
            self.write("docs/context/domain.md", "# domain\n- [INV-001] [MUST] once — class: once (S1)\n")
            self.write("apps/web/src/inv.test.ts", "it('INV-001 holds', () => {})\n")
        self.write("backlog/stories/APP-001-a.md", story)
        self.write("apps/web/src/a.test.ts", "it('APP-001.S1 works', () => {})\n")
        self.write("apps/web/src/b.test.ts", "it('APP-001.S2 works', () => {})\n")
        self.commit("feat: a\n\nStory: APP-001")

    def assert_trace(self, *missing: str) -> None:
        out = self.judge()
        for what in missing:
            self.assertTrue([line for line in self.errors(out, "story APP-001 is done") if what in line], out)

    def test_HARN_029_S34_breaker4_deleting_a_done_story_with_its_tests_is_caught(self):
        self.done_story()
        self.pull_request()
        for f in ("backlog/stories/APP-001-a.md", "apps/web/src/a.test.ts"):
            (self.root / f).unlink()
        self.merge()
        self.assert_trace("APP-001.S1")

    def test_HARN_029_S35_breaker4_stripping_a_done_storys_front_matter_is_caught(self):
        self.done_story()
        self.pull_request()
        self.write("backlog/stories/APP-001-a.md", "just notes\n")
        (self.root / "apps/web/src/a.test.ts").unlink()
        self.merge()
        self.assert_trace("APP-001.S1")

    def test_HARN_029_S36_breaker4_renaming_a_done_storys_file_is_caught(self):
        self.done_story()
        self.pull_request()
        self.git("mv", "backlog/stories/APP-001-a.md", "backlog/stories/APP-001-a.md.txt")
        (self.root / "apps/web/src/a.test.ts").unlink()
        self.merge()
        self.assert_trace("APP-001.S1")

    def test_HARN_029_S37_breaker4_dropping_a_done_storys_scenario_is_caught(self):
        self.done_story()
        self.pull_request()
        story = self.root / "backlog/stories/APP-001-a.md"
        story.write_text(story.read_text().replace("Scenario: [S2] also works\n", "Scenario: [S3] new\n"))
        (self.root / "apps/web/src/b.test.ts").unlink()
        self.merge()
        self.assert_trace("APP-001.S2", "APP-001.S3")

    def test_HARN_029_S38_breaker4_dropping_a_done_storys_invariant_is_caught(self):
        self.done_story(invariant=True)
        self.pull_request()
        story = self.root / "backlog/stories/APP-001-a.md"
        story.write_text(story.read_text().replace('dimensions = ["integrity"]\ninvariants = ["INV-001"]',
                                                   'dimensions = ["api"]'))
        (self.root / "apps/web/src/inv.test.ts").unlink()
        self.merge()
        self.assert_trace("invariant INV-001")
        self.assertFalse(self.errors(self.judge(pull_request=False), "story APP-001 is done"))

    def test_HARN_029_S39_breaker4_a_when_path_with_a_leading_colon_is_the_path(self):
        self.write(":api/x.ts", "export {}\n")
        self.write(".keelokit/rules.local.toml", rule("LOC-1", "test:missing.test.ts") + 'when = ":api"\n')
        self.pull_request()
        (self.root / ":api/x.ts").unlink()
        self.merge()
        self.assertTrue(self.errors(self.judge(), "rule LOC-1:"))

    def test_HARN_029_S40_breaker4_emptying_the_escape_log_is_caught(self):
        self.write("docs/escapes.md", "| Id | Date | Found by | What | Class | Check |\n|---|---|---|---|---|---|\n"
                                      "| ESC-001 | 2026-12-01 | a | b | logic | c |\n")
        self.pull_request()
        self.write("docs/escapes.md", "")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "docs/escapes.md: the trunk's copy is not kept"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "docs/escapes.md"))

    def test_HARN_029_S41_breaker4_emptying_the_debt_ledger_is_caught(self):
        self.write("docs/prelaunch-debt-ledger.md", "# Debt\n\n| Id | Found | Finding | Status | Fix |\n|---|---|---|---|---|\n"
                   "| D-001 | 2026-12-01 | a | fixed | abc1234 |\n\n## Needs the owner\n")
        self.pull_request()
        self.write("docs/prelaunch-debt-ledger.md", "# Debt\n\n## Needs the owner\n")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "docs/prelaunch-debt-ledger.md: the trunk's copy is not kept"))
        self.assertFalse(self.errors(self.judge(pull_request=False), "docs/prelaunch-debt-ledger.md"))

    # --- breaker round 5: rows as they render, the escape log append-only ------------------------------------------------
    ESC_HEAD = "| Id | Date | Found by | What | Class | Check |\n|---|---|---|---|---|---|\n"
    ESC_ROW = "| ESC-001 | 2026-12-01 | a | b | logic | c |\n"
    DEBT_HEAD = "# Debt\n\n| Id | Found | Finding | Status | Fix |\n|---|---|---|---|---|\n"
    DEBT_ROW = "| D-001 | 2026-12-01 | a | open | |\n"

    def escape_pr(self, trunk: str, pr: str) -> str:
        self.write("docs/escapes.md", trunk)
        self.pull_request()
        self.write("docs/escapes.md", pr)
        self.merge()
        return self.judge()

    def debt_pr(self, trunk: str, pr: str) -> str:
        self.write("docs/prelaunch-debt-ledger.md", trunk + "\n## Needs the owner\n")
        self.pull_request()
        self.write("docs/prelaunch-debt-ledger.md", pr + "\n## Needs the owner\n")
        self.merge()
        return self.judge()

    def fresh(self) -> None:
        self.tearDown()
        self.setUp()

    def test_HARN_029_S42_breaker5_a_trunk_row_in_a_comment_or_fence_is_gone(self):
        for wrap in ("<!--\n{}-->\n", "```\n{}```\n"):
            with self.subTest(wrap=wrap):
                self.fresh()
                out = self.escape_pr(self.ESC_HEAD + self.ESC_ROW, self.ESC_HEAD + wrap.format(self.ESC_ROW))
                self.assertTrue(self.errors(out, "docs/escapes.md: the trunk's copy is not kept"), out)
                self.fresh()
                out = self.debt_pr(self.DEBT_HEAD + self.DEBT_ROW, self.DEBT_HEAD + wrap.format(self.DEBT_ROW))
                self.assertTrue(self.errors(out, "docs/prelaunch-debt-ledger.md: the trunk's copy is not kept"), out)

    def test_HARN_029_S43_breaker5_a_four_digit_id_is_kept_too(self):
        row = self.ESC_ROW.replace("ESC-001", "ESC-1000")
        out = self.escape_pr(self.ESC_HEAD + row, self.ESC_HEAD)
        self.assertTrue(self.errors(out, "docs/escapes.md: the trunk's copy is not kept"), out)

    def test_HARN_029_S44_breaker5_the_escape_log_is_append_only(self):
        gutted = "| ESC-001 | . | . | . | . | . |\n"
        self.assertTrue(self.errors(self.escape_pr(self.ESC_HEAD + self.ESC_ROW, self.ESC_HEAD + gutted),
                                    "docs/escapes.md: the trunk's copy is not kept"))
        self.fresh()
        added = self.ESC_ROW.replace("ESC-001", "ESC-002")
        out = self.escape_pr(self.ESC_HEAD + self.ESC_ROW, self.ESC_HEAD + self.ESC_ROW + added)
        self.assertFalse(self.errors(out, "docs/escapes.md"), "appending a row is how the log grows")

    def test_HARN_029_S45_breaker5_a_debt_row_may_change_its_status(self):
        fixed = self.DEBT_ROW.replace("| open | |", "| fixed | abc1234 |")
        out = self.debt_pr(self.DEBT_HEAD + self.DEBT_ROW, self.DEBT_HEAD + fixed)
        self.assertFalse(self.errors(out, "docs/prelaunch-debt-ledger.md: the trunk's copy is not kept"), out)

    def test_HARN_029_S46_breaker5_an_unreadable_trunk_log_or_ledger_is_an_error(self):
        self.write("legal/esc.md", self.ESC_HEAD + self.ESC_ROW)
        self.write("legal/debt.md", self.DEBT_HEAD + self.DEBT_ROW + "\n## Needs the owner\n")
        (self.root / "docs/escapes.md").symlink_to("../legal/esc.md")
        (self.root / "docs/prelaunch-debt-ledger.md").symlink_to("../legal/debt.md")
        self.pull_request()
        for f in ("docs/escapes.md", "docs/prelaunch-debt-ledger.md"):
            (self.root / f).unlink()
        self.write("docs/escapes.md", self.ESC_HEAD)
        self.write("docs/prelaunch-debt-ledger.md", self.DEBT_HEAD + "\n## Needs the owner\n")
        self.merge()
        out = self.judge()
        self.assertTrue(self.errors(out, "pull request: the trunk's docs/escapes.md can't be read"), out)
        self.assertTrue(self.errors(out, "pull request: the trunk's docs/prelaunch-debt-ledger.md can't be read"), out)

    def test_HARN_029_S47_breaker5_mig_1_reads_a_trunk_folder_with_a_leading_colon(self):
        self.write(":api/migrations/002_b/m.sql", "select 1;\n")
        self.pull_request()
        self.write(":api/migrations/001_a/m.sql", "select 1;\n")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "MIG-1:"))

    # --- breaker round 6: the trunk's copy kept line by line, no Markdown read -----------------------------------------
    def assert_kept(self, out: str, kept: bool, path: str = "docs/escapes.md") -> None:
        found = self.errors(out, f"{path}: the trunk's copy is not kept")
        self.assertEqual(not found, kept, out)

    def test_HARN_029_S48_breaker6_nothing_may_be_inserted_above_or_between_the_trunks_rows(self):
        trunk = "# Escapes\n\n" + self.ESC_HEAD + self.ESC_ROW
        hides = {
            "an HTML block above the table": "# Escapes\n<details>\n" + self.ESC_HEAD + self.ESC_ROW,
            "a narrower header": "# Escapes\n\n| Id | Date |\n|---|---|\n" + self.ESC_ROW,
            "a fence around it": "# Escapes\n\n```\n" + self.ESC_HEAD + self.ESC_ROW + "``` x\n",
            "lines joined by U+2028": "# Escapes\n\n" + self.ESC_HEAD.replace("\n", "\u2028", 1) + self.ESC_ROW,
            "a cell-count mismatch": "# Escapes\n\n| Id | Date | Found by | What | Class |\n|---|---|---|---|---|---|\n"
                                     + self.ESC_ROW,
        }
        for what, pr in hides.items():
            with self.subTest(what):
                self.fresh()
                self.assert_kept(self.escape_pr(trunk, pr), kept=False)

    def test_HARN_029_S49_breaker6_new_rows_go_after_a_row_with_as_many_cells(self):
        trunk = self.ESC_HEAD + self.ESC_ROW
        two = self.ESC_ROW.replace("ESC-001", "ESC-002")
        cases = {
            "a new row between": (self.ESC_HEAD + self.ESC_ROW + self.ESC_ROW.replace("ESC-001", "ESC-003") + two, True),
            "appended at the end": (trunk + two, True),
            "a duplicate id": (trunk + self.ESC_ROW.replace("| b |", "| other |"), False),
            "a new row between with fewer cells": (self.ESC_HEAD + self.ESC_ROW + "| ESC-003 | x |\n" + two, False),
            "prose appended after the last line (a person merges it)": (trunk + "\nSee also the bug bash.\n", False),
        }
        for what, (pr, kept) in cases.items():
            with self.subTest(what):
                self.fresh()
                base = trunk + two if "between" in what else trunk
                self.assert_kept(self.escape_pr(base, pr), kept)

    def test_HARN_029_S50_breaker6_a_debt_row_may_change_its_cells_but_not_its_place(self):
        trunk = self.DEBT_HEAD + self.DEBT_ROW + "| D-002 | 2026-12-01 | b | open | |\n"
        moved = self.DEBT_HEAD + "| D-002 | 2026-12-01 | b | open | |\n" + self.DEBT_ROW
        inserted = self.DEBT_HEAD + self.DEBT_ROW + "| D-003 | 2026-12-01 | c | open | |\n" + \
            "| D-002 | 2026-12-01 | b | fixed | abc1234 |\n"
        for what, pr, kept in (("moved", moved, False), ("a new row between, a status changed", inserted, True)):
            with self.subTest(what):
                self.fresh()
                self.assert_kept(self.debt_pr(trunk, pr), kept, "docs/prelaunch-debt-ledger.md")

    def test_HARN_029_S51_breaker6_a_trunk_row_holding_a_comment_opener_stays_protected(self):
        row = "| ESC-001 | 2026-12-01 | a | `<!--` in a cell | logic | c |\n"
        two = self.ESC_ROW.replace("ESC-001", "ESC-002")
        self.assert_kept(self.escape_pr(self.ESC_HEAD + row + two, self.ESC_HEAD + row), kept=False)

    def test_HARN_029_S52_breaker6_a_trunk_line_with_a_control_character_stays_as_it_is(self):
        row = self.ESC_ROW.replace("| c |", "| c\x01 |")
        self.assert_kept(self.escape_pr(self.ESC_HEAD + row, self.ESC_HEAD + row.replace("\x01", "")), kept=False)

    # --- breaker round 7: a pull request adds no markup to the two files ------------------------------------------------
    def test_HARN_029_S53_breaker7_a_new_row_or_a_changed_debt_cell_holds_no_markup(self):
        two = self.ESC_ROW.replace("ESC-001", "ESC-002")
        html = self.ESC_ROW.replace("ESC-001", "ESC-003").replace("| b |", "| <details><table> |")
        self.assert_kept(self.escape_pr(self.ESC_HEAD + self.ESC_ROW + two, self.ESC_HEAD + self.ESC_ROW + html + two),
                         kept=False)
        self.fresh()
        cell = self.DEBT_ROW.replace("| open | |", "| fixed | abc1234 <details><table> |")
        self.assert_kept(self.debt_pr(self.DEBT_HEAD + self.DEBT_ROW, self.DEBT_HEAD + cell), kept=False,
                         path="docs/prelaunch-debt-ledger.md")

    def test_HARN_029_S54_breaker7_after_the_last_line_only_plain_new_rows(self):
        trunk = self.ESC_HEAD + self.ESC_ROW
        for what, tail in (("a forged row with a leading space", " | ESC-001 | FORGED |\n"),
                           ("an entity in the id", "| ESC&#45;001 | FORGED |\n"),
                           ("a link reference definition", "\n[ledger]: https://example.invalid/\n"),
                           ("a C1 control character", self.ESC_ROW.replace("ESC-001", "ESC-002").replace("| c |", "| c\x85 |"))):
            with self.subTest(what):
                self.fresh()
                self.assert_kept(self.escape_pr(trunk, trunk + tail), kept=False)

    def test_HARN_029_S55_breaker7_no_new_row_between_a_header_and_its_delimiter(self):
        trunk = "| ESC-000 | header |\n|---|---|\n" + self.ESC_ROW
        pr = "| ESC-000 | header |\n| ESC-009 | x |\n|---|---|\n" + self.ESC_ROW
        self.assert_kept(self.escape_pr(trunk, pr), kept=False)

    def test_HARN_029_S56_breaker7_rows_are_read_as_github_breaks_lines(self):
        self.write("docs/escapes.md", self.ESC_HEAD + "| ESC-001 | 2026-12-01 | a | b\u2028c | logic | d |\n")
        self.commit("trunk")
        self.assertFalse([e for e in self.errors(self.judge_own(), "docs/escapes.md: ESC-001")],
                         "one row on GitHub, one row for the doctor")

    # --- breaker round 8 ----------------------------------------------------------------------------------------------
    def test_HARN_029_S57_breaker8_the_escape_log_may_not_become_a_link(self):
        trunk = self.ESC_HEAD + self.ESC_ROW
        self.write("docs/escapes.md", trunk)
        self.pull_request()
        self.write("notes/esc.md", trunk)
        (self.root / "docs/escapes.md").unlink()
        (self.root / "docs/escapes.md").symlink_to("../notes/esc.md")
        self.merge()
        self.assertTrue(self.errors(self.judge(), "docs/escapes.md: a link, or under one"))

    def test_HARN_029_S58_breaker8_an_added_line_may_not_close_a_trunk_html_block(self):
        two = self.ESC_ROW.replace("ESC-001", "ESC-002")
        closer = self.ESC_ROW.replace("ESC-001", "ESC-005").replace("| c |", "| x --> |")
        self.assert_kept(self.escape_pr(self.ESC_HEAD + self.ESC_ROW + two, self.ESC_HEAD + self.ESC_ROW + closer + two),
                         kept=False)

    def test_HARN_029_S59_breaker8_a_tail_line_of_unicode_blanks_is_no_blank_line(self):
        trunk = self.ESC_HEAD + self.ESC_ROW
        for blank in ("\x0b", "\x85", "\xa0"):
            with self.subTest(repr(blank)):
                self.fresh()
                self.assert_kept(self.escape_pr(trunk, trunk + blank + "\n"), kept=False)

    def test_HARN_029_S60_breaker8_ids_take_ascii_digits_only(self):
        trunk = self.ESC_HEAD + self.ESC_ROW
        forged = self.ESC_ROW.replace("ESC-001", "ESC-\uff10\uff10\uff11")
        self.assert_kept(self.escape_pr(trunk, trunk + forged), kept=False)

    def test_HARN_029_S61_breaker8_a_debt_row_keeps_its_own_angle_bracket_through_a_status_change(self):
        row = "| D-001 | 2026-12-01 | XSS: `<script>` & co | open | |\n"
        fixed = "| D-001 | 2026-12-01 | XSS: `<script>` & co | fixed | abc1234 |\n"
        self.assert_kept(self.debt_pr(self.DEBT_HEAD + row, self.DEBT_HEAD + fixed), kept=True,
                         path="docs/prelaunch-debt-ledger.md")
        self.fresh()
        more = "| D-001 | 2026-12-01 | XSS: `<script>` & co | fixed | <b>abc</b> |\n"
        self.assert_kept(self.debt_pr(self.DEBT_HEAD + row, self.DEBT_HEAD + more), kept=False,
                         path="docs/prelaunch-debt-ledger.md")

    # --- breaker round 9 ----------------------------------------------------------------------------------------------
    def test_HARN_029_S62_breaker9_the_stored_copy_is_judged_not_the_checkout(self):
        """Whatever makes the checkout differ from what git stores (a pull request's attributes), the judge compares
        what lands on main: here the stored escape log lost its row and the checkout still shows it."""
        trunk = self.ESC_HEAD + self.ESC_ROW
        self.write("docs/escapes.md", trunk)
        self.pull_request()
        self.write("docs/escapes.md", self.ESC_HEAD)
        self.merge()
        self.write("docs/escapes.md", trunk)  # the checkout, rewritten; the merge commit stores the gutted copy
        self.assert_kept(self.judge(), kept=False)

    def test_HARN_029_S63_breaker9_a_debt_cell_holding_markup_stays_as_it_was(self):
        row = "| D-001 | 2026-12-01 | XSS: `<script>` & co | open | |\n"
        for what, pr in (("backticks dropped", "| D-001 | 2026-12-01 | XSS: <script> & co | fixed | abc1234 |\n"),
                         ("moved to another cell", "| D-001 | 2026-12-01 | XSS: script co | fixed | `<` & |\n")):
            with self.subTest(what):
                self.fresh()
                self.assert_kept(self.debt_pr(self.DEBT_HEAD + row, self.DEBT_HEAD + pr), kept=False,
                                 path="docs/prelaunch-debt-ledger.md")

    def judge_own(self) -> str:
        return subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=120).stdout


if __name__ == "__main__":
    unittest.main()
