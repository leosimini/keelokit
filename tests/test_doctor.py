"""Doctor behaviour on a tiny project. Run: python3 -m unittest discover -s tests"""
import ast
import contextlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import tomllib
import types
import unittest
from pathlib import Path

DOCTOR = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/doctor.py"
DASHBOARD = Path(__file__).resolve().parents[1] / "skills/project-dashboard/scripts/dashboard.py"
LEDGER = DOCTOR.with_name("ledger.py")

CI = """\
name: CI
jobs:
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pnpm lint
  soft:
    runs-on: ubuntu-latest
    continue-on-error: true
    steps:
      - run: pnpm test
  empty:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: 'true'
  off:
    if: false
    runs-on: ubuntu-latest
    steps:
      - run: pnpm test
"""

STORY = """\
+++
id = "{id}"
epic = "AUTH"
title = "t"
wave = {wave}
depends_on = []
touches = [{touches}]
dimensions = ["api"]
+++
## Context
Why this story exists.

Does NOT do:
- Anything else.

## User story
As a user, I want x, so that y.

## Acceptance criteria
```gherkin
Scenario: [S1] works
Scenario: [S10] also works
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| x | unit | tests/test_x.py |

## Definition of done
verify green.
"""


def sh(cwd: Path, *cmd: str) -> str:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True).stdout


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.write(".keelokit/bin/doctor.py", DOCTOR.read_text())
        self.write(".keelokit/bin/ledger.py", LEDGER.read_text())  # LEDGER-006: the doctor's story states
        self.write(".github/workflows/ci.yml", CI)
        self.write("eslint.config.mjs", "rules: { 'no-explicit-any': 'error', 'no-console': 'off' }")
        for f in ("product", "domain", "constraints", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        sh(self.root, "git", "init", "-q", "-b", "main")
        sh(self.root, "git", "config", "user.email", "t@example.com")
        sh(self.root, "git", "config", "user.name", "T")

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def rules(self, *entries: str) -> None:
        self.write(".keelokit/harness/rules.toml", "\n".join(entries))

    def commit(self, message: str) -> None:
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", message, "--allow-empty")

    def doctor(self, *args: str) -> str:
        return sh(self.root, "python3", ".keelokit/bin/doctor.py", *args)

    @staticmethod
    def rule(rid: str, enforcer: str) -> str:
        return f"[[rule]]\nid = \"{rid}\"\nlevel = \"MUST\"\nrule = \"r\"\nwhy = \"w\"\nenforced_by = ['{enforcer}']\n"

    def test_enforcers_must_look_alive(self):
        self.write("a.test.ts", "// R-TEST\nit.each(Object.entries({a: 1}))('works %s', () => {})\n")
        self.write("b.test.ts", "it('works', () => {})\n")
        self.write("c.test.ts", "// R-SKIP\nit.skip('x', () => {})\n")
        self.write("tsconfig.json", '{"strict": false}')
        self.rules(
            self.rule("R-TEST", "test:a.test.ts"),
            self.rule("R-NOCITE", "test:b.test.ts"),
            self.rule("R-SKIP", "test:c.test.ts"),
            self.rule("R-CI", "ci:checks"),
            self.rule("R-SOFT", "ci:soft"),
            self.rule("R-EMPTY", "ci:empty"),
            self.rule("R-HOOK", "git-hook:pre-commit"),
            self.rule("R-FILE", 'file:tsconfig.json#"strict": true'),
        )
        out = self.doctor()
        for ok in ("R-TEST:", "R-CI:"):  # lint: enforcers ask ESLint itself: tests/test_doctor_lint.py (HARN-002)
            self.assertNotIn(f"rule {ok}", out)
        for bad, why in [
            ("R-NOCITE", "no active test that names R-NOCITE"),
            ("R-SKIP", "no active test that names R-SKIP"),
            ("R-SOFT", "continue-on-error"),
            ("R-EMPTY", "no real step"),
            ("R-HOOK", "not installed"),
            ("R-FILE", "does not contain"),
        ]:
            self.assertIn(f"rule {bad}: ", out)
            self.assertIn(why, out)

    def test_LOG_207_a_git_hook_counts_only_where_git_runs_it(self):
        """A `git-hook:` enforcer was alive when any file of that name existed in the hooks path or
        in .husky/, whatever core.hooksPath said: an empty or non-executable file git never runs, a
        stray .husky/ file under a hooks path set elsewhere, and husky v9 before its install."""
        self.rules(self.rule("R-HOOK", "git-hook:pre-commit"))
        self.write(".keelokit/bin/guard.py", "")
        hook = "#!/bin/sh\nexec python3 .keelokit/bin/guard.py git-pre-commit\n"
        wrapper = '#!/usr/bin/env sh\n. "$(dirname "$0")/h"\n'
        cases = {  # name → (core.hooksPath, {file: (text, executable)}, None if alive else why)
            "installed in .git/hooks": (None, {".git/hooks/pre-commit": (hook, True)}, None),
            "empty file in .git/hooks": (None, {".git/hooks/pre-commit": ("", False)}, "is empty"),
            "empty but executable": (None, {".git/hooks/pre-commit": ("", True)}, "is empty"),
            "not executable": (None, {".git/hooks/pre-commit": (hook, False)}, "is not executable"),
            "a directory of that name": (None, {".git/hooks/pre-commit/x": (hook, True)}, "not installed"),
            "shipped in .githooks, hooksPath unset": (None, {".githooks/pre-commit": (hook, True)}, "not installed"),
            "generated project": (".githooks", {".githooks/pre-commit": (hook, True)}, None),
            "stray .husky file, hooksPath unset": (None, {".husky/pre-commit": (hook, True)}, "not installed"),
            "stray .husky file, hooksPath elsewhere": ("/nonexistent/hooks", {".husky/pre-commit": (hook, True)},
                                                      "not installed"),
            "husky v5-v8": (".husky", {".husky/pre-commit": (hook, True)}, None),
            "husky v9 before its install": (".husky/_", {".husky/pre-commit": (hook, True)}, "not installed"),
            "husky v9 installed": (".husky/_", {".husky/_/pre-commit": (wrapper, True), ".husky/_/h": (wrapper, True),
                                                ".husky/pre-commit": (hook, False)}, None),
            "husky v9 without the hook": (".husky/_", {".husky/_/pre-commit": (wrapper, True)}, ".husky/pre-commit"),
            "husky v9, empty hook": (".husky/_", {".husky/_/pre-commit": (wrapper, True), ".husky/pre-commit": ("", True)},
                                     ".husky/pre-commit"),
        }
        for name, (hooks_path, files, why) in cases.items():
            with self.subTest(name):
                for d in (".git/hooks", ".githooks", ".husky"):
                    shutil.rmtree(self.root / d, ignore_errors=True)
                sh(self.root, "git", "config", "--unset", "core.hooksPath")
                if hooks_path:
                    sh(self.root, "git", "config", "core.hooksPath", hooks_path)
                for f, (text, executable) in files.items():
                    self.write(f, text)
                    (self.root / f).chmod(0o755 if executable else 0o644)
                out = self.doctor()
                self.assertNotIn("Traceback", out)
                if why is None:
                    self.assertNotIn("rule R-HOOK:", out)
                else:
                    line = next((ln for ln in out.splitlines() if "rule R-HOOK:" in ln), "")
                    self.assertIn(why, line, out)
                    self.assertTrue(self.assert_remedies_run_here(line), line)

    def test_LOG_207_a_hook_in_a_linked_worktree_is_the_repo_hook(self):
        """Git runs a linked worktree's hooks from the main repo's .git/hooks (its own .git is a
        file), so the same hook is installed there too."""
        self.rules(self.rule("R-HOOK", "git-hook:pre-commit"))
        self.write(".git/hooks/pre-commit", "#!/bin/sh\nexit 0\n")
        (self.root / ".git/hooks/pre-commit").chmod(0o755)
        self.commit("init")
        tree = Path(tempfile.mkdtemp()) / "wt"
        self.addCleanup(shutil.rmtree, tree.parent)
        sh(self.root, "git", "worktree", "add", "-q", str(tree))
        out = sh(tree, "python3", ".keelokit/bin/doctor.py")
        self.assertIn("rules", out.lower())
        self.assertNotIn("rule R-HOOK:", out)

    def test_LOG_202_ci_enforcer_reads_every_spelling_of_a_job(self):
        # One spelling of each construct used to be recognised: a 2-space job indent, a literal
        # `true`, and no job-level `if:`. Any other spelling hid a dead job or lost a live one.
        self.write(".github/workflows/four.yml", """\
            name: Four
            on:
                push:
            jobs:

                # a comment before the first job
                build:
                    runs-on: ubuntu-latest
            # a comment at column 0 inside the job
                    steps:
                        - uses: actions/checkout@v4
                        - run: npm test
                gated:
                    if: github.event_name == 'push'
                    runs-on: ubuntu-latest
                    steps:
                        - if: false
                          run: echo skipped
                        - run: npm test
                off:
                    if: false
                    runs-on: ubuntu-latest
                    steps:
                        - run: npm test
                offexpr:
                    if: ${{ false }}
                    runs-on: ubuntu-latest
                    steps:
                        - run: npm test
                softexpr:
                    runs-on: ubuntu-latest
                    continue-on-error: ${{ true }}
                    steps:
                        - run: npm test
                softquoted:
                    runs-on: ubuntu-latest
                    continue-on-error: 'True'
                    steps:
                        - run: npm test
                maybe:
                    runs-on: ubuntu-latest
                    continue-on-error: ${{ matrix.experimental }}
                    steps:
                        - run: npm test
            """)
        # A key under `on:` that shares a job's name and indent is not a job.
        self.write(".github/workflows/other.yml", "on:\n  push:\n    branches: [main]\n")
        # Every always-true/always-false spelling: bare, capitalised or as an expression, each with
        # no quote or a single or double one around it (YAML reads `"${{ false }}"` as `${{ false }}`).
        forms = ("{v}", "{V}", "${{{{ {v} }}}}", "${{{{{v}}}}}", "${{{{ {V} }}}}")
        spellings = [q + form + q for q in ("", "'", '"') for form in forms]
        four = (self.root / ".github/workflows/four.yml").read_text() + "".join(
            f"    off{i}:\n        if: {s.format(v='false', V='False')}\n        runs-on: ubuntu-latest\n"
            f"        steps:\n            - run: npm test\n"
            f"    soft{i}:\n        runs-on: ubuntu-latest\n        continue-on-error: {s.format(v='true', V='True')}\n"
            f"        steps:\n            - run: npm test\n"
            for i, s in enumerate(spellings))
        self.rules(
            self.rule("R-BUILD", "ci:build"),
            self.rule("R-GATED", "ci:gated"),
            self.rule("R-MAYBE", "ci:maybe"),
            self.rule("R-PUSH", "ci:push"),
            self.rule("R-OFF", "ci:off"),
            self.rule("R-OFFEXPR", "ci:offexpr"),
            self.rule("R-SOFTEXPR", "ci:softexpr"),
            self.rule("R-SOFTQ", "ci:softquoted"),
            *(self.rule(f"R-{kind.upper()}{i}", f"ci:{kind}{i}") for i in range(len(spellings)) for kind in ("off", "soft")),
        )
        # The class, not the case: the same workflow at every indent width YAML allows.
        for width in (2, 3, 4, 8):
            self.write(".github/workflows/four.yml", re.sub(
                r"(?m)^((?:    )+)", lambda m: " " * (width * len(m.group(1)) // 4), four))
            out = self.doctor()
            for ok in ("R-BUILD", "R-GATED", "R-MAYBE"):
                with self.subTest(width=width, rule=ok):
                    self.assertNotIn(f"rule {ok}:", out)
            for bad, why, spelling in [
                ("R-PUSH", "CI job 'push' does not exist", None),
                ("R-OFF", "CI job 'off' never runs (if: false)", "false"),
                ("R-OFFEXPR", "CI job 'offexpr' never runs (if: false)", "${{ false }}"),
                ("R-SOFTEXPR", "CI job 'softexpr' has continue-on-error", "${{ true }}"),
                ("R-SOFTQ", "CI job 'softquoted' has continue-on-error", "'True'"),
                *((f"R-OFF{i}", f"CI job 'off{i}' never runs (if: false)", s.format(v="false", V="False")) for i, s in enumerate(spellings)),
                *((f"R-SOFT{i}", f"CI job 'soft{i}' has continue-on-error", s.format(v="true", V="True")) for i, s in enumerate(spellings)),
            ]:
                with self.subTest(width=width, rule=bad, spelling=spelling):
                    self.assertIn(f"rule {bad}: {why}", out)

    def test_exception_turns_error_into_warning(self):
        self.rules(self.rule("R-HOOK", "git-hook:pre-commit"))
        self.write(".keelokit/exceptions.toml", '[[exception]]\nrule = "R-HOOK"\nreason = "r"\napprover = "Leo"\nexpires = "2999-01-01"\n')
        out = self.doctor()
        self.assertIn("warn  rule R-HOOK", out)
        self.assertIn("harness healthy", out)

    # HARN-003: a QA-4 entry of .keelokit/guard-allow.toml, one exact file

    def qa4_allow(self, **fields) -> None:
        """The QA-4 rule with its two enforcers (neither present here), a listed file, and one QA-4 [[allow]]."""
        self.rules(self.rule("QA-4", "claude-hook:guard.py") + "\n" + self.rule("SEC-1", "git-hook:pre-commit"))
        self.write("tests/rule.test.ts", "\n")
        entry = {"rule": '"QA-4"', "path": '"tests/rule.test.ts"', "reason": '"the rule\'s own tests"',
                 "approver": '"Leo"', "expires": '"2999-01-01"', **fields}
        self.write(".keelokit/guard-allow.toml",
                   "[[allow]]\n" + "".join(f"{k} = {v}\n" for k, v in entry.items() if v is not None))

    def test_HARN_003_S2_a_qa_4_entry_is_one_exact_file(self):
        self.qa4_allow(path=None, glob='"tests/*.test.ts"')
        out = self.doctor()
        self.assertIn("a QA-4 entry names one file with path (no glob)", out)
        self.assertNotIn("guard allows QA-4", out)

    def test_HARN_003_S3_an_expired_or_incomplete_entry_is_an_error(self):
        for fields, why in [({"expires": '"2000-01-01"'}, "expired on 2000-01-01"),
                            ({"reason": None}, "needs a reason and an approver"),
                            ({"approver": '""'}, "needs a reason and an approver"),
                            ({"path": '"../x.ts"'}, "path is a file relative to the repo root")]:
            with self.subTest(fields=fields):
                self.qa4_allow(**fields)
                out = self.doctor()
                self.assertRegex(out, rf"ERROR .*guard-allow\.toml: \[\[allow\]\] #1: {re.escape(why)}")
                self.assertNotIn("guard allows QA-4", out)

    def test_HARN_003_S2_ESC_breaker11_a_qa_4_entry_names_the_file_itself(self):
        """Round 11: a QA-4 entry whose path was a committed symlink (or ran through a linked directory) read as active
        to the doctor, while the guard refuses it. The doctor reports it as an error."""
        self.write("src/app.ts", "\n")
        self.qa4_allow()
        (self.root / "tests/rule.test.ts").unlink()
        (self.root / "tests/rule.test.ts").symlink_to(self.root / "src/app.ts")
        out = self.doctor()
        self.assertIn("tests/rule.test.ts is a link, or under one: a QA-4 entry names the file itself", out)
        self.assertNotIn("guard allows QA-4", out)
        (self.root / "tests/rule.test.ts").unlink()
        shutil.rmtree(self.root / "tests")
        (self.root / "tests").symlink_to(self.root / "src")
        (self.root / "src/rule.test.ts").write_text("\n")
        self.assertIn("a QA-4 entry names the file itself", self.doctor())

    def test_HARN_003_S2_ESC_breaker12_a_hard_linked_qa_4_file_is_an_error(self):
        """Round 12: a QA-4 file with a second hard link read as active to the doctor while the Claude hook refuses it
        (writing it would write the other file too)."""
        self.qa4_allow()
        os.link(self.root / "tests/rule.test.ts", self.root / "other.ts")
        out = self.doctor()
        self.assertIn("tests/rule.test.ts has another hard link: a QA-4 entry names the file itself", out)
        self.assertNotIn("guard allows QA-4", out)

    def test_HARN_003_S2_ESC_breaker13_a_looping_link_is_reported_not_a_traceback(self):
        """Round 13: a QA-4 path that is a symlink to itself made the doctor's link check raise (Python 3.11:
        RuntimeError, symlink loop) and end in a traceback. A link anywhere on the path is reported, without resolving."""
        self.qa4_allow()
        (self.root / "tests/rule.test.ts").unlink()
        (self.root / "tests/rule.test.ts").symlink_to("rule.test.ts")
        run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True, text=True)
        self.assertNotIn("Traceback", run.stdout + run.stderr)
        self.assertIn("tests/rule.test.ts is a link, or under one: a QA-4 entry names the file itself", run.stdout)

    def test_HARN_003_S4_a_qa_4_entry_does_not_except_the_rule(self):
        self.qa4_allow()
        out = self.doctor()
        self.assertRegex(out, r"(?m)^  ERROR rule QA-4: ")
        self.assertNotIn("(excepted)", out)
        self.assertIn("warn  guard allows QA-4 at tests/rule.test.ts until 2999-01-01: the rule's own tests", out)

    # HARN-020: .keelokit/guard-allow.toml, the paths SEC-1 and SEC-2 let through

    @staticmethod
    def allow(**fields) -> str:
        entry = {"rule": '"SEC-1"', "path": '"apps/mobile/google-services.json"', "reason": '"Firebase key, public by design"',
                 "approver": '"Leo"', **fields}
        return "[[allow]]\n" + "".join(f"{k} = {v}\n" for k, v in entry.items() if v is not None)

    def registry_fixture(self) -> None:
        self.rules()
        self.write("apps/mobile/google-services.json", "{}\n")
        self.write("infra/03-env-templates/prod.env", "A=\n")

    def registry_errors(self, out: str) -> list[str]:
        return re.findall(r"(?m)^  ERROR .*guard-allow\.toml.*$", out)

    def test_HARN_020_S4_the_doctor_reports_an_invalid_or_unbounded_entry(self):
        self.registry_fixture()
        allow = self.allow
        cases = {
            "another rule": allow(rule='"QA-2"'), "a QA-4 glob": allow(rule='"QA-4"', path=None, glob='"apps/mobile/*.json"'), "no rule": allow(rule=None),
            "no reason": allow(reason=None), "empty reason": allow(reason='""'),
            "no approver": allow(approver=None), "empty approver": allow(approver='""'),
            "path and glob": allow(glob='"apps/mobile/*.json"'), "neither path nor glob": allow(path=None),
            "absolute path": allow(path='"/apps/mobile/google-services.json"'),
            "./ path": allow(path='"./apps/mobile/google-services.json"'),
            ".. in a path": allow(path='"apps/../apps/mobile/google-services.json"'),
            "wildcard in a path": allow(path='"apps/mobile/google-*.json"'),
            "trailing slash": allow(path='"apps/mobile/"'),
            "glob with **": allow(path=None, glob='"**/*.json"'),
            "glob with ** in the middle": allow(path=None, glob='"apps/**/*.json"'),
            "wildcard directory": allow(path=None, glob='"apps/*/google-services.json"'),
            "no literal directory": allow(path=None, glob='"*.json"'),
            "bare *": allow(path=None, glob='"apps/mobile/*"'), "*.*": allow(path=None, glob='"apps/mobile/*.*"'),
            "bare ?": allow(path=None, glob='"apps/mobile/?"'),
            "expires is no date": allow(expires='"soon"'), "expired": allow(expires='"2000-01-01"'),
            "expired as a TOML date": allow(expires="2000-01-01"),
            "a path that doesn't exist": allow(path='"apps/mobile/missing.json"'),
            "a glob that matches no file": allow(path=None, glob='"apps/mobile/*.plist"'),
            "a glob whose files are in a subdirectory": allow(path=None, glob='"apps/*.json"'),
            "rule is a number": allow(rule="7"), "path is a list": allow(path='["apps/mobile/google-services.json"]'),
            "allow is text": "allow = 'x'\n", "invalid TOML": "[[allow]\nrule =\n",
        }
        for why, text in cases.items():
            with self.subTest(why):
                self.write(".keelokit/guard-allow.toml", text)
                out = self.doctor("--ci")
                self.assertTrue(self.registry_errors(out), out)
                self.assertNotRegex(out, r"(?m)^  warn  .*Firebase key, public by design.*Leo|^  warn  .*Leo.*Firebase key")

    def test_HARN_020_S4_the_doctor_refuses_a_glob_with_a_bracket(self):
        """Breaker: `[!]x][!]x]*` passed the two-literal bound; only `*` and `?` are glob wildcards."""
        self.registry_fixture()
        for glob in ["apps/mobile/[!]x][!]x]*", "apps/mobile/google-[a-z]*.json", "apps/mobile/[g]oogle-services.json",
                     "apps/mobile/*.[j]son", "apps/mobile/google-services.json]"]:
            with self.subTest(glob=glob):
                self.write(".keelokit/guard-allow.toml", self.allow(path=None, glob=json.dumps(glob)))
                out = self.doctor("--ci")
                self.assertTrue(self.registry_errors(out), out)
                self.assertNotRegex(out, r"(?m)^  warn  .*Firebase key, public by design")

    def test_HARN_020_S5_the_doctor_lists_every_active_entry(self):
        self.registry_fixture()
        self.write(".keelokit/guard-allow.toml",
                   self.allow(expires='"permanent"')
                   + self.allow(rule='"SEC-2"', path=None, glob='"infra/03-env-templates/*.env"',
                                reason='"placeholders the deploy guide names"', approver='"Ana"', expires='"2999-12-31"'))
        out = self.doctor("--ci")
        self.assertEqual(self.registry_errors(out), [], out)
        warns = re.findall(r"(?m)^  warn  .*$", out)
        for parts in [("SEC-1", "apps/mobile/google-services.json", "Firebase key, public by design", "Leo"),
                      ("SEC-2", "infra/03-env-templates/*.env", "placeholders the deploy guide names", "Ana")]:
            with self.subTest(rule=parts[0]):
                self.assertTrue(any(all(p in w for p in parts) for w in warns), "\n".join(warns))

    def test_HARN_020_S5_a_missing_or_commented_registry_is_fine(self):
        self.registry_fixture()
        for why, text in [("missing", None), ("comments only", "# [[allow]]\n# rule = \"SEC-1\"\n"), ("empty", "")]:
            with self.subTest(why):
                if text is not None:
                    self.write(".keelokit/guard-allow.toml", text)
                out = self.doctor("--ci")
                self.assertEqual(self.registry_errors(out), [], out)
                self.assertNotRegex(out, r"(?m)^  warn  .*guard-allow")

    def test_HARN_020_S5_an_allowed_path_is_not_an_exception_for_its_rule(self):
        self.registry_fixture()
        self.rules(self.rule("SEC-1", "git-hook:pre-commit"), self.rule("SEC-2", "git-hook:pre-commit"))
        rule_lines = lambda out: sorted(re.findall(r"(?m)^  (?:ERROR|warn ) +rule SEC-[12]\b.*$", out))
        before = self.doctor("--ci")
        self.assertTrue(any(line.startswith("  ERROR rule SEC-1") for line in rule_lines(before)), before)
        self.write(".keelokit/guard-allow.toml", self.allow() + self.allow(rule='"SEC-2"', path='"infra/03-env-templates/prod.env"'))
        after = self.doctor("--ci")
        self.assertEqual(self.registry_errors(after), [], after)
        self.assertEqual(rule_lines(after), rule_lines(before))
        self.assertNotIn("(excepted)", after)

    def test_HARN_020_S8_the_doctor_passes_the_shipped_registry(self):
        self.rules()
        shipped = DOCTOR.parents[1] / "guard-allow.toml"
        self.write(".keelokit/guard-allow.toml", shipped.read_text())
        out = self.doctor("--ci")
        self.assertEqual(self.registry_errors(out), [], out)
        self.assertIn("harness healthy", out)

    def test_status_comes_only_from_story_trailers_on_main(self):
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write("apps/api/a.test.ts", "it('AUTH-001.S1 ok', () => {})\nit('AUTH-001.S10 ok', () => {})\n")
        self.commit("docs: plan AUTH-001 and friends")
        self.assertIn("Backlog: 0/1 done", self.doctor())
        self.commit("feat: sign up\n\nStory: AUTH-001")
        out = self.doctor()
        self.assertIn("Backlog: 1/1 done", out)
        self.assertIn("harness healthy", out)

    def test_trace_needs_active_titles(self):
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write("apps/api/a.test.ts", "// AUTH-001.S1\nit.skip('AUTH-001.S1', () => {})\nit('AUTH-001.S10 ok', () => {})\n")
        self.commit("feat: x\n\nStory: AUTH-001")
        out = self.doctor()
        self.assertIn("no active test title cites AUTH-001.S1", out)
        self.assertNotIn("AUTH-001.S10,", out)

    def test_trace_reads_python_test_names(self):
        """A Python repo cites scenarios in test names: test_AUTH_001_S1_… is AUTH-001.S1. A skipped test,
        or one in a skipped class, cites nothing, and S1 doesn't stand for S10."""
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write("tests/test_auth.py", """\
            import unittest

            class SignUp(unittest.TestCase):
                def test_AUTH_001_S1_signs_up(self):
                    pass

                @unittest.skip("later")
                def test_AUTH_001_S10_also_works(self):
                    pass

            @unittest.skip("whole class")
            class Off(unittest.TestCase):
                def test_AUTH_001_S10_in_a_skipped_class(self):
                    pass
            """)
        self.commit("feat: x\n\nStory: AUTH-001")
        out = self.doctor()
        self.assertIn("no active test title cites AUTH-001.S10 (TRACE-1)", out)
        self.assertNotIn("AUTH-001.S1,", out)
        self.write("tests/unit/auth_test.py", "async def test_AUTH_001_S10_with_pytest():\n    pass\n")
        out = self.doctor()
        self.assertNotIn("TRACE-1", out)
        self.assertIn("harness healthy", out)

    UPG = ('+++\nid = "{sid}"\nepic = "{epic}"\ntitle = "t"\nwave = 0\ndepends_on = []\ntouches = [".keelokit"]\n'
           'dimensions = ["logic"]\ninvariants = []\nrisky = true\nupkeep = "harness-upgrade"\n+++\n## Context\nx\n\n'
           '## Breaker rounds\n- Decision · Leo · 2026-11-29 · accepted\n')

    def upkeep_commits(self, sid: str, extra: dict | None = None, close: bool = True) -> None:
        """The fixture committed apart, then the upgrade (story file + a harness file, `extra` too) and its close."""
        story = self.root / "backlog/stories" / f"{sid}-keelokit-upgrade.md"
        text = story.read_text()
        story.unlink()
        self.commit("chore: base\n\nNo-story: harness")
        story.write_text(text)
        self.write(".keelokit/bin/guard.py", "# guard 0.17.0\n")
        for rel, body in (extra or {}).items():
            self.write(rel, body)
        self.commit(f"chore: upgrade\n\nPart-of: {sid}")
        if close:
            story.write_text(text + "\n")
            self.commit(f"chore: close {sid}\n\nAccepted.\n\nStory: {sid}")

    def test_HARN_024_S1_breaker_final_a_labelled_feature_story_keeps_trace_and_inv(self):
        """p2: a done feature story with a scenario and an invariant, no tests, carrying the upkeep label: the doctor
        still asks TRACE-1 and INV-1 of it (the label alone skips nothing)."""
        self.rules()
        self.write("docs/context/domain.md", "- [INV-001] [MUST] Conserved — class: conservation (S1)\n")
        self.integrity_story("PAY-001", 1, '"apps/api/src/pay/"', '"api", "integrity"', '"INV-001"')
        path = self.root / "backlog/stories/PAY-001-x.md"
        path.write_text(path.read_text().replace("+++\n## Context", 'risky = true\nupkeep = "harness-upgrade"\n+++\n## Context', 1))
        self.commit("feat: pay\n\nStory: PAY-001")
        out = self.doctor()
        self.assertIn("no active test title cites PAY-001.S1", out)
        self.assertIn("no active test title cites invariant INV-001 (INV-1)", out)
        self.assertIn("story PAY-001: not an upkeep story", out)

    def test_HARN_024_S1_breaker_final_an_upkeep_story_outside_its_footprint_is_checked(self):
        """p5: a UPG story whose upgrade commit also changes product code is no upkeep story to the doctor either."""
        self.rules()
        self.write("backlog/stories/UPG-001-keelokit-upgrade.md", self.UPG.format(sid="UPG-001", epic="UPG"))
        self.upkeep_commits("UPG-001", {"apps/api/src/auth.ts": "export const open = true\n"})
        out = self.doctor()
        self.assertIn("story UPG-001: acceptance criteria need scenario ids", out)
        self.assertIn("outside what an upkeep story of kind harness-upgrade may change", out)

    def test_HARN_024_S1_breaker_final_a_label_added_while_closing_is_checked(self):
        self.rules()
        plain = self.UPG.format(sid="UPG-001", epic="UPG").replace('upkeep = "harness-upgrade"\n', "")
        self.write("backlog/stories/UPG-001-keelokit-upgrade.md", plain)
        self.upkeep_commits("UPG-001", close=False)
        self.write("backlog/stories/UPG-001-keelokit-upgrade.md", self.UPG.format(sid="UPG-001", epic="UPG"))
        self.commit("chore: close UPG-001\n\nAccepted.\n\nStory: UPG-001")
        out = self.doctor()
        self.assertIn("story UPG-001: acceptance criteria need scenario ids", out)

    def test_HARN_024_S1_breaker_final_the_doctor_skips_exactly_what_the_ledger_holds_upkeep(self):
        """Parity: one rule. The doctor skips a story's scenarios exactly when `ledger.py upkeep --json` names its kind."""
        self.rules()
        self.write("backlog/stories/UPG-001-keelokit-upgrade.md", self.UPG.format(sid="UPG-001", epic="UPG"))
        self.write("backlog/stories/AUTH-001-keelokit-upgrade.md", self.UPG.format(sid="AUTH-001", epic="AUTH"))
        self.upkeep_commits("UPG-001")
        self.write("backlog/stories/UPG-002-keelokit-upgrade.md", self.UPG.format(sid="UPG-002", epic="UPG"))
        self.write("apps/web/src/x.ts", "export const x = 1\n")
        self.commit("chore: upgrade again\n\nPart-of: UPG-002")
        ledger = json.loads(sh(self.root, "python3", ".keelokit/bin/ledger.py", "upkeep", "--json"))["upkeep"]
        self.assertEqual(ledger, {"AUTH-001": None, "UPG-001": "harness-upgrade", "UPG-002": None})
        out = self.doctor()
        for sid, kind in ledger.items():
            self.assertEqual(f"story {sid}: acceptance criteria need scenario ids" in out, kind is None, (sid, out))

    def test_HARN_024_S1_a_done_upkeep_story_needs_no_scenario_nor_test(self):
        """An upgrade's upkeep story, as `ledger.py upkeep` writes it, carries no scenario; done, TRACE-1 skips it."""
        self.rules()
        self.write("backlog/stories/UPG-001-keelokit-upgrade.md",
                   '+++\nid = "UPG-001"\nepic = "UPG"\ntitle = "Keelokit upgrade 0.16.0 → 0.17.0"\nwave = 0\n'
                   'depends_on = []\ntouches = [".keelokit"]\ndimensions = ["logic"]\ninvariants = []\n'
                   'risky = true\nupkeep = "harness-upgrade"\n+++\n## Context\nx\n\n## Breaker rounds\n'
                   '- Decision · Leo · 2026-11-29 · accepted\n')
        self.upkeep_commits("UPG-001")
        out = self.doctor()
        self.assertIn("Backlog: 1/1 done", out)
        self.assertNotIn("UPG-001", out.replace("Backlog", ""))
        self.assertIn("harness healthy", out)

    def test_HARN_024_S1_upkeep_is_a_known_kind_on_a_risky_story(self):
        """`upkeep` never lets a story that is not risky, or an unknown kind, skip its scenarios and TRACE-1."""
        self.rules()
        for sid, extra in (("UPG-001", 'upkeep = "harness-upgrade"\n'), ("UPG-002", 'risky = true\nupkeep = "chore"\n')):
            self.write(f"backlog/stories/{sid}-u.md",
                       f'+++\nid = "{sid}"\nepic = "UPG"\ntitle = "t"\nwave = 0\ndepends_on = []\n'
                       f'touches = [".keelokit"]\ndimensions = ["logic"]\n{extra}+++\nx\n')
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        for sid in ("UPG-001", "UPG-002"):
            self.assertIn(f"story {sid}: upkeep is one of harness-upgrade, ledger-correction", out)
            self.assertIn(f"story {sid}: acceptance criteria need scenario ids", out)

    def test_HARN_024_S1_breaker2_two_open_upkeep_stories_never_clash_nor_come_next(self):
        """Breaker round 2: every upkeep story has wave 0 and the same touches; two open at once (a second delegated
        review before the person decides, an upgrade left open) are no wave clash, and none is offered as next."""
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.commit("chore: base\n\nNo-story: harness")
        for sid in ("COR-001", "COR-002"):
            self.write(f"backlog/stories/{sid}-ledger-corrections.md",
                       f'+++\nid = "{sid}"\nepic = "COR"\ntitle = "t"\nwave = 0\ndepends_on = []\n'
                       'touches = ["backlog/ledger-corrections.toml"]\ndimensions = ["logic"]\ninvariants = []\n'
                       'risky = true\nupkeep = "ledger-correction"\n+++\nx\n\n## Breaker rounds\n')
            self.commit(f"chore(ledger): delegated review\n\nPart-of: {sid}")
        out = self.doctor()
        self.assertNotIn("share wave", out)
        self.assertIn("next: AUTH-001", out)
        self.assertNotIn("COR-00", out)
        self.assertIn("harness healthy", out)

    def test_python_tests_that_do_not_really_run_cite_nothing(self):
        """Expected failures, a skipping pytestmark, a skipTest() first, installed code, a JS test under
        tests/ (outside the folders JS titles come from) and a file too deep to parse: none cite, none crash."""
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write("tests/test_a.py", "import unittest\n"
                                      "class T(unittest.TestCase):\n"
                                      "    @unittest.expectedFailure\n"
                                      "    def test_AUTH_001_S1_a(self): pass\n"
                                      "    def test_AUTH_001_S1_b(self):\n"
                                      "        'doc'\n"
                                      "        self.skipTest('later')\n")
        self.write("tests/test_b.py", "import pytest\npytestmark = pytest.mark.skip\ndef test_AUTH_001_S1_c(): pass\n")
        self.write("tests/test_c.py", "import pytest\n@pytest.mark.xfail\ndef test_AUTH_001_S1_d(): pass\n")
        self.write("tests/test_d.py", "import pytest\ndef test_AUTH_001_S1_e():\n    pytest.skip('later')\n")
        self.write("tests/.venv/lib/site-packages/x/test_x.py", "def test_AUTH_001_S1_vendored(): pass\n")
        self.write("tests/e.test.ts", "it('AUTH-001.S1 js under tests', () => {})\n")
        self.write("tests/test_deep.py", "x = " + "1+" * 20000 + "1\ndef test_AUTH_001_S1_deep(): pass\n")  # RecursionError in ast
        self.write("apps/api/a.test.ts", "it('AUTH-001.S10 ok', () => {})\n")
        self.commit("feat: x\n\nStory: AUTH-001")
        out = self.doctor()
        self.assertIn("no active test title cites AUTH-001.S1 (TRACE-1)", out)
        self.assertNotIn("Traceback", out)

    def test_a_python_file_that_does_not_parse_cites_nothing(self):
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write("tests/test_auth.py", "def test_AUTH_001_S1_x(:\n")
        self.commit("feat: x\n\nStory: AUTH-001")
        self.assertIn("no active test title cites AUTH-001.S1, AUTH-001.S10", self.doctor())

    def test_wave_collisions_and_scope(self):
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/src/auth/"'))
        self.write("backlog/stories/AUTH-002-b.md", STORY.format(id="AUTH-002", wave=1, touches='"apps/api/src/auth/login.ts"'))
        self.commit("init")
        self.assertIn("share wave 1 but both touch apps/api/src/auth/", self.doctor())
        sh(self.root, "git", "checkout", "-q", "-b", "auth-001")
        self.write("apps/api/src/auth/signup.ts", "export {}\n")
        self.write("apps/web/src/App.tsx", "export {}\n")
        self.commit("wip")
        out = self.doctor("--scope", "AUTH-001")
        self.assertIn("apps/web/src/App.tsx", out)
        self.assertNotIn("signup.ts", out)

    def test_INT_202_every_file_under_backlog_stories_is_a_story_a_warning_or_an_error(self):
        """The class: the doctor and the dashboard read the same backlog/stories/*.md, so they must
        sort every file the same way. A file that doesn't open with a `+++` line isn't a Keelokit story
        (an adopted repo's own tickets, a README, YAML front matter): the doctor warns and ignores it,
        and the dashboard doesn't list it. A file that opens with `+++` is a story: shown when the
        doctor accepts it, and an ERROR naming it when it can't (the dashboard never drops one the
        doctor passes, and the doctor never drops one silently)."""
        self.rules()
        valid = STORY.format(id="{id}", wave=1, touches='"apps/{id}/"')
        files = {  # name → (content, what it is)
            "GH-042.md": ("# GH-042: login is slow\n\nSteps: open /login.\n", "not a story"),
            "README.md": ("# Our tickets\n\nOne file per ticket.\n", "not a story"),
            "empty.md": ("", "not a story"),
            "yaml.md": ("---\ntitle: from another tool\n---\nbody\n", "not a story"),
            "later.md": ("Notes\n+++\nid = \"AUTH-009\"\n+++\n", "not a story"),
            "AUTH-001-ok.md": (valid.replace("{id}", "AUTH-001"), "story"),
            "AUTH-002-ok.md": (valid.replace("{id}", "AUTH-002"), "story"),
            "AUTH-003-toml.md": ("+++\nid = \n+++\nScenario: [S1] x\n", "broken"),
            "AUTH-004-open.md": ("+++\nid = \"AUTH-004\"\nScenario: [S1] x\n", "broken"),
            "AUTH-005-crlf.md": (valid.replace("{id}", "AUTH-005").replace("\n", "\r\n"), "story"),
            "AUTH-006-bom.md": ("﻿" + valid.replace("{id}", "AUTH-006"), "broken"),
            "AUTH-007-noid.md": ("+++\ntitle = \"x\"\n+++\nScenario: [S1] x\n", "broken"),
            "AUTH-008-notes.md": ("Notes for AUTH-008, not a story.\n", "not a story"),
            "AUTH-010-eof.md": (valid.replace("{id}", "AUTH-010").split("\n+++\n")[0] + "\n+++", "story"),
        }
        for name, (text, _) in files.items():
            (self.root / "backlog/stories").mkdir(parents=True, exist_ok=True)
            (self.root / "backlog/stories" / name).write_bytes(text.encode())
        self.commit("init")
        out = self.doctor()
        lines = out.splitlines()
        dash = json.loads(subprocess.run(
            [sys.executable, str(DASHBOARD), "--root", str(self.root), "--json"],
            capture_output=True, text=True, check=True).stdout)
        shown = {Path(s["path"]).name for s in dash["stories"]}
        for name, (_, kind) in files.items():
            with self.subTest(name):
                said = [l for l in lines if f"backlog/stories/{name}" in l]
                errs = [l for l in said if l.lstrip().startswith("ERROR")]
                warns = [l for l in said if l.lstrip().startswith("warn")]
                if kind == "not a story":
                    self.assertEqual(errs, [], out)
                    self.assertTrue(any("not a Keelokit story" in l for l in warns), out)
                    self.assertNotIn(name, shown)
                elif kind == "story":
                    self.assertEqual(said, [], out)
                    self.assertIn(name, shown)
                else:
                    self.assertTrue(errs, f"a broken story must be an ERROR naming it:\n{out}")
                    self.assertNotIn(name, shown)
        self.assertIn("Backlog: 0/5 done", out)  # the four stories and AUTH-007's, with its errors
        # Only non-stories: the doctor stays healthy and --ci passes (INV-006 works both ways).
        for name, (_, kind) in files.items():
            if kind == "broken" or name == "AUTH-010-eof.md":  # the last has no scenarios, so no body
                (self.root / "backlog/stories" / name).unlink()
        self.commit("drop broken")
        self.assertIn("harness healthy", self.doctor())
        ci = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(ci.returncode, 0, ci.stdout)
        # --scope on an id whose only file isn't a story says why it found no story.
        scope = self.doctor("--scope", "AUTH-008")
        self.assertIn("No story AUTH-008", scope)
        self.assertIn("backlog/stories/AUTH-008-notes.md: not a Keelokit story", scope)


    def integrity_story(self, sid: str, wave: int, touches: str, dims: str, invariants: str = "") -> None:
        text = STORY.format(id=sid, wave=wave, touches=touches).replace('dimensions = ["api"]', f"dimensions = [{dims}]")
        if invariants:
            text = text.replace("+++\n## Context", f"invariants = [{invariants}]\n+++\n## Context", 1)
        self.write(f"backlog/stories/{sid}-x.md", text)

    def test_invariants_need_a_class_and_a_test_once_their_story_is_done(self):
        self.rules()
        self.write("docs/context/domain.md", """\
            # Domain
            - [INV-001] [MUST] Charged equals refunded plus held plus fee — class: conservation (S1)
            - [INV-002] [MUST] A reminder is sent at most once — class: someday (S1)
            - [INV-003] [MUST] A slot never takes more bookings than its capacity (S1)
            <!-- - [INV-009] commented out — class: nope -->
            """)
        self.integrity_story("PAY-001", 1, '"apps/api/src/pay/"', '"api", "integrity"', '"INV-001", "INV-404"')
        self.integrity_story("PAY-002", 1, '"apps/api/src/other/"', '"api", "integrity"')
        self.integrity_story("PAY-003", 2, '"apps/api/src/third/"', '"api"', '"INV-002"')
        out = self.doctor()
        self.assertIn("INV-002 needs 'class:", out)
        self.assertIn("INV-003 needs 'class:", out)
        self.assertNotIn("INV-009", out)
        self.assertIn("PAY-001: invariants INV-404 are not defined", out)
        self.assertIn("PAY-002: declares 'integrity' — list the invariants", out)
        self.assertIn("PAY-003: lists invariants — declare the 'integrity' dimension", out)
        self.assertIn("warn  invariant INV-003", out)

        self.write("docs/context/domain.md", "- [INV-001] [MUST] Conserved — class: conservation (S1)\n")
        for sid in ("PAY-002", "PAY-003"):
            (self.root / f"backlog/stories/{sid}-x.md").unlink()
        self.integrity_story("PAY-001", 1, '"apps/api/src/pay/"', '"api", "integrity"', '"INV-001"')
        self.write("apps/api/pay.test.ts", "it('PAY-001.S1 ok', () => {})\nit('PAY-001.S10 ok', () => {})\nit.skip('INV-001 conserved', () => {})\n")
        self.commit("feat: pay\n\nStory: PAY-001")
        self.assertIn("no active test title cites invariant INV-001 (INV-1)", self.doctor())
        self.write("apps/api/pay.test.ts", "it('PAY-001.S1 ok', () => {})\nit('PAY-001.S10 ok', () => {})\nit('INV-001 conserved for any split', () => {})\n")
        self.assertIn("harness healthy", self.doctor())

    def test_critical_areas_force_integrity_and_go_one_story_at_a_time(self):
        self.rules()
        self.write("docs/context/domain.md", "- [INV-001] [MUST] Conserved — class: conservation (S1)\n")
        self.write("apps/api/src/pay/charge.ts", "export const charge = 1;\n")
        self.write("apps/api/src/pay/charge.spec.ts", "it('x', () => {})\n")
        self.write("packages/shared/src/allocate.ts", "export const a = 1;\n")
        self.write(".keelokit/critical.toml", """\
            mutation_break = 70
            [[area]]
            name = "money"
            why = "charges and refunds"
            paths = ["apps/api/src/pay/", "packages/shared/src/allocate.ts"]
            [[area]]
            name = "ghost"
            why = "gone"
            paths = ["apps/api/src/nope/"]
            """)
        self.integrity_story("PAY-001", 1, '"apps/api/src/pay/"', '"api"')
        self.integrity_story("PAY-002", 1, '"packages/shared/"', '"logic", "integrity"', '"INV-001"')
        self.integrity_story("PAY-003", 1, '"apps/web/"', '"ux"')
        self.commit("init")
        out = self.doctor()
        self.assertIn("area 'ghost' points at 'apps/api/src/nope/', which does not exist", out)
        self.assertIn("PAY-001: touches critical area money — declare 'integrity'", out)
        self.assertIn("stories PAY-001 and PAY-002 share wave 1 and critical area money", out)
        self.assertNotIn("PAY-003 share", out)
        self.assertNotIn("PAY-003: touches", out)

        self.write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/src/pay/", "packages/shared/src/allocate.ts"]\n')
        self.assertEqual(
            self.doctor("--critical").split(),
            ["apps/api/src/pay/charge.ts", "packages/shared/src/allocate.ts"],
        )
        self.commit("areas")
        sh(self.root, "git", "checkout", "-q", "-b", "pay")
        self.assertEqual(self.doctor("--critical", "--changed").split(), [])
        self.write("packages/shared/src/allocate.ts", "export const a = 2;\n")
        self.assertEqual(self.doctor("--critical", "--changed").split(), ["packages/shared/src/allocate.ts"])

    def test_LOG_304_a_done_story_in_a_critical_area_without_integrity_stays_visible(self):
        """LOG-304: the critical-area check skipped done stories, so a story that shipped critical code
        without 'integrity' was never reported again. It stays an error while the story is pending
        and becomes a warning once it's done (an area declared after the code shipped mustn't turn
        CI red retroactively, but the gap mustn't go silent)."""
        self.rules()
        self.write("apps/api/src/pay/charge.ts", "export const charge = 1;\n")
        self.write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/src/pay/"]\n')
        self.integrity_story("PAY-001", 1, '"apps/api/src/pay/"', '"api"')
        self.commit("init")
        self.assertRegex(self.doctor(), r"ERROR\s+story PAY-001: touches critical area money")
        self.commit("feat: pay\n\nStory: PAY-001")
        out = self.doctor()
        self.assertNotRegex(out, r"ERROR\s+story PAY-001: touches critical area")
        self.assertRegex(out, r"warn\s+story PAY-001 is done but touches critical area money without 'integrity'")

    def test_scope_catches_undeclared_critical_work_and_edited_acceptance_tests(self):
        self.rules()
        self.write("apps/api/src/pay/charge.ts", "export const charge = 1;\n")
        self.write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/src/pay/"]\n')
        self.integrity_story("AUTH-001", 1, '"apps/api/"', '"api"')
        self.commit("init")
        sh(self.root, "git", "checkout", "-q", "-b", "auth-001")
        self.write("apps/api/src/auth.spec.ts", "it('AUTH-001.S1', () => {})\n")
        self.commit("test(AUTH-001): acceptance tests")
        self.write("apps/api/src/auth.ts", "export {}\n")
        self.commit("feat: auth")
        self.assertIn("all 2 changed files are within its touches", self.doctor("--scope", "AUTH-001"))
        self.write("apps/api/src/auth.spec.ts", "it('AUTH-001.S1', () => { expect(1) })\n")
        self.commit("test(AUTH-001): the scenario asked for 401, not 403")
        self.assertIn("within its touches", self.doctor("--scope", "AUTH-001"))
        self.write("apps/api/src/auth.spec.ts", "it.skip('AUTH-001.S1', () => {})\n")
        self.write("apps/api/src/pay/charge.ts", "export const charge = 2;\n")
        self.commit("feat: make it pass")
        out = self.doctor("--scope", "AUTH-001")
        self.assertIn("acceptance tests changed outside a 'test(AUTH-001): …' commit", out)
        self.assertIn("apps/api/src/auth.spec.ts", out)
        self.assertIn("changed critical area money but does not declare 'integrity'", out)

    def test_INT_1_without_main_nothing_counts_as_done_and_diffs_fail_safe(self):
        """INV-005: a PR checked out without main (actions/checkout's default depth, a detached
        HEAD) must not count its own `Story:` trailers as done, nor diff HEAD against itself."""
        self.rules()
        self.write("apps/api/src/pay/charge.ts", "export const charge = 1;\n")
        self.write("apps/api/src/pay/refund.ts", "export const refund = 1;\n")
        self.write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/src/pay/"]\n')
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/src/auth/"'))
        self.write("apps/api/a.test.ts", "it('AUTH-001.S1 ok', () => {})\nit('AUTH-001.S10 ok', () => {})\n")
        self.commit("init")
        sh(self.root, "git", "checkout", "-q", "--detach")
        sh(self.root, "git", "branch", "-q", "-D", "main")
        self.write("apps/api/src/pay/charge.ts", "export const charge = 2;\n")
        self.commit("feat: sign up\n\nStory: AUTH-001")
        for ref in ("main", "origin/main"):
            self.assertEqual(sh(self.root, "git", "rev-parse", "--verify", "--quiet", ref), "")

        out = self.doctor()
        self.assertIn("Backlog: 0/1 done", out)
        self.assertIn("ERROR no main or origin/main to count done stories from", out)
        self.assertNotIn("harness healthy", out)
        ci = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(ci.returncode, 0)  # INV-006

        scope = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--scope", "AUTH-001"],
                               cwd=self.root, capture_output=True, text=True)
        self.assertEqual(scope.returncode, 2)
        self.assertIn("no main or origin/main", scope.stdout)
        self.assertNotIn("within its touches", scope.stdout)

        # Unknown base → every critical file counts as changed, like `pnpm verify` with no origin/main.
        self.assertEqual(self.doctor("--critical", "--changed").split(),
                         ["apps/api/src/pay/charge.ts", "apps/api/src/pay/refund.ts"])

        # Fetching main (CI: fetch-depth: 0) brings the real answer back.
        sh(self.root, "git", "branch", "-q", "main", "HEAD~1")
        self.assertIn("Backlog: 0/1 done", self.doctor())
        self.assertNotIn("no main or origin/main", self.doctor())
        self.assertEqual(self.doctor("--critical", "--changed").split(), ["apps/api/src/pay/charge.ts"])

    def invoke(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=self.root, capture_output=True, text=True)

    def test_DX_8_scope_without_an_id_asks_for_one(self):
        """`--scope` with no story id printed 'No story  in backlog/stories' (the id left blank)
        and exited 1, as if it had looked for a story."""
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.commit("init")
        for args in (["--scope"], ["--scope", ""], ["--scope", "--brief"]):
            with self.subTest(args):
                run = self.invoke(*args)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertEqual(run.stdout, "")
                self.assertIn("usage: doctor.py --scope ID", run.stderr)
                self.assertNotIn("No story", run.stderr)

    def test_DX_8_only_the_command_lines_the_docstring_documents_run(self):
        """The class behind DX-8: an argument line the doctor doesn't expect (a missing id, an
        unknown mode, a stray extra argument) must not run something else. Every command line the
        docstring documents runs; every other one exits 2 with the usage on stderr, no traceback."""
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.commit("init")
        documented, usages = [], []
        for line in re.findall(r"(?m)^    python3 \.keelokit/bin/doctor\.py(.*)$", DOCTOR.read_text()):
            tokens = []
            for token in line.split():
                if not re.fullmatch(r"--[a-z]+|ID|\[--[a-z]+\]", token):
                    break
                tokens.append(token)
            usages.append(" ".join(["doctor.py", *tokens]))
            forms = [[]]
            for token in tokens:
                if token.startswith("["):
                    forms += [f + [token.strip("[]")] for f in forms]
                else:
                    forms = [f + ["AUTH-001" if token == "ID" else token] for f in forms]
            documented += forms
        for form in ([], ["--brief"], ["--ci"], ["--scope", "AUTH-001"], ["--critical"], ["--critical", "--changed"]):
            self.assertIn(form, documented)
        for args in documented:
            with self.subTest(args):
                run = self.invoke(*args)
                self.assertNotIn("usage:", run.stdout + run.stderr)
                self.assertNotIn("Traceback", run.stdout + run.stderr)
        undocumented = [["--bogus"], ["brief"], ["-b"], ["--scope"], ["--scope", ""], ["--scope", "-x"],
                        ["--changed"], ["--changed", "--critical"]]
        undocumented += [args + ["extra"] for args in documented]
        for args in undocumented:
            with self.subTest(args):
                run = self.invoke(*args)
                self.assertEqual(run.returncode, 2, (run.stdout, run.stderr))
                self.assertEqual(run.stdout, "")
                self.assertIn("usage:", run.stderr)
                self.assertNotIn("Traceback", run.stderr)
        for flag in ("-h", "--help"):  # asked for, the usage goes to stdout and exits 0
            run = self.invoke(flag)
            self.assertEqual((run.returncode, run.stderr), (0, ""))
            for usage in usages:
                self.assertIn(usage, run.stdout)

    def test_INT_1_ci_jobs_that_read_history_against_main_fetch_it(self):
        """The class behind INT-1: a CI job that compares against main (doctor, mutation, a
        gitleaks history scan, verify) on a shallow checkout sees no main at all."""
        repo = Path(__file__).resolve().parents[1]
        reads_main = re.compile(r"doctor\.py|pnpm (mutation|verify)|scripts/(verify|mutation)\.sh|gitleaks[^\n]*\bgit\b")
        paths = sorted([*(repo / "template/.github/workflows").glob("*.y*ml*"), *(repo / ".github/workflows").glob("*.y*ml")])
        self.assertTrue(paths)
        # Jobs are read with the doctor's own ci_job() (LOG-202), from a scratch repo holding one
        # workflow at a time, with the template's Jinja tags dropped (every app's jobs at once).
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            (scratch / ".keelokit/bin").mkdir(parents=True)
            (scratch / ".github/workflows").mkdir(parents=True)
            (scratch / ".keelokit/bin/doctor.py").write_text(DOCTOR.read_text())
            ci_job = runpy.run_path(str(scratch / ".keelokit/bin/doctor.py"), run_name="doctor")["ci_job"]
            jobs = []
            for path in paths:
                text = re.sub(r"\{%.*?%\}", "", path.read_text())
                (scratch / ".github/workflows/ci.yml").write_text(text)
                for job in dict.fromkeys(re.findall(r"(?m)^\s+([\w-]+):", text)):
                    if (body := ci_job(job)) is not None:
                        jobs.append((path, job, body))
        self.assertGreaterEqual(len(jobs), 10)
        checked = 0
        for path, job, body in jobs:
            if not reads_main.search(body):
                continue
            checked += 1
            self.assertRegex(body, r"uses: actions/checkout@[^\n]*\n\s+with:\n(\s+[\w-]+:[^\n]*\n)*?\s+fetch-depth: 0",
                             f"{path.relative_to(repo)}: job '{job}' reads history against main but its "
                             "checkout is shallow; add `fetch-depth: 0`")
        self.assertGreaterEqual(checked, 3)  # secrets, checks, mutation in the template

    def test_INT_2_a_hand_edited_state_or_exception_is_an_error_not_a_traceback(self):
        """INT-2 (and LOG-2): an invalid state.toml or an exception whose `expires` isn't a date
        crashed every mode, even the SessionStart `--brief`. Each is an ERROR like any other."""
        self.rules(self.rule("R-HOOK", "git-hook:pre-commit"))
        for rel, text, error in [
            (".keelokit/state.toml", "[gates\nthis is not valid toml", ".keelokit/state.toml: invalid TOML"),
            (".keelokit/exceptions.toml",
             '[[exception]]\nrule = "R-HOOK"\nreason = "r"\napprover = "Leo"\nexpires = "not-a-date"\n',
             "exception for R-HOOK: 'expires' is not a date (YYYY-MM-DD) or 'permanent' ('not-a-date')"),
        ]:
            with self.subTest(rel):
                self.write(rel, text)
                brief = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--brief"], cwd=self.root, capture_output=True, text=True)
                self.assertEqual((brief.returncode, brief.stderr), (0, ""))
                self.assertIn("Harness errors:", brief.stdout)
                ci = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True, text=True)
                self.assertEqual((ci.returncode, ci.stderr), (1, ""))  # INV-006
                self.assertIn(f"ERROR {error}", ci.stdout)
                (self.root / rel).unlink()

    def test_INT_2_bytes_directories_and_paths_outside_the_repo_are_errors_not_tracebacks(self):
        """INT-2, the rest of the class: a hand-edited file saved as Latin-1 (a Spanish user's
        state.toml or story), a directory where an enforcer reads a file (`test:apps/web`,
        `file:apps#x`), an absolute glob and a critical area outside the repo each crashed the doctor."""
        (self.root / "apps/web").mkdir(parents=True)
        self.write("backlog/stories/AUTH-002-b.md", STORY.format(id="AUTH-002", wave=1, touches='"apps/api/"'))
        self.commit("init")
        cases = [
            (".keelokit/state.toml", b'[gates]\nintake = "raz\xf3n"\n', ".keelokit/state.toml: not UTF-8 (byte 0xf3"),
            ("backlog/stories/AUTH-001-a.md",
             STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"').replace('title = "t"', 'title = "Autenticaci\xf3n"').encode("latin-1"),
             "backlog/stories/AUTH-001-a.md: not UTF-8 (byte 0xf3"),
            (".keelokit/rules.local.toml", self.rule("L-1", "test:apps/web").encode(), "rule L-1: 'apps/web' is a directory"),
            (".keelokit/rules.local.toml", self.rule("L-1", "file:apps#x").encode(), "rule L-1: apps: is a directory"),
            (".keelokit/rules.local.toml", self.rule("L-1", "test:/tmp/*").encode(), "rule L-1: '/tmp/*' must be a path relative to the repo root"),
            (".keelokit/critical.toml", b'[[area]]\nname = "etc"\nwhy = "w"\npaths = ["/etc/hostname"]\n',
             ".keelokit/critical.toml: area 'etc' path '/etc/hostname' must be a path relative to the repo root"),
        ]
        for rel, data, error in cases:
            with self.subTest(error):
                (self.root / rel).write_bytes(data)
                for args, code in ([["--brief"], 0], [["--ci"], 1], [["--critical", "--changed"], None], [["--scope", "AUTH-001"], None]):
                    run = subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=self.root, capture_output=True, text=True)
                    self.assertNotIn("Traceback", run.stdout + run.stderr, args)
                    self.assertIn(run.returncode, (code,) if code is not None else (0, 1, 2), (args, run.stdout, run.stderr))
                ci = self.doctor("--ci")
                self.assertIn(f"ERROR {error}", ci)
                (self.root / rel).unlink()
        # A done story whose invariant isn't a plain id (it went into a regex unescaped).
        self.write("backlog/stories/AUTH-003-c.md", STORY.format(id="AUTH-003", wave=2, touches='"apps/c/"')
                   .replace('dimensions = ["api"]', 'dimensions = ["integrity"]\ninvariants = ["INV-(1"]'))
        self.commit("feat: c\n\nStory: AUTH-003")
        run = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stderr), (1, ""))
        self.assertIn("no active test title cites invariant INV-(1", run.stdout)

    def test_profile_decides_which_rules_apply_and_warns_on_drift(self):
        self.rules(
            self.rule("R-UI", "test:missing.test.ts") + 'needs = ["ui"]\n',
            self.rule("R-ALL", "test:missing.test.ts"),
        )
        self.write(".keelokit/profile.toml", 'kind = "plugin"\ntraits = ["developer-facing"]\n')
        out = self.doctor()
        self.assertNotIn("rule R-UI:", out)  # a plugin without UI isn't held to UI rules
        self.assertIn("rule R-ALL:", out)
        self.assertIn("not applicable: R-UI", out)
        # The repo grows a database the profile doesn't know about: the doctor says so.
        self.write("prisma/schema.prisma", "// schema\n")
        self.assertIn("profile: the repo shows `database` (prisma/schema.prisma)", self.doctor())
        # And the other way round: a structural trait nothing backs.
        self.write(".keelokit/profile.toml", 'kind = "plugin"\ntraits = ["developer-facing", "database", "mobile"]\n')
        out = self.doctor("--brief")
        self.assertIn("Profile drift: the profile lists `mobile` but nothing in the repo shows it yet", out)
        self.assertNotIn("`database` but nothing", out)

    def test_mobile_project_without_a_local_block_is_told_how_to_launch_the_app(self):
        """RUN-1: the run-local script is there but profile.toml doesn't say where the app is."""
        self.rules()
        self.write("apps/mobile/app.json", "{}")
        self.write(".keelokit/bin/run-local.sh", "#!/bin/bash\n")
        self.write(".keelokit/profile.toml", 'kind = "mobile-app"\ntraits = ["mobile"]\n')
        self.assertIn("RUN-1: .keelokit/profile.toml has no [local] block", self.doctor())
        self.write(".keelokit/profile.toml", 'kind = "mobile-app"\ntraits = ["mobile"]\n\n[local]\nmobile_dir = "apps/mobile"\n')
        self.assertNotIn("RUN-1:", self.doctor())
        # a project that doesn't carry the script yet (before this version) isn't nagged
        self.write(".keelokit/profile.toml", 'kind = "mobile-app"\ntraits = ["mobile"]\n')
        (self.root / ".keelokit/bin/run-local.sh").unlink()
        self.assertNotIn("RUN-1:", self.doctor())

    def test_profile_must_be_diagnosed(self):
        self.write(".keelokit/profile.toml", 'kind = "unknown"\ntraits = ["ui", "blockchain"]\n')
        out = self.doctor()
        self.assertIn("the project's kind isn't diagnosed yet", out)
        self.assertIn("unknown traits blockchain", out)

    def test_escape_log_names_the_check_left_behind(self):
        self.rules()
        self.write("docs/escapes.md", """\
            | Id | Date | Found by | What escaped | Class | Check added |
            |---|---|---|---|---|---|
            | ESC-001 | 2026-09-01 | breaker | Two taps booked the last seat twice | limit | race test on POST /bookings |
            | ESC-002 | 2026-09-02 | bugbash | Reminder sent twice | once |  |
            """)
        out = self.doctor()
        self.assertIn("Escapes logged: 2", out)
        self.assertIn("ESC-002 needs", out)
        self.assertNotIn("ESC-001 needs", out)

    def assert_remedies_run_here(self, out: str) -> list[str]:
        """Every command the output tells you to run exists in this repo: the doctor by its own path,
        git, `chmod +x`, or a package manager whose install step or script the repo's package.json has."""
        pkg = json.loads((self.root / "package.json").read_text()) if (self.root / "package.json").exists() else None
        remedies = re.findall(r"\bruns? `([^`]+)`", out)
        for cmd in remedies:
            words = cmd.split()
            if words[0] == "python3":
                self.assertTrue((self.root / words[1]).is_file(), cmd)
            elif words[0] == "git" or words[:2] == ["chmod", "+x"]:
                continue
            else:
                self.assertIn(words[0], ("pnpm", "npm", "yarn", "bun"), f"unknown command: {cmd}")
                self.assertIsNotNone(pkg, f"`{cmd}` in a repo without package.json")
                if words[1] != "install":
                    self.assertEqual(words[1], "run", f"`{cmd}`: say `run`, a built-in may shadow the script")
                    self.assertIn(words[2], pkg.get("scripts", {}), cmd)
        if pkg is None:
            self.assertNotRegex(out, r"\b(pnpm|npm|yarn)\b", "a package manager named in a repo without package.json")
        return remedies

    def test_CPY_1_fix_it_text_names_only_commands_the_repo_has(self):
        """The doctor told every repo to run pnpm's `doctor` (pnpm's own command, which never runs
        the script) and `pnpm install`, even one with no package.json (an adopted repo, this one)."""
        self.rules(self.rule("R-HOOK", "git-hook:pre-commit"), self.rule("R-PUSH", "git-hook:pre-push"))
        self.write(".keelokit/bin/guard.py", "")
        cases = {
            "no package.json, no hooks": ({}, "add a 'pre-commit' hook that runs `python3 .keelokit/bin/guard.py git-pre-commit`"),
            # HARN-004 (ESC-277): the plugin's SessionStart never turns them on; the person runs the command.
            "the hooks ship in .githooks": ({".githooks/pre-commit": "#!/bin/sh\n", ".githooks/pre-push": "#!/bin/sh\n"},
                                            ("SessionStart", "`git config core.hooksPath .githooks`")),
            "generated project": ({"package.json": json.dumps({"packageManager": "pnpm@10.33.0", "scripts": {
                "prepare": "git config core.hooksPath .githooks || true", "doctor": "python3 .keelokit/bin/doctor.py"}}),
                ".githooks/pre-commit": "#!/bin/sh\n"}, "run `pnpm install`"),
            "husky with npm": ({"package.json": json.dumps({"scripts": {"prepare": "husky"}}), "package-lock.json": "{}"},
                               "run `npm install`"),
            "yarn lockfile": ({"package.json": json.dumps({"scripts": {"postinstall": "husky install"}}), "yarn.lock": ""},
                              "run `yarn install`"),
            "package.json without an install step": ({"package.json": json.dumps({"scripts": {"doctor": "x"}})},
                                                     "add a 'pre-push' hook, or map or except"),
            "package.json that isn't JSON": ({"package.json": "{not json"}, "add a 'pre-commit' hook"),
        }
        for name, (files, hint) in cases.items():
            with self.subTest(name):
                for f in ("package.json", "package-lock.json", "yarn.lock"):
                    (self.root / f).unlink(missing_ok=True)
                shutil.rmtree(self.root / ".githooks", ignore_errors=True)
                for f, text in files.items():
                    self.write(f, text)
                out, brief = self.doctor(), self.doctor("--brief")
                for h in (hint,) if isinstance(hint, str) else hint:
                    self.assertIn(h, out)
                self.assertNotIn("a human runs `git config core.hooksPath", out)
                self.assertNotIn("Traceback", out + brief)
                self.assertIn("Harness errors:", brief)
                if name != "package.json that isn't JSON":
                    self.assertTrue(self.assert_remedies_run_here(out), out)
                    self.assertTrue(self.assert_remedies_run_here(brief), brief)

    def test_CPY_1_no_doc_runs_a_script_that_a_pnpm_command_shadows(self):
        """The class: a package script named like a pnpm command (`doctor`) only runs as `pnpm run
        <name>`; `pnpm <name>` runs pnpm's own command and says nothing about the harness."""
        repo = Path(__file__).resolve().parents[1]
        scripts = set(re.findall(r'^\s*"([\w:-]+)":', (repo / "template/package.json.jinja").read_text().split('"scripts"', 1)[1]
                                 .split("\n  }", 1)[0], re.M))
        shadowed = scripts & PNPM_COMMANDS
        self.assertIn("doctor", shadowed)
        tracked = subprocess.run(["git", "ls-files"], cwd=repo, capture_output=True, text=True, check=True).stdout.split()
        found = []
        for rel in tracked:
            if rel == "CHANGELOG.md" or rel.startswith("docs/bugbash/") or rel.endswith((".png", ".svg", ".ico", ".zip")):
                continue
            try:
                text = (repo / rel).read_text(encoding="utf-8")
            except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
                continue
            for m in re.finditer(rf"\bpnpm\s+({'|'.join(map(re.escape, shadowed))})\b", text):
                found.append(f"{rel}:{text[:m.start()].count(chr(10)) + 1}: {m.group(0)}")
        self.assertEqual(found, [], "say `pnpm run <script>` or `python3 .keelokit/bin/doctor.py`")

    def test_CPY_1_every_failing_check_names_only_commands_the_repo_has(self):
        """The class, dynamically: a failing enforcer of every kind the doctor knows (found in its
        source, so a new kind needs a case here), and the other checks that report an ERROR, in a
        repo without package.json, a generated project and a package.json without scripts: every
        command any line tells you to run must exist in that repo."""
        source = DOCTOR.read_text()
        body = source.split("def enforcer_problem", 1)[1].split("\ndef ", 1)[0]
        kinds = {k for m in re.finditer(r"kind (?:==|in) ([^:]+):", body) for k in re.findall(r'"([a-z-]+)"', m.group(1))}
        failing = {  # kind → enforcers that fail it, one per way it can fail
            "ci": ["ci:missing", "ci:soft", "ci:empty", "ci:off"],
            "git-hook": ["git-hook:pre-commit", "git-hook:pre-push", "git-hook:../x", "git-hook:post-merge",
                         "git-hook:post-checkout"],
            "claude-hook": ["claude-hook:nothere.py"],
            "test": ["test:missing.test.ts", "test:somedir", "test:b.test.ts", "test:*/none.test.ts", "test:/abs.test.ts"],
            "lint": ["lint:no-console", "lint:not-enabled"],
            "script": ["script:scripts/verify.sh"],
            "file": ["file:nope.json", 'file:tsconfig.json#"strict": true', "file:somedir#x"],
            "review": ["review:"],
            "unknown": ["bogus:x"],
        }
        self.assertEqual(kinds - failing.keys(), set(), "add a failing enforcer for each new kind")
        refs = [r for rs in failing.values() for r in rs]
        self.rules(*(self.rule(f"R-{i}", ref) for i, ref in enumerate(refs)),
                   '[[rule]]\nid = "R-NONE"\nlevel = "MUST"\nrule = "r"\nwhy = "w"\nenforced_by = []\n')
        self.write(".keelokit/bin/guard.py", "")
        self.write("b.test.ts", "it('works', () => {})\n")
        self.write("somedir/x.test.ts", "")
        self.write("tsconfig.json", '{"strict": false}')
        self.write(".git/hooks/post-merge", "")  # empty
        self.write(".git/hooks/post-checkout", "#!/bin/sh\nexit 0\n")  # not executable
        self.write(".keelokit/exceptions.toml", '[[exception]]\nrule = "R-0"\nreason = "r"\napprover = "a"\nexpires = 2000-01-01\n'
                   '[[exception]]\nrule = "R-GONE"\n')
        self.write(".keelokit/profile.toml", 'kind = "unknown"\ntraits = ["nope"]\n')
        self.write(".keelokit/critical.toml", 'mutation_break = 700\n[[area]]\nname = "a"\nwhy = "w"\npaths = ["gone/"]\n')
        self.write("docs/context/product.md", "# product\nIt should be robust. See [GAP-009].\n")
        self.write("docs/context/domain.md", "- [INV-001] no class\n")
        self.write("docs/escapes.md", "| ESC-001 | | | | | |\n")
        self.write("backlog/stories/AUTH-001-x.md", "+++\nid = \"AUTH-001\"\nstatus = \"done\"\ndepends_on = [\"X-1\"]\n+++\n")
        self.write("backlog/stories/bad.md", "+++\nfront matter never closed\n")
        shapes = {
            "no package.json": {},
            "generated project": {"package.json": json.dumps({"packageManager": "pnpm@10.33.0", "scripts": {
                "prepare": "git config core.hooksPath .githooks || true", "doctor": "python3 .keelokit/bin/doctor.py"}})},
            "package.json without scripts": {"package.json": "{}"},
        }
        for name, files in shapes.items():
            with self.subTest(name):
                (self.root / "package.json").unlink(missing_ok=True)
                for f, text in files.items():
                    self.write(f, text)
                out = self.doctor()
                for i, ref in enumerate(refs):
                    self.assertIn(f"ERROR rule R-{i}:", out, f"{ref} should fail in this fixture")
                self.assertGreaterEqual(out.count("ERROR"), len(refs) + 10, out)
                for text in (out, self.doctor("--ci"), self.doctor("--brief"), self.doctor("--scope", "AUTH-001")):
                    self.assertNotIn("Traceback", text)
                    self.assert_remedies_run_here(text)

    def test_CPY_1_no_doctor_message_names_a_package_manager(self):
        """The class, statically: every string the doctor can print, in both copies. Only
        hook_remedy may name a package manager (the one the repo's package.json installs with, which
        the dynamic cases check); any other remedy is the doctor by its path, a script under
        .keelokit/bin, git, `chmod +x` (a hook git won't run), or a /keelokit: skill, which every repo
        with the harness has."""
        repo = Path(__file__).resolve().parents[1]
        for copy in (DOCTOR, repo / ".keelokit/bin/doctor.py"):
            tree = ast.parse(copy.read_text())
            skip = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "hook_remedy":
                    skip |= {id(n) for n in ast.walk(node)}
                if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "LOCKFILES" for t in node.targets):
                    skip |= {id(n) for n in ast.walk(node)}
                if isinstance(node, (ast.Module, ast.FunctionDef)) and ast.get_docstring(node, clean=False) is not None:
                    skip.add(id(node.body[0].value))
            texts = [ast.unparse(n) if isinstance(n, ast.JoinedStr) else n.value for n in ast.walk(tree)
                     if id(n) not in skip and (isinstance(n, ast.JoinedStr)
                                               or isinstance(n, ast.Constant) and isinstance(n.value, str))]
            self.assertGreater(len(texts), 100, copy)
            for text in texts:
                # identifiers the lint program matches on, never printed: an ESLint plugin's meta.name and the file
                # it lints (HARN-033)
                for name in ("'eslint-plugin-pnpm'", "'pnpm-workspace.yaml'"):
                    text = text.replace(name, "''")
                with self.subTest(copy=str(copy.relative_to(repo)), text=text[:80]):
                    self.assertNotRegex(text, r"\b(pnpm|pnpx|npm|npx|yarn|bun|bunx)\b",
                                        "a package manager in a doctor message: an adopted repo may have none")
                    for cmd in re.findall(r"\bruns? `([^`]+)`", text):
                        self.assertRegex(cmd, r"^(\{DOCTOR_CMD\}|python3 \.keelokit/bin/\w+\.py\b|git |chmod \+x )", cmd)

    # ── LEDGER-001: an incomplete (shallow) history reads unknown, never a lower count ──
    def ledger_origin(self, critical: bool = False, migrations: bool = False, merges: bool = False) -> None:
        """Six stories, four done (AUTH-001..004), on main as: plan, AUTH-001, AUTH-002, AUTH-003,
        chore, AUTH-004, chore. A `--depth 3` clone keeps only the last three commits, so only
        AUTH-004's trailer is in it. `critical`: AUTH-001 and AUTH-002 share wave 1, a path and a
        critical area without 'integrity' (fine once done), and AUTH-004 lacks its S10 citation.
        `migrations`: AUTH-001 and AUTH-002 (wave 1) each add migrations (fine once done).
        `merges`: instead, each of AUTH-001..004 is one commit on a side branch merged with --no-ff."""
        self.rules()
        layout = {"AUTH-001": (1, "apps/api/a1/"), "AUTH-002": (1, "apps/api/a1/" if critical else "apps/api/a2/"),
                  "AUTH-003": (2, "apps/api/a3/"), "AUTH-004": (2, "apps/api/a4/"),
                  "AUTH-005": (3, "apps/api/a5/"), "AUTH-006": (3, "apps/api/a6/")}
        for sid, (wave, path) in layout.items():
            if migrations and sid in ("AUTH-001", "AUTH-002"):
                path += "migrations/"
            self.write(f"backlog/stories/{sid}-a.md", STORY.format(id=sid, wave=wave, touches=f'"{path}"'))
            self.write(f"{path}x.ts", "export {}\n")
        if critical:
            self.write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/a1/"]\n')
        cites = []
        for n in range(1, 5):
            cites.append(f"    def test_AUTH_00{n}_S1_works(self):\n        pass\n")
            if not (critical and n == 4):
                cites.append(f"    def test_AUTH_00{n}_S10_also_works(self):\n        pass\n")
        self.write("tests/test_auth.py", "import unittest\n\n\nclass T(unittest.TestCase):\n" + "\n".join(cites))
        self.commit("docs: plan AUTH")
        if merges:
            for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
                sh(self.root, "git", "checkout", "-q", "-b", sid.lower())
                self.commit(f"feat: {sid}\n\nStory: {sid}")
                sh(self.root, "git", "checkout", "-q", "main")
                sh(self.root, "git", "merge", "-q", "--no-ff", "-m", f"Merge {sid}", sid.lower())
            return
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003"):
            self.commit(f"feat: {sid}\n\nStory: {sid}")
        self.commit("chore: x")
        self.commit("feat: AUTH-004\n\nStory: AUTH-004")
        self.commit("chore: y")

    def ledger_clone(self, depth: int | None = 3) -> Path:
        where = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, where)
        clone = where / "clone"
        subprocess.run(["git", "clone", "-q", *([f"--depth={depth}"] if depth else []), f"file://{self.root}", str(clone)],
                       check=True, capture_output=True)
        shallow = sh(clone, "git", "rev-parse", "--is-shallow-repository").strip()
        self.assertEqual(shallow, "true" if depth else "false", "fixture: the clone is (not) shallow as intended")
        return clone

    @staticmethod
    def ledger_doctor(clone: Path, *args: str, ci: bool = False) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("CI", "GITHUB_ACTIONS")}
        if ci:
            env["CI"] = "1"
        return subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=clone, env=env,
                              capture_output=True, text=True)

    @staticmethod
    def backlog_line(out: str) -> str:
        return next((line for line in out.splitlines() if "Backlog" in line), "")

    def test_LEDGER_001_S1_a_shallow_clone_says_the_count_is_unknown_never_a_low_count(self):
        self.ledger_origin()
        clone = self.ledger_clone(3)
        out = self.ledger_doctor(clone, "--brief").stdout
        line = self.backlog_line(out)
        self.assertRegex(line.lower(), r"unknown", out)
        self.assertRegex(line.lower(), r"shallow", out)
        self.assertRegex(line, r"\b3\b", "the number of main's commits the clone has: " + out)
        # LEDGER-006: the reason is the ledger's, and so is the fix.
        self.assertIn("ledger.py history --ensure", line, out)
        self.assertNotRegex(out, r"\b\d+/6\b", "never a count read from a cut history: " + out)
        self.assertNotIn("Next ready stories", out, "any of them may be done")
        self.assertIn("Keelokit:", out, "the rest of --brief is still there")

    def test_LEDGER_001_S2_the_full_history_reads_as_today(self):
        self.ledger_origin()
        clone = self.ledger_clone(None)
        brief = self.ledger_doctor(clone, "--brief").stdout.splitlines()
        self.assertIn("Context gaps: 0 (0 blocking) · Backlog: 4/6 done", brief)
        self.assertIn("Next ready stories: AUTH-005, AUTH-006", brief)
        full = self.ledger_doctor(clone, "--ci")
        self.assertIn("  Backlog: 4/6 done · next: AUTH-005, AUTH-006", full.stdout.splitlines())
        self.assertNotRegex(full.stdout.lower(), r"shallow|unknown", full.stdout)
        self.assertIn("harness healthy", full.stdout)
        self.assertEqual(full.returncode, 0, full.stdout)

    def test_LEDGER_001_S3_INV_006_a_shallow_clone_in_ci_is_an_error_and_exits_non_zero(self):
        self.ledger_origin()
        clone = self.ledger_clone(3)
        ci = self.ledger_doctor(clone, "--ci", ci=True)
        errors = [line for line in ci.stdout.splitlines() if line.strip().startswith("ERROR")]
        self.assertTrue(any("fetch-depth: 0" in e for e in errors), ci.stdout)
        self.assertEqual(ci.returncode, 1, "INV-006: an error means a non-zero exit\n" + ci.stdout)
        # Without CI (a cloud session's pre-push verify) it is a warning, never silent, and not a red.
        local = self.ledger_doctor(clone, "--ci")
        lines = local.stdout.splitlines()
        self.assertTrue(any(l.strip().startswith("warn") and "shallow" in l.lower() for l in lines), local.stdout)
        self.assertFalse([l for l in lines if l.strip().startswith("ERROR")], local.stdout)
        self.assertEqual(local.returncode, 0, local.stdout)
        self.assertIn("unknown", self.backlog_line(local.stdout).lower(), local.stdout)
        self.assertNotRegex(local.stdout, r"\b\d+/6\b", local.stdout)

    def test_LEDGER_001_S5_no_story_is_judged_not_done_when_its_done_state_is_unknown(self):
        self.ledger_origin(critical=True)
        out = self.ledger_doctor(self.ledger_clone(3), "--ci").stdout
        lines = out.splitlines()
        errors = [l for l in lines if l.strip().startswith("ERROR")]
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003"):
            self.assertFalse([e for e in errors if sid in e], f"a false error against {sid}, maybe done:\n{out}")
        # The rules that need "not done" still say something: a warning that the done state is unknown.
        self.assertTrue(any(l.strip().startswith("warn") and "AUTH-001" in l and "unknown" in l.lower() for l in lines), out)
        # LEDGER-006: the ledger reads every state of a cut history as unknown, AUTH-004's too (its trailer
        # is in the clone), so no story counts as done there; the CI's full clone runs TRACE-1.
        self.assertNotIn("story AUTH-004 is done", out)

    def test_LEDGER_001_S2_a_clone_as_deep_as_main_reads_as_a_full_clone(self):
        """Breaker: `--depth N` with N = main's commit count lists the ROOT commit in the shallow file.
        The root has no parent, so nothing is cut: the history is complete and reads as today."""
        self.ledger_origin()
        n = int(sh(self.root, "git", "rev-list", "--count", "main").strip())
        clone = self.ledger_clone(n)
        root = sh(clone, "git", "rev-list", "--max-parents=0", "origin/main").split()
        shallow = (clone / ".git/shallow").read_text().split()
        self.assertTrue(set(root) & set(shallow), "fixture: the root commit is the shallow boundary")
        self.assertEqual(sh(clone, "git", "rev-list", "--count", "origin/main").strip(), str(n), "fixture: all of main")
        brief = self.ledger_doctor(clone, "--brief").stdout
        self.assertIn("Context gaps: 0 (0 blocking) · Backlog: 4/6 done", brief.splitlines(), brief)
        self.assertIn("Next ready stories: AUTH-005, AUTH-006", brief.splitlines(), brief)
        ci = self.ledger_doctor(clone, "--ci", ci=True)
        self.assertNotRegex(ci.stdout.lower(), r"shallow|unknown|fetch-depth", ci.stdout)
        self.assertIn("  Backlog: 4/6 done · next: AUTH-005, AUTH-006", ci.stdout.splitlines(), ci.stdout)
        self.assertEqual(ci.returncode, 0, ci.stdout)

    def test_LEDGER_001_S2_a_boundary_on_a_merged_side_commit_whose_parent_main_has_cuts_nothing(self):
        """Breaker: --no-ff merges of one-commit side branches, cloned as deep as main's first-parent
        chain. The shallow file lists a side commit whose parent the clone walks from main anyway:
        nothing is cut, so the count is exact. (A cut: a parent of a listed commit not in rev-list main.)"""
        self.ledger_origin(merges=True)
        n = int(sh(self.root, "git", "rev-list", "--first-parent", "--count", "main").strip())
        clone = self.ledger_clone(n)
        walked = set(sh(clone, "git", "rev-list", "origin/main").split())
        listed = set((clone / ".git/shallow").read_text().split()) & walked
        self.assertTrue(listed, "fixture: a boundary on main's history")
        parents = {q for c in listed for q in sh(self.root, "git", "rev-parse", f"{c}^@").split()}
        self.assertTrue(parents <= walked, "fixture: every parent of a listed commit is walked from main")
        brief = self.ledger_doctor(clone, "--brief").stdout
        self.assertIn("Context gaps: 0 (0 blocking) · Backlog: 4/6 done", brief.splitlines(), brief)
        ci = self.ledger_doctor(clone, "--ci", ci=True)
        self.assertNotRegex(ci.stdout.lower(), r"shallow|unknown|fetch-depth", ci.stdout)
        self.assertEqual(ci.returncode, 0, ci.stdout)

    def test_LEDGER_001_S1_a_listed_parent_present_but_not_walked_from_main_is_still_a_cut(self):
        """Breaker's probe: a full clone, then origin/main moved back with --depth 1. The listed
        commit's parent object is in the repo, but main's walk stops at it: history is cut."""
        self.ledger_origin()
        clone = self.ledger_clone(None)
        back = sh(self.root, "git", "rev-parse", "main~2").strip()
        subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", f"+{back}:refs/remotes/origin/main"],
                       cwd=clone, check=True, capture_output=True)
        self.assertEqual(sh(clone, "git", "rev-parse", "--is-shallow-repository").strip(), "true", "fixture")
        parent = sh(self.root, "git", "rev-parse", f"{back}^").strip()
        self.assertEqual(sh(clone, "git", "cat-file", "-t", parent).strip(), "commit", "fixture: the parent is here")
        self.assertNotIn(parent, sh(clone, "git", "rev-list", "origin/main").split(), "fixture: but not walked")
        out = self.ledger_doctor(clone, "--brief").stdout
        self.assertIn("unknown", self.backlog_line(out).lower(), out)
        self.assertNotRegex(out, r"\b\d+/6\b", out)
        ci = self.ledger_doctor(clone, "--ci", ci=True)
        self.assertEqual(ci.returncode, 1, ci.stdout)
        self.assertIn("fetch-depth: 0", ci.stdout)

    def test_LEDGER_001_S5_two_maybe_done_stories_adding_migrations_in_one_wave_warn_not_error(self):
        self.ledger_origin(migrations=True)
        out = self.ledger_doctor(self.ledger_clone(3), "--ci").stdout
        lines = out.splitlines()
        self.assertFalse([l for l in lines if l.strip().startswith("ERROR") and "MIG-1" in l], out)
        self.assertTrue(any(l.strip().startswith("warn") and "MIG-1" in l and "AUTH-001" in l and "unknown" in l.lower()
                            for l in lines), out)

    def test_LEDGER_001_INV_005_done_comes_from_main_only_when_main_s_history_is_complete(self):
        self.ledger_origin()
        # main cut: no number lower than the truth, in the brief or the full report.
        clone = self.ledger_clone(3)
        for args in (["--brief"], ["--ci"]):
            out = self.ledger_doctor(clone, *args).stdout
            for n in range(4):
                self.assertNotIn(f"{n}/6 done", out, out)
        # A shallow repo whose boundary is only on another branch (main complete) still counts.
        sh(self.root, "git", "checkout", "-q", "--orphan", "side")
        for i in range(3):
            self.commit(f"chore: side {i}")
        sh(self.root, "git", "checkout", "-q", "main")
        full = self.ledger_clone(None)
        subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", "side:refs/remotes/origin/side"],
                       cwd=full, check=True, capture_output=True)
        self.assertEqual(sh(full, "git", "rev-parse", "--is-shallow-repository").strip(), "true", "fixture")
        # LEDGER-006: the ledger reads a cut origin branch as an incomplete history too (broader than
        # needed, never a lower state: LEDGER-003's addendum), and the doctor says what the ledger says.
        brief = self.ledger_doctor(full, "--brief").stdout
        self.assertIn("Backlog: unknown, ", brief)
        self.assertNotRegex(brief, r"\b[0-3]/6 done", brief)



