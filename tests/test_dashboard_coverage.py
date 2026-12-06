"""PLAN-006: the dashboard shows what serves each PRD line, journey and metric, and what nothing serves.

The PRD format is PLAN-001's: SC-nnn scope lines under In / Later / Out (in English or Spanish), an In
line's priority right after its id, JRN-nnn journeys, MET-nnn metric rows, and `serves = [...]` in a
story's front matter. The tests expect:
- `coverage(prd, stories)` in dashboard.py: one row per SC, JRN and MET id of the PRD, a dict with
  "id", "kind" ("SC" | "JRN" | "MET"), "text", "bucket" ("in" | "later" | "out"; empty for JRN and MET),
  "priority" ("must" | "should" | "could"; empty otherwise), "stories" (a list of {"id", "status"} for
  each story whose serves names the id; an upkeep story serves nothing, as for the doctor) and "uncovered"
  (True for an In line, a journey or a metric no story serves). `stories` are the collected story dicts
  ("id", "status", "serves", "upkeep").
- collect() keeps each story's "serves" and puts coverage(...) at state "coverage" (so --json shows it),
  and counts Later lines at state counts "later".
- The backlog stage renders the rows as a table with a <caption> (T "cov_caption"), header cells
  (T "cov_cols"), the id as a row header, each row's bucket (T "cov_buckets"[bucket]) or kind
  (T "cov_kinds"["JRN" | "MET"]), each serving story linked as #story-<id>, a muted "—" where a Later or
  Out line has none and, on an uncovered row, the text T "cov_uncovered"; the product stage's summary
  formats T "sum_product" with {later}, in the table's bucket words.
Run: python3 -m unittest tests.test_dashboard_coverage -q
"""
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dashboard as dash  # a module, not its TestCase classes, so they don't run twice here

DOCTOR = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/doctor.py"
PRD_RULE = """\
[[rule]]
id = "PRD-1"
level = "MUST"
rule = "r"
why = "w"
enforced_by = ["script:.keelokit/bin/doctor.py"]
when = "docs/prd.md"
"""

STORY = """\
+++
id = "{id}"
epic = "SHOP"
title = "t {id}"
wave = {wave}
depends_on = [{deps}]
touches = ["apps/api/src/{id}/"]
dimensions = ["api"]
{serves}
+++
## Acceptance criteria
Scenario: [S1] something
"""

PRD = """\
# Shop — PRD

## Success metrics
| Id | Metric | Target | By | How it is measured |
|---|---|---|---|---|
| MET-001 | Bookings made through the app | 30 a week | 2027-03-31 | one event per booking, weekly query |
| MET-002 | Reminders opened | 50 % | 2027-03-31 | one event per opened reminder |

## Key journeys
- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm (SC-001, SC-002)
- [JRN-002] Owner: see the day's bookings — open the app → read the list (SC-003)

## Scope
**In (MVP):**
- [SC-001] (must) Book a slot — for the client
- [SC-002] (should) Reminder the day before — for the client
- [SC-003] (could) Day list — for the owner

**Later:**
- [SC-010] Online payment — after the first 100 bookings

**Out (explicitly):**
- [SC-020] Several branches — one shop only
"""

ALL_IDS = {"SC-001", "SC-002", "SC-003", "SC-010", "SC-020", "JRN-001", "JRN-002", "MET-001", "MET-002"}

# A PRD written before the ids and the Later bucket (the template up to 0.17).
OLD_PRD = """\
# Shop — PRD

## Success metrics
| Metric | Target |
|---|---|
| Orders | 10 |

## Scope
**In (MVP):**
- Checkout
- Cart

**Out (explicitly):**
- Gift cards
"""


