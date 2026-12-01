+++
id = "HARN-036"
epic = "HARN"
title = "The git pre-commit judges exactly what git commits"
wave = 38
depends_on = ["HARN-035"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", ".githooks/pre-merge-commit", "template/.githooks/pre-merge-commit", ".keelokit/harness/rules.toml", "template/.keelokit/harness/rules.toml", ".keelokit/bin/doctor.py", "template/.keelokit/bin/doctor.py", "tests/test_guard_commit_tree.py", "tests/test_guard.py", "skills/project-adopt/SKILL.md", "scripts/unit_shard.py", "docs/design.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-036-precommit-judges-what-git-commits.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
Found by the coordinator on 2026-12-01, pre-existing on main (fail-open): the git pre-commit judged its own reading of
the index, not the commit git writes, and the readings could differ. In categories:

1. The staged listing was read newline-separated and decoded as text, so some file names (C-quoted ones, names cut by
   a line-separator character with path quoting off, names that decode differently under another locale) were not
   the names the per-file rules (SEC-1, SEC-2, DB-1, QA-4) looked up.
2. Per-file reads spelled the file as `:<path>`, which git reads as an index stage for some names.
3. git commit writes the index's cached tree (its TREE extension), which can name content the index entries don't.
4. A sparse checkout or sparse index could keep a staged addition outside the cone out of the listing.
5. A merge with nothing to resolve runs only the pre-merge-commit hook, which neither the repo nor the template
   shipped: the guard never saw clean merges.

What changes. The pre-commit judges the tree git will commit, against HEAD: it runs `git write-tree` on a copy of the
index the hook was given (`GIT_INDEX_FILE` as the hook sees it, cached tree and all, as git commit does), lists that
tree and HEAD's NUL-separated as bytes (`ls-tree -r -z`), and computes each path's status itself (A, M, T, D). Every
rule reads the blob by the object id of that listing (one `cat-file --batch`, each object checked against its name),
added lines come from git's diff of the two blobs by id, and an applied migration is looked up in origin/main's tree
through hashed objects; no path is spelled back to git for a read. Names are decoded only as UTF-8 with
surrogateescape, so a name is the same bytes everywhere. The listing does not depend on sparse state: the tree git
writes holds every path. Before judging, the index entries (`ls-files -s -z`, which expands a sparse index) must be
that tree's entries exactly, intent-to-add entries aside (empty, and never committed); otherwise the commit is refused
with a message saying the index's cached tree or sparse entries disagree with its entries.

The pre-merge-commit hook ships in the repo and the template and runs `guard.py git-pre-merge-commit`, with the same
rules. git writes no MERGE_HEAD before that hook (checked on git 2.43), so HARN-035's exemption has no merged parent to
read there. The only candidate is origin/main's tip, and only when the tree git will commit is exactly
`git merge-tree --write-tree HEAD <tip>` and the tip is new to HEAD (HARN-035's checks, unchanged); then the merge is
judged as the same merge committed with `git commit` would be. Otherwise no file is exempt. A refused merge stays in
progress (git writes MERGE_HEAD once the hook fails), so the refusal says to run `git commit`, which the pre-commit
judges knowing what is merged. The doctor checks the hook through the
rules: SEC-1, SEC-2, DB-1 and QA-4 are enforced by `git-hook:pre-merge-commit` too.

Does NOT do: change the Claude PreToolUse hook (HARN-034 owns its command rules); handle `--git-dir`/`--work-tree`
routing; re-scan pull requests in CI; change gitleaks (it still reads the staged diff; the guard's own SEC-1 reads
every committed blob); judge commits git makes without the pre-commit (rebase, cherry-pick, am: the accepted
hookless-commit residual).

Known limitation (fail-closed): a merge committed straight by `git merge` that is not exactly a clean merge of
origin/main's tip (another branch, an older main, `-X` options, a strategy) gets no HARN-035 exemption, so main's own
landed QA-4 strings in it are refused by that hook. Remedy: `git commit`, as the refusal says (git keeps the merge in
progress), or `git merge --no-commit …` then `git commit`.

Known limitation (fail-closed): an index whose entries disagree with the tree git would write (a hand-made cached
tree, a sparse index with an entry under a sparse directory) is refused. Remedy: `git reset` (keeps the files) and
stage again.

Known limitation (fail-closed, by S5): a clean merge `git merge` commits of anything but origin/main's tip is judged
whole, so a teammate's branch, or a local main not yet pushed, whose own commits had the person's yes is refused
again (before, such merges were never judged). Remedy: `git -c keelokit.allowTamper=true merge …`, as the refusal
says.

Known limitation (fail-closed): with git older than 2.38 (no `merge-tree --write-tree`) the pre-merge-commit hook
counts no landed parent; the refused merge stays in progress and `git commit` judges it.

Known limitation (fail-closed, cost): the listing reads every path of the index and every tree object of both trees,
hashing each, so the pre-commit grows with the repository (about 0.25 s here, against main's 0.18 s; about 0.8 s on a
100,000-file repository before round 3's tree hashing, against 0.14 s).

Residual (out of this story, pre-existing, reported to the coordinator): git runs the hooks and the guard from the
working tree, so a merge, or a checkout, brings the code that judges it; a branch that changes `.githooks/` or the
guard is judged by its own copy. A pull request's review of those files is the backstop; a follow-up could judge such
changes from HEAD's copy. Likewise a sparse cone that leaves out `.githooks/` and `.keelokit/` leaves git no hook to
run (keep both in the cone; the doctor reports a hook it can't find).

Residual (by the rule's definition, as HARN-035's): in the pre-merge-commit hook the exemption rests on the tree being
exactly the clean merge of origin/main's tip, not on the merged commit being that tip; a branch whose tree equals the
tip's brings its own history, as any hookless commit of the branch could.

## No fallback to empty (the coordinator's rule after round 4)
Anywhere the pre-commit reads a ref, commit, tree or blob, an object that is missing, unreadable or fails its hash
check refuses; it never reads as empty, a first commit or "no table". The one exception is an unborn HEAD, whose ref
doesn't resolve. Every read, as audited:

| Read | Missing or unreadable | Test |
|---|---|---|
| HEAD (unpeeled ref → hashed commit → hashed trees) | refuses; only an unresolvable HEAD is a first commit (was: read as a first commit, round 4) | `S2_a_head_that_resolves_is_read_or_nothing_is_judged` |
| origin/main (unpeeled ref → hashed commit) | refuses; no ref is "nothing landed" (was: DB-1 off, round 4) | `S2_an_origin_main_that_resolves_is_read_or_nothing_is_judged` |
| replace refs, grafts git would honour | refuse while any exists (GIT_NO_REPLACE_OBJECTS lifts replace refs only) | `S2_replace_refs_or_grafts_git_would_honour_refuse` |
| the environment git commits with | a GIT_* variable outside the hooks' own, or core.useReplaceRefs, refuses (round 5) | `S2_git_variables_outside_the_hooks_own_refuse`, `S2_core_use_replace_refs_and_an_empty_no_replace_variable` |
| a tree entry's mode | anything but the five modes git writes refuses, on both sides (round 5); 100664, which old gits wrote, reads as 100644, as git reads it (round 6) | `S2_a_tree_mode_git_never_writes_refuses_on_either_side` |
| an origin/main ref that is there but broken | refuses (round 5) | `S2_an_origin_main_ref_that_is_there_but_broken_refuses` |
| the written tree and its subtrees | refuses (round 3) | `S3_every_tree_on_both_sides_is_read_through_objects_that_hash_to_their_names` |
| the index entries | refuses when unlistable or unmerged | `S3_a_cached_tree_naming_content_the_entries_do_not_is_refused` |
| a committed blob (SEC-1, QA-4) | refuses as unreadable (round 2) | `S2_a_copy_that_cant_be_read_counts_as_changed_never_as_absent` |
| HEAD's blob of a changed file (QA-4) | refuses as unreadable (round 1) | `S2_heads_copy_is_read_by_object_id_and_checked_against_its_name` |
| state.toml, either side | an unreadable copy counts as changed (round 2) | `S2_a_copy_that_cant_be_read_counts_as_changed_never_as_absent` |
| the registry, the corrections file, a review file | FORGED: no entries, rows present, no review; each refuses the change | HARN-003, LEDGER-015 tests |
| a migration under origin/main's tree | a tree that doesn't hash counts as landed | `S1_an_applied_migration_git_spells_otherwise_is_refused` |
| the merge exemption (MERGE_HEAD, the landed walk, merge-tree) | no exemption: everything judged whole | HARN-035 S4, S7; `S5_a_clean_merge_of_anything_else_bringing_them_is_refused_with_the_remedy` |
| the blob diff | a failed diff refuses (round 1); `--` after the ids (round 4) | `S2_a_file_named_like_an_object_id_doesnt_break_the_diff` |
| programs the repository names (the coordinator's final breaker, round 8) | every git call of the hook paths pins core.fsmonitor and core.untrackedCache off on its command line, after every other source, and fetches nothing (GIT_NO_LAZY_FETCH) | `S2_the_guards_git_calls_run_no_fsmonitor_program`, `S2_a_command_line_fsmonitor_doesnt_beat_the_guards_pins`, `S2_a_missing_object_is_never_fetched` |
| GIT_CONFIG narrowing `git config` (the coordinator's final breaker) | removed from the guard's own environment: its config reads see every source | `S2_config_reads_see_every_source_whatever_git_config_names` |
| config from any source (the coordinator's rule after round 5) | the guard's git reads are plumbing by object id (`write-tree`, `ls-files -s -z`, `cat-file --batch`), and the one porcelain diff pins every setting that changes its output (`-c`, `--no-ext-diff --no-textconv --no-renames --no-color`, `-O/dev/null`) | `S2_config_from_the_environment_changes_nothing_the_guard_reads` |

The hooks' environment (the coordinator's allowlist after round 5). git 2.43 gives a pre-commit or pre-merge-commit
hook, measured here for commit, `-a`, paths, `--amend`, `-c`, a merge, a linked worktree's commit and a resolved merge:
GIT_INDEX_FILE, GIT_PREFIX, GIT_EDITOR, GIT_EXEC_PATH, GIT_AUTHOR_NAME/EMAIL/DATE, GIT_REFLOG_ACTION (merge),
GIT_DIR (a linked worktree), GIT_CONFIG_PARAMETERS (`-c`, the person's yes). This container adds GIT_CONFIG_COUNT,
GIT_CONFIG_KEY_n/VALUE_n, GIT_ASKPASS, GIT_TERMINAL_PROMPT and GIT_SSL_CAINFO. Also allowed, read alike by git and the
guard or choosing only paths: GIT_COMMITTER_*, GIT_NO_REPLACE_OBJECTS, GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM,
GIT_CONFIG_NOSYSTEM, GIT_CONFIG (read by `git config` alone), GIT_PAGER, GIT_*_PATHSPECS; after round 6,
GIT_CHERRY_PICK_HELP and GIT_SEQUENCE_EDITOR (git sets them for a commit from `rebase --exec`), GIT_SSH,
GIT_SSH_COMMAND, GIT_SSH_VARIANT, GIT_MERGE_AUTOEDIT and GIT_MERGE_VERBOSITY; after round 9, GIT_NO_LAZY_FETCH (the
guard sets it for its own calls). Any other GIT_* variable
refuses (GIT_REPLACE_REF_BASE, GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES, GIT_GRAFT_FILE, GIT_NAMESPACE,
GIT_SHALLOW_FILE, GIT_COMMON_DIR, GIT_TRACE …), as does core.useReplaceRefs set anywhere. Config variables stay
allowed against the coordinator's first list: this container sets GIT_CONFIG_COUNT for every git call and `-c` is
the person's yes, and git and the guard read config alike; the one setting that makes them read differently,
core.useReplaceRefs, refuses from any source.

Not an object read: an index file that doesn't exist is written as the empty tree by git commit too, so the guard
judges the same empty tree; a gitlink's commit is not in the repository and holds no committed content.

Residual (pre-existing, round 6, for the CI re-scan story): the environment chooses the programs the hooks run
(`PATH`, or GIT_EXEC_PATH, which git puts first on the hook's PATH), so a stand-in `python3` or `git` judges the commit.
Like the hooks running from the working tree, local control of the session is out of the guard's reach.

Known limitation (fail-closed, round 7): when origin/main's tip holds a legacy 100664 subtree, `merge-tree` keeps it
while the index `git merge` writes reads it as 100644, so the trees never match and a clean merge of the tip that
brings main's landed QA-4, SEC or DB content is refused by the merge hook. Remedy: `git commit`, as the refusal says.
Likewise an index entry written by hand with mode 100664 is refused as disagreeing with its tree (`git reset`).
GIT_SSH and GIT_SSH_COMMAND are allowed; in a partial clone the guard's reads may lazy-fetch through the program
they name (fetched objects are hashed), which joins the residual of the environment choosing the hooks' programs.

Residual (pre-existing, the coordinator's final breaker, for a story of its own: the guard judging the commit object
in a reference-transaction hook): the window after the pre-commit, where something that runs later in the commit (an
editor or status run, a process in the background) can change the index git builds the commit from; and a deletion
judged against the first parent alone, joined with a later addition.

Known limitation (fail-closed, round 8): the guard's git calls fetch nothing (GIT_NO_LAZY_FETCH), so in a partial
clone a commit whose index, HEAD or origin/main names an object that isn't local is refused, where git alone would
fetch it. Remedy: fetch the missing objects (`git fetch --refetch origin`, or commit from a full clone), then commit.

Residual (round 8, git merge runs the same first): the merge hook's `git merge-tree` runs the merge drivers and clean
filters the repository configures; their names are arbitrary, so no pin covers them.

Known limitation (round 9): GIT_NO_LAZY_FETCH is read by git 2.44 and later (and the security releases 2.39.4 to
2.43.4); an older git ignores it, and the guard's reads in a partial clone lazy-fetch as main's did. A command-line
`--no-lazy-fetch` would refuse every commit on those gits, so it is not used.

Residual (pre-existing, round 9, for the CI re-scan story): with gitleaks installed, the guard runs it, and gitleaks
runs its own git diff, which the guard's pins and `--no-textconv` don't reach: a fsmonitor or textconv program the
repository names runs there (main's guard runs more).

## User story
As the person who owns the project, I want the git pre-commit to judge the very tree git commits, read as git reads
it, so that no file name, index extension or sparse state lets a file past the per-file rules; and I want clean merges
judged too.

## Acceptance criteria
```gherkin
Scenario: [S1] Every staged name reaches the per-file rules as git commits it
  Given a staged file whose name git C-quotes, holds a line-separator character (path quoting on or off), or is no
    UTF-8 (under the C, POSIX and C.UTF-8 locales)
  When it holds a secret, is an .env file, changes an applied migration or adds a QA-4 pattern
  Then the pre-commit refuses it, naming the rule

Scenario: [S2] A file is read by its object id, not by a `:path` spelling
  Given a staged file named like an index stage (`0:x` … `3:x`) holding a secret or a QA-4 pattern, next to an
    innocent `x`
  Then the pre-commit refuses it
  And HEAD's copy of a file, missing or not hashing to its name, makes the comparison refuse, never pass
  And a copy that can't be read (over the size bound, not hashing to its name) counts as changed, never as absent

Scenario: [S3] What git commits is what is judged
  Given an index whose cached tree names content its entries don't (a secret, a pattern, an applied migration
    changed), or whose entries name content the cached tree doesn't
  Then the pre-commit refuses it, saying the index disagrees with the tree git would write
  And a path with an empty, `.`, `..` or `.git` component, which only a hand-written index holds, is refused
  And a tree object on either side, HEAD's or the one git writes, that doesn't hash to its name is refused
  And an intent-to-add entry, a commit with paths (`git commit <path>`) and `git commit -a` commit as before

Scenario: [S4] Sparse state hides nothing
  Given a sparse checkout, with and without a sparse index, and a staged addition outside the cone holding a secret,
    an .env file or a QA-4 pattern
  Then the pre-commit refuses it
  And an index whose sparse entries disagree with the tree it writes is refused

Scenario: [S5] A clean merge is judged by the pre-merge-commit hook
  Given the shipped pre-merge-commit hook
  When `git merge` commits a clean merge of a branch adding a secret, an .env file or a QA-4 pattern
  Then the merge is refused
  And a clean merge of origin/main's tip that brings main's own landed QA-4 strings commits (HARN-035)
  And a clean merge of anything else bringing them is refused, and the `git commit` it suggests is judged by the
    pre-commit (HARN-035)
```
The guard still only blocks or lets a commit through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| the committed-tree listing, reads by object id, the index check, sparse states, the pre-merge-commit hook | real git | tests/test_guard_commit_tree.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
the pre-commit's cost on this repo within twice main's, `Story: HARN-036` on the completing commit, its breaker rounds
recorded below.

## Result (2026-12-01)
The git pre-commit and the new pre-merge-commit hook judge the tree git will commit: `write-tree` on a copy of the
hook's index, walked through tree objects that hash to their names against HEAD's, every blob read by id and hashed,
names kept as bytes. An index whose entries disagree with that tree, a ref that resolves to anything unreadable, a
GIT_* variable outside the hooks' own, core.useReplaceRefs, replace refs or grafts, or a tree mode git never writes
refuse the commit; nothing missing reads as empty (the audit above). Clean merges are judged; HARN-035's exemption
holds there only for a clean merge of origin/main's tip. Cost on this repository about 0.25 s against main's 0.18 s.
Ten breaker rounds, seven past the cap by the coordinator's call: rounds 1 to 5 found ESC-600 to ESC-610, each fixed
toward stricter reads; round 6 found nothing getting through and two fail-closed regressions, fixed (ESC-611,
ESC-612); round 7 found two LOW fail-closed edges, left as known limitations; the coordinator's final breaker and
rounds 8 and 9 closed the programs the repository names in the guard's own calls and one more fail-closed regression
(ESC-613); round 10 is clean. Residuals for the CI re-scan story: hooks and guard run from the working tree; the environment chooses the
hooks' programs; a sparse cone without the hooks.

## Breaker rounds
- Round 1 · head 9571e6a29cd15028d2fcccda49955137e24bbc1e · 6 findings (3 fail-open in scope fixed, 3 residual or fail-closed) · fixed in the commit that records this round
  - MEDIUM, in scope, fail-open: HEAD's side of a comparison (the blob QA-4's added lines are diffed against, the
    approval table and corrections read as of HEAD) was read without checking it against its name; a missing or
    rewritten HEAD blob hid an addition. Both sides are now read through hashed objects, and a failed read or diff
    refuses. ESC-600. Probes: breaker1/p17_head_blob.sh, p18_head_state.sh.
  - LOW, in scope, fail-open: a hand-written index entry with a `..` (or empty, `.`, `.git`) component is committed
    as is, and the registry match normalized it onto an allowed file. Such paths are refused. ESC-601. Probe:
    breaker1/p15_dotdot.sh.
  - Fail-closed fixes: a HEAD tree that can't be listed says so; the merge hook's refusal names the person's yes.
  - Residual, reported to the coordinator: the hooks and the guard run from the working tree, so a merge brings the
    code that judges it (breaker1/p14_merge_brings_hook.sh); a sparse cone without the hooks leaves git none to run
    (p13_sparse_nohooks.sh). Both pre-existing, outside the guard's reach.
  - Residual, by definition: the merge hook's exemption rests on the tree, not the parent (p07_merge.sh).
  - Fail-closed, documented: cost on a 100,000-file repository (p09_large.sh), git older than 2.38.
  - Held: everyday commits (commit -a, paths, -o, amend, intent-to-add, initial and orphan, split index, index v4,
    untracked cache, skipHash, symlinks, submodules, worktrees, sha256), GIT_INDEX_FILE absolute or relative, 21 kinds
    of name under three locales with quoting on and off, cached tree spliced both ways, sparse with the hooks in the
    cone, merges (secret, .env, octopus, -s ours, pull, origin/main), config only diff would fail on.
- Round 2 · head 8afcd4650a0adb4e5a71e263219d6119ede1249b · 2 findings (fail-open, in scope) and a fail-closed edge · fixed in the commit that records this round
  - The breaker ran at ed33fd0, amended into this head with only the ESC numbers changed (ESC-523/524 to 600/601).
  - MEDIUM, in scope, fail-open, a regression against main: a state.toml over the size bound read as "no table", so a
    commit adding a large one with the approval table passed where HEAD had none (main failed closed by accident).
    An unreadable copy on either side now counts as changed. ESC-602. Probe: breaker2/p01_big_state.sh.
  - LOW, in scope, fail-open (main too): a new file whose staged blob doesn't hash to its name read as empty for
    QA-4, on a path the registry allows for SEC-1. It now refuses as unreadable. ESC-603. Probe:
    breaker2/p04_forged_new_blob.sh.
  - Fail-closed, documented: a clean merge of anything but origin/main's tip is judged whole, the person's yes
    included (round 1's p21_merge_allowtamper.sh).
  - Held: a forged HEAD tree, merges through the hook (octopus with a secret, a landed migration changed or deleted,
    the registry, a replace ref swapping origin/main's tip, origin/main with and without `-X theirs`), worktrees with
    a split index, mode-only changes, renames, `merge --continue`, a state.toml symlink (ledger.py reads no symlink).
  - Two rounds in a row with findings: reported to the coordinator before round 3.
- Round 3 · head a4444252e064e8e8667a6e7143b117841ba90189 · 2 findings (MEDIUM, fail-open, in scope, one cause) · fixed in the commit after this record, on the coordinator's call
  - MEDIUM, in scope, fail-open (main too): the tree listings read subtrees through `ls-tree -r`, which checks only
    the root tree against its name; a subtree rewritten in place made HEAD's side, or the written tree in the index
    check, list what the guard was meant to see. Probes: breaker3/p01_forged_head_subtree.sh,
    p06_cachetree_forged_subtree.py.
  - Out of this story's claims, pre-existing, for the coordinator's backlog: DB-1 on an addition at a path
    origin/main already has; QA-4 through a symlink into an exempt path; a QA-4 pattern split over an unchanged and
    an added line; `.ENV` on a case-insensitive disk (reasoned).
  - Held: the environment git gives the hooks; the merge hook under every strategy git commits by itself; T and
    gitlink transitions for each rule; the corrections append; the merge exemption bounded to the tip's hashed
    copies; a 70-state differential against main (no regression; two stricter verdicts).
  - Cap of 3 reached with findings: round 4 is the coordinator's call.
  - The fix (the coordinator's call, under Leo's standing authorization): both trees are walked through tree objects
    that hash to their names (HEAD's from its hashed commit object), one batch per level; a missing or forged object,
    a name twice or a name git never writes refuses. Every object the pre-commit reads is now checked against its
    name; `merge-tree` alone reads unchecked, and it only gates the merge hook's candidate, whose files are then
    checked through hashed objects. ESC-604. Past the cap: round 4, scoped to whether any object the guard reads, or
    any object git commits, can differ from what the guard judged.
- Round 4 · head dc4687e7066e04a1c454a19a72913f550dd09909 · past the cap, the coordinator's call · 2 MEDIUM fail-open in scope, 1 LOW fail-open, 1 LOW fail-closed · fixed in the commit after this record, on the coordinator's call (the no-fallback rule and its audit, above)
  - MEDIUM, in scope, fail-open: a HEAD commit object the guard couldn't read, while git still committed on it, read
    as a first commit, so changes against HEAD (DB-1, the person's files) went unseen. Probes:
    breaker4/p01_missing_head_replace.sh, p02_missing_head_replace_push.sh, p03_missing_head_person_files.sh.
  - MEDIUM, in scope, fail-open (main too): an origin/main tip commit object the guard couldn't read hashed switched
    DB-1 off. Probes: breaker4/p09_missing_tip_db1.sh, p09b_forged_tip_db1.sh.
  - LOW, in scope, fail-open: an amend takes its parents as git parses them, replace refs included, while the guard
    judges against HEAD. Probe: breaker4/p06_amend_replace_parent.sh.
  - LOW, in scope, fail-closed: the blob diff without `--` failed on a file named like an object id. Probe:
    breaker4/p05_diff_oid_named_file.sh.
  - Out of scope, for the coordinator's backlog: a merge resolved by hand is judged against its first parent only
    (breaker4/p07_merge_drops_main_file.sh).
  - Held: the committed tree is the judged tree (commit as is, -a, -i, -o, --amend, merge); tree parsing; packed and
    loose duplicates; alternates; merge-tree as a gate; symbolic refs and worktrees.
  - Past the cap: round 5 run by the coordinator's call, scoped to the no-fallback rule and replace/graft handling.
- Round 5 · head 9448d346647e3faedb7becbe855a61f2315ee519 · past the cap, the coordinator's call · 2 MEDIUM fail-open in scope (one a regression against main), 1 LOW fail-open, 2 fail-closed nits · fixed in the commit after this record, on the coordinator's call (the environment allowlist, the five tree modes, a broken origin/main ref)
  - MEDIUM, in scope, fail-open: replace refs under a base the guard's listing didn't match (git matches the base as
    a raw prefix) were honoured by git and unseen by the guard. Probe: breaker5/p01_replace_base_noslash.sh.
  - MEDIUM, in scope, fail-open, a regression against main: the tree walk read a directory only under one spelling of
    its mode, while git reads modes by their type bits; a tree with another spelling read as a file on one side and
    as absent on the other, and DB-1 or the person's files went unseen. Probes: breaker5/p05_zero_padded_tree.sh,
    p05b_main.sh, p06_zero_padded_head_only.sh.
  - LOW, in scope by the letter: an origin/main ref that exists but can't be read resolved as no ref. Probe:
    breaker5/p04_ref_forms.sh.
  - Fail-closed nits: replace refs refused while git is told to read none in two spellings (p03_honest.sh).
  - Held: commit-graph disagreeing with objects, HEAD and origin/main forms, relative graft file, namespaces and
    per-worktree refs, partial clones, shallow clones (honest commits and amends pass), size bounds, error exits.
  - Past the cap: round 6 run by the coordinator's call. Its stopping rule: fail-open issues that exist on main too
    (local repository or object tampering, no regression) become residuals for the CI re-scan story and the story
    closes; a regression or anything in this story's new code that gets through is fixed and reported.
- Round 6 · head acb82e941eb3cc747aa1f5ae4e77a8979d28786c · past the cap, the coordinator's call, with its stopping rule (it began at 013ce7f) · nothing gets through; 2 fail-closed regressions against main, fixed; 1 pre-existing residual · round 7 checks the fix
  - Fail-closed, a regression: the environment allowlist refused variables git itself gives a commit made from
    `rebase --exec`, and common transport and merge-message variables. They are allowed. ESC-611. Probes:
    breaker6/p04_hook_env.sh, p05_rebase_exec.sh.
  - Fail-closed, a regression: a HEAD tree holding the legacy regular-file mode 100664 refused every commit; it reads
    as git reads it. ESC-612. Probe: breaker6/p07_legacy_mode.sh.
  - Residual, pre-existing (main too): the environment chooses the programs the hooks run. For the CI re-scan story.
    Probe: breaker6/p03_exec_path.sh.
  - The coordinator's question, answered: no config from any source (GIT_CONFIG_COUNT, `-c`, global, system, repo,
    includes) changes what the guard's git calls return against what git commits, on git 2.43: write-tree, ls-files,
    cat-file (every body hashed), the pinned blob diff (a driver's algorithm can only choose which of two identical
    lines is added), rev-parse, for-each-ref, merge-tree (a gate only), config.
  - Held: the tree walk and the index check, gitlinks and symlinks as the person's files, a relative index or git dir
    from a subdirectory, broken refs, the merge hook's gate, an everyday differential against main, cost.
- Round 7 · head 22f6ae837ad410ecaabcfe2678ecf7615f7aed23 · nothing gets through; 2 LOW fail-closed edges, known limitations (no fix) · past the cap, the coordinator's call, scoped to round 6's fix
  - LOW, fail-closed, new code: the merge hook's gate compares tree ids, and a legacy 100664 subtree at origin/main's
    tip keeps its mode in merge-tree but not in the index git merge writes; the remedy `git commit` passes. Probes:
    breaker7/p03_merge_legacy.sh, p03b_merge_control.sh, p04_merge_hook_legacy_diag.sh.
  - LOW, fail-closed, a hand-made index only: an index entry with mode 100664 reads as disagreeing with its tree.
    Probe: breaker7/p02_index_raw_100664.sh.
  - Info: in a partial clone the guard's reads lazy-fetch through GIT_SSH or GIT_SSH_COMMAND (hashed objects; the
    residual of the environment choosing the hooks' programs). Probe: breaker7/p06_partial_clone_ssh.sh.
  - Held: the seven newly allowed variables (adversarial values), merge verbosity and autoedit, rebase --exec, 100664
    in HEAD for each rule and for the person's files, the merge exemption's equality checks, the template copy.
  - Under the coordinator's stopping rule (LOW-only, nothing gets through) the story closes. The last round is not
    clean, so it waits on a person's Decision line (risky.toml's deciders) to clear the ledger's warning.
  - After this round, the coordinator's final cold breaker on the pull request (head 33a3432): no regression and no gap in this story's
    new code; two small items in scope, both fixed toward stricter reads (the coordinator's call, under Leo's standing
    authorization): a repository-configured fsmonitor program ran during the guard's own index reads (now pinned off,
    with the untracked cache, on every git call of the hook paths), and GIT_CONFIG could narrow the guard's config
    reads (now removed from its environment). Out of this story, recorded as residuals above: the window after the
    pre-commit, and a deletion joined with a later addition.
- Round 8 · head f8982d75b6d3605137bd4cc5b36bf511406427eb · 3 LOW (a program the repository names could still run; no verdict changed, no regression) · fixed in the commit after this record, on the coordinator's call · past the cap, scoped to the final breaker's two fixes
  - LOW, new code: GIT_CONFIG_PARAMETERS (a person's or an alias's `-c`) applies after GIT_CONFIG_COUNT, so the pins
    could be overridden. They are on each git call's command line now. Probes: breaker8/p01_precedence.sh,
    p02_alias_param_overrides_pin.sh.
  - LOW, pre-existing: in a partial clone the guard's reads fetched through a transport the repository names. They
    fetch nothing now (a known limitation above). Probe: breaker8/p03_partial_clone_repo_ssh.sh.
  - LOW, recorded as a residual (git merge runs the same first): merge-tree runs the repository's merge drivers and
    filters. Probes: breaker8/p07_merge_driver_in_merge_tree.sh, p08_renormalize_filter_merge_tree.sh.
  - Held: the pins reach every git call; GIT_CONFIG_COUNT forms; dropping GIT_CONFIG changes no verdict for the
    worse; no honest commit or merge regressed against main.
- Round 9 · head 059b7faaa47cd8d0e4f49eb08e313e4bd70ea8f6 · the change clean; next to it 1 LOW fail-closed regression against main (fixed), 1 LOW pre-existing (a residual), 1 limitation of the mechanism (a known limitation) · past the cap, scoped to round 8's fix
  - The change held: the command-line pins against every earlier config source (repository config, include files,
    GIT_CONFIG_COUNT, a person's or an alias's `-c`, --config-env); merge paths; no lazy fetch through a transport the
    repository names; an honest differential against main on five setups; INV-002. Probes:
    breaker9/p01_pins_precedence.sh, p02_merge_paths.sh, p04_partial_clone_transport.sh, p06_honest_differential.sh,
    p07_inv002_env_edges.sh.
  - LOW, fail-closed, a regression against main (round 5's allowlist): a person exporting GIT_NO_LAZY_FETCH had every
    commit refused, though the guard reads with it too. It is allowed (the coordinator's call). ESC-613. Probe:
    breaker9/p08_person_no_lazy_fetch.sh.
  - LOW, pre-existing: gitleaks' own git call (a residual above). Probe: breaker9/p03_gitleaks_child_git.sh.
  - Info: older gits ignore GIT_NO_LAZY_FETCH (a known limitation above). Probe: breaker9/p05_lazy_fetch_env_support.sh.
- Round 10 · head 5138c69bc30ba63d928057b506e6aa757b6be31c · clean
  - Scoped to the one line round 9's fix adds (GIT_NO_LAZY_FETCH allowed). Held, at every value git parses (unset, 0,
    empty, 1, true, garbage): partial clones with staged blobs only the promisor has, the merge hook in a partial
    clone (merge-tree and merge-base), a cache-tree written over missing blobs, and honest commits and merges in a full
    clone, all as on main or stricter. Probes: breaker10/p01_value_parsing.sh to p05_honest_full_clone.sh.
  - The story closes again on this round: every change since the first close is reached by its head.
