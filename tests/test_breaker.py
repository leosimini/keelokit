"""HARN-021: a risky story closes only after cold breaker rounds, recorded in its file (`## Breaker rounds`) and
checked by `ledger.py check` (BREAKER_MISSING, BREAKER_UNRESOLVED, BREAKER_CONFIG, BREAKER_BAD_ENTRY).
Run: python3 -m unittest tests.test_breaker  (from the repo root, or `discover -s tests`)

Everything runs against real git with local remotes, as tests/test_ledger.py does (its GitRepo)."""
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

import test_ledger
from test_ledger import LEDGER, GitRepo, LedgerCase

ROOT = Path(__file__).resolve().parents[1]
RISKY = ".keelokit/risky.toml"
RISKY_TOML = ('rounds = 3\ndimensions = ["security"]\n'
              'paths = [".keelokit/bin/**", "scripts/verify.sh", "**/migrations/**"]\n')
PR_ENV = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main", "CI": "true"}


def story(sid: str, touches: tuple = ("apps/web/page.ts",), dimensions: tuple = ("logic",), risky: str | None = None,
          rounds: str | None = None) -> str:
    """A story file; `rounds`: the lines under `## Breaker rounds` (None: no such section)."""
    t = ", ".join(json.dumps(p) for p in touches)
    d = ", ".join(json.dumps(x) for x in dimensions)
    extra = f"risky = {risky}\n" if risky is not None else ""
    text = (f'+++\nid = "{sid}"\nepic = "{sid.split("-")[0]}"\ntitle = "Title of {sid}"\nwave = 1\n'
            f'depends_on = []\ntouches = [{t}]\ndimensions = [{d}]\n{extra}+++\n# Title of {sid}\n\n'
            '```gherkin\nScenario: [S1] works\n```\n')
    if rounds is not None:
        text += "\n## Breaker rounds\n" + rounds
    return text


def path_of(sid: str) -> str:
    return f"backlog/stories/{sid}-s.md"


def round_line(n: int, head: str, result: str = "clean") -> str:
    return f"- Round {n} · head {head} · {result}\n"


HEAD = "a" * 40
PLACEHOLDERS = ("a" * 40, "b" * 40, *(str(n) * 40 for n in range(10)))


def harness(repo: GitRepo, message: str, files: dict) -> str:
    """A commit of `files`, harness files included (`git add -f`: /.keelokit/ is excluded in GitRepo)."""
    for rel, text in files.items():
        repo.write(rel, text)
    repo.git("add", "-A")
    repo.git("add", "-f", *files)
    repo.git("commit", "-q", "-m", message, when=repo.next_date())
    return repo.sha()


class BreakerCase(LedgerCase):
    def project(self, stories: dict, risky: str | None = RISKY_TOML, since_first: bool = True) -> GitRepo:
        """A published trunk: the stories planned, the adoption commit (`[ledger] since`, in the work tree's
        state.toml), then risky.toml committed (when given). Nothing is closed yet."""
        self.repos = getattr(self, "repos", 0) + 1
        repo = GitRepo(self.tmp, name=f"work{self.repos}")
        repo.commit("docs: plan\n\nNo-story: docs", {path_of(sid): text for sid, text in stories.items()})
        since = repo.commit("chore: adopt the ledger\n\nNo-story: harness")
        if risky is not None:
            self.added = harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: risky})
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        self.since = since
        return repo

    def close(self, repo: GitRepo, sid: str, files: dict | None = None, rounds: str | None = None,
              publish: bool = True) -> str:
        """The story's Story: commit on the trunk; `rounds` rewrites its file with that section first."""
        files = dict(files or {})
        if rounds is not None:
            # A story built as build-story says: its changes in a Part-of: commit, the round on that head, then the
            # Story: commit that records the round. Placeholder heads (HEAD, "b" * 40, "1" * 40, …) become that head:
            # since HARN-022 a round counts only when its head is a commit the close reaches (ESC-371) and the last
            # clean one reaches every risky commit of the story, the Story: commit included (round 5, 6a).
            work = {k: v for k, v in files.items() if k != path_of(sid)}
            if work:
                repo.commit(f"feat: {sid} work\n\nPart-of: {sid}", work)
                files = {k: v for k, v in files.items() if k == path_of(sid)}
            for ph in PLACEHOLDERS:
                rounds = rounds.replace(f"head {ph} ", f"head {repo.sha()} ")
            current = (repo.path / path_of(sid)).read_text()
            files[path_of(sid)] = current.split("\n## Breaker rounds\n")[0] + "\n## Breaker rounds\n" + rounds
        sha = repo.commit(f"feat: {sid}\n\nWhat was decided.\n\nStory: {sid}", files)
        if publish:
            repo.publish()
        return sha

    def check(self, repo: GitRepo, *args: str, env: dict | None = None) -> tuple[int, list[dict]]:
        r = repo.ledger("check", "--json", *args, extra_env=env)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        diffs = json.loads(r.stdout)["diffs"]
        self.assertEqual(r.returncode, 1 if any(d["level"] == "error" for d in diffs) else 0, diffs)
        return r.returncode, diffs

    @staticmethod
    def breaker(diffs: list[dict]) -> list[tuple[str, str, str]]:
        """(level, code, the story the detail names first) of each BREAKER_* difference."""
        found = []
        for d in diffs:
            if d["code"].startswith("BREAKER_"):
                m = re.search(r"[A-Z][A-Z0-9]*-[0-9]+", d["detail"])
                found.append((d["level"], d["code"], m.group(0) if m else ""))
        return found


class BreakerRiskyTest(BreakerCase):
    """S1: what makes a story risky."""

    def test_HARN_021_S1_risky_by_front_matter_dimension_touch_or_a_commit_path(self):
        stories = {
            "AUTH-001": story("AUTH-001", risky="true"),
            "AUTH-002": story("AUTH-002", dimensions=("logic", "security")),
            "AUTH-003": story("AUTH-003", touches=(".keelokit/bin/guard.py",)),
            "AUTH-004": story("AUTH-004", touches=("scripts",)),            # a directory that holds a risky file
            "AUTH-005": story("AUTH-005", touches=("apps/api/**",)),        # a glob that can hold migrations/
            "AUTH-006": story("AUTH-006", touches=("apps/web/a.ts",)),      # its commit changes a migration
            "AUTH-007": story("AUTH-007", touches=("docs/guide.md",)),      # nothing risky
            "AUTH-008": story("AUTH-008", dimensions=("security",), risky="false"),  # cannot opt out
            "AUTH-009": story("AUTH-009", touches=("apps/api/db/migrations/0002.sql",)),
        }
        repo = self.project(stories)
        for sid in stories:
            files = {"apps/api/db/migrations/0001.sql": "create table t();\n"} if sid == "AUTH-006" else None
            self.close(repo, sid, files, publish=False)
        repo.publish()
        code, diffs = self.check(repo)
        missing = {s for level, c, s in self.breaker(diffs) if c == "BREAKER_MISSING" and level == "error"}
        self.assertEqual(missing, {"AUTH-001", "AUTH-002", "AUTH-003", "AUTH-004", "AUTH-005", "AUTH-006",
                                   "AUTH-008", "AUTH-009"})
        self.assertEqual(code, 1)

    def test_HARN_021_S1_ledger_risky_says_whether_and_why_and_the_cap(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/ledger.py",)),
                             "AUTH-002": story("AUTH-002", touches=("docs/a.md",))})
        r = repo.ledger("risky", "AUTH-001")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"AUTH-001: risky")
        self.assertIn(".keelokit/bin/**", r.stdout)
        self.assertIn("3", r.stdout)
        r = repo.ledger("risky", "AUTH-002")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("AUTH-002: not risky", r.stdout)
        self.assertEqual(repo.ledger("risky", "NOPE-404").returncode, 2)

    def test_HARN_021_S1_ledger_risky_reads_what_the_branch_changes(self):
        """A story whose touches say nothing risky, on a branch whose commits change a risky path."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("apps/web/a.ts",))})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("wip\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo\n"})
        r = repo.ledger("risky", "AUTH-001")
        self.assertIn("AUTH-001: risky", r.stdout)
        self.assertIn("scripts/verify.sh", r.stdout)


class BreakerTemplateTest(unittest.TestCase):
    """S2: the template's defaults, owned by the product."""

    def test_HARN_021_S2_the_template_ships_defaults_the_product_owns(self):
        data = tomllib.loads((ROOT / "template/.keelokit/risky.toml").read_text())
        self.assertEqual(data["rounds"], 3)
        self.assertTrue({"security", "auth", "integrity", "data"} <= set(data["dimensions"]))
        paths = data["paths"]
        for needle in (".githooks/", ".github/workflows/", ".keelokit/bin/", "scripts/", "migrations/", "auth/"):
            with self.subTest(needle=needle):
                self.assertTrue(any(needle in p for p in paths), paths)
        text = (ROOT / "copier.yml").read_text()
        skip = text[text.index("_skip_if_exists:"):]
        self.assertIn(".keelokit/risky.toml", re.findall(r"^\s*- (\.keelokit/[^\s#]+)", skip, re.M))
        own = tomllib.loads((ROOT / ".keelokit/risky.toml").read_text())
        self.assertIn(".keelokit/bin/**", own["paths"], "this repo's own file names its own risky code")

    def test_HARN_021_S2_the_two_ledger_copies_are_identical(self):
        self.assertEqual((ROOT / ".keelokit/bin/ledger.py").read_bytes(), LEDGER.read_bytes())


class BreakerMissingTest(BreakerCase):
    """S3: a risky story closed with no round."""

    def test_HARN_021_S3_a_risky_story_closed_with_no_round_is_an_error(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                             "AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",), rounds="")})
        self.close(repo, "AUTH-001", publish=False)
        self.close(repo, "AUTH-002")
        code, diffs = self.check(repo)
        self.assertEqual(code, 1)
        self.assertEqual(sorted(self.breaker(diffs)), [("error", "BREAKER_MISSING", "AUTH-001"),
                                                       ("error", "BREAKER_MISSING", "AUTH-002")])
        detail = next(d["detail"] for d in diffs if d["code"] == "BREAKER_MISSING")
        self.assertIn("scripts/verify.sh", detail)
        self.assertIn("## Breaker rounds", detail)

    def test_HARN_021_S3_recording_the_rounds_later_on_the_trunk_clears_it(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        close = self.close(repo, "AUTH-001")
        self.assertEqual(self.check(repo)[0], 1)
        repo.commit("docs: AUTH-001's rounds\n\nPart-of: AUTH-001",
                    {path_of("AUTH-001"): story("AUTH-001", touches=("scripts/verify.sh",),
                                                rounds=round_line(1, close))})
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [])

    def test_HARN_021_S3_a_reverted_close_is_not_closed(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        sha = self.close(repo, "AUTH-001", publish=False)
        repo.git("revert", "--no-edit", sha, when=repo.next_date())
        repo.git("commit", "-q", "--amend", "-m", f"Revert\n\nThis reverts commit {sha}.\n\nPart-of: AUTH-001")
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [])


