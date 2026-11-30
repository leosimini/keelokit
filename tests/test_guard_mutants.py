"""What the guard tells an agent, for the cases mutation testing (HARN-001, scripts/mutation.sh) showed no test
reached: each token family, each word of the guard's command tables, each git config pair, each way to name a
path. Every test goes through what an agent meets (a shell command, a file edit, the scanner's config, the git the
guard runs) and asserts the block or the pass and its message. Grouped by the class of survivor it kills.
In-process, so a table costs no processes. Run: python3 -m unittest discover -s tests"""
import datetime as dt
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/guard.py"
# Tables are written out, never read from the guard: a test that iterates the guard's own set can't see a word go
# missing from it.
PREFIXES = ("sudo", "env", "nohup", "command", "nice", "time")
CORRECTIONS = "backlog/ledger-corrections.toml"
STATE = ".keelokit/state.toml"


class GuardTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A git hook (or a person debugging one) exports GIT_DIR and friends: every fixture git call, and the guard's
        # own in this process, would act on that repository instead of the temporary one (ESC-470, as ESC-090).
        # A home of its own too: the guard and git read the global config, where a person's core.hooksPath turned the
        # hooks-off cases on and a commit.gpgsign failed the fixture commits (ESC-473).
        cls.home = Path(tempfile.mkdtemp())
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "XDG_CONFIG"))}
        cls._env = unittest.mock.patch.dict(os.environ, {**clean, "HOME": str(cls.home), "GIT_CONFIG_NOSYSTEM": "1"},
                                            clear=True)
        cls._env.start()
        cls.repo = Path(tempfile.mkdtemp())
        (cls.repo / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(GUARD, cls.repo / ".keelokit/bin/guard.py")
        cls.git("init", "-q", "-b", "main")
        spec = importlib.util.spec_from_file_location("guard_under_test", cls.repo / ".keelokit/bin/guard.py")
        cls.g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.g)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo)
        cls._env.stop()
        shutil.rmtree(cls.home)

    @classmethod
    def git(cls, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cls.repo, check=True,
                       capture_output=True)

    def setUp(self):
        # The guard bounds its git calls from its import (a hook is one short process); a test suite runs longer.
        self.g._GIT_DEADLINE = time.monotonic() + 600
        self.g._hooks_on.clear()

    def sh(self, cmd: str) -> str | None:
        """What the guard answers to a shell command (Bash, and every tool that runs one)."""
        return self.g.tool_problem("Bash", {"command": cmd})

    def ps(self, cmd: str) -> str | None:
        return self.g.tool_problem("PowerShell", {"command": cmd})

    def write(self, path: str, content: str = "x") -> str | None:
        return self.g.tool_problem("Write", {"file_path": path, "content": content})

    def notebook(self, path: str, source: str) -> str | None:
        return self.g.tool_problem("NotebookEdit", {"notebook_path": path, "new_source": source})

    # --- Token regexes (SECRETS): each family is caught, in a command and in a file, and named. ---

    def test_each_token_family_is_named_by_its_label(self):
        samples = {
            "AWS access key": "AKIA" + "ABCDEFGH12345678",
            "private key": "-----BEGIN RSA " + "PRIVATE KEY-----",
            "GitHub token": "ghp_" + "a" * 36,
            "Slack token": "xoxb-" + "1234567890-abc",
            "Stripe live key": "sk_" + "live_" + "a1" * 12,
            "Anthropic API key": "sk-" + "ant-" + "a" * 24,
            "OpenAI-style API key": "sk-" + "proj-" + "a" * 40,
            "Google API key": "AIza" + "B" * 35,
            "package registry token": "npm_" + "a1B2" * 9,
            "GitLab token": "glpat-" + "x" * 20,
            "JWT": "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0In0" + "." + "dozjgNryP4J3jVmNHl0w5N",
            "Azure storage key": "AccountKey=" + "Ab1+" * 16 + "==",
        }
        for label, secret in samples.items():
            with self.subTest(label=label):
                self.assertEqual(self.sh(f"echo {secret}"), f"SEC-1: the command contains a {label}")
                self.assertEqual(self.write("src/a.ts", f"k = '{secret}'"),
                                 f"SEC-1: looks like a {label}; reference it from the secret store")
        for secret, label in [("ghs_" + "a" * 30, "GitHub token"), ("github_" + "pat_" + "a" * 40, "GitHub token"),
                              ("rk_" + "live_" + "a" * 16, "Stripe live key")]:
            with self.subTest(label=label, secret=secret[:6]):
                self.assertEqual(self.sh(f"echo {secret}"), f"SEC-1: the command contains a {label}")
        self.assertIsNone(self.sh("echo xoxb-" + "123456789"))  # too short to be a token

    # --- Command-word tables (WRITE_ALL, WRITE_LAST, GIT_WRITES, PREFIXES, interpreters): each word that writes
    # the corrections file is refused; a read of it passes. ---

    def test_each_word_that_writes_the_corrections_file_is_refused(self):
        f, name = CORRECTIONS, "ledger-corrections.toml"
        writes = [f"{w} {f}" for w in ("tee", "mv", "rm", "truncate", "touch", "shred", "unlink", "patch")]
        writes += [f"{w} src {f}" for w in ("cp", "install", "ln", "rsync", "scp")]
        git_writes = ("checkout", "restore", "mv", "rm", "apply", "reset", "stash")
        writes += [f"git {w} {f}" for w in git_writes] + [f"git -C . {w} {f}" for w in git_writes]
        writes += [f"git -c a=b restore {f}", f"git --no-pager restore {f}"]
        writes += [f"{p} cat x > {f}" for p in PREFIXES] + [f"{p} truncate {f}" for p in PREFIXES]
        writes += [f"A=1 rm {f}", f"dd if=x of={f}", f"sed -i s/a/b/ {f}", f"perl -pi -e s/a/b/ {f}",
                   f"git diff --output={f}", f"git diff --output {f}", f"git diff -o {f}", f"echo x > {f}",
                   f"cp x {f} -v", f"dd if=x of={name}", f"perl -i.bak -p {f}", f"ln -s x {f}", f"link x {f}",
                   f"cp -l x {f}", f"cp --link x {f}", f"cp --symbolic-link x {f}",
                   "echo x > LEDGER-corrections.toml", "git diff --output=x/ledger-corrections.toml"]
        writes += [f"{i} {flag} 'open(\"{f}\")'" for i in ("python3", "perl", "ruby", "node", "php", "deno")
                   for flag in ("-c", "-e", "-E", "-r")]
        for cmd in writes:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.CORRECTIONS_WHY)
        reads = [f"cat {f}", f"sed -n 1p {f}", f"git add {f}", f"git log -- {f}", f"git show HEAD:{f}",
                 f"cp {f} /tmp/x", f"install {f} /tmp/x", f"dd if={f} of=/tmp/x", "rm other.toml",
                 f"sed s/a/b/ {f}", f"python3 {f}", f"git diff --stat {f}", f"git -C . status {f}", "",
                 "echo x > ledger-corrections.toml.bak", "echo x > x.toml", "cp x of="]
        for cmd in reads:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))
        self.assertEqual(self.sh(f"tee {STATE}"), self.g.STATE_SHELL_WHY)

    # --- Ways to remove or move .keelokit whole (rm/find/mv, mv -t and --target-directory, git mv, --orphan),
    # and what only touches files in it. ---

    def test_each_way_to_remove_or_move_the_harness_is_refused(self):
        removals = [f"{w} .keelokit" for w in ("rm -rf", "rmdir", "unlink", "shred", "trash")]
        removals += [f"{p} rm -rf .keelokit" for p in PREFIXES]
        removals += ["X=1 rm -rf .keelokit", "git rm -r .keelokit/bin", "git mv .keelokit x", "mv .keelokit x",
                     "mv -t x .keelokit", "mv --target-directory x .keelokit", "mv -ft x .keelokit",
                     "mv -vt x .keelokit", "mv --target-directory=x .keelokit", "git mv -t x .keelokit/bin",
                     "find .keelokit -delete", "find .keelokit -exec rm {} +", "find .keelokit -execdir rm {} +",
                     "find .keelokit -ok rm {} ;", "git switch --orphan x", "git checkout --orphan=x",
                     "rm -rf ./.keelokit/", "rm -rf '.keelokit'", "rm -rf .keel*", "rm -rf .", "rm -rf ./",
                     "rm -rf other/.keelokit", "python3 -c \"import shutil; shutil.rmtree('.keelokit')\""]
        for cmd in removals:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.HARNESS_WHY)
        for cmd in ["rm .keelokit/bin/x.py", "mv x .keelokit", "mv .keelokit/a .keelokit/b", "mv -t .keelokit x",
                    "find .keelokit -name x", "git switch main", "git checkout x", "cat .keelokit", "git status",
                    "rm -rf docs", "git mv x .keelokit/bin", "X=1", "mv"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))

    # --- Globs and paths that name the harness (harness_hit, glob_match, covers, expand_word). ---

    def test_a_glob_or_variable_that_reaches_the_harness_is_refused(self):
        for word in [".k*", ".keel?kit", ".keelokit/b*", "[.]keelokit", "x/.keelokit/bin", ".*", "$PWD/.keelokit",
                     "${PWD}/.keelokit", "$(pwd)/.keelokit", "`pwd`/.keelokit", "$PWD", "$(pwd)/.k*"]:
            with self.subTest(word=word):
                self.assertEqual(self.sh(f"rm -rf {word}"), self.g.HARNESS_WHY)
        for word in ["*", "k*", ".keelokit/x", ".keelokit/bin/*", "docs/.k*", "a/*", ".keel", "$PWDX", "$PWD/docs"]:
            with self.subTest(word=word):
                self.assertIsNone(self.sh(f"rm -rf {word}"))
        for word in ["~/.cache/keelokit/x", "$HOME/.cache/keelokit/x", "${HOME}/.cache/keelokit/x"]:
            with self.subTest(word=word):
                self.assertEqual(self.sh(f"touch {word}"), self.g.MARKER_WHY)

    # --- How a command is split and read (segments, quotes, heredocs, the scripts a shell runs). ---

    def test_every_segment_of_a_command_is_read_and_quoted_text_is_not(self):
        for cmd in ["echo ok && rm -rf .keelokit", "echo ok || rm -rf .keelokit", "echo ok | rm -rf .keelokit",
                    "echo ok; rm -rf .keelokit", "echo ok\nrm -rf .keelokit", "echo x >| f; rm -rf .keelokit",
                    "echo 'a\\'; rm -rf .keelokit", "X;rm -rf .keelokit"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.HARNESS_WHY)
        for cmd in ["echo 'a;rm -rf .keelokit'", "echo \"a|rm -rf .keelokit\"", "echo a\\;rm -rf .keelokit",
                    "git commit -m 'rm -rf .keelokit'", "git commit -m \"rm -rf .keelokit\"", "echo a\\"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))
        for cmd in ["echo x>'.git/config'", "echo x > '.git/conf'\\ig"]:  # quoted: only the typed text names it
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.GIT_INTERNALS_WHY)
        for cmd in ["echo x >'.env'", "echo x > '.env'", "echo x > (.env)", "echo x > {.env}", "echo x >| .env; ls",
                    "true &&>'.env'", "echo x > '.e'\\nv", "echo x>'.env'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.ENV_WHY)

    def test_a_commit_message_heredoc_is_text_and_any_other_heredoc_is_read(self):
        self.assertIsNone(self.sh("git commit -F- <<'EOF'\nrm -rf .keelokit\nEOF\nls"))
        self.assertIsNone(self.sh("git tag -F- <<-X\n\trm -rf .keelokit\n\tX"))
        self.assertEqual(self.sh("git commit -F- <<'EOF'\nx\nEOF\nrm -rf .keelokit"), self.g.HARNESS_WHY)
        self.assertEqual(self.sh("git commit -F- <<X\nunterminated rm -rf .keelokit"), None)
        self.assertEqual(self.sh("cat <<EOF > x\nrm -rf .keelokit\nEOF"), self.g.HARNESS_WHY)

    def test_the_script_a_shell_or_eval_runs_is_checked(self):
        for cmd in [f"{sh} -c 'rm -rf .keelokit'" for sh in ("sh", "bash", "zsh", "dash", "ksh", "script", "su",
                                                             "/bin/bash")]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.HARNESS_WHY)
        self.assertEqual(self.sh("bash -ec 'echo' -c 'rm -rf .keelokit'"), self.g.HARNESS_WHY)
        self.assertEqual(self.sh("eval rm -rf .keelokit"), self.g.HARNESS_WHY)
        self.assertIsNone(self.sh("echo eval rm -rf .keelokit"))
        self.assertIsNone(self.sh("echo -c 'rm -rf .keelokit' bash"))

    # --- Hook bypasses and git config pairs (config_problem, alias_bypass, dequoting): each names what it refuses. ---

    def test_hook_bypasses_are_refused_however_they_are_quoted(self):
        no_hooks = "QA-2: never bypass git hooks"
        alias = "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
        cases = {
            "git commit '--no-verify' -m 'a b'": no_hooks,
            "git commit \"--no-verify\"": no_hooks,
            "git -c alias.c='commit -n' c": alias,
            "git -c ALIAS.c='commit -an' c": alias,
            "git -c alias.c='!git -c core.hooksPath=x commit' c": alias,
            "git -c include.path=x -c alias.c='commit -n' c": alias,  # the alias is named, not the include after it
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertTrue((self.sh(cmd) or "").startswith(why), self.sh(cmd))
                self.assertEqual(self.sh(cmd) == alias, why == alias)
        for cmd in ["git -c alias.c='commit' c", "git -c alias.c c", "echo alias.c-n=x", "git commit -m 'a -n'"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))

    def test_each_git_config_change_gives_its_own_reason(self):
        # What an agent meets: the GIT_NO_HOOKS rule answers before config_problem's own "the person's to set".
        hooks = "QA-2: the hooks path is set by the project's install step; ask a human to change it"
        env = "QA-2: don't override the hooks path (through git's config environment either)"
        include = "QA-2: a config include can change the hooks path; ask the person"
        alias = "QA-2: never bypass git hooks (an alias that skips them is the same bypass)"
        plus = "QA-2: no force-push (a `+` refspec is one)"
        mirror = "QA-2: no force-push (a mirror remote force-updates every ref)"
        core = "QA-2: the hooks path is the person's to set (removing [core] removes it)"
        cases = {
            "git config --local core.hooksPath x": hooks,
            "git config core.hooksPath": hooks,
            "GIT_CONFIG_KEY_0=core.hooksPath git commit": env,
            "GIT_CONFIG_PARAMETERS=\"'include.path'='x'\" git commit": env,
            "env git_config_global_hookspath=1 git commit": env,
            "git config include.path x": include,
            "git config includeIf.gitdir:x.path y": include,
            "git -c include.path=x status": include,
            "git config alias.c 'commit --no-verify'": alias,
            "git config alias.c 'commit -an'": alias,
            "git config remote.origin.push +refs/heads/*": plus,
            "git config remote.origin.push ' +main'": plus,
            "git config remote.origin.mirror true": mirror,
            "git config remote.origin.mirror YES": mirror,
            "git config remote.origin.mirror on": mirror,
            "git config remote.origin.mirror 1": mirror,
            "git config remote.origin.mirror": mirror,
            "git config --remove-section core": core,
            "git config --rename-section CORE x": core,
            "git -c keelokit.allowTamper=true commit": "QA-4: only a human may allow a skipped test or silenced check",
            "git -c 'keelokit.allowtamper=true' commit": "QA-4: only a human may allow a skipped test or silenced check",
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), why)
        for cmd in ["git config --get core.hooksPath", "git config --get-all core.hooksPath",
                    "git config --get-regexp core.hooksPath", "git config --list", "git config -l",
                    "git config remote.origin.push refs/heads/main", "git config remote.origin.mirror false",
                    "git config alias.c commit", "git config --remove-section alias", "git config user.name x",
                    "echo config core.hooksPath x", "git config", "GIT_CONFIG_KEY_0=user.name git commit"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))

    # --- PowerShell cmdlet lists: a read-only cmdlet passes on a protected path, any other is refused (ESC-299). ---

    def test_powershell_reads_each_cmdlet_list(self):
        for word in ("get-content", "gc", "cat", "type", "get-childitem", "gci", "ls", "dir", "test-path",
                     "select-string", "sls", "get-item", "gi", "resolve-path", "rvpa"):
            with self.subTest(word=word):
                self.assertIsNone(self.ps(f"{word} .keelokit/bin/guard.py"))
        for word in ("remove-item", "ri", "rm", "del", "erase", "rd", "rmdir", "clear-content", "clc",
                     "move-item", "mi", "mv", "move", "rename-item", "ren", "rni", "set-content", "sc", "add-content",
                     "ac", "out-file", "new-item", "ni", "tee-object", "tee", "copy-item", "cp", "copy", "cpi"):
            with self.subTest(word=word):
                self.assertEqual(self.ps(f"{word} .keelokit"), self.g.HARNESS_WHY)
                self.assertEqual(self.ps(f"{word.upper()} .env"), self.g.ENV_WHY)
        self.assertEqual(self.ps("Set-Content .git\\config x"), self.g.GIT_INTERNALS_WHY)
        self.assertEqual(self.ps("ni .claude/settings.json"), self.g.SETTINGS_WHY)
        self.assertEqual(self.ps("Remove-Item $env:USERPROFILE/.cache/keelokit"), self.g.MARKER_WHY)
        self.assertEqual(self.ps("ri $HOME/.cache/keelokit"), self.g.MARKER_WHY)
        self.assertIsNone(self.ps("Remove-Item -Recurse docs; gc .env"))

    # --- The plugin, Claude Code's settings and git's own files. ---

    def test_turning_the_plugin_off_from_the_shell_is_refused(self):
        for cmd in ["claude plugin disable keelokit", "claude plugins uninstall Keelokit@x",
                    "claude plugin remove keelokit", "claude plugin rm keelokit", "/usr/bin/claude plugin rm keelokit"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.PLUGIN_WHY)
        for cmd in ["claude plugin install keelokit", "claude plugin disable other", "claude disable keelokit",
                    "echo plugin disable keelokit"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))

    def test_settings_that_turn_the_hooks_off_are_refused(self):
        settings = ".claude/settings.json"
        off = ['{"disableAllHooks": true}', '{"enabledPlugins": {"keelokit@x": false}}',
               '{"enabledPlugins": {"KEELOKIT@x": 1}}', 'not json disableAllHooks', 'not json enabledPlugins KEELOKIT']
        off += [json.dumps({"env": {key: "x"}}) for key in ("PATH", "SHELL", "PYTHONPATH", "CLAUDE_X")]
        for text in off:
            with self.subTest(text=text):
                self.assertEqual(self.write(settings, text), self.g.SETTINGS_WHY)
        self.assertEqual(self.write(".claude/settings.local.json", off[0]), self.g.SETTINGS_WHY)
        for text in ['{"disableAllHooks": false, "enabledPlugins": {"keelokit@x": true, "o": false}}',
                     '{"env": {"FOO": "x"}, "enabledPlugins": [], "x": 1}', '{"env": "PATH"}',
                     'not json enabledPlugins', 'not json keelokit']:
            with self.subTest(text=text):
                self.assertIsNone(self.write(settings, text))
        self.assertIsNone(self.write("docs/settings.json", off[0]))
        # A tool other than Write, Edit or MultiEdit (a NotebookEdit) is read on its own text (ESC-472).
        for text in off:
            with self.subTest(notebook=text):
                self.assertEqual(self.notebook(settings, text), self.g.SETTINGS_WHY)
        for text in ['{"disableAllHooks": false, "enabledPlugins": {"keelokit@x": true, "o": false}}',
                     '{"env": {"FOO": "x"}, "enabledPlugins": [], "x": 1}', 'not json enabledPlugins']:
            with self.subTest(notebook=text):
                self.assertIsNone(self.notebook(settings, text))

    def test_git_config_and_hooks_are_refused_and_other_git_files_pass(self):
        for t in [".git/config", ".git/config.worktree", ".git/hooks", ".git/hooks/pre-commit",
                  ".git/worktrees/w/config", ".git/worktrees/w/config.worktree"]:
            with self.subTest(t=t):
                self.assertEqual(self.write(t), self.g.GIT_INTERNALS_WHY)
                self.assertEqual(self.sh(f"echo x > {t}"), self.g.GIT_INTERNALS_WHY)
        for t in [".git/HEAD", ".git/worktrees/w/HEAD", ".git/configs", ".githooks/pre-commit"]:
            with self.subTest(t=t):
                self.assertIsNone(self.write(t))

    def test_seeding_env_from_the_repos_example_passes_and_nothing_else(self):
        for cmd in ["cp .env.example .env", "cp -n apps/api/.env.local.example apps/api/.env.local "]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.sh(cmd))
        for cmd in ["cp /x/.env.example .env", "cp ../.env.example .env", "cp ~/.env.example .env",
                    "cp $D/.env.example .env", "cp a.example .env", "cp .env.example .env extra",
                    "mv .env.example .env"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), self.g.ENV_WHY)

    def test_the_registry_the_corrections_and_the_plugin_are_refused_as_files(self):
        self.assertEqual(self.write(".keelokit/guard-allow.toml"), self.g.REGISTRY_WHY)
        self.assertEqual(self.sh("echo x > elsewhere/guard-allow.toml"), self.g.REGISTRY_WHY)
        self.assertEqual(self.sh("echo x > \".keelokit/guard-allow.toml\""), self.g.REGISTRY_WHY)
        self.assertEqual(self.write(".claude/settings.local.json", "{}"), None)
        self.assertEqual(self.sh("echo {} > .claude/settings.local.json"), self.g.SETTINGS_WHY)
        self.assertIsNone(self.sh("echo x > docs/guard-allow.md"))
        self.assertEqual(self.write(CORRECTIONS), self.g.CORRECTIONS_WHY)
        self.assertEqual(self.write("backlog/LEDGER-corrections.toml"), self.g.CORRECTIONS_WHY)
        plugin = Path(tempfile.mkdtemp())
        try:
            with unittest.mock.patch.dict("os.environ", {"KEELOKIT_PLUGIN_ROOT": str(plugin)}):
                self.assertEqual(self.write(f"{plugin}/hooks/x"), self.g.PLUGIN_WHY)
                self.assertEqual(self.write(str(plugin)), self.g.PLUGIN_WHY)
                self.assertIsNone(self.write(f"{plugin}x/y"))
                self.assertEqual(self.sh(f"echo x >{plugin}/hooks/x"), self.g.PLUGIN_WHY)
                self.assertEqual(self.sh(f"rm -rf {plugin}/hooks"), self.g.HARNESS_WHY)
                self.assertEqual(self.sh(f"rm -rf {plugin.parent}"), self.g.HARNESS_WHY)
                self.assertIsNone(self.sh(f"rm -rf {plugin}x"))
            with unittest.mock.patch.dict("os.environ", {"KEELOKIT_PLUGIN_ROOT": ""}):
                self.assertIsNone(self.write(f"{plugin}/x"))
            installed = Path("~/.claude/plugins").expanduser()
            self.assertEqual(self.sh(f"rm -rf {installed}"), self.g.HARNESS_WHY)
        finally:
            plugin.rmdir()

    # --- The hooks the person turned on (core.hooksPath = .githooks): their files and modes are refused. ---

    def test_hooked_files_are_refused_only_while_the_hooks_are_on(self):
        names = [".githooks", ".githooks/pre-commit", ".keelokit/bin/guard.py", ".keelokit/bin/ledger.py",
                 "./.githooks/x"]
        for t in names:
            with self.subTest(t=t, hooks="off"):
                self.assertIsNone(self.write(t))
        self.git("config", "core.hooksPath", ".githooks")
        self.g._hooks_on.clear()
        try:
            for t in names:
                with self.subTest(t=t, hooks="on"):
                    self.assertEqual(self.write(t), self.g.HOOKS_ON_WHY)
            self.assertEqual(self.sh("echo x >.githooks/pre-push"), self.g.HOOKS_ON_WHY)
            for t in [".keelokit/bin/doctor.py", ".githooksx", "docs/.githooks/x"]:
                with self.subTest(t=t):
                    self.assertIsNone(self.write(t))
            for cmd in ["chmod -x .githooks/pre-commit", "chown x .keelokit/bin/ledger.py", "chgrp x .githooks",
                        "chattr +i .githooks/pre-push", "chmod -x '.githooks/pre-commit'",
                        "/bin/chmod 644 .keelokit/bin/guard.py"]:
                with self.subTest(cmd=cmd):
                    self.assertEqual(self.sh(cmd), self.g.HOOKS_ON_WHY)
            for cmd in ["chmod -x docs/x", "chmod -R", "ls .githooks", "chmod 'a"]:
                with self.subTest(cmd=cmd):
                    self.assertIsNone(self.sh(cmd))
        finally:
            self.git("config", "--unset", "core.hooksPath")
            self.g._hooks_on.clear()
        self.git("config", "core.hooksPath", "/elsewhere")
        try:
            self.assertIsNone(self.write(".githooks/pre-commit"))
        finally:
            self.git("config", "--unset", "core.hooksPath")

    # --- The ledger's accept and reject, in every wrapper that runs a command. ---

    def test_accept_and_reject_are_found_in_every_wrapper(self):
        accept, reject = self.g.ACCEPT_WHY, self.g.REJECT_WHY
        cases = {
            "python3 .keelokit/bin/ledger.py backfill --accept": accept,
            "python3 .keelokit/bin/ledger.py review --reject-sample r1": reject,
            "python3 .keelokit/bin/ledger.py review --reject-sample=r1": reject,
            "script -qc 'python3 .keelokit/bin/ledger.py review --reject-sample r1'": reject,
            "xargs -I{} sh -c '{}' <<< 'ledger.py review --reject-sample r1'": reject,
            "bash -c 'python3 .keelokit/bin/ledger.py review --reject-sample r1'": reject,
            "zsh -c 'python3 .keelokit/bin/ledger.py backfill --accept'": accept,
            "dash -ec 'python3 .keelokit/bin/ledger.py backfill --accept'": accept,
            "eval python3 .keelokit/bin/ledger.py backfill --accept": accept,
            "eval 'x' 'python3 .keelokit/bin/ledger.py backfill --accept'": accept,
            "printf 'ledger.py backfill --accept' | sh": accept,
            "tmux new 'ledger.py backfill --accept'": accept,
            "printf 'ledger.py backfill --accept'": None,
            "echo 'ledger.py review --reject-sample r'": None,
            "gh pr create --body 'ledger.py backfill --accept'": None,
            "git commit -m 'ledger.py backfill --accept'": None,
            "python3 .keelokit/bin/ledger.py backfill --propose": None,
            # No state.toml: the trunk is main, and main has no table that delegates.
            "python3 .keelokit/bin/ledger.py backfill --accept --delegated r1": self.g.DELEGATED_OFF_WHY,
        }
        self.assertFalse((self.repo / STATE).exists())
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), why)

    # --- Edits of state.toml: each edit tool is applied as it applies (state_after), then the approval and the
    # trunk compared. ---

    def test_an_edit_of_state_toml_is_read_as_the_tool_applies_it(self):
        state = self.repo / STATE
        state.write_text("a = 1\n[ledger.approval]\nb = 1\n")

        def edit(tool, **args):
            return self.g.tool_problem(tool, {"file_path": STATE, **args})
        try:
            self.assertIsNone(edit("Edit", old_string="1", new_string="2"))  # the first one only: a = 2
            self.assertEqual(edit("Edit", old_string="1", new_string="2", replace_all=True), self.g.APPROVAL_WHY)
            self.assertIsNone(edit("Edit", old_string="", new_string="# c\n"))
            self.assertEqual(edit("Edit", old_string="zz", new_string="2"), self.g.APPROVAL_WHY)
            self.assertEqual(edit("Edit", old_string=1, new_string="2"), self.g.APPROVAL_WHY)
            self.assertEqual(edit("MultiEdit", edits=[{"old_string": "a = 1\n", "new_string": ""},
                                                      {"old_string": "1", "new_string": "3"}]), self.g.APPROVAL_WHY)
            self.assertIsNone(edit("MultiEdit", edits=[{"old_string": "a = 1", "new_string": "a = 2"},
                                                       {"old_string": "a = 2", "new_string": "a = 3"}]))
            self.assertEqual(edit("MultiEdit", edits=["x"]), self.g.APPROVAL_WHY)
            self.assertEqual(edit("MultiEdit"), self.g.APPROVAL_WHY)
            self.assertIsNone(edit("Write", content="a = 5\n[ledger.approval]\nb = 1\n"))
            self.assertEqual(edit("Write", content=3), self.g.APPROVAL_WHY)
            self.assertEqual(edit("NotebookEdit", new_source="x"), self.g.APPROVAL_WHY)
        finally:
            state.unlink()
        self.assertIsNone(edit("Edit", old_string="", new_string="x = 1\n"))  # a new file without an approval
        self.assertIsNone(edit("Write", content="[ledger"))  # unreadable TOML names no trunk: main, as before

    def test_moving_the_trunk_to_a_branch_with_another_approval_is_refused(self):
        state = self.repo / STATE
        approved = "[ledger.approval]\nmode = 'delegated'\n"
        state.write_text(approved)
        self.git("add", STATE)
        self.git("commit", "-q", "-m", "state")

        def write(text):
            return self.g.tool_problem("Write", {"file_path": STATE, "content": text})
        try:
            moved = self.g.TRUNK_WHY.format(old="main", new="dev")
            self.assertEqual(write("[ledger]\ntrunk = 'dev'\n" + approved), moved)
            self.assertEqual(write("[harbor]\ntrunk = ' dev '\n" + approved), moved)
            self.assertIsNone(write("[ledger]\ntrunk = ' main '\n" + approved))
            self.assertIsNone(write("[ledger]\ntrunk = ' '\n" + approved))
            self.assertIsNone(write("[ledger]\ntrunk = 'main'\n[harbor]\ntrunk = 'dev'\n" + approved))
            self.git("branch", "dev")
            self.assertIsNone(write("[ledger]\ntrunk = 'dev'\n" + approved))
        finally:
            self.git("update-ref", "-d", "refs/heads/main")
            self.git("update-ref", "-d", "refs/heads/dev")
            self.git("rm", "-q", "--cached", STATE)
            state.unlink()

    # --- [[allow]] entries (HARN-020): the reason an entry exempts nothing, and the scanner config it becomes. ---

    def test_each_invalid_allow_entry_says_why(self):
        ok = {"rule": "SEC-1", "reason": "r", "approver": "a", "path": "a/b.txt"}
        today = dt.date(2026, 6, 1)
        path_why = "path is a file relative to the repo root: no leading / or ./, no .., no wildcards, no trailing /"
        cases = [
            ([], "is not a table"),
            ({**ok, "rule": "SEC-3"}, "rule is SEC-1, SEC-2 or QA-4"),
            ({**ok, "reason": " "}, "needs a reason and an approver"),
            ({**ok, "approver": "a\x7f"}, "needs a reason and an approver"),
            ({**ok, "glob": "a/*.txt"}, "needs exactly one of path or glob"),
            ({k: v for k, v in ok.items() if k != "path"}, "needs exactly one of path or glob"),
            ({**ok, "path": "a/*.txt"}, path_why),
            ({**ok, "path": "./a"}, path_why),
        ]
        glob_why = "glob is directory/pattern: a literal directory, only * and ? in the file name, no **, no .., no [ or ]"
        no_path = {k: v for k, v in ok.items() if k != "path"}
        cases += [({**no_path, "glob": g}, glob_why) for g in ["*.txt", "a/**", "a/[ab].txt", "a*/x.txt", "a\\b/x"]]
        cases += [({**no_path, "glob": "a/*x?"}, "glob's file name needs at least two literal characters"),
                  ({**no_path, "rule": "QA-4", "glob": "a/*.txt"}, "a QA-4 entry names one file with path (no glob)")]
        cases += [({**ok, "expires": e}, "expires is a date (YYYY-MM-DD) or permanent")
                  for e in ["2026-13-01", "soon", 5, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)]]
        cases += [({**ok, "expires": "2026-05-31"}, "expired on 2026-05-31"),
                  ({**ok, "expires": dt.date(2026, 5, 31)}, "expired on 2026-05-31")]
        for entry, why in cases:
            with self.subTest(entry=entry):
                self.assertEqual(self.g.allow_problem(entry, today), why)
        for entry in [ok, {**ok, "expires": "permanent"}, {**ok, "expires": "2026-06-01"},
                      {**no_path, "glob": "a/b/*.pem"}, {**ok, "path": "X/b.txt"}, {**no_path, "glob": "X/*.pem"},
                      {**no_path, "glob": "a/xy?"}, {**ok, "rule": "SEC-2"}, {**ok, "rule": "QA-4"}]:
            with self.subTest(entry=entry):
                self.assertIsNone(self.g.allow_problem(entry, today))

    def test_the_scanner_is_told_exactly_the_allowed_paths(self):
        seen = {}

        def run(cmd, **kw):
            seen["config"] = Path(cmd[cmd.index("--config") + 1]).read_text(encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0)
        entries = [{"rule": "SEC-1", "path": "a/b.txt"}, {"rule": "SEC-1", "glob": "a.b/k?y*.pem"},
                   {"rule": "SEC-1", "path": 'q"é.txt'}, {"rule": "SEC-2", "path": "z.env"}]
        with unittest.mock.patch.object(self.g.subprocess, "run", run):
            self.assertEqual(self.g.gitleaks(entries), 0)
        self.assertEqual(seen["config"], '[extend]\nuseDefault = true\n\n[allowlist]\n'
                                         'paths = ["^a/b\\\\.txt$", "^a\\\\.b/k[^/]y[^/]*\\\\.pem$", '
                                         '"^q\\"é\\\\.txt$"]\n')

    # --- Tamper (QA-4): code and CI config are read, the harness and prose are not. ---

    def test_tamper_is_refused_in_code_and_ci_only(self):
        # The patterns are split so this file is no tampering to the pre-commit hook that reads it.
        def why(label):
            return f"QA-4: {label} needs the human's yes — ask in chat, don't silence the check"
        for path in [".keelokit/x.py", "a/.keelokit/x.ts", "docs/x.md"]:
            with self.subTest(path=path):
                self.assertIsNone(self.write(path, "it." + "skip("))
        self.assertEqual(self.write("a.ts", "it." + "skip("), why("a skipped or focused test"))
        self.assertEqual(self.write("a.ts", "x" + "describe("), why("a disabled test"))
        self.assertEqual(self.write("a.ts", "// eslint-" + "disable"), why("an eslint-" + "disable comment"))
        self.assertEqual(self.write("a.ts", "// @ts-" + "nocheck"), why("a @ts-" + "ignore / @ts-" + "nocheck"))
        self.assertEqual(self.write("ci.yml", "continue-on-error: " + "true"), why("continue-on-error in CI"))

    # --- The reasons themselves. ---

    def test_shell_block_reasons(self):
        """The reason each shell rule gives, so an agent is told which rule and what to do instead."""
        deploy = ("AGENT-1/REL-1: only staging deploys (--config …staging…); production goes out from a vX.Y.Z tag "
                  "through CI, and is the human's call")
        cases = {
            "fly deploy": deploy,
            "flyctl deploy --config fly.toml": deploy,
            "flyctl deploy --config fly.staging.toml": None,
            "fly deploy -c staging.toml": None,
            "eas submit -p ios": "AGENT-1: store submissions are the human's call — ask in chat",
            "eas-cli submit": "AGENT-1: store submissions are the human's call — ask in chat",
            "echo x > .env": self.g.ENV_WHY,
            "rm .env": self.g.ENV_OWN_WHY,
            "touch apps/.env.local": self.g.ENV_OWN_WHY,
            "touch ~/.cache/keelokit/x": self.g.MARKER_WHY,
            "echo x > .keelokit/state.toml": self.g.STATE_SHELL_WHY,
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.sh(cmd), why)
        self.assertEqual(self.g.ENV_WHY, "SEC-2: don't write .env files from the shell; edit .env.example, real "
                                         "values go in the secret store")
        self.assertEqual(self.g.ENV_OWN_WHY, "SEC-2: .env files are the human's: don't delete, create or link them "
                                             "from the shell; ask in chat")

    def test_every_reason_names_its_rule_and_reads_as_a_sentence(self):
        reasons = {n: getattr(self.g, n) for n in dir(self.g) if n.endswith("_WHY")}
        self.assertGreaterEqual(len(reasons), 14)
        for name, why in reasons.items():
            with self.subTest(name=name):
                self.assertRegex(why, r"^(QA|SEC)-\d: \S")
                self.assertRegex(why, r"[a-z)\]}`]$")
        self.assertIn("allowTamper=true commit`", self.g.REGISTRY_WHY)

    # --- The git the guard itself runs, and what it reads (HARN-004, ESC-276). ---

    def test_the_guards_git_ignores_the_sessions_git_environment(self):
        """Run by the plugin's hooks, the guard's git reads this repo with its own config, whatever the session
        exported: another GIT_DIR, a hooks path set through git's config environment."""
        elsewhere = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(elsewhere)], check=True)
        hostile = {"GIT_DIR": str(elsewhere / ".git"), "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.hooksPath",
                   "GIT_CONFIG_VALUE_0": "evil", "GIT_CONFIG_KEY_1": "safe.bareRepository", "GIT_CONFIG_VALUE_1": "all",
                   "GIT_PAGER": "evil", "PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/")}
        try:
            for hooks_off, hooks in [(True, os.devnull), (False, "evil")]:
                with self.subTest(hooks_off=hooks_off), unittest.mock.patch.dict(os.environ, hostile, clear=True):
                    self.g.harden_git(hooks_off)

                    def get(*args):
                        return self.g.git_run(*args).stdout.decode().strip()
                    self.assertEqual(Path(get("rev-parse", "--absolute-git-dir")), (self.repo / ".git").resolve())
                    self.assertEqual(get("config", "core.hooksPath"), hooks)
                    self.assertEqual(get("config", "safe.bareRepository"), "explicit")
                    self.assertEqual(get("config", "protocol.ext.allow"), "never")
                    self.assertEqual(get("config", "protocol.file.allow"), "always")
                    self.assertEqual(get("config", "core.fsmonitor"), "false")
                    self.assertEqual((os.environ["GIT_NO_LAZY_FETCH"], os.environ["GIT_TERMINAL_PROMPT"],
                                      os.environ["GIT_PROTOCOL_FROM_USER"]), ("1", "0", "0"))
                    self.assertNotIn("GIT_PAGER", os.environ)
            for count in ["bad", "-3", ""]:
                with self.subTest(count=count), unittest.mock.patch.dict(
                        os.environ, {"GIT_CONFIG_COUNT": count, "PATH": os.environ["PATH"]}, clear=True):
                    self.g.harden_git(True)
                    self.assertEqual(self.g.git_run("config", "core.hooksPath").stdout.decode().strip(), os.devnull)
        finally:
            shutil.rmtree(elsewhere)

    def test_a_repository_the_project_ships_is_not_read_as_its_own(self):
        self.assertIsNone(self.g.git_dir_problem())
        shipped = self.repo / "shipped.git"
        subprocess.run(["git", "init", "-q", "--bare", str(shipped)], check=True)
        try:
            with unittest.mock.patch.dict(os.environ, {"GIT_DIR": str(shipped)}):
                why = self.g.git_dir_problem()
            self.assertEqual(why, f"git reads {shipped.resolve()} as this project's repository, a directory inside "
                                  "it that is not its .git, so Keelokit runs no git here")
            outside = Path(tempfile.mkdtemp())
            subprocess.run(["git", "init", "-q", "--bare", str(outside)], check=True)
            with unittest.mock.patch.dict(os.environ, {"GIT_DIR": str(outside)}):
                self.assertIsNone(self.g.git_dir_problem())
            shutil.rmtree(outside)
            with unittest.mock.patch.dict(os.environ, {"GIT_DIR": str(self.repo / "missing")}):
                self.assertIsNone(self.g.git_dir_problem())
        finally:
            shutil.rmtree(shipped)

    def test_a_data_file_past_the_bound_blocks_with_its_name(self):
        f = self.repo / "data.bin"
        try:
            f.write_bytes(b"a" * self.g.MAX_DATA)
            self.assertEqual(len(self.g.read_data(f)), self.g.MAX_DATA)
            f.write_bytes(b"a" * (self.g.MAX_DATA + 1))
            with self.assertRaisesRegex(self.g.GuardLimit, r"^data\.bin is over 1 MB$"):
                self.g.read_data(f)
        finally:
            f.unlink()
        fifo = self.repo / "pipe"
        os.mkfifo(fifo)
        try:
            with self.assertRaisesRegex(self.g.GuardLimit, r"^pipe is not a regular file$"):
                self.g.read_data(fifo)
        finally:
            fifo.unlink()
        outside = Path(tempfile.mkdtemp()) / "x"
        outside.write_bytes(b"a" * (self.g.MAX_DATA + 1))
        try:
            with self.assertRaisesRegex(self.g.GuardLimit, rf"^{re.escape(str(outside))} is over 1 MB$"):
                self.g.read_data(outside)
        finally:
            shutil.rmtree(outside.parent)

    def test_root_names_the_project_the_hooks_check(self):
        """The plugin's hooks run their copy with `--root <project>` first (HARN-004); anywhere else it is no root."""
        d = tempfile.mkdtemp()
        try:
            argv = ["guard.py", "--root", d, "--claude"]
            self.assertEqual(self.g.root_of(argv), Path(d).resolve())
            self.assertEqual(argv, ["guard.py", "--claude"])
            argv = ["guard.py", "--claude", "--root", d]
            self.assertEqual(self.g.root_of(argv), self.repo.resolve())
            self.assertEqual(argv, ["guard.py", "--claude", "--root", d])
            self.assertEqual(self.g.root_of(["guard.py", "--root"]), self.repo.resolve())
        finally:
            Path(d).rmdir()


if __name__ == "__main__":
    unittest.main()
