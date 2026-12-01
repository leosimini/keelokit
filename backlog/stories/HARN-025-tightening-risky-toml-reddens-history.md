+++
id = "HARN-025"
epic = "HARN"
title = "Tightening risky.toml never turns landed history into errors"
wave = 29
depends_on = ["HARN-022"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "tests/test_breaker.py", "tests/test_breaker_rounds.py", "tests/test_breaker_stories.py", "docs/ledger.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-025-tightening-risky-toml-reddens-history.md", "scripts/unit_shard.py"]
dimensions = ["logic", "dx"]
invariants = []
risky = true
+++
## Context
HARN-022's cold breaker, round 20, found it; it predates HARN-022 (HARN-021). The trunk judges all history after the
rule's start by the current risky.toml, so adding a path (the documented, product-owned flow) turns commits that
already landed into errors: RISKY_NO_STORY on old `No-story:` commits, RISKY_AFTER_CLOSE on a closed story's past
`Part-of:` commits, BREAKER_MISSING for a story closed while it was not risky. Past `No-story:` commits cannot get
rounds, so there is no remedy, and the pull request that tightens the rule passes. Probe:
/tmp/breaker20-HARN-022/probes/p4_tighten_rules.py.

Direction (the coordinator's): judge each commit by the risky.toml in force when it was made (its first reachable
version), or judge history only from the rule change.

Related (HARN-022's round 21, pre-existing, ESC-312's design): a pull request that adds risky.toml first is not
judged by it, so it passes while the trunk then fails. Rule arrival in a pull request belongs to the same question:
which rules judge a commit.

Does NOT do: loosen what a rule change itself is (a change to risky.toml stays a risky change).

Coordinator's direction, 2026-11-30 (a plain note, not a Decision): judge each commit by the risky.toml in force when
it reached the trunk — the version of `.keelokit/risky.toml` at the commit's arrival on the trunk's first-parent chain
(its first reachable version), never the current file alone. Narrowing never un-judges earlier work; widening never
re-judges it. A pull request's commits stay judged by the base's rules (ESC-312); a pull request that adds risky.toml
first is judged by the rules once it lands (the trunk check), today's behaviour, unchanged. RISKY_OPEN and the release
gate read the same per-commit rules. Also in this story, the same question: the holes HARN-027's breakers found in
`check`'s closed-story codes (fixed there only for RISKY_OPEN and the gate): a `[ledger] since` that exempts a
state.toml change (ESC-441) or names a side-branch commit (ESC-451), a revert made where its target never was
(ESC-442), the partial-clone revert fallback (ESC-453), a story made risky by a merge read by its whole diff instead of
its own resolution, and `--release` listing a story whose close was reverted.

How it reads (built, the union rule, after round 13): a commit is judged by the union of the risky paths and
dimensions of every risky.toml version in its ancestry, its own tree's included; for what a pull request brings (or an
off-trunk tag holds), the base's current rules too; a commit that does not descend from every add of risky.toml
(a branch forked before the rule, an orphan root) by every add's version too, never the current rules, less what a
decided narrowing it descends from freed; a broken add counts there as its own paths and dimensions and those of every
readable version after it (every story risky when none follows). In any ancestry, a broken version counts with the
readable versions that fix it, for the commits each fix descends from, back through every broken version before it. A narrowing (a commit with one
parent, never a merge) frees what it took out for its descendants only when a decider's Decision follows a round of a story it names whose head reaches
it (an upkeep story: the decider's Decision alone). The coordinator's first wording (the version at the commit's arrival
on the first-parent chain) was built first and broken by round 1 (fast-forwards rewrite that chain); the own-tree
reading that followed kept a machinery for narrowings (cuts, put-backs, kept versions, start fallbacks) that rounds 6 to
13 broke again and again; the union rule has no such machinery. A closed story is judged by the rules in force at its
live closes, together. Deciders and the round cap are the current file's. `[ledger] since` exempts for the closed-story
codes only what both the commit it names and its point of the trunk reach.

Coordinator's note, 2026-11-30 (a plain note, not a Decision): the deviation from "the version at arrival on the
first-parent chain" is accepted: judging each commit by its own tree's risky.toml, with what its parents' ancestry could
last read, gives one verdict however a branch lands, which matters more than that wording. Its two consequences:
(a) a branch forked before a widening is judged by the wider file only in its pull request, by its own tree once
landed; (b) a narrowing branch's later work is red in its pull request (the base's rules) and green once landed. (b) is
acceptable because a narrowing of risky.toml is itself a risky change with its own story and rounds, so later work
under the narrowed file rests on a reviewed narrowing, and the pull request shows it red. Round 4 runs past the cap by
the coordinator's call; round 5 is the last if needed, and fixes only a false pass on the trunk in a full clone, a false
block of the documented flows, crashes or cost blow-ups, and divergence between check, RISKY_OPEN and the gate.
Partial-clone edges, exotic `--rules-ref` targets and pre-existing items (the later-since mismatch) are known
limitations.

Coordinator's note, 2026-11-30 (a plain note, not a Decision): the coordinator's final breaker on PR #51 (head 8b53322)
found ESC-715's fix looked one step back (an unjudged narrowing merged, or made in two steps, then reverted, still
narrowed the work under it), the gate read reverts oldest first, and a reviewed narrowing, reverted, re-judged the work
landed under it. The coordinator ruled all three in scope: a change to risky.toml counts as "narrowing nothing" only
when it is really reverted and unjudged (no valid clean round or decided last round reaches it); a reviewed one keeps
judging the work landed under it (consequence (b)). The story is reopened for a round 6 past the cap by the
coordinator's call (scope: these three and regressions of S1 to S5 and of the agreement of check, RISKY_OPEN and the
gate), then re-closed.

Coordinator's note, 2026-11-30 (a plain note, not a Decision): round 7 runs past the cap by the coordinator's call
and is the last round; scope: the reverted-narrowing rule and how merges are judged. Only LOWs or only fail-closed
findings: fix them test-first and re-close; any fail-open MEDIUM or worse: fix it test-first and ask the coordinator
before re-closing. Known limitation, accepted: a story that reverts its own unjudged narrowing and then closes with a
clean round whose head reaches the narrowing counts as having judged it, so the No-story work made under the
narrowing in between is judged by the narrower file (as for any reviewed narrowing, consequence (b)).

Coordinator's note, 2026-11-30 (a plain note, not a Decision): rounds 6 to 9 each found a fail-open issue in the
arithmetic that took brought changes' cuts off a merge's; it is replaced by the conservative rule (a merge's cut against
its first parent, judged only by a round reaching the merge itself), with its fail-closed cost in the known limitations.
Round 10 runs past the cap by the coordinator's call, narrow: fail-open through merges and reverts against this rule.

