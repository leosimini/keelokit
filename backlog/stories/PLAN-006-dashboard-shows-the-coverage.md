+++
id = "PLAN-006"
epic = "PLAN"
title = "The dashboard shows what serves each PRD line, journey and metric, and what nothing serves"
wave = 45
depends_on = ["PLAN-001"]
touches = ["skills/project-dashboard/scripts/dashboard.py", "tests/test_dashboard.py", "tests/test_dashboard_coverage.py", "CHANGELOG.md", "backlog/stories/PLAN-006-dashboard-shows-the-coverage.md"]
dimensions = ["ux", "ui", "i18n", "a11y", "logic"]
invariants = []
+++
## Context
The person approves the backlog on the dashboard (gate 5), which shows the stories by wave and by epic. With
PLAN-001 the PRD's lines have ids and the stories say what they serve, but the dashboard doesn't show that link, so
the person can't see that a must-have line has no story, or that a journey is half planned. It also counts only In
and Out lines; the new Later bucket isn't counted.

This story adds a coverage block to the dashboard: every SC (with its bucket and priority), JRN and MET, the
stories that serve it with their state, and what nothing serves, highlighted. Format as in PLAN-001.

Does NOT do:
- Edit anything: the dashboard reads.
- Show quality targets (they are in the context stage's documents already).

## User story
As a founder at the backlog gate, I want to see each line of my PRD next to the stories that build it, so that I
approve a plan I can check, not a list of story titles.

## Acceptance criteria
```gherkin
Scenario: [S1] The coverage block lists every PRD id with what serves it
  Given docs/prd.md with SC, JRN and MET ids and stories with serves
  Then the backlog stage shows a coverage table: id, text, bucket and priority (for SC), the serving stories with
       their state
  And an In line or a journey served by no story is marked as not covered, with text, not only colour

Scenario: [S2] Later lines are counted
  Then the PRD counts show In, Later and Out lines, and old PRDs without ids or a Later bucket render as before

Scenario: [S3] Both languages, and readable without colour
  Then every new label exists in English and Spanish, and the table has header cells and a caption
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| coverage data from PRD and stories | unit | tests/test_dashboard_coverage.py |
| Later count and old PRDs | unit | tests/test_dashboard_coverage.py |
| labels and table markup | unit | tests/test_dashboard_coverage.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `## Unreleased` has the
user-facing line, a reviewer's pass, `Story: PLAN-006` trailer on the completing commit.

## Review
- Reviewer pass 1 (b49bca5): changes. A reference line above its definition gave a PRD line the wrong text; the summary and the table used different words for the buckets; story links forced the wave view; empty cells for journeys, metrics and unserved Later or Out lines. Fixed in 18cc784 (tests), a7c1522.
- Reviewer pass 2 (a7c1522): approved. Known limit: a story counts as upkeep from its front matter alone, where the doctor also asks the ledger.