# The same PRD in shapes the doctor's reader accepts since PLAN-001's breaker rounds and the first reading did not:
# a `## KPIs` table known by its header, `## User flows`, a Scope section renamed, bucket labels as headings and as a
# bold line with a note, a `**[SC-003]**` line, a note line and a change row that cite ids without defining them.
NEW_PRD = """\
# Shop — PRD

## KPIs
| Id | KPI | Goal | Deadline | How |
|---|---|---|---|---|
| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |
| MET-002 | Reminders opened | 50 % | 2030-03-31 | one event per opened reminder |

## Risks
- [JRN-001] breaks if the SMS provider is down

## User flows
- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm (SC-001, SC-002)
- [JRN-002] Owner: see the day's bookings — open the app → read the list (SC-003)

## Changes since v1
- [SC-002] moved here from Later after the pilot

## What we build
### In scope (MVP)
- [SC-001] (must) Book a slot — for the client
- [SC-002] (should) Reminder the day before — for the client

Note: [SC-002] needs SMS credits before launch.

- **[SC-003]** (could) Day list — for the owner

**Later — after the first 100 bookings:**
- [SC-010] Online payment

### Out of scope
- [SC-020] Several branches — one shop only

## Changes
| Date | Change | Why | Approved by |
|---|---|---|---|
| 2030-01-10 | Moved [SC-010] from In to Later | payments provider not ready | Ana |
"""

BUCKETS = {"SC-001": "in", "SC-002": "in", "SC-003": "in", "SC-010": "later", "SC-020": "out"}
# What the page shows for each id of NEW_PRD: its definition's text, never a line that only cites it.
NEW_TEXTS = {
    "SC-001": "Book a slot — for the client",
    "SC-002": "Reminder the day before — for the client",
    "SC-003": "Day list — for the owner",
    "SC-010": "Online payment",
    "SC-020": "Several branches — one shop only",
    "JRN-001": "Client: book a slot from the phone — open the link → pick a slot → confirm (SC-001, SC-002)",
    "JRN-002": "Owner: see the day's bookings — open the app → read the list (SC-003)",
    "MET-001": "Bookings made through the app",
    "MET-002": "Reminders opened",
}


class CoverageProject(unittest.TestCase):
    """A temp project with docs/prd.md and stories, as tests/test_dashboard.py builds them."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        dash.sh(self.root, "git", "init", "-q", "-b", "main")
        dash.sh(self.root, "git", "config", "user.email", "t@example.com")
        dash.sh(self.root, "git", "config", "user.name", "T")
        dash.with_ledger(self.root)
        self.d = dash.load_dashboard()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def gates(self, lang: str = "en") -> None:
        names = ("intake", "product", "stack", "skeleton", "backlog")
        lines = ["[gates]", *(f'{n} = "2026-09-20"' for n in names), "", "[dashboard]", f'lang = "{lang}"']
        self.write(".keelokit/state.toml", "\n".join(lines) + "\n")

    def story(self, sid: str, wave: int, serves: str | None, deps: str = "") -> None:
        line = f"serves = {serves}" if serves is not None else ""
        self.write(f"backlog/stories/{sid}-x.md", STORY.format(id=sid, wave=wave, deps=deps, serves=line))

    def commit(self, message: str) -> None:
        dash.sh(self.root, "git", "add", "-A")
        dash.sh(self.root, "git", "commit", "-qm", message, "--allow-empty")

    def project(self, lang: str = "en", prd: str = PRD) -> None:
        """SHOP-001 done (SC-001, JRN-001, MET-001); SHOP-004 ready (SC-001); SHOP-002 ready (SC-002,
        JRN-001); SHOP-003 blocked by SHOP-004 (MET-002). Nothing serves SC-003 (In, could) or JRN-002;
        nothing serves SC-010 (Later) or SC-020 (Out), as it should be."""
        self.gates(lang)
        self.write("docs/prd.md", prd)
        self.story("SHOP-001", 1, '["SC-001", "JRN-001", "MET-001"]')
        self.story("SHOP-004", 1, '["SC-001"]')
        self.story("SHOP-002", 2, '["SC-002", "JRN-001"]', '"SHOP-001"')
        self.story("SHOP-003", 2, '["MET-002"]', '"SHOP-004"')
        self.commit("chore: skeleton")
        self.commit("feat: book a slot\n\nStory: SHOP-001")

    def state(self) -> dict:
        return dash.json.loads(dash.sh(self.root, "python3", str(dash.DASHBOARD), "--root", str(self.root), "--json"))

    def page(self, lang: str) -> str:
        out = dash.sh(self.root, "python3", str(dash.DASHBOARD), "--root", str(self.root), "--report", "--lang", lang).strip()
        self.assertTrue(out, "the report wasn't written")
        html = Path(out).read_text()
        self.assertEqual(dash.dead_links(html), [], "in-page links with nothing to land on")
        self.assertEqual(dash.duplicate_ids(html), [], "ids on more than one element")
        return html


def backlog_stage(html: str) -> str:
    return html.split('id="stage-backlog"', 1)[1].split('<details class="stage ', 1)[0]


def coverage_table(html: str) -> str:
    """The table of the backlog stage that lists the PRD's ids ("" when there is none)."""
    tables = re.findall(r"<table\b.*?</table>", backlog_stage(html), re.S)
    return next((x for x in tables if "SC-001" in x), "")


