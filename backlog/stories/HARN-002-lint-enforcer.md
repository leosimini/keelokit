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
  asks `calculateConfigForFile` (after `isPathIgnored`) about every file git lists, tracked and untracked-not-ignored,
  script extensions first, at most 20000 (ESLint answers for the ones it lints, whatever their extension; names that
  are not UTF-8 are counted in a warning, not asked about). A rule at warn/error for some file is on. A hole, the S2
  report (an error naming up to 10 files and the count): a file where the config turns it `off`; one where a
  configuration comment does (`/* eslint rule: off */`, unless `linterOptions.noInlineConfig`); one where the rule is
  not set under another config file than the ones that enable it (ESLint 10's per-directory lookup:
  `findConfigFile`, a nested config that does not extend the root's). Not set under an enabling config is that
  config's scope, not a hole (the template's own UI-1 sets `no-restricted-syntax` for `apps/**` only). The disable
  directives in comments are QA-4's: the guard blocks adding one (and the word itself, so the doctor can't name it).
- **Bounded.** 60 s for the whole process group (`start_new_session`, then `killpg` whether it finished or not, so a
  child the config starts in the group neither holds the doctor up nor outlives it; one that leaves the group, a
  detached daemon, is out of reach without a cgroup, and nothing waits for it); stdout and stderr go to /dev/null; the
  answer comes back in a temp file opened non-blocking, without following a link, only if it is a regular file, read
  up to 1 MiB and checked for shape; the temp dir's cleanup ignores errors; error messages and file names are printed
  as one printable line.
  Any other outcome (no node, no ESLint, a config that throws, an unknown rule, a timeout, no or a bad answer) is
  "couldn't resolve the ESLint config (why), so lint rule X is not checked": an **error**, as any enforcer the doctor
  can't confirm is, never a guess (S3).
- **No grep fallback.** The text match was wrong both ways (LOG-209); as a fallback it would bring the false
  verdicts back exactly where ESLint can't be asked. Unresolved is reported as such instead.
- **Who runs project code.** Reading an ESLint config runs it (JavaScript). The doctor already ran none: the base's
  judge in CI runs before the pull request's code and must run none of it (ESC-424, ESC-426), and the plugin's hooks
  run their own copy with `--root` so that opening a repo runs none of its code (HARN-004). So only the project's own
  copy (`.keelokit/bin/doctor.py` next to the project, not run with `--root`, with neither `.keelokit` nor
  `.keelokit/bin` a link) resolves, and not for `--brief` (the SessionStart summary, which
  prints no rule lines anyway); every other run warns once that the lint enforcers went unchecked, naming the rules.
  Same trust as `pnpm lint` in verify.sh and CI, which runs the same config. Trade-off: on a pull request the judge
  no longer flags a lint enforcer (it used to, by grep); the own copy does on main (after `pnpm install`) and in
  `scripts/verify.sh` (pre-push).
- **Both copies.** The repo's `.keelokit/bin/doctor.py` has drifted from the template's (another story reconciles
  them); the change is applied to both, and tests/test_doctor_lint.py runs every test against each.
- **Tests use a real ESLint** (10.1.0, the template's major), installed once per machine with npm into the temp dir.

## Breaker rounds
- Round 1 · head b7a903413fa7e6ba53bbf57da96f90d32bb99aae · 8 findings (1 HIGH, 4 MEDIUM, 3 LOW) · fixed in the commit that records this round, but B1-7 (pre-existing)
  - HIGH, in scope (a regression): a file name that is not UTF-8, any extension, tracked or untracked, crashed the
    doctor with a traceback (`git ls-files` decoded strictly). Now read as bytes; such names are counted in a
    warning. Probe: breaker1/probes/p4_nonutf8_name.py, p4b_untracked_nonutf8.py.
  - MEDIUM, in scope: a config that made the answer file a FIFO hung the doctor past LINT_TIMEOUT (the read came
    after the wait). The answer is opened non-blocking, no link followed, and read only if it is a regular file.
    Probe: p3_fifo_answer.py.
  - MEDIUM, in scope: a detached child writing beside the answer made the temp dir's cleanup raise (a traceback),
    and outlived the doctor. The cleanup ignores errors; a child that leaves the process group is documented as out of
    reach. Probe: p6_detached_child.py.
  - MEDIUM, in scope in part: a rule turned off by a comment in the files read as enforced. `/* eslint rule: off */`
    is now a hole (unless `noInlineConfig`); the disable directives are QA-4's, the guard's, which blocks adding one
    (a first fix that spelled the word apart to name it was refused as getting around the guard). Probe:
    p1_inline_disable.py.
  - MEDIUM, in scope: a nested `apps/web/eslint.config.mjs` that never sets the rule (ESLint 10 looks up the config
    per directory) read as the rule's scope. A file where the rule is unset under a config file other than the ones
    that enable it is a hole. Probe: p9_nested_config.py.
  - LOW, in scope: only script extensions were asked about, so a rule turned off for `**/*.es6` went unseen. Every
    file git lists is asked about, script extensions first under the cap. Probe: p11_other_ext.py.
  - LOW, pre-existing (the grep had it): only the severity is compared, so a later block that re-sets
    `no-restricted-syntax` with other options for some files drops the house selector there. Not fixed: noted for
    the coordinator (it needs `lint:<rule>#<option>` in rules.toml). Probe: p2_options_override.py.
  - LOW, in scope: a project whose `.keelokit/bin` links to the plugin's copy made the plugin's `--root` run resolve
    the config. Resolving now also needs no `--root` and no link at `.keelokit` or `.keelokit/bin`. Probe:
    p7_plugin_symlink.py. Also fixed: file names with control characters or a newline were printed raw.
  - Held: 20000 files (7.7 s, the cap warning); the judge, `--brief` and `--root` in the normal layout ran no code;
    a directory named eslint.config.mjs, a .ts config without jiti, odd rule names (`__proto__`, NUL) resolve or say
    couldn't resolve; ESLint 8.57 with .eslintrc `overrides`; executing the config widens nobody's trust (`pnpm lint`
    runs it in the same places). Probes under the session's scratchpad breaker1/probes/.
