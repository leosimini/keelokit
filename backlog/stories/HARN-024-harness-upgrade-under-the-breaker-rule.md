+++
id = "HARN-024"
epic = "HARN"
title = "A harness upgrade, and an accepted correction, land without RISKY_NO_STORY"
wave = 28
depends_on = ["HARN-022"]
touches = ["skills/harness-upgrade/SKILL.md", "template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "template/.keelokit/risky.toml", "tests/test_breaker.py", "tests/test_doctor.py", "docs/ledger.md", "docs/design.md", "docs/releasing.md", "docs/escapes.md", "CHANGELOG.md", "workflows/ledger-review-flow.js", "backlog/stories/HARN-023-breaker-low-residuals.md", "backlog/stories/HARN-024-harness-upgrade-under-the-breaker-rule.md"]
dimensions = ["logic", "dx"]
invariants = []
risky = true
+++
## Context
**Blocks the next Keelokit release** (coordinator, 2026-11-28): without it, every project that upgrades as the skill
says fails its CI once risky.toml is on its trunk.

HARN-022's cold breaker, round 18, found it; it predates HARN-022 (HARN-021, ESC-331, ESC-332). `harness-upgrade`
step 6 commits the upgrade with `-m "No-story: harness"`. The template's risky.toml lists `.keelokit/bin/**` and
`.keelokit/harness/**`, and state.toml is always risky, so the upgrade commit is RISKY_NO_STORY, in warn mode too.
Probes: /tmp/breaker18-HARN-022/probes/p2_harness_upgrade_no_story.py (block) and p2b_warn.py (warn).
`ledger.py accept` asks a person to commit `backlog/ledger-corrections.toml`, always risky too, and names no trailer:
check whether it hits the same error.

Direction (the coordinator's): the upgrade gets its own small risky story, created by the skill, that touches
`.keelokit/**`, and closes with a breaker round or a Decision by the configured deciders. The skill tells the PERSON to
write that Decision; the agent never writes one.

Does NOT do: loosen RISKY_NO_STORY for `No-story: harness` commits.

## User story
As a person upgrading Keelokit in a project that has risky.toml, I want the upgrade to land green, so that following
the skill never breaks my CI and the upgrade is still judged like any other risky change.

## Acceptance criteria
```gherkin
Scenario: [S1] An upgrade done as the skill says lands green
  Given a project with risky.toml on its trunk
  When harness-upgrade upgrades it and the person closes the upgrade's story as the skill says
  Then check reports no RISKY_NO_STORY and no BREAKER_* error for the upgrade

Scenario: [S2] An accepted correction lands green
  Given a person accepts a proposed ledger correction
  When they commit it as `ledger.py accept` says
  Then check reports no RISKY_NO_STORY for that commit
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| the upgrade's story and its close | integration (real git) | tests/test_breaker_stories.py |
| the accepted correction's commit | integration (real git) | tests/test_breaker_stories.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-024` on the completing commit, its breaker rounds recorded below.

## Addendum — 2026-11-29
Built as the coordinator directed, with what the direction left open decided here:
- **Upkeep stories.** `ledger.py upkeep harness-upgrade <from> <to>` writes `UPG-NNN` (risky, `upkeep =
  "harness-upgrade"`, touches `.keelokit`, an empty `## Breaker rounds`); `backfill --accept`, `--accept --delegated`
  and `review --reject-sample` write `COR-NNN` (`upkeep = "ledger-correction"`) when the trunk holds the breaker
  rule (risky.toml, or a deleted one: ESC-331), since all three write the always-risky corrections file and named no
  trailer. Ids are the prefix plus the next number among the trunk's, staged and work-tree stories.
- **A Decision alone closes only an upkeep story.** Before, a Decision counted only after a round with findings, so
  "closed by a Decision" needed a ledger change; it is scoped to stories whose front matter says a known `upkeep`
  kind, so every other risky story still needs its rounds. It covers the story as its first close has it
  (`decision_cover`: the earliest closes' common ancestry, void when one is reverted, as ESC-407 reads a decided
  round), so later work is RISKY_AFTER_CLOSE and a re-close BREAKER_STALE.
- **The doctor** asks an upkeep story for no scenario and skips TRACE-1/INV-1 for it, only on a known kind with
  `risky = true`; without it every upgrade's story would redden the doctor once closed.
- Nothing writes a Decision: the skill asks the person to, and the commands print the line for them to write.

## Breaker rounds
- Round 1 · head 7dbeab398a1ee17be8977e4b5a92c092d87ba309 · 2 findings (1 MEDIUM, 1 LOW): ESC-409 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-409): the delegated review workflow still committed the corrections with a bare `No-story: harness`
    (RISKY_NO_STORY) and left the COR story untracked; now the commands print `Upkeep story: <ID> <path>` and the workflow
    commits the story with `Part-of:`. Reproduced: /tmp/breaker1-HARN-024/probes/p1_delegated_workflow.py.
  - LOW, in scope: two branches cut from the same trunk both get UPG-001 (fails closed: add/add conflict, then red).
    Documented in docs/ledger.md ("Upkeep stories"), not fixed. Probe: /tmp/breaker1-HARN-024/probes/p2_concurrent_upkeep_ids.py.
- Round 2 · head b274c57b5ec9832e5e4edfccefc520f33a355f94 · 2 findings (1 MEDIUM, 1 LOW): ESC-410, ESC-411 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-410): two open upkeep stories (wave 0, same touches) were a doctor wave clash, red in CI;
    the doctor now leaves upkeep stories out of the wave clash and its next list. Probe:
    /tmp/breaker2-HARN-024/probes/p2_two_open_upkeep_stories.sh.
  - LOW, in scope (ESC-411): the review workflow resumed after its accept step committed `No-story: harness`; step 4 now
    takes the untracked COR story too. Probe: /tmp/breaker2-HARN-024/probes/p1_workflow_resume.py.
  - Not fixed (LOW, noted): `ledger.py next` still lists an open upkeep story among the ready ones.
