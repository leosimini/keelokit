+++
id = "PLAN-004"
epic = "PLAN"
title = "An agent that didn't write it audits the context, the PRD and the backlog before each approval"
wave = 43
depends_on = ["PLAN-001", "PLAN-002", "PLAN-003"]
touches = ["agents/backlog-auditor.md", "agents/context-auditor.md", "skills/plan-backlog/SKILL.md", "skills/plan-intake/SKILL.md", "skills/project-new/SKILL.md", "skills/project-adopt/SKILL.md", "docs/design.md", "README.md", "README.es.md", "tests/test_planning_audits.py", "tests/", "CHANGELOG.md", "docs/escapes.md", "backlog/stories/PLAN-004-independent-audit-at-every-planning-gate.md"]
dimensions = ["dx", "docs"]
invariants = []
risky = true
+++
## Context
Building has separate roles (the builder never grades its own work); planning doesn't. `plan-intake` offers the
`context-auditor` "for a deep review", optional, and nobody reviews the backlog: the agent that wrote the epics,
stories and waves validates them with the doctor and asks the person to approve them. In automatic mode the
backlog gate approves itself. The doctor checks shape (ids, sections, coverage by id, wave clashes); it can't tell
that a story citing SC-003 doesn't deliver it, that a story depends on something a later story creates, that a
story declared no `data` but adds a table, or that the first wave skips the core journey.

This story adds a `backlog-auditor` agent and makes both auditors part of the gates: the context and the PRD are
audited before gates 1 and 2, the backlog before gate 5, and automatic mode approves only on a clean verdict.

Does NOT do:
- Add a doctor check: the auditors' verdict is judgement (a `review:` enforcer would be weaker than the doctor's own
  checks, which PLAN-001..003 add).
- Audit stories while they are built (the reviewer and breaker do that).

## User story
As a founder approving my plan, I want an agent that didn't write it to have attacked the context, the PRD and the
backlog first, so that what I approve has been read cold and what it found is in front of me.

## Acceptance criteria
```gherkin
Scenario: [S1] The backlog auditor exists and reads cold
  Then agents/backlog-auditor.md exists with read-only tools (Read, Grep, Glob, Bash) and says it did not write the
       backlog and owes it no charity
  And it runs the doctor first as the floor, then checks: each in-scope line, journey and metric is really delivered
      by the stories that serve it; vertical slices observable alone; one session each; a Does NOT do list; the
      uncomfortable cases of each declared dimension; dimensions the touches imply; hidden dependencies; touches that
      miss a path the story must change; invariants and quality targets on the stories that can break them; the wave
      order (foundations, then the core journeys, must before should before could, unknowns early); gaps referenced
  And its output starts with VERDICT: READY | READY WITH FIXES | NOT READY and lists findings with the story id

Scenario: [S2] The context auditor reads the PRD's ids too
  Then agents/context-auditor.md checks that every SC line traces to the context, every metric is measurable and has
       a way to be measured, the journeys cover every user of product.md, and every quality target is measurable
       with its check
  And it simulates the planner as a fourth reader

Scenario: [S3] The audits are part of the gates
  Then plan-intake runs the context auditor before handing back (not optional), plan-backlog runs the backlog auditor
       before asking for approval, fixes what it finds and runs it again at most once, and shows the verdict
  And project-new shows each verdict at gates 1, 2 and 5, and project-adopt at its backlog gate

Scenario: [S4] Automatic mode approves only on a clean verdict
  Then project-new's automatic mode approves the context only on READY, or READY WITH GAPS with no blocking gap,
       and the backlog only on READY; any other verdict stops for the person
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the backlog auditor's file | unit | tests/test_planning_audits.py |
| the context auditor's PRD checks | unit | tests/test_planning_audits.py |
| the skills run the audits | unit | tests/test_planning_audits.py |
| automatic mode's rule | unit | tests/test_planning_audits.py |

## Definition of done
`scripts/verify.sh` green (manifests valid with the new agent), every scenario covered by a test titled with its id,
`## Unreleased` has the user-facing line, cold breaker rounds recorded below, `Story: PLAN-004` trailer on the
completing commit.

