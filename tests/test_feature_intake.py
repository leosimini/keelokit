"""PLAN-005: after the first backlog, a new feature amends the PRD under its ids, is approved, then gets stories.
The skills and the PRD template are prose: these tests read them and check the rules are written.
Run: python3 -m unittest tests.test_feature_intake -q"""
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_doctor_prd as prd_fixture  # noqa: E402  (the module, not its class: its tests don't run twice)

REPO = Path(__file__).resolve().parents[1]
PLAN_INTAKE = "skills/plan-intake/SKILL.md"
PRD_TEMPLATE = "skills/project-new/references/prd-template.md"
PLAN_BACKLOG = "skills/plan-backlog/SKILL.md"
ROUTER = "skills/keelokit/SKILL.md"


def text(rel: str) -> str:
    return (REPO / rel).read_text()


def section(body: str, heading: str) -> str:
    """The text under the first markdown heading (any level) whose title matches the regex `heading`
    (case-insensitive), up to the next heading of the same or a higher level."""
    for m in re.finditer(r"(?m)^(#{1,6}) +([^\n]*)\n", body):
        if re.search(heading, m.group(2), re.I):
            level = len(m.group(1))
            rest = body[m.end():]
            end = re.search(rf"(?m)^#{{1,{level}}} ", rest)
            return rest[: end.start()] if end else rest
    return ""


def sentences(body: str) -> list[str]:
    """The prose split into sentences (line breaks joined), for 'these words in one sentence' checks."""
    flat = re.sub(r"\s+", " ", body)
    return re.split(r"(?<=[.;])\s+|\s+(?=- )", flat)


def paragraphs(body: str) -> list[str]:
    """Blocks split at blank lines and at the start of each bullet or numbered step."""
    return re.split(r"\n\s*\n|\n(?=\s*(?:- |\d+\. ))", body)


def feature_mode(test: unittest.TestCase) -> str:
    sec = section(text(PLAN_INTAKE), r"feature mode")
    test.assertTrue(sec.strip(), f"{PLAN_INTAKE} has a heading with 'feature mode' in it, and text under it")
    return sec


