"""PLAN-004: an agent that didn't write it audits the context, the PRD and the backlog before each approval.
The agents and skills are prose: these tests read them and check the rules are written.
Run: python3 -m unittest tests.test_planning_audits -q"""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKLOG_AUDITOR = "agents/backlog-auditor.md"
CONTEXT_AUDITOR = "agents/context-auditor.md"
PLAN_INTAKE = "skills/plan-intake/SKILL.md"
PLAN_BACKLOG = "skills/plan-backlog/SKILL.md"
PROJECT_NEW = "skills/project-new/SKILL.md"
PROJECT_ADOPT = "skills/project-adopt/SKILL.md"
READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "Bash"}


def text(rel: str) -> str:
    path = REPO / rel
    return path.read_text() if path.exists() else ""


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
    """Blocks split at blank lines and at the start of each bullet or numbered step, line breaks joined."""
    return [re.sub(r"\s+", " ", p) for p in re.split(r"\n\s*\n|\n(?=\s*(?:- |\d+\. ))", body)]


def front_matter(body: str) -> tuple[dict, str]:
    """An agent file's `---` front matter as {key: value}, and the body after it."""
    m = re.match(r"(?s)---\n(.*?)\n---\n(.*)", body)
    if not m:
        return {}, body
    fields = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields, m.group(2)


def output_block(body: str) -> str:
    """The first fenced code block after the last line that says 'Output' (a heading or 'Output:')."""
    starts = list(re.finditer(r"(?im)^#*\s*output\b[^\n]*$", body))
    if not starts:
        return ""
    block = re.search(r"(?s)```[^\n]*\n(.*?)```", body[starts[-1].end():])
    return block.group(1) if block else ""


