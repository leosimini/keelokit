"""HARN-048: the guard splits a command where bash does.
Run: python3 -m unittest discover -s tests"""
import subprocess
import unittest
import unittest.mock

import test_guard as guard_tests  # modules, not their TestCase classes, so they don't run twice here
import test_guard_hidden_lines as hidden

# What may come before a command and leave it running in the foreground after a lone `&` (background and go on).
AMP = ["true & {c}", "true&{c}", "( true ) & {c}", "{{ true; }}& {c}", "sleep 1 & true & {c}", "if true; then :; fi & {c}",
       "true 2>&1& {c}", "! true & {c}", "time true & {c}", "cat <<< x & {c}", "# it's\ntrue & {c}",
       "cat <<E\n'\nE\ntrue & {c}", "true \\\n& {c}", "echo '$(' & {c}"]
# A substitution (or an expansion) that holds a separator: segments() split the outer command inside it.
SUBST = ["$(true; true)", "$(true | cat)", "`true; true`", "`true|cat`", "$(true\ntrue)", "$(true && true)",
         "$(true & true)", "<(true; true)", "$[1|0]", "$((1|0))", "$(echo ')'; true)", "$(# c;\n)"]


class SplitTest(unittest.TestCase):
    """HARN-048: a lone `&` and a separator inside a substitution split the command where bash splits it."""
    setUp = guard_tests.GuardTest.setUp
    tearDown = guard_tests.GuardTest.tearDown
    module = guard_tests.GuardTest.module
    env = guard_tests.GuardRegistryTest.env
    run_claude = guard_tests.GuardRegistryTest.run_claude
    claude = guard_tests.GuardRegistryTest.claude
    bash = guard_tests.GuardRegistryTest.bash

    def refused(self, cmd: str) -> bool:
        return self.module().bash_problem(cmd, []) is not None

    def after_amp(self, *commands: str) -> None:
        for c in commands:
            for pre in AMP:
                cmd = pre.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_a_lone_amp_hides_no_harness_deletion(self):
        self.after_amp("rm -rf .keelokit", "rm -rf .keelokit/bin", "mv .keelokit k", "git rm -r .keelokit",
                       "( rm -rf .keelokit )", "command rm -rf .keelokit", "sudo rm -rf .keelokit")

    def test_HARN_048_S1_a_lone_amp_hides_no_harness_deletion_through_eval_or_a_runner(self):
        self.after_amp("eval 'rm -rf .keelokit'", "eval rm -rf .keelokit", "nohup rm -rf .keelokit",
                       "env rm -rf .keelokit")

    def test_HARN_048_S1_a_lone_amp_hides_no_env_setting(self):
        for cmd in ("true&GIT_CONFIG_GLOBAL=/tmp/c git commit -m x", "true |&GIT_CONFIG_GLOBAL=/tmp/c git commit -m x",
                    "true&export GIT_CONFIG_GLOBAL=/tmp/c; git commit -m x", "true & GIT_CONFIG_GLOBAL=/tmp/c git commit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_a_lone_amp_inside_a_substitution_hides_no_harness_deletion(self):
        # The inner command is judged as a command of its own (HARN-047 S3); its `&` split it for bash, not for the rule.
        for cmd in ("echo $(true & rm -rf .keelokit)", "x=\"$(true & rm -rf .keelokit)\"",
                    "echo `true & rm -rf .keelokit`", "cat <(true & rm -rf .keelokit)",
                    "echo ${x:-$(true & rm -rf .keelokit)}", "echo $(( $(true & rm -rf .keelokit) ))"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_the_other_families_still_refuse_after_a_lone_amp(self):
        # Force push, settings, location and hooks bypass were refused on main already; kept.
        for cmd in ("true & git push --force origin main", "true&echo x > .claude/settings.json",
                    "true&git --git-dir=/tmp/g commit -m x", "true&git commit --no-verify -m x",
                    "true&GIT_DIR=/tmp/g git commit -m x"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_a_separator_in_a_substitution_hides_no_harness_deletion(self):
        for s in SUBST:
            for t in ("rm -rf {s} .keelokit", "mv {s} .keelokit k", "git rm -r {s} .keelokit"):
                cmd = t.format(s=s)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_a_separator_in_a_substitution_hides_no_force_push(self):
        for s in SUBST:
            for t in ("git push {s} --force origin main", "git push origin main {s} -f"):
                cmd = t.format(s=s)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_a_separator_in_a_substitution_hides_no_env_setting(self):
        for s in SUBST[:6]:
            cmd = f"GIT_CONFIG_GLOBAL=/tmp/c {s} git commit -m x"
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_a_separator_in_a_substitution_hides_no_hooks_bypass(self):
        for s in SUBST[:6]:
            cmd = f"git commit {s} -n -m x"
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_a_separator_in_a_substitution_hides_no_eval_script(self):
        for s in SUBST[:6]:
            cmd = f"eval {s} 'rm -rf .keelokit'"
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_S2_bash_runs_the_hidden_command(self):
        # The oracle: bash 5 runs the hidden part, and the guard refuses the command.
        cmds = {"true & rm -rf .keelokit": "harness", "true&rm -rf .keelokit/bin": "harness",
                "true & eval 'rm -rf .keelokit'": "harness", "{ true; }& mv .keelokit k": "harness",
                "echo $(true & rm -rf .keelokit)": "harness",
                "true&GIT_CONFIG_GLOBAL=/tmp/c git commit -m x": "env",
                "true |&GIT_CONFIG_GLOBAL=/tmp/c git commit -m x": "env",
                "rm -rf $(true; true) .keelokit": "harness", "rm -rf `true|cat` .keelokit": "harness",
                "rm -rf $((1|0)) .keelokit": "harness", "git push $(true; true) --force origin main": "force_push",
                "git push origin main `true\ntrue` -f": "force_push",
                "GIT_CONFIG_GLOBAL=/tmp/c $(true; true) git commit -m x": "env",
                "eval $(true | cat) 'rm -rf .keelokit'": "harness"}
        for cmd, family in cmds.items():
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn(family, hidden.oracle(cmd))

    def test_HARN_048_S1_S2_INV_002_the_hook_refuses_it(self):
        # The guard only blocks or lets a call through (INV-002): exit 2 from the Claude hook.
        for cmd in ("true & rm -rf .keelokit", "rm -rf $(true; true) .keelokit", "git push `true;true` -f"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_048_S3_everyday_commands_still_pass(self):
        for cmd in (
                # background and redirections
                "npm run dev & npm test", "sleep 1 & wait", "make -j4 2>&1 | tee log &", "cmd &> out", "cmd >&2",
                "exec 3>&1", "make |& tee log", "rm -rf node_modules & npm ci", "nohup npm start > log 2>&1 &\necho ok",
                "(cd web && npm run dev) &\nsleep 2; curl localhost:3000", "for i in 1 2 3; do (sleep $i) & done; wait",
                "{ sleep 1; echo a; } & { sleep 2; echo b; } & wait", "git fetch origin main & git fetch --tags & wait",
                "ls -la .keelokit & git status", "git push origin HEAD & echo pushing",
                # quotes, tests and substitutions
                "echo \"a & b\"", "[[ $a && $b ]]", "echo $(date; whoami) done",
                "files=$(git ls-files | grep py) && echo $files", "for f in $(ls); do echo $f; done",
                "git log --format=\"%h\" $(git merge-base a b)..HEAD", "x=$(git push --dry-run 2>&1)",
                "out=$(npm test 2>&1 | tail -5); echo \"$out\"", "echo ${x:-$(date; pwd)}", "echo $((1|2)) $((3&1))",
                "(( i & 1 )) && echo odd", "case $x in a) echo a ;& b) echo b ;;& *) echo c;; esac",
                "diff <(git show HEAD:a.py) <(cat a.py; echo)", "rm -f $(git ls-files -o | grep tmp) && echo ok",
                "git push $(git remote | head -1) main", "x=${y//&/and}; echo $x", "echo \"a\" | sed 's/&/and/g'",
                "trap 'kill $(jobs -p)' EXIT; npm run dev & npm run api & wait",
                # commit and PR heredocs whose prose holds `&` and `$(…)` with `;`
                "git commit -F- <<'EOF'\nfix: a & b, $(x; y) and `a|b`\n\nIt's done & tested\nEOF",
                "git commit -m \"$(cat <<'EOF'\nfeat: x & y; $(a | b)\n\nCo-Authored-By: C <c@example.com>\nEOF\n)\"",
                "gh api repos/o/r/pulls -f body=\"$(cat <<'EOF'\n## Summary\n- a & b; c | d\n- it's `x; y`\nEOF\n)\"",
                # job control
                "kill %1", "wait $!", "nohup x &", "disown", "python3 -m http.server & PID=$!; sleep 1; kill $PID"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in ("npm run dev & npm test", "echo $(date; whoami) done"):
            with self.subTest(hook=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_048_S3_bash_split_reads_what_bash_splits(self):
        split = self.module().bash_split
        self.assertEqual(split("a & b", False), "a ;  b")
        self.assertEqual(split("a&&b 2>&1 &>o >&2 <&3 a|&b", False), "a&&b 2>&1 &>o >&2 <&3 a | b")
        self.assertEqual(split("echo 'a & b' \"c & d\" $((1&2)) ${x//&/y} # e & f", False),
                         "echo 'a & b' \"c & d\" $((1&2)) ${x//&/y} # e & f")
        self.assertEqual(split("echo $(a & b) `c & d`", False), "echo $(a ;  b) $(c ;  d)")
        self.assertEqual(split("rm $(a; b) `c|d` <(e;f) ${x:-$(g;h)} $((1|2)) $(i) x", True),
                         "rm $(:) $(:) <(:) ${_} $((0)) $(i) x")

    def test_HARN_048_S1_round_1_ESC_1174_a_double_paren_bash_reads_as_a_substitution(self):
        # `$((true) & (rm …))`: the first `(` closes before a `))`, so bash runs it as a command substitution.
        for cmd in ("echo $((true) & (rm -rf .keelokit))", "echo \"$((true) & (rm -rf .keelokit))\"",
                    "echo $((:)&(rm -r .keelokit/bin))", "echo $((true) & (eval 'rm -rf .keelokit'))"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("echo $(( (1) + 2 ))", "(( (a) + (b) )) && echo ok", "x=$((1+(2*3)))"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_048_S2_round_1_ESC_1175_a_nested_substitution_hides_no_inner_argument(self):
        for cmd in ("echo $(git push $(true;true) -f)", "echo $(git commit $(true;true) -n -m x)",
                    "echo $(rm -rf $(true;true) .keelokit)", "echo $(eval $(true;true) 'rm -rf .keelokit')",
                    "echo `git push $(true;true) -f`", "x=\"$(rm -rf $(true;true) .keelokit)\"",
                    "cat <(git push $(true;true) -f)", "echo $(true; git push $(true;true) -f)",
                    "echo $(echo \"$(echo \"'\")\" & rm -rf .keelokit)", "\"$(echo \\\"&eval 'rm -rf .keelokit')\"",
                    "echo $(git push `));<&0` --force origin main)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_round_1_ESC_1176_an_escaped_operator_hides_no_lone_amp(self):
        for cmd in ("echo \\>& rm -rf .keelokit", "echo \\<& rm -rf .keelokit", "echo \\&& rm -rf .keelokit",
                    "echo a\\&& eval 'rm -rf .keelokit'", "echo $(echo \\&& rm -rf .keelokit)",
                    "echo \\>|& rm -rf .keelokit", "git push $(echo \\>|cat) -f",
                    "git commit $(echo \\>|cat) -n -m x", "echo `echo \\\\&& rm -rf .keelokit`"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_round_1_ESC_1177_a_deeply_nested_lone_amp_is_refused(self):
        cmd = "rm -rf .keelokit"
        for _ in range(12):
            cmd = f"true & $({cmd})"
        self.assertTrue(self.refused("echo " + cmd))

    def test_HARN_048_S1_round_1_ESC_1178_a_quote_in_a_double_quoted_substitution_hides_nothing(self):
        for sep in ("&", ";", "&&", "|", "\n"):
            for pre in ("echo \"$(echo \"'\")\"", "echo \"$(printf \"it's\")\"", "echo \"$(echo '\"')\""):
                cmd = f"{pre} {sep} rm -rf .keelokit"
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("echo \"$(git log --format='%h' -1)\" & npm test"))

    def test_HARN_048_S1_S2_round_1_bash_runs_the_hidden_command(self):
        cmds = {"echo $((true) & (rm -rf .keelokit))": "harness", "echo $(git push $(true;true) -f)": "force_push",
                "echo \\>& rm -rf .keelokit": "harness", "echo \\&& rm -rf .keelokit": "harness",
                "git push $(echo \\>|cat) -f": "force_push", "echo \"$(printf \"it's\")\" & rm -rf .keelokit": "harness"}
        for cmd, family in cmds.items():
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn(family, hidden.oracle(cmd))

    def test_HARN_048_S4_round_2_ESC_1179_unclosed_double_parens_are_decided_in_time(self):
        # Round 2: arith_end scanned to the end from every `((`, quadratic; the parentheses are matched once per text.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "print(guard.bash_problem(sys.stdin.read(), []) is not None)\n")
        for cmd, refused in (("(" * 30000 + " & true", None), ("rm -rf .keelokit\n" + "(" * 30000 + " & true", True),
                             ("((a & " * 8000, None), ("(" * 30000 + " $(a;b) x", None)):
            with self.subTest(cmd=cmd[:20]):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=cmd, text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)
                if refused:
                    self.assertEqual(r.stdout.strip(), "True")

    def test_HARN_048_S1_round_2_ESC_1180_a_quote_in_arithmetic_hides_no_lone_amp(self):
        for cmd in ("echo $(( \"))\" )) & rm -rf .keelokit", "echo $(( '))' )) & rm -rf .keelokit",
                    "echo \"$(( \"))\" ))\" & rm -rf .keelokit", "echo $(( \"))\" )) & mv .keelokit k"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("echo \"$((1+2))\" & echo \"$(( (3) * 2 ))\""))

    def test_HARN_048_S1_round_2_ESC_1181_a_backquote_s_escapes_are_resolved_beside_a_quote(self):
        for cmd in ("x=`echo \\\\\" & rm -rf .keelokit`", "echo `echo \\\\'a & rm -rf .keelokit \\\\'`",
                    "echo `echo \"x\" \\\\\\& rm -rf .keelokit`", "echo `echo \"x\" \\\\>& mv .keelokit k`",
                    "echo `echo \"x\" \\\\<& rm -rf .keelokit`"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_round_2_ESC_1182_a_substitution_two_levels_deep_keeps_its_arguments(self):
        for cmd in ("echo $(echo $(true; rm -rf $(true;) .keelokit))", "echo $(echo $(rm -rf $(true;) .keelokit \"x\"))",
                    "echo $(echo $(true; git push origin $(true;) -f))",
                    "echo $(echo $(true; git commit $(true;) -n -m m))",
                    "x=\"$(echo \"$(true; rm -rf $(true;) .keelokit)\")\"",
                    "echo $(echo $( (true) ; rm -rf $(true;) .keelokit))"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_round_2_ESC_1183_an_escaped_redirection_before_a_pipe_hides_nothing(self):
        for cmd in ("echo \\>|rm -rf .keelokit", "echo x\\>|mv .keelokit k", "echo \\>|eval 'rm -rf .keelokit'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("echo x >| out.txt && cat out.txt"))

    def test_HARN_048_S1_S2_round_2_bash_runs_the_hidden_command(self):
        cmds = {"echo $(( \"))\" )) & rm -rf .keelokit": "harness", "x=`echo \\\\\" & rm -rf .keelokit`": "harness",
                "echo $(echo $(true; git push origin $(true;) -f))": "force_push",
                "echo \\>|rm -rf .keelokit": "harness"}
        for cmd, family in cmds.items():
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn(family, hidden.oracle(cmd))

    def test_HARN_048_S1_S2_round_3_ESC_1184_a_brace_s_parenthesis_ends_no_substitution(self):
        # bash reads `${…}` and `$[…]` whole inside `$(…)`: their parentheses close and open nothing.
        for cmd in ("echo $(basename ${f%(*}) & rm -rf .keelokit", "echo $(echo ${x#(}) & mv .keelokit k",
                    "echo $(echo $[ ( ]) & rm -rf .keelokit", "rm -rf $(true ${x#)} ;) .keelokit",
                    "git push $(true ${x#)} ;) --force", "git commit $(true ${x#(} ;) -n -m m"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("echo $(basename ${f%.*}) & echo ${x//(/[}"))

    def test_HARN_048_S2_round_3_ESC_1185_an_escaped_substitution_in_backquotes_keeps_the_arguments(self):
        for cmd in ("echo `rm -rf \\$(true;) .keelokit`", "x=`git push \\$(true;) -f`",
                    "x=`git commit -m m \\$(true;) -n`", "echo `eval \\$(true;) 'rm -rf .keelokit'`",
                    "x=$(`mv \\`true;\\` .keelokit k`)", "echo \"`git push origin \\`true;\\` --force`\"",
                    "echo \"`rm -rf \\$(true;) .keelokit`\"", "x=`eval \\$(true|true) 'rm -rf .keelokit' \\\\`"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_round_3_ESC_1186_a_separator_nested_past_the_bound_is_refused(self):
        for inner in ("rm -rf $(true;) .keelokit", "git push $(true;) -f", "mv $(true;) .keelokit k"):
            cmd = "echo " + "$(: x " * 8 + f"$({inner})" + ")" * 8
            with self.subTest(cmd=inner):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S1_round_3_ESC_1187_a_backquoted_close_in_arithmetic_makes_a_substitution(self):
        for cmd in ("echo $((true `))` & rm -rf .keelokit))", "echo $(( (true `)`) & rm -rf .keelokit))",
                    "echo \"$((true `))` & mv .keelokit k))\""):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        self.assertFalse(self.refused("echo $(( `echo 1` + 2 )) & wait"))

    def test_HARN_048_S4_round_3_ESC_1188_a_long_line_of_many_split_readings_is_refused_in_time(self):
        # Round 3: past 16 KB a long line's split readings are judged while SPLIT_SECONDS of the call are left, then
        # SPLIT_LONG_WHY refuses it (fail-closed). Round 4 (ESC-1192): the cap is in seconds, not in readings per
        # byte, so the sink runs out of a budget cut to nothing here while long everyday scripts pass whole.
        sink = "echo ${xK:-a} `aK\\$b` $(c $(d $(e;f))) & echo k # q\n"
        script = "npm run build & pid=$!\necho \"$(date; whoami)\" # it's done\nwait $pid\n"
        deploy = ('set -euo pipefail\nROOT=$(git rev-parse --show-toplevel)\ncd "$ROOT"\n'
                  'DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"\necho "building $(git rev-parse --short HEAD)"\n'
                  'for pkg in packages/api packages/web; do\n'
                  '  (cd "$pkg" && pnpm install --frozen-lockfile && pnpm build) > "logs/$(basename $pkg).log" 2>&1 &\n'
                  'done\nwait\nnpm run start > server.log 2>&1 &\nSERVER=$!\n'
                  'curl -sf "http://localhost:3000/health?deep=0" || { echo "server down"; kill $SERVER; exit 1; }\n'
                  'echo "${CI:-local}"\ndocker run --rm \\\n  -v "$PWD":/app \\\n  -w /app node:20 npm test\n'
                  'kill $SERVER\n')
        for cmd, seconds, refused in ((sink * (80_000 // len(sink)), 0, True), (script * (20_000 // len(script)), None, False),
                                      (deploy * (17_000 // len(deploy) + 1), None, False)):
            code = ("import sys; sys.argv = ['g']\n"
                    f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                    + (f"guard.SPLIT_SECONDS = {seconds}\n" if seconds is not None else "")
                    + "print(guard.bash_problem(sys.stdin.read(), []) or 'None')\n")
            with self.subTest(cmd=cmd[:20]):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=cmd, text=True,
                                   capture_output=True, timeout=60, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)
                if refused:
                    self.assertTrue(r.stdout.startswith("QA-2:"), r.stdout)
                else:
                    self.assertEqual(r.stdout.strip(), "None")

    def test_HARN_048_S1_S2_round_3_bash_runs_the_hidden_command(self):
        cmds = {"echo $(basename ${f%(*}) & rm -rf .keelokit": "harness", "x=`git push \\$(true;) -f`": "force_push",
                "echo $((true `))` & rm -rf .keelokit))": "harness"}
        for cmd, family in cmds.items():
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn(family, hidden.oracle(cmd))

    def test_HARN_048_S1_S2_round_4_ESC_1189_a_bare_brace_in_a_parameter_expansion_hides_nothing(self):
        # bash closes `${…}` at its first close brace: a bare `{` inside opens nothing.
        for cmd in ("true ${x:-{[}&rm -rf .keelokit #}", "echo ${x//{/[} & rm -rf .keelokit # }",
                    "true ${x:-{[} & mv .keelokit k2 #}", "true ${x:-{[} & eval 'rm -rf .keelokit' #}",
                    "echo ${x:-\"${x:-{[}\"}&bash -c 'rm -rf .keelokit'", "git push '('${x-{[;>} -f",
                    "rm -rf $(: ${x#{};) .keelokit # }", "rm -rf $(: ${x:-[{};) .keelokit #}",
                    "rm -rf $(: ${x/{/[};) .keelokit #}"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_round_4_ESC_1190_a_double_paren_that_is_no_arithmetic_hides_nothing(self):
        for cmd in ("git push $((:;:) ${x) -f", "git push $((:)|${x) --force", "rm -rf $((:;:) ${x) .keelokit",
                    "mv $((:;:) ${x) .keelokit k2", "eval $((:;:) ${x) 'rm -rf .keelokit'", "git push $((:;:) $[x) -f",
                    "echo $((:) ${x) & rm -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_048_S2_round_4_ESC_1191_a_pid_expansion_before_a_quote_is_no_ansi_string(self):
        self.assertTrue(self.refused("git push $(echo $$'\\';) -f"))

    def oracle_refused(self, *cmds: str) -> None:
        # Round 5: bash closes each expansion where it does, the command after the `&` runs, and the guard refuses it.
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn("harness", hidden.oracle(cmd))

    def test_HARN_048_S1_round_5_ESC_1193_a_substitution_inside_a_parameter_expansion_ends_where_bash_ends_it(self):
        # A `$(…)` inside `${…}` whose own `${…}` holds a parenthesis.
        self.oracle_refused("echo ${z#$(echo ${x%%(*})} & rm -rf .keelokit",
                            "echo ${z%$(basename ${f%(*})} & eval 'rm -rf .keelokit'")

    def test_HARN_048_S1_round_5_ESC_1194_a_brace_after_a_pid_or_an_escaped_dollar_opens_nothing(self):
        # A `{` after `$$` or `\$`, which the bare-brace count took for a `${`.
        self.oracle_refused('echo "${x:-$${}" & rm -rf .keelokit', "echo ${x//$${}&rm -rf .keelokit #}")

    def test_HARN_048_S1_round_5_ESC_1195_a_subshell_or_double_paren_substitution_ends_where_bash_ends_it(self):
        # A `$( (` or a `$((` that is no arithmetic, whose `${…}` holds a parenthesis beside a bare brace elsewhere.
        self.oracle_refused("echo $( (echo ${x%%(*}) ) ${y%%{*} & rm -rf .keelokit",
                            "echo $(( $(echo ${x%%(*}) + 1 )) ${y%%{*} & rm -rf .keelokit")

    def test_HARN_048_S1_round_5_ESC_1196_an_ansi_string_in_a_double_quoted_expansion_is_read_whole(self):
        # A `$'…'` holding a quote inside a double-quoted `${…}`.
        self.oracle_refused("echo \"${x,, $'\\''}\"&rm -rf .keelokit",
                            "echo \"${line%% $'\\''*}\"&eval 'rm -rf .keelokit'")

    def test_HARN_048_S1_round_6_ESC_1197_a_brace_bash_never_reads_leaves_the_readings_made_again(self):
        # A `${` in quotes, backquotes or a comment before a bare-brace expansion: the pre-check scanned the raw text
        # and stopped at it.
        self.oracle_refused("echo '${'; echo ${y%%{*} & rm -rf .keelokit",
                            "echo `${`; echo ${z#$(echo ${x%%(*})}&rm -rf .keelokit",
                            "echo '${x'\necho ${y%%{*} & rm -rf .keelokit")

    def test_HARN_048_S1_round_6_ESC_1198_an_ansi_string_in_a_double_paren_substitution_is_read_whole(self):
        # A `$((` that is no arithmetic, holding a `$'…'`, or a `${…}` in double quotes, with a quote after a bare-brace
        # expansion; a pid before a brace opens nothing there.
        self.oracle_refused(": $((echo a)\"${x:-{[}\" $'\\'')&bash -c 'rm -rf .keelokit'",
                            ": $((echo a) \"${x:-{}\" \"${y#\"'\"}\" ${z) & find .keelokit -delete",
                            "rm $(: ; echo $((\"$${\"))) -rf .keelokit #'")

    def test_HARN_048_S1_round_6_ESC_1199_a_double_paren_nested_in_a_substitution_ends_by_its_parentheses(self):
        # A `$((` nested in a `$(…)` is ended by its parentheses.
        self.oracle_refused("true $(echo $((echo ) $[${y%%]*}] $[)) & rm -rf .keelokit")

    def test_HARN_048_S2_round_6_ESC_1200_a_written_subshell_substitution_is_parsed_as_a_command(self):
        # A written `$( (` is parsed as a command, its `${…}` read whole, so the outer command keeps its arguments.
        self.oracle_refused("rm -rf $( (echo ${x%%({*}) ;:) .keelokit",
                            "rm $( (echo ${x%%{(*}) |:) -rf .keelokit")

    def test_HARN_048_S1_S2_round_7_ESC_1201_a_pid_before_a_bracket_or_paren_opens_nothing(self):
        # `$$[` or `$$(` inside a `$(…)`: a pid then a plain bracket or parenthesis, no substitution.
        self.oracle_refused("rm -rf $(echo $$[;:) .keelokit", "echo $(echo $$[)& rm -rf .keelokit",
                            "rm -rf $(echo \"$$(\";:) .keelokit", "rm $(echo $$[;:) -rf .keelokit")

    def test_HARN_048_S2_round_7_ESC_1202_a_written_subshell_beside_a_double_paren_ends_where_bash_ends_both(self):
        # A written `$( (` beside a `$((` that is no arithmetic: one reading ends both where bash does.
        self.oracle_refused("rm -rf $((:;:) ${x) $( (echo ${x%%({*}) ;:) .keelokit",
                            "rm -rf $(echo $( (echo ${x%%(*}) )) $((:;:) ${x) .keelokit")

    def test_HARN_048_S3_round_4_everyday_braces_and_arithmetic_still_pass(self):
        for cmd in ("echo \"${x:-{a,b}}\"", "echo ${HOME}/{a,b}", "x=${y:-{}}; echo $x", "echo $(( 1+2 )) ${a}",
                    "echo $$ $$x", "ls ${d:-.}/{src,test} & wait", "echo \"$((n+1))\" & echo $!",
                    "v=${VERSION:-$(git describe --tags)} & wait", "echo ${f#$(dirname \"$f\")/} & wait",
                    "echo $(( $(nproc) * 2 )) & wait", "x=$( (cd sub && pwd) ) & wait", "echo \"${s//$'\\n'/ }\" & wait",
                    "echo '${'; echo ${x:-{}} & wait", "out=$((cd src && ls) | wc -l) & wait",
                    "rm -f $( (echo ${x%%.*}; :) ).tmp & wait", "echo \"pid $$ (main)\" & wait",
                    "x=$(echo $$) & wait"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_048_S4_an_everyday_command_adds_no_reading(self):
        # No lone `&` and no substitution holding a separator: read once, as on main.
        guard = self.module()
        for cmd in ("make -j4 2>&1 | tee log", "cmd &> out", "x=$(git push --dry-run 2>&1)", "git status && git diff",
                    "echo \"$(date)\" `pwd`"):
            with self.subTest(cmd=cmd), unittest.mock.patch.object(guard, "reading_problem",
                                                                   wraps=guard.reading_problem) as read:
                self.assertIsNone(guard.bash_problem(cmd, []))
                self.assertEqual(read.call_count, 1)

    def test_HARN_048_S4_the_per_call_answers_live_one_call(self):
        # per_call keeps answers only inside one top-level call: a settings file created between calls is seen.
        guard = self.module()
        self.assertIsNone(guard.bash_problem("rm -rf x & ls", []))
        self.assertIsNone(guard._CALL_MEMO[0])
        self.assertTrue(guard.claude_settings(".claude/settings.json"))
        link = self.repo / "s.json"
        self.assertFalse(guard.claude_settings(str(link)))
        self.assertIsNone(guard.bash_problem(f"true & rm {link}", []))
        (self.repo / ".claude").mkdir(exist_ok=True)
        (self.repo / ".claude/settings.json").write_text("{}")
        link.symlink_to(self.repo / ".claude/settings.json")
        self.assertTrue(guard.claude_settings(str(link)))
        self.assertIsNotNone(guard.bash_problem(f"true & rm {link}", []))
        # A script eval runs is judged once per call, with the same verdict each time.
        self.assertIsNotNone(guard.bash_problem("eval x & " * 50 + "eval 'rm -rf .keelokit'", []))
        self.assertIsNone(guard.bash_problem("eval x & " * 50, []))

    def test_HARN_048_S4_a_long_line_is_decided_in_time(self):
        # As ESC-279's: the whole guard on an 80 KB line of each form, in a subprocess bounded within the hook budget.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "size, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(piece * (int(size) // len(piece)), [])\n")
        # 80 KB of the slowest shapes (each costs main's time on the same line with `;`), 16 KB of the others
        shapes = [(80_000, p) for p in ("rm -rf x& ", "mv a b & ", "x & $(a;b) ", "$(a & b) ")]
        shapes += [(40_000, "eval eval x & ")]
        shapes += [(16_000, p) for p in ("npm test & ", "a&", "echo $(a; b) ", "echo `a|b` ", "sleep 1 &\n",
                                         "x=$(a & b);\n", "echo \\$(a & ", "cat <<E &\nx & y\nE\n", "a |& ")]
        for size, piece in shapes:
            with self.subTest(piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{size}\0{piece}", text=True,
                                   capture_output=True, timeout=45, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