class FeatureIntakeTest(unittest.TestCase):

    # S1: plan-intake has a feature mode
    def test_PLAN_005_S1_plan_intake_has_a_feature_mode_that_starts_from_the_prd(self):
        sec = feature_mode(self)
        self.assertIn("docs/prd.md", sec, "feature mode starts from an existing docs/prd.md")
        self.assertRegex(sec, r"(?is)\bstatus\b.{0,80}\bapproved\b",
                         "feature mode's precondition: the PRD's Status line says approved")
        self.assertRegex(sec, r"(?i)\bapprov\w*\b[^.|\n]{0,60}\bfirst\b|\bfirst\b[^.|\n]{0,60}\bapprov",
                         "feature mode says what to do when the PRD is not approved: approve it first")
        self.assertIn("docs/context", sec, "feature mode reads the existing context first")

    def test_PLAN_005_S1_feature_mode_asks_only_the_delta(self):
        sec = feature_mode(self)
        self.assertRegex(sec, r"(?i)\bdelta\b|\bonly\b[^.]{0,80}\bnew\b", "feature mode asks only the delta")
        for words, why in ((r"\busers?\b", "users"), (r"\brules?\b", "rules"),
                           (r"invariant|INV-", "invariants"), (r"quality target|NFR-", "quality targets"),
                           (r"\bgaps?\b|GAP-", "gaps")):
            self.assertRegex(sec, rf"(?i){words}", f"feature mode's delta covers {why}")

    def test_PLAN_005_S1_feature_mode_adds_ids_without_renumbering(self):
        sec = feature_mode(self)
        for prefix in ("INV-", "NFR-", "GAP-"):
            self.assertIn(prefix, sec, f"feature mode adds new {prefix}nnn ids")
        self.assertRegex(sec, r"(?i)\b(never|not|no|without)\b[^.]{0,60}renumber",
                         "feature mode never renumbers an existing id")

    def test_PLAN_005_S1_feature_mode_sends_wishes_to_later(self):
        sec = feature_mode(self)
        self.assertRegex(sec, r"(?i)wish(?:es)?[^\n]*\bLater\b", "in feature mode too, wishes go to the PRD's Later bucket")

    # S2: the PRD is amended under its ids and approved
    def test_PLAN_005_S2_the_prd_template_has_a_changes_table(self):
        changes = section(text(PRD_TEMPLATE), r"^Changes\b")
        self.assertTrue(changes, f"{PRD_TEMPLATE} has a '## Changes' section")
        header = re.search(r"(?m)^\|([^\n]*)\|\s*\n\|[-| :]+\|", changes)
        self.assertTrue(header, "the Changes section is a table")
        columns = [c.strip().lower() for c in header.group(1).split("|")]
        for column in ("date", "change", "why", "approved by"):
            self.assertIn(column, columns, f"the Changes table has a '{column}' column")

    def test_PLAN_005_S2_a_feature_appends_ids_after_the_highest_and_never_reuses_one(self):
        both = text(PRD_TEMPLATE) + "\n" + text(PLAN_INTAKE)
        hits = [s for s in sentences(both) if re.search(r"(?i)\bhighest\b", s)]
        self.assertTrue(hits, "the template or plan-intake says new ids go after the highest one")
        self.assertTrue(any(re.search(r"(?i)\bids?\b|SC-|JRN-|MET-", s) for s in hits),
                        "the 'after the highest' rule is about the PRD's ids")
        sec = feature_mode(self)
        for prefix in ("SC-", "JRN-", "MET-"):
            self.assertIn(prefix, sec, f"feature mode appends new {prefix}nnn lines to the PRD")
        self.assertRegex(both, r"(?i)\b(never|not)\b[^.]{0,40}reus", "an id is never reused")

    def test_PLAN_005_S2_a_move_between_buckets_keeps_its_id_and_writes_a_changes_row(self):
        both = text(PRD_TEMPLATE) + "\n" + text(PLAN_INTAKE)
        hits = [s for s in sentences(both)
                if re.search(r"(?i)\bmov(e|es|ed|ing)\b|\bbucket\b", s)
                and re.search(r"\bChanges\b", s)
                and re.search(r"(?i)\b(why|reason)\b", s)]
        self.assertTrue(hits, "one sentence says a line that moves bucket gets a Changes row with the reason why")
        self.assertRegex(both, r"(?i)keeps? its id", "a line that moves keeps its id")
        self.assertRegex(feature_mode(self), r"(?i)keeps? its id", "feature mode says a line that moves keeps its id")

    def test_PLAN_005_S2_the_amendment_is_approved_before_any_story(self):
        sec = feature_mode(self)
        self.assertRegex(sec, r"(?is)\b(show|present)\w*\b.{0,200}\bapprov",
                         "the amendment is shown to the person for approval")
        self.assertRegex(sec, r"(?is)approv\w*.{0,200}\bbefore\b.{0,120}(stor|plan-backlog)"
                              r"|\b(no|never|not)\b.{0,40}(stor|plan-backlog).{0,160}\b(until|before)\b.{0,80}approv",
                         "no story is planned before the amendment is approved")

    # S3: the backlog follows the amendment
    def test_PLAN_005_S3_plan_backlog_plans_the_new_lines_from_a_feature_serving_their_ids(self):
        body = text(PLAN_BACKLOG)
        self.assertTrue(re.search(r"(?i)amend", body), "plan-backlog says what it does after a PRD amendment")
        hits = [s for s in sentences(body)
                if "feature:<date>" in s and re.search(r"\bserv(e|es|ing)\b", s) and re.search(r"(?i)\bnew\b", s)]
        self.assertTrue(hits, "one sentence: the new lines are planned with origin = \"feature:<date>\", serving their ids")

    def test_PLAN_005_S3_a_done_story_whose_line_moved_to_out_is_never_edited(self):
        body = text(PLAN_BACKLOG)
        paragraphs = re.split(r"\n\s*\n|\n(?=\s*- )", body)
        hits = [p for p in paragraphs
                if re.search(r"\bOut\b", p) and re.search(r"(?i)\bdone\b", p)
                and re.search(r"(?i)remov", p) and re.search(r"(?i)\bback\b", p)]
        self.assertTrue(hits, "one bullet: a done story whose line moved to Out gets a new story that removes the "
                              "capability, or the line moves back")
        self.assertRegex(hits[0], r"(?i)\bnever\b[^.]{0,40}\bedit", "the done story itself is never edited")
        self.assertRegex(hits[0], r"(?i)\bnew story\b", "the removal is a new story")

    # S4: the router offers the path
    def test_PLAN_005_S4_the_router_sends_a_feature_request_with_a_prd_to_feature_mode(self):
        rows = [line for line in text(ROUTER).splitlines()
                if "plan-intake" in line and re.search(r"(?i)feature mode", line) and re.search(r"(?i)\bPRD\b|prd\.md", line)]
        self.assertTrue(rows, f"{ROUTER} has a route: a new feature on a project with a PRD → plan-intake's feature mode")

    # Reviewer findings (PLAN-005 review)
    def test_PLAN_005_S1_r4_the_router_and_feature_mode_need_an_approved_prd_status(self):
        router = text(ROUTER)
        rows = [line for line in router.splitlines()
                if re.search(r"(?i)feature mode", line) and re.search(r"(?i)\bstatus\b.{0,80}\bapproved\b", line)]
        self.assertTrue(rows, f"{ROUTER}: the feature-mode route is taken when the PRD's Status line says approved")
        self.assertRegex(router, r"(?i)\bapprov\w*\b[^.|\n]{0,60}\bfirst\b|\bfirst\b[^.|\n]{0,60}\bapprov",
                         f"{ROUTER} says what to do when the PRD is not approved: approve it first")

    def test_PLAN_005_S1_r7_the_prd_counts_as_approved_by_its_status_line_or_the_gate_2_date(self):
        sec = feature_mode(self)
        router_rows = [line for line in text(ROUTER).splitlines() if re.search(r"(?i)feature mode", line)]
        for where, body in (("plan-intake's feature mode", sec), (ROUTER, "\n".join(router_rows))):
            with self.subTest(where):
                self.assertIn("approved (<date>)", body, f"{where}: the Status line's `approved (<date>)` counts")
                self.assertIn(".keelokit/state.toml", body, f"{where}: a gate 2 date in state.toml counts too")
                self.assertRegex(body, r"(?i)gate 2", f"{where}: the state.toml date is gate 2's")
        self.assertIn("Status: approved (<date>)", sec,
                      "feature mode writes `Status: approved (<date>)` once the person approves a draft PRD")
        self.assertRegex(sec, r"(?is)\byes\b.{0,80}\bwrite\b.{0,20}Status: approved",
                         "the Status line is written after the person's yes, not before")
        self.assertNotIn("project-new", "\n".join(router_rows),
                         f"{ROUTER}: the feature route approves a draft PRD itself, it doesn't send to project-new")

    def test_PLAN_005_S3_r1_a_move_to_out_of_a_built_line_adds_an_in_line_for_the_removal(self):
        def says_it(body: str) -> bool:
            return any(re.search(r"\bOut\b", p) and re.search(r"(?i)\b(built|done)\b", p)
                       and re.search(r"\bIn\b", p) and re.search(r"(?i)remov", p) and re.search(r"(?i)\bserv", p)
                       for p in paragraphs(body))
        for where, body in (("plan-intake's feature mode", feature_mode(self)),
                            (PLAN_BACKLOG, text(PLAN_BACKLOG)), (PRD_TEMPLATE, text(PRD_TEMPLATE))):
            with self.subTest(where):
                self.assertTrue(says_it(body), f"{where}: one paragraph says a built (done) line moved to Out "
                                               "adds an In line for the removal, which the removal story serves")

    def test_PLAN_005_S2_r2_the_amendment_shown_lists_the_done_stories_of_each_line_moved_to_out(self):
        hits = [p for p in paragraphs(feature_mode(self))
                if re.search(r"(?i)\b(show|present)", p) and re.search(r"(?i)done stor", p)
                and re.search(r"\bOut\b", p) and re.search(r"(?i)remov", p)]
        self.assertTrue(hits, "the step that shows the amendment lists the done stories serving each line moved to "
                              "Out, and the removal")

    def test_PLAN_005_S3_r3_moving_a_line_back_to_in_goes_through_feature_mode(self):
        hits = [p for p in paragraphs(text(PLAN_BACKLOG))
                if re.search(r"(?i)\bback\b", p) and "plan-intake" in p and re.search(r"(?i)feature mode", p)
                and re.search(r"\bChanges\b", p) and re.search(r"(?i)approv", p)]
        self.assertTrue(hits, "plan-backlog: moving a line back to In goes through plan-intake's feature mode "
                              "(a Changes row and the person's approval), not done in plan-backlog")

    def test_PLAN_005_S3_r5_an_open_story_whose_line_moved_to_later_or_out_is_dropped_or_re_pointed(self):
        hits = [p for p in paragraphs(text(PLAN_BACKLOG))
                if re.search(r"(?i)\bopen stor", p) and re.search(r"\bLater\b", p) and re.search(r"\bOut\b", p)
                and re.search(r"(?i)\bdrop", p) and re.search(r"\bIn\b", p)]
        self.assertTrue(hits, "plan-backlog: one bullet says an open story whose line moved to Later or Out is "
                              "dropped or re-pointed to In ids")

    def test_PLAN_005_S2_r6_the_amendment_is_committed_with_its_stories(self):
        hits = [s for s in sentences(feature_mode(self))
                if re.search(r"(?i)commit", s) and re.search(r"(?i)amend|PRD", s) and re.search(r"(?i)stor", s)
                and re.search(r"(?i)together|same commit|one commit", s)]
        self.assertTrue(hits, "feature mode: the PRD amendment is committed together with its stories")


