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

## Result (2026-12-11)
- GIT_ARGS reads `&>`, `&>>` and the clobber as one token (`&?+[<>]++[&|]?+`). ESC-1203.
- GIT reads a redirection, its target with it, among git's own options (GIT_REDIRECT, possessive, each piece
  starting unlike the others: a line of them naming no subcommand still fails in linear time, ESC-279), and an
  option's value runs to the next blank (it always did: only a blank followed it). ESC-1204.
- `redirections_read`, a new reading made only when the text holds a redirection glued to a word, a target holding a
  quote, an escape or an expansion, or a closed descriptor's word (REDIRECT_GATE): each redirection taken out of the
  words as bash takes it out (its operator, fd number or `{name}` and target, read as one shell word, a blank; an
  operator glued to a word ends the word unless that word is an fd), a closed descriptor's `-word` read as the close
  and the word apart; heredoc delimiters, process substitutions and quoted text kept, substitutions' commands read
  the same way (round 1: taken out rather than written `_`). ESC-1205, ESC-1206.
- `past_redirect`: the env rule's git reader, the settings rule's git routes, the inline-config reader and the
  has_ansi slot reader skip a redirection (and the pieces with_pieces added after it) where they stopped at it; the
  alias-config reader reads the key both as before and with the redirections taken out. ESC-1207.
- `git_rule_search`: the GIT_NO_HOOKS patterns that read GIT_ARGS skip a git command named inside the arguments of an
  earlier one that matched nothing (its arguments end where those end): same answer as re.search, linear on a long
  segment of many git commands, where main was quadratic (47 s on 80 KB of one shape, longer on another) and the
  widened token reached more lines. ESC-1208.

Round 1, fixes (all additive or narrowing this story's own readings):
- redirections_read takes each redirection out of the words (its operator, fd number or `{name}` and target become a
  blank) instead of writing the target `_`, and REDIRECT_GATE also makes it after a git option that takes a value
  followed by a redirection: `git -C 2>&1 . push -f` reads `.` as -C's value (main's class). ESC-1210.
- Its target ends at a backquoted command's closing backquote, and a target across lines is kept as written: a
  commit or PR heredoc's code span ending in a redirection no longer swallows the heredoc's close (an over-block of
  the build). ESC-1209.
