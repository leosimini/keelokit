+++
id = "PLAN-001"
epic = "PLAN"
title = "Every line of the PRD has an id, and the backlog provably covers it"
wave = 40
depends_on = []
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", ".keelokit/critical.toml", "template/.keelokit/harness/rules.toml", "skills/project-new/", "skills/plan-backlog/", "skills/plan-intake/", "template/backlog/README.md", "tests/test_doctor_prd.py", "tests/", "README.md", "README.es.md", "CHANGELOG.md", "docs/escapes.md", "backlog/stories/PLAN-001-prd-scope-traced-to-stories.md"]
dimensions = ["dx", "docs", "logic", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
Today the chain from an idea to a test is checked by a machine only from the story down: a story's scenarios
must be cited by test titles (TRACE-1) and its invariants proven (INV-1). Above the story nothing is checked.
`plan-backlog` says "every PRD in-scope line is covered by at least one story; every story traces to one", but the
PRD's lines have no ids and stories don't say what they serve, so neither the doctor nor a reviewer can tell
whether a must-have line was never planned, or whether a story builds something the PRD left out. The PRD's
metrics need "a number and a date", and nothing checks that either. `plan-intake` sends wishes to "the PRD's later
scope", a section the template doesn't have. The scope has no priority, so the order of the waves can't follow
value.

This story gives the PRD ids and makes the doctor check the link from the PRD to the stories (rule PRD-1).

The PRD's format (`skills/project-new/references/prd-template.md`), backwards compatible with the dashboard's
reading of `**In (MVP):**` / `**Out (explicitly):**` bullets:

```markdown
## Success metrics
| Id | Metric | Target | By | How it is measured |
|---|---|---|---|---|
| MET-001 | Bookings made through the app | 30 a week | 2027-03-31 | one event per booking, weekly query |

## Key journeys
- [JRN-001] Client: book a slot from the phone — open the link → pick a slot → confirm → get the reminder (SC-001, SC-002)

## Scope
**In (MVP):**
- [SC-001] (must) Book a slot — for the client
- [SC-002] (should) Reminder the day before — for the client

**Later:**
- [SC-010] Online payment — after the first 100 bookings

**Out (explicitly):**
- [SC-020] Several branches — one shop only
```

Ids are `SC-nnn` (scope), `JRN-nnn` (journeys), `MET-nnn` (metrics): three digits, unique, never renumbered or
reused (like `INV-nnn`). The bucket of a scope line is the bold heading above it: In (`In`, `Dentro`), Later
(`Later`, `Después`, `Más adelante`), Out (`Out`, `Fuera`). An In line carries its priority right after the id:
`(must)`, `(should)` or `(could)`. A journey ends with the in-scope lines it walks, in parentheses. A story says
what it serves in its front matter: `serves = ["SC-001", "JRN-001", "MET-001"]`.

The doctor's PRD-1 is on when `docs/prd.md` exists and holds at least one bracketed id (`[SC-001]`, `[JRN-001]`,
`[MET-001]`) or a MET id in its metrics table's Id column. A project whose PRD predates the ids gets one warning
(PRD-1 is off until `/keelokit:plan-backlog` re-plans it, the upgrading note says how), never a red build.

An id written in a release-plan section (a top-level section outside Scope named Milestones, Roadmap, Timeline,
Phases, Releases, Release plan, Hitos, Hoja de ruta, Cronograma, Fases or Lanzamientos) loses only to a definition of
it under a bucket label (bold, or plain where plain labels count) or a bucket heading, or inside a Scope section, a
loose line there included, even in a Scope section that opens no bucket (ESC-1081); that pair is not "defined twice".
An id only cited at the start of a list item in another section (Dependencies, Acceptance criteria, Analytics…) does
not beat the plan line: its bucket stands (ESC-1013). An id written only in a release plan keeps its bucket. A plan
heading inside Scope (`### Timeline` grouping In lines) is Scope's, and so is a Scope section nested under a plan
heading. For this rule a level-1 document title is never the Scope section, even when it names scope (`# Project
scope: …`): only a Scope heading below the title is (ESC-1012). Nor is a Scope-named heading that opens no bucket and
names a note or log word (`## Scope changes`, `## Scope log`): its lines are references (ESC-980).

Does NOT do:
- Quality targets (`NFR-nnn`) and the proof of a finished journey (`JRN-1`): PLAN-002.
- Compare the PRD with the trunk's copy in a pull request (HARN-029 style): a pull request that strips the PRD's ids
  turns PRD-1 off for that run, and a reviewer sees the diff. Recorded as a known limit.
- Plain labels outside the Scope section are not read: use bold labels or bucket headings.
- A level-1 `# Scope` whose first subsection is `## Scope overview` acts as a title, so plain labels in its sibling
  subsections are not read: use bold labels or bucket headings there.
- A hard-wrapped item line that ends in a colon closes the bucket like a label: keep a blank line or indent the
  continuation.
- An all-level-1 PRD whose `# Scope` holds a Scope-named subsection that opens no bucket keeps `# Scope` as a title
  (ESC-1082).
