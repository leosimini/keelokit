"""LEDGER-014: the ledger sees the swarm's deliveries.

A swarm helper delivers a branch `swarm/<task-id>` in the code repo; its commits carry `Part-of: <ID>` and
`Swarm-Task: <task-id>`. The ledger never reads the swarm repo: it reads those branches and trailers here, and
Harbor's logbook for the convoy that carries or sailed them.

- S1: an unintegrated delivery: in-progress, and the story's `swarm` list has the task, the branch and the head;
- S2: an integrated delivery: show lists the task with its author among the story's commits;
- S3: a swarm branch without those trailers is no delivery of any story;
- S4: Swarm data is data: hostile content crashes nothing and changes no difference or exit code;
- S5: a delivery never attributes a commit on its own, and nothing in it relaxes `check --rules-ref`;
- S6: the phase gate (Harbor 0.6.0): a convoy carrying swarm deliveries lands, and show (text and --json) says each
  piece's story, who made it and which convoy sailed it.
Run: python3 -m unittest discover -s tests (real git, local remotes, never the network)."""
import importlib.util
import json
import os
import random
import shutil
import subprocess
import unicodedata
import unittest
import uuid
from pathlib import Path

from test_ledger import (CORR, LEDGER, GitRepo, LedgerCase, by_id, clean_env, commit_harness, corrections,
                         read_json, toml_row)
from test_ledger_harbor import convoy_toml, json_of, run_toml, write_logbook

REPO = Path(__file__).resolve().parents[1]
TASK = "t-20261201-ab12"
TASK2 = "t-20261201-cd34"
TASK3 = "t-20261202-ef56"


def commit_as(repo: GitRepo, author: str, message: str) -> str:
    """A commit on the current branch whose author is `author` (the committer stays T)."""
    repo.changes += 1
    repo.write(f"changes/{repo.changes}.txt", message + "\n")
    repo.git("add", "-A")
    when = repo.next_date()
    env = {**repo.env, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "helper@example.com",
           "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    repo.run(["git", "commit", "-q", "-m", message], repo.path, env)
    return repo.sha()


def swarm_branch(repo: GitRepo, task: str, author: str, *messages: str, branch: str | None = None,
                 push: bool = True) -> list[str]:
    """The swarm helper's delivery: `swarm/<task>` (or `branch`) off the current branch, pushed, left as it was."""
    current = repo.git("symbolic-ref", "--short", "HEAD").strip()
    name = branch or f"swarm/{task}"
    repo.git("checkout", "-q", "-b", name)
    shas = [commit_as(repo, author, m) for m in messages]
    if push:
        repo.git("push", "-q", "origin", name)
    repo.git("checkout", "-q", current)
    return shas


def delivery(story: str, task: str) -> str:
    return f"feat: a piece of {story}\n\nPart-of: {story}\nSwarm-Task: {task}"


def show_text(test: unittest.TestCase, repo: GitRepo, sid: str, *more: str) -> str:
    r = repo.ledger("show", sid, *more)
    test.assertNotIn("Traceback", r.stderr)
    test.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return r.stdout


def show_json(test: unittest.TestCase, repo: GitRepo, sid: str) -> dict:
    r = repo.ledger("show", sid, "--json")
    test.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json_of(test, r)


def check_json(test: unittest.TestCase, repo: GitRepo, *more: str) -> tuple[int, list]:
    r = repo.ledger("check", "--json", *more)
    test.assertNotIn("Traceback", r.stderr)
    return r.returncode, json_of(test, r)["diffs"]


class SwarmDeliveryTest(LedgerCase):
    def project(self) -> GitRepo:
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008", "AUTH-009")
        repo.publish()
        repo.state("[ledger]\nstale_days = 100000\n")
        return repo

    def test_LEDGER_014_S1_a_delivery_not_yet_integrated_is_in_progress_with_its_task_branch_and_head(self):
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        repo.git("fetch", "-q", "origin")
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual(s["state"], "in-progress")
        self.assertEqual(s["branches"], [f"swarm/{TASK}"])
        self.assertEqual(s["swarm"], [{"task": TASK, "state": "in-progress", "branch": f"swarm/{TASK}",
                                       "head": head, "commits": [head], "authors": ["Ana Helper"],
                                       "convoy": None}])
        self.assertEqual(by_id(read_json(self, repo))["AUTH-009"]["swarm"], [])
        out = show_text(self, repo, "AUTH-008")
        self.assertIn("state: in-progress", out)
        self.assertIn("swarm deliveries:", out)
        self.assertIn(f"  {TASK} · in-progress · swarm/{TASK}@{head[:12]} · by Ana Helper", out)
        self.assertEqual(show_json(self, repo, "AUTH-008")["swarm"], s["swarm"])
        self.assertNotIn("AUTH-008", repo.ledger("next").stdout, "someone (the swarm) is on it")

    def test_LEDGER_014_S1_the_head_is_the_branch_tip_and_every_delivery_commit_is_listed_oldest_first(self):
        repo = self.project()
        first, second = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK),
                                     delivery("AUTH-008", TASK).replace("a piece", "another piece"))
        repo.git("fetch", "-q", "origin")
        (entry,) = by_id(read_json(self, repo))["AUTH-008"]["swarm"]
        self.assertEqual((entry["head"], entry["commits"]), (second, [first, second]))

    def test_LEDGER_014_S1_a_delivery_in_an_open_convoy_sealed_on_its_head_names_that_convoy(self):
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        write_logbook(repo, {"harbor/convoys/13.toml": convoy_toml(13, "assembling", [(f"swarm/{TASK}", head, "AUTH-008")]),
                             f"harbor/runs/{head}.toml": run_toml(head)})
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual(s["state"], "delivered")
        self.assertEqual(s["swarm"][0]["convoy"], 13)
        self.assertIn(f"swarm/{TASK}@{head[:12]} · convoy 13 · by Ana Helper", show_text(self, repo, "AUTH-008"))

    def test_LEDGER_014_S1_a_red_seal_or_a_moved_branch_names_no_convoy(self):
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        write_logbook(repo, {"harbor/convoys/13.toml": convoy_toml(13, "assembling", [(f"swarm/{TASK}", head, "AUTH-008")]),
                             f"harbor/runs/{head}.toml": run_toml(head, 1)})
        self.assertIsNone(by_id(read_json(self, repo))["AUTH-008"]["swarm"][0]["convoy"])

    def test_LEDGER_014_S2_an_integrated_delivery_lists_its_task_and_author_among_the_commits(self):
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        repo.git("fetch", "-q", "origin")
        merge = repo.merge(f"origin/swarm/{TASK}", f"Merge branch 'swarm/{TASK}'")
        repo.publish()
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual(s["swarm"], [{"task": TASK, "state": "on-trunk", "branch": None, "head": None,
                                       "commits": [head], "authors": ["Ana Helper"], "convoy": None}])
        self.assertEqual(s["state"], "ready", "a Part-of: on the trunk closes nothing")
        why = show_json(self, repo, "AUTH-008")["why"]
        (c,) = [c for c in why["commits"] if c["sha"] == head]
        self.assertEqual((c["kind"], c["swarm_task"], c["author"]), ("Part-of", TASK, "Ana Helper"))
        out = show_text(self, repo, "AUTH-008")
        line = next(i for i, x in enumerate(out.splitlines()) if x.startswith(f"  {head[:12]} "))
        self.assertEqual(out.splitlines()[line + 1], f"    swarm: {TASK} · Ana Helper")
        self.assertIn(f"  {TASK} · on-trunk · by Ana Helper", out)
        self.assertNotIn(merge[:12], json.dumps(s["swarm"]))

    def test_LEDGER_014_S2_a_delivery_without_part_of_is_its_story_through_the_merge_that_attributes_it(self):
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", f"feat: a piece\n\nSwarm-Task: {TASK}")[0]
        repo.git("fetch", "-q", "origin")
        self.assertEqual(by_id(read_json(self, repo))["AUTH-008"]["swarm"], [], "S3 until a merge attributes it")
        repo.merge(f"origin/swarm/{TASK}", f"Merge branch 'swarm/{TASK}'\n\nPart-of: AUTH-008")
        repo.publish()
        stories = by_id(read_json(self, repo))
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in stories["AUTH-008"]["swarm"]],
                         [(TASK, "on-trunk", [head])])
        self.assertEqual(stories["AUTH-009"]["swarm"], [])

    def test_LEDGER_014_S2_through_a_nested_merge_too(self):
        """The helper's commit reaches the trunk through convoy/12 merged with --no-ff: the merge of the swarm branch
        inside it attributes it."""
        repo = self.project()
        head = swarm_branch(repo, TASK, "Ana Helper", f"feat: a piece\n\nSwarm-Task: {TASK}")[0]
        repo.git("fetch", "-q", "origin")
        repo.git("checkout", "-q", "-b", "convoy/12")
        repo.merge(f"origin/swarm/{TASK}", f"convoy 12: merge swarm/{TASK}\n\nPart-of: AUTH-008")
        repo.git("checkout", "-q", "main")
        repo.merge("convoy/12", "Merge pull request #3 from x/convoy/12")
        repo.publish()
        (entry,) = by_id(read_json(self, repo))["AUTH-008"]["swarm"]
        self.assertEqual((entry["task"], entry["commits"]), (TASK, [head]))

    def test_LEDGER_014_S3_a_swarm_branch_without_trailers_is_not_counted(self):
        repo = self.project()
        swarm_branch(repo, TASK, "Ana Helper", "feat: something AUTH-008 needs")
        swarm_branch(repo, TASK2, "Bo Helper", f"feat: only the task\n\nSwarm-Task: {TASK2}")
        repo.git("fetch", "-q", "origin")
        stories = by_id(read_json(self, repo))
        for sid in ("AUTH-008", "AUTH-009"):
            self.assertEqual((stories[sid]["state"], stories[sid]["swarm"], stories[sid]["branches"]), ("ready", [], []))
        self.assertNotIn("swarm deliveries", show_text(self, repo, "AUTH-008"))

    def test_LEDGER_014_S3_part_of_without_swarm_task_is_any_branch_not_a_delivery(self):
        """`Part-of:` alone is LEDGER-003's in-progress, on any branch; without `Swarm-Task:` it is no swarm delivery."""
        repo = self.project()
        swarm_branch(repo, TASK, "Ana Helper", "feat: x\n\nPart-of: AUTH-008")
        repo.git("fetch", "-q", "origin")
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual((s["state"], s["swarm"]), ("in-progress", []))

    def test_LEDGER_014_S3_a_task_that_is_not_its_branchs_or_a_branch_outside_swarm_is_no_delivery(self):
        repo = self.project()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK2))
        swarm_branch(repo, TASK3, "Bo Helper", delivery("AUTH-009", TASK3), branch=f"claude/{TASK3}")
        swarm_branch(repo, TASK3, "Bo Helper", delivery("AUTH-009", TASK3), branch=f"swarm/x/{TASK3}")
        repo.git("fetch", "-q", "origin")
        stories = by_id(read_json(self, repo))
        self.assertEqual(stories["AUTH-008"]["swarm"], [], "Swarm-Task names another task than its branch")
        self.assertEqual(stories["AUTH-009"]["swarm"], [], "not swarm/<task>")
        self.assertEqual(stories["AUTH-008"]["state"], "in-progress", "its Part-of still counts, as on any branch")

    def test_LEDGER_014_S3_two_tasks_on_one_commit_are_no_delivery(self):
        repo = self.project()
        swarm_branch(repo, TASK, "Ana Helper", f"feat: x\n\nPart-of: AUTH-008\nSwarm-Task: {TASK}\nSwarm-Task: {TASK2}")
        repo.git("fetch", "-q", "origin")
        self.assertEqual(by_id(read_json(self, repo))["AUTH-008"]["swarm"], [])


