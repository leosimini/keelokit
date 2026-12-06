---
name: plan-backlog
description: Turn a product's context and PRD into a backlog — epics, stories as vertical slices, consolidated, prioritised and grouped into waves that never touch the same files. Use when the user says "armá el backlog", "generá las historias", "stories", "épicas", "consolidá el backlog", "priorizá", "planificá las waves", "backlog", when project-new reaches gate 5, or after a new feature intake. Also re-plans an existing backlog without renumbering finished stories.
---

# Backlog — epics, stories, waves

Inputs: `docs/context/*`, `docs/prd.md`, and the code if it exists. Output: `backlog/epics.md`
and `backlog/stories/<ID>-<slug>.md` in the format of `backlog/README.md`. Status is never
written: the ledger derives it (`python3 .keelokit/bin/ledger.py --json`, INV-005); a story is done
when its state is `on-trunk` or later.

## 1. Epics

3–7 epics that map to the PRD's in-scope capabilities, each with: id (short uppercase word,
e.g. `AUTH`), goal in one sentence, the PRD lines it serves (`SC-nnn`), and what is explicitly
outside it. Anything in the PRD's Later or Out bucket never becomes a story.

## 2. Stories

- **Vertical slices**: each story delivers something a user or operator can observe end to end
  (API + UI + test), sized to one focused session. Split anything bigger; merge anything that
  can't be observed alone.
- Id `EPIC-NNN`, never reused. File name `<ID>-<slug>.md`.
- Front matter (`+++` TOML): `id`, `epic`, `title`, `wave`, `depends_on`, `touches` (the paths
  it will change — directories are fine), `dimensions` (what it can break, from
  `${CLAUDE_PLUGIN_ROOT}/references/dimensions.md`: a screen implies at least `ux`, `ui`, `i18n`,
  `a11y`; an endpoint implies `api`, `contract`, `auth`), and `invariants` (the `INV-nnn` from
  `docs/context/domain.md` the story must keep; listing any means declaring `integrity`, and
  touching a critical area from `.keelokit/critical.toml` means both), and `serves` (the PRD ids
  it delivers: In lines `SC-nnn`, journeys `JRN-nnn`, metrics `MET-nnn`; never a Later or Out
  line), and `nfrs` (the quality targets, `NFR-nnn` in `docs/context/constraints.md`, the story
  can break; listing any means declaring `nfr`). No `status`. Optional
  `origin` when the story comes from somewhere other than the first plan:
  `"bugbash:<date> <finding id>"` or `"feature:<date>"` (a later feature intake).
- Body sections, in order:
  1. **Context** — why, with references to `docs/context` / PRD sections, and a
     **Does NOT do** list.
  2. **User story** — As a <user>, I want <capability>, so that <outcome>.
  3. **Acceptance criteria** — Gherkin, one `Scenario: [S1] …` per behaviour (ids are how tests
     trace back: `AUTH-003.S1`). Cover, per declared dimension, the uncomfortable cases: empty,
     error, loading, no permission, another role, expired session, other locale, 320 px, twice in
     a row, two at once. The invariants go in the front matter, not as scenarios: each one gets
     the test its class calls for (`${CLAUDE_PLUGIN_ROOT}/references/invariants.md`).
  4. **Testable units** — table: unit · test type (unit / integration / e2e) · file.
  5. **Definition of done** — `pnpm verify` green, every scenario covered by a test titled with
     its id, `Story: <ID>` trailer on the completing commit, addendum if the result differs.
  6. **Breaker rounds** — only when `python3 .keelokit/bin/ledger.py risky <ID>` says risky: a
     `## Breaker rounds` heading, filled by build-story with one line per cold breaker round. The
     last round decides, whatever its number; the cap in `.keelokit/risky.toml` is where the build
     must stop and ask a person, whose `Decision` line is recorded there.
- The doctor checks the first five sections of every open story by heading, in English or Spanish, and
  the Context's line starting with `Does NOT do` or `No hace`, followed by a colon or the end of the line
  (STORY-1): a missing one is an error. A story with more than 12 scenarios or more than 10 touches gets a
  warning to split it: it is likely more than one session.
- A story that needs an unknown fact gets the `[GAP-nnn]` reference and depends on answering it
  (record the gap in `docs/context/gaps.md`); never fill the hole with a guess.

## 3. Consolidate (always, and when re-planning)

- Merge duplicates and overlapping stories; keep the lower id.
- Stories already done (`on-trunk` or later in `python3 .keelokit/bin/ledger.py`) are never edited,
  renumbered or deleted; changes to done work become new stories. While the ledger says `unknown`,
  treat every story as possibly done: `ledger.py` says why (a cut history: `ledger.py history --ensure`).
- A story `in-progress` or `delivered` in the ledger is never edited here either: an agent is
  building it or has built it. A finding the auditor gives on one is a note for the person, shown
  with the verdict. A doctor backlog error on a story past `ready` is not a note: it makes the
  verdict NOT READY, and the story is still never edited here. Show the person the error and the
  ways out: take the line back through feature mode, or stop or re-scope the story.
- After a PRD amendment (a feature intake, approved by the person), plan the new lines as new
  stories with `origin = "feature:<date>"`, each one serving their new ids.
- A done story whose line moved to Out is never edited. The amendment added an In line for the
  removal (`[SC-031] (must) Remove <capability>`): propose a new story that removes the capability
  and serves that line, or moving the line back to In.