Coordinator's note, 2026-11-30 (a plain note, not a Decision): rounds 6 to 13 each found a fail-open issue in the
narrowing machinery (reverts, merges, forks, starts, roots), several of them regressions against main; it is replaced
by the union rule (above), with one exception for narrowings a decider accepts. Round 14 runs past the cap by the
coordinator's call: fail-open against the union rule, and false errors on documented flows.

## Known limitations (the story's contract)
These are part of the rule as built, not findings (the coordinator, 2026-11-30):
- Narrowing risky.toml frees nothing for later work until a decider's Decision follows a round on the narrowing (for an
  upkeep story, the decider's Decision alone). A narrowing reviewed by a clean round only keeps judging its paths.
- A branch forked before a widening is judged by the wider file only in its pull request (the base's rules); once
  landed, by its own ancestry. Merge `origin/main` into it, or rebase it, for the trunk to judge it so.
- After a widening, a later merge of a pre-rule branch or an unrelated history, or a reverted deletion of risky.toml,
  re-judges landed work below it by the widened rules (fail-closed; main is red there too) (ESC-740).
- A risky.toml that was broken at some point can re-judge work by a wider fix made later (a fix on a branch forked
  under the broken file, a broken add's later widenings): fail-closed; fix a broken risky.toml in the next commit and
  never re-introduce the same broken bytes (the coordinator's rule, round 21).
- When a git call fails inside a merge's own-resolution read, fail-closed covers the merges of the failing git call;
  batching decides which (a merge asked earlier keeps its exact answer). The coordinator's call, round 25.
- A revert counts only as the exact inverse of its target (ESC-335); under the union rule a revert can only put paths
  back, never free any.
- Partial or blobless clones (CI reads a full clone), and `--rules-ref` targets on no ref the ledger reads beyond the
  trunk commits' own trees.
- Pre-existing, outside the story: `check`'s closed-story codes honour a later `[ledger] since` past the rule's start
  (also an uncommitted one, locally) while RISKY_OPEN and the gate do not; `check`'s RISKY_NO_STORY ignores reverts
  (the gate drops a really reverted target).

## Cost (found by the coordinator's final breaker on 49e9b70; fixed and timed in rounds 23 to 25)
Best of 3, origin/main's ledger and this one (the branch after round 25) back to back on synthetic histories
(scratchpad generators: N stories, C commits each, V risky.toml versions; gen3 adds sync merges and risky work,
NARROW/EVIL narrowings and evil merges). The verdicts match 49e9b70's on every benchmarked shape (ESC-754 changes them on purpose
elsewhere). Bar: 2× main on the coordinator's four shapes (the plain 1000×1×0, 2000×1×0, 300×8×30 and 300×8×300), 3× on
any other.

| Shape | check | --release --tip |
|---|---|---|
| 1000×1×0 | 0.91× | 1.11× |
| 2000×1×0 | 0.99× | 1.26× |
| 300×8×30 | 1.07× | 1.24× |
| 300×8×300 | 0.50× | 1.59× |
| gen3 300×8×30 | 1.13× | 1.26× |
| gen3 300×8×300 | 1.05× | 1.71× |
| gen3 NARROW+EVIL 200×20×50 | 1.24× | 1.37× |
| gen3 NARROW+EVIL 300×8×300 | 1.46× | 1.93–2.10× (5.9× at a450c68, timed in round 24) |

`test_HARN_025_S49` counts git calls on two sizes of one shape, so the cost cannot turn quadratic silently.

## User story
As the person who owns the product's risky paths, I want to add a path without turning the trunk red, so that the
rule grows with the product and still judges every change made under it.

## Acceptance criteria
```gherkin
Scenario: [S1] Adding a risky path judges what comes after it
  Given a trunk with landed history and a risky.toml
  When a story adds a path to risky.toml with a clean round
  Then commits that landed before the change are judged by the rules in force then, and later ones by the new rules
  And a widening branch gives one verdict whether it lands by merge or by fast-forward

Scenario: [S2] Narrowing risky.toml never un-judges earlier work
  Given risky work that landed with no story, a story closed with no round, and a change after a close
  When a story narrows risky.toml with a clean round and a decider's Decision
  Then those keep their errors, and later work is judged by the narrower rules
  And a narrowing branch gives one verdict however it lands, its pull request judged by the base's rules
  And a pull of origin/main pushed as it is re-judges no landed trunk commit
  And work landed while risky.toml was deleted or broken is judged once it is back

Scenario: [S3] A pull request is judged by the base's rules, and the trunk's history by its own
  Given a trunk whose risky.toml was narrowed after an unjudged change
  When a pull request is checked
  Then the trunk's history keeps its verdict and the pull request's commits are judged by the base's rules
  And a pull request that widens risky.toml has its commits after the widening judged by it, as the trunk will
  And a pull request that adds risky.toml first is judged once it lands (today's behaviour)

Scenario: [S4] RISKY_OPEN and the release gate read the same per-commit rules
  Given open stories' commits before and after risky.toml widens one path and narrows another
  Then RISKY_OPEN, the summary and `--release --tip` name only the work risky when it landed

Scenario: [S5] A since that exempts a state.toml change exempts nothing in check
  Given a `[ledger] since` past an unjudged state.toml change after the rule's start
  Then `check` reports that change (RISKY_NO_STORY)

Scenario: [S6] A revert made where its target never was reverts nothing in check
  Given a risky change after a close and, on another branch, its twin and a "revert" of it
  Then `check` still reports the change (RISKY_AFTER_CLOSE)

Scenario: [S7] A partial clone counts no revert on its message's word in check
  Given a message-only "revert" of a risky change after a close, in a blobless clone
  Then `check` still reports the change (RISKY_AFTER_CLOSE)

Scenario: [S8] A since on a side branch exempts nothing after the rule in check
  Given a `[ledger] since` naming a side-branch commit merged after risky.toml reached the trunk
  Then `check` reports that branch's unjudged risky work

Scenario: [S9] A closed story's merge counts by its own resolution
  Given a story whose only merge is a clean sync of main, and one whose only risky change is a merge's resolution
  Then only the second is BREAKER_MISSING
  And check asks merges' own resolutions a fixed number of times, however many stories close

Scenario: [S11] An unjudged narrowing landed by a merge and then reverted narrows nothing
  Given an open story's narrowing of risky.toml, merged, No-story risky work under it, and the narrowing reverted with rounds
  Then the work is judged by the file before the narrowing (RISKY_NO_STORY in check and the gate)

Scenario: [S12] An unjudged narrowing made in two steps and then reverted narrows nothing
  Given an open story's narrowing in two commits, No-story risky work under it, and both reverted with rounds
  Then the work is judged by the file before the narrowing

Scenario: [S13] An unjudged narrowing reverted gives one verdict however it landed
  Given the same narrowing committed directly on the trunk
  Then the work is judged by the file before it, as when merged

Scenario: [S14] The gate reads a revert of a revert as check does
  Given a reviewed narrowing, work under it, its revert with rounds, and the revert reverted with rounds
  Then check and `--release --tip` agree

Scenario: [S15] A reviewed narrowing, reverted, re-judges nothing landed under it
  Given a narrowing with a clean round, work landed under it, and its revert with rounds
  Then the work landed under it keeps its verdict (no error)

Scenario: [S16] Reverting a merge re-judges the work under it unless the merge was judged
  Given a narrowing merged, work landed under it, and the merge reverted with rounds
  Then the work is judged by what the merge took out, unless a round reached the merge itself

Scenario: [S17] A reviewed narrowing stays judged after a later round with findings
  Given a reviewed narrowing reverted, then its story records a later round with findings
  Then the work landed under it keeps its verdict

Scenario: [S18] Undoing an unjudged narrowing puts back only what it removed
  Given an unjudged narrowing, then a reviewed one, work under both, and both reverted with rounds
  Then the work is judged by what the unjudged one removed only

Scenario: [S19] A merge's own unreviewed narrowing, reverted, narrows nothing
  Given a merge that resolves risky.toml narrower than both parents, work under it, and the merge reverted with rounds
  Then the work is judged by what the merge's own resolution removed

Scenario: [S20] A reverted unjudged merge puts back all it took out
  Given a merge bringing a reviewed and an unjudged narrowing, work under the reviewed one, and the merge reverted
  Then the work is judged by the merge's whole cut (fail-closed, a known limitation)

Scenario: [S21] An unjudged removal is never stopped by a later reviewed removal
  Given an unjudged removal, a reviewed change putting it back, a reviewed one removing it again, and work under it
  Then once all are reverted, the work is judged by what the unjudged one removed (fail-closed, a known limitation)

Scenario: [S22] A merge from before the rule that narrows, then reverted, narrows nothing
  Given a branch forked before risky.toml, merged with a narrower file, work under it, and the merge reverted
  Then the work is judged by what the merge took out against its first parent

Scenario: [S23] A merge that takes a stale file, then reverted, un-widens nothing
  Given a reviewed widening, a stale branch merged with its older file, work under it, and the merge reverted
  Then the work is judged by the widened file

Scenario: [S24] A reverted merge puts back what a brought change it did not undo removed
  Given an unjudged narrowing merged after the trunk's file changed (or touched again on its branch), work under it,
  and the merge reverted with rounds
  Then the work is judged by the file before the narrowing

Scenario: [S25] A merge brought by a merge, then reverted, narrows nothing
  Given an unjudged narrowing merged into a branch, that branch merged into the trunk, work under it, the merge reverted
  Then the work is judged by what the trunk's merge took out

Scenario: [S26] A judged sync merge stops no put-back, however the branch lands
  Given an unjudged narrowing on the trunk, a branch that syncs it in a judged merge and lands, work after it,
  and the narrowing reverted with rounds
  Then the work is judged by what the narrowing removed, merged or fast-forwarded alike

Scenario: [S27] A reverted re-add after a deletion or a broken file narrows nothing
  Given a reviewed deletion (or break) of risky.toml, an unjudged re-add of a narrower file, work under it, both reverted
  Then the work is judged by the file kept through the deletion

Scenario: [S28] A reverted narrow add on a branch from before the rule narrows nothing
  Given a branch forked before risky.toml, an unjudged add of a narrower file on it, work under it, the add reverted
  Then the work is judged as the rest of that branch is (the start's version)

Scenario: [S29] An unjudged first add, reverted, is no floor
  Given an unjudged first add of a narrower risky.toml, work under it, the add reverted, then a reviewed add
  Then the work, and a branch forked before the rule, are judged by the stricter rules

Scenario: [S30] An extra add on an old branch judges its earlier work no looser
  Given a reviewed add then a reviewed narrowing on the trunk, and an old branch's work followed by an extra add
  Then the branch's earlier work keeps the verdict the start's version gives

Scenario: [S31] A root commit adding a narrower file, reverted, narrows nothing
  Given an orphan branch whose root adds a narrower risky.toml, work under it, the root reverted, merged
  Then the work is judged by the stricter rules

Scenario: [S32] A narrowing frees nothing until a decider's Decision follows its round
  Given a story narrowing risky.toml with a clean round, and No-story work on a path it removed
  Then the work is judged by the wider rules, unless a decider's Decision follows that round

Scenario: [S33] A sync merge naming a story frees no narrowing nobody decided
  Given an undecided narrowing synced into a story's branch by a merge naming it, and a decided round on that story
  Then No-story work on a path the narrowing removed is judged by the wider rules, landed by merge or fast-forward

Scenario: [S34] A widening after a pre-rule merge or a reverted deletion re-judges nothing
  Given landed work after a pre-rule branch's merge, or after a reverted deletion of risky.toml, and then a widening
  Then check and the gate stay green

Scenario: [S35] Landed pre-rule work is not re-judged by a later widening
  Given a branch forked before the rule, merged after it, and then a widening
  Then check stays green

Scenario: [S36] A broken version's dimensions stay in the union
  Given a broken risky.toml naming a dimension, and a later version without it
  Then a story with that dimension still needs its round

Scenario: [S37] An add after a widening re-judges landed work below it, fail-closed (a known limitation)
  Given landed work and a closed story, a widening, then a pre-rule branch's merge, an unrelated history's merge or a
    reverted deletion of risky.toml
  Then that work is judged by the widened rules, as on main

Scenario: [S38] A later add frees no earlier or pre-rule work
  Given a reverted strict add and a narrower re-add, an unjudged narrow first add removed by `git rm` or a partial
    revert, or a pre-rule branch landing after a widening (with or without an unrelated merge first)
  Then the work under them is judged by the stricter rules

Scenario: [S39] A later add keeps a decided narrowing freed
  Given a decided narrowing, landed and shipped work on a path it freed, then a pre-rule branch's merge, an unrelated
    history's merge or a reverted deletion of risky.toml
  Then that work stays green in check and the gate, while a pre-rule branch's own work keeps the whole floor

Scenario: [S40] A broken add fixed by the next edit floors by the fixed version
  Given a first adoption committing a broken risky.toml, fixed by the next edit
  Then a plain story closed on main or on a branch forked before it stays green after an old branch merges,
    pre-rule work on a fixed version's path is judged, and a broken add never fixed still makes every story risky

Scenario: [S41] A broken add's narrower fix frees nothing in the floor
  Given a broken first add listing a path or a dimension, fixed by a narrower version with no Decision
  Then pre-rule work on that path, and a story with that dimension closed before the rule, are still judged

Scenario: [S42] Work under a broken first add is judged once it is fixed
  Given a first adoption whose risky.toml does not read, No-story work and a story closed under it, then the fixing edit
  Then the work is judged by the fixed rules, in check and the gate, and the story by every story being risky, in check
    (the gate judges stories by their risky commits, as before)

Scenario: [S43] A broken add's floor is one however a pre-rule branch lands
  Given an unreadable first add, its fix, an undecided narrowing, and a pre-rule branch's work on a fixed path
  Then the work is judged, landed by merge or by a sync of main and a fast-forward

Scenario: [S44] A decided fix dropping a dimension keeps its paths in the floor
  Given an unreadable first add naming a dimension, a decided fix that drops the dimension, a decided narrowing, and a
    pre-rule branch's work on the fix's path
  Then the work is judged, landed by merge or by a sync and a fast-forward

Scenario: [S45] Work under a broken file after a decided narrowing is judged by its fix
  Given a decided narrowing, a broken risky.toml, No-story work on a freed path, then a fix that puts the path back
  Then the work is judged, in check and the gate

Scenario: [S46] A later fix of the same broken bytes re-judges no earlier history
  Given a broken risky.toml fixed, landed work, then the same broken bytes again (or the fix reverted) and a wider fix,
    on the trunk or in a pull request
  Then the landed work stays green

Scenario: [S47] Work under a broken file edited again before its fix is judged
  Given a broken risky.toml, No-story work under it, the file edited to other broken bytes or another mode, then fixed
  Then the work is judged by the fix, after a decided narrowing too

Scenario: [S48] An unrelated decided narrowing keeps a broken add's fix in the floor
  Given a decided narrowing of one path, and a pre-rule branch that adds a broken risky.toml, syncs main and fixes it
  Then the branch's earlier work on the fix's path is judged

Scenario: [S49] The git calls do not grow with the stories or the versions
  Given two histories of one shape, the larger with three times the stories and four times the risky.toml versions
  Then check and --release --tip start a handful of git calls more at most, with the recorded verdicts

Scenario: [S50] An upkeep Decision frees no narrowing after the first close
  Given an upkeep story closed by a decider's Decision, then a narrowing that closes it again
  Then No-story work on a path the narrowing removed is still judged

Scenario: [S51] Merge notes come only from a merge's own rules
  Given a merge no version of risky.toml judges risky by its own rules, and a non-empty info/attributes or a merge
    config key
  Then check raises no MERGE_ATTRIBUTES or MERGE_CONFIG note

Scenario: [S52] The run caches hold one repository each
  Given one imported ledger run on a repository and then on a copy that differs in info/attributes
  Then the copy's verdicts are those a fresh run gives

Scenario: [S53] A failing git read names its subcommand
  Given a git read with global options that git refuses
  Then the error names the subcommand, never an option

Scenario: [S10] `--release` lists no story whose close the version reverts
  Given a version that ships a story's close and its revert
  Then `--release` does not list that story, a revert only a tag off the trunk holds included
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| a tightened rule and the history before it | integration (real git) | tests/test_breaker_stories.py |
| a narrowed rule, a pull request, RISKY_OPEN and the gate | integration (real git) | tests/test_breaker_stories.py |
| check's closed-story holes and `--release`'s list | integration (real git) | tests/test_breaker_stories.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-025` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
- Round 1 · head 4dbb09d599f5f3d5e935310c0fb6967141e06b59 · 5 findings: ESC-702, ESC-703, ESC-704, ESC-705, ESC-706 · fixed in 20dc86a
  - ESC-702 (HIGH): a narrowing branch landed by fast-forward un-judged its later commits while a merge landing
    judged them. ESC-703 (MEDIUM): a pull of origin/main pushed as it is re-judged a landed trunk commit by the wider
    file it was never made under. Both from reading "the trunk's version before arrival" off the first-parent chain,
    which landings rewrite: a commit is now judged by its own tree (plus the base's rules in a pull request), one
    verdict however it lands; the narrowing branch's later work stays red in its pull request (the base's rules) and
    is green once landed. ESC-704 (HIGH): work landed while risky.toml was deleted or broken went unjudged once it
    came back (the gap kept only the always-risky paths). ESC-705 (LOW): check asked merge_own_hits once per closed
    story. ESC-706 (LOW): `--release` listed a story whose close only an off-trunk tag reverts. Not findings: widening
    by merge and fast-forward, a narrowing pull request, re-closes after a widening, `--rules-ref`, since cases,
    reverts made where their target never was, a directory, symlink or octopus, unrelated histories. Pre-existing,
    noted: `check`'s closed-story codes read the work tree's uncommitted since locally (ESC-445's check is RISKY_OPEN's
    and the gate's only); a close shipped in v1.0 and reverted later may be missing from `--release v1.0.0` (records
    drop reverted closes; not probed).
- Round 2 · head a1cfec8825ac2a9632a73b57e0ee0c10aadb9792 · 3 findings: ESC-707, ESC-708, ESC-709 · fixed in d2e32fe
  - ESC-707 (HIGH): with two adds neither precedes (no single start), a commit from a branch forked before both had
    no file anywhere and was judged by no rule; it takes the current rules now. ESC-708 (HIGH): the version a deleted
    risky.toml keeps followed the first parent only, so a pull of origin/main into an old branch pushed as it is
    narrowed it for later trunk work; a commit with no readable file now keeps every parent's. ESC-709 (MEDIUM):
    `--rules-ref` to a commit on no ref the ledger reads dropped trunk commits' own trees. Not findings: widening and
    narrowing on the trunk, directory and symlink rows, grouping by paths, reverted closes, since cases, off-trunk
    tags. Noted for the coordinator (by design since round 1): a branch that narrows risky.toml, commits a No-story
    risky change, restores the file and merges leaves that commit green on the trunk and in the gate (red in its pull
    request). Pre-existing: `check`'s closed-story codes let a later `[ledger] since` past the rule's start exempt
    unjudged work committed after the start (a story commits state.toml with since = that work), while RISKY_OPEN and
    the gate do not (HARN-027's strict reading); the same with origin/main's ledger.
- Round 3 · head f6ca854734c4749d29504300c7e4929d40d0fbd0 · 2 findings: ESC-710, ESC-711 · fixed in 463762f
  - ESC-710 (HIGH): `check`'s closed-story codes read `[ledger] since` as a point of the trunk's first-parent chain
    and exempted all it reached, so a side-branch since (or one a pull of origin/main pushed as it is moved off the
    chain) exempted trunk work the since never reached, landing-dependent; a since now exempts only what both its
    commit and its point reach. ESC-711 (MEDIUM): a pull request's commit from a branch forked before the rule took
    the base's narrower rules where the trunk takes the start's version, so the pull request passed and its merge
    turned the trunk red; it takes the start's version too. Not findings: a pre-rule branch merged after a widening
    (red only in its pull request, by design), rebase against merge landings, tree_versions rows, kept paths of a
    deleted file, off-trunk tags, the bounded git calls, `--release`'s revert filtering, no crash.
  - The cap (3) is reached with this round's findings fixed but no clean round after them: another round, or landing
    as it is, is the coordinator's call (2026-11-30).
- Round 4 · head 3f793548b84f2f2cd2723d5eeceabf8321f85fcf · 2 findings: ESC-712, ESC-713 · fixed in a179a07
  - Past the cap: round 4 run by the coordinator's call (2026-11-30), under the stopping rule in the coordinator's
    note above.
  - ESC-712 (LOW, divergence): check judged a closed story's commits by the rules it closed under while the gate read
    their own trees only; the gate reads them as check does. ESC-713 (MEDIUM, false pass): a branch forked before the
    rule with a broken risky.toml, or a directory at its path, in its own tree escaped the start's version; nothing
    readable now takes it. Not findings: git calls grow per risky.toml version only (about 6 each), merges in
    tree_versions, sync merges after a widening, the adoption flows, old and off-trunk tags, since_point, no crash.
    Pre-existing: check's RISKY_NO_STORY ignores reverts where the gate drops a really reverted target; with no rule
    start, check's and RISKY_OPEN's since readings can differ for an off-trunk since.
- Round 5 · head 51cba18bbe69ed44b00daa63b16a1a52deae40b1 · 2 findings: ESC-714, ESC-715 · fixed in 431e95c
  - Past the cap: round 5 run by the coordinator's call (2026-11-30), the last by the coordinator's stopping rule.
  - ESC-714 (MEDIUM, divergence): round 4's fix made the gate count a closed story's commits after its close by the
    rules it closed under, so a Part-of commit after a reviewed narrowing was green in check and refused by the gate;
    the gate counts by the close's rules only what does not come after the first close, as check does. ESC-715
    (MEDIUM, false pass): an unjudged narrowing, No-story risky work under it, then the narrowing really reverted under
    a story with rounds left the work judged by nothing; a version a really reverted commit brought now counts with the
    one before it. Not findings: a narrowing branch's later work red only in its pull request (by design), a closed
    story re-judged by the wider rules at its close, a pre-widening commit beside a close (BREAKER_STALE in both),
    deleted, broken, odd and gitlink files, merges in tree_versions, old and off-trunk tags, sync merges, widening, the
    adoption start, bounded git calls, no crash. Pre-existing: check's RISKY_NO_STORY ignores reverts.
  - The story closes with this round's findings fixed and no clean round after them, by the coordinator's stopping
    rule (2026-11-30): a Decision on it, or another round, is the coordinator's call. Known limitations: partial-clone
    edges, exotic `--rules-ref` targets, and the pre-existing later-since mismatch and RISKY_NO_STORY revert reading.
- Round 6 · head 863e401b84ea078f6431ba70f541860d65b939a6 · 3 findings: ESC-719, ESC-720, ESC-721 · fixed in 33161e7
  - Note (2026-11-30, the coordinator's final cold breaker on PR #51, head 8b533226537df4c99ed00eaa5fe3968d58e3c675): 3
    findings, ESC-716 (HIGH: an unjudged narrowing merged, or in two steps, then reverted still narrowed the work under
    it), ESC-717 (MEDIUM: the gate read reverts oldest first), ESC-718 (MEDIUM: a reviewed narrowing, reverted,
    re-judged the work landed under it), fixed in 863e401; the story reopened for round 6, past the cap by the
    coordinator's call.
  - Past the cap: round 6 run by the coordinator's call (2026-11-30); scope: the reverted-narrowing rule, regressions
    of S1 to S5, and the agreement of check, RISKY_OPEN and the gate.
  - ESC-719 (HIGH): a merge that brought a reviewed narrowing read as unjudged, so reverting the merge (GitHub's Revert
    button) re-judged the work landed under it; a merge is judged by the changes it brings. ESC-720 (MEDIUM): a
    reviewed narrowing read as unjudged once its story recorded a later round with findings; a round that once judged
    it judges it for good. ESC-721 (LOW/MEDIUM): undoing an unjudged narrowing put back every path the version before
    it had, a later reviewed narrowing's too; it puts back only what it removed. Not findings: a story reverting its
    own narrowing and closing with a clean round (that round judged it; noted for the coordinator, since nobody judged
    the work under it), a revert made after a later change to risky.toml (no exact inverse, so no revert: the existing
    rule), an unjudged narrowing merged in two steps and reverted with `-m 1`, the gate's ordering, bounded cost.
- Round 7 · head db58022f1a8b079243b2795a287ff23917a06eba · 3 findings: ESC-722, ESC-723, ESC-724 · fixed in a85fb79
  - Past the cap: round 7 run by the coordinator's call (2026-11-30); scope: the reverted-narrowing rule and how
    merges are judged.
  - ESC-722 (HIGH, fail-open): a merge whose own resolution narrowed risky.toml further than both parents was judged
    by the changes it brought, so reverting it left that removal unjudged; such a merge is a change of its own, judged
    by a round reaching it. ESC-723 (MEDIUM, fail-closed): a reverted merge bringing a reviewed and an unjudged
    narrowing put back what both removed; each brought change is judged on its own. ESC-724 (LOW, fail-closed): an
    unjudged removal kept judging a path a later reviewed change removed again; a put-back stops there. Not findings:
    reviewed, reverted, re-applied and reverted again (direct and merged), `-m 2` reverts, octopus (reduces to
    ESC-723), a criss-cross sync merge's own narrowing (stays red on the sync merge), bounded cost, no crash.
  - The coordinator ruled a narrow round 8 (2026-11-30, a plain note, not a Decision): fail-open only, through merges.
- Round 8 · head 2c8cfe870f331f23b38e5993ba06c5d8b955242b · 2 findings: ESC-725, ESC-726 · fixed in 79abf7e
  - Past the cap: round 8 run by the coordinator's call (2026-11-30); scope: fail-open through merges, against the
    story's contract (its known limitations above).
  - ESC-725 (MEDIUM, fail-open): a merge of a branch forked before the rule that narrowed risky.toml removed nothing
    by the rule (a parent had no file), so reverting it unjudged left the work under it unjudged. ESC-726 (MEDIUM/HIGH,
    fail-open): a merge that took a stale branch's file, undoing a reviewed widening, was no change at all; the same as
    a plain commit was judged. A merge's change is now measured against its first parent, less what the changes it
    brings took out. Notes (fail-closed): an orphan branch whose root adds a narrower risky.toml, merged with
    unrelated histories, leaves no single start and turns the first add red; a `-m 2` revert of a merge is no real
    revert. Not findings: a merge inside a merge, octopus merges, un-widening merges left unreverted (RISKY_OPEN or
    RISKY_NO_STORY show).
  - By the coordinator's rule (2026-11-30, a plain note): a fail-open finding was fixed conservatively, so one more
    narrow round runs.
- Round 9 · head 9e4bbfec9b8a4135f7dc6c00c8f538b7eccd11b5 · 1 finding: ESC-727 · fixed in 66e3eb4
  - Past the cap: round 9 run by the coordinator's call (2026-11-30), the one more narrow round after round 8's
    fail-open fix; scope: the story's contract, merges.
  - ESC-727 (MEDIUM, fail-open; there since round 6): a reverted merge's cut was taken less every change it brought,
    even an unjudged one its revert did not undo exactly (the trunk's file changed meanwhile, or the branch touched it
    again), so the work under the merge went unjudged; a brought change's cut comes off only when that change is
    judged or itself undone. Notes: the merges asked of `brought_by` grow with merges that change risky.toml (not per
    commit or per story). By the coordinator's rule this round had a finding, so the coordinator decides what follows.
- Round 10 · head 69b58932fc0fca658fbc4d93134587ef1397155e · 1 finding: ESC-729 · fixed in d7df84c
  - Past the cap: round 10 run by the coordinator's call (2026-11-30); scope: fail-open through merges and reverts,
    against the simplified merge rule.
  - ESC-729 (MEDIUM, fail-open): a later judged change carrying the same removal stopped an unjudged, reverted
    narrowing's put-back, so a judged sync merge that only brought the narrowing in hid the work under it when the
    branch landed by fast-forward; a put-back is never stopped now (ESC-724's case becomes fail-closed, a known
    limitation). Notes: the put-back walks every descendant once per bad change (O(bad x commits)); a `-m 2` revert of
    a narrowing merge is no exact inverse, so no revert. Not findings: a stale sync merge dropping a reviewed widening
    (RISKY_OPEN for its story, refused by the gate), reverts of reverts, a judged merge bringing an unjudged narrowing,
    reverse-order merges. By the coordinator's rule a fail-open finding goes back to the coordinator.
- Round 11 · head 430ab42fc538b5d8e9f1b62575112ac1ac949a90 · 1 finding: ESC-730 · fixed in a78245d
  - Past the cap: round 11 run by the coordinator's call (2026-11-30); scope: fail-open through merges, reverts and
    landings, plus a cost check.
  - ESC-730 (MEDIUM, fail-open, a regression of this story): an unjudged re-add of a narrower risky.toml after a
    reviewed deletion or a broken file took out nothing by the rule and, reverted, left the work under it unjudged; a
    cut is now measured against the versions the first parent kept. Cost: a synthetic 4998-commit history with 34
    unjudged reverted narrowings, `check --ci` 2.2 s against main's 1.6 s and `--release --tip` 2.1 s against 1.5 s
    (about 1.4x, under the 2x bound), the same verdicts. Notes (fail-closed): a non-exact merge revert leaves the
    brought narrowing flagged; a `-m 2` revert of a reverse-merge landing likewise. The fix adds logic, so by the
    coordinator's rule it goes back to the coordinator.
- Round 12 · head ac66215f31f1153065fea5bcadd0e36296afb812 · 1 finding: ESC-731 · fixed in f53b2b9
  - Past the cap: round 12 run by the coordinator's call (2026-11-30); scope: fail-open around "no readable file in
    the first parent", and false errors on first adoption and harness upgrades.
  - ESC-731 (MEDIUM, fail-open, a regression of this story): on a branch forked before the rule, an unjudged add of a
    narrower risky.toml, reverted, left the work under it unjudged; with nothing kept, a cut is now measured against
    what judges such a commit (the start's version, or the current rules). Not findings: renames and case changes of
    risky.toml and back, an emptied file, re-adds through merges, chains; harness upgrades closed by a decider's
    Decision (bringing, re-bringing after a deletion, or narrowing risky.toml) stay green. Notes (fail-closed): an
    extra add on a branch forked before the start leaves no single start and the rule's first No-story add turns red
    (ESC-707). The fix adds logic, so by the coordinator's rule it goes back to the coordinator.
- Round 13 · head 9d47c8b6ddebf0f5e3719e357303aeb90b1cbd58 · 3 findings: ESC-732, ESC-733, ESC-734 · fixed in 0d4d446
  - Past the cap: round 13 run by the coordinator's call (2026-11-30); scope: fail-open around the "nothing kept"
    fallback, concurrent adds, adds on branches forked before the start; first adoption re-probed explicitly.
  - ESC-732 (MEDIUM, fail-open): an unjudged first add of a narrower risky.toml, reverted, was the rule's start and so
    its own baseline and the floor. ESC-733 (LOW/MEDIUM, fail-open): an extra add on an old branch left no single
    start, judging that branch's earlier work by the current, narrower rules alone. ESC-734 (LOW/MEDIUM, fail-open):
    a root commit adding a narrower file was never a change. Fixed monotonically: nothing readable is judged by the
    stricter of every add's version and the current rules; roots count. Not findings: first adoption (18 variants:
    direct, PR merge, fast-forward; no since, since before, since at the adoption; the add under No-story or a story)
    and harness upgrades replacing risky.toml (12 variants), all errorless in check, `check --ci` and the gate.
  - Rounds 12 and 13 both had findings, so by the coordinator's rule this goes back to the coordinator.
- Round 14 · head 4c8e2846324a819f71ce52ff472c5a4161a32e2f · 3 findings: ESC-736, ESC-737, ESC-738 · fixed in 46d4212
  - Past the cap: round 14 run by the coordinator's call (2026-11-30), the first on the union rule; scope: fail-open
    against the union rule, plus false errors on documented flows.
  - ESC-736 (fail-open, against the union rule): a merge syncing main into a story's branch, naming that story, read
    as a narrowing, so the story's decided round freed a narrowing nobody decided. Fixed: only a commit with one
    parent can free anything. ESC-737 (HIGH, false error): a pre-rule branch's merge or a reverted deletion counted as
    an add, and the floor read the current rules, so a widening turned landed history red. ESC-738 (false error):
    landed pre-rule work re-judged by a later widening. Fixed: the floor reads the adds' versions only.
  - Reported LOW: a broken version's dimensions left out of the union. First recorded here as not reproduced, wrongly:
    that check swapped the ledger copy the tests do not load. Reproduced at round 16 as ESC-739, fixed with round 16.
  - ESC-736 is fail-open against the union rule itself, so by the coordinator's rule this goes back to the coordinator.
- Round 15 · head 2068092ccaaedcc4f370fb316e7e5593a96b4818 · 1 finding: ESC-740 · fixed in 89a50a3
  - Past the cap: round 15 run by the coordinator's call (2026-11-30); scope: the floor without the current rules,
    ESC-736's shape with octopus merges and single-parent squashes, false errors on documented flows.
  - ESC-740 (MEDIUM, false error): a merge of a pre-rule branch or an unrelated history, or a reverted deletion, made
    after a widening counted as an add carrying the widened version, so landed work below it took that floor. Fixed:
    a commit's floor reads only the adds that do not descend from it, unless the add it descends from was reverted.
  - Not findings: the floor without the current rules opened nothing beyond the union rule and known limitation (a);
    octopus sync merges free nothing. Notes: a squashed sync of main (or a cherry-picked narrowing reworded to the
    story) is a single-parent change naming the story, so that story's decided round frees it, as the contract reads;
    adopting through a merged upgrade branch flags risky work made beside it (ESC-398's design, as on main), against
    skills/harness-upgrade/SKILL.md step 3's wording, which is outside this story.
  - The fix loosens the floor, so a fresh round follows.
- Round 16 · head d172970541ac2b0a471f7d256230df26494605a8 · 3 findings: ESC-741, ESC-742, ESC-743 · fixed in 8d1944c
  - Past the cap: round 16 run after round 15's fix, which loosened the floor; scope: that loosening.
  - All three fail-open, found against 89a50a3 and closed by reverting its floor (the coordinator's call, option A):
    ESC-741 (MEDIUM): a reverted strict add and a narrower re-add left pre-rule work judged by the narrower one alone.
    ESC-742 (MEDIUM): an unjudged narrow first add removed by `git rm` or a partial revert left work under it unjudged
    (regression vs main). ESC-743 (LOW/MEDIUM): a pre-rule branch landing after a widening was judged by the first
    add's narrower version, its verdict flipping on an unrelated earlier merge (regression vs main).
  - ESC-740 is a known limitation since the revert, fail-closed (main is red there too); S37 asserts the red. ESC-739
    (round 14's broken-version dimensions, LOW, fail-open) fixed monotonically alongside.
- Round 17 · head 19d4256bf32ce3eda20e4c09c3a0f6f8ac91cf95 · 2 findings: ESC-744, ESC-745 · fixed in 6f73cc2, dc1128c
  - Past the cap: round 17 run by the coordinator's call (2026-11-30); scope: the revert of round 15's floor reopens
    none of round 16's findings nor ESC-736 to ESC-738; fail-open against the union rule; false errors on documented
    flows. All of that held.
  - ESC-744 (MEDIUM, false error, a regression against main): the floor never subtracted what a decided narrowing
    freed, so a later add of the ESC-740 kinds turned landed, shipped work red. Fixed, a loosening the coordinator
    approved: a commit descending from a decided narrowing keeps it freed in its floor.
  - ESC-745 (LOW/MEDIUM, false error, a regression against main): a broken first add, fixed by the next edit, carried
    `all` into the floor. Fixed by the coordinator's rule: a broken add floors by the first readable version after it
    on the trunk; with none, `all` stays.
  - Notes: a squash sync of main naming the story frees an undecided narrowing through that story's decided round
    (round 15's note, accepted as the contract reads); a blobless offline clone stops (exit 2) once risky.toml has
    two versions, as on main (the coordinator files it, outside this story).
  - Both fixes loosen the floor, so round 18 follows.
- Round 18 · head a5a5259504197f8af5f302903dda6b1629f76357 · 1 finding: ESC-746 · fixed in e438d04
  - Past the cap: round 18 run by the coordinator's call (2026-11-30); scope: the two floor loosenings of round 17
    (what a decided narrowing freed; a broken add's fixing version), round 16's findings and ESC-736 to ESC-745.
  - ESC-746 (LOW/MEDIUM, fail-open, a regression against round 17's head): a broken add's narrower fix dropped the
    broken version's paths and dimensions from the floor. Fixed monotonically: the floor keeps both.
  - Held: no commit outside a decided narrowing's descendants got its freed paths (octopus merges, syncs naming the
    story, pre-rule work made later); a reverted fix and a side-branch broken add stayed judged; every earlier
    scenario. Note: a broken add whose fix widens floors pre-rule work by the wider version (fail-closed, as the rule
    reads).
  - A monotonic fix, so round 19 follows.
- Round 19 · head daaf88d93aad071a870ef3a17319ad40e2e1ffaf · 2 findings: ESC-747, ESC-748 · fixed in ea82e2f
  - Past the cap: round 19 run by the coordinator's call (2026-11-30); scope: ESC-746's change and the floor after
    rounds 17 and 18. S29 to S41 held.
  - ESC-747 (MEDIUM, fail-open, a regression against main): work made under an unreadable first add, before its fix,
    was judged by the always-risky paths alone. ESC-748 (MEDIUM, fail-open): a sync-and-fast-forward landing found an
    undecided narrowing as an unreadable add's fix. Fixed by the coordinator's call (both tighten only): a broken
    version counts with the readable versions that fix it, in any ancestry; the floor reads a broken add as every
    readable version after it, up to a decided narrowing. Work committed under a broken tree already judges every
    story (S42 asserts it).
  - Round 19 had findings, so it went to the coordinator; round 20 follows.
- Round 20 · head 21431d7bbe278384168b48a3d785dbe2414e9af3 · 3 findings: ESC-749, ESC-750, ESC-751 · fixed in b26e36c, 25a36cd
  - Past the cap: round 20 run by the coordinator's call (2026-11-30); scope: the floor lookup's stop at a decided
    narrowing, the ancestry extension for broken versions, S33 to S43 (all held).
  - ESC-749 (MEDIUM, fail-open): a decided fix dropping a dimension left the lookup with its own paths. ESC-750
    (LOW/MEDIUM, fail-open): put-backs read a broken version without its fix. Both fixed monotonically.
  - ESC-751 (MEDIUM, false error, a regression): fixes keyed by bytes let a later fix of the same broken bytes re-judge
    earlier history, a pull request's included. Fixed by the coordinator's positional rule (a loosening the coordinator approved).
  - The coordinator's stopping rule for round 21: in the broken-file class, fail-open findings are fixed; fail-closed
    ones become a known limitation ("fix a broken risky.toml in the next commit and avoid re-introducing the same
    broken bytes").
- Round 21 · head 29c585e324e55965f5b64a9f54168c0dd8a8e488 · 2 findings: ESC-752, ESC-753 · fixed in e52f7d3
  - Past the cap: round 21 run by the coordinator's call (2026-11-30); scope: the per-commit fixes, the lookup's stop,
    the put-backs, S33 to S46 (all held).
  - ESC-752 (MEDIUM, fail-open, broken-file class, a regression against main): a broken file edited again before its
    fix left the work under its first broken version unjudged. ESC-753 (LOW/MEDIUM, fail-open, broken-file class, a
    regression against main): an unrelated decided narrowing dropped a broken add's fix from the floor. Both fixed
    monotonically, as the coordinator's rule asks for fail-open findings in that class.
  - Note, fail-closed, broken-file class (a known limitation by the coordinator's rule): a wider fix on a branch forked
    under a broken file re-judges work landed under it on the trunk (main is red too).
  - Fail-open findings, so back to the coordinator before round 22.
- Round 22 · head 328e19708ec034ad3f75e8a751b07e1f97746e85 · clean
  - Past the cap: round 22 run by the coordinator's call (2026-11-30); scope: the walk back through broken versions
    (modes, renames, deletions and merges in between, a directory, symlink or submodule at the path) and the floor with
    no stop. Four contract-derived fuzzers over random graphs (`check`, `check --ci`, `--release --tip`, closed
    stories), 0 mismatches; S33 to S48 held.
  - Notes, not findings: the release gate does not list a story that is risky only by a broken or deleted file, its
    front matter, a dimension or a touch (it judges stories by their risky commits, on main too), so S42 now says
    `check` for the story; the fix walk is quadratic in a contrived graph (3,000 fixes off one broken run); a
    directory at the path that loses one of its files reads as no file (no wrong verdict: the floor covers it).
  - Clean, so HARN-025 closes again.
- Round 23 · head a450c68c5a21ca27107058f5ce92723c688e8dc3 · 2 findings: ESC-756, ESC-757 · fixed in 33dacf9
  - Before it, after round 22's close, the coordinator's final breaker on 49e9b70 found no fail-open in the union
    rule, but a blocking cost regression (3.5× to 9× main, ESC-755) and an upkeep Decision freeing a narrowing after
    its first close (ESC-754, masked): both fixed in a450c68, the cost by batching git's answers with no verdict change.
  - Round 23 (differential fuzzers against 49e9b70, the cost shapes): ESC-756 (cost, 2 to 5.6× main with sync merges
    and risky work on every branch) and ESC-757 (a spurious MERGE_* note from the union ask, warning only).
- Round 24 · head 33dacf9237a6413368936028d1cecb317a7d9507 · 2 findings: ESC-758, ESC-756 · fixed in 9f32297
  - No verdict change over 1,380 seeds. ESC-758 (run caches not keyed by repository, only by reassigning ROOT);
    ESC-756 still over 2× on narrowing histories with evil merges (per-call hash-object, per-merge merge-base).
- Round 25 · head 9f32297f9fb5b85c846c829ae8376e86e7a55358 · 1 finding: ESC-759 · fixed in 7c06904
  - No verdict change in normal use over 483 seeds (merge-tree and merge-base failures injected, partial clones).
    ESC-759: a failing git read named "-c". Note, the coordinator's call (option A): under an injected failure inside
    a merge's own-resolution read, fail-closed covers the merges of the failing call (a known limitation now).
- Round 26 · head a242033e932cf8309e46a3024ee1657eb79a7cec · 1 finding: ESC-759 · fixed in 52e7b87
  - ESC-759's message loop raised IndexError for an argument list of options only (no caller passes one); and two
    wording notes on the cost section. 360 tests OK, 50 seeds equal.
- Round 27 · head 52e7b87a629b0223b5524d418b160f1137553fcf · clean
  - No code finding: 360 tests OK, 30 seeds equal to a242033, every call shape names its subcommand. Notes: an
    options-only read with no stderr reads "git fetch failed" from last_error's older fallback (no caller passes one);
    the cost section's wording (ESC-757 is no verdict change, the bar) is fixed in the close.
  - Clean, so HARN-025 closes again; main is merged after HARN-035 lands (the coordinator's order).
- Round 28 · head 1d2042d0921f17b4e08d91c034c4de2a6ec37792 · 2 findings (records) · fixed in 2db6faf
  - After round 27's close: main merged (cb73d4b, HARN-001 and HARN-035), HARN-025's escapes moved to the coordinator's
    range (ESC-455..514, all taken by other stories on main, became ESC-700..759), and tests/test_breaker.py split in
    three along its classes to fit a 360 s CI shard (360 tests, the same ids, bodies byte-identical; shards ≤ 346 s).
  - Findings, records only: 41 rows of docs/escapes.md still cited tests/test_breaker.py for moved tests; HARN-025's
    touches lacked the split's files. No verdict, test or id collision.
- Round 29 · head 2db6faf33d5aceb4e69a19b32f4bb5031b16c241 · 1 finding (records) · fixed in 51a4fd1
  - HARN-027's ESC-447 row still cited tests/test_breaker.py for its moved test. Everything else held: 360 tests pass,
    the shard plan, a comment-only ledger.py diff, ESC-700..759 unique.
- Round 30 · head 51a4fd11dd6be33c1f78274b71516e20a9b9ce6d · clean
  - Every test citation in docs/escapes.md names the module that holds its test; doctor --scope passes; HARN-025
    closes again.
