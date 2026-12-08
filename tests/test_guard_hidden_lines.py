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
                           ("", "f=($(git ls-files)) "), ("", "`echo `")):
            with self.subTest(pre=pre, piece=piece):
                r = subprocess.run([guard_tests.sys_python(), "-I", "-c", code], input=f"{pre}\0{piece}", text=True,
                                   capture_output=True, timeout=30, env=self.env())
                self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
