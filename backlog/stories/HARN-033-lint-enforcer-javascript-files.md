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

ESLint 10 declares no languages per rule, so the doctor reads them from the rule's plugin: a core rule runs on the
core plugin's language (JavaScript), a rule of a plugin that provides languages (`@eslint/markdown`, `@eslint/json`)
on those languages, and a rule of a plugin that provides none (typescript-eslint, react) on JavaScript. A file whose
language its rule does not run on is neither on nor a hole for that rule. Without a `language` in the resolved
config (ESLint 8, early ESLint 9) every file counts, as before.

Does NOT do: read a rule's own declared languages (ESLint has no such field yet); handle a plugin that provides
languages and also ships JS rules (its rules count only on its own languages).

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