## Breaker rounds
- Round 1 · head f92fffb91deeee32d979080498dded4962934824 · 7 findings: ESC-760, ESC-761, ESC-762, ESC-763, ESC-764, ESC-765 · fixed in 970541d (tests), 4473674
  - MEDIUM: a bare READY approved the context automatically while a blocking gap was open, and the context auditor never defined its verdicts (ESC-760); the context verdict was given before the author's fixes and never refreshed (ESC-761). LOW: a user with only Later lines could never come back clean (ESC-762); the backlog auditor's limits contradicted each other and STORY-1 (ESC-763); implied dimensions were read from touches only (ESC-764); core journeys, overlapping verdicts and "backlog errors" were undefined (ESC-765). The release notes' agent list (outside this story's touches) is left for the release. The reviewer's findings (NOT READY with no next action, ledger --json, shape checks restated, lenses, missing tests) fixed in the same commits.
  - Held: plugin validate --strict, the planted defects caught by checks 3, 9, 10 and 12, automatic mode stops on any backlog verdict but READY, no loop past the one rerun, project-adopt never approves its adopt gate automatically, the docs agree on the gates.
- Round 2 · head a6fc3eb4fe76ef87110dd94e5b102b188f70fb66 · 6 findings: ESC-766, ESC-767, ESC-768, ESC-769, ESC-770 · fixed in a9b37f5 (tests), e1bc4fd
  - MEDIUM: the auditor judged and plan-backlog edited stories already in progress (ESC-766; it judges only defined and ready stories, others get a note); after a change the person asked for, or on a resume, no fresh verdict was allowed (ESC-767; the run count is per round, and a round starts at the draft, a requested change and a resume). LOW: a user with only Out lines or none could never come back clean (ESC-768); project-adopt's intake gate took a bare yes (ESC-769); automatic mode approved the backlog with a blocking gap open (ESC-770). The sixth (STORY-1 not in the base) is the dependency on PLAN-003, declared in 58e022a.
  - Held: ledger --json, the doctor and plugin validate run; the accepted-findings comment in state.toml survives every reader; each planted defect maps to a check; no auditor runs more than twice in a round.
- Round 3 · head 26b1c423bf5ff5c8f85345fb03a859ec667abad3 · 1 finding: ESC-771 · fixed in 5381918 (tests), a46e5d4
  - HIGH: the ledger lists only stories on the trunk, so the drafts plan-backlog had just written were invisible and the auditor, read literally, judged no story and answered READY (ESC-771). It now judges every story file on disk except those the ledger lists past `ready`.
  - Held: every command and file the text names exists and runs, automatic mode's rules agree across the skills, design.md and the CHANGELOG, at most two runs per round, every gate has a next action, the planted defects map to checks.
