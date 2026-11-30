"""Guard checks that mutation testing (HARN-001, scripts/mutation.sh) showed no test reached: each token family,
each word of the guard's command tables, and the reason a block gives. In-process, so a table costs no processes.
Run: python3 -m unittest discover -s tests"""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "template/.keelokit/bin/guard.py"
# Written out, not read from the guard: a test that iterates the guard's own table can't see a word go missing.
PREFIXES = ("sudo", "env", "nohup", "command", "nice", "time")


class GuardTables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = Path(tempfile.mkdtemp())
        (cls.repo / ".keelokit/bin").mkdir(parents=True)
        shutil.copy(GUARD, cls.repo / ".keelokit/bin/guard.py")
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=cls.repo, check=True)
        spec = importlib.util.spec_from_file_location("guard_under_test", cls.repo / ".keelokit/bin/guard.py")
        cls.g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.g)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo)

    def why(self, cmd: str) -> str | None:
        return self.g.bash_problem(cmd, [])

    def test_each_token_family_is_named_by_its_label(self):
        """SEC-1: every family in SECRETS is caught and the reason names the family."""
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
                self.assertEqual(self.g.secret_in(f"k = '{secret}'"), label)
                self.assertEqual(self.why(f"echo {secret}"), f"SEC-1: the command contains a {label}")
        self.assertEqual(self.g.secret_in("ghs_" + "a" * 30), "GitHub token")
        self.assertEqual(self.g.secret_in("github_" + "pat_" + "a" * 40), "GitHub token")
        self.assertEqual(self.g.secret_in("rk_" + "live_" + "a" * 16), "Stripe live key")
        self.assertIsNone(self.g.secret_in("xoxb-" + "123456789"))  # too short to be a token

    def test_named_write_reads_each_word_of_its_tables(self):
        """QA-4: every command word that writes a file, git's work-tree writers and the prefixes before a command."""
        name = "ledger-corrections.toml"
        f = "backlog/" + name
        writes = [f"{w} {f}" for w in ("tee", "mv", "rm", "truncate", "touch", "shred", "unlink", "patch")]
        writes += [f"{w} src {f}" for w in ("cp", "install", "ln", "rsync", "scp")]
        git_writes = ("checkout", "restore", "mv", "rm", "apply", "reset", "stash")
        writes += [f"git {w} {f}" for w in git_writes] + [f"git -C . {w} {f}" for w in git_writes]
        writes += [f"git -c a=b restore {f}", f"git --no-pager restore {f}"]
        writes += [f"{p} cat x > {f}" for p in PREFIXES] + [f"{p} truncate {f}" for p in PREFIXES]
        writes += [f"A=1 rm {f}", f"dd if=x of={f}", f"sed -i s/a/b/ {f}", f"perl -pi -e s/a/b/ {f}",
                   f"git diff --output={f}", f"git diff --output {f}", f"git diff -o {f}", f"echo x > {f}",
                   f"cp x {f} -v", f"dd if=x of={name}", f"perl -i.bak -p {f}", f"ln -s x {f}", f"link x {f}", f"cp -l x {f}", f"cp --link x {f}", f"cp --symbolic-link x {f}"]
        writes += [f"{i} {flag} 'open(\"{f}\")'" for i in ("python3", "perl", "ruby", "node", "php", "deno")
                   for flag in ("-c", "-e", "-E", "-r")]
        for cmd in writes:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.g.named_write(cmd, name))
        reads = [f"cat {f}", f"sed -n 1p {f}", f"git add {f}", f"git log -- {f}", f"git show HEAD:{f}",
                 f"cp {f} /tmp/x", f"install {f} /tmp/x", f"dd if={f} of=/tmp/x", "rm other.toml",
                 f"sed s/a/b/ {f}", f"python3 {f}", f"git diff --stat {f}", f"git -C . status {f}", ""]
        for cmd in reads:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.g.named_write(cmd, name))

    def test_config_changes_give_their_own_reason(self):
        """QA-2: each git config change the guard refuses names what it refuses, wherever it is made."""
        hooks = "QA-2: the hooks path is the person's to set"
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
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.g.config_problem(cmd), why)
        for cmd in ["git config --get core.hooksPath", "git config --get-all core.hooksPath",
                    "git config --get-regexp core.hooksPath", "git config --list", "git config -l",
                    "git config remote.origin.push refs/heads/main", "git config remote.origin.mirror false",
                    "git config alias.c commit", "git config --remove-section alias", "git config user.name x",
                    "echo config core.hooksPath x", "git config", "GIT_CONFIG_KEY_0=user.name git commit"]:
            with self.subTest(cmd=cmd):
                self.assertIsNone(self.g.config_problem(cmd))

    def test_harness_removal_reads_each_way_to_remove_or_move(self):
        """QA-2 (ESC-282): each command that deletes or moves .keelokit whole, and what only touches files in it."""
        removals = [f"{w} .keelokit" for w in ("rm -rf", "rmdir", "unlink", "shred", "trash")]
        removals += [f"{p} rm -rf .keelokit" for p in PREFIXES]
        removals += ["X=1 rm -rf .keelokit", "git rm -r .keelokit/bin", "git mv .keelokit x", "mv .keelokit x",
                     "mv -t x .keelokit", "mv --target-directory x .keelokit", "mv -ft x .keelokit",
                     "mv --target-directory=x .keelokit", "git mv -t x .keelokit/bin",
                     "find .keelokit -delete", "find .keelokit -exec rm {} +", "find .keelokit -execdir rm {} +",
                     "find .keelokit -ok rm {} ;", "git switch --orphan x", "git checkout --orphan=x",
                     "rm -rf ./.keelokit/", "rm -rf '.keelokit'", "rm -rf .keel*", "rm -rf .", "rm -rf other/.keelokit"]
        for cmd in removals:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.g.harness_removal(cmd))
        for cmd in ["rm .keelokit/bin/x.py", "mv x .keelokit", "mv .keelokit/a .keelokit/b", "find .keelokit -name x",
                    "git switch main", "git checkout x", "cat .keelokit", "git status", "", "rm -rf docs",
                    "git mv x .keelokit/bin", "X=1"]:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.g.harness_removal(cmd))

    def test_mv_sources(self):
        mv = self.g.mv_sources
        self.assertEqual(mv(["a", "b", "c"]), ["a", "b"])
        self.assertEqual(mv(["-f", "a", "b"]), ["a"])
        self.assertEqual(mv(["-t", "d", "a", "b"]), ["a", "b"])
        self.assertEqual(mv(["--target-directory", "d", "a"]), ["a"])
        self.assertEqual(mv(["-vt", "d", "a"]), ["a"])
        self.assertEqual(mv(["--target-directory=d", "a", "b"]), ["a", "b"])
        self.assertEqual(mv(["a"]), [])

    def test_powershell_reads_each_cmdlet_table(self):
        """ESC-299: a read-only cmdlet passes on a protected path; every other command word is refused on one."""
        for word in ("get-content", "gc", "cat", "type", "get-childitem", "gci", "ls", "dir", "test-path",
                     "select-string", "sls", "get-item", "gi", "resolve-path", "rvpa"):
            with self.subTest(word=word):
                self.assertIsNone(self.g.powershell_problem(f"{word} .keelokit/bin/guard.py"))
        for word in ("remove-item", "ri", "rm", "del", "erase", "rd", "rmdir", "clear-content", "clc",
                     "move-item", "mi", "mv", "move", "rename-item", "ren", "rni", "set-content", "sc", "add-content",
                     "ac", "out-file", "new-item", "ni", "tee-object", "tee", "copy-item", "cp", "copy", "cpi"):
            with self.subTest(word=word):
                self.assertEqual(self.g.powershell_problem(f"{word} .keelokit"), self.g.HARNESS_WHY)
                self.assertEqual(self.g.powershell_problem(f"{word.upper()} .env"), self.g.ENV_WHY)
        self.assertEqual(self.g.powershell_problem("Set-Content .git\\config x"), self.g.GIT_INTERNALS_WHY)
        self.assertEqual(self.g.powershell_problem("ni .claude/settings.json"), self.g.SETTINGS_WHY)
        self.assertEqual(self.g.powershell_problem("Remove-Item $env:USERPROFILE/.cache/keelokit"), self.g.MARKER_WHY)
        self.assertEqual(self.g.powershell_problem("ri $HOME/.cache/keelokit"), self.g.MARKER_WHY)
        self.assertIsNone(self.g.powershell_problem("Remove-Item -Recurse docs; gc .env"))

    def test_claude_plugin_commands(self):
        for cmd in ["claude plugin disable keelokit", "claude plugins uninstall Keelokit@x",
                    "claude plugin remove keelokit", "claude plugin rm keelokit", "/usr/bin/claude plugin rm keelokit"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.g.plugin_command(cmd))
        for cmd in ["claude plugin install keelokit", "claude plugin disable other", "claude disable keelokit",
                    "echo plugin disable keelokit", ""]:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.g.plugin_command(cmd))

    def test_settings_that_turn_hooks_off(self):
        off = self.g.turns_hooks_off
        self.assertTrue(off('{"disableAllHooks": true}'))
        self.assertTrue(off('{"enabledPlugins": {"keelokit@x": false}}'))
        self.assertTrue(off('{"enabledPlugins": {"KEELOKIT@x": 1}}'))
        for key in ("PATH", "SHELL", "PYTHONPATH", "CLAUDE_X"):
            with self.subTest(key=key):
                self.assertTrue(off(json.dumps({"env": {key: "x"}})))
        self.assertFalse(off('{"disableAllHooks": false, "enabledPlugins": {"keelokit@x": true, "o": false}}'))
        self.assertFalse(off('{"env": {"FOO": "x"}, "enabledPlugins": [], "x": 1}'))
        self.assertFalse(off('{"env": "PATH"}'))
        self.assertTrue(off('not json disableAllHooks'))
        self.assertTrue(off('not json enabledPlugins KEELOKIT'))
        self.assertFalse(off('not json enabledPlugins'))
        self.assertFalse(off('not json keelokit'))

    def test_git_internals_and_env_seeding(self):
        for t in [".git/config", ".git/config.worktree", ".git/hooks", ".git/hooks/pre-commit", ">.git/config",
                  ".git/worktrees/w/config", ".git/worktrees/w/config.worktree"]:
            with self.subTest(t=t):
                self.assertTrue(self.g.git_internal(t))
        for t in [".git/HEAD", ".git/worktrees/w/HEAD", ".git/configs", ".githooks/pre-commit"]:
            with self.subTest(t=t):
                self.assertFalse(self.g.git_internal(t))
        for seg in ["cp .env.example .env", "cp -n apps/api/.env.local.example apps/api/.env.local "]:
            with self.subTest(seg=seg):
                self.assertTrue(self.g.seeds_env(seg))
        for seg in ["cp /x/.env.example .env", "cp ../.env.example .env", "cp ~/.env.example .env",
                    "cp $D/.env.example .env", "cp a.example .env", "cp .env.example .env extra", "mv .env.example .env"]:
            with self.subTest(seg=seg):
                self.assertFalse(self.g.seeds_env(seg))

    def test_each_invalid_allow_entry_says_why(self):
        """HARN-020: the reason an [[allow]] entry exempts nothing, one per way to get it wrong."""
        import datetime as dt
        ok = {"rule": "SEC-1", "reason": "r", "approver": "a", "path": "a/b.txt"}
        today = dt.date(2026, 6, 1)
        path_why = "path is a file relative to the repo root: no leading / or ./, no .., no wildcards, no trailing /"
        cases = [
            ([], "is not a table"),
            ({**ok, "rule": "SEC-3"}, "rule is SEC-1 or SEC-2"),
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
        cases += [({**no_path, "glob": "a/*x?"}, "glob's file name needs at least two literal characters")]
        cases += [({**ok, "expires": e}, "expires is a date (YYYY-MM-DD) or permanent")
                  for e in ["2026-13-01", "soon", 5, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc)]]
        cases += [({**ok, "expires": "2026-05-31"}, "expired on 2026-05-31"),
                  ({**ok, "expires": dt.date(2026, 5, 31)}, "expired on 2026-05-31")]
        for entry, why in cases:
            with self.subTest(entry=entry):
                self.assertEqual(self.g.allow_problem(entry, today), why)
        for entry in [ok, {**ok, "expires": "permanent"}, {**ok, "expires": "2026-06-01"},
                      {**no_path, "glob": "a/b/*.pem"}, {**ok, "path": "X/b.txt"}, {**no_path, "glob": "X/*.pem"}, {**no_path, "glob": "a/xy?"}, {**ok, "rule": "SEC-2"}]:
            with self.subTest(entry=entry):
                self.assertIsNone(self.g.allow_problem(entry, today))

    def test_gitleaks_path_regex_and_toml_str(self):
        rx = self.g.gitleaks_path_regex
        self.assertEqual(rx({"path": "a/b.txt"}), r"^a/b\.txt$")
        self.assertEqual(rx({"glob": "a.b/k?y*.pem"}), r"^a\.b/k[^/]y[^/]*\.pem$")
        self.assertEqual(self.g.toml_str('a"é'), '"a\\"é"')

    def test_tamper_is_read_only_in_code(self):
        # The patterns are split so this file is no tampering to the pre-commit hook that reads it.
        for path in [".keelokit/x.py", "a/.keelokit/x.ts", "docs/x.md"]:
            with self.subTest(path=path):
                self.assertIsNone(self.g.tamper_in("it." + "skip(", path))
        self.assertEqual(self.g.tamper_in("it." + "skip(", "a.ts"), "a skipped or focused test")
        self.assertEqual(self.g.tamper_in("x" + "describe(", "a.ts"), "a disabled test")
        self.assertEqual(self.g.tamper_in("// eslint-" + "disable", "a.ts"), "an eslint-" + "disable comment")
        self.assertEqual(self.g.tamper_in("// @ts-" + "nocheck", "a.ts"), "a @ts-" + "ignore / @ts-" + "nocheck")
        self.assertEqual(self.g.tamper_in("continue-on-error: " + "true", "ci.yml"), "continue-on-error in CI")

    def test_segments_and_write_targets(self):
        seg = self.g.segments
        self.assertEqual(seg("a && b || c; d | e\nf"), ["a ", " b ", " c", " d ", " e", "f"])
        self.assertEqual(seg("echo 'a;b' \"c|d\" e\\;f"), ["echo 'a;b' \"c|d\" e\\;f"])
        self.assertEqual(seg("echo x >| f; g"), ["echo x >| f", " g"])
        self.assertEqual(seg("echo 'a\\'; b"), ["echo 'a\\'", " b"])
        self.assertEqual(seg("a\\"), ["a\\"])
        self.assertEqual(seg("X;Y"), ["X", "Y"])
        self.assertEqual(self.g.write_targets("echo x >'f' 'a b' (g) {h}"), ["echo", "x", "f", "g", "h"])

    def test_expand_word(self):
        root, home = str(self.g.ROOT), str(Path("~").expanduser())
        for w in ["$PWD/x", "${PWD}/x", "$(pwd)/x", "`pwd`/x"]:
            with self.subTest(w=w):
                self.assertEqual(self.g.expand_word(w), root + "/x")
        for w in ["~/x", "$HOME/x", "${HOME}/x"]:
            with self.subTest(w=w):
                self.assertEqual(self.g.expand_word(w), home + "/x")
        self.assertEqual(self.g.expand_word("$PWDX/x"), "$PWDX/x")

    def test_shell_block_reasons(self):
        """The reason each shell rule gives, so an agent is told which rule and what to do instead."""
        cases = {
            "fly deploy": "AGENT-1/REL-1: only staging deploys (--config …staging…); production goes out from a "
                          "vX.Y.Z tag through CI, and is the human's call",
            "flyctl deploy --config fly.toml": "AGENT-1/REL-1: only staging deploys (--config …staging…); production "
                                               "goes out from a vX.Y.Z tag through CI, and is the human's call",
            "eas submit -p ios": "AGENT-1: store submissions are the human's call — ask in chat",
            "eas-cli submit": "AGENT-1: store submissions are the human's call — ask in chat",
            "echo x > .env": "SEC-2: don't write .env files from the shell; edit .env.example, real values go in "
                             "the secret store",
            "rm .env": "SEC-2: .env files are the human's: don't delete, create or link them from the shell; ask in chat",
            "touch apps/.env.local": "SEC-2: .env files are the human's: don't delete, create or link them from the "
                                     "shell; ask in chat",
            "git -c keelokit.allowTamper=true commit": "QA-4: only a human may allow a skipped test or silenced check",
            "git -c 'keelokit.allowtamper=true' commit": "QA-4: only a human may allow a skipped test or silenced check",
            "git -c alias.c='commit -n' c": "QA-2: never bypass git hooks (an alias that skips them is the same bypass)",
            "rm -rf .keelokit": self.g.HARNESS_WHY,
            "python3 -c \"import shutil; shutil.rmtree('.keelokit')\"": self.g.HARNESS_WHY,
            "touch ~/.cache/keelokit/x": self.g.MARKER_WHY,
            "claude plugin disable keelokit": self.g.PLUGIN_WHY,
            "echo x > .git/config": self.g.GIT_INTERNALS_WHY,
            "echo x > .keelokit/guard-allow.toml": self.g.REGISTRY_WHY,
            "echo x > \".keelokit/guard-allow.toml\"": self.g.REGISTRY_WHY,
            "echo x > backlog/ledger-corrections.toml": self.g.CORRECTIONS_WHY,
            "echo x > .keelokit/state.toml": self.g.STATE_SHELL_WHY,
            "bash -c 'rm -rf .keelokit'": self.g.HARNESS_WHY,
            "cp .env.example .env": None,
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.why(cmd), why)
        flyctl = "flyctl deploy --config fly.staging.toml"
        self.assertIsNone(self.why(flyctl))
        self.assertIsNone(self.why("fly deploy -c staging.toml"))

    def test_every_reason_names_its_rule_and_reads_as_a_sentence(self):
        reasons = {n: getattr(self.g, n) for n in dir(self.g) if n.endswith("_WHY")}
        self.assertGreaterEqual(len(reasons), 14)
        for name, why in reasons.items():
            with self.subTest(name=name):
                self.assertRegex(why, r"^(QA|SEC)-\d: \S")
                self.assertRegex(why, r"[a-z)\]}`]$")
        self.assertIn("{old}", self.g.TRUNK_WHY)
        self.assertIn("allowTamper=true commit`", self.g.REGISTRY_WHY)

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
        }
        for cmd, why in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(self.g.accept_problem(cmd), why)
                self.assertEqual(self.g.runs_accept(cmd), why is not None)
        self.assertIsNone(self.g.accept_problem("bash -c 'bash -c \"bash -c ledger.py\"'", 3))

    def test_state_after_applies_each_edit_as_the_tool_does(self):
        state = self.repo / ".keelokit/state.toml"
        state.write_text("a = 1\na = 1\n")
        try:
            after = self.g.state_after
            rel = ".keelokit/state.toml"
            self.assertEqual(after("Edit", {"old_string": "1", "new_string": "2"}, rel), "a = 2\na = 1\n")
            self.assertEqual(after("Edit", {"old_string": "1", "new_string": "2", "replace_all": True}, rel),
                             "a = 2\na = 2\n")
            self.assertEqual(after("Edit", {"old_string": "", "new_string": "b = 0\n"}, rel), "b = 0\na = 1\na = 1\n")
            self.assertIsNone(after("Edit", {"old_string": "zz", "new_string": "2"}, rel))
            self.assertIsNone(after("Edit", {"old_string": 1, "new_string": "2"}, rel))
            self.assertEqual(after("MultiEdit", {"edits": [{"old_string": "a = 1\n", "new_string": ""},
                                                           {"old_string": "1", "new_string": "3"}]}, rel), "a = 3\n")
            self.assertIsNone(after("MultiEdit", {"edits": ["x"]}, rel))
            self.assertIsNone(after("MultiEdit", {}, rel))
            self.assertEqual(after("Write", {"content": "c"}, rel), "c")
            self.assertIsNone(after("Write", {"content": 3}, rel))
            self.assertIsNone(after("NotebookEdit", {}, rel))
        finally:
            state.unlink()
        self.assertEqual(self.g.state_after("Edit", {"old_string": "", "new_string": "x"}, ".keelokit/state.toml"), "x")
        self.assertEqual(self.g.trunk_of("[harbor]\ntrunk = ' dev '\n"), "dev")
        self.assertEqual(self.g.trunk_of("[ledger]\ntrunk = 'a'\n[harbor]\ntrunk = 'b'\n"), "a")
        self.assertEqual(self.g.trunk_of("[ledger]\ntrunk = ' '\n"), "main")
        self.assertEqual(self.g.trunk_of(b"[ledger"), "main")
        self.assertEqual(self.g.trunk_of(None), "main")

    def test_hooked_files_while_the_hooks_are_on(self):
        hooked = self.g.hooked
        names = [".githooks", ".githooks/pre-commit", ".keelokit/bin/guard.py", ".keelokit/bin/ledger.py",
                 ">.githooks/pre-push", "./.githooks/x"]
        self.g._hooks_on.clear()
        for t in names:
            with self.subTest(t=t, hooks="off"):
                self.assertFalse(hooked(t))
        subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=self.repo, check=True)
        self.g._hooks_on.clear()
        try:
            for t in names:
                with self.subTest(t=t, hooks="on"):
                    self.assertTrue(hooked(t))
            for t in [".keelokit/bin/doctor.py", ".githooksx", "docs/.githooks/x"]:
                with self.subTest(t=t):
                    self.assertFalse(hooked(t))
            for cmd in ["chmod -x .githooks/pre-commit", "chown x .keelokit/bin/ledger.py", "chgrp x .githooks",
                        "chattr +i .githooks/pre-push", "chmod -x '.githooks/pre-commit'", "/bin/chmod 644 .keelokit/bin/guard.py"]:
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.g.chmod_hooked(cmd))
                    self.assertEqual(self.why(cmd), self.g.HOOKS_ON_WHY)
            for cmd in ["chmod -x docs/x", "chmod -R", "ls .githooks", "chmod 'a"]:
                with self.subTest(cmd=cmd):
                    self.assertFalse(self.g.chmod_hooked(cmd))
            self.assertEqual(self.g.protected_why(".githooks/pre-commit"), self.g.HOOKS_ON_WHY)
        finally:
            subprocess.run(["git", "config", "--unset", "core.hooksPath"], cwd=self.repo, check=True)
            self.g._hooks_on.clear()
        subprocess.run(["git", "config", "core.hooksPath", "/elsewhere"], cwd=self.repo, check=True)
        try:
            self.assertFalse(hooked(".githooks/pre-commit"))
        finally:
            subprocess.run(["git", "config", "--unset", "core.hooksPath"], cwd=self.repo, check=True)
            self.g._hooks_on.clear()

    def test_protected_why_for_each_kind_of_target(self):
        self.assertEqual(self.g.protected_why(".keelokit/guard-allow.toml"), self.g.REGISTRY_WHY)
        self.assertEqual(self.g.protected_why("elsewhere/guard-allow.toml"), self.g.REGISTRY_WHY)
        self.assertEqual(self.g.protected_why(".git/hooks/x"), self.g.GIT_INTERNALS_WHY)
        self.assertEqual(self.g.protected_why(".claude/settings.local.json"), self.g.SETTINGS_WHY)
        self.assertIsNone(self.g.protected_why(""))
        self.assertIsNone(self.g.protected_why("docs/guard-allow.md"))
        plugin = Path(tempfile.mkdtemp())
        try:
            with unittest.mock.patch.dict("os.environ", {"KEELOKIT_PLUGIN_ROOT": str(plugin)}):
                self.assertEqual(self.g.protected_why(f">{plugin}/hooks/x"), self.g.PLUGIN_WHY)
                self.assertTrue(self.g.in_plugin(f"{plugin}/x"))
                self.assertTrue(self.g.in_plugin(str(plugin)))
                self.assertFalse(self.g.in_plugin(f"{plugin}x/y"))
                self.assertTrue(self.g.holds_plugin(str(plugin.parent)))
                self.assertFalse(self.g.holds_plugin(f"{plugin}/x"))
                self.assertEqual(self.why(f"rm -rf {plugin}/hooks"), self.g.HARNESS_WHY)
                self.assertEqual(self.g.protected_tree(f"{plugin}/hooks"), self.g.PLUGIN_WHY)
            with unittest.mock.patch.dict("os.environ", {"KEELOKIT_PLUGIN_ROOT": ""}):
                self.assertFalse(self.g.in_plugin(f"{plugin}/x"))
            self.assertIn(str(Path("~/.claude/plugins").expanduser().resolve()), self.g.plugin_trees())
        finally:
            plugin.rmdir()
        self.assertEqual(self.g.protected_tree(str(Path("~/.cache/keelokit").expanduser())), self.g.MARKER_WHY)
        self.assertEqual(self.g.protected_tree(".keelokit"), self.g.HARNESS_WHY)
        self.assertIsNone(self.g.protected_tree("docs"))

    def test_globs_and_covers(self):
        hit = self.g.harness_hit
        for w in [".keelokit", ".keelokit/bin", ".k*", ".keel?kit", ".keelokit/b*", "[.]keelokit", "x/.keelokit/bin"]:
            with self.subTest(w=w):
                self.assertTrue(hit(w))
        for w in ["*", "k*", ".keelokit/x", ".keelokit/bin/*", "docs/.k*"]:
            with self.subTest(w=w):
                self.assertFalse(hit(w))
        gm = self.g.glob_match
        self.assertTrue(gm("a/*", "a/b"))
        self.assertTrue(gm(".*", ".keelokit"))
        self.assertFalse(gm("*", ".keelokit"))
        self.assertTrue(gm(".keelokit", ".keelokit"))
        self.assertFalse(gm("a/*", "a/b/c"))
        root = str(self.g.ROOT)
        cov = self.g.covers
        self.assertTrue(cov(".", root + "/.keelokit"))
        self.assertTrue(cov(".keelokit", root + "/.keelokit"))
        self.assertTrue(cov(root + "/.k*", root + "/.keelokit/bin"))
        self.assertFalse(cov(root + "/*", root + "/.keelokit"))
        self.assertFalse(cov("docs", root + "/.keelokit"))
        self.assertFalse(cov(".keel", root + "/.keelokit"))

    def test_shell_scripts_aliases_and_dequoting(self):
        ss = self.g.shell_scripts
        for sh in ("sh", "bash", "zsh", "dash", "ksh", "script", "su", "/bin/bash"):
            with self.subTest(sh=sh):
                self.assertEqual(ss([sh, "-c", "x"]), ["x"])
        self.assertEqual(ss(["bash", "-ec", "x", "-c", "y"]), ["x", "y"])
        self.assertEqual(ss(["-c", "x", "bash"]), [])
        self.assertEqual(ss(["bash", "-x", "x"]), [])
        self.assertEqual(ss(["eval", "a", "b"]), ["a b"])
        self.assertEqual(ss(["echo", "eval", "a"]), [])
        ab = self.g.alias_bypass
        self.assertTrue(ab("git -c alias.c='commit --no-verify' c"))
        self.assertTrue(ab("git -c ALIAS.c='commit -an' c"))
        self.assertTrue(ab("git -c alias.c='!git -c core.hooksPath=x commit' c"))
        self.assertFalse(ab("git -c alias.c='commit' c"))
        self.assertFalse(ab("git -c alias.c c"))
        self.assertFalse(ab("echo alias.c-n=x"))
        self.assertFalse(ab("git -c alias.c='commit --no-verify"))
        self.assertEqual(self.g.dequoted("git commit '--no-verify' -m 'a b'; x \"\""), "git commit --no-verify -m '' ; x ''")
        self.assertEqual(self.g.dequoted("a 'b"), "a 'b")

    def test_heredoc_messages_and_unquoting(self):
        cmd = "git commit -F- <<'EOF'\nrm -rf .keelokit\nEOF\nls"
        self.assertEqual(self.g.strip_message_heredocs(cmd), "git commit -F- <<'EOF'\nEOF\nls")
        self.assertIsNone(self.why(cmd))
        cat = "cat <<EOF > x\nrm -rf .keelokit\nEOF"
        self.assertEqual(self.g.strip_message_heredocs(cat), cat)
        self.assertEqual(self.g.strip_message_heredocs("git tag -F- <<-X\n\tbody\n\tX"), "git tag -F- <<-X\nX")
        self.assertEqual(self.g.strip_message_heredocs("git commit -F- <<X\nunterminated"), "git commit -F- <<X\nX")
        self.assertEqual(self.g.unquoted("a 'b c' \"d \\\" e\" f"), "a '' '' f")

    def test_is_corrections(self):
        for w in ["ledger-corrections.toml", "backlog/LEDGER-corrections.toml", "of=ledger-corrections.toml",
                  "--output=x/ledger-corrections.toml"]:
            with self.subTest(w=w):
                self.assertTrue(self.g.is_corrections(w))
        for w in ["", "of=", "x.toml", "ledger-corrections.toml.bak"]:
            with self.subTest(w=w):
                self.assertFalse(self.g.is_corrections(w))

    def test_root_of(self):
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

    def test_harden_git_sets_its_config_after_the_callers(self):
        scrub = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_EXEC_PATH", "GIT_CONFIG", "GIT_SSH",
                 "GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_EDITOR")
        import os
        with unittest.mock.patch.dict(os.environ, {k: "x" for k in scrub}, clear=True):
            os.environ["GIT_CONFIG_COUNT"] = "2"
            self.g.harden_git(True)
            self.assertFalse(set(scrub) & set(os.environ))
            pairs = {os.environ[f"GIT_CONFIG_KEY_{i}"]: os.environ[f"GIT_CONFIG_VALUE_{i}"] for i in range(2, 7)}
            self.assertEqual(pairs, {"safe.bareRepository": "explicit", "protocol.ext.allow": "never",
                                     "protocol.file.allow": "always", "core.fsmonitor": "false",
                                     "core.hooksPath": os.devnull})
            self.assertEqual(os.environ["GIT_CONFIG_COUNT"], "7")
            self.assertEqual((os.environ["GIT_NO_LAZY_FETCH"], os.environ["GIT_TERMINAL_PROMPT"],
                              os.environ["GIT_PROTOCOL_FROM_USER"]), ("1", "0", "0"))
        for count, first in [("bad", 0), ("-3", 0), ("", 0)]:
            with self.subTest(count=count), unittest.mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": count}, clear=True):
                self.g.harden_git(False)
                self.assertEqual(os.environ[f"GIT_CONFIG_KEY_{first}"], "safe.bareRepository")
                self.assertEqual(os.environ["GIT_CONFIG_COUNT"], "4")
                self.assertNotIn("core.hooksPath", os.environ.values())

    def test_git_dir_problem(self):
        import os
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

    def test_read_data_bounds(self):
        import os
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
        self.assertEqual(self.g.rel_shown(Path("/elsewhere/x")), "/elsewhere/x")

    def test_trunk_approval_without_a_state_file(self):
        self.assertFalse((self.repo / ".keelokit/state.toml").exists())
        self.assertIsNone(self.g.trunk_approval())
        self.assertIsNone(self.g.trunk_approval("-x"))


if __name__ == "__main__":
    unittest.main()
