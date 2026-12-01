"""HARN-002: the doctor reads a `lint:` enforcer from ESLint's own resolved config, never from the config's text.

Run: python3 -m unittest discover -s tests (needs node and npm: a real ESLint is installed once into a cache)."""
import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# The repo's own doctor has drifted from the template's (another story reconciles them): both get the same check.
DOCTORS = {"template": REPO / "template/.keelokit/bin/doctor.py", "repo": REPO / ".keelokit/bin/doctor.py"}
ESLINT = "10.1.0"  # the template's major (package.json.jinja: eslint ^10)
PRESET = "export default [{ rules: { 'no-console': 'error' } }];\n"


def eslint_modules(version: str = ESLINT, *extra: str) -> Path:
    """A node_modules holding a real ESLint (and `extra` packages), installed once per machine into the temp dir (npm,
    no scripts)."""
    name = "-".join(["keelokit-test-eslint", version, *(e.replace("/", "_") for e in extra)])
    if len(name) > 200:  # a long package list: a short stable name
        name = "keelokit-test-eslint-" + hashlib.sha256(name.encode()).hexdigest()[:24]
    cache = Path(tempfile.gettempdir()) / name
    if (cache / "node_modules/eslint/package.json").exists():
        return cache / "node_modules"
    npm = shutil.which("npm")
    if not npm:
        raise AssertionError("HARN-002's tests need npm (and node) to install a real ESLint")
    work = Path(tempfile.mkdtemp(prefix="keelokit-eslint-"))
    subprocess.run([npm, "install", "--prefix", str(work), f"eslint@{version}", *extra, "--no-audit", "--no-fund",
                    "--no-package-lock", "--ignore-scripts", "--loglevel=error"], check=True, capture_output=True,
                   timeout=300)
    try:
        work.rename(cache)
    except OSError:  # another run got there first
        shutil.rmtree(work, ignore_errors=True)
    return cache / "node_modules"


