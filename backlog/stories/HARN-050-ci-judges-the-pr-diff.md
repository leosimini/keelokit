+++
id = "HARN-050"
epic = "HARN"
title = "CI judges every commit a pull request brings with the pre-commit's rules"
wave = 54
depends_on = ["HARN-036", "HARN-049"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", ".github/workflows/ci.yml", "tests/test_guard_ci_range.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/design.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-050-ci-judges-the-pr-diff.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-036's residuals for the CI re-scan story"
+++
## Context
CI judges a pull request's content with gitleaks only (SEC-1); `ci.yml` never runs the guard's pre-commit judge. The
pre-commit's rules (SEC-1, SEC-2, QA-4's registry, corrections, approval table and test-tamper patterns, DB-1) hold
only where the hooks ran, so a commit made without them reaches main unjudged: a clone without `core.hooksPath`, an
edit made in GitHub's web editor, a conflict resolved on GitHub, a hook judging against a forged local origin/main.
HARN-036 named it a residual: the hooks and the guard run from the working tree, and the environment chooses their
programs.

Does NOT do:
- Change the Claude hook's command reading (`bash_problem` and the text readers): out of scope.
- See the person's yes (`git -c keelokit.allowTamper=true commit`): CI cannot see a commit's command line, so a commit
  that needed it fails the check, and the person merges past it (their call, as with any red check). The failure
  says which rule failed and that only the person can merge past it; no approval channel in the repository opens it.
- Block a push to main: the job judges `before..after` of a push to main too, but the push has landed; a failed run
  on main only makes it visible. A push that created main (before all zeros) or rewrote it (before not in after's
  history, read from the graph, never from the event) is not judged, and the run says so in a notice. A push whose
  run never starts (`[skip ci]` in its message) is not judged either.
- Excuse a merge of an entry the person revoked since: if the person removes a registry entry (or a delegating
  approval table) on main after a branch merged the main commit that held it, that pull request's next run fails on
  the earlier merge. That is fail-closed, and both pre-commits refuse the same merge.
- Excuse a merge of a registry entry main rewrote since: a later main edit that grants nothing new but rewrites an
  entry's reason, approver or expiry (or the approval table's sample or mode) makes a pull request's earlier merge
  of main fail on its next run. That is fail-closed, and the four registry changes main has seen were all additions.
- Hold every path of a clean git merge of an old main commit to main's copy now: a path main has changed since is
  excused unless it is a migration or an .env file. Nothing new reaches main's tree, since GitHub's merge restores
  main's copy.
- Pass a conflict resolved by taking main's copy whole when main then edits that file again: the pull request's next
  run fails on that merge if a rule fires on main's copy (test files holding the person's patterns, the corrections
  file). That is fail-closed, the pre-commit at the new tip refuses it too, and it has never happened in real history.
- Judge an octopus merge (more than two parents): it fails, asking for a chain of two-parent merges.
- Change the template's CI (a follow-up story ships the job to generated projects).

## User story
As the person who owns the project, I want CI to judge every commit a pull request brings with the very rules the
pre-commit hook applies, read from stored objects against the trunk GitHub merges into, so that a commit made where no
hook ran cannot land what the hook would have refused.

