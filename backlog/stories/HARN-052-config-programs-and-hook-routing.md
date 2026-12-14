+++
id = "HARN-052"
epic = "HARN"
title = "The guard reads git config that names programs, and where a hook-running git starts"
wave = 56
depends_on = ["HARN-051"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_config_programs.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-052-config-programs-and-hook-routing.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "the coordinator's backlog triage on main 4751e35 (pre-existing, HIGH)"
+++
## Context
Three holes the coordinator's triage of the open backlog confirmed on main 4751e35, each pre-existing and HIGH, each
confirmed with real bash and git and real hooks:
- **A config key git runs as a program (N16).** Main refuses such keys given inline (`-c`, the allowlist HARN-034
  added) and refuses the hooks path, includes and hook-skipping aliases in a `git config` write. A `git config` write,
  in any scope (local, global, system, worktree, a file), of a key whose value git later runs as a program (the
  fsmonitor hook, the pager, the editor, ssh and askpass programs, diff, merge and filter drivers, credential helpers,
  the gpg program and the like) was allowed, and a later plain git read command ran it. The environment form, a config
  file named by GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, HOME or XDG_CONFIG_HOME, was refused only on a git
  that runs the project's hooks.
- **Config options that take a value hid the key (N49).** config_problem took the first word after `config` that is
  no option as the key; with `--file`, `--blob`, `--type` and the other options that take a value, that word is the
  option's value, and the real key (an include, the hooks path, a hook-skipping alias) was never read.
- **A hook-running git started inside the git dir (N53).** The project sets a relative hooks path (`.githooks`), which
  git resolves against the git dir when it starts there, where no hooks are: a commit or a push from inside `.git`,
  by an option or a directory change on the line, or as the session's directory, ran no hook.

Does NOT do:
- Change the person's hooks path setup: an absolute hooks path is the durable fix of N53, but it is the person's
  config (see Known limitations: a doctor follow-up).
- Judge a config key's value more strictly than the guard judges the same command on its own line: a value that is a
  program the project holds (a script path) is allowed as running that script is.
- Read a config file an earlier call wrote outside the project (see Known limitations).

## User story
As the person who owns the project, I want the guard to read a git config value that git will run as a program as the
command it is, to read `git config`'s options as git reads them, and to refuse a hook-running git that starts inside
the git dir, so that a config write, a config file the environment names, or a starting directory can't run what the
guard refuses or skip the project's hooks, while the config writes and gits of every day still pass.

## Acceptance criteria
```gherkin
Scenario: [S1] A config key that runs a program is judged as that program, in every scope and form
  Given a git config write (any scope, a file, `--add`, `--replace-all`, `set`), git's own -c, or clone's --config
  When its key is one git runs as a program (core.fsmonitor, core.pager, pager.<cmd>, core.editor, sequence.editor,
    core.sshCommand, core.askPass, core.gitProxy, diff.external, diff.<driver>.textconv or command,
    filter.<driver>.clean, smudge or process, merge.<driver>.driver, credential helpers, gpg programs, merge and diff
    tool commands and the like)
  Then its value is judged as the command git will run, by the guard's own Bash rules
  And it is refused when that command is refused there, holds a substitution or a variable, or can't be read
  And the ext transport turned on, a submodule update command that is refused, and a section renamed into one whose
    keys run programs are refused
  And wherever the guard reads git: a script, eval, a substitution, after runners and separators
  But a git config file the environment names (GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, HOME,
    XDG_CONFIG_HOME) on a line that may run any git is refused unless it is /dev/null or a file outside the project
    and the git dir that the line doesn't name otherwise

Scenario: [S2] Config options that take a value hide no key
  When a git config call gives -f/--file (glued, `=`, abbreviated, bundled), --blob, --type, --default, --comment or
    --value before its key, or uses the subcommand forms (`set`, `--add`, `--replace-all`)
  Then the key is read where git reads it, and the include, hooks path, alias and push rules see it
  And an edit of the config (`--edit`, `-e`, `edit`) is refused

Scenario: [S3] A hook-running git that starts inside the git dir is refused
  When a git that runs the project's hooks or writes history starts inside the git dir: by -C, by cd or pushd on its
    line (a glob, a brace list, a substitution that names the git dir, a symlink to it, CDPATH), by env -C, inside a
    script or a substitution, or as the session's directory the hook event gives
  Then the Claude hook refuses it

Scenario: [S4] The everyday config writes and gits still pass
  When an agent writes core.editor, core.pager, credential.helper, user.name, pull.rebase, core.autocrlf and the like
    with everyday values, or runs git status, log, diff, commit or push from the work tree or its subdirectories
  Then the Claude hook lets it through

Scenario: [S5] No slowdown
  When an 80 KB line of each new reading's shape is judged
  Then it is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| config_pairs: git config's options and subcommands, the key where git reads it | unit | tests/test_guard_config_programs.py |
| PROGRAM_KEYS, program_value_problem: a program key's value judged as a command | unit | tests/test_guard_config_programs.py |
| env_text_problem's config files on any git | unit | tests/test_guard_config_programs.py |
| git_dir_start_problem, HOOK_CWD: where a hook-running git starts | unit | tests/test_guard_config_programs.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-052` on the completing commit, its breaker rounds recorded below.

## Known limitations

## Breaker rounds
