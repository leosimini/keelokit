"""HARN-039: the guard reads a bash line continuation (a backslash, then a newline) as bash does. Run:
python3 -m unittest discover -s tests"""
import shutil
import subprocess
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")
NL = "\\\n"  # a continuation as the Bash tool hands it over


class ContinuationTest(unittest.TestCase):
    """HARN-039: every place the guard splits a command into words reads continuations as bash does."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def test_HARN_039_S1_INV_002_inline_config_split_by_a_continuation_is_refused_through_the_bash_path(self):
        # HARN-034's local repros, fixed then only in its config text pass: through the Claude hook, exit 2. The guard
        # only blocks or lets through (INV-002): it never answers with an approval.
        for cmd in ("git -c core.\\\nfsmonitor=x status", "/usr/bin/g?t -c core.fs\\\nmonitor=x status",
                    "/usr/bin/g?t -c core.fsmonitor\\\n=x status", f"gi{NL}t commit -n -m x"):
            with self.subTest(cmd=cmd):
                r = self.run_claude("Bash", command=cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("allow", r.stdout)

    def test_HARN_039_S1_a_word_split_by_a_continuation_is_one_word(self):
        for cmd in (f"gi{NL}t commit -n -m x", f"git com{NL}mit -n -m x", f"git commit --no-ver{NL}ify -m x",
                    f"git commit -{NL}n -m x", f'git commit "--no-ver{NL}ify" -m x',  # in double quotes
                    f"echo '{{}}' > .cla{NL}ude/settings.json", f"echo x >.cla{NL}ude/settings.json",  # a redirect
                    f"cp /tmp/s.json .cla{NL}ude/settings.json", f"rm -rf .keelo{NL}kit",
                    f"echo KEY=1 > .e{NL}nv", f"git push --for{NL}ce origin main", f"git push -{NL}f",
                    f"`gi{NL}t commit -n -m x`", f"echo $(gi{NL}t commit -n -m x)",
                    f"bash -c 'gi{NL}t commit -n -m x'",  # the inner shell joins it
                    f"git -c core.hooks{NL}Path=/dev/null commit -m x", f"git -c alias.c='commit --no-ver{NL}ify' c"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_039_S2_a_comment_ends_at_its_newline(self):
        # A backslash ending a comment continues nothing: the next line is a command, even split itself.
        for cmd in (f"echo hi # note {NL}git commit -n -m x", f"echo hi # note{NL}gi{NL}t commit -n -m x",
                    f"# note{NL}git push -f", f"echo {NL}# note{NL}git commit -n -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        # A `#` inside a word starts no comment: the continuation after it still joins.
        self.assertTrue(self.refused(f"echo a#b{NL}c; gi{NL}t commit -n -m x"))

    def test_HARN_039_S2_only_a_real_comment_or_quote_keeps_a_continuation(self):
        # Breaker round 1: an escaped blank or operator, a substitution's closing parenthesis and `${…}` start no
        # comment; `$$` opens no ANSI-C quote; `<<` in `${…}` is no heredoc; a delimiter split by a continuation is
        # unquoted. Each kept a later continuation, so neither reading saw the word bash ran.
        for cmd in (f"echo \\ #x; gi{NL}t push -f", f"echo \\;#x; gi{NL}t push -f",
                    f"echo \\ #x; echo x > .claude/sett{NL}ings.json", f"echo $(echo)#x; gi{NL}t push -f",
                    f"echo <(echo)#x; gi{NL}t push -f", f"echo $((1))#x; gi{NL}t push -f",
                    f"echo ${{x:- #}}; gi{NL}t push -f", f"echo $$'\\'; gi{NL}t push -f #'",
                    f"echo ${{x:-<<'E'}}\ngi{NL}t push -f", f"cat <<E{NL}OF\nx\nEO{NL}F\ngi{NL}t push -f"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        # A subshell's closing parenthesis does end a word: a comment may follow it, as in bash.
        self.assertEqual(self.module().join_continuations(f"(ls)#c{NL}ls"), "(ls)#c\nls")

    def test_HARN_039_S2_a_misread_heredoc_or_arithmetic_keeps_no_continuation(self):
        # Breaker round 2: an ANSI-C quoted delimiter, a quoted body's line of the delimiter and a backslash, a shift in
        # `$[…]` or in a group inside arithmetic, and a substitution holding a subshell. Each left the lexer in a
        # heredoc body or a quote bash had closed; the naive reading (every continuation removed) is judged too.
        for cmd in (f"cat <<$'E'\nhi\nE\ngit commit -{NL}n -m x", f"cat <<'E'\nE{NL}it's\nE\ngit commit -{NL}n -m x",
                    f"cat <<'E'\nE{NL}it's\nE\necho hi >.cla{NL}ude/settings.json",
                    f'echo $[1<<"2"]\ngit commit -{NL}n -m x', f'echo $(( (1<<"2") ))\ngit commit -{NL}n -m x',
                    f'(( (1<<"2") ))\ngit commit -{NL}n -m x', f"x=$((echo a) )\ncat <<'E'\nit's\nE\ngit commit -{NL}n -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_039_S4_a_command_of_too_many_continuations_is_refused(self):
        # Round 2: 500 continuations are read, 501 refused, wherever they sit (a heredoc's body counts too).
        guard = self.module()
        self.assertEqual(guard.MAX_CONTINUATIONS, 500)
        self.assertIsNone(guard.bash_problem("echo " + "a \\\n" * 500, []))
        for cmd in ("echo " + "a \\\n" * 501, "cat <<'E'\n" + "a \\\n" * 501 + "E"):
            with self.subTest(cmd=cmd[:12]):
                why = guard.bash_problem(cmd, [])
                self.assertEqual(why, guard.CONTINUATIONS_WHY)
                self.assertIn("join the lines, or write the script to a file and run it", why)

    def test_HARN_039_S5_a_continuation_is_judged_joined_however_the_lexer_reads_it(self):
        # Round 2: even a lexer that kept every continuation (the worst misread) leaves the naive reading, where every
        # continuation is removed, to see the word bash runs.
        guard = self.module()
        with unittest.mock.patch.object(guard, "join_continuations", side_effect=lambda cmd: cmd):
            for cmd in (f"gi{NL}t commit -n -m x", f"git push --for{NL}ce", f"echo x > .cla{NL}ude/settings.json"):
                with self.subTest(cmd=cmd):
                    self.assertIsNotNone(guard.bash_problem(cmd, []))
        # The naive reading's over-block: a comment that a join turns into a flag next to git (main over-reads
        # comments the same way: `git commit -m x # -n` is refused there too).
        self.assertIsNotNone(guard.bash_problem(f"git commit -m x # skip -{NL}n later", []))
        self.assertIsNotNone(self.module().bash_problem("git commit -m x # skip -n later", []))

    def test_HARN_039_S4_a_line_without_continuations_is_read_once_as_written(self):
        # Main's ESC-279 lines hold no continuation: the guard reads them once, unchanged, as main did, so they cost
        # main's time plus one linear pass of the lexer.
        guard = self.module()
        for pre, piece in (("git ", "-C "), ("git -C ", "-c "), ("git ", "--git-dir "), ("", "git "), ("git ", "-c a=b "),
                           ("", "\n"), ("git ", "|"), ("echo x > ", "|"), ("", "echo x|")):
            cmd = pre + piece * (2000 // len(piece))
            with self.subTest(pre=pre, piece=piece), \
                    unittest.mock.patch.object(guard, "reading_problem", wraps=guard.reading_problem) as reading:
                guard.bash_problem(cmd, [])
                self.assertEqual([c.args[0] for c in reading.call_args_list], [cmd])

    def test_HARN_039_S5_a_message_heredoc_without_its_delimiter_hides_nothing(self):
        # Breaker round 3: a reading that joined a message heredoc's last line onto its delimiter line left the
        # delimiter unfound, and the whole rest of the command was dropped as message text. Now nothing is dropped
        # past a delimiter that isn't there (an unterminated message is read as commands: fail-closed).
        guard = self.module()
        self.assertEqual(guard.strip_message_heredocs("git commit -F- <<'E'\nmsg\ngit push -f"),
                         "git commit -F- <<'E'\nmsg\ngit push -f")
        self.assertEqual(guard.strip_message_heredocs("git commit -F- <<'E'\nmsg\nE\nls"), "git commit -F- <<'E'\nE\nls")
        with unittest.mock.patch.object(guard, "join_continuations", side_effect=lambda cmd: cmd):  # a desynced lexer
            for cmd in (f"git commit -F- <<'E'\nmsg{NL}E\ngit push -f", f"git commit -F- <<'E'\nmsg{NL}E\ngit pu{NL}sh -f"):
                with self.subTest(cmd=cmd):
                    self.assertIsNotNone(guard.bash_problem(cmd, []))
        self.assertIsNone(guard.bash_problem("git commit -F- <<'EOF'\nfeat: x\n\nmentions --no-verify\nEOF", []))

    def test_HARN_039_S5_no_lexer_state_hides_a_word_from_the_bare_reading(self):
        # Round 4 (the coordinator's cold breaker): a lexer desync (a subscript, a here-string, a delimiter holding a
        # substitution or an escaped quote) together with backslashes bash keeps, which flipped the naive reading's
        # quote parity. Each must be refused: bash performs the action in every one.
        repros = {
            "A1": "(a[1<<'E']=x)\necho \\\\\n\"q\";echo {} > .claude/se\\\ntting\\\ns.j\\\nson\n#\"",
            "A2": "(a[1<<'E']=x)\necho \\\\\n\"q\";rm -\\\nrf .keel\\\nokit\n: '\n'",
            "A3": ": <<<\"it's\"\necho \\\\\n\"q\";git com\\\nmit -n -m x # \"",
            "A4": "cat <<'E'$(x)\nhello\nE$(x)\necho \\\\\n\"q\";git commit -\\\n-no-veri\\\nfy -m x #'\"",
            "A5": "echo 'say \"x\"' \\\ncat <<\"E\\\"\\\nF\\\n\"\nE\"F\nprintf %s\\\\\ngit -c c\\\nore.ho\\\noksPath=/dev/null\\\n"
                  " commit -m x #'\"",
        }
        guard = self.module()
        for name, cmd in repros.items():
            with self.subTest(name=name):
                self.assertIsNotNone(guard.bash_problem(cmd, []))
        # Even a lexer that read nothing right leaves the bare reading: no quote, comment or heredoc hides a word there.
        with unittest.mock.patch.object(guard, "join_continuations", side_effect=lambda cmd: cmd):
            for cmd in (f"echo '\n' # x{NL}gi{NL}t commit -n -m x", f"echo x\\\r\ngi{NL}t push -f",
                        f"git commit -m 'x' -F- <<E\n\"\nE\ngi{NL}t push -f", f"echo 'a' \"#\" '{NL}' && gi{NL}t push -f"):
                with self.subTest(cmd=cmd):
                    self.assertIsNotNone(guard.bash_problem(cmd, []))
        join = guard.join_continuations  # the lexer, as bash reads these (B1, B2: delimiters and quoted bodies)
        self.assertEqual(join("cat << 'E E'\nb\nE \\\nE\n"), "cat << 'E E'\nb\nE \nE\n")
        self.assertEqual(join("cat <<\"E\"\n$x `\\\ny`\nE\n"), "cat <<\"E\"\n$x `\ny`\nE\n")
        self.assertEqual(join(': <<<"it\'s"\nec\\\nho'), ': <<<"it\'s"\necho')
        self.assertEqual(join("a[1<<'E']=x\nec\\\nho"), "a[1<<'E']=x\necho")
        self.assertEqual(join('cat <<"E\\"F"\nb\nE"F\nec\\\nho'), 'cat <<"E\\"F"\nb\nE"F\necho')

    def test_HARN_039_S5_the_bare_reading_over_blocks_only_alongside_a_continuation(self):
        guard = self.module()
        # Quoted text naming a refused action is refused once the command holds a continuation (the documented
        # over-block), and passes without one, as on main.
        self.assertIsNotNone(guard.bash_problem(f"echo 'do not run git commit -n' {NL} && ls", []))
        self.assertIsNone(guard.bash_problem("echo 'do not run git commit -n' && ls", []))
        for cmd in (f"cat <<'EOF' > build.sh\nmake {NL}  all\nrm -rf dist {NL}  out\nEOF",
                    f'git commit -m "fix: split {NL} message" -m "Story: X-1"', f"pytest {NL}  -k guard # quick"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(guard.bash_problem(cmd, []))

    def test_HARN_039_S2_heredoc_bodies_are_read_as_bash_reads_them(self):
        # An apostrophe in a heredoc body opens no quote, so a continuation after the heredoc still joins.
        for cmd in (f"cat <<EOF\ndon't\nEOF\ngi{NL}t commit -n -m x", f"cat <<'EOF'\ndon't {NL}x\nEOF\ngi{NL}t push -f",
                    f"cat <<-EOF\n\tit's\n\tEOF\ngit commit --no-ver{NL}ify -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_039_S3_what_bash_keeps_is_not_joined(self):
        join = self.module().join_continuations
        for cmd, read in ((f"echo 'a{NL}b'", f"echo 'a{NL}b'"), (f"echo $'a{NL}b'", f"echo $'a{NL}b'"),
                          (f'echo "$(printf \'a{NL}b\')"', f'echo "$(printf \'a{NL}b\')"'),
                          (f"echo a # c{NL}ls", "echo a # c\nls"), (f"cat <<'E'\na{NL}b\nE", "cat <<'E'\na\nb\nE"),
                          ("echo a\\\\\nls", "echo a\\\\\nls"), ("echo a\\\r\nls", "echo a\\\r\nls"),
                          (f'echo "a{NL}b"', 'echo "ab"'), (f"echo `printf 'a{NL}b'`", "echo `printf 'ab'`"),
                          (f'echo "${{x:-\'a{NL}b\'}}"', 'echo "${x:-\'ab\'}"'), (f"cat <<E\na{NL}b\nE", "cat <<E\nab\nE"),
                          ("echo a\\", "echo a")):
            with self.subTest(cmd=cmd):
                self.assertEqual(join(cmd), read)
        # Harmless lines stay allowed: a single-quoted text or a comment that a join would make look like a flag.
        for cmd in (f"echo '--no-ver{NL}ify' && git status", f"git commit -m 'skip with -{NL}n? no' -m x",
                    f"ls # gi{NL}t\necho ok", "echo a\\\\\nls", "echo 'a\\\r\nb'"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_039_S3_the_lexer_agrees_with_bash(self):
        # Real bash is the oracle: the words it runs, as printf prints them, equal the words of the guard's reading.
        join = self.module().join_continuations
        for script in (f'printf "[%s]" a{NL}b "c{NL}d" \'e{NL}f\' $\'g{NL}h\'', f"printf '[%s]' x # c{NL}\nprintf '[%s]' y",
                       f"printf '[%s]' `printf 'p{NL}q'` \"$(printf 'r{NL}s')\"", "printf '[%s]' a\\\\\nprintf '[%s]' b",
                       f"cat <<E\nab{NL}cd\nE\nprintf '[%s]' z", f"cat <<'E'\nab{NL}cd\nE\nprintf '[%s]' z"):
            with self.subTest(script=script):
                as_written = subprocess.run([BASH, "-c", script], capture_output=True, text=True).stdout
                as_read = subprocess.run([BASH, "-c", join(script)], capture_output=True, text=True).stdout
                if "<<'E'" in script:  # a quoted body keeps its backslash in bash; the guard's reading drops it
                    as_written = as_written.replace(NL, "\n")
                self.assertEqual(as_read, as_written)

    def test_HARN_039_S4_everyday_multi_line_commands_pass(self):
        for cmd in (f'git commit -m "feat: one long message {NL}  that goes on" -m "Story: X-1"',
                    f"python3 -m unittest {NL}  tests.test_guard {NL}  tests.test_hooks",
                    f"pnpm test {NL}  --filter api", f"git log {NL}  --oneline -5",
                    f"docker run --rm {NL}  -v \"$PWD:/w\" {NL}  img", f"cat <<'EOF' > notes.md\nline {NL}\nEOF",
                    f"git commit -F- <<'EOF'\nsubject\n\nbody with a trailing {NL}\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in (f'git commit -m "feat: x {NL} y"', f"python3 -m unittest {NL} tests.test_guard"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_039_S4_a_long_line_full_of_continuations_is_decided_in_time(self):
        # As ESC-279's: the whole guard, every reading, on an 80 KB line of 500 continuations in the contexts slowest to
        # read (a word, a comment, a heredoc opener, a substitution), within the subprocess's timeout (the hook's is 60 s).
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * 500, [])\n")
        # Round 1: joined `commit` words, no flag, for the hook-skip pattern (ESC-854).
        pad = "w " * 75  # 500 continuations, the most read, over 80 KB
        for pre, piece in (("git ", f"a{NL}b {pad}"), ("", f"# c{NL}{pad}"), ("", f"cat <<E{NL}\n{pad}"),
                           ("", f"$(a{NL}{pad}"), ("echo ", f"gi{NL}t commit <<E {pad}")):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=20, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)
        join = self.module().join_continuations
        unit = "a\\\nb 'c\\\nd' \"e\\\nf\" # g\\\n<<E\nh\nE\n"
        self.assertEqual(join(unit * 2), "ab 'c\\\nd' \"ef\" # g\n<<E\nh\nE\nab 'c\\\nd' \"ef\" # g\n<<E\nh\nE\n")


if __name__ == "__main__":
    unittest.main()
