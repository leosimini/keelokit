+++
id = "HARN-027"
epic = "HARN"
title = "Risky work under a story that never closes is still judged"
wave = 31
depends_on = ["HARN-022"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "scripts/release.sh", "tests/test_breaker.py", "docs/ledger.md", "docs/releasing.md", "docs/escapes.md", "skills/keelokit/SKILL.md", "CHANGELOG.md", "backlog/stories/HARN-027-risky-work-under-an-open-story.md"]
dimensions = ["logic", "dx"]
invariants = []
risky = true
+++
## Context
Found while building HARN-024 (coordinator, 2026-11-29); it predates HARN-024 (HARN-021, HARN-022). Risky work under a
story that never closes is never judged: `Part-of: <open story>` on a risky path passes in the pull request and on the
trunk. RISKY_NO_STORY needs no story named, RISKY_AFTER_CLOSE a closed one, and BREAKER_* look only at stories a
`Story:` commit closes, so a story kept open forever (or a throwaway story file) carries risky changes to the trunk
with no breaker round and no person's Decision. An upkeep story left open after its upgrade is the same case.

Direction to weigh (the coordinator's notes, nothing decided yet):
- an open risky story's `Part-of:` work on a risky path needs a round within N days of reaching the trunk, or before
  the next release tag (`ledger.py --release` already knows what a version holds); or
- at least a warning that lists the open stories carrying risky work on the trunk, with their oldest such commit, so
  the release check (docs/releasing.md, step 1) and `/keelokit` show it.

The coordinator's decision, 2026-11-30 (a plain note, no Decision line): both, so the gap is always visible and
blocking where it matters:
1. **RISKY_OPEN**, a ledger warning on the trunk and in a pull request: each open story with risky commits after the
   rule's start (on the trunk, or in what the pull request brings) that no clean round reaches, with its oldest such
   commit and how many. `ledger.py`'s summary, `show <ID>` and `--json` (`risky_open`) show it, so `/keelokit` does.
2. **A release gate**: `ledger.py --release vX.Y.Z` reports it as an error (exit 1) for the work inside what the
   version ships, and `--release vX.Y.Z --tip` asks the same of what the trunk's tip would ship before the tag
   exists; `scripts/release.sh` asks that first and refuses while there is any (docs/releasing.md, step 1).

How it is judged:
- **Open** is a story with a story file and no live `Story:` commit (none, or only reverted ones). An id with no story
  file is no story: RISKY_NO_STORY already reports its commits. A commit naming a closed and an open story is the open
  one's work (RISKY_AFTER_CLOSE needs every story it names closed): the closed story's round or Decision does not
  clear it, in `check` or at the release gate (ESC-1079); before its close the closed story judges it too, as
  `check`'s BREAKER_* do (ESC-1006). A commit risky only by a closed story's closing rules is no
  open story's work (ESC-1084): at the gate only the closed stories whose closing rules make it risky judge it, and it
  is refused as BREAKER_STALE of the first that does not cover it, as `check` reads it (ESC-1091, ESC-1006).
- **Risky work** is what the commits change, never the front matter: a commit that changes a path of `risky.toml` (or
  an always-risky one), a merge by its own resolution, as `BREAKER_STALE` reads it. So a throwaway story file whose
  front matter says `risky = false` and touches nothing risky is no way out: its risky commits make it RISKY_OPEN,
  exactly as they make it risky (`ledger.py risky`) once it closes. Reverted commits do not count; a revert is itself
  a change, judged the same.
- **Cleared** when the story's last round, as its file records it, is clean (or a decider's Decision follows it) and
  its head, a commit here, reaches the commit: the round saw it. Closing the story with its rounds clears it the same
  way; from then on BREAKER_* and RISKY_AFTER_CLOSE judge it, unchanged. An upkeep story's Decision alone covers only
  what its first close reaches, so an upkeep story left open stays RISKY_OPEN until a decider closes it.
- Only after the rule's start, as every breaker code: no `risky.toml` on the trunk, nothing.

