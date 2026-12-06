+++
id = "PLAN-005"
epic = "PLAN"
title = "After the first backlog, a new feature amends the PRD under its ids and comes back approved"
wave = 44
depends_on = ["PLAN-001"]
touches = ["skills/plan-intake/SKILL.md", "skills/project-new/references/prd-template.md", "skills/plan-backlog/SKILL.md", "skills/keelokit/SKILL.md", "tests/test_feature_intake.py", "CHANGELOG.md", "backlog/stories/PLAN-005-prd-changes-and-feature-intake.md"]
dimensions = ["dx", "docs"]
invariants = []
+++
## Context
The PRD is approved once, at gate 2. Afterwards `plan-intake` can run "when a new feature needs context" and
`plan-backlog` takes stories with `origin = "feature:<date>"`, but nothing says what happens to the PRD: whether
the new capability gets a scope line, who approves it, how a line moves from In to Later, or what happens to stories
already built for a line that is now Out. The PRD drifts from the backlog, and PLAN-001's PRD-1 then fails for the
wrong reason, or the feature is built with no PRD line at all.

This story writes the feature path: an intake in feature mode, a PRD amendment that appends ids and records the
change, the person's approval, then the new stories.

Does NOT do:
- A doctor check of the change log (the ids PLAN-001 checks are enough to keep the PRD and the backlog in step).
- Change gate 2 for a new product.

## User story
As a founder with a product already being built, I want to add a feature the same way I started, so that the PRD,
its ids and the backlog keep telling the truth about what is being built and why.

## Acceptance criteria
```gherkin
Scenario: [S1] plan-intake has a feature mode
  Given docs/prd.md exists and gate 2 is approved
  Then plan-intake reads the request and the existing context, asks only the delta (users, rules, invariants,
       quality targets, gaps), and adds new facts, INV, NFR and GAP ids without renumbering any
  And wishes go to the PRD's Later bucket

Scenario: [S2] The PRD is amended under its ids and approved
  Then the PRD template has a Changes table (date, change, why, approved by)
  And a feature appends new SC, JRN and MET ids after the highest one, never reusing an id
  And moving a line between In, Later and Out keeps its id and writes a Changes row with the reason
  And the amendment is shown to the person and approved before any story is planned

Scenario: [S3] The backlog follows the amendment
  Then plan-backlog plans the new lines with origin = "feature:<date>", serving their ids
  And for a done story whose line moved to Out it proposes a new story that removes the capability, or moving the
      line back, never editing the done story

Scenario: [S4] The router offers the path
  Then /keelokit routes a new feature request on a project with a PRD to plan-intake's feature mode
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| plan-intake's feature mode | unit | tests/test_feature_intake.py |
| the PRD's Changes and id rules | unit | tests/test_feature_intake.py |
| plan-backlog after an amendment | unit | tests/test_feature_intake.py |
| the router | unit | tests/test_feature_intake.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `## Unreleased` has the
user-facing line, a reviewer's pass, `Story: PLAN-005` trailer on the completing commit.

## Review
- Pass 1 at aecf72d: changes (a removal story had no line it could serve; the router's precondition; moves back to In and open stories on moved lines). Fixed in 306d9b8 (tests), 0ca2b24.
- Pass 2 at 0ca2b24: changes (nothing wrote `approved` on the PRD's Status line). Fixed in 3b6207a.
- Pass 3 at 3b6207a: approved. Follow-up outside this story: project-new's gate 2 could write the Status line too (feature mode reads the gate 2 date meanwhile).
