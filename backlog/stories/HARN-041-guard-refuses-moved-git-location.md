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

What this story does NOT do:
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
  And it runs such a git, or any program but a few builtins (which may run git with the variable set)
  Then the Claude hook refuses it

Scenario: [S3] Read-only git and ordinary commits pass
  When git runs status, log, diff, show, rev-parse or another read-only subcommand with those options or variables
  Or a commit runs with git -C <dir>, with --git-dir .git and --work-tree . (the repository git finds from here), or
    plainly
  Then the Claude hook lets it through

Scenario: [S4] Every reading builds the words
  When a continuation, ANSI-C quoting, a parameter default or quotes build one of these options or variable names
  Then the guard judges it in every reading HARN-039 and HARN-040 judge, and refuses if any reading is refused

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
  project's: add, checkout, reset, fetch …), or built by the shell, is refused;
- on a line that names another location as text, a git whose subcommand or options the shell builds, or a program the
  shell builds, is refused (`o=--git-dir=…; git $o commit`);
- on a line that may set a location variable (`sets_location`), a git with a subcommand off the list, git-<name>, a
  command substitution, or a program other than git and a few builtins (`SETTLED`) is refused.

Known limitations (fail-closed, or no worse than main):
- `git -C <dir>` into a directory whose hooks the agent wrote (its own `.git`, or a hooks path its config names) is the
  same class and is let through; so is a `cd` there, in this call or an earlier one. Backstop: the person's review of
  `.keelokit/` and the hooks before they reach the trunk, the pre-commit where it runs, and CI.
- Linked worktrees made with `git worktree add`: their `.githooks` come from the branch checked out there.
- Variables set by a script the command runs, a file it sources, or an earlier Bash call's environment, are not seen.
- A name the shell builds with an expansion the readings don't spell out (a variable's value, a substitution's output)
  given to a program other than git is not seen (a setter with a built name on a git line is refused).
- The pre-commit side: git's own environment when it runs the hooks is HARN-036's allowlist.
- Over-block: a `-m` message that names a location variable next to `=`, or a setter, on a line that commits is refused
  (write the message to a file and use `-F file`, or a quoted heredoc). A moved git with a subcommand that writes no
  commit but is off the list (tag, notes, stash, submodule …) is refused. On a line that sets a location variable,
  every program but git and a few builtins is refused, and so is a git whose subcommand slot a quoted expansion fills.
- Over-block: `--work-tree .` on its own (without `--git-dir .git`) is refused, since from a subdirectory it moves the
  work tree, and the hooks with it.

## Breaker rounds