class SwarmHostileTest(LedgerCase):
    """S4 and S5: Swarm state is data anyone who can push writes."""

    def project(self) -> GitRepo:
        repo = GitRepo(self.tmp)
        self.since = repo.plan("AUTH-008", "AUTH-009")
        commit_harness(repo, "chore: adopt\n\nNo-story: harness",
                       {".keelokit/state.toml": f'[ledger]\nstale_days = 100000\nsince = "{self.since}"\n'})
        repo.publish()
        self.good = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        repo.git("fetch", "-q", "origin")
        return repo

    def raw_commit(self, repo: GitRepo, message: bytes, author: bytes = b"Mallory", parent: str | None = None) -> str:
        """A commit of the trunk's tree with exactly these bytes as its message and author name (plumbing)."""
        parent = parent or repo.sha("origin/main")
        tree = repo.git("rev-parse", f"{parent}^{{tree}}").strip()
        body = (f"tree {tree}\nparent {parent}\n".encode() + b"author " + author +
                b" <m@example.com> 1767225600 +0000\ncommitter T <t@example.com> 1767225600 +0000\n\n" + message)
        return subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin", "--literally"], cwd=repo.path,
                              env=repo.env, input=body, capture_output=True, check=True).stdout.decode().strip()

    def hostile(self, repo: GitRepo) -> None:
        bad = [
            (b"swarm/t-ctl", b"feat: \x1b[2J\x07\r\n\nPart-of: AUTH-008\nSwarm-Task: t-ctl\n", b"Ev\x1b]0;x\x07il"),
            (b"swarm/t-utf", b"feat: \xff\xfe\xc3\x28 bad\n\nPart-of: AUTH-008\nSwarm-Task: t-utf\n", b"\xff\xfeName"),
            (b"swarm/t-huge", b"feat: huge\n\n" + b"x" * (2 << 20) + b"\n\nPart-of: AUTH-009\nSwarm-Task: t-huge\n",
             b"A" * 5000),
            (b"swarm/t-bomb", b"feat: [[[[[[[[[[\n\n" + b"{" * 100000 + b"\n\nPart-of: AUTH-009\nSwarm-Task: t-bomb\n",
             b"Bomb"),
            (b"swarm/t-many", b"feat: many\n\nPart-of: AUTH-009\n" + b"".join(b"Swarm-Task: t-%d\n" % i for i in range(3000)),
             b"Many"),
            (b"swarm/" + b"t" * 200, b"feat: long\n\nPart-of: AUTH-009\nSwarm-Task: " + b"t" * 200 + b"\n", b"Long"),
            (b"swarm/t-odd", b"feat: odd\n\nPart-of: AUTH-009\nSwarm-Task: t-odd\x1b[31m\n", b"Odd"),
            (b"swarm/t-wrong", b"feat: wrong\n\nPart-of: NOPE-1, auth-008, \nSwarm-Task: t-wrong\n", b"Wrong"),
        ]
        for name, message, author in bad:
            sha = self.raw_commit(repo, message, author)
            repo.git("push", "-q", "origin", f"{sha}:refs/heads/{name.decode()}")
        # a symlink and a TOML bomb in the delivery's tree: the ledger reads no tree of a swarm branch
        repo.git("checkout", "-q", "-b", "swarm/t-tree")
        (repo.path / "link").symlink_to("/etc/passwd")
        repo.write("swarm.toml", "a = " + "[" * 50000 + "]" * 50000 + "\n")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "feat: tree\n\nPart-of: AUTH-009\nSwarm-Task: t-tree")
        repo.git("push", "-q", "origin", "swarm/t-tree")
        repo.git("checkout", "-q", "main")
        repo.git("fetch", "-q", "origin")

    def test_LEDGER_014_S4_hostile_swarm_data_crashes_nothing_and_changes_no_difference(self):
        repo = self.project()
        before = check_json(self, repo)
        before_ci = check_json(self, repo, "--ci")
        self.hostile(repo)
        self.assertEqual(check_json(self, repo), before)
        self.assertEqual(check_json(self, repo, "--ci"), before_ci)
        data = read_json(self, repo)
        stories = by_id(data)
        for args in (["show", "AUTH-008"], ["show", "AUTH-009", "--full"], ["show", "AUTH-008", "--json"],
                     ["show", "AUTH-009", "--json"], [], ["next"], ["--json"], ["check"]):
            with self.subTest(args=args):
                r = repo.ledger(*args)
                self.assertNotIn("Traceback", r.stderr)
                self.assertNotIn("the ledger failed", r.stderr)
                self.assertIn(r.returncode, (0, 1))
                if "--json" not in args:
                    for ch in ("\x1b", "\x07", "\r"):
                        self.assertNotIn(ch, r.stdout)
        tasks = {e["task"] for s in stories.values() for e in s["swarm"]}
        self.assertEqual(tasks, {TASK, "t-ctl", "t-utf", "t-huge", "t-bomb", "t-tree"},
                         "a task id that is not one (control characters, 200 characters, 3000 of them) is no delivery")
        authors = {a for s in stories.values() for e in s["swarm"] for a in e["authors"]}
        self.assertTrue(all(len(a) <= 200 for a in authors), "an author name is cut")
        self.assertEqual(stories["AUTH-009"]["state"], "in-progress")

    def test_LEDGER_014_S4_a_snapshot_with_a_malformed_swarm_list_is_no_crash(self):
        """A shallow clone reads the CI's snapshot; a hand-edited `swarm` list of the wrong shape is no crash."""
        repo = self.project()
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("fetch", "-q", "origin")
        blob = repo.git("show", "origin/keelokit/ledger:ledger.json")
        snap = json.loads(blob)
        self.assertEqual([e["task"] for e in by_id(snap)["AUTH-008"]["swarm"]], [TASK], "the snapshot carries it")
        for bad in ([1, "x", None], [{"task": 3}], [{"task": "t", "authors": "x"}], "x"):
            with self.subTest(bad=bad):
                for s in snap["stories"]:
                    if s["id"] == "AUTH-008":
                        s["swarm"] = bad
                write_snapshot(repo, json.dumps(snap))
                shallow = repo.clone(f"shallow-{abs(hash(str(bad)))}", depth=1)
                shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
                shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
                for args in (["show", "AUTH-008"], ["--json"], ["show", "AUTH-008", "--json"]):
                    r = shallow.ledger(*args)
                    self.assertNotIn("Traceback", r.stderr)
                    self.assertIn(r.returncode, (0, 1), r.stderr)

    def test_LEDGER_014_S5_a_swarm_task_alone_never_attributes_a_commit(self):
        repo = self.project()
        loose = commit_as(repo, "Ana Helper", f"feat: a piece\n\nSwarm-Task: {TASK}")
        repo.publish()
        code, diffs = check_json(self, repo)
        self.assertEqual(code, 1)
        self.assertIn(loose[:7], " ".join(d["detail"] for d in diffs if d["code"] == "UNATTRIBUTED"))
        r = repo.ledger("attribution", f"{self.since}..origin/main", "--json")
        self.assertEqual(json_of(self, r)["unattributed"], [loose], "Harbor's convoy add refuses it (NO_STORY)")
        self.assertEqual(by_id(read_json(self, repo))["AUTH-008"]["swarm"],
                         [{"task": TASK, "state": "in-progress", "branch": f"swarm/{TASK}", "head": self.good,
                           "commits": [self.good], "authors": ["Ana Helper"], "convoy": None}],
                         "the loose trunk commit is no delivery of any story")

    def test_LEDGER_014_S5_rules_ref_judges_the_same_with_or_without_swarm_data(self):
        repo = self.project()
        rules = repo.sha("origin/main")
        commit_as(repo, "Ana Helper", "chore: loose")
        repo.publish()
        before = check_json(self, repo, "--rules-ref", rules)
        self.assertEqual(before[0], 1)
        self.hostile(repo)
        # swarm commits that land on the trunk, attributed by their Part-of: the same differences
        repo.merge(f"origin/swarm/{TASK}", f"Merge branch 'swarm/{TASK}'")
        repo.publish()
        after = check_json(self, repo, "--rules-ref", rules)
        self.assertEqual(after, before)
        self.assertEqual(check_json(self, repo, "--ci", "--rules-ref", rules), before)


def write_snapshot(repo: GitRepo, ledger_json: str) -> None:
    """Replace ledger.json on origin/keelokit/ledger, keeping its other files."""
    head = repo.sha("origin/keelokit/ledger")
    index = repo.tmp / "snap-index"
    env = {**repo.env, "GIT_INDEX_FILE": str(index)}
    repo.run(["git", "read-tree", head], repo.path, env)
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo.path, env=repo.env,
                          input=ledger_json.encode(), capture_output=True, check=True).stdout.decode().strip()
    repo.run(["git", "update-index", "--add", "--cacheinfo", f"100644,{blob},ledger.json"], repo.path, env)
    tree = repo.run(["git", "write-tree"], repo.path, env).strip()
    commit = repo.run(["git", "commit-tree", tree, "-p", head, "-m", "snapshot: hand edit"], repo.path).strip()
    repo.git("push", "-q", "-f", "origin", f"{commit}:refs/heads/keelokit/ledger")
    repo.git("fetch", "-q", "origin")


class SwarmBreakerRound1Test(LedgerCase):
    """Breaker round 1 (ESC-346, ESC-347)."""

    def test_LEDGER_014_S4_breaker1_a_snapshot_entry_missing_its_keys_is_no_crash(self):
        """ESC-346: a hand-edited snapshot entry without branch, head or convoy crashed show (KeyError)."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("fetch", "-q", "origin")
        snap = json.loads(repo.git("show", "origin/keelokit/ledger:ledger.json"))
        for n, bad in enumerate(({"task": "t1", "state": "on-trunk", "commits": [], "authors": []},
                                 {"task": "t1", "state": "on-trunk", "branch": None, "commits": [], "authors": []},
                                 {"task": "t1", "state": "on-trunk", "branch": "b", "head": None, "commits": [],
                                  "authors": ["a\nb"], "convoy": None})):
            with self.subTest(bad=bad):
                for s in snap["stories"]:
                    if s["id"] == "AUTH-008":
                        s["swarm"] = [bad]
                write_snapshot(repo, json.dumps(snap))
                shallow = repo.clone(f"shallow-r1-{n}", depth=1)
                shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
                shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
                r = shallow.ledger("show", "AUTH-008")
                self.assertNotIn("the ledger failed", r.stderr)
                self.assertIn(r.returncode, (0, 1), r.stderr)
                self.assertNotIn("t1 ·", r.stdout, "an entry of the wrong shape is left out: not shown")

    def test_LEDGER_014_S2_breaker1_a_reverted_delivery_is_not_on_the_trunk(self):
        """ESC-347: a delivery merged and then reverted still read `on-trunk` in the swarm list."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008")
        repo.publish()
        repo.state("[ledger]\nstale_days = 100000\n")
        head = swarm_branch(repo, TASK, "Ana Helper", f"feat: AUTH-008 done\n\nBody.\n\nStory: AUTH-008\nSwarm-Task: {TASK}")[0]
        repo.git("fetch", "-q", "origin")
        repo.git("merge", "-q", "--ff-only", f"origin/swarm/{TASK}")
        repo.revert(head)
        repo.publish()
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual((s["state"], s["reverted"]), ("ready", True))
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in s["swarm"]], [(TASK, "reverted", [head])])
        out = show_text(self, repo, "AUTH-008")
        self.assertIn(f"  {TASK} · reverted · by Ana Helper", out)
        self.assertNotIn("on-trunk", out)

    def test_LEDGER_014_S2_breaker1_a_merge_reverted_reverts_the_deliveries_it_brought(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008")
        repo.publish()
        repo.state("[ledger]\nstale_days = 100000\n")
        head = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        repo.git("fetch", "-q", "origin")
        merge = repo.merge(f"origin/swarm/{TASK}", f"Merge branch 'swarm/{TASK}'")
        repo.git("revert", "--no-edit", "-m", "1", merge, when=repo.next_date())
        repo.publish()
        s = by_id(read_json(self, repo))["AUTH-008"]
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in s["swarm"]], [(TASK, "reverted", [head])])


class SwarmBreakerRound2Test(LedgerCase):
    """Breaker round 2 (ESC-348)."""

    def snapshot_clone(self, author: str, name: str) -> GitRepo:
        repo = GitRepo(self.tmp / name)
        repo.plan("AUTH-001", "AUTH-002")
        repo.commit("feat: AUTH-001\n\nBody.\n\nStory: AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        swarm_branch(repo, TASK, author, delivery("AUTH-002", TASK))
        repo.git("fetch", "-q", "origin")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("fetch", "-q", "origin")
        shallow = repo.clone("shallow", depth=1)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        return shallow

    def test_LEDGER_014_S4_breaker2_an_author_with_a_tab_or_newline_never_poisons_the_snapshot(self):
        """ESC-348: a TAB in a swarm commit's author name went into the snapshot, which then read as none: every
        shallow clone's states turned unknown."""
        for n, author in enumerate(("Ana\tHelper", "Ana\x0bHelper")):
            with self.subTest(author=author):
                shallow = self.snapshot_clone(author, f"r{n}")
                data = json.loads(shallow.ledger("--json").stdout)
                self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
                s = by_id(data)
                self.assertEqual((s["AUTH-001"]["state"], s["AUTH-002"]["state"]), ("on-trunk", "in-progress"))
                self.assertEqual(s["AUTH-002"]["swarm"][0]["authors"], ["Ana?Helper"])

    def test_LEDGER_014_S4_breaker2_a_bad_swarm_entry_drops_that_entry_never_the_snapshot(self):
        shallow = self.snapshot_clone("Ana Helper", "r")
        before = json.loads(shallow.ledger("--json").stdout)
        snap = json.loads(shallow.git("show", "origin/keelokit/ledger:ledger.json"))
        for s in snap["stories"]:
            if s["id"] == "AUTH-002":
                s["swarm"] = [{"task": "x", "state": "on-trunk"}, *s["swarm"], 7]
            if s["id"] == "AUTH-001":
                s["swarm"] = "not a list"
        write_snapshot(shallow, json.dumps(snap))
        shallow.git("fetch", "-q", "--depth=1", "origin", "+keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        self.assertIn('"x"', shallow.git("show", "origin/keelokit/ledger:ledger.json"), "the hand edit is read")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"))
        self.assertEqual([(s["id"], s["state"], s["swarm"]) for s in data["stories"]],
                         [(s["id"], s["state"], s["swarm"]) for s in before["stories"]])