Known limitations (the coordinator's stopping rule, 2026-11-30: round 12 was the last; edges that appear only in
partial or blobless clones are recorded here, not fixed, since the CI's checks job reads a full clone and decides):
- In a partial clone where any revert message had to be taken on its word, RISKY_OPEN and the gate count no revert
  at all (ESC-453): a real revert of a close is then not counted either, so a story whose only close was reverted
  reads as closed. `check` and the summary say nothing for its risky work there, while the gate still refuses it,
  as BREAKER_MISSING (ESC-454). The full clone reports RISKY_OPEN.
- In a blobless clone that lacks the first risky.toml's blob, `check` and the gate exit 2 (as `check` did before);
  the summary reads on with `risky_open` null (ESC-449).
- The summary's cost grows with the open stories' risky commits (one `diff-tree --stdin` over them): a history where
  nearly every commit is such work costs what reading their paths costs (ESC-450).
- `check`'s closed-story codes keep their reading of `[ledger] since`, risky.toml's since on a side branch, reverts
  made where their target never was, and reverts taken on their word in a partial clone; RISKY_OPEN and the gate do
  not inherit them (ESC-441, ESC-442, ESC-451, ESC-453). The coordinator holds those for HARN-025.
- The gate's time grows with the square of the closed risky stories it ships: every close gets a full-history walk
  through round_cover (1000, 2000, 4000 stories: 1.2, 4.0, 17.0 s); `check` the same through breaker_diffs (ESC-1078).
- The ledger does not settle work begun before risky.toml arrived the same way in `check` and the gate (ESC-982,
  ESC-985): `check` judges such a commit by the closing rules (ESC-325) and counts a reverted No-story commit, while
  the gate judges only after the rule's start and drops reverted commits. Both sides refuse every commit made after
  the rule that no round covers; the difference is only for history from before the rule. HARN-025 owns `check`'s
  pre-rule reading.
- The gate stops a release only where it is asked: Keelokit's `scripts/release.sh`. A generated project's
  ship-release does not call it yet (a follow-up story on the coordinator's list).

Does NOT do: change how a closed story's rounds are judged. The gate requires every story judging a commit to cover
it, so no story's round clears another story's commit (ESC-1085, ESC-1006).

## User story
As the person who owns the project, I want risky work that reached the trunk under an open story to be visible and
judged, so that keeping a story open is no way around the breaker rule.

## Acceptance criteria
```gherkin
Scenario: [S1] Risky work under an open story is reported
  Given risky.toml on the trunk
  When commits with Part-of: <an open story> that change a risky path reach the trunk
  Then check warns RISKY_OPEN, naming the story, its oldest such commit and how many, and its exit stays 0
  And a branch's commits that are not on the trunk are not reported

Scenario: [S2] The summary, show and --json say it
  Given an open story with risky work on the trunk
  Then `ledger.py` lists it on a line of its own, `show <ID>` says it, and `--json` has it under risky_open

Scenario: [S3] A clean round clears it
  Given the same story
  When it closes with a clean round on a head that reaches the work, or records that round while still open
  Then there is no RISKY_OPEN and no BREAKER_* for it
  And a round whose head does not reach the work clears nothing

Scenario: [S4] A throwaway story file is judged by what its commits change
  Given a story file with risky = false and touches that are not risky
  When a Part-of: commit of it changes a risky path and reaches the trunk
  Then check warns RISKY_OPEN for it

Scenario: [S5] An upkeep story left open is reported
  Given an upkeep story whose work is on the trunk, a decider's Decision in its file and no Story: commit
  Then check warns RISKY_OPEN for it

Scenario: [S6] A pull request is told
  Given a pull request bringing a Part-of: commit of an open story that changes a risky path
  Then check --ci warns RISKY_OPEN for it, and fails on nothing it did not fail on before

Scenario: [S7] The release gate refuses a version that ships it
  Given risky work under an open story on the trunk
  Then `ledger.py --release vX.Y.Z` of a tag that holds it reports RISKY_OPEN as an error and exits 1
  And `--release vX.Y.Z --tip`, before the tag exists, does the same for the trunk's tip
  And a tag that does not hold it, or the work once its story closed with its rounds, exits 0

Scenario: [S8] scripts/release.sh asks the gate first
  Then the script runs `ledger.py --release v<version> --tip` before it changes any file, and stops when it fails
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| RISKY_OPEN on the trunk, in a pull request, in the summary, show and --json | integration (real git) | tests/test_breaker_stories.py |
| the release gate (`--release`, `--tip`) | integration (real git) | tests/test_breaker_stories.py |
| scripts/release.sh asks the gate first | unit (the script's text) | tests/test_breaker_stories.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-027` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
- Round 1 · head 815247a1ad7d5b0c3606f7f83b137264cc717052 · 3 findings: ESC-429, ESC-430, ESC-431 · fixed in d8b7741
  - ESC-429 (MEDIUM, two repros): a close with no round, or a deleted story file, cleared the release gate. ESC-430
    (LOW): a tag off the trunk was never judged. ESC-431 (LOW): a second file of the id recorded the clearing round.
    Not findings: a merge's own resolution, a reverted close, a throwaway file in a pull request, naming two stories,
    a round head on a pushed side branch reaching the work (a commit here, as the story says). Also fixed, LOW, in
    85be308's successor: `--release v1.1 --tip` ran while v1.1.0 was tagged. Pre-existing, noted: `--release` lists a
    story whose close was reverted.
- Round 2 · head f5e98d0a15ad45e23d2796b2625a49df04ce6450 · 2 findings: ESC-432, ESC-433 · fixed in 2641d51
  - ESC-432 (HIGH): closing the story with a round that judged nothing (a head that is no commit here, or findings
    with no Decision) cleared the gate. ESC-433 (LOW): a story-led error blocked an old tag shipping none of the
    story's risky commits. Not findings: closed plus open naming, two open stories, fake reverts, a close before the
    rule, a deleted or re-identified story file, duplicate and unreadable files, an open upkeep story with a
    Decision, nested tags, merge-parent reach, a cut history. Pre-existing: `check` gives only warnings for a closed
    story whose round is invalid or unresolved (HARN-021/022 levels, unchanged here).
- Round 3 · head 06e3c326fbaf7522bcd80ac54cd6d4aa55f62dca · 3 findings: ESC-434, ESC-435, ESC-436 · fixed in 18da0e9
  - ESC-434 (MEDIUM): a tag forked before the rule shipped unjudged risky work. ESC-435 (MEDIUM): a later revert or
    a narrower risky.toml on the trunk cleared an existing tag. ESC-436 (LOW): a BREAKER_STALE about a commit the
    tag does not ship blocked it. Not findings: throwaway and duplicate files, misnumbered rounds, a reverted close,
    closed plus open naming, a close before the rule or since, moving `[ledger] since`, annotated and orphan tags.
    Pre-existing, noted for the coordinator: narrowing risky.toml stops `check` judging earlier work under every code
    (`hits` reads the current rules); a closed story risky only by a merge's own resolution may escape
    BREAKER_MISSING (risky_reasons reads `hits`, not merge own-hits; not reproduced).
  - The cap (3) is reached with this round's findings fixed but no clean round after them: another round, or landing
    as it is, is the coordinator's call (2026-11-30).
- Round 4 · head 1d77d395006bb90d54fe8c6ca9a82702233ac0cc · 4 findings: ESC-437, ESC-438, ESC-439, ESC-440 · fixed in 605a3d7
  - Past the cap: round 4 run by the coordinator's call (2026-11-30).
  - ESC-437 (MEDIUM): moving `[ledger] since` cleared an old tag. ESC-438 (MEDIUM): a round no close reaches cleared
    an off-trunk tag. ESC-439 (LOW, over-blocking): a re-close with its round never cleared a RISKY_AFTER_CLOSE commit
    a tag ships. ESC-440 (LOW, over-blocking): a note under the rounds refused a judged tag. The fix replaces the
    gate's reading of `check`'s verdicts with a commit-by-commit judgement (release_gate). Not findings: open-story
    rounds with findings or short heads, duplicate files, an open upkeep story's Decision, misnumbered rounds,
    reverted closes, closed plus open naming, annotated, nested, orphan and rc tags, rule narrowing and widening in
    the tag view, release.sh's order.
- Round 5 · head 446809d20d2c88bdf194e801b54417fb0eaa1bd1 · 3 findings: ESC-441, ESC-442, ESC-443 · fixed in 04ddb35
  - Past the cap: round 5 run by the coordinator's call (2026-11-30).
  - ESC-441 (HIGH): a since equal to its own commit's sha exempted itself and earlier work. ESC-442 (MEDIUM): a
    revert made where its target never was counted. ESC-443 (LOW): disjoint deciders let anyone decide in the gate.
    The first two hold in `check` too (since_range, real_reverts): pre-existing there, fixed here only for RISKY_OPEN
    and the gate, noted for the coordinator. Not findings: a moved story file, re-closes, real, fake and nested
    reverts, a revert the tag does not ship, a deleted story file falling back to the tag's record, annotated tags.
    Pre-existing: `release_only` exempts a `No-story: release` commit of any `*/package.json` even when risky.toml
    lists it.
- Round 6 · head 758e58c24ee5ad8de995007aeac1fc23a18a6365 · 2 findings: ESC-444, ESC-445 · fixed in ad81714
  - Past the cap: round 6 run by the coordinator's call (2026-11-30).
  - ESC-444 (HIGH): a hotfix tag's commit outside an upkeep footprint kept a Decision-alone close, since the gate
    asked upkeep_kinds over the trunk only. ESC-445 (MEDIUM): an uncommitted `[ledger] since` exempted everything in
    `--tip` and RISKY_OPEN. Not findings: odd tags (blob, tree, nested, case, rc, huge numbers, orphan, directories
    for state.toml and risky.toml), broken risky.toml in every way tried, a partial clone, committed since moves,
    merges changing state.toml, rounds recorded on the tag only. Noted: `[ledger] trunk` and the stories glob still
    come from the work tree, as everywhere in the ledger.
- Round 7 · head 64b356412b2062f481fd36201a1d99be00a582bf · 3 findings: ESC-446, ESC-447, ESC-448 · fixed in 8227349
  - Past the cap: round 7 run by the coordinator's call (2026-11-30).
  - ESC-446 (HIGH, a regression of round 6): blobless clones exited 2. ESC-447 (MEDIUM): a first risky.toml since on
    a side branch exempted its later-merged work (pre-existing in breaker_start; fixed for RISKY_OPEN and the gate).
    ESC-448 (LOW): `--tip` and the tag read different graphs. Not findings: odd tags, a realistic history (sync
    merges, decided then clean rounds, GitHub merges, an upgrade closed by a Decision, a release commit, a later
    note), reverts of merges, `-s ours` sync merges, revert of revert.
- Round 8 · head c4ee1cdfa91048d6cdb5aa678a991a03631e4592 · 2 findings: ESC-449, ESC-450 · fixed in 8223128
  - Past the cap: round 8 run by the coordinator's call (2026-11-30).
  - No logic hole in RISKY_OPEN or the gate. ESC-449 (MEDIUM): blobless clones with an edited risky.toml exited 2 on
    the summary. ESC-450 (MEDIUM): the summary's cost (a whole-history walk per revert, a whole-history path scan).
    Accepted residual: a history where nearly every commit is an open story's risky work (the breaker's synthetic,
    10 300 of 10 303) costs what reading those commits' paths costs (about 5 s on 10k, a plain `git log` alike); the
    summary then lists hundreds of such stories. Not findings: closes before the rule, reopenings, hotfix closes
    merged back, merges naming open stories (blobless too), odd tags, a shallow clone, the speed with no reverts.
- Round 9 · head b7a478f96d915b9bceb98d7d6224dfc5f91205ab · 1 finding: ESC-451 · fixed in 91052af
  - Past the cap: round 9 run by the coordinator's call (2026-11-30).
  - ESC-451 (HIGH): a `[ledger] since` on a side branch, set before the rule, exempted that branch's work merged
    after it. Not findings: `touching` against `git log -- <pathspec>` (glob magic, root commits, merges with -m,
    gitlinks, mode-only changes, odd names), topo_index and the bounded revert walk on merges, several roots, cut
    histories, merges changing state.toml, unattributed commits a trailered merge brings.
- Round 10 · head 3de03770ee111aa67451e3ee1d93085c0c47c59c · 1 finding: ESC-452 · fixed in 65f4470
  - Past the cap: round 10 run by the coordinator's call (2026-11-30).
  - ESC-452 (MEDIUM, over-blocking): ESC-447's fix (round 7) ignored the first risky.toml's documented `since`;
    undone, with the reason: it can only exempt work made before the rule. Not findings: widening risky.toml later,
    risky work after a close in the same merge, a story file moved out of the glob, ship-release's flow (a local tag
    ahead of the trunk, a release commit), the open and closed sets, revert ordering, `touching`, trailer parsing, the
    `show` card's line cap, null risky_open in shallow and snapshot reads. Noted for the coordinator: ship-release
    runs `--release` and pushes on the next line, so generated projects get no gate yet (the follow-up story).
