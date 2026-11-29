+++
id = "HARN-003"
epic = "HARN"
title = "An exception can cover only some paths, and the guard honours it"
wave = 1
depends_on = []
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "tests/test_guard.py", "tests/test_doctor.py", "template/.keelokit/guard-allow.toml", "skills/check-health/SKILL.md", "docs/design.md", "CHANGELOG.md", "backlog/stories/HARN-003-path-scoped-exceptions.md"]
dimensions = ["logic", "security", "dx", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
GAP-001: the guard blocks edits to this repo's own tests of the guard and the doctor, whose
fixtures contain `it.skip`, `eslint-disable` and the like on purpose (QA-4). Decided on 2026-09-28:
allow those patterns only in the files that need them, with a registered exception — reason,
approver, expiry — that the doctor validates like any other. Any project has the same need (a lint
rule's own tests), so it goes in the template.

Changed 2026-11-29 (coordinator): the scoped allow lives in `.keelokit/guard-allow.toml`, not
`.keelokit/exceptions.toml`, because breaker round 10 showed that agent-editable per-commit gates don't compose
through merge, rebase or cherry-pick (two agent commits that each kept the scoped entries of exceptions.toml unchanged
merged into an entry no person committed). guard-allow.toml is already the person's file: the guard blocks every agent
write to it, and any commit that changes it needs `keelokit.allowTamper`. The decision of 2026-09-28 holds in
substance: an allow scoped to files, registered with reason, approver and expiry, which the doctor validates. Rounds
1 to 10 below were run on the first design; the hardening they brought that the registry read still uses stays
(no replace ref, objects that hash to their names, bounds, the per-file staged diff).

Does NOT do: let a QA-4 entry exempt SEC-1 or SEC-2 (a secret or a .env file stays blocked at a QA-4 path), or widen
what guard-allow.toml already accepted for SEC-1 and SEC-2 before this story; change what an exception in
exceptions.toml means (it excepts a whole rule from the doctor's enforcer check, as always).

Residuals (accepted limitations, older than this story; the guard is a speed bump, not a sandbox):
- Hookless commits: git makes commits without the pre-commit in many ways, and an agent can stage a registry change
  without naming the file. The routes include `git am` of a patch it wrote (by any name or alias), `git update-index`
  (`--cacheinfo`, `--index-info`) or `git apply --cached` followed by a stash turned into a commit by a cherry-pick,
  `commit-tree` and `update-ref`, a revert, a merge, and aliases or config-env spellings of any of these. Together
  they can put an agent's registry change on HEAD, as they always could for guard-allow.toml's SEC entries. Pattern
  checks can't close the class (rounds 11 to 13 tried, and each round found new spellings and false blocks), so the
  guard doesn't try: its registry protection is the Edit/Write block and the shell writes that name the file, as
  before this story, plus reads through objects that hash to their names. The backstop is a person's review of
  `.keelokit/` before it reaches the trunk (CODEOWNERS, branch protection).
- A person's own commits replayed without the pre-commit: `git revert` of the commit that revoked an entry, or
  `git cherry-pick` of one that added it, brings the person's entry back with no hook and no force-push (pushed or
  not); `git reset --soft` drops an unpushed revocation; a branch cut before a revocation still carries the entry.
  git runs no pre-commit on a revert, a cherry-pick or a clean merge, and the guard does not block them.
- A `binary`/`-diff` attribute (committed, `GIT_ATTR_SOURCE`, `diff.<driver>.binary`) or a NUL byte hides a file's
  added lines from the pre-commit, as it always did.
- The pre-commit reads one diff per staged file: about twice as slow as before on a commit of thousands of files.

## User story
As a maintainer whose tests must contain what a rule forbids, I want an exception scoped to those
files, so that the guard lets me edit them and still blocks the pattern everywhere else.

## Acceptance criteria
```gherkin
Scenario: [S1] The guard lets the pattern through only in the listed path
  Given an active QA-4 entry in .keelokit/guard-allow.toml with path = "tests/test_guard.py"
  When an edit adds `it.skip(` to tests/test_guard.py
  Then the guard lets it through, in the Claude hook and in the git pre-commit hook
  And the same edit to any other file is still blocked

Scenario: [S2] A QA-4 entry is one exact file
  Given a QA-4 entry with a glob, or a path that isn't one exact file
  Then the doctor reports it as an error, and the guard ignores it
  And a QA-4 entry lets no secret (SEC-1) or .env file (SEC-2) through at its path

Scenario: [S3] An expired or incomplete entry exempts nothing
  Given a QA-4 entry that is expired, or lacks reason or approver
  Then the guard blocks the pattern at its path too, and the doctor reports it

Scenario: [S4] A QA-4 entry doesn't except the rule
  Given QA-4 entries in guard-allow.toml
  Then the doctor still requires QA-4's enforcers, and lists each entry as a warning with its path

Scenario: [S5] Humans' commits follow the same entry
  When a commit adds the pattern to a listed path
  Then the git pre-commit hook lets it through without keelokit.allowTamper
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| QA-4 path allow in the Claude hook and the git hook | unit | tests/test_guard.py (QA4AllowTest) |
| entry validation, guard and doctor alike | unit | tests/test_doctor.py, tests/test_guard.py (GuardDoctorAgreementTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-003`
trailer on the completing commit, addendum if the result differs.

## Breaker rounds
- Round 1 · head 07b3bd78fd9cdd20e6a4bf351295a981b27e8eaf · 3 findings (2 MEDIUM, 1 LOW) · fixed in the commit that records this round
  - MEDIUM, in scope: the Claude hook let an agent rewrite `.keelokit/exceptions.toml` (widen `paths`, any
    approver), and `git stash` + `git cherry-pick -m 1 stash@{0}` (no pre-commit) carried it onto HEAD, where the
    hook honoured it. Now an Edit/Write/MultiEdit (a hard link too) that changes the entries with `paths` is
    blocked, and so is any shell write of the file. Probe: /tmp/breaker1-HARN-003/probes/p3_stash_cherrypick.sh.
    Residual, as for guard-allow.toml: hookless commits from a file written another way (python, commit-tree).
  - MEDIUM, in scope (the parser is older): an added line `++ b/<listed>` read as a `+++` header in the -U0 diff,
    so the lines after it in an unlisted file counted as the listed file's. The pre-commit hook now diffs file by
    file and reads no header. Probe: /tmp/breaker1-HARN-003/probes/p2_fake_diff_header.sh.
  - LOW, in scope: a listed path with a space or a non-ASCII letter, or `diff.noprefix`/`diff.mnemonicPrefix`, made
    the pre-commit hook block a listed file (false block). Fixed by the same per-file read, which also takes
    `--no-ext-diff --no-textconv --no-color` (a `diff.external` or `color.diff=always` emptied or garbled the diff).
    Probes: /tmp/breaker1-HARN-003/probes/p1_space_unicode_paths.sh, p4_diff_prefix_config.sh.
    Residual, older: a `binary`/`-diff` attribute hides added lines from the pre-commit check.
- Round 2 · head f640463f34ef18ecbdd0b220c1a2cbda2ef5e2db · 2 findings (1 HIGH, 1 LOW) · fixed in the commit that records this round
  - HIGH, in scope (a regression of round 1's fix): the per-file diff named its file `:(literal)<path>`, which
    `GIT_LITERAL_PATHSPECS=1 git commit` reads as a file name, so every diff came back empty and QA-4 let everything
    through. The diff now runs with the GIT_*_PATHSPECS variables dropped and GIT_LITERAL_PATHSPECS=1 set, the path
    plain. Probe: /tmp/breaker2-HARN-003/probes/p03_literal_pathspecs.sh.
  - LOW, in scope: an agent's edit adding a scoped entry plus a TOML syntax error read as no change (none before or
    after), so it was committed without allowTamper, dormant until a person fixed the "typo". An exceptions file
    that can't be read now differs from one that can, in the Claude hook and the pre-commit gate. Probe:
    /tmp/breaker2-HARN-003/probes/p07_dormant.sh.
  - Not findings: the pre-commit takes about twice as long on a 5000-file commit (one diff per file; cost only);
    `GIT_ATTR_SOURCE` or `diff.<driver>.binary` reach the older `-diff` residual without a committed attribute.
- Round 3 · head 34ec888d464295d6630ca7e1819ccd5b05f60c45 · 1 finding (1 HIGH) · fixed in the commit that records this round
  - HIGH, in scope: `git replace <HEAD's exceptions blob> <a blob of the agent's>` (allowed by the Claude hook) made
    `git show HEAD:.keelokit/exceptions.toml` read a scoped entry no person committed, in both callers, so the
    pattern went into any file and the commit passed the pre-commit. Every git call of the guard now runs with
    GIT_NO_REPLACE_OBJECTS=1 and no GIT_REPLACE_REF_BASE. The same fix closes the older, out-of-scope variant on
    guard-allow.toml (a replaced index blob let a secret past SEC-1 at the pre-commit). Probes:
    /tmp/breaker3-HARN-003/probes/p1_replace.sh, p4_replace_registry.sh.
  - Cap of 3 reached with this fix unverified by a fresh round: another round is the coordinator's call.
  - Past the cap: round 4 run by the coordinator's call (2026-11-29)
- Round 4 · head b4e64b781d931784fd6795bca31417aaf1634efc · 2 findings (1 MEDIUM, 1 LOW) · MEDIUM fixed in the commit that records this round
  - MEDIUM, in scope (the round-3 property): an agent could rewrite HEAD's loose exceptions blob in place (same
    object name, a scoped entry inside) with plain shell, and both callers read the forgery through `git show`. The
    guard now reads HEAD's exceptions file only through objects that hash to their names, from the commit down
    (a forged tree naming another blob fails too); a forged one counts as unreadable. Probes:
    /tmp/breaker4-HARN-003/probes/p3b_loose_cp.sh, p2_loose.sh. Out of scope, older: guard-allow.toml is read the
    old way and can be forged likewise.
  - LOW, a limit of "as of HEAD": an unpushed revocation undone with `git reset --soft`; accepted, under Residuals in
    the Context. Probe: /tmp/breaker4-HARN-003/probes/p5_revoked.sh.
  - Past the cap: round 5 run by the coordinator's call (2026-11-29)
- Round 5 · head fffb43f0dfe25c11fb7acb4354e03e7d17b42086 · 2 findings (2 LOW) · fixed or recorded in the commit that records this round
  - LOW, in scope: a legitimate scoped exception was refused (fails closed) when HEAD's commit or root tree passed the
    Claude hook's 1 MB bound, which the objects check read them under; it now reads them within a bound of their
    own (64 MB). Probe: /tmp/breaker5-HARN-003/probes/p3_maxdata_false_block.sh.
  - LOW, in scope: `git revert` of a person's revocation (or a cherry-pick of their adding commit) restores the entry
    with no pre-commit and no force-push, which the residual wrongly said a pushed revocation needed. The residual
    now says so; whether that stays accepted is the coordinator's call. Probe:
    /tmp/breaker5-HARN-003/probes/p1_revert_revocation.sh.
  - Past the cap: round 6 run by the coordinator's call (2026-11-29)
- Round 6 · head 519136db12783d3d1454415966ec4c2240edd355 · 1 finding (1 MEDIUM) · fixed in the commit that records this round
  - MEDIUM, in scope (a regression of round 5's fix): under the 64 MB bound for HEAD's objects, an agent could commit
    an exceptions file padded with ~57 MB of slow TOML (written by a script that never names it; the scoped entries
    unchanged, so the gate passed), and every pattern-carrying edit then parsed it unbounded, past Claude Code's 60 s
    hook timeout, which lets the call through. The blob itself is now held to MAX_DATA (1 MB) and a larger one exempts
    nothing; only the commit and trees get the larger bound. Probe:
    /tmp/breaker6-HARN-003/probes/p1_huge_exceptions_timeout.sh.
  - Past the cap: round 7 run by the coordinator's call (2026-11-29)
- Round 7 · head 30903acf84afd8db5e359fa2929a33bfcc039adc · 1 finding (1 MEDIUM) · fixed in the commit that records this round
  - MEDIUM, in scope (round 4's property, on the staged side): an agent staged a blob with a scoped entry, rewrote its
    loose object in place (same name and size, no entry) so the pre-commit gate saw no change, committed, then put the
    object back: HEAD held a genuine blob no person approved. The gate now reads the staged exceptions file only
    through a blob that hashes to the name the index gives it (and is a regular file within MAX_DATA); anything else
    reads as unreadable, a change. Probe: /tmp/breaker7-HARN-003/probes/p1_staged_loose_forgery.sh.
  - Past the cap: round 8 run by the coordinator's call (2026-11-29)
- Round 8 · head 794761d33ca987eee42f9263b4a13e59559ad1b1 · 1 finding (1 MEDIUM) · fixed in the commit that records this round
  - MEDIUM, in scope: a MultiEdit of exceptions.toml that widened a scoped entry and, with replace_all, grew the
    file to ~120 MB kept the Claude hook parsing the result past Claude Code's 60 s timeout, which lets the call
    through; `git add -p`, `git stash` and a cherry-pick then carried the widening onto HEAD (round 1's route).
    The text an edit would leave is now never built or parsed past MAX_DATA: such an edit counts as a change and is
    refused at once (state_after, which state.toml's check shares). Probe:
    /tmp/breaker8-HARN-003/probes/p3_timeout_failopen.sh.
  - Past the cap: round 9 run by the coordinator's call (2026-11-29)
- Round 9 · head baa99ade6d5791b78dab748d8490dddf5ea98a21 · 1 finding (1 MEDIUM) · fixed in the commit that records this round
  - MEDIUM, in scope: the pre-commit gate compared None with None when HEAD's and the staged exceptions file were both
    unreadable (both loose objects rewritten in place for the commit, or a broken file a person had committed), so a
    scoped entry no person approved went in without allowTamper. An unreadable side, either one, is now a change, in
    the gate as in the Claude hook (one function, scoped_changed). Probe: /tmp/breaker9-HARN-003/probes/p1_both_forged.sh.
  - Past the cap: round 10 run by the coordinator's call (2026-11-29)
- Round 10 · head 85cdac6d59eda5a8c0b7c4e7470a1e8c5285be49 · 2 findings (1 HIGH, 1 LOW) · fixed by the redesign of 2026-11-29 (Context)
  - HIGH, in scope: two agent commits that each left exceptions.toml's scoped entries unchanged (a `[draft]` table
    with rule, reason, approver and paths on main; on a branch, `[draft]` renamed to an unscoped `[[exception]]`)
    merged cleanly, with no pre-commit, into an active scoped entry no person committed; the same through a rebase or
    a cherry-pick. Probe: /tmp/breaker10-HARN-003/probes/p5_merge_creates_entry.sh.
  - LOW, in scope: an agent moving a person's scoped entry on a branch undid the person's later revocation on main
    through a merge. Probe: /tmp/breaker10-HARN-003/probes/p1_move_resurrects.sh.
  - The per-commit gate can't be made to compose; the coordinator moved the allow to guard-allow.toml, which agents
    can't change at all (Context). The exceptions.toml gate is gone.
- Round 11 · head 58cb95fb9a3159b75b563668e9f88597c0ab0664 · 2 findings (1 MEDIUM, 1 LOW) · fixed or recorded in the commit that records this round
  - MEDIUM, in scope (older, made worse): `git am` of a patch the agent wrote (git runs pre-applypatch, not
    pre-commit), and `git update-index --cacheinfo …,.keelokit/guard-allow.toml` then `git stash` and a cherry-pick,
    put an agent's registry change, with a QA-4 entry, on HEAD without allowTamper; the same worked on main for a
    SEC-2 entry. A command that names the registry to write it is now blocked (update-index included) and `git am`
    is a hook bypass like `commit -n`. The general class (a registry change staged without naming the file, then a
    commit git makes without the pre-commit) is named under Residuals. Probes:
    /tmp/breaker11-HARN-003/probes/p3_git_am.sh, p2_update_index.sh, p3b_git_am_sec_on_main.sh.
  - LOW, in scope (S2): the doctor listed a QA-4 entry whose path was a committed symlink as active while the guard
    refuses it; it now reports it as an error. Probe: /tmp/breaker11-HARN-003/probes/p4_symlink_entry.sh.
- Round 12 · head da17bdead856bb4727ebc4a217a44690f773fa05 · 4 findings (4 LOW) · fixed or recorded in the commit that records this round
  - LOW, in scope: `git am` through an alias (`-c alias.ap=am`, `git config alias.ap am`) or by git-am's own name got
    past round 11's block; both are now hook bypasses too. Probe: /tmp/breaker12-HARN-003/probes/p2_am_alias.sh.
  - LOW, in scope: round 11's registry check, by file name, also blocked reads (`python3 -c` opening it) and writes of
    other copies (`git checkout -- template/.keelokit/guard-allow.toml`); it now adds only `git update-index` naming
    the registry to what the shell checks already blocked. Probe: /tmp/breaker12-HARN-003/probes/p1_named_write_overblock.sh.
  - LOW, in scope: a hard-linked QA-4 file read as active to the doctor while the Claude hook refuses it; the doctor now
    reports it. Probe: /tmp/breaker12-HARN-003/probes/p3_hardlink_disagree.sh.
  - LOW, accepted (Residuals): `git am` written in a heredoc that isn't a commit message (a document, a PR body) is
    blocked, as `--no-verify` already was. Probe: /tmp/breaker12-HARN-003/probes/p4_am_heredoc.sh.
  - Past the cap: round 13 run by the coordinator's call (2026-11-29)
- Round 13 · head 14a95e6ac5eb423f557a850e5dcc020e63b77492 · 6 findings (6 LOW) · fixed or recorded in the commit that records this round
  - LOW ×4, in scope: rounds 11 and 12's pattern blocks for `git am`, aliases and `update-index` were spelled around
    (`!git-am` aliases, `--git-dir X update-index`) and blocked ordinary commands (`git checkout -b
    feature/git-am-support`, `alias.who='log --author am'`). By the coordinator's call (option A, 2026-11-29) the blocks
    and their tests are removed and every hookless-commit route is named under Residuals, with a person's review of
    `.keelokit/` as the backstop. Probes: /tmp/breaker13-HARN-003/probes/p3_git_am_shell_alias.sh, p5_update_index.sh,
    p7_gitam_overblock.sh, p2_am_spellings.sh.
  - LOW, in scope: a QA-4 path that is a symlink to itself crashed the doctor's link check (Python 3.11, symlink
    loop); it now checks each part of the path with lstat and reports a link without resolving it. Probe:
    /tmp/breaker13-HARN-003/probes/p8_doctor_loop.sh.
  - LOW, older shape: alias spellings of `git am` that `-n` shared already (punctuation, config-env); part of the
    hookless-commit residual now. Probes: /tmp/breaker13-HARN-003/probes/p10_alias_am_punct.sh, p9_config_env_alias.sh.
  - Past the cap: round 14 run by the coordinator's call (2026-11-29)
- Round 14 · head f350fc44f63e1abf8c7441e0f9ed29eba2b61293 · clean
  - Briefed with hookless commits out of scope (Residuals) and over-blocking in scope. Held: S1 to S5; no secret or
    .env through a QA-4 entry; a legitimate entry in a packed, sha256, worktree and 2 MB-commit repo; no widening
    through links, case or `..`; no forgery through the hooks' own reads; guard and doctor bounds byte-identical;
    no route past the 60 s hook timeout. Not a finding, older: a QA-4 (or SEC-1, as on main) path component past
    NAME_MAX makes the doctor raise on Python 3.11 (ENAMETOOLONG from lstat; origin/main's doctor already did for
    SEC-1). Probes: /tmp/breaker14-HARN-003/probes/p01_basic.sh, p02_legit_variants.sh, p03_doctor_longname.py.