# ── LEDGER-004: the doctor reports the ledger's CORRECTION_* differences (S5, S6) ──
CORRECTIONS = "backlog/ledger-corrections.toml"


def correction_row(commit: str, story: str = "UXC-113", evidence: str = "train sheet 18") -> str:
    return (f'\n[[row]]\nstory = "{story}"\ncommit = "{commit}"\nkind = "backfill"\nevidence = "{evidence}"\n'
            'approver = "Leo"\ndate = "2026-11-25"\n')


class LedgerRepo:
    """A repo with the doctor and ledger.py, git isolated from the user's config (a mixin of TestCases)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k not in ("CI", "GITHUB_ACTIONS")}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        files = {".keelokit/bin/doctor.py": DOCTOR.read_text(), ".keelokit/bin/ledger.py": LEDGER.read_text(),
                 ".keelokit/harness/rules.toml": "", ".github/workflows/ci.yml": CI,
                 "docs/context/gaps.md": "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n",
                 "backlog/stories/UXC-113-a.md": STORY.format(id="UXC-113", wave=1, touches='"apps/api/a/"')}
        files |= {f"docs/context/{f}.md": f"# {f}\n" for f in ("product", "domain", "constraints", "environments")}
        for rel, text in files.items():
            self.write(rel, text)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.git("config", "commit.gpgsign", "false")
        self.commit("docs: plan\n\nNo-story: docs")
        self.write("apps/api/a/x.ts", "export {}\n")
        self.login = self.commit("feat: the login form")

    def write(self, rel: str, text: str) -> None:
        (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / rel).write_text(text)

    def git(self, *args: str) -> str:
        r = subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, f"fixture: git {' '.join(args)}\n{r.stderr}")
        return r.stdout

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def doctor_ci(self) -> subprocess.CompletedProcess:
        r = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, env=self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        return r

    def corrections(self, *rows: str) -> None:
        self.write(CORRECTIONS, "# Ledger corrections (append-only).\n" + "".join(rows))
        self.commit("chore: corrections\n\nNo-story: ledger")



class DoctorCorrectionsTest(LedgerRepo, unittest.TestCase):
    """With .keelokit/bin/ledger.py present, the doctor runs `ledger.py check --json`: a CORRECTION_* error
    is a doctor ERROR prefixed with its code, so `--ci` exits 1 (S5 append-only, INV-008; S6 invalid rows)."""

    def test_LEDGER_004_S5_INV_008_the_doctor_reports_an_edited_row(self):
        self.corrections(correction_row(self.login))
        self.assertNotIn("CORRECTION_", self.doctor_ci().stdout, "a valid row is no difference")
        self.corrections(correction_row(self.login, evidence="something else"))
        r = self.doctor_ci()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^\s*ERROR\b.*CORRECTION_EDITED")

    def test_LEDGER_004_S5_INV_008_the_doctor_reports_a_removed_row(self):
        self.corrections(correction_row(self.login))
        self.corrections()
        r = self.doctor_ci()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^\s*ERROR\b.*CORRECTION_EDITED")

    def test_LEDGER_004_S6_the_doctor_reports_an_invalid_row(self):
        for why, row in {"unknown story": correction_row(self.login, story="NOPE-9"),
                         "unreachable commit": correction_row("b" * 40),
                         "no approver": correction_row(self.login).replace('approver = "Leo"\n', "")}.items():
            with self.subTest(why):
                self.git("reset", "-q", "--hard", self.login)
                self.corrections(row)
                r = self.doctor_ci()
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertRegex(r.stdout, r"(?m)^\s*ERROR\b.*CORRECTION_INVALID")

    def test_LEDGER_004_dx_without_ledger_py_the_doctor_checks_no_corrections(self):
        (self.root / ".keelokit/bin/ledger.py").unlink()
        self.commit("chore: no ledger\n\nNo-story: docs")
        self.corrections(correction_row(self.login, story="NOPE-9"))
        self.assertNotIn("CORRECTION_", self.doctor_ci().stdout)



# ── LEDGER-012: rule LEDGER-1, and the doctor checks that its enforcers are alive (S1-S5) ──
REPO = DOCTOR.parents[3]
LEDGER_1 = {  # the rule as the story states it (backlog/stories/LEDGER-012-rule-ledger-1.md)
    "id": "LEDGER-1",
    "level": "MUST",
    "rule": "Attribute every commit that reaches the trunk to a story (Story:, Part-of:) or a category "
            "(No-story:), and read the project's state only from ledger.py.",
    "why": "On 2026-11-22 a coordinator reported six trains as never shipped that had been on main for weeks: "
           "the state was read from a shallow clone and from hand-kept rows.",
    "enforced_by": ["git-hook:commit-msg", "git-hook:pre-push", "ci:checks", "script:.keelokit/bin/ledger.py"],
}
LEDGER_HOOKS = {"commit-msg": "hook msg", "prepare-commit-msg": "hook prepare", "pre-push": "prepush"}
LEDGER_ON = "on:\n  push:\n    branches: [main]\n  pull_request:\n    branches: [main]\n"
LEDGER_CI = """\
name: CI
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
jobs:
  checks:
    name: Checks
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - name: Harness doctor
        run: python3 .keelokit/bin/doctor.py --ci
      - name: Ledger attribution
        run: python3 .keelokit/bin/ledger.py check --ci{step_extra}
      - name: Dependency audit
        run: python3 .keelokit/bin/audit.py
{config_job}{snapshot_job}"""
LEDGER_CONFIG_JOB = """\
  ledger-config:
    name: Ledger snapshot switch
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    timeout-minutes: 5
    outputs:
      branch: ${{ steps.read.outputs.branch }}
    steps:
      - uses: actions/checkout@v4
      - id: read
        run: |
          branch=$(python3 .keelokit/bin/ledger.py snapshot --branch)
          echo "branch=$branch" >> "$GITHUB_OUTPUT"