- Round 4 · head 9afe7f3d2d6a52da66497e1f0900019d4060cf12 · 6 findings: ESC-772, ESC-773, ESC-774, ESC-775, ESC-776, ESC-777 · fixed in 2f966ea (tests), 9bb7ea9
  - MEDIUM: a must line that only a started story cites could become a note and miss the verdict (ESC-772); a story adding the first table or screen passed without `data` or `ui` when the profile lacked the lens (ESC-773); in a shallow clone the auditor asked for fixes to stories the planner may not edit (ESC-774; it completes the ledger's history first). LOW: wave clashes and other unruled doctor errors weren't backlog errors (ESC-775); a stop in automatic mode wasn't recorded, so a resume could approve itself (ESC-776); feature mode approved an unapproved PRD without the context auditor (ESC-777).
  - Held: drafts and pushed branches read as the auditor says, the commands exist and run, automatic mode's rules agree everywhere, two runs per round, no bare yes over open findings, plugin validate passes.
- Round 5 · head 875d3ad0f34883c038e728c0828784f572a83873 · 5 findings: ESC-778, ESC-779, ESC-780, ESC-781, ESC-782 · fixed in 00c579c (tests), ae7c8ee, 11eea29
  - MEDIUM: a doctor error on a story past `ready` (a feature amendment moving the line it serves to Later) was a note, so the verdict could be READY with the doctor red (ESC-778; it is NOT READY now, and the story is never edited); project-adopt's automatic mode didn't record a stop, so a resume could approve itself (ESC-779); feature mode could take a bare yes over NOT READY (ESC-780). LOW: in a single-branch clone a story built on a pushed branch read `defined` (ESC-781; the auditor fetches every origin branch first); the "introduces a lens" rule read as a closed list (ESC-782).
  - Held: drafts judged from disk, at most two runs per round, automatic mode's rules agree across the skills, design.md and the CHANGELOG, every command the text names runs, plugin validate passes.
- Round 6 · head 11125ccf053a741591dba7b7b80b5006547be92d · 4 findings: ESC-783, ESC-784, ESC-785, ESC-786 · fixed in a5eb2cb (tests), efa13be
  - MEDIUM: plan-backlog's drop rule still covered a started story, so deleting it hid its PRD-1 error (ESC-783; a story past `ready` is never dropped); the auditor never compared a started story's file with its committed copy, so an edit or a deletion on disk passed (ESC-784; `git diff --quiet` against the trunk or its branch, NOT READY on a change or a missing file); plan-backlog run alone in automatic mode didn't record its stop (ESC-785). LOW: with no `origin` the fetch failed and the auditor had no next step (ESC-786; it skips the fetch, reads local branches and says so).
  - Held: the depth-1 clone reads right after history and fetch, the guard lets the auditor's commands through, `unknown` stories keep their warnings, gate wording and verdicts agree across the agents, skills, design.md and READMEs, no third auditor run, plugin validate passes.
- Round 7 · head ed0c05f81cf56f4126fb6ca741ad2d2052bdb6a4 · 3 findings: ESC-787, ESC-788, ESC-789 · fixed in e92f7bf, 996ca4a (tests), 17171d9
  - MEDIUM: comparing a started story with its branch flagged the Breaker rounds lines build-story writes there, and its refs read differently from clone to clone (ESC-787). plan-backlog now passes the round's base (`git rev-parse HEAD`), and the auditor compares the file on disk with that base, never with the branch. LOW: a failed fetch with an `origin` had no next step (ESC-788; the read is marked partial and automatic mode stops); nothing said when a recorded stop ends (ESC-789; the person's approval removes it, and automatic mode waits while one is open).
  - Held: every named command runs on a sample with an origin, a pushed in-progress branch and a draft; a depth-1 clone with an unreachable origin reads `unknown` and PRD-1 stays a warning; automatic-mode rules agree everywhere; no third auditor run; adopt's gate is never approved automatically; plugin validate passes.
- Round 8 · head daff6956555a9520b3180c428db7213db749e4cd · 3 findings: ESC-790, ESC-791, ESC-792 · fixed in 9567541 (tests), d804ce7, 13dd43f
  - HIGH: a `history --ensure` stopped at its time cap was not a partial read, and the all-branches fetch after it could make `ledger.py --json` claim a complete history with a done story reading `ready` (ESC-790). The auditor now treats any result but "completed" as partial and trusts only `ledger.py history` after the fetch. The ledger's own false "complete" is a known limit outside this story. MEDIUM: feature mode committed the amendment and its stories before the order was approved, so `ledger.py next` could pick them while a stop was open (ESC-791). LOW: a checkout behind origin read as deleted started work (ESC-792). plan-backlog now fast-forwards before recording the base, and a file not in the base means "pull first", never a deletion.
  - Held: every named command runs; an unreachable origin is partial and stops automatic mode; no origin reads local branches; breaker lines on a pushed branch aren't flagged; no third auditor run; automatic-mode rules agree everywhere; adopt's gate never approves itself; no bare yes over open findings; plugin validate passes.