class PlanningAuditsTest(unittest.TestCase):

    def agent(self, rel: str) -> tuple[dict, str]:
        body = text(rel)
        self.assertTrue(body, f"{rel} exists")
        fields, rest = front_matter(body)
        self.assertTrue(fields, f"{rel} starts with a --- front matter block")
        return fields, rest

    def assertParagraph(self, body: str, patterns: list[str], why: str):
        """Some one paragraph of `body` matches every regex in `patterns` (case-insensitive)."""
        hits = [p for p in paragraphs(body) if all(re.search(pat, p, re.I) for pat in patterns)]
        self.assertTrue(hits, f"{why}: no paragraph matches all of {patterns}")

    def assertSentence(self, body: str, patterns: list[str], why: str, flags=re.I):
        hits = [s for s in sentences(body) if all(re.search(pat, s, flags) for pat in patterns)]
        self.assertTrue(hits, f"{why}: no sentence matches all of {patterns}")

    # S1: the backlog auditor exists and reads cold
    def test_PLAN_004_S1_backlog_auditor_has_valid_read_only_front_matter(self):
        fields, _ = self.agent(BACKLOG_AUDITOR)
        self.assertEqual(fields.get("name"), "backlog-auditor", "name matches the file name")
        description = fields.get("description", "")
        self.assertTrue(description, "a description says when to use it")
        self.assertNotRegex(description, r"<[^>]+>", "claude.ai's upload rejects a description with tags")
        self.assertRegex(description, r"(?i)backlog", "the description says it audits a backlog")
        tools = {t.strip() for t in fields.get("tools", "").split(",") if t.strip()}
        self.assertEqual(tools, READ_ONLY_TOOLS, "read-only tools only: Read, Grep, Glob, Bash (no Edit, no Write)")

    def test_PLAN_004_S1_backlog_auditor_did_not_write_it_and_owes_no_charity(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertRegex(body, r"(?i)\b(did not|didn't) write\b", "it says it did not write the backlog")
        self.assertRegex(body, r"(?i)\bno charity\b", "it owes the backlog no charity")

    def test_PLAN_004_S1_backlog_auditor_runs_the_doctor_first_as_the_floor(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn(".keelokit/bin/doctor.py", body, "it runs the project's doctor")
        self.assertParagraph(body, [r"doctor", r"\bfirst\b|\bfloor\b"], "the doctor runs first, as the floor")
        checks = re.search(r"(?i)vertical slice", body)
        doctor = body.find("doctor.py")
        self.assertTrue(checks and doctor < checks.start(), "the doctor comes before its own checks")

    def test_PLAN_004_S1_backlog_auditor_checks_delivery_slices_and_scope(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"SC-|in-scope line|\bIn line", r"JRN-|journey", r"MET-|metric",
                                    r"serves?\b", r"deliver"],
                             "each in-scope line, journey and metric is really delivered by the stories that serve it")
        self.assertParagraph(body, [r"vertical slice", r"observ"], "vertical slices observable alone")
        self.assertParagraph(body, [r"\bone (focused )?session\b"], "one session each")
        self.assertParagraph(body, [r"does not do"], "a Does NOT do list")

    def test_PLAN_004_S1_backlog_auditor_checks_dimensions_and_touches(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"uncomfortable", r"dimension"], "the uncomfortable cases of each declared dimension")
        self.assertParagraph(body, [r"touches", r"dimension", r"impl"], "dimensions the touches imply")
        self.assertParagraph(body, [r"touches", r"\bmiss|\bomit|\black|\bleaves? out", r"\bpaths?\b"],
                             "touches that miss a path the story must change")

    def test_PLAN_004_S1_backlog_auditor_checks_dependencies_invariants_and_targets(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"hidden dependenc|depend\w*[^.]{0,80}\blater (story|stories|wave)"],
                             "hidden dependencies (a story that needs what a later story creates)")
        self.assertParagraph(body, [r"INV-|invariant", r"NFR-|quality target", r"\bbreak"],
                             "invariants and quality targets on the stories that can break them")

    def test_PLAN_004_S1_backlog_auditor_checks_wave_order_and_gaps(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bwaves?\b", r"foundation", r"core (user )?journey"],
                             "wave order: foundations, then the core journeys")
        self.assertRegex(body, r"(?is)\bmust\b.{0,40}\bshould\b.{0,40}\bcould\b", "must before should before could")
        self.assertParagraph(body, [r"unknowns?\b", r"\bearly|\bfirst"], "unknowns early")
        self.assertParagraph(body, [r"GAP-|\bgaps?\b", r"referenc|\bcites?\b"], "gaps referenced")

    def test_PLAN_004_S1_backlog_auditor_output_starts_with_its_verdict_and_names_stories(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        block = output_block(body)
        self.assertTrue(block.strip(), f"{BACKLOG_AUDITOR} has a code block under 'Output'")
        first = re.sub(r"\s+", " ", block.strip().splitlines()[0]).strip()
        self.assertEqual(first, "VERDICT: READY | READY WITH FIXES | NOT READY")
        self.assertRegex(block, r"(?i)story id|<id>|\b[A-Z]+-N{3}\b|<story>",
                         "each finding in the output names its story id")

    def test_PLAN_004_S1_every_auditor_a_skill_names_exists(self):
        """docs: an agent a skill delegates to is a file under agents/."""
        names = set()
        for path in REPO.glob("skills/*/SKILL.md"):
            names |= set(re.findall(r"`([a-z]+(?:-[a-z]+)*-auditor)`", path.read_text()))
        self.assertIn("backlog-auditor", names, "a skill names the backlog-auditor agent")
        for name in sorted(names):
            with self.subTest(agent=name):
                self.assertTrue((REPO / "agents" / f"{name}.md").exists(), f"agents/{name}.md exists")

    # S2: the context auditor reads the PRD's ids too
    def test_PLAN_004_S2_context_auditor_traces_sc_lines_to_the_context(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"SC-", r"\btrac", r"context"], "every SC line traces to the context")

    def test_PLAN_004_S2_context_auditor_checks_metrics_are_measurable_and_measured(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"MET-|metric", r"measurable",
                                    r"(how|way)\b[^.]{0,40}measur|measured (by|with|from|how)"],
                             "every metric is measurable and has a way to be measured")

    def test_PLAN_004_S2_context_auditor_checks_journeys_cover_every_user(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"JRN-|journey", r"product\.md", r"\b(every|each|all)\b[^.]{0,20}\busers?\b"],
                             "the journeys cover every user of product.md")

    def test_PLAN_004_S2_context_auditor_checks_quality_targets_and_their_check(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"NFR-|quality target", r"measurable", r"\bcheck\b"],
                             "every quality target is measurable with its check")

    def test_PLAN_004_S2_context_auditor_simulates_the_planner_as_a_fourth_reader(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"\bplanner\b", r"\breaders?\b|\bfourth\b"], "the planner is a reader it simulates")
        self.assertNotRegex(body, r"(?i)\bthree readers\b", "four readers now, not three")
        self.assertRegex(output_block(body), r"(?i)\bplanner\b", "the UNANSWERABLE line has the planner too")

    # S3: the audits are part of the gates
    def test_PLAN_004_S3_plan_intake_runs_the_context_auditor_before_handing_back(self):
        sec = section(text(PLAN_INTAKE), r"hand back")
        self.assertTrue(sec.strip(), f"{PLAN_INTAKE} has a section whose heading says 'hand back'")
        self.assertIn("context-auditor", sec)
        self.assertNotRegex(sec, r"(?i)deep review", "the auditor is not offered 'for a deep review'")
        self.assertNotRegex(sec, r"(?i)\boptional", "the audit is not optional")
        report = re.search(r"(?im)^\s*\d+\.\s+Report\b", sec)
        self.assertTrue(report, "the hand-back section has a Report step")
        self.assertLess(sec.index("context-auditor"), report.start(), "the audit runs before the report")

    def test_PLAN_004_S3_plan_backlog_runs_the_backlog_auditor_before_approval(self):
        sec = section(text(PLAN_BACKLOG), r"^\d+\.\s*Check\b")
        self.assertTrue(sec.strip(), f"{PLAN_BACKLOG} has its '## 5. Check' section")
        self.assertIn("backlog-auditor", sec)
        approve = [m.start() for m in re.finditer(r"(?i)\bapprov", sec)]
        self.assertTrue(approve, "the Check section asks for approval")
        self.assertLess(sec.index("backlog-auditor"), approve[-1], "the audit runs before asking for approval")

    def test_PLAN_004_S3_plan_backlog_fixes_and_reruns_at_most_once_then_shows_the_verdict(self):
        sec = section(text(PLAN_BACKLOG), r"^\d+\.\s*Check\b")
        self.assertParagraph(sec, [r"\bfix", r"\bagain\b|re-?run", r"at most once|only once|once more"],
                             "fix what the auditor finds and run it again at most once")
        self.assertSentence(sec, [r"\b(show|present|tell)", r"\bverdict\b"], "show the verdict to the person")

    def test_PLAN_004_S3_project_new_shows_the_verdict_at_gates_1_2_and_5(self):
        body = text(PROJECT_NEW)
        for heading, auditor in ((r"^1\.\s*Intake", r"context.auditor"), (r"^2\.\s*Product", r"auditor"),
                                 (r"^5\.\s*Backlog", r"backlog.auditor")):
            with self.subTest(gate=heading):
                sec = section(body, heading)
                self.assertTrue(sec.strip(), f"{PROJECT_NEW} has the section {heading}")
                self.assertRegex(sec, rf"(?i){auditor}", "the gate names the auditor")
                verdict = re.search(r"(?i)\bverdict\b", sec)
                self.assertTrue(verdict, "the gate shows the auditor's verdict")
                approve = [m.start() for m in re.finditer(r"(?i)\bapprov", sec)]
                self.assertTrue(approve and verdict.start() < approve[-1],
                                "the verdict is shown before asking for approval")

    def test_PLAN_004_S3_project_adopt_shows_the_verdict_at_its_backlog_gate(self):
        sec = section(text(PROJECT_ADOPT), r"backlog")
        self.assertTrue(sec.strip(), f"{PROJECT_ADOPT} has its backlog section")
        self.assertRegex(sec, r"(?i)backlog.auditor", "the backlog gate names the backlog auditor")
        self.assertRegex(sec, r"(?i)\bverdict\b", "the backlog gate shows its verdict")

    # S4: automatic mode approves only on a clean verdict
    def automatic_mode(self) -> str:
        paras = [p for p in paragraphs(text(PROJECT_NEW)) if p.strip().startswith("**Automatic mode**")]
        self.assertTrue(paras, f"{PROJECT_NEW} has a paragraph starting with **Automatic mode**")
        return paras[0]

    def test_PLAN_004_S4_automatic_mode_approves_the_context_only_on_ready_or_gaps_without_a_blocker(self):
        para = self.automatic_mode()
        self.assertSentence(para, [r"(?i)context", r"(?i)\bonly\b", r"\bREADY\b(?! WITH)", r"\bREADY WITH GAPS\b",
                                   r"(?i)\bno blocking gap"], "the context: READY, or READY WITH GAPS with no blocking gap",
                            flags=0)

    def test_PLAN_004_S4_automatic_mode_approves_the_backlog_only_on_ready(self):
        para = self.automatic_mode()
        self.assertSentence(para, [r"(?i)backlog", r"(?i)\bonly\b", r"\bREADY\b(?! WITH)"],
                            "the backlog only on READY", flags=0)
        self.assertNotRegex(para, r"(?i)backlog[^.;]{0,40}\bon\b[^.;]{0,20}READY WITH FIXES",
                            "READY WITH FIXES does not approve the backlog")

    def test_PLAN_004_S4_any_other_verdict_stops_for_the_person(self):
        para = self.automatic_mode()
        self.assertRegex(para, r"(?i)\b(any|every)? ?other verdict\b[^.]{0,100}\b(stops?|waits?|asks?)\b"
                               r"|\b(stops?|waits?)\b[^.]{0,100}\bother verdict\b",
                         "any other verdict stops for the person")


if __name__ == "__main__":
    unittest.main()
