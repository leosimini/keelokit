"""PLAN-002: quality targets (NFR-nnn) proven by tests (QUAL-1) and journeys walked by a test (JRN-1): the tests from
breaker round 9 on that hold no skip, only or fixme fixture text. tests/test_doctor_quality.py holds the rest and the
fixture; one file outweighed a CI shard, so it is split along its tests (HARN-042).
Run: python3 -m unittest tests.test_doctor_quality_more -q"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The fixture and its base class, which has no tests of its own, so none of them runs twice.
from test_doctor_quality import (  # noqa: E402
    CONSTRAINTS_PATH, DOCTOR, JRN_TEST, NFR_1, NFR_2, NFR_3, QUAL_TEST, REPO, QualityDoctorBase, errors_in)


class QualityDoctorMoreTest(QualityDoctorBase):
    """QualityDoctorTest's tests from breaker round 9 on that hold no skip, only or fixme fixture text, on its fixture
    (QualityDoctorBase)."""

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

    # ── Breaker round 13 ──

    def test_PLAN_002_S2_r13_a_bracket_with_checks_after_it_is_an_annotation(self):
        """Breaker round 13 (ESC-1050): a short uppercase bracket inside a check list (`(P1)`, `(P95)`, `(Q4)`, a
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
        """Breaker round 13 (ESC-1050): `monitor (P1) and test (S1)`, `monitor (P95) and test (S1)`,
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

    def test_PLAN_002_S2_r14_a_check_list_wrapped_at_a_bracket_is_read_whole(self):
        """Breaker round 14 (ESC-1056): a check list hard-wrapped at a bracket lost its rest, and a wrap inside a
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
        """Breaker round 14 (ESC-1056): the check lists wrapped at a bracket read as monitor (or review) only, so QUAL-1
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

    # ── Breaker round 19 ──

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
        decision (2026-12-05, after breaker round 22, ESC-1061 to ESC-1063) replaced that rule and this test's old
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
        """Breaker round 21 (ESC-1058): `Uptime 99.9%, check: (TBD)` went on on the next line, as the ESC-892 rule lets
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
        """Breaker round 21 (ESC-897 to ESC-899 and ESC-1058): both doctor copies read each case alike; the coordinator's own cases
        read as given. Leo's fail-safe decision (2026-12-05, after breaker round 22, ESC-1061 to ESC-1063) replaced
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
                  ("ESC-1058 check: (TBD)", f"{self.R21_TBD}\n  Grafana check: monitor\n", "NFR-001", error),
                  ("ESC-1058 check: (TBD), lazy", f"{self.R21_TBD}\nGrafana check: monitor\n", "NFR-001", error),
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
        check; Leo's fail-safe decision (2026-12-05, after breaker round 22, ESC-1061 to ESC-1063) replaced that: the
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

    def test_PLAN_002_S2_r22_a_note_never_stands_in_for_a_misspelled_or_placeholder_check(self):
        """Breaker round 22 (ESC-1061, a regression from ESC-899): with "the first dash-led check with a known word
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
        """Breaker round 22 (ESC-1062): ESC-899's prose shape, `Payment webhooks are idempotent - check: no double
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
        """Breaker round 22 (ESC-1063), end to end: a done story listing NFR-001 with no test citing it. Of two known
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
        """Breaker round 22 (ESC-1061 to ESC-1063): both doctor copies read each case alike. A placeholder or misspelled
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

    def test_PLAN_002_S2_r23_brackets_struck_text_and_check_words_never_supply_the_number(self):
        """Breaker round 23 (ESC-921, a regression from ESC-1062): once the number was read from the target's whole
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
        """Breaker round 26 (ESC-1071): `see ESC-012`, `as BOOK-004 says`, `as https://status.example.com/slo2 says` and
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


if __name__ == "__main__":
    unittest.main()
