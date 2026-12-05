"""PLAN-002: quality targets (NFR-nnn in docs/context/constraints.md) are asked by the intake, listed by the stories that
can break them (`nfrs`) and proven by tests (QUAL-1); a journey whose serving stories are all done is walked by a test
(JRN-1).
Run: python3 -m unittest tests.test_doctor_quality -q"""
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCTOR = REPO / "template/.keelokit/bin/doctor.py"
LEDGER = DOCTOR.with_name("ledger.py")

CI = """\
name: CI
jobs:
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pnpm lint
"""

PRD_RULE = """\
[[rule]]
id = "PRD-1"
level = "MUST"
rule = "r"
why = "w"
enforced_by = ["script:.keelokit/bin/doctor.py", "ci:checks"]
when = "docs/prd.md"
"""

# The PRD as tests/test_doctor_prd.py has it (PLAN-001): PRD-1 is on, so every open story serves something.
PRD = """\
# Shop — PRD

## Success metrics
| Id | Metric | Target | By | How it is measured |
|---|---|---|---|---|
| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |

## Key journeys
- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the reminder (SC-001, SC-002)

## Requirements beyond features
NFR-001, NFR-002 and NFR-003 in docs/context/constraints.md.

## Scope
**In (MVP):**
- [SC-001] (must) Book a slot — for the client
- [SC-002] (should) Reminder the day before — for the client
- [SC-003] (could) Cancel from the reminder — for the client

**Out (explicitly):**
- [SC-020] Several branches — one shop only
"""

# constraints.md in the format of PLAN-002's Context (and of context-format.md once S1 is done).
NFR_1 = ("- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 with 50 people using it at once "
         "— check: test (S1)\n")
NFR_2 = "- [NFR-002] [MUST] At most 24 h of data can be lost, and service is back within 4 h — check: monitor (S1)\n"
NFR_3 = "- [NFR-003] [SHOULD] Every screen meets WCAG 2.1 AA — check: review (S2)\n"
CONSTRAINTS = "# Constraints\n\n## Budget\n- [MUST NOT] exceed 50 USD a month in services. (S1)\n\n" \
              "## Quality targets\n" + NFR_1 + NFR_2 + NFR_3

STORY = """\
+++
id = "{id}"
epic = "{epic}"
title = "t"
wave = 1
depends_on = []
touches = ["apps/api/{slug}/"]
dimensions = {dims}
serves = {serves}
{extra}+++
## Context
Why this story exists.

Does NOT do:
- Anything else.

## User story
As a user, I want x, so that y.

## Acceptance criteria
```gherkin
Scenario: [S1] works
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| x | unit | tests/test_x.py |

## Definition of done
verify green.
"""

# The healthy backlog: every In line, the journey and the metric served (PRD-1); BOOK-001 can break NFR-001.
SERVES = {
    "BOOK-001": '["SC-001", "JRN-001", "MET-001"]',
    "BOOK-002": '["SC-002"]',
    "BOOK-003": '["SC-003"]',
}
NFRS = {"BOOK-001": '["NFR-001"]'}

# Test titles, as a JS test file has them (TEST_TITLE_RE): active, and a comment that is no title.
QUAL_TEST = "it('NFR-001 the day list answers within 800 ms at p95 with 50 people at once', () => {})\n"
QUAL_COMMENT = "// NFR-001 the day list answers within 800 ms\nit('something else', () => {})\n"
JRN_TEST = "test('JRN-001 a client books a slot from the phone and gets the reminder', async () => {})\n"
# Skipped tests, as a Python file has them (py_test_titles): a skip decorator, and a skipTest first statement. The JS
# spelling of a skipped test is QA-4's pattern, which the guard keeps out of a commit; the doctor reads both alike.
QUAL_SKIPPED_PY = ("import unittest\n\n\nclass T(unittest.TestCase):\n    @unittest.skip('slow')\n"
                   "    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        pass\n")
JRN_SKIPPED_PY = ("import unittest\n\n\nclass T(unittest.TestCase):\n"
                  "    def test_JRN_001_a_client_books_a_slot_and_gets_the_reminder(self):\n"
                  "        self.skipTest('later')\n")
CONSTRAINTS_PATH = "docs/context/constraints.md"


def inactive_citations(iid: str) -> list[tuple[str, str, str]]:
    """Tests citing `iid` that never run (breaker round 1), as (case, file, text): commented out in JS (`//`, `/* */`,
    a JSDoc block) and in Python (`#`), and a Python test whose body raises SkipTest (after a docstring too)."""
    title, name = f"{iid} walks it end to end", f"test_{iid.replace('-', '_')}_walks_it_end_to_end"
    call = f"it('{title}', () => {{}})"
    py = "import unittest\n\n\nclass T(unittest.TestCase):\n"
    return [
        ("// it(...)", "apps/api/q.test.ts", f"// {call}\n"),
        ("// test(...)", "apps/api/q.test.ts", f"// test('{title}')\n"),
        ("/* it(...) */ on one line", "apps/api/q.test.ts", f"/* {call} */\n"),
        ("/* ... */ over lines", "apps/api/q.test.ts", f"/*\n{call}\ntest('{title}', async () => {{}})\n*/\n"),
        ("/** ... */ JSDoc lines", "apps/api/q.test.ts", f"/**\n * {call}\n */\n"),
        ("# def test_...", "tests/test_q.py", py + f"    # def {name}(self):\n    #     pass\n"
                                                  "    def test_something_else(self):\n        pass\n"),
        ("raise unittest.SkipTest", "tests/test_q.py", py + f"    def {name}(self):\n"
                                                           "        raise unittest.SkipTest('later')\n"),
        ("raise SkipTest", "tests/test_q.py", "from unittest import SkipTest, TestCase\n\n\nclass T(TestCase):\n"
                                              f"    def {name}(self):\n        raise SkipTest('later')\n"),
        ("raise SkipTest after a docstring", "tests/test_q.py", py + f"    def {name}(self):\n"
                                                                    "        \"\"\"Walks it.\"\"\"\n"
                                                                    "        raise unittest.SkipTest('later')\n"),
        ("raise SkipTest in a function", "tests/test_q.py", f"import unittest\n\n\ndef {name}():\n"
                                                            "    raise unittest.SkipTest('later')\n"),
    ]