"""
LEDGER_STEP = "      - name: Ledger attribution\n        run: python3 .keelokit/bin/ledger.py check --ci\n"
SNAPSHOT_JOB = """\
  ledger-snapshot:
    name: Ledger snapshot (when this push reached main)
    needs: ledger-config
    if: needs.ledger-config.outputs.branch != ''
    runs-on: ubuntu-latest
    timeout-minutes: 10
    concurrency:
      group: ledger-snapshot
      cancel-in-progress: false
    permissions:
      contents: write
    env:
      BEFORE: ${{ github.event.before }}
      AFTER: ${{ github.sha }}
      RUN: ${{ github.run_id }}.${{ github.run_attempt }}
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - run: python3 .keelokit/bin/ledger.py snapshot --run "$RUN" --push "$BEFORE..$AFTER"
"""


def ledger_ci(step_extra: str = "", snapshot_job: str = SNAPSHOT_JOB) -> str:
    """The healthy CI workflow (on push and pull_request: ESC-218), its ledger step and snapshot jobs as the template has them."""
    return LEDGER_CI.format(step_extra=step_extra, config_job=LEDGER_CONFIG_JOB, snapshot_job=snapshot_job)


DAY = 86400
EPOCH_2020 = 1577836800  # 2020-01-01T00:00:00Z: years in the past, so nothing here can lean on the wall clock


def toml_value(value) -> str:
    return json.dumps(value) if isinstance(value, str) else "[" + ", ".join(json.dumps(v) for v in value) + "]"


def toml_rule(rule: dict) -> str:
    return "\n[[rule]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in rule.items())


def template_ledger_1() -> dict:
    """The template's LEDGER-1 block (the story's text until the builder adds it, so fixtures fail on the doctor)."""
    rules = tomllib.loads((REPO / "template/.keelokit/harness/rules.toml").read_text())["rule"]
    found = next((r for r in rules if r.get("id") == "LEDGER-1"), LEDGER_1)
    return {k: found[k] for k in ("id", "level", "rule", "why", "enforced_by") if k in found}


def iso_utc(epoch: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


class DoctorLedgerRuleTest(LedgerRepo, unittest.TestCase):
    """LEDGER-012: LEDGER-1's enforcers are alive (the three .githooks hooks, called through core.hooksPath; the CI's
    ledger step; the snapshot job unless `snapshot = ""`), the share of unattributed commits since `since`, and the
    recommendation to switch to `enforce = "block"`, which the doctor never makes itself."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "GITHUB_")) and k not in ("CI",)}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        self.at(EPOCH_2020)
        files = {".keelokit/bin/doctor.py": DOCTOR.read_text(), ".keelokit/bin/ledger.py": LEDGER.read_text(),
                 ".keelokit/harness/rules.toml": toml_rule(template_ledger_1()),
                 ".github/workflows/ci.yml": ledger_ci(step_extra="", snapshot_job=SNAPSHOT_JOB),
                 "docs/context/gaps.md": "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n",
                 "backlog/stories/UXC-113-a.md": STORY.format(id="UXC-113", wave=1, touches='"apps/api/a/"')}
        files |= {f"docs/context/{f}.md": f"# {f}\n" for f in ("product", "domain", "constraints", "environments")}
        for rel, text in files.items():
            self.write(rel, text)
        (self.root / ".githooks").mkdir()
        for hook in LEDGER_HOOKS:
            shutil.copy(REPO / "template/.githooks" / hook, self.root / ".githooks" / hook)
            (self.root / ".githooks" / hook).chmod(0o755)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.git("config", "commit.gpgsign", "false")
        self.plan = self.commit("docs: plan\n\nNo-story: docs")
        self.git("config", "core.hooksPath", ".githooks")

    # ── fixture helpers ──
    def at(self, epoch: int) -> None:
        stamp = f"@{epoch} +0000"
        self.env.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)

    def git(self, *args: str, data: str | None = None) -> str:
        r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.root, env=self.env,
                           capture_output=True, text=True, input=data)
        self.assertEqual(r.returncode, 0, f"fixture: git {' '.join(args)}\n{r.stderr}")
        return r.stdout

    def doctor(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        r = subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=self.root, env=env or self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        return r

    def rule_lines(self, out: str, level: str = "ERROR") -> list[str]:
        prefix = "  ERROR rule LEDGER-1: " if level == "ERROR" else "  warn  rule LEDGER-1: "
        return [line for line in out.splitlines() if line.startswith(prefix)]

    def assert_alive(self) -> None:
        out = self.doctor().stdout
        self.assertNotRegex(out, r"rule LEDGER-1\b", f"the healthy fixture reports LEDGER-1:\n{out}")

    def assert_reported(self, out: str, *needles: str) -> None:
        lines = self.rule_lines(out)
        self.assertTrue(any(all(n in line for n in needles) for line in lines),
                        f"no `  ERROR rule LEDGER-1:` line naming {needles}:\n{out}")

    def hook(self, name: str, text: str | None = None, mode: int = 0o755, where: str = ".githooks") -> None:
        path = self.root / where / name
        if text is None:
            path.unlink()
            return
        self.write(f"{where}/{name}", text)
        path.chmod(mode)

    def state(self, **ledger) -> bytes:
        body = "[ledger]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in ledger.items())
        self.write(".keelokit/state.toml", body)
        return body.encode()

    def history(self, window: int, since_age: float, enforce: str = "warn", loose: int = 0,
                start: int = EPOCH_2020 + 40 * DAY) -> tuple[str, int, int]:
        """`since` (the adoption commit) `since_age` days before the newest commit, then `window` attributed commits
        (and `loose` unattributed ones) an hour apart ending at that newest commit, all dated in 2020 (committer
        dates are the arrivals: linear history, no snapshot). Returns (since, commits after since, newest time)."""
        newest = start + int(since_age * DAY)
        self.at(start)
        since = self.commit("docs: adoption\n\nNo-story: docs")
        self.state(since=since, enforce=enforce)
        self.at(start + 60)
        self.commit("chore: ledger config\n\nNo-story: harness")
        messages = [f"docs: note {i}\n\nNo-story: docs" if i % 2 else f"feat: part {i}\n\nPart-of: UXC-113"
                    for i in range(window)] + [f"feat: loose {i}" for i in range(loose)]
        times = [newest - 3600 * (len(messages) - 1 - i) for i in range(len(messages))]
        self.fast_import(messages, times)
        return since, 1 + len(messages), newest

    def fast_import(self, messages: list[str], times: list[int]) -> None:
        """Empty commits on main (one git call), each with its own author and committer time."""
        tip = self.git("rev-parse", "HEAD").strip()
        stream = []
        for i, (msg, t) in enumerate(zip(messages, times)):
            raw = msg.encode()
            stream.append(f"commit refs/heads/main\nauthor T <t@example.com> {t} +0000\n"
                          f"committer T <t@example.com> {t} +0000\ndata {len(raw)}\n{msg}\n"
                          + (f"from {tip}\n" if i == 0 else "") + "\n")
        self.git("fast-import", "--quiet", data="".join(stream))

    def snapshot(self, seen: dict[str, int]) -> None:
        """refs/remotes/origin/keelokit/ledger: an orphan commit whose moves.toml says when each commit arrived."""
        rows = "".join(f'\n[[move]]\nsha = "{sha}"\nseen = "{iso_utc(t)}"\nrun = "1.1"\nexact = true\n'
                       for sha, t in seen.items())
        blob = self.git("hash-object", "-w", "--stdin", data="# moves\n" + rows).strip()
        tree = self.git("mktree", data=f"100644 blob {blob}\tmoves.toml\n").strip()
        commit = self.git("commit-tree", tree, "-m", "ledger snapshot").strip()
        self.git("update-ref", "refs/remotes/origin/keelokit/ledger", commit)

    def ledger_line(self, out: str) -> str:
        lines = [line for line in out.splitlines() if line.startswith("  Ledger: ")]
        self.assertEqual(len(lines), 1, f"one `  Ledger: ` line expected:\n{out}")
        return lines[0]

    # ── S1: the hooks ──
    def test_LEDGER_012_S1_a_missing_githooks_hook_is_reported_by_name(self):
        self.assert_alive()
        for name in LEDGER_HOOKS:
            with self.subTest(name):
                saved = (self.root / ".githooks" / name).read_text()
                self.hook(name)
                r = self.doctor("--ci")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, f".githooks/{name}")
                self.hook(name, saved)

    def test_LEDGER_012_S1_a_hook_that_is_not_executable_or_skips_ledger_py_is_reported(self):
        for name, call in LEDGER_HOOKS.items():
            saved = (self.root / ".githooks" / name).read_text()
            self.assertIn(f"ledger.py {call}", saved, "the template's hook calls ledger.py")
            with self.subTest(name, broken="not executable"):
                self.hook(name, saved, mode=0o644)
                r = self.doctor("--ci")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, f".githooks/{name}")
            with self.subTest(name, broken="no ledger.py"):
                self.hook(name, "#!/usr/bin/env sh\necho checked\nexit 0\n")
                r = self.doctor("--ci")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, f".githooks/{name}")
            self.hook(name, saved)

    def test_LEDGER_012_S1_hooks_path_unset_reports_each_hook_not_installed(self):
        self.git("config", "--unset", "core.hooksPath")
        out = self.doctor("--ci").stdout
        for name in LEDGER_HOOKS:
            self.assertRegex(out, rf"(?m)^  ERROR rule (QA-1|SEC-1|LEDGER-1): git hook '{name}' is not installed.*$")
        self.assert_reported(out, "git hook 'prepare-commit-msg' is not installed")

    def test_LEDGER_012_S1_hooks_path_elsewhere_with_hooks_that_skip_ledger_py(self):
        for name in LEDGER_HOOKS:
            self.hook(name, "#!/usr/bin/env sh\nexit 0\n", where="other-hooks")
        self.git("config", "core.hooksPath", "other-hooks")
        r = self.doctor("--ci")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assert_reported(r.stdout, "core.hooksPath", "commit-msg")

    def test_LEDGER_012_S1_the_same_errors_in_ci(self):
        self.hook("prepare-commit-msg")
        local = self.doctor("--ci")
        ci = self.doctor("--ci", env={**self.env, "CI": "true", "GITHUB_ACTIONS": "true"})
        self.assert_reported(local.stdout, ".githooks/prepare-commit-msg")
        errors = lambda out: [line for line in out.splitlines() if line.startswith("  ERROR ")]
        self.assertEqual(errors(ci.stdout), errors(local.stdout))
        self.assertEqual(ci.returncode, local.returncode)

    def test_LEDGER_012_S1_a_hook_two_rules_need_is_reported_once(self):
        self.write(".keelokit/harness/rules.toml",
                   toml_rule({"id": "QA-1", "level": "MUST", "rule": "Pass the gates before pushing.",
                              "why": "The local gate is free.", "enforced_by": ["git-hook:pre-push"]})
                   + toml_rule(template_ledger_1()))
        self.git("config", "--unset", "core.hooksPath")
        out = self.doctor("--ci").stdout
        lines = [line for line in out.splitlines() if "git hook 'pre-push' is not installed" in line]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith("  ERROR rule QA-1:"), lines[0])
        self.assertIn("LEDGER-1", lines[0])

    # ── S2: the CI ──
    def test_LEDGER_012_S2_a_workflow_without_a_live_ledger_step_is_reported(self):
        self.assert_alive()
        no_step = ledger_ci(step_extra="", snapshot_job=SNAPSHOT_JOB).replace(
            "      - name: Ledger attribution\n        run: python3 .keelokit/bin/ledger.py check --ci\n", "")
        cases = {"no step": no_step,
                 "if: false": ledger_ci(step_extra="\n        if: false", snapshot_job=SNAPSHOT_JOB)}
        for why, text in cases.items():
            with self.subTest(why):
                self.write(".github/workflows/ci.yml", text)
                r = self.doctor("--ci")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, "ledger.py check --ci")

    def test_LEDGER_012_S2_the_snapshot_job_is_required_unless_turned_off(self):
        self.write(".github/workflows/ci.yml", ledger_ci(step_extra="", snapshot_job=""))
        r = self.doctor("--ci")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assert_reported(r.stdout, "ledger-snapshot")
        self.state(snapshot="")
        out = self.doctor("--ci").stdout
        self.assertFalse([line for line in self.rule_lines(out) if "ledger-snapshot" in line], out)

    # ── S3: the share and the recommendation ──
    def test_LEDGER_012_S3_the_share_since_since_and_the_recommendation(self):
        since, total, _ = self.history(window=20, since_age=9)
        before = (self.root / ".keelokit/state.toml").read_bytes()
        line = self.ledger_line(self.doctor().stdout)
        self.assertRegex(line, rf"^  Ledger: 0 of {total} commits unattributed since {since[:7]}\w* \(0\.0%\)")
        self.assertIn('enforce = "warn"', line)
        self.assertIn('recommend enforce = "block"', line)
        self.doctor("--ci")
        self.assertEqual((self.root / ".keelokit/state.toml").read_bytes(), before, "the doctor never changes it")

    def test_LEDGER_012_S3_no_since_claims_no_percentage(self):
        self.state(enforce="warn")
        line = self.ledger_line(self.doctor().stdout)
        self.assertNotIn("%", line)
        self.assertNotIn("recommend", line)

    def test_LEDGER_012_S3_nineteen_commits_in_the_window_are_not_enough(self):
        self.history(window=19, since_age=9)
        before = (self.root / ".keelokit/state.toml").read_bytes()
        line = self.ledger_line(self.doctor().stdout)
        self.assertRegex(line, r"^  Ledger: 0 of \d+ commits unattributed")
        self.assertNotIn("recommend", line)
        self.assertEqual((self.root / ".keelokit/state.toml").read_bytes(), before)

    def test_LEDGER_012_S3_an_unattributed_commit_in_the_window_blocks_it(self):
        since, total, _ = self.history(window=20, since_age=9, loose=1)
        line = self.ledger_line(self.doctor().stdout)
        self.assertRegex(line, rf"^  Ledger: 1 of {total} commits unattributed since {since[:7]}\w* \(\d+\.\d%\)")
        self.assertNotIn("recommend", line)

    def test_LEDGER_012_S3_less_than_three_days_since_since_is_not_enough(self):
        self.history(window=20, since_age=2)
        line = self.ledger_line(self.doctor().stdout)
        self.assertRegex(line, r"^  Ledger: 0 of \d+ commits unattributed")
        self.assertNotIn("recommend", line)

    def test_LEDGER_012_S3_under_block_nothing_to_recommend(self):
        self.history(window=20, since_age=9, enforce="block")
        before = (self.root / ".keelokit/state.toml").read_bytes()
        line = self.ledger_line(self.doctor().stdout)
        self.assertIn('enforce = "block"', line)
        self.assertNotIn("recommend", line)
        self.assertEqual((self.root / ".keelokit/state.toml").read_bytes(), before)

    def test_LEDGER_012_S3_arrivals_come_from_moves_toml_over_committer_dates(self):
        start = EPOCH_2020 + 60 * DAY
        self.at(start)
        since = self.commit("docs: adoption\n\nNo-story: docs")
        self.state(since=since, enforce="warn")
        self.at(start + 60)
        config = self.commit("chore: ledger config\n\nNo-story: harness")
        messages = [f"docs: note {i}\n\nNo-story: docs" for i in range(20)]
        self.fast_import(messages, [start + 120 + 60 * i for i in range(20)])  # all within the hour
        before = (self.root / ".keelokit/state.toml").read_bytes()
        line = self.ledger_line(self.doctor().stdout)
        self.assertNotIn("recommend", line, "by committer dates the history is under 3 days")
        later = self.git("rev-list", "--reverse", f"{config}..main").split()
        self.assertEqual(len(later), 20)
        newest = start + 3 * DAY + 19 * 3600
        self.snapshot({since: start, config: start + 60,
                       **{sha: newest - 3600 * (19 - i) for i, sha in enumerate(later)}})
        line = self.ledger_line(self.doctor().stdout)
        self.assertIn('recommend enforce = "block"', line, "moves.toml spreads the arrivals over more than 3 days")
        self.assertEqual((self.root / ".keelokit/state.toml").read_bytes(), before)

    # ── S4: a dated exception ──
    def break_enforcers(self) -> None:
        self.hook("prepare-commit-msg")
        self.write(".github/workflows/ci.yml", ledger_ci(step_extra="", snapshot_job=SNAPSHOT_JOB).replace(
            "      - name: Ledger attribution\n        run: python3 .keelokit/bin/ledger.py check --ci\n", ""))

    def exception(self, expires: str) -> None:
        self.write(".keelokit/exceptions.toml", f'[[exception]]\nrule = "LEDGER-1"\nreason = "adopting the ledger"\n'
                                                f'approver = "Leo"\nexpires = "{expires}"\n')

    def test_LEDGER_012_S4_an_active_exception_turns_the_errors_into_warnings(self):
        self.assert_alive()
        self.break_enforcers()
        self.exception("2999-12-31")
        r = self.doctor("--ci")
        self.assertFalse([line for line in r.stdout.splitlines()
                          if line.startswith("  ERROR") and "LEDGER-1" in line], r.stdout)
        self.assertRegex(r.stdout, r"(?m)^  warn  exception for LEDGER-1 until 2999-12-31")
        warned = self.rule_lines(r.stdout, "warn")
        self.assertTrue(any(".githooks/prepare-commit-msg" in w and w.endswith("(excepted)") for w in warned), r.stdout)
        self.assertTrue(any("ledger.py check --ci" in w and w.endswith("(excepted)") for w in warned), r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_LEDGER_012_S4_an_expired_exception_brings_the_errors_back(self):
        self.break_enforcers()
        self.exception("2000-01-01")
        r = self.doctor("--ci")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^  ERROR exception for LEDGER-1: expired on 2000-01-01")
        self.assert_reported(r.stdout, ".githooks/prepare-commit-msg")
        self.assert_reported(r.stdout, "ledger.py check --ci")

    # ── round 1: the breaker's and the reviewer's findings (docs/escapes.md ESC-218..ESC-225) ──
    def ci_without_step(self, snapshot_job: str = SNAPSHOT_JOB) -> str:
        return ledger_ci(snapshot_job=snapshot_job).replace(LEDGER_STEP, "")

    def test_LEDGER_012_S2_ESC_218_the_snapshot_jobs_belong_to_the_ci_workflow(self):
        """ESC-218: the CI workflow is the file whose `on:` has push or pull_request and that holds the live ledger
        step; the snapshot jobs count only there, and another file's job of the same name never stands in for it."""
        self.write(".github/workflows/ci.yml", ledger_ci(snapshot_job=""))
        self.write(".github/workflows/release.yml", "name: Release\non:\n  push:\n    tags: ['v*']\njobs:\n"
                   + LEDGER_CONFIG_JOB + SNAPSHOT_JOB)
        r = self.doctor("--ci")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assert_reported(r.stdout, "ledger-snapshot")

    def test_LEDGER_012_S2_ESC_218_another_workflows_job_of_the_same_name_is_no_false_error(self):
        """ESC-218: a manual workflow's own `checks` job (make lint), sorted before or after ci.yml, is not the CI's."""
        for name in ("aa.yml", "zz.yml"):
            with self.subTest(name):
                self.write(f".github/workflows/{name}", "name: Lint\non: workflow_dispatch\njobs:\n  checks:\n"
                           "    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n"
                           "      - uses: actions/checkout@v4\n      - run: make lint\n")
                out = self.doctor("--ci").stdout
                self.assertEqual(self.rule_lines(out), [], out)
                (self.root / f".github/workflows/{name}").unlink()

    def test_LEDGER_012_S2_ESC_219_a_ledger_step_that_cannot_fail_or_never_runs_is_none(self):
        """ESC-219: only a step that runs the command, can fail, and runs on push or pull_request counts."""
        step = "python3 .keelokit/bin/ledger.py check --ci"
        live = "name: Ledger\non:\n  push:\n  pull_request:\njobs:\n"
        job = ("  attribution:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n{extra}    steps:\n"
               "      - uses: actions/checkout@v4\n{steps}")
        cases = {
            "|| true": (f"      - name: Ledger attribution\n        run: {step} || true\n", None),
            "exit 0 first": (f"      - name: Ledger attribution\n        run: |\n          exit 0\n          {step}\n", None),
            "only in name:": (f"      - name: {step}\n        run: echo skipped\n", None),
            "flow style, if: false": (f"      - {{if: false, run: {step}}}\n", None),
            "needs a job that never runs": (None, live + "  gate:\n    if: false\n    runs-on: ubuntu-latest\n"
                                            "    timeout-minutes: 5\n    steps:\n      - run: make gate\n"
                                            + job.format(extra="    needs: gate\n", steps=f"      - run: {step}\n")),
            "on: workflow_dispatch only": (None, "name: Ledger\non: workflow_dispatch\njobs:\n"
                                           + job.format(extra="", steps=f"      - run: {step}\n")),
            "no on:": (None, "name: Ledger\njobs:\n" + job.format(extra="", steps=f"      - run: {step}\n")),
        }
        for why, (in_checks, other) in cases.items():
            with self.subTest(why):
                ci = self.ci_without_step()
                if in_checks:
                    ci = ci.replace("      - name: Dependency audit\n", in_checks + "      - name: Dependency audit\n")
                self.write(".github/workflows/ci.yml", ci)
                if other:
                    self.write(".github/workflows/ledger.yml", other)
                r = self.doctor("--ci")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, "ledger.py check --ci")
                (self.root / ".github/workflows/ledger.yml").unlink(missing_ok=True)

    def test_LEDGER_012_S3_ESC_220_a_since_off_the_trunk_is_an_error_and_no_share(self):
        """ESC-220: `since` must be a trunk commit; one only on a side branch measures nothing."""
        self.at(EPOCH_2020 + DAY)
        self.git("checkout", "-q", "-b", "side")
        since = self.commit("docs: adoption on a side branch\n\nNo-story: docs")
        self.git("checkout", "-q", "main")
        self.state(since=since, enforce="warn")
        self.at(EPOCH_2020 + 2 * DAY)
        self.commit("chore: ledger config\n\nNo-story: harness")
        self.fast_import([f"docs: note {i}\n\nNo-story: docs" for i in range(20)],
                         [EPOCH_2020 + 9 * DAY + 3600 * i for i in range(20)])
        out = self.doctor().stdout
        self.assertTrue(any(re.search(r"\bsince\b.*\b(not on|off) the trunk\b", line) for line in self.rule_lines(out)),
                        f"no `  ERROR rule LEDGER-1:` line saying since is not on the trunk:\n{out}")
        line = self.ledger_line(out)
        self.assertNotIn("%", line)
        self.assertNotIn("recommend", line)

    def test_LEDGER_012_S3_ESC_221_since_counts_from_when_it_reached_the_trunk(self):
        """ESC-221: `since` committed 10 days before on a branch, merged (--no-ff) the day before the newest commit:
        it reached the trunk a day before, so the trunk has 1 day of history since it, not 10."""
        start = EPOCH_2020 + 40 * DAY
        self.at(start)
        self.git("checkout", "-q", "-b", "side")
        since = self.commit("docs: adoption\n\nNo-story: docs")
        self.git("checkout", "-q", "main")
        self.at(start + 9 * DAY)
        self.git("merge", "-q", "--no-ff", "side", "-m", "Merge side\n\nNo-story: docs")
        self.state(since=since, enforce="warn")
        self.at(start + 9 * DAY + 60)
        self.commit("chore: ledger config\n\nNo-story: harness")
        self.fast_import([f"docs: note {i}\n\nNo-story: docs" for i in range(20)],
                         [start + 10 * DAY - 3600 * (19 - i) for i in range(20)])
        line = self.ledger_line(self.doctor().stdout)
        self.assertRegex(line, rf"^  Ledger: 0 of \d+ commits unattributed since {since[:7]}")
        self.assertNotIn("recommend", line)

    def test_LEDGER_012_S3_ESC_222_a_moves_toml_that_is_not_utf8_is_no_traceback(self):
        """ESC-222: a snapshot whose moves.toml holds a byte that is not UTF-8 reads as no moves, never a crash."""
        _, total, newest = self.history(window=20, since_age=9)
        raw = self.root.parent / f"{self.root.name}-moves.toml"
        self.addCleanup(raw.unlink, missing_ok=True)
        head = self.git("rev-parse", "HEAD").strip()
        raw.write_bytes(b"# moves \xff\xfe\n\n[[move]]\nsha = \"" + head.encode() + b"\"\nseen = \""
                        + iso_utc(newest).encode() + b"\"\nrun = \"1.1\"\nexact = true\n")
        blob = self.git("hash-object", "-w", str(raw)).strip()
        tree = self.git("mktree", data=f"100644 blob {blob}\tmoves.toml\n").strip()
        self.git("update-ref", "refs/remotes/origin/keelokit/ledger",
                 self.git("commit-tree", tree, "-m", "ledger snapshot").strip())
        line = self.ledger_line(self.doctor().stdout)  # doctor() fails on a Traceback
        self.assertRegex(line, rf"^  Ledger: 0 of {total} commits unattributed")

    def test_LEDGER_012_S1_ESC_223_one_broken_githooks_hook_is_one_line(self):
        """ESC-223: a hook missing or not executable in .githooks (the hooks path) is one problem, so one line."""
        saved = {name: (self.root / ".githooks" / name).read_text() for name in LEDGER_HOOKS}
        for broken in ("missing", "not executable"):  # all three hooks at once: one doctor run per kind
            with self.subTest(broken=broken):
                for name in LEDGER_HOOKS:
                    self.hook(name, None if broken == "missing" else saved[name], mode=0o644)
                out = self.doctor("--ci").stdout
                for name in LEDGER_HOOKS:
                    self.hook(name, saved[name])
                for name in LEDGER_HOOKS:
                    lines = [line for line in out.splitlines() if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", line)]
                    self.assertEqual(len(lines), 1, f"{name}:\n{out}")
                    self.assertIn(f".githooks/{name}", lines[0])
        self.write(".keelokit/harness/rules.toml",
                   toml_rule({"id": "QA-1", "level": "MUST", "rule": "Pass the gates before pushing.",
                              "why": "The local gate is free.", "enforced_by": ["git-hook:pre-push"]})
                   + toml_rule(template_ledger_1()))
        self.hook("pre-push")
        out = self.doctor("--ci").stdout
        lines = [line for line in out.splitlines() if re.search(r"(?<![\w-])pre-push(?![\w-])", line)]
        self.assertEqual(len(lines), 1, out)
        self.assertTrue(lines[0].startswith("  ERROR rule QA-1:"), lines[0])
        self.assertIn("LEDGER-1", lines[0])

    def test_LEDGER_012_S1_ESC_224_a_hook_that_names_ledger_py_only_in_a_comment_does_not_call_it(self):
        """ESC-224: the template's hook with its call deleted still says `ledger.py …` in a comment: not a call."""
        saved = {name: (self.root / ".githooks" / name).read_text() for name in LEDGER_HOOKS}
        for name, call in LEDGER_HOOKS.items():  # all three at once: one doctor run
            gutted = "".join(line for line in saved[name].splitlines(keepends=True)
                             if line.lstrip().startswith("#") or not re.search(rf"ledger\.py {call}", line))
            self.assertIn(f"ledger.py {call}", gutted, "the comment still names the command")
            self.hook(name, gutted)
        r = self.doctor("--ci")
        for name in LEDGER_HOOKS:
            self.hook(name, saved[name])
        for name in LEDGER_HOOKS:
            with self.subTest(name, where=".githooks"):
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assert_reported(r.stdout, f".githooks/{name}")
        for name in LEDGER_HOOKS:
            self.hook(name, "#!/usr/bin/env sh\n# TODO call ledger.py later\nexit 0\n", where="other-hooks")
        self.git("config", "core.hooksPath", "other-hooks")
        r = self.doctor("--ci")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assert_reported(r.stdout, "core.hooksPath", "commit-msg")

    def test_LEDGER_012_S3_ESC_225_enforce_is_read_as_ledger_py_reads_it(self):
        """ESC-225: `enforce = " warn "` is warn (ledger.py strips it), anything not a string is block."""
        self.history(window=20, since_age=9, enforce=" warn ")
        line = self.ledger_line(self.doctor().stdout)
        self.assertIn('enforce = "warn"', line)
        self.assertIn('recommend enforce = "block"', line)
        for value in (True, 1):
            with self.subTest(enforce=value):
                text = (self.root / ".keelokit/state.toml").read_text()
                self.write(".keelokit/state.toml", re.sub(r"(?m)^enforce = .*$", f"enforce = {json.dumps(value)}", text))
                line = self.ledger_line(self.doctor().stdout)
                self.assertIn('enforce = "block"', line)
                self.assertNotIn("recommend", line)

    # ── round 2: the breaker's findings (docs/escapes.md ESC-226, ESC-227) ──
    def ci_out(self, ci: str, **files: str) -> str:
        """The doctor's output with this ci.yml and these other workflows (removed again afterwards)."""
        self.write(".github/workflows/ci.yml", ci)
        for name, text in files.items():
            self.write(f".github/workflows/{name}", text)
        try:
            return self.doctor("--ci").stdout
        finally:
            for name in files:
                (self.root / ".github/workflows" / name).unlink()

    def with_step(self, step: str) -> str:
        return ledger_ci().replace(LEDGER_STEP, f"      - name: Ledger attribution\n        run: {step}\n")

    def test_LEDGER_012_S2_ESC_226_a_live_ledger_step_in_other_shapes_is_alive(self):
        """ESC-226: GitHub's default shell is `bash -e`: a failing check stops the step before `&&`, `;` or a later
        line, `2>&1` is a redirection, and a guard that exits 1 first fails the job too. None of these is an error."""
        cmd = "python3 .keelokit/bin/ledger.py check --ci"
        cases = {"&& echo ok": self.with_step(f"{cmd} && echo ok"),
                 "2>&1": self.with_step(f"{cmd} 2>&1"),
                 "; echo done": self.with_step(f"{cmd}; echo done"),
                 "a guard that exits 1 first": self.with_step(
                     f"|\n          if [ ! -f .keelokit/bin/ledger.py ]; then\n            exit 1\n          fi\n          {cmd}")}
        for why, ci in cases.items():
            with self.subTest(why):
                out = self.ci_out(ci)
                self.assertNotRegex(out, r"rule LEDGER-1\b", out)

    def test_LEDGER_012_S2_ESC_226_a_pull_request_workflow_with_the_step_and_a_called_workflow(self):
        """ESC-226: another workflow that also runs the check (on: pull_request, sorted first) does not take the
        snapshot jobs away from ci.yml; and a reusable workflow (on: workflow_call) that ci.yml calls on push and
        pull_request holds a live step."""
        job = ("  attribution:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    steps:\n"
               "      - uses: actions/checkout@v4\n        with:\n          fetch-depth: 0\n"
               "      - run: python3 .keelokit/bin/ledger.py check --ci\n")
        with self.subTest("aa-pr.yml"):
            out = self.ci_out(ledger_ci(), **{"aa-pr.yml": "name: PR ledger\non: pull_request\njobs:\n" + job})
            self.assertNotRegex(out, r"rule LEDGER-1\b", out)
        with self.subTest("workflow_call"):
            ci = ledger_ci().replace(LEDGER_STEP, "").replace(LEDGER_ON, "on: [push, pull_request]\n").replace(
                "  ledger-config:\n", "  ledger:\n    uses: ./.github/workflows/ledger.yml\n  ledger-config:\n", 1)
            out = self.ci_out(ci, **{"ledger.yml": "name: Ledger\non:\n  workflow_call:\njobs:\n" + job})
            self.assertNotRegex(out, r"rule LEDGER-1\b", out)

    def test_LEDGER_012_S1_ESC_226_a_hook_that_calls_ledger_py_another_way_is_alive(self):
        """ESC-226: a call guarded by `$#` (the `#` of a shell variable is no comment) and one through the repo's top
        level both run `ledger.py hook msg`."""
        saved = (self.root / ".githooks/commit-msg").read_text()
        exec_line = 'exec python3 -I .keelokit/bin/ledger.py hook msg "$@"'  # HARN-032: isolated
        self.assertIn(exec_line, saved)
        for why, line in {"$# guard": f"[ $# -ge 1 ] && {exec_line}",
                          "top level": 'exec python3 "$(git rev-parse --show-toplevel)/.keelokit/bin/ledger.py" hook msg "$@"'}.items():
            with self.subTest(why):
                self.hook("commit-msg", saved.replace(exec_line, line))
                out = self.doctor("--ci").stdout
                self.hook("commit-msg", saved)
                self.assertNotRegex(out, r"rule LEDGER-1\b", out)

    def test_LEDGER_012_S2_ESC_227_a_step_whose_failure_is_lost_is_not_alive(self):
        """ESC-227: under `bash -e` without pipefail a pipe's status is its last command's (`| tee`), and a folded
        `run: >-` joins its next line `|| true` onto the command."""
        cmd = "python3 .keelokit/bin/ledger.py check --ci"
        for why, ci in {"| tee": self.with_step(f"{cmd} | tee ledger.log"),
                        "folded || true": self.with_step(f">-\n          {cmd}\n          || true")}.items():
            with self.subTest(why):
                out = self.ci_out(ci)
                self.assert_reported(out, "ledger.py check --ci")

    def test_LEDGER_012_S2_ESC_227_a_workflow_that_never_runs_for_the_trunk_is_not_the_ci(self):
        """ESC-227: push only for tags, `push` only in a comment, or `push` only as a workflow_dispatch input: the
        workflow never runs for a commit or a pull request."""
        for why, on in {"tags only": "on:\n  push:\n    tags: ['v*']\n",
                        "push in a comment": "on:\n  workflow_dispatch:\n    # push: later, once it is fast\n",
                        "push as an input": "on:\n  workflow_dispatch:\n    inputs:\n      push:\n"
                                            "        description: Push the result\n        type: boolean\n"}.items():
            with self.subTest(why):
                out = self.ci_out(ledger_ci().replace(LEDGER_ON, on))
                self.assert_reported(out, "ledger.py check --ci")

    def test_LEDGER_012_S2_ESC_227_snapshot_jobs_in_a_pull_request_only_workflow_never_run(self):
        """ESC-227: the only CI workflow runs on pull_request alone: its snapshot jobs never see a push to the trunk,
        unless the snapshot is off."""
        ci = ledger_ci().replace(LEDGER_ON, "on: pull_request\n")
        self.assert_reported(self.ci_out(ci), "ledger-snapshot")
        self.state(snapshot="")
        out = self.ci_out(ci)
        self.assertEqual(self.rule_lines(out), [], out)


class LedgerRuleShipsTest(unittest.TestCase):
    """LEDGER-012.S5: the house rule ships in the template and in this repo's own harness, and the docs list it."""

    def test_LEDGER_012_S5_the_rule_ships_with_its_fields(self):
        for path in ("template/.keelokit/harness/rules.toml", ".keelokit/harness/rules.toml"):
            with self.subTest(path):
                rules = tomllib.loads((REPO / path).read_text())["rule"]
                found = [r for r in rules if r.get("id") == "LEDGER-1"]
                self.assertEqual(len(found), 1, f"{path}: one LEDGER-1 rule")
                self.assertEqual({k: found[0].get(k) for k in LEDGER_1}, LEDGER_1)

    def test_LEDGER_012_S5_process_rules_lists_it(self):
        text = (REPO / "docs/process-rules.md").read_text()
        self.assertRegex(text, r"(?m)^\|\s*\*\*LEDGER-1\*\*[^\n]*\|")



class DoctorReadsTheLedgerTest(LedgerRepo, unittest.TestCase):
    """LEDGER-006: the doctor takes story states from `ledger.py --json` (docs/ledger.md, "The principle":
    one reader). INV-005: a story is on the trunk iff a `Story:` commit reachable from the trunk, or an
    approved correction, names it and no revert of that commit is on the trunk."""

    def setUp(self):
        super().setUp()
        for sid, wave in (("AUTH-001", 1), ("AUTH-002", 1), ("AUTH-003", 2), ("AUTH-004", 2), ("AUTH-005", 3)):
            self.write(f"backlog/stories/{sid}-x.md", STORY.format(id=sid, wave=wave, touches=f'"apps/{sid.lower()}/"'))
        self.write("apps/api/a.test.ts", "".join(f"it('{s}.S1 ok', () => {{}})\nit('{s}.S10 ok', () => {{}})\n"
                                              for s in ("UXC-113", "AUTH-001", "AUTH-002", "AUTH-004")))
        self.commit("docs: plan AUTH\n\nNo-story: docs")

    def doctor(self, *args: str) -> subprocess.CompletedProcess:
        r = subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=self.root, env=self.env,
                           capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        return r

    def ledger(self, root: Path | None = None) -> dict:
        r = subprocess.run(["python3", ".keelokit/bin/ledger.py", "--json"], cwd=root or self.root, env=self.env,
                           capture_output=True, text=True, timeout=120)
        return json.loads(r.stdout)

    def on_trunk(self, facts: dict) -> set[str]:
        return {s["id"] for s in facts["stories"]
                if s["state"] in ("on-trunk", "in-version", "in-staging", "in-production")}

    def varied_history(self) -> None:
        """AUTH-001 by trailer, in v1.0.0; AUTH-002 by trailer then reverted; AUTH-003 by an accepted
        backfill row only, AUTH-005 too; AUTH-004 in progress on an origin branch."""
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        self.git("tag", "v1.0.0")
        self.write("apps/auth-002/x.ts", "export {}\n")
        two = self.commit("feat: auth two\n\nWhy.\n\nStory: AUTH-002")
        self.git("revert", "--no-edit", two)
        old = self.commit("feat: auth three, before trailers")
        self.corrections(correction_row(old, story="AUTH-003"), correction_row(old, story="AUTH-005"))
        self.git("checkout", "-q", "-b", "auth-004")
        self.commit("feat: auth four, half\n\nPart-of: AUTH-004")
        self.git("update-ref", "refs/remotes/origin/auth-004", "HEAD")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", "auth-004")
        self.git("update-ref", "refs/remotes/origin/main", "main")

    def backlog_count(self, out: str) -> tuple[int, int] | None:
        m = re.search(r"Backlog: (\d+)/(\d+) done", out)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def test_LEDGER_006_S1_INV_005_the_doctors_done_count_is_the_ledgers(self):
        self.varied_history()
        facts = self.ledger()
        self.assertEqual(facts["history"], "complete", "fixture")
        want = self.on_trunk(facts)
        self.assertEqual(want, {"AUTH-001", "AUTH-003", "AUTH-005"}, "fixture")
        brief = self.doctor("--brief").stdout
        self.assertEqual(self.backlog_count(brief), (len(want), len(facts["stories"])), brief)
        full = self.doctor().stdout
        self.assertEqual(self.backlog_count(full), (len(want), len(facts["stories"])), full)
        # The reverted story is not done, so it is not checked by TRACE-1 either way; the in-progress one
        # is neither done nor offered as ready (the ledger's `ready` excludes work under way elsewhere).
        ready = re.search(r"Next ready stories: (.*)", brief)
        self.assertIsNotNone(ready, brief)
        self.assertNotIn("AUTH-004", ready.group(1), brief)
        self.assertIn("AUTH-002", ready.group(1), "a reverted story is ready again: " + brief)

    def test_LEDGER_006_S1_on_this_repo_the_doctor_and_the_ledger_agree(self):
        """'Given any repo': Keelokit's own checkout, whatever its depth (a cut history: both say unknown)."""
        repo = Path(__file__).resolve().parents[1]
        facts = self.ledger(repo)
        r = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--brief"], cwd=repo, env=self.env,
                           capture_output=True, text=True, timeout=120)
        line = next((l for l in r.stdout.splitlines() if "Backlog:" in l), "")
        known = facts["history"] == "complete" or facts["history"].startswith("snapshot:")
        unknown = not known or any(s["state"] == "unknown" for s in facts["stories"])
        if unknown:
            self.assertRegex(line, r"Backlog: unknown", r.stdout)
        else:
            # ESC-135: only the done count; the total also counts story files of this checkout not yet on the
            # trunk (a plan branch), which the ledger does not list.
            self.assertEqual(self.backlog_count(line)[0], len(self.on_trunk(facts)), r.stdout)

    def test_LEDGER_006_S1_ESC_138_a_trunk_other_than_main_is_the_ledgers_trunk(self):
        self.write(".keelokit/state.toml", '[ledger]\ntrunk = "develop"\n')
        self.commit("chore: the trunk is develop\n\nNo-story: docs")
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        self.git("branch", "-m", "main", "develop")
        want = self.on_trunk(self.ledger())
        self.assertEqual(want, {"AUTH-001"}, "fixture")
        r = self.doctor("--brief")
        self.assertEqual(self.backlog_count(r.stdout)[0], 1, r.stdout)
        self.assertNotIn("no main or origin/main", self.doctor().stdout)

    def test_LEDGER_006_S1_ESC_139_the_done_count_is_the_ledgers_whatever_its_stories_config(self):
        """`[ledger] id_from = "filename"` and `stories` elsewhere: the ledger's ids and files, not the doctor's."""
        text = STORY.format(id="AUTH-0001", wave=1, touches='"apps/auth-001/"')
        (self.root / "backlog/stories/AUTH-001-x.md").write_text(text)
        self.write(".keelokit/state.toml", '[ledger]\nid_from = "filename"\n')
        self.commit("chore: ids from file names\n\nNo-story: docs")
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        self.assertIn("AUTH-001", self.on_trunk(self.ledger()), "fixture")
        out = self.doctor("--brief").stdout
        self.assertEqual(self.backlog_count(out)[0], len(self.on_trunk(self.ledger())), out)
        # Stories in another folder: the doctor's backlog checks don't read them, its count still is the ledger's.
        self.write(".keelokit/state.toml", '[ledger]\nstories = "roadmap/*.md"\n')
        self.write("roadmap/AUTH-009-x.md", STORY.format(id="AUTH-009", wave=1, touches='"apps/auth-009/"'))
        self.commit("chore: roadmap\n\nNo-story: docs")
        self.commit("feat: auth nine\n\nWhy.\n\nStory: AUTH-009")
        self.assertEqual(self.on_trunk(self.ledger()), {"AUTH-009"}, "fixture")
        out = self.doctor("--brief").stdout
        self.assertEqual(self.backlog_count(out)[0], 1, out)

    def test_LEDGER_006_S1_ESC_139_a_branch_behind_the_trunk_counts_what_the_ledger_counts(self):
        """A plan branch cut before AUTH-007 landed: AUTH-007's file is not checked out, yet it is done, and a
        new story that depends on it is ready (never a lower state than the ledger's)."""
        base = self.git("rev-parse", "HEAD").strip()
        self.write("backlog/stories/AUTH-007-x.md", STORY.format(id="AUTH-007", wave=1, touches='"apps/auth-007/"'))
        self.commit("feat: auth seven\n\nWhy.\n\nStory: AUTH-007")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("checkout", "-q", "-b", "plan", base)
        self.write("backlog/stories/AUTH-008-x.md",
                   STORY.format(id="AUTH-008", wave=0, touches='"apps/auth-008/"').replace("depends_on = []", 'depends_on = ["AUTH-007"]'))
        self.commit("docs: plan AUTH-008\n\nNo-story: docs")
        out = self.doctor("--brief").stdout
        self.assertEqual(self.backlog_count(out)[0], len(self.on_trunk(self.ledger())), out)
        self.assertIn("AUTH-008", out.split("Next ready stories:")[1], out)

    def fake_ledger(self, facts: object) -> None:
        self.write(".keelokit/bin/ledger.py", f"import sys\nsys.stdout.write({json.dumps(json.dumps(facts))})\n")

    def test_LEDGER_006_S6_ESC_140_odd_ledger_json_is_unknown_never_a_crash(self):
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        story = {"id": "AUTH-001", "state": "on-trunk", "branches": [], "version": None, "reconstructed": False}
        cases = {
            "diffs null": {"schema": 1, "history": "incomplete", "stories": [], "diffs": None},
            "stories an object": {"schema": 1, "history": "complete", "stories": {}, "diffs": []},
            "another schema": {"schema": 5, "history": "complete", "stories": [story], "diffs": []},
            "a state it doesn't know": {"schema": 1, "history": "complete", "diffs": [],
                                        "stories": [{**story, "state": "frobbed"}]},
            "no history": {"schema": 1, "stories": [story], "diffs": []},
            "a list": [],
        }
        for why, facts in cases.items():
            with self.subTest(why):
                self.fake_ledger(facts)
                for args in (["--brief"], []):
                    r = self.doctor(*args)
                    self.assertRegex(r.stdout, r"Backlog: unknown, ", r.stdout)
        # Odd values in fields the doctor doesn't need don't make it unknown, nor crash it.
        self.fake_ledger({"schema": 1, "history": "complete", "diffs": None,
                          "stories": [{**story, "branches": 5, "version": 5, "reason": 7}]})
        self.assertIn("Backlog: 1/6 done", self.doctor("--brief").stdout)

    def test_LEDGER_006_S6_ESC_141_a_state_that_is_not_text_is_unknown_never_a_crash(self):
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        for state in ({}, [], 1, None):
            with self.subTest(state=state):
                self.fake_ledger({"schema": 1, "history": "complete", "diffs": [],
                                  "stories": [{"id": "AUTH-001", "state": state}]})
                self.assertRegex(self.doctor("--brief").stdout, r"Backlog: unknown, ")
        self.fake_ledger({"schema": True, "history": "complete", "diffs": [], "stories": []})
        self.assertRegex(self.doctor("--brief").stdout, r"Backlog: unknown, ", "schema true is not schema 1")

    def test_LEDGER_006_S2_a_reconstructed_story_skips_TRACE_1_and_INV_1_and_is_listed_apart(self):
        self.write("docs/context/domain.md", "# domain\n\n- [INV-001] [MUST] Sessions expire — class: consistency (S1)\n")
        text = STORY.format(id="AUTH-005", wave=3, touches='"apps/auth-005/"')
        text = text.replace('dimensions = ["api"]', 'dimensions = ["api", "integrity"]\ninvariants = ["INV-001"]')
        self.write("backlog/stories/AUTH-005-x.md", text)
        self.commit("docs: AUTH-005 keeps INV-001\n\nNo-story: docs")
        old = self.commit("feat: auth three and five, before trailers")
        self.corrections(correction_row(old, story="AUTH-003"), correction_row(old, story="AUTH-005"))
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        facts = {s["id"]: s for s in self.ledger()["stories"]}
        self.assertTrue(facts["AUTH-003"]["reconstructed"] and facts["AUTH-005"]["reconstructed"], "fixture")
        r = self.doctor()
        for sid in ("AUTH-003", "AUTH-005"):
            self.assertNotRegex(r.stdout, rf"story {sid} is done but no active test title", r.stdout)
        self.assertRegex(r.stdout, r"(?m)^  Reconstructed \(.*\): AUTH-003, AUTH-005$", r.stdout)
        self.assertEqual(self.backlog_count(r.stdout)[0], 3, r.stdout)
        # A story done by its own trailer is still held to TRACE-1.
        self.write("apps/api/a.test.ts", "it('UXC-113.S1 ok', () => {})\nit('UXC-113.S10 ok', () => {})\n")
        self.commit("test: drop AUTH-001's titles\n\nNo-story: docs")
        self.assertIn("story AUTH-001 is done but no active test title cites AUTH-001.S1, AUTH-001.S10 (TRACE-1)",
                      self.doctor().stdout)

    def test_LEDGER_006_S6_a_cut_history_is_unknown_never_a_lower_count(self):
        self.varied_history()
        self.commit("chore: a\n\nNo-story: docs")
        self.commit("chore: b\n\nNo-story: docs")
        where = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, where, True)
        subprocess.run(["git", "clone", "-q", "--depth=2", f"file://{self.root}", str(where / "c")],
                       check=True, capture_output=True, env=self.env)
        clone = where / "c"
        self.assertEqual(self.ledger(clone)["history"], "incomplete", "fixture")
        for args in (["--brief"], []):
            r = subprocess.run(["python3", ".keelokit/bin/doctor.py", *args], cwd=clone, env=self.env,
                               capture_output=True, text=True, timeout=120)
            self.assertRegex(r.stdout, r"Backlog: unknown, ", r.stdout)
            self.assertNotRegex(r.stdout, r"\b\d+/\d+ done", r.stdout)
            self.assertNotIn("Next ready stories", r.stdout)
            self.assertNotIn("is done but", r.stdout, "no story counts as done from a cut history")

    def test_LEDGER_006_S6_without_an_answer_from_the_ledger_the_backlog_is_unknown(self):
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        (self.root / ".keelokit/bin/ledger.py").unlink()
        r = self.doctor("--brief")
        self.assertRegex(r.stdout, r"Backlog: unknown, .*ledger\.py", r.stdout)
        self.assertNotRegex(r.stdout, r"\b\d+/\d+ done", r.stdout)
        self.write(".keelokit/bin/ledger.py", "import sys\nprint('not json')\n")
        r = self.doctor("--brief")
        self.assertRegex(r.stdout, r"Backlog: unknown, .*ledger\.py", r.stdout)

    def test_LEDGER_006_a_story_not_on_the_trunk_yet_is_neither_done_nor_counted_by_the_ledger(self):
        """A plan on a branch (stories not yet on the trunk): the ledger does not know them, so they are not
        done; they are ready when every dependency is on the trunk by the ledger."""
        self.commit("feat: auth one\n\nWhy.\n\nStory: AUTH-001")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("checkout", "-q", "-b", "plan")
        self.write("backlog/stories/AUTH-006-x.md",
                   STORY.format(id="AUTH-006", wave=1, touches='"apps/auth-006/"').replace("depends_on = []", 'depends_on = ["AUTH-001"]'))
        self.commit("docs: plan AUTH-006\n\nStory: AUTH-006")
        r = self.doctor("--brief")
        self.assertIn("Backlog: 1/7 done", r.stdout)
        self.assertIn("AUTH-006", r.stdout.split("Next ready stories:")[1])


