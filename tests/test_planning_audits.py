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


def prose(body: str) -> str:
    """The text with its fenced code blocks removed."""
    return re.sub(r"(?s)```.*?```", "", body)


def verdict_rules(body: str) -> str:
    """An auditor's verdict definitions: from the first line outside a code block that starts with
    'Verdict' (a heading, bold or plain) up to the 'Output' line."""
    text_only = prose(body)
    start = re.search(r"(?im)^[#*\s]*verdicts?\b", text_only)
    if not start:
        return ""
    rest = text_only[start.start():]
    end = re.search(r"(?im)^[#*\s]*output\b", rest)
    return rest[: end.start()] if end else rest


def numbered_item(body: str, needle: str) -> str:
    """The numbered or bulleted item of `body` that contains `needle`, line breaks joined."""
    for item in re.split(r"\n(?=\s*(?:\d+\.|-) )", body):
        if needle in item:
            return re.sub(r"\s+", " ", item)
    return ""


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

    # Breaker round 1 and the review (head f92fffb)

    # 1. (breaker M1, reviewer B1) the context auditor defines its verdicts; a blocking gap is never READY
    def test_PLAN_004_S2_r1_context_auditor_defines_each_verdict(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        rules = verdict_rules(body)
        self.assertTrue(rules.strip(), f"{CONTEXT_AUDITOR} defines its verdicts in a 'Verdict' paragraph before Output")
        self.assertSentence(rules, [r"\bREADY\b(?! WITH)", r"(?i)\bno findings?\b"], "READY means no findings", flags=0)
        self.assertSentence(rules, [r"\bREADY WITH GAPS\b", r"gaps\.md", r"(?i)\b(none|no|not)\b[^.;]{0,40}\bblocking"],
                            "READY WITH GAPS: only gaps recorded in gaps.md, none blocking", flags=0)
        for section in ("BLOCKERS", "INVENTION", "CONTRADICTIONS"):
            self.assertIn(section, rules, f"READY WITH GAPS has nothing under {section}")
        self.assertRegex(rules, r"(?i)PRD id|\bSC-|\bJRN-|\bMET-", "READY WITH GAPS has no finding on a PRD id")
        self.assertSentence(rules, [r"\bNOT READY\b", r"(?i)anything else|any other|otherwise|every other"],
                            "anything else is NOT READY", flags=0)
        self.assertSentence(rules, [r"(?i)blocking gap", r"(?i)\b(never|not)\b", r"\bREADY\b"],
                            "an open blocking gap is never READY", flags=0)

    def test_PLAN_004_S4_r1_no_blocking_gap_guards_every_automatic_context_approval(self):
        para = self.automatic_mode()
        self.assertSentence(para, [r"(?i)context", r"(?i)\bno blocking gap"], "the context guard names no blocking gap")
        for rel, body in ((PROJECT_NEW, para), (PROJECT_ADOPT, text(PROJECT_ADOPT))):
            with self.subTest(file=rel):
                self.assertNotRegex(body, r"READY WITH GAPS`?\s+with\s+no\s+blocking\s+gap",
                                    "'no blocking gap' binds READY too, not only READY WITH GAPS")

    # 2. (breaker M2, reviewer 3) after the fixes the auditor runs exactly once more; the latest verdict counts
    def test_PLAN_004_S3_r1_both_skills_rerun_the_auditor_exactly_once_and_show_the_latest_verdict(self):
        for rel, heading, agent in ((PLAN_INTAKE, r"hand back", "context-auditor"),
                                    (PLAN_BACKLOG, r"^\d+\.\s*Check\b", "backlog-auditor")):
            with self.subTest(file=rel):
                sec = section(text(rel), heading)
                self.assertIn(agent, sec)
                self.assertParagraph(sec, [r"\bfix", r"\bonce more\b|\bexactly once\b|\ba second time\b"],
                                     "after fixing, run the auditor once more")
                self.assertNotRegex(sec, r"(?i)at most once", "the rerun is not optional ('at most once')")
                self.assertRegex(sec, r"(?i)\b(never|not|no)\b[^.]{0,30}\bthird\b", "never a third run")
                self.assertRegex(sec, r"(?i)\b(latest|last|second)\b[^.]{0,30}\bverdict\b"
                                      r"|\bverdict\b[^.]{0,40}\b(latest|last|second) run\b", "show the latest verdict")

    def test_PLAN_004_S4_r1_automatic_mode_acts_on_the_latest_verdict(self):
        para = self.automatic_mode()
        self.assertRegex(para, r"(?i)\b(latest|last)\b[^.]{0,40}\bverdict\b|\bverdict\b[^.]{0,40}\b(latest|last) run\b",
                         "automatic mode acts on the latest verdict")

    # 3. (reviewer B2) no gate approves NOT READY or open findings on a bare yes
    def test_PLAN_004_S3_r1_open_findings_are_accepted_by_name_and_recorded(self):
        new = text(PROJECT_NEW)
        self.assertParagraph(new, [r"NOT READY", r"\baccept", r"\bby name\b", r"\brecord"],
                             "project-new: on NOT READY or open findings the person accepts each finding by name, recorded")
        self.assertRegex(new, r"(?i)bare yes|plain yes|just a yes|a yes alone", "project-new: never on a bare yes")
        places = [(PROJECT_NEW, r"^1\.\s*Intake"), (PROJECT_NEW, r"^2\.\s*Product"), (PROJECT_NEW, r"^5\.\s*Backlog"),
                  (PLAN_BACKLOG, r"^\d+\.\s*Check\b"), (PROJECT_ADOPT, r"backlog")]
        for rel, heading in places:
            with self.subTest(file=rel, gate=heading):
                sec = section(text(rel), heading)
                self.assertTrue(sec.strip(), f"{rel} has the section {heading}")
                self.assertRegex(sec, r"(?i)\bby name\b|bare yes|plain yes",
                                 "the gate does not approve open findings on a bare yes: each is accepted by name")

    # 4. (breaker L3) a user whose only PRD lines are Later needs no journey yet
    def test_PLAN_004_S2_r1_a_user_with_only_later_lines_needs_no_journey(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"journey", r"\busers?\b", r"\bLater\b",
                                    r"\bonly\b[^.]{0,60}\bLater\b|\bLater\b[^.]{0,40}\bonly\b|\ball\b[^.]{0,40}\bLater\b",
                                    r"needs? no journey|no journey yet|not a finding|no finding|need not"],
                             "a product.md user whose only PRD lines are Later needs no journey yet")

    # 5. (breaker L4, reviewer 6) lenses the project gets, a bound on uncomfortable cases, STORY-1's size
    def test_PLAN_004_S1_r1_dimension_checks_use_only_the_projects_lenses(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\blens", r"profile|which lenses"],
                             "only the lenses the project gets (dimensions.md 'Which lenses a project gets')")

    def test_PLAN_004_S1_r1_uncomfortable_cases_have_a_bound(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"uncomfortable", r"dimension", r"scenario",
                                    r"\bat least one\b|\bone or two\b|\bnot every\b|\bnever every\b|\bnot all\b"],
                             "uncomfortable cases judged per declared dimension against the scenarios, with a bound")

    def test_PLAN_004_S1_r1_size_limit_agrees_with_story_1(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertRegex(body, r"(?i)\b12\b[^.]{0,30}scenarios", "more than 12 scenarios, as STORY-1 warns")
        self.assertRegex(body, r"(?i)\b10\b[^.]{0,40}touches|touches[^.]{0,30}\b10\b", "more than 10 touches, as STORY-1")
        self.assertNotRegex(body, r"(?i)about six|~ ?6\b", "not the old 'about six scenarios'")

    # 6. (breaker L5) implied dimensions come from the scenarios and the context, not only touches
    def test_PLAN_004_S1_r1_implied_dimensions_read_scenarios_and_context(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"dimension", r"\bimpl", r"touches", r"scenario", r"\bcontext\b"],
                             "the implied-dimension check reads the scenarios and the context, not only touches")

    # 7. (breaker L6) core journeys defined, verdicts that don't overlap, backlog errors named by rule
    def test_PLAN_004_S1_r1_core_journeys_are_defined(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertRegex(body, r"(?i)core journeys?\b[^.]{0,20}\b(are|is|means)\b[^.]{0,120}(\bmust\b|\bfirst\b)",
                         "the core journeys are defined (all their SC lines must, or the first journey per user)")

    def test_PLAN_004_S1_r1_verdicts_do_not_overlap(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        rules = verdict_rules(body)
        self.assertTrue(rules.strip(), f"{BACKLOG_AUDITOR} defines its verdicts before Output")
        self.assertSentence(rules, [r"\bREADY WITH FIXES\b",
                                    r"(?i)\b(any|every|all)\b[^.]{0,20}\bother\b|\bnone of\b|\bnot (in|on) (that|this|the) list\b"
                                    r"|\boutside\b|\botherwise\b|\bthe rest\b"],
                            "READY WITH FIXES is every finding outside the NOT READY list", flags=0)

    def test_PLAN_004_S1_r1_backlog_errors_are_named_by_rule(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        for rule in ("PRD-1", "STORY-1", "QUAL-1", "JRN-1", "TRACE-1"):
            self.assertIn(rule, body, f"a backlog error is a doctor error under {rule}")
        self.assertIn("backlog/", body, "or a doctor error on a backlog/ file")

    # 8. (reviewer 4) done stories come from the ledger's JSON
    def test_PLAN_004_S1_r1_done_stories_come_from_the_ledger_json(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("ledger.py --json", body)
        for state in ("on-trunk", "in-version", "in-staging", "in-production"):
            self.assertIn(state, body, f"done states include {state}")

    # 9. (reviewer 5) the auditors leave the doctor's shape checks to the doctor
    def test_PLAN_004_S1_r1_auditors_leave_shape_checks_to_the_doctor(self):
        shape = {CONTEXT_AUDITOR: [r"(?i)\bnumber\b[^.;]{0,40}\bdate\b", r"(?i)walks? a Later",
                                   r"(?i)check: ?test|`monitor`"],
                 BACKLOG_AUDITOR: [r"(?i)\bcritical\b[^;]{0,80}\bintegrity\b"]}
        for rel, patterns in shape.items():
            with self.subTest(file=rel):
                _, body = self.agent(rel)
                self.assertSentence(prose(body), [r"(?i)doctor", r"(?i)\bshape\b"], "says the doctor covers the shape")
                for s in sentences(prose(body)):
                    for pat in patterns:
                        if re.search(pat, s):
                            self.assertRegex(s, r"(?i)doctor", f"a shape check the doctor makes is left to it: {s[:120]}")

    # 10. (reviewer 7-9) tighter checks
    def test_PLAN_004_S4_r1_backlog_approval_names_no_ready_with_fixes_after_only(self):
        para = self.automatic_mode()
        hits = [s for s in sentences(para) if re.search(r"(?i)backlog", s) and re.search(r"\bonly\b", s)
                and re.search(r"\bREADY\b(?! WITH)", s)]
        self.assertTrue(hits, "a sentence approves the backlog only on READY")
        self.assertTrue(any("READY WITH FIXES" not in s[s.find("only"):] for s in hits),
                        "no READY WITH FIXES after 'only' in the backlog approval sentence")

    def test_PLAN_004_S3_r1_plan_intake_runs_the_auditor_with_no_condition(self):
        item = numbered_item(section(text(PLAN_INTAKE), r"hand back"), "context-auditor")
        self.assertTrue(item, "a step names the context-auditor")
        before = item[: item.index("context-auditor")]
        self.assertTrue("every time" in item or not re.search(r"(?i)\b(if|when|unless|for a)\b", before),
                        f"no condition before the auditor runs: {item[:160]}")

    def test_PLAN_004_S4_r1_project_adopt_automatic_mode_names_both_clean_verdicts(self):
        self.assertParagraph(text(PROJECT_ADOPT), [r"(?i)automatic", r"\bREADY\b(?! WITH)", r"READY WITH GAPS"],
                             "project-adopt's automatic mode names READY and READY WITH GAPS")
    # Breaker round 2 and the review's second pass (head a6fc3eb)

    def flat(self, rel: str) -> str:
        return re.sub(r"\s+", " ", text(rel))

    # ESC-766: the backlog auditor judges only stories not yet started; plan-backlog never edits started ones
    def test_PLAN_004_S1_r2_backlog_auditor_judges_only_stories_not_yet_started(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertSentence(body, [r"(?i)\bjudge", r"`defined`", r"`ready`"],
                            "it judges only stories the ledger says are defined or ready")
        self.assertParagraph(body, [r"`in-progress`", r"`delivered`", r"\bnote\b|\bthe person\b"],
                             "a finding on a story in progress or delivered goes to the person as a note")

    def test_PLAN_004_S1_r2_plan_backlog_never_edits_a_story_in_progress_or_delivered(self):
        self.assertParagraph(text(PLAN_BACKLOG), [r"`in-progress`", r"`delivered`",
                                                  r"\bnever\b[^.]{0,30}\bedit|\bnot\b[^.]{0,20}\bedit", r"\bnote\b"],
                             "plan-backlog never edits a story in progress or delivered; the finding is a note for the person")

    # ESC-767: the run count is per round; a change the person asks for or a resume starts a new round
    def test_PLAN_004_S3_r2_a_round_starts_at_the_draft_a_requested_change_and_a_resume(self):
        for rel in (PROJECT_NEW, PLAN_BACKLOG, PLAN_INTAKE):
            with self.subTest(file=rel):
                self.assertParagraph(text(rel), [r"\brounds?\b", r"\bdraft", r"\bchange", r"\bresum"],
                                     "the auditor's run count is per round: the draft, a change the person asks for, a resume")

    def test_PLAN_004_S3_r2_after_a_requested_change_the_auditor_runs_again_and_the_person_is_asked_again(self):
        for rel in (PROJECT_NEW, PLAN_BACKLOG):
            with self.subTest(file=rel):
                self.assertParagraph(text(rel), [r"what to change|asks? for a change|a change the person",
                                                 r"\bonce more\b|\bagain\b|\b(new|fresh) round\b",
                                                 r"\bverdict\b", r"\bask\w*\b[^.]{0,20}\bagain\b"],
                                     "make the change, run the auditor once more, show that verdict and ask again")

    def test_PLAN_004_S4_r2_on_resume_automatic_mode_runs_the_auditor(self):
        self.assertParagraph(text(PROJECT_NEW), [r"\bresum", r"\bautomatic", r"\bauditor\b",
                                                 r"\b(new|fresh) round\b|\bruns? the (\w+[ -])?auditor\b"],
                             "on resume, automatic mode runs the auditor (a new round), never a verdict it doesn't have")

    # ESC-768: a user with no In line needs no journey; the context auditor and the CHANGELOG agree
    def test_PLAN_004_S2_r2_only_users_with_an_in_line_need_a_journey(self):
        for rel in (CONTEXT_AUDITOR, "CHANGELOG.md"):
            with self.subTest(file=rel):
                self.assertIn("every user with an In line", self.flat(rel), "the rule: every user with an In line")
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(body, [r"journey", r"\bno In line\b|\bwith an In line\b", r"\bLater\b", r"\bOut\b"],
                             "a user whose lines are all Later, all Out, or none needs no journey")

    # ESC-769: project-adopt's intake gate follows its backlog gate's rules
    def test_PLAN_004_S3_r2_project_adopt_intake_gate_takes_no_bare_yes(self):
        sec = section(text(PROJECT_ADOPT), r"^3\.\s*Intake")
        self.assertTrue(sec.strip(), f"{PROJECT_ADOPT} has its '## 3. Intake' section")
        self.assertRegex(sec, r"NOT READY", "the intake gate says what happens on NOT READY")
        self.assertRegex(sec, r"(?i)bare yes", "no bare yes")
        self.assertRegex(sec, r"(?i)\bby name\b", "open findings accepted by name")
        self.assertParagraph(sec, [r"blocking gap", r"\baccept", r"\bexplicit"], "a blocking gap is accepted explicitly")

    # ESC-770: automatic mode approves the backlog only on READY with no blocking gap open
    def test_PLAN_004_S4_r2_backlog_approval_needs_ready_and_no_blocking_gap(self):
        self.assertSentence(self.automatic_mode(), [r"(?i)backlog", r"\bonly\b", r"\bREADY\b(?! WITH)", r"(?i)no blocking gap"],
                            "project-new: the backlog only on READY with no blocking gap open", flags=0)
        self.assertParagraph(text(PLAN_BACKLOG), [r"(?i)automatic", r"\bREADY\b(?! WITH)", r"(?i)no blocking gap"],
                             "plan-backlog states the same automatic rule")

    # Reviewer item 3: the doctor checks a target's number, not its unit
    def test_PLAN_004_S2_r2_the_unit_is_the_auditors_judgement_not_the_doctors(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        for s in sentences(prose(body)):
            if re.search(r"(?i)\bdoctor\b", s):
                self.assertNotRegex(s, r"(?i)\bunits?\b", f"the doctor doesn't check a unit: {s[:160]}")
        self.assertParagraph(body, [r"NFR-|quality target", r"\bunit\b"], "the auditor judges that the number has its unit")
    # Breaker round 3 (head 26b1c42)

    # ESC-771: drafts plan-backlog just wrote are not in the ledger; the auditor judges every story file on disk
    def test_PLAN_004_S1_r3_backlog_auditor_judges_every_story_file_on_disk(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bjudge", r"backlog/stories/", r"\bon disk\b|\bevery story file\b"],
                             "it judges every story file under backlog/stories/ on disk")
        self.assertParagraph(body, [r"past `?ready`?|`in-progress`[^.]{0,80}`delivered`[^.]{0,80}`on-trunk`",
                                    r"\bnote\b"], "a story the ledger lists past ready gets a note, not a judgement")
        self.assertSentence(body, [r"(?i)\bdraft", r"(?i)doesn't list|does not list|not list|isn't listed|not listed|no row",
                                   r"(?i)\bjudged\b|\bjudge\b"],
                            "a story the ledger doesn't list (a draft) is judged (an `unknown` one: see r4)", flags=0)
        self.assertNotRegex(re.sub(r"\s+", " ", body), r"(?i)\bonly\b[^.]{0,60}`defined` or `ready`",
                            "not 'judge only the stories the ledger says are defined or ready': drafts aren't listed")

    def test_PLAN_004_S1_r3_plan_backlog_says_the_auditor_judges_the_drafts_on_disk(self):
        sec = section(text(PLAN_BACKLOG), r"^\d+\.\s*Check\b")
        self.assertParagraph(sec, [r"backlog-auditor", r"\bdrafts?\b", r"backlog/stories/|\bon disk\b"],
                             "where plan-backlog runs the auditor, it says the auditor judges the story files on disk, drafts included")
    # Breaker round 4 (head 9afe7f3)

    # ESC-772: a line no judged story delivers is a finding that counts, even when a past-ready story cites it
    def test_PLAN_004_S1_r4_coverage_findings_count_even_when_only_a_started_story_cites_the_line(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"SC-|In line|journey|metric", r"past `?ready`?|in-progress|delivered",
                                    r"\bnew story\b", r"\bverdict\b|NOT READY"],
                             "a line no judged story delivers counts toward the verdict, even when a past-ready story cites it; the fix is a new story")
        self.assertParagraph(body, [r"\bonly\b", r"\bown\b", r"\bnotes?\b"],
                             "only findings about a past-ready story's own content are notes")

    # ESC-773: implied dimensions are judged from the scenarios even before the profile grants the lens
    def test_PLAN_004_S1_r4_a_story_introducing_a_lens_declares_it_before_the_profile_has_it(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bfirst (table|screen)\b", r"`data`|`ui`|`ux`", r"\bprofile\b|\btrait\b|\blens",
                                    r"\bintroduc"],
                             "the first table needs `data` and the first screen `ui`/`ux` even when the profile lacks the lens; "
                             "'only the lenses the project gets' is for lenses no story introduces")

    # ESC-774: the auditor completes the ledger's history first; a story still unknown gets a note
    def test_PLAN_004_S1_r4_the_auditor_completes_the_ledger_history_first(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("ledger.py history --ensure", body, "a shallow clone must not read every story as unknown")
        self.assertLess(body.find("history --ensure"), body.find("ledger.py --json"),
                        "history --ensure runs before the states are read")
        self.assertParagraph(body, [r"`unknown`", r"\bnote\b", r"\b(never|not|no)\b[^.]{0,20}\bfix",
                                    r"\bverdict\b|\bblock"],
                             "a story still unknown gets a note, never a fix, and doesn't block the verdict")

    # ESC-775: a backlog error is any doctor ERROR naming a story id or a backlog/ path, or one of the rules
    def test_PLAN_004_S1_r4_a_backlog_error_is_any_doctor_error_on_a_story_or_backlog_path(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"backlog error", r"\bstory id\b|names? a story", r"backlog/", r"wave clash",
                                    r"dimension", r"scenario id"],
                             "a backlog error: any doctor ERROR naming a story id or a backlog/ path (wave clashes, "
                             "missing dimensions, missing scenario ids)")

    # ESC-776: a stop on a non-clean verdict is recorded; a resume after it waits for the person
    def test_PLAN_004_S4_r4_automatic_mode_records_its_stop_and_waits_on_resume(self):
        body = text(PROJECT_NEW)
        self.assertParagraph(body, [r"\bautomatic", r"\bstops?\b", r"\brecords?\b", r"state\.toml", r"\bcomment\b"],
                             "automatic mode records its stop in a comment on the gate's line in state.toml")
        self.assertParagraph(body, [r"\bresum", r"\bstop", r"\bwaits?\b", r"\bnever\b[^.]{0,60}\b(re-?runs?|runs?|approves?)\b"],
                             "on a resume after a recorded stop it waits for the person and never reruns to approve itself")

    # ESC-777: feature mode audits a PRD that isn't approved yet before asking the person to approve it
    def test_PLAN_004_S3_r4_feature_mode_audits_an_unapproved_prd_before_asking(self):
        sec = section(text(PLAN_INTAKE), r"feature mode")
        para = next((p for p in paragraphs(sec) if re.search(r"\bdraft\b", p)), "")
        self.assertTrue(para, "feature mode says what happens to a draft PRD")
        self.assertIn("context-auditor", para, "a draft, unapproved or adopted PRD gets the context auditor")
        ask = re.search(r"(?i)\btheir yes\b|\bask\w*\b[^.]{0,30}\bapprov", para)
        self.assertTrue(ask, "the paragraph asks the person to approve the PRD")
        self.assertLess(para.index("context-auditor"), ask.start(), "the audit runs before the person is asked")
    # Breaker round 5 (head 875d3ad)

    # ESC-778: a doctor backlog error on a story past ready counts; plan-backlog shows the ways out, never edits it
    def test_PLAN_004_S1_r5_a_doctor_error_on_a_started_story_counts_toward_the_verdict(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"doctor|backlog error", r"past `?ready|in-progress", r"\b(never|not) a note\b",
                                    r"NOT READY|counts? toward the verdict"],
                             "a doctor backlog error on a story past ready counts toward the verdict, not a note")

    def test_PLAN_004_S3_r5_plan_backlog_shows_the_ways_out_of_an_error_on_a_started_story(self):
        self.assertParagraph(text(PLAN_BACKLOG), [r"backlog error|doctor", r"past `?ready|in-progress",
                                                  r"\bnever\b[^.]{0,30}\bedit|\bnot\b[^.]{0,20}\bedit",
                                                  r"feature mode", r"\bstops?\b|re-?scopes?"],
                             "plan-backlog never edits the started story: it shows the error and the ways out "
                             "(the line back through feature mode, or the person stops or re-scopes the story)")

    # ESC-779: project-adopt's automatic mode records a stop and waits on resume; plan-backlog respects it
    def test_PLAN_004_S4_r5_project_adopt_records_a_stop_and_waits_on_resume(self):
        body = text(PROJECT_ADOPT)
        self.assertParagraph(body, [r"\bautomatic", r"\bstops?\b", r"\brecords?\b"],
                             "project-adopt's automatic mode records its stop on a non-clean verdict")
        self.assertParagraph(body, [r"\bresum", r"\bstop", r"\bwaits?\b"],
                             "on a resume after a recorded stop project-adopt waits for the person")

    def test_PLAN_004_S4_r5_plan_backlog_resume_respects_a_recorded_stop(self):
        self.assertParagraph(text(PLAN_BACKLOG), [r"\bresum", r"\brecorded stop\b|\bstop\b[^.]{0,40}\brecorded\b",
                                                  r"\bwaits?\b"],
                             "plan-backlog's resume rule respects a recorded stop: it waits for the person")

    # ESC-780: feature mode takes no bare yes on NOT READY, for the draft PRD and for the amendment
    def test_PLAN_004_S3_r5_feature_mode_takes_no_bare_yes(self):
        sec = section(text(PLAN_INTAKE), r"feature mode")
        self.assertRegex(sec, r"NOT READY", "feature mode says what happens on NOT READY")
        self.assertRegex(sec, r"(?i)bare yes", "no bare yes")
        self.assertRegex(sec, r"(?i)\bby name\b", "open findings accepted by name")
        draft = next((p for p in paragraphs(sec) if re.search(r"\bdraft\b", p)), "")
        amendment = numbered_item(sec, "amendment to the person")
        for name, part in (("the draft PRD's approval", draft), ("the amendment's approval", amendment)):
            with self.subTest(gate=name):
                self.assertTrue(part, f"feature mode has a step for {name}")
                self.assertRegex(part, r"(?i)bare yes|\bby name\b|NOT READY", f"{name}: no bare yes on NOT READY")

    # ESC-781: pushed branches are fetched before the ledger, so a story in progress on origin reads in-progress
    def test_PLAN_004_S1_r5_the_auditor_fetches_pushed_branches_before_the_ledger(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        fetch = "git fetch origin '+refs/heads/*:refs/remotes/origin/*'"
        self.assertIn(fetch, body, "a shallow or single-branch clone sees the pushed branches")
        self.assertLess(body.find(fetch), body.find("ledger.py --json"), "the fetch runs before the states are read")
        self.assertParagraph(body, [r"shallow|single-branch", r"`?in-progress`?"],
                             "so a story in progress on origin reads in-progress")

    # ESC-782: a story that introduces anything build-story adds a trait for declares those dimensions
    def test_PLAN_004_S1_r5_the_introduces_a_lens_rule_is_general(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertSentence(body, [r"(?i)\bfirst\b|\bnew app\b", r"`api`", r"`contract`", r"`auth`"],
                            "the first API app declares api, contract and auth", flags=0)
        self.assertParagraph(body, [r"introduc", r"\btraits?\b", r"build-story|dimensions\.md",
                                    r"\bexamples?\b|\bnot the (whole |full |only )?list\b|\bany(thing)?\b[^.]{0,60}\btrait"],
                             "the rule covers anything build-story adds a trait for; the cases named are examples")
    # Breaker round 6 (head 11125cc)

    def changelog_entry(self, story: str) -> str:
        """The CHANGELOG bullet whose bold title cites `story`, up to the next bullet."""
        m = re.search(rf"(?ms)^- \*\*[^\n]*\({re.escape(story)}\)\.\*\*.*?(?=^- \*\*|^## |\Z)", text("CHANGELOG.md"))
        self.assertTrue(m, f"CHANGELOG.md has an entry for {story}")
        return m.group(0)

    # ESC-783: a story past ready is never dropped when its line moves to Later or Out
    def test_PLAN_004_S3_r6_a_started_story_is_never_dropped(self):
        body = text(PLAN_BACKLOG)
        self.assertSentence(body, [r"\bdrop", r"`?ready`?", r"\bnever\b[^.]{0,60}\b(dropped|deleted|edited)\b"],
                            "the drop rule is for stories not past ready; a story past ready is never dropped, deleted or edited")
        self.assertParagraph(body, [r"\bdrop", r"past `?ready", r"NOT READY|PRD-1"],
                             "its PRD-1 error stays and makes the verdict NOT READY")

    # ESC-784: a started story's file on disk must match its committed copy
    def test_PLAN_004_S1_r6_the_auditor_checks_started_stories_match_their_committed_copy(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("git diff --quiet", body, "the file on disk is compared with the committed copy")
        self.assertParagraph(body, [r"git diff", r"past `?ready", r"\bmissing\b|\bdelet", r"NOT READY"],
                             "a changed or missing file of a story past ready makes the verdict NOT READY")

    # ESC-785: plan-backlog run on its own records its automatic stop; the CHANGELOG and design.md agree
    def test_PLAN_004_S4_r6_plan_backlog_records_its_automatic_stop(self):
        self.assertParagraph(text(PLAN_BACKLOG), [r"\bautomatic", r"\bstops?\b", r"\brecords?\b", r"state\.toml"],
                             "plan-backlog in automatic mode records its stop in .keelokit/state.toml")
        for rel, body in (("CHANGELOG.md", self.changelog_entry("PLAN-004")), ("docs/design.md", text("docs/design.md"))):
            with self.subTest(file=rel):
                self.assertSentence(body, [r"plan-backlog", r"\bstop", r"\brecord"],
                                    "plan-backlog is named with the recorded stop")

    # ESC-786: with no origin the auditor skips history and fetch, reads local branches and says so
    def test_PLAN_004_S1_r6_no_origin_skips_the_fetch_and_reads_local_branches(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("git remote get-url origin", body)
        self.assertLess(body.find("git remote get-url origin"), body.find("git fetch origin"),
                        "the origin check comes before the fetch")
        self.assertSentence(body, [r"(?i)\bno `?origin`?", r"(?i)\bskips?\b|\blocal\b"],
                            "with no origin it skips the history and fetch steps and reads the local branches", flags=0)
        self.assertParagraph(body, [r"(?i)\bno `?origin`?", r"\bverdict\b"], "and says so in its verdict")
    # Breaker round 7 (head ed0c05f)

    # ESC-787: a started story's file is compared with the round's base, never with a branch
    def test_PLAN_004_S1_r7_started_stories_are_compared_with_the_rounds_base(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("git rev-parse HEAD", body, "the round's base is the planner checkout's commit")
        self.assertRegex(body, r"git diff --quiet <base>", "the file on disk is compared with the base")
        self.assertParagraph(body, [r"rev-parse HEAD", r"\bbase\b", r"\bround\b"],
                             "the base is recorded at the start of the round")
        self.assertSentence(body, [r"(?i)\bbranch", r"(?i)\b(never|not)\b[^.]{0,40}\bcompar|\bcompar\w*\b[^.]{0,40}\b(never|not)\b"],
                            "the story's branch copy is never compared", flags=0)
        self.assertNotRegex(body, r"git diff --quiet <ref>", "not the round-6 rule (trunk or the story's branch)")

    # ESC-788: a failed fetch makes the ledger's read partial; automatic mode stops on it
    def test_PLAN_004_S1_r7_a_failed_fetch_makes_the_read_partial(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bfetch", r"\bfail", r"\bpartial\b", r"\bverdict\b", r"`?ready`?"],
                             "a failed fetch: the verdict says the read is partial (stories on pushed branches may read ready)")

    def test_PLAN_004_S4_r7_automatic_mode_stops_on_a_failed_fetch(self):
        hits = [rel for rel in (BACKLOG_AUDITOR, PLAN_BACKLOG, PROJECT_NEW, PROJECT_ADOPT)
                if any(all(re.search(pat, p, re.I) for pat in (r"\bfetch", r"\bfail", r"\bautomatic", r"\bstops?\b"))
                       for p in paragraphs(text(rel)))]
        self.assertTrue(hits, "the auditor or a skill says automatic mode stops for the person on a failed fetch")

    # ESC-789: a recorded stop stays open until the person approves; approving removes it
    def test_PLAN_004_S4_r7_approving_after_a_stop_removes_it_and_automatic_mode_waits_on_an_open_one(self):
        body = text(PLAN_BACKLOG)
        self.assertParagraph(body, [r"\bstop", r"\b(removes?|deletes?)\b", r"\bapprov", r"\bperson\b", r"backlog = "],
                             "when the person approves after a stop, write the new backlog date and remove the stop's comment")
        self.assertParagraph(body, [r"\bautomatic", r"\bopen\b[^.]{0,20}\bstop|\bstop\b[^.]{0,40}\bopen\b", r"\bwaits?\b"],
                             "with an open stop comment, automatic mode waits for the person")
    # Breaker round 8 (head daff695)

    # ESC-790: history --ensure can stop at its cap; only `ledger.py history` after the fetch says complete
    def test_PLAN_004_S1_r8_a_capped_history_makes_the_read_partial(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"history --ensure", r"\bcap\b|\bcut\b|other than [`\"]?completed|anything but [`\"]?completed",
                                    r"\bpartial\b"],
                             "any history --ensure result other than completed makes the read partial")

    def test_PLAN_004_S1_r8_the_history_is_checked_again_after_the_fetch(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        fetch = body.find("git fetch origin")
        self.assertGreaterEqual(fetch, 0, "the auditor fetches origin")
        after = re.search(r"ledger\.py history(?! --ensure)", body[fetch:])
        self.assertTrue(after, "`ledger.py history` runs again after the fetch")
        self.assertParagraph(body, [r"ledger\.py history(?! --ensure)", r"\bcomplete\b", r"\bpartial\b"],
                             "anything but complete from `ledger.py history` is partial")
        self.assertSentence(body, [r"--json", r"\bhistory\b",
                                   r"(?i)\b(not|never|don't)\b[^.]{0,30}\btrust|\bwhatever\b|\bon its own\b"],
                            "--json's history field is not trusted on its own", flags=0)

    # ESC-791: feature mode commits the amendment and its stories only once the order is approved
    def test_PLAN_004_S4_r8_feature_mode_commits_only_after_the_order_is_approved(self):
        sec = section(text(PLAN_INTAKE), r"feature mode")
        self.assertParagraph(sec, [r"\bcommit", r"\bapprov", r"\bstop", r"\buncommitted\b|\bnot committed\b"],
                             "while a stop is open the amendment and its stories stay on disk, uncommitted")

    # ESC-792: a checkout behind origin is not deleted started work
    def test_PLAN_004_S1_r8_plan_backlog_fast_forwards_before_recording_the_base(self):
        body = text(PLAN_BACKLOG)
        self.assertIn("git pull --ff-only", body, "plan-backlog fast-forwards the trunk when origin is reachable")
        self.assertLess(body.find("git pull --ff-only"), body.find("git rev-parse HEAD"),
                        "the fast-forward comes before the round's base is recorded")
        self.assertParagraph(body, [r"git pull --ff-only", r"\bcan't\b|\bcannot\b|\bfails?\b", r"\bstops?\b"],
                             "if it can't fast-forward, it stops for the person")

    def test_PLAN_004_S1_r8_a_story_missing_but_not_in_the_base_means_behind_origin(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertIn("git cat-file -e", body, "a missing file counts as deleted only if it was in the base")
        self.assertParagraph(body, [r"git cat-file -e", r"\bbehind\b", r"\bpull", r"NOT READY"],
                             "otherwise the checkout is behind origin and must be pulled: NOT READY with that cause")
        self.assertSentence(body, [r"(?i)\bbehind\b", r"(?i)\b(never|not)\b[^.]{0,40}\bdelet"],
                            "a checkout behind origin is never called a deletion", flags=0)
    # Breaker round 9 (head 67a1f40)

    # ESC-793: the output says READ: complete or partial; automatic mode stops on any partial read
    def test_PLAN_004_S1_r9_the_output_block_has_a_read_line(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        block = output_block(body)
        self.assertRegex(block, r"READ: +complete", "the output has `READ: complete`")
        self.assertRegex(block, r"READ: +[^\n]*\bpartial\b", "or `READ: partial — <reason>`")

    def test_PLAN_004_S4_r9_automatic_mode_stops_on_any_partial_read(self):
        for rel in (PROJECT_NEW, PLAN_BACKLOG):
            with self.subTest(file=rel):
                self.assertParagraph(text(rel), [r"\bautomatic", r"READ: partial|partial read", r"\bstops?\b"],
                                     "automatic mode stops on any `READ: partial`, not only a failed fetch")
        for rel, body in (("docs/design.md", text("docs/design.md")), ("CHANGELOG.md", self.changelog_entry("PLAN-004"))):
            with self.subTest(file=rel):
                self.assertRegex(body, r"READ: partial", f"{rel} names the `READ: partial` line")

    # ESC-794: the context auditor answers READY only when every UNANSWERABLE line is none
    def test_PLAN_004_S2_r9_ready_needs_every_unanswerable_line_to_be_none(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertParagraph(prose(body), [r"UNANSWERABLE", r"\bREADY\b", r"\bnone\b", r"\bgap"],
                             "READY only when every reader's UNANSWERABLE line is none; any other question is a gap")
        self.assertSentence(prose(body), [r"(?i)unanswerable", r"READY WITH GAPS", r"(?i)\bnever\b[^.]{0,20}\bREADY\b"],
                            "a non-essential unanswerable question gives READY WITH GAPS, never READY", flags=0)

    # ESC-795: approving the backlog after a stop in feature mode commits the amendment with its stories
    def test_PLAN_004_S4_r9_approval_after_a_stop_commits_the_amendment(self):
        self.assertParagraph(text(PLAN_BACKLOG), [r"\bapprov", r"\bstop", r"\bcommits?\b", r"\bamendment\b|\bfeature\b"],
                             "the approval after a stop commits the amendment and its stories, with the new date")

    # ESC-796: with no PRD the auditor skips the coverage checks and says so
    def test_PLAN_004_S1_r9_no_prd_skips_coverage(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertSentence(body, [r"(?i)\bno (PRD|`?docs/prd\.md`?)\b", r"(?i)\bskips?\b|\bnot judged\b", r"(?i)\bcoverage\b"],
                            "with no docs/prd.md it skips the checks that need the PRD: no PRD, coverage not judged", flags=0)
    # Breaker round 10 (head 5aab4c1)

    # ESC-797: project-adopt stops on a partial read; plan-backlog's rule covers every automatic run
    def test_PLAN_004_S4_r10_project_adopt_stops_on_a_partial_read(self):
        self.assertParagraph(text(PROJECT_ADOPT), [r"\bautomatic", r"READ: partial|partial read", r"\bstops?\b"],
                             "project-adopt's automatic mode stops on `READ: partial`, as project-new and plan-backlog do")

    def test_PLAN_004_S4_r10_plan_backlog_partial_read_covers_every_automatic_run(self):
        paras = [p for p in paragraphs(text(PLAN_BACKLOG)) if "READ: partial" in p]
        self.assertTrue(paras, "plan-backlog names `READ: partial`")
        for p in paras:
            self.assertNotRegex(p, r"(?i)\bon its own\b",
                                "the partial-read stop covers every automatic run, not only a run on its own")

    # ESC-798: no output from history --ensure, or `history completed`, means complete
    def test_PLAN_004_S1_r10_no_output_from_ensure_means_complete(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertSentence(body, [r"(?i)\bno output\b|\bprints nothing\b", r"(?i)\bcomplete\b",
                                   r"--ensure|history completed"],
                            "no output from history --ensure, or `history completed`, means the history is complete", flags=0)

    # ESC-799: a resume after a recorded stop starts a new round: the auditor runs again before the person is asked
    def test_PLAN_004_S4_r10_a_resume_after_a_stop_reruns_the_auditor_before_asking(self):
        for rel in (PLAN_BACKLOG, PROJECT_NEW):
            with self.subTest(file=rel):
                body = text(rel)
                self.assertSentence(body, [r"(?i)\bresum", r"(?i)\bstop", r"(?i)\bagain\b|\bre-?run|\bnew round\b|\bnew base\b",
                                           r"(?i)\bperson\b|\bfresh verdict\b"],
                                    "a resume after a recorded stop runs the auditor again before the person is asked", flags=0)
                self.assertParagraph(body, [r"\bresum", r"\bstop", r"\bauditor\b", r"\bagain\b|\bre-?run", r"\bperson\b"],
                                     "the person approves on the fresh verdict")
                self.assertNotRegex(body, r"(?i)waits? for the person instead|instead of re-?running|\bnever re-?runs\b",
                                    "no longer 'wait instead of rerunning'")

    # ESC-614: with no PRD the planner reader is skipped
    def test_PLAN_004_S2_r10_the_planner_is_skipped_with_no_prd(self):
        _, body = self.agent(CONTEXT_AUDITOR)
        self.assertSentence(body, [r"(?i)\bplanner\b", r"(?i)\bno PRD\b|\bno `?docs/prd\.md`?", r"(?i)\bskipped\b"],
                            "with no PRD the planner reader is skipped: 'planner: skipped, no PRD yet'", flags=0)
    # Breaker round 11 (head 23c9d22)

    # ESC-616: on READ: partial the verdict is never READY, unknown-state warnings are findings, the base diff covers unknown
    def test_PLAN_004_S1_r11_a_partial_read_is_never_ready(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bpartial\b", r"\bnever\b[^.]{0,20}`?READY`?(?! WITH)|READY WITH FIXES",
                                    r"`?unknown`?", r"\bwarnings?\b", r"\bfindings?\b"],
                             "on READ: partial the verdict is never READY, and each 'done state unknown' warning is a finding")
        self.assertParagraph(body, [r"git diff --quiet <base>", r"`unknown`"],
                             "the base diff also covers every story that reads unknown")
    # Breaker round 12 (head 82201e5)

    # ESC-664: a partial read is itself a finding accepted by name; each backlog gate shows the READ line
    def test_PLAN_004_S1_r12_a_partial_read_is_a_finding_and_every_gate_shows_it(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertParagraph(body, [r"\bpartial\b", r"\bis itself a finding\b|\bthe read is a finding\b", r"\bby name\b"],
                             "on a partial read the read is itself a finding, with its reason, accepted by name")
        for rel, heading in ((PLAN_BACKLOG, r"^\d+\.\s*Check\b"), (PROJECT_NEW, r"^5\.\s*Backlog"), (PROJECT_ADOPT, r"backlog")):
            with self.subTest(file=rel):
                sec = section(text(rel), heading)
                self.assertTrue(sec.strip(), f"{rel} has the section {heading}")
                self.assertSentence(sec, [r"(?i)\bshow", r"`READ:|\bREAD line\b"],
                                    "the gate that shows the backlog auditor's verdict shows its `READ:` line too", flags=0)
    # Breaker round 13 (head 5518097)

    # ESC-666: `ledger.py history` runs on every path, no origin included; anything but silence is partial
    def test_PLAN_004_S1_r13_ledger_history_runs_on_every_path(self):
        _, body = self.agent(BACKLOG_AUDITOR)
        self.assertSentence(body, [r"ledger\.py history(?! --ensure)", r"(?i)\balways\b|\bevery path\b|\beven with no `?origin`?",
                                   r"(?i)\bpartial\b"],
                            "`ledger.py history` always runs as the last read step, no origin included; "
                            "anything but exit 0 with no output is READ: partial", flags=0)


if __name__ == "__main__":
    unittest.main()