## Acceptance criteria
```gherkin
Scenario: [S1] Every commit the pull request brings is judged on its own diff
  Given a pull request into main whose commits include one, anywhere in the range, that adds a secret, commits an .env
    file (any case: `.ENV`, `x.Env`), adds a test-tamper pattern (directly, in a file reached through a symlink's
    target, or split over two lines), changes the QA-4 registry, the corrections file or the approval table, or
    changes a migration main already has
  And a later commit of the same pull request undoes it
  Then the CI judge fails, naming the commit and the rule

Scenario: [S2] A merge commit is judged against every parent
  Given a merge in the pull request whose own resolution (a path that is no parent's clean 3-way result) drops or
    changes main's newly landed migration, drops main's corrections rows or a line of docs/escapes.md, or adds a
    secret, an .env file or a QA-4 pattern
  Then the CI judge fails, naming the merge
  And a path the merge had to resolve by hand (no clean 3-way result) is judged against every parent
  And an octopus merge fails
  And a clean merge of main into the branch, or of two branch commits, is not judged for what its parents bring

Scenario: [S3] DB-1 holds against the trunk GitHub merges into
  Given a commit that adds a file at a migration path main already has, with other content
  Then the CI judge fails
  And the same migration added byte for byte as main has it passes

Scenario: [S4] The judge is the trunk's and reads stored objects only
  Given a pull request that changes the guard, a work-tree file the checkout leaves behind, PATH, GIT_EXEC_PATH or any
    GIT_* variable of the job, or a local ref named origin/main
  Then the judge that runs is the base's guard.py, with git at /usr/bin/git, no environment git variable, no system or
    global config, and it reads commits, trees and blobs through objects that hash to their names
  And the base it judges against is the commit GitHub merged into, on the freshly fetched main
  And the event's base commit is main's freshly fetched tip or on its history, or the job fails
  And whether the base's guard has `git-ci` is asked of that guard (its exact answer with no arguments); only the
    exact answer of a guard without the mode lets the change's own committed guard judge, with a loud warning, and
    any other answer fails the job

Scenario: [S6] A push to main is judged after the fact
  Given a push to main whose new commits break a pre-commit rule
  Then the job fails on main (it can't undo the push)
  And a push that created or rewrote main is skipped with a notice, never a crash

Scenario: [S5] Ordinary pull requests pass
  Given a pull request that only adds a story's files, tests, code and docs, with merges of main
  Then the CI judge passes
  And the job adds no more than a minute to the pull request's CI
```
The guard still only blocks or lets a commit through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| `guard.py git-ci <base> <head>`: the range, per-commit listings, merges against every parent, DB-1 against the base | real git | tests/test_guard_ci_range.py |
| the CI job: base's guard, the probe, the event's base, pushes to main, pinned programs and environment | unit (workflow text) and the step run by bash in real git | tests/test_guard_ci_range.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
the CI time added measured, `Story: HARN-050` on the completing commit, its breaker rounds recorded below.

## Notes
- 3e8fd43 added the tests for the coordinator's design changes (push mode, the probe, octopus merges, S4) in the
  feat commit instead of a `test(HARN-050)` commit; `doctor.py --scope HARN-050` flags it. Those tests are new cases,
  and no existing case's expectation was weakened.

## Addendum — 2026-12-12
What was built differs from the story as first written, each change made in the sections above during the build:
- Pushes to main are judged too (S6), after the fact: the story first left them out. A push that created or rewrote
  main skips with a notice; a base that is no object name or no commit fails.
- No bootstrap: the base's guard is probed with no arguments, and only the exact answer of a guard without `git-ci`
  lets the change's own committed guard judge, with a loud warning.
- An octopus merge fails; a path a merge resolved by hand is judged against every parent.
- The five breaker rounds added the known limitations under Does NOT do, all fail-closed or with nothing new
  reaching main's tree.

CI time added, measured: the `Commit judge` job took 8–10 s on this pull request's runs, and the judge itself
0.3–6 s on real pull requests replayed from this repository's history. It runs beside the unit shards (about 7
min), so a pull request's CI takes no longer (S5).

## Breaker rounds
- Round 1 · head 2855e7c769c54dfba6f53235cb8d64388e64d8a3 · 4 findings (2 fail-opens in merges, 1 over-block on escapes.md, 1 pre-commit regression on .env exemptions) · fixed in the commit that records this round
- Round 2 · head f7d838d52bd4e73c0cd347632e3136a3f414714f · 3 findings (2 fail-opens in merges of landed commits, 1 fail-open in push-run concurrency) · fixed in the commit that records this round
- Round 3 · head 25e22c9981e2c65e4799405e79163aec11aee430 · 1 finding (a fail-open in a merge's excused paths) · fixed in the commit that records this round
- Round 4 · head 08297ff2e11e96fe4ae3e09fee537a48ee2f9a37 · 1 finding (a fail-open in a clean merge of a landed commit) · fixed in the commit that records this round
- Round 5 · head d476aba63b3a8828167dfb8c57a023670f62dea8 · clean
