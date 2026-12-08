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
  Or a line runs the test builtin, `[ "$a" = b ]`, `[[ $a == b ]]`, in an if or a while, before a plain git
  Then the Claude hook lets it through
  But a test builtin before a git with another location, or a lead word the shell builds with a location option,
    is still refused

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
- The coordinator's fix for an everyday over-block HARN-041 brought to main: its built-option rule took `[` and `[[`
  (they hold a glob character) for a program the shell builds, so `[ "$a" = b ]` was refused with no git anywhere;
  the test builtins are no built program now. A test builtin before a moved git is still refused (ESC-1140).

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

Round 2, fixes (all additive or narrowing the build's own cut):
- A `(` glued to its word (`a=(`, `@(` with extended globs off) ends no word at its `)`, and neither does an extended
  glob's, so the cut keeps a `#` after it in the word (`a=(b)#`, `@(a)#`), as bash does; a `<&-` or `>&-` whose `<` or
  `>` is escaped starts no comment.
- A tight cut, cutting only a `#` after a blank or a newline, is judged too: wherever the lexer and bash still part on
  where a word ends (a `case` pattern's `)` inside `$(…)`), a false cut no longer takes the rest of the line from
  every reading.
- The bracket, extended-glob and tight cuts read the command as written (or joined) only, not every expansion
  reading: each is a whole pass of the rules (a command built to need every cut took 2.8 times main's time).
- group_reader reads an empty word after a word of digits without failing.

Round 3, fixes (all additive or narrowing the build's own readings):
- The cut that reads `[` as a plain character also reads arithmetic as bash ends it: `$((…))` and `((…))` by their
  parentheses alone, `$[…]` by its brackets alone, with no `${` opened inside, so `$(( [ ))` or `$[ ( ]` leaves no
  state open over a later comment; it runs where the text holds `[` or `((`.
- The group readings are also built from that cut, and from each source with every `[` read as `_` (a lone `[` read
  as a subscript ran to the end and hid the group's heredoc start), and each opened group is cut again.
- group_close reads the redirections after a group back from the end, word by word (a pattern searched from each
  place was quadratic on a long run of `<` or `>`).

Round 4, fixes (the coordinator's final breaker; additive or narrowing the build's own readings):
- The cut reads the quotes open inside a backquoted command (ANSI-C quotes included, a backslash literal inside single
  quotes there): a `#` inside them starts no comment, so a cut no longer takes the closing quote with it (ESC-1141,
  ESC-1142).
- The sourced in-place reading no longer joins a body that no source, eval or `.` reads to its line (ESC-1143), and
  reads a body in place only when the command's own word is `.`, source or eval; it stays broad where the words can't
  be split, a construct opens the command or a substitution precedes the word (ESC-1144).
- The opened group reading drops the output redirections on the group's own line when that line holds no quote, `$`,
  backquote or `(`; the raw reading still sees them (ESC-1145).
- runs_hooked_git keeps its answers per segment (the same segment comes back in every reading of a long line): the
  80 KB sourced-heredoc shape of the long-line test took 25 s alone (main 14 s) and timed out under the pre-push
  verify's load; now 19 s.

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
- From round 4 (fail-closed or open on main, sent to the backlog): the receiver-word class main already refuses once a
  comment is cut; an ANSI-C quote in prose before a sourcing command with a later nested-quote substitution;
  deliberately mangled quoting; a document heredoc with an unbalanced quote; an unbalanced quote or a heredoc inside
  backquotes; compound array syntax errors.
- Over-block: a group heredoc line whose tail holds a quote or `$` keeps the output redirection on the reader, as
  before round 4.
- From round 5 (not exploitable, or fail-closed): the sourcing-word check reads a named file-descriptor redirection
  written with a blank before its target as a plain word (the env and location readings still read those bodies);
  on huge synthetic lines a here-string after arithmetic counts as a group heredoc toward the cap (refused).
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
- Round 2 · head c09ae41c5f06edfef0358a26d1d3ea2d7e48f742 · 3 fail-open of this story's cut and 1 of the known lexer class on a plain line (open on main, 0 regressions), 1 speed, 1 over-block (an error on a rare group word): ESC-1134, ESC-1135, ESC-1136 · fixed in the commit that records this round
  - About 56,000 inputs: 21,300 judged by both guards with the oracle on every head-allowed one, 34,000 random snippets
    in a bash-against-lexer comment differential (extended globs off and on), 4,000 for exceptions.
  - Fail-open: a `#` after a compound assignment's or an extended glob's `)`, or after an escaped closed-descriptor
    redirection, was cut where bash keeps it in its word; a `case` pattern's `)` in `$(…)` on a plain line. ESC-1134.
  - Speed: a command needing every cut variant, after a continuation and expansions, took 40 s against main's 14 s at
    80 KB; now 20 s against 12 s. ESC-1135.
  - Over-block: a group's word of digits before an empty word raised an error, and the hook blocked the call. ESC-1136.
  - Out of scope, sent to the coordinator for the backlog: a document heredoc holding one quote hides the later lines
    from the harness-deletion rule (no comment involved); a shell reading a process substitution's heredoc.
- Round 3 · head a53e51763c3b89c88f43088162bccab8a7cf803e · 1 speed regression (quadratic redirection match before a group's heredoc), 1 fail-open of this story's group reading (a lone bracket hid it), 1 fail-open of the cut in malformed arithmetic (open on main), 0 regressions: ESC-1137, ESC-1138, ESC-1139 · fixed in the commit that records this round
  - About 310,000 random snippets in a bash-against-lexer comment differential (plain lines, script and group bodies,
    extended globs on in part), every head-allowed one through the oracle; 40,000 inputs for exceptions; about 250
    probes. No head-only error.
  - Speed: a long run of `<` or `>` before any group's heredoc took 488 s against main's 2 s at 80 KB; now 2.3 s.
    ESC-1137.
  - Fail-open: a lone `[` earlier in the command hid a group's heredoc from the group reading (main allows it too);
    an unbalanced bracket or parenthesis inside arithmetic kept the cut from a later comment. ESC-1138, ESC-1139.
  - Head-only refusals that are main's own rules, seen now that the comment hides nothing: main refuses
    `[ "$a" = b ]` and `[[ … ]]` with a variable (sent to the coordinator as main's over-block), and `sh -c` with an
    expansion.
  - Out of scope, sent to the coordinator: compound array syntax errors (most of the differential's hits); a `;` in a
    double-quoted string inside an eval'd heredoc body hiding lines from the harness and settings rules; text the
    shell builds in an unquoted body.
- Round 4 · head ad08a8f3c63cf1edde18286ed28c8f188c2c3da1 · 5 findings (the comment cut inside backquotes ignores quotes, so a quoted `#` there cuts past the closing quote and hides later lines again; the same mis-cut joins lines and over-blocks force-push with a later `rm -f`; the sourced in-place reading joins a body to its line and over-blocks a commit or PR body after `source …activate`; the in-place test fires on any `.` word in the command; the group heredoc reading moves the group's output redirection onto the reader and trips the existing source-redirect rule) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro checked against fresh loads of main 04ae252, the head and the
    fix; the fix is the breaker's patch, applied to both guard copies.
  - Fail-open of this story's cut: ESC-1141 (open on main). Over-blocks of this story's readings: ESC-1142, ESC-1143,
    ESC-1144, ESC-1145.
  - Speed: 197 serial shapes, main 812.8 s, head 934.3 s, fix 928.0 s, with no head or fix verdict difference there.
  - After the fix, the pre-push verify timed out on the long-line test's sourced-heredoc shape (25 s alone, 1.75 times
    main); a per-segment cache of runs_hooked_git brings it to 19 s, verdicts unchanged.
  - The fix on a 136,009-command corpus and 23,535 sourcing rows: looser than the head on attacks 0, regressions
    against main 0, new everyday over-blocks 0; the sourcing over-blocks went from 51 of 300 and 223 of 400 shapes to
    none.
- Round 5 · head 4a841c03a6ccb03f8b5c752c1185cf254447de8f · clean
  - The coordinator's final cold breaker. The round 4 fix verified as shipped; the runs_hooked_git cache changes no
    verdict (7,779 inputs against the uncached guard).
  - About 33,000 new everyday shapes: no new refusals beyond main's own classes that a comment used to hide. About
    51,000 regression-fuzzer inputs against main: 0. 518 guard tests OK.
  - Speed within budget; the two slowest shapes are as slow on main.
