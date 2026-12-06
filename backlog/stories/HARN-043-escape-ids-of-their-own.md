+++
id = "HARN-043"
epic = "HARN"
title = "The epic's escape ids that main took meanwhile get ids of their own"
wave = 47
depends_on = ["HARN-042"]
touches = [".keelokit/bin/doctor.py", "template/.keelokit/bin/doctor.py", ".keelokit/bin/ledger.py", "template/.keelokit/bin/ledger.py", "CHANGELOG.md", "docs/escapes.md", "backlog/stories/HARN-002-lint-enforcer.md", "backlog/stories/HARN-027-risky-work-under-an-open-story.md", "backlog/stories/LEDGER-014-ledger-sees-swarm-deliveries.md", "backlog/stories/PLAN-001-prd-scope-traced-to-stories.md", "backlog/stories/PLAN-002-quality-targets-and-journeys-proven.md", "tests/test_breaker.py", "tests/test_doctor_lint.py", "tests/test_doctor_prd.py", "tests/test_doctor_prd_more.py", "tests/test_doctor_quality.py", "tests/test_doctor_quality_more.py", "tests/test_ledger_swarm.py", "docs/ledger.md", "backlog/stories/HARN-043-escape-ids-of-their-own.md"]
dimensions = ["dx", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
The PLAN epic and the last rounds of HARN-002, HARN-027 and LEDGER-014 logged escape rows ESC-614 to ESC-942 on a
branch that has not reached main yet, and their stories cite ESC-943 to ESC-985 for findings. Meanwhile main logged
ESC-850 to ESC-860 (HARN-039) and ESC-900 to ESC-912 (HARN-040), and HARN-041's branch logs ESC-940 to ESC-961 and holds up to ESC-979 for its last fixes. Both
sides used the same numbers for different escapes, so "ESC-858" would name two bugs once the branch lands. Main's rows
stay as logged (HARN-029), so this branch's side moves: every one of those 64 ids, in its rows and wherever this
branch cites it (doctor and ledger comments and messages, tests, stories, the changelog), takes an id of its own, in order: the 46 up to ESC-961 from ESC-1047, the citations of ESC-962 to
ESC-979 from ESC-1001. The other coordinator was told this branch holds ESC-1000 to ESC-1099
and asked to log from ESC-1100 up. Main's judge also refuses a pull request that adds `<`, `>` or `&` to the
log (ESC-818), and ESC-661's row holds a quoted `>`: its words say "its quote marker" instead.

| Was | Is |
|---|---|
| ESC-850 | ESC-1047 |
| ESC-851 | ESC-1048 |
| ESC-852 | ESC-1049 |
| ESC-853 | ESC-1050 |
| ESC-854 | ESC-1051 |
| ESC-855 | ESC-1052 |
| ESC-856 | ESC-1053 |
| ESC-857 | ESC-1054 |
| ESC-858 | ESC-1055 |
| ESC-859 | ESC-1056 |
| ESC-860 | ESC-1057 |
| ESC-900 | ESC-1058 |
| ESC-901 | ESC-1059 |
| ESC-902 | ESC-1060 |
| ESC-903 | ESC-1061 |
| ESC-904 | ESC-1062 |
| ESC-905 | ESC-1063 |
| ESC-906 | ESC-1064 |
| ESC-907 | ESC-1065 |
| ESC-908 | ESC-1066 |
| ESC-909 | ESC-1067 |
| ESC-910 | ESC-1068 |
| ESC-911 | ESC-1069 |
| ESC-912 | ESC-1070 |
| ESC-940 | ESC-1071 |
| ESC-941 | ESC-1072 |
| ESC-942 | ESC-1073 |
| ESC-943 | ESC-1074 |
| ESC-944 | ESC-1075 |
| ESC-945 | ESC-1076 |
| ESC-946 | ESC-1077 |
| ESC-947 | ESC-1078 |
| ESC-948 | ESC-1079 |
| ESC-949 | ESC-1080 |
| ESC-950 | ESC-1081 |
| ESC-951 | ESC-1082 |
| ESC-952 | ESC-1083 |
| ESC-953 | ESC-1084 |
| ESC-954 | ESC-1085 |
| ESC-955 | ESC-1086 |
| ESC-956 | ESC-1087 |
| ESC-957 | ESC-1088 |
| ESC-958 | ESC-1089 |
| ESC-959 | ESC-1090 |
| ESC-960 | ESC-1091 |
| ESC-961 | ESC-1092 |
| ESC-962 | ESC-1001 |
| ESC-963 | ESC-1002 |
| ESC-964 | ESC-1003 |
| ESC-965 | ESC-1004 |
| ESC-966 | ESC-1005 |
| ESC-967 | ESC-1006 |
| ESC-968 | ESC-1007 |
| ESC-969 | ESC-1008 |
| ESC-970 | ESC-1009 |
| ESC-971 | ESC-1010 |
| ESC-972 | ESC-1011 |
| ESC-973 | ESC-1012 |
| ESC-974 | ESC-1013 |
| ESC-975 | ESC-1014 |
| ESC-976 | ESC-1015 |
| ESC-977 | ESC-1016 |
| ESC-978 | ESC-1017 |
| ESC-979 | ESC-1018 |

Does NOT do: renumber a row or a citation main already holds, change any behaviour (only the id text changes; the
doctor and ledger copies change alike), rewrite commit messages (history keeps the old ids; this table maps them), or
add a doctor check for duplicate escape ids (main's log already holds ESC-429 to ESC-454 twice, from before HARN-029).
Nor does it edit .keelokit/guard-allow.toml: its QA-4 reason still cites ESC-858, which means this branch's
ESC-1055 (the JS test-title reader's skipped tests). A change there needs Leo (QA-4), so it waits for him.

## User story
As the maintainer, I want every escape id to name one bug, so that a citation in code, a test or a story leads to the
row it means.

## Acceptance criteria
```gherkin
Scenario: [S1] No escape id the branch adds is one main or HARN-041 holds
  Given docs/escapes.md on this branch and on main
  Then no row this branch adds has an id in ESC-850..860, ESC-900..912 or ESC-940..979
  And no file this branch changes cites one of those ids, as ESC-<n> or as the ESC_<n> of a test name, except main's own rows and stories and
    .keelokit/guard-allow.toml's QA-4 reason (left for Leo)

Scenario: [S2] Only the ids changed
  Given the diff of this story's renumbering commit
  Then every changed line differs from its old self only by the ids of the table above
  And no row this branch adds to docs/escapes.md holds `<`, `>` or `&`
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the ids and the diff | manual | the coordinator's check script and the breaker round |

## Definition of done
`scripts/verify.sh` green, both scenarios checked, `Story: HARN-043` trailer on the completing commit.

## Breaker rounds

- Round 1 · head 61976427240a7943241c43450cf642adc598fa64 · 1 finding: ESC-1093 · fixed in 672bd3a
  - ESC-1093 (MEDIUM): the renumbering matched only ESC-<n>, so 31 ESC_<n> citations in test names and a test
    constant kept ids main or HARN-041 hold.
- Round 2 · head 968cb849189e2908226ea0fe95328dfada45b21b · 1 finding: ESC-1094 · fixed in 6f804c0
  - ESC-1094 (LOW): the rename mapped each id alone, so three `ESC-a to ESC-b` ranges kept an end it did not move
    (one backwards in PLAN-001's Decision, two comments taking in main's and HARN-041's ids); they now list the ids.
- Decision · Leo · 2026-12-06 · HARN-043 lands as round 2's fix left it: round 2 found only a LOW, fixed in 6f804c0, and Leo's rule for this release (only LOW findings: fix or record them, no further round) closes it. Accepted: .keelokit/guard-allow.toml's QA-4 reason still cites ESC-858, meaning this branch's ESC-1055, until Leo edits it; the stories keep citing ESC-980 to ESC-985, outside both sides' blocks. Written by Claude (the coordinator session) under Leo's explicit delegation in chat on 2026-12-05.
