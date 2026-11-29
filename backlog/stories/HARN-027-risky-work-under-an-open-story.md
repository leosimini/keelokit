+++
id = "HARN-027"
epic = "HARN"
title = "Risky work under a story that never closes is still judged"
wave = 31
depends_on = ["HARN-022"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "tests/test_breaker.py", "docs/ledger.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-027-risky-work-under-an-open-story.md"]
dimensions = ["logic", "dx"]
invariants = []
risky = true
+++
## Context
Found while building HARN-024 (coordinator, 2026-11-29); it predates HARN-024 (HARN-021, HARN-022). Risky work under a
story that never closes is never judged: `Part-of: <open story>` on a risky path passes in the pull request and on the
trunk. RISKY_NO_STORY needs no story named, RISKY_AFTER_CLOSE a closed one, and BREAKER_* look only at stories a
`Story:` commit closes, so a story kept open forever (or a throwaway story file) carries risky changes to the trunk
with no breaker round and no person's Decision. An upkeep story left open after its upgrade is the same case.

Direction to weigh (the coordinator's notes, nothing decided yet):
- an open risky story's `Part-of:` work on a risky path needs a round within N days of reaching the trunk, or before
  the next release tag (`ledger.py --release` already knows what a version holds); or
- at least a warning that lists the open stories carrying risky work on the trunk, with their oldest such commit, so
  the release check (docs/releasing.md, step 1) and `/keelokit` show it.

Does NOT do: change how a closed story's rounds are judged.

## User story
As the person who owns the project, I want risky work that reached the trunk under an open story to be visible and
judged, so that keeping a story open is no way around the breaker rule.

## Acceptance criteria
```gherkin
Scenario: [S1] Risky work under an open story is reported
  Given risky.toml on the trunk
  When a commit with Part-of: <an open story> that changes a risky path reaches the trunk
  Then check reports it, naming the story and the commit
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| risky work under an open story | integration (real git) | tests/test_breaker.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-027` on the completing commit, its breaker rounds recorded below.
