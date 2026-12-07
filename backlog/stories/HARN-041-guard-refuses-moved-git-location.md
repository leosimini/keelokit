+++
id = "HARN-041"
epic = "HARN"
title = "The Claude hook refuses git commands that move git's directory, work tree or index"
wave = 42
depends_on = ["HARN-040"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_location.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-041-guard-refuses-moved-git-location.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-032 known limitation (hookless commits)"
+++
## Context
The repository's git hooks run the guard by a path relative to the work tree's root, and the guard's pre-commit reads
the repository's own index. A git command told to use another work tree, git directory or index runs the hooks from
somewhere else, or commits something other than what the guard judges, so a commit can skip the real guard. The Claude
hook let these through for commit and merge: the global options `--work-tree` and `--git-dir` (either spelling), and
the environment variables GIT_WORK_TREE and GIT_DIR; the guard scrubs GIT_* from its own environment, so GIT_INDEX_FILE,
GIT_OBJECT_DIRECTORY and GIT_COMMON_DIR on a commit likewise make git write what the guard never read. HARN-032 recorded
this as its "Hookless commits" residual (ESC-940).

Does NOT do:
- Judge `git -C <dir>`: it changes directory, and the hooks are that repository's own (see Known limitations).
- Follow linked worktrees made with `git worktree add`, variables set by a script the command runs, or the pre-commit
  side (see Known limitations).
- Fix other ways to write history without hooks (plumbing that writes objects and refs): out of scope, on main too.

## User story
As the person who owns the project, I want the Claude hook to refuse a git command that runs the project's hooks or
writes history while pointed at another git directory, work tree or index, so that a commit can't run other hooks than
the project's, or commit what the guard never read.

## Acceptance criteria
```gherkin
Scenario: [S1] Global location options on a hook-running subcommand are refused
  Given a git command whose subcommand runs the project's hooks or writes history (commit, merge, rebase, cherry-pick,
    revert, am, pull, push, an alias, git-<name>, a subcommand the shell builds, any subcommand off a read-only list)
  When one of its own options before the subcommand is --work-tree or --git-dir (with `=` or a separate argument),
    --bare, or -c / --config-env setting core.worktree, core.bare or core.hooksPath
  Then the Claude hook refuses it, saying to run it in the repository itself (cd there, or git -C <dir>)
  And so it does behind command, env, nice, timeout, sudo -u, nohup, a subshell or a brace group

Scenario: [S2] Location environment on such a git is refused
  When a command sets GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR, GIT_INDEX_FILE, GIT_OBJECT_DIRECTORY or
    GIT_ALTERNATE_OBJECT_DIRECTORIES anywhere (a prefix assignment, env, export earlier, declare -x, set -a, read,
    printf -v, a nameref, a name the shell builds after a word that sets or exports)
  And it runs such a git, or one the guard can't name
  Then the Claude hook refuses it, and on that line also any program but a few builtins (which may run git with the
    variable set)
  But a location name mentioned or set on a line with no such git is let through

Scenario: [S3] Read-only git and ordinary commits pass
  When git runs status, log, diff, show, rev-parse or another read-only subcommand with those options or variables
  Or a commit runs with git -C <dir>, with --git-dir .git and --work-tree . (the repository git finds from here), or
    plainly
  Then the Claude hook lets it through

Scenario: [S4] Every reading builds the words
  When a continuation, ANSI-C quoting, a parameter default or quotes build one of these options or variable names
  Then the guard judges it in every reading HARN-039 and HARN-040 judge, and refuses if any reading is refused

Scenario: [S6] A config write of core.worktree or core.bare is refused
  When git config writes core.worktree or core.bare, at any scope (--local, --worktree, --global, --system, --file),
    as `config set`, --add or --replace-all, in any spelling the readings build
  Or git config renames or copies a section from or to core (or a subsection of it), or edits the config
  Then the Claude hook refuses it (a persistent write in one call, a commit in the next, moves the hooks as the option
    does)
  And a plain read passes: the key alone, or one exact read option or subcommand (--get, --get-all, --get-regexp,
    --list, -l, get, list) and the key; any other call that names these keys or the core section is refused (round 3)

Scenario: [S5] No slowdown on everyday commands
  When a command holds no location option or variable name as text
  Then it is not read further than on main
  And an 80 KB line of each form is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| git_call: a git's own options before the subcommand, its subcommand | unit | tests/test_guard_location.py |
| sets_location: where a command may set a location variable | unit | tests/test_guard_location.py |
| location_problem through bash_problem and the Claude hook, every reading | unit | tests/test_guard_location.py |
| bash 5 as the oracle: git gets another location | unit | tests/test_guard_location.py |
| GIT_NO_HOOKS: a config write of core.worktree or core.bare | unit | tests/test_guard_location.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-041` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-05)
`rules_problem` runs `location_problem` after `env_problem`, so every reading `bash_problem` builds (the command as
written, HARN-039's joined, blank and bare readings, HARN-040's spelled-out ones) is judged. A command with no location
option or variable name in its text (quotes and backslashes removed), and no setter whose name the shell builds, is
not read further. Otherwise, for each segment (heredoc bodies dropped unless a shell reads them) and each word holding
a blank in it (a script a shell, eval, ssh, env -S or a pipe may run), to a depth of three:
- each word that names git is read with git's own option grammar up to its subcommand: `--git-dir`, `--work-tree`,
  `--bare`, and `-c` or `--config-env` of core.worktree, core.bare or core.hooksPath move it (`--git-dir .git`, and
  `--work-tree .` next to it, are the repository git finds without them, as main's tests use); a moved git whose
  subcommand is off `LOCATION_SAFE` (read-only commands and a few that write no commit and run no hook of the
  project's: add, checkout, reset, fetch …; not init or clone, round 5), or built by the shell, is refused; init and
  clone with --bare or --separate-git-dir are refused on any line (round 5);
- on a line that names another location as text, a git whose subcommand or options the shell builds, or a program the
  shell builds, is refused (`o=--git-dir=…; git $o commit`);
- the line-wide refusals below need a git that runs hooks or writes history, or one the guard can't name, somewhere
  in the command (`hooked_somewhere`, the coordinator's condition): a mention or a setting alone is let through;
- on a line that may set a location variable (`sets_location`), a git with a subcommand off the list, git-<name>, a
  command substitution, or a program other than git and a few builtins (`SETTLED`) is refused.
- round 1: git's options are read over every word, one holding a blank keeping its slot, with redirections among them
  skipped; on a line that names a location or may set one, a word holding a command substitution, a brace list, or
  `git` glued to an expansion or a glob is refused (it may be git, its options or its subcommand); a git with no
  subcommand behind xargs or parallel counts as built; a git whose options the shell builds (an expansion outside
  quotes) before a hook-running word is refused on any line; names are also read brace-expanded, a name built after
  any setter, or as a nameref's value, counts as setting one.
- round 2, the coordinator's simpler rule: on a line that names or sets another location, any expansion or backtick
  outside single quotes (in double quotes too), any glob or brace list outside quotes, or xargs or parallel, is refused
  (it may build a git the guard can't name, behind any runner); the command is read with its heredoc bodies and
  without them. One exception, which main's tests use: a double-quoted variable that is the whole value of git's own
  -C, --git-dir, --work-tree or --namespace (`git --git-dir "$GD" log`) is one word and adds no subcommand. The gate
  reads the raw command, heredoc bodies included, and a here-string's word without its operator. printf's -v operand
  and read's name operands are the only words those setters name.

A git config call (`config_write_problem`, round 3, the coordinator's conservative rule replacing round 2's parser)
whose words name core.worktree, core.bare or core.hooksPath anywhere, in any case (a key, a value, after `=`), or the
bare word `core` (a section argument), is refused unless its words after `config` are exactly a plain read: the key
alone, or one exact read option or subcommand and the key. Any other option, known or not (an abbreviation, a short
form, a short cluster, a scope, a file), makes it a write. A config edit (`edit`, -e or a short cluster holding e, a
prefix of --edit) is refused too. Comments are not cut, and a word shaped like a redirection stays an operand (rounds
4 and 5). This closes the route to the hooks path through a section rename or copy (`core` as either argument), which
main's rule judges only by its spelled key. Run in every reading.

Round 5, the coordinator's simpler conservative rules, all fail-closed, beside the above:
- S6 (`config_location_problem`): on the text with quotes and backslashes removed, in any case, a line that holds
  `config` and any of worktree, bare, hookspath or the word core, and can run git (it holds `git`, or an expansion,
  a backtick, a glob or a brace; main's tests let `echo config core.hooksPath x` through), refuses each segment
  holding `config` unless that
  segment, as written, is exactly a plain read (`git config`, at most one exact read option or subcommand, a location
  key, unquoted, nothing else).
- S1 (`built_option_problem`), on any line: a git whose option slot, before its subcommand, holds a word the shell
  builds (an option word with an expansion, a backtick, a glob, a brace, a quote or a backslash; a value word with an
  expansion, a backtick, a glob or a brace outside quotes, which can split it), and whose subcommand is off
  `LOCATION_SAFE`, built or missing, is refused.
- S2/S4 (`built_name_problem`): a line with a hook-running git or one the guard can't name, a setter anywhere (a word
  that sets or exports, or an assignment), and a brace list or sequence anywhere (quoted or not, escapes ignored) or a
  nameref with any expansion anywhere, is refused.
- `setter_names` reads each setter's words in one pass, up to the next setter.

Round 6, the coordinator's fixes, all fail-closed but the first S6 change, which narrows an everyday over-block:
- S6 (`config_call`): the plain-read rule applies to a segment where a git (spelled with quotes or escapes, or a lead
  word the shell builds) has, after its own options, the subcommand config, a subcommand unknown to git (an alias
  may stand for config), or one the shell builds; a commit message, a diff or a cat that mentions config and core
  passes. A git config write of an alias whose value starts with `!`, or names config or init, or is built, is
  refused.
- S1: the built-option rule reads git spelled with quotes or escapes, and takes a lead word the shell builds for git;
  init and clone refuse every unique prefix (four characters or more) of --bare and --separate-git-dir.
- S2: setters are read by their basename (a runner at a path), a brace before `=` counts as an assignment, and a
  setter whose names, read as written, hold a substitution or an expansion is refused on a line with a hook-running
  git (`built_setter_problem`); a redirection and its target are no names.
- S5: brace lists are found group by group in linear time; the built-option rule reads each git's options once.

Round 7, the coordinator's fixes, all fail-closed:
- S1: init and clone refuse every prefix of --bare of three characters or more (`--b` is --bare's prefix to init);
  the init and clone check (`init_scan`) runs on any line holding init or clone, also inside a word holding a blank.
- S6: the config checks also read each word holding a blank as a script, to a depth of three, and read each segment's
  words two ways (as the shell joins them, and with unquoted parentheses, redirections and `&` split off), refusing
  if either reading does; a quoted operand shaped like a redirection stays an operand. The core word is matched
  between anything but word characters, dots and dashes.
- S5: each segment's first config call takes every word after it, so the config scan stops there; the init check is
  worked out once per segment.

Round 8, the coordinator's fixes:
- S3 (an everyday over-block from round 7): a message is never read as a script: the operand of -m, --message,
  --grep, -F or --file (separate, glued, or after a short cluster ending in m) is skipped by every script reading;
  substitutions in it are judged by the expansion readings.
- S1/S2: the location rules and the gate read both readings of the words too, so a redirection glued to git or to one
  of its options hides nothing (an option taking a redirection as its value counts as moved).
- S1/S2/S6: a script word whose first token holds `=` (an inline command behind NAME= or --opt=, an editor or a
  prompt command, a rebase exec) is also read from the text after that `=`, in all five script readings.
- Past the depth of three script levels, a script word that still names git refuses (and counts as a git the guard
  can't name), in every scan.

Round 9, the coordinator's positive list (replacing round 7's and round 8's reading of every word holding a blank):
- A text is read as a script only where a program runs it (`script_texts`): a shell's words after an option cluster
  holding c (any options between, -o and -O taking a value); eval's words joined; trap's action; the -c or --command
  operand of su, runuser, flock, sudo, doas, script and the like; env -S; find's -exec and -ok commands; what xargs,
  parallel and watch run; an interpreter's -c or -e program, its strings and calls on lines of their own; the value
  of an editor, pager or prompt variable and of GIT_CONFIG_VALUE_*; a --command= or --exec= value, rebase's -x;
  git's own -c values. echo and printf operands, and here-strings, are scripts only where the line feeds them into a
  shell or an interpreter, by a pipe or a here-string (`fed_texts`).
- A heredoc body is read only where its line holds a shell or an interpreter that may read it (`scan_text`); a body a
  cat writes or git reads as a message is no script.
- Each text's scripts are worked out once, across both readings of its words, and each is read once per depth; the
  scripts read again are bounded at about eight times the command, past which the command is refused (SCRIPTS_WHY).

Round 10, the coordinator's fixes:
- echo and printf are fed to a shell where the command after the pipe holds a shell or an interpreter word anywhere
  (behind any wrapper or inside a group), su or script among them, or starts with `.` or source.
- env -S in an option cluster, or --split-string, takes the next word as the script.
- A runner that reads to the end of the words (a shell's trailing words, eval, su and the like, env, find, xargs, an
  interpreter, a piped echo) is read at its first word only, since a later one falls inside its range; the script
  bytes are counted against the budget while they are collected.

Round 11, the coordinator's fed rule and fixes:
- The fed texts (echo and printf operands, here-strings, heredoc bodies) are read on the line's words, never by a
  pattern over the raw text: echo and printf where a word after the line's first pipe names a receiver, here-strings
  and heredoc bodies where a word of the line does, by basename, inside compound commands, groups, redirections and
  comments. Receivers: the shells, the interpreters, `.` and source, eval, su, runuser, sudo, doas, newgrp, sg,
  capsh, script and the runners (env, xargs, parallel, watch and the like).
- A long option that carries a script (env's --split-string, su's and runuser's --command and --session-command,
  script's --command) is read in any prefix getopt accepts, glued after `=` or as the next word.
- A shell's option run is read once (its values are no shells); trap takes its next word without building the rest.

Round 12, the coordinator's fixes:
- Heredoc starts are the lexer's (the one HARN-039 reads continuations with): `<<` or `<<-` outside quotes,
  comments, arithmetic, subscripts and `${…}`, not a here-string, with a delimiter word the lexer reads. A body with
  no delimiter line, or with a line that begins with the delimiter and is not it, stays commands (fail-closed). Main's
  HARN-032 env rule takes the same starts.
- The fed rule for heredocs: every body stays where a receiver word is anywhere in the command outside the bodies
  (`.` where a command starts); otherwise every body is dropped.
- The built-option, built-name and built-setter rules read that text, so a body only a file or an interpreter reads
  is no shell line to them; the other location scans still read an interpreter's body.
- su, runuser and script take a script glued to their command option; echo and printf operands are also read as
  their escapes decode; a nested script that sets a location variable is read as one.

Round 13, the coordinator's fixes:
- Once a body stays commands (no delimiter line), or a delimiter word is not read, no later `<<` starts a body.
- Main's HARN-032 env rule keeps every body where a receiver word is anywhere in the command outside the bodies, as
  the location scans do; bodies fed only to a reader such as cat or grep are still dropped.
- A `#` right after an arithmetic command's `))` starts a comment in both lexers; after `$((…))` it is part of the word.
- rbash is one of the shells.

Round 14, the coordinator's fix:
- Main's HARN-032 env rule reads the heredocs three ways, and any refusal counts: as the lexer registers them, as it
  would without round 13's seal, and as main's lines join the bodies a shell, eval or source reads.

Round 15, the coordinator's fixes:
- The location and config rules, and main's HARN-032 env rule, are judged as they read the command and again with
  every heredoc body dropped, three ways (as the lexer ends a body, at its delimiter line only, and at a line that
  begins with the delimiter); any refusal counts, so a quote in a kept body, or in lines read as commands, hides
  nothing outside them.
- Main's line join takes a heredoc's reader from the command its start belongs to, not from every word before it.

Round 16, the coordinator's fixes:
- `.` starts its command, and reads its heredoc, after assignments, redirections with their targets and a leading
  word's options too.
- A body that `.`, source or eval reads is also read in place, so its settings count for the lines after it.

Round 17, the coordinator's fixes:
- Main's HARN-032 env rule also reads the command without round 16's in-place copy of a body source or eval reads.
- `.` starts its command after two redirections, a named fd, an array assignment, every option of a leading word and
  a word glued to a command substitution, and on lines joined at a quoted newline or a backquoted word.

Round 18, the coordinator's fixes:
- A word glued to a command substitution that is a plain command's argument (an archive name) no longer starts a `.`.
- `.` is also looked for with blanks and newlines inside a subscript, a `${…}` or a `$[…]` glued into one word.
- Main's HARN-032 env rule also reads each `$'…'` as one quoted word, and a body that `.`, source or eval reads in
  place, unjoined, with its own heredocs' bodies dropped.
Round 19, the coordinator's fixes:
- `.` is also looked for with quoted or escaped parentheses, and a backquoted command's punctuation, glued into
  their word (with and without brackets glued too).
- The sourced-body reading of main's env rule takes `.`, source or eval quoted or escaped as well, and needs every
  reading of the line's last command (also with a quote left open on an earlier line closed) to be one of them.
- A `$'…'` that is a heredoc delimiter, holds a heredoc's start or runs past its piece is not read as one word.
Round 20, the coordinator's fixes:
- The sourced-body reading of main's env rule is also run with the line's command substitutions, backquoted commands
  and `$'…'` blanked, so a quote inside one leaves no quote open.
- A heredoc start line's tests are read once per line, not once per heredoc on it.
Known limitations (fail-closed, or no worse than main):
- A location variable set for a program other than git (a script, make, an interpreter) on a line with no git that
  runs hooks is let through: that program may run git with it set, the same class as variables a script sets (the
  coordinator's condition: a mention or a setting alone is never refused).
- `git -C <dir>` into a directory whose hooks the agent wrote (its own `.git`, or a hooks path its config names) is the
  same class and is let through; so is a `cd` there, in this call or an earlier one. Backstop: the person's review of
  `.keelokit/` and the hooks before they reach the trunk, the pre-commit where it runs, and CI.
- Linked worktrees made with `git worktree add`: their `.githooks` come from the branch checked out there.
- Variables set by a script the command runs, a file it sources, or an earlier Bash call's environment, are not seen.
- A name the shell builds with an expansion the readings don't spell out (a variable's value, a substitution's output)
  given to a program other than git is not seen (a setter with a built name on a git line is refused).
- The pre-commit side: git's own environment when it runs the hooks is HARN-036's allowlist.
- Over-block: a `-m` message that names a location variable next to `=`, or a setter, on a line that commits is refused
  (write the message to a file and use `-F <file>`). A moved git with a subcommand that writes no
  commit but is off the list (tag, notes, stash, submodule …) is refused. On a line that sets a location variable,
  every program but git and a few builtins is refused, and so is a git whose subcommand slot a quoted expansion fills.
- Over-block (rounds 1 and 2): on a line that moves git's location (names or sets one), any expansion outside single
  quotes, a glob, a brace list or xargs is refused, read-only git's included (`x=$(git --git-dir=/x status)`, `echo
  $GIT_DIR` next to a commit, a commit message heredoc there that holds one): put the value in a literal, or write
  the message to a file and use `-F <file>`. On a line with a hook-running git, a word holding a blank is read again
  as a script, except a message (round 8: the operand of -m, --message, --grep, -F or --file). A git with an unquoted
  expansion among its options before a hook-running word (`git -C $dir commit`) is refused on any line: quote it.
- Data decoded and fed to a shell or xargs (printf escapes, base64), and shell aliases defined on the line, can build
  these words where no reading sees them; on main too (round 1, sent to the backlog).
- Over-block (round 5): on a line holding `config` and a location key word (worktree, bare, hookspath, core), every
  segment holding `config` that isn't exactly a plain read is refused, a `-m` message or an unrelated config call
  included; a config pattern read (`--get-regexp core`) is refused. A brace list and a setting on a line with a
  hook-running git, or a brace list in a program word, are refused (`X=1 git commit -m '{a,b}'`). A git with an
  option the shell builds before an unknown subcommand is refused on any line, `git $(…)` included. The hooks path's
  own rule on main refuses `git config get core.hooksPath` (only `--get` is a read there).
- Shell-built forms (the coordinator's stopping decision after round 6): a program, an option, a name or a
  subcommand that the shell or git builds (quotes or escapes inside words, substitutions, brace expansion, globs,
  aliases defined in an earlier call, scripts) is judged as far as the rules above reach; what still gets through
  that way is one class, open on main too. Backstop: the hook-side story in the backlog (the commit hook judging the
  commit object and the reference transaction, CI re-scanning with the base branch's guard).
- Programs outside the runner list (round 9): a text another program runs (a make target, a task runner, a CI
  tool, a script file, a text tool's or an editor's command, a remote or terminal session, a package runner, git's
  own per-submodule or diff tool commands) is not read as a script; the hook-side story in the backlog is its
  backstop.
- Code in languages other than shell (round 10, the coordinator's call) is read only where a -c/-e program holds a
  shell-like command line; an interpreter can always build its strings, the same class as shell-built forms, with
  the same backstop.
- Over-block (round 6): a git config write of an alias whose value names config or init anywhere (an alias for
  `log --grep=config` included) is refused; a line mentioning a location key word with a git whose subcommand is
  unknown to the guard (a user alias) is refused unless that segment is a plain read.
- Over-block (rounds 2 and 5, sent to the backlog): a location name only mentioned, with any expansion or glob on
  the line, is refused even with no hook-running git (reading `$GIT_DIR` next to a commit).
- Over-block (round 3): a git config read of these keys with any option but one exact read option (a scope, an
  origin or type option, --unset) is refused: read with `git config <key>` or `git config --get <key>`. A config edit
  is refused whatever it edits. A section copied or renamed into a subsection of core (`core.<name>`), which git never
  reads these keys from, is let through.
- Over-block (round 4): a git config read of these keys with a redirection on the same call (`2>/dev/null`) is no
  plain read and is refused: a word shaped like a redirection is kept as an operand, since a quoted one is git's.
  Drop the redirection, or redirect the whole command from a group.
- Over-block (round 11, the coordinator's call): a line that echoes a location command with a receiver word after
  a pipe is refused, even where the receiver only reads the output (`… >> f && ps aux | grep bash`).
- Over-block (round 12, the coordinator's call): a heredoc that holds a location command, in a command that also
  holds a receiver word anywhere (`… | sh` on a later line included), is refused, even where the body is only a file.
- Over-block (round 13, rare): a heredoc inside backticks, or a body line that begins with the delimiter text and is
  not the delimiter, leaves the lines after it read as commands, so a location command there is refused.
- Over-block (round 14, rare): after a heredoc whose end the guard can't find, a later commit-message heredoc that
  names location settings is refused (fails closed).
- Over-block: `--work-tree .` on its own (without `--git-dir .git`) is refused, since from a subdirectory it moves the
  work tree, and the hooks with it.

## Breaker rounds
- Round 1 · head 62c6d301972875417d26023a3510f30da1e8a899 · 10 fail-open (3 HIGH, 6 MEDIUM, 1 LOW, all open on main, 0 regressions), 1 MEDIUM speed regression, 4 over-blocks: ESC-941, ESC-942, ESC-943, ESC-944 · fail-open and speed fixed in the commit that records this round; over-blocks recorded as known limitations
  - About 91,000 inputs through both guards, about 19,200 against the bash 5.2 oracle (git as a logging stub).
  - HIGH: an option word holding a blank was dropped from the option parse, shifting the slots; git named by a command
    substitution; a location name built by brace expansion. ESC-941, ESC-942.
  - MEDIUM: a name built after a setter other than export/declare, or as a nameref's value; a redirection among git's
    options; a brace in git's name; git glued to an expansion behind a runner; xargs adding the subcommand or options;
    options built from data. LOW: `--shallow-file`'s value. ESC-942, ESC-943.
  - MEDIUM speed (fail-closed): whether a segment holds an unquoted expansion was worked out once per git word, quadratic
    on a long segment of git words: 159 s against main's 21.5 s at 80 KB; now once per segment (24 s). ESC-944.
  - Over-blocks against main (fail-closed): read-only git in a substitution or with a quoted blank argument on a line
    that sets a location variable, a `-m` message naming a moved git, `env -u GIT_DIR`, a grep for `GIT_DIR=`. Recorded
    above; loosening them is the coordinator's call.
  - Out of scope, open on main, sent to the backlog: data decoded and piped to a shell or xargs; shell aliases defined
    on the line; programs git runs from `-c` settings inheriting the environment.
  - After the round, the coordinator's calls: (a), (b), (c) and the quoted-expansion over-block stay known
    limitations; a refusal needs a git that runs hooks or writes history, or one the guard can't name, in the same
    command, so a location name mentioned or set alone is let through (`hooked_somewhere`); a config write of
    core.worktree or core.bare is refused (S6, ESC-945); core.hooksPath writes were already refused on main.
- Round 2 · head e8a4e7f2027517062b464efecea208dc1b12a883 · 6 fail-open (3 HIGH, 3 MEDIUM) and 1 LOW fail-open, all open on main, 0 regressions; 1 LOW speed (fixed: a hook-running word ahead is worked out once per segment); 2 LOW over-blocks: ESC-946, ESC-947, ESC-948 · fixed in the commit that records this round by the coordinator's simpler rule
  - About 47,100 inputs, about 46,700 against the oracle (bash 5.2 with git stubs; config writes against real git).
  - HIGH: git named by an expansion or a glob behind a runner (the built-program check, and round 1's gate, read only
    a segment's first program: the same spot failing open twice); xargs -I with a read-only word as its replace
    string swapping in the real subcommand. ESC-946.
  - HIGH and MEDIUM (S6): the config pattern's read exception fooled by a later word (a comment, a redirection target,
    the value), and a redirection or `--` before the key. Replaced by a parser of the call's words. ESC-947.
  - MEDIUM: a here-string glued to its operator, and a heredoc fed to a shell after its opener, hid the git from the
    gate. ESC-948.
  - The coordinator's call: two rounds in a row with findings, and the same spot twice, so the simpler rule above
    (any expansion on a location line refused) replaces the program-position parse; S6 also refuses section renames
    and copies into or out of core and config edits. Over-blocks found (a bare config read, printf -v and read -p with
    an expansion) fixed by the parser and by reading only those setters' names.
  - Out of scope, sent to the backlog: git under another name or path.
  - After the round, main's ESC-279 test caught a speed regression from round 1 that the round missed: the prefilter
    searched from each git to the line's end for a substitution, about 55 s against 3 s on main at 200 KB of git
    words; now linear (3 s). ESC-949.
- Round 3 · head 596e0bae7e533bff4f1a02455240008c358670d0 · 4 fail-open in S6 config-write parsing (open on main) · replaced by a conservative rule in the commit that records this round
  - About 2,800 inputs, about 5,600 guard runs, about 950 oracle runs (bash 5.2 stubs; config cases against real git
    2.43). 0 regressions (main refuses 691, head 1,831). S1, S2, S4, the expansion rule, the gate and the setter
    names: no fail-open. No new over-blocks; speed within 1.6 times main at 80 KB, equal at 200 KB.
  - S6: the parser matched git config's valued options and section options exactly, while git accepts unambiguous
    long-option prefixes, short forms and short clusters, so a valued option it didn't know shifted the key out of
    place (3 HIGH, 1 MEDIUM; the section route also reached the hooks path). ESC-950.
  - The coordinator's call: no grammar resolution; a call naming these keys or the core section is refused unless it
    is exactly a plain read (rule above). The section-rename route to the hooks path is now closed. The coordinator's
    cold breaker is round 4.
- Round 4 · head d2d6740c9b6eb3c069255792f1743aee4598535c · 1 MEDIUM fail-open (S6 misread some quoted operands), 1 LOW speed (quadratic match on location lines), 1 LOW pre-existing (backlog) · fixed in the commit that records this round
  - The coordinator's cold breaker: about 10,000 differential inputs, 0 regressions against main.
  - MEDIUM (S6): a quoted operand shaped like a redirection lost its quotes in the word split and was dropped as a
    redirection, so a write of a location key read as a plain read. Such words now stay operands. ESC-951.
  - LOW speed: the brace reading matched one pattern over the whole text, backtracking on a long word; it now goes word
    by word. The same shape was in the setter and nameref prefilters (a line of repeated setters, 15 s against 1 s on
    main at 80 KB); they now search from the first setter of each piece. All now at main's speed. ESC-952.
  - Pre-existing, sent to the backlog by the coordinator: a location name spelled with a glob.
  - Rounds past the cap of three are the coordinator's call; the coordinator's final breaker is round 5.
- Round 5 · head 137f8dfd21b47adb83c0f7046d8829192fb7c165 · 3 HIGH and 5 MEDIUM fail-open (all open on main: config call misread, names and options built by the shell, a moved init), 1 MEDIUM speed (quadratic on repeated setters), 0 regressions · replaced with simpler conservative rules in the commit that records this round
  - The coordinator's cold breaker: about 11,000 differential inputs, 0 regressions against main.
  - S6: the config gate read raw text, a quoted separator operand cut the call's words, a `#` inside a word was cut
    as a comment, and a brace list with an escaped blank built the operands. Replaced by the plain-read allowlist.
    ESC-953.
  - S1: init and clone were on the safe list though a moved one writes the location keys; options built by the shell
    from data or joined by quotes reached the option slot on a line with no location text. ESC-954.
  - S2/S4: brace sequences, brace lists with quoted, escaped or blank alternatives, and a nameref declared before its
    target is assigned built a location name. ESC-955.
  - MEDIUM speed: the setter reading walked every later word for each setter, quadratic on a line of repeated
    setters after location text (44 to 80 s against 1 s on main at 80 KB); now one pass. ESC-956.
  - Sent to the backlog by the coordinator: a mere mention with an expansion refused with no hook-running git; main's
    include rule and a config file named with --file.
  - Rounds past the cap of three are the coordinator's call; the coordinator's next breaker is round 6.
- Round 6 · head 37d4386fec699f390398b769fe54b987545f010b · 4 HIGH and 1 MEDIUM-HIGH fail-open (all open on main: names, options and subcommands built by the shell or by git aliases, init option prefixes), 2 MEDIUM fail-closed (everyday over-block, quadratic brace match), 0 regressions · fixed in the commit that records this round
  - The coordinator's cold breaker: about 16,500 inputs, 0 regressions against main.
  - S1: git spelled with quotes or escapes, or a program the shell builds, before an option built by a substitution;
    init and clone options git takes by unique prefix. ESC-957, ESC-958.
  - S2: a runner at a path with brace sequences or lists building a name, and a substitution as a setter's argument.
    ESC-959.
  - S6: a persistent alias standing for config or init, or running a script. ESC-960.
  - Fail-closed: the plain-read rule refused everyday commands that mention config and a location key word; it now
    keys on the git call's subcommand. Brace matches were quadratic (over 999 s at 80 KB on a location line); now
    linear, at main's speed. ESC-961.
  - The coordinator's stopping decision (a note, not a Decision): after this round, the coordinator's round 7 blocks
    only on a regression against main, a fail-open with a plain spelling (words written out literally, with no
    quoting tricks, substitutions, brace lists, aliases or built names), an over-block of everyday commands, or speed
    over budget. Fail-opens that need the shell or git to build the program, an option, a name or a subcommand are
    recorded as one class under Known limitations, backed by the hook-side story in the backlog. Rounds past the cap
    of three are the coordinator's call.
- Round 7 · head e3ab826d5be2a582c97501349c82210fd2e13ed3 · 3 plain fail-open (an init option prefix; config and init inside a quoted script word; punctuation glued to the last word), 1 speed (quadratic config scan), 0 regressions, 0 everyday over-blocks · fixed in the commit that records this round
  - The coordinator's cold breaker: about 24,000 differential inputs, 328 everyday commands, everyday speed 1.03 times
    main.
  - Plain fail-opens: init's shortest prefix of --bare; the config and init checks didn't read a script given to a
    shell, eval, trap or flock; a parenthesis, a redirection or `&` glued to the last word hid it. ESC-962, ESC-963,
    ESC-964.
  - Speed: each config or init call in a segment took the rest of the segment again; now once (at main's speed).
    ESC-965.
  - One fail-open of the shell-built class was seen; it is covered by that class under Known limitations.
  - Seen while measuring, pre-existing and outside this story: a line of a location key word followed by many config
    calls takes over 50 s on main and on head alike (one of main's own patterns); sent to the backlog.
- Round 8 · head 3c40dd0f66c7bbf5c95902f18ad16e917200e436 · 1 everyday over-block (message text read as a script, from round 7), 3 plain fail-open (redirection glued to git or its options; script word behind NAME= or --opt=; depth cap stopping open), 0 regressions · fixed in the commit that records this round
  - The coordinator's cold breaker: about 34,000 differential inputs, 0 regressions, speed within budget.
  - The everyday over-block: round 7's script reading took a message for a script; messages are skipped now (ESC-966).
  - Plain fail-opens: a redirection glued to git or one of its options, read only one way by the location rules
    (ESC-967); an inline command behind NAME= or --opt= in a quoted word (ESC-968); the scans stopped reading past
    the depth cap and called the line clean (ESC-969).
- Round 9 · head 690665f68978810699cb27080c3ff2866cf143d6 · 1 plain fail-open (a shell option ending in m hid the script, from round 8), 1 everyday over-block class (non-git words and here-doc bodies read as scripts, from round 7), 1 speed over budget (script texts re-read per reading and depth), 0 regressions · fixed in the commit that records this round
  - The coordinator's cold breaker: 60,612 differential inputs, 0 regressions against main; round 8's three fixes
    confirmed.
  - The fail-open: round 8's message rule skipped the word after any option ending in m, a shell's included
    (ESC-970). The over-block class: every word holding a blank and every heredoc body was read as a script, so a
    pull request text, a grep pattern or a message file written with cat was refused (ESC-971). Both are replaced by
    the runner list above. Speed: script texts were read again per reading and per depth, 93 s at 80 KB; they are
    worked out once per text and read once per depth, under a byte budget, at main's speed (ESC-972).
- Round 10 · head 225e4de051ad2f784776292ed1335653bbded6f0 · 2 plain fail-open (echo piped into a shell behind a wrapper or group; env -S in a cluster with the script as the next word), 1 speed over budget (repeated runner words read to the end each time), 0 regressions · fixed in the commit that records this round
  - code in languages other than shell is a known limitation (coordinator's call), not a finding
  - The coordinator's cold breaker: about 60,000 differential inputs, 0 regressions against main; round 9's three
    fixes confirmed. The fail-opens: the pipe rule took only sudo before the shell (ESC-973); env -S read only glued
    to its value (ESC-974). Speed: each repeated runner word read the words to the end, 103 s at 40 KB; now linear,
    at main's speed (ESC-975).
- Round 11 · head 6a0473ab61593f4eed813d670a8ca7f46dc016c9 · 5 plain fail-open (echo piped with no blank after the pipe; compound commands, redirections and comments after the pipe; stdin shells of the su family; abbreviated long options; fed text rule rebuilt on words), 2 speed over budget (fed pipe regex on parentheses; shell option runs), 0 regressions · fixed in the commit that records this round
  - The fed rule, the coordinator's decision: echo and printf operands are read where a word after the line's first
    pipe names a receiver, here-strings and heredoc bodies where any word of the line does, on the line's words by
    basename; a line that echoes a location command with a receiver word after a pipe is refused (an accepted
    over-block).
  - The coordinator's cold breaker: about 60,000 differential inputs, 0 regressions against main; round 10's three
    fixes confirmed. ESC-976 to ESC-979. Seen while measuring, pre-existing and outside this story: a pipe followed
    by many opening braces takes about 1.5 s at 16 KB on main and on head alike (one of main's settings rules).
- Round 12 · head 072209d70a23f232d66b23a0eb249ff3d06b67d1 · 2 plain fail-open (false here-doc starts hid later lines; here-doc bodies kept only when the start line held a receiver), 1 everyday over-block (bodies written to a file read by the built-option rules), 0 regressions · fixed in the commit that records this round
  - The coordinator's cold breaker: about 60,000 differential inputs, 0 regressions against main, and none refused
    on round 11's head but let through on this one among 4,860 generated fed inputs; round 11's fixes confirmed and
    linear. ESC-1100 to ESC-1103; the glued command option, escaped fed newlines and nested location variables were
    the round's cheap fixes (ESC-1103).
- Round 13 · head d4f889b6bd7ffc65b07c35fe0ade2f63ab584047 · 4 findings (heredoc closing-line handling, main's env rule bodies, arithmetic comment, missing restricted shell) · fixed in the commit that records this round
  - The coordinator's final cold breaker; the scratch patch was never looser than the head over 17,419 inputs and
    stricter on no everyday input. ESC-1104 to ESC-1107. Left for a new story (open on main too): comments holding an
    apostrophe, and the speed of a heredoc inside a nested command substitution.
- Round 14 · head 3ba3e72f05e4d3a0f6bb8623e6cc02f4898b5317 · 1 finding (main's env rule loses a shell-read heredoc after an unread one) · fixed in the commit that records this round
  - The coordinator's final cold breaker; ESC-1105 to ESC-1107 confirmed, no plain location fail-open. The scratch
    patch was never looser than the head over the corpus, the fuzz hits and the probe lists, with no new everyday
    over-block. ESC-1108.
- Round 15 · head 23fdc8dc4e23050bc62ba341014291337c410114 · 3 findings (a quote in a heredoc body kept as text, or in an unended body read as commands, hides the lines between bodies from the location and env rules; round 14's shell-line join over-blocks a commit-message heredoc after a shell runs earlier on the line) · fixed in the commit that records this round
  - The coordinator's final cold breaker; round 14's fix confirmed on the shipped head. The scratch patch was looser
    than the head only on the everyday over-blocks it fixes and stricter only on the round's repros, over about 18,400
    inputs, with no new everyday over-block. ESC-1109 to ESC-1112.
- Round 16 · head 83ebeded64b9beb9fcb51a7f299701643d8a4c0c · 2 findings (a heredoc sourced by `.` that isn't its command's first word is dropped from every reading; settings in a heredoc read by source or eval don't count for the lines after it) · fixed in the commit that records this round
  - The coordinator's final cold breaker; round 15's fix confirmed on the shipped head. The scratch patch was looser
    than the head on no input and stricter only on the round's repros, over about 29,000 inputs, with no new
    everyday refusal. ESC-1113 and ESC-1114.
- Round 17 · head 7253aa4dca8b4845aa443d1db6f063fbe6bb9831 · 2 findings (round 16's in-place copy of a source/eval-read body can close a quote the joined line opened, hiding a setting from main's env rule; dot_starts still misses ordinary prefixes before `.`) · fixed in the commit that records this round
  - The coordinator's final cold breaker; round 16's fix confirmed on the shipped head. The scratch patch was looser
    than the head on no input and stricter only on the round's hunt cases, over about 32,600 inputs, with no new
    everyday refusal. ESC-1115 and ESC-1116.
- Round 18 · head c1e835003d627d5a477d260c9e94030496c56b69 · 3 findings (round 17's `$(…)` rule reads `.` after a substitution-glued argument as a command, over-blocking archive commands before commit heredocs; a subscript or `${…}`/`$[…]` holding blanks or newlines hides an assignment before `.`; a quote in `$'…'` or in a nested heredoc of a sourced body hides an env export) · fixed in the commit that records this round
  - The coordinator's final breaker; round 17's fix confirmed on the shipped head. The scratch patch was looser than
    the head only on the round's over-blocks and stricter only on env fail-opens, over about 44,400 inputs, with no
    new everyday refusal. ESC-1117, ESC-1118 and ESC-1119.
- Round 19 · head 1682c5cbc6c701afb6022de6ac40cf906a27054d · 5 findings (a quoted or escaped parenthesis inside a glued substitution, or a backquoted command holding `;`/`|`, hides an assignment before `.`; round 18's sourced-body reading over-blocks a commit heredoc after a multi-line quoted message; round 18's ANSI-C reading over-blocks a message holding `$'`; a quoted or escaped `.`/`source` skips round 18's sourced-body reading) · fixed in the commit that records this round
  - The coordinator's final breaker; round 18's fix confirmed on the shipped head. The scratch patch was looser than
    the head only on message over-blocks and stricter only on the round's fail-opens, over about 108,400 inputs,
    with no new everyday refusal. ESC-1120 to ESC-1124.
- Round 20 · head cd1b34515833e64e6d9db0be5524a138c17cee4e · 2 findings (a quote inside a double-quoted substitution makes round 19's open-quote reading misread the line, so an earlier quoted separator hides the `.` and the sourced body is not read in place; the per-heredoc loop recomputes its line tests for every heredoc on a line, so a long line with many heredocs runs past the hook's timeout) · fixed in the commit that records this round
  - The coordinator's final breaker; round 19's fix confirmed on the shipped head. The scratch patch was looser than
    the head on no input and stricter only on the round's fail-opens, over about 135,900 inputs, with no new
    everyday refusal. ESC-1125 and ESC-1126.
- Round 21 · head 4fdbec03afe7542e7330b297fb32440710cabcd1 · clean
  - The coordinator's final breaker; round 20's fix confirmed on the shipped head. No input the previous head refused
    is allowed, no fuzzer finds a location fail-open, no new everyday refusal, and no shape is slower than on main.
