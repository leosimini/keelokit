+++
id = "HARN-001"
epic = "HARN"
title = "Mutation testing for the guard and the doctor"
wave = 1
depends_on = []
touches = ["scripts/mutation.sh", "scripts/mutation.py", ".github/workflows/mutation.yml", ".github/workflows/ci.yml", ".keelokit/critical.toml", ".keelokit/exceptions.toml", "tests/test_mutation.py", "tests/test_mutation_refusals.py", "tests/test_mutation_isolation.py", "tests/test_guard_mutants.py", "docs/escapes.md", ".gitignore", "scripts/unit_shard.py", "scripts/verify.sh", "scripts/release.sh", "AGENTS.md", "docs/design.md", "backlog/stories/HARN-002-lint-enforcer.md", "backlog/stories/HARN-029-doctor-switches-from-the-trunk.md", "backlog/stories/HARN-001-mutation-testing.md"]
dimensions = ["dx", "packaging"]
invariants = []
risky = true
+++
## Context
MUT-1 asks that critical code keep a mutation score; Keelokit's own Python has no mutation tool,
so the rule has a dated exception until 2027-01-31 (`.keelokit/exceptions.toml`). The guard and
the doctor decide what an agent may do and whether a rule still has its check: a test suite that
misses a changed condition there lets a whole class of bug through.

Does NOT do: mutation testing of the dashboard or of the template's TypeScript (that has
`scripts/mutation.sh` with Stryker already).

## User story
As the maintainer, I want a mutation score for the guard and the doctor, so that I know their tests
would notice a broken check.

## Acceptance criteria
```gherkin
Scenario: [S1] The critical areas are declared
  Given .keelokit/critical.toml
  Then it names the guard and the doctor (both copies) as critical areas with their paths

Scenario: [S2] One command gives the score
  When a contributor runs scripts/mutation.sh
  Then mutmut runs the unit tests against mutants of the critical areas and prints the score per area
  And it exits non-zero when a score is below mutation_break

Scenario: [S3] CI runs it without slowing every push
  Then a mutation workflow runs it weekly and by hand, and the doctor sees the 'mutation' job

Scenario: [S4] The exception goes away
  Then .keelokit/exceptions.toml no longer has MUT-1 and the doctor reports no MUT-1 error
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| mutation.sh exits by score | unit | tests/test_mutation.py |
| critical areas and exception | unit (doctor) | tests/test_doctor.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-001`
trailer on the completing commit, addendum if the result differs.

## Addendum — 2026-11-29
What was built differs from the text above in these points:
- **Measured scores and the break.** `scripts/mutation.sh` with each area's `sample` from critical.toml
  (what the weekly job runs), 2026-11-30, on a machine shared with the breaker rounds and pushes: the guard,
  2912 mutants since HARN-032, at **81.2% (95%: 78.2–83.9)**, 592 killed and 137 survived of 729 tested (1 in 4;
  1 sampled did not compile), in ~338 min unsplit; the doctor, 2996 mutants, at **67.1% (95%: 59.1–74.3)**, 96
  killed and 47 survived of 143 tested (1 in 20; 2 did not compile), in 44 min. Earlier, on the guard as
  HARN-003 left it: 86.9% on 533 of 2214. `mutation_break` goes from the template's 70 to 55, under both lower
  bounds. History: at 1 in 20 the guard scored 52.3% (65 tested), and 55.3% on another sample key, a
  three-point swing that a 65-mutant sample cannot rule out; hence a larger guard sample and the interval
  printed with every score.
- **Stable by construction.** The sample is chosen by a hash of each mutant's line code, the count of
  identical lines before it and its index, never at random, so the same code gives the same score; the key
  is the code as Python's tokenizer reads it, so the script runs on one Python, 3.12 (the weekly job's),
  and refuses another. Each area has its own `sample` (`--sample` overrides it for every area). The guard's
  sample runs as three weekly jobs (`--shard 1/3` to `3/3`, by the same hash, partitioning it exactly), the
  doctor as one, each under `timeout-minutes: 300`, below GitHub's 360: a third of the guard's run plus its
  baseline fits with room.
- **The guard's survivors, killed at the behaviour level.** `tests/test_guard_mutants.py` (28 tests)
  killed 148 of the 179 survivors the 1-in-4 sample first showed. Each test asserts what an agent or a
  person meets (block or allow, and the message), grouped by survivor class with a comment naming it:
  token regexes, command-word tables, ways to remove or move `.keelokit` (`mv -t`, `--target-directory`),
  globs and variables, segments and quoting, heredocs, shell and eval scripts, hook bypasses, git config
  pairs, PowerShell cmdlets, plugin commands, hook-off settings, git internals, `.env` seeding, the
  registry and corrections files, hooked files, accept and reject wrappers, `state.toml` edits, trunk
  moves, the gitleaks config, and `git_run` under a hostile environment. No guard.py change.
