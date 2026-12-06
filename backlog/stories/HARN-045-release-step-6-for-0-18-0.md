+++
id = "HARN-045"
epic = "HARN"
title = "Step 6 of the 0.18.0 release: update from v0.18.0"
wave = 49
depends_on = ["HARN-030", "HARN-044"]
touches = [".github/workflows/ci.yml", "docs/releasing.md", "tests/test_release.py", "backlog/stories/HARN-045-release-step-6-for-0-18-0.md"]
dimensions = ["integrity"]
invariants = ["INV-007"]
risky = true
+++
## Context
Keelokit 0.18.0 changed the template against 0.17.0 (`git diff v0.17.0 v0.18.0 -- template copier.yml` is not
empty), so docs/releasing.md step 6 asks the "update from" row of `.github/workflows/ci.yml` to name v0.18.0. Until it
does, `tests/test_release.py`'s DOC-2 test fails on main and stops the next release. The row is a risky path
(`.keelokit/risky.toml`, `.github/workflows/**`), so, as HARN-030 set out, the move goes in a `Part-of:` commit
under this small risky story, with one cold breaker round on that head and a completing `Story:` commit that only
records the round.

Does NOT do: change the matrix beyond that one row's name and `--update-from` tag, widen any ledger exemption, or
touch `scripts/release.sh`.

## User story
As the person who cuts releases, I want CI to test the upgrade from 0.18.0, so that the next release proves the
upgrade users will actually run.

## Acceptance criteria
```gherkin
Scenario: [S1] CI tests the upgrade from v0.18.0
  Given v0.18.0 is tagged and changed the template against v0.17.0
  When the unit suite runs on main
  Then the "update from" row names v0.18.0 or a later release, never an older one
  And DOC-2 (the row names the last release that changed the template) passes
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the update-from row | unit | tests/test_release.py |

## Definition of done
`scripts/verify.sh` green, DOC-2 passes, CI's "Template (update from v0.18.0)" job green, `Story: HARN-045` on the
completing commit, its breaker round recorded below.

## Breaker rounds