def row_text(table: str, id_: str) -> str:
    """What a reader sees in the row whose first cell is `id_` (a journey's text names SC ids too)."""
    for row in re.findall(r"<tr\b.*?</tr>", table, re.S):
        words = dash.visible_text(row).split()
        if words and words[0] == id_:
            return " ".join(words)
    return ""


def by_id(rows: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in rows}


class CoverageDataTest(CoverageProject):
    def test_PLAN_006_S1_coverage_lists_every_prd_id_with_the_stories_that_serve_it(self):
        stories = [{"id": "SHOP-001", "status": "done", "serves": ["SC-001", "JRN-001", "MET-001"]},
                   {"id": "SHOP-004", "status": "ready", "serves": ["SC-001"]},
                   {"id": "SHOP-002", "status": "ready", "serves": ["SC-002", "JRN-001"]},
                   {"id": "SHOP-003", "status": "blocked", "serves": ["MET-002"]},
                   {"id": "SHOP-009", "status": "ready", "serves": []}]
        rows = by_id(self.d.coverage(PRD, stories))
        self.assertEqual(set(rows), ALL_IDS)
        kinds = {i: rows[i]["kind"] for i in rows}
        self.assertEqual(kinds, {i: i.split("-")[0] for i in ALL_IDS})
        self.assertEqual({i: rows[i]["bucket"] for i in rows if i.startswith("SC")},
                         {"SC-001": "in", "SC-002": "in", "SC-003": "in", "SC-010": "later", "SC-020": "out"})
        self.assertEqual({i: rows[i]["priority"] for i in ("SC-001", "SC-002", "SC-003")},
                         {"SC-001": "must", "SC-002": "should", "SC-003": "could"})
        for i in ("SC-010", "SC-020", "JRN-001", "MET-001"):
            self.assertFalse(rows[i]["priority"], i)
        for i in ("JRN-001", "JRN-002", "MET-001", "MET-002"):
            self.assertFalse(rows[i]["bucket"], i)
        self.assertIn("Book a slot", rows["SC-001"]["text"])
        self.assertIn("Online payment", rows["SC-010"]["text"])
        self.assertIn("book a slot from the phone", rows["JRN-001"]["text"])
        self.assertIn("Bookings made through the app", rows["MET-001"]["text"])
        served = {i: {x["id"]: x["status"] for x in rows[i]["stories"]} for i in rows}
        self.assertEqual(served["SC-001"], {"SHOP-001": "done", "SHOP-004": "ready"})
        self.assertEqual(served["SC-002"], {"SHOP-002": "ready"})
        self.assertEqual(served["JRN-001"], {"SHOP-001": "done", "SHOP-002": "ready"})
        self.assertEqual(served["MET-002"], {"SHOP-003": "blocked"})
        for i in ("SC-003", "SC-010", "SC-020", "JRN-002"):
            self.assertEqual(served[i], {}, i)

    def test_PLAN_006_S1_an_in_line_or_a_journey_no_story_serves_is_uncovered(self):
        stories = [{"id": "SHOP-001", "status": "done", "serves": ["SC-001", "SC-002", "JRN-001", "MET-001"]},
                   {"id": "SHOP-002", "status": "ready", "serves": "SC-003"}]  # not a list: serves nothing
        rows = by_id(self.d.coverage(PRD, stories))
        self.assertEqual({i for i, r in rows.items() if r["uncovered"]} & {"SC-001", "SC-002", "SC-003", "JRN-001", "JRN-002"},
                         {"SC-003", "JRN-002"})
        # A Later or Out line is not meant to be built now: nothing serving it is not a gap.
        self.assertFalse(rows["SC-010"]["uncovered"])
        self.assertFalse(rows["SC-020"]["uncovered"])

    def test_PLAN_006_S1_the_state_carries_the_coverage_with_the_ledger_s_states(self):
        self.project()
        s = self.state()
        self.assertEqual({x["id"]: x.get("serves") for x in s["stories"]}["SHOP-004"], ["SC-001"])
        rows = by_id(s["coverage"])
        self.assertEqual(set(rows), ALL_IDS)
        served = {i: {x["id"]: x["status"] for x in rows[i]["stories"]} for i in rows}
        self.assertEqual(served["SC-001"], {"SHOP-001": "done", "SHOP-004": "ready"})
        self.assertEqual(served["SC-002"], {"SHOP-002": "ready"})
        self.assertEqual(served["MET-002"], {"SHOP-003": "blocked"})
        self.assertEqual({i for i, r in rows.items() if r["uncovered"]}, {"SC-003", "JRN-002"})

    def test_PLAN_006_S1_spanish_bucket_headings_read_the_same(self):
        for later in ("Más adelante", "Después"):
            with self.subTest(later=later):
                prd = ("# Tienda — PRD\n\n## Alcance\n**Dentro (MVP):**\n- [SC-001] (must) Reservar un turno — para el cliente\n\n"
                       f"**{later}:**\n- [SC-010] Pago online — después de las primeras 100 reservas\n\n"
                       "**Fuera (explícitamente):**\n- [SC-020] Varias sucursales — una sola tienda\n")
                rows = by_id(self.d.coverage(prd, []))
                self.assertEqual({i: r["bucket"] for i, r in rows.items()}, {"SC-001": "in", "SC-010": "later", "SC-020": "out"})
                self.assertEqual(rows["SC-001"]["priority"], "must")
                self.assertTrue(rows["SC-001"]["uncovered"])
                self.assertFalse(rows["SC-010"]["uncovered"])


