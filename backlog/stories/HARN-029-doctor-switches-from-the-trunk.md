+++
id = "HARN-029"
epic = "HARN"
title = "The doctor's own switches come from the trunk in a pull request"
wave = 33
depends_on = ["HARN-026"]
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_doctor.py", "docs/ledger.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-029-doctor-switches-from-the-trunk.md"]
dimensions = ["security", "logic", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
Found by HARN-026's cold breaker, round 1 (pre-existing, out of HARN-026's scope). Since HARN-026 a pull request is
judged by the base's doctor, but that doctor still reads some of its own switches from the pull request's tree:
- `.keelokit/ux.toml` (`[gate] enabled = false` turns off UX-3), a path that is not risky, so nothing asks a story;
- `check_ux` runs only when the pull request's own `.keelokit/bin/ux_gate.py` exists (template doctor.py `check_ux`),
  though it then runs the base's copy; deleting it is a risky change, so it needs a story and rounds, but the gate is off
  in that very pull request.

Direction: in a pull request (as the ledger reads `risky.toml` and `state.toml` from the base, ESC-312), the doctor
reads its switch files from the base commit, and asks whether a sibling exists next to itself, never in the tree.

## User story
As the person who owns the project, I want a pull request unable to switch off the checks that judge it, so that the
base's judge judges with the base's settings.

## Acceptance criteria
```gherkin
Scenario: [S1] A pull request that turns the UX gate off is judged with it on
  Given a trunk whose .keelokit/ux.toml enables the gate
  When a pull request sets [gate] enabled = false and changes a screen without captures
  Then the base's doctor reports UX-3

Scenario: [S2] A pull request that deletes ux_gate.py is still gated
  Given a trunk with .keelokit/bin/ux_gate.py
  When a pull request deletes it and changes a screen without captures
  Then the base's doctor reports UX-3
```

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-029` on the completing
commit, its breaker rounds recorded below.