- **Found while killing them, pre-existing, left for their own stories:** the guard's `PS_REMOVE`,
  `PS_MOVE`, `PS_WRITE` and `PS_COPY` tables are never read; `rm -rf ~/.cache/keelokit` answers with the
  harness message instead of the marker's; `is_corrections` and `runs_accept` are never called;
  config_problem's hooks-path message cannot be reached from a Bash command (GIT_NO_HOOKS answers first),
  and most of alias_bypass is shadowed by config_problem.
- **Scoped, because a full run takes days.** test_guard + test_guard_corrections take ~3.5 min and
  test_doctor ~4 min, and they run the guard and the doctor as `python3 .keelokit/bin/<file>` copies in
  temporary repos, so mutmut's own runner (the whole suite per mutant) or mutmut 3 (in-process, pytest only)
  could not do it. The script maps once, under coverage with `patch = subprocess`, which test reaches which
  line (the mutmut baseline run), then runs per mutant only those tests, fail-fast, across `--jobs` workers,
  and tests a stable sample of the mutants (`--sample N`: one in N, by a hash of the mutant's line text and
  index, so the same mutants each run while the code is the same; the 1-in-20 set is inside the 1-in-10
  one). The weekly job runs one area per job at the area's own sample; `workflow_dispatch` takes another.
- **mutmut 2's parser.** parso refuses a few constructs Python accepts (an rf-string with `\{`, `f(x := y)`),
  so the hook parses in recovery mode (still byte-for-byte) and skips a sampled mutant that does not compile,
  counting it apart. mutmut starts the tests with SIGINT ignored; the runner restores Python's handler, or
  the guard test that interrupts a hook passes for the wrong reason, and fails under the map.