- Round 9 · head 67a1f408de1e8155a30c5b09b07e4fe021e17b2c · 4 findings: ESC-793, ESC-794, ESC-795, ESC-796 · fixed in 4979018 (tests), a480f83
  - MEDIUM: project-new and plan-backlog stopped automatic mode only on a failed fetch, while the auditor treated any partial read as a stop, and its output had no line for it (ESC-793; a `READ: complete | partial` line now follows the verdict, and automatic mode stops on any partial read). The context auditor never said whether an UNANSWERABLE line counts, so one context could read READY or NOT READY (ESC-794; READY needs every reader's line to be none). LOW: a feature-mode approval after a stop never committed the stories (ESC-795); with no PRD the auditor had no rule for coverage (ESC-796; it skips those checks and says so).
  - Held: no-origin, unreachable-origin and capped-history reads; a shallow clone completing in time; edited, deleted and renamed started stories going NOT READY through the base diff; deletion told apart from a checkout behind origin; at most two auditor runs per round in every flow walked; automatic mode never clearing a stop; a blocking gap blocks both automatic approvals; every named command runs; plugin validate passes.
- Round 10 · head 5aab4c1bd005781d517a5a3be9b2abf6d6f2d272 · 4 findings: ESC-797, ESC-798, ESC-799, ESC-614 · fixed in cebfdf7 (tests), 368eff6
  - MEDIUM: project-adopt's automatic mode didn't stop on `READ: partial`, and adopted repos are where partial reads happen (ESC-797). LOW: "no line at all" could read as partial, so a full clone would never approve automatically (ESC-798; no output from `--ensure` means complete); project-new and plan-backlog disagreed on whether a resume reruns the auditor (ESC-799; it does, with a new base, before the person is asked); at gate 1 and in adopt the planner reader had no PRD to judge (ESC-614; it is skipped and counts as none).
  - Held: drafts judged; a pushed in-progress branch reads right after the fetch; a depth-1 clone with an unreachable origin reads `READ: partial`; an edited started story goes NOT READY through the base diff; every named command and file exists and runs; at most two auditor runs per round; no bare yes over open findings; the adopt gate never approves itself; planted defects map to checks; plugin validate passes.
- Round 11 · head 23c9d22c7927e13b8075996db8eb63d74bd1fb22 · 1 finding: ESC-616 · fixed in 8f6494a (tests), 9033018
  - LOW: on a capped history the doctor's checks turn into "done state unknown" warnings and the base diff skipped stories reading `unknown`, so a partial read could still answer READY and a bare yes approve it in stage mode (ESC-616). A partial read is now never READY: those warnings become findings accepted by name, and the base diff covers every `unknown` story.
  - Held: every named command runs; each kind of clone reads as the auditor expects; automatic mode approves only on a clean verdict and a complete read, never clears a stop, and reruns the auditor on a resume; no third auditor run in any flow; no bare yes over open findings; adopt's gate never approves itself; coverage and the planner reader are skipped with no PRD; skills, agents, design.md, READMEs and CHANGELOG agree; plugin validate passes.
- Round 12 · head 82201e514a7bda13006279a1823a11e22fa8a9b2 · 1 finding: ESC-664 · fixed in e7f2761 (tests), 1e279db
  - LOW: a full clone whose fetch failed gave a partial read with no `unknown` story, so READY WITH FIXES had nothing to accept and a bare yes approved it; the gates didn't show the `READ:` line (ESC-664). The partial read is now a finding of its own, accepted by name, and every backlog gate shows the `READ:` line.
  - Held: every named command runs; a depth-1 clone completes and the in-progress branch reads right; a capped history reads `unknown` with the doctor's warning; no origin reads local branches; no PRD skips coverage; automatic mode stops on any unclean verdict, an open gap, a partial read or an open stop, and reruns on resume; no third auditor run; planted defects map to checks; skills, agents, design.md, READMEs and CHANGELOG agree; plugin validate passes.
- Round 13 · head 5518097dff15b2dcf41a384a7ad104aac5f8cc1d · 1 finding: ESC-666 · fixed in b607a2d (tests), da30f6d
  - LOW: a shallow clone whose remote isn't named `origin` took the no-origin path, skipped `ledger.py history` and read `READ: complete` while every story read `unknown` (ESC-666). The auditor now always runs `ledger.py history` last, on every path, and anything but a clean exit is a partial read.
  - Held: each kind of checkout reads as the text says (full, depth-1, capped, unreachable origin full and shallow, no origin, behind origin); adopt with no PRD; automatic mode stops on every unclean case and reruns on resume; no third auditor run; no bare yes over findings or a partial read; feature mode commits only after approval; planted defects map to checks; everything agrees; plugin validate passes.
- Round 14 · head 9f8df1c084883a4ad7db1bc35718591cfea64c9b · clean
  - Held: the auditor's ledger read in nine checkout shapes (full, shallow, single-branch, capped, unreachable origin, another remote name full and shallow, no origin, behind origin) gives the `READ:` line the text says; every planted defect is caught (a table without `data`, a hidden same-wave dependency, a could before a must journey, an unrecorded metric, an edited or deleted started story); the modes agree across the four skills, both agents, design.md, the READMEs and the CHANGELOG; plugin validate passes; 90 tests pass.
  - Seen, not findings: the context auditor's NOT READY definition and its READY WITH GAPS sentence differ on a minor unanswerable question with no gap logged (only the stricter reading changes anything, and it stops for the person); an adopted repo on `master` without `[ledger] trunk` makes `ledger.py --json` exit 2, which breaks the ledger everywhere and is fixed before any story starts.
