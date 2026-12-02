+++
id = "HARN-034"
epic = "HARN"
title = "The guard sees Claude Code's settings replaced, not only edited"
wave = 37
depends_on = ["HARN-032"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard.py", "tests/test_guard_settings.py", "scripts/unit_shard.py", ".github/workflows/ci.yml", "tests/test_scripts.py", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-034-guard-sees-settings-replaced.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
Found by the coordinator's final cold breaker on HARN-032, pre-existing on main. HARN-032 judges Claude Code's
settings as the whole file an Edit or Write leaves, and refuses a shell write that names a settings file. Claude Code's
settings decide whether Keelokit's plugin, and so the guard, runs at all; what still reached them:

1. Shell commands that put another settings file in place without naming a write the guard reads: git commands that
   restore files from another commit, and moving, linking or copying a whole directory over `.claude/`.
2. Settings files by other names: a different letter case on a case-insensitive disk (macOS, Windows), and settings
   files Claude Code reads that the guard didn't know.
3. A Write or Edit of the settings that drops or renames the plugin's enabled entry, which turns the guard off.
4. Settings text that Python's reader takes but Claude Code's strict JSON reader rejects (Claude Code then drops the
   whole file, the plugin's entry with it) was judged as valid.
5. The Bash check of the program search path read the variable's name in one case only (Windows reads it in any case,
   and zsh ties `path` to PATH). Names are now read in any case, so a `for path in …` loop on a line that runs git's
   hooks is refused too.

What Claude Code reads (its settings docs, 2026-11-30), and what this story covers:
- In scope, in the project: `.claude/settings.json` and `.claude/settings.local.json`, in any letter case, and the
  `.claude` directory as a whole (by name, also another project's once the shell may be elsewhere, or through a link).
- In scope when a command or tool names them: the user's `~/.claude/settings.json` (and `settings.local.json` beside
  it), `$CLAUDE_CONFIG_DIR/settings.json`, and the managed `managed-settings.json` with its `managed-settings.d/*.json`
  drop-ins, wherever they are. They live outside the repository; writing them needs the account or root anyway.
- Out of scope: managed settings delivered by the OS (profiles, the registry) or by the server; `~/.claude.json`, which
  holds no hooks or plugins.

Does NOT do: chase further shell spellings of a path (HARN-032's residual); read what an archive or a patch contains;
judge whole-tree git operations.

Residuals (accepted; the guard is a speed bump, not a sandbox, consistent with HARN-003 and HARN-032; backstop: a
person's review of `.claude/` and `.keelokit/` before they reach the trunk, CODEOWNERS and branch protection):
- Whole-tree git operations that bring another commit's settings: switching branches, merging, resetting, rebasing,
  `stash pop`, `read-tree`, a sparse checkout, `checkout-index --all`, `git rm` or `git clean` of the whole tree, a
  restore from the index that an index-only command staged first.
- Archives and patches whose contents hold settings (archive and patch tools).
- Further spellings of a path (expansions, brace lists, a `cd` the guard can't follow, a search that deletes what it
  finds), Windows-only aliases of a name (short 8.3 names, trailing dots, streams), and a script the agent wrote and
  runs by name, inline interpreter code among them.
- Paths a command reads from its input, and a setting of the search path made through an array subscript (round 1).
- Comment and heredoc quoting, and backslash-newline continuations, are not read the way bash reads them (round
  10; the coordinator moved this class, which the whole guard shares, to its own story on shell-faithful lexing).
- A settings file Claude Code reads in a subdirectory the session was started in, reached by a path that names
  neither `.claude` nor a link to it.
- Inline git config (rounds 20 to 31; the guard's command-line reading is a best-effort layer, the pre-commit hook and
  the CI re-scan are the backstop): git or its config reached through another program's own reading of its
  arguments (an interpreter's code, a program's own pattern matching, xargs' or find's substitution, a search path or
  a copy of git set up for a later command) where main allows the same line; config files named through git's config
  environment or written by git config (HARN-032's, the coordinator's backlog).

Known limitations and follow-ups:
- LOW, fail-closed (round 32): the inline-config key list is strict, so keys main let through that can't run a
  program (advice.*, commit.gpgsign, rebase.autosquash, merge.ff, fetch.prune, diff.noprefix, core.editor naming an
  editor other than vi or vim) are refused, as are echo or printf strings that mention an unlisted inline setting
  (the documented over-block). A later story may widen the list with keys that cannot run programs.

The shell rule (since round 5, the coordinator's call: every round found an option spelling that defeated a parser
of cp's, git's or a wrapper's options, so the guard no longer parses them):
- A writer, remover or git found at any word of a segment is judged from there, whatever runs it (sudo, time, exec,
  a multi-call binary, any wrapper with any options; round 6).
  A word with a shell character glued to it (`)`, a redirection) is read with its pieces as well (round 7).
  `${…}` and `$(…)` stay whole (and the word is read with them emptied too), a long magic pathspec is split after
  its magic, braces are expanded (past a cap of 64 words, or when the guard can't expand them, refused) and the
  directory stack (`~+`, `~0`, `~-`) reads as the current directory (rounds 8 and 9). A writer, remover or git
  work-tree command whose segment holds bash's `$'…'` or `$"…"` quoting is refused (round 9), and so is that quoting
  anywhere in a command word: the first word after assignments, reserved words and openers, any word after a
  command runner, git's options or subcommand (rounds 10 and 11; a `$` closing a quoted pattern is no such quoting).
  Braces are read as written and as bash expands them, empty words dropped (bash doesn't expand them in quotes),
  and a brace at or before git's subcommand is refused; the command is also read with its substitutions removed
  (rounds 11 and 12). A `cd`
  counts however it is spelled (quoted, escaped, behind builtin or command, made by braces, glued to shell
  characters; popd too; env's chdir option abbreviated or clustered), a backtick substitution is emptied like
  `$(…)`, `~user` reads as a home and a positional parameter as one character (round 10).
- A copy, move, link or install (cp, mv, ln, install, rsync, scp, ditto and their GNU, multi-call and GNOME
  spellings) that mentions a `.claude`, a settings file or a settings directory in any word after it, an option's
  value included, is refused, whichever word is the destination.
- A contents copy (`dir/.`, `dir/..`, rsync's `dir/`, -T, ditto) or an rsync --delete into the project's root or the
  home is refused once the shell may be elsewhere, after an earlier writer or remover on the line, or unless every
  source is an existing directory with no `.claude` now. The root counts as the destination after the first operand
  or as an option's value; a copy from the root (a deploy) is none into it.
- `git clean` is refused when it can remove ignored files (`-x` or `-X` in any cluster, an exclude pattern holding
  `!`, config set before it), names a settings path, or can run anywhere but the root (`-C`, `--work-tree`,
  `--git-dir`, `env -C`, a `cd` or `pushd` earlier on the line or in a subshell). No dry run is read. A git command
  given an alias for itself (`-c alias.…`, git's config environment) is refused.
- Once a line moves the shell (`cd`, `pushd`, `env -C`), a word that may give a settings file on its own (joined to
  shell characters, as `of=`, or a name starting like one) after a git work-tree command, a copy, move, removal or
  write is refused.
- Intended over-blocks: copying `.claude` elsewhere or anything into it (`cp agent.md .claude/`), a copy whose source
  path merely mentions `.claude`, a dry run `git clean -nx`, any `git clean -x`, `git clean` after a `cd`, a file
  named `settings…` written after a `cd`, a contents copy after a `cd` or after another writer on the line, an
  option's value in its own word among a contents copy's operands into the root (`--exclude node_modules ./ dest`),
  any word `rm` followed by a settings path (`echo rm .claude`).
  A git checkout, restore, rm, stash or clean with any redirect on the same segment is refused; drop the redirect
  (round 8; lifting it needs a shell-faithful lexer, its own story).
  `$'…'` or `$"…"` quoting on a guarded command or where a command is named, braces past the cap
  (`log.{1..100}`) or that the guard can't expand (holding a quote or an escape, nested) on a writer, remover or git
  work-tree command, a directory-stack tilde (`~1`) read as the current directory, and `~user` read as a home
  (rounds 9 and 10); a contents copy into the root or the home from a path holding braces (round 12).
- Residual (HARN-032's, the same class): a git alias kept in a config file hides the subcommand.

## User story
As the person who owns the project, I want the guard to refuse what replaces Claude Code's settings, not only what
edits them, so that an agent can't switch Keelokit's plugin off by putting another settings file in place.

## Acceptance criteria
```gherkin
Scenario: [S1] No shell route puts other settings in place
  When a shell command restores a settings file or `.claude` from another commit (git checkout <commit> -- …, git
    restore --source …, a path that covers `.claude`), or removes, moves, links or copies a directory over `.claude`
  Then the Claude hook refuses it
  And reading the settings, restoring other files, and ordinary moves, links and copies that mention no `.claude`
    pass (the shell rule's intended over-blocks below aside)

Scenario: [S2] Settings by any name Claude Code reads
  When a shell command or a tool writes a settings file in another letter case, the user's settings, the path the
    config directory variable names, or a managed settings file or drop-in
  Then it is judged as Claude Code's settings (refused from the shell; judged as the whole file by Edit and Write)

Scenario: [S3] The plugin's entry stays
  Given settings that enable Keelokit's plugin
  When a Write or Edit removes, renames or disables that entry, or changes the marketplace entry it comes from
  Then the Claude hook refuses it
  And other edits of the file pass

Scenario: [S4] Settings are read as Claude Code reads them
  Given settings that Claude Code reads
  When a Write or Edit leaves text that strict JSON rejects (NaN, Infinity, comments, a trailing comma)
  Then the Claude hook refuses it, as a change it can't read
  And a file that was already unreadable can still be fixed

Scenario: [S5] The search path in any case
  When a git command that runs the project's hooks gets the program search path set under another letter case
  Then the Claude hook refuses it, as it refuses PATH
  And appending to it passes
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| the shell routes to `.claude` and its settings | unit | tests/test_guard_settings.py (SettingsReplacedTest) |
| the settings names and the plugin entry, strict JSON | unit | tests/test_guard_settings.py (SettingsReplacedTest) |
| the search path's name in any case | unit | tests/test_guard_settings.py (SettingsReplacedTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-034` on the completing commit, its breaker rounds recorded below.

## Result (2026-11-30)
Claude Code's settings are protected against replacement, not only edits. A Write or Edit may not drop the keelokit
plugin's entry or its marketplace, and the settings are read as Claude Code reads them (strict JSON; unreadable text
counts as a change). Settings files count in any case and by every path Claude Code reads that a command can name.
The shell rule refuses removing, moving, linking or copying over a settings directory, restoring `.claude` or its
settings from another commit, and the other routes listed under "The shell rule", by conservative token rules rather
than option parsing (the coordinator's call after round 5), with their intended over-blocks listed. The search-path
check reads the variable's name in any case. Fourteen breaker rounds, eleven past the cap by the coordinator's calls;
rounds 7 to 14 each found something, fixed monotonically (round 6's root-copy rule, round 10's brace gate and round
11's quoting check narrowed by the coordinator's calls). Round 14 is the last round (coordinator's call): remaining
shell-reading gaps move to the guard lexer story, which starts next.

After the close: the closing commit's CI cancelled a unit shard at the job's 10-minute timeout (this story's tests
grew test_guard from 294 to 418 measured seconds and unbalanced the four-shard split). test_guard and
test_guard_corrections were re-measured and the table updated (four shards of about 472 seconds each); the timeout
is unchanged, by Keelokit's rule.
The rebalanced head's CI passed, but the shard holding test_doctor and test_ledger ran 9m50s (both run slower on CI
than on the measuring machine). The unit suite now runs in five shards (test_doctor, test_hooks and
test_first_commit re-measured too); the 10-minute timeout is unchanged. test_guard alone now outweighs a fair
share, so the balance test lets a shard that holds one module alone be the heaviest by that module only.

This story's tests moved from tests/test_guard.py to tests/test_guard_settings.py, unchanged (48 tests; 151 stay), so
that no single test file outweighs a CI shard; both re-measured (316 and 70 seconds).

Merged with main once HARN-001 (seven shards of at most six minutes each) and HARN-035 landed: the five-shard change
gives way to HARN-001's seven, with SECONDS re-measured for both stories (test_guard 307, test_guard_settings 70); this
story's escape entries renumbered ESC-523 to ESC-568, past main's.

Two follow-ups of the merge: HARN-001's guard tests let a git alias of a subcommand that writes no work tree pass
(`-c alias.c=commit`, and a bare `-c alias.c`), so the alias rule of round 6, which refused every inline alias, takes a
short allowlist instead: an inline alias passes only when its value, as the shell hands it to git, is one lowercase word
in {commit} (what HARN-001's tests set), or it has no value; any other value, and any alias set through git's config
environment or --config-env, is refused. A deliberate, minimal loosening to meet main's contract, the coordinator's
call after round 17 found a denylist reading git's quoting wrong. help.autocorrect set for the command is refused; inline config is read from every word of
the segment (a subcommand's `-c` naming such config, as grep's count or a message, is an intended over-block), and
once a git segment sets inline config, every word naming an alias or help.autocorrect is read as config; and a
segment running git with inline config is plain or refused: no redirection, expansion, escape (an escaped blank
excepted), glob, brace or comment anywhere in it, each setting's key letter-first and quote-free, its value unquoted or quoted whole in one
pair of matching quotes holding neither, a variable allowed only as the whole double-quoted value of a key in
VARIABLE_KEYS (user.name, user.email: what HARN-032's tests set), for git's config environment only with that key
named on the line or no pair named there (an over-block by design: such a line spelled any other way is refused);
and git is given inline only listed keys (SAFE_KEYS user.name, user.email, color.ui with any plain value; RUN_KEYS
core.editor as vi or vim and core.pager as cat; alias.* by the allowlist), whether by `-c` or `--config-env` among
git's own options (a `-c` after the subcommand is the subcommand's), git's config environment, or its parameters
variable read as git reads it; a key outside git's grammar is left to the later rules, since git runs nothing then; and the guard area of .keelokit/critical.toml lists test_guard_settings.py, so the moved tests
still run against the guard's mutants (MUT-1), kept by a test.

## Breaker rounds
- Round 1 · head 2f2b848129be0a56e02061945b8ded79d3c48067 · 11 findings (1 HIGH, 5 MEDIUM, 5 LOW): ESC-528 to ESC-534 · fixed in the commit that records this round
  - HIGH, in scope (a regression of this story's S5): the search path's own reference in an appended value was read
    in any case, so a value naming another, empty variable passed and put the current directory first. Only the
    assigned name is read in any case. Probe: /tmp/breaker1-HARN-034/probes/b.sh. ESC-528.
  - MEDIUM, in scope: pathspecs from a file after a lone commit, and pathspecs that only exclude, covered the settings.
    ESC-529.
  - MEDIUM, in scope: CLAUDE_CONFIG_DIR as written, a copy into a settings directory other than `.claude`; LOW: the
    managed drop-in directory, the long s in the user settings' path. ESC-530.
  - MEDIUM, in scope: a glob over the settings' names in rm, mv, cp, ln. ESC-531.
  - MEDIUM and LOW, in scope: rsync's removal options, `git clean` naming the settings, other copiers and removers,
    `timeout` and busybox. ESC-532.
  - LOW, over-blocking (a regression against main): another project's `.claude` with no `cd` on the line, a
    directory copied into `.claude`. ESC-533.
  - LOW (blocked by the plugin's time bound, never let through): mv's sources expanded as globs. ESC-534.
  - Residual (a Bash-check spelling, older than this story): an array subscript sets the search path.
    Not tested by the breaker: keys only managed settings honour (they do nothing in a project's file).
  - Held: checkout and restore from a commit in every spelling tried, moves, links, copies and removals over `.claude`
    with every option tried, case variants and the user's and managed files, the plugin entry and marketplace, strict
    JSON (NaN, comments, trailing commas, a byte-order mark, control characters), the search path's name in any case,
    INV-002, no regressions on reads and ordinary commands.
- Round 2 · head 128c64752d0a39cffce5c31d4a892c35b90a037c · 9 findings (5 HIGH, 2 MEDIUM, 1 LOW–MEDIUM, 1 LOW): ESC-535 to ESC-539 · fixed in the commit that records this round, the LOW a residual
  - HIGH, in scope (INV-002): a copy into `.claude/` from directories of very many entries ran past the hook's time
    limit. Read by name now, never listed. Probe: /tmp/breaker2-HARN-034/probes/timeout_cmd.txt. ESC-535.
  - HIGH ×2, in scope: copy destinations attached to -t, an abbreviated --target-directory, an option's value after
    the last operand. Probe: /tmp/breaker2-HARN-034/probes/findings.txt. ESC-536.
  - HIGH ×2 and LOW–MEDIUM, in scope: an abbreviated --source, short pathspec magic after `:/`, `git clean`
    pathspecs that cover the settings. ESC-537.
  - MEDIUM, in scope: a contents copy into the root from a source the line prepared first. ESC-538.
  - MEDIUM, older than this story: `dd of=` naming the settings. ESC-539.
  - LOW, residual (an expansion, older than this story): an appended entry that expands empty leaves the current
    directory last on the search path.
  - Held: other names (case variants, the user's, CLAUDE_CONFIG_DIR's, managed files and drop-ins), every Write and
    Edit of the plugin entry, marketplace and strict JSON tried, the search path in any case and round 1's fix, no
    crashes, no over-blocking against main on about 80 ordinary commands beyond the intended differences.
- Round 3 · head d0845ee220061bb7b9eef1833fa43e2969decaed · 10 findings (3 HIGH, 3 MEDIUM, 1 LOW–MEDIUM, 3 LOW): ESC-540 to ESC-544 · fixed in the commit that records this round, one MEDIUM a residual
  - HIGH, in scope (a regression of round 2's option reading; main let it through too): a value attached to another
    short option read as -t. Probe: /tmp/breaker3-HARN-034/probes/findings.txt. ESC-540.
  - HIGH ×2, in scope (older than this story): `git rm` pathspecs by glob or magic, and `git -C` for rm, mv and
    stash; LOW: a `git clean` dry run was refused. ESC-541.
  - MEDIUM ×2 and LOW, in scope: a copy that lands a `.claude` in the home, rsync -R through `.claude`, gio and
    trash-put. ESC-542.
  - LOW–MEDIUM, in scope: the marketplace named by the plugin's `@` entry. Probe: probes/c2.jsonl. ESC-543.
  - LOW (blocked by the plugin's time bound, never let through): many operands after options, quadratic. Probe:
    probes/e2_*.jsonl. ESC-544.
  - MEDIUM, residual (a whole-tree operation, now named under Residuals; the coordinator accepted it): a sparse
    checkout can leave `.claude` out of the work tree.
  - Held: checkout and restore in every spelling tried, clean's pathspecs, copy options after rounds 1 and 2, other
    names, every Write and Edit of the entry, marketplace and strict JSON, the search path in any case, no crashes,
    no over-blocking against main on about 150 commands beyond the intended differences.
  - Cap of 3 reached with these fixes unverified by a fresh round: another round is the coordinator's call.
  - Past the cap: round 4 run by the coordinator's call (2026-11-30), scoped to the story's contract as written and
    round 3's fixes; a new spelling inside an accepted residual category is a note, a bypass that also passes on main
    outside the story's routes goes to the backlog. The coordinator accepted the sparse checkout as a whole-tree
    residual.
- Round 4 · head e6625ffb9c5004c110cbf90549d4e94033ed42af · 5 findings in scope (1 HIGH, 2 MEDIUM, 1 LOW–MEDIUM, 1 LOW): ESC-545 to ESC-547 · fixed in the commit that records this round
  - HIGH, in scope (a route this story blocks; main had no such check): a decoy target after `--` hid a copy's real
    destination. Probe: /tmp/breaker4-HARN-034/probes/i.txt. ESC-545.
  - MEDIUM, in scope (round 3's dry-run fix): a dry-run letter given as another option's value. Probes: probes/a.txt,
    probes/l.txt. ESC-545.
  - MEDIUM, in scope (round 3's `-C`): `git clean` run inside a settings directory. Probe: probes/d.txt. ESC-546.
  - LOW–MEDIUM and LOW, in scope (round 1's lists): rsync's older removal option, multi-call tool binaries.
    Probes: probes/c.txt, probes/a.txt. ESC-547.
  - Backlog (older than this story, other tools; the coordinator logs it): further tools that write or move a file
    they name.
  - Notes (inside residual categories): Windows-only name aliases, exclusion-only pathspecs of whole-tree commands,
    mounts and permissions (outside the contract), a strict-JSON file that breaks Claude Code's schema (outside S4).
  - Held: round 3's option clusters, copies into the home, rsync -R, gio and trash, git's pathspecs from `-C`, other
    names, the plugin entry and marketplace, strict JSON, the search path in any case, linear time, no false blocks
    on about 55 ordinary commands against main.
- Round 5 · head 16b538176c8e4ef3dad9884ee7c9cc4e97b59c2e · 4 findings (1 HIGH, 1 MEDIUM–HIGH, 1 MEDIUM, 1 LOW): ESC-548, ESC-549 · fixed in the commit that records this round, by the shell rule above
  - Narrow, on round 4's fixes; the coordinator's call past the cap, as was the way of fixing: conservative token
    rules instead of option parsing, their over-blocks accepted.
  - HIGH, a regression of round 4's fix (e6625ff refused these): a `--` given as another option's value ended the
    copy's options. Probe: /tmp/breaker5-HARN-034/probes/findings.txt. ESC-548.
  - MEDIUM, MEDIUM–HIGH and LOW, in scope (round 4's fixes): `git clean` option spellings that defeated the dry-run
    read, a clean whose base was set otherwise than by `-C`, a multi-call binary's program option. ESC-549.
  - Notes: a subdirectory's or another project's `.claude` (Residuals), a whole-tree rsync removal.
  - Held: plain `--` in every copier, `-e`/`--exclude` values, `-C` in every form tried, rsync's older removal option,
    the wrappers named directly, no regressions on ordinary commands, no crashes or timeouts.
- Round 6 · head aced556b31b747b9133d193f7a6fcb6c0afe8a35 · 8 findings (1 HIGH, 6 MEDIUM, 1 LOW–MEDIUM): ESC-550 to ESC-553 · fixed in the commit that records this round, by the shell rule above
  - Past the cap by the coordinator's call, against the token rules.
  - HIGH and MEDIUM, in scope: wrapper options read wrongly (a flag taken for a value hid the command), wrappers not
    listed. Writers, removers and git are now found at any word. Probe: /tmp/breaker6-HARN-034/probes/a.txt. ESC-550.
  - MEDIUM ×2, in scope: a contents copy into the directory a `cd` moved to, a source changed earlier on the line,
    contents spellings other than `/.`. Probes: probes/a.txt, probes/e.txt. ESC-551.
  - MEDIUM, in scope: a settings name joined to shell characters or given as `of=` after a `cd`. Probes:
    probes/j.txt, probes/k.txt. ESC-551.
  - MEDIUM ×2, in scope: `git clean` un-ignoring through an exclude pattern or config, an alias set on the line.
    Probes: probes/b.txt, probes/c.txt. ESC-552.
  - LOW–MEDIUM, a false block against main: copies from the root (a deploy). Probe: probes/h.txt. ESC-553.
  - Notes: a search that deletes, a remote destination, a glob of a `.claude`, an unreadable new managed file (Claude
    Code drops it), linear time well under the bound.
- Round 7 · head 1b0903b1454a5c91df5d1bbcacd19bc89e6fd770 · 1 finding (HIGH): ESC-554 · fixed in the commit that records this round
  - Past the cap by the coordinator's call, looking hardest at round 6's loosening of the root-copy rule (held: a
    root dressed as a first operand, a remote-looking or drive-looking path, `--`, `-t` and option values).
  - HIGH, in scope: a subshell's `)` or a redirection glued to the last word hid it from the root, removal and
    pathspec checks. Each such word is now read with its pieces as well, a monotonic fix. Probe:
    /tmp/breaker7-HARN-034/g.sh. ESC-554.
  - Notes: whole-tree clean from the top, globs after a `cd`, indirection (Residuals).
- Round 8 · head 59241bb0e4d7896180b390405ddcbe6dd6f2aa03 · 5 findings (1 HIGH, 1 MEDIUM–HIGH, 2 MEDIUM, 1 LOW): ESC-555, ESC-556 · fixed in the commit that records this round, one MEDIUM an intended over-block
  - Narrow, on round 7's fix. Rounds 7 and 8 both had findings, so the coordinator chose the way: monotonic readings,
    no shell lexer (logged as its own story).
  - HIGH and MEDIUM–HIGH, in scope (gaps in round 7's fix): glue after a long magic pathspec, `${PWD}`/`$(pwd)`
    split apart. Probe: /tmp/breaker8-HARN-034/findings.sh. ESC-555.
  - LOW, a regression of round 7's fix: a redirect piece flipped the rm and stash value-skip; the skip is gone.
    ESC-555.
  - MEDIUM, older than this story: ANSI-C quoting, brace expansion and `~+` not read. ESC-556.
  - MEDIUM, a false block from round 7's fix (git work-tree commands with a redirect): an intended over-block by the
    coordinator's call, kept by a test.
  - Notes: about 2.4 times slower than round 7's head on glue-heavy lines, still linear.
- Round 9 · head 0e87cabc7a7f897b2f0f2e319d0cc6a5bb450322 · 6 findings (3 HIGH, 2 MEDIUM, 1 LOW–MEDIUM): ESC-557 to ESC-559 · fixed in the commit that records this round
  - Narrow, on round 8's readings; monotonic fixes by the coordinator's standing rule.
  - HIGH, a regression of round 8 (its decoding missed bash's short escapes), and HIGH, older: `$'…'` quotes misled
    the segment split. No decoding now: `$'…'` on a guarded command is refused. LOW–MEDIUM, a false block from the
    decoding (a NUL crashed the guard), gone with it. Probe: /tmp/breaker9-HARN-034/findings.txt. ESC-557.
  - HIGH, older: a brace nested inside another stopped the outer one expanding; braces the guard can't expand are
    refused. ESC-558.
  - MEDIUM ×2: the directory stack's other tildes; an expansion glued before a name (a regression of round 8's
    keeping expansions whole). ESC-559.
  - Notes: a recursion limit on about a thousand brace groups blocks (never lets through); variables with defaults
    (Residuals).
- Round 10 · head c41481778ba0bc31fae68d4cde4a97d4ce5ec261 · 8 findings (3 HIGH, 1 MEDIUM–HIGH, 2 MEDIUM, 1 LOW–MEDIUM, 1 LOW): ESC-560 to ESC-562 · six fixed in the commit that records this round, two moved to their own story
  - Narrow, on round 9's fixes. Rounds 9 and 10 both had findings, so the coordinator chose: monotonic fixes, one
    scoped loosening, and the lexing class moved out.
  - HIGH, a regression of round 9: bash's quoting where a command is named. ESC-560.
  - MEDIUM–HIGH: a `cd` spelled with quotes, an escape or a wrapper. ESC-560.
  - MEDIUM ×2 and LOW–MEDIUM: a backtick substitution inside a name, a brace holding a quote and a blank, `~user`,
    a positional parameter read as a longer name. ESC-561.
  - LOW, a false block from round 9 (read-only git commands with nested braces in quotes): the can't-expand test is
    gated to commands that write the work tree, the coordinator's call. ESC-562.
  - HIGH ×2, older and on main too, moved by the coordinator to the story on shell-faithful lexing (Residuals):
    comment and heredoc quoting, and backslash-newline continuations, are not read the way bash reads them.
  - Notes: the can't-expand test is quadratic on a word of thousands of braces (blocked by the plugin's bound, never
    let through).
- Round 11 · head 2454d981305b6e1d4aacf437b0d8a89a8d3fb643 · 4 findings (2 HIGH, 1 MEDIUM, 1 LOW–MEDIUM): ESC-563 to ESC-565 · fixed in the commit that records this round
  - Narrow, on round 10's fixes, the gate of the can't-expand brace test above all.
  - HIGH, in scope: a brace in git's subcommand slot hid the subcommand, which also undid that gate. Probe:
    /tmp/breaker11-HARN-034/findings.txt. ESC-563.
  - HIGH, a gap in round 10's quoting check: bash's quoting in a command word after assignments, reserved words or
    openers, behind runners not listed; concatenated into the word too (the coordinator's tightening). ESC-564.
  - MEDIUM, older: a substitution holding a blank or `;` inside a name. ESC-565.
  - LOW–MEDIUM, a false block from round 10 (a `$` closing a quoted pattern read as quoting): only quoting outside
    other quotes counts, the coordinator's call. ESC-564.
  - Notes: a quadratic on a pathological line of git options, older than round 10; variables in git's subcommand slot
    (Residuals).
- Round 12 · head 2deb183949c80db64467c090dc0c6c4a3c7b33c8 · 1 finding (MEDIUM): ESC-566 · fixed in the commit that records this round
  - Narrow, on round 11's fixes. Rounds 11 and 12 both had findings; the coordinator chose the fix and a last round.
  - MEDIUM, a regression of round 11: the word as written was dropped once its braces expanded, but bash doesn't
    expand braces in quotes, so a directory named with braces and holding a `.claude` was copied into the root
    unseen. The word is read as written too. Probe: /tmp/breaker12-HARN-034/probes/FINDING_brace_drop.txt. ESC-566.
  - Held: bash's quoting in about fifteen command-word forms, the substitution reading, no regressions on 251 earlier
    test commands, no crash on 306 fuzzed lines.
- Round 13 · head 1b1a0b5ae3f4e5b65de402d2e175ce58d2527cc3 · 1 finding (HIGH): ESC-567 · fixed in the commit that records this round
  - Narrow and the coordinator's last for this story: the brace and quote interplay, and a regression sweep.
  - HIGH, older than round 12: braces that expand to a `cd` or `pushd` (an empty alternative dropped) moved the
    shell unseen, so a settings name after it passed. The move is also read from brace expansions. Probe:
    /tmp/breaker13-HARN-034/FINDING_brace_cd.txt. ESC-567.
  - Held: quoted, escaped, nested and sequence braces, partly quoted words, braces in git's options and subcommand
    slot and env's, contents copies from brace paths, `git clean` and stash and rm pathspecs with braces. The sweep of
    every hook call in this story's tests against rounds 11 and 12 and main found no regression (only round 11's
    intended un-blocking of a `$` closing a quoted pattern); 36 ordinary brace and quote commands, no false block; a
    400-line fuzz, no crash or timeout.
- Round 14 · head 7de99b180a485ccda2a29141baf7acd3b608d515 · 2 findings (2 MEDIUM): ESC-568 · fixed in the commit that records this round
  - Narrow, on how the line's move of the shell is read and the brace reading of rounds 11 to 13; the coordinator's
    last round, with its stopping rule set before it ran.
  - MEDIUM ×2, in scope, older than round 13: a quoted, escaped or braced cd glued to an opener or a single `&`, and
    env's chdir option abbreviated or clustered, moved the shell unseen. Probe: /tmp/breaker14-HARN-034/probes/p2.txt.
    ESC-568.
  - Notes: a cd made by a substitution (Residuals); popd quoted or braced, now read as a move too.
  - Held: the brace reading of rounds 11 to 13, properly spelled moves, no false blocks on 27 ordinary commands, no
    crash or timeout on about 260 fuzzed and pathological lines.
  - Round 14 is the last round (coordinator's call): remaining shell-reading gaps move to the guard lexer story, which
    starts next.
- Round 15 · head 82bea1255027ab273c529ed4d89074ae8195bb87 · 4 findings (1 HIGH, 1 MEDIUM, 1 LOW, 1 expected): fixed in the commit that records this round
  - Required by the ledger (RISKY_AFTER_CLOSE): the five-shard change touched the CI workflow after the close; scoped
    to it.
  - HIGH: the head's CI failed, a timing test of this story (sixty thousand operands in 30 seconds) ran past its
    bound on CI's slower runner in two of three runs; twenty thousand operands now, still far from a quadratic
    reading. Probe: /tmp/breaker15-HARN-034/shard1.log.
  - MEDIUM: the balance test's lone-module rule had no upper bound; a lone module must now weigh at most eight of
    the job's ten minutes.
  - LOW: no test caught an empty shard (which runs the whole suite), nor checked the count CI runs; both are checked.
  - Expected: the doctor's RISKY_AFTER_CLOSE on that head, which this round answers.
  - Held: every test file in exactly one shard at three, four and five, the workflow's matrix, count and name
    agreeing, the timeout and the rest of the workflow unchanged, no guard or hook change after round 14's fix, the
    two guard copies identical; CI shard times at five shards from 5m26s to 7m38s.
- Round 16 · head da5bf75fac03302e24a3def0baa5bac2c853afeb · clean
  - Narrow, required by the ledger (RISKY_AFTER_CLOSE) after the merge with main: the merge's resolution, the test
    move and the shard balance. Held: the CI workflow exactly main's (seven shards), every main entry of SECONDS kept,
    every test file in exactly one shard, none empty, each at most 360 seconds, HARN-001's sync tests green, the moved
    tests line for line the same and the counts adding up, both guard copies identical with HARN-035's change intact,
    235 guard tests passing, the escape entries renumbered with no clash. Out of its scope, noted: the guard area of
    .keelokit/critical.toml didn't list the moved tests (fixed after it, see above).
- Round 17 · head ac49417437b4cb31ac2583a1b889dfce34e61875 · 1 finding (HIGH): fixed in the commit that records this round
  - Narrow, on the alias rule's narrowing and the mutation map, after the merge.
  - HIGH, a regression of the narrowing: git splits an alias with its own quoting and escapes, so a work-tree
    subcommand spelled with them passed. An inline alias holding a backslash, a quote, an expansion or a shell is
    refused. Noted and refused with it (older): help.autocorrect set for the command turns a misspelled subcommand
    into one. Probe: /tmp/breaker17-HARN-034/probe.py.
  - Held: the mutation map (critical.toml lists the moved tests; 49 of the guard area's test ids come from them), the
    rest of the alias rule, both guard copies identical, the mutation and doctor tests.
- Round 18 · head b42002fbf9ef69e5be45c4d8cfc5162775328e37 · clean
  - Narrow, on round 17's fix. Held: every round-17 spelling refused, alias parity with the direct forms, the
    autocorrect refusal in every spelling tried, no regression, no crash. Noted (over-blocks, fixed after it with the
    allowlist): a quote in a harmless alias, and a subcommand's `-c` (grep's count, a message) read as git's.
    Older, Residuals: config set in another segment or for a wrapper of git, and config files.
  - After it, by the coordinator's call: the alias allowlist above.
- Round 19 · head 3bae14b89013d67ed878a3716f6afd5470b8e3ae · 1 finding (HIGH): fixed in the commit that records this round
  - Narrow, on the alias allowlist and inline config.
  - HIGH, a regression of reading inline config from git's own options only: the walk stopped at a redirection or an
    empty expansion before `-c`, so an alias or help.autocorrect after it was never read, and a restore through it
    reverted the settings. Inline config is read from every word of the segment again, the allowlist kept. Probe:
    /tmp/breaker19-HARN-034/probe.sh.
  - Held: the allowlist's values (escapes, braces, doubled `=`, empty, an override after an allowed value), wrappers
    and spellings of git, global options before `-c`, braces and continuations, git's config environment, builtin
    shadowing, the allowed `commit` alias reaching no work-tree write, HARN-001's cases, no crash.
- Round 20 · head 1f6198ebd07fc8c0616eec2ab59e96c19d318d5d · 1 finding (HIGH): fixed in the commit that records this round
  - Narrow, on inline config read from every word and the alias allowlist.
  - HIGH: a redirection bash drops, between `-c` (or `--config-env`) and its value, left the value unread, so an alias
    or help.autocorrect there reached a restore or removal of the settings. Once a git segment holds a `-c` or
    `--config-env` word, every word naming an alias or help.autocorrect is read as its value. Probe:
    /tmp/breaker20-HARN-034/.
  - Note (residual, shell expansions): a glob that spells the config through a file made in an earlier segment.
  - Held: quoting and case of the key, `-c=`, later overrides, braces, substitutions between `-c` and its value,
    `--config-env` in both forms, git's config environment through prefixes and env, help.autocorrect in any case; no
    regression against round 19's head, no crash, ordinary inline config passes.
- Round 21 · head 734e90bd608cb59835660ff41ff9499cfbfeb12e · 1 finding (MEDIUM): fixed in the commit that records this round
  - Narrow, on inline config read past a redirection.
  - MEDIUM: a config key the shell assembles holds no literal alias or help.autocorrect, so past a redirection it was
    still unread. By the coordinator's call, rounds 20 and 21 being the same class (the shell's reading around `-c`),
    the fix stops reading key shapes: a segment running git with inline config is plain or refused (the rule above),
    for every config key. Probe: /tmp/breaker21-HARN-034/.
    A value quoted whole in one pair of matching quotes passes, the coordinator's call to keep HARN-001's contract
    (`alias.c='commit'`); any other quoting in a setting is refused.
    So do an escaped blank (LOG-4's `-C my\ dir`) and a variable value for a key that can't run anything (HARN-032's
    `user.name="$NAME"`), both the coordinator's call; a variable for any other key, an alias or the hook path among
    them, is refused.
  - Closed with it, outside this story's own routes: the same reading hid a config key that turns hooks off from
    QA-4's check, which reads only the word right after `-c`; plain-or-refused covers it.
  - Held: quoted, escaped, braced and expanded spellings of `-c`; spellings of the value word; help.autocorrect in any
    form; `--config-env` in both forms; subshells, groups, pipelines and wrappers; no regression against round 20's
    head; HARN-001's cases and ordinary inline config pass; no crash.
- Round 22 · head caf601d43e4bd6468b177ef198e50c427b576ec4 · 1 finding (HIGH): fixed in the commit that records this round
  - Narrow, on plain-or-refused inline config; the splitter and tokenizer probes it planned were cut short, so the
    next round covers them.
  - HIGH: the guard read only some keys set inline, so a plain setting of a key that runs a command (a pager, an
    editor, a monitor, a driver) reached a restore or removal of the settings. By the coordinator's call, git is now
    given inline only listed keys (the rule above), in any spelling git reads as the same key; this replaces plain-value
    checking for every key that runs something, and closes the glued spelling of the hook path that main's own check
    missed. Probe: /tmp/breaker22-HARN-034/.
  - A deliberate tightening of main's contract, not a weakened test: HARN-032's case of harmless keys in git's
    parameters variable now carries a listed key (user.name) in place of a meaningless one; its intent, harmless keys
    pass, is kept.
  - Residual, the coordinator's backlog: config files named through git's config environment or written by git
    config can carry keys that run a command; HARN-032's territory, its own story.
- Round 23 · head a60fb45cdde6a61165870121973f1db4e534eac9 · 3 findings (HIGH): fixed in the commit that records this round
  - Narrow, on the inline-config list and plainness, with the splitter and tokenizer probes round 22 didn't reach (a
    first attempt was stopped by a safety classifier before probing and was run again).
  - HIGH: git trims an old-style key in its parameters variable, which the list read untrimmed; now trimmed as git
    does.
  - HIGH: a blank or control character that bash doesn't split at split the guard's words, ending its walk of git's
    options early; words now split at bash's blanks only, and an inline-config segment holding any other is refused.
  - HIGH: a subshell's opening parenthesis glued to git hid it from the list; git is found there too.
  - Held: listed keys and values in every spelling probed, git's global options before `-c`, its config environment
    and `--config-env`, git found through wrappers, quoting, substitutions and groups, a subcommand's own `-c`; no
    regression against round 21's head; HARN-001's, HARN-032's and LOG-4's cases pass; no crash. Probe:
    /tmp/breaker23b/.
- Round 24 · head 10f8a22a76d5b4a7ca9accd6fe12e25c8b6a026a · 2 findings (HIGH): fixed in the commit that records this round
  - Narrow, on round 23's fixes and the inline-config rule (a first attempt was stopped by a safety classifier before
    probing and was run again).
  - HIGH: a background `&` (which the segment split doesn't cut at) or `!(` glued to git hid it from the list; git and
    git's config environment are now found behind any glued opener or operator.
  - HIGH: sg and runuser hand a command string to a shell as su does, and their strings went unread; they are read
    like su's.
  - Held: glued `((`, groups, substitutions, arithmetic; every wrapper probed (timeout, nohup, nice, xargs, find's
    exec and others); separators and CR/LF line endings; padded keys git refuses; two parameters words; no
    regression against round 23's head; no crash over about 560 inputs and a fuzz set. Probe: /tmp/review24/h/.
- Round 25 · head a2ce1867584d021fbc50ba3dbaf7e2e72d2c8194 · 2 findings (HIGH): fixed in the commit that records this round
  - Narrow, on round 24's changes.
  - HIGH, in round 24's own code: sg's command was taken from the wrong word when its login dash came first.
  - HIGH, the class round 24 met (pre-existing): a wrapper can hand a quoted command string to a shell in more ways
    than the guard listed (long and glued options of su and runuser, capsh, flock, watch, env's grouped split option,
    eval behind a prefix, a here-string, shells off the list). In place of a longer list, every word holding a blank
    is read as a command line too, from the word itself and from each git it names, to a bounded depth, by the same
    inline-config rule.
  - Held: openers glued to git that bash reads otherwise (redirections, assignments) refused or harmless; sudo's shell
    options harmless; no false refusals of ordinary lines probed; no regression against round 24's head over 610
    earlier inputs; no crash. Probe: /tmp/review25/h/.
- Round 26 · head 091abc8560910e3360abdf5e354ce7ede26285ea · 3 findings (HIGH): fixed in the commit that records this round
  - Narrow, on round 25's reading of command strings, with rounds 24's and 25's inputs re-run.
  - HIGH: reading each string by recursion from each git it names missed git's name spelled with quotes, escapes or
    an expansion, and nesting past its depth.
  - HIGH (pre-existing): git named through a variable, a glob or xargs, and config exported in an earlier segment of
    the same line, were not tied to the git that reads them.
  - HIGH: the recursion's cost grew with the nesting (minutes on one long line), past the hook's own timeout.
  - In place of the recursion: any segment whose text, quotes and escapes removed, sets config anywhere has every
    `section.key=value` in that text checked against the list, and a key built by an expansion, a glob or a brace
    refused, in one pass at any depth, over the whole line (a pipe or an earlier segment feeding git included). By
    the coordinator's call it fires where that text names git, sets git's config environment, or holds a command
    word built by an expansion, a glob or a brace, or a program neither an exec-style wrapper nor known not to be
    git; everyday inline code naming no git passes. A message or string naming an unlisted key on such a line is an
    intended over-block; a quoted command in a message that names only listed keys passes. A long nested line
    decides within the hook's own timeout.
  - Held: arrays and positional parameters, piping into a shell, here-documents and here-strings, `--` forms, other
    carriers (python, perl, awk, make, tmux, ssh strings); no regression; no crash. Probe: /tmp/review26/h/.
- Round 27 · head a4a1fd89f772a62355733b53809041aa4c9ef691 · 7 findings (1 a regression, HIGH): fixed in the commit that records this round
  - Narrow, on the coordinator's trigger for the one-pass key rule, with rounds 24 to 26's inputs re-run.
  - HIGH, a regression: the key pattern backtracked exponentially on dotted words, so a short line took longer than
    the hook's timeout; subsections no longer overlap the dots around them.
  - HIGH: the trigger's own split of the line missed a newline, took a wrapper option's argument as the command,
    trusted programs that run a command they're given, and a known name at another path or through a search path
    set for it; command words are now read as bash splits the line, strings given to programs that run them are read
    the same way to a bounded depth, and a known name off the standard paths or under a set search path counts as
    unknown.
  - HIGH: removing quotes and escapes made a longer value of a key that runs something look listed; such a value
    must now be written alone, bare or quoted whole.
  - HIGH: one class of the lexing residual (how bash joins lines) split a key inside an inline-config line; the text
    pass now reads the line joined as bash does. Named here by category only, per the story's security note.
  - False refusals of inline code split at its own separators and of loop headers fixed; another interpreter's code
    building git's name stays a residual (that interpreter's code is not read).
  - Held: rounds 24 to 26's inputs; GIT_NAMED in every glued form probed; key variants; nested lines within the
    hook timeout; no crash. Probe: /tmp/review27/h/.
- Round 28 · head 7fcca743b2554703e0339ad0ca212c8e4a7dc6bc · 3 findings (HIGH, 5 of the shapes regressions of round 27's trigger): fixed in the commit that records this round
  - Narrow, on round 27's trigger and key pattern, with round 27's inputs re-run (one batch was stopped by a safety
    classifier and re-run with harmless values).
  - HIGH: once a known program was the command its arguments went unread, so a pattern naming git that a shell
    expands for find's exec, make's eval, an interpreter's system call, uv or npx reached git; the trigger now also
    fires on any pattern on the line (a glob or a brace) whose last part can be git.
  - HIGH: a search path exported or declared in an earlier segment of the line made a known name git; any search
    path set on the line now fires the trigger.
  - HIGH: xargs' replacement string stood for a command word; a replacement on a line with xargs fires the trigger.
  - A listed value in git's parameters variable was refused; it passes when written as git's own quoting.
  - Over-blocks kept: a line where kubectl's or docker's words, read as a wrapper's, meet `-c` and an unlisted
    dotted word.
  - Held: quoting variants of listed values, `--config-env` (refused for run keys whatever the variable), mid-word
    quotes, ANSI-C quoting, functions defined on the line, nested shells in find's exec and uv; the key pattern on
    long dotted inputs (0.1 to 0.4 s); a 1 MB nested line in 27 s, under the hook's 60 s; no crash. Probe:
    /tmp/review28/h/.
- Round 29 · head 0e17cf529e090c16c207e2b026fefc70f6735caf · 1 finding (a timeout): fixed in the commit that records this round
  - Narrow, on round 28's triggers, under the coordinator's stopping rule: a shape main refuses that the branch
    allows, a gap in reading the git segment itself, or a crash or timeout is in scope; git or its config reached
    through another program's own reading of its arguments, which main also allows, is a residual.
  - In scope, a timeout: checking that each listed value was written alone searched the line once per key, so a line
    with thousands of inline settings took longer than the hook's timeout; the line is now read once.
  - Residuals, by category (the best-effort layer; the pre-commit hook and the CI re-scan are the backstop): a
    program's own pattern matching naming git through a character class it reads and the guard's pattern reading
    doesn't; an attached xargs replacement option the trigger doesn't read (git isn't reached through it here).
  - Intended: a listed value in git's parameters variable written in git's own quoting passes.
  - Held: every round 28 input refused; no false refusal of everyday lines probed; no regression; the five guard
    suites pass; no crash over about 1100 inputs; long lines of every other shape in under 0.3 s. Probe:
    /tmp/review29/h/.
- Round 30 · head 68670b643ddbfacdd313a89e514bbcd9f0ffaae2 · 1 finding (HIGH, a regression of round 29's fix): fixed in the commit that records this round
  - Narrow, on round 29's one-pass check of plainly written values, under the coordinator's stopping rule.
  - HIGH, a regression: counting plainly written values per key let a harmless setting elsewhere on the line vouch for
    a longer value of the same key written inside quotes, where git is named through an expansion and the text pass
    is the only check. Each setting is now judged where it is written: its stretch of the line must be the key and
    the value alone, bare or quoted whole, closing every quote it opens, at any depth of command string.
  - Held otherwise: round 29's inputs give the same answers; long lines of settings stay linear; no crash; the guard
    suites pass. Probe: /tmp/review30/.
- Round 31 · head 25e8d9500b646941ee1adb797da8c2f0c9db6518 · 1 finding (HIGH, a reopening): fixed in the commit that records this round
  - The last round, narrow on round 30's check of each setting where it is written, its equivalence with round 29's
    head, and false refusals of everyday lines, under the coordinator's stopping rule.
  - HIGH, a reopening of what round 29's head refused: the check let a setting quoted whole be followed by more
    quotes than it opened, so an extra quote opened right after it carried the rest of the line into the value. The
    quotes after it must now close, in order, those it opened and at most the one open where it starts.
  - Residual, closed by the same fix: a bare setting followed by an unbalanced quote behind a git named through an
    expansion.
  - Six inputs answer differently from round 29's head, all now allowed where git reads only listed values or
    nothing (junk arguments, two listed values for one key, git's own quoting); none harmful.
  - Held: escaped quotes, partly quoted values, nested strings that close properly, two settings in one stretch,
    ANSI-C quoting and assignment prefixes; everyday lines pass; 20000 inline aliases in 9.6 s and an 80 KB nested
    line in 3.6 s, against the hook's 60 s; the guard suites pass; no crash. Probe: /tmp/review31/h/.
- Round 32 · head 2089566af91bff8d74d8c201b6f9fbb8e433497f · clean
  - The coordinator's final cold breaker (past the cap, the coordinator's call).
  - On the head merged onto main 348124f: a differential harness over main, round 29's head and this head, about 700
    crafted inputs and 480 mined from the tests, with real git runs in a throwaway repository.
  - No regression against main; no fail-open in this story's code: the check of each setting where it is written held
    against adjacent, partial, whole, empty and trailing quotes; glued and spaced hook-path settings, settings hidden
    by redirections, nested sh, su and sg strings, git's parameters variable in every quoting, and `--config-env`
    were refused.
  - The only allows found: git reached through a shell variable the guard can't resolve, where main allows the same
    line (the accepted residual class).
  - No crash (every exit 0 or 2; an exception refuses); the worst case about 11 s on a 100 KB pipeline, near linear,
    under the hook's 60 s.
  - LOW, a known limitation (fail-closed): the strict key list refuses harmless keys main allowed (under Known
    limitations and follow-ups above).
