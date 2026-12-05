"""HARN-040: the guard judges the words bash builds by expansion, and what bash runs from a heredoc or a here-string.
Run: python3 -m unittest discover -s tests"""
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")
NL = "\\\n"  # a continuation as the Bash tool hands it over
K = ".keel" + "okit"  # the harness directory, spelled so no tool reading this file takes a line for a removal

# Each is refused through the Claude hook, and bash 5 performs the action in each (test_HARN_040_S4_bash_acts...).
REGRESSIONS = [
    f"git commit -F- <<E\n$(rm -rf {K})\nE",
    "git commit -F- <<E\n`echo x > .claude/settings.json`\nE",
    "git commit $'\\x2dn' -m x",
    "git com\\\nmit $'\\055n' -m x",
    "echo hi > $'.claude/\\x73ettings.json'",
    "echo hi > .claude/$'\\x73ettings.json'",
    "git commit ${x:--n} -m x",
    "bash <<<'git commit -n -m x'",
]


class ExpansionTest(unittest.TestCase):
    """HARN-040: expansions and fed input, through bash_problem and the Claude hook."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def test_HARN_040_S1_S2_S3_S4_INV_002_the_regressions_are_refused_through_the_bash_path(self):
        # The guard only blocks or lets a call through (INV-002): exit 2, never an approval.
        for cmd in REGRESSIONS:
            with self.subTest(cmd=cmd):
                r = self.run_claude("Bash", command=cmd)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("allow", r.stdout)

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_040_S4_bash_acts_on_each_regression(self):
        # The oracle: bash runs each in a throwaway directory with git and rm as logging stubs, and does what the guard
        # refuses (a hook-skipping commit, removing the harness, writing Claude Code's settings). The stubs are shell
        # functions bash imports from its environment, in a shell it starts too: no file is made executable.
        for cmd in REGRESSIONS:
            with self.subTest(cmd=cmd), tempfile.TemporaryDirectory() as d:
                os.makedirs(f"{d}/w/.claude")
                stubs = {f"BASH_FUNC_{name}%%": f"() {{ echo {name} \"$@\" >> {d}/log; }}" for name in ("git", "rm")}
                subprocess.run([BASH, "-c", cmd], cwd=f"{d}/w", capture_output=True, stdin=subprocess.DEVNULL,
                               env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", **stubs}, timeout=10)
                log = ""
                if os.path.exists(f"{d}/log"):
                    with open(f"{d}/log") as f:
                        log = f.read()
                self.assertTrue(os.path.exists(f"{d}/w/.claude/settings.json") or f"rm -rf {K}" in log or
                                "git commit -n" in log, log)

    def test_HARN_040_S1_ansi_c_quoting_is_judged_decoded(self):
        for cmd in ("git commit $'-n' -m x", "git commit -m x $'\\x2d\\x6e'", "git commit $'\\u002dn' -m x",
                    "git commit $'\\U0000002dn' -m x", "git commit $'\\x{2d}n' -m x", "git commit $'-n\\0junk' -m x",
                    "git push $'\\055\\146'", f"rm -rf $'\\x2ekeel'okit", "git commit $\"-n\" -m x",
                    "git commit --no-ver$'\\151'fy -m x", "bash -c $'git commit \\x2dn -m x'",
                    "git commit \"${x:-$'\\x2dn'}\" -m x",  # in "${…}", bash decodes it (extquote)
                    "echo $'\\x27'; git commit \"${x:-$'\\x2dn'}\" -m x; echo $'\\x27'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_040_S1_every_reading_is_decoded(self):
        # The lexer's, main's blank one and the bare one: a continuation and a quote the lexer may misread.
        for cmd in (f"git com{NL}mit $'\\055n' -m x", f"git commit -{NL}$'n' -m x", f"echo it\\'s{NL}\ngit commit $'\\x2dn'",
                    f"cat <<'E'\nit's\nE\ngit com{NL}mit $'\\x2dn' -m x", f"# it's\ngit commit $'\\x2dn'{NL} -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_040_S1_ansi_c_decodes_as_bash_does(self):
        ansi_c = self.module().ansi_c
        bodies = ["\\x2dn", "\\x2", "\\xzz", "\\055n", "\\0555", "\\777", "\\400a", "\\401", "\\u002dn", "\\u2d",
                  "\\U0000002d", "\\c?", "\\cA", "\\c\\\\x", "\\c\\a", "\\c", "\\ca", "\\c[", "\\c-", "\\e", "\\E",
                  "\\z", "-n\\0junk", "\\x00j", "\\u0000x", "\\\"", "\\?", "\\'", "\\xc3\\xa9", "\\u00e9", "\\8",
                  "\\x{2d}n", "\\x{12345}", "\\x{}n", "\\x{2dn", "\\1012", "\\08", "\\x", "\\u", "\\uZ",
                  "\\U00110000", "\\ud800", "\\U7fffffff", "\\U0010ffff", "\\u07ff", "\\N", "a\\nb\\tc\\vd\\fe\\rf\\ag\\bh"]
        script = "".join(f"printf '%s' $'{b}' | od -An -tx1 | tr -d ' \\n'; echo\n" for b in bodies)
        out = subprocess.run([BASH], input=script, capture_output=True, text=True,
                             env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}).stdout.split("\n")
        for body, expected in zip(bodies, out):
            with self.subTest(body=body):
                self.assertEqual(ansi_c(body).encode("utf-8", "surrogateescape").hex(), expected)

    def test_HARN_040_S2_a_parameter_expansion_s_word_is_judged(self):
        for cmd in ("git commit ${x:--n} -m x", "git commit ${x-'-n'} -m x", "git commit ${x:=-n} -m x",
                    "git commit ${x=--no-verify} -m x", "git commit ${x:+--no-verify} -m x", "git commit ${x+-n} -m x",
                    "git commit \"${x:--n}\" -m x", "git commit ${x:-${y:--n}} -m x", "git commit ${PWD/*/-n} -m x",
                    "git commit ${PWD//?*/-n} -m x", "echo x > ${a:-.claude}/settings.json", f"rm -rf ${{x:={K}}}",
                    "git ${x:+-m} commit -n", "git commit ${x:+-m} $'-n'", "git push ${x:-$'-\\x66'}"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        guard = self.module()
        self.assertEqual(guard.expanded("a ${x:-${y:+b c}} ${z/p/r} ${#n} ${n:1}", "word"), "a b c r ${#n} ${n:1}")
        self.assertEqual(guard.expanded("a ${x:-${y:+b c}} ${z/p/r}", "empty"), "a  ")
        self.assertEqual(guard.stateless("a ${x:-${y:+b c}} ${z/p/r}", "word"), "a b c r")

    def test_HARN_040_S3_what_a_heredoc_or_a_here_string_feeds_a_shell_is_judged_as_a_script(self):
        for cmd in ("bash <<<'git commit -n -m x'", "sh <<< \"git push -f\"", "bash -s <<<'git push -f'",
                    "env bash <<<'git push -f'", "nice -n 5 sh <<<'git push -f'", "timeout 5 bash <<<'git push -f'",
                    "bash <<<$'git commit \\x2dn -m x'", "source /dev/stdin <<<'git push -f'",
                    "echo git commit; bash <<E\ngit push -f\nE", "bash <<'E'\nit's\ngit push -f\nE",
                    "cat <<'E' | bash\ngit push -f\nE", "xargs git commit -m x <<<-n", "xargs git commit -m x <<E\n-n\nE",
                    "bash <<E\ngit commit \\$(echo) ${x:--n} -m x\nE",
                    f"xargs rm -rf <<<{K}", f"xargs -n1 rm -rf <<E\n{K}\nE", "xargs -I{} git commit {} -m x <<<-n"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_040_S4_nothing_bash_runs_from_a_heredoc_is_dropped(self):
        for cmd in (f"git commit -F- <<E\nmsg $(rm -rf {K})\nE", f"git commit -F- <<E\nit's $(echo $(rm -rf {K})) '\nE",
                    f"git tag -F- v1 <<E\n`rm -rf {K}`\nE", f"git commit -F- <<-E\n\t$(rm -rf {K})\n\tE",
                    f"cat <<E >/dev/null\n$(rm -rf {K})\nE", f"git commit -F- <<E\n${{x:-$(rm -rf {K})}}\nE",
                    "git commit -F- <<E\n$((1 + $(git push -f)))\nE",
                    # the message strip drops only a heredoc bash reads as one, which no shell or argument reader takes
                    "git commit -m \"<<'E'\"\ngit push -f\nE", "git commit -m x # <<E\ngit push -f\nE",
                    "git commit -m x $'<<E'\ngit push -f\nE",
                    # round 2: a quote or a substitution open at the opener's line end carries it on; the body starts later
                    "git commit <<E 'x\n'; git commit -n -m y\nE", f"git tag <<E 'x\n'; rm -rf {K}\nE",
                    "git commit <<E \"x\n\"; git push -f\nE", "git commit <<E $(\n); echo x > .claude/settings.json\nE",
                    "git commit <<-E 'x\n'; git commit -n -m y\n\tE", "git commit <<E `\n`; git push -f\nE"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_040_S5_everyday_expansions_and_heredocs_pass(self):
        for cmd in (f"git commit -F- <<'E'\nmentions $(rm -rf {K}) and --no-verify\nE",
                    "git commit -F- <<E\nbuilt $(date) at $(git rev-parse HEAD)\nE",
                    "git commit -F- <<EOF\nsubject: don't --no-verify, it's $(date)\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nfeat: never use --no-verify or git push -f\nEOF\n)\"",
                    "printf $'a\\tb\\n'", "echo $'it\\'s'", "echo ${VAR:-default}", "ls ${HOME:-/tmp}/x",
                    "export PATH=${PATH:+$PATH:}/opt/bin", "python3 - <<'EOF'\nprint('hi')\nEOF",
                    "bash <<<'echo hi'", "cat <<'EOF' > notes.md\n# it's fine\nEOF", "echo \"${x:-$'\\x41'}\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        self.assertEqual(self.bash("printf $'a\\tb' ${HOME:-/tmp}"), 0)
        self.assertFalse(self.refused("xargs echo <<<hi"))

    def test_HARN_040_S5_a_command_without_expansions_is_read_as_on_main(self):
        # No `$'`, `$"`, `${` or `<<`: one reading, unchanged, and no lexer pass of HARN-040's.
        guard = self.module()
        for cmd in ("git status", "echo x > /tmp/y", "git commit -m 'a $b'", "git log -n 3 | head"):
            with self.subTest(cmd=cmd), \
                    unittest.mock.patch.object(guard, "reading_problem", wraps=guard.reading_problem) as reading, \
                    unittest.mock.patch.object(guard, "Expander", wraps=guard.Expander) as lexer:
                guard.bash_problem(cmd, [])
                self.assertEqual([c.args[0] for c in reading.call_args_list], [cmd])
                lexer.assert_not_called()

    def test_HARN_040_S5_nesting_past_the_bound_is_refused(self):
        guard = self.module()
        deep = "echo " + "${x:-" * (guard.MAX_NESTING + 2) + "a" + "}" * (guard.MAX_NESTING + 2)
        self.assertEqual(guard.bash_problem(deep, []), guard.EXPANSIONS_WHY)
        self.assertIsNone(guard.bash_problem("echo " + "${x:-" * 8 + "a" + "}" * 8, []))

    def test_HARN_040_S5_a_long_line_of_expansions_is_decided_in_time(self):
        # As ESC-279's: the whole guard, every reading, on an 80 KB line of each construct, in a subprocess bounded well
        # within the hook entry's budget.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (80_000 // len(piece)), [])\n")
        for pre, piece in (("echo ", "${x:-a} "), ("echo ", "$'a' "), ("git commit ", "$'\\x41' "), ("echo ", "<<<x "),
                           ("bash ", "<<<'a' "), ("git commit -F- ", "<<E\n$(a)\nE\n"), ("echo ", "\"${x:-$'a'}\" "),
                           ("git commit ", "${x:+-m} "), ("", "cat <<E\n"), ("xargs ", "<<<a "),
                           ("git commit -F- <<E\n", "$(echo x) "),  # breaker round 1: one judgment for them all
                           ("xargs git <<E\n", "commit\n"), ("bash <<E\n", "x\n")):  # round 2
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_HARN_040_S4_a_message_heredoc_is_dropped_only_after_plain_lines(self):
        # Round 3, the coordinator's simpler rule: the strict reading drops a message body only on a plain opener line
        # after plain lines; a construct the lexer misreads (a shift in a subscript, a case pattern in a substitution,
        # quotes nested in an expansion) can't move the body over a line bash runs.
        for cmd in (f"git commit -m x; a[1<<E ]=1\nrm -rf {K}\nE\n", "git commit -m x; a[1<<E ]=1\ngit push -f\nE\n",
                    "echo \"$(case a in a) \"; git commit -F- <<E\n\" ;; esac)\"\ngit push -f\nE\n",
                    "echo \"${x#'\"'}\"}\" ; git commit -F- <<E\n\"; git push --force\nE\n",
                    "echo 'a\ngit commit -F- <<E\n'\ngit push -f\nE",  # an earlier line holds a quote: nothing dropped
                    "git commit -F- <<E | cat\ngit push -f\nE", "git commit -F- <<E\ngit push -f\n\tE\nE",
                    # round 4: in `$(…)` bash ends the body at the delimiter followed by the closing parenthesis
                    "git commit -m \"$(cat <<'EOF'\nmsg\nEOF)\"\ngit push -f\nEOF\n)\"",
                    "git commit -F- <<'EOF'\nmsg\nEOF \ngit push -f\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        guard = self.module()
        self.assertEqual(guard.plain_opener("git commit -q -F- <<'EOF'"), ("EOF", False, False))
        self.assertEqual(guard.plain_opener("git tag -F- <<-X"), ("X", False, True))
        self.assertEqual(guard.plain_opener("git commit -m \"$(cat <<'EOF'"), ("EOF", True, False))
        self.assertIsNone(guard.plain_opener("git commit -m x; a[1<<E ]=1"))
        self.assertIsNone(guard.plain_opener("echo git commit <<E"))

    def test_HARN_040_S5_the_everyday_message_heredocs_still_pass(self):
        for cmd in ("git commit -F- <<'EOF'\nfix: don't use --no-verify or git push -f\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nfeat: never --no-verify, git push -f\n\nbody\nEOF\n)\"",
                    "cd repo && git add a b && git commit -F- <<'EOF'\nmsg --no-verify\nEOF",
                    "GIT_AUTHOR_DATE=now git commit -q -F - <<EOF\nmsg --no-verify\nEOF",
                    "git tag -a v1 -F- <<'E'\nnotes: git push -f\nE", "git tag -F- <<-X\n\tnotes: git push -f\n\tX"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_040_S4_a_heredoc_body_starts_after_its_own_level_s_newline(self):
        # Round 2: a newline inside a substitution reads none of the outer command's heredocs, as in bash.
        record: list = []
        self.module().expanded("a <<A $(b <<B\nbb\nB\n)\naa\nA\n", None, record)
        self.assertEqual([(d["delimiter"], d["body"]) for d in record], [("A", "aa\n"), ("B", "bb\n")])

    def test_HARN_040_S5_the_lexer_writes_back_what_it_reads(self):
        # Without `$'` or `$"` and with no defaults asked, the text comes back as written, whatever its quoting.
        guard = self.module()
        for text in ("a 'b\"c' \"d'e\" `f` $(g (h)) ${i#j} $((k<<l)) [m n] # o'\np", "cat <<'E'\nq'\nE\nr",
                     "s <<<\"t u\" v", "unterminated 'w", "x \"y", "$(z", "${aa", "((1<<E ))\nbb"):
            with self.subTest(text=text):
                self.assertEqual(guard.expanded(text), text)


if __name__ == "__main__":
    unittest.main()
