#!/usr/bin/env python3
"""Keelokit harness health. Stdlib only (Python 3.11+ for tomllib).

    python3 .keelokit/bin/doctor.py            full report
    python3 .keelokit/bin/doctor.py --brief    where am I / what's next (SessionStart hook)
    python3 .keelokit/bin/doctor.py --ci       full report, exit 1 on any error
    python3 .keelokit/bin/doctor.py --scope ID files changed on this branch vs the story's `touches`,
                                               critical areas and acceptance tests
    python3 .keelokit/bin/doctor.py --critical [--changed]
                                               critical source files (all, or changed since main)
    python3 .keelokit/bin/doctor.py --launch   the pre-launch debt ledger: exit 1 while a row is open

Any other command line (a missing ID, an unknown mode, an extra argument) prints the usage and exits 2.

Story states come from `.keelokit/bin/ledger.py --json` (docs/ledger.md: one reader): a story is done
when the ledger has it on the trunk or later, by its `Story:` commit or an approved correction (shown
apart as reconstructed: TRACE-1 and INV-1 skip it); ready when the ledger says so. A story file not on
the trunk yet is not done, and ready once its dependencies are done.
Without main or origin/main (a shallow CI checkout) nothing counts as done and the doctor says so,
`--scope` exits 2, and `--critical --changed` lists every critical file: never HEAD for main.
When the ledger can't answer (a cut history, a story it reads as unknown, no ledger.py) the done set is
unknown, not low: the Backlog line says unknown with the reason, an error in CI (`fetch-depth: 0`), a
warning elsewhere; rules that need "not done" become warnings.

Checks: every MUST rule has an enforcer, and each enforcer looks alive (a test that cites the rule
and has active cases, a lint rule ESLint's resolved config turns on and nowhere off (HARN-002), a CI job with real steps, no continue-on-error and no
`if: false` (bare, `${{ false }}` or quoted) at any indent, a git hook that is installed) unless an approved exception
is active; exceptions are complete and not expired; every file it reads is UTF-8 (TOML ones valid, with values of the kinds SHAPES
expects) and every path it looks up from them (enforcers, `when`, critical areas) stays inside the
repo, or that is an error too, never a crash; docs/context is complete, precise and its gaps are
tracked; every invariant in domain.md has an id and a class; critical areas point at real paths;
backlog stories are well-formed, an open one has its five sections and a "Does NOT do" list (STORY-1;
more than 12 scenarios or 10 touches is a warning to split it), stories in one wave don't touch the same paths or the same
critical area, a story touching a critical area declares `integrity` and its invariants, and every
scenario and invariant of a done story is cited by an active test title; the escape log names the
check each escaped bug left behind; open stories serve only docs/prd.md's in-scope ids, every id it names is
defined and every In line and journey is served (PRD-1; how the PRD is written is a warning); the quality targets in
docs/context/constraints.md are well formed, every tested one a done story lists is cited by an active test title
(QUAL-1), and a journey whose serving stories are all done is too (JRN-1).
Status is never stored in a file (INV-005, read through the ledger).

Process checks (CI-1, CI-2, FMT-1, FLAKY-1, MIG-1, DEBT-1): no CI job without `timeout-minutes` and
none whose timeout, test timeout or retries grew since main (split or shard instead); every CI job
is in `.keelokit/verify-map.toml` and every step named there exists in scripts/verify.sh; line endings
pinned so local and CI formatting agree; new migrations sort after the last one on main and two
stories of a wave don't both add one; the pre-launch debt ledger is well-formed and never says
"known issue".
"""
import sys

if sys.version_info < (3, 11):
    print(f"Keelokit needs Python 3.11+ (found {sys.version.split()[0]}); doctor and guard are off.")
    sys.exit(1)

import datetime as dt  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import ast  # noqa: E402
import bisect  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import tomllib  # noqa: E402
import unicodedata  # noqa: E402
from pathlib import Path  # noqa: E402


def root_of(argv: list[str]) -> Path:
    """The project this runs on: `--root DIR`, first on the command line, or the one this file sits in. The plugin's
    hooks run their own copy with `--root <project>` (hooks/trusted.py, HARN-004)."""
    if argv[1:2] == ["--root"] and len(argv) > 2:
        root = Path(argv[2]).resolve()
        del argv[1:3]
        return root
    return Path(__file__).resolve().parents[2]


ROOT = root_of(sys.argv)

PLUGIN_MODE = ROOT != Path(__file__).resolve().parents[2]  # run with --root: by the plugin's hooks (HARN-004)
# Variables that point git at another repository, or at programs to run: none comes from the session's environment.
GIT_SCRUB = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_EXEC_PATH", "GIT_CONFIG", "GIT_SSH",
             "GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_EDITOR")


def harden_git(hooks_off: bool) -> None:
    """HARN-004 (ESC-271, ESC-280): run by the plugin's hooks, every git call of this copy reads no repository the
    project ships (a directory with HEAD, config, objects/ and refs/ is not a bare repository to it), runs no
    transport helper (ext::), no lazy fetch, no fsmonitor, prompts for nothing. git
    reads GIT_CONFIG_* as `-c`, above every config file. The hooks path is left as it is: the doctor reports it."""
    for key in GIT_SCRUB:
        os.environ.pop(key, None)
    config = {"safe.bareRepository": "explicit", "protocol.ext.allow": "never", "protocol.file.allow": "always",
              "core.fsmonitor": "false"}
    if hooks_off:
        config["core.hooksPath"] = os.devnull
    try:
        n = max(int(os.environ.get("GIT_CONFIG_COUNT") or 0), 0)
    except ValueError:
        n = 0
    for key, value in config.items():
        os.environ[f"GIT_CONFIG_KEY_{n}"] = key
        os.environ[f"GIT_CONFIG_VALUE_{n}"] = value
        n += 1
    os.environ["GIT_CONFIG_COUNT"] = str(n)
    os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0")


def git_dir_problem() -> str | None:
    """Why git must not run for ROOT, or None: the repository git finds has its git dir inside ROOT but is not
    ROOT/.git (a directory the repo ships, read as a repository by a git too old for safe.bareRepository)."""
    try:
        out = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=ROOT, capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    found, root = Path(out.stdout.strip()).resolve(), ROOT.resolve()
    if found == root / ".git" or root not in (found, *found.parents):
        return None
    return (f"git reads {found} as this project's repository, a directory inside it that is not its .git, so "
            f"Keelokit runs no git here")


if PLUGIN_MODE:
    harden_git(False)
HERE = Path(__file__).resolve().parent


def sibling(name: str) -> list[str]:
    """How to run another .keelokit/bin script: the copy next to this one, never the project's when this copy runs
    with `--root` (the plugin's hooks: HARN-004), and then with the same `--root` and `-I`."""
    try:
        own = HERE == (ROOT / ".keelokit/bin").resolve()
    except (OSError, RuntimeError):  # a link loop, on Python before 3.13: not this copy's folder
        own = False
    if own:
        return [sys.executable, str(HERE / name)]
    return [sys.executable, "-I", str(HERE / name), "--root", str(ROOT)]
CONTEXT_FILES = ["product.md", "domain.md", "constraints.md", "environments.md", "gaps.md"]
VAGUE = [
    "best practices", "clean code", "as appropriate", "where possible", "if needed", "etc.",
    "and so on", "robust", "industry standard", "properly", "reasonable", "state of the art",
    "user-friendly", "buenas prácticas", "código limpio", "según corresponda", "si aplica",
    "adecuado", "amigable",
]
GAP_RE = re.compile(r"\[(GAP-\d+)\]")  # inline marker in a context file
GAP_ROW_RE = re.compile(r"^\|\s*(GAP-\d+)\s*\|")  # row in gaps.md
STORY_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*-\d{3}$")
# Upkeep stories (HARN-024): `upkeep = "<kind>"` in the front matter, written by `ledger.py upkeep` / `backfill --accept`
UPKEEP = ("harness-upgrade", "ledger-correction")
# What a story may touch; each one pulls its checks into the story's contract (skills/build).
DIMENSIONS = {
    "data", "api", "contract", "logic", "integrity", "auth", "ux", "ui", "web", "mobile", "i18n",
    "copy", "a11y", "security", "nfr", "config", "ops", "dx", "docs", "packaging",
}
# Invariant classes (references/invariants.md in the plugin): each one fixes the kind of test that
# proves it — a property test, a concurrency test, a replay test, a transition table.
INVARIANT_CLASSES = {"conservation", "once", "limit", "transition", "isolation", "time", "consistency"}
# `- [INV-001] [MUST] … — class: conservation (S1)` in docs/context/domain.md defines an invariant.
INV_DEF_RE = re.compile(r"(?m)^\s*[-*]\s*\[(INV-\d{3})\](.*)$")
INV_CLASS_RE = re.compile(r"\bclass:\s*([a-z]+)")
ESCAPE_ROW_RE = re.compile(r"^\|\s*(ESC-[0-9]{3,})\s*\|")  # ESC-1000 is an id too (ESC-816)
SOURCE_RE = re.compile(r"\.[cm]?[jt]sx?$")
# The blanks before `Scenario` stop at the line end: `\s*` there ran over every blank line after each line start,
# quadratic on a run of blank lines (ESC-674)
SCENARIO_RE = re.compile(r"(?im)^[^\S\n]*(?:scenario|escenario)[^:\n]*:\s*\[(S\d+)\]")
# STORY-1: the five sections of an open story, by heading in English or Spanish (case and accents ignored), and
# the "Does NOT do" line its Context holds (a bold or list marker allowed before it)
STORY_SECTIONS = {"Context": ("context", "contexto"), "User story": ("user story", "historia de usuario"),
                  "Acceptance criteria": ("acceptance criteria", "criterios de aceptacion"),
                  "Testable units": ("testable units", "unidades testeables"),
                  "Definition of done": ("definition of done", "definicion de terminado")}
# Matched on a line without its leading blanks: an optional quote, bullet (-, *, +, 1., 1)) and task box, then
# emphasis (asterisks or underscores, ESC-675). The phrase is a label: after it and its closing emphasis comes a colon
# or the line's end, so "No hace falta…" is a sentence, not the list (ESC-676). Emphasis marks between its words are
# ignored (`Does **NOT** do:`, ESC-615), and a run of spaces, tabs or NBSP there is one space (ESC-665), as at its
# end (ESC-668); another word is not. Separate, disjoint character classes in a row: linear time on any line (ESC-630).
NOT_DO_RE = re.compile(r"(?i)(?:>[ \t]*)?(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?(?:\[[ x]\][ \t]+)?[*_]{0,3}"
                       r"(?:does[*_]{0,3}[ \t\xa0]+[*_]{0,3}not[*_]{0,3}[ \t\xa0]+[*_]{0,3}do"
                       r"|no[*_]{0,3}[ \t\xa0]+[*_]{0,3}hace)"
                       r"[*_]{0,3}[ \t\xa0]*(?::|$)")
STORY_MAX_SCENARIOS, STORY_MAX_TOUCHES = 12, 10  # more is likely more than one session: a warning to split
TEST_FILE_RE = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$)|(/e2e/.*\.[jt]s$)")
# Python tests (unittest, pytest): test_*.py or *_test.py, under the folders TITLE_DIRS walks.
PY_TEST_FILE_RE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")
TITLE_DIRS = ("apps", "packages", "e2e", "tests", "test")  # tests/ and test/: Python files only
# Folders of installed code: never read for titles (third-party test files, and slow).
VENDORED = {"node_modules", ".venv", "venv", "site-packages", "__pycache__", ".tox", ".nox"}
# A Python test's name cites ids with underscores: test_AUTH_001_S1_works → "test AUTH-001.S1 works".
PY_CITE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]*)_(\d+)(?:_([Ss]\d+))?(?=_|$)")
# What the JS/TS test-title reader reads, in one pass (js_test_titles):
# - `call`: a call that starts with a describe or test alias (JS_DESCRIBES, JS_TESTS) and opens a test, describe or
#   hook block, active or not, up to its `(`: `test.describe.fixme(`, `xit(`, `test.skip(` (ESC-1055), then its title
#   if a string comes first (`title1`). A modifier that takes arguments (`describe.skipIf(cond)(…)`, `test.for([…])(…)`)
#   ends the name: its arguments are matched by bracket depth, to any depth (ESC-883), and the rest of the chain is
#   read after them;
# - `chain`: a `)` followed by more of a chain up to its `(` (`)('perf'`, `).only(`), then a title (`title2`);
# - `open`, `close`: any other bracket;
# - `callee`: a name called right here, with `.skip` (`dot`) or not: `ctx.skip(`, `this.skip(`, `skip(` (ESC-882).
# Only an active test or describe has a title that counts (js_kind): `.skip`, `.todo`, `xit` and friends never do,
# so a skipped test (or a comment) can't satisfy a rule or a scenario. `.runIf(…)` runs when its condition holds.
# A test call's arguments are read at their top level, inner brackets left out: a test with no function (only its
# title, or its title and an options object) is pending or todo (ESC-886), and an options object after the title
# that holds `skip`, `todo` or `fails` with any value but the literal `false` turns the test or describe off (ESC-887).
# The one alias table (ESC-884, ESC-885): what opens a describe, what opens a test, and the modifiers either chains,
# in any order. An x-prefixed form (`xcontext`, `xsuite`, `xspecify`) never runs.
JS_DESCRIBES = ("describe", "context", "suite")
JS_TESTS = ("test", "it", "specify")
# Modifier → (whether it takes arguments, whether its block never runs). A title under `.for(…)` or `.each(…)` is read
# as written, so `test.for([1, 2])('NFR-001 … %i', …)` cites NFR-001. `fails` (Vitest), `failing` (Jest) and `fail`
# (Playwright) mark an expected failure, like xfail. Any other name in a chain (`test.beforeEach`, `test.step`,
# `test.describe.configure`, `context.route`) opens no test and no describe.
JS_MODIFIERS = {
    "only": (False, False), "concurrent": (False, False), "sequential": (False, False), "serial": (False, False),
    "parallel": (False, False), "each": (True, False), "for": (True, False), "runIf": (True, False),
    "skip": (False, True), "todo": (False, True), "fixme": (False, True), "skipIf": (True, True),
    "fails": (False, True), "failing": (False, True), "fail": (False, True),
}
TEST_TITLE = r"(?:\s*(?P<{q}>['\"`])(?P<{t}>(?:\\.|(?!(?P={q})).)*)(?P={q}))?"
JS_TOKEN_RE = re.compile(
    r"(?<![\w.])(?P<call>x?(?:" + "|".join(JS_DESCRIBES + JS_TESTS) + r")(?:\.\w+)*)\s*(?P<cparen>\()" + TEST_TITLE.format(q="q1", t="title1")
    + r"|\)(?P<chain>(?:\.\w+)*)\s*(?P<paren>\()" + TEST_TITLE.format(q="q2", t="title2")
    + r"|(?P<open>[(\[{])|(?P<close>[)\]}])"
    + r"|(?<![\w$.])(?P<callee>[A-Za-z_$][\w$]*)\s*(?P<dot>\.\s*skip\b)?(?=\s*\()",
    re.S)
JS_NAME_RE = re.compile(r"[A-Za-z_$][\w$]*")
# What a project can be (.keelokit/profile.toml `traits`). A rule with `needs` applies only when the
# profile lists every trait it needs, so a plugin without UI or hosting isn't held to UI or deploy
# rules. No profile file → every rule applies (projects from before profiles).
TRAITS = {
    "typescript", "ui", "web", "mobile", "site", "api", "database", "hosted", "i18n",
    "personal-data", "payments", "developer-facing",
}
# What in the repo shows a trait. The doctor warns when the repo shows one the profile lacks, or
# the profile lists a structural one nothing in the repo backs — the profile has to keep up.
TRAIT_EVIDENCE = {
    "typescript": ["tsconfig.json", "tsconfig.base.json"],
    "api": ["apps/api", "nest-cli.json"],
    "database": ["prisma/schema.prisma", "apps/*/prisma/schema.prisma", "alembic.ini", "db/migrations", "migrations"],
    "web": ["apps/web", "vite.config.ts", "next.config.js", "next.config.mjs", "next.config.ts"],
    "mobile": ["apps/mobile", "app.json", "eas.json"],
    "site": ["apps/site", "astro.config.mjs"],
    "hosted": ["fly.toml", "apps/*/fly.*.toml", "Dockerfile", "vercel.json", "netlify.toml", "render.yaml", "Procfile"],
}
STRUCTURAL = {"api", "database", "web", "mobile", "site"}  # hosted: a static host may leave nothing in the repo
# How --brief words each kind of drift. The dashboard reads these lines back into (trait, path) and
# says them in the page's language (I18N-1), so a change here needs one in its DRIFT_LINES too.
DRIFT_SEEN = "the repo shows `{trait}` ({seen}) but the profile doesn't list it"
DRIFT_MISSING = "the profile lists `{trait}` but nothing in the repo shows it yet"

# What each TOML file the doctor reads may hold (top-level keys, then each [[entry]]'s): key → the
# kinds of value it accepts. People and agents edit these files by hand, so a value of another kind
# is an ERROR that names the file and the key, and that value or entry is left out; never a
# traceback (INT-2). tests/test_doctor.py holds every key the templates document to a shape here.
KINDS = {
    "text": ("text", lambda v: isinstance(v, str)),
    "texts": ("a list of text", lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)),
    "whole": ("a whole number", lambda v: isinstance(v, int) and not isinstance(v, bool)),
    "date": ("a date", lambda v: isinstance(v, dt.date) and not isinstance(v, dt.datetime)),
    "table": ("a table", lambda v: isinstance(v, dict)),
    "tables": ("a list of tables", lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v)),
}
RULE_SHAPE = {"id": "text", "level": "text", "rule": "text", "why": "text", "enforced_by": "texts",
              "when": "text|texts", "needs": "texts"}
SHAPES = {
    ".keelokit/harness/rules.toml": ({"rule": "tables"}, {"rule": RULE_SHAPE}),
    ".keelokit/rules.local.toml": ({"rule": "tables"}, {"rule": RULE_SHAPE}),
    ".keelokit/exceptions.toml": ({"exception": "tables"},
                                  {"exception": {"rule": "text", "reason": "text", "approver": "text", "expires": "text|date"}}),
    ".keelokit/guard-allow.toml": ({"allow": "tables"},
                                   {"allow": {"rule": "text", "path": "text", "glob": "text", "reason": "text",
                                              "approver": "text", "expires": "text|date"}}),
    ".keelokit/profile.toml": ({"kind": "text", "traits": "texts", "local": "table"}, {}),
    ".keelokit/critical.toml": ({"mutation_break": "whole", "area": "tables"},
                                {"area": {"name": "text", "why": "text", "paths": "texts"}}),
    ".keelokit/state.toml": ({"gates": "table", "landing": "table", "ledger": "table", "verify": "table"}, {}),
    ".keelokit/verify-map.toml": ({"ci_only": "texts", "jobs": "table"}, {}),
    # Story front matter (backlog/README.md).
    "backlog/stories/*.md": ({"id": "text", "epic": "text", "title": "text", "wave": "whole", "depends_on": "texts",
                              "touches": "texts", "dimensions": "texts", "invariants": "texts", "origin": "text",
                              "upkeep": "text", "serves": "texts", "nfrs": "texts"}, {}),
}

# The [local] table of .keelokit/profile.toml, which bin/run-local.sh reads: key → the kinds it accepts.
LOCAL_SHAPE = {
    "mobile_dir": "text", "android_package": "text", "pm": "text", "api_dir": "text", "api_start": "text",
    "api_ready_url": "text", "api_migrate": "text", "api_seed": "text", "db_service": "text", "services": "texts",
    "api_port": "whole", "api_url_env": "text", "api_url_suffix": "text", "client": "text",
    "android_target": "text", "avd": "text", "ios_bundle": "text", "scheme": "text",
    "jdk": "text|whole", "node": "text|whole", "users_file": "text",
}

GATES = {
    "project": ["intake", "product", "stack", "skeleton", "backlog"],  # /keelokit:project-new
    "harness": ["intake", "adopt", "backlog"],  # /keelokit:project-adopt on an existing repo
}

errors: list[str] = []
warnings: list[str] = []
profile_drift: list[tuple[str, str | None]] = []  # (trait, what shows it, or None)
not_applicable: list[str] = []


def misshapen(table: dict, shape: dict[str, str]) -> dict[str, str]:
    """Each key of `table` whose value isn't a kind `shape` allows → "'wave' must be a whole number (found '2')"."""
    return {
        key: f"'{key}' must be {' or '.join(KINDS[k][0] for k in allowed.split('|'))} (found {repr(table[key])[:60]})"
        for key, allowed in shape.items()
        if key in table and not any(KINDS[k][1](table[key]) for k in allowed.split("|"))
    }


def rel(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def read_file(path: Path, lenient: bool = False) -> tuple[str | None, str | None]:
    """(text, None), or (None, why) when the file can't be read: a directory, bytes that aren't UTF-8
    (a file saved as Latin-1), no permission. The doctor reads every file through here, so a
    hand-edited one is an error that names it, never a traceback (INT-2). `lenient` drops the bytes
    that aren't UTF-8 instead (source files it only scans for test titles)."""
    try:
        return path.read_text(encoding="utf-8", errors="ignore" if lenient else "strict"), None
    except UnicodeDecodeError as e:
        return None, f"{rel(path)}: not UTF-8 (byte {e.object[e.start]:#04x} at offset {e.start}); save it as UTF-8"
    except IsADirectoryError:
        return None, f"{rel(path)}: is a directory, not a file"
    except (OSError, ValueError) as e:
        return None, f"{rel(path)}: can't be read ({getattr(e, 'strerror', None) or e})"


def read(path: Path, lenient: bool = False) -> str | None:
    """The text of a file, or None with the reason among the errors (once)."""
    text, why = read_file(path, lenient)
    if why and why not in errors:
        errors.append(why)
    return text


def outside(value: str) -> str | None:
    """Why a path from a hand-edited file (an enforcer, `when`, a critical area) isn't one inside the
    repo, or None when it is: absolute paths, `..`, empty ones and NULs read outside it or crash."""
    if not value.strip():
        return "is empty"
    if "\0" in value:
        return "contains a NUL character"
    if value.startswith(("/", "\\")) or re.match(r"[A-Za-z]:[\\/]", value):
        return "must be a path relative to the repo root"
    if ".." in re.split(r"[\\/]", value):
        return "must stay inside the repo (no '..')"
    return None


def repo_glob(pattern: str) -> tuple[list[Path], str | None]:
    """The files (not directories) a glob from a hand-edited file matches, or why it can't be used."""
    if why := outside(pattern):
        return [], why
    try:
        return [p for p in ROOT.glob(pattern) if p.is_file()], None
    except (ValueError, NotImplementedError, OSError) as e:  # 'a/**b', a pattern pathlib refuses
        return [], f"is not a glob pathlib accepts ({e})"


def read_toml(path: Path | str, shape: str, text: str | None = None, sink: list[str] | None = None) -> dict | None:
    """A TOML file, keeping only the values SHAPES[shape] allows; anything else is an error that names
    the file and is left out. None when the file is missing, unreadable or isn't valid TOML. With `text`, that text
    stands for the file named `path` (the trunk's copy, HARN-029), and the errors go to `sink`."""
    if text is None:
        if not path.exists() or (text := read(path)) is None:
            return None
        name, sink = rel(path), errors
    else:
        name, sink = str(path), [] if sink is None else sink
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        sink.append(f"{name}: invalid TOML ({e})")
        return None
    top, entries = SHAPES[shape]
    bad = misshapen(data, top)
    sink.extend(f"{name}: {why}" for why in bad.values())
    data = {k: v for k, v in data.items() if k not in bad}
    for key, entry_shape in entries.items():
        kept = []
        for i, entry in enumerate(data.get(key, []), 1):
            if bad := misshapen(entry, entry_shape):
                sink.append(f"{name}: [[{key}]] #{i}: {'; '.join(bad.values())}")
            else:
                kept.append(entry)
        data[key] = kept
    return data


def load_toml(path: Path, key: str) -> list[dict]:
    return (read_toml(path, path.relative_to(ROOT).as_posix()) or {}).get(key, [])


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else ""


NO_MAIN = "no main or origin/main to {what}; fetch it (CI: fetch-depth: 0)"


def git_literal(*args: str) -> str:
    """git() with paths read literally, never as pathspec magic (a folder named `:api`, ESC-816)."""
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                         env={**os.environ, "GIT_LITERAL_PATHSPECS": "1"})
    return out.stdout if out.returncode == 0 else ""


def main_ref() -> str | None:
    """origin/main, else main; None when neither resolves (a shallow CI checkout, a detached HEAD).
    Never HEAD: a branch's own `Story:` trailers would count as done and its diffs come out empty. Spelled in full: a
    tag `origin/main` shadows the short name (HARN-028)."""
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        if git("rev-parse", "--verify", "--quiet", ref).strip():
            return ref
    return None


def main_base() -> str | None:
    """Where this branch left main (the merge base), or None when main or the shared history is missing."""
    ref = main_ref()
    return (git("merge-base", ref, "HEAD").strip() or None) if ref else None


# --- HARN-029: in a pull request, the doctor's own switches come from the trunk ------------------------------------
# CI judges a pull request with the base's doctor (HARN-026). What switches one of its checks off or loosens it is read
# from that base commit too, never only from the pull request's tree: a switch the pull request's tree holds counts
# only where the base's agrees (the stricter of the two wins), and a sibling tool exists when it sits next to this
# file. docs/ledger.md, "The base's switches", lists every switch and how it is read.
STRICT = "strict"  # a pull-request run whose base can't be found: every switch at its strictest
SWITCH_BASE: list[str | None] = [None]  # None: not a pull-request run (the tree's switches, as always); a sha; STRICT
PULL_REQUEST_EVENTS = ("pull_request", "pull_request_target")
LITERAL = {**os.environ, "GIT_LITERAL_PATHSPECS": "1"}  # a path is the path: no `:(glob)`, no leading `:` (ESC-813)


def pull_request_base(ci: bool) -> str | None:
    """None unless this is the base's judge: a `--ci` run of a GitHub pull request (GITHUB_EVENT_NAME) by a copy that
    is not the project's own .keelokit/bin/doctor.py (CI's step runs .git/keelokit-judge/doctor.py; the project's own
    copy, which `pnpm verify` runs in any job, is the pull request's code and reads the tree as always). Then the trunk
    commit the pull request is judged on: the first parent of HEAD (GitHub's merge, refs/pull/N/merge) when HEAD is a
    merge and that parent is on refs/remotes/origin/main, as the step requires; else STRICT."""
    if not ci or os.environ.get("GITHUB_EVENT_NAME", "") not in PULL_REQUEST_EVENTS:
        return None
    try:
        if HERE == (ROOT / ".keelokit/bin").resolve():
            return None
    except (OSError, RuntimeError):  # a link loop: not this copy's folder
        pass
    parents = git("rev-list", "--parents", "-n", "1", "HEAD^{commit}", "--").split()[1:]
    trunk = git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}").strip()
    if len(parents) >= 2 and trunk and subprocess.run(["git", "merge-base", "--is-ancestor", parents[0], trunk],
                                                      cwd=ROOT, capture_output=True).returncode == 0:
        return parents[0]
    return STRICT


def in_pull_request() -> bool:
    return SWITCH_BASE[0] is not None


def base_text(path: str, commit: str | None = None) -> tuple[str | None, bool]:
    """The base's copy of a switch file: (its text, True); (None, True) when the base has no such file; (None, False)
    when it can't be read (no base, a link or a directory there, not UTF-8, git fails): the caller's strictest.
    `commit`: that commit's stored copy instead (HEAD: the pull request's, as git keeps it, ESC-820)."""
    base = commit or SWITCH_BASE[0]
    if base is None or base == STRICT:
        return None, False
    out = subprocess.run(["git", "ls-tree", "-z", "--full-tree", base, "--", path], cwd=ROOT, capture_output=True,
                         env=LITERAL)
    if out.returncode != 0:
        return None, False
    if not out.stdout:
        return None, True
    meta, _, name = out.stdout.rstrip(b"\0").partition(b"\t")
    fields = meta.split()
    if name != path.encode() or len(fields) != 3 or fields[:2] not in ([b"100644", b"blob"], [b"100755", b"blob"]):
        return None, False
    blob = subprocess.run(["git", "cat-file", "blob", fields[2].decode()], cwd=ROOT, capture_output=True)
    try:
        return (blob.stdout.decode("utf-8"), True) if blob.returncode == 0 else (None, False)
    except UnicodeDecodeError:
        return None, False


_base_tomls: dict[str, tuple[dict | None, bool]] = {}


def base_toml(path: str) -> tuple[dict | None, bool]:
    """base_text, parsed as read_toml parses the tree's copy (SHAPES[path]); its problems are the trunk's, reported
    by the trunk's own run, so not here. Invalid TOML counts as unreadable; once per run, with a warning."""
    if path not in _base_tomls:
        text, ok = base_text(path)
        data = read_toml(path, path, text) if text is not None else None
        ok = ok and (text is None or data is not None)
        if not ok and SWITCH_BASE[0] != STRICT:
            warnings.append(f"pull request: the trunk's {path} can't be read, so its switches count at their strictest "
                            "(HARN-029)")
        _base_tomls[path] = (data, ok)
    return _base_tomls[path]


def at_base(path: str) -> bool:
    """In a pull request (HARN-029): the trunk commit has `path` (a rule's `when` there still applies the rule, so a
    pull request can't switch a rule off by deleting the path it hangs on). Each folder on the way is looked up in the
    trunk's tree itself: a link or a submodule there, or a lookup git refuses, counts as having it (ESC-809). False
    otherwise, and outside a pull request."""
    base = SWITCH_BASE[0]
    if base is None or base == STRICT:
        return base == STRICT
    parts = [p for p in path.split("/") if p not in ("", ".")]
    for i in range(1, len(parts) + 1):
        out = subprocess.run(["git", "ls-tree", "-z", "--full-tree", base, "--", "/".join(parts[:i])], cwd=ROOT,
                             capture_output=True, env=LITERAL)
        if out.returncode != 0:
            return True
        if not out.stdout:
            return False
        mode = out.stdout.split(b" ", 1)[0]
        if mode in (b"120000", b"160000"):  # a link or a submodule: what lies behind it is the trunk's, so it is there
            return True
    return bool(parts)


def present(path: str) -> bool:
    """Whether a file or folder the doctor checks is there, deciding whether a check runs. In a pull request
    (HARN-029, the union rule) it is when the tree has it OR the trunk has it (at_base): deleting it switches no check
    off. Elsewhere, the tree's, as always."""
    return (ROOT / path).exists() or at_base(path)


def ledger_cmd() -> list[str]:
    """How to run the ledger next to this file: in a pull request, with the trunk commit's [ledger] (HARN-029)."""
    base = SWITCH_BASE[0]
    return [*sibling("ledger.py"), *(["--state-ref", base] if base and base != STRICT else [])]


LINE_BREAK = re.compile(r"\r\n|\r|\n")  # where GitHub breaks a line: no other separator Python knows (ESC-817)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # C0, DEL, C1: a line with one is never a row (ESC-818)
MARKUP = re.compile(r"[<>&\x00-\x08\x0b-\x1f\x7f-\x9f]")  # what a pull request may not add to the two files (ESC-818/819)


def markup_cell_changed(line: str, was: str) -> bool:
    """A debt row's edit (`was` -> `line`, as many cells) changed a cell that holds `<`, `>`, `&` or a control character:
    such a cell stays byte-identical, whatever moves (ESC-820)."""
    new, old = re.split(r"(?<!\\)\|", line), re.split(r"(?<!\\)\|", was)
    return len(new) != len(old) or any(a != b and MARKUP.search(a) for a, b in zip(new, old))


def adds_markup(line: str, was: str = "") -> bool:
    """`line` holds more of one MARKUP character than `was` (the trunk's row it replaces): an edit may keep a debt row's
    own `<` or `&`, never add one (ESC-819)."""
    return any(line.count(c) > was.count(c) for c in set(MARKUP.findall(line)))
# No two runs of spaces side by side: a long line of spaces is matched in linear time (ESC-697).
DELIMITER = re.compile(r"^\s*(?:\|\s*)?:?-+:?\s*(?:\|\s*:?-+:?\s*)+(?:\|\s*)?$|^\s*\|\s*:?-+:?\s*\|\s*$")


def cells_of(line: str) -> list[str]:
    """A table row's cells, split on unescaped `|` only (`\\|` is a pipe inside a cell)."""
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def cell_count(line: str) -> int:
    return len(re.split(r"(?<!\\)\|", line))


def kept_rows(path: str, kind: str, row_id: "re.Pattern[str]", whole: bool) -> None:
    """In a pull request (HARN-029, ESC-817): the tree's `text` keeps the trunk's `path` line by line, no Markdown read.
    Every trunk line that is no id row stays the same, in order; every trunk id row stays in its place with its id and
    its number of cells (the same line when `whole`: the escape log is append-only; a debt row may change its cells);
    before the trunk's last line the only new lines are rows of a new id, right after a row under a delimiter, the
    delimiter or another new row, with as many cells as the line above; after it, only blank lines and rows of a new id.
    No id twice. A line the pull request adds or changes holds no `<`, no `&` and no control character but a tab: it
    adds no markup (ESC-818). A trunk copy that can't be read is an error."""
    trunk, ok = base_text(path)
    if not ok:
        errors.append(f"pull request: the trunk's {path} can't be read, so its {kind} can't be compared (HARN-029)")
        return
    if trunk is None:
        return
    parts = path.split("/")
    if any((ROOT / "/".join(parts[:i])).is_symlink() for i in range(1, len(parts) + 1)):  # git keeps the link (ESC-819)
        errors.append(f"{path}: a link, or under one, in this pull request: the trunk's {kind} must stay a file (HARN-029)")
        return
    # what git stores and GitHub shows, never the checkout (a pull request's attributes can make them differ, ESC-820)
    text, stored = base_text(path, "HEAD")
    if not stored or text is None:
        errors.append(f"{path}: the pull request's copy, as git stores it, is no readable UTF-8 file, so the trunk's {kind} "
                      "can't be compared (HARN-029)")
        return

    def id_of(line: str) -> str | None:
        m = None if CONTROL.search(line) else row_id.match(line)
        return m.group(1) if m else None

    old, mine = LINE_BREAK.split(trunk), LINE_BREAK.split(text)
    if old and old[-1] == "":
        old.pop()  # the last line's own line break: what follows it is appended
    known = {i for line in old if (i := id_of(line))}
    added: set[str] = set()
    j, prev, under = 0, "other", False
    why = None
    for n, line in enumerate(old, 1):
        tid = id_of(line)
        while j < len(mine) and under and prev in ("row", "delimiter", "new") and (pid := id_of(mine[j])) \
                and pid not in known:
            if pid in added or cell_count(mine[j]) != cell_count(mine[j - 1]) or adds_markup(mine[j]):
                why = (f"its new row {pid} at line {j + 1} repeats an id, has not the cells of the line above it, or "
                       "holds `<`, `&` or a control character")
                break
            added.add(pid)
            j, prev = j + 1, "new"
        if why:
            break
        if j >= len(mine):
            why = f"its line {n} is gone"
            break
        if tid is None:
            if mine[j] != line:
                why = f"its line {n} changed (only rows of a new id may be added before its last line)"
                break
            prev = "delimiter" if DELIMITER.match(line) else "other"
            under = prev == "delimiter"
        else:
            same = mine[j] == line if whole else (id_of(mine[j]) == tid and cell_count(mine[j]) == cell_count(line)
                                                  and not markup_cell_changed(mine[j], line))
            if not same:
                why = (f"its row {tid} at line {n} "
                       + ("changed" if whole else "changed its id or its number of cells, or took `<`, `&` or a control "
                                                  "character"))
                break
            prev = "row"
        j += 1
    if why is None:
        for k in range(j, len(mine)):
            if re.fullmatch(r"[ \t]*", mine[k]):  # blank as GitHub sees it: no other space, no control (ESC-819)
                continue
            pid = id_of(mine[k])
            if not pid or pid in known or pid in added or adds_markup(mine[k]):
                why = (f"its line {k + 1}, after the trunk's last line, is no new row (only blank lines and rows of a new "
                       "id, plain: `|` first, no `<`, `&` or control character)")
                break
            added.add(pid)
    if why:
        rule = ("an escape row stays as logged; new rows go after the last one" if whole
                else "a row stays where it is, its cells may change; new rows go after a row")
        errors.append(f"{path}: the trunk's copy is not kept: {why} ({rule}; HARN-029)")


def own_tool(name: str) -> Path:
    """Where to ask whether a .keelokit/bin tool exists before running it: in a pull request, next to this file (the
    base's copy, HARN-026), never the pull request's tree; else the project's, as always."""
    return HERE / name if in_pull_request() else ROOT / ".keelokit/bin" / name


def ci_job(job: str) -> str | None:
    """The text of a job under `jobs:` in any workflow, or None. The jobs sit at the indent of the
    first one, whatever the file uses (LOG-202), and a job ends at the next line no deeper than its
    name; comment lines don't end it, and keys under `on:` or elsewhere are never jobs."""
    for path in (ROOT / ".github/workflows").glob("*.y*ml"):
        jobs = re.search(r"(?ms)^jobs:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^[^\s#]|\Z)", read(path) or "")
        indent = jobs and re.search(r"(?m)^( +)[^\s#]", jobs.group(1))
        if not indent:
            continue
        n = len(indent.group(1))
        m = re.search(rf"(?ms)^ {{{n}}}{re.escape(job)}:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^ {{0,{n}}}[^\s#]|\Z)", jobs.group(1))
        if m:
            return m.group(1)
    return None


# How to run the doctor in any repo that has it: pnpm has its own `doctor` command (so that never runs
# the package script), and an adopted repo may have no package.json at all (CPY-1).
DOCTOR_CMD = "python3 .keelokit/bin/doctor.py"
LOCKFILES = {"pnpm-lock.yaml": "pnpm", "pnpm-workspace.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun",
             "bun.lockb": "bun", "package-lock.json": "npm"}


def hook_remedy(hooks_dir: str, target: str) -> str:
    """How a human installs a missing git hook in this repo, naming only commands it has (CPY-1): the
    package manager's install when a package.json script sets the hooks up (`prepare` in a generated
    project, husky), else the hooks path when the repo ships the hook, else what to add."""
    text, _ = read_file(ROOT / "package.json")  # the product's file: unreadable just means no install step
    try:
        pkg = json.loads(text) if text else {}
    except ValueError:
        pkg = {}
    scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
    scripts = scripts if isinstance(scripts, dict) else {}
    installs = [v for k, v in scripts.items() if k in ("preinstall", "install", "postinstall", "prepare")]
    if any(isinstance(v, str) and re.search(r"(?i)hookspath|husky|lefthook|simple-git-hooks", v) for v in installs):
        declared = pkg.get("packageManager")  # "pnpm@10.33.0"
        pm = declared.partition("@")[0] if isinstance(declared, str) else ""
        if pm not in LOCKFILES.values():
            pm = next((m for f, m in LOCKFILES.items() if (ROOT / f).is_file()), "npm")
        return f"run `{pm} install`"
    for d in (".githooks", ".husky"):
        if d != hooks_dir and (ROOT / d / target).is_file():
            if d == ".githooks":  # HARN-004 (ESC-277): the plugin never sets the hooks path; the person does
                return ("Keelokit's SessionStart hook never turns them on, since they run the repo's own code: "
                        "review .githooks, then run `git config core.hooksPath .githooks`")
            return f"a human runs `git config core.hooksPath {d}`"
    return add_hook(f"add a '{target}' hook", target)


def add_hook(what: str, target: str) -> str:
    """The fix-it tail when the hook itself has to be written: what it runs, or the way out."""
    guard = {"pre-commit": " that runs `python3 .keelokit/bin/guard.py git-pre-commit`",
             "pre-merge-commit": " that runs `python3 .keelokit/bin/guard.py git-pre-merge-commit`"}.get(target, "")
    return f"{what}{guard}, or map or except the rule with /keelokit:check-health"


def hook_problem(target: str) -> str | None:
    """Why git won't run the hook `target` in this repo, or None when it will (LOG-207). Git runs
    only the file of that name in its hooks path (core.hooksPath, else the .git/hooks that linked
    worktrees share), and only when it's executable; an empty one checks nothing. A stray file of
    that name anywhere else, .husky/ included, is never run. husky v9 sets the hooks path to
    .husky/_, whose wrappers run .husky/<name> (sourced, so it needn't be executable) and succeed
    without a word when it's missing or empty."""
    hooks_dir = git("rev-parse", "--git-path", "hooks").strip() or ".git/hooks"
    hook = ROOT / hooks_dir / target
    if not hook.is_file():
        return f"git hook '{target}' is not installed (no {rel(hook)}; hooksPath: {hooks_dir}; {hook_remedy(hooks_dir, target)})"
    shown = rel(hook)
    text, why = read_file(hook, lenient=True)
    if why:
        return why
    if not text.strip():
        return f"git hook '{shown}' is empty, so it checks nothing ({add_hook('write the hook', target)})"
    if not os.access(hook, os.X_OK):
        return f"git hook '{shown}' is not executable, so git never runs it (a human runs `chmod +x {shown}`)"
    if (ROOT / hooks_dir).resolve() == (ROOT / ".husky/_").resolve():
        user = ROOT / ".husky" / target
        text, why = read_file(user, lenient=True) if user.is_file() else ("", None)
        if why:
            return why
        if not text.strip():
            state = "empty" if user.is_file() else "missing"
            return f"husky runs '.husky/{target}', which is {state} ({add_hook(f'add .husky/{target}', target)})"
    return None


SETUP_STEPS = re.compile(r"(checkout|setup-node|action-setup|setup-uv|setup-python|upload-artifact|cache)@")
# A YAML value GitHub Actions always reads as true or false, in each spelling (LOG-202): true, True,
# ${{ true }}, each bare or inside a matching quote ('true', "${{ true }}": YAML drops the quotes).
# An expression such as ${{ matrix.experimental }} is neither.
ALWAYS = {v: rf"(?i:(?P<q>['\"]?)(?:{v}|\$\{{\{{\s*{v}\s*\}}\}})(?P=q))[ \t]*(?:#.*)?$" for v in ("true", "false")}


def strip_js_comments(text: str) -> str:
    """JS/TS source without the comments that start a line (ESC-640, ESC-648): a line whose first characters, past
    indentation and a BOM, are `//`, and a `/* … */` block whose `/*` starts a line and whose first `*/` ends its line,
    only blanks after it (a JSDoc block too). A `/*` whose first `*/` has more after it on its line (a glob in a later
    string, `'src/**/*.ts'`, ESC-919; `/* old */ it(…)`) and an unclosed `/*` hide nothing. No string, template or regex
    literal is tracked, so none can change which titles count (`/\\/*$/`, JSX text `src/*.ts`, a title holding `//`).
    Known limit: a comment after code on its line (`run(); // it('…')`) is read as code, so a title there counts.
    One pass over the lines, and one back to know where each `*/` is: linear."""
    lines = text.split("\n")
    closing = [-1] * (len(lines) + 1)  # closing[i]: the first line from i on holding `*/`, or -1
    for i in range(len(lines) - 1, -1, -1):
        closing[i] = i if "*/" in lines[i] else closing[i + 1]
    kept, i = [], 0
    while i < len(lines):
        head = lines[i].lstrip(" \t\ufeff")
        if head.startswith("//"):
            kept.append("")
        elif head.startswith("/*") and (end := head.find("*/", 2)) != -1:
            kept.append("" if not head[end + 2:].strip() else lines[i])
        elif head.startswith("/*") and (last := closing[i + 1]) != -1 \
                and not lines[last][lines[last].find("*/") + 2:].strip():
            kept.extend([""] * (last - i + 1))
            i = last
        else:
            kept.append(lines[i])
        i += 1
    return "\n".join(kept)


def test_titles(text: str, path: str = "") -> list[str]:
    if path.endswith(".py"):
        return py_test_titles(text)
    return js_test_titles(strip_js_comments(text))


def js_word_before(text: str, at: int) -> int:
    """Where the identifier that ends at `at` starts (`at` itself when none does)."""
    while at and (text[at - 1].isalnum() or text[at - 1] in "_$"):
        at -= 1
    return at


def js_space_before(text: str, at: int) -> int:
    """Where the blanks that end at `at` start."""
    while at and text[at - 1].isspace():
        at -= 1
    return at


def js_after_function(text: str, paren: int) -> bool:
    """Whether the `(` at `paren` opens the parameters of a `function`: `function (`, `async function named(`,
    `function* (`. Reads back only over blanks, a name and `*`, so no two brackets read the same text."""
    i = js_space_before(text, paren)
    j = js_word_before(text, i)
    if text[j:i] != "function":
        i = js_space_before(text, j)
        if i and text[i - 1] == "*":
            i = js_space_before(text, i - 1)
        j = js_word_before(text, i)
    return text[j:i] == "function"


def js_skip_names(text: str, brace: int, params: tuple[int, int, bool] | None) -> tuple[set[str], set[str]]:
    """For the `{` at `brace` inside a test call: the names whose `.skip(…)` skips the test, and the names whose own
    call does (ESC-882). The body of an arrow whose first parameter is `ctx` (`(ctx) => {`, `ctx => {`) gives
    `{"ctx"}`; one that destructures `skip` from it (`({ expect, skip }) => {`) gives `skip` (or what it is renamed to)
    in the second set; a `function` body adds `this` (Mocha's `this.skip()`). Any other `{` gives two empty sets.
    `params` is the test call's last parameter list: (its `(`, its `)`, whether `function` precedes it)."""
    i = js_space_before(text, brace)
    arrow = i >= 2 and text[i - 2:i] == "=>"
    if arrow:
        i = js_space_before(text, i - 2)
    if not (params and params[1] == i - 1 and (arrow or params[2])):  # `(…) => {` or `function (…) {`
        j = js_word_before(text, i)
        return ({text[j:i]}, set()) if arrow and JS_NAME_RE.fullmatch(text[j:i]) else (set(), set())
    receivers, bare = {"this"} if not arrow else set(), set()
    first = text[params[0] + 1:params[1]].strip()
    if first.startswith("{"):  # destructured: `{ expect, skip }`, `{ skip: s = noop }`
        for entry in first[1:first.find("}")].split(","):
            key, _, alias = entry.partition(":")
            key = key.partition("=")[0].strip()
            alias = alias.partition("=")[0].strip() or key
            if key == "skip" and JS_NAME_RE.fullmatch(alias):
                bare.add(alias)
    else:  # `ctx`, `ctx: TestContext`, `ctx, other`
        name = re.split(r"[,:=]", first, maxsplit=1)[0].strip()
        if JS_NAME_RE.fullmatch(name):
            receivers.add(name)
    return receivers, bare


def js_kind(names: list[str]) -> str | None:
    """"test" or "describe" for a call named `names` (`["context", "skip"]`, `["test", "describe", "only"]`, `["xit"]`)
    that opens one by the alias table (JS_DESCRIBES, JS_TESTS, JS_MODIFIERS), active or not; None for any other
    (`test.beforeEach`, `test.step`, `context.route`)."""
    head, rest = names[0].removeprefix("x"), names[1:]
    kind = "test" if head in JS_TESTS else "describe"
    if head == "test" and rest[:1] == ["describe"]:  # Playwright: test.describe(…)
        kind, rest = "describe", rest[1:]
    return kind if all(n in JS_MODIFIERS for n in rest) else None


def js_off(names: list[str]) -> bool:
    """Whether the block a call named `names` opens never runs: an x-prefixed form, or a modifier such as `skip`."""
    return names[0].startswith("x") or any(JS_MODIFIERS.get(n, (False, False))[1] for n in names[1:])


def js_options_off(entries: list[str]) -> bool:
    """Whether an options object, given as its top-level entries with inner brackets left out (`skip: cond()`,
    ` timeout: 5000`), turns its test or describe off: `skip`, `todo` or `fails` with any value but the literal `false`
    (`{ skip: 'reason' }`, `{ skip: !process.env.DB }`, shorthand `{ skip }`), ESC-887. `{ skip: false }`,
    `{ timeout: 5000 }`, `{ retry: 2 }`, `{ tag: '@perf' }` and `{ only: true }` leave it on."""
    for entry in entries:
        key, colon, value = entry.partition(":")
        if key.strip().strip("'\"") in ("skip", "todo", "fails") and (not colon or value.strip() != "false"):
            return True
    return False


def js_test_titles(text: str) -> list[str]:
    """Active JS/TS test and describe titles (`text`: comments already left out). As in the Python reader, a title is
    inactive when its test or a describe that encloses it is `.skip`, `.fixme`, `.todo`, `.skipIf(…)(…)` (or
    `.failing`, `.fails`, `.fail`) or x-prefixed (`xit`, `xcontext`), chains too (`test.describe.fixme(…)`), by the
    alias table (JS_DESCRIBES, JS_TESTS, JS_MODIFIERS: `context.skip(…)`, `suite.todo(…)`, ESC-885), or when a
    top-level statement of its body calls `test.skip(…)`, `test.fixme(…)` or `test.fail(…)`, with or without a
    condition (ESC-1055), or the test context's skip (ESC-882): `<first parameter>.skip(…)` (`(ctx) => { ctx.skip() }`),
    a `skip(…)` destructured from the first parameter (`({ skip }) => { skip() }`), or `this.skip(…)` in a `function`
    body (Mocha). `.runIf(…)`, `.only`, `.for(…)`, `.each(…)`, `concurrent`, `sequential`, `serial` and `parallel`
    stay active (ESC-884), and so does such a call inside an `if` or another function. A test call with no function,
    only its title or its title and an options object (`it('NFR-001 …');`, Mocha pending; `test('NFR-001 …')`,
    Vitest todo), is inactive (ESC-886), and so is a test or describe whose options object, the argument after the
    title, holds `skip`, `todo` or `fails` with any value but the literal `false` (js_options_off, ESC-887).
    Blocks are found by matching brackets from the call that opens each: a closer that does not match the innermost
    open bracket is ignored. A modifier's arguments (`describe.skipIf(!existsSync(join(dir, 'db')))(…)`) are matched
    the same way, to any depth (ESC-883). A string right after a call's `(` (the title) is skipped, but no other
    string, template or regex literal is tracked, so a bracket in one can shift the blocks (a known limit, as with
    comments). One regex pass and one over the calls, and each look back reads only the blanks and names before one
    bracket: linear."""
    blocks: list[tuple[bool, int]] = []  # each call that opens a block: (found off, the call that encloses it or -1)
    tests: list[bool] = []  # whether that call is a test (`it`, `test`, not a describe or a hook)
    titles: list[tuple[str, int]] = []  # each title, and the call it belongs to
    # Open brackets: (bracket, its call or -1, the innermost call at it or -1, where it is, more). `more` is, for the
    # `(` of a modifier's arguments, the call's names so far; for a `(` right inside a test call, whether `function`
    # precedes it; for a `{` right inside a test call, js_skip_names; else None.
    stack: list[tuple[str, int, int, int, object]] = []
    params: dict[int, tuple[int, int, bool]] = {}  # each test call's last parameter list, as js_skip_names takes it
    # The arguments of each test or describe call, and of an object right inside them, read at their top level only
    # (ESC-886, ESC-887), by where their bracket opens: [the text so far, each inner bracket as `()`, `[]`, `{}` or
    # `{off}` (an object js_options_off finds off), where the current stretch of text starts]. Each character is at
    # the top level of one bracket only, so this reads the text once.
    args: dict[int, list] = {}
    marks = {"(": "()", "[": "[]", "{": "{}"}
    pairs = {")": "(", "]": "[", "}": "{"}

    def innermost() -> int:
        return stack[-1][2] if stack else -1

    def test_at_top() -> int:
        """The test call whose `(` is the innermost open bracket, or -1."""
        return stack[-1][1] if stack and stack[-1][1] != -1 and tests[stack[-1][1]] else -1

    def found_off(call: int) -> None:
        blocks[call] = (True, blocks[call][1])

    def push(entry: tuple[str, int, int, int, object]) -> None:
        """Opens a bracket; when the one it opens in has its arguments read, the text before it joins them."""
        if stack and (outer := args.get(stack[-1][3])) is not None:
            outer[0].append(text[outer[1]:entry[3]])
        stack.append(entry)

    def settle(call: int, items: list[str]) -> None:
        """A test or describe call's arguments are all read (`items`: split at top-level commas, the title as `''`).
        A test with no function is pending (ESC-886); an options object after the title can turn it off (ESC-887)."""
        if items and not items[-1].strip():  # a trailing comma
            items.pop()
        options = items[1].strip() if len(items) > 1 and items[1].strip() in ("{}", "{off}") else ""
        if options == "{off}" or (tests[call] and len(items) <= 1 + bool(options)):
            found_off(call)

    def pop(at: int) -> tuple[str, int, int, int, object]:
        """Closes the innermost bracket at `at`, settling its arguments when they were read."""
        entry = stack.pop()
        mark, own = marks[entry[0]], args.pop(entry[3], None)
        if own is not None:
            own[0].append(text[own[1]:at])
            items = "".join(own[0]).split(",")
            if entry[1] != -1:
                settle(entry[1], items)
            elif js_options_off(items):
                mark = "{off}"
        if stack and (outer := args.get(stack[-1][3])) is not None:
            outer[0].append(mark)
            outer[1] = at + 1
        return entry

    def call(names: list[str], paren: int, title: str | None, after: int, block: bool = False) -> None:
        """A call named `names` whose block opens at the `(` at `paren`, or (unless `block`) whose modifier's arguments
        do; `title`: the string right after that `(`, if any; `after`: where the text after it starts."""
        if not block and len(names) > 1 and JS_MODIFIERS.get(names[-1], (False, False))[0]:
            push(("(", -1, innermost(), paren, names))
            return
        if names[0] == "test" and len(names) == 2 and names[1] in ("skip", "fixme", "fail") \
                and len(stack) >= 2 and stack[-1][0] == "{" and stack[-2][1] != -1 and tests[stack[-2][1]]:
            found_off(stack[-2][1])  # a top-level statement of a test's body
        elif stack and stack[-1][0] == "{" and isinstance(stack[-1][4], tuple) and names[1:] == ["skip"] \
                and names[0] in stack[-1][4][0]:
            found_off(stack[-2][1])  # the test context's skip, named like an alias: `(context) => { context.skip() }`
        kind = js_kind(names)
        blocks.append((js_off(names), innermost()))
        tests.append(kind == "test")
        push(("(", len(blocks) - 1, len(blocks) - 1, paren, None))
        if kind is not None:  # its arguments are read (ESC-886, ESC-887)
            args[paren] = [[] if title is None else ["''"], after]
        if title is not None and kind is not None:  # an inactive one is dropped at the end
            titles.append((title, len(blocks) - 1))

    def open_bracket(bracket: str, at: int) -> None:
        more, test = None, test_at_top()
        if test != -1:
            more = js_after_function(text, at) if bracket == "(" \
                else js_skip_names(text, at, params.get(test)) if bracket == "{" else None
        inside = bool(stack) and stack[-1][1] != -1 and stack[-1][3] in args  # right inside a call's arguments
        push((bracket, -1, innermost(), at, more))
        if bracket == "{" and inside:  # maybe its options object: read too (ESC-887)
            args[at] = [[], at + 1]

    def close_bracket(bracket: str, at: int) -> list[str] | None:
        """Closes the innermost bracket if `bracket` matches it; the call's names when it held a modifier's arguments."""
        if not stack or stack[-1][0] != pairs[bracket]:
            return None
        opener, _, _, start, more = pop(at)
        if isinstance(more, list):
            return more
        if opener == "(" and (test := test_at_top()) != -1:
            params[test] = (start, at, bool(more))
        return None

    for m in JS_TOKEN_RE.finditer(text):
        if m.group("call"):
            call(m.group("call").split("."), m.start("cparen"), m.group("title1"), m.end())
        elif m.group("paren") is not None:  # `)` then more of a chain: `)('perf', …)`, `).only(`, or any `)(`
            names = close_bracket(")", m.start())
            if names is None:
                open_bracket("(", m.start("paren"))
            else:  # a modifier's arguments end: the chain goes on
                more_names = m.group("chain").split(".")[1:]
                call(names + more_names, m.start("paren"), m.group("title2"), m.end(), block=not more_names)
        elif m.group("open"):
            open_bracket(m.group("open"), m.start())
        elif m.group("close"):
            close_bracket(m.group("close"), m.start())
        elif stack and stack[-1][0] == "{" and isinstance(stack[-1][4], tuple):  # a call at a test body's top level
            receivers, bare = stack[-1][4]
            if m.group("callee") in (receivers if m.group("dot") else bare):
                found_off(stack[-2][1])
    inactive: list[bool] = []  # in order: a call encloses only later ones
    for off, parent in blocks:
        inactive.append(off or (parent != -1 and inactive[parent]))
    return [title for title, at in titles if not inactive[at]]


def py_test_titles(text: str) -> list[str]:
    """Active Python tests (`def test_*`, in a class or not), as titles that cite like the JS ones. Like
    `it.skip` and `it.failing`, these don't count: a test or class under a skip or expected-failure decorator
    (unittest.skip/skipIf/skipUnless/expectedFailure, pytest.mark.skip/skipif/xfail; only a decorator that is one of
    them, never one that names skip or xfail in its arguments, as a parametrize case does, ESC-916), a module with a
    skipping `pytestmark` (annotated too), a test with a skip among its top-level statements (ESC-828; one inside an
    `if` or a `try` keeps it active); every test of a class with a skipping class-level `pytestmark` or whose `setUp`,
    `asyncSetUp`, `setUpClass`, `setup_method` or `setup_class` skips among its top-level statements (ESC-917,
    ESC-829), and of a module with a top-level `raise SkipTest(…)` or `skip(…, allow_module_level=True)` (ESC-1068) or
    whose `setUpModule` or `setup_module` skips so (ESC-916). A pytest fixture declared `autouse=True` that skips so
    takes its class, or its module when it is defined at the top (ESC-829). A skip is `raise SkipTest(…)`
    (`unittest.SkipTest` too, ESC-641), `self.skipTest(…)`, `pytest.skip(…)`, `pytest.xfail(…)`, or `skip(…)` and
    `xfail(…)` imported from pytest: a `skip` or `xfail` method of another object (`self.player.skip()`,
    `cursor.skip(5)`) is none (ESC-830). A skip marker saved under a name at module or class level
    (`not_ready = pytest.mark.skip(…)`) skips what it decorates, and a test that takes a fixture from the same file
    whose top level skips is inactive, autouse or not (ESC-834). A skip reached indirectly in the same file counts too
    (ESC-699): a skipping fixture named by `@pytest.mark.usefixtures(…)` or taken by another fixture the test takes,
    `pytestmark.append(<skip>)`, a base class found skipped (decorated, or by its setUp or setUpClass) for its
    subclasses, and a skipping fixture applied by a `pytestmark` usefixtures mark (ESC-848). A file that doesn't parse
    (or nests too deep to) has none; a BOM is no code (ESC-833)."""
    try:
        tree = ast.parse(text.removeprefix("\ufeff"))  # read as utf-8-sig: a BOM is no code (ESC-833)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    # What the file calls pytest and unittest, and the names it imports from them: `import pytest as pt`,
    # `from pytest import skip, mark`, `from unittest import skipIf` (ESC-830). Read from its top-level imports.
    # pytest_asyncio too, for its fixtures (ESC-880): `import pytest_asyncio as pa`, `from pytest_asyncio import fixture`.
    pytest_as, unittest_as, imported = {"pytest"}, {"unittest"}, {}  # imported: local name → (module, name)
    asyncio_as = {"pytest_asyncio"}
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                if a.name in ("pytest", "unittest", "pytest_asyncio"):
                    {"pytest": pytest_as, "unittest": unittest_as, "pytest_asyncio": asyncio_as}[a.name].add(
                        a.asname or a.name)
        elif isinstance(stmt, ast.ImportFrom) and stmt.module in ("pytest", "unittest", "pytest_asyncio") \
                and not stmt.level:
            for a in stmt.names:
                imported[a.asname or a.name] = (stmt.module, a.name)

    def is_module(node: ast.AST, names: set[str]) -> bool:
        return isinstance(node, ast.Name) and node.id in names

    def from_pytest(node: ast.AST, *names: str) -> bool:
        """`pytest.<name>` (or its alias's), or `<name>` imported from pytest."""
        if isinstance(node, ast.Attribute):
            return node.attr in names and is_module(node.value, pytest_as)
        return isinstance(node, ast.Name) and imported.get(node.id, ("", ""))[0] == "pytest" \
            and imported[node.id][1] in names

    def says_off(node: ast.AST) -> bool:
        """A skip or expected-failure marker itself: `pytest.mark.skip(…)`, `unittest.skipIf(…)`, `expectedFailure`
        imported from unittest; what it is called with is never read (`pytest.mark.parametrize(…,
        [pytest.param(…, marks=…)])` is active)."""
        if isinstance(node, ast.Call):
            node = node.func
        if isinstance(node, ast.Attribute):
            if node.attr in ("skip", "skipif", "xfail") and from_pytest(node.value, "mark"):
                return True
            return node.attr in ("skip", "skipIf", "skipUnless", "expectedFailure") \
                and is_module(node.value, unittest_as)
        return isinstance(node, ast.Name) and imported.get(node.id) in {
            ("unittest", n) for n in ("skip", "skipIf", "skipUnless", "expectedFailure")}

    def uses_off(node: ast.AST, fixtures: set[str]) -> bool:
        """`pytest.mark.usefixtures(…)` naming a fixture that skips (ESC-699)."""
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "usefixtures" \
            and from_pytest(node.func.value, "mark") \
            and any(isinstance(a, ast.Constant) and a.value in fixtures for a in node.args)

    def marks_off(value: ast.AST | None, fixtures: set[str]) -> bool:
        """A `pytestmark` value: one marker, or a list or tuple of them, any of which skips, or applies a fixture that
        does (ESC-848)."""
        items = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
        return any(says_off(v) or uses_off(v, fixtures) for v in items if v is not None)

    def skips(stmt: ast.AST | None) -> bool:
        """`raise SkipTest(…)`, `raise unittest.SkipTest`, `self.skipTest(…)`, `pytest.skip(…)`, `pytest.xfail(…)`, or
        `skip(…)`/`xfail(…)` imported from pytest; never another object's `skip` or `xfail` method (ESC-830)."""
        if isinstance(stmt, ast.Raise) and stmt.exc is not None:
            exc = stmt.exc.func if isinstance(stmt.exc, ast.Call) else stmt.exc
            return getattr(exc, "attr", getattr(exc, "id", None)) == "SkipTest"
        if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)):
            return False
        func = stmt.value.func
        return (from_pytest(func, "skip", "xfail")
                or (isinstance(func, ast.Attribute) and func.attr == "skipTest" and is_module(func.value, {"self"})))

    def hook_skips(stmt: ast.stmt, names: tuple[str, ...]) -> bool:
        """A setup hook named in `names` that skips among its top-level statements (ESC-917)."""
        return isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name in names \
            and any(skips(s) for s in stmt.body)

    def pytestmark_off(stmt: ast.stmt, fixtures: set[str]) -> bool:
        """`pytestmark = …` that skips, annotated or added to too (ESC-916), in a module or a class (ESC-917), or a
        skip added by `pytestmark.append(…)` or `.extend(…)` (ESC-699)."""
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            func = stmt.value.func
            return isinstance(func, ast.Attribute) and func.attr in ("append", "extend") \
                and is_module(func.value, {"pytestmark"}) and bool(stmt.value.args) \
                and marks_off(stmt.value.args[-1], fixtures)
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            return False
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        return any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets) and marks_off(stmt.value, fixtures)

    def named_marks(body: list[ast.stmt]) -> set[str]:
        """The names a skip marker is saved under in `body`: `not_ready = pytest.mark.skip(…)` (ESC-834)."""
        return {t.id for s in body if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None
                and says_off(s.value) for t in (s.targets if isinstance(s, ast.Assign) else [s.target])
                if isinstance(t, ast.Name)}

    def arg_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
        args = node.args
        return [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]

    def is_fixture(node: ast.AST) -> bool:
        """`pytest.fixture`, `pytest_asyncio.fixture` (or an alias's), or `fixture` imported from either (ESC-880)."""
        if isinstance(node, ast.Attribute) and node.attr == "fixture" and is_module(node.value, asyncio_as):
            return True
        return from_pytest(node, "fixture") or (isinstance(node, ast.Name)
                                                and imported.get(node.id) == ("pytest_asyncio", "fixture"))

    def fixture_of(s: ast.stmt) -> tuple[str, bool] | None:
        """For a pytest fixture (`@pytest.fixture` or `@pytest_asyncio.fixture`, called or not, ESC-880), the name a
        test takes it under (`@pytest.fixture(name=…)` too) and whether it is autouse; None for anything else."""
        if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None
        for d in s.decorator_list:
            if is_fixture(d.func if isinstance(d, ast.Call) else d):
                keywords = d.keywords if isinstance(d, ast.Call) else []
                named = [k.value.value for k in keywords
                         if k.arg == "name" and isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)]
                auto = any(k.arg == "autouse" and isinstance(k.value, ast.Constant) and k.value.value is True
                           for k in keywords)
                return (named[0] if named else s.name), auto
        return None

    def skipping_fixtures(body: list[ast.stmt], outer: set[str]) -> tuple[set[str], bool]:
        """The fixtures a test in `body` can take that skip: the outer ones `body` doesn't define again, and those
        defined in `body` that skip among their top-level statements (ESC-834) or take one that does (ESC-699); and
        whether one of those is autouse, which skips every test of `body` (ESC-829). Each fixture is visited once from
        each fixture that takes it: linear."""
        defs: dict[str, tuple[ast.AST, bool]] = {}
        for s in body:
            if (fixture := fixture_of(s)) is not None:
                defs[fixture[0]] = (s, fixture[1])
        found = outer - defs.keys()
        takers: dict[str, list[str]] = {}  # a fixture → the fixtures in body that take it
        for name, (s, _) in defs.items():
            if any(skips(b) for b in s.body):
                found.add(name)
            for a in arg_names(s):
                takers.setdefault(a, []).append(name)
        queue = list(found)
        while queue:
            for name in takers.pop(queue.pop(), []):
                if name not in found:
                    found.add(name)
                    queue.append(name)
        return found, any(auto and name in found for name, (_, auto) in defs.items())

    def decorated_off(node: ast.AST, marks: set[str], fixtures: set[str]) -> bool:
        """A skip decorator, a name a skip marker is saved under (ESC-834), or `@pytest.mark.usefixtures(…)` naming a
        fixture that skips (ESC-699)."""
        return any(says_off(d) or (isinstance(d, ast.Name) and d.id in marks) or uses_off(d, fixtures)
                   for d in getattr(node, "decorator_list", []))

    def module_skip(stmt: ast.stmt) -> bool:
        if isinstance(stmt, ast.Raise):
            return skips(stmt)
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):  # setUpModule, setup_module (ESC-916)
            return hook_skips(stmt, ("setUpModule", "setup_module"))
        if pytestmark_off(stmt, module_fixtures):
            return True
        return (skips(stmt) and any(k.arg == "allow_module_level" for k in stmt.value.keywords))

    module_fixtures, autouse_off = skipping_fixtures(tree.body, set())
    if autouse_off or any(module_skip(n) for n in tree.body):
        return []

    titles: list[str] = []
    off_classes: set[str] = set()  # the classes found skipped, which their subclasses in the file are too (ESC-699)
    hooks = ("setUp", "asyncSetUp", "setUpClass", "setup_method", "setup_class")

    def walk(nodes: list[ast.stmt], marks: set[str], fixtures: set[str]) -> None:
        for node in nodes:
            if isinstance(node, ast.ClassDef):
                inner, autouse = skipping_fixtures(node.body, fixtures)
                if decorated_off(node, marks, fixtures) or autouse \
                        or any(isinstance(b, ast.Name) and b.id in off_classes for b in node.bases) \
                        or any(pytestmark_off(n, inner) or hook_skips(n, hooks) for n in node.body):
                    off_classes.add(node.name)
                else:
                    walk(node.body, marks | named_marks(node.body), inner)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test") \
                    and not decorated_off(node, marks, fixtures) \
                    and not any(a in fixtures for a in arg_names(node)) \
                    and not any(skips(s) for s in node.body):  # any top-level statement (ESC-828)
                cited = PY_CITE_RE.sub(lambda m: f"{m[1]}-{m[2]}" + (f".{m[3]}" if m[3] else ""), node.name)
                titles.append(re.sub(r"_+", " ", cited).strip())

    walk(tree.body, named_marks(tree.body), module_fixtures)
    return titles


# --- lint: enforcers, read from ESLint's own resolved config (HARN-002) -----------------------------------------
# Never the config's text: a rule a spread preset enables is on, and one turned off for some files is off there. One
# node process, the project's own ESLint (node_modules/eslint, never a download), asks ESLint for the config of every
# file git lists, submodules' too (script extensions first); ESLint answers for the ones it would lint. A rule is a hole
# in a file where the config turns it off, where a configuration comment in the file does as ESLint itself reads it
# (`/* eslint rule: off */`, `<!-- eslint … -->`: the files that may hold one, and those a processor splits into code
# blocks, are linted with a probe rule that asks SourceCode#applyInlineConfig, each code block judged by its own config;
# the last comment for the rule wins; the disable directives are QA-4's: the guard blocks adding one), or where it is
# not set under another config file than the ones that enable it (a nested eslint.config.*, or in ESLint 8's cascade
# the nearest `root: true` .eslintrc* or package.json eslintConfig); not set under an enabling config is its scope. Reading the config runs it (JavaScript), so only the project's own copy of the
# doctor does it, never --brief: the base's judge in CI (ESC-426) and the plugin's hooks (HARN-004), also through a
# linked .keelokit, run no project code and say the lint enforcers went unchecked. Bounded: LINT_TIMEOUT for the process
# group (a child that leaves the group is out of reach: nothing waits for it), stdout and stderr dropped, the answer
# read from a regular file of at most LINT_RESULT_MAX bytes; any other outcome is "couldn't resolve", never a guess.
LINT_TIMEOUT = 60
LINT_MAX_FILES = 20000  # past it, the first ones (script extensions first, then git's order), and a warning says so
LINT_SHOWN = 10  # files named per hole
LINT_RESULT_MAX = 1 << 20
LINT_EXTS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".vue", ".svelte", ".astro")
LINT_SCRIPT = r"""
const fs = await import('node:fs');
const path = await import('node:path');
const [input, output] = process.argv.slice(-2);
const done = (answer) => { fs.writeFileSync(output, JSON.stringify(answer)); process.exit(0); };
const say = (e) => String((e && e.message) || e);
let eslintModule;
try { eslintModule = await import('eslint'); } catch (e) { done({ error: 'ESLint could not be loaded: ' + say(e) }); }
try {
  let { rules, files, shown } = JSON.parse(fs.readFileSync(input, 'utf8'));
  const ESLint = typeof eslintModule.loadESLint === 'function' ? await eslintModule.loadESLint() : eslintModule.ESLint;
  const cwd = process.cwd();
  if (typeof eslintModule.loadESLint !== 'function') {
    // ESLint before 8.57: the class above is the eslintrc one, while the CLI (8.23 on) switches to flat config as that
    // version's own shouldUseFlatConfig says (eslint.config.js only, searched upwards; ESLINT_USE_FLAT_CONFIG where it
    // reads it). Then the eslintrc reading is not what `eslint .` does: say so, never guess (ESC-1086)
    let flat = false, own;
    try { const m = await import('eslint/use-at-your-own-risk'); own = (m.default || m).shouldUseFlatConfig; } catch {}
    if (typeof own === 'function') flat = await own();
    else {
      const [cli, flatSource] = await (async () => {  // lib/cli.js decides; 8.21 and 8.22 have flat-eslint.js unused
        const read = (f) => { try { return fs.readFileSync(f, 'utf8'); } catch { return ''; } };
        try {
          const lib = path.dirname((await import('node:module')).createRequire(path.join(cwd, 'package.json')).resolve('eslint'));
          return [read(path.join(lib, 'cli.js')), read(path.join(lib, 'eslint/flat-eslint.js'))];
        } catch { return ['', '']; }
      })();
      const env = /ESLINT_USE_FLAT_CONFIG/.test(cli + flatSource) ? process.env.ESLINT_USE_FLAT_CONFIG : undefined;
      const found = (d) => {  // find-up's way: a file (or a link to one) named eslint.config.js, cwd and upwards
        for (;;) {
          try { if (fs.statSync(path.join(d, 'eslint.config.js')).isFile()) return true; } catch {}
          const up = path.dirname(d);
          if (up === d) return false;
          d = up;
        }
      };
      flat = /findFlatConfigFile|shouldUseFlatConfig/.test(cli) && (env === 'true' || (env !== 'false' && found(cwd)));
    }
    if (flat) done({ error: `ESLint ${ESLint.version || ''} would use the flat config here, and ESLint before 8.57 with a `
      + 'flat config isn\'t supported; upgrade ESLint to 8.57 or later' });
  }
  const eslint = new ESLint({ cwd });
  // eslintrc mode: 8.57's eslintrc class, or before 8.57 (no configType then) a CLI that would not use flat config
  const legacy = ESLint.configType === 'eslintrc' || typeof eslintModule.loadESLint !== 'function';
  // ESLint 8's eslintrc mode answers for any file; `eslint .` lints scripts there (overrides aside): ask about those
  const listed = files;
  if (legacy) files = files.filter((f) => /\.[cm]?[jt]sx?$/.test(f));
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const level = (v) => {  // 0, 1, 2, or null for what ESLint would not take as a severity
    const s = Array.isArray(v) ? v[0] : v;
    if (typeof s === 'string' && /^(off|warn|error)$/i.test(s.trim())) return ['off', 'warn', 'error'].indexOf(s.trim().toLowerCase());
    const n = Number(s);
    return n === 0 || n === 1 || n === 2 ? Math.abs(n) : null;
  };
  // ESLint 8's cascade: per directory one .eslintrc* (or a package.json with eslintConfig, last); one that is not
  // `root: true` cascades onto its parent's, so the governing config is the nearest root one, else the topmost
  const { createRequire } = await import('node:module');
  const rcRank = ['.eslintrc.js', '.eslintrc.cjs', '.eslintrc.yaml', '.eslintrc.yml', '.eslintrc.json', '.eslintrc', 'package.json'];
  const pkgConfig = (f) => { try { return JSON.parse(fs.readFileSync(f, 'utf8')).eslintConfig; } catch { return undefined; } };
  const rcFiles = new Map();
  const rcUsed = new Set();  // the .eslintrc files a linted file's cascade reads
  if (legacy) for (const f of listed) {
    const base = path.posix.basename(f), dir = path.posix.dirname(f);
    if (!rcRank.includes(base) || (base === 'package.json' && (pkgConfig(f) === undefined || pkgConfig(f) === null))) continue;
    const prev = rcFiles.get(dir);
    if (!prev || rcRank.indexOf(base) < rcRank.indexOf(path.posix.basename(prev))) rcFiles.set(dir, f);
  }
  const stripComments = (t) => {  // JSON with // and /* */ comments, as ESLint 8 reads it; strings kept
    let out = '', i = 0, inString = false;
    while (i < t.length) {
      const c = t[i], n = t[i + 1];
      if (inString) { out += c; if (c === '\\') { out += n === undefined ? '' : n; i += 2; continue; } if (c === '"') inString = false; i += 1; continue; }
      if (c === '"') { inString = true; out += c; i += 1; continue; }
      if (c === '/' && n === '/') { while (i < t.length && t[i] !== '\n') i += 1; continue; }
      if (c === '/' && n === '*') { const end = t.indexOf('*/', i + 2); i = end < 0 ? t.length : end + 2; continue; }
      out += c; i += 1;
    }
    return out;
  };
  const readRc = (f) => {  // an ESLint 8 config file's object (it throws when it can't be read)
    const base = path.posix.basename(f), abs = path.resolve(cwd, f);
    if (base === 'package.json') return pkgConfig(f) || {};
    if (/\.c?js$/.test(base)) return createRequire(abs)(abs) || {};
    const text = fs.readFileSync(f, 'utf8');
    if (!/\.ya?ml$/.test(base)) {
      try { return JSON.parse(stripComments(text)) || {}; } catch {}
    }
    const yaml = createRequire(createRequire(path.join(cwd, 'x.js')).resolve('eslint'))('js-yaml');
    return yaml.load(text) || {};
  };
  const roots = new Map();
  const isRoot = (f) => {  // unreadable or unparsable: root, so its files are judged on their own (fails closed)
    if (!roots.has(f)) { let root = true; try { root = readRc(f).root === true; } catch {} roots.set(f, root); }
    return roots.get(f);
  };
  const configOf = async (file) => {  // the config file that governs this one: ESLint 10's lookup, or the eslintrc cascade
    if (legacy) {
      let top = '';
      for (let dir = path.posix.dirname(file); ; dir = path.posix.dirname(dir)) {
        const rc = rcFiles.get(dir);
        if (rc) { rcUsed.add(rc); top = dir === '.' ? '' : rc; if (isRoot(rc)) return top; }
        if (dir === '.' || dir === '/' || dir === '') return top;
      }
    }
    if (typeof eslint.findConfigFile !== 'function') return '';
    const found = await eslint.findConfigFile(path.resolve(cwd, file));
    return found ? path.relative(cwd, found).split(path.sep).join('/') : '';
  };
  const mayComment = (file) => {  // a file ESLint may read a configuration comment in, in any language's comment syntax
    try { return fs.statSync(file).isFile() && /eslint\s/.test(fs.readFileSync(file, 'utf8')); } catch { return false; }
  };
  const inlineOn = (config) => !(config.linterOptions && config.linterOptions.noInlineConfig) && !config.noInlineConfig;
  const isConfigFile = (f) => /^(eslint\.config\.[cm]?[jt]s|\.eslintrc(\.c?js)?)$/.test(path.posix.basename(f));
  const answer = rules.map((rule) => ({ rule, on: 0, onConfig: 0, elsewhere: 0, replaced: 0, replacedFiles: [], off: 0, files: [], inline: 0, inlineFiles: [], unset: new Map(),
                                        enabling: new Set() }));
  const per = Math.max(1, Math.min(shown, Math.floor(100 / Math.max(1, rules.length))));  // names per list, all rules in 1 MiB
  const note = (list, file) => { if (list.length < per) list.push(file.length > 200 ? file.slice(0, 200) + '…' : file); };
  // A rule counts on a file of a language it can run on (HARN-033). A rule that declares `meta.languages` (@eslint/json,
  // @eslint/css, markdown-preferences) counts where it says, matched against the file's language name (`plugin/name`,
  // `plugin/*`). An undeclared core rule, or one of a plugin that provides no languages (typescript-eslint, react),
  // runs on JavaScript only. An undeclared rule of a plugin that provides languages (@eslint/markdown, jsonc, yml,
  // html-eslint) counts on every file: such rules run on other plugins' languages and on JS through a parser. The
  // plugin is named as ESLint names it (`@scope/…` up to the last `/`, an unscoped id up to the first). A resolved config
  // without a language (ESLint 8, early 9) counts every file.
  const hasKey = (o, k) => Boolean(o) && typeof o === 'object' && Object.prototype.hasOwnProperty.call(o, k);
  const languageNames = new Map();  // language object → every `plugin/name` holding it (JavaScript is `js/js`), found once
  const languageName = (config) => {
    if (!languageNames.has(config.language)) {
      const found = [];
      for (const [pn, plugin] of Object.entries(config.plugins || {})) {
        let languages = {};
        try { languages = Object.entries((plugin && plugin.languages) || {}); } catch { continue; }  // a getter ESLint never reads
        for (const [ln, language] of languages) {
          if (language === config.language && found.length < 50) found.push(`${pn === '@' ? 'js' : pn}/${ln}`);
        }
      }
      languageNames.set(config.language, found);
    }
    return languageNames.get(config.language);
  };
  const written = new WeakMap();  // config → the language name it wrote, as ESLint matches it (`@/` read as `js/`)
  const writtenName = (config) => {
    if (!written.has(config)) {
      let name = null;
      try { const j = typeof config.toJSON === 'function' ? config.toJSON() : null; if (j && typeof j.language === 'string') name = j.language; } catch {}
      written.set(config, name === null ? null : name.startsWith('@/') ? 'js/' + name.slice(2) : name);
    }
    return written.get(config);
  };
  // runsOn: false where the rule never runs, 'js' where it runs only as a JavaScript rule (a core rule, a rule matched
  // through the JavaScript language), true elsewhere it runs.
  const runsOn = (config, rule) => {
    const noLanguage = !config.language || typeof config.language !== 'object';  // ESLint 8, early ESLint 9
    if (noLanguage && (!config.plugins || Array.isArray(config.plugins))) return rule.includes('/') ? true : 'js';  // .eslintrc: plugin names only
    const plugins = config.plugins || {};
    const js = hasKey(plugins['@'], 'languages') ? plugins['@'].languages.js : undefined;
    const isJs = !js || config.language === js;
    const name = !rule.includes('/') ? '@' : rule.startsWith('@') ? rule.slice(0, rule.lastIndexOf('/')) : rule.slice(0, rule.indexOf('/'));
    const own = hasKey(plugins, name) ? plugins[name] : null;
    const id = name === '@' ? rule : rule.slice(name.length + 1);
    const def = own && hasKey(own.rules, id) ? own.rules[id] : null;
    const declared = def && def.meta && Array.isArray(def.meta.languages) ? def.meta.languages.filter((d) => typeof d === 'string') : null;
    if (declared) {  // matched as ESLint's own doesRuleSupportLanguage (lib/config/config.js, ESLint 10.16) matches it
      if (declared.includes('*')) return true;
      // The written name; when the config can't say it (toJSON throws), every name that holds the language object:
      // ESLint refuses a config enabling a rule on a language it doesn't support, so a wider match passes nothing dead.
      const written = writtenName(config);
      const langs = written ? [written] : isJs ? ['js/js', ...languageName(config)] : languageName(config);
      const split = (id) => { const at = id.lastIndexOf('/'); return at < 0 ? [null, id] : [id.slice(0, at), id.slice(at + 1)]; };
      const matched = langs.some((lang) => {
        const [langPlugin, langPart] = split(lang);  // at the last `/`, as ESLint's splitPluginIdentifier
        const host = langPlugin === null ? null : hasKey(plugins, langPlugin) ? plugins[langPlugin] : langPlugin === 'js' ? plugins['@'] : null;
        const names = host && host.meta && host.meta.namespace ? [langPlugin, host.meta.namespace] : [langPlugin];
        return declared.some((d) => {
          if (d === lang) return true;
          const [plugin, part] = split(d);
          return plugin !== null && names.includes(plugin) && (part === '*' || part === langPart);
        });
      });
      return matched && isJs ? 'js' : matched;
    }
    const providesLanguages = Boolean(own && own.languages && typeof own.languages === 'object' && Object.keys(own.languages).length);
    if (name === '@') return isJs ? 'js' : false;
    // An undeclared rule of a plugin that provides no languages. Under another language it counts nowhere (a known
    // limitation: eslint-plugin-format 2 runs on markdown/gfm and css/css, 1.3 runs there and checks nothing; telling
    // them apart would mean running the rule). Under JavaScript it is a data plugin's rule (held to its own files, by
    // the plugin's meta.name) or { plugin }: a JavaScript rule where the file is parsed as JavaScript (counts).
    if (!providesLanguages) {
      if (!isJs) return false;
      const named = own && own.meta && typeof own.meta.name === 'string' ? own.meta.name : '';
      return hasKey(DATA_PLUGINS, named) ? DATA_PLUGINS[named] : { plugin: own };
    }
    return true;
  };
  // runsOn gives such a rule its plugin's own extensions: it counts on those files only (a .vue file's <i18n> block
  // only as a hole), never on a script or another data plugin's files, where it never fires
  // (an entry not starting with `.` is a file name)
  const DATA_PLUGINS = { __proto__: null, 'eslint-plugin-jsonc': ['.json', '.jsonc', '.json5'],
                         'eslint-plugin-yml': ['.yml', '.yaml'], 'eslint-plugin-toml': ['.toml'],
                         'eslint-plugin-package-json': ['package.json'], 'eslint-plugin-pnpm': ['pnpm-workspace.yaml', 'package.json'] };
  // An undeclared plugin rule on a file that is no script: it counts where the file's parser or processor is its own
  // plugin's (graphql-eslint's parser, eslint-plugin-format's plain parser, eslint-plugin-json's processor), the parser
  // by identity or by meta.name (a plain-text parser of another package counts as the plugin's own plain one). Else it is
  // a JavaScript rule (only a hole) where the file is parsed as JavaScript or as plain text: no parser, the JavaScript
  // language's default (espree), a parser of this short list by its meta.name, or a parser without a name on a data
  // file (.json, .yml, .toml…). Under any other parser (html, markdownlint, mdx) it counts.
  const JS_PARSERS = new Set(['jsonc-eslint-parser', 'yaml-eslint-parser', 'toml-eslint-parser', '@typescript-eslint/parser',
                              'typescript-eslint/parser', '@babel/eslint-parser', 'hermes-eslint', 'espree',
                              'eslint-parser-plain', 'parser-plain']);
  const DATA_EXTENSIONS = new Set(['.json', '.jsonc', '.json5', '.yml', '.yaml', '.toml']);
  const PLAIN_PARSERS = new Set(['eslint-parser-plain', 'parser-plain']);
  const ownsParsing = (config, plugin, parserOnly = false) => {  // the file's parser or processor is the plugin's own
    if (!plugin || typeof plugin !== 'object') return false;
    try {
      const parser = config.languageOptions && config.languageOptions.parser;
      const named = (x) => (x && typeof x === 'object' && x.meta && typeof x.meta.name === 'string' ? x.meta.name : null);
      const family = (name) => (PLAIN_PARSERS.has(name) ? 'plain' : name);  // antfu's own plain parser, format's
      if (parser && Object.values(plugin).includes(parser)) return true;
      if (parser && named(parser) !== null && Object.values(plugin).some((x) => named(x) !== null && family(named(x)) === family(named(parser)))) return true;
      const processors = plugin.processors && typeof plugin.processors === 'object' ? Object.values(plugin.processors) : [];
      return !parserOnly && Boolean(config.processor) && processors.includes(config.processor);
    } catch { return false; }
  };
  const parsedAsJs = (config, file) => {
    let parser;
    try { parser = config.languageOptions && config.languageOptions.parser; } catch { return true; }
    if (!parser) return true;
    const plugins = config.plugins || {};
    const js = hasKey(plugins['@'], 'languages') ? plugins['@'].languages.js : null;
    const fallback = js && js.defaultLanguageOptions ? js.defaultLanguageOptions.parser : undefined;
    if (fallback && parser === fallback) return true;
    let name = null;
    try { name = parser.meta && typeof parser.meta.name === 'string' ? parser.meta.name : null; } catch {}
    if (name === null) return DATA_EXTENSIONS.has(path.extname(String(file)));
    return JS_PARSERS.has(name);
  };
  // A script, by its name's extension alone (a processor's code block by its virtual name, `x.md/0.js`). A JavaScript
  // rule (runsOn 'js') is on for a file only if it is a script: JSON, YAML, TOML and the like that a parser lints as
  // JavaScript (jsonc's and yml's presets, a parser recipe) never count as on for it, whatever language they resolve
  // to; off or unset there they are still holes (fail closed). .vue, .svelte and .astro are scripts: eslint-plugin-vue,
  // -svelte and -astro run JavaScript rules on their code.
  const SCRIPTS = new Set(['.js', '.mjs', '.cjs', '.jsx', '.ts', '.mts', '.cts', '.tsx', '.vue', '.svelte', '.astro']);
  const isScript = (file) => SCRIPTS.has(path.extname(String(file)));
  const pluginOf = (config, rule) => {  // the plugin object a rule id names, as runsOn names it
    const plugins = config.plugins || {};
    const name = !rule.includes('/') ? '@' : rule.startsWith('@') ? rule.slice(0, rule.lastIndexOf('/')) : rule.slice(0, rule.indexOf('/'));
    return hasKey(plugins, name) ? plugins[name] : null;
  };
  const plainParsed = (config) => {  // a plain-text parser: no rule but its own plugin's sees anything there
    try {  // only the JavaScript language (or none) parses with languageOptions.parser: markdown/gfm ignores it
      const plugins = config.plugins || {};
      const js = hasKey(plugins['@'], 'languages') ? plugins['@'].languages.js : undefined;
      if (config.language && typeof config.language === 'object' && js && config.language !== js) return false;
      const parser = config.languageOptions && config.languageOptions.parser;
      return Boolean(parser && parser.meta && PLAIN_PARSERS.has(parser.meta.name));
    } catch { return false; }
  };
  const counts = (config, rule, file) => {  // 0: never runs there; 1: counts; 2: counts only as a hole (on is not on)
    const base = countsBy(config, rule, file);  // a file parsed as plain text (a script too: antfu's astro formatter)
    return base === 1 && plainParsed(config) && !ownsParsing(config, pluginOf(config, rule), true) ? 2 : base;
  };
  const countsBy = (config, rule, file) => {
    const runs = runsOn(config, rule);
    if (Array.isArray(runs)) {  // a JSON, YAML or TOML plugin's rule: its own files, .vue only as a hole
      const ext = path.extname(String(file));
      return runs.includes(ext) || runs.includes(path.basename(String(file))) ? 1 : ext === '.vue' ? 2 : 0;
    }
    if (runs && typeof runs === 'object') return isScript(file) || ownsParsing(config, runs.plugin) || !parsedAsJs(config, file) ? 1 : 2;
    return !runs ? 0 : runs === 'js' && !isScript(file) ? 2 : 1;
  };
  const classify = (file, config, where, configs) => {  // configs: the configuration comments ESLint applies, in order
    const set = config.rules || {};
    linted += 1;
    configsSeen.add(where);
    for (const r of answer) {
      const run = counts(config, r.rule, file);
      if (!run || (run === 2 && has(set, r.rule) && level(set[r.rule]))) {  // a file the rule never runs on, or one it is
        if (has(set, r.rule)) r.elsewhere += 1;  // on for but no script: neither on nor a hole, but set there, which
        continue;                                // keeps the rule out of "no file yet" (it is set, only never run)
      }
      if (!has(set, r.rule)) {
        const u = r.unset.get(where) || { count: 0, files: [] };
        u.count += 1; note(u.files, file); r.unset.set(where, u);
      } else if (level(set[r.rule]) === 0) {
        r.off += 1; note(r.files, file);
      } else {
        r.enabling.add(where);
        let last = null;
        for (const c of configs) {
          const rs = (c && c.config && c.config.rules) || {};
          if (has(rs, r.rule) && level(rs[r.rule]) !== null) last = level(rs[r.rule]);
        }
        if (last === 0) { r.inline += 1; note(r.inlineFiles, file); }
        else if (isConfigFile(file)) r.onConfig += 1;  // a rule on only for the config files enforces nothing
        else r.on += 1;
      }
    }
  };
  const configsSeen = new Set();
  const pending = [];  // files ESLint must lint to answer: a configuration comment, or a processor's code blocks
  let linted = 0;
  for (const file of files) {
    if (await eslint.isPathIgnored(file)) continue;
    const config = await eslint.calculateConfigForFile(file);
    if (!config) continue;
    const where = await configOf(file);
    if (config.processor || (inlineOn(config) && mayComment(file))) pending.push({ file, config, where });
    else classify(file, config, where, []);
  }
  if (pending.length) {  // lint them with one probe rule that asks SourceCode#applyInlineConfig, as ESLint applies it
    const read = new Map();  // linted file (a processor's code block too) → { physical, configs }
    const probe = { meta: { schema: [] }, create(context) {
      const source = context.sourceCode || context.getSourceCode();
      const name = path.resolve(cwd, context.filename || context.getFilename());
      const physical = path.resolve(cwd, context.physicalFilename || (context.getPhysicalFilename && context.getPhysicalFilename()) || name);
      read.set(name, { physical, text: source.text, configs: typeof source.applyInlineConfig === 'function' ? source.applyInlineConfig().configs : null });
      return {};
    } };
    const plugin = { rules: { inline: probe } };
    const rule = { 'keelokit-probe/inline': 'error' };
    const options = legacy ? { cwd, plugins: { 'keelokit-probe': plugin }, overrideConfig: { plugins: ['keelokit-probe'], rules: rule } }
                           : { cwd, overrideConfig: { plugins: { 'keelokit-probe': plugin }, rules: rule } };
    let prober;
    try { prober = new ESLint({ ...options, ruleFilter: ({ ruleId }) => ruleId === 'keelokit-probe/inline' }); }
    catch { prober = new ESLint(options); }  // an ESLint without ruleFilter runs every rule on them
    const results = await prober.lintFiles(pending.map((p) => p.file));
    const fatal = new Set(results.filter((r) => (r.messages || []).some((m) => m.fatal)).map((r) => path.resolve(cwd, r.filePath)));
    const comments = (seen) => {
      // ESLint 8.0 to 8.49 has no applyInlineConfig: in eslintrc mode, name the version limit (ESC-1007)
      if (seen.configs === null) done({ error: legacy
        ? `ESLint before 8.50 (here ${ESLint.version || '?'}) can't say which configuration comments it applies; `
          + 'upgrade ESLint to 8.57 or later'
        : 'this ESLint does not say which configuration comments it applies' });
      return seen.configs;
    };
    const byPhysical = new Map();  // physical file → its code blocks' reads (a processor's), grouped once
    for (const [name, seen] of read) {
      if (name === seen.physical) continue;
      if (!byPhysical.has(seen.physical)) byPhysical.set(seen.physical, []);
      byPhysical.get(seen.physical).push([name, seen]);
    }
    for (const p of pending) {
      const abs = path.resolve(cwd, p.file);
      const own = read.get(abs);
      const blocks = byPhysical.get(abs) || [];
      if (!own && !blocks.length && !p.config.processor && !fatal.has(abs)) {
        done({ error: `ESLint did not lint ${p.file} when asked for its configuration comments` });
      }
      // a processor's own file that ESLint never lints itself (only its code blocks): a rule on there is replaced by
      // the blocks' own configs, a hole of its own (never on, never a scope no file is in)
      if (own || !p.config.processor) classify(p.file, p.config, p.where, own && inlineOn(p.config) ? comments(own) : []);
      const blockOn = new Set();  // rules some code block of this file is linted with
      let fileText = null;  // read once per file, not once per block
      if (blocks.length) { try { fileText = fs.readFileSync(abs, 'utf8'); } catch {} }
      for (const [name, seen] of blocks) {  // a processor's code block: its own config, its own comments
        const block = path.relative(cwd, name).split(path.sep).join('/');
        let same = false;
        same = fileText !== null && path.extname(name) === path.extname(abs) && seen.text === fileText;
        const config = same ? p.config : await eslint.calculateConfigForFile(block);
        if (!config) continue;
        classify(block, config, p.where, inlineOn(config) ? comments(seen) : []);
        // a block linted with the rule on, wherever it counts: its file is not one a processor lints without it
        for (const r of answer) if (has(config.rules || {}, r.rule) && level(config.rules[r.rule])) blockOn.add(r.rule);
      }
      if (!own && p.config.processor && blocks.length) for (const r of answer) {  // on for the file, its blocks without it
        const set = p.config.rules || {};
        if (counts(p.config, r.rule, p.file) && has(set, r.rule) && level(set[r.rule]) && !blockOn.has(r.rule)) { r.replaced += 1; note(r.replacedFiles, p.file); }
      }
    }
  }
  // A rule on for no file in the repository (config files aside): whether an exported config block turns it on at all
  // (presets spread, never the text; ESLint 8's overrides, through relative `extends` too, of the .eslintrc files a
  // linted file's cascade reads), and the `files` patterns of those blocks, listed for information only. No glob is
  // matched here (the coordinator's decision after round 7): a block turns it on → a warning, "enabled for no file in
  // the repository yet"; none does → an error. A config whose blocks can't be read leaves the rule unresolved.
  const declared = new Map(answer.map((r) => [r.rule, null]));  // null: no block turns it on; else its patterns
  const unresolved = new Map();
  const idle = answer.filter((r) => !r.on && !r.inline && !r.off && !r.onConfig && !r.replaced && !r.elsewhere);
  if (idle.length && linted) {
    const { pathToFileURL } = await import('node:url');
    const flat = (x, out) => { if (Array.isArray(x)) x.forEach((y) => flat(y, out)); else if (x && typeof x === 'object') out.push(x); return out; };
    const load = async (where) => {  // the blocks a config file exports, as ESLint would load it (jiti for TypeScript)
      const abs = path.resolve(cwd, where);
      if (legacy) {
        const out = [];
        const walk = (file, depth) => {
          const c = readRc(file);
          const visit = (b) => { if (!b || typeof b !== 'object') return; out.push(b); for (const o of b.overrides || []) visit(o); };
          visit(c);
          for (const e of [c.extends || []].flat()) {
            if (typeof e === 'string' && e.startsWith('.') && depth < 8) walk(path.posix.normalize(path.posix.join(path.posix.dirname(file), e)), depth + 1);
          }
        };
        walk(where, 0);
        return out;
      }
      try { return flat(await (await import(pathToFileURL(abs).href)).default, []); } catch (first) {
        try {
          const jiti = await import(pathToFileURL(createRequire(path.join(cwd, 'x.js')).resolve('jiti')).href);
          return flat(await jiti.createJiti(pathToFileURL(abs).href).import(abs, { default: true }), []);
        } catch { throw first; }
      }
    };
    // ESLint 8: the root's .eslintrc, and those a linted file's cascade reads (never a fixture ESLint doesn't load)
    const sources = legacy ? [...new Set([...(rcFiles.has('.') ? [rcFiles.get('.')] : []), ...rcUsed])] : [...configsSeen].filter(Boolean);
    for (const where of sources) {
      let blocks;
      try { blocks = await load(where); } catch (e) {
        for (const r of idle) if (!unresolved.has(r.rule)) unresolved.set(r.rule, `reading the blocks of ${where}: ${say(e)}`);
        continue;
      }
      for (const b of blocks) {
        if (!b.rules || typeof b.rules !== 'object') continue;
        for (const r of idle) {
          if (!has(b.rules, r.rule) || !level(b.rules[r.rule])) continue;
          const list = declared.get(r.rule) || [];
          for (const p of b.files ? [b.files].flat(Infinity) : []) {
            const label = typeof p !== 'string' ? '(a function)' : p.length > 200 ? p.slice(0, 200) + '…' : p;
            if (list.length < shown && !list.includes(label)) list.push(label);
          }
          declared.set(r.rule, list);
        }
      }
    }
  }
  done({ linted, rules: answer.map((r) => ({
    rule: r.rule, on: r.on, onConfig: r.onConfig, elsewhere: r.elsewhere, off: r.off, files: r.files, inline: r.inline, inlineFiles: r.inlineFiles,
    declared: declared.get(r.rule), unresolved: unresolved.get(r.rule) || null,
    replaced: r.replaced, replacedFiles: r.replacedFiles,
    ...((holes) => ({ unset: holes.slice(0, per).map(([where, u]) => ({ config: where, count: u.count, files: u.files })),
                      unsetMore: Math.max(0, holes.length - per) }))([...r.unset].filter(([where]) => !r.enabling.has(where))) })) });
} catch (e) { done({ error: say(e) }); }
"""
LINT_RUNS = False  # main() sets it: the project's own copy, not --brief
_lint: dict = {"targets": set(), "skipped": [], "answer": None}


def printable(text: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in str(text))


def one_line(text: str, limit: int = 300) -> str:
    line = printable(next((s for s in str(text).splitlines() if s.strip()), "")).strip()
    return line if len(line) <= limit else line[:limit] + "…"


def lint_files() -> tuple[list[str], int, int, str | None]:
    """Every file git lists: tracked (inside submodules too) and untracked-not-ignored, script extensions first (ESLint
    decides which it lints); names that are not UTF-8 are counted apart, not asked about. A listed file that is not on
    disk (removed or moved without `git rm`, or outside a sparse checkout) is skipped: ESLint can't lint it.
    → (asked, total, not UTF-8, why git could not list them)."""
    raw: list[bytes] = []
    for args in (["--cached", "--recurse-submodules"], ["--others", "--exclude-standard"]):
        try:
            out = subprocess.run(["git", "ls-files", "-z", *args], cwd=ROOT, capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            return [], 0, 0, f"git ls-files failed: {one_line(e)}"
        if out.returncode != 0:
            return [], 0, 0, f"git ls-files failed: {one_line(out.stderr.decode('utf-8', 'replace')) or out.returncode}"
        raw += out.stdout.split(b"\0")
    names, bad = [], 0
    for name in dict.fromkeys(raw):
        if not name:
            continue
        try:
            text = name.decode("utf-8")
        except UnicodeDecodeError:
            bad += 1
            continue
        if os.path.isfile(os.path.join(ROOT, text)):
            names.append(text)
    files = [f for f in names if f.endswith(LINT_EXTS)] + [f for f in names if not f.endswith(LINT_EXTS)]
    return files[:LINT_MAX_FILES], len(files), bad, None


def read_answer(path: Path) -> tuple[bytes | None, str | None]:
    """The answer file, only if it is a regular file (a FIFO or a link put there blocks or misleads nothing)."""
    import stat
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None, "no answer"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "ESLint's answer is not a regular file"
        chunks, size = [], 0
        while size <= LINT_RESULT_MAX and (chunk := os.read(fd, LINT_RESULT_MAX + 1 - size)):
            chunks.append(chunk)
            size += len(chunk)
        return b"".join(chunks), None
    except OSError:
        return None, "ESLint's answer could not be read"
    finally:
        os.close(fd)


def lint_shape(answer: object) -> bool:
    count = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
    names = lambda v: isinstance(v, list) and all(isinstance(f, str) for f in v)
    rules = answer.get("rules") if isinstance(answer, dict) else None
    return isinstance(rules, list) and count(answer.get("linted")) and all(
        isinstance(r, dict) and isinstance(r.get("rule"), str) and all(count(r.get(k)) for k in ("on", "onConfig", "elsewhere", "replaced", "off", "inline", "unsetMore"))
        and names(r.get("files")) and names(r.get("inlineFiles")) and names(r.get("replacedFiles")) and (r.get("declared") is None or names(r.get("declared")))
        and (r.get("unresolved") is None or isinstance(r.get("unresolved"), str))
        and isinstance(r.get("unset"), list)
        and all(isinstance(u, dict) and isinstance(u.get("config"), str) and count(u.get("count")) and names(u.get("files"))
                for u in r["unset"]) for r in rules)


def run_lint_script(node: str, payload: dict) -> tuple[dict | None, str | None]:
    import signal
    import tempfile
    try:
        tmpdir = tempfile.TemporaryDirectory(prefix="keelokit-lint-", ignore_cleanup_errors=True)
    except OSError as e:
        return None, f"no temporary directory: {one_line(e)}"
    with tmpdir as tmp:
        inp, out = Path(tmp) / "in.json", Path(tmp) / "out.json"
        try:
            inp.write_text(json.dumps(payload), encoding="utf-8")
        except OSError as e:
            return None, f"no temporary directory: {one_line(e)}"
        try:
            proc = subprocess.Popen([node, "--input-type=module", "-e", LINT_SCRIPT, "--", str(inp), str(out)],
                                    cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            return None, f"node could not start: {one_line(e)}"
        timed_out = False
        try:
            proc.wait(timeout=LINT_TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:  # the whole group: a child the config started in it holds nothing up and outlives nothing
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (OSError, AttributeError):
                proc.kill()
            proc.wait()
        if timed_out:
            return None, f"ESLint did not finish within {LINT_TIMEOUT} s"
        raw, why = read_answer(out)
    if why:
        return None, (f"ESLint stopped (exit {proc.returncode}) without an answer" if why == "no answer" else why)
    if len(raw) > LINT_RESULT_MAX:
        return None, "ESLint's answer is too large"
    try:
        answer = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None, "ESLint's answer is not valid JSON"
    if isinstance(answer, dict) and isinstance(answer.get("error"), str):
        return None, one_line(answer["error"])
    if not lint_shape(answer):
        return None, "ESLint's answer is not in the expected shape"
    return {"linted": answer["linted"], "rules": {r["rule"]: r for r in answer["rules"]}}, None


def eslint_installed() -> tuple[bool, str | None]:
    try:
        return any((d / "node_modules/eslint/package.json").is_file() for d in (ROOT, *ROOT.parents)), None
    except OSError as e:
        return False, f"node_modules/eslint could not be read: {one_line(e)}"


def lint_answer() -> tuple[dict | None, str | None]:
    """ESLint's view of every lint rule the rules name, asked once: (answer, None) or (None, why it couldn't)."""
    if _lint["answer"] is None:
        import shutil
        node = shutil.which("node")
        installed, why = eslint_installed() if node else (False, None)
        if not node:
            _lint["answer"] = (None, "node is not on PATH")
        elif why:
            _lint["answer"] = (None, why)
        elif not installed and any((ROOT / n).is_file() for n in (".pnp.cjs", ".pnp.js")):
            _lint["answer"] = (None, "no node_modules/eslint: Yarn Plug'n'Play isn't supported; set nodeLinker: "
                                     "node-modules in .yarnrc.yml and reinstall")
        elif not installed:
            _lint["answer"] = (None, "ESLint is not installed in this project: no node_modules/eslint; install the "
                                     "project's dependencies")
        elif (listed := lint_files())[3]:
            _lint["answer"] = (None, listed[3])
        else:
            files, total, bad, _ = listed
            if total > len(files):
                warnings.append(f"lint enforcers: ESLint was asked about the first {len(files)} of {total} files")
            if bad:
                warnings.append(f"lint enforcers: {bad} file name(s) are not UTF-8, so ESLint was not asked about them")
            _lint["answer"] = run_lint_script(node, {"rules": sorted(_lint["targets"]), "files": files,
                                                      "shown": LINT_SHOWN})
    return _lint["answer"]


def own_copy() -> bool:
    """This file is the project's own .keelokit/bin/doctor.py, reached through no link (the plugin's copy never is)."""
    try:
        links = any(p.is_symlink() for p in (ROOT / ".keelokit", ROOT / ".keelokit/bin"))
        return not links and HERE == (ROOT / ".keelokit/bin").resolve()
    except (OSError, RuntimeError):  # a loop, on Python before 3.13
        return False


def name_list(files: list[str], count: int) -> str:
    more = count - len(files)
    return ", ".join(printable(f) for f in files) + (f" (+{more} more)" if more > 0 else "")


def lint_problem(rid: str, target: str) -> str | None:
    if not LINT_RUNS:
        _lint["skipped"].append(rid)
        return None
    if not [*ROOT.glob("eslint.config.*"), *ROOT.glob(".eslintrc*")]:
        return f"lint rule '{target}' is not enabled (no ESLint config at the repository root)"
    answer, why = lint_answer()
    if not why and (seen := answer["rules"].get(target)) is None:
        why = "ESLint's answer leaves the rule out"
    if why:
        return f"couldn't resolve the ESLint config ({why}), so lint rule '{target}' is not checked"
    linted, rule = answer["linted"], f"lint rule '{target}'"
    if seen["unresolved"]:
        return f"couldn't resolve the ESLint config ({one_line(seen['unresolved'])}), so {rule} is not checked"
    if not seen["on"] and not seen["inline"] and not seen["off"] and not seen["onConfig"] and not seen["replaced"] \
            and not seen["elsewhere"] \
            and linted and seen["declared"] is not None:
        cut = lambda p: printable(p) if len(p) <= 80 else printable(p[:80]) + "…"
        warnings.append(f"rule {rid}: {rule} is enabled for no file in the repository yet"
                        + (" (" + ", ".join(cut(p) for p in seen["declared"]) + ")" if seen["declared"] else ""))
        return None
    if not seen["on"]:  # comments turning it off wherever it is on leave it on for no file (round 8)
        by_comment = ("; a comment turns it off in " + name_list(seen["inlineFiles"], seen["inline"])) if seen["inline"] else ""
        elsewhere = (f"; it is set for {seen['elsewhere']} files of a language it never runs on" if seen["elsewhere"] else "")
        return (f"{rule} is not enabled for any file ESLint lints" + (" but its config files" if seen["onConfig"] else "")
                + by_comment + elsewhere if linted
                else f"ESLint lints no file in this repository, so {rule} enforces nothing")
    holes = []
    if seen["off"]:
        holes.append(f"{rule} is turned off for {seen['off']} of {linted} files ESLint lints: "
                     + name_list(seen["files"], seen["off"]))
    if seen["inline"]:
        holes.append(f"{rule} is turned off for {seen['inline']} of {linted} files ESLint lints: "
                     + name_list(seen["inlineFiles"], seen["inline"]) + " (by a comment in the file)")
    for u in seen["unset"]:
        holes.append(f"{rule} is not set for {u['count']} of {linted} files ESLint lints, under another config "
                     f"({printable(u['config']) or 'none'}): " + name_list(u["files"], u["count"]))
    if seen["unsetMore"]:
        holes[-1] += f" (+{seen['unsetMore']} more configs)"
    if seen["replaced"]:
        holes.append(f"{rule} is on for {seen['replaced']} files whose code blocks a processor lints without it: "
                     + name_list(seen["replacedFiles"], seen["replaced"]) + " (ESLint never lints the file itself)")
    if holes:  # partial coverage: a carve-out is ordinary configuration, so a warning that names the files
        line = "; ".join(holes)
        warnings.append(f"rule {rid}: " + (line if len(line) <= 4000 else line[:4000] + "…"))
    return None


def enforcer_problem(rid: str, ref: str) -> str | None:
    """Why this enforcer can't be trusted to enforce the rule, or None if it looks alive."""
    kind, _, target = ref.partition(":")
    if kind in ("test", "file", "script", "claude-hook", "git-hook"):
        path = target.partition("#")[0] if kind in ("file", "script") else target
        if why := outside(path):
            return f"'{path}' {why}"
    if kind == "ci":
        block = ci_job(target)
        if block is None:
            return f"CI job '{target}' does not exist"
        if re.search(rf"(?m)^\s*continue-on-error:[ \t]*{ALWAYS['true']}", block):
            return f"CI job '{target}' has continue-on-error"
        key = re.match(r"(?:[ \t]*(?:#.*)?\n)*( *)", block).group(1)  # the indent of the job's own keys
        if re.search(rf"(?m)^{key}if:[ \t]*{ALWAYS['false']}", block):
            return f"CI job '{target}' never runs (if: false)"
        steps = re.findall(r"(?m)^\s*-?\s*(?:run|uses):\s*(.+)$", block)
        real = [s for s in steps if not SETUP_STEPS.search(s) and s.strip().strip("'\"") not in ("true", "exit 0", ":", "")]
        return None if real else f"CI job '{target}' has no real step"
    if kind == "git-hook":
        return hook_problem(target)
    if kind == "claude-hook":
        return None if (ROOT / ".keelokit/bin" / target).exists() else f"'.keelokit/bin/{target}' is missing"
    if kind == "test":
        if any(c in target for c in "*?["):
            files, why = repo_glob(target)
            if why:
                return f"'{target}' {why}"
        elif (ROOT / target).is_dir():
            return f"'{target}' is a directory: name a test file, or a glob such as '{target.rstrip('/')}/**/*.spec.ts'"
        else:
            files = [ROOT / target] if (ROOT / target).exists() else []
        if not files:
            return f"no test at '{target}'"
        # A glob (apps/*/e2e/*.spec.ts) is satisfied when at least one match names the rule and
        # has an active test; a plain path must do both itself.
        texts = {f: t for f in files if (t := read_file(f, lenient=True)[0]) is not None}
        live = [f for f, t in texts.items() if re.search(rf"\b{re.escape(rid)}\b", t) and test_titles(t, f.name)]
        if live:
            return None
        rel = ", ".join(str(f.relative_to(ROOT)) for f in files)
        return f"{rel}: no active test that names {rid} (add a comment or title citing it)"
    if kind == "lint":
        return lint_problem(rid, target)
    if kind in ("script", "file"):
        path, _, needle = target.partition("#")  # file:tsconfig.base.json#"strict": true
        if not (ROOT / path).exists():
            return f"'{path}' does not exist"
        if needle:
            text, why = read_file(ROOT / path)
            if why:
                return why
            if needle not in text:
                return f"'{path}' does not contain {needle}"
        return None
    if kind == "review":
        return None if target else "review enforcer needs an agent name"
    return f"unknown enforcer kind '{kind}'"


RULE_FILES = (".keelokit/harness/rules.toml", ".keelokit/rules.local.toml")


def load_rules() -> dict[str, dict]:
    """House rules, plus local ones. A local entry with a house rule's id may only remap that
    rule's enforcers to checks this repo already has (how /keelokit:project-adopt fits existing repos).
    In a pull request (HARN-029) the trunk's rules decide: each one as the trunk defines it (its enforcers, `needs`),
    plus any rule only the pull request has; a rule the pull request drops or remaps is still checked the trunk's way."""
    house, local = (load_toml(ROOT / name, "rule") for name in RULE_FILES)
    rules = combine_rules(house, local, errors)
    if in_pull_request():
        (base_house, ok_house), (base_local, ok_local) = (base_toml(name) for name in RULE_FILES)
        base = combine_rules((base_house or {}).get("rule", []), (base_local or {}).get("rule", []), [])
        rules = {**rules, **base}
        if not (ok_house and ok_local):  # the pull request's own rules can't stand in for the trunk's
            errors.append("pull request: the trunk's rules can't be read, so the rules the pull request drops can't be "
                          "checked (HARN-029)")
    return rules


def combine_rules(house: list[dict], local: list[dict], sink: list[str]) -> dict[str, dict]:
    rules: dict[str, dict] = {}
    for r in house:
        if r.get("id") in rules:
            sink.append(f"rule {r.get('id')}: duplicate id")
        rules[r.get("id", "?")] = {**r, "origin": "house"}
    for r in local:
        rid = r.get("id", "?")
        if rules.get(rid, {}).get("origin") == "house":
            extra = sorted(set(r) - {"id", "enforced_by"})
            if extra:
                sink.append(f"rule {rid}: a local entry for a house rule may only set enforced_by (found {', '.join(extra)})")
            rules[rid] = {**rules[rid], "enforced_by": r.get("enforced_by", [])}
        elif rid in rules:
            sink.append(f"rule {rid}: duplicate id")
        else:
            rules[rid] = {**r, "origin": "local"}
    return rules


EXCEPTIONS = ".keelokit/exceptions.toml"


def check_exceptions(rule_ids: set[str]) -> set[str]:
    """Returns the rules with an active exception. In a pull request (HARN-029) an exception is active only when the
    trunk's exceptions.toml holds an active one for that rule too: a pull request can't excuse itself."""
    active, notes = active_exceptions(load_toml(ROOT / EXCEPTIONS, "exception"), rule_ids, errors)
    if in_pull_request():
        base, _ = base_toml(EXCEPTIONS)  # unreadable: none
        trunk, _ = active_exceptions((base or {}).get("exception", []), rule_ids, [])
        for rid in sorted(active - trunk):
            warnings.append(f"exception for {rid} is not in force in this pull request: the trunk's {EXCEPTIONS} has no "
                            "active one for it (HARN-029; land the exception first)")
        active &= trunk
    warnings.extend(note for rid, note in notes if rid in active)
    return active


def active_exceptions(entries: list[dict], rule_ids: set[str], sink: list[str]) -> tuple[set[str], list[tuple[str, str]]]:
    """(the rules an exception of `entries` excuses today, a note for each); what's wrong with one goes to `sink`."""
    today = dt.date.today()
    active, notes = set(), []
    for e in entries:
        rid = e.get("rule", "?")
        missing = [k for k in ("rule", "reason", "approver", "expires") if not e.get(k)]
        if missing:
            sink.append(f"exception for {rid}: missing {', '.join(missing)}")
            continue
        if rid not in rule_ids:
            sink.append(f"exception for {rid}: no such rule")
        expires = e["expires"]
        if expires != "permanent":
            if isinstance(expires, str):
                try:
                    expires = dt.date.fromisoformat(expires)
                except ValueError:
                    sink.append(f"exception for {rid}: 'expires' is not a date (YYYY-MM-DD) or 'permanent' ({expires!r})")
                    continue
            if expires < today:
                sink.append(f"exception for {rid}: expired on {expires}")
                continue
        active.add(rid)
        notes.append((rid, f"exception for {rid} until {expires}: {e['reason']}"))
    return active, notes


# --- The bounds of .keelokit/guard-allow.toml entries (HARN-020) ---------------------------------
# bin/guard.py keeps its own copy of everything between here and "end of the bounds" (allow_problem and
# allow_matches there): change both together (a test compares them).
ALLOW_RULES = ("SEC-1", "SEC-2", "QA-4")  # QA-4: exact paths only (HARN-003)
ALLOW_WILDCARDS = "*?["


def allow_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def allow_parts(value: str) -> list[str] | None:
    parts = value.split("/")
    return None if "\\" in value or any(p in ("", ".", "..") for p in parts) else parts


def allow_problem(entry: dict, today: dt.date) -> str | None:
    """Why an [[allow]] entry is not active (invalid, unbounded or expired), or None when it is."""
    if entry.get("rule") not in ALLOW_RULES:
        return "rule is SEC-1, SEC-2 or QA-4"
    if not allow_text(entry.get("reason")) or not allow_text(entry.get("approver")):
        return "needs a reason and an approver"
    path, glob = entry.get("path"), entry.get("glob")
    if (path is None) == (glob is None):
        return "needs exactly one of path or glob"
    if entry["rule"] == "QA-4" and glob is not None:
        return "a QA-4 entry names one file with path (no glob)"
    if path is not None:
        parts = allow_parts(path) if allow_text(path) else None
        if parts is None or any(c in path for c in ALLOW_WILDCARDS):
            return "path is a file relative to the repo root: no leading / or ./, no .., no wildcards, no trailing /"
    else:
        parts = allow_parts(glob) if allow_text(glob) else None
        if parts is None or len(parts) < 2 or "**" in glob or any(c in "[]" for c in glob) \
                or any(c in ALLOW_WILDCARDS for d in parts[:-1] for c in d):
            return "glob is directory/pattern: a literal directory, only * and ? in the file name, no **, no .., no [ or ]"
        if len(re.sub(r"[*?]", "", parts[-1])) < 2:
            return "glob's file name needs at least two literal characters"
    expires = entry.get("expires")
    if expires is not None and expires != "permanent":
        if isinstance(expires, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
            try:
                expires = dt.date.fromisoformat(expires)
            except ValueError:
                return "expires is a date (YYYY-MM-DD) or permanent"
        if not isinstance(expires, dt.date) or isinstance(expires, dt.datetime):
            return "expires is a date (YYYY-MM-DD) or permanent"
        if expires < today:
            return f"expired on {expires}"
    return None
# --- end of the bounds -----------------------------------------------------------------------------


def check_guard_allow() -> None:
    """.keelokit/guard-allow.toml: every entry valid and bounded, pointing at a file that exists; each active
    one is listed. Not an exception: an allowed path never excepts a rule from the enforcer checks."""
    name = ".keelokit/guard-allow.toml"
    today = dt.date.today()
    for i, e in enumerate(load_toml(ROOT / name, "allow"), 1):
        what = f"{name}: [[allow]] #{i}"
        if why := allow_problem(e, today):
            errors.append(f"{what}: {why}")
            continue
        target = e.get("path") or e["glob"]
        if e["rule"] == "QA-4" and any((ROOT / "/".join(target.split("/")[:i])).is_symlink()
                                       for i in range(1, target.count("/") + 2)):  # lstat only: a loop never raises
            errors.append(f"{what}: {target} is a link, or under one: a QA-4 entry names the file itself "
                          "(the guard refuses it)")
            continue
        if e["rule"] == "QA-4" and (ROOT / target).is_file() and (ROOT / target).stat().st_nlink > 1:
            errors.append(f"{what}: {target} has another hard link: a QA-4 entry names the file itself "
                          "(the guard refuses it)")
            continue
        if "path" in e:
            found = (ROOT / target).is_file()
        else:
            files, why = repo_glob(target)
            found = bool(files)
            if why:
                errors.append(f"{what}: glob {why}")
                continue
        if not found:
            errors.append(f"{what}: {target} matches no file in the repo")
            continue
        warnings.append(f"guard allows {e['rule']} at {target} until {e.get('expires', 'permanent')}: "
                        f"{e['reason']} (approved by {e['approver']})")


_ledger_runs: dict[tuple[str, ...], tuple[dict | None, str]] = {}


def ledger_json(*args: str) -> tuple[dict | None, str]:
    """`ledger.py <args> --json`, parsed, run once per doctor run: (data, "") or (None, why)."""
    if args not in _ledger_runs:
        why, data = "", None
        try:
            out = subprocess.run([*ledger_cmd(), *args, "--json"], cwd=ROOT,
                                 capture_output=True, text=True, timeout=60)
            why = (out.stderr.strip().splitlines() or [""])[-1]
            data = json.loads(out.stdout) if out.returncode in (0, 1) else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            data = None
        _ledger_runs[args] = (data if isinstance(data, dict) else None, why)
    return _ledger_runs[args]


def check_corrections() -> None:
    """The ledger's corrections (backlog/ledger-corrections.toml): ledger.py checks them (docs/ledger.md,
    "Corrections file") and the doctor reports its CORRECTION_* differences: errors stay errors."""
    if not own_tool("ledger.py").is_file():
        return
    data, why = ledger_json("check")
    diffs = data.get("diffs") if data else None
    if not isinstance(diffs, list):
        warnings.append(f"ledger: the corrections could not be checked ({why or 'run `python3 .keelokit/bin/ledger.py check`'})")
        return
    for d in diffs:
        if isinstance(d, dict) and str(d.get("code", "")).startswith("CORRECTION_"):
            (errors if d.get("level") == "error" else warnings).append(f"{d['code']}: {d.get('detail', '')}")


# --- LEDGER-1: the pieces that keep the ledger complete are alive (docs/ledger.md, "Mechanisms") -------
# Each hook of .githooks/ (LEDGER-009, LEDGER-010) and the ledger.py command it has to run.
LEDGER_HOOKS = {"commit-msg": "ledger.py hook msg", "prepare-commit-msg": "ledger.py hook prepare",
                "pre-push": "ledger.py prepush"}
# The differences that are errors under enforce = "block" (warnings under "warn"): ledger.py's attribution_diffs.
ATTRIBUTION_CODES = {"UNATTRIBUTED", "UNKNOWN_STORY", "BAD_CATEGORY", "STORY_NO_BODY", "SQUASH_LOST_TRAILERS"}
BLOCK_WINDOW = 3 * 86400  # docs/ledger.md decision 6: 3 days in a row with zero unattributed commits ...
BLOCK_COMMITS = 20        # ... and at least 20 commits in that window
UPGRADE = "/keelokit:harness-upgrade brings it"


def snapshot_branch(table: object) -> str:
    """`[ledger] snapshot` of a [ledger] table: the branch, or "" when it is switched off."""
    snapshot = table.get("snapshot", "keelokit/ledger") if isinstance(table, dict) else "keelokit/ledger"
    return snapshot.strip() if isinstance(snapshot, str) else "keelokit/ledger"


def ledger_config() -> dict:
    """`[ledger]` of .keelokit/state.toml (its keys have the defaults docs/ledger.md gives: enforce block, the
    snapshot on); ledger.py reports a value it can't use."""
    table = state().get("ledger", {})
    return table if isinstance(table, dict) else {}


def workflow_steps(block: str) -> list[str]:
    """The steps of one job's text, each with its lines (a step starts at a `-` at the indent of the first)."""
    m = re.search(r"(?m)^ *steps:[ \t]*(?:#.*)?\n", block)
    if not m:
        return []
    steps: list[list[str]] = []
    indent = None
    for line in block[m.end():].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        lead = len(line) - len(line.lstrip(" "))
        dash = re.match(r"( *)-(?:\s|$)", line)
        if indent is None:
            if not dash:
                break
            indent = lead
        if lead < indent or (lead == indent and not dash):
            break
        if dash and lead == indent:
            steps.append([line])
        else:
            steps[-1].append(line)
    return ["\n".join(s) for s in steps]


def workflow_job_texts(text: str) -> dict[str, str]:
    """Job id -> its text, for one workflow file (the jobs sit at the indent of the first one)."""
    jobs = re.search(r"(?ms)^jobs:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^[^\s#]|\Z)", text)
    indent = jobs and re.search(r"(?m)^( +)[^\s#]", jobs.group(1))
    if not indent:
        return {}
    n = len(indent.group(1))
    return {m.group(1): m.group(2) for m in re.finditer(
        rf"(?ms)^ {{{n}}}([\w-]+):[ \t]*(?:#[^\n]*)?\n(.*?)(?=^ {{{n}}}[\w-]+:|\Z)", jobs.group(1))}


def workflow_events(text: str) -> set[str]:
    """The events a workflow runs on, from its top-level `on:` (a scalar, a list or a mapping; comments and the
    keys under each event never count). A `push` filtered to tags only is `push-tags`: a release, not the trunk."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    at = next((i for i, ln in enumerate(lines) if re.match(r"['\"]?on['\"]?:", ln)), None)
    if at is None:
        return set()
    inline = re.sub(r"\s#.*$", "", lines[at].split(":", 1)[1]).strip()
    if inline:
        return set(re.findall(r"[\w-]+", inline))
    body = []
    for ln in lines[at + 1:]:
        if not ln.startswith((" ", "\t")):
            break
        body.append(ln)
    if not body:
        return set()
    n = len(body[0]) - len(body[0].lstrip())
    events: set[str] = set()
    for i, ln in enumerate(body):
        if len(ln) - len(ln.lstrip()) != n:
            continue
        m = re.match(r"\s*(?:-\s*)?['\"]?([\w-]+)['\"]?\s*(:|$)", ln)
        if not m:
            continue
        event = m.group(1)
        if event == "push":
            under = []
            for sub in body[i + 1:]:
                if len(sub) - len(sub.lstrip()) <= n:
                    break
                under.append(sub)
            keys = {k.group(1) for sub in under if (k := re.match(r"\s*([\w-]+)\s*:", sub))}
            if keys & {"tags", "tags-ignore"} and not keys & {"branches", "branches-ignore"}:
                event = "push-tags"
        events.add(event)
    return events


FLOW_OFF = re.compile(r"(?:^|[{,\s])if:[ \t]*(?P<q>['\"]?)(?:false|\$\{\{\s*false\s*\}\})(?P=q)[ \t]*(?:[,}#]|$)",
                      re.I | re.M)
FLOW_SOFT = re.compile(r"(?:^|[{,\s])continue-on-error:[ \t]*(?P<q>['\"]?)(?:true|\$\{\{\s*true\s*\}\})(?P=q)"
                       r"[ \t]*(?:[,}#]|$)", re.I | re.M)
LEDGER_CHECK = re.compile(r"\bledger\.py[ \t]+check[ \t]+--ci\b")


def run_script(step: str) -> str:
    """The shell text of a step's `run:` (one line, a block scalar, or a flow mapping's value); "" without one. A
    folded scalar (`>`) is one line, as YAML reads it."""
    m = re.search(r"(?m)^([ \t-]*)run:[ \t]*([|>][-+0-9]*)?[ \t]*(.*)$", step)
    if not m:
        flow = re.search(r"[{,][ \t]*run:[ \t]*([^,}]*)", step)
        return flow.group(1).strip().strip("'\"") if flow else ""
    if not m.group(2):
        return m.group(3).split(" #")[0].strip().strip("'\"")
    lines, deeper = [], len(m.group(1)) + 1
    for line in step[m.end():].splitlines()[1:]:
        if line.strip() and len(line) - len(line.lstrip(" ")) < deeper:
            break
        lines.append(line.strip())
    return (" " if m.group(2).startswith(">") else "\n").join(lines)


SHELL_OPENS = ("if", "case", "for", "while", "until", "select")
SHELL_CLOSES = ("fi", "esac", "done", "}")


def live_ledger_step(step: str) -> str | None:
    """None when this step runs `ledger.py check --ci` so that its failure fails the job (GitHub runs `run:` under
    `bash -e`: `&&`, `;` and redirections keep it); "absent" when it doesn't run it at all (the command only in its
    name); else why it can't fail the job: an `exit 0` before it outside any if/case/loop, or `||`, a pipe (no
    pipefail) or `&` after it on its line."""
    lines = [ln.strip() for ln in run_script(step).splitlines() if ln.strip() and not ln.strip().startswith("#")]
    at = next((i for i, ln in enumerate(lines) if LEDGER_CHECK.search(ln)), None)
    if at is None:
        return "absent"
    depth = 0
    for ln in lines[:at]:
        words = re.findall(r"[\w{}]+", ln)
        depth += sum(w in SHELL_OPENS for w in words) + ln.endswith("{") - sum(w in SHELL_CLOSES for w in words)
        if depth <= 0 and re.fullmatch(r"exit(\s+0)?\s*;?", ln):
            return "never reaches the command (an `exit 0` comes first)"
    rest = LEDGER_CHECK.split(lines[at], 1)[1]
    pipefail = any("pipefail" in ln for ln in lines[:at])
    if "||" in rest or (re.search(r"(?<!\|)\|(?!\|)", rest) and not pipefail) or re.search(r"(?<![&>0-9])&\s*$", rest):
        return "hides its failure (`||`, a pipe or `&` after the command)"
    if FLOW_SOFT.search(step):
        return "has continue-on-error"
    if FLOW_OFF.search(step):
        return "never runs (if: false)"
    return None


def dead_job(job: str, jobs: dict[str, str], seen: frozenset = frozenset()) -> str | None:
    """Why this job of one workflow never fails it, or None: missing, continue-on-error, `if: false`, or a job it
    needs that is dead (GitHub skips a job whose needs did not succeed)."""
    block = jobs.get(job)
    if block is None:
        return f"CI job '{job}' does not exist"
    if re.search(rf"(?m)^\s*continue-on-error:[ \t]*{ALWAYS['true']}", block):
        return f"CI job '{job}' has continue-on-error"
    key = re.match(r"(?:[ \t]*(?:#.*)?\n)*( *)", block).group(1)
    if re.search(rf"(?m)^{key}if:[ \t]*{ALWAYS['false']}", block):
        return f"CI job '{job}' never runs (if: false)"
    needs: list[str] = []
    if m := re.search(rf"(?m)^{key}needs:[ \t]*(.*)$", block):
        if inline := m.group(1).split("#")[0].strip():
            needs = re.findall(r"[\w-]+", inline)
        else:
            for line in block[m.end() + 1:].splitlines():
                if not (item := re.match(rf"{key}[ \t]+-[ \t]*([\w-]+)", line)):
                    break
                needs.append(item.group(1))
    for need in needs:
        if need not in seen and (why := dead_job(need, jobs, seen | {job})):
            return f"CI job '{job}' needs '{need}': {why}"
    return None


def ledger_ci_workflows() -> tuple[list[tuple[str, dict[str, str], set[str]]], str | None]:
    """The workflows that hold a live `ledger.py check --ci` step for pushes or pull requests, each with its jobs and
    events; when there is none, why. Files are read in name order and each on its own: a job of the same name in
    another workflow (the release workflow's tag-only snapshot) never stands in for this one's. A reusable workflow
    (`on: workflow_call`) runs on the events of the workflows that call it (`uses: ./.github/workflows/<file>`)."""
    texts = {rel(p): read(p) or "" for p in sorted((ROOT / ".github/workflows").glob("*.y*ml"))}
    jobs_of = {path: workflow_job_texts(text) for path, text in texts.items()}
    events = {path: workflow_events(text) for path, text in texts.items()}
    for path, jobs in jobs_of.items():
        for block in jobs.values():
            for called in re.findall(r"(?m)^\s*uses:[ \t]*['\"]?\./(\.github/workflows/[\w.-]+)", block):
                if called in events and "workflow_call" in events[called]:
                    events[called] |= events[path] - {"workflow_call"}
    found: list[tuple[str, dict[str, str], set[str]]] = []
    why = None
    for path, jobs in jobs_of.items():
        live = False
        for job, block in jobs.items():
            for step in workflow_steps(block):
                if not LEDGER_CHECK.search(step) or (problem := live_ledger_step(step)) == "absent":
                    continue
                if problem is None and not events[path] & {"push", "pull_request"}:
                    problem = f"is in {path}, which runs on no push to a branch or pull_request"
                if problem is None and (job_why := dead_job(job, jobs)):
                    problem = f"is in a job that never fails the run ({job_why})"
                if problem is None:
                    live = True
                    break
                why = why or f"the CI step that runs `python3 .keelokit/bin/ledger.py check --ci` (job '{job}') {problem}"
            if live:
                break
        if live:
            found.append((path, jobs, events[path]))
    if found:
        return found, None
    return [], why or (f"no CI step runs `python3 .keelokit/bin/ledger.py check --ci` (LEDGER-010's "
                       f"\"Ledger attribution\"; {UPGRADE})")


def calls(text: str | None, call: str) -> bool:
    """Whether a hook's text runs `call` on a line that isn't a comment (quotes around the path don't matter)."""
    return any(call in re.sub(r"['\"]", "", line) for line in (text or "").splitlines()
               if line.strip() and not line.lstrip().startswith("#"))


def ledger_hook_problems(hooks_dir: str) -> list[tuple[str, bool]]:
    """(problem, shared) for the ledger's hooks: each shipped in .githooks/, executable, running its ledger.py
    command on a line that isn't a comment; prepare-commit-msg installed where git runs it (commit-msg and pre-push
    are LEDGER-1's own git-hook enforcers, which the rule loop checks); and a hooks path elsewhere whose hooks of
    these names don't run the ledger. A hook git can't run (missing, not executable) where the hooks path is
    .githooks is the git-hook check's one line, never a second one here."""
    problems: list[tuple[str, bool]] = []
    ours = (ROOT / hooks_dir).resolve() == (ROOT / ".githooks").resolve()
    husky = (ROOT / hooks_dir).resolve() == (ROOT / ".husky/_").resolve()
    for name, call in LEDGER_HOOKS.items():
        shipped = ROOT / ".githooks" / name
        text, why = read_file(shipped, lenient=True) if shipped.is_file() else (None, None)
        installed = hook_problem(name) if ours or name == "prepare-commit-msg" else None
        if name == "prepare-commit-msg" and installed:
            problems.append((installed, True))
        if why:
            problems.append((why, False))
        elif text is None:
            if not installed:
                problems.append((f"'.githooks/{name}' is missing ({UPGRADE})", False))
        elif not calls(text, call):
            problems.append((f"'.githooks/{name}' does not call `{call}` ({UPGRADE})", False))
        elif not os.access(shipped, os.X_OK) and not installed:
            problems.append((f"'.githooks/{name}' is not executable, so git never runs it "
                             f"(a human runs `chmod +x .githooks/{name}`)", False))
        run = ROOT / ".husky" / name if husky else ROOT / hooks_dir / name
        if not ours and run.is_file() and not calls(read_file(run, lenient=True)[0], call):
            problems.append((f"core.hooksPath is '{hooks_dir}', so git runs '{rel(run)}', which does not call "
                             f"`{call}`: the ledger's {name} never runs (`git config core.hooksPath .githooks`)", False))
    return problems


def first_parent_arrivals(trunk_sha: str, since_sha: str, moves: dict[str, int]) -> tuple[dict[str, int], int | None]:
    """sha -> when it reached the trunk, for the trunk commits after `since`, and when `since` did: the arrival of
    the first-parent commit that brought it, from moves.toml's exact time when it has one, else that commit's
    committer date. Never the clock (decision 6 is read from the history)."""
    graph: dict[str, list[str]] = {}
    for line in git("rev-list", "--parents", trunk_sha, f"^{since_sha}").splitlines():
        sha, *parents = line.split()
        graph[sha] = parents
    times = {}
    for line in git("log", "--first-parent", "--format=%H %ct", trunk_sha, "--").splitlines():
        sha, _, ct = line.partition(" ")
        if ct.isdigit():
            times[sha] = moves.get(sha, int(ct))
    chain = git("rev-list", "--first-parent", trunk_sha).split()
    # `since` reached the trunk with the oldest first-parent commit that holds it (itself when it is on that
    # chain). The chain, newest first, holds it from the newest down to that one: a binary search.
    lo, hi = 0, len(chain) - 1
    if since_sha not in times:
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if subprocess.run(["git", "merge-base", "--is-ancestor", since_sha, chain[mid]], cwd=ROOT,
                              capture_output=True).returncode == 0:
                lo = mid
            else:
                hi = mid - 1
    since_at = times.get(since_sha, times.get(chain[lo]) if chain else None)
    arrival: dict[str, int] = {}
    for f in reversed([s for s in chain if s in graph]):  # oldest first: a merge brings only what no earlier one did
        at = times.get(f)
        if at is None:
            continue
        arrival[f] = at
        todo = list(graph[f][1:])
        while todo:
            c = todo.pop()
            if c in graph and c not in arrival:
                arrival[c] = at
                todo += graph[c]
    return arrival, since_at


MOVE_ROW = re.compile(r'sha = "([0-9a-f]{40})"\nseen = "([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)"\n'
                      r'run = "[^"\n]*"\nexact = (true|false)\n(left = )?')


def snapshot_moves(branch: str) -> dict[str, int]:
    """sha -> epoch of the exact rows (not `left`) of origin/<branch>'s moves.toml (LEDGER-011); {} without one.
    Only `ledger.py snapshot` writes it, always in this one layout (ledger.py's moves_toml): a row in any other
    shape, or bytes that aren't UTF-8, count as no row, so a reading never takes a time that isn't one."""
    found: dict[str, int] = {}
    if not branch:
        return found
    out = subprocess.run(["git", "show", f"refs/remotes/origin/{branch}:moves.toml"], cwd=ROOT, capture_output=True)
    try:
        text = out.stdout.decode("utf-8") if out.returncode == 0 else ""
    except UnicodeDecodeError:
        return found
    for block in text.split("[[move]]\n")[1:]:
        m = MOVE_ROW.match(block)
        if m and m[3] == "true" and not m[4]:
            try:
                at = dt.datetime.strptime(m[2], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            except ValueError:
                continue
            found[m[1]] = int(at.timestamp())
    return found


def block_readiness(facts: dict, diffs: list, since_sha: str, snapshot: str) -> str:
    """Under enforce = "warn": whether the trunk history earns `block` (docs/ledger.md decision 6): in the last 3
    days of it (ending at the newest commit's arrival, not now) at least 20 commits, none unattributed, `since` on
    the trunk at least that long, and no difference that `block` would make an error."""
    blocking = [d for d in diffs if isinstance(d, dict)
                and (d.get("level") == "error" or d.get("code") in ATTRIBUTION_CODES)]
    if blocking:
        return f"block: not yet, {len(blocking)} difference(s) `block` would refuse (`ledger.py check`)"
    arrival, since_at = first_parent_arrivals(facts["trunk_sha"], since_sha, snapshot_moves(snapshot))
    if not arrival or since_at is None:
        return "block: not yet, no commits since [ledger] since"
    end = max(arrival.values())
    if end - since_at < BLOCK_WINDOW:
        return "block: not yet, less than 3 days of trunk history since [ledger] since"
    window = [s for s, at in arrival.items() if at > end - BLOCK_WINDOW]
    if len(window) < BLOCK_COMMITS:
        return f"block: not yet, {len(window)} of {BLOCK_COMMITS} commits in the last 3 days of the trunk"
    return (f'recommend enforce = "block": the last 3 days of the trunk hold {len(window)} commits, all attributed, '
            "and no error difference (a person or the coordinator switches it in .keelokit/state.toml)")


def snapshot_problems(workflows: list[tuple[str, dict[str, str], set[str]]], snapshot: str) -> list[str]:
    """LEDGER-011's snapshot jobs (`ledger-config`, `ledger-snapshot`), alive in a workflow that runs on a push to a
    branch (the one with the ledger step, or the one that calls it); [] when one has both. A tag-only release
    workflow, or one for pull requests only, never runs it for the trunk."""
    tail = (f"LEDGER-011's snapshot runs there on every push to the trunk while [ledger] snapshot is \"{snapshot}\" "
            f"({UPGRADE}; snapshot = \"\" turns the snapshot off)")
    on_push = [(rel(p), workflow_job_texts(text)) for p in sorted((ROOT / ".github/workflows").glob("*.y*ml"))
               if "push" in workflow_events(text := read(p) or "")]
    on_push.sort(key=lambda w: not any(w[0] == path for path, _, _ in workflows))  # the ledger step's first
    if not on_push:
        return [f"CI job 'ledger-snapshot' never runs: no workflow runs on a push to a branch "
                f"(the ledger step is in {', '.join(p for p, _, _ in workflows)}); {tail}"]
    first: list[str] = []
    for path, jobs in on_push:
        problems = [f"{p} in {path}, which runs on a push: {tail}"
                    for job in ("ledger-config", "ledger-snapshot") if (p := dead_job(job, jobs))]
        if not problems:
            return []
        first = first or problems
    return first


def check_ledger(rules: dict[str, dict], excepted: set[str]) -> str | None:
    """LEDGER-1 (docs/ledger.md, "Mechanisms"): every piece that keeps the ledger complete is alive — the hooks of
    .githooks/ and git running them, the CI's `ledger.py check --ci` step in a workflow for pushes or pull requests,
    the snapshot jobs in that same workflow unless `[ledger] snapshot = ""`, `[ledger] since` on the trunk (the
    corrections are check_corrections'). Like any rule's, its problems are errors, or warnings under a dated
    exception. Returns the Ledger line: the share of unattributed commits since `since` and, under `warn`, whether
    to switch to `block` (only recommended: the doctor never writes `enforce`)."""
    rid = "LEDGER-1"
    if rid not in rules or rid in not_applicable:
        return None
    hooks_dir = git("rev-parse", "--git-path", "hooks").strip() or ".git/hooks"
    problems = ledger_hook_problems(hooks_dir)
    workflows, why = ledger_ci_workflows()
    if why:
        problems.append((why, False))
    cfg = ledger_config()
    snapshot = snapshot_branch(cfg)
    if in_pull_request():  # HARN-029: the snapshot jobs are checked unless the trunk's [ledger] switches them off too
        base, ok = base_toml(".keelokit/state.toml")
        trunk = snapshot_branch((base or {}).get("ledger", {})) if ok else "keelokit/ledger"
        snapshot = trunk or snapshot
    if snapshot and workflows:
        problems += [(p, False) for p in snapshot_problems(workflows, snapshot)]
    enforce = cfg.get("enforce", "block")
    enforce = "warn" if isinstance(enforce, str) and enforce.strip() == "warn" else "block"  # as ledger.py reads it
    tail = f' · enforce = "{enforce}"'
    line = None
    if own_tool("ledger.py").is_file():
        facts, why = ledger_json()
        since = facts.get("unattributed", {}).get("since") if facts and isinstance(facts.get("unattributed"), dict) else None
        if not facts or not isinstance(facts.get("unattributed"), dict):
            line = f"Ledger: unknown ({why or 'run `python3 .keelokit/bin/ledger.py check`'}){tail}"
        elif facts.get("history") != "complete":
            line = f"Ledger: the history is cut, so the share is unknown (`ledger.py history --ensure`){tail}"
        elif not since or not isinstance(since, str):
            line = f"Ledger: no [ledger] since, so attribution is not required yet{tail}"
        else:
            since_sha = git("rev-parse", "--verify", "--quiet", f"{since}^{{commit}}").strip()
            on_trunk = bool(since_sha) and subprocess.run(
                ["git", "merge-base", "--is-ancestor", since_sha, facts["trunk_sha"]], cwd=ROOT,
                capture_output=True).returncode == 0
            if not on_trunk:
                problems.append((f"[ledger] since = \"{since[:40]}\" is not on the trunk, so ledger.py checks "
                                 "the attribution of no commit (set it to a trunk commit, e.g. the adoption commit)", False))
                line = f"Ledger: [ledger] since is not on the trunk, so the share is unknown{tail}"
            else:
                total = len(git("rev-list", facts["trunk_sha"], f"^{since_sha}").split())
                loose = facts["unattributed"].get("commits", 0)
                share = 100 * loose / total if total else 0.0
                line = f"Ledger: {loose} of {total} commits unattributed since {since_sha[:7]} ({share:.1f}%){tail}"
                if enforce == "warn":
                    data, _ = ledger_json("check")
                    diffs = data.get("diffs") if data else None
                    line += " · " + block_readiness(facts, diffs if isinstance(diffs, list) else [{"level": "error"}],
                                                    since_sha, snapshot)
    for problem, shared in problems:
        report_rule(rid, problem, rid in excepted, shared)
    return line


def drift_text(trait: str, seen: str | None) -> str:
    return DRIFT_SEEN.format(trait=trait, seen=seen) if seen else DRIFT_MISSING.format(trait=trait)


def load_profile() -> dict | None:
    """.keelokit/profile.toml: the project's kind and traits, and whether the repo still matches them."""
    path = ROOT / ".keelokit/profile.toml"
    if not path.exists():
        return None
    if (profile := read_toml(path, ".keelokit/profile.toml")) is None:
        return None
    traits = set(profile.get("traits", []))
    if profile.get("kind", "unknown") == "unknown":
        errors.append(".keelokit/profile.toml: the project's kind isn't diagnosed yet — /keelokit:project-adopt or /keelokit:check-health writes it")
    if unknown := traits - TRAITS:
        errors.append(f".keelokit/profile.toml: unknown traits {', '.join(sorted(unknown))} (known: {', '.join(sorted(TRAITS))})")
    for trait, patterns in TRAIT_EVIDENCE.items():
        seen = next((m.relative_to(ROOT).as_posix() for pat in patterns for m in ROOT.glob(pat)
                     if "node_modules" not in m.parts), None)
        if seen and trait not in traits:
            profile_drift.append((trait, seen))
        elif trait in traits and trait in STRUCTURAL and not seen and profile.get("kind") != "unknown":
            profile_drift.append((trait, None))
    for d in profile_drift:
        warnings.append(f"profile: {drift_text(*d)} — update .keelokit/profile.toml")
    if "mobile" in traits and present(".keelokit/bin/run-local.sh") and "local" not in profile:
        warnings.append("RUN-1: .keelokit/profile.toml has no [local] block, so the app can't be launched with one command — "
                        "/keelokit:run-local writes it (or: bash .keelokit/bin/run-local.sh doctor)")
    if isinstance(profile.get("local"), dict):
        errors.extend(f".keelokit/profile.toml [local]: {why}" for why in misshapen(profile["local"], LOCAL_SHAPE).values())
    return {**profile, "traits": traits}


def rule_profile(profile: dict | None) -> dict | None:
    """The profile whose traits decide which rules apply (`needs`). In a pull request (HARN-029) a trait counts when
    the trunk's profile.toml or the pull request's lists it, and every rule applies, as without a profile, when either
    has none or the trunk's can't be read: dropping a trait can't switch a rule off."""
    if not in_pull_request() or profile is None:
        return profile
    base, ok = base_toml(".keelokit/profile.toml")
    if not ok or base is None:
        return None
    return {**profile, "traits": profile["traits"] | set(base.get("traits", []))}


_shared_lines: dict[tuple[bool, str], int] = {}


def report_rule(rid: str, problem: str, excepted: bool, shared: bool = False) -> None:
    """One enforcer problem of a rule: an error, or a warning under an approved, unexpired exception (which keeps
    the debt visible without turning CI red). A `shared` problem (a git hook) that another rule already reported at
    the same level is that line, naming this rule too: one missing hook, one line (LEDGER-012)."""
    target = warnings if excepted else errors
    key = (excepted, problem)
    if shared and key in _shared_lines:
        i = _shared_lines[key]
        line = target[i]
        target[i] = line[:-1] + f", {rid})" if line.endswith(")") and " (also " in line else f"{line} (also {rid})"
        return
    if shared:
        _shared_lines[key] = len(target)
    target.append(f"rule {rid}: {problem}" + (" (excepted)" if excepted else ""))


def check_rules(rules: dict[str, dict], excepted: set[str], profile: dict | None = None) -> None:
    _lint["targets"].update(ref.partition(":")[2] for r in rules.values() for ref in r.get("enforced_by", [])
                            if isinstance(ref, str) and ref.startswith("lint:"))  # ESLint is asked once, for all
    for rid, r in rules.items():
        when = r.get("when")
        whens = [when] if isinstance(when, str) else when or []
        if bad := [f"'{w}' {why}" for w in whens if (why := outside(w))]:
            errors.append(f"rule {rid}: when {', '.join(bad)}")
        if when and not any(present(w) for w in whens if not outside(w)):
            continue
        if profile is not None and not set(r.get("needs", [])) <= profile["traits"]:
            not_applicable.append(rid)
            continue
        refs = r.get("enforced_by", [])
        must = r.get("level", "").startswith("MUST")
        problems = [("", "MUST rule without an enforcer")] if must and not refs else []
        problems += [(ref, p) for ref in refs if (p := enforcer_problem(rid, ref))]
        for ref, problem in problems:
            report_rule(rid, problem, rid in excepted, shared=ref.startswith("git-hook:"))
        if must and refs and all(ref.startswith("review:") for ref in refs):
            warnings.append(f"rule {rid}: MUST rule enforced only by review (inferential)")
    if _lint["skipped"]:
        warnings.append(f"lint enforcers not checked ({', '.join(_lint['skipped'])}): this copy of the doctor runs no "
                        "project code (the base's judge, the plugin's hooks, --brief), and reading the ESLint config "
                        f"runs it; `{DOCTOR_CMD}` checks them")


def check_context() -> tuple[int, int]:
    ctx = ROOT / "docs/context"
    missing = [f for f in CONTEXT_FILES if not (ctx / f).exists()]
    if missing:
        errors.append(f"docs/context missing {', '.join(missing)} — run the intake (/keelokit:plan-intake)")
        return 0, 0
    gaps_text = read(ctx / "gaps.md") or ""
    tracked = {m.group(1): line for line in gaps_text.splitlines() if (m := GAP_ROW_RE.match(line))}
    for f in CONTEXT_FILES[:-1]:
        if (text := read(ctx / f)) is None:
            continue
        low = strip_comments(text).lower()
        for phrase in VAGUE:
            if phrase in low:
                errors.append(f"docs/context/{f}: vague phrase '{phrase}' — replace with a number, name or check")
        for gid in set(GAP_RE.findall(text)) - tracked.keys():
            errors.append(f"docs/context/{f}: {gid} is not listed in gaps.md")
    blocking = sum(1 for line in tracked.values() if re.search(r"\|\s*yes\s*\|?\s*$", line, re.I))
    return len(tracked), blocking


def check_invariants() -> dict[str, str]:
    """Invariants defined in docs/context/domain.md, id → class."""
    path = ROOT / "docs/context/domain.md"
    found: dict[str, str] = {}
    if not path.exists() or (text := read(path)) is None:
        return found
    text = strip_comments(text)
    for iid, rest in INV_DEF_RE.findall(text):
        m = INV_CLASS_RE.search(rest)
        if iid in found:
            errors.append(f"docs/context/domain.md: {iid} is defined twice")
        if not m or m.group(1) not in INVARIANT_CLASSES:
            errors.append(f"docs/context/domain.md: {iid} needs 'class: <{'|'.join(sorted(INVARIANT_CLASSES))}>'")
        found[iid] = m.group(1) if m else "?"
    return found


# ── Quality targets (PLAN-002): `- [NFR-001] [MUST] … within 800 ms … — check: test (S1)` in docs/context/constraints.md ──
CONSTRAINTS_PATH = "docs/context/constraints.md"
# A list item (`-`, `*`, `+`, `1.`) whose first word, bold or not, bracketed or not, reads as an NFR id: a target when
# it is `[NFR-nnn]`; under `## Quality targets`, anything else that reads as one is a malformed id (ESC-643). The level
# may come first, as constraints.md's other sections write it: `- [MUST] [NFR-001] …` (ESC-913).
NFR_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+(\[(?:MUST|SHOULD)\][ \t]*)?"
                         r"(?:\*\*)?(\[?)([A-Za-z]{3}[-_ \u2013\u2014]?\d+)(\]?)(?:\*\*)?(.*)$")
NFR_LEVEL_RE = re.compile(r"\s*\[(?:MUST|SHOULD)\]")  # right after the id
NFR_BULLET_RE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")  # any list item
NFR_LEADS_RE = re.compile(r"(?i)^[ \t]*(?:\*\*)?\[?NFR[-_ \u2013\u2014]?\d")  # a line that starts with an NFR id
# Under Quality targets, an NFR token on a line not read as a target: a table row (ESC-914), no bullet, a task box, a
# heading, `- MUST: [NFR-004]` (ESC-918). Inline code (`nfrs = ["NFR-001"]`) is an example, as a fenced block is.
NFR_TOKEN_RE = re.compile(r"(?i)\bNFR[-_ \u2013\u2014]?\d+")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
# A link in the target's text is no number (ESC-928): `http://`, `https://`, `ftp://` or `www.` up to whitespace or
# `<`, so a closing tag after it stays whole (ESC-938, ESC-939). Nor is a known id (ESC-915, ESC-937): letters, a dash
# and digits whose letters are a Keelokit id kind or the epic of a story in backlog/stories (`[GAP-003]`, `ESC-012`,
# `BOOK-004`). Any other letters-dash-digits token holds the target's number (`AES-256`, `N-2`, `iOS-15`, `max-3`), and
# `p95` has no dash. nfr_ids_re() joins them.
NFR_LINK_RE = r"\b(?:https?://|ftp://|www\.)[^\s<]*"
NFR_ID_KINDS = ("GAP", "NFR", "SC", "INV", "JRN", "MET", "ESC", "ADR")
# `Check: Test` too (ESC-647); the last one that is the target's check starts the check list (ESC-644, ESC-889), which
# runs to the end of the target's text; its bracketed groups (an annotation, or the source note at the very end) are no
# checks, at any depth (ESC-847, ESC-1050, ESC-888)
NFR_CHECK_RE = re.compile(r"(?i)\bcheck:")
# The word after a `check:`, up to a space, a joiner or a bracket (ESC-889)
NFR_CHECK_WORD_RE = re.compile(r"[^\s,+/&()]*")
NFR_CHECK_JOIN_RE = re.compile(r"(?i)\s*(?:,|\+|/|&|\band\b|\by\b)\s*")  # `monitor, test`, `review + test` (ESC-639)
# A check list left open at the end of a line, at `check:` or a joiner: it goes on on the next line (ESC-669)
NFR_CHECK_OPEN_RE = re.compile(r"(?i)(?:\bcheck:|,|\+|/|&|\band|\by)\s*$")
# A line that starts with a joiner: it goes on with a check list the line above ends inside (ESC-846)
NFR_CHECK_LEAD_RE = re.compile(r"(?i)^[ \t]*(?:,|\+|/|&|and\b|y\b)")
# A line that starts with a joiner and a check, alone up to the next joiner, bracket or the line's end: it goes on with
# the list whatever ended the line above (ESC-1056); `and test it by hand` is no check, so a note
NFR_CHECK_LEAD_KNOWN_RE = re.compile(r"(?i)^[ \t]*(?:,|\+|/|&|and\b|y\b)[ \t]*(?:test|monitor|review)[ \t]*"
                                     r"(?:$|[(,+/&]|and\b|y\b)")
# The source note, `(S1)`, `(S1, S2)` (ESC-1070), `(S1; S2)`, `(Q03)` (ESC-847)
NFR_SOURCE_RE = re.compile(r"\([A-Z]\d+(?:[ \t]*[,;][ \t]*[A-Z]\d+)*\)")
# A line that ends in a source note: its check list is finished, and a joiner line after it is a note (ESC-846); a line
# that ends in another bracketed group (an annotation) lets a joiner line go on with the list (ESC-847)
NFR_ENDS_SOURCE_RE = re.compile(NFR_SOURCE_RE.pattern + r"[ \t.;:—–-]*$")
NFR_CHECKS = ("test", "monitor", "review")
# A `check:` led by a dash: an em dash, an en dash, `--` (spaces or none, `--check:` too), `&mdash;`, `&ndash;`,
# `&#8212;`, `&#x2014;` (ESC-925), or a hyphen with spaces around it (ESC-890, ESC-897). It beats any plain `check:`
# (ESC-891). Every dash-led check in the target's text must name only known checks, else the target needs one (ESC-1061);
# all known, they are their union (ESC-1063).
NFR_DASH_CHECK_RE = re.compile(r"(?i)(?:[—–]|&[mn]dash;|&#8212;|&#x2014;|--|(?:^|(?<=\s))-(?=\s))[ \t]*\bcheck:")
# A line that starts with a dash-led `check:`: it goes on with the target above while that has none (ESC-891)
NFR_DASH_LINE_RE = re.compile(r"(?i)^[ \t]*(?:[—–]|&[mn]dash;|&#8212;|&#x2014;|--)[ \t]*check:")
# A `~~…~~` strikethrough on one line: dropped, as bracketed groups are, before checks are looked for (ESC-898)
NFR_STRIKE_RE = re.compile(r"~~.*?~~")
# Never the target's number (ESC-925): a numeric HTML entity (`&#8212;`, `&#x2014;`) and a footnote marker (`[^1]`); a
# `[` ends a marker's attempt, so the search stays linear. The `<del>`/`<s>`/`<sup>` tags are paired in one pass
# (nfr_no_number; `<sup>`, ESC-939).
NFR_NO_NUMBER_RE = re.compile(r"(?i)&#(?:x[0-9a-f]+|\d+);|\[\^[^\[\]\s]*\]")
NFR_STRUCK_TAG_RE = re.compile(r"(?i)<(/?)(del|sup|s)>")
# Markdown emphasis, ignored around `check:` and its words (ESC-893): `**`, `*`, backticks, and `_`/`__` at a word's
# edge; an underscore inside a word (`test_suite`, `run_check:`) is no emphasis
NFR_EMPHASIS_RE = re.compile(r"[*`]+|(?<!\w)_+|(?<!_)_+(?!\w)")  # a run is tried from its start only
NFR_SPACES_RE = re.compile(r"\s+")


def nfr_group_ends(text: str) -> dict[int, int]:
    """Where each bracketed group of `text` closes: the index of its `(` → the index of its `)`, matched by depth in
    one pass (ESC-888). A `(` never closed, or a `)` never opened, is in no group."""
    opens: list[int] = []
    ends: dict[int, int] = {}
    for k, c in enumerate(text):
        if c == "(":
            opens.append(k)
        elif c == ")" and opens:
            ends[opens.pop()] = k
    return ends


def nfr_drop_groups(text: str) -> str:
    """`text` with each bracketed group replaced by a space, at any depth (ESC-888): linear."""
    ends, out, at = nfr_group_ends(text), [], 0
    for k in range(len(text)):  # a group inside one already dropped is skipped
        if k >= at and k in ends:
            out += [text[at:k], " "]
            at = ends[k] + 1
    return "".join(out) + text[at:]


def nfr_blank(line: str, depth: int) -> tuple[str, int]:
    """`line` with its `~~…~~` strikethrough and its bracketed groups, at any depth, made spaces, so positions keep;
    `depth`: the brackets left open by the lines above, and the result's second item those left open after this line.
    An unclosed group runs to the end of the target's text (ESC-898). Linear."""
    out = list(NFR_STRIKE_RE.sub(lambda s: " " * len(s.group(0)), line))
    for k, c in enumerate(out):
        if c == "(":
            depth += 1
        elif c == ")" and depth:
            depth -= 1
            out[k] = " "
        if depth:
            out[k] = " "
    return "".join(out), depth


def nfr_ids_re() -> re.Pattern:
    """Links and known ids in a target's text, which hold no number (ESC-928, ESC-937): see NFR_LINK_RE. The known
    ids' letters are the Keelokit id kinds and, for each story in backlog/stories, its id's letters and its epic. The
    stories are read quietly: check_backlog reports a bad one. Linear: one alternation of literal prefixes."""
    kinds = set(NFR_ID_KINDS)
    for path in sorted((ROOT / "backlog/stories").glob("*.md")):
        text, _ = read_file(path)
        meta = read_story(path, text) if text is not None else None
        for name in (str(meta.get("id", "")).split("-")[0], meta.get("epic")) if meta else ():
            if isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name):
                kinds.add(name.upper())
    known = "|".join(re.escape(k) for k in sorted(kinds, key=lambda k: (-len(k), k)))
    return re.compile(rf"(?i){NFR_LINK_RE}|\b(?:{known})-\d+\b")


def nfr_no_number(text: str) -> str:
    """`text` with what never holds a target's number made spaces (ESC-925): numeric HTML entities, footnote markers,
    and each `<del>…</del>`, `<s>…</s>` or `<sup>…</sup>` (ESC-939), its tags included, as matched pairs: a closing tag
    pairs with the nearest opening one of its kind not yet paired, and an opening tag never closed is plain text
    (ESC-929). Linear: the tags are paired in one pass, and the pairs' spans are blanked in one sweep."""
    out = list(NFR_NO_NUMBER_RE.sub(lambda e: " " * len(e.group(0)), text))
    opens: dict[str, list[int]] = {"del": [], "s": [], "sup": []}
    cover = [0] * (len(text) + 1)  # +1 where a pair's span starts, -1 where it ends
    for tag in NFR_STRUCK_TAG_RE.finditer(text):
        stack = opens[tag.group(2).lower()]
        if not tag.group(1):
            stack.append(tag.start())
        elif stack:
            cover[stack.pop()] += 1
            cover[tag.end()] -= 1
    depth = 0
    for k in range(len(text)):
        depth += cover[k]
        if depth:
            out[k] = " "
    return "".join(out)


def nfr_checks(line: str) -> list[re.Match]:
    """The `check:`s of one line that are a target's check (ESC-889): its next word, bracketed groups skipped, is a
    known check, or nothing but groups follows it to the line's end, so the list goes on on the next line. Any other
    `check:` (`Health check: GET /health …`) is plain text. Linear: where the next word starts is found for every
    position in one pass from the end."""
    found = list(NFR_CHECK_RE.finditer(line))
    if not found:
        return []
    ends = nfr_group_ends(line)
    nxt = [len(line)] * (len(line) + 1)  # nxt[k]: the first position from k on not in a space or a group
    for k in range(len(line) - 1, -1, -1):
        nxt[k] = nxt[k + 1] if line[k].isspace() else nxt[ends[k] + 1] if k in ends else k
    return [m for m in found if (at := nxt[m.end()]) == len(line)
            or NFR_CHECK_WORD_RE.match(line, at).group(0).strip(".;:—–-").lower() in NFR_CHECKS]


def nfr_check_words(text: str) -> list[str]:
    """The checks a list names (`text`: what follows its `check:`), split by the joiners (ESC-639, ESC-669),
    lowercase. Its bracketed groups are left out wherever they are, at any depth (ESC-888): one with check words
    after it is an annotation, whatever it holds, and those at the very end are the source note (ESC-847, ESC-1050).
    Runs of spaces are made one first, so the split stays linear when many groups were dropped."""
    text = NFR_SPACES_RE.sub(" ", nfr_drop_groups(text).lower())
    words = (w.strip(" \t.;:—–-") for w in NFR_CHECK_JOIN_RE.split(text))
    return [w for w in words if w]


def check_quality_targets() -> dict[str, str]:
    """Quality targets defined in docs/context/constraints.md, comments left out: id → its check (test, monitor or
    review; "?" when it has none). An id defined twice, or a target without [MUST] or [SHOULD] next to the id, a
    number in its own text (not in the id, not in the source note) or `check: test|monitor|review`, is an error naming
    the id. A list line under `## Quality targets` whose id is malformed (`[NFR-04]`, `[nfr-001]`) is an error naming
    the token (ESC-643). Bracketed groups, at any depth (an unclosed one to the end of the target's text), and `~~…~~`
    are dropped before checks are looked for (ESC-898). A `check:` led by a dash (an em dash, an en dash, `--`,
    `&mdash;`, `&ndash;`, `&#8212;`, `&#x2014;`, a hyphen with spaces; ESC-897, ESC-925) ends the target's text whatever word follows (ESC-890). Every
    dash-led check in the target's text must name test, monitor or review; one that does not (empty, a placeholder, a
    misspelling, a struck-out word) is the needs-check error, which names it and says to write the check once, and no
    other check rescues it (Leo's fail-safe rule, ESC-1061, ESC-1062). Several dash-led checks that all name known checks
    are their union (ESC-1063). With no dash-led check, it is the last plain `check:` whose next word, brackets dropped, is a known check, or that nothing
    but groups follows; any other (`Health check: GET /health …`) is plain text, and the target's text goes on
    (ESC-889), unless its line ends in a source note. A plain `check:` goes on on the next line only when its line ends
    at it or at a joiner, never to pull in a note (ESC-1058). A line that starts with `— check:` goes on with a target that has no
    dash-led check yet (ESC-891); once the target's last plain `check:` is not counted (its next word, brackets
    skipped, is not a known check, and it does not end the raw line) and the text holds no dash-led one, only such a
    line goes on (ESC-922), and when a following line, however many down, holds a dash-led check, the needs-check
    error names that plain check and the fix (ESC-924, ESC-926); a counted plain check wraps as a dash-led one does
    (ESC-923). The number is looked for in the target's whole text (ESC-1062), with known ids (ESC-915; a Keelokit id
    kind or a story's epic, ESC-937, so `AES-256` counts) and links (`http`, `ftp://`, `www.` up to whitespace or `<`;
    ESC-928, ESC-938, ESC-939), bracketed groups (the source note too), struck text (wrapped too, ESC-927) and known
    check lists left out (ESC-921), and numeric entities, `<del>`/`<s>`/`<sup>` text as matched pairs (ESC-929,
    ESC-939) and footnote markers (ESC-925); the error says when the only number is inside brackets, or in ids and
    links (ESC-1071). Emphasis (`**`, `*`, `_`, backticks) around `check:` and its words is ignored (ESC-893). The check may name several joined by `,`, `and`, `y`, `+` or `/`, each one known, and
    `test` among them makes the target tested (ESC-639); `&` joins too, and a list left open at a joiner or at
    `check:` goes on on the next line (ESC-669), or a dash-led one empty once its bracketed groups are dropped (ESC-892), as does one the next line goes on with a joiner, `and test (S1)`,
    until a line ends in a source note (ESC-846); a line that starts with `(` or with a joiner and a check, or comes
    after a bracket left open, goes on with it whatever ended the line above (ESC-1056). The list's bracketed groups are no checks: those at the very end
    are its source note, and one with check words after it is an annotation, whatever it holds: `monitor (Grafana) and
    test (S1)` and `monitor (S1), test (S2)` are monitor and test (ESC-847, ESC-1050), and groups inside groups are
    dropped whole, `monitor (backup alert (daily)) (S1)` (ESC-888). A sub-bullet that starts with an NFR id is a target, even
    under another (ESC-698). The level may come first, `- [MUST] [NFR-001] …` (ESC-913). Any other line under
    `## Quality targets` holding an NFR token outside inline code (a table row, no bullet, a task box, a heading) is an
    error naming it: targets are list items (ESC-914, ESC-918). A target's wrapped text is read with it (ESC-831): the
    lines right under it up to a blank line, a list item, a heading, a fence or a table row, indented or not (lazy
    continuation, ESC-835), but never a line that starts with an NFR id, which keeps the error above, and only until
    its text holds its finished check list: the lines after that are a note, never read for checks (ESC-667). What is indented
    under a target (a sub-bullet, a later paragraph) is a note, whose ids are references: neither definitions nor
    errors. Under any other list item (a category bullet, `- Performance`) a nested target is a target (ESC-832).
    A fenced code block (``` or ~~~) holds examples: neither definitions nor errors (ESC-646, as the PRD's ESC-624);
    an unclosed fence hides nothing (ESC-1069). A deeper heading (### …) keeps the Quality targets section (ESC-649)."""
    path = ROOT / CONSTRAINTS_PATH
    found: dict[str, str] = {}
    if not path.exists() or (text := read(path)) is None:
        return found
    ids = nfr_ids_re()  # links and known ids: no number (ESC-928, ESC-937)
    lines = strip_comments(text).splitlines()
    marks = [line.strip()[:3] for line in lines]
    closer = {m: [-1] * (len(lines) + 1) for m in ("```", "~~~")}  # closer[m][i]: the first line from i on marked m
    for i in range(len(lines) - 1, -1, -1):
        for m, at in closer.items():
            at[i] = i if marks[i] == m else at[i + 1]
    def indent(line: str) -> int:
        return len(line) - len(line.lstrip(" \t"))

    section, i = 0, -1  # section: the level of the Quality targets heading, 0 outside it
    # The open list items above the line: (indent, a target or a note under one). Each line pushes and pops at most
    # once (amortized): linear.
    nest: list[tuple[int, bool]] = []
    while (i := i + 1) < len(lines):
        line = lines[i]
        if marks[i] in closer and (end := closer[marks[i]][i + 1]) != -1:
            i = end  # a fenced code block: examples
            continue
        if not line.strip():
            continue
        bullet, at = NFR_BULLET_RE.match(line), indent(line)
        while nest and (nest[-1][0] >= at or line.startswith("#")):
            nest.pop()
        nested = bool(bullet and (m := NFR_ITEM_RE.match(line)) and m.group(3)[:3].lower() == "nfr")
        if nest and nest[-1][1] and not nested:  # under a target, or a note under one: a note (ESC-831), unless it
            if bullet:                           # starts with an NFR id: a target (ESC-698)
                nest.append((at, True))
            continue
        heading = line.startswith("#")
        if heading:
            depth = len(line) - len(line.lstrip("#"))
            if line.lstrip("#").strip().lower().startswith("quality targets"):
                section = depth
            elif depth <= section:
                section = 0
        m = None if heading else NFR_ITEM_RE.match(line)
        if bullet:
            nest.append((at, bool(m and m.group(3)[:3].lower() == "nfr")))
        if not m or m.group(3)[:3].lower() != "nfr":
            if section and (token := NFR_TOKEN_RE.search(INLINE_CODE_RE.sub("", line))):
                errors.append(f"{CONSTRAINTS_PATH}: '{token.group(0)}' under Quality targets is not read as a target: "
                              "write each target as a list item, '- [NFR-nnn] [MUST|SHOULD] … — check: "
                              "test|monitor|review (S1)'")
            continue
        lead, opened, nid, closed, rest = m.groups()
        rest = NFR_EMPHASIS_RE.sub("", rest.replace("\u00a0", " "))  # a no-break space is a space (ESC-881);
        # emphasis around `check:` and its words is ignored (ESC-893)
        # The target's wrapped text (ESC-831), indented or not (lazy continuation, ESC-835), until it holds its
        # check and the check list is finished, not left open at `check:` or a joiner (ESC-669), nor, for a dash-led
        # check, empty once its bracketed groups are dropped (ESC-892; a plain `check:` never pulls in a note, ESC-1058,
        # and whether a line ends at `check:` is read before its groups are dropped): the lines after that are a note,
        # never read for checks (ESC-667). A line that starts with a joiner goes on with the list too, unless the line
        # above ended in a source note, which finishes it (ESC-846, ESC-847). Whatever ended the line above, a line that
        # starts with `(`, or with a joiner and a check, goes on with it, and so does a line after a bracket left open
        # (ESC-1056); a line that starts with `— check:` goes on with a target that has no dash-led check yet (ESC-891).
        # Once the text's last plain `check:` is not counted (its next word, brackets skipped, is not test, monitor or
        # review, and it does not end the raw line: `check: (TBD)` is not counted), and the text holds no dash-led one,
        # only such a line goes on (ESC-922, ESC-923): a note never supplies the check. A counted plain check wraps with
        # every rule above, as a dash-led one does (ESC-923).
        # The first line that does not is a note, and so is every line after it. Checks are looked for in `clean`, the
        # text with its groups and strikethrough made spaces (ESC-898). Each line is searched once: linear.
        # `dashes`: spans in `rest` of the dash-led checks; `plain`: of the last plain one that is a check (ESC-889).
        dashes: list[tuple[int, int]] = []
        plain = None
        j, seg, off, listed, noted, brackets, cleans = i + 1, rest, 0, False, False, 0, []
        ambiguous, segs = "", []
        plained = False  # the text's last plain `check:` is not counted (ESC-922, ESC-923)
        cut = ""  # that plain check's text, when the line it stopped holds a dash-led check later on (ESC-924)
        while seg is not None:
            before = (dashes[0] if dashes else None) or plain
            cseg, brackets = nfr_blank(seg, brackets)  # brackets left open
            cleans.append(cseg)
            segs.append(NFR_STRIKE_RE.sub(lambda t: " " * len(t.group(0)), seg))
            found_dashes = list(NFR_DASH_CHECK_RE.finditer(cseg))
            dashes += [(off + d.start(), off + d.end()) for d in found_dashes]
            ends = {d.end() for d in found_dashes}
            plains = [p for p in nfr_checks(cseg) if p.end() not in ends]
            if lone := [p for p in NFR_CHECK_RE.finditer(cseg) if p.end() not in ends]:
                last = lone[-1]  # counted: a known next word, or the raw line ends at it (ESC-923)
                plained = not (not seg[last.end():].strip()
                               or (plains and plains[-1].end() == last.end() and cseg[last.end():].strip()))
                pre = seg[:last.start()].rstrip()
                at = len(seg) - len(seg[last.end():].lstrip())
                cut = (pre[max(pre.rfind(" "), pre.rfind("\t")) + 1:] + " " + seg[last.start():last.end()] + " "
                       + NFR_CHECK_WORD_RE.match(seg, at).group(0)).strip()
            if plains:
                plain = (off + plains[-1].start(), off + plains[-1].end())
            chosen = (dashes[0] if dashes else None) or plain
            if chosen != before:  # the check starts on this line: its list so far is what follows it here
                listed = bool(nfr_check_words(cseg[chosen[1] - off:]))
            elif chosen:
                listed = listed or bool(nfr_check_words(cseg))
            checked = chosen is not None
            sourced = (checked or bool(NFR_CHECK_RE.search(cseg))) and bool(NFR_ENDS_SOURCE_RE.search(seg))
            reading = not sourced and (not checked or (bool(dashes) and not listed)
                                       or bool(NFR_CHECK_OPEN_RE.search(seg)))
            seg = None
            while j < len(lines) and lines[j].strip() and not NFR_BULLET_RE.match(lines[j]) \
                    and marks[j] not in closer and not lines[j].startswith("#") \
                    and not lines[j].lstrip().startswith("|") and not NFR_LEADS_RE.match(lines[j]):
                line_j = NFR_EMPHASIS_RE.sub("", lines[j].replace("\u00a0", " ")).strip()  # ESC-881, ESC-893
                j += 1
                if plained and not dashes:  # after an uncounted plain `check:`, only a `— check:` line goes on
                    goes = bool(NFR_DASH_LINE_RE.match(line_j))  # (ESC-922, ESC-923)
                    if (noted or not goes) and NFR_DASH_CHECK_RE.search(line_j):
                        ambiguous = cut  # the ambiguous wrap, however many lines down (ESC-924, ESC-926)
                else:
                    goes = bool(reading or brackets or line_j.startswith("(") or NFR_CHECK_LEAD_KNOWN_RE.match(line_j)
                                or (checked and not sourced and NFR_CHECK_LEAD_RE.match(line_j))
                                or (not dashes and NFR_DASH_LINE_RE.match(line_j)))
                if not noted and goes:
                    off, seg = len(rest) + 1, line_j
                    rest += " " + line_j
                    break
                noted = True  # a note: the lines after it are notes too
        i = j - 1
        if not (opened and closed and re.fullmatch(r"NFR-\d{3}", nid)):
            if section:
                errors.append(f"{CONSTRAINTS_PATH}: quality target '{opened}{nid}{closed}' has a malformed id: write "
                              "[NFR-nnn], three digits, e.g. [NFR-001]")
            continue
        if nid in found:
            errors.append(f"{CONSTRAINTS_PATH}: {nid} is defined twice — an id is unique and never reused")
            continue
        level = NFR_LEVEL_RE.match(rest)
        start = level.end() if level else 0
        level = level or lead
        # The checks (Leo's fail-safe rule, ESC-1061 to ESC-1063): each dash-led `check:` lists the words up to the next
        # one or the text's end, and every list must be known checks, one or several joined (ESC-639), each test,
        # monitor or review; their union is the target's checks. With no dash-led check, the last plain one that is a
        # check (ESC-644, ESC-889). With test among them, QUAL-1 holds. The number is looked for in the whole text.
        clean = " ".join(cleans)
        spans = dashes or ([plain] if plain else [])
        lists = [clean[span[1]:spans[k + 1][0] if k + 1 < len(spans) else None] for k, span in enumerate(spans)]
        kinds, unknown = [], []
        for text_k in lists:
            words = nfr_check_words(text_k)
            if words and all(w in NFR_CHECKS for w in words):
                kinds += [w for w in dict.fromkeys(words) if w not in kinds]
            else:
                unknown.append(NFR_SPACES_RE.sub(" ", text_k).strip(" \t.;:—–-"))
        known = bool(kinds) and not unknown
        needs = "'— check: test', 'monitor' or 'review' (several joined by ',', 'and' or '+')"
        if dashes and unknown:  # name each dash-led check that has no known word (ESC-1062)
            named = ", ".join(f"'{u[:60]}{'…' * (len(u) > 60)}'" for u in unknown if u) or "an empty one"
            needs += f", not {named}: write the check once, as '— check: test|monitor|review'"
        elif ambiguous and not known:  # the plain check that cut the target, and the fix (ESC-924)
            named = f"{ambiguous[:60]}{'…' * (len(ambiguous) > 60)}"
            needs += (f" (the plain '{named}' ends the target at its line's end, so the check on the next line is a "
                      "note: start the next line with '— check:' or keep the check on the target's first line)")
        # The number (ESC-921): the whole text with its bracketed groups (the source note too), its struck text and
        # its known check lists blanked, which hold no digit once their groups are; an unknown list keeps its number,
        # as it is the needs-check error already (ESC-1062). Ids are no number (ESC-915), nor are numeric entities,
        # `<del>`/`<s>` text and footnote markers (ESC-925). A number found only inside brackets is named (ESC-925).
        # A `~~…~~` wrapped across the target's lines is blanked too (ESC-927), and so are known ids and links
        # (ESC-928, ESC-937 to ESC-939). A number found only in those is named too (ESC-1071).
        def unstruck(joined: str) -> str:
            return NFR_STRIKE_RE.sub(lambda t: " " * len(t.group(0)), joined)

        def unlinked(joined: str) -> str:
            return ids.sub(lambda t: " " * len(t.group(0)), joined)
        own = unstruck(clean)[start:]
        target = nfr_no_number(unlinked(own))
        number = "a number (800 ms, 50 at once, 24 h, 99.9%)"
        bare = not re.search(r"\d", target)
        if bare and re.search(r"\d", nfr_no_number(unlinked(NFR_SOURCE_RE.sub("", unstruck(" ".join(segs))[start:])))):
            number += " outside brackets: numbers inside brackets do not count"
        elif bare and re.search(r"\d", nfr_no_number(own)):
            number += " of its own: ids and links do not count"
        missing = [what for what, ok in (("[MUST] or [SHOULD] next to the id", level),
                                         (number, re.search(r"\d", target)),
                                         (needs, known)) if not ok]
        if missing:
            errors.append(f"{CONSTRAINTS_PATH}: quality target {nid} needs {', '.join(missing)}")
        found[nid] = ("test" if "test" in kinds else kinds[0]) if known else "?"
    return found


def load_critical() -> tuple[list[dict], int]:
    """Critical areas from .keelokit/critical.toml, and the mutation score that fails the build."""
    path = ROOT / ".keelokit/critical.toml"
    if not path.exists():
        return [], 0
    if (data := read_toml(path, ".keelokit/critical.toml")) is None:
        return [], 0
    threshold = data.get("mutation_break", 70)  # scripts/mutation.sh uses the same default
    if not isinstance(threshold, int) or not 0 <= threshold <= 100:
        errors.append(".keelokit/critical.toml: mutation_break must be a whole percentage (0-100)")
        threshold = 70
    areas = []
    for a in data.get("area", []):
        name = a.get("name", "?")
        if not a.get("name") or not a.get("why") or not a.get("paths"):
            errors.append(f".keelokit/critical.toml: area '{name}' needs name, why and paths")
            continue
        paths = []
        for p in a["paths"]:
            if why := outside(p):
                errors.append(f".keelokit/critical.toml: area '{name}' path '{p}' {why}")
                continue
            if not (ROOT / p).exists():
                errors.append(f".keelokit/critical.toml: area '{name}' points at '{p}', which does not exist")
            paths.append(p)
        areas.append({**a, "paths": paths})
    return areas, threshold


def with_trunk_areas(areas: list[dict]) -> list[dict]:
    """In a pull request (HARN-029), the trunk's critical areas join the pull request's (a story touching either
    declares integrity): a pull request can't take a path out of a critical area. Whether a path exists is the pull
    request's own file's check, so a trunk area whose path the pull request moves only matches nothing."""
    if not in_pull_request():
        return areas
    base, _ = base_toml(".keelokit/critical.toml")
    names = {a["name"] for a in areas}
    own = {(a["name"], tuple(sorted(a["paths"]))) for a in areas}
    for a in (base or {}).get("area", []):
        paths = [p for p in a.get("paths", []) if not outside(p)]
        if a.get("name") and a.get("why") and paths and (a["name"], tuple(sorted(paths))) not in own:
            areas = [*areas, {**a, "name": a["name"] if a["name"] not in names else f"{a['name']} (trunk)",
                              "paths": paths}]
    return areas


def areas_hit(paths: list[str], areas: list[dict]) -> list[str]:
    return [a["name"] for a in areas if any(overlaps(p, q) for p in paths for q in a["paths"])]


def critical_files(areas: list[dict]) -> list[str]:
    """Source files (not tests) under the critical areas."""
    files = set()
    for a in areas:
        for p in a["paths"]:
            path = ROOT / p
            for f in path.rglob("*") if path.is_dir() else [path]:
                rel = f.relative_to(ROOT).as_posix()
                if (f.is_file() and SOURCE_RE.search(rel) and not TEST_FILE_RE.search(rel)
                        and not rel.endswith(".d.ts")
                        and not re.search(r"(^|/)(node_modules|dist|generated)/", rel)):
                    files.add(rel)
    return sorted(files)


def check_escapes() -> int:
    """docs/escapes.md: every bug that got past a story's own tests, and the check it left behind."""
    path = ROOT / "docs/escapes.md"
    if not present("docs/escapes.md"):
        return 0
    if not path.exists():  # HARN-029: the trunk keeps an escape log, the pull request deletes it
        errors.append("docs/escapes.md is gone: the trunk has its escape log (HARN-029)")
        return 0
    if in_pull_request():  # HARN-029: the escape log is append-only: every trunk row stays as it is (ESC-814, ESC-816)
        kept_rows("docs/escapes.md", "log", ESCAPE_ROW_RE, whole=True)
    rows = 0
    for line in LINE_BREAK.split(read(path) or ""):  # as GitHub breaks lines (ESC-818)
        if not (m := ESCAPE_ROW_RE.match(line)):
            continue
        rows += 1
        cells = cells_of(line)
        if len(cells) < 6 or not all(cells[:6]):
            errors.append(f"docs/escapes.md: {m.group(1)} needs id, date, found by, what escaped, class and check added")
    return rows


ON_TRUNK = ("on-trunk", "in-version", "in-staging", "in-production")
STATES = {"defined", "ready", "in-progress", "delivered", "unknown", *ON_TRUNK}  # docs/ledger.md, "States"


def ledger_states() -> tuple[dict[str, dict] | None, str | None]:
    """LEDGER-006: the trunk's story records by id, from `ledger.py --json` (docs/ledger.md, "The principle":
    one reader, so the doctor never reads `Story:` trailers itself), and why the states are unknown, or None.
    Unknown when the ledger is missing or cannot answer, its answer is not schema 1 as documented, the history
    is incomplete, or any story is unknown: never a lower state. A repo with no commit yet has nothing on the
    trunk. None for the records: the ledger found no trunk (exit 2) and there is no main either."""
    if not git("rev-parse", "--verify", "--quiet", "HEAD").strip():
        return {}, None
    ledger = own_tool("ledger.py")
    if not ledger.is_file():
        return {}, "no .keelokit/bin/ledger.py to read story states from (`/keelokit:harness-upgrade` brings it)"
    try:
        out = subprocess.run([*ledger_cmd(), "--json"], cwd=ROOT, capture_output=True, text=True,
                             timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {}, f"ledger.py could not answer ({e.__class__.__name__})"
    why = (out.stderr.strip().splitlines() or [""])[-1].removeprefix("Keelokit: ")
    if out.returncode == 2 and main_ref() is None:
        return None, None
    try:
        facts = json.loads(out.stdout) if out.returncode in (0, 1) else None
    except ValueError:
        facts = None
    stories = facts.get("stories") if isinstance(facts, dict) else None
    history = facts.get("history") if isinstance(facts, dict) else None
    if (not isinstance(stories, list) or facts.get("schema") != 1 or isinstance(facts.get("schema"), bool) or not isinstance(history, str)
            or not all(isinstance(x, dict) and isinstance(x.get("id"), str) and isinstance(x.get("state"), str) and x["state"] in STATES for x in stories)):
        return {}, f"ledger.py could not answer ({why or 'run `python3 .keelokit/bin/ledger.py`'})"
    records = {x["id"]: x for x in stories}
    unknown = [x for x in stories if x["state"] == "unknown"]
    if history == "incomplete" or unknown:
        diffs = facts.get("diffs") if isinstance(facts.get("diffs"), list) else []
        reason = next((x["reason"] for x in unknown if isinstance(x.get("reason"), str) and x["reason"]), None)
        reason = reason or next((d["detail"] for d in diffs if isinstance(d, dict)
                                 and d.get("code") == "HISTORY_INCOMPLETE" and isinstance(d.get("detail"), str)), None)
        return {}, reason or "the ledger reads the history as incomplete (run `python3 .keelokit/bin/ledger.py`)"
    if history != "complete" and not history.startswith("snapshot:"):
        return {}, f"the ledger's history is {history!r} (run `python3 .keelokit/bin/ledger.py`)"
    return records, None


def read_story(path: Path, text: str | None = None) -> dict | None:
    """A story file's front matter, with `_scenarios`; None when it is no story. With `text`, that text stands for
    the file (the trunk's copy, HARN-029) and nothing is reported: the trunk's own run reports its problems."""
    quiet = text is not None
    if text is None and (text := read(path)) is None:
        return None
    errs, warns = ([], []) if quiet else (errors, warnings)
    m = re.match(r"\+\+\+\n(.*?)\n\+\+\+(?:\n|$)", text, re.S)
    if not m:
        if not re.match(r"\ufeff?\+\+\+[ \t]*(?:\n|$)", text):
            # No `+++` first line: not a Keelokit story (an adopted repo's own tickets, a README).
            # The dashboard doesn't list it either (INT-202).
            warns.append(f"{rel(path)}: not a Keelokit story (no +++ front matter), ignored")
            return None
        errs.append(f"{rel(path)}: +++ front matter must be a '+++' line, TOML, then a '+++' line"
                    " (no BOM, no spaces after +++)")
        return None
    try:
        meta = tomllib.loads(m.group(1))
    except tomllib.TOMLDecodeError as e:
        errs.append(f"{rel(path)}: invalid front matter ({e})")
        return None
    if bad := misshapen(meta, SHAPES["backlog/stories/*.md"][0]):
        errs.append(f"{rel(path)}: front matter {'; '.join(bad.values())}")
        return None
    meta["_scenarios"] = SCENARIO_RE.findall(text[m.end():])
    meta["_body"] = text[m.end():]
    meta["_line"] = text.count("\n", 0, m.end()) + 1  # the body's first line in the file
    return meta


def inline_visible(text: str) -> str:
    """One paragraph's text as a reader sees it, in one pass over its marks: an HTML comment (`<!--` up to the next
    `-->`, over the paragraph's lines) is left out; a code span (a backtick run up to the next run as long in the
    paragraph, ESC-690) is text, so comment marks in it are too (ESC-671); the one that starts first wins, as in
    CommonMark; a `<!--` with no `-->` after it is text (ESC-632)."""
    marks = list(re.finditer(r"`+|<!--", text))
    closer: dict[int, int] = {}  # a backtick run -> the next run as long, which closes its code span
    later: dict[int, int] = {}  # run length -> the nearest run of that length after this point
    for i in range(len(marks) - 1, -1, -1):
        if (mark := marks[i].group())[0] == "`":
            if len(mark) in later:
                closer[i] = later[len(mark)]
            later[len(mark)] = i
    out, kept, i, unclosed = [], 0, 0, False  # unclosed: no `-->` after some `<!--`, so after any later one either
    while i < len(marks):
        if marks[i].group()[0] == "`":
            i = closer.get(i, i)
        elif not unclosed:
            end = text.find("-->", marks[i].end())
            if end < 0:
                unclosed = True
            else:
                out.append(text[kept:marks[i].start()])
                kept = end + 3
                while i + 1 < len(marks) and marks[i + 1].start() < kept:
                    i += 1
        i += 1
    return "".join(out) + text[kept:]


QUOTE_RE = re.compile(r"(?: {0,3}>[ \t]?)*")  # a line's blockquote markers
LIST_RE = re.compile(r"(?: {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+)*")  # then its list markers
HEADING_RE = re.compile(r"(#{1,6})[ \t]+(.*)")


def column(text: str, col: int = 0) -> int:
    """The column reached after `text`, from column `col`: a tab goes to the next multiple of 4, as in CommonMark
    (ESC-663). STORY-1 measures every indentation with it."""
    if "\t" not in text:
        return col + len(text)
    for ch in text:
        col = col + 4 - col % 4 if ch == "\t" else col + 1
    return col


def blanks(text: str) -> str:
    """A line's leading spaces and tabs."""
    return text[:len(text) - len(text.lstrip(" \t"))]


def blank(text: str) -> bool:
    """Only spaces and tabs: CommonMark's whitespace for block structure; an NBSP is content (ESC-668)."""
    return not text.strip(" \t")


def story_shape(body: str, first_line: int = 1) -> tuple[list[str], int | None, int]:
    """STORY-1 on an open story's body, read as CommonMark reads it: blocks first, then inlines inside each paragraph,
    so a stray backtick or a comment mark in code never reaches across a block (ESC-691, ESC-692). Lines end at \\n
    only. Linear in the text (ESC-630). Returns:
    - the missing sections, by a `#` or `##` heading (a deeper one stays in the section above, ESC-635; one indented
      as code is no heading, ESC-672), and the "Does NOT do" line (or `###` heading) in the Context;
    - the file line (`first_line` is the body's) of an HTML comment block at the margin never closed: it hides the
      rest of the story in a renderer, and here too (ESC-677); one in a list item or a quote ends with it (ESC-661);
    - the scenarios a reader sees, for the size warning: those in code count, those in a comment don't (ESC-673).
    Blocks: fenced code, opened and closed as CommonMark says, after a list marker or a quote too (ESC-631, ESC-633,
    ESC-670); an HTML comment block (a line, a quote or a list item's content starting with `<!--`, up to the line
    holding `-->`, across blank lines, or to the end of its list item or quote, as CommonMark ends it: a line
    indented less than the item's content, a line without `>`, never a lazy line; ESC-632, ESC-660, ESC-661); indented code (4 columns past the open list item, or the
    margin; ESC-678, ESC-679), which never interrupts a paragraph; headings; list items; paragraphs. A block at the margin ends an open list (ESC-693), except a paragraph's lazy
    continuation line. Code is code: nothing in it pairs with anything outside it."""
    found: dict[str, bool] = {}  # section -> a Does NOT do line in it (only the Context's is asked for)
    seen: list[str] = []  # the lines a reader sees, for the scenario count
    current, fence, comment = None, None, None  # fence: (character, length, in a quote, list item's indent)
    within: tuple[bool, int] | None = None  # the open comment's container: (in a quote, its list item's column)
    items: list[int] = []  # the content columns of the open list items, outermost first (ascending)
    para: list[str] = []  # the open paragraph's lines, each with its indentation past its list item (at most 4)
    in_quote = False  # the open paragraph is a block quote's

    def flush() -> None:
        if not para:
            return
        for text in inline_visible("\n".join(para)).split("\n"):
            seen.append(text)
            if current and column(blanks(text)) <= 3 and NOT_DO_RE.match(text.lstrip(" \t")):
                found[current] = True
        para.clear()

    for n, line in enumerate(body.split("\n")):
        line = line.removesuffix("\r")
        if comment is not None and within and (not QUOTE_RE.match(line).end() if within[0] else
                                                not blank(line) and column(blanks(line)) < within[1]):
            comment = within = None  # its container ended, and the comment with it (ESC-661): the line is read
        if comment is not None:
            if (end := line.find("-->")) >= 0:  # what follows the comment on its last line shows
                comment = within = None
                para.append(line[end + 3:])
                flush()
            continue
        if fence:
            rest, start = line, 0  # start: the column where rest starts
            if fence[2]:  # a fence in a quote ends with the quote
                quote = QUOTE_RE.match(line).end()
                fence, rest, start = (fence, line[quote:], column(line[:quote])) if quote else (None, line, 0)
            elif fence[3] and not blank(line) and column(blanks(line)) < fence[3]:
                fence = None  # a fence in a list item ends with the item
            if fence:
                pad = blanks(rest)
                run = len(rest) - len(pad) - len(rest[len(pad):].lstrip(fence[0]))
                if column(pad, start) - start <= fence[3] + 3 and run >= fence[1] and blank(rest[len(pad) + run:]):
                    fence = None
                else:
                    seen.append(line)
                continue
        content = line.lstrip(" \t")
        if blank(line):
            flush()
            continue
        col = column(blanks(line))
        k = bisect.bisect_right(items, col)  # the open items this line is indented into
        rel = col - (items[k - 1] if k else 0)
        if rel >= 4:  # a paragraph's continuation, never a label (ESC-678), or indented code (ESC-672)
            if para:
                para.append("    " + content)
            else:
                del items[k:]
                seen.append(line)
            continue
        quote = QUOTE_RE.match(content).end()
        marks = LIST_RE.match(content, quote).end()
        text = content[marks:]
        inner = column(content[:marks], col)  # the column after the quote and list markers
        if quote and not marks > quote and column(blanks(text), inner) - inner <= 3:  # `>   ```` (ESC-663)
            text = text.lstrip(" \t")
        if text[:1] in ("`", "~") and (run := len(text) - len(text.lstrip(text[0]))) >= 3 and (
                text[0] == "~" or "`" not in text[run:]):
            flush()
            del items[k:]
            if marks > quote and not quote:
                items.append(inner)
            fence = (text[0], run, quote > 0, inner if marks and not quote else items[-1] if items else 0)
            continue
        heading = None if quote or marks else HEADING_RE.match(content)
        starts = quote or marks or heading or text.startswith("<!--")  # a block that interrupts a paragraph
        if not starts and para:  # the paragraph goes on (a lazy line keeps the list open)
            para.append(" " * rel + content)
            continue
        if not (quote and para and in_quote):
            flush()
            del items[k:]
        if heading:
            name = unicodedata.normalize("NFKD", inline_visible(heading.group(2)).rstrip(" \t#:"))
            name = " ".join(name.encode("ascii", "ignore").decode().lower().split())
            if len(heading.group(1)) <= 2:
                current = next((s for s, names in STORY_SECTIONS.items() if name in names), None)
                if current:
                    found.setdefault(current, False)
            elif current and NOT_DO_RE.match(name):
                found[current] = True
        elif text.startswith("<!--"):  # an HTML comment block, at the margin, in a quote or a list item (ESC-660)
            if marks > quote and not quote:
                items.append(inner)
            if (end := text.find("-->", 4)) >= 0:
                para.append(text[end + 3:])
                flush()
            else:
                comment = n
                within = (True, 0) if quote else (False, items[-1]) if items else None
        else:
            if marks and not quote:
                items.append(inner)
            in_quote = quote > 0
            para.append(" " * rel + content)
    flush()
    missing = [s for s in STORY_SECTIONS if s not in found]
    if found.get("Context") is False:
        missing.append('a line starting with "Does NOT do" or "No hace", followed by a colon or the end of the line, '
                       'in its Context')
    return missing, None if comment is None or within else first_line + comment, len(SCENARIO_RE.findall("\n".join(seen)))


def trunk_stories() -> dict[str, dict]:
    """In a pull request (HARN-029): the trunk commit's own backlog/stories/*.md, id -> front matter (with `_path` and
    `_scenarios`), read from its tree: a story done on the trunk is judged by TRACE-1 and INV-1 as the trunk has it,
    whatever the pull request does to its file (ESC-815). {} outside a pull request; an error when the trunk's
    folder can't be listed."""
    base = SWITCH_BASE[0]
    if base is None:
        return {}
    out = subprocess.run(["git", "ls-tree", "-z", "--full-tree", base, "--", "backlog/stories/"], cwd=ROOT,
                         capture_output=True, env=LITERAL) if base != STRICT else None
    if out is None or out.returncode != 0:
        errors.append("pull request: the trunk's backlog/stories can't be listed, so the stories done there can't be "
                      "judged as the trunk has them (HARN-029)")
        return {}
    found: dict[str, dict] = {}
    for entry in out.stdout.split(b"\0"):
        meta_part, _, name = entry.partition(b"\t")
        fields = meta_part.split()
        try:
            path = name.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if len(fields) != 3 or fields[1] != b"blob" or not re.fullmatch(r"backlog/stories/[^/]+\.md", path):
            continue
        text, ok = base_text(path)
        meta = read_story(ROOT / path, text) if ok and text is not None else None
        if meta and isinstance(meta.get("id"), str) and meta["id"] not in found:
            found[meta["id"]] = {**meta, "_path": path}
    return found


def cited_titles() -> str:
    """Active test titles across the repo, for TRACE-1."""
    titles = []
    for base in TITLE_DIRS:
        for path in (ROOT / base).rglob("*") if (ROOT / base).exists() else []:
            rel = path.relative_to(ROOT).as_posix()
            if VENDORED & set(rel.split("/")) or not path.is_file():
                continue
            if (TEST_FILE_RE.search(rel) and base not in ("tests", "test")) or PY_TEST_FILE_RE.search(rel):
                titles += test_titles(read(path, lenient=True) or "", rel)
    return "\n".join(titles)


def overlaps(a: str, b: str) -> bool:
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def ancestors(path: str) -> list[str]:
    """Every b with overlaps(path, b) because path lies under it: 'a/b/c' → ['a', 'a/b']."""
    return [path[:k] for k, c in enumerate(path) if c == "/"]


def wave_clashes(pending: list[str], stories: dict, areas: list[dict]) -> list[tuple[str, str]]:
    """Pairs of pending stories (in `pending` order) that share a wave and a path or critical area.
    Found through an index of paths and areas per wave, not by comparing every pair: the
    SessionStart `--brief` runs this on every backlog, however big (NFR-1)."""
    order = {sid: i for i, sid in enumerate(pending)}
    waves: dict = {}
    for sid in pending:
        waves.setdefault(stories[sid].get("wave"), []).append(sid)
    pairs = set()
    for group in waves.values():
        exact: dict[str, set] = {}  # path → stories that touch it
        under: dict[str, set] = {}  # path → stories that touch something under it
        in_area: dict[str, set] = {}  # critical area → stories that touch it
        for sid in group:
            for t in stories[sid].get("touches", []):
                exact.setdefault(t := t.rstrip("/"), set()).add(sid)
                for up in ancestors(t):
                    under.setdefault(up, set()).add(sid)
            for name in areas_hit(stories[sid].get("touches", []), areas):
                in_area.setdefault(name, set()).add(sid)
        for sid in group:
            near = set()
            for t in stories[sid].get("touches", []):
                near |= exact.get(t := t.rstrip("/"), set()) | under.get(t, set())
                for up in ancestors(t):
                    near |= exact.get(up, set())
            for sids in in_area.values():
                if sid in sids:
                    near |= sids
            pairs |= {(sid, o) for o in near if order[o] > order[sid]}
    return sorted(pairs, key=lambda p: (order[p[0]], order[p[1]]))


def ledger_upkeep() -> tuple[dict[str, str | None], dict[str, str]]:
    """(id -> its upkeep kind or None, id -> why not) from `ledger.py upkeep --json`: the ledger's one rule for what an
    upkeep story is (HARN-024: id prefix, a label every version carries, commits only in the kind's footprint), over
    HEAD's history. Anything the ledger cannot answer counts as no upkeep story: the doctor fails closed."""
    try:
        out = subprocess.run([*ledger_cmd(), "upkeep", "--json"], cwd=ROOT, capture_output=True, text=True,
                             timeout=120)
        data = json.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        data = None
    kinds = data.get("upkeep") if isinstance(data, dict) and data.get("schema") == 1 else None
    why = data.get("why") if isinstance(data, dict) and isinstance(data.get("why"), dict) else {}
    if not isinstance(kinds, dict):
        return {}, {}
    return ({k: v for k, v in kinds.items() if isinstance(k, str) and (v is None or isinstance(v, str))},
            {k: v for k, v in why.items() if isinstance(k, str) and isinstance(v, str)})


def upkeep_story(meta: dict, valid: dict[str, str | None]) -> bool:
    """An upkeep story (HARN-024): a known `upkeep` kind on a story with `risky = true` that the ledger holds valid
    (ledger_upkeep). The doctor never decides it from the label alone."""
    return meta.get("upkeep") in UPKEEP and meta.get("risky") is True and valid.get(meta.get("id")) == meta["upkeep"]


# ── PRD-1 (PLAN-001): the PRD's lines have ids, and every story says which ones it serves ──
PRD_PATH = "docs/prd.md"
# The sections whose headings matter (ESC-652, ESC-655): a level 1 or 2 heading naming the section's word anywhere is
# that section (`## 1. Success metrics`, `## MVP scope`, `## User flows`); a `###` or deeper heading never changes the
# section (ESC-684, ESC-685). Scope is the exception: a Scope heading is one by prd_scope_headings, at any level
# (ESC-1059, ESC-1060). English or Spanish. Ids define themselves by their place more than by these headings
# (ESC-682): see read_prd.
PRD_SECTIONS = (("scope", "scope|alcance"), ("journeys", "journeys?|recorridos?|flows?|flujos?"),
                ("metrics", "metrics?|métricas?|metricas?"))
PRD_SECTION_RES = tuple((name, re.compile(rf"(?i)\b(?:{words})\b")) for name, words in PRD_SECTIONS)
# A release-plan section (ESC-1080, Leo's decision of 2026-12-05, narrowed for ESC-1001): a top-level section outside
# every Scope section whose heading names a release plan, in English or Spanish (prd_plan_headings). An SC id
# defined in one loses to any other definition of it (read_prd).
PRD_PLAN_RE = re.compile(r"(?i)\b(?:milestones?|roadmaps?|timelines?|phases|releases|release plans?|hitos?|"
                         r"hojas? de ruta|cronogramas?|fases|lanzamientos?)\b")
PRD_BUCKETS = (("In", "in|dentro"),
               ("Later", "later|later releases|next|next release|después|despues|más adelante|mas adelante|"
                         r"más tarde|mas tarde|future|futuro|post[- ]?mvp|(?:phase|fase) (?:[2-9]|[1-9]\d+)|"  # ESC-824
                         r"deferred|v(?:[2-9]|[1-9]\d+)|backlog|stretch|para m[áa]s adelante|futuras versiones|"
                         r"pr[óo]ximamente|pospuesto"),  # ESC-837
               ("Out", r"out|fuera|not in (?:the )?mvp|not in(?: the)?(?= scope)|no entra en (?:el )?mvp|"  # ESC-1059
                       r"non[- ]?goals|no objetivos"))  # ESC-837
# A bucket label, bold or heading, its whitespace collapsed: after optional numbering, the bucket's word, maybe
# `scope` / `of scope` / `alcance` / `del alcance` / `de alcance`, then the end, a parenthetical, or a colon, comma or
# dash and free text: `**In scope (MVP):**`, `### 5. Out of scope`, `**Later — after the first 100 bookings:**`,
# `**Later: after …**`, `**Later, once …:**` (ESC-681, ESC-696). `**Out of hours:**` is a note (ESC-680). Fullmatched
# on text with single spaces: linear. After a scope word, a short release phrase too: `**Out of scope for v1:**`,
# `**In scope for the pilot:**`; `**Not in the MVP:**`, `### Not in scope` and `**No entra en el MVP:**` are Out.
PRD_LABEL_TAIL = (r"(?: (?:of scope|scope|del alcance|de alcance|alcance)(?: (?:for|in|para|en) [^:()]{1,40})?)?"
                  r"(?: ?\([^()]*\))? ?(?:[:,—–].*| - .*| -)?")
PRD_BUCKET_LABEL_RES = tuple((name, re.compile(rf"(?i)(?:\d+(?:\.\d+)*[.)]? ?)?(?:{words}){PRD_LABEL_TAIL}"))
                             for name, words in PRD_BUCKETS)
# A Later word anywhere in an In label (`**In scope for v2:**`, `**In (phase 2):**`, `**In — next release:**`): the
# label is ambiguous, no bucket, and its error says to choose In or Later (ESC-865).
PRD_LATER_WORD_RE = re.compile(rf"(?i)(?<!\w)(?:{PRD_BUCKETS[1][1]})(?!\w)")
# A metrics table is known by its header (a metric column and a target column), by its section (a metrics heading),
# or by a body row whose first cell is MET-nnn, whatever the heading (ESC-822). Its cells are read by header name, in
# English or Spanish (ESC-687, ESC-695, ESC-822); Target, By and How it is measured are required, Metric is not. A
# column takes the first header its words match that no column took before, in the order how, metric, target, by
# (`Measured by` is How, not By); then a Goal / Objetivo header is the metric when no column holds it, else the target.
PRD_METRIC_COLUMNS = (("metric", "Metric",
                       re.compile(r"(?i)\b(?:metrics?|métricas?|metricas?|kpis?|indicators?|indicador(?:es)?)\b")),
                      ("target", "Target", re.compile(r"(?i)\b(?:targets?|meta|valor)\b")),
                      ("by", "By", re.compile(r"(?i)\b(?:by|date|deadline|para|fecha|plazo)\b")),
                      ("how", "How it is measured",
                       re.compile(r"(?i)\b(?:how|measured|cómo|como|medición|medicion|fuente|source)\b")))
PRD_GOAL_RE = re.compile(r"(?i)\b(?:goals?|objetivos?)\b")
# A header naming a current value is never the Target column, nor a Goal one (ESC-1047); plain `Valor` is a Target.
PRD_CURRENT_RE = re.compile(r"(?i)\b(?:current|baseline|today|actual|hoy|l[íi]nea base|valor actual)\b")
PRD_BOLD_RE = re.compile(r"\s*(?:\*\*([^*]+)\*\*|__([^_]+)__)")  # from the start only: linear (ESC-626)
PRD_BULLET_RE = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)")  # a list item, its checkbox left out
PRD_OTHER_BULLET_RE = re.compile(r"\s*([•·‣◦–—])\s*(.*)")  # a list mark Markdown doesn't read (ESC-821)
# `[SC-001] …`, `**[SC-001]** …`; link text, `[Met Office](url)` or `[SC Johnson][sj]`, is never an id (ESC-863)
PRD_START_RE = re.compile(r"(?:\*\*)?\[([^\]\n]{0,40})\](?![(\[])(?:\*\*)?\s*(.*)")
# What reads as an id: `sc-004`, `SC_004`, `MET 002`, `SC-00a`; it holds a digit, so `[SC Johnson]` doesn't (ESC-863)
PRD_LIKE_RE = re.compile(r"(?i)\s*(?:sc|jrn|met)(?![a-z])[\W_]{0,3}\d")
PRD_TOKEN_RE = re.compile(r"\[((?:SC|JRN|MET)-\d+)\]")  # a bracketed id, any digit count
# A bracketed id in any case, with `-`, `_`, a space or no separator (ESC-1052): not exactly SC-nnn, JRN-nnn or MET-nnn,
# it is malformed, on whatever line it stands.
PRD_ANY_TOKEN_RE = re.compile(r"(?i)\[((sc|jrn|met)[-_ ]?(\d+))\](?![(\[])")
# A bare id is definition-shaped (ESC-1051) when it starts a heading or a list item, is bold, or is followed by one of
# these: a colon, a dash, a hyphen or `(`. Any other bare id is a reference.
PRD_DEF_TAIL_RE = re.compile(r" ?(?:[:—–(]|-(?:\s|$))")
# A line that is only emphasized text, a colon allowed (ESC-1054): `*Later:*`, `_Later_`, `***Later:***`. Linear: the
# text holds neither mark.
PRD_EMPH_RE = re.compile(r"(?:\*{1,3}|_{1,3})([^*_]+)(?:\*{1,3}|_{1,3}) ?:?")
PRD_ID_SEARCH_RE = re.compile(r"(?i)(?:sc|jrn|met)[-_ ]?\d")  # an italic line holding an id is a reference (ESC-1054)
PRD_SKIPPED_ID_RE = re.compile(r"(?i)(?:\*\*|__)?\[?(?:\*\*|__)?((?:sc|jrn)[-_ ]?\d+)(?![\w-])")  # ESC-821
PRD_MET_CELL_RE = re.compile(r"(?i)met[-_ ]?\d+")  # a body row's first cell: the table is a metrics table (ESC-822)
# A note area (ESC-617, ESC-627): a heading or label (a bold line alone, a colon line in Scope) whose text starts with
# one of these words (ESC-1048: `### Changes since v1`, `### Historial de cambios`). Its list items are notes and an id
# starting a line there is a reference, until the next heading of its level or higher, or the next bold line (a
# heading's area) or the next heading or bold line (a bold line's area). Fullmatched: `.*` after a word end, linear.
# Risks discuss ids, they define none: `- [JRN-005] breaks if …` under Risks is a reference (ESC-868).
PRD_NOTE_WORDS = (r"(?:notes?|notas?|changes?|cambios?|change ?logs?|revision history|version history|"
                  r"historial(?: de cambios)?|comments?|comentarios?|open questions?|preguntas abiertas|context|"
                  r"contexto|assumptions?|supuestos?|risks?|riesgos?)")
PRD_NOTE_RE = re.compile(rf"(?i)(?:\d+(?:\.\d+)*[.)]? ?)?{PRD_NOTE_WORDS}(?![\w-]).*")
PRD_NOTE_WORD_RE = re.compile(rf"(?i){PRD_NOTE_WORDS}")  # a note word alone (ESC-862)
NOTE_HINT = "if this is a note or change record, put it under a Notes or Changes heading"
# Every id the PRD names, bracketed or not (ESC-849): one defined nowhere is an error when it is bracketed, `[SC-004]`
# (link text is no id), and a warning when it is a bare token, `SC-700` (ESC-870).
PRD_REF_RE = re.compile(r"(?<![\w-])((SC|JRN|MET)-\d{3})(?![\w-])")
# A bracketless id token (ESC-842): on a line in Scope, Key journeys or the metrics section that the reader did not
# read, it is an error naming it. `[SC-002]` in a note line or an italic line is a reference.
PRD_BARE_TOKEN_RE = re.compile(r"(?<![\[\w-])((SC|JRN|MET)-\d{3})(?![\w-])")
PRD_JOURNEY_NAME_RE = re.compile(r"(?i)(?<![\w-])sc[-_]\d+(?![\w-])")  # every SC id a journey line names (ESC-845)
PRD_MET_ITEM_RE = re.compile(r"(?i)\[?(met[-_ ]?\d+)\]?(?![\w-])")  # a list item starting with a metric id (ESC-839)
# A metric cell holding only a placeholder is empty (ESC-637).
PRD_BLANK_CELL_RE = re.compile(r"(?i)\s*(?:[—–-]|tbd|tbc|\?|n/a|por definir|a definir)?\s*")
PRD_BARE_SC_RE = re.compile(r"(?i)(?:\*\*)?(sc[-_ ]?\d+)(?![\w-])")  # `SC-001 …`, `**SC-001** …`: no brackets (ESC-656)
PRD_ID_RE = re.compile(r"^(?:SC|JRN|MET)-\d{3}$")
PRD_CODE_ID_RE = re.compile(r"`\s*\[?((?:SC|JRN|MET)-\d{3})\]?\s*`")  # an id in a code span, `[SC-003]` (ESC-867)
PRD_SHOWN = 20  # malformed ids named one by one; past it, a count
PRD_SETEXT_RE = re.compile(r" {0,3}(?:=+|-+)[ \t]*")  # a setext heading's underline, fullmatched (ESC-864)
# An ATX heading's run of `#`: a space, a tab or the end of the line after it, as CommonMark says (ESC-981); `#14 tracks
# the copy.` and `#prd #draft` are paragraph text. Matched at the line's start: linear.
PRD_ATX_RE = re.compile(r"#+(?=[ \t]|$)")
# A line of YAML front matter (ESC-1018): blank, a comment, indented, a list item, or `key:` with a value or none.
PRD_YAML_RE = re.compile(r"""|#.*|[ \t].*|-(?:[ \t].*)?|[\w"'][^:]*:(?:[ \t].*)?""")
# A Scope-named heading that opens no bucket and names a note or log word (`## Scope changes`, `## Scope decisions`,
# `## Scope history`, `## Scope log`, `## Risks and scope creep`) is a record of the scope, not the Scope section, for
# the release-plan rule too (ESC-980): its lines beat no plan line. A plain `## Scope` that opens no bucket still does
# (ESC-1081).
PRD_LOG_RE = re.compile(r"(?i)(?<![\w-])(?:notes?|notas?|changes?|cambios?|change ?logs?|logs?|registros?|history|"
                        r"historia|historial|decisions?|decisiones|comments?|comentarios?|open questions?|"
                        r"preguntas abiertas|risks?|riesgos?|creep)(?![\w-])")
# What PRD-1 fails the doctor on (ESC-866, Leo's decision of 2026-12-05): an In line no story serves (one without a
# priority counts as a must) and a journey no story serves ("unserved"); an [SC-nnn] under no bucket label no story
# serves ("loose", ESC-1064, Leo's cut-back decision); an open story with no serves, a serves that
# is not a list of ids, or one serving a Later or Out line, a line under an unknown bucket label or an id the PRD
# doesn't define ("story"); a bracketed reference to an id defined nowhere, or a journey naming one ("undefined",
# ESC-870: a bare token defined nowhere is a warning); a vague phrase, as in docs/context (S5, "vague"). Every other
# PRD-1 complaint is about how the PRD is written ("format"): a warning with the same words, so warnings alone leave
# the doctor healthy and `--ci` at 0 (INV-006).
PRD_ERROR_KINDS = frozenset({"unserved", "loose", "story", "undefined", "vague"})


def prd_say(kind: str, message: str) -> None:
    """A PRD-1 complaint, an error or a warning by its kind (PRD_ERROR_KINDS)."""
    (errors if kind in PRD_ERROR_KINDS else warnings).append(message)


def strip_comments(text: str, keep_lines: bool = False) -> str:
    """The text without `<!-- … -->` comments, in one pass (a lazy regex backtracks on many unclosed openers,
    ESC-626). An opener never closed is no comment: what follows it is read. With `keep_lines`, a comment leaves its
    line breaks, so line numbers stay those of the file (ESC-638)."""
    kept, i = [], 0
    while (start := text.find("<!--", i)) != -1:
        end = text.find("-->", start + 4)
        if end == -1:
            break
        kept.append(text[i:start])
        if keep_lines:
            kept.append("\n" * text.count("\n", start, end))
        i = end + 3
    kept.append(text[i:])
    return "".join(kept)


def prd_bucket(text: str) -> str | None:
    """The bucket a bold run's text or a heading's title names as a label, or None (ESC-680, ESC-681, ESC-696). An In
    label holding a Later word names no bucket (ESC-865, prd_ambiguous)."""
    text = " ".join(text.split())
    name = next((name for name, label in PRD_BUCKET_LABEL_RES if label.fullmatch(text)), None)
    return None if name == "In" and PRD_LATER_WORD_RE.search(text) else name


def prd_ambiguous(text: str) -> bool:
    """Whether a label reads as In and holds a Later word: `In scope for v2`, `In (phase 2)` (ESC-865)."""
    text = " ".join(text.split())
    return bool(PRD_BUCKET_LABEL_RES[0][1].fullmatch(text) and PRD_LATER_WORD_RE.search(text))


def prd_bold_bucket(body: str) -> tuple[bool, str | None]:
    """Whether `body` (a line or a list item's text) starts with a bold run, and the bucket it labels. The bold text
    is the label: `**In** (MVP):`, `**In (MVP)** — …`, `__Later:__`; never `**Later**, we may …` (ESC-623, ESC-696)."""
    m = PRD_BOLD_RE.match(body)
    if not m:
        return False, None
    bold, after = (m.group(1) or m.group(2)).rstrip(), body[m.end():].lstrip()
    labelled = bold.endswith(":") or not after or after[0] in "(:—–" or after[:2] == "- "
    return True, prd_bucket(bold) if labelled else None


def prd_metric_columns(names: list[str]) -> dict[str, int | None]:
    """A table header's cells → the index of each PRD_METRIC_COLUMNS column, or None (ESC-822)."""
    columns: dict[str, int | None] = dict.fromkeys(("metric", "target", "by", "how"))
    rxs = {key: rx for key, _, rx in PRD_METRIC_COLUMNS}
    current = {i for i, n in enumerate(names) if PRD_CURRENT_RE.search(n)}  # `Valor actual`, `Baseline` (ESC-1047)
    for key in ("how", "metric", "target", "by"):
        columns[key] = next((i for i, n in enumerate(names) if rxs[key].search(n) and i not in columns.values()
                             and not (key == "target" and i in current)), None)
    goal = next((i for i, n in enumerate(names) if PRD_GOAL_RE.search(n) and i not in columns.values()
                 and i not in current), None)
    if goal is not None and columns["metric"] is None:  # `| Goal | Target |`: the goal is the metric
        columns["metric"] = goal
    elif goal is not None and columns["target"] is None:  # `| KPI | Goal |`: the goal is the target
        columns["target"] = goal
    return columns


def prd_list_form(token: str) -> tuple[str, str]:
    """An SC or JRN token as an id (`SC-nnn` when malformed) and the list item to write it as (ESC-821)."""
    kind = "SC" if token[:2].upper() == "SC" else "JRN"
    iid = re.sub(r"[-_ ]", "-", token.upper(), count=1)
    iid = iid if PRD_ID_RE.match(iid) else f"{kind}-nnn"
    return iid, (f"- [{iid}] (must) …" if kind == "SC" else f"- [{iid}] Who: what — step → step (SC-001)")


def prd_depth(line: str) -> int:
    """The level of the ATX heading `line` is, or 0 when it is none: a run of `#` needs a space, a tab or the end of
    the line after it (ESC-981, CommonMark), so `#14 tracks the copy.` and a tag line `#prd #draft` are paragraphs."""
    m = PRD_ATX_RE.match(line)
    return len(m.group()) if m else 0


def prd_front_matter(lines: list[str]) -> int:
    """The number of lines the PRD's YAML front matter takes at its start, its two `---` lines included, or 0 when it
    has none (ESC-1018): a first line `---`, then YAML lines (PRD_YAML_RE), closed by `---` or `...`. Its closing `---`
    is no setext underline (prd_setext), and the document title is looked for after it (prd_title)."""
    if not lines or lines[0].lstrip("\ufeff").rstrip() != "---":
        return 0
    for i in range(1, len(lines)):
        line = lines[i].rstrip()
        if line in ("---", "..."):
            return i + 1
        if not PRD_YAML_RE.fullmatch(line):
            return 0
    return 0


def prd_fences(lines: list[str]) -> tuple[set[int], int | None]:
    """The indexes of the lines that are fenced code, fence lines included, and the index of a fence still open at the
    end, or None (ESC-871). Fences follow CommonMark: three or more backticks or tildes open one, but a backtick fence
    whose info string holds a backtick is no fence (```serves``` is inline code); it closes at a line of only the same
    mark, at least as long. A fence opened inside a list item closes when the item ends: at the first non-blank line
    indented less than the item's content. One still open at the end of the file hides what follows it."""
    hidden: set[int] = set()
    items: list[int] = []  # the content column of each open list item, innermost last
    fence: tuple[str, int, int, int] | None = None  # its mark, its length, its item's content column, its line
    para = False  # the line before is paragraph text: a line indented less may be its lazy continuation
    for i, raw in enumerate(lines):
        line = raw.expandtabs(4).rstrip()
        text = line.lstrip(" ")
        indent = len(line) - len(text)
        if fence is not None:
            if not text or indent >= fence[2]:  # still inside the fence's list item, or at the top level
                hidden.add(i)
                if text and set(text) == {fence[0]} and len(text) >= fence[1]:  # the closing fence
                    fence, para = None, False
                continue
            fence = None  # the list item ends, and so does the fence opened in it
        if not text:
            para = False
            continue
        opener = re.match(r"(`{3,}|~{3,})(.*)", text)
        opener = None if opener and opener.group(1)[0] == "`" and "`" in opener.group(2) else opener
        flat = text.replace(" ", "").replace("\t", "")
        rule = len(flat) >= 3 and flat[0] in "-*_" and not flat.strip(flat[0])
        bullet = None if rule else re.match(r"(?:[-*+]|\d{1,9}[.)])( +|$)", text)
        if not (para and not (opener or bullet or rule or prd_depth(text) or text.startswith(">"))):  # not lazy
            while items and indent < items[-1]:
                items.pop()
        if bullet:  # its content column: after the mark and its spaces, or one space when more than four or none
            gap = len(bullet.group(1))
            items.append(indent + bullet.end() - (gap - 1 if gap > 4 or not text[bullet.end():] else 0))
        if opener:
            fence, para = (opener.group(1)[0], len(opener.group(1)), items[-1] if items else 0, i), False
            hidden.add(i)
            continue
        para = not (rule or prd_depth(text))
    return hidden, (fence[3] if fence is not None else None)


def prd_setext(lines: list[str], hidden: set[int] | None = None) -> list[str]:
    """The lines with each setext heading written as an ATX one (`Risks` over `-----` → `## Risks`, `=====` → `#`)
    and its underline blank, so line numbers stay (ESC-864). The text line is a paragraph line: not blank, indented
    less than four, no heading, list item, table row, quote, fence, underline or thematic break, nor the wrapped text
    of a list item; a `---` under anything else stays a thematic break, and so does the closing `---` of YAML front
    matter (prd_front_matter, ESC-1018). Fenced code blocks (`hidden`, prd_fences) are left as they are."""
    out = list(lines)
    hidden = prd_fences(lines)[0] if hidden is None else hidden
    front = prd_front_matter(lines)
    for i, line in enumerate(lines):
        if i in hidden or i < front:
            continue
        if i == 0 or i - 1 in hidden or not PRD_SETEXT_RE.fullmatch(line.rstrip()):
            continue
        prev = out[i - 1].rstrip()
        flat = prev.replace(" ", "").replace("\t", "")
        if (not prev.strip() or len(prev) - len(prev.lstrip(" ")) >= 4
                or prd_depth(prev.lstrip()) or prev.lstrip().startswith(("|", ">", "```", "~~~"))
                or PRD_BULLET_RE.match(prev)
                or PRD_SETEXT_RE.fullmatch(prev) or (len(flat) >= 3 and flat[0] in "-*_" and not flat.strip(flat[0]))
                or DELIMITER.match(prev) or (i >= 2 and PRD_BULLET_RE.match(out[i - 2]))):
            continue
        title = prev.strip()
        bold = re.fullmatch(r"(\*\*|__)(.+)\1", title)  # `**Later:**` over dashes: the heading `Later:`
        out[i - 1] = ("#" if "=" in line else "##") + " " + (bold.group(2).strip() if bold else title)
        out[i] = ""
    return out


def prd_scope_headings(lines: list[str], hidden: set[int]) -> set[int]:
    """The indexes of the Scope headings among `lines` (setext headings written as ATX ones, prd_setext), fenced
    lines (`hidden`) left out: the one definition of the Scope section (Leo's cut-back decision of 2026-12-05,
    ESC-1064 to ESC-1066). A Scope heading names scope or alcance and is no bucket heading by prd_bucket (`## Out of
    scope`, `### Not in scope`); scope wins over note and journeys words (`## Context and scope`, `## Scope and user
    flows`). One of level 2 or deeper counts; one of level 1 is a title, not the Scope section, when its own region
    (up to the next level 1 heading) holds another Scope heading, so `# Shop — MVP scope` over `## Scope` is no Scope
    section wherever it stands (after front matter or a tag line too), while `# Scope` in a PRD whose sections are
    level 1 stays one even when `## Scope creep` sits under `# Risks` (ESC-1060, ESC-931). The Scope section is the
    region of the outermost Scope heading: a Scope heading nested in it neither ends nor restarts it, and it runs to
    the next heading of the same or a higher level than that outer heading (ESC-930, read_prd)."""
    heads = [(i, depth) for i, line in enumerate(lines) if i not in hidden and (depth := prd_depth(line))]
    found: set[int] = set()
    title, holds = None, False  # the open level 1 Scope heading, and whether its region holds another Scope heading
    for i, depth in heads:
        scope = PRD_SECTION_RES[0][1].search(text := lines[i][depth:]) and not prd_bucket(text.strip())
        if depth == 1:
            if title is not None and not holds:
                found.add(title)
            title, holds = (i if scope else None), False
        elif scope:
            found.add(i)
            holds = holds or title is not None
    if title is not None and not holds:
        found.add(title)
    return found


def prd_title(lines: list[str], hidden: set[int]) -> int | None:
    """The index of the PRD's document title among `lines`, fenced lines (`hidden`) left out: its first heading, when
    it is level 1 and the next heading is deeper (`# Project scope: Shop booking` over `## Key journeys`); None
    otherwise, as in a PRD whose sections are level 1. For the release-plan rule a title is never the Scope section,
    even when it names scope (ESC-1012, Leo's decision of 2026-12-05): only a Scope heading below it is (read_prd).
    YAML front matter (prd_front_matter) and tag lines (`#prd #draft`, no heading by prd_depth) above it are skipped
    (ESC-1018)."""
    front = prd_front_matter(lines)
    heads = ((i, depth) for i, line in enumerate(lines)
             if i >= front and i not in hidden and (depth := prd_depth(line)))
    first, after = next(heads, (None, 0)), next(heads, (None, 0))
    return first[0] if first[1] == 1 and after[1] > 1 else None


def prd_plan_headings(lines: list[str], hidden: set[int], scope: set[int]) -> set[int]:
    """The indexes of the release-plan headings among `lines` (ESC-1080, narrowed by Leo's decision of 2026-12-05,
    ESC-1001): a top-level section outside every Scope section whose heading names a release plan (PRD_PLAN_RE:
    `## Milestones`, `## Roadmap`, `## Hoja de ruta`) and is no bucket heading by prd_bucket (`## Later releases`) and
    no note area. A top-level section is a heading at the PRD's section level: level 2, or level 1 when no deeper
    heading sits in its region (one that has one is a title: `# Timeline — PRD` over `## Scope`; so is `# Roadmap`
    over `## Phase 2`, ESC-1002). A heading inside a Scope section (`scope`, prd_scope_headings: the region of the
    outermost Scope heading; read_prd leaves the document title out, prd_title, ESC-1012, and keeps a Scope heading
    that opens no bucket in, ESC-1081), at any depth, is never a release plan (`### Timeline` grouping In lines).
    Fenced lines (`hidden`) are left out. The section runs to the next heading of the same or a higher level, and its
    lines inside a nested Scope section are Scope's (read_prd)."""
    found: set[int] = set()
    title = None  # the open level 1 release-plan heading, while no deeper heading follows it
    scope_at = 0  # the level of the open Scope section's heading, 0 outside one
    for i, line in enumerate(lines):
        if i in hidden or not (depth := prd_depth(line)):
            continue
        text = line[depth:].strip()
        if scope_at and depth <= scope_at:
            scope_at = 0
        if i in scope and not scope_at:
            scope_at = depth
        plan = (not scope_at and depth <= 2 and PRD_PLAN_RE.search(text) is not None and not prd_bucket(text)
                and not PRD_NOTE_RE.fullmatch(text))
        if depth == 1:
            if title is not None:
                found.add(title)
            title = i if plan else None
            continue
        title = None
        if plan:
            found.add(i)
    if title is not None:
        found.add(title)
    return found


def read_prd(_dropped: frozenset[int] = frozenset()) -> dict | None:
    """docs/prd.md's ids, comments and fenced code blocks left out (ESC-624); None when there is no PRD. Strict: an id
    the reader can't place is a complaint saying what to write, never silence. Below, "an error" is such a complaint;
    check_prd makes it a warning unless it is an id defined nowhere (`undefined`), since how the PRD is written never
    fails the doctor (PRD_ERROR_KINDS, ESC-866). A line whose id is malformed or unbracketed defines nothing.
    An id defines itself by its place, not by the wording of its section's heading (ESC-682); anywhere else it is a
    reference (ESC-652): a change row, a `Note: [SC-…]` line, an italic `_[SC-…]_` (ESC-688). SC: a bucket label
    (prd_bucket; bold, a heading, a list item whose nested items it holds, ESC-694, or plain text alone with its
    colon inside the Scope section, ESC-629) opens a bucket region. By Leo's cut-back decision of 2026-12-05
    (ESC-1064 to ESC-1067) a plain label, emphasized or not, opens one only inside the Scope section (prd_scope_headings,
    the one definition: a heading naming scope or alcance that is no bucket heading, scope winning over note and
    journeys words; a level 1 one is a title when its own region holds another Scope heading, so a title naming scope
    never swallows Key journeys, ESC-931; the section is the region of the outermost Scope heading, a nested one
    restarting nothing, ESC-930); outside it only bold labels and bucket headings open buckets, and a plain label
    there opens none: in a note area it is a note (ESC-894), in a bold label's region it ends the region, and the ids
    under it are loose (ESC-932). Only in Scope a plain label
    ends a note area (ESC-895). An indented line inside a list item is never a label, plain or bold (ESC-1067). A
    region ends at the next label or at a heading of the level of the heading the label sits under, or higher (a
    heading label: its own level). An id on the label's own line
    is an error (ESC-619). In a region a list item or line starting [SC-nnn] defines it; every other list
    item there is "without an id", or "malformed" when it starts with what reads as an id (ESC-622, ESC-650),
    whatever subheading it sits under (ESC-617, ESC-659). The exception is a note area (PRD_NOTE_RE: `### Notes`,
    `**Changes:**`, `## Open questions`): its list items are notes and an id starting a line or a table row there is
    a reference (ESC-627, ESC-838). Inside Scope a bold line alone, or a plain line ending in a colon, is a label, a
    note word, or one error "unknown bucket label" that closes the region, and groups are ### subheadings (ESC-824,
    ESC-837); a label with an In and a Later word is one too, "choose In or Later" (ESC-865). By Leo's fail-safe
    decision (round 19, ESC-932) the [SC-nnn] ids under a line that closes a region without naming a bucket (a plain
    colon line, a bold group line, a prose line ending in a colon, in Scope or after a bold label's region outside it)
    are loose. A lazy continuation line that is a colon line naming no bucket closes a region too: ESC-936 is
    reverted (ESC-1072). A Scope heading whose region opens no bucket (no bucket label or bucket heading in it: `##
    Scope changes`, `## Risks and scope creep`) is no Scope section: the reader runs again without it, and its ids
    are read as under any other heading (ESC-1073). With a Scope section, any occurrence of an id inside it, under a
    bucket or loose, wins: one
    outside it is then a reference and defines no bucket, so an id loose in Scope stays loose (ESC-933, ESC-934). An
    outside occurrence under a bucket heading (`## Out of scope`, `## Later`) is still defined twice when Scope
    defines the id under a bucket; one under a bold or plain label, or under no bucket, is not (ESC-935). By Leo's
    decision of 2026-12-05 (ESC-1080), an SC id defined in a release-plan section (prd_plan_headings: a top-level
    section outside every Scope section named Milestones, Roadmap, Hoja de ruta…; its lines inside a nested Scope
    section are Scope's, ESC-1001) loses to a definition of it under a bucket label or bucket heading, or inside a Scope
    section, a loose line there included, even in one that opens no bucket (ESC-1081) unless its heading names a note
    or log word, `## Scope changes`, `## Scope log` (PRD_LOG_RE, ESC-980), with no defined twice for that pair; an id
    cited at the start of a list item in another section (Dependencies, Acceptance criteria) does not beat it
    (ESC-1013). For this rule the document title is never the Scope section, even when it names scope (prd_title,
    ESC-1012), YAML front matter or a tag line above it too (ESC-1018). Two definitions outside release plans keep the
    rules above. Ids are read with bold stripped, italics not (ESC-836). A line starting
    with a MET id in the metrics
    section is an error unless the table defines it: a metric is a table row (ESC-839); anywhere else it is a
    reference (ESC-861). A JRN line in a region is an error:
    journeys go under Key journeys (ESC-840). Outside any region a [SC-nnn] start is a
    reference to an id defined in one, else an error "under no bucket label" (ESC-686), and still defined, with no
    bucket (`loose`, ESC-872); check_prd fails the doctor when no story serves a loose id (ESC-1064). In a region or
    under a Scope heading a line starting SC-nnn without brackets is an error (ESC-656). JRN: a line starting [JRN-nnn] under a
    journeys heading, or a list item starting it anywhere outside Scope and note areas, whatever its section is
    called (ESC-618, ESC-868; inside Scope outside a region, only one that reads as a journey); under a journeys
    heading every other item is a problem. Once a journey is defined under a journeys heading, or in one level 1-2
    section, a repeat elsewhere is a reference (ESC-827). Line numbers count the lines comments cover (ESC-638). MET:
    a row starting MET-nnn (bracketed or not) in a metrics table (PRD_METRIC_COLUMNS, prd_metric_columns), its cells
    read by header name; every other row there is a problem, and so is a missing required column; a table with a MET row
    but no metric column is a reference when the id is defined already (ESC-652); a placeholder cell is empty in
    check_prd (ESC-637). In a bucket region or under a scope or journeys heading, an SC or
    JRN id starting a table row or a line with a mark Markdown doesn't read (`•`, `–`…) is an error: write it as a
    list item (ESC-821). A heading starting with an id is an error: write it as a list item (ESC-689). An item or
    line indented deeper than the list item before it is part of that item: it defines only when it starts with a
    valid id, and is never a problem of its own (ESC-683); so is a lazy line after it, until a blank line, a heading,
    a table or a new item, and a journey's wrapped text is read for its (SC-…) list (ESC-826); a journey's nested
    steps, and the lines under a `### [JRN-nnn]` heading up to the next heading of its level or higher, are its steps:
    every SC id there is named (ESC-1049). Every id the PRD names must be defined in it: one named anywhere (a note, a
    change row, a Risks item) but defined nowhere is an error when it is bracketed, a warning when it is a bare token
    (ESC-870), and nothing more when its line has a complaint of its own (ESC-849).
    A bare id is an error only in a definition's shape (it starts a heading or a list item, is bold, or a colon, dash
    or `(` follows it): write it with brackets; any other is a reference (ESC-1051). A bare or code-span id in a
    definition's shape is no definition: when the id is defined elsewhere it is a reference, no complaint (ESC-869),
    else it gets only its format complaint (ESC-867). A bracketed id in another case or
    with another separator is malformed on any line (ESC-1052); what reads as an id holds a digit, and link text
    (`[text](url)`, `[text][ref]`) is never one (ESC-863). A journey title line (bold or plain) owns the list after
    it as its steps, up to the next journey, heading or paragraph (ESC-1053). In Scope a line of emphasized text alone
    is a label line when it ends with a colon or is a bucket or note word alone, else prose (ESC-1054, ESC-862); so is
    a bucket word alone. A table in a note area is never a metrics table (ESC-1057). A setext heading is a heading
    (prd_setext, ESC-864); an ATX one needs a space or a tab after its run of `#`, so `#14 tracks …` is a paragraph
    (prd_depth, ESC-981).
    PRD-1 is on (`on`) when the PRD holds a bracketed canonical id, link text aside, or a metrics table row whose Id
    is MET-nnn (ESC-870); a PRD with only bare ids stays off.
    Fenced code follows CommonMark (prd_fences, ESC-871); a fence still open at the end is an error naming its line.
    `scope`: SC id → (bucket, priority or None); `loose`: SC ids defined under no bucket label; `journeys`: JRN id →
    (the SC ids its last parentheses name, the malformed names there); `metrics`: MET id → (target, by, how);
    `twice`: ids defined again; `malformed`: token → (its section, message); `unnamed`: lines without an id and other problems; `undefined`: ids named but defined
    nowhere and bracketed (ESC-849); `tokens`: bare ids defined nowhere (ESC-870); `on`: PRD-1 is on; `skipped`:
    an id written where the reader doesn't define it → what to write instead; `text`: the PRD read. Every pattern is
    anchored or linear, every seen-check a dict or set (ESC-626, ESC-654, ESC-697)."""
    path = ROOT / PRD_PATH
    if not path.exists() or (text := read(path)) is None:
        return None
    prd: dict = {"scope": {}, "journeys": {}, "metrics": {}, "twice": [], "malformed": {}, "unnamed": [], "on": False,
                 "skipped": {}, "undefined": [], "tokens": [], "loose": []}
    seen: set[str] = set()  # SC and MET ids defined
    homes: dict[str, object] = {}  # JRN id → "journeys" when defined under a journeys heading, else its section line
    loose: dict[str, None] = {}  # SC ids starting a line outside any bucket region
    read_lines: list[str] = []
    section, level, depth, area = None, 0, 0, 0  # the section, its heading's level, the last heading's level and line
    bucket, bucket_level = None, 0  # the bucket region and the level of the heading that bounds it
    bucket_head = False  # the bucket region was opened by a bucket heading, not a label (ESC-935)
    header, table, last, columns, item = False, False, "", None, None
    metric_table = False
    lazy, journey = False, None  # the line before belongs to a list item (ESC-826); the open journey: [id, names]
    unknown, unknown_level, unknown_said = None, 0, False  # an unknown bucket label and the level bounding it (ESC-824)
    group = None  # the "without an id" error of the list item before, until a nested line shows it groups (ESC-844)
    note = None  # a note area: the level of the heading that ends it, 99 for a bold line's (ESC-617, ESC-627)
    note_name, place = "", ""  # the note area's heading or label, and the last heading's title
    steps = None  # a `### [JRN-nnn]` heading's journey, open over its steps: [id, names, level] (ESC-1049)
    refs: dict[str, list[str]] = {}  # every id the PRD names → where it is first named, and first bracketed (ESC-870)
    shapes: list[tuple[str, str, tuple]] = []  # bare or code-span ids in a definition's shape, judged at the end (869)
    headed: set[str] = set()  # ids starting a heading: their error says what to write
    blank = after_blank = False  # the line before was blank
    met_items: list[tuple[str, int, str]] = []  # MET ids starting a line in the metrics section, not in its table
    outside: set[str] = set()  # SC ids defined, while the PRD has a Scope section, only outside it (ESC-933)
    twice_outside: list[str] = []  # SC ids defined twice outside the Scope section: twice unless Scope defines them
    headed_outside: set[str] = set()  # SC ids written outside the Scope section under a bucket heading (ESC-935)
    loose_inside: set[str] = set()  # SC ids loose inside the Scope section: they stay loose (ESC-934)
    planned: dict[str, None] = {}  # SC ids defined, so far, only in a release-plan section (ESC-1080)
    plan_twice: set[str] = set()  # SC ids defined twice in release-plan sections: twice unless defined elsewhere
    loose_plan: dict[str, None] = {}  # SC ids loose in a release-plan section: loose when nothing else defines them
    loose_rival: set[str] = set()  # SC ids loose inside a Scope section for the release-plan rule: they beat a plan

    def unplan(iid: str) -> None:  # another definition beats the release plan's (ESC-1080, ESC-1081)
        del planned[iid], prd["scope"][iid]
        seen.discard(iid)
        plan_twice.discard(iid)

    def loosen(iid: str) -> None:  # an [SC-nnn] under no bucket label, or one naming no bucket (ESC-872, ESC-932)
        if plan_at and not rival_at:  # in a release plan it loses to any other definition (ESC-1080); in a Scope
            # section nested in one it is Scope's (ESC-1001)
            loose_plan.setdefault(iid)
            return
        loose.setdefault(iid)
        if scope_at:  # loose inside Scope: it stays loose (ESC-934)
            loose_inside.add(iid)
        if rival_at:  # a loose line inside a Scope section, one that opens no bucket too, beats a release plan's
            loose_rival.add(iid)  # definition: the id is loose (ESC-1081); one cited elsewhere does not (ESC-1013)
            if iid in planned:
                unplan(iid)

    def malformed(token: str, what: str) -> None:
        prd["malformed"].setdefault(token, ("scope" if bucket or scope_at else section,
                                            f"{one_line(token, 40)} is a malformed id: {what} (PRD-1)"))

    def walks(text: str) -> None:
        """The lines the open journey names: every SC id in its line or a wrapped line of it, wherever it stands
        (`(see SC-010, SC-001)`, `(SC-001 and SC-002)`, ESC-625, ESC-826, ESC-845)."""
        journey[1].extend(PRD_JOURNEY_NAME_RE.findall(text))

    def record(walked: list) -> None:
        names = list(dict.fromkeys(walked[1]))
        good = [n for n in names if re.fullmatch(r"SC-\d{3}", n)]
        prd["journeys"][walked[0]] = (good, [n for n in names if n not in good])

    def close_journey() -> None:
        nonlocal journey
        if journey is not None:
            record(journey)
        journey = None

    def close_steps() -> None:  # the end of a journey heading's steps (ESC-1049)
        nonlocal steps
        if steps is not None:
            record(steps)
        steps = None

    def define_journey(iid: str, text: str) -> None:
        """A journey's definition; a repeat outside the area that defined it is a reference (ESC-827)."""
        nonlocal journey
        where, had = ("journeys" if section == "journeys" else area), homes.get(iid)
        if had is None or (where == "journeys" and had != "journeys"):  # a journey defined elsewhere first was a
            homes[iid], journey = where, [iid, []]                      # reference
            walks(text)
        elif had == where:
            prd["twice"].append(iid)

    def met_item(token: str, number: int, what: str) -> None:
        """A line starting with a MET id, not a table row (ESC-839). In the metrics section it is a metric written in
        the wrong shape unless the table defines the id, which read_prd knows only at the end; elsewhere it is a
        reference, and one defined nowhere is the ESC-849 error (ESC-861)."""
        if section == "metrics":
            met_items.append((token, number, what))

    def unread(token: str, kind: str, number: int) -> None:  # the closing check (ESC-842, ESC-1051)
        what = "written as a definition without brackets"
        if kind == "MET":
            met_item(token, number, what)
        elif kind == "JRN":
            hint = f"write it with brackets: [{token}] … (a list item or a ### heading)"
            shapes.append((token, "misplaced", (token, number, what, hint)))
        else:
            hint = f"write it with brackets: [{token}] … (a list item, `- [{token}] …`)"
            shapes.append((token, "misplaced", (token, number, what, hint)))

    def shaped(text: str, listed: bool, scope: bool) -> re.Match | None:
        """A bare id starting `text` (a heading's title, a list item's or a line's text) in a definition's shape: the
        line is a heading or a list item, the id is bold, or a colon, a dash or `(` follows it (ESC-1051). An SC id
        counts in Scope only."""
        bold = text[:2] in ("**", "__")
        m = PRD_BARE_TOKEN_RE.match(text, 2 if bold else 0)
        if m is None or (m.group(2) == "SC" and not scope):
            return None
        return m if listed or bold or PRD_DEF_TAIL_RE.match(text, m.end()) else None

    def unknown_label(label: str) -> None:  # a line in Scope that is no label: it closes the region (ESC-824, ESC-837)
        nonlocal unknown, unknown_level, unknown_said, bucket
        why = ("it holds an In word and a Later word: choose In or Later" if prd_ambiguous(label) else  # ESC-865
               "use In, Later or Out (Dentro, Después, Fuera); for groups inside a bucket use a ### subheading")
        prd["unnamed"].append(f'unknown bucket label "{label}": {why}')
        unknown, unknown_level, unknown_said, bucket = label, (bucket_level if bucket else level), True, None

    def unplaced(iid: str | None) -> None:  # a malformed or bare id under an unknown bucket label: not read (ESC-824);
        # a valid [SC-nnn] there is loose (ESC-932)
        if iid and PRD_ID_RE.match(iid):
            prd["skipped"].setdefault(iid, f'it is under the unknown bucket label "{unknown}": use In, Later or Out')

    def skipped(token: str, shape: str, number: int) -> None:  # ESC-821
        iid, form = prd_list_form(token)
        prd["unnamed"].append(f"{token} on line {number} is {shape}, which is not read — write it as a list item: "
                              f"{form}" + (f"; {NOTE_HINT}" if shape == "a table row" else ""))
        if PRD_ID_RE.match(iid):
            prd["skipped"].setdefault(iid, f"on line {number} it is {shape}: write it as a list item, {form}")

    def misplaced(token: str, number: int, what: str, hint: str) -> None:  # ESC-839, ESC-840
        iid = re.sub(r"[-_ ]", "-", token.upper(), count=1)
        prd["unnamed"].append(f"{token} on line {number} is {what} — {hint}")
        if PRD_ID_RE.match(iid):
            prd["skipped"].setdefault(iid, f"on line {number} it is {what}: {hint}")

    def journey_in_scope(token: str, number: int) -> None:  # ESC-840
        misplaced(token, number, f"inside the {bucket} region", "journeys go under Key journeys, outside Scope")

    def journey_shaped(text: str) -> bool:  # `Owner: see the day — open → list` (ESC-618, ESC-849)
        return "→" in text or "->" in text or bool(re.match(r"[^:]{1,60}:(?!\S)", text))

    def missing_columns(hrow: str) -> None:
        for key, shown, _ in PRD_METRIC_COLUMNS[1:]:
            if columns[key] is None:
                prd["unnamed"].append(f"metrics table '{one_line(hrow.strip(), 60)}' has no {shown} column — "
                                      "add it (Target, By, How it is measured)")

    head_row = ""
    raw_lines = strip_comments(text, keep_lines=True).splitlines()
    fenced, unclosed = prd_fences(raw_lines)  # ESC-871
    if unclosed is not None:
        prd["unnamed"].append(f"the code fence opened on line {unclosed + 1} never closes, so everything after it is "
                              "read as code — close it with a line of the same fence marks")
    lines = prd_setext(raw_lines, fenced)
    scoped = prd_scope_headings(lines, fenced)
    scope_lines = scoped - _dropped  # the one definition of the Scope section (ESC-1064)
    # For the release-plan rule the Scope sections are the Scope headings but the document title (ESC-1012), those that
    # open no bucket included (ESC-1081), unless they name a note or log word: a record of the scope (ESC-980)
    rival_lines = scoped - {prd_title(lines, fenced)} - {i for i in _dropped if PRD_LOG_RE.search(lines[i])}
    rival_at = 0  # the level of the open Scope section's heading for the release-plan rule, 0 outside one
    opened: list[int] = []  # the indexes of the lines that open a bucket: a Scope section must open one (ESC-1073)
    scope_at = 0  # the level of the open Scope section's heading, 0 outside one
    plan_lines = prd_plan_headings(lines, fenced, rival_lines)  # ESC-1080
    plan_at = 0  # the level of the open release-plan section's heading, 0 outside one
    for number, line in enumerate(lines, 1):
        line = line.rstrip()
        if number - 1 in fenced:  # a fenced code block: an example, not the PRD
            lazy = False
            close_journey()
            continue
        read_lines.append(line)
        after_blank, blank = blank, not line.strip()
        for ref in PRD_REF_RE.finditer(line):  # ESC-849
            got = refs.setdefault(ref.group(1), [(f"the note area '{note_name}'" if note is not None else
                                                  f"'{place}'" if place else "the PRD") + f" (line {number})", ""])
            if not got[1] and line[ref.start() - 1:ref.start()] == "[" and line[ref.end():ref.end() + 1] == "]" \
                    and line[ref.end() + 1:ref.end() + 2] not in ("(", "["):  # `[SC-004]`, never link text (ESC-870)
                got[1] = (f"the note area '{note_name}'" if note is not None else
                          f"'{place}'" if place else "the PRD") + f" (line {number})"
        for token, kind, digits in PRD_ANY_TOKEN_RE.findall(line):  # ESC-1052
            if PRD_ID_RE.match(token):
                prd["on"] = True  # a bracketed canonical id turns PRD-1 on (ESC-870)
            else:
                kind = kind.upper()
                short = digits.lstrip("0") or "0"  # never int(): 5000 digits raise (ESC-873)
                canonical = f"{kind}-{short.zfill(3)}" if len(short) <= 3 else f"{kind}-nnn"
                malformed(f"[{token}]", f"write it [{canonical}]: {kind}-nnn, upper case, a hyphen, three digits")
        # A table row: one with a leading pipe, or, in a table without outer pipes (its delimiter row seen right
        # after a line with a pipe), any line with a pipe until one without (ESC-657).
        piped, before = "|" in line, last
        table = piped and (table or ("|" in last and bool(DELIMITER.match(line))))
        last = line
        is_row = line.lstrip().startswith("|") or table
        row_header, header = is_row and not header, is_row  # a table's first row is its header
        if row_header:  # without outer pipes, the header is the line before the delimiter row
            head_row = before if DELIMITER.match(line) else line
            columns = prd_metric_columns(cells_of(head_row))
            metric_table = note is None and (  # a table in a note area cites ids (ESC-1057)
                section == "metrics" or (columns["metric"] is not None and columns["target"] is not None))
            if metric_table:
                missing_columns(head_row)
            elif (note is None and (bucket or scope_at or section == "journeys") and not DELIMITER.match(line)
                  and (sk := PRD_SKIPPED_ID_RE.match(cells_of(line)[0]))):  # a lone row starting with an id (ESC-821)
                skipped(sk.group(1), "a table row", number)
        if prd_depth(line):
            close_journey()
            lazy = False
            depth = prd_depth(line)
            title = line[depth:].strip()
            if scope_at and depth <= scope_at:  # a heading of the outer Scope heading's level or higher ends its section
                scope_at = 0
            if number - 1 in scope_lines and not scope_at:  # a Scope heading at any level (ESC-1059, ESC-1060); one
                scope_at = depth                              # nested in the Scope section restarts nothing (ESC-930)
            if rival_at and depth <= rival_at:  # likewise a Scope section for the release-plan rule (ESC-1012)
                rival_at = 0
            if number - 1 in rival_lines and not rival_at:
                rival_at = depth
            if plan_at and depth <= plan_at:  # likewise a release-plan section (ESC-1080)
                plan_at = 0
            if number - 1 in plan_lines and not plan_at:
                plan_at = depth
            if note is not None and depth <= note:
                note = None
            if steps is not None and depth <= steps[2]:
                close_steps()
            place = title
            if PRD_NOTE_RE.fullmatch(title) and number - 1 not in scope_lines:  # `### Notes`, `## Open questions`,
                note, note_name = depth, title  # `### Change log` (ESC-627, ESC-1048); `## Context and scope` is Scope
            named, item = prd_bucket(title), None
            found = ("scope" if number - 1 in scope_lines else  # a heading naming scope is Scope only by its rule
                     next((name for name, words in PRD_SECTION_RES[1:] if words.search(title)), None))
            if depth <= 2:
                area = number
                if not (section is not None and depth > level and found in (None, section)):
                    section, level = found, depth  # a level 1-2 heading at the section's level or higher ends it
            if named:  # `### Later`, `## Out of scope`: a bucket region bounded by its own level
                bucket, bucket_level, unknown, bucket_head = named, depth, None, True
                opened.append(number - 1)
            elif bucket and (depth <= bucket_level or (depth <= 2 and found not in (None, "scope"))):
                bucket = None
            if unknown and (depth <= unknown_level or depth <= 2):
                unknown = None
            took = bool(named)
            if not named and (bucket or scope_at) and prd_ambiguous(title):  # `### In (phase 2)` (ESC-865)
                unknown_label(title)
                unknown_level, took = depth, True
            if (hs := PRD_START_RE.match(title)) and PRD_LIKE_RE.match(hs.group(1)):  # ESC-689
                took = True
                if section == "journeys" and not bucket and re.fullmatch(r"JRN-\d{3}", hs.group(1)):
                    define_journey(hs.group(1), hs.group(2))  # `### [JRN-002] …` under Key journeys (ESC-842)
                    if journey is not None:  # the lines under it are its steps (ESC-1049)
                        steps, journey = [*journey, depth], None
                else:
                    hid = hs.group(1).strip()
                    headed.add(re.sub(r"[-_ ]", "-", hid.upper(), count=1))
                    prd["unnamed"].append(f"heading '{one_line(line.strip(), 60)}' — write [{hid}] as a list item, "
                                          f"`- [{hid}] …`, not a heading")
            if (not took and note is None and (bucket or scope_at or section in ("journeys", "metrics"))
                    and (tk := shaped(title, True, bool(bucket or scope_at)))):
                unread(tk.group(1), tk.group(2), number)
            continue
        if not line.strip():  # a journey list item stays open: an indented step after it is still its own (ESC-1049)
            lazy = False
            continue
        flat = line.replace(" ", "").replace("\t", "")
        if len(flat) >= 3 and flat[0] in "-*_" and not flat.strip(flat[0]) and not is_row:  # `* * *`, `---` (ESC-844)
            close_journey()
            item, lazy = None, False
            continue
        line_id, rest, taken = None, "", True  # taken: the line was read, as a definition, a reference or an error
        bullet = PRD_BULLET_RE.match(line)
        other = None if bullet else PRD_OTHER_BULLET_RE.match(line)
        body = bullet.group(1) if bullet else line.lstrip()
        indent = len(line[:len(line) - len(line.lstrip())].expandtabs(4))
        bare = body.replace("**", "").replace("__", "") if "**" in body or "__" in body else body  # ESC-836
        start = PRD_START_RE.match(bare)  # ids read with bold stripped: `**[JRN-002] …**`; italics stay references
        valid = start.group(1) if start and PRD_ID_RE.match(start.group(1)) else None
        idlike = bool(start and PRD_LIKE_RE.match(start.group(1)))
        nested = item is not None and indent > item  # inside the list item before: never a label (ESC-1067)
        bold_run = None if bullet or other or is_row or nested else PRD_BOLD_RE.match(body)
        alone = bold_run is not None and not idlike and not body[bold_run.end():].strip(" :")  # colon allowed
        # In Scope a bold run alone, or one on a line ending in a colon, is a label line (ESC-843); a bold lead-in
        # followed by prose (`**Out of hours:** the page shows closed.`) is a paragraph.
        lead = (bold_run is not None and not idlike and bool(bucket or scope_at)
                and (alone or body.endswith(":")))
        labelled = bool(bucket or scope_at) and not (bullet or other or is_row or nested or bold_run or idlike)
        emph = PRD_EMPH_RE.fullmatch(body) if labelled else None  # `*Later:*`, `_Notes:_`, `*For the owner:*`: a
        # label line (ESC-1054)
        emph = None if emph is None or PRD_ID_SEARCH_RE.search(emph.group(1)) else emph  # `_[SC-002] moved_`
        if emph:  # a label ends with a colon or is a bucket or note word alone; `*Prices include VAT.*` is prose (862)
            said_text = " ".join(emph.group(1).split())
            word = said_text.rstrip(":").rstrip()
            emph = emph if (said_text.endswith(":") or body.endswith(":") or PRD_NOTE_WORD_RE.fullmatch(word) or (
                prd_bucket(word) and not any(c in word for c in ",:—–") and " - " not in word)) else None
        colon = labelled and not emph and body.endswith(":") and not PRD_BARE_SC_RE.match(body)  # ESC-629, 837
        plain = colon and prd_bucket(body)  # `Later:` alone on its line
        if (labelled and not (emph or colon or lazy)
                and not any(c in body for c in ",:—–") and " - " not in body):
            plain = prd_bucket(body)  # `Later` alone: the whole line a bucket word (ESC-1054)
        if emph and (named := prd_bucket(" ".join(emph.group(1).split()).rstrip(":").rstrip())):
            plain, emph = named, None  # `*Later:*`: an emphasized label is a plain one
        if plain and not scope_at:  # Leo's cut-back decision (ESC-1064): outside the Scope section a plain label
            if note is not None:    # opens no bucket; in a note area it is a note (ESC-894), else it ends the bold
                plain = None        # label's region it stands in, so the ids under it are loose (fail-safe)
            else:
                close_journey()
                bucket, item, lazy = None, None, False
                continue
        if emph:
            close_journey()
            item, lazy, note = None, False, None
            label = " ".join(emph.group(1).split()).rstrip(":").rstrip()
            if PRD_NOTE_RE.fullmatch(label):
                note, note_name = 99, label
            else:
                unknown_label(label)
            continue
        if alone or plain or lead:
            note = None  # a bold line or a label ends a note area (a plain one only inside Scope, ESC-895)
        if plain:
            close_journey()
            bucket, bucket_level, unknown, item, lazy, bucket_head = plain, depth, None, None, False, False
            opened.append(number - 1)
            continue
        if note is not None and not is_row and not (alone or lead):  # a note area: notes, references (ESC-617, ESC-627)
            close_journey()
            item, lazy = None, False
            continue
        if colon:  # a plain line ending in a colon inside Scope: a note word, else an unknown bucket label (ESC-837)
            close_journey()
            item, lazy = None, False
            if PRD_NOTE_RE.fullmatch(body):
                note, note_name = 99, " ".join(body[:-1].split())
            else:
                unknown_label(" ".join(body[:-1].split()))
            continue
        if steps is not None and not is_row:  # a journey heading's or title line's steps (ESC-1049, ESC-1053)
            if not (valid and valid.startswith("JRN-")) and (steps[2] < 99 or bullet or indent or not after_blank):
                steps[1].extend(PRD_JOURNEY_NAME_RE.findall(line))
                item, lazy = None, False
                continue
            close_steps()
        if (item is not None and indent > item) or (
                lazy and not (bullet or other or is_row or idlike or PRD_BOLD_RE.match(body))):
            # part of the list item before it: a nested item (ESC-683) or its wrapped text (ESC-826)
            if valid and valid.startswith("SC-"):
                close_journey()
                if bucket:
                    line_id, rest = valid, start.group(2)
                    if group is not None:  # `- Client` with scope lines nested under it (ESC-844)
                        prd["unnamed"][group] += "; if it groups the lines below, use a ### subheading"
                        group = None
                else:  # under no bucket label, or one naming no bucket: loose (ESC-872, ESC-932)
                    loosen(valid)
            elif valid and valid.startswith("JRN-") and bucket:
                close_journey()
                journey_in_scope(valid, number)
            elif valid and valid.startswith("JRN-") and section == "journeys":
                close_journey()
                line_id, rest = valid, start.group(2)
            elif journey is not None and not is_row:  # a nested step of the journey (ESC-1049)
                walks(line)
            elif bullet or is_row:
                close_journey()
                taken = not (bullet and PRD_BARE_TOKEN_RE.match(bare))  # `  - SC-004 …` nested: not read (ESC-842)
            elif journey is not None:
                walks(line)
            lazy = not is_row
        else:
            close_journey()
            item, lazy, group = (indent if bullet else None), bool(bullet), None
            if is_row and not row_header and not DELIMITER.match(line):
                cell = cells_of(line)[0].strip("*_` ")  # `**MET-001**`, `_MET-001_`, `` `MET-001` `` (ESC-839)
                cell = cell[1:-1].strip("*_` ") if cell.startswith("[") and cell.endswith("]") else cell  # ESC-653
                if not metric_table and note is None and columns is not None and PRD_MET_CELL_RE.fullmatch(cell) and (
                        any(i is not None for i in columns.values()) or cell.upper() not in seen):  # ESC-822, ESC-652
                    metric_table = True
                    missing_columns(head_row)
                if metric_table:
                    if re.fullmatch(r"MET-\d{3}", cell):
                        line_id = cell
                    elif PRD_LIKE_RE.match(cell):
                        malformed(cell, "a metric's Id is MET-nnn, three digits")
                    else:
                        prd["unnamed"].append(f"metric row without an id: '{one_line(line.strip(), 60)}' — its Id is "
                                              "MET-nnn")
                elif (note is None and (bucket or scope_at or section == "journeys")
                      and (sk := PRD_SKIPPED_ID_RE.match(cell))):  # ESC-821; in a note area a reference (ESC-838)
                    skipped(sk.group(1), "a table row", number)
                # any other table row only cites ids: a change row, a risk (ESC-652, ESC-688)
            elif is_row:
                pass
            elif (other and (bucket or scope_at or section == "journeys")
                  and (sk := PRD_SKIPPED_ID_RE.match(other.group(2)))):
                skipped(sk.group(1), f"a line starting '{other.group(1)}'", number)  # ESC-821
            elif ((bucket or scope_at or section in ("journeys", "metrics")) and (cs := PRD_CODE_ID_RE.match(bare))
                  and (bullet or PRD_DEF_TAIL_RE.match(bare, cs.end()))):  # `` - `[SC-003]` … `` (ESC-867)
                shapes.append((cs.group(1), "misplaced", (cs.group(1), number, "in a code span",
                                                          f"write it without backticks: [{cs.group(1)}] …")))
            elif bullet and (mt := PRD_MET_ITEM_RE.match(bare)):  # ESC-839; a reference once defined (ESC-861)
                met_item(mt.group(1), number, "a list item")
            elif bucket and start and re.match(r"(?i)\s*jrn", start.group(1)):  # ESC-840
                journey_in_scope(start.group(1).strip(), number)
            elif valid and valid.startswith("SC-"):  # `**[SC-004]** …` too (ESC-658)
                if bucket:
                    line_id, rest = valid, start.group(2)
                else:  # under no bucket label, or one naming no bucket: loose (ESC-872, ESC-932)
                    loosen(valid)
            elif unknown and not bucket and (idlike or PRD_BARE_SC_RE.match(body)):
                token = start.group(1) if idlike else PRD_BARE_SC_RE.match(body).group(1)
                unplaced(re.sub(r"[-_ ]", "-", token.strip().upper(), count=1))  # one error, no reference (ESC-849)
            elif ((bucket or scope_at) and (bare := PRD_BARE_SC_RE.match(body))  # ESC-656; prose
                  and (bullet or body[:2] == "**" or PRD_DEF_TAIL_RE.match(body, bare.end()))):  # is a reference (854)
                token = bare.group(1)
                form = f"[{token.upper()}]" if re.fullmatch(r"(?i)sc-\d{3}", token) else "[SC-nnn], three digits"
                shapes.append((re.sub(r"[-_ ]", "-", token.upper(), count=1), "malformed", (f"{token}@{number}", (
                    "scope", f"scope line without an id on line {number}: '{one_line(line.strip(), 60)}' starts with "
                             f"{token} without brackets — write it {form} (PRD-1)"))))
            elif (bold := prd_bold_bucket(body))[1]:  # a bucket label, a list item's too (ESC-694)
                bucket, bucket_level, unknown, bucket_head = bold[1], depth, None, False
                opened.append(number - 1)
                item = None  # the items nested under a label item are the region's own lines
                after = body[PRD_BOLD_RE.match(body).end():]
                after = re.sub(r"^\s*(?:\([^()]*\))?\s*[:—–]?\s*", "", after, count=1)
                if sk := PRD_SKIPPED_ID_RE.match(after):  # `**In (MVP):** [SC-004] …` (ESC-619)
                    iid, form = prd_list_form(sk.group(1))
                    prd["unnamed"].append(f"{sk.group(1)} on line {number} is on the {bold[1]} label's line — put "
                                          f"each scope line on its own list item under the label: {form}")
                    if PRD_ID_RE.match(iid):
                        prd["skipped"].setdefault(iid, f"on line {number} it is on the {bold[1]} label's line: put "
                                                       f"each scope line on its own list item under the label, {form}")
            elif lead:  # `**Later** releases:`, `**Changes** since v1:`, `**For the owner:**` (ESC-837, ESC-843)
                label = " ".join((bold_run.group(1) or bold_run.group(2)).split()).rstrip(":").rstrip()
                if named := prd_bucket(label):
                    bucket, bucket_level, unknown, item, bucket_head = named, depth, None, None, False
                    opened.append(number - 1)
                elif PRD_NOTE_RE.fullmatch(label):
                    note, note_name = 99, label  # a note area, never an unknown bucket label (ESC-627)
                else:
                    unknown_label(label)  # no group lines (ESC-824, ESC-837)
            elif alone and PRD_NOTE_RE.fullmatch(label := " ".join((bold_run.group(1) or bold_run.group(2)).split())):
                note, note_name = 99, label.rstrip(":").rstrip()  # `**Changes:**` outside Scope (ESC-627)
            elif bold[0] and not bullet and not idlike:  # a bold lead-in with prose: a paragraph (ESC-623, ESC-680)
                taken = False
            elif bullet and bucket:  # every list item in a region is a scope line (ESC-617)
                if idlike:
                    malformed(f"[{start.group(1)}]", "a scope line starts with [SC-nnn], three digits")
                else:
                    group = len(prd["unnamed"])
                    prd["unnamed"].append(f"scope line without an id under {bucket}: "
                                          f"'{one_line(line.strip(), 60)}' — start it with [SC-nnn]; {NOTE_HINT}")
            elif valid and valid.startswith("JRN-"):
                # a plain line under journeys too (ESC-689); a list item anywhere that reads as a journey, `Who: what`
                # or steps with → (ESC-618); else a reference (ESC-849: `- [JRN-005] breaks if …` under Risks)
                # ESC-868: outside Scope a list item starting [JRN-nnn] defines its journey whatever the section
                if section == "journeys" or (bullet and (not scope_at or journey_shaped(start.group(2)))):
                    line_id, rest = valid, start.group(2)
            elif bullet and section == "journeys":
                if idlike:
                    malformed(f"[{start.group(1)}]", "a journey starts with [JRN-nnn], three digits")
                elif shaped(body, True, False):  # `- JRN-001: …`: the closing check names it (ESC-867)
                    taken = False
                else:
                    prd["unnamed"].append(f"journey without an id: '{one_line(line.strip(), 60)}' — start it with "
                                          "[JRN-nnn]")
            else:
                taken = False
        if (not taken and note is None and (bucket or scope_at or section in ("journeys", "metrics"))
                and (tk := shaped(body, bool(bullet), bool(bucket or scope_at)))):
            unread(tk.group(1), tk.group(2), number)  # the closing check (ESC-842, ESC-1051)
        if line_id is None:
            continue
        lazy = lazy or not is_row  # a defining line's wrapped text follows it
        if line_id.startswith("JRN-"):
            define_journey(line_id, rest)
            if not bullet and journey is not None:  # a title line: the list after it is its steps (ESC-1053)
                steps, journey = [*journey, 99], None
            continue
        sc = line_id.startswith("SC-")
        priority = re.match(r"\((must|should|could)\)", rest) if sc else None
        if sc and plan_at and not rival_at:  # a release plan's definition loses to one under a bucket or inside a
            # Scope section, with no defined twice (ESC-1080, ESC-1013); a Scope section nested in the plan is Scope's
            # (ESC-1001)
            if line_id in planned:
                plan_twice.add(line_id)
            elif line_id not in seen and line_id not in loose_rival:
                planned[line_id] = None
                seen.add(line_id)
                prd["scope"][line_id] = (bucket, priority and priority.group(1))
            continue
        if line_id in planned:  # this definition beats the release plan's (ESC-1080)
            unplan(line_id)
        # With a Scope section, a definition inside it wins; one outside it is a reference when Scope defines the id
        # too, with no defined twice (ESC-933) unless it sits under a bucket heading (ESC-935)
        inside = not scope_lines or bool(scope_at)
        if sc and not inside and bucket_head:
            headed_outside.add(line_id)
        if line_id in seen and line_id in outside and inside:  # Scope defines it after an outside definition
            outside.discard(line_id)
        elif line_id in seen:
            if line_id in outside:  # twice outside Scope: said at the end unless Scope defines it
                twice_outside.append(line_id)
            elif inside or not sc:
                prd["twice"].append(line_id)
            continue  # else Scope defined it before: this one is a reference
        seen.add(line_id)
        if sc and not inside:
            outside.add(line_id)
        if sc:
            prd["scope"][line_id] = (bucket, priority and priority.group(1))
        else:
            cells = cells_of(line)
            target, by, how = (cells[i] if i is not None and i < len(cells) else ""
                               for i in (columns["target"], columns["by"], columns["how"]))
            prd["metrics"][line_id] = (target, by, how)
    close_journey()
    close_steps()
    ends: dict[int, int] = {}  # each Scope heading → the line of the next heading of its level or higher
    pending: list[tuple[int, int]] = []  # Scope headings whose region is open, their levels rising (ESC-1083: linear)
    for i in range(len(lines)):
        if i in fenced or not (d := prd_depth(lines[i])):
            continue
        while pending and pending[-1][1] >= d:
            ends[pending.pop()[0]] = i
        if i in scope_lines:
            pending.append((i, d))
    empty, at = set(), 0  # Scope headings whose region opens no bucket: references, not a Scope section (ESC-1073)
    for i in sorted(scope_lines):
        while at < len(opened) and opened[at] <= i:
            at += 1
        if not (at < len(opened) and opened[at] < ends.get(i, len(lines))):
            empty.add(i)
    if empty:  # one more pass at most: without them, no other Scope heading's region loses a bucket
        return read_prd(_dropped | empty)
    for iid in loose_inside & outside:  # loose in Scope beats a definition outside it (ESC-934)
        outside.discard(iid)
        del prd["scope"][iid]
    prd["twice"].extend(iid for iid in twice_outside if iid in outside)  # Scope never defined it (ESC-933)
    prd["twice"].extend(iid for iid in sorted(headed_outside) if iid in prd["scope"] and iid not in outside
                        and iid not in prd["twice"])  # Scope defines it, and a bucket heading outside (ESC-935)
    prd["twice"].extend(iid for iid in sorted(plan_twice))  # twice in release plans, defined nowhere else (ESC-1080)
    for iid in loose_plan:  # loose in a release plan: loose when nothing else defines it (ESC-1080)
        loose.setdefault(iid)
    prd["on"] = prd["on"] or bool(prd["metrics"])  # or a MET-nnn row in a metrics table (ESC-870)
    for iid, how, args in shapes:  # an id defined elsewhere is a reference: no complaint, no advice (ESC-869)
        if iid in prd["scope"] or iid in loose or iid in prd["journeys"] or iid in prd["metrics"]:
            continue
        if how == "misplaced":
            misplaced(*args)
        else:
            prd["malformed"].setdefault(*args)
    for token, number, what in met_items:  # ESC-839, ESC-861: the table defines it, or it is a metric misplaced
        iid = re.sub(r"[-_ ]", "-", token.upper(), count=1)
        if iid not in prd["metrics"]:
            misplaced(token, number, what, "a metric is a row of the metrics table: "
                      f"| {iid if PRD_ID_RE.match(iid) else 'MET-nnn'} | metric | target | by | how |")
    for iid in loose:  # defined under no bucket label: never "doesn't define" (ESC-872)
        if iid not in prd["scope"]:
            prd["loose"].append(iid)
            prd["unnamed"].append(f"{iid} is under no bucket label (write it under **In (MVP):**, **Later:** or "
                                  "**Out (explicitly):**)")
    # ESC-849: an id named but defined nowhere; one with an error of its own already is left out
    said = {*loose, *prd["skipped"], *headed, *(n for names, _ in prd["journeys"].values() for n in names),
            *(re.sub(r"[-_ ]", "-", key.split("@")[0].strip("[]").strip().upper(), count=1) for key in prd["malformed"])}
    define = {"SC": "under its bucket (a list item `- [{}] (must) …` above any note area)",
              "JRN": "under Key journeys (a list item `- [{}] Who: what — step → step (SC-001)`)",
              "MET": "as a row of the metrics table (`| {} | metric | target | by | how |`)"}
    form = {"SC": "as `- [{}] …`", "JRN": "as `- [{}] …`", "MET": "as a row of the metrics table, `| {} | … |`"}
    for iid, (where, bracketed) in refs.items():
        if iid in said or iid in prd["scope"] or iid in prd["journeys"] or iid in prd["metrics"]:
            continue
        if bracketed:  # an error (ESC-849, ESC-870)
            prd["undefined"].append(f"{iid} is named in {bracketed} but defined nowhere: define it "
                                    f"{define[iid.split('-')[0]].format(iid)} or remove it")
        else:  # a bare token: a model number, a product code… a warning (ESC-870)
            prd["tokens"].append(f"{iid}, named in {where}, looks like an id but is defined nowhere: if it is one, "
                                 f"define it {form[iid.split('-')[0]].format(iid)}; if not, ignore this")
    prd["text"] = "\n".join(read_lines)
    return prd


def check_prd(stories: dict, done: set[str], valid: dict[str, str | None], gap: str | None,
              trunk_done: dict[str, dict], checked: set[str], cited_ids: set[str]) -> None:
    """PRD-1: docs/prd.md's ids are well formed, every open story serves ids the PRD defines in scope, and every In
    line and journey is served by a story (a metric: a warning). Off, with one warning, while the PRD has no bracketed
    id and no MET-nnn in a metrics table (ESC-870); silent with no PRD. A done story was planned before: what it serves
    is at most a warning (PLAN-001, S4), and while one has no serves an unserved In line or journey is a warning too: it
    may be that story's work (ESC-620). In a pull request a done story serves what the trunk's copy says too
    (`trunk_done`, HARN-029): stripping its serves there takes nothing away (ESC-651). Vague phrases are checked only
    once PRD-1 is on, on purpose: a PRD written before the ids never turns red. Each complaint goes through prd_say
    with its kind: only scope and id breaks are errors, how the PRD is written is a warning (PRD_ERROR_KINDS,
    ESC-866).
    JRN-1 (PLAN-002): a journey whose serving stories are all done (one at least, and one of them `checked`: not
    reconstructed) is cited by an active test title (`cited_ids`), also when no story file is left in the tree: a pull
    request deleting them all keeps the trunk's (ESC-642). An unknown done state leaves `done` empty: no JRN-1."""
    prd = read_prd()
    if prd is None:
        return
    scope, journeys, metrics = prd["scope"], prd["journeys"], prd["metrics"]
    if not prd["on"]:  # ESC-870
        warnings.append(f"rule PRD-1 is off: {PRD_PATH} has no ids ([SC-001], or MET-001 in the metrics table) yet; "
                        "run /keelokit:plan-backlog to re-plan, it adds the ids and each open story's serves "
                        "(CHANGELOG: Upgrading from 0.17.x)")
        return
    low = prd["text"].lower()
    for phrase in VAGUE:
        if phrase in low:
            prd_say("vague", f"{PRD_PATH}: vague phrase '{phrase}' — replace with a number, name or check")
    bad = [message for _, message in prd["malformed"].values()]
    for message in bad[:PRD_SHOWN]:
        prd_say("format", f"{PRD_PATH}: {message}")
    if len(bad) > PRD_SHOWN:
        prd_say("format", f"{PRD_PATH}: {len(bad) - PRD_SHOWN} more malformed ids (PRD-1)")
    for problem in prd["unnamed"]:
        prd_say("format", f"{PRD_PATH}: {problem} (PRD-1)")
    for problem in prd["undefined"]:  # ESC-849
        prd_say("undefined", f"{PRD_PATH}: {problem} (PRD-1)")
    for problem in prd["tokens"]:  # ESC-870
        prd_say("format", f"{PRD_PATH}: {problem} (PRD-1)")
    for iid in prd["twice"]:
        prd_say("format", f"{PRD_PATH}: {iid} is defined twice — an id is unique and never reused (PRD-1)")
    for iid, (bucket, priority) in scope.items():
        if bucket == "In" and priority is None:  # every definition has a bucket: read_prd places it (ESC-686)
            prd_say("format", f"{PRD_PATH}: In line {iid} needs (must), (should) or (could) right after the id (PRD-1)")
    for iid, (names, misnamed) in journeys.items():
        if not names and not misnamed:
            prd_say("format", f"{PRD_PATH}: journey {iid} names no in-scope line; end it with the ones it walks, "
                              "e.g. (SC-001, SC-002) (PRD-1)")
        for name in misnamed:  # ESC-653
            prd_say("format", f"{PRD_PATH}: journey {iid} names {name}, a malformed id: SC-nnn, three digits (PRD-1)")
        for sc in names:
            if sc in prd["loose"]:  # defined, under no bucket label (ESC-872)
                prd_say("format", f"{PRD_PATH}: journey {iid} names {sc}, which sits under no bucket label: put it "
                                  "under In, Later or Out (PRD-1)")
            elif sc not in scope:
                prd_say("undefined", f"{PRD_PATH}: journey {iid} names {sc}, which the PRD doesn't define (PRD-1)")
            elif scope[sc][0] in ("Later", "Out"):
                prd_say("format", f"{PRD_PATH}: journey {iid} names {sc}, a {scope[sc][0]} line: a journey walks In "
                                  "lines only (PRD-1)")
    for iid, (target, by, how) in metrics.items():
        target, by, how = ("" if PRD_BLANK_CELL_RE.fullmatch(cell) else cell for cell in (target, by, how))  # ESC-637
        missing = [what for what, ok in (("a number in Target", re.search(r"\d", target)),
                                         ("a date in By", re.search(r"\d", by)), ("how it is measured", how)) if not ok]
        if missing:
            prd_say("format", f"{PRD_PATH}: metric {iid} needs {', '.join(missing)} (PRD-1)")
    defined = {**{i: b for i, (b, _) in scope.items()}, **dict.fromkeys(prd["loose"]),  # loose: no bucket (ESC-872)
               **dict.fromkeys(journeys, "journey"),
               **dict.fromkeys(metrics, "metric")}

    def serves_of(meta: dict) -> list[str]:
        serves = meta.get("serves")
        return [i for i in serves if isinstance(i, str)] if isinstance(serves, list) else []

    planned = [sid for sid, meta in stories.items() if not upkeep_story(meta, valid)]  # upkeep stories serve nothing
    serving = {sid: serves_of(stories[sid]) for sid in planned}
    for sid, meta in trunk_done.items():  # in a pull request: the trunk's copy of a done story counts too
        if sid in serving or sid not in stories:
            serving[sid] = serving.get(sid, []) + serves_of(meta)
    for sid in planned:
        ids = serves_of(stories[sid])
        problems = [] if ids or sid in done else [
            'no serves: list the PRD ids it delivers, e.g. serves = ["SC-001", "JRN-001"]']
        for i in ids:
            if not PRD_ID_RE.match(i):
                problems.append(f"serves '{i}', which is no PRD id (SC-nnn, JRN-nnn or MET-nnn)")
            elif i not in defined:
                hint = prd["skipped"].get(i)  # written in a shape the reader doesn't define (ESC-821, ESC-824)
                problems.append(f"serves {i}, which {PRD_PATH} doesn't define" + (f" — {hint}" if hint else ""))
            elif defined[i] in ("Later", "Out"):
                problems.append(f"serves {i}, which {PRD_PATH} puts in {defined[i]}: no story builds what the PRD "
                                "leaves for later or out")
            elif defined[i] is None:  # defined under no bucket label (ESC-872)
                problems.append(f"serves {i}, which sits under no bucket label: put it under In, Later or Out")
        for problem in problems:
            if sid in done:  # planned before the line moved or the ids existed: visible, never red
                warnings.append(f"story {sid} is done but {problem} (PRD-1)")
            elif gap:  # it may be done: no red CI for lack of history
                warnings.append(f"story {sid}: {problem} (PRD-1; done state unknown, an error if it is not done)")
            else:
                prd_say("story", f"story {sid}: {problem} (PRD-1)")
    walkers: dict[str, list[str]] = {}  # journey → the stories that serve it
    for sid, ids in serving.items():
        for i in set(ids) & journeys.keys():
            walkers.setdefault(i, []).append(sid)
    for iid, sids in walkers.items():
        if (all(s in done or s in trunk_done for s in sids) and any(s in checked for s in sids)
                and iid not in cited_ids):
            errors.append(f"journey {iid}: every story that serves it is done ({', '.join(sorted(sids))}) but no active "
                          f"test title cites {iid}: the story that finished it adds the end-to-end test (JRN-1)")
    if not planned:  # nothing planned yet: nothing to cover the PRD with
        return
    served = {i for ids in serving.values() for i in ids}
    # A done story built before the ids has no serves and is never edited: what only it delivers reads as unserved.
    # While one exists (or any story without serves may be done), an unserved line is a warning (ESC-620).
    unsaid = [sid for sid, ids in serving.items() if not ids and (sid in done or sid in trunk_done or gap)]
    unserved = "maybe served" if unsaid else "unserved"  # "maybe served" is no error kind: a warning
    who = "stories that may be done" if gap else "done stories"
    may = (f"; {who} without serves ({', '.join(unsaid[:3])}{', …' if len(unsaid) > 3 else ''}) may serve it"
           if unsaid else "")
    for iid, (bucket, priority) in scope.items():
        if bucket == "In" and iid not in served:
            # an In line without a priority counts as a must (ESC-866)
            prd_say(unserved, f"{PRD_PATH}: {iid} ({priority or 'no priority'}) is served by no story — plan one, "
                              f"or move the line to Later{may} (PRD-1)")
    for iid in journeys:
        if iid not in served:
            prd_say(unserved, f"{PRD_PATH}: journey {iid} is served by no story{may} (PRD-1)")
    for iid in prd["loose"]:  # fail-safe: it may be an In line the reader missed (ESC-1064)
        if iid not in served:
            prd_say("loose" if not unsaid else unserved, f"{PRD_PATH}: {iid} sits under no bucket label and no story "
                                                         f"serves it: put it under In, Later or Out{may} (PRD-1)")
    for iid in metrics:
        if iid not in served:
            warnings.append(f"{PRD_PATH}: metric {iid} is served by no story — plan one that instruments it (an event, "
                            "a query or a report)")


def check_backlog(invariants: dict[str, str], areas: list[dict], targets: dict[str, str]) -> dict:
    stories = {}
    for path in sorted((ROOT / "backlog/stories").glob("*.md")):
        meta = read_story(path)
        if meta is None:
            continue
        sid = meta.get("id", "")
        rel = path.relative_to(ROOT)
        if not STORY_ID_RE.match(sid):
            errors.append(f"{rel}: id '{sid}' must look like AUTH-001")
        if not path.name.startswith(sid + "-"):
            errors.append(f"{rel}: file name must start with '{sid}-'")
        if "status" in meta:
            errors.append(f"{rel}: remove 'status' — status comes from git")
        if sid in stories:
            errors.append(f"{rel}: duplicate id {sid}")
        meta["_path"] = rel.as_posix()
        stories[sid] = meta
    trunk = trunk_stories()  # HARN-029: a pull request's view of the trunk's own story files
    records, gap = ledger_states() if stories or trunk else ({}, None)
    # The ledger decides which stories are upkeep stories (HARN-024, breaker: the label alone skips nothing)
    valid, refused = ledger_upkeep() if any("upkeep" in m for m in stories.values()) else ({}, {})
    if records is None:  # no trunk for the ledger, and no main: as before, nothing counts as done
        errors.append(NO_MAIN.format(what="count done stories from"))
        records = {}
    # States come from the ledger (its ids and files, whatever `[ledger]` configures). A story file is matched
    # to its record by path, else by id; one not on the trunk yet (a plan on a branch) has no record: not done,
    # and ready once every dependency is on the trunk by the ledger.
    by_path = {r["path"]: r for r in records.values() if isinstance(r.get("path"), str)}
    rec = {sid: by_path.get(m["_path"]) or records.get(sid) for sid, m in stories.items()}
    on_trunk = {i for i, r in records.items() if r["state"] in ON_TRUNK}
    done = {sid for sid, r in rec.items() if r and r["state"] in ON_TRUNK}
    reconstructed = sorted(i for i in on_trunk if records[i].get("reconstructed") is True)
    matched = {r["id"] for r in rec.values() if r}
    done_count, total = len(on_trunk), len(records) + sum(1 for r in rec.values() if not r)
    if gap:
        if os.environ.get("CI"):
            errors.append(f"done state unknown: {gap} (CI: checkout with `fetch-depth: 0`)")
        else:
            warnings.append(f"done state unknown: {gap}")
    for sid, meta in stories.items():
        for dep in meta.get("depends_on", []):
            if dep not in stories:
                errors.append(f"story {sid}: depends_on unknown story {dep}")
        dims = meta.get("dimensions")
        if not dims:
            errors.append(f"story {sid}: list its impact 'dimensions' ({', '.join(sorted(DIMENSIONS))})")
        elif unknown := set(dims) - DIMENSIONS:
            errors.append(f"story {sid}: unknown dimensions {', '.join(sorted(unknown))}")
        if "upkeep" in meta and (meta["upkeep"] not in UPKEEP or meta.get("risky") is not True):
            errors.append(f"story {sid}: upkeep is one of {', '.join(UPKEEP)}, on a story with risky = true "
                          "(`ledger.py upkeep` writes it; docs/ledger.md, \"Upkeep stories\")")
        elif "upkeep" in meta and not upkeep_story(meta, valid):
            warnings.append(f"story {sid}: not an upkeep story, so it is checked as any other "
                            f"({refused.get(sid) or 'the ledger does not hold its upkeep label valid'})")
        if not meta["_scenarios"] and not upkeep_story(meta, valid):
            errors.append(f"story {sid}: acceptance criteria need scenario ids, e.g. 'Scenario: [S1] …'")
        if sid not in done and not upkeep_story(meta, valid):  # STORY-1: done stories stay as they were built
            missing, hidden, scenarios = story_shape(meta["_body"], meta["_line"])  # what a reader sees
            problems = ([f"missing {', '.join(missing)}"] if missing else []) + (
                [f"the HTML comment at line {hidden} is never closed, so a reader sees nothing after it"] if hidden else [])
            if problems:  # it may be done: no red CI for lack of history
                (warnings if gap else errors).append(
                    f"story {sid}: {'; '.join(problems)} — an open story needs every section a builder needs "
                    "(STORY-1)" + (" (done state unknown: shallow clone)" if gap else ""))
            big = ([f"{scenarios} scenarios"] if scenarios > STORY_MAX_SCENARIOS else []) + (
                [f"{len(meta.get('touches', []))} touches"] if len(meta.get("touches", [])) > STORY_MAX_TOUCHES else [])
            if big:
                warnings.append(f"story {sid}: {' and '.join(big)} (more than {STORY_MAX_SCENARIOS} scenarios or "
                                f"{STORY_MAX_TOUCHES} touches) is likely more than one session — split it")
        invs = meta.get("invariants", [])
        if unknown := [i for i in invs if i not in invariants]:
            errors.append(f"story {sid}: invariants {', '.join(unknown)} are not defined in docs/context/domain.md")
        if "integrity" in (dims or []) and not invs:
            errors.append(f"story {sid}: declares 'integrity' — list the invariants it must keep (invariants = [\"INV-001\"])")
        if invs and "integrity" not in (dims or []):
            errors.append(f"story {sid}: lists invariants — declare the 'integrity' dimension too")
        nfrs = meta.get("nfrs", [])
        if unknown := [i for i in nfrs if i not in targets]:
            errors.append(f"story {sid}: nfrs {', '.join(unknown)} are not defined in {CONSTRAINTS_PATH}")
        if nfrs and "nfr" not in (dims or []):
            errors.append(f"story {sid}: lists nfrs — declare the 'nfr' dimension too")
        if (hit := areas_hit(meta.get("touches", []), areas)) and "integrity" not in (dims or []):
            if sid not in done and gap:  # it may be done: no red CI for lack of history
                warnings.append(f"story {sid}: touches critical area {', '.join(hit)} without 'integrity'; its done state is unknown "
                                "(shallow clone), declare 'integrity' and the invariants it must keep if it is not done")
            elif sid not in done:
                errors.append(f"story {sid}: touches critical area {', '.join(hit)} — declare 'integrity' and the invariants it must keep")
            else:  # LOG-304: shipped before (or despite) the area; visible, but not a retroactive red CI
                warnings.append(f"story {sid} is done but touches critical area {', '.join(hit)} without 'integrity': "
                                "add it with the invariants the code keeps, and their tests")
    kept = {i for m in stories.values() for i in m.get("invariants", [])}
    if stories:
        for iid in sorted(set(invariants) - kept):
            warnings.append(f"invariant {iid} ({invariants[iid]}) is kept by no story yet")
        listed = {i for m in stories.values() for i in m.get("nfrs", [])}
        for nid in sorted(i for i, check in targets.items() if check == "test" and i not in listed):
            warnings.append(f"quality target {nid} (check: test) is listed by no story yet — the stories that can "
                            "break it list it in nfrs (/keelokit:plan-backlog)")
    # Upkeep stories (HARN-024) all share wave 0 and their touches, and wait for a person, not a builder: two open at
    # once are no wave clash, and none is offered as the next story to build (breaker round 2)
    pending = [s for s in stories if s not in done and not upkeep_story(stories[s], valid)]
    clashes = warnings if gap else errors  # pending may include done stories: only a warning then
    maybe = " (done state unknown: shallow clone)" if gap else ""
    for a, b in wave_clashes(pending, stories, areas):
        clash = [f"{x}" for x in stories[a].get("touches", []) for y in stories[b].get("touches", []) if overlaps(x, y)]
        if clash:
            clashes.append(f"stories {a} and {b} share wave {stories[a].get('wave')} but both touch {', '.join(clash)} — move one to a later wave" + maybe)
        shared = set(areas_hit(stories[a].get("touches", []), areas)) & set(areas_hit(stories[b].get("touches", []), areas))
        if shared:
            clashes.append(f"stories {a} and {b} share wave {stories[a].get('wave')} and critical area {', '.join(sorted(shared))} — critical work goes one story at a time" + maybe)
    # Reconstructed stories (done by an approved correction row) predate TRACE-1 and INV-1: they skip both
    # and are listed apart (docs/ledger.md, decision 5).
    # Upkeep stories (HARN-024: a harness upgrade, an accepted correction) carry no product behaviour to test: they
    # skip both too, and are judged as risky changes by the ledger instead (a breaker round or a person's Decision).
    checked = {sid for sid in done if rec[sid].get("reconstructed") is not True
               and not upkeep_story(stories[sid], valid)}
    # HARN-029 (ESC-815): in a pull request, a story done on the trunk is judged with the trunk's scenarios and
    # invariants too, the pull request's on top: deleting, stripping or renaming its file, or dropping a scenario or an
    # invariant from it, takes nothing out of TRACE-1 and INV-1
    judged = {sid: (list(stories[sid]["_scenarios"]), list(stories[sid].get("invariants", [])),
                    list(stories[sid].get("nfrs", []))) for sid in checked}
    for sid, meta in trunk.items():
        r = by_path.get(meta["_path"]) or records.get(sid)
        if not r or r.get("state") not in ON_TRUNK or r.get("reconstructed") is True:
            continue
        if sid in stories and sid not in checked and sid in done:
            continue  # the tree's copy is an upkeep story the ledger holds valid
        scenarios, invs, nfrs = judged.get(sid, ([], [], []))
        judged[sid] = (scenarios + [s for s in meta["_scenarios"] if s not in scenarios],
                       invs + [i for i in meta.get("invariants", []) if isinstance(i, str) and i not in invs],
                       nfrs + [i for i in meta.get("nfrs", []) if isinstance(i, str) and i not in nfrs])
    checked = set(judged)
    corpus = cited_titles() if checked else ""
    # One pass over the titles, not one search per done story (NFR-1): every `<text>.S<n>` citation
    # (.S1 must not match .S10), keyed by the text's last characters at each length a done id has.
    lengths = {len(sid) for sid in checked}
    cited = {(corpus[max(0, m.start() - n):m.start()], m.group(1))
             for m in re.finditer(r"\.([Ss]\d+)\b", corpus) for n in lengths}
    proven: dict[str, bool] = {}  # one search per invariant, not per story
    # The NFR and JRN ids active titles cite, read once (QUAL-1, JRN-1): `\bNFR-001\b`, as the invariants are searched
    cited_ids = set(re.findall(r"\b((?:NFR|JRN)-\d+)\b", corpus))
    for sid in sorted(checked):
        untested = [f"{sid}.{s}" for s in judged[sid][0] if (sid, s) not in cited]
        if untested:
            errors.append(f"story {sid} is done but no active test title cites {', '.join(untested)} (TRACE-1)")
        for i in judged[sid][1]:
            if i not in proven:
                proven[i] = bool(re.search(rf"\b{re.escape(i)}\b", corpus))
        unproven = [i for i in judged[sid][1] if not proven[i]]
        if unproven:
            errors.append(f"story {sid} is done but no active test title cites invariant {', '.join(unproven)} (INV-1)")
        # QUAL-1 (PLAN-002): as INV-1, for the quality targets it lists whose check is a test (monitor, review: none)
        unproven = [i for i in judged[sid][2] if targets.get(i) == "test" and i not in cited_ids]
        if unproven:
            errors.append(f"story {sid} is done but no active test title cites quality target {', '.join(unproven)} "
                          "(QUAL-1)")
    waves = {sid: m.get("wave", 99) for sid, m in stories.items()}
    ready = [] if gap else [
        sid for sid, m in stories.items()
        if not upkeep_story(m, valid)
        and (rec[sid]["state"] == "ready" if rec[sid] else all(d in on_trunk for d in m.get("depends_on", [])))
    ]
    for i, r in ([] if gap else records.items()):  # ready on the trunk, its file not checked out here
        if r["state"] == "ready" and i not in matched:
            ready.append(i)
            waves[i] = r["wave"] if isinstance(r.get("wave"), int) and not isinstance(r.get("wave"), bool) else 99
    ready.sort(key=lambda s: (waves[s], s))
    # HARN-029: in a pull request, the trunk's copy of a done story says what it serves too (ESC-651)
    trunk_done = {sid: m for sid, m in trunk.items()
                  if (r := by_path.get(m["_path"]) or records.get(sid)) and r.get("state") in ON_TRUNK}
    check_prd(stories, done, valid, gap, trunk_done, checked, cited_ids)
    return {"total": total, "done": done, "done_count": done_count, "ready": ready, "stories": stories,
            "unknown": gap, "reconstructed": reconstructed}


# ── Process checks: CI budget, the verify map, formatting, migrations, flaky tests, the debt ledger ──
def workflow_jobs(text: str) -> dict[str, str]:
    """Job id → its text, for one workflow file."""
    jobs = re.search(r"(?ms)^jobs:[ \t]*(?:#[^\n]*)?\n(.*?)(?=^[^\s#]|\Z)", text)
    indent = jobs and re.search(r"(?m)^( +)[^\s#]", jobs.group(1))
    if not indent:
        return {}
    n = len(indent.group(1))
    return {m.group(1): m.group(2) for m in re.finditer(
        rf"(?ms)^ {{{n}}}([\w-]+):[ \t]*(?:#[^\n]*)?\n(.*?)(?=^ {{{n}}}[\w-]+:|\Z)", jobs.group(1))}


def job_timeout(body: str) -> int | None:
    m = re.search(r"(?m)^\s+timeout-minutes:\s*(\d+)\s*(?:#.*)?$", body)
    return int(m.group(1)) if m else None


def at_main(path: str) -> str | None:
    ref = main_ref()
    if not ref:
        return None
    res = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else None


def flag(rid: str, excepted: set[str], message: str) -> None:
    """An error, or a warning while an approved exception for the rule is active."""
    (warnings if rid in excepted else errors).append(f"{rid}: {message}" + (" (excepted)" if rid in excepted else ""))


def number(expr: str) -> int | None:
    parts = [p.replace("_", "").strip() for p in expr.split("*")]
    if not all(p.isdigit() for p in parts):
        return None
    out = 1
    for p in parts:
        out *= int(p)
    return out


def check_ci_budget(excepted: set[str]) -> dict[str, str]:
    """CI-1. Returns every CI job id (to the file it is in) for the verify map."""
    ids: dict[str, str] = {}
    for path in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
        text, name = read(path) or "", str(path.relative_to(ROOT))
        before = workflow_jobs(at_main(name) or "")
        gated = "pull_request" in text.split("\njobs:", 1)[0]  # the workflow that gates changes; a release workflow isn't one
        for job, body in workflow_jobs(text).items():
            if gated:
                ids[job] = name
            if re.search(r"(?m)^\s+uses:", body.split("steps:")[0]):
                continue  # a reusable workflow call has no timeout of its own
            now = job_timeout(body)
            if now is None:
                warnings.append(f"CI-1: job '{job}' in {name} has no timeout-minutes (GitHub's default is 360: a hung job runs for hours)")
            elif job in before and (was := job_timeout(before[job])) is not None and now > was:
                flag("CI-1", excepted, f"job '{job}' in {name} had its timeout raised ({was} → {now} min). Split the job by kind of test "
                                       "or shard it (docs/ci.md); a longer timeout only hides the next growth")
    return ids


def check_verify_map(ci_jobs: dict[str, str], excepted: set[str]) -> None:
    """CI-2: every CI job is in .keelokit/verify-map.toml, and every verify step it names exists."""
    path = ROOT / ".keelokit/verify-map.toml"
    data = (read_toml(path, ".keelokit/verify-map.toml") or {}) if path.exists() else None
    if data is None and present(".keelokit/verify-map.toml"):
        base, _ = base_toml(".keelokit/verify-map.toml")  # HARN-029: deleting it doesn't make CI-2 a warning
        data = {"jobs": (base or {}).get("jobs", {})}
    if ci_jobs and not (ROOT / "scripts/verify.sh").exists() and present("scripts/verify.sh"):
        flag("CI-2", excepted, "scripts/verify.sh is gone, so no CI job runs locally (the trunk has it: HARN-029)")
        return
    if not ci_jobs or not (ROOT / "scripts/verify.sh").exists():
        return
    if data is None:
        warnings.append("CI-2: no .keelokit/verify-map.toml — it says which verify step runs each CI job locally "
                        "(`copier update` brings the template's)")
        return
    jobs = data.get("jobs", {})
    verify = read(ROOT / "scripts/verify.sh") or ""
    # `step 'Title'`, or `step id 'Title'` (verify.sh names each step for --steps and the history)
    steps = {m.strip() for m in re.findall(r"step\s+(?:[\w-]+\s+)?['\"]([^'\"]+)['\"]", verify)}
    valid = {j for j, e in jobs.items() if isinstance(e, dict) and isinstance(e.get("step"), str) and isinstance(e.get("when"), str)}
    ci_only = set(data.get("ci_only", []))
    if in_pull_request():  # HARN-029: a job is CI-only when the trunk's verify-map says so too (unreadable: none is)
        base, _ = base_toml(".keelokit/verify-map.toml")
        ci_only &= set((base or {}).get("ci_only", []))
    for job in sorted(set(ci_jobs) - valid - ci_only):
        trunk = " (in a pull request, ci_only counts once the trunk's verify-map lists the job too: HARN-029)" \
            if job in data.get("ci_only", []) else ""
        flag("CI-2", excepted, f"CI job '{job}' is not in .keelokit/verify-map.toml: say which verify step runs it locally, "
                               "or list it under ci_only with the reason it can't run on a machine" + trunk)
    for job, entry in jobs.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("step"), str) or not isinstance(entry.get("when"), str):
            warnings.append(f".keelokit/verify-map.toml: jobs.{job} needs `step` (text) and `when` (text); it counts as unmapped")
            continue
        # whole words of a step's title, never an empty name or a few letters inside a word (ESC-810)
        name = entry["step"].strip()
        if not name or not any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", s) for s in steps):
            flag("CI-2", excepted, f"verify-map says CI job '{job}' runs locally as the verify step '{entry['step']}', "
                                   "but scripts/verify.sh has no such step")


def check_formatting(excepted: set[str]) -> None:
    """FMT-1: local and CI formatting agree only when line endings are pinned and `format:check` exists."""
    pkg = ROOT / "package.json"
    # HARN-029: in a pull request a .prettierrc the trunk has keeps FMT-1 on, deleted or not (ESC-806)
    # and a package.json the trunk has too (ESC-811)
    if not present("package.json") or not present(".prettierrc"):
        return
    # No .gitattributes pins nothing: that is the warning below, not a file that can't be read (an
    # adopted repo without one could never get a green doctor).
    gitattributes = ROOT / ".gitattributes"
    attrs = (read(gitattributes) or "") if gitattributes.exists() else ""
    if not re.search(r"(?m)^\*\s.*\beol=lf\b", attrs):
        warnings.append("FMT-1: no `* text=auto eol=lf` in .gitattributes — a checkout with other line endings makes the "
                        "formatter rewrite files locally and in CI differently (one commit reformatted 56 files)")
    if '"format:check"' not in ((read(pkg) if pkg.exists() else "") or ""):
        flag("FMT-1", excepted, "package.json has no `format:check` script, so nothing fails when `format` would leave a diff")


def check_migrations(excepted: set[str]) -> None:
    """MIG-1: a migration added on this branch sorts after the last one on main (else it applies out of order)."""
    ref = main_ref()
    if not ref:
        return
    for mdir in sorted(ROOT.glob("apps/*/prisma/migrations")) + sorted(ROOT.glob("*/migrations")) + sorted(ROOT.glob("db/migrations")):
        rel = str(mdir.relative_to(ROOT))
        on_main = {p.split("/")[len(rel.split("/"))] for p in git_literal("ls-tree", "-r", "--name-only", ref, "--", rel).split()
                   if p.count("/") > len(rel.split("/"))}
        mine = {p.name for p in mdir.iterdir() if p.is_dir()}
        if not on_main:
            continue
        last = max(on_main)
        late = sorted(m for m in mine - on_main if m < last)
        if late:
            flag("MIG-1", excepted, f"{rel}: new migration(s) {', '.join(late)} sort before '{last}', already on main — "
                                    "rename them (a later timestamp) after rebasing; never edit the applied ones")


def check_migration_waves(backlog: dict, done: set[str], excepted: set[str]) -> None:
    """MIG-1: stories that add migrations go one at a time — two in a wave would pick colliding timestamps and schemas."""
    waves: dict = {}
    for sid, meta in backlog["stories"].items():
        if sid not in done and any("migrations" in t for t in meta.get("touches", [])):
            waves.setdefault(meta.get("wave"), []).append(sid)
    for wave, sids in sorted(waves.items(), key=lambda kv: str(kv[0])):
        if len(sids) > 1 and backlog.get("unknown"):
            warnings.append(f"MIG-1: stories {', '.join(sorted(sids))} share wave {wave} and all add migrations (done state unknown: shallow clone)")
        elif len(sids) > 1:
            flag("MIG-1", excepted, f"stories {', '.join(sorted(sids))} share wave {wave} and all add migrations — "
                                    "move them to separate waves so they serialize")


KNOB = re.compile(r"\b(retries|testTimeout|hookTimeout|timeout|retry)\s*:\s*([\d_]+(?:\s*\*\s*[\d_]+)*)")


def check_flaky(excepted: set[str]) -> None:
    """FLAKY-1: a flaky test is a race. Retries and test timeouts that grew since main are the cure that hides it."""
    tracked = git("ls-files", "-co", "--exclude-standard", "--", "*playwright*.config.*", "*vitest*.config.*").split("\n")
    for path in sorted(ROOT / f for f in tracked if f and "node_modules" not in f):
        rel = str(path.relative_to(ROOT))
        before = at_main(rel)
        if before is None:
            continue
        old: dict[str, int] = {}
        for k, v in KNOB.findall(before):
            if (n := number(v)) is not None:
                old[k] = max(old.get(k, 0), n)
        for k, v in KNOB.findall(read(path) or ""):
            if (n := number(v)) is not None and k in old and n > old[k]:
                flag("FLAKY-1", excepted, f"{rel}: `{k}` raised from {old[k]} to {n}. An intermittent test is a race — find the "
                                          "cause and add its guard to docs/escapes.md; never lengthen or retry it")


DEBT_PATH = "docs/prelaunch-debt-ledger.md"
DEBT_ROW = re.compile(r"^\|\s*(D-[0-9]{3,})\s*\|")
OWNER_ROW = re.compile(r"^\|\s*(N-[0-9]{3,})\s*\|")
DEBT_ID = re.compile(r"^\|\s*([DN]-[0-9]{3,})\s*\|")
DEBT_BANNED = re.compile(r"known issue|known bug|pending known|pendiente conocido|\blater\b|\bTBD\b|\bluego\b|\bmás adelante\b|no action|won'?t fix", re.I)


def debt_rows() -> tuple[list[list[str]], list[list[str]]]:
    debt, owner = [], []
    for line in LINE_BREAK.split(read(ROOT / DEBT_PATH) or ""):  # as GitHub breaks lines (ESC-818)
        cells = cells_of(line)
        if DEBT_ROW.match(line):
            debt.append(cells)
        elif OWNER_ROW.match(line):
            owner.append(cells)
    return debt, owner


def check_debt() -> tuple[int, int]:
    """DEBT-1: every finding is fixed, or decided with a recommendation; none is a 'known issue'.
    Returns (open findings, items still waiting on the owner)."""
    if not present(DEBT_PATH):
        return 0, 0
    if not (ROOT / DEBT_PATH).exists():  # HARN-029: the trunk has the ledger, the pull request deletes it
        errors.append(f"{DEBT_PATH} is gone: the trunk has the pre-launch debt ledger (HARN-029)")
        return 0, 0
    debt, owner = debt_rows()
    text = read(ROOT / DEBT_PATH) or ""
    if in_pull_request():  # HARN-029: no row the trunk's ledger holds leaves it (ESC-814, ESC-816)
        kept_rows(DEBT_PATH, "ledger", DEBT_ID, whole=False)
    if not re.search(r"(?im)^#+\s*(needs the owner|necesita al due[ñn]o)", text):
        errors.append(f"{DEBT_PATH}: missing the section 'Needs the owner' (legal data, tokens, accounts: what only the owner can supply)")
    open_rows = 0
    for cells in debt:  # | id | found | finding | status | fix or decision + recommendation |
        if len(cells) < 5 or not all(cells[:5]):
            errors.append(f"{DEBT_PATH}: {cells[0]} needs id, date found, finding, status and fix-or-decision")
            continue
        status = cells[3].lower()
        if status not in ("open", "fixed", "decided"):
            errors.append(f"{DEBT_PATH}: {cells[0]} status must be open, fixed or decided (not '{cells[3]}')")
        if status == "open":
            open_rows += 1
        if status == "decided" and not re.search(r"recommend|recomend", cells[4], re.I):
            errors.append(f"{DEBT_PATH}: {cells[0]} is 'decided' without a recommendation (say what you advise and why)")
        if DEBT_BANNED.search(cells[2] + " " + cells[4]) and status != "open":
            errors.append(f"{DEBT_PATH}: {cells[0]} reads as a 'known issue / later'. Fix it, or decide it with a recommendation")
    waiting = 0
    for cells in owner:  # | id | what | why needed | status |
        if len(cells) < 4 or not all(cells[:4]):
            errors.append(f"{DEBT_PATH}: {cells[0]} needs id, what is needed, why and status")
        elif cells[3].lower() not in ("needed", "provided"):
            errors.append(f"{DEBT_PATH}: {cells[0]} status must be needed or provided")
        else:
            waiting += cells[3].lower() == "needed"
    return open_rows, waiting


def check_launch() -> int:
    """`doctor --launch`: the ledger as a go/no-go list."""
    if not (ROOT / DEBT_PATH).exists():
        print(f"No {DEBT_PATH}: copy it from the template before a launch.")
        return 1
    open_rows, waiting = check_debt()
    for e in errors:
        print(f"ERROR {e}")
    print(f"Pre-launch debt: {open_rows} open finding(s), {waiting} item(s) waiting on the owner.")
    return 1 if errors or open_rows or waiting else 0


_state: list[dict] = []


def state() -> dict:
    """.keelokit/state.toml, read once (its errors are reported once)."""
    if not _state:
        _state.append(read_toml(ROOT / ".keelokit/state.toml", ".keelokit/state.toml") or {})
    return _state[0]


def gate_state() -> dict:
    return state().get("gates", {})


def landing_policy() -> str:
    """`[landing] policy`: "direct" (absent = direct: each session lands on main) or "convoy" (Harbor lands
    batches of delivered branches). Any other value is an error and counts as direct."""
    policy = state().get("landing", {}).get("policy", "direct")
    if policy not in ("direct", "convoy"):
        errors.append(f'.keelokit/state.toml: [landing] policy is "direct" or "convoy" (found {repr(policy)[:60]})')
        return "direct"
    return policy


def check_shared_seals() -> None:
    """`[verify] shared_seals` (read by bin/verify_tools.py): "<remote>/<branch>:<path with {head}>"."""
    spec = state().get("verify", {}).get("shared_seals")
    m = re.fullmatch(r"[\w.-]+/([\w./-]+):([^\s:/]+/[^\s:]*\{head\}[^\s:]*)", spec) if isinstance(spec, str) else None
    # A folder for the seals (the pre-push hook skips only commits that hold nothing else), on a branch
    # that never carries code.
    if spec is not None and not (m and ".." not in spec and m[1] not in ("main", "master", "release")):
        errors.append('.keelokit/state.toml: [verify] shared_seals is "<remote>/<branch>:<folder>/<path with {head}>" '
                      'on a branch other than main, master or release, e.g. '
                      f'"origin/harbor/log:harbor/seals/{{head}}.toml" (found {repr(spec)[:60]})')


def check_wip_branches() -> None:
    """`[verify] wip_branches` (read by bin/verify_tools.py from origin/main): a branch-name prefix like "wip/"."""
    prefix = state().get("verify", {}).get("wip_branches")
    if prefix is not None and not (isinstance(prefix, str) and re.fullmatch(r"[a-z0-9][\w.-]*/", prefix)):
        errors.append('.keelokit/state.toml: [verify] wip_branches is a branch-name prefix ending in "/", e.g. "wip/" '
                      f'(found {repr(prefix)[:60]})')


def check_landing() -> None:
    """Convoy: the pre-push hook verifies every push, a session's branch included; the template's hook
    skips only a push of nothing but the [verify] shared_seals branch (Harbor's logbook, no code). A hook
    without that exception also verifies each logbook write, and a red HEAD makes the write fail: say
    so, and where the current hook comes from. A note, not a failure."""
    if landing_policy() != "convoy":
        return
    text, _ = read_file(ROOT / ".githooks/pre-push", lenient=True)
    if text is not None and "seal-branch-only" not in text:
        warnings.append("landing: policy is convoy, and .githooks/pre-push verifies every push, Harbor's logbook "
                        "writes included (a red HEAD fails them); /keelokit:harness-upgrade brings the hook that skips "
                        "a push of only the [verify] shared_seals branch")


def check_ux() -> None:
    """UX-3: a branch that changes the interface carries captures and a critique (bin/ux_gate.py)."""
    gate = own_tool("ux_gate.py")  # HARN-029: in a pull request, the copy next to this file, never the tree's
    if not gate.exists():
        return
    base = SWITCH_BASE[0]
    out = subprocess.run([*sibling("ux_gate.py"), *(["--base", base] if base else [])], cwd=ROOT, capture_output=True,
                         text=True)
    text = (out.stdout + out.stderr).strip()
    if out.returncode == 1:
        errors.append("UX-3: " + text)
    elif out.returncode == 2:
        warnings.append("UX-3: " + text)
    elif "n/a —" in text or "switched off" in text or "ui_paths" in text:
        warnings.append("UX-3: " + text)


def check_scope(sid: str) -> int:
    """Files this branch changed outside the story's `touches` (scope creep or a missing path)."""
    stories = {m.get("id"): m for p in sorted((ROOT / "backlog/stories").glob("*.md"))
               if p.name.startswith(f"{sid}-") and (m := read_story(p))}  # sid is never a glob
    if sid not in stories:
        for e in errors + warnings:  # a story file the doctor can't read or ignored says why
            print(e)
        print(f"No story {sid} in backlog/stories")
        return 1
    story = stories[sid]
    touches = story.get("touches", [])
    if (base := main_base()) is None:
        print(f"{sid}: " + NO_MAIN.format(what="compare this branch with"))
        return 2
    # --ignore-submodules=none: no committed .gitmodules hides a gitlink change (HARN-028)
    changed = git("diff", "--ignore-submodules=none", "--name-only", base, "HEAD").split()
    status = 0
    outside = [f for f in changed if not any(overlaps(f, t) or f.startswith(t.rstrip("/") + "/") for t in touches)
               and not f.startswith(("backlog/", "docs/"))]
    if outside:
        print(f"{sid} changed files outside its touches: " + ", ".join(outside))
        print("Add them to the story's touches (and re-check its wave) or move the change to its own story.")
        status = 1
    areas, _ = load_critical()
    hit = areas_hit(changed, areas)
    if hit and "integrity" not in story.get("dimensions", []):
        print(f"{sid} changed critical area {', '.join(hit)} but does not declare 'integrity': "
              "add it and the invariants it keeps, then run the full build (no --light).")
        status = 1
    # The builder makes the verifier's acceptance tests pass; it never edits them. Only a later
    # `test(<ID>): …` commit (the verifier fixing a test openly) may change them.
    log = git("log", "--reverse", "--format=%H%x09%s", f"{base}..HEAD").splitlines()
    marker = f"test({sid.lower()})"
    first = next((i for i, line in enumerate(log) if line.partition("\t")[2].lower().startswith(marker)), None)
    if first is not None:
        tests = set(git("show", "--ignore-submodules=none", "--name-only", "--format=", log[first].split("\t")[0]).split())
        for line in log[first + 1:]:
            sha, _, subject = line.partition("\t")
            if subject.lower().startswith(marker):
                continue
            if edited := tests & set(git("show", "--ignore-submodules=none", "--name-only", "--format=", sha).split()):
                print(f"{sid}: acceptance tests changed outside a 'test({sid}): …' commit — {sha[:9]} "
                      f"\"{subject}\" edits {', '.join(sorted(edited))}")
                status = 1
    if status == 0:
        print(f"{sid}: all {len(changed)} changed files are within its touches"
              + (f"; critical area {', '.join(hit)} declared" if hit else ""))
    return status


USAGE = """usage: doctor.py
       doctor.py --brief
       doctor.py --ci
       doctor.py --launch
       doctor.py --scope ID
       doctor.py --critical [--changed]"""


def main() -> int:
    args = sys.argv[1:]
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    mode = args[0] if args else ""
    # Only the command lines the docstring documents run: anything else (DX-8: `--scope` with no
    # id, an unknown mode, a stray argument) says how to call it instead of running something else.
    if mode == "--scope" and (len(args) != 2 or not args[1] or args[1].startswith("-")):
        print("usage: doctor.py --scope ID  (a story id, e.g. AUTH-001)", file=sys.stderr)
        return 2
    if mode != "--scope" and args not in ([], ["--brief"], ["--ci"], ["--launch"], ["--critical"], ["--critical", "--changed"]):
        print(f"doctor.py: unexpected arguments: {' '.join(args)}\n{USAGE}", file=sys.stderr)
        return 2
    if PLUGIN_MODE and (why := git_dir_problem()):  # ESC-280: run by the plugin's hooks, nothing that runs git
        print(f"Keelokit: {why}.")
        return 0
    if mode == "--scope":
        return check_scope(args[1])
    if mode == "--critical":
        areas, _ = load_critical()
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 1
        files = critical_files(areas)
        if "--changed" in args and (base := main_base()) is None:
            # Unknown base: every critical file counts as changed (fail safe, like `pnpm verify`).
            print(NO_MAIN.format(what="diff against") + "; taking every critical file", file=sys.stderr)
        elif "--changed" in args:
            changed = set(git("diff", "--ignore-submodules=none", "--name-only", base).split())
            changed |= set(git("ls-files", "--others", "--exclude-standard").split())
            files = [f for f in files if f in changed]
        print("\n".join(files))
        return 0
    SWITCH_BASE[0] = pull_request_base(mode == "--ci")
    if SWITCH_BASE[0] == STRICT:
        errors.append("pull request: no trunk commit to read the doctor's switches from (HEAD is no merge whose first "
                      "parent is on refs/remotes/origin/main), so each counts at its strictest (HARN-029)")
    rules = load_rules()
    profile = load_profile()
    excepted = check_exceptions(set(rules))
    check_guard_allow()
    if mode == "--launch":
        return check_launch()
    global LINT_RUNS
    LINT_RUNS = mode != "--brief" and not PLUGIN_MODE and own_copy()
    check_rules(rules, excepted, rule_profile(profile))
    check_corrections()
    ledger_line = check_ledger(rules, excepted)
    gaps, blocking = check_context()
    invariants = check_invariants()
    targets = check_quality_targets()
    areas, _ = load_critical()
    areas = with_trunk_areas(areas)
    escapes = check_escapes()
    backlog = check_backlog(invariants, areas, targets)
    check_verify_map(check_ci_budget(excepted), excepted)
    check_formatting(excepted)
    check_migrations(excepted)
    check_migration_waves(backlog, backlog["done"], excepted)
    check_flaky(excepted)
    debt_open, debt_waiting = check_debt()
    check_landing()
    check_shared_seals()
    check_wip_branches()
    check_ux()
    gates = gate_state()
    answers = ROOT / ".keelokit/answers.yml"
    layout = "harness" if answers.exists() and re.search(r"(?m)^mode: harness$", read(answers) or "") else "project"
    gate_names = GATES[layout]
    pending = next((g for g in gate_names if not gates.get(g)), None)

    if mode == "--brief":
        print("Keelokit:", f"gate pending → {pending}" if pending else "all gates approved")
        print(f"Context gaps: {gaps} ({blocking} blocking) · "
              + (f"Backlog: unknown, {backlog['unknown']}" if backlog["unknown"]
                 else f"Backlog: {backlog['done_count']}/{backlog['total']} done"))
        if backlog["ready"]:
            print("Next ready stories:", ", ".join(backlog["ready"][:3]))
        if profile is not None:
            print(f"Profile: {profile.get('kind', 'unknown')} · {len(not_applicable)} rules don't apply")
        for d in profile_drift:
            print(f"Profile drift: {drift_text(*d)}")
        if errors:
            print(f"Harness errors: {len(errors)} — run `{DOCTOR_CMD}`")
        return 0

    print("Keelokit doctor")
    print(f"  Gates: " + " → ".join(f"{g}{' ✓' if gates.get(g) else ''}" for g in gate_names))
    print(f"  Rules: {len(rules)} · Context gaps: {gaps} ({blocking} blocking)")
    if profile is not None:
        print(f"  Profile: {profile.get('kind', 'unknown')} · traits: {', '.join(sorted(profile['traits'])) or 'none'}"
              + (f" · not applicable: {', '.join(not_applicable)}" if not_applicable else ""))
    print(f"  Invariants: {len(invariants)} · Critical areas: {len(areas)} · Escapes logged: {escapes}")
    print((f"  Backlog: unknown, {backlog['unknown']}" if backlog["unknown"]
           else f"  Backlog: {backlog['done_count']}/{backlog['total']} done")
          + (f" · next: {', '.join(backlog['ready'][:3])}" if backlog["ready"] else ""))
    if backlog["reconstructed"]:
        print(f"  Reconstructed (approved corrections; TRACE-1 and INV-1 skip them): {', '.join(backlog['reconstructed'])}")
    if debt_open or debt_waiting:
        print(f"  Pre-launch debt: {debt_open} open · {debt_waiting} waiting on the owner (`doctor --launch`)")
    if ledger_line:
        print(f"  {ledger_line}")
    for w in warnings:
        print(f"  warn  {w}")
    for e in errors:
        print(f"  ERROR {e}")
    if not errors:
        print("  ✔ harness healthy")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
