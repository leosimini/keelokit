+++
id = "HARN-002"
epic = "HARN"
title = "The lint enforcer check reads what a config really enables"
wave = 2
depends_on = []
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_doctor.py", "tests/test_doctor_lint.py", "template/.keelokit/harness/rules.toml", ".keelokit/harness/rules.toml", "template/eslint.config.mjs.jinja", "docs/design.md", "CHANGELOG.md", "backlog/stories/HARN-002-lint-enforcer.md"]
dimensions = ["logic", "dx", "security"]
invariants = []
origin = "bugbash:2026-09-27 LOG-209"
risky = true
+++
## Context
The bug bash of 2026-09-27 found (LOG-209) that the doctor decides whether a `lint:` enforcer is
alive by grepping the config's text: a rule enabled through a spread preset reads as "not enabled",
and one disabled for some files reads as on. Too big for one fix: it needs the linter's own view of
the resolved config.

Does NOT do: support linters other than ESLint.

## User story
As someone whose project enables house rules through a shared preset, I want the doctor to see them
as enforced, so that I don't have to copy rules I already have.

## Acceptance criteria
```gherkin
Scenario: [S1] A preset's rule counts
  Given an ESLint config that enables a rule only through a spread preset
  When the doctor checks the rule's lint enforcer
  Then it reports the rule as enforced

Scenario: [S2] A rule turned off for part of the code is reported
  Given a config that turns the rule off for some files
  Then the doctor says which files the rule doesn't cover

Scenario: [S3] Without node the doctor says so
  Given a machine without node
  Then the doctor reports that it couldn't resolve the config, instead of guessing
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| resolved-config reading | unit | tests/test_doctor.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-002`
trailer on the completing commit, addendum if the result differs.

## Addendum (2026-11-30): how the doctor asks ESLint
- **One node process, the project's own ESLint.** `node --input-type=module -e <script>` with cwd at the root
  imports `eslint` as the project resolves it (`node_modules/eslint`, checked first; never `npx` or a download) and
  asks `calculateConfigForFile` (after `isPathIgnored`) for every file `eslint .` could lint: git's tracked and
  untracked-not-ignored files with a script extension, at most 20000. A rule at warn/error for some file is on;
  never set for a file (outside a `files` block) is its scope, not a hole (the template's own UI-1 sets
  `no-restricted-syntax` for `apps/**` only); explicitly `off` for some files is the S2 report, an error naming up to
  10 of them and the count.
- **Bounded.** 60 s for the whole process group (`start_new_session`, then `killpg` whether it finished or not, so a
  child the config starts neither holds the doctor up nor outlives it); stdout and stderr go to /dev/null; the answer
  comes back in a temp file read up to 1 MiB and checked for shape; an error message is cut to one printable line.
  Any other outcome (no node, no ESLint, a config that throws, an unknown rule, a timeout, no or a bad answer) is
  "couldn't resolve the ESLint config (why), so lint rule X is not checked": an **error**, as any enforcer the doctor
  can't confirm is, never a guess (S3).
- **No grep fallback.** The text match was wrong both ways (LOG-209); as a fallback it would bring the false
  verdicts back exactly where ESLint can't be asked. Unresolved is reported as such instead.
- **Who runs project code.** Reading an ESLint config runs it (JavaScript). The doctor already ran none: the base's
  judge in CI runs before the pull request's code and must run none of it (ESC-424, ESC-426), and the plugin's hooks
  run their own copy with `--root` so that opening a repo runs none of its code (HARN-004). So only the project's own
  copy (`.keelokit/bin/doctor.py` next to the project) resolves, and not for `--brief` (the SessionStart summary, which
  prints no rule lines anyway); every other run warns once that the lint enforcers went unchecked, naming the rules.
  Same trust as `pnpm lint` in verify.sh and CI, which runs the same config. Trade-off: on a pull request the judge
  no longer flags a lint enforcer (it used to, by grep); the own copy does on main (after `pnpm install`) and in
  `scripts/verify.sh` (pre-push).
- **Both copies.** The repo's `.keelokit/bin/doctor.py` has drifted from the template's (another story reconciles
  them); the change is applied to both, and tests/test_doctor_lint.py runs every test against each.
- **Tests use a real ESLint** (10.1.0, the template's major), installed once per machine with npm into the temp dir.

## Breaker rounds
