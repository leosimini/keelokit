+++
id = "LEDGER-014"
epic = "LEDGER"
title = "The ledger sees the swarm's deliveries"
wave = 19
depends_on = ["LEDGER-013"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "tests/test_ledger.py", "tests/test_ledger_swarm.py", "docs/design.md", "docs/ledger.md", "docs/escapes.md", "scripts/unit_shard.py", "CHANGELOG.md"]
dimensions = ["logic", "dx"]
invariants = []
origin = "docs/ledger.md — Harbor and Swarm; Swarm's plan docs/ledger-refs.md (SWM-2)"
+++
## Context
A swarm helper delivers a branch `swarm/<task-id>` in the code repo; after SWM-2 its commits carry
`Part-of: <ID>` and `Swarm-Task: <id>` (written by the helper's prompt or by the runner). The ledger never
reads the swarm repo (another repo, other credentials, more network in every hook); it reads those
branches and trailers in the code repo:

- an unintegrated `swarm/*` branch with `Part-of: <ID>` → the story is `in-progress`, and `--json`'s
  `swarm` list has the task id, the branch and the head;
- once integrated (by a merge, which attributes it if the helper's trailers were missing), `show` lists
  each task with its `Swarm-Task:` id and its author;
- a `swarm/*` branch without those trailers is not counted.

Blocked by SWM-2 (Swarm).

Does NOT do: read the swarm repo; know who lent the capacity beyond the commit's author.

## User story
As a session that integrates work the swarm did, I want the ledger to show which pieces of a story came
from the swarm and who made them, so that nobody asks or redoes them.

## Acceptance criteria
```gherkin
Scenario: [S1] A delivery not yet integrated
  Given origin swarm/t-20261201-ab12 with a commit `Part-of: AUTH-008` and `Swarm-Task: t-20261201-ab12`
  Then AUTH-008 is in-progress and show lists that delivery under in progress

Scenario: [S2] An integrated delivery
  Given that branch merged into the trunk
  Then show lists task t-20261201-ab12 with its author among AUTH-008's commits

Scenario: [S3] A swarm branch without trailers
  Then it is not counted for any story

Scenario: [S4] Swarm data is data
  Given swarm branches and commits with hostile content (huge or invalid-UTF-8 messages, control characters,
    odd task ids, wrong trailers, a malformed snapshot list)
  Then no command crashes, and check's differences and exit code are those without them

Scenario: [S5] A delivery never attributes on its own
  Given a trunk commit with `Swarm-Task:` and no story trailer, brought by no merge with one
  Then it is UNATTRIBUTED, and check --rules-ref <rev> gives the same differences with or without swarm data

Scenario: [S6] The phase gate: a convoy carrying swarm deliveries lands
  Given a Harbor logbook, swarm branches and trunk commits where convoy 12 sailed two swarm deliveries of AUTH-008
  Then show AUTH-008 (text and --json) says each piece's story, who made it and which convoy sailed it
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| swarm branches, the swarm list in --json, show, hostile data, the gate | unit, local remote | tests/test_ledger_swarm.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, a CHANGELOG line, `Story:
LEDGER-014` trailer, addendum if the result differs. With HRB-1..3 and SWM-1..3 done, the gate of phase 3
(docs/ledger.md, "Plan") opens Keelokit 0.17.0 and Harbor 0.6.0.

## Addendum — 2026-11-25
Built against the schema this story describes (swarm/<task> branches, `Part-of:` and `Swarm-Task:` trailers): the
session could not read leosimini/enjambre-dev. What differs from the story as written:
- Scenarios S4 (hostile Swarm data), S5 (a delivery never attributes on its own; `--rules-ref` unchanged) and S6 (the
  phase gate: show says each piece's story, author and convoy) were added; tests in tests/test_ledger_swarm.py.
- A delivery's `Swarm-Task:` must be its branch's task (`swarm/<task>`), with exactly one task id per commit on that
  branch; merges are no deliveries. A trunk commit that belongs to a story lands every task it names, and each is
  listed once under its own story (round 7): its branch's while the branch is on origin and that story has a file,
  else the stories named in the task's paragraph of the landing message, else the commit's (round 8). Each entry also names the Harbor convoy that carries it (open, sealed on the branch's head) or sailed
  it, and a delivery a revert undid is `reverted`.
- `Part-of:` alone on a `swarm/*` branch still makes the story in-progress (LEDGER-003's rule for any branch); it is
  only not listed as a swarm delivery.
- `--json` gained `swarm: {error}`; `show --json`'s commits gained `author`, `swarm_task` and `swarm_tasks` (additive,
  schema 1). The swarm list holds at most 10000 entries in all (SWARM_ENTRIES); past it `swarm.error` says it was cut.

## Breaker rounds
- Round 1 · head afd3ebbd4c6d95c0beb9043cbaa8cf7bfc31477d · 2 findings: ESC-346, ESC-347 · fixed in a325316 (tests), c0954f1
- Round 2 · head 3af523dd551070b0057eaf68f2c682a3cef39e6d · 1 finding: ESC-348 · fixed in 71a665c (tests), 6da5df2
- Round 3 · head a33642209292a30446aadb229b654c8d078be4c2 · 1 finding: ESC-349 · fixed in 60febc5 (tests), 5f4f295
  The cap (3) is reached with round 3's finding fixed but not re-attacked: a person's Decision is needed (another round,
  or land as it is).
- Round 4 · head f681b9068dccbfd5dd2a1d68908057a4753a785d · 1 finding: ESC-1074 · fixed in ee1ce3c (tests), 7324c1e · past the cap, run by Leo's call (2026-12-05: fix, one more round)
  - ESC-1074 (MEDIUM): a delivery that lands by squash or cherry-pick while its `swarm/<task>` branch stays on origin
    is listed twice in the full-history path, `in-progress` and `on-trunk`; the shallow path drops the in-progress
    entry by ESC-359's rule. Fixed: the full path drops a branch's in-progress entry when a trunk commit that belongs
    to a story carries the same task (a bare `Swarm-Task:` still attributes nothing, S5). The shallow path keeps its
    wider ESC-359 drop (by story, and loose task commits): it drops what it cannot vouch for.
  - Held: ESC-349's fix under re-attack (side-branch reverts, reverts of merges and of reverts, rewound trunks,
    shallow cuts), linear time to 8k deliveries, the documented SWARM_MERGES cap, stacked branches.
- Round 5 · head 03749705efda2430bdce7c917af5a8b60f720ecd · 1 finding: ESC-1087 · fixed in d150321 (tests), d9f1aa8 · the same symptom as ESC-1074 (Leo's call of 2026-12-05 for it)
  - ESC-1087 (MEDIUM, a gap in 7324c1e): one squash commit naming two tasks (two `Swarm-Task:` trailers, or GitHub's
    squash body where each squashed message is a `* ...` paragraph and git reads only the last one's trailers) lands
    both, yet both branches stay `in-progress` in the full path: `landed` took tasks only from single-task pieces.
    Fixed: a trunk commit that belongs to a story lands every valid task its message names on a `Swarm-Task:` line; it
    is still no delivery of its own (no on-trunk entry from a multi-task commit).
  - Held: ESC-1074's single-task squash and pick, work added after the landing, hostile trailers (U+2028, CR,
    control and bidi characters), linear time to 4000 squashed branches, the SWARM_MERGES cap.
- Round 6 · head 6331d3f241a005388fa506fd0146e9b64c7f8dca · 3 findings: ESC-1088, ESC-1089, ESC-1090 · fixed as one class in 30ca9c7 (tests), e398301, by Leo's call (2026-12-05: fix all three, one last round; a Decision if it is not clean)
  - ESC-1088 (MEDIUM, a gap in d9f1aa8): git's own SQUASH_MSG indents every squashed message by four spaces, so its
    `Swarm-Task:` lines are not read and the landed delivery stays `in-progress` (the shallow path drops it by story).
  - ESC-1089 (LOW to MEDIUM): a GitHub squash carrying deliveries of two stories; the shallow path reads only the
    trailer block, so it keeps the first story's delivery in progress where the full path drops it.
  - ESC-1090 (LOW): after a squash of two tasks is reverted, the task outside the trailer block disappears from the
    list (neither in progress nor reverted).
  - Held: a one-task GitHub squash, ESC-1087's trailer-block squash, `cherry-pick -x`, a second task left on its branch,
    prose mentions, `show` and `--json` agree, identical copies.
- Round 7 · head 7d727e8fe6e3cb0fd7db2fd68ce3f9689a556328 · 3 findings: ESC-1003, ESC-1004, ESC-1005 · fixed in 640f97a (tests), 2a89433, by Leo's call (2026-12-05: fix all three, another round)
  - ESC-1003 (MEDIUM, from e398301's ESC-1090 part): a reverted multi-task landing lists every task under the squash
    commit's own stories, not under each branch's story (AUTH-002 lists AUTH-001's task as reverted).
  - ESC-1004 (LOW): a multi-task landing shows differently by format (a GitHub squash puts the trailer block's task
    on-trunk and the other nowhere; a trailer-block squash lists neither), and a revert lists more than the landing did.
  - ESC-1005 (MEDIUM): a landing that belongs to its story only through a ledger-corrections backfill row (GitHub's
    squash with a `Co-authored-by` paragraph last) never lands its tasks: the delivery stays in progress.
  - Held: hostile messages through the indented-line parser, linear time to 80k tasks on one commit, ESC-1088 and
    ESC-1089, a reverted delivery never back in progress, both paths dropping what the snapshot cannot vouch for.
- Round 8 · head 1ec02fd45179c9a104fd09dad119b4f456dbede1 · 4 findings: ESC-1008, ESC-1009, ESC-1010, ESC-1011 · fixed in 7e0c81a (tests), 777ef89, by Leo's call (2026-12-05: fix all four, another round)
  - ESC-1008 (MEDIUM): a landed task's story is taken from its branch while the branch is on origin, else from the
    landing commit's stories; once the branches are deleted (the normal state after a landing) a squash carrying two
    stories' deliveries lists both tasks under the trailer block's story, or under both. A branch naming an id with no
    story file lists the landing under no story until the branch is deleted.
  - ESC-1009 (LOW): the branch side reads `Swarm-Task:` as git does (any case, any spacing), the landing-line reader
    only `Swarm-Task: ` exactly, so a delivery written `swarm-task:` stays in progress after a GitHub squash.
  - ESC-1010 (LOW): a corrections row on a trailer-less merge attributes the piece for `check` but not for the swarm
    list (attributing_merges ignores rows).
  - ESC-1011 (LOW): one commit naming 100 stories and 4000 tasks prints 400k entries (88 MB, 7 s); output grows as
    stories times tasks. Also: show's per-commit `swarm:` names one task for a commit landing two.
  - Held: linear to 8000 attributing merges, ESC-1003 and ESC-1004 while branches exist, ESC-1005 on the landing commit,
    the shallow path dropping a superset, no crash or exit 2, check unchanged by swarm data.
- Round 9 · head 19a499b4dd7e946eeceedfaa87e507f7d6428f12 · 3 findings: ESC-1015, ESC-1016, ESC-1017 · fixed in 0b13e99 (tests), cc3e241; Leo's Decision (2026-12-05)
  - ESC-1015 (LOW, a gap in 777ef89): git also reads `Swarm-Task : t1` (a space before the colon) and a value folded
    onto the next line as trailers; the landing-line reader does not, so such a delivery stays in progress after a
    GitHub squash, or is listed nowhere once its branch is deleted (`Part-of :` likewise moves a task's story).
  - ESC-1016 (LOW): when SWARM_ENTRIES cuts the list, `show` and the shallow path's `--json` say nothing of the cut.
  - ESC-1017 (LOW, older than this story): a snapshot holding 20000 nested `[` makes a shallow clone exit 2
    (RecursionError, which parse_snapshot does not catch).
  - Held: ESC-1008's placement by paragraph after the branches go (GitHub squash, CRLF bodies), a reverted two-story
    squash, `check` unchanged by swarm data, the cap's error in the full `--json` and its speed, identical copies.
- Decision · Leo · 2026-12-05 · LEDGER-014 lands as round 9's fixes left it: ESC-1015 to ESC-1017 were LOW and are fixed with tests in 0b13e99 and cc3e241; no further round (written by Claude under Leo's explicit delegation in chat, 2026-12-05)

