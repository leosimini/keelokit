"""HARN-034: the guard sees Claude Code's settings replaced, not only edited. Moved out of test_guard.py so the guard's
unit tests fit a CI shard (HARN-034, after its close). Run: python3 -m unittest discover -s tests"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

sh, sys_python = guard_tests.sh, guard_tests.sys_python



class SettingsReplacedTest(unittest.TestCase):
    """HARN-034: the guard sees Claude Code's settings replaced, not only edited."""
    setUp_ = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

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
        """Round 8 refused a redirect on the segment of a git checkout, restore, rm, stash or clean as an intended
        over-block (the coordinator's call), until a reader of redirections as bash reads them existed. HARN-051 lifted
        it through HARN-049's (past_redirect): a redirection and its target are no pathspec. A target or pathspec that
        names the settings, and a redirection whose words the shell builds, stay refused."""
        for cmd in ("git checkout HEAD -- src/a.ts 2>/dev/null", "git checkout HEAD -- src/a.ts >/dev/null",
                    "git restore -s HEAD src/a.ts 2>&1 >/dev/null", "git rm -q --cached src/a.ts 2>/dev/null",
                    "git stash push -- src 2>/dev/null", "git clean -fd src 2>/dev/null"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ("git rm x > .claude/settings.json", "git rm x 2>.claude/settings.local.json",
                    "git rm x 2> ~/.claude/settings.json", "git rm x 2>>.claude/settings.json",
                    "git rm x &>>.claude/settings.json", "git rm x 2>|.claude/settings.json",
                    "git rm x 3<>.claude/settings.json", "git rm x 2>./.claude/settings.json",
                    "git rm x 2>.claude/../.claude/settings.json", "git rm x 2>.CLAUDE/settings.json",
                    "cd .claude && git rm x 2>settings.json", "cd .claude; git checkout HEAD -- a 2>settings.json",
                    "git rm .claude/settings.json 2>/dev/null", "git rm -r 2>/dev/null .claude",
                    "git checkout main -- . 2>/dev/null", "git checkout HEAD~3 -- 2>/dev/null .claude",
                    "git checkout HEAD~3 2>/dev/null -- .", "git restore -s HEAD~1 2>/dev/null .",
                    "git clean -fdx 2>/dev/null", "git stash push 2>/dev/null -- .claude",
                    "git checkout HEAD 2>/dev/null -- .claude/settings.json",
                    "git checkout HEAD -- src/a.ts 2>$LOG", "git rm -q src/a.ts 2>`mktemp`", "git rm x 2>$F"):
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


    def test_HARN_034_S1_every_guard_test_module_is_in_the_mutation_map(self):
        """After the close: this story's tests moved to test_guard_settings.py, and the guard area of critical.toml (the
        MUT-1 map from mutants to the tests that kill them) still named only the old files, so the moved tests ran
        against no mutant. Every tests/test_guard*.py is in some area's tests."""
        import tomllib
        root = Path(__file__).resolve().parents[1]
        areas = tomllib.loads((root / ".keelokit/critical.toml").read_text()).get("area", [])
        listed = {t for a in areas for t in a.get("tests", [])}
        for module in sorted((root / "tests").glob("test_guard*.py")):
            with self.subTest(module=module.name):
                self.assertIn(f"tests/{module.name}", listed)


    def test_HARN_034_S1_an_inline_alias_is_read_as_git_splits_it(self):
        """Round 17: the narrowed alias rule read the value with its outer quotes stripped, but git splits an alias with
        its own quoting and escapes, so a work-tree subcommand spelled with them passed; and help.autocorrect set for the
        command turns a misspelled subcommand into one."""
        for cmd in ("git -c 'alias.x=\\checkout' x HEAD~1 -- .claude/settings.json",
                    "git -c 'alias.x=che\"ck\"out' x HEAD~1 -- .claude/settings.json",
                    "git -c \"alias.x=che'ck'out\" x HEAD~1 -- .claude/settings.json",
                    "git -c 'alias.x=checkou\\t' x HEAD~1 -- .claude/settings.json",
                    "git -c \"alias.x='checkout' HEAD~1\" x -- .claude/settings.json",
                    "git -c 'alias.x=re\\store' x -s HEAD~1 .claude/settings.json",
                    "git -c 'alias.x=\"re\"store' x -s HEAD~1 .claude", "git -c 'alias.x=\\rm' x -f .claude/settings.json",
                    "git -c 'alias.x=st\"a\"sh' x push -- .claude", "git -c 'alias.x=c\\lean -fdx' x",
                    "git -c help.autocorrect=immediate chekcout HEAD~1 -- .claude/settings.json",
                    "git -c help.autoCorrect=1 resotre -s HEAD~1 .claude/settings.json"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -c alias.c='commit' c", "git -c alias.c c"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


    def test_HARN_034_S1_an_inline_alias_passes_only_from_an_allowlist(self):
        """After round 18 (the coordinator's call): an inline alias passes only when its value is, as the shell hands it
        to git, one lowercase word on a short list that writes no work tree or settings (`commit`, what HARN-001's tests
        need); a bare `-c alias.x` keeps HARN-001's contract. Anything else is refused, as is any alias set through
        git's config environment. help.autocorrect is read among git's own options only."""
        for cmd in ("git -c alias.lg='log --oneline' lg", "git -c alias.x=Commit x", "git -c alias.x=log x",
                    "git -c 'alias.x=\tcommit' x", "git -c alias.x=c\u043emmit x", "git -c alias.x=commit- x",
                    "git -c alias.x=status x", "git -c alias.x= x", "git -c alias.x=checkout x HEAD~1 -- .claude",
                    "git --config-env=alias.x=V x", "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0=commit git x",
                    "git -c 'alias.x=\\commit' x", "git -c help.autocorrect=never status"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -c alias.c='commit' c", "git -c alias.c c", "git -calias.c=commit c"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        # Intended over-blocks since round 19: inline config is read from every word of the segment, so a subcommand's
        # `-c` naming help.autocorrect or an alias is refused too.
        for cmd in ("git grep -c help.autocorrect", "git commit -m '-c help.autocorrect explained'"):
            with self.subTest(cmd=cmd, over_block=True):
                self.assertEqual(self.bash(cmd), 2)


    def test_HARN_034_S1_inline_config_is_read_from_every_word(self):
        """Round 19: reading inline config only from git's options before its subcommand stopped at the first word that
        isn't one, so a redirection or an empty expansion before `-c` hid an alias or help.autocorrect."""
        for cmd in ("git 2>/dev/null -c alias.co=checkout co HEAD~1 -- .", "git $X -c alias.co=checkout co HEAD~1 -- .",
                    "git 2>/dev/null -c help.autocorrect=1 chekcout HEAD~1 -- .",
                    "git -c core.x=1>/dev/null -c alias.co=restore co -s HEAD~1 .", "git 2>/dev/null -c alias.x=stash x",
                    "git 2>/dev/null -c alias.x=clean x -fdx", "git 2>/dev/null --config-env=alias.co=V co HEAD~1 -- .",
                    "git 2>&1 -c alias.co=checkout co HEAD~1 -- .", "git </dev/null -c alias.co=checkout co HEAD~1 -- .",
                    "git <<<x -c alias.co=checkout co HEAD~1 -- .", "git>/dev/null -c alias.co=checkout co HEAD~1 -- .",
                    "git --git-dir=.git>/dev/null -c alias.co=checkout co HEAD~1 -- .",
                    "git --no-pager>/dev/null -c alias.co=checkout co HEAD~1 -- ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_inline_config_is_read_past_a_redirection(self):
        """Round 20: the word before a value was the redirection bash drops, not `-c`, so the value went unread. Once a
        git segment holds a `-c` or `--config-env` word, every word naming an alias or help.autocorrect is read as one."""
        for cmd in ("git -c 2>/dev/null alias.co=checkout co HEAD~1 -- .", "git -c>/dev/null alias.co=checkout co HEAD~1 -- .",
                    "git -c > /dev/null alias.co=checkout co HEAD~1 -- .", "git -c </dev/null alias.co=checkout co HEAD~1 -- .",
                    "git -c 2>&1 alias.co=checkout co HEAD~1 -- .", "git -c <<<x alias.co=checkout co HEAD~1 -- .",
                    "git -c &>/dev/null alias.co=checkout co HEAD~1 -- .", "git -c 3<>/tmp/x alias.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null help.autocorrect=1 chekcout HEAD~1 -- .",
                    "git --config-env 2>/dev/null alias.co=V co HEAD~1 -- .",
                    "git --config-env 2>/dev/null help.autocorrect=V chekcout HEAD~1 -- .",
                    "git -c 2>/dev/null alias.x=stash x", "git -c 2>/dev/null alias.r=rm r -r .claude",
                    "git -c 2>/dev/null alias.co=restore co -s HEAD~1 .claude",
                    "true; git -c 2>/dev/null alias.co=checkout co HEAD~1 -- .claude"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -c alias.c=commit c -m msg", "git -c core.editor=vim commit",
                    "git -c user.name=x commit -m y"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        # An intended over-block: a word naming an alias in a git segment that sets inline config.
        self.assertEqual(self.bash("git -c user.name=x commit -m alias.y=z"), 2)

    def test_HARN_034_S1_a_config_key_built_by_the_shell_is_refused_past_a_redirection(self):
        """Round 21: a key the shell assembles holds no literal `alias.`, so past a redirection it went unread. Once a
        git segment sets inline config, a word whose key (before its first `=`) holds an expansion is refused, as QA-4
        refuses one right after `-c`."""
        for cmd in ("git -c 2>/dev/null ali${X:-a}s.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null ${X:-alias}.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null `echo ali`as.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null alias${X:-.}co=checkout co HEAD~1 -- .claude",
                    "git -c >/dev/null help.${X:-autocorrect}=1 chekcout HEAD~1 -- .",
                    "git -c 2>/dev/null ali${X:-a}s.r=rm r -rq --cached .claude",
                    "git -c 2>/dev/null ali${X:-a}s.st=stash st -q", "git -c 2>&1 ali${X-a}s.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null ali${X:=a}s.co=checkout co HEAD~1 -- .",
                    "git -c 2>/dev/null ali${X:-as.co=checkout} co HEAD~1 -- .",
                    "git -c 2>/dev/null help.autocorrec${X:-t}=immediate chekcout HEAD~1 -- .",
                    "git --config-env 2>/dev/null ali${X:-a}s.co=V co HEAD~1 -- ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_inline_config_segments_are_plain_or_refused(self):
        """Rounds 20 and 21, the coordinator's call: a segment running git with inline config is refused unless plain,
        for every config key, the hook path included; plain inline config passes."""
        for cmd in ("git -c 2>/dev/null core.hooksPath=/dev/null commit -m x",
                    "git -c 2>/dev/null core.hooks${X:-P}ath=/dev/null commit -m x",
                    "git -c core.editor=vim commit -m x >/dev/null", "git -c core.editor=vim commit -m x 2>&1",
                    "git -c core.editor=vim commit -m x &>/dev/null", "git -c core.editor=vim commit -m x <<<y",
                    "git -c core.editor=vim commit -m $MSG",
                    "git -c user.name=`whoami` commit -m y", "git -c user.name=$(whoami) commit -m y",
                    "git -c user\\.name=x commit -m y", "git -c 'user.name'=x commit -m y", 'git -c "a.b=c" log',
                    "git -c core.x=y log -- *.py", "git -c core.x=y log -- a?", "git -c core.x=y log -- [ab]",
                    "git -c core.x=y log {a,b}", "git -c core.x=y log # z", "git -c =x log", "git -c .x=y log",
                    "git -c -x log", "git --config-env 'a.b=V' log", "git --config-env=_a.b=V log",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=$D git commit -m x",
                    "env GIT_CONFIG_COUNT=1 git log >/dev/null", "git -c 2>/dev/null alias.c=commit c -m msg"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -c alias.c=commit c -m msg", "git -c alias.c c", "git -c core.editor=vim commit",
                    "git -c user.name=x commit -m y", 'git -c user.name=x commit -m "a message"',
                    "git -c core.pager=cat log --oneline", "git log >/dev/null",
                    "git commit -m x 2>&1"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_an_inline_config_value_is_quoted_whole_or_not_at_all(self):
        """The coordinator's call: a value may be wrapped whole in one pair of matching quotes holding neither quote
        (HARN-001's `alias.c='commit'`); the allowlist judges it dequoted. Any other quoting is refused."""
        for cmd in ("git -c alias.c='commit' c", 'git -c alias.c="commit" c', "git -c user.name='A B' commit -m y",
                    'git -c user.name="A B" commit -m y'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        for cmd in ("git -c alias.c='com'mit c", 'git -c alias.c="co""mmit" c', "git -c alias.c='commit'' -n' c",
                    "git -c alias.c='com'\"mit\" c", "git -c alias.c=co'mmit' c", "git -c alias.c='' c",
                    'git -c alias.c="" c', "git -c alias.c='co\"mmit' c", "git -c 'alias.c=commit' c",
                    "git -c alias.'c'=commit c", "git '-c' alias.co=checkout co HEAD~1 -- .",
                    'git "-c" alias.co=checkout co HEAD~1 -- .', "git -'c' alias.co=checkout co HEAD~1 -- .",
                    "git -c alias.c='commit c", "git -c alias.co='checkout' co HEAD~1 -- .",
                    "git -c'alias.co=checkout' co HEAD~1 -- ."):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_034_S1_a_variable_inline_value_is_allowed_only_for_keys_that_cannot_run_anything(self):
        """The coordinator's call: a value the shell supplies can't be judged, so it is allowed only whole, as one
        double-quoted variable, for a key in VARIABLE_KEYS (HARN-032's contract); an escaped blank is plain (LOG-4's)."""
        for cmd in ('git -c alias.co="$X" co HEAD~1 -- .', 'git -c core.hooksPath="$X" commit -m x',
                    'git -c core.editor="$X" commit', 'git -c core.pager="$X" log', 'git -c include.path="$X" log',
                    'git -c user.name=$NAME commit -m x', 'git -c user.name="$NAME"x commit -m x',
                    'git -c user.name="${NAME}" commit -m x', 'git -c user.name="$(id)" commit -m x',
                    'git -c user.name="$NAME" commit -m $MSG', 'git --config-env user.name="$NAME" commit -m x',
                    'git -c "$K"="$NAME" commit -m x',
                    'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0="$X" git x',
                    'GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0="$X" git commit -m x',
                    'GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0="$X" git log', 'GIT_CONFIG_VALUE_0=$X git log',
                    "git -c\\ alias.co=checkout co HEAD~1 -- .", "git -\\c alias.co=checkout co HEAD~1 -- .",
                    "git -c alias.co=check\\out co HEAD~1 -- .", "git -c core.x=y log a\\b"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ('git -c user.name="$NAME" commit -m x', 'git -c user.email="$EMAIL" commit -m x',
                    'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0="$X" git commit -m x',
                    'GIT_CONFIG_VALUE_0="$X" git log', "git -C my\\ dir -c core.editor=vi commit -m x",
                    "git -C my\\ dir commit -cn", "git -c core.editor=vi commit -m a\\ b"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


    def test_HARN_034_S1_inline_config_passes_only_for_listed_keys(self):
        """Round 22, the coordinator's call: a key set inline can run a command (a pager, an editor, a monitor, a
        driver), so git is given inline only the keys HARN-001's, HARN-032's and LOG-4's tests set; every other key is
        refused whatever its value, in any spelling git reads as the same key."""
        for cmd in ("git -c core.pager='rm -rf .claude' log", 'git -c core.pager="rm -r .claude" log',
                    "git -c core.fsmonitor='git checkout HEAD~1 -- .claude/settings.json' status",
                    "git -c core.fsmonitor='git restore -s HEAD~1 .claude' status",
                    "git -c core.fsmonitor='git stash push .claude' status", "git -c core.fsmonitor='mv .claude x' status",
                    "git -c diff.external='rm -rf .claude' diff", "git -c core.editor='rm -rf .claude' commit",
                    "git -c core.sshCommand='rm -rf .claude' fetch", "git -c core.pager=sh log --format=x",
                    "git -c core.pager=less log", "git -c core.editor=nano commit", "git -ccore.hooksPath=h commit -m x",
                    "git -cCORE.PAGER=sh log", "git -c Core.Pager=sh log", "git -c CORE.EDITOR=sh commit",
                    "git -c core.fsmonitor=true status", "git -c diff.x.command=sh diff", "git -c include.path=x log",
                    "git -c credential.helper=x fetch", "git -c core.pager log", "git -c 1a.b=c -c core.pager=sh log",
                    "git --config-env=core.pager=P log", "git --config-env core.editor=E commit",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.pager GIT_CONFIG_VALUE_0=sh git log",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=x git status",
                    "git --no-pager -C . -c core.pager=sh log", "env git -c core.pager=sh log",
                    "command git -c core.fsmonitor=x status"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git -c core.editor=vim commit", "git -c core.editor=vi commit -m x", "git -c core.pager=cat log",
                    "git -c core.pager='cat' log", "git -c user.name=x -c user.email=y commit -m z",
                    "git -c User.Name=x commit -m z", "git -c alias.c=commit c -m x", "git -c alias.c c",
                    "git commit -cn", "git commit -c HEAD", "git -C . commit -c HEAD", "git -c a=b log",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=x git commit -m y"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_git_config_parameters_are_read_by_the_same_list(self):
        """Round 22, the coordinator's call: git's config environment read as git reads it, by the same list; what
        git couldn't parse is refused."""
        for cmd in ("GIT_CONFIG_PARAMETERS=\"'core.pager'='rm -rf .claude'\" git log",
                    "GIT_CONFIG_PARAMETERS=\"'core.fsmonitor=git stash'\" git status",
                    "GIT_CONFIG_PARAMETERS=\"'color.ui'='auto' 'Core.Pager'='sh'\" git log",
                    "env \"GIT_CONFIG_PARAMETERS='core.pager'='sh'\" git log",
                    "GIT_CONFIG_PARAMETERS=\"'alias.co'='checkout'\" git co HEAD~1 -- .",
                    "GIT_CONFIG_PARAMETERS=\"'help.autocorrect'='1'\" git chekcout HEAD~1 -- .",
                    "GIT_CONFIG_PARAMETERS=\"'alias.c'='commit'\" git c -m x",  # an alias through the environment
                    "GIT_CONFIG_PARAMETERS=\"'core.pager'='cat'x\" git log",
                    "GIT_CONFIG_PARAMETERS=\"'color.ui'='auto\" git log",
                    "GIT_CONFIG_PARAMETERS=\"color.ui=auto\" git log",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.co GIT_CONFIG_VALUE_0=checkout git co HEAD~1 -- .",
                    "env \"GIT_CONFIG_KEY_0=core.pager\" GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=sh git log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("GIT_CONFIG_PARAMETERS=\"'color.ui'='auto' 'user.name'='x'\" git log",
                    "GIT_CONFIG_PARAMETERS=\"'user.email=a@b'\" git commit -m x",
                    "git -c color.ui=never status",
                    "GIT_CONFIG_GLOBAL=/dev/null git log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_key_git_refuses_is_left_to_the_later_rules(self):
        """Round 22: git dies on a key outside its grammar before running anything, so the list leaves it to the
        rules after it (QA-4's corrections file here)."""
        event = json.dumps({"tool_name": "Bash",
                            "tool_input": {"command": "git -c a=b restore backlog/ledger-corrections.toml"}})
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                             input=event, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("ledger-corrections.toml holds", run.stderr)

    def test_HARN_034_S1_inline_config_is_read_with_gits_and_bashs_own_splitting(self):
        """Round 23: git trims an old-style parameters key, bash splits words only at a blank, tab or newline, and a
        subshell's `(` may be glued to git; each made the list read other keys than git does."""
        for blank in ("\v", "\f", "\r", "\x1c", "\x85", "\u00a0", "\u2028", "\u3000"):
            for cmd in (f"git -c user.name=a{blank}b -c core.fsmonitor='touch m' status",
                        f"git --exec-path=/usr/lib/git-core{blank}x -c core.fsmonitor='touch m' status",
                        f"git --namespace=a{blank}b -c core.pager=sh log"):
                with self.subTest(cmd=cmd):
                    self.assertEqual(self.bash(cmd), 2)
        for cmd in ("GIT_CONFIG_PARAMETERS=\"'core.fsmonitor =touch m'\" git status",
                    "GIT_CONFIG_PARAMETERS=\"' core.fsmonitor=touch m'\" git status",
                    "GIT_CONFIG_PARAMETERS=\"'diff.external =touch m'\" git diff",
                    "GIT_CONFIG_PARAMETERS=\"'core.fsmonitor\t=touch m'\" git status",
                    "GIT_CONFIG_PARAMETERS=\"'core.pager =less'\" git log",
                    "(git -c core.fsmonitor='touch m' status)", "true&&(git -c core.fsmonitor='touch m' status)",
                    "((git -c core.pager=sh log))",
                    "(GIT_CONFIG_PARAMETERS=\"'core.fsmonitor'='touch m'\" git status)"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("(git -c core.editor=vim commit)", "GIT_CONFIG_PARAMETERS=\"'user.name =x'\" git commit -m y",
                    "git -c user.name=x\tcommit -m y"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_inline_config_is_read_behind_any_glued_opener(self):
        """Round 24: a background `&` (which segments don't split at) or `!(` glued to git hid it from the list, and
        sg and runuser hand a command string to a shell as su does."""
        for cmd in ("x&git -c core.pager=less log", "true &git -c core.pager=less log",
                    "x&(git -c core.fsmonitor=x status)", "x &(git -c core.pager=less log)",
                    "x&!(git -c core.pager=less log)", "x|&(git -c core.pager=less log)", "(x&git -c core.pager=less log)",
                    "(x&(git -c core.pager=less log))", 'x&"git" -c core.pager=less log',
                    "x&git --config-env=core.pager=X log", "x&GIT_CONFIG_PARAMETERS=\"'core.pager'='less'\" git log",
                    "!(git -c core.pager=less log)", "x;!(git -c core.pager=less log)",
                    "sg grp 'git -c core.pager=less log'", "sg grp -c 'git -c core.pager=less log'",
                    'sg grp "git -c core.fsmonitor=x status"', "runuser -c 'git -c core.pager=less log' root"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("x&git -c core.pager=cat log", "!(git -c core.editor=vim commit)", "sg grp 'git log'",
                    "runuser -c 'git status' root"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_inline_config_is_read_in_any_command_string(self):
        """Round 25: a wrapper can hand a quoted command string to a shell in more ways than the guard listed (su's and
        runuser's long and glued options, sg after `-`, capsh, flock, watch, env's grouped -S, eval behind a prefix,
        a here-string, a shell off the list), so every word holding a blank is read as a command line too, from
        each git it names."""
        f = "git -c core.fsmonitor=x status"
        for cmd in (f"sg - root '{f}'", "sg - grp 'git -c core.pager=less log'", f"runuser --command='{f}'",
                    f"runuser --command '{f}'", f"runuser root -c'{f}'", f"su --command='{f}'", f"su --command '{f}'",
                    f"su root --command='{f}'", f"su --session-command='{f}'", f"su -c'{f}'", f"su -c'{f}' root",
                    f"capsh -- -c '{f}'", f"bash -c -- '{f}'", f"flock /tmp/lk -c '{f}'", f"watch -n1 -g '{f}'",
                    f"watch '{f}'", f"newgrp root <<< '{f}'", f"env -iS '{f}'", f"env -vS '{f}'", f"A=1 eval '{f}'",
                    f"builtin eval '{f}'", f"command eval '{f}'", f"time eval '{f}'", f"ash -c '{f}'",
                    f"busybox ash -c '{f}'", f"mksh -c '{f}'", f"fish -c '{f}'", f"tcsh -c '{f}'",
                    f"x '{f}; true'", "su -c \"sh -c 'git -c core.pager=less log'\"", f"su -c git\\ -c\\ core.pager=less\\ log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("su -c 'git -c core.pager=cat log'", "watch 'git status'", "flock /tmp/lk -c 'git log'",
                    "git commit -m 'fix the git -c parsing'", "echo 'a b c'", "env -iS 'git status'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_listed_key_is_read_in_the_text_of_any_config_line(self):
        """Round 26: reading command strings by recursion missed git's name spelled with quotes, escapes or an
        expansion, nesting past its depth, and a git named through a variable, a glob or xargs, and its cost grew with
        the nesting. In its place, any segment whose text (quotes and escapes removed) sets config (`-c`,
        `--config-env`, git's config environment) has every `section.key=value` in that text checked against the
        list, and a key built by an expansion, a glob or a brace refused, at any depth and in one pass."""
        f = "core.fsmonitor=x status"
        for cmd in (f"su -c'g\"\"it -c {f}'", f"su -c\"g''it -c {f}\"", f"su -c'g\\it -c {f}'", f"su -c'\"git\" -c {f}'",
                    f"su -c'gi${{x}}t -c {f}'", f"su --command='g\"\"it -c {f}'", f"runuser root -c'g\"\"it -c {f}'",
                    f"su - -c'g\"\"it -c {f}'", "su -c'g\"\"it -c core.pager=less log'",
                    "su -c'su -c'\"'\"'su -c'\"'\"'\"'\"'\"'\"'\"'\"'su -c'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'\"'git -c core.fsmonitor=x status'",
                    f"x=git; $x -c {f}", f"echo -c {f} | xargs git", f"/usr/bin/g[i]t -c {f}", f"/usr/bin/[g]it -c {f}",
                    f"sh -c '/usr/bin/g[i]t -c {f}'", "export GIT_CONFIG_PARAMETERS=\"'core.fsmonitor'='x'\"; git status",
                    "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=x; git status",
                    "declare -x GIT_CONFIG_PARAMETERS=\"'core.fsmonitor'='x'\"; git status",
                    "su -c 'git -c core.fs${x}monitor=x status'", "su -c 'git -c core.{fsmonitor,x}=x status'",
                    "su -c 'git -c 2>/dev/null core.pager=less log'",
                    "git commit -m 'git log -c core.pager=less is not config'"):  # the intended over-block
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("git commit -m 'Use `git -c color.ui=always log` in CI'", "git commit -m 'Use `git -c user.name=x log`'",
                    "git commit -m 'use git -c core.pager=cat'", "su -c 'git -c core.pager=cat log'",
                    "echo 'git -c user.name=x log'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)
        # A long nested line decides (round 26 found the recursion took minutes on one).
        pad = " ".join(["a"] * 4000)
        self.assertEqual(self.bash("su -c 'sh -c \"eval \\\"" + pad + "; git -c core.fsmonitor=x status\\\"\"'"), 2)

    def test_HARN_034_S1_config_text_is_read_where_git_is_named_or_could_hide(self):
        """The coordinator's call on round 26's pass: its key rule fires where the text sets config and names git, sets
        git's config environment, or holds a command built by an expansion, a glob, a brace or an unlisted program
        (where git could hide); everyday inline code that names no git passes."""
        f = "core.fsmonitor=x status"
        for cmd in (f"x=git; $x -c {f}", f"/usr/bin/g[i]t -c {f}", f"su -c'gi${{x}}t -c {f}'", f"./g -c {f}",
                    f"sudo -u root $G -c {f}", f"timeout 5 `which git` -c {f}", f"env A=1 g{{i,}}t -c {f}",
                    f"echo -c {f} | xargs git", "export GIT_CONFIG_PARAMETERS=\"'core.fsmonitor'='x'\"; git status",
                    "python3 -c 'import os; os.system(\"git -c core.pager=less log\")'",
                    "bash -c 'cd x && git -c core.pager=less log'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ('python3 -c "self.x=1"', "python3 -c 'a.b=1'", "bash -c 'make a.b=c'", "grep -c a.b=c file",
                    "node -e 'x' -c a.b=1", "pytest -c setup.cfg -o a.b=c", "python3.12 -c 'o.attr=2'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_long_nested_line_decides_within_the_hook_timeout(self):
        """Round 26: reading strings by recursion took minutes on one long line, past the PreToolUse hook's timeout
        (hooks/hooks.json), where a slow answer may not block; the one-pass reading decides within it."""
        hooks = json.loads((Path(__file__).resolve().parents[1] / "hooks/hooks.json").read_text())
        limit = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
        pad = " ".join(["a"] * 40000)
        command = "su -c 'sh -c \"eval \\\"" + pad + "; git -c core.fsmonitor=x status\\\"\"'"
        many = "git " + " ".join(f"-c alias.a{n}=commit" for n in range(12000)) + " -c core.fsmonitor=x status"
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                             input=json.dumps({"tool_name": "Bash", "tool_input": {"command": many}}),
                             capture_output=True, text=True, timeout=limit)  # round 29: one search per key
        self.assertEqual(run.returncode, 2, run.stderr)
        run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                             input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                             capture_output=True, text=True, timeout=limit)
        self.assertEqual(run.returncode, 2, run.stderr)

    def test_HARN_034_S1_config_text_reads_command_words_as_bash_splits_them(self):
        """Round 27: the key pattern backtracked exponentially on dotted words (a slow answer past the hook timeout);
        a newline, a wrapper option's argument, a program that runs a command, a NOT_GIT name at another path or
        through PATH, and quotes changing a listed value each hid git or its key from the text pass; and inline code
        split at its own `;` read as commands."""
        hooks = json.loads((Path(__file__).resolve().parents[1] / "hooks/hooks.json").read_text())
        limit = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
        for line in ("git -c x " + "a.." * 24, "git -c x " + "a." * 40 + "1",
                     "git -c user.name=x log -- " + ".".join(str(n) for n in range(40))):
            run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"], cwd=self.repo,
                                 input=json.dumps({"tool_name": "Bash", "tool_input": {"command": line}}),
                                 capture_output=True, text=True, timeout=limit)
            self.assertNotIn("Traceback", run.stderr)
        f = "core.fsmonitor=x status"
        for cmd in (f"echo hi\n/usr/bin/g?t -c {f}", f"true\n/usr/bin/gi[t] -c {f}", f"G=git\necho hi\n$G -c {f}",
                    f"exec -a cat /usr/bin/g?t -c {f}", f"env -u cat /usr/bin/g?t -c {f}",
                    f"tmux new-session -d /usr/bin/g?t -c {f}", f"tmux new -d '/usr/bin/g?t -c {f}'",
                    f"ssh host '/usr/bin/g?t -c {f}'", f"cp /usr/bin/g?t /tmp/b/cat && /tmp/b/cat -c {f}",
                    f"PATH=/tmp/b:/usr/bin cat -c {f}",
                    "/usr/bin/g?t -c core.editor='vi -es && touch m' commit", "/usr/bin/g?t -c 'core.pager=cat && touch m' log",
                    "/usr/bin/g?t -c core.pager=cat\\ \\&\\&\\ touch\\ m log", "G=git; $G -c core.editor='vi -es && touch m' commit",
                    "/usr/bin/g?t -c alias.c='commit && touch m' c"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("python3 -c 'import a.b; a.b.c=1'", "python3 -c 'cfg.debug=True; print(cfg.debug)'",
                    "uv run python -c 'import x; x.cfg.level=2'", "bash -c 'a.b=1'",
                    "for f in *.py; do python3 -c 'a.b=1' $f; done",
                    "gh pr create --title t --body 'Adds `cfg.mode=dev`; run with -c'", "git -c core.pager='cat' log",
                    "/usr/bin/git -c core.editor=vim commit"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_config_text_reads_git_reached_through_another_programs_arguments(self):
        """Round 28: once a known program was the command its arguments went unread, so a pattern naming git that a
        shell or that program expands (find's -exec, make's eval, an interpreter's system call, uv, npx), a search
        path exported for a later command, and xargs' replacement string standing for a command word all reached git;
        a listed value in git's parameters variable was refused."""
        f = "core.fsmonitor=x status"
        for cmd in (f"find /usr/bin -maxdepth 1 -name 'gi?' -exec {{}} -c {f} \\;",
                    f"find /usr/bin -maxdepth 1 -name gi? -exec env {{}} -c {f} \\;",
                    f"make --eval='x: ; /usr/bin/g?t -c {f}' x",
                    f"python3 -c 'import os; os.system(\"/usr/bin/g?t -c {f}\")'",
                    f"awk 'BEGIN{{system(\"/usr/bin/g?t -c {f}\")}}'", f"perl -e 'system \"/usr/bin/g?t -c {f}\"'",
                    f"uv run --no-project /usr/bin/g?t -c {f}", f"npx -c '/usr/bin/g?t -c {f}'",
                    f"echo fhs | tr f-s g-t | xargs -Icat env cat -c {f}",
                    f"echo fhs | tr f-s g-t | xargs --replace=cat env cat -c {f}",
                    f"echo x | xargs -i env {{}} -c {f}", f"cp x /tmp/b/cat; export PATH=/tmp/b:/usr/bin; cat -c {f}",
                    f"declare -x PATH=/tmp/b; cat -c {f}", f"PATH+=:/tmp/b cat -c {f}", f"/usr/bin/g{{i,}}t -c {f}"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("GIT_CONFIG_PARAMETERS=\"'core.pager'='cat'\" git log",
                    "for f in *.py; do python3 -c 'a.b=1' $f; done",
                    "python3 -c 'import a.b; a.b.c=1' *.txt"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_each_listed_value_is_judged_where_it_is_written(self):
        """Round 30: counting plainly written values per key let a harmless one elsewhere on the line vouch for a
        longer value of the same key written inside quotes; each occurrence is now judged where it is written."""
        for cmd in ("G=git; $G -c \"core.editor=vi -es ;touch m\" commit --allow-empty ; echo _'core.editor'='vi'",
                    "G=git; $G -c \"core.pager=cat && touch m\" log; echo x'core.pager'='cat'",
                    "/usr/bin/g?t -c 'core.editor=vi -es;touch m' commit; echo core.editor=vi",
                    "G=git; $G -c core.editor=vi'x y' commit", "G=git; $G -c core.editor=vi\\ -es commit",
                    "G=git; $G -c \"alias.c=commit && touch m\" c; echo _'alias.c'='commit'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ("G=git; $G -c \"core.editor=vi\" commit", "G=git; $G -c core.pager='cat' log",
                    "G=git; $G -c core.editor=vi\"\" commit", "GIT_CONFIG_PARAMETERS=\"'core.pager'='cat'\" git log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_034_S1_a_quote_after_a_setting_closes_only_what_was_open(self):
        """Round 31: a setting quoted whole may be followed by quotes that close strings open where it starts, but an
        extra quote opened right after it carried the rest of the line into the value."""
        for cmd in ("G=git; $G -c \"core.pager=cat\"' -es;touch m;' log",
                    "G=git; $G -c \"core.editor=vi\"' -es;touch m;' commit --allow-empty",
                    "G=git; $G -c \"alias.c=commit\"' --allow-empty -m x;touch m' c",
                    "/usr/bin/gi? -c \"core.pager=cat\"' -es;touch m;' log",
                    "G=git; $G -c core.pager=cat' -es;touch m;' log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)
        for cmd in ('su -c "git -c core.pager=cat log"', "sh -c 'git -c core.pager=cat'",
                    'G=git; $G -c "core.editor=vi" commit',
                    "GIT_CONFIG_PARAMETERS=\"'core.pager'='cat'\" git log"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)


if __name__ == "__main__":
    unittest.main()
