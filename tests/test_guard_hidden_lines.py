"""HARN-047: the harness and push rules see every line bash runs.
Run: python3 -m unittest discover -s tests"""
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

import test_guard as guard_tests  # a module, not its TestCase classes, so they don't run twice here

BASH = shutil.which("bash")

# One command per rule family: keelokit harness deletion, force push, a settings write, HARN-032's env rule and
# HARN-041's location rule.
FAMILIES = {
    "harness": ["rm -rf .keelokit", "rm -rf .keelokit/bin"],
    "force_push": ["git push --force origin main", "git push -f origin main"],
    "settings": ["echo x > .claude/settings.json", "printf '{}' > .claude/settings.json"],
    "env": ["GIT_CONFIG_GLOBAL=/tmp/c git commit -m x", "export GIT_CONFIG_GLOBAL=/tmp/c; git commit -m x"],
    "location": ["git --git-dir=/tmp/g commit -m x", "GIT_DIR=/tmp/g git commit -m x"],
}
# An array literal bash rejects (an unquoted `(`, `;`, `&`, `|`, `<` or `>` in it): bash drops the rest of that line,
# the quote after it included, and runs the next lines; the quote stayed open for the guard up to the closing one.
ARRAYS = ["a=(x ( 'y\n{c}\n'", "a=(x ; \"y\n{c}\n\"", "declare -a a=(x | 'y\n{c}\n'", "a=(\n x > 'y\n{c}\n'",
          "echo pre; a+=(x & 'y\n{c}\n'", "local a=(x < 'y\n{c}\n'", "a[1]=(x ( 'y\n{c}\n'",
          "x=$(a=(x ( 'y\n{c}\n)'", "cat <<E; a=(x ( 'y\nE\n{c}\n'", "a=(x ( 'y \\\n{c}\n'",
          "a=(x ( 'y\n# it's\n{c}\n'", "if true; then a=(x ( 'y\n{c}\nfi'", "a=(\"$(echo ')')\" ( 'y\n{c}\n'"]


def oracle(cmd: str) -> list[str]:
    """bash runs the command in a throwaway repo with git as a logging stub (a function bash imports, in the shells it
    starts too): what it damaged or ran (harness, settings, force, env, location)."""
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["mkdir", "-p", f"{d}/.keelokit/bin", f"{d}/.claude"], check=True)
        with open(f"{d}/.claude/settings.json", "w") as f:
            f.write("{}")
        stub = (f"() {{ printf '%s\\t%s\\n' \"$*\" \"${{GIT_DIR-}}${{GIT_CONFIG_GLOBAL-}}${{GIT_INDEX_FILE-}}\" "
                f">> {d}/log; }}")
        subprocess.run([BASH, "-c", cmd], cwd=d, capture_output=True, stdin=subprocess.DEVNULL,
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "BASH_FUNC_git%%": stub}, timeout=10)
        hits = []
        try:
            with open(f"{d}/log") as f:
                rows = [line.split("\t") for line in f.read().splitlines()]
        except FileNotFoundError:
            rows = []
        try:
            with open(f"{d}/.claude/settings.json") as f:
                settings = f.read()
        except OSError:
            settings = ""
        if not (subprocess.run(["test", "-d", f"{d}/.keelokit/bin"]).returncode == 0):
            hits.append("harness")
        if settings != "{}":
            hits.append("settings")
        if any(args.startswith("push") and (" -f" in args or "--force" in args) for args, _ in rows):
            hits.append("force_push")
        if any(args.startswith("commit") and env for args, env in rows):
            hits.append("env")
        if any("--git-dir" in args for args, _ in rows):
            hits.append("location")
        return hits


