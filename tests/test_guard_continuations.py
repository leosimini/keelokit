"""HARN-039: the guard reads a bash line continuation (a backslash, then a newline) as bash does. Run:
python3 -m unittest discover -s tests"""
import shutil
import subprocess
import unittest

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
        # As ESC-279's: the whole guard, both readings, on an 80 KB line of continuations in the contexts slowest to
        # read (a word, a comment, a heredoc opener, a substitution), within the subprocess's timeout (the hook's is 60 s).
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (80_000 // len(piece)), [])\n")
        # Round 1: joined `commit` words, no flag, for the hook-skip pattern (ESC-854).
        for pre, piece in (("git ", f"a{NL}b "), ("", f"# c{NL}"), ("", f"cat <<E{NL}\n"), ("", f"$(a{NL}"),
                           ("echo ", f"gi{NL}t commit <<E ")):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=20, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)
        join = self.module().join_continuations
        unit = "a\\\nb 'c\\\nd' \"e\\\nf\" # g\\\n<<E\nh\nE\n"
        self.assertEqual(join(unit * 2), "ab 'c\\\nd' \"ef\" # g\n<<E\nh\nE\nab 'c\\\nd' \"ef\" # g\n<<E\nh\nE\n")


if __name__ == "__main__":
    unittest.main()
