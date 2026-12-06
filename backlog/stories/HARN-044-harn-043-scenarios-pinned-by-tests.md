+++
id = "HARN-044"
epic = "HARN"
title = "HARN-043's scenarios are pinned by tests"
wave = 48
depends_on = ["HARN-043"]
touches = ["tests/test_scripts.py", "backlog/stories/HARN-044-harn-043-scenarios-pinned-by-tests.md"]
dimensions = ["dx"]
invariants = []
+++
## Context
HARN-043 renumbered the PLAN epic's escape ids that main took while the epic was open, and closed with its scenarios
checked by hand (its testable units say "manual"). Once it landed on main it counts as done, and the doctor's TRACE-1
wants an active test title citing each scenario of a done story: since PR #61 merged, main's "Harness doctor" fails
with `story HARN-043 is done but no active test title cites HARN-043.S1, HARN-043.S2`, and every pre-push of a branch
based on main stops there (the release of 0.18.0 included). This story turns HARN-043's two checks into tests:
S1 reads the escape log as main holds it, S2 reads the renumbering commit (b1bdf6a) from the history, which CI
fetches whole.

Does NOT do: change any escape row, citation, story file other than its own, or the doctor; it only adds tests.

## User story
As the person who keeps main releasable, I want HARN-043's checks to run as tests, so that main's doctor is green and
the renumbering stays proven.

## Acceptance criteria
```gherkin
Scenario: [S1] HARN-043's S1 is a test: no escape id is logged twice, and each renumbered row is logged once
  Given docs/escapes.md and HARN-043's table of ids
  Then no id has two rows, except ESC-429 to ESC-454, which main's history holds twice
  And every id of the table's "Is" column has at most one row, and the rows ESC-1047 to ESC-1073 are each there

Scenario: [S2] HARN-043's S2 is a test: the renumbering changed only the ids
  Given the diff of HARN-043's renumbering commit b1bdf6a
  Then every changed line, with its ids mapped by the table, is its old self
  And none of the renumbered rows holds `<`, `>` or `&`
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the escape log's ids and the renumbering diff | unit | tests/test_scripts.py |

## Definition of done
`scripts/verify.sh` green (its doctor --ci included), both scenarios covered by tests titled with their ids, and
`Story: HARN-044` on the completing commit.
