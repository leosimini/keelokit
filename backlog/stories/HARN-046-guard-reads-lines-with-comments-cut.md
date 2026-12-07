+++
id = "HARN-046"
epic = "HARN"
title = "The guard reads a line with its comments cut"
wave = 50
depends_on = ["HARN-041"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_comments.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-046-guard-reads-lines-with-comments-cut.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-041 breaker rounds 13 to 21 (pre-existing on main)"
+++
## Context
The guard's rules split a command into segments and words without knowing where a shell comment starts. An apostrophe
or a double quote inside a comment (`# it's`, `# the "fix"`) opens a quote for the rules but not for bash, so every line
after it, up to the next such quote, is read as quoted text and no rule sees it: keelokit harness deletion, force push,
settings writes, HARN-032's env rule and HARN-041's location rule alike. The same class shows up inside a heredoc body
that a shell, `source`, `eval` or `.` reads (a comment there, or a quote in a nested heredoc's document, hides the
script's later lines), in a brace group or subshell whose heredoc is redirected after it (`{ . /dev/stdin; } <<B`), and,
for the env rule's in-place reading of a sourced body, in a quote inside a substitution on the sourcing line (HARN-041
round 21's gap G2). HARN-041's breakers found it in rounds 13 to 21; it is open on main.

Does NOT do:
- Change any reading the guard has: every new reading is judged beside them, and any refusal counts (the HARN-039, 040
  and 041 rule).
- Read a `case` pattern inside a substitution on a heredoc line, words the shell builds, or programs outside the
  runner list (see Known limitations).
- The hook-side backstop (the commit hook judging the commit itself): its own story in the backlog.

## User story
As the person who owns the project, I want the guard to read a command as bash does where a comment starts, so that a
quote in a comment, or in a document a sourced script holds, can't hide a refused command on a later line.

## Acceptance criteria
```gherkin
Scenario: [S1] A quote inside a comment hides no later line from any rule
  Given a command holding a shell comment with an apostrophe or a double quote in it (after a command, on a line of its
    own, after `;`, in a substitution, in a backquoted command, in if, case, for and function bodies)
  When a later line holds a location command, an env setting for a hook-running git, a keelokit harness deletion, a
    force push or a settings write
  Then the Claude hook refuses it, as it refuses that line alone

Scenario: [S2] A sourced body's comment or document hides no later line
  Given a heredoc body read by `. /dev/stdin`, `source`, `eval "$(cat <<…)"`, bash or sh
  When the body holds a comment with a quote, or a nested heredoc whose document holds one, before an env export or a
    location command
  Then the Claude hook refuses it

Scenario: [S3] A group or subshell's heredoc is read by the command inside
  Given a brace group or subshell whose heredoc is redirected after it (`{ … ; } <<B`, `( … ) <<B`), on one line or
    several, with redirections between
  When a command inside it is a shell, source, eval or `.`
  Then the body is judged as that command's script, and the group's later commands after it

Scenario: [S4] A substitution's quote on the sourcing line hides no body line
  Given a `.` /dev/stdin line holding a quoted `|` argument and a double-quoted substitution with a quote inside
  When its body exports GIT_CONFIG_GLOBAL and then holds a multi-line single-quoted string, and git commit follows
  Then the Claude hook refuses it

Scenario: [S5] Everyday commands still pass
  When a commit or PR heredoc's message holds `#`, `it's`, quotes, `# TODO` lines or markdown headings
  Or a command uses `${#arr[@]}`, `$#`, `a#b`, a URL with `#`, `git log --format='%h # %s'`
  Or `cat <<'EOF' > notes.md` writes `# it's`, or bash -c runs a script with comments
  Then the Claude hook lets it through

Scenario: [S6] No slowdown on everyday commands
  When a command's comments hold no quote, backslash, `$`, bracket, redirection or separator, and no body is a script
  Then it is read no more times than on main
  And an 80 KB line of each new form is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| comments_cut: bash's comment rule, script bodies cut in place, documents in them dropped | unit | tests/test_guard_comments.py |
| group_close and group_heredoc_readings: a group or subshell's heredoc opened to its reader | unit | tests/test_guard_comments.py |
| without_heredoc_bodies in_place 4: the sourcing line emitted with its substitutions blanked | unit | tests/test_guard_comments.py |
| bash_problem and the Claude hook, every rule family | unit | tests/test_guard_comments.py |
| bash 5 as the oracle: the hidden line runs | unit | tests/test_guard_comments.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-046` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-07)
`bash_problem` adds readings, never removes one:
- `comments_cut`, on every reading of a command that holds `#` or `<<`: the text with each comment cut, found by the
  same lexer states heredoc_pieces uses (a `#` that starts a word outside quotes, `$(…)` included; not in `${#x}`, `$#`,
  arithmetic, a subscript or `a#b`; in a backquoted command, up to its closing backquote too). The newline stays. Where
  a receiver word may read the heredoc bodies (body_reader, the location rule's fed rule), each body is cut the same
  way in place, as a script of its own, and inside such a body a nested heredoc's document nothing reads is dropped,
  its delimiter line kept. Other bodies stay as written. When no cut comment holds a character that can change how
  the text after it is read (a quote, a backslash, `$`, a bracket, a redirection or a separator) and no body changed,
  the reading is the command itself and adds nothing. A second cut reads a `[` as opening nothing, where the text
  holds one (bash reads a lone `[` as a character of its word; the lexer reads a subscript up to its `]` and cut no
  comment before it).
- `group_heredoc_readings`, on the command as written and its cut: each brace group or subshell that ends where a
  heredoc starts (redirections between allowed) and holds a shell, source, eval or `.` is opened up to that command,
  the heredoc's start right after it and the group's later commands on a line after the body's delimiter: one reading
  with each group's first such command, one with its last, nested groups opened in turn to a depth of three.
- `env_problem` adds HARN-041 round 21's missing reading (in_place 4): the sourced body read in place with the
  sourcing line itself emitted with its substitutions blanked, as the line's test reads it.
- The unused ENV_ANSI constant is removed.

Round 1, fixes to the build's own readings (all additive):
- The cut also starts a comment right after `<&-` or `>&-` (bash reads each as one operator); with extended glob
  patterns in the text (`@(`, `!(` …) a cut reads them to their `)` with no comment inside; a third bracket reading
  opens a subscript only after a name that starts a word or at a word's start in an assignment's `=(…)`, so a lone
  `[` and a subscript holding `#` on one line no longer fool both bracket readings.
- The in-place reading of a sourced body blanks the substitutions of the whole sourcing line, after its `<<` too, and
  the location rule also judges those in-place readings (`sourced_in_place`).
- A group's reader is its command word as the shell joins it (after openers, assignments and redirections), or any
  word behind a runner, so a reader's name inside a quoted argument (`echo 'use sh'`) feeds no body to the rules.
- More than 64 heredocs fed to groups or subshells are refused without reading each (GROUPS_WHY): each reading was a
  pass of its own over the line.

Known limitations (fail-closed, or no worse than main):
- A `case … in x)` pattern inside `$(…)` on a heredoc's line: the lexer misreads the `)` (HARN-041 round 21's G1).
- Words, names and programs the shell builds (quotes inside words, substitutions, brace expansion, aliases), and
  programs outside the runner list, as in HARN-041's limitations; the hook-side story in the backlog is their
  backstop.
- A group's heredoc opened to its reader reads the body's settings as lasting after a subshell too (stricter).
- A heredoc started inside a command substitution on a sourcing line (`. f <<B $(cat <<X …)`): the lexer reads the two
  bodies in the wrong order, so a quote in the inner one can hide the outer body's lines from the env rule (round 1;
  the heredoc-order class of HARN-041's G1, sent to the backlog).
- From round 1's breaker, open on main and outside this story's scope, sent to the backlog: a syntax error inside a
  compound array assignment makes bash drop the rest of that line, quote included, and run the next lines; the
  harness rule after a document holding a quote, and some spellings of the harness deletion; a multi-line
  double-quoted string in an eval'd body for the harness and settings rules.
- Over-block: a command feeding more than 64 heredocs to groups or subshells is refused.
- `Path(".").name` is empty, so a few of main's name tests never match a bare `.`; left as main has it (HARN-041's
  readings test `.` on its own where it matters).

## Breaker rounds
- Round 1 · head a81c9310f95c3bec34ec25cf29eb4dbd5424ae19 · 4 fail-open of this story's readings (open on main, 0 regressions), 1 everyday over-block, 1 speed (quadratic on main too, doubled): ESC-1130, ESC-1131, ESC-1132, ESC-1133 · fixed in the commit that records this round
  - About 180,000 generated inputs and 100 probes, every head-allowed one through bash 5 with logging git stubs.
  - Fail-open: a comment right after a closed-descriptor redirection; an extended glob pattern holding `#`; a lone
    `[` and a subscript holding `#` on one line; a substitution after the sourcing line's `<<`, and the location
    rule without an in-place reading. ESC-1130, ESC-1131.
  - Over-block: a reader's name inside a quoted argument of a group fed a document to the rules. ESC-1132.
  - Speed: a long line of group heredocs took 120 s against main's 58 s at 80 KB; now refused at once. ESC-1133.
  - Out of scope, sent to the coordinator for the backlog: see Known limitations (compound array syntax errors, a
    heredoc inside a substitution on the sourcing line, harness-rule spellings).