class CoveragePageTest(CoverageProject):
    def test_PLAN_006_S1_the_backlog_stage_shows_the_coverage_table(self):
        self.project()
        html = self.page("en")
        t = self.d.T["en"]
        table = coverage_table(html)
        self.assertTrue(table, "no table of the PRD's ids in the backlog stage")
        for i in ALL_IDS:
            self.assertTrue(row_text(table, i), f"no row for {i}")
        sc1 = row_text(table, "SC-001")
        self.assertIn("Book a slot", sc1)
        self.assertIn("must", sc1.lower())
        self.assertRegex(sc1, rf"\b{re.escape(t['cov_buckets']['in'])}\b")
        for story in ("SHOP-001", "SHOP-004"):
            self.assertIn(story, sc1)
        self.assertIn(t["story_done"], sc1)
        self.assertIn(t["story_ready"], sc1)
        self.assertIn("should", row_text(table, "SC-002").lower())
        self.assertIn("could", row_text(table, "SC-003").lower())
        self.assertRegex(row_text(table, "SC-010"), rf"\b{re.escape(t['cov_buckets']['later'])}\b")
        self.assertRegex(row_text(table, "SC-020"), rf"\b{re.escape(t['cov_buckets']['out'])}\b")
        jrn1 = row_text(table, "JRN-001")
        self.assertIn("book a slot from the phone", jrn1)
        self.assertTrue({"SHOP-001", "SHOP-002"} <= set(re.findall(r"SHOP-\d{3}", jrn1)), jrn1)
        met1, met2 = row_text(table, "MET-001"), row_text(table, "MET-002")
        self.assertIn("Bookings made through the app", met1)
        self.assertIn("SHOP-001", met1)
        self.assertIn("SHOP-003", met2)
        self.assertIn(t["story_blocked"].split("{")[0].strip(), met2)

    def test_PLAN_006_S1_what_nothing_serves_is_marked_with_text_not_only_colour(self):
        for lang in ("en", "es"):
            with self.subTest(lang=lang):
                self.project(lang)
                label = self.d.T[lang]["cov_uncovered"]
                table = coverage_table(self.page(lang))
                for i in ("SC-003", "JRN-002"):
                    self.assertIn(label, row_text(table, i), f"{i} is served by no story and says nothing")
                for i in ("SC-001", "SC-002", "JRN-001", "SC-010", "SC-020"):
                    self.assertNotIn(label, row_text(table, i), f"{i} is marked uncovered")