class BreakerRoundsTest(BreakerCase):
    """S4: the last round decides."""

    def run_rounds(self, rounds: str) -> list[tuple[str, str, str]]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
        self.close(repo, "AUTH-001", rounds=rounds)
        return self.breaker(self.check(repo)[1])

    def test_HARN_021_S4_a_clean_last_round_passes(self):
        rounds = round_line(1, "b" * 40, "2 findings: ESC-1, ESC-2 · fixed in 1234567") + round_line(2, HEAD)
        self.assertEqual(self.run_rounds(rounds), [])

    def test_HARN_021_S4_details_under_a_round_are_allowed(self):
        rounds = round_line(1, HEAD) + "  The attacks run: 12, none reproduced.\n\n  More detail.\n"
        self.assertEqual(self.run_rounds(rounds), [])

    def test_HARN_021_S4_findings_left_without_a_decision_warn(self):
        rounds = round_line(1, "b" * 40, "1 finding: ESC-9 · fixed") + round_line(2, HEAD, "1 finding: ESC-10 open")
        self.assertEqual(self.run_rounds(rounds), [("warning", "BREAKER_UNRESOLVED", "AUTH-001")])

    def test_HARN_021_S4_a_person_decision_after_the_last_round_clears_it(self):
        rounds = (round_line(1, HEAD, "1 finding: ESC-10 open")
                  + "- Decision · Leo · 2026-11-25 · land it; ESC-10 goes to HARN-099\n")
        self.assertEqual(self.run_rounds(rounds), [])

    def test_HARN_021_S4_a_decision_before_the_last_round_does_not_count(self):
        rounds = (round_line(1, "b" * 40, "1 finding open") + "- Decision · Leo · 2026-11-25 · one more round\n"
                  + round_line(2, HEAD, "1 finding: ESC-11 open"))
        self.assertEqual(self.run_rounds(rounds), [("warning", "BREAKER_UNRESOLVED", "AUTH-001")])

    def test_HARN_021_S4_a_decision_by_an_agent_is_no_decision(self):
        rounds = round_line(1, HEAD, "1 finding open") + "- Decision · Claude · 2026-11-25 · fine as it is\n"
        found = self.run_rounds(rounds)
        self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), found)
        self.assertIn(("warning", "BREAKER_BAD_ENTRY", "AUTH-001"), found)

    def test_HARN_021_S4_clean_means_clean(self):
        for result in ("clean-ish: 2 findings left", "clean but ESC-3 open", "not clean"):
            with self.subTest(result=result):
                self.assertEqual(self.run_rounds(round_line(1, HEAD, result)),
                                 [("warning", "BREAKER_UNRESOLVED", "AUTH-001")])


class BreakerHistoryTest(BreakerCase):
    """S5: existing history is not flagged."""

    def test_HARN_021_S5_stories_closed_before_risky_toml_arrived_are_exempt(self):
        stories = {"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                   "AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",))}
        repo = self.project(stories, risky=None)
        self.close(repo, "AUTH-001")
        self.assertEqual(self.breaker(self.check(repo)[1]), [], "no risky.toml: no rule")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        self.close(repo, "AUTH-002")
        before = (repo.path / path_of("AUTH-001")).read_text()
        self.assertEqual(self.breaker(self.check(repo)[1]), [("error", "BREAKER_MISSING", "AUTH-002")])
        self.assertEqual((repo.path / path_of("AUTH-001")).read_text(), before, "no story file is edited")

    def test_HARN_021_S5_a_branch_forked_before_risky_toml_and_merged_after_is_checked(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))}, risky=None)
        repo.git("checkout", "-q", "-b", "old")
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
        repo.git("checkout", "-q", "main")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.merge("old", "Merge pull request #3 from x/old")
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [("error", "BREAKER_MISSING", "AUTH-001")])

    def test_HARN_021_S5_risky_toml_since_exempts_up_to_that_commit(self):
        stories = {"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                   "AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",))}
        # Since ESC-340 only the first version's `since` counts: it names work already done on a branch that lands
        # after the file (an adopted project's start); a story closed after that is judged.
        repo = self.project(stories, risky=None)
        repo.git("checkout", "-q", "-b", "old")
        first = repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
        repo.git("checkout", "-q", "main")
        harness(repo, "chore: the rule from here\n\nNo-story: harness", {RISKY: f'since = "{first}"\n' + RISKY_TOML})
        repo.merge("old", "Merge pull request #2 from x/old")
        repo.publish()
        self.close(repo, "AUTH-002")
        self.assertEqual(self.breaker(self.check(repo)[1]), [("error", "BREAKER_MISSING", "AUTH-002")])

    def test_HARN_021_S5_a_since_that_names_no_commit_exempts_nothing_and_warns(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))},
                            risky='since = "' + "f" * 40 + '"\n' + RISKY_TOML)
        self.close(repo, "AUTH-001")
        found = self.breaker(self.check(repo)[1])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)
        self.assertIn("BREAKER_CONFIG", [c for _, c, _ in found])

    def test_HARN_021_S5_before_ledger_since_is_exempt(self):
        repo = GitRepo(self.tmp)
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001", touches=("scripts/x",))})
        harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: 'paths = ["scripts/**"]\n'})
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
        since = repo.commit("chore: adopt\n\nNo-story: harness")
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\n')
        self.assertEqual(self.breaker(self.check(repo)[1]), [])
        repo.state("[ledger]\n")  # without [ledger] since the rule holds from risky.toml's arrival (ESC-313)
        self.assertEqual(self.breaker(self.check(repo)[1]), [("error", "BREAKER_MISSING", "AUTH-001")])