- Round 11 · head 65fed8d47389363c8e1aab7e08cb8bddb4a6b624 · 1 finding: ESC-453 · fixed in 2a603d2
  - Past the cap: round 11 run by the coordinator's call (2026-11-30).
  - ESC-453 (MEDIUM): in a partial clone a revert naming no commit made every revert message count on its word.
    Pre-existing in real_reverts (ESC-374); fixed here for RISKY_OPEN and the gate. Not findings: odd tags,
    uncommitted rounds or story files, a pull request moving since, `touching` against `git log`, deciders across a
    tag and the trunk, risky.toml added on a branch and merged, closed-story judgement unchanged, no crash.
- Round 12 · head db0e02379af6bb5b93bb07434402bba710600f6c · 1 finding: ESC-454 · recorded as a known limitation (Context), not fixed
  - Past the cap: round 12 run by the coordinator's call (2026-11-30), the last by the coordinator's stopping rule.
  - ESC-454 (LOW, partial clones only): a story whose only close was reverted reads as closed to RISKY_OPEN when
    the clone took any revert on its word; the gate still refuses its work. Not findings: `touching` against
    `git log`, the bounded revert walk, revert chains and reverts of merges, commits naming two stories, ids with no
    or several files, trailer case, odd tags, `--tip` spellings, the strict and committed since, the pull request's
    merged view, no crash; the summary 0.28 s before and 0.33 s now on this repo, `check` unchanged.
