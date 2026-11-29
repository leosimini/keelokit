+++
id = "HARN-031"
epic = "HARN"
title = "The update-from test commits the upgrade the way harness-upgrade does"
wave = 35
depends_on = ["HARN-024", "HARN-026"]
touches = ["scripts/test-template.sh", "tests/test_template_update.py", "docs/releasing.md", "backlog/stories/HARN-031-update-from-commits-like-harness-upgrade.md"]
dimensions = ["dx"]
invariants = []
+++
## Context
CI's "Template (update from v0.17.0)" job runs `scripts/test-template.sh '…' --update-from v0.17.0`: it generates a
project at the tag, runs `copier update` to HEAD and then committed everything as one plain `generated` commit, with no
trailer. Since HARN-026 the update's pull request is judged by the tag's own ledger, and the template ships
`.keelokit/risky.toml` with the harness, hooks, CI and scripts as risky paths, so as soon as the update changes one of
them the judge reports `RISKY_NO_STORY <sha> 'generated'`. On main it passes only because `template/` is still
byte-identical to v0.17.0; the first change to `template/.keelokit/bin/**` after the tag (HARN-003, PR #45) turns the
job red, and so would every later one.

A real project upgrades through `/keelokit:harness-upgrade`: `ledger.py upkeep harness-upgrade <from> <to>` writes an
upkeep story (`UPG-NNN`, HARN-024) and the upgrade is committed with `Part-of: UPG-NNN`. The test must commit the update
that way, so the upgrade it tests is the one users get:

- the copier update (and the story file `upkeep` wrote, with the updated project's own ledger, as the skill runs it) in
  one commit with `Part-of: <the id upkeep printed>`;
- the CHANGELOG "Upgrading" steps the script applies by hand (package.json edits, the e2e spec header) in a commit of
  their own, only when they change something, with `No-story: harness`. They are product-owned files; inside the
  upkeep commit they would take the story out of the `harness-upgrade` footprint (`.keelokit/`, `.githooks/`) and
  `upkeep --json` would call it an ordinary story, so a pure harness upgrade could no longer be closed by a Decision.
  None of them is a risky path, so a `No-story:` commit is what the project's ledger accepts for them, and `harness`
  is the category: they are the harness upgrade's own follow-up, not product work;
- the fresh path (no `--update-from`) stays one `generated` commit.

`--no-install` stops the script after the commits and the two git-only walks (the base's judge, the ledger walk), so a
unit test can run the real update in about a minute.

Does not: change the ledger, the judge, the skill or `release_only`. The UPG story stays open in the test (closing it
takes a person's Decision or a breaker round; an open story named by `Part-of:` is no RISKY_NO_STORY and no
BREAKER_MISSING).

## User story
As the person who changes the template's harness after a release, I want the update-from job to commit the upgrade the
way `/keelokit:harness-upgrade` does, so that the job tests the upgrade users get and goes red only on a real problem.

## Acceptance criteria
```gherkin
Scenario: [S1] The update is committed under the upkeep story the updated project's ledger wrote
  Given a project generated at the tag and updated to HEAD
  When the script commits the update
  Then the commit carries `Part-of: UPG-001`, the id `ledger.py upkeep harness-upgrade` printed, and holds that story file

Scenario: [S2] The hand-applied Upgrading steps are a separate attributed commit
  Given the script applies CHANGELOG "Upgrading" steps to product-owned files after the update
  When they change something
  Then they are committed apart from the upkeep commit with `No-story: harness`, and the upkeep commit holds none of them

Scenario: [S3] A harness change after the tag passes the tag's judge
  Given the template's .keelokit/bin differs from the tag's by one byte
  When the update-from path runs
  Then the base's judge (the tag's ledger and doctor) and the ledger walk pass
```

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the update-from job green with a
template harness change on top (run locally), `Story: HARN-031` on the completing commit.
