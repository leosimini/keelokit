"""HARN-036: the git pre-commit judges exactly the tree git commits. Run: python3 -m unittest discover -s tests

The states below are built by category (file names git spells otherwise, an index whose cached tree or sparse
entries disagree with its entries, a clean merge); fixtures are built by concatenation, so this file holds no
secret or QA-4 pattern of its own."""
import os
import shutil
import struct
import subprocess
import tempfile
import tomllib
import unittest
import zlib
from pathlib import Path

import test_guard
from test_guard import sh

REPO = Path(__file__).resolve().parents[1]
AWS_KEY = test_guard.AWS_KEY
SKIP = test_guard.SKIP
CI_LINE = test_guard.CI_LINE
LANDED_TEST = test_guard.LANDED_TEST
MIGRATION = "apps/api/prisma/migrations/0001_init/migration.sql"
ODD_NAMES = {
    "C-quoted": "café/notes",
    "newline": "line\nbreak",
    "line separator": "sep arated",
    "tab": "tab\tbed",
    "quote and backslash": 'q"uo\\te',
}
NOT_UTF8 = b"caf\xe9"  # a name that is no UTF-8 (latin-1 bytes)


# git (2.40 and later, index.skipHash) accepts an index whose trailing checksum is all zeros without checking it, so
# the hand-made indexes below need no checksum computed here.
NULL_CHECKSUM = bytes(20)