- In an all-level-1 PRD, `# Roadmap` with `## Phase` subsections is read as a title, so it is no release plan and its
  lines still decide the bucket (ESC-1002).
- Check that the PRD's lines trace back to `docs/context` facts, or that a story really delivers the line it cites:
  that is judgement, PLAN-004's auditors.
- Change the dashboard: PLAN-006.
- Make a done story (on the trunk) add `serves`: stories built before the ids are judged as before.

## User story
As a founder approving a backlog, I want every line of my PRD to be visibly covered by stories, and no story to
build what I left out, so that the first version contains what I asked for, by priority, and nothing else.

## Acceptance criteria
```gherkin
Scenario: [S1] The PRD's ids are well formed
  Given docs/prd.md defines SC, JRN and MET ids
  Then an id defined twice, an In line without (must|should|could), a scope id under no In/Later/Out heading,
       a journey that names no in-scope line or names an unknown, Later or Out line, and a metric row whose target
       or date has no digit or whose "How it is measured" is empty are each an error naming the id
  And the In, Later and Out headings are recognised in English and Spanish

Scenario: [S2] Every open story serves something real and in scope
  Given docs/prd.md defines SC ids and a story is not done
  Then a story with no serves, or a serves that is not a list of ids, is an error
  And a serves id the PRD doesn't define is an error
  And serving a Later or Out line is an error naming the bucket
  And an upkeep story is exempt

Scenario: [S3] Every in-scope line and journey is served
  Given the backlog has at least one story
  Then an In line served by no story is an error naming its priority
  And a journey served by no story is an error
  And a metric served by no story is a warning, not an error

Scenario: [S4] Done stories and old PRDs never turn red
  Given a story done on the trunk without serves, or serving a line since moved to Later or Out
  Then it is at most a warning
  And a docs/prd.md with no SC id makes one warning that PRD-1 is off, and no PRD-1 error
  And a project with no docs/prd.md gets nothing from PRD-1

Scenario: [S5] Vague words don't pass in the PRD
  Given docs/prd.md says "user-friendly" (or any phrase of the doctor's vague list) outside a comment
  Then it is an error, as it is in docs/context

Scenario: [S6] The process writes and uses the ids
  Then rules.toml has PRD-1 (MUST, enforced by the doctor and CI, when docs/prd.md exists)
  And the PRD template has Success metrics with an Id column, Key journeys, and Scope with In, Later and Out
  And project-new's gate 2 shows the journeys and the priorities, plan-intake sends wishes to Later,
      plan-backlog writes serves on every story, orders waves must before should before could after dependencies,
      and gives every metric measured in the product a story that instruments it
  And template/backlog/README.md shows serves in the front matter
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| PRD id parsing and its errors | unit | tests/test_doctor_prd.py |
| serves on open stories | unit | tests/test_doctor_prd.py |
| coverage of In lines, journeys, metrics | unit | tests/test_doctor_prd.py |
| done stories and old PRDs | unit | tests/test_doctor_prd.py |
| vague phrases in the PRD | unit | tests/test_doctor_prd.py |
| rule, template and skill text | unit | tests/test_doctor_prd.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, both doctor copies changed
alike, `## Unreleased` has the user-facing line and an `### Upgrading from 0.17.x` note, cold breaker rounds
recorded below, `Story: PLAN-001` trailer on the completing commit.

## Breaker rounds
- Round 1 · head e45fca763f548c4c7b6ed964cae8979fff0d8d5d · 5 findings: ESC-622, ESC-623, ESC-624, ESC-625, ESC-626 · fixed in 67ae54e (tests), b707617
  - MEDIUM: an In line with a malformed id or another bullet was never read (ESC-622); a bold bucket heading with text after the bold kept the previous bucket (ESC-623). LOW: ids in fenced code blocks counted (ESC-624); a journey ending in punctuation lost its lines (ESC-625); two regexes took time with the square of odd input (ESC-626).
  - Held: per-id errors, Spanish headings, CRLF and BOM, non-UTF-8, every malformed serves, vague phrases outside comments, 200k scope lines in 1 s, INV-006 on every probe, both copies alike.
- Round 2 · head c5d11b1d976a6d76ed1d98dc8cd7a63c3f0dce29 · 5 findings: ESC-650, ESC-651, ESC-652, ESC-653, ESC-654 · fixed in 28f72b1 (tests), fdb55a1
  - MEDIUM: a scope bullet with no id, or an id spelled another way, was skipped (ESC-650); deleting `serves` from a done story in a pull request turned an unserved In line into a warning (ESC-651). LOW: an id cited in another section read as defined twice (ESC-652); a journey naming a malformed id and a bracketed metric id passed unread (ESC-653); many distinct malformed tokens took quadratic time (ESC-654).
  - Held: both copies alike on every probe, INV-006, no traceback, malformed serves flagged, fences and comments hide ids.