- Round 3 · head 246aacd1dc63656fd5619cbe768e0bb1b04ae2a8 · clean
  - Probes: /tmp/breaker3-HARN-024/probes/probe_upkeep.py (a Decision close merged onto a moved main; an open UPG story
    beside another risky story; `review --reject-sample` committed as it says; an upgrade that brings risky.toml; a close
    that also changes CI). Read, not findings: duplicate upkeep files can only add a false RISKY_AFTER_CLOSE; a project
    whose critical.toml lists `.keelokit` gets a doctor error on an open upkeep story.
  - The coordinator's own final cold breaker, on head 4cd7917e94683074c8ba12f8b59a9b239e2e8ca3 after this round: 2 MEDIUM
    (ESC-412), one root cause: nothing tied the upkeep label to what an upkeep story may touch. A labelled feature story
    closed on a Decision alone (also with the label added only while closing, or by a second file), and the doctor
    skipped TRACE-1/INV-1 for any labelled story. Fixed by the coordinator's rule: one `upkeep_kinds` in the ledger (id
    prefix, a sticky label with `risky = true`, every commit in the kind's footprint), asked by the doctor through
    `ledger.py upkeep --json`, with a parity test. Its LOW (accept appended rows before writing the story) is fixed; the
    workflow's stale-COR pick-up went to HARN-023. HARN-024 re-closes after round 4.
- Round 4 · head 773fd23eb9e67dca61dbcfd468260936abf70d54 · 2 findings (2 LOW): ESC-413 · fixed in the commit that records this round
  - LOW, in scope (ESC-413): with a stories glob reaching a risky path, an upkeep commit could write a risky file that
    once held a copy of the story, and close on a Decision alone; a path is now the story's own only when it is no risky
    path and the commit's version there is a story file of that id. Probe: /tmp/breaker4-HARN-024/probes/test_probe_ownpath.py.
  - LOW, in scope (ESC-413): a pure rename of the story file read as outside the footprint (fails closed); fixed by the
    same commit-by-commit check. Probe: /tmp/breaker4-HARN-024/probes/test_probe_rename.py.
- Round 5 · head 058c922e7ba1c49fc3d43d99d1705022ab472da9 · 1 finding (1 MEDIUM): ESC-414 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-414): the upgrade footprint ignored the answers file, so an adopted project's own Dockerfile,
    compose file and CI changed under an upkeep story closed on a Decision alone; the footprint now follows copier.yml's
    `_exclude` for the answers at each commit and its parent. Probe: /tmp/breaker5-HARN-024/probes/probe_adopted_footprint.py.
    Clean besides: the committed flows on the trunk and in a pull request (/tmp/breaker5-HARN-024/probes/probe_flows.py).
- Round 6 · head e640cd90198a660fdb14d4820c4ec0b857ba2b7d · 2 findings (1 MEDIUM, 1 LOW): ESC-415 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-415): a later template dropping a file would turn earlier, correctly closed upgrade stories
    into BREAKER_MISSING; the footprint now keeps every path the template ever rendered (RETIRED_FOOTPRINT), checked
    against template/'s whole history. Probe: /tmp/breaker6-HARN-024/probes/test_probe_retro.py.
  - LOW, in scope (ESC-415): the answers were narrowed commit by commit, so an earlier commit of the story could widen
    them; now narrowed over the whole story. Probe: /tmp/breaker6-HARN-024/probes/test_probe_widen.py.
- Round 7 · head 6e5fc5c9756d19789cc4a0f6850c328c78329432 · 2 findings (2 LOW) · fixed in the commit that records this round
  - LOW, in scope: the skill's fallback (an upgrade that is no upkeep story) did not say that the story then needs
    scenarios and tests; it does now. Probe: /tmp/breaker7-HARN-024/probes/e2e_round_fallback.sh.
  - LOW, in scope: past story_versions' cap the reason blamed a version without the label; it names the cap now.
    Probe: /tmp/breaker7-HARN-024/probes/test_probe7.py.
  - Clean besides: an end-to-end upgrade with real Copier 9.18.2 between two tagged templates, project and harness
    mode, closed on a Decision (/tmp/breaker7-HARN-024/probes/e2e_upgrade.sh).
