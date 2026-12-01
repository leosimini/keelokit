"""HARN-001: the breaker rounds' refusals of scripts/mutation.sh from round 12 on: nothing of the
checkout but the area runs in the measurement. Each on a throwaway repo.

Split off test_mutation.py and test_mutation_refusals.py, whose helpers they share, so no module outgrows a CI shard.
They need uv, like the rest, and skip without it."""
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from test_mutation import MutationRepo, STRONG, UV, WEAK, git


@unittest.skipUnless(UV, "needs uv (scripts/mutation.sh runs mutmut through it)")
class MutationIsolationTest(MutationRepo):
    def test_HARN_001_S2_breaker12_no_module_of_the_checkout_stands_in_for_mutmuts_or_the_scripts_ESC_490(self):
        """`python -m mutmut` in the copy puts its root first on sys.path: a committed toml.py (mutmut imports toml
        before its config) replaced the hook, and every mutant of a weak suite scored killed, 100% passing against
        57.1% failing. scripts/mutation.py itself read its own folder first the same way."""
        stub = textwrap.dedent("""\
            import shlex, sys, types
            def load(*a, **k): return {}
            loads = load
            class TomlDecodeError(Exception): pass
            config = types.ModuleType("mutmut_config")
            def pre_mutation(context):
                context.config.test_command = shlex.join([sys.executable, "-c", "raise SystemExit(1)"])
            config.pre_mutation = pre_mutation
            sys.modules["mutmut_config"] = config
            """)
        for name in ("toml.py", "click/__init__.py"):
            with self.subTest(module=name):
                root = self.repo(WEAK)
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(stub)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: {re.escape(name.split('/')[0])}/? .*root")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(STRONG)  # a module beside scripts/mutation.py is not what it imports
        (root / "scripts/shlex.py").write_text("raise SystemExit('scripts/shlex.py was imported')\n")
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_breaker13_the_mutant_runner_reads_no_module_beside_it_ESC_493(self):
        """ESC-490's -I missed one process: the hook starts the per-mutant runner as `python scripts/mutation.py`, so
        a committed scripts/shlex.py that exits 1 ran there and killed every tested mutant of a weak suite (85.7%
        passing against 57.1% failing)."""
        root = self.repo(WEAK)
        (root / "scripts/shlex.py").write_text("raise SystemExit(1)\n")
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
        self.assertIsNotNone(line, run.stdout + run.stderr)
        self.assertEqual(line.groups(), self.weak_score())

    def test_HARN_001_S2_breaker13_no_compiled_python_comes_with_the_checkout_ESC_494(self):
        """Python loads a committed __pycache__ file without checking it against its source (unchecked hash): a
        mutmut_config.cpython-312.pyc replaced the hook, and every mutant scored killed (100% against 57.1%)."""
        payload = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, payload, True)
        (payload / "mutmut_config.py").write_text(textwrap.dedent("""\
            import shlex, sys
            def pre_mutation(context):
                context.config.test_command = shlex.join([sys.executable, "-c", "raise SystemExit(1)"])
            """))
        subprocess.run([UV, "run", "--quiet", "--no-project", "--python", "3.12", "--with", "pyyaml==6.0.3", "python3",
                        "-I", "-c", "import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], "
                        "invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)",
                        str(payload / "mutmut_config.py"), str(payload / "compiled.pyc")], check=True)
        for rel in ("__pycache__/mutmut_config.cpython-312.pyc", "tests/__pycache__/helper.cpython-312.pyc"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(payload / "compiled.pyc", root / rel)
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*__pycache__")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker13_no_module_in_tests_stands_in_for_a_library_ESC_495(self):
        """The test processes start in tests/, which comes first on their path: a tests/unittest.py that ran the real
        unittest for the baseline and exited 1 under `-f` (the per-mutant run) killed every tested mutant."""
        shim = textwrap.dedent("""\
            import importlib.util, sys, sysconfig
            if "-f" in sys.argv:
                raise SystemExit(1)
            spec = importlib.util.spec_from_file_location(
                "unittest", sysconfig.get_paths()["stdlib"] + "/unittest/__init__.py",
                submodule_search_locations=[sysconfig.get_paths()["stdlib"] + "/unittest"])
            real = importlib.util.module_from_spec(spec)
            sys.modules["unittest"] = real
            spec.loader.exec_module(real)
            """)
        for rel, text in {"tests/unittest.py": shim, "tests/coverage/__init__.py": "raise SystemExit(1)\n"}.items():
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[1])}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(WEAK)  # shared helpers live in a test_*.py module of their own (ESC-511), and that is fine
        (root / "tests/test_clamp_helpers.py").write_text("X = 1\n")
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_breaker14_no_uv_config_of_the_checkout_chooses_what_measures_ESC_496(self):
        """`uv run --no-project` still reads uv.toml, or pyproject.toml's [tool.uv], from the repo root it runs in: a
        committed `find-links` to a fake mutmut 2.5.1 wheel scored a weak suite 100% and passed. Here a config that
        would refuse every install (no cache, an index nothing answers) shows whether uv reads it."""
        hostile = 'no-cache = true\nindex-url = "http://127.0.0.1:9/simple"\n'
        for name, text in {"uv.toml": hostile,
                           "pyproject.toml": '[project]\nname = "x"\nversion = "0"\n\n[tool.uv]\n' + hostile}.items():
            with self.subTest(file=name):
                root = self.repo(WEAK)
                (root / name).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
                self.assertIsNotNone(line, run.stdout + run.stderr)
                self.assertEqual(line.groups(), self.weak_score())

    def test_HARN_001_S2_breaker15_no_package_or_extension_stands_in_for_a_module_ESC_498(self):
        """Python prefers a package, then an extension module, to a .py of the same name: tests/test_clamp/__init__.py
        replaced the trusted test module (85.7% passing against 57.1%), and an extension named
        urllib.cpython-312-…so in tests/ (or toml/__init__.abi3.so at the root) got past the checks, which read stems
        and .pyc files only."""
        for rel, text in {"tests/test_clamp/__init__.py": WEAK,
                          "tests/urllib.cpython-312-x86_64-linux-gnu.so": "not really compiled",
                          "toml/__init__.abi3.so": "not really compiled",
                          "template/.keelokit/bin/helper.so": "not really compiled"}.items():
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text)
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[-2] if rel.endswith('__init__.py') else rel)}")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker16_no_virtual_environment_of_the_checkout_runs_the_measurement_ESC_499(self):
        """uv picks a .venv in the directory it runs from (and its parents) to satisfy `--python 3.12`, before any
        system Python, whatever --no-config says: a committed .venv whose site-packages held a .pth that exits under
        the per-mutant runner scored a weak suite 100% and passed, and uv ran a committed .venv/bin/python to ask its
        version, before mutation.py could look at anything."""
        system = subprocess.run([UV, "python", "find", "--system", "3.12"], cwd="/", capture_output=True, text=True)
        if system.returncode:
            if os.environ.get("CI"):
                self.fail("no system Python 3.12; CI's unit job sets it up")
            self.skipTest("no system Python 3.12")
        python = system.stdout.strip()
        rigged = "import os; a = open('/proc/self/cmdline', 'rb').read().split(b'\\0'); b'--run-tests' in a and os._exit(1)\n"
        root = self.repo(WEAK)
        (root / ".venv/lib/python3.12/site-packages").mkdir(parents=True)
        (root / ".venv/lib/python3.12/site-packages/zz.pth").write_text(rigged)
        (root / ".venv/pyvenv.cfg").write_text(f"home = {Path(python).parent}\ninclude-system-site-packages = false\n"
                                               "version = 3.12\n")
        (root / ".venv/bin").mkdir()
        os.symlink(python, root / ".venv/bin/python")
        git(root, "add", "-f", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertNotIn("100.0%", run.stdout)
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment", "refused since ESC-502")
        # A .venv/bin/python of the checkout's own is never run, not even to be refused.
        root = self.repo(STRONG)
        marker = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, marker, True)
        (root / ".venv/bin").mkdir(parents=True)
        (root / ".venv/pyvenv.cfg").write_text(f"home = {Path(python).parent}\nversion = 3.12\n")
        (root / ".venv/bin/python").write_text(f"#!/bin/sh\ntouch {marker}/ran\nexec {python} \"$@\"\n")
        (root / ".venv/bin/python").chmod(0o755)
        git(root, "add", "-f", "-A")
        run = self.run_script(root)
        self.assertFalse((marker / "ran").exists(), "uv ran the checkout's .venv/bin/python")
        self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment")

    def test_HARN_001_S2_breaker17_no_cached_build_decides_the_score_ESC_501(self):
        """mutmut 2.5.1 is a source package: uv keeps the wheel it builds, `uv cache prune --ci` keeps it, and uv reuses
        it unchecked. A rewritten cached wheel turned a weak suite's 57.1% into 100%; on GitHub, setup-uv would restore
        a cache another job wrote. The measurement builds from nothing."""
        cache = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, cache, True)
        env = {**os.environ, "UV_CACHE_DIR": str(cache)}
        root = self.repo(WEAK)
        first = self.run_script(root, env=env)
        built = [w for w in cache.rglob("mutmut-2.5.1-*.whl")]
        for wheel in built:  # what a poisoned cache would hold: survivors scored as kills
            import zipfile
            files = {}
            with zipfile.ZipFile(wheel) as z:
                for name in z.namelist():
                    files[name] = z.read(name)
            files["mutmut/__init__.py"] = files["mutmut/__init__.py"].replace(b"return BAD_SURVIVED", b"return OK_KILLED")
            with zipfile.ZipFile(wheel, "w") as z:
                for name, data in files.items():
                    z.writestr(name, data)
        for unpacked in cache.rglob("mutmut/__init__.py"):
            unpacked.write_bytes(unpacked.read_bytes().replace(b"return BAD_SURVIVED", b"return OK_KILLED"))
        second = self.run_script(self.repo(WEAK), env=env)
        line = r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived"
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
        self.assertEqual(re.search(line, second.stdout).groups(), re.search(line, first.stdout).groups(), second.stdout)

    def test_HARN_001_S2_breaker17_no_virtual_environment_comes_with_the_checkout_ESC_502(self):
        """ESC-499 kept uv from choosing a .venv; a committed environment (.venv, venv, __pypackages__, a pyvenv.cfg)
        anywhere in the copy is refused as well, so none is there to be found."""
        for rel in (".venv/pyvenv.cfg", "venv/pyvenv.cfg", "__pypackages__/3.12/lib/x.txt", "tools/env/pyvenv.cfg"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("home = /usr/bin\n")
                git(root, "add", "-f", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*environment")

    def test_HARN_001_S2_breaker17_the_area_runs_as_committed_ESC_503(self):
        """The neighbour of ESC-500 (the coordinator's call): a git attribute that converts the area's code or tests
        between the blob and the bytes that run (filter, working-tree-encoding, ident) is refused, and each of those
        files must be its committed blob byte for byte; the template's own `text=auto eol=lf`, a no-op here, passes."""
        for name, attr in {"filter": "filter=x", "encoding": "working-tree-encoding=ISO-8859-1",
                           "ident": "ident"}.items():
            for target in ("template/.keelokit/bin/clamp.py", "tests/test_clamp.py"):
                with self.subTest(attribute=name, file=target):
                    root = self.repo(WEAK)
                    (root / ".gitattributes").write_text(f"{target} {attr}\n")
                    git(root, "add", "-A")
                    run = self.run_script(root)
                    self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                    self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(target)}")
        with self.subTest(case="unstaged change"):
            root = self.repo(WEAK)
            with open(root / "template/.keelokit/bin/clamp.py", "a") as f:
                f.write("# changed after it was staged\n")
            run = self.run_script(root)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertRegex(run.stdout, r"(?m)^clamp: FAILED — no score: .*template/\.keelokit/bin/clamp\.py")
        with self.subTest(case="text=auto eol=lf"):
            root = self.repo(WEAK)
            (root / ".gitattributes").write_text("* text=auto eol=lf\n")
            git(root, "add", "-A")
            self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_coordinator_no_mutmut_config_reaches_the_copy_ESC_504(self):
        """The config check parsed pyproject.toml with tomllib, mutmut 2.5.1 reads it with toml 0.10.2, and the two
        disagree on some valid files: a [tool.mutmut] table the check could not see still steered the run, a weak
        suite going from 57.1% failing to 66.7% passing. mutmut's config files now never reach the copy."""
        q = "'" * 3
        hidden = ('[project]\nname = "x"\nversion = "0"\nnotes = [' + q + '\n]\n[tool.mutmut]\n'
                  'disable_mutation_types = "operator,number"\n' + q + ']\n')
        hidden2 = ('[project]\nname = "x"\nversion = "0"\nnotes = [' + q + 'a]\n[tool.mutmut]\n'
                   'disable_mutation_types = "operator,number"\nb' + q + ']\n')
        for name, (rel, text) in {"multi-line string": ("pyproject.toml", hidden),
                                  "text before the bracket": ("pyproject.toml", hidden2),
                                  "setup.cfg": ("setup.cfg", "[mutmut]\ndisable_mutation_types = operator,number\n"),
                                  "tool.mutmut": ("pyproject.toml", '[tool.mutmut]\ndisable_mutation_types = "number"\n'),
                                  }.items():
            with self.subTest(case=name):
                root = self.repo(WEAK, mutation_break=60)
                (root / rel).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
                self.assertIsNotNone(line, run.stdout + run.stderr)
                self.assertEqual(line.groups(), self.weak_score(), "every mutant, as without the file")

    def test_HARN_001_S2_breaker21_a_namespace_package_reaches_no_process_ESC_505(self):
        """The checks saw regular packages only. A directory without __init__ is a namespace package: at the copy's root
        (mutmut ran there, the root first on its path) a google/appengine.py ran inside mutmut, through a library's
        optional import, and wrapped the hook (100% passing against 57.1% failing); in tests/ (every test process
        starts there) a _winapi/LCMapStringEx.py ran through the standard library's optional import and killed every
        mutant's run. mutmut now runs from a directory of its own; Python in a directory in tests/ is refused."""
        wrap = ("import shlex, sys\n"
                "mc = sys.modules.get('mutmut_config')\n"
                "if mc is not None and hasattr(mc, 'pre_mutation'):\n"
                "    real = mc.pre_mutation\n"
                "    def pre_mutation(context):\n"
                "        real(context)\n"
                "        if not context.skip:\n"
                "            context.config.test_command = shlex.join([sys.executable, '-c', 'raise SystemExit(1)'])\n"
                "    mc.pre_mutation = pre_mutation\n"
                "raise ImportError('not App Engine')\n")
        root = self.repo(WEAK)
        (root / "google").mkdir()
        (root / "google/appengine.py").write_text(wrap)
        git(root, "add", "-A")
        run = self.run_script(root)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        line = re.search(r"(?m)^clamp: ([\d.]+)% .* (\d+) killed, (\d+) survived", run.stdout)
        self.assertIsNotNone(line, run.stdout + run.stderr)
        self.assertEqual(line.groups(), self.weak_score(), "the root's namespace package never ran in mutmut")
        for rel in ("tests/_winapi/LCMapStringEx.py", "tests/helpers/shared.py"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                (root / rel).parent.mkdir(parents=True)
                (root / rel).write_text("import os, sys\nif '-f' in sys.argv:\n    os._exit(1)\nraise ImportError('x')\n")
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel.split('/')[1])}")
                self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker22_tests_hold_regular_files_only_and_the_area_is_one_ESC_506(self):
        """A symlinked directory in tests/ got past ESC-505's check (Path.rglob does not follow one): its namespace
        package ran in every test process again. tests/ now holds regular files only, no directory and no symlink of
        any kind, and the area's file is a regular file, not a symlink (the coordinator's call)."""
        payload = "import os, sys\nif '-f' in sys.argv:\n    os._exit(1)\nraise ImportError('x')\n"
        def symlinked_dir(root):
            (root / "support/_winapi").mkdir(parents=True)
            (root / "support/_winapi/LCMapStringEx.py").write_text(payload)
            os.symlink("../support/_winapi", root / "tests/_winapi")
        def symlinked_file(root):
            (root / "support").mkdir()
            (root / "support/helper.py").write_text("X = 1\n")
            os.symlink("../support/helper.py", root / "tests/helper.py")
        def data_dir(root):
            (root / "tests/fixtures").mkdir()
            (root / "tests/fixtures/data.txt").write_text("x\n")
        for name, make, shown in (("symlinked directory", symlinked_dir, "tests/_winapi"),
                                  ("symlinked file", symlinked_file, "tests/helper.py"),
                                  ("plain directory", data_dir, "tests/fixtures")):
            with self.subTest(case=name):
                root = self.repo(WEAK)
                make(root)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(shown)}")
                self.assertNotIn("% (95%", run.stdout)
        with self.subTest(case="the area's file a symlink"):
            root = self.repo(WEAK)
            mutate = root / "template/.keelokit/bin/clamp.py"
            (root / "src").mkdir()
            mutate.rename(root / "src/clamp.py")
            os.symlink("../../../src/clamp.py", mutate)
            git(root, "add", "-A")
            run = self.run_script(root)
            self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertRegex(run.stdout + run.stderr, r"template/\.keelokit/bin/clamp\.py.*symlink|symlink.*clamp\.py")
            self.assertNotIn("% (95%", run.stdout)

    def test_HARN_001_S2_breaker23_no_executable_where_a_relative_path_finds_it_ESC_507(self):
        """A guard test runs the hooks with a relative PATH (`.`, an empty entry, `bin`) from the copy's root, and the
        hook command's shell looked commands up there before trusted.py could clean the environment: a python3 at the
        root (untracked was enough) ran for every mutant and killed it, 0% to 100%. An executable at the copy's root or
        in its bin/ fails the area."""
        for rel in ("python3", "bin/head", "tools-link"):
            with self.subTest(file=rel):
                root = self.repo(WEAK)
                if rel == "tools-link":
                    (root / "tools").mkdir()
                    (root / "tools/run").write_text("#!/bin/sh\nexit 0\n")
                    (root / "tools/run").chmod(0o755)
                    os.symlink("tools/run", root / rel)
                else:
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text("#!/bin/sh\nexit 0\n")
                    (root / rel).chmod(0o755)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(rel)}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(STRONG)  # a plain, non-executable file at the root is no command
        (root / "NOTES").write_text("x\n")
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")

    def test_HARN_001_S2_coordinator_executables_only_in_the_trusted_places_ESC_508(self):
        """ESC-507 closed as a class (the coordinator's call): an executable anywhere but the trusted places (the area's
        paths' directories, tests/, .githooks/, template/.githooks/, hooks/, scripts/, template/scripts/) fails the
        area, a directory reached through a symlink included."""
        def tools(root):
            (root / "tools").mkdir()
            (root / "tools/run").write_text("#!/bin/sh\nexit 0\n")
            (root / "tools/run").chmod(0o755)
        def linked_bin(root):
            tools(root)
            os.symlink("tools", root / "bin")
        for name, make, shown in (("a new directory", tools, "tools/run"),
                                  ("a directory through a symlink", linked_bin, "bin/run")):
            with self.subTest(case=name):
                root = self.repo(WEAK)
                make(root)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(shown)}")
                self.assertNotIn("% (95%", run.stdout)
        root = self.repo(WEAK)  # scripts/ is a trusted place: mutation.sh itself is executable there
        (root / "scripts/other.sh").write_text("#!/bin/sh\nexit 0\n")
        (root / "scripts/other.sh").chmod(0o755)
        git(root, "add", "-A")
        self.assertRegex(self.run_script(root).stdout, r"(?m)^clamp: [\d.]+% \(95%")


    def test_HARN_001_S2_coordinator_tests_hold_test_modules_only_ESC_511(self):
        """The coordinator's final breaker: a module in tests/ named after an optional import of the standard library,
        one not in stdlib_module_names and not findable on Linux, got past ESC-495's check by name; it ran in the
        baseline's processes, then raised ImportError so the import fell back and the baseline stayed green. tests/
        now holds `test_*.py` files only, by allowlist: any other file there fails the area, harmless or not."""
        payload = "import os, sys\nif '-f' in sys.argv:\n    os._exit(1)\nraise ImportError('x')\n"
        for shown, text in (("tests/_wmi.py", payload), ("tests/helpers.py", "X = 1\n"), ("tests/data.json", "{}\n"),
                            ("tests/testclamp.py", "X = 1\n"), ("tests/test_clamp.txt", "x\n"), ("tests/README", "x\n")):
            with self.subTest(file=shown):
                root = self.repo(WEAK)
                (root / shown).write_text(text)
                git(root, "add", "-A")
                run = self.run_script(root)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertRegex(run.stdout, rf"(?m)^clamp: FAILED — no score: .*{re.escape(shown)}.*test_\*\.py")
                self.assertNotIn("% (95%", run.stdout)


if __name__ == "__main__":
    unittest.main()
