"""PLAN-001: the PRD's lines have ids (SC, JRN, MET) and the doctor checks the link from the PRD to the stories (PRD-1).
Run: python3 -m unittest tests.test_doctor_prd -q"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCTOR = REPO / "template/.keelokit/bin/doctor.py"
LEDGER = DOCTOR.with_name("ledger.py")

CI = """\
name: CI
jobs:
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pnpm lint
"""

PRD_RULE = """\
[[rule]]
id = "PRD-1"
level = "MUST"
rule = "r"
why = "w"
enforced_by = ["script:.keelokit/bin/doctor.py", "ci:checks"]
when = "docs/prd.md"
"""

# A PRD in the format of skills/project-new/references/prd-template.md (PLAN-001, Context).
PRD = """\
# Shop — PRD

Status: approved · Owner: Ana

## Success metrics
| Id | Metric | Target | By | How it is measured |
|---|---|---|---|---|
| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |

## Key journeys
- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the reminder (SC-001, SC-002)

## Scope
**In (MVP):**
- [SC-001] (must) Book a slot — for the client
- [SC-002] (should) Reminder the day before — for the client
- [SC-003] (could) Cancel from the reminder — for the client

**Later:**
- [SC-010] Online payment — after the first 100 bookings

**Out (explicitly):**
- [SC-020] Several branches — one shop only
"""

PRD_ES = """\
# Peluquería — PRD

## Métricas de éxito
| Id | Métrica | Meta | Para | Cómo se mide |
|---|---|---|---|---|
| MET-001 | Turnos tomados en la app | 30 por semana | 2030-03-31 | un evento por turno, consulta semanal |

## Recorridos clave
- [JRN-001] Cliente: reservar desde el teléfono — abre el link → elige un turno → confirma (SC-001)

## Alcance
**Dentro (MVP):**
- [SC-001] (must) Reservar un turno — para el cliente
- [SC-002] (should) Recordatorio el día anterior — para el cliente

**Después:**
- [SC-010] Pago en línea — después de los primeros 100 turnos

**Más adelante:**
- [SC-011] Programa de puntos — cuando haya clientes que vuelven

**Fuera (explícitamente):**
- [SC-020] Varias sucursales — un solo local
"""

# The PRD as the template wrote it before PLAN-001: no ids.
PRD_OLD = """\
# Shop — PRD

## Success metrics
| Metric | Target | By | How it is measured |
|---|---|---|---|
| Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |

## Scope
**In (MVP):**
- Book a slot — for the client

**Out (explicitly):**
- Several branches — one shop only
"""

STORY = """\
+++
id = "{id}"
epic = "{epic}"
title = "t"
wave = 1
depends_on = []
touches = ["apps/api/{slug}/"]
dimensions = ["logic"]
{extra}+++
## Context
Why this story exists.

Does NOT do:
- Anything else.

## User story
As a user, I want x, so that y.

## Acceptance criteria
```gherkin
Scenario: [S1] works
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| x | unit | tests/test_x.py |

## Definition of done
verify green.
"""

# What each story of the healthy backlog serves: every In line, the journey and the metric are served.
SERVES = {
    "BOOK-001": '["SC-001", "JRN-001", "MET-001"]',
    "BOOK-002": '["SC-002"]',
    "BOOK-003": '["SC-003"]',
}

UPKEEP = ('+++\nid = "COR-001"\nepic = "COR"\ntitle = "t"\nwave = 0\ndepends_on = []\n'
          'touches = ["backlog/ledger-corrections.toml"]\ndimensions = ["logic"]\ninvariants = []\n'
          'risky = true\nupkeep = "ledger-correction"\n+++\nx\n\n## Breaker rounds\n')


def clean_env() -> dict:
    """No GIT_* from a hook that runs these tests (stable-tests rule 7)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def sh(cwd: Path, *cmd: str) -> str:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=clean_env()).stdout


def errors_in(out: str) -> list[str]:
    return [ln.strip()[len("ERROR "):] for ln in out.splitlines() if ln.strip().startswith("ERROR ")]


def warnings_in(out: str) -> list[str]:
    return [ln.strip()[len("warn "):].strip() for ln in out.splitlines() if ln.strip().startswith("warn ")]


class PrdDoctorBase(unittest.TestCase):
    """A tiny project as tests/test_doctor.py's DoctorTest builds it, plus docs/prd.md and stories that serve it."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.write(".keelokit/bin/doctor.py", DOCTOR.read_text())
        self.write(".keelokit/bin/ledger.py", LEDGER.read_text())
        self.write(".github/workflows/ci.yml", CI)
        self.write("eslint.config.mjs", "rules: { 'no-explicit-any': 'error', 'no-console': 'off' }")
        for f in ("product", "domain", "constraints", "environments"):
            self.write(f"docs/context/{f}.md", f"# {f}\n")
        self.write("docs/context/gaps.md",
                   "| Id | File | Missing | Owner | Question | Blocking |\n|---|---|---|---|---|---|\n")
        self.write(".keelokit/harness/rules.toml", PRD_RULE)
        sh(self.root, "git", "init", "-q", "-b", "main")
        sh(self.root, "git", "config", "user.email", "t@example.com")
        sh(self.root, "git", "config", "user.name", "T")

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def commit(self, message: str) -> None:
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", message, "--allow-empty")

    def doctor(self) -> str:
        return sh(self.root, "python3", ".keelokit/bin/doctor.py")

    def story(self, sid: str, serves: str | None, extra: str = "") -> None:
        """An open story; `serves` is the TOML value written as is, None for no serves at all."""
        line = "" if serves is None else f"serves = {serves}\n"
        epic, slug = sid.split("-")[0], sid.lower()
        self.write(f"backlog/stories/{sid}-x.md", STORY.format(id=sid, epic=epic, slug=slug, extra=line + extra))

    def backlog(self, **override: str | None) -> None:
        """The healthy backlog, a story's serves replaced by `override` (BOOK_002=None: no serves)."""
        serves = {**SERVES, **{k.replace("_", "-"): v for k, v in override.items()}}
        for sid, value in serves.items():
            self.story(sid, value)

    def prd(self, text: str = PRD, old: str | None = None, new: str | None = None) -> None:
        if old is not None:
            self.assertIn(old, text, "fixture: the line to change is in the PRD")
            text = text.replace(old, new, 1)
        self.write("docs/prd.md", text)

    def healthy(self, out: str) -> None:
        self.assertEqual(errors_in(out), [], out)
        self.assertIn("harness healthy", out)

    def error_naming(self, out: str, *words: str) -> str:
        """The ERROR line that names every word, or a failure that shows the output."""
        hit = [e for e in errors_in(out) if all(w in e for w in words)]
        self.assertTrue(hit, f"no ERROR naming {', '.join(words)} in:\n{out}")
        return hit[0]

    def no_error_naming(self, out: str, word: str) -> None:
        self.assertEqual([e for e in errors_in(out) if word in e], [], out)

    def no_complaint_naming(self, out: str, word: str) -> None:
        """Neither an ERROR nor a warning names the word: a false format complaint is wrong as a warning too."""
        self.assertEqual([m for m in errors_in(out) + warnings_in(out) if word in m], [], out)

    def warning_naming(self, out: str, *words: str) -> str:
        """The warn line that names every word, and no ERROR about docs/prd.md that names them all. Leo's decision of
        2026-12-05: a PRD-1 complaint about how the PRD is written is a warning; only an unserved In line, an open story
        serving a Later, Out or unknown-label line, and an undefined id are errors. A story's error may repeat the
        PRD's hint (ESC-821), so only the PRD's own lines are looked at for errors here."""
        hit = [w for w in warnings_in(out) if all(x in w for x in words)]
        self.assertTrue(hit, f"no warning naming {', '.join(words)} in:\n{out}")
        self.assertEqual([e for e in errors_in(out) if e.startswith("docs/prd.md") and all(x in e for x in words)],
                         [], out)
        return hit[0]

    def format_warning(self, out: str, *words: str) -> str:
        """warning_naming, and the doctor stays healthy: the format mistake is all that is wrong (INV-006)."""
        hit = self.warning_naming(out, *words)
        self.healthy(out)
        return hit

    def base(self, text: str = PRD) -> str:
        """The healthy project committed (stories open), and the doctor's output on it."""
        self.prd(text)
        self.backlog()
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()
        self.healthy(out)
        return out

    # ── S4: done stories and old PRDs never turn red ──

    def done(self, sid: str) -> None:
        self.write(f"apps/api/{sid.lower()}.test.ts", f"it('{sid}.S1 works', () => {{}})\n")  # TRACE-1
        self.commit(f"feat: {sid}\n\nStory: {sid}")

    # ── Round 14 (Leo's decision, 2026-12-05): only scope and id breaks fail ──

    def ci(self) -> subprocess.CompletedProcess:
        """`doctor --ci`, as CI runs it (INV-006: an error exits non-zero, warnings alone exit 0)."""
        return subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True,
                              text=True, env=clean_env())

    @staticmethod
    def filled_template() -> str:
        """skills/project-new's PRD template with every placeholder filled, as the round 10 to 13 guards fill it."""
        return ((REPO / "skills/project-new/references/prd-template.md").read_text()
                .replace("<Product>", "Shop")
                .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                         "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                         "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                .replace("<capability> — for <user>", "Book — for the client")
                .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                .replace("<capability> — why not now", "Branches — one shop")
                .replace("Remove <capability>", "Remove the chair booking"))

    # ── Round 16 findings (breaker round 15 on 71ef48d), reproduced ──

    SC3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
    SC4 = "- [SC-004] (must) Pick the hairdresser — for the client\n"

    # ── Round 17 finding (breaker round 16 on 82456eb), reproduced ──
    # ESC-894. The coordinator's decision: a plain label (no bold, no heading) opens a bucket region only under the
    # Scope section (a heading the scope section patterns match, Spanish forms too), or, when the PRD has no Scope
    # section at all, in a section that is neither journeys nor a note area. Under a journeys heading it opens no
    # region, and it never ends a note area. Bold labels keep their behaviour.

    R17_LABELS = ("Next:", "Later:", "Deferred:", "In scope:", "Después:")
    R17_SCOPE = ("## Scope\n**In (MVP):**\n- [SC-001] (must) Book a slot\n"
                 "- [SC-002] (should) Reminder the day before\n")

    def r17_project(self, text: str, **serves: str) -> str:
        """docs/prd.md is `text`, the open stories are `serves` (A_001='["SC-001"]'), committed; the doctor's output."""
        shutil.rmtree(self.root / "backlog", ignore_errors=True)
        self.prd(text)
        for sid, value in serves.items():
            self.story(sid.replace("_", "-"), value)
        self.commit("docs: plan\n\nNo-story: docs")
        return self.doctor()

    # ── Round 18 findings (breaker round 17 on 253cfae), reproduced ──
    # ESC-895 and ESC-896, both regressions from ESC-894 that pass on 82456eb. The coordinator's decisions: "a plain
    # label never ends a note area" holds only outside Scope; inside the Scope section a plain bucket label after a
    # note line opens its bucket again (ESC-895). The PRD has a Scope section only when a heading of level 2 or deeper
    # matches the scope section pattern and prd_bucket does not read it as a bucket heading: `## Out of scope`,
    # `## Later`, `## Fuera de alcance` and a level 1 title such as `# Shop — MVP scope` don't count (ESC-896).

    R18_NOTE_SHAPES = (
        ("Notes: then Later:", "## Scope\nIn:\n", "Notes:\n- Prices include VAT.\n", "Later:\n"),
        ("### Notes then Later:", "## Scope\nIn:\n", "### Notes\n- Prices include VAT.\n", "Later:\n"),
        ("Notas: then Después:", "## Alcance\nDentro:\n", "Notas:\n- Los precios incluyen IVA.\n", "Después:\n"),
    )

    @staticmethod
    def r18_note_prd(head: str, note: str, label: str) -> str:
        return (f"# Shop\n{head}- [SC-001] (must) Book\n- [SC-002] (must) Reminder\n{note}{label}"
                "- [SC-010] Payments\n")

    R18_JOURNEY = "## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"
    R18_NOT_SCOPE = (  # case, the lines before `## Features`, the lines after its Later line
        ("## Out of scope", "# Shop\n", "## Out of scope\n- [SC-020] Branches\n"),
        ("## Later", "# Shop\n", "## Later\n- [SC-020] Branches\n"),
        ("## Fuera de alcance", "# Shop\n", "## Fuera de alcance\n- [SC-020] Branches\n"),
        ("the title # Shop — MVP scope", "# Shop — MVP scope\n" + R18_JOURNEY, ""),
    )

    # ── Round 19 findings (breaker round 18 on fadc901), reproduced ──
    # ESC-1059 and ESC-1060. The coordinator's decision: one definition of the Scope section, shared by the pre-pass and
    # the main loop. A heading is a Scope heading when, at any level, it matches the scope section pattern, it does not
    # match the note-area pattern (PRD_NOTE_RE: Risks, Changes, Open questions), prd_bucket does not read it as a bucket
    # heading (`## Out of scope`, `### Not in scope`), a journeys heading is never one, and it is not the document
    # title: the first heading of the file when it is level 1 and another level 1 heading follows it, or when it is the
    # only level 1 heading. The Scope section runs from a Scope heading to the next heading of the same or a higher
    # level; within it plain labels open their bucket, even after a note line (ESC-895). The PRD has a Scope section
    # exactly when such a heading exists; otherwise the no-Scope rule of round 16 applies (ESC-872).

    R19_JOURNEYS = "## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"
    R19_FEATURES = ("## Features\nIn:\n- [SC-001] (must) Book\n- [SC-002] (must) Reminder\nLater:\n"
                    "- [SC-010] Payments\n")
    R19_NOT_SCOPE = (  # case, docs/prd.md
        ("## Risks and scope creep", f"# Shop\n{R19_JOURNEYS}{R19_FEATURES}## Risks and scope creep\n- payments\n"),
        ("## Changes to scope", f"# Shop\n{R19_JOURNEYS}{R19_FEATURES}## Changes to scope\n- payments\n"),
        ("## Open questions about scope",
         f"# Shop\n{R19_JOURNEYS}{R19_FEATURES}## Open questions about scope\n- payments\n"),
        ("### Scope of the journeys under journeys",
         "# Shop\n## Key journeys\n### Scope of the journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"
         f"{R19_FEATURES}## Risks\n- payments\n"),
        ("### Not in scope", f"# Shop\n{R19_JOURNEYS}{R19_FEATURES}### Not in scope\n- payments\n"),
    )

    R19_NESTED = (  # case, docs/prd.md
        ("### Scope under ## Requirements",
         f"# Shop\n{R19_JOURNEYS}## Requirements\n### Scope\nIn:\n- [SC-001] (must) Book\n"
         "- [SC-002] (must) Reminder\nLater:\n- [SC-010] Payments\n"),
        ("### Alcance under ## Producto",
         "# Tienda\n## Recorridos clave\n- [JRN-001] Cliente: reservar — abrir → elegir (SC-001)\n## Producto\n"
         "### Alcance\nDentro:\n- [SC-001] (must) Reservar\n- [SC-002] (must) Recordatorio\nDespués:\n"
         "- [SC-010] Pagos\n"),
    )

    # ── Round 20 findings (breaker round 19 on a7fabf1) and Leo's cut-back decision, reproduced ──
    # ESC-1064 to ESC-1067. Leo's decision of 2026-12-05 cuts the plain-label rules of rounds 15-18 back and makes the
    # result fail-safe. A plain label (no bold, no heading: `In:`, `Later:`, `In (MVP):`, `Not in scope:`, Spanish forms)
    # opens a bucket only inside the Scope section: a heading, at any level, that names scope or alcance and that
    # prd_bucket does not read as a bucket heading; scope wins over note and journeys words (`## Context and scope`,
    # `## Scope and user flows`); the section runs to the next heading of the same or a higher level, and note areas and
    # bucket headings nested in it work as before. Outside it only bold labels and bucket headings open buckets: the
    # no-Scope rule of round 16 and the title heuristic of rounds 17-18 are dropped. An indented line inside a list item
    # is never a label. A bracketed [SC-nnn] under no bucket (loose) that no story serves is an ERROR; a story serving
    # a loose id keeps its own error, and that id gets no other.

    LOOSE = "{} sits under no bucket label and no story serves it: put it under In, Later or Out"

    def assert_loose(self, out: str, served=(), unserved=()) -> None:
        """Leo's cut-back decision (ESC-1064): the errors are exactly one "serves X, which sits under no bucket label"
        per (story, id) in `served` and one loose-id error per id in `unserved`; nothing is "doesn't define"."""
        want = [(f"story {sid}", f"serves {iid}, which sits under no bucket label") for sid, iid in served]
        want += [(self.LOOSE.format(iid),) for iid in unserved]
        for words in want:
            self.error_naming(out, *words)
        self.assertEqual(len(errors_in(out)), len(want), out)
        self.assertNotIn("doesn't define", out)
        self.assertNotIn("defined nowhere", out)

    R20_JOURNEYS = "## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n"

    @staticmethod
    def r20_scope(heading: str, second: str = "should", spanish: bool = False) -> str:
        """`heading` over plain `In (MVP):` with SC-001 (must) and SC-002 (`second`), then `Later:` with SC-010."""
        into, later = ("Dentro (MVP):", "Después:") if spanish else ("In (MVP):", "Later:")
        return (f"{heading}\n{into}\n- [SC-001] (must) Book\n- [SC-002] ({second}) Reminder\n{later}\n"
                "- [SC-010] Pay\n")

    R20_PREAMBLES = (("YAML front matter", "---\nstatus: approved\n---\n"), ("a tag line", "#prd #approved\n"),
                     ("guard: no preamble", ""))

    # ── Round 21 findings (breaker round 20 on 9332d38), reproduced ──
    # ESC-930 to ESC-933, within Leo's cut-back and fail-safe decision of round 19. The Scope section is the region of
    # the OUTERMOST Scope heading: a Scope heading nested in it neither ends nor restarts it, and the section ends only
    # at a heading of the same or a higher level. A level 1 Scope heading is a title, not the Scope section, only when
    # its own region holds another Scope heading. Inside a bucket region a line that closes the region without naming
    # a bucket (a plain colon line, a bold group line, a prose line ending in a colon) leaves the ids under it loose.
    # With a Scope section, a definition inside it wins over one outside it, which is a reference.

    R21_NESTED = ("# Shop\n## Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n## Scope\n"
                  "### Scope overview\nOne shop.\n### Client\nIn:\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n"
                  "Later:\n- [SC-010] Pay\n")

    R21_LEVEL_1 = ("# Key journeys\n- [JRN-001] Client: book — open → pick (SC-001)\n# Scope\nIn:\n- [SC-001] (must) Book\n"
                   "- [SC-002] (must) Remind\nLater:\n- [SC-010] Pay\n# Risks\n## Scope creep\n- owners ask for more\n")

    R21_UNKNOWN = ("For the owner:", "**For the owner:**", "The owner also needs:")

    R21_SCOPE = ("## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n- [SC-002] (must) Reminder\n\n**Later:**\n"
                 "- [SC-010] Online payment\n\n**Out (explicitly):**\n- [SC-020] Several branches\n")

    # ── Round 22 findings (breaker round 21 on 29b0044), reproduced ──
    # ESC-934 to ESC-936, within Leo's fail-safe decision of round 19. Any occurrence of an id inside the Scope section,
    # under a bucket or loose under a line naming no bucket, beats every occurrence outside it: an id loose in Scope
    # stays loose, and outside mentions are references. An outside occurrence under a bucket HEADING (`## Out of scope`,
    # `## Later`, `### Not in scope`) still gives the "defined twice" warning, as at 9332d38, though the Scope definition
    # wins for the verdict; one under a bold or plain label outside Scope, or under no bucket, gives none (ESC-933). A
    # lazy continuation line (unindented, right after a list item's text, no blank line between) that names no bucket
    # never closes a bucket region.

    R22_LOOSE = ("## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n\n**For the owner:**\n- [SC-003] (must) See the day\n"
                 "\n**Later:**\n- [SC-010] Pay\n")

    R22_SCOPE = "## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n- [SC-005] (must) Several branches\n"

    R22_LAZY = ("**In (MVP):**\n- [SC-001] (must) The form fills in\nthe fields below:\n  - name\n"
                "- [SC-002] (must) Remind\n")

    # ── Round 23 findings (breaker round 22 on e39dcf8), reproduced ──
    # ESC-1072 and ESC-1073, both regressions from round 22's fixes. The coordinator's decisions: REVERT ESC-936, so a
    # lazy continuation line that is a colon line naming no bucket closes the bucket region again, as at 29b0044 (a
    # hard-wrapped item line ending in a colon closes the bucket like a label: keep a blank line or indent it). NARROW
    # ESC-934: "an occurrence inside the Scope section beats every occurrence outside it" applies only to a Scope
    # section that opens at least one bucket, through a bucket label or a bucket heading inside it. A Scope-named
    # heading whose region opens no bucket (`## Scope changes`, `## Changes to scope`, `## Scope decisions`, `## Open
    # questions about scope`, `## Risks and scope creep`) is no Scope section for that rule or for loose ids: the ids
    # under it are references.

    R23_JOURNEYS = "# Shop\n## Key journeys\n- [JRN-001] C: a → b (SC-001)\n"

    def prd_buckets(self) -> dict:
        """read_prd()["scope"] of the project's docs/prd.md, as {id: bucket}, from the project's own doctor copy."""
        code = ("import importlib.util, json, sys; sys.argv = ['doctor.py']; "
                "spec = importlib.util.spec_from_file_location('doctor_r23', '.keelokit/bin/doctor.py'); "
                "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
                "print(json.dumps({k: v[0] for k, v in m.read_prd()['scope'].items()}))")
        out = subprocess.run(["python3", "-c", code], cwd=self.root, capture_output=True, text=True, env=clean_env())
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    R23_NO_BUCKET = ("## Scope changes", "## Changes to scope", "## Scope decisions", "## Open questions about scope",
                     "## Risks and scope creep")

    # ESC-1080 and ESC-1081, Leo's decision of 2026-12-05 (ESC-1080, covering ESC-1081): an id defined in a release-plan
    # section loses to any other definition of it, and that pair gives no "defined twice" warning. A release-plan
    # section is a heading naming a release plan: Milestones, Roadmap, Timeline, Phases, Releases, Release plan, and in
    # Spanish Hitos, Hoja de ruta, Cronograma, Fases, Lanzamientos. An id defined only in a release-plan section keeps
    # today's verdict. ESC-1082 is recorded under "Does NOT do". ESC-1083: the empty-Scope check scans forward.

    R24_PLANS = ("## Milestones", "## Roadmap", "## Timeline", "## Phases", "## Releases", "## Release plan",
                 "## Hitos", "## Hoja de ruta", "## Cronograma", "## Fases", "## Lanzamientos")
    R24_FEATURES = ("## Features\n**In (MVP):**\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n**Later:**\n"
                    "- [SC-010] Pay\n")
    R24_HEADED = "## In scope\n- [SC-001] (must) Book\n- [SC-002] (must) Remind\n## Later\n- [SC-010] Pay\n"
    R24_PROSE = "## Scope\nWhat the first version holds, by bucket below.\n"

    @staticmethod
    def r24_plan(heading: str = "## Milestones") -> str:
        return f"{heading}\n**Next:**\n- [SC-002] reminders, in week two\n"

    def r24_shapes(self) -> tuple:
        """ESC-1080's PRDs, (what, text): SC-002 (must) under a bucket outside a Scope section, and in a release plan."""
        plan = self.r24_plan()
        return (("bold labels in ## Features, the plan before", self.R23_JOURNEYS + plan + self.R24_FEATURES),
                ("bold labels in ## Features, the plan after", self.R23_JOURNEYS + self.R24_FEATURES + plan),
                ("bucket headings after a prose ## Scope, the plan before Scope",
                 self.R23_JOURNEYS + plan + self.R24_PROSE + self.R24_HEADED),
                ("bucket headings after a prose ## Scope, the plan between them",
                 self.R23_JOURNEYS + self.R24_PROSE + plan + self.R24_HEADED))

    # ── Round 25 findings (breaker round 24 on 6d2cd1f), reproduced ──
    # ESC-1001, a regression from 64de52f, and Leo's decision of 2026-12-05 to narrow the release-plan rule: only a
    # top-level section outside every Scope section is a release plan. A heading inside a Scope section, at any depth,
    # is never one (`### Timeline` grouping In lines), and a Scope section nested under a release-plan heading stays
    # Scope: its lines are Scope's, and Scope wins as before. A top-level section is a heading at the PRD's section
    # level: level 2 normally, level 1 in an all-level-1 PRD where the level-1 heading is not a title. ESC-1002 (an
    # all-level-1 `# Roadmap` with `## Phase` subsections read as a title) is recorded under "Does NOT do".

    R25_WORDS = tuple(heading[len("## "):] for heading in R24_PLANS)
    R25_ROADMAP = "## Roadmap\n**Phase 2:**\n- [SC-004] Like a post\n"

    @staticmethod
    def r25_scope(group: str) -> str:
        return (f"## Scope\n**In (MVP):**\n### Profile\n- [SC-001] (must) Edit the profile\n### {group}\n"
                "- [SC-003] (must) See the posts of the people I follow\n- [SC-004] (should) Like a post\n")

    def r25_same_as_feed(self, shape, **serves: str) -> str:
        """The doctor's output for `shape(word)` for each plan word, checked to give the very ERROR lines of
        `shape("Feed")`; the Feed output is returned for the caller's own checks of the verdict."""
        feed = self.r17_project(shape("Feed"), **serves)
        for word in self.R25_WORDS:
            with self.subTest(f"### {word}: the same errors as ### Feed"):
                out = self.r17_project(shape(word), **serves)
                self.assertEqual(errors_in(out), errors_in(feed), f"### {word}:\n{out}\n### Feed:\n{feed}")
        return feed

    # ── Round 26 findings (breaker round 25 on 1d108c2), reproduced ──
    # ESC-1012 and ESC-1013, Leo's decision of 2026-12-05. ESC-1012: for the release-plan rule, a level-1 document title is
    # never the Scope section, even when it names scope (`# Project scope: …`, `# Documento de alcance — …`); only a
    # real Scope heading below the title makes a region "inside Scope". The title's other roles stay as they are.
    # ESC-1013: the release-plan rule is narrowed: a release-plan definition loses only to a definition inside a Scope
    # section or under a bucket label or bucket heading. An id merely cited at the start of a list item in another
    # section (Dependencies, Acceptance criteria, Analytics…) does not beat the plan line: the plan line's bucket stands.
    # ESC-1081 (a loose line inside a Scope section that opens no bucket beats the plan) stays as it is.

    R26_JOURNEYS = "## Key journeys\n- [JRN-001] C: a → b (SC-001)\n"
    R26_TITLED = (  # (what, the title naming scope, the same title without scope, the body after the journeys)
        ("bucket headings after ## Timeline", "Project scope: Shop booking", "Shop booking",
         "## Timeline\n**Next (Q2):**\n- [SC-002] Reminder\n## In scope\n- [SC-001] (must) Book\n"
         "- [SC-002] (should) Reminder\n## Out of scope\n- [SC-020] Branches\n"),
        ("bold labels in ## Features after ## Roadmap", "Project scope: Shop booking", "Shop booking",
         "## Roadmap\n**Next:**\n- [SC-002] Reminder\n## Features\n**In (MVP):**\n- [SC-001] (must) Book\n"
         "- [SC-002] (should) Reminder\n**Out (explicitly):**\n- [SC-020] Branches\n"),
        ("Spanish, bold labels in ## Funcionalidades after ## Hoja de ruta", "Documento de alcance — Reservas",
         "Reservas",
         "## Hoja de ruta\n**Próximamente:**\n- [SC-002] Recordatorio\n## Funcionalidades\n**Dentro (MVP):**\n"
         "- [SC-001] (must) Reservar\n- [SC-002] (should) Recordatorio\n**Fuera:**\n- [SC-020] Sucursales\n"))

    R26_SCOPE = "## Scope\n**In (MVP):**\n- [SC-001] (must) Book\n**Out (explicitly):**\n- [SC-020] Branches\n"
    R26_FEATURES = "## Features\n**In (MVP):**\n- [SC-001] (must) Book\n**Out (explicitly):**\n- [SC-020] Branches\n"
    R26_ROADMAP = "## Roadmap\n**Later:**\n- [SC-010] Online payment\n"
    R26_DEPENDENCIES = "## Dependencies\n- [SC-010] needs a Stripe account\n"
    R26_CRITERIA = "## Acceptance criteria\n- [SC-010] a payment is confirmed in under 5 s\n"

    def r26_cited(self) -> tuple:
        """ESC-1013's PRDs, (what, text): SC-010 defined only under `**Later:**` in `## Roadmap`, and cited at the start
        of a list item in another section."""
        head = self.R23_JOURNEYS
        return (("## Scope, ## Roadmap, then ## Dependencies",
                 head + self.R26_SCOPE + self.R26_ROADMAP + self.R26_DEPENDENCIES),
                ("## Scope, ## Dependencies, then ## Roadmap",
                 head + self.R26_SCOPE + self.R26_DEPENDENCIES + self.R26_ROADMAP),
                ("## Scope, ## Roadmap, then ## Acceptance criteria",
                 head + self.R26_SCOPE + self.R26_ROADMAP + self.R26_CRITERIA),
                ("no Scope section: ## Features, ## Roadmap, then ## Dependencies",
                 head + self.R26_FEATURES + self.R26_ROADMAP + self.R26_DEPENDENCIES))

    # ── Round 27 findings (breaker round 26 on 75c8c85), reproduced ──
    # ESC-1018, ESC-980 and ESC-981, Leo's decision of 2026-12-05: fix all three, then a Decision. ESC-1018: prd_title
    # skips YAML front matter (a leading `---` … `---` block, whose closing `---` is no setext underline) and tag-only
    # lines (`#prd #draft`) before it finds the title, so `# Project scope: …` after them is still the title, never the
    # Scope section for the release-plan rule. ESC-980: a Scope-named heading that opens no bucket and that ESC-1073
    # reads as references (Scope changes, decisions, history, log) holds no "loose lines inside a Scope section": its
    # list items do not beat a plan line. ESC-1081 holds for a real `## Scope` with loose lines. ESC-981: a line starting
    # with `#` is an ATX heading only with a space or a tab after the run of `#`, as CommonMark says.

    R27_PREAMBLES = (("YAML front matter", "---\ntitle: Shop\n---\n"), ("a tag line", "#prd #draft\n"),
                     ("front matter and a tag line", "---\ntitle: Shop\n---\n#prd #draft\n"))

    R27_LOGS = ("## Scope changes", "## Scope decisions", "## Scope history", "## Scope log")

    R27_HASH_LINES = ("#14 tracks the copy.", "#2 priority, after booking:")


