+++
id = "HARN-049"
epic = "HARN"
title = "The guard's git rules read past every redirection bash accepts"
wave = 53
depends_on = ["HARN-048"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_redirections.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-049-git-rules-read-past-redirections.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-048 breaker round 8 (pre-existing on main)"
+++
## Context
HARN-048's round-8 breaker found a hole open on main, confirmed with bash as the oracle: GIT_ARGS, the rest of a git
command up to a separator, read a redirection through as one token but stopped at the `|` of a clobber redirection,
so a force flag or a `+ref` after one fell outside the git command for the force-push rule. Hunting the class (every
redirection operator bash accepts, in every place, against every rule that reads git's words or command words past a
redirection) found more of it, all open on main:
- GIT_ARGS also stopped at the `&` of `&>` and `&>>` (force push, the `-n` bundle, core.hooksPath set by config).
- GIT, git's own options before the subcommand, took no redirection at all: any redirection between `git` and its
  subcommand, `2>&1` and `2>/dev/null` included, hid the whole command from every rule built on it.
- bash reads a duplication whose word starts with `-` (`>&-word`, `<&-word`, a blank after the `&` or not) as a close
  and the rest of the word as a word of its own, which no rule read as one.
- The word readers (shlex) keep a redirection glued to the word before it (`rm>f`, `git>f`, `git rm>f`) and a quoted
  target holding a blank as one word: the harness-deletion rule, the env rule's git and the alias-config rule missed
  the command.
- The word-based git readers (the settings rule's git routes, the inline-config and alias readers) stopped at a
  redirection before the subcommand or the config key.

Does NOT do:
- Change any reading the guard has: each fix widens a redirection token, skips a redirection where a reader stopped
  at it (a word no subcommand, so never looser), or adds a reading judged beside the others, and any refusal counts
  (the HARN-039 to 048 rule).
- Read words, names and programs the shell builds, or the long tails of HARN-047 and HARN-048 (see Known
  limitations).

## User story
As the person who owns the project, I want the guard's git rules to read a git command's arguments the way bash hands
them to git, whatever redirection sits among them, so that a force push, a hooks bypass, an env setting or a harness
deletion can't hide behind a clobber, an `&>`, a closed descriptor or a redirection glued to a word.

## Acceptance criteria
```gherkin
Scenario: [S1] A redirection hides no force push
  Given a git push whose force flag, `+ref` or --mirror comes after a redirection of any operator bash accepts (a
    clobber, `&>`, `&>>`, `<>`, a here-string, a duplication, with an fd number or `{name}`, a quoted or escaped
    target, glued or spaced), or with a redirection between `git` and `push`, or a closed descriptor's `-word`
  When it stands at top level, inside `$(…)`, backquotes or `${…}`, after a lone `&`, after eval or a runner, in a
    pipe, a subshell or a group
  Then the Claude hook refuses it

Scenario: [S2] A redirection hides no hooks bypass, env setting, harness deletion, settings write or alias
  Given a commit's `-n` bundle, core.hooksPath set by config or `-c`, a git configuration variable for a hook-running
    git, a deletion of .keelokit, a checkout of the settings or an alias that skips the hooks
  When a redirection stands among its words, glued or spaced, with a quoted target or a closed descriptor
  Then the Claude hook refuses it

Scenario: [S3] Everyday commands still pass
  When a git command redirects its output (`git push origin main >|log`, `git push 2>&1 >|log`, `git log >| out.txt`,
    `git status 2>&1 | tee s.log`, `git commit -m "x" >/dev/null 2>&1`, `git fetch --all &>/dev/null`,
    `git diff > p.diff`, `git show HEAD:a.txt >| a.txt`, `exec 3>&1; git push origin main 2>&3`)
  Or is a commit or PR heredoc whose prose holds `>|`, `--force` and `+main`
  Then the Claude hook lets it through

Scenario: [S4] No slowdown on everyday commands
  When a command holds no redirection glued to a word, no quoted target and no closed descriptor's word
  Then it is read no more times than on main
  And an 80 KB line of each new form is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| GIT_ARGS and GIT: the clobber, `&>`, `&>>` and a redirection before the subcommand | unit | tests/test_guard_redirections.py |
| redirections_read: glued operators, quoted targets, a closed descriptor's word, as bash reads them | unit | tests/test_guard_redirections.py |
| past_redirect in the word-based git readers (env, settings, inline config, alias config) | unit | tests/test_guard_redirections.py |
| git_rule_search: re.search's answer in linear time | unit | tests/test_guard_redirections.py |
| bash 5 as the oracle: git runs with the force or bypass flag | unit | tests/test_guard_redirections.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-049` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-10)
- GIT_ARGS reads `&>`, `&>>` and the clobber as one token (`&?+[<>]++[&|]?+`). ESC-1203.
- GIT reads a redirection, its target with it, among git's own options (GIT_REDIRECT, possessive, each piece
  starting unlike the others: a line of them naming no subcommand still fails in linear time, ESC-279), and an
  option's value runs to the next blank (it always did: only a blank followed it). ESC-1204.
- `redirections_read`, a new reading made only when the text holds a redirection glued to a word, a target holding a
  quote, an escape or an expansion, or a closed descriptor's word (REDIRECT_GATE): each operator spaced from the word
  before it unless that word is an fd number or `{name}`, each target read as one shell word and written `_`, a
  closed descriptor's `-word` written as the `-` and the word apart; heredoc delimiters, process substitutions and
  quoted text kept, substitutions' commands read the same way. ESC-1205, ESC-1206.
- `past_redirect`: the env rule's git reader, the settings rule's git routes, the inline-config reader and the
  has_ansi slot reader skip a redirection (and the pieces with_pieces added after it) where they stopped at it; the
  alias-config reader reads the key both as before and with the redirections taken out. ESC-1207.
- `git_rule_search`: the GIT_NO_HOOKS patterns that read GIT_ARGS skip a git command named inside the arguments of an
  earlier one that matched nothing (its arguments end where those end): same answer as re.search, linear on a long
  segment of many git commands, where main was quadratic (47 s on 80 KB of one shape, longer on another) and the
  widened token reached more lines. ESC-1208.

Known limitations (fail-closed, out of scope, or no worse than main):
- Words, names and programs the shell builds, and targets the shell builds, as in HARN-041 and HARN-048.
- A redirection inside a double-quoted substitution inside a quoted eval script whose quotes nest wrongly: bash's
  word split differs from the written one (what runs is another command).
- `git config >|f --get core.hooksPath`: refused (the read-only look-ahead still stops at the clobber's `|`, as on
  main; widening it would let a line main refuses through).

## Breaker rounds