class RemovalStoryDoctorTest(unittest.TestCase):
    """S3, reviewer finding 1: the removal path passes the doctor. A built line moved to Out, an In line added for
    the removal, the done story still serving the old line and an open removal story serving the new one: no
    PRD-1 error. Fixture as tests/test_doctor_prd.py's PrdDoctorTest."""

    BUILT = "- [SC-004] (must) Pick the hairdresser — for the client\n"
    REMOVAL = "- [SC-031] (must) Remove picking the hairdresser — for the client\n"
    CHANGES = ("\n## Changes\n| Date | Change | Why | Approved by |\n|---|---|---|---|\n"
               "| 2030-01-15 | SC-004 moved from In to Out; SC-031 added to In (must) | one hairdresser only now | Ana |\n")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write(".keelokit/bin/doctor.py", prd_fixture.DOCTOR.read_text())
        self.write(".keelokit/bin/ledger.py", prd_fixture.LEDGER.read_text())
        self.write(".github/workflows/ci.yml", prd_fixture.CI)
        self.write("eslint.config.mjs", "rules: { 'no-explicit-any': 'error', 'no-console': 'off' }")
        for f in ("product", "domain", "constraints", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md",
                   "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        self.write(".keelokit/harness/rules.toml", prd_fixture.PRD_RULE)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")

    def write(self, rel: str, body: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body))

    def git(self, *args: str) -> str:
        return prd_fixture.sh(self.root, "git", *args)

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", message, "--allow-empty")

    def doctor(self) -> str:
        return prd_fixture.sh(self.root, "python3", ".keelokit/bin/doctor.py")

    def story(self, sid: str, serves: str, extra: str = "") -> None:
        epic, slug = sid.split("-")[0], sid.lower()
        self.write(f"backlog/stories/{sid}-x.md",
                   prd_fixture.STORY.format(id=sid, epic=epic, slug=slug, extra=f"serves = {serves}\n{extra}"))

    def done(self, sid: str, journey: str = "") -> None:
        title = f"it('{journey} the client books a slot', () => {{}})\n" if journey else ""  # JRN-1
        self.write(f"apps/api/{sid.lower()}.test.ts", f"it('{sid}.S1 works', () => {{}})\n" + title)  # TRACE-1
        self.commit(f"feat: {sid}\n\nStory: {sid}")

    def errors(self, out: str, *words: str) -> list[str]:
        return [e for e in prd_fixture.errors_in(out) if any(w in e for w in words)]

    def test_PLAN_005_S3_r1_the_removal_story_passes_the_doctor(self):
        prd = prd_fixture.PRD
        built = prd.replace("\n**Later:**\n", self.BUILT + "\n**Later:**\n", 1)
        self.write("docs/prd.md", built)
        for sid, serves in prd_fixture.SERVES.items():
            self.story(sid, serves)
        self.story("BOOK-004", '["SC-004"]')
        self.commit("docs: plan\n\nNo-story: docs")
        for sid in (*prd_fixture.SERVES, "BOOK-004"):
            self.done(sid, "JRN-001" if sid == "BOOK-001" else "")
        out = self.doctor()
        self.assertEqual(prd_fixture.errors_in(out), [], "fixture: the built project is healthy\n" + out)

        # The amendment: SC-004 moves to Out, SC-031 is added to In for the removal.
        amended = prd.replace("\n**Later:**\n", self.REMOVAL + "\n**Later:**\n", 1)
        amended = amended.replace("**Out (explicitly):**\n",
                                  "**Out (explicitly):**\n" + self.BUILT.replace("(must) ", ""), 1) + self.CHANGES
        self.write("docs/prd.md", amended)
        self.commit("docs: SC-004 moves to Out, SC-031 removes it\n\nNo-story: docs")
        out = self.doctor()
        self.assertTrue(self.errors(out, "SC-031"), "fixture: the removal line is In, so it needs a story\n" + out)

        self.story("BOOK-005", '["SC-031"]', 'origin = "feature:2030-01-15"\n')
        self.commit("docs: the removal story\n\nNo-story: docs")
        out = self.doctor()
        self.assertEqual(self.errors(out, "PRD-1", "SC-004", "SC-031", "BOOK-004", "BOOK-005", "serves"), [], out)
        self.assertEqual(prd_fixture.errors_in(out), [], out)
        self.assertIn("harness healthy", out)


if __name__ == "__main__":
    unittest.main()