class LintEnforcer:
    """The tests, run once per doctor copy (the TestCase classes at the bottom)."""

    WHICH = ""

    def project(self, which: str, config: str | None, files: dict[str, str] | None = None,
                eslint: bool | str | tuple[str, ...] = True,
                rules: tuple[str, ...] = ("no-console",), doctor_text: str | None = None) -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        bin_ = root / ".keelokit/bin"
        bin_.mkdir(parents=True)
        (bin_ / "doctor.py").write_text(doctor_text or DOCTORS[which].read_text())
        shutil.copy(DOCTORS[which].with_name("ledger.py"), bin_ / "ledger.py")
        entries = "\n".join(f'[[rule]]\nid = "R-{i}"\nlevel = "MUST"\nrule = "r"\nwhy = "w"\nenforced_by = ["lint:{r}"]\n'
                            for i, r in enumerate(rules, 1))
        self.put(root, ".keelokit/harness/rules.toml", entries)
        for f in ("product", "domain", "constraints", "environments"):
            self.put(root, f"docs/context/{f}.md", f"# {f}\n")
        self.put(root, "docs/context/gaps.md", "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        self.put(root, ".gitignore", "node_modules\n")
        if config is not None:
            self.put(root, "eslint.config.mjs", config)
        for rel, text in (files or {"src/a.js": "export const a = 1;\n"}).items():
            self.put(root, rel, text)
        if eslint:
            modules = (eslint_modules(eslint) if isinstance(eslint, str) else eslint_modules(*eslint)
                       if isinstance(eslint, tuple) else eslint_modules())
            (root / "node_modules").symlink_to(modules, target_is_directory=True)
        env = self.env()
        for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", *argv], cwd=root, env=env, check=True, capture_output=True)
        return root

    @staticmethod
    def put(root: Path, rel: str, text: str) -> None:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(textwrap.dedent(text))

    @staticmethod
    def env(**extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        env.update(extra)
        return env

    def doctor(self, root: Path, *args: str, script: Path | None = None, env: dict | None = None) -> str:
        r = subprocess.run([sys.executable, str(script or root / ".keelokit/bin/doctor.py"), *args], cwd=root,
                           env=env or self.env(), capture_output=True, text=True, timeout=300)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        return r.stdout + r.stderr

    @staticmethod
    def rule_lines(out: str, rid: str = "R-1") -> list[str]:
        return [line for line in out.splitlines() if f"rule {rid}:" in line]

    def each(self) -> list[str]:
        return [self.WHICH]

    # --- S1 ---------------------------------------------------------------------------------------------------

    def test_HARN_002_S1_a_rule_enabled_only_through_a_spread_preset_is_enforced(self):
        config = "import preset from './preset.mjs';\nexport default [...preset, { files: ['src/**'] }];\n"
        for which in self.each():
            root = self.project(which, config, {"preset.mjs": PRESET, "src/a.js": "export const a = 1;\n"})
            self.assertNotIn("no-console", (root / "eslint.config.mjs").read_text(), "fixture: the config never names it")
            out = self.doctor(root)
            self.assertEqual(self.rule_lines(out), [], out)
            self.assertEqual(subprocess.run([sys.executable, ".keelokit/bin/doctor.py", "--ci"], cwd=root, env=self.env(),
                                            capture_output=True, text=True, timeout=300).returncode, 0, out)

    def test_HARN_002_S1_a_rule_named_off_in_text_that_eslint_never_applies_is_still_enforced(self):
        """A rule the text names as 'off' only in a block for files nothing in the repo matches: the old grep's false fail."""
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['generated/**'], rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config))
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_S1_a_rule_no_file_enables_is_not_enabled(self):
        for which in self.each():
            root = self.project(which, "export default [{ rules: { 'no-debugger': 'error' } }];\n")
            self.assertIn("rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints", self.doctor(root))

    def test_HARN_002_S1_an_unknown_rule_is_reported_as_eslint_rejects_it(self):
        for which in self.each():
            root = self.project(which, "export default [{ rules: { 'no-such-rule': 'error' } }];\n", rules=("no-such-rule",))
            out = self.doctor(root)
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config", line)
            self.assertIn("no-such-rule", line)

    # --- S2 ---------------------------------------------------------------------------------------------------

    def test_HARN_002_S2_a_rule_turned_off_for_some_files_names_them(self):
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['src/legacy/**'], rules: { 'no-console': 'off' } }];\n")
        files = {"src/a.js": "export {};\n", "src/legacy/b.js": "export {};\n", "src/legacy/c.mjs": "export {};\n"}
        for which in self.each():
            root = self.project(which, config, files)
            out = self.doctor(root)
            # A warning: carve-outs (tests, legacy code) are ordinary configuration, not a dead enforcer (coordinator).
            self.assertIn("warn  rule R-1: lint rule 'no-console' is turned off for 2 of 4 files ESLint lints: "
                          "src/legacy/b.js, src/legacy/c.mjs", out)
            self.assertEqual(subprocess.run([sys.executable, ".keelokit/bin/doctor.py", "--ci"], cwd=root, env=self.env(),
                                            capture_output=True, text=True, timeout=300).returncode, 0, out)

    def test_HARN_002_S2_every_kind_of_partial_hole_is_a_warning(self):
        """A comment, a nested config that never sets the rule, a processor's code block: warnings too, while the rule
        is on for some file. Off everywhere stays an error."""
        config = ("export default [{ rules: { 'no-console': 'error' } }];\n")
        files = {"src/a.js": "export {};\n", "src/b.js": "/* eslint no-console: 'off' */\n",
                 "apps/web/eslint.config.mjs": "export default [];\n", "apps/web/c.js": "export {};\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files))
            [line] = self.rule_lines(out)
            self.assertTrue(line.startswith("  warn  rule R-1: "), line)
            self.assertIn("(by a comment in the file)", line)
            self.assertIn("under another config (apps/web/eslint.config.mjs)", line)
            off = self.doctor(self.project(which, "export default [{ rules: { 'no-console': 'off' } }];\n"))
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints", off)

    def test_HARN_002_S2_a_long_list_of_uncovered_files_is_cut_with_a_count(self):
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['old/**'], rules: { 'no-console': 'off' } }];\n")
        files = {f"old/f{i:02}.js": "export {};\n" for i in range(30)} | {"src/a.js": "export {};\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files))
            [line] = self.rule_lines(out)
            self.assertIn("is turned off for 30 of 32 files ESLint lints: old/f00.js, ", line)
            self.assertIn("old/f09.js (+20 more)", line)
            self.assertNotIn("old/f10.js", line)

    def test_HARN_002_S2_a_rule_scoped_to_some_files_is_no_hole(self):
        """The template's own UI-1: no-restricted-syntax is set for apps/** only. Not set elsewhere is a scope; only
        an explicit off is a hole."""
        config = "export default [{ files: ['apps/**'], rules: { 'no-restricted-syntax': ['error', 'WithStatement'] } }];\n"
        files = {"apps/web/a.js": "export {};\n", "packages/x/b.js": "export {};\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files, rules=("no-restricted-syntax",)))
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_S2_files_eslint_ignores_are_not_counted(self):
        config = ("export default [{ ignores: ['dist/**'] }, { rules: { 'no-console': 'error' } },\n"
                  "  { files: ['dist/**'], rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "dist/b.js": "x;\n"}))
            self.assertEqual(self.rule_lines(out), [], out)

    # --- S3 ---------------------------------------------------------------------------------------------------

    def no_node_path(self) -> str:
        """A PATH with git and nothing else: no node."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "git").symlink_to(shutil.which("git"))
        return str(d)

    def test_HARN_002_S3_without_node_the_doctor_says_it_could_not_resolve_the_config(self):
        config = "export default [{ rules: { 'no-console': 'off' } }];\n"  # a guess would say "turned off"
        for which in self.each():
            root = self.project(which, config)
            out = self.doctor(root, env=self.env(PATH=self.no_node_path()))
            [line] = self.rule_lines(out)
            self.assertIn("ERROR rule R-1: couldn't resolve the ESLint config (node is not on PATH), so lint rule "
                          "'no-console' is not checked", line)
            self.assertNotIn("turned off", line)
            self.assertNotIn("not enabled", line)

    def test_HARN_002_S3_without_eslint_installed_the_doctor_says_so(self):
        for which in self.each():
            out = self.doctor(self.project(which, "export default [];\n", eslint=False))
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config (ESLint is not installed in this project: "
                          "no node_modules/eslint; install the project's dependencies)", line)

    def test_HARN_002_S3_without_an_eslint_config_the_doctor_says_so(self):
        for which in self.each():
            out = self.doctor(self.project(which, None))
            [line] = self.rule_lines(out)
            self.assertIn("lint rule 'no-console' is not enabled (no ESLint config at the repository root)", line)

    def test_HARN_002_S3_a_config_that_throws_is_reported_not_guessed(self):
        config = "throw new Error('boom from the config');\n"
        for which in self.each():
            out = self.doctor(self.project(which, config))
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config (", line)
            self.assertIn("boom from the config", line)

    # --- Bounds: the doctor runs the project's config, never forever, never flooded ---------------------------

    def test_HARN_002_a_config_that_never_finishes_is_stopped(self):
        config = "setInterval(() => {}, 1000);\nawait new Promise(() => setInterval(() => {}, 1000));\nexport default [];\n"
        for which in self.each():
            text = DOCTORS[which].read_text()
            self.assertIn("LINT_TIMEOUT = 60\n", text)
            root = self.project(which, config, doctor_text=text.replace("LINT_TIMEOUT = 60\n", "LINT_TIMEOUT = 3\n"))
            out = self.doctor(root)
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config (ESLint did not finish within 3 s)", line)

    def test_HARN_002_a_child_the_config_leaves_behind_holds_nothing_up(self):
        """A config that spawns a long-lived child keeping the doctor's stdio: the doctor neither waits for it nor
        leaves it running."""
        mark = "child.pid"
        config = textwrap.dedent(f"""\
            import {{ spawn }} from 'node:child_process';
            import {{ writeFileSync }} from 'node:fs';
            const c = spawn(process.execPath, ['-e', 'setInterval(() => {{}}, 1000)'], {{ stdio: 'inherit' }});
            writeFileSync('{mark}', String(c.pid));
            await new Promise(() => setInterval(() => {{}}, 1000));
            export default [];
            """)
        for which in self.each():
            text = DOCTORS[which].read_text().replace("LINT_TIMEOUT = 60\n", "LINT_TIMEOUT = 3\n")
            root = self.project(which, config, doctor_text=text)
            out = self.doctor(root)
            self.assertIn("did not finish within 3 s", out)
            pid = int((root / mark).read_text())
            status = Path(f"/proc/{pid}/status")
            state = re.search(r"(?m)^State:\s*(\S)", status.read_text()) if status.exists() else None
            alive = bool(state) and state[1] != "Z"  # a zombie is dead, waiting for init to reap it
            if alive:
                os.kill(pid, 9)
            self.assertFalse(alive, "the config's child outlived the doctor")

    def test_HARN_002_a_config_that_floods_its_output_floods_nothing(self):
        config = ("process.stdout.write('x'.repeat(20 * 1024 * 1024));\nprocess.stderr.write('y'.repeat(20 * 1024 * 1024));\n"
                  "export default [{ rules: { 'no-console': 'error' } }];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config))
            self.assertEqual(self.rule_lines(out), [], out[:2000])
            self.assertLess(len(out), 100_000)

    def test_HARN_002_an_error_message_is_cut_to_one_short_line(self):
        config = "throw new Error('first line ' + 'z'.repeat(5000) + '\\nsecond line\\u001b[31m');\n"
        for which in self.each():
            out = self.doctor(self.project(which, config))
            [line] = self.rule_lines(out)
            self.assertIn("first line", line)
            self.assertNotIn("second line", out)
            self.assertNotIn("\x1b", out)
            self.assertLess(len(line), 1000)

    # --- Breaker round 1 ---------------------------------------------------------------------------------------

    def test_HARN_002_B1_1_a_file_name_that_is_not_utf8_crashes_nothing(self):
        for which in self.each():
            root = self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n")
            (root / os.fsdecode(b"notes-\xff.txt")).write_bytes(b"x\n")
            (root / os.fsdecode(b"src/b-\xfe.js")).write_bytes(b"export {};\n")
            subprocess.run(["git", "add", "src"], cwd=root, env=self.env(), check=True, capture_output=True)
            out = self.doctor(root)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_B1_2_an_answer_file_turned_into_a_fifo_holds_nothing_up(self):
        config = ("import { execFileSync } from 'node:child_process';\n"
                  "execFileSync('mkfifo', [process.argv.at(-1)]);\nprocess.exit(0);\n")
        for which in self.each():
            out = self.doctor(self.project(which, config))
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config (ESLint's answer is not a regular file)", line)

    def test_HARN_002_B1_3_a_detached_child_writing_beside_the_answer_crashes_nothing(self):
        config = textwrap.dedent("""\
            import { spawn } from 'node:child_process';
            import { writeFileSync } from 'node:fs';
            import { dirname, join } from 'node:path';
            const dir = dirname(process.argv.at(-1));
            const code = `const fs = require('fs'); let i = 0; setInterval(() => { try { fs.writeFileSync(${JSON.stringify(dir)} + '/d' + (i++), 'x'); } catch {} }, 5);`;
            const c = spawn(process.execPath, ['-e', code], { detached: true, stdio: 'ignore' });
            writeFileSync('child.pid', String(c.pid));
            c.unref();
            export default [{ rules: { 'no-console': 'error' } }];
            """)
        for which in self.each():
            root = self.project(which, config)
            try:
                out = self.doctor(root)
            finally:
                if (root / "child.pid").exists():
                    with contextlib.suppress(OSError):
                        os.kill(int((root / "child.pid").read_text()), 9)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_B1_4_a_rule_turned_off_by_a_configuration_comment_in_a_file_is_reported(self):
        """`/* eslint <rule>: off */` in a file. (The disable directives are QA-4's: the guard blocks adding one.)"""
        config = "export default [{ rules: { 'no-console': 'error' } }];\n"
        files = {"src/a.js": "export {};\n",
                 "src/c.js": "/* eslint no-console: 'off' */\nconsole.log(1);\n",
                 "src/d.js": "/* eslint no-debugger: 2, \"no-console\": [0] -- legacy */\n",
                 "src/g.js": "/* eslint no-console: 'error' */\n",
                 "src/h.js": "// eslint no-console: 'off' (a line comment configures nothing)\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files))
            [line] = self.rule_lines(out)
            self.assertIn("lint rule 'no-console' is turned off for 2 of 6 files ESLint lints: src/c.js, src/d.js "
                          "(by a comment in the file)", line)

    def test_HARN_002_B1_4_comments_are_no_hole_where_eslint_ignores_them(self):
        config = "export default [{ linterOptions: { noInlineConfig: true }, rules: { 'no-console': 'error' } }];\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/b.js": "/* eslint no-console: 'off' */\n"}))
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_B1_5_a_nested_config_that_never_sets_the_rule_is_a_hole(self):
        config = "export default [{ rules: { 'no-console': 'error' } }];\n"
        files = {"src/a.js": "export {};\n", "apps/web/eslint.config.mjs": "export default [];\n",
                 "apps/web/b.js": "console.log(1);\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files))
            [line] = self.rule_lines(out)
            self.assertIn("lint rule 'no-console' is not set for 2 of 4 files ESLint lints, under another config "
                          "(apps/web/eslint.config.mjs): apps/web/b.js, apps/web/eslint.config.mjs", line)

    def test_HARN_002_B1_6_a_file_of_any_extension_eslint_lints_is_asked_about(self):
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['**/*.es6'], rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "src/b.es6": "x;\n"}))
            self.assertIn("lint rule 'no-console' is turned off for 1 of 3 files ESLint lints: src/b.es6", out)

    def test_HARN_002_B1_8_a_plugin_copy_the_project_links_to_runs_no_project_code(self):
        """A project whose .keelokit/bin is a symlink to the plugin's own copy: --root is the plugin's hook all the same."""
        for which in self.each():
            root = self.project(which, self.canary())
            plugin = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, plugin, True)
            shutil.move(str(root / ".keelokit/bin"), plugin / "bin")
            (root / ".keelokit/bin").symlink_to(plugin / "bin", target_is_directory=True)
            out = self.doctor(root, "--root", str(root), script=plugin / "bin/doctor.py")
            self.assertFalse((root / "ran").exists(), "the plugin's copy ran the project's eslint config")
            self.assertIn("lint enforcers not checked (R-1)", out)

    def test_HARN_002_B1_names_in_a_report_are_printable_and_on_one_line(self):
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['odd/**'], rules: { 'no-console': 'off' } }];\n")
        files = {"src/a.js": "export {};\n", "odd/a\x1b[31m.js": "x;\n", "odd/b\nok  everything enforced.js": "x;\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files))
            self.assertNotIn("\x1b", out)
            self.assertNotIn("\nok  everything", out)
            [line] = self.rule_lines(out)
            self.assertIn("turned off for 2 of 4 files", line)

    # --- Breaker round 2 ---------------------------------------------------------------------------------------

    def comment_off(self, files: dict[str, str], expect: str | None, **kw) -> None:
        config = "export default [{ rules: { 'no-console': 'error' } }];\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", **files}, **kw))
            if expect is None:
                self.assertEqual(self.rule_lines(out), [], out)
            else:
                [line] = self.rule_lines(out)
                self.assertIn(expect, line)

    def test_HARN_002_B2_1_every_severity_eslint_reads_as_off_in_a_comment_is_off(self):
        forms = ["-0", "00", "0x0", ".0", "0e0", '"off"', "['off']"]
        self.comment_off({f"src/b{i}.js": f"/* eslint no-console: {v} */\nconsole.log(1);\n" for i, v in enumerate(forms)},
                         f"turned off for {len(forms)} of {len(forms) + 2} files ESLint lints")

    def test_HARN_002_B2_2_a_comment_past_the_first_mebibyte_is_seen(self):
        self.comment_off({"src/b.js": "// x\n" * 300_000 + "/* eslint no-console: 'off' */\nconsole.log(1);\n"},
                         "turned off for 1 of 3 files ESLint lints: src/b.js (by a comment in the file)")

    def test_HARN_002_B2_3_a_comment_in_a_linked_file_is_seen(self):
        config = "export default [{ ignores: ['vendor/**'] }, { rules: { 'no-console': 'error' } }];\n"
        for which in self.each():
            root = self.project(which, config, {"src/a.js": "export {};\n",
                                                "vendor/b.js": "/* eslint no-console: 'off' */\nconsole.log(1);\n"})
            (root / "src/b.js").symlink_to("../vendor/b.js")
            subprocess.run(["git", "add", "src/b.js"], cwd=root, env=self.env(), check=True, capture_output=True)
            [line] = self.rule_lines(self.doctor(root))
            self.assertIn("turned off for 1 of 3 files ESLint lints: src/b.js (by a comment in the file)", line)

    def test_HARN_002_B2_4_files_in_a_submodule_are_asked_about(self):
        config = ("export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['packages/shared/**'], rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            root = self.project(which, config)
            sub = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, sub, True)
            env = self.env()
            (sub / "index.js").write_text("console.log(1);\n")
            for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "s"]):
                subprocess.run(["git", *argv], cwd=sub, env=env, check=True, capture_output=True)
            subprocess.run(["git", "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "packages/shared"],
                           cwd=root, env=env, check=True, capture_output=True)
            [line] = self.rule_lines(self.doctor(root))
            self.assertIn("turned off for 1 of 3 files ESLint lints: packages/shared/index.js", line)

    def test_HARN_002_B2_5_an_eslintrc_cascade_that_drops_the_rule_is_a_hole(self):
        """ESLint 8's .eslintrc files cascade per directory; one with `root: true` that never sets the rule drops it."""
        for which in self.each():
            root = self.project(which, None, {".eslintrc.json": '{"root": true, "rules": {"no-console": "error"}}\n',
                                              "src/a.js": "export {};\n", "apps/web/.eslintrc.json": '{"root": true}\n',
                                              "apps/web/b.js": "console.log(1);\n"}, eslint="8.57.1")
            [line] = self.rule_lines(self.doctor(root))
            self.assertIn("is not set for 1 of 2 files ESLint lints, under another config (apps/web/.eslintrc.json): "
                          "apps/web/b.js", line)

    def test_HARN_002_B2_6_comment_text_in_a_string_or_turned_back_on_is_no_hole(self):
        self.comment_off({"src/b.js": "export const s = \"/* eslint no-console: 'off' */\";\n",
                          "src/c.js": "/* eslint no-console: 'off' */\n/* eslint no-console: 'error' */\nconsole.log(1);\n"},
                         None)

    def test_HARN_002_B2_7_a_file_full_of_unclosed_comment_openers_costs_linear_time(self):
        for which in self.each():
            text = DOCTORS[which].read_text().replace("LINT_TIMEOUT = 60\n", "LINT_TIMEOUT = 20\n")
            routes = "export const r = [" + '"a/*",' * 200_000 + "];\n"
            root = self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n",
                                {"src/a.js": "export {};\n", "src/routes.js": routes}, doctor_text=text)
            self.assertEqual(self.rule_lines(self.doctor(root)), [])

    def test_HARN_002_B2_8_a_looping_keelokit_bin_crashes_no_judge(self):
        pythons = dict.fromkeys(p for p in (shutil.which("python3.11"), shutil.which("python3.12"), sys.executable) if p)
        for which in self.each():
            root = self.project(which, self.canary())
            judge = root / ".git/keelokit-judge"
            shutil.copytree(root / ".keelokit/bin", judge)
            shutil.rmtree(root / ".keelokit/bin")
            (root / ".keelokit/bin").symlink_to("bin")
            for python in pythons:
                r = subprocess.run([python, str(judge / "doctor.py"), "--ci"], cwd=root, env=self.env(),
                                   capture_output=True, text=True, timeout=300)
                self.assertNotIn("Traceback", r.stdout + r.stderr, python)
            self.assertFalse((root / "ran").exists())

    def test_HARN_002_B2_9_an_unreadable_node_modules_above_the_project_is_reported_not_raised(self):
        for which in self.each():
            outer = Path(tempfile.mkdtemp())
            root = self.project(which, "export default [];\n", eslint=False)
            shutil.move(str(root), outer / "proj")
            root = outer / "proj"
            (outer / "node_modules/eslint").mkdir(parents=True)
            (outer / "node_modules").chmod(0)
            self.addCleanup(shutil.rmtree, outer, True)
            self.addCleanup((outer / "node_modules").chmod, 0o700)
            cmd = [sys.executable, ".keelokit/bin/doctor.py"]
            if os.geteuid() == 0:  # root reads anything: drop that, as an ordinary user is
                cmd = ["capsh", "--drop=cap_dac_override,cap_dac_read_search", "--", "-c", " ".join(cmd)]
            r = subprocess.run(cmd, cwd=root, env=self.env(), capture_output=True, text=True, timeout=300)
            self.assertNotIn("Traceback", r.stdout + r.stderr)
            [line] = self.rule_lines(r.stdout)
            self.assertIn("couldn't resolve the ESLint config (", line)

    def test_HARN_002_B2_10_a_failed_git_listing_is_reported_not_read_as_no_files(self):
        for which in self.each():
            root = self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n")
            out = self.doctor(root, env=self.env(GIT_DIR=str(root / "no-such-git-dir")))
            [line] = self.rule_lines(out)
            self.assertIn("couldn't resolve the ESLint config (git ls-files failed", line)

    # --- Breaker round 3 ---------------------------------------------------------------------------------------

    # names a code block README.md/0_0.js; the .md files themselves are not linted under the processor (B8-1)
    MARKDOWN = (ESLINT, "@eslint/markdown@7.5.1")
    README = "# Doc\n\n```js\nconsole.log(1);\n```\n"

    def test_HARN_002_B3_1_a_hole_in_the_code_blocks_a_processor_lints_is_reported(self):
        base = ("import markdown from '@eslint/markdown';\n"
                "export default [{ rules: { 'no-console': 'error' } }, ...markdown.configs.processor{extra}];\n")
        cases = {"config": (base.replace("{extra}", ", { files: ['**/*.md/**'], rules: { 'no-console': 'off' } }"),
                            self.README, "turned off for 1 of 3 files ESLint lints: README.md/0_0.js"),
                 "comment": (base.replace("{extra}", ""), "# Doc\n\n```js\n/* eslint no-console: 'off' */\nconsole.log(1);\n```\n",
                             "turned off for 1 of 3 files ESLint lints: README.md/0_0.js (by a comment in the file)")}
        for which in self.each():
            for name, (config, readme, expect) in cases.items():
                with self.subTest(name):
                    out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "README.md": readme},
                                                   eslint=self.MARKDOWN))
                    [line] = self.rule_lines(out)
                    self.assertIn(expect, line)

    def test_HARN_002_B3_1_code_blocks_a_processor_lints_clean_are_no_hole(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ rules: { 'no-console': 'error' } }, ...markdown.configs.processor];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "README.md": self.README},
                                           eslint=self.MARKDOWN))
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_B3_2_a_package_json_eslintconfig_in_the_cascade_governs(self):
        for which in self.each():
            root = self.project(which, None, {".eslintrc.json": '{"root": true, "rules": {"no-console": "error"}}\n',
                                              "src/a.js": "export {};\n",
                                              "apps/web/package.json": '{"name": "web", "eslintConfig": {"root": true}}\n',
                                              "apps/web/x.js": "console.log(1);\n"}, eslint="8.57.1")
            [line] = self.rule_lines(self.doctor(root))
            self.assertIn("is not set for 1 of 2 files ESLint lints, under another config (apps/web/package.json): "
                          "apps/web/x.js", line)

    def test_HARN_002_B3_3_a_language_s_own_comment_syntax_is_read(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ files: ['**/*.md'], plugins: { markdown }, language: 'markdown/commonmark',\n"
                  "  rules: { 'markdown/no-html': 'error' } }];\n")
        files = {"README.md": "# Doc\n", "docs/b.md": "<!-- eslint markdown/no-html: off -->\n\n<b>x</b>\n"}
        for which in self.each():
            out = self.doctor(self.project(which, config, files, eslint=self.MARKDOWN, rules=("markdown/no-html",)))
            [line] = self.rule_lines(out)
            self.assertIn("turned off for 1 of 8 files ESLint lints: docs/b.md (by a comment in the file)", line)

    def test_HARN_002_B3_4_an_eslintrc_that_is_not_root_governs_nothing_of_its_own(self):
        """A nested .eslintrc without `root: true` cascades onto its parent: the parent's scope stays a scope."""
        for which in self.each():
            root = self.project(which, None, {
                ".eslintrc.json": '{"root": true, "overrides": [{"files": ["apps/**"], "rules": {"no-console": "error"}}]}\n',
                "apps/a.js": "export {};\n", "scripts/x.js": "console.log(1);\n",
                "scripts/.eslintrc.json": '{"env": {"node": true}}\n'}, eslint="8.57.1")
            out = self.doctor(root)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_B3_5_no_temporary_directory_is_reported_not_raised(self):
        for which in self.each():
            root = self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n")
            run = ("import runpy, sys, tempfile; tempfile.tempdir = '/no/such/tmp'; sys.argv = ['doctor.py'];"
                   " runpy.run_path('.keelokit/bin/doctor.py', run_name='__main__')")
            r = subprocess.run([sys.executable, "-c", run], cwd=root, env=self.env(), capture_output=True, text=True,
                               timeout=300)
            self.assertNotIn("Traceback", r.stdout + r.stderr)
            [line] = self.rule_lines(r.stdout)
            self.assertIn("couldn't resolve the ESLint config (no temporary directory", line)

    # --- CI on the PR: a generated site has no file in UI-1's scope yet --------------------------------------

    def test_HARN_002_a_rule_enabled_only_for_files_that_do_not_exist_yet_is_a_warning(self):
        """The template's UI-1 sets no-restricted-syntax for apps/**/*.{ts,tsx}; a fresh site has only an .astro page."""
        config = ("const preset = [{ files: ['apps/**/*.{ts,tsx}'], rules: { 'no-restricted-syntax': ['error', 'WithStatement'] } }];\n"
                  "export default [...preset];\n")
        for which in self.each():
            root = self.project(which, config, {"apps/site/src/pages/index.astro": "---\n---\n", "scripts/a.js": "export {};\n"},
                                rules=("no-restricted-syntax",))
            out = self.doctor(root)
            self.assertNotIn("ERROR rule R-1", out)
            self.assertIn("warn  rule R-1: lint rule 'no-restricted-syntax' is enabled for no file in the repository yet "
                          "(apps/**/*.{ts,tsx})", out)
            self.assertEqual(subprocess.run([sys.executable, ".keelokit/bin/doctor.py", "--ci"], cwd=root, env=self.env(),
                                            capture_output=True, text=True, timeout=300).returncode, 0, out)

    # --- Breaker round 4 ---------------------------------------------------------------------------------------

    def ci(self, root: Path) -> tuple[int, str]:
        r = subprocess.run([sys.executable, ".keelokit/bin/doctor.py", "--ci"], cwd=root, env=self.env(),
                           capture_output=True, text=True, timeout=300)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        return r.returncode, r.stdout

    def test_HARN_002_B4_1_a_scope_eslint_would_never_lint_is_no_scope(self):
        js = {"src/a.js": "console.log(1);\n", "src/b.js": "console.log(2);\n"}
        cases = {
            "files ignored": ("export default [{ ignores: ['src/**'] }, { files: ['src/**/*.js'], rules: { 'no-console': 'error' } }];\n", js),
            "its own ignores": ("export default [{ files: ['**/*.js'], ignores: ['**/*.js'], rules: { 'no-console': 'error' } }];\n", js),
            "node_modules": ("export default [{ files: ['node_modules/**/*.js'], rules: { 'no-console': 'error' } }];\n", js),
            "outside": ("export default [{ files: ['../**/*.js'], rules: { 'no-console': 'error' } }];\n", js),
            "a function": ("export default [{ files: [() => false], rules: { 'no-console': 'error' } }];\n", js),
            "off later": ("export default [{ files: ['**/*.ts'], rules: { 'no-console': 'error' } },\n"
                          "  { files: ['**/*.ts'], rules: { 'no-console': 'off' } }];\n", js),
        }
        for which in self.each():
            for name, (config, files) in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, files))
                    self.assertEqual(code, 0, out)  # a warning since round 7: the coordinator's decision (no glob matching)
                    self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B4_2_a_rule_on_only_for_the_config_files_is_not_enabled(self):
        cases = {"decoy": "export default [{ files: ['eslint.config.mjs'], rules: { 'no-console': 'error' } }];\n",
                 "off for the code": "export default [{ rules: { 'no-console': 'error' } }, { files: ['src/**'], rules: { 'no-console': 'off' } }];\n"}
        for which in self.each():
            for name, config in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"src/a.js": "console.log(1);\n"}))
                    self.assertEqual(code, 1, out)
                    self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints but "
                                  "its config files", out)

    def test_HARN_002_B4_3_a_config_node_cannot_import_is_unresolved_not_disabled(self):
        config = "import scoped from './scoped';\nexport default [...scoped];\n"
        files = {"scoped.ts": "export default [{ files: ['apps/**/*.ts'], rules: { 'no-console': 'error' } }];\n",
                 "src/a.js": "export {};\n"}
        for which in self.each():
            root = self.project(which, None, files, eslint=(ESLINT, "jiti@2.6.1"))
            self.put(root, "eslint.config.ts", config)
            subprocess.run(["git", "add", "-A"], cwd=root, env=self.env(), check=True, capture_output=True)
            out = self.doctor(root)
            self.assertNotIn("is not enabled for any file", out)
            self.assertTrue("enabled for no file in the repository yet (apps/**/*.ts)" in out
                            or "couldn't resolve the ESLint config" in out, out)

    def test_HARN_002_B4_4_an_eslintrc_override_for_files_that_do_not_exist_yet_is_a_warning(self):
        for which in self.each():
            root = self.project(which, None, {
                ".eslintrc.json": '{"root": true, "overrides": [{"files": ["apps/**/*.ts"], "rules": {"no-console": "error"}}]}\n',
                "src/a.js": "export {};\n"}, eslint="8.57.1")
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet (apps/**/*.ts)", out)

    # --- Breaker round 5 ---------------------------------------------------------------------------------------

    def test_HARN_002_B5_1_a_scope_existing_files_match_is_no_future_scope(self):
        files = {"src/a.js": "console.log(1);\n", "src/lib/b.js": "console.log(2);\n"}
        cases = {"own ignores": "export default [{ files: ['**/*.js'], ignores: ['src/**'], rules: { 'no-console': 'error' } }];\n",
                 "global ignores": "export default [{ ignores: ['src/**'] }, { files: ['**/*.js'], rules: { 'no-console': 'error' } }];\n"}
        for which in self.each():
            for name, config in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, files))
                    self.assertEqual(code, 0, out)  # a warning since round 7: the coordinator's decision (no glob matching)
                    self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B5_2_a_nested_config_that_drops_the_rule_masks_no_scope(self):
        files = {"apps/web/eslint.config.mjs": "export default [{ files: ['**/*.js'] }];\n",
                 "apps/web/src/a.js": "console.log(1);\n"}
        for which in self.each():
            code, out = self.ci(self.project(which, "export default [{ files: ['**/*.js'], rules: { 'no-console': 'error' } }];\n", files))
            self.assertEqual(code, 0, out)  # a warning since round 7: the coordinator's decision (no glob matching)
            self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B5_3_future_scopes_of_every_shape_are_warnings(self):
        rule = "rules: { 'no-console': 'error' }"
        cases = {"a directory": f"export default [{{ files: ['apps/web/**'], {rule} }}];\n",
                 "a negated class": f"export default [{{ files: ['apps/web/**/[!_]*.js'], {rule} }}];\n",
                 "an extglob": f"export default [{{ files: ['apps/web/**/*.+(js|mjs)'], {rule} }}];\n",
                 "an absolute basePath": ("import path from 'node:path';\n"
                                          f"export default [{{ basePath: path.join(import.meta.dirname, 'apps/web'), files: ['**/*.js'], {rule} }}];\n"),
                 "an AND array": f"export default [{{ files: [['apps/**', '**/*.ts']], {rule} }}];\n"}
        for which in self.each():
            for name, config in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"src/a.ts": "export {};\n"}))
                    self.assertEqual(code, 0, out)
                    self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B5_3_an_eslintrc_extends_s_overrides_are_read(self):
        for which in self.each():
            root = self.project(which, None, {
                ".eslintrc.json": '{"root": true, "extends": ["./config/base.json"]}\n',
                "config/base.json": '{"overrides": [{"files": ["apps/**/*.ts"], "rules": {"no-console": "error"}}]}\n',
                "src/a.js": "export {};\n"}, eslint="8.57.1")
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertIn("enabled for no file in the repository yet (apps/**/*.ts)", out)

    def test_HARN_002_B5_4_an_eslintrc_json_with_comments_is_read(self):
        rc = ('{\n  /* the house rules */\n  "root": true, // only this one\n  "rules": {"no-console": "error"},\n'
              '  "overrides": [{"files": ["apps/**/*.ts"], "rules": {"no-debugger": "error"}}]\n}\n')
        for which in self.each():
            root = self.project(which, None, {".eslintrc.json": rc, "src/a.js": "export {};\n"}, eslint="8.57.1",
                                rules=("no-console", "no-debugger"))
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertNotIn("couldn't resolve", out)
            self.assertIn("rule R-2: lint rule 'no-debugger' is enabled for no file in the repository yet (apps/**/*.ts)", out)

    def test_HARN_002_B5_5_a_long_pattern_is_cut(self):
        long = "apps/" + "a" * 5000 + "/**/*.ts"
        for which in self.each():
            out = self.doctor(self.project(which, f"export default [{{ files: ['{long}'], rules: {{ 'no-console': 'error' }} }}];\n"))
            [line] = self.rule_lines(out)
            self.assertLess(len(line), 1000)

    # --- Breaker round 6 ---------------------------------------------------------------------------------------

    def test_HARN_002_B6_1_an_eslintrc_override_matches_base_names_as_eslint_does(self):
        for which in self.each():
            root = self.project(which, None, {
                ".eslintrc.json": '{"root": true, "overrides": [{"files": ["*.test.js"], "rules": {"no-console": "error"}}]}\n',
                "src/.eslintrc.json": '{"root": true}\n', "src/a.test.js": "console.log(1);\n"}, eslint="8.57.1")
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)  # a warning since round 7: the coordinator's decision (no glob matching)
            self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B6_2_a_base_path_or_a_dot_slash_pattern_matches_as_eslint_does(self):
        rule = "rules: { 'no-console': 'error' }"
        cases = {"basePath with a slash": f"export default [{{ basePath: 'src/', files: ['**/*.js'], ignores: ['legacy/**'], {rule} }}];\n",
                 "a ./ pattern": f"export default [{{ files: ['./src/**/*.js'], ignores: ['src/legacy/**'], {rule} }}];\n"}
        for which in self.each():
            for name, config in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"src/legacy/a.js": "console.log(1);\n"}))
                    self.assertEqual(code, 0, out)  # a warning since round 7: the coordinator's decision (no glob matching)
                    self.assertIn("warn  rule R-1: lint rule 'no-console' is enabled for no file in the repository yet", out)

    def test_HARN_002_B6_3_a_pathological_pattern_costs_the_doctor_nothing_more(self):
        config = "export default [{ files: ['apps/' + '['.repeat(60000) + '.ts'], rules: { 'no-console': 'error' } }, { rules: { 'no-debugger': 'error' } }];\n"
        for which in self.each():
            text = DOCTORS[which].read_text().replace("LINT_TIMEOUT = 60\n", "LINT_TIMEOUT = 40\n")
            out = self.doctor(self.project(which, config, rules=("no-console", "no-debugger"), doctor_text=text))
            self.assertNotIn("did not finish", out)
            self.assertNotIn("rule R-2:", out)

    def test_HARN_002_B6_4_braces_ranges_and_classes_are_sampled(self):
        for which in self.each():
            for pattern in ("apps/**/*.{js,{ts,tsx}}", "apps/**/page{1..3}.ts", "apps/**/[[:alpha:]]*.ts"):
                with self.subTest(pattern):
                    code, out = self.ci(self.project(which, f"export default [{{ files: ['{pattern}'], rules: {{ 'no-console': 'error' }} }}];\n"))
                    self.assertEqual(code, 0, out)
                    self.assertIn("enabled for no file in the repository yet", out)

    def test_HARN_002_B6_5_an_eslintrc_eslint_never_loads_is_not_read(self):
        for which in self.each():
            root = self.project(which, None, {
                ".eslintrc.json": ('{"root": true, "ignorePatterns": ["test/fixtures/**"],'
                                   ' "overrides": [{"files": ["apps/**/*.ts"], "rules": {"no-console": "error"}}]}\n'),
                "test/fixtures/bad/.eslintrc.json": "{ broken\n", "src/a.js": "export {};\n"}, eslint="8.57.1")
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertIn("enabled for no file in the repository yet (apps/**/*.ts)", out)

    # --- Breaker round 8 ---------------------------------------------------------------------------------------

    def test_HARN_002_B8_1_a_processor_s_own_file_is_not_linted_so_it_is_not_on(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ rules: { 'no-console': 'error' } }, ...markdown.configs.processor,\n"
                  "  { files: ['**/*.js'], rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            root = self.project(which, config, {"src/a.js": "console.log(1);\n", "README.md": self.README}, eslint=self.MARKDOWN)
            code, out = self.ci(root)
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints", out)

    def test_HARN_002_B8_3_a_rule_comments_turn_off_wherever_it_is_on_is_an_error(self):
        files = {"src/a.js": "/* eslint no-console: \"off\" */\nconsole.log(1);\n",
                 "src/b.js": "/* eslint no-console: 0 */\nconsole.log(2);\n"}
        for which in self.each():
            code, out = self.ci(self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n", files))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints but its config "
                          "files; a comment turns it off in src/a.js, src/b.js", out)

    def test_HARN_002_B8_4_holes_under_many_nested_configs_are_cut_with_a_count(self):
        files = {"src/a.js": "export {};\n"}
        for i in range(30):
            files[f"pkgs/p{i:02}/eslint.config.mjs"] = "export default [{}];\n"
            files[f"pkgs/p{i:02}/a.js"] = "export {};\n"
        for which in self.each():
            out = self.doctor(self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n", files))
            [line] = self.rule_lines(out)
            self.assertIn("(+20 more configs)", line)
            self.assertNotIn("pkgs/p10/", line)

    # --- Breaker round 9 ---------------------------------------------------------------------------------------

    def test_HARN_002_B9_1_a_rule_on_only_for_a_file_a_processor_replaces_is_not_enabled(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ files: ['**/*.md'], rules: { 'no-console': 'error' } }, ...markdown.configs.processor];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n", "README.md": self.README},
                                             eslint=self.MARKDOWN))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints", out)
            self.assertNotIn("enabled for no file in the repository yet", out)

    def test_HARN_002_B9_1_a_file_a_processor_replaces_is_named_beside_real_coverage(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ files: ['src/**', '**/*.md'], rules: { 'no-console': 'error' } }, ...markdown.configs.processor];\n")
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "README.md": self.README}, eslint=self.MARKDOWN))
            [line] = self.rule_lines(out)
            self.assertIn("warn  rule R-1:", line)
            self.assertIn("files whose code blocks a processor lints without it: README.md (ESLint never lints the file itself)", line)

    def test_HARN_002_B9_2_a_pass_through_block_is_judged_by_its_file_s_config(self):
        config = ("const pass = { preprocess: (text) => [{ text, filename: '0.js' }], postprocess: (m) => m.flat() };\n"
                  "export default [{ rules: { 'no-console': 'error' } },\n"
                  "  { files: ['src/*.js'], plugins: { p: { processors: { pass } } }, processor: 'p/pass', rules: { 'no-console': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "console.log(1);\n"}))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints but its config files", out)

    def test_HARN_002_B9_3_many_nested_configs_keep_the_answer_small(self):
        rules = ("no-console", "no-debugger", "no-alert", "no-eval", "eqeqeq", "no-var", "curly")
        root = "export default [{ rules: { " + ", ".join(f"'{r}': 'error'" for r in rules) + " } }];\n"
        files = {"src/a.js": "export {};\n"}
        for i in range(60):
            files[f"packages/package-with-a-long-name-{i:03}/eslint.config.mjs"] = "export default [{}];\n"
            files[f"packages/package-with-a-long-name-{i:03}/src/index.js"] = "export {};\n"
        for which in self.each():
            text = DOCTORS[which].read_text()
            self.assertIn("LINT_RESULT_MAX = 1 << 20\n", text)
            root_dir = self.project(which, root, files, rules=rules, doctor_text=text.replace("LINT_RESULT_MAX = 1 << 20\n", "LINT_RESULT_MAX = 1 << 14\n"))
            code, out = self.ci(root_dir)
            self.assertNotIn("too large", out)
            self.assertEqual(code, 0, out)

    # --- Breaker round 10 (the last, by the coordinator's stopping rule: bounds only) ---------------------------

    def test_HARN_002_B10_2_many_same_extension_blocks_cost_linear_time(self):
        config = ("const split = { preprocess: (text) => text.split('\\n').filter(Boolean).map((t, i) => ({ text: t, filename: i + '.js' })),\n"
                  "  postprocess: (m) => m.flat() };\n"
                  "export default [{ rules: { 'no-console': 'error' } }, { files: ['src/big.js'], plugins: { p: { processors: { split } } }, processor: 'p/split' }];\n")
        big = "".join(f"export const v{i} = '{'x' * 360}'; // eslint is fine\n" for i in range(8000))  # 3 MB
        for which in self.each():
            text = DOCTORS[which].read_text().replace("LINT_TIMEOUT = 60\n", "LINT_TIMEOUT = 12\n")
            out = self.doctor(self.project(which, config, {"src/a.js": "export {};\n", "src/big.js": big}, doctor_text=text))
            self.assertNotIn("did not finish", out)

    def test_HARN_002_B10_3_many_rules_with_long_paths_keep_the_answer_and_lines_bounded(self):
        rules = tuple(f"no-{r}" for r in ("console", "debugger", "alert", "eval", "var", "caller", "proto", "iterator",
                                           "label-var", "octal", "with", "script-url", "new-func", "new-wrappers",
                                           "implied-eval", "extend-native", "throw-literal", "self-compare",
                                           "sequences", "void", "useless-call", "useless-concat", "unused-expressions",
                                           "multi-str", "lone-blocks", "loop-func", "new", "return-assign",
                                           "octal-escape", "extra-bind"))
        root = "export default [{ rules: { " + ", ".join(f"'{r}': 'error'" for r in rules) + " } }];\n"
        files = {"src/a.js": "export {};\n"}
        deep = "/".join(["d" * 60] * 5)
        for i in range(11):
            files[f"packages/p{i:02}/eslint.config.mjs"] = "export default [{}];\n"
            for j in range(10):
                files[f"packages/p{i:02}/{deep}/f{j}.js"] = "export {};\n"
        for which in self.each():
            code, out = self.ci(self.project(which, root, files, rules=rules))
            self.assertNotIn("too large", out)
            self.assertEqual(code, 0, out[:3000])
            self.assertLess(max(len(line) for line in out.splitlines()), 5000)
            self.assertLess(len(out), 300_000)

    # --- HARN-033: a rule counts only on files of a language it runs on ---------------------------------------

    JSON = (ESLINT, "@eslint/json@2.1.1")

    def test_HARN_033_S1_a_core_rule_off_for_all_js_files_is_an_error_whatever_markdown_says(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ files: ['**/*.md'], plugins: { markdown }, language: 'markdown/commonmark' },\n"
                  "  { rules: { 'no-restricted-syntax': ['error', 'WithStatement'] } },\n"
                  "  { files: ['**/*.{js,mjs,cjs}'], rules: { 'no-restricted-syntax': 'off' } }];\n")
        for which in self.each():
            root = self.project(which, config, {"README.md": "# Doc\n", "src/a.cjs": "module.exports = 1;\n"},
                                eslint=self.MARKDOWN, rules=("no-restricted-syntax",))
            code, out = self.ci(root)
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-restricted-syntax' is not enabled for any file ESLint lints", out)

    def test_HARN_033_S2_a_json_file_is_no_coverage_for_a_js_rule(self):
        config = ("import json from '@eslint/json';\n"
                  "export default [{ files: ['**/*.json'], plugins: { json }, language: 'json/json', rules: { 'json/no-duplicate-keys': 'error' } },\n"
                  "  { rules: { 'no-console': 'error' } }];\n")
        for which in self.each():
            root = self.project(which, config, {"src/a.ts": "console.log(1);\n", "package.json": '{"name": "x"}\n'},
                                eslint=self.JSON)
            code, out = self.ci(root)
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints but its config files", out)

    def test_HARN_033_a_language_plugin_s_own_rule_still_counts_on_its_language(self):
        config = ("import json from '@eslint/json';\n"
                  "export default [{ files: ['**/*.json'], plugins: { json }, language: 'json/json', rules: { 'json/no-duplicate-keys': 'error' } }];\n")
        for which in self.each():
            root = self.project(which, config, {"src/a.js": "export {};\n", "package.json": '{"name": "x"}\n'},
                                eslint=self.JSON, rules=("json/no-duplicate-keys",))
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_2_a_language_plugin_s_rule_on_js_files_still_counts(self):
        """jsonc, yml, toml, html-eslint export languages and still run their rules on JS files through a parser."""
        plug = ("import markdown from '@eslint/markdown';\n"
                "const plug = { languages: { md: markdown.languages.commonmark }, rules: { 'no-x': { meta: { schema: [] }, create: () => ({}) } } };\n")
        cases = {"enforced": (plug + "export default [{ plugins: { local: plug }, rules: { 'local/no-x': 'error' } }];\n", 0),
                 "off for every JS file": (plug + "export default [{ plugins: { local: plug }, rules: { 'local/no-x': 'error' } },\n"
                                           "  { files: ['**/*.{js,mjs}'], rules: { 'local/no-x': 'off' } }];\n", 1)}
        for which in self.each():
            for name, (config, expect) in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n"}, eslint=self.MARKDOWN,
                                                     rules=("local/no-x",)))
                    self.assertEqual(code, expect, out)
                    self.assertNotIn("enabled for no file in the repository yet", out)

    def test_HARN_033_H33_1_an_unscoped_rule_id_names_its_plugin_as_eslint_does(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "const rule = { meta: { schema: [] }, create: () => ({}) };\n"
                  "export default [{ plugins: { local: { rules: { 'md/no-x': rule } }, 'local/md': { languages: { commonmark: markdown.languages.commonmark } } } },\n"
                  "  { files: ['**/*.md'], language: 'local/md/commonmark' },\n"
                  "  { rules: { 'local/md/no-x': 'error' } },\n"
                  "  { files: ['**/*.{js,mjs}'], rules: { 'local/md/no-x': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("local/md/no-x",)))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1", out)

    def test_HARN_033_H33_2_1_a_rule_declaring_another_plugin_s_language_counts_there(self):
        """eslint-plugin-markdown-preferences: its rules declare meta.languages ['markdown/*', ...] and run on @eslint/markdown's gfm."""
        plug = ("import markdown from '@eslint/markdown';\n"
                "const rule = { meta: { schema: [], languages: ['markdown/*', 'mp/*'] }, create: () => ({}) };\n"
                "const mp = { languages: { extended: Object.create(markdown.languages.gfm) }, rules: { 'prefer-x': rule } };\n"
                "const base = [{ files: ['**/*.md'], plugins: { markdown, mp }, language: 'markdown/gfm', rules: { 'mp/prefer-x': 'error' } }];\n")
        cases = {"enforced": (plug + "export default base;\n", 0),
                 "off for every .md": (plug + "export default [...base, { files: ['**/*.md'], rules: { 'mp/prefer-x': 'off' } }];\n", 1)}
        for which in self.each():
            for name, (config, expect) in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                                     eslint=self.MARKDOWN, rules=("mp/prefer-x",)))
                    self.assertEqual(code, expect, out)
                    self.assertNotIn("enabled for no file in the repository yet", out)

    def test_HARN_033_H33_2_1_a_language_plugin_s_rule_counts_on_another_plugin_s_language(self):
        """The README recipe: @eslint/markdown's rules on markdown-preferences' own extended-syntax language."""
        config = ("import markdown from '@eslint/markdown';\n"
                  "const mp = { languages: { extended: Object.create(markdown.languages.gfm) } };\n"
                  "export default [{ files: ['**/*.md'], plugins: { markdown, mp }, language: 'mp/extended', rules: { 'markdown/no-html': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("markdown/no-html",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_2_2_a_rule_declaring_only_json_does_not_count_on_js(self):
        config = ("import json from '@eslint/json';\n"
                  "export default [{ plugins: { json }, rules: { 'json/no-duplicate-keys': 'error' } },\n"
                  "  { files: ['**/*.json'], language: 'json/json', rules: { 'json/no-duplicate-keys': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n", "data.json": '{"a": 1, "a": 2}\n'},
                                             eslint=self.JSON, rules=("json/no-duplicate-keys",)))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1", out)

    def test_HARN_033_H33_3_1_a_rule_set_only_where_it_never_runs_is_no_future_scope(self):
        md = "import markdown from '@eslint/markdown';\n"
        cases = {"on only for markdown": md + "export default [{ files: ['**/*.md'], plugins: { markdown }, language: 'markdown/commonmark', rules: { 'no-console': 'error' } }];\n",
                 "on for docs, off for its markdown": md + ("export default [{ files: ['**/*.md'], plugins: { markdown }, language: 'markdown/commonmark' },\n"
                                                            "  { files: ['docs/**'], rules: { 'no-console': 'error' } }, { files: ['docs/**/*.md'], rules: { 'no-console': 'off' } }];\n")}
        for which in self.each():
            for name, config in cases.items():
                with self.subTest(name):
                    code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "console.log(1);\n"},
                                                     eslint=self.MARKDOWN))
                    self.assertEqual(code, 1, out)
                    self.assertIn("ERROR rule R-1: lint rule 'no-console' is not enabled for any file ESLint lints", out)
                    self.assertNotIn("enabled for no file in the repository yet", out)

    # --- HARN-033 after its close: the coordinator's final breaker (a rule's languages matched as ESLint 10.16 does) ---

    STAR = "const rule = { meta: { schema: [{ type: 'object' }], languages: ['*'] }, create: () => ({}) };\nconst u = { rules: { 'filename-case': rule } };\n"

    def test_HARN_033_a_rule_declaring_every_language_counts_on_javascript(self):
        """eslint-plugin-unicorn 80 declares meta.languages ['*'] (filename-case and others); ESLint reads it as any language."""
        config = self.STAR + "export default [{ plugins: { u }, rules: { 'u/filename-case': ['error', { case: 'kebabCase' }] } }];\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/my-file.js": "export {};\n", "src/other-file.mjs": "export {};\n"},
                                             rules=("u/filename-case",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_a_rule_declaring_every_language_off_for_all_files_is_still_an_error(self):
        config = self.STAR + ("export default [{ plugins: { u }, rules: { 'u/filename-case': 'error' } },\n"
                              "  { files: ['**/*.{js,mjs}'], rules: { 'u/filename-case': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/my-file.js": "export {};\n"}, rules=("u/filename-case",)))
            self.assertEqual(code, 1, out)
            self.assertIn("ERROR rule R-1: lint rule 'u/filename-case' is not enabled for any file ESLint lints", out)
            self.assertNotIn("of a language it never runs on", out)

    def test_HARN_033_a_language_plugin_registered_under_another_name_matches_by_its_namespace(self):
        """@eslint/json's meta.namespace is 'json': registered as `j`, its rules' declared json/json still match j/json."""
        config = ("import json from '@eslint/json';\n"
                  "export default [{ files: ['**/*.json'], plugins: { j: json }, language: 'j/json', rules: { 'j/no-duplicate-keys': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n", "data.json": '{"a": 1}\n'},
                                             eslint=self.JSON, rules=("j/no-duplicate-keys",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_5_1_the_language_name_is_the_one_the_config_wrote(self):
        """html-eslint's preset registers its plugin as @html-eslint, the user's block as `html` with language html/html:
        ESLint matches the written name, not the first key holding the language object."""
        config = ("import markdown from '@eslint/markdown';\n"
                  "const u = { rules: { r: { meta: { schema: [], languages: ['mk/commonmark'] }, create: () => ({}) } } };\n"
                  "export default [{ files: ['**/*.md'], plugins: { '@first/x': markdown, mk: markdown, u }, language: 'mk/commonmark',\n"
                  "  rules: { 'u/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("u/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_6_1_a_config_that_cannot_serialize_matches_every_key_holding_its_language(self):
        """A processor without meta makes ESLint's toJSON throw, so the written name is lost: the language object is
        then named by every plugin key that holds it, not only the first."""
        config = ("import markdown from '@eslint/markdown';\n"
                  "const u = { rules: { r: { meta: { schema: [], languages: ['mk/commonmark'] }, create: () => ({}) } } };\n"
                  "const processor = { preprocess: (text) => [text], postprocess: (messages) => messages.flat() };\n"
                  "export default [{ files: ['**/*.md'], plugins: { '@first/x': markdown, mk: markdown, u }, language: 'mk/commonmark',\n"
                  "  processor, rules: { 'u/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("u/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_7_1_javascript_under_another_key_matches_when_the_config_cannot_serialize(self):
        """JavaScript registered as `myjs` with a processor without meta: toJSON throws, and JavaScript too is named by
        every key that holds it, not only js/js."""
        config = ("import js from './node_modules/eslint/lib/languages/js/index.js';\n"
                  "const local = { rules: { r: { meta: { schema: [], languages: ['myjs/js'] }, create: () => ({}) } } };\n"
                  "const processor = { preprocess: (text) => [text], postprocess: (messages) => messages.flat() };\n"
                  "export default [{ files: ['**/*.js'], plugins: { myjs: { languages: { js } }, local }, language: 'myjs/js',\n"
                  "  processor, rules: { 'local/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n"}, rules=("local/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_7_2_a_plugin_whose_languages_getter_throws_is_skipped_by_the_name_lookup(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "const u = { rules: { r: { meta: { schema: [], languages: ['mk/commonmark'] }, create: () => ({}) } } };\n"
                  "const bad = { get languages() { throw new Error('boom'); } };\n"
                  "const processor = { preprocess: (text) => [text], postprocess: (messages) => messages.flat() };\n"
                  "export default [{ files: ['**/*.md'], plugins: { '@first/x': markdown, mk: markdown, u, bad }, language: 'mk/commonmark',\n"
                  "  processor, rules: { 'u/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("u/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_5_2_a_scoped_language_plugin_s_name_is_split_at_its_last_slash(self):
        config = ("import markdown from '@eslint/markdown';\n"
                  "const u = { rules: { r: { meta: { schema: [], languages: ['@acme/lang/*'] }, create: () => ({}) } } };\n"
                  "export default [{ files: ['**/*.md'], plugins: { '@acme/lang': markdown, u }, language: '@acme/lang/commonmark',\n"
                  "  rules: { 'u/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"README.md": "# Doc\n", "src/a.js": "export {};\n"},
                                             eslint=self.MARKDOWN, rules=("u/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_033_H33_5_3_javascript_s_host_is_plugins_js_before_the_core(self):
        config = ("const local = { rules: { r: { meta: { schema: [], languages: ['ecma/js'] }, create: () => ({}) } } };\n"
                  "export default [{ plugins: { js: { meta: { namespace: 'ecma' } }, local }, rules: { 'local/r': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export {};\n"}, rules=("local/r",)))
            self.assertEqual(code, 0, out)
            self.assertEqual(self.rule_lines(out), [], out)

    # --- Final breaker at 55fc61d: JavaScript-language files that aren't scripts (jsonc, yaml parsers) -----------

    PARSERS = (ESLINT, "@eslint/js@10.0.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1")
    PARSER_PRESETS = ("import js from '@eslint/js';\nimport jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                      "export default [js.configs.recommended, ...jsonc.configs['flat/recommended-with-json'],\n"
                      "  ...yml.configs['flat/recommended'], { rules: { 'no-restricted-syntax': ['error', 'WithStatement'] } },\n")

    def test_HARN_033_H33_9_1_a_core_rule_on_only_for_parsed_json_and_yaml_is_an_error(self):
        """jsonc's and yml's presets lint .json and .yml as JavaScript through their parsers: a core rule off for every
        script and on only there is enforced nowhere."""
        config = self.PARSER_PRESETS + "  { files: ['**/*.{js,mjs,cjs}'], rules: { 'no-restricted-syntax': 'off' } }];\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_9_2_with_no_script_but_the_config_a_core_rule_on_parsed_json_and_yaml_is_an_error(self):
        config = self.PARSER_PRESETS + "];\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"package.json": '{"name": "x"}\n', "ci.yml": "a: 1\n"},
                                             eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_9_3_a_hand_written_parser_recipe_does_not_make_json_and_yaml_scripts(self):
        config = ("import jsoncParser from 'jsonc-eslint-parser';\nimport yamlParser from 'yaml-eslint-parser';\n"
                  "const rules = { 'no-restricted-syntax': ['error', 'WithStatement'] };\n"
                  "export default [{ files: ['**/*.json'], languageOptions: { parser: jsoncParser }, rules },\n"
                  "  { files: ['**/*.yml'], languageOptions: { parser: yamlParser }, rules }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS, rules=("no-restricted-syntax",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    MD_PARSERS = (ESLINT, "@eslint/js@10.0.1", "@eslint/markdown@7.5.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1")

    def test_HARN_033_H33_9_5_json_and_yaml_code_blocks_linted_with_the_rule_do_not_replace_the_readme(self):
        """Breaker round 9: markdown's json and yaml fences, which jsonc's and yml's presets lint as JavaScript with a
        core rule on, are blocks linted with it: the README is no file a processor lints without it."""
        config = ("import js from '@eslint/js';\nimport markdown from '@eslint/markdown';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "import yml from 'eslint-plugin-yml';\n"
                  "export default [js.configs.recommended, ...markdown.configs.processor, ...jsonc.configs['flat/recommended-with-json'],\n"
                  "  ...yml.configs['flat/recommended'], { rules: { 'no-console': 'error' } }];\n")
        readme = "# Doc\n\nConfigure it:\n\n```json\n{\"port\": 3000}\n```\n\nor:\n\n```yaml\nport: 3000\n```\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                           "README.md": readme}, eslint=self.MD_PARSERS))
            self.assertNotIn("processor lints without it", out)

    def test_HARN_033_H33_9_6_a_json_or_yaml_plugin_s_rule_on_only_for_scripts_is_an_error(self):
        """Breaker round 9: jsonc's and yml's rules turned on by a files-less block with no parser for their files run
        only on scripts, where they never fire."""
        config = ("import jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [{ plugins: { jsonc, yml }, rules: { 'jsonc/no-dupe-keys': 'error', 'yml/no-empty-key': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "data.json": '{"a": 1}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS,
                                             rules=("jsonc/no-dupe-keys", "yml/no-empty-key")))
            self.assertEqual(code, 1, out)
            for rid in ("R-1", "R-2"):
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out, rid)), out)

    def test_HARN_033_H33_10_1_a_yaml_plugin_s_rule_on_only_for_json_and_scripts_is_an_error(self):
        """Breaker round 10: yml's rule turned on by a files-less block beside jsonc's preset, with no parser for the
        YAML files, runs only on scripts and on the JSON jsonc parses, where it never fires."""
        config = ("import jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [...jsonc.configs['flat/recommended-with-json'],\n"
                  "  { plugins: { yml }, rules: { 'yml/no-empty-mapping-value': 'error' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "data.json": '{"a": 1}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.PARSERS,
                                             rules=("yml/no-empty-mapping-value",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    TS_PARSERS = (ESLINT, "@eslint/js@10.0.1", "eslint-plugin-jsonc@2.21.1", "eslint-plugin-yml@1.19.1", "typescript-eslint@8.74.0",
                  "typescript@5.9.3")

    def test_HARN_033_H33_12_1_a_js_plugin_s_rule_on_only_for_parsed_json_and_yaml_is_an_error(self):
        """The coordinator's final breaker at 787558e: the template's own `@typescript-eslint/no-explicit-any`, off for
        every script, read as on through the .json and .yml jsonc's and yml's presets lint as JavaScript."""
        config = ("import tseslint from 'typescript-eslint';\nimport jsonc from 'eslint-plugin-jsonc';\nimport yml from 'eslint-plugin-yml';\n"
                  "export default [...jsonc.configs['flat/recommended-with-json'], ...yml.configs['flat/recommended'],\n"
                  "  { plugins: { '@typescript-eslint': tseslint.plugin }, rules: { '@typescript-eslint/no-explicit-any': 'error' } },\n"
                  "  { files: ['**/*.{js,mjs,cjs,ts}'], rules: { '@typescript-eslint/no-explicit-any': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.ts": "export const a: number = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "ci.yml": "a: 1\n"}, eslint=self.TS_PARSERS,
                                             rules=("@typescript-eslint/no-explicit-any",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU4 = ("9.39.5", "@antfu/eslint-config@4.19.0")
    ANTFU10 = ("10.1.0", "@antfu/eslint-config@10.0.0")
    ANTFU_RULES = ("no-console", "style/semi", "node/prefer-global/process", "unicorn/prefer-node-protocol", "jsonc/no-dupe-keys",
                   "yaml/no-empty-key", "toml/keys-order")
    ANTFU_FILES = {"src/index.js": "export const a = 1\n", "src/b.mjs": "export const b = 2\n", "package.json": '{"name": "x"}\n',
                   "data.json": '{"a": 1}\n', "ci.yml": "a: 1\n", "conf.toml": "a = 1\n", "README.md": "# Doc\n\n```js\nconst c = 1\n```\n"}

    def test_HARN_033_H33_12_2_a_popular_preset_s_plugin_rules_off_for_every_script_are_errors(self):
        """@antfu/eslint-config 4.19 lints JSON, YAML and TOML as JavaScript: its plugin rules off for every script
        read as on there."""
        config = ("import antfu from '@antfu/eslint-config';\n"
                  "export default antfu({}, { files: ['**/*.{js,mjs,cjs,ts,mts,cts,jsx,tsx}', '**/*.md/**'],\n"
                  "  rules: { 'node/prefer-global/process': 'off', 'style/semi': 'off', 'unicorn/prefer-node-protocol': 'off' } });\n")
        rules = ("node/prefer-global/process", "style/semi", "unicorn/prefer-node-protocol")
        for which in self.each():
            code, out = self.ci(self.project(which, config, self.ANTFU_FILES, eslint=self.ANTFU4, rules=rules))
            self.assertEqual(code, 1, out)
            for i in range(1, len(rules) + 1):
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), out)

    def test_HARN_033_H33_12_3_antfu_s_presets_still_read_healthy(self):
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu();\n"
        for eslint in (self.ANTFU4, self.ANTFU10):
            for which in self.each():
                code, out = self.ci(self.project(which, config, self.ANTFU_FILES, eslint=eslint, rules=self.ANTFU_RULES))
                self.assertEqual(code, 0, (eslint, out))  # antfu turns some rules off for config files and code blocks:
                for i in range(1, len(self.ANTFU_RULES) + 1):  # real holes, warnings; never an error
                    self.assertFalse(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), (eslint, out))

    OWN_PARSERS = ("9.39.1", "@graphql-eslint/eslint-plugin@4.4.0", "graphql@16.11.0", "eslint-plugin-markdownlint@0.9.0",
                   "@html-eslint/eslint-plugin@0.35.0", "@html-eslint/parser@0.35.0", "eslint-plugin-package-json@0.56.0",
                   "jsonc-eslint-parser@2.4.0", "eslint-plugin-json@4.0.1", "eslint-plugin-mdx@3.6.2")
    OWN_CASES = (  # a plugin that provides no languages linting its own files through its own parser or processor
        ("import graphql from '@graphql-eslint/eslint-plugin';\n"
         "export default [{ files: ['**/*.graphql'], languageOptions: { parser: graphql.parser }, plugins: { '@graphql-eslint': graphql },\n"
         "  rules: { '@graphql-eslint/no-anonymous-operations': 'error' } }];\n", "q/query.graphql", "query Q { a }\n",
         "@graphql-eslint/no-anonymous-operations"),
        ("import md from 'eslint-plugin-markdownlint';\nimport parser from 'eslint-plugin-markdownlint/parser.js';\n"
         "export default [{ files: ['**/*.md'], plugins: { markdownlint: md }, languageOptions: { parser },\n"
         "  rules: { 'markdownlint/md001': 'error' } }];\n", "README.md", "# Doc\n", "markdownlint/md001"),
        ("import html from '@html-eslint/eslint-plugin';\nimport parser from '@html-eslint/parser';\n"
         "export default [{ files: ['**/*.html'], plugins: { '@html-eslint': html }, languageOptions: { parser },\n"
         "  rules: { '@html-eslint/require-doctype': 'error' } }];\n", "index.html", "<!DOCTYPE html>\n<html></html>\n",
         "@html-eslint/require-doctype"),
        ("import pj from 'eslint-plugin-package-json';\nimport parser from 'jsonc-eslint-parser';\n"
         "export default [{ files: ['**/package.json'], plugins: { 'package-json': pj }, languageOptions: { parser },\n"
         "  rules: { 'package-json/valid-name': 'error' } }];\n", "package.json", '{"name": "x"}\n', "package-json/valid-name"),
        ("import json from 'eslint-plugin-json';\n"
         "export default [{ files: ['**/*.json'], ...json.configs.recommended }];\n", "data.json", '{"a": 1}\n', "json/*"),
        ("import * as mdx from 'eslint-plugin-mdx';\nexport default [{ ...mdx.flat }];\n", "docs/page.mdx", "# Page\n", "mdx/remark"),
    )

    def test_HARN_033_H33_13_1_a_plugin_linting_its_own_files_through_its_own_parser_reads_healthy(self):
        """Breaker round 12: graphql-eslint, markdownlint, @html-eslint 0.35, package-json, eslint-plugin-json and mdx lint
        their own files through their own parser or processor: their rules are on there."""
        for config, name, text, rule in self.OWN_CASES:
            for which in self.each():
                code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", name: text},
                                                 eslint=self.OWN_PARSERS, rules=(rule,)))
                self.assertEqual(code, 0, (rule, out))
                self.assertEqual(self.rule_lines(out), [], (rule, out))

    def test_HARN_033_H33_13_2_a_parser_without_a_name_on_a_data_file_is_javascript_ish(self):
        """Tightening A: a meta-less parser (here jsonc's without its meta) on .json is read as JavaScript-ish."""
        config = ("import tseslint from 'typescript-eslint';\nimport { parseForESLint } from 'jsonc-eslint-parser';\n"
                  "const parser = { parseForESLint };\n"
                  "export default [{ files: ['**/*.json'], languageOptions: { parser } },\n"
                  "  { plugins: { '@typescript-eslint': tseslint.plugin }, rules: { '@typescript-eslint/no-explicit-any': 'error' } },\n"
                  "  { files: ['**/*.{js,mjs,cjs,ts}'], rules: { '@typescript-eslint/no-explicit-any': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.ts": "export const a: number = 1;\n", "data.json": '{"a": 1}\n'},
                                             eslint=self.TS_PARSERS, rules=("@typescript-eslint/no-explicit-any",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_13_3_package_json_s_rule_counts_on_package_json_only(self):
        """Tightening B: eslint-plugin-package-json's rule on for every JSON file but off for package.json runs nowhere."""
        config = ("import pj from 'eslint-plugin-package-json';\nimport parser from 'jsonc-eslint-parser';\n"
                  "export default [{ files: ['**/*.json'], plugins: { 'package-json': pj }, languageOptions: { parser },\n"
                  "  rules: { 'package-json/valid-name': 'error' } },\n"
                  "  { files: ['**/package.json'], rules: { 'package-json/valid-name': 'off' } }];\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}\n',
                                                             "data.json": '{"a": 1}\n'}, eslint=self.OWN_PARSERS,
                                             rules=("package-json/valid-name",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU10F = ("10.1.0", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@2.0.1")

    def test_HARN_033_H33_13_4_antfu_with_pnpm_and_formatters_reads_without_errors(self):
        """Breaker round 12: antfu 10 turns its pnpm rules on for pnpm-workspace.yaml (yaml-eslint-parser) and its
        formatters on for CSS and HTML (eslint-plugin-format's plain parser)."""
        files = dict(self.ANTFU_FILES, **{"pnpm-workspace.yaml": "packages:\n  - 'packages/*'\ncatalog:\n  left-pad: ^1.0.0\n",
                                          "s.css": "a { color: red; }\n", "index.html": "<!DOCTYPE html>\n<html></html>\n"})
        rules = ("pnpm/yaml-no-unused-catalog-item", "pnpm/yaml-no-duplicate-catalog-item", "format/prettier")
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: { css: true, html: true } });\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU10F, rules=rules))
            for i in range(1, len(rules) + 1):
                self.assertFalse(any("ERROR" in line for line in self.rule_lines(out, f"R-{i}")), out)

    ANTFU_ASTRO = ("10.1.0", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@2.0.1", "eslint-plugin-astro@3.2.3",
                   "astro-eslint-parser@3.2.0", "prettier-plugin-astro@0.14.1", "typescript@5.9.3")

    def test_HARN_033_H33_14_1_a_script_parsed_as_plain_text_is_no_coverage(self):
        """Breaker round 13: antfu's astro formatter lints .astro with its plain-text parser, where no astro, TypeScript
        or core rule fires: a script by its extension, but no coverage. Without the formatter the rule is healthy."""
        files = {"src/index.ts": "export const a = 1\n",
                 "src/P.astro": "---\nconst x = '<b>'\n---\n\n<div set:html={x} set:text={x}></div>\n"}
        for formatter, expect in (("true", 1), ("false", 0)):
            config = ("import antfu from '@antfu/eslint-config'\n\n"
                      f"export default antfu({{ astro: true, typescript: true, formatters: {{ astro: {formatter} }} }})\n")
            for which in self.each():
                code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU_ASTRO,
                                                 rules=("astro/no-conflict-set-directives",)))
                self.assertEqual(code, expect, (formatter, out))
                self.assertEqual(any("ERROR" in line for line in self.rule_lines(out)), bool(expect), (formatter, out))

    def test_HARN_033_H33_15_1_a_plain_parser_under_a_language_that_ignores_it_is_coverage(self):
        """Breaker round 14: antfu 10's markdown formatter puts its plain parser on .md, whose language (markdown/gfm)
        ignores the parser: markdown's rules fire there."""
        files = dict(self.ANTFU_FILES, **{"README.md": "# Doc\n\n### Skipped\n"})
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: true });\n"
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU10F, rules=("markdown/heading-increment",)))
            self.assertFalse(any("ERROR" in line for line in self.rule_lines(out)), out)

    ANTFU4F = ("9.39.5", "@antfu/eslint-config@4.19.0", "eslint-plugin-format@1.5.0", "typescript@5.9.3")

    def test_HARN_033_H33_15_2_antfu_4_s_markdown_under_its_plain_parser_is_no_coverage(self):
        """antfu 4.19 lints .md as JavaScript with its plain parser, where markdown's rules don't fire: still an error."""
        files = {"src/index.ts": "export const a = 1\n", "README.md": "# Title\n\n## A\n\n## A\n"}
        config = ("import antfu from '@antfu/eslint-config'\n\nexport default antfu({ typescript: true, formatters: { markdown: true } },\n"
                  "  { files: ['**/*.md'], rules: { 'markdown/no-duplicate-headings': 'error' } })\n")
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ANTFU4F, rules=("markdown/no-duplicate-headings",)))
            self.assertEqual(code, 1, out)
            self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), out)

    def test_HARN_033_H33_16_1_a_plugin_s_rule_under_another_language_reads_as_not_enabled(self):
        """Known limitation (breaker rounds 15 and 16, the coordinator's call): eslint-plugin-format's rule on .md
        (markdown/gfm) under antfu 10's formatters reads as not enabled, though format 2 runs there: format 1.3.1 runs
        there and checks nothing, and the doctor can't tell them apart without running the rule."""
        files = dict(self.ANTFU_FILES, **{"README.md": "# Doc\n\n* a\n"})
        config = "import antfu from '@antfu/eslint-config';\nexport default antfu({ formatters: true });\n"
        for eslint in (self.ANTFU10F, ("9.39.1", "@antfu/eslint-config@10.0.0", "eslint-plugin-format@1.3.1")):
            for which in self.each():
                code, out = self.ci(self.project(which, config, files, eslint=eslint, rules=("format/prettier",)))
                self.assertEqual(code, 1, (eslint, out))
                self.assertTrue(any("ERROR" in line for line in self.rule_lines(out)), (eslint, out))

    ORDINARY = ("9.39.5", "@eslint/js@9.39.1", "typescript-eslint@8.74.0", "typescript@5.9.3", "eslint-plugin-vue@10.5.1",
                "eslint-plugin-react@7.37.5", "eslint-plugin-unicorn@62.0.0", "@eslint/json@0.13.2", "@eslint/markdown@7.5.1",
                "@eslint/css@0.14.1", "eslint-plugin-yml@1.19.1", "eslint-plugin-jsonc@2.21.1")

    def test_HARN_033_H33_10_2_a_json_plugin_s_rule_off_for_some_vue_files_is_a_hole(self):
        """Breaker round 10: jsonc's rules lint a .vue file's <i18n> block: off for some .vue files is a hole there."""
        config = ("import vue from 'eslint-plugin-vue';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "export default [...vue.configs['flat/recommended'], ...jsonc.configs['flat/recommended-with-json'],\n"
                  "  { files: ['**/*.json', '**/*.vue'], rules: { 'jsonc/no-dupe-keys': 'error' } },\n"
                  "  { files: ['src/legacy/**'], rules: { 'jsonc/no-dupe-keys': 'off' } }];\n")
        vue = "<template>\n  <p>hi</p>\n</template>\n<script>\nexport default { name: 'A' };\n</script>\n<i18n lang=\"json\">\n{\"a\": 1}\n</i18n>\n"
        for which in self.each():
            out = self.doctor(self.project(which, config, {"src/a.js": "export const a = 1;\n", "src/App.vue": vue,
                                                           "src/legacy/Old.vue": vue.replace("'A'", "'B'"),
                                                           "locales/en.json": '{"hi": "Hi"}\n'},
                                           eslint=self.ORDINARY, rules=("jsonc/no-dupe-keys",)))
            [line] = self.rule_lines(out)
            self.assertIn("src/legacy/Old.vue", line)

    def test_HARN_033_H33_9_4_an_ordinary_many_plugin_setup_still_reads_healthy(self):
        """Core and plugin rules on .ts, .jsx and .vue scripts; json, markdown, css; jsonc's and yml's own rules on
        their parsed files: none reads as uncovered."""
        config = ("import js from '@eslint/js';\nimport tseslint from 'typescript-eslint';\nimport vue from 'eslint-plugin-vue';\n"
                  "import react from 'eslint-plugin-react';\nimport unicorn from 'eslint-plugin-unicorn';\n"
                  "import json from '@eslint/json';\nimport markdown from '@eslint/markdown';\nimport css from '@eslint/css';\n"
                  "import yml from 'eslint-plugin-yml';\nimport jsonc from 'eslint-plugin-jsonc';\n"
                  "const code = ['**/*.{js,mjs,ts,jsx,vue}'];\n"
                  "export default [\n"
                  "  { files: code, ...js.configs.recommended },\n"
                  "  ...tseslint.configs.recommended.map((c) => ({ files: code, ...c })),\n"
                  "  ...vue.configs['flat/recommended'].map((c) => ({ files: ['**/*.vue'], ...c })),\n"
                  "  { files: ['**/*.vue'], languageOptions: { parserOptions: { parser: tseslint.parser } } },\n"
                  "  { files: ['**/*.jsx'], ...react.configs.flat.recommended, settings: { react: { version: '18.3' } } },\n"
                  "  { files: code, ...unicorn.configs.recommended },\n"
                  "  { files: ['**/*.json'], ignores: ['package.json'], plugins: { json }, language: 'json/json', ...json.configs.recommended },\n"
                  "  ...markdown.configs.recommended,\n"
                  "  { files: ['**/*.css'], plugins: { css }, language: 'css/css', ...css.configs.recommended },\n"
                  "  ...yml.configs['flat/recommended'],\n"
                  "  ...jsonc.configs['flat/recommended-with-json'].map((c) => ({ files: ['package.json'], ...c })),\n"
                  "  { files: code, rules: { 'no-console': 'error' } },\n"
                  "];\n")
        rules = ("no-console", "@typescript-eslint/no-explicit-any", "vue/no-unused-vars", "react/jsx-key", "unicorn/filename-case",
                 "json/no-duplicate-keys", "markdown/no-invalid-label-refs", "css/no-empty-blocks", "yml/no-empty-key",
                 "jsonc/no-dupe-keys")
        files = {"src/a.ts": "export const a: number = 1;\n", "src/b.js": "export const b = 1;\n",
                 "src/c.vue": "<template><p>{{ c }}</p></template>\n<script setup lang=\"ts\">\nconst c = 1;\n</script>\n",
                 "src/d.jsx": "export const d = <p />;\n", "data.json": '{"a": 1}\n', "package.json": '{"name": "x"}\n',
                 "README.md": "# Doc\n", "s.css": "a { color: red; }\n", "ci.yml": "a: 1\n"}
        for which in self.each():
            code, out = self.ci(self.project(which, config, files, eslint=self.ORDINARY, rules=rules))
            self.assertEqual(code, 0, out)
            for i in range(1, len(rules) + 1):
                self.assertEqual(self.rule_lines(out, f"R-{i}"), [], out)

    # --- Where no project code may run: the base's judge, the plugin's hooks, --brief -------------------------

    def canary(self) -> str:
        return ("import { writeFileSync } from 'node:fs';\nwriteFileSync('ran', 'the config ran');\n"
                "export default [{ rules: { 'no-console': 'off' } }];\n")

    def test_HARN_002_the_base_s_judge_runs_no_project_code(self):
        """CI's judge runs the base's doctor from .git/keelokit-judge before any code of the pull request (ESC-424/426)."""
        for which in self.each():
            root = self.project(which, self.canary())
            judge = root / ".git/keelokit-judge"
            shutil.copytree(root / ".keelokit/bin", judge)
            out = self.doctor(root, "--ci", script=judge / "doctor.py")
            self.assertFalse((root / "ran").exists(), "the judge ran the project's eslint config")
            self.assertEqual(self.rule_lines(out), [], out)
            self.assertIn("warn  lint enforcers not checked (R-1): this copy of the doctor runs no project code", out)

    def test_HARN_002_the_plugin_s_hooks_run_no_project_code(self):
        """The plugin's hooks run their own doctor with --root (HARN-004): opening a repo runs none of its code."""
        for which in self.each():
            root = self.project(which, self.canary())
            out = self.doctor(root, "--root", str(root), script=DOCTORS[which])
            self.assertFalse((root / "ran").exists(), "the plugin's doctor ran the project's eslint config")
            self.assertEqual(self.rule_lines(out), [], out)
            self.doctor(root, "--root", str(root), "--brief", script=DOCTORS[which])
            self.assertFalse((root / "ran").exists())

    def test_HARN_002_brief_runs_no_project_code(self):
        for which in self.each():
            root = self.project(which, self.canary())
            self.doctor(root, "--brief")
            self.assertFalse((root / "ran").exists(), "--brief (SessionStart) ran the project's eslint config")
            self.doctor(root)
            self.assertTrue((root / "ran").exists(), "fixture: the full report resolves the config")


class TemplateDoctorLintTest(LintEnforcer, unittest.TestCase):
    WHICH = "template"


class RepoDoctorLintTest(LintEnforcer, unittest.TestCase):
    WHICH = "repo"


if __name__ == "__main__":
    unittest.main()