- Round 13 · head f681b9068dccbfd5dd2a1d68908057a4753a785d · 2 findings: ESC-1078, ESC-1079 · ESC-1079 fixed in 432bf4f (tests), 36e1657; ESC-1078 recorded as a known limitation (Context), by Leo's call (2026-12-05: fix ESC-1079 fail-safe, one more round)
  - Past the cap: round 13 run by Leo's call (2026-12-05: one more round on each release blocker).
  - ESC-1078 (LOW, time): the release gate grows with the square of the closed risky stories it ships (1000, 2000,
    4000 stories: 1.2, 4.0, 17.0 s); `check` the same through breaker_diffs (that part predates this story).
  - ESC-1079 (LOW): a commit naming a closed story whose round covers it and an open one is RISKY_OPEN for `check`,
    the summary and `show`, while the release gate passes it.
  - Held: two open stories on one commit, deciders added later, a reverted close, 345 fuzzed histories with no crash
    and no other disagreement.
- Round 14 · head 69f04ee9ff50a882445e45ba8baf10cba1bffffb · 2 findings: ESC-1084, ESC-1085 · ESC-1084 fixed in 4009bea (tests), a28536e; ESC-1085 recorded under Does NOT do
  - ESC-1084 (LOW, a regression from 36e1657, a false error): a commit naming a closed and an open story that is risky
    only by a risky.toml widened later under the closed story is refused by the gate as RISKY_OPEN of the open story,
    while `check`, the summary and `show` (the rules in force when it landed) call it not risky. Fixed: the open
    stories judge a commit alone only where it is risky by the rules in force, as `check` reads it.
  - ESC-1085 (LOW, older than 36e1657): closing the open story with no round lifts the gate's refusal, since a commit
    naming only closed stories is cleared by any named story's cover; `check` fails it BREAKER_MISSING in CI.
  - Held: the ESC-1079 scenario with a round and a Decision, commits naming only the closed story, the open story
    closed with its own round, identical copies, release.sh runs the gate first, 220 fuzzed histories with no crash.
