"""HARN-049: the guard's git rules read past every redirection bash accepts.
Run: python3 -m unittest discover -s tests"""
import re
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")

# Where a command may stand: top level, inside a substitution, backquotes, after a lone `&` (HARN-048), after eval or a
# runner, in a pipe, a subshell and a group.
PLACES = ["{c}", "echo $({c})", "echo `{c}`", "x=$({c})", "true & {c}", "eval '{c}'", "eval {c}", "env {c}",
          "nohup {c}", "true | {c}", "( {c} )", "{{ {c}; }}"]
# A redirection bash takes out of a command's words wherever it stands, in each operator family.
REDIRECTIONS = [">|f", ">| f", "2>|f", "1>|f", ">|'f'", '>|"f"', ">|\\f", ">|$x", "&>f", "&>>f", "&> f", ">>f",
                "<>f", "3<>f", "<<<x", "<<< 'a b'", ">&2", "<&0", "2>&1", ">&-", "2>&-", ">f", "<f", "{v}>|f",
                ">|f>|g", "2>/dev/null"]


def oracle(cmd: str) -> list[list[str]]:
    """bash runs the command in a throwaway directory with git as a logging function (exported, so the shells and
    runners it starts call it too): each git call's arguments."""
    with tempfile.TemporaryDirectory() as d:
        stub = f"() {{ printf '%s\\037' \"$@\" >> {d}/log; printf '\\n' >> {d}/log; }}"
        subprocess.run([BASH, "-c", cmd], cwd=d, capture_output=True, stdin=subprocess.DEVNULL, timeout=10,
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "BASH_FUNC_git%%": stub, "x": ""},
                       start_new_session=True)
        try:
            with open(f"{d}/log") as f:
                return [line.split("\037")[:-1] for line in f.read().splitlines()]
        except FileNotFoundError:
            return []


def forced(args: list[str]) -> bool:
    """git push with a force flag or a `+ref`, or git commit skipping its hooks, as git reads its arguments."""
    while args and args[0].startswith("-"):  # git's own options, and the value of those that take one
        args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--attr-source") else args[1:]
    if args[:1] == ["push"]:
        return any(re.fullmatch(r"-[46dnquv]*f[46dfnquv]*(o.*)?|--force(?!-w).*|--mirror|\+.+", a) for a in args[1:])
    if args[:1] == ["commit"]:
        return any(re.fullmatch(r"--no-verify|-[aeiopqsvz]*n[aeinopqsvz]*([FmcCtSuU].*)?", a) for a in args[1:])
    return False


