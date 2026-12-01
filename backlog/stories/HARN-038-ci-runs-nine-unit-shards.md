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
- Round 1 · head f733f5cbd14f83aa6363ec0c6f2a71ef299afea9 · 2 findings (2 LOW, pre-existing), none fail-open · nothing to fix
  - LOW, pre-existing: should unit_shard.py fail or print nothing, `python3 -m unittest -v $(…)` falls back to
    discovering the whole suite, which ends at the 10-minute timeout (fails, never passes). S2 and HARN-001's tests
    keep every shard non-empty. Left as is (HARN-037 round 1 saw it too).
  - LOW, pre-existing: a step before the unit step that changes PATH or edits tests/ or scripts/ is left to review
    (ci_shards' docstring says so). Untouched here.
  - Held: all test files once each at nine, none empty, `10 9` refused, loads 300–303 s; LEDGER-010's balance at 9;
    the generalized mutation table derives its count from the strictly parsed real workflow, every edit guarded
    against a no-op, "commented matrix" and "step if" still drop shard k; count 10, matrix 1..8, a duplicate shard,
    `'1'`/`1.0`, include, working-directory, job `if: false`, `|| true` all fail the sync check and HARN-038 S1; a
    consistent revert to eight passes HARN-037's generalized S1 but fails HARN-038 S1; no live reference to eight
    shards left.
- Round 2 · head 4d35ccbd7fed4873a47dc006b4ca42df2e96e8c8 · clean
  - Held: `unit_shard.py n 9` for 1..9 covers every tests/test_*.py once, none empty, `10 9` and `0 9` refused; ci.yml
    parses (PyYAML) with only the shard count changed (name, matrix, unit_shard.py's argument); each mutation of the
    HARN-001 table fails for its reason at k = 9; HARN-038 S1/S2 pin nine, so the generalized HARN-037 S1/S2 lose
    no strength; no live reference to eight shards.
