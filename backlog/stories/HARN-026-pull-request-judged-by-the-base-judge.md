+++
id = "HARN-026"
epic = "HARN"
title = "A pull request is judged by the base's ledger and doctor, never its own"
wave = 30
depends_on = ["HARN-024"]
touches = [".github/workflows/ci.yml", "template/.github/workflows/ci.yml.jinja", "tests/test_ci.py", "scripts/test-template.sh", "docs/ledger.md", "docs/design.md", "docs/escapes.md", "template/docs/ci.md", "skills/harness-upgrade/SKILL.md", "CHANGELOG.md", "backlog/stories/HARN-026-pull-request-judged-by-the-base-judge.md"]
dimensions = ["security", "logic"]
invariants = []
risky = true
+++
## Context
**Blocks the next Keelokit release** (coordinator, 2026-11-29).

In a pull request, CI runs the pull request's own `.keelokit/bin/ledger.py` and `doctor.py`, so a pull request that
changes the judge judges itself. The rules come from the base (`risky.toml`, `state.toml`: ESC-312's design, "Who
decides" in docs/design.md), but the code that applies them does not: a pull request can edit `ledger.py` to pass
anything, and its own CI says green. The trunk's check after the merge runs the new code too.

Direction (the coordinator's): CI's pull-request check runs the BASE's ledger and doctor, as Harbor's HRB-3 runs
main's ledger: fetch `base_sha` (the commit GitHub merged the pull request into), take its copy of
`.keelokit/bin/ledger.py` and `doctor.py` (`git show <base_sha>:<path>` into a temporary directory, run from the
repository root against the merge ref), and judge the merge result with it. When the base copy cannot be run (no
such file at the base, it cannot be read, it crashes or exits with a code it does not document), the check fails
closed with a message that says so, never falls back to the pull request's own copy.

To weigh while building:
- A pull request that upgrades the judge (a new rule, a fix) is judged by the old one first, and by the new one only
  on the trunk. A harness upgrade across HARN-024 (an upkeep story closed by a Decision alone) is BREAKER_MISSING
  for a base ledger that predates HARN-024: say so in harness-upgrade, or the round path closes it.
- The doctor reads its siblings (`verify_tools.py`, `ux_gate.py`, …): run the base's whole `.keelokit/bin/`.
- The trunk's own push check keeps running the trunk's code, which the pull request's review covered.

Does NOT do: change which rules judge (HARN-025), or how risky work is judged.

## User story
As the person who owns the project, I want a pull request's CI to judge it with the judge already on the trunk, so
that changing the ledger or the doctor cannot make its own pull request pass.

## Acceptance criteria
```gherkin
Scenario: [S1] A pull request that weakens the ledger is judged by the base's
  Given a trunk whose ledger reports RISKY_NO_STORY for an unattributed risky commit
  When a pull request brings such a commit and a ledger.py that reports nothing
  Then the pull request's CI check fails with RISKY_NO_STORY

Scenario: [S2] The base's judge cannot be run
  Given a pull request whose base has no runnable .keelokit/bin/ledger.py or doctor.py
  When CI checks it
  Then the check fails closed and says why, without running the pull request's copy
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| CI's pull-request check runs the base's copies | integration (real git, the workflow's step) | tests/test_ci.py |
| fail closed without a runnable base copy | integration | tests/test_ci.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the template's CI and this repo's in
step, `Story: HARN-026` on the completing commit, its breaker rounds recorded below.

## Addendum — 2026-11-29
What landed differs from the direction in these ways (each from a breaker round, docs/ledger.md "The base's judge"):
- The base is the first parent of GitHub's merge (as `merged_base` reads it, ESC-402), not the event's `base.sha`; only
  a pull request into main is judged (ESC-422, ESC-423), refs are spelled in full, and every run not on main takes the
  base's judge too (a run by hand on a branch fails closed).
- The judge sits at `.git/keelokit-judge/` (two levels under the root, so v0.16.0's scripts find the project), runs
  first in its job (ESC-424), ledger before doctor (ESC-425), with `PYTHONSAFEPATH=1` (ESC-428); a doctor older than
  this change gets the base's `ledger.py` and `ux_gate.py` in the tree while it runs (ESC-426, ESC-427).
- Accepted residual: a `pull_request` run takes the workflow from the pull request; branch protection and a person's
  review (CODEOWNERS on `.github/workflows/`, `.keelokit/`) close it, not CI. `pull_request_target` is not used.
- Left out: the doctor's own switches read from the pull request's tree (HARN-029).

## Breaker rounds
- Round 1 · head c5e0f11a069e97382cc7b6a6b4ad60b4881d400d · 1 finding (1 MEDIUM): ESC-422 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-422): the judge came from HEAD's first parent when it was on origin/$GITHUB_BASE_REF, any
    branch; in this repo (pull_request with no branch filter) a pull request into a branch with a weakened ledger and
    doctor was green on its head, and a retarget to main (`edited`) reruns nothing. The base must now be on
    origin/main. Probe: /tmp/breaker1-HARN-026/probes/basebranch/run.sh.
  - PRE-EXISTING (to HARN-029): the base's doctor reads .keelokit/ux.toml (`[gate] enabled`), and whether ux_gate.py
    exists, from the pull request's tree. Held: the real merge of the branch, no hook from .githooks runs, a pull
    request's .gitattributes cannot change the archive, the doctor's siblings come from the base copy.
- Round 2 · head aa67b50d474cc50e0e2cf38d44b60e3417757d6c · 2 findings (2 HIGH): ESC-423 · fixed in the commit that records this round
  - HIGH, in scope (ESC-423): `origin/main` was a short name; a tag refs/tags/origin/main (every tag is fetched) at a
    branch with a weakened judge, and a pull request into it, ran that judge, green. Every ref is now spelled in full.
    Probe: /tmp/breaker2-HARN-026/probes/p4_tag_origin_main.py.
  - HIGH, in scope (ESC-423): a pull request into a branch at main's tip passed the ancestry check, and the trunk's
    ledger, told GITHUB_BASE_REF=old, judged nothing as a pull request; the step now fails closed unless the base ref is
    main. Probe: /tmp/breaker2-HARN-026/probes/p1_other_branch.py. Held: no hook from .githooks fires, a pull request's
    .gitattributes cannot change the archive, the doctor's siblings come from the base copy.
- Round 3 · head fd02a80abb61910bcf3cf8e9e9e6a1e24473d2da · 1 finding (1 HIGH): ESC-424 · fixed in the commit that records this round
  - HIGH, in scope (ESC-424): in the template's checks job the pull request's own scripts (`pnpm install`, lint,
    typecheck) ran before the judge in the same checkout; a lint script moved HEAD and refs/remotes/origin/main to
    commits it wrote and its own judge ran, green. The judge now runs first in its job. Probe:
    /tmp/breaker3-HARN-026/probes/probe_lint_rewrites_base.py. Held: a pull request's .gitattributes cannot change
    the archive, no hook from .githooks fires, a deleted ledger.py fails closed, the doctor's siblings come from the
    judge's copy. The cap (3 rounds) is reached with this fix not yet attacked.
- Round 4 · head c410bec277bb1fa65c0c176940a9b3b991545d21 · 1 finding (1 MEDIUM): ESC-425 · fixed in the commit that records this round
  - Rounds past the cap: the coordinator's call (2026-11-29), not a person's Decision.
  - MEDIUM, in scope (ESC-425): the step ran the base's doctor before its ledger from the same directory; a v0.16.0
    doctor runs the pull request's own ux_gate.py, which overwrote the judge's ledger.py, so a generated project's
    upgrade pull request was green with an unattributed commit. The ledger runs first now. Probe:
    /tmp/breaker4-HARN-026/probes/p4_v016_ux_gate.sh. Held: only actions and `git config core.hooksPath` before the
    judge, no local action, GITHUB_ENV/GITHUB_PATH, cache or artifact; no hook fires; .gitattributes cannot change the
    archive; both workflows identical; no false red on this repo or on the v0.16.0 update walk.
- Round 5 · head d37a37d78e9a10af04f2569d15b9c3f06f328ea4 · 1 finding (1 MEDIUM): ESC-426 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-426): a v0.16.0 doctor runs the pull request's own ledger.py inside the step; it rewrote the
    step's script in place and the step exited 0 after the base's ledger failed. Now no code of the pull request runs
    in the step: the work tree's .keelokit/bin is the base's while the doctor runs. Probe:
    /tmp/breaker5-HARN-026/probes/p5_old_doctor_rewrites_step.sh. Held: this branch as a pull request on f1396ef is
    green; no hook fires; .gitattributes cannot change the archive; the v0.16.0 update walk is green (with
    `[ledger] since`, the old doctor asks the UPG story for scenarios, correctly: the upgrade also changes CI).
- Round 6 · head 44d1a1656f9f1bd370d2519a4be8978d91ac781b · 2 findings (1 HIGH, 1 MEDIUM): ESC-427 · fixed in the commit that records this round
  - HIGH, in scope (ESC-427): the swap of the whole .keelokit/bin hid from the doctor what the pull request did to it;
    deleting guard.py and ledger.py read as healthy. Probe: /tmp/breaker6-HARN-026/probes/p1_doctor_blind_to_pr_bin.sh.
  - MEDIUM, in scope (ESC-427): a pull request adding a .keelokit/bin tool its new rule needs read as missing it.
    Probe: /tmp/breaker6-HARN-026/probes/p3_false_red_new_bin_tool.sh. Now a doctor with sibling() gets no swap, an
    older one only ledger.py and ux_gate.py. Held: no hook fires, only actions and git config before the judge, both
    workflows identical, the v0.16.0 update walk green.
- Round 7 · head 8eb9f2cc5b0289189094a4eb97272f2d4ad4a2c5 · 1 finding (1 MEDIUM): ESC-428 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-428): an older doctor runs the base's ledger.py from the pull request's .keelokit/bin without
    -I; the pull request's hashlib.py there shadowed the stdlib one, ran in the step and rewrote its exit. The step now
    exports PYTHONSAFEPATH=1. Probe: /tmp/breaker7-HARN-026/probes/attack-shadow.sh. Held: no hook fires, only actions
    and git config before the judge, both workflows identical, no false red (a docs pull request, the v0.16.0 walk).
- Round 8 · head f649629da6956b1786c0cdc5a425a4dd4bea5166 · clean
  - Probes: /tmp/breaker8-HARN-026/probes/ (hooks under the swap, stdlib-shadow modules, attributes and the archive,
    the v0.16.0 update walk with and without `[ledger] since`, a docs pull request, a pull request removing .keelokit).