- Moving a line back to In goes through plan-intake's feature mode, never here: a Changes row and
  the person's approval come first, then the stories.
- An open story not past `ready` whose line moved to Later or Out is dropped (its id is never
  reused), or re-pointed to In ids in `serves` when it still delivers one. A story the ledger lists
  past `ready` is never dropped, deleted or edited: its PRD-1 error stays and makes the verdict
  NOT READY, with the ways out above (feature mode, stop, re-scope).
- Every In line and every journey of the PRD is served by at least one story; every story
  `serves` at least one id. A PRD without ids (written before them) gets them now: number its
  lines, keep the buckets, and add `serves` to every open story.
- Every metric measured in the product (a count of bookings, not a survey) gets a story that
  instruments it — an event, a query or a report — and serves its `MET-nnn`.
- Every quality target (`NFR-nnn` under `## Quality targets` in `docs/context/constraints.md`) is
  assigned to the stories that can break it: each one lists it in `nfrs` and declares the `nfr`
  dimension (the day list's response time → every story that changes that list or its query). A
  `check: test` target no story lists is a warning; a story that lists one proves it with a test
  titled with its id once done (QUAL-1).
- The story that finishes a journey (the last of its serving stories in wave order) walks it end to
  end in a test titled with its `JRN-nnn` (JRN-1): say so in its acceptance criteria.
- `python3 .keelokit/bin/doctor.py` checks all of this (rules PRD-1, QUAL-1, JRN-1): an open story
  without `serves`, an id the PRD doesn't define, a Later or Out line served, an In line or journey
  no story serves, `nfrs` naming a target constraints.md doesn't define or without `nfr`.

## 4. Prioritise and wave

1. Order: dependencies first (foundations, then the core user journey), then the PRD priority of
   the In lines a story serves: must, then should, then could; then risk (unknowns early).
2. Waves: a story goes in the earliest wave where all `depends_on` are in earlier waves **and**
   its `touches` don't overlap any other story in the same wave (same file, or one path inside
   another) **and** it shares no critical area with another story of the wave. Overlap → next
   wave; `python3 .keelokit/bin/doctor.py` fails on both. This is what lets several agents build in parallel
   safely, and what keeps critical work (money, notices, limits, orchestrators) one story at a
   time.
3. Critical areas: when the plan creates code where a bug moves money, repeats a side effect,
   breaks a limit or leaks data, propose an area for `.keelokit/critical.toml` (name, why,
   paths) to the user, and point its stories at it. Shared orchestrators that many stories call
   are good candidates: serialising them is cheap, a collision in them is not.
4. Write `backlog/epics.md`: the epics table, then one table per wave
   (`Story · Title · Depends on · Touches`), then a short "collisions resolved" note for stories
   moved to a later wave because of overlap.

## 5. Check

Run `python3 .keelokit/bin/doctor.py` and fix every backlog error (ids, file names, unknown
dependencies, stray `status`).

At the start of each round, when `origin` is reachable, bring the trunk up to date with
`git pull --ff-only`; if it fails (local commits, a diverged trunk), stop for the person. Then
record `git rev-parse HEAD` as the round's base and pass it to the auditor. Then run the
`backlog-auditor` agent. It judges every story file under `backlog/stories/` on disk, your drafts
included, except the ones the ledger lists past `ready`. It didn't write the backlog: it checks that
each story delivers the PRD lines it serves, finds hidden dependencies and missing touches, and
checks the wave order. Fix what it finds and run the doctor, then run the auditor again, once more,
never a third time. A fix that needs a fact nobody has becomes a gap, not a guess. Findings still
open after the second run go to the person as they are. The runs are counted per round: a round
starts at your draft, at a change the person asks for, and at a resume. A resume after a recorded
stop starts a new round too: record a new base and run the auditor again before the person is
asked, so they approve on the fresh verdict. While the stop is open, automatic mode still waits for
the person after that run.

Refresh the dashboard (`/keelokit:project-dashboard`): it shows the stories by wave and by epic.
Then show the user in the chat the auditor's latest verdict, its `READ:` line and its open findings,
the epics, the stories per wave, the first ready stories, and any story blocked by a gap — and ask
them to approve the order. On `NOT READY`, or findings still open, a bare yes doesn't approve it:
the person says what to change, or accepts each open finding by name. When they say what to change,
make it, run the auditor once more (a new round), show that verdict and ask again. Only a clean
verdict, or each open finding accepted by name, approves the order. Talking to the user in Spanish,
waves are **olas de desarrollo**; say once what one is (stories that don't touch the same files, so
they can be built at the same time).

In automatic mode (`[run] mode = "auto"` in `.keelokit/state.toml`), the order is approved by itself
only on the auditor's latest `READY` with no blocking gap open; any other verdict waits for the
person. Every automatic run, a re-plan after a feature intake included, records that stop as
project-new does: a comment under `[gates]` in `.keelokit/state.toml`
(`# backlog stopped <date>: NOT READY`). A `READ: partial` line from the auditor (a partial read of
the ledger) is a stop too, whatever the verdict. A recorded stop stays open until the person
approves. On their approval, write the new `backlog = "<date>"` and remove the stop's comment line.
After a feature intake, commit the amendment and its stories in that same step. Automatic mode never
removes a stop: with an open stop under `[gates]`, on a resume or a new run, it waits for the
person.
