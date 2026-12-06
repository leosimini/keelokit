+++
id = "HARN-002"
epic = "HARN"
title = "The lint enforcer check reads what a config really enables"
wave = 2
depends_on = []
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_doctor.py", "tests/test_doctor_lint.py", "template/.keelokit/harness/rules.toml", ".keelokit/harness/rules.toml", "template/eslint.config.mjs.jinja", "docs/design.md", "CHANGELOG.md", "backlog/stories/HARN-002-lint-enforcer.md"]
dimensions = ["logic", "dx", "security", "integrity"]
invariants = ["INV-006"]
origin = "bugbash:2026-09-27 LOG-209"
risky = true
+++
## Context
The bug bash of 2026-09-27 found (LOG-209) that the doctor decides whether a `lint:` enforcer is
alive by grepping the config's text: a rule enabled through a spread preset reads as "not enabled",
and one disabled for some files reads as on. Too big for one fix: it needs the linter's own view of
the resolved config.

Does NOT do: support linters other than ESLint.

Known limitations (recorded, not fixed: the coordinator's stopping rule after round 10, and the scope decisions):
- Rule options are not compared, configuration comments included: a later block or `/* eslint rule: "error" */` that
  re-sets `no-restricted-syntax` without the house selector reads as on (pre-existing, the grep had it too).
- Disable directives in comments are QA-4's, the guard's: it blocks adding one.
- The lint command line is never read (`-c`, `--no-inline-config`, `--rule`, ESLint 9's config lookup flag).
- A rule some config block turns on but that is set for no file reads as "enabled for no file in the repository yet",
  a warning, whatever its patterns: no glob is matched, so a scope ESLint can never reach reads the same way.
- A rule on for at least one real file is alive however few; partial coverage is a warning naming the files.
- Processor corner cases: the pass-through check compares the BOM-less text (ESLint compares raw texts);
  @eslint/markdown's recipe reports one cause twice; a crafted block filename climbing onto a real file hides that
  file's comment hole.
- ESLint 8: only script extensions are asked about, overrides reached through a package `extends` are not read.
- A broken nested config in an ignored directory makes ESLint's own isPathIgnored throw: every rule "couldn't resolve".
- Type-aware linting of a large Vue or Svelte project can pass the 60 s bound: the processor sends every component
  to the probe pass, which parses it fully (ESC-1077).
- Nested configs with none at the root read as "no ESLint config at the repository root"; files past 20000 are warned
  about, not asked; a child process that leaves the process group can't be stopped; a config written to lie to the
  doctor is the project's own code.
- ESLint 8.23 to 8.56 with eslint.config.js reads as couldn't resolve, by Leo's call: upgrade to 8.57 (ESC-1086).
- ESLint 8.0 to 8.49 in eslintrc mode reads as couldn't resolve when a file mentions eslint: upgrade to 8.57 (ESC-1007).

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
  asks `calculateConfigForFile` (after `isPathIgnored`) about every file git lists, tracked (inside submodules too)
  and untracked-not-ignored, script extensions first, at most 20000 (ESLint 8's eslintrc mode answers for any file,
  so there only script extensions are asked about; a failed listing is "couldn't resolve" (ESLint answers for the ones it lints, whatever their extension; names that
  are not UTF-8 are counted in a warning, not asked about). A rule at warn/error for some file is on. A hole, the S2
  report (a **warning** naming up to 10 files and the count, while the rule is on for some file: a carve-out for
  tests or legacy code is ordinary configuration, the coordinator's correction after round 3; off everywhere, or no
  file it is on for, stays an error): a file where the config turns it `off`; one where a
  configuration comment does as ESLint itself reads it (the files that may hold one, `eslint` and a space in any
  language's comment syntax, and the files a processor splits into code blocks, are linted with an in-memory probe
  rule, alone where ESLint has `ruleFilter`, that asks `SourceCode#applyInlineConfig`; each code block is judged by its
  own config; the last comment for the rule wins; none where `noInlineConfig`; a file the probe never reached that
  did not fail to parse is "couldn't resolve"); one where the rule is not set under another config file than the ones
  that enable it (ESLint 10's per-directory lookup, `findConfigFile`; in ESLint 8's cascade, the nearest `root: true`
  `.eslintrc*` or `package.json` `eslintConfig`, else the topmost, since one that is not root extends its parent). Not set under an enabling config is that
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
- **A scope no file is in yet** (CI's "Template (site)" job on the pull request: a fresh site has only an .astro page,
  so UI-1's `no-restricted-syntax`, set for `apps/**/*.{ts,tsx}`, is on for no file). When a rule is on, off and
  commented for no file (config files aside), the doctor reads the config files' exported blocks (presets spread,
  never the text; ESLint 8's overrides and relative `extends`): if a block turns it on, a warning, "enabled for no
  file in the repository yet", lists their `files` patterns for information only; if none does, "not enabled" stays
  an error. No glob is matched (the coordinator's decision after round 7: rounds 4-7 kept finding the doctor's own
  matching, and then its sampling through ESLint, out of step with ESLint's).
- **No grep fallback.** The text match was wrong both ways (LOG-209); as a fallback it would bring the false
  verdicts back exactly where ESLint can't be asked. Unresolved is reported as such instead.
- **Who runs project code.** Reading an ESLint config runs it (JavaScript). The doctor already ran none: the base's
  judge in CI runs before the pull request's code and must run none of it (ESC-424, ESC-426), and the plugin's hooks
  run their own copy with `--root` so that opening a repo runs none of its code (HARN-004). So only the project's own
  copy (`.keelokit/bin/doctor.py` next to the project, not run with `--root` naming another directory, with neither
  `.keelokit` nor `.keelokit/bin` a link) resolves, and not for `--brief` (the SessionStart summary, which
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
- Round 2 · head a7c187e2f0c57ead3366560802bd09af56180889 · 10 findings (1 MEDIUM, 9 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (round 1's comment fix): severities ESLint reads as off in a comment (`-0`, `00`, `0x0`, `.0`,
    `0e0`) read as on. B2-2 (a comment past the first MiB), B2-3 (a linked file), B2-6 (comment text in a string, a
    comment turned back on: false fails) and B2-7 (a file of unclosed `/*`: quadratic regex, every rule unresolved)
    came from the same text scan. All five are gone with it: ESLint reads the comments (the probe rule above), and a
    file is only searched, linearly and whole, for `/* eslint `. Probes: breaker2/probes/p1_comment_severity_forms.py,
    p2_comment_reads.py, p5_symlinked_source.py, p7_comment_regex_quadratic.py.
  - LOW, in scope: files inside a git submodule were never asked about (`git ls-files` lists the gitlink). The tracked
    list now recurses into submodules. Probe: p9_submodule_files.py.
  - LOW, in scope: ESLint 8's `.eslintrc` cascade (a nested `root: true` that never sets the rule) read as scope. The
    governing config there is the nearest `.eslintrc*`. Probe: p8_eslintrc_cascade.py.
  - LOW, in scope (fails closed): a looping `.keelokit/bin` link crashed the judge on Python 3.11 and 3.12 (`resolve()`
    raises there). The links are tested first and a failed resolve means not the own copy. Probe:
    p3_judge_symlink_loop.py.
  - LOW, in scope: an unreadable `node_modules` above the project raised PermissionError; now "couldn't resolve".
    Probe: p4_unreadable_parent_node_modules.py.
  - LOW, in scope: a failed `git ls-files` (dubious ownership) read as "ESLint lints no file"; now "couldn't resolve
    (git ls-files failed: …)". Probe: p6_git_listing_fails.py.
  - Held: the judge, the plugin's `--root` and `--brief` ran no config; round 1's fixes (FIFO, non-UTF-8 names,
    control characters, nested flat configs, other extensions) re-run clean; the answer's size and shape checks.
    Pre-existing, noted: nested configs with none at the root read as "no ESLint config at the repository root"; the
    own copy's git calls inherit `GIT_*` from the environment, as every other git call of the own copy does.
- Round 3 · head 22c4f895313a62571f8c6a4acb6c565a4fa1f020 · 5 findings (1 MEDIUM, 4 LOW) · fixed in the commit that records this round; the cap: a person decides what follows
  - MEDIUM, in scope: a processor's code blocks (@eslint/markdown's `README.md/0_0.js`) were never asked about, so a
    config hole for them (the plugin's own `configs.processor` turns `no-unused-vars` off there) or a comment inside a
    block read as on. Files with a processor are linted with the probe; each code block is judged by its own config
    and its own comments; a file the probe never reached (and that did not fail to parse) is "couldn't resolve".
    Probes: breaker3/probes/p1_processor_comment.py, p1c_processor_preset.py.
  - LOW, in scope: ESLint 8's cascade ignored a nested `package.json` `eslintConfig` (`root: true`, the rule unset).
    It counts, after the directory's `.eslintrc*`. Probe: p3_eslintrc_package_json.py.
  - LOW, in scope: a language's own comment syntax (`<!-- eslint markdown/no-html: off -->`) was never probed (the
    pre-filter wanted `/* eslint `). Any `eslint` and a space now sends the file to the probe. Probe:
    p4_language_html_comment.py.
  - LOW, in scope (a false fail): a nested `.eslintrc` without `root: true` counted as another config. Only a root one
    governs; else the topmost found. Probe: p7_eslintrc_nonroot_scope.py.
  - LOW, in scope: no usable temporary directory raised; now "couldn't resolve (no temporary directory: …)". Probe:
    p9_no_tempdir.py.
  - Held: the template's generated monorepo (copier, pnpm install, typescript-eslint 8.74, ESLint 10) is healthy, a
    `.ts` comment turning `@typescript-eslint/no-explicit-any` off is named; glob characters in names; ESLint 8.57
    (flat and eslintrc) and 9.39; a linked file's comment; the judge, the plugin's `--root` and `--brief` ran no code.
    Pre-existing, noted: the lint command line is never read (`-c`, `--no-inline-config`, `--rule`, ESLint 9's config
    lookup flag); options are not compared, the comment path included (`/* eslint no-restricted-syntax: "error" */`
    drops UI-1's selector); a root config only in `package.json` `eslintConfig` reads as no root config.
  - Past the cap: round 4 run by the coordinator's call (2026-11-30)
- Round 4 · head 6e4a02e0be0666e95daa96a0e076f6555596ab89 · 4 findings (1 MEDIUM, 3 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (the scope-no-file-is-in-yet warning): any `files` pattern of a block enabling the rule was taken
    as a future scope, so a dead rule passed `--ci` as a warning: its files ignored (`ignores: ['src/**']` with the
    sources there), the block's own `ignores`, `node_modules/**`, `../**`, a `basePath` that doesn't exist, a function
    pattern, a later block turning it off. A pattern now counts only if ESLint itself would lint a sample path it names
    (`**` and `*` filled in, a file that doesn't exist yet) with the rule on; a pattern an existing file matches, a
    function, a negation or a path outside the repo never counts. Probes: breaker4/probes/p1_dead_scopes.py,
    p3_import_shapes.py.
  - LOW, in scope (a judgment the coordinator's focus asked for): a rule on only for `eslint.config.mjs` (a decoy
    block, or off for all the code) read as enforced. The config files count apart: on only for them is "not enabled
    for any file ESLint lints but its config files", an error. Probe: p2_decoy.py.
  - LOW, in scope: a config node can't import (a TypeScript config ESLint loads through jiti) read as "not enabled".
    The doctor retries through the project's jiti, as ESLint does, and else says it couldn't resolve. Probe:
    p5_ts_config.py.
  - LOW, in scope: an ESLint 8 `overrides` scope for files that don't exist yet was an error. The overrides of the
    cascade's config files are read (JSON, YAML through ESLint's js-yaml, JS) and sampled the same way. Probe:
    p4_other_loaders.py. Also fixed: the rules.toml legend still said "turned off for none".
  - Held: the judge, the plugin's `--root` and `--brief` ran no config; the template's generated monorepo is healthy
    under `--ci` (7 lint enforcers, no lint warning, 1.7 s); a Promise default export, `defineConfig` with `extends`,
    nested `files`, `.cjs` configs and ESLint 8.57 flat configs read their blocks right; everything ignored stays an
    error. Not attempted by the breaker: the v0.17.0 upgrade (CI's template job runs it).
- Round 5 · head 3c3d3b29c81fac38a48bffecc46e465c11fb0f5f · 5 findings (2 MEDIUM, 3 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (round 4's sample check): a `**/*.js` scope whose files exist but are ignored (the block's own
    `ignores`, or global ones) passed as a future scope, its sample landing outside the ignored directory. MEDIUM, in
    scope: round 1's nested-config hole came back through the same branch (a root `**/*.js` scope, all the code under a
    nested config that never sets the rule). A pattern is now a future scope only if no file git lists matches it
    (ESLint's own minimatch, `dot: true`, relative to the block's base) before the sample is asked about. Probes:
    breaker5/probes/p1_scope_escapes_ignores.py, p2_nested_config_masked.py.
  - Kept a warning, by the scope decision (the template's UI-1 is `apps/**` with code in `packages/`): a root-only
    `*.js` scope with all the code in `src/`, which no file matches yet (B5-1's third case).
  - LOW, in scope (false errors): a directory pattern (`apps/web/**`, the sample had no extension), a negated class
    (`[!_]`), an extglob (`+(js|mjs)`), an absolute `basePath`, an AND list, an `.eslintrc`'s relative `extends`. The
    sample now fills classes, braces and extglobs, ends in a file name, keeps an AND list together (a path all its
    members match), resolves an absolute basePath against the root; relative `extends` are followed (depth 8). Probes:
    p4_future_scope_rejected.py, p5_eslintrc_extends_overrides.py, p6_more_scope_shapes.py.
  - LOW, in scope (a false "couldn't resolve"): an `.eslintrc.json` with `/* */` and end-of-line `//` comments failed to
    read, and every rule went unresolved. Comments are stripped as ESLint 8 does (strings kept); a config whose blocks
    can't be read leaves only the rules on for no file unresolved. Probe: p7_eslintrc_comment_unresolved.py.
  - LOW, in scope: future-scope patterns were printed whole (600 KB in one line); each is cut to 80 characters. Probe:
    p8_long_pattern_flood.py.
  - Held: the template's UI-1, I18N-1 and E2E-2 patterns in a fresh site stay warnings (scripts/test-template.sh
    '["site"]' healthy); config-file decoys under other names and nested; the B4 cases; no project code in the judge,
    `--root`, `--brief`; no traceback or hang.
- Round 6 · head edb68e57a9b3178d414970c098f02c627053c879 · 5 findings (2 MEDIUM, 3 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (round 5's match check): ESLint 8 matches a bare override pattern against base names
    (`*.test.js` names `src/a.test.js`), and flat config strips a leading `./` and normalizes `basePath` (`'src/'`);
    the doctor's own minimatch call matched neither way, so a dead rule passed as a future scope. The doctor no longer
    matches globs itself: a second ESLint, ignores off, gets one in-memory marker block per pattern, and ESLint's own
    matching says which listed files a pattern names; a sample path counts only if ESLint gives it the pattern's
    marker. Probes: breaker6/probes/p1_eslintrc_matchbase.py, p2_flat_base_shapes.py, p2b_verify_eslint_applies.py.
  - LOW, in scope: the per-file, per-pattern matching (uncompiled) made a healthy project time out at a few hundred
    blocks, and one pathological pattern (`'['` x 60000) never returned. One pass over the files with every marker at
    once (ESLint compiles each pattern once); a pattern over 1000 characters is no sampled scope. Probes:
    p3_known_check_cost.py, p5_quadratic_fill.py.
  - LOW, in scope (false errors): nested braces, brace ranges, POSIX classes were not sampled. Braces expand through
    ESLint's own minimatch (`braceExpand`, 20 alternatives at most); `[[:class:]]` fills. Probe: p4_sampler_shapes.py.
  - LOW, in scope (a false "couldn't resolve"): in ESLint 8 every listed .eslintrc was read, an unparsable fixture
    under an ignored directory included. Only those a linted file's cascade reads are. Probe: p6_ignored_fixture_rc.py.
  - Held: the judge, `--root` and `--brief` ran no config; no traceback; the template's future scopes still warn
    (scripts/test-template.sh '["site"]' healthy); a `./src` basePath with a block's ignores and global `ignores` stay
    errors; long patterns cut. Outside: ESLint 8 overrides reached through a package `extends` are not read (a false
    error, the stated scope: relative `extends`).
- Round 7 · head dc752be601bad957e8ab03bdbc86b9f531979cea · 5 findings (2 MEDIUM, 3 LOW) · fixed in the commit that records this round, by the coordinator's simplification
  - All five in the future-scope check: a marker error swallowed as "no file named" (MEDIUM); ESLint 10 reads
    overrideConfig patterns relative to a nested config, so the markers missed files under one (MEDIUM, B5-2 back) and
    real future scopes in nested configs read as errors (LOW); ESLint 8's per-alternative matchBase in braces, `./`
    patterns and nested overrides (LOW). Probes: breaker7/probes/p1_rc_marker_throw.py, p3_nested_masked.py,
    p2_nested_bases.py, p6_rc_shapes.py.
  - The coordinator's decision (2026-11-30): the surface goes instead of being chased. A rule on for no file in the
    repository, that some exported config block turns on, is a warning listing the blocks' patterns for information;
    no glob is matched, no sample is asked about. An error when no block turns it on, when it is on only for the config
    files, off for every file, or unresolvable (S3). The markers and samples are gone; the tests of rounds 4-6 that
    expected an error for a scope ESLint never reaches expect the warning. ESLint 8: the root's .eslintrc is read as
    well as those a linted file's cascade reads.
  - Held: the judge, `--root` and `--brief` ran no config; the template's UI-1, I18N-1 and E2E-2 shapes warn
    (scripts/test-template.sh '["site"]' healthy); 20000 files with 300 blocks in seconds; no traceback, no hang.
    Pre-existing, noted: a broken nested config in an ignored directory makes ESLint's own isPathIgnored throw, so
    every rule is "couldn't resolve" while `eslint .` passes (a false error, never a guess).
- Round 8 · head fd5239c4add7ecf5e3b942f2abf25242c11b5a56 · 4 findings (2 MEDIUM, 2 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope: a processor's own file (README.md under @eslint/markdown's processor) counted as on, though
    ESLint lints only its code blocks, so a rule off for every JS file and every block passed as a warning. A
    processor's file the probe never reached is not counted; its code blocks are. Probe:
    breaker8/probes/p1_processor_physical_on.py.
  - MEDIUM, in scope: a rule configuration comments turn off in every file it is on for passed as a partial-coverage
    warning. On for no file is an error whatever turns it off, naming the comment files. Probes:
    p3_off_by_comment_everywhere.py, p3b_off_by_comment_eslint8.py.
  - LOW, in scope: the probe pass scanned every read for each pending file (quadratic: 20000 files timed out). The
    reads are grouped by physical file once. Probe: p2_pending_quadratic.py.
  - LOW, in scope: one "not set under another config" hole per nested config, uncapped (1.1 MB on one line). At
    most 10 configs, then "(+N more configs)". Probe: p4_unset_flood.py.
  - Held: the judge, `--root` (another directory), `--brief` and `--scope` ran no config; odd file names in the comment
    probe; the template's site (healthy, UI-1/UX-4 warn) and a generated api+web monorepo (healthy, no lint warning,
    1.85 s); no traceback. Noted: `doctor.py --root .` from the project's own copy resolves (its own code; the
    addendum now says "`--root` naming another directory").
- Round 9 · head 4467f86e9f9ffb666392b1205954cf24424c03f0 · 3 findings (1 MEDIUM, 2 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (round 8's change): a rule on only for a processor's own file (`files: ['**/*.md']` with
    @eslint/markdown's processor, or the plugin's own recommended rules once the processor is added) read as "enabled
    for no file in the repository yet", though ESLint lints only the code blocks. A rule on for a file whose code
    blocks are all linted without it is a hole of its own: an error when no real file has it on, else a warning naming
    the file (a file with no code block, or whose blocks have the rule, is none). Probe:
    breaker9/probes/p1_processor_hides_own_file_rule.py.
  - LOW, in scope: a pass-through processor's block (the file's text and extension unchanged) is linted with the file's
    config, as ESLint does; the doctor asked for the virtual name's. Now the same. Probe:
    p3_passthrough_processor_block_config.py.
  - LOW, in scope (pre-existing in the answer since round 1): one rule's "not set under another config" holes under
    hundreds of nested configs overflowed the 1 MiB answer, every rule unresolved. The answer itself keeps 10 configs
    and a count. Probe: p4_unset_answer_overflow.py.
  - Held: the round-8 cases; a processor and a language on one file; JSON and CSS languages; the template's site
    (healthy, UI-1/UX-4 warn); no project code in the judge, `--root`, `--brief`; no traceback, no hang. Not counted: a
    crafted block filename climbing onto a real file hides that file's comment hole (a missing warning, the block is
    linted with the rule); a rule turned on only by configuration comments reads as an error (by design).
- Round 10 · head af8da40083952da2348616a02b66327c0cadc151 · 4 findings (4 LOW) · 2 fixed in the commit that records this round, 2 recorded as known limitations (the coordinator's stopping rule: the last round fixes only core false passes, crashes, hangs, unbounded output and false errors on ordinary configs)
  - LOW, fixed (a hang into "couldn't resolve"): same-extension code blocks re-read their file once per block,
    quadratic (12000 blocks, 4.7 MB: 60 s). The file is read once. Probe: breaker10/probes/p4_same_ext_blocks.py.
  - LOW, fixed (unbounded output): the 1 MiB answer bound was per answer, the names per rule; 30 rules with long
    nested paths made every rule "couldn't resolve", 25 printed 936 KB. Names are cut to 200 characters, a rule shows
    fewer of them the more rules there are (100 names over all rules, at most 10 each), patterns are cut in the answer,
    and a printed warning is cut at 4000 characters. Probe: p5_answer_total_overflow.py.
  - LOW, recorded (a processor corner case): the pass-through check compares the BOM-less SourceCode text with the raw
    file, where ESLint compares raw texts. Probes: p1_bom_passthrough.py, p1b_bom_added_by_processor.py.
  - LOW, recorded (noise, a processor corner case): @eslint/markdown's recipe reports one cause twice (the block off,
    and the file replaced). Probe: p2_markdown_healthy.py.
  - Held: no project code in the judge, `--root`, `--brief`; scripts/test-template.sh '["site"]' and '["api","web"]'
    healthy (the site with UI-1/UX-4 warnings, api+web with none); 40000 markdown code blocks in 10.8 s; ESLint 8.57
    flat mode; no traceback.
- Round 11 · head f681b9068dccbfd5dd2a1d68908057a4753a785d · 3 findings: ESC-1075, ESC-1076, ESC-1077 · ESC-1075 and ESC-1076 fixed in 5b6d6c1 (tests), 86322fc; ESC-1077 recorded as a known limitation · past the cap, run by Leo's call (2026-12-05: fix 1 and 2, one more round)
  - ESC-1075 (MEDIUM, a false error): a file git still lists but that is gone from disk (a plain `mv` or `rm` before
    staging, or a sparse checkout) and that a processor claims (.md with @eslint/markdown, .vue) makes the probe pass
    throw NoFilesFound: every rule "couldn't resolve". Fixed: a listed path that is no file on disk is skipped where
    the paths are gathered.
  - ESC-1076 (MEDIUM, a false error): a Yarn Plug'n'Play project has no node_modules/eslint, and the doctor says ESLint
    is not installed, which installing changes nothing. Fixed: a `.pnp.cjs` or `.pnp.js` gets "Yarn Plug'n'Play isn't
    supported; set nodeLinker: node-modules in .yarnrc.yml and reinstall".
  - ESC-1077 (LOW, recorded as a known limitation): type-aware Vue or Svelte projects pay about 70% of a full lint in
    the probe pass, so a project whose `eslint .` runs past about 85 s hits the 60 s cap.
  - Held: both copies alike, 176 tests green on ESLint 10.16.0, nested git repos, a staged `git mv`, a deleted file
    with no processor, plugin rule ids, symlinked roots, no superlinear pass.
- Round 12 · head 31710a7f5ec8b8796c2088af5e2cdc998addebb9 · 1 finding: ESC-1086 · fixed fail-safe in c06c805 (tests), 29da6aa, by Leo's call (2026-12-05: a clear error, one more round)
  - ESC-1086 (LOW, a false pass and a false error): ESLint 8.23 to 8.56 has no `loadESLint`, so the doctor asks the
    eslintrc class, while that CLI switches to flat config whenever `eslint.config.js` exists. A flat config with the
    rule off next to a leftover `.eslintrc.json` with it on reads as enforced; a flat config alone reads as "couldn't
    resolve". ESLint 8 is end-of-life.
  - Held: round 11's fixes (files gone from disk, a file replaced by a directory, submodules; `.pnp.cjs` as a file, a
    directory, or next to node_modules), odd file names in the comment probe, ESLint 9 in eslintrc mode, the trust
    gate, answer bounds, both copies alike.
- Round 13 · head c953f1430a2bd2c51ea41fb86220724dc6259e78 · 1 finding: ESC-1092 · fixed in fb98326 (tests), 60e6377, by Leo's call (2026-12-05: eslintrc mode before 8.57, one last round; a Decision if it is not clean)
  - ESC-1092 (HIGH, older than 29da6aa): `ESLint.configType` exists only from 8.57, so on every ESLint before 8.57 the
    doctor takes the flat path for an `.eslintrc` project: a package.json or README naming "eslint " sends a file to the
    probe, whose flat-style options ESLint 8 refuses ("couldn't resolve"); non-script files count as linted, so a plugin
    rule off for all code reads as enforced under `--ci`; nested `root: true` holes and the future-scope reading are lost.
  - Held: 29da6aa's flat check per version, 8.57.1 in eslintrc mode, 86322fc's skips, Plug'n'Play only when ESLint is
    missing, identical copies, no traceback, hang or unbounded output.
- Round 14 · head df8c866ba7fa7f51ddb9bd03aac72f39316ae49e · 1 finding: ESC-1007 · named unsupported in 0d4cc52 (tests), 90ca47f; Leo's Decision (2026-12-05)
  - ESC-1007 (MEDIUM, a false error, older than 60e6377): ESLint 8.0 to 8.49 has no `SourceCode#applyInlineConfig`, so
    in eslintrc mode any script holding "eslint " (a lint-staged config, a prose comment, a configuration comment)
    stops the probe pass: every rule "couldn't resolve" and `--ci` fails, where `eslint .` passes. 8.50 and later read.
  - Held: eslintrc cascades and comment holes on 8.0, 8.40, 8.52 to 8.57.1; ESLint 9 in eslintrc mode; 29da6aa's flat
    check on 8.40, 8.48, 8.52; flat configs on 9.0, 9.15, 10.0, 10.1; no traceback, hang or unbounded output.
- Decision · Leo · 2026-12-05 · HARN-002 lands as round 14 left it: ESLint before 8.50 in eslintrc mode is named unsupported (ESC-1007) with an upgrade hint instead of a false error; ESC-1077, ESC-1086 and ESC-1007 stay known limitations; no further round (written by Claude under Leo's explicit delegation in chat, 2026-12-05)

