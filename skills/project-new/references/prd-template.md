# <Product> — PRD

Status: draft | approved (<date>) · Owner: <name>
<`approved (<date>)` once the person approves the scope, journeys and metrics: at gate 2, or in
plan-intake's feature mode for a PRD still in draft. A later amendment keeps it: its approval is a
row in Changes.>

## Problem
<Who has which problem, how often, what it costs them today. From docs/context/product.md.>

## Users and jobs
| User | Job to be done | Channel (web / mobile / both) |
|---|---|---|

## Success metrics
| Id | Metric | Target | By | How it is measured |
|---|---|---|---|---|
| MET-001 | <metric> | <number> | <date> | <the event, query or report that counts it> |
<Numbers and dates only. No "increase engagement".>

## Key journeys
- [JRN-001] <user>: <goal> — <step> → <step> → <step> (SC-001, SC-002)
<One line per journey that must work end to end; it ends with the In lines it walks.>

## Scope
**In (MVP):**
- [SC-001] (must) <capability> — for <user>
- [SC-002] (should) <capability> — for <user>

**Later:**
- [SC-010] <capability> — when: <the condition that brings it in>

**Out (explicitly):**
- [SC-020] <capability> — why not now

<Ids: SC-nnn (scope), JRN-nnn (journeys), MET-nnn (metrics), three digits, unique, never renumbered
or reused; a line that changes bucket keeps its id. Every In line has (must), (should) or (could)
right after its id. Stories name the ids they deliver in `serves`; the doctor checks it (PRD-1).>

## Requirements beyond features
<From docs/context/constraints.md: regulation, budget ceiling, dates, integrations, platforms.
Each one measurable. Quality targets stay there with their ids: name them, don't copy them, e.g.
"NFR-001 to NFR-003 in docs/context/constraints.md (response time, data loss, accessibility).">

## Risks
| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|

## Open questions
<Links to GAP ids in docs/context/gaps.md.>

## Changes
| Date | Change | Why | Approved by |
|---|---|---|---|
| <date> | <SC-nnn added to In (should) / SC-nnn moved from In to Later> | <one sentence> | <name> |
<Empty until the first amendment after approval. A feature adds its lines with ids after the highest one
of their kind (SC, JRN, MET), never reusing an id, even a deleted line's. A line that moves between In,
Later and Out keeps its id and gets a Changes row with the reason why. A built line (a done story
serves it) moved to Out also adds an In line for the removal, `(must) Remove <capability>` under the next
free SC id, with its own Changes row; the removal story serves it. No story is planned for a change before the
person approves it.>