- Round 3 · head 510888f7dc04d7ae9de15b0c508e51b983892ac0 · 4 findings: ESC-655, ESC-656, ESC-657, ESC-658 · fixed in e8de778 (tests), ef02393, 8ced555
  - MEDIUM: a section heading worded or numbered off (`## 1. Success metrics`, `## Key user journeys`, `## 3. Scope`) turned its checks off silently (ESC-655; a heading naming a bucket, `## Out of scope`, now sets it); scope ids written without brackets or bold left PRD-1 off (ESC-656). LOW: a metrics table without outer pipes was never read (ESC-657); a Scope line starting `**[SC-nnn]**` without a bullet was never defined (ESC-658).
  - Held: both copies alike, INV-006 on every probe, S1's errors, the filled template clean, every malformed serves, done stories and old PRDs, linear time on 200k-line inputs.
- Round 4 · head 2dc577b6e5ae0bcc773eea3f57806476b3b35eef · 2 findings: ESC-659, ESC-680 · fixed in a882ff6 (tests), 6ec7588
  - MEDIUM: a deeper heading naming no section ended the section silently, so the lines under it went unread (ESC-659); it now keeps the section and its bucket. LOW: a note starting with a bucket word (`**Out of hours:**`) moved the lines after it to that bucket (ESC-680); a bucket label is now the bucket word alone.
  - Held: both copies byte-identical in PRD-1, INV-006, no traceback, the filled template clean, malformed serves, escaped pipes in metric cells, linear time on 80k-wide inputs.
- Round 5 · head b6545ba0278f9742f3ad816ae7884b4b6f5c71f9 · 3 findings: ESC-681, ESC-682, ESC-683 · fixed in bb6fd27 (tests), 7fbd23c
  - MEDIUM: a bucket label worded with scope words or a note (`**In scope (MVP):**`, `**Later — after 100 bookings:**`) was not recognised and its lines took the bucket above (ESC-681); a PRD whose scope, journeys or metrics sat under other headings (`## Features`, `## User flows`, `## KPIs`) turned PRD-1 off or skipped checks (ESC-682). The PRD reader no longer depends on section names: a bucket label opens a region wherever it is, a journey is known by its shape, and a metrics table by its columns. LOW: an indented sub-bullet was read as a line of its own (ESC-683).
  - Held: the filled template with and without its notes, EN/ES fixtures, numbered headings, done stories and old PRDs, vague phrases, cp1252 as an error, no traceback, linear time, INV-006, both copies alike.
- Round 6 · head cf83655a866287b9eed8cc63a0262634827488da · 10 findings: ESC-684, ESC-685, ESC-686, ESC-687, ESC-688, ESC-689, ESC-694, ESC-695, ESC-696, ESC-697 · fixed in 2030657 (tests), e3e9c2c
  - MEDIUM: a subheading under In naming metrics or a flow switched the section (ESC-684, ESC-685; only level 1–2 headings switch now); scope ids with no bucket label turned PRD-1 off (ESC-686; they are now an error each); metric cells were read by position (ESC-687; by header name now); a note, an italic line or a change row in the scope area read as a second definition (ESC-688). LOW: journeys or scope lines in other shapes were dropped silently (ESC-689; a heading starting with an id is now an error); a bucket label written as a list item didn't open its region (ESC-694); `## KPIs` tables weren't read (ESC-695); natural Later labels weren't recognised (ESC-696); a long line after a table row took quadratic time (ESC-697). The reader is now strict and loud: an id it can't place is an error that says what to write.
  - Held: the template PRD and the Spanish fixture clean, PRD-1 identical in both copies, INV-006 on every probe, no traceback in fuzzing, a Changes table at the end clean.
- Round 7 · head 6d411a9be3bf86c846d72842ee3f44954dfa32a2 · 7 findings: ESC-821, ESC-822, ESC-823, ESC-824, ESC-825, ESC-826, ESC-827 · fixed in 98a57ef, 69b1fef (tests), 2cb96c1, d86a178
  - MEDIUM: an In line or journey written as a table row or with a pasted `•` bullet was never defined, so nothing flagged it unserved (ESC-821; it is an error that says to write a list item); a metrics table whose headings didn't say "metric" was never read (ESC-822; a table with a MET row is a metrics table, its columns read by English or Spanish header names); a postcode or a NIST control written `SC 29401` or `SC-28` turned an old PRD's PRD-1 on and red (ESC-823; only an SC id in a defining position turns it on). LOW: an unknown Later label kept the In bucket and blamed the line (ESC-824; release words read as Later, any other bold label over ids is one error naming it); note bullets under a `### Notes` subheading needed ids (ESC-825); a journey wrapped onto two lines lost its scope list (ESC-826); a Risks bullet citing a journey read as a second definition (ESC-827). Natural Out labels (`Out of scope for v1`, `Not in the MVP`, `No entra en el MVP`) read as Out.
  - Held: the template PRD and the Spanish fixture clean, PRD-1 identical in both copies, INV-006 on every probe, no traceback, linear time to 200k-line and 80k-wide inputs, a Changes table or list after Scope, numbered items, `###` bucket headings, wrongly typed serves caught.
