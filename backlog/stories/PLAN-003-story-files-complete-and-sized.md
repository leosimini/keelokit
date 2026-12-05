+++
id = "PLAN-003"
epic = "PLAN"
title = "An open story has every section a builder needs, and one too big for a session is flagged"
wave = 42
depends_on = []
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", ".keelokit/critical.toml", "template/.keelokit/harness/rules.toml", "skills/plan-backlog/SKILL.md", "template/backlog/README.md", "tests/test_doctor_story_shape.py", "tests/", "CHANGELOG.md", "docs/escapes.md", "backlog/stories/PLAN-003-story-files-complete-and-sized.md"]
dimensions = ["dx", "docs", "logic", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
`plan-backlog` says a story's body has five sections in order (Context with a "Does NOT do" list, User story,
Acceptance criteria, Testable units, Definition of done) and is "sized to one focused session". The doctor only
checks that the acceptance criteria have scenario ids. A story without its "Does NOT do" list, or without testable
units, reaches the builder, who then decides its limits alone; a story with twenty scenarios and fifteen paths is
two or three sessions and fails half-way.

This story adds STORY-1: an open story (not done, not an upkeep story) has the five sections and a "Does NOT do"
list, by heading, in English or Spanish. And a warning when a story looks bigger than one session.

Headings, case and accents ignored: `## Context` / `## Contexto`; `## User story` / `## Historia de usuario`;
`## Acceptance criteria` / `## Criterios de aceptación`; `## Testable units` / `## Unidades testeables`;
`## Definition of done` / `## Definición de terminado`. The "Does NOT do" list is a line in the Context section
starting with `Does NOT do` or `No hace` and followed by a colon or the end of the line (case ignored, a bold
or list marker allowed before it).

