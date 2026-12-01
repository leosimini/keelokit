+++
id = "HARN-038"
epic = "HARN"
title = "CI runs the unit suite in nine shards"
wave = 39
depends_on = ["HARN-037"]
touches = [".github/workflows/ci.yml", "tests/test_scripts.py", "backlog/stories/HARN-038-ci-runs-nine-unit-shards.md"]
dimensions = ["dx"]
invariants = []
risky = true
+++
## Context
CI runs the unit suite in eight shards of at most 360 s by measured seconds (HARN-037, `scripts/unit_shard.py`).
Main's weights put them at 332–346 s; the open branches' honest weights put the heaviest of eight at ~373 s, over the
limit. The rule is more shards, never a longer timeout. With main's weights, nine shards weigh 300–303 s.

HARN-037's S1 pinned the count to eight, and the mutated-workflow table (HARN-001) spelled eight out: both now follow
the count the workflow runs, so S1 keeps its intent (name, matrix and count agree, and that split keeps every shard
within 360 s) at nine and after. HARN-038's own scenarios pin nine.

Does NOT do: change any weight in `SECONDS`, touch the template (generated projects don't shard their unit tests),
or change branch protection (main has none: the API answers "Branch not protected"; where it is set, it must list
1/9 to 9/9).

## User story
As the maintainer, I want the unit job split in nine shards, so that each shard keeps its margin under the
10-minute timeout once the open branches' tests weigh what they really take.

## Acceptance criteria
```gherkin
Scenario: [S1] The unit job runs nine shards
  Given .github/workflows/ci.yml
  Then the unit job's matrix is shards 1 to 9, unit_shard.py is called with 9, and the job is named "… N/9"

Scenario: [S2] Nine shards run every test file once, within six minutes each
  Then every tests/test_*.py is in exactly one of the nine shards, no shard is empty
  And each shard weighs at most 360 s by SECONDS, and a tenth shard is refused
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| ci.yml's shard count, matrix and name | unit | tests/test_scripts.py |
| the nine-shard split | unit | tests/test_scripts.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, all nine unit shards run and pass
in CI, `Story: HARN-038` trailer on the completing commit.

## Breaker rounds