class DoctorDelegatedCorrectionsTest(unittest.TestCase):
    """LEDGER-015 (D11): the doctor's code is unchanged; its CORRECTION_* reporting covers delegated rows: a row with
    approver delegated:<run> and no committed review file approving it is a doctor ERROR, a backed one is clean."""

    setUp = DoctorCorrectionsTest.setUp
    write = DoctorCorrectionsTest.write
    git = DoctorCorrectionsTest.git
    commit = DoctorCorrectionsTest.commit
    doctor_ci = DoctorCorrectionsTest.doctor_ci

    def delegated(self, review: dict | None) -> None:
        self.write(".keelokit/state.toml", '[ledger.approval]\nmode = "delegated"\n')
        if review is not None:
            self.write(".keelokit/ledger-reviews/r1.json", json.dumps(review))
        row = correction_row(self.login).replace('approver = "Leo"', 'approver = "delegated:r1"')
        self.write(CORRECTIONS, "# Ledger corrections (append-only).\n" + row)
        self.commit("chore: delegated review r1\n\nNo-story: ledger")

    def test_LEDGER_015_D11_INV_005_an_unbacked_delegated_row_is_a_doctor_error(self):
        self.delegated(None)
        r = self.doctor_ci()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^\s*ERROR\b.*CORRECTION_INVALID.*r1")

    def test_LEDGER_015_D11_a_delegated_row_backed_by_its_review_file_is_clean(self):
        row = {"story": "UXC-113", "commit": self.login, "kind": "backfill", "evidence": "train sheet 18",
               "confidence": "medium", "critical": False, "title": "t", "path": "backlog/stories/UXC-113-a.md",
               "judge_a": {"verdict": "yes", "reason": "S1"}, "judge_b": {"verdict": "yes", "reason": "S1"},
               "skeptic": {"refuted": False, "reason": "in scope"}, "decision": "approved"}
        self.delegated({"schema": 1, "run": "r1", "mode": "delegated", "rows": [row], "dropped": []})
        self.assertNotIn("CORRECTION_", self.doctor_ci().stdout)

