+++
id = "HARN-037"
epic = "HARN"
title = "CI runs the unit suite in eight shards"
wave = 38
depends_on = ["HARN-001"]
touches = [".github/workflows/ci.yml", "tests/test_scripts.py", "backlog/stories/HARN-037-ci-runs-eight-unit-shards.md"]
dimensions = ["dx"]
invariants = []
risky = true
+++
## Context
CI runs the unit suite in shards of at most 360 s by measured seconds (HARN-001, `scripts/unit_shard.py`), seven of
them. HARN-033 gives the lint tests their honest weights; with them, seven shards weigh ~376 s each, over the
limit, and eight weigh ~327–334 s. The rule is more shards, never a longer timeout. With main's weights alone, eight
shards weigh 283–322 s.

At eight shards `test_breaker` (322 s) is a shard on its own, heavier than the others by more than 10%: no split
goes under one module. LEDGER-010's balance check now allows a shard of one module to be the heavy one; every shard
of two or more modules still weighs within 10% of the lightest.

Does NOT do: change any weight in `SECONDS` (HARN-033 does), touch the template (generated projects don't shard
their unit tests), or change branch protection (main has none that names the jobs; where it is set, it must list
1/8 to 8/8).

## User story
As the maintainer, I want the unit job split in eight shards, so that each shard keeps three minutes of margin under
its 10-minute timeout once the lint tests weigh what they really take.

## Acceptance criteria
```gherkin
Scenario: [S1] The unit job runs eight shards
  Given .github/workflows/ci.yml
  Then the unit job's matrix is shards 1 to 8, unit_shard.py is called with 8, and the job is named "… N/8"

Scenario: [S2] Eight shards run every test file once, within six minutes each
  Then every tests/test_*.py is in exactly one of the eight shards, no shard is empty
  And each shard weighs at most 360 s by SECONDS
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| ci.yml's shard count, matrix and name | unit | tests/test_scripts.py |
| the eight-shard split | unit | tests/test_scripts.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, all eight unit shards run and pass
in CI, `Story: HARN-037` trailer on the completing commit.
