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

This loosens the guard, so it stays narrow. While a merge is in progress (MERGE_HEAD exists), a staged file is
exempt from the pre-commit's per-file rules only when its whole blob is identical, byte for byte (mode too), to that
path's blob in a merged parent that is already on origin/main, and to origin/main tip's blob for that path (after
round 5: a copy main has since changed is not main's now). A deletion counts only when HEAD has the path and the landed
parent, the tip and the index lack it. Only a spelling git's NUL-separated listing holds, with its status, is ever
exempt, and only a path of printable ASCII with no backslash or double quote (the coordinator's ASCII gate, after
rounds 4 to 6, which found three ways a non-ASCII name could alias another file). No line
or match is ever main's on its own: rounds 1 to 3 found three ways to steer a line-level exemption, and the
coordinator replaced it with this rule after round 3. Every other file is judged exactly as before, against the first
parent. Content identical only to an unlanded parent gets nothing; with no origin/main, or a parent it does not reach, nothing changes (fail closed). "Landed" rests on nothing
the environment or config says: MERGE_HEAD must hold plain object names, origin/main is read by its full ref name,
and a parent counts only when it is new to HEAD (the walk from HEAD, read whole, doesn't reach it, and git, in the
environment it runs the commit with, agrees: git writes no merge for a parent HEAD has) and reached from origin/main's
tip through commit objects that hash to their names, parent by parent, reading parents as git does (only those right
after `tree`), so no replace ref, graft, commit-graph or object rewritten in place makes one landed. The tree path of
the landed parent is read through hashed objects too (HARN-003's way).

Does NOT do: change the Claude PreToolUse hook (Edit, Write, Bash); exempt anything in a commit that is no merge
(cherry-pick, revert, rebase); run gitleaks differently (it still sees the whole staged diff; it passed on main).

Known limitation (fail-closed, the ASCII gate): a path main changed whose name is not printable ASCII (or holds a
backslash or a double quote) is judged as on main during a merge. Remedy: take main's file in the merge and re-apply
the change in a follow-up commit. On 2026-12-01 none of main's 350 paths is outside the gate, so merging main works.

Known limitation (fail-closed, the tip rule): merging a commit of main older than its tip, where main has changed a
file since, judges that file whole. Remedy: merge the latest main.

Known limitation (fail-closed): a file main brings with QA-4's strings (or another rule's) that both sides changed,
or that the resolution edits, is identical to no landed parent's copy, so it is judged whole against the first
parent and refused for main's strings too. Remedy: in the merge, take main's version of the file; then re-apply the
change in a normal follow-up commit, which is judged against a HEAD that already has main's content.

Who can move origin/main? (the coordinator's question before round 4, answered in category terms.) Nothing local
stops an agent in the session from pointing the remote-tracking ref at a commit of its own: the plumbing that writes a
ref, a fetch from another repository into that ref, and direct writes to the repository's ref or object-store files
all pass the Claude hook, and no check that reads local files can tell a real fetch from a forged one, since an agent
writes those files too. CI does not re-scan a pull request's content for QA-4. What makes it a residual, not a new
hole: the commit such a ref points at must already exist, made either through the pre-commit (which judged it) or
without hooks; and the same agent can already put a commit made without hooks on its own branch, with no merge and
no hook at all (a fetch into its branch, a reset). So the forged-ref route adds no capability beyond HARN-003's and
HARN-032's accepted hookless-commit residual. Backstop: a person's review before the trunk, and the trunk's own
protection. Proposed follow-up for the coordinator's backlog: CI re-runs the pre-commit's content rules on a pull
request's diff against the base GitHub has, which would close the whole hookless class, this route included.
Content landed on main at an older commit than its tip (a MERGE_HEAD naming it) is landed by the rule's definition.

## User story
As an agent bringing main into my branch, I want the pre-commit to judge only what my merge adds, so that main's own
landed content, already judged on main, does not block every open pull request; and as the person who owns the
project, I want that exemption to rest only on what is truly on origin/main.

## Acceptance criteria
```gherkin
Scenario: [S1] What main already landed is not the branch's addition
  Given main landed a test whose fixture holds a QA-4 pattern, a change of the registry (a person's), or a file whose
    name is no UTF-8
  When a branch merges origin/main and commits the merge, through the real git hook too
  Then the pre-commit lets it through

Scenario: [S2] What the merge resolution adds is judged
  When the resolution adds a QA-4 pattern to another file, or changes the registry
  Then the pre-commit refuses it, as before

Scenario: [S3] Content identical only to an unlanded parent gets no exemption
  When a branch merges a side branch carrying the pattern or a registry change, or a local main not yet on origin/main
  Then the pre-commit refuses it

Scenario: [S4] Without origin/main, with a MERGE_HEAD that is no object name or names a commit HEAD has, for a
  listing spelling the index or the NUL-separated listing doesn't hold, or for a copy that is not as origin/main's tip
  has it (a stale landed side commit, an older main commit), judged as before
  Then the merge of main's content is refused
  And a MERGE_HEAD naming a commit of origin/main already in HEAD (git writes no merge for it) exempts nothing

Scenario: [S5] An octopus merge counts each landed parent, and no other
  Then origin/main with a clean side branch commits, and with a side branch carrying the pattern (or main's own text
    in a file main has otherwise) is refused

Scenario: [S6] A file that differs from every landed parent's copy is judged whole, against the first parent
  When the resolution adds a pattern line to main's file, copies or moves main's pattern line within it, splits a
    pattern over main's line and a new one, or joins two of main's lines into one by deleting the lines between (also
    when main has that text elsewhere), or makes only an innocent edit to it, or a file both sides changed holds
    main's strings
  Then the pre-commit refuses it (the last two are the known limitation)
  And taking main's version in the merge and re-applying the change in a plain commit passes (the remedy)

Scenario: [S7] What "landed" rests on can't be steered
  Given an ancestor of origin/main rewritten in place to name an unlanded commit as its parent, a graft or a replace
    ref doing the same, origin/main's tree rewritten in place to hold the resolution's file, a `parent` header line git
    does not read, or a replace ref that makes git itself reduce the merged parent
  Then the pre-commit refuses the merge's unlanded content
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| landed parents, the hashed walk from origin/main and from HEAD, the whole-file exemption | real git | tests/test_guard.py (MergeCommitTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-035` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-01)
While a merge is in progress, the git pre-commit treats a staged file as main's, and exempts it from the per-file
rules, only when its whole blob equals that path's blob in a merged parent already on origin/main and in origin/main's
tip, the path is printable ASCII and listed with that status in git's NUL-separated listing; a deletion only when
HEAD has the path and the parent, the tip and the index lack it. A parent counts when it is new to HEAD (by the
hashed walk and by git's own view) and reached from origin/main through objects that hash to their names, read as git
reads them. Anything else is judged as before. The coordinator's repro (a branch from db69815^1 merging db69815) commits;
the base guard refused it. Seven breaker rounds, four past the cap by the coordinator's call: rounds 1 to 6 each found
something (ESC-513 to ESC-522), and each fix narrowed the exemption, from per line to whole files, the tip, the
NUL-separated listing and the ASCII gate; round 7 is clean. Known limitations (fail-closed) and the forged-origin/main
residual are in the Context.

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
- Round 3 · head deb6536d66abee366bcce9b11c63d9f77570477b · 4 findings (2 MEDIUM, 2 LOW): ESC-515 to ESC-518 · fixed in the commit that records this round
  - MEDIUM, in scope: the walk read every `parent` header line; git reads only those right after `tree`. A crafted
    commit on origin/main made an unlanded commit landed. ESC-515. Probe: breaker3/p1_hidden_parent_header.sh.
  - MEDIUM, in scope: ESC-514's check was containment, not position: a joined pattern whose text main had in another
    job passed. ESC-516. On the coordinator's call after this round, the line-level exemption is gone: only a whole
    file identical to a landed parent's copy is exempt.
    Probe: breaker3/p4_join_text_elsewhere.sh.
  - LOW, in scope: a replace ref made git reduce a parent the guard proved new on the raw graph (a one-parent commit,
    though of landed content). git's own view is asked too. ESC-517. Probe: breaker3/p2_replace_head_side.sh.
  - LOW, in scope: a landed path that is no UTF-8 crashed the pre-commit (failed closed). ESC-518. Probe:
    breaker3/p3_nonutf8_path_crash.sh.
  - Cap of 3 reached with findings: another round is the coordinator's call. Past the cap: round 4 run by the
    coordinator's call (2026-12-01, under Leo's standing authorization), after the line-level exemption was replaced
    by whole-file identity; a fresh cold breaker scoped to the whole-file exemption, how a parent is judged landed,
    and who can move origin/main.
- Round 4 · head 3ba19dbcbd3ac054d7b0af734c48ae1fea7b17ff · 1 finding (HIGH): ESC-519 · fixed in the commit that records this round
  - HIGH, in scope, fail-open: the whole-file identity read "absent from the index and from the landed tree" as
    identical for a path spelling the index does not hold, so a file a path rule refused was let through during a
    merge. On the coordinator's call: a spelling git quotes is never exempt; a change needs an index entry under
    that spelling equal to the landed one; a deletion counts only when HEAD has the path and the landed parent and
    the index lack it. ESC-519. Probe: breaker4/p1_quoted_path_env.sh.
  - Held: blob and mode identity, MERGE_HEAD shapes (INV-002), header parsing, both walks and git's own ancestry
    check; the forged-origin/main argument (no capability beyond the hookless-commit residual).
  - Past the cap: round 5 run by the coordinator's call (2026-12-01, under Leo's standing authorization), scoped only
    to how the exemption maps a listing entry to the index and landed-tree entries.