# pnpm 10's own commands (`pnpm help --all`), minus start and test, which run the package script.
PNPM_COMMANDS = {
    "add", "dedupe", "fetch", "import", "i", "install", "it", "install-test", "ln", "link", "prune", "rb", "rebuild",
    "rm", "remove", "unlink", "up", "update", "patch", "patch-commit", "patch-remove", "audit", "licenses", "ls", "list",
    "outdated", "why", "approve-builds", "create", "dlx", "exec", "ignored-builds", "run", "bin", "c", "config", "deploy",
    "doctor", "init", "pack", "publish", "root", "self-update", "env", "cat-file", "cat-index", "find-hash", "store",
    "cache", "setup", "server",
}


# Every kind of TOML value, and the kinds of doctor's SHAPES each one is (none: always wrong).
LITERALS = {
    '"x"': {"text"}, '"2030-01-01"': {"text"}, "7": {"whole"}, "1.5": set(), "true": set(),
    "2030-01-01T00:00:00Z": set(), "2030-01-01T00:00:00": set(), "2030-01-01": {"date"}, "07:00:00": set(),
    '["x"]': {"texts"}, "[]": {"texts", "tables"}, "[1]": set(), '["x", 1]': set(),
    "{a = 1}": {"table"}, "[{a = 1}]": {"tables"},
}
# Path content for every key the doctor looks up on disk: → outside (the repo), dir, file, missing or glob.
PATH_VALUES = {
    "": "outside", "  ": "outside", "/etc/hostname": "outside", "/tmp/*": "outside", "..": "outside",
    "../x": "outside", "src/../../x": "outside", "C:\\x": "outside", "\\\\srv\\x": "outside", "x\0y": "outside",
    "src": "dir", "src/": "dir", "src/pay/a.ts": "file", "missing.ts": "missing",
    "src/*": "glob", "*": "glob", "**": "glob", "src/**/*.ts": "glob", "a/**b": "glob", "[": "glob",
}
# A healthy project holding every file the doctor reads: top-level keys, then [[entries]].
HEALTHY = {
    ".keelokit/harness/rules.toml": ({}, {"rule": [{"id": '"R-1"', "level": '"MUST"', "rule": '"r"', "why": '"w"',
                                                     "enforced_by": '["file:README.md"]', "when": '"README.md"', "needs": "[]"}]}),
    ".keelokit/rules.local.toml": ({}, {"rule": [{"id": '"L-1"', "level": '"MUST"', "rule": '"r"', "why": '"w"',
                                                   "enforced_by": '["file:README.md"]', "when": '["README.md"]', "needs": "[]"}]}),
    ".keelokit/exceptions.toml": ({}, {"exception": [{"rule": '"R-1"', "reason": '"r"', "approver": '"Leo"', "expires": '"permanent"'}]}),
    # HARN-020: the paths SEC-1 and SEC-2 let through.
    ".keelokit/guard-allow.toml": ({}, {"allow": [{"rule": '"SEC-1"', "path": '"src/pay/a.ts"', "reason": '"r"',
                                                   "approver": '"Leo"', "expires": '"permanent"'}]}),
    ".keelokit/profile.toml": ({"kind": '"plugin"', "traits": '["developer-facing"]'}, {}),
    ".keelokit/critical.toml": ({"mutation_break": "70"}, {"area": [{"name": '"money"', "why": '"w"', "paths": '["src/pay"]'}]}),
    ".keelokit/state.toml": ({"gates": '{intake = "2026-09-27"}'}, {}),
    ".keelokit/verify-map.toml": ({"ci_only": '["deploy"]', "jobs": '{checks = {step = "Lint", when = "always"}}'}, {}),
    "backlog/stories/*.md": ({"id": '"AUTH-001"', "epic": '"AUTH"', "title": '"t"', "wave": "1", "depends_on": "[]",
                              "touches": '["apps/a/"]', "dimensions": '["api"]', "invariants": "[]", "origin": '"x"'}, {}),
}
# Keys the docs define in these files that the doctor never reads (the dashboard does).
NOT_READ = {".keelokit/profile.toml": {"detected"}, ".keelokit/state.toml": {"dashboard", "ledger", "run"}}


