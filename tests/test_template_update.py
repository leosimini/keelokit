"""HARN-031: scripts/test-template.sh --update-from commits the upgrade the way /keelokit:harness-upgrade does.

CI's "Template (update from <tag>)" job generated a project at the tag, updated it to HEAD and committed everything as
one plain `generated` commit; the tag's own ledger (the base's judge, HARN-026) then reported RISKY_NO_STORY as soon as
the update changed a risky path of the project. Here one real run of the script, with `--no-install` (generate, update,
commit, the base's judge and the ledger walk; no pnpm), on a clone of this checkout whose template/.keelokit/bin
differs from the tag's by one byte: the change every later harness story makes.

They need uv, like copier everywhere in Keelokit (CI's unit job installs it), and the tags (fetch-depth 0); without
them they fail and say so: a skipped test cites no scenario (TRACE-1).

Run: python3 -m unittest discover -s tests"""
import itertools
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/test-template.sh"
UV = shutil.which("uv")
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # no inherited GIT_* (ESC-090)
TRAILER = re.compile(r"^(Part-of|Story|No-story): (\S+)")
# The paths the script's hand-applied "Upgrading" steps write (CHANGELOG.md): product-owned files.
HAND_STEPS = re.compile(r"(^|/)package\.json$|/e2e/[^/]+\.spec\.ts$")


def update_from_tag() -> str:
    """The tag CI's update-from row names (DOC-2 keeps exactly one)."""
    m = re.search(r"--update-from (v\d+\.\d+\.\d+)", (ROOT / ".github/workflows/ci.yml").read_text())
    assert m, "ci.yml has no --update-from row"
    return m.group(1)


def commits(out: str) -> list[dict]:
    """The update's commits as the script prints them: `==> <sha> <subject>`, the trailers, the files."""
    found = []
    for block in out.split("\n==> ")[1:]:
        lines = list(itertools.takewhile(lambda ln: "▶" not in ln, block.splitlines()))
        sha, _, subject = lines[0].partition(" ")
        trailers = [m.groups() for ln in lines[1:] if (m := TRAILER.match(ln))]
        files = [ln for ln in lines[1:] if ln.strip() and not TRAILER.match(ln) and not ln.startswith("{")]
        found.append({"sha": sha, "subject": subject, "trailers": trailers, "files": files})
    return found


class UpdateFromRunTest(unittest.TestCase):
    """One run, shared by the scenarios: copier twice and two git-only walks (about a minute)."""

    @classmethod
    def setUpClass(cls):
        cls.tag = update_from_tag()
        cls.tmp = Path(tempfile.mkdtemp())
        clone = cls.tmp / "keelokit"
        subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], env=ENV, check=True)
        shutil.copy2(SCRIPT, clone / "scripts/test-template.sh")  # the script as it is in this work tree
        guard = clone / "template/.keelokit/bin/guard.py"
        guard.write_text(guard.read_text() + "# HARN-031: a harness change after the tag\n")
        cls.run_ = None
        if UV and subprocess.run(["git", "-C", str(clone), "rev-parse", "-q", "--verify", f"refs/tags/{cls.tag}"],
                                 env=ENV, capture_output=True).returncode == 0:
            cls.run_ = subprocess.run(
                ["bash", str(clone / "scripts/test-template.sh"), '["api","web","mobile"]', "--update-from", cls.tag,
                 "--no-install"], env={**ENV, "TMPDIR": str(cls.tmp)}, capture_output=True, text=True, timeout=1200)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ran(self) -> tuple[str, list[dict]]:
        self.assertTrue(UV, "these tests need uv, which runs copier: https://docs.astral.sh/uv/")
        self.assertIsNotNone(self.run_, f"no tag {self.tag} in this clone: fetch the tags (CI: fetch-depth 0)")
        out = self.run_.stdout + self.run_.stderr
        self.assertEqual(self.run_.returncode, 0, out[-4000:])
        return out, commits(self.run_.stdout)

    def upkeep_commit(self, found: list[dict]) -> dict:
        upkeep = [c for c in found if any(k == "Part-of" and v.startswith("UPG-") for k, v in c["trailers"])]
        self.assertEqual(len(upkeep), 1, f"one commit under the upkeep story, got: {found}")
        return upkeep[0]

    def test_HARN_031_S1_the_update_is_committed_under_the_upkeep_story_the_ledger_wrote(self):
        out, found = self.ran()
        c = self.upkeep_commit(found)
        sid = dict(c["trailers"])["Part-of"]
        self.assertEqual(sid, "UPG-001")
        self.assertIn(f"backlog/stories/{sid}-keelokit-upgrade.md", c["files"], "the story file upkeep wrote")
        self.assertIn(".keelokit/bin/guard.py", c["files"], "the update itself")
        self.assertEqual(found[0]["sha"], c["sha"], "the upkeep commit is the update's first")
        self.assertNotIn("No-story", dict(c["trailers"]))

    def test_HARN_031_S2_the_hand_applied_upgrading_steps_are_a_separate_attributed_commit(self):
        out, found = self.ran()
        c = self.upkeep_commit(found)
        self.assertEqual([f for f in c["files"] if HAND_STEPS.search(f)], [],
                         "product-owned files in the upkeep commit take it out of the harness-upgrade footprint")
        self.assertIn('"upkeep": {"UPG-001": "harness-upgrade"}', out,
                      "`ledger.py upkeep --json` holds the story an upkeep story: nothing outside its footprint")
        others = [o for o in found if o is not c]
        # With mobile, `npm pkg set` of the 0.5.0 step rewrites apps/mobile/package.json: the step is exercised.
        self.assertTrue(others, "the hand-applied steps changed nothing: S2 ran vacuously")
        for other in others:
            self.assertEqual(other["trailers"], [("No-story", "harness")], other)
            self.assertTrue(other["files"] and all(HAND_STEPS.search(f) for f in other["files"]), other)
        # And in the script: an empty change makes no commit; a change gets its own commit, after the upkeep one.
        text = SCRIPT.read_text()
        update = text[text.index('if [ -n "$from" ]; then\n  step "Generate at $from"'):text.index('step "Generate $apps"')]
        part_of = update.index('"Part-of: $upg"')
        hand = update.index("# The \"Upgrading\" steps")
        no_story = update.index("'No-story: harness'")
        self.assertLess(part_of, hand, "the upkeep commit comes before the hand-applied steps")
        self.assertLess(hand, no_story, "the hand-applied steps get their own No-story: harness commit")

    def test_HARN_031_S3_a_harness_change_after_the_tag_passes_the_tags_judge_and_the_ledger_walk(self):
        out, found = self.ran()
        self.assertIn(".keelokit/bin/guard.py", self.upkeep_commit(found)["files"], "not vacuous: the change is there")
        self.assertIn("The judge: .keelokit/bin of the base", out)
        self.assertNotIn("RISKY_NO_STORY", out)
        self.assertNotIn("BREAKER_MISSING", out)
        self.assertIn("in-production", out, "the ledger walk reached in-production")


class FreshPathTest(unittest.TestCase):
    def test_HARN_031_the_fresh_path_stays_one_generated_commit(self):
        text = SCRIPT.read_text()
        fresh = text[text.index('step "Generate $apps"'):]
        fresh = fresh[:fresh.index("\nfi\n")]
        self.assertIn("commit_all generated", fresh)
        self.assertNotIn("Part-of", fresh)


if __name__ == "__main__":
    unittest.main()
