+++
id = "HARN-052"
epic = "HARN"
title = "The guard reads git config that names programs, and where a hook-running git starts"
wave = 56
depends_on = ["HARN-051"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_config_programs.py", "scripts/unit_shard.py", ".github/workflows/ci.yml", "tests/test_scripts.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-052-config-programs-and-hook-routing.md"]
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

## Result (2026-12-14)
- PROGRAM_KEYS and program_value_problem (S1): a config write of a key git runs as a program, wherever the guard reads
  a git config call (config_problem's pairs, git's -c and --config-env, clone's --config; config_write_words, which
  reads a git the shell spells with quotes or escapes, a script, eval and a substitution), is judged as the command
  it names, by bash_problem nested (a credential helper's or a submodule update's `!command` read past its `!`):
  refused when that command is refused on its own line, or when it holds a substitution, a variable or a glob, or
  comes from the environment (--config-env). The ext transport turned on (protocol.allow, protocol.ext.allow other
  than never) and a section renamed into one that holds such keys from another (config_rename_problem) are refused.
  A shell write of the user's own config files (~/.gitconfig, the XDG one, /etc/gitconfig) is refused as .git/config's
  is (git_internal, user_git_configs). ESC-1250.
- config_file_unsafe (S1): a config file GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM or GIT_CONFIG names, or the one git reads
  under HOME or XDG_CONFIG_HOME, on a line where git_could_run (not only a hook-running git, as before) is refused
  unless it is /dev/null or a plain absolute path whose files are outside the project and its git dir (real paths),
  on a line that names neither its last part (of the file git reads, `..` resolved), the variable again, `.gitconfig`
  nor `.config`, and that writes no file (a redirection to anything but /dev/null or a descriptor, or a writing
  program, round 1); a fresh temporary directory or file (`$(mktemp -d)`, `$(mktemp)`) with no TMPDIR on the line is
  allowed.
- config_positionals and config_pairs (S2): git config's options read as git reads them (-f/--file, --blob, --type,
  --default, --comment, --value, glued, `=`, abbreviated, in a short bundle; `--`), the subcommand forms with and
  without their subcommand, and every word git's grammar takes for a key with the word after it; config_problem's
  include, hooks path, alias and push rules and the program rule read every such pair. An edit stays refused as on
  main (config_write_words). ESC-1251.