class SwarmBreakerRound3Test(LedgerCase):
    """Breaker round 3 (ESC-349)."""

    def test_LEDGER_014_S2_breaker3_a_revert_after_the_snapshot_never_leaves_a_delivery_on_the_trunk(self):
        """ESC-349: a shallow clone reading the CI's snapshot settled the story to `ready · reverted` after a revert
        that landed later, but kept the snapshot's delivery `on-trunk`."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001", "AUTH-002")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", f"feat: piece\n\nStory: AUTH-001\nSwarm-Task: {TASK}")
        repo.git("fetch", "-q", "origin")
        merge = repo.merge(f"origin/swarm/{TASK}", f"Merge swarm/{TASK}\n\nStory: AUTH-001")
        repo.publish()
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("revert", "--no-edit", "-m", "1", merge, when=repo.next_date())
        repo.publish()
        shallow = repo.clone("shallow", depth=3)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        s = by_id(data)["AUTH-001"]
        self.assertEqual((s["state"], s["reverted"]), ("ready", True))
        self.assertNotIn("on-trunk", [e["state"] for e in s["swarm"]])
        self.assertNotIn(f"{TASK} · on-trunk", show_text(self, shallow, "AUTH-001"))

    def test_LEDGER_014_S2_breaker3_a_snapshot_of_the_trunks_tip_keeps_its_deliveries(self):
        """The snapshot of the very commit the trunk is at still says each delivery (nothing landed since)."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        piece = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))[0]
        repo.git("fetch", "-q", "origin")
        repo.merge(f"origin/swarm/{TASK}", f"Merge swarm/{TASK}")
        repo.publish()
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shallow = repo.clone("shallow", depth=1)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        s = by_id(json.loads(shallow.ledger("--json").stdout))["AUTH-001"]
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in s["swarm"]], [(TASK, "on-trunk", [piece])])


SNAPSHOT_ON = '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'


def delivery_lines(out: str, task: str) -> list[str]:
    """show's lines under `swarm deliveries:` for that task (the commits' `swarm:` lines are not these)."""
    return [line for line in out.splitlines() if line.startswith(f"  {task} · ")]


class SwarmBreakerRound4Test(LedgerCase):
    """Breaker round 4 (ESC-1074): a delivery that lands by squash or cherry-pick while its swarm/<task> branch stays
    on origin was listed twice by the full history, in-progress and on-trunk. ESC-359's rule (in_progress_stale): a
    delivery that landed is on the trunk or reverted, never in progress."""

    def landed(self, how: str, more: bool = False, snapshot_before: bool = False,
               name: str = "r") -> tuple[GitRepo, str]:
        """AUTH-001's delivery on swarm/<TASK> lands on the trunk by `how` (squash or pick); the branch stays on origin,
        with one more delivery commit on it after the landing when `more`. (repo, the landed commit).
        `snapshot_before`: the CI's snapshot is of the trunk before the landing (as ESC-359's test)."""
        repo = GitRepo(self.tmp / name)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness", {".keelokit/state.toml": SNAPSHOT_ON})
        for i in range(6):
            repo.commit(f"docs: d{i}\n\nNo-story: docs", {f"docs/{i}.md": "x\n"})
        repo.publish()
        piece = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))[0]
        repo.git("fetch", "-q", "origin")
        if snapshot_before:
            r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        if how == "squash":
            repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
            repo.git("commit", "-q", "-m", f"feat: piece (squash)\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}",
                     when=repo.next_date())
        else:
            repo.git("cherry-pick", piece, when=repo.next_date())
        landed = repo.sha()
        if more:
            repo.git("checkout", "-q", f"swarm/{TASK}")
            commit_as(repo, "Ana Helper", delivery("AUTH-001", TASK).replace("a piece", "more"))
            repo.git("push", "-q", "origin", f"swarm/{TASK}")
            repo.git("checkout", "-q", "main")
        repo.publish()
        repo.git("fetch", "-q", "origin")
        self.assertIn(f"origin/swarm/{TASK}", repo.git("branch", "-r"), "fixture: the branch stays on origin")
        return repo, landed

    def shallow_swarm(self, repo: GitRepo, depth: int) -> list:
        shallow = repo.clone(f"shallow-{depth}", depth=depth)
        shallow.state(SNAPSHOT_ON)
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        return by_id(data)["AUTH-001"]["swarm"]

    def assert_listed_once_on_trunk(self, repo: GitRepo, landed: str, author: str) -> None:
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        swarm = by_id(data)["AUTH-001"]["swarm"]
        self.assertEqual([(e["task"], e["state"], e["commits"], e["authors"]) for e in swarm],
                         [(TASK, "on-trunk", [landed], [author])])
        self.assertEqual(show_json(self, repo, "AUTH-001")["swarm"], swarm)
        self.assertEqual(delivery_lines(show_text(self, repo, "AUTH-001"), TASK), [f"  {TASK} · on-trunk · by {author}"])

    def test_LEDGER_014_S2_breaker4_a_squashed_delivery_whose_branch_stays_is_listed_once_on_the_trunk_ESC_1074(self):
        repo, landed = self.landed("squash")
        self.assert_listed_once_on_trunk(repo, landed, "T")

    def test_LEDGER_014_S2_breaker4_a_cherry_picked_delivery_whose_branch_stays_is_listed_once_on_the_trunk_ESC_1074(self):
        repo, landed = self.landed("pick")
        self.assert_listed_once_on_trunk(repo, landed, "Ana Helper")

    def test_LEDGER_014_S2_breaker4_more_work_on_the_branch_after_the_landing_reads_as_the_shallow_path_does_ESC_1074(self):
        """The branch got one more delivery commit after its first one landed. The shallow path (a snapshot from
        before the landing, as ESC-359's test) drops the in-progress entry, since a trunk commit after the snapshot
        names its task. The full history says the same, and lists the landed piece on the trunk."""
        for how in ("squash", "pick"):
            with self.subTest(how=how):
                repo, landed = self.landed(how, more=True, snapshot_before=True, name=how)
                shallow = [e for e in self.shallow_swarm(repo, 3) if e["state"] == "in-progress"]
                self.assertEqual(shallow, [], "the shallow path today (ESC-359's rule)")
                swarm = by_id(read_json(self, repo))["AUTH-001"]["swarm"]
                self.assertEqual([e for e in swarm if e["state"] == "in-progress"], shallow)
                self.assertEqual([(e["task"], e["state"], e["commits"]) for e in swarm], [(TASK, "on-trunk", [landed])])

    def test_LEDGER_014_S2_breaker4_full_and_shallow_give_the_same_single_entry_for_a_squashed_delivery_ESC_1074(self):
        repo, landed = self.landed("squash")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.commit("docs: after the snapshot\n\nNo-story: docs", {"docs/after.md": "x\n"})
        repo.publish()
        full = by_id(read_json(self, repo))["AUTH-001"]["swarm"]
        self.assertEqual(self.shallow_swarm(repo, 2), full)
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in full], [(TASK, "on-trunk", [landed])])

    def test_LEDGER_014_S1_breaker4_a_squash_of_one_task_keeps_another_task_of_the_story_in_progress_ESC_1074(self):
        """The rule matches by task, never by story: AUTH-008's TASK lands by squash, its TASK2 is only on its branch."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))
        bo = swarm_branch(repo, TASK2, "Bo Helper", delivery("AUTH-008", TASK2))[0]
        repo.git("fetch", "-q", "origin")
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
        repo.git("commit", "-q", "-m", f"feat: piece (squash)\n\nPart-of: AUTH-008\nSwarm-Task: {TASK}",
                 when=repo.next_date())
        landed = repo.sha()
        repo.publish()
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        s = by_id(data)["AUTH-008"]
        self.assertEqual(s["state"], "in-progress")
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in s["swarm"]],
                         [(TASK, "on-trunk", [landed]), (TASK2, "in-progress", [bo])])


class SwarmBreakerRound5Test(LedgerCase):
    """Breaker round 5 (ESC-1087, a gap in ESC-1074's fix): one squash commit that names two tasks lands both, yet both
    swarm/<task> branches stayed in progress in the full history: `landed` took tasks only from single-task pieces.
    The rule: a trunk commit that belongs to a story lands every valid task its message names on a `Swarm-Task:` line
    (S5 still holds: a `Swarm-Task:` alone attributes nothing). Since round 7 each task it lands is also listed once,
    on-trunk, under its own story (SwarmBreakerRound7Test); these tests assert only on in-progress entries."""

    def two_branches(self) -> GitRepo:
        """AUTH-001's two deliveries, swarm/<TASK> and swarm/<TASK2>, pushed and staying on origin."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))
        swarm_branch(repo, TASK2, "Bo Helper", delivery("AUTH-001", TASK2))
        repo.git("fetch", "-q", "origin")
        return repo

    def squash_both(self, repo: GitRepo, message: str) -> None:
        """Both branches squashed into one trunk commit with `message`, pushed; the branches stay on origin."""
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK2}")
        repo.git("commit", "-q", "-m", message, when=repo.next_date())
        repo.publish()
        repo.git("fetch", "-q", "origin")
        remote = repo.git("branch", "-r")
        self.assertIn(f"origin/swarm/{TASK}", remote, "fixture: the branch stays on origin")
        self.assertIn(f"origin/swarm/{TASK2}", remote, "fixture: the branch stays on origin")

    def in_progress(self, repo: GitRepo) -> dict[str, list[str]]:
        """The tasks AUTH-001 lists in progress, by --json, show --json and show's `swarm deliveries:` lines."""
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        out = show_text(self, repo, "AUTH-001")
        return {
            "--json": sorted(e["task"] for e in by_id(data)["AUTH-001"]["swarm"] if e["state"] == "in-progress"),
            "show --json": sorted(e["task"] for e in show_json(self, repo, "AUTH-001")["swarm"]
                                  if e["state"] == "in-progress"),
            "show": sorted(t for t in (TASK, TASK2) for line in delivery_lines(out, t) if " · in-progress" in line)}

    def assert_in_progress(self, repo: GitRepo, tasks: list[str], why: str) -> None:
        self.assertEqual(self.in_progress(repo), {"--json": tasks, "show --json": tasks, "show": tasks}, why)

    def test_LEDGER_014_S2_breaker5_a_squash_naming_two_tasks_on_swarm_task_lines_lands_both_ESC_1087(self):
        repo = self.two_branches()
        self.assert_in_progress(repo, [TASK, TASK2], "fixture: both delivered, neither landed")
        self.squash_both(repo, f"feat: two pieces\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\nSwarm-Task: {TASK2}")
        self.assert_in_progress(repo, [], "the story's squash commit names both tasks: both landed, neither in progress")

    def test_LEDGER_014_S2_breaker5_a_github_squash_body_lands_every_squashed_task_ESC_1087(self):
        """GitHub's squash body: each squashed message is a `* ...` paragraph, and git's trailer parser reads only the
        last one, so `Swarm-Task: <TASK>` sits in a paragraph that is no trailer block."""
        repo = self.two_branches()
        self.squash_both(repo, f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\n\n"
                               f"* feat: piece two\n\nPart-of: AUTH-001\nSwarm-Task: {TASK2}")
        self.assert_in_progress(repo, [], "both squashed messages name their task on a Swarm-Task: line")

    def test_LEDGER_014_S1_breaker5_a_task_named_only_in_prose_has_not_landed_ESC_1087(self):
        """Guard: only a line that starts with `Swarm-Task:` names a task; prose that mentions it lands nothing."""
        repo = self.two_branches()
        self.squash_both(repo, f"feat: two pieces\n\nsee Swarm-Task {TASK} later, and the old Swarm-Task: {TASK} too\n\n"
                               f"Part-of: AUTH-001\nSwarm-Task: {TASK2}")
        self.assert_in_progress(repo, [TASK], "TASK is only in prose: still in progress; TASK2 landed")

    def test_LEDGER_014_S5_breaker5_two_tasks_on_a_commit_of_no_story_land_nothing_ESC_1087(self):
        """Guard (S5): a trunk commit that names both tasks on Swarm-Task: lines but is no story's lands nothing."""
        repo = self.two_branches()
        self.squash_both(repo, f"feat: two pieces\n\nSwarm-Task: {TASK}\nSwarm-Task: {TASK2}")
        self.assert_in_progress(repo, [TASK, TASK2], "no Story:/Part-of: on the commit: it lands no task")