def run_git(cwd: Path, *args: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    run = subprocess.run(["git", *args], cwd=cwd, capture_output=True, env=env)
    if check and run.returncode:
        raise AssertionError(f"git {' '.join(args)}: {run.stderr.decode(errors='replace')}")
    return run


def index_entries_end(data: bytes) -> int:
    """Where a version 2 index's entries end (its extensions start)."""
    assert data[:4] == b"DIRC" and struct.unpack(">I", data[4:8])[0] == 2, "a version 2 index"
    count, i = struct.unpack(">I", data[8:12])[0], 12
    for _ in range(count):
        flags = struct.unpack(">H", data[i + 60:i + 62])[0]
        name_len = flags & 0xFFF
        entry = 62 + name_len
        i += entry + (8 - entry % 8)  # 1 to 8 NULs pad each entry
    return i


def extensions(data: bytes) -> dict[bytes, bytes]:
    out, i = {}, index_entries_end(data)
    while i < len(data) - 20:
        sig, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        out[sig] = data[i:i + 8 + size]
        i += 8 + size
    return out


def splice_tree(entries_from: bytes, tree_from: bytes) -> bytes:
    """An index with the entries of one and the cached tree (TREE extension) of the other."""
    body = entries_from[:index_entries_end(entries_from)] + extensions(tree_from)[b"TREE"]
    return body + NULL_CHECKSUM


class CommitTreeTest(unittest.TestCase):
    """HARN-036: SEC-1, SEC-2, DB-1 and QA-4 judge what git commits, whatever its names, index or sparse state.
    INV-002: the guard ends in 0 or 1, never a traceback."""

    setUp = test_guard.GuardTest.setUp
    tearDown = test_guard.GuardTest.tearDown
    def env(self) -> dict:
        """The environment with no real gitleaks, and without the replace-object variables a test that runs the guard
        in this process (test_guard's guard.main) leaves in os.environ: a test sets them itself when it means to."""
        env = test_guard.GuardRegistryTest.env(self)
        for key in ("GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE"):
            env.pop(key, None)
        return env

    def verdict(self, *extra: str, env: dict | None = None) -> int:
        run = subprocess.run(["python3", "-I", ".keelokit/bin/guard.py", "git-pre-commit", *extra], cwd=self.repo,
                             capture_output=True, text=True, env=env or self.env())
        self.assertNotIn("Traceback", run.stderr)
        self.assertIn(run.returncode, (0, 1), run.stderr)
        self.last = run.stderr
        return run.returncode

    def write(self, rel: str | bytes, content: str | bytes) -> bytes:
        name = rel if isinstance(rel, bytes) else rel.encode()
        path = os.path.join(bytes(self.repo), name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(content if isinstance(content, bytes) else content.encode())
        return name

    def stage(self, rel: str | bytes, content: str | bytes) -> None:
        name = self.write(rel, content)
        subprocess.run([b"git", b"add", b"-f", b"--", name], cwd=self.repo, check=True, capture_output=True)

    def blob(self, content: bytes) -> str:
        return subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, input=content,
                              capture_output=True, check=True).stdout.decode().strip()

    def commit_all(self, msg: str = "x") -> None:
        sh(self.repo, "git", "add", "-A", "-f")
        sh(self.repo, "git", "commit", "-qm", msg, "--no-verify")

    def install_hooks(self, *names: str) -> None:
        """The hooks the template ships, where git runs them."""
        for name in names or ("pre-commit", "pre-merge-commit"):
            shutil.copy(REPO / "template/.githooks" / name, self.repo / ".git/hooks" / name)
            (self.repo / ".git/hooks" / name).chmod(0o755)

    # S1: every staged name reaches the per-file rules as git commits it

    def test_HARN_036_S1_a_secret_in_a_file_git_spells_otherwise_is_refused(self):
        for kind, name in ODD_NAMES.items():
            for quote_path in ("true", "false"):
                with self.subTest(kind, quotePath=quote_path):
                    sh(self.repo, "git", "config", "core.quotePath", quote_path)
                    self.stage(f"{name}.txt", f"key = {AWS_KEY}\n")
                    self.assertEqual(self.verdict(), 1)
                    self.assertIn("SEC-1", self.last)
                    sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", f"{name}.txt")

    def test_HARN_036_S1_an_env_file_git_spells_otherwise_is_refused(self):
        for kind, name in ODD_NAMES.items():
            for quote_path in ("true", "false"):
                with self.subTest(kind, quotePath=quote_path):
                    sh(self.repo, "git", "config", "core.quotePath", quote_path)
                    self.stage(f"{name}/.env", "A=1\n")
                    self.assertEqual(self.verdict(), 1)
                    self.assertIn("SEC-2", self.last)
                    sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", f"{name}/.env")

    def test_HARN_036_S1_an_applied_migration_git_spells_otherwise_is_refused(self):
        for kind, name in ODD_NAMES.items():
            with self.subTest(kind):
                rel = f"apps/api/prisma/migrations/0002_{name}/migration.sql"
                self.stage(rel, "select 1;\n")
                sh(self.repo, "git", "commit", "-qm", "landed", "--no-verify")
                sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", "HEAD")
                self.stage(rel, "select 2;\n")
                self.assertEqual(self.verdict(), 1)
                self.assertIn("DB-1", self.last)
                sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", rel)
                self.assertEqual(self.verdict(), 1, "a deletion is refused too")
                sh(self.repo, "git", "reset", "-q", "--hard")

    def test_HARN_036_S1_a_QA4_pattern_in_a_file_git_spells_otherwise_is_refused(self):
        for kind, name in ODD_NAMES.items():
            with self.subTest(kind):
                self.stage(f"{name}.test.ts", SKIP)
                self.assertEqual(self.verdict(), 1)
                self.assertIn("QA-4", self.last)
                sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", f"{name}.test.ts")

    def test_HARN_036_S1_a_name_that_is_no_utf8_is_judged_under_each_locale(self):
        for locale in ("C", "C.UTF-8", "POSIX"):
            with self.subTest(locale):
                env = {**self.env(), "LC_ALL": locale, "LANG": locale}
                self.stage(NOT_UTF8 + b".env", "A=1\n")
                self.assertEqual(self.verdict(env=env), 1)
                self.assertIn("SEC-2", self.last)
                subprocess.run([b"git", b"rm", b"-q", b"--cached", b"-f", b"--", NOT_UTF8 + b".env"], cwd=self.repo)
                self.stage(NOT_UTF8 + b".txt", f"key = {AWS_KEY}\n")
                self.assertEqual(self.verdict(env=env), 1)
                self.assertIn("SEC-1", self.last)
                subprocess.run([b"git", b"rm", b"-q", b"--cached", b"-f", b"--", NOT_UTF8 + b".txt"], cwd=self.repo)

    def test_HARN_036_S1_innocent_files_with_such_names_commit(self):
        for name in [*ODD_NAMES.values(), "plain/file"]:
            self.stage(f"{name}.txt", "hello\n")
        self.stage(NOT_UTF8 + b".txt", "hello\n")
        self.assertEqual(self.verdict(), 0, self.last)

    # S2: a file is read by its object id, not by a `:path` spelling

    def test_HARN_036_S2_a_file_named_like_an_index_stage_is_read_as_itself(self):
        self.stage("x", "innocent\n")
        for stage in "0123":
            with self.subTest(stage=stage):
                self.stage(f"{stage}:x", f"key = {AWS_KEY}\n")
                self.assertEqual(self.verdict(), 1)
                self.assertIn(f"SEC-1: {stage}:x", self.last)
                sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", f"{stage}:x")
                self.stage(f"{stage}:x.test.ts", SKIP)
                self.assertEqual(self.verdict(), 1)
                self.assertIn("QA-4", self.last)
                sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", f"{stage}:x.test.ts")
        self.assertEqual(self.verdict(), 0, self.last)

    def test_HARN_036_S2_heads_copy_is_read_by_object_id_and_checked_against_its_name(self):
        """Breaker round 1: HEAD's side of a comparison was read unhashed; a HEAD blob missing, or rewritten in place to
        hold what the commit adds, hid the added lines or a changed approval table."""
        forge = test_guard.QA4AllowTest.forge_object
        cases = {"pattern": ("a.test.ts", "it('x', () => {})\n", SKIP),
                 "approval table": (".keelokit/state.toml", '[ledger.approval]\nmode = "human"\n',
                                    '[ledger.approval]\nmode = "delegated"\n')}
        for kind, (rel, before, after) in cases.items():
            for damage in ("rewritten", "missing"):
                with self.subTest(kind, damage=damage):
                    self.setUp_fresh()
                    self.stage(rel, before)
                    sh(self.repo, "git", "commit", "-qm", "before", "--no-verify")
                    oid = run_git(self.repo, "rev-parse", f"HEAD:{rel}").stdout.decode().strip()
                    if damage == "rewritten":
                        forge(self, oid, "blob", after.encode())
                    else:
                        (self.repo / ".git/objects" / oid[:2] / oid[2:]).unlink()
                    self.stage(rel, after)
                    self.assertEqual(self.verdict(), 1)
                    self.assertIn("QA-4", self.last)

    def test_HARN_036_S2_a_copy_that_cant_be_read_counts_as_changed_never_as_absent(self):
        """Breaker round 2: an unreadable copy (over the size bound, or a blob that doesn't hash to its name) read like
        an absent file: a large state.toml added the approval table, and a new file's rewritten blob added no lines."""
        self.stage(".keelokit/state.toml", '[ledger.approval]\nmode = "delegated"\n' + "# pad\n" * 200_000)
        self.assertEqual(self.verdict(), 1)
        self.assertIn("[ledger.approval]", self.last)
        sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", ".keelokit/state.toml")
        self.stage(test_guard.REGISTRY, test_guard.allow(path=None, glob='"fixtures/*.js"'))
        sh(self.repo, "git", "commit", "-qm", "the person's registry", "--no-verify")
        self.stage("fixtures/b.js", "harmless\n")
        oid = run_git(self.repo, "rev-parse", ":fixtures/b.js").stdout.decode().strip()
        test_guard.QA4AllowTest.forge_object(self, oid, "blob", SKIP.encode())
        self.assertEqual(self.verdict(), 1)
        self.assertIn("QA-4: fixtures/b.js", self.last)

    def drop_object(self, oid: str) -> None:
        (self.repo / ".git/objects" / oid[:2] / oid[2:]).unlink()

    def put_object(self, oid: str, kind: str, body: bytes) -> None:
        """Write the loose object `oid` with `body` (its own bytes put back, or other bytes under its name)."""
        path = self.repo / ".git/objects" / oid[:2] / oid[2:]
        if path.exists():
            path.chmod(0o644)
        path.write_bytes(zlib.compress(f"{kind} {len(body)}\0".encode() + body))

    def test_HARN_036_S2_a_head_that_resolves_is_read_or_nothing_is_judged(self):
        """Breaker round 4, the coordinator's rule (no fallback to empty): a HEAD commit the guard can't read hashed was
        read as a first commit, so every change against HEAD went unseen. Only an unborn HEAD is a first commit."""
        self.stage("notes.txt", "hello\n")
        sh(self.repo, "git", "commit", "-qm", "notes", "--no-verify")
        head = run_git(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        self.stage(MIGRATION, "select 2;\n")
        body = run_git(self.repo, "cat-file", "commit", head).stdout
        for damage in ("missing", "rewritten"):
            with self.subTest(damage):
                if damage == "missing":
                    self.drop_object(head)
                else:
                    self.put_object(head, "commit", body.replace(b"notes", b"other"))
                self.assertEqual(self.verdict(), 1)
                self.assertIn("HEAD's tree", self.last)
                self.put_object(head, "commit", body)
        self.setUp_fresh()
        sh(self.repo, "git", "checkout", "-q", "--orphan", "fresh")
        sh(self.repo, "git", "rm", "-rq", "--cached", ".")
        self.stage("hello.txt", "hello\n")
        self.assertEqual(self.verdict(), 0, self.last)  # an unborn HEAD: a first commit

    def test_HARN_036_S2_an_origin_main_that_resolves_is_read_or_nothing_is_judged(self):
        """Breaker round 4: an origin/main tip commit the guard can't read hashed switched DB-1 off. No origin/main at
        all is "nothing landed"."""
        sh(self.repo, "git", "checkout", "-q", "-b", "later")
        self.stage("docs/later.md", "later\n")
        sh(self.repo, "git", "commit", "-qm", "later", "--no-verify")
        tip = run_git(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        body = run_git(self.repo, "cat-file", "commit", tip).stdout
        sh(self.repo, "git", "checkout", "-q", "main")
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", tip)
        self.stage(MIGRATION, "select 2;\n")
        for damage in ("missing", "rewritten"):
            with self.subTest(damage):
                if damage == "missing":
                    self.drop_object(tip)
                else:
                    self.put_object(tip, "commit", body.replace(b"later", b"other"))
                self.assertEqual(self.verdict(), 1)
                self.assertIn("refs/remotes/origin/main", self.last)
                self.put_object(tip, "commit", body)
        sh(self.repo, "git", "reset", "-q", "--hard")
        sh(self.repo, "git", "update-ref", "-d", "refs/remotes/origin/main")
        self.stage("hello.txt", "hello\n")
        self.assertEqual(self.verdict(), 0, self.last)

    def test_HARN_036_S2_replace_refs_or_grafts_git_would_honour_refuse(self):
        """Breaker round 4: git takes an amend's parents (and more) as it parses them, replace refs and grafts
        included, while the guard reads no replace ref. While git would honour any, nothing is judged."""
        self.stage("hello.txt", "hello\n")
        head = run_git(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        sh(self.repo, "git", "update-ref", "refs/replace/" + head, head)
        self.assertEqual(self.verdict(), 1)
        self.assertIn("replace refs", self.last)
        self.assertEqual(self.verdict(env={**self.env(), "GIT_NO_REPLACE_OBJECTS": "1"}), 0, self.last)
        sh(self.repo, "git", "update-ref", "-d", "refs/replace/" + head)
        (self.repo / ".git/info").mkdir(exist_ok=True)
        (self.repo / ".git/info/grafts").write_text(head + "\n")
        for env in (self.env(), {**self.env(), "GIT_NO_REPLACE_OBJECTS": "1"}):
            self.assertEqual(self.verdict(env=env), 1)
            self.assertIn("grafts", self.last)
        (self.repo / ".git/info/grafts").unlink()
        self.assertEqual(self.verdict(), 0, self.last)

    def test_HARN_036_S2_git_variables_outside_the_hooks_own_refuse(self):
        """Breaker round 5, the coordinator's allowlist: a GIT_* variable can make git read objects, refs or files the
        guard doesn't (a replace-ref base spelled as a raw prefix among them); only what git gives a hook, and settings
        read alike, pass."""
        self.stage("hello.txt", "hello\n")
        for var, value in (("GIT_REPLACE_REF_BASE", "refs/rep"), ("GIT_REPLACE_REF_BASE", ""),
                           ("GIT_REPLACE_REF_BASE", "refs/replace/"), ("GIT_OBJECT_DIRECTORY", ".git/objects"),
                           ("GIT_ALTERNATE_OBJECT_DIRECTORIES", "/tmp"), ("GIT_GRAFT_FILE", "/tmp/g"),
                           ("GIT_NAMESPACE", "ns"), ("GIT_SHALLOW_FILE", "/tmp/s"), ("GIT_COMMON_DIR", ".git"),
                           ("GIT_TRACE", "1")):
            with self.subTest(var, value=value):
                self.assertEqual(self.verdict(env={**self.env(), var: value}), 1)
                self.assertIn(var, self.last)
                self.assertIn("unset", self.last)
        self.assertEqual(self.verdict(env={**self.env(), "GIT_AUTHOR_NAME": "A", "GIT_CONFIG_PARAMETERS": "'a.b'='c'",
                                           "GIT_NO_REPLACE_OBJECTS": ""}), 0, self.last)

    def test_HARN_036_S2_core_use_replace_refs_and_an_empty_no_replace_variable(self):
        """Breaker round 5: core.useReplaceRefs set either way refuses (the guard reads no replace ref, git reads what it
        says); GIT_NO_REPLACE_OBJECTS present with any value, as git reads it, lets replace refs be."""
        self.stage("hello.txt", "hello\n")
        for value in ("true", "false"):
            with self.subTest(value):
                sh(self.repo, "git", "config", "core.useReplaceRefs", value)
                self.assertEqual(self.verdict(), 1)
                self.assertIn("core.useReplaceRefs", self.last)
                sh(self.repo, "git", "config", "--unset", "core.useReplaceRefs")
        head = run_git(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        sh(self.repo, "git", "update-ref", "refs/replace/" + head, head)
        self.assertEqual(self.verdict(env={**self.env(), "GIT_NO_REPLACE_OBJECTS": ""}), 0, self.last)

    def padded(self, commit: str) -> str:
        """A commit with `commit`'s tree, every directory entry's mode spelled with a leading zero (old tools wrote
        such trees; git reads them by their type bits)."""
        def rewrite(tree: str) -> str:
            raw, out, at = self.tree_body(tree), b"", 0
            while at < len(raw):
                space, nul = raw.find(b" ", at), raw.find(b"\0", at)
                mode, name, oid = raw[at:space], raw[space + 1:nul], raw[nul + 1:nul + 21]
                if mode == b"40000":
                    mode, oid = b"040000", bytes.fromhex(rewrite(oid.hex()))
                out += mode + b" " + name + b"\0" + oid
                at = nul + 21
            return subprocess.run(["git", "hash-object", "-w", "-t", "tree", "--literally", "--stdin"], cwd=self.repo,
                                  input=out, capture_output=True, check=True).stdout.decode().strip()
        tree = rewrite(run_git(self.repo, "rev-parse", f"{commit}^{{tree}}").stdout.decode().strip())
        return run_git(self.repo, "commit-tree", tree, "-m", "padded").stdout.decode().strip()

    def test_HARN_036_S2_a_tree_mode_git_never_writes_refuses_on_either_side(self):
        """Breaker round 5: the walk read a directory only under the mode git writes; a zero-padded one read as a file
        on HEAD's side and as absent on origin/main's, and DB-1 went unseen."""
        padded = self.padded("HEAD")
        with self.subTest("HEAD's side"):
            sh(self.repo, "git", "reset", "-q", "--soft", padded)
            self.stage(MIGRATION, "select 2;\n")
            self.assertEqual(self.verdict(), 1)
            self.assertIn("HEAD's tree", self.last)
        with self.subTest("origin/main's side"):
            self.setUp_fresh()
            sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", self.padded("HEAD"))
            self.stage(MIGRATION, "select 2;\n")
            self.assertEqual(self.verdict(), 1)
            self.assertIn("DB-1", self.last)

    def test_HARN_036_S2_an_origin_main_ref_that_is_there_but_broken_refuses(self):
        """Breaker round 5: a broken loose ref over a packed one, or a dangling symref, read as no origin/main."""
        self.stage("hello.txt", "hello\n")
        sh(self.repo, "git", "pack-refs", "--all")
        loose = self.repo / ".git/refs/remotes/origin/main"
        for content in ("not an object id\n", "ref: refs/remotes/origin/gone\n"):
            with self.subTest(content):
                loose.parent.mkdir(parents=True, exist_ok=True)
                loose.write_text(content)
                self.assertEqual(self.verdict(), 1)
                self.assertIn("refs/remotes/origin/main", self.last)
        loose.unlink()
        self.assertEqual(self.verdict(), 0, self.last)

    def test_HARN_036_S2_everyday_commits_pass_with_the_hooks_environment(self):
        """The coordinator's check: an amend and a commit in a linked worktree, through the real hooks, pass."""
        self.install_hooks()
        self.stage("a.txt", "a\n")
        for args in (["commit", "-qm", "a"], ["commit", "-q", "--amend", "-m", "a2"]):
            run = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True, env=self.env())
            self.assertEqual(run.returncode, 0, run.stderr)
        wt = Path(tempfile.mkdtemp()) / "wt"
        run_git(self.repo, "worktree", "add", "-q", str(wt), "-b", "wt")
        (wt / "w.txt").write_text("w\n")
        run_git(wt, "add", "w.txt")
        run = subprocess.run(["git", "commit", "-qm", "w"], cwd=wt, capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        shutil.rmtree(wt.parent)

    def test_HARN_036_S2_config_from_the_environment_changes_nothing_the_guard_reads(self):
        """The coordinator's rule after round 5: config from any source reaches the guard's git calls (this container
        sets GIT_CONFIG_COUNT for every one), so none may change what they return: a textconv driver with its
        attribute, an external diff, prefixes, colour, quoting, copy detection, the diff algorithm and order file."""
        self.stage(".gitattributes", "*.ts diff=hide\n")
        self.stage("a.test.ts", "it('x', () => {})\n")
        sh(self.repo, "git", "commit", "-qm", "attributes", "--no-verify")
        settings = [("diff.hide.textconv", "sh -c 'true'"), ("diff.hide.command", "true"), ("diff.external", "true"),
                    ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("color.ui", "always"),
                    ("color.diff", "always"), ("core.quotePath", "false"), ("diff.renames", "copies"),
                    ("diff.algorithm", "patience"), ("diff.orderFile", "/nonexistent"), ("diff.context", "5"),
                    ("diff.interHunkContext", "9"), ("diff.suppressBlankEmpty", "true"), ("diff.relative", "true")]
        env = {**self.env(), "GIT_CONFIG_COUNT": str(len(settings))}
        for n, (key, value) in enumerate(settings):
            env[f"GIT_CONFIG_KEY_{n}"], env[f"GIT_CONFIG_VALUE_{n}"] = key, value
        self.stage("a.test.ts", "it('x', () => {})\n" + SKIP)
        self.assertEqual(self.verdict(env=env), 1)
        self.assertIn("QA-4: a.test.ts adds", self.last)
        sh(self.repo, "git", "reset", "-q", "--", "a.test.ts")
        self.stage("caf\u00e9/notes.txt", f"key = {AWS_KEY}\n")
        self.assertEqual(self.verdict(env=env), 1)
        self.assertIn("SEC-1", self.last)
        sh(self.repo, "git", "rm", "-q", "--cached", "-f", "--", "caf\u00e9/notes.txt")
        self.stage("b.test.ts", "it('x', () => {})\n" + SKIP)  # a copy of a.test.ts, plus the pattern
        self.assertEqual(self.verdict(env=env), 1)
        self.assertIn("QA-4: b.test.ts adds", self.last)

    def test_HARN_036_S2_a_commit_from_rebase_exec_and_common_variables_pass(self):
        """Breaker round 6 (a fail-closed regression): git gives a commit made from `rebase --exec` variables of its
        own, and transport or merge-message settings change no object git reads."""
        self.install_hooks("pre-commit")
        sh(self.repo, "git", "checkout", "-q", "-b", "topic")
        self.stage("r.txt", "r\n")
        sh(self.repo, "git", "commit", "-qm", "r", "--no-verify")
        run = subprocess.run(["git", "rebase", "-q", "--exec", "echo x > x.txt && git add x.txt && git commit -qm x",
                              "main"], cwd=self.repo, capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run_git(self.repo, "rev-list", "--count", "main..topic").stdout.strip(), b"2")
        self.stage("y.txt", "y\n")
        env = {**self.env(), "GIT_SSH_COMMAND": "ssh", "GIT_MERGE_AUTOEDIT": "no", "GIT_SEQUENCE_EDITOR": "true"}
        self.assertEqual(self.verdict(env=env), 0, self.last)

    def test_HARN_036_S2_a_legacy_regular_file_mode_reads_as_git_reads_it(self):
        """Breaker round 6 (a fail-closed regression): old gits wrote regular files as 100664, which git still reads
        as 100644; a HEAD tree holding one refused every commit."""
        tree = run_git(self.repo, "rev-parse", "HEAD^{tree}").stdout.decode().strip()
        blob = self.blob(b"legacy\n")
        raw = self.tree_body(tree) + b"100664 legacy.txt\0" + bytes.fromhex(blob)
        legacy = subprocess.run(["git", "hash-object", "-w", "-t", "tree", "--literally", "--stdin"], cwd=self.repo,
                                input=raw, capture_output=True, check=True).stdout.decode().strip()
        commit = run_git(self.repo, "commit-tree", legacy, "-p", "HEAD", "-m", "legacy").stdout.decode().strip()
        sh(self.repo, "git", "reset", "-q", commit)
        self.stage("hello.txt", "hello\n")
        self.assertEqual(self.verdict(), 0, self.last)
        self.stage(MIGRATION, "select 2;\n")
        self.assertEqual(self.verdict(), 1)
        self.assertIn("DB-1", self.last)

    def test_HARN_036_S2_the_guards_git_calls_run_no_fsmonitor_program(self):
        """The coordinator's final breaker: an fsmonitor program the repository configures ran during the guard's own
        index reads, and could act after them. The guard's calls pin core.fsmonitor and core.untrackedCache off."""
        log = self.repo / ".git/fsmonitor.log"
        hook = self.repo / ".git/fsmonitor.sh"
        hook.write_text(f"#!/bin/sh\necho run >> '{log}'\nexit 1\n")
        hook.chmod(0o755)
        sh(self.repo, "git", "config", "core.fsmonitor", str(hook))
        sh(self.repo, "git", "config", "core.untrackedCache", "true")
        self.stage("hello.txt", "hello\n")
        if log.exists():
            log.unlink()
        self.assertEqual(self.verdict(), 0, self.last)
        self.assertFalse(log.exists(), "the guard's own git calls ran the repository's fsmonitor program")
        self.stage("notes.txt", f"key = {AWS_KEY}\n")  # the test's own git add may run it: only the guard's run counts
        if log.exists():
            log.unlink()
        self.assertEqual(self.verdict(), 1)
        self.assertFalse(log.exists())

    def test_HARN_036_S2_a_command_line_fsmonitor_doesnt_beat_the_guards_pins(self):
        """Breaker round 8: git applies GIT_CONFIG_PARAMETERS (a person's or an alias's `-c`) after GIT_CONFIG_COUNT, so
        pins set there were overridden; on each git call's command line they come last."""
        log = self.repo / ".git/fsmonitor.log"
        hook = self.repo / ".git/fsmonitor.sh"
        hook.write_text(f"#!/bin/sh\necho run >> '{log}'\nexit 1\n")
        hook.chmod(0o755)
        self.stage("hello.txt", "hello\n")
        env = {**self.env(), "GIT_CONFIG_PARAMETERS": f"'core.fsmonitor'='{hook}' 'core.untrackedCache'='true'"}
        self.assertEqual(self.verdict(env=env), 0, self.last)
        self.assertFalse(log.exists(), "the guard's own git calls ran the fsmonitor program a `-c` named")

    def test_HARN_036_S2_a_missing_object_is_never_fetched(self):
        """Breaker round 8: in a partial clone the guard's reads fetched missing objects through whatever transport the
        repository names. They fetch nothing: a missing object is unreadable, and the commit is refused (the known
        limitation's remedy: fetch the objects, then commit)."""
        self.stage("notes.txt", "one\n")
        sh(self.repo, "git", "commit", "-qm", "notes", "--no-verify")
        sh(self.repo, "git", "update-ref", "refs/heads/main", "HEAD")
        sh(self.repo, "git", "config", "uploadpack.allowFilter", "true")
        clone = Path(tempfile.mkdtemp()) / "clone"
        run_git(self.repo, "clone", "-q", "--filter=blob:none", "--no-checkout", f"file://{self.repo}", str(clone))
        run_git(clone, "read-tree", "HEAD")  # the index without the blobs
        (clone / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(self.repo / ".keelokit/bin/guard.py", clone / ".keelokit/bin/guard.py")
        old = run_git(self.repo, "rev-parse", "HEAD:notes.txt").stdout.decode().strip()
        self.assertNotEqual(run_git(clone, "cat-file", "-e", old, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                                    check=False).returncode, 0, "the blob is not in the clone")
        new = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=clone, input=b"two\n", capture_output=True,
                             check=True).stdout.decode().strip()
        run_git(clone, "update-index", "--cacheinfo", f"100644,{new},notes.txt")
        run = subprocess.run(["python3", "-I", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=clone,
                             capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertRegex(run.stderr, "can't be compared|can't write the index's tree")
        self.assertNotEqual(run_git(clone, "cat-file", "-e", old, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                                    check=False).returncode, 0, "the guard fetched the missing blob")
        shutil.rmtree(clone.parent)

    def test_HARN_036_S2_a_person_who_turns_lazy_fetch_off_commits(self):
        """Breaker round 9 (a fail-closed regression): GIT_NO_LAZY_FETCH, which the guard sets for its own calls, was
        refused when the person set it for git."""
        self.stage("hello.txt", "hello\n")
        self.assertEqual(self.verdict(env={**self.env(), "GIT_NO_LAZY_FETCH": "1"}), 0, self.last)
        self.stage("notes.txt", f"key = {AWS_KEY}\n")
        self.assertEqual(self.verdict(env={**self.env(), "GIT_NO_LAZY_FETCH": "1"}), 1)
        self.assertIn("SEC-1", self.last)

    def test_HARN_036_S2_config_reads_see_every_source_whatever_git_config_names(self):
        """The coordinator's final breaker: GIT_CONFIG narrows what `git config` reads to one file, so the guard's own
        config reads (core.useReplaceRefs among them) could miss the repository's setting."""
        self.stage("hello.txt", "hello\n")
        sh(self.repo, "git", "config", "core.useReplaceRefs", "true")
        self.assertEqual(self.verdict(env={**self.env(), "GIT_CONFIG": os.devnull}), 1)
        self.assertIn("core.useReplaceRefs", self.last)
        sh(self.repo, "git", "config", "--unset", "core.useReplaceRefs")
        self.assertEqual(self.verdict(env={**self.env(), "GIT_CONFIG": os.devnull}), 0, self.last)

    def test_HARN_036_S2_a_file_named_like_an_object_id_doesnt_break_the_diff(self):
        """Breaker round 4 (fail-closed): the blob diff named its two objects with no `--`, and a file at the top named
        like one made git read it as a path."""
        self.stage("notes.txt", "one\n")
        sh(self.repo, "git", "commit", "-qm", "notes", "--no-verify")
        old = run_git(self.repo, "rev-parse", "HEAD:notes.txt").stdout.decode().strip()
        self.stage("notes.txt", "two\n")
        (self.repo / old).write_text("an untracked file\n")
        self.assertEqual(self.verdict(), 0, self.last)

    # S3: what git commits is what is judged

    def tree_body(self, oid: str) -> bytes:
        return run_git(self.repo, "cat-file", "tree", oid).stdout

    def test_HARN_036_S3_every_tree_on_both_sides_is_read_through_objects_that_hash_to_their_names(self):
        """Breaker round 3: the listings checked only the root tree against its name; a subtree rewritten in place, on
        HEAD's side or under the cached tree git commits, listed what the guard was meant to see."""
        forge = test_guard.QA4AllowTest.forge_object
        with self.subTest("HEAD's side"):
            self.stage("src/a.txt", "a\n")
            sh(self.repo, "git", "commit", "-qm", "src", "--no-verify")
            self.stage("src/k.txt", f"key = {AWS_KEY}\n")
            new_src = run_git(self.repo, "rev-parse", run_git(self.repo, "write-tree").stdout.decode().strip() +
                              ":src").stdout.decode().strip()
            forge(self, run_git(self.repo, "rev-parse", "HEAD:src").stdout.decode().strip(), "tree",
                  self.tree_body(new_src))
            self.assertEqual(self.verdict(), 1)
            self.assertIn("HEAD's tree", self.last)
        with self.subTest("the cached tree's side"):
            self.setUp_fresh()
            self.spliced_index({"src/k.txt": f"key = {AWS_KEY}\n"}, {"src/k.txt": "innocent\n"})
            payload = run_git(self.repo, "rev-parse", run_git(self.repo, "write-tree").stdout.decode().strip() +
                              ":src").stdout.decode().strip()
            tmp = Path(tempfile.mkdtemp())
            env = {**os.environ, "GIT_INDEX_FILE": str(tmp / "index")}
            run_git(self.repo, "read-tree", "--empty", env=env)
            run_git(self.repo, "update-index", "--add", "--cacheinfo",
                    f"100644,{self.blob(b'innocent' + bytes([10]))},k.txt", env=env)
            innocent = run_git(self.repo, "write-tree", env=env).stdout.decode().strip()
            shutil.rmtree(tmp)
            forge(self, payload, "tree", self.tree_body(innocent))
            self.assertEqual(self.verdict(), 1)
            self.assertIn("can't be read whole", self.last)

    def test_HARN_036_S3_a_path_component_git_never_writes_is_refused(self):
        """Breaker round 1: an index entry whose name holds an empty, `.`, `..` or `.git` component (written by hand;
        git's own commands refuse such names) is committed as is, and a path rule that normalizes names read it as a
        registry entry's file."""
        names = {"x/../notes.txt": "x/ZZ/notes.txt", "./notes.txt": "Z/notes.txt", "x//notes.txt": "xy/notes.txt",
                 "x/./notes.txt": "x/Z/notes.txt", "x/.GIT/notes.txt": "x/ZGIT/notes.txt"}
        for name, stand_in in names.items():
            with self.subTest(name):
                run_git(self.repo, "read-tree", "HEAD")
                self.stage(stand_in, f"key = {AWS_KEY}\n")
                index = self.repo / ".git/index"
                data = index.read_bytes()[:-20]
                self.assertEqual(data.count(stand_in.encode()), 1)
                data = data.replace(stand_in.encode(), name.encode())  # same length: the entry stays well formed
                index.write_bytes(data + NULL_CHECKSUM)
                self.assertIn(name, run_git(self.repo, "ls-files").stdout.decode())
                self.assertEqual(self.verdict(), 1)
                self.assertRegex(self.last, "component|disagree|name git never writes")  # any way, nothing is judged
        run_git(self.repo, "read-tree", "HEAD")

    def spliced_index(self, tree_content: dict[str, str], entry_content: dict[str, str]) -> None:
        """The index git commits from: the entries of one state with the cached tree of another."""
        def index_of(files: dict[str, str]) -> bytes:
            tmp = Path(tempfile.mkdtemp())
            env = {**os.environ, "GIT_INDEX_FILE": str(tmp / "index")}
            run_git(self.repo, "read-tree", "HEAD", env=env)
            for rel, content in files.items():
                oid = self.blob(content.encode())
                run_git(self.repo, "update-index", "--add", "--cacheinfo", f"100644,{oid},{rel}", env=env)
            run_git(self.repo, "write-tree", env=env)  # primes the cached tree
            data = (tmp / "index").read_bytes()
            shutil.rmtree(tmp)
            return data
        (self.repo / ".git/index").write_bytes(splice_tree(index_of(entry_content), index_of(tree_content)))

    def test_HARN_036_S3_a_cached_tree_naming_content_the_entries_do_not_is_refused(self):
        cases = {
            "secret": ({"notes.txt": f"key = {AWS_KEY}\n"}, {"notes.txt": "innocent\n"}),
            "pattern": ({"a.test.ts": SKIP}, {"a.test.ts": "it('x', () => {})\n"}),
            "migration": ({MIGRATION: "select 2;\n"}, {MIGRATION: "select 1;\n"}),
            "entries carry what the tree lacks": ({"notes.txt": "innocent\n"}, {"notes.txt": f"key = {AWS_KEY}\n"}),
        }
        for kind, (tree, entries) in cases.items():
            with self.subTest(kind):
                self.spliced_index(tree, entries)
                tree_oid = run_git(self.repo, "write-tree").stdout.decode().strip()
                self.assertNotEqual(tree_oid, "", "git would commit the cached tree")
                self.assertEqual(self.verdict(), 1)
                self.assertIn("cached tree", self.last)
                run_git(self.repo, "read-tree", "HEAD")

    def test_HARN_036_S3_the_real_commit_of_a_spliced_index_is_refused_by_the_hook(self):
        self.install_hooks("pre-commit")
        self.spliced_index({"notes.txt": f"key = {AWS_KEY}\n"}, {"notes.txt": "innocent\n"})
        head = run_git(self.repo, "rev-parse", "HEAD").stdout
        run = subprocess.run(["git", "commit", "-qm", "x"], cwd=self.repo, capture_output=True, text=True,
                             env=self.env())
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run_git(self.repo, "rev-parse", "HEAD").stdout, head)

    def test_HARN_036_S3_an_intent_to_add_entry_and_commits_with_paths_or_all_commit(self):
        self.install_hooks("pre-commit")
        self.write("later.txt", "not yet\n")
        sh(self.repo, "git", "add", "-N", "later.txt")
        self.stage("now.txt", "hello\n")
        self.assertEqual(self.verdict(), 0, self.last)
        run = subprocess.run(["git", "commit", "-qm", "with an intent-to-add entry"], cwd=self.repo,
                             capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.stage("now.txt", "hello again\n")
        self.write("now.txt", "hello, by path\n")
        run = subprocess.run(["git", "commit", "-qm", "by path", "now.txt"], cwd=self.repo, capture_output=True,
                             text=True, env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.write("now.txt", "hello, all\n")
        run = subprocess.run(["git", "commit", "-qam", "all"], cwd=self.repo, capture_output=True, text=True,
                             env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.write("now.txt", f"key = {AWS_KEY}\n")
        for args in (["-qam", "all"], ["-qm", "by path", "now.txt"]):
            with self.subTest(args=args):
                run = subprocess.run(["git", "commit", *args], cwd=self.repo, capture_output=True, text=True,
                                     env=self.env())
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn("SEC-1: now.txt", run.stderr)

    # S4: sparse state hides nothing

    def sparse(self, sparse_index: bool) -> None:
        self.write("in/a.txt", "a\n")
        self.write("out/b.txt", "b\n")
        self.commit_all()
        args = ["sparse-checkout", "set", "--cone", "in", ".keelokit"] + (["--sparse-index"] if sparse_index else [])
        run_git(self.repo, *args)
        self.assertFalse((self.repo / "out/b.txt").exists())

    def test_HARN_036_S4_an_addition_outside_the_cone_is_judged(self):
        cases = {"secret": ("out/notes.txt", f"key = {AWS_KEY}\n", "SEC-1"), "env": ("out/.env", "A=1\n", "SEC-2"),
                 "pattern": ("out/a.test.ts", SKIP, "QA-4")}
        for sparse_index in (False, True):
            for kind, (rel, content, rule) in cases.items():
                with self.subTest(kind, sparse_index=sparse_index):
                    self.setUp_fresh()
                    self.sparse(sparse_index)
                    self.write(rel, content)
                    run_git(self.repo, "add", "--sparse", "-f", "--", rel)
                    self.assertEqual(self.verdict(), 1)
                    self.assertIn(rule, self.last)

    def setUp_fresh(self) -> None:
        self.tearDown()
        self.setUp()

    def test_HARN_036_S4_an_index_whose_sparse_entries_disagree_with_its_tree_is_refused(self):
        self.sparse(True)
        oid = self.blob(b"innocent\n")
        subprocess.run(["git", "update-index", "--index-info"], cwd=self.repo, check=True, capture_output=True,
                       input=f"100644 {oid} 0\tout/c.txt\n".encode())
        self.assertEqual(self.verdict(), 1)
        self.assertRegex(self.last, "cached tree|sparse entry")

    def test_HARN_036_S4_an_innocent_commit_in_a_sparse_checkout_commits(self):
        for sparse_index in (False, True):
            with self.subTest(sparse_index=sparse_index):
                self.setUp_fresh()
                self.sparse(sparse_index)
                self.stage("in/a.txt", "a2\n")
                self.assertEqual(self.verdict(), 0, self.last)

    # S5: a clean merge is judged by the pre-merge-commit hook

    def merge(self, *revs: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "merge", "--no-ff", "--no-edit", *revs], cwd=self.repo, capture_output=True,
                              text=True, env=self.env())

    def branch(self, name: str, rel: str, content: str, start: str = "main") -> None:
        sh(self.repo, "git", "checkout", "-q", "-b", name, start)
        self.write(rel, content)
        self.commit_all(f"{name} adds {rel}")
        sh(self.repo, "git", "checkout", "-q", "feature")

    def feature(self) -> None:
        self.install_hooks()
        sh(self.repo, "git", "checkout", "-q", "-b", "feature")
        self.write("src/app.py", "x = 1\n")
        self.commit_all("the branch's own work")

    def test_HARN_036_S5_a_clean_merge_bringing_what_a_rule_refuses_is_refused(self):
        self.feature()
        cases = {"secret": ("notes.txt", f"key = {AWS_KEY}\n", "SEC-1"), "env": ("apps/api/.env", "A=1\n", "SEC-2"),
                 "pattern": ("ci/check.yml", f"jobs:\n  unit:\n{CI_LINE}\n", "QA-4")}
        for kind, (rel, content, rule) in cases.items():
            with self.subTest(kind):
                self.branch(f"side-{kind}", rel, content)
                head = run_git(self.repo, "rev-parse", "HEAD").stdout
                run = self.merge(f"side-{kind}")
                self.assertNotEqual(run.returncode, 0, run.stdout)
                self.assertIn(rule, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
                self.assertEqual(run_git(self.repo, "rev-parse", "HEAD").stdout, head)
                # git keeps the merge in progress; its `git commit` is the pre-commit's to judge, and refused too
                run = subprocess.run(["git", "commit", "-qm", "merge"], cwd=self.repo, capture_output=True, text=True,
                                     env=self.env())
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn(rule, run.stderr)
                sh(self.repo, "git", "merge", "--abort")

    def test_HARN_036_S5_a_clean_merge_of_origin_main_bringing_its_landed_strings_commits(self):
        self.feature()
        sh(self.repo, "git", "checkout", "-q", "main")
        self.write("tests/test_ci_shape.py", LANDED_TEST)
        self.commit_all("main lands a test with a CI fixture")
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", "HEAD")
        sh(self.repo, "git", "checkout", "-q", "feature")
        run = self.merge("origin/main")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run_git(self.repo, "rev-parse", "HEAD^2").stdout,
                         run_git(self.repo, "rev-parse", "origin/main").stdout)

    def test_HARN_036_S5_a_clean_merge_of_anything_else_bringing_them_is_refused_with_the_remedy(self):
        self.feature()
        sh(self.repo, "git", "checkout", "-q", "main")
        self.write("tests/test_ci_shape.py", LANDED_TEST)
        self.commit_all("main lands a test with a CI fixture")
        landed = run_git(self.repo, "rev-parse", "HEAD").stdout.decode().strip()
        self.write("docs/later.md", "later\n")
        self.commit_all("main moves on")
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", "HEAD")
        sh(self.repo, "git", "checkout", "-q", "feature")
        self.branch("side-copy", "tests/test_ci_shape.py", LANDED_TEST, start=f"{landed}^")
        for rev in ("side-copy", landed):
            with self.subTest(rev):
                run = self.merge(rev)
                self.assertNotEqual(run.returncode, 0, run.stdout)
                self.assertIn("QA-4", run.stderr)
                self.assertIn("`git commit`", run.stderr)
                if rev == "side-copy":
                    sh(self.repo, "git", "merge", "--abort")
        # The remedy: git kept the merge of main's older commit in progress; its `git commit` is HARN-035's to judge.
        run = subprocess.run(["git", "commit", "-qm", "merge"], cwd=self.repo, capture_output=True, text=True,
                             env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run_git(self.repo, "rev-parse", "HEAD^2").stdout.decode().strip(), landed)

    def test_HARN_036_S5_a_person_approved_change_merges_from_main_and_needs_the_yes_from_elsewhere(self):
        """The coordinator's check: a registry change a person landed on main merges through `git merge` (the tip
        candidate); the same change on a teammate's branch is refused there, and `git -c keelokit.allowTamper=true
        merge` takes it."""
        self.feature()
        registry = test_guard.allow(rule='"SEC-2"', path='".env.ci2"')
        self.branch("teammate", test_guard.REGISTRY, registry)
        sh(self.repo, "git", "checkout", "-q", "main")
        self.write(test_guard.REGISTRY, registry)
        self.write("docs/landed.md", "main has more than the teammate's branch\n")
        self.commit_all("the person's registry change, landed")
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", "HEAD")
        sh(self.repo, "git", "checkout", "-q", "feature")
        run = self.merge("teammate")
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("QA-4", run.stderr)
        self.assertIn("allowTamper=true merge", run.stderr)
        sh(self.repo, "git", "merge", "--abort")
        run = self.merge("origin/main")
        self.assertEqual(run.returncode, 0, run.stderr)
        sh(self.repo, "git", "reset", "-q", "--hard", "HEAD^")
        run = subprocess.run(["git", "-c", "keelokit.allowTamper=true", "merge", "--no-ff", "--no-edit", "teammate"],
                             cwd=self.repo, capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_HARN_036_S5_the_hook_ships_and_the_doctor_checks_it(self):
        for root in (REPO, REPO / "template"):
            hook = root / ".githooks/pre-merge-commit"
            with self.subTest(str(root)):
                self.assertTrue(os.access(hook, os.X_OK))
                self.assertIn("guard.py git-pre-merge-commit", hook.read_text())
                rules = tomllib.loads((root / ".keelokit/harness/rules.toml").read_text())
                for rule in rules["rule"]:
                    refs = rule.get("enforced_by", [])
                    if "git-hook:pre-commit" in refs and rule["id"] in ("SEC-1", "SEC-2", "DB-1", "QA-4"):
                        self.assertIn("git-hook:pre-merge-commit", refs, rule["id"])
        self.assertEqual((REPO / ".githooks/pre-merge-commit").read_bytes(),
                         (REPO / "template/.githooks/pre-merge-commit").read_bytes())


if __name__ == "__main__":
    unittest.main()
