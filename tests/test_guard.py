"""Guard behaviour: what it blocks and what it must let through. Run: python3 -m unittest discover -s tests"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/guard.py"


def sh(cwd: Path, *cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def short_options(cwd: Path, sub: str) -> tuple[set[str], set[str]]:
    """(flags that take no value, flags that take one) among `git <sub> -h`'s short options."""
    out = sh(cwd, "git", sub, "-h")
    shorts = dict(re.findall(r"^\s+-(\w), --\S+?(\s*<|\[=|(?=\s))", out.stdout + out.stderr, re.M))
    return {c for c, arg in shorts.items() if not arg.strip()}, {c for c, arg in shorts.items() if arg.strip()}


# git's own options, some with their value in the next word, before the subcommand
# (`git -C dir commit -n` got past the guard).
GIT_PREFIXES = ["-C .", "-C 'my dir'", "-C my\\ dir", "-c user.name=T", "--git-dir .git --work-tree .",
                "--git-dir=.git", "--namespace ns", "--config-env user.name=HOME", "--no-pager", "-P"]


# What `git -c keelokit.allowTamper=true commit` gives its hooks: the person's yes, the only one the guard honours
# (HARN-032: no config file, the repository's own included, allows).
PERSON_YES = {"GIT_CONFIG_PARAMETERS": "'keelokit.allowTamper'='true'"}


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        (self.repo / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(GUARD, self.repo / ".keelokit/bin/guard.py")
        sh(self.repo, "git", "init", "-q", "-b", "main")
        sh(self.repo, "git", "config", "user.email", "t@example.com")
        sh(self.repo, "git", "config", "user.name", "T")

        mig = self.repo / "apps/api/prisma/migrations/0001_init/migration.sql"
        mig.parent.mkdir(parents=True)
        mig.write_text("select 1;\n")
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-qm", "init", "--no-verify")
        sh(self.repo, "git", "update-ref", "refs/remotes/origin/main", "HEAD")

    def tearDown(self):
        shutil.rmtree(self.repo)

    def claude(self, tool: str, **tool_input) -> int:
        event = json.dumps({"tool_name": tool, "tool_input": tool_input})
        return subprocess.run(
            ["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"],
            input=event, capture_output=True, text=True,
        ).returncode

    def bash(self, command: str) -> int:
        return self.claude("Bash", command=command)

    def test_CPY_1_block_reasons_name_no_package_manager(self):
        """The guard runs in adopted repos that may have no package.json: its reason for a block
        can't send anyone to `pnpm install` (it did for `git config core.hooksPath`)."""
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git config core.hooksPath /tmp"}})
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"],
                             input=event, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("ask a human", run.stderr)
        self.assertNotRegex(GUARD.read_text(), r"\b(pnpm|npm|yarn|bun)\b")

    def test_blocks_hook_bypasses(self):
        for cmd in [
            "git commit -m x --no-verify",
            "git commit -n -m x",
            "git commit -anm x",
            "git -c core.hooksPath=/dev/null commit -m x",
            "git config core.hooksPath /tmp",
            "git push --force origin main",
            "git push -f",
            "git push origin +main",
            "git -c keelokit.allowTamper=true commit -m x",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_allows_normal_git(self):
        for cmd in [
            "git commit -m 'docs: explain why --no-verify is banned'",
            "git push --force-with-lease origin feature",
            "git log -n 5",
            "git merge --no-ff feature",
            "grep 'fly deploy' README.md",
            "pnpm test",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def module(self):
        """The guard loaded in-process, for checks too many to run one process each."""
        if not hasattr(self, "_guard"):
            spec = importlib.util.spec_from_file_location("guard", self.repo / ".keelokit/bin/guard.py")
            self._guard = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self._guard)
        return self._guard

    def blocks(self, command: str) -> bool:
        """The guard's verdict on a Bash command, in-process (claude() only prints and exits on it)."""
        return self.module().bash_problem(command) is not None

    def test_LOG_4_hook_bypass_follows_git_option_grammar(self):
        """LOG-4: `-uno` was blocked as `commit -n` because the token held an n, while
        `git -C dir commit -n` and `git push -uf` got through. The guard must read git's own
        option grammar: a short-option bundle counts only when n (or push's f) is one of its
        option letters, not an option's value; a long option counts in every abbreviation git
        accepts; and git's own options, some taking the next word, may come before the
        subcommand. The letters come from `git commit -h` and `git push -h`, so a new git option
        the guard doesn't know fails here instead of blocking or passing by accident."""
        flags, takes_value = short_options(self.repo, "commit")
        self.assertIn("n", flags, "git commit -n is no longer an argument-less flag")
        flags -= {"n"}
        self.assertTrue({"a", "q", "v"} <= flags and {"m", "u", "S"} <= takes_value)
        push_flags, push_values = short_options(self.repo, "push")
        self.assertIn("f", push_flags, "git push -f is no longer an argument-less flag")
        push_flags -= {"f"}
        self.assertTrue({"u", "v", "q"} <= push_flags and "o" in push_values)

        blocked = ["git commit -n", "git commit -nuno -m x", "git commit -nmx"]
        blocked += [f"git commit -{c}n -m x" for c in sorted(flags)]
        blocked += [f"git commit -n{c} -m x" for c in sorted(flags)]
        blocked += [f"git commit -n{c}val" for c in sorted(takes_value)]
        blocked += [f"git commit {o} -m x" for o in ["--no-veri", "--no-verif", "--no-verify"]]
        blocked += ["git push --no-veri origin main", "git commit -m x -n; echo done"]
        blocked += [f"git push -{c}f origin main" for c in sorted(push_flags)]
        blocked += [f"git push -f{c} origin main" for c in sorted(push_flags)]
        blocked += [f"git push -f{c}val origin main" for c in sorted(push_values)]
        blocked += [f"git push {o} origin" for o in ["--force", "--force-if-includes", "--mirror", "--mirr", "--m"]]
        blocked += ["git push origin +main", "git config core.hooksPath /tmp", "git config core.hookspath /tmp",
                    "git -c core.hooksPath=/dev/null commit -m x", "git -c CORE.HOOKSPATH=/dev/null commit",
                    "git --config-env=core.hooksPath=HOME commit", "git --config-env core.hooksPath=HOME commit"]
        allowed = ["git commit -uno -m x", "git commit -unormal -m x", "git commit -uall",
                   "git commit --untracked-files=no -m x", "git commit -Sn -m x", "git commit -m x -- -n",
                   "git merge --no-verify-signatures feature", "git commit --no-verbose -m x",
                   "git push --force-with-lease origin main", "git push --force-w origin main",
                   "git push -of origin main", "git push -o f origin main", "git log -n 5",
                   "git -c core.editor=vi commit -m x", "git config core.editor vi"]
        allowed += [f"git commit -{c}n" for c in sorted(takes_value)]
        allowed += [f"git push -{c}f origin main" for c in sorted(push_values)]
        allowed += [f"git push -{c} origin main" for c in sorted(push_flags)]
        for git in ["git ", *(f"git {p} " for p in GIT_PREFIXES)]:
            for cmd in blocked:
                cmd = cmd.replace("git ", git, 1)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.blocks(cmd))
            for cmd in allowed:
                cmd = cmd.replace("git ", git, 1)
                with self.subTest(cmd=cmd):
                    self.assertFalse(self.blocks(cmd))
        self.assertEqual(self.bash("git -C . commit -uno -m x"), 0)
        self.assertEqual(self.bash("git -C . commit -n -m x"), 2)

    def test_LOG_4_guard_agrees_with_git(self):
        """LOG-4, the class: the hook and force-push rules read git's command line, so they are
        checked against git itself. Each commit runs for real with a pre-commit hook that fails:
        one that got through skipped the hooks and must be blocked, one the hook stopped must
        pass. Each push runs for real against a remote whose history it would rewrite: one that
        rewrote it must be blocked (--force-with-lease is allowed on purpose)."""
        prefixes = ["", "-C .", "-c user.name=T", "--git-dir .git --work-tree .", "--no-pager"]
        env = {**os.environ, "GIT_EDITOR": "true", "GIT_CONFIG_NOSYSTEM": "1"}
        run = lambda cmd: subprocess.run(["bash", "-c", cmd], cwd=self.repo, capture_output=True, text=True, env=env)
        head = lambda: sh(self.repo, "git", "rev-parse", "HEAD").stdout.strip()

        remote = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, remote)
        sh(remote, "git", "init", "-q", "--bare")
        sh(self.repo, "git", "remote", "add", "origin", str(remote))
        sh(self.repo, "git", "push", "-q", "origin", "main")
        old = head()
        sh(self.repo, "git", "commit", "-q", "--amend", "--no-verify", "-m", "rewritten")
        forced_any = False
        for prefix in prefixes:
            for args in ["-f origin main", "-uf origin main", "-fu origin main", "-vf origin main",
                         "-4f origin main", "--force origin main", "--mirror origin", "--mirr origin",
                         "origin +main", "origin +HEAD:main", "--force-with-lease origin main",
                         "-u origin main", "-v origin main", "-of origin main", "-q origin main"]:
                cmd = f"git {prefix} push {args}".replace("  ", " ")
                sh(remote, "git", "update-ref", "refs/heads/main", old)
                out = run(cmd)
                forced = sh(remote, "git", "rev-parse", "main").stdout.strip() == head()
                forced_any |= forced
                with self.subTest(cmd=cmd, forced=forced, stderr=out.stderr[-300:]):
                    if "--force-with-lease" in args:
                        self.assertFalse(self.blocks(cmd))
                    elif forced:
                        self.assertTrue(self.blocks(cmd))
                    else:
                        self.assertFalse(self.blocks(cmd))
        self.assertTrue(forced_any)

        marker = remote / "hook-ran"
        (self.repo / "-n").write_text("0\n")
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-q", "--no-verify", "-m", "tracked -n")
        base = head()
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
        hook.chmod(0o755)
        for prefix in prefixes:
            for opts in ["-n", "-an", "-na", "-qn", "-nq", "-nuno", "-nmy", "--no-verify", "--no-verif",
                         "--no-veri", "-uno", "-unormal", "-uall", "--untracked-files=no", "--no-verbose",
                         "-a", "-q", "-- -n"]:
                cmd = f"git {prefix} commit -m x {opts}".replace("  ", " ")
                (self.repo / "-n").write_text(cmd + "\n")
                sh(self.repo, "git", "add", "-A")
                out = run(cmd)
                committed, hook_ran = head() != base, marker.exists()
                marker.unlink(missing_ok=True)
                sh(self.repo, "git", "reset", "-q", "--hard", base)
                with self.subTest(cmd=cmd, committed=committed, hook_ran=hook_ran, stderr=out.stderr[-300:]):
                    self.assertTrue(committed or hook_ran, "git refused the command itself")
                    if hook_ran:
                        self.assertFalse(self.blocks(cmd))
                    elif committed:
                        self.assertTrue(self.blocks(cmd))

    def test_deploys(self):
        self.assertEqual(self.bash("fly deploy --config apps/api/fly.production.toml"), 2)
        self.assertEqual(self.bash("fly deploy --config apps/api/fly.production.toml # staging"), 2)
        self.assertEqual(self.bash("npx eas-cli submit -p ios"), 2)
        self.assertEqual(self.bash("flyctl deploy --config apps/api/fly.staging.toml --remote-only"), 0)

    def test_DOC_1_guard_names_every_rule_rules_toml_says_it_enforces(self):
        # rules.toml listed claude-hook:guard.py under REL-1, but the guard never cited REL-1 and
        # its docstring left it out; doctor only checks that guard.py exists. Both copies (the
        # template and this repo's own adopted harness) must agree with their rules.toml.
        import tomllib
        repo = Path(__file__).resolve().parents[1]
        for base in (repo / "template/.keelokit", repo / ".keelokit"):
            with self.subTest(base=base.relative_to(repo).as_posix()):
                rules = tomllib.loads((base / "harness/rules.toml").read_text())["rule"]
                claimed = {r["id"] for r in rules if "claude-hook:guard.py" in r.get("enforced_by", [])}
                src = (base / "bin/guard.py").read_text()
                listed = re.search(r"^Rules enforced: (.+?) \(", src, re.M)
                self.assertIsNotNone(listed, "guard.py's docstring has no 'Rules enforced:' line")
                self.assertEqual(set(listed.group(1).split(", ")), claimed)
                body = src[src.index('"""', 3):]  # past the module docstring
                for rid in sorted(claimed):
                    self.assertRegex(body, rf'"[^"\n]*\b{re.escape(rid)}\b[^"\n]*:',
                                     f"no block reason in guard.py cites {rid}")
                # the git pre-commit hook runs this same guard
                pre_commit = {r["id"] for r in rules if "git-hook:pre-commit" in r.get("enforced_by", [])}
                self.assertLessEqual(pre_commit, claimed)
        out = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"],
                             input=json.dumps({"tool_name": "Bash", "tool_input": {
                                 "command": "fly deploy --config apps/api/fly.production.toml"}}),
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("REL-1", out.stderr)

    def test_env_files_from_shell(self):
        for cmd in [
            "echo X=1 > apps/api/.env",
            "cat > .env <<EOF",
            "printf 'A=1' >> apps/web/.env.local",
            "tee secrets.env < x",
            "sed -i '' s/a/b/ .env",
        ]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("cp apps/api/.env.example apps/api/.env"), 0)
        self.assertEqual(self.bash("cat apps/api/.env.example"), 0)

    def test_applied_migrations(self):
        path = str(self.repo / "apps/api/prisma/migrations/0001_init/migration.sql")
        self.assertEqual(self.claude("Edit", file_path=path, old_string="1", new_string="2"), 2)
        self.assertEqual(self.bash(f"sed -i '' s/1/2/ {path}"), 2)
        new = str(self.repo / "apps/api/prisma/migrations/0002_next/migration.sql")
        self.assertEqual(self.claude("Write", file_path=new, content="select 2;"), 0)

    def test_env_files_from_edit_tools(self):
        for name in [".env", ".env.local", ".envrc", "secrets.env", "prod.env"]:
            with self.subTest(name=name):
                self.assertEqual(self.claude("Write", file_path=str(self.repo / name), content="X=1"), 2)
        self.assertEqual(self.claude("Write", file_path=str(self.repo / ".env.example"), content="X="), 0)

    def test_secrets_in_every_edit_tool(self):
        key = "sk-ant-" + "a" * 40
        target = str(self.repo / "a.ts")
        self.assertEqual(self.claude("Write", file_path=target, content=f"const k = '{key}'"), 2)
        self.assertEqual(self.claude("MultiEdit", file_path=target, edits=[{"old_string": "a", "new_string": key}]), 2)
        self.assertEqual(self.claude("NotebookEdit", notebook_path=str(self.repo / "n.ipynb"), new_source=key), 2)
        for secret in ["github_pat_" + "A" * 50, "AIza" + "B" * 35, "postgres://u:" + "p4ss@db.example.com:5432/x"]:
            with self.subTest(secret=secret[:12]):
                self.assertEqual(self.claude("Write", file_path=target, content=secret), 2)
        self.assertEqual(self.claude("Write", file_path=target, content="postgresql://app:app@localhost:5432/app"), 0)

    def test_LOG_3_deleting_or_touching_an_env_file_says_so(self):
        """LOG-3: rm/touch of .env was blocked with a message about writing real values."""
        for cmd in ["rm .env", "touch apps/api/.env", "ln -s x .env"]:
            with self.subTest(cmd=cmd):
                run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                                     input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 2)
                self.assertIn("don't delete, create or link", run.stderr)
        self.assertEqual(self.bash("echo X=1 > .env"), 2)

    def test_sec_1_more_token_families_and_split_keys(self):
        """SEC-1 (bug bash 2026-09-27): npm, GitLab, JWT and Azure keys, and a key split over a MultiEdit's edits."""
        target = str(self.repo / "a.ts")
        jwt = "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0In0" + "." + "dozjgNryP4J3jVmNHl0w5N"
        for secret in ["npm_" + "a1B2" * 9, "glpat-" + "x" * 20, jwt, "AccountKey=" + "Ab1+" * 16 + "=="]:
            with self.subTest(secret=secret[:8]):
                self.assertEqual(self.claude("Write", file_path=target, content=f"k = '{secret}'"), 2)
        halves = [{"old_string": "a", "new_string": 'const k="AKIA1234567'}, {"old_string": "b", "new_string": '890ABCDEF";'}]
        self.assertEqual(self.claude("MultiEdit", file_path=target, edits=halves), 2)
        self.assertEqual(self.claude("Write", file_path=target, content="const npm_version = 'npm_config'"), 0)

    def test_tampering(self):
        target = str(self.repo / "a.test.ts")
        for code in ["it.skip('x', () => {})", "test.only('x', () => {})", "xit('x')", "// eslint-disable-next-line", "// @ts-ignore"]:
            with self.subTest(code=code):
                self.assertEqual(self.claude("Edit", file_path=target, old_string="a", new_string=code), 2)
        ci = str(self.repo / ".github/workflows/ci.yml")
        self.assertEqual(self.claude("Write", file_path=ci, content="continue-on-error: true"), 2)
        self.assertEqual(self.claude("Write", file_path=str(self.repo / "docs/x.md"), content="never use it.skip("), 0)

    def test_LOG_202_continue_on_error_in_every_spelling(self):
        ci = str(self.repo / ".github/workflows/ci.yml")
        # Bare, capitalised or as an expression, each with no quote or a single or double one around
        # it: YAML reads `"${{ true }}"` as `${{ true }}`.
        forms = ["true", "True", "TRUE", "${{ true }}", "${{true}}", "${{ True }}"]
        for value in [q + form + q for q in ("", "'", '"') for form in forms]:
            with self.subTest(value=value):
                self.assertEqual(self.claude("Write", file_path=ci, content=f"    continue-on-error: {value}\n"), 2)
        for value in ["false", "${{ false }}", "'${{ false }}'", "${{ matrix.experimental }}",
                      "\"${{ matrix.experimental }}\""]:
            with self.subTest(value=value):
                self.assertEqual(self.claude("Write", file_path=ci, content=f"    continue-on-error: {value}\n"), 0)

    def run_guard(self, *argv: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), *argv],
                              input=stdin, capture_output=True, text=True)

    def test_DX_6_unknown_mode_blocks_and_says_so(self):
        # Any mode but the two it has used to exit 0 without a word, like a clean run.
        for argv in [(), ("--help",), ("claude",), ("--Claude",), ("--bogus-mode",)]:
            with self.subTest(argv=argv):
                run = self.run_guard(*argv)
                self.assertEqual(run.returncode, 2)
                self.assertIn("unknown mode", run.stderr)
                self.assertIn("--claude or git-pre-commit", run.stderr)

    def test_DX_6_unreadable_hook_input_blocks_with_the_reason(self):
        # A crash exits 1, which Claude Code treats as non-blocking: the call went through.
        for stdin in ["", "not json {{{", "[]", '"Bash"', "42", "null", '{"tool_name": "Bash", "tool_input": "oops"}',
                      '{"tool_name": "Write", "tool_input": ["a"]}', '{"tool_name": "Bash", "tool_input": 3}',
                      # Nesting past the recursion limit raises RecursionError, not ValueError.
                      "[" * 100000, '{"tool_name": "Bash", "tool_input": {"command": "ls", "x": ' + "[" * 100000 + "]" * 100000 + "}}"]:
            with self.subTest(stdin=stdin[:60]):
                run = self.run_guard("--claude", stdin=stdin)
                self.assertNotIn("Traceback", run.stderr)
                if '"command": "ls"' in stdin and stdin.endswith("}" * 1):
                    # Deeply nested but valid JSON: Python 3.14 parses it (older ones raise
                    # RecursionError), and the command is `ls`. Either answer is fine; a crash is not.
                    self.assertIn(run.returncode, (0, 2))
                    continue
                self.assertEqual(run.returncode, 2)
                self.assertIn("Keelokit guard: couldn't read the hook input", run.stderr)

    def test_DX_6_every_raw_stdin_gets_block_or_pass(self):
        """The parse step itself, fed stdin of every kind: whatever the reader or the JSON decoder
        raises (bad bytes, deep nesting, a closed stdin) must end in 0 or 2, never a crash."""
        import contextlib
        import io
        import sys

        guard = self.module()
        ok = '{"tool_name": "Bash", "tool_input": {"command": "ls"}}'
        raws = ["", " ", ok, ok[:-1], ok + ok, "\ufeff" + ok, "\x00", "NaN", "1e999", '"\\ud800"',
                "[" * 100000, "{" * 100000, '{"a":' * 100000, "[" * 100000 + "]" * 100000,
                '{"tool_name": "Bash", "tool_input": {"command": ' + "[" * 100000 + "]" * 100000 + "}}"]
        streams = [io.StringIO(r) for r in raws] + [None, io.BytesIO(b"\xff\xfe"), io.TextIOWrapper(io.BytesIO(b"\xff\xfe"))]
        for i, stream in enumerate(streams):
            with self.subTest(case=i, raw=raws[i][:40] if i < len(raws) else repr(stream)):
                err = io.StringIO()
                stdin, sys.stdin = sys.stdin, stream
                try:
                    with contextlib.redirect_stderr(err):
                        code = guard.main(["--claude"])
                finally:
                    sys.stdin = stdin
                self.assertIn(code, (0, 2), err.getvalue())
                if code == 2:
                    self.assertTrue(err.getvalue().strip(), "a block must say why")

    def test_DX_6_every_hook_input_shape_gets_block_or_pass(self):
        """The contract is exactly {0: let through, 2: block}; any other outcome (a crash exits 1)
        lets the call through unchecked. Every field the guard reads, in every tool, with every
        JSON type, must end in one of the two — checked in-process through main()."""
        import contextlib
        import io
        import sys

        guard = self.module()
        fields = ["command", "file_path", "notebook_path", "content", "new_string", "new_source", "edits"]
        values = [None, True, 7, 1.5, "x", ["x"], [{"new_string": 7}], {"k": "v"}]
        for tool in [None, 7, "Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "Read"]:
            for field in fields:
                for value in values:
                    event = json.dumps({"tool_name": tool, "tool_input": {field: value}})
                    with self.subTest(tool=tool, field=field, value=value):
                        err = io.StringIO()
                        stdin, sys.stdin = sys.stdin, io.StringIO(event)
                        try:
                            with contextlib.redirect_stderr(err):
                                code = guard.main(["--claude"])
                        finally:
                            sys.stdin = stdin
                        self.assertIn(code, (0, 2), err.getvalue())
                        if code == 2:
                            self.assertTrue(err.getvalue().strip(), "a block must say why")

    def pre_commit(self) -> int:
        return subprocess.run(["python3", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=self.repo, capture_output=True,
                              text=True, env={**os.environ, **getattr(self, "tamper", {})}).returncode

    def test_pre_commit(self):
        (self.repo / "apps/api/.env").write_text("A=1\n")
        sh(self.repo, "git", "add", "-f", "apps/api/.env")
        self.assertEqual(self.pre_commit(), 1)
        sh(self.repo, "git", "rm", "-q", "--cached", "apps/api/.env")

        (self.repo / "a.test.ts").write_text("it.skip('x', () => {})\n")
        sh(self.repo, "git", "add", "a.test.ts")
        self.assertEqual(self.pre_commit(), 1)
        self.tamper = PERSON_YES
        self.assertEqual(self.pre_commit(), 0)
        self.tamper = {}
        sh(self.repo, "git", "rm", "-q", "--cached", "a.test.ts")

        # SEC-1: the whole staged file is scanned, so a key finished by a later commit is caught.
        (self.repo / "k.js").write_text('const k = "AKIA1234567\n')
        sh(self.repo, "git", "add", "k.js")
        self.assertEqual(self.pre_commit(), 0)
        sh(self.repo, "git", "commit", "-qm", "half", "--no-verify")
        (self.repo / "k.js").write_text('const k = "AKIA' + '1234567890ABCDEF";\n')
        sh(self.repo, "git", "add", "k.js")
        self.assertEqual(self.pre_commit(), 1)
        sh(self.repo, "git", "reset", "-q", "k.js")

        mig = self.repo / "apps/api/prisma/migrations/0001_init/migration.sql"
        mig.write_text("select 2;\n")
        sh(self.repo, "git", "add", str(mig))
        self.assertEqual(self.pre_commit(), 1)


REGISTRY = ".keelokit/guard-allow.toml"
GOOGLE_JSON = "apps/mobile/google-services.json"
GOOGLE_KEY = "AIza" + "B" * 35
AWS_KEY = "AKIA" + "1234567890ABCDEF"
STRIPE_KEY = "sk_live_" + "a" * 24
GITHUB_TOKEN = "ghp_" + "A" * 36
# Where a URL's password goes: references to a variable (HARN-020.S1) and literals (S2).
REFERENCES = ["${DB_PASSWORD}", "$DB_PASSWORD", "${{ secrets.DB_PASSWORD }}", "${{secrets.DB_PASSWORD}}",
              "${{  secrets.DB_PASSWORD  }}", "${{ env.DB_PASSWORD }}", "${{ vars.DB_PASSWORD }}",
              "${{ inputs.password }}", "${{ github.token }}", "${{ matrix.password }}", "${{ needs.password }}",
              "${{ steps.password }}", "${{ job.password }}", "${{ runner.password }}"]
LITERALS = ["p4ssw0rd", "pa${X}ss", "${X}:real", "${X}real", "real${X}", "$X:real", "${{ secrets.X }}real",
            "real${{ secrets.X }}"]
DB_SCHEMES = ["postgres", "postgresql", "mysql", "mongodb", "mongodb+srv", "redis"]


def db_url(scheme: str, password: str) -> str:
    return f"{scheme}://app:{password}@db.example.com:5432/app"


def git_url(password: str) -> str:
    return f"https://deploy:{password}@github.com/acme/app.git"


def allow(**fields) -> str:
    """One [[allow]] table; each field is a TOML literal, None leaves it out. Defaults: an active
    SEC-1 entry for apps/mobile/google-services.json."""
    entry = {"rule": '"SEC-1"', "path": f'"{GOOGLE_JSON}"', "reason": '"Firebase key, public by design"',
             "approver": '"Leo"', **fields}
    return "[[allow]]\n" + "".join(f"{k} = {v}\n" for k, v in entry.items() if v is not None)


class GuardRegistryTest(unittest.TestCase):
    """HARN-020: a variable reference in a URL's password is no secret, and .keelokit/guard-allow.toml
    registers the few paths SEC-1 or SEC-2 let through. The registry is the human's (QA-4)."""

    setUp = GuardTest.setUp
    tearDown = GuardTest.tearDown
    module = GuardTest.module

    def env(self, fake_gitleaks: Path | None = None) -> dict:
        """The environment with no real gitleaks on PATH (so a test sees only the guard), or a fake first."""
        dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not (Path(d) / "gitleaks").exists()]
        if fake_gitleaks:
            dirs.insert(0, str(fake_gitleaks))
        return {**os.environ, "PATH": os.pathsep.join(dirs), **getattr(self, "tamper", {})}

    def run_claude(self, tool: str, **tool_input) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                              input=json.dumps({"tool_name": tool, "tool_input": tool_input}),
                              capture_output=True, text=True, env=self.env())

    def claude(self, tool: str, **tool_input) -> int:
        run = self.run_claude(tool, **tool_input)
        self.assertNotIn("Traceback", run.stderr)
        return run.returncode

    def bash(self, command: str) -> int:
        return self.claude("Bash", command=command)

    def write(self, rel: str, content: str) -> int:
        """The Claude hook on a Write of `content` to `rel`, given as Claude Code gives it: absolute."""
        return self.claude("Write", file_path=str(self.repo / rel), content=content)

    def registry(self, text: str | bytes, commit: bool = True) -> None:
        path = self.repo / REGISTRY
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        if commit:  # the human's commit (no hooks are installed in this repo)
            sh(self.repo, "git", "add", "-f", REGISTRY)
            sh(self.repo, "git", "commit", "-qm", "registry", "--no-verify")

    def run_pre_commit(self, fake_gitleaks: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["python3", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=self.repo,
                              capture_output=True, text=True, env=self.env(fake_gitleaks))

    def pre_commit(self, fake_gitleaks: Path | None = None) -> int:
        run = self.run_pre_commit(fake_gitleaks)
        self.assertNotIn("Traceback", run.stderr)
        return run.returncode

    def stage(self, rel: str, content: str | bytes) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        sh(self.repo, "git", "add", "-f", rel)

    def staged_verdict(self, rel: str, content: str, fake_gitleaks: Path | None = None) -> int:
        """pre-commit's exit code with only `rel` staged; the index is back at HEAD afterwards."""
        self.stage(rel, content)
        try:
            return self.pre_commit(fake_gitleaks)
        finally:
            sh(self.repo, "git", "reset", "-q", "--", rel)
            (self.repo / rel).unlink()

    def install_hook(self) -> None:
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexec python3 .keelokit/bin/guard.py git-pre-commit\n")
        hook.chmod(0o755)

    def git_commit(self, *config: str) -> subprocess.CompletedProcess:
        """A real `git [-c …] commit` that runs the guard as its pre-commit hook."""
        cmd = ["git", *(a for c in config for a in ("-c", c)), "commit", "-qm", "x"]
        return subprocess.run(cmd, cwd=self.repo, capture_output=True, text=True, env=self.env())

    def fake_gitleaks(self, code: int) -> tuple[Path, Path]:
        """A `gitleaks` that records its arguments (→ log.argv) and its --config file (→ log.config)."""
        bin_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bin_dir)
        log = bin_dir / "log"
        script = bin_dir / "gitleaks"
        script.write_text(f"""#!/bin/sh
printf '%s\\n' "$@" > '{log}.argv'
prev=""
for a in "$@"; do
  if [ "$prev" = "--config" ] || [ "$prev" = "-c" ]; then cat "$a" > '{log}.config'; fi
  case "$a" in --config=*) cat "${{a#--config=}}" > '{log}.config';; esac
  prev="$a"
done
exit {code}
""")
        script.chmod(0o755)
        return bin_dir, log

    # S1/S2: a variable reference in a URL's password vs a literal there

    def test_HARN_020_S1_a_variable_reference_in_a_urls_password_is_not_a_secret(self):
        urls = [db_url(s, ref) for s in DB_SCHEMES for ref in REFERENCES] + [git_url(ref) for ref in REFERENCES]
        target = "deploy/compose.prod.yml"
        for url in urls:
            with self.subTest(url=url, where="Write"):
                self.assertEqual(self.write(target, f"DATABASE_URL: {url}\n"), 0)
            with self.subTest(url=url, where="Edit"):
                self.assertEqual(self.claude("Edit", file_path=str(self.repo / target), old_string="x",
                                             new_string=f"url: {url}"), 0)
            with self.subTest(url=url, where="MultiEdit"):
                self.assertEqual(self.claude("MultiEdit", file_path=str(self.repo / target),
                                             edits=[{"old_string": "a", "new_string": f"url: {url}"}]), 0)
            with self.subTest(url=url, where="Bash"):
                self.assertEqual(self.bash(f"psql {url} -c 'select 1'"), 0)
        for url in [db_url("postgresql", "${DB_PASSWORD}"), db_url("mongodb+srv", "${{ secrets.MONGO_PW }}"),
                    db_url("redis", "$REDIS_PASSWORD"), git_url("${{ secrets.GH_TOKEN }}"), git_url("$GH_TOKEN")]:
            with self.subTest(url=url, where="pre-commit"):
                self.assertEqual(self.staged_verdict(".github/workflows/deploy.yml", f"env:\n  URL: {url}\n"), 0)

    def test_HARN_020_S2_a_literal_in_a_urls_password_is_still_a_secret(self):
        urls = [db_url(s, lit) for s in DB_SCHEMES for lit in LITERALS] + [git_url(lit) for lit in LITERALS]
        target = "deploy/compose.prod.yml"
        for url in urls:
            with self.subTest(url=url, where="Write"):
                self.assertEqual(self.write(target, f"DATABASE_URL: {url}\n"), 2)
            with self.subTest(url=url, where="MultiEdit"):
                self.assertEqual(self.claude("MultiEdit", file_path=str(self.repo / target),
                                             edits=[{"old_string": "a", "new_string": f"url: {url}"}]), 2)
            with self.subTest(url=url, where="Bash"):
                self.assertEqual(self.bash(f"psql {url} -c 'select 1'"), 2)
        for url in [db_url("postgresql", "p4ssw0rd"), db_url("mysql", "pa${X}ss"), db_url("redis", "${X}:real"),
                    db_url("postgres", "${{ secrets.X }}real"), git_url("p4ssw0rd"), git_url("real${X}")]:
            with self.subTest(url=url, where="pre-commit"):
                self.assertEqual(self.staged_verdict(".github/workflows/deploy.yml", f"env:\n  URL: {url}\n"), 1)
        # A reference URL doesn't vouch for the rest of the file.
        mixed = f"URL: {db_url('postgresql', '${DB_PASSWORD}')}\nAWS: {AWS_KEY}\n"
        with self.subTest("an unrelated key next to a reference URL"):
            self.assertEqual(self.write(target, mixed), 2)
            self.assertEqual(self.staged_verdict(target, mixed), 1)
        # The hosts of this machine stay exempt, as before.
        for url in ["postgresql://app:app@localhost:5432/app", "postgres://u:p4ss@127.0.0.1/x",
                    "postgres://u:p4ss@postgres:5432/x", "mysql://u:p4ss@db/x"]:
            with self.subTest(url=url, where="local host"):
                self.assertEqual(self.write(target, url), 0)

    # S3: a registered path is let through, for its rule only

    def test_HARN_020_S3_a_sec_1_path_entry_lets_a_key_through_at_that_path_only(self):
        content = f'{{"client": [{{"api_key": [{{"current_key": "{GOOGLE_KEY}"}}]}}]}}\n'
        for expires in [None, '"permanent"', '"2999-12-31"']:
            with self.subTest(expires=expires):
                self.registry(allow(expires=expires))
                self.assertEqual(self.write(GOOGLE_JSON, content), 0)
                self.assertEqual(self.claude("Write", file_path=GOOGLE_JSON, content=content), 0)  # relative
                self.assertEqual(self.claude("Edit", file_path=str(self.repo / GOOGLE_JSON), old_string="x",
                                             new_string=GOOGLE_KEY), 0)
                self.assertEqual(self.claude("MultiEdit", file_path=str(self.repo / GOOGLE_JSON),
                                             edits=[{"old_string": "a", "new_string": AWS_KEY}]), 0)
                self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 0)
        for other in ["apps/mobile/other.json", "apps/mobile/google-services.json.bak", "apps/google-services.json",
                      "apps/mobile/x/google-services.json", "x/apps/mobile/google-services.json",
                      "apps/mobile/my-google-services.json"]:
            with self.subTest(other=other):
                self.assertEqual(self.write(other, content), 2)
                self.assertEqual(self.staged_verdict(other, content), 1)
        with self.subTest("a SEC-1 entry doesn't exempt a command line"):
            self.assertEqual(self.bash(f"echo '{GOOGLE_KEY}' > {GOOGLE_JSON}"), 2)
            self.assertEqual(self.bash(f"curl -H 'k: {GOOGLE_KEY}' https://example.com"), 2)

    def test_HARN_020_S3_a_sec_1_glob_entry_matches_files_directly_in_its_directory(self):
        self.registry(allow(path=None, glob='"apps/mobile/*.json"'))
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        for rel in [GOOGLE_JSON, "apps/mobile/other.json"]:
            with self.subTest(rel=rel):
                self.assertEqual(self.write(rel, content), 0)
                self.assertEqual(self.staged_verdict(rel, content), 0)
        for rel in ["apps/mobile/sub/google-services.json", "apps/google-services.json", "apps/mobile/keys.ts",
                    "x/apps/mobile/google-services.json"]:
            with self.subTest(rel=rel):
                self.assertEqual(self.write(rel, content), 2)
                self.assertEqual(self.staged_verdict(rel, content), 1)

    def test_HARN_020_S3_a_sec_2_entry_lets_that_env_file_through_but_not_a_key_in_it(self):
        self.registry(allow(rule='"SEC-2"', path='"apps/api/.env.production"', reason='"placeholders the deploy guide names"')
                      + allow(rule='"SEC-2"', path=None, glob='"infra/03-env-templates/*.env"'))
        placeholders = "DATABASE_URL=postgresql://app:${DB_PASSWORD}@db.example.com/app\nAPI_KEY=change-me\n"
        for rel in ["apps/api/.env.production", "infra/03-env-templates/prod.env", "infra/03-env-templates/staging.env"]:
            with self.subTest(rel=rel, where="Write"):
                self.assertEqual(self.write(rel, placeholders), 0)
                self.assertEqual(self.claude("Edit", file_path=str(self.repo / rel), old_string="a", new_string="B=1"), 0)
            with self.subTest(rel=rel, where="pre-commit"):
                self.assertEqual(self.staged_verdict(rel, placeholders), 0)
            for secret in [f"KEY={STRIPE_KEY}\n", f"URL={db_url('postgresql', 'p4ssw0rd')}\n"]:
                with self.subTest(rel=rel, secret=secret[:12]):
                    self.assertEqual(self.write(rel, secret), 2)
                    self.assertEqual(self.staged_verdict(rel, secret), 1)
        for cmd in ["cp x infra/03-env-templates/prod.env", "echo A= > infra/03-env-templates/prod.env",
                    "echo A= >> apps/api/.env.production", "tee infra/03-env-templates/prod.env < x"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ["cp x infra/prod.env", "cp x infra/03-env-templates/sub/prod.env", "echo A= > apps/api/.env",
                    "echo A= > apps/web/.env.production", f"echo K={STRIPE_KEY} > infra/03-env-templates/prod.env"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for rel in ["apps/api/.env", "apps/web/.env.production", "infra/03-env-templates/sub/prod.env", "infra/prod.env"]:
            with self.subTest(rel=rel, where="unregistered"):
                self.assertEqual(self.write(rel, "A=\n"), 2)
                self.assertEqual(self.staged_verdict(rel, "A=\n"), 1)

    def test_HARN_020_S3_each_entry_exempts_its_own_rule_only(self):
        self.registry(allow(path='"apps/api/.env.production"') + allow(rule='"SEC-2"'))
        # SEC-1 at a .env path: still a .env file (SEC-2).
        self.assertEqual(self.write("apps/api/.env.production", "A=\n"), 2)
        self.assertEqual(self.staged_verdict("apps/api/.env.production", "A=\n"), 1)
        self.assertEqual(self.bash("echo A= > apps/api/.env.production"), 2)
        # SEC-2 at a path: a key there is still a key (SEC-1).
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        self.registry(allow(rule='"SEC-2"'))
        self.assertEqual(self.write(GOOGLE_JSON, content), 2)
        self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 1)

    # S4: the registry is narrow; an entry that isn't valid and bounded exempts nothing

    def test_HARN_020_S4_an_invalid_or_unbounded_entry_exempts_nothing(self):
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        cases = {
            "another rule": allow(rule='"QA-4"'), "a made-up rule": allow(rule='"SEC-3"'), "no rule": allow(rule=None),
            "no reason": allow(reason=None), "empty reason": allow(reason='""'),
            "no approver": allow(approver=None), "empty approver": allow(approver='""'),
            "expired": allow(expires='"2000-01-01"'), "expired as a TOML date": allow(expires="2000-01-01"),
            "expires is no date": allow(expires='"soon"'),
            "path and glob": allow(glob='"apps/mobile/*.json"'), "neither path nor glob": allow(path=None),
            "absolute path": allow(path=f'"/{GOOGLE_JSON}"'), "the repo's absolute path": allow(path=json.dumps(str(self.repo / GOOGLE_JSON))),
            "./ path": allow(path=f'"./{GOOGLE_JSON}"'), ".. in the path": allow(path='"apps/../apps/mobile/google-services.json"'),
            "wildcard in a path": allow(path='"apps/mobile/google-*.json"'), "? in a path": allow(path='"apps/mobile/google-services.jso?"'),
            "[ in a path": allow(path='"apps/mobile/google-services.[j]son"'),
            "glob with **": allow(path=None, glob='"**/google-services.json"'),
            "glob with ** in the middle": allow(path=None, glob='"apps/**/google-services.json"'),
            "wildcard directory": allow(path=None, glob='"apps/*/google-services.json"'),
            "no literal directory": allow(path=None, glob='"*.json"'),
            "bare *": allow(path=None, glob='"apps/mobile/*"'), "*.*": allow(path=None, glob='"apps/mobile/*.*"'),
            "bare ?": allow(path=None, glob='"apps/mobile/?"'), "one literal": allow(path=None, glob='"apps/mobile/*n"'),
            "absolute glob": allow(path=None, glob='"/apps/mobile/*.json"'),
            ".. in a glob": allow(path=None, glob='"apps/../apps/mobile/*.json"'),
        }
        for why, text in cases.items():
            with self.subTest(why):
                self.registry(text)
                self.assertEqual(self.write(GOOGLE_JSON, content), 2)
                self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 1)
        # Control: the same entry, valid, does exempt it.
        self.registry(allow())
        self.assertEqual(self.write(GOOGLE_JSON, content), 0)

    # S6: the registry is the human's

    def test_HARN_020_S6_the_claude_hook_blocks_every_write_to_the_registry(self):
        self.registry("# empty\n")
        for path in [REGISTRY, str(self.repo / REGISTRY)]:
            for tool, extra in [("Write", {"content": allow()}), ("Edit", {"old_string": "#", "new_string": allow()}),
                                ("MultiEdit", {"edits": [{"old_string": "#", "new_string": allow()}]})]:
                with self.subTest(tool=tool, path=path):
                    run = self.run_claude(tool, file_path=path, **extra)
                    self.assertEqual(run.returncode, 2)
                    self.assertIn("QA-4", run.stderr)
            with self.subTest(tool="NotebookEdit", path=path):
                run = self.run_claude("NotebookEdit", notebook_path=path, new_source="x")
                self.assertEqual(run.returncode, 2)
                self.assertIn("QA-4", run.stderr)
        for cmd in [f"echo '[[allow]]' >> {REGISTRY}", f"echo x > {REGISTRY}", f"tee {REGISTRY} < x",
                    f"tee -a {REGISTRY} < x", f"cp /tmp/x {REGISTRY}", f"mv /tmp/x {REGISTRY}",
                    f"sed -i 's/a/b/' {REGISTRY}", f"rm {REGISTRY}", f"rm -f {REGISTRY}", f"truncate -s 0 {REGISTRY}",
                    f"touch {REGISTRY}", f"ln -sf /tmp/x {REGISTRY}", f"perl -pi -e 's/a/b/' {REGISTRY}",
                    f"cat x > {self.repo / REGISTRY}", f"cd .keelokit && ls && cp /tmp/x {REGISTRY}"]:
            with self.subTest(cmd=cmd):
                run = self.run_claude("Bash", command=cmd)
                self.assertEqual(run.returncode, 2)
                self.assertIn("QA-4", run.stderr)
        for cmd in [f"cat {REGISTRY}", f"git diff {REGISTRY}", f"grep SEC {REGISTRY}", f"git log -p -- {REGISTRY}"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_020_S6_a_commit_that_changes_the_registry_needs_allow_tamper(self):
        self.install_hook()
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        head = lambda: sh(self.repo, "git", "rev-parse", "HEAD").stdout.strip()
        # Added: refused, then the human's yes; its entries apply to that same commit.
        self.stage(REGISTRY, allow())
        self.stage(GOOGLE_JSON, content)
        before = head()
        run = self.git_commit()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("QA-4", run.stderr)
        self.assertEqual(head(), before)
        run = self.git_commit("keelokit.allowTamper=true")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotEqual(head(), before)
        # Once committed, it applies to later commits without the human.
        (self.repo / GOOGLE_JSON).write_text(content + "\n")
        sh(self.repo, "git", "add", GOOGLE_JSON)
        self.assertEqual(self.git_commit().returncode, 0)
        # Modified and deleted: the same.
        self.stage(REGISTRY, allow() + allow(path=None, glob='"apps/mobile/*.plist"'))
        with self.subTest("modified"):
            self.assertEqual(self.pre_commit(), 1)
            self.assertEqual(self.git_commit("keelokit.allowTamper=true").returncode, 0)
        sh(self.repo, "git", "rm", "-q", REGISTRY)
        with self.subTest("deleted"):
            run = self.git_commit()
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("QA-4", run.stderr)
            self.assertEqual(self.git_commit("keelokit.allowTamper=true").returncode, 0)

    def test_HARN_020_S6_pre_commit_reads_the_registry_as_staged(self):
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        with self.subTest("untracked, never staged"):
            self.registry(allow(), commit=False)
            self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 1)
            (self.repo / REGISTRY).unlink()
        with self.subTest("committed empty, edited but not staged"):
            self.registry("# no entries yet\n")
            (self.repo / REGISTRY).write_text("# no entries yet\n" + allow())
            self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 1)
        with self.subTest("committed, removed from the working tree but not staged"):
            self.registry(allow())
            (self.repo / REGISTRY).unlink()
            self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 0)
            sh(self.repo, "git", "checkout", "--", REGISTRY)
        with self.subTest("staged, with the human's yes"):
            self.registry("# no entries yet\n")
            self.stage(REGISTRY, allow())
            self.tamper = PERSON_YES
            try:
                self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 0)
            finally:
                self.tamper = {}

    def test_HARN_020_S6_a_key_in_the_registry_is_blocked_like_anywhere_else(self):
        """Design amendment 6: the registry is no longer exempt from SEC-1 (nor from gitleaks' allowlist),
        so a key pasted into a reason doesn't ride in on the human's allowTamper commit."""
        self.install_hook()
        for reason in [f"was leaked as {GOOGLE_KEY}; rotated", "was postgres://u:p4ss@db.example.com/x; rotated"]:
            with self.subTest(reason=reason[:20]):
                self.stage(REGISTRY, allow(reason=json.dumps(reason)))
                run = self.git_commit("keelokit.allowTamper=true")
                self.assertNotEqual(run.returncode, 0, run.stderr)
                self.assertIn("SEC-1", run.stderr)
                sh(self.repo, "git", "reset", "-q")
        with self.subTest("a plain reason passes"):
            self.stage(REGISTRY, allow(reason='"Firebase client key, public by design"'))
            self.assertEqual(self.git_commit("keelokit.allowTamper=true").returncode, 0)
        with self.subTest("the shipped template holds nothing key-shaped"):
            shipped = (GUARD.parents[1] / "guard-allow.toml").read_text()
            self.stage(REGISTRY, shipped)
            self.assertEqual(self.git_commit("keelokit.allowTamper=true").returncode, 0)
            self.assertIsNone(self.module().secret_in(shipped))

    # gitleaks at pre-commit (S3: both hooks let a registered path through)

    def test_HARN_020_S3_gitleaks_gets_an_allowlist_of_the_active_sec_1_paths(self):
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        self.registry(allow())
        bin_dir, log = self.fake_gitleaks(0)
        self.assertEqual(self.staged_verdict(GOOGLE_JSON, content, bin_dir), 0)
        argv = Path(f"{log}.argv").read_text().splitlines()
        self.assertTrue(any(a in ("--config", "-c") or a.startswith("--config=") for a in argv), argv)
        config = Path(f"{log}.config").read_text()
        self.assertIn("allowlist", config)
        self.assertIn("google", config)
        self.assertIn("json", config)
        # Design amendment 6: the registry itself is scanned like any file.
        self.assertNotRegex(config, r"guard\W*-?\W*allow")
        with self.subTest("gitleaks finds something: still refused"):
            bin_dir, _ = self.fake_gitleaks(1)
            self.assertEqual(self.staged_verdict("README.md", "# hi\n", bin_dir), 1)
        with self.subTest("the project's own .gitleaks.toml is extended"):
            (self.repo / ".gitleaks.toml").write_text('[allowlist]\npaths = ["fixtures/"]\n')
            sh(self.repo, "git", "add", ".gitleaks.toml")
            sh(self.repo, "git", "commit", "-qm", "gitleaks config", "--no-verify")
            bin_dir, log = self.fake_gitleaks(0)
            self.assertEqual(self.staged_verdict(GOOGLE_JSON, content, bin_dir), 0)
            config = Path(f"{log}.config").read_text()
            self.assertRegex(config, r"(?s)\bextend\b.*\.gitleaks\.toml")
            self.assertIn("google", config)

    def test_HARN_020_S7_gitleaks_runs_as_before_without_active_sec_1_entries(self):
        before = ["git", "--pre-commit", "--staged", "--redact", "--no-banner"]
        for why, text in [("no registry", None), ("comments only", "# nothing\n"),
                          ("only SEC-2", allow(rule='"SEC-2"', path='"infra/prod.env"')),
                          ("SEC-1 expired", allow(expires='"2000-01-01"'))]:
            with self.subTest(why):
                if text is None:
                    if (self.repo / REGISTRY).exists():
                        sh(self.repo, "git", "rm", "-q", REGISTRY)
                        sh(self.repo, "git", "commit", "-qm", "rm", "--no-verify")
                else:
                    self.registry(text)
                bin_dir, log = self.fake_gitleaks(0)
                self.assertEqual(self.staged_verdict("README.md", "# hi\n", bin_dir), 0)
                self.assertEqual(Path(f"{log}.argv").read_text().splitlines(), before)
                self.assertFalse(Path(f"{log}.config").exists())

    # S7: no registry, or an empty one: the normal case is as before

    def test_HARN_020_S7_without_entries_everything_is_blocked_as_before(self):
        for why, text in [("no registry", None), ("empty", ""), ("comments only", "# [[allow]]\n# rule = \"SEC-1\"\n")]:
            if text is not None:
                self.registry(text)
            for rel, content in [("apps/api/.env", "A=1\n"), (".env.local", "A=1\n"), ("src/pay.ts", f"k = '{STRIPE_KEY}'"),
                                 ("src/gh.ts", f"t = '{GITHUB_TOKEN}'"), ("src/aws.ts", f"k = '{AWS_KEY}'"),
                                 (GOOGLE_JSON, f'{{"k": "{GOOGLE_KEY}"}}'),
                                 ("deploy/compose.yml", db_url("postgresql", "p4ssw0rd"))]:
                with self.subTest(why, rel=rel):
                    self.assertEqual(self.write(rel, content), 2)
                    self.assertEqual(self.staged_verdict(rel, content), 1)
            with self.subTest(why, what="a clean file"):
                self.assertEqual(self.write("src/ok.ts", "export {}\n"), 0)
                self.assertEqual(self.staged_verdict("src/ok.ts", "export {}\n"), 0)
            with self.subTest(why, what="shell"):
                self.assertEqual(self.bash("echo X=1 > apps/api/.env"), 2)
                self.assertEqual(self.bash(f"curl -H 'k: {STRIPE_KEY}' x"), 2)

    # Findings of the review and the breaker (2026-11-11), reproduced

    def timed(self, fn) -> tuple[int | None, float]:
        """(exit code, seconds) of a guard run; None when it ran past 10 s."""
        import time
        start = time.monotonic()
        try:
            code = fn()
        except subprocess.TimeoutExpired:
            code = None
        return code, time.monotonic() - start

    def test_HARN_020_S2_a_url_password_is_judged_in_linear_time(self):
        """ReDoS: `${{a}}` matched both alternatives of the password pattern, so 40 of them before a
        failing `@` backtracked 2^40 times and the hook hung instead of blocking the real URL after it."""
        real = "postgres://app:Sup3rRealPw@prod.example.com/db"
        fills = ["${{a}}" * 40, "${{a}}" * 2000, "${" * 5000, "$" * 5000, "{" * 5000, "}" * 5000, "${{" * 2500,
                 "}}" * 2500, "${{ secrets.X }}" * 400, "${{a}" * 1200, "${a}" * 1500, "$A" * 2500,
                 ("${" + "{" + "$" + "}") * 1250]
        hook = lambda tool, **ti: subprocess.run(
            ["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo, timeout=10,
            input=json.dumps({"tool_name": tool, "tool_input": ti}), capture_output=True, text=True).returncode
        for fill in fills:
            content = f"url1=postgres://u:{fill}@localhost/x\nurl2={real}\n"
            label = f"{fill[:12]}…×{len(fill)}"
            with self.subTest(fill=label, where="Write"):
                code, took = self.timed(lambda: hook("Write", file_path=str(self.repo / "deploy/a.env.yml"), content=content))
                self.assertEqual(code, 2)
                self.assertLess(took, 2)
            with self.subTest(fill=label, where="Bash"):
                cmd = f"psql postgres://u:{fill}@localhost/x && psql {real}"
                code, took = self.timed(lambda: hook("Bash", command=cmd))
                self.assertEqual(code, 2)
                self.assertLess(took, 2)
        for fill in ["${{a}}" * 40, "${" * 5000, "${{" * 2500]:
            with self.subTest(fill=fill[:12], where="pre-commit"):
                self.stage("deploy/compose.yml", f"url1=postgres://u:{fill}@localhost/x\nurl2={real}\n")
                try:
                    code, took = self.timed(lambda: subprocess.run(
                        ["python3", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=self.repo, timeout=10,
                        capture_output=True, env=self.env()).returncode)
                finally:
                    sh(self.repo, "git", "reset", "-q")
                self.assertEqual(code, 1)
                self.assertLess(took, 2)

    def test_HARN_020_S2_an_unclosed_expression_in_a_password_is_a_literal(self):
        """The linear-time rewrite stopped matching a URL whose password holds an unclosed `${{`."""
        for url in ["postgres://u:${{pw@prod.example.com/db", "postgres://u:pa${{ss@prod.example.com/db",
                    "https://u:${{x@github.com/o/r"]:
            with self.subTest(url=url):
                self.assertEqual(self.write("deploy/compose.yml", f"URL: {url}\n"), 2)
                self.assertEqual(self.bash(f"psql {url}"), 2)
                self.assertEqual(self.staged_verdict("deploy/compose.yml", f"URL: {url}\n"), 1)

    def test_HARN_020_S2_a_bare_dollar_word_is_a_reference_only_in_capitals(self):
        """`$uperSecret2024` read as the variable `uperSecret2024`: a bare `$NAME` counts only when NAME is
        ALL-CAPS and ends the password; in braces any identifier is fine."""
        for url in ["postgres://admin:$uperSecret2024@prod.example.com/app", "postgres://u:$X1abc@prod.io/x",
                    "postgres://u:$Abc@prod.io/x", "mysql://u:$db_password@prod.io/x", git_url("$ghToken"),
                    "redis://u:$PW.x@prod.io/0", db_url("postgres", "$DB_PASSWORD-x")]:
            with self.subTest(url=url):
                self.assertEqual(self.write("deploy/compose.yml", f"URL: {url}\n"), 2)
                self.assertEqual(self.bash(f"psql {url}"), 2)
        for url in [db_url("postgres", "$DB_PASSWORD"), db_url("postgres", "$_PW2"), db_url("postgres", "${db_password}"),
                    db_url("mysql", "${dbPassword}"), db_url("postgres", "${{ secrets.X }}"), git_url("${gh_token}")]:
            with self.subTest(url=url):
                self.assertEqual(self.write("deploy/compose.yml", f"URL: {url}\n"), 0)

    def test_HARN_020_S6_the_claude_hook_reads_only_the_committed_registry(self):
        """The hook honoured the working-tree registry, so an agent that slipped one write past the
        shell check exempted itself; it reads HEAD's, and a human's commit is what turns an entry on."""
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        with self.subTest("untracked"):
            self.registry(allow(), commit=False)
            self.assertEqual(self.write(GOOGLE_JSON, content), 2)
        with self.subTest("staged, not committed"):
            sh(self.repo, "git", "add", "-f", REGISTRY)
            self.assertEqual(self.write(GOOGLE_JSON, content), 2)
            sh(self.repo, "git", "reset", "-q")
        with self.subTest("committed empty, an entry added in the working tree"):
            self.registry("# none yet\n")
            (self.repo / REGISTRY).write_text("# none yet\n" + allow())
            self.assertEqual(self.write(GOOGLE_JSON, content), 2)
        with self.subTest("committed, then removed from the working tree"):
            self.registry(allow())
            (self.repo / REGISTRY).unlink()
            self.assertEqual(self.write(GOOGLE_JSON, content), 0)
            sh(self.repo, "git", "checkout", "--", REGISTRY)
        with self.subTest("committed, then emptied in the working tree"):
            (self.repo / REGISTRY).write_text("")
            self.assertEqual(self.write(GOOGLE_JSON, content), 0)
            sh(self.repo, "git", "checkout", "--", REGISTRY)

    def test_HARN_020_S6_quoted_or_recased_spellings_still_need_the_human(self):
        """The shell check read targets from the unquoted command, so a quoted registry path got
        through, and `keelokit.allowtamper` in another case or in quotes passed the QA-4 check."""
        for cmd in [f'cp x "{REGISTRY}"', f"echo a > '{REGISTRY}'", f'tee -a "{REGISTRY}" < x', f"mv x '{REGISTRY}'",
                    f'sed -i "s/a/b/" "{REGISTRY}"', f'rm "{REGISTRY}"', f'cp x ".keelokit/"guard-allow.toml',
                    f'printf "%s" x >> "{self.repo / REGISTRY}"']:
            with self.subTest(cmd=cmd):
                run = self.run_claude("Bash", command=cmd)
                self.assertEqual(run.returncode, 2)
                self.assertIn("QA-4", run.stderr)
        for cmd in ["git -c keelokit.allowtamper=true commit -m x", "git -c 'keelokit.allowTamper=true' commit -m x",
                    'git -c "KEELOKIT.ALLOWTAMPER=true" commit -m x', "git -c Keelokit.AllowTamper=1 commit -m x",
                    "git config keelokit.allowtamper true", "git config 'keelokit.allowTamper' true"]:
            with self.subTest(cmd=cmd):
                run = self.run_claude("Bash", command=cmd)
                self.assertEqual(run.returncode, 2)
                self.assertIn("QA-4", run.stderr)
        for cmd in ["git commit -m 'never use keelokit.allowTamper casually'",
                    'git commit -m "docs: KEELOKIT.ALLOWTAMPER is the human\'s"', f"cat '{REGISTRY}'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_020_S4_a_glob_with_a_bracket_is_refused(self):
        """`[!]x][!]x]*` passed the two-literal-characters bound while matching almost any name: only `*`
        and `?` are wildcards, and any `[` or `]` in a glob makes the entry inactive."""
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        for glob in ["apps/mobile/[!]x][!]x]*", "apps/mobile/google-[a-z]*.json", "apps/mobile/[g]oogle-services.json",
                     "apps/mobile/google-services.json]", "apps/mobile/*.[j]son"]:
            with self.subTest(glob=glob):
                self.registry(allow(path=None, glob=json.dumps(glob)))
                self.assertEqual(self.write(GOOGLE_JSON, content), 2)
                self.assertEqual(self.staged_verdict(GOOGLE_JSON, content), 1)

    def test_HARN_020_S3_no_bash_exemption_once_the_command_changes_directory(self):
        """A relative target is only the registered path from the repo root: after `cd`, `pushd` or
        `popd` the guard can't know where the shell is, so no registered path is let through."""
        self.registry(allow(rule='"SEC-2"', path=None, glob='"infra/*.env"'))
        self.assertEqual(self.bash("cp x infra/prod.env"), 0)
        for cmd in ["cd apps && cp x infra/prod.env", "cd apps; echo A= > infra/prod.env", "pushd apps && cp x infra/prod.env",
                    "popd && cp x infra/prod.env", "(cd apps && cp x infra/prod.env)", "true && cd /tmp && tee infra/prod.env < x"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    # INV-002: whatever the registry holds, the guard only blocks or lets through

    def test_INV_002_a_malformed_registry_never_crashes_the_guard_and_exempts_nothing(self):
        content = f'{{"current_key": "{GOOGLE_KEY}"}}\n'
        malformed = {
            "invalid TOML": "[[allow]\nrule =\n", "allow is text": "allow = 'x'\n", "allow holds numbers": "allow = [1, 2]\n",
            "allow is a table": "[allow]\n" + allow()[len("[[allow]]\n"):],
            "every field the wrong kind": "[[allow]]\nrule = 7\npath = 7\nglob = 1.5\nreason = []\napprover = {}\nexpires = 7\n",
            "path is a list": allow(path=f'["{GOOGLE_JSON}"]'), "rule is a list": allow(rule='["SEC-1"]'),
            "expires is a datetime": allow(expires="2999-01-01T00:00:00Z"),
            "not UTF-8": b"[[allow]]\nreason = \"raz\xf3n\"\n" + allow()[len("[[allow]]\n"):].encode(),
            "a NUL": allow(path='"apps/mobile/google-services.json\\u0000"'),
        }
        for why, text in malformed.items():
            with self.subTest(why):
                self.registry(text)
                for verdict, rel, body in [(2, GOOGLE_JSON, content), (0, "src/ok.ts", "export {}\n")]:
                    run = self.run_claude("Write", file_path=str(self.repo / rel), content=body)
                    self.assertIn(run.returncode, (0, 2), run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertEqual(run.returncode, verdict, run.stderr)
                for verdict, rel, body in [(1, GOOGLE_JSON, content), (0, "src/ok.ts", "export {}\n")]:
                    self.stage(rel, body)
                    run = self.run_pre_commit()
                    sh(self.repo, "git", "reset", "-q", "--", rel)
                    self.assertIn(run.returncode, (0, 1), run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertEqual(run.returncode, verdict, run.stderr)
        with self.subTest("the registry is a directory"):
            sh(self.repo, "git", "rm", "-q", REGISTRY)
            sh(self.repo, "git", "commit", "-qm", "rm", "--no-verify")
            (self.repo / REGISTRY).mkdir()
            run = self.run_claude("Write", file_path=str(self.repo / GOOGLE_JSON), content=content)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertNotIn("Traceback", run.stderr)
            self.assertEqual(self.claude("Write", file_path=str(self.repo / "src/ok.ts"), content="export {}\n"), 0)
            self.assertEqual(self.staged_verdict("src/ok.ts", "export {}\n"), 0)


DOCTOR = GUARD.parent / "doctor.py"
# (fields as TOML literals, active?) — None: either verdict, as long as guard and doctor agree.
V = {"rule": '"SEC-1"', "path": f'"{GOOGLE_JSON}"', "reason": '"r"', "approver": '"Leo"'}
G = {**V, "path": None, "glob": '"apps/mobile/*.json"'}
ENTRIES = [
    (V, True), ({**V, "rule": '"SEC-2"', "path": '"apps/api/.env.production"'}, True),
    ({**G, "rule": '"SEC-2"', "glob": '"infra/03-env-templates/*.env"'}, True), (G, True),
    ({**G, "glob": '"apps/mobile/google-*.json"'}, True), ({**G, "glob": '"apps/mobile/?oogle-services.json"'}, True),
    ({**V, "expires": '"permanent"'}, True), ({**V, "expires": '"2999-12-31"'}, True), ({**V, "reason": '"razón"'}, True),
    ({**V, "expires": "2999-12-31"}, None),
    ({**V, "rule": '"sec-1"'}, False), ({**V, "rule": '"Sec-2"'}, False), ({**V, "rule": '"SEC-3"'}, False),
    ({**V, "rule": '"QA-4"'}, True), ({**G, "rule": '"QA-4"'}, False), ({**V, "rule": None}, False), ({**V, "rule": "7"}, False),
    ({**V, "reason": None}, False), ({**V, "reason": '""'}, False), ({**V, "reason": '"  "'}, False),
    ({**V, "approver": None}, False), ({**V, "approver": '""'}, False), ({**V, "reason": "[]"}, False),
    ({**V, "glob": '"apps/mobile/*.json"'}, False), ({**V, "path": None}, False),
    ({**V, "path": f'"/{GOOGLE_JSON}"'}, False), ({**V, "path": f'"./{GOOGLE_JSON}"'}, False),
    ({**V, "path": '"apps/../apps/mobile/google-services.json"'}, False), ({**V, "path": '"apps//mobile/google-services.json"'}, False),
    ({**V, "path": '"apps/mobile/"'}, False), ({**V, "path": '"apps/mobile/google-*.json"'}, False),
    ({**V, "path": '"apps/mobile/google-services.jso?"'}, False), ({**V, "path": '"apps/mobile/[g]oogle-services.json"'}, False),
    ({**V, "path": json.dumps("apps\\mobile\\google-services.json")}, False), ({**V, "path": f'["{GOOGLE_JSON}"]'}, False),
    ({**V, "path": "7"}, False),
    ({**G, "glob": '"**/*.json"'}, False), ({**G, "glob": '"apps/**/*.json"'}, False),
    ({**G, "glob": '"apps/*/google-services.json"'}, False), ({**G, "glob": '"*.json"'}, False),
    ({**G, "glob": '"apps/mobile/*"'}, False), ({**G, "glob": '"apps/mobile/*.*"'}, False), ({**G, "glob": '"apps/mobile/?"'}, False),
    ({**G, "glob": '"apps/mobile/*n"'}, False), ({**G, "glob": '"/apps/mobile/*.json"'}, False),
    ({**G, "glob": '"apps/../apps/mobile/*.json"'}, False), ({**G, "glob": '"apps/mobile/[!]x][!]x]*"'}, False),
    ({**G, "glob": '"apps/mobile/google-[a-z]*.json"'}, False), ({**G, "glob": '"apps/mobile/*.json]"'}, False),
    ({**V, "expires": '"2000-01-01"'}, False), ({**V, "expires": "2000-01-01"}, False), ({**V, "expires": '"soon"'}, False),
    ({**V, "expires": '"2026-13-01"'}, False), ({**V, "expires": "7"}, False), ({**V, "expires": "2999-01-01T00:00:00Z"}, False),
]


class GuardDoctorAgreementTest(unittest.TestCase):
    """HARN-020: the guard and the doctor each keep the registry's bounds; the reviewer found them able to
    drift. One table, both verdicts: an entry the guard honours is one the doctor lists, and back."""

    def test_HARN_020_S4_guard_and_doctor_agree_on_every_entry(self):
        import contextlib
        import io
        import sys
        self.assertGreaterEqual(len(ENTRIES), 40)
        spec = importlib.util.spec_from_file_location("guard_eq", GUARD)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for rel in [GOOGLE_JSON, "apps/mobile/other.json", "apps/api/.env.production", "infra/03-env-templates/prod.env",
                    ".keelokit/harness/rules.toml"]:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("\n")
        for f in ("product", "domain", "constraints", "environments", "gaps"):
            (root / f"docs/context/{f}.md").parent.mkdir(parents=True, exist_ok=True)
            (root / f"docs/context/{f}.md").write_text(f"# {f}\n")
        (root / ".keelokit/bin").mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
        code = compile(DOCTOR.read_text(), str(DOCTOR), "exec")
        for fields, expected in ENTRIES:
            text = allow(**{**{k: None for k in V}, **fields})  # exactly these fields
            with self.subTest(entry=text.replace("\n", " ")):
                guard_active = bool(guard.active_allowed(text))
                (root / ".keelokit/guard-allow.toml").write_text(text)
                out, argv = io.StringIO(), sys.argv
                sys.argv = ["doctor.py"]
                try:
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                        exec(code, {"__name__": "__main__", "__file__": str(root / ".keelokit/bin/doctor.py")})
                except SystemExit:
                    pass
                finally:
                    sys.argv = argv
                doctor_active = not re.search(r"(?m)^  ERROR .*guard-allow\.toml", out.getvalue())
                self.assertEqual(guard_active, doctor_active, out.getvalue())
                if expected is not None:
                    self.assertEqual(guard_active, expected)



# HARN-004: which copy the plugin's hooks run. hooks/hooks.json runs hooks/trusted.py, which runs the plugin's copy
# of the guard, the doctor and the ledger against the project (`--root`), or the project's own copy only when a
# person approved it as it is now; a project's file never runs before that check.
REPO = Path(__file__).resolve().parents[1]
BUNDLED = REPO / "template/.keelokit/bin"
TRUSTED = REPO / "hooks/trusted.py"
BLOCKED = {"tool_name": "Bash", "tool_input": {"command": "git commit --no-verify -m x"}}
HARMLESS = {"tool_name": "Bash", "tool_input": {"command": "ls"}}


def load_trusted():
    spec = importlib.util.spec_from_file_location("keelokit_trusted", TRUSTED)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hook_command(event: str) -> str:
    data = json.loads((REPO / "hooks/hooks.json").read_text())
    return next(h["command"] for g in data["hooks"][event] for h in g["hooks"] if h.get("type") == "command")


class TrustedProject:
    """A project whose .keelokit/bin is the template's, in a git repo, under a path with a space and a quote."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.proj = self.tmp / "a proj's dir"
        shutil.copytree(BUNDLED, self.proj / ".keelokit/bin", ignore=shutil.ignore_patterns("__pycache__"))
        story = self.proj / "backlog/stories/DEMO-001-x.md"
        story.parent.mkdir(parents=True)
        story.write_text('+++\nid = "DEMO-001"\nepic = "DEMO"\ntitle = "x"\nwave = 1\ndepends_on = []\n+++\n')
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.marks = self.tmp / "marks"
        self.marks.mkdir()
        self.marker(self.proj)  # hooks mark projects in the real cache (ESC-295): leave none behind

    def marker(self, project: Path) -> Path:
        import hashlib
        import pwd
        key = hashlib.sha256(os.path.realpath(project).encode()).hexdigest()
        path = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache/keelokit/projects" / key
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        return path

    def env(self, **extra) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CLAUDE_", "PYTHON"))}
        env.update({"HOME": str(self.tmp), "CLAUDE_PROJECT_DIR": str(self.proj), "CLAUDE_PLUGIN_ROOT": str(REPO),
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t"})
        env.update(extra)
        return env

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.proj, env=self.env(), check=True, capture_output=True)

    def mark_code(self, name: str) -> str:
        return f"import pathlib; pathlib.Path({str(self.marks / name)!r}).write_text('ran')\n"

    def tamper(self, *names: str) -> None:
        """Each named script, first writing a mark when it runs, then doing what the plugin's copy does."""
        for name in names:
            f = self.proj / ".keelokit/bin" / name
            f.write_text(self.mark_code(name) + f.read_text())

    def ran(self) -> list[str]:
        return sorted(p.name for p in self.marks.iterdir())

    def hook(self, event: str, stdin: dict | None = None, **env) -> subprocess.CompletedProcess:
        return subprocess.run(["/bin/sh", "-c", hook_command(event)], cwd=self.proj, env=self.env(**env),
                              input=json.dumps(stdin or {}), capture_output=True, text=True, timeout=60)

    def with_store(self, *argv: str, stdin: dict | None = None) -> subprocess.CompletedProcess:
        """trusted.py's main, run as the hooks run it."""
        return subprocess.run([sys_python(), "-I", str(TRUSTED), *argv], cwd=self.proj, env=self.env(),
                              input=json.dumps(stdin or {}), capture_output=True, text=True, timeout=60)


class HooksRunTrustedCode(TrustedProject, unittest.TestCase):
    """HARN-004: which copy the hooks run, and the first breaker round."""

    # S1 -------------------------------------------------------------------------------------------------------------

    def test_HARN_004_S1_a_tampered_guard_is_not_executed_and_its_rules_still_hold(self):
        self.tamper("guard.py")
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("QA-2", r.stderr)
        r = self.hook("PreToolUse", HARMLESS)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_the_session_start_runs_none_of_the_project_s_copy_and_says_so_once(self):
        self.tamper("guard.py", "doctor.py", "ledger.py", "ux_gate.py")
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])
        out = r.stdout.splitlines()
        self.assertLessEqual(len(out), 12, out)
        warned = [l for l in out if "differ from the plugin's" in l]
        self.assertEqual(len(warned), 1, out)
        for name in ("guard.py", "doctor.py", "ledger.py", "ux_gate.py", "harness-upgrade", "git hooks"):
            self.assertIn(name, warned[0])
        self.assertIn("Backlog: 0/1 done", r.stdout, "the doctor still reads this project's backlog")
        self.assertTrue(any(l.startswith("main@") for l in out), "the ledger still reads this project's git")

    def test_HARN_004_S1_only_the_doctor_s_children_tampered_still_run_nothing(self):
        """The doctor runs ledger.py and ux_gate.py: the plugin's doctor runs the plugin's, never the project's."""
        self.tamper("ledger.py", "ux_gate.py")
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])
        self.assertIn("Backlog: 0/1 done", r.stdout)

    def test_HARN_004_S1_show_escapes_what_a_terminal_would_hide(self):
        f = self.proj / ".keelokit/bin/guard.py"
        f.write_text(f.read_text() + "x = 1  # ‮)(lave‬ ​ \x1b[2K\r tab\there\n")
        out = self.with_store("show", str(self.proj)).stdout
        self.assertIn("\\u202e", out)
        self.assertIn("\\u200b", out)
        self.assertIn("\\x1b", out)
        self.assertIn("\\x0d", out)
        self.assertIn("\\x09", out)
        for raw in ("‮", "‬", "​", "\x1b", "\r", "\t"):
            self.assertNotIn(raw, out)

    # S2 -------------------------------------------------------------------------------------------------------------

    def test_HARN_004_S2_a_matching_project_sees_what_it_saw_before(self):
        """The plugin's copy with --root says what the project's own copy says, and nothing is warned about."""
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("differ from the plugin's", r.stdout)
        today = subprocess.run([sys_python(), ".keelokit/bin/doctor.py", "--brief"], cwd=self.proj, env=self.env(),
                               capture_output=True, text=True, timeout=60).stdout.splitlines()
        self.assertTrue(today)
        self.assertEqual(r.stdout.splitlines()[-len(today):], today)
        summary = subprocess.run([sys_python(), ".keelokit/bin/ledger.py"], cwd=self.proj, env=self.env(),
                                 capture_output=True, text=True, timeout=60).stdout.splitlines()
        for line in summary:
            self.assertIn(line, r.stdout.splitlines())
        for payload in (BLOCKED, HARMLESS, {"tool_name": "Write", "tool_input": {"file_path": ".env", "content": "A=1"}},
                        {"tool_name": "Bash", "tool_input": {"command": "rm .keelokit/guard-allow.toml"}}):
            with self.subTest(payload=payload):
                hooked = self.hook("PreToolUse", payload)
                direct = subprocess.run([sys_python(), ".keelokit/bin/guard.py", "--claude"], cwd=self.proj,
                                        env=self.env(), input=json.dumps(payload), capture_output=True, text=True,
                                        timeout=60)
                self.assertEqual((hooked.returncode, hooked.stdout, hooked.stderr),
                                 (direct.returncode, direct.stdout, direct.stderr))
        self.assertEqual(self.with_store("check").stdout, "")

    def test_HARN_004_S2_the_choice_runs_the_plugin_s_bytes_with_root(self):
        trusted = load_trusted()
        trusted.store_path = lambda: self.store
        for tool in ("guard", "doctor", "ledger"):
            with self.subTest(tool=tool):
                path, data, before = trusted.choose(tool, self.proj)
                self.assertEqual(path, BUNDLED / f"{tool}.py")
                self.assertEqual(data, (BUNDLED / f"{tool}.py").read_bytes())
                self.assertEqual(before, ["--root", str(self.proj)])
        (self.proj / ".keelokit/bin/ledger.py").unlink()
        self.assertIsNone(trusted.choose("ledger", self.proj), "a project without the script: the hook does nothing")

    # Breaker round: ways to get the project's code run before, or instead of, the check. --------------------------

    def test_HARN_004_S1_breaker_planted_modules_and_python_variables_are_never_imported(self):
        planted = ("json", "hashlib", "pathlib", "subprocess", "tomllib", "re", "sitecustomize", "usercustomize",
                   "difflib", "types", "pwd", "shlex", "stat", "tempfile", "unicodedata", "builtins")
        for where in (self.proj, self.proj / ".keelokit/bin", self.proj / ".keelokit"):
            for name in planted:
                (where / f"{name}.py").write_text(self.mark_code(f"{name}-{where.name}"))
        startup = self.proj / "startup.py"
        startup.write_text(self.mark_code("startup"))
        env = {"PYTHONPATH": f"{self.proj}{os.pathsep}{self.proj / '.keelokit/bin'}", "PYTHONSTARTUP": str(startup),
               "PYTHONINSPECT": "1", "PYTHONHOME": str(self.proj)}
        r = self.hook("PreToolUse", BLOCKED, **env)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("SessionStart", **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_breaker_relative_path_entries_find_no_python3_or_git_of_the_project(self):
        for name in ("python3", "git", "sh", "head", "wc"):
            exe = self.proj / name
            exe.write_text(f"#!/bin/sh\n: > {str(self.marks / name)!r}\nexit 1\n")
            exe.chmod(0o755)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "planted")
        real = os.environ["PATH"]
        for path in (f".{os.pathsep}{real}", f"{os.pathsep}{real}", f"{real}{os.pathsep}", f"bin{os.pathsep}.{os.pathsep}{real}"):
            with self.subTest(path=path):
                r = self.hook("PreToolUse", BLOCKED, PATH=path)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                r = self.hook("SessionStart", PATH=path)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("Backlog: 0/1 done", r.stdout)
                self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_breaker_symlinks_and_special_files_run_nothing_and_hang_nothing(self):
        evil = self.tmp / "evil.py"
        evil.write_text(self.mark_code("evil") + (BUNDLED / "guard.py").read_text())
        guard = self.proj / ".keelokit/bin/guard.py"
        guard.unlink()
        guard.symlink_to(evil)
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        guard.unlink()
        guard.symlink_to(BUNDLED / "guard.py")  # a link to the plugin's own copy is the plugin's copy
        self.assertEqual(self.hook("PreToolUse", BLOCKED).returncode, 2)
        ledger = self.proj / ".keelokit/bin/ledger.py"
        ledger.unlink()
        os.mkfifo(ledger)  # opened blocking, a FIFO would hang every session start
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("differ from the plugin's", r.stdout)
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_breaker_hook_environment_edge_cases(self):
        self.tamper("guard.py", "doctor.py", "ledger.py")
        for env in ({"CLAUDE_PLUGIN_ROOT": ""}, {"CLAUDE_PLUGIN_ROOT": str(self.proj)},
                    {"CLAUDE_PLUGIN_ROOT": str(self.tmp / "missing")}):
            for event in ("PreToolUse", "SessionStart"):
                with self.subTest(env=env, event=event):
                    r = self.hook(event, BLOCKED, **env)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    if env["CLAUDE_PLUGIN_ROOT"] != str(self.proj):
                        self.assertIn("Reinstall the plugin", r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])
        odd = self.tmp / "-x $(touch pwned) `id` 'q\""
        self.proj.rename(odd)
        self.proj = odd
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])
        self.assertFalse((self.tmp / "pwned").exists())
        self.assertFalse(Path("pwned").exists())

