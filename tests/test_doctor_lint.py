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
                                              "apps/web/b.js": "console.log(1);\n"}, eslint=self.RC_ESLINT)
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
                                              "apps/web/x.js": "console.log(1);\n"}, eslint=self.RC_ESLINT)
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
                "scripts/.eslintrc.json": '{"env": {"node": true}}\n'}, eslint=self.RC_ESLINT)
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
                "src/a.js": "export {};\n"}, eslint=self.RC_ESLINT)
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
                "src/a.js": "export {};\n"}, eslint=self.RC_ESLINT)
            code, out = self.ci(root)
            self.assertEqual(code, 0, out)
            self.assertIn("enabled for no file in the repository yet (apps/**/*.ts)", out)

    def test_HARN_002_B5_4_an_eslintrc_json_with_comments_is_read(self):
        rc = ('{\n  /* the house rules */\n  "root": true, // only this one\n  "rules": {"no-console": "error"},\n'
              '  "overrides": [{"files": ["apps/**/*.ts"], "rules": {"no-debugger": "error"}}]\n}\n')
        for which in self.each():
            root = self.project(which, None, {".eslintrc.json": rc, "src/a.js": "export {};\n"}, eslint=self.RC_ESLINT,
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
                "src/.eslintrc.json": '{"root": true}\n', "src/a.test.js": "console.log(1);\n"}, eslint=self.RC_ESLINT)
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
                "test/fixtures/bad/.eslintrc.json": "{ broken\n", "src/a.js": "export {};\n"}, eslint=self.RC_ESLINT)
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

    # --- Breaker round 11 (past the cap, by Leo's call: ESC-1075, ESC-1076) ---------------------------------------

    def test_HARN_002_S1_a_listed_file_gone_from_disk_that_a_processor_claims_is_no_unresolved_config(self):
        """ESC-1075: git still lists docs/old.md (deleted or moved without `git rm`); the probe pass threw NoFilesFound
        and every rule read as "couldn't resolve"."""
        config = ("import markdown from '@eslint/markdown';\n"
                  "export default [{ rules: { 'no-console': 'error' } }, ...markdown.configs.processor];\n")
        old = "# Old\n\n```js\nexport const b = 1;\n```\n"
        for which in self.each():
            for name in ("deleted", "moved"):
                with self.subTest(which=which, case=name):
                    root = self.project(which, config, {"src/a.js": "export const a = 1;\n", "docs/old.md": old},
                                        eslint=self.MARKDOWN)
                    self.assertEqual(self.rule_lines(self.doctor(root)), [], "fixture: healthy before the file goes")
                    if name == "deleted":
                        (root / "docs/old.md").unlink()
                    else:
                        (root / "docs/old.md").rename(root / "docs/new.md")
                    listed = subprocess.run(["git", "ls-files"], cwd=root, env=self.env(), capture_output=True,
                                            text=True, check=True).stdout.splitlines()
                    self.assertIn("docs/old.md", listed, "fixture: git still lists the missing file")
                    out = self.doctor(root)
                    self.assertNotIn("couldn't resolve", out)
                    self.assertEqual(self.rule_lines(out), [], out)

    VUE = ("9.39.5", "@eslint/js@9.39.1", "typescript-eslint@8.74.0", "typescript@5.9.3", "eslint-plugin-vue@10.5.1",
           "eslint-plugin-react@7.37.5", "eslint-plugin-unicorn@62.0.0", "@eslint/json@0.13.2", "@eslint/markdown@7.5.1",
           "@eslint/css@0.14.1", "eslint-plugin-yml@1.19.1", "eslint-plugin-jsonc@2.21.1")  # tests/test_doctor_lint_presets.py's ORDINARY

    def test_HARN_002_S1_a_listed_vue_file_gone_from_disk_is_no_unresolved_config(self):
        """ESC-1075 with eslint-plugin-vue's processor on .vue files."""
        config = ("import vue from 'eslint-plugin-vue';\n"
                  "export default [...vue.configs['flat/recommended'], { rules: { 'no-console': 'error' } }];\n")
        comp = "<template>\n  <p>hi</p>\n</template>\n<script>\nexport default { name: 'Old' };\n</script>\n"
        for which in self.each():
            root = self.project(which, config, {"src/a.js": "export const a = 1;\n", "src/Old.vue": comp}, eslint=self.VUE)
            self.assertEqual(self.rule_lines(self.doctor(root)), [], "fixture: healthy before the file goes")
            (root / "src/Old.vue").unlink()
            out = self.doctor(root)
            self.assertNotIn("couldn't resolve", out)
            self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_S3_yarn_plug_n_play_is_named_as_unsupported(self):
        """ESC-1076: a Yarn PnP project has no node_modules/eslint, and installing the dependencies changes nothing."""
        files = {"src/a.js": "export const a = 1;\n", ".pnp.cjs": "#!/usr/bin/env node\n/* stub of Yarn's PnP runtime */\n",
                 "package.json": '{"name": "p", "private": true, "packageManager": "yarn@4.5.0"}\n'}
        for which in self.each():
            out = self.doctor(self.project(which, "export default [{ rules: { 'no-console': 'error' } }];\n", files,
                                           eslint=False))
            [line] = self.rule_lines(out)
            self.assertIn("ERROR rule R-1: couldn't resolve the ESLint config (", line)
            self.assertIn("Plug'n'Play", line)
            self.assertIn("nodeLinker: node-modules", line)
            self.assertNotIn("install the project's dependencies", line)

    # --- Breaker round 12 (past the cap, by Leo's call: ESC-1086, fail-safe) -------------------------------------

    OLD_ESLINT = "8.56.0"  # 8.23 to 8.56: no loadESLint, yet the CLI uses eslint.config.js when it exists

    def assert_old_eslint_flat_config_unsupported(self, out: str) -> None:
        lines = self.rule_lines(out)
        self.assertEqual(len(lines), 1, out)
        line = lines[0]
        self.assertIn("ERROR rule R-1: couldn't resolve the ESLint config (", line)
        self.assertIn("8.57", line)
        self.assertIn("flat config", line)

    def test_HARN_002_S3_eslint_before_8_57_with_a_flat_config_and_a_leftover_eslintrc_is_unsupported(self):
        """ESC-1086 repro A: the doctor asked the eslintrc class (rule on) while that CLI reads eslint.config.js (rule
        off): a false pass."""
        files = {"eslint.config.js": "module.exports = [{ rules: { 'no-console': 'off' } }];\n",
                 ".eslintrc.json": '{ "root": true, "rules": { "no-console": "error" } }\n',
                 "src/a.js": "console.log(1);\n"}
        for which in self.each():
            out = self.doctor(self.project(which, None, files, eslint=self.OLD_ESLINT))
            self.assert_old_eslint_flat_config_unsupported(out)

    def test_HARN_002_S3_eslint_before_8_57_with_only_a_flat_config_is_unsupported(self):
        """ESC-1086 repro B: a flat config alone read as "No ESLint configuration found"."""
        files = {"eslint.config.js": "module.exports = [{ rules: { 'no-console': 'error' } }];\n",
                 "src/a.js": "console.log(1);\n"}
        for which in self.each():
            out = self.doctor(self.project(which, None, files, eslint=self.OLD_ESLINT))
            self.assert_old_eslint_flat_config_unsupported(out)

    def test_HARN_002_S1_eslint_before_8_57_with_only_an_eslintrc_is_still_read(self):
        """ESC-1086 guard: without a flat config, ESLint 8.56 keeps today's eslintrc reading."""
        files = {".eslintrc.json": '{ "root": true, "rules": { "no-console": "error" } }\n', "src/a.js": "console.log(1);\n"}
        for which in self.each():
            out = self.doctor(self.project(which, None, files, eslint=self.OLD_ESLINT))
            self.assertNotIn("couldn't resolve", out)
            self.assertEqual(self.rule_lines(out), [], out)

    # --- Breaker round 13 (by Leo's call: ESC-1092, eslintrc mode before 8.57) ------------------------------------

    # `ESLint.configType` exists from 8.57 on. Before it, with no loadESLint and no flat config (29da6aa's check), the
    # doctor reads in eslintrc mode exactly as 8.57 in eslintrc mode does: each check below holds on both versions.
    RC_ESLINT = "8.57.1"  # the eslintrc-mode tests above run on this; the round 13 check runs them on OLD_ESLINT too
    RC_TESTS = ("test_HARN_002_B2_5_an_eslintrc_cascade_that_drops_the_rule_is_a_hole",
                "test_HARN_002_B3_2_a_package_json_eslintconfig_in_the_cascade_governs",
                "test_HARN_002_B3_4_an_eslintrc_that_is_not_root_governs_nothing_of_its_own",
                "test_HARN_002_B4_4_an_eslintrc_override_for_files_that_do_not_exist_yet_is_a_warning",
                "test_HARN_002_B5_3_an_eslintrc_extends_s_overrides_are_read",
                "test_HARN_002_B5_4_an_eslintrc_json_with_comments_is_read",
                "test_HARN_002_B6_1_an_eslintrc_override_matches_base_names_as_eslint_does",
                "test_HARN_002_B6_5_an_eslintrc_eslint_never_loads_is_not_read")

    def test_HARN_002_S2_eslint_before_8_57_passes_every_eslintrc_test_8_57_passes(self):
        """ESC-1092: cascade holes and future scopes were lost on 8.56 (the flat path)."""
        for name in self.RC_TESTS:
            with self.subTest(name):
                self.RC_ESLINT = self.OLD_ESLINT
                try:
                    getattr(self, name)()
                finally:
                    del self.RC_ESLINT

    def house_plugin(self, root: Path, version: str) -> None:
        """node_modules: the cached ESLint's packages linked one by one, beside a local eslint-plugin-house (no-x)."""
        modules = root / "node_modules"
        modules.mkdir()
        for entry in eslint_modules(version).iterdir():
            (modules / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
        self.put(root, "node_modules/eslint-plugin-house/package.json",
                 '{"name": "eslint-plugin-house", "version": "1.0.0", "main": "index.js"}\n')
        self.put(root, "node_modules/eslint-plugin-house/index.js",
                 "module.exports = { rules: { 'no-x': { meta: { type: 'problem' }, create: () => ({}) } } };\n")

    def test_HARN_002_S1_eslint_before_8_57_reads_an_eslintrc_beside_a_package_json_naming_eslint(self):
        """ESC-1092 (a): package.json names "eslint ", goes to the probe, whose flat options ESLint 8.56 refuses."""
        files = {".eslintrc.json": '{"root":true,"rules":{"no-console":"error"}}\n',
                 "package.json": '{"scripts":{"lint":"eslint ."}}\n', "src/a.js": "console.log(1);\n"}
        for which in self.each():
            for version in (self.RC_ESLINT, self.OLD_ESLINT):
                with self.subTest(version=version):
                    out = self.doctor(self.project(which, None, files, eslint=version))
                    self.assertNotIn("couldn't resolve", out)
                    self.assertEqual(self.rule_lines(out), [], out)

    def test_HARN_002_S2_eslint_before_8_57_counts_only_the_scripts_an_eslintrc_lints(self):
        """ESC-1092 (b): a plugin rule off for every script read as enforced on 8.56, README.md counting as linted."""
        rc = ('{"root":true,"plugins":["house"],"rules":{"house/no-x":"error"},'
              '"overrides":[{"files":["*.js"],"rules":{"house/no-x":"off"}}]}\n')
        files = {".eslintrc.json": rc, "src/a.js": "export {};\n", "src/b.js": "export {};\n", "README.md": "# Doc\n"}
        for which in self.each():
            for version in (self.RC_ESLINT, self.OLD_ESLINT):
                with self.subTest(version=version):
                    root = self.project(which, None, files, eslint=False, rules=("house/no-x",))
                    self.house_plugin(root, version)
                    code, out = self.ci(root)
                    self.assertEqual(code, 1, out)
                    self.assertEqual(self.rule_lines(out),
                                     ["  ERROR rule R-1: lint rule 'house/no-x' is not enabled for any file ESLint lints"])

    def test_HARN_002_S2_eslint_before_8_57_reports_an_eslintrc_cascade_hole(self):
        """ESC-1092 (c): a nested `root: true` .eslintrc that drops the rule read as no hole on 8.56."""
        files = {".eslintrc.json": '{"root": true, "rules": {"no-console": "error"}}\n', "src/a.js": "export {};\n",
                 "apps/web/.eslintrc.json": '{"root": true}\n', "apps/web/b.js": "console.log(1);\n"}
        for which in self.each():
            for version in (self.RC_ESLINT, self.OLD_ESLINT):
                with self.subTest(version=version):
                    out = self.doctor(self.project(which, None, files, eslint=version))
                    self.assertEqual(self.rule_lines(out),
                                     ["  warn  rule R-1: lint rule 'no-console' is not set for 1 of 2 files ESLint lints, "
                                      "under another config (apps/web/.eslintrc.json): apps/web/b.js"])

    def test_HARN_002_S2_eslint_before_8_57_reports_a_comment_hole_under_an_eslintrc(self):
        """ESC-1092: a configuration comment names "eslint ", so the file went to the probe and 8.56 refused it."""
        files = {".eslintrc.json": '{"root": true, "rules": {"no-console": "error"}}\n', "src/a.js": "export {};\n",
                 "src/c.js": "/* eslint no-console: 'off' */\nconsole.log(1);\n"}
        for which in self.each():
            for version in (self.RC_ESLINT, self.OLD_ESLINT):
                with self.subTest(version=version):
                    out = self.doctor(self.project(which, None, files, eslint=version))
                    self.assertEqual(self.rule_lines(out),
                                     ["  warn  rule R-1: lint rule 'no-console' is turned off for 1 of 2 files ESLint "
                                      "lints: src/c.js (by a comment in the file)"])

    # --- Breaker round 14 (by Leo's call: ESC-1007, ESLint before 8.50 in eslintrc mode is named unsupported) ------

    # ESLint 8.0 to 8.49 has no SourceCode#applyInlineConfig: a script holding "eslint " goes to the probe pass, which
    # can't say which configuration comments apply. The line names the version limit instead of a bare probe error.
    NO_INLINE_ESLINT = ("8.49.0", "8.0.0")
    ESC_1007 = {".eslintrc.json": '{"root":true,"env":{"node":true},"rules":{"no-console":"error"}}\n',
               "lint-staged.config.js": "module.exports = { '*.js': 'eslint --fix' };\n", "src/b.js": "var b = 2;\n"}

    def test_HARN_002_S3_eslint_before_8_50_in_eslintrc_mode_with_a_file_naming_eslint_is_unsupported(self):
        """ESC-1007: every rule read "couldn't resolve" with "this ESLint does not say which configuration comments it
        applies", where `eslint .` passes."""
        for which in self.each():
            for version in self.NO_INLINE_ESLINT:
                with self.subTest(version=version):
                    lines = self.rule_lines(self.doctor(self.project(which, None, self.ESC_1007, eslint=version)))
                    self.assertEqual(len(lines), 1, lines)
                    self.assertIn("ERROR rule R-1: couldn't resolve the ESLint config (", lines[0])
                    self.assertIn("8.50", lines[0])
                    self.assertIn("8.57", lines[0])
                    self.assertNotIn("does not say which configuration comments", lines[0])

    def test_HARN_002_S1_eslint_8_50_in_eslintrc_mode_with_a_file_naming_eslint_is_read(self):
        """ESC-1007 guard: 8.50 has applyInlineConfig, the same project is healthy."""
        for which in self.each():
            out = self.doctor(self.project(which, None, self.ESC_1007, eslint="8.50.0"))
            self.assertNotIn("couldn't resolve", out)
            self.assertEqual(self.rule_lines(out), [], out)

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