class CoverageCountsTest(CoverageProject):
    def test_PLAN_006_S2_the_prd_counts_show_in_later_and_out(self):
        for lang in ("en", "es"):
            with self.subTest(lang=lang):
                self.project(lang)
                s = self.state()
                self.assertEqual({k: s["counts"][k] for k in ("metrics", "in", "later", "out")},
                                 {"metrics": 2, "in": 3, "later": 1, "out": 1})
                t = self.d.T[lang]
                self.assertIn("{later}", t["sum_product"])
                summary = t["sum_product"].format(metrics=self.d.plural(t, "n_metrics", 2), inn=3, later=1, out=1)
                self.assertIn(dash.esc(summary), self.page(lang))

    def test_PLAN_006_S2_spanish_later_headings_are_counted(self):
        for later in ("Más adelante", "Después"):
            with self.subTest(later=later):
                self.gates("es")
                self.write("docs/prd.md", "# Tienda — PRD\n\n## Alcance\n**Dentro (MVP):**\n- [SC-001] (must) Reservar\n"
                                          f"- [SC-002] (could) Avisos\n\n**{later}:**\n- [SC-010] Pago online\n\n"
                                          "**Fuera (explícitamente):**\n- [SC-020] Sucursales\n")
                self.assertEqual({k: self.state()["counts"][k] for k in ("in", "later", "out")}, {"in": 2, "later": 1, "out": 1})

    def test_PLAN_006_S2_a_prd_without_ids_or_later_renders_as_before(self):
        self.gates()
        self.write("docs/prd.md", OLD_PRD)
        self.story("SHOP-001", 1, None)
        self.story("SHOP-002", 2, '"SC-001"', '"SHOP-001"')  # an odd serves never breaks the page
        self.commit("chore: skeleton")
        s = self.state()
        self.assertEqual({k: s["counts"][k] for k in ("metrics", "in", "later", "out")},
                         {"metrics": 1, "in": 2, "later": 0, "out": 1})
        self.assertEqual(s["coverage"], [])
        for lang in ("en", "es"):
            with self.subTest(lang=lang):
                html = self.page(lang)
                t = self.d.T[lang]
                self.assertIn("SHOP-002", backlog_stage(html))
                self.assertNotIn(dash.esc(t["cov_caption"]), html)
                self.assertIn(f'<div class="block"><h3>{dash.esc(t["scope"])}</h3>', html)

    def test_PLAN_006_S2_a_prd_with_ids_and_no_later_bucket_counts_none_later(self):
        prd = PRD.replace("**Later:**\n- [SC-010] Online payment — after the first 100 bookings\n\n", "")
        self.project(prd=prd)
        s = self.state()
        self.assertEqual({k: s["counts"][k] for k in ("in", "later", "out")}, {"in": 3, "later": 0, "out": 1})
        self.assertEqual(set(by_id(s["coverage"])), ALL_IDS - {"SC-010"})
        self.assertTrue(coverage_table(self.page("en")))

    def test_PLAN_006_S2_no_prd_at_all_has_no_coverage_and_renders(self):
        self.gates()
        self.story("SHOP-001", 1, '["SC-001"]')
        self.commit("chore: skeleton")
        self.assertEqual(self.state()["coverage"], [])
        html = self.page("en")
        self.assertNotIn(dash.esc(self.d.T["en"]["cov_caption"]), html)