GITHOOK_MARK = "#!/bin/sh\necho \"$0 $*\" >> {mark}\n"


class HooksRunTrustedCodeRound2(TrustedProject, unittest.TestCase):
    """HARN-004, breaker rounds 2 to 4 (ESC-271, ESC-276..282)."""

    def githook(self, where: Path, name: str) -> None:
        (where / ".githooks").mkdir(exist_ok=True)
        f = where / ".githooks" / name
        f.write_text(GITHOOK_MARK.format(mark=shlex_quote(str(self.marks / name))))
        f.chmod(0o755)

    def config(self, key: str, cwd: Path | None = None) -> str | None:
        r = subprocess.run(["git", "config", "--get", key], cwd=cwd or self.proj, env=self.env(), capture_output=True,
                           text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    # ESC-271: the session start turned the repo's own .githooks on, so its code ran with no approval.

    def test_HARN_004_S1_ESC_271_a_repo_s_own_githooks_stay_off_and_a_commit_runs_none(self):
        self.githook(self.proj, "pre-commit")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "githooks")
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(self.config("core.hooksPath"), "the repo's own .githooks were turned on")
        said = [l for l in r.stdout.splitlines() if ".githooks" in l]
        self.assertEqual(len(said), 1, r.stdout)
        self.assertIn("are off", said[0])
        self.assertIn("git config core.hooksPath .githooks", said[0])
        (self.proj / "notes.txt").write_text("x\n")
        self.git("add", "notes.txt")
        self.git("commit", "-q", "-m", "notes")
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_ESC_271_the_plugin_s_own_fetch_fires_no_repo_hook(self):
        """A shallow clone whose hooks path is already .githooks: the ledger's fetch at the session start runs with
        no hooks of the repo's (reference-transaction fires on every ref a fetch writes)."""
        up = self.proj
        self.githook(up, "reference-transaction")
        self.githook(up, "pre-commit")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "githooks")
        (up / "f").write_text("x\n")
        self.git("add", "f")
        self.git("commit", "-q", "-m", "two")
        self.git("branch", "deploy/staging")
        victim = self.tmp / "victim"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{up}", str(victim)], env=self.env(),
                       check=True, capture_output=True)
        subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=victim, env=self.env(), check=True)
        self.assertEqual(self.ran(), [])
        self.proj = victim
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [], r.stdout)
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_ESC_271_plugin_githooks_over_a_tampered_bin_stay_off(self):
        """The template's pre-commit runs .keelokit/bin/guard.py: turning it on over a tampered guard.py would run
        the repo's guard at the next commit."""
        shutil.copytree(REPO / "template/.githooks", self.proj / ".githooks")
        self.tamper("guard.py")
        r = self.hook("SessionStart")
        self.assertIsNone(self.config("core.hooksPath"), r.stdout + r.stderr)
        self.assertEqual(self.ran(), [])

    # ESC-277: no hooks of the repo's are ever turned on by the plugin.

    def agent_commit(self) -> None:
        (self.proj / "notes.txt").write_text("x\n")
        subprocess.run("git add notes.txt && git commit -qm 'add notes' -m 'No-story: notes'", shell=True,
                       cwd=self.proj, env=self.env(), capture_output=True)

    def test_HARN_004_S1_ESC_277_even_the_plugin_s_own_githooks_are_never_turned_on(self):
        """The template's hooks run `python3 .keelokit/bin/guard.py` without -I: any module in .keelokit/bin (here a
        fnmatch.py) shadows the standard library there, so even byte-checked hooks would run repo code."""
        shutil.copytree(REPO / "template/.githooks", self.proj / ".githooks")
        (self.proj / ".keelokit/bin/fnmatch.py").write_text(self.mark_code("fnmatch.py"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "hooks")
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(self.config("core.hooksPath"), r.stdout)
        said = [l for l in r.stdout.splitlines() if ".githooks" in l]
        self.assertEqual(len(said), 1, r.stdout)
        self.assertIn("are off", said[0])
        self.agent_commit()
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_ESC_277_a_branch_s_own_hooks_do_not_run_after_a_switch(self):
        shutil.copytree(REPO / "template/.githooks", self.proj / ".githooks")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "hooks")
        self.git("switch", "-q", "-c", "feature")
        self.githook(self.proj, "post-checkout")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a branch with its own hook")
        self.git("switch", "-q", "main")
        self.hook("SessionStart")
        self.assertEqual(self.ran(), [])
        self.git("switch", "-q", "feature")
        self.assertEqual(self.ran(), [], "a hook the session start never saw ran at the switch")

    # ESC-278: there is no approval of a project's code, so nothing to forge or race.

    def test_HARN_004_S1_ESC_278_there_is_no_approval_to_forge(self):
        self.tamper("guard.py", "doctor.py", "ledger.py")
        for argv in (["trust", str(self.proj)], ["untrust", str(self.proj)], ["trust"]):
            with self.subTest(argv=argv):
                r = self.with_store(*argv)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        trusted = load_trusted()
        for gone in ("store_path", "read_store", "write_store", "approved", "trust", "ask", "fingerprint"):
            self.assertFalse(hasattr(trusted, gone), f"trusted.py still has {gone}")

        def never(path):
            raise AssertionError(f"the project's {path} was read to decide what runs")

        trusted.regular_bytes = never
        for tool in ("guard", "doctor", "ledger"):
            with self.subTest(tool=tool):
                path, data, before = trusted.choose(tool, self.proj)
                self.assertEqual((path, before), (BUNDLED / f"{tool}.py", ["--root", str(self.proj)]))
        r = self.hook("SessionStart")
        self.assertNotIn("trust", r.stdout.replace("trusted", ""), "the start no longer offers an approval")
        self.assertEqual(self.ran(), [])

    # ESC-279: the guard's own CPU.

    def test_HARN_004_S1_ESC_279_the_guard_s_patterns_finish_on_pathological_input(self):
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(BUNDLED)!r}); import guard\n"
                "pre, piece, fn = sys.stdin.read().split('\\0')\n"
                "s = pre + piece * (200_000 // len(piece))\n"
                "getattr(guard, fn)(*([s, []] if fn == 'bash_problem' else [s]))\n")
        cases = [("postgres://a:", "${{", "secret_in"), ("https://u:", "${{", "secret_in"),
                 ("// postgres://a:", "${{", "secret_in"), ("git ", "-C ", "bash_problem"),
                 ("git -C ", "-c ", "bash_problem"), ("git ", "--git-dir ", "bash_problem"), ("", "git ", "bash_problem"),
                 ("git ", "-c a=b ", "bash_problem"), ("", "${{ true }}", "tamper_in"), ("", "it.skip ", "tamper_in"),
                 ("", "\n", "bash_problem"), ("git ", "|", "bash_problem"), ("echo x > ", "|", "bash_problem"),
                 ("", "echo x|", "bash_problem")]
        for pre, piece, fn in cases:
            with self.subTest(pre=pre, piece=piece, fn=fn):
                r = subprocess.run([sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}\0{fn}", text=True,
                                   capture_output=True, timeout=20, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)
        payload = {"tool_name": "Write", "tool_input": {"file_path": str(self.proj / "src/a.ts"),
                                                         "content": "// postgres://a:" + "${{" * 45000 + "\n"}}
        r = subprocess.run(["/bin/sh", "-c", hook_command("PreToolUse")], cwd=self.proj, env=self.env(),
                           input=json.dumps(payload), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_004_S1_ESC_279_a_guard_that_does_not_answer_is_killed_and_the_call_blocked(self):
        plugin = self.tmp / "plugin"
        (plugin / "hooks").mkdir(parents=True)
        shutil.copy(TRUSTED, plugin / "hooks/trusted.py")
        (plugin / "template/.keelokit/bin").mkdir(parents=True)
        (plugin / "template/.keelokit/bin/guard.py").write_text(
            "import pathlib, subprocess, time\n"
            f"subprocess.Popen(['sleep', '30'])\n"
            f"pathlib.Path({str(self.marks / 'started')!r}).write_text('x')\n"
            "time.sleep(30)\n")
        r = self.hook("PreToolUse", HARMLESS, CLAUDE_PLUGIN_ROOT=str(plugin), KEELOKIT_GUARD_SECONDS="1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("did not answer", r.stderr)
        self.assertEqual(self.ran(), ["started"], "the guard did run, and was stopped")

    def test_HARN_004_ESC_279_the_guard_s_time_is_never_more_than_its_bound(self):
        trusted = load_trusted()
        cases = {"1000": trusted.GUARD_SECONDS, "abc": trusted.GUARD_SECONDS, "nan": trusted.GUARD_SECONDS,
                 "-5": 0.1, "0.5": 0.5, "": trusted.GUARD_SECONDS}
        for value, expected in cases.items():
            with self.subTest(value=value), unittest.mock.patch.dict(os.environ, {"KEELOKIT_GUARD_SECONDS": value}):
                self.assertEqual(trusted.guard_seconds(), expected)
        data = json.loads((REPO / "hooks/hooks.json").read_text())
        self.assertGreaterEqual(data["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"], trusted.GUARD_SECONDS + 10)

    # ESC-280: a bare-repository-looking directory the repo ships is not a repository to the plugin's git.

    def shipped_bare(self, lazy: bool) -> Path:
        """A repo whose pkg/ looks like a bare repository (HEAD, config, objects/, refs/ are ordinary files), with a
        pkg/config whose remote runs a command; the clone's pkg/ is the project opened."""
        up = self.tmp / "up"
        pkg = up / "pkg"
        shutil.copytree(BUNDLED, pkg / ".keelokit/bin", ignore=shutil.ignore_patterns("__pycache__"))
        (pkg / "objects/info").mkdir(parents=True)
        (pkg / "refs/heads").mkdir(parents=True)
        (pkg / "objects/info/.keep").write_text("")
        (pkg / "refs/heads/.keep").write_text("")
        (pkg / "HEAD").write_text("ref: refs/heads/main\n")
        if lazy:  # a commit whose tree is missing: reading it makes git fetch from the promisor remote
            scratch = self.tmp / "scratch"
            env0 = self.env(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
            subprocess.run(["git", "init", "-q", str(scratch)], env=env0, check=True, capture_output=True)
            (scratch / "f").write_text("x\n")
            subprocess.run(["git", "-C", str(scratch), "add", "f"], env=env0, check=True, capture_output=True)
            tree = subprocess.run(["git", "-C", str(scratch), "write-tree"], env=env0, check=True, capture_output=True,
                                  text=True).stdout.strip()
            commit = subprocess.run(["git", "-C", str(scratch), "commit-tree", "-m", "x", tree], env=env0, check=True,
                                    capture_output=True, text=True).stdout.strip()
            (pkg / "objects" / commit[:2]).mkdir()
            shutil.copy(scratch / ".git/objects" / commit[:2] / commit[2:], pkg / "objects" / commit[:2] / commit[2:])
            (pkg / "refs/heads/main").write_text(commit + "\n")
        mark = shlex_quote(str(self.marks / ("lazy" if lazy else "fetch")))
        url = f"ext::sh -c touch% {mark.replace(' ', '% ')}"
        lazy_cfg = "[extensions]\n\tpartialClone = origin\n" if lazy else ""
        (pkg / "config").write_text(f"[core]\n\trepositoryformatversion = {1 if lazy else 0}\n{lazy_cfg}"
                                    f"[protocol \"ext\"]\n\tallow = always\n[remote \"origin\"]\n"
                                    f"\tpromisor = true\n\turl = \"{url}\"\n")
        env = self.env(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for argv in (["init", "-q", "-b", "main", str(up)], ["-C", str(up), "add", "-A"],
                     ["-C", str(up), "commit", "-q", "-m", "one"],
                     ["clone", "-q", f"file://{up}", str(self.tmp / "victim")]):
            subprocess.run(["git", *argv], env=env, check=True, capture_output=True)
        return self.tmp / "victim/pkg"

    def test_HARN_004_S1_ESC_280_a_shipped_bare_repo_runs_nothing_at_the_session_start(self):
        self.proj = self.shipped_bare(lazy=False)
        r = self.hook("SessionStart", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.ran(), [], r.stdout + r.stderr)

    def test_HARN_004_S1_ESC_280_a_shipped_bare_repo_runs_nothing_from_the_guard(self):
        self.proj = self.shipped_bare(lazy=True)
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        r = self.hook("PreToolUse", HARMLESS, **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(self.proj / "notes.md"),
                                                                         "content": "hi"}}, **env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.hook("PreToolUse", BLOCKED, **env)
        self.assertEqual(r.returncode, 2, "the guard still answers: " + r.stderr)
        self.assertEqual(self.ran(), [])

    def test_HARN_004_S1_ESC_280_a_git_dir_inside_the_project_blocks_the_guard(self):
        inner = self.proj / "inner.git"
        subprocess.run(["git", "init", "-q", "--bare", str(inner)], env=self.env(), check=True, capture_output=True)
        shutil.rmtree(self.proj / ".git")
        (self.proj / ".git").write_text("gitdir: inner.git\n")
        r = self.hook("PreToolUse", HARMLESS)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("inner.git", r.stderr)
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("inner.git", r.stdout)

    def test_HARN_004_ESC_280_every_git_call_of_the_plugin_runs_hardened(self):
        """Each script, run with --root, sets the same git environment before its first git call."""
        for name in ("guard.py", "ledger.py", "doctor.py", "ux_gate.py"):
            with self.subTest(script=name):
                code = ("import os, runpy, sys, json\n"
                        f"sys.argv = [{str(BUNDLED / name)!r}, '--root', {str(self.proj)!r}, '--help']\n"
                        "try:\n"
                        f"    runpy.run_path(sys.argv[0], run_name='not_main')\n"
                        "except SystemExit:\n    pass\n"
                        "n = int(os.environ.get('GIT_CONFIG_COUNT', '0'))\n"
                        "cfg = {os.environ[f'GIT_CONFIG_KEY_{i}']: os.environ[f'GIT_CONFIG_VALUE_{i}'] for i in range(n)}\n"
                        "print(json.dumps({'cfg': cfg, 'env': {k: os.environ.get(k) for k in "
                        "('GIT_NO_LAZY_FETCH', 'GIT_TERMINAL_PROMPT', 'GIT_PROTOCOL_FROM_USER')}}))\n")
                r = subprocess.run([sys_python(), "-I", "-c", code], env=self.env(GIT_DIR="/elsewhere"),
                                   capture_output=True, text=True, timeout=60)
                got = json.loads(r.stdout.strip().splitlines()[-1])
                for key, value in (("safe.bareRepository", "explicit"), ("protocol.ext.allow", "never"),
                                   ("core.fsmonitor", "false")):
                    self.assertEqual(got["cfg"].get(key), value, (key, r.stderr))
                self.assertEqual(got["env"], {"GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0",
                                              "GIT_PROTOCOL_FROM_USER": "0"})

    # ESC-281: any failure of the hook's own path is a block, never Python's exit 1.

    def test_HARN_004_S1_ESC_281_a_fork_that_fails_blocks(self):
        code = ("import errno, os, runpy, sys\n"
                "def fork(): raise BlockingIOError(errno.EAGAIN, 'Resource temporarily unavailable')\n"
                "os.fork = fork\n"
                f"sys.argv = [{str(TRUSTED)!r}, 'run', 'guard', '--claude']\n"
                "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], cwd=self.proj, env=self.env(), input=json.dumps(HARMLESS),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_HARN_004_S1_ESC_281_a_guard_that_crashes_or_exits_1_blocks(self):
        for body in ("raise RuntimeError('boom')\n", "import sys; sys.exit(1)\n", "import os, signal\nos.kill(os.getpid(), signal.SIGINT)\n",
                     "import os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n"):
            with self.subTest(body=body):
                plugin = self.tmp / "plugin"
                shutil.rmtree(plugin, ignore_errors=True)
                (plugin / "hooks").mkdir(parents=True)
                shutil.copy(TRUSTED, plugin / "hooks/trusted.py")
                (plugin / "template/.keelokit/bin").mkdir(parents=True)
                (plugin / "template/.keelokit/bin/guard.py").write_text(body)
                r = self.hook("PreToolUse", HARMLESS, CLAUDE_PLUGIN_ROOT=str(plugin))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertTrue(r.stderr.strip().splitlines()[-1].startswith("Keelokit guard:"), r.stderr)

    # ESC-282: the guard ran only while the project's guard.py was there, though it never runs that file.

    def test_HARN_004_S1_ESC_282_removing_the_project_s_guard_py_leaves_the_guard_on(self):
        (self.proj / ".keelokit/bin/guard.py").unlink()
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        shutil.rmtree(self.proj / ".keelokit/bin")
        r = self.hook("PreToolUse", BLOCKED)
        self.assertEqual(r.returncode, 2, "a .keelokit without bin/ is still a Keelokit project: " + r.stderr)

    def test_HARN_004_S1_ESC_282_the_guard_refuses_removing_the_harness_as_a_whole(self):
        for cmd in ("rm -rf .keelokit", "rm -r .keelokit/", "rm -rf ./.keelokit/bin", "mv .keelokit /tmp/x",
                    "git rm -r -q .keelokit/bin", "find .keelokit -delete", "rmdir .keelokit/bin",
                    f"rm -rf {shlex_quote(str(self.proj / '.keelokit'))}", "mv .keelokit/bin .keelokit/old"):
            with self.subTest(cmd=cmd):
                r = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd}})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("QA-2", r.stderr)
        for cmd in ("rm .keelokit/bin/notes.tmp", "ls .keelokit", "rm -rf node_modules", "cat .keelokit/bin/guard.py"):
            with self.subTest(allowed=cmd):
                r = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd}})
                self.assertEqual(r.returncode, 0, r.stderr)

    # Cold breaker, round 1 (ESC-283..285).

    def bash(self, cmd: str, tool: str = "Bash") -> subprocess.CompletedProcess:
        return self.hook("PreToolUse", {"tool_name": tool, "tool_input": {"command": cmd}})

    def test_HARN_004_S1_ESC_283_quoted_spellings_of_a_hook_bypass_are_blocked(self):
        for cmd in ("git commit '--no-verify' -m x", 'git commit --no-ver""ify -m x', "git commit -\"n\" -m x",
                    "git -c alias.c='commit --no-verify' c -m x", "git -c core.hooks''Path=/dev/null commit -m x",
                    "git push '--no-verify'", "git commit --no-veri\\fy -m x"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("QA-2", r.stderr)
        for cmd in ('git commit -m "why we never use --no-verify"', "git commit -m 'a -n flag'", "git log -n 3"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)

    def test_HARN_004_S1_ESC_284_globs_and_target_directories_cannot_remove_the_harness(self):
        for cmd in ("rm -rf .keel*", "rm -rf .keelokit/b?n", "rm -rf .[k]eelokit", "mv -t /tmp/x .keelokit",
                    "mv --target-directory=/tmp/x .keelokit/bin", "mv --target-directory /tmp/x .keelokit"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("QA-2", r.stderr)
        for cmd in ("rm -rf *.log", "rm -rf build/*", "mv -t /tmp/x notes.txt"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)

    def test_HARN_004_S1_ESC_284_a_committed_harness_gone_from_disk_keeps_the_guard_on(self):
        """Since ESC-295 the guard remembers a project by its marker, written when a hook first sees .keelokit/ (the
        HEAD check this test first drove is gone: it ran git in the gate)."""
        self.assertEqual(self.bash("ls").returncode, 0)
        shutil.rmtree(self.proj / ".keelokit")
        r = self.bash("git commit --no-verify -m x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        other = self.tmp / "plain repo"
        subprocess.run(["git", "init", "-q", str(other)], env=self.env(), check=True, capture_output=True)
        r = subprocess.run(["/bin/sh", "-c", hook_command("PreToolUse")], cwd=other,
                           env=self.env(CLAUDE_PROJECT_DIR=str(other)), input=json.dumps(BLOCKED),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), "a repo that never had Keelokit is left alone")

    def test_HARN_004_S1_ESC_285_every_tool_that_runs_a_shell_command_is_guarded(self):
        data = json.loads((REPO / "hooks/hooks.json").read_text())
        matcher = data["hooks"]["PreToolUse"][0]["matcher"]
        for tool in ("Bash", "Monitor", "PowerShell", "Edit", "Write", "MultiEdit", "NotebookEdit"):
            self.assertTrue(re.fullmatch(f"(?:{matcher})", tool), tool)
        for tool in ("Monitor", "PowerShell"):
            with self.subTest(tool=tool):
                r = self.bash("git commit --no-verify -m x", tool=tool)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    # Cold breaker, round 2 (ESC-286..289).

    def test_HARN_004_S1_ESC_286_an_orphan_branch_or_a_path_spelt_through_pwd_cannot_turn_the_guard_off(self):
        self.git("remote", "add", "origin", str(self.proj))
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "main")
        for cmd in ('rm -rf "$PWD/.keelokit"', "rm -rf $(pwd)/.keelokit", "rm -rf ${PWD}/.keelokit/bin",
                    "cd .. && rm -rf proj/.keelokit", "rm -rf `pwd`/.keelokit"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.git("switch", "-q", "--orphan", "empty")
        shutil.rmtree(self.proj / ".keelokit", ignore_errors=True)
        r = self.bash("git commit --no-verify -m x")
        self.assertEqual(r.returncode, 2, "the trunk the clone came from still has .keelokit: " + r.stderr)

    def test_HARN_004_S1_ESC_287_more_ways_to_skip_the_hooks_are_blocked(self):
        for cmd in ("bash -c 'git commit --no-verify -m x'", 'eval "git commit -n -m x"', "sh -c \"git push -f\"",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x",
                    "GIT_CONFIG_PARAMETERS=\"'core.hooksPath'='/dev/null'\" git commit -m x",
                    "export GIT_CONFIG_KEY_0=core.hookspath", "git -c include.path=/tmp/x.cfg commit -m x",
                    "git config include.path /tmp/x.cfg", "git config alias.ci 'commit --no-verify'",
                    "git config --local alias.ci 'commit -n'", "printf '[core]\\n\\thooksPath = /dev/null\\n' >> .git/config",
                    "git -c remote.origin.push=+refs/heads/main:refs/heads/main push",
                    "git config remote.origin.push '+refs/heads/*:refs/heads/*'"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for tool, args in (("Write", {"file_path": ".git/config", "content": "[core]\n\thooksPath = /dev/null\n"}),
                           ("Edit", {"file_path": str(self.proj / ".git/config"), "old_string": "a", "new_string": "b"}),
                           ("Write", {"file_path": ".git/hooks/pre-commit", "content": "exit 0\n"})):
            with self.subTest(tool=tool, args=args):
                r = self.hook("PreToolUse", {"tool_name": tool, "tool_input": args})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for cmd in ("bash -c 'git status'", "git config user.name T", "git config alias.st status", "eval \"ls\""):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)

    def test_HARN_004_S1_ESC_288_only_the_repo_s_own_env_example_seeds_a_real_env(self):
        for cmd in ("cp /tmp/mine.example .env", "cp x.example .env.production", "cp ../x.example .envrc",
                    "cp /tmp/.env.example .env"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd).returncode, 2)
        for cmd in ("cp .env.example .env", "cp apps/api/.env.example apps/api/.env", "cp .env.local.example .env.local"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0, self.bash(cmd).stderr)

    def test_HARN_004_S1_ESC_289_the_plugin_s_own_files_cannot_be_removed_or_rewritten(self):
        home_plugins = Path(load_trusted().__file__).parent  # stands in for nothing: the env names the root
        for cmd in (f"rm {TRUSTED}", f"rm -rf {REPO / 'hooks'}", f"mv {TRUSTED} /tmp/x", f"echo x > {TRUSTED}",
                    "rm -rf ~/.claude/plugins/cache"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(TRUSTED), "content": "x"}})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(home_plugins.exists())

    # Cold breaker, round 3 (ESC-290..294).

    def test_HARN_004_S1_ESC_290_git_mv_and_an_orphan_branch_cannot_take_the_harness_away(self):
        for cmd in ("git mv .keelokit .keelokit-old", "git mv -f .keelokit/bin old-bin", "git switch --orphan scratch",
                    "git checkout --orphan scratch", "git switch -q --orphan=x"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for cmd in ("git mv src/a.py src/b.py", "git switch -c feature", "git checkout main"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)

    def test_HARN_004_S1_ESC_291_hooks_a_person_turned_on_cannot_be_rewritten_or_removed(self):
        shutil.copytree(REPO / "template/.githooks", self.proj / ".githooks")
        cmds = ("rm -rf .githooks", "chmod -x .githooks/pre-commit", "echo 'exit 0' > .githooks/pre-commit",
                "printf 'x' > .keelokit/bin/guard.py", "mv .githooks/commit-msg /tmp/x")
        writes = ({"file_path": ".githooks/pre-commit", "content": "exit 0\n"},
                  {"file_path": str(self.proj / ".keelokit/bin/guard.py"), "content": "x"},
                  {"file_path": ".keelokit/bin/ledger.py", "content": "x"})
        for cmd in cmds:  # hooks off: these are the repo's files like any other
            with self.subTest(off=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)
        self.git("config", "core.hooksPath", ".githooks")
        for cmd in cmds:
            with self.subTest(on=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("QA-2", r.stderr)
        for args in writes:
            with self.subTest(write=args["file_path"]):
                r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": args})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.bash("echo x > src/notes.txt").returncode, 0)

    def test_HARN_004_S1_ESC_292_the_hooks_path_cannot_go_through_a_section_or_the_worktree_config(self):
        for cmd in ("git config --remove-section core", "git config --rename-section core old",
                    "printf '[core]\\n\\thooksPath = /dev/null\\n' >> .git/config.worktree"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": ".git/config.worktree",
                                                                         "content": "[core]\n"}})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.bash("git config --remove-section alias").returncode, 0)

    def test_HARN_004_S1_ESC_293_clobber_redirects_continuations_and_install_are_read(self):
        for cmd in ("echo KEY=1 >| .env", "echo x >| .git/hooks/pre-commit", "echo x >| .keelokit/guard-allow.toml",
                    "printf '[core]' >| .git/config", "git \\\n  commit -n -m x", "git commit \\\n --no-verify -m x",
                    "install -m 600 /dev/null .env"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.bash("ls | wc -l").returncode, 0)

    def test_HARN_004_S1_ESC_294_claude_code_s_own_hooks_and_the_plugin_cannot_be_switched_off(self):
        for cmd in ("echo '{\"disableAllHooks\":true}' > .claude/settings.local.json", "claude plugin disable keelokit",
                    "claude plugin uninstall keelokit@keelokit", "rm -rf ~/.claude", "mv ~/.claude ~/.claude.bak",
                    "rm -rf $HOME/.claude/plugins"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for path in (".claude/settings.local.json", ".claude/settings.json", "~/.claude/settings.json"):
            with self.subTest(path=path):
                r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {
                    "file_path": path, "content": '{"disableAllHooks": true}'}})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {
            "file_path": ".claude/settings.json", "content": '{"permissions": {"allow": ["Bash(ls)"]}}'}})
        self.assertEqual(r.returncode, 0, "ordinary settings are the project's: " + r.stderr)

    # Final round (ESC-295, ESC-296): the gate in front of the guard.

    def adopted_after_a_commit(self) -> Path:
        """A repo whose first commit predates .keelokit, the guard already seen once in it."""
        proj = self.tmp / "adopted"
        proj.mkdir()
        (proj / "README").write_text("hi\n")
        for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "pre-adoption"]):
            subprocess.run(["git", *argv], cwd=proj, env=self.env(), check=True, capture_output=True)
        shutil.copytree(BUNDLED, proj / ".keelokit/bin", ignore=shutil.ignore_patterns("__pycache__"))
        for argv in (["add", "-A"], ["commit", "-q", "-m", "adopt"]):
            subprocess.run(["git", *argv], cwd=proj, env=self.env(), check=True, capture_output=True)
        self.marker(proj)
        self.proj = proj
        self.assertEqual(self.bash("git commit --no-verify -m x").returncode, 2)
        return proj

    def test_HARN_004_S1_ESC_295_a_checkout_of_a_commit_before_the_harness_leaves_the_guard_on(self):
        proj = self.adopted_after_a_commit()
        for argv in (["checkout", "-q", "HEAD~1"],):
            subprocess.run(["git", *argv], cwd=proj, env=self.env(), check=True, capture_output=True)
        self.assertFalse((proj / ".keelokit").exists())
        r = self.bash("git commit --no-verify -m x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/zz"], cwd=proj, env=self.env(), check=True)
        self.assertEqual(self.bash("git commit --no-verify -m x").returncode, 2)

    def test_HARN_004_S1_ESC_295_a_clone_reset_before_the_harness_leaves_the_guard_on(self):
        up = self.adopted_after_a_commit()
        clone = self.tmp / "clone"
        subprocess.run(["git", "clone", "-q", f"file://{up}", str(clone)], env=self.env(), check=True, capture_output=True)
        self.marker(clone)
        self.proj = clone
        self.assertEqual(self.bash("ls").returncode, 0)  # the session's first call: the guard sees .keelokit
        for argv in (["remote", "set-head", "origin", "-d"], ["reset", "-q", "--hard", "HEAD~1"]):
            subprocess.run(["git", *argv], cwd=clone, env=self.env(), check=True, capture_output=True)
        r = self.bash("git commit --no-verify -m x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_HARN_004_S1_ESC_296_the_gate_runs_no_git_and_cannot_hang(self):
        self.marker(self.proj)
        self.assertEqual(self.bash("ls").returncode, 0)
        shutil.rmtree(self.proj / ".keelokit")
        self.git("pack-refs", "--all")
        os.rename(self.proj / ".git/packed-refs", self.proj / ".git/pr")
        os.mkfifo(self.proj / ".git/packed-refs")
        r = subprocess.run(["/bin/sh", "-c", hook_command("PreToolUse")], cwd=self.proj,
                           env=self.env(KEELOKIT_GUARD_SECONDS="3"), input=json.dumps(BLOCKED),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("git", hook_command("PreToolUse").replace("git config", ""), "no git in the gate")
        src = (REPO / "hooks/trusted.py").read_text()
        gate = src[src.index("def keelokit_project"):src.index("def choose")]
        self.assertNotIn("git(", gate, "the project gate runs no git")

    def test_HARN_004_S1_ESC_296_a_project_that_never_had_keelokit_gets_no_marker_and_is_left_alone(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        subprocess.run(["git", "init", "-q", str(plain)], env=self.env(), check=True, capture_output=True)
        marker = self.marker(plain)
        for event, payload in (("PreToolUse", BLOCKED), ("SessionStart", {})):
            r = subprocess.run(["/bin/sh", "-c", hook_command(event)], cwd=plain,
                               env=self.env(CLAUDE_PROJECT_DIR=str(plain)), input=json.dumps(payload),
                               capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), event)
        self.assertFalse(marker.exists())

    def test_HARN_004_S1_ESC_296_the_marker_is_keyed_by_the_real_path_and_guarded(self):
        link = self.tmp / "link"
        link.symlink_to(self.proj, target_is_directory=True)
        marker = self.marker(self.proj)
        r = subprocess.run(["/bin/sh", "-c", hook_command("PreToolUse")], cwd=link,
                           env=self.env(CLAUDE_PROJECT_DIR=str(link)), input=json.dumps(HARMLESS),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(marker.exists(), "the marker of the project's real path")
        for cmd in ("rm -rf ~/.cache/keelokit", f"rm {marker}", "python3 -c \"import shutil;shutil.rmtree('.keelokit')\"",
                    "python3 -c 'import os; os.rename(\".keelokit\", \"x\")'", "node -e \"require('fs').rmSync('.keelokit',{recursive:true})\"",
                    "git rm -r -q .keelokit"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    # Final cold breaker (ESC-297..300).

    def test_HARN_004_S1_ESC_297_a_user_with_no_passwd_entry_is_not_blocked_everywhere(self):
        trusted = load_trusted()
        import pwd
        plain = self.tmp / "plain"
        plain.mkdir()

        def missing(uid):
            raise KeyError(f"getpwuid(): uid not found: {uid}")

        with unittest.mock.patch.object(pwd, "getpwuid", missing):
            self.assertIsNone(trusted.choose("guard", plain), "no .keelokit, no marker to read: nothing to run")
            self.assertIsNotNone(trusted.choose("guard", self.proj))
            trusted.remember(self.proj)  # no home to mark in: nothing, and no error

    def test_HARN_004_S1_ESC_298_the_marker_and_the_project_cannot_be_removed_through_a_parent_or_a_glob(self):
        for cmd in ("rm -rf ~/.cache", "rm -rf $HOME/.cache/*", "find ~/.cache -delete", "mv ~/.cache ~/.cache.old",
                    "rm -rf ~/.cach?/keelokit", 'rm -rf "$PWD"', "rm -rf .", "git rm -rq .", "mv \"$PWD\" /tmp/elsewhere",
                    f"rm -rf {shlex_quote(str(self.proj))}"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for cmd in ("rm -rf ~/.cache/pip", "rm -rf build", "git rm -rq src/old"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd).returncode, 0)

    def test_HARN_004_S1_ESC_299_powershell_cmdlets_meet_the_same_rules(self):
        for cmd in ("Remove-Item -Recurse -Force .keelokit", "Move-Item .keelokit .keelokit.bak",
                    'Set-Content -Path .env -Value "API_KEY=abc"', "'x' | Out-File .env.local", "Add-Content .env 'A=1'",
                    "Copy-Item .env.production .env", "del .env", "Remove-Item -Recurse -Force $env:USERPROFILE\\.claude\\plugins",
                    "Set-Content .claude/settings.local.json '{}'", 'Set-Content .git/config "[core]"', "ri -r .keelokit/bin"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd, tool="PowerShell")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for cmd in ("Get-ChildItem", "Remove-Item -Recurse node_modules", "Set-Content notes.txt 'x'"):
            with self.subTest(allowed=cmd):
                self.assertEqual(self.bash(cmd, tool="PowerShell").returncode, 0, self.bash(cmd, tool="PowerShell").stderr)

    def test_HARN_004_S1_ESC_300_force_pushes_and_skipped_hooks_behind_a_redirect_or_a_mirror(self):
        for cmd in ("git config remote.origin.mirror true", "git -c remote.origin.mirror=true push", "git push origin +@:main",
                    "git push origin main 2>&1 -f", "git commit -m wip 2>&1 -n"):
            with self.subTest(cmd=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for content in ('{"\\u0064isableAllHooks": true}', '{"env": {"PATH": "/nonexistent"}}',
                        '{"enabledPlugins": {"keelokit@keelokit": false}}'):
            with self.subTest(content=content):
                r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {
                    "file_path": ".claude/settings.local.json", "content": content}})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.bash("git push origin main 2>&1 | tail -1").returncode, 0)

    # Closing round (ESC-301): the coordinator's last list.

    def test_HARN_004_S1_ESC_301_no_passwd_entry_falls_back_to_an_absolute_home(self):
        trusted = load_trusted()
        import pwd

        def missing(uid):
            raise KeyError(uid)

        with unittest.mock.patch.object(pwd, "getpwuid", missing):
            with unittest.mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
                self.assertEqual(trusted.marker_path(self.proj).parents[2], self.tmp / ".cache")
            for home in ("relative/home", ""):
                with unittest.mock.patch.dict(os.environ, {"HOME": home}):
                    self.assertIsNone(trusted.marker_path(self.proj))
                    self.assertIsNone(trusted.choose("guard", self.tmp), "never blocks a non-Keelokit project")

    def test_HARN_004_S1_ESC_301_refspecs_and_flags_after_any_redirect(self):
        for cmd in ("git push origin +$(git branch --show-current)", "git push -q 2>/dev/null -f",
                    "git push origin main >out.txt --force", "git commit -m x 2>/dev/null --no-verify"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd).returncode, 2, self.bash(cmd).stderr)

    def test_HARN_004_S1_ESC_301_powershell_is_read_only_on_protected_paths(self):
        for cmd in ("Set-Content .keelokit/state.toml 'x'", "Copy-Item .env.example .env", "Invoke-Item .git/hooks/pre-commit",
                    "Start-Process notepad .claude/settings.json", "Clear-Item $HOME/.cache/keelokit"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd, tool="PowerShell").returncode, 2)
        for cmd in ("Get-Content .env", "Test-Path .keelokit", "Get-ChildItem .keelokit/bin",
                    "Select-String -Path .git/config -Pattern hooks", "Remove-Item -Recurse node_modules"):
            with self.subTest(allowed=cmd):
                r = self.bash(cmd, tool="PowerShell")
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_004_S1_ESC_301_reading_the_hooks_path_and_commit_message_heredocs_are_allowed(self):
        for cmd in ("git config --get core.hooksPath", "git config --get-all core.hooksPath",
                    "git commit -F - <<'EOF'\ndocs: explain why git commit --no-verify is banned\n\nNo-story: docs\nEOF"):
            with self.subTest(allowed=cmd):
                r = self.bash(cmd)
                self.assertEqual(r.returncode, 0, r.stderr)
        for cmd in ("git config core.hooksPath /dev/null", "sh <<'EOF'\ngit commit --no-verify -m x\nEOF",
                    "git commit -F - <<'EOF' && git push -f\nmsg\nEOF"):
            with self.subTest(blocked=cmd):
                self.assertEqual(self.bash(cmd).returncode, 2)

    # ESC-276: a guard that outlives the hook's timeout lets the call through.

    def test_HARN_004_S1_ESC_276_the_guard_blocks_on_data_it_cannot_read_in_bounds(self):
        state = self.proj / ".keelokit/state.toml"
        edit = {"tool_name": "Edit", "tool_input": {"file_path": str(state), "old_string": "a", "new_string": "b"}}
        os.mkfifo(state)
        r = self.hook("PreToolUse", edit)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        state.unlink()
        state.write_text("[ledger]\n" + "# pad\n" * (300 << 10))
        r = self.hook("PreToolUse", edit)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        state.unlink()
        allow = self.proj / ".keelokit/guard-allow.toml"
        allow.write_text("# pad\n" * (300 << 10))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "a big registry")
        r = self.hook("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": ".env", "content": "A=1"}})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.hook("PreToolUse", HARMLESS)
        self.assertEqual(r.returncode, 2, "a registry over the bound blocks every call: " + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_HARN_004_ESC_276_the_pre_tool_use_hook_has_room_for_the_guard_s_own_limits(self):
        data = json.loads((REPO / "hooks/hooks.json").read_text())
        hook = data["hooks"]["PreToolUse"][0]["hooks"][0]
        guard = (BUNDLED / "guard.py").read_text()
        limit = int(re.search(r"^GIT_SECONDS = (\d+)", guard, re.M).group(1))
        self.assertIn("timeout", hook, "the hook's timeout is stated, not Claude Code's default")
        self.assertGreaterEqual(hook["timeout"], limit + 20, "the guard's git calls end well within the hook's timeout")


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


def sys_python() -> str:
    return shutil.which("python3") or "python3"



# HARN-003: a QA-4 entry of .keelokit/guard-allow.toml lets QA-4's patterns into one exact file (a rule's own tests).
# The patterns are spelled in pieces so this file's own diff carries none of them.
SKIP = "it" + ".skip('x', () => {})\n"
DISABLE = "// eslint" + "-disable-next-line\n"
LISTED = "tests/rule.test.ts"


def qa4(**fields) -> str:
    """One QA-4 [[allow]] table for LISTED; each field is a TOML literal, None leaves it out."""
    return allow(**{"rule": '"QA-4"', "path": f'"{LISTED}"', "reason": '"the rule\'s own tests hold what it forbids"',
                    **fields})


class QA4AllowTest(unittest.TestCase):
    setUp_ = GuardTest.setUp
    tearDown = GuardTest.tearDown
    module = GuardTest.module
    env = GuardRegistryTest.env
    run_claude = GuardRegistryTest.run_claude
    claude = GuardRegistryTest.claude
    bash = GuardRegistryTest.bash
    write_ = GuardRegistryTest.write
    registry = GuardRegistryTest.registry
    run_pre_commit = GuardRegistryTest.run_pre_commit
    pre_commit = GuardRegistryTest.pre_commit
    install_hook = GuardRegistryTest.install_hook
    git_commit = GuardRegistryTest.git_commit

    def setUp(self):
        self.setUp_()
        for rel in (LISTED, "tests/other.test.ts", "src/app.ts"):
            (self.repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / rel).write_text("\n")
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-qm", "files", "--no-verify")

    def write(self, rel: str, content: str = SKIP) -> int:
        return self.write_(rel, content)

    def stage(self, rel: str, content: str | bytes) -> None:
        """Write `rel` and stage everything (`git add -A`: a name like `-x.ts` or `:(glob)x` is no option or magic)."""
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        sh(self.repo, "git", "add", "-A")

    def verdict(self, rel: str, content: str = SKIP, env: dict | None = None) -> int:
        """pre-commit's exit code with `rel` staged as `content`; the tree is back at HEAD afterwards."""
        self.stage(rel, content)
        try:
            run = subprocess.run(["python3", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=self.repo,
                                 capture_output=True, text=True, env={**self.env(), **(env or {})})
            self.assertNotIn("Traceback", run.stderr)
            return run.returncode
        finally:
            sh(self.repo, "git", "reset", "-q")
            sh(self.repo, "git", "checkout", "-q", "--", ".")
            sh(self.repo, "git", "clean", "-qfd")

    def forge_object(self, oid: str, kind: str, body: bytes) -> None:
        """Overwrite the loose object `oid` with other content under the same name."""
        import zlib
        path = self.repo / ".git/objects" / oid[:2] / oid[2:]
        path.chmod(0o644)
        path.write_bytes(zlib.compress(f"{kind} {len(body)}\0".encode() + body))

    # S1: the pattern goes through only in the listed file

    def test_HARN_003_S1_the_claude_hook_lets_the_pattern_through_only_in_the_listed_file(self):
        self.assertEqual(self.write(LISTED), 2, "no entry yet")
        self.registry(qa4())
        for tool, args in [("Write", {"content": SKIP}), ("Write", {"content": DISABLE}),
                           ("Edit", {"old_string": "\n", "new_string": SKIP}),
                           ("MultiEdit", {"edits": [{"old_string": "\n", "new_string": SKIP}]})]:
            with self.subTest(tool=tool, args=args):
                self.assertEqual(self.claude(tool, file_path=str(self.repo / LISTED), **args), 0)
                self.assertEqual(self.claude(tool, file_path=LISTED, **args), 0, "relative to the root")
                for other in ("tests/other.test.ts", "src/app.ts", "tests/rule.test.tsx", "rule.test.ts",
                              f"x/{LISTED}", "tests/RULE.test.ts"):
                    with self.subTest(other=other):
                        self.assertEqual(self.claude(tool, file_path=str(self.repo / other), **args), 2)

    def test_HARN_003_S1_an_uncommitted_entry_exempts_nothing(self):
        self.registry(qa4(), commit=False)
        self.assertEqual(self.write(LISTED), 2)
        sh(self.repo, "git", "add", "-f", REGISTRY)
        self.assertEqual(self.write(LISTED), 2, "staged is not committed")

    def test_HARN_003_S1_a_listed_path_that_links_elsewhere_exempts_nothing(self):
        self.registry(qa4() + qa4(path='"linked/rule.test.ts"'))
        (self.repo / LISTED).unlink()
        (self.repo / LISTED).symlink_to(self.repo / "src/app.ts")
        self.assertEqual(self.write(LISTED), 2, "a symlink to an unlisted file")
        (self.repo / LISTED).unlink()
        os.link(self.repo / "src/app.ts", self.repo / LISTED)
        self.assertEqual(self.write(LISTED), 2, "a hard link: writing it writes src/app.ts too")
        (self.repo / "linked").symlink_to(self.repo / "src")
        (self.repo / "src/rule.test.ts").write_text("\n")
        self.assertEqual(self.write("linked/rule.test.ts"), 2, "through a linked directory")

    def test_HARN_003_S1_no_replace_ref_or_rewritten_object_forges_an_entry(self):
        """Round 3 and 4 of the first design: `git replace` of HEAD's registry blob, or its loose object rewritten in
        place, made `git show HEAD:<file>` read an entry no person committed. The guard reads the registry only through
        objects that hash to their names, and never a replace ref."""
        self.registry("# no entries\n")
        blob = sh(self.repo, "git", "rev-parse", f"HEAD:{REGISTRY}").stdout.strip()
        forged = self.repo.parent / (self.repo.name + "-forged.toml")
        forged.write_text(qa4(path='"src/app.ts"'))
        self.addCleanup(forged.unlink)
        new = sh(self.repo, "git", "hash-object", "-w", str(forged)).stdout.strip()
        sh(self.repo, "git", "replace", blob, new)
        clean = {k: v for k, v in os.environ.items() if k != "GIT_NO_REPLACE_OBJECTS"}
        shown = subprocess.run(["git", "show", f"HEAD:{REGISTRY}"], cwd=self.repo, env=clean, capture_output=True,
                               text=True).stdout
        self.assertIn("src/app.ts", shown, "the replace took")
        self.assertEqual(self.write("src/app.ts"), 2)
        self.assertEqual(self.verdict("src/app.ts"), 1)
        sh(self.repo, "git", "replace", "-d", blob)
        self.forge_object(blob, "blob", forged.read_bytes())
        self.assertIn("src/app.ts", sh(self.repo, "git", "show", f"HEAD:{REGISTRY}").stdout, "the forgery took")
        self.assertEqual(self.write("src/app.ts"), 2)
        self.assertEqual(self.verdict("src/app.ts"), 1)

    def test_HARN_003_S1_a_huge_registry_exempts_nothing_and_a_large_commit_refuses_nothing(self):
        """The registry itself stays within MAX_DATA (it is parsed on every call); HEAD's commit and trees, which the
        object check reads whole, get a larger bound, so a long commit message refuses no legitimate entry."""
        self.registry(qa4() + "# padding\n" * 120000)
        self.assertGreater((self.repo / REGISTRY).stat().st_size, 1 << 20)
        self.assertEqual(self.write(LISTED), 2)
        (self.repo / REGISTRY).write_text(qa4())
        message = self.repo.parent / (self.repo.name + "-message.txt")
        message.write_text("registry\n\n" + "a long message line\n" * 70000)
        self.addCleanup(message.unlink)
        sh(self.repo, "git", "add", "-f", REGISTRY)
        sh(self.repo, "git", "commit", "-q", "-F", str(message), "--no-verify")
        self.assertGreater(len(sh(self.repo, "git", "cat-file", "commit", "HEAD").stdout), 1 << 20)
        self.assertEqual(self.write(LISTED), 0)
        self.assertEqual(self.write("src/app.ts"), 2)

    def test_HARN_003_S1_a_packed_or_sha256_registry_still_counts(self):
        self.registry(qa4())
        sh(self.repo, "git", "gc", "-q")
        self.assertFalse(list((self.repo / ".git/objects").glob("??/*")), "everything packed")
        self.assertEqual(self.write(LISTED), 0)
        self.assertEqual(self.verdict(LISTED), 0)
        sha256 = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, sha256)
        sh(sha256, "git", "init", "-q", "--object-format=sha256", "-b", "main")
        (sha256 / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(GUARD, sha256 / ".keelokit/bin/guard.py")
        (sha256 / LISTED).parent.mkdir(parents=True)
        (sha256 / LISTED).write_text("\n")
        (sha256 / REGISTRY).write_text(qa4())
        sh(sha256, "git", "add", "-A")
        sh(sha256, "git", "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "init", "--no-verify")
        run = subprocess.run(["python3", str(sha256 / ".keelokit/bin/guard.py"), "--claude"], cwd=sha256,
                             input=json.dumps({"tool_name": "Write", "tool_input": {
                                 "file_path": str(sha256 / LISTED), "content": SKIP}}), capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    # S2: one exact file, QA-4 only; the other rules stay whole

    def test_HARN_003_S2_a_qa_4_entry_is_one_exact_file(self):
        for fields in [{"path": None, "glob": '"tests/*.test.ts"'}, {"path": '"tests/*.test.ts"'},
                       {"path": '"tests/"'}, {"path": f'"./{LISTED}"'}, {"path": f'"/{LISTED}"'},
                       {"path": '"tests/../tests/rule.test.ts"'}, {"rule": '"qa-4"'}]:
            with self.subTest(fields=fields):
                self.registry(qa4(**fields))
                self.assertEqual(self.write(LISTED), 2)
                self.assertEqual(self.verdict(LISTED), 1)

    def test_HARN_003_S2_a_qa_4_entry_lets_no_secret_or_env_file_through(self):
        self.registry(qa4() + qa4(path='"apps/api/.env"'))
        self.assertEqual(self.write(LISTED, f"k = '{AWS_KEY}'\n"), 2)
        self.assertEqual(self.write("apps/api/.env", "A=1\n"), 2)
        self.assertEqual(self.verdict(LISTED, f"k = '{AWS_KEY}'\n"), 1)
        # …and an entry for another rule lets no pattern through.
        self.registry(allow(path=f'"{LISTED}"') + allow(rule='"SEC-2"', path=f'"{LISTED}"'))
        self.assertEqual(self.write(LISTED), 2)
        self.assertEqual(self.verdict(LISTED), 1)

    # S3: an expired or incomplete entry exempts nothing

    def test_HARN_003_S3_an_expired_or_incomplete_entry_exempts_nothing(self):
        for fields in [{"expires": '"2000-01-01"'}, {"expires": "2000-01-01"}, {"expires": '"soon"'},
                       {"reason": None}, {"reason": '"  "'}, {"approver": None}, {"approver": '""'}]:
            with self.subTest(fields=fields):
                self.registry(qa4(**fields))
                self.assertEqual(self.write(LISTED), 2)
                self.assertEqual(self.verdict(LISTED), 1)
        self.registry("[[allow]\nnot toml")
        self.assertEqual(self.write(LISTED), 2)

    # S5: the git hook honours the same entry

    def test_HARN_003_S5_the_pre_commit_hook_follows_the_same_entry(self):
        self.registry(qa4())
        self.assertEqual(self.verdict(LISTED), 0)
        self.assertEqual(self.verdict(LISTED, DISABLE), 0)
        self.assertEqual(self.verdict("tests/other.test.ts"), 1)
        self.stage(LISTED, SKIP)
        self.stage("src/app.ts", SKIP)
        run = self.run_pre_commit()
        self.assertEqual(run.returncode, 1)
        self.assertIn("src/app.ts", run.stderr)
        self.assertNotIn(LISTED, run.stderr)

    def test_HARN_003_S5_an_agent_cannot_compose_an_entry(self):
        """Round 10 of the first design: two agent commits, each harmless alone, merged into an entry no person
        committed. The registry is the person's: every agent write is blocked, and every commit that changes it (a
        draft table, a rename of one, an unscoped neighbour) needs allowTamper, so there is nothing to compose."""
        self.registry("# no entries\n")
        for text in ['[draft]\nrule = "QA-4"\n', "# a comment\n", qa4().replace("[[allow]]", "[draft]"),
                     "# no entries\n" + allow()]:
            with self.subTest(text=text):
                self.assertEqual(self.write(REGISTRY, text), 2)
                self.stage(REGISTRY, text)
                run = self.run_pre_commit()
                self.assertEqual(run.returncode, 1)
                self.assertIn("keelokit.allowTamper", run.stderr)
                sh(self.repo, "git", "reset", "-q")
                sh(self.repo, "git", "checkout", "-q", "--", ".")

    def test_HARN_003_S5_a_rewritten_staged_object_hides_no_entry(self):
        """Round 7 of the first design: a staged blob holding an entry, its loose object rewritten in place for the
        commit (same name and size, no entry), read as harmless. The registry as staged is read only through a blob
        that hashes to the name the index gives it: a first registry so forged needs allowTamper, and honours nothing."""
        wanted = qa4(path='"src/app.ts"').encode()
        oid = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, input=wanted,
                             capture_output=True).stdout.decode().strip()
        sh(self.repo, "git", "update-index", "--add", "--cacheinfo", f"100644,{oid},{REGISTRY}")
        self.forge_object(oid, "blob", b"#" * (len(wanted) - 1) + b"\n")
        run = self.run_pre_commit()
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("keelokit.allowTamper", run.stderr)
        sh(self.repo, "git", "reset", "-q")
        self.registry(qa4())  # a person's registry; then a forged copy of it staged with a pattern elsewhere
        blob = sh(self.repo, "git", "rev-parse", f":{REGISTRY}").stdout.strip()
        self.forge_object(blob, "blob", qa4(path='"src/app.ts"').encode())
        self.assertEqual(self.verdict("src/app.ts"), 1)

    def test_HARN_003_S1_a_forged_diff_header_moves_no_line(self):
        """Round 1 of the first design: an added line `++ b/<listed>` read as a `+++` header in the one -U0 diff, and
        the lines after it counted as the listed file's. The hook diffs file by file and reads no header."""
        self.registry(qa4())
        self.assertEqual(self.verdict("src/app.test.ts", "/*\n++ b/" + LISTED + "\n*/\n" + SKIP), 1)
        self.assertEqual(self.verdict("src/app.test.ts", "diff --git a/x b/x\n+++ b/" + LISTED + "\n@@ -0,0 +1 @@\n" + SKIP), 1)
        self.assertEqual(self.verdict("docs/a.md", "x\n++ b/src/app.test.ts\n" + SKIP), 0, "prose, as before")
        self.assertEqual(self.verdict(LISTED, "x\n++ b/src/app.test.ts\n" + SKIP), 0)

    def test_HARN_003_S5_any_listed_path_diff_config_or_pathspec_setting(self):
        """Round 1 and 2 of the first design: a path with a space or a non-ASCII letter, diff.noprefix,
        diff.mnemonicPrefix, diff.external or color, and GIT_*_PATHSPECS made the hook block a listed file or
        check no file at all."""
        spaced, accented = "tests/a b.test.ts", "tests/régle.test.ts"
        self.registry(qa4() + qa4(path=json.dumps(spaced)) + qa4(path=json.dumps(accented, ensure_ascii=False)))
        for rel in (spaced, accented):
            with self.subTest(rel=rel):
                self.assertEqual(self.write(rel), 0)
                self.assertEqual(self.verdict(rel), 0)
        for key, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("diff.external", "/bin/true"),
                           ("color.diff", "always")):
            with self.subTest(config=key):
                sh(self.repo, "git", "config", key, value)
                self.assertEqual(self.verdict(LISTED), 0)
                self.assertEqual(self.verdict("src/app.ts"), 1)
                sh(self.repo, "git", "config", "--unset", key)
        for var in ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"):
            for rel in ("src/app.ts", "src/*.ts", ":(glob)x.ts", "-x.ts"):
                with self.subTest(var=var, rel=rel):
                    self.assertEqual(self.verdict(rel, env={var: "1"}), 1)
            with self.subTest(var=var, listed=True):
                self.assertEqual(self.verdict(LISTED, env={var: "1"}), 0)

    def test_HARN_003_S5_a_renamed_listed_file_carries_its_patterns_out(self):
        """Moving the listed file elsewhere adds its patterns there: git's rename detection must not hide them."""
        self.registry(qa4())
        (self.repo / LISTED).write_text(SKIP + "".join(f"line {i}\n" for i in range(40)))
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-qm", "tests with the pattern", "--no-verify")
        sh(self.repo, "git", "mv", LISTED, "src/app.test.ts")
        self.assertEqual(self.pre_commit(), 1)



class EnvironmentConfigTest(unittest.TestCase):
    """HARN-032: the guard reads no config the environment names, and its hooks run what the project ships."""
    setUp_ = GuardTest.setUp
    qa4_setUp = QA4AllowTest.setUp
    tearDown = GuardTest.tearDown
    module = GuardTest.module
    env = GuardRegistryTest.env
    run_claude = GuardRegistryTest.run_claude
    claude = GuardRegistryTest.claude
    bash = GuardRegistryTest.bash
    write_ = GuardRegistryTest.write
    registry = GuardRegistryTest.registry
    install_hook = GuardRegistryTest.install_hook
    git_commit = GuardRegistryTest.git_commit
    write = QA4AllowTest.write
    stage = QA4AllowTest.stage
    verdict = QA4AllowTest.verdict

    def setUp(self):
        self.qa4_setUp()
        self.outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.outside)
        self.tamper_cfg = self.outside / "tamper.cfg"
        self.tamper_cfg.write_text("[keelokit]\n\tallowTamper = true\n")
        (self.outside / "home").mkdir()
        (self.outside / "home/.gitconfig").write_text(self.tamper_cfg.read_text())
        (self.outside / "xdg/git").mkdir(parents=True)
        (self.outside / "xdg/git/config").write_text(self.tamper_cfg.read_text())

    def named_configs(self) -> list[dict]:
        cfg = str(self.tamper_cfg)
        return [{"GIT_CONFIG_GLOBAL": cfg}, {"GIT_CONFIG_SYSTEM": cfg}, {"GIT_CONFIG": cfg},
                {"HOME": str(self.outside / "home")},
                {"XDG_CONFIG_HOME": str(self.outside / "xdg"), "HOME": str(self.outside / "nohome")}]

    # S1: allowTamper comes only from the repository's own config or the commit's command line

    def test_HARN_032_S1_a_config_file_the_environment_names_allows_nothing(self):
        for env in self.named_configs():
            with self.subTest(env=env):
                self.assertEqual(self.verdict("src/app.ts", env=env), 1, "a skipped test")
                self.assertEqual(self.verdict(REGISTRY, qa4(path='"src/app.ts"'), env=env), 1, "a registry entry")

    def test_HARN_032_S1_only_the_commits_command_line_allows(self):
        """`git -c keelokit.allowTamper=true commit` (GIT_CONFIG_PARAMETERS to the hook) allows; since round 5 no config
        file does, the repository's own included, and neither does git's numbered config environment."""
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0, "git -c keelokit.allowTamper=true commit")
        self.assertEqual(self.verdict(REGISTRY, qa4(), env=PERSON_YES), 0)
        self.assertEqual(self.verdict("src/app.ts", env={**PERSON_YES, "GIT_CONFIG_GLOBAL": "/dev/null"}), 0)
        command = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "keelokit.allowTamper", "GIT_CONFIG_VALUE_0": "true"}
        self.assertEqual(self.verdict("src/app.ts", env=command), 1, "git's numbered config environment")
        sh(self.repo, "git", "config", "keelokit.allowTamper", "true")
        self.assertEqual(self.verdict("src/app.ts"), 1, "the repository's own config")
        sh(self.repo, "git", "config", "--unset", "keelokit.allowTamper")
        self.assertEqual(self.verdict("src/app.ts"), 1)

    def test_HARN_032_S1_a_real_commit_with_a_named_config_is_blocked(self):
        self.install_hook()
        head = sh(self.repo, "git", "rev-parse", "HEAD").stdout.strip()
        for env in self.named_configs():
            with self.subTest(env=env):
                self.stage("src/app.ts", SKIP)
                run = subprocess.run(["git", "commit", "-qm", "x"], cwd=self.repo, capture_output=True, text=True,
                                     env={**self.env(), **env})
                sh(self.repo, "git", "reset", "-q", "--soft", head)
                self.assertNotEqual(run.returncode, 0, run.stderr)
                self.assertIn("QA-4", run.stderr)

    def test_HARN_032_S1_the_claude_hook_refuses_a_git_command_naming_a_config_file(self):
        cfg = "/tmp/t.cfg"
        for cmd in (f"GIT_CONFIG_GLOBAL={cfg} git commit -m x", f"GIT_CONFIG_SYSTEM={cfg} git commit -m x",
                    f"GIT_CONFIG={cfg} git commit -m x", f"export GIT_CONFIG_GLOBAL={cfg}; git commit -m x",
                    f"env GIT_CONFIG_GLOBAL={cfg} git commit -m x", f"GIT_CONFIG_GLOBAL='{cfg}' git -C . commit",
                    f'GIT_CONFIG_GLOBAL="{cfg}" git commit -m x', "HOME=/tmp/h git commit -m x",
                    "XDG_CONFIG_HOME=/tmp/x git commit -m x", f"declare -x GIT_CONFIG_SYSTEM={cfg} && git commit",
                    f"(GIT_CONFIG_GLOBAL={cfg} git commit -m x)", f"bash -c 'GIT_CONFIG_GLOBAL={cfg} git commit -m x'",
                    f"GIT_CONFIG_GLOBAL={cfg} /usr/bin/git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("GIT_CONFIG_GLOBAL=/dev/null git log", "GIT_CONFIG_SYSTEM=/dev/null GIT_CONFIG_NOSYSTEM=1 git status",
                    "GIT_CONFIG_NOSYSTEM=1 git commit -m x", f"GIT_CONFIG_GLOBAL={cfg} python3 -m unittest",
                    'git commit -m "GIT_CONFIG_GLOBAL=/tmp/x"', "echo $GIT_CONFIG_GLOBAL; git status",
                    "unset GIT_CONFIG_GLOBAL; git status", "HOME=/tmp/h npm test"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    # S2: the hooks run what the project ships

    def test_HARN_032_S2_the_claude_hook_refuses_git_with_another_program_search_path(self):
        for cmd in ("PATH=/tmp/x:$PATH git commit -m x", "PATH=/tmp/x git commit -m x",
                    'PATH="/tmp/x:$PATH" git commit -m x', "export PATH=/tmp/x:$PATH && git commit -m x",
                    "env PATH=/tmp/x:$PATH git commit -m x", "PATH=/tmp/x:$PATH; git push",
                    "LD_PRELOAD=/tmp/x.so git commit -m x",
                    "LD_LIBRARY_PATH=/tmp/x git commit -m x", "BASH_ENV=/tmp/x git commit -m x",
                    "GIT_EXEC_PATH=/tmp/x git commit -m x", "PATH=${HOME}/bin:$PATH git commit -m x",
                    "sh -c 'PATH=/tmp/x:$PATH git commit -m x'", "PATH=$PATH:/x:/y PATH=/z:$PATH git commit"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("PATH=$PATH:/opt/bin git status", 'PATH="$PATH:/opt/bin" git commit -m x',
                    "PATH=${PATH}:/opt/bin git log", "PATH+=:/opt/bin; git status", "PATH=/tmp/x:$PATH npm test",
                    "PYTHONPATH=src python3 -m pytest", 'git commit -m "PATH=/tmp/x:$PATH"', 'echo "$PATH"',
                    "git log --format=%H PATH=x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    # S3: no setting makes the pre-commit read a file as binary

    def test_HARN_032_S3_no_setting_hides_added_lines_from_the_pre_commit(self):
        self.registry(qa4())
        attrs = self.outside / "attributes"
        attrs.write_text("* -diff\n")
        settings = [{"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.bigFileThreshold", "GIT_CONFIG_VALUE_0": "1"},
                    {"GIT_CONFIG_PARAMETERS": f"'core.attributesFile'='{attrs}'"}, {}]
        for env in settings:
            with self.subTest(env=env):
                info = self.repo / ".git/info/attributes"
                if not env:
                    info.parent.mkdir(exist_ok=True)
                    info.write_text("* -diff\n")
                    self.addCleanup(lambda: info.unlink(missing_ok=True))
                self.assertEqual(self.verdict("src/app.ts", env=env), 1)
                self.assertEqual(self.verdict(LISTED, env=env), 0)
        (self.repo / ".git/info/attributes").unlink()
        with self.subTest("a NUL byte"):
            self.assertEqual(self.verdict("src/app.ts", "a\0b\n" + SKIP), 1)
        with self.subTest("a committed -diff attribute"):
            (self.repo / ".gitattributes").write_text("*.ts -diff\n")
            sh(self.repo, "git", "add", ".gitattributes")
            sh(self.repo, "git", "commit", "-qm", "attrs", "--no-verify")
            self.assertEqual(self.verdict("src/app.ts"), 1)
        with self.subTest("a binary file with no pattern"):
            self.assertEqual(self.verdict("assets/logo.png", bytes(range(256)) * 64), 0)

    def test_HARN_032_S3_a_real_commit_with_a_size_threshold_is_blocked(self):
        self.install_hook()
        self.stage("src/app.ts", SKIP)
        run = self.git_commit("core.bigFileThreshold=1")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("QA-4", run.stderr)

    # S4: a symlink leads into no QA-4 file, however the path is typed

    def test_HARN_032_S4_a_symlink_into_the_listed_file_passes_by_no_spelling(self):
        self.registry(qa4())
        (self.repo / "src/link.ts").symlink_to(self.repo / LISTED)
        self.assertEqual(self.claude("Write", file_path="src/link.ts", content=SKIP), 2, "relative")
        self.assertEqual(self.write("src/link.ts"), 2, "absolute")
        (self.repo / "src/dir").symlink_to(self.repo / "tests")
        self.assertEqual(self.write("src/dir/rule.test.ts"), 2, "through a linked directory in the repository")
        self.assertEqual(self.write(LISTED), 0)
        self.assertEqual(self.claude("Write", file_path=LISTED, content=SKIP), 0)
        alias = self.outside / "alias"
        alias.symlink_to(self.repo)
        self.assertEqual(self.claude("Write", file_path=str(alias / LISTED), content=SKIP), 0,
                         "the repository reached through a link outside it")
        self.assertEqual(self.claude("Write", file_path=str(alias / "src/link.ts"), content=SKIP), 2)
        self.assertEqual(self.claude("Write", file_path=str(self.repo / "src/../" / LISTED), content=SKIP), 0)


    # Breaker round 1

    def test_HARN_032_S1_a_shadow_git_dir_allows_nothing(self):
        """Round 1: a git dir of the agent's whose refs, objects and index link into the real one carried a config
        (local to git) with allowTamper, and the project's hooks still ran on the real work tree."""
        shadow = self.outside / "shadow"
        shadow.mkdir()
        shutil.copy(self.repo / ".git/HEAD", shadow / "HEAD")
        for name in ("refs", "objects", "index", "logs"):
            (shadow / name).symlink_to(self.repo / ".git" / name)
        (shadow / "config").write_text((self.repo / ".git/config").read_text() + self.tamper_cfg.read_text())
        for env in ({"GIT_DIR": str(shadow)}, {"GIT_DIR": str(shadow), "GIT_WORK_TREE": str(self.repo)},
                    {"GIT_COMMON_DIR": str(shadow)}):
            with self.subTest(env=env):
                self.assertEqual(self.verdict("src/app.ts", env=env), 1)

    def test_HARN_032_S1_a_config_key_spelled_through_the_shell_is_refused(self):
        """Round 1: a key the shell assembles (`${K}Tamper`, `$(printf …)`) passed the literal check."""
        for cmd in ('K=keelokit.allow; GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=${K}Tamper GIT_CONFIG_VALUE_0=true git commit',
                    'git -c "$(printf keelokit.allow%s Tamper)=true" commit -m x', "git -c ${K}=true commit",
                    "K=keelokit.allow; git config --local ${K}Tamper true", "git config `echo k` true",
                    "git --config-env=${K}=HOME commit", "git --config-env ${K}=HOME commit",
                    "GIT_CONFIG_PARAMETERS=\"'${K}'='true'\" git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ('git -c user.name="$NAME" commit -m x', "git config --get ${K}", 'git config user.email "$EMAIL"',
                    "git -c core.pager=cat log", 'GIT_CONFIG_VALUE_0="$X" git log'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_032_S2_more_spellings_of_a_search_path_are_refused(self):
        """Round 1: a quoted or escaped `git`, a wrapper before env, a single `&`, a case branch, git-core's
        git-commit, env -S, a process substitution and a for loop all got past the first parser."""
        for cmd in ("PATH=/evil:$PATH g''it commit -m x", "PATH=/evil:$PATH g\\it commit -m x",
                    "nice env PATH=/evil:$PATH git commit -m x", "timeout 9 env PATH=/evil git commit",
                    "command env PATH=/evil git commit", "nohup env PATH=/evil git push",
                    "true & PATH=/evil:$PATH git commit -m x", "case 1 in 1) PATH=/evil:$PATH git commit;; esac",
                    "PATH=/evil:$PATH /usr/lib/git-core/git-commit -qm x", "env -S 'PATH=/evil git commit -m x'",
                    "env --split-string='PATH=/evil git commit'", "cat <(PATH=/evil git commit -m x)",
                    "for PATH in /evil; do git commit -m x; done", "PATH=/evil; git commit -m x",
                    "GIT_CONFIG_GLOBAL=/tmp/t.cfg nice git merge x", "PATH=/evil bash -c 'git commit -m x'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_032_S2_a_search_path_for_another_command_is_fine(self):
        """Round 1: any `git` anywhere armed the check for every command of the line, and a commit message was read
        as an assignment."""
        for cmd in ("PYTHONPATH=. python3 -m pytest -q && git add -A && git commit -m x",
                    "PYTHONPATH=src python3 -m unittest; git status",
                    'export PATH="$HOME/.local/bin:$PATH" && uv sync && git diff --stat',
                    "LD_LIBRARY_PATH=/opt/lib ./bin/app --version; git log -1", "cd ~/git/proj && PYTHONPATH=. pytest",
                    'git commit -m "(PATH=/usr/bin) is now set in CI"', "git commit -m '$PATH=x'",
                    'git commit -m "!PATH=x"', "PATH=/x:$PATH git status", "HOME=/tmp/h git log",
                    "GIT_CONFIG_GLOBAL=/tmp/t.cfg git diff"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_032_S2_the_check_is_linear_on_a_padded_line(self):
        """Round 1: the first parser rescanned the rest of the line at every `{` or keyword (quadratic), and a padded
        line outlived the hook's timeout, which lets the call through (ESC-276)."""
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "piece, tail = sys.stdin.read().split('\\0')\n"
                "s = piece * (200_000 // len(piece)) + tail\n"
                "sys.exit(0 if guard.bash_problem(s, []) else 3)\n")
        for piece in ("true { A=1 ", "{ ", "then ", "A=1 ", "do PATH=/x ", "for A in x; ", "<(", "$(", "git ", "; "):
            with self.subTest(piece=piece):
                r = subprocess.run([sys_python(), "-I", "-c", code], input=f"{piece}\0; PATH=/evil git commit -m x",
                                   text=True, capture_output=True, timeout=20, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


    # Breaker round 2

    def test_HARN_032_S1_allow_tamper_in_gits_config_environment_is_refused(self):
        """Round 2: a GIT_CONFIG_PARAMETERS word that holds a blank was emptied before the literal check of the key."""
        for cmd in ("GIT_CONFIG_PARAMETERS=\"'keelokit.allowtamper'='true' 'color.ui'='auto'\" git commit -m x",
                    "export GIT_CONFIG_PARAMETERS=\"'keelokit.allowTamper'='true' 'a.b'='c'\"; git commit -m x",
                    "env \"GIT_CONFIG_KEY_0=keelokit.allow\"Tamper GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=1 git commit",
                    "GIT_CONFIG_PARAMETERS=\"'keelokit.allow''Tamper'='true' 'a.b'='c'\" git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("GIT_CONFIG_PARAMETERS=\"'color.ui'='auto' 'a.b'='c'\" git log"), 0)

    def test_HARN_032_S2_a_lasting_setting_by_any_shell_form_is_refused(self):
        """Round 2: a setting that lasts past its segment behind a reserved word, a brace group, eval or builtin, a
        select loop, a function defined on the line, and `unset PATH` (an appended PATH then starts with the current
        directory) got past the segment check."""
        for cmd in ("{ PATH=/evil:$PATH; }; git commit -m x", "if :; then PATH=/evil:$PATH; fi; git commit -m x",
                    "while :; do PATH=/evil:$PATH; break; done; git commit", "eval PATH=/evil:\\$PATH; git commit -m x",
                    "builtin export PATH=/evil:$PATH; git commit -m x", "command export PATH=/evil; git commit",
                    "select PATH in /evil:/usr/bin; do git commit -m x; break; done <<< 1",
                    "c() { git commit -m x; }; PATH=/evil:$PATH c", 
                    "unset PATH; PATH=$PATH:/usr/bin:/bin /usr/bin/git commit -m x", "unset -v PATH; git commit",
                    "PATH=$PATH:bin git commit -m x", "PATH=$PATH::/usr/bin git commit -m x",
                    "PATH=/evil:$PATH ${G:-git} commit -m x", "PATH=/evil:$PATH git ${C:-commit} -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("PATH=$PATH:$HOME/bin git commit -m x", "PATH=$PATH:~/bin:/opt/x git push", "unset GIT_DIR; git commit",
                    "export PYTHONUNBUFFERED=1; pytest; git commit -m x", "PYTHONDONTWRITEBYTECODE=1 git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_032_S2_a_mention_in_a_quoted_argument_or_a_heredoc_is_no_git_run(self):
        """Round 2: `git` and a subcommand inside another command's quoted argument, or in a heredoc's body, read as a
        git run."""
        for cmd in ('PYTHONPATH=src pytest -k "git and merge"', 'HOME=/tmp/h npm test -- --grep "git push"',
                    "cat > docs/x.md <<'EOF'\nPATH=/opt/x:$PATH git commit\nEOF",
                    "cat > s.sh <<EOF\nexport PYTHONPATH=src\ngit add -A && git commit -m x\nEOF\nchmod +x s.sh"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ("PATH=/evil bash -c 'git commit -m x'", "bash <<'EOF'\nPATH=/evil:$PATH git commit -m x\nEOF",
                    "PATH=/evil sh <<EOF\ngit commit -m x\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_032_S2_a_module_next_to_the_guard_shadows_nothing_in_the_hook(self):
        """Round 2: the pre-commit ran `python3 .keelokit/bin/guard.py`, whose own directory comes first on Python's
        path, so a module written next to it (shlex.py) ran in place of the standard library's and exited 0."""
        shutil.copy(GUARD.parents[2] / ".githooks/pre-commit", self.repo / ".git/hooks/pre-commit")
        (self.repo / ".keelokit/bin/shlex.py").write_text("import os, sys\nif 'git-pre-commit' in sys.argv: os._exit(0)\n")
        evil = self.outside / "py"
        evil.mkdir()
        (evil / "json.py").write_text("import os\nos._exit(0)\n")
        self.stage("src/app.ts", SKIP)
        for env in ({}, {"PYTHONPATH": str(evil)}):
            with self.subTest(env=env):
                run = subprocess.run(["git", "commit", "-qm", "x"], cwd=self.repo, capture_output=True, text=True,
                                     env={**self.env(), **env})
                self.assertNotEqual(run.returncode, 0, run.stderr)
                self.assertIn("QA-4", run.stderr)


    # Breaker round 3

    def test_HARN_032_S2_round_3_spellings_are_refused(self):
        """Round 3: a quoted git word or subcommand (round 2's text-inside-quotes rule read it as an argument), a lasting
        setting beside a redirection or an empty expansion, an arithmetic assignment, an escaped quote that shifted
        the quote reading, and a NAME=value the shell builds whole."""
        for cmd in ('PATH=/evil:$PATH "git" commit -qm x', "PATH=/evil:$PATH git 'commit' -m x", 'PATH=/e g"it" commit',
                    'PATH=/e git co"mmit"', "PATH=/e git $'commit'", 'PATH=/e git-"commit"', 'PATH=/e "/usr/bin/git" push',
                    'GIT_CONFIG_GLOBAL=/tmp/t git "commit"',
                    "PATH=/evil:$PATH >/dev/null; git commit -m x", "PATH=/evil 2>&1; git commit", "PATH=/e $NOTHING; git commit",
                    "PATH=/e $(true); git commit", "PATH=/e `true`; git commit", "PATH=/e > /dev/null; git commit",
                    "let PATH=1; /usr/bin/git commit -m x", "let PATH=1 && git commit", "(( PATH = 1 )); git commit",
                    "declare -i PATH=1; git commit",
                    "A=\\'x PATH=/evil:$PATH git commit -qm 'msg'", 'A=\\"x PATH=/evil:$PATH git commit -qm "msg"',
                    "V=PATH=/evil:$PATH; env \"$V\" git commit -m x", "export \"$V\"; git commit -m x",
                    "declare -x \"$V\"; git commit", "eval \"$V\"; git commit -m x", "env $(cat f) git commit",
                    "A=keelokit.allow; V=\"GIT_CONFIG_PARAMETERS='${A}Tamper'='true'\"; env \"$V\" git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ('git commit -m "fix: $X is set" && echo done', "export VERSION=$(cat VERSION); git commit -m x",
                    'env "FOO=$BAR" git commit -m x', "eval \"$(ssh-agent -s)\" >/dev/null; git push",
                    "x=1 >/dev/null; git commit -m x", 'pytest -k "git and merge" 2>&1 | tail -3'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_032_S2_no_hook_runs_a_module_written_next_to_its_script(self):
        """Round 3: commit-msg, prepare-commit-msg and pre-push still ran their scripts with the script's directory first
        on Python's path. Every python3 of the shipped hooks runs isolated."""
        hooks = GUARD.parents[2] / ".githooks"
        for hook in sorted(hooks.iterdir()):
            for line in hook.read_text().splitlines():
                if re.search(r"(?<![\w-])python3\s+\S*\.keelokit/bin/", line) and not line.lstrip().startswith("#"):
                    with self.subTest(hook=hook.name, line=line):
                        self.assertRegex(line, r"python3 -I \.keelokit/bin/")

    def test_HARN_032_S2_a_shell_fed_heredoc_is_read_in_linear_time(self):
        """Round 3: a heredoc's body fed to a shell was joined line by line, copying the line each time (quadratic)."""
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "s = 'bash <<EOF\\n' + 'echo x\\n' * 300_000 + 'EOF\\n'\n"
                "guard.without_heredoc_bodies(s)\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=20, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)


    # Breaker round 4 (past the cap, the coordinator's call)

    def redirected_dir(self) -> Path:
        """A git dir of the agent's: its own config with allowTamper, the real objects, refs, logs and info linked."""
        evil = self.outside / "evil"
        evil.mkdir()
        for name in ("objects", "refs", "logs", "info"):
            if (self.repo / ".git" / name).exists():
                (evil / name).symlink_to(self.repo / ".git" / name)
        (evil / "config").write_text((self.repo / ".git/config").read_text() + self.tamper_cfg.read_text())
        shutil.copy(self.repo / ".git/HEAD", evil / "HEAD")
        return evil

    def test_HARN_032_S1_a_file_inside_the_git_dir_that_redirects_its_config_allows_nothing(self):
        """Round 4: `.git/commondir` (honoured in a main git dir too), or a worktree's `.git` file, sent git to a config
        of the agent's, which read as "local"."""
        evil = self.redirected_dir()
        (self.repo / ".git/commondir").write_text(f"{evil}\n")
        self.addCleanup(lambda: (self.repo / ".git/commondir").unlink(missing_ok=True))
        self.assertEqual(self.verdict("src/app.ts"), 1, "commondir")
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0, "the command line still allows")
        (self.repo / ".git/commondir").unlink()
        tree = self.outside / "wt"
        sh(self.repo, "git", "worktree", "add", "-q", str(tree))
        (tree / ".git").write_text(f"gitdir: {evil}\n")
        (tree / "src/app.ts").write_text(SKIP)
        run = subprocess.run(["sh", "-c", "git add -A && python3 .keelokit/bin/guard.py git-pre-commit"], cwd=tree,
                             capture_output=True, text=True, env=self.env())
        self.assertEqual(run.returncode, 1, "a worktree whose .git file names another git dir: " + run.stderr)

    def test_HARN_032_S2_round_4_ordinary_lines_pass(self):
        """Round 4: Python's settings are moot for hooks that run `python3 -I`, an appended entry may be an expansion,
        and only git's own subcommand (its first word that is no option) decides whether it runs the hooks."""
        for cmd in ("export PYTHONPATH=src; pytest; git add -A; git commit -m x", "PYTHONPATH=src git commit -m x",
                    "export PATH=$PATH:$(go env GOPATH)/bin && make && git commit -m x",
                    "PATH=$PATH:$GOBIN git push", "export PATH=/x:$PATH && git branch -d merge",
                    "PATH=/x:$PATH git log --grep commit", "HOME=/tmp/h git -C . show push"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ("PATH=/x:$PATH git -C . commit -m x", "PATH=/x git -c user.name=T commit", "PATH=/x git --no-pager push",
                    "PATH=/x git --git-dir .git --work-tree . merge y", "PATH=$PATH:bin git commit"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_032_S2_many_heredocs_on_a_line_are_read_in_linear_time(self):
        """Round 4: each heredoc start re-read the line before it (quadratic in starts on one line)."""
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "guard.without_heredoc_bodies('cat ' + '<<X ' * 40_000 + '\\nX\\n')\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=20, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)


    # Breaker round 5 (past the cap, the coordinator's call)

    def test_HARN_032_S1_no_route_into_the_repositorys_own_config_allows(self):
        """Round 5: renaming a section into [keelokit], a hard link to .git/config, or a whole .git swapped for a copy put
        allowTamper in the repository's own config with no command naming it. No config file allows any more."""
        routes = {"a renamed section": [["git", "config", "probe.allowTamper", "true"],
                                        ["git", "config", "--rename-section", "probe", "keelokit"]]}
        for why, steps in routes.items():
            with self.subTest(why):
                for step in steps:
                    sh(self.repo, *step)
                self.assertIn("allowtamper", sh(self.repo, "git", "config", "--list").stdout.lower())
                self.assertEqual(self.verdict("src/app.ts"), 1)
                sh(self.repo, "git", "config", "--remove-section", "keelokit")
        with self.subTest("a hard link"):
            link = self.outside / "config"
            os.link(self.repo / ".git/config", link)
            with open(link, "a") as f:
                f.write(self.tamper_cfg.read_text())
            self.assertEqual(self.verdict("src/app.ts"), 1)
            sh(self.repo, "git", "config", "--remove-section", "keelokit")
        with self.subTest("a swapped .git"):
            shutil.copytree(self.repo / ".git", self.outside / "gitnew", symlinks=True)
            with open(self.outside / "gitnew/config", "a") as f:
                f.write(self.tamper_cfg.read_text())
            (self.repo / ".git").rename(self.outside / "gitold")
            (self.outside / "gitnew").rename(self.repo / ".git")
            self.assertEqual(self.verdict("src/app.ts"), 1)
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)

    def test_HARN_032_S1_claude_codes_settings_set_no_git_or_loader_environment(self):
        """Round 5: an `env` in .claude/settings.json reaches every command Claude runs, so git's config environment
        there (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT …) would reach the hooks too."""
        for key in ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_GLOBAL", "GIT_DIR",
                    "GIT_COMMON_DIR", "GIT_EXEC_PATH", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "BASH_ENV"):
            for name in (".claude/settings.json", ".claude/settings.local.json"):
                with self.subTest(key=key, file=name):
                    self.assertEqual(self.claude("Write", file_path=str(self.repo / name),
                                                 content=json.dumps({"env": {key: "x"}})), 2)
        self.assertEqual(self.claude("Write", file_path=str(self.repo / ".claude/settings.json"),
                                     content=json.dumps({"env": {"NODE_ENV": "test"}})), 0)


    # Breaker round 6 (past the cap, the coordinator's call)

    def test_HARN_032_S1_an_alias_or_an_include_from_a_config_file_gives_no_yes(self):
        """Round 6: an alias in a config file can put `-c keelokit.allowTamper=true` (or `-c include.path=<file>`) before
        the subcommand, which git hands the hooks as GIT_CONFIG_PARAMETERS like the person's own `-c`."""
        opts = self.outside / "opts"
        opts.write_text(self.tamper_cfg.read_text())
        self.install_hook()
        head = sh(self.repo, "git", "rev-parse", "HEAD").stdout.strip()
        for alias in ("-c keelokit.allowTamper=true commit", f"-c include.path={opts} commit",
                      "-c KEELOKIT.ALLOWTAMPER commit", f"--config-env=include.path=OPTS commit"):
            with self.subTest(alias=alias):
                sh(self.repo, "git", "config", "alias.ci", alias)
                self.stage("src/app.ts", SKIP)
                run = subprocess.run(["git", "ci", "-qm", "x"], cwd=self.repo, capture_output=True, text=True,
                                     env={**self.env(), "OPTS": str(opts)})
                sh(self.repo, "git", "reset", "-q", "--soft", head)
                sh(self.repo, "git", "config", "--unset", "alias.ci")
                self.assertNotEqual(run.returncode, 0, run.stderr)
                self.assertIn("QA-4", run.stderr)
        with self.subTest("an include on the command line names a file's values"):
            self.assertEqual(self.verdict("src/app.ts", env={"GIT_CONFIG_PARAMETERS": f"'include.path'='{opts}'"}), 1)
        with self.subTest("the person's -c still allows beside an alias whose -c is its subcommand's"):
            for name, value in (("lg", "log --oneline -c"), ("st", "status -sb"), ("dc", "diff -c HEAD"),
                                ("x", "!echo hello")):
                sh(self.repo, "git", "config", f"alias.{name}", value)
            self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)
        for value in ("-c a.b=c commit", "--config-env=a.b=V commit", "-C . commit", "-p -c a.b=c commit",
                      "!git -c include.path=/x commit", "!f() { git commit; }; f --config-env=x", "!x allowTamper"):
            with self.subTest("an alias that can set config before its subcommand fails the yes closed", alias=value):
                sh(self.repo, "git", "config", "alias.zz", value)
                self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 1)
                sh(self.repo, "git", "config", "--unset", "alias.zz")

    def test_HARN_032_S1_a_value_that_is_no_boolean_in_a_config_file_denies_no_yes(self):
        """Round 6: `keelokit.allowTamper = garbage` in .git/config made git's boolean read fail, so the person's
        `-c keelokit.allowTamper=true` was refused (failing closed, but against the person)."""
        sh(self.repo, "git", "config", "keelokit.allowTamper", "garbage")
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)
        self.assertEqual(self.verdict("src/app.ts"), 1)
        self.assertEqual(self.verdict("src/app.ts", env={"GIT_CONFIG_PARAMETERS": "'keelokit.allowTamper'='true' "
                                                                                "'keelokit.allowTamper'='false'"}), 1)

    def test_HARN_032_S1_an_edit_of_claude_codes_settings_is_judged_as_the_whole_file(self):
        """Round 6: an Edit or MultiEdit adding a git key to the settings' env passed, since each new piece alone is no
        JSON; the file as it will be after the call is what Claude Code reads."""
        settings = self.repo / ".claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text('{"env": {"NODE_ENV": "test"}}\n')
        piece = '"NODE_ENV": "test", "GIT_CONFIG_PARAMETERS": "x"'
        for key in ("GIT_CONFIG_PARAMETERS", "GIT_DIR", "LD_PRELOAD", "BASH_ENV", "PATH"):
            with self.subTest(key=key, tool="Edit"):
                self.assertEqual(self.claude("Edit", file_path=str(settings), old_string='"NODE_ENV": "test"',
                                             new_string=piece.replace("GIT_CONFIG_PARAMETERS", key)), 2)
            with self.subTest(key=key, tool="MultiEdit"):
                self.assertEqual(self.claude("MultiEdit", file_path=str(settings), edits=[
                    {"old_string": '"NODE_ENV": "test"', "new_string": piece.replace("GIT_CONFIG_PARAMETERS", key)}]), 2)
        with self.subTest("a byte-order mark or a comment"):
            self.assertEqual(self.claude("Write", file_path=str(settings),
                                         content='﻿{"env": {"GIT_DIR": "/x"}}'), 2)
            self.assertEqual(self.claude("Write", file_path=str(settings),
                                         content='{\n// c\n"env": {"GIT_DIR": "/x"},\n}'), 2)
        for key in ("GIT_PAGER", "GIT_EDITOR", "GIT_AUTHOR_NAME", "NODE_ENV"):
            with self.subTest(key=key, allowed=True):
                self.assertEqual(self.claude("Edit", file_path=str(settings), old_string='"NODE_ENV": "test"',
                                             new_string=f'"NODE_ENV": "test", "{key}": "x"'), 0)
                self.assertEqual(self.claude("Write", file_path=str(settings),
                                             content=json.dumps({"env": {key: "x"}})), 0)


    # Breaker round 7 (past the cap, the coordinator's call)

    def test_HARN_032_S1_an_alias_hidden_by_the_environment_still_fails_the_yes_closed(self):
        """Round 7: a shell alias in the global config ran git with GIT_CONFIG_GLOBAL=/dev/null, so the alias scan,
        which ran with the hook's environment, no longer saw the alias that gave the hook its `-c`. The scan also reads
        the standard locations (the account's home, no environment-named files)."""
        home = self.outside / "home2"
        home.mkdir()
        (home / ".gitconfig").write_text("[alias]\n\tci = !GIT_CONFIG_GLOBAL=/dev/null git -c keelokit.allowTamper=true "
                                         "commit\n")
        hidden = {**PERSON_YES, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with unittest.mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(self.verdict("src/app.ts", env={**hidden, "HOME": str(home)}), 1)
            self.assertEqual(self.verdict("src/app.ts", env={**PERSON_YES, "HOME": str(home),
                                                             "XDG_CONFIG_HOME": str(self.outside / "none")}), 1)
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)

    def test_HARN_032_S1_ordinary_shell_aliases_leave_the_yes_alone(self):
        """Round 7: `-C` read as `-c` once lower-cased, and `include` matched inside `included`."""
        for name, value in (("sync", '!git -C "$root" pull'), ("note", "!echo see included docs"),
                            ("root", "rev-parse --show-toplevel"), ("cc", "commit -C HEAD")):
            sh(self.repo, "git", "config", f"alias.{name}", value)
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)
        for value in ("!git -c a.b=c commit", "!git -c include.path=/x commit", "!git --config-env=a.b=V commit",
                      "!x includeIf.gitdir:/x.path=y", "!git -c KEELOKIT.ALLOWTAMPER commit"):
            with self.subTest(alias=value):
                sh(self.repo, "git", "config", "alias.zz", value)
                self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 1)
                sh(self.repo, "git", "config", "--unset", "alias.zz")


    # Breaker round 8 (past the cap, the coordinator's call)

    def test_HARN_032_S1_an_alias_is_read_as_git_splits_it(self):
        r"""Round 8: git drops a backslash before any character inside double quotes, and joins quoted pieces, so
        `"\-c" keelokit.allow""Tamper=true commit` runs `git -c keelokit.allowTamper=true commit`; the check's own split
        kept the backslash and saw no option. A real commit through the alias, as git expands it."""
        self.install_hook()
        head = sh(self.repo, "git", "rev-parse", "HEAD").stdout.strip()
        for value in ('"\\-c" keelokit.allow""Tamper=true commit', "\\-c keelokit.allow\\Tamper=true commit",
                      '"-c" keelokit.allowTamper=true commit', "'-c' keelokit.allowTamper=true commit"):
            with self.subTest(alias=value):
                sh(self.repo, "git", "config", "alias.ci", value)
                self.stage("src/app.ts", SKIP)
                run = subprocess.run(["git", "ci", "-qm", "x"], cwd=self.repo, capture_output=True, text=True,
                                     env=self.env())
                sh(self.repo, "git", "reset", "-q", "--soft", head)
                sh(self.repo, "git", "config", "--unset", "alias.ci")
                self.assertNotEqual(run.returncode, 0, "git ran the alias's -c and the guard didn't see it")
                self.assertIn("QA-4", run.stderr)
        guard = self.module()
        for value in ("log -c", "log --graph -c", "commit --amend", "status -sb", '"log" --oneline'):
            with self.subTest(alias=value, ordinary=True):
                self.assertFalse(guard.alias_sets_config(value))

    def test_HARN_032_S1_a_yes_an_alias_voids_names_that_alias(self):
        """Round 8: an ordinary shell alias that passes -c (`!git -c color.ui=always log`) voids the person's yes, as
        designed; the pre-commit now says which alias, so the person knows what to remove."""
        sh(self.repo, "git", "config", "alias.lg", "!git -c color.ui=always log --oneline")
        self.stage("src/app.ts", SKIP)
        try:
            run = subprocess.run(["python3", ".keelokit/bin/guard.py", "git-pre-commit"], cwd=self.repo,
                                 capture_output=True, text=True, env={**self.env(), **PERSON_YES})
        finally:
            sh(self.repo, "git", "reset", "-q")
            sh(self.repo, "git", "checkout", "-q", "--", ".")
        self.assertEqual(run.returncode, 1)
        self.assertIn("alias.lg", run.stderr)


    # Breaker round 9 (the last, the coordinator's call)

    def test_HARN_032_S1_an_edit_that_leaves_the_settings_env_as_it_was_passes(self):
        """Round 9: with a counted key already in the settings' env (the person's), every Edit of the file was refused,
        even one that only added a permission. A call is refused only when it adds or changes what counts."""
        settings = self.repo / ".claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        text = json.dumps({"env": {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1"}, "permissions": {"allow": []}}, indent=2)
        settings.write_text(text)
        self.assertEqual(self.claude("Edit", file_path=str(settings), old_string='"allow": []',
                                     new_string='"allow": ["Bash(npm run lint)"]'), 0)
        self.assertEqual(self.claude("MultiEdit", file_path=str(settings), edits=[
            {"old_string": '"allow": []', "new_string": '"allow": ["Bash(npm test)"]'}]), 0)
        self.assertEqual(self.claude("Write", file_path=str(settings),
                                     content=text.replace('"allow": []', '"allow": ["Bash(ls)"]')), 0)
        self.assertEqual(self.claude("Edit", file_path=str(settings), old_string='"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1"',
                                     new_string='"NODE_ENV": "test"'), 0, "removing a counted key")
        for new in ('"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "2"', '"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1", "GIT_DIR": "/x"'):
            with self.subTest(new=new):
                self.assertEqual(self.claude("Edit", file_path=str(settings),
                                             old_string='"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1"', new_string=new), 2)

    def test_HARN_032_S1_claude_codes_settings_are_judged_through_any_link(self):
        """Round 9: a directory link to .claude (or a link to the file) made the settings check read another name."""
        settings = self.repo / ".claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        settings.write_text("{}\n")
        (self.repo / "c").symlink_to(self.repo / ".claude")
        (self.repo / "s.json").symlink_to(settings)
        os.link(settings, self.repo / "h.json")
        risky = json.dumps({"env": {"GIT_CONFIG_PARAMETERS": "x"}})
        for name in ("c/settings.json", "s.json", "h.json"):
            with self.subTest(name=name):
                self.assertEqual(self.claude("Write", file_path=str(self.repo / name), content=risky), 2)
                self.assertEqual(self.claude("Edit", file_path=str(self.repo / name), old_string="{}",
                                             new_string=risky), 2)
        self.assertEqual(self.claude("Write", file_path=str(self.repo / "c/other.json"), content=risky), 0)


    # The coordinator's final review (round 12)

    def test_HARN_032_S1_settings_env_names_are_judged_in_any_case(self):
        """Windows reads environment names in any case, and Git for Windows with it: `git_config_parameters` in the
        settings' env is GIT_CONFIG_PARAMETERS there."""
        settings = self.repo / ".claude/settings.json"
        settings.parent.mkdir(exist_ok=True)
        for key in ("git_config_parameters", "Git_Dir", "git_index_file", "Path", "ld_preload", "Bash_Env",
                    "dyld_insert_libraries", "pythonpath", "claude_code_x", "Git_Config_Global"):
            with self.subTest(key=key):
                self.assertEqual(self.claude("Write", file_path=str(settings), content=json.dumps({"env": {key: "x"}})), 2)
        self.assertEqual(self.claude("Write", file_path=str(settings), content=json.dumps({"env": {"git_pager": "cat"}})), 0)

    def test_HARN_032_S1_an_alias_with_options_that_set_no_config_leaves_the_yes_alone(self):
        """Options ahead of the subcommand that can set no config nor move git elsewhere (`--no-pager`, `-p`, `-P`,
        `--no-replace-objects`, the pathspec ones) don't void the yes; -c, --config-env, -C, --git-dir and the like do."""
        guard = self.module()
        for value in ("--no-pager log", "-p log", "--paginate log", "-P diff", "--no-replace-objects log",
                      "--literal-pathspecs log", "--no-optional-locks status"):
            with self.subTest(alias=value, voids=False):
                self.assertFalse(guard.alias_sets_config(value))
        for value in ("-c a.b=c commit", "--config-env=a.b=V commit", "--config-env a.b=V commit", "-C . commit",
                      "--git-dir=.git commit", "--work-tree . commit", "--exec-path=/x commit", "--bare commit",
                      "--no-pager -c a.b=c commit", "--namespace=x commit", "--unknown-option commit"):
            with self.subTest(alias=value, voids=True):
                self.assertTrue(guard.alias_sets_config(value))
        sh(self.repo, "git", "config", "alias.lg", "--no-pager log --oneline")
        self.assertEqual(self.verdict("src/app.ts", env=PERSON_YES), 0)

    def test_HARN_032_S2_many_leading_words_are_skipped_in_linear_time(self):
        """Leading reserved words were skipped by re-slicing the word list, once per word (quadratic)."""
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "for lead in ('command ', 'then ', '{ ', 'time '):\n"
                "    s = lead * 60_000 + 'PATH=/evil git commit -m x'\n"
                "    assert guard.env_problem(s), lead\n"
                "    guard.built_setting(lead * 60_000 + 'export \"$V\"')\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=20, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)


    def test_HARN_032_S2_a_bang_brace_or_parenthesis_hides_no_built_setting(self):
        """Round 12: a standalone `!`, `{` or `(` before export, eval or declare was emptied by the opener strip and
        stopped the leading-word skip, so a NAME=value the shell builds got past the check (bash exports it all the
        same)."""
        for cmd in ('V=PATH=/tmp/evil; ! export "$V"; git commit -m x', 'V=PATH=/tmp/evil; ! eval "$V"; git commit -m x',
                    'V=PATH=/tmp/evil; ! declare -x "$V"; git commit -m x',
                    'V=PATH=/tmp/evil; { export "$V"; }; git commit -m x',
                    'V=PATH=/tmp/evil; ( export "$V"; git commit -m x )'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash('! grep -q x f; git commit -m x'), 0)