- Round 15 · head a25709052edcb9fd95cc18e5359ca5d46334a3e9 · 1 finding: ESC-1091 · fixed in ad073ac (tests), 910f4f6, by Leo's call (2026-12-05: fix, one last round; a Decision if it is not clean)
  - ESC-1091 (LOW, older than 36e1657): a commit risky only by a closed story's closing rules (risky.toml widened
    before that close) that also names an open story is refused at the gate as RISKY_OPEN of whichever id the message
    names first, where `check` says BREAKER_STALE of the closed story; and a round on the open story then clears it at
    the gate while `check` still refuses it in CI.
  - Held: identical copies; 208 fuzzed histories comparing `check`, the summary, `show --json` and the gate (no crash,
    no exit 2, only the settled two-open-stories case differs); 66 comparing a tag at the tip with `--tip`; ESC-1079
    and ESC-1084.
- Round 16 · head 242227f637b9fff22fd5b68966ebe9a1400c0f3d · 1 finding: ESC-1006 · fixed fail-safe in 210299a (tests), 725235b, by Leo's call (2026-12-05: every judging story's cover, another round)
  - ESC-1006 (LOW, older than 36e1657): the gate clears a commit when any judging story's round covers it, so a closed
    story whose own round misses the commit, or that closed with no round, passes the gate on another named story's
    round (an open one's, or in the ESC-1091 branch another closed one's); `check` refuses it in CI as BREAKER_STALE or
    BREAKER_MISSING. ESC-1085's note covers only commits naming closed stories alone that are risky by the rules in force.
  - Held: ESC-1079, ESC-1084, ESC-1091 as fixed; identical copies; 320 fuzzed histories with no crash or exit 2, the
    summary equal to `check`'s RISKY_OPEN, a tag at the tip equal to `--tip`; the other differences settled or older.