class SwarmBreakerRound6Test(LedgerCase):
    """Breaker round 6 (ESC-1088, ESC-1089, ESC-1090), one class (Leo's call of 2026-12-05). The rule: a trunk commit that
    belongs to a story (its own Story:/Part-of:, or a merge that attributes it) lands every valid task id named on a
    `Swarm-Task: <id>` line of its message, the line possibly indented by spaces or tabs (git's SQUASH_MSG indents each
    squashed message by four spaces); the full history and the snapshot path (in_progress_stale) read it alike, so they
    agree. A reverted landing commit that named several tasks lists each of them `reverted`, as a one-task delivery
    would show. S5 still holds: a commit of no story lands nothing, and prose that mentions a task lands nothing."""

    FORMATS = ("trailer block", "github squash", "git SQUASH_MSG + Part-of", "git SQUASH_MSG + Story")

    def project(self, name: str, deliveries: tuple = (("AUTH-001", TASK), ("AUTH-001", TASK2))) -> GitRepo:
        """`deliveries` ((story, task), ...) on swarm/<task> branches pushed to origin, by Ana then Bo; the CI's
        snapshot is of the trunk before any landing (ESC-359's style)."""
        repo = GitRepo(self.tmp / name)
        repo.plan(*sorted({story for story, _ in deliveries}))
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness", {".keelokit/state.toml": SNAPSHOT_ON})
        for i in range(6):
            repo.commit(f"docs: d{i}\n\nNo-story: docs", {f"docs/{i}.md": "x\n"})
        repo.publish()
        for (story, task), author in zip(deliveries, ("Ana Helper", "Bo Helper")):
            swarm_branch(repo, task, author, delivery(story, task))
        repo.git("fetch", "-q", "origin")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return repo

    def land(self, repo: GitRepo, fmt: str | None, message: str = "") -> str:
        """Both branches squashed (`git merge --squash` of the two) into one trunk commit, pushed; the branches stay on
        origin. Its message: `message`, or by `fmt` one of FORMATS, or git's SQUASH_MSG as is when `fmt` is "SQUASH_MSG"."""
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}", f"origin/swarm/{TASK2}")
        squash = (repo.path / ".git/SQUASH_MSG").read_text()
        for task in (TASK, TASK2):
            self.assertIn(f"\n    Swarm-Task: {task}\n", squash, "fixture: git indents each squashed message")
        if fmt == "trailer block":
            message = f"feat: two pieces\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\nSwarm-Task: {TASK2}"
        elif fmt == "github squash":
            message = (f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\n\n"
                       f"* feat: piece two\n\nPart-of: AUTH-001\nSwarm-Task: {TASK2}")
        elif fmt == "SQUASH_MSG":
            message = squash
        elif fmt is not None:
            message = squash.rstrip("\n") + f"\n\n{fmt.split(' + ')[1]}: AUTH-001\n"
        path = repo.tmp / "landing-message"
        path.write_text(message)
        repo.git("commit", "-q", "-F", str(path), when=repo.next_date())
        landed = repo.sha()
        repo.publish()
        repo.git("fetch", "-q", "origin")
        remote = repo.git("branch", "-r")
        for task in (TASK, TASK2):
            self.assertIn(f"origin/swarm/{task}", remote, "fixture: the branch stays on origin")
        return landed

    def full_in_progress(self, repo: GitRepo, sid: str) -> dict[str, list[str]]:
        """The tasks `sid` lists in progress in the full history, by --json, show --json and show's lines."""
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        out = show_text(self, repo, sid)
        return {
            "--json": sorted(e["task"] for e in by_id(data)[sid]["swarm"] if e["state"] == "in-progress"),
            "show --json": sorted(e["task"] for e in show_json(self, repo, sid)["swarm"] if e["state"] == "in-progress"),
            "show": sorted(t for t in (TASK, TASK2) for line in delivery_lines(out, t) if " · in-progress" in line)}

    def snapshot_in_progress(self, repo: GitRepo, sid: str) -> dict[str, list[str]]:
        """The tasks `sid` lists in progress in a shallow clone reading the snapshot, by --json and show --json."""
        shallow = repo.clone("shallow", depth=3)
        shallow.state(SNAPSHOT_ON)
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        return {"--json": sorted(e["task"] for e in by_id(data)[sid]["swarm"] if e["state"] == "in-progress"),
                "show --json": sorted(e["task"] for e in show_json(self, shallow, sid)["swarm"]
                                      if e["state"] == "in-progress")}

    def test_LEDGER_014_S2_breaker6_every_squash_format_lands_its_tasks_in_both_paths_ESC_1088(self):
        """ESC-1088: the same landing of AUTH-001's two deliveries under each real message format. Neither path lists
        TASK or TASK2 in progress once it landed. With git's SQUASH_MSG the `Swarm-Task:` lines are indented, and the
        full history kept both in progress (the snapshot path dropped them by story)."""
        nothing = {"--json": [], "show --json": [], "show": []}
        for n, fmt in enumerate(self.FORMATS):
            with self.subTest(format=fmt):
                repo = self.project(f"f{n}")
                self.assertEqual(self.full_in_progress(repo, "AUTH-001"),
                                 {k: [TASK, TASK2] for k in nothing}, "fixture: both delivered, neither landed")
                self.land(repo, fmt)
                both_paths = {"full": self.full_in_progress(repo, "AUTH-001"),
                              "snapshot": self.snapshot_in_progress(repo, "AUTH-001")}
                self.assertEqual(both_paths, {"full": nothing, "snapshot": {"--json": [], "show --json": []}},
                                 f"the {fmt} commit is AUTH-001's, names both tasks and landed after the snapshot")

    def test_LEDGER_014_S1_breaker6_a_github_squash_of_two_stories_deliveries_lands_both_in_both_paths_ESC_1089(self):
        """ESC-1089: TASK is AUTH-001's, TASK2 AUTH-002's; the GitHub squash's trailer block (its last paragraph) names
        only AUTH-002 and TASK2. The commit is AUTH-002's and names TASK on a Swarm-Task: line, so TASK landed: the
        snapshot path read only the trailer block and kept it in progress."""
        repo = self.project("r", (("AUTH-001", TASK), ("AUTH-002", TASK2)))
        landed = self.land(repo, None, f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\n"
                                       f"Swarm-Task: {TASK}\n\n* feat: piece two\n\nPart-of: AUTH-002\nSwarm-Task: {TASK2}")
        self.assertEqual(repo.git("log", "-1", "--format=%(trailers:key=Part-of,valueonly)", landed).strip(), "AUTH-002",
                         "fixture: the trailer block names only AUTH-002")
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(story=sid):
                self.assertEqual(self.full_in_progress(repo, sid), {"--json": [], "show --json": [], "show": []})
        shallow = repo.clone("shallow", depth=3)
        shallow.state(SNAPSHOT_ON)
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        for sid in ("AUTH-001", "AUTH-002"):
            with self.subTest(story=sid, path="snapshot"):
                self.assertEqual([e["task"] for e in by_id(data)[sid]["swarm"] if e["state"] == "in-progress"], [],
                                 "the squash landed after the snapshot and names the task on a Swarm-Task: line")

    def test_LEDGER_014_S2_breaker6_a_reverted_squash_of_two_tasks_lists_each_reverted_ESC_1090(self):
        """ESC-1090: a GitHub squash of TASK and TASK2 (both AUTH-001), then `git revert` of it. Each task is listed
        `reverted` with the squash commit, as a one-task delivery would be; TASK, outside the trailer block, was listed
        nowhere."""
        repo = self.project("r")
        landed = self.land(repo, "github squash")
        repo.revert(landed)
        repo.publish()
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        swarm = by_id(data)["AUTH-001"]["swarm"]
        self.assertEqual([(e["task"], e["state"], e["commits"]) for e in swarm],
                         [(TASK, "reverted", [landed]), (TASK2, "reverted", [landed])])
        self.assertEqual(show_json(self, repo, "AUTH-001")["swarm"], swarm)
        out = show_text(self, repo, "AUTH-001")
        for task in (TASK, TASK2):
            self.assertEqual([line.split(" · by ")[0] for line in delivery_lines(out, task)], [f"  {task} · reverted"])

    def test_LEDGER_014_S1_breaker6_a_task_mentioned_mid_line_lands_nothing_even_indented_ESC_1088(self):
        """Guard: only a line that is `Swarm-Task: <id>` (indentation aside) names a task; prose that mentions one in
        the middle of a line, indented or not, lands nothing. Full history only: the snapshot path keeps its wider
        ESC-359 drop by story."""
        repo = self.project("r")
        self.land(repo, None, f"feat: two pieces\n\nsee Swarm-Task: {TASK} later\n    see Swarm-Task: {TASK} too\n"
                              f"\tthe old Swarm-Task: {TASK}\n\nPart-of: AUTH-001\nSwarm-Task: {TASK2}")
        self.assertEqual(self.full_in_progress(repo, "AUTH-001"), {"--json": [TASK], "show --json": [TASK], "show": [TASK]},
                         "TASK is only in prose: still in progress; TASK2 landed")

    def test_LEDGER_014_S5_breaker6_indented_swarm_task_lines_on_a_commit_of_no_story_land_nothing_ESC_1088(self):
        """Guard (S5): git's SQUASH_MSG as is names both tasks on indented lines, and its indented `Part-of:` lines are
        no trailers: the commit is no story's, so it lands nothing. Full history only (the snapshot path keeps its
        wider ESC-359 drop)."""
        repo = self.project("r")
        landed = self.land(repo, "SQUASH_MSG")
        self.assertEqual(repo.git("log", "-1", "--format=%(trailers:only)", landed).strip(), "",
                         "fixture: no trailer on the commit")
        both = [TASK, TASK2]
        self.assertEqual(self.full_in_progress(repo, "AUTH-001"), {"--json": both, "show --json": both, "show": both},
                         "no Story:/Part-of: on the commit: it lands no task")