class CoverageReviewTest(CoverageProject):
    """The reviewer's pass: the summary speaks the table's words, the cells say what they hold, upkeep serves nothing."""

    def test_PLAN_006_S3_the_summary_uses_the_table_s_bucket_words(self):
        for lang in ("en", "es"):
            with self.subTest(lang=lang):
                t = self.d.T[lang]
                summary = t["sum_product"].format(metrics="", inn=3, later=1, out=1).lower()
                for bucket, word in (("in", 3), ("later", 1), ("out", 1)):
                    self.assertRegex(summary, rf"{word} {re.escape(t['cov_buckets'][bucket].lower())}(?: ·|$)", bucket)

    def test_PLAN_006_S3_rows_name_their_kind_link_stories_and_mark_empty_cells(self):
        for lang in ("en", "es"):
            with self.subTest(lang=lang):
                self.project(lang)
                (self.root / "backlog/stories/SHOP-003-x.md").unlink()  # nothing serves MET-002 now
                t = self.d.T[lang]
                self.assertEqual(set(t["cov_kinds"]), {"JRN", "MET"})
                self.assertNotEqual(self.d.T["en"]["cov_kinds"], self.d.T["es"]["cov_kinds"])
                table = coverage_table(self.page(lang))
                self.assertIn(t["cov_kinds"]["JRN"], row_text(table, "JRN-001"))
                self.assertIn(t["cov_kinds"]["MET"], row_text(table, "MET-001"))
                self.assertIn(t["cov_uncovered"], row_text(table, "MET-002"), "an unserved metric says so")
                self.assertNotIn(t["cov_uncovered"], row_text(table, "MET-001"))
                for i in ("SC-010", "SC-020"):
                    self.assertIn("—", row_text(table, i).split(t["cov_buckets"]["later" if i == "SC-010" else "out"])[-1], i)
                self.assertIn('href="#story-SHOP-001"', table)
                self.assertNotIn("#story-wave-", table, "a link to a view's copy switches the saved view")
                for row in re.findall(r"<tr\b.*?</tr>", table.split("</thead>", 1)[1], re.S):
                    self.assertRegex(row, r'^<tr\b[^>]*>\s*<th scope="row"', "the id cell is the row's header")

    def test_PLAN_006_S1_an_upkeep_story_serves_nothing(self):
        self.project()
        self.write("backlog/stories/COR-001-x.md", '+++\nid = "COR-001"\nepic = "COR"\ntitle = "t"\nwave = 0\n'
                   'depends_on = []\ntouches = ["backlog/ledger-corrections.toml"]\ndimensions = ["logic"]\n'
                   'risky = true\nupkeep = "ledger-correction"\nserves = ["SC-003", "JRN-002"]\n+++\nx\n')
        rows = by_id(self.state()["coverage"])
        for i in ("SC-003", "JRN-002"):
            self.assertEqual(rows[i]["stories"], [], i)
            self.assertTrue(rows[i]["uncovered"], i)