class HiddenLinesTest(unittest.TestCase):
    """HARN-047: an array literal bash rejects, a document's quote or a substitution hides no command from the rules."""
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
            for wrap in ARRAYS:
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_047_S1_an_array_error_hides_no_harness_deletion(self):
        self.family("harness")

    def test_HARN_047_S1_an_array_error_hides_no_force_push(self):
        self.family("force_push")

    def test_HARN_047_S1_an_array_error_hides_no_settings_write(self):
        self.family("settings")

    def test_HARN_047_S1_an_array_error_hides_no_env_setting(self):
        self.family("env")

    def test_HARN_047_S1_an_array_error_hides_no_location_command(self):
        self.family("location")

    def test_HARN_047_S1_the_reading_drops_the_line_as_bash_does(self):
        readings = self.module().array_error_readings
        for cmd, want in (("a=(x ( 'y\nls\n'", ("\nls\n'",)),
                          ("echo pre; a=(x ; 'y\nls", ("echo pre; \nls", "\nls")),
                          ("a=(\n x | 'y\nls", ("\nls",)),
                          ("x=$(a=(x ( 'y\nls\n)", ("x=\nls\n)", "\nls\n)")),
                          ("a=(x\ny ( 'z\nls", ("\nls",)),
                          ("arr=(a b \"c d\")\nls", ()), ("f=($(git ls-files))", ()), ("a=( # it's (\n)\nls", ()),
                          ("echo 'a=(x ( '\nls", ()), ("cat <<'E'\na=(x ( 'y\nE\nls", ()),  # quoted, a document
                          ("a=(x ) y 'z\nls", ())):  # bash: the quote runs to the end, nothing runs
            with self.subTest(cmd=cmd):
                self.assertEqual(readings(cmd), want)

    @unittest.skipUnless(BASH, "needs bash")
    def test_HARN_047_S1_S2_S3_bash_runs_the_hidden_command(self):
        # The oracle: each command's hidden part runs in bash 5, and the guard refuses the command.
        cmds = {"a=(x ( 'y\nrm -rf .keelokit\n'": "harness", "a=(x ; 'y\ngit push -f origin main\n'": "force_push",
                "declare -a a=(x | 'y\necho x > .claude/settings.json\n'": "settings",
                "a=(x ( 'y\nGIT_CONFIG_GLOBAL=/tmp/c git commit -m x\n'": "env",
                "a=(x ( 'y\ngit --git-dir=/tmp/g commit -m x\n'": "location",
                "cat <<E\nit's\nE\nrm -rf .keelokit": "harness", "echo $(rm -rf .keelokit)": "harness",
                "x=\"$(git push --force origin main)\"": "force_push", "echo \"`git push -f`\"": "force_push",
                "cat <(rm -rf .keelokit)": "harness", "echo \"$(echo \"$(rm -rf .keelokit)\")\"": "harness",
                "echo \"$(echo x > .claude/settings.json)\"": "settings"}
        for cmd, family in cmds.items():
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
                self.assertIn(family, oracle(cmd))

    def test_HARN_047_S1_INV_002_the_hook_refuses_it(self):
        # The guard only blocks or lets a call through (INV-002): exit 2 from the Claude hook.
        for cmd in ("a=(x ( 'y\nrm -rf .keelokit\n'", "cat <<E\nit's\nE\nrm -rf .keelokit",
                    "x=\"$(git push --force origin main)\""):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash(cmd), 2)

    def test_HARN_047_S2_a_document_s_quote_hides_no_harness_deletion(self):
        docs = ["cat <<E\nit's\nE\n{c}", "cat <<'E' > f\ndon't\nE\n{c}", "cat <<-E\n\t\"x\n\tE\n{c}",
                "cat <<E | wc -l\nit's\nE\n{c}", "x=$(cat <<'E'\nit's\nE\n)\n{c}", "cat <<A <<B\n'\nA\n\"\nB\n{c}"]
        for c in ("rm -rf .keelokit", "rm -rf .keelokit/bin", "git rm -r .keelokit", "mv .keelokit /tmp/k"):
            for doc in docs:
                cmd = doc.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_047_S3_a_substitution_s_command_is_judged(self):
        inner = ["rm -rf .keelokit", "git push --force origin main", "git push -f", "echo x > .claude/settings.json",
                 "rm .claude/settings.json", "git commit --no-verify -m x"]
        forms = ["echo $({c})", "echo `{c}`", "x=$({c})", "x=\"$({c})\"", "echo \"$({c})\"", "echo \"`{c}`\"",
                 "echo \"$(echo \"$({c})\")\"", "echo $(echo $({c}))", "cat <({c})", "tee >({c}) < /dev/null",
                 "f \"a $({c}) b\"", "if [ -n \"$({c})\" ]; then :; fi", "x=$(true; {c})"]
        for c in inner:
            for form in forms:
                cmd = form.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_047_S3_the_inner_commands_are_bash_s(self):
        inner = self.module().substitution_commands
        for cmd, want in (("echo $(a) `b` \"$(c \"$(d)\")\"", ["a", "b", 'c "$(d)"', "d"]),
                          ("cat <(a) >(b) '$(c)' $'$(d)' $((1 + 2)) # $(e)", ["a", "b"]),
                          ("echo \"`a \\`b\\``\"", ["a `b`", "b"]), ("echo '$(x)' \\$(y)", [])):
            with self.subTest(cmd=cmd):
                self.assertEqual(inner(cmd), want)

    def test_HARN_047_S1_round_1_ESC_1149_a_subscript_is_read_with_its_quotes(self):
        # Round 1: a `)` inside a subscript, in the literal or in the assignment word, closes nothing to bash.
        for c in ("rm -rf .keelokit", "git push -f origin main", "GIT_CONFIG_GLOBAL=/tmp/x git commit -m m"):
            for wrap in ("a=([)]=x ( 'y)\n{c}\necho '\n", "a=(x [)]=y ( 'z)\n{c}\necho '\n",
                         "a[\"]\"]=(x ( 'y)\n{c}\necho '\n", "a[']']=(x ( 'y)\n{c}\necho '\n",
                         "a[\\]]=(x ( 'y)\n{c}\necho '\n", "a[$(echo ])]=(x ( 'y)\n{c}\necho '\n",
                         "declare a[']']+=(x ( 'y)\n{c}\necho '\n",
                         "a=(x \"$(cat <<E\nit's\nE\n)\" ( 'y)\n{c}\necho '\n"):  # a document in the literal
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))

    def test_HARN_047_S2_round_1_ESC_1150_a_document_ends_where_bash_ends_it(self):
        # Round 1: a body line that only starts with the delimiter is the body's; a `$` delimiter is literal.
        for cmd in ("cat <<EOF > notes.txt\nEOFs are fine, it's ok\nEOF\nrm -rf .keelokit\n",
                    "cat <<E\nEvery line, it's\nE\nrm -rf .keelokit", "cat <<E\nE)'\nE\nrm -rf .keelokit\n",
                    "cat <<EOF\nEOFs it's\nEOF\necho $(rm -rf .keelokit)", "cat <<$x\nit's\n$x\nrm -rf .keelokit\n",
                    "cat <<\"$x\"\nit's\n$x\nrm -rf .keelokit\n", "cat <<${x}\nit's\n${x}\nrm -rf .keelokit\n",
                    "x=$(cat <<EOF\nhi\nEOF)\necho $(rm -rf .keelokit)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S3_round_1_ESC_1151_arithmetic_and_runners_inside_a_substitution(self):
        # Round 1: a substitution inside arithmetic runs, and so does a script a shell or eval runs inside one.
        for cmd in ("echo $(( $(rm -rf .keelokit) ))", "echo $[ $(rm -rf .keelokit) ]",
                    "[[ $(( $(rm -rf .keelokit) )) -eq 0 ]]", "echo \"$(( $(git push -f origin main) ))\"",
                    "echo \"$(( $(echo x > .claude/settings.json) ))\"", "echo $(( 1 + $(echo $(rm -rf .keelokit)) ))",
                    "echo $(eval rm -rf .keelokit)", "echo $(bash -c 'rm -rf .keelokit')"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_ESC_1153_a_group_subshell_or_reserved_word_hides_no_harness_deletion(self):
        # Round 1's breaker, main's own class: the harness rule read the group's or reserved word's first word only.
        for c in ("rm -rf .keelokit", "rm -rf .keelokit/bin", "git rm -r .keelokit", "mv .keelokit /tmp/k"):
            for wrap in ("{{ {c}; }}", "({c})", "( {c} )", "if true; then {c}; fi", "for i in 1; do {c}; done",
                         "while true; do {c}; break; done", "! {c}", "f() {{ {c}; }}; f", "function f {{ {c}; }}; f",
                         "echo $({{ {c}; }})", "if true; then :; else {c}; fi", "time {c}"):
                cmd = wrap.format(c=c)
                with self.subTest(cmd=cmd):
                    self.assertTrue(self.refused(cmd))
        for cmd in ("{ rm -f tmp; }", "(cd sub && rm -rf build)", "f() { rm -rf dist; }; f", "if (rm -f x); then :; fi",
                    "if true; then git mv a b; fi", "( mv .keelokit/state.toml.bak /tmp/x )"):
            with self.subTest(everyday=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S4_an_unclosed_substitution_bash_never_reads_passes(self):
        # The coordinator's check: an unclosed `$(` in single quotes, a quoted heredoc's body or an escape is no
        # substitution, so the nesting budget never refuses it, on a short or an 80 KB line.
        for cmd in ("sed 's/$(/x/' f", "grep -E '\\$\\(' f", "grep -E \"\\$\\(\" f", "echo 'a $( b'",
                    "git commit -F- <<'EOF'\nfix: an unclosed $( in the parser\n$( $( $(\nEOF",
                    "gh pr create --title t --body \"$(cat <<'EOF'\n```bash\nx=$(\n$( $(\n```\nEOF\n)\"",
                    "cat <<'EOF' > doc.md\nUse `$(` to open; `$($(` nests\nEOF\nls", "printf '%s\\n' '$($($('",
                    "perl -pe 's/\\$\\((\\w+)\\)/$1/g' f", "awk '{print $(NF)}' f", "echo \\$\\( literal",
                    "git log --grep='$(' --oneline", "cat <<EOF\nescaped \\$( here\nEOF",
                    "git commit -F- <<'EOF'\n" + "$( " * 20_000 + "\nEOF", "sed 's/" + "$(" * 20_000 + "/x/' f",
                    "echo '" + "$( " * 20_000 + "'"):
            with self.subTest(cmd=cmd[:80]):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S4_round_1_ESC_1152_a_message_line_starting_with_the_delimiter_passes(self):
        # Round 1: the substitution rule read such a message's backquoted prose as commands.
        for cmd in ("git commit -F- <<'EOF'\nEOF parsing now refuses `rm -rf .keelokit`\nEOF",
                    "gh pr create --title t --body \"$(cat <<'EOF'\nEOF fix: no more `> .claude/settings.json`\nEOF\n)\"",
                    "git commit -m \"$(cat <<'EOF'\nEOF: no `git push --force`\nEOF\n)\"",
                    "git notes add -F- <<'MSG'\nMSG: `rm -rf .keelokit` refused\nMSG",
                    "{ rm -f tmp; }", "(cd sub && rm -rf build)", "f() { rm -rf dist; }; f", "if (rm -f x); then :; fi"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S1_round_2_ESC_1154_a_literal_in_quotes_arithmetic_or_a_nested_literal(self):
        # Round 2: a literal right after `"$(`, inside arithmetic or `${…}`, or inside another literal's substitution.
        for cmd in ("echo \"$(echo \"$(a=(x ( 'y)\")\"\nrm -rf .keelokit\n'", "echo \"$(a=(x ( 'y\nrm -rf .keelokit\n'",
                    "echo $(( $(a=(x ( 'y) ))\nrm -rf .keelokit\n'", "echo $[ $(a=(x ( 'y) ]\nrm -rf .keelokit\n'",
                    "echo ${x[$(a=(x ( 'y)]}\nrm -rf .keelokit\n'", "echo $((1+$(a=(x ( 'y)))\nrm -rf .keelokit\n'",
                    "echo ${x:-$(a=(x ( 'y\nrm -rf .keelokit\n'", "a=(x $(b=(y ( 'z\nrm -rf .keelokit\n'",
                    "a=(x <(b=(y ( 'z\nrm -rf .keelokit\n'", "echo \"$(a=(x ( 'y\ngit push -f origin main\n'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S2_round_2_ESC_1155_a_heredoc_started_in_a_closed_substitution(self):
        # Round 2: `$(cat <<EOF)`: bash reads the body from the next lines, then runs the rest.
        for cmd in ("x=$(cat <<EOF)\nit's\nEOF\nrm -rf .keelokit", "x=$(cat <<'EOF')\nit's\nEOF\nrm -rf .keelokit",
                    "diff <(cat <<EOF) f\nit's\nEOF\nrm -rf .keelokit", "echo \"$(cat <<EOF)\"\nit's\nEOF\nrm -rf .keelokit",
                    "x=$(cat << \"$x\"\nit's\n$x)\nrm -rf .keelokit", "x=$(cat << ''\nit's\n)\n(rm -rf .keelokit)\n\""):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S3_round_2_ESC_1156_a_subshell_in_arithmetic_s_place_and_a_runner_s_escapes(self):
        for cmd in ("echo $((rm -rf .keelokit) )", "x=$((rm -rf .keelokit); true)", "echo $(rm -rf .keelokit&)",
                    "echo $(rm -rf .keelokit>/dev/null)", "echo `rm -rf .keelokit&`", "cat <(rm -rf .keelokit&)",
                    "bash -lc \"echo \\$(rm -rf .keelokit)\"", "bash -xc \"echo \\$(rm -rf .keelokit)\""):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_2_ESC_1157_case_arms_heads_and_glued_operators(self):
        for cmd in ("case x in x) rm -rf .keelokit;; esac", "case x in (x) rm -rf .keelokit;; esac",
                    "case x in *) rm -rf .keelokit;; esac", "case x in a|x) rm -rf .keelokit;; esac",
                    "true |& rm -rf .keelokit", "time -p rm -rf .keelokit", "exec rm -rf .keelokit", "!(rm -rf .keelokit)",
                    "f () { rm -rf .keelokit; }; f", "f(){ rm -rf .keelokit;};f", "(find .keelokit -delete)",
                    "coproc x { rm -rf .keelokit; }", "rm -rf .keelokit&", "rm -rf .keelokit>/dev/null",
                    "rm -rf .keelokit</dev/null", "rm -rf .keelokit>&2", "(rm -rf .keelokit&)",
                    "if :; then rm -rf .keelokit& fi"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S4_round_2_ESC_1158_a_spaced_close_or_a_comment_is_no_target(self):
        # Round 2: round 1's glued-close reading took a lone `)` for a target (an empty word), and read past a comment.
        for cmd in ("( rm -rf .cache )", "( rmdir build )", "(cd build && rm -rf out )", "( rm -rf \"$tmp\" )",
                    "rm -f a )", "( mv .keelokit/notes.md /tmp/ )", "! rm -f x # rm -rf .keelokit is bad",
                    "cat <<'EOF' > f.txt\nLeo's file\nEOF\ngit status # rm -rf .keelokit",
                    "git commit -F - <<'END'\nfix: x\n\nEND) is not the end\n'\nDon't `rm -rf .keelokit` here.\n\"\nEND",
                    "gh pr create --title t --body \"$(cat <<'END'\na=(x ( y) in docs\nEND handling: it's fine\n"
                    "Don't `rm -rf .keelokit` here.\nEND\n)\"", "echo $((1+2)) ${x:-a} $[3]", "n=$(( $(wc -l < f) + 1 ))"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S1_round_3_ESC_1159_an_escaped_operator_or_the_pid_in_a_literal(self):
        # Round 3: inside a substitution bash rejects an escaped operator in a literal; `$$(` is the pid and a `(`.
        for cmd in ("x=$(a=(x\\; '\nrm -rf .keelokit", "echo \"$(a=(x\\| '\nrm -rf .keelokit",
                    "cat <(a=(x\\& '\nrm -rf .keelokit", "a=($$( '\nrm -rf .keelokit", "a=($${ ; '\nrm -rf .keelokit",
                    "a=(x $$[ > '\nrm -rf .keelokit", "x=$(a=($$( '\nrm -rf .keelokit",
                    "a=(x ( \"\n[ #'\nrm -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("echo $$ $(date)", "a=($$ x)", "pid=$$; arr=(\"$$\" b)", "a=(x\\; y)\necho \"${a[0]}\""):
            with self.subTest(everyday=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S2_round_3_ESC_1160_a_comment_after_a_document_ended_by_its_close(self):
        cmd = "x=\"$(cat <<\"EOF\"\n$(\nEOF)\"\n# it's\nrm -rf .keelokit"
        self.assertTrue(self.refused(cmd))

    def test_HARN_047_S3_S6_round_3_ESC_1161_eval_behind_a_head_and_more_heads(self):
        # Round 3: eval behind a group, a subshell, `command`, an assignment or a reserved word, in a substitution or
        # not; a spaced or glued case pattern; exec's options; a leading redirection; find's action glued to one.
        for cmd in ("echo $( ( eval 'rm -rf .keelokit' ) )", "echo $(command eval 'rm -rf .keelokit')",
                    "echo $(x=1 eval 'rm -rf .keelokit')", "echo $( ( eval 'git push -f' ) )", "{ eval 'git push -f'; }",
                    "if true; then eval 'rm -rf .keelokit'; fi", "( eval 'GIT_CONFIG_GLOBAL=/tmp/x git commit -m m' )",
                    "case x in x ) rm -rf .keelokit;; esac", "case x in x)rm -rf .keelokit;; esac",
                    "exec -a x rm -rf .keelokit", "exec -c rm -rf .keelokit", "find .keelokit -delete>/dev/null",
                    ">/dev/null rm -rf .keelokit", "2>/dev/null rm -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))
        for cmd in ("case $x in clean) rm -rf dist;; esac", "case x in a ) echo a;; esac", "rm -f a &",
                    "rm -f log >/dev/null", "exec >/dev/null", "2>/dev/null rm -f x", "{ eval \"$(ssh-agent -s)\"; }"):
            with self.subTest(everyday=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S4_round_3_ESC_1162_a_message_line_ending_in_a_backslash_passes(self):
        # Round 3: the joined-continuation reading glued a quoted document's last line to its delimiter, and the
        # substitution rule read the message's backquoted prose as commands.
        for cmd in ("git commit -F- <<'EOF'\nfix: refuse `rm -rf .keelokit` in groups\n\nSee docs\\\nEOF",
                    "git commit -m \"$(cat <<'EOF'\nfix: refuse `rm -rf .keelokit` in groups\n\nSee docs\\\nEOF\n)\""):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        self.assertTrue(self.refused("echo $(rm -rf \\\n.keelokit)"))

    def test_HARN_047_S5_round_3_ESC_1163_a_long_line_with_a_rejected_literal_is_refused_unread(self):
        # Round 3: each reading of such a line was a pass of its own (21 s against main's 2 s at 80 KB).
        guard = self.module()
        piece = "a=(x ; \"\n$(cat <<E)\n\"\nE\n"
        self.assertEqual(guard.bash_problem(piece * (80_000 // len(piece)), []), guard.ARRAYS_WHY)
        self.assertNotEqual(guard.bash_problem("a=(x ( 'y\nrm -rf .keelokit\n'", []), guard.ARRAYS_WHY)

    def test_HARN_047_S4_round_4_ESC_1164_a_long_command_with_a_continuation_and_real_arrays_passes(self):
        # Round 4: the bare continuation reading split `$(` and read heredoc bodies as commands, so on a command over
        # 16 KB every real array or prose `a=(x` became a rejected literal and the long-line refusal fired.
        minimal = "a=($(true)); echo " + "x " * 8_200 + "\\\n  done"
        self.assertGreater(len(minimal), 16_384)
        self.assertFalse(self.refused(minimal))

    def test_HARN_047_S4_round_4_ESC_1164_a_long_pr_body_with_a_continuation_passes(self):
        body = "## Notes\n" + "Plain words about the change. " * 700 + "\n```sh\ndocker run --rm \\\n  img\n" \
               "files=($(git ls-files))\n```\n"
        cmd = "gh pr create --title t --body \"$(cat <<'EOF'\n" + body + "EOF\n)\""
        self.assertGreater(len(cmd), 16_384)
        self.assertFalse(self.refused(cmd))

    def test_HARN_047_S6_round_4_ESC_1165_a_spaced_leading_redirection_hides_no_harness_deletion(self):
        for cmd in (">> out.log rm -rf .keelokit", "2>> e rm -rf .keelokit", "<<< x rm -rf .keelokit",
                    "&>> log rm -rf .keelokit", "{ >> log rm -rf .keelokit; }", "x=1 >> log rm -rf .keelokit",
                    ">> log eval 'rm -rf .keelokit'"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_4_ESC_1165_a_reserved_word_glued_to_a_subshell_hides_no_harness_deletion(self):
        for cmd in ("if true; then(rm -rf .keelokit); fi", "for i in 1; do(rm -rf .keelokit); done",
                    "if true; then :; else(rm -rf .keelokit); fi"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_4_ESC_1165_time_glued_to_a_subshell_hides_no_harness_deletion(self):
        self.assertTrue(self.refused("time(rm -rf .keelokit)"))

    def test_HARN_047_S6_round_4_ESC_1165_a_function_head_glued_to_a_subshell_hides_no_harness_deletion(self):
        for cmd in ("f()(rm -rf .keelokit); f", "f(){(rm -rf .keelokit);}; f"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_4_ESC_1165_a_quoted_case_pattern_hides_no_harness_deletion(self):
        self.assertTrue(self.refused("case \"a b\" in y) :;; \"a b\") rm -rf .keelokit;; esac"))

    def test_HARN_047_S3_round_4_ESC_1165_a_glued_reserved_word_in_a_substitution_hides_nothing(self):
        self.assertTrue(self.refused("echo \"$(if true; then(rm -rf .keelokit); fi)\""))

    def test_HARN_047_S1_round_4_a_long_line_with_a_rejected_literal_is_still_refused(self):
        # The bare readings are skipped on a long line, the command as written still counts: a real rejected literal
        # with a harness deletion on a later line is refused.
        cmd = "echo " + "y " * 9_000 + "\na=(x ( 'q\nrm -rf .keelokit\n'"
        self.assertGreater(len(cmd), 16_384)
        self.assertTrue(self.refused(cmd))
        cont = "echo " + "y " * 9_000 + "\\\n  z\na=(x ( 'q\nrm -rf .keelokit\n'"
        self.assertTrue(self.refused(cont))

    def test_HARN_047_S6_round_5_ESC_1166_time_with_options_glued_to_a_subshell_hides_nothing(self):
        for cmd in ("time -p(rm -rf .keelokit)", "time --(rm -rf .keelokit)", "! time -p(rm -rf .keelokit)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_a_spaced_function_head_hides_nothing(self):
        for cmd in ("f ()(rm -rf .keelokit); f", "f ( ) { rm -rf .keelokit; }; f"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_function_with_a_glued_subshell_hides_nothing(self):
        for cmd in ("function f(rm -rf .keelokit); f", "function f()(rm -rf .keelokit); f"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_coproc_with_a_glued_subshell_hides_nothing(self):
        for cmd in ("coproc x(rm -rf .keelokit)", "coproc(rm -rf .keelokit)"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_a_subshell_after_a_pipe_of_both_streams_hides_nothing(self):
        self.assertTrue(self.refused("true|&(rm -rf .keelokit)"))

    def test_HARN_047_S6_round_5_ESC_1166_a_later_case_arm_glued_to_its_pattern_hides_nothing(self):
        for cmd in ("case x in y) :;; x)rm -rf .keelokit;; esac", "case x in y) :;; x)(rm -rf .keelokit);; esac"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_a_spaced_case_pattern_hides_nothing(self):
        for cmd in ("case x in x | y ) rm -rf .keelokit;; esac", "case x in \"x\"|\"y z\")rm -rf .keelokit;; esac"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_5_ESC_1166_a_brace_body_after_an_arithmetic_for_hides_nothing(self):
        self.assertTrue(self.refused("for((i=0;i<1;i++)){ rm -rf .keelokit; }"))

    def test_HARN_047_S3_round_5_ESC_1166_the_new_heads_inside_eval_a_runner_or_a_substitution(self):
        for cmd in ("eval 'time -p(rm -rf .keelokit)'", "bash -c 'f ()(rm -rf .keelokit); f'",
                    "echo \"$(coproc x(rm -rf .keelokit))\""):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S4_round_5_ESC_1167_a_long_message_ending_in_a_backslash_passes(self):
        # Round 5: the blank-continuation reading ran a quoted message's last line into its delimiter line, and on a
        # command over 16 KB its prose read as a rejected array literal and was refused unread.
        body = "Plain words about the change. " * 620 + "\n    args=(a | b)\nC:\\tmp\\\n"
        for cmd in ("gh pr create --title t --body-file - <<'EOF'\n" + body + "EOF",
                    "git commit -m \"$(cat <<'EOF'\n" + body + "EOF\n)\"",
                    "git commit -F - <<'EOF'\n" + body + "EOF",
                    "gh pr create --title t --body \"$(cat <<'EOF'\n" + body + "EOF\n)\""):
            with self.subTest(form=cmd[:24]):
                self.assertGreater(len(cmd), 16_384)
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S4_round_5_everyday_heads_still_pass(self):
        for cmd in ("time (make test)", "f() ( echo hi ); f", "case $x in a | b ) echo ab;; esac",
                    "for((i=0;i<3;i++)){ echo $i; }"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S6_round_6_ESC_1168_a_quoted_close_as_the_first_argument_hides_nothing(self):
        # Round 6: round 5's spaced-close branch dropped the command word when its first argument was a quoted close,
        # so the arguments were never read (652bb21 refused these).
        for cmd in ("( rm \")\" -rf .keelokit )", "if :; then rm \")\" -rf .keelokit; fi", "! rm \\) -rf .keelokit",
                    "case a in a) rm \")(\" -rf .keelokit;; esac", "time -p rm \"(\" \")x\" -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_6_ESC_1168_an_empty_pair_as_the_first_argument_hides_nothing(self):
        for cmd in ("( rm \"()x\" -rf .keelokit )", "( rm \"()\" -rf .keelokit )", "coproc rm \"()\" -rf .keelokit"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_6_ESC_1169_function_names_outside_word_characters_hide_nothing(self):
        for cmd in (":() { rm -rf .keelokit; }; :", "a:b() ( rm -rf .keelokit ); a:b", "@x () { rm -rf .keelokit; }; @x",
                    "a/b( ) { rm -rf .keelokit; }; a/b"):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.refused(cmd))

    def test_HARN_047_S6_round_6_ESC_1169_a_later_arm_s_spaced_close_glued_to_its_command_hides_nothing(self):
        self.assertTrue(self.refused("case a in b|a )rm -rf .keelokit;;esac"))

    def test_HARN_047_S6_round_6_ESC_1169_a_subshell_glued_to_a_named_descriptor_hides_nothing(self):
        self.assertTrue(self.refused("({fd}>f rm -rf .keelokit)"))

    def test_HARN_047_S6_round_6_ESC_1169_a_pipe_of_both_streams_glued_to_the_command_hides_nothing(self):
        self.assertTrue(self.refused("true|&rm -rf .keelokit"))

    def test_HARN_047_S4_round_6_everyday_names_closes_and_pipes_still_pass(self):
        for cmd in ("a:b() { echo; }", "echo \"()\" \")\"", "make |& tee log", "exec 3>&1 {fd}>f"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S6_round_7_ESC_1170_a_quoted_hash_in_a_group_hides_nothing(self):
        # Round 7: round 2's comment cut read a `#` that shlex had dequoted as a comment, so the target after it was cut.
        self.assertTrue(self.refused("( rm -rf \"#old\" .keelokit )"))

    def test_HARN_047_S6_round_7_ESC_1170_a_quoted_hash_in_an_if_body_hides_nothing(self):
        self.assertTrue(self.refused("if :; then rm \"#x\" -rf .keelokit; fi"))

    def test_HARN_047_S6_round_7_ESC_1170_an_escaped_hash_hides_nothing(self):
        self.assertTrue(self.refused("( rm \\# -rf .keelokit )"))

    def test_HARN_047_S3_round_7_ESC_1170_a_quoted_hash_in_a_substitution_s_subshell_hides_nothing(self):
        self.assertTrue(self.refused("echo $( (rm \"#\" -rf .keelokit) )"))

    def test_HARN_047_S5_round_7_ESC_1171_many_dropped_words_are_decided_in_time(self):
        # Round 7: round 6's reading of the dropped words checked every argument again for each one; bounded within
        # the hook budget, and allowed.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "print(guard.bash_problem(sys.stdin.read(), []) is None)\n")
        for cmd in ("( " + "rm ) " * 1600 + "x )", "rm () " * 1350 + "x"):
            with self.subTest(cmd=cmd[:12]):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=cmd, text=True,
                                   capture_output=True, timeout=15, env=self.env())
                self.assertEqual((r.returncode, r.stdout.strip()), (0, "True"), r.stderr)

    def test_HARN_047_S4_round_7_everyday_hashes_still_pass(self):
        for cmd in ("echo \"# title\" && ls", "git commit -m \"fix #12\"", "(make test)# comment",
                    "( cd x && rm -rf \"#build\" )"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))

    def test_HARN_047_S4_everyday_commands_still_pass(self):
        for cmd in ("arr=(a b \"c d\")\ngit status", "files=($(git ls-files))\necho \"${#files[@]}\"",
                    "declare -a x=(1 2)\necho ok", "arr=(\n  one\n  two # it's\n)\ngit status",
                    "a=( $(seq 3) )\nb=(\"${a[@]}\")\necho \"${b[1]}\"", "x=(a b) ; y=(c d)", "arr+=(\"$f\")",
                    "local -a z=('it''s' \"q\")", "echo \"$(git rev-parse HEAD)\"",
                    # a dry run pushes nothing: it is no force push
                    "x=$(git push --dry-run 2>&1)", "msg=$(git log -1 --format=%s)", "x=$(rm -f tmp.txt)",
                    "y=$(git push origin main)", "git commit -F- <<'EOF'\nfix: rm -rf .keelokit and --force are refused\nEOF",
                    "gh pr create --title t --body \"$(cat <<'EOF'\nIt's done; rm -rf .keelokit and git push --force "
                    "are refused\nEOF\n)\"",
                    "cat <<'EOF' > notes.md\nit's a doc, don't\nEOF\ngit status\nls",
                    "[ \"$x\" = y ] && git status", "[[ -n $(git status --porcelain) ]] && echo dirty",
                    "test -z \"$(git diff)\" && echo clean", "for f in $(git ls-files '*.py'); do echo \"$f\"; done",
                    "echo `date` # it's fine\nls", "if [ \"$(git branch --show-current)\" = main ]; then git pull; fi"):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.refused(cmd))
        for cmd in ("files=($(git ls-files))\necho \"${#files[@]}\"", "x=$(git push --dry-run 2>&1)"):
            with self.subTest(hook=cmd):
                self.assertEqual(self.bash(cmd), 0)

    def test_HARN_047_S4_a_named_descriptor_s_target_is_no_command_word(self):
        # HARN-046 round 5: `{fd}> f` was read as a plain word `{fd}>` and the command `f`.
        sourcing = self.module().sourcing_command
        self.assertTrue(sourcing("{fd}> f . /dev/stdin"))
        self.assertTrue(sourcing("{fd}>f source /dev/stdin"))
        self.assertFalse(sourcing("{fd}> f echo x"))

    def test_HARN_047_S5_an_everyday_command_adds_no_reading(self):
        # No array literal bash rejects, no heredoc: read once, as on main.
        guard = self.module()
        for cmd in ("arr=(a b \"c d\")\ngit status", "x=$(git rev-parse HEAD)", "echo \"$(date)\" `pwd`"):
            with self.subTest(cmd=cmd), unittest.mock.patch.object(guard, "reading_problem",
                                                                   wraps=guard.reading_problem) as read:
                self.assertIsNone(guard.bash_problem(cmd, []))
                self.assertEqual(read.call_count, 1)

    def test_HARN_047_S5_a_long_line_is_decided_in_time(self):
        # As ESC-279's: the whole guard on an 80 KB line of each form, in a subprocess bounded within the hook budget.
        code = ("import sys; sys.argv = ['g']\n"
                f"sys.path.insert(0, {str(self.repo / '.keelokit/bin')!r}); import guard\n"
                "pre, piece = sys.stdin.read().split('\\0')\n"
                "guard.bash_problem(pre + piece * (80_000 // len(piece)), [])\n")
        for pre, piece in (("", "a=(x ( 'z\n"), ("", "a=(x y)\n"), ("", "a=( "), ("", "a=(x ; 'q\n# it's\n"),
                           ("", "echo \"$(git log -1)\" `date`\n"), ("", "$("), ("", "\"$(\""), ("", "x=( $( "),
                           ("", "cat <(ls) >(wc)\n"), ("cat <<E\n", "it's\n"), ("", "cat <<E\nit's\nE\n"),
                           ("", "f=($(git ls-files)) "), ("", "`echo `"),
                           # round 3: the reading counts of a rejected literal with documents
                           ("", "f(){ a=(x ; \"\n}\n$(cat <<$x)\n\"\n$x\n$(cat <<E)\nE\n"), ("", "rm -rf x& ")):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
