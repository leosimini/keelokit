+++
id = "HARN-051"
epic = "HARN"
title = "The guard lets everyday commands through"
wave = 55
depends_on = ["HARN-049"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_everyday.py", "tests/test_guard_corpora.py", "tests/test_guard_settings.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-051-the-guard-lets-everyday-commands-through.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "over-blocks of everyday commands confirmed on main b81bf0b (HARN-048's Does NOT do: main's over-blocks, their own story)"
+++
## Context
The Claude PreToolUse guard refuses commands an agent runs every day, confirmed on main b81bf0b. A corpus of 3,753
everyday agent commands (git workflows, package managers, test runners, find and xargs cleanups, redirections to
/dev/null, shell `-c` wrappers, environment variable echoes) had 617 refused on main, in six families, each with one
cause:
- **find cleanups (QA-2, removing .keelokit; 293 in the corpus).** harness_words read every word of a find with an
  action as a removal target, so its starting point `.`, which holds .keelokit, removed the harness whatever the
  `-name` filter or the program -exec runs (`find . -name __pycache__ -type d -exec rm -rf {} +`, `find . -name
  '*.py' -exec grep -l x {} +`).
- **git work-tree commands with a redirection (QA-2, Claude Code's settings; 103).** git_restores_settings read a
  redirection and its target as pathspecs of `git rm`, `checkout`, `restore`, `stash` and `clean`: `/dev/null`, outside
  the root, covered the settings (`git rm old.txt 2>/dev/null`). HARN-034 round 8 kept this as an intended over-block
  until the redirections could be read as bash reads them, which HARN-049's past_redirect now does.
- **reads of the settings with a redirection (QA-2; 9).** A segment holding `>` anywhere was a write, and every word
  of it a write target, so `cat .claude/settings.json 2>/dev/null` wrote the settings.
- **a shell's or an interpreter's `-c` (QA-4, a git config key spelled through the shell; 132).** config_problem read
  the word after any `-c` as git's `-c key=value`, so `sh -c 'echo $A'`, `python3 -c "print('$HOME')"` and
  `psql -c "…$ID"` set a config key the shell builds.
- **a reference to a location variable (QA-2, names another git directory; 53).** `echo "$GIT_DIR"`, `test -n
  "$GIT_WORK_TREE"`: the variable's name as text named another location, and any expansion on such a line was refused;
  `printf '%s' "${GIT_DIR}"` was read as printf setting it.
- **the rest (QA-2 and SEC-2; 27).** `cd apps/web && pip install -e .` (pip's `install` read as install(1) copying the
  directory's contents), `git switch -c main >/dev/null` (switch's `-c` read as inline config, and a redirection on
  an inline-config line is refused whole), `cp .env.example .env 2>/dev/null` (the example seed with a redirection
  after it was a write of .env), `env FOO=1 bash -c 'echo $(date)'` (the command env runs read as names env sets).

A test of another story changed its expectation, approved by the coordinator, whose round-8 call it pinned:
tests/test_guard_settings.py's test_HARN_034_S1_git_work_tree_commands_with_a_redirect_are_refused held the git
work-tree commands with a redirection refused until redirections could be read as bash reads them; HARN-049's
past_redirect reads them, so its six shapes now pass, and the test adds the redirect-target and built-target shapes
that stay refused.

Hunting the same families also found one hole open on main: a find with no starting point (`find -delete`, find's own
`.`) removed the harness unseen.

Does NOT do:
- Loosen any refusal of a shape that does the damage: each fix reads a narrower set of words as the ones that can do
  it (a find's `-name` filter before its actions, a redirection's target as what a redirection writes, git's own `-c`
  as config), and anything it doesn't read plainly is left to the rule as main read it.
- Read a find joined with `-o`, parentheses, or a `!`/`-not` that negates anything but one test primary, that
  removes, a `-c` script that names git or is one expansion
  (`bash -c "$S"`), an expansion with an operator (`${GIT_DIR:-x}`), or `git rev-parse --git-dir` in a substitution
  (see Known limitations).
- Spare a find with an action anywhere but as the whole command (round 5 narrowing): a find with an action is spared
  only when it is the whole command, one simple find, optionally ending in 2>/dev/null, >/dev/null or 2>&1 (up to two
  of them), its first start maybe `$PWD`. On any other line it is read as main reads it, and a find with no starting
  point is read with find's own `.`. Run the find as its own command.

## User story
As the person who owns the project, I want the guard to let the cleanups, redirections, shell wrappers and variable
echoes an agent runs every day through, so that it stops refusing ordinary work while every command that really
removes the harness, writes the settings, sets a git config key through the shell or moves git's directory is still
refused.

## Acceptance criteria
```gherkin
Scenario: [S1] A find that can't reach the harness passes
  Given a find whose starting points are plainly spelled and hold .keelokit only as an ancestor
  When a `-name` or `-iname` before its first action matches neither .keelokit, bin, .githooks nor a file of
    .keelokit/bin or .githooks (an AND chain), or every program it runs only reads (grep, cat, wc, ls, head …)
  Then the Claude hook lets it through
  But a find with no such filter that removes (`find . -exec rm -rf {} +`, `find . -delete`, `find -delete`), one
    started in .keelokit, one whose filter matches a protected name (`.*`, `b*`, `bin`, `guard.py`, `*.py`), one
    joined with `-o`, `!` or parentheses that removes, one whose -exec names the harness, and one whose pattern the
    shell builds are refused

Scenario: [S2] A redirection writes only its target
  When a git checkout, restore, rm, stash or clean, or a reader (cat, jq, grep, diff, wc …) of the settings, redirects
    its output or errors (`2>/dev/null`, `>/tmp/out`, `&>/dev/null`, `2>&1 | tail`)
  Then the Claude hook lets it through
  But a redirection whose target is `.claude/settings.json` or `settings.local.json` (any operator, spaced or glued,
    `~/`, `./`, after a `cd .claude`), a pathspec that covers them, and a target the shell builds stay refused

Scenario: [S3] A shell's or an interpreter's script is no git config
  When `sh -c`, `bash -c`, `su -c`, `python3 -c`, `psql -c` (by any runner) run a script holding `$…` or backquotes
    and naming no git
  Then the Claude hook lets it through
  But git's own `-c` with a built key, a program the shell builds given `-c`, a script that runs git with a built
    key, a script that is one expansion and git's config environment set with a built key stay refused
  And a script that is not its line's first command, on a line with a `;` or input fed, run by a program given an
    option, an assignment or xargs, or whose word the shell expands (a brace list, a glob) is read as main reads it
    (round 11), and so is one after a word the line's shell builds, or run by a shell given more than plain flags
    before its -c (round 12), and one run by zsh or after a word that is no plain runner (round 13), and one run by
    python, by a program named by a path out of the system's directories, or by a shell given an option that reads a
    startup file (`ksh -E`, `-o rc`, `-o interactive`, `-o login`) (round 14)

Scenario: [S4] Reading a location variable moves no git
  When a line with no hook-running git reads GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE or GIT_COMMON_DIR (`echo
    "$GIT_DIR"`, `${GIT_DIR}`, `printf '%s' "$GIT_DIR"`, `test -n "$GIT_WORK_TREE"`)
  Then the Claude hook lets it through
  But an assignment, export, read, printf -v, nameref, default assignment (`${GIT_DIR:=…}`) or option that moves a
    git, and a built git on a line that reads one, stay refused

Scenario: [S5] The rest of the everyday shapes pass
  When an agent runs `cd apps/web && pip install -e .`, `git switch -c fix >/dev/null`, `cp .env.example .env
    2>/dev/null` or `env bash -c 'echo $(date)'`
  Then the Claude hook lets it through
  But install(1) after a `cd`, an example seed whose redirection writes a file, a `-c` before git's subcommand and an
    env setting a name the shell builds stay refused

Scenario: [S6] The everyday corpus passes and the dangerous corpus is refused
  When the 3,753 everyday commands of tests/test_guard_corpora.py are judged
  Then every one passes but the residuals listed there with their reason
  And every one of the 832 dangerous shapes of tests/test_guard_corpora.py is refused

Scenario: [S7] No slowdown
  When the everyday corpus is judged
  Then it is decided within a few seconds, as on main
  And an 80 KB line of each new reading's shape is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| find_spared, find_starts: the starting points, the AND chain, the readers | unit | tests/test_guard_everyday.py |
| plain_redirects_out in git_restores_settings; reader_targets, redirect_targets | unit | tests/test_guard_everyday.py |
| script_c in config_problem | unit | tests/test_guard_everyday.py |
| location_refs_out in location_problem and sets_location; env's command in setter_names | unit | tests/test_guard_everyday.py |
| PACKAGE_MANAGERS, subcommand_c, seeds_env | unit | tests/test_guard_everyday.py |
| the everyday and dangerous corpora | unit | tests/test_guard_everyday.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-051` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-12)
- Everyday corpus (3,753 commands): main refused 617, now 78, each listed with its reason in the data. Dangerous corpus
  (832 shapes: this story's probes and the test literals of tests/test_guard*.py in these families that main refuses):
  all refused, as on main. The guard test modules pass unchanged but HARN-034 S1's, whose expectation changed (above).
- find_spared: a find's starting points, plainly spelled and holding .keelokit only as an ancestor; its expression, an
  AND chain of known primaries, with a `-name`/`-iname` before its first removing action that matches no protected
  name (.keelokit, bin, .githooks, the guard's and the hooks' file names, and what .keelokit/bin and .githooks hold);
  or only readers run, whatever the operators. Its programs' words are still judged as targets. A find with no
  starting point reads its own `.` (ESC-1249). ESC-1245.
- A negated single primary is read as narrowing (round 1): `find . -name X -not -path … -exec rm -rf {} +` is read,
  X still matching no protected name.
- The protected names also hold the settings, the registry, state.toml, the corrections file, `.claude` and git's
  internals (round 1).
- Round 2 tightenings: a find's program words built from the match or handed to a shell or interpreter, a find whose
  output something runs on, readers that run or write, a shell moved before the find, glibc's name dialect, operands
  naming the harness or hooks, .env seeding onto a .env only, -c scripts handed target arguments, env's bundled
  options and sudo, package-manager target directories, git's pathspec magic from the top, a target glued to another
  redirection, and a reader's redirection into the guard, the hooks or a harness-named file are each left to the
  rule as main read them.
- plain_redirects_out in git_restores_settings: a redirection, its target and pieces are no pathspec, unless its words
  hold an expansion; the settings check on the raw words is unchanged. reader_targets: for a reader (SHELL_READERS)
  naming no writing program, only its redirections' targets are written (every word when a `>` is glued inside one).
  ESC-1246.
- script_c: a `-c` right after a shell or an interpreter (up to three of its options before), whose script names no
  git and is not one expansion, sets no git config. ESC-1247.
- location_refs_out: on a line with no hook-running or built git, a plain `$NAME` or `${NAME}` of a location
  variable names nothing; sets_location reads a reference as no name given to a setter (a built name still is);
  setter_names ends env's names at the command env runs (`-u`'s value and `-S`'s string still read). ESC-1248.
- PACKAGE_MANAGERS (`pip install` is no install(1)), subcommand_c (`git switch -c`, `git branch -c` right after git),
  seeds_env (a redirection to /dev/null or a descriptor after the example seed).
- Speed: the corpus in about 6 s (main 5.4 s); the pathological `-c` lines of ESC-279 as main (a bounded look-back).
- Round 5 narrowing: find_spared is consulted only when the hook's own command is one simple find (find_alone; its
  first start maybe `$PWD`, up to two trailing redirections to /dev/null or a descriptor), never for a script, an eval
  string or a substitution it runs (harness_removal's `top`, part of its cache key). The line readings rounds 2 to 4
  added for finds on compound lines (a moved shell, output used, PATH set) are removed with it.
- Round 6: find_alone also requires each word holding an unquoted `*` or `?` to match nothing in the root (bash hands
  it to find as written); find_spared refuses any glued `{}`, quoted or not, and protects a start's own name as find
  gives it (`..` for `src/..`); a find read as main reads it also judges the paths its programs build from the match
  (find_program_targets: `.keelokit{}` read with each start in place, -execdir's glued `{}` and `..` left to the rule).
- Round 7: find_alone_literal also globs each word byte by byte, as bash does in the C/POSIX locale (`?` one byte);
  find_program_targets reads a word that climbs from the match (`{}/../..`, or a relative -execdir word) at each depth
  of the match below its start up to the climb (R6 refused any climb under -execdir), a relative -execdir word beside
  each start too, and the pathspec magic of a git the find runs from the top, and judges what each reading names (the
  harness, Claude's settings or directory, the live hooks, git's config or hooks), and a script's words under -execdir
  as relative words; a climb in a script or an option is left to the rule. A find that may write started at Claude's
  settings, the hooks while they are on, or git's config and hooks is left to the rule (`.claude` or `.git` whole only
  with a `-name` clear of the settings, or of git's config and hooks); a reader, or a cp handed the match only as its
  source, writes no match.
- Round 8: a word written quoted or escaped that reads as a redirection operator (`'2>'`, `"<"`, `2\>`) is an
  argument, not a redirection (quoted_ops): the pathspec after it stays in git rm/checkout/restore's reading, the
  settings reader's real redirection after it is still seen, and a `-c` script's handed words keep it as a target;
  find_spared reads every program word (a quoted operator there is an argument too); xxd's second operand is its
  outfile, so xxd with two operands is no reader.
- Round 9: a reader's segment that runs a command of its own (a command substitution, backquotes or a process
  substitution) is read the way main reads it, every word a target: what that command writes is no redirection of
  the reader's, and a `<(...)` is an operand (xxd's input); a `-c` script's handed words are read with no pieces, so a
  word equal to a redirection's glued target (`<.keelokit .keelokit`) is handed; a script handed a word that may name
  the harness, the hooks, the settings, git or a .env (or one the shell builds) is read as before, whatever it runs,
  since a list of the programs that write misses many (`sed -E -i`, `sort -o`, `gzip`); a shell's script handed words is
  also judged with them in place (`sh -c '"$@"' _ rm -rf .keelokit` is `rm -rf .keelokit`), and one whose
  positional parameters can't be read plainly (`${@:2}`, `shift`, `set --`, more than 32 words) is read as before.
- Round 10: round 9's handed-word rewrite is gone (handed_script, handed_args, HANDED_PROTECTED and the script it
  added to the inner reading): each new reading of bash's let something through (a bare `$@` splitting a handed word,
  a `for x do`, a handed `.env_prod`, a word glued to `".claude/$1"`, su, a script built beside other text, words
  xargs hands at run time). In its place, one rule in script_c: a `-c` script (a shell's, su's or runuser's, or an
  interpreter's) is read as before, as main reads it, when words are handed to it on the line (handed_words), when it
  reads its parameters, whoever hands them (SCRIPT_ARGS: a `$` before anything but a name, `$(` or `${name`, so `$1`,
  `"$@"`, `$*`, `$#`, `${1}`, `${!i}`, an escaped `\$1`; BASH_ARGV, /proc/, getopts, a `for` or `select` with no
  list, a `read`, `mapfile` or `readarray` run as a command, whose input is words handed at run time too), when the
  line's shell builds any part of it (outer_built: a `$name`, `${`, `$(` or a backquote outside single quotes, `bash -c
  "true; $S"`), or, an interpreter's, when it reads its argv or its input (INTERPRETER_ARGS). Any other script is
  judged as a command of its own, as before (ESC-287), so what it runs is read as at the top level.
- Round 11: a `-c` script gets data from its line in more ways than words: its standard input (`echo .keelokit | sh -c
  'rm -rf $(cat)'`), the environment its command or an earlier one sets (`D=.keelokit sh -c 'rm -rf "$D"'`, `export
  D=...;`, a sourced file, `cd`'s OLDPWD, an imported `BASH_FUNC_`, read before a function or a loop runs the script
  or as an eval string), the directory a runner's option moves it to (`env -C .keelokit`), words xargs hands at run
  time with no pipe on the line (`xargs -a list -I{} sh -c 'rm -rf {}; ...'`, read past SCRIPT_ARGS through ps or a
  quoted `g""etopts`), and a script word the shell expands (`bash -c {,'rm -rf .keelokit; : $HOME'}`, a glob). A list
  of the ways a script reads them misses some, so script_c reads a script as before, as main reads it, unless it is
  alone: the line's first command, at the top (config_problem's `nested` for a -c script's, an eval string's or a
  substitution's), with no `;`, newline, function, `<` or `>(` on the line (a pipe, `&&` or `||` after it is fine),
  run by a program given no option, assignment, xargs, parallel or fd before it, and with no brace list or glob in
  its word (outer_built). SCRIPT_ARGS is also read with
  the quotes dropped. Twenty everyday corpus entries (`xargs -I{} sh -c ...`, `env FOO=1 bash -c ...`) join the
  residuals (57 now).
- Round 12: an alone script still got data from its line through a word before its program that the line's shell
  builds, which env or sudo then reads as an assignment or an option (`env D?.keelokit bash -c 'rm -rf "$D"'` beside a
  file named `D=.keelokit`, `env [-]C .keelokit sh -c ...`), and through a shell's own option that makes it read a file
  before the script (`bash --rcfile rc -i -c 'rm -rf "$D"'`, `--init-file`, `-i`'s ~/.bashrc, `-l`'s ~/.profile).
  script_c now also reads a script as main reads it when a word before its program is in outer_built (a glob, a brace
  list, an expansion), or when a shell (or su, runuser, sg, script) is given anything but SHELL_FLAGS between its name
  and its -c (bundles of `aBCeEfhHkmnpPtTuvx`, `-o`/`-O` with an option's name, `--norc`, `--noprofile`, `--posix`).
- Round 13: an alone script still got data from its line through a runner before its program that loads the
  environment from the project's files (`dotenv run bash -c 'rm -rf "$D"'` with D in .env, `pnpm exec bash -c 'rm -rf
  "$PNPM_PACKAGE_NAME"'` with the name in package.json), through `coproc`, whose input the line feeds after a `&&`
  (`coproc bash -c 'rm -rf "$(head -n1)"' && echo .keelokit >&"${COPROC[1]}"`), and through zsh, which reads
  ~/.zshenv before any script. script_c now also reads a script as main reads it when a word before its program is
  not one of PLAIN_RUNNERS (env, sudo, nice, nohup, time, command, exec, `!`, timeout with its duration), or when the
  program is zsh. Twenty everyday corpus entries (`docker exec app sh -c ...`, `zsh -c ...`) join the residuals (77
  now).
- Round 14: an alone script still got data from a file read before it runs: through a shell option SHELL_FLAGS let
  through that makes the shell read a startup file (`ksh -E -c 'rm -rf "$D"'` and `ksh -o rc`/`-o interactive` read
  ~/.kshrc or $ENV, `ksh -o login` ~/.profile, `dash -o interactive` $ENV), through python, which runs its site
  directories' .pth files and usercustomize (~/.local, a project's .venv) and imports the project's modules first
  (`python3 -c 'import os; os.system("rm -rf $D")'` with D set by a .pth file), and through a program named by a path
  into the project (`./bash -c 'rm -rf "$D"'`). script_c now also reads a script as main reads it when -o names an
  option outside SET_OPTIONS, -O names extdebug, a shell but bash is given -E, the program is python (RC_PROGRAMS, with zsh), or a
  program or runner word holding a `/` is not in a system directory (SYSTEM_BINS). One everyday corpus entry
  (`python3 -c 'print("$HOME")'`) joins the residuals (78 now).

## Known limitations
Still refused, as on main: a find joined with `-o`, parentheses, or a `!`/`-not` that negates anything but one test
primary, that removes, a removing find with no `-name`
filter (`-empty -delete`), a non-reader program on a filter matching a guard file (`-name '*.py' -exec python3 …`),
an expansion with an operator of a location variable (`${GIT_DIR:-x}`), `$(git rev-parse --git-dir)`, a `-c` script
that names git or is one expansion (`bash -c "$S"`), `git clean -X` with a dry run, a JavaScript package manager's
`install .` after a `cd` (CPY-1 keeps their names out of the guard), and reading a location variable on a line that
runs a hook-running git (`echo "$GIT_DIR"; git commit`, test_guard_location's expectation kept).
A `-c` script handed words, reading its positional parameters, or built by the line's shell is read as main reads it
(round 10), so everyday ones are refused again, as on main: `sh -c 'cd "$1" && make' _ apps/web`, `bash -c 'echo
"$1"' _ x`, `xargs -n1 sh -c 'echo "$0"'`, `bash -c "echo $HOME"` (write `bash -c 'echo $HOME'`). Scripts with none of
these stay allowed: `bash -c 'cd apps/web && pnpm test'`, `bash -c 'echo $HOME > f'`, `sh -c 'for f in *.ts; do echo
$f; done'`.
A `-c` script that is not its line's first command, or whose line has a `;`, a newline, a function, input fed
with `<`, a runner given an option or an assignment, or xargs, is read as main reads it (round 11), so these are
refused again, as on main: `xargs -I{} sh -c 'echo $HOME'`, `env FOO=1 bash -c 'echo $(date)'`, `cd apps/web &&
bash -c 'echo $HOME'`, `sudo -u app sh -c 'echo $HOME'` (run the script first on its line, its options and
assignments inside it; a pipe, `&&` or `||` after it is fine). So is one after a word the line's shell builds
(`timeout ${T:-60} bash -c ...`) or run by a shell given -i, -l, -s or any word that is no plain flag (`bash -l -c 'nvm
use 18 && echo $PATH'`, `su app -c ...`), round 12; plain flags stay allowed (`bash -euo pipefail -c ...`). So is
one run by zsh or after a runner that is no plain one (`docker exec app sh -c 'echo $A'`, `pnpm exec bash -c ...`,
`zsh -c 'echo $HOME'`), round 13; env, sudo, nice, nohup, time, command, exec and `timeout 60` before it stay allowed.
So is one run by python (`python3 -c 'print("$HOME")'`), by a program named by a path out of the system's directories
(`./bash -c ...`, `.venv/bin/python -c ...`), or by a shell but bash given -E (ksh's reads ~/.kshrc), an -o option outside the plain ones (`-o
rc`, `-o interactive`, `-o login`) or `-O extdebug`, round 14; `/bin/bash -c`, `ksh -e -c`, `bash -eE -c` and `bash -o
pipefail -c` stay allowed.
A program or runner named bare is trusted wherever the PATH finds it: a `bash` an earlier call planted in a user's
directory early on the PATH (`~/.local/bin/bash`, a project's `.venv/bin` activated) can hand an alone script its data
(round 15). Main lets such a planted program do the damage itself (`bash -c 'echo hi'`), so this is main's hole, not
this story's; it goes to the follow-up story with the other main-shared ones.

Accepted letter-matches (the coordinator's decision, round 2):
- A checkout with an exclusion pathspec piped to a pager-like sink is now refused, as main refuses it without the pipe.
- `git checkout -f`, `git stash push -u` or a checkout with a location variable, followed by a redirection, is allowed,
  as main allows the form without the redirection.
- A find removing a harness file that main lets `rm` remove directly (critical.toml, harness/*.md, profile.toml) is
  allowed.
- `-c` scripts that build a harness name themselves (a loop, `set --`, `read`, or a substitution inside the script) are
  allowed, as main allows the same shapes at top level.
- find removing git internals (`HEAD`, `objects`, `refs`) is refused, while main allows the plain rm of them.
- Whole-tree exclusion pathspecs (`git rm --cached ':!x'`, `':/'`) stay refused, consistent with `git rm -r --cached .`.
- A find that may write started in `.claude` or `.git` with no `-name` clear of the settings, or of git's config and
  hooks, or with an operator, is refused (round 7), while main let `rm` reach the other files there; so is one that
  runs git there (`-name '*.json' -execdir git add {} \;`), which writes nothing.
- A find whose programs read past 16 `..` in one word, or reach more than 1024 distinct paths across its starts and
  depths, is refused fail-closed (round 7: keeps the reading linear on long lines).
- A find with an action inside a compound line, a -c script, eval or a substitution is never spared, and with no
  starting point it is refused even where main allowed it (main's `find -delete` hole is closed there): run the find as
  its own command (round 5 narrowing).

## Addendum — 2026-12-14
What was built differs from the story as first written, each change made in the sections above during the build:
- Fifteen cold breaker rounds. From round 8 only regressions blocked (a shape head allowed and main refused that did
  real damage), everyday over-blocks against main, speed and test failures; holes main shares go to a follow-up story.
- From round 10 the `-c` script reading narrowed by falling back to main's reading wherever a script could get data
  from outside its own text: handed words and positionals, its line, its runner, a shell option or an interpreter that
  reads a startup or site file, a program named by a path into the project. Everyday scripts in those shapes are
  refused again, as on main: the residuals grew from 7 to 78, each listed with its reason and each refused on main
  too.

## Breaker rounds
- Round 1 · head 4840e53a269003944416fb5089ef8012f0b6e5ab · 8 findings (find cleanups by name reaching the settings, the registry/state/git config, -execdir relative operands, bracket-class name patterns, a start at or above the root named as the project, git rm with no pathspec after cd, find-family fail-opens main shares, one over-block of a negated -path) · fixed in the commit that records this round
- Round 2 · head ae9400a02a09a9f2b1596a0ec7fa9a68ef73d258 · 15 findings (find program words built from the match or handed to a shell or interpreter, a reader-only find whose output is run on, reader options that run or write, a shell moved before the find, glibc equivalence classes and non-ASCII case folding, find operands naming the harness or hooks, .env seeding destinations, settings readers that write, -c scripts handed target arguments, env bundled options and sudo, package-manager target directories, git pathspec magic from the top, redirection targets glued to another redirection, reader redirections into the guard or hooks) · fixed in the commit that records this round
- Round 3 · head c151e679569799edd83646c1bffda0eb4bb164ff · 10 findings (find output consumed later on the line, moved shell through other cd spellings, program options naming the harness or reading a file list, sed script taken from the match, PATH override, pip target abbreviations, pathspec magic parsing, reader redirection targets built by substitution or glued, rg config file, everyday pathspec-magic and .env seeding over-blocks) · fixed in the commit that records this round
- Round 4 · head f7098721a85e8a0d4c00286e528ba051294dc3bc · 10 findings (moved shell through brace lists, glued expansions, built command words and sourced scripts; find output sent to a file through other redirection forms; sinks that write a file; PATH set without a literal assignment; a find inside a -c script or eval judged without its line; quoted remover in a -c script; quoted package target option; everyday finds beside a substitution and sinks glued to a separator over-blocked; quadratic time on long lines of finds) · fixed in the commit that records this round
- Round 5 · head a3a28cf2707e48492d4d4b904de019347c3f78c5 · 6 findings (find judgments cached across the lines a script runs inside; moved shell through command words the line reading misses; PATH set by a sourced script, a trap or BASH_ENV; pipe sinks named by a path or running a preprocessor; everyday no-start finds beside a writing sink, PATH extension or brace list over-blocked) · fixed in the commit that records this round
- Round 6 · head e34dfcab32a50c5da32f0062ec7bdcc9c530fb02 · 3 findings (an unquoted glob bash expands in the root before a find alone runs; a quoted glued `{}` building a protected name from the match; program words that build a harness path from the match or climb out of -execdir's directory, on main too) · fixed in the commit that records this round
- Round 7 · head c2099e8300a403601fb9c4302a36079195f78490 · 5 findings (an unquoted glob bash expands byte by byte in the C locale before a find alone runs; a `..` past the match under -exec and a relative -execdir word beside a start outside the root; a writing find started at Claude's settings, the live hooks or git's config; git run by find with pathspec magic, these three on main too; everyday -execdir climbs main allowed over-blocked by round 6's fix) · fixed in the commit that records this round
- Round 8 · head 3a78943df221965bc973bfd5fe5145296837bc0d · 5 findings (a quoted or escaped redirection operator taking the next pathspec out of git rm/checkout/restore, also in a -c script or eval; the same operator dropping a find alone's program target or a -c script's handed target; an escaped operator hiding a settings reader's real redirection; xxd's outfile operand beside a redirection) · fixed in the commit that records this round
- Round 9 · head f992063933323fcf64c578cdef53da59b00a43f9 · 3 findings (a reader beside a command or process substitution that writes, and xxd's process-substitution input; a -c script's handed word taken for a redirection's glued target; a shell's script that runs or writes the words handed to it) · fixed in the commit that records this round
- Round 10 · head 22e1239c1b7b9fa669f035a7a95ac495ca0ccdaa · 6 findings (a bare positional that splits or globs a handed word; positional parameters read past the rewrite of a -c script; handed .env names; a handed word glued to the script's text, and su/runuser; a -c script the line's own shell builds; words a -c script gets at run time from xargs and the like, or reads from its input) · fixed in the commit that records this round
- Round 11 · head ca18990a38c2859a2d2907474f55e8b6b4d5aef0 · 7 findings (a -c script's standard input fed on the line; the environment its own command sets; the environment an earlier command on the line sets, a `cd`'s OLDPWD or a sourced file; words xargs hands at run time with no pipe, `-I` in the script's text and reads past SCRIPT_ARGS; a script word the shell builds by brace expansion or a glob; a script a function, a loop or eval runs after the line set its environment; a runner's option moving the script's directory or setting its environment) · fixed in the commit that records this round
- Round 12 · head 4c7156b8f27a3c6f8782b3e3051a1df3f25ae3d2 · 2 findings (a word before a -c script's program that the line's shell builds by a glob or a brace list, read by env or sudo as an assignment or an option; a shell's own option that makes it read a file before the script, --rcfile/--init-file with -i, -i, -l) · fixed in the commit that records this round
- Round 13 · head b94bc887380fae9b53ef6fe82e3cda6ed9942c6b · 3 findings (a runner before a -c script's program that loads its environment from the project's files, dotenv run or pnpm exec; coproc, whose input the line feeds after a `&&`; zsh, which reads ~/.zshenv before any script) · fixed in the commit that records this round
- Round 14 · head b322c0f64cc4438e6416dc1fac9f84ade606bf34 · 3 findings (a shell option that makes the shell read a startup file before a -c script, ksh's -E, -o rc, -o interactive or -o login and dash's -o interactive; python, which runs its site's .pth files and the project's modules first; a program named by a path into the project, ./bash) · fixed in the commit that records this round
- Round 15 · head 800cad5e0e2790560d54ceb9a7b06689bd69f5f3 · clean
