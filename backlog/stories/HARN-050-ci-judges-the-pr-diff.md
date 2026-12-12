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
  that needed it fails the check, and the person merges past it (their call, as with any red check).
- Judge a push to main: a person's direct push is theirs (and the doctor and ledger already run on main).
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
| the CI job: base's guard, pinned programs and environment, a bootstrap when the base has no `git-ci` | unit (workflow text) and real git | tests/test_guard_ci_range.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
the CI time added measured, `Story: HARN-050` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
