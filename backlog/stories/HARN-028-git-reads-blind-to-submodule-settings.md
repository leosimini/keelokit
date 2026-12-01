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

## Audit (2026-11-29)
What git does, checked with git 2.43 in a scratch repo: `submodule.<name>.ignore` comes from the work tree's
`.gitmodules` (else the index's, else HEAD's) and applies to every commit a diff reads, whatever that commit holds; a
`-c diff.ignoreSubmodules=none` (or a GIT_CONFIG_COUNT pin) does NOT override it, only `--ignore-submodules=none`
does. `diff.ignoreSubmodules` in the repository's config hides gitlinks from the porcelain (`log`, `diff`, `show`),
not from `diff-tree`; the pin overrides it. The revision walk's pathspec pruning (`git log -- <pathspec>`,
`rev-list -- <pathspec>`, the risky scan's commit selection) uses its own change callback and sees every gitlink,
with or without `.gitmodules`. `merge-tree` has no such setting (it takes no `--ignore-submodules`). `status`,
`status.submoduleSummary` and `submodule.recurse` steer nothing the ledger runs: it runs no `status`, `checkout`,
`grep` or `ls-files --recurse-submodules`; its fetches reach only populated submodules (`fetch.recurseSubmodules`
on-demand), and CI's clone populates none.

The fix is one place: `git_read` (every hermetic read; `git_read_attr_free` goes through it) adds
`--ignore-submodules=none` after the subcommand of a diff command (`submodules_seen`, DIFF_COMMANDS), and READ_PINS pin
`diff.ignoreSubmodules=none` and `diff.submodule=short`. The reads it reaches:

| Read | What it decides |
|---|---|
| `changed_paths` (`log --name-only`) | `release_only` (RISKY_NO_STORY's release exemption), and the paths a delegated or reviewed correction's commit touched |
| `change_ids` (`log --raw`) | whether a "revert" is a true revert (states, closes, RISKY_AFTER_CLOSE) |
| `commit_paths` (`diff-tree --raw`, ESC-421) | the upkeep footprint; it already carried the option |
| the risky scan's `diff-tree --stdin --raw -- <spec>` and `raw_pair_states` | which risky paths a commit or a merge changes |
| `log --merges --cc --name-only`, `log -m --diff-merges=separate --raw` | a merge's own risky change, with `merge-tree` and `merged_view` |
| `diff-tree -r --name-only` / `-p`, `log -p` (patch ids) | the swarm's net change and cherry-pick matching |
| `log --diff-filter=A --name-only`, `log --first-parent --raw`, `log --full-history --raw` | story file versions, risky.toml's adds, the trunk's risk history |
| `diff --name-only` (snapshot), `log --name-only --stdin` | the snapshot's changed paths, story files named by a commit |
| `log --format=...` with no diff output, `rev-list`, `cat-file`, `ls-tree`, `merge-tree`, `show <rev>:<path>` | no diff: unaffected (the option is harmless on `log`/`show`) |

The ledger's `git_out` calls (config, rev-parse, `log -1 --format=%ct`, ls-remote) read no diff. In doctor.py the
verdict of `--ci` reads no diff (rev-list, `log --format`, `show <ref>:moves.toml`); `--scope` (`diff --name-only`,
`show --name-only`, the builder's local scope check) and `--critical --changed` (`diff --name-only`) did, and take the
option now. A gitlink stays a change at its path (Does NOT): seen, it already fails a release-only commit and a
look-alike revert, so no gitlink-specific rule is needed (ESC-421's upkeep rule stays as it is).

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
| release_only and changed_paths blind to submodule settings | integration (real git) | tests/test_breaker_stories.py |
| change_ids blind to submodule settings | integration (real git) | tests/test_ledger.py |
| every diff-family read carries `--ignore-submodules=none` | unit (git_read's argv) | tests/test_breaker_stories.py |
| doctor --scope blind to submodule settings; main ref in full | integration (real git) | tests/test_doctor.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-028` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
- Round 1 · head 11310bc4b8c373a22fcc1aba1f4417c77f255c95 · clean
  - Probes: /tmp/breaker1-HARN-028/probes/p1.sh (every diff read the ledger uses, with and without the option, on a
    committed `.gitmodules` `ignore = all` and an evil merge bumping the gitlink itself) and probe_diff.py (verdicts
    with and without the hiding `.gitmodules`, identical: a No-story gitlink bump, an evil trunk merge, the same in a
    pull request with `--ci`, a Part-of bump after the close, a revert that also bumps a hidden gitlink). Read, not
    findings: no read outside git_read diffs; `diff.submodule=short` is git's default; the ledger never diffs against
    the work tree, so a populated, dirty submodule adds no path. Not attempted, LOW at most: doctor --scope's rename
    detection may show an outside file moved into docs/ under its exempt name only (local check, pre-existing).
