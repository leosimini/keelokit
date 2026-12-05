+++
id = "HARN-039"
epic = "HARN"
title = "The guard reads a line continuation as bash does"
wave = 40
depends_on = ["HARN-034"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_continuations.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-039-guard-reads-line-continuations.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
The guard read a bash line continuation (a backslash, then a newline) as a blank (ESC-293). Bash removes it: outside
quotes, in double quotes and in backticks the two pieces it splits are one word. So a word split by a continuation
was two words to the guard and one to bash, and a command name, an option, a config key or a protected path could be
split where the guard didn't see it. HARN-034 patched this only in its inline-config text pass; this story fixes the
class where the guard splits a Bash command into words. Found while building HARN-034, carried here.

What this story does NOT do:
- Parse the shell any further than continuations: the guard's other readers (segments, quotes, write targets) stay
  as they are, and so do their known limitations.
- Lift HARN-034's redirect over-block (a git work-tree command with a redirect on the same segment): it comes from
  redirect handling, not from continuations.
- Change the PowerShell tool's reading (a backslash is no continuation there).

## User story
As the person who owns the project, I want the guard to read a continued line as bash runs it, so that splitting a
word over two lines doesn't hide it from the guard.

## Acceptance criteria
```gherkin
Scenario: [S1] A word split by a continuation is one word
  When a Bash command splits a command name, an option, an inline config key, a protected path or a redirect target
    with a continuation, outside quotes, in double quotes, in a substitution or in a shell's command string
  Then the guard judges the word bash runs, and the Claude hook refuses what that word would be refused for

Scenario: [S2] Comments and heredocs are read as bash reads them
  When a continuation ends a comment, or a heredoc's body comes before a continued line
  Then the comment ends at its newline and the next line is a command of its own
  And a quote character in a heredoc's body opens no quote

Scenario: [S3] What bash keeps is not joined
  When a continuation sits in single quotes, in `$'…'`, in a comment or in a quoted heredoc's body, or a backslash
    before the newline is itself escaped, or the newline is a carriage return and a newline
  Then the guard does not join the lines there, so harmless lines stay allowed, as real bash reads them

Scenario: [S4] Everyday multi-line commands pass, in time
  When a long command is split over lines with continuations (a commit message, a test run, a docker run)
  Then the Claude hook lets it through
  And an 80 KB line of up to 500 continuations is decided well within the hook's timeout
  And a command of more than 500 continuations, a heredoc's included, is refused with what to do instead
  And a command without continuations is read once, as written, as main read it

Scenario: [S5] A continuation is judged joined however the lexer reads it
  When the lexer misreads where a quote, a comment or a heredoc starts or ends
  Then the command is also judged bare: continuations joined by a local count of backslashes, no quote, comment or
    heredoc detected, every escape resolved, and refused if that reading is
  And a message heredoc hides nothing past a delimiter line that isn't there
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| join_continuations: bash's reading of continuations, checked against real bash | unit | tests/test_guard_continuations.py |
| bash_problem: both readings, through the Claude hook | unit | tests/test_guard_continuations.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-039` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-04)
`join_continuations` reads a Bash command's continuations in one pass, as bash 5 does (checked against bash 5.2): it
removes them outside quotes, in double quotes, in backticks and in an unquoted heredoc's body, and keeps them in
single quotes, `$'…'`, a comment (which ends at its newline) and a quoted heredoc's body; an escaped backslash before
a newline, a backslash before a carriage return and a newline, and a backslash ending the command are no
continuation (the last is dropped). `bash_problem` judges that reading, and, where it differs, also main's reading
(each continuation a blank), so a line the lexer misreads is judged at least as main judged it, and, once the command
holds a continuation, the bare reading (round 4, the coordinator's design, replacing round 2's naive join):
continuations joined where the backslashes before the newline are odd in number, a line holding `#` or ending in an
escaped carriage return also read from its next line on, every escape resolved, and quotes, `#`, backticks and the
openers other parsers drop text at taken out, so no quote, comment, heredoc or escape state can hide a word from it
(it expands no word and runs no substitution: see Known limitations). Each
distinct text is judged once; a command without continuations is read once, as written. A command of more than 500
continuations, counted on the text as written, or of more than 16 lines read both ways, is refused: join the lines, or
write the script to a file and run it. Every rule and
helper reads the same text, the named-write, git, settings and inline-config routes included, and a shell's command
string is read again, with its own continuations, as before. A message heredoc of `git commit` or `git tag` is dropped only up to a
delimiter line that is there; without one, nothing is dropped (round 3). The guard area of `.keelokit/critical.toml` lists the
new test file, so the lexer's mutants meet its tests (MUT-1).