class BreakerPullRequestTest(BreakerCase):
    """S6: a pull request is judged as it would land, by the base's rules."""

    def pull_request(self, repo: GitRepo, branch: str, number: int = 7) -> GitRepo:
        """What actions/checkout does for a pull request: every branch, then GitHub's merge, detached."""
        main, tip = repo.sha("origin/main"), repo.sha(f"origin/{branch}")
        state = (repo.path / ".keelokit/state.toml").read_text()  # the work tree's, before the checkouts
        repo.git("checkout", "-q", "--detach", main)
        repo.git("merge", "-q", "--no-ff", "-m", f"Merge {tip} into {main}", tip, when=repo.next_date())
        repo.git("push", "-q", "origin", f"HEAD:refs/pull/{number}/merge")
        repo.git("checkout", "-q", "main")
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
        return clone

    def branch(self, repo: GitRepo, sid: str, files: dict, harness_files: dict | None = None) -> None:
        repo.git("checkout", "-q", "-b", "feature")
        if harness_files:
            harness(repo, f"chore: loosen\n\nPart-of: {sid}", harness_files)
        repo.commit(f"feat: {sid}\n\nWhy.\n\nStory: {sid}", files)
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")

    def test_HARN_021_S6_a_pull_request_closing_a_risky_story_without_rounds_fails(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.branch(repo, "AUTH-001", {"scripts/verify.sh": "echo\n"})
        code, diffs = self.check(self.pull_request(repo, "feature"), "--ci", env=PR_ENV)
        self.assertEqual(code, 1)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S6_a_pull_request_that_loosens_the_rules_is_judged_by_the_base(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.branch(repo, "AUTH-001", {path_of("AUTH-001"): story("AUTH-001", touches=("docs/a.md",)),
                                       "scripts/verify.sh": "echo\n"},
                    harness_files={RISKY: "paths = []\ndimensions = []\n"})
        code, diffs = self.check(self.pull_request(repo, "feature"), "--ci", env=PR_ENV)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S6_a_pull_request_with_its_rounds_passes(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.branch(repo, "AUTH-001", {path_of("AUTH-001"): story("AUTH-001", touches=("scripts/verify.sh",),
                                                                  rounds=round_line(1, repo.sha()))})
        code, diffs = self.check(self.pull_request(repo, "feature"), "--ci", env=PR_ENV)
        self.assertEqual(self.breaker(diffs), [])

    def test_HARN_021_S6_rules_ref_reads_risky_toml_from_that_commit(self):
        """Since HARN-025 the rules in force come from REV's history: a close REV's history holds was judged by the
        version it landed under, and one REV does not hold by REV's file."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                             "AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",))},
                            risky="paths = []\n")
        self.close(repo, "AUTH-001")
        repo.git("checkout", "-q", "-b", "rules")
        # --rules-ref reads [ledger] from REV's committed state.toml too (LEDGER-013), so REV commits it.
        rules = harness(repo, "chore: stricter\n\nNo-story: harness",
                        {RISKY: RISKY_TOML, ".keelokit/state.toml": f'[ledger]\nsince = "{self.since}"\n'})
        repo.git("checkout", "-q", "main")
        self.close(repo, "AUTH-002")
        self.assertEqual(self.breaker(self.check(repo)[1]), [])
        found = self.breaker(self.check(repo, "--rules-ref", rules)[1])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-002"), found)
        self.assertNotIn(("error", "BREAKER_MISSING", "AUTH-001"), found)


class BreakerBrokenTest(BreakerCase):
    """S7: a broken record fails closed."""

    def test_HARN_021_S7_a_risky_toml_that_is_not_toml_makes_every_closed_story_risky(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("docs/a.md",))}, risky="paths = [\n")
        self.close(repo, "AUTH-001")
        code, diffs = self.check(repo)
        found = self.breaker(diffs)
        self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in found if lvl == "error"])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)

    def test_HARN_021_S7_wrong_types_are_a_config_error(self):
        for bad in ('rounds = "three"\n', "rounds = 0\n", 'paths = "scripts/**"\n', "paths = [1]\n",
                    'dimensions = "security"\n', "since = 12\n"):
            with self.subTest(bad=bad):
                self.repos = getattr(self, "repos", 0) + 1
                repo = GitRepo(self.tmp, name=f"work{self.repos}")
                repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001")})
                since = repo.commit("chore: adopt\n\nNo-story: harness")
                harness(repo, "chore: risky\n\nNo-story: harness", {RISKY: bad})
                repo.publish()
                repo.state(f'[ledger]\nsince = "{since}"\n')
                code, diffs = self.check(repo)
                self.assertIn(("error", "BREAKER_CONFIG", ""), [(l, c, "") for l, c, _ in self.breaker(diffs)])

    def test_HARN_021_S7_an_entry_that_is_no_round_nor_decision_warns(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.close(repo, "AUTH-001", rounds=round_line(1, HEAD) + "- Round two was clean too\n")
        self.assertEqual(self.breaker(self.check(repo)[1]), [("warning", "BREAKER_BAD_ENTRY", "AUTH-001")])

    def test_HARN_021_S7_a_round_with_a_short_head_is_no_round(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.close(repo, "AUTH-001", rounds=round_line(1, "abc12"))  # under 7 hex digits: no head
        found = self.breaker(self.check(repo)[1])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)
        self.assertIn(("warning", "BREAKER_BAD_ENTRY", "AUTH-001"), found)

    def test_HARN_021_S7_a_rounds_heading_inside_a_code_fence_is_no_record(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        text = story("AUTH-001", touches=("scripts/verify.sh",)) + "\n```\n## Breaker rounds\n" + round_line(1, HEAD) + "```\n"
        self.close(repo, "AUTH-001", {path_of("AUTH-001"): text})
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))


class BreakerProcessTextTest(unittest.TestCase):
    """S8: the build runs the loop (the skill and the agent say so)."""

    def test_HARN_021_S8_the_skill_and_the_breaker_agent_describe_the_cold_loop(self):
        skill = (ROOT / "skills/build-story/SKILL.md").read_text()
        agent = (ROOT / "agents/breaker.md").read_text()
        for text, needles in ((skill, ["ledger.py risky", "cold", "new breaker", "reproduced", "fails before",
                                       "## Breaker rounds", "- Round <n> · head <sha>", "Decision", "rounds",
                                       "BREAKER_MISSING", "never the builder's"]),
                              (agent, ["Mode C", "cold", "reproduced", "repro", "never"])):
            for needle in needles:
                with self.subTest(needle=needle):
                    self.assertIn(needle.lower(), text.lower())

    def test_HARN_021_S8_the_generated_project_is_told(self):
        for rel in ("template/.keelokit/harness/execution-protocol.md", "template/AGENTS.md.jinja", "docs/design.md",
                    "docs/ledger.md"):
            with self.subTest(rel=rel):
                text = (ROOT / rel).read_text()
                self.assertIn("risky.toml", text)
                self.assertIn("Breaker rounds", text)


class BreakerRound1Test(BreakerCase):
    """Breaker round 1 (ESC-311..315): each finding reproduced as a failing test first."""

    def test_HARN_021_S5_a_side_branch_that_adds_its_own_risky_toml_exempts_nothing_ESC_311(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))}, risky=None)
        repo.git("checkout", "-q", "-b", "side")
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
        harness(repo, "chore: my own rules\n\nPart-of: AUTH-001", {RISKY: RISKY_TOML + "# the side's\n"})
        repo.git("checkout", "-q", "main")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.git("merge", "-q", "--no-ff", "--no-commit", "side", check=False)
        harness(repo, "Merge pull request #4 from x/side", {RISKY: RISKY_TOML + "# both\n"})  # differs from both
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S5_deleting_and_re_adding_risky_toml_exempts_nothing_ESC_311(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))})
        self.close(repo, "AUTH-001")
        repo.git("rm", "-q", RISKY)
        repo.git("commit", "-q", "-m", "chore: drop\n\nNo-story: harness", when=repo.next_date())
        harness(repo, "chore: back\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S6_a_pull_request_that_changes_the_ledger_settings_is_still_judged_ESC_312(self):
        for setting in ('stories = "elsewhere/*.md"\n', 'id_from = "filename"\n',
                        f'since = "SELF"\n'):
            with self.subTest(setting=setting):
                repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))})
                repo.git("checkout", "-q", "-b", "feature")
                text = f'[ledger]\nenforce = "warn"\n' + (setting if "SELF" not in setting else "")
                harness(repo, "chore: tune ledger\n\nPart-of: AUTH-001", {".keelokit/state.toml": text})
                repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
                if "SELF" in setting:
                    harness(repo, "chore: since\n\nPart-of: AUTH-001",
                            {".keelokit/state.toml": text + f'since = "{repo.sha()}"\n'})
                repo.git("push", "-q", "origin", "feature")
                repo.git("checkout", "-q", "main")
                repo.state(f'[ledger]\nsince = "{self.since}"\n')
                clone = BreakerPullRequestTest.pull_request(self, repo, "feature", number=len(setting))
                clone.git("checkout", "-q", "--", ".keelokit/state.toml")  # the CI reads the PR's own file
                code, diffs = self.check(clone, "--ci", env=PR_ENV)
                self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))
                self.assertEqual(code, 1)

    def test_HARN_021_S5_without_ledger_since_the_rule_holds_from_risky_toml_ESC_313(self):
        for since in (None, "HEAD"):
            with self.subTest(since=since):
                repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))})
                repo.state("[ledger]\n" + (f'since = "{since}"\n' if since else ""))
                self.close(repo, "AUTH-001")
                self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S4_only_a_listed_decider_decides_ESC_314(self):
        rules = RISKY_TOML + 'deciders = ["Leo"]\n'
        for name, ok in (("Leo", True), ("leo", True), ("subagent", False), ("Opus 5.5", False),
                         ("ClaudeCode", False), ("Someone", False)):
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))}, risky=rules)
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                found = self.breaker(self.check(repo)[1])
                self.assertEqual(("warning", "BREAKER_UNRESOLVED", "AUTH-001") in found, not ok, found)

    def test_HARN_021_S4_without_deciders_agent_like_names_are_no_decision_ESC_314(self):
        for name in ("subagent", "ClaudeCode", "the agents", "Opus 5.5", "claude_code", "Breaker2", "Sonnet"):
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S7_a_risky_toml_that_is_a_symlink_fails_closed_ESC_315(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("docs/a.md",))}, risky=None)
        repo.write("rules.toml", RISKY_TOML)
        (repo.path / ".keelokit").mkdir(exist_ok=True)
        (repo.path / RISKY).symlink_to("../rules.toml")
        repo.git("add", "-A")
        repo.git("add", "-f", RISKY)
        repo.git("commit", "-q", "-m", "chore: risky via a link\n\nNo-story: harness", when=repo.next_date())
        self.close(repo, "AUTH-001")
        found = self.breaker(self.check(repo)[1])
        self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in found if lvl == "error"])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)


class BreakerRound2Test(BreakerCase):
    """Breaker round 2 (ESC-316..322): each finding reproduced as a failing test first."""

    def test_HARN_021_S3_a_story_file_deleted_or_broken_after_the_close_is_still_judged_ESC_316(self):
        for how in ("delete", "move", "break"):
            with self.subTest(how=how):
                repo = self.project({"AUTH-001": story("AUTH-001")})
                repo.state(f'[ledger]\nsince = "{self.since}"\nenforce = "warn"\n')
                self.close(repo, "AUTH-001", {"scripts/verify.sh": "echo\n"}, publish=False)
                if how == "delete":
                    repo.git("rm", "-q", path_of("AUTH-001"))
                    repo.git("commit", "-q", "-m", "docs: tidy\n\nNo-story: docs", when=repo.next_date())
                elif how == "move":
                    repo.git("mv", path_of("AUTH-001"), "AUTH-001.md")
                    repo.git("commit", "-q", "-m", "docs: tidy\n\nNo-story: docs", when=repo.next_date())
                else:
                    repo.commit("docs: tidy\n\nNo-story: docs", {path_of("AUTH-001"): "+++\nid = \n+++\n"})
                repo.publish()
                code, diffs = self.check(repo)
                self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))
                self.assertEqual(code, 1)

    def test_HARN_021_S6_a_pull_request_cannot_move_the_trunk_it_is_judged_on_ESC_317(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))})
        state = f'[ledger]\nsince = "{self.since}"\n'
        harness(repo, "chore: commit the settings\n\nNo-story: harness", {".keelokit/state.toml": state})
        repo.git("push", "-q", "origin", "main:release")
        repo.publish()
        repo.git("checkout", "-q", "-b", "feature")
        harness(repo, "chore: trunk\n\nPart-of: AUTH-001", {".keelokit/state.toml": state + 'trunk = "release"\n'})
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001")
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        clone = BreakerPullRequestTest.pull_request(self, repo, "feature")
        clone.git("checkout", "-q", "--", ".keelokit/state.toml")  # the CI reads the PR's own file
        code, diffs = self.check(clone, "--ci", env=PR_ENV)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S5_a_story_closed_beside_the_side_branch_that_brought_risky_toml_is_judged_ESC_318_ESC_398(self):
        """ESC-318 exempted a close that reached the trunk before the merge that brought risky.toml. That order is the
        trunk's first-parent arrival, which a fast-forward landing rewrites (ESC-398): only an ancestor of the commit
        that added risky.toml is exempt now (coordinator, 2026-11-28), so a close made beside it is judged."""
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))}, risky=None)
        repo.git("checkout", "-q", "-b", "side")
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.git("checkout", "-q", "main")
        self.close(repo, "AUTH-001", publish=False)
        repo.merge("side", "Merge pull request #5 from x/side")
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [("error", "BREAKER_MISSING", "AUTH-001")])

    def test_HARN_021_S1_ledger_risky_reads_the_storys_commits_on_the_trunk_ESC_319(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        repo.commit("wip\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo\n"})
        repo.publish()
        repo.git("checkout", "-q", "-b", "finish")
        r = repo.ledger("risky", "AUTH-001")
        self.assertIn("AUTH-001: risky", r.stdout)

    def test_HARN_021_S1_more_model_names_are_no_decision_ESC_320(self):
        for name in ("Grok", "DeepSeek", "Llama 3", "Devin", "Mistral", "Qwen"):
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S1_a_dimension_as_a_string_or_in_capitals_still_counts_ESC_321(self):
        for dims in ('"security"', '["Security"]'):
            with self.subTest(dims=dims):
                text = story("AUTH-001").replace('dimensions = ["logic"]', f"dimensions = {dims}")
                repo = self.project({"AUTH-001": text})
                self.close(repo, "AUTH-001")
                self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S7_an_unknown_key_in_risky_toml_is_a_config_error_ESC_322(self):
        for text in ('[risky]\npaths = ["scripts/**"]\n', 'path = ["scripts/**"]\n'):
            with self.subTest(text=text):
                repo = self.project({"AUTH-001": story("AUTH-001")}, risky=text)
                self.close(repo, "AUTH-001")
                found = self.breaker(self.check(repo)[1])
                self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in found if lvl == "error"])

    def test_HARN_021_S3_check_asks_git_for_the_risky_paths_never_every_commits_files_ESC_323(self):
        """At 20k commits listing every closing commit's files took 36 s (round 2): git filters by the paths."""
        import os
        import shutil
        repo = self.project({"AUTH-001": story("AUTH-001")})
        for n in range(5):
            repo.commit(f"wip {n}\n\nPart-of: AUTH-001", {f"apps/web/{n}.ts": "x\n"})
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "echo\n"})
        shim = self.tmp / "shim"
        shim.mkdir()
        log = self.tmp / "git.log"
        real = shutil.which("git")
        (shim / "git").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexec "{real}" "$@"\n')
        (shim / "git").chmod(0o755)
        r = repo.ledger("check", "--json", path=f"{shim}:{os.environ['PATH']}")
        self.assertIn("BREAKER_MISSING", r.stdout)
        calls = log.read_text().splitlines()
        # A file list only ever comes from git filtered by risky.toml's paths (merges' own resolutions, ESC-333).
        self.assertFalse([c for c in calls if "--name-only" in c and " -- :(glob)" not in c], calls)


class BreakerRound3Test(BreakerCase):
    """Breaker round 3 (ESC-324..330): each finding reproduced as a failing test first."""

    def test_HARN_021_S3_a_second_file_with_the_same_id_does_not_shadow_the_risky_one_ESC_324(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))})
        self.close(repo, "AUTH-001", {"backlog/stories/AUTH-001-a.md": story("AUTH-001")})
        found = self.breaker(self.check(repo)[1])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)

    def test_HARN_021_S3_a_commit_of_the_story_before_the_rule_still_makes_it_risky_ESC_325(self):
        repo = self.project({"AUTH-001": story("AUTH-001")}, risky=None)
        repo.commit("wip\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo\n"})
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        self.close(repo, "AUTH-001")
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S6_a_pull_request_reads_the_storys_commits_already_on_the_trunk_ESC_326(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        repo.commit("wip\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo\n"})
        repo.publish()
        BreakerPullRequestTest.branch(self, repo, "AUTH-001", {"apps/web/a.ts": "x\n"})
        code, diffs = self.check(BreakerPullRequestTest.pull_request(self, repo, "feature"), "--ci", env=PR_ENV)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S6_rewriting_the_front_matter_while_closing_does_not_opt_out_ESC_327(self):
        planned = story("AUTH-001", touches=(".keelokit/bin/guard.py",), dimensions=("security",))
        tame = story("AUTH-001", touches=("docs/a.md",))
        repo = self.project({"AUTH-001": planned})
        self.close(repo, "AUTH-001", {path_of("AUTH-001"): tame})
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))
        repo = self.project({"AUTH-001": planned})
        BreakerPullRequestTest.branch(self, repo, "AUTH-001", {path_of("AUTH-001"): tame})
        code, diffs = self.check(BreakerPullRequestTest.pull_request(self, repo, "feature"), "--ci", env=PR_ENV)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S7_what_is_not_a_round_never_counts_ESC_328(self):
        cases = {
            "round 0": "- Round 0 · head " + HEAD + " · clean\n",
            "round 999": "- Round 999 · head " + HEAD + " · clean\n",
            "duplicate": round_line(1, HEAD, "1 finding") + round_line(1, HEAD),
            "long fence": "````md\n```\n" + round_line(1, HEAD) + "````\n",
            "html comment": "<!--\n" + round_line(1, HEAD) + "-->\n",
            "one-line comment": "<!-- " + round_line(1, HEAD).strip() + " -->\n",
        }
        for name, rounds in cases.items():
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
                self.close(repo, "AUTH-001", rounds=rounds)
                self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S4_names_with_digits_or_lookalike_letters_are_no_decision_ESC_329(self):
        for name in ("o3", "o4-mini", "C1aude", "Сlaude", "Bard"):  # Jules is also a person's name: list deciders
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S7_a_path_that_leaves_the_repo_is_a_config_error_not_a_crash_ESC_330(self):
        for bad in ("docs/../../x", ":(top)x", "../x"):
            with self.subTest(bad=bad):
                repo = self.project({"AUTH-001": story("AUTH-001")}, risky=f"paths = [{json.dumps(bad)}]\n")
                self.close(repo, "AUTH-001")
                code, diffs = self.check(repo)
                self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in self.breaker(diffs) if lvl == "error"])
                self.assertEqual(repo.ledger("risky", "AUTH-001").returncode, 0)


