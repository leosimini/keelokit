"""HARN-041: the Claude hook refuses git commands that move git's directory, work tree or index.
Run: python3 -m unittest discover -s tests"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")
NL = "\\\n"  # a continuation as the Bash tool hands it over

HOOKED = ["commit -m x", "merge topic", "rebase main", "cherry-pick abc", "revert abc", "am p.patch", "pull", "push",
          "commit-tree abc", "stash", "ci -m x"]  # `ci`: an alias the guard can't name
OPTIONS = ["--work-tree=/tmp/w", "--work-tree /tmp/w", "--git-dir=/tmp/g", "--git-dir /tmp/g", "--bare",
           "--work-tree .", "--git-dir=.git --work-tree=src", "-c core.worktree=/tmp/w", "-c core.bare=true",
           "-c core.hooksPath=/tmp/h", "--config-env=core.worktree=HOME", "-C . --git-dir=/tmp/g",
           "--git-dir=/tmp/g -c user.name=T", "--no-pager --work-tree=/tmp/w"]
RUNNERS = ["", "command ", "env ", "nice ", "nice -n 5 ", "timeout 5 ", "sudo -u me ", "nohup ", "(", "{ ", "X=1 "]
VARS = ["GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES"]
SETS = ["{v}=/tmp/x git commit -m x", "env {v}=/tmp/x git commit -m x", "env -i {v}=/tmp/x git push",
        "export {v}=/tmp/x; git commit -m x", "export {v}=/tmp/x && git merge topic", "declare -x {v}=/tmp/x; git commit",
        "typeset -x {v}=/tmp/x; git commit", "set -a; {v}=/tmp/x; git commit", "{v}=/tmp/x; export {v}; git commit",
        "read {v} <<< /tmp/x; export {v}; git commit", "printf -v {v} /tmp/x; export {v}; git commit",
        "export {v}=/tmp/x; git ci -m x", "{v}=/tmp/x bash -c 'git commit'", "export {v}=/tmp/x; ./x.sh && git commit",
        "export {v}=/tmp/x; eval 'git commit'", "export {v}=/tmp/x; echo $(git commit -m x)", "{v}=/tmp/x make release; git push",
        "export {v}=/tmp/x; python3 -c 'import os; os.system(\"git commit\")'", "env {v}=/tmp/x git-commit -m x",
        "x={v}; export \"$x=/tmp/x\"; git commit", "export {v}+=/tmp/x; git commit", ": ${{{v}:=/tmp/x}}; git commit",
        "declare -n r={v}; export r=/tmp/x; git commit", "for {v} in /tmp/x; do export {v}; git commit; done",
        "cd /tmp && {v}=/tmp/x git push", "sudo {v}=/tmp/x git commit"]


class LocationTest(unittest.TestCase):
    """HARN-041: another git directory, work tree or index, through bash_problem and the Claude hook."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def test_HARN_041_S1_global_location_options_on_a_hook_running_subcommand_are_refused(self):
        for runner in RUNNERS:
            for option in OPTIONS:
                for sub in HOOKED:
                    cmd = f"{runner}git {option} {sub}" + (")" if runner == "(" else "; }" if runner == "{ " else "")
                    with self.subTest(cmd=cmd):
                        self.assertTrue(self.refused(cmd))
        for cmd in ("git --git-dir=/tmp/g $sub", "git --git-dir=/tmp/g \"$sub\"", "git --work-tree=/tmp/w c*t",
                    "git --git-dir=/tmp/g", "git --git-dir=/tmp/g --work-tree=/tmp/w"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.refused(cmd), "$" in cmd or "*" in cmd)  # no subcommand: git runs nothing

    def test_HARN_041_S1_INV_002_refusals_come_through_the_hook_with_what_to_do(self):
        # The guard only blocks or lets a call through (INV-002): exit 2, a reason that says what to do instead.
        for cmd in ("git --work-tree=/tmp/w commit -m x", "GIT_DIR=/tmp/g git commit -m x"):
            with self.subTest(cmd=cmd):
                r = self.run_claude("Bash", command=cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("allow", r.stdout)
                self.assertIn("git -C", r.stdout + r.stderr)

    def test_HARN_041_S2_location_environment_on_such_a_git_is_refused(self):
        for var in VARS:
            for form in SETS:
                cmd = form.format(v=var)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        for cmd in ("git_dir=/tmp/x git commit", "export GIT_{DIR,X}=/tmp/x; git commit",
                    "o=--git-dir=/tmp/g; git $o commit", "o=--git-dir=/tmp/g; bash -c \"git $o commit\"",
                    "o=--git-dir=/tmp/g; echo \"git $o commit\" | bash", "o=--work-tree=/tmp/w; $g $o commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_a_mention_or_a_setting_alone_is_not_refused(self):
        # The coordinator's condition: a refusal needs a git that runs hooks or writes history, or one the guard can't
        # name, in the same command; a location name mentioned or set with none of those is let through.
        for cmd in ("grep -rn 'GIT_DIR=' src/", "sed -n '/GIT_DIR=/p' notes.md", "env -u GIT_DIR git status",
                    "export GIT_DIR=/tmp/x; ./scripts/check.sh", "GIT_WORK_TREE=/tmp/x make docs",
                    "GIT_INDEX_FILE=/tmp/i python3 tool.py", "rg -- --git-dir docs/", "echo GIT_DIR=/x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in ("env -u GIT_DIR git commit -m x", "export GIT_DIR=/tmp/x; ./x.sh; git commit -m x",
                    "GIT_DIR=/x python3 -c 'import os; os.system(\"git commit\")'", "GIT_DIR=/x $g commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S6_a_config_write_of_core_worktree_or_core_bare_is_refused(self):
        for cmd in ("git config core.worktree /tmp/w", "git config --local core.worktree /tmp/w",
                    "git config --worktree core.worktree /tmp/w", "git config --global core.bare true",
                    "git config --system core.bare true", "git config --file .git/config core.worktree /tmp/w",
                    "git config -f .git/config core.bare true", "git config set core.worktree /tmp/w",
                    "git config --add core.worktree /tmp/w", "git config --replace-all core.bare true",
                    "git config \"core.worktree\" /tmp/w", "git config CORE.WORKTREE /tmp/w", "git -C . config core.bare true",
                    f"git config core.work{NL}tree /tmp/w", "git config $'core.worktree' /x",
                    # round 2: a later read word, a redirection, `--`; renames and copies into or out of core, edits
                    "git config core.worktree /tmp/x # get", "git config core.bare true > list",
                    "git config core.worktree get", "git 2>/dev/null config core.worktree /tmp/x",
                    "git -C . 2>&1 config core.bare true", "git config -- core.worktree /tmp/x",
                    "git config --rename-section foo core", "git config rename-section core foo",
                    "git config --copy-section foo core", "git config -e", "git config --edit", "git config edit",
                    # round 3, the coordinator's conservative rule: any option but one exact read makes it a write
                    "git config --fil .git/config core.worktree /tmp/w", "git config --typ bool core.bare true",
                    "git config -t bool core.bare true", "git config -zf .git/config core.worktree /tmp/w",
                    "git config --ren core foo", "git config --rename-s core foo", "git config --ed", "git config -le",
                    "git config alias.x core.worktree", "git config --global --get core.bare",
                    "git config --show-origin core.hooksPath", "git config --unset core.worktree",
                    "git config core.hooksPath /tmp/h"):  # the hooks path: already refused on main
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git config --get core.worktree", "git config get core.bare", "git config --list",
                    "git config -l", "git config core.editor vi",
                    "git config core.bare", "git config core.worktree", "git config --get-all core.bare",
                    "git config --rename-section foo bar", "git config user.name x", "git config --global user.email a@b"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S6_a_quoted_operand_shaped_like_a_redirection_is_an_operand(self):
        # Round 4: shlex drops the quotes, and a word shaped like a redirection was dropped as one; git gets it as an
        # operand, so the call writes the key.
        for key in ("core.worktree", "core.bare", "CORE.Worktree", "Core.BARE"):
            for form in ("git config {k} '>/tmp/w'", "git config {k} \"2>x\"", "X=1 git config {k} '<x'",
                         "cd . && git config {k} '>x'", "git config {k} '>x' # a comment",
                         "git config {k} \"&>x\""):
                cmd = form.format(k=key)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        # The over-block, a known limitation: a plain read with a redirection on the same call is no plain read.
        self.assertTrue(self.refused("git config core.bare 2>/dev/null"))
        self.assertFalse(self.refused("git config core.bare"))

    def test_HARN_041_S6_round_5_a_config_call_near_a_location_key_must_be_a_plain_read(self):
        # Round 5, the coordinator's rule: a line holding `config` and a location key word refuses each segment holding
        # `config` unless it is exactly a plain read, whatever quoting, escapes, comments or braces it uses.
        for cmd in ("git con\"\"fig core.worktree ../w", "git c\\onfig core.bare true", "git config core.worktree '&&' x",
                    "git config core.bare ';'", "A=a#b git config core.worktree ../w",
                    "git --namespace=a#b config core.worktree ../w", "A=a#b git config -e",
                    "git config {core.bare,true\\ }", "git config --get-regexp core", "git config --show-origin core.bare",
                    "git config --unset core.worktree", "k=core.bare; git config $k true",
                    "c=config; git $c core.bare true", "c=config; $g $c core.worktree /x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git config core.bare", "git config --get core.worktree", "git config get core.worktree",
                    "git config --get-all CORE.BARE", "git config --list", "git config -l", "git config core.editor vi",
                    "git config user.name x", "cd . && git config core.worktree", "echo config core.bare x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_round_5_a_moved_init_or_clone_is_refused(self):
        for cmd in ("git --git-dir=.git --work-tree=w init -q; git commit -m x", "git init --bare .git",
                    "git clone --bare src dst", "git init --separate-git-dir=/tmp/g", "git --work-tree=/tmp/w clone src",
                    "git --git-dir=/tmp/g init"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git init", "git init -q new-project", "git clone https://example.com/r.git"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_round_5_an_option_the_shell_builds_is_refused_on_any_line(self):
        for cmd in ("o=-work-tree=w; git -$o commit", "k=-tree; git --work$k=w commit", "o=--work-tre; git \"$o\"e=w commit",
                    "git -C $dir commit -m x", "git $opts", "git $(echo status)", "git --no-pager \"--$x\" push",
                    "git -c$k=v commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git -C \"$dir\" commit -m x", "git -c user.name=\"$N\" commit -m x", "git commit -m \"$msg\"",
                    "git push origin \"$branch\"", "git -C \"$REPO\" log --grep='fix$'", "git -C $dir status"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S2_S4_round_5_a_name_built_by_a_brace_or_a_nameref_is_refused(self):
        for cmd in ("export {F..G}IT_WORK_TREE=w; git commit -m x", "env {F..G}IT_WORK_TREE=w git commit",
                    "export {GIT_WORK_TRE,\"a b\"}E=w; git commit", "typeset -x {GIT_INDEX_F,\\ }ILE=/x; git commit",
                    "declare -n ref; ref=GIT_WORK_TRE$n; export ref=w; git commit",
                    "declare -n ref; for ref in GIT_WORK_TRE$n; do :; done; export ref=w; git commit",
                    "declare -n \"r;\" x$y; git commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        # Over-block, a known limitation: a brace list and a setting on a line that commits.
        self.assertTrue(self.refused("X=1 git commit -m 'touch {a,b}'"))
        self.assertTrue(self.refused("export X={a,b}; git status"))  # the brace list may be git's program word
        for cmd in ("echo {a,b}; git commit -m x", "declare -n r=x; echo $r"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_round_6_a_git_spelled_with_quotes_or_built_takes_no_built_option(self):
        for cmd in ("g''it $(printf -- --work-tree=w) commit -m x", "g\\it $(printf -- --work-tree=w) commit -m x",
                    "g\"i\"t `printf -- --work-tree=w` commit", "/usr/bin/g''it $(printf -- --work-tree=w) commit",
                    "command g''it $(printf -- --work-tree=w) commit", "G=git; $G $(printf -- --work-tree=w) commit",
                    "$(echo g''it) $(printf -- --work-tree=w) commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S2_round_6_a_name_built_by_a_runner_s_brace_or_a_substitution_is_refused(self):
        for cmd in ("/usr/bin/env {G..G}IT_WORK_TRE{E..E}=w git commit -m x",
                    "/usr/bin/env {G..G}IT_INDEX_FIL{E..E}=/x git commit -m x",
                    "/usr/bin/env {G,' '}IT_WORK_TRE{E,' '}=w git commit",
                    "export `printf GIT_WORK_TRE%s=w E`; git commit -m x", "declare -x `printf GIT_WORK_TRE%s=w E`; git commit",
                    "env `printf GIT_WORK_TRE%s=w E` git commit", "/usr/bin/env `printf GIT_WORK_TRE%s=w E` git commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("printf '%s\\n' \"$msg\" > f && git commit -F f", "read -r line <<< \"$x\"; git commit -m x",
                    "export PATH=\"$PATH:/opt/bin\"; git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_round_6_init_and_clone_option_prefixes_are_refused(self):
        for cmd in ("git init --sep ../x", "git init --separate-git=../x", "git init --sepa=../x", "git clone --bar src dst",
                    "git clone --separate-git-di=../g src dst"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git init --quiet new", "git clone --branch main https://example.com/r.git"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S6_round_6_an_alias_that_hides_config_or_init_is_refused(self):
        for cmd in ("git config alias.s config", "git config --add alias.s config", "git config set alias.s init",
                    "git config --replace-all alias.s '!sh -c x'", "git config alias.s '-c x=y config'",
                    "git config alias.s \"$v\"", "git s core.worktree ../w", "git con\"\"fig core.worktree ../w",
                    "c=config; git $c core.bare true"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git config alias.co checkout", "git config alias.st status", "git config --global alias.lg 'log --oneline'"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S3_round_6_everyday_commands_that_mention_config_and_core_pass(self):
        for cmd in ("git commit -m \"Update config for bare-metal deploys\"", "git commit -m \"move core config to env\"",
                    "cat config/bare.yml && git log", "git diff core config", "git add core config && git commit -m x",
                    "git commit -m \"$(cat <<'EOF'\nfeat: core config bare worktree\nEOF\n)\"", "echo config core.hooksPath x"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_round_7_init_s_shortest_bare_prefix_is_refused(self):
        for cmd in ("git init --b .git", "git init -q --b .git", "git init --template=. --b .git", "git -C .git init --b",
                    "cd .git; git init --b", "git clone --b src dst"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("git init --bar-unknown x"))

    def test_HARN_041_S1_S6_round_7_config_and_init_inside_a_quoted_script_are_refused(self):
        payloads = ("git config core.bare true", "git config core.worktree w", "git config --remove-section core",
                    "git init --ba .git")
        wrappers = ("bash -c -- '{p}'", "exec bash -c -- '{p}'", "command eval '{p}'", "builtin eval '{p}'",
                    "echo '{p}' | sh", "printf '%s\\n' '{p}' | bash", "trap '{p}' EXIT", "flock /tmp/l -c '{p}'")
        for wrapper in wrappers:
            for payload in payloads:
                cmd = wrapper.format(p=payload)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("bash -c 'git status'"))

    def test_HARN_041_S1_S6_round_7_punctuation_glued_to_the_last_word_hides_nothing(self):
        for cmd in ("(git config --remove-section core)", "time (git config --remove-section core)",
                    "true && (git config --remove-section core)", "git config --remove-section core>/dev/null",
                    "git config --remove-section core&", "git config --remove-section core&>/dev/null",
                    "git config --remove-section core<&-", "(git -C .git init --ba)", "(cd .git && git init --ba)",
                    "git -C .git init --ba>/dev/null", "git -C .git init --ba&>/dev/null", "(git config -e)",
                    "git config core.bare '>'", "git config core.bare \">x\"", "git 2>x config core.bare true"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git config --remove-section alias", "git commit -m \"core: fix\"", "git log --grep=core",
                    "git config core.bare"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S3_round_8_a_message_is_never_read_as_a_script(self):
        for cmd in ('git commit -m "core: read settings with git config"',
                    'git commit -m "fix bare repo: use git config instead of env"',
                    'git commit -am "refactor(core): move git config parsing"',
                    'git add src/core/x.ts && git commit -m "docs: git config tips"',
                    'git commit -m "docs: git config tips" && git push origin core',
                    'git tag -a v1.2.0 -m "core: git config support"', 'git stash push -m "bare: git config wip"',
                    'git log --grep "git config core"', 'git commit --message="core: git config"',
                    'git commit -m "use git --work-tree=. in CI"'):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in ("echo 'git config core.bare true' | sh", "printf '%s\\n' 'git init --ba .git' | bash",
                    "bash -c 'git config core.bare true'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_round_8_a_redirection_glued_to_git_or_its_options_hides_nothing(self):
        for cmd in ("git>/dev/null --work-tree=w commit -m x", "GIT_WORK_TREE=w git>/dev/null commit -m x",
                    "GIT_INDEX_FILE=/tmp/i9 git>/dev/null commit -m x", "export GIT_WORK_TREE=w; git>&2 commit -m x",
                    "git --work-tree>/dev/null w commit -m x", "git --git-dir>/dev/null .git --work-tree w commit -m x",
                    "(git>/dev/null --work-tree=w commit -m x)", "command git>/dev/null --work-tree=w commit -m x",
                    "/usr/bin/git>/dev/null --work-tree=w commit -m x",
                    "bash -c 'git>/dev/null --work-tree=w commit -m x'", "git</dev/null --work-tree=w commit -m x",
                    "git>>/tmp/l --work-tree=w commit -m x", "git&>/dev/null --work-tree=w commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("git status>/dev/null"))

    def test_HARN_041_S1_S2_S6_round_8_a_script_behind_name_or_option_equals_is_read(self):
        for cmd in ('env "GIT_EDITOR=git config core.bare true #" git commit',
                    'env "EDITOR=git config core.worktree w #" git commit',
                    'env "GIT_EDITOR=git init --bare .git #" git commit',
                    'env "PROMPT_COMMAND=git --work-tree=w commit -m x" bash -i </dev/null',
                    'script -q "--command=git --work-tree=w commit -m x" /dev/null',
                    'env "GIT_EXTERNAL_DIFF=git --work-tree=w commit -m x #" git diff HEAD',
                    'git rebase "--exec=git config core.bare true" HEAD~1',
                    'env "GIT_SEQUENCE_EDITOR=git config core.bare true #" git rebase -i HEAD~1',
                    "PROMPT_COMMAND='git --work-tree=w commit -m x' bash -i",
                    "GIT_EDITOR='git config core.bare true #' git commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_8_past_the_depth_a_word_naming_git_refuses(self):
        import shlex
        for payload in ("git config core.bare true", "git --work-tree=w commit -m x", "git init --bare .git",
                        "GIT_DIR=/x git commit"):
            for depth in range(1, 9):
                cmd = payload
                for _ in range(depth):
                    cmd = "bash -c " + shlex.quote(cmd)
                with self.subTest(payload=payload, depth=depth):
                    self.assertTrue(self.refused(cmd))
        self.assertTrue(self.refused("trap \"eval 'sh -c \\\"echo git config core.bare true | bash\\\"'\" EXIT"))

    def test_HARN_041_S1_S2_S6_round_9_a_shell_option_ending_in_m_hides_no_script(self):
        for cmd in ("bash -c -m 'git config core.bare true'", "sh -c -m 'git --work-tree=w commit -m x'",
                    "bash -c -m 'git init --bare .git'", "GIT_WORK_TREE=w bash -c -m 'git commit -m x'",
                    "GIT_INDEX_FILE=/tmp/i sh -c -m 'git commit -m x'", "bash -xm -c 'git config core.bare true'",
                    "bash -c -e -m 'git config core.bare true'", "trap \"bash -c -m 'git config core.bare true'\" EXIT",
                    "eval \"sh -c -m 'git config core.bare true'\"",
                    "echo \"bash -c -m 'git config core.bare true'\" | sh",
                    "bash -o errexit -c 'git config core.bare true'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S6_round_9_the_runner_list_reads_what_programs_run(self):
        # Round 9, the coordinator's positive list: what a shell, eval, trap, su or flock -c, script -c, env -S,
        # find -exec, xargs, watch, an interpreter's -c, an editor or prompt variable, or git's own -c runs.
        for cmd in ("su -c 'git config core.bare true'", "flock /tmp/l -c 'git init --bare .git'",
                    "script -q -c 'git --work-tree=w commit -m x' /dev/null", "find . -exec git config core.bare true \\;",
                    "python3 -c 'import os; os.system(\"git config core.bare true\")'", "watch 'git config core.bare true'",
                    "env -S 'git config core.bare true'", "git -c core.editor='git config core.bare true #' commit",
                    "bash <<<'git config core.bare true'", "cat <<EOF | bash\ngit config core.bare true\nEOF",
                    "bash <<'EOF'\ngit init --bare .git\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_round_9_everyday_words_and_heredoc_bodies_are_no_scripts(self):
        for cmd in ('gh pr create --title "fix: git init --bare fixture" --body x',
                    'gh pr comment 60 --body "run git config core.hooksPath .githooks once"',
                    'echo "Run git config core.hooksPath .githooks once per clone"', 'grep -rn "git init --bare" docs',
                    "sed -n '/git config core.bare/p' docs/design.md", 'rg "git config core.worktree" .',
                    'git grep "git config core.bare"', 'git log -S "git init --bare"', 'git log -G "git config core.bare"',
                    "awk '/git config core.bare/' f", "printf 'git config core.bare true\\n' > notes.txt",
                    'git commit -F - <<< "fix: git config core.bare true breaks CI"',
                    "cat > /tmp/msg.txt <<'EOF'\nfix: git config core.bare true and git init --bare\nEOF\n"
                    "git commit -F /tmp/msg.txt"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S6_round_10_echo_piped_into_a_wrapped_shell_is_read(self):
        for wrap in ("nice sh", "env sh", "timeout 5 sh", "command sh", "exec sh", "nohup sh", "setsid sh",
                     "stdbuf -oL sh", "ionice -c3 sh", "taskset -c 0 sh", "flock /tmp/l sh", "sudo -u root sh",
                     "env -i bash", "(sh)", "{ sh; }", "su", "script -q /dev/null", ". /dev/stdin", "source /dev/stdin"):
            for script in ("git config core.bare true", "GIT_WORK_TREE=w git commit -m x"):
                with self.subTest(wrap=wrap, script=script):
                    self.assertTrue(self.refused(f"echo '{script}' | {wrap}"))
        for cmd in ("echo 'git status' | nice sh", "echo hello | grep .", "git log | less",
                    "echo 'git config core.bare true' > notes.txt"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S6_round_10_env_split_string_in_a_cluster_is_read(self):
        for cmd in ("env -iS 'git config core.bare true'", "env -vS 'git --work-tree=w commit -m x'",
                    "env --split-string 'git config core.bare true'", "env --split-string='git init --bare .git'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S5_round_10_repeated_runner_words_take_linear_work(self):
        # Round 10: each repeated runner word read the words to the end (103 s at 40 KB). The work, counted in Python
        # lines run, must about double, not quadruple, when the repeats double; no clock is read.
        guard = self.module()

        def work(cmd: str) -> int:
            n = [0]

            def trace(frame, event, arg):
                if event == "line":
                    n[0] += 1
                return trace
            guard._SCRIPT_CACHE.clear()
            guard.word_lists.cache_clear()
            sys.settrace(trace)
            try:
                guard.bash_problem(cmd, [])
            finally:
                sys.settrace(None)
            return n[0]
        for unit in ("su ", "env ", "node ", "bash -c 'a b' "):
            with self.subTest(unit=unit):
                small, big = (work("git config user.name x; " + unit * k) for k in (400, 800))
                self.assertLess(big / small, 2.4)

    PAYLOADS = ("git config core.bare true", "git --work-tree=w commit -m x", "GIT_INDEX_FILE=i git commit -m x",
                "git init --bare .git")

    def test_HARN_041_S1_S2_S6_round_11_echo_piped_with_no_blank_after_the_pipe_is_read(self):
        for payload in self.PAYLOADS:
            for cmd in (f"echo '{payload}'|sh", f"echo '{payload}'|bash", f"echo '{payload}'|&sh",
                        f"echo '{payload}'|/bin/sh", f"printf '{payload}'|sh"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S6_round_11_compound_commands_redirections_and_comments_after_the_pipe_hide_no_shell(self):
        p = "git config core.bare true"
        for cmd in (f"echo '{p}' | (true; sh)", f"echo '{p}' | {{ true; sh; }}", f"echo '{p}' | if true; then sh; fi",
                    f"echo '{p}' | while true; do sh; done", f"echo '{p}' | for i in 1; do sh; done",
                    f"echo '{p}' | until false; do sh; done", f"echo '{p}' | 2>&1 sh", f"echo '{p}' | nice 2>&1 sh",
                    f"echo '{p}' | 0<&0 sh", f"echo '{p}' | # c\nsh", f"echo '{p}' | command . /dev/stdin",
                    f"echo '{p}' | X=1 . /dev/stdin", f"{{ true; sh; }} <<< '{p}'", f"if true; then sh; fi <<< '{p}'",
                    f"{{ true; sh; }} <<EOF\n{p}\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S6_round_11_stdin_shells_of_the_su_family_are_receivers(self):
        p = "git config core.bare true"
        for cmd in (f"echo '{p}' | newgrp", f"echo '{p}' | sg root", f"echo '{p}' | sudo -s", f"echo '{p}' | sudo --shell",
                    f"echo '{p}' | sudo -u root -s", f"sudo -s <<< '{p}'", f"echo '{p}' | runuser -u me",
                    f"sudo -s <<EOF\n{p}\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S6_round_11_abbreviated_long_options_carry_the_script(self):
        p = "git config core.bare true"
        for cmd in (f"env --split '{p}'", f"env --sp '{p}'", f"env --split-str='{p}'", f"env -i --split '{p}'",
                    f"su --comm '{p}'", f"su --comm='{p}'", f"su --session-comm '{p}'", f"runuser --com '{p}'",
                    f"script -q --comm '{p}' /dev/null", f"script -q --comm='{p}' /dev/null"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_round_11_everyday_pipes_and_message_heredocs_pass(self):
        for cmd in ('gh pr create --title "fix: git init --bare fixture" --body x',
                    'gh pr comment 60 --body "run git config core.hooksPath .githooks once"',
                    'grep -rn "git init --bare" docs', "sed -n '/git config core.bare/p' f",
                    'rg "git config core.worktree" .', "git log | grep sh", "ps aux | grep bash", "history | grep su",
                    "printf 'core.bare\\n' | grep -c core", "echo x | sudo tee /etc/f", "echo y | script_runner.py",
                    "ls | xargs wc -l", 'git commit -F - <<< "fix: git config core.bare true breaks CI"',
                    "git commit -F - <<'EOF'\nfix: git config core.bare true\nEOF",
                    "cat > /tmp/msg.txt <<'EOF'\nfix: git config core.bare true and git init --bare\nEOF\n"
                    "git commit -F /tmp/msg.txt"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S5_round_11_a_pipe_before_many_brackets_or_blanks_is_decided_in_time(self):
        # Round 11: a pattern over the raw text after a pipe was quadratic in brackets or blanks (30 s at 4 KB).
        # As the long-line test: the whole guard in a subprocess bounded within the hook budget, no clock read here.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece, post = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (16_000 // len(piece)) + post, [])\n")
        for pre, piece, post in (("git config user.name x; echo x |", "(", ""),
                                 ("git config user.name x; echo x |", " ", ""),
                                 ("git config user.name x; echo x |", "( ", ""),
                                 ('git config user.name x; git commit -m "echo x |', "(", '"')):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}\0{post}",
                                   text=True, capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_041_S5_round_11_shell_option_runs_and_traps_take_linear_work(self):
        # Round 11: each shell word inside a run of -o or -O values read the run again (93 s at 80 KB), and each trap
        # built the rest of the words. Counted in Python lines run, the work must about double with the repeats.
        guard = self.module()

        def work(cmd: str) -> int:
            n = [0]

            def trace(frame, event, arg):
                if event == "line":
                    n[0] += 1
                return trace
            guard._SCRIPT_CACHE.clear()
            guard.word_lists.cache_clear()
            sys.settrace(trace)
            try:
                guard.bash_problem(cmd, [])
            finally:
                sys.settrace(None)
            return n[0]
        for unit in ("sh -o ", "bash -O ", "trap "):
            with self.subTest(unit=unit):
                small, big = (work("git config user.name x; " + unit * k) for k in (400, 800))
                self.assertLess(big / small, 2.15)

    LINES = ("git config core.bare true", "git --work-tree=w commit -m x", "GIT_WORK_TREE=w git commit -m x",
             "git --git-dir=g commit -m x", "GIT_INDEX_FILE=i git commit -m x", "git init --bare b",
             "git config core.worktree /w")

    def test_HARN_041_S1_S2_S6_round_12_a_false_heredoc_start_hides_no_later_line(self):
        # Round 12: a raw pattern took a here-string, a shift, a comment or a quote for a heredoc start, and the lines
        # after it were dropped up to a "delimiter" or to the end. Starts are the lexer's now; an unended body is kept.
        for p in self.LINES:
            for cmd in (f"cat <<<x\n{p}", f"((x=1<<3))\n{p}", f"echo $((1<<2))\n{p}", f"ls # <<x\n{p}",
                        f'echo "<<EOF"\n{p}\nEOF', f"grep -c '<<END' README.md\n{p}", f"x=${{y:-<<E}}\n{p}\nE",
                        f"cat <<EOF\nb\nEOF)\n{p}\nEOF", f"cat <<EOF\nb\nEOF \n{p}\nEOF", f"cat <<EOF\n{p}"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_12_heredoc_bodies_stay_where_a_receiver_is_anywhere_in_the_command(self):
        # Round 12, the coordinator's fed rule: a body was kept only when its start line named a receiver.
        for p in self.LINES:
            for cmd in (f"{{\nsh\n}} <<EOF\n{p}\nEOF", f"cat <<EOF |\n{p}\nEOF\nsh", f"{{\ncat <<EOF\n{p}\nEOF\n}} | sh",
                        f"(\ncat <<EOF\n{p}\nEOF\n) | sh", f"if true; then\nsh\nfi <<EOF\n{p}\nEOF",
                        f"for i in 1; do\nsh\ndone <<EOF\n{p}\nEOF", f"f() {{ sh; }}\nf <<EOF\n{p}\nEOF",
                        f"{{\nsh\n}} <<-EOF\n\t{p}\n\tEOF", f"{{\nsh\n}} <<'EOF'\n{p}\nEOF", f"{{\nsh\n}} <<A <<B\nx\nA\n{p}\nB",
                        f"cat <<EOF | sed s/x/y/ |\n{p}\nEOF\nsh", f"cat <<EOF |\n{p}\nEOF\n. /dev/stdin"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_round_12_a_body_written_to_a_file_or_read_by_an_interpreter_is_no_shell_line(self):
        # Round 12: the built-option rules read every heredoc body as shell; main allowed these.
        for cmd in ("cat > hooks.sh <<'EOF'\ngit \"$@\"\nEOF", "cat > deploy.sh <<'EOF'\ngit $GIT_OPTS commit -m release\nEOF",
                    "tee scripts/release.sh <<'EOF' >/dev/null\ngit \"$cmd\" --quiet\nEOF",
                    "cat > tool.py <<'EOF'\nsubprocess.run([\"git\", \"status\"])\nEOF",
                    "python3 - <<'EOF'\nimport subprocess\nsubprocess.run([\"git\", \"status\"])\nEOF",
                    "cat > hooks.sh <<'EOF'\ngit \"$@\"\nEOF\ngit add .\ngit status",
                    "cat > tool.py <<'EOF'\nsubprocess.run([\"git\", \"status\"])\nEOF\npython3 tool.py",
                    "echo $((1<<3)); git status", "grep -c '<<END' README.md && git log"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_12_glued_command_values_and_escaped_newlines_in_fed_text_are_read(self):
        for p in self.LINES:
            for cmd in (f"su -c'{p}'", f"runuser -c'{p}' me", f"script -qc'{p}' /dev/null",
                        f"printf 'x\\n{p}\\n' | sh", f"echo -e 'x\\n{p}' | sh", f"echo 'x\\n{p}' | sh",
                        f"printf 'x\\012{p}' | sh", f"printf 'x\\x0a{p}' | bash", f"sh <<< $'x\\n{p}'"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        for cmd in ("printf 'a\\nb\\n' | sort", "echo -e 'a\\tb' | cut -f1", "su -c 'id' me"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S5_round_12_heredoc_starts_with_no_delimiter_take_linear_work(self):
        # Round 12: each unended body is looked for to the end of the command; past four times its length, no more
        # bodies are looked for (they stay commands). Counted in Python lines run, the work must about double.
        guard = self.module()

        def work(cmd: str) -> int:
            n = [0]

            def trace(frame, event, arg):
                if event == "line":
                    n[0] += 1
                return trace
            for cache in (guard._SCRIPT_CACHE, guard._PIECES, guard._SCAN):
                cache.clear()
            guard.word_lists.cache_clear()
            sys.settrace(trace)
            try:
                guard.bash_problem(cmd, [])
            finally:
                sys.settrace(None)
            return n[0]
        for unit in ("cat <<EOF\n", "cat <<A <<B <<C\n", "cat <<EOF\nEOF)\n", "{\nsh\n} <<E\nx\nE\n"):
            with self.subTest(unit=unit):
                small, big = (work("git config user.name x\n" + unit * k) for k in (200, 400))
                self.assertLess(big / small, 2.15)

    def test_HARN_041_S3_read_only_git_with_the_same_options_passes(self):
        for option in OPTIONS:
            for sub in ("status", "log --oneline", "diff HEAD", "show HEAD", "rev-parse HEAD", "ls-files"):
                cmd = f"git {option} {sub}"
                with self.subTest(cmd=cmd):
                    self.assertFalse(self.refused(cmd) and "core." not in option)  # -c core.* is refused on main
        for cmd in ("GIT_DIR=/tmp/g git status", "GIT_WORK_TREE=/tmp/w git diff", "GIT_INDEX_FILE=/tmp/i git add -A",
                    "git --git-dir=\"$GD\" log --format='%H$'", "git --git-dir=/tmp/g log | less",
                    "git -C /tmp/w commit -m x", "git -C /tmp/w push", "git commit -m x", "git push origin topic",
                    "git --git-dir=.git commit -m x", "git --git-dir .git --work-tree . commit -m x",
                    "unset GIT_DIR; git commit -m x", "grep -rn GIT_DIR .", "git rev-parse --git-dir",
                    "git log --grep=--work-tree", "export PATH=$PATH:/opt/bin && git commit -m x",
                    "git commit -F- <<'EOF'\nGIT_DIR=/x and --git-dir=/x are refused\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        self.assertEqual(self.bash("git --work-tree=/tmp/w status"), 0)
        self.assertEqual(self.bash("git -C /tmp/w commit -m x"), 0)

    def test_HARN_041_S4_every_reading_builds_the_words(self):
        # A continuation (the lexer's and main's blank reading, the bare one), ANSI-C quoting, a parameter default.
        for cmd in (f"git --git-d{NL}ir=/tmp/g commit", f"git --work-tree=/tmp/w com{NL}mit", f"GIT_D{NL}IR=/x git commit",
                    f"export GIT_IN{NL}DEX_FILE=/x; git commit", "git $'--work-tree'=/tmp/w commit",
                    "git $'\\x2d-git-dir'=/tmp/g commit", "$'GIT_DIR'=/x git commit", "export $'GIT_\\x44IR'=/x; git commit",
                    "git ${x:---git-dir}=/tmp/g commit", "git ${x:---git-dir=/tmp/g} commit", "${x:-GIT_DIR}=/x git commit",
                    "export ${x:-GIT_DIR}=/x; git commit", "git \"--work-tree\"=/tmp/w commit", "git --work''-tree=/tmp/w commit",
                    "GIT_\"DIR\"=/x git commit", f"# it's\ngit --git-dir=/tmp/g commit{NL} -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_S4_breaker_round_1_spellings_are_refused(self):
        # Round 1: a word holding a blank in an option slot, git named by a substitution or a brace, a redirection
        # among git's options, a name built by a brace or after any setter or as a nameref's value, xargs adding the
        # subcommand, options built from data, --shallow-file's value.
        for cmd in ("git --git-dir=\"/tmp/a b\" commit -m x", "git --work-tree '/tmp/a b' merge topic",
                    "git -C \"my dir\" --work-tree /tmp/w commit -m x", "git --namespace 'a b' --git-dir=/tmp/g commit",
                    "git --git-dir=/tmp/g \"$(echo commit)\"", "$(which git) --git-dir=/tmp/g commit",
                    "`command -v git` --work-tree=/tmp/w push", "nice $(which git) --git-dir=/tmp/g commit",
                    "export {GIT_DI,X}R=/tmp/g; git commit -m x", "env {GIT_DI,X}R=/tmp/g git commit -m x",
                    "e=; set -a; read GIT_D${e}IR <<< /tmp/g; git commit", "e=; set -a; printf -v GIT_D${e}IR /tmp/g; git commit",
                    "e=; declare -n r=GIT_D${e}IR; export r=/tmp/g; git commit",
                    "n=GIT; n+=_DIR; declare -n r=\"$n\"; r=/tmp/g; export r; git commit -m x",
                    "git 2>/dev/null --git-dir=/tmp/g commit -m x", "git > /dev/null --work-tree=/tmp/w commit -m x",
                    "{git,} --git-dir=/tmp/g commit", "{git,--git-dir=/tmp/g} commit",
                    "nice git${IFS}--git-dir=/tmp/g${IFS}commit -m x", "echo commit | xargs git --git-dir=/tmp/g",
                    "echo --git-dir=/tmp/g commit | xargs git", "git $(printf -- '--git-\\x64ir=/tmp/g') commit -m x",
                    "git --shallow-file x --git-dir=/tmp/g commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("git -C \"$D\" commit -m x", "printf '%s\\n' \"$x\"; git commit -m x", "echo {a,b}; git commit -m x",
                    "eval \"$(ssh-agent -s)\" && git push", "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S2_breaker_round_2_on_a_location_line_an_expansion_is_refused(self):
        # Round 2, the coordinator's simpler rule: on a line that names or sets another location, an expansion outside
        # single quotes, a glob or a brace list, or xargs, may build a git the guard can't name, behind any runner.
        for cmd in ("g=git; GIT_DIR=/tmp/x env $g commit -m x", "g=git; env $g --git-dir=/tmp/x commit -m x",
                    "GIT_DIR=/tmp/x nice ../bin/g?t commit -m x", "GIT_DIR=/tmp/x nice \"$G\"t commit -m x",
                    "GIT_DIR=/tmp/x exec -a x ${G}t commit", "echo commit | xargs -Istatus git --git-dir=/tmp/x status -m x",
                    "echo commit | GIT_DIR=/tmp/x xargs -Ishow git show",
                    "echo --git-dir=/tmp/x | xargs -I-p git -p commit -m x", "GIT_DIR=/tmp/x bash <<<'git commit -m x'",
                    "GIT_DIR=/tmp/x source /dev/stdin <<<'git commit -m x'",
                    "export GIT_DIR=/tmp/x; cat <<EOF | bash\ngit commit -m x\nEOF",
                    "export GIT_DIR=/tmp/x; cat <<E\nit's\nE\n$g commit", "echo $GIT_DIR; $g commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("printf -v msg 'release %s' \"$v\"; git commit -m \"$msg\"", "read -r -p \"$prompt\" ans; git commit -m x",
                    "git --git-dir \"$GD\" log --format='%H$'", "GIT_DIR=/tmp/g git log --format='%H %s'"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S5_round_9_nested_inline_scripts_are_read_once(self):
        # Round 9: script texts were read again per reading and per depth (93 s at 80 KB); each is read once now.
        code = ("import sys, shlex; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "t = 'C=' + 'x ' * 40000\n"
                "for i in range(3): t = chr(65 + i) + '=env ' + shlex.quote(t) + ' z'\n"
                "s = 'echo --work-tree; git init; git config core.bare; echo a\\\\\\nb; env ' + shlex.quote(t)\n"
                "guard.bash_problem(s, [])\n")
        r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], text=True, capture_output=True, timeout=30,
                           env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_041_S5_each_segment_is_read_once(self):
        # Round 1: whether a segment holds an expansion outside quotes was worked out once per git word in it.
        guard = self.module()
        cmd = "--git-dir $'a' " + "git " * 2000
        with unittest.mock.patch.object(guard, "unquoted", wraps=guard.unquoted) as unq:
            guard.location_problem(cmd)
            self.assertLess(unq.call_count, 10)

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_041_S1_S2_S4_bash_hands_git_another_location(self):
        # The oracle: bash runs each refused command in a throwaway directory with git as a logging stub (a function
        # bash imports, in shells it starts too), and git gets a hook-running subcommand with another location: an
        # option of its own before the subcommand, or a location variable in its environment.
        cmds = ["git --work-tree=/tmp/w commit -m x", "{ git --git-dir /tmp/g merge x; }", "git $'--work-tree'=/tmp/w commit",
                f"git --git-d{NL}ir=/tmp/g commit", "git ${x:---git-dir}=/tmp/g commit", "o=--git-dir=/tmp/g; git $o commit",
                "GIT_DIR=/x git commit", "export GIT_INDEX_FILE=/x; git commit", "set -a; GIT_WORK_TREE=/x; git commit",
                "x=GIT_DIR; export \"$x=/x\"; git commit", f"GIT_D{NL}IR=/x git commit", "$'GIT_DIR'=/x git commit 2>/dev/null; export $'GIT_DIR'=/x; git commit",
                "GIT_DIR=/x bash -c 'git commit'", "read GIT_COMMON_DIR <<< /x; export GIT_COMMON_DIR; git commit"]
        for cmd in cmds:
            with self.subTest(cmd=cmd), tempfile.TemporaryDirectory() as d:
                self.assertTrue(self.refused(cmd))
                stub = (f"() {{ printf '%s\\t%s\\n' \"$*\" \"${{GIT_DIR-}}${{GIT_WORK_TREE-}}${{GIT_INDEX_FILE-}}"
                        f"${{GIT_COMMON_DIR-}}\" >> {d}/log; }}")
                subprocess.run([BASH, "-c", cmd], cwd=d, capture_output=True, stdin=subprocess.DEVNULL,
                               env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "BASH_FUNC_git%%": stub}, timeout=10)
                with open(f"{d}/log") as f:
                    log = f.read()
                rows = [line.split("\t") for line in log.splitlines()]
                moved = any(set(args.split()) & {"commit", "merge"} and
                            ("--work-tree=" in args or "--git-dir" in args or env) for args, env in rows)
                self.assertTrue(moved, log)

    def test_HARN_041_S5_a_command_without_location_text_is_not_read_further(self):
        guard = self.module()
        for cmd in ("git status", "git commit -m x", "git push origin topic", "pytest -q && git commit -am x",
                    "export PATH=$PATH:/x && git commit -m x"):
            with self.subTest(cmd=cmd), unittest.mock.patch.object(guard, "location_scan",
                                                                   wraps=guard.location_scan) as scan:
                self.assertIsNone(guard.bash_problem(cmd, []))
                scan.assert_not_called()

    def test_HARN_041_S5_a_long_line_is_decided_in_time(self):
        # As ESC-279's: the whole guard on an 80 KB line of each form, in a subprocess bounded within the hook budget.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (80_000 // len(piece)), [])\n")
        for pre, piece in (("git --git-dir=/x log ", "a "), ("git ", "--git-dir=/x "), ("", "GIT_DIR=/x "),
                           ("export GIT_DIR=/x; ", "git status; "), ("", "git --work-tree=/x status; "),
                           ("GIT_DIR=/x echo ", "'a b' "), ("", "export \"$x\"; "), ("git --git-dir=/x log ", "\"a b\" "),
                           ("", "git "), ("", "git $(x) "),  # after round 2: a prefilter scanned from each git
                           # round 4: one long word on a location line, and setters repeated
                           ("git --git-dir=/x log ", "a" * 80_000), ("GIT_DIR=/x ", "b" * 80_000),
                           ("", "export a "), ("", "declare -n r "),
                           # round 5: repeated setters after location text (setter_names was quadratic)
                           ("git --git-dir=x status ", "read "), ("echo core.bare ", "read "),
                           ("echo --bare ", "export x "), ("echo --bare ", "eval "),
                           # round 6: brace matches were quadratic; chains of git words in the built-option rule
                           ("echo {", ","), ("echo GIT_DIR {", ","), ("git config core.bare {", ","),
                           ("", "git '-x' "), ("", "g''it -x "),
                           # round 7: each config or init call took the rest of its segment again
                           ("", "git config -- "), ("", "git 2>x config "), ("", "git init x "),
                           # round 8: both readings in the location rules, script words behind NAME=
                           ("", "git>/dev/null status "), ("", "env \"A=b c\" git status ")):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    ROUND_13 = LINES + ("GIT_CONFIG_GLOBAL=tmp_g git commit -qm x",)

    def test_HARN_041_S1_S2_S6_round_13_a_line_that_only_starts_with_the_delimiter_ends_no_body(self):
        # Round 13: a body with no delimiter line was read as commands, and a heredoc started inside it hid the lines
        # the shell runs after the real delimiter. Once a body stays commands, no later start drops a line.
        for p in self.ROUND_13:
            for cmd in (f"cat <<EOF\nEOFX\n: <<X\nEOF\n{p}\nX", f"cat <<EOF\n EOF\n: <<X\nEOF\n{p}\nX",
                        f"cat <<EOF\nEOF \n: <<X\nEOF\n{p}\nX", f"cat <<END\nENDPOINT=1\n: <<X\nEND\n{p}\nX",
                        f"cat <<-EOF\n\tEOFX\n: <<X\nEOF\n{p}\nX"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_13_quoted_heredoc_bodies_stay_where_a_shell_reads_them(self):
        # Round 13: a quoted delimiter's body was dropped unless a shell word came before the start on its line.
        for p in self.ROUND_13:
            for cmd in (f"(bash) <<\\EOF\n{p}\nEOF", f"{{ bash; }} <<\\EOF\n{p}\nEOF", f"{{\nbash\n}} <<\\EOF\n{p}\nEOF",
                        f"if true; then\nsh\nfi <<\\EOF\n{p}\nEOF", f"f() {{ sh; }}\nf <<\\EOF\n{p}\nEOF",
                        f"cat <<\\EOF |\n{p}\nEOF\nsh", f"(sh) <<$'EOF'\n{p}\nEOF", f"(sh) <<'E F'\n{p}\nE F"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        for cmd in ("cat <<\\EOF\nGIT_CONFIG_GLOBAL=tmp_g git commit -qm x\nEOF",
                    "grep -c x <<'EOF'\ngit config core.bare true\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_13_a_comment_after_an_arithmetic_command_starts_no_heredoc(self):
        # Round 13: a `#` glued after `((…))` starts a comment; after `$((…))` it stays part of the word.
        for p in self.ROUND_13:
            for cmd in (f"((1))#<<EOF\n{p}\nEOF", f"((x=1)) #<<EOF\n{p}\nEOF"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("x=$((1))#a; echo $x"))

    def test_HARN_041_S1_S2_S6_round_13_the_restricted_shell_reads_scripts(self):
        # Round 13: rbash was missing from the shells; text echoed into a shell is read for the location lines (main
        # reads no echoed text for its env rule, with any shell).
        for p in self.ROUND_13:
            for cmd in (f"rbash -c '{p}'", f"cat <<EOF | rbash\n{p}\nEOF"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        for p in self.LINES:
            with self.subTest(p=p):
                self.assertTrue(self.refused(f"echo '{p}' | rbash"))

    def test_HARN_041_S1_S2_S6_round_14_main_s_env_rule_reads_a_shell_heredoc_after_an_unread_one(self):
        # Round 14: round 13's seal kept a later heredoc a shell reads from main's HARN-032 env rule, where an earlier
        # heredoc's end or delimiter word was not found; the env rule also reads the heredocs as main's lines do.
        body = "git commit -qm x\nB"
        for cmd in (f"cat <<EOF\n EOF\nEOF\nGIT_CONFIG_GLOBAL=tmp_g sh <<B\n{body}",
                    f"x=$(cat <<'EOF'\na\nEOF)\nGIT_CONFIG_GLOBAL=tmp_g sh <<B\n{body}",
                    f'cat <<"$x"\n$x\nGIT_CONFIG_GLOBAL=tmp_g sh <<B\n{body}',
                    f"cat <<EOF\nEOF)\nEOF\nHOME=tmp_h bash <<B\n{body}",
                    f"cat <<EOF\nEOF)\nEOF\nGIT_CONFIG_GLOBAL=tmp_g rbash <<B\n{body}"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("cat <<\\EOF\nGIT_CONFIG_GLOBAL=tmp_g git commit -qm x\nEOF",
                    "msg=$(cat <<'EOF'\nfeat\nEOF)\ngit commit -m \"$msg\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    WONT = "cat <<EOF\nwon't\nEOF"

    def test_HARN_041_S1_S2_S6_round_15_a_quote_in_a_kept_body_hides_no_location_command(self):
        # Round 15: with a receiver in the command every body stays in place, and an apostrophe in one body paired with
        # one in a later body, hiding the commands between them.
        for p in ("git config core.bare true", "git config core.hooksPath x", "GIT_INDEX_FILE=tmp_i git commit -qm x"):
            with self.subTest(p=p):
                self.assertTrue(self.refused(f"cat <<EOF\ndon't\nEOF\n{p}\nsh -c true\n{self.WONT}"))

    def test_HARN_041_S1_S2_S6_round_15_a_quote_in_an_unended_body_hides_no_location_command(self):
        # Round 15: a body line that begins with the delimiter leaves the body read as commands, and its quote spilled.
        self.assertTrue(self.refused(f"cat <<EOF\n EOF\ndon't\nEOF\ngit config core.bare true\n{self.WONT}"))

    def test_HARN_041_S6_round_15_main_s_env_rule_sees_settings_between_quoted_bodies(self):
        # Round 15: the same quote pairing kept a setting from main's HARN-032 env rule (main refused these).
        self.assertTrue(self.refused(
            f"cat <<EOF\ndon't\nEOF\nGIT_CONFIG_GLOBAL=tmp_g git commit -qm x\nsh -c true\n{self.WONT}"))
        self.assertTrue(self.refused(
            f"cat <<EOF\n EOF\ndon't\nEOF\nexport GIT_CONFIG_GLOBAL=tmp_g\ngit commit -qm x\n{self.WONT}"))

    def test_HARN_041_S3_round_15_a_commit_message_heredoc_after_a_shell_command_passes(self):
        # Round 15: round 14's line join took a shell run earlier on the line for the heredoc's reader (main allowed).
        self.assertFalse(self.refused("sh scripts/test.sh && git commit -m \"$(cat <<'EOF'\nfix: HOME handling\n\n"
                                      "We now set HOME= only for the child.\nEOF\n)\" && git push"))
        self.assertFalse(self.refused(
            "bash scripts/verify.sh && git commit -m \"$(cat <<'EOF'\nfix: keep PATH=/usr/bin in hooks\nEOF\n)\""))

    def test_HARN_041_S6_round_15_a_setting_for_eval_reading_a_heredoc_stays_refused(self):
        self.assertTrue(self.refused("GIT_CONFIG_GLOBAL=tmp_g eval \"$(cat <<B\ngit commit -qm x\nB\n)\""))

    def test_HARN_041_S3_round_15_a_setting_in_a_body_only_cat_reads_still_passes(self):
        self.assertFalse(self.refused("cat <<\\EOF\nGIT_CONFIG_GLOBAL=tmp_g git commit -qm x\nEOF"))

    def test_HARN_041_S1_S2_S6_round_16_a_dot_after_assignments_redirections_or_options_reads_its_heredoc(self):
        # Round 16: `.` counted as a receiver only first, after a reserved word or after an operator, so after an
        # assignment, a redirection with its target or a leading word's option every body was dropped.
        for cmd in ("x=1 . /dev/stdin 2>&1 <<'B'\ngit config core.bare true\nB",
                    "x=1 . /dev/stdin <<'B'\nexport GIT_INDEX_FILE=tmp_i\nB\ngit commit -qm x",
                    "GIT_INDEX_FILE=tmp_i . /dev/stdin <<'B'\ngit commit -qm x\nB",
                    "time -p . /dev/stdin 2>&1 <<'B'\ngit config core.bare true\nB"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S6_round_16_settings_in_a_heredoc_read_by_source_or_eval_last(self):
        # Round 16: a body read by `.`, source or eval was joined onto its line, so an export in it counted for no
        # later line of main's HARN-032 env rule (main refused the first two).
        for cmd in ("x=1 . /dev/stdin 2>&1 <<\\B\nGIT_CONFIG_GLOBAL=tmp_g git commit -qm x\nB",
                    "source /dev/stdin <<\\B\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x",
                    "source /dev/stdin <<'B'\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_round_16_everyday_source_and_commit_messages_pass(self):
        self.assertFalse(self.refused("source .venv/bin/activate && cat <<'EOF' > notes.md\nwe set PATH=/x here\nEOF"))
        self.assertFalse(self.refused("x=1 git commit -m \"$(cat <<'EOF'\nfix: it's done\nEOF\n)\""))

    def test_HARN_041_S6_round_17_a_quote_in_a_sourced_body_hides_no_setting(self):
        # Round 17: round 16's in-place copy of a body source reads could close a quote its joined line opened, hiding
        # the export and the commit line from main's HARN-032 env rule (main refused both).
        self.assertTrue(self.refused("source /dev/stdin <<'B'\nexport GIT_CONFIG_GLOBAL=tmp_g\n# it's\nB\ngit commit -qm x"))
        self.assertTrue(self.refused(
            "source /dev/stdin <<'B'\nexport GIT_CONFIG_GLOBAL=tmp_g\ncat <<'X'\nit's\nX\nB\ngit commit -qm x"))

    DOT_TAIL = " . /dev/stdin <<'B'\nexport GIT_INDEX_FILE=tmp_i\nB\ngit commit -qm x"

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_two_redirections_reads_its_heredoc(self):
        self.assertTrue(self.refused("2>&1 >/dev/null" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_a_named_fd_redirection_reads_its_heredoc(self):
        self.assertTrue(self.refused("{fd}>/dev/null" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_an_array_assignment_reads_its_heredoc(self):
        self.assertTrue(self.refused("a[1]=2" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_every_option_of_time_reads_its_heredoc(self):
        self.assertTrue(self.refused("time -p --" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_an_assignment_glued_to_a_substitution_reads_its_heredoc(self):
        self.assertTrue(self.refused("D=$(pwd)/x" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_a_substituted_redirection_target_reads_its_heredoc(self):
        self.assertTrue(self.refused(">$(pwd)/tmp_log" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_a_quoted_newline_reads_its_heredoc(self):
        self.assertTrue(self.refused("x='a\nb'" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_17_a_dot_after_a_backquoted_assignment_reads_its_heredoc(self):
        self.assertTrue(self.refused("x=`printf a`" + self.DOT_TAIL))

    def test_HARN_041_S6_round_17_a_dot_after_redirections_counts_for_main_s_env_rule(self):
        # Main refused this one; round 16's dot_starts took the earlier target for the later operator's fd number.
        self.assertTrue(self.refused("<&0 >/dev/null . /dev/stdin <<\\B\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x"))

    def test_HARN_041_S3_round_17_everyday_commit_messages_with_apostrophes_pass(self):
        for cmd in ("find . -name '*.py' | head && git commit -m \"$(cat <<'EOF'\nfix: it's done, HOME= now set\nEOF\n)\"",
                    "eval \"$(ssh-agent -s)\" && git commit -m \"$(cat <<'EOF'\nfeat: don't touch PATH=\nEOF\n)\"",
                    "git add . && git commit -m \"$(cat <<'EOF'\nchore: it's x\nEOF\n)\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S3_round_18_archives_named_by_a_substitution_before_a_commit_heredoc_pass(self):
        for cmd in ("tar -czf backup-$(date +%F).tgz . && git commit -m \"$(cat <<'EOF'\ndocs: mention core.bare\nEOF\n)\"",
                    "zip -r out-$(date +%s).zip . && git commit -m \"$(cat <<'EOF'\ndocs: core.hooksPath, GIT_DIR\nEOF\n)\"",
                    "tar -czf b-$(date +%F).tgz . && git commit -m \"$(cat <<'EOF'\ndocs: --work-tree and --bare\nEOF\n)\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_18_a_dot_after_a_subscript_with_blanks_reads_its_heredoc(self):
        self.assertTrue(self.refused("a[1 + 1]=2" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_18_a_dot_after_an_arithmetic_assignment_with_blanks_reads_its_heredoc(self):
        self.assertTrue(self.refused("x=$[1 + 1]" + self.DOT_TAIL))

    def test_HARN_041_S1_S2_S6_round_18_a_dot_after_a_subscript_or_expansion_with_a_newline_reads_its_heredoc(self):
        for prefix in ("a[ 1 ]=2", "a[1\n]=2", "x=${y#\n*}"):
            with self.subTest(prefix=prefix):
                self.assertTrue(self.refused(prefix + self.DOT_TAIL))

    def test_HARN_041_S6_round_18_a_quote_in_ansi_c_text_or_a_sourced_body_s_heredoc_counts_for_main_s_env_rule(self):
        # Main refused this one; a quote in `$'…'` and one in the sourced body's own heredoc hid the export.
        self.assertTrue(self.refused("source /dev/stdin <<\\B\necho $'\\''\nexport GIT_CONFIG_GLOBAL=tmp_g\n"
                                     "cat <<-'X'\n\tit's\n\tX\nB\ngit commit -qm x"))

    def test_HARN_041_S3_round_18_a_docker_build_before_a_commit_heredoc_passes(self):
        self.assertFalse(self.refused("docker build -t app:latest . && git commit -m \"$(cat <<'EOF'\nci: build\nEOF\n)\""))

    def test_HARN_041_S3_round_18_ansi_c_text_before_a_commit_passes(self):
        self.assertFalse(self.refused("echo $'a\\tb' && git commit -m x"))

    def test_HARN_041_S1_S2_S6_round_19_a_dot_after_a_quoted_parenthesis_in_a_glued_substitution_reads_its_heredoc(self):
        for cmd in ("time x=a$( echo ^$ '(' )]=1 . /dev/fd/0 <<'B'\nexport GIT_INDEX_FILE=tmp_i\nB\ngit commit -qm x",
                    "{\nx=$(printf %s a$ \"(\")z . /dev/stdin\n} <<'B'\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S2_S6_round_19_a_dot_after_a_backquoted_command_with_punctuation_reads_its_heredoc(self):
        self.assertTrue(self.refused("x=`true; echo`" + self.DOT_TAIL))

    def test_HARN_041_S3_round_19_a_commit_heredoc_after_a_multi_line_quoted_message_passes(self):
        self.assertFalse(self.refused("git commit -m \"subject\n\nbody\" && git add . && git commit -F - <<'EOF'\n"
                                      "keep PATH=/usr/bin and HOME= for git commit\nEOF"))

    def test_HARN_041_S3_round_19_a_message_holding_a_dollar_quote_passes(self):
        for cmd in ("git add -A && git commit -m \"$(cat <<'EOF'\nHOME=/tmp git commit is refused now\nthe $'s are gone\n"
                    "EOF\n)\" && git log --format='%h'",
                    "sed -i 's/a$/b/' f && git commit -F - <<'EOF'\nkeep PATH=/usr/bin and HOME= for git commit\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_041_S6_round_19_a_quoted_or_escaped_dot_or_source_counts_for_main_s_env_rule(self):
        # Main refused these; round 18's sourced-body reading looked only for the bare words.
        body = " /dev/stdin <<\\B\ncat <<-'X'\n\tit's\n\tX\nexport GIT_CONFIG_GLOBAL=tmp_g\ncat <<'X'\nit's\nX\nB\ngit commit -qm x"
        for word in ('"."', "\\source"):
            with self.subTest(word=word):
                self.assertTrue(self.refused(word + body))

    def test_HARN_041_S6_round_19_round_18_s_ansi_c_quote_in_a_sourced_body_still_refuses(self):
        self.assertTrue(self.refused("source /dev/stdin <<\\B\necho $'\\''\nexport GIT_CONFIG_GLOBAL=tmp_g\n"
                                     "cat <<-'X'\n\tit's\n\tX\nB\ngit commit -qm x"))

    def test_HARN_041_S3_round_19_ansi_c_text_before_a_commit_still_passes(self):
        self.assertFalse(self.refused("echo $'a\\tb' && git commit -m x"))

    def test_HARN_041_S6_round_20_a_quote_in_a_double_quoted_substitution_hides_no_sourced_body(self):
        # Main allowed these; round 19's open-quote reading misread the line, so the body was not read in place.
        body = "<<'B'\nGIT_CONFIG_GLOBAL=tmp_g\ncat <<'X'\nit's\nX\nB\n"
        for cmd in (". /dev/stdin 'x|y' \"$(printf %s \"'\")\" " + body + "git commit -qm x",
                    "{ . /dev/stdin 'x|y' \"$(printf %s \"'\")\" " + body + "}\ngit commit -qm x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_041_S1_S6_round_20_a_long_line_of_many_heredocs_is_read_once_per_line(self):
        # Each start line's tests are read once, so this finishes well inside the hook's timeout (no wall-clock check).
        cmd = ("x=$(true) " * 4000 + ". /dev/stdin " + " ".join(f"<<A{i}" for i in range(2000)) + "\n" +
               "".join(f"b\nA{i}\n" for i in range(2000)) + "git config core.bare true")
        self.assertTrue(self.refused(cmd))

    def test_HARN_041_S3_round_20_a_quote_in_a_substitution_before_a_commit_heredoc_passes(self):
        self.assertFalse(self.refused("echo \"$(echo \"it's\")\" && git add . && git commit -F - <<'EOF'\nchore: docs\nEOF"))

    def test_HARN_041_S3_round_20_round_19_s_multi_line_message_case_still_passes(self):
        self.assertFalse(self.refused("git commit -m \"subject\n\nbody\" && git add . && git commit -F - <<'EOF'\n"
                                      "keep PATH=/usr/bin and HOME= for git commit\nEOF"))


if __name__ == "__main__":
    unittest.main()