class CoverageLabelsTest(CoverageProject):
    KEYS = ("cov_caption", "cov_cols", "cov_buckets", "cov_uncovered")

    def test_PLAN_006_S3_every_new_label_exists_in_english_and_spanish(self):
        en, es = self.d.T["en"], self.d.T["es"]
        for key in self.KEYS:
            with self.subTest(key=key):
                self.assertTrue(key in en and key in es, f"T has no {key!r} in both languages")
        for key in ("cov_caption", "cov_uncovered"):
            self.assertTrue(isinstance(en[key], str) and en[key].strip() and es[key].strip(), key)
            self.assertNotEqual(en[key], es[key], f"{key} isn't translated")
        self.assertGreaterEqual(len(en["cov_cols"]), 4, "id, text, bucket and priority, stories")
        self.assertEqual(len(en["cov_cols"]), len(es["cov_cols"]))
        self.assertTrue(all(isinstance(c, str) and c.strip() for c in [*en["cov_cols"], *es["cov_cols"]]))
        for lang in ("en", "es"):
            self.assertEqual(set(self.d.T[lang]["cov_buckets"]), {"in", "later", "out"}, lang)
        for bucket in ("in", "later", "out"):
            self.assertNotEqual(en["cov_buckets"][bucket], es["cov_buckets"][bucket], f"bucket {bucket} isn't translated")

    def test_PLAN_006_S3_the_table_has_a_caption_and_header_cells_in_the_page_s_language(self):
        for lang, other in (("en", "es"), ("es", "en")):
            with self.subTest(lang=lang):
                self.project(lang)
                t, o = self.d.T[lang], self.d.T[other]
                table = coverage_table(self.page(lang))
                caption = re.search(r"<caption\b[^>]*>(.*?)</caption>", table, re.S)
                self.assertTrue(caption, "the coverage table has no <caption>")
                self.assertIn(t["cov_caption"], dash.visible_text(caption.group(1)))
                head = re.search(r"<thead\b.*?</thead>", table, re.S)
                self.assertTrue(head, "the coverage table has no <thead>")
                cells = [" ".join(dash.visible_text(c).split()) for c in re.findall(r"<th\b[^>]*>(.*?)</th>", head.group(0), re.S)]
                self.assertEqual(cells, list(t["cov_cols"]))
                seen = dash.visible_text(table)
                self.assertIn(t["cov_buckets"]["later"], seen)
                self.assertNotIn(o["cov_uncovered"], seen, f"the {lang} table says {other}'s uncovered label")
                self.assertNotIn(o["cov_caption"], seen)