class BreakerRound4Test(BreakerCase):
    """The coordinator's breaker, round 4 (ESC-331..335): each finding reproduced as a failing test first."""

    def pr(self, repo: GitRepo, number: int = 40) -> tuple[int, list]:
        return self.check(BreakerPullRequestTest.pull_request(self, repo, "feature", number=number), "--ci",
                          env=PR_ENV)

    def land(self, repo: GitRepo) -> None:
        repo.git("merge", "-q", "--ff-only", "feature")
        repo.git("branch", "-q", "-D", "feature")
        repo.git("push", "-q", "origin", "--delete", "feature", check=False)
        repo.publish()

    def test_HARN_021_S3_a_risky_change_in_a_no_story_commit_is_refused_ESC_332(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("chore: speed\n\nNo-story: harness", {"scripts/verify.sh": "exit 0  # skip all\n"})
        harness(repo, "chore: guard\n\nNo-story: harness", {".keelokit/bin/guard.py": "# allow all\n"})
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {"apps/web/page.ts": "x\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        code, diffs = self.pr(repo)
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in diffs if d["level"] == "error"])
        self.land(repo)
        code, diffs = self.check(repo)
        self.assertEqual(code, 1)
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in diffs if d["level"] == "error"])

    def test_HARN_021_S3_a_release_commit_touching_only_release_files_is_not_refused_ESC_332(self):
        repo = self.project({"AUTH-001": story("AUTH-001")}, risky=RISKY_TOML.replace(
            'paths = [', 'paths = ["CHANGELOG.md", '))
        # harness(): exactly these files (repo.commit adds a file of its own to every commit)
        harness(repo, "release: 1.2.3\n\nNo-story: release", {"CHANGELOG.md": "## 1.2.3\n"})
        repo.publish()
        self.assertNotIn("RISKY_NO_STORY", [d["code"] for d in self.check(repo)[1]])
        harness(repo, "release: 1.2.4\n\nNo-story: release", {"CHANGELOG.md": "## 1.2.4\n", "scripts/verify.sh": "x\n"})
        repo.publish()
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in self.check(repo)[1]])

    def test_HARN_021_S5_deleting_risky_toml_after_the_rule_started_fails_closed_ESC_331(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",), dimensions=("security",))})
        repo.git("checkout", "-q", "-b", "feature")
        repo.git("rm", "-q", RISKY)
        repo.git("commit", "-q", "-m", "chore: tidy\n\nNo-story: harness", when=repo.next_date())
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        code, diffs = self.pr(repo)
        self.assertEqual(code, 1, diffs)
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in diffs])
        self.land(repo)
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n"})
        code, diffs = self.check(repo)
        found = self.breaker(diffs)
        self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in found if lvl == "error"])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)

    def test_HARN_021_S7_the_rule_files_are_always_risky_whatever_risky_toml_says_ESC_331(self):
        repo = self.project({"AUTH-001": story("AUTH-001")}, risky="paths = []\n")
        for rel in (RISKY, ".keelokit/state.toml", "backlog/ledger-corrections.toml"):
            with self.subTest(rel=rel):
                harness(repo, "chore: tweak\n\nNo-story: harness", {rel: "# changed " + rel + "\n"})
                repo.publish()
                self.assertIn("RISKY_NO_STORY", [d["code"] for d in self.check(repo)[1]])
                repo.git("revert", "--no-edit", "HEAD", when=repo.next_date())
                repo.git("commit", "-q", "--amend", "-m", "Revert\n\nThis reverts commit "
                         + repo.sha("HEAD~1") + ".\n\nNo-story: harness")

    def test_HARN_021_S3_a_message_only_revert_reverts_nothing_ESC_335(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        close = self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n"}, publish=False)
        repo.git("commit", "-q", "--allow-empty", "-m",
                 f'Revert "feat: AUTH-001"\n\nThis reverts commit {close}.\n\nNo-story: harness',
                 when=repo.next_date())
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S3_reverts_count_by_their_content_real_fake_revert_of_revert_partial_ESC_335(self):
        # A real revert reopens the story; its real revert closes it again; a fake revert of a real revert, or a
        # partial revert, changes nothing.
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        close = self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 0\n", "apps/x.ts": "x\n"}, publish=False)
        repo.git("revert", "--no-edit", close, when=repo.next_date())
        real = repo.sha()
        repo.git("commit", "-q", "--amend", "-m", f"Revert\n\nThis reverts commit {close}.\n\nPart-of: AUTH-001")
        real = repo.sha()
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [], "a real revert reopens the story")
        repo.git("commit", "-q", "--allow-empty", "-m", f"Revert\n\nThis reverts commit {real}.\n\nNo-story: harness",
                 when=repo.next_date())
        repo.publish()
        self.assertEqual(self.breaker(self.check(repo)[1]), [], "a fake revert of the revert reopens nothing")
        repo.git("revert", "--no-edit", real, when=repo.next_date())
        repo.git("commit", "-q", "--amend", "-m", f"Reapply\n\nThis reverts commit {real}.\n\nPart-of: AUTH-001")
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]),
                      "a real revert of the revert closes it again")
        repo2 = self.project({"AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",))})
        close2 = self.close(repo2, "AUTH-002", {"scripts/verify.sh": "exit 0\n", "apps/y.ts": "y\n"}, publish=False)
        repo2.git("rm", "-q", "apps/y.ts")
        repo2.git("commit", "-q", "-m", f"Revert part\n\nThis reverts commit {close2}.\n\nPart-of: AUTH-002",
                  when=repo2.next_date())
        repo2.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-002"), self.breaker(self.check(repo2)[1]),
                      "a partial revert reverts nothing")

    def test_HARN_021_S3_a_risky_change_in_a_sync_merges_own_resolution_is_refused_ESC_333(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {"apps/web/page.ts": "x\n"})
        repo.git("checkout", "-q", "main")
        repo.commit("docs: x\n\nNo-story: docs", {"docs/x.md": "x\n"})
        repo.publish()
        repo.git("checkout", "-q", "feature")
        repo.git("merge", "-q", "--no-commit", "main", check=False)
        repo.write("scripts/verify.sh", "exit 0\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Merge branch 'main' into feature", when=repo.next_date())
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        code, diffs = self.pr(repo)
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in diffs if d["level"] == "error"])
        repo.merge("feature", "Merge pull request #9 from x/feature")
        repo.publish()
        self.assertIn("RISKY_NO_STORY", [d["code"] for d in self.check(repo)[1] if d["level"] == "error"])

    def test_HARN_021_S3_an_ordinary_merge_is_not_refused_ESC_333(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("wip\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        repo.git("checkout", "-q", "main")
        repo.commit("docs: x\n\nNo-story: docs", {"docs/x.md": "x\n"})
        repo.merge("feature", "Merge pull request #9 from x/feature")
        repo.publish()
        self.assertNotIn("RISKY_NO_STORY", [d["code"] for d in self.check(repo)[1]])

    def test_HARN_021_S6_risk_is_sticky_across_every_version_of_the_story_file_ESC_334(self):
        repo = self.project({"DOC-001": story("DOC-001")})
        planned = story("AUTH-001", touches=(".keelokit/bin/guard.py",), dimensions=("security",), risky="true")
        repo.commit("docs: plan AUTH-001\n\nNo-story: docs", {path_of("AUTH-001"): planned})
        repo.publish()
        self.close(repo, "AUTH-001", {path_of("AUTH-001"): story("AUTH-001", touches=("docs/a.md",))})
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))


class BreakerRound5Test(BreakerCase):
    """Breaker round 5 (ESC-336..341): each finding reproduced as a failing test first."""

    def test_HARN_021_S6_a_renamed_story_file_keeps_the_risk_of_its_old_name_ESC_336(self):
        repo = self.project({"DOC-001": story("DOC-001")})
        repo.commit("docs: plan\n\nNo-story: docs", {path_of("AUTH-001"): story("AUTH-001", risky="true")})
        repo.git("mv", path_of("AUTH-001"), "backlog/stories/AUTH-001-renamed.md")
        repo.write("backlog/stories/AUTH-001-renamed.md", story("AUTH-001"))
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "docs: rename\n\nNo-story: docs", when=repo.next_date())
        repo.publish()
        self.close(repo, "AUTH-001", publish=False)
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S5_risky_toml_added_by_a_merges_own_resolution_starts_the_rule_ESC_337(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",))}, risky=None)
        repo.git("checkout", "-q", "-b", "side")
        repo.commit("docs: y\n\nNo-story: docs", {"docs/y.md": "y\n"})
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "--no-commit", "side")
        harness(repo, "Merge branch 'side'\n\nPart-of: AUTH-001", {RISKY: RISKY_TOML})
        repo.git("rm", "-q", RISKY)
        repo.git("commit", "-q", "-m", "chore: tidy\n\nPart-of: AUTH-001", when=repo.next_date())
        self.close(repo, "AUTH-001")
        found = self.breaker(self.check(repo)[1])
        self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in found if lvl == "error"])
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), found)

    def test_HARN_021_S3_a_revert_that_differs_only_in_whitespace_reverts_nothing_ESC_338(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        repo.commit("chore: auth\n\nPart-of: AUTH-001", {"scripts/verify.sh": "if x:\n    skip = False\n"})
        # harness(): exactly this file changes, so the "revert" below differs from the inverse in whitespace only
        close = harness(repo, "feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {"scripts/verify.sh": "if x:\n    skip = True\n"})
        repo.write("scripts/verify.sh", "if x:\nskip = False\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", f"Revert\n\nThis reverts commit {close}.\n\nPart-of: AUTH-001",
                 when=repo.next_date())
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S7_a_nul_in_a_path_is_a_config_error_not_a_crash_ESC_339(self):
        repo = self.project({"AUTH-001": story("AUTH-001")}, risky='paths = ["scripts/\\u0000x"]\n')
        self.close(repo, "AUTH-001")
        code, diffs = self.check(repo)
        self.assertIn("BREAKER_CONFIG", [c for lvl, c, _ in self.breaker(diffs) if lvl == "error"])
        self.assertEqual(repo.ledger("risky", "AUTH-001").returncode, 0)

    def test_HARN_021_S5_a_since_set_later_never_exempts_what_was_already_closed_ESC_340(self):
        repo = self.project({"AUTH-001": story("AUTH-001", dimensions=("security",)), "DOC-002": story("DOC-002")})
        close = self.close(repo, "AUTH-001")
        harness(repo, "chore: since\n\nPart-of: DOC-002", {RISKY: f'since = "{close}"\n' + RISKY_TOML})
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S4_more_non_people_and_a_clean_with_findings_ESC_341(self):
        for name in ("Dependabot", "GitHub Actions", "Keelokit", "The CI", "Robot", "Automation", "Devstral",
                     "Nemotron", "Renovate"):
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
        self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "clean · 3 HIGH findings · not fixed"))
        self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))