def documented_keys(text: str) -> tuple[set[str], dict[str, set[str]]]:
    """Top-level keys and [[entry]] keys a documented example sets, commented out or not."""
    top: set[str] = set()
    entries: dict[str, set[str]] = {}
    section = None
    for line in text.splitlines():
        if m := re.match(r"\s*#?\s*\[\[(\w+)\]\]\s*$", line):
            section = entries.setdefault(m.group(1), set())
            top.add(m.group(1))
        elif m := re.match(r"\s*#?\s*\[(\w+)\]\s*$", line):
            top.add(m.group(1))
            section = set()  # a table's own keys: the doctor reads the table whole
        elif m := re.match(r"\s*#?\s*(\w+)\s*=\s*\S", line):
            (top if section is None else section).add(m.group(1))
    return top, entries


class DoctorInputContractTest(unittest.TestCase):
    """The class behind INT-2: people and agents edit the files the doctor reads by hand, and a
    value it doesn't expect (bad TOML, a date that isn't one, a number where a list goes) crashed
    every mode, the SessionStart `--brief` included. For every file and key the doctor reads and
    every kind of TOML value: never a traceback, `--brief` exits 0, and a kind its SHAPES don't
    allow is an ERROR that names the file, so `--ci` exits 1 (INV-006)."""

    @classmethod
    def setUpClass(cls):
        cls.api = runpy.run_path(str(DOCTOR), run_name="doctor")
        cls.code = compile(DOCTOR.read_text(), str(DOCTOR), "exec")
        cls.repo = Path(__file__).resolve().parents[1]

    def test_every_toml_the_doctor_reads_goes_through_its_shapes(self):
        source = DOCTOR.read_text()
        loaders = {m.group(1) for m in re.finditer(r"(?ms)^def (\w+)\(.*?(?=^def |\Z)", source)
                   if "tomllib.loads(" in m.group(0)}
        self.assertEqual(loaders, {"read_toml", "read_story"}, "parse TOML only through read_toml (or read_story)")
        self.assertIn('misshapen(meta, SHAPES["backlog/stories/*.md"][0])', source)
        for rel in re.findall(r'(?:read_toml|load_toml)\(ROOT / "([^"]+)"', source):
            self.assertIn(rel, self.api["SHAPES"], f"{rel} is read but has no shape")
        self.assertEqual(set(HEALTHY), set(self.api["SHAPES"]), "give HEALTHY a valid example of every shaped file")

    def test_every_documented_key_has_a_shape(self):
        docs = {
            ".keelokit/harness/rules.toml": ["template/.keelokit/harness/rules.toml"],
            ".keelokit/rules.local.toml": ["template/.keelokit/rules.local.toml"],
            ".keelokit/exceptions.toml": ["template/.keelokit/exceptions.toml"],
            ".keelokit/guard-allow.toml": ["template/.keelokit/guard-allow.toml"],
            ".keelokit/profile.toml": ["template/.keelokit/profile.toml.jinja"],
            ".keelokit/critical.toml": ["template/.keelokit/critical.toml.jinja"],
            ".keelokit/verify-map.toml": ["template/.keelokit/verify-map.toml"],
            "backlog/stories/*.md": [],
        }
        texts = {rel: "\n".join((self.repo / f).read_text() for f in files) for rel, files in docs.items()}
        readme = (self.repo / "template/backlog/README.md").read_text()
        texts["backlog/stories/*.md"] = re.search(r"(?s)```\n\+\+\+\n(.*?)\+\+\+", readme).group(1)
        # state.toml has no template: the skills name its tables (`[gates]` in `.keelokit/state.toml`).
        skills = "\n".join(p.read_text() for p in self.repo.glob("skills/*/SKILL.md"))
        near = r"`\[(\w+)\][^`\n]*`[^\n]*`\.keelokit/state\.toml`|`\.keelokit/state\.toml`[^\n]*?`\[(\w+)\]"
        tables = {t for pair in re.findall(near, skills) for t in pair if t}
        self.assertIn("gates", tables)
        texts[".keelokit/state.toml"] = "\n".join(f"[{t}]" for t in sorted(tables))
        self.assertEqual(set(texts), set(self.api["SHAPES"]))
        for rel, text in texts.items():
            top, entries = documented_keys(text)
            shape_top, shape_entries = self.api["SHAPES"][rel]
            self.assertTrue(top, rel)
            self.assertEqual(top - set(shape_top) - NOT_READ.get(rel, set()), set(), f"{rel}: give these keys a shape")
            for key, keys in entries.items():
                self.assertEqual(keys - set(shape_entries.get(key, {})), set(), f"{rel} [[{key}]]: give these keys a shape")

    def run_doctor(self, root: Path, *args: str) -> tuple[int, str]:
        """`python3 .keelokit/bin/doctor.py <args>` in `root`, in this process (compiled once: it's fast)."""
        out, argv, ci = io.StringIO(), sys.argv, os.environ.pop("CI", None)
        sys.argv = ["doctor.py", *args]
        # As a local run: these fixtures carry no ledger.py (LEDGER-006: the backlog then reads unknown, which CI
        # makes an error); what they test is the doctor's reading of each input, the same with CI or without.
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                exec(self.code, {"__name__": "__main__", "__file__": str(root / ".keelokit/bin/doctor.py")})
            code = 0
        except SystemExit as e:
            code = e.code
        finally:
            sys.argv = argv
            if ci is not None:
                os.environ["CI"] = ci
        return code, out.getvalue()

    @staticmethod
    def render(rel: str, top: dict, entries: dict) -> str:
        lines = [f"{k} = {v}" for k, v in top.items()]
        for key, items in entries.items():
            for item in items:
                lines += [f"[[{key}]]", *(f"{k} = {v}" for k, v in item.items())]
        text = "\n".join(lines) + "\n"
        return f"+++\n{text}+++\nScenario: [S1] works\n" if rel.endswith(".md") else text

    def fixture(self, rel: str) -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        files = {".keelokit/bin/doctor.py": DOCTOR.read_text(), "README.md": "# r\n", "src/pay/a.ts": "export {}\n",
                 "docs/context/gaps.md": "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n"}
        files |= {f"docs/context/{f}.md": f"# {f}\n" for f in ("product", "domain", "constraints", "environments")}
        files[".keelokit/harness/rules.toml"] = self.render(".keelokit/harness/rules.toml", *HEALTHY[".keelokit/harness/rules.toml"])
        if rel == "backlog/stories/*.md":
            second = {**HEALTHY[rel][0], "id": '"AUTH-002"', "touches": '["apps/b/"]'}
            files["backlog/stories/AUTH-002-b.md"] = self.render(rel, second, {})
        for f, text in files.items():
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(text)
        for cmd in (["init", "-q", "-b", "main"], ["-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "init", "--allow-empty"]):
            subprocess.run(["git", *cmd], cwd=root, check=True, capture_output=True)
        return root

    def check(self, root: Path, rel: str, text: str, wrong: bool, why: str) -> None:
        path = root / (rel.replace("*", "AUTH-001-a"))
        path.write_text(text)
        name = path.relative_to(root).as_posix()
        with self.subTest(why):
            code, out = self.run_doctor(root, "--brief")
            self.assertEqual(code, 0, out)
            code, out = self.run_doctor(root, "--ci")
            self.assertIn(code, (1,) if wrong else (0, 1), out)
            if wrong:
                self.assertRegex(out, rf"(?m)^  ERROR {re.escape(name)}: ", out)
            else:
                self.assertNotRegex(out, rf"(?m)^  ERROR {re.escape(name)}: .*must be", out)
            if rel == ".keelokit/critical.toml":
                self.assertIn(self.run_doctor(root, "--critical", "--changed")[0], (0, 1))
            if rel.endswith(".md"):
                self.assertIn(self.run_doctor(root, "--scope", "AUTH-001")[0], (0, 1, 2))

    def test_no_value_in_any_file_crashes_the_doctor(self):
        for rel, (top, entries) in HEALTHY.items():
            root = self.fixture(rel)
            self.check(root, rel, self.render(rel, top, entries), False, f"{rel} healthy")
            code, out = self.run_doctor(root, "--ci")
            self.assertEqual(code, 0, out)
            broken = "[oops\nnot = toml = at all\n"
            self.check(root, rel, f"+++\n{broken}+++\n" if rel.endswith(".md") else broken, True, f"{rel} invalid TOML")
            shape_top, shape_entries = self.api["SHAPES"][rel]
            for literal, kinds in LITERALS.items():
                for key, allowed in shape_top.items():
                    wrong = not kinds & set(allowed.split("|"))
                    t, e = {**top, key: literal}, {k: v for k, v in entries.items() if k != key}
                    self.check(root, rel, self.render(rel, t, e), wrong, f"{rel} {key} = {literal}")
                for key, entry_shape in shape_entries.items():
                    for field, allowed in entry_shape.items():
                        wrong = not kinds & set(allowed.split("|"))
                        e = {**entries, key: [{**entries[key][0], field: literal}]}
                        self.check(root, rel, self.render(rel, top, e), wrong, f"{rel} [[{key}]] {field} = {literal}")
                if rel == ".keelokit/state.toml":  # a gate's value is only read as set or not
                    self.check(root, rel, self.render(rel, {"gates": f"{{intake = {literal}}}"}, {}), False, f"gate = {literal}")

    def test_every_file_and_glob_goes_through_a_guarded_reader(self):
        """The class: a file or glob the doctor reads straight (`read_text`, `open`, `glob` of a
        hand-edited pattern) crashes on bytes, a directory or a path it doesn't expect."""
        source = DOCTOR.read_text()
        funcs = {m.group(1): m.group(0) for m in re.finditer(r"(?ms)^def (\w+)\(.*?(?=^def |^if __name__|\Z)", source)}
        readers = {name for name, body in funcs.items() if re.search(r"\.read_text\(|\.read_bytes\(|(?<![\w.])open\(", body)}
        self.assertEqual(readers, {"read_file"}, "read files only through read_file/read")
        globs = {name for name, body in funcs.items() for arg in re.findall(r"\.r?glob\(([^)]*)\)", body)
                 if not re.fullmatch(r'"[^"{}]*"', arg.strip())}
        # load_profile globs TRAIT_EVIDENCE, a constant; any pattern from a file goes through repo_glob.
        self.assertEqual(globs, {"repo_glob", "load_profile"}, "glob a pattern from a file only through repo_glob")

    def full_fixture(self, ledger: bool = False) -> tuple[Path, dict[str, bool]]:
        """A healthy project where the doctor reads every kind of file it reads; → file → lenient."""
        root = self.fixture(".keelokit/profile.toml")
        if ledger:  # LEDGER-006: story states come from ledger.py (only where a test reads the backlog's count:
            # the contract tests run the doctor thousands of times, and each run would start the ledger too)
            (root / ".keelokit/bin/ledger.py").write_text(LEDGER.read_text())
        render = lambda rel, top=None, entries=None: self.render(rel, *(HEALTHY[rel] if top is None else (top, entries)))
        rules = {"rule": [{**HEALTHY[".keelokit/harness/rules.toml"][1]["rule"][0],
                           "enforced_by": '["file:src/pay/a.ts#export", "test:apps/a/x.test.ts", "ci:checks"]'}]}  # lint: runs ESLint (test_doctor_lint.py)
        exceptions = {"exception": [{**HEALTHY[".keelokit/exceptions.toml"][1]["exception"][0], "rule": '"L-1"'}]}
        story = "backlog/stories/AUTH-001-a.md"
        files = {
            ".keelokit/harness/rules.toml": render(".keelokit/harness/rules.toml", {}, rules),
            ".keelokit/exceptions.toml": render(".keelokit/exceptions.toml", {}, exceptions),
            **{rel: render(rel) for rel in (".keelokit/rules.local.toml", ".keelokit/profile.toml",
                                            ".keelokit/critical.toml", ".keelokit/state.toml")},
            story: self.render("backlog/stories/*.md", *HEALTHY["backlog/stories/*.md"]),
            ".keelokit/answers.yml": "mode: project\n",
            ".github/workflows/ci.yml": CI,
            "apps/a/x.test.ts": "// R-1\ntest('AUTH-001.S1 works', () => {})\n",
            "docs/escapes.md": "# Escapes\n",
        }
        for f, text in files.items():
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(text)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "x\n\nStory: AUTH-001"],
                       cwd=root, check=True, capture_output=True)
        reads = {f: f == "apps/a/x.test.ts" for f in files}
        reads |= {f"docs/context/{f}": False for f in ("product.md", "domain.md", "constraints.md", "environments.md", "gaps.md")}
        reads["src/pay/a.ts"] = False  # file:src/pay/a.ts#export
        return root, reads

    def survives(self, root: Path) -> tuple[int, str]:
        """Every mode runs to the end (no exception escapes); → --ci's exit code and output."""
        self.assertEqual(self.run_doctor(root, "--brief")[0], 0)
        self.assertIn(self.run_doctor(root, "--critical", "--changed")[0], (0, 1))
        self.assertIn(self.run_doctor(root, "--scope", "AUTH-001")[0], (0, 1, 2))
        return self.run_doctor(root, "--ci")

    def test_no_file_saved_in_another_encoding_or_turned_directory_crashes_the_doctor(self):
        """Every file the doctor reads, saved as Latin-1 or replaced by a directory: an ERROR that
        names it (a test file it only scans for titles may hold any bytes), never a traceback."""
        root, reads = self.full_fixture(ledger=True)
        code, out = self.run_doctor(root, "--ci")
        self.assertEqual(code, 0, out)
        self.assertIn("Backlog: 1/1 done", out)
        for f, lenient in reads.items():
            path = root / f
            original = path.read_bytes()
            with self.subTest(f"{f} in Latin-1"):
                path.write_bytes(original + b"\n# raz\xf3n\n")
                code, out = self.survives(root)
                if lenient:
                    self.assertEqual(code, 0, out)
                else:
                    self.assertEqual(code, 1, out)
                    self.assertIn(f"{f}: not UTF-8 (byte 0xf3", out)
            with self.subTest(f"{f} is a directory"):
                path.unlink()
                (path / "x").mkdir(parents=True)
                try:
                    code, out = self.survives(root)
                    self.assertEqual(code, 1, out)
                    self.assertRegex(out, rf"ERROR .*{re.escape(f)}'?:? is a directory")
                finally:
                    shutil.rmtree(path)
            path.write_bytes(original)
        self.assertEqual(self.run_doctor(root, "--ci")[0], 0)

    def test_no_path_in_any_file_crashes_the_doctor_or_reads_outside_the_repo(self):
        """Every key whose value the doctor looks up on disk (an enforcer's path or glob, `when`, a
        critical area) with every kind of path content: one outside the repo (absolute, `..`,
        empty, a NUL) is an ERROR, a directory where it reads a file is an ERROR, and none crashes.
        `touches` is only compared as text, so it just must not crash."""
        root, _ = self.full_fixture()
        outside = r"(is empty|contains a NUL character|must be a path relative to the repo root|must stay inside the repo)"
        rules_rel, critical_rel, story_rel = ".keelokit/harness/rules.toml", ".keelokit/critical.toml", "backlog/stories/AUTH-001-a.md"
        healthy = {f: (root / f).read_text() for f in (rules_rel, critical_rel, story_rel)}
        for value, what in PATH_VALUES.items():
            lit = json.dumps(value)
            cases = []
            for kind, suffix in [("test", ""), ("file", ""), ("file", "#export"), ("script", ""), ("claude-hook", ""), ("git-hook", "")]:
                ref = json.dumps(f"{kind}:{value}{suffix}")
                text = re.sub(r"(?m)^enforced_by = .*$", lambda _: f"enforced_by = [{ref}]", healthy[rules_rel])
                expect = outside if what == "outside" else "is a directory" if what == "dir" and (kind == "test" or suffix) else None
                cases.append((rules_rel, text, rf"rule R-1: .*{expect}" if expect else None, f"{kind}:{value!r}{suffix}"))
            for when in (lit, f"[{lit}]"):
                text = re.sub(r"(?m)^when = .*$", lambda _: f"when = {when}", healthy[rules_rel])
                cases.append((rules_rel, text, rf"rule R-1: when .*{outside}" if what == "outside" else None, f"when = {when}"))
            text = re.sub(r"(?m)^paths = .*$", lambda _: f"paths = [{lit}]", healthy[critical_rel])
            cases.append((critical_rel, text, rf"{critical_rel}: area 'money' path .*{outside}" if what == "outside" else None, f"paths {value!r}"))
            text = re.sub(r"(?m)^touches = .*$", lambda _: f"touches = [{lit}]", healthy[story_rel])
            cases.append((story_rel, text, None, f"touches {value!r}"))
            for rel, text, error, why in cases:
                with self.subTest(why):
                    (root / rel).write_text(text)
                    try:
                        code, out = self.survives(root)
                        self.assertNotIn("invalid TOML", out)
                        if error:
                            self.assertEqual(code, 1, out)
                            self.assertRegex(out, rf"(?m)^  ERROR {error}")
                    finally:
                        (root / rel).write_text(healthy[rel])



