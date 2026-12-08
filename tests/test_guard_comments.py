"""HARN-046: the guard reads a line with its comments cut.
Run: python3 -m unittest discover -s tests"""
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")

# One command per rule family on main: HARN-041's location rule, HARN-032's env rule, keelokit harness deletion,
# force push, a settings write.
FAMILIES = {
    "location": ["git --git-dir=/tmp/g commit -m x", "GIT_DIR=/tmp/g git commit -m x",
                 "export GIT_INDEX_FILE=/tmp/i; git commit -m x"],
    "env": ["GIT_CONFIG_GLOBAL=/tmp/c git commit -m x", "export GIT_CONFIG_GLOBAL=/tmp/c; git commit -m x"],
    "harness": ["rm -rf .keelokit", "rm -rf .keelokit/bin"],
    "force_push": ["git push --force origin main", "git push -f origin main"],
    "settings": ["echo x > .claude/settings.json", "printf '{}' > .claude/settings.json"],
}
# A quote in a comment, closed by a quote in a later comment: everything between was quoted text to the guard.
WRAPS = ["true # it's\n{c}\ntrue # it's", "# it's\n{c}\n# it's", "true # the \"fix\n{c}\n# done\"",
         "echo a # it's\n{c} # it's", "true;# it's\n{c}\n#'", "x=$(echo a # it's\n)\n{c}\n#'",
         "x=`true # it's`\n{c}\n# '", "if true; then # it's\n{c}\nfi # '", "case x in x) # it's\n{c};; esac # '",
         "f() {{ # it's\n{c}\n}} # '\nf", "for f in a; do # it's\n{c}\ndone # '",
         "echo [ # it's\n{c}\n# ']"]  # a lone `[` opens no subscript to bash