Execution-oracle fuzz (round 4, the coordinator's request): refused commands with continuations, escaped
backslashes, quotes, comment signs, escaped carriage returns and lexer-desync lines inserted at random, each run by
bash 5.2 in a throwaway directory with git and rm as logging stubs; bash performing the action (a write to Claude
Code's settings, removing `.keelokit`, git committing with its hooks skipped or the hooks path set) while the guard
lets the command through is a hole. Seeds 201 to 206, 20,000 inputs drawn, 11,802 with a real continuation, 2,727
where bash acted: 0 holes. The same oracle, seed 201 on 1,000 inputs, finds 52 holes on main and 8 on round 4's head.

HARN-034's private join in `config_text_refused` stays: it joins continuations at every depth of quoting, which
covers a command string the guard doesn't recognise as one (an over-block by design), while the lexer reads the
outer shell only. HARN-034's listed over-blocks come from option and redirect handling, not from continuations; none
is lifted.

Known limitations (fail-closed, or no worse than main, since main's reading is judged too):
- Scope (round 5): the bare reading covers the quote, comment, heredoc and escape state that could hide a word; it
  does not expand words (no decoding of `$'…'` escapes, no parameter expansion or defaults, no here-string fed to an
  interpreter) and does not run a command substitution inside a message heredoc of `git commit` or `git tag` whose
  body the message strip discards. Both classes are on main too, need no continuation, and go to a follow-up story.
- The lexer doesn't parse a `case` statement inside `$(…)` (its pattern's `)` closes the substitution early) or
  quotes nested inside `${…}` in double quotes, where bash honours quotes the lexer reads as closing the double quote:
  the lexer can lose track of quotes for the rest of the line, keeping continuations bash removes. The bare reading
  (no quote, comment or heredoc detection) is what covers it, and since round 3 a message heredoc's strip hides nothing
  after a delimiter it can't find. In a pattern of `${…}` in double quotes, where bash honours single quotes, the lexer joins
  the continuation: the pattern's text changes, nothing it splits (fail-closed).
- A heredoc opener inside arithmetic (`$((…))`, `((…))`, `$[…]`, a group within them) or inside `[…]` (a subscript, or
  a glob, read the same way) is a shift, not a heredoc; a here-string is no heredoc; a delimiter word holding an
  expansion or a substitution, or an unclosed quote, opens no heredoc the lexer reads (its body is read as commands);
  any other `<<` outside quotes is read as a heredoc, as bash reads it (round 4).
- A backslash ending the command is dropped (bash keeps it under `-c`, drops it at the end of a file): the guard
  reads the word without it, which can only make a flag look like itself.
- Where unsure, the lexer joins (round 1): an escaped character, a substitution or arithmetic just closed, and
  anything inside `${…}` start no comment and open no heredoc, and `$$` opens no ANSI-C quote.
- Speed (fail-closed): main's `commit -n` pattern scans from every `commit` word to the end of its segment, so a line
  of thousands of `commit` words in one segment that ends with a flag almost like `-n` takes tens of seconds at 80 KB
  on main already. A line holding continuations is judged in up to three readings (the bare one up to three times
  the command's length), so such a line can take two to three times main's time (measured at 80 KB: 64 s against main's
  30 s); a line without a `-…n` flag is not scanned at all (round 1). Claude Code lets a call through when a hook
  outlives its 60 s timeout (ESC-276), so the bound is not that timeout but the plugin's hook entry: `hooks/trusted.py`
  runs the guard in a child process and, past `GUARD_SECONDS` (45 s), kills it and blocks the call (ESC-279). Earlier
  notes here that said "past the hook's 60 s" meant that budget.
- Speed on cheap lines (round 4, accepted by the coordinator): where main is fast because it never sees the joined
  words, the extra readings cost more than three times main, all under about 3.5 s at 80 KB: heredoc openers 2.2 s
  against 0.6 s (3.6x), joined `commit` words 0.36 s against 0.09 s (4.2x), `$(` substitutions 3.1 s against 0.65 s
  (4.8x); a word split by continuations 1.9x; main's ESC-279 lines unchanged (1.0x).
- Over-block (round 4): in a command that holds a continuation, the bare reading reads quoted text, comments and
  heredoc bodies as commands, so one that names a refused action (a message quoting `git commit -n`, a script body
  that writes a protected path) is refused: join the lines, or write the script to a file and run it. Without a
  continuation such a command is judged as on main.
- Cap (round 4): a command with more than 16 lines that hold `#` or end in an escaped carriage return and continue is
  refused, as is one whose both-ways copies would outgrow twice its length.
- Cap (round 2): a command of more than 500 continuations is refused, a heredoc's body included (a long script written
  through a heredoc with many continuations is refused: write it with the Write tool instead).
- Over-block (round 3): a `git commit` or `git tag` message heredoc whose delimiter line is never found (unterminated,
  or joined onto its last line by a reading) is read as commands, not dropped as a message: a message mentioning a
  refused flag is then refused.

## Breaker rounds
- Round 1 · head 6184864c34ed67155b840bbf7d2558fc135107dd · 6 findings (3 HIGH, 3 MEDIUM): ESC-851 to ESC-854 · fixed in the commit that records this round
  - HIGH, in scope, open on main too: an escaped blank or operator, the closing parenthesis of a substitution and a
    blank inside a parameter expansion were read as the start of a comment, so a later continuation was kept and the
    word it split hidden from both readings. Only a `#` that starts a word outside `${…}` starts a comment. ESC-851.
  - HIGH, in scope, open on main too: the shell's pid parameter followed by a quote was read as ANSI-C quoting. ESC-852.
  - MEDIUM, in scope, open on main too: a heredoc opener inside a parameter expansion, and a heredoc delimiter split by
    a continuation (read as quoted), left the lexer in a heredoc body bash had closed. ESC-853.
  - MEDIUM, in scope, a speed regression against main (fail-closed): the joined reading fed main's quadratic
    `commit -n` pattern many more `commit` words. A line with no `-…n` flag skips that pattern; the near-miss case is
    a known limitation above. ESC-854.
- Round 2 · head 732b7efa5e43905513a471d0d94c16dc9abda757 · 5 findings (3 HIGH, 2 MEDIUM): ESC-855 to ESC-857 · fixed in the commit that records this round
  - HIGH, in scope, open on main too (four constructs, one cause): the lexer believed it was in a quoted heredoc body
    or a quote where bash was not (heredoc delimiters and bodies, arithmetic, substitutions), so it kept a
    continuation bash removes. Each misread is fixed, and, the coordinator's call as the stopping principle's simpler conservative
    rule, the naive reading is judged too (S5). ESC-855, ESC-856.
  - MEDIUM, in scope, a speed regression against main (fail-closed): the near-miss case of round 1 measured over
    30 s. A command of more than 500 continuations is refused (S4). ESC-857.
- Round 3 · head 4bdbffd5d248ff96f4a79b653d6b4a3dddb90a1c · 1 finding (1 HIGH): ESC-858 · fixed in the commit that records this round
  - HIGH, in scope, open on main too: the message-heredoc strip dropped the whole rest of the command when it found no
    delimiter line, which the blank and naive readings cause when they join a quoted body's last line onto it; with
    the lexer desynced by a known limitation, all three readings missed what followed. The strip now drops nothing
    past a delimiter that isn't there. ESC-858.
  - The round stopped early (a classifier ended the breaker's run): its fail-closed and speed checks are not done.
- Round 4 · head 654af0d176f6aeddd57fb3fe5758bc97e5acf770 · 37 fail-open findings (HIGH, none a regression vs main) · f7174aa152964ced36632cbb3af106c0113bcd38
  - The coordinator's final cold breaker. Every finding needed three readings to fail at once: the lexer desynced (it
    read a heredoc or a quote bash did not), main's blank reading split the protected word, and the naive reading
    removed backslash-newlines bash keeps, flipping the quote parity of the rest of the line. ESC-859, ESC-860.
  - The coordinator's call, past the cap: the naive reading gives way to the bare reading (S5), which depends on no
    quote, comment or heredoc state, and the desync clusters are fixed (ambiguity reads as no heredoc, joined).
  - Checked by the execution-oracle fuzz above: 0 holes on 11,802 inputs with a continuation.
- Round 5 · head 8dae08bdd5e83607357906dc512e02db04cb2071 · clean
  - The coordinator's final cold breaker: 0 regressions against main (main's reading is always judged). The lexer
    against bash on 10,000 scripts: 0 mismatches; 12,000 commands without continuations against main: 0 differences;
    continuations inserted at every position of 16 refused commands: 0 let through; the commit pattern's prefilter
    against the pattern on 100,000 strings: 0 misses; an execution oracle with real git and real hooks on about 14,000
    inputs, about 6,250 with continuations: 0 holes. Speed at most two to three times main on continuation inputs.
  - Two classes on main too, needing no continuation, are out of this story's scope and go to a follow-up story: words
    built by shell expansion (ANSI-C escapes, parameter defaults, here-strings fed to an interpreter), and a command
    substitution inside an unquoted-delimiter message heredoc of commit or tag, whose body the message strip discards.
  - LOW: on a backslash before a carriage return and a newline the head follows bash (no join), where main over-blocked.