- **Both copies.** Each area names both copies (CRIT-1 holds for both); `mutate` is the copy the unit tests
  run (the template's). The repo's own guard is the same bytes; its own doctor is the adopted, older harness
  copy that no unit test runs, so it is reported as not mutated (it is replaced at a harness upgrade).
- **CRIT-1 on open stories.** HARN-002 and HARN-029 touch the doctor's area, so they now declare
  `integrity` and INV-006. Done stories that touched the guard or the doctor show the doctor's LOG-304
  warning, never an error.
- **Acceptance tests edited outside test() commits (2026-11-30).** 21c9a77, 6326699, 8db5ee9, e847390 and
  f68d81b are feat/fix commits that also edited tests/test_mutation.py, which `doctor.py --scope HARN-001`
  reports. They are kept as pushed, since pushed history is never rewritten (the coordinator's call); from
  64223f7 on, test edits go only in test() commits. The merge simulation's `doctor --ci` and `ledger check
  --ci` show no error from it.
- **Known limitations (2026-11-30, the coordinator's stopping rule).** Rounds fix every fail-open finding
  (a score better than the truth, or a guard or doctor regression passing CI); these fail closed and stay:
  - Tests that share a process can mask a kill: a test that would kill a mutant alone may pass after
    another left state behind, so the mutant survives. That lowers the score, never raises it, and the
    amount depends on `--jobs` (which tests share a worker); the weekly job and the measurement both run
    on 4 CPUs (round 8).
  - A SIGTERM while the baseline maps coverage leaves that test's own temporary files in TMPDIR; a
    mutant's tests have their own TMPDIR, removed with them (round 8).
  - A second Ctrl-C during the 30 seconds `stop_group` waits skips that wait (round 8, not reproduced).
  - The sample key is pinned to Python 3.12, not to a patch release; a 3.12 patch that changed the
    tokenizer would draw another sample (round 8, not reproduced).
  - A pyproject.toml whose `tool` is an array of tables (`[[tool]]`) hides a `[tool.mutmut]` from the
    config check; mutmut then fails on it, loudly (round 9).
  - A worker mutmut loses mid-mutant (SIGKILL, out of memory) hangs mutmut until the job's timeout, and an
    exception in mutmut's mutate_file leaves mutants untested; both fail the run (round 10).
  - The workflow must match the reviewed text exactly; edit it only together with the test
    (REVIEWED_WORKFLOW in tests/test_mutation.py). Only the timeout's digits may change. A harmless reformat
    fails, on purpose (ESC-492, the coordinator's call).
  - The threat model (the coordinator's call): The score trusts the area's code, its tests, and every
    checkout file those tests execute (for example ledger.py, hooks/, template/.githooks, and modules beside
    the area's file). Those files are reviewed like code and protected by the guard and, once Leo sets it,
    CODEOWNERS. Everything else in the checkout is the threat: config, root modules, compiled code, tests/
    shadows.
  - The trusted places for an executable (the coordinator's call): the directories of the area's own paths,
    tests/, .githooks/, template/.githooks/, hooks/, scripts/ and template/scripts/, reviewed like code
    (scripts/verify.sh and scripts/mutation.sh are risky paths). An executable anywhere else fails the area
    (ESC-507, ESC-508).
  - So a change to a file the area's tests execute can make a mutant run fail where the baseline passed, and
    raise the score (rounds 15 and 24). A module beside any script the area's tests run (the area's file, its
    siblings, and scripts under skills/*/scripts/ that tests execute) is trusted; the follow-up story closes this
    by running those test subprocesses with -I, tests/test_doctor.py's dashboard subprocess included, and widens
    the trusted set to the files the tests execute (the coordinator's call).
  - The checks against the checkout are fail-closed: an importable module at the root, compiled code of any
    kind, anything in tests/ but regular files (a directory, a symlink), a module in tests/ named after a
    library, or an executable outside the trusted places fails the area, even where it would have been harmless.
  - A directory at the copy's root with no Python in it, named after a module some library imports only if it
    exists, can change that library's behaviour; the one seen made mutmut crash, failing the run (round 17).
  - The guard's sample runs in three shards, each scored on its own against the break (the coordinator's design,
    the guard having grown to 2912 mutants): a shard can fail on its own even when the combined score would pass.
  - A dangling symlink in tests/ whose target exists only while a mutant runs was suspected; the one attempt
    failed the run (round 18).
  - The area's tests read other repo files as fixtures or data (the workflow files, the template's rules.toml and
    guard-allow.toml, package.json.jinja, skills' SKILL.md, every tracked file for one doctor check), so a change
    to them can change which mutants are killed; every such kill is a real behaviour change, and few mutants are
    concerned (the coordinator's final breaker; round 25).
  - The unit-shard sync test catches accidental drift (matrix, N, names, a shard missing). A deliberate edit to
    the unit job that changes how its command runs (shell, defaults, env, container, PATH, …) is out of its
    scope; review of the risky path and branch protection cover it (the coordinator's call, rounds 26 and 27).

## Breaker rounds
- Round 1 · head 9b1daeb8700621f92ba7ef5b4bd3f64edff0684f · 4 findings: ESC-429, ESC-430, ESC-431, ESC-432 · fixed in 6326699
- Round 2 · head 7223f4eb9c49ce6fd7b81ae8b68918bffee1316b · 3 findings: ESC-433, ESC-434, ESC-435 · fixed in 7c53683, 5534108
- Round 3 · head bc51d6f708e53d42f20bf067f0610daa7290e3ef · 5 findings: ESC-436, ESC-437, ESC-438, ESC-439, ESC-440 · fixed in bea2e29, 876158c
  - Past the cap: round 4 run by the coordinator's call (2026-11-30)
- Round 4 · head 7e620b87fcd9ea3792edb7e92ac34207b31a4032 · 3 findings: ESC-468, ESC-469, ESC-470 · fixed in d83a38e
  - Past the cap: round 5 run by the coordinator's call (2026-11-30)
- Round 5 · head ba9234fdc7a9d70f11027157ac27cd0e4defafd3 · 6 findings: ESC-471, ESC-472, ESC-473, ESC-474, ESC-475, ESC-476 · fixed in e847390
  - Past the cap: round 6 run by the coordinator's call (2026-11-30)
- Round 6 · head 8a3971eab44fe01017346cdf843fd23186b07934 · 4 findings: ESC-477, ESC-478, ESC-479, ESC-480 · fixed in f68d81b
  - Past the cap: round 7 run by the coordinator's call (2026-11-30)
- Round 7 · head 64223f7c950a711942e34cad89bb7ee0b4e2c0c1 · 4 findings: ESC-481, ESC-482, ESC-483, ESC-484 · fixed in 2c28292, 626d7f9
  - Past the cap: round 8 run by the coordinator's call (2026-11-30)
- Round 8 · head 2f58277771f51ba9c739fc46028fe51f13fb1522 · 1 finding: ESC-485 · fixed in 353a486
  - Past the cap: round 9 run by the coordinator's call (2026-11-30)
- Round 9 · head 365e13a63e2aec8dc236a2e049d321292167b006 · 2 findings: ESC-486, ESC-487 · fixed in 850222b, 3d21d4d
  - Past the cap: round 10 run by the coordinator's call (2026-11-30)
- Round 10 · head 35642c744a246eda09e7d5085e632c47ba0929cc · 1 finding: ESC-488 · fixed in 64cccff
  - Past the cap: round 11 run by the coordinator's call (2026-11-30)
- Round 11 · head 7782eaff35f76b1c30cd4921f87b2b70b9942e48 · 1 finding: ESC-489 · fixed in e0c38c9
  - Past the cap: round 12 run by the coordinator's call (2026-11-30)
- Round 12 · head dcd3362d934697224d1f745f93379eb76f15370d · 2 findings: ESC-490, ESC-491 · fixed in eac4ca1, d2ba222
  - Past the cap: round 13 run by the coordinator's call (2026-11-30)
- Round 13 · head b64f2660e326e0cd1d7bd213d1a3ea17ac1acb20 · 3 findings: ESC-493, ESC-494, ESC-495 · fixed in 633e7f3
  - Past the cap: round 14 run by the coordinator's call (2026-11-30)
- Round 14 · head f48d25dff4adc913405757c474bba4ac08ffc939 · 1 finding: ESC-496 · fixed in f018271
  - Past the cap: round 15 run by the coordinator's call (2026-11-30)
- Round 15 · head eaddac29425ef04f7a22610bf209824b1eb4cc3d · 1 finding: ESC-498 (two more recorded as known limitations, the coordinator's call) · fixed in c6d0fb5
  - Past the cap: round 16 run by the coordinator's call (2026-11-30)
- Round 16 · head 3e0f37cff946c5aa34dcf1bab504a8c9af2f0574 · 1 finding: ESC-499 · fixed in 7d16141
  - Past the cap: round 17 run by the coordinator's call (2026-11-30)
- Round 17 · head 99a3a78113825cbb65ee76cbcdb020fb8a9f89f1 · 2 findings: ESC-500, ESC-501 · fixed in f81d028, 5b2c84c
  - Past the cap: round 18 run by the coordinator's call (2026-11-30)
- Round 18 · head 977a26d62b59e8497a2cff321f56210ec8b361c1 · clean
  - Past the cap: round 19 run by the coordinator's call (2026-11-30), on the guard's split into shards after round 18
- Round 19 · head 8607917653ce4d4015ea5e447d2673a48e96e603 · clean
- Round 20 · head 098a6589dea3f88849b9212d8b2dc3af49b7e0d8 · 1 finding: ESC-504 · fixed in b0ab20d (the coordinator's final cold breaker, after the close)
  - Past the cap: round 21 run by the coordinator's call (2026-11-30)
- Round 21 · head d52cf53c70a9aa89824f5f4d1c9dc17db2ce8293 · 1 finding: ESC-505 · fixed in beb792c
  - Past the cap: round 22 run by the coordinator's call (2026-11-30)
- Round 22 · head 2e6c71040fa14a44ed8a4bfe5cf2b3d606b312bd · 1 finding: ESC-506 · fixed in 898142c
  - Past the cap: round 23 run by the coordinator's call (2026-11-30)
- Round 23 · head 02354f0b579127d3444f08f091d64160b1493af7 · 1 finding: ESC-507 · fixed in 88ac1e2
  - Past the cap: round 24 run by the coordinator's call (2026-11-30)
- Round 24 · head 100b2027e27901935fc121db93877d95b7ffa12e · 1 finding, a module beside a script the doctor's tests run, made a known limitation by the coordinator's call
  - Past the cap: round 25 run by the coordinator's call (2026-11-30)
- Round 25 · head c24fc7a67bb870d33fcd2237fd3e4082c2efdc1f · clean
  - Past the cap: round 26 run by the coordinator's call (2026-11-30)
- Round 26 · head 71b8550fdb3be718ce3b93093d7ff32ed5edf46b · 1 finding: ESC-509 · fixed in cc48dc8
  - Past the cap: round 27 run by the coordinator's call (2026-11-30)
- Round 27 · head 186b90888b0ffb84729327dede6f18260bee0679 · 2 findings: ESC-510 · fixed in 6683f55
  - Past the cap: round 28 run by the coordinator's call (2026-11-30)
- Round 28 · head d0abfe4bc76b1762213190ca439f95d1894e9f81 · clean
  - Past the cap: round 29 run by the coordinator's call (2026-12-01)
- Round 29 · head a2dc07793237b030b9102a194e455bb559d8f5d6 · 1 finding: ESC-511 · fixed in e49dab1 (the coordinator's final cold breaker, after the close)
  - Past the cap: round 30 run by the coordinator's call (2026-12-01)
- Round 30 · head e49dab183a2618e09d8f311cc7e65c5d67c6a4c6 · 1 finding: ESC-512 · fixed in d5403f2; a module beside the area's file, which the area's tests run, is round 24's known limitation
  - Past the cap: round 31 run by the coordinator's call (2026-12-01)
- Round 31 · head d5403f2f2051c1419b13385e6f81cc7d1559e438 · clean