class RedirectionsTest(unittest.TestCase):
    """HARN-049: a redirection anywhere in a git command, in any spelling bash accepts, hides nothing from a rule."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def all_refused(self, templates: list[str], redirections: list[str] = REDIRECTIONS, places: list[str] = PLACES):
        for t in templates:
            for r in redirections:
                if re.search(r"\w\{r\}", t) and r[:1] in "0123456789{":
                    continue  # `git2>&1` is a command named git2: an fd number or `{name}` is a word of its own only
                for p in places:
                    if p == "eval '{c}'" and "'" in r:
                        continue  # the quotes would nest: eval would run another command
                    cmd = p.format(c=t.format(r=r))
                    with self.subTest(cmd=cmd):
                        self.assertTrue(self.refused(cmd))

    def test_HARN_049_S1_a_clobber_or_amp_redirection_hides_no_force_flag(self):
        # GIT_ARGS read `>` as a token but stopped at the `|` of a clobber `>|` and at the `&` of `&>`: a force flag
        # or a `+ref` after it fell outside the git command for the force-push rules.
        for cmd in ("git push >|f origin main --force", "git push >|f origin +main",
                    "git push $(echo >|f) origin main --force", "git push `:>|f` origin main --force",
                    "git push ${x#>|} origin main --force", "git push &>f origin main --force",
                    "git push &>>f origin main -f", "git push>|f --mirror", "git push origin >|f -uf main"):
            for p in PLACES:
                with self.subTest(cmd=p.format(c=cmd)):
                    self.assertTrue(self.refused(p.format(c=cmd)))
        self.all_refused(["git push {r} origin main --force", "git push origin {r} +main", "git push{r} -f origin",
                          "git push {r} --force-if-includes origin main"])

    def test_HARN_049_S1_a_redirection_between_git_and_push_hides_no_force(self):
        # GIT, git's own options before the subcommand, took no redirection: `git 2>&1 push --force` named no push.
        self.all_refused(["git {r} push origin main --force", "git{r} push -f origin main", "git {r} push origin +main",
                          "git -C . {r} push --force", "git {r} -C . push --mirror", "git --no-pager {r} push -f"])

    def test_HARN_049_S1_a_closed_descriptor_word_hides_no_force(self):
        # `>&-word`: bash closes the descriptor and reads the rest of the word, after the `-`, as a word of its own.
        self.all_refused(["git push origin main >&---force", "git push origin main 2>&--f", "git push origin >&-+main",
                          "git push origin main >& --f", "git push origin main <&---force", "git >&-push -f"],
                         redirections=[""])

    def test_HARN_049_S1_bash_runs_the_force_push(self):
        # The oracle: bash 5 runs git with the force flag, and the guard refuses the command.
        for cmd in ("git push >|f origin main --force", "git push >|f origin +main",
                    "git push $(echo >|f) origin main --force", "git push `:>|f` origin main --force",
                    "git push ${x#>|} origin main --force", "git push &>f origin main --force",
                    "git 2>&1 push origin main --force", "git>|f push -f", "git push origin main >&---force",
                    "git push origin main >& --f", "true & git push <>f origin main --force",
                    "eval 'git push >|f origin main --force'", "echo $(git 2>/dev/null push -f)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(any(forced(args) for args in oracle(cmd)), oracle(cmd))
                self.assertTrue(self.refused(cmd))

    def test_HARN_049_S2_a_redirection_hides_no_hooks_bypass(self):
        # The `-n` bundle rule reads through GIT_ARGS and GIT; core.hooksPath set by config or -c too.
        self.all_refused(["git commit {r} -nm x", "git commit -m x {r} -n", "git {r} commit -n -m x",
                          "git{r} commit -anm x", "git {r} config core.hooksPath /tmp/h",
                          "git config {r} core.hooksPath /tmp/h", "git {r} -c core.hooksPath=/tmp/h commit -m x"])
        self.all_refused(["git commit -m x >&--n", "git commit -m x >& --n", "git commit -m x 2>&--anm"],
                         redirections=[""])
        for cmd in ("git commit >|f -nm x", "git 2>&1 commit -n -m x", "git commit -m x >&--n"):
            with self.subTest(cmd=cmd):
                self.assertTrue(any(forced(args) for args in oracle(cmd)), oracle(cmd))

    def test_HARN_049_S2_a_glued_redirection_hides_no_harness_deletion(self):
        # The word readers (shlex) kept a redirection glued to the word before it: `rm>f` named no rm, `git>f` no git.
        self.all_refused(["rm{r} -rf .keelokit", "mv{r} .keelokit k", "git{r} rm -r .keelokit", "git rm{r} -r .keelokit",
                          "git{r} mv .keelokit k"], redirections=[">f", ">|f", ">>f", "&>f", "<f", "2>&1"])
        self.all_refused(["{r} git rm -r .keelokit", "{r} rm -rf .keelokit"], redirections=[">|'a b'", '>"a b"'])

    def test_HARN_049_S2_a_redirection_hides_no_env_setting_or_settings_write(self):
        self.all_refused(["GIT_CONFIG_GLOBAL=/tmp/c git{r} commit -m x", "PATH=/tmp/x git{r} commit -m x"],
                         redirections=[">|'a b'", ">'a b'"], places=["{c}", "true & {c}", "( {c} )"])
        self.all_refused(["git {r} checkout HEAD -- .claude/settings.json", "git{r} checkout HEAD -- .claude/settings.json",
                          "git checkout{r} HEAD -- .claude/settings.json"], redirections=["<f", "<&0", "<<<x", "< f"])

    def test_HARN_049_S2_a_redirection_hides_no_alias_that_skips_hooks(self):
        self.all_refused(['git config {r} alias.ci "commit -n"', 'git config alias.ci {r} "commit -n"'],
                         redirections=[">|f", "{v}>f", "{v}>|f", ">f"],
                         places=["{c}", "true & {c}", "eval '{c}'", "env {c}", "true | {c}", "( {c} )", "{{ {c}; }}"])

    def test_HARN_049_S3_everyday_commands_still_pass(self):
        for cmd in ("git push origin main >|log", "git push 2>&1 >|log", "git log >| out.txt",
                    "git status 2>&1 | tee s.log", 'git commit -m "x" >/dev/null 2>&1', "git fetch --all &>/dev/null",
                    "git diff > p.diff", "git show HEAD:a.txt >| a.txt", "exec 3>&1; git push origin main 2>&3",
                    "git push origin main>log 2>&1", "git 2>/dev/null status", "git >/dev/null 2>&1 fetch origin",
                    "git push --force-with-lease origin feat >|log", "git rev-parse HEAD 2>/dev/null >| sha.txt",
                    'git log --format=%H -1 >"$TMPDIR/sha"', "git -C sub status >|s.txt", "git push origin main >& push.log",
                    "git log >&- 2>&-", "echo '--force' >| flags.txt", "git worktree list 2>&1>wt.txt",
                    "git diff --stat <<<'' >|stat.txt", "git apply < p.diff", 'echo "$(git rev-parse HEAD)">head.txt',
                    "exec {fd}>log; echo x >&$fd; exec {fd}>&-", "diff <(git show HEAD:a) <(cat a) >d.txt",
                    "make 2>&1 >build.log | grep error", "git commit -am wip 2>&1|tee c.log",
                    'python3 -c "print(1)" >"out file.txt"', "[[ $a > $b ]] && echo y", "echo $(( 1 << 3 ))>n.txt",
                    "git commit -F - <<'EOF'\nFix: read >| and --force and +main as prose\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nguard: git push >|f origin main --force, +main, >&--n\nEOF\n)\"",
                    "gh api repos/o/r/pulls -f title=x -f body=\"$(cat <<'EOF'\nA `>|` then `--force` or `+main`.\nEOF\n)\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in ("git push origin main >|log", "git push 2>&1 >|log", "exec 3>&1; git push origin main 2>&3"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_049_S1_S2_INV_002_the_hook_refuses_it(self):
        # The guard only blocks or lets a call through (INV-002): exit 2 from the Claude hook.
        for cmd in ("git push >|f origin main --force", "git 2>&1 push -f", "rm>f -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_049_S3_redirections_read_as_bash_reads_them(self):
        read = self.module().redirections_read
        for text, want in (("rm>f -rf .keelokit", "rm  -rf .keelokit"), ("git push >&---force", "git push  --force"),
                           ("git>|'a b' commit", "git  commit"), ("cmd 2>&1 | tee x", "cmd   | tee x"),
                           ("a{v}>f {v}>f 12>f a2>f", "a{v}      a2 "), ("diff <(a) >(b)", "diff <(a) >(b)"),
                           ('echo "$(git>f push)" >"$o"', 'echo "$(git  push)"  '), ("cat <<E\nx\nE", "cat <<E\nx\nE"),
                           ("echo 'a>b' \"c>d\"", "echo 'a>b' \"c>d\""), ("`git>f a` `b`", "`git  a` `b`"),
                           ("git -C 2>&1 . push", "git -C   . push"), ("x >'a\nb' y", "x   y"),
                           ("cat 3<<E\nx\nE", "cat 3<<E\nx\nE")):
            with self.subTest(text=text):
                self.assertEqual(read(text), want)

    def test_HARN_049_S3_round_1_ESC_1209_a_heredoc_s_code_span_with_a_redirection_still_passes(self):
        # Round 1: a backquoted span's closing backquote was read as the start of the redirection's target, which ran
        # to the next backquote or the end, past the heredoc's close: its prose was then read as commands.
        for cmd in ("git commit -F - <<'EOF'\ndocs: explain why git push -f is refused\n\n"
                    "Run `scripts/verify.sh >verify.log 2>&1` first.\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nguard: --no-verify stays refused\n\nRun `pnpm test >out.txt`.\nEOF\n)\"",
                    "gh pr create --title \"Guard: read redirections\" --body \"$(cat <<'EOF'\n## Summary\nThe guard now "
                    "protects .claude/settings.json when a command writes `>|`.\n\n## Test plan\n- [x] `scripts/verify.sh "
                    "2>&1`\nEOF\n)\"",
                    "gh pr create --title G --body \"$(cat <<'EOF'\n## Summary\n- `git push --force` is still refused.\n\n"
                    "## Test plan\n- `cmd>out 2>&1`\nEOF\n)\"", "echo `ls >f` `date`"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_round_1_ESC_1210_a_redirection_between_an_option_and_its_value_hides_no_force(self):
        # Round 1: GIT took the redirection word as -C's value, so the value read as the subcommand (main's class).
        self.all_refused(["git -C {r} . push -f", "git -C{r} . push origin +main", "git --namespace {r} x push -f",
                          "git --attr-source {r} HEAD commit -n -m x", "git -C {r} . commit -anm x"],
                         redirections=["2>&1", ">log", "<&-", ">&2", ">f", "&>f", ">|f", "<f", "<<<x", "2>/dev/null"],
                         places=["{c}", "true | {c}", "eval '{c}'", "echo `{c}`", "( {c} )"])
        for cmd in ("git -C 2>&1 . push -f", "git --namespace >f x push -f"):
            with self.subTest(cmd=cmd):
                self.assertTrue(any(forced(args) for args in oracle(cmd)), oracle(cmd))

    def test_HARN_049_S2_round_1_ESC_1211_a_glued_target_equal_to_the_next_word_hides_no_config_key(self):
        # Round 1: the alias reader skipped a next word equal to a glued target, as if with_pieces had made it.
        for cmd in ("git config >alias.ci alias.ci 'commit --no-verify'", "git config >>alias.ci alias.ci 'commit -n'",
                    "git config &>include.path include.path /tmp/x", "git -C . config >|alias.c alias.c 'commit -n'",
                    "git config >remote.origin.push remote.origin.push +refs/heads/*:refs/heads/*",
                    "( git config >alias.ci alias.ci \"commit --no-verify\" )"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_049_S1_S2_round_2_ESC_1212_a_quote_in_a_heredoc_body_or_comment_hides_no_later_redirection(self):
        # Round 2: redirections_read read a heredoc's body and a comment as commands: an apostrophe there opened a
        # quote to the next one, and every redirection after it was copied as written (main's class too).
        for pre in ("# Leo's script\n", "git status # what's up\n", "cat <<'EOF'\nit's\nEOF\n",
                    "cat > notes.md <<'EOF'\n12\" screen\nEOF\n",
                    "git commit -m \"$(cat <<'EOF'\nfix: Leo's guard\nEOF\n)\" && "):
            for cmd in ("rm>f -rf .keelokit", "git push origin HEAD >&---force", "git commit -m x >&--n",
                        "git config>f alias.p 'commit -n'", "mv>f .keelokit x", "git>f rm -r .keelokit"):
                if "<<'EOF'\n" in pre and "config" in cmd and "$(" not in pre:
                    continue  # main's class: after a body holding a quote the alias reader reads no word (no redirection needed)
                with self.subTest(cmd=pre + cmd):
                    self.assertTrue(self.refused(pre + cmd))
        for cmd in ("git status # what's up\ngit push origin HEAD >&---force", "cat <<'EOF'\nit's\nEOF\ngit commit -m x >&--n"):
            with self.subTest(cmd=cmd):
                self.assertTrue(any(forced(args) for args in oracle(cmd)), oracle(cmd))

    def test_HARN_049_S1_S2_round_2_ESC_1213_a_substitution_in_a_redirection_target_is_read(self):
        # Round 2: the target was taken out whole, the commands bash runs to expand it with it.
        for cmd in ("echo hi >$(git push >&---force)", "echo hi >$(rm>f -rf .keelokit)", 'echo hi >"$(rm>f -rf .keelokit)"',
                    "cat <`rm>f -rf .keelokit`", "echo >${x:-$(rm>f -rf .keelokit)}", "echo >>$(echo y; rm>f -rf .keelokit)",
                    "echo >f$(rm>f -rf .keelokit)", "echo >$(git>f rm -r .keelokit)", "echo >&$(git push origin >&-+main)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle("echo hi >$(git push >&---force)")))

    def test_HARN_049_S3_round_2_scripts_with_quotes_in_bodies_and_comments_still_pass(self):
        for cmd in ("case $1 in\n  -n) echo dry >&2 ;;\n  -f) echo force >&2 ;;\nesac\n"
                    "git commit -q -F - <<'MSG' >/dev/null 2>&1\nLeo's notes (it's > 80 KB?) don't matter; `rm -rf .keelokit` "
                    "is refused, `mv .keelokit x` too.\nMSG\ngit commit -F- <<EOF\nchore: tidy\n\n- \\`cmd 2>&1 | tee log\\`\n"
                    "- \\`exec 3>&-\\`\n- \\`>&-\\` closes\n- \\`{fd}>file\\`\n- what's \\`<<<\\`? a here-string\nEOF",
                    "# it's fine\necho $((1<<3)) ${x#>|} a>b", "(( a<b )) && echo y>f", "echo $#>n.txt"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S4_round_2_ESC_1214_runs_of_git_glued_to_redirections_are_decided_in_time(self):
        # Round 2: GIT's glued redirection let each `git` of `git>git>…` read the rest of the run (quadratic: 56 s on
        # 30 KB); a `git` inside an earlier one's option run is skipped (git_rule_search), with the same answer.
        guard = self.module()
        import random
        rng = random.Random(4902)
        toks = ["git", "push", "commit", "config", " ", "-f", "-n", "--force", "+m", "-C", "x", ">|", ">", "&>", "2>&1",
                ";", "\n", "-c", "core.hooksPath", "keelokit.allowtamper", "<", ">&-", "git>", ">git", "git<", "{v}>", "-C>"]
        pats = [p for p, _ in guard.GIT_NO_HOOKS] + [rf"(?i){guard.GIT}config\b{guard.GIT_ARGS}keelokit\.allowtamper"]
        for _ in range(3000):
            text = "".join(rng.choice(toks) for _ in range(rng.randint(1, 20)))
            for pattern in pats:
                self.assertEqual(re.search(pattern, text) is not None, guard.git_rule_search(pattern, text), text)
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "size, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(piece * (int(size) // len(piece)), [])\n")
        # (40 KB for the last shape: one extra reading on each of its lines costs about twice main's 9 s at 80 KB, and the
        # limit stays well over twice the local time on a slower CI runner)
        for size, piece in [(80_000, p) for p in ("git>", "git<", "git>|", "git&>", "<td>git</td>", "git -C >f ",
                                                  "# it's\nrm>f x\n", "echo >$(a>b) ")] + \
                           [(40_000, "echo $((1<<3)) ${x#>|} a>b\n")]:
            with self.subTest(piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{size}\0{piece}", text=True,
                                   capture_output=True, timeout=45, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_049_S1_S2_round_3_ESC_1215_a_substitution_later_in_a_target_hides_nothing(self):
        # Round 3: the gate looked for an expansion right after the operator only; `>o$(true)` made no reading.
        for cmd in ("git >o$(true) push --force", "git 2>log-$(date +%s).txt push --force",
                    "git >push-$(date +%F).log push origin +main", "git >o$(true) commit -n -m x",
                    "git >o$((1)) commit -n -m x", "git &>o$(true) push --force", "git -C . >|o$(true) push --force",
                    "env git >o$(true) push --force", "x=$(git >o$(true) push --force)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle("git 2>log-$(date +%s).txt push --force")))

    def test_HARN_049_S1_S2_round_3_ESC_1216_a_target_across_lines_hides_nothing(self):
        # Round 3: a target across lines was kept as written, its blank-holding word dropped by the word readers.
        for cmd in ('"git" >"o\n" push --force', "'git' >\"o\n\" commit -n -m x", 'g"it" >"o\n" push origin +main',
                    'command "git" >"o\n" push --force', "git >$(\necho o) push --force", "git >`\necho o` push --force",
                    "git >o$(\n) push --force", "git >o$(\n) commit -n -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle('"git" >"o\n" push --force')))

    def test_HARN_049_S1_S2_round_3_ESC_1217_a_heredoc_body_is_read_where_bash_reads_it(self):
        # Round 3: a body was taken from the first newline in any frame and up to a delimiter line that may never come.
        for pre in ("x=$(cat <<'E'\nbody\nE)\n", "MSG=$(cat <<'EOF'\nfeat: x\nEOF)\n", "echo $[1<<2]\n"):
            for cmd in ("git push >&---force", "git commit >&--n -m x", "rm>f -rf .keelokit", "git -C 2>&1 . push --force",
                        "git rm>f -r .keelokit", "git push origin >&-+main"):
                with self.subTest(cmd=pre + cmd):
                    self.assertTrue(self.refused(pre + cmd))
        for cmd in ("cat <<E; x=$(echo a\ngit push >&---force)\nbody\nE", "cat <<E; x=`echo a\ngit push >&---force`\nbody\nE",
                    "git commit -F- <<'EOF'; x=$(\ngit push >&---force\n)\nmsg\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle("x=$(cat <<'E'\nbody\nE)\ngit push >&---force")))

    def test_HARN_049_S1_round_3_ESC_1218_a_double_parenthesis_bash_reads_as_subshells_hides_nothing(self):
        for cmd in ("x=$((cd .) && git push >&---force)", "((cd .) && git push >&---force)",
                    "x=$((cd .) && rm>f -rf .keelokit)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle("x=$((cd .) && git push >&---force)")))

    def test_HARN_049_S4_round_3_ESC_1219_git_runs_and_option_scans_stay_linear_and_exact(self):
        # Round 3: inline_config_key_refused walked from every git to the segment's end (`git > git > …`, 54 s); and
        # git_rule_search skipped a git glued inside an option's value, which reads pieces of its own (`-C dir-git> a`).
        guard = self.module()
        for text in ("git -C-git> a.gitx\t-C  core.hooksPath 2>&1", "git>\tdir-git> 1-C -C-git> x  push\t--force  >& "):
            for pattern, _why in guard.GIT_NO_HOOKS:
                with self.subTest(text=text, pattern=pattern[:30]):
                    self.assertEqual(re.search(pattern, text) is not None, guard.git_rule_search(pattern, text))
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "size, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(piece * (int(size) // len(piece)), [])\n")
        for piece in ("git > ", "git >$(\n) ", "git <$(\n) ", "git -C git> ", "x=$(cat <<'E'\nb\nE)\n", "x=$((a) && b>c)\n"):
            with self.subTest(piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"80000\0{piece}", text=True,
                                   capture_output=True, timeout=45, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    def check_round_4(self, cmds: tuple[str, ...], damage: str):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle(damage)))

    def test_HARN_049_S1_S2_round_4_ESC_1220_a_comment_or_quote_in_backquotes_ends_at_the_backquote(self):
        # Round 4: a comment or a quote inside backquotes was read past the closing backquote (bash finds it first).
        self.check_round_4(("echo `true #`; git push >&---force", "echo `true # x`; rm>f -rf .keelokit",
                            "echo `echo '`; git push >&---force", 'x=`echo "`; rm>f -rf .keelokit'),
                           "echo `true #`; git push >&---force")

    def test_HARN_049_S1_S2_round_4_ESC_1221_a_hash_in_arithmetic_ends_at_its_double_parenthesis(self):
        # Round 4: `#` inside `((…))` was read as a comment eating the `))` and the rest of the line.
        self.check_round_4(("(( 1 #)); rm>f -rf .keelokit", "(( 1 #)); git push >&---force"),
                           "(( 1 #)); git push >&---force")

    def test_HARN_049_S1_S2_round_4_ESC_1222_an_arithmetic_shift_opens_no_heredoc(self):
        # Round 4: a shift in arithmetic left a pending heredoc that a later substitution's lines were taken as.
        self.check_round_4(("echo $((1<<x)); y=$(\ngit push >&---force\nx\n)",
                            "(( y = 1<<x )); z=$(\nrm>f -rf .keelokit\nx\n)",
                            "echo $((1<<x)); y=$(\nrm>f -rf .keelokit\nx\n)"),
                           "echo $((1<<x)); y=$(\ngit push >&---force\nx\n)")

    def test_HARN_049_S1_S2_round_4_ESC_1223_a_double_quoted_target_nests_its_substitutions(self):
        # Round 4: a double-quoted target or here-string ended at a quote inside its own substitution.
        self.check_round_4(("echo >\"$(echo \")'\")\"; rm>f -rf .keelokit", "echo >\"$(echo \")'\")\"; git push >&---force",
                            "cat <<<\"$(echo \")'\")\"; git push >&---force"),
                           "cat <<<\"$(echo \")'\")\"; git push >&---force")

    def test_HARN_049_S1_S2_round_4_ESC_1224_a_double_dash_target_ends_no_options(self):
        # Round 4 (open on main): a spaced `--` as a redirection's target was taken as the end of git's options.
        self.check_round_4(("git push > -- --force", "git commit > -- -n -m x", "git push > -- --mirror",
                            "x=$(git push > -- --force)"),
                           "git push > -- --force")
        self.assertTrue(any(forced(args) for args in oracle("git commit > -- -n -m x")))

    def test_HARN_049_S2_round_4_ESC_1225_a_spaced_redirection_with_an_fd_before_the_subcommand_hides_nothing(self):
        # Round 4 (open on main): `2> f` or `{v}>f` between git and its subcommand, read as the subcommand's pieces.
        for cmd in ("git 2> f clean -fdx", "git 0< /dev/null checkout -- .claude/settings.json",
                    "git --no-pager {v}>f clean -fdx"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertIn(["clean", "-fdx"], oracle("git 2> f clean -fdx"))

    def test_HARN_049_S1_round_4_ESC_1226_a_heredoc_between_an_option_and_its_value_hides_no_force(self):
        # Round 4 (open on main): the heredoc operator was taken as -C's value; bash takes the word after it.
        self.check_round_4(("git -C <<E . push --force\nbody\nE", "git --namespace <<E x push --force\nbody\nE",
                            "git -C <<E . commit -n -m x\nbody\nE", "git --attr-source <<E HEAD push --force\nbody\nE"),
                           "git -C <<E . push --force\nbody\nE")

    def test_HARN_049_S3_round_4_everyday_neighbours_still_pass(self):
        for cmd in ("x=`date +%s`; echo $x > t.txt", "echo $((1<<3)) > n.txt", "(( n > 3 )) && echo big",
                    "git -C sub status 2>/dev/null", "git push 2>&1 >|log", "echo `git rev-parse HEAD` > sha.txt",
                    "x=$(( y << 2 ))\necho $x\n", "cat <<<\"$(git log -1 --format=%s)\" > msg.txt",
                    "git -C sub log -1 > -- 2>&1", "git 2> err.log status", "git -C <<E . status\nbody\nE",
                    "(( i++ )) # count\necho $i"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_S2_round_5_ESC_1227_a_substitution_s_unterminated_heredoc_keeps_its_body(self):
        # Round 5: a heredoc left open in a substitution takes its body from the lines after it (bash 5); round 4
        # dropped it when the substitution closed, and a quote in the body hid the rest.
        self.check_round_4(("x=$(cat <<E)\nit's\nE\ngit push >&---force", "x=$(cat <<E)\nit's\nE\nrm>f -rf .keelokit"),
                           "x=$(cat <<E)\nit's\nE\ngit push >&---force")

    def test_HARN_049_S1_S2_round_5_ESC_1228_a_hash_in_real_arithmetic_is_no_comment(self):
        # Round 5: in real `((…))` and old `$[…]` arithmetic a `#` is no comment; bash's matching reads quotes on.
        self.check_round_4(("(( 1 # ' ))\n' )); git push >&---force", "(( 1 # ' ))\n' )); rm>f -rf .keelokit",
                            "true || echo $[ 1 #' ]\n' ]; git push >&---force",
                            "true || echo $[ 1 #' ]\n' ]; rm>f -rf .keelokit"),
                           "(( 1 # ' ))\n' )); git push >&---force")
        self.assertTrue(any(forced(args) for args in oracle("true || echo $[ 1 #' ]\n' ]; git push >&---force")))

    def test_HARN_049_S1_round_5_ESC_1229_a_heredoc_delimiter_is_the_word_bash_makes_of_it(self):
        # Round 5: the delimiter was made by dropping every quote and backslash; bash removes quotes as it does a word's.
        self.check_round_4(("cat <<\"\\E\"\nit's\n\\E\ngit push >&---force",), "cat <<\"\\E\"\nit's\n\\E\ngit push >&---force")

    def test_HARN_049_S1_S2_round_5_ESC_1230_a_spaced_tab_stripping_heredoc_hides_nothing(self):
        # Round 5: `<<-` apart from its word was read as `<<` and a word `-`.
        self.check_round_4(("git <<- E push --force\nE", "git <<-\tE push --force\nE", "git <<- E commit -n -m x\nE",
                            "git <<- E checkout -- .claude/settings.json\nE", "git <<- E --git-dir=x push --force\nE",
                            "sudo git <<- E push --force\nE", "nohup git 0<<- E push --force\nE"),
                           "git <<- E push --force\nE")

    def test_HARN_049_S1_round_5_ESC_1231_a_substitution_s_heredoc_ends_at_its_delimiter_and_a_parenthesis(self):
        # Round 5: bash 5.2 ends a substitution's heredoc at a line starting with its delimiter and holding a
        # parenthesis, and runs the rest of that line; it was read on to the exact delimiter line.
        self.check_round_4(("x=$(cat <<E\na\nE); git push >&---force\nE\n)", "x=$(cat <<E\na\nE); git push >&---force\nE\n",
                            "echo $(cat <<E\na\nE)\ngit push >&---force\nE\n"),
                           "x=$(cat <<E\na\nE); git push >&---force\nE\n)")

    def test_HARN_049_S1_round_5_ESC_1232_a_heredoc_word_the_option_reader_cannot_read_hides_nothing(self):
        # Round 5: a heredoc word holding a substitution was written back as typed, and GIT stopped at it.
        self.check_round_4(("git <<$(echo E) push --force\nE",), "git <<$(echo E) push --force\nE")

    def test_HARN_049_S1_round_5_ESC_1233_an_escaped_backquote_s_quote_pairs_with_nothing_before_it(self):
        # Round 5: a backquoted command's resolved reading was added in place, and its quote paired with a misread one.
        self.check_round_4(("echo `echo \\`'`; echo $'\\''\ngit push >&---force",),
                           "echo `echo \\`'`; echo $'\\''\ngit push >&---force")

    def test_HARN_049_S3_round_5_everyday_neighbours_still_pass(self):
        for cmd in ("x=$(cat <<'EOF'\nhello it's\nEOF\n)\necho \"$x\"", "cat <<-EOF > f.txt\n\tline one\n\tEOF\ngit add f.txt",
                    "echo $[1+2]", "(( n > 3 )) && echo big", "git commit -F - <<'EOF'\nfix: it's done (see #12)\nEOF",
                    "msg=$(cat <<'EOF'\nfeat: x (y)\nEOF\n)\ngit commit -m \"$msg\"", "x=`echo \\`date\\``; echo $x",
                    "x=$(cat <<EOF\nEOF notes (draft)\nEOF\n)\necho \"$x\"", "git push 2>&1 >|log"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def check_round_6(self, cmds: tuple[str, ...]):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertTrue(any(forced(args) for args in oracle(cmd)))

    def test_HARN_049_S1_round_6_ESC_1234_a_substitution_s_heredoc_closed_on_a_later_line_keeps_its_body(self):
        # Round 6: the substitution's `)` stood on a later line than its `<<`, past a newline in quotes, backquotes,
        # arithmetic or an inner substitution; the exact reading, which keeps the heredoc pending, was never made.
        self.check_round_6(("x=$(cat <<E; echo \"\n\")\nit's\nE\ngit push >&---force",
                            "x=$(cat <<E; echo '\n')\nit's\nE\ngit push >&---force",
                            "x=$(cat <<E; echo `\n`)\nit's\nE\ngit push >&---force",
                            "x=$(cat <<E; echo $((1+\n0)))\nit's\nE\ngit push >&---force",
                            "x=$(cat <<E; echo $(\n))\nit's\nE\ngit push >&---force",
                            "cat <(cat <<E; echo \"\n\")\nit's\nE\ngit push >&---force",
                            "x=\"$(cat <<E; echo \"\n\")\"\nit's\nE\ngit push >&---force"))

    def test_HARN_049_S1_round_6_ESC_1235_any_escape_resolved_in_backquotes_keeps_its_quote_apart(self):
        # Round 6: round 5's escaped-backquote reading was made only for an escaped backquote; `\\`, `\$` and, in
        # double quotes, `\"` are resolved in backquotes as well.
        self.check_round_6(("echo `echo \\\\'`; echo $'\\''\ngit push >&---force",
                            "echo `echo \\$'`; echo $'\\''\ngit push >&---force",
                            "echo \"`echo \\\"'`\"; echo $'\\''\ngit push >&---force"))

    def test_HARN_049_S1_round_6_ESC_1236_a_hash_in_an_assignment_subscript_is_no_comment(self):
        # Round 6 (open since round 2): bash reads an assignment's subscript to its `]`; a `#` in it was a comment.
        self.check_round_6(("declare -A m; m[ # ' ]=1\n' ]=2\ngit push >&---force",))

    def test_HARN_049_S1_round_6_ESC_1237_a_hash_in_a_regex_group_is_no_comment(self):
        # Round 6: in `[[ … =~ ( … ) ]]` bash reads the group to its `)`; a `#` in it was a comment.
        self.check_round_6(("[[ a =~ ( #' ) ]]\n' ) ]] ; true\ngit push >&---force",))

    def test_HARN_049_S3_round_6_everyday_neighbours_still_pass(self):
        for cmd in ("declare -A m; m[key]=1; echo \"${m[key]}\"", "ls file[0-9].txt", "[[ $v =~ ^v([0-9]+) ]] && echo ok",
                    "x=$(cat <<'EOF'\nline (one)\nEOF\n)", "echo \"`echo \\\"a\\\"`\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_round_7_ESC_1238_an_unclosed_bracket_in_an_argument_opens_no_subscript(self):
        # Round 7 (a regression against round 5): round 6's subscript was read wherever a word was an identifier, so an
        # unclosed bracket in an ordinary argument swallowed the rest of the exact reading.
        self.check_round_6(("echo a[; (( a # it's ))\n' ))\ngit push >&---force",
                            "(( a # it's ))\n' ))\necho a[; git push >&---force",
                            "echo a[; x=$(cat <<E; echo \"\n\")\nit's\nE\ngit push >&---force",
                            "echo a[; echo $[ 1 # ' ]\n' ]\ngit push >&---force"))
        self.assertTrue(self.refused("echo a[; echo $[ 1 # ' ]\n' ]\nrm>f -rf .keelokit"))

    def test_HARN_049_S1_round_7_ESC_1239_a_compound_assignment_s_or_a_nested_subscript_is_read_to_its_close(self):
        # Round 7: a `[` at a word's start in a compound assignment, a nested subscript, and a subscript holding a
        # heredoc operator and no hash were read as commands.
        self.check_round_6(("declare -A m=([ # ' ]=1\n' ]=2)\ngit push >&---force",
                            "declare -A m; m+=([ # ' ]=1\n' ]=2)\ngit push >&---force",
                            "declare -A m; m[[ # ' ]]=1\n' ]]=2\ngit push >&---force",
                            "declare -A m; m[ <<E ]=1\ngit push >&---force\nE\n"))

    def test_HARN_049_S1_round_7_ESC_1240_a_pipe_in_a_regex_word_keeps_its_group(self):
        # Round 7: a `|` in a `[[ … =~ … ]]` regex word ended the regex, and its group's hash was read as a comment.
        self.check_round_6(("[[ a =~ a|( #' ) ]]\n' ) ]] ; true\ngit push >&---force",))
        self.assertTrue(self.refused("! [[ a =~ x|( #' ) ]]\n' ) ]]\nrm>f -rf .keelokit"))

    def test_HARN_049_S1_round_7_ESC_1241_the_redirections_readings_get_the_bracket_comment_cuts(self):
        # Round 7 (open since earlier rounds): the bracket-aware comment cuts were made of the written text only, not
        # of the redirections readings, so a bracket before a comment hid a glued harness removal main refuses unglued.
        for cmd in ("echo x[ # it's\nrm>f -rf .keelokit", "ls f[ # it's\nmv>f .keelokit x",
                    "echo x[\n# it's\nrm>f -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_049_S3_round_7_everyday_neighbours_still_pass(self):
        for cmd in ("declare -A m=([a]=1 [b]=2); echo ${m[a]} 2>&1",
                    "[[ $branch =~ ^(feat|fix)/ ]] && git push origin \"$branch\" 2>&1 | tee push.log",
                    "jq '.items[0].name' data.json > name.txt # first item",
                    "awk '{a[$1]++} END {for (k in a) print k, a[k]}' f.txt > counts.txt",
                    "git commit -m \"fix(parser): handle a[i] # comment case\" 2>&1"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_round_8_ESC_1242_a_coprocess_s_subscript_stands_in_command_position(self):
        # Round 8 (a regression against round 6): round 7's command-position context ended at `coproc`, and bash 5.2
        # reads `coproc [NAME] name[…]` as a subscript, quotes in it read on across lines.
        self.check_round_6(("coproc m[ # ' ]=1\n' ]=2\ngit push >&---force",
                            "coproc c m[ # ' ]=1\n' ]=2\ngit push >&---force",
                            "coproc x=1 m[ # ' ]=1\n' ]=2\ngit push >&---force"))
        for cmd in ("coproc m[ # it's ]=1\n' ]=2\nrm>f -rf .keelokit", "coproc M m[ # ' ]=1\n' ]=2\ngit -C 2>&1 . push -f",
                    "x=1; coproc m[ # ' ]=1\n' ]=2\nrm>f -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertTrue(any(forced(args) for args in oracle("coproc M m[ # ' ]=1\n' ]=2\ngit -C 2>&1 . push -f")))

    def test_HARN_049_S3_round_8_everyday_coprocesses_still_pass(self):
        for cmd in ("coproc BG { tail -f log; }", "coproc tail -f app.log 2>&1", "coproc m[0]=5"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_round_9_ESC_1243_a_subscript_where_bash_reads_one_and_only_there(self):
        # Round 9: the exact reading's command-position context guessed otherwise than bash 5.2 both ways: a
        # subscript missed after `time -p`, `time --`, a function's name or any coprocess name (under), and read
        # after a redirection or a reserved word following an assignment, a compound assignment or in case patterns
        # (over, round 8's coprocess rule a regression). The bash and flat readings are made as well.
        under = ("declare -A m; time -p m[ # ' ]=1\n' ]=2\ngit push >&---force",
                 "declare -A m; time -- m[ # ' ]=1\n' ]=2\ngit push >&---force",
                 "declare -A m; function f { m[ # ' ]=1\n' ]=2\n}; f; git push >&---force",
                 "declare -A m; time -p [[ a =~ ( #' ) ]]\n' ) ]] ; true\ngit push >&---force")
        over = ("x=1 >f m[ ; (( a # it's ))\n' ))\ngit push >&---force",
                "x=1 2>/dev/null m[; (( a # it's ))\n' ))\ngit -C 2>&1 . push -f",
                ">/dev/null ! m[; (( a # it's ))\n' ))\ngit push >&---force",
                "x=1 time m[; (( a # it's ))\n' ))\ngit push >&---force",
                "declare x=(1) m[; (( a # it's ))\n' ))\ngit push >&---force",
                "case a in\nm[|a) (( a # it's ))\n' ))\ngit push >&---force;; esac",
                "case a in b) :;& m[|a) (( a # it's ))\n' ))\ngit push >&---force;; esac",
                "x=1 >f m[ ; echo $[ 1 # ' ]\n' ]\ngit push >&---force")
        self.check_round_6(under + over)
        for cmd in ("coproc ./c m[ # ' ]=1\n' ]=2\ngit push >&---force", "coproc 'c' m[ # ' ]=1\n' ]=2\ngit push >&---force",
                    "coproc c >/dev/null m[; (( a # it's ))\n' ))\ngit push >&---force",
                    "coproc >f c m[\n(( a # it's ))\n' ))\ngit push >&---force"):
            with self.subTest(cmd=cmd):  # (a coprocess: bash runs it asynchronously, so the refusal only)
                self.assertTrue(self.refused(cmd))
        for cmd in ("coproc srv { python3 -m http.server >/dev/null 2>&1; }", "time -p make test 2>&1 | tee t.log",
                    "declare -A m; m[$k]=1 >/dev/null", "case $x in a) m[k]=1 >o;; esac", "x=( a [1]=b ) >o"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S1_round_10_ESC_1244_reserved_words_after_for_names_and_closers(self):
        # Round 10: the bash reading missed reserved-word positions right after a for or select name, an arithmetic
        # for, and a closing word (a test's or arithmetic's close, a group's brace, fi, done, esac), where bash reads
        # a subscript.
        self.check_round_6(("declare -A m; for x do m[ # ' ]=1\n' ]=2\ndone\ngit push >&---force",
                            "declare -A m; for ((i=0;i<1;i++)) do m[ # ' ]=1\n' ]=2\ndone\ngit push >&---force",
                            "declare -A m; for ((i=0;i<1;i++)) { m[ # ' ]=1\n' ]=2\n}\ngit push >&---force",
                            "declare -A m; if [[ 1 ]] then m[ # ' ]=1\n' ]=2\nfi\ngit push >&---force",
                            "declare -A m; if ((1)) then m[ # ' ]=1\n' ]=2\nfi\ngit push >&---force",
                            "declare -A m; if { :; } then m[ # ' ]=1\n' ]=2\nfi\ngit push >&---force",
                            "declare -A m; if case a in esac then m[ # ' ]=1\n' ]=2\nfi\ngit push >&---force"))
        for cmd in ("for f in \"${files[@]}\"; do m[$f]=1 >o; done", "if [[ -n ${m[k]} ]]; then m[k]=2; fi 2>/dev/null",
                    "while ((n++ < 3)); do arr[n]=$n; done >log"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_049_S4_an_everyday_command_adds_no_reading(self):
        # No glued operator, quoted target or closed-descriptor word: the redirections reading isn't made.
        guard = self.module()
        for cmd in ("git push origin main 2>&1 | tee log", "git log >| out.txt", "npm test > out.log 2>&1",
                    "git status", "exec 3>&1; git push origin main 2>&3"):
            with self.subTest(cmd=cmd), unittest.mock.patch.object(guard, "redirections_read",
                                                                   side_effect=AssertionError(cmd)):
                self.assertIsNone(guard.bash_problem(cmd, []))

    def test_HARN_049_S4_git_rule_search_finds_what_re_search_finds(self):
        # The linear search of the GIT_NO_HOOKS patterns: the same answer as re.search, on a grid of their tokens.
        guard = self.module()
        toks = ["git", "push", "commit", "config", " ", "  ", "-f", "-n", "--force", "+m", "--", "-C", "x", ">|", ">",
                "&>", "2>&1", "|", ";", "&", "\n", "-c", "core.hooksPath", "--get", "-nm", "<", "''", ">&-", "gitx"]
        import random
        rng = random.Random(49)
        for _ in range(4000):
            text = "".join(rng.choice(toks) for _ in range(rng.randint(1, 20)))
            for pattern, _why in guard.GIT_NO_HOOKS:
                self.assertEqual(re.search(pattern, text) is not None, guard.git_rule_search(pattern, text), text)

    def test_HARN_049_S4_a_long_line_is_decided_in_time(self):
        # As ESC-279's: the whole guard on an 80 KB line of each form, in a subprocess bounded within the hook budget
        # (main took 47 s on 80 KB of `git push >&-x` and longer on `git push x`, quadratic in its git commands).
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "size, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(piece * (int(size) // len(piece)), [])\n")
        for piece in ("git push >&-x ", "git push x ", "git push >|x ", "echo a>b; ", "git>a", "git >a", "cmd >'a b' ",
                      'echo "$(git>f a)" ', "git commit >|a -m ", "git &>a 2>&1 >|b ", "x>\"$a b\" y<'c' "):
            with self.subTest(piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"80000\0{piece}", text=True,
                                   capture_output=True, timeout=45, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
