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

## Breaker rounds
- Round 1 · head 2666efab5017023607600b1fa07bf9e47c63800f · 3 findings (3 LOW), none fail-open · the comment fixed in the commit that records this round
  - LOW, in scope, pre-existing: should unit_shard.py fail or print nothing, `python3 -m unittest -v $(…)` falls back
    to discovering the whole suite, which ends at the 10-minute timeout (fails, never passes). Unreachable today: S2
    and HARN-001's tests keep every shard in range and non-empty. Left as is.
  - LOW, pre-existing: test_template_update has no SECONDS entry (weighed ~8 s by size); at ~60 s its shard would
    weigh ~335 s, still under 360. Measuring it is HARN-033's (weights).
  - LOW, introduced: ci.yml's comment read as if HARN-037 brought seven shards; reworded. The ~376 s is under
    HARN-033's weights, not main's (main's give 329–334 s at seven).
  - Held: all 29 modules once each at eight, none empty, `9 8` refused; name/matrix/count parsed in sync (exclude,
    include, if, continue-on-error, shell, defaults, env, non-int, duplicate shard all fail); the relaxed LEDGER-010
    check still fails size and round-robin splits at 3, 7 and 8; no other 7-shard reference.
- Round 2 · head de5d619d03bc32678c12a32f267686acb6ca579d · clean
  - Held: ci.yml parses (PyYAML) with only the shard count changed (name, matrix, unit_shard.py's argument); all 29
    modules once each at eight, none empty, `9 8` refused; every shard ≤ 360 s; UnitShardTest green. Round 1's
    pre-existing empty-shard fallback seen again (runs the whole suite, fails by timeout, never passes empty).
