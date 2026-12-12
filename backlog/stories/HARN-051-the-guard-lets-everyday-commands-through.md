+++
id = "HARN-051"
epic = "HARN"
title = "The guard lets everyday commands through"
wave = 55
depends_on = ["HARN-049"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_everyday.py", "tests/data/guard_everyday.json", "tests/data/guard_dangerous.json", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-051-the-guard-lets-everyday-commands-through.md"]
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
- **find cleanups (QA-2, removing .keelokit; 326 in the corpus).** harness_words read every word of a find with an
  action as a removal target, so its starting point `.`, which holds .keelokit, removed the harness whatever the
  `-name` filter or the program -exec runs (`find . -name __pycache__ -type d -exec rm -rf {} +`, `find . -name
  '*.py' -exec grep -l x {} +`).
- **git work-tree commands with a redirection (QA-2, Claude Code's settings; 112).** git_restores_settings read a
  redirection and its target as pathspecs of `git rm`, `checkout`, `restore`, `stash` and `clean`: `/dev/null`, outside
  the root, covered the settings (`git rm old.txt 2>/dev/null`). HARN-034 round 8 kept this as an intended over-block
  until the redirections could be read as bash reads them, which HARN-049's past_redirect now does.
- **reads of the settings with a redirection (QA-2; 12).** A segment holding `>` anywhere was a write, and every word
  of it a write target, so `cat .claude/settings.json 2>/dev/null` wrote the settings.
- **a shell's or an interpreter's `-c` (QA-4, a git config key spelled through the shell; 134).** config_problem read
  the word after any `-c` as git's `-c key=value`, so `sh -c 'echo $A'`, `python3 -c "print('$HOME')"` and
  `psql -c "…$ID"` set a config key the shell builds.
- **a reference to a location variable (QA-2, names another git directory; 53).** `echo "$GIT_DIR"`, `test -n
  "$GIT_WORK_TREE"`: the variable's name as text named another location, and any expansion on such a line was refused;
  `printf '%s' "${GIT_DIR}"` was read as printf setting it.
- **the rest (QA-2 and SEC-2; 26).** `cd apps/web && pip install -e .` (pip's `install` read as install(1) copying the
  directory's contents), `git switch -c main >/dev/null` (switch's `-c` read as inline config, and a redirection on
  an inline-config line is refused whole), `cp .env.example .env 2>/dev/null` (the example seed with a redirection
  after it was a write of .env), `env FOO=1 bash -c 'echo $(date)'` (the command env runs read as names env sets).

Hunting the same families also found one hole open on main: a find with no starting point (`find -delete`, find's own
`.`) removed the harness unseen.

Does NOT do:
- Loosen any refusal of a shape that does the damage: each fix reads a narrower set of words as the ones that can do
  it (a find's `-name` filter before its actions, a redirection's target as what a redirection writes, git's own `-c`
  as config), and anything it doesn't read plainly is left to the rule as main read it.
- Read a find joined with `-o`, `!` or parentheses that removes, a `-c` script that names git or is one expansion
  (`bash -c "$S"`), an expansion with an operator (`${GIT_DIR:-x}`), or `git rev-parse --git-dir` in a substitution
  (see Known limitations).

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

Scenario: [S4] Reading a location variable moves no git
  When a line with no hook-running git reads GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE or GIT_COMMON_DIR (`echo
    "$GIT_DIR"`, `${GIT_DIR}`, `printf '%s' "$GIT_DIR"`, `test -n "$GIT_WORK_TREE"`)
  Then the Claude hook lets it through
  But an assignment, export, read, printf -v, nameref, default assignment (`${GIT_DIR:=…}`) or option that moves a
    git, and a built git on a line that reads one, stay refused

Scenario: [S5] The rest of the everyday shapes pass
  When an agent runs `cd apps/web && pip install -e .`, `git switch -c fix >/dev/null`, `cp .env.example .env
    2>/dev/null` or `env FOO=1 bash -c 'echo $(date)'`
  Then the Claude hook lets it through
  But install(1) after a `cd`, an example seed whose redirection writes a file, a `-c` before git's subcommand and an
    env setting a name the shell builds stay refused

Scenario: [S6] The everyday corpus passes and the dangerous corpus is refused
  When the 3,753 everyday commands of tests/data/guard_everyday.json are judged
  Then every one passes but the residuals listed there with their reason
  And every one of the 833 dangerous shapes of tests/data/guard_dangerous.json is refused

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