class PrdDoctorTest(PrdDoctorBase):
    """PRD-1's tests up to breaker round 10; rounds 11 on are in tests/test_doctor_prd_more.py (HARN-042)."""

    # ── S1: the PRD's ids are well formed ──
    # Leo's decision of 2026-12-05: a complaint about how the PRD is written is a warning (warning_naming,
    # format_warning). The tests below and the round tests keep their names and messages; where one said "an
    # error" for a format complaint, it now expects a warning that leaves the doctor healthy.

    def test_PLAN_001_S1_an_id_defined_twice_is_an_error(self):
        self.base()
        lines = {
            "SC-002": "- [SC-002] (should) Reminder the day before — for the client\n",
            "JRN-001": "- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → "
                       "get the reminder (SC-001, SC-002)\n",
            "MET-001": "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, "
                       "weekly query |\n",
        }
        for iid, line in lines.items():
            with self.subTest(iid):
                self.prd(old=line, new=line + line.replace("Reminder", "Reminder again")
                         .replace("Client:", "Owner:").replace("Bookings", "Bookings again"))
                self.format_warning(self.doctor(), iid)

    def test_PLAN_001_S1_an_in_line_needs_must_should_or_could(self):
        self.base()
        for case, new in (("no priority", "- [SC-002] Reminder the day before"),
                          ("unknown priority", "- [SC-002] (nice) Reminder the day before")):
            with self.subTest(case):
                self.prd(old="- [SC-002] (should) Reminder the day before", new=new)
                self.format_warning(self.doctor(), "SC-002")

    def test_PLAN_001_S1_a_scope_id_under_no_bucket_heading_is_an_error(self):
        """Updated by Leo's cut-back decision (2026-12-05, ESC-1064): an [SC-nnn] under no bucket label that no story
        serves is an ERROR again, replacing the round 14 rule that made it a warning."""
        self.base()
        self.backlog(BOOK_003=None)
        self.story("BOOK-003", '["SC-001"]')  # nothing serves SC-003: only the bucket check can name it
        text = PRD.replace("- [SC-003] (could) Cancel from the reminder — for the client\n", "")
        text = text.replace("## Scope\n", "## Scope\n- [SC-003] (could) Cancel from the reminder — for the client\n\n")
        self.prd(text)
        self.assert_loose(self.doctor(), unserved=["SC-003"])

    def test_PLAN_001_S1_a_journey_walks_only_known_in_scope_lines(self):
        self.base()
        old = "get the reminder (SC-001, SC-002)"
        for case, new in (("names no line", "get the reminder"),
                          ("names a Later line", "get the reminder (SC-001, SC-010)"),
                          ("names an Out line", "get the reminder (SC-001, SC-020)")):
            with self.subTest(case):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), "JRN-001")
        with self.subTest("names an unknown line: an undefined id stays an error"):
            self.prd(old=old, new="get the reminder (SC-001, SC-099)")
            self.error_naming(self.doctor(), "JRN-001")

    def test_PLAN_001_S1_a_metric_needs_a_number_a_date_and_how_it_is_measured(self):
        self.base()
        old = "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |"
        for case, new in (
            ("target without a digit", "| MET-001 | Bookings made through the app | many | 2030-03-31 | one event per booking, weekly query |"),
            ("date without a digit", "| MET-001 | Bookings made through the app | 30 a week | soon | one event per booking, weekly query |"),
            ("how it is measured empty", "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 |  |"),
        ):
            with self.subTest(case):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), "MET-001")

    def test_PLAN_001_S1_bucket_headings_are_read_in_spanish(self):
        """Dentro, Después, Más adelante and Fuera are buckets: the healthy Spanish PRD has no line under no heading,
        a Dentro line needs its priority, and a story may not serve a Después, Más adelante or Fuera line."""
        self.prd(PRD_ES)
        self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
        self.story("BOOK-002", '["SC-002"]')
        self.commit("docs: plan\n\nNo-story: docs")
        self.healthy(self.doctor())
        self.prd(PRD_ES, "- [SC-002] (should) Recordatorio", "- [SC-002] Recordatorio")
        self.format_warning(self.doctor(), "SC-002")
        self.prd(PRD_ES)
        for iid in ("SC-010", "SC-011", "SC-020"):
            with self.subTest(iid):
                self.story("BOOK-002", f'["SC-002", "{iid}"]')
                self.error_naming(self.doctor(), iid)

    # ── S2: every open story serves something real and in scope ──

    def test_PLAN_001_S2_an_open_story_without_serves_is_an_error(self):
        self.base()
        self.backlog(BOOK_002=None)
        self.story("BOOK-004", '["SC-002"]')  # SC-002 stays served: only the missing serves is wrong
        self.error_naming(self.doctor(), "BOOK-002", "serves")

    def test_PLAN_001_S2_serves_must_be_a_list_of_ids(self):
        self.base()
        self.story("BOOK-004", '["SC-002"]')
        for case, value in (("a text, not a list", '"SC-002"'),
                            ("a list of numbers", "[1, 2]"),
                            ("a list of words, not ids", '["the reminder"]'),
                            ("a table", '{ id = "SC-002" }')):
            with self.subTest(case):
                self.backlog(BOOK_002=value)
                out = self.doctor()
                self.assertNotIn("Traceback", out)
                self.error_naming(out, "BOOK-002")

    def test_PLAN_001_S2_a_serves_id_the_prd_does_not_define_is_an_error(self):
        self.base()
        for iid in ("SC-099", "JRN-099", "MET-099"):
            with self.subTest(iid):
                self.backlog(BOOK_002=f'["SC-002", "{iid}"]')
                self.error_naming(self.doctor(), iid)

    def test_PLAN_001_S2_serving_a_later_or_out_line_is_an_error_naming_the_bucket(self):
        self.base()
        for iid, bucket in (("SC-010", "Later"), ("SC-020", "Out")):
            with self.subTest(iid):
                self.backlog(BOOK_002=f'["SC-002", "{iid}"]')
                self.error_naming(self.doctor(), iid, bucket)

    def test_PLAN_001_S2_an_upkeep_story_is_exempt(self):
        """An open upkeep story (HARN-024, held valid by the ledger) serves nothing and is no error; a plain story
        without serves next to it still is."""
        self.prd()
        self.backlog(BOOK_002=None)
        self.story("BOOK-004", '["SC-002"]')
        self.commit("chore: base\n\nNo-story: harness")
        self.write("backlog/stories/COR-001-ledger-corrections.md", UPKEEP)
        self.commit("chore(ledger): delegated review\n\nPart-of: COR-001")
        out = self.doctor()
        self.no_error_naming(out, "COR-001")
        self.error_naming(out, "BOOK-002", "serves")

    # ── S3: every in-scope line and journey is served ──

    def test_PLAN_001_S3_an_in_line_served_by_no_story_is_an_error_naming_its_priority(self):
        self.prd()
        self.commit("docs: prd\n\nNo-story: docs")
        out = self.doctor()  # no story yet: nothing to cover the PRD with
        for iid in ("SC-001", "JRN-001", "MET-001"):
            self.no_error_naming(out, iid)
        self.base()
        for sid, iid, priority in (("BOOK-002", "SC-002", "should"), ("BOOK-003", "SC-003", "could")):
            with self.subTest(iid):
                self.backlog(**{sid.replace("-", "_"): '["SC-001"]'})
                self.error_naming(self.doctor(), iid, priority)
        self.backlog(BOOK_001='["JRN-001", "MET-001"]', BOOK_002='["SC-002"]', BOOK_003='["SC-003"]')
        self.error_naming(self.doctor(), "SC-001", "must")

    def test_PLAN_001_S3_a_journey_served_by_no_story_is_an_error(self):
        self.base()
        self.backlog(BOOK_001='["SC-001", "MET-001"]')
        self.error_naming(self.doctor(), "JRN-001")

    def test_PLAN_001_S3_a_metric_served_by_no_story_is_a_warning_not_an_error(self):
        self.base()
        self.backlog(BOOK_001='["SC-001", "JRN-001"]')
        out = self.doctor()
        self.healthy(out)
        self.assertTrue([w for w in warnings_in(out) if "MET-001" in w], out)

    # ── S4: done stories and old PRDs never turn red ──

    def test_PLAN_001_S4_a_done_story_without_serves_is_at_most_a_warning(self):
        self.prd()
        self.backlog()
        self.story("BOOK-004", None)  # built before the PRD had ids
        self.commit("docs: plan\n\nNo-story: docs")
        self.error_naming(self.doctor(), "BOOK-004", "serves")  # open: an error
        self.done("BOOK-004")
        out = self.doctor()
        self.assertIn("Backlog: 1/4 done", out)
        self.no_error_naming(out, "BOOK-004")
        self.healthy(out)

    def test_PLAN_001_S4_a_done_story_serving_a_line_since_moved_out_of_scope_is_at_most_a_warning(self):
        self.prd()
        self.backlog()
        self.story("BOOK-004", '["SC-004"]')
        moved = "- [SC-004] (must) Pick the hairdresser — for the client\n"
        self.prd(old="\n**Later:**\n", new=moved + "\n**Later:**\n")
        self.commit("docs: plan\n\nNo-story: docs")
        self.healthy(self.doctor())
        self.done("BOOK-004")
        self.healthy(self.doctor())
        for bucket, after in (("Later", "**Later:**\n"), ("Out", "**Out (explicitly):**\n")):
            with self.subTest(bucket):
                text = PRD.replace(after, after + moved.replace("(must) ", ""), 1)
                self.prd(text)
                self.commit(f"docs: SC-004 moves to {bucket}\n\nNo-story: docs")
                out = self.doctor()
                self.no_error_naming(out, "BOOK-004")
                self.healthy(out)
        self.story("BOOK-005", '["SC-004"]')  # an open story serving the same line is still an error
        self.error_naming(self.doctor(), "BOOK-005", "SC-004")

    def test_PLAN_001_S4_an_old_prd_warns_once_that_prd_1_is_off_and_no_prd_gives_nothing(self):
        self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
        self.commit("docs: plan\n\nNo-story: docs")
        out = self.doctor()  # no docs/prd.md: PRD-1 says nothing
        self.assertNotIn("PRD-1", out)
        self.assertNotIn("serves", out)
        self.healthy(out)
        self.prd(PRD_OLD)
        self.commit("docs: prd\n\nNo-story: docs")
        out = self.doctor()
        self.assertEqual(len([w for w in warnings_in(out) if "PRD-1" in w]), 1, out)
        self.assertEqual([e for e in errors_in(out) if "PRD-1" in e or "serves" in e], [], out)
        self.healthy(out)

    def test_PLAN_001_S4_INV_006_doctor_ci_exits_1_on_a_prd_1_error_and_0_on_its_warnings(self):
        """INV-006 both ways: a PRD-1 error (an open story serving an Out line) makes `doctor --ci` exit 1; PRD-1's
        warnings alone (an unserved metric, an old PRD) leave it at 0."""
        def ci() -> subprocess.CompletedProcess:
            return subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True,
                                  text=True, env=clean_env())

        self.base()
        self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning
        run = ci()
        self.assertTrue([w for w in warnings_in(run.stdout) if "MET-001" in w], run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout)
        self.backlog(BOOK_002='["SC-002", "SC-020"]')
        run = ci()
        self.error_naming(run.stdout, "SC-020")
        self.assertEqual(run.returncode, 1, "INV-006: an error means a non-zero exit\n" + run.stdout)
        self.prd(PRD_OLD)
        run = ci()
        self.assertTrue([w for w in warnings_in(run.stdout) if "PRD-1" in w], run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout)

    # ── Round 1 findings (reviewer, breaker round 1), reproduced ──

    def test_PLAN_001_S4_r1_lines_only_a_done_story_without_serves_delivers_are_warnings(self):
        """Reviewer R1 (ESC-620): a PRD re-planned with ids, whose done story has no serves and alone delivers SC-001
        and JRN-001, got "served by no story" errors nobody can clear (done stories are never edited). While any done
        story has no serves, an unserved In line or journey is a warning that says so; once every done story has
        serves, it is an error again."""
        self.prd()
        self.story("BOOK-001", None)  # built before the ids: SC-001 and JRN-001 are its work
        self.story("BOOK-002", '["SC-002"]')
        self.story("BOOK-003", '["SC-003", "MET-001"]')
        self.commit("docs: plan\n\nNo-story: docs")
        self.done("BOOK-001")
        out = self.doctor()
        self.healthy(out)
        for iid in ("SC-001", "JRN-001"):
            self.assertTrue([w for w in warnings_in(out) if iid in w and "serves" in w], out)
        self.story("BOOK-001", '["SC-001"]')  # every done story now says what it serves: JRN-001 is unplanned
        self.error_naming(self.doctor(), "JRN-001")

    def test_PLAN_001_S4_r2_done_state_unknown_makes_a_missing_or_wrong_serves_a_warning(self):
        """Reviewer R2 (ESC-621): with a cut history (a shallow clone, outside CI) any story may be done, so a missing
        or wrong serves is a warning naming the story, never an error; built as tests/test_doctor.py's LEDGER-001
        cases cut it."""
        self.prd()
        self.backlog()
        self.story("BOOK-004", None)
        self.story("BOOK-005", '["SC-020"]')
        self.story("BOOK-006", '["SC-099"]')
        self.story("BOOK-007", '["the reminder"]')
        self.commit("docs: plan\n\nNo-story: docs")
        self.done("BOOK-001")
        for n in range(3):
            self.commit(f"chore: {n}\n\nNo-story: chore")
        where = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, where)
        clone = where / "clone"
        subprocess.run(["git", "clone", "-q", "--depth=2", f"file://{self.root}", str(clone)], check=True,
                       capture_output=True, env=clean_env())
        self.assertEqual(sh(clone, "git", "rev-parse", "--is-shallow-repository").strip(), "true", "fixture: shallow")
        env = {k: v for k, v in clean_env().items() if k not in ("CI", "GITHUB_ACTIONS")}
        out = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=clone, env=env, capture_output=True,
                             text=True).stdout
        self.assertIn("done state unknown", out, "fixture: the history is cut")
        for sid in ("BOOK-004", "BOOK-005", "BOOK-006", "BOOK-007"):
            with self.subTest(sid):
                self.no_error_naming(out, sid)
                self.assertTrue([w for w in warnings_in(out) if sid in w and "serves" in w], out)
        self.healthy(out)

    def test_PLAN_001_S1_b1_a_malformed_scope_id_is_an_error(self):
        """Breaker B1 (ESC-622): `[SC-0004]` and `[SC-04]` were never read, so a must line passed unplanned."""
        self.base()
        for bad in ("SC-0004", "SC-04"):
            with self.subTest(bad):
                self.prd(old="**In (MVP):**\n", new=f"**In (MVP):**\n- [{bad}] (must) Pay at the door\n")
                self.format_warning(self.doctor(), bad, "malformed")

    def test_PLAN_001_S1_b1_a_scope_line_counts_whatever_its_bullet(self):
        """Breaker B1 (ESC-622): a numbered, `+` or task-list line carrying [SC-nnn] in the Scope section is a scope
        line: unserved and must, it is an error."""
        self.base()
        for case, line in (("numbered", "1. [SC-004] (must) Pay at the door"),
                           ("plus bullet", "+ [SC-004] (must) Pay at the door"),
                           ("task list", "- [ ] [SC-004] (must) Pay at the door"),
                           ("checked task", "- [x] [SC-004] (must) Pay at the door")):
            with self.subTest(case):
                self.prd(old="**In (MVP):**\n", new=f"**In (MVP):**\n{line}\n")
                self.error_naming(self.doctor(), "SC-004")

    def test_PLAN_001_S1_b2_a_bold_bucket_heading_with_text_after_the_bold_is_read(self):
        """Breaker B2 (ESC-623): `**In** (MVP):` or `**In (MVP)** — first release` after a Later section kept Later, so
        an unserved must line under it passed. A bold line that names no bucket keeps the bucket it is in."""
        self.base()
        for heading in ("**In** (MVP):", "**In (MVP)** — first release", "**Dentro** (MVP):"):
            with self.subTest(heading):
                self.prd(old="**Out (explicitly):**\n",
                         new=f"{heading}\n- [SC-004] (must) Pay at the door\n\n**Out (explicitly):**\n")
                self.error_naming(self.doctor(), "SC-004")
        with self.subTest("a bold group line is an unknown bucket label (ESC-837); a ### subheading groups"):
            self.prd(old="- [SC-003] (could)", new="**For the client:**\n- [SC-003] (could)")
            out = self.doctor()
            self.warning_naming(out, 'unknown bucket label "For the client', "use a ### subheading")
            self.error_naming(out, "BOOK-003", "SC-003")  # an open story serving a line under an unknown label
            self.prd(old="- [SC-003] (could)", new="### For the client\n- [SC-003] (could)")
            out = self.doctor()
            self.no_error_naming(out, "SC-003")
            self.healthy(out)

    def test_PLAN_001_S1_b3_ids_in_a_fenced_code_block_are_not_read(self):
        """Breaker B3 (ESC-624): an example in a fenced block was read as a definition: "defined twice" on a valid PRD,
        and a new id in it asked for a story."""
        self.base()
        for fence in ("```", "~~~"):
            with self.subTest(fence):
                self.prd(PRD + f"\n## Notes\n{fence}markdown\n- [SC-001] (must) Book a slot\n"
                               f"- [SC-005] (must) An example line\n- [JRN-001] x (SC-001)\n{fence}\n")
                out = self.doctor()
                self.healthy(out)
                self.assertNotIn("SC-005", out)

    def test_PLAN_001_S1_b4_a_journey_ending_with_punctuation_reads_its_lines(self):
        """Breaker B4 (ESC-625): `(SC-001, SC-002).` read as a journey that names no in-scope line."""
        self.base()
        for end in (".", ";", " ."):
            with self.subTest(end):
                self.prd(old="(SC-001, SC-002)\n", new=f"(SC-001, SC-002){end}\n")
                self.healthy(self.doctor())

    def test_PLAN_001_S1_b5_the_prd_is_read_in_linear_time(self):
        """Breaker B5 (ESC-626): the comment strip and the bold-heading match backtracked: 40k unclosed `<!--`
        (160 KB) and `**x**`, 120k spaces, `y` took 27 to 43 s. A healthy run here takes about a second; the bound
        is generous (as tests/test_guard.py bounds its ReDoS cases) and the run is cut at 60 s."""
        self.base()
        for case, tail in (("unclosed comments", "<!--" * 40000 + "\n"),
                           ("bold then spaces", "\n**x**" + " " * 120000 + "y\n")):
            with self.subTest(case):
                self.prd(PRD + tail)
                start = time.monotonic()
                try:
                    run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True,
                                         text=True, env=clean_env(), timeout=60)
                    out = run.stdout + run.stderr
                except subprocess.TimeoutExpired:
                    out = None
                took = time.monotonic() - start
                self.assertIsNotNone(out, "the doctor ran past 60 s")
                self.assertNotIn("Traceback", out)
                self.assertLess(took, 10, f"the doctor took {took:.1f}s on a {len(tail) // 1000} KB tail")

    # ── Round 2 findings (breaker round 2), reproduced ──

    def test_PLAN_001_S1_b6_a_scope_bullet_without_an_id_is_an_error(self):
        """Breaker round 2 (ESC-650): a bullet under a bucket heading with no [SC-nnn] first (a line a founder adds by
        hand) was never read, so a must line passed unplanned."""
        self.base()
        for line in ("- (must) Pay at the door — for the client", "- Pay at the door — for the client",
                     "- SC-004 (must) Pay at the door"):
            with self.subTest(line):
                self.prd(old="**In (MVP):**\n", new=f"**In (MVP):**\n{line}\n")
                self.format_warning(self.doctor(), "docs/prd.md", "without an id")
        with self.subTest("- (SC-004) (must) Pay at the door: warnings only, SC-004 is a bare token (ESC-867, ESC-870)"):
            self.prd(old="**In (MVP):**\n", new="**In (MVP):**\n- (SC-004) (must) Pay at the door\n")
            out = self.doctor()
            self.format_warning(out, "docs/prd.md", "without an id")
            self.no_error_naming(out, "SC-004")

    def test_PLAN_001_S1_b6_an_id_like_scope_token_is_malformed(self):
        """Breaker round 2 (ESC-650): `[sc-004]`, `[SC_004]`, `[SC 004]`, an en dash, spaces inside the brackets or a
        letter among the digits were never read: each is a malformed id."""
        self.base()
        for token in ("[sc-004]", "[SC_004]", "[SC 004]", "[SC–004]", "[ SC-004 ]", "[SC-00a]"):
            with self.subTest(token):
                self.prd(old="**In (MVP):**\n", new=f"**In (MVP):**\n- {token} (must) Pay at the door\n")
                self.format_warning(self.doctor(), "docs/prd.md", "malformed")

    def test_PLAN_001_S1_b6_a_journey_bullet_needs_a_valid_jrn_id(self):
        """Breaker round 2 (ESC-650): a Key journeys bullet must start with a valid [JRN-nnn]."""
        self.base()
        old = "## Key journeys\n"
        with self.subTest("no id"):
            self.prd(old=old, new=old + "- Owner: see the day's bookings — open the app → list (SC-001)\n")
            self.format_warning(self.doctor(), "docs/prd.md", "without an id")
        for token in ("[jrn-002]", "[JRN_002]", "[JRN-02a]"):
            with self.subTest(token):
                self.prd(old=old, new=old + f"- {token} Owner: see the day's bookings — open the app → list (SC-001)\n")
                self.format_warning(self.doctor(), "docs/prd.md", "malformed")

    def test_PLAN_001_S1_b6_a_metric_row_whose_id_cell_is_no_met_id_is_malformed(self):
        """Breaker round 2 (ESC-650): a metrics row whose Id cell is not a valid MET id was skipped."""
        self.base()
        row = "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n"
        for cell in ("met-002", "MET_002", "MET 002"):
            with self.subTest(cell):
                self.prd(old=row, new=row + f"| {cell} | Happy clients | 40 a month | 2030-03-31 | a survey |\n")
                self.format_warning(self.doctor(), "docs/prd.md", "malformed")

    def test_PLAN_001_S4_b7_in_a_pull_request_a_done_storys_serves_includes_the_trunks_copy(self):
        """Breaker round 2 (ESC-651): a pull request that deleted serves from a done story turned every "served by no
        story" error into a warning (ESC-620's rule), so a new must line nobody plans passed. In a pull request the
        base's judge (HARN-029, built as tests/test_doctor_switches.py builds it) reads a done story's serves as the
        tree's and the trunk's copy together; a local run of the same merge reads the tree, as every other check."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_"))}
        env.pop("CI", None)

        def git(*args: str) -> None:
            out = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, f"git {' '.join(args)}: {out.stderr}")

        self.prd()
        self.backlog()
        self.commit("docs: plan\n\nNo-story: docs")
        self.done("BOOK-001")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("checkout", "-qb", "feature")
        self.story("BOOK-001", None)  # the pull request strips the done story's serves ...
        self.prd(old="**In (MVP):**\n", new="**In (MVP):**\n- [SC-004] (must) Pay at the door — for the client\n")
        self.commit("docs: a new must line\n\nNo-story: docs")  # ... and adds a must line nobody plans
        git("checkout", "-q", "--detach", "main")
        git("merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        judge = self.root / ".git/keelokit-judge"
        judge.mkdir()
        archive = subprocess.run(["git", "archive", "refs/remotes/origin/main:.keelokit/bin"], cwd=self.root,
                                 capture_output=True, check=True, env=env).stdout
        subprocess.run(["tar", "-x", "-C", str(judge)], input=archive, check=True)

        def run(pull_request: bool) -> str:
            pr = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main", "CI": "true"}
            out = subprocess.run(["python3", ".git/keelokit-judge/doctor.py", "--ci"], cwd=self.root,
                                 env={**env, **pr} if pull_request else env, capture_output=True, text=True,
                                 timeout=120)
            self.assertNotIn("Traceback", out.stdout + out.stderr)
            return out.stdout

        local = run(pull_request=False)
        self.no_error_naming(local, "SC-004")  # the tree: BOOK-001 done without serves, so a warning (ESC-620)
        self.assertTrue([w for w in warnings_in(local) if "SC-004" in w], local)
        self.error_naming(run(pull_request=True), "SC-004", "must")

    def test_PLAN_001_S1_b8_an_id_outside_its_own_section_is_a_reference_not_a_definition(self):
        """Breaker round 2 (ESC-652): `[SC-002]` in Open questions, `[JRN-001]` in Requirements or a MET-001 row in
        another table read as a second definition ("defined twice") on a valid PRD."""
        self.base()
        for case, tail in (
            ("SC in open questions", "\n## Open questions\n- [SC-002] which SMS provider sends it? See GAP-001\n"),
            ("JRN in requirements", "\n## Requirements beyond features\n- [JRN-001] loads in under 2 s on 3G\n"),
            ("MET in the risks table", "\n## Risks\n| Risk | Likelihood | Impact | Mitigation |\n|---|---|---|---|\n"
                                       "| MET-001 | low | 30 a week missed | 2030-03-31 |\n"),
        ):
            with self.subTest(case):
                self.prd(PRD + tail)
                out = self.doctor()
                self.assertNotIn("twice", out)
                self.healthy(out)

    def test_PLAN_001_S1_b9_a_journey_naming_a_malformed_id_is_an_error(self):
        """Breaker round 2 (ESC-653): a journey's `(SC-001, SC-0002)` or `(SC-001, sc-099)` read only SC-001 and passed."""
        self.base()
        for token in ("SC-0002", "sc-099"):
            with self.subTest(token):
                self.prd(old="(SC-001, SC-002)", new=f"(SC-001, SC-002, {token})")
                self.format_warning(self.doctor(), token)

    def test_PLAN_001_S1_b9_a_bracketed_metric_id_is_read_with_its_checks(self):
        """Breaker round 2 (ESC-653): a metrics row whose Id cell is `[MET-002]` was never read: its vague target and
        date passed, and a story serving it was told the PRD doesn't define it."""
        self.base()
        row = "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n"
        self.prd(old=row, new=row + "| [MET-002] | Happy clients | lots | soon | |\n")
        self.format_warning(self.doctor(), "MET-002")
        self.prd(old=row, new=row + "| [MET-002] | Clients who book again | 40 a month | 2030-03-31 | a monthly query |\n")
        self.backlog(BOOK_003='["SC-003", "MET-002"]')
        out = self.doctor()
        self.no_complaint_naming(out, "MET-002")
        self.healthy(out)

    def test_PLAN_001_S1_b10_many_distinct_malformed_tokens_are_read_in_linear_time(self):
        """Breaker round 2 (ESC-654): each malformed token was looked up in a list of the ones seen, so 80k distinct
        tokens took about 27 s. Bound as test_PLAN_001_S1_b5_the_prd_is_read_in_linear_time bounds it."""
        self.base()
        self.prd(PRD + "\n## Notes\n" + " ".join(f"[SC-{1000 + i}]" for i in range(80000)) + "\n")
        start = time.monotonic()
        try:
            run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True,
                                 text=True, env=clean_env(), timeout=60)
            out = run.stdout + run.stderr
        except subprocess.TimeoutExpired:
            out = None
        took = time.monotonic() - start
        self.assertIsNotNone(out, "the doctor ran past 60 s")
        self.assertNotIn("Traceback", out)
        self.assertIn("malformed", out)
        self.assertLess(took, 10, f"the doctor took {took:.1f}s on 80000 malformed tokens")

    # ── Round 3 findings (breaker round 3), reproduced ──

    def test_PLAN_001_S1_r3_a_section_heading_worded_or_numbered_off_keeps_its_checks(self):
        """Breaker round 3 (ESC-655): `## 1. Success metrics`, `## Goals and success metrics`, `## 2. Key journeys`,
        `## Key user journeys` or `## 3. Scope` matched no section, so its lines were never read: a journey naming a
        Later or unknown line, a metric with no target, date or how, an unserved journey, a duplicate id and an In line
        without priority all passed. A heading that names the section is that section; one with none of its words
        (`## Risks`) is not."""
        self.base()
        self.backlog(BOOK_001='["SC-001"]')  # nothing serves JRN-001 or MET-001
        bad = (PRD.replace("(SC-001, SC-002)", "(SC-010, SC-099)")
               .replace("| 30 a week | 2030-03-31 | one event per booking, weekly query |", "| more | soon |  |"))
        self.prd(bad)
        exact = self.doctor()  # what the exact headings report
        control = errors_in(exact)
        control_warnings = [w for w in warnings_in(exact) if w.startswith("docs/prd.md")]
        for words in (("JRN-001", "SC-099"), ("JRN-001", "no story")):
            self.assertTrue([e for e in control if all(w in e for w in words)], f"fixture: {words} in {control}")
        for words in (("JRN-001", "SC-010"), ("MET-001", "Target")):  # format complaints: warnings (Leo, 2026-12-05)
            self.warning_naming(exact, *words)
        for metrics, journeys in (("## 1. Success metrics", "## 2. Key journeys"),
                                  ("## Goals and success metrics", "## Key user journeys"),
                                  ("## 1. Métricas de éxito", "## 2. Recorridos clave"),
                                  ("## Objetivos y métricas de éxito", "## Principales recorridos del usuario")):
            with self.subTest(f"{metrics} / {journeys}"):
                self.prd(bad.replace("## Success metrics", metrics).replace("## Key journeys", journeys))
                out = self.doctor()
                for error in control:
                    self.assertIn(error, errors_in(out), out)
                for warning in control_warnings:
                    self.assertIn(warning, warnings_in(out), out)
                self.assertTrue([w for w in warnings_in(out) if "MET-001" in w and "no story" in w], out)
        self.backlog()
        scope_bad = PRD.replace("- [SC-003] (could)", "- [SC-003]").replace("**Later:**\n", "**Later:**\n- [SC-001] again\n")
        for scope in ("## 3. Scope", "## MVP scope", "## 3. Alcance"):
            with self.subTest(scope):
                self.prd(scope_bad.replace("## Scope", scope))
                out = self.doctor()
                self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
                self.warning_naming(out, "SC-001", "twice")
                self.warning_naming(out, "SC-003")
        with self.subTest("a heading with none of the section's words is no section"):
            self.prd(PRD + "\n## Risks\n- Few clients book online at first — a flyer in the shop\n"
                           "| Risk | Likelihood |\n|---|---|\n| no-shows | high |\n"
                           "\n## Open questions\n- Which SMS provider sends the reminder?\n")
            self.healthy(self.doctor())

    def test_PLAN_001_S4_r3_scope_ids_without_brackets_do_not_turn_prd_1_off(self):
        """Breaker round 3 (ESC-656): a PRD whose every scope line wrote its id without brackets (`- SC-001 (must) …`)
        or in bold (`- **SC-001** (must) …`) had no [SC-nnn], so PRD-1 went off with the "no scope ids yet" warning: a
        story serving an id the PRD never defines, an In line without priority and a duplicate all passed. Either way
        is fine, an error naming the line and the [SC-nnn] form, or the line read as a definition and checked; silence
        is not. A PRD with no SC-like token at all still gets only the one "PRD-1 is off" warning (S4). Since ESC-870
        PRD-1 is on here because of the bracketed [JRN-001] and the MET-001 row of the metrics table; a PRD with only
        bare ids stays off (test_PLAN_001_S4_r15_…)."""
        self.base()
        head, scope = PRD.split("## Scope")
        scope = scope.replace("- [SC-003] (could)", "- [SC-003]").replace("**Later:**\n", "**Later:**\n- [SC-001] again\n")
        for case, spelled in (("unbracketed", r"\1"), ("bold", r"**\1**")):
            with self.subTest(case):
                self.prd(head + "## Scope" + re.sub(r"\[(SC-\d{3})\]", spelled, scope))
                self.backlog(BOOK_001='["SC-999", "JRN-001", "MET-001"]')
                out = self.doctor()
                self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
                # "write it [SC-003]" on its line, or "needs a priority": a format complaint, a warning
                self.assertTrue([w for w in warnings_in(out) if "SC-003" in w and "PRD-1" in w], out)
                self.error_naming(out, "SC-999")  # an undefined id stays an error
                self.assertTrue([m for m in errors_in(out) + warnings_in(out) if "SC-001" in m], out)
        with self.subTest("no SC-like token at all: one warning, no error"):
            self.prd(PRD_OLD)
            self.backlog()
            out = self.doctor()
            self.assertEqual(errors_in(out), [], out)
            self.assertEqual(len([w for w in warnings_in(out) if "PRD-1" in w]), 1, out)
            self.assertTrue([w for w in warnings_in(out) if "PRD-1 is off" in w], out)

    def test_PLAN_001_S1_r3_a_metrics_table_without_outer_pipes_is_read(self):
        """Breaker round 3 (ESC-657): a GFM table without its outer pipes (`MET-001 | Bookings | 30 a week | …`) was
        never read: a row with no target, date or how passed, and a story serving MET-001 was told the PRD doesn't
        define it."""
        self.base()
        table = ("| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                 "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        bare = "Id | Metric | Target | By | How it is measured\n---|---|---|---|---\nMET-001 | Bookings | {} | {} | {}\n"
        with self.subTest("a full row is read: MET-001 is defined"):
            self.prd(old=table, new=bare.format("30 a week", "2030-03-31", "one event per booking, weekly query"))
            out = self.doctor()
            self.no_complaint_naming(out, "MET-001")
            self.healthy(out)
        self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning, so an error on it is the row's
        for case, row in (("target without a digit", ("many", "2030-03-31", "a weekly query")),
                          ("date without a digit", ("30 a week", "soon", "a weekly query")),
                          ("how it is measured empty", ("30 a week", "2030-03-31", ""))):
            with self.subTest(case):
                self.prd(old=table, new=bare.format(*row))
                self.format_warning(self.doctor(), "MET-001", "needs")

    def test_PLAN_001_S1_r3_a_scope_line_starting_bold_defines_its_id(self):
        """Breaker round 3 (ESC-658): a Scope line with no bullet starting `**[SC-004]**` was taken for a bold bucket
        heading naming no bucket, so SC-004 was never defined and an unserved must line passed; a plain `[SC-004] …`
        line defines it."""
        self.base()
        for line in ("**[SC-004]** (must) Pay at the door", "**[SC-004]** Pay at the door"):
            with self.subTest(line):
                self.prd(old="- [SC-003] (could) Cancel from the reminder — for the client\n",
                         new=f"- [SC-003] (could) Cancel from the reminder — for the client\n{line}\n")
                self.error_naming(self.doctor(), "SC-004")

    def test_PLAN_001_S1_r3_an_out_of_scope_heading_is_the_out_bucket(self):
        """Breaker round 3 follow-up (ESC-655): once `## Out of scope` reads as Scope, its [SC-nnn] lines were under no
        bucket and got a false "under no In/Later/Out heading" error. A heading that starts with a bucket's word is
        that bucket: `## Out of scope`, `## Fuera de alcance`, and inside Scope `### Out` or `### Later`. An Out line
        there served by nobody stays healthy; an open story serving it is an error naming Out."""
        self.base()
        out = "\n**Out (explicitly):**\n- [SC-020] Several branches — one shop only\n"
        for heading in ("## Out of scope", "## 4. Fuera de alcance", "### Out", "### Fuera (explícitamente)"):
            with self.subTest(heading):
                self.prd(old=out, new=f"\n{heading}\n- [SC-020] Several branches — one shop only\n")
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_002='["SC-002", "SC-020"]')
                self.error_naming(self.doctor(), "SC-020", "Out")
        for heading in ("### Later", "### Después"):
            with self.subTest(heading):
                self.prd(old="\n**Later:**\n", new=f"\n{heading}\n")
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_002='["SC-002", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "Later")

    # ── Round 4 findings (breaker round 4), reproduced ──

    def test_PLAN_001_S1_r4_a_deeper_heading_naming_nothing_keeps_its_section_and_bucket(self):
        """Breaker round 4 (ESC-659): a subheading that names no section or bucket (`### Payments at the counter` under
        In, `#### Booking` under `### In (MVP)`, `### Client` under Key journeys, `### Product` under Success metrics)
        ended the section, so the lines under it were never read: an unserved must line, a journey naming an Out line,
        a metric with no target and a whole backlog without serves passed. A heading of the section's own level
        (`## Risks`) still ends it."""
        self.base()
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        for sub in ("### Payments at the counter", "### Reminders"):
            with self.subTest(sub):
                self.prd(old=sc3, new=f"{sc3}\n{sub}\n- [SC-004] (must) Record a cash payment — for the owner\n")
                self.backlog()
                self.error_naming(self.doctor(), "SC-004", "no story")
                self.backlog(BOOK_003='["SC-003", "SC-004"]')
                self.healthy(self.doctor())
        with self.subTest("### In (MVP) then #### Booking"):
            self.prd(old="**In (MVP):**\n", new="### In (MVP)\n\n#### Booking\n")
            self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
            out = self.doctor()
            self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
            self.error_naming(out, "BOOK-001", "serves")
            self.error_naming(out, "SC-001", "(must)", "no story")
        with self.subTest("### Client under Key journeys"):
            self.prd(PRD.replace("## Key journeys\n", "## Key journeys\n### Client\n")
                     .replace("(SC-001, SC-002)\n", "(SC-001, SC-002)\n- [JRN-002] Client: pay online — pay (SC-020)\n"
                                                    "- [JRN-003] Client: browse\n"))
            self.backlog(BOOK_001='["SC-001", "JRN-001", "JRN-002", "JRN-003", "MET-001"]')
            out = self.doctor()
            self.warning_naming(out, "JRN-002", "SC-020")
            self.format_warning(out, "JRN-003", "names no")
        with self.subTest("### Product under Success metrics"):
            self.prd(PRD.replace("## Success metrics\n", "## Success metrics\n### Product\n")
                     .replace("| 30 a week | 2030-03-31 | one event per booking, weekly query |", "| lots | soon |  |"))
            self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
            self.format_warning(self.doctor(), "MET-001", "needs")
        with self.subTest("guard: ## Risks after a subheading ends Scope"):
            self.prd(PRD.replace(sc3, f"{sc3}\n### Payments at the counter\n- [SC-004] (could) Record a cash payment\n")
                     + "\n## Risks\n- Few clients book online at first — a flyer in the shop\n")
            self.backlog()
            self.no_complaint_naming(self.doctor(), "without an id")

    def test_PLAN_001_S1_r4_a_note_starting_with_a_bucket_word_is_no_bucket(self):
        """Breaker round 4 (ESC-680): `**Out of hours:** bookings after 20:00 are refused.` inside In, or a
        `### Out of hours` subheading, switched the bucket to Out, so the In lines after it needed no priority and no
        story. A bucket label is the bucket's word, maybe a parenthetical, and a colon; `**Out (explicitly):**`,
        `**Later:**`, `**Fuera:**`, `### Out` and `## Out of scope` still are buckets."""
        self.base()
        for note in ("**Out of hours:** bookings after 20:00 are refused.", "### Out of hours",
                     "**Fuera de horario:** no se toman turnos después de las 20:00."):
            with self.subTest(note):
                self.prd(old="- [SC-003] (could)",
                         new=f"{note}\n- [SC-004] Refund on cancel — for the client\n- [SC-003] (could)")
                self.backlog(BOOK_003='["SC-002"]')  # nobody serves SC-003 or SC-004
                out = self.doctor()
                self.warning_naming(out, "SC-004", "(must), (should) or (could)")
                self.error_naming(out, "SC-004", "no story")  # an In line with no priority counts as a must
                self.error_naming(out, "SC-003", "(could)", "no story")
        out_bucket = "**Out (explicitly):**\n"
        for label in ("**Out (explicitly):**", "**Out:**", "**Fuera:**", "### Out", "## Out of scope"):
            with self.subTest(f"guard: {label}"):
                self.prd(old=out_bucket, new=f"{label}\n")
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_002='["SC-002", "SC-020"]')
                self.error_naming(self.doctor(), "SC-020", "Out")
        with self.subTest("guard: **Later:**"):
            self.prd()
            self.backlog(BOOK_002='["SC-002", "SC-010"]')
            self.error_naming(self.doctor(), "SC-010", "Later")

    # ── Round 5 findings (breaker round 5), reproduced ──

    def test_PLAN_001_S1_r5_a_bucket_label_may_say_scope_or_add_a_note(self):
        """Breaker round 5 (ESC-681): `**In scope (MVP):**`, `**Out of scope:**`, `**Dentro del alcance:**` or
        `**Later — after the first 100 bookings:**` named no bucket, so the lines under it kept the bucket above: an Out
        line read as Later or In, and a story serving it passed. A bucket label is, after optional numbering, the
        bucket's word, maybe `scope` / `of scope` / `alcance` / `del alcance` / `de alcance`, then the end, a
        parenthetical, a colon, or a dash and free text; bold or heading. Round 4's notes (`**Out of hours:**`) stay
        notes (test_PLAN_001_S1_r4_a_note_starting_with_a_bucket_word_is_no_bucket)."""
        self.base()
        for label in ("**In scope (MVP):**", "### In scope (MVP)", "**Dentro del alcance:**", "**In — must ship:**"):
            with self.subTest(label):
                self.prd(old="**In (MVP):**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.prd(PRD.replace("**In (MVP):**", label).replace("(should) Reminder", "Reminder"))
                self.format_warning(self.doctor(), "SC-002", "(must), (should) or (could)")
        for label in ("**Out of scope:**", "**Fuera del alcance:**", "**Out — not this year:**", "### 5. Out of scope"):
            with self.subTest(label):
                self.prd(old="**Out (explicitly):**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_002='["SC-002", "SC-020"]')
                self.error_naming(self.doctor(), "SC-020", "Out")
        with self.subTest("**Out of scope:** right after In, an Out line keeping its (could)"):
            self.prd(PRD.replace("**Later:**\n- [SC-010] Online payment — after the first 100 bookings\n\n", "")
                     .replace("**Out (explicitly):**\n- [SC-020]", "**Out of scope:**\n- [SC-020] (could)"))
            self.backlog(BOOK_002='["SC-002", "SC-020"]')
            self.error_naming(self.doctor(), "SC-020", "Out")
        for label in ("**Later — after the first 100 bookings:**", "### Later — v2", "**Después (v2):**", "### 4.2 Later"):
            with self.subTest(label):
                self.prd(old="**Later:**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_002='["SC-002", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "Later")

    def test_PLAN_001_S3_r5_ids_define_themselves_whatever_the_section_heading(self):
        """Breaker round 5 (ESC-682): the Scope section headed `## Features`, journeys under `## User flows` and the
        metrics table under `## KPIs` were never read: PRD-1 went off ("no scope ids yet"), or a journey nobody serves
        and a metric with no date passed. An id defines itself wherever it is: [SC-nnn] starting a list item or line,
        [JRN-nnn] starting a list item, a table row whose first cell is MET-nnn; PRD-1 is on whenever the PRD has an SC
        id. Guards: a PRD with no SC token still gets only the one "PRD-1 is off" warning (S4), and ids cited mid-line
        (a Changes row, a journey's parentheses) are references."""
        self.base()
        for heading in ("## Features", "## What we build", "## 3. Funcionalidades"):
            with self.subTest(heading):
                self.prd(old="## Scope\n", new=f"{heading}\n")
                self.backlog(BOOK_002='["SC-020"]', BOOK_003='["SC-001"]')  # SC-002, SC-003 unserved; SC-020 is Out
                out = self.doctor()
                self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
                self.error_naming(out, "SC-020", "Out")
                self.error_naming(out, "SC-002", "(should)", "no story")
                self.error_naming(out, "SC-003", "(could)", "no story")
        for heading in ("## User flows", "## Flujos clave"):
            with self.subTest(heading):
                self.prd(PRD.replace("## Key journeys\n", f"{heading}\n")
                         .replace("(SC-001, SC-002)\n", "(SC-001, SC-002)\n- [JRN-002] Owner: see the day — open → list (SC-001)\n"))
                self.backlog()
                self.error_naming(self.doctor(), "JRN-002", "no story")
        with self.subTest("## KPIs"):
            self.prd(PRD.replace("## Success metrics\n", "## KPIs\n").replace("| 2030-03-31 |", "| soon |"))
            self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
            self.format_warning(self.doctor(), "MET-001", "needs")
        with self.subTest("guard: ids cited mid-line are references"):
            self.prd(PRD + "\n## Changes\n| Date | Change |\n|---|---|\n"
                           "| 2030-01-02 | [SC-003] moved from Later; MET-001 target raised to 30; JRN-001 walks SC-002 |\n"
                           "\nSee [SC-001] and [JRN-001] for the first release.\n")
            self.backlog()
            out = self.doctor()
            self.assertNotIn("twice", out)
            self.healthy(out)
        with self.subTest("guard: no SC token at all"):
            self.prd(PRD_OLD)
            out = self.doctor()
            self.assertEqual(errors_in(out), [], out)
            self.assertEqual(len([w for w in warnings_in(out) if "PRD-1" in w]), 1, out)

    def test_PLAN_001_S1_r5_an_indented_sub_bullet_belongs_to_its_item(self):
        """Breaker round 5 (ESC-683): an indented sub-bullet (a note under a scope line, numbered steps under a journey)
        read as a line of its own: "scope line without an id" or "journey without an id" on a valid PRD."""
        self.base()
        sc1 = "- [SC-001] (must) Book a slot — for the client\n"
        jrn = "get the reminder (SC-001, SC-002)\n"
        for case, old, new in (
            ("a note under a scope line", sc1, sc1 + "  - done when a booking takes 3 taps or fewer\n"),
            ("a deeper note, four spaces", sc1, sc1 + "    * the slot is held for 10 minutes\n"),
            ("steps under a journey", jrn, jrn + "  1. open the link\n  2. pick a slot\n"),
            ("a note under an Out line", "- [SC-020] Several branches — one shop only\n",
             "- [SC-020] Several branches — one shop only\n  - revisit after a second shop opens\n"),
        ):
            with self.subTest(case):
                self.prd(old=old, new=new)
                out = self.doctor()
                self.no_complaint_naming(out, "without an id")
                self.healthy(out)

    # ── Round 6 findings (breaker round 6), reproduced ──

    def test_PLAN_001_S1_r6_a_subheading_with_a_section_word_under_in_raises_no_false_error(self):
        """Breaker round 6 (ESC-684): `### Booking flow` under In switched the section to Key journeys, so the In lines
        after it read as malformed journeys. Sections switch only at headings of level 1 or 2."""
        self.base()
        for sub in ("### Booking flow", "### Client journeys", "#### Scope of the booking screen"):
            with self.subTest(sub):
                self.prd(old="**In (MVP):**\n", new=f"**In (MVP):**\n\n{sub}\n")
                self.healthy(self.doctor())

    def test_PLAN_001_S3_r6_a_subheading_with_a_section_word_under_in_keeps_its_lines_checked(self):
        """Breaker round 6 (ESC-685): `### Owner dashboard and metrics` under In, or `### Panel de métricas` under
        Dentro, switched the section to metrics, so the In lines after it were never read and an unserved line
        passed. A `###` or deeper heading never changes the section."""
        self.base()
        for priority in ("(could)", "(must)"):
            with self.subTest(priority):
                self.prd(old="- [SC-003] (could) Cancel",
                         new=f"\n### Owner dashboard and metrics\n- [SC-003] {priority} Cancel")
                self.backlog(BOOK_003='["SC-002"]')  # nobody serves SC-003
                self.error_naming(self.doctor(), "SC-003", priority, "no story")
        with self.subTest("### Panel de métricas"):
            self.prd(PRD_ES.replace("- [SC-002] (should) Recordatorio", "\n### Panel de métricas\n- [SC-002] (should) Recordatorio"))
            self.backlog(BOOK_001='["SC-001", "JRN-001", "MET-001"]', BOOK_002='["SC-001"]', BOOK_003='["SC-001"]')
            self.error_naming(self.doctor(), "SC-002", "(should)", "no story")

    def test_PLAN_001_S4_r6_scope_ids_with_no_bucket_label_turn_prd_1_on_and_are_errors(self):
        """Breaker round 6 (ESC-686): `## MVP` followed by `- [SC-001] (must) …` lines and no bucket label turned PRD-1
        off ("no scope ids yet"), so unserved must lines passed. PRD-1 is on whenever the PRD has an SC token; an
        [SC-nnn] starting an item outside any bucket region is a reference when the id is defined in one, else an error
        "under no bucket label" (test_PLAN_001_S1_b8_… keeps the reference case healthy).
        Updated by Leo's cut-back decision (2026-12-05, ESC-1064): SC-002 and SC-003, under no bucket label and served
        by no story, are each the ERROR "sits under no bucket label and no story serves it"; the stories serving SC-001
        get the error that it sits under no bucket label."""
        self.base()
        text = PRD.replace("## Scope\n**In (MVP):**\n", "## MVP\n")
        self.prd(text[:text.index("**Later:**")])
        self.backlog(BOOK_001='["SC-001", "JRN-001", "MET-001"]', BOOK_002='["SC-001"]', BOOK_003='["SC-001"]')
        out = self.doctor()
        self.assertFalse([w for w in warnings_in(out) if "PRD-1 is off" in w], out)
        self.assert_loose(out, served=[("BOOK-001", "SC-001"), ("BOOK-002", "SC-001"), ("BOOK-003", "SC-001")],
                          unserved=["SC-002", "SC-003"])

    def test_PLAN_001_S1_r6_metric_cells_are_read_by_header_name(self):
        """Breaker round 6 (ESC-687): metric cells were read by position, so a Baseline column shifted them: a `—`
        baseline was an error ("needs a number in Target") and an empty How passed. Cells are read by header name."""
        self.base()
        table = ("| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                 "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        head = "| Id | Metric | Baseline | Target | By | How it is measured |\n|---|---|---|---|---|---|\n"
        with self.subTest("a baseline of —"):
            self.prd(old=table, new=head + "| MET-001 | Bookings made through the app | — (new product) | 30 a week "
                                           "| 2030-03-31 | one event per booking |\n")
            self.healthy(self.doctor())
        with self.subTest("an empty How with a Baseline column"):
            self.prd(old=table, new=head + "| MET-001 | Bookings made through the app | 4 a week | 30 a week "
                                           "| 2030-03-31 |  |\n")
            self.format_warning(self.doctor(), "MET-001")
        with self.subTest("columns in another order"):
            self.prd(old=table, new="| Id | How it is measured | By | Target | Metric |\n|---|---|---|---|---|\n"
                                    "| MET-001 |  | 2030-03-31 | 30 a week | Bookings made through the app |\n")
            self.format_warning(self.doctor(), "MET-001")

    def test_PLAN_001_S1_r6_a_metrics_table_is_known_by_its_met_rows_and_header_synonyms(self):
        """Breaker round 6 (ESC-695): `## KPIs` with `| Id | KPI | Goal | Deadline | How |` was never read: a story
        serving MET-001 was told the PRD doesn't define it, and a row with no number, date or how passed. A table whose
        rows start with MET-nnn is a metrics table in any section; headers have synonyms (Metric/Métrica/KPI,
        Target/Objetivo/Meta/Goal, By/Fecha/Para/Date/Deadline, How it is measured/Cómo se mide/How); a missing required
        column is an error naming it."""
        self.base()
        old = ("## Success metrics\n| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
               "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        row = "| MET-001 | Bookings made through the app | {} | {} | {} |\n"
        for head in ("## KPIs\n| Id | KPI | Goal | Deadline | How |\n|---|---|---|---|---|\n",
                     "## Indicadores\n| Id | Métrica | Objetivo | Fecha | Cómo se mide |\n|---|---|---|---|---|\n"):
            with self.subTest(head.split("\n")[1]):
                self.prd(old=old, new=head + row.format("30 a week", "2030-03-31", "a weekly query"))
                self.backlog()
                self.healthy(self.doctor())
                self.prd(old=old, new=head + row.format("more bookings", "soon", ""))
                self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
                self.format_warning(self.doctor(), "MET-001", "needs")
        with self.subTest("no By column"):
            self.prd(old=old, new="## Success metrics\n| Id | Metric | Target | How it is measured |\n|---|---|---|---|\n"
                                  "| MET-001 | Bookings made through the app | 30 a week | a weekly query |\n")
            self.backlog()
            self.format_warning(self.doctor(), "By", "column")

    def test_PLAN_001_S1_r6_an_id_cited_in_a_change_row_or_a_note_is_a_reference(self):
        """Breaker round 6 (ESC-688): a Changes table under `### Changes` or `## Scope changes`, a `Note: [SC-002] …`
        line and an italic `_[SC-003] only if…_` inside the scope area read as a second definition: defined twice on a
        valid PRD."""
        self.base()
        changes = ("| Date | Change | Why | Approved by |\n|---|---|---|---|\n"
                   "| 2030-01-10 | Moved [SC-010] from In to Later | payments provider not ready | Ana |\n")
        for case, text in (
            ("## Changes", PRD + "\n## Changes\n" + changes),
            ("### Changes under Scope", PRD + "\n### Changes\n" + changes),
            ("## Scope changes", PRD + "\n## Scope changes\n" + changes),
            ("a note line", PRD.replace("**Later:**", "Note: [SC-002] needs SMS credits before launch.\n\n**Later:**")),
            ("an italic note", PRD.replace("**Later:**", "_[SC-003] only if time allows._\n\n**Later:**")),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertNotIn("twice", out)
                self.healthy(out)

    def test_PLAN_001_S1_r6_a_journey_or_scope_line_in_another_shape_is_read_or_refused(self):
        """Breaker round 6 (ESC-689): a journey written as a plain line (`[JRN-001] Client: …`, no dash) was never read,
        so nobody serving it passed; a journey or scope line written as a heading (`### [JRN-001] …`,
        `### [SC-003] (must) …`) passed silently. The plain line is a definition; a heading was an error asking for a
        list item. Since round 10 (ESC-842) a ### heading with the journey id in brackets defines the journey; either
        way the id is named in an error here (refused, or served by no story)."""
        self.base()
        jrn = ("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the "
               "reminder (SC-001, SC-002)")
        self.backlog(BOOK_001='["SC-001", "MET-001"]')  # nobody serves JRN-001
        with self.subTest("a plain journey line"):
            self.prd(old=jrn, new=jrn[2:])
            self.error_naming(self.doctor(), "JRN-001", "no story")
        with self.subTest("a journey as a heading"):
            self.prd(old=jrn, new="### " + jrn[2:])
            self.error_naming(self.doctor(), "JRN-001")
        with self.subTest("a scope line as a heading: a warning (Leo, 2026-12-05)"):
            self.prd(old="- [SC-003] (could)", new="### [SC-003] (must)")
            self.backlog(BOOK_003='["SC-002"]')
            self.warning_naming(self.doctor(), "SC-003", "not a heading")

    def test_PLAN_001_S1_r6_a_bucket_label_as_a_list_item_opens_its_region(self):
        """Breaker round 6 (ESC-694): buckets written as list items (`- **In (MVP):**` with the lines nested under it)
        were no labels, so every line was "under no bucket" and a story serving a Later line got no Later error."""
        self.base()
        nested = (PRD.replace("**In (MVP):**\n- [SC-001]", "- **In (MVP):**\n  - [SC-001]")
                  .replace("\n- [SC-002]", "\n  - [SC-002]").replace("\n- [SC-003]", "\n  - [SC-003]")
                  .replace("**Later:**\n- [SC-010]", "- **Later:**\n  - [SC-010]")
                  .replace("**Out (explicitly):**\n- [SC-020]", "- **Out (explicitly):**\n  - [SC-020]"))
        self.prd(nested)
        self.healthy(self.doctor())
        self.backlog(BOOK_002='["SC-002", "SC-010"]')
        self.error_naming(self.doctor(), "SC-010", "Later")
        self.backlog()
        self.prd(nested.replace("  - [SC-002] (should)", "  - [SC-002]"))
        self.format_warning(self.doctor(), "SC-002", "(must), (should) or (could)")

    def test_PLAN_001_S2_r6_a_later_label_in_natural_words_is_read(self):
        """Breaker round 6 (ESC-696): `**Later: after the first 100 bookings**`, `**Later, once …:**`, `**Más tarde:**`,
        `__Later:__` and `**Next:**` named no bucket, so the Later lines read as In: a Later line given a priority and
        served by an open story passed. They are Later labels; round 4's `**Out of hours:**` stays a note."""
        self.base()
        for label in ("**Later: after the first 100 bookings**", "**Later, once we have 100 bookings:**",
                      "**Más tarde:**", "__Later:__", "**Next:**"):
            with self.subTest(label):
                self.prd(old="**Later:**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.prd(PRD.replace("**Later:**", label).replace("- [SC-010] Online", "- [SC-010] (could) Online"))
                self.backlog(BOOK_002='["SC-002", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "Later")

    def test_PLAN_001_S1_r6_a_long_line_after_a_table_row_is_read_in_linear_time(self):
        """Breaker round 6 (ESC-697): the table delimiter pattern backtracked on a line of spaces ending in `x |`: 40k
        spaces took 14 s. The padded PRD may take at most 2 s more than the plain one; the run is cut at 60 s."""
        self.base()

        def timed() -> float:
            start = time.monotonic()
            try:
                run = subprocess.run(["python3", ".keelokit/bin/doctor.py"], cwd=self.root, capture_output=True,
                                     text=True, env=clean_env(), timeout=60)
            except subprocess.TimeoutExpired:
                self.fail("the doctor ran past 60 s")
            self.assertNotIn("Traceback", run.stdout + run.stderr)
            return time.monotonic() - start

        plain = timed()
        self.prd(PRD + "\n| a | b |\n" + " " * 40000 + "x |\n")
        took = timed()
        self.assertLess(took - plain, 2, f"the padded PRD took {took:.1f}s, the plain one {plain:.1f}s")

    # ── Round 7 findings (breaker round 7), reproduced ──

    def test_PLAN_001_S1_r7_an_id_in_a_table_row_or_after_another_bullet_mark_is_an_error_saying_what_to_write(self):
        """Breaker round 7 (ESC-821): inside a bucket region a table row whose first cell is the id
        (`| SC-004 | must | Pay at the counter |`) or a bullet with a non-ASCII mark (`• [SC-004] (must) …`, also `·`,
        `‣`, `◦`, `–`, `—`) was skipped without a word, so an unserved must line passed; under Key journeys a journey
        table or `• [JRN-002] …` did the same. Each such line is an error naming the id: write it as a list item,
        `- [SC-004] (must) …` (for a journey, the journey form)."""
        self.base()
        sc3 = "- [SC-003] (could) Cancel from the reminder — for the client\n"
        with self.subTest("a table row in the In region"):
            self.prd(old="**Later:**", new="| Id | Priority | Capability |\n|---|---|---|\n"
                                           "| SC-004 | must | Pay at the counter |\n\n**Later:**")
            self.format_warning(self.doctor(), "docs/prd.md", "SC-004", "write it as a list item", "- [SC-004]")
        for mark in ("•", "·", "‣", "◦", "–", "—"):
            with self.subTest(f"{mark} under In"):
                self.prd(old=sc3, new=f"{sc3}{mark} [SC-004] (must) Pay at the counter — for the client\n")
                self.format_warning(self.doctor(), "docs/prd.md", "SC-004", "write it as a list item", "- [SC-004]")
        with self.subTest("• under Key journeys"):
            self.prd(old="- [JRN-001]", new="• [JRN-002] Owner: see the day — open → list (SC-001)\n- [JRN-001]")
            self.format_warning(self.doctor(), "docs/prd.md", "JRN-002", "write it as a list item", "- [JRN-002]")
        with self.subTest("a journey table under Key journeys"):
            self.prd(PRD.replace("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → "
                                 "confirm → get the reminder (SC-001, SC-002)\n",
                                 "| Id | Journey | Walks |\n|---|---|---|\n"
                                 "| JRN-001 | Client books from the phone | SC-001, SC-002 |\n"
                                 "| JRN-002 | Client cancels | SC-003 |\n"))
            self.backlog(BOOK_001='["SC-001", "MET-001"]')  # nobody serves JRN-001: the complaint is the PRD's own
            out = self.doctor()
            for iid in ("JRN-001", "JRN-002"):
                self.warning_naming(out, "docs/prd.md", iid, "write it as a list item", f"- [{iid}]")
            self.healthy(out)

    def test_PLAN_001_S2_r7_serving_an_id_written_in_a_skipped_shape_says_what_to_write(self):
        """Breaker round 7 (ESC-821): a story serving SC-004, written in the In region as a table row or after a `•`,
        or JRN-001, written as a journey table row, was told only that the PRD doesn't define it. The error adds the
        hint: write it as a list item. An id the PRD has nowhere gets no hint."""
        self.base()
        for case, text in (
            ("a table row", PRD.replace("**Later:**", "| Id | Priority | Capability |\n|---|---|---|\n"
                                                      "| SC-004 | must | Pay at the counter |\n\n**Later:**")),
            ("a • bullet", PRD.replace("**Later:**", "• [SC-004] (must) Pay at the counter\n\n**Later:**")),
        ):
            with self.subTest(case):
                self.prd(text)
                self.backlog(BOOK_003='["SC-003", "SC-004"]')
                self.error_naming(self.doctor(), "BOOK-003", "SC-004", "doesn't define", "write it as a list item")
        with self.subTest("a journey table row"):
            self.prd(PRD.replace("- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → "
                                 "confirm → get the reminder (SC-001, SC-002)\n",
                                 "| Id | Journey | Walks |\n|---|---|---|\n"
                                 "| JRN-001 | Client books from the phone | SC-001, SC-002 |\n"))
            self.backlog()
            self.error_naming(self.doctor(), "BOOK-001", "JRN-001", "doesn't define", "write it as a list item")
        with self.subTest("guard: an id the PRD has nowhere"):
            self.prd()
            self.backlog(BOOK_003='["SC-003", "SC-099"]')
            self.assertNotIn("list item", self.error_naming(self.doctor(), "BOOK-003", "SC-099", "doesn't define"))

    def test_PLAN_001_S1_r7_a_met_table_is_read_whatever_its_heading_and_column_words(self):
        """Breaker round 7 (ESC-822): a table of MET rows under `## Success criteria` (`Indicator`), `## Goals`
        (`Goal`, `Date`, `Source`) or `## KPIs` (`Measured by`) was never read, or read as missing its How column: a
        story serving MET-001 was told the PRD doesn't define it, and a row with target TBD, by soon and no how passed.
        A table is a metrics table when a body row starts with MET-nnn; columns are read by header name (metric,
        indicator, KPI, goal; target, meta, valor; by, date, deadline, para, fecha, plazo; how it is measured, how
        measured, measured by, cómo se mide, medición, fuente, source); a missing needed column is an error naming it."""
        self.base()
        old = ("## Success metrics\n| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
               "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        row = "| MET-001 | Bookings made through the app | {} | {} | {} |\n"
        for head in ("## Success criteria\n| Id | Indicator | Target | By | How measured |\n|---|---|---|---|---|\n",
                     "## Goals\n| Id | Goal | Target | Date | Source |\n|---|---|---|---|---|\n",
                     "## KPIs\n| Id | KPI | Target | Deadline | Measured by |\n|---|---|---|---|---|\n"):
            with self.subTest(head.split("\n")[1]):
                self.prd(old=old, new=head + row.format("30 a week", "2030-03-31", "a weekly query"))
                self.backlog()
                self.healthy(self.doctor())
                self.prd(old=old, new=head + row.format("TBD", "soon", ""))
                self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
                self.format_warning(self.doctor(), "metric MET-001", "needs")
        with self.subTest("a MET table with no By column"):
            self.prd(old=old, new="## Goals\n| Id | Goal | Target | Source |\n|---|---|---|---|\n"
                                  "| MET-001 | Bookings made through the app | 30 a week | a weekly query |\n")
            self.backlog()
            self.format_warning(self.doctor(), "By", "column")

    def test_PLAN_001_S1_r7_a_spanish_met_table_is_read_whatever_its_heading_and_column_words(self):
        """Breaker round 7 (ESC-822): `## Indicadores de éxito` with `| Id | Indicador | Meta | Para | Cómo se mide |`
        was never read: a row with target "a definir", by "pronto" and an empty how passed, and a story serving MET-001
        was told the PRD doesn't define it. Same with `| Id | KPI | Valor | Plazo | Fuente |`."""
        old = ("## Métricas de éxito\n| Id | Métrica | Meta | Para | Cómo se mide |\n|---|---|---|---|---|\n"
               "| MET-001 | Turnos tomados en la app | 30 por semana | 2030-03-31 | un evento por turno, consulta semanal |\n")
        row = "| MET-001 | Turnos tomados en la app | {} | {} | {} |\n"
        self.story("BOOK-002", '["SC-002"]')
        for head in ("## Indicadores de éxito\n| Id | Indicador | Meta | Para | Cómo se mide |\n|---|---|---|---|---|\n",
                     "## Resultados\n| Id | KPI | Valor | Plazo | Fuente |\n|---|---|---|---|---|\n"):
            with self.subTest(head.split("\n")[1]):
                self.prd(PRD_ES, old, head + row.format("30 por semana", "2030-03-31", "una consulta semanal"))
                self.story("BOOK-001", '["SC-001", "JRN-001", "MET-001"]')
                self.commit("docs: plan\n\nNo-story: docs")
                self.healthy(self.doctor())
                self.prd(PRD_ES, old, head + row.format("a definir", "pronto", ""))
                self.story("BOOK-001", '["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
                self.format_warning(self.doctor(), "metric MET-001", "needs")

    def test_PLAN_001_S4_r7_an_sc_token_in_prose_leaves_an_old_prd_off(self):
        """Breaker round 7 (ESC-823): an old PRD (no ids) naming "Charleston, SC 29401" or "NIST SC-28" in prose turned
        PRD-1 on: every id-less scope line and metric row became an error, and `doctor --ci` exited 1 on a project whose
        stories were all done. PRD-1 turns on only for an SC id in a defining position (a line start after an optional
        list mark, pipe, `[` or bold, written SC- or SC_ and digits, or a bracketed [SC-nnn] anywhere)."""
        self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
        address = PRD_OLD.replace("## Success metrics", "## Problem\nThe barber shop at 12 King St, Charleston, "
                                  "SC 29401 loses 10 bookings a week to phone tag.\n\n## Success metrics")
        nist = PRD_OLD.replace("## Scope", "## Requirements beyond features\n- Encrypt data at rest (NIST SC-28).\n\n"
                                           "## Scope")
        for case, text in (("an address", address), ("a NIST control", nist)):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertEqual([e for e in errors_in(out) if "PRD-1" in e or "serves" in e], [], out)
                self.assertEqual(len([w for w in warnings_in(out) if "PRD-1 is off" in w]), 1, out)
        self.prd(address.replace("## Scope", "## Requirements beyond features\n- Encrypt data at rest (NIST SC-28).\n\n"
                                             "## Scope"))
        self.commit("docs: prd\n\nNo-story: docs")
        for sid in SERVES:
            self.done(sid)
        run = subprocess.run(["python3", ".keelokit/bin/doctor.py", "--ci"], cwd=self.root, capture_output=True,
                             text=True, env=clean_env())
        self.assertEqual(errors_in(run.stdout), [], run.stdout)
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_PLAN_001_S2_r7_later_labels_in_release_words_are_read(self):
        """Breaker round 7 (ESC-824): `**Future:**`, `**Post-MVP:**`, `**Phase 2:**`, `**Later releases:**` named no
        bucket, so the Later lines under them read as In. They are Later labels, with any later phase number, and in
        Spanish `**Futuro:**`, `**Fase 2:**`."""
        self.base()
        for label in ("**Future:**", "**Post-MVP:**", "**Phase 2:**", "**Phase 3:**", "**Later releases:**",
                      "**Futuro:**", "**Fase 2:**"):
            with self.subTest(label):
                self.prd(old="**Later:**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.prd(PRD.replace("**Later:**", label).replace("- [SC-010] Online", "- [SC-010] (could) Online"))
                self.backlog(BOOK_002='["SC-002", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "Later")

    def test_PLAN_001_S1_r7_natural_out_labels_are_read(self):
        """Breaker round 7, coordinator's follow-up: `**Out of scope for v1:**`, `**Not in the MVP:**`,
        `**Out of scope:**`, `**Fuera del alcance:**` and `**No entra en el MVP:**` are natural Out labels, the family
        ESC-681 and ESC-696 accepted for In and Later. They are read as Out, not as an unknown bucket label: a story
        serving the line under them is told it is Out."""
        self.base()
        for label in ("**Out of scope for v1:**", "**Not in the MVP:**", "**Out of scope:**", "**Fuera del alcance:**",
                      "**No entra en el MVP:**"):
            with self.subTest(label):
                self.prd(old="**Out (explicitly):**", new=label)
                self.backlog()
                out = self.doctor()
                self.no_complaint_naming(out, "unknown bucket label")
                self.healthy(out)
                self.backlog(BOOK_003='["SC-003", "SC-020"]')
                self.error_naming(self.doctor(), "SC-020", "Out")

    def test_PLAN_001_S1_r7_an_unknown_bucket_label_is_one_error_and_closes_the_region(self):
        """Breaker round 7 (ESC-824): `**Won't do:**`, `**Nice to have (later):**` or `**Not now:**` named no bucket,
        so the lines under them silently kept the bucket above. Inside a scope region a bold line that is no recognised
        label but has a bucket-like word (won't, wont, nice to have, later, future, out, not, excluded, excluido, fuera,
        después, futuro, no; whole words, any case) is one error: unknown bucket label "…": use In, Later or Out
        (Dentro, Después, Fuera). It closes the region: its id lines get no In or priority error. Any other bold line
        is a group line (test_PLAN_001_S1_r7_a_bold_line_naming_no_bucket_keeps_the_bucket_above, ESC-628).
        Replaced by Leo's fail-safe decision (round 19, ESC-932): the label stays one warning, and the ids under it are
        loose, so the unserved SC-020 (or SC-010) is the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        for old, label, name, iid in (("**Out (explicitly):**", "**Won't do:**", "Won't do", "SC-020"),
                                      ("**Out (explicitly):**", "**Not now:**", "Not now", "SC-020"),
                                      ("**Later:**", "**Nice to have (later):**", "Nice to have (later)", "SC-010")):
            with self.subTest(label):
                self.prd(PRD.replace(old, label))  # SC-010 has no priority: read as In, it would be asked for one
                out = self.doctor()
                self.assertEqual(len([w for w in warnings_in(out) if w.startswith("docs/prd.md")
                                      and "under no bucket label" not in w]), 1, out)  # the loose id's own: ESC-932
                self.warning_naming(out, f'unknown bucket label "{name}', "use In, Later or Out (Dentro, Después, Fuera)")
                self.assert_loose(out, unserved=[iid])

    def test_PLAN_001_S1_r7_a_bold_group_line_is_an_unknown_bucket_label(self):
        """Breaker round 7 (ESC-824), then rounds 8 (ESC-628) and 9 (ESC-837): a bold line alone inside Scope that is
        no recognised label (`**For the owner:**`, `**Booking:**`) is no group line. It is one unknown bucket label error
        that says to group lines with a ### subheading, and it closes the region: the lines under it get no In or
        priority error. A ### subheading keeps the bucket (ESC-659).
        Replaced by Leo's fail-safe decision (round 19, ESC-932): the label stays one warning, and the ids under it are
        loose, so the unserved SC-010 (or SC-020) is the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        for old, label, name, iid in (("**Later:**", "**For the owner:**", "For the owner", "SC-010"),
                                      ("**Out (explicitly):**", "**Booking:**", "Booking", "SC-020")):
            with self.subTest(label):
                self.prd(PRD.replace(old, label))  # SC-010 has no priority: read as In, it would be asked for one
                out = self.doctor()
                self.assertEqual(len([w for w in warnings_in(out) if w.startswith("docs/prd.md")
                                      and "under no bucket label" not in w]), 1, out)  # the loose id's own: ESC-932
                self.warning_naming(out, f'unknown bucket label "{name}', "use a ### subheading")
                self.assert_loose(out, unserved=[iid])
        with self.subTest("guard: ### For the owner inside In keeps In"):
            self.prd(PRD.replace("**Later:**", "### For the owner"))
            out = self.doctor()
            self.warning_naming(out, "SC-010", "(must), (should) or (could)")
            self.error_naming(out, "SC-010", "no story")  # an In line with no priority counts as a must

    def test_PLAN_001_S1_r7_bullets_under_a_subheading_with_no_id_are_notes(self):
        """Breaker round 7 (ESC-825): `### Notes` after the Out lines (or under In) with plain bullets read each one as
        "scope line without an id". A `###` or deeper heading keeps the bucket (ESC-659). Breaker round 8 (ESC-617)
        replaced "no id under it means notes" with named note areas: `### Notes` is one, so its bullets are notes;
        under any other subheading an id-less bullet is an error."""
        self.base()
        for case, text in (
            ("### Notes after Out", PRD + "\n### Notes\n- One shop only until 2028.\n- Payment provider not chosen yet.\n"),
            ("### Notes under In", PRD.replace("\n**Later:**", "\n### Notes\n- Reminders go out by SMS.\n\n**Later:**")),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.no_complaint_naming(out, "without an id")
                self.healthy(out)
        with self.subTest("guard: a subheading with an id line keeps id-less bullets errors"):
            self.prd(old="\n**Later:**", new="\n### Payments at the counter\n- [SC-004] (could) Record a cash payment\n"
                                             "- Cash only at first\n\n**Later:**")
            self.backlog(BOOK_003='["SC-003", "SC-004"]')
            self.format_warning(self.doctor(), "without an id", "Cash only at first")

    def test_PLAN_001_S1_r7_a_list_items_continuation_lines_belong_to_it(self):
        """Breaker round 7 (ESC-826): a journey wrapped onto a second line ending "(SC-001, SC-002)" read as naming no
        line, and a scope line whose lazy continuation starts with SC-001 read as a line without brackets. A list
        item's continuation lines (indented, or lazy until a blank line or a new item) are part of it."""
        self.base()
        jrn = "confirm → get the reminder (SC-001, SC-002)\n"
        for case, new in (("indented", "confirm →\n  get the reminder (SC-001, SC-002)\n"),
                          ("lazy", "confirm →\nget the reminder (SC-001, SC-002)\n")):
            with self.subTest(f"a journey wrapped, {case}"):
                self.prd(old=jrn, new=new)
                self.healthy(self.doctor())
        with self.subTest("a wrapped journey's lines are checked"):
            self.prd(old=jrn, new="confirm →\n  get the reminder (SC-001, SC-020)\n")
            self.format_warning(self.doctor(), "JRN-001", "SC-020")
        sc2 = "- [SC-002] (should) Reminder the day before — for the client\n"
        for case, new in (("indented", sc2.rstrip("\n") + ", sent at the hour set in\n  SC-001's booking\n"),
                          ("lazy", sc2.rstrip("\n") + ", sent at the hour set in\nSC-001's booking\n")):
            with self.subTest(f"a scope line wrapped, {case}"):
                self.prd(old=sc2, new=new)
                self.healthy(self.doctor())

    def test_PLAN_001_S1_r7_an_id_repeated_outside_its_definition_area_is_a_reference(self):
        """Breaker round 7 (ESC-827): a Risks bullet `- [JRN-001] breaks if the SMS provider is down (SC-002)`, after
        JRN-001 is defined under Key journeys, read as a second definition: defined twice on a valid PRD. Once an id is
        defined in its own section or region, a repeat outside it is a reference. Two definitions under Key journeys
        are still an error."""
        self.base()
        self.prd(PRD + "\n## Risks\n- [JRN-001] breaks if the SMS provider is down (SC-002)\n")
        out = self.doctor()
        self.assertNotIn("twice", out)
        self.healthy(out)
        with self.subTest("guard: two definitions under Key journeys"):
            self.prd(old="- [JRN-001]", new="- [JRN-001] Owner: see the day — open → list (SC-001)\n- [JRN-001]")
            self.format_warning(self.doctor(), "JRN-001", "twice")

    # ── Round 8 findings (breaker round 8), reproduced ──

    def test_PLAN_001_S1_r8_every_list_item_in_a_bucket_region_needs_an_id_whatever_it_sits_under(self):
        """Breaker round 8 (ESC-617): under `### For the owner` or `#### Should have` inside In, `**For the owner:**`,
        `### For the record` after Out or `**Gift ideas:**` in Later, id-less bullets passed as notes (ESC-825's guess),
        so whole groups of scope lines were never planned. Inside a bucket region every list item is a scope line and
        needs an id. The exception is a note area: a subheading or bold line whose text is a note word (Notes, Notas,
        Changes, Cambios, Comments, Comentarios, Open questions, Preguntas abiertas, Context, Contexto, Assumptions,
        Supuestos; any case, a colon allowed), until the next heading of its level or higher, or the next label. Since
        round 9 (ESC-837) a bold group line is an unknown bucket label: the groups here are ### or #### subheadings."""
        self.base()
        later = "- [SC-010] Online payment — after the first 100 bookings\n"
        for case, text, line in (
            ("### under In", PRD.replace("\n**Later:**", "\n### For the owner\n- See today's bookings\n"
                                                         "- Block a day off\n\n**Later:**"), "See today's bookings"),
            ("#### under ### In", PRD.replace("**In (MVP):**\n", "### In (MVP)\n#### Must have\n")
             .replace("\n**Later:**", "\n#### Should have\n- Owner sees today's bookings\n\n**Later:**"),
             "Owner sees today's bookings"),
            ("a #### group under In", PRD.replace("\n**Later:**", "\n#### For the owner\n- See today's bookings\n"
                                                                  "\n**Later:**"), "See today's bookings"),
            ("### after Out", PRD + "\n### For the record\n- One shop only until 2028.\n", "One shop only"),
            ("a ### group in Later", PRD.replace(later, later + "\n### Gift ideas\n- Gift cards for regulars\n"),
             "Gift cards for regulars"),
            ("a subheading after a note area", PRD.replace("\n**Later:**", "\n### Notes\n- Reminders go out by SMS.\n\n"
                                                           "### For the owner\n- See today's bookings\n\n**Later:**"),
             "See today's bookings"),
        ):
            with self.subTest(case):
                self.prd(text)
                self.format_warning(self.doctor(), "without an id", line)
        with self.subTest("a bold line after a note area ends it: an unknown bucket label (ESC-837)"):
            self.prd(old="\n**Later:**", new="\n### Notes\n- Reminders go out by SMS.\n\n**For the owner:**\n"
                                             "- See today's bookings\n\n**Later:**")
            self.format_warning(self.doctor(), 'unknown bucket label "For the owner')
        for note in ("### Notes", "### Notas", "### NOTES:", "**Changes:**", "**Cambios:**", "### Comments",
                     "**Comentarios:**", "### Open questions", "**Preguntas abiertas:**", "### Context", "### Contexto",
                     "### Assumptions", "**Supuestos:**"):
            with self.subTest(f"guard: the note area {note}"):
                self.prd(old="\n**Later:**", new=f"\n{note}\n- Reminders go out by SMS.\n\n**Later:**")
                out = self.doctor()
                self.no_complaint_naming(out, "without an id")
                self.healthy(out)

    def test_PLAN_001_S1_r8_a_table_row_starting_with_a_bracketed_id_is_an_error_saying_what_to_write(self):
        """Breaker round 8, part of ESC-821: in the In region a table row whose first cell is a bracketed id
        (`| [SC-004] | (must) | Owner sees bookings |`), alone or under a header, was skipped without a word, so an
        unserved must line passed. It gets the same error as `| SC-004 | … |`: write it as a list item."""
        self.base()
        for case, rows in (("a lone row", "| [SC-004] | (must) | Owner sees bookings |\n"),
                           ("under a header", "| Id | Priority | Capability |\n|---|---|---|\n"
                                              "| [SC-004] | (must) | Owner sees bookings |\n")):
            with self.subTest(case):
                self.prd(old="\n**Later:**", new=f"\n{rows}\n**Later:**")
                self.format_warning(self.doctor(), "docs/prd.md", "SC-004", "write it as a list item", "- [SC-004]")

    def test_PLAN_001_S1_r8_a_journey_list_item_defines_its_journey_under_any_heading(self):
        """Breaker round 8 (ESC-618): `- [JRN-002] Owner: see today's bookings — open the app → see the list`, with no
        (SC-…) list, under `### Key journeys` inside `## Product` or under `## Use cases`, was never read: the journey
        walking no line passed. A list item starting [JRN-nnn] defines a journey wherever it sits, unless the journey is
        defined already (ESC-827) or the item is in a note area."""
        self.base()
        jrn = "get the reminder (SC-001, SC-002)\n"
        jrn2 = jrn + "- [JRN-002] Owner: see today's bookings — open the app → see the list\n"
        for heading in ("## Product\n### Key journeys\n", "## Use cases\n"):
            with self.subTest(heading):
                self.prd(PRD.replace("## Key journeys\n", heading).replace(jrn, jrn2))
                self.warning_naming(self.doctor(), "JRN-002", "names no")
        with self.subTest("guard: a journey in a note area is a note"):
            # a defined id: since round 11 (ESC-849) a note naming an id defined nowhere is an error
            self.prd(PRD + "\n## Open questions\n- [JRN-001] does the owner need a weekly view too?\n")
            out = self.doctor()
            self.assertNotIn("twice", out)
            self.healthy(out)

    def test_PLAN_001_S1_r8_an_id_on_a_bucket_labels_line_is_an_error(self):
        """Breaker round 8 (ESC-619): `**In (MVP):** [SC-004] (must) Owner sees bookings` read as the label alone, so
        SC-004 was never defined and its must line passed unplanned. An id on a bucket label's own line is an error
        naming the id: put each scope line on its own list item under the label."""
        self.base()
        for old, new, iid in (("**In (MVP):**", "**In (MVP):** [SC-004] (must) Owner sees bookings", "SC-004"),
                              ("**Later:**", "**Later:** [SC-011] Gift cards for regulars", "SC-011")):
            with self.subTest(new):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), iid, "put each scope line on its own list item under the label")

    def test_PLAN_001_S1_r8_an_id_in_a_note_area_inside_scope_is_a_reference(self):
        """Breaker round 8 (ESC-627): `### Changes` after the Out lines with `- [SC-010] moved from In to Later …` read
        as a second definition, and `**Changes:**` as an unknown bucket label. In a note area a line starting with an id
        is a reference, never a definition, and the area's label is never an unknown bucket label."""
        self.base()
        change = "- [SC-010] moved from In to Later on 2030-01-10 — payments provider not chosen\n"
        for label in ("### Changes", "**Changes:**", "### Cambios", "**Cambios:**"):
            with self.subTest(label):
                self.prd(PRD + f"\n{label}\n{change}")
                out = self.doctor()
                self.assertNotIn("twice", out)
                self.no_complaint_naming(out, "unknown bucket label")
                self.healthy(out)

    def test_PLAN_001_S2_r8_a_group_subheading_keeps_the_region_in_every_bucket(self):
        """Breaker round 8 (ESC-628): a group under `**Later:**` or `**Out (explicitly):**` was an unknown bucket label;
        a group kept the region only in In. Since round 9 (ESC-837) a group is a ### subheading, and it keeps the region
        in any bucket: the lines under it are Later or Out lines, and a story serving one is told so. A bold group line
        (`**For the client:**`) is one unknown bucket label error, and so is `**Won't do:**` (ESC-824).
        Replaced by Leo's fail-safe decision (round 19, ESC-932) for the bold group line: it stays one warning, and
        SC-020 under it is loose: unserved, the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        later = "- [SC-010] Online payment — after the first 100 bookings\n"
        for case, text, iid, bucket in (
            ("right after **Later:**", PRD.replace("**Later:**\n", "**Later:**\n### For the client\n"), "SC-010", "Later"),
            ("right after **Out (explicitly):**",
             PRD.replace("**Out (explicitly):**\n", "**Out (explicitly):**\n### For the owner\n"), "SC-020", "Out"),
            ("after Later lines", PRD.replace(later, later + "\n### Gift ideas\n- [SC-011] Gift cards for regulars\n"),
             "SC-011", "Later"),
        ):
            with self.subTest(case):
                self.prd(text)
                self.backlog()
                out = self.doctor()
                self.no_complaint_naming(out, "unknown bucket label")
                self.healthy(out)
                self.backlog(BOOK_003=f'["SC-003", "{iid}"]')
                self.error_naming(self.doctor(), iid, f"puts in {bucket}")
        for label, name in (("**For the client:**", "For the client"), ("**Won't do:**", "Won't do")):
            with self.subTest(f"{label} after the Later lines is one unknown bucket label"):
                self.prd(PRD.replace("**Out (explicitly):**", label))
                self.backlog()
                out = self.doctor()
                self.assertEqual(len([w for w in warnings_in(out) if w.startswith("docs/prd.md")
                                      and "under no bucket label" not in w]), 1, out)  # the loose id's own: ESC-932
                self.warning_naming(out, f'unknown bucket label "{name}', "use In, Later or Out")
                self.assert_loose(out, unserved=["SC-020"])

    def test_PLAN_001_S2_r8_a_plain_bucket_label_alone_on_its_line_is_read(self):
        """Breaker round 8 (ESC-629): `Later:` or `Out (explicitly):` written as plain text alone on its line named no
        bucket: the Later line read as In, or the Out line as Later. A plain label alone on its line, with its colon,
        is a bucket label like the bold one; a plain note (`Out of hours: …`) stays a note."""
        self.base()
        for old, label, iid, bucket in (("**Later:**", "Later:", "SC-010", "Later"),
                                        ("**Out (explicitly):**", "Out (explicitly):", "SC-020", "Out"),
                                        ("**Out (explicitly):**", "Fuera:", "SC-020", "Out")):
            with self.subTest(label):
                self.prd(old=old, new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_003=f'["SC-003", "{iid}"]')
                self.error_naming(self.doctor(), iid, f"puts in {bucket}")
        with self.subTest("guard: a plain note keeps In"):
            self.prd(old="- [SC-003] (could)", new="Out of hours: bookings after 20:00 are refused.\n"
                                                   "- [SC-004] Refund on cancel — for the client\n- [SC-003] (could)")
            self.backlog()
            out = self.doctor()
            self.warning_naming(out, "SC-004", "(must), (should) or (could)")
            self.error_naming(out, "SC-004", "no story")  # an In line with no priority counts as a must

    def test_PLAN_001_S1_r8_a_placeholder_metric_cell_counts_as_empty(self):
        """Breaker round 8 (ESC-637): a How it is measured cell of `—` or `TBD` passed as filled. A metric cell holding
        only `—`, `–`, `-`, `TBD`, `TBC`, `?`, `n/a`, `N/A`, `por definir` or `a definir` is empty, in How it is
        measured, Target and By."""
        self.base()
        old = "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |"
        for blank in ("—", "–", "-", "TBD", "TBC", "?", "n/a", "N/A", "por definir", "a definir"):
            with self.subTest(blank):
                self.prd(old=old, new=f"| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | {blank} |")
                self.format_warning(self.doctor(), "metric MET-001", "how it is measured")
        for case, new, what in (
            ("Target TBD", "| MET-001 | Bookings made through the app | TBD | 2030-03-31 | a weekly query |", "Target"),
            ("By —", "| MET-001 | Bookings made through the app | 30 a week | — | a weekly query |", "By"),
        ):
            with self.subTest(f"guard: {case}"):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), "metric MET-001", what)

    def test_PLAN_001_S1_r8_line_numbers_count_the_lines_a_comment_covers(self):
        """Breaker round 8 (ESC-638): a six-line comment above the scope made every PRD-1 line number five short, so
        the message pointed at the wrong line. Stripping a comment keeps its newlines."""
        self.base()
        comment = "## Scope\n<!--\nnote 1\nnote 2\nnote 3\nnote 4\n-->\n"
        for case, line, words in (("a • line", "• [SC-004] (must) Owner sees bookings", ("SC-004",)),
                                  ("a line without brackets", "- SC-005 (must) Owner blocks a day off", ("SC-005",))):
            with self.subTest(case):
                text = PRD.replace("## Scope\n", comment).replace("\n**Later:**", f"\n{line}\n\n**Later:**")
                number = text.splitlines().index(line) + 1
                self.prd(text)
                self.format_warning(self.doctor(), *words, f"line {number}")

    # ── Round 9 findings (breaker round 9), reproduced ──

    def test_PLAN_001_S3_r9_a_journey_or_scope_line_in_bold_is_read(self):
        """Breaker round 9 (ESC-836): `**[JRN-002] Owner: see the day — … (SC-001)**` (a fully bold line) or
        `**[JRN-002]** Owner: …` without a bullet was never read, so a journey nobody serves passed. Ids are found after
        stripping emphasis: a line starting [JRN-nnn], bold or not, bulleted or not, defines a journey or gets the
        usual journey error; the same for SC lines. Only bold (`**`, `__`) is stripped: an italic line starting with
        an id stays a reference (test_PLAN_001_S1_r6_an_id_cited_in_a_change_row_or_a_note_is_a_reference)."""
        self.base()
        jrn = "get the reminder (SC-001, SC-002)\n"
        for case, line in (
            ("a fully bold line", "\n**[JRN-002] Owner: see the day — open the app → see the bookings (SC-001)**\n"),
            ("a bold id, no bullet", "\n**[JRN-002]** Owner: see the day — open the app → see the bookings (SC-001)\n"),
            ("a bold title with steps", "\n**[JRN-002] Owner: see the day**\n1. open the app\n2. see the bookings (SC-001)\n"),
        ):
            with self.subTest(case):
                self.prd(old=jrn, new=jrn + line)
                self.error_naming(self.doctor(), "JRN-002")
        with self.subTest("a fully bold scope line"):
            self.prd(old="\n**Later:**", new="\n**[SC-004] (must) Owner sees today's bookings**\n\n**Later:**")
            self.error_naming(self.doctor(), "SC-004", "(must)", "no story")
        with self.subTest("a bold id, no bullet, in a list of bold lines"):
            self.prd(old="\n**Later:**", new="\n**[SC-004]** (must) Owner sees today's bookings\n\n**Later:**")
            self.error_naming(self.doctor(), "SC-004", "(must)", "no story")
        with self.subTest("only bold is stripped: an italic id line is a reference, a bold one a definition"):
            self.prd(old="\n**Later:**", new="\n_[SC-003] only if time allows._\n\n**Later:**")
            out = self.doctor()
            self.assertNotIn("twice", out)
            self.healthy(out)
            self.prd(old="\n**Later:**", new="\n**[SC-003] Login works**\n\n**Later:**")
            self.warning_naming(self.doctor(), "SC-003", "twice")

    def test_PLAN_001_S1_r9_a_group_line_in_scope_is_an_unknown_bucket_label(self):
        """Breaker round 9 (ESC-837): a bold group line (`**For the owner:**`) or a plain one (`For the owner:` with list
        items under it) kept the region, so a line meant for another bucket was read in the one above. Group lines are
        dropped: inside Scope such a line is a recognised bucket label or one error, unknown bucket label "…": use In,
        Later or Out (Dentro, Después, Fuera); for groups inside a bucket use a ### subheading. It closes the region: the
        lines under it get no In or priority error. A ### subheading keeps the bucket (ESC-659).
        Replaced by Leo's fail-safe decision (round 19, ESC-932): the label stays one warning, and SC-004 (or SC-011)
        under it is loose: unserved, the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        later = "- [SC-010] Online payment — after the first 100 bookings\n"
        for case, text, name in (
            ("bold, inside In", PRD.replace("\n**Later:**", "\n**For the owner:**\n- [SC-004] Owner sees today's bookings\n"
                                                            "\n**Later:**"), "For the owner"),
            ("plain, inside In", PRD.replace("\n**Later:**", "\nFor the owner:\n- [SC-004] Owner sees today's bookings\n"
                                                             "\n**Later:**"), "For the owner"),
            ("bold, after the Later lines", PRD.replace(later, later + "\n**Gift ideas:**\n- [SC-011] Gift cards\n"),
             "Gift ideas"),
            ("plain, after the Later lines", PRD.replace(later, later + "\nGift ideas:\n- [SC-011] Gift cards\n"),
             "Gift ideas"),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertEqual(len([w for w in warnings_in(out) if w.startswith("docs/prd.md")
                                      and "under no bucket label" not in w]), 1, out)  # the loose id's own: ESC-932
                self.warning_naming(out, f'unknown bucket label "{name}', "use In, Later or Out (Dentro, Después, Fuera)",
                                    "for groups inside a bucket use a ### subheading")
                self.assert_loose(out, unserved=["SC-004" if "SC-004" in text else "SC-011"])
        with self.subTest("guard: a ### subheading keeps In"):
            self.prd(old="\n**Later:**", new="\n### For the owner\n- [SC-004] Owner sees today's bookings\n\n**Later:**")
            out = self.doctor()
            self.warning_naming(out, "SC-004", "(must), (should) or (could)")
            self.error_naming(out, "SC-004", "no story")  # an In line with no priority counts as a must

    def test_PLAN_001_S2_r9_more_later_and_out_labels_are_read(self):
        """Breaker round 9 (ESC-837): `**Next release:**`, `**Deferred:**`, `**V2:**`, `**Backlog:**`, `**Stretch:**`,
        `**Para más adelante:**`, `**Futuras versiones:**`, `**Próximamente:**`, `**Pospuesto:**` named no bucket, so
        their lines read as In, and `**Non-goals:**` read as Later: a Later line with a priority and an open story
        serving it passed. They are Later labels (any vN with N of 2 or more); Non-goals, Non-goals (explicitly) and
        No objetivos are Out labels."""
        self.base()
        for label in ("**Next release:**", "**Deferred:**", "**V2:**", "**V3:**", "**Backlog:**", "**Stretch:**",
                      "**Para más adelante:**", "**Futuras versiones:**", "**Próximamente:**", "**Pospuesto:**"):
            with self.subTest(label):
                self.prd(old="**Later:**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.prd(PRD.replace("**Later:**", label).replace("- [SC-010] Online", "- [SC-010] (could) Online"))
                self.backlog(BOOK_003='["SC-003", "SC-010"]')
                self.error_naming(self.doctor(), "SC-010", "puts in Later")
        for label in ("**Non-goals:**", "**Non-goals (explicitly):**", "**No objetivos:**"):
            with self.subTest(label):
                self.prd(old="**Out (explicitly):**", new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_003='["SC-003", "SC-020"]')
                self.error_naming(self.doctor(), "SC-020", "puts in Out")

    def test_PLAN_001_S1_r9_a_table_row_in_a_note_area_is_a_reference(self):
        """Breaker round 9 (ESC-838): a Changes table under `### Changes` or `**Changes:**` inside Scope, its rows
        starting with an id (`| SC-010 | moved from In to Later | 2030-01-10 |`, `| [SC-010] | …`, `| JRN-001 | …`), got
        "write it as a list item". In a note area a table body row whose first cell is an id is a reference too."""
        self.base()
        head = "| Id | Change | Date |\n|---|---|---|\n"
        for case, tail in (
            ("### Changes, an SC id", "\n### Changes\n" + head + "| SC-010 | moved from In to Later | 2030-01-10 |\n"),
            ("### Changes, a bracketed id", "\n### Changes\n" + head + "| [SC-010] | moved from In to Later | 2030-01-10 |\n"),
            ("**Changes:**, an SC id", "\n**Changes:**\n\n" + head + "| SC-010 | moved from In to Later | 2030-01-10 |\n"),
            ("### Cambios, a JRN id", "\n### Cambios\n" + head + "| JRN-001 | added the reminder step | 2030-01-12 |\n"),
        ):
            with self.subTest(case):
                self.prd(PRD + tail)
                out = self.doctor()
                self.no_complaint_naming(out, "list item")
                self.healthy(out)

    def test_PLAN_001_S1_r9_a_metric_written_as_a_list_item_is_an_error(self):
        """Breaker round 9 (ESC-839): `- [MET-001] Bookings made through the app — lots, soon` in place of the metrics
        table was never read: no target, date or how was asked for. A list item starting [MET-nnn] or MET-nnn is an
        error naming the id: a metric is a row of the metrics table: | MET-nnn | metric | target | by | how |."""
        self.base()
        table = ("| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                 "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # nobody serves MET-001: the error is the PRD's own
        for item in ("- [MET-001] Bookings made through the app — lots, soon\n",
                     "- MET-001 Bookings made through the app — lots, soon\n"):
            with self.subTest(item):
                self.prd(old=table, new=item)
                self.format_warning(self.doctor(), "docs/prd.md", "MET-001", "a metric is a row of the metrics table")

    def test_PLAN_001_S1_r9_a_metric_id_cell_with_emphasis_or_code_is_read(self):
        """Breaker round 9, part of ESC-839: a metrics row whose id cell is bold, italic or code (`| **MET-001** |`,
        `| _MET-001_ |`, `| `MET-001` |`) got "metric row without an id", and a story serving MET-001 was told the PRD
        doesn't define it. The id cell is read with bold, italics and backticks stripped."""
        self.base()
        row = "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |"
        for cell in ("**MET-001**", "__MET-001__", "_MET-001_", "*MET-001*", "`MET-001`"):
            with self.subTest(cell):
                self.prd(old=row, new=row.replace("| MET-001 |", f"| {cell} |"))
                self.backlog()
                self.healthy(self.doctor())
                self.prd(old=row, new=f"| {cell} | Bookings made through the app | lots | soon |  |")
                self.backlog(BOOK_001='["SC-001", "JRN-001"]')  # MET-001 unserved: a warning too
                self.format_warning(self.doctor(), "metric MET-001", "needs")

    def test_PLAN_001_S2_r9_serving_a_metric_written_as_a_list_item_says_what_to_write(self):
        """Breaker round 9 (ESC-839): a story serving MET-001, written as a list item instead of a table row, was told
        only that the PRD doesn't define it. The error adds the hint: a metric is a row of the metrics table."""
        self.base()
        table = ("| Id | Metric | Target | By | How it is measured |\n|---|---|---|---|---|\n"
                 "| MET-001 | Bookings made through the app | 30 a week | 2030-03-31 | one event per booking, weekly query |\n")
        self.prd(old=table, new="- [MET-001] Bookings made through the app — 30 a week by 2030-03-31, weekly query\n")
        self.error_naming(self.doctor(), "BOOK-001", "MET-001", "doesn't define", "a metric is a row of the metrics table")

    def test_PLAN_001_S1_r9_a_journey_inside_a_bucket_region_says_journeys_go_under_key_journeys(self):
        """Breaker round 9 (ESC-840): a `### Key journeys` subheading inside Scope, after the Out lines or between In and
        Later, with `- [JRN-001] …` under it, got "[JRN-001] is a malformed id: a scope line starts with [SC-nnn]". Inside
        a bucket region a line starting with a JRN id is an error that says journeys go under Key journeys, outside
        Scope."""
        self.base()
        jrn = ("## Key journeys\n- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → "
               "get the reminder (SC-001, SC-002)\n")
        moved = "### Key journeys\n- [JRN-001] Client: book — open → confirm (SC-001, SC-002)\n"
        for case, text in (("after the Out lines", PRD.replace(jrn, "") + "\n" + moved),
                           ("between In and Later", PRD.replace(jrn, "").replace("**Later:**", moved + "\n**Later:**"))):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.warning_naming(out, "JRN-001", "journeys go under Key journeys, outside Scope")
                self.no_complaint_naming(out, "malformed")

    def test_PLAN_001_S4_r9_a_short_sc_code_leaves_an_old_prd_off(self):
        """Breaker round 9 (ESC-841): an old PRD listing NIST controls as bullets (`- SC-8 transmission
        confidentiality`, `- SC-28 encryption at rest`) or a table code `| SC-1 | Shop client |` turned PRD-1 on, so
        every id-less line became an error. PRD-1 turns on only for a three-digit SC id (SC-nnn, SC_nnn) in a defining
        position, or any bracketed [SC-…]. ESC-870 replaced that rule: PRD-1 turns on only for a bracketed canonical id
        or a MET-nnn in a metrics table's Id column; these cases stay off under both."""
        self.backlog(BOOK_001=None, BOOK_002=None, BOOK_003=None)
        for case, text in (
            ("NIST controls as bullets", PRD_OLD + "\n## Requirements beyond features\n- SC-8 transmission confidentiality "
                                                   "(NIST 800-53) on every endpoint\n- SC-28 encryption at rest\n"),
            ("a table code", PRD_OLD.replace("## Scope", "## Users and jobs\n| Code | Who |\n|---|---|\n| SC-1 | Shop client "
                                                         "|\n\n## Scope")),
        ):
            with self.subTest(case):
                self.prd(text)
                out = self.doctor()
                self.assertEqual([e for e in errors_in(out) if "PRD-1" in e or "serves" in e], [], out)
                self.assertEqual(len([w for w in warnings_in(out) if "PRD-1 is off" in w]), 1, out)

    # ── Round 10 findings (breaker round 10), reproduced ──

    def test_PLAN_001_S1_r10_an_id_without_brackets_is_never_dropped_silently(self):
        """Breaker round 10 (ESC-842): an id written without brackets (`### JRN-002 — Owner sees the day`, a plain
        `JRN-002: …` line, a bold `**JRN-002** …` line under Key journeys, `### SC-004 (must) …` in Scope) was dropped
        without a word, so a journey or must line nobody serves passed. A closing check: every SC, JRN or MET token on a
        line in Scope, Key journeys or the metrics section is read as a definition or a reference, else it is an error
        naming the id and what to write (`[JRN-002] …`, a list item or a ### heading with the id in brackets; for a
        metric, the table row). Note areas, comments and fences are left out. Round 12 (ESC-1051) narrowed the check to
        an id that starts its line (the cases here); its message asks for the brackets, in words of its own."""
        self.base()
        jrn = "get the reminder (SC-001, SC-002)\n"
        for case, text, iid in (
            ("a ### heading", PRD.replace("## Key journeys\n", "## Key journeys\n### JRN-002 — Owner sees the day\n"
                                                               "open → list (SC-001)\n\n"), "JRN-002"),
            ("a plain line", PRD.replace(jrn, jrn + "\nJRN-002: Owner sees the day — open → list (SC-001)\n"), "JRN-002"),
            ("a bold id", PRD.replace(jrn, jrn + "\n**JRN-002** Owner: see the day's bookings — open → list (SC-001)\n"),
             "JRN-002"),
            ("a ### heading in Scope", PRD.replace("\n**Later:**", "\n### SC-004 (must) Owner sees bookings\n\n**Later:**"),
             "SC-004"),
        ):
            with self.subTest(case):
                self.prd(text)
                self.format_warning(self.doctor(), "docs/prd.md", iid, f"[{iid}]")  # the bracketed form to write
        with self.subTest("a plain line in the metrics section"):
            self.prd(old="| one event per booking, weekly query |\n",
                     new="| one event per booking, weekly query |\n\nMET-002: repeat clients, 40% by 2030-06-30\n")
            self.format_warning(self.doctor(), "docs/prd.md", "MET-002", "a metric is a row of the metrics table")

    def test_PLAN_001_S1_r10_ids_in_brackets_notes_and_comments_stay_fine(self):
        """Breaker round 10 (ESC-842), guards for the closing check: a ### heading with the journey id in brackets
        defines it; an id in a note area or a comment is no error; the filled template PRD and `**In (MVP):**` stay
        clean."""
        self.base()
        jrn = "get the reminder (SC-001, SC-002)\n"
        with self.subTest("a bracketed ### [JRN-002] heading defines JRN-002"):
            self.prd(old=jrn, new=jrn + "\n### [JRN-002] Owner sees the day — open → list (SC-001)\n")
            out = self.doctor()
            self.no_complaint_naming(out, "heading")
            self.error_naming(out, "journey JRN-002", "no story")
            self.backlog(BOOK_001='["SC-001", "JRN-001", "JRN-002", "MET-001"]')
            self.healthy(self.doctor())
            self.backlog()
        for case, text in (
            ("a note area in Scope", PRD.replace("\n**Later:**", "\n### Notes\n- JRN-001 and SC-010 may change next year.\n"
                                                                 "\n**Later:**")),
            ("a comment in Key journeys", PRD.replace(jrn, jrn + "<!-- JRN-002 Owner sees the day, draft -->\n")),
            ("a comment in Scope", PRD.replace("\n**Later:**", "\n<!-- SC-004 (must) Owner sees bookings -->\n\n**Later:**")),
        ):
            with self.subTest(case):
                self.prd(text)
                self.healthy(self.doctor())
        with self.subTest("the filled template PRD"):
            full = ((REPO / "skills/project-new/references/prd-template.md").read_text()
                    .replace("<Product>", "Shop")
                    .replace("| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |",
                             "| MET-001 | Bookings | 30 a week | 2030-03-31 | one event per booking |")
                    .replace("- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)",
                             "- [JRN-001] Client: book — open → pick → confirm (SC-001, SC-002)")
                    .replace("<capability> — for <user>", "Book — for the client")
                    .replace("<capability> — when: <the condition that brings it in>", "Pay — when: 100 bookings")
                    .replace("<capability> — why not now", "Branches — one shop")
                    .replace("Remove <capability>", "Remove the chair booking"))
            self.assertNotIn("<capability>", full, "fixture: every scope placeholder filled")
            self.prd(full)
            self.backlog(BOOK_003='["SC-001"]')  # the template has no SC-003
            self.healthy(self.doctor())

    def test_PLAN_001_S2_r10_a_bold_label_with_text_after_the_bold_is_read_or_refused(self):
        """Breaker round 10 (ESC-843): a bold label with text after the bold (`**Later** releases:`, `**Phase 2**
        features:`, `**Out** of scope:`, `**Not now** (v2):`, `**Won't have** (this time):`) was neither read as a
        label nor reported: the lines kept the bucket above, so an open story serving a Later line passed, or an Out
        line read as Later. In Scope a line (no list item) starting with a bold run holding no id is a label line when
        nothing but a colon follows the bold run or the line ends with a colon: if the bold text, a trailing colon
        stripped, is a bucket word, the line is that label and the text after is ignored; a note word is a note area;
        anything else is the unknown bucket label error with its ### hint. A bold lead-in followed by prose
        (`**Out of hours:** the page shows closed.`) is a paragraph in its region.
        Replaced by Leo's fail-safe decision (round 19, ESC-932) for the unknown labels: each stays one warning, and
        SC-010 (or SC-020) under it is loose: unserved, the ERROR "sits under no bucket label and no story serves it"."""
        self.base()
        for old, label, iid, bucket in (("**Later:**", "**Later** releases:", "SC-010", "Later"),
                                        ("**Later:**", "**Phase 2** features:", "SC-010", "Later"),
                                        ("**Out (explicitly):**", "**Out** of scope:", "SC-020", "Out")):
            with self.subTest(label):
                self.prd(old=old, new=label)
                self.backlog()
                self.healthy(self.doctor())
                self.backlog(BOOK_003=f'["SC-003", "{iid}"]')
                self.error_naming(self.doctor(), iid, f"puts in {bucket}")
        for old, label, name, iid in (("**Later:**", "**Not now** (v2):", "Not now", "SC-010"),
                                      ("**Later:**", "**Nice to have** (v2):", "Nice to have", "SC-010"),
                                      ("**Out (explicitly):**", "**Won't have** (this time):", "Won't have", "SC-020")):
            with self.subTest(label):
                self.prd(old=old, new=label)
                self.backlog()
                out = self.doctor()
                self.assertEqual(len([w for w in warnings_in(out) if w.startswith("docs/prd.md")
                                      and "under no bucket label" not in w]), 1, out)  # the loose id's own: ESC-932
                self.warning_naming(out, f'unknown bucket label "{name}', "### subheading")
                self.assert_loose(out, unserved=[iid])
        with self.subTest("guard: a bold lead-in with prose is a paragraph; alone on its line it is a label line"):
            self.prd(old="- [SC-003] (could)", new="**Out of hours:** the page shows closed.\n"
                                                   "- [SC-004] Refund on cancel — for the client\n- [SC-003] (could)")
            self.backlog()
            out = self.doctor()
            self.assertFalse([w for w in warnings_in(out) if "unknown bucket label" in w], out)
            self.warning_naming(out, "SC-004", "(must), (should) or (could)")  # still In
            self.error_naming(out, "SC-004", "no story")  # an In line with no priority counts as a must
            self.prd(old="- [SC-003] (could)", new="**Out of hours:**\n- [SC-004] Refund on cancel — for the client\n"
                                                   "- [SC-003] (could)")
            out = self.doctor()
            self.warning_naming(out, 'unknown bucket label "Out of hours', "### subheading")
            self.error_naming(out, "BOOK-003", "SC-003")  # an open story serving a line under an unknown label
        with self.subTest("guard: a bold note word with text after is a note area"):
            self.prd(PRD + "\n**Changes** since v1:\n- [SC-010] moved from In to Later on 2030-01-10\n")
            self.backlog()
            out = self.doctor()
            self.assertNotIn("twice", out)
            self.healthy(out)

    def test_PLAN_001_S1_r10_a_list_item_grouping_scope_lines_says_use_a_subheading(self):
        """Breaker round 10 (ESC-844): `- Client` with the scope lines nested under it got only "scope line without an
        id"; a thematic break (`* * *`) in a bucket region read as a scope line. The group item's error adds: if it
        groups the lines below, use a ### subheading; `* * *`, `- - -`, `---` and `___` are no scope lines."""
        self.base()
        grouped = (PRD.replace("**In (MVP):**\n", "**In (MVP):**\n- Client\n  ")
                   .replace("\n- [SC-002]", "\n  - [SC-002]").replace("\n- [SC-003]", "\n  - [SC-003]"))
        with self.subTest("- Client grouping the In lines"):
            self.prd(grouped)
            self.format_warning(self.doctor(), "without an id", "Client",
                                "if it groups the lines below, use a ### subheading")
        for rule in ("* * *", "- - -", "---", "___"):
            with self.subTest(rule):
                self.prd(PRD + f"\n{rule}\n")
                self.healthy(self.doctor())

    def test_PLAN_001_S1_r10_a_journey_names_every_sc_id_in_its_line(self):
        """Breaker round 10 (ESC-845): a journey ending `(see SC-010, SC-001, SC-002)` named nothing from that list
        when a word led it, so walking a Later line passed; `(SC-001 and SC-002)` read as one malformed id. Every SC
        id anywhere in a journey line counts as named."""
        self.base()
        old = "(SC-001, SC-002)"
        for case, new, words in (("see, a Later line", "(see SC-010, SC-001, SC-002)", ("JRN-001", "SC-010", "Later")),
                                 ("walks, an Out line", "(walks SC-020, SC-001)", ("JRN-001", "SC-020", "Out"))):
            with self.subTest(case):
                self.prd(old=old, new=new)
                self.format_warning(self.doctor(), *words)
        with self.subTest("SC-001 and SC-002"):
            self.prd(old=old, new="(SC-001 and SC-002)")
            out = self.doctor()
            self.no_complaint_naming(out, "malformed")
            self.healthy(out)


class PrdProcessTextTest(unittest.TestCase):
    """S6: the rule, the PRD template and the skills write and use the ids."""

    @staticmethod
    def text(rel: str) -> str:
        return (REPO / rel).read_text()

    @staticmethod
    def section(text: str, heading: str) -> str:
        """The text under a `## ` heading that starts with `heading`, up to the next `## ` heading."""
        m = re.search(rf"(?ms)^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text)
        return m.group(1) if m else ""

    def test_PLAN_001_S6_rules_toml_has_prd_1(self):
        rules = tomllib.loads(self.text("template/.keelokit/harness/rules.toml"))["rule"]
        prd = [r for r in rules if r.get("id") == "PRD-1"]
        self.assertEqual(len(prd), 1, "one PRD-1 rule")
        rule = prd[0]
        self.assertEqual(rule.get("level"), "MUST")
        self.assertIn("script:.keelokit/bin/doctor.py", rule.get("enforced_by", []))
        self.assertIn("ci:checks", rule.get("enforced_by", []))
        when = rule.get("when")
        self.assertIn("docs/prd.md", [when] if isinstance(when, str) else when or [])

    def test_PLAN_001_S6_the_prd_template_has_ids_journeys_and_three_buckets(self):
        text = self.text("skills/project-new/references/prd-template.md")
        metrics = self.section(text, "Success metrics")
        self.assertRegex(metrics, r"(?m)^\|\s*Id\s*\|", "Success metrics: a table whose first column is Id")
        self.assertIn("MET-", metrics)
        journeys = self.section(text, "Key journeys")
        self.assertIn("[JRN-", journeys)
        scope = self.section(text, "Scope")
        for heading in ("**In (MVP):**", "**Later:**", "**Out (explicitly):**"):
            self.assertIn(heading, scope)
        self.assertLess(scope.index("**In (MVP):**"), scope.index("**Later:**"))
        self.assertLess(scope.index("**Later:**"), scope.index("**Out (explicitly):**"))
        self.assertIn("[SC-", scope)
        self.assertIn("(must)", scope)

    def test_PLAN_001_S6_project_new_gate_2_shows_journeys_and_priorities(self):
        gate = self.section(self.text("skills/project-new/SKILL.md"), "2. Product")
        self.assertTrue(gate, "skills/project-new/SKILL.md has a '## 2. Product' section")
        self.assertRegex(gate, r"(?i)journey")
        self.assertRegex(gate, r"(?i)priorit|\bmust\b.*\bshould\b.*\bcould\b")

    def test_PLAN_001_S6_plan_intake_sends_wishes_to_later(self):
        text = self.text("skills/plan-intake/SKILL.md")
        self.assertRegex(text, r"Wish(?:es)?[^\n]*\bLater\b", "wishes go to the PRD's Later bucket, by name")

    def test_PLAN_001_S6_plan_backlog_writes_serves_orders_by_priority_and_instruments_metrics(self):
        text = self.text("skills/plan-backlog/SKILL.md")
        self.assertIn("serves", text)
        self.assertRegex(text, r"(?is)\bmust\b.{0,40}\bshould\b.{0,40}\bcould\b",
                         "waves ordered must before should before could")
        self.assertRegex(text, r"(?is)instrument.{0,200}metric|metric.{0,200}instrument",
                         "every metric measured in the product gets a story that instruments it")

    def test_PLAN_001_S6_backlog_readme_shows_serves_in_the_front_matter(self):
        text = self.text("template/backlog/README.md")
        block = re.search(r"(?s)```\n\+\+\+\n(.*?)\n\+\+\+\n```", text)
        self.assertTrue(block, "template/backlog/README.md has a front matter example")
        self.assertRegex(block.group(1), r"(?m)^serves\s*=\s*\[")


if __name__ == "__main__":
    unittest.main()