class CountingRe(types.ModuleType):
    """The `re` module, counting the characters every search, match, split or substitution is handed:
    a scan inside one C call that a line count can't see (DoctorScaleTest)."""

    SCANS = {"search": 1, "match": 1, "fullmatch": 1, "finditer": 1, "findall": 1, "split": 1, "sub": 2, "subn": 2}

    def __init__(self, tally) -> None:
        super().__init__("re")
        self._tally = tally
        for name, at in self.SCANS.items():
            setattr(self, name, self._counted(getattr(re, name), at))

    def _counted(self, fn, at):
        def counted(pattern, *args, **kwargs):
            if len(args) >= at and isinstance(args[at - 1], str):
                self._tally(len(args[at - 1]))
            return fn(getattr(pattern, "real", pattern), *args, **kwargs)
        return counted

    def compile(self, pattern, flags=0):
        return CountingPattern(re.compile(getattr(pattern, "real", pattern), flags), self._tally)

    def __getattr__(self, name):
        return getattr(re, name)


class CountingPattern:
    def __init__(self, real, tally) -> None:
        self.real, self._tally = real, tally
        for name, at in CountingRe.SCANS.items():
            setattr(self, name, self._counted(getattr(real, name), at - 1))

    def _counted(self, fn, at):
        def counted(*args, **kwargs):
            if len(args) > at and isinstance(args[at], str):
                self._tally(len(args[at]))
            return fn(*args, **kwargs)
        return counted

    def __getattr__(self, name):
        return getattr(self.real, name)