- Round 5 · head d3dca5a4a01fedef1cd7e074656dc6bf744586b9 · 2 findings (1 LOW fail-open in scope, 1 out of the brief's scope): ESC-520, ESC-521 · fixed in the commit that records this round
  - LOW, in scope, fail-open: exempt paths were mapped from the newline-split listing; with path quoting off a name
    was cut short into another file's spelling, whose identity dropped the edited file's path rule. Now only a
    spelling the NUL-separated listing holds, with its status. ESC-520. Probe: breaker5/p4_u2028_split.sh.
  - Out of the brief's scope, a regression against main: a side commit landed earlier brought its stale copy of a
    protected file back, exempt. On the coordinator's call, the tip rule: a file is exempt only when it is also as
    origin/main's tip has it. ESC-521. Probe: breaker5/x1_stale_side_revert.sh.
  - Held: intent-to-add entries, directory/file/gitlink/symlink swaps, case folding, conflict and multi-entry index.
  - Out of scope, pre-existing on the base (with or without a merge): one sparse-checkout gap in QA-4's added-line
    read, reported to the coordinator for the guard backlog.
  - Past the cap: round 6 run by the coordinator's call (2026-12-01, under Leo's standing authorization), scoped only
    to the NUL-separated mapping and the tip rule.
- Round 6 · head 1aecdeba51c257ed3f71ae9e38be1e034a84333a · 1 finding (LOW, fail-open, in scope): ESC-522 · fixed in the commit that records this round
  - LOW, in scope, fail-open: the deletion branch looked one name up through lookups that encode it differently;
    under a non-UTF-8 locale two files met under one name and a refused deletion was exempt on the other's facts.
    On the coordinator's call, the whole class (rounds 4 to 6) is closed by the ASCII gate. ESC-522. Probe:
    breaker6/p1_latin1_deletion_db1.sh.
  - Held: NUL-separated parsing, quoted spellings, the exact-name check for changes, the tip tree's hashed read and
    entry equality, deletion edges, INV-002.
  - Noted, accepted by the coordinator as defined: deleting a file the branch itself added that main never had is
    exempt (the result equals main).
  - Past the cap: round 7 run by the coordinator's call (2026-12-01, under Leo's standing authorization), scoped only
    to the ASCII gate.
- Round 7 · head ef0dc760137c6164fcf99c63f2f4c29e35e6c806 · clean
  - Held: no path outside the ASCII gate reaches an exemption (any status, any caller, newline vs NUL-separated
    spellings, locale and encoding, line separators); a qualifying path is the same bytes in the listing, the index
    (literal pathspecs, one stage-0 entry) and the trees (pathspec magic and glob characters, case folding); INV-002.
