+++
id = "HARN-033"
epic = "HARN"
title = "The lint enforcer counts a rule only on files of a language it runs on"
wave = 36
depends_on = ["HARN-002"]
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_doctor_lint.py", "CHANGELOG.md", "backlog/stories/HARN-033-lint-enforcer-javascript-files.md"]
dimensions = ["logic", "security"]
invariants = []
risky = true
+++
## Context
Found by the coordinator's final cold breaker on HARN-002's pull request (MEDIUM, partly a regression of HARN-002):
the doctor counted a file as "on" for a rule whenever the file's resolved config set the rule at warn or error, even
when ESLint lints that file in a non-JS `language` (markdown/commonmark, json/json, css/css), where a JS rule never
runs. With a files-less `{ rules: { … } }` block and a non-JS language block, HARN-002's "off everywhere → error" and
"on only for config files → error" were bypassed: the markdown or JSON files read as coverage.

ESLint 10 declares no languages per rule, so the doctor reads them from the rule's plugin. A JavaScript file counts
for every rule, as before (plugins that provide languages, jsonc, yml, toml, html-eslint, also run their rules on JS
through a parser: breaker round 1). A file of another language (markdown/commonmark, json/json, css/css) counts only
for the rules of a plugin that provides that language, the plugin named as ESLint names it (`@scope/rule` and
`@scope/plugin/rule` up to the last `/`, an unscoped id up to the first). A file that doesn't count for a rule is
neither on nor a hole for it. Without a `language` in the resolved config (ESLint 8, early ESLint 9) every file counts.

Does NOT do: read a rule's own declared languages (ESLint has no such field yet); count a core or JS-plugin rule on a
file of a language its plugin doesn't provide, even where a plugin makes it run there.

## User story
As someone whose project lints markdown or JSON beside its code, I want the doctor to count a JS rule only where
ESLint runs it, so that a rule off for all my code is not read as enforced because of my README.

## Acceptance criteria
```gherkin
Scenario: [S1] A core rule off for all JS files is an error, whatever other languages say
  Given a config with a markdown language block, a files-less block turning no-restricted-syntax on
    and a block turning it off for every JS file
  When the doctor checks the rule's lint enforcer
  Then it reports the rule as not enabled for any file ESLint lints

Scenario: [S2] A JSON file does not count as coverage for a JS rule
  Given a config with a json language block and a files-less block turning no-console on
    and no JS file but the config itself
  When the doctor checks the rule's lint enforcer
  Then it reports the rule as on only for the config files, an error
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| a rule's languages, per file | unit | tests/test_doctor_lint.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-033` trailer on the
completing commit, a cold breaker round recorded.

## Breaker rounds
- Round 1 · head 20dfb9f5e6920cd08d2e8e377090757dd745d47a · 2 findings (1 MEDIUM, 1 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope (a regression of HARN-002): plugins that export languages also run their rules on JS files through
    a parser (eslint-plugin-jsonc 3.4.2, yml 3.10.1, toml 1.5.1, @html-eslint 0.69.0's own flat/recommended); the
    doctor skipped those files for their rules, so an enforced rule read as "enabled for no file yet" and one off for
    every file passed `--ci` as a warning instead of an error. A JavaScript file now counts for every rule; only a file
    of another language is limited to its plugin's rules. Probes: breaker33/probes/p_parser_recipe_dead.py,
    p_html_parser_recipe.py.
  - LOW, in scope: an unscoped rule id was split at its last `/` (`local/md/no-x` read as plugin `local/md`), where
    ESLint splits it at the first. Named as ESLint names it. Probe: p_unscoped_slash.py.
  - Held: an ordinary ESLint 10 config with @eslint/js, typescript-eslint 8.74, react, jsx-a11y, n, markdown, json, css,
    yml, html all healthy; the JS language's identity on ESLint 9.6, 9.7, 9.39 and 10.1; scoped ids; odd ids bounded;
    a processor and a language on one file; no project code in the judge, `--root`, `--brief`. Outside: the "N of M
    files" denominators still count files of other languages (cosmetic).