- Round 8 · head ccd8aced5acc29e743db1c3cc3dedbc0d29b1c2d · 1 finding (1 LOW): ESC-416 · fixed in the commit that records this round
  - LOW, in scope (ESC-416): the answers reader took a line inside a multi-line quoted value as a key, so a hidden
    `mode: project` widened an adopted project's footprint; an unindented line inside an open quote now reads the file
    as unreadable. Probe: /tmp/breaker8-HARN-024/probes/test_p1_answers_yaml_mismatch.py.
- Round 9 · head 263e424a8da238adabc36aff5839005163e9f54f · 2 findings (1 MEDIUM, 1 LOW): ESC-417 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-417): a flow collection spread over lines hid a `mode: project` line from YAML that the answers
    reader read, widening an adopted project's footprint; any top-level value YAML reads as structure now makes the file
    unreadable. Probe: /tmp/breaker9-HARN-024/probes/test_probe9_flow_answers.py.
  - LOW, in scope: an upgrade from before 0.10.0 brings docs/prelaunch-debt-ledger.md, a product path outside the
    footprint (fails closed); the skill now says to commit such a new product file apart with `No-story: docs`.
- Round 10 · head 2922a8501181e756c3fd2f65b6a838b7c07e0e52 · 1 finding (1 MEDIUM): ESC-418 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-418): list items in the answers were read by indentation and a quoted item's quote was not
    tracked, so several YAML shapes widened the footprint; parse_answers is now a whitelist of Copier's own shape, and
    anything else is unreadable (the narrowest footprint). Probe: /tmp/breaker10-HARN-024/probes/test_probe10_item_quote.py.
  - The coordinator's decision after this round (2026-11-29, under Leo's standing autonomy grant): rounds 5 to 10 all
    attacked the upgrade footprint derived from copier.yml, answers.yml and template history, so it is deleted, not
    patched again (ESC-419). The footprint is fixed: `.keelokit/**`, `.githooks/**` and the story file; an upgrade that
    changes anything else is an ordinary risky story with its rounds. A round 11 started on the old mechanism was
    stopped before it reported; the next round is numbered 11.
- Round 11 · head 2e3d9f682f0f580aa99f0f36b4bd2c787faafad8 · 1 finding (1 LOW) · fixed in the commit that records this round
  - LOW, in scope: the footprint check dropped a path whose name is only Unicode whitespace (`changed_paths` strips
    lines); upkeep commits are now listed with `git diff-tree -z`, never stripped. Probe:
    /tmp/breaker11b-HARN-024/probes/p1_whitespace_path.sh. Clean besides: an end-to-end pure harness upgrade on a
    clone of this repo, closed on a Decision.
- Round 12 · head ba2470e2d025326a83dbd5a2078959e00a6a7462 · 1 finding (1 MEDIUM): ESC-420 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-420): a sync merge naming the upkeep story (`-s ours`) dropped main's reviewed risky change
    with an empty first-parent diff and stayed upkeep; a merge naming an upkeep story now makes it an ordinary story.
    Probe: /tmp/breaker12-HARN-024/probes/test_probe_sync_merge.py.
- Round 13 · head d81eb46690f07f499ddb94e61ebbe47fb59fdfbc · clean
  - Probes: /tmp/breaker13-HARN-024/probes/test_probe13.py (`review --reject-sample` end to end; a pure upgrade closed
    on a Decision landing through a pull request while main moved; an unlabelled version only inside a no-trailer merge;
    a no-trailer sync merge rewriting the guard). Read, by design: a later `Part-of:` commit outside the footprint turns
    a Decision-closed upkeep story into BREAKER_MISSING (the "every commit naming it" rule, fails closed).
  - The coordinator's final breaker on 3c19cbce84480927543db8f8b4ab3ddcb25e748f (after this round's re-close): 1 MEDIUM
    (ESC-421): a gitlink bump at a risky path hidden by `.gitmodules` `ignore = all` was invisible to the footprint;
    paths are now read blind to submodule settings and any gitlink makes the story ordinary. The same blind spot in older
    reads (release_only, change_ids) is HARN-028; its LOWs went to HARN-023. HARN-024 re-closes after round 14.
- Round 14 · head 6d3ffa6eaf02c489b0fab9b3a2c27da5a7799100 · clean
  - Probes: /tmp/breaker14-HARN-024/probes/test_probe14.py (a mode-only change outside the footprint; the story file
    turned into a symlink after the close; a clean sync merge in a pull request). Read, LOW by design: a valid upkeep
    story's own invariants and touches leave the doctor's INV-1 and clash checks (warnings only); a later commit naming a
    closed UPG story outside the footprint turns its close red (fails closed); the delegated review's COR story may stay
    open, HARN-027's gap.
