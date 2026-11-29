+++
id = "HARN-030"
epic = "HARN"
title = "Step 6 of a release goes under a risky story (update from v0.17.0)"
wave = 34
depends_on = ["HARN-021"]
touches = [".github/workflows/ci.yml", "docs/releasing.md", "scripts/release.sh", "tests/test_breaker.py", "backlog/stories/HARN-030-release-step-6-under-a-story.md"]
dimensions = ["integrity"]
invariants = ["INV-007"]
risky = true
+++
## Context
Keelokit 0.17.0 changed the template, so docs/releasing.md step 6 asks the "update from" row of
`.github/workflows/ci.yml` to name v0.17.0; until it does, `tests/test_release.py` (DOC-2) fails on main. For 0.16.0
this was a one-line `No-story: release` commit (89f406c). Since HARN-021, `.github/workflows/**` is in
`.keelokit/risky.toml`, and the ledger's `release_only` exempts only the release files (CHANGELOG.md,
`.claude-plugin/plugin.json`, package.json), so that commit is now RISKY_NO_STORY. Step 6 is therefore the work of a
small risky story of its own; this one does it for 0.17.0 and says so in docs/releasing.md and in
`scripts/release.sh`'s reminder.

Does not: widen `release_only` or any other ledger exemption. The judge stays as it is.

## User story
As the person who cuts releases, I want step 6 to say how it lands under the risky-path rule, so that the next
release's upgrade test moves without a refused commit or a hole in the rule.

## Acceptance criteria
```gherkin
Scenario: [S1] A No-story release commit that moves the update-from row is refused
  Given a trunk carrying this repo's risky.toml and a ci.yml whose row names v0.16.0
  When a commit with `No-story: release` moves only that row to v0.17.0
  Then ledger.py check reports RISKY_NO_STORY

Scenario: [S2] The same move under an open risky story is judged by the story's rounds
  Given a planned risky story touching .github/workflows/ci.yml
  When the row's move carries `Part-of:` (or `Story:`) of that story
  Then there is no RISKY_NO_STORY, and the close needs its breaker rounds
```

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the row names v0.17.0 (DOC-2 passes),
`Story: HARN-030` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
- Round 1 · head 2813a7ed4eaa8c4967c407f6a19203103e5de522 · clean
  - Probes: /tmp/breaker1-HARN-030/probes/probe_harn030.py (a No-story release commit moving the row with and
    without CHANGELOG.md, still RISKY_NO_STORY; the move with no trailer; risky.toml without `.github/workflows/**`
    makes S1 fail, so the tests are not vacuous; the docs' steps followed exactly close clean; a risky change in the
    Story: commit is BREAKER_STALE; a round on an unreachable head is BREAKER_BAD_ENTRY). DOC-2 fails before the move
    and passes after it; v0.17.0 changed the template against v0.16.0; ci.yml's diff is the one row. Nit taken: step 6
    now says the completing commit only records the round. Not attempted: verify.sh in full, the full test_breaker
    suite, test-template.sh --update-from v0.17.0 (CI runs them).
