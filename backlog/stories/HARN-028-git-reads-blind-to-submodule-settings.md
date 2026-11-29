+++
id = "HARN-028"
epic = "HARN"
title = "The ledger's git reads ignore no submodule setting"
wave = 32
depends_on = ["HARN-024"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_breaker.py", "tests/test_ledger.py", "tests/test_doctor.py", "docs/ledger.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-028-git-reads-blind-to-submodule-settings.md"]
dimensions = ["security", "logic"]
invariants = []
risky = true
+++
## Context
**Blocks the next Keelokit release** (coordinator, 2026-11-29).

Found by the coordinator's final breaker on HARN-024 (ESC-421), which fixed it in HARN-024's own read (commit_paths);
it predates HARN-024 elsewhere. git applies `submodule.<name>.ignore = all` from the work tree's `.gitmodules` (and
`diff.ignoreSubmodules`) to the diffs the ledger reads, so a gitlink change at a risky path can be invisible there while
the risky scan (`git log -- <pathspec>`) still sees it:
- `release_only` reads `changed_paths` (`git log --name-only`): a `No-story: release` commit with CHANGELOG.md plus a
  hidden gitlink bump at a risky path reads as touching only the release files, so no RISKY_NO_STORY;
- `change_ids` (`git log --raw`): a "revert" that also bumps a hidden gitlink hashes as a true revert.

Direction (the coordinator's): `--ignore-submodules=none` and `-c diff.ignoreSubmodules=none` on every git read of paths
or changes (or pinned in `hermetic_env`), and a hermetic-env test with a committed `.gitmodules` `ignore = all` for each
read that decides a verdict.

Does NOT do: change what a gitlink is to the rule (it stays a change at its path).

## User story
As the person who owns the project, I want no committed `.gitmodules` setting to hide a change from the ledger, so that
a risky change is judged whatever git is told to ignore.

## Acceptance criteria
```gherkin
Scenario: [S1] A hidden gitlink in a release commit is a risky change
  Given risky.toml on the trunk and a committed .gitmodules with ignore = all for a submodule at a risky path
  When a No-story: release commit changes CHANGELOG.md and bumps that gitlink
  Then check reports RISKY_NO_STORY for it

Scenario: [S2] A hidden gitlink never makes a revert
  Given the same .gitmodules
  When a commit says it reverts a risky commit and also bumps the gitlink
  Then it is no revert

Scenario: [S3] The doctor's scope sees a hidden gitlink
  Given a committed .gitmodules with ignore = all for a submodule outside a story's touches
  When the story's branch bumps that gitlink
  Then doctor --scope names it as a change outside the touches

Scenario: [S4] No tag shadows the doctor's main
  Given origin/main fetched and a tag named origin/main on another commit
  When the doctor compares a branch with main
  Then it reads refs/remotes/origin/main, never the tag
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| release_only and changed_paths blind to submodule settings | integration (real git) | tests/test_breaker.py |
| change_ids blind to submodule settings | integration (real git) | tests/test_ledger.py |
| every diff-family read carries `--ignore-submodules=none` | unit (git_read's argv) | tests/test_breaker.py |
| doctor --scope blind to submodule settings; main ref in full | integration (real git) | tests/test_doctor.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-028` on the completing commit, its breaker rounds recorded below.
