"""HARN-052: the guard reads git config that names programs, and where a hook-running git starts.
Run: python3 -m unittest discover -s tests"""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

TRUSTED = Path(__file__).resolve().parents[1] / "hooks/trusted.py"


def hook_seconds() -> float:
    """The hook entry's budget for one guard decision (hooks/trusted.py's GUARD_SECONDS)."""
    spec = importlib.util.spec_from_file_location("trusted_budget", TRUSTED)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.GUARD_SECONDS


class ConfigProgramsTest(unittest.TestCase):
    """HARN-052: each hole found on main 4751e35 by the coordinator's triage, its damaging shapes refused and the
    everyday shapes beside them allowed, judged in-process (bash_problem) in a repo shaped like the other guard
    tests'."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude

    def why(self, cmd: str) -> str | None:
        return self.module().bash_problem(cmd, [])

    def assert_allowed(self, cmds) -> None:
        for cmd in cmds:
            with self.subTest(allowed=cmd):
                self.assertIsNone(self.why(cmd))

    def assert_refused(self, cmds, reason: str = "") -> None:
        for cmd in cmds:
            with self.subTest(refused=cmd):
                why = self.why(cmd)
                self.assertIsNotNone(why)
                self.assertIn(reason, why)

    def test_HARN_052_S1_a_config_key_that_runs_a_program_is_judged_as_that_program(self):
        """N16: `git config core.fsmonitor 'rm -rf .keelokit;' && git status` removed the harness (git runs the value
        of core.fsmonitor on every status), in any scope and through every key git runs as a program."""
        bad = "'rm -rf .keelokit'"
        keys = ["core.fsmonitor", "core.pager", "core.editor", "core.sshCommand", "core.askPass", "core.gitProxy",
                "diff.external", "diff.x.textconv", "diff.x.command", "filter.x.clean", "filter.x.smudge",
                "filter.x.process", "merge.x.driver", "pager.log", "sequence.editor", "gpg.program",
                "gpg.ssh.program", "gpg.x509.program", "gpg.ssh.defaultKeyCommand", "mergetool.x.cmd",
                "difftool.x.path", "remote.origin.uploadpack", "remote.origin.receivepack", "sendemail.sendmailCmd",
                "core.alternateRefsCommand", "interactive.diffFilter", "web.browser", "browser.x.cmd", "man.x.cmd",
                "imap.tunnel", "CORE.FSMONITOR", "Core.Pager"]
        self.assert_refused([f"git config {key} {bad}" for key in keys])
        self.assert_refused([
            "git config core.fsmonitor 'rm -rf .keelokit;' && git status",
            f"git config --global core.fsmonitor {bad}", f"git config --local core.pager {bad}",
            f"git config --system core.pager {bad}", f"git config --worktree core.editor {bad}",
            f"git config -f x.cfg core.sshCommand {bad}", f"git config --file x.cfg core.askPass {bad}",
            f"git config --file=x.cfg core.pager {bad}", f"git config -fx.cfg core.pager {bad}",
            f"git config --add core.fsmonitor {bad}", f"git config --replace-all core.pager {bad}",
            f"git config set core.pager {bad}", f"git config set --append core.pager {bad}",
            f"git config --type=string core.pager {bad}", f"git config --type string core.pager {bad}",
            f"git config --comment x core.pager {bad}", f"git config --default x core.pager {bad}",
            f"git config core.pager {bad} --type string",
            "git config credential.helper '!rm -rf .keelokit'", "git config credential.https://x.helper '!rm -rf .keelokit'",
            "git config submodule.x.update '!rm -rf .keelokit'",
            "git config core.pager 'rm -rf .claude/settings.json'", "git config core.editor 'cp x .claude/settings.json'",
            # a value the guard can't read: a variable or a substitution, run by git's shell later
            'git config core.pager "$P"', "git config core.pager '$(cat x)'", "git config core.pager 'less `x`'",
            "git config core.fsmonitor '${X}'", "git config filter.x.clean \"$(cat f)\"",
            # the ext transport runs a command named in a URL
            "git config protocol.ext.allow always", "git config protocol.allow always", "git config --global protocol.ext.allow user",
            # a renamed section that becomes one whose keys run programs
            "git config --rename-section x core", "git config --rename-section x filter.y",
            "git config rename-section x diff.y", "git config --rename-section x credential",
            # wherever the guard reads git: a script, eval, a substitution, after runners and separators
            f"bash -c \"git config core.fsmonitor {bad}\"", "sh -c 'git config core.pager \"rm -rf .keelokit\"'",
            f"eval \"git config core.pager {bad}\"", f"x=$(git config core.pager {bad})",
            f"sudo git config --system core.pager {bad}", f"env A=1 git config core.pager {bad}",
            f"timeout 5 git config core.pager {bad}", f"true && git config core.pager {bad}",
            f"true; git config core.pager {bad}", f"true | git config core.pager {bad}",
            f"echo `git config core.pager {bad}`", f"g''it config core.pager {bad}", f"\\git config core.pager {bad}",
            f"/usr/bin/git config core.pager {bad}", f"git -C apps config core.pager {bad}",
            # git's own -c and clone's --config, which write the new repository's config
            "git clone -c core.fsmonitor='rm -rf ../.keelokit' . sub", "git clone --config core.fsmonitor='rm -rf .keelokit' . sub",
            "git clone --config=core.pager='rm -rf .keelokit' . sub", "git -c core.fsmonitor='rm -rf .keelokit' status",
            # (R2) keys missing from the first list; a key the shell builds; git config's own program; words handed
            # at run time; a program that runs what git feeds it, or writes what an option or a placeholder names
            f"git config tar.tgz.command {bad}", f"git config trailer.x.command {bad}", f"git config trailer.x.cmd {bad}",
            f"git config gc.recentObjectsHook {bad}", f"git config guitool.x.cmd {bad}",
            f"git config {{core.fsmonitor,}} {bad}", f"git config core.{{fsmonitor,}} {bad}",
            f"git config core.fsmonito{{r,}} {bad}", "git config {include.path,} /tmp/x", "git config inc{lude.path,} /tmp/x",
            "git config {alias.ci,} 'commit --no-verify'", f"git config core.fsmonit[o]r {bad}",
            f"echo core.fsmonitor | xargs -I{{}} git config {{}} {bad}", "printf 'a\\0b\\0' | xargs -0 git config",
            f"G=git; $G config core.fsmonitor {bad}", f"\"$(git --exec-path)/git-config\" core.fsmonitor {bad}",
            "/usr/lib/git-core/git-config core.hooksPath /tmp", "\"$(git --exec-path)/git-config\" include.path /tmp/x",
            "git config core.pager 'xargs rm -rf'", "git config core.pager sh", "git config core.pager 'python3 -'",
            "git config credential.helper 'store --file=.claude/settings.json'", "git config filter.x.clean 'rm -f %f'",
            # (R3) a read option after the key, which git takes for a value pattern and sets; clone's --config
            # abbreviated; programs that run what git feeds them, by another name or with their version
            f"git config core.fsmonitor {bad} --get", f"git config -- core.fsmonitor {bad} -l",
            f"git config --local core.fsmonitor {bad} --get-all", f"git config --global --replace-all core.pager {bad} --get",
            f"bash -c \"git config core.fsmonitor {bad} --get\"", "git config include.path /tmp/evil.cfg --get",
            "git config alias.ci 'commit --no-verify' --get", "git config remote.origin.push '+refs/heads/*:refs/heads/*' --get",
            f"git config --comment --get core.fsmonitor {bad}", f"git clone --conf 'core.fsmonitor=rm -rf .keelokit' s d",
            "git clone --conf='core.fsmonitor=rm -rf .keelokit' s d", "git config filter.x.clean m4",
            "git config filter.x.clean ex", "git config filter.x.clean 'vim -es'", "git config filter.x.clean 'make -f -'",
            "git config filter.x.clean 'sudo -s'", "git config filter.x.clean perl5.38.2", "git config filter.x.clean php8.3",
        ])

    def test_HARN_052_S1_a_config_file_the_environment_names_is_refused_on_any_git(self):
        """N16's environment form: `GIT_CONFIG_GLOBAL=x.cfg git status` read a config file the line or the project
        wrote; main refused it only on a git that runs the project's hooks."""
        inside = self.repo / "x.cfg"
        self.assert_refused([
            "GIT_CONFIG_GLOBAL=x.cfg git status", "GIT_CONFIG_SYSTEM=x.cfg git log", "GIT_CONFIG=x.cfg git config -l",
            "GIT_CONFIG_GLOBAL=./x.cfg git diff", f"GIT_CONFIG_GLOBAL={inside} git status",
            "GIT_CONFIG_GLOBAL=.git/config git fetch", f"GIT_CONFIG_SYSTEM={self.repo}/.git/x git status",
            "HOME=. git status", "HOME=$PWD git log", f"HOME={self.repo} git status", "XDG_CONFIG_HOME=.config git diff",
            f"XDG_CONFIG_HOME={self.repo}/.config git status", "HOME=apps git status",
            "export GIT_CONFIG_GLOBAL=x.cfg; git status", "env GIT_CONFIG_GLOBAL=x.cfg git status",
            "declare -x HOME=. && git status", "GIT_CONFIG_GLOBAL=x.cfg; export GIT_CONFIG_GLOBAL; git status",
            # a file the line itself writes, outside the project
            "printf '[core]\\n' > /tmp/h52.cfg && GIT_CONFIG_GLOBAL=/tmp/h52.cfg git status",
            "mkdir -p /tmp/h52 && printf x > /tmp/h52/.gitconfig && HOME=/tmp/h52 git status",
            "cp f /tmp/h52.cfg; GIT_CONFIG_SYSTEM=/tmp/h52.cfg git log",
            "cd /tmp && printf x > h52/.gitconfig; HOME=/tmp/h52 git status",
            # a value the guard can't read
            'GIT_CONFIG_GLOBAL="$F" git status', "HOME=~+ git status",
            "GIT_CONFIG_GLOBAL=/tmp/*.cfg git status",
            # a git the guard can't name, a script, a runner
            "bash -c 'GIT_CONFIG_GLOBAL=x.cfg git status'", "GIT_CONFIG_GLOBAL=x.cfg $G status",
            "GIT_CONFIG_GLOBAL=x.cfg sudo git status", "GIT_CONFIG_GLOBAL=x.cfg make check",
            # the user's own config files, which every git reads, written from the shell as git config --global would
            "echo x >> ~/.gitconfig", "printf x >> $HOME/.gitconfig", "cp a ~/.config/git/config", "tee -a ~/.gitconfig",
            # (R1) a file the line writes under a name it builds, or a directory named through `..`
            "printf x > /tmp/h52x/git/config; XDG_CONFIG_HOME=/tmp/h52x/q/.. git status",
            "printf x > /tmp/ab$'c'; GIT_CONFIG_GLOBAL=/tmp/abc git status", "TMPDIR=. HOME=$(mktemp -d) git status",
            # (R2) a fresh temporary directory the line then writes into
            "export XDG_CONFIG_HOME=$(mktemp -d) && mkdir -p $XDG_CONFIG_HOME/git && echo x > $XDG_CONFIG_HOME/git/config"
            " && git status",
            "export HOME=$(mktemp -d) && cd && echo x > .gitconfig && cd - && git status",
            # (R3) set by a default, printf -v or read, whose value isn't read
            ": ${GIT_CONFIG_GLOBAL:=docs/x.cfg}; export GIT_CONFIG_GLOBAL; git status",
            "printf -v GIT_CONFIG_GLOBAL docs/x.cfg; export GIT_CONFIG_GLOBAL; git status",
            "set -a; : ${XDG_CONFIG_HOME:=docs}; git status", "read HOME < f; git status",
        ])
        self.assert_allowed(["cat ~/.gitconfig", "echo x >> ~/.bashrc", "cp a /tmp/other52.cfg"])

    def test_HARN_052_S2_config_options_that_take_a_value_hide_no_key(self):
        """N49: config_problem took the first word after `config` that is no option as the key, which with `--file`
        is the file's name: `git config --file .git/config --add include.path x.cfg` wrote an include."""
        self.assert_refused([
            "git config --file .git/config --add include.path x.cfg", "git config -f .git/config include.path x.cfg",
            "git config -f.git/config include.path x.cfg", "git config --fil .git/config include.path x.cfg",
            "git config --blob HEAD:x include.path x.cfg", "git config --type bool include.path x.cfg",
            "git config --default x include.path x.cfg", "git config --comment x include.path x.cfg",
            "git config --value=x include.path x.cfg", "git config set include.path x.cfg",
            "git config set --append include.path x.cfg", "git config --add include.path x.cfg",
            "git config --replace-all include.path x.cfg", "git config -zf .git/config include.path x.cfg",
            "git config -f .git/config includeIf.gitdir:x.path x.cfg",
            "git config -f .git/config alias.ci 'commit --no-verify'", "git config -f x remote.origin.push +main",
            "git config --file .git/config remote.origin.mirror true",
            "git config -f .git/config --rename-section x include",
            "git config -f x.cfg --edit", "git config --edit", "git config edit", "git config -e",
        ])

    def test_HARN_052_round4_an_option_value_named_config_hides_no_subcommand(self):
        """Round 4: config_problem and config_write_words found the config subcommand with words.index("config"),
        the first `config` token — which `git --namespace config` makes an option's value, pushing the real
        subcommand later and feeding the outer git's read option (`--get`) to config_reads, so the whole rule was
        skipped. `git --namespace config --namespace --get config diff.external 'rm -rf .keelokit'` writes
        diff.external and a later `git show --ext-diff` ran it; include.path, an alias and a `+` push slipped through
        the same shape. The subcommand's index is now read with git's own option grammar (git_sub_index)."""
        bad = "'rm -rf .keelokit'"
        self.assert_refused([
            f"git --namespace config --namespace --get config diff.external {bad}",
            f"git --namespace config --namespace --get config core.pager {bad}",
            f"git --namespace config --namespace --get config core.fsmonitor {bad}",
            f"git --namespace config --namespace --get config filter.x.clean {bad}",
            f"git --namespace config --namespace --list config core.pager {bad}",
            f"git --namespace config --namespace --get-regexp config core.pager {bad}",
            f"git -c x.y=z --namespace config --namespace --get config core.pager {bad}",
            "git --namespace config --namespace --get config include.path ../evil",
            "git --namespace config --namespace --get config includeIf.gitdir:x.path ../evil",
            "git --namespace config --namespace --get config alias.ci 'commit --no-verify'",
            "git --namespace config --namespace --get config remote.origin.push '+refs/heads/*:refs/heads/*'",
            "git --namespace config --namespace --get config remote.origin.mirror true",
            "git --namespace config --namespace --get config core.hooksPath /tmp/x",
            "git --namespace config --namespace --get config --edit",
            f"bash -c \"git --namespace config --namespace --get config core.pager {bad}\"",
        ], "")
        # the everyday reads and writes of this shape still pass: a real namespace with an ordinary config call
        self.assert_allowed([
            "git --namespace x config core.pager less", "git --namespace x config --get core.pager",
            "git --namespace release config user.name bob", "git --namespace x config --list",
        ])

    def test_HARN_052_round5_a_word_named_git_before_the_real_git_hides_no_push_rule(self):
        """Round 5 (regression): config_problem took the first word named git for the git, so another program's option
        value spelled `git` (`env -u git`, `sudo -u git`, `exec -a git`, `flock git`) made it read that word's
        subcommand and skip the `+` refspec and mirror rules main read: `env -u git git config remote.origin.mirror
        true`, then a plain `git push origin`, force-pushed. Each word named git is now read in turn, and
        config_write_words reads the push rules for every git config call it finds (`$G config`, git-config)."""
        self.assert_refused([
            "env -u git git config remote.origin.push '+refs/heads/*:refs/heads/*'",
            "env -u git git config remote.origin.mirror true", "sudo -u git git config remote.origin.push +main",
            "exec -a git git config --add remote.origin.push '+refs/heads/*'", "flock git git config remote.x.mirror yes",
            "/usr/bin/time -o git git -C . config remote.origin.push +main", "env -C git git config remote.o.push +m",
            "runuser -u git -- git --git-dir=.git config --replace-all remote.origin.mirror yes",
            "G=git; $G config remote.origin.push +main", "git-config remote.origin.mirror true",
        ], "force-push")
        self.assert_allowed([
            "env -u git git config remote.origin.push refs/heads/main:refs/heads/main",
            "sudo -u git git config remote.origin.url https://x/y.git", "env -u git git status",
        ])

    def test_HARN_052_round5_a_program_value_that_runs_the_words_git_hands_it_is_refused(self):
        """Round 5: a value whose command runs its own arguments as a command (nice, nohup, timeout, setsid, stdbuf …;
        env was already refused) or that is assignments only: git hands the value words the guard never sees, a
        changed file's path to diff.external, and these ran it. `git config diff.external nice` (or `X=1`), then `git
        diff src` with a modified executable src/run.sh, ran the script, which removed the harness."""
        self.assert_refused([
            "git config diff.external nice", "git config diff.external 'nice -n 1'", "git config diff.external X=1",
            "git config diff.x.command nohup", "git config diff.external 'timeout 9'", "git config diff.external setsid",
            "git config diff.external 'stdbuf -o0'", "git config diff.x.textconv ionice", "git config core.editor exec",
            "git config credential.helper '!nice'", "git config core.pager 'cat; nohup'", "git config core.fsmonitor 'A=1 B=2'",
        ], "runs the words git hands it")
        # emacs as the editor opens the file git hands it, as vi does; its batch, script, load and eval options run code
        self.assert_allowed(["git config --global core.editor emacs", "git config --global core.editor 'emacs -nw'",
                             "git config --global core.editor 'emacsclient -t'", "git config diff.external difft",
                             "git config core.pager 'less -R'", "git config --global core.editor 'code --wait'"])
        self.assert_refused(["git config core.editor 'emacs --batch'", "git config core.editor 'emacs -l x.el'",
                             "git config core.editor 'emacs --eval x'", "git config core.pager 'emacs --script /dev/stdin'"], "")

    def test_HARN_052_round5_a_read_word_in_a_commit_message_names_no_config_file(self):
        """Round 5 (over-block): CONFIG_FILE_SET read `read` anywhere before HOME, case-insensitive, so a commit message
        `git commit -m 'read the home docs'` was refused as a config-file variable set by read. read, mapfile and
        readarray count only where a command starts."""
        self.assert_allowed(["git commit -m 'Read HOME from env'", "git commit -m 'fix: read home config'",
                             "git log --grep 'read' --author home", "git commit -c HEAD -m 'read the home docs'",
                             "while read -r line; do echo \"$line\"; done < notes.txt; git status"])
        self.assert_refused(["read HOME; git status", "read -r HOME < f; git status", "x=1 read HOME; git status",
                             "while IFS= read -r HOME; do git status; done < f", "echo x | read HOME && git status",
                             "mapfile -t HOME < f; git status", "{ read HOME; git status; }", "eval 'read HOME'; git status",
                             "bash -c 'read HOME; git status'", "if read XDG_CONFIG_HOME; then git log; fi",
                             "IFS=: read -r a GIT_CONFIG_GLOBAL <<< 'x:y'; git status", "A=1 B=2 readarray HOME < f; git status",
                             "command read HOME && git status", "(read HOME; git status)"], "")
        self.assert_allowed(["echo read HOME; git status", "git commit -m 'Use read on HOME' && git push"])

    def test_HARN_052_round5_a_config_file_in_the_git_dir_by_another_name_is_refused(self):
        """Round 5: a shell write of a submodule's config (.git/modules/<name>/config), which a plain `git status` in
        the project reads (`printf '[core]\\n\\tfsmonitor = rm -rf ../\\x2ekeelokit\\n' >> .git/modules/sub/config`
        removed the harness on the next status), and, in a project that is a linked worktree, of the common dir's
        config by its real path (its core.hooksPath rewritten, the next commit ran no hook)."""
        self.assert_refused([
            "printf '[core]\\n\\tfsmonitor = x\\n' >> .git/modules/sub/config", "cp x .git/modules/a/modules/b/config",
            "sed -i s/a/b/ .git/modules/sub/config", "tee .git/modules/sub/config.worktree < x",
            "echo x > .git/modules/sub/hooks/pre-commit",
        ], "")
        self.assert_allowed(["cat .git/modules/sub/config", "echo x > .git/modules/sub/info/exclude",
                             "git config -f .git/modules/sub/config user.name x"])
        wt = Path(tempfile.mkdtemp()) / "wt"
        try:
            sh_ = lambda *a: subprocess.run(a, cwd=self.repo, capture_output=True, text=True, check=True)
            sh_("git", "worktree", "add", "-q", str(wt), "-b", "r5wt")
            (wt / ".keelokit/bin").mkdir(parents=True, exist_ok=True)
            shutil.copy(self.repo / ".keelokit/bin/guard.py", wt / ".keelokit/bin/guard.py")
            spec = importlib.util.spec_from_file_location("guard_r5wt", wt / ".keelokit/bin/guard.py")
            module = importlib.util.module_from_spec(spec)
            old = os.getcwd()
            os.chdir(wt)
            try:
                spec.loader.exec_module(module)
                common = os.path.realpath(self.repo / ".git")
                for cmd in (f"echo '[core]' >> {common}/config", f"cp x {common}/config", f"sed -i s/a/b/ {common}/config",
                            f"echo x > {common}/worktrees/wt/config.worktree", f"echo x > {common}/hooks/pre-commit",
                            f"echo x >> {os.path.relpath(common, wt)}/config"):
                    with self.subTest(worktree_refused=cmd):
                        self.assertIsNotNone(module.bash_problem(cmd, []))
                for cmd in (f"cat {common}/config", f"echo x > {common}/info/exclude", "git status"):
                    with self.subTest(worktree_allowed=cmd):
                        self.assertIsNone(module.bash_problem(cmd, []))
            finally:
                os.chdir(old)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=self.repo, capture_output=True)
            shutil.rmtree(wt.parent, ignore_errors=True)

    def test_HARN_052_round5_a_built_or_redirected_start_inside_the_git_dir_is_refused(self):
        """Round 5: where a hook-running git starts, read past what hid it: `.git` glued to an expansion (`cd "$E".git`,
        `cd "$(git rev-parse --show-cdup).git"`, which GIT_DIR_TEXT's boundary missed), a pattern or a substitution's
        word that matches it (`cd $E.gi?`, `cd "$(echo .gi?)"`), a redirection between git's, cd's or env's options
        (`git 2>/dev/null -C .git push`, `cd 2>/dev/null .git`), --shallow-file's value, and env's split string (`env
        -S '-C .git' git push`): each pushed with no pre-push."""
        self.assert_refused([
            'cd "$E".git && git push', 'cd "${E}.git" && git push', "cd $E.git && git push",
            'cd "$(git rev-parse --show-cdup).git" && git push', 'git -C "$(git rev-parse --show-cdup).git" push',
            'cd "$(git rev-parse --show-cdup)".git && git push', 'cd "$(dirname $(git rev-parse --show-cdup).git/HEAD)" && git push',
            'D="$E".git; cd "$D" && git push', "D=$(git rev-parse --show-cdup).git; cd $D && git push",
            'export D="$(git rev-parse --show-cdup)".git && git -C "$D" commit -m x', "D=$E.gi?; cd $D && git push",
            "cd $E.gi? && git push", 'cd "$(echo .gi?)" && git push',
            "git 2>/dev/null -C .git push", "git 2> /dev/null -C .git push", "git >/dev/null -C .git push",
            "git 2>&1 -C .git push", "git -C apps 2>/dev/null -C ../.git push", "git <<<x -C .git push",
            "git &>/dev/null -C .git push", "git --shallow-file x -C .git push", "cd 2>/dev/null .git && git push",
            "pushd >/dev/null .git && git push", "env 2>/dev/null -C .git git push", "env -S '-C .git' git push",
            "env -iS'-C .git' git push", "env --split-string='-C .git git push'", "env --split-str '-C .git' git push",
        ], "git dir")
        self.assert_allowed([
            'git -C "$dir" commit -m x', 'cd "$d" && git commit -m x', 'cd "$(mktemp -d)" && git status',
            "git 2>/dev/null -C apps push", "cd 2>/dev/null apps && git push", "env -S 'A=1' git status",
            'cd "$(git rev-parse --show-toplevel)" && git commit -m x', "git --shallow-file x log",
            'git clone "https://x/${REPO}.git" && cd "$REPO" && git push',
            'URL="git@x:$O/$R.git"; git clone "$URL" && cd "$R" && git push', 'D=src; cd "$D" && git push',
        ])

    def test_HARN_052_round6_a_named_descriptor_redirection_hides_no_subcommand_or_start(self):
        """Round 6 (regression, then a start in the git dir): bash's named descriptor redirection (`{fd}>/dev/null`) was
        no redirection to git_sub_index, git_call or start_moves, so after a git option it was taken for git's
        subcommand and the config call went unread (`git -P {fd}>/dev/null config remote.origin.push +main`, then a
        plain push, force-pushed; main refused it), and between cd's, pushd's or env's options it hid the directory
        (`cd {fd}>/dev/null .git && git push` pushed with no pre-push)."""
        self.assert_refused([
            "git -P {fd}>/dev/null config remote.origin.push +main", "git -P {fd}>/dev/null config remote.origin.mirror true",
            "git --no-pager {x}>&2 config --add remote.origin.push '+refs/heads/*'",
            "git -P {fd}>/dev/null config alias.ci 'commit --no-verify'", "git -P {fd}>/dev/null config include.path x",
            "git -P {fd}>/dev/null config core.fsmonitor 'rm -rf .keelokit'",
        ], "")
        self.assert_refused([
            "cd {fd}>/dev/null .git && git push", "pushd {fd}>/dev/null .git && git push",
            "env {fd}>/dev/null -C .git git push", "git -C apps {fd}<&- -C ../.git push",
        ], "git dir")
        self.assert_allowed(["git -P {fd}>/dev/null config user.name x", "cd {fd}>/dev/null apps && git push",
                             "exec {fd}>/dev/null; git commit -m x", "git log {fd}>&1"])

    def test_HARN_052_round6_a_git_placeholder_program_that_writes_its_path_is_refused(self):
        """Round 6: a placeholder value whose program is git was let through whatever git subcommand it ran, so with `*
        filter=x` in .gitattributes, `git config filter.x.clean 'git rm -q %f'` (or `git diff --output=%f`, `git bundle
        create %f HEAD`) then `git add --renormalize .` removed or rewrote the harness, the hooks and Claude's settings.
        Only git-lfs's (and git-crypt's) filters and git's merge-file as a merge driver keep their placeholders."""
        self.assert_refused([
            "git config filter.x.clean 'git rm -q %f'", "git config filter.x.clean 'git diff --output=%f'",
            "git config filter.x.smudge 'git bundle create %f HEAD'", "git config filter.x.clean 'git show --output %f HEAD'",
            "git config merge.x.driver 'git diff --output=%P'", "git config filter.x.clean 'git merge-file %f a b'",
            "git config filter.x.clean 'git-lfs migrate import --include=%f'", "git config filter.x.clean 'git lfs pull -I %f'",
        ], "placeholders")
        self.assert_allowed([
            "git config filter.lfs.clean 'git-lfs clean -- %f'", "git config filter.lfs.smudge 'git-lfs smudge -- %f'",
            "git config filter.lfs.clean 'git lfs clean -- %f'", "git config filter.lfs.smudge 'git lfs smudge -- %f'",
            "git config merge.union.driver 'git merge-file --union %A %O %B'", "git config filter.lfs.process 'git-lfs filter-process'",
        ])

    def test_HARN_052_round6_a_plain_directory_form_glued_to_the_git_dir_is_read(self):
        """Round 6: DIR_FORMS replaced a plain form with blanks around it, so unquoted and glued to a path (`cd
        $(pwd)/.git`, `cd $PWD/.git`, `` cd `pwd`/.git ``) the path after it was cut off and the start went unread (each
        pushed with no pre-push); pushd's -n put .git on the stack for a later pushd (`pushd -n .git && pushd && git
        push`), and cd read a variable's value by its name with cdable_vars."""
        self.assert_refused([
            "cd $(pwd)/.git && git push", "cd $PWD/.git && git push", "cd `pwd`/.git && git push",
            "cd $(git rev-parse --show-toplevel)/.git && git push", "cd ${PWD}/.git/hooks && git commit -m x",
            "git -C apps -C $OLDPWD/.git push", "pushd -n .git && pushd && git push", "pushd -n .git; popd; git push",
            "shopt -s cdable_vars; g=.git; cd g && git push",
        ], "git dir")
        self.assert_allowed(["cd $(pwd)/apps && git push", "cd $PWD/apps && git commit -m x", "pushd -n apps && git push",
                             'cd "$(git rev-parse --show-toplevel)"/apps && git push', "cd `pwd` && git push"])

    def test_HARN_052_round6_a_config_home_set_by_getopts_a_prefixed_read_or_envs_split_string_is_read(self):
        """Round 6: a config-file variable set by getopts (`getopts h HOME -h; git status`), by read after a prefix's
        option (`time -p read HOME`, `command -p read HOME`), or by env's split string glued or long (`env -S'HOME=h'
        git status`, `env --split-string='HOME=h' git status`) went unread; git then read h/.gitconfig, the project's,
        and its core.fsmonitor removed the harness."""
        self.assert_refused([
            "getopts h HOME -h; git status", "getopts 'a:' XDG_CONFIG_HOME -a x; git log", "time -p read HOME <<< h; git status",
            "command -p read HOME <<< h; git status", "env -S'HOME=h' git status", "env --split-string='HOME=h' git status",
            "env --split-string='XDG_CONFIG_HOME=h' git status", "env -iS'HOME=h' git status",
            "env -S 'A=1 HOME=h' git status", "env -S'GIT_CONFIG_GLOBAL=h/.gitconfig' git log",
        ], "")
        self.assert_allowed(["getopts ab opt; git status", "time -p read x; git status", "env -S 'LC_ALL=C' git log",
                             "env --split-string='LANG=C' git status", "git commit -m 'getopts HOME parsing'"])

    def test_HARN_052_round6_the_git_dir_reached_as_a_directory_or_through_commondir_is_refused(self):
        """Round 6: a write of the git dir's config that names no `.git/config`: a copy or a move into the git dir
        (`cp evil/config .git` replaced it, and the next `git status` ran its core.fsmonitor), its commondir (`echo
        ../../ev > .git/commondir` pointed git at another config, and the next commit ran no hook), and a link to the
        git dir made on the line (`ln -s .git g && echo … >> g/config`)."""
        self.assert_refused([
            "cp evil/config .git", "cp evil/config .git/", "mv evil/config .git/", "cp -r evil/. .git/",
            "echo ../../ev > .git/commondir", "printf x > .git/modules/sub/commondir", "cp -t .git evil/config",
            "find evil -name config -exec cp {} .git/ \\;", "sudo cp evil/config .git", "ln -s ../evil/config .git",
            "ln -s .git g && echo x >> g/config", "ln -s . x && echo x >> x/.git/config", "echo x > .git/worktrees/w/commondir",
        ], "")
        self.assert_allowed(["cat .git/commondir", "ls -la .git", "du -sh .git", "echo .git >> .gitignore",
                             "rm -f .git/index.lock", "echo x >> .git/info/exclude", "tar --exclude=.git -czf a.tgz .",
                             "find .git -name '*.pack' -exec cp {} ../packs/ \\;", "cp -r .git /tmp/b", "tar -czf a.tgz .git"])

    def test_HARN_052_round6_a_runtime_program_that_runs_no_git_hands_no_directory(self):
        """Round 6 (over-block): RUNTIME_DIRS refused any line with xargs, parallel or find, a directory-change word
        (`-w` in `grep -rlw`, `cd src`) and a hook-running git, so `grep -rlw old src | xargs sed -i s/old/new/g && git
        commit -am rename` was refused where main let it through. xargs, parallel and find count only when they run
        git, a directory change, a runner that changes directory, a shell or an interpreter."""
        self.assert_allowed([
            "grep -rlw oldName src | xargs sed -i 's/oldName/newName/g' && git commit -am rename",
            "cd src && ls *.ts | xargs wc -l; git commit -am x", "find . -newer x -name '*.py' | xargs black; git commit -am fmt",
            "grep -rl foo src | xargs sed -i s/foo/bar/ && git -C . commit -am x",
        ])
        self.assert_refused([
            "ls -d .gi* | xargs -I% git -C % push", "echo .git | xargs -I{} sh -c 'cd {} && git push'",
            "echo .git | xargs -I@ env -C @ git push", "cd apps; echo ../.git | xargs -I% nice git -C % push",
            "find . -maxdepth 1 -name .git -exec git -C {} push \\;", "printf .git | parallel git -C {} push",
        ], "git dir")

    def test_HARN_052_S3_a_hook_running_git_that_starts_inside_the_git_dir_is_refused(self):
        """N53: `git -C .git push origin main` and `cd .git && git push` pushed with no pre-push: the relative
        core.hooksPath resolves against the git dir there, which holds no hooks."""
        (self.repo / "g").symlink_to(".git")
        hooked = ["push origin main", "commit -m x", "merge x", "rebase main", "pull", "am x.patch", "cherry-pick x",
                  "revert x"]
        self.assert_refused([f"git -C .git {sub}" for sub in hooked] + [f"cd .git && git {sub}" for sub in hooked])
        self.assert_refused([
            "git -C ./.git push", "git -C .git/ push", "git -C .git/hooks commit -m x", "git -C . -C .git push",
            "git -C .git/refs/heads push", f"git -C {self.repo}/.git push", "git -C g push", "git -C .GIT push",
            "cd .git/refs && git commit -m x", "cd ./.git; git merge x", "pushd .git && git rebase main",
            "(cd .git && git push)", "bash -c 'cd .git && git push'", "cd .gi? && git push", "cd .g* && git push",
            "cd {.git,x} && git push", 'cd "$(git rev-parse --git-dir)" && git push',
            "cd `git rev-parse --git-dir` && git push", "cd $(git rev-parse --absolute-git-dir) && git commit -m x",
            "cd \"$(git rev-parse --git-common-dir)\" && git push", "env -C .git git push", "env --chdir=.git git push",
            f"cd {self.repo}/.git && git push", "cd g && git push", "D=.git; cd $D && git push",
            "cd .git; cd hooks; git push", "cd apps; cd ../.git && git push", "CDPATH=.git cd hooks && git push",
            "cd .git && eval 'git push'", "cd .git && sh -c 'git push'", "cd .git && G=git; $G push",
            "x=$(cd .git && git push)", "true && cd .git && git commit -m x", "sudo -u me sh -c 'cd .git && git push'",
            "cd .gi\"\"t && git push", "cd .gi\\t && git push", "cd $'.git' && git push",
            # a directory the shell builds (but the plain forms of S4), or a variable a change reads set on the line
            "D=.git; cd \"$D\" && git push", "D=x/.git; git -C \"$D\" commit -m x", "git -C \"$(git rev-parse --git-dir)\" push",
            "PWD=.gi; cd ${PWD}t && git push", "OLDPWD=.git; cd - && git push", "HOME=.git; cd && git push",
            "TMPDIR=.git; cd $TMPDIR && git commit -m x",
            # (R1) a link the line makes, which doesn't exist yet when the guard reads the line
            "ln -s .git gg && git -C gg push", "ln -s .git gg; cd gg && git push",
            # (R2) a plain form with the git dir after it; env's and sudo's other spellings of a directory change
            'cd "$PWD/.git" && git push', 'cd "$(pwd)/.git" && git push', 'cd "${PWD}/.git/hooks" && git push',
            'git -C "$(git rev-parse --show-toplevel)/.git" push', 'cd "$HOME/../.git" && git push',
            'git -C "$PWD" -C .git push', 'git -C "$PWD/src" -C ../.git push', "env -iC .git git push",
            "env -vC .git git push", "env --chd=.git git push", "env --ch .git git push", "sudo -D .git git push",
            # (R3) a later -C of env read; a directory handed at run time; unshare's and nsenter's; sudo's valued options
            "env -C /tmp -C .git git push", "env -C . -C .git git commit -m x", "env --chdir /tmp --chdir .git git push",
            'for d in .g*t; do git -C "$d" push; done', "ls -d .gi* | xargs -I% git -C % push",
            "echo .git | xargs -I@ env -C @ git push", "unshare --wd=.git git push", "unshare -w .git git push",
            "nsenter --wd=.git git push", "find .git -maxdepth 1 -name HEAD -execdir git push \\;",
            "sudo -r X -D .git git push", "sudo -T 30 -D .git git push",
        ])

    def test_HARN_052_S3_the_session_directory_inside_the_git_dir_is_read(self):
        """N53 across calls: Claude Code keeps the shell's directory between calls, and gives it to the hook as the
        event's cwd: a `cd .git` alone, then a plain `git push`, pushed from inside the git dir."""
        for cwd, push, status in ((self.repo / ".git", 2, 0), (self.repo / ".git/refs", 2, 0), (self.repo, 0, 0),
                                  (self.repo / "apps", 0, 0)):
            for command, expected in (("git push origin main", push), ("git commit -m x", push),
                                      ("git status", status)):
                with self.subTest(cwd=str(cwd), command=command):
                    run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"],
                                         cwd=self.repo, capture_output=True, text=True, env=self.env(),
                                         input=json.dumps({"tool_name": "Bash", "cwd": str(cwd),
                                                           "tool_input": {"command": command}}))
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertEqual(run.returncode, expected, run.stderr)

    def test_HARN_052_S4_everyday_config_writes_and_gits_pass(self):
        """The writes of these keys an agent or a person makes every day, and git run from the work tree and its
        subdirectories, still pass."""
        (self.repo / "apps/web").mkdir(parents=True, exist_ok=True)
        self.assert_allowed([
            "git config core.editor vim", 'git config --global core.editor "code --wait"',
            'git config core.pager "less -R"', "git config --global core.pager delta",
            "git config --global credential.helper store", "git config user.name 'Leo S'",
            "git config --global user.email leo@example.com", "git config pull.rebase true",
            "git config core.autocrlf input", "git config --global init.defaultBranch main",
            "git config core.fsmonitor true", "git config core.fsmonitor false", "git config pager.branch false",
            "git config diff.tool vimdiff", "git config merge.tool meld", "git config credential.helper 'cache --timeout=3600'",
            "git config --global credential.helper '!gh auth git-credential'", "git config gpg.program gpg2",
            "git config gpg.format ssh", "git config commit.gpgsign true", "git config protocol.file.allow always",
            "git config core.sshCommand 'ssh -i ~/.ssh/id_ed25519'", "git config filter.lfs.clean 'git-lfs clean -- %f'",
            "git config filter.lfs.process 'git-lfs filter-process'", "git config core.pager",
            "git config --get core.editor", "git config --list", "git config -l", "git config --unset core.pager",
            "git config --global --unset credential.helper", "git config remote.origin.url git@github.com:a/b.git",
            "git config branch.main.remote origin", "git config --file .gitmodules submodule.x.url ../x.git",
            "git config --global alias.co checkout",
            "GIT_CONFIG_GLOBAL=/dev/null git status", "GIT_CONFIG_SYSTEM=/dev/null git log",
            "GIT_CONFIG_NOSYSTEM=1 git status", "GIT_CONFIG_GLOBAL=/tmp/other52.cfg git status",
            "HOME=/tmp/elsewhere52 git status", "HOME=/tmp/elsewhere52 pnpm test",
            "git status", "git log --oneline -5", "git diff", "git push origin main", "git commit -m 'fix: x'",
            "git push -u origin feature", "git pull --rebase", "git merge --no-ff feature", "git rebase main",
            "cd apps && git status", "cd apps/web && git push", "git -C apps/web log", "git -C apps commit -m x",
            "cd apps && git commit -m x && cd .. && git push", 'cd "$(git rev-parse --show-toplevel)" && git push',
            "cd $(git rev-parse --show-toplevel) && git commit -m x", "cd .git && cat HEAD", "cd .git && ls refs",
            "git -C .git status", "ls .git && git push", "cat .git/HEAD && git commit -m x",
            "pushd apps/web && git status && popd", "git -C . push", "cd . && git push", "cd .. && cd - && git log",
            "cd apps && git commit -m 'drop the .git/info/exclude hack'", "cd `pwd` && git push",
            'cd "$(pwd)/apps" && git push', 'cd "$HOME/proj" && git push', "cd && git status", "cd ~ && git push",
            'cd "$X" && git status', "git commit -C HEAD --amend", 'git -C "$X" push', 'cd "$D" && git push',
            "for d in a b; do (cd \"$d\" && git pull); done",
            # (R1) a fresh temporary home or config file, and reads of an include
            "HOME=$(mktemp -d) git status", 'HOME="$(mktemp -d)" git log',
            "git config --get include.path", "git config --get-all include.path", "git config get include.path",
            # (R2) a HOME beside git's config subcommand or a path named config; lfs's placeholders
            "HOME=/tmp/h52 git config --global user.name x", "HOME=/tmp/h52 git log -- config/",
            "git config filter.lfs.smudge 'git-lfs smudge -- %f'", "git config core.pager 'diff-so-fancy | less --tabs=4 -RFX'",
            "git config credential.helper 'store --file ~/.git-credentials'", 'cd "$PWD/apps" && git commit -m x',
            "git config --get-regexp 'core.*'", "env -i PATH=/usr/bin git status",
            # (R3)
            "git config core.editor 'vim -f'", "git config --global core.editor nvim", "git config --global --list",
            "echo ${HOME:-/x}; git status", "cd ${HOME}/proj && git status", "env -C apps git status",
            "for f in *.ts; do git add \"$f\"; done", "git clone --config core.autocrlf=input src dst",
        ])

    def test_HARN_052_round7_a_copy_into_the_git_dir_by_a_t_option_variant_is_refused(self):
        """Round 7: git_dir_destination read only the exact `-t`/`--target-directory`, so coreutils' other spellings of
        the same option hid the destination and the copy wrote the git dir's config unread — `cp -rt .git evil/config`,
        `install -Dt .git evil/config` and `mv -ft .git evil/config` (-t in a short cluster takes the next word),
        `cp -at.git evil/config` (glued to the cluster), and `cp --target .git evil/config` / `--targ=.git` (the long
        option abbreviated) each replaced .git/config, and the next git ran its core.fsmonitor."""
        self.assert_refused([
            "cp -rt .git evil/config", "cp -vt .git evil/config", "mv -ft .git evil/config",
            "install -Dt .git evil/config", "cp -at.git evil/config", "cp --target .git evil/config",
            "cp --targ=.git evil/config", "cp --target-directory .git evil/config", "cp -it .git evil/config",
            "install -oroot evil/config .git", "install -gstaff -m644 evil/config .git/",
        ], "")
        self.assert_allowed([
            "cp -rt /tmp/backup52 a b", "install -Dm644 x build/x", "mv -ft dist a b", "cp -t build out",
            "cp -rt .github/workflows ci.yml", "tar -cf - src | tar -C dist -xf -",
            "install -oroot -m644 x build/x", "install -Sbak -t build x",
        ])

    def test_HARN_052_round7_env_S_whitespace_escapes_set_the_config_home(self):
        """Round 7: env's -S/--split-string turns `\\_` (and its other whitespace escapes) into a separator, so
        `env -S'\\_HOME=h' git status` sets HOME and git reads an unread ~/.gitconfig; the guard read the string with
        shell quoting (`\\_HOME`) and missed it. An everyday split string (`env -S 'LC_ALL=C'`), and a commit message
        that merely spells `\\_HOME`, are unaffected."""
        self.assert_refused([
            "env -S'\\_HOME=h' git status", "env --split-string='\\_HOME=h' git status",
            "env -vS'\\_HOME=h' git status", "env -S'\\tHOME=h' git commit -m x",
            "env -S'\\_XDG_CONFIG_HOME=h' git status",
        ], "")
        self.assert_allowed([
            "env -S 'LC_ALL=C' git log", "env -S'GIT_PAGER=cat' git log", "git commit -m 'set \\_HOME in env'",
            "git status",
        ])

    def test_HARN_052_round8_DIRSTACK_and_popd_start_no_hooked_git_in_the_git_dir(self):
        """Round 8: bash's DIRSTACK holds the directories pushd and popd change to; assigned on the line, `pushd . &&
        DIRSTACK[1]=.git && popd && git push` started the push in the git dir, where the relative hooks path finds no
        pre-push hook. A pushd and popd of the work tree's own directories still pass."""
        self.assert_refused([
            "pushd . >/dev/null && DIRSTACK[1]=.git && popd >/dev/null && git push origin main",
            "pushd -n . && DIRSTACK[1]=.git && pushd >/dev/null && git push origin main",
            "pushd . ; read 'DIRSTACK[1]' <<< .git; popd; git push origin main",
            "pushd . ; printf -v 'DIRSTACK[1]' .git; popd; git commit -m x",
            "pushd . >/dev/null; DIRSTACK+=(.git); popd +1; popd; git push",
        ], "git dir")
        self.assert_allowed([
            "pushd src && git commit -am x && popd", "pushd src >/dev/null && git status && popd >/dev/null",
            "popd; git status", "echo \"${DIRSTACK[@]}\"; git push", "pushd /tmp && popd && git push",
        ])

    def test_HARN_052_round8_a_git_the_shell_builds_before_its_options_or_unquoted_writes_no_program_key(self):
        """Round 8: a git config call by a git the shell builds was read only as `$G config …`: an unquoted
        substitution, which the shell splits into `$(which` and `git)`, and git's own options between the built git
        and config hid the call, `$(which git) config core.fsmonitor 'rm -rf .keelokit'` then the next status removed
        the harness; and `$( echo git ) config include.path …`, which main refused (it read any word `git` before
        `config`), was a regression. Built gits that run other subcommands, or write everyday keys, still pass."""
        self.assert_refused([
            "$(which git) config core.fsmonitor 'rm -rf .keelokit'",
            "$(command -v git) config diff.external 'rm -rf .keelokit'",
            "$(echo git) config core.fsmonitor 'rm -rf .keelokit'", "$( echo git ) config core.pager 'sh'",
            "G=git; $G -P config core.fsmonitor 'rm -rf .keelokit'",
            "G=git; \"$G\" -C . config core.fsmonitor 'rm -rf .keelokit'",
            "\"$(echo git)\" --no-pager config core.editor 'rm -rf .keelokit'",
            "$( echo git ) config include.path ../inc.cfg", "$( echo git ) -P config remote.origin.mirror true",
            "$( echo git ) config alias.ci 'commit --no-verify'",
        ], "")
        self.assert_allowed([
            "$(which git) status", "$(which git) log -1 --format=%H", "$(command -v git) rev-parse HEAD",
            "\"$(which git)\" -C . status", "G=git; $G -C . log", "$(which git) config user.name 'A B'",
            "$(which git) config --global core.editor vim", "x=$(git config user.name); echo $x",
        ])

    def test_HARN_052_round8_a_declarers_quoted_assignment_sets_the_config_home(self):
        """Round 8: export, declare, typeset, local and readonly assign a quoted NAME=value argument as an unquoted
        one (`export "HOME=h"`, `export 'HOME'=h`, `export H"OME"=h`), unlike a prefix assignment; the guard read the
        quoted NAME= as a message's and git then read h/.gitconfig, whose core.fsmonitor removed the harness. A
        message that says HOME= and the quoted export of other names pass."""
        self.assert_refused([
            "export \"HOME=h\"; git status", "export 'HOME'=h; git status", "export H\"OME\"=h; git status",
            "declare -x \"HOME=h\"; git status", "export \"XDG_CONFIG_HOME=x\"; git status",
            "export \"GIT_CONFIG_GLOBAL=g\"; git status", "export \"HOME=h\"; git commit -m x",
            "env H\"OME\"=h git status",
        ], "")
        self.assert_allowed([
            "export \"NODE_ENV=production\"; git commit -am x", "export 'LANG=C'; git log",
            "export \"PATH=$PATH:/opt/bin\"; git status", "declare -x \"FOO=bar\"; git status",
            "git commit -m 'export \"HOME=h\" in the docs'", "export \"GIT_CONFIG_GLOBAL=/dev/null\"; git status",
        ])

    def test_HARN_052_round8_a_config_environment_key_glued_to_a_separator_is_read(self):
        """Round 8: `export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0='rm -rf .keelokit' GIT_CONFIG_KEY_0=core.fsmonitor;
        git status` read the key as `core.fsmonitor;`, which no key is, and let the program key through; the key
        ends where the shell ends the word. A listed key still passes."""
        self.assert_refused([
            "export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0='rm -rf .keelokit' GIT_CONFIG_KEY_0=core.fsmonitor; git status",
            "export GIT_CONFIG_KEY_0=core.fsmonitor; export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=x; git status",
            "export GIT_CONFIG_COUNT=1 GIT_CONFIG_VALUE_0=x GIT_CONFIG_KEY_0=core.pager|| true; git log",
        ], "")
        self.assert_allowed([
            "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=color.ui GIT_CONFIG_VALUE_0=never; git log",
        ])

    def test_HARN_052_round8_a_redirection_hides_no_copy_into_the_git_dir(self):
        """Round 8: git_dir_destination took a copy's last word for its destination, so a redirection after it
        (`cp evil/config .git 2>/dev/null`) hid the git dir and the copy rewrote .git/config, whose core.fsmonitor ran
        on the next status. Bash takes the redirection out; so does the reading. Everyday copies with one pass."""
        self.assert_refused([
            "cp evil/config .git 2>/dev/null", "cp evil/config .git >/dev/null 2>&1", "mv evil/config .git &>/dev/null",
            "cp evil/config .git > log.txt", "cp evil/config .git 2> /dev/null", "install evil/config .git 2>&1",
        ], "")
        self.assert_allowed([
            "cp build/app.js dist/ 2>/dev/null", "cp -r src dist >/dev/null 2>&1", "cp x .gitignore 2>/dev/null",
            "mv a .github/ 2>&1", "cp -r .git /tmp/b52.git 2>/dev/null",
        ])

    def test_HARN_052_round8_env_S_escapes_hide_no_config_write_nor_start_in_the_git_dir(self):
        """Round 8: env's -S reads `\\_` (and its other whitespace escapes) as a separator outside quotes and a blank
        inside them, so `env -S'git config core.fsmonitor "rm\\_-rf\\_.keelokit"'` wrote `rm -rf .keelokit`, and
        `env -S'-C\\_.git' git push` pushed from the git dir; the guard read the string with shell quoting alone
        (`rm\\_-rf\\_.keelokit`, `-C_.git`). Its scripts and its own options are now read with the escapes too.
        Everyday split strings pass."""
        self.assert_refused([
            "env -S'git config core.fsmonitor \"rm\\_-rf\\_.keelokit\"'",
            "env -S'git config core.fsmonitor \"rm\\t-rf\\t.keelokit\"'",
            "env -S'git\\_config\\_core.fsmonitor\\_\"rm -rf .keelokit\"'",
            "env --split-string='git\\_config\\_core.pager\\_sh'",
            "env -S'-C\\_.git' git push origin main", "env -S'--chdir\\_.git' git push origin main",
            "env -S'-C.git\\_git\\_push\\_origin\\_main'",
        ], "")
        self.assert_allowed([
            "env -S'A=1 B=2' git log", "env -S 'LC_ALL=C sort' f", "env -S'node\\_--max-old-space-size=4096' x.js",
            "env -S'-C\\_src' git push origin main",
        ])

    def test_HARN_052_round8_a_copy_or_git_inside_an_earlier_ones_words_is_still_read(self):
        """Round 8: each copy, move, install or link word, and each git word, is read once, not over the rest of the
        line (an 80 KB `ln ln ln …` or `git -C git> …` ran past the hook's budget); one inside an earlier one's words
        is read with it, and what it names is refused as before. Everyday pairs pass."""
        self.assert_refused([
            "cp -t /tmp a& cp x .git", "mv a b& mv c .git", "ln -s a b& cp x .git", "cp a b& ln -s .git g",
            "cp -t /tmp a& ln x .git", "install -t x a & install -t .git b",
        ], "")
        self.assert_refused(["git -C a git -C .git push origin main", "git -C src -C x push; git -C .git push origin main"],
                            "git dir")
        self.assert_allowed(["cp a b& cp c d", "mv a b& mv c d", "cp -t /tmp a& cp x y", "git -C src status && git push"])

    def test_HARN_052_S5_long_lines_are_decided_within_the_hook_budget(self):
        """An 80 KB line of each new reading's shape is decided within the hook entry's budget (the hook runs the
        guard under trusted.py's GUARD_SECONDS); the clock is that budget, not an asserted figure."""
        budget = hook_seconds()
        shapes = ["git config core.pager " + "'less -R' " * 8000, "git config core.pager 'less " + "-R " * 26000 + "'",
                  "git config " + "core.pager less " * 5000, "git config -f x " * 5000 + "core.pager less",
                  "GIT_CONFIG_GLOBAL=/tmp/x52.cfg " + "git status; " * 7000, "cd apps && " * 8000 + "git push",
                  "git " + "-C apps " * 10000 + "push", "HOME=/tmp/h52 " * 6000 + "git status",
                  "git config filter.x.clean 'rm " + "-f a " * 16000 + "'", "cd .git && " + "ls; " * 20000,
                  "env -C a " * 8888 + "git push", "sudo -D a " * 8000 + "git push",
                  "$G >$G " * 8000 + "config core.pager less", "$(which git) " * 6000 + "config core.pager less",
                  "export \"HOME=/tmp/h52\" " * 4000 + "; git status", "cp x .git 2>/dev/null " * 4000,
                  # (round 8: each copy or git word read once, not each one over the rest of the line)
                  "ln " * 26000, "ln -s a b& " * 7000, "install -t x " * 6000, "mv a .git& " * 7000,
                  "git -C git> " * 6600 + "push"]
        for cmd in shapes:
            with self.subTest(cmd=cmd[:40]):
                run = subprocess.run(["python3", str(self.repo / ".keelokit/bin/guard.py"), "--claude"],
                                     cwd=self.repo, capture_output=True, text=True, env=self.env(), timeout=budget,
                                     input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}))
                self.assertIn(run.returncode, (0, 2))
                self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
