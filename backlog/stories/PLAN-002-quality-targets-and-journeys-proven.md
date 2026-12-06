+++
id = "PLAN-002"
epic = "PLAN"
title = "Quality targets are asked, written with ids, and proven by tests; a finished journey is walked by one"
wave = 41
depends_on = ["PLAN-001"]
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", ".keelokit/critical.toml", "template/.keelokit/harness/rules.toml", "skills/plan-intake/", "skills/project-new/references/prd-template.md", "skills/build-story/SKILL.md", "skills/check-bugbash/SKILL.md", "skills/plan-backlog/SKILL.md", "references/dimensions.md", "agents/verifier.md", "template/backlog/README.md", "tests/test_doctor_quality.py", "tests/", "CHANGELOG.md", "docs/escapes.md", "backlog/stories/PLAN-002-quality-targets-and-journeys-proven.md"]
dimensions = ["dx", "docs", "logic", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
Non-functional requirements exist only at the story level: the `nfr` dimension asks for "timeouts, rate limits,
idempotency, multiple instances, performance budget on seeded volume", but no stage before it says what the
numbers are. The intake's question bank asks about regulation, budget, dates, integrations, residency and
platforms, and nothing about how many people use the product, how fast its main action must answer, how long it
may be down, how much data may be lost, how long data is kept, the accessibility level or who is told when it
breaks. A story then invents its own budget, or none.

Journeys (PLAN-001's `JRN-nnn`) are planned and served, but nothing proves that, once built, someone walked one
end to end: each story's scenarios pass on their own.

This story adds quality targets to the intake, with ids, and two proofs in the doctor: QUAL-1 (a done story's
tested quality targets are cited by test titles, as INV-1 does for invariants) and JRN-1 (a journey whose serving
stories are all done is cited by an active test title).

Format, in `docs/context/constraints.md`:

```markdown
## Quality targets
- [NFR-001] [MUST] The day's bookings list answers within 800 ms at p95 with 50 people using it at once — check: test (S1)
- [NFR-002] [MUST] At most 24 h of data can be lost, and service is back within 4 h — check: monitor (S1)
- [NFR-003] [SHOULD] Every screen meets WCAG 2.1 AA — check: review (S2)
```

`NFR-nnn` ids never change or get reused. A target needs a level (`[MUST]` or `[SHOULD]`), a number, and a
`check:` of `test` (a test proves it), `monitor` (an alert or a dashboard watches it in production) or `review`
(a person or agent judges it). A story lists the targets it can break: `nfrs = ["NFR-001"]`, and declares the
`nfr` dimension.

Does NOT do:
- Run load tests or set up monitors: `check: monitor` targets are named for `ship-setup` and the bug bash; the doctor
  only checks they are well formed.
- Compare with the trunk's copy in a pull request (as PLAN-001).
- Ask for a test of a `monitor` or `review` target.

## User story
As a founder, I want the intake to ask how big, how fast and how safe the product must be, and every story that can
break one of those numbers to prove it keeps it, so that "it works" also means it works with real use.

## Acceptance criteria
```gherkin
Scenario: [S1] The intake asks for quality targets and writes them
  Then the question bank has a Q block (volume now and in 12 months, peak at once, response time of the main action,
       availability and acceptable downtime, data that may be lost and time to restore, retention and deletion,
       accessibility level, who is told when it breaks and how fast) with what each answer must contain
  And context-format.md shows constraints.md's "Quality targets" in the NFR format above
  And the PRD template's "Requirements beyond features" points at the NFR ids

Scenario: [S2] Quality targets are well formed
  Given constraints.md defines NFR ids outside comments
  Then an id defined twice, a target without [MUST] or [SHOULD], without a digit, or without check: test|monitor|review
       is an error naming the id

Scenario: [S3] Stories list the targets they can break
  Then nfrs naming an id constraints.md doesn't define is an error
  And nfrs without the nfr dimension is an error
  And a check: test target that no story lists is a warning

Scenario: [S4] A done story proves its tested targets (QUAL-1)
  Given a done story lists NFR-001 with check: test
  Then no active test title citing NFR-001 is an error naming QUAL-1
  And a monitor or review target needs no test

Scenario: [S5] A finished journey is walked by a test (JRN-1)
  Given every story that serves JRN-001 is done, and at least one does
  Then no active test title citing JRN-001 is an error naming JRN-1
  And a journey with an open serving story needs nothing yet

Scenario: [S6] The build and the bug bash use the targets
  Then rules.toml has QUAL-1 and JRN-1
  And dimensions.md's nfr row and build-story's contract name each listed target with its check,
      and say the story that finishes a journey adds the end-to-end test titled with its JRN id
  And the verifier writes those tests, and check-bugbash's nfr lens walks each target
  And plan-backlog assigns every target to the stories that can break it
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| question bank and formats | unit | tests/test_doctor_quality.py |
| NFR parsing and its errors | unit | tests/test_doctor_quality.py |
| nfrs on stories | unit | tests/test_doctor_quality.py |
| QUAL-1 | unit | tests/test_doctor_quality.py |
| JRN-1 | unit | tests/test_doctor_quality.py |
| rule and skill text | unit | tests/test_doctor_quality.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, both doctor copies changed
alike, `## Unreleased` has the user-facing line, cold breaker rounds recorded below, `Story: PLAN-002` trailer on
the completing commit.

## Breaker rounds
- Round 1 · head 32c50a82ce2cd37565bf7dfbe12e52db844e00e5 · 4 findings: ESC-640, ESC-641, ESC-642, ESC-643, ESC-644 · fixed in d40b95e (tests), efaad23
  - MEDIUM: a commented-out JS/TS test (ESC-640) or a Python test that raises SkipTest (ESC-641) counted as a citation for QUAL-1 and JRN-1 (the shared test-title reader, so TRACE-1 and INV-1 gain the same fix). LOW: a pull request deleting every story skipped JRN-1 (ESC-642); a target with a malformed id or another list spelling passed silently (ESC-643); the first `check:` on a line was read instead of the trailing one (ESC-644).
  - Held: the target format, nfrs on stories, monitor and review targets need no test, skip decorators and `.skip` forms, the trunk's copy of serves and nfrs, INV-006, linear time, both copies alike, the skill text matches the doctor.
- Round 2 · head 232c0d2530b90970825273e16b177f06d019bb38 · 1 finding: ESC-645 · fixed in 92a3520 (tests), 2a76cbd
  - MEDIUM: round 1's comment stripper read a `/*` in a regex literal or JSX text as a comment and lost every test title after it (ESC-645); a comment now starts only at a token boundary and an unclosed `/*` hides nothing. The coordinator also took two low ones: a target in a fenced example counted as a definition (ESC-646); `Check:` in another case was not read (ESC-647).
  - Held: round 1's fixes, strings with `//`, `${…}` templates, the Python skip forms, nfrs shapes, the trailing check, linear time, both copies alike.
- Round 3 · head a59afea876dc9bb2321a2bc2b1f9a44b58db35c7 · 5 findings: ESC-648, ESC-649, ESC-1068, ESC-1069, ESC-1070 · fixed in 9f4bc10 (tests), eb54547
  - MEDIUM: a regex literal with an odd number of backticks threw the JS reader's string tracking out of step, so a commented-out title counted (ESC-648; the reader is now a line rule with no string tracking, and a comment after code on the same line is a known limit); malformed ids with a space or a dash, or under a subsection of Quality targets, passed silently (ESC-649). LOW: a Python test skipped by setUp, setUpClass, the module or a bare `skip()` counted (ESC-1068); an unclosed fence hid every target after it (ESC-1069); a source note like `(S1, S2)` passed the number rule (ESC-1070).
  - Held: INV-006 on every new error, both copies alike on 54 probes, linear time, ordinary JS files (globs, JSDoc, URLs, division, JSX), the Python raise forms, S2 to S5.
- Round 4 · head 1be7387d405080ce029e66827dd10d1654b45c15 · 4 findings: ESC-913, ESC-914, ESC-915, ESC-916 · fixed in 98fa47e (tests), 749b8d7
  - MEDIUM: a target written level first (`- [MUST] [NFR-001] …`) was dropped silently (ESC-913). LOW: targets written as a table were ignored (ESC-914); the digits of an id like `[GAP-003]` passed the number rule (ESC-915); `pytest.xfail`, skips in pytest and unittest setup hooks and an annotated `pytestmark` counted as active tests, and a parametrize case naming skip or xfail made a test inactive (ESC-916; decorators are now read with `ast`).
  - Held: INV-006 on QUAL-1 and JRN-1, real Playwright and Jest files read with no false error, linear time to 80k lines, no traceback, both copies alike.
- Round 5 · head b5cf40af459fc75c125c406e5cf21220f00cab0b · 5 findings: ESC-917, ESC-918, ESC-919, ESC-920 · fixed in fe5a5de (tests), 0f95220
  - MEDIUM: a class skipped with a class-level `pytestmark`, or a `setUp` that skips after `super().setUp()`, still proved its targets (ESC-917); a target under Quality targets not written as a list item was dropped silently (ESC-918; any line there with an NFR id that isn't a valid target is now an error saying to write it as a list item). LOW: a template literal holding a line that starts `/*` and a later `*/` hid the titles between them (ESC-919; a block comment counts only when its `*/` ends its line); the question bank told the intake to write an answer with no number as a target (ESC-920; it is a fact or a gap).
  - Held: INV-006 on QUAL-1 and JRN-1, both copies alike, linear time, no traceback, real Playwright and Jest files read with no false error.
  - Known limit, not fixed: a Jest `it.each` tagged template or Vitest `test.for` whose title is built from the table's cells is not read as citing the id; write the id in the title text.
- Round 6 · head 5c71d62fd0169b56db8b08ea081862b6ba664be0 · 4 findings: ESC-828, ESC-829, ESC-830, ESC-831 · fixed in c64f1b2 (tests), 495a2cf
  - MEDIUM: a `pytest.xfail` or `self.skipTest` after the first statement of a test still proved its target (ESC-828; any top-level skip counts, one inside an `if` or `try` doesn't). LOW: `asyncSetUp` and a skipping autouse fixture were missed (ESC-829); any method named `skip` (`self.player.skip()`) made a test inactive (ESC-830; only skips from pytest or unittest, read from the file's imports, count); a target wrapped onto a second line, or a note under it, gave an error naming the wrong fix (ESC-831; continuation lines belong to the target, sub-bullets are notes).
  - Held: INV-006, both copies alike, no traceback on odd shapes and ASTs, linear time, JSDoc and license headers read right, module and class `pytestmark` forms, natural constraints.md variants, JRN-1 once every serving story is done.
- Round 7 · head 496b67d1e07fc1c96ddcd21b5771c8a7323bc294 · 4 findings: ESC-832, ESC-833, ESC-834, ESC-835 · fixed in a39f922, 33f6425, 4b5a437 (tests), b548560
  - MEDIUM: targets grouped under a plain category bullet (`- Performance`) were read as notes, so they were never defined or checked (ESC-832; a sub-bullet is a note only under a target). LOW: a Python test file saved with a BOM lost its titles (ESC-833); a skip marker saved under a name, or a skipping fixture the test takes, still proved targets (ESC-834); a target wrapped onto an unindented next line got an error naming the wrong fix (ESC-835; lazy continuation lines belong to the target, but a line starting with an NFR id never does).
  - Held: NFR parsing on context-format's shape and its natural variants, `nfrs` on stories, QUAL-1 and JRN-1, INV-006, the JS reader on Playwright, Vitest, TSX, CRLF and BOM files, the Python reader's skip forms, linear time, no traceback.
- Round 8 · head 73273a14e2471cc09055dcba1a6a79c53ba2dfad · 3 findings: ESC-639, ESC-698, ESC-699 · fixed in 22e2095, 3b1e28a (tests), 71c4fd4
  - LOW: a target with `check: monitor, test` passed as monitor-only and needed no test (ESC-639; several checks may be joined, each must be known, and `test` among them needs a test); a target written as a sub-bullet of another target was read as a note (ESC-698; a sub-bullet starting with an NFR id is a target); a skip reached through `usefixtures`, a fixture chain, `pytestmark.append` or a skipped base TestCase in the same file still proved the target (ESC-699).
  - Held: NFR parsing on about 25 variants, `nfrs` on stories, QUAL-1, JRN-1, INV-006, the JS reader on 433 real Jest, Vitest and Playwright files, the Python reader on about 2,000 real pytest and unittest files, no traceback, linear time on realistic input, both copies alike.
- Round 9 · head 7b567605295903c5f002429e38747a970afcb8d0 · 1 finding: ESC-667 · fixed in 402e478 (tests), 7f77deb
  - LOW: a note line right under a target, with no blank line, was read into the target's `check:`, giving a false "needs check" error or, with a note naming `check: monitor`, a false QUAL-1 pass (ESC-667). A continuation line joins a target only until the target's text holds its `check:`; later lines are notes.
  - Held: NFR parsing on about 75 variants, `nfrs` on stories, QUAL-1, JRN-1, INV-006, the JS reader on 1,651 real Jest, Vitest and Playwright files against TypeScript's comment ranges, the Python reader on 2,335 real test files, no traceback, linear time on realistic sizes, both copies alike.
  - Known limit: thousands of skipping fixtures times thousands of classes in one file take quadratic time (1.4 s at 4,000 × 4,000); no real file is near that.
- Round 10 · head ff525f050b1091e686cb3a965ec3eebe955def4a · 1 finding: ESC-669 · fixed in a7aa907 (tests), 827e466
  - LOW: a check list that wrapped onto the next line lost its rest (`check: monitor,` then `test (S1)` read as monitor, so QUAL-1 passed with no test), and a wrap right after `check:` gave a false "needs check" error (ESC-669). A line joins a target while the target has no `check:` or its check list ends at `check:` or a joiner (`,` `and` `y` `&` `/` `+`); `&` also joins checks within a line.
  - Held: 36 further constraints.md variants, the Python reader against what pytest really runs on 960 generated files with 0 mismatches and on 2,863 real test files with no traceback, `nfrs`, QUAL-1, JRN-1, INV-006, linear time to 80k lines, both copies alike.
- Round 11 · head 34988d2c4e83bf1474eea4cea14d3b98bd99c0aa · 1 finding: ESC-846 · fixed in 8e82b24 (tests), c51b54d
  - LOW: a check list hard-wrapped before its joiner (`check: monitor` then `and test (S1)`) lost its rest, so QUAL-1 passed with no test (ESC-846). A next line whose first word is a joiner continues the check list while no source note follows the last `check:`; words that are not checks are an error.
  - Held: 20 natural constraints.md variants, `nfrs` shapes, INV-006, 4,648 real Python and JS/TS test files with no traceback and no copy divergence, linear NFR parsing, direct, imported, aliased, fixture and base-class skips.
  - Known limit: a saved skip mark reused as `pytestmark = name`, in a pytestmark list or called as `@name(reason=…)` reads as active (seen 0 times in about 2,900 real files).
- Round 12 · head f6d437db3739eaf4cdee2136ed44288da8ae8411 · 2 findings: ESC-847, ESC-848 · fixed in fc83014 (tests), 28f4ae2
  - LOW: a bracketed note inside a check list (`check: monitor (Grafana p95 alert) and test (S1)`) dropped the rest of the list, so QUAL-1 went silent (ESC-847; the check list now runs to the end of the target's text, a source note such as `(S1)`, `(S1; S2)` or `(Q03)` ends it, other brackets are skipped, and every remaining word must be a known check); a skipping fixture applied by `pytestmark = pytest.mark.usefixtures(...)` left its tests active (ESC-848).
  - Held: the story's changes identical in both copies, 2,002 real Python test files (45,040 tests) and 435 JS/TS files with every dropped title explained, NFR wraps before and after joiners, CRLF, Spanish `y`, malformed `nfrs` with no traceback, linear time on 80k-line inputs.
- Round 13 · head 848353cce798171401ce350248dfef485f8f7c7e · 1 finding: ESC-1050 · fixed in 24560c1 (tests), ab14198
  - LOW: a short uppercase bracket inside a check list (`monitor (P1) and test (S1)`, `review (Q4) + test (S2)`, per-check sources `monitor (S1), test (S2)`) was taken for the source note and ended the list, so QUAL-1 stayed silent (ESC-1050). Brackets are dropped from the check words wherever they sit, so every word after one is read and must be a known check; at a line end only a source-note bracket finishes the list for continuation.
  - Held: about 45 more NFR variants, linear time up to 32k targets and a line with 32k bracket groups, 1,313 real JS/TS files against TypeScript's comment ranges with 0 mismatches, 2,937 real Python test files with no traceback, INV-006, both copies alike.
  - Known limit: a subclass that overrides a base class's skipping setUp still reads as skipped (a false error; seen 0 times in 2,937 real files).
- Round 14 · head 9118512a441f9fae79d20c9746c89a09dcc9aa28 · 2 findings: ESC-1055, ESC-1056 · ESC-1056 fixed in b416ed2 (tests), 8b7f693; ESC-1055 fixed in 32fa33b (tests), cd0d7ce
  - MEDIUM: a JS/TS test marked `test.fixme`, `test.describe.fixme`, an in-body `test.fail()` or Vitest's `skipIf` still cites its id, so JRN-1 and QUAL-1 pass on a test that never runs (ESC-1055). Its tests need skip and only calls as fixture text in tests/test_doctor_quality.py, which QA-4 blocked until Leo registered that file in .keelokit/guard-allow.toml (723ac6c). The JS reader now matches brackets from each test or describe call: a skipped, fixme, todo or skipIf test or describe, `xit`/`xtest`/`xdescribe`, or a top-level `test.skip`/`test.fixme`/`test.fail` in the body makes its titles inactive; `.runIf` and `.only` stay active.
  - LOW: a check list hard-wrapped at a bracket lost its rest (`check: monitor` then `(Grafana p95 alert) and test (S1)`; `monitor (S1)` then `and test (S2)`; a wrap inside a bracket) (ESC-1056). A line starting with `(`, or with a joiner and a lone known check, continues the list, and an open bracket continues until it closes; after the first note line every later line is a note.
  - Held: about 50 more constraints.md variants, `nfrs` and citation matching, both copies alike, no traceback, the 135 quality tests.
- Round 15 · head 60c884bd2642e38a9fce7d7584c8146bcaa2b357 · 2 findings: ESC-880, ESC-881 · fixed in f159386 (tests), cd0d7ce
  - LOW: a skipping fixture made with `@pytest_asyncio.fixture` left its test active (ESC-880; `pytest_asyncio.fixture`, its aliases and imported names are fixtures like `pytest.fixture`); a no-break space after `check:`, before the source note or at the line's end gave a false "needs check" error (ESC-881; it counts as a space).
  - Held: about 60 constraints.md variants including the intake's own shape, `nfrs` shapes, QUAL-1 and JRN-1 with INV-006, 2,425 real Python files against the base reader, a Playwright file with JSDoc and block comments, linear time, both copies alike.
  - Known limit: a `test.skip()` called at the top level of a describe body, in a `beforeEach` or at file level leaves those titles active, though Playwright skips them.
- Round 16 · head 67188cd01f47ec0ba463c9b7e1b04c623a20661c · 2 findings: ESC-882, ESC-883 · fixed in 7ed689a (tests), e6036d9
  - MEDIUM: Vitest's in-body skip (`(ctx) => { ctx.skip() }`, `({ skip }) => { skip() }`) and Mocha's `this.skip()` left the title active (ESC-882; a top-level call of the context's skip makes it inactive, like `test.skip()`). LOW: a `skipIf` condition nested two deep was not tied to its block (ESC-883; skipIf, runIf, each and for arguments are matched by bracket depth).
  - Held: the new JS reader against the old on 1,553 real files (Playwright, cal.com, Excalidraw, Supabase studio, Jest, Vitest, TanStack Query) drops no really active title, linear on a 4 MB file and 32,000 nested describes, 21 constraints.md variants, both copies alike.
- Round 17 · head 0648b2f71c6a59425eec08ef068a35120956e6aa · 2 findings: ESC-884, ESC-885 · fixed in 28ab9d2 (tests), 98275a6
  - LOW: Vitest `test.for`/`describe.for` and `.sequential` titles never counted, even with the id in the title (ESC-884); Mocha's `context.skip`/`xcontext` and Vitest's `suite.skip` left their titles active (ESC-885). The JS reader now has one alias table: describe (`describe`, `context`, `suite`), test (`test`, `it`, `specify`), their x-forms, and every modifier with whether it takes arguments and whether it switches the test off (`skip`, `todo`, `fixme`, `skipIf`, `fails`, `failing`, `fail`).
  - Held: the JS reader against the base on 844 real files with every dropped title explained, JSX, generics and regex braces, the Python reader on 2,786 real files, 28 more NFR variants, malformed `nfrs`, INV-006, both copies alike.
- Round 18 · head ee30046a10fd4ec2507ef77d4d911e166509cc09 · 2 findings: ESC-886, ESC-887 · fixed in 88892e6 (tests), 33dd3be
  - MEDIUM: a test with no callback (`it('NFR-001 …');`, Mocha pending, Vitest todo) counted as proof though it never runs (ESC-886; a test call with no function is inactive). LOW: an options object switching a test off (`{ skip: true }`, `{ todo: true }`, `{ fails: true }`, node:test's `{ skip: 'reason' }`) counted (ESC-887; `skip`, `todo` or `fails` with any value but literal `false` makes it inactive).
  - Held: both copies gave the same titles on 1,266 real files, every title dropped against the base explained, `context`, `suite` and `specify` as ordinary names (Koa, Playwright) invent or lose nothing, about 40 constraints.md variants, INV-006, linear at 4 MB and 64k titles.
- Round 19 · head 8b3e715df1e40d12c53669ec238bee52fb3b03bc · 2 findings: ESC-888, ESC-889 · fixed in 7721f98 (tests), 8df4063
  - LOW: a check note holding nested brackets (`check: monitor (backup alert (daily))`) left the inner bracket in the check words, so a real check read as unknown (ESC-888; bracketed groups are dropped at any depth, in one linear pass). LOW: a `check:` inside the target's own text (`Health check: GET /health …`) cut the target short and hid the real `— check:` on the next line (ESC-889; a `check:` counts only when its next word is a known check or it ends the line; one whose plain-text check ends in a source note still ends the target, so a later note can't hide the error).
  - Held: 6,305 real JS/TS files and 3,772 Python files with both copies alike, about 100 NFR variants, linear time (80k nested brackets in 0.25 s).
- Round 20 · head dbef99710003b94030c35cd8781d8b9071923e2d · 4 findings: ESC-890, ESC-891, ESC-892, ESC-893 · fixed in c382f35 (tests), 0c9aef9
  - MEDIUM, a regression from ESC-889: a misspelled check (`— check: tests`, `monitoring`, `e2e`) with a note under it holding `check: monitor` read as monitor, reopening ESC-667 (ESC-890; a dash-led `— check:` is always the target's check whatever word follows, the first one wins, and it ends the target's text). LOW: a plain `Uptime check: monitor …` before a dash-led check cut the number off, and `Smoke check: test …` hid a dash-led check on the next line (ESC-891; a plain `check:` counts only when the target has no dash-led check). LOW: a check list made only of brackets did not go on to the next line (ESC-892). LOW: Markdown emphasis around `check:` or its words gave a false "needs check" (ESC-893; emphasis is ignored, an underscore inside a word is not emphasis).
  - Held: about 600 target variants against 8b3e715 with every difference explained, nested brackets, sourced plain checks, joiner and `(` continuations, both copies byte-identical, linear time (the old quadratic split over dropped bracket groups is fixed too).
  - Known limit: `check:check:…` repeated thousands of times on one line is quadratic; no real file has that shape.
- Round 21 · head b30de24ce3ad4b50f1c26a784433d43971086c8e · 4 findings: ESC-897, ESC-898, ESC-899, ESC-1058 · fixed in 8db93d5 (tests), 9e8fb5b
  - MEDIUM: ESC-890 stayed open with the ASCII stand-in `--` (and `&mdash;`): `-- check: tests` with a note holding `check: monitor` read as monitor (ESC-897; `--`, `&mdash;`, `&ndash;`, em and en dash and a spaced hyphen all lead a check). LOW: a `check:` inside a bracketed note or a struck-out old check (`~~— check: monitor~~`) won or cut the list short (ESC-898; groups at any depth and strikethrough are dropped before checks are looked for, and an unclosed group runs to the end of the target). LOW: a spaced hyphen in prose (`idempotent - check: no double charge … — check: test`) hijacked the real check (ESC-899; the first dash-led check with a known word wins, and with none the target errors). LOW: `check: (TBD)` pulled in a note under it, reopening the ESC-667 shape for plain checks (ESC-1058; only a dash-led empty list continues).
  - Held: the ESC-890 shapes with em dash, en dash and spaced hyphen, ESC-891 and ESC-889 one-liners, the ESC-667 note line, ESC-888 nested brackets, round 19's sourced plain check, ESC-893 emphasis, joiner and `(` continuations, both copies identical, linear time.

- Round 22 · head feea67559ae94d6295f24405ff3458bae7b8ab93 · 3 findings: ESC-1061, ESC-1062, ESC-1063 · fixed in 7f78d34 (tests), c825398
  - HIGH, a regression from ESC-899: "the first dash-led check with a known word wins" let a note under the target (`— check: monitor`) stand in for a misspelled or placeholder check (`tests`, `TBD`, `(TBD)`, `...`), so a missing test passed silently (ESC-1061). MEDIUM: the wrapped prose shape (`idempotent -- check: no double charge` then `— check: test`) gave a false "needs a number" naming the wrong fix (ESC-1062). Leo's decision (in chat, 2026-12-05), after twenty-two rounds of edge cases in free-text check parsing: fail-safe, when in doubt, error. Every dash-led check in the target must name test, monitor or review, or the target gets the needs-check error naming that check with the hint "write the check once, as '— check: test|monitor|review'"; a note never supplies the check; several known dash-led checks are their union (ESC-1063); a plain `check:` is the fallback only with no dash-led check; the number is read from the whole target text. The ESC-899 r21 tests were updated to the fail-safe verdict.
  - Held: both copies identical, linear to 80k lines, ESC-897 separators with a note, ESC-898 struck check then a new one, ESC-1058, brackets wrapping across lines, plain `check:` line ends read from the raw line, `--` and en dashes in prose ranges. Struck-out numbers and dash characters outside ESC-897 are recorded under Known limits.
- Round 23 · head 79251662997eb5ba16bb1c2ef5c1beca4c7491ac · 2 findings: ESC-921, ESC-922 · fixed in 77cdd90 (tests), c8b0948
  - MEDIUM, a regression from ESC-1062: a number inside a bracketed note after the check (`— check: test (e2e)`, `(p95)`, `(k6)`, `(see ADR-7)`, `(Stripe webhook retried 3x)`) or in struck text satisfied the number rule, so targets with no threshold passed (ESC-921; brackets at any depth, struck text and known check lists are blanked before the number is read; an unknown list is left, since its target errors anyway). MEDIUM: a plain `Check: TBD` let a note line under the target supply the check through a dash-led `— check: monitor` (ESC-922; once the target holds a plain `check:`, a following line joins only if it starts with `— check:`). The struck-numbers Known limit is gone.
  - Held: no false error on canonical targets (`— check: test (S1)`, `**test**`, `(S1, S2)`, the context-format.md examples), joined checks (`test and monitor`, `test, monitor (S2)`), common wrappings, misspelled, empty, struck, bracketed and quoted checks all error, ESC-889 and ESC-891 shapes, both copies byte-identical, linear time.
- Round 24 · head 914dce940ef05fcea43027f340be370ec19cd82a · 3 findings: ESC-923, ESC-924, ESC-925 · fixed in a9cfccf (tests), 8888063
  - HIGH, a regression from ESC-922: a counted plain check that wraps (`Check: monitor,` / `test (S1)`, `check: monitor` / `and test (S1)`, `; check:` / `test (S1)`) lost its second line, so the test went unrequired (ESC-923; the join limit applies only to an uncounted plain `check:`, one whose next word is not a known check and that does not end the line on the raw text; a counted one wraps by every continuation rule, as dash-led checks do). MEDIUM: the hard-wrapped `Health check: GET … for every` / `region — check: monitor (S1)` is ambiguous and stays the needs-check error under the fail-safe rule, but the message now names the plain check it stopped at and says to start the next line with '— check:' or keep the check on the first line (ESC-924). LOW: numeric dash entities, `<del>`/`<s>` text and footnote markers no longer supply the number, `&#8212;`/`&#x2014;` lead a check, and a number only inside brackets is named as not counting (ESC-925).
  - Held: about 40 canonical one-liners with no false error, bracketed, struck and check-list numbers give "needs a number", unknown lists give the needs-check error, the JS/TS and Python title readers on about 30 shapes and the JRN-1 and QUAL-1 lookups unchanged since round 21, the quality-target helpers used by nothing else, both copies identical, linear to 80k.
- Round 25 · head ba7b1a7abcec67bae61ff813170262883a28e7d3 · 4 findings: ESC-926, ESC-927, ESC-928, ESC-929 · fixed in 8c3ca50 (tests), 5a17617
  - MEDIUM (message only): the ESC-924 hint was missing when the dash-led check sat more than one line below an uncounted plain check, so a three-line wrap got the generic error (ESC-926; the hint shows however many lines down). LOW: `~~…~~` wrapped across lines still supplied the number (ESC-927); id-shaped tokens (`ESC-012`, `BOOK-004`) and bare URLs supplied the digit (ESC-928); an unclosed `<s>` before a later pair hid a real number (ESC-929; struck tags are blanked only as matched pairs, a closing tag pairing with the nearest open one before it). A counted plain check replaced by a later dash-led line (ESC-891) is recorded under Known limits.
  - Held: about 17,000 hard wraps (widths 40–110, three indents, five dash forms and the plain form) of eight canonical targets with no error and the same verdict as 7925166, round 24's counted plain wraps, uncounted checks all erroring, 40,000 fuzzed targets with no crash or copy disagreement, linear to 80k. The escapes rows this story adds hold no `<` or `&`, which the append-only check refuses.
- Round 26 · head 25d4155d247f734ad4778ae0a7144a78134b1b05 · 4 findings: ESC-937, ESC-938, ESC-939, ESC-1071 · fixed in 1571f34 (tests), 9b9a5f2
  - MEDIUM, a regression from ESC-928: any letters-dash-digits token was blanked, so `AES-256`, `RSA-2048`, `N-2 OS versions`, `iOS-15` and `RPO-15` lost a real threshold and plain targets errored (ESC-937; only ids with a Keelokit prefix or a backlog story's epic are blanked). MEDIUM, a regression: a URL ran past a closing struck tag, so a struck old threshold counted again (ESC-938; a link ends at whitespace or `<`). LOW: `<sup>` footnotes and `www.` or `ftp://` links supplied the digit (ESC-939). The message now says ids and links do not count when they held the only digits (ESC-1071).
  - Held: `HTTP-2`, `ISO-8601`, `TLS-1.3`, `IPv6`, `p95`, `SLA-99.9%`, `WCAG-2.1`, `5-minute`, `24-hour`, `1-in-1000`, `2-3 s`, `Mon-Fri 9-17` keep their thresholds, bracketed URLs, comments, entities and `[^1]` give "needs a number", matched-pair struck tags hide only struck text, 20,000 fuzzed targets with no crash or copy disagreement, linear to 80k.
- Round 27 · head ef1259606f216fc9bedf3f8c73141b9f6d979bbb · clean
  - Held: the round 26 thresholds (AES-256, SHA-256, RSA-2048, N-2, iOS-15, RPO-15, max-3, HTTP-2, SLA-99.9%) pass with no colliding epic; ESC-012, ADR-12 and story ids error with the ESC-1071 message; links end at whitespace or `<`; malformed story files never crash; about 45 regression shapes from rounds 19–25 with every verdict change an intended fix; 2,500 fuzzed targets identical in both copies; linear time.
  - Seen, not findings (round 26's own trade-off, recorded under Known limits): a story epic spelled like a technology token hides that token's number, and an external tracker id outside brackets supplies the digit.

## Known limits
- Dash characters other than those of ESC-897 and ESC-925 are not read as separators before `check:`: `―` (U+2015),
  `−` (U+2212), `‐` (U+2010), or a dash followed by a narrow no-break space (U+202F). A check after one of them is
  plain text, not a dash-led check.
- Under ESC-891, a counted plain `check: test` followed by a dash-led `— check:` on a continuation line is replaced
  by the dash-led check, not joined with it: `Pages load within 800 ms; check: test` with `— check: monitor (S1)` on
  the next line reads monitor, so QUAL-1 does not require a test.
- Under ESC-939, only URLs starting with `http://`, `https://`, `ftp://` or `www.` are blanked before the number is
  read. A bare domain with no scheme or `www.` (`example.com/v2`) is plain text and can still supply a digit:
  `Uptime is high, see example.com/v2` passes the number rule.
- Under ESC-937, a letters-dash-digits token whose prefix is a story epic of the project counts as an id, so its
  digits are not a threshold: with an epic `IOS`, `runs on iOS-15 and later` has no number. Epics map to PRD features,
  so such a collision is unusual.
- Under ESC-937, an external tracker id outside brackets (`JIRA-123`, `LIN-42`, `RFC-3339`) is not a known id and can
  supply the digit, since it cannot be told apart from `AES-256` or `RPO-15` by shape. Put tracker ids in brackets.