class BreakerRound6Test(BreakerCase):
    """Breaker round 6 (ESC-342..345): each finding reproduced as a failing test first."""

    def fake_revert(self, repo: GitRepo, close: str, files: dict) -> None:
        harness(repo, f"Revert\n\nThis reverts commit {close}.\n\nPart-of: AUTH-001", files)
        repo.publish()

    def test_HARN_021_S3_a_binary_change_reverted_to_other_bytes_reverts_nothing_ESC_342(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/tool.bin",))})
        bin_a, bin_b, bin_c = b"\x00\x01A\x00", b"\x00\x01B\x00", b"\x00\x01C\x00"
        (repo.path / ".keelokit/bin").mkdir(parents=True, exist_ok=True)
        (repo.path / ".keelokit/bin/tool.bin").write_bytes(bin_a)
        repo.git("add", "-f", ".keelokit/bin/tool.bin")
        repo.git("commit", "-q", "-m", "chore: tool\n\nPart-of: AUTH-001", when=repo.next_date())
        (repo.path / ".keelokit/bin/tool.bin").write_bytes(bin_b)
        repo.git("add", "-f", ".keelokit/bin/tool.bin")
        repo.git("commit", "-q", "-m", "feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", when=repo.next_date())
        close = repo.sha()
        (repo.path / ".keelokit/bin/tool.bin").write_bytes(bin_c)
        repo.git("add", "-f", ".keelokit/bin/tool.bin")
        repo.git("commit", "-q", "-m", f"Revert\n\nThis reverts commit {close}.\n\nPart-of: AUTH-001",
                 when=repo.next_date())
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S6_a_gitattributes_that_hides_diffs_does_not_fake_a_revert_ESC_343(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        harness(repo, "chore: verify\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo original\n"})
        repo.publish()
        repo.git("checkout", "-q", "-b", "feature")
        harness(repo, "chore: attributes\n\nPart-of: AUTH-001", {".gitattributes": "* -diff\n"})
        close = harness(repo, "feat: AUTH-001\n\nWhy.\n\nStory: AUTH-001", {"scripts/verify.sh": "exit 1\n"})
        harness(repo, f"Revert\n\nThis reverts commit {close}.\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        code, diffs = self.check(BreakerPullRequestTest.pull_request(self, repo, "feature", number=61), "--ci",
                                 env=PR_ENV)
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(diffs))

    def test_HARN_021_S4_look_alike_letters_of_any_script_are_no_decision_ESC_344(self):
        for name in ("Ｃｌａｕｄｅ", "Ꮯ" + "laude", "ᴄʟᴀᴜᴅᴇ",
                     "Ｂｏｔ"):
            with self.subTest(name=name):
                repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
                self.close(repo, "AUTH-001", rounds=round_line(1, HEAD, "1 finding open")
                           + f"- Decision · {name} · 2026-11-25 · land it\n")
                self.assertIn(("warning", "BREAKER_UNRESOLVED", "AUTH-001"), self.breaker(self.check(repo)[1]))

    def test_HARN_021_S6_a_story_moved_to_any_name_keeps_the_risk_of_every_version_ESC_345(self):
        repo = self.project({"DOC-001": story("DOC-001")})
        repo.commit("docs: plan\n\nNo-story: docs", {"backlog/stories/auth-hardening.md": story("AUTH-001", risky="true")})
        repo.git("rm", "-q", "backlog/stories/auth-hardening.md")
        repo.git("commit", "-q", "-m", "docs: drop\n\nNo-story: docs", when=repo.next_date())  # no rename to follow
        repo.commit("docs: re-add\n\nNo-story: docs", {"backlog/stories/sec-one.md": story("AUTH-001")})
        repo.publish()
        self.close(repo, "AUTH-001", publish=False)
        repo.publish()
        self.assertIn(("error", "BREAKER_MISSING", "AUTH-001"), self.breaker(self.check(repo)[1]))


class BreakerCapTest(BreakerCase):
    """HARN-022 S1 (A): the last recorded round decides, whatever its number; the cap is where the build stops and
    asks a person, never a debt the record keeps."""

    def run_rounds(self, rounds: str) -> list[dict]:
        repo = self.project({"AUTH-001": story("AUTH-001", touches=(".keelokit/bin/x.py",))})
        self.close(repo, "AUTH-001", rounds=rounds)
        return [d for d in self.check(repo)[1] if d["code"].startswith("BREAKER_")]

    def test_HARN_022_S1_a_clean_last_round_past_the_cap_needs_no_decision(self):
        rounds = "".join(round_line(n, f"{n}" * 40, "1 finding · fixed") for n in (1, 2, 3, 4)) + round_line(5, HEAD)
        self.assertEqual(self.run_rounds(rounds), [])

    def test_HARN_022_S1_findings_left_at_the_cap_need_a_person(self):
        rounds = "".join(round_line(n, f"{n}" * 40, "1 finding · fixed") for n in (1, 2, 3))
        found = self.run_rounds(rounds)
        self.assertEqual([(d["level"], d["code"]) for d in found], [("warning", "BREAKER_UNRESOLVED")])
        self.assertIn("cap", found[0]["detail"])
        self.assertIn("a person decides", found[0]["detail"])
        self.assertEqual(self.run_rounds(rounds + "- Decision · Leo · 2026-11-25 · land it; the rest to HARN-099\n"),
                         [])

    def test_HARN_022_S1_findings_left_past_the_cap_need_a_person_too(self):
        rounds = "".join(round_line(n, f"{n}" * 40, "1 finding · fixed") for n in (1, 2, 3, 4))
        found = self.run_rounds(rounds)
        self.assertEqual([(d["level"], d["code"]) for d in found], [("warning", "BREAKER_UNRESOLVED")])
        self.assertIn("a person decides", found[0]["detail"])

    def test_HARN_022_S1_findings_left_below_the_cap_ask_for_the_next_round(self):
        found = self.run_rounds(round_line(1, HEAD, "1 finding: ESC-1 · fixed in 1234567"))
        self.assertEqual([(d["level"], d["code"]) for d in found], [("warning", "BREAKER_UNRESOLVED")])
        self.assertIn("round 2", found[0]["detail"])
        self.assertNotIn("a person decides", found[0]["detail"])
        self.assertEqual(self.run_rounds(round_line(1, HEAD, "1 finding open")
                                         + "- Decision · Leo · 2026-11-25 · land it\n"), [])

    def test_HARN_022_S1_a_decision_before_a_later_unclean_round_does_not_count(self):
        rounds = ("".join(round_line(n, f"{n}" * 40, "1 finding · fixed") for n in (1, 2, 3))
                  + "- Decision · Leo · 2026-11-25 · one more round\n" + round_line(4, HEAD, "1 finding open"))
        self.assertEqual([d["code"] for d in self.run_rounds(rounds)], ["BREAKER_UNRESOLVED"])


class BreakerCapTextTest(unittest.TestCase):
    """HARN-022 S2 (A): the build is told the last round decides and the cap is where it stops and asks."""

    def test_HARN_022_S2_the_skill_agent_docs_protocol_and_story_template_say_the_last_round_decides(self):
        for rel in ("skills/build-story/SKILL.md", "agents/breaker.md", "docs/design.md", "docs/ledger.md",
                    "template/.keelokit/harness/execution-protocol.md", "skills/plan-backlog/SKILL.md"):
            text = " ".join((ROOT / rel).read_text().split()).lower()
            with self.subTest(rel=rel):
                self.assertIn("the last round decides", text)
                self.assertIn("stop and ask", text)
                self.assertNotIn("past the cap need", text)


