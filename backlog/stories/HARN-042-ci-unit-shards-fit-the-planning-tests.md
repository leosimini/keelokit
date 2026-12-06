+++
id = "HARN-042"
epic = "HARN"
title = "CI's unit shards fit the planning stories' tests"
wave = 46
depends_on = ["HARN-038"]
touches = [".github/workflows/ci.yml", "scripts/unit_shard.py", "tests/test_scripts.py", "tests/test_doctor_prd.py", "tests/test_doctor_prd_more.py", "tests/test_doctor_quality.py", "tests/test_doctor_quality_more.py", "tests/test_guard.py", "tests/test_guard_trusted.py", "docs/escapes.md", ".keelokit/critical.toml", "CHANGELOG.md", "backlog/stories/HARN-042-ci-unit-shards-fit-the-planning-tests.md"]
dimensions = ["dx"]
invariants = []
risky = true
+++
## Context
CI runs the unit suite in nine shards of at most 360 s by measured seconds (HARN-038, `scripts/unit_shard.py`).
`SECONDS` sums to 2986 s, so nine shards leave about 250 s. The PLAN stories (PLAN-001 to PLAN-006) and the last
breaker rounds of HARN-002, HARN-027 and LEDGER-014 added or grew eleven test files. Measured alone, two at a time,
on a machine where test_ledger took 275 s (245 s in the table): test_doctor_prd 609 s, test_doctor_quality 419 s,
test_doctor_story_shape 46 s, test_dashboard_coverage 22 s, test_feature_intake 3 s, test_planning_audits under 1 s.
Two of them exceed a whole shard alone, and the files the table lacks weigh their size, so every split of nine is
over 360 s (test_scripts' HARN-001, HARN-037 and HARN-038 shard tests fail).

test_guard measured about 358 s at table speed after HARN-034's breaker rounds, so it is split along its classes too.

The rule is more shards, never a longer timeout, and a module too slow for one shard is split along its tests.

Does NOT do: change any test's assertions or titles (tests move between files only, unchanged), move a test that
holds skip, only or fixme fixture text out of tests/test_doctor_quality.py (its QA-4 allow names that path), touch the
template (generated projects don't shard their unit tests), or change branch protection (main has none). No test
with secret-shaped fixture text leaves tests/test_guard.py (guard-allow.toml's SEC-1 entry names that path).
Nor does it edit a row of docs/escapes.md: a row stays as logged (HARN-029), so a row that names a moved test by its old
file keeps that file; the test's name finds it.

## User story
As the maintainer, I want the unit job split so that every shard keeps its margin under the 10-minute timeout with
the planning stories' tests in, so that CI stays green for real and no job is cut off.

## Acceptance criteria
```gherkin
Scenario: [S1] No test module outweighs a shard
  Given SECONDS in scripts/unit_shard.py, with every changed or new test file measured alone
  Then no tests/test_*.py weighs more than 300 s
  And tests/test_doctor_prd.py, tests/test_doctor_quality.py and tests/test_guard.py are split along their tests,
  every test kept once

Scenario: [S2] The unit job runs the shard count that fits
  Given .github/workflows/ci.yml
  Then its name, matrix and unit_shard.py's count agree on N, every tests/test_*.py is in exactly one of the N
  shards, none empty, each at most 360 s by SECONDS, and shard N+1 is refused
  And HARN-038's scenarios follow the count the workflow runs, never fewer than nine
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the module weights and the split files | unit | tests/test_scripts.py |
| ci.yml's shard count and the N-shard split | unit | tests/test_scripts.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, all unit shards run and pass in CI,
`Story: HARN-042` trailer on the completing commit.

## Breaker rounds

- Round 1 · head 5a576e43c7705913dcc66bd189c0662bb94d96a5 · 1 finding: ESC-1046 · fixed in 46cdc8d
  - ESC-1046 (MEDIUM): the split rewrote the file path in 102 rows of docs/escapes.md, 30 of them already on main, and
    main's judge refuses an edited row (HARN-029). Recorded at the head before the story took its id HARN-042
    (it was HARN-039 there, an id main had taken meanwhile); the rewrite dropped the row edits.
- Round 2 · head 90260b0f4941d15b370667317b6ade0be384222c · clean