- past_redirect skips the pieces after a glued target only for the settings readers, whose words with_pieces made;
  the alias-config reader no longer skips a plain next word equal to the target (main's class). ESC-1211.

Round 2, fixes (all additive or narrowing this story's own readings):
- redirections_read copies a heredoc's body to its delimiter line and a comment to the end of its line as written,
  and reads `<`, `>` and `#` inside `${…}` and arithmetic as text: a quote in a body or a comment no longer opens a
  quote that hides every later redirection (main's class). ESC-1212.
- A target holding a command substitution is also read on a line of its own at the end of the reading (`: <target>`),
  so the commands bash runs to expand the name are judged; a target nested past Python's depth refuses the command
  (SPLIT_WHY, fail-closed). ESC-1213.
- git_rule_search covers every pattern that starts with GIT (the allowtamper ones too) and also skips a `git` that
  starts inside the option run of an earlier one that matched nothing: `git>git>…` was quadratic. ESC-1214.

Round 3, fixes (all additive or narrowing this story's own readings, or the same answer faster):
- REDIRECT_GATE fires on a quote, an escape or an expansion anywhere in a target word (`2>log-$(date +%s).txt`):
  the reading was not made and GIT stops at the substitution's parenthesis (main's class). ESC-1215.
- A target across lines is taken out as one word too (round 1 kept it as written, and its blank-holding word hid the
  subcommand from the word readers; main's class). ESC-1216.
- A heredoc's body starts only at a newline of the frame the heredoc was opened in, and only where its delimiter line
  comes; otherwise the text is read on as commands (`$[1<<2]`, a body ended by a substitution's close, a newline inside
  a substitution on the heredoc's line; main's class). ESC-1217.
- Arithmetic is read as commands, a lone close making its frame a subshell's (`$((cd .) && …)` is no arithmetic to
  bash; main's class). ESC-1218.
- Speed and exactness: inline_config_key_refused's option walk stops at a position an earlier clean walk visited
  (`git > git > …` was quadratic once redirections were skipped); git_rule_search skips a `git` only where an earlier
  failed run had a piece boundary right after it (a `git` glued inside an option's value reads pieces of its own).
  ESC-1219.

Round 4 (the coordinator's cold round), fixes (all additive or narrowing this story's own readings):
- A backquoted command ends at the next unescaped backquote, whatever quote or comment comes before it, as bash finds
  its end first; its text is read on its own, and with its escapes resolved also on a line of its own at the end.
  ESC-1220.
- A `#` in arithmetic is a comment no further than a `))` on its line (round 3 read it to the line's end). ESC-1221.
- An arithmetic shift opens no heredoc: a heredoc operator with no delimiter, or one inside arithmetic that closes as
  arithmetic, leaves nothing pending, and the heredocs opened in a frame are dropped when it closes (a regression of
  round 3 against round 2). ESC-1222.
- A double-quoted target or here-string nests its substitutions and backquotes as bash reads them; inside double
  quotes a `${…}` opens a frame too. ESC-1223.
- GIT_ARGS reads a spaced `--` after a redirection as its target, not the end of git's options (open on main).
  ESC-1224.
- past_redirect lands past a spaced target that follows an operator with an fd number or `{name}`, and the settings
  rule's route reader skips a `{name}` redirection too (open on main). ESC-1225.
- A heredoc between a git option that takes a value and that value is read at its line's end, so the option takes
  the word bash gives it (open on main). ESC-1226.

Round 5 (the coordinator's cold round), fixes (additive: the round 4 reading is kept, and an exact one is added
where exact_differs says it can differ):
- A substitution's unterminated heredoc takes its body from the lines after the substitution, as bash 5 does (round 4
  dropped it when the substitution closed). ESC-1227.
- In real `((…))` arithmetic and in old `$[…]` arithmetic a `#` is no comment, and quotes are matched as bash matches
  them (real_arith, memoised paren matching). ESC-1228.
- A heredoc delimiter is the word bash makes of it, quotes removed as bash removes them (heredoc_delimiter); a
  delimiter ending in a backslash also reads the text as written. ESC-1229.
- REDIRECT_GATE fires on a tab-stripping heredoc operator set apart from its word, and the exact reading writes the
  operator glued to its word, so GIT and GIT_ARGS read it as one redirection. ESC-1230.
- A substitution's heredoc body ends at a line that starts with its delimiter and holds a parenthesis, the rest of the
  line read as commands (bash 5.2); this session added early_body_end to exact_differs, so the exact reading is also
  made when the parenthesis is only on a later line. ESC-1231.
- A heredoc word GIT_REDIRECT cannot read (a substitution, a backquoted word, a quoted word with a blank) is written as
  a plain word, its delimiter line likewise. ESC-1232.
- A backquoted command with escapes is blanked in place in the exact reading and its resolved commands are read
  apart, so a quote in them pairs with none before. ESC-1233.

Round 6 (the coordinator's cold round), fixes (additive: more readings only, through redirection_readings):
- A heredoc a substitution leaves pending at its close, where the `)` stands on a later line than the `<<` (past a
  newline in quotes, backquotes, arithmetic or an inner substitution), now also makes the exact reading, which gives
  it its body from the lines after the substitution. ESC-1234.
- Any escape bash resolves in backquotes (a backslash, a dollar, a double quote inside double quotes) now also makes
  the exact reading, as an escaped backquote did since round 5. ESC-1235.
- In the exact reading an assignment's subscript is read to its `]`, a `#` in it no comment. ESC-1236.
- In the exact reading a group in a `[[ … =~ … ]]` regex is read to its `)`, a `#` in it no comment. ESC-1237.

Round 7 (the coordinator's cold round), fixes (additive outside the exact reading):
- The exact reading keeps, per frame, whether the next word stands in command position, in a compound assignment or
  in a double bracket test: a subscript is read only at a command's or an assignment's position, or at a word's start
  in a compound assignment (round 6 read one wherever a word was an identifier, so an unclosed bracket in an
  argument swallowed the rest of the reading, a regression against round 5). ESC-1238.
- exact_differs fires on any identifier followed by a bracket, and on a compound assignment holding one, so nested
  subscripts and subscripts holding a heredoc or an operator without a hash get the exact reading too. ESC-1239.
- A regex is read only inside a double bracket test, and a pipe in its word keeps it going. ESC-1240.
- The readings redirections_read makes get the same bracket-aware comment cuts as the written text. ESC-1241.

Round 8 (the coordinator's cold round), fix: the exact reading keeps command position after `coproc` and after its
NAME word, where bash 5.2 still reads an array subscript, its quotes read on across lines (round 7 ended command
position there, a regression against round 6). ESC-1242.

Round 9 (the coordinator's cold round), fix (additive: the round 7 and 8 exact reading is unchanged): where the exact
reading is made and the text holds a bracket, two more readings are made. The bash reading follows bash 5.2's lexer
states for where a subscript stands: reserved words read, after a coprocess's or a function's name whatever word it
is, after `time -p` or `time --`, after an assignment, a redirection list begun where reserved words are read, and a
case statement's pattern states. The flat reading reads no subscript at all, against any over-read. ESC-1243.

Round 10 (the coordinator's cold round), fix (additive, in the bash reading only): reserved words are read right
after a for or select name and an arithmetic for (a `do` or a brace), and right after a closing word (a double
bracket test's or an arithmetic command's close, a group's closing brace, fi, done, esac), where bash reads a
subscript; the bash reading marks an arithmetic command for it. ESC-1244.

Known limitations (fail-closed, out of scope, or no worse than main):
- Words, names and programs the shell builds, and targets the shell builds, as in HARN-041 and HARN-048.
- A redirection inside a double-quoted substitution inside a quoted eval script whose quotes nest wrongly: bash's
  word split differs from the written one (what runs is another command).
- `git config >|f --get core.hooksPath`: refused (the read-only look-ahead still stops at the clobber's `|`, as on
  main; widening it would let a line main refuses through).
- From round 1 (main's own classes, or out of scope): a heredoc body read as commands where a line naming a push is
  followed by a line starting with a plus refspec (main refuses the same text without the clobber); an alias set
  inside a substitution; runners outside the list (`timeout`, `xargs`); a file inside .keelokit/bin removed alone;
  an alias whose value force-pushes; the location rule on subcommands that run no hooks; a long `git config` line
  is as slow as on main (its word reader, not a redirection).
- From round 2 (main's own classes): heredoc prose spelling a refused command with a redirection in it (main refuses
  it without the redirection); an alias set after a heredoc body holding a quote, or inside a substitution (with or
  without a redirection); a `timeout` runner; a few main over-blocks of commands that redirect (`git rm old 2>/dev/null`)
  and that main refuses without the redirection's help too.
- From round 3 (main's own classes): a git name the shell builds (`$(which git)`); an alias set inside a subshell or a
  substitution after a redirection, as without one.
- From round 4 (main's own classes, out of scope, or no damage): prose spelling a refused git command with a
  clobber in a heredoc body or a comment that is no commit or PR message (main refuses it with a plain redirection);
  a coprocess whose argument holds a quoted pair of parentheses; case arms inside a command substitution; runner
  options; a closed descriptor followed by the force-with-lease flag's spelling, which bash runs as no force (no
  damage).
- From round 5 (main's own classes, or contrived): a double parenthesis holding a heredoc that bash reads as a
  subshell (open on main); an alias set inside a substitution, or after a quoted heredoc body in a group; the
  arithmetic look-ahead is quadratic on a contrived repeat of unclosed arithmetic holding heredoc operators (bounded,
  not realistic); a 20 KB shape of many substitution heredocs followed by a redirection is as slow on main.
- From round 6 (over-reads, no refusal found in commit or PR idioms, no damage in bash): the early heredoc end also
  fires on a line that starts with the delimiter and holds only an opening parenthesis, where bash needs a closing
  one (more is read, not less); a heredoc body left pending at frame -1 is read from a newline inside arithmetic,
  old bracket arithmetic, a parameter expansion or a double bracket test, where bash reads on to the line's end.
- From round 7 (main's own class, or covered by the other readings): brackets or comments before a hider in shapes
  where main also allows the plain command; a subscript after a `time -p` or after a backslash-newline is not read as
  in command position by the exact reading (the other readings read those lines).
- From round 8: where a subscript stands in command position is modelled by hand, context by context (case
  patterns, function and select definitions and the like were checked by the breaker, with no damaging divergence
  from bash found), not derived from a tokenizer faithful to bash; a follow-up story is to replace the per-rule word
  logic with one shared tokenizer.
- From round 9 (caught by another reading, or contrived with no damage in bash): a case word followed by a newline
  before its `in` is read rightly by the flat reading only; a backslash-newline before a subscript or before `-p` is
  caught only through the other readings; two contrived shapes are refused with no damage in bash (a subscript-like
  pattern after a case arm's `;;`, and an argument spelled as a compound assignment before an unclosed bracket).
- From round 10 (main's own class, or bash syntax errors with no damage): case arms inside a command substitution
  with a subscript hider, the known case-arms-in-substitution class (an assignment of such a substitution is
  refused); a for loop with a brace and no list, and an arithmetic spelled as an argument, open a subscript in the
  bash reading where bash reports a syntax error.

Tokenizer follow-up: where bash reads an array subscript, a comment or a reserved word is modelled here by hand, per
reading and per rule. The classes carried over: case arms inside a command substitution with a subscript hider; a for
loop with a brace and no list, and an arithmetic spelled as an argument, opening a subscript in the bash reading; a
case word followed by a newline before its `in`; a backslash-newline or `time -p` before a subscript. A follow-up
story is to replace the per-rule word logic with one shared tokenizer faithful to bash.

## Breaker rounds
- Round 1 · head 31cc5b0109ab77480866ba21a9cc99b67abc1da7 · 1 everyday over-block (a commit or PR heredoc whose prose holds a code span ending in a redirection after a refused command's name), 2 fail-open of this story's scope, both open on main (a redirection between a git option that takes a value and its value; a glued target equal to the next word hiding a config key), 0 regressions, speed within budget: ESC-1209, ESC-1210, ESC-1211 · fixed in the commit that records this round
  - A cold breaker: about 25,500 fuzzed attacks in 22 contexts, about 300 by hand, an option-value grid of 1,008 and
    a duplicate-target scan of 2,628, every head-allowed one through bash 5 with a logging git stub; 661 everyday
    commands, 2,213 prose commands and 168 commit and PR heredocs; git_rule_search against re.search on 360,000 texts,
    0 differences.
  - After the fix: the round's repros all refused; the option-value grid (864 with bash) 0 open and 0 regressions; the
    duplicate-target scan clean; 0 of 168 heredocs over-blocked; 3 of 2,213 prose commands refused beyond main, all
    main's own class (main refuses each with `>` in place of the clobber).
  - Speed: the worst 80 KB shape 3.5 s against main's 1.4 s; many git commands in one segment 1.4 s against main's
    70 s; a long glued `git config` line 52.5 s against main's 54 s (main's word reader).
- Round 2 · head e64b701d0c85b5d01e3c678b425e3d2ced6f8c54 · 2 fail-open of this story's scope, both open on main (a quote in a heredoc body or a comment made the redirections reading lose its place, hiding every later redirection; a command substitution inside a redirection target was taken out unread), 1 speed regression (runs of git words glued to redirections, quadratic in the option prefix: 56 s on 30 KB against main's half second), 1 over-block of the same desync in a contrived three-command script, 0 regressions: ESC-1212, ESC-1213, ESC-1214 · fixed in the commit that records this round
  - A cold breaker: 7,100 top-level redirection variants and 119,150 inside 17 wrappers, 58,784 closed-descriptor
    variants, about 250 by hand, every head-allowed one through bash 5 with a logging git stub; 397 everyday commands,
    1,500 heredoc prose messages, 3,500 random multi-command scripts; git_rule_search against re.search on 60,000 texts.
  - After the fix: the round's repros refused but an alias set inside a substitution (main's class); round 1's and
    round 2's corpora: 0 regressions, 0 everyday over-blocks beyond main's classes; git_rule_search against re.search
    on 30,000 texts with glued tokens, 0 differences; runs of `git>` at 80 KB 2.3 s against main's 2.0 s, the slowest
    new 80 KB shape 16.4 s against main's 9.0 s.
- Round 3 · head 050ffa45fd210dc7db3e8e525a966e3459a67a5d · 5 fail-open of this story's scope, all open on main (a substitution later in a target word made no reading; a target across lines kept whole hid the subcommand; a heredoc body taken from a newline inside a substitution or up to a delimiter that never comes; a double parenthesis bash reads as subshells read as arithmetic), 1 speed regression (the inline-config walk quadratic on git words separated by redirections: 54 s on 80 KB against main's 1.6 s), 0 regressions, 0 everyday over-blocks; also a skip in the linear search wider than its proof, unreachable through the guard: ESC-1215 to ESC-1219 · fixed in the commit that records this round
  - A cold breaker: about 250 commands by hand and about 1,000 hider and payload combinations through bash 5 with a
    logging git stub, 400,000 regex-level and 8,000 guard-level differential texts; 917 everyday commands and scripts
    (120 commit, PR and issue heredocs); about 40 timing shapes of 60 to 80 KB.
  - After the fix: the round's repros refused but an alias set inside a subshell or substitution (main's class); the
    breaker's 400,000 search texts 0 differences (7 before); the three rounds' corpora: 0 regressions, 0 everyday
    over-blocks beyond main's classes; the slowest 80 KB shape 16.5 s against main's 8.9 s, `git > git > …` 2.0 s
    against main's 1.7 s, HARN-046 S6 equal to main's on every shape.
- Round 4 · head 54a9c2fbdbda2ce7abe41c410d49c59cb028cb9e · 5 fail-open of this story's scope (a comment or a quote inside backquotes read past the closing backquote; a double-quoted redirection target or here-string whose substitution holds a quote; a spaced end-of-options marker as a redirection's target hiding git's options after it, open on main; a spaced redirection with an fd number or a named descriptor before the subcommand, open on main; a heredoc between a git option that takes a value and its value, open on main), 2 regressions against round 2 (a hash in arithmetic read as a comment past the arithmetic's close; an arithmetic shift leaving a stale pending heredoc that swallowed later lines), 0 everyday over-blocks, speed within budget: ESC-1220 to ESC-1226 · fixed in the commit that records this round
  - The coordinator's cold breaker; each finding's repro verified with bash 5 and a logging git stub, and the fix
    verified the same way.
  - After the fix: 351,341 gate-firing corpus commands, 0 differences from the round 3 head either way; the everyday
    sets (4,886, the earlier rounds' sets and a new redirection-heavy set of 3,213): 0 refused beyond main's prose
    class; the regression corpora (about 113,000): 0 refused by main and allowed by the fix; git_rule_search against
    re.search on 4.3 million texts and the inline-config memo against a fresh walk on 200,000, 0 differences.
  - Speed: HARN-046 S6 equal to main's (16.8 s); the worst ratio to main 2.6x, at 10 s; the fix costs nothing
    measurable. The only shape the fix allows and the round 3 head refused is one bash rejects as a syntax error.
- Round 5 · head b2259bc82ce8a8ede3a3613ba79a3b19ab113ba0 · 8 fail-open of this story's scope (a substitution's unterminated heredoc losing its body, a regression against round 3; a hash in real double-parenthesis arithmetic read as a comment; a hash in old-style bracket arithmetic read as a comment; a heredoc delimiter made otherwise than bash's quote removal; a tab-stripping heredoc operator set apart from its word, read as two words by every git rule; a substitution's heredoc body that bash 5.2 ends early at a line starting with its delimiter and holding a parenthesis; a heredoc word the option reader cannot read written back as typed; an escaped backquote's resolved reading added in place, a regression against round 3), 0 everyday over-blocks, speed within budget: ESC-1227 to ESC-1233 · fixed in the commit that records this round
  - The coordinator's cold breaker: 25 repros, each run by bash 5 with a logging git stub; the fix refuses all 25
    and allows 12 everyday neighbours (heredocs with quotes and parentheses, tab-stripping heredocs, old arithmetic,
    comparisons in arithmetic, escaped backquotes, clobbers) as main does.
  - After the fix: the everyday corpora (17,187) 0 differences from the round 4 head either way, 53 refused beyond
    main, the known prose class as at the round 4 head; a 40,000-command sample of the HARN-048 corpus 0 differences;
    the 2,155 stored attack opens 0 allowed by the fix and refused by the round 4 head; the regression corpora 0
    refused by main or by round 3 and allowed by the fix; a desync corpus 752 opens at the round 4 head and 8 at the
    fix, each open on main too; git_rule_search against re.search on about 1.96 million texts and the inline-config
    memo on 200,000, 0 differences.
  - Speed (80 KB, worst against main): many substitution heredocs 17.7 s against 8.6 s; a hash in double
    parentheses 8.1 s against 4.6 s; tab-stripping heredocs set apart 6.0 s against 2.5 s; HARN-046 S6 shapes
    unchanged; 2,000 short everyday commands at most 0.20 s each.
  - This session found the early heredoc end left open where the parenthesis is only on a later line (the exact
    reading was not made); fixed in the same commit by early_body_end, no cost measurable at 80 KB.
- Round 6 · head 5b5e7db6e8aca4037cac4936992a5945e48ece36 · 4 fail-open of this story's scope, each open on main (a substitution's pending heredoc whose closing parenthesis stands on a later line than its operator, past a newline in quotes, backquotes, arithmetic or an inner substitution; an escape other than an escaped backquote resolved in backquotes, hiding a later quote's place; a hash inside an assignment's subscript read as a comment, open since round 2; a hash inside a double bracket regex group read as a comment), 0 regressions against main or round 4, 0 everyday over-blocks, speed within budget: ESC-1234 to ESC-1237 · fixed in the commit that records this round
  - The coordinator's cold breaker: 17 repros, each run by bash 5 with a logging git stub; main, round 4 and round 5
    allow them all and the fix refuses them all; round 5's 25 repros stay refused and 12 everyday commands pass on
    every version. A grid of 4,320 substitution heredoc shapes: 180 open at the round 5 head, 0 at the fix.
  - After the fix: the gate corpus (356,000 commands, 9,076 where the versions can differ) 0 differences from the
    round 5 head; the everyday corpora (4,487 and 2,041 commands, smaller sets, and 38 new redirection-heavy ones)
    0 refused beyond the round 4 head and none beyond main apart from the known prose class; the regression corpora (about 108,000)
    0 differences from main; git_rule_search against re.search on 5.1 million texts and the inline-config memo, 0
    differences; an exception and hang fuzz of about 1.1 million commands, 0 findings.
  - Speed within noise of the round 5 head: HARN-046 S6 19.0 s against main's 17.9 s; worst ratios 2.6x (13.2 s)
    and 2.1x (18.3 s); 2,000 short commands 17.9 s against main's 15.1 s. early_body_end: no gaps found, worst
    built case 0.38 s a reading at 80 KB.
  - CI: the unit shard holding this story's tests ran 371 s at the round 5 head, over the 360 s target (a slow runner
    then ran it into the 10-minute job limit at the round 6 head, re-run green); test_guard_redirections is weighed in
    scripts/unit_shard.py at what CI took, 170 s, and every shard now weighs at most 352 s. No test changed.
- Round 7 · head 7d780c5f362f51f08a908fbed02d50e935167952 · 1 regression against round 5 (round 6's subscript frame opened wherever a word was an identifier, so an unclosed bracket in an ordinary argument swallowed the rest of the exact reading and let round 5's and round 6's shapes through behind it), 3 fail-open of this story's scope (a compound assignment's subscript, a nested subscript, or a subscript holding a heredoc or an operator but no hash, read as commands; a pipe in a double bracket regex word ending the regex; the bracket-aware comment cuts made only of the written text, not of the redirections readings, open since earlier rounds), 0 everyday over-blocks, speed within budget: ESC-1238 to ESC-1241 · fixed in the commit that records this round
  - The coordinator's cold breaker: 16 repros, each run by bash 5 with a logging git stub; the round 6 head allows
    them all and the fix refuses them all; round 6's 17 repros stay refused; everyday arrays, compound assignments,
    double bracket regexes with alternation, jq and awk subscripts and a commit message holding a subscript and a
    hash pass on main and on the fix. A grammar sweep of 4,680 texts: 1,070 open at the round 6 head, 24 at the
    fix, each of main's own class (main allows the plain command too).
  - After the fix: the gate corpus (131,095 candidate commands) 0 differences from the round 6 head; the everyday
    corpora (4,495 and more, 49 new redirection-heavy commands) 0 refused beyond main apart from the known prose
    class; the regression corpora 0; git_rule_search against re.search on 3.19 million texts and the inline-config
    memo on 200,000, 0 differences.
  - Speed: worst against main 1.8x (6.3 s on an 80 KB argument of brackets and comments); HARN-046 S6 shapes about
    1.0x; 2,000 short commands 15.5 s, as at the round 6 head.
- Round 8 · head 6274842bcabd10af946067634047c76895208ac2 · a coprocess's subscript after round 7's command-position context (regression vs the previous head) · fixed in the commit that records this round
  - The coordinator's cold breaker: 6 repros, each run by bash 5 with a logging git stub; main and the round 7 head
    allow them, the round 6 head and the fix refuse them; the 58 repros of rounds 5 to 7 stay refused, and 12
    everyday commands pass on every version.
  - After the fix: a sweep of 504 coprocess shapes, none allowed where bash does damage and none looser than the
    round 7 head; the grammar sweep (4,680 texts) the same verdict as the round 7 head on every text; 17,214
    everyday commands (coprocesses with a name and a group, a plain coprocess, a coprocess assignment) 0 new
    refusals; speed within 1.01x to 1.08x of the round 7 head.
- Round 9 · head 5e682c7616a56721df2c6dffebd76a661cc74b4b · the command-position context's guesses against bash, both ways: 1 regression against the round 7 head (round 8's coprocess name rule read a subscript where bash reads none, after a redirection around the coprocess's name or an assignment before the keyword), 2 fail-open of this story's scope (a subscript missed after any word as a coprocess's name, after `time -p` or `time --` and after a function's name; a subscript read after a redirection or a reserved word that follows an assignment, after a compound assignment's argument, and in case patterns) · fixed in the commit that records this round
  - The coordinator's cold breaker: 18 repros, each run by bash 5 with a logging git stub; the round 8 head allows
    them all and the fix refuses them all; the 64 repros of rounds 5 to 8 stay refused, and 12 everyday commands
    pass on every version. The bash reading matches bash on all 6,422 three-token prefixes (the round 8 context
    mismatched 1,233); context sweeps of 21,780 texts: 764 open at the round 8 head, 0 at the fix.
  - After the fix: 10,840 everyday commands, 2,994 of them holding a bracket, the same verdict as the round 8 head,
    none refused beyond main apart from the known prose class; the regression corpora (108,467) 0; the gate corpus 0
    differences from the round 8 head; git_rule_search against re.search on 2.92 million texts and the inline-config
    memo, 0 differences.
  - Speed: HARN-046 S6 14.9 s against main's 16.3 s; worst ratio 2.6x (10.5 s); 2,000 short commands 16.4 s, as at
    the round 8 head.
- Round 10 · head 0d72238da1415c670faeba251fd62cbb8bb0021e · the bash reading's reserved-word positions after for/select names and after closing words · fixed in the commit that records this round
  - The coordinator's cold breaker: 12 repros, each run by bash 5 with a logging git stub; main, the round 8 head
    and the round 9 head allow them, the fix refuses them; the 82 earlier repros stay refused, and 12 everyday
    commands pass on every version.
  - After the fix: a grid of 207,164 prefixes, each decided by bash's syntax check: 85 misses at the round 9 head,
    0 at the fix; 14,484 new everyday commands (6,522 holding a bracket) the same verdict as the round 9 head; the
    grammar sweeps' damaging cases refused at both; the regression corpora (about 108,000) 0; git_rule_search
    against re.search on 1.46 million texts and the inline-config memo, 0 differences.
  - Speed: no cost; HARN-046 S6 16.06 s against main's 15.95 s.
- Round 11 · head 0559ebcc918f821608afd02a7b326f40dc2a3d04 · clean
  - The coordinator's cold breaker on the round 10 fix: no regression against main or the round 9 head, no plain
    fail-open of this story's scope, no everyday over-block, speed within budget; the 95 earlier repros refused.
  - A grid of 167,164 prefixes decided by bash's syntax check: of 15,789 subscripts bash reads and 2,677 the guard
    reads where bash reads a comment, 0 allowed; a grammar sweep of 5,520 texts through the bash oracle, all 4,170
    damaging ones refused; 56 marker and closer probes, 0 open.
  - Everyday (15,101 commands): no refusal beyond main apart from the known prose class (42, refused by the round 9
    head too), none beyond the round 9 head; the regression corpora (108,729) 0; git_rule_search against re.search
    on 3.40 million texts and the inline-config memo, 0 differences; round 4's 300 attack probes, 0 regressions.
  - Unit tests: the guard modules' 685 pass, test_guard_redirections' 56 with the round 9 and 10 tests.
  - Speed: HARN-046 S6 0.9x to 1.1x main; worst ratio 3.2x (3.95 s, as at the round 9 head); 2,000 short commands
    20.0 s against the round 9 head's 19.9 s.