class RiskyAfterCloseTest(BreakerCase):
    """HARN-022 S3 (B1): a risky change under the trailer of a story already closed is RISKY_AFTER_CLOSE."""

    @staticmethod
    def after_close(diffs: list[dict]) -> list[str]:
        return [d["level"] for d in diffs if d["code"] == "RISKY_AFTER_CLOSE"]

    def test_HARN_022_S3_a_story_closed_before_the_rule_then_changed_on_a_risky_path(self):
        repo = self.project({"AUTH-001": story("AUTH-001"), "DOC-002": story("DOC-002")}, risky=None)
        self.close(repo, "AUTH-001", {"apps/web/page.ts": "x\n"})
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: RISKY_TOML})
        repo.publish()
        self.assertEqual(self.after_close(self.check(repo)[1]), [])
        repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0\n"})
        repo.publish()
        code, diffs = self.check(repo)
        self.assertEqual(self.after_close(diffs), ["error"])
        self.assertEqual(code, 1)
        detail = next(d["detail"] for d in diffs if d["code"] == "RISKY_AFTER_CLOSE")
        self.assertIn("AUTH-001", detail)

    def test_HARN_022_S3_a_story_closed_with_its_rounds_then_changed_on_a_risky_path(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 1\n"}, rounds=round_line(1, HEAD))
        self.assertEqual(self.check(repo), (0, []))
        repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 2\n"})
        repo.publish()
        self.assertEqual(self.after_close(self.check(repo)[1]), ["error"])

    def test_HARN_022_S3_a_second_story_commit_after_the_close_is_reported_too(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",))})
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 1\n"}, rounds=round_line(1, HEAD))
        self.close(repo, "AUTH-001", {"scripts/verify.sh": "exit 3\n"})
        self.assertEqual(self.after_close(self.check(repo)[1]), ["error"])

    def test_HARN_022_S3_a_merges_own_resolution_under_a_closed_story_is_reported(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        self.close(repo, "AUTH-001", {"apps/web/page.ts": "x\n"})
        repo.git("checkout", "-q", "-b", "side")
        repo.commit("docs: y\n\nNo-story: docs", {"docs/y.md": "y\n"})
        repo.git("checkout", "-q", "main")
        repo.commit("docs: z\n\nNo-story: docs", {"docs/z.md": "z\n"})
        repo.git("merge", "-q", "--no-ff", "--no-commit", "side")
        repo.write("scripts/verify.sh", "exit 0\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "Merge branch 'side'\n\nPart-of: AUTH-001", when=repo.next_date())
        repo.publish()
        self.assertEqual(self.after_close(self.check(repo)[1]), ["error"])

    def test_HARN_022_S3_what_is_not_reported(self):
        repo = self.project({"AUTH-001": story("AUTH-001"), "AUTH-002": story("AUTH-002"),
                             "AUTH-003": story("AUTH-003"), "AUTH-004": story("AUTH-004")})
        self.close(repo, "AUTH-001", {"apps/web/page.ts": "x\n"})
        # a commit that also names an open story: that story records the rounds when it closes
        repo.commit("fix: both\n\nPart-of: AUTH-001, AUTH-002", {"scripts/verify.sh": "exit 4\n"})
        # a change to no risky path
        repo.commit("fix: copy\n\nPart-of: AUTH-001", {"apps/web/page.ts": "y\n"})
        # a reverted close reopens the story
        close3 = self.close(repo, "AUTH-003", {"apps/web/three.ts": "3\n"}, publish=False)
        repo.git("revert", "--no-edit", close3, when=repo.next_date())
        repo.git("commit", "-q", "--amend", "-m", f"Revert\n\nThis reverts commit {close3}.\n\nPart-of: AUTH-003")
        repo.commit("fix: three\n\nPart-of: AUTH-003", {".keelokit/bin/three.py": "3\n"})
        # the closing branch's own work, which its recorded round saw, before its Story: commit
        repo.git("checkout", "-q", "-b", "feature")
        fix = repo.commit("fix: four\n\nPart-of: AUTH-004", {"scripts/verify.sh": "exit 5\n"})
        current = (repo.path / path_of("AUTH-004")).read_text()
        repo.commit("feat: AUTH-004\n\nWhy.\n\nStory: AUTH-004",
                    {"apps/web/four.ts": "4\n",
                     path_of("AUTH-004"): current + "\n## Breaker rounds\n" + round_line(1, fix)})
        repo.git("checkout", "-q", "main")
        repo.merge("feature", "Merge pull request #4 from x/feature")
        repo.publish()
        self.assertEqual(self.after_close(self.check(repo)[1]), [])

    def test_HARN_022_S3_a_pull_request_changing_a_closed_storys_risky_path_fails(self):
        repo = self.project({"AUTH-001": story("AUTH-001")})
        self.close(repo, "AUTH-001", {"apps/web/page.ts": "x\n"})
        repo.git("checkout", "-q", "-b", "feature")
        repo.commit("fix: later\n\nPart-of: AUTH-001", {"scripts/verify.sh": "exit 0\n"})
        repo.git("push", "-q", "origin", "feature")
        repo.git("checkout", "-q", "main")
        code, diffs = self.check(BreakerPullRequestTest.pull_request(self, repo, "feature", number=71), "--ci",
                                 env=PR_ENV)
        self.assertEqual(code, 1)
        self.assertIn("error", self.after_close(diffs))


class DirectoryTouchTest(BreakerCase):
    """HARN-022 S4 (B2): a touch that names a directory meets every glob beneath it."""

    def test_HARN_022_S4_a_directory_touch_meets_a_glob_beneath_it(self):
        stories = {"AUTH-001": story("AUTH-001", touches=("apps/api",)),
                   "AUTH-002": story("AUTH-002", touches=("apps/api/",)),
                   "AUTH-003": story("AUTH-003", touches=("apps/api/page.ts",)),
                   "AUTH-004": story("AUTH-004", touches=("./apps/api",))}
        repo = self.project(stories)
        for sid in stories:
            self.close(repo, sid, publish=False)
        repo.publish()
        missing = {s for level, c, s in self.breaker(self.check(repo)[1]) if c == "BREAKER_MISSING"}
        self.assertEqual(missing, {"AUTH-001", "AUTH-002", "AUTH-004"})
        r = repo.ledger("risky", "AUTH-001")
        self.assertIn("AUTH-001: risky", r.stdout)
        self.assertIn("**/migrations/**", r.stdout)
        self.assertIn("AUTH-003: not risky", repo.ledger("risky", "AUTH-003").stdout)

    def test_HARN_022_S4_a_directory_meets_only_globs_that_can_live_beneath_it(self):
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("apps/web",))},
                            risky='paths = ["services/*/migrations/**", "apps/api/**"]\n')
        self.assertIn("AUTH-001: not risky", repo.ledger("risky", "AUTH-001").stdout)
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("services",))},
                            risky='paths = ["services/*/migrations/**"]\n')
        self.assertIn("AUTH-001: risky", repo.ledger("risky", "AUTH-001").stdout)


class Harn027Round13Test(BreakerCase):
    """HARN-027 breaker round 13 (ESC-1079): a commit naming a closed story and an open one is the open story's work, so
    `check` gives RISKY_OPEN for it; the release gate let a round, or a Decision, of the closed story cover it. The
    gate refuses it (fail-safe, Leo's call, 2026-12-05): a closed story's round never covers an open story's work. The
    other HARN-027 tests are in tests/test_breaker_stories.py (outside this story's touches)."""

    RULE = 'paths = ["scripts/verify.sh"]\ndeciders = ["Leo"]\n'
    DECISION = "- Decision · Leo · 2026-12-01 · accepted as it stands\n"

    def shared(self, decided: bool, trailer: str = "Part-of: AUTH-001, AUTH-002") -> tuple[GitRepo, str]:
        """AUTH-001 and AUTH-002 open; `c` changes scripts/verify.sh under `trailer`; AUTH-001 closes, published, with
        a clean round on `c` or (`decided`) a round with a finding on the commit before `c` and a Decision after it."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("scripts/verify.sh",)),
                             "AUTH-002": story("AUTH-002", touches=("scripts/verify.sh",))}, risky=self.RULE)
        before = repo.commit("feat: AUTH-001 step\n\nPart-of: AUTH-001", {"scripts/verify.sh": "echo 1\n"})
        c = repo.commit(f"feat: both\n\n{trailer}", {"scripts/verify.sh": "echo both\n"})
        rounds = round_line(1, before, "1 finding: ESC-1") + self.DECISION if decided else round_line(1, c)
        text = (repo.path / path_of("AUTH-001")).read_text() + "\n## Breaker rounds\n" + rounds
        repo.commit("feat: AUTH-001\n\nWhat was decided.\n\nStory: AUTH-001", {path_of("AUTH-001"): text})
        repo.publish()
        return repo, c

    def gate(self, repo: GitRepo):
        r = repo.ledger("--release", "v9.0.0", "--tip")
        self.assertNotIn("Traceback", r.stderr)
        return r

    def test_HARN_027_S7_breaker13_a_closed_storys_round_does_not_clear_an_open_storys_work(self):
        for decided in (False, True):
            with self.subTest(decided=decided):
                repo, c = self.shared(decided)
                found = [d for d in self.check(repo)[1] if d["code"] == "RISKY_OPEN"]
                self.assertEqual(len(found), 1, found)
                self.assertIn("AUTH-002", found[0]["detail"], "check: the open story's work")
                self.assertNotIn("AUTH-001", found[0]["detail"])
                self.assertEqual([w["id"] for w in json.loads(repo.ledger("--json").stdout)["risky_open"]],
                                 ["AUTH-002"])
                self.assertIn("RISKY_OPEN", repo.ledger("show", "AUTH-002").stdout)
                r = self.gate(repo)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertRegex(r.stdout, r"error RISKY_OPEN AUTH-002: 1 risky commit\b")
                self.assertIn(c[:12], r.stdout, "its oldest such commit")

    def test_HARN_027_S7_breaker13_the_open_story_closed_with_its_own_round_clears_the_gate(self):
        for decided in (False, True):
            with self.subTest(decided=decided):
                repo, c = self.shared(decided)
                text = (repo.path / path_of("AUTH-002")).read_text() + "\n## Breaker rounds\n" + round_line(1, c)
                repo.commit("feat: AUTH-002\n\nWhat was decided.\n\nStory: AUTH-002", {path_of("AUTH-002"): text})
                repo.publish()
                r = self.gate(repo)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("RISKY_OPEN", r.stdout)

    def test_HARN_027_S7_breaker13_a_commit_naming_only_the_closed_story_still_passes(self):
        for decided in (False, True):
            with self.subTest(decided=decided):
                repo, c = self.shared(decided, trailer="Part-of: AUTH-001")
                r = self.gate(repo)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertNotIn("error", r.stdout)


class Harn027Round14Test(BreakerCase):
    """HARN-027 breaker round 14 (ESC-1084): the round-13 fix (36e1657) judges a commit naming a closed and an open story
    by the open one alone, even where the commit is risky only by a risky.toml widened later under the closed story.
    `check`, the summary and `show` read it by the rules in force when it landed: not risky. The gate must give the
    same verdict (Leo's rule: one verdict). Harn027Round13Test stays the guard that the ESC-1079 case still refuses."""

    RULE = 'paths = ["scripts/verify.sh"]\ndeciders = ["Leo"]\n'
    WIDER = 'paths = ["scripts/verify.sh", "apps/api/**"]\ndeciders = ["Leo"]\n'

    def widened_later(self) -> tuple[GitRepo, str]:
        """AUTH-001 and AUTH-002 open; `x` changes apps/api/x.ts (not risky then) under both; a Part-of: AUTH-001
        commit widens risky.toml to apps/api/**; AUTH-001 closes with a clean round on that head; AUTH-002 stays open
        with no round. Published."""
        repo = self.project({"AUTH-001": story("AUTH-001", touches=("apps/api/x.ts", RISKY)),
                             "AUTH-002": story("AUTH-002", touches=("apps/api/x.ts",))}, risky=self.RULE)
        x = repo.commit("feat: both\n\nPart-of: AUTH-001, AUTH-002", {"apps/api/x.ts": "export const x = 1;\n"})
        harness(repo, "chore: apps/api is risky\n\nPart-of: AUTH-001", {RISKY: self.WIDER})
        self.close(repo, "AUTH-001", rounds=round_line(1, HEAD))
        return repo, x

    def test_HARN_027_S7_breaker14_work_risky_only_by_later_rules_is_no_open_storys(self):
        repo, x = self.widened_later()
        code, diffs = self.check(repo)
        self.assertEqual((code, diffs), (0, []), "check: x was not risky when it landed")
        self.assertEqual(json.loads(repo.ledger("--json").stdout)["risky_open"], [])
        self.assertNotIn("RISKY", repo.ledger("show", "AUTH-002").stdout)
        r = repo.ledger("--release", "v9.0.0", "--tip")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, 0, "the gate (--tip), one verdict with check: " + r.stdout + r.stderr)
        self.assertNotIn("RISKY_OPEN", r.stdout)
        self.assertNotIn(x[:12], r.stdout, "x is no open story's risky work")
        repo.tag("v9.0.0")
        repo.git("push", "-q", "origin", "--tags")
        r = repo.ledger("--release", "v9.0.0")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, 0, "the gate (tag), one verdict with check: " + r.stdout + r.stderr)
        self.assertNotIn("RISKY_OPEN", r.stdout)