class SwarmBreakerRound7Test(LedgerCase):
    """Breaker round 7 (ESC-1003, ESC-1004, ESC-1005), one class (Leo's call of 2026-12-05). The rule, one for every squash
    format: a trunk commit that belongs to a story (its own Story:/Part-of:, a merge that attributes it, or an active
    ledger-corrections row) lands every task it names (its trailer or a `Swarm-Task:` line, indented or not). Each
    landed task is listed `on-trunk` (`reverted` once that commit is reverted) under its own story: the story its
    swarm/<task> branch's commits name (`Part-of:`) when that branch is known, else under the landing commit's stories.
    A multi-task landing lists each task once, on-trunk (this replaces round 5's "no delivery of its own"), and a task
    is never listed under a story its branch does not name. Full history only."""

    FORMATS = SwarmBreakerRound6Test.FORMATS
    project = SwarmBreakerRound6Test.project
    land = SwarmBreakerRound6Test.land

    def listed(self, repo: GitRepo, sid: str) -> list[tuple]:
        """`sid`'s swarm list as (task, state, commits), checked equal in --json, show --json and show's lines."""
        data = read_json(self, repo)
        self.assertEqual(data["history"], "complete")
        swarm = by_id(data)[sid]["swarm"]
        self.assertEqual(show_json(self, repo, sid)["swarm"], swarm, "show --json says what --json says")
        out = show_text(self, repo, sid)
        for task in (TASK, TASK2):
            self.assertEqual([line.split(" · ")[1] for line in delivery_lines(out, task)],
                             [e["state"] for e in swarm if e["task"] == task], f"show lists {task} as --json does")
        return [(e["task"], e["state"], e["commits"]) for e in swarm]

    def test_LEDGER_014_S2_breaker7_a_reverted_landing_of_two_stories_lists_each_task_under_its_own_story_ESC_1003(self):
        """ESC-1003: TASK is AUTH-001's (its branch says Part-of: AUTH-001), TASK2 AUTH-002's. The landing commit, a
        GitHub squash whose trailer block names only AUTH-002 and TASK2, or a trailer block naming both stories, lists
        each task on-trunk under its own story, then `reverted` once reverted: AUTH-002 listed AUTH-001's TASK."""
        github = (f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\n\n"
                  f"* feat: piece two\n\nPart-of: AUTH-002\nSwarm-Task: {TASK2}")
        both = f"feat: two pieces\n\nPart-of: AUTH-001\nPart-of: AUTH-002\nSwarm-Task: {TASK}\nSwarm-Task: {TASK2}"
        for name, message, trailer_stories in (("github", github, "AUTH-002"), ("both", both, "AUTH-001\nAUTH-002")):
            with self.subTest(message=name):
                repo = self.project(name, (("AUTH-001", TASK), ("AUTH-002", TASK2)))
                landed = self.land(repo, None, message)
                self.assertEqual(repo.git("log", "-1", "--format=%(trailers:key=Part-of,valueonly)", landed).strip(),
                                 trailer_stories, "fixture: the stories in the trailer block")
                with self.subTest(message=name, phase="landed"):
                    self.assertEqual({sid: self.listed(repo, sid) for sid in ("AUTH-001", "AUTH-002")},
                                     {"AUTH-001": [(TASK, "on-trunk", [landed])],
                                      "AUTH-002": [(TASK2, "on-trunk", [landed])]},
                                     "each task under the story its branch names, once")
                repo.revert(landed)
                repo.publish()
                with self.subTest(message=name, phase="reverted"):
                    self.assertEqual({sid: self.listed(repo, sid) for sid in ("AUTH-001", "AUTH-002")},
                                     {"AUTH-001": [(TASK, "reverted", [landed])],
                                      "AUTH-002": [(TASK2, "reverted", [landed])]},
                                     "each task reverted under its own story, nothing else")

    def test_LEDGER_014_S2_breaker7_a_landing_of_two_tasks_lists_both_on_trunk_once_in_every_format_ESC_1004(self):
        """ESC-1004: AUTH-001's two deliveries land in one commit, not reverted. Every format lists TASK and TASK2
        on-trunk once each, nothing in progress, in --json, show --json and show (a GitHub squash listed only the
        trailer block's task; a trailer-block squash listed neither)."""
        for n, fmt in enumerate(self.FORMATS):
            with self.subTest(format=fmt):
                repo = self.project(f"f{n}")
                landed = self.land(repo, fmt)
                self.assertEqual(self.listed(repo, "AUTH-001"), [(TASK, "on-trunk", [landed]), (TASK2, "on-trunk", [landed])],
                                 f"the {fmt} commit is AUTH-001's and names both tasks")

    def test_LEDGER_014_S2_breaker7_a_landing_attributed_by_a_corrections_row_lands_its_task_ESC_1005(self):
        """ESC-1005: a GitHub squash with the bullet body, a `---------` line and `Co-authored-by:` last, so its
        `Part-of:` is no trailer: the commit is no story's and its delivery stays in progress (S5). A backfill row for
        AUTH-001 on that commit in backlog/ledger-corrections.toml makes it AUTH-001's: it lands TASK, on-trunk."""
        repo = self.project("r", (("AUTH-001", TASK),))
        piece = repo.git("rev-parse", f"origin/swarm/{TASK}").strip()
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
        path = repo.tmp / "landing-message"
        path.write_text(f"feat: a piece (#7)\n\n* feat: a piece of AUTH-001\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\n\n"
                        f"---------\n\nCo-authored-by: Ana Helper <helper@example.com>\n")
        repo.git("commit", "-q", "-F", str(path), when=repo.next_date())
        landed = repo.sha()
        repo.publish()
        repo.git("fetch", "-q", "origin")
        self.assertIn(f"origin/swarm/{TASK}", repo.git("branch", "-r"), "fixture: the branch stays on origin")
        self.assertEqual(repo.git("log", "-1", "--format=%(trailers:key=Part-of,valueonly)", landed).strip(), "",
                         "fixture: Part-of: is no trailer")
        self.assertEqual(self.listed(repo, "AUTH-001"), [(TASK, "in-progress", [piece])],
                         "S5 (settled): the commit is no story's yet, so it lands nothing")
        repo.commit("chore: corrections\n\nNo-story: ledger", {CORR: corrections(
            toml_row(story="AUTH-001", commit=landed, evidence="the squash of swarm/" + TASK))})
        repo.publish()
        self.assertEqual((by_id(read_json(self, repo))["AUTH-001"]["correction"] or {}).get("commit"), landed,
                         "fixture: the row is active")
        self.assertEqual(self.listed(repo, "AUTH-001"), [(TASK, "on-trunk", [landed])],
                         "the row makes the commit AUTH-001's: it landed TASK")


class SwarmBreakerRound8Test(LedgerCase):
    """Breaker round 8 (ESC-1008, ESC-1009, ESC-1010, ESC-1011), Leo's call of 2026-12-05 (fix all four). The rules:
    - ESC-1008: a landed task is listed under the story its swarm/<task> branch names while that branch is on origin and
      that story has a file; otherwise under the stories named in the same paragraph of the landing message as its
      `Swarm-Task:` line (a GitHub `* ` paragraph, or the trailer block); otherwise under the landing commit's stories.
      Deleting the branches after the landing moves nothing; a branch naming an id with no story file falls back the
      same way, never to no story.
    - ESC-1009: the landing-line reader matches the key as git does: any letter case, optional spaces or tabs after the
      colon, the value stripped (still a whole line, indentation allowed, mid-line mentions ignored).
    - ESC-1010: a corrections row on a trailer-less merge makes it attribute the pieces it brings for the swarm list
      too, as `check` already does.
    - ESC-1011: the swarm list holds at most SWARM_ENTRIES entries in all; past it the list is cut and `swarm.error`
      names the cut. The environment can only lower that cap (KEELOKIT_SWARM_ENTRIES, as KEELOKIT_STORY_VERSIONS_CAP).
      show's per-commit `swarm:` line names every task a commit lands, and show --json's commits gain `swarm_tasks`
      (additive: `swarm_task` stays)."""

    project = SwarmBreakerRound6Test.project
    land = SwarmBreakerRound6Test.land
    listed = SwarmBreakerRound7Test.listed
    in_progress = SwarmBreakerRound5Test.in_progress

    GITHUB_TWO_STORIES = (f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}\n\n"
                          f"* feat: piece two\n\nPart-of: AUTH-002\nSwarm-Task: {TASK2}")

    def test_LEDGER_014_S2_breaker8_a_landing_of_two_stories_stays_under_each_story_after_the_branches_go_ESC_1008(self):
        """ESC-1008: TASK is AUTH-001's, TASK2 AUTH-002's; a GitHub squash whose trailer block names only AUTH-002 and
        TASK2 lands both. Each task is under its own story while the branches are on origin, and still once both are
        deleted (the normal state after a landing): TASK's paragraph names AUTH-001. Both used to go under AUTH-002."""
        repo = self.project("r", (("AUTH-001", TASK), ("AUTH-002", TASK2)))
        landed = self.land(repo, None, self.GITHUB_TWO_STORIES)
        self.assertEqual(repo.git("log", "-1", "--format=%(trailers:key=Part-of,valueonly)", landed).strip(), "AUTH-002",
                         "fixture: the trailer block names only AUTH-002")
        each = {"AUTH-001": [(TASK, "on-trunk", [landed])], "AUTH-002": [(TASK2, "on-trunk", [landed])]}
        with self.subTest(phase="branches on origin"):
            self.assertEqual({sid: self.listed(repo, sid) for sid in each}, each)
        repo.git("push", "-q", "origin", "--delete", f"swarm/{TASK}", f"swarm/{TASK2}")
        repo.git("fetch", "-q", "--prune", "origin")
        self.assertNotIn("origin/swarm/", repo.git("branch", "-r"), "fixture: both branches deleted on origin")
        with self.subTest(phase="branches deleted"):
            self.assertEqual({sid: self.listed(repo, sid) for sid in each}, each,
                             "each task under the story its own paragraph names: deleting the branches moves nothing")

    def test_LEDGER_014_S2_breaker8_a_branch_naming_a_story_with_no_file_falls_back_to_the_landing_ESC_1008(self):
        """ESC-1008: swarm/<TASK>'s delivery says Part-of: AUTH-0001, an id with no story file; AUTH-001's own squash
        commit lands TASK while the branch is on origin. TASK is listed under AUTH-001, on-trunk (it was under no
        story until the branch was deleted)."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-0001", TASK))
        repo.git("fetch", "-q", "origin")
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
        repo.git("commit", "-q", "-m", f"feat: piece (squash)\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}",
                 when=repo.next_date())
        landed = repo.sha()
        repo.publish()
        self.assertIn(f"origin/swarm/{TASK}", repo.git("branch", "-r"), "fixture: the branch stays on origin")
        data = read_json(self, repo)
        self.assertNotIn("AUTH-0001", by_id(data), "fixture: AUTH-0001 has no story file")
        self.assertEqual(self.listed(repo, "AUTH-001"), [(TASK, "on-trunk", [landed])],
                         "the branch's story has no file: the landing's own story lists it")

    def test_LEDGER_014_S1_breaker8_a_landing_line_spelled_as_git_reads_a_trailer_lands_its_task_ESC_1009(self):
        """ESC-1009: the branch writes its task's line as git still reads a trailer (another case, more or no space,
        a tab after the colon); the branch side reads it (the delivery is in progress). After a GitHub squash where
        TASK's paragraph is not the last one, TASK has landed: it is no longer in progress."""
        for n, line in enumerate((f"swarm-task: {TASK}", f"Swarm-Task:  {TASK}", f"Swarm-Task:{TASK}",
                                  f"Swarm-Task:\t{TASK}")):
            with self.subTest(line=line):
                repo = GitRepo(self.tmp / f"k{n}")
                repo.plan("AUTH-001")
                repo.state("[ledger]\nstale_days = 100000\n")
                repo.publish()
                swarm_branch(repo, TASK, "Ana Helper", f"feat: piece one\n\nPart-of: AUTH-001\n{line}")
                swarm_branch(repo, TASK2, "Bo Helper", delivery("AUTH-001", TASK2))
                repo.git("fetch", "-q", "origin")
                both = [TASK, TASK2]
                self.assertEqual(self.in_progress(repo), {"--json": both, "show --json": both, "show": both},
                                 "fixture: the branch side reads the key as git does")
                repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}", f"origin/swarm/{TASK2}")
                path = repo.tmp / f"landing-message-{n}"
                path.write_text(f"feat: two pieces (#7)\n\n* feat: piece one\n\nPart-of: AUTH-001\n{line}\n\n"
                                f"* feat: piece two\n\nPart-of: AUTH-001\nSwarm-Task: {TASK2}\n")
                repo.git("commit", "-q", "-F", str(path), when=repo.next_date())
                repo.publish()
                self.assertEqual(self.in_progress(repo), {"--json": [], "show --json": [], "show": []},
                                 f"AUTH-001's squash names TASK on a line git reads as Swarm-Task ({line!r})")

    def test_LEDGER_014_S2_breaker8_a_corrections_row_on_a_trailerless_merge_lands_its_task_ESC_1010(self):
        """ESC-1010: swarm/<TASK>'s piece carries only `Swarm-Task:`, and a merge with no trailer brings it to the trunk:
        nothing attributes either (UNATTRIBUTED, and no delivery, S3/S5). A backfill row for AUTH-001 on the merge makes
        `check` attribute the piece through it; the swarm list reads it the same: TASK on-trunk under AUTH-001."""
        repo = GitRepo(self.tmp)
        plan = repo.plan("AUTH-001")
        repo.state(f'[ledger]\nstale_days = 100000\nsince = "{plan}"\n')
        repo.publish()
        piece = swarm_branch(repo, TASK, "Ana Helper", f"feat: a piece\n\nSwarm-Task: {TASK}")[0]
        repo.git("fetch", "-q", "origin")
        merge = repo.merge(f"origin/swarm/{TASK}", f"Merge branch 'swarm/{TASK}'")
        repo.publish()

        def unattributed() -> set:
            return {d["detail"][:12] for d in check_json(self, repo)[1] if d["code"] == "UNATTRIBUTED"}

        self.assertEqual(unattributed(), {piece[:12], merge[:12]}, "fixture: nothing attributes the merge or the piece")
        self.assertEqual(self.listed(repo, "AUTH-001"), [], "S3/S5: no story's commit brings it yet")
        repo.commit("chore: corrections\n\nNo-story: ledger", {CORR: corrections(
            toml_row(story="AUTH-001", commit=merge, evidence="the merge of swarm/" + TASK))})
        repo.publish()
        self.assertEqual((by_id(read_json(self, repo))["AUTH-001"]["correction"] or {}).get("commit"), merge,
                         "fixture: the row is active")
        self.assertEqual(unattributed(), set(), "fixture: check attributes the piece through the corrected merge")
        self.assertEqual(self.listed(repo, "AUTH-001"), [(TASK, "on-trunk", [piece])],
                         "the row makes the merge AUTH-001's: it brings TASK's piece, on-trunk")

    def test_LEDGER_014_S2_breaker8_the_swarm_list_is_cut_at_its_cap_and_says_so_ESC_1011(self):
        """ESC-1011: one trunk commit names three stories and five tasks in its trailer block: each task under each
        story, 15 entries (output grows as stories × tasks). With the cap lowered to 4 (KEELOKIT_SWARM_ENTRIES), the
        list holds 4 entries in all and `swarm.error` names the cut (fail-visible)."""
        repo = GitRepo(self.tmp)
        stories = ("AUTH-001", "AUTH-002", "AUTH-003")
        repo.plan(*stories)
        repo.state("[ledger]\nstale_days = 100000\n")
        tasks = [f"t-20261203-a{i}" for i in range(5)]
        repo.commit("feat: many pieces\n\n" + "".join(f"Part-of: {sid}\n" for sid in stories)
                    + "".join(f"Swarm-Task: {task}\n" for task in tasks))
        repo.publish()

        def entries(extra_env: dict | None = None) -> tuple[int, object]:
            data = read_json(self, repo, extra_env)
            self.assertEqual(data["history"], "complete")
            return sum(len(s["swarm"]) for s in data["stories"]), data["swarm"]["error"]

        self.assertEqual(entries(), (15, None), "fixture: under the default cap, every task under every story")
        total, error = entries({"KEELOKIT_SWARM_ENTRIES": "4"})
        self.assertEqual(total, 4, "the list is cut at the cap, counted over every story")
        self.assertIsInstance(error, str, "swarm.error names the cut")
        self.assertTrue(error.strip(), "swarm.error names the cut")

    def test_LEDGER_014_S6_breaker8_show_names_every_task_a_commit_lands_ESC_1011(self):
        """ESC-1011: AUTH-001's trailer-block squash lands TASK and TASK2; show's `swarm:` line under that commit names
        both (it named one)."""
        repo = self.project("r")
        landed = self.land(repo, "trailer block")
        lines = show_text(self, repo, "AUTH-001").splitlines()
        at = next(i for i, x in enumerate(lines) if x.startswith(f"  {landed[:12]} "))
        swarm = [x for x in lines[at + 1:] if x.startswith("    swarm: ")][:1]
        self.assertEqual(len(swarm), 1, "fixture: the commit has a swarm: line")
        self.assertTrue(TASK in swarm[0] and TASK2 in swarm[0], f"both tasks on the commit's swarm: line: {swarm[0]!r}")

    def test_LEDGER_014_S6_breaker8_show_json_gives_every_task_of_a_commit_in_swarm_tasks_ESC_1011(self):
        """ESC-1011: show --json's commit for the same landing has `swarm_tasks`, both tasks in order, and keeps
        `swarm_task` (additive, schema 1)."""
        repo = self.project("r")
        landed = self.land(repo, "trailer block")
        (c,) = [c for c in show_json(self, repo, "AUTH-001")["why"]["commits"] if c["sha"] == landed]
        self.assertIn("swarm_task", c, "swarm_task stays")
        self.assertEqual(c.get("swarm_tasks"), [TASK, TASK2])