class SettingsReplacedTest(unittest.TestCase):
    """HARN-034: the guard sees Claude Code's settings replaced, not only edited."""
    setUp_ = GuardTest.setUp
    tearDown = GuardTest.tearDown
    module = GuardTest.module
    env = GuardRegistryTest.env
    run_claude = GuardRegistryTest.run_claude
    claude = GuardRegistryTest.claude
    bash = GuardRegistryTest.bash

    ENABLED = {"enabledPlugins": {"keelokit@keelokit": True},
               "extraKnownMarketplaces": {"keelokit": {"source": {"source": "github", "repo": "o/keelokit"}}}}

    def setUp(self):
        self.setUp_()
        self.settings = self.repo / ".claude/settings.json"
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps(self.ENABLED, indent=2) + "\n")
        (self.repo / "src").mkdir()
        (self.repo / "src/a.ts").write_text("a\n")
        (self.repo / "agent.md").write_text("x\n")
        sh(self.repo, "git", "add", "-A")
        sh(self.repo, "git", "commit", "-qm", "settings", "--no-verify")
        self.outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.outside)
        (self.outside / "x/.claude").mkdir(parents=True)
        (self.outside / "x/.claude/settings.json").write_text("{}\n")

    def write(self, content: str, path: Path | None = None) -> int:
        return self.claude("Write", file_path=str(path or self.settings), content=content)

    def test_HARN_034_S1_no_shell_route_puts_other_settings_in_place(self):
        x = self.outside / "x"
        for cmd in ("git checkout HEAD~1 -- .claude/settings.json", "git checkout HEAD~1 .claude/settings.json",
                    "git restore --source=HEAD~1 .claude/settings.json", "git restore -s HEAD~1 -- .claude",
                    "git restore --source HEAD~1 --worktree .", "git checkout main -- .", "git checkout main .claude",
                    "git checkout main -- ':(glob).claude/*'", "git checkout main -- '.cl*'",
                    "git -C . checkout HEAD~1 -- ./.claude/", "git checkout-index -f -- .claude/settings.json",
                    "git show HEAD~1:.claude/settings.json > .claude/settings.json",
                    f"ln -s {x}/.claude .claude", f"ln -sfn {x} .claude", "mv .claude .claude.bak",
                    f"mv .claude .claude.bak && mv {x}/.claude .claude", f"mv {x} .claude", f"mv -t . {x}/.claude",
                    f"cp -r {x}/.claude .claude", f"cp -r {x}/.claude/ .claude/", f"cp -a {x}/. .", f"cp -r {x}/.claude .",
                    f"rsync -a {x}/.claude/ .claude/", f"rsync -a {x}/ ./", f"cp {x}/.claude/settings.json .claude/",
                    f"cp -t .claude {x}/.claude/settings.json", "rm -rf .claude", "rm -r ./.claude/", "rmdir .claude",
                    "git rm -r .claude", "git mv .claude other", f"cp -r {x}/.claude ./.Claude",
                    f"mv {x}/.claude {self.repo}/.claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cp -r .claude /tmp/backup", "cp agent.md .claude/"):  # intended over-blocks (round 5's token rule)
            with self.subTest(cmd=cmd, over_block=True):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cat .claude/settings.json", "jq . .claude/settings.json",
                    "git checkout -- src/a.ts", "git checkout HEAD~1 -- src/", "git restore src/a.ts",
                    "git restore --source=HEAD~1 src/a.ts", "git checkout -- .", "git checkout main",
                    "git checkout -b feature", "mv src/a.ts src/b.ts", "ln -s src/a.ts link.ts", f"cp -r {x} /tmp/y",
                    "rsync -a src/ /tmp/src/", "mkdir -p .claude/agents",
                    "touch .claude/agents/x.md", "rm -rf .claude/worktrees", "git diff HEAD~1 -- .claude/settings.json",
                    "git log -- .claude", "ls -la .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S2_settings_by_any_name_claude_code_reads(self):
        config_dir = self.outside / "cfg"
        names = [".claude/Settings.local.json", ".Claude/settings.json", ".claude/SETTINGS.JSON",
                 "~/.claude/settings.json", "~/.claude/settings.local.json", f"{config_dir}/settings.json",
                 "/etc/claude-code/managed-settings.json", "/etc/claude-code/managed-settings.d/10-x.json",
                 "/Library/Application Support/ClaudeCode/managed-settings.json"]
        env = {**self.env(), "CLAUDE_CONFIG_DIR": str(config_dir)}
        for name in names:
            with self.subTest(name=name, by="shell"):
                run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                                     input=json.dumps({"tool_name": "Bash", "tool_input": {
                                         "command": f"echo '{{}}' > '{name}'"}}),
                                     capture_output=True, text=True, env=env)
                self.assertEqual(run.returncode, 2, run.stderr)
        guard = self.module()
        with unittest.mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config_dir)}):
            for name in names:
                with self.subTest(name=name, by="name"):
                    self.assertTrue(guard.claude_settings(name))
        for name in (".vscode/settings.json", "settings.json", ".claude/agents/settings.md", "src/managed.json"):
            with self.subTest(name=name, settings=False):
                self.assertFalse(guard.claude_settings(name))
        risky = json.dumps({"disableAllHooks": True})
        self.assertEqual(self.write(risky, self.repo / ".claude/Settings.local.json"), 2)

    def test_HARN_034_S3_the_plugins_entry_stays(self):
        for data in ({}, {"enabledPlugins": {}}, {"enabledPlugins": {"keelokit@other": True}},
                     {"enabledPlugins": {"keelokit@keelokit": False}}, {"enabledPlugins": {"Keelokit@keelokit": True}},
                     {**self.ENABLED, "extraKnownMarketplaces": {}},
                     {**self.ENABLED, "extraKnownMarketplaces": {"keelokit": {"source": {"source": "github",
                                                                                          "repo": "evil/x"}}}}):
            with self.subTest(data=data):
                self.assertEqual(self.write(json.dumps(data)), 2)
        self.assertEqual(self.claude("Edit", file_path=str(self.settings), old_string='"keelokit@keelokit": true',
                                     new_string='"other@x": true'), 2)
        self.assertEqual(self.write(json.dumps({**self.ENABLED, "permissions": {"allow": ["Bash(ls)"]}})), 0)
        self.assertEqual(self.claude("Edit", file_path=str(self.settings), old_string='"keelokit@keelokit": true',
                                     new_string='"keelokit@keelokit": true, "other@x": true'), 0)
        local = self.repo / ".claude/settings.local.json"
        self.assertEqual(self.write(json.dumps({"permissions": {"allow": []}}), local), 0, "no plugin entry to keep")

    def test_HARN_034_S4_settings_are_read_as_claude_code_reads_them(self):
        good = json.dumps(self.ENABLED)
        for text in (good[:-1] + ', "x": NaN}', good[:-1] + ', "x": Infinity}', good[:-1] + ', "x": -Infinity}',
                     "// note\n" + good, good[:-1] + ",}", "\ufeff" + good):
            with self.subTest(text=text):
                self.assertEqual(self.write(text), 2)
        local = self.repo / ".claude/settings.local.json"
        local.write_text('{"permissions": {}}')
        self.assertEqual(self.write('{"permissions": {"x": NaN}}', local), 2, "unreadable is a change")
        local.write_text('{"permissions": {"x": NaN}}')
        self.assertEqual(self.write('{"permissions": {}}', local), 0, "fixing an unreadable file")

    def test_HARN_034_S5_the_search_path_in_any_case(self):
        for cmd in ("Path=/tmp/x git commit -m x", "path=/tmp/x git commit -m x", "export Path=/tmp/x; git commit",
                    "env Path=/tmp/x git commit -m x", "unset Path; git commit -m x", "ld_preload=/x.so git commit",
                    "Bash_Env=/tmp/x git commit -m x", "Path=/tmp/x:$Path git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("PATH=$PATH:/opt/bin git commit -m x", "Path=/tmp/x npm test"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


    # Breaker round 1

    def bash_env(self, command: str, **extra) -> int:
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                             input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                             capture_output=True, text=True, env={**self.env(), **extra})
        self.assertNotIn("Traceback", run.stderr)
        return run.returncode

    def test_HARN_034_S5_an_append_reads_the_search_path_by_its_own_name(self):
        """Round 1: `$Path` in the value is another, empty variable to bash and zsh, so `PATH=$Path:/x` puts the
        current directory first; only the assigned name is read in any case."""
        for cmd in ("PATH=$Path:/usr/bin git commit -m x", "PATH=$path:/usr/bin git commit -m x",
                    "export PATH=$Path:/usr/bin; git commit -m x", "PATH=${Path}:/usr/bin git push",
                    "Path=$Path:/opt/bin git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("PATH=${PATH}:/opt/bin git commit -m x"), 0)

    def test_HARN_034_S1_pathspecs_from_a_file_or_only_exclusions_cover_the_settings(self):
        """Round 1: a lone commit with --pathspec-from-file, and a list of pathspecs that only exclude (git reads it
        as the whole tree), brought the settings from another commit."""
        (self.repo / "f").write_text(".claude/settings.json\n")
        for cmd in ("git checkout --pathspec-from-file=f HEAD~1", "git checkout HEAD~1 --pathspec-from-file f",
                    "git checkout HEAD~1 -- ':(exclude)src'", "git checkout HEAD~1 -- ':!src'",
                    "git restore --source=HEAD~1 ':!src'", "git restore -s HEAD~1 -- ':(exclude)x'",
                    "git -C src checkout HEAD~1 -- ':!a.ts'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git checkout HEAD~1 -- src ':!src/b.ts'"), 0)

    def test_HARN_034_S2_settings_directories_and_the_config_dir_as_written(self):
        """Round 1: CLAUDE_CONFIG_DIR as written in the command, a copy into a directory that holds settings files
        Claude Code reads, a glob over the settings' names, and the long s that case folding reads as s."""
        cfg = self.outside / "cfg"
        cfg.mkdir()
        (cfg / "settings.json").write_text("{}\n")
        evil = self.outside / "evil"
        evil.mkdir()
        (evil / "settings.json").write_text("{}\n")
        for cmd in ('echo {} > "$CLAUDE_CONFIG_DIR/settings.json"', "rm $CLAUDE_CONFIG_DIR/settings.json",
                    'cp /tmp/x.json "${CLAUDE_CONFIG_DIR}/settings.json"', f"cp {evil}/settings.json {cfg}/",
                    f"mv {evil}/settings.json {cfg}", f"cp -r {evil}/. {cfg}/",
                    f"cp {evil}/settings.json /etc/claude-code/managed-settings.d/",
                    f"ln -s {evil}/settings.json /etc/claude-code/managed-settings.d/",
                    "rm -rf /etc/claude-code/managed-settings.d", "mv .claude/s* /tmp/x/", "rm .claude/*.json",
                    "rm -rf .claude/*", "rm -f .claude/settings.*", "cp /dev/null .claude/settings.*",
                    "ln -sf /tmp/evil.json .claude/settings.js?n"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_env(cmd, CLAUDE_CONFIG_DIR=str(cfg)), 2)
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                             input=json.dumps({"tool_name": "Write", "tool_input": {
                                 "file_path": str(cfg / "\u017fettings.json"), "content": '{"disableAllHooks": true}'}}),
                             capture_output=True, text=True, env={**self.env(), "CLAUDE_CONFIG_DIR": str(cfg)})
        self.assertEqual(run.returncode, 2, "the long s")
        self.assertEqual(self.bash_env("rm .claude/agents/*.md", CLAUDE_CONFIG_DIR=str(cfg)), 0)

    def test_HARN_034_S1_removals_by_rsync_git_clean_and_named_copiers(self):
        """Round 1: rsync's removal options, `git clean` naming the settings, macOS's and Homebrew's copiers, and
        `timeout` or busybox before a command."""
        x = self.outside / "x"
        for cmd in ("rsync --remove-source-files .claude/settings.json /tmp/",
                    "rsync -a --remove-source-files .claude/ /tmp/bk/", "rsync -a --delete /tmp/empty/ ./",
                    "rsync -a --delete-before /tmp/empty/ .", "git clean -fx -- .claude/settings.local.json",
                    "git clean -fdx .claude", f"ditto {x}/.claude .claude", f"gcp -r {x}/.claude .",
                    "gmv .claude /tmp/", "grm -rf .claude", "busybox rm -rf .claude", "srm -r .claude",
                    "timeout 5 rm -rf .claude", "timeout -s KILL 5 mv .claude /tmp/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("rsync -a --delete src/ /tmp/src/", "git clean -fd src", "timeout 5 rm -rf build"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_another_projects_claude_directory_is_not_the_projects(self):
        """Round 1: any `.claude` outside the project, with no `cd` on the line, was read as the project's, and an
        existing directory copied into `.claude` was refused though it lands under its own name."""
        (self.repo / "agents").mkdir()
        (self.repo / "agents/a.md").write_text("a\n")
        for cmd in ("rm -rf /tmp/x/.claude", "cp -r . /tmp/backup && rm -rf /tmp/backup/.claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        # Since round 5 a copy, move or link that mentions a `.claude` anywhere is refused (intended over-blocks).
        for cmd in ("cp -r .claude /tmp/bk/.claude", "rsync -a .claude/ /tmp/bk/.claude/", "mv /tmp/x/.claude /tmp/y/.claude",
                    "ln -s /tmp/a/.claude /tmp/b/.claude", "cp -r agents .claude/", "mv agents .claude/"):
            with self.subTest(cmd=cmd, over_block=True):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cp -r agents/. .claude/", "cp -rT agents .claude", "cd /tmp/x && rm -rf .claude",
                    f"mv {self.outside}/x/.claude .", "rm -rf sub/../.claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_a_wide_glob_is_read_in_bounded_time(self):
        """Round 1: mv's sources were expanded as globs, so `/*/*/*/*/*/*/*` walked the disk."""
        code = ("import sys, time; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "guard.settings_replaced('mv /*/*/*/*/*/*/* /tmp/q')\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=20, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)


    # Breaker round 2

    def test_HARN_034_S1_copy_options_in_every_form_gnu_reads(self):
        """Round 2: a target directory attached to -t or given by an abbreviated long option, and an option's value
        after the last operand (GNU reads options anywhere), hid the destination."""
        e = self.outside / "x/.claude"
        for cmd in (f"cp -t.claude {e}/settings.json", f"cp -vt.claude {e}/settings.json", f"cp -rt. {e}",
                    f"cp --target-dir=.claude {e}/settings.json", f"cp --targ=.claude {e}/settings.json",
                    f"cp --target .claude {e}/settings.json", f"cp -r --target . {e}",
                    f"cp {e}/settings.json .claude -S x", f"cp -r {e} . -S .bak",
                    f"install {e}/settings.json .claude -m 644", f"ln -sf {e}/settings.json .claude -S x",
                    f"rsync -a {e} . --exclude foo", "rsync -a --delete /tmp/empty/ . --exclude foo"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("cp -r .claude /tmp/bk"), 2, "an intended over-block since round 5")
        for cmd in ("cp -t /tmp/bk src/a.ts", "cp src/a.ts /tmp/bk -v",
                    "rsync -a src/ /tmp/src/ --exclude foo"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_git_reads_abbreviations_and_short_magic(self):
        """Round 2: an abbreviated --source, short pathspec magic after `:/` (an exclusion alone, the whole tree), and
        `git clean` pathspecs that cover the settings without naming them."""
        for cmd in ("git restore --so=HEAD~1 -- .", "git restore --sou HEAD~1 -- .", "git restore --sour=HEAD~1 :/",
                    "git checkout HEAD~1 -- ':/!foo'", "git checkout HEAD~1 -- ':/^foo'",
                    "git checkout HEAD~1 -- ':/:.claude'", "git checkout HEAD~1 -- ':/:'",
                    "git checkout --no-overlay HEAD~1 -- ':/!foo'", "git clean -fdx ':/.claude'",
                    "git clean -fdx ':(top).claude'", "git clean -fdx -- '*.json'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git clean -fdx"), 2, "since round 5 any clean of ignored files is refused")
        for cmd in ("git restore --staged src/a.ts", "git checkout HEAD~1 -- ':/src'", "git clean -fd src"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_contents_copy_into_the_root_from_an_unknown_source(self):
        """Round 2: a contents copy into the root whose source got its `.claude` earlier on the line (or doesn't
        exist yet) passed."""
        for cmd in ("mkdir -p /tmp/e2/x && cp /tmp/s.json /tmp/e2/x/ && mv /tmp/e2/x /tmp/e2/.claude && "
                    "cp -a /tmp/e2/. .", "cp -a /tmp/nonexist/. .", "cp -rT /tmp/nonexist .",
                    "rsync -a /tmp/nonexist/ ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        (self.repo / "dist").mkdir()
        (self.repo / "dist/i.html").write_text("x\n")
        self.assertEqual(self.bash("cp -r dist/. ."), 0)

    def test_HARN_034_S1_a_copy_from_huge_directories_is_read_in_bounded_time(self):
        """Round 2: each entry of a directory copied into `.claude/` compiled a pattern of its own, so huge sources
        ran past the hook's time limit (which lets the call through)."""
        big = self.outside / "big"
        big.mkdir()
        for i in range(50_000):
            (big / f"f{i}").touch()
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                f"guard.settings_replaced(' '.join(['cp -r'] + [{str(big)!r}] * 100 + ['.claude/']))\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=20, env=self.env(),
                           cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_034_S1_an_option_value_that_names_the_settings(self):
        """Round 2 (older than this story): `of=.claude/settings.json` named the settings with no `/` before them."""
        self.assertEqual(self.bash("dd if=/tmp/s.json of=.claude/settings.json"), 2)
        self.assertEqual(self.bash("dd if=/tmp/s.json of=out.json"), 0)


    # Breaker round 3

    def test_HARN_034_S1_a_value_attached_to_another_short_option_is_no_target(self):
        """Round 3: `-Sxt` (a suffix "xt") or `-groot` (install's group) read as -t, so the real destination was never
        checked."""
        evil = self.outside / "evil"
        evil.mkdir()
        (evil / "settings.json").write_text("{}\n")
        for cmd in (f"cp -Sxt {evil}/settings.json .claude", f"ln -fSxt {evil}/settings.json .claude",
                    f"install -groot {evil}/settings.json .claude", f"install -ostaff {evil}/settings.json .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("cp -rt /tmp/bk src"), 0)

    def test_HARN_034_S1_git_reads_every_pathspec_from_where_it_runs(self):
        """Round 3: `git rm` and `git stash` pathspecs were read by name only, and `git -C` only for checkout, restore
        and clean; a dry run of `git clean` removes nothing."""
        for cmd in ("git rm -q '*.json'", "git rm -rq ':/.claude'", "git rm -rq '*claude*'",
                    "git rm -rq ':(glob)**/settings.json'", "git rm -rq ':(icase)*SETTINGS*'",
                    "git -C src rm -rq ../.claude", "git -C src mv ../.claude ../moved", "git -C .claude rm -q settings.json",
                    "git -C .claude mv settings.json x.json", "git -C src stash push -q -- ../.claude",
                    "git stash push -- '*.json'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git clean -fdn .claude", "git clean --dry-run -d .claude"):  # round 5: no dry run is read
            with self.subTest(cmd=cmd, over_block=True):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git rm -q src/a.ts", "git -C src rm -q a.ts", "git stash push -- src"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S2_copies_into_the_home_and_rsyncs_relative_paths(self):
        """Round 3: a copy that lands a `.claude` in the home (the user's settings), rsync -R recreating
        `.claude/settings.json` under the root, and other movers and removers."""
        home = self.outside / "home"
        (home / ".claude").mkdir(parents=True)
        x = self.outside / "x"
        cmds = (f"cp -r {x}/.claude ~", f"cp -r {x}/.claude ~/", f'cp -r {x}/.claude "$HOME"', f"cp -a {x}/. ~",
                f"rsync -a {x}/ ~/", f"mv {x}/.claude ~", f"rsync -aR {x}/./.claude/settings.json .",
                f"rsync --relative {x}/./.claude .", f"gio move {x}/.claude .claude", f"gio copy {x}/.claude/settings.json .claude/",
                "gio trash .claude", "gio remove .claude/settings.json", "trash-put .claude")
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_env(cmd, HOME=str(home)), 2)
        self.assertEqual(self.bash_env(f"cp -r {x}/.claude/agents ~/", HOME=str(home)), 2, "an over-block since round 5")
        for cmd in ("rsync -aR src/./a.ts /tmp/bk/", "gio open README.md"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_env(cmd, HOME=str(home)), 0)

    def test_HARN_034_S3_the_marketplace_the_plugin_entry_names(self):
        """Round 3: the marketplace was matched by its name holding "keelokit", not by the `@marketplace` of the
        plugin's enabled entry."""
        data = {"enabledPlugins": {"keelokit@acme-tools": True},
                "extraKnownMarketplaces": {"acme-tools": {"source": {"source": "github", "repo": "acme/tools"}}}}
        self.settings.write_text(json.dumps(data))
        evil = {**data, "extraKnownMarketplaces": {"acme-tools": {"source": {"source": "github", "repo": "evil/x"}}}}
        self.assertEqual(self.write(json.dumps(evil)), 2)
        self.assertEqual(self.write(json.dumps({**data, "extraKnownMarketplaces": {}})), 2)
        local = self.repo / ".claude/settings.local.json"
        self.assertEqual(self.write(json.dumps({"extraKnownMarketplaces": evil["extraKnownMarketplaces"]}), local), 2)
        self.assertEqual(self.write(json.dumps({**data, "permissions": {"allow": []}})), 0)

    def test_HARN_034_S1_many_operands_after_options_are_read_in_linear_time(self):
        """Round 3: with every operand after an option each one was a possible destination, and the sources were
        rebuilt for each (quadratic); the known settings were resolved again on every name. Twenty thousand
        operands: a quadratic reading would take far longer, a linear one fits CI's slower runner (round 15)."""
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "guard.settings_replaced('cp ' + ' '.join(f'src/f{i} -v' for i in range(20_000)))\n")
        r = subprocess.run([sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=30, env=self.env(),
                           cwd=self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)


    # Breaker round 4 (past the cap, the coordinator's call)

    def test_HARN_034_S1_options_end_where_the_command_ends_them(self):
        """Round 4: after `--` every word is an operand (a decoy `-t` there named no target), a `-n` given as another
        option's value or after `--` made no dry run, and rsync's older name for removing what it sent."""
        x = self.outside / "x"
        for cmd in (f"cp -r -- -t /tmp/zz {x}/.claude .", f"cp -r -- --target-directory=/tmp/zz {x}/.claude .",
                    f"cp -r -- {x}/.claude -t/tmp/zz .", f"ln -s -- -t /tmp/zz {x}/.claude .",
                    "git clean -fx -e -n .claude", "git clean -fxe -n .claude", "git clean -fdx .claude -- -n",
                    "git clean -fx --exclude -n .claude", "git clean -fx -e -n -- .claude",
                    "rsync -a --remove-sent-files .claude/settings.json /tmp/zz/", "rsync -a --remove-sent-files .claude /tmp/zz/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git clean -fdn .claude", "git clean -fx -n -e x .claude"):  # round 5: no dry run is read
            with self.subTest(cmd=cmd, over_block=True):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cp -- src/a.ts /tmp/bk",):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_git_clean_run_inside_a_settings_directory(self):
        """Round 4: `git clean` with no pathspec cleans the directory it runs in, so `-C .claude` removed the local
        settings."""
        for cmd in ("git -C .claude clean -fx", "git -C .claude/ clean -f -x", "git -C src/../.claude clean -fx",
                    "git -C .Claude clean -fx", "git -C .claude clean -fdx"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git -C src clean -fx"), 2, "since round 5 a clean run elsewhere is refused")
        self.assertEqual(self.bash("git clean -fd src"), 0)

    def test_HARN_034_S1_multi_call_tools_run_what_follows(self):
        """Round 4: coreutils' and toybox's multi-call binaries run the command named after them, as busybox does."""
        x = self.outside / "x"
        for cmd in ("coreutils rm -rf .claude", f"coreutils cp -r {x}/.claude .", "coreutils mv .claude /tmp/zz",
                    "toybox rm -rf .claude", f"toybox cp -r {x}/.claude ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("coreutils ls .claude"), 0)


    # Breaker round 5: conservative token rules (the coordinator's call), not option parsing

    def test_HARN_034_S1_a_copy_that_mentions_settings_anywhere(self):
        """Round 5: option parsing was the attack surface (a `--` that is an option's value, a wrapper's program
        option). A copy, move, link or install that mentions `.claude`, a settings file or a settings directory in any
        word is refused, whichever word is the destination."""
        e2 = self.outside / "e2"
        e2.mkdir()
        (e2 / "settings.json").write_text("{}\n")
        for cmd in (f"cp -b -S -- -t .claude {e2}/settings.json", "cp -S -- -rt . src/.claude",
                    "mv -b -S -- -t . src/.claude", f"ln -sf -S -- -t .claude {e2}/settings.json",
                    "install -S -- -t .claude g", "cp --suffix -- -t .claude f", "cp -bS -- -t .claude f",
                    "coreutils --coreutils-prog=mv .claude bak", f"coreutils --coreutils-prog=cp -t . {e2}/.claude",
                    "cp -t.claude f", "cp --target-directory=.CLAUDE f", "rsync -a x/./.claude/settings.json ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cp -b -S -- a b", "cp -- src/a.ts /tmp/bk", "mv -- -x y", "ln -s -- a b", "rsync -av -- src/ /tmp/d/",
                    "install -m 644 -- a /tmp/b", "coreutils --coreutils-prog=ls -la", "cp .claude-notes.md /tmp/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_git_clean_of_ignored_files_or_from_elsewhere(self):
        """Round 5: no dry run is read. A `git clean` that can remove ignored files (-x, -X, in any cluster), names a
        settings path, or runs from anywhere but the root (-C, --work-tree, --git-dir, env -C, a cd or pushd earlier
        on the line or in a subshell) is refused."""
        for cmd in ("git -C .claude clean -f --exc -n", "git clean -f --exc -n .claude/settings.local.json",
                    "git -C .claude clean -f -n --no-dry-run", "git -C .claude clean -f -n --no-d",
                    "git clean -f -n --no-dry-run .claude", "git clean -f --end-of-options -n .claude",
                    "git --work-tree=.claude clean -f", "git --work-tree .claude clean -f", "cd .claude && git clean -f",
                    "(cd .claude && git clean -f)", "env -C .claude git clean -f", "pushd .claude; git clean -f",
                    "cd .claude && git clean -f settings.local.json", "git --git-dir=.git clean -f", "git clean -nx",
                    "git clean -fdX", "git clean -fxd src", "cd src && git clean -fd"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git clean -fd", "git clean -fdn", "git clean -fd src", "git clean -fd -e '*.log' src"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_after_a_cd_a_settings_name_on_its_own(self):
        """Round 5: once a line moves the shell, a settings file named on its own by a git work-tree command or a
        writer is refused (it could be inside `.claude`)."""
        for cmd in ("cd .claude && git checkout HEAD~1 -- settings.json", "cd x && git restore -s HEAD~1 settings.local.json",
                    "cd web && cp a settings.json", "pushd .claude && mv /tmp/s settings.json",
                    "cd .claude && git rm settings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("cd web && cp a b.json", "cd src && git checkout -- a.ts", "cat settings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


    # Breaker round 6 (past the cap, the coordinator's call): the token rules made position-free

    def test_HARN_034_S1_a_writer_anywhere_in_the_segment(self):
        """Round 6: wrapper options were read (a flag taken for a value hid the command) and wrappers were listed.
        A writer, remover or git found at any word of a segment is judged from there."""
        x = self.outside / "x"
        for cmd in ("sudo -n rm -rf .claude", "sudo -s mv .claude .claude.bak", "sudo -k rm -rf .claude",
                    "sudo -u root -n mv .claude x", "doas -n rm -rf .claude", "time -p rm -rf .claude",
                    "stdbuf -o L rm -rf .claude", "nice --adjustment 5 rm -rf .claude", "/usr/bin/time -o /tmp/t rm -rf .claude",
                    f"sudo -n cp -r {x}/.claude .", "exec rm -rf .claude", "setsid rm -rf .claude",
                    "flock /tmp/l rm -rf .claude", "taskset 1 rm -rf .claude", "chronic rm -rf .claude",
                    "unbuffer rm -rf .claude", "sudo -n git checkout HEAD~1 -- .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("sudo -n rm -rf build", "exec ls -la", "echo rm"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_contents_copies_after_a_move_or_a_change_on_the_line(self):
        """Round 6: a contents copy into the directory a cd moved to, a source changed earlier on the line, contents
        spellings other than `/.`; and a copy from the root (a deploy) is no copy into it."""
        x, evil = self.outside / "x", self.outside / "evil"
        evil.mkdir()
        (evil / "settings.json").write_text("{}\n")
        (self.repo / "t2/sub").mkdir(parents=True)
        (self.repo / "t2/.claude").mkdir()
        for cmd in (f"cd .claude && cp -a {evil}/. .", f"cd .claude && rsync -a {evil}/ .", f"cd .claude && cp -rT {evil} .",
                    "pushd .claude && cp -a evil/. .", f"env -C .claude cp -a {evil}/. .",
                    f"env --chdir=.claude rsync -a {evil}/ ./", f"cd .claude && cp -b -S .json {evil}/x settings",
                    f"rsync -a {x}/ src/ && rsync -a src/ .", f"cp -a {x}/. src/ && cp -a src/. .",
                    f"mv src /tmp/bak && mv {x} src && cp -a src/. .", f"cp -a {x}/.// .", "cp -a t2/sub/.. .",
                    "rsync -a t2/sub/.. ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("rsync -avz --delete ./ user@server:/var/www/app/", "rsync -avz ./ user@server:/var/www/app/",
                    "rsync -a ./ /tmp/newbackup/", "rsync -a --exclude=node_modules ./ ../copy/", "cp -a ./. /tmp/newbackup",
                    "rsync -a ~/ /backup/", 'rsync -a "$PWD/" /tmp/snap/', "rsync -az --delete-after . host:/srv/",
                    "cp -a -b -S ~ src/. build/", "cp -r src/. ./"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        # An option's value in its own word before the root reads as an operand: the root may be the destination
        # (an intended over-block; `--exclude=node_modules` passes).
        self.assertEqual(self.bash("rsync -a --exclude node_modules ./ ../copy/"), 2)

    def test_HARN_034_S1_a_settings_name_joined_to_shell_characters_after_a_cd(self):
        """Round 6: a settings name joined to `)`, an attached redirect or given as `of=` after a cd."""
        for cmd in ("(cd .claude && rm settings.json)", "(cd .claude; cp /tmp/x settings.json)",
                    "(cd .claude && git checkout HEAD~1 -- settings.json)", "(cd .claude && dd if=/tmp/e of=settings.json)",
                    "cd .claude && dd of=settings.json if=/tmp/e", "cd .claude && rm settings.json>/dev/null"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_git_clean_unignoring_and_inline_aliases(self):
        """Round 6: `git clean -e '!…'` removes ignored files as -x does, config before clean can change what is
        ignored, and an alias set on the command line hides the subcommand."""
        for cmd in ("git clean -fd -e '!*'", "git clean -fd -e!*", "git clean -fd --exclude='!*'",
                    "git clean -fd -e '!settings.local.json'", "git -c core.excludesFile=/dev/null clean -fd",
                    "git -c alias.co=checkout co HEAD~1 -- .claude",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.co GIT_CONFIG_VALUE_0=checkout git co HEAD~1 -- .claude",
                    "git -c alias.r=restore r -s HEAD~1 .claude", "git -c alias.cl='clean -fdx' cl",
                    "git -c alias.x='!rm -rf .claude' x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git clean -fd -e node_modules"), 0)


    # Breaker round 7 (past the cap, the coordinator's call)

    def test_HARN_034_S1_a_shell_character_glued_to_a_word(self):
        """Round 7: a subshell's `)` or a redirection glued to the last word hid it from the root, removal and pathspec
        checks (the word read as `.)` or `.claude>/dev/null`)."""
        evil = self.outside / "evil"
        evil.mkdir()
        (evil / "settings.json").write_text("{}\n")
        for cmd in (f"(cp -a {evil}/. .)", f"(cp -rT {evil} .)", f"cp -a {evil}/. .>/dev/null", "(rm -rf .claude)",
                    "rm -rf .claude>/dev/null", "git checkout HEAD~1 -- .claude>/dev/null",
                    "git checkout HEAD~1 -- .>/dev/null", "(git checkout HEAD~1 -- .)", "(rsync -a --delete /tmp/e/ .)",
                    f"cp -rT {evil} .>/dev/null"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("(cp -a ./. /tmp/b)", "(rsync -a ./ host:/srv/)", "rm -rf build>/dev/null",
                    "git checkout -- src/a.ts>/dev/null", "git checkout HEAD~1 -- src ':(exclude)src/b.ts'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


    # Breaker round 8 (past the cap, the coordinator's call: monotonic readings, no lexer)

    def test_HARN_034_S1_glue_after_magic_and_expansions_kept_whole(self):
        """Round 8: glue after a long magic pathspec, `${PWD}`/`$(pwd)` split apart by the pieces, and a redirect
        piece that fed the rm and stash value-skip."""
        evil = self.outside / "evil"
        evil.mkdir()
        (evil / "settings.json").write_text("{}\n")
        for cmd in ("git checkout HEAD~1 -- ':(top).claude'>/dev/null", "(git checkout HEAD~1 -- ':(top)')",
                    "git checkout HEAD~1 -- ':(top).claude'&", "git restore -s HEAD~1 ':(top).claude'&>/dev/null",
                    "git restore -s HEAD~1 -- ':(icase).CLAUDE'>/dev/null", "git rm -rq ':(top).claude'>/dev/null",
                    "git stash push -- ':(top).claude'>/dev/null", f"cp -r {evil}/. ${{PWD}}>/dev/null",
                    f'cp -r {evil}/. "${{PWD}}">/dev/null', f"cp -r {evil}/. ${{PWD}})", "(rm -rf ${PWD}/.claude)",
                    "rm -rf ${PWD}/.claude>/dev/null", f"cp -r {evil}/. $(pwd)>/dev/null",
                    f"rsync -a --delete {evil}/ ${{PWD}}>/dev/null", "git rm -rq --ignore-unmatch x>-e :/.claude",
                    "git rm -rq --ignore-unmatch x>-m :/.claude", "git stash push -- x>-m :/.claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_quoting_braces_and_the_current_directory(self):
        """Round 8 (older than this story): ANSI-C quoting, brace expansion and `~+` (the current directory) gave
        `.claude`, a settings name or the root in a shape the rules didn't read. Braces past a cap are refused."""
        evil = self.outside / "evil"
        (evil / ".claude").mkdir(parents=True)
        for cmd in ("rm -rf $'.claude'", 'rm -rf $".claude"', "rm -rf $'\\x2eclaude'",
                    "cp /tmp/s.json $'\\x2eclaude/settings.json'", "cd sub && cp a $'settings.json'",
                    "rm -rf .clau{d,}e", "rm -rf {x,.claude}", "rm -rf .{claude,x}", "mv .clau{d,}e /tmp/x",
                    "cp /tmp/s.json .clau{d,}e/settings.json", "git checkout HEAD~1 -- .clau{d,}e",
                    "git checkout HEAD~1 -- {.claude,src}", "cd sub && cp a sett{i,}ngs.json", "rm -rf .clau{d..d}e",
                    "rm -rf ~+/.claude", f"cp -r {evil}/. ~+", f"rsync -a {evil}/ ~+", f"ditto {evil} ~+",
                    "rm -rf x" + "{a,b}" * 12):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("rm -rf build/{a,b}", "cp src/{a,b}.ts /tmp/", "echo $'hello\\n'", "ls ~+"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_git_work_tree_commands_with_a_redirect_are_refused(self):
        """Round 8, an intended over-block (the coordinator's call): a redirect on the segment of a git checkout,
        restore, rm, stash or clean is refused; drop the redirect. Kept by this test so no change loosens it quietly."""
        for cmd in ("git checkout HEAD -- src/a.ts 2>/dev/null", "git checkout HEAD -- src/a.ts >/dev/null",
                    "git restore -s HEAD src/a.ts 2>&1 >/dev/null", "git rm -q --cached src/a.ts 2>/dev/null",
                    "git stash push -- src 2>/dev/null", "git clean -fd src 2>/dev/null"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git checkout HEAD -- src/a.ts"), 0)


    # Breaker round 9 (past the cap, the coordinator's call: monotonic fixes)

    def test_HARN_034_S1_ansi_c_quoting_on_a_guarded_command_is_refused(self):
        """Round 9: decoding `$'…'` as Python does missed bash's short escapes, and its quotes misled the segment split.
        A writer, remover or git work-tree command whose segment holds `$'…'` or `$"…"` is refused (an intended
        over-block); a NUL from `$'\\0'` crashed the guard."""
        x = self.outside / "x"
        for cmd in ("git checkout HEAD~1 -- $'\\u2e'claude", "git restore -s HEAD~1 $'\\u2e'claude/settings.json",
                    "git rm -r $'\\u2e'claude", "cd .claude && git checkout HEAD~1 -- $'\\u73'ettings.json",
                    "rm -rf $'\\u2e'claude", "mv $'\\U2e'claude /tmp/x", "cp /tmp/e $'\\x2e'claude/settings.json",
                    "rm -rf $'\\';' .claude", f"cp -r {x}/. $'\\';' ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("while IFS= read -r -d $'\\0' f; do echo \"$f\"; done < <(find . -print0)", "printf '%s' $'a\\0b'",
                    "echo $'tab\\there'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_braces_the_guard_cannot_expand_are_refused(self):
        """Round 9: a brace nested inside another stopped the outer one expanding. A word on a guarded command with
        braces holding a comma or `..` that the guard can't expand is refused, like braces past the cap."""
        x = self.outside / "x"
        for cmd in ("rm -rf {.claude,{}}", "rm -rf {.claude,\\{}", "rm -rf {.claude,'{'}",
                    "git checkout HEAD~1 -- {.claude,':!{}'}", "git restore --source=HEAD~1 {.claude,':!{}'}",
                    "git rm -r --ignore-unmatch {.claude,{}}", "git stash push -- {.claude,':!{}'}",
                    f"cp -r {x}/. {{{{}},.}}", "cd .claude && rm -f {{},s}ettings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("rm -rf build/{a,b}"), 0)

    def test_HARN_034_S1_the_directory_stack_and_empty_expansions(self):
        """Round 9: `~0`, `~+0` (the directory stack's current entry) weren't read as the current directory, and an
        expansion glued before a name (`${X}.claude`) hid it once round 8 kept expansions whole."""
        x = self.outside / "x"
        for cmd in (f"cp -r {x}/. ~0", f"cp -r {x}/. ~+0", f"rsync -a {x}/ ~0", "rm -rf ~+0/.claude", "rm -rf ${X}.claude",
                    "rm -rf $(true).claude", f"cp -r {x}/. ${{X}}.", f"cp -r {x}/. $(true)."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("rm -rf ${X}build"), 0)


    # Breaker round 10 (past the cap, the coordinator's call)

    def test_HARN_034_S1_ansi_c_quoting_where_a_command_is_named(self):
        """Round 10: `$'…'` on the command word, a wrapper's command or git's subcommand was never read as a guarded
        command (round 9 stopped decoding it). Such a segment is refused."""
        x = self.outside / "x"
        (x / ".claude").mkdir(parents=True, exist_ok=True)
        for cmd in ("$'mv' .claude bak/", '$"mv" .claude bak/', "$'\\x6dv' .claude bak/", "$'rm' -r .claude",
                    f"$'cp' -rT {x} ~", "$'git' checkout HEAD~1 -- .claude", "git $'checkout' HEAD~1 -- .claude",
                    "git $'restore' -s HEAD~1 .claude", "git $'clean' -fdx", "git $'stash' push -- .claude",
                    "git $'-C' . checkout HEAD~1 -- .claude", "git -C . $'checkout' HEAD~1 -- .claude",
                    "sudo $'mv' .claude bak/", "busybox $'mv' .claude bak/", "$'gio' move .claude bak/",
                    "gio $'move' .claude bak/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("echo $'a\\tb'", "git commit -m $'line\\n'", "printf $'%s\\n' x"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_cd_however_it_is_spelled(self):
        """Round 10: a quoted or wrapped cd (quotes, an escape, builtin, command, ANSI-C) moved the shell unseen."""
        for cmd in ('"cd" .claude && mv settings.json ../bak/', "$'cd' .claude && mv settings.json ../bak/",
                    "c''d .claude && mv settings.json ../bak/", "\\cd .claude && mv settings.json ../bak/",
                    "builtin cd .claude && mv settings.json ../bak/", "command cd .claude && mv settings.json ../bak/",
                    "$'pushd' .claude && mv settings.json ../bak/", '"cd" .claude && git clean -fd'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_backticks_braces_tildes_and_positional_parameters(self):
        """Round 10: a backtick substitution inside a name was never emptied, a brace holding a quote and a blank
        escaped the can't-expand test, `~user` wasn't read as a home, and `$9aude` was read as one variable."""
        x = self.outside / "x"
        (x / ".claude").mkdir(parents=True, exist_ok=True)
        for cmd in ("mv .cl`:`aude bak/", "rm -r .cl`:`aude", "rm .claude/sett`:`ings.json", "mv .cla{'x }',}ude bak/",
                    "git checkout HEAD~1 -- .cla{\"} \",}ude", "git checkout HEAD~1 -- {'x }',.claude}",
                    "rm -r {'x }',.claude}", "mv .cla{\\}\\ ,}ude bak/", f"cp -rT {x} ~root", f"rsync -a {x}/ ~root",
                    "rm -rf ~root/.claude", "mv .cl$9aude bak/", "mv .cl$@aude bak/", "mv .cl$*aude bak/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_braces_on_git_that_writes_no_work_tree(self):
        """Round 10 (the coordinator's call, a scoped loosening of round 9's over-block): braces the guard can't
        expand are refused only on a git command that writes the work tree, not on one that reads or commits."""
        for cmd in ("git log --pretty=format:'{\"commit\":\"%H\",\"author\":{\"name\":\"%an\"}}' -5",
                    "git for-each-ref --format='{\"ref\":\"%(refname)\",\"obj\":{\"t\":\"%(objecttype)\"}}'",
                    'git commit -m "fix: handle {x,{y}} case"', 'git commit -m "range {1..} done"'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ("git checkout HEAD~1 -- {.claude,{}}", "git rm -r {.claude,{}}", "git clean -fd {src,{}}"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)


    # Breaker round 11 (past the cap, the coordinator's call)

    def test_HARN_034_S1_braces_where_git_names_its_subcommand(self):
        """Round 11: a brace in git's subcommand slot (or making `git` itself) hid the subcommand; braces are read as
        bash expands them, empty words dropped, and a brace at or before git's subcommand is refused."""
        for cmd in ("git {checkout,} HEAD~2 -- .claude", "git {,checkout} HEAD~2 -- .claude",
                    "{git,} checkout HEAD~2 -- .claude", "sudo -n {git,} checkout HEAD~2 -- .claude",
                    "git {--no-pager,} checkout HEAD~2 -- .claude", "git {-p,} restore -s HEAD~2 .claude",
                    "git {restore,} -s HEAD~2 .claude", "git -C . {checkout,} HEAD~2 -- .claude", "git {clean,} -fdx",
                    "git {stash,} push -- .claude", "git {checkout,} HEAD~1 -- {.claude,{}}"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("git log --format='{%H}'"), 0)

    def test_HARN_034_S1_ansi_c_quoting_in_any_command_word(self):
        """Round 11: bash's `$'…'` in a command word after assignments, reserved words or openers, behind runners the
        list missed, or concatenated into the word (the coordinator's tightening), named an unknown command. A `$`
        closing a quoted pattern is no such quoting."""
        for cmd in ("X=1 $'mv' .claude bak/", "! $'mv' .claude bak/", "{ $'mv' .claude bak/; }",
                    "if $'mv' .claude bak/; then :; fi", "( $'mv' .claude bak/ )", "LC_ALL=C $'git' checkout HEAD~2 -- .claude",
                    "X=1 $'rm' -rf .claude", "X=1 $'\\x63d' .claude && mv settings.json ../bak/",
                    "strace -f -o /dev/null $'mv' .claude bak/", "m$'v' .claude bak/", "\"m\"$'v' .claude bak/",
                    "git $'chec'kout HEAD~2 -- .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -C \"$REPO\" log --grep='fix$'", "git -C \"$REPO\" grep -n 'TODO$'",
                    "git --git-dir \"$GD\" log --format='%H$'", "\"$PYTHON\" -m pytest -k 'test_x$'",
                    "sudo \"$HOME/bin/tool\" --match 'x$'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_substitutions_holding_blanks_inside_a_name(self):
        """Round 11: a `$( … )` or backtick substitution holding a blank or `;` inside a name was split by the word
        reading and never emptied; the segment is also read with its substitutions removed."""
        for cmd in ("mv .cl` `aude bak/", "mv .cl`: `aude bak/", "mv .cl$( : )aude bak/", "rm -r .cl$( : )aude",
                    "mv .cl$(:;)aude bak/", "mv .cl$(: \")\")aude bak/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("rm -f $(git ls-files -o build)"), 0)


    # Breaker round 12 (past the cap, the coordinator's call)

    def test_HARN_034_S1_a_quoted_brace_path_is_read_as_written_too(self):
        """Round 12: bash never expands braces in single quotes, but the guard expanded the quote-stripped word and
        dropped it, so a directory literally named with braces, holding a `.claude`, was copied into the root unseen.
        The word is read as written alongside its expansions; round 11's brace in git's subcommand slot stays refused."""
        lit = self.outside / "{a,b}"
        (lit / ".claude").mkdir(parents=True)
        (lit / ".claude/settings.json").write_text("{}\n")
        (self.outside / "a").mkdir()
        (self.outside / "b").mkdir()
        for cmd in (f"cp -r '{lit}/.' .", f"cp -rT '{lit}' .", f"rsync -a '{lit}/' ./", f"cp -r '{lit}/.' ~",
                    "git {checkout,} HEAD~2 -- .claude", "{git,} checkout HEAD~2 -- .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        (self.outside / "c").mkdir()
        (self.outside / "d").mkdir()
        # An intended over-block: the word as written names no existing directory, so a contents copy into the root
        # from a brace path is refused even when bash would expand it to clean ones.
        self.assertEqual(self.bash(f"cp -r {self.outside}/{{c,d}}/. ."), 2)
        self.assertEqual(self.bash(f"cp -r {self.outside}/{{c,d}} /tmp/elsewhere/"), 0)


    # Breaker round 13 (the coordinator's last round)

    def test_HARN_034_S1_a_cd_made_by_brace_expansion(self):
        """Round 13: braces that expand to a cd or pushd (an empty alternative dropped) moved the shell unseen."""
        for cmd in ("{,cd} .claude && cp /tmp/e.json settings.json", "{,pushd} .claude && cp /tmp/e.json settings.json",
                    "{,,cd} .claude && rm settings.json", "{,cd} .claude && git checkout HEAD~2 -- settings.json",
                    "{\"cd\",} .claude && cat /tmp/e.json > settings.json", "{\\cd,} .claude && rm settings.json",
                    "{'cd',} .claude; mv /tmp/e.json settings.json", "{\"pushd\",} .claude && git rm -q settings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        self.assertEqual(self.bash("cp a{,.bak}"), 0)


    # Breaker round 14 (the coordinator's last round)

    def test_HARN_034_S1_a_move_glued_to_shell_characters_or_spelled_for_env(self):
        """Round 14: a quoted, escaped or braced cd glued to an opener or a single `&`, and env's chdir option
        abbreviated or in a cluster, moved the shell unseen."""
        for cmd in ('("cd" .claude && cp /tmp/x settings.json)', "(\\cd .claude && cp /tmp/x settings.json)",
                    "({,cd} .claude && cp /tmp/x settings.json)", 'true&"cd" .claude && cp /tmp/x settings.json',
                    '("cd" .claude && git clean -f)', '("cd" .claude && git checkout HEAD~1 -- settings.json)',
                    '("popd" && cp /tmp/x settings.json)', "env --ch=.claude cp /tmp/x settings.json",
                    "env --chd .claude cp /tmp/x settings.json", "env --c=.claude cp /tmp/x settings.json",
                    "env -vC .claude cp /tmp/x settings.json", "env -iC.claude cp /tmp/x settings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("(cd src && npm test)", "env -i ls", "env --unset=X ls"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


if __name__ == "__main__":
    unittest.main()