- git_dir_start_problem and HOOK_CWD (S3): a line that may run a git that runs the hooks or writes history
  (hooked_somewhere) is refused when the session's directory (the hook event's cwd, which Claude Code keeps between
  calls) is in the git dir, or a directory change on the line or in a script it runs (cd, pushd, chdir, git's -C joined
  as git joins them, env's -C or --chdir) lands in it from the session's directory or from where the earlier changes
  went (symlinks resolved, `.git` in any case, a glob or a brace list matched); beside a git that plainly runs the
  hooks, also when the shell builds a directory (other than the plain forms `$(git rev-parse --show-toplevel)`,
  `$(pwd)`, `$HOME`, `$PWD`, `$OLDPWD`, `$TMPDIR`) on a line whose text names the git dir (`.git`, `--git-dir`,
  GIT_DIR), or the line sets a variable a change reads (HOME, OLDPWD, PWD, CDPATH, TMPDIR), and when it holds more
  than 256 directory changes (fail-closed, linear). git_dirs reads the git
  dir and its common dir without running git. ESC-1252.
- Speed (S5): the 80 KB lines of each new shape are decided in about 1 to 6 s, as main's (1 to 8 s); the long lines of
  ESC-279, HARN-039, HARN-046, HARN-048 and HARN-049 as main.
- Round 1: a config file the environment names is refused on a line that writes a file, its name read from the file
  git reads (`..` resolved); `$(mktemp -d)` and `$(mktemp)` with no TMPDIR on the line pass; a link the line makes
  (ln, link, cp's symbolic-link option) refuses a directory change beside a hook-running git; reads of an include
  pass again, as on main.
- Round 2: PROGRAM_KEYS also holds tar.<format>.command, trailer.<token>.command and cmd, gc.recentObjectsHook and
  guitool.<name>.cmd; a program value that runs a shell, xargs or an interpreter (RUNS_STDIN), holds a placeholder
  (but git-lfs's and git-crypt's filters, and git merge-file as a merge driver, since round 6), or names the harness,
  the hooks, Claude's settings or git's dir in a word or an option's value, is refused; config_write_words reads git's own git-config program and a git the shell builds,
  refuses git config fed by xargs or parallel, a key word with a glob, and a brace list that yields a key; a plain
  form of a directory (`$PWD/.git`) is read with the path after it; env's bundles and abbreviations of -C and
  --chdir and sudo's -D are directory changes; the mktemp form passes only on a line that writes nothing and names
  the variable nowhere else; a HOME's `config` is no name of its file.
- Round 3: start_moves reads each value of env's, sudo's, unshare's and nsenter's directory options once (a later
  one read, linear), skipping sudo's other valued options; a line that runs a hook-running git and changes directory
  with find's -execdir or -okdir or a loop over a glob, or with xargs, parallel or find when they run git, a directory
  change, a runner, a shell or an interpreter (since round 6), is refused (RUNTIME_DIRS); config_reads takes a read
  option only before the key, as git does (a read option after it is a value pattern of a write); clone's --config
  abbreviated is read; STDIN_PROGRAMS adds the programs, and versioned interpreters, that run what git feeds them;
  CONFIG_FILE_SET refuses a config-file variable set by a default (`${NAME:=…}`), printf -v, read, mapfile or a
  nameref on a line that may run git.

## Known limitations
- A config file outside the project that an earlier call wrote (the environment form reads only this line), and a
  config value that is a program the project holds (a script path), are allowed: running that script is allowed too.
  The script's content may change later.
- Keys that make git write or run elsewhere but are no program of this repository's commands (trace2 targets,
  init.templateDir for a new repository, a remote URL of the ext transport while it is off) are read as before.
- A shell write of a user config file through a name the guard can't expand (a variable other than HOME, a `cd` into
  the home first) is read as before (main's reading of .git/config writes shares it); so is one by a program whose
  output option names it (dd's of=, curl -o, wget -O, rsync), as main reads .git/config's.
- A directory the shell builds from pieces none of which names the git dir (a substitution that assembles the name,
  a variable built in steps) is not read for where a git starts: main's tests keep `git -C "$dir" commit` allowed.
  An interpreter or a script on the line that writes a config file the environment then names, under a name it
  builds, is not read either (the line is read for the file's name, the variable and `.gitconfig`).
- The order of a line's commands is not read for where a git starts: a hook-running git before a `cd .git` on the
  same line is refused too. A link to the git dir made on the line by a program other than ln, link or cp's
  symbolic-link option (an interpreter) is not read before it exists.
- A program that changes its own directory before running git (`make -C`, a package manager's prefix option, a
  script file) is not read for where its git starts.
- Over-blocks, each refused where main allowed it: a directory the shell builds before a git that runs the hooks on a
  line that mentions `.git` (a commit message's included), a line setting HOME, PWD, OLDPWD, CDPATH, TMPDIR or
  DIRSTACK, or turning on cdable_vars, beside a directory change and such a git, more than 256 directory changes; a program key's value holding
  `$`, a backquote or a glob (a credential helper written as a shell function that reads a variable); the ext
  transport set to anything but never; a section renamed into one that holds program keys; a config file the
  environment names on a line that names the file, the variable, `.gitconfig` or `.config` again.
- A program key's value that runs a shell, xargs or an interpreter on what git feeds it, or that holds a placeholder
  git fills with a path (but git-lfs's and git-crypt's filters, and git merge-file as a merge driver), is refused
  whatever it runs (rounds 2 and 6): a custom textconv in Python or a merge driver with `%A` is refused where main
  allowed it. So is a value that runs a runner (nice, nohup, timeout, setsid…) or assignments only (round 5); emacs
  as the editor passes unless given options that run code. A value's own options read as a
  shell would (an ssh ProxyCommand) are judged as main judges them on their own line.
- A session whose directory is inside the git dir is refused any hook-running git, the way out (`cd .. && git commit`)
  included; a config-home variable built from a variable for a program that may run git (`XDG_CONFIG_HOME=$HOME/.config
  nvim .`) is refused, as the design reads an unread value.
- The durable fix of N53 is an absolute hooks path (core.hooksPath set to the project's `.githooks` by its full path),
  which is the person's config: a doctor follow-up that reports a relative hooks path and offers the absolute one.

## Breaker rounds
- Round 1 · head 2cc30b491c5c78d42aea5535849c9546375c0a79 · 5 findings (a config file the environment names, written on the line under a name it builds or through a directory's `..`; a link to the git dir made on the line; a fresh temporary home refused and reads of an include refused, both allowed on main) · fixed in the commit that records this round
- Round 2 · head c33c416bea5e5344afef29e776e9ff057a9e5ed1 · 8 findings (a plain directory form with the git dir after it; env's and sudo's other spellings of a directory change; keys git runs missing from the list; a key the shell builds by a brace list or a glob; git config through xargs, a built git or git's own git-config program; a program value that runs what git feeds it or writes what an option or a placeholder names; a fresh temporary directory the line writes into; an over-block of a HOME beside git's config subcommand) · fixed in the commit that records this round
- Round 3 · head 23c4a82cd5a7cea0338122c7a9e74e8a7b350a84 · 7 findings (env's directory value read twice, missing a later one and quadratic on long lines; a read option after the key, which git takes for a write; clone's --config abbreviated; programs that run what git feeds them under other names or versions; a config-file variable set by a default, printf -v or set -a; a directory handed at run time by xargs, a glob loop or find's -execdir, and unshare's and nsenter's; sudo's valued options before its -D) · fixed in the commit that records this round
- Round 4 · head 7c918576106532b7442984da52a350aa7bcbbb49 · 1 finding (a git option's value spelled `config` hid the config subcommand, so `git --namespace config --namespace --get config <program key|include|alias|+push> …` wrote it unread — the harness deleted on the next ext-diff, the hooks path repointed by the include) · fixed in the commit that records this round
- Round 5 · head 3160742f94f121dac142e4ebcf230bed647c5b52 · 7 findings (a word named git before the real git, another program's option value, hid the `+` refspec and mirror rules main read — a regression, `env -u git git config remote.origin.mirror true` then a plain push force-pushed; `.git` glued to an expansion or a pattern after one, directly or in a variable the line sets, `cd "$E".git`, `cd "$(git rev-parse --show-cdup).git"`, `cd $E.gi?`, missed by the git-dir text; a redirection between git's, cd's or env's options, --shallow-file's value and env's split string hiding a start in the git dir; a program value that runs the words git hands it, nice, nohup, timeout or assignments only, `diff.external nice` ran a changed script; a config file in the git dir by another name, a submodule's `.git/modules/<name>/config` and a worktree project's common config by its real path; over-blocks of a commit message that says read and home, and of emacs as the editor) · fixed in the commit that records this round
- Round 6 · head c4f6bac804e4f1a3ca2541db3e961f8b49f455fa · 8 findings (a named descriptor redirection, `{fd}>/dev/null`, after a git option hid git's config subcommand — a regression, `git -P {fd}>/dev/null config remote.origin.push +main` then a plain push force-pushed — and between cd's, pushd's or env's options hid a start in the git dir; a placeholder value whose program is git wrote the path git fills in, `filter.x.clean 'git rm -q %f'` or `git diff --output=%f`, which rewrote the harness on the next status or add; a plain directory form glued to `.git` unquoted, `cd $(pwd)/.git`, `cd $PWD/.git`; pushd's -n and cdable_vars; a config home set by getopts, by read after a prefix's option or by env's glued or long split string; the git dir's config reached as the directory, `cp evil/config .git`, through its commondir or through a link the line makes; an over-block of a hook-running git beside xargs or find that run sed, wc or a formatter) · fixed in the commit that records this round
- Round 7 · head d079229c15fea9119f9a930ca9b6e7349d602900 · 2 findings (a copy, move or install into the git dir by a -t option spelling git_dir_destination didn't parse — a short cluster `cp -rt .git`, `install -Dt .git`, `mv -ft .git`, a glued `cp -at.git`, the long option abbreviated `cp --target .git`, `--targ=.git` — rewrote .git/config and the next git ran its core.fsmonitor; a config home set through env's -S whitespace escape `env -S'\_HOME=h' git status`, where `\_` is a separator, so env sets HOME=h, but the guard read the string with shell quoting and missed it) · fixed in the commit that records this round
- Round 8 · head b125bedf56efea6bfc7854357c083025448d44c6 · 7 findings (a git the shell builds, as an unquoted substitution or before git's own options, wrote a key git runs unread — `$(which git) config core.fsmonitor 'rm -rf .keelokit'`, `"$G" -C . config …` — and `$( echo git ) config include.path …`, which main refused, a regression; a declarer's quoted assignment set the config home, `export "HOME=h"`, `export H"OME"=h`; GIT_CONFIG_KEY_n's key glued to the separator after it, `export … GIT_CONFIG_KEY_0=core.fsmonitor; git status`; env -S's whitespace escapes in a git config write, `env -S'git\_config\_core.fsmonitor\_"rm -rf .keelokit"'`, or in its own -C, `env -S'-C\_.git' git push`; a redirection after a copy into the git dir, `cp evil/config .git 2>/dev/null`; bash's DIRSTACK and popd starting a push in the git dir, `pushd . && DIRSTACK[1]=.git && popd && git push`; an 80 KB line of copy or link words, `ln ln ln …`, `mv a b & mv a b & …`, or of git words an earlier git's options took, `git -C git> git -C git> …`, read each word over the rest of the line, past the hook's budget on head) · fixed in the commit that records this round
- Round 9 · head 8f5d03482ec6bb8f45b8013b1cefabb763f23ef2 · clean (no blocking finding: regressions, in-scope fail-opens, over-blocks, speed and tests all checked)