- Round 8 · head c9f32f11c09cce704a4d334a60b2312e0b1bea35 · 7 findings: ESC-617, ESC-618, ESC-619, ESC-627, ESC-628, ESC-629, ESC-637, ESC-638 · fixed in 2196432, 154ae7e, c286baa (tests), dd3f665
  - MEDIUM: a group of In lines with no ids under a subheading or a bold group line was dropped as notes (ESC-617). Notes are now only named note areas (Notes, Changes, Open questions…); every other list item in a region is a scope line. LOW: a journey without its scope list under `### Key journeys` or `## Use cases` was never defined (ESC-618); an id on the label's own line was never defined (ESC-619); a Changes list inside Scope read its ids as definitions (ESC-627); a bold group line in Later gave an unknown-label error, while `**Won't do:**` stays one (ESC-628); a plain `Later:` label wasn't read (ESC-629); a How cell of `—` or `TBD` passed as filled (ESC-637). Line numbers in messages now count commented lines (ESC-638).
  - Held: the template PRD clean, a level-2 Changes list or table clean, both copies identical in PRD-1, INV-006, no traceback, linear time to 80k lines and 80k-character lines.
- Round 9 · head 7fcd4a1ed5c2847d120ace4bffe952b1feb8a2a8 · 6 findings: ESC-836, ESC-837, ESC-838, ESC-839, ESC-840, ESC-841 · fixed in 8df3331, 67d1a6c, d76156f (tests), 05ec350
  - MEDIUM: a bold journey line without a bullet was dropped silently (ESC-836; ids are now found after bold is stripped); a natural Later or Out label outside the word lists was read as a group line, so its lines took the bucket above (ESC-837; group lines are gone: a label line in Scope is a known bucket or one loud unknown-label error that suggests a `###` subheading, and the Later and Out word lists grew); a Changes table in Scope whose first cell is an id was told to become a scope line (ESC-838; such rows in a note area are references). LOW: a metric written as a list item was never read (ESC-839; it is an error naming the metrics table, and a bold or code id cell is read); a journeys subsection inside Scope gave a malformed-id error (ESC-840; it now says journeys go under Key journeys); an old PRD with a NIST control such as `SC-8` turned PRD-1 on (ESC-841; only a 3-digit or bracketed SC id does).
  - Held: the template PRD and the Spanish fixture clean, the old PRD one warning, PRD-1 byte-identical in both copies, INV-006, no traceback in 60 fuzzed PRDs, linear time to 80k rows; `**Not now:**`, `**Nice to have:**` and `**Out of MVP:**` give one loud unknown-label error each, as intended.
