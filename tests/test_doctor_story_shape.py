"""PLAN-003: an open story has every section a builder needs (STORY-1), and one too big for a session is flagged.

Run: python3 -m unittest tests.test_doctor_story_shape -q
"""
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BIN = REPO / "template/.keelokit/bin"

CI = """\
name: CI
jobs:
  checks:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
      - run: pnpm lint
"""

FRONT = """\
+++
id = "{sid}"
epic = "{epic}"
title = "t"
wave = 1
depends_on = []
touches = [{touches}]
dimensions = ["api"]
+++
"""

# The five sections, English and Spanish, each a heading line and a body; Context carries the "Does NOT do" line.
EN = {
    "context": "## Context\nWhy this story exists.\n\nDoes NOT do:\n- Anything else.\n",
    "user story": "## User story\nAs a user, I want x, so that y.\n",
    "acceptance criteria": "## Acceptance criteria\n```gherkin\n{scenarios}```\n",
    "testable units": "## Testable units\n| Unit | Test type | File |\n|---|---|---|\n| x | unit | tests/test_x.py |\n",
    "definition of done": "## Definition of done\nverify green.\n",
}
ES = {
    "context": "## Contexto\nPor qué existe.\n\nNo hace:\n- Otra cosa.\n",
    "user story": "## Historia de usuario\nComo usuario, quiero x, para y.\n",
    "acceptance criteria": "## Criterios de aceptación\n```gherkin\n{scenarios}```\n",
    "testable units": "## Unidades testeables\n| Unidad | Tipo | Archivo |\n|---|---|---|\n| x | unit | tests/test_x.py |\n",
    "definition of done": "## Definición de terminado\nverify en verde.\n",
}
SECTIONS = list(EN)
SPANISH = {"context": "contexto", "user story": "historia de usuario", "acceptance criteria": "criterios de aceptaci",
           "testable units": "unidades testeables", "definition of done": "definici"}


def scenarios(n: int) -> str:
    return "".join(f"Scenario: [S{i}] behaviour {i}\n" for i in range(1, n + 1))


def body(sections: dict, skip=(), n: int = 1, swap: dict | None = None) -> str:
    """The sections in order, without those in `skip`, with `swap` replacing a section's text."""
    parts = []
    for name in SECTIONS:
        if name in skip:
            if name == "acceptance criteria":  # keep the scenario ids: only the heading is missing
                parts.append("```gherkin\n" + scenarios(n) + "```\n")
            continue
        text = (swap or {}).get(name, sections[name])
        parts.append(text.replace("{scenarios}", scenarios(n)))
    return "\n".join(parts)


def touches(sid: str, n: int) -> str:
    return ", ".join(f'"apps/{sid.lower()}/p{i}/"' for i in range(n))


class StoryShapeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_"))}
        self.env.pop("CI", None)
        self.write(".keelokit/bin/doctor.py", (BIN / "doctor.py").read_text())
        self.write(".keelokit/bin/ledger.py", (BIN / "ledger.py").read_text())
        self.write(".keelokit/harness/rules.toml", "")
        self.write(".github/workflows/ci.yml", CI)
        for f in ("product", "domain", "constraints", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        for cmd in (("init", "-q", "-b", "main"), ("config", "user.email", "t@example.com"), ("config", "user.name", "T")):
            self.git(*cmd)

    def tearDown(self):
        shutil.rmtree(self.root)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, env=self.env).stdout

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")

    def story(self, sid: str, text: str, n_touches: int = 1) -> None:
        epic = sid.split("-")[0]
        self.write(f"backlog/stories/{sid}-s.md", FRONT.format(sid=sid, epic=epic, touches=touches(sid, n_touches)) + text)

    def doctor(self) -> str:
        return subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True, text=True,
                              env=self.env).stdout

    @staticmethod
    def lines(out: str, kind: str, sid: str, *words: str) -> list[str]:
        """Output lines of `kind` ("ERROR" or "warn") that name story `sid` and every word (case ignored)."""
        found = []
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith(kind + " ") or not re.search(rf"\b{re.escape(sid)}\b", line):
                continue
            if all(w.lower() in line.lower() for w in words):
                found.append(line)
        return found

    def story1(self, out: str, sid: str) -> list[str]:
        """STORY-1 errors about one story."""
        return self.lines(out, "ERROR", sid, "STORY-1")

    @staticmethod
    def names(line: str, section: str) -> bool:
        low = line.lower()
        return section in low or SPANISH[section] in low

    # ── S1 ────────────────────────────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S1_each_missing_section_is_named_in_one_error(self):
        """A story missing three sections gets ONE STORY-1 error naming all three; a story missing one section gets an
        error naming that one; a complete story gets none."""
        self.story("AUTH-001", body(EN, skip=("user story", "testable units", "definition of done")))
        self.story("AUTH-002", body(EN))
        for i, missing in enumerate(SECTIONS, start=3):
            self.story(f"AUTH-00{i}", body(EN, skip=(missing,)))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        errs = self.story1(out, "AUTH-001")
        self.assertEqual(len(errs), 1, out)
        for section in ("user story", "testable units", "definition of done"):
            self.assertTrue(self.names(errs[0], section), (section, errs[0]))
        self.assertEqual(self.story1(out, "AUTH-002"), [], out)
        for i, missing in enumerate(SECTIONS, start=3):
            errs = self.story1(out, f"AUTH-00{i}")
            self.assertTrue(errs, (missing, out))
            self.assertTrue(any(self.names(e, missing) for e in errs), (missing, errs))
        self.assertNotIn("harness healthy", out)

    def test_PLAN_003_S1_spanish_headings_count_the_same(self):
        """A story written with the Spanish headings and a `No hace` line passes; a Spanish one missing its testable
        units is told so."""
        self.story("AUTH-001", body(ES))
        self.story("AUTH-002", body(ES, skip=("testable units",)))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        errs = self.story1(out, "AUTH-002")
        self.assertEqual(len(errs), 1, out)
        self.assertTrue(self.names(errs[0], "testable units"), errs)
        for other in ("context", "user story", "definition of done"):
            self.assertFalse(self.names(errs[0], other), (other, errs))

    def test_PLAN_003_S1_case_and_accents_are_ignored(self):
        """Upper case, lower case and headings without their accents count; a heading that says something else
        doesn't."""
        loose = {
            "context": "## CONTEXTO\nPor qué.\n\nNO HACE:\n- Otra cosa.\n",
            "user story": "## historia de USUARIO\nComo usuario, quiero x.\n",
            "acceptance criteria": "## Criterios de aceptacion\n```gherkin\n{scenarios}```\n",
            "testable units": "## UNIDADES TESTEABLES\n| x | unit | f |\n",
            "definition of done": "## Definicion de Terminado\nverde.\n",
        }
        self.story("AUTH-001", body(loose))
        self.story("AUTH-002", body(EN, swap={"user story": "## USER STORY\nAs a user.\n",
                                              "definition of done": "## definition OF done\nverify green.\n"}))
        self.story("AUTH-003", body(EN, swap={"definition of done": "## Definition of finished\nverify green.\n"}))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.assertEqual(self.story1(out, "AUTH-002"), [], out)
        errs = self.story1(out, "AUTH-003")
        self.assertEqual(len(errs), 1, out)
        self.assertTrue(self.names(errs[0], "definition of done"), errs)

    # ── S2 ────────────────────────────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_a_context_without_does_not_do_is_an_error(self):
        """Every section there, but no `Does NOT do` / `No hace` line in the Context: an error that says so."""
        self.story("AUTH-001", body(EN, swap={"context": "## Context\nWhy this story exists.\n"}))
        self.story("AUTH-002", body(ES, swap={"context": "## Contexto\nPor qué existe.\n"}))
        self.story("AUTH-003", body(EN))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        for sid in ("AUTH-001", "AUTH-002"):
            errs = self.story1(out, sid)
            self.assertTrue(errs, (sid, out))
            self.assertTrue(any(re.search(r"does not do|no hace", e, re.I) for e in errs), (sid, errs))
        self.assertEqual(self.story1(out, "AUTH-003"), [], out)

    def test_PLAN_003_S2_a_does_not_do_line_outside_the_context_does_not_count(self):
        """The line under another section, or a Context sentence that only contains the words, is no list."""
        bare = "## Context\nWhy this story exists.\n"
        self.story("AUTH-001", body(EN, swap={"context": bare,
                                              "user story": "## User story\nAs a user.\n\nDoes NOT do:\n- Other.\n"}))
        self.story("AUTH-002", body(EN, swap={"context": bare,
                                              "definition of done": "## Definition of done\ngreen.\n\nDoes NOT do:\n- x\n"}))
        self.story("AUTH-003", body(EN, swap={"context": "## Context\nThe service Does NOT do caching today.\n"}))
        self.story("AUTH-004", "Does NOT do:\n- Before any heading.\n\n" + body(EN, swap={"context": bare}))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
            errs = self.story1(out, sid)
            self.assertTrue(errs, (sid, out))
            self.assertTrue(any(re.search(r"does not do|no hace", e, re.I) for e in errs), (sid, errs))

    def test_PLAN_003_S2_bold_and_list_markers_before_the_line_are_allowed(self):
        """`**Does NOT do:**`, `- Does NOT do`, `* no hace`, `does not do:` all count; their absence doesn't."""
        variants = ["**Does NOT do:**\n- Other.\n", "- Does NOT do: other things.\n", "* no hace: otra cosa.\n",
                    "does not do:\n- Other.\n", "**No hace**\n- Otra.\n"]
        for i, line in enumerate(variants, start=1):
            self.story(f"AUTH-00{i}", body(EN, swap={"context": f"## Context\nWhy.\n\n{line}"}))
        self.story("AUTH-009", body(EN, swap={"context": "## Context\nWhy.\n\n- Other things.\n"}))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        for i, line in enumerate(variants, start=1):
            self.assertEqual(self.story1(out, f"AUTH-00{i}"), [], (line, out))
        self.assertTrue(self.story1(out, "AUTH-009"), out)

    # ── S3 ────────────────────────────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S3_a_done_story_is_not_judged(self):
        """A story done on main (its `Story:` commit) with no sections, 13 scenarios and 11 touches: neither STORY-1
        nor the size warning say anything about it. An open one beside it, just as bare, is judged."""
        bare = "```gherkin\n" + scenarios(13) + "```\n"
        self.story("AUTH-001", bare, n_touches=11)
        methods = "".join(f"    def test_AUTH_001_S{i}_works(self):\n        pass\n\n" for i in range(1, 14))
        self.write("tests/test_auth.py", "import unittest\n\n\nclass T(unittest.TestCase):\n" + methods)
        self.commit("feat: sign up\n\nStory: AUTH-001")
        self.story("AUTH-002", "```gherkin\nScenario: [S1] works\n```\n")
        self.commit("docs: plan AUTH-002\n\nNo-story: docs")
        out = self.doctor()
        self.assertIn("Backlog: 1/2 done", out)
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.assertEqual(self.lines(out, "warn", "AUTH-001", "split"), [], out)
        self.assertNotIn("AUTH-001", "\n".join(line for line in out.splitlines() if "ERROR" in line), out)
        errs = self.story1(out, "AUTH-002")
        self.assertEqual(len(errs), 1, out)
        for section in SECTIONS:
            self.assertTrue(self.names(errs[0], section), (section, errs))

    def test_PLAN_003_S3_a_valid_upkeep_story_is_not_judged_but_a_label_alone_is(self):
        """An open upkeep story the ledger holds valid (as tests/test_doctor.py's breaker round 2 builds it) has no
        sections and STORY-1 says nothing; a story carrying the label without `risky = true` is judged."""
        self.story("AUTH-001", "```gherkin\nScenario: [S1] works\n```\n")
        self.write("backlog/stories/UPG-001-u.md",
                   '+++\nid = "UPG-001"\nepic = "UPG"\ntitle = "t"\nwave = 0\ndepends_on = []\n'
                   'touches = [".keelokit"]\ndimensions = ["logic"]\nupkeep = "harness-upgrade"\n+++\n'
                   "```gherkin\nScenario: [S1] works\n```\n")
        self.commit("chore: base\n\nNo-story: harness")
        self.write("backlog/stories/COR-001-ledger-corrections.md",
                   '+++\nid = "COR-001"\nepic = "COR"\ntitle = "t"\nwave = 0\ndepends_on = []\n'
                   'touches = ["backlog/ledger-corrections.toml"]\ndimensions = ["logic"]\ninvariants = []\n'
                   'risky = true\nupkeep = "ledger-correction"\n+++\nx\n\n## Breaker rounds\n')
        self.commit("chore(ledger): delegated review\n\nPart-of: COR-001")
        out = self.doctor()
        self.assertNotIn("story COR-001: not an upkeep story", out)  # the fixture is a valid upkeep story
        self.assertEqual(self.story1(out, "COR-001"), [], out)
        self.assertNotIn("COR-001", "\n".join(line for line in out.splitlines() if "ERROR" in line), out)
        self.assertTrue(self.story1(out, "AUTH-001"), out)
        self.assertTrue(self.story1(out, "UPG-001"), out)

    # ── S4 ────────────────────────────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S4_more_than_12_scenarios_is_a_warning(self):
        """13 scenarios: a warning that suggests splitting, never an error. 12: nothing."""
        self.story("AUTH-001", body(EN, n=13))
        self.story("AUTH-002", body(EN, n=12))
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        warns = self.lines(out, "warn", "AUTH-001", "split")
        self.assertEqual(len(warns), 1, out)
        self.assertIn("13", warns[0])
        self.assertEqual(self.lines(out, "ERROR", "AUTH-001"), [], out)
        self.assertEqual(self.lines(out, "warn", "AUTH-002"), [], out)
        self.assertIn("harness healthy", out)

    def test_PLAN_003_S4_more_than_10_touches_is_a_warning(self):
        """11 entries in touches: a warning that suggests splitting, never an error. 10: nothing."""
        self.story("AUTH-001", body(EN), n_touches=11)
        self.story("AUTH-002", body(EN), n_touches=10)
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        warns = self.lines(out, "warn", "AUTH-001", "split")
        self.assertEqual(len(warns), 1, out)
        self.assertIn("11", warns[0])
        self.assertEqual(self.lines(out, "ERROR", "AUTH-001"), [], out)
        self.assertEqual(self.lines(out, "warn", "AUTH-002"), [], out)
        self.assertIn("harness healthy", out)

    # ── Round 1: the reviewer and cold breaker 1 ──────────────────────────────────────────────────────────────
    def judged(self, stories: dict[str, str]) -> str:
        """Write the open stories (id -> body), commit them, run the doctor."""
        for sid, text in stories.items():
            self.story(sid, text)
        self.commit("docs: plan\n\nNo-story: docs")
        return self.doctor()

    def missing(self, out: str, sid: str, section: str) -> None:
        """A STORY-1 error about `sid` names `section` ("does not do" for the line)."""
        errs = self.story1(out, sid)
        self.assertTrue(errs, (sid, out))
        if section == "does not do":
            self.assertTrue(any(re.search(r"does not do|no hace", e, re.I) for e in errs), (sid, errs))
        else:
            self.assertTrue(any(self.names(e, section) for e in errs), (sid, section, errs))

    def test_PLAN_003_S1_r1_story_text_is_read_in_linear_time(self):
        """Breaker M1 and the reviewer (ESC-630): the heading match and the Does NOT do match backtracked: a heading of
        50,000 `# ` pairs took about 32 s, one of 40,000 ` :` pairs about 26 s, a Context line of 40,000 spaces about
        13 s. A healthy run takes about a second; the bound is generous and the run is cut at 60 s."""
        cases = (("a heading of # pairs", body(EN) + "\n## " + "# " * 50000 + "x\n"),
                 ("a heading of space-colon pairs", body(EN) + "\n#" + " :" * 40000 + "b\n"),
                 ("a line of spaces in the Context",
                  body(EN, swap={"context": "## Context\nWhy.\n" + " " * 40000 + "\nDoes NOT do:\n- Other.\n"})))
        for case, text in cases:
            with self.subTest(case):
                self.story("AUTH-001", text)
                self.commit(f"docs: {case}\n\nNo-story: docs")
                start = time.monotonic()
                try:
                    run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True,
                                         text=True, env=self.env, timeout=60)
                    out = run.stdout + run.stderr
                except subprocess.TimeoutExpired:
                    out = None
                took = time.monotonic() - start
                self.assertIsNotNone(out, "the doctor ran past 60 s")
                self.assertNotIn("Traceback", out)
                self.assertLess(took, 10, f"the doctor took {took:.1f}s on {case}")

    def test_PLAN_003_S2_r1_a_does_not_do_line_in_a_code_fence_does_not_count(self):
        """Breaker M2 (ESC-631): the line only inside a fenced block in the Context passed as the list."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n```\nDoes NOT do: x\n```\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n~~~text\n- Does NOT do: x\n~~~\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.missing(out, sid, "does not do")

    def test_PLAN_003_S2_r1_a_does_not_do_line_in_an_html_comment_does_not_count(self):
        """Breaker M3 (ESC-632): a Does NOT do line only inside `<!-- -->` passed. An unclosed `<!--` hides nothing:
        the text after it stays readable (as PLAN-001's PRD reader chose)."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n<!--\nDoes NOT do:\n- TODO\n-->\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n<!-- Does NOT do: later -->\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy. <!-- a note left open\n\nDoes NOT do:\n- Other.\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.missing(out, sid, "does not do")
        self.assertEqual(self.story1(out, "AUTH-003"), [], out)

    def test_PLAN_003_S1_r1_a_section_heading_in_an_html_comment_does_not_count(self):
        """Breaker M3 (ESC-632): a `## Testable units` only inside a comment counted as the section."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"testable units": "<!--\n## Testable units\n-->\n"}),
            "AUTH-002": body(EN, swap={"testable units": "<!-- ## Testable units -->\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.missing(out, sid, "testable units")

    def test_PLAN_003_S1_r1_fences_follow_commonmark(self):
        """Breaker L4 (ESC-633): any ``` or ~~~ line toggled the fence. A fence closes only with its own character, at
        least as long, nothing but spaces after it; a ``` line with backticks in its info string opens nothing."""
        out = self.judged({
            # a ```` fence holding ``` lines: the heading inside stays hidden, so Testable units is missing
            "AUTH-001": body(EN, swap={"testable units": "````md\n```\n## Testable units\n```\n````\n"}),
            # a ``` fence holding a ```js line (not a close): the heading inside stays hidden
            "AUTH-002": body(EN, swap={"testable units": "```\n```js\n## Testable units\n```\n"}),
            # a ~~~ fence holding ```: the real close is ~~~, the real headings after it count
            "AUTH-003": body(EN, swap={"acceptance criteria": EN["acceptance criteria"] + "\n~~~md\n```\n~~~\n"}),
            # ```inline``` is no fence: the headings after it count
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy.\n```inline``` code\n\nDoes NOT do:\n- Other.\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.missing(out, sid, "testable units")
        for sid in ("AUTH-003", "AUTH-004"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r1_every_list_bold_quote_and_subheading_form_counts(self):
        """Breaker L5 (ESC-634): `1. Does NOT do` and other common forms were refused."""
        variants = ["1. Does NOT do: x\n", "1) Does NOT do: x\n", "+ Does NOT do: x\n", "- [ ] Does NOT do: x\n",
                    "- [x] Does NOT do: x\n", "> Does NOT do: x\n", "***Does NOT do:***\n- x\n", "_Does NOT do:_\n- x\n",
                    "*No hace:*\n- x\n", "### Does NOT do\n- x\n", "#### No hace\n- x\n"]
        out = self.judged({f"AUTH-{i:03d}": body(EN, swap={"context": f"## Context\nWhy.\n\n{line}"})
                           for i, line in enumerate(variants, start=1)}
                          | {"AUTH-099": body(EN, swap={"context": "## Context\nWhy.\n\n1. Other things.\n"})})
        for i, line in enumerate(variants, start=1):
            self.assertEqual(self.story1(out, f"AUTH-{i:03d}"), [], (line, out))
        self.missing(out, "AUTH-099", "does not do")

    def test_PLAN_003_S1_r1_only_h1_and_h2_headings_name_sections(self):
        """Breaker L6 (ESC-635): a `### Testable units` under the acceptance criteria counted as the section. A `#`
        heading names one as `##` does."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"acceptance criteria": EN["acceptance criteria"] + "\n### Testable units\n- x\n",
                                       "testable units": ""}),
            "AUTH-002": body(EN, swap={"testable units": "# Testable units\n| x | unit | f |\n"}),
        })
        self.missing(out, "AUTH-001", "testable units")
        self.assertEqual(self.story1(out, "AUTH-002"), [], out)

    def test_PLAN_003_S1_r1_a_section_heading_inside_a_fence_does_not_count(self):
        """Reviewer: a `## Testable units` only inside a fenced block is reported missing."""
        out = self.judged({"AUTH-001": body(EN, swap={"testable units": "```md\n## Testable units\n```\n"})})
        self.missing(out, "AUTH-001", "testable units")

    def test_PLAN_003_S2_r1_a_subheading_in_the_context_keeps_the_line_in_it(self):
        """Reviewer: a `### Notes` inside the Context, the Does NOT do line under it: still the Context's."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n### Notes\nDoes NOT do:\n- Other.\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n"}),
        })
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.missing(out, "AUTH-002", "does not do")

    def test_PLAN_003_S2_r1_a_does_not_do_under_another_h2_does_not_count(self):
        """Reviewer: a non-section `## Notes` after the Context ends it; the line under Notes is not the Context's."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n## Notes\nDoes NOT do:\n- x\n"})})
        self.missing(out, "AUTH-001", "does not do")

    def test_PLAN_003_S1_r1_a_heading_with_a_colon_or_closing_hashes_counts(self):
        """Reviewer: `## Context:` and `## Context ##` name the Context."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context:\nWhy.\n\nDoes NOT do:\n- x\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context ##\nWhy.\n\nDoes NOT do:\n- x\n"}),
            "AUTH-003": body(EN, skip=("context",)),
        })
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.assertEqual(self.story1(out, "AUTH-002"), [], out)
        self.missing(out, "AUTH-003", "context")

    def test_PLAN_003_S2_r1_the_error_names_the_accepted_form(self):
        """Coordinator decision 8: the error for a missing line says what counts: a line starting with "Does NOT do"
        or "No hace", in its Context."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n"})})
        errs = self.story1(out, "AUTH-001")
        self.assertEqual(len(errs), 1, out)
        for word in ("Does NOT do", "No hace", "Context"):
            self.assertIn(word.lower(), errs[0].lower(), (word, errs))

    def test_PLAN_003_S3_r1_done_state_unknown_makes_story_1_a_warning(self):
        """Reviewer: with a cut history (a shallow clone, CI unset) any story may be done, so a bare open story is a
        STORY-1 warning naming it, never an error; built as tests/test_doctor_prd.py's r2 case cuts it."""
        self.story("AUTH-001", "```gherkin\nScenario: [S1] works\n```\n")
        self.write("tests/test_auth.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                         "    def test_AUTH_001_S1_works(self):\n        pass\n")
        self.commit("feat: sign up\n\nStory: AUTH-001")
        self.story("AUTH-002", "```gherkin\nScenario: [S1] works\n```\n")
        self.commit("docs: plan AUTH-002\n\nNo-story: docs")
        for n in range(3):
            self.commit(f"chore: {n}\n\nNo-story: chore")
        where = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, where)
        clone = where / "clone"
        subprocess.run(["git", "clone", "-q", "--depth=2", f"file://{self.root}", str(clone)], check=True,
                       capture_output=True, env=self.env)
        shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=clone, capture_output=True,
                                 text=True, env=self.env).stdout.strip()
        self.assertEqual(shallow, "true", "fixture: shallow")
        out = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=clone, capture_output=True, text=True,
                             env=self.env).stdout
        self.assertIn("done state unknown", out, "fixture: the history is cut")
        for sid in ("AUTH-001", "AUTH-002"):
            self.assertEqual(self.lines(out, "ERROR", sid), [], (sid, out))
            self.assertTrue(self.lines(out, "warn", sid, "STORY-1"), (sid, out))
        self.assertIn("harness healthy", out)

    # ── Round 2: cold breaker 2 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S1_r2_a_fence_in_a_list_item_or_quote_opens_and_closes(self):
        """Breaker round 2 F1 (ESC-670): a fence opened on a list item's own line (`- ```toml`) was not seen, and its
        indented close (`  ````) opened one that hid every heading after it. A fence after a list marker or `>` opens,
        an indented closing fence closes it, and a fence left open closes with its list item or quote."""
        out = self.judged({
            # the list item's fence opens and its indented fence closes: the headings after it count
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\nDoes NOT do:\n- ```toml\n  a = 1\n  ```\n"}),
            # a heading inside a list item's fence is code: Testable units is missing
            "AUTH-002": body(EN, swap={"testable units": "- ```md\n  ## Testable units\n  ```\n"}),
            # a fence in a quote, closed in the quote: the headings after it count
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n\nDoes NOT do:\n- x\n\n> ```\n> code\n> ```\n"}),
            # a fence in a quote, left open: it ends with the quote, the headings after it count
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy.\n\nDoes NOT do:\n- x\n\n> ```\n> code\n"}),
        })
        for sid in ("AUTH-001", "AUTH-003", "AUTH-004"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))
        self.missing(out, "AUTH-002", "testable units")

    def test_PLAN_003_S1_r2_comment_marks_in_inline_code_are_literal(self):
        """Breaker round 2 F2 (ESC-671): `<!--` in a code span in the Context and `-->` in one in the Definition of done
        were read as one comment, and four sections vanished. In a code span they are text; a real comment still
        hides what it holds."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nThe parser skips `<!--` comments.\n\nDoes NOT do:\n- x\n",
                                       "definition of done": "## Definition of done\nCloses on `-->`.\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nSee `<!--`.\n\nDoes NOT do:\n- x\n",
                                       "testable units": "<!--\n## Testable units\n-->\n"}),
        })
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.missing(out, "AUTH-002", "testable units")
        for present in ("user story", "acceptance criteria", "does not do"):  # the code span opened no comment
            self.assertFalse(any(present in e.lower() for e in self.story1(out, "AUTH-002")), (present, out))

    def test_PLAN_003_S1_r2_an_indented_heading_is_no_heading(self):
        """Breaker round 2 F3 (ESC-672): a tab, an NBSP or 4 spaces before `##`, or a heading after a U+2028 on a
        paragraph's line, counted as a section; CommonMark reads none of them as a heading. Up to 3 spaces is a heading,
        and a file with CRLF line ends reads as one with LF."""
        tu = EN["testable units"]
        out = self.judged({
            "AUTH-001": body(EN, swap={"definition of done": "\t## Definition of done\nverify green.\n"}),
            "AUTH-002": body(EN, swap={"definition of done": " ## Definition of done\nverify green.\n"}),
            "AUTH-003": body(EN, swap={"definition of done": "    ## Definition of done\nverify green.\n"}),
            "AUTH-004": body(EN, swap={"testable units": tu.rstrip("\n") + " ## Definition of done\nverify green.\n",
                                       "definition of done": ""}),
            "AUTH-005": body(EN, swap={"definition of done": "   ## Definition of done\nverify green.\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
            self.missing(out, sid, "definition of done")
        self.assertEqual(self.story1(out, "AUTH-005"), [], out)
        crlf = FRONT.format(sid="AUTH-006", epic="AUTH", touches=touches("AUTH-006", 1)) + body(EN)
        self.write("backlog/stories/AUTH-006-s.md", crlf.replace("\n", "\r\n"))
        self.commit("docs: a story with CRLF line ends\n\nNo-story: docs")
        out = self.doctor()
        self.assertEqual(self.story1(out, "AUTH-006"), [], out)
        self.assertNotIn("AUTH-006-s.md", out)

    def test_PLAN_003_S2_r2_an_indented_does_not_do_line_is_code(self):
        """Breaker round 2 F3 (ESC-672): a Does NOT do line indented 4 spaces or a tab (an indented code block) passed
        as the list. Up to 3 spaces still counts."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n    Does NOT do: (an indented code block)\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n\tDoes NOT do: x\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n\n   Does NOT do: x\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.missing(out, sid, "does not do")
        self.assertEqual(self.story1(out, "AUTH-003"), [], out)

    def test_PLAN_003_S4_r2_scenarios_in_a_comment_are_not_counted(self):
        """Breaker round 2 F4 (ESC-673): 13 scenarios left inside an HTML comment made the size warning fire on a story
        with one live scenario. Scenarios in the gherkin fence still count."""
        old = "".join(f"Scenario: [S{i}] old {i}\n" for i in range(2, 15))
        out = self.judged({
            "AUTH-001": body(EN, swap={"acceptance criteria": EN["acceptance criteria"] + f"\n<!--\n{old}-->\n"}),
            "AUTH-002": body(EN, n=13),
        })
        self.assertEqual(self.lines(out, "warn", "AUTH-001", "split"), [], out)
        self.assertEqual(len(self.lines(out, "warn", "AUTH-002", "split")), 1, out)

    def test_PLAN_003_S1_r2_blank_lines_are_read_in_linear_time(self):
        """Breaker round 2 (ESC-674, the class of ESC-630): the scenario-id match in read_story was quadratic on blank
        lines: 40,000 newlines took about 17 s. A healthy run takes about a second; the run is cut at 60 s."""
        self.story("AUTH-001", body(EN) + "\n" * 40000)
        self.commit("docs: blank lines\n\nNo-story: docs")
        start = time.monotonic()
        try:
            run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True, text=True,
                                 env=self.env, timeout=60)
            out = run.stdout + run.stderr
        except subprocess.TimeoutExpired:
            out = None
        took = time.monotonic() - start
        self.assertIsNotNone(out, "the doctor ran past 60 s")
        self.assertNotIn("Traceback", out)
        self.assertLess(took, 10, f"the doctor took {took:.1f}s on 40,000 blank lines")
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    # ── Round 3: cold breaker 3 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r3_underscore_emphasis_counts_like_asterisks(self):
        """Breaker round 3 (ESC-675): `__Does NOT do__:` and the other underscore forms were refused, while the same
        line with asterisks counted."""
        variants = ["__Does NOT do__:\n- x\n", "_Does NOT do_:\n- x\n", "- __No hace__:\n  - x\n", "___No hace___\n- x\n"]
        out = self.judged({f"AUTH-{i:03d}": body(EN, swap={"context": f"## Context\nWhy.\n\n{line}"})
                           for i, line in enumerate(variants, start=1)})
        for i, line in enumerate(variants, start=1):
            self.assertEqual(self.story1(out, f"AUTH-{i:03d}"), [], (line, out))

    def test_PLAN_003_S2_r3_the_phrase_is_a_label_not_the_start_of_a_sentence(self):
        """Breaker round 3 (ESC-676): a Context sentence that starts with "No hace" ("No hace falta migrar datos.")
        passed as the list. After the phrase, and its closing emphasis, comes a colon or the end of the line."""
        sentences = ["No hace falta migrar datos.\n", "No hace nada nuevo en la API; solo cambia el texto.\n",
                     "Does NOT do much beyond the form.\n", "- No hace falta un índice.\n"]
        labels = ["Does NOT do:\n- x\n", "**Does NOT do**:\n- x\n", "**Does NOT do:**\n- x\n", "- No hace:\n  - x\n",
                  "### Does NOT do\n- x\n", "### No hace\n- x\n", "Does NOT do\n- x\n", "No hace:  \n- x\n"]
        stories = {f"AUTH-{i:03d}": body(EN, swap={"context": f"## Context\nWhy.\n\n{line}"})
                   for i, line in enumerate(sentences, start=1)}
        stories |= {f"AUTH-{i:03d}": body(EN, swap={"context": f"## Context\nWhy.\n\n{line}"})
                    for i, line in enumerate(labels, start=11)}
        out = self.judged(stories)
        for i, line in enumerate(sentences, start=1):
            with self.subTest(line):
                self.missing(out, f"AUTH-{i:03d}", "does not do")
        for i, line in enumerate(labels, start=11):
            self.assertEqual(self.story1(out, f"AUTH-{i:03d}"), [], (line, out))

    # ── Round 4: cold breaker 4 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S1_r4_an_unclosed_comment_at_a_line_start_is_an_error(self):
        """Breaker round 4 (ESC-677): a `<!--` starting a line and never closed hides everything after it in a renderer,
        yet STORY-1 passed. It is a STORY-1 error naming the comment and its line in the file. A `<!--` mid-line with
        no closer, one in a fence, and a closed one are no error."""
        unclosed = body(EN, swap={"context": "## Context\nWhy.\n\n<!-- draft, still being decided\n\nDoes NOT do:\n- x\n"})
        out = self.judged({
            "AUTH-001": unclosed,
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy. <!-- a note left open\n\nDoes NOT do:\n- x\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n```html\n<!-- a sample\n```\n\nDoes NOT do:\n- x\n"}),
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy.\n\n<!-- a closed note\n-->\n\nDoes NOT do:\n- x\n"}),
        })
        text = (self.root / "backlog/stories/AUTH-001-s.md").read_text(encoding="utf-8")
        line = next(n for n, t in enumerate(text.split("\n"), start=1) if t.startswith("<!--"))
        errs = self.story1(out, "AUTH-001")
        self.assertTrue(errs, out)
        self.assertTrue(any("comment" in e.lower() and re.search(rf"\bline {line}\b", e) for e in errs), (line, errs))
        for sid in ("AUTH-002", "AUTH-003", "AUTH-004"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r4_a_label_nested_4_spaces_under_a_list_item_counts(self):
        """Breaker round 4 (ESC-678): `- Scope:` then `    - Does NOT do: billing` renders as a nested list item, yet was
        refused as an indented code block. Under a list item it counts; indented 4 spaces or a tab after a paragraph it
        still doesn't."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n- Scope:\n    - Does NOT do: billing\n    - Does: login\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n- Scope:\n  - Does NOT do: billing\n  - Does: login\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n    Does NOT do: billing\n"}),
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy.\n\n    - Does NOT do: billing\n"}),
            "AUTH-005": body(EN, swap={"context": "## Context\nWhy.\n\t- Does NOT do: billing\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))
        for sid in ("AUTH-003", "AUTH-004", "AUTH-005"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    # ── Round 5: cold breaker 5 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r5_a_label_paragraph_continuing_a_list_item_counts(self):
        """Breaker round 5 (ESC-679): `- **Scope**: x`, a blank line, then `    Does NOT do:` is a paragraph of that
        list item, yet was refused as an indented code block. After a plain paragraph, or once the list has ended, a
        4-space label is still code."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy this story exists.\n\n- **Scope**: the doctor check "
                                                  "only.\n\n    Does NOT do:\n\n    - Judge quality.\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n    Does NOT do:\n\n    - Judge quality.\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n\n- **Scope**: x.\n\nOther text.\n\n"
                                                  "    Does NOT do:\n\n    - Judge quality.\n"}),
        })
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        for sid in ("AUTH-002", "AUTH-003"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    def test_PLAN_003_S1_r5_a_code_span_wrapped_across_lines_pairs_its_backticks(self):
        """Breaker round 5 (ESC-690): a code span hard-wrapped over two lines of one paragraph shifted the per-line
        backtick pairing, so a `<!--` in backticks later on its closing line opened a comment that a `-->` in backticks
        in the Definition of done closed, and every section between went missing. Backticks pair across the lines of
        one paragraph; a real comment still hides what it holds."""
        ctx = ("## Context\nThe doctor strips comments from the story file named `backlog/stories/\n"
               "<ID>-*.md` before it reads it, so a `<!--` with no end hides nothing.\n\nDoes NOT do:\n- x\n")
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": ctx, "definition of done":
                                       "## Definition of done\nverify green; a `-->` without its start is text.\n"}),
            "AUTH-002": body(EN, swap={"context": ctx, "testable units": "<!--\n## Testable units\n-->\n"}),
        })
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)
        self.missing(out, "AUTH-002", "testable units")
        for present in ("user story", "acceptance criteria", "does not do"):
            self.assertFalse(any(present in e.lower() for e in self.story1(out, "AUTH-002")), (present, out))

    # ── Round 6: cold breaker 6 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r6_a_comment_block_after_a_stray_backtick_still_hides_its_label(self):
        """Breaker round 6 (ESC-691): a stray backtick earlier in the Context made the line `<!--` read as inside a code
        span, so the Does NOT do label in the comment block counted. A line starting with `<!--` opens a comment block
        whatever came before it."""
        hidden = "<!--\nDoes NOT do:\n- decide yet\n-->\nSee `foo`.\n"
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": f"## Context\nWhy: the `--force flag is gone.\n{hidden}"}),
            "AUTH-002": body(EN, swap={"context": f"## Context\nWhy: the `--force` flag is gone.\n{hidden}"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    def test_PLAN_003_S1_r6_an_unclosed_comment_block_after_a_stray_backtick_is_an_error(self):
        """Breaker round 6 (ESC-691): `<!-- draft below, see `notes`` starting a line, never closed, after a stray
        backtick earlier in the Context, got no "never closed" error. It is a STORY-1 error naming its line."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nWhy: the `--force flag is gone.\n"
                                                                  "<!-- draft below, see `notes`\n\nDoes NOT do:\n- x\n"})})
        text = (self.root / "backlog/stories/AUTH-001-s.md").read_text(encoding="utf-8")
        line = next(n for n, t in enumerate(text.split("\n"), start=1) if t.startswith("<!--"))
        errs = self.story1(out, "AUTH-001")
        self.assertTrue(any("comment" in e.lower() and re.search(rf"\bline {line}\b", e) for e in errs), (line, out))

    def test_PLAN_003_S1_r6_comment_marks_in_code_never_pair_with_one_outside(self):
        """Breaker round 6 (ESC-692): a `<!--` or `-->` inside a fence (a gherkin step, a mermaid arrow, an html sample)
        or an indented code block paired with a real comment outside it, and the sections between went missing. Code
        is code; a later real `<!-- TODO -->` hides only itself."""
        ac = ('## Acceptance criteria\n```gherkin\nScenario: [S1] the page keeps its marker\n'
              '  Then the page source starts with "<!-- build:"\n```\n')
        dod = "## Definition of done\nverify green.\n<!-- TODO: link the PR -->\n"
        out = self.judged({
            "AUTH-001": body(EN, swap={"acceptance criteria": ac, "definition of done": dod}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n```html\n<!-- a sample\n```\n\nDoes NOT do:\n- x\n",
                                       "definition of done": dod}),
            "AUTH-003": body(EN, swap={"acceptance criteria": ac,
                                       "testable units": EN["testable units"] + "\n```mermaid\nflowchart LR\n  A --> B\n```\n"}),
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy:\n\n    <!-- begin generated\n\nDoes NOT do:\n- x\n",
                                       "definition of done": dod}),
        })
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S4_r6_scenarios_in_a_fence_with_a_comment_mark_still_count(self):
        """Breaker round 6 (ESC-692): a `<!--` in a gherkin step and a later real comment hid the scenarios between
        from the size warning. Scenarios in the fence count: 13 still warn."""
        steps = "".join(f"Scenario: [S{i}] behaviour {i}\n" + ('  Then the page starts with "<!-- build:"\n' if i == 1 else "")
                        for i in range(1, 14))
        out = self.judged({"AUTH-001": body(EN, swap={
            "acceptance criteria": f"## Acceptance criteria\n```gherkin\n{steps}```\n",
            "definition of done": "## Definition of done\nverify green.\n<!-- TODO: link the PR -->\n"})})
        warns = self.lines(out, "warn", "AUTH-001", "split")
        self.assertEqual(len(warns), 1, out)
        self.assertIn("13", warns[0])
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    def test_PLAN_003_S2_r6_a_block_at_column_0_ends_an_open_list(self):
        """Breaker round 6 (ESC-693): `- a point`, a fence at column 0, then `    Does NOT do: y` counted as the list
        item's paragraph; the fence ended the list, so the label is indented code. A table or a heading at column 0
        ends it too, and 8 spaces inside the item is code in the item. A label continuing the item still counts."""
        tail = "\n\n    Does NOT do: y\n"
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\n- a point\n\n```sh\nmake x\n```" + tail}),
            "AUTH-002": body(EN, swap={"context": "## Context\n- a point\n\n| a | b |\n|---|---|\n| 1 | 2 |" + tail}),
            "AUTH-003": body(EN, swap={"context": "## Context\n- a point\n\n### Notes" + tail}),
            "AUTH-004": body(EN, swap={"context": "## Context\n- a point\n\n        Does NOT do: y\n"}),
            "AUTH-005": body(EN, swap={"context": "## Context\n- a point\n" + tail}),
        })
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")
        self.assertEqual(self.story1(out, "AUTH-005"), [], out)

    # ── Round 7: cold breaker 7 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r7_a_comment_opened_on_a_bullet_hides_its_label(self):
        """Breaker round 7 (ESC-660): `- <!-- draft`, a blank line, then the item's `Does NOT do:` line and `-->`: the
        comment was read as inline text, so the blank line broke it open and the label counted. A renderer hides it
        all in the list item. A comment opening a list item's content runs across blank lines to its `-->`."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n- <!-- draft, not decided yet\n\n"
                                                                  "  Does NOT do: anything else.\n  -->\n"})})
        self.missing(out, "AUTH-001", "does not do")

    def test_PLAN_003_S2_r7_an_ordered_or_nested_item_opening_a_comment_hides_it_too(self):
        """Breaker round 7 (ESC-660): the same after `1.`, `1)` and a nested bullet."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n1. <!-- draft, not decided yet\n\n"
                                                  "   Does NOT do: anything else.\n   -->\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n1) <!-- draft, not decided yet\n\n"
                                                  "   Does NOT do: anything else.\n   -->\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n\n- a point\n  - <!-- draft, not decided yet\n\n"
                                                  "    Does NOT do: anything else.\n    -->\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    def test_PLAN_003_S2_r7_an_unclosed_comment_opened_on_a_bullet_hides_the_rest_of_its_item(self):
        """Breaker round 7 (ESC-660), changed in round 8 (ESC-661): `- <!-- draft below`, never closed, hides the rest
        of its list item, as CommonMark ends the comment with the item: the item's Does NOT do label is hidden, the
        sections after the item are read, and there is no "never closed" error."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n- <!-- draft below\n\n"
                                                                  "  Does NOT do:\n  - x\n"})})
        self.missing(out, "AUTH-001", "does not do")
        errs = self.story1(out, "AUTH-001")
        self.assertFalse(any("comment" in e.lower() for e in errs), out)
        for section in ("user story", "acceptance criteria", "testable units", "definition of done"):
            self.assertFalse(any(self.names(e, section) for e in errs), (section, out))

    def test_PLAN_003_S2_r7_a_one_line_comment_on_a_bullet_hides_only_itself(self):
        """Breaker round 7 (ESC-660): `- <!-- note -->` closes on its line; a real `Does NOT do:` line after it counts
        and no comment error is given."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n- <!-- note -->\n\nDoes NOT do:\n- x\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n- <!-- note -->\n- Does NOT do: x\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            self.assertEqual(self.story1(out, sid), [], (sid, out))

    # ── Round 8: cold breaker 8 ───────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r8_a_comment_in_a_list_item_ends_with_the_item(self):
        """Breaker round 8 (ESC-661): `- <!-- TODO` in the Does NOT do list ran to a later `<!-- units reviewed -->`
        and hid the sections between: a false STORY-1 error. In CommonMark the comment ends with its list item."""
        out = self.judged({"AUTH-001": body(EN, swap={
            "context": "## Context\nWhy.\n\nDoes NOT do:\n- <!-- TODO: one more limit\n- Judge quality.\n",
            "testable units": "<!-- units reviewed -->\n" + EN["testable units"]})})
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    def test_PLAN_003_S2_r8_a_comment_in_a_quote_ends_with_the_quote(self):
        """Breaker round 8 (ESC-661): `> <!-- note` ran past the quote to a later `<!-- ok -->`, hiding the Does NOT do
        line and two sections. A line without `>` ends the quote, and the comment with it: no lazy line continues an
        HTML block."""
        out = self.judged({"AUTH-001": body(EN, swap={
            "context": "## Context\nWhy.\n\n> <!-- note: reword\nDoes NOT do:\n- x\n",
            "testable units": "<!-- ok -->\n" + EN["testable units"]})})
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    def test_PLAN_003_S2_r8_a_label_only_in_a_quoted_fence_after_an_item_comment_does_not_count(self):
        """Breaker round 8 (ESC-662): an unclosed `- <!-- TODO` ran to the `-->` of a mermaid arrow in a quoted fence,
        and the `Does NOT do:` line in that fence counted: a false pass. The comment ends with its item; the label is
        code."""
        out = self.judged({"AUTH-001": body(EN, swap={
            "context": "## Context\nWhy.\n\n- <!-- TODO: write the limits\n- Scope is the doctor.\n\n"
                       "> ```mermaid\n> A --> B\n> Does NOT do:\n> ```\n"})})
        self.missing(out, "AUTH-001", "does not do")
        errs = self.story1(out, "AUTH-001")
        self.assertFalse(any("comment" in e.lower() for e in errs), out)

    def test_PLAN_003_S2_r8_an_unclosed_comment_in_a_container_hides_only_the_container(self):
        """Breaker round 8 (ESC-661): an unclosed comment opened after `-`, `1.`, a nested bullet or `>` gets no
        "never closed" error, and the lines after its list item or quote are read: the label there counts."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\n- <!-- TODO: more limits\n\nDoes NOT do:\n- x\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\n1. <!-- TODO\n\n   still hidden\n\n"
                                                  "Does NOT do:\n- x\n"}),
            "AUTH-003": body(EN, swap={"context": "## Context\nWhy.\n\n- a point\n  - <!-- TODO\n- Does NOT do: y\n"}),
            "AUTH-004": body(EN, swap={"context": "## Context\nWhy.\n\n> <!-- note: reword\n\nDoes NOT do:\n- x\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004"):
            with self.subTest(sid):
                self.assertEqual(self.story1(out, sid), [], (sid, out))

    # ── Round 9: cold breaker 9 ───────────────────────────────────────────────────────────────────────────────
    P2_CONTEXT = ("## Context\nTo reproduce:\n\n1. Run the doctor:\n\t```bash\n\t# from the repo root\n"
                  "\tpython3 .keelokit/bin/doctor.py\n\t```\n\nDoes NOT do:\n- x.\n")

    def test_PLAN_003_S2_r9_a_tab_indented_fence_in_a_list_item_stays_code(self):
        """Breaker round 9 (ESC-663): a fence in `1. ` indented by a tab was measured at column 0, so its `# from the
        repo root` read as an h1 that ended the Context: a false missing Does NOT do error. A tab advances to the next
        multiple of 4, so the fence is in the item and the comment is code."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": self.P2_CONTEXT})})
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    def test_PLAN_003_S2_r9_a_label_in_a_tab_indented_fence_in_a_list_item_does_not_count(self):
        """Breaker round 9 (ESC-663): the only `Does NOT do:` in the Context sits in a tab-indented fence in a list
        item, which a renderer shows as code; it was read as text and counted: a false pass."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nA story file looks like:\n\n"
                                                                  "- the Context, e.g.\n\t```markdown\n\tDoes NOT do:\n"
                                                                  "\t- y\n\t```\n"})})
        self.missing(out, "AUTH-001", "does not do")

    def test_PLAN_003_S2_r9_a_tab_recipe_line_does_not_close_a_fence_in_a_list_item(self):
        """Breaker round 9 (ESC-663): a Makefile recipe line (a tab, as Make requires) inside a fence in a list item
        closed the fence, so `# then deploy` read as an h1 and the closing fence opened a new one: a false error."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": "## Context\nSteps:\n\n- add the target:\n\n  ```make\n"
                                                                  "  build:\n\tgo build ./...\n  # then deploy\n  ```\n\n"
                                                                  "Does NOT do:\n- x.\n"})})
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    def test_PLAN_003_S2_r9_the_same_fence_indented_by_spaces_still_passes(self):
        """Breaker round 9 (ESC-663), control: the round-9 list-item fence indented by 4 spaces instead of a tab passes
        today and keeps passing."""
        out = self.judged({"AUTH-001": body(EN, swap={"context": self.P2_CONTEXT.replace("\t", "    ")})})
        self.assertEqual(self.story1(out, "AUTH-001"), [], out)

    # ── Round 10: cold breaker 10 ─────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r10_emphasis_on_not_inside_the_label_counts(self):
        """Breaker round 10 (ESC-615): `Does **NOT** do:` and `Does *NOT* do:` render as the label, but STORY-1 said it
        was missing. Emphasis marks inside the label phrase are ignored."""
        labels = {"AUTH-001": "Does **NOT** do:", "AUTH-002": "Does *NOT* do:", "AUTH-003": "Does __NOT__ do:",
                  "AUTH-004": "- Does **NOT** do: x"}
        out = self.judged({sid: body(EN, swap={"context": f"## Context\nWhy.\n\n{label}\n- y\n"})
                           for sid, label in labels.items()})
        for sid in labels:
            with self.subTest(sid):
                self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r10_emphasis_inside_the_spanish_label_counts(self):
        """Breaker round 10 (ESC-615): `No **hace**:` renders as `No hace:` and counts; `No _hace_:` too."""
        labels = {"AUTH-001": "No **hace**:", "AUTH-002": "No _hace_:"}
        out = self.judged({sid: body(ES, swap={"context": f"## Contexto\nPor qué.\n\n{label}\n- y\n"})
                           for sid, label in labels.items()})
        for sid in labels:
            with self.subTest(sid):
                self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r10_another_word_inside_the_label_is_still_no_label(self):
        """Breaker round 10 (ESC-615), control: `Does NOT really do:` and `Does **NOT really** do:` are no label;
        ignoring emphasis does not loosen the phrase."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\nDoes NOT really do:\n- y\n"}),
            "AUTH-002": body(EN, swap={"context": "## Context\nWhy.\n\nDoes **NOT really** do:\n- y\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    # ── Round 11: cold breaker 11 ─────────────────────────────────────────────────────────────────────────────
    def label_counts(self, sections: dict, heading: str, labels: dict[str, str]) -> None:
        """Each label, as the Context's only Does NOT do line, gives no STORY-1 error."""
        out = self.judged({sid: body(sections, swap={"context": f"{heading}\nWhy.\n\n{label}\n- y\n"})
                           for sid, label in labels.items()})
        for sid in labels:
            with self.subTest(sid):
                self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r11_two_spaces_between_the_label_words_count_as_one(self):
        """Breaker round 11 (ESC-665): `Does  NOT do:` renders as `Does NOT do:` but got a false STORY-1 error. A run
        of spaces or tabs between the label's words is one space, as in heading names."""
        self.label_counts(EN, "## Context", {"AUTH-001": "Does  NOT do:", "AUTH-002": "Does NOT   do:",
                                             "AUTH-003": "Does\tNOT do:"})

    def test_PLAN_003_S2_r11_an_nbsp_between_the_label_words_counts_as_a_space(self):
        """Breaker round 11 (ESC-665): `Does<NBSP>NOT do:` shows as the label but got a false STORY-1 error."""
        self.label_counts(EN, "## Context", {"AUTH-001": "Does NOT do:", "AUTH-002": "Does NOT  do:"})

    def test_PLAN_003_S2_r11_extra_whitespace_in_the_spanish_label_counts(self):
        """Breaker round 11 (ESC-665): `No  hace:` and `No<NBSP>hace:` count as `No hace:`."""
        self.label_counts(ES, "## Contexto", {"AUTH-001": "No  hace:", "AUTH-002": "No hace:"})

    def test_PLAN_003_S2_r11_no_space_between_the_label_words_is_still_no_label(self):
        """Breaker round 11 (ESC-665), control: `DoesNOT do:` and `Nohace:` are no label; whitespace runs collapse,
        but a missing space is not added."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\nDoesNOT do:\n- y\n"}),
            "AUTH-002": body(ES, swap={"context": "## Contexto\nPor qué.\n\nNohace:\n- y\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(sid):
                self.missing(out, sid, "does not do")

    # ── Round 12: cold breaker 12 ─────────────────────────────────────────────────────────────────────────────
    def test_PLAN_003_S2_r12_a_closing_fence_followed_by_an_nbsp_does_not_close(self):
        """Breaker round 12 (ESC-668): ```` ``` ```` then a no-break space closed the fence, though CommonMark allows only
        spaces and tabs after a closing fence: a renderer shows the Testable units and Definition of done as code, and
        STORY-1 passed. NBSP is content, so the fence stays open and both sections are missing."""
        out = self.judged({"AUTH-001": body(EN, swap={
            "acceptance criteria": "## Acceptance criteria\n```gherkin\n{scenarios}``` \n"})})
        self.missing(out, "AUTH-001", "testable units")
        self.missing(out, "AUTH-001", "definition of done")

    def test_PLAN_003_S2_r12_a_label_followed_by_an_nbsp_counts(self):
        """Breaker round 12 (ESC-668): `Does NOT do` then a no-break space at the end of the line renders as the label
        but got a false STORY-1 error. At the end of the label line a trailing NBSP is allowed, as between its words
        (ESC-665)."""
        out = self.judged({
            "AUTH-001": body(EN, swap={"context": "## Context\nWhy.\n\nDoes NOT do \n- x\n"}),
            "AUTH-002": body(ES, swap={"context": "## Contexto\nPor qué.\n\nNo hace  \n- x\n"}),
        })
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(sid):
                self.assertEqual(self.story1(out, sid), [], (sid, out))

    def test_PLAN_003_S2_r12_an_nbsp_only_line_in_a_list_item_fence_is_not_blank(self):
        """Breaker round 12 (ESC-668): a line holding only a no-break space inside a list item's fence read as blank,
        so the fence went on to its closing line. In CommonMark the line is content at column 0: it ends the item and
        its fence, and the indented ```` ``` ```` after it opens a fence that hides the User story and the Acceptance
        criteria up to the gherkin fence's end, as pandoc renders it."""
        out = self.judged({"AUTH-001": body(EN, swap={
            "context": "## Context\nWhy.\n\nDoes NOT do:\n- x\n- steps:\n\n  ```sh\n  make\n \n  ```\n"})})
        self.missing(out, "AUTH-001", "user story")
        self.missing(out, "AUTH-001", "acceptance criteria")
        errs = self.story1(out, "AUTH-001")
        for present in ("testable units", "definition of done"):
            self.assertFalse(any(self.names(e, present) for e in errs), (present, out))


class StoryRuleShipsTest(unittest.TestCase):
    """S5: the rule and the texts that tell a planner about it ship."""

    @staticmethod
    def says_checked(text: str) -> bool:
        """STORY-1 by name, or one paragraph that says the doctor checks the sections."""
        if "STORY-1" in text:
            return True
        return any(re.search(r"section", p, re.I) and re.search(r"\bdoctor\b", p) and re.search(r"\bcheck", p, re.I)
                   for p in re.split(r"\n\s*\n", text))

    @staticmethod
    def says_limits(text: str) -> bool:
        flat = re.sub(r"\s+", " ", text)
        twelve = re.search(r"\b12\b[^.]{0,60}\bscenarios?\b|\bscenarios?\b[^.]{0,60}\b12\b", flat, re.I)
        ten = re.search(r"\b10\b[^.]{0,60}\btouches\b|\btouches\b[^.]{0,60}\b10\b", flat, re.I)
        return bool(twelve and ten)

    def test_PLAN_003_S5_rules_toml_has_story_1(self):
        rules = tomllib.loads((REPO / "template/.keelokit/harness/rules.toml").read_text())["rule"]
        found = [r for r in rules if r.get("id") == "STORY-1"]
        self.assertEqual(len(found), 1, "template/.keelokit/harness/rules.toml has no STORY-1 rule")
        rule = found[0]
        self.assertEqual(rule.get("level"), "MUST")
        self.assertIn("script:.keelokit/bin/doctor.py", rule.get("enforced_by", []))
        self.assertIn("ci:checks", rule.get("enforced_by", []))
        self.assertEqual(rule.get("when"), "backlog/stories")
        self.assertTrue(rule.get("rule") and rule.get("why"), rule)

    def test_PLAN_003_S5_plan_backlog_says_the_sections_are_checked_and_the_limits(self):
        text = (REPO / "skills/plan-backlog/SKILL.md").read_text()
        self.assertTrue(self.says_checked(text), "plan-backlog does not say the sections are checked (STORY-1)")
        self.assertTrue(self.says_limits(text), "plan-backlog does not give the size limits (12 scenarios, 10 touches)")

    def test_PLAN_003_S5_backlog_readme_says_the_sections_are_checked_and_the_limits(self):
        text = (REPO / "template/backlog/README.md").read_text()
        self.assertTrue(self.says_checked(text), "backlog/README.md does not say the sections are checked (STORY-1)")
        self.assertTrue(self.says_limits(text), "backlog/README.md does not give the size limits (12 scenarios, 10 touches)")


if __name__ == "__main__":
    unittest.main()