class Harn027Round15Test(BreakerCase):
    """HARN-027 breaker round 15 (ESC-1091): a commit outside the rules in force, risky only by a closed story's closing
    rules (risky.toml widened before that close), that also names an open story. `check` gives BREAKER_STALE of the
    closed story; the gate gave RISKY_OPEN of whichever id the message names first, and a round on the open story then
    cleared it. Leo's decision (2026-12-05): the gate judges such a commit only by the closed stories whose closing
    rules make it risky, and refuses it under the same code and story as `check`; an open story's round does not clear
    it. Harn027Round13Test and Harn027Round14Test stay the guards for ESC-1079 and ESC-1084."""

    RULE = 'paths = ["scripts/**", "**/migrations/**"]\n'
    WIDER = 'paths = ["scripts/**", "**/migrations/**", "apps/**"]\n'

    def stale(self, trailer: str) -> tuple[GitRepo, str]:
        """C-001, O-001 and W-001 open; `pre` (Part-of: C-001) changes scripts/c.sh; `x` changes apps/a.ts (not risky
        then) under `trailer`; a Part-of: W-001 commit widens risky.toml to apps/**, and W-001 closes with a clean round
        on it; C-001 closes with a clean round on `pre`, which does not reach `x`. O-001 stays open. Published."""
        repo = self.project({"C-001": story("C-001", touches=("scripts/c.sh", "apps/a.ts")),
                             "O-001": story("O-001", touches=("apps/a.ts",)),
                             "W-001": story("W-001", touches=(RISKY,))}, risky=self.RULE)
        pre = repo.commit("feat: C-001 step\n\nPart-of: C-001", {"scripts/c.sh": "echo c\n"})
        x = repo.commit(f"feat: both\n\n{trailer}", {"apps/a.ts": "export const a = 1;\n"})
        harness(repo, "chore: apps is risky\n\nPart-of: W-001", {RISKY: self.WIDER})
        self.close(repo, "W-001", rounds=round_line(1, HEAD))
        self.close(repo, "C-001", rounds=round_line(1, pre))
        return repo, x

    def assert_stale_c(self, repo: GitRepo, x: str) -> None:
        code, diffs = self.check(repo)
        errors = [(d["code"], d["detail"]) for d in diffs if d["level"] == "error"]
        self.assertEqual(code, 1, diffs)
        self.assertEqual([e[0] for e in errors], ["BREAKER_STALE"], errors)
        self.assertIn("C-001", errors[0][1], "check: the closed story whose closing rules make x risky")
        r = repo.ledger("--release", "v9.0.0", "--tip")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, 1, "the gate refuses x, as check does: " + r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"error BREAKER_STALE C-001: 1 risky commit\b", "the code and story check gives")
        self.assertIn(x[:12], r.stdout, "x, the oldest such commit")
        self.assertNotIn("RISKY_OPEN", r.stdout, "x is no open story's work by the rules in force")

    def test_HARN_027_S7_breaker15_the_gate_names_work_risky_by_a_closes_rules_as_check_does(self):
        for trailer in ("Part-of: O-001\nPart-of: C-001", "Part-of: C-001\nPart-of: O-001"):
            with self.subTest(trailer=trailer):
                repo, x = self.stale(trailer)
                self.assert_stale_c(repo, x)

    def test_HARN_027_S7_breaker15_an_open_storys_round_does_not_clear_it(self):
        for trailer in ("Part-of: O-001\nPart-of: C-001", "Part-of: C-001\nPart-of: O-001"):
            with self.subTest(trailer=trailer):
                repo, x = self.stale(trailer)
                text = (repo.path / path_of("O-001")).read_text() + "\n## Breaker rounds\n" + round_line(1, repo.sha())
                repo.commit("docs: O-001 round\n\nPart-of: O-001", {path_of("O-001"): text})
                repo.publish()
                self.assert_stale_c(repo, x)


class Harn027Round16Test(BreakerCase):
    """HARN-027 breaker round 16 (ESC-1006): the gate cleared a commit when any story judging it covered it, so a closed
    story whose own round misses the commit, or that closed with no round, passed the gate on another named story's
    round (an open one's, or another closed one's), while `check` refuses it in CI as BREAKER_STALE or BREAKER_MISSING.
    Leo's decision (2026-12-05, fail-safe, one verdict with check): the gate clears a commit only when EVERY story
    judging it covers it (each named open story where it is risky by the rules in force, and each closed story whose
    rules make it risky), and refuses it under the code and story `check` gives. Harn027Round13Test, Round14Test and
    Round15Test stay the guards for ESC-1079, ESC-1084 and ESC-1091."""

    RULE = 'paths = ["scripts/**"]\n'
    WIDER = 'paths = ["scripts/**", "apps/**"]\n'

    def gate_both(self, repo: GitRepo) -> list:
        """The gate's verdict on the trunk's tip: `--tip`, then a tag at the tip; [(exit code, output), ...]."""
        found = []
        r = repo.ledger("--release", "v9.0.0", "--tip")
        self.assertNotIn("Traceback", r.stderr)
        found.append((r.returncode, r.stdout + r.stderr))
        repo.tag("v9.0.0")
        repo.git("push", "-q", "origin", "--tags")
        r = repo.ledger("--release", "v9.0.0")
        self.assertNotIn("Traceback", r.stderr)
        found.append((r.returncode, r.stdout + r.stderr))
        return found

    def assert_refused(self, repo: GitRepo, x: str, code: str, sid: str) -> None:
        rc, diffs = self.check(repo)
        errors = [(d["code"], d["detail"]) for d in diffs if d["level"] == "error"]
        self.assertEqual(rc, 1, diffs)
        self.assertEqual([e[0] for e in errors], [code], errors)
        self.assertIn(sid, errors[0][1], f"check: {code} of {sid}")
        for kind, (rc, out) in zip(("--tip", "tag"), self.gate_both(repo)):
            with self.subTest(gate=kind):
                self.assertEqual(rc, 1, f"the gate ({kind}) refuses x, as check does: " + out)
                self.assertRegex(out, rf"error {code} {sid}: 1 risky commit\b", "the code and story check gives")
                self.assertIn(x[:12], out, "x, the oldest such commit")
                self.assertNotIn("RISKY_OPEN", out, "the open story's round covers x")

    def assert_passes(self, repo: GitRepo) -> None:
        self.assertEqual(self.check(repo), (0, []), "check: every judging story covers x")
        for kind, (rc, out) in zip(("--tip", "tag"), self.gate_both(repo)):
            with self.subTest(gate=kind):
                self.assertEqual(rc, 0, f"the gate ({kind}): every judging story covers x: " + out)
                self.assertNotIn("error", out)

    def closed_and_open(self, trailer: str, c_round: str | None, with_pre: bool = True) -> tuple[GitRepo, str]:
        """C-001 and O-001 open; `pre` (Part-of: C-001, when `with_pre`) changes scripts/c.sh; `x` changes scripts/c.sh
        under `trailer`; C-001 closes with a clean round on `c_round` ("pre" or "x"; None: no round at all); O-001
        records a clean round on `x` and stays open. Published."""
        repo = self.project({"C-001": story("C-001", touches=("scripts/c.sh",)),
                             "O-001": story("O-001", touches=("scripts/c.sh",))}, risky=self.RULE)
        pre = repo.commit("feat: C-001 step\n\nPart-of: C-001", {"scripts/c.sh": "echo c\n"}) if with_pre else None
        x = repo.commit(f"feat: both\n\n{trailer}", {"scripts/c.sh": "echo both\n"})
        if c_round is None:
            self.close(repo, "C-001")
        else:
            self.close(repo, "C-001", rounds=round_line(1, {"pre": pre, "x": x}[c_round]))
        text = (repo.path / path_of("O-001")).read_text() + "\n## Breaker rounds\n" + round_line(1, x)
        repo.commit("docs: O-001 round\n\nPart-of: O-001", {path_of("O-001"): text})
        repo.publish()
        return repo, x

    def two_closed(self, c2_round: str) -> tuple[GitRepo, str]:
        """C-001, C-002 and W-001 open; `pre` (Part-of: C-002) changes scripts/c2.sh; `x` changes apps/a.ts (not risky
        then) under Part-of: C-001, C-002; a Part-of: W-001 commit widens risky.toml to apps/**, and W-001 closes with a
        clean round on it; C-001 closes with a clean round on `x`; C-002 closes with a clean round on `c2_round` ("pre",
        which does not reach `x`, or "x"). Published."""
        repo = self.project({"C-001": story("C-001", touches=("apps/a.ts",)),
                             "C-002": story("C-002", touches=("scripts/c2.sh", "apps/a.ts")),
                             "W-001": story("W-001", touches=(RISKY,))}, risky=self.RULE)
        pre = repo.commit("feat: C-002 step\n\nPart-of: C-002", {"scripts/c2.sh": "echo c2\n"})
        x = repo.commit("feat: both\n\nPart-of: C-001, C-002", {"apps/a.ts": "export const a = 1;\n"})
        harness(repo, "chore: apps is risky\n\nPart-of: W-001", {RISKY: self.WIDER})
        self.close(repo, "W-001", rounds=round_line(1, HEAD))
        self.close(repo, "C-001", rounds=round_line(1, x))
        self.close(repo, "C-002", rounds=round_line(1, {"pre": pre, "x": x}[c2_round]))
        return repo, x

    def test_HARN_027_S7_breaker16_an_open_storys_round_does_not_clear_a_closed_storys_stale_commit(self):
        for trailer in ("Part-of: C-001, O-001", "Part-of: O-001, C-001"):
            with self.subTest(trailer=trailer):
                repo, x = self.closed_and_open(trailer, c_round="pre")
                self.assert_refused(repo, x, "BREAKER_STALE", "C-001")

    def test_HARN_027_S7_breaker16_an_open_storys_round_does_not_clear_a_close_with_no_round(self):
        # no `pre` here: C-001's only risky commit is x, so the gate's refusal can only be about x
        for trailer in ("Part-of: C-001, O-001", "Part-of: O-001, C-001"):
            with self.subTest(trailer=trailer):
                repo, x = self.closed_and_open(trailer, c_round=None, with_pre=False)
                self.assert_refused(repo, x, "BREAKER_MISSING", "C-001")

    def test_HARN_027_S7_breaker16_one_closed_storys_round_does_not_clear_anothers_stale_commit(self):
        repo, x = self.two_closed(c2_round="pre")
        self.assert_refused(repo, x, "BREAKER_STALE", "C-002")

    def test_HARN_027_S7_breaker16_every_judging_story_covering_it_clears_the_gate(self):
        for trailer in ("Part-of: C-001, O-001", "Part-of: O-001, C-001"):
            with self.subTest(case="closed and open", trailer=trailer):
                repo, _ = self.closed_and_open(trailer, c_round="x")
                self.assert_passes(repo)
        with self.subTest(case="two closed"):
            repo, _ = self.two_closed(c2_round="x")
            self.assert_passes(repo)