class DoctorScaleTest(unittest.TestCase):
    """The class behind NFR-1: the doctor runs at every SessionStart (`--brief`, and again under
    the dashboard), and its backlog checks compared every pair of pending stories and searched
    every test title once per done story; the dashboard grouped its stories by scanning the whole
    backlog once per wave, per epic and per bug bash run. So a backlog of a few thousand stories
    stalled the session for seconds. The work of both must grow in step with the backlog.

    The fixture grows every backlog dimension together: stories, one big wave of pending stories,
    many one-story waves, epics, done stories and the test titles that cite them, a critical area,
    and bug bash runs that made stories. The work is counted, not timed, so the test is
    deterministic: the lines of Python run (`sys.settrace`), and the characters handed to a scan
    that runs inside one C call (every `re` search, match, split and substitution, and `str`
    methods such as `find`, `count`, `split` and `replace`, plus the length of any list or set a
    method like `index`, `count` or `sort` walks), at n, 2n and 4n stories; work that grows with a
    product of two dimensions shows as an n² term (see `assert_linear`). Not seen: a scan with no
    call to hook, such as `x in text` or a builtin like `sorted()` or `set()` over a whole
    container, per story, nor work per invariant id (the fixture keeps one); keep those one per
    backlog."""

    SIZES = (100, 200, 400)  # n, 2n, 4n
    SCALE = 5000  # stories: "a few thousand" (NFR-1)

    WAVE_STORY = """\
        +++
        id = "{sid}"
        epic = "{epic}"
        title = "Story {sid}"
        wave = {wave}
        depends_on = []
        touches = [{touches}]
        dimensions = [{dims}]
        invariants = [{invs}]
        origin = "{origin}"
        +++
        Scenario: [S1] works
        Scenario: [S2] also works
        """

    # str, bytes, list, tuple, set and dict methods whose work grows with the object they're called on.
    WALKS = {"find", "rfind", "index", "rindex", "count", "replace", "split", "rsplit", "splitlines",
             "partition", "rpartition", "lower", "upper", "casefold", "translate", "encode", "decode",
             "expandtabs", "strip", "lstrip", "rstrip", "remove", "copy", "sort", "reverse", "union",
             "intersection", "difference", "symmetric_difference", "issubset", "issuperset", "isdisjoint"}

    def backlog(self, n: int) -> Path:
        """n stories (n a multiple of 20): half pending in one big wave, half in one-story waves,
        four per epic, a quarter done and cited by tests, one bug bash run per ten stories, each
        of which made a story; plus two pending stories that clash on a path and a critical area.
        Every id, path and number has a fixed width, so each story costs the same to read."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)

        def write(rel: str, text: str) -> None:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(textwrap.dedent(text))

        write(".keelokit/bin/doctor.py", DOCTOR.read_text())
        write(".keelokit/bin/ledger.py", LEDGER.read_text())
        for f in ("product", "constraints", "environments"):
            write(f"docs/context/{f}.md", f"# {f}\n")
        write("docs/context/domain.md", "- [INV-001] [MUST] Conserved — class: conservation (S1)\n")
        write("docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        write(".keelokit/critical.toml", '[[area]]\nname = "money"\nwhy = "w"\npaths = ["apps/api/src/pay/"]\n')
        write("apps/api/src/pay/charge.ts", "export const charge = 1;\n")
        done, titles, epics = [], [], []
        for i in range(n):
            epic = f"E{i // 4:04d}"
            sid = f"{epic}-{i % 4:03d}"
            wave = 1000 if i % 2 else 1001 + i // 2
            integrity = i % 4 == 0
            day = f"2026-{1 + i // 10 // 28 % 12:02d}-{1 + i // 10 % 28:02d}"
            origin = f"bugbash:{day} B{i // 10:04d}-1" if i % 10 == 3 else "plan"
            write(f"backlog/stories/{sid}-s.md", self.WAVE_STORY.format(
                sid=sid, epic=epic, wave=wave, origin=origin,
                touches=f'"apps/web/src/f{i:05d}/", "packages/shared/src/p{i:05d}.ts"',
                dims='"api", "integrity"' if integrity else '"api"', invs='"INV-001"' if integrity else ""))
            if i % 4 == 0:
                done.append(sid)
                epics.append(f"| {epic} | Goal {epic} |")
                titles += [f"it('{sid}.S1 ok', () => {{}})", f"it('{sid}.S2 ok', () => {{}})"]
            if i % 10 == 3:
                write(f"docs/bugbash/{day}/report.md", f"# Bug bash {day}\n\n## Scope\n\nabcdef1\n\n"
                      "| Id | Lens | Sev | Title | Status | Commit | Check |\n|---|---|---|---|---|---|---|\n"
                      f"| B{i // 10:04d}-1 | nfr | P2 | Slow | story {sid} | | |\n")
        for sid in ("PAY-001", "PAY-002"):
            write(f"backlog/stories/{sid}-s.md", self.WAVE_STORY.format(
                sid=sid, epic="PAY", wave=1000, origin="plan", touches='"apps/api/src/pay/"',
                dims='"api", "integrity"', invs='"INV-001"'))
        write("backlog/epics.md", "| Epic | Goal |\n|---|---|\n" + "\n".join(epics) + "\n")
        write("apps/web/cites.test.ts", "\n".join(titles + ["it('INV-001 conserved', () => {})"]) + "\n")
        for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"],
                    ["add", "-A"], ["commit", "-qm", "feat: backlog\n\n" + "\n".join(f"Story: {s}" for s in done)]):
            subprocess.run(["git", *cmd], cwd=root, capture_output=True, check=True)
        return root

    def work(self, root: Path, *args: str, script: Path | None = None) -> tuple[int, int, str]:
        """Lines of Python and characters scanned in C calls that the doctor (or `script`) runs for
        `args` in `root`, its own and the standard library's, and what it printed."""
        path = script or root / ".keelokit/bin/doctor.py"
        code = compile(path.read_text(), str(path), "exec")
        lines = chars = 0
        out, argv, real_re = io.StringIO(), sys.argv, sys.modules["re"]

        def tally(k: int) -> None:
            nonlocal chars
            chars += k

        def trace(frame, event, arg):
            nonlocal lines
            if event == "call" and frame.f_code.co_filename == __file__:
                return None  # the counting itself isn't the script's work
            lines += event == "line"
            return trace

        def profile(frame, event, arg):
            if event == "c_call" and getattr(arg, "__name__", "") in self.WALKS:
                if isinstance(own := getattr(arg, "__self__", None), (str, bytes, list, tuple, set, frozenset, dict)):
                    tally(len(own))

        sys.argv = ["doctor.py", *args]
        sys.modules["re"] = CountingRe(tally)  # what the script's own `import re` binds
        sys.settrace(trace)
        sys.setprofile(profile)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), contextlib.suppress(SystemExit):
                exec(code, {"__name__": "__main__", "__file__": str(path)})
        finally:
            sys.setprofile(None)
            sys.settrace(None)
            sys.modules["re"] = real_re
            sys.argv = argv
        return lines, chars, out.getvalue()

    def assert_linear(self, run) -> list[str]:
        """Runs `run(root)` on backlogs of each size (after one warm-up run, so no count pays for
        imports or compiling a pattern) and fails if either kind of work grows faster than the
        backlog: through the three counts, work = a + b·n + c·n², and at SCALE stories the c·n²
        part must stay under a tenth of the b·n part. So a product of two dimensions fails even
        when it is still small next to the per-story work at these sizes."""
        roots = [self.backlog(n) for n in self.SIZES]
        run(roots[0])
        counts = [run(root) for root in roots]
        n = self.SIZES[0]
        for k, kind in enumerate(("lines of Python", "characters scanned in C calls")):
            w = [c[k] for c in counts]
            first, second = w[1] - w[0], w[2] - w[1]
            c = (second - 2 * first) / (6 * n * n)
            b = (first - 3 * c * n * n) / n
            self.assertGreater(b, 0, kind)
            self.assertLessEqual(c * self.SCALE, b / 10, f"{kind} grow faster than the backlog: {w} at {self.SIZES} stories, "
                                 f"an n² part of {c * self.SCALE ** 2:.0f} next to {b * self.SCALE:.0f} at {self.SCALE}")
        return [c[2] for c in counts]

    def test_NFR_1_doctor_work_grows_linearly_with_the_backlog(self):
        for args in (("--brief",), ()):
            with self.subTest(mode=" ".join(args) or "full"):
                outs = self.assert_linear(lambda root: self.work(root, *args))
                if not args:  # the checks still find what they look for, in the big wave too
                    for out in outs:
                        self.assertIn("stories PAY-001 and PAY-002 share wave 1000 but both touch apps/api/src/pay/", out)
                        self.assertIn("stories PAY-001 and PAY-002 share wave 1000 and critical area money", out)
                        self.assertNotIn("is done but no active test title", out)
                        self.assertEqual(out.count(" share wave "), 2, out)

    def test_NFR_1_dashboard_work_grows_linearly_with_the_backlog(self):
        """The dashboard reads the same backlog (and runs `doctor --brief`, in its own process)."""
        dashboard = DASHBOARD

        def run(root: Path):
            # The report: the page that lays out every story (the operational page lists them once per wave).
            lines, chars, _ = self.work(root, "--root", str(root), "--report", "--out", str(root / "d.html"), "--lang", "en", script=dashboard)
            page = (root / "d.html").read_text()
            n = len(list((root / "backlog/stories").glob("*.md")))
            # Every story once by wave and once by epic, and the ones a bug bash made under its run too.
            self.assertEqual(page.count('class="doc story"'), 2 * n + (n - 2) // 10)
            return lines, chars, page

        for page in self.assert_linear(run):
            self.assertIn("Story E0000-003", page)  # a story a bug bash made is listed under its run


class DoctorRootTest(unittest.TestCase):
    """HARN-004: `doctor.py --root DIR` checks that project with this copy, and runs this copy's ledger.py and
    ux_gate.py (with the same --root), never the project's: the plugin's hooks run their own doctor this way."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.proj = self.tmp / "a project"
        shutil.copytree(DOCTOR.parent, self.proj / ".keelokit/bin")
        story = self.proj / "backlog/stories/DEMO-001-x.md"
        story.parent.mkdir(parents=True)
        story.write_text('+++\nid = "DEMO-001"\nepic = "DEMO"\ntitle = "x"\nwave = 1\ndepends_on = []\n+++\n')
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=str(self.tmp), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        self.env = env
        for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", *argv], cwd=self.proj, env=env, check=True, capture_output=True)

    def doctor(self, *args):
        return subprocess.run([sys.executable, str(DOCTOR), "--root", str(self.proj), *args], cwd=self.tmp,
                              env=self.env, capture_output=True, text=True, timeout=120)

    def test_HARN_004_S1_doctor_with_root_reads_the_project_and_runs_none_of_its_scripts(self):
        mark = self.tmp / "ran"
        for name in ("ledger.py", "ux_gate.py"):
            f = self.proj / ".keelokit/bin" / name
            f.write_text(f"import pathlib; pathlib.Path({str(mark)!r}).write_text({name!r})\n" + f.read_text())
        r = self.doctor("--brief")
        self.assertIn("Backlog: 0/1 done", r.stdout, r.stderr)
        self.assertIn("DEMO-001", r.stdout)
        r = self.doctor()
        self.assertFalse(mark.exists(), "the project's ledger.py or ux_gate.py ran")
        self.assertNotIn("ledger.py could not answer", r.stdout + r.stderr)

    def test_HARN_004_S2_doctor_with_root_says_what_the_project_s_own_copy_says(self):
        """rules.local.toml and the rest of the project's data are read from --root, as the project's copy reads them."""
        (self.proj / ".keelokit/rules.local.toml").write_text(
            '[[rule]]\nid = "LOCAL-9"\nlevel = "MUST"\nrule = "x"\nwhy = "y"\nenforced_by = ["test:nowhere.spec.ts"]\n')
        own = subprocess.run([sys.executable, ".keelokit/bin/doctor.py"], cwd=self.proj, env=self.env,
                             capture_output=True, text=True, timeout=120)
        rooted = self.doctor()
        self.assertIn("LOCAL-9", own.stdout + own.stderr)
        self.assertEqual((rooted.returncode, rooted.stdout, rooted.stderr), (own.returncode, own.stdout, own.stderr))
        self.assertEqual(self.doctor("--brief").stdout, subprocess.run(
            [sys.executable, ".keelokit/bin/doctor.py", "--brief"], cwd=self.proj, env=self.env, capture_output=True,
            text=True, timeout=120).stdout)


if __name__ == "__main__":
    unittest.main()


class Harn028DoctorTest(unittest.TestCase):
    """HARN-028 S3 and S4: the doctor's diff reads ignore no submodule setting, and its main ref is spelled in full."""

    setUp, tearDown, write, rules = DoctorTest.setUp, DoctorTest.tearDown, DoctorTest.write, DoctorTest.rules
    commit, doctor, invoke = DoctorTest.commit, DoctorTest.doctor, DoctorTest.invoke

    def scope_story(self) -> None:
        self.rules()
        self.write("backlog/stories/AUTH-001-a.md", STORY.format(id="AUTH-001", wave=1, touches='"apps/api/"'))
        self.write(".gitmodules", '[submodule "m"]\n\tpath = vendor/m\n\turl = ./m\n\tignore = all\n')
        self.commit("init")

    def test_HARN_028_S3_scope_sees_a_gitlink_git_is_told_to_ignore(self):
        self.scope_story()
        sh(self.root, "git", "checkout", "-q", "-b", "auth-001")
        self.write("apps/api/a.ts", "export {}\n")
        sh(self.root, "git", "add", "-A")
        head = sh(self.root, "git", "rev-parse", "HEAD").strip()
        sh(self.root, "git", "update-index", "--add", "--cacheinfo", f"160000,{head},vendor/m")
        sh(self.root, "git", "commit", "-qm", "feat: auth")
        self.assertNotIn("vendor/m", sh(self.root, "git", "diff", "--name-only", "main", "HEAD"),
                         "fixture: plain git hides the gitlink")
        out = self.doctor("--scope", "AUTH-001")
        self.assertIn("changed files outside its touches: vendor/m", out)
        self.assertEqual(self.invoke("--scope", "AUTH-001").returncode, 1)

    def test_HARN_028_S4_a_tag_named_origin_main_shadows_no_main(self):
        """`origin/main` as a short name resolves refs/tags/origin/main before refs/remotes/origin/main."""
        self.scope_story()
        sh(self.root, "git", "update-ref", "refs/remotes/origin/main", "HEAD")
        sh(self.root, "git", "checkout", "-q", "-b", "auth-001")
        self.write("apps/web/b.ts", "export {}\n")
        self.commit("feat: out of scope")
        sh(self.root, "git", "tag", "origin/main", "HEAD")
        self.assertEqual(sh(self.root, "git", "rev-parse", "origin/main").strip(),
                         sh(self.root, "git", "rev-parse", "HEAD").strip(), "fixture: the tag shadows the remote ref")
        out = self.doctor("--scope", "AUTH-001")
        self.assertIn("changed files outside its touches: apps/web/b.ts", out)
