"""PLAN-005: after the first backlog, a new feature amends the PRD under its ids, is approved, then gets stories.
The skills and the PRD template are prose: these tests read them and check the rules are written.
Run: python3 -m unittest tests.test_feature_intake -q"""
import re
import unittest
from pathlib import Path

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


def feature_mode(test: unittest.TestCase) -> str:
    sec = section(text(PLAN_INTAKE), r"feature mode")
    test.assertTrue(sec.strip(), f"{PLAN_INTAKE} has a heading with 'feature mode' in it, and text under it")
    return sec


class FeatureIntakeTest(unittest.TestCase):

    # S1: plan-intake has a feature mode
    def test_PLAN_005_S1_plan_intake_has_a_feature_mode_that_starts_from_the_prd(self):
        sec = feature_mode(self)
        self.assertIn("docs/prd.md", sec, "feature mode starts from an existing docs/prd.md")
        self.assertRegex(sec, r"(?i)gate 2|approved", "feature mode is for a PRD already approved at gate 2")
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


if __name__ == "__main__":
    unittest.main()