def clean_env() -> dict:
    """No GIT_* from a hook that runs these tests (stable-tests rule 7)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def sh(cwd: Path, *cmd: str) -> str:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=clean_env()).stdout


def errors_in(out: str) -> list[str]:
    return [ln.strip()[len("ERROR "):] for ln in out.splitlines() if ln.strip().startswith("ERROR ")]


def warnings_in(out: str) -> list[str]:
    return [ln.strip()[len("warn "):].strip() for ln in out.splitlines() if ln.strip().startswith("warn ")]


class QualityDoctorTest(unittest.TestCase):
    """A tiny project as tests/test_doctor_prd.py builds it (PRD-1 on), plus quality targets in constraints.md."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write(".keelokit/bin/doctor.py", DOCTOR.read_text())
        self.write(".keelokit/bin/ledger.py", LEDGER.read_text())
        self.write(".github/workflows/ci.yml", CI)
        self.write("eslint.config.mjs", "rules: { 'no-explicit-any': 'error', 'no-console': 'off' }")
        for f in ("product", "domain", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md",
                   "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        self.write(".keelokit/harness/rules.toml", PRD_RULE)
        self.write("docs/prd.md", PRD)
        self.constraints()
        sh(self.root, "git", "init", "-q", "-b", "main")
        sh(self.root, "git", "config", "user.email", "t@example.com")
        sh(self.root, "git", "config", "user.name", "T")

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def commit(self, message: str) -> None:
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", message, "--allow-empty")

    def doctor(self, *args: str) -> str:
        return sh(self.root, "python3", ".keelokit/bin/doctor.py", *args)

    def constraints(self, old: str | None = None, new: str | None = None, text: str = CONSTRAINTS) -> None:
        if old is not None:
            self.assertIn(old, text, "fixture: the line to change is in constraints.md")
            text = text.replace(old, new, 1)
        self.write("docs/context/constraints.md", text)

    def story(self, sid: str, serves: str, nfrs: str | None = None, dims: str | None = None) -> None:
        """An open story; `nfrs` is the TOML value written as is (None: no nfrs). With nfrs, the story declares the
        `nfr` dimension unless `dims` says otherwise."""
        if dims is None:
            dims = '["logic", "nfr"]' if nfrs is not None else '["logic"]'
        extra = "" if nfrs is None else f"nfrs = {nfrs}\n"
        epic, slug = sid.split("-")[0], sid.lower()
        self.write(f"backlog/stories/{sid}-x.md",
                   STORY.format(id=sid, epic=epic, slug=slug, dims=dims, serves=serves, extra=extra))

    def backlog(self, **nfrs: str | None) -> None:
        """The healthy backlog, a story's nfrs replaced by `nfrs` (BOOK_001=None: no nfrs)."""
        lists = {**NFRS, **{k.replace("_", "-"): v for k, v in nfrs.items()}}
        for sid, serves in SERVES.items():
            self.story(sid, serves, lists.get(sid))

    def done(self, sid: str, titles: str = "") -> None:
        """The story lands on main with a test citing its scenario (TRACE-1) and the extra `titles`."""
        self.write(f"apps/api/{sid.lower()}.test.ts", f"it('{sid}.S1 works', () => {{}})\n" + titles)
        self.commit(f"feat: {sid}\n\nStory: {sid}")

    def healthy(self, out: str) -> None:
        self.assertEqual(errors_in(out), [], out)
        self.assertIn("harness healthy", out)

    def error_naming(self, out: str, *words: str) -> str:
        """The ERROR line that names every word, or a failure that shows the output."""
        hit = [e for e in errors_in(out) if all(w in e for w in words)]
        self.assertTrue(hit, f"no ERROR naming {', '.join(words)} in:\n{out}")
        return hit[0]

    def no_error_naming(self, out: str, word: str) -> None:
        self.assertEqual([e for e in errors_in(out) if word in e], [], out)

    def base(self) -> str:
        """The healthy project committed (stories open), and the doctor's output on it."""
        self.backlog()
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        self.healthy(out)
        return out

    # ── S2: quality targets are well formed ──

    def test_PLAN_002_S2_a_target_defined_twice_is_an_error_naming_it(self):
        self.base()
        self.constraints(old=NFR_3, new=NFR_3 + "- [NFR-002] [SHOULD] Backups run every 6 h — check: monitor (S2)\n")
        self.error_naming(self.doctor(), "NFR-002")

    def test_PLAN_002_S2_a_target_needs_must_or_should(self):
        self.base()
        for case, new in (("no level", "- [NFR-003] Every screen meets WCAG 2.1 AA — check: review (S2)\n"),
                          ("another level", "- [NFR-003] [MAY] Every screen meets WCAG 2.1 AA — check: review (S2)\n")):
            with self.subTest(case):
                self.constraints(old=NFR_3, new=new)
                self.error_naming(self.doctor(), "NFR-003")

    def test_PLAN_002_S2_a_target_needs_a_number(self):
        """The number is in the target itself: the id's digits and the source `(S2)` don't count."""
        self.base()
        self.constraints(old=NFR_3, new="- [NFR-003] [SHOULD] Every screen can be read with a screen reader "
                                        "— check: review (S2)\n")
        self.error_naming(self.doctor(), "NFR-003")

    def test_PLAN_002_S2_a_target_needs_check_test_monitor_or_review(self):
        self.base()
        for case, new in (("no check", "- [NFR-002] [MUST] At most 24 h of data can be lost (S1)\n"),
                          ("an unknown check", "- [NFR-002] [MUST] At most 24 h of data can be lost — check: hope (S1)\n")):
            with self.subTest(case):
                self.constraints(old=NFR_2, new=new)
                self.error_naming(self.doctor(), "NFR-002")

    def test_PLAN_002_S2_a_target_inside_an_html_comment_is_ignored(self):
        """A commented-out target is neither checked nor defined: a malformed one and a copy of NFR-001 there are no
        error, and a story may not list an id that only a comment holds."""
        self.base()
        comment = ("<!--\n- [NFR-009] An example with no level, no number and no check\n" + NFR_1 + "-->\n")
        self.constraints(old="## Quality targets\n", new="## Quality targets\n" + comment)
        out = self.doctor()
        self.no_error_naming(out, "NFR-009")
        self.no_error_naming(out, "NFR-001")
        self.healthy(out)
        self.backlog(BOOK_002='["NFR-009"]')
        self.error_naming(self.doctor(), "NFR-009")

    # ── S3: stories list the targets they can break ──

    def test_PLAN_002_S3_nfrs_naming_an_undefined_target_is_an_error(self):
        self.base()
        self.backlog(BOOK_002='["NFR-099"]')
        self.error_naming(self.doctor(), "NFR-099")

    def test_PLAN_002_S3_nfrs_must_be_a_list_of_ids(self):
        self.base()
        for case, value in (("a text, not a list", '"NFR-001"'), ("a list of numbers", "[1]")):
            with self.subTest(case):
                self.backlog(BOOK_002=value)
                out = self.doctor()
                self.assertNotIn("Traceback", out)
                self.error_naming(out, "BOOK-002", "nfrs")

    def test_PLAN_002_S3_nfrs_without_the_nfr_dimension_is_an_error(self):
        self.base()
        self.story("BOOK-002", SERVES["BOOK-002"], '["NFR-001"]', dims='["logic"]')
        self.error_naming(self.doctor(), "BOOK-002", "nfr")

    def test_PLAN_002_S3_a_tested_target_no_story_lists_is_a_warning(self):
        def nfr_001_warned(out: str) -> bool:
            return bool([w for w in warnings_in(out) if "NFR-001" in w])

        self.commit("docs: context\n\nNo-story: docs")
        out = self.doctor()  # no story yet: nothing to list the targets with
        self.assertFalse(nfr_001_warned(out), out)
        out = self.base()  # BOOK-001 lists NFR-001
        self.assertFalse(nfr_001_warned(out), out)
        self.backlog(BOOK_001=None)
        out = self.doctor()
        self.assertTrue(nfr_001_warned(out), out)
        self.no_error_naming(out, "NFR-001")
        self.healthy(out)

    # ── S4: a done story proves its tested targets (QUAL-1) ──

    def test_PLAN_002_S4_a_done_story_whose_tested_target_no_active_title_cites_is_a_qual_1_error(self):
        out = self.base()
        self.assertNotIn("QUAL-1", out)  # open: no test needed yet
        self.done("BOOK-001")
        line = self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        self.assertIn("BOOK-001", line)

    def test_PLAN_002_S4_a_title_citing_the_target_proves_it(self):
        self.base()
        self.done("BOOK-001")
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        # BOOK-001 is the only story serving JRN-001: once done, the journey needs its test too (JRN-1)
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + QUAL_TEST + JRN_TEST)
        out = self.doctor()
        self.assertNotIn("QUAL-1", "\n".join(errors_in(out)))
        self.healthy(out)

    def test_PLAN_002_S4_a_python_test_name_citing_the_target_proves_it(self):
        self.base()
        self.done("BOOK-001")
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        self.write("tests/test_speed.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                          "    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n"
                                          "        pass\n")
        # BOOK-001 is the only story serving JRN-001: once done, the journey needs its test too (JRN-1)
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST)
        self.healthy(self.doctor())

    def test_PLAN_002_S4_a_skipped_test_or_a_comment_proves_nothing(self):
        """As INV-1: only an active test title counts, never a skipped test or a comment."""
        self.base()
        self.write("tests/test_speed.py", QUAL_SKIPPED_PY)
        self.done("BOOK-001", QUAL_COMMENT)
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    def test_PLAN_002_S4_a_monitor_or_review_target_needs_no_test(self):
        """A done story listing all three targets, with no test: QUAL-1 names the tested one only."""
        self.backlog(BOOK_002='["NFR-001", "NFR-002", "NFR-003"]', BOOK_003='["NFR-002", "NFR-003"]')
        self.commit("docs: plan\n\nNo-story: docs")
        self.healthy(self.doctor())
        self.done("BOOK-002")
        out = self.doctor()
        self.error_naming(out, "NFR-001", "QUAL-1")
        self.no_error_naming(out, "NFR-002")
        self.no_error_naming(out, "NFR-003")
        self.done("BOOK-003")  # monitor and review targets only
        out = self.doctor()
        self.assertEqual([e for e in errors_in(out) if "BOOK-003" in e], [], out)

    def test_PLAN_002_S4_INV_006_doctor_ci_exits_1_on_a_qual_1_error_and_0_on_the_unlisted_target_warning(self):
        """INV-006 both ways: a QUAL-1 error (a done story's tested target cited by no test) makes `doctor --ci` exit 1;
        the warning for a tested target no story lists leaves it at 0."""
        def ci() -> subprocess.CompletedProcess:
            return subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True,
                                  text=True, env=clean_env())

        self.backlog(BOOK_001=None)
        self.commit("docs: plan\n\nNo-story: docs")
        run = ci()
        self.assertTrue([w for w in warnings_in(run.stdout) if "NFR-001" in w], run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout)
        self.backlog()
        self.done("BOOK-001")
        run = ci()
        self.error_naming(run.stdout, "NFR-001", "QUAL-1")
        self.assertEqual(run.returncode, 1, "INV-006: an error means a non-zero exit\n" + run.stdout)

    # ── S5: a finished journey is walked by a test (JRN-1) ──

    def test_PLAN_002_S5_a_journey_whose_serving_stories_are_all_done_needs_an_active_title_citing_it(self):
        self.backlog()
        self.story("BOOK-002", '["SC-002", "JRN-001"]')  # two stories serve the journey
        self.commit("docs: plan\n\nNo-story: docs")
        self.assertNotIn("JRN-1", self.doctor())  # none done
        self.done("BOOK-001", QUAL_TEST)
        out = self.doctor()  # BOOK-002 still open: the journey isn't finished
        self.assertNotIn("JRN-1", out)
        self.healthy(out)
        self.done("BOOK-002")
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")

    def test_PLAN_002_S5_a_title_citing_the_journey_proves_it(self):
        self.base()
        self.done("BOOK-001", QUAL_TEST)
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + QUAL_TEST + JRN_TEST)
        out = self.doctor()
        self.assertNotIn("JRN-1", "\n".join(errors_in(out)))
        self.healthy(out)

    def test_PLAN_002_S5_a_skipped_journey_test_proves_nothing(self):
        self.base()
        self.write("tests/test_walk.py", JRN_SKIPPED_PY)
        self.done("BOOK-001", QUAL_TEST)
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")

    def test_PLAN_002_S5_a_journey_no_story_serves_is_not_finished(self):
        """No serving story at all is PRD-1's error, never JRN-1's: 'every serving story is done' needs at least one."""
        self.backlog()
        self.story("BOOK-001", '["SC-001", "MET-001"]', '["NFR-001"]')
        self.commit("docs: plan\n\nNo-story: docs")
        self.done("BOOK-001", QUAL_TEST)
        out = self.doctor()
        self.error_naming(out, "JRN-001", "PRD-1")
        self.assertNotIn("JRN-1", "\n".join(errors_in(out)))
        self.story("BOOK-004", '["JRN-001"]')
        self.commit("docs: BOOK-004 walks the journey\n\nNo-story: docs")
        self.assertNotIn("JRN-1", "\n".join(errors_in(self.doctor())))  # open
        self.done("BOOK-004")
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")

    # ── Breaker round 1 ──

    def ci(self) -> tuple[int, str]:
        run = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True,
                             text=True, env=clean_env())
        self.assertNotIn("Traceback", run.stdout + run.stderr)
        return run.returncode, run.stdout

    def inactive_citations_keep_the_error(self, iid: str, rule: str,
                                          cases: list[tuple[str, str, str]] | None = None) -> None:
        """Each inactive test citing `iid` (`cases`, by default inactive_citations) leaves the `rule` error in place,
        and `--ci` exits 1."""
        for case, rel, body in inactive_citations(iid) if cases is None else cases:
            with self.subTest(case):
                self.write(rel, body)
                try:
                    code, out = self.ci()
                    self.error_naming(out, iid, rule)
                    self.assertEqual(code, 1, f"INV-006: an error means a non-zero exit\n{out}")
                finally:
                    (self.root / rel).unlink()

    def test_PLAN_002_S4_r1_a_commented_out_or_raised_skip_test_proves_no_target(self):
        """Breaker round 1 (ESC-640, ESC-641): `// it('NFR-001 …')`, the same inside `/* … */`, and a Python test whose
        body raises SkipTest counted as an active title citing the target, so QUAL-1 passed with no test running."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1")

    def test_PLAN_002_S5_r1_a_commented_out_or_raised_skip_test_walks_no_journey(self):
        """Breaker round 1 (ESC-640, ESC-641): as QUAL-1, a commented-out or raised-skip test cited the journey."""
        self.base()
        self.done("BOOK-001", QUAL_TEST)  # the target is proven: only JRN-1 is at stake
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")
        self.inactive_citations_keep_the_error("JRN-001", "JRN-1")

    def test_PLAN_002_S4_r1_an_active_test_right_after_a_commented_one_still_counts(self):
        """The guard on ESC-640's fix: leaving comments out never takes the active test next to one, nor a title that
        holds `//` or `/*` itself."""
        title = "NFR-001 the day list answers within 800 ms"
        active_py = "    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        pass\n"
        cases = (
            ("after a // line", "apps/api/q.test.ts",
             f"// it('NFR-001 old wording', () => {{}})\nit('{title}', () => {{}})\n"),
            ("after a /* */ block", "apps/api/q.test.ts",
             f"/*\nit('NFR-001 old wording', () => {{}})\n*/\nit('{title}', () => {{}})\n"),
            ("on the line a /* */ comment ends", "apps/api/q.test.ts", f"/* old */ it('{title}', () => {{}})\n"),
            ("a title holding // and /*", "apps/api/q.test.ts",
             "it('NFR-001 https://shop.example/day answers within 800 ms, /* not a comment */', () => {})\n"),
            ("after a # line", "tests/test_q.py",
             "import unittest\n\n\nclass T(unittest.TestCase):\n"
             "    # def test_NFR_001_old_wording(self):\n    #     pass\n" + active_py),
            ("after a test that raises SkipTest", "tests/test_q.py",
             "import unittest\n\n\nclass T(unittest.TestCase):\n"
             "    def test_NFR_001_old_wording(self):\n        raise unittest.SkipTest('later')\n\n" + active_py),
        )
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for case, rel, body in cases:
            with self.subTest(case):
                self.write(rel, body)
                try:
                    out = self.doctor()
                    self.no_error_naming(out, "QUAL-1")
                    self.healthy(out)
                finally:
                    (self.root / rel).unlink()

    def test_PLAN_002_S5_r1_a_pull_request_deleting_every_story_keeps_jrn_1_from_the_trunks_copy(self):
        """Breaker round 1 (ESC-642): a pull request that deleted every backlog/stories/*.md left the doctor with no
        planned story, so it stopped before JRN-1 and the trunk's done BOOK-001, serving JRN-001 with no test citing
        it, passed. The base's judge (HARN-029) is built as test_doctor_prd.py's PLAN_001_S4_b7 builds it."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_"))}
        env.pop("CI", None)

        def git(*args: str) -> None:
            out = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, f"git {' '.join(args)}: {out.stderr}")

        self.base()
        self.done("BOOK-001", QUAL_TEST)  # no test walks JRN-001
        self.error_naming(self.doctor(), "JRN-001", "JRN-1")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("checkout", "-qb", "feature")
        for story in (self.root / "backlog/stories").glob("*.md"):
            story.unlink()
        self.commit("docs: drop the backlog\n\nNo-story: docs")
        git("checkout", "-q", "--detach", "main")
        git("merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        judge = self.root / ".git/keelokit-judge"
        judge.mkdir()
        archive = subprocess.run(["git", "archive", "refs/remotes/origin/main:.keelokit/bin"], cwd=self.root,
                                 capture_output=True, check=True, env=env).stdout
        subprocess.run(["tar", "-x", "-C", str(judge)], input=archive, check=True)
        pr = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main", "CI": "true"}
        run = subprocess.run(["python3", ".git/keelokit-judge/doctor.py", "--ci"], cwd=self.root, env={**env, **pr},
                             capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", run.stdout + run.stderr)
        self.error_naming(run.stdout, "JRN-001", "JRN-1")
        self.assertEqual(run.returncode, 1, run.stdout)

    def test_PLAN_002_S2_r1_a_malformed_target_id_is_an_error_naming_it(self):
        """Breaker round 1 (ESC-643): a target line whose id was malformed was never read, so it passed silently; as
        PRD-1 does for its ids, it is an error naming the token."""
        self.base()
        for token in ("[NFR-04]", "[NFR-0001]", "[nfr-001]", "[NFR_004]"):
            with self.subTest(token):
                self.constraints(old=NFR_3, new=NFR_3 + f"- {token} [MUST] The list answers within 800 ms "
                                                        "— check: test (S1)\n")
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, token.strip("[]"))

    def test_PLAN_002_S2_r1_a_target_in_another_list_spelling_is_never_silent(self):
        """Breaker round 1 (ESC-643): `**[NFR-004]**`, `1. [NFR-004]` and `+ [NFR-004]` were never read, so a target
        with no level, number or check passed. The doctor may read it as a target (its checks then fail) or report its
        spelling: either way an error names it."""
        self.base()
        for line in ("- **[NFR-004]** The list is quick\n", "1. [NFR-004] The list is quick\n",
                     "+ [NFR-004] The list is quick\n"):
            with self.subTest(line.strip()):
                self.constraints(old=NFR_3, new=NFR_3 + line)
                self.error_naming(self.doctor(), "NFR-004")

    def test_PLAN_002_S2_r1_the_check_is_the_last_check_on_the_line(self):
        """Breaker round 1 (ESC-644): the first `check:` on the line was read, so `check:` in the target's own words
        broke a valid target and an earlier `check: test` hid the declared `— check: hope`."""
        self.base()
        self.constraints(old=NFR_3, new=NFR_3 + "- [NFR-005] [MUST] The uptime check: 99.9% a month — check: monitor\n")
        out = self.doctor()
        self.no_error_naming(out, "NFR-005")
        self.healthy(out)
        self.constraints(old=NFR_3, new=NFR_3 + "- [NFR-006] [MUST] Answers in 800 ms — check: test someday "
                                                "— check: hope\n")
        self.error_naming(self.doctor(), "NFR-006")

    # ── Breaker round 2 ──

    def test_PLAN_002_S4_r2_a_slash_star_in_a_regex_or_jsx_text_keeps_the_titles_after_it(self):
        """Breaker round 2 (ESC-645): leaving JS comments out (ESC-640) read `/*` in a regex literal or in JSX text as
        the start of a block comment, so every title after it was lost: TRACE-1, QUAL-1 and JRN-1 failed on a valid
        test file (the doctor before round 1 read it healthy). The round-1 tests keep commented-out tests out."""
        titles = "it('BOOK-001.S1 works', () => {})\n" + QUAL_TEST + JRN_TEST
        cases = (
            ("a trim regex", "apps/api/book-001.test.ts",
             "const trim = (s: string) => s.replace(/\\/*$/, '')\n" + titles),
            ("a character class", "apps/api/book-001.test.ts", "const splitter = /[/*]/\n" + titles),
            ("JSX text", "apps/web/book-001.test.tsx", "const view = <p>Upload src/*.ts files</p>\n" + titles),
        )
        self.base()
        self.done("BOOK-001", QUAL_TEST + JRN_TEST)
        self.healthy(self.doctor())
        for case, rel, body in cases:
            with self.subTest(case):
                self.write("apps/api/book-001.test.ts", "")
                self.write(rel, body)
                try:
                    out = self.doctor()
                    for rule in ("TRACE-1", "QUAL-1", "JRN-1"):
                        self.no_error_naming(out, rule)
                    self.healthy(out)
                finally:
                    (self.root / rel).unlink()

    def test_PLAN_002_S2_r2_a_target_inside_a_fenced_block_is_an_example_not_a_definition(self):
        """Breaker round 2 (ESC-646): as the PRD's (ESC-624), a fenced code block in constraints.md holds examples: a
        copy of NFR-001 there made the real one "defined twice", and a malformed example there was an error."""
        self.base()
        for mark in ("```", "~~~"):
            with self.subTest(mark):
                example = (f"Write each target like this:\n{mark}markdown\n" + NFR_1 +
                           "- [NFR-009] An example with no level, no number and no check\n"
                           f"- [NFR-04] [MUST] A malformed id within 800 ms — check: test\n{mark}\n")
                self.constraints(old="## Quality targets\n", new="## Quality targets\n" + example)
                out = self.doctor()
                for nid in ("NFR-001", "NFR-009", "NFR-04"):
                    self.no_error_naming(out, nid)
                self.healthy(out)
                self.backlog(BOOK_002='["NFR-009"]')  # an id only an example holds is not defined
                self.error_naming(self.doctor(), "NFR-009")
                self.backlog()

    def test_PLAN_002_S2_r2_check_in_any_case_is_read_as_check(self):
        """Breaker round 2 (ESC-647): `Check: test` or `CHECK: Monitor` was no check, so a well formed target was an
        error; in any case it is read as `check:`, and a tested one still needs its test (QUAL-1)."""
        self.base()
        self.constraints(text=CONSTRAINTS.replace("— check: test", "— Check: test")
                         .replace("— check: monitor", "— CHECK: Monitor"))
        out = self.doctor()
        self.no_error_naming(out, "NFR-001")
        self.no_error_naming(out, "NFR-002")
        self.healthy(out)
        self.done("BOOK-001", JRN_TEST)
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    # ── Breaker round 3 ──

    def active_citations_count(self, cases: tuple[tuple[str, str, str], ...]) -> None:
        """Each file in `cases` holds an active test citing NFR-001 (BOOK-001 done, the journey walked): healthy."""
        for case, rel, body in cases:
            with self.subTest(case):
                self.write(rel, body)
                try:
                    out = self.doctor()
                    self.no_error_naming(out, "QUAL-1")
                    self.healthy(out)
                finally:
                    (self.root / rel).unlink()

    def test_PLAN_002_S4_r3_an_odd_backtick_in_a_regex_or_a_bom_changes_nothing(self):
        """Breaker round 3 (ESC-648): a regex literal with an odd number of backticks (`/`([^`]+)`/`, `/^```/m`) made
        the reader take the rest of the file for a template literal, so a line-start `// it('NFR-001 …')` after it
        counted; a BOM before a line-start `//` hid the comment too. An active title after such a regex still counts."""
        commented = "// it('NFR-001 renders 1000 lines within 50 ms', () => {})\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("after /`([^`]+)`/", "apps/web/md.test.ts",
             "it('renders inline code', () => {\n  expect(render('a `b` c')).toMatch(/`([^`]+)`/)\n})\n" + commented),
            ("after /^```/m", "apps/web/md.test.ts", "it('renders a fence', () => {\n  expect(md).toMatch(/^```/m)\n})\n"
                                                     + commented),
            ("after a BOM", "apps/web/md.test.ts", "﻿" + commented + "it('something else', () => {})\n"),
        ])
        self.active_citations_count((
            ("a template title after /^```ts$/m", "apps/web/md.test.ts",
             "expect(md).toMatch(/^```ts$/m)\n"
             "it(`NFR-001 fetches https://api.example.com within 800 ms`, () => {})\n"),
            ("a title after /`([^`]+)`/", "apps/web/md.test.ts",
             "expect(render('a `b` c')).toMatch(/`([^`]+)`/)\nit('NFR-001 renders 1000 lines within 50 ms', () => {})\n"),
            ("a title after a BOM", "apps/web/md.test.ts",
             "﻿it('NFR-001 renders 1000 lines within 50 ms', () => {})\n"),
        ))

    def test_PLAN_002_S4_r3_a_python_test_skipped_by_setup_the_module_or_a_bare_skip_proves_nothing(self):
        """Breaker round 3 (ESC-910): a test skipped by `setUp` calling `self.skipTest(…)`, by `setUpClass` raising
        SkipTest, by a module-level `raise unittest.SkipTest(…)` or `pytest.skip(…, allow_module_level=True)`, or by a
        bare `skip(…)` from pytest as its first statement counted as active. A test raising an error class that is not
        SkipTest, or a class whose setUp does other work, still counts."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        unit = "import unittest\n\n\nclass T(unittest.TestCase):\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("setUp calls self.skipTest", "tests/test_q.py",
             unit + "    def setUp(self):\n        self.skipTest('later')\n\n"
                    f"    def {name}(self):\n        pass\n"),
            ("setUpClass raises SkipTest", "tests/test_q.py",
             unit + "    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('needs a database')\n\n"
                    f"    def {name}(self):\n        pass\n"),
            ("module-level raise unittest.SkipTest", "tests/test_q.py",
             f"import unittest\n\nraise unittest.SkipTest('not yet')\n\n\ndef {name}():\n    pass\n"),
            ("module-level pytest.skip", "tests/test_q.py",
             f"import pytest\n\npytest.skip('not yet', allow_module_level=True)\n\n\ndef {name}():\n    pass\n"),
            ("a bare skip() from pytest", "tests/test_q.py",
             f"from pytest import skip\n\n\ndef {name}():\n    skip('later')\n"),
        ])
        self.active_citations_count((
            ("raises SkipTestError, no SkipTest", "tests/test_q.py",
             f"class SkipTestError(Exception):\n    pass\n\n\ndef {name}():\n    raise SkipTestError('x')\n"),
            ("a setUp that does other work", "tests/test_q.py",
             unit + "    def setUp(self):\n        self.rows = []\n\n"
                    f"    def {name}(self):\n        self.assertEqual(self.rows, [])\n"),
        ))

    def test_PLAN_002_S2_r3_an_id_with_a_space_or_an_en_dash_is_a_malformed_id(self):
        """Breaker round 3 (ESC-649): `[NFR 003]` and `[NFR–003]` (an en dash) under Quality targets were never read."""
        self.base()
        for token in ("[NFR 004]", "[NFR–004]"):
            with self.subTest(token):
                self.constraints(old=NFR_3, new=NFR_3 + f"- {token} [SHOULD] Every form answers within 2 s "
                                                        "— check: review (S2)\n")
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, token.strip("[]"))

    def test_PLAN_002_S2_r3_a_subsection_keeps_the_quality_targets_section(self):
        """Breaker round 3 (ESC-649): a `###` heading inside Quality targets ended the section, so a malformed id
        under it passed silently. A target there is still read (a story may list it) and checked."""
        self.base()
        sub = "### Accessibility\n"
        self.constraints(old=NFR_3, new=NFR_3 + sub + "- [NFR-04] [SHOULD] Every form answers within 2 s "
                                                      "— check: review (S2)\n")
        self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-04")
        self.constraints(old=NFR_3, new=NFR_3 + sub + "- [NFR-004] [SHOULD] Every form answers within 2 s (S2)\n")
        self.error_naming(self.doctor(), "NFR-004")
        self.constraints(old=NFR_3, new=NFR_3 + sub + "- [NFR-004] [SHOULD] Every form answers within 2 s "
                                                      "— check: review (S2)\n")
        self.backlog(BOOK_002='["NFR-004"]')
        self.healthy(self.doctor())

    def test_PLAN_002_S2_r3_an_unclosed_fence_hides_nothing(self):
        """Breaker round 3 (ESC-911): a ``` fence never closed made the rest of constraints.md an example, so the targets
        after it were neither read nor checked."""
        self.base()
        fence = "```\n"
        for case, line, nid in (
                ("a target with no number", "- [NFR-004] [MUST] Pages load fast — check: test (S1)\n", "NFR-004"),
                ("a malformed id", "- [NFR-04] [MUST] Pages load within 2 s — check: test (S1)\n", "NFR-04")):
            with self.subTest(case):
                self.constraints(old=NFR_3, new=NFR_3 + fence + line)
                self.error_naming(self.doctor(), nid)
        with self.subTest("a well formed target is still defined"):
            self.constraints(old=NFR_3, new=NFR_3 + fence + "- [NFR-005] [MUST] Pages load within 2 s "
                                                            "— check: review (S1)\n")
            self.backlog(BOOK_002='["NFR-005"]')
            self.no_error_naming(self.doctor(), "NFR-005")

    def test_PLAN_002_S2_r3_a_source_note_with_several_scenarios_is_no_number(self):
        """Breaker round 3 (ESC-912): the number rule left out `(S1)` but not `(S1, S2)`, so `Pages load fast (S1, S2)`
        passed as a target with a number."""
        self.base()
        self.constraints(old=NFR_3, new=NFR_3 + "- [NFR-004] [MUST] Pages load fast (S1, S2) — check: test\n")
        self.error_naming(self.doctor(), "NFR-004")
        self.constraints(old=NFR_3, new=NFR_3 + "- [NFR-004] [MUST] Pages load within 2 s (S1, S2) — check: test\n")
        self.no_error_naming(self.doctor(), "NFR-004")

    # ── Breaker round 4 ──

    def test_PLAN_002_S2_r4_a_level_first_target_is_read_as_a_target(self):
        """Breaker round 4 (ESC-913): `- [MUST] [NFR-001] …`, the level first as constraints.md's other sections write
        it, was never read: the tested target vanished with no error. Either order of id and level is a target."""
        level_first = "- [MUST] [NFR-001] The day's bookings list answers within 800 ms at p95 — check: test (S1)\n"
        self.base()
        self.constraints(old=NFR_1, new=level_first)
        out = self.doctor()  # BOOK-001 lists NFR-001: it is defined
        self.no_error_naming(out, "NFR-001")
        self.healthy(out)
        self.backlog(BOOK_001=None)
        out = self.doctor()  # a tested target no story lists: the warning
        self.assertTrue([w for w in warnings_in(out) if "NFR-001" in w], out)
        self.healthy(out)
        self.constraints(old=NFR_3, new="- [SHOULD] [NFR-003] Every screen can be read with a screen reader "
                                        "— check: review (S2)\n")
        self.error_naming(self.doctor(), "NFR-003")  # checked as any target: no number
        self.constraints(old=NFR_1, new=level_first)
        self.backlog()
        self.done("BOOK-001", JRN_TEST)
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")  # its check is a test

    def test_PLAN_002_S2_r4_targets_written_as_a_table_are_an_error(self):
        """Breaker round 4 (ESC-914): targets written as a table under Quality targets were never read, so a target
        with no number passed. The error names the id and says to write targets as list items."""
        self.base()
        self.backlog(BOOK_001=None)
        self.constraints(old=NFR_1 + NFR_2 + NFR_3,
                         new="| Id | Level | Target | Check |\n|---|---|---|---|\n"
                             "| NFR-001 | MUST | The list answers fast | test |\n"
                             "| [NFR-002] | MUST | Back soon | monitor |\n")
        out = self.doctor()
        line = self.error_naming(out, "NFR-001")
        self.assertIn("list item", line.lower(), out)

    def test_PLAN_002_S2_r4_an_id_token_is_no_number(self):
        """Breaker round 4 (ESC-915): the digits of an id in the target's text (`[GAP-003]`, `NFR-001`, `SC-001`, …)
        passed the number rule."""
        self.write("docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n"
                                           "|---|---|---|---|---|---|\n"
                                           "| GAP-003 | constraints.md | restore time | founder | how fast? | no |\n")
        self.base()
        for token in ("[GAP-003]", "as NFR-001 says", "for SC-001", "INV-001 holds", "on JRN-001", "MET-001"):
            with self.subTest(token):
                self.constraints(old=NFR_2, new=f"- [NFR-002] [MUST] Service is back quickly after an outage {token} "
                                                "— check: monitor (S1)\n")
                self.error_naming(self.doctor(), "NFR-002")
        self.constraints(old=NFR_2, new="- [NFR-002] [MUST] Service is back within 4 h after an outage [GAP-003] "
                                        "— check: monitor (S1)\n")
        self.no_error_naming(self.doctor(), "NFR-002")

    def test_PLAN_002_S4_r4_a_python_test_xfailed_or_skipped_by_pytest_setup_proves_nothing(self):
        """Breaker round 4 (ESC-916): `pytest.xfail(…)` as the first statement, a class whose `setup_method` or
        `setup_class` starts with `pytest.skip(…)`, a module whose `setup_module()` starts with `pytest.skip(…)` or
        whose `setUpModule()` raises SkipTest, and an annotated `pytestmark: list = [pytest.mark.skip]` counted as
        active. The skip and xfail decorators still make a test inactive."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("pytest.xfail first", "tests/test_q.py", f"import pytest\n\n\ndef {name}():\n    pytest.xfail('not yet')\n"),
            ("setup_method starts with pytest.skip", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    def setup_method(self):\n        pytest.skip('later')\n\n"
             f"    def {name}(self):\n        assert True\n"),
            ("setup_class starts with pytest.skip", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    @classmethod\n    def setup_class(cls):\n"
             f"        pytest.skip('later')\n\n    def {name}(self):\n        assert True\n"),
            ("setup_module starts with pytest.skip", "tests/test_q.py",
             f"import pytest\n\n\ndef setup_module():\n    pytest.skip('later')\n\n\ndef {name}():\n    assert True\n"),
            ("setUpModule raises SkipTest", "tests/test_q.py",
             "import unittest\n\n\ndef setUpModule():\n    raise unittest.SkipTest('later')\n\n\n"
             f"class T(unittest.TestCase):\n    def {name}(self):\n        pass\n"),
            ("annotated pytestmark", "tests/test_q.py",
             f"import pytest\n\npytestmark: list = [pytest.mark.skip(reason='later')]\n\n\ndef {name}():\n    pass\n"),
            ("@pytest.mark.skip", "tests/test_q.py",
             f"import pytest\n\n\n@pytest.mark.skip(reason='later')\ndef {name}():\n    pass\n"),
            ("@pytest.mark.xfail", "tests/test_q.py", f"import pytest\n\n\n@pytest.mark.xfail\ndef {name}():\n    pass\n"),
            ("@unittest.skip", "tests/test_q.py",
             f"import unittest\n\n\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n"
             f"    def {name}(self):\n        pass\n"),
        ])

    def test_PLAN_002_S4_r4_a_parametrized_test_naming_skip_or_xfail_in_its_cases_is_active(self):
        """Breaker round 4 (ESC-916): a decorator that only mentions skip or xfail made the test inactive, so a
        parametrized test with one xfail case, or with "skip" among its values, got a false QUAL-1 error."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.active_citations_count((
            ("one case marked xfail", "tests/test_q.py",
             "import pytest\n\n\n"
             "@pytest.mark.parametrize(\"people\", [10, 50, pytest.param(500, marks=pytest.mark.xfail)])\n"
             "def test_NFR_001_the_day_list_answers_within_800_ms(people):\n    assert people\n"),
            ("\"skip\" among the values", "tests/test_q.py",
             "import pytest\n\n\n@pytest.mark.parametrize(\"op\", [\"skip\", \"limit\"])\n"
             "def test_NFR_001_the_day_list_pages_within_800_ms(op):\n    assert op\n"),
        ))

    # ── Breaker round 5 ──

    def test_PLAN_002_S4_r5_a_class_skipped_by_its_pytestmark_or_by_setup_after_super_proves_nothing(self):
        """Breaker round 5 (ESC-917): a pytest class skipped by a class-level `pytestmark` (plain or in a list), and a
        unittest class whose `setUp` calls `super().setUp()` before `self.skipTest(…)`, read as active, so QUAL-1 and
        JRN-1 passed on tests that never run. A class `pytestmark` that is no skip leaves its tests active."""
        tests = ("    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        assert True\n\n"
                 "    def test_JRN_001_a_client_books_a_slot_and_gets_the_reminder(self):\n        assert True\n")
        cases = (
            ("class pytestmark", "import pytest\n\n\nclass TestBooking:\n"
                                 "    pytestmark = pytest.mark.skip(reason='flaky')\n\n" + tests),
            ("class pytestmark in a list", "import pytest\n\n\nclass TestBooking:\n"
                                           "    pytestmark = [pytest.mark.skip(reason='flaky')]\n\n" + tests),
            ("setUp: super().setUp() then self.skipTest", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                                          "    def setUp(self):\n        super().setUp()\n"
                                                          "        self.skipTest('later')\n\n" + tests),
        )
        self.base()
        self.done("BOOK-001")
        for case, body in cases:
            with self.subTest(case):
                self.write("tests/test_book.py", body)
                try:
                    code, out = self.ci()
                    self.error_naming(out, "NFR-001", "QUAL-1")
                    self.error_naming(out, "JRN-001", "JRN-1")
                    self.assertEqual(code, 1, out)
                finally:
                    (self.root / "tests/test_book.py").unlink()
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST)
        self.active_citations_count((
            ("a class pytestmark that is no skip", "tests/test_book.py",
             "import pytest\n\n\nclass TestBooking:\n    pytestmark = pytest.mark.slow\n\n"
             "    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        assert True\n"),
            ("a setUp that calls super().setUp() and no skip", "tests/test_book.py",
             "import unittest\n\n\nclass T(unittest.TestCase):\n    def setUp(self):\n        super().setUp()\n"
             "        self.rows = []\n\n"
             "    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        self.assertEqual(self.rows, [])\n"),
        ))

    def test_PLAN_002_S2_r5_a_line_with_an_nfr_token_not_read_as_a_target_is_an_error(self):
        """Breaker round 5 (ESC-918): under Quality targets a line holding an NFR id in any other shape than a target
        (no bullet, a task box, a heading, the level before the id with a colon, a malformed id with no bullet) passed
        silently. Each is an error naming the token and saying to write a list item in the format. A blank line keeps
        each apart from the target above it: an unindented line right after a target continues it (ESC-835)."""
        self.base()
        for token, line in (
                ("NFR-004", "[NFR-004] [MUST] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-004", "- [ ] [NFR-004] [MUST] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-004", "### [NFR-004] The list answers within 800 ms\n"),
                ("NFR-004", "- MUST: [NFR-004] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-04", "[NFR-04] The list is quick\n")):
            with self.subTest(line.strip()):
                self.constraints(old=NFR_3, new=NFR_3 + "\n" + line)
                out = self.doctor()
                hit = self.error_naming(out, token)
                self.assertIn("list item", hit.lower(), out)

    def test_PLAN_002_S4_r5_a_slash_star_that_does_not_close_its_line_hides_no_title(self):
        """Breaker round 5 (ESC-919): a template literal holding a line that starts with `/*` (an ignore-file
        fixture), then a later `'src/**/*.ts'` glob, read as one block comment, so every title between them was lost
        (false TRACE-1, QUAL-1 and JRN-1). A block hides titles only when its `*/` ends its line; a line-start
        `/* it(…) */` and a block over lines still hide theirs."""
        titles = "it('BOOK-001.S1 works', () => {})\n" + QUAL_TEST + JRN_TEST
        fixture = ("import { writeFileSync } from 'node:fs'\n\n"
                   "beforeEach(() => {\n  writeFileSync('.gitignore', `\n/*\n!/src\n`)\n})\n\n" + titles +
                   "it('lints only sources', () => { expect(lint('src/**/*.ts')).toEqual([]) })\n")
        self.base()
        self.done("BOOK-001", QUAL_TEST + JRN_TEST)
        self.write("apps/api/book-001.test.ts", "")
        self.write("apps/api/q.test.ts", fixture)
        out = self.doctor()
        for rule in ("TRACE-1", "QUAL-1", "JRN-1"):
            self.no_error_naming(out, rule)
        self.healthy(out)
        (self.root / "apps/api/q.test.ts").unlink()
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST)
        call = "it('NFR-001 the day list answers within 800 ms', () => {})"
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("a line-start /* it(...) */", "apps/api/q.test.ts", f"/* {call} */\n"),
            ("a block over lines", "apps/api/q.test.ts", f"/*\n{call}\n*/\n"),
        ])

    # ── Breaker round 6 ──

    def test_PLAN_002_S4_r6_a_skip_or_xfail_after_the_first_statement_proves_nothing(self):
        """Breaker round 6 (ESC-828): an unconditional `pytest.xfail(…)`, `pytest.skip(…)`, `self.skipTest(…)` or a
        `skip(…)` imported from pytest was read only as a test's first statement, so a test that arranges data and
        then skips proved its target. A skip at any top-level statement makes the test inactive; a skip inside an
        `if` or a `try` keeps it active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        unit = "import unittest\n\n\nclass T(unittest.TestCase):\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("pytest.xfail after arranging", "tests/test_q.py",
             f"import pytest\n\n\ndef {name}(client):\n    client.seed(10_000)\n    pytest.xfail('perf env not ready')\n"),
            ("pytest.skip after arranging", "tests/test_q.py",
             f"import pytest\n\n\ndef {name}(client):\n    client.seed(10_000)\n    pytest.skip('perf env not ready')\n"
             "    assert client.day_list().p95_ms < 800\n"),
            ("self.skipTest after arranging", "tests/test_q.py",
             unit + f"    def {name}(self):\n        rows = list(range(10))\n        self.skipTest('later')\n"
                    "        self.assertEqual(len(rows), 10)\n"),
            ("xfail imported from pytest, after arranging", "tests/test_q.py",
             f"from pytest import xfail\n\n\ndef {name}(client):\n    client.seed(10_000)\n    xfail('not yet')\n"),
        ])
        self.active_citations_count((
            ("pytest.skip inside an if", "tests/test_q.py",
             f"import os\n\nimport pytest\n\n\ndef {name}(client):\n    client.seed(10_000)\n"
             "    if not os.environ.get('PERF'):\n        pytest.skip('set PERF')\n"
             "    assert client.day_list().p95_ms < 800\n"),
            ("self.skipTest inside a try", "tests/test_q.py",
             unit + f"    def {name}(self):\n        rows = list(range(10))\n        try:\n"
                    "            import numpy  # noqa: F401\n        except ImportError:\n"
                    "            self.skipTest('needs numpy')\n        self.assertEqual(len(rows), 10)\n"),
        ))

    def test_PLAN_002_S4_r6_a_test_skipped_by_async_setup_or_an_autouse_fixture_proves_nothing(self):
        """Breaker round 6 (ESC-829): an `IsolatedAsyncioTestCase` whose `asyncSetUp` calls `self.skipTest(…)`, and a
        pytest fixture declared `autouse=True` that skips at its top level, left the tests they cover active. Both are
        setup hooks: an autouse fixture in a class covers that class, one at module level covers the module. A
        fixture that is not autouse, one in another class, or one that skips inside an `if` leaves the test active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("asyncSetUp calls self.skipTest", "tests/test_q.py",
             "import unittest\n\n\nclass T(unittest.IsolatedAsyncioTestCase):\n    async def asyncSetUp(self):\n"
             f"        self.skipTest('needs the seeded db')\n\n    async def {name}(self):\n        pass\n"),
            ("an autouse fixture in the class skips", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    @pytest.fixture(autouse=True)\n    def _needs_db(self):\n"
             f"        pytest.skip('needs the seeded db')\n\n    def {name}(self):\n        assert True\n"),
            ("an autouse fixture in the module skips", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture(autouse=True)\ndef _needs_db():\n    pytest.skip('needs the seeded db')\n"
             f"\n\ndef {name}():\n    assert True\n"),
        ])
        self.active_citations_count((
            ("a skipping fixture that is not autouse", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture\ndef legacy_db():\n    pytest.skip('legacy only')\n\n\n"
             f"def {name}():\n    assert True\n"),
            ("an autouse fixture in another class", "tests/test_q.py",
             "import pytest\n\n\nclass TestLegacy:\n    @pytest.fixture(autouse=True)\n    def _legacy(self):\n"
             "        pytest.skip('legacy only')\n\n    def test_old_export(self):\n        assert True\n\n\n"
             f"class TestList:\n    def {name}(self):\n        assert True\n"),
            ("an autouse fixture that skips inside an if", "tests/test_q.py",
             "import os\n\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef _needs_db():\n"
             "    if not os.environ.get('DB'):\n        pytest.skip('set DB')\n\n\n"
             f"def {name}():\n    assert True\n"),
        ))

    def test_PLAN_002_S4_r6_a_skip_method_on_another_object_is_no_skip(self):
        """Breaker round 6 (ESC-830): any call named `skip` or `xfail` read as a skip, so `self.player.skip()` in
        `setUp` or `cursor.skip(5)` in a test body made a running test inactive: a false QUAL-1 error. Only
        `pytest.skip`/`pytest.xfail`, `self.skipTest`, the `unittest.skip*` decorators and names imported from pytest
        or unittest are skips, in test bodies and setup hooks alike."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        player = "class Player:\n    def __init__(self, songs):\n        self.songs, self.current = songs, songs[0]\n\n" \
                 "    def skip(self):\n        self.current = self.songs[1]\n\n\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.active_citations_count((
            ("self.player.skip() in setUp", "tests/test_q.py",
             "import unittest\n\n\n" + player + "class T(unittest.TestCase):\n    def setUp(self):\n"
             "        self.player = Player(['a', 'b'])\n        self.player.skip()\n\n"
             f"    def {name}(self):\n        self.assertEqual(self.player.current, 'b')\n"),
            ("cursor.skip(5) as a test's first statement", "tests/test_q.py",
             f"def {name}(cursor):\n    cursor.skip(5)\n    assert cursor.next() is not None\n"),
            ("self.player.skip() later in a test body", "tests/test_q.py",
             "import unittest\n\n\n" + player + "class T(unittest.TestCase):\n"
             f"    def {name}(self):\n        self.player = Player(['a', 'b'])\n        self.player.skip()\n"
             "        self.assertEqual(self.player.current, 'b')\n"),
            ("job.xfail() in setup_method", "tests/test_q.py",
             "class TestList:\n    def setup_method(self):\n        self.job = make_job()\n        self.job.xfail()\n\n"
             f"    def {name}(self):\n        assert self.job.state == 'failed'\n"),
            ("reader.skip(1) in setup_module", "tests/test_q.py",
             "import csv\n\nreader = csv.reader(open('days.csv'))\n\n\ndef setup_module():\n    reader.skip(1)\n\n\n"
             f"def {name}():\n    assert reader\n"),
        ))

    def test_PLAN_002_S2_r6_a_wrapped_target_is_one_target_and_a_sub_bullet_is_a_note(self):
        """Breaker round 6 (ESC-831): under Quality targets a target wrapped onto an indented second line lost its
        `— check: test (S1)` (a false "needs check" error), and an indented sub-bullet naming the id was read as a
        malformed target. A target's indented continuation lines belong to it; an indented sub-bullet under a target is
        a note whose ids are references, never definitions or malformed-id errors, unless it starts with an NFR id:
        then it is a target (ESC-698)."""
        wrapped = ("- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 with 50 people\n"
                   "  using it at once — check: test (S1)\n")
        self.base()
        with self.subTest("a wrapped target is valid"):
            self.constraints(old=NFR_1, new=wrapped)
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)
        with self.subTest("the wrapped target's check is read: QUAL-1 needs its test"):
            self.constraints(old=NFR_1, new=wrapped)
            self.done("BOOK-001", JRN_TEST)
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST + QUAL_TEST)
            self.healthy(self.doctor())
        with self.subTest("a wrapped target with no check is still an error"):
            self.constraints(old=NFR_2, new="- [NFR-002] [MUST] At most 24 h of data can be lost,\n"
                                            "  and service is back within 4 h (S1)\n")
            self.error_naming(self.doctor(), "NFR-002")
        for case, note in (
                ("a sub-bullet citing the defined id", "  - Measured on 10k seeded bookings, as NFR-001 says\n"),
                ("a deeper sub-bullet citing it in brackets", "    - See [NFR-001] for the seeded volume\n"),
                ("a sub-bullet with a malformed id", "  - Its old id was [NFR-01]; see also NFR-002\n")):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=NFR_1 + note)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.no_error_naming(out, "NFR-01")
                self.no_error_naming(out, CONSTRAINTS_PATH)
                self.healthy(out)

    # ── Breaker round 7 ──

    def test_PLAN_002_S2_r7_targets_grouped_under_a_category_bullet_are_targets(self):
        """Breaker round 7 (ESC-832): targets nested under a plain category bullet (`- Performance`) were read as
        notes, so they were neither defined nor checked: a story listing one got "not defined", and one with no
        number, check or level passed. A sub-bullet is a note only when its parent is a target; under a category
        bullet a nested `[NFR-nnn]` item is a target, defined, checked and reported like a top-level one."""
        head = CONSTRAINTS.split("## Quality targets\n")[0] + "## Quality targets\n"

        def grouped(t1: str = NFR_1, t2: str = NFR_2, t3: str = NFR_3) -> str:
            return head + "- Performance\n  " + t1 + "- Operations\n  " + t2 + "- Accessibility\n  " + t3

        self.base()
        with self.subTest("well formed grouped targets are defined"):
            self.constraints(text=grouped())
            out = self.doctor()  # BOOK-001 lists NFR-001
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)
        with self.subTest("a grouped tested target no story lists is the warning"):
            self.constraints(text=grouped())
            self.backlog(BOOK_001=None)
            out = self.doctor()
            self.assertTrue([w for w in warnings_in(out) if "NFR-001" in w], out)
            self.backlog()
        for case, nid, text in (
                ("no number", "NFR-001", grouped(t1="- [NFR-001] [MUST] The day's bookings list answers fast "
                                                   "— check: test (S1)\n")),
                ("no check", "NFR-002", grouped(t2="- [NFR-002] [MUST] At most 24 h of data can be lost (S1)\n")),
                ("no level", "NFR-003", grouped(t3="- [NFR-003] Every screen meets WCAG 2.1 AA — check: review (S2)\n")),
                ("a malformed id", "NFR-04", grouped(t3=NFR_3 + "  - [NFR-04] [SHOULD] Every form answers within 2 s "
                                                                "— check: review (S2)\n"))):
            with self.subTest(case):
                self.constraints(text=text)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, nid)
        with self.subTest("a done story's grouped tested target needs its test (QUAL-1)"):
            self.constraints(text=grouped())
            self.done("BOOK-001", JRN_TEST)
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    def test_PLAN_002_S4_r7_a_python_test_file_saved_with_a_bom_keeps_its_titles(self):
        """Breaker round 7 (ESC-833): a Python test file saved with a UTF-8 BOM (unittest and pytest run it) gave no
        titles, so QUAL-1 and JRN-1 fired on tests that run. Python test files are read as utf-8-sig; a skipped test
        in such a file still proves nothing."""
        tests = ("    def test_NFR_001_the_day_list_answers_within_800_ms(self):\n        pass\n\n"
                 "    def test_JRN_001_a_client_books_a_slot_and_gets_the_reminder(self):\n        pass\n")
        unit = "import unittest\n\n\nclass T(unittest.TestCase):\n"
        path = self.root / "tests/test_q.py"
        self.base()
        self.done("BOOK-001")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("﻿" + unit + tests, encoding="utf-8")
        out = self.doctor()
        for rule in ("QUAL-1", "JRN-1"):
            self.no_error_naming(out, rule)
        self.healthy(out)
        path.write_text("﻿" + unit + "    @unittest.skip('slow')\n" + tests, encoding="utf-8")
        self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    def test_PLAN_002_S4_r7_a_skip_marker_saved_under_a_name_or_a_skipping_fixture_the_test_takes_proves_nothing(self):
        """Breaker round 7 (ESC-834): a skip marker saved under a name (`not_ready = pytest.mark.skip(…)`,
        `requires_db = pytest.mark.skipif(…)`, `later = unittest.skip(…)`, at module or class level) and used as a
        decorator read as active, and so did a test taking a fixture from the same file whose top level skips. A name
        bound to a mark that is no skip, a fixture that skips inside an `if`, and a fixture that does not skip leave
        the test active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("@not_ready = pytest.mark.skip", "tests/test_q.py",
             "import pytest\n\nnot_ready = pytest.mark.skip(reason='seed data not ready')\n\n\n"
             f"@not_ready\ndef {name}():\n    pass\n"),
            ("@requires_db = pytest.mark.skipif", "tests/test_q.py",
             "import os\n\nimport pytest\n\nrequires_db = pytest.mark.skipif(not os.environ.get('DB'), reason='DB')\n\n\n"
             f"@requires_db\ndef {name}():\n    pass\n"),
            ("@later = unittest.skip", "tests/test_q.py",
             "import unittest\n\nlater = unittest.skip('later')\n\n\nclass T(unittest.TestCase):\n"
             f"    @later\n    def {name}(self):\n        pass\n"),
            ("a class-level name bound to pytest.mark.skip", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    not_ready = pytest.mark.skip(reason='later')\n\n"
             f"    @not_ready\n    def {name}(self):\n        assert True\n"),
            ("a test taking a module fixture that skips", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture\ndef seeded_db():\n    pytest.skip('needs the seeded db')\n\n\n"
             f"def {name}(seeded_db):\n    assert seeded_db\n"),
            ("a method taking a class fixture that skips", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    @pytest.fixture\n    def seeded_db(self):\n"
             f"        pytest.skip('needs the seeded db')\n\n    def {name}(self, seeded_db):\n        assert seeded_db\n"),
        ])
        self.active_citations_count((
            ("a name bound to a mark that is no skip", "tests/test_q.py",
             f"import pytest\n\nslow = pytest.mark.slow\n\n\n@slow\ndef {name}():\n    assert True\n"),
            ("a fixture the test takes that skips inside an if", "tests/test_q.py",
             "import os\n\nimport pytest\n\n\n@pytest.fixture\ndef seeded_db():\n    if not os.environ.get('DB'):\n"
             f"        pytest.skip('set DB')\n    return object()\n\n\ndef {name}(seeded_db):\n    assert seeded_db\n"),
            ("a fixture the test takes that does not skip", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture\ndef seeded_db():\n    return object()\n\n\n"
             f"def {name}(seeded_db):\n    assert seeded_db\n"),
        ))

    def test_PLAN_002_S2_r7_an_unindented_line_after_a_target_continues_it(self):
        """Breaker round 7 (ESC-835): a target wrapped with its continuation not indented (CommonMark lazy
        continuation: it renders as one item) lost its `— check: test (S1)`, a false "needs check" error. A non-blank
        line right after a target line belongs to the target unless it is a list item, a heading, a fence or a table
        row."""
        lazy = ("- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 with 50 people\n"
                "using it at once — check: test (S1)\n")
        self.base()
        with self.subTest("a lazily wrapped target is valid"):
            self.constraints(old=NFR_1, new=lazy)
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)
        with self.subTest("a lazily wrapped target with no check is still an error"):
            self.constraints(old=NFR_2, new="- [NFR-002] [MUST] At most 24 h of data can be lost,\n"
                                            "and service is back within 4 h (S1)\n")
            self.error_naming(self.doctor(), "NFR-002")
        with self.subTest("a fence right after a target opens an example"):
            self.constraints(old=NFR_3, new=NFR_3 + "```\n- [NFR-009] An example with no level\n```\n")
            out = self.doctor()
            self.no_error_naming(out, "NFR-009")
            self.healthy(out)
        with self.subTest("a table row right after a target is still the table error"):
            self.constraints(old=NFR_3, new=NFR_3 + "| NFR-004 | MUST | The list answers fast | test |\n")
            hit = self.error_naming(self.doctor(), "NFR-004")
            self.assertIn("list item", hit.lower())
        with self.subTest("the lazily wrapped target's check is read: QUAL-1 needs its test"):
            self.constraints(old=NFR_1, new=lazy)
            self.done("BOOK-001", JRN_TEST)
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    def test_PLAN_002_S2_r7_a_bare_target_right_under_another_is_no_continuation(self):
        """The exception to ESC-835's lazy continuation: a line that starts with an NFR id (`[NFR-…` or `NFR-…`, bold
        or not) right under a target is not its wrapped text. It keeps round 5's error (ESC-918), so a bare target
        typed under another is never swallowed silently."""
        self.base()
        for token, line in (
                ("NFR-004", "[NFR-004] [MUST] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-004", "NFR-004 [MUST] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-004", "**[NFR-004]** [MUST] The list answers within 800 ms — check: test (S1)\n"),
                ("NFR-04", "[NFR-04] The list is quick\n")):
            with self.subTest(line.strip()):
                self.constraints(old=NFR_3, new=NFR_3 + line)
                out = self.doctor()
                hit = self.error_naming(out, token)
                self.assertIn("list item", hit.lower(), out)
                self.no_error_naming(out, "NFR-003")

    # ── Breaker round 8 ──

    def test_PLAN_002_S2_r8_a_target_may_name_several_checks_each_one_known(self):
        """Breaker round 8 (ESC-639): `— check: monitor, test` and the like were an error, so a target checked two ways
        had to drop one. A target may name several checks joined by `,`, `and`, `y`, `+` or `/`; each word must be
        test, monitor or review, else the usual error names the target."""
        self.base()
        for joined in ("monitor, test", "monitor and test", "review + test", "test / monitor", "monitor y test",
                       "monitor, review"):
            with self.subTest(joined):
                self.constraints(old="— check: test (S1)", new=f"— check: {joined} (S1)")
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for bad in ("monitor, hope", "load test", "test and someday"):
            with self.subTest(bad):
                self.constraints(old="— check: test (S1)", new=f"— check: {bad} (S1)")
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")

    def test_PLAN_002_S4_r8_a_target_whose_checks_include_test_needs_a_test(self):
        """Breaker round 8 (ESC-639): with several checks named, QUAL-1 needs a test when `test` is among them,
        whatever order the words are in; with no `test` among them it needs none."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for joined in ("monitor, test", "test and review", "review + test", "monitor / test", "monitor y test"):
            with self.subTest(joined):
                self.constraints(old="— check: test (S1)", new=f"— check: {joined} (S1)")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("monitor, review: no test needed"):
            self.constraints(old="— check: test (S1)", new="— check: monitor, review (S1)")
            out = self.doctor()
            self.no_error_naming(out, "QUAL-1")
            self.healthy(out)
        with self.subTest("a test citing it proves it"):
            self.constraints(old="— check: test (S1)", new="— check: monitor, test (S1)")
            self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST + QUAL_TEST)
            self.healthy(self.doctor())

    def test_PLAN_002_S2_r8_a_sub_bullet_starting_with_an_nfr_id_is_a_target(self):
        """Breaker round 8 (ESC-698): a sub-bullet under a target that starts with an NFR id was read as a note, so a
        target nested there with no number passed and a story could not list it. A sub-bullet that starts with an NFR
        id (after optional bold or brackets) is a target, even under another target: defined, checked and reported.
        Other sub-bullets under a target stay notes."""
        good = "  - [NFR-004] [MUST] The week list answers within 800 ms — check: test (S3)\n"
        self.base()
        for case, nested in (
                ("no number", "  - [NFR-004] [MUST] The week list answers fast — check: test (S3)\n"),
                ("no check", "  - [NFR-004] [MUST] The week list answers within 800 ms (S3)\n"),
                ("bold, no level", "  - **[NFR-004]** The week list answers within 800 ms — check: test (S3)\n"),
                ("no brackets, no level or check", "  - NFR-004 the week list answers within 800 ms\n"),
                ("deeper, no number", "    - [NFR-004] [SHOULD] The week list answers fast — check: review (S3)\n")):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=NFR_1 + nested)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-004")
        with self.subTest("the parent's id again is defined twice"):
            self.constraints(old=NFR_1, new=NFR_1 + "  - [NFR-001] [MUST] The week list answers within 800 ms "
                                                    "— check: test (S3)\n")
            self.error_naming(self.doctor(), "NFR-001")
        with self.subTest("a well formed nested target is defined"):
            self.constraints(old=NFR_1, new=NFR_1 + good)
            self.backlog(BOOK_002='["NFR-004"]')
            out = self.doctor()
            self.no_error_naming(out, "NFR-004")
            self.healthy(out)
        with self.subTest("a tested nested target no story lists is the warning"):
            self.constraints(old=NFR_1, new=NFR_1 + good)
            self.backlog()
            out = self.doctor()
            self.assertTrue([w for w in warnings_in(out) if "NFR-004" in w], out)
        with self.subTest("a sub-bullet citing the id later is still a note"):
            self.constraints(old=NFR_1, new=NFR_1 + "  - Measured on 10k seeded bookings, as NFR-001 says\n")
            self.healthy(self.doctor())

    def test_PLAN_002_S4_r8_a_skip_the_test_reaches_indirectly_proves_nothing(self):
        """Breaker round 8 (ESC-699): a test reaching a skip in the same file only indirectly read as active: a
        skipping fixture taken through `@pytest.mark.usefixtures(…)` or through another fixture, a skip mark added by
        `pytestmark.append(…)` or `pytestmark += […]` at module or class level, and a subclass of a unittest base
        decorated with `@unittest.skip` or whose setUp or setUpClass skips. A skip outside the file, or no skip on the
        way, leaves the test active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        gpu = "import pytest\n\n\n@pytest.fixture\ndef gpu():\n    pytest.skip('no gpu runner yet')\n\n\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("@pytest.mark.usefixtures naming a skipping fixture", "tests/test_q.py",
             gpu + f"@pytest.mark.usefixtures('gpu')\ndef {name}():\n    pass\n"),
            ("a fixture taking a skipping fixture", "tests/test_q.py",
             gpu + f"@pytest.fixture\ndef model(gpu):\n    return gpu\n\n\ndef {name}(model):\n    assert model\n"),
            ("module pytestmark.append(skip)", "tests/test_q.py",
             "import pytest\n\npytestmark = []\npytestmark.append(pytest.mark.skip(reason='later'))\n\n\n"
             f"def {name}():\n    pass\n"),
            ("module pytestmark += [skip]", "tests/test_q.py",
             "import pytest\n\npytestmark = [pytest.mark.slow]\npytestmark += [pytest.mark.skip(reason='later')]\n\n\n"
             f"def {name}():\n    pass\n"),
            ("class pytestmark.append(skip)", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    pytestmark = []\n"
             f"    pytestmark.append(pytest.mark.skip(reason='later'))\n\n    def {name}(self):\n        assert True\n"),
            ("class pytestmark += [skip]", "tests/test_q.py",
             "import pytest\n\n\nclass TestList:\n    pytestmark = [pytest.mark.slow]\n"
             f"    pytestmark += [pytest.mark.skip(reason='later')]\n\n    def {name}(self):\n        assert True\n"),
            ("a subclass of a base decorated @unittest.skip", "tests/test_q.py",
             "import unittest\n\n\n@unittest.skip('base class, run through subclasses')\n"
             "class ApiCase(unittest.TestCase):\n    pass\n\n\n"
             f"class TestDayList(ApiCase):\n    def {name}(self):\n        pass\n"),
            ("a subclass of a base whose setUp skips", "tests/test_q.py",
             "import unittest\n\n\nclass ApiCase(unittest.TestCase):\n    def setUp(self):\n"
             f"        self.skipTest('no db')\n\n\nclass TestDayList(ApiCase):\n    def {name}(self):\n        pass\n"),
            ("a subclass of a base whose setUpClass skips", "tests/test_q.py",
             "import unittest\n\n\nclass ApiCase(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
             "        raise unittest.SkipTest('no db')\n\n\n"
             f"class TestDayList(ApiCase):\n    def {name}(self):\n        pass\n"),
        ])
        self.active_citations_count((
            ("@pytest.mark.usefixtures naming a fixture that does not skip", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture\ndef db():\n    return object()\n\n\n"
             f"@pytest.mark.usefixtures('db')\ndef {name}():\n    pass\n"),
            ("@pytest.mark.usefixtures naming a fixture from another file", "tests/test_q.py",
             f"import pytest\n\n\n@pytest.mark.usefixtures('gpu')\ndef {name}():\n    pass\n"),
            ("a fixture taking a fixture that skips inside an if", "tests/test_q.py",
             "import os\n\nimport pytest\n\n\n@pytest.fixture\ndef gpu():\n    if not os.environ.get('GPU'):\n"
             "        pytest.skip('set GPU')\n    return object()\n\n\n@pytest.fixture\ndef model(gpu):\n    return gpu\n\n\n"
             f"def {name}(model):\n    assert model\n"),
            ("module pytestmark.append of a mark that is no skip", "tests/test_q.py",
             "import pytest\n\npytestmark = []\npytestmark.append(pytest.mark.slow)\n\n\n"
             f"def {name}():\n    pass\n"),
            ("a subclass of a base with no skip", "tests/test_q.py",
             "import unittest\n\n\nclass ApiCase(unittest.TestCase):\n    def setUp(self):\n        self.rows = []\n\n\n"
             f"class TestDayList(ApiCase):\n    def {name}(self):\n        self.assertEqual(self.rows, [])\n"),
            ("a subclass of a base from another file", "tests/test_q.py",
             "from tests.helpers import ApiCase\n\n\n"
             f"class TestDayList(ApiCase):\n    def {name}(self):\n        pass\n"),
        ))

    # ── Breaker round 9 ──

    def test_PLAN_002_S2_r9_a_note_line_after_the_targets_check_is_no_part_of_it(self):
        """Breaker round 9 (ESC-667): a note line right under a target (no blank line) was joined to it by
        continuation and read into its `check:`, so `— check: test` followed by a note was a false "needs check"
        error. Continuation lines join a target only until its text holds its `check:`; after that a non-bullet line
        is a note. A target whose check is on its wrapped second line still works (ESC-835)."""
        no_source = NFR_1.replace(" (S1)", "")
        source_first = NFR_1.replace(" — check: test (S1)", " (S1) — check: test")
        self.base()
        for case, target in (("no source note", no_source), ("the source note before the check", source_first),
                             ("the source note after the check", NFR_1)):
            for indent in ("  ", ""):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=target + indent + "Measured with the k6 script on seeded data.\n")
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
        with self.subTest("guard: the check on the wrapped second line, then a note"):
            self.constraints(old=NFR_1, new="- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 "
                                            "with 50 people\n  using it at once — check: test (S1)\n"
                                            "  Measured with the k6 script on seeded data.\n")
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)

    def test_PLAN_002_S4_r9_a_note_line_naming_another_check_leaves_qual_1_in_place(self):
        """Breaker round 9 (ESC-667): a note line right under a tested target saying `check: monitor` was read as the
        target's check, so QUAL-1 went silent on a done story with no test. A line after the target's check is a note,
        never read for checks; a check on the wrapped second line is still read (ESC-835)."""
        no_source = NFR_1.replace(" (S1)", "")
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for case, target in (("with the source note", NFR_1), ("no source note", no_source)):
            for indent in ("  ", ""):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=target + indent + "Production also watches it, check: monitor (S4)\n")
                    self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("a plain note keeps the check test"):
            self.constraints(old=NFR_1, new=no_source + "  Measured with the k6 script on seeded data.\n")
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("guard: the check on the wrapped second line is read"):
            self.constraints(old=NFR_1, new="- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 "
                                            "with 50 people\n  using it at once — check: test (S1)\n")
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    # ── Breaker round 10 ──

    def wrapped_check(self, first: str, rest: str, indent: str) -> str:
        """NFR_1 with its check list wrapped: `— check: {first}` ends line one, `{rest}` is the next line."""
        return NFR_1.replace(" — check: test (S1)\n", f" — check:{first}\n{indent}{rest}\n")

    def test_PLAN_002_S2_r10_a_check_list_wrapped_after_a_joiner_or_the_colon_is_read_whole(self):
        """Breaker round 10 (ESC-669): a check list wrapped onto the next line lost its rest: right after `check:` it
        was a false "needs check" error. A continuation line joins a target while its text has no `check:` or its check
        list is unfinished (it ends at `check:` or at a joiner `,`, `and`, `y`, `&`, `/` or `+`); each word joined
        that way is checked as usual."""
        self.base()
        for indent in ("  ", ""):
            for case, first, rest in (("after check:", "", "test (S1)"), ("after a comma", " monitor,", "test (S1)"),
                                      ("after and", " monitor and", "test (S1)"), ("after &", " monitor &", "test (S1)"),
                                      ("after check: with trailing space", " ", "test (S1)")):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(first, rest, indent))
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
            with self.subTest("an unknown word after the wrap is the usual error", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor,", "hope (S1)", indent))
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")

    def test_PLAN_002_S4_r10_a_check_list_wrapped_after_a_joiner_keeps_its_test(self):
        """Breaker round 10 (ESC-669): `— check: monitor,` or `— check: monitor and` with `test (S1)` on the next
        line read as monitor only, so QUAL-1 passed with no test. The wrapped list is monitor and test; a list
        finished on its first line still takes no check from a note under it (ESC-667)."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for indent in ("  ", ""):
            for case, first in (("after a comma", " monitor,"), ("after and", " monitor and"), ("after check:", "")):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(first, "test (S1)", indent))
                    self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("guard: a note after check: test names monitor", indent=bool(indent)):
                self.constraints(old=NFR_1, new=NFR_1 + indent + "Also watched, check: monitor\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("monitor, then review: no test needed", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor,", "review (S1)", indent))
                out = self.doctor()
                self.no_error_naming(out, "QUAL-1")
                self.healthy(out)

    # ── Breaker round 11 ──

    def test_PLAN_002_S2_r11_a_check_list_wrapped_before_its_joiner_is_read_whole(self):
        """Breaker round 11 (ESC-846): a check list wrapped before its joiner (`— check: monitor`, then `and test (S1)`)
        lost its rest. A continuation line whose first word is a joiner (`and`, `y`, `&`, `/`, `+`, `,`) continues
        the check list while the target's text ends inside it (no source note or other text after the last check
        word); each word is checked as usual. After a finished list such a line is a note (ESC-667)."""
        self.base()
        for indent in ("  ", ""):
            for joiner in ("and", "&", "/", "y"):
                with self.subTest(joiner, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(" monitor", f"{joiner} test (S1)", indent))
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
            with self.subTest("an unknown word after the joiner is the usual error", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor", "and hope (S1)", indent))
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")
            with self.subTest("guard: after a list ended by its source a joiner line is a note", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", "and also watched on the dashboard",
                                                                   indent))
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S4_r11_a_check_list_wrapped_before_its_joiner_keeps_its_test(self):
        """Breaker round 11 (ESC-846): `— check: monitor` with `and test (S1)` (or `&`, `/`, `y`) on the next line read
        as monitor only, so QUAL-1 passed with no test. The list is monitor and test. A joiner line after a list ended
        by its source, and a note line after a finished list (ESC-667), add no check."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for indent in ("  ", ""):
            for joiner in ("and", "&", "/", "y"):
                with self.subTest(joiner, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(" monitor", f"{joiner} test (S1)", indent))
                    self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            for note in ("and also watched on the dashboard", "and test it by hand before a release"):
                with self.subTest("guard: monitor (S1), then " + note, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", note, indent))
                    out = self.doctor()
                    self.no_error_naming(out, "QUAL-1")
                    self.healthy(out)
            with self.subTest("guard: the ESC-667 note line is a note", indent=bool(indent)):
                self.constraints(old=NFR_1, new=NFR_1 + indent + "Also watched, check: monitor\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    # ── Breaker round 12 ──

    def test_PLAN_002_S2_r12_a_bracketed_annotation_in_a_check_list_is_skipped(self):
        """Breaker round 12 (ESC-847): a bracketed note in the middle of a check list (`— check: monitor (Grafana p95
        alert) and test (S1)`) ended the list, so the words after it were never checked. The check list runs from
        `check:` to the end of the target's text, wrapped lines included; a source note (`(S1)`, `(S1, S2)`…) ends it,
        any other bracketed group is an annotation that is skipped; each remaining word must be a known check."""
        self.base()
        for case, new in (
                ("inline annotation", NFR_1.replace("check: test (S1)", "check: monitor (Grafana p95 alert) and test (S1)")),
                ("annotation after test", NFR_1.replace("check: test (S1)", "check: test (k6 in CI) and monitor (S1)")),
                ("guard: test (k6 in CI) (S1)", NFR_1.replace("check: test (S1)", "check: test (k6 in CI) (S1)")),
                ("wrapped annotation, indented", self.wrapped_check(" monitor (Grafana)", "and test (S1)", "  ")),
                ("wrapped annotation, lazy", self.wrapped_check(" monitor (Grafana)", "and test (S1)", ""))):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for case, new in (
                ("an unknown check after an annotation",
                 NFR_1.replace("check: test (S1)", "check: monitor (Grafana) and hope (S1)")),
                ("an unknown check after a wrapped annotation",
                 self.wrapped_check(" monitor (Grafana)", "and hope (S1)", "  "))):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")

    def test_PLAN_002_S4_r12_a_bracketed_annotation_keeps_the_rest_of_the_check_list(self):
        """Breaker round 12 (ESC-847): `— check: monitor (Grafana p95 alert) and test (S1)`, inline or wrapped after
        the annotation, read as monitor only, so QUAL-1 was silent with no test. The annotation is skipped and the
        list is monitor and test. `test (k6 in CI) (S1)` stays test, and a note line after a finished list adds no
        check (ESC-667)."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for case, new in (
                ("inline annotation", NFR_1.replace("check: test (S1)", "check: monitor (Grafana p95 alert) and test (S1)")),
                ("wrapped annotation, indented", self.wrapped_check(" monitor (Grafana)", "and test (S1)", "  ")),
                ("wrapped annotation, lazy", self.wrapped_check(" monitor (Grafana)", "and test (S1)", "")),
                ("test (k6 in CI) and monitor (S1)",
                 NFR_1.replace("check: test (S1)", "check: test (k6 in CI) and monitor (S1)")),
                ("guard: test (k6 in CI) (S1)", NFR_1.replace("check: test (S1)", "check: test (k6 in CI) (S1)")),
                ("guard: the ESC-667 note line", NFR_1 + "  Also watched, check: monitor\n")):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("monitor (Grafana) and review: no test needed"):
            self.constraints(old=NFR_1, new=NFR_1.replace("check: test (S1)", "check: monitor (Grafana) and review (S1)"))
            out = self.doctor()
            self.no_error_naming(out, "QUAL-1")
            self.healthy(out)

    def test_PLAN_002_S4_r12_a_skipping_fixture_applied_by_pytestmark_usefixtures_proves_nothing(self):
        """Breaker round 12 (ESC-848): a skipping fixture from the same file applied through
        `pytestmark = pytest.mark.usefixtures(…)`, at module or class level, in a pytestmark list, or added with `+=`
        or `append`, left the tests active; the decorator form already made them inactive (ESC-699). A pytestmark
        usefixtures naming a fixture that does not skip, or one from another file, leaves them active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        gpu = "import pytest\n\n\n@pytest.fixture\ndef gpu():\n    pytest.skip('no gpu runner yet')\n\n\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("module pytestmark = usefixtures", "tests/test_q.py",
             gpu + f"pytestmark = pytest.mark.usefixtures('gpu')\n\n\ndef {name}():\n    pass\n"),
            ("class pytestmark = usefixtures", "tests/test_q.py",
             gpu + f"class TestList:\n    pytestmark = pytest.mark.usefixtures('gpu')\n\n    def {name}(self):\n"
                   "        assert True\n"),
            ("module pytestmark list with usefixtures", "tests/test_q.py",
             gpu + f"pytestmark = [pytest.mark.slow, pytest.mark.usefixtures('gpu')]\n\n\ndef {name}():\n    pass\n"),
            ("class pytestmark list with usefixtures", "tests/test_q.py",
             gpu + "class TestList:\n    pytestmark = [pytest.mark.usefixtures('gpu')]\n\n"
                   f"    def {name}(self):\n        assert True\n"),
            ("module pytestmark += [usefixtures]", "tests/test_q.py",
             gpu + "pytestmark = [pytest.mark.slow]\npytestmark += [pytest.mark.usefixtures('gpu')]\n\n\n"
                   f"def {name}():\n    pass\n"),
            ("module pytestmark.append(usefixtures)", "tests/test_q.py",
             gpu + "pytestmark = []\npytestmark.append(pytest.mark.usefixtures('gpu'))\n\n\n"
                   f"def {name}():\n    pass\n"),
        ])
        self.active_citations_count((
            ("pytestmark usefixtures naming a fixture that does not skip", "tests/test_q.py",
             "import pytest\n\n\n@pytest.fixture\ndef db():\n    return object()\n\n\n"
             f"pytestmark = pytest.mark.usefixtures('db')\n\n\ndef {name}():\n    pass\n"),
            ("pytestmark usefixtures naming a fixture from another file", "tests/test_q.py",
             f"import pytest\n\npytestmark = pytest.mark.usefixtures('gpu')\n\n\ndef {name}():\n    pass\n"),
        ))

    # ── Breaker round 13 ──

    R13_LISTS = ("monitor (P1) and test (S1)", "monitor (P95) and test (S1)", "review (Q4) + test (S2)",
                 "monitor (S1), test (S2)")

    def test_PLAN_002_S2_r13_a_bracket_with_checks_after_it_is_an_annotation(self):
        """Breaker round 13 (ESC-853): a short uppercase bracket inside a check list (`(P1)`, `(P95)`, `(Q4)`, a
        per-check `(S1)`) was taken for the source note and ended the list, so the words after it were never checked.
        The source note is the bracketed group or groups at the very end of the target's text; a bracket with more
        check words after it is an annotation, whatever it holds."""
        self.base()
        for checks in self.R13_LISTS + ("test (k6 in CI) (S1)",):
            with self.subTest(checks):
                self.constraints(old="check: test (S1)", new=f"check: {checks}")
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for checks in ("monitor (P1) and hope (S1)", "review (Q4) + hope (S2)", "monitor (S1), hope (S2)"):
            with self.subTest(checks):
                self.constraints(old="check: test (S1)", new=f"check: {checks}")
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")
        for indent in ("  ", ""):
            with self.subTest("guard: monitor (S1), then and also watched", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", "and also watched", indent))
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S4_r13_a_bracket_with_checks_after_it_keeps_the_test(self):
        """Breaker round 13 (ESC-853): `monitor (P1) and test (S1)`, `monitor (P95) and test (S1)`,
        `review (Q4) + test (S2)` and `monitor (S1), test (S2)` read as their first check only, so QUAL-1 was silent
        with no test. Each list is read in full. `test (k6 in CI) (S1)` stays test, and a line after a list ended by
        its bracket is a note (ESC-846)."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for checks in self.R13_LISTS + ("test (k6 in CI) (S1)",):
            with self.subTest(checks):
                self.constraints(old="check: test (S1)", new=f"check: {checks}")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        for indent in ("  ", ""):
            with self.subTest("guard: monitor (S1), then and also watched", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", "and also watched", indent))
                out = self.doctor()
                self.no_error_naming(out, "QUAL-1")
                self.healthy(out)

    # ── Breaker round 14 ──

    @staticmethod
    def doctor_titles(text: str, path: str = "e2e/book.spec.ts", doctor: Path = DOCTOR) -> list[str]:
        """The doctor's own test-title reader (test_titles), called on `text`; the shipped copy unless `doctor`."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("keelokit_doctor_r14", doctor)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.test_titles(text, path)

    def test_PLAN_002_S4_r14_the_reader_drops_a_fixme_failing_or_skipif_js_test(self):
        """Breaker round 14 (ESC-858): a JS/TS test marked fixme still cited its id: inside `test.describe.fixme(…)`, a
        `describe.skip(…)` or a Vitest `describe.skipIf(cond)(…)`, or with `test.fixme()`, `test.fail()` or
        `test.skip(…)` among its body's top-level statements. As in the Python reader, a title is inactive when its
        test or an enclosing describe is `.skip`, `.fixme`, `.todo`, `.skipIf(…)(…)`, `xit`, `xtest` or `xdescribe`,
        or when its body calls `test.skip`, `test.fixme` or `test.fail` at its top level, with or without a
        condition. `.runIf(…)` and `.only` stay active, and so does a call inside an `if` or another function."""
        title = "JRN-001 a client books a slot"
        inactive = {
            "test.describe.fixme": f"test.describe.fixme('booking', () => {{\n  test('{title}', async ({{ page }}) => {{}})\n}})\n",
            "test.describe.skip": f"test.describe.skip('booking', () => {{\n  test('{title}', async () => {{}})\n}})\n",
            "describe.skip": f"describe.skip('booking', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "xdescribe": f"xdescribe('booking', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "describe.skipIf(cond)(...)": f"describe.skipIf(process.env.CI)('booking', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "test.skipIf(cond)(...)": f"test.skipIf(process.env.CI)('{title}', () => {{}})\n",
            "xtest": f"xtest('{title}', () => {{}})\n",
            "a describe.fixme two levels up": (f"test.describe.fixme('booking', () => {{\n  test.describe('phone', () => {{\n"
                                               f"    test('{title}', async () => {{}})\n  }})\n}})\n"),
            "in-body test.fixme()": f"test('{title}', async ({{ page }}) => {{\n  test.fixme();\n  await page.goto('/')\n}})\n",
            "in-body test.fail()": f"test('{title}', async () => {{\n  test.fail();\n}})\n",
            "in-body test.skip() after a statement": (f"test('{title}', async ({{ page }}) => {{\n  await page.goto('/')\n"
                                                      "  test.skip()\n})\n"),
            "in-body test.skip(cond, why)": (f"test('{title}', async ({{ browserName }}) => {{\n"
                                             "  test.skip(browserName === 'webkit', 'flaky on webkit')\n})\n"),
            "in-body test.fixme(cond, why)": f"test('{title}', async () => {{\n  test.fixme(!process.env.DB, 'needs a db')\n}})\n",
        }
        active = {
            "an active Playwright test": f"test('{title}', async ({{ page }}) => {{\n  await page.goto('/')\n}})\n",
            "test.skip inside an if": (f"test('{title}', async ({{ browserName }}) => {{\n  if (browserName === 'webkit') {{\n"
                                       "    test.skip()\n  }\n})\n"),
            "test.skip inside another function": (f"test('{title}', async ({{ page }}) => {{\n"
                                                  "  page.on('dialog', () => { test.skip() })\n  await page.goto('/')\n})\n"),
            "describe.runIf(cond)(...)": f"describe.runIf(process.env.CI)('booking', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "test.describe.only": f"test.describe.only('booking', () => {{\n  test('{title}', async () => {{}})\n}})\n",
            "test.only": f"test.only('{title}', async () => {{}})\n",
            "after a closed describe.fixme": (f"test.describe.fixme('old', () => {{\n  test('the old flow', async () => {{}})\n}})\n\n"
                                              f"test.describe('booking', () => {{\n  test('{title}', async () => {{}})\n}})\n"),
            "after a sibling test that calls test.fixme()": (f"test('the old flow', async () => {{\n  test.fixme()\n}})\n\n"
                                                             f"test('{title}', async () => {{}})\n"),
        }
        for case, text in inactive.items():
            with self.subTest(case):
                self.assertNotIn(title, self.doctor_titles(text), text)
        for case, text in active.items():
            with self.subTest(case):
                self.assertIn(title, self.doctor_titles(text), text)

    def test_PLAN_002_S4_r14_a_fixme_failing_or_skipif_js_test_walks_no_journey_and_proves_no_target(self):
        """Breaker round 14 (ESC-858), end to end: JRN-1 and QUAL-1 passed on a JS test inside `test.describe.fixme`,
        with an in-body `test.fixme()` or `test.fail()`, or under Vitest's `skipIf`. They keep their errors; an active
        test, a `test.skip` inside an `if` and a `describe.runIf` still prove the target."""
        jrn = "JRN-001 a client books a slot"
        nfr = "NFR-001 the day list answers within 800 ms"
        self.base()
        self.done("BOOK-001", QUAL_TEST)  # the target is proven: only JRN-1 is at stake
        self.inactive_citations_keep_the_error("JRN-001", "JRN-1", [
            ("test.describe.fixme", "e2e/book.spec.ts",
             f"test.describe.fixme('booking', () => {{\n  test('{jrn}', async ({{ page }}) => {{}})\n}})\n"),
            ("in-body test.fixme()", "e2e/book.spec.ts",
             f"test('{jrn}', async ({{ page }}) => {{\n  test.fixme();\n  await page.goto('/')\n}})\n"),
            ("describe.skipIf(cond)(...)", "e2e/book.spec.ts",
             f"describe.skipIf(process.env.CI)('booking', () => {{\n  it('{jrn}', () => {{}})\n}})\n"),
        ])
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("in-body test.fail()", "e2e/perf.spec.ts", f"test('{nfr}', async () => {{\n  test.fail();\n}})\n"),
            ("test.skipIf(cond)(...)", "e2e/perf.spec.ts", f"test.skipIf(process.env.CI)('{nfr}', () => {{}})\n"),
        ])
        self.active_citations_count((
            ("an active Playwright test", "e2e/perf.spec.ts",
             f"test('{nfr}', async ({{ page }}) => {{\n  await page.goto('/')\n}})\n"),
            ("test.skip inside an if", "e2e/perf.spec.ts",
             f"test('{nfr}', async ({{ browserName }}) => {{\n  if (browserName === 'webkit') {{\n    test.skip()\n  }}\n}})\n"),
            ("describe.runIf(cond)(...)", "e2e/perf.spec.ts",
             f"describe.runIf(process.env.CI)('perf', () => {{\n  it('{nfr}', () => {{}})\n}})\n"),
        ))

    R14_WRAPS = (("a bracket on the next line", " monitor", "(Grafana p95 alert) and test (S1)"),
                 ("per-check sources", " monitor (S1)", "and test (S2)"),
                 ("a wrap inside a bracket", " monitor (Grafana", "p95 alert) and test (S1)"),
                 ("review, then a bracket", " review", "(design QA) + test (S2)"))

    def test_PLAN_002_S2_r14_a_check_list_wrapped_at_a_bracket_is_read_whole(self):
        """Breaker round 14 (ESC-859): a check list hard-wrapped at a bracket lost its rest, and a wrap inside a
        bracket was a false "needs check" error. A continuation line continues the check list, whatever ended the line
        before, when it starts with `(` or with a joiner and a known check word; a bracket open at a line's end goes
        on until it closes. `check: monitor (S1)` then `and also watched` stays a note (ESC-846)."""
        self.base()
        for indent in ("  ", ""):
            for case, first, rest in self.R14_WRAPS:
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(first, rest, indent))
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
            with self.subTest("an unknown check after a bracket line is the usual error", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor", "(Grafana) and hope (S1)", indent))
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")
            with self.subTest("guard: monitor (S1), then and also watched", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", "and also watched", indent))
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S4_r14_a_check_list_wrapped_at_a_bracket_keeps_its_test(self):
        """Breaker round 14 (ESC-859): the check lists wrapped at a bracket read as monitor (or review) only, so QUAL-1
        was silent with no test. Each is read in full. The ESC-846 and ESC-667 notes add no check."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for indent in ("  ", ""):
            for case, first, rest in self.R14_WRAPS:
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.wrapped_check(first, rest, indent))
                    self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("guard: monitor (S1), then and also watched", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.wrapped_check(" monitor (S1)", "and also watched", indent))
                out = self.doctor()
                self.no_error_naming(out, "QUAL-1")
                self.healthy(out)
            with self.subTest("guard: the ESC-667 note line", indent=bool(indent)):
                self.constraints(old=NFR_1, new=NFR_1 + indent + "Also watched, check: monitor\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    # ── Breaker round 15 ──

    def test_PLAN_002_S4_r15_a_skipping_pytest_asyncio_fixture_proves_nothing(self):
        """Breaker round 15 (ESC-880): a skipping fixture made with `@pytest_asyncio.fixture` did not stop its test from
        proving the target: taken by the test, autouse (at module or class level), under a name imported from
        pytest_asyncio (`from pytest_asyncio import fixture`, an alias, the module under an alias), applied by a
        module-level `pytestmark` usefixtures, or reached through a fixture chain. A fixture is any function decorated
        with `pytest.fixture`, `pytest_asyncio.fixture` or a name imported from either, called or not, and the fixture
        rules treat it as one. An asyncio fixture that does not skip, or skips inside an `if`, keeps the test active."""
        name = "test_NFR_001_the_day_list_answers_within_800_ms"
        head = "import pytest\nimport pytest_asyncio\n\n\n"
        skip = "    pytest.skip('needs the seeded db')\n\n\n"
        takes = f"async def {name}(seeded_db):\n    assert seeded_db\n"
        self.base()
        self.done("BOOK-001", JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            ("taken: @pytest_asyncio.fixture", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture\nasync def seeded_db():\n" + skip + takes),
            ("taken: @pytest_asyncio.fixture(scope=...)", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture(scope='module')\nasync def seeded_db():\n" + skip + takes),
            ("module autouse", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture(autouse=True)\nasync def _needs_db():\n" + skip
             + f"async def {name}():\n    assert True\n"),
            ("class autouse", "tests/test_day_list.py",
             head + "class TestDayList:\n    @pytest_asyncio.fixture(autouse=True)\n    async def _needs_db(self):\n"
                    f"        pytest.skip('needs the seeded db')\n\n    async def {name}(self):\n        assert True\n"),
            ("from pytest_asyncio import fixture", "tests/test_day_list.py",
             "import pytest\nfrom pytest_asyncio import fixture\n\n\n@fixture\nasync def seeded_db():\n" + skip + takes),
            ("an imported alias", "tests/test_day_list.py",
             "import pytest\nfrom pytest_asyncio import fixture as async_fixture\n\n\n"
             "@async_fixture(autouse=True)\nasync def _needs_db():\n" + skip + f"async def {name}():\n    assert True\n"),
            ("the module under an alias", "tests/test_day_list.py",
             "import pytest\nimport pytest_asyncio as pa\n\n\n@pa.fixture\nasync def seeded_db():\n" + skip + takes),
            ("module pytestmark = usefixtures", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture\nasync def seeded_db():\n" + skip
             + f"pytestmark = pytest.mark.usefixtures('seeded_db')\n\n\nasync def {name}():\n    assert True\n"),
            ("a pytest fixture that takes it", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture\nasync def seeded_db():\n" + skip
             + f"@pytest.fixture\ndef client(seeded_db):\n    return seeded_db\n\n\ndef {name}(client):\n    assert client\n"),
        ])
        self.active_citations_count((
            ("guard: a pytest_asyncio fixture that does not skip", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture\nasync def seeded_db():\n    return object()\n\n\n" + takes),
            ("guard: a pytest_asyncio fixture that skips inside an if", "tests/test_day_list.py",
             "import os\n\n" + head + "@pytest_asyncio.fixture\nasync def seeded_db():\n    if not os.environ.get('DB'):\n"
             "        pytest.skip('set DB')\n    return object()\n\n\n" + takes),
            ("guard: an autouse pytest_asyncio fixture that does not skip", "tests/test_day_list.py",
             head + "@pytest_asyncio.fixture(autouse=True)\nasync def _db():\n    yield\n\n\n"
             f"async def {name}():\n    assert True\n"),
        ))

    NBSP = " "
    R15_NBSP = (("after check:", f"check:{NBSP}test (S1)"),
                ("before the source note", f"check: test{NBSP}(S1)"),
                ("at the end of the line", f"check: test (S1){NBSP}"),
                ("around a joiner", f"check: monitor{NBSP}and{NBSP}test,{NBSP}review (S1)"),
                ("everywhere", f"check:{NBSP}test{NBSP}(S1){NBSP}"))

    def test_PLAN_002_S2_r15_a_no_break_space_in_a_check_list_is_a_space(self):
        """Breaker round 15 (ESC-881): a no-break space (U+00A0) after `check:`, before the source note or at the very
        end of the line gave a false "needs check" error, because the check words were trimmed of plain spaces and
        tabs only. In a target line a no-break space counts as a space everywhere in the check list and around it. An
        unknown check next to one is still the usual error."""
        self.base()
        for case, checks in self.R15_NBSP:
            with self.subTest(case):
                self.constraints(old="check: test (S1)", new=checks)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for case, checks in (("guard: an unknown check after check:", f"check:{self.NBSP}hope (S1)"),
                             ("guard: an unknown check before the source note", f"check: hope{self.NBSP}(S1)")):
            with self.subTest(case):
                self.constraints(old="check: test (S1)", new=checks)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")

    def test_PLAN_002_S4_r15_a_check_list_with_a_no_break_space_keeps_its_test(self):
        """Breaker round 15 (ESC-881): a check list with a no-break space still reads its checks, so a done story's
        tested target with no test is a QUAL-1 error, and a test citing it proves it."""
        self.base()
        self.done("BOOK-001", JRN_TEST)
        for case, checks in self.R15_NBSP:
            with self.subTest(case):
                self.constraints(old="check: test (S1)", new=checks)
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("a test citing it proves it"):
            self.constraints(old="check: test (S1)", new=f"check:{self.NBSP}test (S1){self.NBSP}")
            self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST + QUAL_TEST)
            out = self.doctor()
            self.no_error_naming(out, "QUAL-1")
            self.healthy(out)

    # ── Breaker round 16 ──

    @staticmethod
    def r16_cases(title: str) -> tuple[dict[str, str], dict[str, str]]:
        """Breaker round 16 (ESC-882, ESC-883): JS tests citing `title` that never run (inactive), and guards that do
        (active), by case."""
        deep = "!existsSync(join(dir, 'db'))"
        inactive = {
            "in-body ctx.skip()": f"test('{title}', (ctx) => {{\n  ctx.skip()\n}})\n",
            "in-body ctx.skip() after a statement": (f"test('{title}', async (ctx) => {{\n  await seed()\n"
                                                     "  ctx.skip()\n})\n"),
            "in-body t.skip(cond, why)": f"test('{title}', async (t) => {{\n  t.skip(!process.env.DB, 'needs a db')\n}})\n",
            "in-body context.skip() with it": f"it('{title}', (context) => {{\n  context.skip()\n}})\n",
            "in-body skip() destructured": f"test('{title}', ({{ skip }}) => {{\n  skip()\n}})\n",
            "in-body skip() destructured among others": (f"test('{title}', async ({{ expect, skip }}) => {{\n"
                                                         "  skip(!process.env.DB)\n  expect(1).toBe(1)\n})\n"),
            "Mocha this.skip()": f"it('{title}', function () {{\n  this.skip()\n}})\n",
            "Mocha this.skip() after a statement": (f"it('{title}', async function () {{\n  await seed()\n"
                                                    "  this.skip()\n})\n"),
            "describe.skipIf(deep)(...)": f"describe.skipIf({deep})('perf', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "describe.skipIf(deeper)(...)": (f"describe.skipIf(!ok(load(join(dir, 'db'))))('perf', () => {{\n"
                                             f"  it('{title}', () => {{}})\n}})\n"),
            "describe.skipIf(deep) over lines": (f"describe.skipIf(\n  {deep}\n)('perf', () => {{\n"
                                                 f"  it('{title}', () => {{}})\n}})\n"),
            "describe.skipIf(30 deep)(...)": (f"describe.skipIf({'f(' * 30}x{')' * 30})('perf', () => {{\n"
                                              f"  it('{title}', () => {{}})\n}})\n"),
            "guard: describe.skipIf(!process.env.DB)(...)": (f"describe.skipIf(!process.env.DB)('perf', () => {{\n"
                                                             f"  it('{title}', () => {{}})\n}})\n"),
        }
        active = {
            "ctx.skip() inside an if": (f"test('{title}', (ctx) => {{\n  if (!process.env.DB) {{\n    ctx.skip()\n"
                                        "  }\n})\n"),
            "skip() destructured, inside an if": (f"test('{title}', ({{ skip }}) => {{\n  if (!process.env.DB) {{\n"
                                                  "    skip()\n  }\n})\n"),
            "this.skip() inside an if": (f"it('{title}', function () {{\n  if (!process.env.DB) {{\n    this.skip()\n"
                                         "  }\n})\n"),
            "ctx.skip() inside another function": (f"test('{title}', async (ctx) => {{\n"
                                                   "  bus.on('down', () => { ctx.skip() })\n  await seed()\n})\n"),
            "another object's skip": (f"test('{title}', (ctx) => {{\n  const player = new Player(songs)\n"
                                      "  player.skip()\n})\n"),
            "skip() not taken from the first parameter": f"test('{title}', ({{ page }}) => {{\n  skip()\n}})\n",
            "skip() on a name that is not the first parameter": (f"test('{title}', (ctx) => {{\n"
                                                                 "  context.skip()\n})\n"),
            "this.skip() in an arrow body": f"it('{title}', () => {{\n  this.skip()\n}})\n",
            "after a sibling test that calls ctx.skip()": (f"test('the old flow', (ctx) => {{\n  ctx.skip()\n}})\n\n"
                                                           f"test('{title}', (ctx) => {{\n  expect(ctx).toBeTruthy()\n}})\n"),
            "describe.runIf(deep)(...)": f"describe.runIf({deep})('perf', () => {{\n  it('{title}', () => {{}})\n}})\n",
            "after a closed describe.skipIf(deep)": (f"describe.skipIf({deep})('old', () => {{\n"
                                                     "  it('the old flow', () => {})\n})\n\n"
                                                     f"describe('perf', () => {{\n  it('{title}', () => {{}})\n}})\n"),
        }
        return inactive, active

    def test_PLAN_002_S4_r16_the_reader_drops_a_js_test_that_skips_through_its_context_or_a_deep_skipif(self):
        """Breaker round 16 (ESC-882, ESC-883): a Vitest test whose body calls its context's skip (`(ctx) => {
        ctx.skip() }`, `({ skip }) => { skip() }`) or a Mocha test whose `function` body calls `this.skip()` kept its
        title active, and so did a test under `describe.skipIf(<condition>)(…)` whose condition nests brackets two or
        more deep. A top-level statement of a test body that calls `<first parameter>.skip(…)`, a `skip(…)`
        destructured from the first parameter, or `this.skip(…)` in a `function` body makes the title inactive, as
        `test.skip()` does; the skipIf / runIf condition is matched by bracket depth, to any depth. Such a call inside
        an `if` or another function, another object's `skip`, and `describe.runIf` with a deep condition stay active."""
        title = "NFR-001 the day list answers within 800 ms"
        inactive, active = self.r16_cases(title)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):  # both copies have the reader
            for case, text in inactive.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    self.assertNotIn(title, self.doctor_titles(text, "apps/api/perf.test.ts", doctor), text)
            for case, text in active.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    self.assertIn(title, self.doctor_titles(text, "apps/api/perf.test.ts", doctor), text)

    def test_PLAN_002_S4_r16_a_js_test_that_skips_through_its_context_or_a_deep_skipif_proves_no_target(self):
        """Breaker round 16 (ESC-882, ESC-883), end to end: QUAL-1 passed on a test that skips through its context
        (`ctx.skip()`, a destructured `skip()`, Mocha's `this.skip()`) and on one under a `describe.skipIf` with a deep
        condition. Each keeps the QUAL-1 error; the active guards prove the target."""
        nfr = "NFR-001 the day list answers within 800 ms"
        inactive, active = self.r16_cases(nfr)
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            (case, "apps/api/perf.test.ts", inactive[case]) for case in (
                "in-body ctx.skip()", "in-body skip() destructured", "Mocha this.skip()", "describe.skipIf(deep)(...)",
                "guard: describe.skipIf(!process.env.DB)(...)")])
        self.active_citations_count(tuple(
            (case, "apps/api/perf.test.ts", active[case]) for case in (
                "ctx.skip() inside an if", "skip() not taken from the first parameter", "describe.runIf(deep)(...)")))

    # ── Breaker round 17 ──

    @staticmethod
    def r17_cases(title: str) -> tuple[dict[str, str], dict[str, str]]:
        """Breaker round 17 (ESC-884, ESC-885): JS tests citing `title` that never run (inactive), and ones that do
        (active), by case. One alias table: describe, context, suite; test, it, specify; their x-prefixed forms; and
        the modifiers chained in any order."""
        body = "() => {}"
        inactive = {
            "context.skip": f"context.skip('perf', () => {{\n  it('{title}', {body})\n}})\n",
            "xcontext": f"xcontext('perf', () => {{\n  it('{title}', {body})\n}})\n",
            "suite.skip": f"suite.skip('perf', () => {{\n  test('{title}', {body})\n}})\n",
            "xsuite": f"xsuite('perf', () => {{\n  test('{title}', {body})\n}})\n",
            "suite.todo": f"suite.todo('perf', () => {{\n  test('{title}', {body})\n}})\n",
            "context.skipIf(cond)(...)": (f"context.skipIf(!process.env.DB)('perf', () => {{\n"
                                          f"  it('{title}', {body})\n}})\n"),
            "a context.skip two levels up": (f"context.skip('perf', () => {{\n  describe('day list', () => {{\n"
                                             f"    it('{title}', {body})\n  }})\n}})\n"),
            "specify.skip": f"specify.skip('{title}', {body})\n",
            "xspecify": f"xspecify('{title}', {body})\n",
            "test.fails": f"test.fails('{title}', {body})\n",
            "it.fails": f"it.fails('{title}', {body})\n",
            "test.concurrent.fails": f"test.concurrent.fails('{title}', async {body})\n",
            "test.skip.for(...)": f"test.skip.for([1, 2])('{title} %i', (n) => {{}})\n",
            "test.for(...) under suite.skip": (f"suite.skip('perf', () => {{\n"
                                               f"  test.for([1, 2])('{title} %i', (n) => {{}})\n}})\n"),
        }
        active = {
            "test.for(...)": f"test.for([1, 2])('{title} %i', (n) => {{}})\n",
            "it.for(...)": f"it.for([[1, 2]])('{title} %i', ([a, b]) => {{}})\n",
            "describe.for(...)": (f"describe.for([1, 2])('{title} %i', (n) => {{\n"
                                  "  it('works', () => {})\n})\n"),
            "test.concurrent.for(...)": f"test.concurrent.for([1, 2])('{title} %i', async (n) => {{}})\n",
            "test.sequential": f"test.sequential('{title}', async {body})\n",
            "describe.sequential": (f"describe.sequential('{title}', () => {{\n"
                                    "  it('works', () => {})\n})\n"),
            "specify": f"specify('{title}', {body})\n",
            "context.only": f"context.only('{title}', () => {{\n  it('works', {body})\n}})\n",
            "guard: context(...) with an active it": f"context('perf', () => {{\n  it('{title}', {body})\n}})\n",
            "guard: suite(...) with an active test": f"suite('perf', () => {{\n  test('{title}', {body})\n}})\n",
            "guard: test.concurrent": f"test.concurrent('{title}', async {body})\n",
            "guard: test.each(...)": f"test.each([1, 2])('{title} %i', (n) => {{}})\n",
            "guard: describe.each(...)": (f"describe.each([1, 2])('{title} %i', (n) => {{\n"
                                          "  it('works', () => {})\n})\n"),
            "guard: after a closed context.skip": (f"context.skip('old', () => {{\n  it('the old flow', {body})\n}})\n\n"
                                                   f"context('perf', () => {{\n  it('{title}', {body})\n}})\n"),
        }
        return inactive, active

    def test_PLAN_002_S4_r17_the_reader_knows_every_describe_and_test_alias_and_modifier(self):
        """Breaker round 17 (ESC-884, ESC-885): `test.for(…)('NFR-001 … %i', …)` and `describe.for(…)` never counted,
        even with the id in the title text (`.each` did), nor did `test.sequential` and `describe.sequential`; Mocha's
        `context.skip(…)` and `xcontext(…)` and Vitest's `suite.skip(…)` left their titles active, since the reader
        knew only `describe`. One alias table: describe, context and suite; test, it and specify; their x-prefixed
        forms (always inactive); modifiers chained in any order. A title counts under `.for(…)`, `.each(…)`,
        `concurrent`, `sequential`, `serial` and `parallel`; it is inactive under `skip`, `todo`, `fixme` or `skipIf`
        on the test or an enclosing describe alias, and under Vitest's `fails` (an expected failure, like xfail)."""
        title = "NFR-001 the day list answers within 800 ms"
        inactive, active = self.r17_cases(title)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):  # both copies have the reader
            for case, text in inactive.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    titles = self.doctor_titles(text, "apps/api/perf.test.ts", doctor)
                    self.assertFalse([t for t in titles if title in t], text)
            for case, text in active.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    titles = self.doctor_titles(text, "apps/api/perf.test.ts", doctor)
                    self.assertTrue([t for t in titles if title in t], f"{text}\nread: {titles}")

    def test_PLAN_002_S4_r17_a_for_or_sequential_title_proves_and_a_skipped_context_or_suite_does_not(self):
        """Breaker round 17 (ESC-884, ESC-885), end to end: JRN-1 failed on a journey walked under `describe.for(…)`
        and QUAL-1 on a target proven by `test.for(…)` or `test.sequential`, while `xcontext`, `context.skip` and
        `suite.skip` proved them with no test running. The active ones satisfy the rule; the inactive ones keep its
        error. `context(…)` with an active `it`, `test.concurrent` and `.each` still prove the target."""
        jrn = "JRN-001 a client books a slot"
        nfr = "NFR-001 the day list answers within 800 ms"
        jrn_inactive, jrn_active = self.r17_cases(jrn)
        nfr_inactive, nfr_active = self.r17_cases(nfr)
        self.base()
        self.done("BOOK-001", QUAL_TEST)  # the target is proven: only JRN-1 is at stake
        self.inactive_citations_keep_the_error("JRN-001", "JRN-1", [
            (case, "e2e/book.spec.ts", jrn_inactive[case]) for case in ("xcontext", "context.skip")])
        for case in ("describe.for(...)", "guard: context(...) with an active it"):
            with self.subTest(case):
                self.write("e2e/book.spec.ts", jrn_active[case])
                try:
                    out = self.doctor()
                    self.no_error_naming(out, "JRN-1")
                    self.healthy(out)
                finally:
                    (self.root / "e2e/book.spec.ts").unlink()
        self.write("apps/api/book-001.test.ts", "it('BOOK-001.S1 works', () => {})\n" + JRN_TEST)
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            (case, "apps/api/perf.test.ts", nfr_inactive[case]) for case in ("suite.skip", "test.fails")])
        self.active_citations_count(tuple(
            (case, "apps/api/perf.test.ts", nfr_active[case]) for case in (
                "test.for(...)", "test.sequential", "guard: test.concurrent", "guard: test.each(...)")))

    # ── Breaker round 18 ──

    @staticmethod
    def r18_cases(title: str) -> tuple[dict[str, str], dict[str, str]]:
        """Breaker round 18 (ESC-886, ESC-887): JS tests citing `title` that never run (inactive), and ones that do
        (active), by case. A test call with its title and no function is pending (Mocha) or todo (Vitest); an options
        object after the title that holds `skip`, `todo` or `fails` with any value but the literal `false` turns the
        test, or every title in the describe, off."""
        fn = "async () => {}"
        inactive = {
            "Mocha pending it('...');": f"describe('bookings', function () {{\n  it('{title}');\n}});\n",
            "Vitest todo test('...')": f"import {{ test }} from 'vitest'\ntest('{title}')\n",
            "an options object and no function": f"test('{title}', {{ timeout: 5000 }})\n",
            "{ skip: true }": f"import {{ test }} from 'vitest'\ntest('{title}', {{ skip: true }}, {fn})\n",
            "{ todo: true }": f"import {{ test }} from 'vitest'\ntest('{title}', {{ todo: true }}, {fn})\n",
            "{ fails: true }": f"import {{ test }} from 'vitest'\ntest('{title}', {{ fails: true }}, {fn})\n",
            "node:test { skip: 'reason' }": (f"import {{ test }} from 'node:test'\n"
                                             f"test('{title}', {{ skip: 'needs seeded db' }}, {fn})\n"),
            "it with { skip: cond }": f"it('{title}', {{ skip: !process.env.DB }}, {fn})\n",
            "{ timeout: 5000, todo: true }": f"test('{title}', {{ timeout: 5000, todo: true }}, {fn})\n",
            "describe with { skip: cond }": (f"describe('load', {{ skip: !process.env.LOAD }}, () => {{\n"
                                             f"  it('{title}', {fn})\n}})\n"),
        }
        active = {
            "guard: { skip: false }": f"test('{title}', {{ skip: false }}, {fn})\n",
            "guard: { timeout: 5000 }": f"test('{title}', {{ timeout: 5000 }}, {fn})\n",
            "guard: { retry: 2 }": f"test('{title}', {{ retry: 2 }}, () => {{}})\n",
            "guard: node:test { only: true }": (f"import {{ test }} from 'node:test'\n"
                                                f"test('{title}', {{ only: true }}, {fn})\n"),
            "guard: Playwright { tag: '@perf' }": f"test('{title}', {{ tag: '@perf' }}, async ({{ page }}) => {{}})\n",
            "guard: describe with { timeout: 5000 }": (f"describe('load', {{ timeout: 5000 }}, () => {{\n"
                                                       f"  it('{title}', {fn})\n}})\n"),
            "guard: test('...', () => {})": f"test('{title}', () => {{}})\n",
            "guard: test('...', async function () {})": f"test('{title}', async function () {{}})\n",
            "guard: Mocha it('...', function () {})": (f"describe('bookings', function () {{\n"
                                                       f"  it('{title}', function () {{}});\n}});\n"),
        }
        return inactive, active

    def test_PLAN_002_S4_r18_the_reader_drops_a_pending_test_and_an_options_skip_todo_or_fails(self):
        """Breaker round 18 (ESC-886, ESC-887): a test with no function (`it('NFR-001 …');`, Mocha pending;
        `test('NFR-001 …')`, Vitest todo) and one whose options object says `{ skip: true }`, `{ todo: true }`,
        `{ fails: true }` or node:test's `{ skip: 'reason' }`, or under `describe(title, { skip: cond }, fn)`, still
        counted as a title, though it never runs. An options object with `skip: false`, `timeout`, `retry`, `tag` or
        node:test's `only` stays active, and so does a test with an arrow or `function` callback."""
        title = "NFR-001 the day list answers within 800 ms"
        inactive, active = self.r18_cases(title)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):  # both copies have the reader
            for case, text in inactive.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    titles = self.doctor_titles(text, "apps/api/perf.test.ts", doctor)
                    self.assertFalse([t for t in titles if title in t], text)
            for case, text in active.items():
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    titles = self.doctor_titles(text, "apps/api/perf.test.ts", doctor)
                    self.assertTrue([t for t in titles if title in t], f"{text}\nread: {titles}")

    def test_PLAN_002_S4_r18_a_pending_or_options_skipped_test_proves_no_target(self):
        """Breaker round 18 (ESC-886, ESC-887), end to end: QUAL-1 passed on a target cited only by a pending test or
        one switched off in its options object. Each keeps the QUAL-1 error; the active guards prove the target."""
        nfr = "NFR-001 the day list answers within 800 ms"
        inactive, active = self.r18_cases(nfr)
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        self.inactive_citations_keep_the_error("NFR-001", "QUAL-1", [
            (case, "apps/api/perf.test.ts", inactive[case]) for case in (
                "Mocha pending it('...');", "Vitest todo test('...')", "{ skip: true }", "{ todo: true }",
                "{ fails: true }", "node:test { skip: 'reason' }", "describe with { skip: cond }")])
        self.active_citations_count(tuple(
            (case, "apps/api/perf.test.ts", active[case]) for case in (
                "guard: { skip: false }", "guard: { timeout: 5000 }", "guard: { retry: 2 }",
                "guard: test('...', () => {})", "guard: test('...', async function () {})")))

    # ── Breaker round 19 ──

    R19_HEALTH = "- [NFR-001] [MUST] Health check: GET /health answers within 2 s from 3 regions every minute"
    # Nested brackets in a check list (ESC-888), on one line and wrapped: each is read as its words outside brackets.
    R19_NESTED = (("one line", "check: monitor (backup alert (daily)) (S1)", "", "monitor"),
                  ("three deep", "check: monitor (backup alert (daily (at 02:00))) (S1)", "", "monitor"),
                  ("before a joiner", "check: monitor (Grafana alert (5 min window)) and test (S1)", "", "test"),
                  ("wrapped, the source on the bracket line", "check: monitor", "(backup alert (daily)) (S1)",
                   "monitor"),
                  ("wrapped, a bracket line after the source", "check: monitor (S1)", "(backup alert (daily))",
                   "monitor"),
                  ("wrapped, test after the bracket line", "check: monitor", "(backup alert (daily)) and test (S1)",
                   "test"))

    def r19_nested(self, checks: str, rest: str, indent: str) -> str:
        """NFR_1 with its check list `checks`, and `rest` on the next line (none when empty)."""
        return NFR_1.replace("check: test (S1)\n", checks + "\n" + (indent + rest + "\n" if rest else ""))

    def r19_health(self, check: str, indent: str | None) -> str:
        """The health-check target (`check:` in its own text), its real `— check: {check}` on the next line under
        `indent`, or on the same line when `indent` is None."""
        return self.R19_HEALTH + (" " if indent is None else "\n" + indent) + f"— check: {check}\n"

    def doctor_targets(self, text: str, doctor: Path, stories: tuple[str, ...] = ()) -> tuple[dict[str, str], list[str]]:
        """The doctor's own reader of constraints.md (check_quality_targets) on `text`: its targets and errors. The
        probe project's backlog/stories holds only the open `stories` named (breaker round 26: story ids are known)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("keelokit_doctor_r19", doctor)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        probe = self.root / "r19-probe"
        (probe / "docs/context").mkdir(parents=True, exist_ok=True)
        (probe / CONSTRAINTS_PATH).write_text(text)
        shutil.rmtree(probe / "backlog", ignore_errors=True)
        for sid in stories:
            epic, slug = sid.split("-")[0], sid.lower()
            path = probe / f"backlog/stories/{sid}-x.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(STORY.format(id=sid, epic=epic, slug=slug, dims='["logic"]', serves='["SC-001"]', extra=""))
        module.ROOT = probe
        return module.check_quality_targets(), list(module.errors)

    def test_PLAN_002_S2_r19_nested_brackets_in_a_check_list_are_dropped_at_any_depth(self):
        """Breaker round 19 (ESC-888): a bracket inside a bracket in a check list (`— check: monitor (backup alert
        (daily)) (S1)`), on one line or on a wrapped line that starts with `(`, gave a false "needs '— check: test'…"
        error: only the innermost group was dropped. Bracketed groups are dropped from the check words at any depth,
        matched by depth. An unknown check after them is still the usual error; `monitor (backup alert, daily) (S1)`
        stays monitor."""
        self.base()
        for case, checks, rest, _ in self.R19_NESTED:
            for indent in (("  ", "") if rest else ("",)):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.r19_nested(checks, rest, indent))
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
        for indent in ("  ", ""):
            with self.subTest("an unknown check after nested brackets is the usual error", indent=bool(indent)):
                new = self.r19_nested("check: monitor", "(backup alert (daily)) and hope (S1)", indent)
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")
        with self.subTest("an unknown check after nested brackets on one line"):
            new = self.r19_nested("check: monitor (backup alert (daily)) and hope (S1)", "", "")
            self.constraints(old=NFR_1, new=new)
            self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001")
        with self.subTest("guard: monitor (backup alert, daily) (S1)"):
            self.constraints(old=NFR_2, new=NFR_2.replace("check: monitor (S1)",
                                                          "check: monitor (backup alert, daily) (S1)"))
            out = self.doctor()
            self.no_error_naming(out, "NFR-002")
            self.healthy(out)

    def test_PLAN_002_S2_r19_check_in_a_targets_own_text_leaves_its_wrapped_check_in_place(self):
        """Breaker round 19 (ESC-889): `- [NFR-001] [MUST] Health check: GET /health answers within 2 s …` with its real
        `— check: monitor (S1)` on the next line, indented or not, was a false "needs a number … and check:" error:
        the `check:` in the target's own text was taken for its check, so the wrapped line became a note. A `check:`
        is the target's check only when its next word (brackets dropped) is a known check, or when it ends the line and
        the list goes on on the next line; any other `check:` is plain text and the target's text goes on. A wrapped
        unknown check, or no number before the real check, is still the usual error."""
        self.base()
        for indent in ("  ", ""):
            for check in ("monitor (S1)", "test (S1)", "review (S1)"):
                with self.subTest(check, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=self.r19_health(check, indent))
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
            with self.subTest("a wrapped unknown check names the check, not the number", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.r19_health("hope (S1)", indent))
                error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "check")
                self.assertNotIn("a number", error)
            with self.subTest("no number before the real check names the number only", indent=bool(indent)):
                self.constraints(old=NFR_1, new="- [NFR-001] [MUST] Health check: GET /health answers fast\n"
                                                + indent + "— check: monitor (S1)\n")
                error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "a number")
                self.assertNotIn("check:", error)
        for case, new in (("guard: one line", self.r19_health("test (S1)", None)),
                          ("guard: check: ends the line", self.R19_HEALTH + " — check:\n  monitor (S1)\n")):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S2_r19_both_doctor_copies_read_nested_brackets_and_check_in_the_text(self):
        """Breaker round 19 (ESC-888, ESC-889): both doctor copies had the two false errors. Each copy reads each case
        to its check with no error; the guards (`monitor (backup alert, daily) (S1)`, the ESC-667 note line, the
        one-line health check) keep their reading."""
        head = "# Constraints\n\n## Quality targets\n"
        cases = [(f"ESC-888 {case}{', lazy' * (bool(rest) and not indent)}", self.r19_nested(checks, rest, indent),
                  check)
                 for case, checks, rest, check in self.R19_NESTED for indent in (("  ", "") if rest else ("",))]
        cases += [(f"ESC-889 {check}{', lazy' * (not indent)}", self.r19_health(check + " (S1)", indent), check)
                  for check in ("monitor", "test") for indent in ("  ", "")]
        cases += [("guard: monitor (backup alert, daily) (S1)",
                   NFR_1.replace("check: test (S1)", "check: monitor (backup alert, daily) (S1)"), "monitor"),
                  ("guard: the ESC-667 note line", NFR_1 + "  Also watched, check: monitor\n", "test"),
                  ("guard: the ESC-667 note line, lazy", NFR_1 + "Also watched, check: monitor\n", "test"),
                  ("guard: the one-line health check", self.r19_health("test (S1)", None), "test")]
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target, check in cases:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual((found, errors), ({"NFR-001": check}, []), target)

    def test_PLAN_002_S4_r19_nested_brackets_or_check_in_the_text_keep_qual_1(self):
        """Breaker round 19 (ESC-888, ESC-889), end to end: the health-check target with `— check: test (S1)` on its
        wrapped line, and a check list with nested brackets before `test`, read as no check, so QUAL-1 stayed silent
        on a done story with no test. Each reads as test and keeps the QUAL-1 error. Guards: `monitor (backup alert,
        daily) (S1)` stays monitor (no test needed), the ESC-667 note line stays a note, and the one-line
        `Health check: … — check: test (S1)` reads test."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        for indent in ("  ", ""):
            with self.subTest("health check, check: test on the wrapped line", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.r19_health("test (S1)", indent))
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("nested brackets wrapped, then test", indent=bool(indent)):
                new = self.r19_nested("check: monitor", "(backup alert (daily)) and test (S1)", indent)
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("health check, check: monitor on the wrapped line: no test needed", indent=bool(indent)):
                self.constraints(old=NFR_1, new=self.r19_health("monitor (S1)", indent))
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
            with self.subTest("guard: the ESC-667 note line", indent=bool(indent)):
                self.constraints(old=NFR_1, new=NFR_1 + indent + "Also watched, check: monitor\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("nested brackets on one line, then test"):
            self.constraints(old=NFR_1, new=self.r19_nested(
                "check: monitor (Grafana alert (5 min window)) and test (S1)", "", ""))
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("guard: the one-line health check reads test"):
            self.constraints(old=NFR_1, new=self.r19_health("test (S1)", None))
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("guard: monitor (backup alert, daily) (S1) needs no test"):
            new = NFR_1.replace("check: test (S1)", "check: monitor (backup alert, daily) (S1)")
            self.constraints(old=NFR_1, new=new)
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)

    # ── Breaker round 20 ──

    R20_LIST = "- [NFR-001] [MUST] The day's list answers within 800 ms at p95"
    R20_NOTE = "Also on the Grafana board; check: monitor"
    # A dash before `check:` (ESC-890): an em dash, an en dash, or a hyphen with spaces around it.
    R20_DASHES = (("an em dash", " — "), ("an en dash", " – "), ("a hyphen with spaces", " - "))
    R20_UNKNOWN = ("tests", "monitoring", "unit test", "e2e", "load test")
    R20_UPTIME = "- [NFR-001] [MUST] Uptime check: monitor pings every 60 s — check: tests\n"
    R20_SMOKE = "- [NFR-001] [MUST] Smoke check: test suite finishes in 5 min"
    R20_HEALTH = "- [NFR-002] [MUST] Health check: GET /health answers within 2 s\n  — check: monitor (S1)\n"
    R20_BACKUP = "- [NFR-002] [MUST] At most 24 h of data can be lost, and service is back within 4 h. " \
                 "Backup check: review (S2)\n"
    R20_BRACKETS = R20_LIST + " — check: (k6 nightly)"
    # Markdown emphasis around the check keyword or its words (ESC-893).
    R20_EMPHASIS = (("**test**", "— check: **test** (S1)"), ("`test`", "— check: `test` (S1)"),
                    ("**check:**", "— **check:** test (S1)"), ("_check: test_", "— _check: test_ (S1)"))
    # An underscore inside a word is no emphasis (ESC-893): each is still no check.
    R20_UNDERSCORE = (("check: test_suite", R20_LIST + " — check: test_suite (S1)\n"),
                      ("run_check: test", R20_LIST + " — run_check: test (S1)\n"))

    def r20_needs_check(self, out: str) -> None:
        """The "needs '— check: test'…" error on NFR-001, and no complaint about its number."""
        error = self.error_naming(out, CONSTRAINTS_PATH, "NFR-001", "needs", "check: test")
        self.assertNotIn("a number", error)

    def test_PLAN_002_S2_r20_a_dash_led_check_is_the_check_whatever_word_follows_and_ends_the_target(self):
        """Breaker round 20 (ESC-890, reopens ESC-667): since round 19 a `check:` counts only when a known check
        follows it, so `— check: tests` was plain text, the target's text went on, and a note right under it,
        `Also on the Grafana board; check: monitor`, became its check: a done story with no test passed in silence. A
        `check:` led by a dash (an em dash, an en dash, a hyphen with spaces) is always the target's check, whatever
        word follows, and it ends the target's text: an unknown word is the usual "needs '— check: test'…" error,
        and no note under it, indented or not, stands in for the check, not even one that reads `— check: test (S1)`."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # a test cites no NFR-001: a target read as monitor would pass in silence
        for word in self.R20_UNKNOWN:
            for indent in ("  ", ""):
                with self.subTest(word, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=f"{self.R20_LIST} — check: {word}\n{indent}{self.R20_NOTE}\n")
                    self.r20_needs_check(self.doctor())
        for case, dash in self.R20_DASHES:
            for note in ("Also on the Grafana board; check: monitor", "Reviewed each release; check: review"):
                with self.subTest(case, note=note):
                    self.constraints(old=NFR_1, new=f"{self.R20_LIST}{dash}check: tests\n  {note}\n")
                    self.r20_needs_check(self.doctor())
        for indent in ("  ", ""):
            with self.subTest("a note line `— check: test (S1)` stands in for nothing", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R20_LIST} — check: tests\n{indent}— check: test (S1)\n")
                self.r20_needs_check(self.doctor())
        with self.subTest("guard: an unknown dash-led check alone is the usual error"):
            self.constraints(old=NFR_1, new=f"{self.R20_LIST} — check: e2e\n")
            self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r20_a_plain_check_in_the_text_yields_to_a_dash_led_check_on_any_line(self):
        """Breaker round 20 (ESC-891): a plain `X check:` in the target's text (no dash before it) was taken for its
        check whenever a known word followed it. `Uptime check: monitor pings every 60 s — check: tests` then also
        complained of no number, and `Smoke check: test suite finishes in 5 min` turned its wrapped `— check: monitor
        (S1)` into a note. A plain `check:` is the check only when the target, across its continuation lines, has no
        dash-led check; a line that starts with `— check:` right under a target goes on with it; the number is read
        from the target's whole text before its check. Guards: the ESC-889 health check and a target whose only check
        is a plain `Backup check: review (S2)` keep their reading."""
        self.base()
        with self.subTest("Uptime check: monitor … — check: tests is the check error only"):
            self.constraints(old=NFR_1, new=self.R20_UPTIME)
            self.r20_needs_check(self.doctor())
        for indent in ("  ", ""):
            with self.subTest("Smoke check: test …, then — check: monitor (S1)", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R20_SMOKE}\n{indent}— check: monitor (S1)\n")
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for case, new in (("guard: the ESC-889 health check, then — check: monitor (S1)", self.R20_HEALTH),
                          ("guard: only a plain Backup check: review (S2)", self.R20_BACKUP)):
            with self.subTest(case):
                self.constraints(old=NFR_2, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-002")
                self.healthy(out)

    def test_PLAN_002_S2_r20_a_check_list_empty_after_its_brackets_goes_on_on_the_next_line(self):
        """Breaker round 20 (ESC-892): `— check: (k6 nightly)` with `test (S1)` on the next line was a false "needs
        '— check: test'…" error: the list was read as finished on its first line, though nothing but a bracketed
        group follows `check:`. A check list that is empty once its bracketed groups are dropped goes on on the next
        line, indented or not; an unknown word there is still the usual error."""
        self.base()
        for indent in ("  ", ""):
            for check in ("test", "monitor"):
                with self.subTest(check, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=f"{self.R20_BRACKETS}\n{indent}{check} (S1)\n")
                    out = self.doctor()
                    self.no_error_naming(out, "NFR-001")
                    self.healthy(out)
            with self.subTest("guard: an unknown word on the next line is the usual error", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R20_BRACKETS}\n{indent}hope (S1)\n")
                self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r20_markdown_emphasis_around_check_or_its_words_is_ignored(self):
        """Breaker round 20 (ESC-893): Markdown emphasis around the check keyword or its words, `— check: **test**
        (S1)`, `` — check: `test` (S1) ``, `— **check:** test (S1)` or `— _check: test_ (S1)`, was a false "needs
        '— check: test'…" error. The emphasis marks are ignored; an underscore inside a word (`test_suite`,
        `run_check:`) is no emphasis, so those are still no check."""
        self.base()
        for case, check in self.R20_EMPHASIS:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=f"{self.R20_LIST} {check}\n")
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for case, new in self.R20_UNDERSCORE:
            with self.subTest("guard: " + case):
                self.constraints(old=NFR_1, new=new)
                self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r20_both_doctor_copies_read_the_dash_led_check_brackets_and_emphasis(self):
        """Breaker round 20 (ESC-890 to ESC-893): both doctor copies read each case alike: an unknown dash-led check is
        the check error alone, whatever note follows; a plain `check:` yields to a dash-led one on its line or the
        next; an empty list after brackets goes on; emphasis is ignored. The guards keep their reading."""
        head = "# Constraints\n\n## Quality targets\n"
        error = "?"  # the needs-check error alone
        cases = [(f"ESC-890 {word}{dash}", f"{self.R20_LIST}{dash}check: {word}\n  {self.R20_NOTE}\n", "NFR-001", error)
                 for word in self.R20_UNKNOWN for dash in (" — ", " – ", " - ")]
        cases += [("ESC-890 lazy note", f"{self.R20_LIST} — check: tests\n{self.R20_NOTE}\n", "NFR-001", error),
                  ("ESC-890 note `— check: test (S1)`", f"{self.R20_LIST} — check: tests\n  — check: test (S1)\n",
                   "NFR-001", error),
                  ("ESC-891 Uptime", self.R20_UPTIME, "NFR-001", error),
                  ("ESC-891 Smoke", f"{self.R20_SMOKE}\n  — check: monitor (S1)\n", "NFR-001", "monitor"),
                  ("ESC-891 Smoke, lazy", f"{self.R20_SMOKE}\n— check: monitor (S1)\n", "NFR-001", "monitor"),
                  ("ESC-892", f"{self.R20_BRACKETS}\n  test (S1)\n", "NFR-001", "test"),
                  ("ESC-892, lazy", f"{self.R20_BRACKETS}\ntest (S1)\n", "NFR-001", "test")]
        cases += [(f"ESC-893 {case}", f"{self.R20_LIST} {check}\n", "NFR-001", "test")
                  for case, check in self.R20_EMPHASIS]
        cases += [("guard: the ESC-889 health check", self.R20_HEALTH, "NFR-002", "monitor"),
                  ("guard: only a plain Backup check: review (S2)", self.R20_BACKUP, "NFR-002", "review"),
                  ("guard: the ESC-667 note line", NFR_1 + "  Also watched, check: monitor\n", "NFR-001", "test")]
        cases += [(f"guard: {case}", new, "NFR-001", error) for case, new in self.R20_UNDERSCORE]
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target, nid, check in cases:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {nid: check}, target)
                    if check != error:
                        self.assertEqual(errors, [], target)
                        continue
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("needs '— check: test'", errors[0], target)
                    self.assertNotIn("a number", errors[0], target)

    def test_PLAN_002_S4_r20_a_check_read_past_a_plain_check_brackets_or_emphasis_keeps_qual_1(self):
        """Breaker round 20 (ESC-891 to ESC-893), end to end: a done story listing NFR-001 with no test citing it.
        `— check: test (S1)` wrapped under a target with a plain `Smoke check:` in its text, `test (S1)` wrapped
        after `— check: (k6 nightly)`, and an emphasised `test` each read as test and keep the QUAL-1 error; so does
        `— check: **test** (S1)` with the ESC-667 note line under it. Guard: the one-line ESC-889 health check reads
        test."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        for indent in ("  ", ""):
            with self.subTest("Smoke check: monitor …, then — check: test (S1)", indent=bool(indent)):
                self.constraints(old=NFR_1, new="- [NFR-001] [MUST] Smoke check: monitor pings finish in 5 min\n"
                                                f"{indent}— check: test (S1)\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
            with self.subTest("— check: (k6 nightly), then test (S1)", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R20_BRACKETS}\n{indent}test (S1)\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        for case, check in self.R20_EMPHASIS:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=f"{self.R20_LIST} {check}\n")
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("**test**, then the ESC-667 note line"):
            self.constraints(old=NFR_1, new=f"{self.R20_LIST} — check: **test** (S1)\n  Also watched, check: monitor\n")
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("guard: the one-line health check reads test"):
            self.constraints(old=NFR_1, new=self.r19_health("test (S1)", None))
            self.error_naming(self.doctor(), "NFR-001", "QUAL-1")

    # ── Breaker round 21 ──
    # The coordinator's rule set for finding a target's check (ESC-897 to ESC-900): a dash-led check is `check:` after
    # an em dash, an en dash, `--` (spaces or none, `--check:` too), `&mdash;`, `&ndash;` or a hyphen with spaces;
    # bracketed groups (any depth, an unclosed one to the end of the target's text) and `~~…~~` are dropped before
    # checks are looked for; among the dash-led checks the first one with a known word is the check, and dash-led
    # checks with no known word are the needs-check error that no plain `check:` or note stands in for; only a
    # dash-led check list continues on the next line.

    R21_LOGIN = "- [NFR-001] [MUST] Login p95 under 800 ms"
    R21_NOTE = "Also on the Grafana board; check: monitor"
    # The new separators before `check:` (ESC-897): `--` with spaces, with none, glued to check, and two HTML entities.
    R21_SEPARATORS = (("-- with spaces", " -- "), ("-- with no spaces", "--"), ("--check:", " --"),
                      ("&mdash;", " &mdash; "), ("&ndash;", " &ndash; "))
    R21_UPTIME_BRACKET = "- [NFR-001] [MUST] Uptime 99.9% — check: monitor (Datadog synthetic - check: every 5 min) (S1)\n"
    R21_ADR = R21_LOGIN + " (see ADR-7 — check: k6 script) — check: test (S1)\n"
    R21_STRIKE = R21_LOGIN + " ~~— check: monitor~~ — check: test (S1)\n"
    R21_PAYMENT = "- [NFR-001] [MUST] Payment webhooks are idempotent - check: no double charge across 1,000 replays " \
                  "— check: test (S1)\n"
    R21_TBD = "- [NFR-001] [MUST] Uptime 99.9%, check: (TBD)"

    def r21_wrapped_group(self, indent: str) -> str:
        """`— check: test` with a wrapped bracket line holding its own hyphen-led `check:` (ESC-898)."""
        return f"{self.R21_LOGIN} — check: test\n{indent}(k6 nightly - check: results in Grafana)\n"

    def test_PLAN_002_S2_r21_a_check_after_a_double_hyphen_or_a_dash_entity_is_dash_led(self):
        """Breaker round 21 (ESC-897, ESC-890 still open with `--`): `-- check: tests`, `--check: e2e`, `&mdash; check:
        tests` and `&ndash; check: tests` were not dash-led, so they read as plain text and a note right under the
        target, `Also on the Grafana board; check: monitor`, became its check: no error. A `check:` after `--` (spaces
        or none), `&mdash;` or `&ndash;` is dash-led like one after an em dash: an unknown word is the needs-check
        error and no note stands in for it."""
        self.base()
        for case, sep in self.R21_SEPARATORS:
            for indent in ("  ", ""):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=f"{self.R21_LOGIN}{sep}check: tests\n{indent}{self.R21_NOTE}\n")
                    self.r20_needs_check(self.doctor())
        for indent in ("  ", ""):
            with self.subTest("--check: e2e, then Alerting check: monitor", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R21_LOGIN} --check: e2e\n{indent}Alerting check: monitor\n")
                self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r21_checks_inside_brackets_or_strikethrough_never_count(self):
        """Breaker round 21 (ESC-898): a `check:` inside a bracketed group or a `~~…~~` strikethrough counted: `monitor
        (Datadog synthetic - check: every 5 min) (S1)`, `(see ADR-7 — check: k6 script) — check: test (S1)` and a
        wrapped note `(k6 nightly - check: results in Grafana)` were false needs-check errors, and `~~— check:
        monitor~~ — check: test (S1)` too. Groups (any depth) and strikethrough are dropped before checks are looked
        for; an unclosed group runs to the end of the target's text."""
        self.base()
        cases = [("a check inside the check list's bracket", self.R21_UPTIME_BRACKET),
                 ("a bracketed check before the real one", self.R21_ADR),
                 ("a struck check before the real one", self.R21_STRIKE),
                 ("an unclosed group after the check list", f"{self.R21_LOGIN} — check: monitor (see ADR-7 — check: test\n")]
        cases += [("a wrapped bracket line with its own check", self.r21_wrapped_group(indent)) for indent in ("  ", "")]
        for case, new in cases:
            with self.subTest(case, target=new):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        with self.subTest("an unclosed group hides the only check: the needs-check error"):
            self.constraints(old=NFR_1, new=f"{self.R21_LOGIN} (see ADR-7 — check: test\n")
            self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r22_an_unknown_dash_led_check_is_the_error_even_before_a_known_one(self):
        """Breaker round 21 (ESC-899) made the first dash-led check with a known word the check, so `Payment webhooks
        are idempotent - check: no double charge across 1,000 replays — check: test` read as test. Leo's fail-safe
        decision (2026-12-05, after breaker round 22, ESC-903 to ESC-905) replaced that rule and this test's old
        verdict: every dash-led check must name test, monitor or review, so the unknown `no double charge …` check is
        the needs-check error naming it, and the 1,000 in the target's text means no "needs a number". Guard: dash-led
        checks with no known word are still the needs-check error."""
        self.base()
        with self.subTest("- check: no double charge …, then — check: test"):
            self.constraints(old=NFR_1, new=self.R21_PAYMENT)
            out = self.doctor()
            self.r22_fail_safe(out, "NFR-001", "no double charge")
        with self.subTest("guard: two dash-led checks, neither known"):
            self.constraints(old=NFR_1, new=f"{self.R21_LOGIN} — check: tests — check: e2e\n")
            self.r20_needs_check(self.doctor())

    def test_PLAN_002_S2_r21_a_plain_check_with_only_brackets_pulls_in_no_note(self):
        """Breaker round 21 (ESC-900): `Uptime 99.9%, check: (TBD)` went on on the next line, as the ESC-892 rule lets
        an empty bracket-only list go on, so `Grafana check: monitor` under it became its check. Only a dash-led check
        list goes on that way; a plain `check:` never pulls in a following note, so this is the needs-check error.
        Guard: the dash-led `— check: (TBD)` with `monitor (S1)` on the next line still reads monitor."""
        self.base()
        for indent in ("  ", ""):
            with self.subTest("check: (TBD), then Grafana check: monitor", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R21_TBD}\n{indent}Grafana check: monitor\n")
                self.r20_needs_check(self.doctor())
            with self.subTest("guard: — check: (TBD), then monitor (S1)", indent=bool(indent)):
                self.constraints(old=NFR_1, new=f"{self.R21_LOGIN} — check: (TBD)\n{indent}monitor (S1)\n")
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S2_r21_both_doctor_copies_read_dash_separators_groups_and_known_checks(self):
        """Breaker round 21 (ESC-897 to ESC-900): both doctor copies read each case alike; the coordinator's own cases
        read as given. Leo's fail-safe decision (2026-12-05, after breaker round 22, ESC-903 to ESC-905) replaced
        round 21's "the first known dash-led check wins": the ESC-899 Payment case, an unknown dash-led check before
        `— check: test`, is now the needs-check error, and `-- check: test` with a `— check: monitor` line under it
        reads test (the line is a note, or the union of two known checks, which holds test)."""
        head = "# Constraints\n\n## Quality targets\n"
        error = "?"  # the needs-check error alone
        cases = [(f"ESC-897 {case}{', lazy' * (not indent)}",
                  f"{self.R21_LOGIN}{sep}check: tests\n{indent}{self.R21_NOTE}\n", "NFR-001", error)
                 for case, sep in self.R21_SEPARATORS for indent in ("  ", "")]
        cases += [("ESC-897 --check: e2e", f"{self.R21_LOGIN} --check: e2e\n  Alerting check: monitor\n", "NFR-001", error),
                  ("ESC-897 -- check: test, then — check: monitor",
                   f"{self.R21_LOGIN} -- check: test\n  — check: monitor\n", "NFR-001", "test"),
                  ("ESC-897 -- check: test, then — check: monitor, lazy",
                   f"{self.R21_LOGIN} -- check: test\n— check: monitor\n", "NFR-001", "test"),
                  ("ESC-898 bracket in the check list", self.R21_UPTIME_BRACKET, "NFR-001", "monitor"),
                  ("ESC-898 bracketed check first", self.R21_ADR, "NFR-001", "test"),
                  ("ESC-898 wrapped bracket line", self.r21_wrapped_group("  "), "NFR-001", "test"),
                  ("ESC-898 wrapped bracket line, lazy", self.r21_wrapped_group(""), "NFR-001", "test"),
                  ("ESC-898 strikethrough", self.R21_STRIKE, "NFR-001", "test"),
                  ("ESC-898 unclosed group after the list",
                   f"{self.R21_LOGIN} — check: monitor (see ADR-7 — check: test\n", "NFR-001", "monitor"),
                  ("ESC-898 unclosed group hides the only check", f"{self.R21_LOGIN} (see ADR-7 — check: test\n",
                   "NFR-001", error),
                  ("ESC-899 Payment, now the fail-safe error",
                   "- [NFR-004] [MUST] Payment webhooks are idempotent - check: no double charge "
                   "across 1,000 replays — check: test (S3)\n", "NFR-004", error),
                  ("ESC-899 guard: no known dash-led check", f"{self.R21_LOGIN} — check: tests — check: e2e\n",
                   "NFR-001", error),
                  ("ESC-900 check: (TBD)", f"{self.R21_TBD}\n  Grafana check: monitor\n", "NFR-001", error),
                  ("ESC-900 check: (TBD), lazy", f"{self.R21_TBD}\nGrafana check: monitor\n", "NFR-001", error),
                  ("guard: the ESC-892 dash-led bracket-only list", f"{self.R21_LOGIN} — check: (TBD)\n  monitor (S1)\n",
                   "NFR-001", "monitor")]
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target, nid, check in cases:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {nid: check}, target)
                    if check != error:
                        self.assertEqual(errors, [], target)
                        continue
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("needs '— check: test'", errors[0], target)
                    self.assertNotIn("a number", errors[0], target)

    def test_PLAN_002_S4_r22_a_check_read_past_brackets_or_strikethrough_keeps_qual_1_an_unknown_one_is_the_error(self):
        """Breaker round 21 (ESC-897, ESC-898), end to end: a done story listing NFR-001 with no test citing it.
        `-- check: test` with `— check: monitor` wrapped under it read as monitor, so QUAL-1 was silent; a test after a
        bracketed or struck check, or after a wrapped bracket line, was a false needs-check error instead of QUAL-1.
        Each reads as test and keeps the QUAL-1 error. Round 21 (ESC-899) also read a test after an unknown dash-led
        check; Leo's fail-safe decision (2026-12-05, after breaker round 22, ESC-903 to ESC-905) replaced that: the
        unknown check is the needs-check error, which no later `— check: test` rescues."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        cases = [(f"-- check: test, then — check: monitor{', lazy' * (not indent)}",
                  f"{self.R21_LOGIN} -- check: test\n{indent}— check: monitor\n") for indent in ("  ", "")]
        cases += [("a bracketed check first", self.R21_ADR), ("strikethrough", self.R21_STRIKE),
                  ("a wrapped bracket line", self.r21_wrapped_group("  ")),
                  ("a wrapped bracket line, lazy", self.r21_wrapped_group(""))]
        for case, new in cases:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), "NFR-001", "QUAL-1")
        with self.subTest("an unknown dash-led check, then — check: test: the fail-safe error"):
            self.constraints(old=NFR_1, new=self.R21_PAYMENT)
            self.r22_fail_safe(self.doctor(), "NFR-001", "no double charge")

    # ── Breaker round 22 ──
    # Leo's fail-safe decision (2026-12-05), which replaces round 21's "the first dash-led check with a known word wins"
    # (ESC-899): a target passes only when its check is unambiguous. Its text is its first line plus the continuation
    # lines read as before, groups and strikethrough blanked (ESC-898); every dash-led check in it must name test,
    # monitor or review, or the target is the needs-check error, which names the check and says to write it once; a
    # note never supplies the check; several known dash-led checks are their union; a plain `check:` is the fallback
    # only with no dash-led check; the number is read from the whole text (ESC-903 to ESC-905).

    R22_HINT = "write the check once, as '— check: test|monitor|review'"
    R22_ANSWERS = "- [NFR-001] [MUST] Answers within 800 ms"
    R22_UNTIL = "Until then: uptime alert — check: monitor"
    R22_OPS = "(Ops) until the load test exists — check: monitor"
    # ESC-899's prose shape, on one line and wrapped (ESC-904): its number sits after the first dash.
    R22_PAYMENT = "- [NFR-004] [MUST] Payment webhooks are idempotent - check: no double charge across 1,000 replays " \
                  "— check: test (S3)\n"
    R22_WRAPPED = "- [NFR-004] [MUST] Payment webhooks are idempotent -- check: no double charge within 24 h\n" \
                  "{indent}— check: test (S1)\n"
    R22_PROSE = (("one line", R22_PAYMENT), ("wrapped", R22_WRAPPED.format(indent="  ")),
                 ("wrapped, lazy", R22_WRAPPED.format(indent="")))
    # Two known dash-led checks, in both orders (ESC-905): their union, which holds test.
    R22_UNION = (("test, then monitor", f"{R22_ANSWERS} — check: test — check: monitor (S1)\n"),
                 ("monitor, then test", f"{R22_ANSWERS} — check: monitor — check: test (S1)\n"))

    def r22_noted(self) -> list[tuple[str, str, tuple[str, ...]]]:
        """A placeholder or misspelled first check with a known one after it, on its line or on a line under it
        (ESC-903): (case, target, the words the error must name). An empty, dotted, dashed or struck-out check has no
        words to name."""
        cases = [(f"— check: {check}{', lazy' * (not indent)}",
                  f"{self.R22_ANSWERS} — check: {check}\n{indent}{self.R22_UNTIL}\n", ())
                 for check in ("(TBD)", "...", "-", "~~test~~") for indent in ("  ", "")]
        return cases + [
            ("— check: TBD (S1), then (Ops) …", f"{self.R22_ANSWERS} — check: TBD (S1)\n  {self.R22_OPS}\n",
             ("TBD",)),
            ("— check: tests (S1), then (Ops) …", f"{self.R22_ANSWERS} — check: tests (S1)\n  {self.R22_OPS}\n",
             ("tests",)),
            ("— check: tests (see below, closed on the next line",
             f"{self.R22_ANSWERS} — check: tests (see below\n  for the plan) — check: monitor\n", ("tests",)),
            ("— check: e2e — fallback - check: monitor",
             f"{self.R22_ANSWERS} — check: e2e — fallback - check: monitor\n", ("e2e",))]

    def r22_fail_safe(self, out: str, nid: str, *names: str) -> str:
        """The needs-check error on `nid` that names its unknown check (`names`) and holds the "write the check once"
        hint, and no complaint about its number."""
        error = self.error_naming(out, CONSTRAINTS_PATH, nid, "needs", self.R22_HINT)
        for name in names:
            self.assertIn(name, error, "the error names the check that has no known word")
        self.assertEqual([e for e in errors_in(out) if nid in e and "a number" in e], [], out)
        return error

    def test_PLAN_002_S2_r22_a_note_never_stands_in_for_a_misspelled_or_placeholder_check(self):
        """Breaker round 22 (ESC-903, a regression from ESC-899): with "the first dash-led check with a known word
        wins", a placeholder or misspelled check (`(TBD)`, `...`, `-`, `~~test~~`, `TBD (S1)`, `tests (S1)`, `tests
        (see below`, `e2e`) gave way to a `— check: monitor` that a note under the target, or the same line, held: the
        target read as monitor, so a done story with no test passed in silence. Leo's fail-safe rule: every dash-led
        check in the target's text must name test, monitor or review, else the needs-check error, which names the
        check, says to write it once, and no other check rescues."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # a test cites no NFR-001: a target read as monitor would pass in silence
        for case, new, names in self.r22_noted():
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.r22_fail_safe(self.doctor(), "NFR-001", *names)

    def test_PLAN_002_S2_r22_an_unknown_dash_led_check_names_itself_and_the_number_is_read_from_the_whole_text(self):
        """Breaker round 22 (ESC-904): ESC-899's prose shape, `Payment webhooks are idempotent - check: no double
        charge across 1,000 replays — check: test (S3)`, and its wrapped form, `-- check: no double charge within 24 h`
        with `— check: test (S1)` under it, indented or not. The first read as test, the second was the needs-check
        error plus a false "needs a number" (the 24 h sat after the first dash). Under Leo's fail-safe rule both are
        the needs-check error naming the `no double charge` check, with the "write the check once" hint, and neither
        complains of a number: the number is read from the target's whole text."""
        self.base()
        for case, new in self.R22_PROSE:
            with self.subTest(case):
                self.constraints(old=NFR_3, new=NFR_3 + new)
                self.r22_fail_safe(self.doctor(), "NFR-004", "no double charge")

    def test_PLAN_002_S4_r22_several_known_dash_led_checks_are_their_union(self):
        """Breaker round 22 (ESC-905), end to end: a done story listing NFR-001 with no test citing it. Of two known
        dash-led checks only the first counted, so `— check: monitor — check: test (S1)` read as monitor and QUAL-1
        stayed silent. Several dash-led checks that all name known words are their union: test plus monitor, in
        either order, keeps the QUAL-1 error and no other."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        for case, new in self.R22_UNION:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.error_naming(out, "NFR-001", "QUAL-1")
                self.assertEqual([e for e in errors_in(out) if CONSTRAINTS_PATH in e], [], out)

    def test_PLAN_002_S2_r22_both_doctor_copies_apply_the_fail_safe_rule(self):
        """Breaker round 22 (ESC-903 to ESC-905): both doctor copies read each case alike. A placeholder or misspelled
        dash-led check, with a known one after it on its line or under it, and ESC-899's prose shape, one line or
        wrapped, are one needs-check error naming the check, with the hint and no number complaint; two known
        dash-led checks are their union, which holds test."""
        head = "# Constraints\n\n## Quality targets\n"
        cases = [(case, new, "NFR-001", names) for case, new, names in self.r22_noted()]
        cases += [(f"prose, {case}", new, "NFR-004", ("no double charge",)) for case, new in self.R22_PROSE]
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target, nid, names in cases:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {nid: "?"}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    for word in ("needs", self.R22_HINT, *names):
                        self.assertIn(word, errors[0], target)
                    self.assertNotIn("a number", errors[0], target)
            for case, target in self.R22_UNION:
                with self.subTest(f"union, {case}", doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": "test"}, target)
                    self.assertEqual(errors, [], target)

    # ── Breaker round 23 ──
    # Within Leo's fail-safe decision (round 22): the number rule reads the whole target text with its bracketed
    # groups (any depth, source notes too), its `~~…~~` struck text and the text of every check list blanked (ESC-921);
    # once a target's text holds a plain `check:`, whatever word follows it, a following line joins the target only
    # if it starts with a dash-led `— check:` (ESC-922).

    R23_FAST = "- [NFR-001] [MUST] Pages load fast"
    # Targets whose only digits sit in a bracket, in struck text or in a check list (ESC-921): (case, target, check).
    R23_NO_NUMBER = (("(e2e) after the check", "- [NFR-001] [MUST] Login works offline — check: test (e2e)\n", "test"),
                     ("(p95) after the check", R23_FAST + " — check: monitor (p95)\n", "monitor"),
                     ("(k6)", R23_FAST + " — check: test (k6)\n", "test"),
                     ("(see ADR-7)", R23_FAST + " — check: test (see ADR-7)\n", "test"),
                     ("(PLAN-002.S1)", R23_FAST + " — check: test (PLAN-002.S1)\n", "test"),
                     ("(S1, interview 2)", R23_FAST + " — check: test (S1, interview 2)\n", "test"),
                     ("a nested bracket", R23_FAST + " — check: test (k6 (nightly run 2))\n", "test"),
                     ("(Stripe webhook retried 3x)",
                      "- [NFR-001] [MUST] Checkout is idempotent — check: test (Stripe webhook retried 3x)\n", "test"),
                     ("~~800 ms~~ struck out",
                      "- [NFR-001] [MUST] Answers within ~~800 ms~~ a time ops will set — check: test (S1)\n", "test"))
    # Guards: a number in the target's own text, on its first line or wrapped before the check.
    R23_NUMBERED = (("800 ms at p95 before the check",
                     "- [NFR-001] [MUST] Answers within 800 ms at p95 — check: test (S1)\n"),
                    ("800 ms on the wrapped line",
                     "- [NFR-001] [MUST] The day's bookings list answers\n  within 800 ms at p95 — check: test (S1)\n"))
    # A plain `check:` with an unknown word, and a note under it holding a dash-led check (ESC-922).
    R23_PLAIN = (("Check: TBD", "- [NFR-001] [MUST] Pages load in 800 ms. Check: TBD"),
                 ("; check: tests", "- [NFR-001] [MUST] Pages load in 800 ms; check: tests"))
    R23_NOTE = "Grafana alert — check: monitor"
    # Guards: a plain wrap with no `check:` on its first line goes on, whatever starts the next line, and a plain
    # `Backup check: review` is the check.
    R23_WRAP = "- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95\n" \
               "  daily list — check: test (S1)\n"
    R23_BACKUP = "- [NFR-001] [MUST] Backups run every 6 h, Backup check: review (S2)\n"

    def r23_needs_number(self, out: str) -> None:
        """The "needs a number" error on NFR-001, and no complaint about its check."""
        error = self.error_naming(out, CONSTRAINTS_PATH, "NFR-001", "needs", "a number")
        self.assertNotIn("check: test", error)

    def test_PLAN_002_S2_r23_brackets_struck_text_and_check_words_never_supply_the_number(self):
        """Breaker round 23 (ESC-921, a regression from ESC-904): once the number was read from the target's whole
        text, a digit in a bracket after the check (`(e2e)`, `(p95)`, `(k6)`, `(see ADR-7)`, `(PLAN-002.S1)`, `(S1,
        interview 2)`, `(Stripe webhook retried 3x)`) or in struck text (`~~800 ms~~`) stood in for the target's
        number, so a target with none passed. Bracketed groups at any depth, struck text and every check list are
        blanked before the number is looked for: each is the "needs a number" error. Guards: a number in the target's
        own text, on its first line or wrapped before the check, passes."""
        self.base()
        for case, new, _ in self.R23_NO_NUMBER:
            with self.subTest(case, target=new):
                self.constraints(old=NFR_1, new=new)
                self.r23_needs_number(self.doctor())
        for case, new in self.R23_NUMBERED:
            with self.subTest(f"guard: {case}"):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)

    def test_PLAN_002_S2_r23_a_note_never_supplies_the_check_through_a_plain_check(self):
        """Breaker round 23 (ESC-922): a target whose text holds a plain `check:` with an unknown word, `Pages load in
        800 ms. Check: TBD` or `; check: tests`, pulled in the note under it, `Grafana alert — check: monitor`, so it
        read as monitor and a done story with no test passed in silence. Once a target's text holds a plain
        `check:`, a following line joins it only if it starts with a dash-led `— check:`: these are the needs-check
        error. Guards: the ESC-889 `Health check: …` with `— check: monitor (S1)` under it, a plain wrap with no
        `check:` on its first line and `daily list — check: test (S1)` under it, and `Backup check: review (S2)`."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # a test cites no NFR-001: a target read as monitor would pass in silence
        for case, first in self.R23_PLAIN:
            for indent in ("  ", ""):
                with self.subTest(case, indent=bool(indent)):
                    self.constraints(old=NFR_1, new=f"{first}\n{indent}{self.R23_NOTE}\n")
                    self.r20_needs_check(self.doctor())
        guards = [("the ESC-889 health check", self.r19_health("monitor (S1)", "  ")),
                  ("a plain wrap, then daily list — check: test (S1)", self.R23_WRAP)]
        for case, new in guards:
            with self.subTest(f"guard: {case}"):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.assertEqual([e for e in errors_in(out) if CONSTRAINTS_PATH in e], [], out)
        with self.subTest("guard: Backup check: review (S2) reads review"):
            found, errors = self.doctor_targets("# Constraints\n\n## Quality targets\n" + self.R23_BACKUP, DOCTOR)
            self.assertEqual((found, errors), ({"NFR-001": "review"}, []))

    def test_PLAN_002_S2_r23_both_doctor_copies_blank_brackets_for_the_number_and_join_no_note(self):
        """Breaker round 23 (ESC-921, ESC-922): both doctor copies read each case alike. A target whose only digits
        are in a bracket, struck text or a check list is one "needs a number" error with its check read; a plain
        `check:` with an unknown word and a note under it is one needs-check error. The guards read as given with no
        error."""
        head = "# Constraints\n\n## Quality targets\n"
        plain = [(f"{case}{', lazy' * (not indent)}", f"{first}\n{indent}{self.R23_NOTE}\n")
                 for case, first in self.R23_PLAIN for indent in ("  ", "")]
        guards = [(case, new, "test") for case, new in self.R23_NUMBERED]
        guards += [("the ESC-889 health check", self.r19_health("monitor (S1)", "  "), "monitor"),
                   ("a plain wrap, then daily list", self.R23_WRAP, "test"),
                   ("Backup check: review", self.R23_BACKUP, "review")]
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            copy = doctor.relative_to(REPO).as_posix()
            for case, target, check in self.R23_NO_NUMBER:
                with self.subTest(f"no number, {case}", doctor=copy):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": check}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("a number", errors[0], target)
                    self.assertNotIn("check: test", errors[0], target)
            for case, target in plain:
                with self.subTest(f"plain check, {case}", doctor=copy):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": "?"}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("needs '— check: test'", errors[0], target)
                    self.assertNotIn("a number", errors[0], target)
            for case, target, check in guards:
                with self.subTest(f"guard: {case}", doctor=copy):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": check}, target)
                    self.assertEqual(errors, [], target)

    # ── Breaker round 24 ──
    # Leo's refinement of ESC-922, inside the fail-safe decision: the "only a `— check:` line may join" rule holds only
    # for a plain `check:` that is not counted (its next word, brackets skipped, is not test, monitor or review, and it
    # does not end the line). A counted plain check wraps with every continuation rule, as dash-led checks do (ESC-923).
    # The ambiguous wrap stays the needs-check error, whose message names the plain check and the fix (ESC-924).
    # Numeric dash entities, `<del>`/`<s>` text and footnote markers never supply the number; numeric dash entities
    # lead a check; a number inside brackets is named as such in the error (ESC-925).

    R24_PAGES = "- [NFR-001] [MUST] Pages load within 800 ms"
    # A counted plain check wrapped onto the next line: (case, first line, next line). Each reads test.
    R24_WRAPPED = (("Check: monitor, / test (S1)", R24_PAGES + ". Check: monitor,", "test (S1)"),
                   ("; check: monitor and / test (S1)", R24_PAGES + "; check: monitor and", "test (S1)"),
                   ("check: monitor / and test (S1)", R24_PAGES + "; check: monitor", "and test (S1)"),
                   ("check: monitor / (Grafana p95 alert) and test (S1)", R24_PAGES + "; check: monitor",
                    "(Grafana p95 alert) and test (S1)"),
                   ("check: monitor (Grafana / p95 alert) and test (S1)", R24_PAGES + "; check: monitor (Grafana",
                    "p95 alert) and test (S1)"),
                   ("Check: review and / test (S1)", R24_PAGES + ". Check: review and", "test (S1)"),
                   ("check: at the line end / test (S1)", R24_PAGES + "; check:", "test (S1)"))
    R24_HEALTH = "- [NFR-001] [MUST] Health check: GET /health answers within 200 ms at p95 for every\n" \
                 "  region — check: monitor (S1)\n"
    R24_HINT = ("start the next line with '— check:'", "keep the check on the target's first line")
    R24_FAST = "- [NFR-001] [MUST] Pages load fast"
    # Targets whose only digits sit in a numeric dash entity, `<del>`/`<s>` text or a footnote marker: (case, target).
    R24_NO_NUMBER = (("&#8212;", R24_FAST + " &#8212; check: test (S1)\n"),
                     ("&#x2014;", R24_FAST + " &#x2014; check: test (S1)\n"),
                     ("<del>800 ms</del>",
                      "- [NFR-001] [MUST] Pages load within <del>800 ms</del> a time ops will set — check: test (S1)\n"),
                     ("<s>800 ms</s>",
                      "- [NFR-001] [MUST] Pages load within <s>800 ms</s> a time ops will set — check: test (S1)\n"),
                     ("[^1]", R24_FAST + "[^1] — check: test (S1)\n"))
    # A numeric dash entity leads a check (ESC-897): with a later dash-led check, the two are their union.
    R24_ENTITY_DASH = (("&#8212;", R24_PAGES + " &#8212; check: test — check: monitor (S1)\n"),
                       ("&#x2014;", R24_PAGES + " &#x2014; check: test — check: monitor (S1)\n"))
    R24_BRACKETED = "- [NFR-001] [MUST] Checkout responds fast (p95 under 800 ms) — check: test (S1)\n"

    def r24_wrapped(self, indent: str) -> list[tuple[str, str]]:
        return [(f"{case}{', lazy' * (not indent)}", f"{first}\n{indent}{rest}\n")
                for case, first, rest in self.R24_WRAPPED]

    def test_PLAN_002_S4_r24_a_counted_plain_check_wraps_like_a_dash_led_one(self):
        """Breaker round 24 (ESC-923, a regression from ESC-922): a plain `check:` whose next word is known, or which
        ends the line, cut the target at its line end, so `Check: monitor,` / `test (S1)`, `check: monitor and` /
        `test (S1)`, `check: monitor` / `and test (S1)`, `check: monitor` / `(Grafana p95 alert) and test (S1)`, `check:
        monitor (Grafana` / `p95 alert) and test (S1)` read as monitor and `Check: review and` / `test (S1)` as review:
        QUAL-1 stayed silent on a done story with no test. `…800 ms; check:` / `test (S1)` was a false needs-check
        error. A counted plain check wraps with every continuation rule, as a dash-led one does: each reads test and
        keeps the QUAL-1 error, indented or not."""
        self.base()
        self.done("BOOK-001", JRN_TEST)  # the journey is walked: only QUAL-1 is at stake
        for case, new in self.r24_wrapped("  ") + self.r24_wrapped(""):
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.error_naming(out, "NFR-001", "QUAL-1")
                self.assertEqual([e for e in errors_in(out) if CONSTRAINTS_PATH in e], [], out)

    def test_PLAN_002_S2_r24_both_doctor_copies_wrap_a_counted_plain_check(self):
        """Breaker round 24 (ESC-923): both doctor copies read each wrapped counted plain check as test (monitor plus
        test, review plus test, or test alone), with no error."""
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target in self.r24_wrapped("  ") + self.r24_wrapped(""):
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    self.assertEqual(self.doctor_targets(head + target, doctor), ({"NFR-001": "test"}, []), target)

    def test_PLAN_002_S2_r24_guard_an_uncounted_plain_check_still_joins_only_a_dash_led_line(self):
        """Breaker round 24, guard (ESC-922 kept): a plain `check:` with an unknown word, `Check: TBD` or `; check:
        tests`, with `Grafana alert — check: monitor` under it, indented or not, is still one needs-check error in both
        doctor copies; the ESC-889 `Health check: GET …` with `— check: monitor (S1)` under it still reads monitor."""
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            copy = doctor.relative_to(REPO).as_posix()
            for case, first in self.R23_PLAIN:
                for indent in ("  ", ""):
                    with self.subTest(case, indent=bool(indent), doctor=copy):
                        found, errors = self.doctor_targets(head + f"{first}\n{indent}{self.R23_NOTE}\n", doctor)
                        self.assertEqual(found, {"NFR-001": "?"})
                        self.assertEqual(len(errors), 1, errors)
                        self.assertIn("needs '— check: test'", errors[0])
            with self.subTest("the ESC-889 health check", doctor=copy):
                found = self.doctor_targets(head + self.r19_health("monitor (S1)", "  "), doctor)
                self.assertEqual(found, ({"NFR-001": "monitor"}, []))

    def test_PLAN_002_S2_r24_an_ambiguous_wrap_names_the_plain_check_and_the_fix(self):
        """Breaker round 24 (ESC-924): `Health check: GET /health answers within 200 ms at p95 for every` with `region
        — check: monitor (S1)` under it is ambiguous, like `Check: TBD` with a note, and stays the needs-check error
        (fail-safe). The error said only "needs '— check: test'…", so the writer could not see why a target with a
        check failed. It names the plain check it stopped at and the fix: start the next line with `— check:` or keep
        the check on the target's first line. Both doctor copies alike."""
        self.base()
        self.constraints(old=NFR_1, new=self.R24_HEALTH)
        error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "needs")
        for words in ("Health check: GET", *self.R24_HINT):
            self.assertIn(words, error)
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            with self.subTest(doctor=doctor.relative_to(REPO).as_posix()):
                found, errors = self.doctor_targets(head + self.R24_HEALTH, doctor)
                self.assertEqual(found, {"NFR-001": "?"})
                self.assertEqual(len(errors), 1, errors)
                for words in ("needs '— check: test'", "Health check: GET", *self.R24_HINT):
                    self.assertIn(words, errors[0])

    def test_PLAN_002_S2_r24_dash_entities_struck_html_and_footnotes_never_supply_the_number(self):
        """Breaker round 24 (ESC-925): a target with no number of its own passed when its only digits sat in a numeric
        dash entity (`&#8212;`, `&#x2014;`), in `<del>…</del>` or `<s>…</s>` struck text, or in a footnote marker
        (`[^1]`). Each is blanked before the number is read, as brackets and `~~…~~` are (ESC-921): the "needs a
        number" error with the check read as test, in both doctor copies."""
        self.base()
        for case, new in self.R24_NO_NUMBER:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.r23_needs_number(self.doctor())
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target in self.R24_NO_NUMBER:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": "test"}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("a number", errors[0], target)

    def test_PLAN_002_S2_r24_a_numeric_dash_entity_leads_a_check(self):
        """Breaker round 24 (ESC-925): `&#8212;` and `&#x2014;` are dash separators, as `&mdash;` is (ESC-897), so
        `800 ms &#8212; check: test — check: monitor (S1)` holds two dash-led checks, their union test, not the plain
        fallback's monitor. Both doctor copies alike."""
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target in self.R24_ENTITY_DASH:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    self.assertEqual(self.doctor_targets(head + target, doctor), ({"NFR-001": "test"}, []), target)

    def test_PLAN_002_S2_r24_a_number_inside_brackets_is_named_in_the_error(self):
        """Breaker round 24 (ESC-925): `Checkout responds fast (p95 under 800 ms) — check: test (S1)` stays the "needs
        a number" error, since a bracket never holds the target's number (ESC-921), but the error did not say so, and
        800 ms is in plain sight. The error adds that numbers inside brackets do not count. Both doctor copies alike."""
        self.base()
        self.constraints(old=NFR_1, new=self.R24_BRACKETED)
        out = self.doctor()
        self.r23_needs_number(out)
        self.assertIn("inside brackets", self.error_naming(out, CONSTRAINTS_PATH, "NFR-001", "a number"))
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            with self.subTest(doctor=doctor.relative_to(REPO).as_posix()):
                found, errors = self.doctor_targets(head + self.R24_BRACKETED, doctor)
                self.assertEqual(found, {"NFR-001": "test"})
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("a number", errors[0])
                self.assertIn("inside brackets", errors[0])

    # ── Breaker round 25 ──
    # Leo's decisions. The ESC-924 hint shows whenever the target holds an uncounted plain `check:`, read no dash-led
    # check, and one of its following lines (up to the next list item, heading or blank line) holds a dash-led
    # `— check:`, however many lines down (ESC-926). Before the number is read, `~~…~~` wrapped across the target's
    # lines is blanked (ESC-927), and so are id-shaped tokens (letters, a dash, digits: `ESC-012`) and bare URLs
    # (ESC-928); `<s>` and `<del>` are blanked only as matched pairs, each opening tag with its nearest closing one, so
    # an unclosed opening tag is plain text (ESC-929).

    R25_HEALTH = ("- [NFR-001] [MUST] The health check: GET /health answers 200 within 1 s from",
                  "every region, measured each minute by the external uptime",
                  "probe — check: monitor (S1)")
    R25_HINT = "start the next line with '— check:'"
    # Targets whose only digits sit in `~~…~~` wrapped across lines, an id-shaped token or a bare URL: (case, target).
    R25_NO_NUMBER = (("~~…~~ wrapped across two lines",
                      "- [NFR-001] [MUST] Pages answer fast ~~within 800 ms at\n  p95~~ — check: test (S1)\n"),
                     ("ESC-012", "- [NFR-001] [MUST] A card is never charged twice, see ESC-012 — check: test (S1)\n"),
                     ("BOOK-004 and PLAN-002",
                      "- [NFR-001] [MUST] Bookings never overlap, as BOOK-004 and PLAN-002 say — check: test (S1)\n"),
                     ("a bare URL",
                      "- [NFR-001] [MUST] Pages load fast, as https://status.example.com/slo2 says — check: test (S1)\n"))
    # Guard: `p95` has no dash, so it is no id; the target's 800 ms counts.
    R25_P95 = "- [NFR-001] [MUST] Pages load at p95 under 800 ms — check: test (S1)\n"
    # An unclosed `<s>` before the number, and a later `<s>old</s>` pair: the pair hides only `old`.
    R25_UNCLOSED = "- [NFR-001] [MUST] Pages load <s>fast within 800 ms, unlike the <s>old</s> site — check: test (S1)\n"

    def r25_health(self, indent: str) -> str:
        first, second, third = self.R25_HEALTH
        return f"{first}\n{indent}{second}\n{indent}{third}\n"

    def test_PLAN_002_S2_r25_the_ambiguous_wrap_hint_shows_however_many_lines_down_the_dash_led_check_is(self):
        """Breaker round 25 (ESC-926): the ESC-924 hint showed only when the dash-led check sat on the line right under
        the target. `The health check: GET /health answers 200 within 1 s from` / `every region, …` / `probe — check:
        monitor (S1)`, indented or not, is the needs-check error with no word on the plain check or the fix. The hint
        shows whenever the target holds an uncounted plain `check:`, read no dash-led check, and a following line up to
        the next list item, heading or blank line holds a dash-led `— check:`. The verdict stays the needs-check error;
        its message names the plain check (`health check: GET`) and the fix. Both doctor copies alike."""
        self.base()
        head = "# Constraints\n\n## Quality targets\n"
        for indent in ("  ", ""):
            target = self.r25_health(indent)
            with self.subTest(lazy=not indent):
                self.constraints(old=NFR_1, new=target)
                error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "needs")
                for words in ("needs '— check: test'", "health check: GET", self.R25_HINT):
                    self.assertIn(words, error)
            for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
                with self.subTest(lazy=not indent, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(head + target, doctor)
                    self.assertEqual(found, {"NFR-001": "?"})
                    self.assertEqual(len(errors), 1, errors)
                    for words in ("needs '— check: test'", "health check: GET", self.R25_HINT):
                        self.assertIn(words, errors[0])

    def test_PLAN_002_S2_r25_wrapped_strikethrough_ids_and_urls_never_supply_the_number(self):
        """Breaker round 25 (ESC-927, ESC-928): a target with no number of its own passed when its only digits sat in
        `~~…~~` struck text wrapped across its lines (`~~within 800 ms at` / `p95~~`), in an id-shaped token (`ESC-012`,
        `BOOK-004`, `PLAN-002`) or in a bare URL. Each is blanked before the number is read: the "needs a number" error
        with the check read as test, in both doctor copies. Guard: `p95 under 800 ms` passes, as `p95` has no dash.
        Updated in breaker round 26 (ESC-937): only known ids are blanked, a story id among them when its epic has a
        story in backlog/stories. The fixture now holds a PLAN story next to the BOOK ones, and the probe project of
        the doctor-copy checks holds a BOOK and a PLAN story, so `BOOK-004` and `PLAN-002` stay known ids and the
        expectation is unchanged."""
        self.base()
        self.story("PLAN-001", '["SC-001"]')  # PLAN-002 is a story id: its epic has a story (ESC-937)
        for case, new in self.R25_NO_NUMBER:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.r23_needs_number(self.doctor())
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            copy = doctor.relative_to(REPO).as_posix()
            for case, target in self.R25_NO_NUMBER:
                with self.subTest(case, doctor=copy):
                    found, errors = self.doctor_targets(head + target, doctor, stories=("BOOK-001", "PLAN-001"))
                    self.assertEqual(found, {"NFR-001": "test"}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("a number", errors[0], target)
            with self.subTest("guard: p95 under 800 ms", doctor=copy):
                self.assertEqual(self.doctor_targets(head + self.R25_P95, doctor), ({"NFR-001": "test"}, []))

    def test_PLAN_002_S2_r25_an_unclosed_struck_tag_hides_no_number(self):
        """Breaker round 25 (ESC-929): `Pages load <s>fast within 800 ms, unlike the <s>old</s> site — check: test
        (S1)` was "needs a number": the first, unclosed `<s>` was paired with the `</s>` of the later `<s>old</s>`, so
        800 ms was blanked. Each opening tag pairs with its nearest closing one, and an unclosed opening tag is plain
        text: the target passes, its check test, in both doctor copies."""
        self.base()
        self.constraints(old=NFR_1, new=self.R25_UNCLOSED)
        self.no_error_naming(self.doctor(), "NFR-001")
        head = "# Constraints\n\n## Quality targets\n"
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            with self.subTest(doctor=doctor.relative_to(REPO).as_posix()):
                self.assertEqual(self.doctor_targets(head + self.R25_UNCLOSED, doctor), ({"NFR-001": "test"}, []))


    # ── Breaker round 26 ──
    # Leo's decisions, narrowing ESC-928. Before the number is read, a letters-dash-digits token is blanked only if its
    # prefix is a Keelokit id kind (GAP, NFR, SC, INV, JRN, MET, ESC, ADR) or the epic of a story in backlog/stories
    # (ESC-937). A URL ends at whitespace or `<` (ESC-938). `<sup>…</sup>` as a matched pair and URLs starting with
    # `www.` or `ftp://` are blanked too (ESC-939). When the only digits were in blanked known ids or URLs, the "needs a
    # number" error says that ids and links do not count (ESC-940).

    R26_HEAD = "# Constraints\n\n## Quality targets\n"
    # Targets whose number sits in a letters-dash-digits token that is no known id: (case, target). Each passes.
    R26_NUMBERED = (("AES-256", "- [NFR-001] [MUST] Data at rest is encrypted with AES-256 — check: review (S1)\n"),
                    ("SHA-256", "- [NFR-001] [MUST] Data at rest is encrypted with SHA-256 — check: review (S1)\n"),
                    ("RSA-2048", "- [NFR-001] [MUST] Data at rest is encrypted with RSA-2048 — check: review (S1)\n"),
                    ("N-2", "- [NFR-001] [MUST] The app supports the last N-2 OS versions — check: test (S1)\n"),
                    ("iOS-15", "- [NFR-001] [MUST] The app runs on iOS-15 and later — check: test (S1)\n"),
                    ("RPO-15", "- [NFR-001] [MUST] Recovery point at most RPO-15 minutes — check: review (S1)\n"),
                    ("max-3", "- [NFR-001] [MUST] Retries are capped at max-3 — check: test (S1)\n"),
                    ("AES-256 on the wrapped line",
                     "- [NFR-001] [MUST] Data at rest is encrypted with\n  AES-256 — check: review (S1)\n"))
    # Known ids: a Keelokit id kind, or a story id whose epic has a story in the fixture (BOOK). (case, target).
    R26_KNOWN_IDS = (("ESC-012", "- [NFR-001] [MUST] A card is never charged twice, see ESC-012 — check: test (S1)\n"),
                     ("ADR-12", "- [NFR-001] [MUST] Tokens are stored as ADR-12 says — check: test (S1)\n"),
                     ("BOOK-004, a story id",
                      "- [NFR-001] [MUST] Bookings never overlap, as BOOK-004 says — check: test (S1)\n"))
    # Targets whose only digits sit in struck text holding a URL right before the closing tag: (case, target).
    R26_URL_IN_TAG = (("<s>…, https://x.io/old</s>",
                       "- [NFR-001] [MUST] Uptime TBD, old value <s>99.9%, https://x.io/old</s> — check: monitor (S1)\n"),
                      ("<del>…, https://x.io/old</del>",
                       "- [NFR-001] [MUST] Uptime TBD, old value <del>99.9%, https://x.io/old</del> — check: monitor "
                       "(S1)\n"),
                      ("<s> wrapped across lines",
                       "- [NFR-001] [MUST] Uptime TBD, old value <s>99.9%,\n  https://x.io/old</s> — check: monitor "
                       "(S1)\n"))
    # Guard: a URL ends at whitespace, so the 800 ms after it counts.
    R26_URL_THEN_NUMBER = "- [NFR-001] [MUST] Pages load, per https://status.example.com/slo, within 800 ms — check: " \
                          "test (S1)\n"
    # Targets whose only digits sit in a `<sup>` pair or a `www.` or `ftp://` URL: (case, target).
    R26_SUP_WWW = (("<sup>1</sup>", "- [NFR-001] [MUST] Uptime is high<sup>1</sup> — check: monitor (S1)\n"),
                   ("www.example.com/sla2",
                    "- [NFR-001] [MUST] Uptime is high, see www.example.com/sla2 — check: monitor (S1)\n"),
                   ("ftp://files.example.com/sla2",
                    "- [NFR-001] [MUST] Uptime is high, see ftp://files.example.com/sla2 — check: monitor (S1)\n"))
    # Guard: an unclosed `<sup>` is plain text, so the 99.9% after it counts.
    R26_UNCLOSED_SUP = "- [NFR-001] [MUST] Uptime is <sup>at least 99.9% — check: monitor (S1)\n"
    R26_IDS_AND_LINKS = "ids and links"
    # Targets whose only digits sit in a known id or a URL: (case, target). The error names ids and links.
    R26_ONLY_IDS_OR_LINKS = (R26_KNOWN_IDS[0], R26_KNOWN_IDS[2],
                             ("a bare URL", "- [NFR-001] [MUST] Pages load fast, as https://status.example.com/slo2 says "
                                            "— check: test (S1)\n"),
                             R26_SUP_WWW[1])

    def r26_check(self, target: str) -> str:
        return "test" if "check: test" in target else ("review" if "check: review" in target else "monitor")

    def r26_needs_number_both_copies(self, cases, stories: tuple[str, ...] = ()) -> None:
        """Each (case, target) is one "needs a number" error in both doctor copies, its check read."""
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target in cases:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    found, errors = self.doctor_targets(self.R26_HEAD + target, doctor, stories)
                    self.assertEqual(found, {"NFR-001": self.r26_check(target)}, target)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn("a number", errors[0], target)

    def test_PLAN_002_S2_r26_only_known_ids_are_blanked_so_aes_256_or_n_2_is_the_number(self):
        """Breaker round 26 (ESC-937, a regression from ESC-928): blanking every letters-dash-digits token made
        `encrypted with AES-256`, `SHA-256`, `RSA-2048`, `the last N-2 OS versions`, `iOS-15 and later`, `at most
        RPO-15 minutes` and `capped at max-3`, on one line or wrapped, the "needs a number" error, though each number
        is the target's own. Only known ids are blanked: a Keelokit id kind (GAP, NFR, SC, INV, JRN, MET, ESC, ADR) or
        a story id whose epic has a story in backlog/stories. Each case passes, in both doctor copies. Guards: `see
        ESC-012`, `as ADR-12 says` and `as BOOK-004 says` (the fixture has BOOK stories) stay "needs a number"."""
        self.base()
        for case, new in self.R26_NUMBERED:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                out = self.doctor()
                self.no_error_naming(out, "NFR-001")
                self.healthy(out)
        for case, new in self.R26_KNOWN_IDS:
            with self.subTest(f"guard: {case}"):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "needs", "a number")
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            for case, target in self.R26_NUMBERED:
                with self.subTest(case, doctor=doctor.relative_to(REPO).as_posix()):
                    self.assertEqual(self.doctor_targets(self.R26_HEAD + target, doctor),
                                     ({"NFR-001": self.r26_check(target)}, []), target)
        self.r26_needs_number_both_copies([(f"guard: {c}", t) for c, t in self.R26_KNOWN_IDS], stories=("BOOK-001",))

    def test_PLAN_002_S2_r26_a_url_ends_at_whitespace_or_a_tag(self):
        """Breaker round 26 (ESC-938, a regression from ESC-928): a bare URL ran up to the next space, so in `Uptime
        TBD, old value <s>99.9%, https://x.io/old</s> — check: monitor (S1)` it swallowed the closing `</s>`, the
        opening `<s>` was left unclosed (plain text under ESC-929) and the struck 99.9% counted: the target passed.
        Likewise with `<del>` and with the struck text wrapped across lines. A URL ends at whitespace or `<`
        (`https?://[^\\s<]*`): each case is the "needs a number" error with its check read as monitor, in both doctor
        copies. Guard: `per https://status.example.com/slo, within 800 ms` passes."""
        self.base()
        for case, new in self.R26_URL_IN_TAG:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "needs", "a number")
        with self.subTest("guard: a URL, then 800 ms"):
            self.constraints(old=NFR_1, new=self.R26_URL_THEN_NUMBER)
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)
        self.r26_needs_number_both_copies(self.R26_URL_IN_TAG)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            with self.subTest("guard: a URL, then 800 ms", doctor=doctor.relative_to(REPO).as_posix()):
                self.assertEqual(self.doctor_targets(self.R26_HEAD + self.R26_URL_THEN_NUMBER, doctor),
                                 ({"NFR-001": "test"}, []))

    def test_PLAN_002_S2_r26_a_sup_pair_and_www_or_ftp_urls_never_supply_the_number(self):
        """Breaker round 26 (ESC-939): `Uptime is high<sup>1</sup>`, `see www.example.com/sla2` and `see
        ftp://files.example.com/sla2` passed the number rule: the footnote mark in `<sup>…</sup>` and the digit in a URL
        with no `http` scheme counted. A `<sup>` pair (matched, as `<s>` and `<del>` are) and a URL starting with `www.`
        or `ftp://` are blanked before the number is read: each is the "needs a number" error, in both doctor copies.
        Guard: an unclosed `<sup>` is plain text, so `Uptime is <sup>at least 99.9%` passes."""
        self.base()
        for case, new in self.R26_SUP_WWW:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "needs", "a number")
        with self.subTest("guard: an unclosed <sup>"):
            self.constraints(old=NFR_1, new=self.R26_UNCLOSED_SUP)
            out = self.doctor()
            self.no_error_naming(out, "NFR-001")
            self.healthy(out)
        self.r26_needs_number_both_copies(self.R26_SUP_WWW)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            with self.subTest("guard: an unclosed <sup>", doctor=doctor.relative_to(REPO).as_posix()):
                self.assertEqual(self.doctor_targets(self.R26_HEAD + self.R26_UNCLOSED_SUP, doctor),
                                 ({"NFR-001": "monitor"}, []))

    def test_PLAN_002_S2_r26_the_error_says_ids_and_links_do_not_count(self):
        """Breaker round 26 (ESC-940): `see ESC-012`, `as BOOK-004 says`, `as https://status.example.com/slo2 says` and
        `see www.example.com/sla2` are the "needs a number" error, but the error did not say why, and a digit is in
        plain sight. When the only digits in the target were in blanked known ids or URLs, the error adds that ids and
        links do not count. Guards: a target with no digit at all, and one whose only number is inside brackets (the
        ESC-925 message), do not say so. Both doctor copies alike."""
        self.base()
        for case, new in self.R26_ONLY_IDS_OR_LINKS:
            with self.subTest(case):
                self.constraints(old=NFR_1, new=new)
                error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "a number")
                self.assertIn(self.R26_IDS_AND_LINKS, error)
        no_digit = "- [NFR-001] [MUST] Every screen can be read with a screen reader — check: review (S1)\n"
        guards = (("no digit at all", no_digit), ("a number inside brackets", self.R24_BRACKETED))
        for case, new in guards:
            with self.subTest(f"guard: {case}"):
                self.constraints(old=NFR_1, new=new)
                error = self.error_naming(self.doctor(), CONSTRAINTS_PATH, "NFR-001", "a number")
                self.assertNotIn(self.R26_IDS_AND_LINKS, error)
        for doctor in (DOCTOR, REPO / ".keelokit/bin/doctor.py"):
            copy = doctor.relative_to(REPO).as_posix()
            for case, target in self.R26_ONLY_IDS_OR_LINKS:
                with self.subTest(case, doctor=copy):
                    _, errors = self.doctor_targets(self.R26_HEAD + target, doctor, stories=("BOOK-001",))
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertIn(self.R26_IDS_AND_LINKS, errors[0], target)
            for case, target in guards:
                with self.subTest(f"guard: {case}", doctor=copy):
                    _, errors = self.doctor_targets(self.R26_HEAD + target, doctor)
                    self.assertEqual(len(errors), 1, f"{target}\n{errors}")
                    self.assertNotIn(self.R26_IDS_AND_LINKS, errors[0], target)