class SwarmBreakerRound9Test(LedgerCase):
    """Breaker round 9 (ESC-1015, ESC-1016, ESC-1017), Leo's call of 2026-12-05 (fix all three, then his Decision). The rules:
    - ESC-1015: the landing-line reader (and its paragraph's `Story:`/`Part-of:` reader) reads a key as git's trailer
      parser does: spaces or tabs before the colon too (`Swarm-Task : t1`), any letter case, spaces after optional, and
      a value folded onto the next lines that start with more whitespace, joined as git joins them. Still whole lines
      only: a mention mid-line names nothing.
    - ESC-1016: when SWARM_ENTRIES cuts the list, `show` says so (a plain note), `show --json` carries the same text as
      `--json`'s `swarm.error` (`swarm_error`), and a shallow clone's `--json` carries the error the snapshot stored.
    - ESC-1017: a snapshot too deep for Python's JSON reader (RecursionError) is unreadable, as parse_review reads a deep
      review: no crash, no exit 2."""

    listed = SwarmBreakerRound7Test.listed
    in_progress = SwarmBreakerRound5Test.in_progress

    LINES = (f"Swarm-Task : {TASK}", f"Swarm-Task:\n  {TASK}", f"swarm-task :\t\n\t{TASK}")

    def two_deliveries(self, name: str, first: str, stories: tuple = ("AUTH-001", "AUTH-001")) -> GitRepo:
        """swarm/<TASK> whose piece's trailer paragraph is `first`, by Ana; swarm/<TASK2>'s normal delivery for
        stories[1], by Bo; both pushed and on origin."""
        repo = GitRepo(self.tmp / name)
        repo.plan(*sorted(set(stories)))
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", f"feat: piece one\n\n{first}")
        swarm_branch(repo, TASK2, "Bo Helper", delivery(stories[1], TASK2))
        repo.git("fetch", "-q", "origin")
        return repo

    def github_squash(self, repo: GitRepo, first: str, story2: str = "AUTH-001") -> str:
        """Both branches squashed into one trunk commit with GitHub's squash body, TASK2's paragraph last (the trailer
        block); the branches stay on origin. The landing commit."""
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}", f"origin/swarm/{TASK2}")
        path = repo.tmp / "landing-message"
        path.write_text(f"feat: two pieces (#7)\n\n* feat: piece one\n\n{first}\n\n"
                        f"* feat: piece two\n\nPart-of: {story2}\nSwarm-Task: {TASK2}\n")
        repo.git("commit", "-q", "-F", str(path), when=repo.next_date())
        repo.publish()
        repo.git("fetch", "-q", "origin")
        return repo.sha()

    def delete_branches(self, repo: GitRepo) -> None:
        repo.git("push", "-q", "origin", "--delete", f"swarm/{TASK}", f"swarm/{TASK2}")
        repo.git("fetch", "-q", "--prune", "origin")
        self.assertNotIn("origin/swarm/", repo.git("branch", "-r"), "fixture: both branches deleted on origin")

    def test_LEDGER_014_S2_breaker9_a_task_line_with_a_space_before_the_colon_or_a_folded_value_lands_ESC_1015(self):
        """ESC-1015: swarm/<TASK>'s line is `Swarm-Task : <TASK>`, or its value folded onto the next line; git reads both
        as the trailer (the branch side lists TASK in progress). A GitHub squash of both branches, TASK2's paragraph
        last, lands TASK: on-trunk under AUTH-001 with the branches on origin, and still once they are deleted. It
        stayed in progress, then was listed nowhere."""
        for n, line in enumerate(self.LINES):
            with self.subTest(line=line):
                first = f"Part-of: AUTH-001\n{line}"
                repo = self.two_deliveries(f"k{n}", first)
                self.assertEqual(repo.git("log", "-1", "--format=%(trailers:key=Swarm-Task,valueonly,unfold)",
                                          f"origin/swarm/{TASK}").strip(), TASK, "fixture: git reads the line as the trailer")
                both = [TASK, TASK2]
                self.assertEqual(self.in_progress(repo), {"--json": both, "show --json": both, "show": both},
                                 "fixture: the branch side reads the key as git does")
                landed = self.github_squash(repo, first)
                expected = [(TASK, "on-trunk", [landed]), (TASK2, "on-trunk", [landed])]
                self.assertEqual(self.listed(repo, "AUTH-001"), expected,
                                 f"AUTH-001's squash names TASK on a line git reads as Swarm-Task ({line!r})")
                self.delete_branches(repo)
                self.assertEqual(self.listed(repo, "AUTH-001"), expected, "deleting the branches moves nothing")

    def test_LEDGER_014_S2_breaker9_a_part_of_line_as_git_reads_it_keeps_its_task_under_that_story_ESC_1015(self):
        """ESC-1015: TASK is AUTH-001's, its paragraph says `Part-of : AUTH-001` (or the id folded onto the next line);
        TASK2 is AUTH-002's, its paragraph last (the trailer block). Once the branches are deleted, TASK stays under
        AUTH-001, as its own paragraph names it; it moved to AUTH-002."""
        for n, part in enumerate(("Part-of : AUTH-001", "Part-of:\n  AUTH-001")):
            with self.subTest(part=part):
                first = f"{part}\nSwarm-Task: {TASK}"
                repo = self.two_deliveries(f"p{n}", first, ("AUTH-001", "AUTH-002"))
                landed = self.github_squash(repo, first, "AUTH-002")
                each = {"AUTH-001": [(TASK, "on-trunk", [landed])], "AUTH-002": [(TASK2, "on-trunk", [landed])]}
                self.assertEqual({sid: self.listed(repo, sid) for sid in each}, each,
                                 "fixture: each task under its branch's story while the branches are on origin")
                self.delete_branches(repo)
                self.assertEqual({sid: self.listed(repo, sid) for sid in each}, each,
                                 f"TASK's paragraph names AUTH-001 on a line git reads as Part-of ({part!r})")

    def test_LEDGER_014_S2_breaker9_show_and_a_shallow_json_say_the_swarm_list_was_cut_ESC_1016(self):
        """ESC-1016: three landings of AUTH-001 and the cap lowered to 2: `--json`'s swarm.error names the cut, and
        `show` (text and --json) of AUTH-001, which lost an entry, says the same; a depth-1 clone reading the snapshot
        written under that cap carries the same error. show said nothing, the shallow `--json` null."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness", {".keelokit/state.toml": SNAPSHOT_ON})
        for task in (TASK, TASK2, TASK3):
            repo.commit(f"feat: piece {task}\n\nPart-of: AUTH-001\nSwarm-Task: {task}")
        repo.publish()
        cap = {"KEELOKIT_SWARM_ENTRIES": "2"}
        data = read_json(self, repo)
        self.assertEqual((len(by_id(data)["AUTH-001"]["swarm"]), data["swarm"]["error"]), (3, None),
                         "fixture: three landings, three entries, no cut")
        self.assertNotIn("cut", show_text(self, repo, "AUTH-001"), "fixture: uncut, show says nothing of a cut")
        data = read_json(self, repo, cap)
        error = data["swarm"]["error"]
        self.assertEqual(len(by_id(data)["AUTH-001"]["swarm"]), 2, "fixture: the cap of 2 cuts AUTH-001's list")
        self.assertIsInstance(error, str, "fixture: --json's swarm.error names the cut")
        with self.subTest(view="show"):
            r = repo.ledger("show", "AUTH-001", extra_env=cap)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(error, r.stdout, "show says the swarm list was cut")
        with self.subTest(view="show --json"):
            r = repo.ledger("show", "AUTH-001", "--json", extra_env=cap)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(json.loads(r.stdout).get("swarm_error"), error, "show --json carries swarm.error's text")
        r = repo.ledger("snapshot", extra_env={**cap, "KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("fetch", "-q", "origin")
        self.assertEqual(json.loads(repo.git("show", "origin/keelokit/ledger:ledger.json"))["swarm"]["error"], error,
                         "fixture: the snapshot stores the cut")
        shallow = repo.clone("shallow", depth=1)
        shallow.state(SNAPSHOT_ON)
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        sdata = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(sdata["history"].startswith("snapshot:"), sdata["history"])
        with self.subTest(view="shallow --json"):
            self.assertEqual(sdata["swarm"]["error"], error, "the shallow --json carries the snapshot's stored error")
        with self.subTest(view="shallow show --json"):
            self.assertEqual(show_json(self, shallow, "AUTH-001").get("swarm_error"), error)

    def test_LEDGER_014_S4_breaker9_a_too_deep_snapshot_is_unreadable_never_exit_2_ESC_1017(self):
        """ESC-1017: the snapshot's swarm list for AUTH-001 nests 20000 `[`. A depth-1 clone's `--json`, `show` and
        `check --json` exit 0 or 1 as without a snapshot, the snapshot read as unreadable (history incomplete): they
        exited 2 (RecursionError, which parse_snapshot did not catch)."""
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness", {".keelokit/state.toml": SNAPSHOT_ON})
        repo.publish()
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("fetch", "-q", "origin")
        snap = json.loads(repo.git("show", "origin/keelokit/ledger:ledger.json"))
        for s in snap["stories"]:
            if s["id"] == "AUTH-001":
                s["swarm"] = "DEEP"
        deep = json.dumps(snap, indent=1).replace('"DEEP"', "[" * 20000 + "]" * 20000)
        with self.assertRaises(RecursionError, msg="fixture: too deep for Python's JSON reader"):
            json.loads(deep)
        write_snapshot(repo, deep)
        shallow = repo.clone("shallow", depth=1)
        shallow.state(SNAPSHOT_ON)
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        self.assertIn("[" * 20000, shallow.git("show", "origin/keelokit/ledger:ledger.json"),
                      "fixture: the clone holds the deep snapshot")
        for args in (("--json",), ("show", "AUTH-001"), ("check", "--json")):
            with self.subTest(args=args):
                r = shallow.ledger(*args)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn(r.returncode, (0, 1), f"exit {r.returncode}: {r.stdout[-500:]}{r.stderr[-500:]}")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertEqual(data["history"], "incomplete", "the deep snapshot is unreadable: no snapshot answers")


class SwarmPhaseGateTest(LedgerCase):
    """S6, the gate of phase 3 (docs/ledger.md, "Plan") for Harbor 0.6.0: convoy 12 carries two swarm deliveries of
    AUTH-008 (Ana's and Bo's) and the session's own closing commit, and sails; convoy 13, open, carries a swarm
    delivery of AUTH-009 sealed on its head. A Harbor logbook, Swarm state (the swarm/* branches and their trailers)
    and trunk commits, nothing else."""

    def project(self) -> GitRepo:
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-008", "AUTH-009")
        repo.publish()
        repo.state("[ledger]\nstale_days = 100000\n")
        self.before = repo.sha()
        self.ana = swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-008", TASK))[0]
        self.bo = swarm_branch(repo, TASK2, "Bo Helper", delivery("AUTH-008", TASK2))[0]
        self.close = repo.on_branch("claude/auth-008", "feat: AUTH-008\n\nWhat was decided.\n\nStory: AUTH-008",
                                    keep=True)[0]
        repo.git("fetch", "-q", "origin")
        repo.git("checkout", "-q", "-b", "convoy/12")
        for branch, head in ((f"swarm/{TASK}", self.ana), (f"swarm/{TASK2}", self.bo), ("claude/auth-008", self.close)):
            repo.merge(f"origin/{branch}", f"convoy 12: merge {branch}@{head[:12]}\n\nConvoy: 12")
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--ff-only", "convoy/12")
        self.after = repo.sha()
        repo.publish("main", "convoy/12")
        self.cy = swarm_branch(repo, TASK3, "Cy Helper", delivery("AUTH-009", TASK3))[0]
        repo.git("fetch", "-q", "origin")
        write_logbook(repo, {
            "harbor/convoys/12.toml": convoy_toml(12, "sailed", [(f"swarm/{TASK}", self.ana, "AUTH-008"),
                                                                 (f"swarm/{TASK2}", self.bo, "AUTH-008"),
                                                                 ("claude/auth-008", self.close, "AUTH-008")],
                                                  sail=(self.before, self.after),
                                                  events=[("2026-11-20T10:00:00Z", "acct/host/s0", "sailed",
                                                           f"main {self.after[:12]}")]),
            "harbor/convoys/13.toml": convoy_toml(13, "assembling", [(f"swarm/{TASK3}", self.cy, "AUTH-009")]),
            f"harbor/runs/{self.cy}.toml": run_toml(self.cy),
            "harbor/main.toml": (f'schema = 1\nhead = "{self.after}"\n\n[[moves]]\nfrom = "{self.before}"\n'
                                 f'to = "{self.after}"\nseen = "2026-11-20T10:00:07Z"\ncause = "convoy 12"\n'),
        })
        return repo

    def test_LEDGER_014_S6_show_says_each_pieces_story_author_and_convoy(self):
        repo = self.project()
        data = show_json(self, repo, "AUTH-008")
        self.assertEqual((data["id"], data["state"], data["convoy"], data["since_exact"]), ("AUTH-008", "on-trunk", 12, True))
        self.assertEqual(data["swarm"], [
            {"task": TASK, "state": "on-trunk", "branch": None, "head": None, "commits": [self.ana],
             "authors": ["Ana Helper"], "convoy": 12},
            {"task": TASK2, "state": "on-trunk", "branch": None, "head": None, "commits": [self.bo],
             "authors": ["Bo Helper"], "convoy": 12}])
        pieces = {c["sha"]: c for c in data["why"]["commits"]}
        self.assertEqual({k: (pieces[k]["kind"], pieces[k]["swarm_task"], pieces[k]["author"])
                          for k in (self.ana, self.bo, self.close)},
                         {self.ana: ("Part-of", TASK, "Ana Helper"), self.bo: ("Part-of", TASK2, "Bo Helper"),
                          self.close: ("Story", None, "T")})
        out = show_text(self, repo, "AUTH-008")
        self.assertIn("state: on-trunk since 2026-11-20T10:00:07Z (exact)", out)
        self.assertIn("convoy: 12", out)
        self.assertIn(f"  {TASK} · on-trunk · convoy 12 · by Ana Helper", out)
        self.assertIn(f"  {TASK2} · on-trunk · convoy 12 · by Bo Helper", out)
        self.assertIn(f"    swarm: {TASK} · Ana Helper", out)
        self.assertIn(f"    swarm: {TASK2} · Bo Helper", out)

    def test_LEDGER_014_S6_an_open_convoy_carrying_a_swarm_delivery_names_it_before_it_lands(self):
        repo = self.project()
        data = show_json(self, repo, "AUTH-009")
        self.assertEqual((data["state"], data["convoy"]), ("delivered", 13))
        self.assertEqual(data["swarm"], [{"task": TASK3, "state": "in-progress", "branch": f"swarm/{TASK3}",
                                          "head": self.cy, "commits": [self.cy], "authors": ["Cy Helper"],
                                          "convoy": 13}])
        self.assertIn(f"  {TASK3} · in-progress · swarm/{TASK3}@{self.cy[:12]} · convoy 13 · by Cy Helper",
                      show_text(self, repo, "AUTH-009"))

    def test_LEDGER_014_S6_the_spanish_card_says_the_same(self):
        repo = self.project()
        repo.state('[ledger]\nstale_days = 100000\n[dashboard]\nlang = "es"\n')
        out = show_text(self, repo, "AUTH-008")
        self.assertIn("entregas del enjambre:", out)
        self.assertIn(f"  {TASK} · en trunk · convoy 12 · de Ana Helper", out)

    def test_LEDGER_014_S6_check_is_clean_and_the_plugins_ledger_is_the_projects(self):
        repo = self.project()
        self.assertEqual(check_json(self, repo), (0, []))
        self.assertEqual((REPO / "template/.keelokit/bin/ledger.py").read_bytes(),
                         (REPO / ".keelokit/bin/ledger.py").read_bytes())


def ledger_module():
    """ledger.py imported as a module, for the units that need no repository."""
    spec = importlib.util.spec_from_file_location("ledger_under_test", LEDGER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CountingGraph(dict):
    """A parent graph that counts how often it is read."""

    def __init__(self, *args):
        super().__init__(*args)
        self.reads = 0

    def get(self, key, default=None):
        self.reads += 1
        return super().get(key, default)

    def __getitem__(self, key):
        self.reads += 1
        return super().__getitem__(key)


def reference_attributing_merges(ledger, graph: dict, log: list[dict], arrival_of: dict, wanted: list[str]) -> dict:
    """LEDGER-014's attributing_merges as it shipped (one walk per merge): the answer the faster one must give."""
    by_sha = {c["sha"]: c for c in log}
    groups: dict = {}
    for sha in wanted:
        groups.setdefault(arrival_of[sha], set())
    for sha, a in arrival_of.items():
        if a in groups:
            groups[a].add(sha)
    found: dict = {}
    for a, group in sorted(groups.items()):
        merges = sorted(m for m in group if len(graph.get(m, ())) > 1 and m in by_sha
                        and (by_sha[m]["story"] or by_sha[m]["part_of"]))
        outside = {p for x in group for p in graph.get(x, ())} - group if merges else set()
        for m in merges:
            parents = graph[m]
            mainline = ledger.reach_until(graph, parents[:1], outside)
            brought = ledger.reach_until(graph, parents[1:], outside | mainline)
            for sha in wanted:
                if sha in brought:
                    found.setdefault(sha, set()).update(by_sha[m]["story"], by_sha[m]["part_of"])
    return found


def side_history(merges: int, chain: int) -> tuple[dict, list[dict], dict, str]:
    """One arrival group: trunk base B, then a merge M (no trailers) of a side history of `chain` commits whose every
    (chain // merges)-th commit is a merge with `Part-of: S-<k>`, ending in a merge `Part-of: AUTH-1` that brings w
    (`Swarm-Task:` only, off B). (graph, log, arrival_of, w)."""
    graph = {"B": []}
    log = [{"sha": "B", "story": [], "part_of": []}]
    graph["w"] = ["B"]
    log.append({"sha": "w", "story": [], "part_of": []})
    prev, step = "B", max(chain // merges, 1)
    for k in range(1, chain + 1):
        sha = f"x{k}"
        if k % step == 0:
            graph[f"y{k}"] = [prev]
            log.append({"sha": f"y{k}", "story": [], "part_of": []})
            graph[sha] = [prev, f"y{k}"]
            log.append({"sha": sha, "story": [], "part_of": [f"S-{k}"]})
        else:
            graph[sha] = [prev]
            log.append({"sha": sha, "story": [], "part_of": []})
        prev = sha
    graph["top"] = [prev, "w"]
    log.append({"sha": "top", "story": [], "part_of": ["AUTH-1"]})
    graph["M"] = ["B", "top"]
    log.append({"sha": "M", "story": [], "part_of": []})
    arrival_of = {sha: ("B" if sha == "B" else "M") for sha in graph}
    return graph, log, arrival_of, "w"


class SwarmMergeWalkTest(unittest.TestCase):
    """HARN-022 S5 (C1): finding a delivery's story through the merges of its arrival is near-linear in the group."""

    def test_HARN_022_S5_attributing_merges_reads_the_graph_in_proportion_to_the_group(self):
        ledger = ledger_module()
        reads = {}
        for merges, chain in ((100, 1000), (200, 2000), (400, 4000)):
            graph, log, arrival_of, w = side_history(merges, chain)
            counted = CountingGraph(graph)
            found = ledger.attributing_merges(counted, log, arrival_of, [w])
            self.assertEqual(found, {w: {"AUTH-1"}})
            reads[merges] = counted.reads
            # a few reads per commit of the group, never one walk of the group per merge
            self.assertLessEqual(counted.reads, 8 * len(graph), (merges, chain, counted.reads, len(graph)))
        self.assertLess(reads[400], 3 * reads[200], reads)  # doubling the group about doubles the reads

    def test_HARN_022_S5_it_answers_what_the_walk_per_merge_answered(self):
        ledger = ledger_module()
        rng = random.Random(22)
        for case in range(60):
            graph = {"r": []}
            order = ["r"]
            log = [{"sha": "r", "story": [], "part_of": []}]
            for i in range(rng.randint(5, 40)):
                sha = f"c{i}"
                k = rng.choice((1, 1, 2, 2, 3))
                parents = list(dict.fromkeys(rng.choice(order) for _ in range(k)))
                graph[sha] = parents
                order.append(sha)
                ids = [f"S-{i}"] if len(parents) > 1 and rng.random() < 0.7 else []
                log.append({"sha": sha, "story": ids[:1] if rng.random() < 0.3 else [],
                            "part_of": ids})
            chain = ledger.first_parent_chain(graph, order[-1])
            placed = ledger.arrivals(graph, order[-1])
            arrival_of = placed[0]
            wanted = [s for s in arrival_of if rng.random() < 0.4]
            with self.subTest(case=case):
                self.assertTrue(chain)
                self.assertEqual(ledger.attributing_merges(graph, log, arrival_of, wanted),
                                 reference_attributing_merges(ledger, graph, log, arrival_of, wanted))


class SwarmSnapshotInProgressTest(LedgerCase):
    """HARN-022 S6 (C2): a shallow clone re-checks the snapshot's in-progress deliveries too."""

    def test_HARN_022_S6_a_delivery_in_progress_at_the_snapshot_then_merged_and_reverted_is_not_in_progress(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001", "AUTH-002")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))
        repo.git("fetch", "-q", "origin")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        snap = json.loads(repo.git("show", "origin/keelokit/ledger:ledger.json"))
        self.assertEqual([e["state"] for e in by_id(snap)["AUTH-001"]["swarm"]], ["in-progress"], "fixture")
        merge = repo.merge(f"origin/swarm/{TASK}", f"Merge swarm/{TASK}")
        repo.git("revert", "--no-edit", "-m", "1", merge, when=repo.next_date())
        repo.publish()
        shallow = repo.clone("shallow", depth=3)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        s = by_id(data)["AUTH-001"]
        self.assertNotIn("in-progress", [e["state"] for e in s["swarm"]])
        self.assertNotIn(f"{TASK} · in-progress", show_text(self, shallow, "AUTH-001"))

    def test_HARN_022_S6_a_snapshot_of_the_trunks_tip_keeps_its_in_progress_delivery(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))
        repo.git("fetch", "-q", "origin")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shallow = repo.clone("shallow", depth=1)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        s = by_id(json.loads(shallow.ledger("--json").stdout))["AUTH-001"]
        self.assertEqual([(e["task"], e["state"]) for e in s["swarm"]], [(TASK, "in-progress")])


FORMAT = "\u202e\u2066\u2067\u2068\u2069\u200b\u200d\ufeff\u2028\u2029\u061c\u00ad"


class TerminalSafeTextTest(LedgerCase):
    """HARN-022 S7 (C3): no format character, line or paragraph separator reaches the terminal."""

    def test_HARN_022_S7_every_format_character_and_separator_is_screened(self):
        ledger = ledger_module()
        for cp in range(0x110000):
            ch = chr(cp)
            if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp"):
                with self.subTest(cp=hex(cp)):
                    self.assertTrue(ledger.SWARM_UNSAFE.search(ch))
                    if ch not in "\t\n":
                        self.assertTrue(ledger.CONTROL.search(ch))
        for ch in "aé漢😀 -·—…":
            self.assertIsNone(ledger.CONTROL.search(ch), ch)

    def test_HARN_022_S7_authors_and_subjects_reach_show_and_check_screened(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        head = swarm_branch(repo, TASK, f"Ana{FORMAT}Helper", f"feat: piece{FORMAT}x\n\nPart-of: AUTH-001\n"
                            f"Swarm-Task: {TASK}")[0]
        repo.git("fetch", "-q", "origin")
        repo.merge(f"origin/swarm/{TASK}", f"Merge swarm/{TASK}")
        repo.commit(f"fix: trunk{FORMAT}subject\n\nPart-of: AUTH-001")
        repo.publish()
        for args in (("show", "AUTH-001"), ("show", "AUTH-001", "--full"), ("check",), ("--release", "v9.9.9")):
            r = repo.ledger(*args)
            self.assertNotIn("Traceback", r.stderr)
            for ch in FORMAT:
                with self.subTest(args=args, ch=hex(ord(ch))):
                    self.assertNotIn(ch, r.stdout)
                    self.assertNotIn(ch, r.stderr)
        self.assertIn("Ana", show_text(self, repo, "AUTH-001"))
        commits = show_json(self, repo, "AUTH-001")["why"]["commits"]
        (c,) = [c for c in commits if c["sha"] == head]
        self.assertFalse(any(ch in c["author"] for ch in FORMAT), c["author"])
        s = by_id(read_json(self, repo))["AUTH-001"]
        self.assertFalse(any(ch in a for e in s["swarm"] for a in e["authors"] for ch in FORMAT))


class ShowAuthorsOnceTest(LedgerCase):
    """HARN-022 S8 (C4): show and show --json ask git for authors once."""

    def counted(self, repo: GitRepo, *args: str) -> list[str]:
        bindir = self.tmp / "shim"
        bindir.mkdir(exist_ok=True)
        log = self.tmp / f"argv-{uuid.uuid4().hex}.log"
        log.touch()
        real = shutil.which("git", path=clean_env(self.tmp)["PATH"])
        shim = bindir / "git"
        shim.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{log}"\nexec "{real}" "$@"\n')
        shim.chmod(0o755)
        r = repo.ledger(*args, path=f"{bindir}{os.pathsep}{clean_env(self.tmp)['PATH']}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return log.read_text().splitlines()

    def test_HARN_022_S8_show_and_show_json_make_one_authors_call(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001", "AUTH-002")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))
        swarm_branch(repo, TASK2, "Bo Helper", delivery("AUTH-002", TASK2))
        repo.git("fetch", "-q", "origin")
        repo.merge(f"origin/swarm/{TASK}", f"Merge swarm/{TASK}")
        repo.commit("fix: more\n\nPart-of: AUTH-001")
        repo.on_branch("claude/auth-001", "wip\n\nPart-of: AUTH-001", keep=True)
        repo.git("fetch", "-q", "origin")
        repo.publish()
        for args in (("show", "AUTH-001"), ("show", "AUTH-001", "--json"), ("show", "AUTH-002", "--json")):
            with self.subTest(args=args):
                calls = self.counted(repo, *args)
                self.assertEqual(sum("--no-mailmap" in c for c in calls), 1, calls)
        out = show_text(self, repo, "AUTH-001")
        self.assertIn("Ana Helper", out)
        why = show_json(self, repo, "AUTH-001")["why"]
        self.assertTrue(all(c["author"] for c in why["commits"]), why["commits"])


class HarnSwarmRound1Test(LedgerCase):
    """HARN-022 cold breaker, round 1 (ESC-358, ESC-359): each finding reproduced as a failing test first."""

    def test_HARN_022_S5_breaker1_memory_stays_linear_when_every_commit_is_wanted_ESC_358(self):
        import tracemalloc
        ledger = ledger_module()

        def peak(n: int) -> int:
            side = [f"s{i}" for i in range(n)]
            graph = {"B": [], **{side[i]: [side[i - 1]] if i else ["B"] for i in range(n)}, "M": ["B", side[-1]]}
            log = [{"sha": x, "story": [], "part_of": []} for x in side + ["B"]]
            log.append({"sha": "M", "story": ["AUTH-1"], "part_of": []})
            arrival_of = ledger.arrivals(graph, "M")[0]
            tracemalloc.start()
            found = ledger.attributing_merges(graph, log, arrival_of, side)
            _, top = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            # every piece up to the cap per arrival (SWARM_BITS × SWARM_PASSES: information only, as SWARM_MERGES)
            self.assertEqual(len(found), min(n, ledger.SWARM_BITS * ledger.SWARM_PASSES))
            return top

        small, large = peak(4000), peak(16000)
        # four times the commits: about four times the memory (a mask per commit of the group made it sixteen)
        self.assertLess(large, 6 * small, (small, large))

    def test_HARN_022_S6_breaker1_a_delivery_squashed_onto_the_trunk_after_the_snapshot_is_not_in_progress_ESC_359(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        commit_harness(repo, "chore: snapshot on\n\nNo-story: harness",
                       {".keelokit/state.toml": '[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n'})
        for i in range(6):
            repo.commit(f"docs: d{i}\n\nNo-story: docs", {f"docs/{i}.md": "x\n"})
        repo.publish()
        swarm_branch(repo, TASK, "Ana Helper", delivery("AUTH-001", TASK))
        repo.git("fetch", "-q", "origin")
        r = repo.ledger("snapshot", extra_env={"KEELOKIT_SNAPSHOT_AT": "2026-11-20T10:00:00Z"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo.git("merge", "-q", "--squash", f"origin/swarm/{TASK}")
        repo.git("commit", "-q", "-m", f"feat: piece (squash)\n\nPart-of: AUTH-001\nSwarm-Task: {TASK}",
                 when=repo.next_date())
        repo.git("push", "-q", "origin", "--delete", f"swarm/{TASK}")
        repo.publish()
        shallow = repo.clone("shallow", depth=3)
        shallow.state('[ledger]\nstale_days = 100000\nsnapshot = "keelokit/ledger"\n')
        shallow.git("fetch", "-q", "--depth=1", "origin", "keelokit/ledger:refs/remotes/origin/keelokit/ledger")
        data = json.loads(shallow.ledger("--json").stdout)
        self.assertTrue(data["history"].startswith("snapshot:"), data["history"])
        self.assertNotIn("in-progress", [e["state"] for e in by_id(data)["AUTH-001"]["swarm"]])


def wide_frontier(n: int) -> tuple[dict, list[dict], dict, list[str]]:
    """n swarm pieces (no trailers, all wanted) off B, each brought by two chains of Part-of: merges joined at the top,
    so every piece is read late: the walk's frontier holds every piece at once."""
    rng = random.Random(1)
    graph = {"B": []}
    log = [{"sha": "B", "story": [], "part_of": []}]
    pm = pp = "B"
    for k in range(n):
        w = "%040x" % rng.getrandbits(160)
        graph[w] = ["B"]
        log.append({"sha": w, "story": [], "part_of": []})
        m, p = "m%07d" % k, "p%07d" % k
        graph[m], graph[p] = [pm, w], [pp, w]
        log += [{"sha": m, "story": [], "part_of": [f"S-{k}"]}, {"sha": p, "story": [], "part_of": [f"S-{k}"]}]
        pm, pp = m, p
    graph["J"], graph["T"] = [pm, pp], ["B", "J"]
    log += [{"sha": "J", "story": [], "part_of": []}, {"sha": "T", "story": [], "part_of": []}]
    arrival = {s: ("B" if s == "B" else "T") for s in graph}
    return graph, log, arrival, [c["sha"] for c in log if c["sha"] not in ("B", "T", "J") and not c["part_of"]]


class HarnSwarmRound2Test(LedgerCase):
    """HARN-022 cold breaker, round 2 (ESC-362..364): each finding reproduced as a failing test first."""

    def test_HARN_022_S5_breaker2_memory_stays_linear_with_a_wide_frontier_ESC_362(self):
        import tracemalloc
        ledger = ledger_module()

        def per_commit(n: int) -> float:
            graph, log, arrival, wanted = wide_frontier(n)
            tracemalloc.start()
            ledger.attributing_merges(graph, log, arrival, wanted)
            _, top = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            return top / len(graph)

        small, large = per_commit(8000), per_commit(32000)
        self.assertLess(large, 1.25 * small, (small, large))
        # and the time: at most SWARM_PASSES passes over the group, whatever the number of wanted commits (counted)
        passes = []
        real = ledger.swarm_pass
        ledger.swarm_pass = lambda *args: (passes.append(1), real(*args))[1]
        try:
            for n in (2000, 32000):
                graph, log, arrival, wanted = wide_frontier(n)
                rename = {f"m{k:07d}": f"a{n - k:07d}" for k in range(n)}  # the asked merges are the top ones now
                graph = {rename.get(s, s): [rename.get(p, p) for p in ps] for s, ps in graph.items()}
                log = [{**c, "sha": rename.get(c["sha"], c["sha"])} for c in log]
                arrival = {rename.get(s, s): v for s, v in arrival.items()}
                passes.clear()
                found = ledger.attributing_merges(graph, log, arrival, wanted)
                self.assertLessEqual(len(passes), ledger.SWARM_PASSES, n)
                self.assertGreater(len(found), 0)
        finally:
            ledger.swarm_pass = real

    def test_HARN_022_S7_breaker2_risky_and_the_summary_print_screened_ESC_363(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001", "AUTH-002")
        repo.commit("docs: touches\n\nNo-story: docs", {"backlog/stories/AUTH-001-s.md": (
            '+++\nid = "AUTH-001"\nepic = "AUTH"\ntitle = "One"\nwave = 1\ndepends_on = []\n'
            f'touches = ["apps/x{FORMAT}.ts"]\ndimensions = ["logic"]\nrisky = true\n+++\n# One\n')})
        commit_harness(repo, "chore: risky\n\nNo-story: harness", {".keelokit/risky.toml": 'paths = ["apps/**"]\n'})
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        repo.on_branch(f"feat\u202e\u2066x", "wip\n\nPart-of: AUTH-002", keep=True)
        repo.git("fetch", "-q", "origin")
        for args in (("risky", "AUTH-001"), ()):
            r = repo.ledger(*args)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
            for ch in FORMAT:
                with self.subTest(args=args, ch=hex(ord(ch))):
                    self.assertNotIn(ch, r.stdout + r.stderr)

    def test_HARN_022_S7_breaker2_a_branch_named_with_a_line_separator_breaks_nothing_ESC_364(self):
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-001")
        repo.state("[ledger]\nstale_days = 100000\n")
        repo.publish()
        for sep in ("\u2028", "\u2029", "\u0085"):
            repo.on_branch(f"feat{sep}x", "wip\n\nPart-of: AUTH-001", keep=True)
        repo.git("fetch", "-q", "origin")
        for args in (("check", "--json"), ("show", "AUTH-001"), (), ("--json",)):
            with self.subTest(args=args):
                r = repo.ledger(*args)
                self.assertNotIn("the ledger failed", r.stderr)
                self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        self.assertEqual(by_id(read_json(self, repo))["AUTH-001"]["state"], "in-progress")


class HarnSwarmRound3Test(LedgerCase):
    """HARN-022 cold breaker, round 3 (ESC-368): the pre-push hook's lines are screened as check's are."""

    def test_HARN_022_S7_breaker3_the_pre_push_hook_prints_branch_names_screened_ESC_368(self):
        from test_ledger import prepush, to_main
        name = "train-\u202egpj.exe\u2028errorFORGED\u200b"
        repo = GitRepo(self.tmp)
        repo.plan("AUTH-006", "AUTH-007")
        since = repo.commit("chore: adopt the ledger\n\nNo-story: harness")
        repo.publish()
        repo.state(f'[ledger]\nsince = "{since}"\nenforce = "block"\n')
        repo.on_branch(name, "wip: auth 6\n\nPart-of: AUTH-006", "feat: auth 7\n\nWhy.\n\nStory: AUTH-007")
        repo.publish()
        repo.git("merge", "-q", "--squash", f"origin/{name}")
        repo.git("commit", "-q", "-m", "Train 3 (#9)\n\nWhy.\n\nStory: AUTH-007", when=repo.next_date())
        r = prepush(self, repo, to_main(repo))
        self.assertIn("SQUASH_LOST_TRAILERS", r.stderr)
        for ch in "\u202e\u2028\u200b":
            with self.subTest(ch=hex(ord(ch))):
                self.assertNotIn(ch, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