- Round 10 · head 20706cf8b1b730ab694b98db5ac4f45972c422b5 · 4 findings: ESC-842, ESC-843, ESC-844, ESC-845 · fixed in 390f351, 185de76, 0e680f3 (tests), c5b0abe
  - MEDIUM: a journey or scope id written without brackets (`### JRN-002 …`, `JRN-002: …`, `**JRN-002** …`) was dropped silently (ESC-842; a closing check now makes every id in Scope, Key journeys and the metrics section either read or an error saying how to write it); a bold label with text after it (`**Not now** (v2):`, `**Later** releases:`) was neither read nor reported, so its lines took the bucket above (ESC-843; such a line is a label when it ends with a colon or holds only the bold run, its bold text decides the bucket, and a bold lead-in followed by prose stays a paragraph). LOW: a group written as a nested list was told to become a scope line (ESC-844; the error now suggests a ### subheading, and a thematic break is no scope line); a journey that named its ids after a word lost the first (ESC-845; every SC id in a journey line counts).
  - Held: the filled template PRD and the Spanish fixture clean, the old PRD one warning, PRD-1 identical in both copies on every probe and 40 fuzzed PRDs, INV-006, linear time to 80k lines.
- Round 11 · head a0ef14bb95307b764b7370436b06f72cfb25f6d8 · 4 findings: ESC-849, ESC-1047, ESC-1048, ESC-1049 · fixed in e23ef57, d9df7bb (tests), 70fc685
  - MEDIUM: a note area inside In swallowed a later scope line, so an unserved In line passed (ESC-849; every id the PRD names must be defined in it, and a reference to an id defined nowhere is an error saying where to define it). LOW-MEDIUM: a Spanish `Valor actual` column was taken as the metric's target (ESC-1047; a column naming a current value is never the target). LOW: a renamed Changes heading (Change log, Revision history, Historial de cambios…) inside Scope gave scope-line errors (ESC-1048; those names are note areas, and the errors suggest a Notes or Changes heading); numbered steps under a `### [JRN-001]` heading were read as journeys without an id (ESC-1049; lines under a journey heading are its steps, and every SC id in them counts).
  - Held: the template PRD in English and Spanish, Later/Out labels, a reference to a defined id in a note, a `### Cambios` table, unknown labels, Unicode-hyphen ids, PRD-1 identical in both copies, INV-006, no traceback, linear time on 15 pathological shapes.
- Round 12 · head 15e8c99cc1bfcd6a7db8bb7fe5cc5110da7a4584 · 4 findings: ESC-1051, ESC-1052, ESC-1053, ESC-1054 · fixed in d3ffddd, b8d2507, 417f497 (tests), 73473a7
  - MEDIUM: a prose note mentioning a defined id (`Bookings (MET-001) are counted from the booking event.`) was told to define it again (ESC-1051, a regression from ESC-842: a bare id is a definition only when it starts a heading or list item, is bold, or is followed by `:`, a dash or `(`; every other bare id is a reference, fine when defined). LOW: a malformed id on a nested item or a plain line (`[sc-004]`, `[SC_004]`) was silent (ESC-1052; ids are found in any case and with `_`, a space or no separator, and anything not canonical is a malformed-id error); steps under a bold journey title line were read as journeys without an id (ESC-1053; a title line owns the list after it); an italic, bold-italic or bare `Later` label was not a label (ESC-1054).
  - Held: the template PRD and its variations (numbered headings, `###` buckets, `####` groups, notes in Later, Changes tables, Risks and Open questions citing ids), the old PRD one warning, INV-006, no traceback, linear time to 80k characters.
- Round 13 · head 1f999854e45869fc2ce12559239d10c0dd067b09 · 6 findings: ESC-1057, ESC-861, ESC-862, ESC-863, ESC-864, ESC-865 · fixed in f0cdb1f, 6dd32f0, b01455e (tests), 08abe4d
  - MEDIUM: a Changes table keyed by id was read as a metrics table (ESC-1057; a table in a note area is never a metrics table). LOW-MEDIUM: a list item starting with a defined MET id was an error (ESC-861; it is a reference); an italic sentence in Scope was read as an unknown label (ESC-862; an emphasis-only line is a label only when it ends with a colon or is a known word). LOW: an old PRD with a link such as `[Met Office](…)` turned PRD-1 on (ESC-863; an id candidate holds a digit, and link text is never an id); setext headings were not read (ESC-864); `**In scope for v2:**` read as In (ESC-865; a label with both an In and a Later word must choose).
  - Held: the template PRD and setext headings with Scope last, the old PRD one warning, an unserved In line and an open story serving an Out line are errors, linear time to 40k lines, no traceback, INV-006, PRD-1 byte-identical in both copies.
  - Leo's decision (in chat, 2026-12-05), after thirteen rounds of new format findings (ESC-866): only these fail the doctor: an In line no story serves (a line with no priority counts as a must); an open story serving a Later, Out or unknown-label line; an undefined id (a story serving one, a reference to an id defined nowhere, a story serving a malformed or unbracketed id); and, being coverage or story shape, a journey no story serves, an open story with no `serves`, a `serves` that is not a list of ids, and S5's vague phrase. Every format complaint is a warning with its wording unchanged, so a misread format can no longer block anyone.
- Round 14 · head b5a5737f4013707e5eb8bdc8ad460835b3d68e59 · 4 findings: ESC-867, ESC-868, ESC-869, ESC-870 · fixed in df6ea71, 0990998 (tests), 582ec08
  - LOW-MEDIUM: an unbracketed journey id under Key journeys also got "defined nowhere" (ESC-867; a malformed, unbracketed or code-span definition gets only its warning); a bracketed journey under a renamed section (Use cases, User stories, Escenarios principales) with no `Who:` or arrow was "defined nowhere" (ESC-868; a canonical `- [JRN-nnn]` item outside Scope and note areas always defines a journey; Risks and Riesgos are note areas). LOW: a note starting with a defined id was told to bracket it, which led to "defined twice" (ESC-869; it is a reference); a product code such as `Star SC-700` was an error and `- SC-300 card reader` turned an old PRD red (ESC-870; a bare token defined nowhere is a warning, a bracketed or journey reference to one stays an error, and PRD-1 turns on only with a bracketed id or a MET row in a metrics table).
  - Held: the template PRD in English and Spanish, the old PRD one warning, natural inserts at every template line with no silent pass (an unserved In line or journey always errors, a story serving Later or Out always errors), `serves` shapes, warnings exit 0 and errors exit 1, no traceback in 12k fuzzed PRDs, linear to 40k lines, PRD-1 byte-identical in both copies.
- Round 15 · head 71ef48d9f1c9731feafc60350689992ce37f347a · 3 findings: ESC-871, ESC-872, ESC-873 · fixed in dc26a77 (tests), 5d73f8c
  - MEDIUM: a code fence opened inside a list item and never closed swallowed the rest of the PRD, so later In lines went unchecked (ESC-871; fences follow CommonMark: one opened in a list item closes when the item ends, a backtick fence whose info string holds a backtick is no fence, and a fence left open at end of file is a warning naming its line). LOW: plain `In:` / `Later:` / `Out:` labels under a renamed scope section were not read, and an id under no bucket label was reported as defined nowhere (ESC-872; a line that is only the label and its colon is a label in any section; an id under no bucket label is defined, a story serving it is an error asking to put it under In, Later or Out, and a journey naming it is a warning). LOW: an id with a huge run of digits raised a traceback (ESC-873; more than 3 digits is malformed and reported, the message cut to 40 characters).
  - Held: the error/warning split from Leo's decision, the template PRD in English and Spanish, the dashboard's `prd["scope"]` shape (loose ids go in `prd["loose"]`), a closed fence inside an item, bold labels under `## Features`, no traceback, both copies alike.
- Round 16 · head 82456ebe2ea65f8dcf4f4ef93534f752f569c82d · 1 finding: ESC-894 · fixed in 64eee04 (tests), 62f4a8c
  - MEDIUM, a regression from ESC-872: a plain `Next:`, `Later:`, `Deferred:` or `In scope:` line in Overview, Key journeys or Open questions before Scope opened a bucket region, so an `[id]` under it redefined an In line or a journey. That gave a false "puts in Later" error, or let an unserved In line or journey pass. Fixed so a plain label opens a region only under Scope, or anywhere but journeys and note areas when the PRD has no Scope section; it never ends a note area.
  - Held: CommonMark fences in and out of list items, the over-3-digit rule (20k digits in 0.01 s, no traceback), plain labels under `## Features` with no Scope section, the dashboard's `prd["scope"]` shape with loose ids in `prd["loose"]`, both copies byte-identical, linear time.
- Round 17 · head 253cfaef02f89e49ee216685cbee681e92c38339 · 2 findings: ESC-895, ESC-896 · fixed in c088a56 (tests), 889022d
  - HIGH, both regressions from ESC-894: inside Scope, a note line (`Notes:`, `### Notes`, `Notas:`, `Open questions:`) hid every plain label after it, so Later and In lines became "defined nowhere" and an unserved In line lost its error (ESC-895; the never-ends-a-note rule applies only outside Scope). The Scope pre-pass counted `## Out of scope` and a `# … scope` title, which dropped plain labels under `## Features` and let an unserved In line pass (ESC-896; only a level-2-or-deeper heading matching the scope pattern that prd_bucket does not take as a bucket is the Scope section).
  - Held: ESC-894's tested cases, setext `Scope`, bold labels, read_prd byte-identical in both copies, the dashboard names and the `prd["scope"]` / `prd["loose"]` shape, no traceback, a linear pre-pass. The no-Scope trade-off is recorded under "Does NOT do".
- Round 18 · head fadc90142c903ff65c5e8b099d2f2f1698923b4d · 2 findings: ESC-1059, ESC-1060 · fixed in 37acce9 (tests), 2517f31
  - HIGH, a regression from rounds 16–17: the Scope pre-pass counted any level-2-or-deeper heading naming scope (`## Risks and scope creep`, `## Changes to scope`, `### Not in scope`, `### Scope of the journeys`) while the main loop did not, so plain labels under `## Features` opened nothing, every correct story errored and an unserved In line passed; a nested `### Scope` under `## Requirements` was not read as Scope (ESC-1059). LOW-MEDIUM: in an all-level-1 PRD, `# Scope` was missed by the pre-pass, so ESC-894 came back (ESC-1060). Fixed with one helper, prd_scope_headings, that both passes use: a Scope heading matches the scope pattern at any level and is not a note area, a journeys heading, a bucket heading (`Not in scope` now reads as Out) or the document title.
  - Held: ESC-895 note shapes in and out of Scope, `### In` + `### Notes` + `Later:` under Scope, read_prd byte-identical in both copies, the dashboard names and the `prd["scope"]` / `prd["loose"]` shape, no traceback, a linear pre-pass (40k headings in 0.96 s).
- Round 19 · head a7fabf11f4f04f7340d70d3643b264cdb33f6e5d · 4 findings: ESC-1064, ESC-1065, ESC-1066, ESC-1067 · fixed in f829eb8 (tests), 3851a0f
  - HIGH: a Scope heading starting with a note word (`## Context and scope`, `## Contexto y alcance`) became a note area, so correct stories errored (ESC-1064). MEDIUM: a Scope heading naming journeys (`## Scope and user flows`) was read as journeys and unserved musts passed (ESC-1065); front matter or a tag line before a title naming scope made the title swallow Key journeys (ESC-1066); an indented `Not in scope:` inside an In item was read as a label (ESC-1067). Leo's decision (in chat, 2026-12-05), after four rounds in which each plain-label fix opened a new regression: cut back and fail safe. Plain labels open a bucket only inside the Scope section, which is a heading at any level naming scope or alcance that is not a bucket heading (scope wins over note and journeys words; a level-1 one counts only when no deeper Scope heading exists); outside it only bold labels and bucket headings open buckets; an indented line inside an item is never a label; a loose `[SC-nnn]` under no bucket that no story serves is an error asking to put it under In, Later or Out. The no-Scope and title rules of rounds 16–18 are dropped, and the tests they pinned were updated to the new verdicts.
  - Held: both copies alike, the dashboard names and the `prd["scope"]` / `prd["loose"]` shape, no traceback, linear time, the template-shaped PRD, `### Not in scope` as Out, nested `### Scope` with a sibling `### Key journeys`.
- Round 20 · head 9332d38dcf92b3edab4e4f3dd747e61ea636f251 · 4 findings: ESC-930, ESC-931, ESC-932, ESC-933 · fixed in 94f5e27 (tests), 0e0019c
  - MEDIUM: a nested `### Scope overview` inside `## Scope` ended the Scope section, so the plain labels after it went unread and correct stories errored (ESC-930; the outermost Scope heading's region is the Scope section). MEDIUM: in an all-level-1 PRD, an unrelated `## Scope creep` under `# Risks` dropped `# Scope` (ESC-931; a level-1 Scope heading is a title only when its own region holds another Scope heading). MEDIUM: an id under a line that names no bucket (`For the owner:`, `**For the owner:**`, `The owner also needs:`) was neither In nor loose, so an unserved must passed with a warning (ESC-932; under Leo's round 19 fail-safe decision such ids are loose, and the round 7–14 tests that pinned a warning were updated). LOW-MEDIUM: a bold `**Next:**` lead-in or a release plan before Scope defined an id as Later, beating its In definition in Scope (ESC-933; with a Scope section, the definition inside it wins and outside ones are references).
  - Held: the filled template in English and Spanish, Spanish plain labels under `## Alcance` and its variants, references in Overview, Milestones and Open questions, a bracketed id defined nowhere still an error, the closing rule's clear message, both copies byte-identical on 3000 fuzzed PRDs with no traceback, linear time (60k lines in 0.44 s), the dashboard names and the `prd["scope"]` / `prd["loose"]` shape.
- Round 21 · head 29b00445fb38514f7f00372591ec3f8ca673d450 · 3 findings: ESC-934, ESC-935, ESC-936 · fixed in 96e4396 (tests), b19a846
  - MEDIUM: an id loose in Scope (under a group line) was redefined as Later by a bold `**Next:**`, `**Phase 2:**` or `**v2:**` in a release plan elsewhere, so the fail-safe error was lost (ESC-934; any occurrence inside Scope, loose ones included, beats every outside one). LOW: a real In/Out conflict with a sibling `## Out of scope` went silent (ESC-935; "defined twice" is kept when the outside line sits under a bucket heading and Scope puts the id under a bucket). LOW: a hard-wrapped item line ending in a colon closed the In region (ESC-936; a plain or emphasized lazy continuation line that names no bucket never closes it; a bold one still does, as the round 10 tests require). A level-1 `# Scope` whose first subsection is `## Scope overview` is recorded under "Does NOT do".
  - Held: PRD-1 byte-identical in both copies, no traceback in 1500 fuzzed heading orders, linear time, ESC-930, ESC-931 and ESC-933 with proper labels, the dashboard names and the `prd["scope"]` shape.
- Round 22 · head e39dcf81cd1e6ea9897a371a30794313c37361a6 · 2 findings: ESC-1072, ESC-1073 · fixed in dd32b15 (tests), c9c0f8e
  - HIGH, a regression from ESC-936: in a tight list, an unknown label right after an item (`Not now:`, `Nice to have:`, `Must have for the owner:`) became a lazy line, so its ids stayed in the bucket above: a story serving an unknown-label line passed and an unserved must under `Later:` read as Later (ESC-1072; ESC-936 is reverted, and a hard-wrapped item line ending in a colon is recorded under "Does NOT do"). MEDIUM, a regression from ESC-934: a `## Scope changes` or `## Risks and scope creep` log citing ids made them loose, beating their real buckets in `## Features` or bucket headings (ESC-1073; the Scope-wins and loose-id rules apply only to a Scope section that opens a bucket; a Scope-named heading that opens none holds references).
  - Held: PRD-1 identical in both copies on 4000 fuzzed PRDs with no traceback, linear time (120k lines in 2.3 s), the dashboard names and the `prd["scope"]` shape, the filled template blank-lined and tight in English and Spanish, the round 15–20 shapes with the same verdicts.
- Round 23 · head 186ba6874d340ab668ae2dfea7efda26a8e74686 · 4 findings: ESC-1080, ESC-1081, ESC-1082, ESC-1083 · ESC-1080, ESC-1081 and ESC-1083 fixed in 80fa6ea (tests), 64de52f; ESC-1082 under Does NOT do · past the cap, run by Leo's call (2026-12-05: one more round on the MEDIUM)
  - ESC-1080 (MEDIUM, older, same at 29b0044 and e39dcf8): a release plan before the scope lines (`## Milestones` with
    `**Next:**`) still decides an id's bucket when the scope lines sit under bold labels in `## Features`, or under
    bucket headings after a prose `## Scope`; ESC-933 covered only lines inside a Scope section. To fix: a definition
    in a release-plan section loses to any other.
  - ESC-1081 (LOW, a regression from e39dcf8): with a Scope section that opens no bucket, an outside `**Next:**` makes
    its id Later again and ESC-934's fail-safe error is lost. The ESC-1080 rule covers it: the Scope line wins and the
    id is loose again.
  - ESC-1082 (LOW, older): an all-level-1 PRD whose `# Scope` holds a Scope-named subsection that opens no bucket keeps
    `# Scope` as a title; recorded under Does NOT do.
  - ESC-1083 (LOW, time): the empty-Scope check copied `heads[n + 1:]` per Scope heading, quadratic (80k headings:
    16.4 s). To fix: scan forward.
  - Held: both copies alike on 15k fuzzed PRDs, the dashboard names, `read_prd()` with no argument, nested bucket
    headings, the ESC-1072 and ESC-1073 shapes, rounds 15–21's verdicts.
- Round 24 · head 6d2cd1fa523a35321040a07e39104862255c749c · 2 findings: ESC-1001, ESC-1002 · ESC-1001 fixed by narrowing in 7150cee (tests), 9a0848d, ESC-1002 under Does NOT do, by Leo's call (2026-12-05: one last round; a Decision if it is not clean)
  - ESC-1001 (HIGH, a regression from 64de52f): every heading naming a release-plan word counts as a release plan, a
    group inside Scope too (`### Timeline`, `### Milestones`, `### Releases`, `### Lanzamientos`), and a Scope nested
    under `## Release plan`: Scope's own lines then lose to any other definition. A roadmap line makes an unserved
    should Later (a false pass); an acceptance-criteria line makes a served id loose (a false error).
  - ESC-1002 (LOW to MEDIUM, older): in an all-level-1 PRD, `# Roadmap` with `## Phase` subsections is read as a title,
    so it is no release plan and its `Phase 2` line still decides the bucket.
  - Recorded, not counted: release-plan headings outside Leo's word list (`Release schedule`, `Rollout plan`, `Next
    steps`, `Próximos pasos`) still decide the bucket when first; a scope heading that happens to hold a plan word
    (`## Features and roadmap`) shares ESC-1001's cause.
  - Held: identical copies, 3000 fuzzed PRDs with no traceback, linear time (80k sections in 6.0 s), the filled
    template clean in English and Spanish with Milestones or Hitos and Now/Next roadmaps, ESC-1080 at level 2.
- Round 25 · head 1d108c20fc764b53cde45772a07e4a1fd9f68cbb · 2 findings: ESC-1012, ESC-1013 · fixed in 043da6b (tests), 158fc76, by Leo's call (2026-12-05: fix both, the rule narrowed for ESC-1013, another round)
  - ESC-1012 (MEDIUM, a regression from 9a0848d): a level-1 title that names scope (`# Project scope: …`,
    `# Documento de alcance — …`) with no deeper Scope heading is read as the Scope section over the whole document,
    so a `## Timeline` or `## Roadmap` under it is "inside Scope", no release plan, and its `**Next:**` decides the
    bucket again (ESC-1080's false pass is back).
  - ESC-1013 (MEDIUM, a false error from 64de52f): a Later line written only in a top-level release plan becomes loose
    when another section (Dependencies, Acceptance criteria, Analytics) starts a list item with its id, since "a loose
    line beats the plan": the unserved loose id is an error though the line sits under Later.
  - Recorded, not counted: a `### Milestones` under `## Overview` (not top-level) still decides the bucket; plan words
    in the heading that holds the scope lines; bucket headings in bold or with closing hashes are not read.
  - Held: identical copies on 3000 fuzzed PRDs, linear time, the filled template clean in English and Spanish with
    Milestones or Hitos, ESC-1001's shapes, 18 ordinary group names inside Scope.
- Round 26 · head 75c8c852f2538cbb6568e2a4d5b63cf16e41db14 · 3 findings: ESC-1018, ESC-980, ESC-981 · fixed in eb96edd (tests), 3a4fa04; Leo's Decision (2026-12-05)
  - ESC-1018 (MEDIUM, ESC-1012 again): YAML front matter or a tag line (`#prd #draft`) above the title hides it from
    prd_title (the closing `---` reads as a setext heading, `#prd` as a level-1 heading), so `# Project scope: …` is a
    Scope section again for the release-plan rule and a `**Next:**` before the scope lines decides the bucket.
  - ESC-980 (MEDIUM, ESC-1013 again, by the rule's letter): a `## Scope changes` (or Scope decisions, history, log)
    list citing a Later id counts as a loose line inside a Scope section that opens no bucket (ESC-1081), so it beats
    the plan line: a false loose error. ESC-1073 calls such a heading no Scope section.
  - ESC-981 (LOW, older): a line starting `#` with no space (`#14 tracks …`, `#2 priority`) is read as a level-1
    heading; CommonMark needs the space. Only false errors seen.
  - Held: identical copies, no traceback in 4,000 fuzzed PRDs, linear time, 2,592 combinations of scope shapes, plan
    shapes, citations, titles and orders (only ESC-1018's shapes fail), 3,000 template variants clean.
- Decision · Leo · 2026-12-05 · PLAN-001 lands as round 26's fixes left it: ESC-1018, ESC-980 and ESC-981 fixed with tests in eb96edd and 3a4fa04, ESC-1082 and ESC-1002 stay under Does NOT do; this also accepts the plan-005 merge's rules.toml and critical.toml union, the plan-001 merge's doctor resolution and the release notes' agent list, filed under this story; no further round (written by Claude under Leo's explicit delegation in chat, 2026-12-05)

