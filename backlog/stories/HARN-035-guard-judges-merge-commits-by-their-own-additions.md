+++
id = "HARN-035"
epic = "HARN"
title = "The guard judges a merge commit by what the merge itself adds"
wave = 37
depends_on = ["HARN-032"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard.py", "docs/design.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-035-guard-judges-merge-commits-by-their-own-additions.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
Reproduced by the coordinator on 2026-12-01: on a branch, `git merge origin/main` (main at db69815) and then the
merge's commit is refused by the git pre-commit: "✖ QA-4: tests/test_mutation.py adds continue-on-error in CI". The
strings in that file (`assertNotIn("continue-on-error", jobs)` and a YAML fixture) are main's own, landed and judged
on main. The pre-commit judges the whole staged merge against HEAD, the branch's first parent, so everything main
brings reads as the branch's addition. Every open pull request must merge main, and #48, #51 and #52 were blocked.

This loosens the guard, so it stays narrow. While a merge is in progress (MERGE_HEAD exists), a staged path, or a
line of it, is not the commit's own only where it is identical to a merged parent that is already on origin/main.
Content identical only to an unlanded parent gets nothing; whatever the resolution itself introduces is judged as
before; with no origin/main, or a parent it does not reach, nothing changes (fail closed). "Landed" rests on nothing
the environment or config says: MERGE_HEAD must hold plain object names, origin/main is read by its full ref name,
and a parent counts only when it is new to HEAD (the walk from HEAD, read whole, doesn't reach it: git writes no
merge for one HEAD has) and reached from origin/main's tip through commit objects that hash to their names, parent
by parent, so no replace ref, graft, commit-graph or object rewritten in place makes one landed. The tree path of
the landed parent is read through hashed objects too (HARN-003's way).

Does NOT do: change the Claude PreToolUse hook (Edit, Write, Bash); exempt anything in a commit that is no merge
(cherry-pick, revert, rebase); run gitleaks differently (it still sees the whole staged diff; it passed on main).

Residual (accepted, the same class as HARN-003's and HARN-032's hookless commits): origin/main is a local ref. Who
can point it at a commit of their own (`git update-ref`, `git fetch . X:refs/remotes/origin/main`) can make that
commit's content "landed" for their next merge; but such a commit was itself made either through the pre-commit,
which judged it, or without hooks (`git commit-tree`), which already puts any content on a branch with no hook at
all. Backstop: a person's review before the trunk, and the trunk's own protection. Content landed on main at an
older commit than its tip (a MERGE_HEAD naming it) is landed by the rule's definition.

## User story
As an agent bringing main into my branch, I want the pre-commit to judge only what my merge adds, so that main's own
landed content, already judged on main, does not block every open pull request; and as the person who owns the
project, I want that exemption to rest only on what is truly on origin/main.

## Acceptance criteria
```gherkin
Scenario: [S1] What main already landed is not the branch's addition
  Given main landed a test whose fixture holds a QA-4 pattern, and a change of the registry (a person's)
  When a branch merges origin/main and commits the merge, through the real git hook too
  Then the pre-commit lets it through

Scenario: [S2] What the merge resolution adds is judged
  When the resolution adds a QA-4 pattern to another file, or changes the registry
  Then the pre-commit refuses it, as before

Scenario: [S3] Content identical only to an unlanded parent gets no exemption
  When a branch merges a side branch carrying the pattern or a registry change, or a local main not yet on origin/main
  Then the pre-commit refuses it

Scenario: [S4] Without origin/main, or with a MERGE_HEAD that is no object name or names a commit HEAD has, judged as before
  Then the merge of main's content is refused
  And a MERGE_HEAD naming a commit of origin/main already in HEAD (git writes no merge for it) exempts nothing

Scenario: [S5] An octopus merge counts each landed parent, and no other
  Then origin/main with a clean side branch commits, and with a side branch carrying the pattern (or main's own text
    in a file main has otherwise) is refused

Scenario: [S6] Main's file further edited in the resolution: the edited lines are judged
  When the resolution adds a pattern line to main's file, copies or moves main's pattern line within it, splits a
    pattern over main's line and a new one, or joins two of main's lines into one by deleting the lines between
  Then the pre-commit refuses it
  And an innocent edit of main's file commits

Scenario: [S7] What "landed" rests on can't be steered
  Given an ancestor of origin/main rewritten in place to name an unlanded commit as its parent, a graft or a replace
    ref doing the same, or origin/main's tree rewritten in place to hold the resolution's file
  Then the pre-commit refuses the merge's unlanded content
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| landed parents, the hashed walk from origin/main, the per-path and per-line exemption | real git | tests/test_guard.py (MergeCommitTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-035` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
- Round 1 · head 817abb2f5f005190f8a9f4d773655330735f8352 · 1 finding (HIGH): ESC-513 · fixed in the commit that records this round
  - HIGH, in scope: a MERGE_HEAD written by hand naming a commit of origin/main that HEAD already has got the
    exemption, though git writes a one-parent commit for it; a revoked registry entry, a deleted applied migration or
    corrections file, a removed CI line came back. A landed parent now counts only when new to HEAD. Probes:
    breaker1/p1_old_ancestor_revert.sh, p3_single_old_parent.sh, p4_tip_already_merged.sh. ESC-513.
  - Out of scope: one pre-existing guard finding, reported to the coordinator, who tracks it in its own story.
  - Held: octopus, per-line copy/move/split/multiline spans, mode/symlink/gitlink changes, malformed MERGE_HEAD
    (INV-002), config and environment that steer the diff.
- Round 2 · head a23358670ad76938940bd1a00b19b2733740bc36 · 1 finding (HIGH): ESC-514 · fixed in the commit that records this round
  - HIGH, in scope: a resolution that only deletes the lines between two of main's innocent lines joined them into a
    QA-4 match main never had, exempt line by line. A match is now main's only when the text it matched is, as it
    stands, in one landed parent's file. Probe: breaker2/p1_deletion_multiline.sh. ESC-514.
  - Held: decoding and line splitting of the two diffs, diff config, the path-level rules (whole path identical).
  - Noted, by the rule's definition: a landed commit not in HEAD that never was main's tip (a merged side branch's
    commit) counts as landed, like any commit reachable from origin/main.
