"""PLAN-001: the PRD's lines have ids (SC, JRN, MET) and the doctor checks the link from the PRD to the stories (PRD-1):
the tests from breaker round 11 on. tests/test_doctor_prd.py holds the rest and the fixture; one file outweighed a CI
shard, so it is split along its tests (HARN-042).
Run: python3 -m unittest tests.test_doctor_prd_more -q"""
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The fixture and its base class, which has no tests of its own, so none of them runs twice.
from test_doctor_prd import PRD, PRD_ES, PRD_OLD, REPO, PrdDoctorBase, clean_env, errors_in, warnings_in  # noqa: E402


class PrdDoctorMoreTest(PrdDoctorBase):
    """PrdDoctorTest's tests from breaker round 11 on, on its fixture (PrdDoctorBase)."""

    # ── Round 11 findings (breaker round 11), reproduced ──

    def test_PLAN_001_S3_r11_an_id_named_but_defined_nowhere_is_an_error(self):
        """Breaker round 11 (ESC-849): a note area inside In (`Notes:`, `**Notes:**`, `### Notes`) swallowed a later
        `- [SC-004] (must) Export bookings` line after a blank line, so an unserved In line passed. Every id the PRD
        names must be defined in it: a reference to an SC, JRN or MET id defined nowhere (in a note area, a Changes
        table, a list outside Scope or anywhere else) is an error: SC-004 is named in … but defined nowhere. Since
        ESC-870 only a bracketed reference keeps the error; a bare token defined nowhere is a warning (the open question
        below names [MET-004] for that reason)."""
        self.base()
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        sc4 = "- [SC-004] (must) Export bookings — for the owner\n"
        for note in ("Notes:", "**Notes:**", "### Notes"):
            with self.subTest(f"an In line after {note}"):
                self.prd(old=sc3, new=f"{sc3}\n{note}\n- the reminder needs SMS credits\n\n{sc4}")
                self.error_naming(self.doctor(), "SC-004", "defined nowhere")
        for case, tail, iid in (
            ("a Changes table row", "\n## Changes\n| Date | Change |\n|---|---|\n| 2030-01-10 | [SC-012] moved to Later |\n",
             "SC-012"),
            ("a Risks list item", "\n## Risks\n- [JRN-005] breaks if the SMS provider is down\n", "JRN-005"),
            ("an open question", "\n## Open questions\n- does [MET-004] need a weekly report?\n", "MET-004"),
        ):
            with self.subTest(case):
                self.prd(PRD + tail)
                self.error_naming(self.doctor(), iid, "defined nowhere")
        with self.subTest("guard: a note naming a defined id stays fine"):
            self.prd(old="**Later:**", new="Notes:\n- [SC-010] waits for payments\n\n**Later:**")
            self.healthy(self.doctor())

    def test_PLAN_001_S1_r11_a_current_value_column_is_never_the_target(self):
        """Breaker round 11 (ESC-1047): in `| Id | Métrica | Valor actual | Meta | Fecha | Cómo se mide |` the reader took
        Valor actual as the Target, so `Meta = por definir` passed. A header naming a current value (current, baseline,
        today, actual, hoy, línea base, valor actual) is never the Target column; the Target is the column named target,
        goal, meta, objetivo or objective, case and accents ignored. An English Current value column stays caught."""
        old = ("| Id | Métrica | Meta | Para | Cómo se mide |\n|---|---|---|---|---|\n"
               "| MET-001 | Turnos tomados en la app | 30 por semana | 2030-03-31 | un evento por turno, consulta semanal |")
        head = "| Id | Métrica | {} | Meta | Fecha | Cómo se mide |\n|---|---|---|---|---|---|\n"
        row = "| MET-001 | Turnos tomados en la app | {} | {} | 2030-03-31 | un evento por turno |"
        self.story("BOOK-002", '["SC-002"]')
        for current in ("Valor actual", "Línea base", "Hoy", "Actual"):
            with self.subTest(f"{current}, Meta por definir"):
                self.prd(PRD_ES, old, head.format(current) + row.format("5 por semana", "por definir"))
                self.story("BOOK-001", '["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
                self.commit("docs: plan\n\nNo-story: docs")
                self.format_warning(self.doctor(), "metric MET-001", "Target")
            with self.subTest(f"{current} —, Meta filled"):
                self.prd(PRD_ES, old, head.format(current) + row.format("— (producto nuevo)", "30 por semana"))
                self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
                self.healthy(self.doctor())
        with self.subTest("guard: an English Current value column, Target TBD"):
            self.prd(PRD.replace(
                "| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |",
                "| Id | Metric | Current value | Target | By | How it is measured |\n|---|---|---|---|---|---|\n"
                "| MET-001 | Bookings made through the app | 5 a week | TBD | 2030-03-31 | one event per booking |"))
            self.warning_naming(self.doctor(), "metric MET-001", "Target")  # SC-003 has no story here: an error apart

    def test_PLAN_001_S1_r11_a_change_log_heading_in_scope_is_a_note_area(self):
        """Breaker round 11 (ESC-1048): change records under `### Change log`, `### Changelog`, `### Revision history`,
        `### Historial de cambios` or `### Changes since v1` inside Scope got "scope line without an id" or "write it as
        a list item". A heading or label whose text starts with a note word is a note area; the note words now include
        Change log, Changelog, Revision history, Version history, Historial and Historial de cambios. `### Cambios`
        stays clean."""
        self.base()
        records = "- 2026-11-02: SC-010 moved from In to Later.\n- 2026-11-10: renamed SC-002.\n"
        for heading in ("### Change log", "### Changelog", "### Revision history", "### Version history",
                        "### Historial de cambios", "### Changes since v1", "**Historial:**"):
            with self.subTest(heading):
                self.prd(PRD + f"\n{heading}\n{records}")
                self.healthy(self.doctor())
        table = "| Id | Cambio | Fecha |\n|---|---|---|\n| SC-011 | pasó de Dentro a Después | 2026-11-02 |\n"
        for heading in ("### Historial de cambios", "### Cambios"):
            with self.subTest(f"{heading}, a table in the Spanish PRD"):
                self.prd(PRD_ES + f"\n{heading}\n{table}")
                self.backlog(BOOK_003=None)
                (self.root / "backlog/stories/BOOK-003-x.md").unlink()
                self.story("BOOK-002", '["SC-002"]')
                self.healthy(self.doctor())
                self.backlog()

    def test_PLAN_001_S1_r11_a_scope_line_or_row_without_an_id_points_to_a_notes_heading(self):
        """Breaker round 11 (ESC-1048): a change record under a heading that is no note area (`### Decisions`) got only
        "scope line without an id" or "write it as a list item". Both errors add: if this is a note or change record,
        put it under a Notes or Changes heading."""
        self.base()
        hint = "if this is a note or change record, put it under a Notes or Changes heading"
        with self.subTest("a list item"):
            self.prd(PRD + "\n### Decisions\n- 2026-11-02: SC-010 moved from In to Later.\n")
            self.format_warning(self.doctor(), "without an id", hint)
        with self.subTest("a table row"):
            self.prd(PRD + "\n### Decisions\n| Id | Change | Date |\n|---|---|---|\n"
                           "| SC-010 | moved from In to Later | 2026-11-02 |\n")
            self.format_warning(self.doctor(), "SC-010", "write it as a list item", hint)

    def test_PLAN_001_S1_r11_a_journey_headings_steps_belong_to_it(self):
        """Breaker round 11 (ESC-1049): `### [JRN-001] Client: book a slot (SC-001, SC-002)` followed by numbered steps
        got "journey without an id" on each step, and with the (SC-…) list on the last step the journey named nothing.
        Lines under a journey heading are its steps until the next heading of its level or higher; every SC id in its
        heading or steps counts as named (ESC-845); so does a nested step under a journey list item."""
        self.base()
        jrn = ("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the reminder "
               "(SC-001, SC-002)")
        for case, new in (
            ("the list on the heading", "### [JRN-001] Client: book a slot from the phone (SC-001, SC-002)\n"
                                        "1. open the link\n2. pick a slot\n3. confirm"),
            ("the list on the last step", "### [JRN-001] Client: book a slot from the phone\n"
                                          "1. open the link\n2. pick a slot\n3. confirm (SC-001, SC-002)"),
            ("nested steps under a list item", "- [JRN-001] Client: book a slot from the phone\n"
                                               "  1. open the link\n  2. pick a slot\n  3. confirm (SC-001, SC-002)"),
        ):
            with self.subTest(case):
                self.prd(old=jrn, new=new)
                out = self.doctor()
                self.no_complaint_naming(out, "without an id")
                self.healthy(out)
        with self.subTest("a step naming an Out line"):
            self.prd(old=jrn, new="### [JRN-001] Client: book a slot from the phone\n1. open the link\n"
                                  "2. confirm (SC-001, SC-020)")
            self.format_warning(self.doctor(), "JRN-001", "SC-020", "Out")

    def test_PLAN_001_S1_r11_the_filled_template_and_the_spanish_prd_stay_clean(self):
        """Breaker round 11, guards: the filled template PRD (English) and the Spanish fixture PRD stay clean."""
        full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))
        self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
        self.story("BOOK-002", '["SC-002"]')
        for case, text in (("the filled template", full), ("the Spanish PRD", PRD_ES)):
            with self.subTest(case):
                self.prd(text)
                self.commit("docs: plan\n\nNo-story: docs")
                self.healthy(self.doctor())

    # ── Round 12 findings (breaker round 12), reproduced ──

    def test_PLAN_001_S1_r12_a_bare_id_mid_line_is_a_reference(self):
        """Breaker round 12 (ESC-1051, a regression from ESC-842): a prose note naming a defined id mid-line
        (`Bookings (MET-001) are counted from the booking event.` under the metrics table, `Everything below waits
        until SC-001 has run for a month.` in Scope) got "not read, write it as …". The closing check flags a bare id
        only in a definition shape: it starts a heading or a list item, it is bold, or it is followed directly by a
        colon, a dash or `(`; then the error asks for brackets. Anywhere else, mid-line or starting prose
        (`JRN-001 is what moves MET-001.`), it is a reference: fine when the id is defined, and, since ESC-870, a
        warning when it is defined nowhere (a bracketed reference defined nowhere keeps the ESC-849 error)."""
        self.base()
        metric_row = "| one event per booking, weekly query |\n"
        for case, old, new in (
            ("a bare metric id under the table", metric_row,
             metric_row + "\nBookings (MET-001) are counted from the booking event, not page views.\n"),
            ("a bare scope id in Scope", "**Later:**\n", "Everything below waits until SC-001 has run for a month.\n\n"
                                                         "**Later:**\n"),
            ("a bare id starting prose", "(SC-001, SC-002)\n", "(SC-001, SC-002)\n\nJRN-001 is what moves MET-001.\n"),
            ("guard: a bracketed mid-sentence [MET-001]", metric_row,
             metric_row + "\nBookings [MET-001] are counted from the booking event.\n"),
        ):
            with self.subTest(case):
                self.prd(old=old, new=new)
                out = self.doctor()
                self.no_complaint_naming(out, "not read")
                self.healthy(out)
        with self.subTest("guard: a bare mid-line id defined nowhere is a warning (ESC-870)"):
            self.prd(old="**Later:**\n", new="Everything below waits until SC-004 has run for a month.\n\n**Later:**\n")
            self.format_warning(self.doctor(), "SC-004", "defined nowhere")
        with self.subTest("guard: a bracketed mid-line id defined nowhere is the ESC-849 error"):
            self.prd(old="**Later:**\n", new="Everything below waits until [SC-004] has run for a month.\n\n**Later:**\n")
            self.error_naming(self.doctor(), "SC-004", "defined nowhere")
        with self.subTest("guard: prose starting with a bare id defined nowhere is a warning (ESC-870)"):
            self.prd(old="(SC-001, SC-002)\n", new="(SC-001, SC-002)\n\nJRN-005 is what moves MET-001.\n")
            self.format_warning(self.doctor(), "JRN-005", "defined nowhere")
        full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))
        self.backlog(BOOK_003='["SC-001"]')  # neither PRD below has SC-003
        for case, text in (("guard: the filled template", full), ("guard: the Spanish PRD", PRD_ES)):
            with self.subTest(case):
                self.prd(text)
                self.healthy(self.doctor())

    def test_PLAN_001_S1_r12_a_malformed_id_is_caught_on_every_path(self):
        """Breaker round 12 (ESC-1052): a malformed id on a nested item (`  - [sc-004] (should) …`), a plain line
        (`[SC_004] (should) …` in In, `[jrn-002] Owner: …` under Key journeys) or a heading passed silently, so an
        unserved line passed. Id detection is case-insensitive and accepts `_`, a space or no separator on every path;
        anything not exactly SC-nnn, JRN-nnn or MET-nnn gets the malformed-id error naming the canonical form."""
        self.base()
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        jrn = "get the reminder (SC-001, SC-002)\n"
        for case, old, new, canonical in (
            ("a nested item, lower case", sc3, sc3 + "  - [sc-004] (should) Pick a stylist — for the client\n", "SC-004"),
            ("a plain line, underscore", sc3, sc3 + "\n[SC_004] (should) Pick a stylist — for the client\n", "SC-004"),
            ("a plain line, no separator", sc3, sc3 + "\n[SC004] (should) Pick a stylist — for the client\n", "SC-004"),
            ("a plain journey line, lower case", jrn, jrn + "\n[jrn-002] Owner: see the day — open → list (SC-003)\n",
             "JRN-002"),
            ("a heading in Scope", sc3, sc3 + "\n### [sc 004] (must) Pick a stylist\n", "SC-004"),
        ):
            with self.subTest(case):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), "malformed", canonical)

    def test_PLAN_001_S1_r12_a_journey_title_line_owns_the_steps_below_it(self):
        """Breaker round 12 (ESC-1053): a bold journey title `**[JRN-001] Client books a slot from the phone**` followed
        by numbered steps got "journey without an id" on each step and named nothing. A journey defined by a line that
        is no list item (bold or plain) owns the list after it as its steps, up to the next journey or heading; every SC
        id in the steps counts (ESC-1049). A `### [JRN-001]` heading with steps still works."""
        self.base()
        jrn = ("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the reminder "
               "(SC-001, SC-002)\n")
        steps = "1. Open the link\n2. Pick a slot (SC-001)\n3. Get the reminder (SC-002)\n"
        for case, title in (("a bold title", "**[JRN-001] Client books a slot from the phone**"),
                            ("a plain title", "[JRN-001] Client books a slot from the phone"),
                            ("guard: a ### heading", "### [JRN-001] Client books a slot from the phone")):
            with self.subTest(case):
                self.prd(old=jrn, new=f"{title}\n{steps}")
                out = self.doctor()
                self.no_complaint_naming(out, "without an id")
                self.healthy(out)
        with self.subTest("a step naming an Out line"):
            self.prd(old=jrn, new="**[JRN-001] Client books a slot from the phone**\n1. Open the link\n"
                                  "2. Pick a slot (SC-001, SC-020)\n")
            self.format_warning(self.doctor(), "JRN-001", "SC-020", "Out")
        with self.subTest("the steps end at the next journey"):
            self.prd(old=jrn, new=f"**[JRN-001] Client books a slot from the phone**\n{steps}\n"
                                  "**[JRN-002] Owner sees the day**\n1. Open the app (SC-001)\n")
            out = self.doctor()
            self.no_complaint_naming(out, "without an id")
            self.error_naming(out, "journey JRN-002", "no story")

    def test_PLAN_001_S2_r12_an_italic_or_plain_label_alone_on_its_line_is_read(self):
        """Breaker round 12 (ESC-1054): in Scope `*Later:*`, `_Later:_`, `***Later:***` or a plain `Later` was no label,
        so its lines stayed in the bucket above: a Later line read as In, an Out line as Later. A non-list line that is
        only emphasized text (any emphasis), or whose whole text (colon stripped) is a bucket word, is a label line: a
        bucket, a note area for a note word, or the unknown-label error. Prose (`Later we may add payments.`) is no
        label.
        Replaced by Leo's fail-safe decision (round 19, ESC-932) for `*For the owner:*`: it stays a warning, and SC-010
        under it is loose: unserved, the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        for label in ("*Later:*", "_Later:_", "*Later*", "_Later_", "***Later:***", "Later"):
            with self.subTest(label):
                self.prd(old="**Later:**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.prd(PRD.replace("**Later:**", label).replace("- [SC-010] Online", "- [SC-010] (could) Online"))
                self.backlog(BOOK_003='["SC-003", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "puts in Later")
        with self.subTest("*Out (explicitly):*"):
            self.prd(old="**Out (explicitly):**", new="*Out (explicitly):*")
            self.backlog(BOOK_003='["SC-003", "SC-020"]')
            self.error_naming(self.doctor(), "SC-020", "puts in Out")
        with self.subTest("*For the owner:* is an unknown bucket label"):
            self.prd(old="**Later:**", new="*For the owner:*")
            self.backlog()
            out = self.doctor()
            self.warning_naming(out, 'unknown bucket label "For the owner')
            self.assert_loose(out, unserved=["SC-010"])
        with self.subTest("*Notes:* is a note area"):
            self.prd(old="\n**Later:**", new="\n*Notes:*\n- reminders go out by SMS\n\n**Later:**")
            self.backlog()
            self.healthy(self.doctor())
        with self.subTest("guard: a prose line is no label"):
            self.prd(old="- [SC-003] (could)", new="Later we may add payments.\n- [SC-003] (could)")
            self.backlog()  # SC-003 stays In: BOOK-003 serving it is fine
            self.healthy(self.doctor())

    # ── Round 13 findings (breaker round 13), reproduced ──

    def test_PLAN_001_S1_r13_a_changes_table_keyed_by_id_is_no_metrics_table(self):
        """Breaker round 13 (ESC-1057): a Changes table keyed by id (`| Id | Change | Date |` with `| MET-001 | target
        raised … |`) under `## Changes` or `### Changes` was read as a metrics table: missing Target and How columns,
        MET-001 defined twice, an SC row a malformed metric id. A table in a note area is never a metrics table; its ids
        are references, each defined somewhere (ESC-849)."""
        self.base()
        rows = "| MET-001 | target raised from 20 to 30 a week | 2027-01-10 |\n| SC-002 | moved from must to should | 2027-01-10 |\n"
        for case, text in (
            ("## Changes, Id Change Date", PRD + "\n## Changes\n| Id | Change | Date |\n|---|---|---|\n" + rows),
            ("## Changes, Id Date Change", PRD + "\n## Changes\n| Id | Date | Change |\n|---|---|---|\n" + rows),
            ("## Changes, Id Change Source", PRD + "\n## Changes\n| Id | Change | Source |\n|---|---|---|\n" + rows),
            ("## Changes, Id Cambio Fecha", PRD + "\n## Changes\n| Id | Cambio | Fecha |\n|---|---|---|\n" + rows),
            ("### Changes inside Scope", PRD.replace("**Later:**", "### Changes\n| Id | Change | Date |\n|---|---|---|\n"
                                                                   + rows + "\n**Later:**")),
            ("guard: ## Changes, Id Change Why", PRD + "\n## Changes\n| Id | Change | Why |\n|---|---|---|\n" + rows),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertNotIn("twice", out)
                self.no_complaint_naming(out, "metrics table")
                self.healthy(out)
        with self.subTest("a bare id defined nowhere in a Changes table is a warning (ESC-870)"):
            self.prd(PRD + "\n## Changes\n| Id | Change | Date |\n|---|---|---|\n| MET-004 | added | 2027-01-10 |\n")
            self.format_warning(self.doctor(), "MET-004", "defined nowhere")
        with self.subTest("a bracketed id defined nowhere in a Changes table is the ESC-849 error"):
            self.prd(PRD + "\n## Changes\n| Id | Change | Date |\n|---|---|---|\n| [MET-004] | added | 2027-01-10 |\n")
            self.error_naming(self.doctor(), "MET-004", "defined nowhere")
        full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))
        self.backlog(BOOK_003='["SC-001"]')  # neither PRD below has SC-003
        for case, text in (("guard: the filled template", full), ("guard: the Spanish PRD", PRD_ES)):
            with self.subTest(case):
                self.prd(text)
                self.healthy(self.doctor())

    def test_PLAN_001_S1_r13_a_list_item_starting_with_a_defined_metric_id_is_a_reference(self):
        """Breaker round 13 (ESC-861): `- MET-001 depends on …` under Risks or Requirements, `- [MET-001] may
        undercount …`, or `- MET-001: …` under the table got "a metric is a row of the metrics table", though MET-001
        is defined. Such an item is a reference, as SC and JRN items are; the ESC-839 complaint stays for a MET id
        defined nowhere, a warning since ESC-867 and ESC-870 (an unbracketed id defined nowhere is a format mistake)."""
        self.base()
        metric_row = "| one event per booking, weekly query |\n"
        for case, text in (
            ("Risks", PRD + "\n## Risks\n- MET-001 depends on clients booking through the link rather than calling.\n"
                            "- JRN-001 breaks if the SMS provider is down.\n- SC-002 costs SMS credits.\n"),
            ("Risks, bracketed", PRD + "\n## Risks\n- [MET-001] may undercount phone bookings.\n"),
            ("Requirements", PRD + "\n## Requirements beyond features\n- MET-001 needs an analytics event on every booking.\n"),
            ("under the table", PRD.replace(metric_row, metric_row + "\n- MET-001: cancelled bookings are not counted.\n")),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.no_complaint_naming(out, "a metric is a row")
                self.healthy(out)
        with self.subTest("guard: a metric list item defined nowhere is still named, as a warning (ESC-867, ESC-870)"):
            self.prd(PRD + "\n## Risks\n- MET-004 depends on clients booking through the link.\n")
            self.format_warning(self.doctor(), "MET-004")

    def test_PLAN_001_S1_r13_an_emphasized_sentence_in_scope_is_prose(self):
        """Breaker round 13 (ESC-862, narrowing ESC-1054): an italic sentence in Scope (`*Prices include VAT.*`,
        `*Everything below is for the client's phone.*`, `*Note: everything below …*`) was an unknown bucket label that
        closed the region, or a note area that swallowed the lines after it. An emphasis-only line is a label only when
        its text ends with a colon or is a bucket or note word alone; any other emphasized sentence is prose: no error,
        the bucket stays. `*Later:*` stays a label and `- [SC-004] (must) …` still defines."""
        self.base()
        for case, text in (
            ("after the In lines", PRD.replace("**Later:**", "*Prices include VAT.*\n\n**Later:**")),
            ("mid-In", PRD.replace("- [SC-002]", "\n*Everything below is for the client's phone.*\n\n- [SC-002]")),
            ("an italic Note: sentence mid-In", PRD.replace("- [SC-002]", "\n*Note: everything below is for the client's "
                                                                           "phone.*\n\n- [SC-002]")),
            ("after the Out lines", PRD + "\n*All prices are in euros.*\n"),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.no_complaint_naming(out, "unknown bucket label")
                self.healthy(out)  # SC-002 and SC-003 stay In lines, served by their stories
        with self.subTest("guard: *Later:* stays a label"):
            self.prd(old="**Later:**", new="*Later:*")
            self.backlog(BOOK_003='["SC-003", "SC-010"]')
            self.error_naming(self.doctor(), "SC-010", "puts in Later")
            self.backlog()
        with self.subTest("guard: - [SC-004] (must) still defines after an italic sentence"):
            self.prd(old="**Later:**", new="*Prices include VAT.*\n- [SC-004] (must) Export bookings\n\n**Later:**")
            self.error_naming(self.doctor(), "SC-004", "(must)", "no story")

    def test_PLAN_001_S4_r13_link_text_is_never_an_id(self):
        """Breaker round 13 (ESC-863): an old PRD turned red when a scope bullet started with a link,
        `- [Met Office](https://…) forecasts …` or `- [SC Johnson] co-branding page`: read as a malformed id, which
        turned PRD-1 on. A malformed-id candidate holds a digit, and link text (`[text](url)`, `[text][ref]`) is never an
        id, for turning PRD-1 on and for the malformed-id error. An old PRD citing NIST SC-8 mid-line stays off."""
        self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
        book = "- Book a slot — for the client"
        for case, text in (
            ("an inline link", PRD_OLD.replace(book, book + "\n- [Met Office](https://www.metoffice.gov.uk) forecasts on "
                                                            "the booking page")),
            ("bracketed words", PRD_OLD.replace(book, book + "\n- [SC Johnson] co-branding page")),
            ("a reference link", PRD_OLD.replace(book, book + "\n- [SC Johnson][sj] co-branding page")
             + "\n[sj]: https://www.scjohnson.com\n"),
            ("guard: NIST SC-8 mid-line", PRD_OLD + "\n## Requirements beyond features\n- Must pass SC-8 and SC-28 "
                                                    "(NIST 800-53)\n"),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertEqual([e for e in errors_in(out) if "PRD-1" in e or "serves" in e], [], out)
                self.assertEqual(len([w for w in warnings_in(out) if "PRD-1 is off" in w]), 1, out)
        with self.subTest("a link in an In line of a PRD with ids is a line without an id"):
            self.backlog()
            self.prd(old="**Later:**", new="- [Met Office](https://www.metoffice.gov.uk) forecasts\n\n**Later:**")
            out = self.doctor()
            self.assertFalse([w for w in warnings_in(out) if "malformed" in w], out)
            self.format_warning(out, "without an id", "Met Office")

    def test_PLAN_001_S1_r13_setext_headings_are_headings(self):
        """Breaker round 13 (ESC-864): setext headings (`Risks` over `-----`, the title over `=====`) were not read as
        headings, so the sections after Scope stayed in Out and their bullets were scope lines without an id. A setext
        underline under a text line is a heading of level 2 (`-`) or 1 (`=`); a `---` not under a paragraph line stays a
        thematic break."""
        self.base()
        full = (PRD + "\n## Requirements beyond features\n- Works on a 3G phone in under 3 s.\n\n"
                      "## Risks\n- Clients may keep calling instead of booking.\n")
        setext = re.sub(r"^## (.+)$", lambda m: m.group(1) + "\n" + "-" * len(m.group(1)), full, flags=re.M)
        setext = re.sub(r"^# (.+)$", lambda m: m.group(1) + "\n" + "=" * len(m.group(1)), setext, flags=re.M)
        self.assertNotIn("\n#", setext, "fixture: every heading is setext")
        self.prd(setext)
        out = self.doctor()
        self.no_complaint_naming(out, "without an id")
        self.healthy(out)
        with self.subTest("an unserved In line is still caught"):
            self.backlog(BOOK_003='["SC-002"]')
            self.error_naming(self.doctor(), "SC-003", "(could)", "no story")

    def test_PLAN_001_S2_r13_a_label_with_an_in_and_a_later_word_is_ambiguous(self):
        """Breaker round 13 (ESC-865): `**In scope for v2:**` read as In, so a Later line with a priority and an open
        story serving it passed. A label holding an In word and a Later word (v2 and up, phase 2 and up, next release …)
        is ambiguous: the unknown-label error, with "choose In or Later"."""
        self.base()
        for label in ("**In scope for v2:**", "**In (phase 2):**", "**In — next release:**"):
            with self.subTest(label):
                self.prd(PRD.replace("**Later:**", label).replace("- [SC-010] Online", "- [SC-010] (should) Online"))
                self.backlog(BOOK_003='["SC-003", "SC-010"]')
                out = self.doctor()
                self.warning_naming(out, "unknown bucket label", "choose In or Later")
                self.error_naming(out, "BOOK-003", "SC-010")  # an open story serving a line under an unknown label

    # ── Round 14 (Leo's decision, 2026-12-05): only scope and id breaks fail ──

    def test_PLAN_001_S1_r14_the_filled_template_with_each_format_mistake_warns_and_exits_0(self):
        """Leo's decision of 2026-12-05, after thirteen breaker rounds of false errors in the PRD's format reading: a
        complaint about how the PRD is written is a warning. The filled template PRD plus one format mistake of each
        kind prints that mistake's warning, has no error, and `doctor --ci` exits 0; so does the template with every
        mistake at once. Only an unserved In line, an open story serving a Later, Out or unknown-label line, and an
        undefined id stay errors (the other r14 cases).
        Updated by Leo's cut-back decision (2026-12-05, ESC-1064): "an id under no bucket label" that no story serves is
        no longer a format mistake but the ERROR "sits under no bucket label and no story serves it", alone and in
        "every mistake at once"; every other mistake is still a warning that exits 0.
        Replaced by Leo's fail-safe decision (round 19, ESC-932) for the unknown bucket label: it stays a warning, and
        SC-030 under it is loose: unserved, the ERROR "sits under no bucket label and no story serves it" (exit 1)."""
        full = self.filled_template()
        self.assertNotIn("<capability>", full, "fixture: every scope placeholder filled")
        row = "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |\n"
        jrn = "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)\n"
        sc2 = "- [SC-002] (should) Book — for the client\n"
        later = "- [SC-010] Pay — when: 100 bookings\n"
        out_line = "- [SC-020] Branches — one shop\n"
        mistakes = (  # kind, the template line to change, what it becomes, the words its warning names
            ("unknown bucket label", out_line, out_line + "\n**Nice to have:**\n- [SC-030] Gift cards — for regulars\n",
             ('unknown bucket label "Nice to have',)),
            ("malformed id", sc2, sc2 + "- [SC-04] (could) Cancel — for the client\n", ("SC-04", "malformed")),
            ("an id that must be written with brackets", sc2, sc2 + "- SC-005 (could) Export — for the owner\n",
             ("SC-005", "[SC-005]")),
            ("scope line without an id", sc2, sc2 + "- Pay at the door — for the client\n",
             ("without an id", "Pay at the door")),
            ("a table row instead of a list item", "\n**Later:**", "\n| SC-006 | could | Owner sees bookings |\n\n**Later:**",
             ("SC-006", "write it as a list item", "- [SC-006]")),
            ("a metrics table without a Target column", row,
             row + "\n| Id | Metric | By | How it is measured |\n|---|---|---|---|\n"
                   "| MET-002 | Repeat clients | 2030-06-30 | a monthly query |\n", ("has no Target column",)),
            ("a metrics table without a How it is measured column", row,
             row + "\n| Id | Metric | Target | By |\n|---|---|---|---|\n| MET-003 | Reviews | 20 a month | 2030-06-30 |\n",
             ("has no How it is measured column",)),
            ("a metric row without an id", row, row + "| Repeat bookings | 40 a month | 2030-06-30 | a monthly query |\n",
             ("metric row without an id", "Repeat bookings")),
            ("a metric target and date without a number", row,
             "| MET-001 | Bookings | many | soon | one event per booking |\n",
             ("metric MET-001", "a number in Target", "a date in By")),
            ("a journey without an id", jrn, jrn + "- Owner: see the day — open → list (SC-001)\n",
             ("journey without an id",)),
            ("a journey that names no in-scope line", jrn, jrn + "- [JRN-002] Owner: browse the shop\n",
             ("journey JRN-002", "names no in-scope line")),
            ("an In line without a priority", sc2, "- [SC-002] Book — for the client\n",
             ("SC-002", "(must), (should) or (could)")),
            ("an id defined twice", later, later + "- [SC-010] Pay by card — when: 200 bookings\n", ("SC-010", "twice")),
            ("an id line written as a heading", later, later + "\n### [SC-011] Gift cards — when: 50 regulars\n",
             ("SC-011", "not a heading")),
            ("an id under no bucket label", "## Scope\n", "## Scope\n- [SC-008] Loyalty points — for regulars\n\n",
             ("SC-008", "under no bucket label")),
        )
        self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
        self.story("BOOK-002", '["SC-002"]')
        self.prd(full)
        self.commit("docs: plan\n\nNo-story: docs")
        run = self.ci()
        self.healthy(run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout)
        everything = full
        loose = "an id under no bucket label"  # Leo's cut-back decision: an error, not a format mistake (ESC-1064)
        for kind, old, new, words in mistakes:
            with self.subTest(kind):
                # the journey naming no line is served: unserved, it would be an error of its own
                self.story("BOOK-001", '["SC-001", "JRN-001", "JRN-002", "MET-001"]' if "JRN-002" in new
                           else '["SC-001", "JRN-001", "MET-001"]')
                self.prd(full, old, new)
                run = self.ci()
                if kind == loose:
                    self.assert_loose(run.stdout, unserved=["SC-008"])
                    self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
                elif kind == "unknown bucket label":  # Leo's fail-safe decision: SC-030 is loose (ESC-932)
                    self.warning_naming(run.stdout, *words)
                    self.assert_loose(run.stdout, unserved=["SC-030"])
                    self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
                else:
                    self.format_warning(run.stdout, *words)
                    self.assertEqual(run.returncode, 0, f"INV-006: warnings alone exit 0\n{run.stdout}")
            self.assertIn(old, everything, f"fixture: {kind} applies on top of the others")
            everything = everything.replace(old, new, 1)
        with self.subTest("every mistake at once"):
            self.story("BOOK-001", '["SC-001", "JRN-001", "JRN-002", "MET-001"]')
            self.prd(everything)
            run = self.ci()
            for kind, _, _, words in mistakes:
                if kind != loose:
                    self.warning_naming(run.stdout, *words)
            self.assert_loose(run.stdout, unserved=["SC-008", "SC-030"])  # the errors: SC-008, SC-030 (ESC-1064, 932)
            self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")

    def test_PLAN_001_S3_r14_an_in_line_with_no_priority_and_no_story_is_an_error(self):
        """Leo's decision of 2026-12-05, error (a): an In line that no open or done story serves. A missing priority is
        a warning, yet the line still counts for (a), as a must: unserved, it is an error and `--ci` exits 1."""
        self.base()
        for case, old, new in (
            ("under In", "- [SC-003] (could)", "- [SC-004] Export bookings — for the owner\n- [SC-003] (could)"),
            ("under a ### group in In", "\n**Later:**", "\n### For the owner\n- [SC-004] Export bookings\n\n**Later:**"),
        ):
            with self.subTest(case):
                self.backlog()
                self.prd(old=old, new=new)
                run = self.ci()
                self.warning_naming(run.stdout, "SC-004", "(must), (should) or (could)")
                self.error_naming(run.stdout, "SC-004", "no story")
                self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
                self.backlog(BOOK_003='["SC-003", "SC-004"]')  # served: only the warning is left
                run = self.ci()
                self.format_warning(run.stdout, "SC-004", "(must), (should) or (could)")
                self.assertEqual(run.returncode, 0, run.stdout)

    def test_PLAN_001_S2_r14_a_malformed_or_unbracketed_id_served_by_an_open_story_is_an_error(self):
        """Leo's decision of 2026-12-05, error (c): a line whose id is malformed or written without brackets is no
        definition. It gets its warning, and an open story serving the id gets the error that docs/prd.md doesn't
        define it."""
        self.base()
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        for case, line, words in (
            ("lower case", "- [sc-004] (could) Export bookings — for the owner", ("malformed", "SC-004")),
            ("underscore", "- [SC_004] (could) Export bookings — for the owner", ("malformed", "SC-004")),
            ("three-digit look-alike", "- [SC-0004] (could) Export bookings — for the owner", ("SC-0004", "malformed")),
            ("without brackets", "- SC-004 (could) Export bookings — for the owner", ("SC-004", "[SC-004]")),
        ):
            with self.subTest(case):
                self.prd(old=sc3, new=f"{sc3}{line}\n")
                self.backlog()
                self.format_warning(self.doctor(), *words)  # nothing serves it: the warning alone, healthy
                self.backlog(BOOK_003='["SC-003", "SC-004"]')
                run = self.ci()
                self.warning_naming(run.stdout, *words)
                self.error_naming(run.stdout, "BOOK-003", "SC-004", "doesn't define")
                self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")

    def test_PLAN_001_S2_r14_an_open_story_serving_a_line_under_an_unknown_label_is_an_error(self):
        """Leo's decision of 2026-12-05, error (b): an open story that serves a Later or Out line, or a line under an
        unknown bucket label. The unknown label itself is a warning: with nothing serving its lines the doctor stays
        healthy; once an open story serves one, that story's line is an error and `--ci` exits 1.
        Replaced by Leo's fail-safe decision (round 19, ESC-932): the label stays a warning, but the id under it is loose:
        with nothing serving it, the ERROR "sits under no bucket label and no story serves it" and `--ci` exits 1; once
        BOOK-003 serves it, BOOK-003 gets the loose story error and the id no other."""
        self.base()
        for old, label, name, iid in (("**Later:**", "**Nice to have:**", "Nice to have", "SC-010"),
                                      ("**Out (explicitly):**", "**Won't do:**", "Won't do", "SC-020"),
                                      ("**Later:**", "**For the owner:**", "For the owner", "SC-010")):
            with self.subTest(label):
                self.prd(old=old, new=label)
                self.backlog()
                run = self.ci()
                self.warning_naming(run.stdout, f'unknown bucket label "{name}')
                self.assert_loose(run.stdout, unserved=[iid])
                self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
                self.backlog(BOOK_003=f'["SC-003", "{iid}"]')
                run = self.ci()
                self.warning_naming(run.stdout, f'unknown bucket label "{name}')
                self.error_naming(run.stdout, "BOOK-003", iid)
                self.assert_loose(run.stdout, served=[("BOOK-003", iid)])
                self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")

    def test_PLAN_001_S4_r14_INV_006_holds_on_a_mix_of_errors_and_warnings(self):
        """INV-006 under Leo's decision of 2026-12-05: format warnings alone leave `doctor --ci` at 0, and any one of
        the three errors next to them makes it exit 1, with the warnings still printed.
        Replaced by Leo's fail-safe decision (round 19, ESC-932) for the line under `**Won't do:**`: the label stays a
        warning, but SC-020, served by no one, is loose: the ERROR "sits under no bucket label and no story serves it",
        so the sloppy PRD exits 1 with its warnings printed (the filled template r14 test keeps warnings alone at 0)."""
        self.base()
        sloppy = (PRD.replace("- [SC-002] (should) Reminder", "- [SC-002] Reminder")  # no priority, served
                  .replace("**Out (explicitly):**", "**Won't do:**")  # an unknown label, its line served by no one
                  .replace("- [SC-003] (could) Cancel from the reminder — for the client\n",
                           "- [SC-003] (could) Cancel from the reminder — for the client\n- [sc-004] (could) Refunds\n")
                  .replace("| 30 a week |", "| many |"))  # a metric target without a number
        warned = (("SC-002", "(must), (should) or (could)"), ('unknown bucket label "Won\'t do',), ("malformed", "SC-004"),
                  ("metric MET-001", "a number in Target"))
        self.prd(sloppy)
        run = self.ci()
        for words in warned:
            self.warning_naming(run.stdout, *words)
        self.assert_loose(run.stdout, unserved=["SC-020"])  # Leo's fail-safe decision (ESC-932)
        self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
        for case, overrides, words in (
            ("(a) an In line served by no story", {"BOOK_003": '["SC-001"]'}, ("SC-003", "no story")),
            ("(b) an open story serving a Later line", {"BOOK_003": '["SC-003", "SC-010"]'}, ("BOOK-003", "SC-010")),
            ("(b) an open story serving a line under the unknown label", {"BOOK_003": '["SC-003", "SC-020"]'},
             ("BOOK-003", "SC-020")),
            ("(c) an open story serving an id the PRD doesn't define", {"BOOK_003": '["SC-003", "SC-099"]'},
             ("BOOK-003", "SC-099")),
            ("(c) a malformed id served", {"BOOK_003": '["SC-003", "SC-004"]'}, ("BOOK-003", "SC-004")),
        ):
            with self.subTest(case):
                self.backlog(**overrides)
                run = self.ci()
                self.error_naming(run.stdout, *words)
                for warning in warned:
                    self.warning_naming(run.stdout, *warning)
                self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")
        with self.subTest("(c) an id the PRD names but defines nowhere"):
            self.backlog()
            self.prd(sloppy + "\n## Open questions\n- does [SC-012] need a second shop?\n")  # bracketed: ESC-870
            run = self.ci()
            self.error_naming(run.stdout, "SC-012", "defined nowhere")
            self.assertEqual(run.returncode, 1, f"INV-006: an error means a non-zero exit\n{run.stdout}")

    # ── Round 15 findings (breaker round 15 on b5a5737), reproduced ──

    def test_PLAN_001_S1_r15_a_definition_with_a_format_mistake_only_warns(self):
        """Breaker round 15 (ESC-867): `- JRN-001: Client: book a slot — … (SC-001, SC-002)` or `` - `[JRN-001]` … ``
        under Key journeys gave the format warning and also the error "JRN-001 is named in 'Key journeys' but defined
        nowhere"; a code-span scope line `` - `[SC-003]` (could) … `` did the same. A definition-shaped line whose id is
        malformed, unbracketed or in a code span is no definition: it gets only its format warning, never also "defined
        nowhere" for that id, in journeys as in scope. A story serving that id still gets the undefined-id error."""
        self.base()
        jrn = ("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the "
               "reminder (SC-001, SC-002)\n")
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        for case, old, new, iid, served in (
            ("an unbracketed journey id", jrn,
             "- JRN-001: Client: book a slot — open the link → pick a slot → confirm (SC-001, SC-002)\n", "JRN-001",
             {"BOOK_001": '["SC-001", "MET-001"]'}),
            ("a journey id in a code span", jrn,
             "- `[JRN-001]` Client: book a slot — open the link → pick a slot → confirm (SC-001, SC-002)\n", "JRN-001",
             {"BOOK_001": '["SC-001", "MET-001"]'}),
            ("guard: an unbracketed scope id", sc3, "- SC-003: (could) Cancel from the reminder — for the client\n",
             "SC-003", {"BOOK_003": '["SC-001"]'}),
            ("a scope id in a code span", sc3, "- `[SC-003]` (could) Cancel from the reminder — for the client\n",
             "SC-003", {"BOOK_003": '["SC-001"]'}),
        ):
            with self.subTest(case):
                self.prd(old=old, new=new)
                self.backlog(**served)  # nobody serves the id
                out = self.doctor()
                self.format_warning(out, "docs/prd.md", iid)
                self.assertEqual([m for m in errors_in(out) + warnings_in(out) if iid in m and "defined nowhere" in m],
                                 [], out)
            with self.subTest(f"{case}: a story serving {iid} is the undefined-id error"):
                self.backlog()
                out = self.doctor()
                sid = "BOOK-001" if iid == "JRN-001" else "BOOK-003"
                self.error_naming(out, sid, iid)
                self.assertEqual([e for e in errors_in(out) if e.startswith("docs/prd.md") and iid in e], [], out)

    def test_PLAN_001_S3_r15_a_bracketed_journey_item_defines_it_under_any_section(self):
        """Breaker round 15 (ESC-868): `- [JRN-001] Book a slot from the phone, then get the reminder (SC-001, SC-002)`
        under `## Use cases`, `## User stories` or `## Escenarios principales`, with no `Who:` and no arrow, gave
        "JRN-001 is named in 'Use cases' but defined nowhere", and a story serving JRN-001 was told the PRD doesn't
        define it. A canonical bracketed `- [JRN-nnn] …` list item at the start of a line, outside Scope and outside
        note areas, always defines a journey, whatever its section is called. A journey no story serves is the existing
        error (guard)."""
        self.base()
        jrn = ("## Key journeys\n- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → "
               "get the reminder (SC-001, SC-002)\n")
        for heading, line in (
            ("## Use cases", "- [JRN-001] Book a slot from the phone, then get the reminder (SC-001, SC-002)"),
            ("## User stories", "- [JRN-001] Book a slot from the phone, then get the reminder (SC-001, SC-002)"),
            ("## Escenarios principales",
             "- [JRN-001] El cliente reserva un turno desde el teléfono y recibe el recordatorio (SC-001, SC-002)"),
        ):
            self.prd(old=jrn, new=f"{heading}\n{line}\n")
            with self.subTest(f"{heading}: served, the journey is defined"):
                self.backlog()
                out = self.doctor()
                self.assertNotIn("defined nowhere", out)
                self.assertNotIn("doesn't define", out)
                self.healthy(out)
            with self.subTest(f"guard: {heading}: served by no story, the unserved-journey error"):
                self.backlog(BOOK_001='["SC-001", "MET-001"]')
                out = self.doctor()
                self.error_naming(out, "journey JRN-001", "no story")
                self.assertNotIn("defined nowhere", out)

    def test_PLAN_001_S1_r15_a_note_starting_with_a_defined_id_is_a_reference(self):
        """Breaker round 15 (ESC-869): a note paragraph after the Out list, `SC-002: the reminder goes by WhatsApp,
        not SMS.`, with SC-002 defined, got "starts with SC-002 without brackets — write it [SC-002]"; doing that gave
        "SC-002 is defined twice". A bare id in definition shape (line start, followed by `:`, a dash or `(`) whose id
        is defined elsewhere is a reference: no warning, no advice."""
        self.base()
        for note, iid in (
            ("SC-002: the reminder goes by WhatsApp, not SMS.", "SC-002"),
            ("SC-001 — slots are 30 minutes.", "SC-001"),
            ("SC-001 (the booking) takes 30 minutes.", "SC-001"),
            ("JRN-001: the reminder step is optional.", "JRN-001"),
        ):
            with self.subTest(note):
                self.prd(PRD + f"\n{note}\n")
                out = self.doctor()
                self.no_complaint_naming(out, iid)
                self.assertNotIn("write it", out)
                self.healthy(out)

    def test_PLAN_001_S1_r15_a_bare_token_defined_nowhere_is_a_warning(self):
        """Breaker round 15 (ESC-870): a product code, `- Prints receipts on the shop's Star SC-700 thermal printer.`,
        or `(model SC-300)` in prose, gave the error "SC-700 is named in 'Requirements beyond features' but defined
        nowhere". "Defined nowhere" is an error only for a story serving an id the PRD doesn't define or for a
        bracketed reference; a bare token defined nowhere is a warning: SC-700 looks like an id but is defined nowhere:
        if it is one, define it as `- [SC-700] …`; if not, ignore this."""
        self.base()
        for case, tail, iid in (
            ("a model number in a list", "- Prints receipts on the shop's Star SC-700 thermal printer.\n", "SC-700"),
            ("a model number in prose", "The shop uses a SumUp card reader (model SC-300).\n", "SC-300"),
        ):
            with self.subTest(case):
                self.prd(PRD + "\n## Requirements beyond features\n" + tail)
                self.format_warning(self.doctor(), iid, "looks like an id", "defined nowhere", f"`- [{iid}] …`",
                                    "ignore this")

    def test_PLAN_001_S4_r15_only_a_bracketed_id_or_a_metrics_table_turns_prd_1_on(self):
        """Breaker round 15 (ESC-870, replacing ESC-841's turn-on rule): on an old PRD with no ids,
        `- SC-300 card reader support` turned PRD-1 on and made it red (open stories without serves, every id-less line
        a complaint). PRD-1 turns on only when the PRD holds at least one bracketed canonical id ([SC-nnn], [JRN-nnn],
        [MET-nnn]) or a metrics table whose Id column holds a MET-nnn. A PRD with only bare ids stays off, with the
        "PRD-1 is off" warning. Guard: an old PRD citing NIST SC-8 stays off."""
        self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
        book, several = "- Book a slot — for the client\n", "- Several branches — one shop only\n"
        for case, text in (
            ("a model number as a list item", PRD_OLD + "\n## Requirements beyond features\n"
                                                        "- SC-300 card reader support (the shop already owns one)\n"),
            ("a model number in prose", PRD_OLD + "\n## Requirements beyond features\nThe shop owns a SumUp SC-300 card "
                                                  "reader.\n"),
            ("scope ids without brackets", PRD_OLD.replace(book, "- SC-001 (must) Book a slot — for the client\n")
                                                  .replace(several, "- SC-020 Several branches — one shop only\n")),
            ("guard: NIST SC-8", PRD_OLD + "\n## Requirements beyond features\n- SC-8 transmission confidentiality on "
                                           "every endpoint\n- Must pass NIST SC-8.\n"),
        ):
            with self.subTest(f"off: {case}"):
                self.prd(text)
                out = self.doctor()
                self.assertEqual([e for e in errors_in(out) if "PRD-1" in e or "serves" in e], [], out)
                self.assertEqual(len([w for w in warnings_in(out) if "PRD-1 is off" in w]), 1, out)
                self.assertEqual(len([w for w in warnings_in(out) if "PRD-1" in w]), 1, out)  # that one alone
        metrics = PRD_OLD.replace("| Metric | Target | By | How it is measured |\n|---|---|---|---|\n"
                                  "| Bookings made through the app |",
                                  "| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                                  "| MET-001 | Bookings made through the app |")
        self.assertIn("| MET-001 |", metrics, "fixture: the metrics table has an Id column")
        for case, text in (
            ("a bracketed scope id", PRD_OLD.replace(book, "- [SC-001] (must) Book a slot — for the client\n")),
            ("a bracketed journey id", PRD_OLD.replace("## Scope", "## Key journeys\n- [JRN-001] Client: book — open → "
                                                                  "pick (SC-001)\n\n## Scope")),
            ("a MET-nnn in the metrics table's Id column", metrics),
        ):
            with self.subTest(f"on: {case}"):
                self.prd(text)
                out = self.doctor()
                self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
                self.error_naming(out, "BOOK-001", "serves")  # an open story with no serves, now PRD-1 is on

    def test_PLAN_001_S3_r15_undefined_ids_a_story_serves_or_a_bracket_names_stay_errors(self):
        """Breaker round 15, guards for ESC-867 to ESC-870: a bracketed reference to an id defined nowhere stays an
        error, and so does a story serving an id the PRD doesn't define, even one the PRD names as a bare token."""
        self.base()
        for case, tail, iid in (
            ("an open question", "\n## Open questions\n- does [SC-012] need a second shop?\n", "SC-012"),
            ("a Risks list item", "\n## Risks\n- [JRN-005] breaks if the SMS provider is down\n", "JRN-005"),
            ("a Changes table row", "\n## Changes\n| Date | Change |\n|---|---|\n| 2030-01-10 | [MET-004] added |\n",
             "MET-004"),
        ):
            with self.subTest(f"a bracketed reference in {case}"):
                self.prd(PRD + tail)
                self.error_naming(self.doctor(), iid, "defined nowhere")
        self.prd()
        with self.subTest("a story serving an id the PRD doesn't name"):
            self.backlog(BOOK_003='["SC-003", "SC-099"]')
            self.error_naming(self.doctor(), "BOOK-003", "SC-099")
        with self.subTest("a story serving an id the PRD names only as a bare token"):
            self.prd(PRD + "\n## Requirements beyond features\n- Prints receipts on the shop's Star SC-700 thermal "
                           "printer.\n")
            self.backlog(BOOK_003='["SC-003", "SC-700"]')
            self.error_naming(self.doctor(), "BOOK-003", "SC-700")

    def test_PLAN_001_S1_r15_the_template_prd_stays_clean_in_english_and_spanish(self):
        """Breaker round 15, guard: the filled template PRD and the Spanish PRD give no error and no PRD warning
        under ESC-867 to ESC-870."""
        full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))
        self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
        self.story("BOOK-002", '["SC-002"]')
        for case, text in (("the filled template", full), ("the Spanish PRD", PRD_ES)):
            with self.subTest(case):
                self.prd(text)
                self.commit("docs: plan\n\nNo-story: docs")
                out = self.doctor()
                self.healthy(out)
                self.assertEqual([w for w in warnings_in(out) if "docs/prd.md" in w or "PRD-1" in w], [], out)

    # ── Round 16 findings (breaker round 15 on 71ef48d), reproduced ──

    def test_PLAN_001_S3_r16_a_fence_opened_in_a_list_item_closes_when_the_item_ends(self):
        """Breaker round 15 on 71ef48d (ESC-871): the SC-003 item gets an indented fence that never closes (`  ```` and
        `  Reply C to cancel`), then a blank line and `- [SC-004] (must) Pick the hairdresser` that no story serves.
        CommonMark and GitHub close the fence when the list item ends; read_prd read the rest of the file as code, so
        the unserved must line passed silently. Fences follow CommonMark: a fence opened inside a list item closes at
        the first non-blank line indented less than the item's content. That fence is closed, so it gets no "never
        closes" warning."""
        self.base()
        for fence in ("```", "~~~", "```text"):
            item = self.SC3.rstrip("\n") + f". The SMS reads:\n  {fence}\n  Reply C to cancel\n\n"
            self.prd(old=self.SC3, new=item + self.SC4)
            with self.subTest(f"{fence}: the In line after the item is read, unserved"):
                self.backlog()
                out = self.doctor()
                self.error_naming(out, "SC-004", "(must)", "no story")
                self.no_complaint_naming(out, "never closes")
            with self.subTest(f"{fence}: a story serving the Out line after the item is told it is Out"):
                self.backlog()
                self.story("BOOK-004", '["SC-004", "SC-020"]')
                out = self.doctor()
                self.error_naming(out, "BOOK-004", "SC-020", "puts in Out")
                self.assertNotIn("doesn't define", out)
                self.no_complaint_naming(out, "never closes")
            (self.root / "backlog/stories/BOOK-004-x.md").unlink()

    def test_PLAN_001_S3_r16_triple_backticks_with_a_backtick_in_the_info_string_open_no_fence(self):
        """Breaker round 15 on 71ef48d (ESC-871): a line starting with inline code, "```serves``` is written in each
        story.", opened a fence in read_prd, so every id after it was hidden: the journey and the stories were told
        the PRD doesn't define SC-001 to SC-003, and an unserved must line passed. In CommonMark a backtick fence
        whose info string contains a backtick is no fence: the line is a paragraph with inline code."""
        self.base()
        for line in ("```serves``` is written in each story.", "```js` is inline code, not a fence."):
            with self.subTest(line):
                self.prd(PRD.replace("**In (MVP):**\n", f"{line}\n\n**In (MVP):**\n")
                         .replace(self.SC3, self.SC3 + self.SC4))
                out = self.doctor()
                self.error_naming(out, "SC-004", "(must)", "no story")
                self.assertNotIn("doesn't define", out)
                self.no_complaint_naming(out, "never closes")

    def test_PLAN_001_S1_r16_a_closed_fence_inside_an_item_still_hides_its_ids(self):
        """Breaker round 15 on 71ef48d, guard for ESC-871: a fence opened and closed inside a list item is an example;
        an id written in it is not read, and the PRD stays clean."""
        self.base()
        self.prd(old=self.SC3, new=self.SC3.rstrip("\n") + ". The SMS reads:\n"
                                   "  ```\n  - [SC-005] (must) Reply C to cancel\n  ```\n")
        out = self.doctor()
        self.no_complaint_naming(out, "SC-005")
        self.no_complaint_naming(out, "never closes")
        self.healthy(out)

    def test_PLAN_001_S1_r16_a_fence_that_never_closes_hides_the_rest_and_warns(self):
        """Breaker round 15 on 71ef48d (ESC-871): a fence still open at the end of the file hides what follows it, as
        CommonMark does, and gets the warning "the code fence opened on line N never closes". A fence at column 0 is no
        list item's, so it runs to the end."""
        self.base()
        head = PRD + "\n## Notes\n"
        number = len(head.splitlines()) + 1
        for fence in ("```", "~~~"):
            with self.subTest(fence):
                self.prd(head + f"{fence}\n- [SC-005] (must) An example line\n")
                out = self.doctor()
                self.no_complaint_naming(out, "SC-005")
                self.format_warning(out, "docs/prd.md", f"the code fence opened on line {number} never closes")

    def test_PLAN_001_S2_r16_a_plain_bucket_label_is_read_in_any_section(self):
        """Breaker round 15 on 71ef48d (ESC-872, a): with the scope section renamed (`## Features`, `## MVP`,
        `## Funcionalidades`, `## Requirements`) and plain labels (`In (MVP):`, `Later:`, `Out (explicitly):`, or
        `Dentro (MVP):`, `Después:`, `Fuera:`), every id was "under no bucket label" and the journey and stories got
        five "doesn't define" errors. A plain line that is only a known bucket label with its colon is a label in any
        section, and opens its bucket region as under Scope.
        Replaced by Leo's cut-back decision (2026-12-05, ESC-1064): a plain label opens a bucket only inside the Scope
        section, and the no-Scope rule is dropped. Under a renamed section the plain labels open nothing: every SC id
        is loose, a story serving one gets "sits under no bucket label", one no story serves gets "sits under no bucket
        label and no story serves it", and nothing is "doesn't define" (the inputs are unchanged)."""
        self.base()
        plain = (PRD.replace("**In (MVP):**", "In (MVP):").replace("**Later:**", "Later:")
                 .replace("**Out (explicitly):**", "Out (explicitly):"))
        spanish = (plain.replace("In (MVP):", "Dentro (MVP):").replace("Later:", "Después:")
                   .replace("Out (explicitly):", "Fuera:"))
        cases = [(f"{h} with plain labels", plain.replace("## Scope", h))
                 for h in ("## Features", "## MVP", "## Funcionalidades", "## Requirements")]
        cases.append(("## Funcionalidades with Dentro, Después and Fuera",
                      spanish.replace("## Scope", "## Funcionalidades")))
        for case, text in cases:
            self.prd(text)
            with self.subTest(f"{case}: every id loose, each story serving one is an error"):
                self.backlog()
                self.assert_loose(self.doctor(), served=[("BOOK-001", "SC-001"), ("BOOK-002", "SC-002"),
                                                         ("BOOK-003", "SC-003")], unserved=["SC-010", "SC-020"])
            with self.subTest(f"{case}: an unserved loose line is the loose-id error"):
                self.backlog(BOOK_003='["SC-001"]')
                self.assert_loose(self.doctor(), served=[("BOOK-001", "SC-001"), ("BOOK-002", "SC-002"),
                                                         ("BOOK-003", "SC-001")], unserved=["SC-003", "SC-010", "SC-020"])
            for iid, other in (("SC-010", "SC-020"), ("SC-020", "SC-010")):
                with self.subTest(f"{case}: a story serving {iid} is told it sits under no bucket label"):
                    self.backlog(BOOK_003=f'["SC-003", "{iid}"]')
                    self.assert_loose(self.doctor(), served=[("BOOK-001", "SC-001"), ("BOOK-002", "SC-002"),
                                                             ("BOOK-003", "SC-003"), ("BOOK-003", iid)],
                                      unserved=[other])

    def test_PLAN_001_S2_r16_bold_labels_under_a_renamed_section_still_work(self):
        """Breaker round 15 on 71ef48d, guard for ESC-872: the bold labels under `## Features` keep working."""
        self.base()
        self.prd(PRD.replace("## Scope", "## Features"))
        self.healthy(self.doctor())
        self.backlog(BOOK_003='["SC-001"]')
        self.error_naming(self.doctor(), "SC-003", "(could)", "no story")
        self.backlog(BOOK_003='["SC-003", "SC-020"]')
        self.error_naming(self.doctor(), "BOOK-003", "SC-020", "puts in Out")

    def test_PLAN_001_S2_r16_an_id_under_no_bucket_label_is_defined(self):
        """Breaker round 15 on 71ef48d (ESC-872, b): ids under no bucket label got their warning and also "doesn't
        define" errors for the journey naming them and the stories serving them. An id defined under no bucket label is
        still defined: never "doesn't define" or "defined nowhere". A journey naming it gets a warning; a story serving
        it gets the error "serves SC-001, which sits under no bucket label: put it under In, Later or Out".
        "served by no story" replaced by Leo's cut-back decision (2026-12-05, ESC-1064): a loose id no story serves is
        the ERROR "sits under no bucket label and no story serves it", no longer a warning (the inputs are unchanged)."""
        self.base()
        text = PRD.replace("## Scope\n**In (MVP):**\n", "## Features\n")
        self.prd(text[:text.index("**Later:**")])
        with self.subTest("served by stories: each story serving one is an error"):
            self.backlog()
            out = self.doctor()
            for iid in ("SC-001", "SC-002", "SC-003"):
                self.warning_naming(out, iid, "under no bucket label")
            for sid, iid in (("BOOK-001", "SC-001"), ("BOOK-002", "SC-002"), ("BOOK-003", "SC-003")):
                self.error_naming(out, f"story {sid}", f"serves {iid}", "sits under no bucket label",
                                  "put it under In, Later or Out")
            for iid in ("SC-001", "SC-002"):
                self.warning_naming(out, "journey JRN-001", iid)
            self.no_error_naming(out, "JRN-001")
            self.assertNotIn("doesn't define", out)
            self.assertNotIn("defined nowhere", out)
        with self.subTest("served by no story: the loose-id error for each"):
            self.backlog(BOOK_001='["JRN-001", "MET-001"]', BOOK_002='["JRN-001"]', BOOK_003='["JRN-001"]')
            out = self.doctor()
            self.warning_naming(out, "journey JRN-001", "SC-001")
            self.assert_loose(out, unserved=["SC-001", "SC-002", "SC-003"])

    def test_PLAN_001_S1_r16_an_id_with_more_than_three_digits_is_malformed_without_a_traceback(self):
        """Breaker round 15 on 71ef48d (ESC-873): `[SC-` with 5000 digits and `]` crashed read_prd with a ValueError
        from int(). An id with more than three digits is malformed (a warning) and is never converted with int."""
        self.base()
        big = "1" * 5000
        for case, text in (
            ("a bracketed reference", PRD + f"\nSee [SC-{big}] for more.\n"),
            ("a journey reference", PRD + f"\nSee [JRN-{big}].\n"),
            ("a scope line", PRD.replace(self.SC3, self.SC3 + f"- [SC-{big}] (could) Export bookings\n")),
        ):
            with self.subTest(case):
                self.prd(text)
                run = self.ci()
                self.assertNotIn("Traceback", run.stdout + run.stderr)
                self.format_warning(run.stdout, "docs/prd.md", "malformed")
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with self.subTest("guard: [SC-0004] is malformed"):
            for text in (PRD + "\nSee [SC-0004] for more.\n",
                         PRD.replace(self.SC3, self.SC3 + "- [SC-0004] (could) Export bookings\n")):
                self.prd(text)
                self.format_warning(self.doctor(), "[SC-0004]", "malformed")

    def test_PLAN_001_S1_r16_the_template_prd_stays_clean_in_english_and_spanish(self):
        """Breaker round 15 on 71ef48d, guard: the filled template PRD and the Spanish PRD give no error and no PRD
        warning under ESC-871 to ESC-873."""
        full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))
        self.assertNotIn("<capability>", full, "fixture: the template is filled")
        self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
        self.story("BOOK-002", '["SC-002"]')
        for case, text in (("the filled template", full), ("the Spanish PRD", PRD_ES)):
            with self.subTest(case):
                self.prd(text)
                self.commit("docs: plan\n\nNo-story: docs")
                out = self.doctor()
                self.healthy(out)
                self.assertEqual([w for w in warnings_in(out) if "docs/prd.md" in w or "PRD-1" in w], [], out)

    # ── Round 17 finding (breaker round 16 on 82456eb), reproduced ──

    def test_PLAN_001_S2_r17_a_plain_label_before_scope_does_not_redefine_an_in_line(self):
        """Breaker round 16 on 82456eb (ESC-894): `## Overview` before `## Scope` holds `Next:` and
        `- [SC-002] reminders, in week two`. ESC-872 made the plain label open a bucket region there, so SC-002 became
        a definition under Later and the first definition won: B-001, which serves the In line SC-002, got a false
        ERROR. A plain label outside Scope opens no bucket region when the PRD has a Scope section; the line is a
        reference to SC-002, and the PRD is healthy."""
        for label in self.R17_LABELS:
            with self.subTest(label):
                text = f"# Shop\n## Overview\n{label}\n- [SC-002] reminders, in week two\n" + self.R17_SCOPE
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]')
                self.no_error_naming(out, "SC-002")
                self.no_complaint_naming(out, "defined twice")
                self.healthy(out)

    def test_PLAN_001_S3_r17_an_in_line_cited_under_a_plain_label_before_scope_is_still_checked(self):
        """Breaker round 16 on 82456eb (ESC-894): with the same PRD and only A-001 serving SC-001, the In line SC-002
        is served by no story. Read as a Later definition under `Next:` in `## Overview`, it passed silently (or gave
        another error under `In scope:`). It must give the ERROR "SC-002 (should) is served by no story"."""
        for label in self.R17_LABELS:
            with self.subTest(label):
                text = f"# Shop\n## Overview\n{label}\n- [SC-002] reminders, in week two\n" + self.R17_SCOPE
                out = self.r17_project(text, A_001='["SC-001"]')
                self.error_naming(out, "SC-002 (should) is served by no story")

    def test_PLAN_001_S3_r17_a_plain_label_under_journeys_opens_no_bucket(self):
        """Breaker round 16 on 82456eb (ESC-894): `## Key journeys` holds `In scope:` and then
        `- [JRN-001] Client: book — open → pick (SC-001)`, before `## Scope`. The plain label opened an In region, so
        the journey was read as a scope line: an unserved journey passed silently. Under a journeys heading a plain
        label opens no bucket region: the journey is defined and checked."""
        text = ("# Shop\n## Key journeys\nIn scope:\n- [JRN-001] Client: book — open → pick (SC-001)\n"
                "## Scope\n**In (MVP):**\n- [SC-001] (must) Book a slot\n")
        with self.subTest("served: healthy"):
            self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]'))
        with self.subTest("unserved: an error"):
            self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "journey JRN-001 is served by no story")

    def test_PLAN_001_S3_r17_journeys_grouped_under_a_plain_later_label_stay_journeys(self):
        """Breaker round 16 on 82456eb (ESC-894): journeys grouped under `Next:` or `Later:` in `## Key journeys` are
        still journeys: defined, and an unserved one is an error; a story serving one is not told it is Later."""
        for label in ("Next:", "Later:"):
            text = (f"# Shop\n## Key journeys\n{label}\n- [JRN-001] Client: book — open → pick (SC-001)\n"
                    "## Scope\n**In (MVP):**\n- [SC-001] (must) Book a slot\n")
            with self.subTest(f"{label} served: healthy"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.no_error_naming(out, "JRN-001")
                self.healthy(out)
            with self.subTest(f"{label} unserved: an error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001"]'),
                                  "journey JRN-001 is served by no story")

    def test_PLAN_001_S3_r17_a_plain_label_does_not_end_a_note_area(self):
        """Breaker round 16 on 82456eb (ESC-894): `## Open questions` before `## Scope` holds `Deferred:` and then
        `- [SC-002] could wait until SMS prices are known?`, while SC-002 is an In line in Scope. The plain label ended
        the note area and opened a Later region, so the question became the first definition of SC-002: the unserved
        In line passed silently, and a story serving it was told the PRD puts it in Later. A plain label never ends a
        note area."""
        text = ("# Shop\n## Open questions\nDeferred:\n- [SC-002] could wait until SMS prices are known?\n"
                + self.R17_SCOPE)
        with self.subTest("no story serves SC-002: the unserved error"):
            self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "SC-002 (should) is served by no story")
        with self.subTest("B-001 serves SC-002: no puts in Later"):
            out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]')
            self.no_complaint_naming(out, "puts in Later")
            self.no_complaint_naming(out, "defined twice")
            self.healthy(out)

    # ── Round 18 findings (breaker round 17 on 253cfae), reproduced ──

    def test_PLAN_001_S2_r18_a_plain_label_after_a_note_in_scope_opens_its_bucket(self):
        """Breaker round 17 on 253cfae (ESC-895): `## Scope` holds `In:`, two In lines, `Notes:` with
        `- Prices include VAT.`, then `Later:` and `- [SC-010] Payments`. ESC-894 made a plain label never end a note
        area, so `Later:` stayed in the note and SC-010 was never defined: the PRD got a false "defined nowhere" error,
        and a story serving SC-010 got "doesn't define" instead of "puts in Later". Inside Scope a plain bucket label
        after a note line opens that bucket again."""
        for case, head, note, label in self.R18_NOTE_SHAPES:
            text = self.r18_note_prd(head, note, label)
            with self.subTest(f"{case}: every In line served, healthy"):
                self.healthy(self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]'))
            with self.subTest(f"{case}: a story serving SC-010 is told it is Later"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]', C_001='["SC-010"]')
                self.no_complaint_naming(out, "doesn't define")
                self.error_naming(out, "C-001", "SC-010", "puts in Later")

    def test_PLAN_001_S3_r18_a_plain_in_label_after_a_note_in_scope_is_checked(self):
        """Breaker round 17 on 253cfae (ESC-895): `## Scope` holds `In:`, two In lines, `Open questions:` with a
        question, then `In:` and `- [SC-003] (must) Export`. The second `In:` stayed in the note area, so SC-003 was
        never defined: the PRD got a false "defined nowhere" error in place of the coverage check. The unserved In line
        must give the ERROR "SC-003 (must) is served by no story", and served, the PRD is healthy."""
        text = ("# Shop\n## Scope\nIn:\n- [SC-001] (must) Book\n- [SC-002] (must) Reminder\n"
                "Open questions:\n- Do we send SMS or email?\nIn:\n- [SC-003] (must) Export\n")
        with self.subTest("SC-003 unserved: an error"):
            self.error_naming(self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]'),
                              "SC-003 (must) is served by no story")
        with self.subTest("SC-003 served: healthy"):
            self.healthy(self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]', C_001='["SC-003"]'))

    def test_PLAN_001_S3_r18_a_bucket_heading_or_a_title_is_not_the_scope_section(self):
        """Breaker round 17 on 253cfae (ESC-896): `## Features` holds `In:` with `- [SC-001] Book` and
        `- [SC-002] Reminder`, then `Later:` with `- [SC-010] Payments`, and `## Out of scope` follows. ESC-894's
        pre-pass took `## Out of scope` (or a title like `# Shop — MVP scope` over `## Key journeys`) for the Scope
        section, so the plain labels under Features opened nothing: the unserved In line SC-002 passed and a story serving SC-010 was not
        told it is Later. A bucket heading or a level 1 title is not the Scope section.
        Replaced by Leo's cut-back decision (2026-12-05, ESC-1064, ESC-1066): plain labels outside the Scope section open
        nothing, with or without a Scope section elsewhere, so under `## Features` SC-001, SC-002 and SC-010 are loose:
        A-001 gets "sits under no bucket label", SC-002 and SC-010 get "sits under no bucket label and no story serves
        it", and C-001 serving SC-010 gets "sits under no bucket label". For the title `# Shop — MVP scope` (the title
        heuristic dropped) only the fail-safe is pinned: SC-002 unserved is an error naming it, and so is C-001 serving
        SC-010; whether the title's section reaches `## Features` is left to the fix (the inputs are unchanged)."""
        for case, head, tail in self.R18_NOT_SCOPE:
            text = (f"{head}## Features\nIn:\n- [SC-001] Book\n- [SC-002] Reminder\nLater:\n- [SC-010] Payments\n"
                    + tail)
            a_001 = '["SC-001", "JRN-001"]' if "JRN-001" in head else '["SC-001"]'
            title = "JRN-001" in head
            with self.subTest(f"{case}: SC-002 unserved is an error"):
                out = self.r17_project(text, A_001=a_001)
                if title:
                    self.error_naming(out, "SC-002", "no story")
                else:
                    self.assert_loose(out, served=[("A-001", "SC-001")], unserved=["SC-002", "SC-010"])
            with self.subTest(f"{case}: a story serving SC-010 is an error"):
                out = self.r17_project(text, A_001=a_001, C_001='["SC-010"]')
                if title:
                    self.error_naming(out, "C-001", "SC-010")
                else:
                    self.assert_loose(out, served=[("A-001", "SC-001"), ("C-001", "SC-010")], unserved=["SC-002"])

    def test_PLAN_001_S2_r18_a_scope_heading_still_closes_plain_labels_elsewhere(self):
        """Guard for ESC-896's fix: `## Scope`, `## Alcance` and a setext `Scope` heading are still the Scope section,
        so a plain `Next:` in `## Overview` before it opens no bucket region (ESC-894)."""
        for case, heading in (("## Scope", "## Scope"), ("## Alcance", "## Alcance"),
                              ("setext Scope", "Scope\n-----")):
            text = (f"# Shop\n## Overview\nNext:\n- [SC-002] reminders, in week two\n\n{heading}\n"
                    "**In (MVP):**\n- [SC-001] (must) Book a slot\n- [SC-002] (should) Reminder the day before\n")
            with self.subTest(f"{case}: both served, healthy"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]')
                self.no_complaint_naming(out, "puts in Later")
                self.healthy(out)
            with self.subTest(f"{case}: SC-002 unserved, an error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "SC-002 (should) is served by no story")

    # ── Round 19 findings (breaker round 18 on fadc901), reproduced ──

    def test_PLAN_001_S3_r19_a_note_journey_or_bucket_heading_naming_scope_is_not_the_scope_section(self):
        """Breaker round 18 on fadc901 (ESC-1059, HIGH): `## Features` holds plain `In:` and `Later:` labels, and
        `## Risks and scope creep` follows. ESC-896's pre-pass counted any heading of level 2 or deeper the scope
        pattern matches, so a note heading naming scope (`## Risks and scope creep`, `## Changes to scope`,
        `## Open questions about scope`), `### Scope of the journeys` under Key journeys, or `### Not in scope` made the
        PRD count as scoped: the plain labels under Features opened nothing and the unserved In line SC-002 passed
        silently. None of them is a Scope heading: with SC-002 unserved the doctor gives the ERROR, and with every In
        line served the PRD is healthy.
        Replaced by Leo's cut-back decision (2026-12-05, ESC-1064, ESC-1065): scope now wins over note and journeys words,
        and plain labels outside the Scope section open nothing whatever the rest of the PRD holds, so the plain labels
        under `## Features` open nothing: A-001 and B-001 get "sits under no bucket label", SC-010 (and SC-002 when
        unserved) gets "sits under no bucket label and no story serves it", and JRN-001 stays defined (the inputs are
        unchanged)."""
        for case, text in self.R19_NOT_SCOPE:
            with self.subTest(f"{case}: every id served, the stories serving loose ids are errors"):
                self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'),
                                  served=[("A-001", "SC-001"), ("B-001", "SC-002")], unserved=["SC-010"])
            with self.subTest(f"{case}: SC-002 unserved, the loose-id error"):
                self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]'),
                                  served=[("A-001", "SC-001")], unserved=["SC-002", "SC-010"])

    def test_PLAN_001_S3_r19_a_nested_scope_heading_is_the_scope_section(self):
        """Breaker round 18 on fadc901 (ESC-1059): a nested `### Scope` under `## Requirements` (or `### Alcance` under
        `## Producto`) made the PRD count as scoped, but the main loop changes the section only at a level 1 or 2
        heading, so the plain `In:` and `Later:` labels under it opened nothing: an unserved In line passed and a story
        serving SC-010 was told it sits under no bucket label. With one definition of the Scope section the nested
        heading is the Scope section and its plain labels open their buckets."""
        for case, text in self.R19_NESTED:
            with self.subTest(f"{case}: every In line served, healthy"):
                self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'))
            with self.subTest(f"{case}: SC-002 unserved, an error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001", "JRN-001"]'),
                                  "SC-002 (must) is served by no story")
            with self.subTest(f"{case}: a story serving SC-010 is told it is Later"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]', C_001='["SC-010"]')
                self.error_naming(out, "C-001", "SC-010", "puts in Later")

    def test_PLAN_001_S3_r19_a_level_1_scope_heading_that_is_not_the_title_is_the_scope_section(self):
        """Breaker round 18 on fadc901 (ESC-1060): in a PRD whose sections are all level 1, `# Overview` holds `Next:`
        and `- [SC-002] reminders`, and `# Scope` (or a setext `Scope` over equals signs) holds `**In:**` with SC-001
        (must) and SC-002 (should). ESC-896's pre-pass skipped every level 1 heading, so the PRD counted as unscoped,
        `Next:` opened a Later region and SC-002 was first defined there: the unserved In line passed silently, and a
        story serving it was told the PRD puts it in Later. A level 1 Scope heading that is not the title (here the
        title is `# Overview`) is the Scope section."""
        for case, heading in (("# Scope", "# Scope"), ("setext Scope", "Scope\n=====")):
            text = (f"# Overview\nNext:\n- [SC-002] reminders\n\n{heading}\n**In:**\n- [SC-001] (must) Book\n"
                    "- [SC-002] (should) Reminder\n")
            with self.subTest(f"{case}: SC-002 unserved, an error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "SC-002 (should) is served by no story")
            with self.subTest(f"{case}: both served, healthy and never Later"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]')
                self.no_complaint_naming(out, "puts in Later")
                self.healthy(out)

    # ── Round 20 findings (breaker round 19 on a7fabf1) and Leo's cut-back decision, reproduced ──

    def test_PLAN_001_S2_r20_a_scope_heading_with_a_note_word_is_the_scope_section(self):
        """Breaker round 19 on a7fabf1 (ESC-1064, HIGH): `## Key journeys`, then `## Context and scope` over plain
        `In (MVP):` with SC-001 (must) and SC-002 (should) and `Later:` with SC-010. The heading starts with a note word,
        so it was a note area and not the Scope section: the plain labels opened nothing and the healthy PRD got an
        error for every correct story. Scope wins over note words: `## Context and scope`, `## Contexto y alcance` and
        `## Assumptions and scope` are the Scope section, and `### In scope` / `### Out of scope` under it work."""
        nested = ("## Context and scope\n### In scope\n- [SC-001] (must) Book\n- [SC-002] (should) Reminder\n"
                  "### Out of scope\n- [SC-020] Branches\n")
        cases = (("## Context and scope", self.r20_scope("## Context and scope")),
                 ("## Contexto y alcance", self.r20_scope("## Contexto y alcance", spanish=True)),
                 ("## Assumptions and scope", self.r20_scope("## Assumptions and scope")),
                 ("### In scope and ### Out of scope under ## Context and scope", nested))
        for case, scope in cases:
            text = f"# Shop\n{self.R20_JOURNEYS}{scope}"
            with self.subTest(f"{case}: healthy"):
                self.healthy(self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]', BOOK_002='["SC-002"]'))
            with self.subTest(f"{case}: SC-002 unserved, an error"):
                self.error_naming(self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]'),
                                  "SC-002 (should) is served by no story")
        with self.subTest("a story serving the Out line under ### Out of scope is told it is Out"):
            out = self.r17_project(f"# Shop\n{self.R20_JOURNEYS}{nested}", BOOK_001='["SC-001", "JRN-001"]',
                                   BOOK_002='["SC-002", "SC-020"]')
            self.error_naming(out, "BOOK-002", "SC-020", "puts in Out")

    def test_PLAN_001_S3_r20_a_scope_heading_with_a_journeys_word_is_the_scope_section(self):
        """Breaker round 19 on a7fabf1 (ESC-1065, MEDIUM): the same PRD with SC-002 (must) under `## Scope and user
        flows`, `## Scope & key journeys` or `## Alcance y recorridos`. The journeys word won, so the plain labels
        opened nothing and the two In lines were loose: with one story serving only JRN-001, both unserved must lines
        passed with warnings. Scope wins over journeys words: each unserved must line is the ERROR "(must) is served by
        no story", and with correct stories the PRD is healthy."""
        for heading, spanish in (("## Scope and user flows", False), ("## Scope & key journeys", False),
                                 ("## Alcance y recorridos", True)):
            text = f"# Shop\n{self.R20_JOURNEYS}{self.r20_scope(heading, 'must', spanish)}"
            with self.subTest(f"{heading}: one story serving only JRN-001, two errors"):
                out = self.r17_project(text, BOOK_001='["JRN-001"]')
                self.error_naming(out, "SC-001 (must) is served by no story")
                self.error_naming(out, "SC-002 (must) is served by no story")
                self.assertEqual(len(errors_in(out)), 2, out)
            with self.subTest(f"{heading}: correct stories, healthy"):
                self.healthy(self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]', BOOK_002='["SC-002"]'))

    def test_PLAN_001_S3_r20_a_title_naming_scope_does_not_swallow_key_journeys(self):
        """Breaker round 19 on a7fabf1 (ESC-1066, MEDIUM): YAML front matter (`---` / `status: approved` / `---`) or a
        tag line (`#prd #approved`) before the title `# Shop — MVP scope` made the title no longer the first heading, so
        it became a Scope heading whose section ran over the whole PRD: `Later:` under `## Key journeys` opened a Later
        region and the unserved journey JRN-002 under it passed. The title heuristic is dropped; what is pinned here is
        only the outcome: with `## Key journeys` and `## Scope` under such a title, a plain label under Key journeys
        opens no bucket (its journeys stay journeys), and the PRD is healthy when everything is served."""
        body = (f"# Shop — MVP scope\n{self.R20_JOURNEYS}"
                "## Scope\nIn:\n- [SC-001] (must) Book\n- [SC-002] (should) Reminder\nLater:\n- [SC-010] Pay\n")
        later = "Later:\n- [JRN-002] Owner: see the day — open → list (SC-001)\n"
        for case, preamble in self.R20_PREAMBLES:
            text = preamble + body
            with self.subTest(f"{case}: everything served, healthy"):
                self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'))
            with_later = text.replace("(SC-001)\n## Scope", f"(SC-001)\n{later}## Scope")
            self.assertIn("JRN-002", with_later, "fixture: Later: and JRN-002 sit under Key journeys")
            with self.subTest(f"{case}: JRN-002 under a plain Later: in Key journeys, unserved, an error"):
                self.error_naming(self.r17_project(with_later, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'),
                                  "journey JRN-002 is served by no story")
            with self.subTest(f"{case}: JRN-002 served, healthy"):
                self.healthy(self.r17_project(with_later, A_001='["SC-001", "JRN-001", "JRN-002"]',
                                              B_001='["SC-002"]'))

    def test_PLAN_001_S3_r20_an_indented_line_inside_a_list_item_is_never_a_label(self):
        """Breaker round 19 on a7fabf1 (ESC-1067, MEDIUM): under `## Scope`, `**In (MVP):**` holds
        `- [SC-001] (must) Book`, then indented inside that item `  Not in scope:` and `  - recurring bookings`, then
        `- [SC-002] (must) Reminder`. The indented line was read as a label: `Not in scope:` moved SC-002 to Out, and
        `Excluded:` (an unknown label) left it under no bucket, so the unserved must line passed and BOOK-002 serving
        it got a false error. An indented line inside a list item is never a label, plain or bold: SC-002 stays In."""
        for label in ("  Not in scope:", "  Excluded:", "  **Not in scope:**"):
            text = (f"# Shop\n## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n{label}\n  - recurring bookings\n"
                    "- [SC-002] (must) Reminder\n")
            with self.subTest(f"{label.strip()}: BOOK-002 serves SC-002, healthy"):
                self.healthy(self.r17_project(text, BOOK_001='["SC-001"]', BOOK_002='["SC-002"]'))
            with self.subTest(f"{label.strip()}: nothing serves SC-002, an error"):
                self.error_naming(self.r17_project(text, BOOK_001='["SC-001"]'),
                                  "SC-002 (must) is served by no story")

    def test_PLAN_001_S3_r20_a_loose_id_no_story_serves_is_an_error(self):
        """Leo's cut-back decision (ESC-1064, fail-safe): `## Features` holds plain `In:` with `- [SC-001] Book` and
        `- [SC-002] Reminder`, and the PRD has no Scope section. The plain label opens nothing, so both ids are loose.
        A-001 serving SC-001 gets "sits under no bucket label"; SC-002, served by no story, gets the ERROR "SC-002 sits
        under no bucket label and no story serves it: put it under In, Later or Out"; SC-001 gets no second error."""
        text = "# Shop\n## Features\nIn:\n- [SC-001] Book\n- [SC-002] Reminder\n"
        out = self.r17_project(text, A_001='["SC-001"]')
        self.assert_loose(out, served=[("A-001", "SC-001")], unserved=["SC-002"])
        self.no_error_naming(out, self.LOOSE.format("SC-001"))

    # ── Round 21 findings (breaker round 20 on 9332d38), reproduced ──

    def test_PLAN_001_S3_r21_a_scope_heading_nested_in_the_scope_section_does_not_restart_it(self):
        """Breaker round 20 on 9332d38 (ESC-930, MEDIUM, a regression): `## Scope` holds `### Scope overview` (or
        `### Scope rules`) with `One shop.`, then `### Client` with plain `In:` (SC-001 and SC-002, both must) and
        `Later:` (SC-010). The nested heading was read as the Scope section, which ended at `### Client`, so the plain
        labels under it opened nothing: the In lines were loose. The Scope section is the region of the outermost
        Scope heading; a Scope heading nested in it neither ends nor restarts it, and the section ends only at a heading
        of the same or a higher level than the outer one. With both In lines served the PRD is healthy; with SC-002
        unserved it is the ERROR "SC-002 (must) is served by no story"."""
        for nested in ("### Scope overview", "### Scope rules"):
            text = self.R21_NESTED.replace("### Scope overview", nested)
            with self.subTest(f"{nested}: both In lines served, healthy"):
                self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'))
            with self.subTest(f"{nested}: SC-002 unserved, the In-line error"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.error_naming(out, "SC-002 (must) is served by no story")
                self.assertEqual(len(errors_in(out)), 1, out)

    def test_PLAN_001_S3_r21_a_level_1_scope_heading_is_a_title_only_when_its_region_holds_a_scope_heading(self):
        """Breaker round 20 on 9332d38 (ESC-931, MEDIUM, a regression): in a PRD whose sections are level 1,
        `# Scope` holds plain `In:` (SC-001 and SC-002, both must) and `Later:` (SC-010), and `# Risks` holds
        `## Scope creep`. ESC-1060's rule kept a level 1 Scope heading only when no deeper Scope heading existed, so
        `## Scope creep` under Risks made `# Scope` no Scope section: its plain labels opened nothing. Refined: a level 1
        Scope heading is a title, not the Scope section, only when its own region holds another Scope heading;
        otherwise it is the Scope section. `## Scope creep` (or `## Scope changes` at the end) lies under `# Risks`, so
        `# Scope` is the Scope section. The r20 title test (front matter or a tag line before `# Shop — MVP scope`, over
        `## Key journeys` and `## Scope`) is the guard for the title case."""
        cases = (("## Scope creep under # Risks", self.R21_LEVEL_1),
                 ("## Scope changes at the end", self.R21_LEVEL_1 + "## Scope changes\n- owners asked for SMS\n"))
        for case, text in cases:
            with self.subTest(f"{case}: both In lines served, healthy"):
                self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'))
            with self.subTest(f"{case}: SC-002 unserved, the In-line error"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.error_naming(out, "SC-002 (must) is served by no story")
                self.assertEqual(len(errors_in(out)), 1, out)

    def test_PLAN_001_S3_r21_ids_under_a_line_naming_no_bucket_are_loose(self):
        """Breaker round 20 on 9332d38 (ESC-932, MEDIUM): under `## Scope`, `**In (MVP):**` holds
        `- [SC-001] (must) Book`, then after a blank line `For the owner:` (or `**For the owner:**`, or the prose line
        `The owner also needs:`) holds `- [SC-002] (must) See the day`. The line closed the region as an unknown bucket
        label and its ids were defined nowhere: the unserved must line SC-002 got only a warning. Leo's fail-safe
        decision (round 19): a line that closes a bucket region without naming a bucket leaves the ids under it loose,
        so SC-002 unserved is the ERROR "SC-002 sits under no bucket label and no story serves it", and a story serving
        it gets the loose story error. Outside Scope, after a bold label's region, `The owner also needs:` does the
        same."""
        journeys = "# Shop\n## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"
        for label in self.R21_UNKNOWN:
            for where, heading in (("in Scope", "## Scope"), ("outside Scope", "## Features")):
                if where == "outside Scope" and label != "The owner also needs:":
                    continue
                text = (f"{journeys}{heading}\n**In (MVP):**\n- [SC-001] (must) Book\n\n{label}\n"
                        "- [SC-002] (must) See the day\n")
                with self.subTest(f"{label} {where}: SC-002 unserved, the loose-id error"):
                    self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]'), unserved=["SC-002"])
                with self.subTest(f"{label} {where}: B-001 serving SC-002 gets the loose story error"):
                    self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'),
                                      served=[("B-001", "SC-002")])

    def test_PLAN_001_S2_r21_a_definition_inside_the_scope_section_wins(self):
        """Breaker round 20 on 9332d38 (ESC-933, LOW-MEDIUM): `## Overview` holds `**Next:** online payment, after 100
        bookings.`, a blank line and `- [SC-002] the reminder cuts no-shows.`, then the template Scope defines SC-002
        (must) under `**In (MVP):**`. The bold `**Next:**` opened a Later region, the Overview line defined SC-002
        there first, and the Scope line was "defined twice": B-001 serving the In line was told the PRD puts it in
        Later. With a Scope section, a definition inside it wins; the one outside is a reference, with no "defined twice"
        warning. Likewise for a `## Release plan` with `**Phase 1:**` / `**Phase 2:**` / `- [SC-002] …` before Scope.
        Guard: a bracketed id defined nowhere still errors."""
        cases = (("**Next:** in ## Overview",
                  "# Shop\n## Overview\n**Next:** online payment, after 100 bookings.\n\n"
                  "- [SC-002] the reminder cuts no-shows.\n"),
                 ("**Phase 2:** in ## Release plan",
                  "# Shop\n## Release plan\n**Phase 1:**\n**Phase 2:**\n- [SC-002] the reminder, in week two\n"))
        for case, head in cases:
            text = head + self.R21_SCOPE
            with self.subTest(f"{case}: B-001 serves SC-002, healthy and never Later"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]')
                self.no_complaint_naming(out, "puts in Later")
                self.no_complaint_naming(out, "twice")
                self.healthy(out)
            with self.subTest(f"{case}: SC-002 unserved, the In-line error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "SC-002 (must) is served by no story")
        with self.subTest("guard: a bracketed id defined nowhere still errors"):
            text = "# Shop\n## Overview\n- does [SC-099] need SMS credits?\n" + self.R21_SCOPE
            self.error_naming(self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]'), "SC-099", "defined nowhere")

    # ── Round 22 findings (breaker round 21 on 29b0044), reproduced ──

    def test_PLAN_001_S3_r22_an_id_loose_in_scope_stays_loose_whatever_a_later_label_outside_says(self):
        """Breaker round 21 on 29b0044 (ESC-934, MEDIUM): `## Key journeys`, then `## Scope` with `**In (MVP):**`
        (SC-001, must), `**For the owner:**` (SC-003, must: loose, the line names no bucket) and `**Later:**` (SC-010),
        and a `## Release plan` holding `**Next:**` (or `**Phase 2:**`, `**v2:**`) with `- [SC-003] owner view in release
        2`, before or after Scope. The loose occurrence in Scope did not count as a definition, so the release plan
        defined SC-003 as Later: the unserved must line passed, and a story serving it was told the PRD puts it in
        Later. Any occurrence inside Scope beats every one outside it: SC-003 stays loose, so unserved it is the ERROR
        "SC-003 sits under no bucket label and no story serves it", and B-001 serving it gets the loose story error,
        never "puts in Later"."""
        journeys = "# Shop\n## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"
        for label in ("**Next:**", "**Phase 2:**", "**v2:**"):
            plan = f"## Release plan\n{label}\n- [SC-003] owner view in release 2\n"
            for where, text in (("release plan after Scope", journeys + self.R22_LOOSE + plan),
                                ("release plan before Scope", journeys + plan + self.R22_LOOSE)):
                with self.subTest(f"{label}, {where}: SC-003 unserved, the loose-id error"):
                    out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                    self.no_complaint_naming(out, "puts in Later")
                    self.assert_loose(out, unserved=["SC-003"])
                with self.subTest(f"{label}, {where}: B-001 serving SC-003 gets the loose story error"):
                    out = self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-003"]')
                    self.no_complaint_naming(out, "puts in Later")
                    self.assert_loose(out, served=[("B-001", "SC-003")])

    def test_PLAN_001_S1_r22_an_id_also_under_a_bucket_heading_outside_scope_is_defined_twice(self):
        """Breaker round 21 on 29b0044 (ESC-935, LOW): `## Scope` defines `- [SC-005] (must) Several branches` under
        `**In (MVP):**`, and a sibling bucket heading outside Scope (`## Out of scope`, `## Later`, or `### Not in
        scope` under `## Appendix`) holds `- [SC-005] Several branches`. ESC-933's fix made every outside occurrence a
        reference, so the id written in two buckets got no warning. An outside occurrence under a bucket heading keeps
        the "defined twice" warning, as at 9332d38; the Scope definition still wins for the verdict: with B-001 serving
        SC-005 no story is told it is Out or Later, and with SC-005 unserved it is the In-line error."""
        cases = (("## Out of scope after Scope", self.R22_SCOPE + "## Out of scope\n- [SC-005] Several branches\n"),
                 ("## Later after Scope", self.R22_SCOPE + "## Later\n- [SC-005] Several branches\n"),
                 ("### Not in scope under ## Appendix",
                  self.R22_SCOPE + "## Appendix\n### Not in scope\n- [SC-005] Several branches\n"),
                 ("## Out of scope before Scope", "## Out of scope\n- [SC-005] Several branches\n" + self.R22_SCOPE))
        for case, body in cases:
            text = "# Shop\n" + body
            with self.subTest(f"{case}: B-001 serves SC-005, the defined-twice warning and no error"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-005"]')
                self.warning_naming(out, "SC-005 is defined twice")
                self.assertEqual(errors_in(out), [], out)
            with self.subTest(f"{case}: SC-005 unserved, the In-line error"):
                self.error_naming(self.r17_project(text, A_001='["SC-001"]'), "SC-005 (must) is served by no story")

    def test_PLAN_001_S1_r22_an_outside_mention_under_no_bucket_or_a_label_is_not_defined_twice(self):
        """Guard for ESC-935 (and ESC-933): an outside occurrence of SC-005 under no bucket (a prose list item in
        `## Overview`) or under a bold `**Out:**` label outside Scope is a reference: no "defined twice", and the Scope
        definition decides the verdict."""
        cases = (("prose in ## Overview", "## Overview\n- [SC-005] several branches come once the first shop works.\n"),
                 ("a bold **Out:** label in ## Overview", "## Overview\n**Out:**\n- [SC-005] Several branches\n"))
        for case, head in cases:
            text = "# Shop\n" + head + self.R22_SCOPE
            with self.subTest(f"{case}: no defined twice, healthy"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-005"]')
                self.no_complaint_naming(out, "twice")
                self.healthy(out)

    def test_PLAN_001_S3_r22_a_lazy_continuation_line_never_closes_a_bucket(self):
        """Breaker round 21 on 29b0044 (ESC-936, LOW), reverted in round 23 (ESC-1072): under `**In (MVP):**`,
        `- [SC-001] (must) The form fills in` is followed with no blank line by the unindented `the fields below:`, then
        `  - name` and `- [SC-002] (must) Remind`. Round 22 made such a lazy continuation line never close a bucket
        region, but that let a real label naming no bucket (`Not now:`, `Must have for the owner:`) right after an item
        keep the ids under it in the bucket above (breaker round 22, ESC-1072). The coordinator reverted ESC-936: the
        colon line closes the region again, as at 29b0044, so SC-002 is loose. The correct story serving SC-002 gets the
        clear error "serves SC-002, which sits under no bucket label", and with only SC-001 served it is the loose-id
        error. The name is kept as the escape log cites it; the story's "Does NOT do" records the limit."""
        for heading in ("## Scope", "## Features"):
            text = f"# Shop\n{heading}\n{self.R22_LAZY}"
            with self.subTest(f"{heading}: B-001 serving SC-002 gets the loose story error"):
                self.assert_loose(self.r17_project(text, A_001='["SC-001"]', B_001='["SC-002"]'),
                                  served=[("B-001", "SC-002")])
            with self.subTest(f"{heading}: SC-002 unserved, the loose-id error"):
                self.assert_loose(self.r17_project(text, A_001='["SC-001"]'), unserved=["SC-002"])

    def test_PLAN_001_S2_r22_a_bucket_label_right_after_an_item_still_opens_its_bucket(self):
        """Guard for ESC-936 (the r16 and r20 plain-label tests cover it too): under `## Scope`, plain `In:` items
        followed with no blank line by `Later:` (or `**Later:**`) open the Later bucket: a story serving SC-010 is told
        the PRD puts it in Later."""
        for label in ("Later:", "**Later:**"):
            text = f"# Shop\n## Scope\nIn:\n- [SC-001] (must) Book\n{label}\n- [SC-010] Pay\n"
            with self.subTest(f"{label}: B-001 serving SC-010 is told it is Later"):
                out = self.r17_project(text, A_001='["SC-001"]', B_001='["SC-010"]')
                self.error_naming(out, "B-001", "SC-010", "puts in Later")

    # ── Round 23 findings (breaker round 22 on e39dcf8), reproduced ──

    def test_PLAN_001_S3_r23_a_colon_line_naming_no_bucket_right_after_an_item_closes_the_bucket(self):
        """Breaker round 22 on e39dcf8 (ESC-1072, HIGH, a regression from ESC-936): under `## Scope`, plain `In:` holds
        `- [SC-001] (must) Book`, then with no blank line `Not now:` (or `Nice to have:`, `Won't do:`, `Deseables:`,
        `*Not now:*`) holds `- [SC-002] Online payment`. ESC-936 read the label as a lazy continuation of the item, so
        it never closed the In region: SC-002 stayed In, and B-001 serving a line the founder put off got no error.
        Reverted: a colon line naming no bucket closes the region, so SC-002 is loose and B-001 serving it gets the
        error "serves SC-002, which sits under no bucket label"."""
        for label in ("Not now:", "Nice to have:", "Won't do:", "Deseables:", "*Not now:*"):
            text = f"{self.R23_JOURNEYS}## Scope\nIn:\n- [SC-001] (must) Book\n{label}\n- [SC-002] Online payment\n"
            with self.subTest(f"{label}: B-001 serving SC-002 gets the loose story error"):
                self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'),
                                  served=[("B-001", "SC-002")])

    def test_PLAN_001_S3_r23_a_must_line_under_a_colon_line_after_later_is_not_later(self):
        """Breaker round 22 on e39dcf8 (ESC-1072, HIGH): under `## Scope`, `In:` holds `- [SC-001] (must) Book`, `Later:`
        holds `- [SC-010] Pay`, then with no blank line `Must have for the owner:` holds `- [SC-002] (must) Owner
        dashboard`. ESC-936 kept the Later region open over the colon line, so the must line became Later and, served by
        no story, passed in silence. Reverted: the line closes the Later region, SC-002 is loose, and unserved it is the
        ERROR "SC-002 sits under no bucket label and no story serves it"."""
        text = (f"{self.R23_JOURNEYS}## Scope\nIn:\n- [SC-001] (must) Book\nLater:\n- [SC-010] Pay\n"
                "Must have for the owner:\n- [SC-002] (must) Owner dashboard\n")
        self.assert_loose(self.r17_project(text, A_001='["SC-001", "JRN-001"]'), unserved=["SC-002"])

    def test_PLAN_001_S2_r23_a_scope_heading_that_opens_no_bucket_holds_references(self):
        """Breaker round 22 on e39dcf8 (ESC-1073, MEDIUM, a regression from ESC-934): `## Features` holds bold
        `**In (MVP):**` (SC-001 and SC-002, both must) and `**Later:**` (SC-010), and `## Scope changes` after it holds
        `- [SC-010] moved from In to Later on 2026-11-01`. `## Scope changes` names scope, so it was read as the Scope
        section, and its loose SC-010 beat the Later definition: the healthy PRD got the loose-id error. Narrowed: a
        Scope-named heading whose region opens no bucket is no Scope section for the "inside wins" rule or for loose
        ids, so the line is a reference: the PRD is healthy and SC-010 stays Later in read_prd()["scope"]. Likewise,
        with bucket headings `## In scope` / `## Later` / `## Out of scope`, a `## Changes to scope`, `## Scope
        decisions`, `## Open questions about scope` or `## Risks and scope creep` citing `- [SC-002] …` gives B-001,
        which serves SC-002, no error. The r20 `## Context and scope` and `## Scope and user flows` tests and the r22
        ESC-934 test (their Scope sections open buckets) are the guards."""
        text = (f"{self.R23_JOURNEYS}## Features\n**In (MVP):**\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n"
                "**Later:**\n- [SC-010] Pay\n## Scope changes\n- [SC-010] moved from In to Later on 2026-11-01\n")
        with self.subTest("## Scope changes after ## Features: healthy, SC-010 stays Later"):
            self.healthy(self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]'))
            self.assertEqual(self.prd_buckets().get("SC-010"), "Later")
        headed = (f"{self.R23_JOURNEYS}## In scope\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n## Later\n"
                  "- [SC-010] Pay\n## Out of scope\n- [SC-020] Several branches\n")
        for heading in self.R23_NO_BUCKET[1:]:
            with self.subTest(f"{heading} after bucket headings: B-001 serving SC-002 gets no error"):
                out = self.r17_project(f"{headed}{heading}\n- [SC-002] moved up from Later on 2026-11-01\n",
                                       A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
                self.no_error_naming(out, "B-001")
                self.healthy(out)

    def test_PLAN_001_S2_r24_a_release_plan_loses_to_the_scope_lines_outside_a_scope_section(self):
        """Breaker round 23 on 186ba68 (ESC-1080, MEDIUM): `## Key journeys`, then `## Milestones` with `**Next:**` and
        `- [SC-002] reminders, in week two`, then `## Features` with `**In (MVP):**` (SC-001 and SC-002, both must) and
        `**Later:**` (SC-010); or the same lines under bucket headings `## In scope` / `## Later` after a prose-only
        `## Scope`. The first definition won, so SC-002 read as Later: B-001, which serves the must line SC-002, got
        "puts in Later", and the PRD got "SC-002 is defined twice". ESC-933 covered only lines inside a Scope section.
        Leo's rule: a definition in a release-plan section loses to any other, with no "defined twice" for the pair, so
        the PRD is healthy and SC-002 is In in read_prd()["scope"], whatever the plan's heading is called."""
        for what, text in self.r24_shapes():
            with self.subTest(f"{what}: healthy, SC-002 In"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
                self.no_complaint_naming(out, "defined twice")
                self.no_complaint_naming(out, "puts in Later")
                self.healthy(out)
                self.assertEqual(self.prd_buckets().get("SC-002"), "In")
        for heading in self.R24_PLANS[1:]:
            with self.subTest(f"{heading} before ## Features: healthy, SC-002 In"):
                out = self.r17_project(self.R23_JOURNEYS + self.r24_plan(heading) + self.R24_FEATURES,
                                       A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
                self.no_complaint_naming(out, "defined twice")
                self.healthy(out)
                self.assertEqual(self.prd_buckets().get("SC-002"), "In")

    def test_PLAN_001_S3_r24_an_unserved_must_line_is_an_error_whatever_a_release_plan_says(self):
        """Breaker round 23 on 186ba68 (ESC-1080, MEDIUM): the PRDs of
        test_PLAN_001_S2_r24_a_release_plan_loses_to_the_scope_lines_outside_a_scope_section with no B-001. SC-002 read
        as Later, so the unserved must line passed with only a "defined twice" warning. The release plan loses: the one
        ERROR is "SC-002 (must) is served by no story", and SC-010 under Later gives none."""
        for what, text in self.r24_shapes():
            with self.subTest(f"{what}: SC-002 (must) unserved is an error"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.error_naming(out, "docs/prd.md", "SC-002 (must) is served by no story")
                self.assertEqual(len(errors_in(out)), 1, out)
                self.no_complaint_naming(out, "SC-010")
                self.no_complaint_naming(out, "defined twice")

    def test_PLAN_001_S3_r24_a_release_plan_loses_to_a_scope_section_that_opens_no_bucket(self):
        """Breaker round 23 on 186ba68 (ESC-1081, LOW, a regression from e39dcf8): `## Key journeys`, then `## Scope`
        with `- [SC-001] (must) Book` and `- [SC-002] (must) Remind` under no bucket label, and `## Roadmap` with
        `**Next:**` and `- [SC-002] reminders in phase 2`, after Scope or before it. Since ESC-1073 a Scope section that
        opens no bucket holds references, so the roadmap made SC-002 Later and ESC-934's fail-safe error was lost. The
        release plan loses: SC-002 is loose again, so unserved it is the ERROR "SC-002 sits under no bucket label and no
        story serves it", next to A-001's loose story error for SC-001, and nothing says "puts in Later"."""
        scope = "## Scope\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n"
        roadmap = "## Roadmap\n**Next:**\n- [SC-002] reminders in phase 2\n"
        for where, text in (("the roadmap after Scope", self.R23_JOURNEYS + scope + roadmap),
                            ("the roadmap before Scope", self.R23_JOURNEYS + roadmap + scope)):
            with self.subTest(f"{where}: SC-002 unserved, the loose-id error"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.no_complaint_naming(out, "puts in Later")
                self.assert_loose(out, served=[("A-001", "SC-001")], unserved=["SC-002"])
                self.assertNotEqual(self.prd_buckets().get("SC-002"), "Later")

    def test_PLAN_001_S2_r24_an_id_only_in_a_release_plan_keeps_its_verdict(self):
        """Guard for ESC-1080: an id defined only in `## Milestones` under `**Next:**` (`- [SC-002] reminders, in week
        two`), with `## Features` holding `**In (MVP):**` and SC-001 only, is Later as at 186ba68: unserved it gives no
        complaint, and B-001 serving it gets "serves SC-002, which docs/prd.md puts in Later"."""
        text = self.R23_JOURNEYS + self.r24_plan() + "## Features\n**In (MVP):**\n- [SC-001] (must) Book\n"
        with self.subTest("unserved: healthy, no complaint about SC-002"):
            out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
            self.no_complaint_naming(out, "SC-002")
            self.healthy(out)
            self.assertEqual(self.prd_buckets().get("SC-002"), "Later")
        with self.subTest("B-001 serving it: puts in Later"):
            out = self.r17_project(text, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
            self.error_naming(out, "story B-001", "serves SC-002, which docs/prd.md puts in Later")
            self.assertEqual(len(errors_in(out)), 1, out)

    def test_PLAN_001_S1_r24_many_scope_headings_are_read_in_linear_time(self):
        """Breaker round 23 on 186ba68 (ESC-1083, LOW): the empty-Scope check copied the headings after each Scope
        heading, so `## Scope` over 80000 `### Scope note i` headings, or 80000 `## Scope i` headings, took about 17 s
        (e39dcf8: about 1 s, a plain run about 0.5 s, measured alone). The padded PRD may take at most 5 s more than the
        plain one, a generous bound as test_PLAN_001_S1_r6_a_long_line_after_a_table_row_is_read_in_linear_time sets
        it; the run is cut at 60 s."""
        self.base()

        def timed() -> float:
            start = time.monotonic()
            try:
                run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True,
                                     text=True, env=clean_env(), timeout=60)
            except subprocess.TimeoutExpired:
                self.fail("the doctor ran past 60 s")
            self.assertNotIn("Traceback", run.stdout + run.stderr)
            return time.monotonic() - start

        plain = timed()
        for what, tail in (("## Scope over 80000 ### Scope note headings",
                            "## Scope\n" + "".join(f"### Scope note {i}\n" for i in range(80000))),
                           ("80000 ## Scope headings", "".join(f"## Scope {i}\n" for i in range(80000)))):
            with self.subTest(what):
                self.prd(PRD + "\n" + tail)
                took = timed()
                self.assertLess(took - plain, 5, f"{what} took {took:.1f}s, the plain PRD {plain:.1f}s")

    # ── Round 25 findings (breaker round 24 on 6d2cd1f), reproduced ──

    def test_PLAN_001_S3_r25_a_plan_word_group_inside_scope_does_not_hide_an_unserved_should_line(self):
        """Breaker round 24 on 6d2cd1f (ESC-1001, HIGH, a regression from 64de52f): `## Roadmap` with `**Phase 2:**` and
        `- [SC-004] Like a post`, then `## Scope` with `**In (MVP):**`, a `### Profile` group (SC-001, must) and a group
        named by a release-plan word (`### Timeline`, `### Milestones`, `### Releases`, `### Lanzamientos`…) holding
        SC-003 (must) and SC-004 (should). Every heading naming a plan word counted as a release plan, the group inside
        Scope too, so Scope's SC-004 lost to the roadmap's Phase 2 line, read as Later, and the unserved should passed.
        Narrowed: a heading inside a Scope section is never a release plan, so the verdict is the one of the same PRD
        with the group named `### Feed`: the one ERROR "SC-004 (should) is served by no story"."""
        feed = self.r25_same_as_feed(lambda group: self.R23_JOURNEYS + self.R25_ROADMAP + self.r25_scope(group),
                                     A_001='["SC-001", "JRN-001"]', B_001='["SC-003"]')
        with self.subTest("### Feed: the one ERROR is SC-004 (should) unserved"):
            self.error_naming(feed, "docs/prd.md", "SC-004 (should) is served by no story")
            self.assertEqual(len(errors_in(feed)), 1, feed)

    def test_PLAN_001_S2_r25_a_plan_word_group_inside_scope_keeps_its_lines_in(self):
        """Breaker round 24 on 6d2cd1f (ESC-1001, HIGH): the Scope of
        test_PLAN_001_S3_r25_a_plan_word_group_inside_scope_does_not_hide_an_unserved_should_line with no roadmap, and
        `## Acceptance criteria` after it with `- [SC-003] posts load in under 2 s`. The group named by a plan word was
        read as a release plan, so its SC-003 lost to the acceptance-criteria line, a loose one, and B-001, which serves
        every line, got "serves SC-003, which sits under no bucket label". A heading inside a Scope section is never a
        release plan: as with `### Feed`, the PRD is healthy."""
        criteria = "## Acceptance criteria\n- [SC-003] posts load in under 2 s\n"
        feed = self.r25_same_as_feed(lambda group: self.R23_JOURNEYS + self.r25_scope(group) + criteria,
                                     A_001='["SC-001", "JRN-001"]', B_001='["SC-003", "SC-004"]')
        with self.subTest("### Feed: healthy"):
            self.healthy(feed)

    def test_PLAN_001_S3_r25_a_scope_nested_under_a_release_plan_stays_scope(self):
        """Breaker round 24 on 6d2cd1f (ESC-1001, HIGH): `## Release plan` holds `### MVP scope` with `**In (MVP):**`
        (`- [SC-001] (must) Book`) and `**Later:**` (`- [SC-010] Pay`), and `## Milestones` with `**Next:**` and
        `- [SC-001] in week two` stands before or after it. The Scope section sat inside a release plan, so its lines
        lost to the Milestones line. A Scope section nested under a release-plan heading stays Scope, and Scope wins as
        before: SC-001 is In, so served the PRD is healthy, and unserved the one ERROR is "SC-001 (must) is served by no
        story"; nothing says "puts in Later" or "defined twice"."""
        nested = "## Release plan\n### MVP scope\n**In (MVP):**\n- [SC-001] (must) Book\n**Later:**\n- [SC-010] Pay\n"
        milestones = "## Milestones\n**Next:**\n- [SC-001] in week two\n"
        for where, body in (("## Milestones before", milestones + nested), ("## Milestones after", nested + milestones)):
            text = self.R23_JOURNEYS + body
            with self.subTest(f"{where}: SC-001 served, healthy, SC-001 In"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.no_complaint_naming(out, "puts in Later")
                self.no_complaint_naming(out, "defined twice")
                self.healthy(out)
                self.assertEqual(self.prd_buckets().get("SC-001"), "In")
            with self.subTest(f"{where}: SC-001 unserved, the must-unserved error"):
                out = self.r17_project(text, A_001='["JRN-001"]')
                self.error_naming(out, "docs/prd.md", "SC-001 (must) is served by no story")
                self.assertEqual(len(errors_in(out)), 1, out)
                self.no_complaint_naming(out, "defined twice")

    # ── Round 26 findings (breaker round 25 on 1d108c2), reproduced ──

    def test_PLAN_001_S3_r26_a_title_naming_scope_does_not_hide_an_unserved_should_line(self):
        """Breaker round 25 on 1d108c2 (ESC-1012, MEDIUM, a regression from 9a0848d): `# Project scope: Shop booking`,
        `## Key journeys`, `## Timeline` with `**Next (Q2):**` and `- [SC-002] Reminder`, then `## In scope` (SC-001
        must, SC-002 should) and `## Out of scope` (SC-020); likewise `## Roadmap` before `## Features` with bold labels,
        and in Spanish `# Documento de alcance — Reservas` with `## Hoja de ruta` and `**Próximamente:**`. With no
        deeper Scope heading, the level-1 title was read as the Scope section over the whole PRD, so the plan was
        "inside Scope", no release plan, and its Later line won: the unserved should passed. A level-1 title is never
        the Scope section for the release-plan rule, so the verdict is the one of the same PRD titled `# Shop booking`
        (`# Reservas`): the one ERROR "SC-002 (should) is served by no story", and no "defined twice"."""
        for what, scoped, plain, body in self.R26_TITLED:
            with self.subTest(f"{what}, titled # {plain}: the should-unserved error"):
                control = self.r17_project(f"# {plain}\n{self.R26_JOURNEYS}{body}", BOOK_001='["SC-001", "JRN-001"]')
                self.error_naming(control, "docs/prd.md", "SC-002 (should) is served by no story")
                self.assertEqual(len(errors_in(control)), 1, control)
                self.no_complaint_naming(control, "defined twice")
            with self.subTest(f"{what}, titled # {scoped}: the same errors as # {plain}"):
                out = self.r17_project(f"# {scoped}\n{self.R26_JOURNEYS}{body}", BOOK_001='["SC-001", "JRN-001"]')
                self.error_naming(out, "docs/prd.md", "SC-002 (should) is served by no story")
                self.no_complaint_naming(out, "defined twice")
                self.assertEqual(errors_in(out), errors_in(control), f"# {scoped}:\n{out}\n# {plain}:\n{control}")

    def test_PLAN_001_S2_r26_a_title_naming_scope_keeps_a_served_should_line_in(self):
        """Breaker round 25 on 1d108c2 (ESC-1012, MEDIUM): the PRDs of
        test_PLAN_001_S3_r26_a_title_naming_scope_does_not_hide_an_unserved_should_line with B-001 serving SC-002. The
        plan's Later line won, so B-001 got "serves SC-002, which docs/prd.md puts in Later". As with the title `# Shop
        booking`: healthy, SC-002 In in read_prd()["scope"], no "puts in Later", no "defined twice"."""
        for what, scoped, _plain, body in self.R26_TITLED:
            with self.subTest(f"{what}, titled # {scoped}: healthy, SC-002 In"):
                out = self.r17_project(f"# {scoped}\n{self.R26_JOURNEYS}{body}", BOOK_001='["SC-001", "JRN-001"]',
                                       B_001='["SC-002"]')
                self.no_complaint_naming(out, "puts in Later")
                self.no_complaint_naming(out, "defined twice")
                self.healthy(out)
                self.assertEqual(self.prd_buckets().get("SC-002"), "In")

    def test_PLAN_001_S3_r26_an_id_cited_in_another_section_does_not_move_a_plan_line(self):
        """Breaker round 25 on 1d108c2 (ESC-1013, MEDIUM, a false error from 64de52f): `## Scope` with `**In (MVP):**`
        (SC-001, must) and `**Out (explicitly):**` (SC-020), `## Roadmap` with `**Later:**` and `- [SC-010] Online
        payment`, and `## Dependencies` with `- [SC-010] needs a Stripe account`; the two last sections swapped;
        `## Acceptance criteria` instead of Dependencies; and with `## Features` and bold labels instead of a Scope
        section. The Dependencies line was loose, and "a loose line beats the plan", so SC-010 became loose and,
        unserved, the ERROR "SC-010 sits under no bucket label". Narrowed: a release-plan definition loses only to one
        inside a Scope section or under a bucket label or heading, so with BOOK-001 serving SC-001 and JRN-001 the PRD
        is healthy, nothing names SC-010, and SC-010 is Later in read_prd()["scope"]."""
        for what, text in self.r26_cited():
            with self.subTest(f"{what}: healthy, SC-010 Later"):
                out = self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]')
                self.no_complaint_naming(out, "SC-010")
                self.healthy(out)
                self.assertEqual(self.prd_buckets().get("SC-010"), "Later")

    def test_PLAN_001_S2_r26_a_story_serving_a_plan_line_cited_elsewhere_gets_the_later_error(self):
        """Breaker round 25 on 1d108c2 (ESC-1013, MEDIUM): the PRDs of
        test_PLAN_001_S3_r26_an_id_cited_in_another_section_does_not_move_a_plan_line with B-001 serving SC-010. The
        cited line made SC-010 loose, so B-001 got "serves SC-010, which sits under no bucket label". The plan line's
        bucket stands: the one ERROR is "serves SC-010, which docs/prd.md puts in Later", as
        test_PLAN_001_S2_r24_an_id_only_in_a_release_plan_keeps_its_verdict has it with no citation."""
        for what, text in self.r26_cited():
            with self.subTest(f"{what}: B-001 serving SC-010, puts in Later"):
                out = self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]', B_001='["SC-010"]')
                self.error_naming(out, "story B-001", "serves SC-010, which docs/prd.md puts in Later")
                self.assertEqual(len(errors_in(out)), 1, out)

    # ── Round 27 findings (breaker round 26 on 75c8c85), reproduced ──

    def test_PLAN_001_S3_r27_front_matter_or_a_tag_line_does_not_hide_an_unserved_should_line(self):
        """Breaker round 26 on 75c8c85 (ESC-1018, MEDIUM, ESC-1012 again): YAML front matter (`---` / `title: Shop` /
        `---`), a tag line `#prd #draft`, or both, above `# Project scope: Shop booking`, then `## Key journeys`,
        `## Roadmap` with `**Next:**` and `- [SC-002] Reminder`, and `## Features` with `**In (MVP):**` (SC-001 must,
        SC-002 should); and in Spanish above `# Documento de alcance — Reservas` with `## Hoja de ruta`. The closing
        `---` read as a setext underline and `#prd` as a level-1 heading, so the title was no longer the first heading:
        it became the Scope section again, the roadmap was "inside Scope", and its Later line hid the unserved should.
        prd_title skips the front matter and tag lines, so the verdict is the one without them: exactly the ERROR
        "SC-002 (should) is served by no story"."""
        for what, scoped, _plain, body in self.R26_TITLED[1:]:
            control = self.r17_project(f"# {scoped}\n{self.R26_JOURNEYS}{body}", BOOK_001='["SC-001", "JRN-001"]')
            with self.subTest(f"{what}, no preamble: the should-unserved error"):
                self.error_naming(control, "docs/prd.md", "SC-002 (should) is served by no story")
                self.assertEqual(len(errors_in(control)), 1, control)
            for case, preamble in self.R27_PREAMBLES:
                with self.subTest(f"{what}, {case}: the same errors as with none"):
                    out = self.r17_project(f"{preamble}# {scoped}\n{self.R26_JOURNEYS}{body}",
                                           BOOK_001='["SC-001", "JRN-001"]')
                    self.error_naming(out, "docs/prd.md", "SC-002 (should) is served by no story")
                    self.no_complaint_naming(out, "defined twice")
                    self.assertEqual(errors_in(out), errors_in(control), f"{case}:\n{out}\nnone:\n{control}")

    def test_PLAN_001_S2_r27_front_matter_or_a_tag_line_keeps_a_served_should_line_in(self):
        """Breaker round 26 on 75c8c85 (ESC-1018, MEDIUM): the PRDs of
        test_PLAN_001_S3_r27_front_matter_or_a_tag_line_does_not_hide_an_unserved_should_line with B-001 serving
        SC-002. The roadmap's Later line won, so B-001 got "serves SC-002, which docs/prd.md puts in Later". As without
        the front matter or the tag line: healthy, SC-002 In in read_prd()["scope"]."""
        for what, scoped, _plain, body in self.R26_TITLED[1:]:
            for case, preamble in self.R27_PREAMBLES:
                with self.subTest(f"{what}, {case}: healthy, SC-002 In"):
                    out = self.r17_project(f"{preamble}# {scoped}\n{self.R26_JOURNEYS}{body}",
                                           BOOK_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
                    self.no_complaint_naming(out, "puts in Later")
                    self.healthy(out)
                    self.assertEqual(self.prd_buckets().get("SC-002"), "In")

    def test_PLAN_001_S3_r27_a_scope_log_citing_a_plan_line_does_not_make_it_loose(self):
        """Breaker round 26 on 75c8c85 (ESC-980, MEDIUM, ESC-1013 again by the rule's letter): `## Scope` with
        `**In (MVP):**` (SC-001, must) and `**Out (explicitly):**` (SC-020), or `## Features` with the same bold
        labels, `## Roadmap` with `**Later:**` and `- [SC-010] Online payment`, and `## Scope changes` (or Scope
        decisions, Scope history, Scope log) with `- [SC-010] moved from In to Later on 2026-11-01`, first or last. The
        log opens no bucket, so ESC-1073 reads it as references, yet its line counted as a loose line inside a Scope
        section (ESC-1081) and beat the plan line: SC-010 was loose and, unserved, an ERROR. Such a log holds no Scope
        lines: with BOOK-001 serving SC-001 and JRN-001 the PRD is healthy, nothing names SC-010, and SC-010 is Later."""
        for scope_name, scope in (("## Scope", self.R26_SCOPE), ("## Features", self.R26_FEATURES)):
            for heading in self.R27_LOGS:
                log = f"{heading}\n- [SC-010] moved from In to Later on 2026-11-01\n"
                for where, text in (("log first", self.R23_JOURNEYS + log + scope + self.R26_ROADMAP),
                                    ("log last", self.R23_JOURNEYS + scope + self.R26_ROADMAP + log)):
                    with self.subTest(f"{scope_name}, {heading}, {where}: healthy, SC-010 Later"):
                        out = self.r17_project(text, BOOK_001='["SC-001", "JRN-001"]')
                        self.no_complaint_naming(out, "SC-010")
                        self.healthy(out)
                        self.assertEqual(self.prd_buckets().get("SC-010"), "Later")

    def test_PLAN_001_S3_r27_a_real_scope_section_with_loose_lines_still_beats_a_plan_line(self):
        """Guard for ESC-980 (ESC-1081 holds): `## Scope` with `- [SC-001] (must) Book` and `- [SC-002] (must) Remind`
        under no bucket label, `## Roadmap` with `**Next:**` and `- [SC-002] reminders in phase 2`, and a `## Scope
        changes` log citing SC-002 before or after them. The real Scope section's loose line still beats the plan:
        SC-002 is loose, so unserved it is the ERROR "SC-002 sits under no bucket label and no story serves it", next
        to A-001's loose story error for SC-001; nothing says "puts in Later"."""
        scope = "## Scope\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n"
        roadmap = "## Roadmap\n**Next:**\n- [SC-002] reminders in phase 2\n"
        log = "## Scope changes\n- [SC-002] moved from Later to In on 2026-11-01\n"
        for where, text in (("no log", self.R23_JOURNEYS + scope + roadmap),
                            ("the log first", self.R23_JOURNEYS + log + scope + roadmap),
                            ("the log last", self.R23_JOURNEYS + roadmap + scope + log)):
            with self.subTest(f"{where}: SC-002 unserved, the loose-id error"):
                out = self.r17_project(text, A_001='["SC-001", "JRN-001"]')
                self.no_complaint_naming(out, "puts in Later")
                self.assert_loose(out, served=[("A-001", "SC-001")], unserved=["SC-002"])

    def test_PLAN_001_S2_r27_a_hash_line_without_a_space_is_no_heading(self):
        """Breaker round 26 on 75c8c85 (ESC-981, LOW, older): inside `## Scope`, a line `#14 tracks the copy.` or `#2
        priority, after booking:` between the In lines (under plain `In:`) and `Later:`, or after `**In (MVP):**`'s
        first line. It was read as a level-1 heading, so it ended the Scope section and its bucket: `Later:` opened
        nothing and SC-010 became loose (a false ERROR), or SC-002 lost its In bucket. CommonMark needs a space or a
        tab after the run of `#`: the line is a paragraph, and with every In line served the PRD is healthy, SC-010
        Later and SC-002 In."""
        for hashed in self.R27_HASH_LINES:
            plain = (f"## Scope\nIn:\n- [SC-001] (must) Book\n- [SC-002] (should) Reminder\n\n{hashed}\n\nLater:\n"
                     "- [SC-010] Pay\n")
            with self.subTest(f"{hashed} before Later:: healthy, SC-010 Later"):
                out = self.r17_project(self.R23_JOURNEYS + plain, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
                self.healthy(out)
                buckets = self.prd_buckets()
                self.assertEqual((buckets.get("SC-002"), buckets.get("SC-010")), ("In", "Later"))
        bold = ("## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n\n#14 tracks the copy.\n\n- [SC-002] (should) Reminder\n"
                "**Later:**\n- [SC-010] Pay\n")
        with self.subTest("#14 tracks the copy. between bold In lines: healthy, SC-002 In"):
            out = self.r17_project(self.R23_JOURNEYS + bold, A_001='["SC-001", "JRN-001"]', B_001='["SC-002"]')
            self.healthy(out)
            buckets = self.prd_buckets()
            self.assertEqual((buckets.get("SC-002"), buckets.get("SC-010")), ("In", "Later"))

    # ── S5: vague words don't pass in the PRD ──

    def test_PLAN_001_S5_a_vague_phrase_in_the_prd_is_an_error(self):
        self.base()
        for phrase in ("user-friendly", "best practices", "amigable"):
            with self.subTest(phrase):
                self.prd(old="Book a slot — for the client", new=f"Book a slot, {phrase} — for the client")
                self.error_naming(self.doctor(), "docs/prd.md", phrase)
        self.prd(old="## Scope\n", new="## Scope\n<!-- not user-friendly yet: a comment -->\n")
        self.healthy(self.doctor())


if __name__ == "__main__":
    unittest.main()