- Round 17 · head 2b6603d192b833cf1f0df39ad0c2764dd34c1572 · 1 finding: ESC-1014 · fixed in d023446 (tests), ec7075a, by Leo's call (2026-12-05: the gate takes check's codes, another round)
  - ESC-1014 (LOW, a label; the verdict agrees): the gate refuses some commits under another code than `check` gives
    for them: a parallel delivery no close reaches reads RISKY_AFTER_CLOSE at the gate where `check` says
    BREAKER_STALE (ESC-379) and RISKY_OPEN; a risky change inside a re-close reads BREAKER_STALE where `check` says
    RISKY_AFTER_CLOSE; an invalid round head followed by a Decision reads BREAKER_UNRESOLVED where `check` says
    BREAKER_STALE.
  - Held: no verdict disagreement between `check` and the gate over about 1,300 fuzzed histories (no false pass, no
    over-block), the summary equal to `check`'s RISKY_OPEN, a tag at the tip equal to `--tip`, no crash or exit 2,
    the ESC-1079, ESC-1084, ESC-1091 and ESC-1006 shapes, own-resolution merges on a risky path.
- Round 18 · head 8c13bb973d2e73e772d1f23d3ef885f0b15e8be2 · 4 findings: ESC-982, ESC-983, ESC-984, ESC-985 · ESC-983 and ESC-984 fixed in 7079d4a (tests), 1441f24; ESC-982 and ESC-985 recorded as known limitations; then Leo's Decision (2026-12-05, only LOW)
  - ESC-982 (LOW, a verdict, only for work begun before the rule): a story in flight when risky.toml arrives, closed
    with a clean round on its branch's commit only; its trunk commit made before the rule is BREAKER_STALE in `check`
    (ESC-325 judges pre-rule commits by the closing rules) while the gate passes it (only after the rule's start).
  - ESC-983 (LOW, a label; both refuse): a close made before the rule, with parallel work merged after it, reads
    BREAKER_MISSING (or BREAKER_STALE with a stale round) at the gate where `check` says RISKY_AFTER_CLOSE.
  - ESC-984 (LOW, a label; both refuse): an open story with two files reads BREAKER_BAD_ENTRY at the gate where
    `check` and the summary say RISKY_OPEN (judged_by tests the copies before whether the story is live).
  - ESC-985 (LOW, older than this story): a reverted No-story commit still counts in `check`'s RISKY_NO_STORY while
    the gate, following "reverted commits do not count", passes it.
  - Held: the summary equal to `check`'s RISKY_OPEN in every history, a tag at the tip equal to `--tip`, no false
    pass or over-block with the rule present from the start, every other gate key one `check` gives, the ESC-1079,
    ESC-1084, ESC-1091, ESC-1006 and ESC-1014 shapes, upkeep stories, identical copies, no crash or exit 2.
- Decision · Leo · 2026-12-05 · HARN-027 lands as round 18's fixes left it: ESC-983 and ESC-984 fixed with tests in 7079d4a and 1441f24; ESC-982 and ESC-985 stay known limitations (history from before risky.toml), as does a commit naming both a story closed before the rule and an open story whose round covers it, which the gate refuses (fail-safe) where check passes; no further round (written by Claude under Leo's explicit delegation in chat, 2026-12-05)