class CoverageDoctorTest(CoverageProject):
    """The coverage reads the PRD with the project's doctor (read_prd), so the page shows what the doctor checks."""

    def with_doctor(self, source: str | None = None) -> None:
        self.write(".keelokit/bin/doctor.py", DOCTOR.read_text() if source is None else source)
        self.write(".keelokit/harness/rules.toml", PRD_RULE)

    def doctor_unserved(self) -> set[str]:
        """The In lines and journeys the doctor says no story serves (an error, or a warning while a done story has
        no serves)."""
        out = dash.sh(self.root, "python3", ".keelokit/bin/doctor.py")
        for wrong in ("PRD-1 is off", "defined twice", "doesn't define", "under no bucket", "without an id", "malformed"):
            self.assertNotIn(wrong, out, f"the doctor reads the fixture PRD otherwise:\n{out}")
        return set(re.findall(r"\b((?:SC|JRN)-\d{3})\b[^\n]*?is served by no story", out))

    def test_PLAN_006_S1_the_coverage_reads_a_new_format_prd_as_the_doctor_does(self):
        self.with_doctor()
        self.project(prd=NEW_PRD)
        s = self.state()
        rows = by_id(s["coverage"])
        self.assertEqual(set(rows), ALL_IDS)
        self.assertEqual({i: r["bucket"] for i, r in rows.items() if r["kind"] == "SC"}, BUCKETS)
        self.assertEqual({i: rows[i]["priority"] for i in ("SC-001", "SC-002", "SC-003", "SC-010")},
                         {"SC-001": "must", "SC-002": "should", "SC-003": "could", "SC-010": ""})
        self.assertEqual([r["kind"] for r in s["coverage"]], ["SC"] * 5 + ["JRN"] * 2 + ["MET"] * 2)
        # Not the change line or the note citing SC-002, not the risk citing JRN-001; a metric's text is its KPI
        # column, known by its header.
        self.assertEqual({i: r["text"] for i, r in rows.items()}, NEW_TEXTS)
        self.assertEqual({i for i, r in rows.items() if r["uncovered"]}, {"SC-003", "JRN-002"})
        self.assertEqual({k: s["counts"][k] for k in ("metrics", "in", "later", "out")},
                         {"metrics": 2, "in": 3, "later": 1, "out": 1})
        self.assertFalse((self.root / ".keelokit/bin/__pycache__").exists(), "loading the doctor left a __pycache__")
        t = self.d.T["en"]
        table = coverage_table(self.page("en"))
        self.assertIn("could", row_text(table, "SC-003").lower())
        self.assertIn(t["cov_uncovered"], row_text(table, "SC-003"))
        self.assertRegex(row_text(table, "SC-010"), rf"\b{re.escape(t['cov_buckets']['later'])}\b")
        self.assertRegex(row_text(table, "SC-020"), rf"\b{re.escape(t['cov_buckets']['out'])}\b")
        self.assertIn("Bookings made through the app", row_text(table, "MET-001"))

    def test_PLAN_006_S1_the_page_and_the_doctor_agree_on_what_nothing_serves(self):
        self.with_doctor()
        for name, prd in (("template format", PRD), ("new format", NEW_PRD)):
            with self.subTest(name):
                self.project(prd=prd)
                uncovered = {r["id"] for r in self.state()["coverage"] if r["uncovered"]}
                self.assertEqual(uncovered, {"SC-003", "JRN-002"})
                self.assertEqual(self.doctor_unserved(), uncovered)
                self.story("SHOP-005", 3, '["SC-003", "JRN-002"]')
                self.assertEqual({r["id"] for r in self.state()["coverage"] if r["uncovered"]}, set())
                self.assertEqual(self.doctor_unserved(), set())
                (self.root / "backlog/stories/SHOP-005-x.md").unlink()

    def test_PLAN_006_S1_the_template_format_reads_the_same_with_or_without_the_doctor(self):
        self.with_doctor()
        self.write("docs/prd.md", PRD)
        stories = [{"id": "SHOP-001", "status": "done", "serves": ["SC-001", "JRN-001", "MET-001"]},
                   {"id": "SHOP-003", "status": "blocked", "serves": ["MET-002"]}]
        read = self.d.doctor_prd(self.root)
        self.assertIsNotNone(read, "the doctor's read_prd was not loaded")
        self.assertEqual(self.d.coverage(PRD, stories, read), self.d.coverage(PRD, stories))

    def test_PLAN_006_S2_a_project_whose_doctor_has_no_read_prd_reads_as_before(self):
        broken, n = re.subn(r"(?m)^(def read_prd\(.*\) -> dict \| None:\n)", r"\1    raise OSError\n", DOCTOR.read_text(), 1)
        self.assertEqual(n, 1, "fixture: the doctor's read_prd made to fail")
        for name, source in (("an older doctor", "print('doctor')\n"), ("a read_prd that fails", broken),
                             ("one that exits at import", "import sys\nsys.exit(3)\ndef read_prd(): pass\n")):
            with self.subTest(name):
                self.with_doctor(source)
                self.assertIsNone(self.d.doctor_prd(self.root))
                self.project(prd=PRD)
                s = self.state()
                self.assertEqual(set(by_id(s["coverage"])), ALL_IDS)
                self.assertEqual({k: s["counts"][k] for k in ("metrics", "in", "later", "out")},
                                 {"metrics": 2, "in": 3, "later": 1, "out": 1})
                self.assertTrue(coverage_table(self.page("en")))

    def test_PLAN_006_S2_a_prd_without_ids_counts_as_before_with_the_doctor(self):
        self.with_doctor()
        self.gates()
        self.write("docs/prd.md", OLD_PRD)
        self.story("SHOP-001", 1, None)
        self.commit("chore: skeleton")
        s = self.state()
        self.assertEqual(s["coverage"], [])
        self.assertEqual({k: s["counts"][k] for k in ("metrics", "in", "later", "out")},
                         {"metrics": 1, "in": 2, "later": 0, "out": 1})

    def test_PLAN_006_S2_loading_the_doctor_leaves_the_command_line_alone(self):
        self.with_doctor()
        self.write("docs/prd.md", PRD)
        argv = ["dashboard.py", "--root", str(self.root), "--json"]
        saved, dash.sys.argv = dash.sys.argv, list(argv)
        try:
            self.assertIsNotNone(self.d.doctor_prd(self.root))
            self.assertEqual(dash.sys.argv, argv, "the doctor took --root out of the dashboard's sys.argv")
        finally:
            dash.sys.argv = saved


if __name__ == "__main__":
    unittest.main()