class QualityProcessTextTest(unittest.TestCase):
    """S1 and S6: the intake asks for the targets, and the rules, the build and the bug bash use them."""

    @staticmethod
    def text(rel: str) -> str:
        return (REPO / rel).read_text()

    @staticmethod
    def section(text: str, heading: str, level: str = "##") -> str:
        """The text under a heading of `level` that starts with `heading`, up to the next heading of that level."""
        m = re.search(rf"(?ms)^{level} {re.escape(heading)}[^\n]*\n(.*?)(?=^{level} |\Z)", text)
        return m.group(1) if m else ""

    # ── S1 ──

    def test_PLAN_002_S1_the_question_bank_has_a_q_block_for_quality_targets(self):
        text = self.text("skills/plan-intake/references/question-bank.md")
        block = self.section(text, "Q")
        self.assertTrue(block, "question-bank.md has a '## Q …' section")
        rows = re.findall(r"(?m)^\|\s*(Q\d{2}[a-z]?)\s*\|(.*)$", block)
        self.assertGreaterEqual(len(rows), 4, "the Q block's rows have ids Q01, Q02, …")
        self.assertEqual(rows[0][0], "Q01")
        for qid, rest in rows:
            cells = [c.strip() for c in rest.split("|")]
            self.assertGreaterEqual(len(cells), 2, f"{qid}: a question and what its answer must contain")
            self.assertTrue(cells[0] and cells[1], f"{qid}: a question and what its answer must contain")
        low = block.lower()
        topics = {
            "volume now and in 12 months": r"12 months",
            "peak at once": r"at once|at the same time|concurrent|peak",
            "response time of the main action": r"response time|how fast|answer within|\bms\b|seconds",
            "availability and downtime": r"down",
            "data that may be lost": r"\blos[te]\b|\blose\b",
            "time to restore": r"restor|back (up|within)",
            "retention": r"kept|keep|retention|retain",
            "deletion": r"delet",
            "accessibility level": r"accessib|wcag",
            "who is told when it breaks": r"\btold\b|alert|notif",
        }
        for topic, pattern in topics.items():
            with self.subTest(topic):
                self.assertRegex(low, pattern, f"the Q block asks about {topic}")

    def test_PLAN_002_S1_context_format_shows_quality_targets_in_the_nfr_format(self):
        text = self.text("skills/plan-intake/references/context-format.md")
        # The example is a fenced block with its own `## ` headings: read it up to the next file's section.
        m = re.search(r"(?ms)^## constraints\.md[^\n]*\n(.*?)(?=^## environments\.md|\Z)", text)
        constraints = m.group(1) if m else ""
        self.assertTrue(constraints, "context-format.md has a '## constraints.md' section")
        targets = self.section(constraints, "Quality targets")
        self.assertTrue(targets, "constraints.md's example has a '## Quality targets' section")
        self.assertRegex(targets, r"(?m)^- \[NFR-\d{3}\] \[MUST\] [^\n]*\d[^\n]*— check: test\b",
                         "an example target: `- [NFR-001] [MUST] <a number> — check: test`")
        for check in ("monitor", "review"):
            self.assertIn(check, targets)

    def test_PLAN_002_S1_r5_an_answer_with_no_number_is_a_fact_or_a_gap_not_a_target(self):
        """Breaker round 5 (ESC-920): the question bank told the intake to write short answers with no number
        ("nobody is told", "none" for accessibility) as targets, and the doctor then failed each for its missing number.
        Such an answer is written as a fact or a gap, not as an NFR line."""
        text = self.text("skills/plan-intake/references/question-bank.md")
        self.assertFalse("still write them as targets" in text, "the question bank still says to write them as targets")
        rules = self.section(text, "Adaptive rules")
        self.assertTrue(rules, "question-bank.md has '## Adaptive rules'")
        bullets = [re.sub(r"\s+", " ", b) for b in re.split(r"(?m)^- ", rules) if b.strip()]
        hit = [b for b in bullets if ('"none"' in b or "nobody is told" in b) and re.search(r"(?i)\b(fact|gap)\b", b)
               and re.search(r"(?i)\b(not|never|no)\b[^.;]{0,40}\b(NFR|target)", b)]
        self.assertTrue(hit, "an Adaptive rules line says an answer with no number (\"none\", \"nobody is told\") is "
                             "written as a fact or a gap, not as a target:\n" + rules)

    def test_PLAN_002_S1_the_prd_template_points_at_the_nfr_ids(self):
        text = self.text("skills/project-new/references/prd-template.md")
        beyond = self.section(text, "Requirements beyond features")
        self.assertTrue(beyond, "prd-template.md has '## Requirements beyond features'")
        self.assertRegex(beyond, r"NFR-")

    # ── S6 ──

    def test_PLAN_002_S6_rules_toml_has_qual_1_and_jrn_1(self):
        rules = tomllib.loads(self.text("template/.keelokit/harness/rules.toml"))["rule"]
        for rid in ("QUAL-1", "JRN-1"):
            with self.subTest(rid):
                found = [r for r in rules if r.get("id") == rid]
                self.assertEqual(len(found), 1, f"one {rid} rule")
                rule = found[0]
                self.assertEqual(rule.get("level"), "MUST")
                self.assertIn("script:.keelokit/bin/doctor.py", rule.get("enforced_by", []))
                self.assertIn("ci:checks", rule.get("enforced_by", []))

    def test_PLAN_002_S6_the_dimensions_nfr_row_names_the_listed_targets(self):
        row = re.search(r"(?m)^\| `nfr` \|.*$", self.text("references/dimensions.md"))
        self.assertTrue(row, "dimensions.md has an `nfr` row")
        self.assertIn("NFR-", row.group(0))
        self.assertIn("nfrs", row.group(0))
        self.assertRegex(row.group(0), r"\bcheck\b")

    def test_PLAN_002_S6_build_story_contract_names_targets_and_the_journey_test(self):
        contract = self.section(self.text("skills/build-story/SKILL.md"), "2. Contract")
        self.assertTrue(contract, "build-story has a '## 2. Contract' section")
        self.assertIn("nfrs", contract, "each target the story lists (`nfrs`)")
        self.assertRegex(contract, r"\bcheck\b", "with its check")
        self.assertRegex(contract, r"(?is)JRN-.{0,300}(end-to-end|end to end|e2e)|(end-to-end|end to end|e2e).{0,300}JRN-",
                         "the story that finishes a journey adds the end-to-end test titled with its JRN id")

    def test_PLAN_002_S6_the_verifier_writes_nfr_and_jrn_tests(self):
        mode_a = self.section(self.text("agents/verifier.md"), "Mode A")
        self.assertTrue(mode_a, "verifier.md has '## Mode A'")
        self.assertIn("NFR-", mode_a)
        self.assertIn("JRN-", mode_a)
        self.assertRegex(mode_a, r"(?i)title")

    def test_PLAN_002_S6_check_bugbash_nfr_lens_walks_each_target(self):
        text = self.text("skills/check-bugbash/SKILL.md")
        self.assertRegex(text, r"(?is)`nfr`.{0,300}(quality target|NFR-)|(quality target|NFR-).{0,300}`nfr`",
                         "the `nfr` lens walks each quality target")

    def test_PLAN_002_S6_plan_backlog_assigns_targets_to_stories(self):
        text = self.text("skills/plan-backlog/SKILL.md")
        self.assertIn("nfrs", text)
        self.assertIn("NFR-", text)

    def test_PLAN_002_S6_backlog_readme_shows_nfrs_in_the_front_matter(self):
        text = self.text("template/backlog/README.md")
        block = re.search(r"(?s)```\n\+\+\+\n(.*?)\n\+\+\+\n```", text)
        self.assertTrue(block, "template/backlog/README.md has a front matter example")
        self.assertRegex(block.group(1), r"(?m)^nfrs\s*=\s*\[")


if __name__ == "__main__":
    unittest.main()