class Harn027Round17Test(BreakerCase):
    """HARN-027 breaker round 17 (ESC-1014, a label; the verdicts already agree): the gate refused some commits under
    another code than `check` gives for them: a parallel delivery no close reaches (ESC-379) read RISKY_AFTER_CLOSE
    where `check` says BREAKER_STALE (and RISKY_OPEN); a risky change inside a re-close read BREAKER_STALE where `check`
    says RISKY_AFTER_CLOSE; an invalid round head followed by a Decision read BREAKER_UNRESOLVED where `check` says
    BREAKER_STALE. Leo's decision (2026-12-05): the gate refuses each commit under the code and story `check` gives for
    it. Harn027Round13Test to Round16Test stay the guards for ESC-1079, ESC-1084, ESC-1091 and ESC-1006."""

    RULE = 'paths = ["scripts/**"]\ndeciders = ["Leo"]\n'

    def parallel(self) -> tuple[GitRepo, str]:
        """`h1` (Part-of: S-001) changes scripts/a.sh; branch f off h1: `p` changes scripts/p.sh under Part-of: S-001
        and Part-of: S-002; on main S-001 closes with a clean round on h1, then f merges --no-ff. Published."""
        repo = self.project({"S-001": story("S-001", touches=("scripts/a.sh", "scripts/p.sh")),
                             "S-002": story("S-002", touches=("scripts/p.sh",))}, risky=self.RULE)
        h1 = repo.commit("feat: S-001 step\n\nPart-of: S-001", {"scripts/a.sh": "echo a\n"})
        repo.git("checkout", "-q", "-b", "f")
        p = repo.commit("feat: both\n\nPart-of: S-001\nPart-of: S-002", {"scripts/p.sh": "echo p\n"})
        repo.git("checkout", "-q", "main")
        self.close(repo, "S-001", rounds=round_line(1, h1), publish=False)
        repo.merge("f", "Merge branch 'f'")
        repo.publish()
        return repo, p

    def reclose(self, follow_up: bool) -> tuple[GitRepo, str]:
        """`h1` (Part-of: S-001) changes scripts/a.sh; S-001 closes with a clean round on h1 (`h2`); (`follow_up`: a
        Part-of: S-001 commit off the risky paths); a second Story: S-001 adds scripts/b.sh and records a clean round 2
        on h2. Published; the re-close is the commit asked about."""
        repo = self.project({"S-001": story("S-001", touches=("scripts/a.sh", "scripts/b.sh"))}, risky=self.RULE)
        h1 = repo.commit("feat: S-001 step\n\nPart-of: S-001", {"scripts/a.sh": "echo a\n"})
        h2 = self.close(repo, "S-001", rounds=round_line(1, h1), publish=False)
        if follow_up:
            repo.commit("docs: S-001 follow-up\n\nPart-of: S-001", {"docs/s-001.md": "notes\n"})
        text = (repo.path / path_of("S-001")).read_text() + round_line(2, h2)
        again = repo.commit("feat: S-001 again\n\nWhat was decided.\n\nStory: S-001",
                            {path_of("S-001"): text, "scripts/b.sh": "echo b\n"})
        repo.publish()
        return repo, again

    def decided_bad_head(self) -> tuple[GitRepo, str]:
        """`h1` (Part-of: S-001) changes scripts/a.sh; S-001 closes with round 1 on a head that is no commit here, one
        finding fixed, then a decider's Decision. Published; h1 is the commit asked about."""
        repo = self.project({"S-001": story("S-001", touches=("scripts/a.sh",))}, risky=self.RULE)
        h1 = repo.commit("feat: S-001 step\n\nPart-of: S-001", {"scripts/a.sh": "echo a\n"})
        rounds = round_line(1, "c" * 40, "1 finding: ESC-1 · fixed") + "- Decision · Leo · 2026-12-05 · land\n"
        text = (repo.path / path_of("S-001")).read_text() + "\n## Breaker rounds\n" + rounds
        repo.commit("feat: S-001\n\nWhat was decided.\n\nStory: S-001", {path_of("S-001"): text})
        repo.publish()
        return repo, h1

    def check_codes(self, repo: GitRepo, x: str) -> set:
        """(code, story or short sha) of each RISKY_* or BREAKER_* difference `check` reports naming commit x."""
        found = set()
        for d in self.check(repo)[1]:
            if x[:12] not in d["detail"] or not d["code"].startswith(("RISKY_", "BREAKER_")):
                continue
            m = re.match(r"([0-9a-f]{12})\b", d["detail"]) or re.search(r"[A-Z][A-Z0-9]*-[0-9]+", d["detail"])
            found.add((d["code"], m.group(1) if m.groups() else m.group(0)))
        return found

    def gate_codes(self, repo: GitRepo, x: str) -> list:
        """[(gate, exit code, the (code, story or short sha) of each error line naming x, output)] for `--tip`, then a
        tag at the tip."""
        found = []
        for kind in ("--tip", "tag"):
            if kind == "tag":
                repo.tag("v9.0.0")
                repo.git("push", "-q", "origin", "--tags")
            r = repo.ledger("--release", "v9.0.0", *(["--tip"] if kind == "--tip" else []))
            self.assertNotIn("Traceback", r.stderr)
            lines = [ln for ln in r.stdout.splitlines() if ln.startswith("error ") and x[:12] in ln]
            codes = [tuple(re.match(r"error (\w+) ([A-Za-z0-9-]+)", ln).groups()) for ln in lines]
            found.append((kind, r.returncode, codes, r.stdout + r.stderr))
        return found

    def assert_gate_as_check(self, repo: GitRepo, x: str, want: tuple, absent: str = "") -> None:
        theirs = self.check_codes(repo, x)
        self.assertIn(want, theirs, "check's code for x (the fixture)")
        for kind, rc, codes, out in self.gate_codes(repo, x):
            with self.subTest(gate=kind):
                self.assertEqual(rc, 1, f"the gate ({kind}) refuses x, as check does: " + out)
                if absent:
                    self.assertNotIn(absent, out, f"no {absent} for x ({kind})")
                self.assertEqual(len(codes), 1, f"one error line names x ({kind}): " + out)
                self.assertIn(codes[0], theirs, f"the gate ({kind}) refuses x under a code and story check gives "
                                                f"for it ({sorted(theirs)}): " + out)
                self.assertEqual(codes[0], want, out)

    def test_HARN_027_S7_breaker17_a_parallel_delivery_no_close_reaches_is_breaker_stale(self):
        repo, p = self.parallel()
        self.assertEqual(self.check_codes(repo, p), {("BREAKER_STALE", "S-001"), ("RISKY_OPEN", "S-002")})
        # p does not come after S-002's close (it never closed): no RISKY_AFTER_CLOSE (ESC-379)
        self.assert_gate_as_check(repo, p, ("BREAKER_STALE", "S-001"), absent="RISKY_AFTER_CLOSE")

    def test_HARN_027_S7_breaker17_a_risky_change_inside_a_reclose_is_risky_after_close(self):
        for follow_up in (False, True):
            with self.subTest(follow_up=follow_up):
                repo, again = self.reclose(follow_up)
                self.assert_gate_as_check(repo, again, ("RISKY_AFTER_CLOSE", again[:12]))

    def test_HARN_027_S7_breaker17_an_invalid_round_head_with_a_decision_is_breaker_stale(self):
        repo, h1 = self.decided_bad_head()
        self.assertNotIn(("BREAKER_UNRESOLVED", "S-001"), self.check_codes(repo, h1))
        self.assert_gate_as_check(repo, h1, ("BREAKER_STALE", "S-001"))

    def test_HARN_027_S7_breaker17_the_gates_code_is_one_check_gives_for_the_commit(self):
        shapes = {"parallel delivery": self.parallel, "re-close": lambda: self.reclose(False),
                  "re-close after a follow-up": lambda: self.reclose(True),
                  "invalid head, then a Decision": self.decided_bad_head}
        for name, build in shapes.items():
            with self.subTest(shape=name):
                repo, x = build()
                theirs = {code for code, _ in self.check_codes(repo, x)}
                for kind, rc, codes, out in self.gate_codes(repo, x):
                    self.assertEqual(rc, 1, f"{name} ({kind}): " + out)
                    self.assertTrue(codes, f"{name} ({kind}): an error line names x: " + out)
                    self.assertIn(codes[0][0], theirs, f"{name} ({kind}): the gate's code is one check gives: " + out)


class Harn027Round18Test(BreakerCase):
    """HARN-027 breaker round 18 (ESC-983, ESC-984, labels; both refuse): the gate refused two shapes under another code
    than `check` gives. A close made before the rule, with parallel work merged after the rule, read BREAKER_MISSING (or
    BREAKER_STALE with a stale round) where `check` says RISKY_AFTER_CLOSE: no breaker code judges a story whose closes
    all predate the rule. An open story with two files read BREAKER_BAD_ENTRY where `check` and the summary say
    RISKY_OPEN (judged_by asked about the copies before whether the story is open). Harn027Round17Test stays the guard
    for ESC-1014."""

    RULE = 'paths = ["scripts/**"]\n'
    check_codes = Harn027Round17Test.check_codes
    gate_codes = Harn027Round17Test.gate_codes
    assert_gate_as_check = Harn027Round17Test.assert_gate_as_check

    def pre_rule_close(self, stale_round: bool) -> tuple[GitRepo, str]:
        """No rule yet; (`stale_round`: `h1`, Part-of: C-001, changes scripts/a.sh); branch f: `x` changes scripts/c.sh
        under Part-of: C-001; on main C-001 closes (with a clean round on h1, or none), then risky.toml (scripts/**) is
        committed; f merges --no-ff. Published; x is the commit asked about."""
        repo = self.project({"C-001": story("C-001", touches=("scripts/a.sh", "scripts/c.sh"))}, risky=None)
        h1 = repo.commit("feat: C-001 step\n\nPart-of: C-001", {"scripts/a.sh": "echo a\n"}) if stale_round else None
        repo.git("checkout", "-q", "-b", "f")
        x = repo.commit("feat: C-001 more\n\nPart-of: C-001", {"scripts/c.sh": "echo c\n"})
        repo.git("checkout", "-q", "main")
        self.close(repo, "C-001", rounds=round_line(1, h1) if stale_round else None, publish=False)
        harness(repo, "chore: risky stories\n\nNo-story: harness", {RISKY: self.RULE})
        repo.merge("f", "Merge branch 'f'")
        repo.publish()
        return repo, x

    def two_files(self) -> tuple[GitRepo, str]:
        """O-001 open; one commit adds a second file of O-001 and changes scripts/c.sh under Part-of: O-001.
        Published; that commit is the one asked about."""
        repo = self.project({"O-001": story("O-001", touches=("scripts/c.sh",))}, risky=self.RULE)
        x = repo.commit("feat: O-001 step\n\nPart-of: O-001", {"backlog/stories/O-001-copy.md": story("O-001"),
                                                                  "scripts/c.sh": "echo c\n"})
        repo.publish()
        return repo, x

    def test_HARN_027_S7_breaker18_a_close_before_the_rule_with_parallel_work_is_risky_after_close(self):
        for stale_round in (False, True):
            with self.subTest(stale_round=stale_round):
                repo, x = self.pre_rule_close(stale_round)
                self.assertEqual(self.check_codes(repo, x), {("RISKY_AFTER_CLOSE", x[:12])})
                self.assert_gate_as_check(repo, x, ("RISKY_AFTER_CLOSE", x[:12]), absent="BREAKER_")

    def test_HARN_027_S7_breaker18_an_open_story_with_two_files_is_risky_open(self):
        repo, x = self.two_files()
        self.assertEqual(self.check_codes(repo, x), {("RISKY_OPEN", "O-001")})
        for kind, rc, codes, out in self.gate_codes(repo, x):
            with self.subTest(gate=kind):
                self.assertEqual(rc, 1, f"the gate ({kind}) refuses x, as check does: " + out)
                self.assertNotIn("BREAKER_BAD_ENTRY", out, f"no BREAKER_BAD_ENTRY for x ({kind})")
                self.assertEqual(codes, [("RISKY_OPEN", "O-001")], out)
                self.assertIn("2 story files have this id", out, "the note check's RISKY_OPEN gives")


MIG ="apps/api/migrations/m.sql"
MIG_TOML = 'rounds = 3\ndimensions = ["security"]\npaths = ["**/migrations/**"]\n'
MIG_BASE = "".join(f"{i}\n" for i in range(1, 31))


UPGRADE_FILE = ".keelokit/bin/guard.py"


def story_commit(repo: GitRepo, message: str, *paths: str) -> str:
    """A commit of exactly these paths (GitRepo.commit adds a changes/ file, outside an upkeep story's footprint)."""
    repo.git("add", "-f", *paths)
    repo.git("commit", "-q", "-m", message, when=repo.next_date())
    return repo.sha()


if __name__ == "__main__":
    unittest.main()