Does NOT do:
- Judge the quality of a section (that is PLAN-004's backlog auditor).
- Check done stories: they were built before the rule and stay as they are.
- Estimate in points or hours: the size warning is a heuristic, not an estimate.

## User story
As a builder agent, I want every story I take to say its limits, its testable units and its definition of done,
and to fit one session, so that I don't invent the scope or run out of room half-way.

## Acceptance criteria
```gherkin
Scenario: [S1] An open story needs its five sections
  Given a story that is not done and not an upkeep story
  Then each missing section is named in one error for that story (STORY-1)
  And the Spanish headings count the same as the English ones

Scenario: [S2] The Context says what the story does not do
  Given an open story whose Context has no "Does NOT do" or "No hace" line
  Then it is an error, and a line in another section doesn't count

Scenario: [S3] Done and upkeep stories are not judged
  Given a story done on the trunk, or a valid upkeep story, without those sections
  Then STORY-1 says nothing about it

Scenario: [S4] A story too big for a session is flagged
  Given an open story with more than 12 scenarios, or more than 10 entries in touches
  Then it is a warning that suggests splitting it, never an error

Scenario: [S5] The rule ships
  Then rules.toml has STORY-1 (MUST, enforced by the doctor and CI, when backlog/stories exists)
  And plan-backlog and template/backlog/README.md say the sections are checked and the size limits
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| sections of an open story | unit | tests/test_doctor_story_shape.py |
| the Does NOT do line | unit | tests/test_doctor_story_shape.py |
| done and upkeep stories | unit | tests/test_doctor_story_shape.py |
| size warning | unit | tests/test_doctor_story_shape.py |
| rule and skill text | unit | tests/test_doctor_story_shape.py |

## Definition of done
`scripts/verify.sh` green (this repo's own open stories pass STORY-1), every scenario covered by a test titled with
its id, both doctor copies changed alike, `## Unreleased` has the user-facing line, cold breaker rounds recorded
below, `Story: PLAN-003` trailer on the completing commit.

## Breaker rounds
- Round 1 · head 583e52ab3bbff2e7850356e79a7e6d5bc7319a2a · 6 findings: ESC-630, ESC-631, ESC-632, ESC-633, ESC-634, ESC-635 · fixed in 6af5608 (tests), 42de716
  - MEDIUM: the heading pattern took time with the square of a long heading line (ESC-630); a Does NOT do line inside a fence counted (ESC-631); HTML comments counted (ESC-632). LOW: fences ignored their character and length (ESC-633); list, quote and subheading forms of Does NOT do were refused (ESC-634); a `###` heading named a section (ESC-635). The reviewer's ESC-636 (the error names the accepted form) fixed in the same commit.
  - Held: valid EN/ES stories in any case or Unicode form, CRLF, done and upkeep stories, shallow clones as warnings, the size thresholds, INV-006 on every probe, both copies alike, no traceback on NUL, 100k fences or a 5 MB body.
- Round 2 · head 7f55ba409c6b84fb60d7ef7ede92b701b0e595dc · 4 findings: ESC-670, ESC-671, ESC-672, ESC-673 · fixed in 0c4f8a4 (tests), f1aea2f
  - MEDIUM: a fence opened inside a list item or a quote hid the headings after it (ESC-670). LOW: comment marks inside a code span hid sections (ESC-671); a heading or Does NOT do line after a tab, an NBSP or 4 spaces counted, and U+2028 split lines (ESC-672); scenarios inside a comment counted toward the size warning (ESC-673). The pre-existing quadratic scenario pattern on blank lines (ESC-674) fixed in the same commit.
  - Held: round 1's fixes, EN/ES headings, done and upkeep stories, the thresholds, INV-006, both copies alike.
- Round 3 · head 5be29dfb4d5d1733844b218e826793f7c08a8113 · 2 findings: ESC-675, ESC-676 · fixed in 87da3a3 (tests), 09a95f3
  - LOW: underscore emphasis around the Does NOT do label was refused (ESC-675); a Spanish sentence starting "No hace falta" passed for the list, so the label now needs a colon or the end of the line (ESC-676).
  - Held: round 1 and 2's fixes, fences in lists and quotes, code spans, CRLF, done and upkeep stories, the thresholds, INV-006, linear time on 40 MB inputs, both copies alike, TRACE-1 unchanged.
- Round 4 · head 9be5bb3e877e17fb5e725d0433c233195996f321 · 2 findings: ESC-677, ESC-678 · fixed in 6feb0ad (tests), 35b9048
  - LOW: a `<!--` starting a line and never closed hid the rest of the story from a reader while the doctor counted every section (ESC-677; now an error naming its line); a Does NOT do label nested 4 spaces under a list item was read as code (ESC-678).
  - Held: about 50 label and heading forms, both copies identical by AST and end to end, INV-006, the size warning stays a warning, TRACE-1's scenario pattern unchanged on 300k fuzzed inputs, linear time up to 16 MB.
- Round 5 · head 49ad84a51761f161c0a896ac4cd67b654f1a2630 · 2 findings: ESC-679, ESC-690 · fixed in 0cf175c (tests), 221379e
  - LOW: a "Does NOT do:" paragraph indented 4 spaces as a list item's continuation was read as code (ESC-679); a code span wrapped across two lines shifted the backtick pairing and turned a later `` `<!--` `` into a comment (ESC-690). Both were false errors, never false passes.
  - Held: about 38 label and heading forms, about 10 broken forms caught, done and upkeep stories, the size thresholds at 12/10, INV-006, the unclosed-comment line number, linear time to 4 MB, both copies alike, TRACE-1 unchanged.
- Round 6 · head 65a8e58540f830b5cc91c14b903c205d6c3a4a70 · 3 findings: ESC-691, ESC-692, ESC-693 · fixed in 20071f7 (tests), 796b6ec
  - MEDIUM: a stray backtick before a line starting `<!--` kept that comment block from hiding the label, and an unclosed one from being reported (ESC-691). LOW: comment marks inside fenced or indented code paired with a comment outside it (ESC-692); a fence at column 0 did not end an open list (ESC-693). The reader now parses blocks first (fences, comment blocks, indented code, headings, lists, paragraphs) and inlines only inside paragraphs, as CommonMark does.
  - Held: this repo's 62 stories under 24 editor variations, the broken forms caught, INV-006, both copies alike, no traceback on 200k fuzz inputs, linear time, TRACE-1's scenario pattern unchanged.
- Round 7 · head f7fe4b26320a63bf58ce943bbef3a9b83052d478 · 1 finding: ESC-660 · fixed in 3a5dbb9 (tests), 8ded9fa
  - LOW: a comment opened on a list-marker line (`- <!-- draft`) with a blank line inside was read as inline text, so a Does NOT do line hidden in it counted (ESC-660). A comment opening after list or quote markers is now a comment block, as at the margin.
  - Held: this repo's 65 stories match a pandoc-GFM reading, about 2,000 editor variations, fences as GFM closes them, the label forms, the size thresholds at 12/13, INV-006, both copies alike, no traceback on 200k random inputs, linear time, TRACE-1's scenario pattern unchanged on 300k fuzzed strings.
- Round 8 · head 7c8d9b88c6c776e03afe2b66b9c9fa6f1f2e301d · 2 findings: ESC-661, ESC-662 · fixed in 3355fa6, b58de11 (tests), 5f9f610
  - LOW: a comment opened inside a list item or a quote ran to the next `-->`, past the end of its container, so a later closed comment produced a false "missing" error (ESC-661), and a label shown only as code in a quoted fence counted (ESC-662). A comment in a container now ends where its container ends, as in CommonMark, and an unclosed one hides only the rest of it.
  - Held: linear time and memory to 16 MB, no traceback or copy divergence over 60k fuzzed bodies, this repo's 62 passing open stories under seven editor variations, TRACE-1's scenario pattern unchanged, INV-006.
- Round 9 · head 317cc80e2b181281cd72c10c9855a7382ccfc747 · 1 finding: ESC-663 · fixed in 8cf0f46 (tests), 858b976
  - MEDIUM: indentation counted spaces only, so a tab-indented line inside a list item's fence closed the fence and its code was read as Markdown, a false error and a false pass (ESC-663). One helper now measures every indent, a tab going to the next multiple of 4 as in CommonMark.
  - Held: both copies alike, INV-006, TRACE-1's scenario pattern unchanged on 200k strings, linear time on 11 pathological shapes, no false pass from decoy labels in fences, comments, indented code or other sections over 600 fuzzed runs, the size warning's counts, this repo's stories.
  - Known limit: a Does NOT do label alone on a line inside a code span wrapped over several lines still counts; a writer produces that only on purpose.
- Round 10 · head 44ab5e2d53299a09e02fc6cdf19c1b73fa02e64b · 1 finding: ESC-615 · fixed in 2aafc68 (tests), 232d39c
  - LOW: emphasis inside the label (`Does **NOT** do:`, `No _hace_:`) renders as the label but was reported missing (ESC-615). Emphasis marks inside the phrase are now ignored.
  - Held: about 5,000 generated bodies against pandoc GFM with no false pass, this repo's 65 stories and 20 editor rewrites of them, 100k random strings with no exception and both copies alike, linear time on 22 pathological shapes, TRACE-1's scenario pattern unchanged on 500k strings, the size boundaries, INV-006.
- Round 11 · head aa22f3354f1881cb8ec59454474406f03498fa4d · 1 finding: ESC-665 · fixed in ffa4ae8 (tests), 0535dd0
  - LOW: extra spaces, a tab or an NBSP between the label's words (`Does  NOT do:`) rendered as the label but were reported missing (ESC-665). Any run of them now counts as one space, as heading names are normalised.
  - Held: this repo's 65 stories match a pandoc-AST oracle, about 4,800 editor mutations and 36,000 generated bodies with no other difference outside the excluded cases, 300k random strings with no traceback, linear time on 20 adversarial shapes, both copies alike, TRACE-1 unchanged, the size boundaries, INV-006.
- Round 12 · head daf99fefc6895a5869adfaed63c00a99ee380dda · 1 finding: ESC-668 · fixed in cca8f57 (tests), 8a6f690
  - LOW: a closing fence followed by a no-break space does not close in GFM, so the later sections render as code, but STORY-1 passed because `str.strip()` also removes NBSP (ESC-668). Only spaces and tabs now count as whitespace for blank lines, fence ends and comment containers; an NBSP is content, except after the label line's text.
  - Held: this repo's 65 stories match a pandoc-AST oracle, about 4,000 editor mutations and 6,000 generated Context bodies with no other difference outside the excluded cases, no traceback, both copies alike, linear time on 4 adversarial shapes up to 80k lines, TRACE-1 unchanged, INV-006.
- Round 13 · head faa4ef923a5812380998d9904146376466c2d624 · clean
  - Held: this repo's 65 stories through both copies, 2,108 editor variants against pandoc GFM, 76 hand cases, about 7,800 generated stories with no difference outside the excluded classes, 30,000 random inputs with no traceback and both copies alike, linear time on 19 shapes up to 400k lines, INV-006 with and without `--ci`, TRACE-1's scenario reading unchanged.
  - Seen, not findings: `Does NOT do\` with a backslash break, `<strong>Does NOT do:</strong>`, `1. - Does NOT do:`, and a level-2 `## Does NOT do` reported as missing from the Context, all with a message naming the accepted form.