class CommentsTest(unittest.TestCase):
    """HARN-046: a comment's quote hides no later line, through bash_problem and the Claude hook."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def family(self, name: str) -> None:
        for c in FAMILIES[name]:
            self.assertTrue(self.refused(c), c)
            for wrap in WRAPS:
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S1_a_comment_quote_hides_no_location_command(self):
        self.family("location")

    def test_HARN_046_S1_a_comment_quote_hides_no_env_setting(self):
        self.family("env")

    def test_HARN_046_S1_a_comment_quote_hides_no_harness_deletion(self):
        self.family("harness")

    def test_HARN_046_S1_a_comment_quote_hides_no_force_push(self):
        self.family("force_push")

    def test_HARN_046_S1_a_comment_quote_hides_no_settings_write(self):
        self.family("settings")

    def test_HARN_046_S1_INV_002_the_hook_refuses_it(self):
        # The guard only blocks or lets a call through (INV-002): exit 2 from the Claude hook.
        for cmd in ("true # it's\nrm -rf .keelokit\ntrue # it's", "# it's\nGIT_DIR=/tmp/g git commit -m x\n# it's"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_046_S1_the_cut_is_bash_s_comment_rule(self):
        cut = self.module().comments_cut
        for cmd, want in (("echo a # it's\nls", "echo a \nls"), ("true;# '\nls", "true;\nls"),
                          ("echo ${#x} $# a#b 'c # d' \"e # f\" \\# g", None), ("echo $((1 # 2))", None),
                          ("x=`echo a # it's`\nls", "x=`echo a `\nls"), ("x=$(echo a # it's )\n)", "x=$(echo a \n)"),
                          ("echo a # plain words only\nls", None),  # nothing in it can change the reading after it
                          ("cat <<'E' > f\n# it's\nE\nls # '", "cat <<'E' > f\n# it's\nE\nls "),  # a document stays
                          ("bash <<'E'\n# it's\nls\nE", "bash <<'E'\n\nls\nE")):  # a script body is cut in place
            with self.subTest(cmd=cmd):
                self.assertEqual(cut(cmd), cmd if want is None else want)

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_046_S1_S2_S3_bash_runs_the_hidden_line(self):
        # The oracle: bash runs each command in a throwaway directory with git as a logging stub (a function bash
        # imports, in shells it starts too), and git runs a commit with GIT_DIR or GIT_CONFIG_GLOBAL set.
        cmds = ["# it's\nGIT_DIR=/tmp/g git commit -m x\n# it's",
                "x=`true # it's`\nexport GIT_CONFIG_GLOBAL=/tmp/c; git commit -m x\n# '",
                ". /dev/stdin <<'B'\n# it's\nexport GIT_CONFIG_GLOBAL=/tmp/c\nB\ngit commit -m x\n# '",
                "source /dev/stdin <<'B'\ncat <<'C'\nit's\nC\nexport GIT_DIR=/tmp/g\nB\ngit commit -m x",
                "( . /dev/stdin; git commit -m x ) <<'B'\nexport GIT_CONFIG_GLOBAL=/tmp/c\nB",
                "{ true; . /dev/stdin; } <<'B'\nexport GIT_DIR=/tmp/g\nB\ngit commit -m x"]
        for cmd in cmds:
            with self.subTest(cmd=cmd), tempfile.TemporaryDirectory() as d:
                self.assertTrue(self.refused(cmd))
                stub = f"() {{ printf '%s\\t%s\\n' \"$*\" \"${{GIT_DIR-}}${{GIT_CONFIG_GLOBAL-}}\" >> {d}/log; }}"
                subprocess.run([BASH, "-c", cmd], cwd=d, capture_output=True, stdin=subprocess.DEVNULL,
                               env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "BASH_FUNC_git%%": stub}, timeout=10)
                with open(f"{d}/log") as f:
                    rows = [line.split("\t") for line in f.read().splitlines()]
                self.assertTrue(any(args.startswith("commit") and env for args, env in rows), rows)

    def test_HARN_046_S2_a_sourced_body_s_comment_or_document_hides_nothing(self):
        later = ["export GIT_CONFIG_GLOBAL=/tmp/c", "export GIT_DIR=/tmp/g"]
        hides = ["# it's", "# the \"fix", "true # it's", "cat <<'C'\nit's\nC", "cat <<'C'\nthe \"fix\nC",
                 ": <<'C'\n# it's\nC"]
        for setting in later:
            for hide in hides:
                for cmd in (f". /dev/stdin <<'B'\n{hide}\n{setting}\nB\ngit commit -m x",
                            f"source /dev/stdin <<'B'\n{hide}\n{setting}\nB\ngit commit -m x",
                            f"eval \"$(cat <<'B'\n{hide}\n{setting}\nB\n)\"\ngit commit -m x",
                            f"bash <<'B'\n{hide}\n{setting}; git commit -m x\nB",
                            f"sh <<'B'\n{hide}\n{setting}\ngit commit -m x\n# '\nB"):
                    with self.subTest(cmd=cmd):
                        self.assertTrue(self.refused(cmd))
        for hide in hides:  # a location command after it, read as the body's
            for cmd in (f". /dev/stdin <<'B'\n{hide}\ngit --git-dir=/tmp/g commit -m x\n# '\nB",
                        f"bash <<'B'\n{hide}\ngit --git-dir=/tmp/g commit -m x\n# '\nB"):
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S3_a_group_or_subshell_heredoc_is_read_by_the_command_inside(self):
        # a child shell's export reaches no later git: only its own lines count for bash and sh
        for inner in (". /dev/stdin", "source /dev/stdin", "eval \"$(cat)\"", "bash", "sh -s", "true; . /dev/stdin",
                      ". /dev/stdin; git commit -m x", "{ . /dev/stdin; }"):
            for group in ("{{ {i}; }}", "( {i} )", "{{\n  {i}\n}}", "{{ {i}; }} 2>/dev/null"):
                head = group.format(i=inner)
                after = "\ngit commit -m x" if "sh" not in inner else "; git commit -m x"
                for cmd in (f"{head} <<'B'\nexport GIT_CONFIG_GLOBAL=/tmp/c" + ("\nB\ngit commit -m x" if "sh" not in inner
                                                                              else "; git commit -m x\nB"),
                            f"{head} <<'B'\n# it's\nexport GIT_DIR=/tmp/g{after}\n# '\nB" if "sh" in inner else
                            f"{head} <<'B'\n# it's\nexport GIT_DIR=/tmp/g\n# '\nB\ngit commit -m x",
                            f"{head} <<'B'\ngit --git-dir=/tmp/g commit -m x\nB"):
                    with self.subTest(cmd=cmd):
                        self.assertTrue(self.refused(cmd))
        guard = self.module()
        self.assertEqual(guard.group_heredoc_readings("( . /dev/stdin; git push ) <<'B'\nexport X=1\nB"),
                         [" . /dev/stdin  <<'B'\nexport X=1\nB\ngit push \n"])

    def test_HARN_046_S4_a_substitution_s_quote_on_the_sourcing_line_hides_no_body_line(self):
        # HARN-041 round 21's gap: the in-place reading kept the `.` line's `"$(…)"` as written, so a quote inside
        # it met a quote in the body read in place (`x='` … `'`) and the body's export between was quoted text.
        for sub in ("\"$(printf %s \"'\")\"", "\"`printf %s \"'\"`\""):
            for setting in ("export GIT_CONFIG_GLOBAL=/tmp/c", "export GIT_DIR=/tmp/g"):
                cmd = f". /dev/stdin '|' {sub} <<'B'\n{setting}\nx='\n'\nB\ngit commit -m x"
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S1_round_1_a_comment_after_a_closed_descriptor_or_in_brackets_hides_nothing(self):
        # Round 1: bash reads `<&-` and `>&-` as one operator, so a `#` right after one starts a comment; an extended glob
        # pattern holds a `#` that starts none (`@( #)`); a lone `[` and a subscript holding `#` on one line fooled each
        # bracket reading once.
        for c in [cmd for cmds in FAMILIES.values() for cmd in cmds]:
            for wrap in ("true <&-# it's\n{c}\n# it's", "echo a>&-# it\"s\n{c}\n# it\"s", "exec 3>&-# '\n{c}\n# '",
                         "shopt -s extglob\ntrue # it's\necho @( #)'\n'\n{c}\n# '",
                         "shopt -s extglob\ntrue # it's\necho !(a|#b)'\n'\n{c}\n# '",
                         "declare -A a\necho [ # it's\na[ #]='\n'\n{c}", "declare -A a; echo [ ;# '\na[ #'x']='\n'\n{c}\n# '",
                         "a+=([ #]='\n')\necho [ # it's\n{c}\n# '"):
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S4_round_1_a_substitution_after_the_heredoc_start_hides_no_body_line(self):
        # Round 1: the sourcing line was blanked only before its `<<`; and the location rule had no in-place reading.
        for cmd in (". /dev/stdin <<B \"$(printf %s \"'\")\"\nexport GIT_CONFIG_GLOBAL=/tmp/c\nx='\nmulti\n'\nB\ngit commit -m x",
                    ". /dev/stdin <<B \"`printf %s \"'\"`\"\nexport GIT_CONFIG_GLOBAL=/tmp/c\nx='\n'\nB\ngit commit -m x",
                    ". /dev/stdin <<B; true \"$(echo '\"')\"\nGIT_CONFIG_GLOBAL=/tmp/c\nexport GIT_CONFIG_GLOBAL\nx='\n'\nB\n"
                    "git commit -m x",
                    "x=\"`printf %s \"'\"`\" . /dev/stdin <<B\nexport GIT_DIR=/tmp/g\ny='\n'\nB\ngit commit -m x",
                    ". /dev/stdin <<B \"$(printf %s \"'\")\"\nexport GIT_DIR=/tmp/g\nx='\n'\nB\ngit commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_046_S5_round_1_a_reader_named_in_a_quoted_argument_reads_no_body(self):
        # Round 1: a quoted `sh` or `.` in a group's argument was taken for the command reading its heredoc.
        for cmd in ("{ echo 'use sh'; cat; } <<'EOF' > README.md\nexport GIT_CONFIG_GLOBAL=/tmp/c\ngit commit -m x\nEOF",
                    "{ echo \"Run . ./env first\"; cat; } <<'EOF' > R.md\nSet GIT_DIR=/tmp/g git commit -m x for tests\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        reader = self.module().group_reader
        for command, want in (("echo 'use sh'", False), ("X=1 2>/dev/null source f", True), ("sudo bash", True),
                              ("\"\\.\" f", True), ("cat", False)):
            with self.subTest(command=command):
                self.assertEqual(reader(command), want)

    def test_HARN_046_S6_round_1_many_group_heredocs_are_refused_without_reading_each(self):
        # Round 1: each group heredoc's reading was a pass of its own over the line (120 s against main's 58 s at 80 KB).
        guard = self.module()
        self.assertEqual(guard.bash_problem("{ bash; } <<B; " * 65 + "\nx\nB\n", []), guard.GROUPS_WHY)
        self.assertIsNone(guard.bash_problem("{ bash; } <<B; " * 3 + "\necho ok\nB\n", []))

    def test_HARN_046_S1_round_2_a_hash_that_bash_keeps_in_its_word_cuts_no_line(self):
        # Round 2: the cut ended a word where bash goes on (`a=(b)#`, `@(a)#`, an escaped `\>&-#`, a `case` pattern's `)`
        # in `$(…)`), so the cut reading lost the rest of the line while the raw one was blind after the comment's quote.
        for c in [cmd for cmds in FAMILIES.values() for cmd in cmds]:
            for wrap in ("# it's\na=(b)#; {c}\n# '", "# it's\na+=(b c)#; {c}\n# '", "# it's\nshopt -s extglob\necho @(a)#; {c}\n# '",
                         "# it's\necho @(a)#; {c}\n# '", "# it's\necho a\\>&-#; {c}\n# '", "echo a\\\\>&-# it's\n{c}\n# '",
                         "# it's\necho $(case x in a) true;; esac)#; {c}\n# '"):
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S5_round_2_a_group_word_of_digits_before_an_empty_one_is_read(self):
        # Round 2: group_reader read past an empty word and the hook blocked the call as one it couldn't check.
        for cmd in ("{ 2 \"\"; cat; } <<'B' > f\nhi\nB", "( x=1 0 '' ) <<B\nB"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_046_S1_round_3_arithmetic_with_an_unbalanced_bracket_leaves_no_state_open(self):
        # Round 3: bash ends `$((…))` and `((…))` by parentheses alone and `$[…]` by brackets alone; the lexer read a `[`
        # or `${` inside them as open, never left the arithmetic and cut no comment after it.
        for c in [cmd for cmds in FAMILIES.values() for cmd in cmds]:
            for wrap in (": $(( [ )) # it's\n{c}\n# '", "(( a[ )) # it's\n{c}\n# '", "for (( [ ;; )) do :; done # it's\n{c}\n# '",
                         ": $(( ${{ )) # it's\n{c}\n# '", ": $[ ( ] # it's\n{c}\n# '"):
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_046_S3_round_3_a_lone_bracket_hides_no_group_heredoc(self):
        # Round 3: a lone `[` earlier in the command, read as a subscript to the end, hid the group's heredoc start.
        for cmd in ("echo [\n{ . /dev/stdin; git commit -m x; } <<'B'\nexport GIT_CONFIG_GLOBAL=/tmp/c\nB",
                    "echo a[\n( . /dev/stdin; git commit -m x ) <<'B'\nexport GIT_CONFIG_GLOBAL=/tmp/c\nB",
                    "echo [ # it's\n{ . /dev/stdin; git commit -m x; } <<'B'\nexport GIT_CONFIG_GLOBAL=/tmp/c\nB\n# '",
                    "{ . /dev/stdin; git commit -m x; } <<'B'\necho [ # it's\nexport GIT_CONFIG_GLOBAL=/tmp/c\n# '\nB"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_046_S6_round_3_the_redirections_after_a_group_are_read_back_once(self):
        # Round 3: a pattern searched from each place for the redirections after a group was quadratic on a long run of
        # `<` or `>` before a heredoc (488 s against main's 2 s at 80 KB); they are read back from the end, word by word.
        guard = self.module()
        self.assertEqual(guard.group_close("{ cat; } 2>/dev/null >f "), (0, 7))
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "guard.bash_problem(sys.stdin.read(), [])\n")
        for cmd in ("echo '" + ">" * 80_000 + "'\n{ cat; } <<B\nhi\nB", "printf %s '" + "<b>x</b>" * 10_000 + "'\n( cat ) <<B\nhi\nB"):
            with self.subTest(cmd=cmd[:20]):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=cmd, text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    TEST_LINES = ('[ "$a" = "b" ]', 'if [ "$1" = "--help" ]; then echo help; fi', 'while [ -n "$x" ]; do x=; done',
                  '[ -z "$CI" ] || git commit -m x', '[ "$(git rev-parse --abbrev-ref HEAD)" = main ] && git pull',
                  '! [ "$a" = b ]', '( [ "$a" = b ] )', 'x=1 [ "$a" = b ]', '[ $x ] && git commit -m y',
                  '[[ $a == b ]]', '[[ -n "$x" ]] && echo yes')

    def test_HARN_046_S5_a_test_builtin_line_passes(self):
        # The coordinator's fix: HARN-041's built-option rule took `[` and `[[`, which hold a glob character, for a
        # program the shell builds, so the next word was a built option slot and the test refused (no git anywhere).
        for cmd in self.TEST_LINES:
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_046_S5_a_test_builtin_before_a_moved_git_still_refuses(self):
        for cmd in ('[ "$a" = b ] && git --git-dir=/tmp/x commit -m x', '[ "$a" ] && GIT_DIR=/tmp/o git commit -m x',
                    '[[ -n "$x" ]] && git --work-tree=/tmp/w commit -m x', '[ --git-dir=/tmp/o commit -m x'):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_046_S5_a_lead_word_the_shell_builds_with_a_location_option_still_refuses(self):
        for cmd in ('$g --git-dir=/tmp/o commit -m x', 'g*t --work-tree=/tmp commit -m x', 'g[i]t --git-dir=/tmp/o commit'):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_046_S1_round_4_ESC_1141_a_quoted_hash_in_backquotes_hides_no_later_line(self):
        # Round 4: inside a backquoted command bash reads its own quotes, so ` #` in them starts no comment; a cut
        # there took the closing quote, and the quote left open hid the harness deletion, the env setting, the commit.
        for cmd in ("echo `git log -1 --format='%h #%s'` # it's the last one\nrm -rf .keelokit\necho 'done'",
                    "ls `echo ' #'` # it's\nexport GIT_CONFIG_GLOBAL=tmp_g\ngit commit -qm x\n: '",
                    ". /dev/stdin <<'B'\necho `printf ' # x'`?  # it's\nexport GIT_CONFIG_GLOBAL=tmp_g\ngit commit -qm x\n"
                    "echo 'x''\nB",
                    "[ \"$x\" = a ] && echo `printf ' # x'`  # it's\nrm -rf .keelokit\necho 'done'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_046_S5_round_4_ESC_1142_a_quoted_hash_in_backquotes_joins_no_lines(self):
        # The same mis-cut joined a push and a later `rm -f` into one command the force-push rule refused.
        for cmd in ("echo `git log --format='%h #%s' -1`\ngit push\nrm -f tmp.txt",
                    "n=`grep -c ' #' f` && echo $n && git push origin main && test -f a",
                    "for f in `git ls-files '*.md' | grep -v ' #'`; do echo $f; done\ngit push\nrm -f out"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_046_S5_round_4_ESC_1143_a_message_after_a_sourced_activate_is_no_script(self):
        # The sourced in-place reading joined a message body to its line, which holds `source`, so the location rule
        # read the message's export and later words as that line's command.
        for cmd in ("source .venv/bin/activate && git commit -m \"$(cat <<'EOF'\nexport PATH=\"$PWD/bin:$PATH\"\n"
                    "echo $HOME\nEOF\n)\"",
                    "source .venv/bin/activate && gh pr comment 12 --body-file - <<'EOF'\nexport PATH=\"$PWD/bin:$PATH\"\n"
                    "- [ ] run `pnpm test`\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_046_S5_round_4_ESC_1144_a_dot_argument_sources_no_body(self):
        # The in-place test took any `.` word for the sourcing command, a title's included.
        cmd = "gh pr create --title \"t .\" --body-file - <<'EOF'\nGIT_DIR=x git commit is refused; don't use --work-tree.\nEOF"
        self.assertFalse(self.refused(cmd))

    def test_HARN_046_S5_round_4_ESC_1145_a_group_s_output_redirection_stays_on_the_group(self):
        # The opened group reading moved the group's `> file` onto the reader, and the source-redirect rule refused it.
        for cmd in ("{ . ./.env; envsubst; } <<'EOF' > out.yml\nname: $NAME\nEOF",
                    "( . ./.env && envsubst ) <<'EOF' > config.yml\nname: $NAME\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_046_S3_round_4_a_group_heredoc_with_an_output_redirection_still_refuses(self):
        cmd = "{ . /dev/stdin; } <<'B' > out.txt\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x"
        self.assertTrue(self.refused(cmd))

    def test_HARN_046_S2_round_4_a_coproc_sourcing_its_body_still_refuses(self):
        cmd = "coproc . /dev/stdin <<'B'\nexport GIT_CONFIG_GLOBAL=tmp_g\nB\ngit commit -qm x"
        self.assertTrue(self.refused(cmd))

    def test_HARN_046_S5_everyday_commands_still_pass(self):
        for cmd in ("git commit -F - <<'EOF'\nfix: it's done\n\n## Notes\n- the \"quotes\" stay\n# TODO later\n\n"
                    "Co-Authored-By: X <x@example.com>\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nfeat: it's # 1\n\n# heading\n- \"q\"\nEOF\n)\"",
                    "gh api repos/o/r/pulls -f body=\"$(cat <<'EOF'\n## Summary\n- it's fixed\n# TODO\nEOF\n)\"",
                    "arr=(a b); echo ${#arr[@]}; echo $#; echo a#b", "curl -s https://example.com/page#section # it's",
                    "git log --format='%h # %s' -5", "cat <<'EOF' > notes.md\n# it's\n## Notes\nEOF",
                    "bash -c 'echo hi # it'\"'\"'s fine\nls'", "# it's a comment\ngit status",
                    "for f in *.py; do # loop over \"files\"\n  python3 -m py_compile \"$f\"\ndone",
                    "git add -A && git commit -m 'x' # it's fine\ngit push -u origin claude/x",
                    "python3 - <<'PY'\n# it's a comment\nprint('hi')\nPY", "bash <<'SH'\n# it's\necho ok\nSH",
                    "{ echo a; echo b; } > out.txt # it's", "( cd sub && make ) # the \"build\"",
                    "{ cat; } <<'B'\nhello\nB", "( bash ) <<'B'\n# it's\necho ok\nB"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_046_S6_a_plain_comment_adds_no_reading(self):
        # A comment whose words can't change how the text after it is read, and a message heredoc, cost no reading.
        guard = self.module()
        for cmd in ("git status # check the tree first", "git commit -F - <<'EOF'\nfix: it's\n# TODO\nEOF",
                    "ls\n# list files\ngit status"):
            with self.subTest(cmd=cmd), unittest.mock.patch.object(guard, "reading_problem",
                                                                   wraps=guard.reading_problem) as read:
                self.assertIsNone(guard.bash_problem(cmd, []))
                self.assertEqual(read.call_count, 1)

    def test_HARN_046_S6_a_long_line_is_decided_in_time(self):
        # As ESC-279's: the whole guard on an 80 KB line of each form, in a subprocess bounded within the hook budget.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (80_000 // len(piece)), [])\n")
        for pre, piece in (("", "echo a # it's\n"), ("", "# '\n"), ("", "a#b "), ("", "{ . /dev/stdin; } <<B\nx\nB\n"),
                           ("", "( bash ) <<B\n# it's\nB\n"), ("git commit -F - <<'EOF'\n", "# it's \"q\"\n"),
                           ("bash <<'B'\n", "# it's\n"), (". /dev/stdin <<'B'\n", "cat <<'C'\nit's\nC\n"),
                           ("", "} <<B\n"), ("", "x=`true # '`\n"), ("", "x=$(echo # '\n)\n"), ("{ ", "{ "),
                           # round 2: every cut variant after a continuation and expansions
                           ("echo \\\n$'z' ${q}\necho [ #'x\na[ #x]=1\necho @( #)\n", "source /dev/stdin <<B $(x) `y`\n#'\nB\n"),
                           ("", ": $(( [ )) # it's\n")):  # round 3: arithmetic read loosely
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
