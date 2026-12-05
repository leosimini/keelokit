+++
id = "HARN-040"
epic = "HARN"
title = "The guard reads the words bash builds by expansion"
wave = 41
depends_on = ["HARN-039"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_expansions.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-040-guard-reads-expansions.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-039 breaker round 5"
+++
## Context
The guard judges a Bash command's text. Bash builds some words by expansion and runs some text the guard read as inert,
so a command could reach a refused action through a word the guard never saw spelled out. HARN-039's round 5 found
four classes, all on main and needing no line continuation:
1. Command substitution in a message heredoc: the strip of a `git commit` or `git tag` message heredoc discarded its
   body as text, though bash runs the substitutions in a body whose delimiter is unquoted.
2. ANSI-C quoting: no reading decoded `$'…'`, so its escapes could spell a refused word.
3. Parameter expansion: the word of a default form (`${x:-word}` and its kin) can be the word bash uses.
4. Here-strings fed to a shell: the text of `bash <<<'…'` is a script, and it was read as a quoted string.

What this story does NOT do:
- Track variables set earlier in the same command (`x=…; git commit $x`): see Known limitations.
- Judge text a shell reads through a pipe or a process substitution from a command that prints it (only heredocs and
  here-strings are read as what they feed).
- Fix the rest of the guard's backlog, among it rules that lose track of quotes after an apostrophe in a comment or a
  heredoc body (on main, with no expansion involved): see Known limitations.

## User story
As the person who owns the project, I want the guard to judge the words bash builds by expansion and the text bash runs
from a heredoc or a here-string, so that spelling a refused command through an expansion doesn't hide it.

## Acceptance criteria
```gherkin
Scenario: [S1] ANSI-C quoting is judged decoded
  When a word holds `$'…'` (hex, octal, Unicode, control and the other escapes bash decodes) or `$"…"`
  Then the guard also judges the command with each such word as bash builds it, in every reading HARN-039 judges
    (the lexer's, main's blank one, the bare one), and refuses if any reading is refused

Scenario: [S2] A parameter expansion's word is judged
  When a word holds `${name:-word}`, `${name-word}`, `${name:=word}`, `${name=word}`, `${name:+word}`, `${name+word}`
    or a pattern replacement `${name/pattern/word}`, nested ones too
  Then the guard also judges the command with each such expansion replaced by its word, and with each replaced by
    nothing, and refuses if any reading is refused

Scenario: [S3] What a heredoc or a here-string feeds a shell is judged as a script
  When a heredoc or a here-string is given to a line that holds a shell or another program that runs its input
    (directly, after a command runner, or down a pipe on the same line), or to xargs
  Then its text is judged as a script, as a shell's `-c` string is, and for xargs as the arguments it adds

Scenario: [S4] Nothing bash runs from a heredoc is dropped
  When a heredoc's delimiter is unquoted
  Then each command substitution in its body is judged as a command of its own, a message heredoc's included
  And a message heredoc is dropped only where bash reads a heredoc that no shell or argument reader takes
  And a heredoc whose delimiter is quoted stays inert text

Scenario: [S5] Everyday expansions pass, in time
  When a command uses ordinary `$'…'`, `${VAR:-default}`, a message heredoc with a harmless substitution, or a script
    given to an interpreter through a quoted heredoc
  Then the Claude hook lets it through
  And a command with no `$'`, `$"`, `${` or `<<` is read once, as on main
  And an 80 KB line of each construct is decided well within the hook entry's budget
  And a command that nests quotes, substitutions or expansions more than 64 deep is refused with what to do instead
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| ansi_c: bash's decoding of `$'…'`, checked against real bash | unit | tests/test_guard_expansions.py |
| Expander, stateless: the spelled-out readings | unit | tests/test_guard_expansions.py |
| inputs_problem, substitutions, strip_message_heredocs: what heredocs and here-strings run | unit | tests/test_guard_expansions.py |
| bash_problem: every reading, through the Claude hook | unit | tests/test_guard_expansions.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-040` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-05)
`bash_problem` adds, once a command holds `$'`, `$"` or `${`, spelled-out readings of each reading it already judges
(the command as written, HARN-039's joined and blank readings): a small lexer (`Expander`) follows quotes,
substitutions, backticks, `${…}`, comments, arithmetic and heredocs as bash does, decodes each `$'…'` as bash 5 does
(`ansi_c`, checked against bash 5.2 on every escape form; a zero byte ends the string), reads `$"…"` as `"…"`, and
writes the command back three ways: decoded only, with each default form and pattern replacement replaced by its word,
and with each replaced by nothing. Inside `"${…}"` the decoded text is written as double-quoted text, which bash
expands again (its `extquote`); the lexer runs again on its own output, up to three times, to follow that. These
readings drop comments and heredoc bodies, so an apostrophe in either can't hide a spelled-out word from the rules (a
body's own risks are judged from the readings that keep it, and by the inputs pass below). A stateless pass, with no
quote state at all, decodes every `$'…'` in place and replaces innermost default forms, for each reading and, with a
continuation, before the bare reading: a lexer that misreads a quote can't hide a decoded word from it. A command with
none of these is read as on main.

Once a command holds `<<`, `reading_problem` judges what bash runs from its heredocs and here-strings: each command
substitution in a heredoc body whose delimiter is unquoted, nested ones too, as a command of its own (whichever program
reads the body, a message heredoc's included), and the text a heredoc or a here-string feeds a line that holds a shell
or another program that runs its input (`STDIN_RUNNERS`: shells, `source`, `.`, ssh, xargs, …), as a script; for xargs,
the line with the text appended. The message-heredoc strip is judged both ways: as on main, and in a strict reading that drops a body
only where all of these hold (round 3, the coordinator's simpler rule, replacing one that trusted the lexer): every line
before the opener's is plain (no quote, `$`, backtick, bracket, brace, parenthesis, separator, `#`, backslash, `<`, `>`
or carriage return), the opener's line is a plain git command and its opener and nothing else (a plain `cd` or
`git add` joined by `&&` may come first), or the one exact `git commit -m "$(cat <<'EOF'` form whose body is followed by
a line starting with `)"`, the body ends at a line that is exactly its delimiter (with `<<-`, after its leading tabs) and no line before it starts with the delimiter word (round 4), at most one body per
command, and the lexer reads a heredoc with the same delimiter there, (round 2: a quote or
a substitution left open at the end of the opener's line carries that line on, and bash starts the body later; a
newline inside a substitution reads none of the outer command's heredocs), on a simple command with no such program (a `<<` in quotes or a
comment, or `echo git commit; bash <<E`, drops nothing there). For xargs, what it is fed is judged as the command it
runs, without xargs and its options in front, with the fed text as its arguments (round 2: only this form, judged once). Scripts holding no quote, backslash, `#`, heredoc or
unbalanced parenthesis or brace are judged together, one per line, so a body of thousands of substitutions costs one
judgment (round 1).

Known limitations (fail-closed, or no worse than main, since main's readings are always judged):
- Variables set earlier in the same command (an assignment, `read`, `printf -v`, arrays) are not followed when a later
  word expands them: no conservative rule falls out of a reader that doesn't run the shell. On main too.
- Other expansions that can build a word from a variable's value (`${x:offset}`, `${x^^}`, `${x@P}`, indirection,
  `$x` itself) are not spelled out; only forms whose result can be a word written in the command are.
- Mixed choices: each reading replaces every default form the same way (all by their word, or all by nothing); a
  command needing some replaced and others not is judged only through those two and the unexpanded text.
- Text a shell reads from a pipe or a process substitution of a command that prints it is not judged as a script; a
  heredoc or a here-string on the same line is. On main too.
- A command substitution outside a heredoc body is judged as main judges it (main's rules don't read every rule inside
  `$(…)`). On main too.
- Rules that lose track of quotes after an apostrophe in a comment or a heredoc body, with no expansion in the command,
  judge as on main; the spelled-out readings, which drop comments and bodies, don't have this.
- Over-block: a line that holds a shell and a heredoc reads the heredoc as a script even when the shell doesn't read
  it (`cat <<E > x.sh && bash x.sh` judges the body, which is what runs). A heredoc's unquoted body holding a
  substitution that names a refused action is refused even when only `cat` reads it, which is what bash runs.
- Over-block: decoding is applied where bash doesn't decode (every `$'…'` in the stateless pass): a harmless text that
  decodes to a refused word is refused.
- Cap: quotes, substitutions and expansions nested more than 64 deep are refused (EXPANSIONS_WHY).
- Lexer (round 3): the lexer reads a shift inside an array subscript followed by a word and a blank as a heredoc
  opener, and closes a substitution at a case pattern's parenthesis; quotes nested in a parameter expansion inside
  double quotes can desync it too. The message strip no longer trusts it on any line that could hold these (the strict
  reading's plain-line rule); elsewhere such a misread can only move what the spelled-out readings decode, and the
  stateless pass, which keeps no quote state, still decodes it.
- Over-block (round 4): a message whose body holds a line starting with its delimiter word, before the line that ends
  it, is read as commands in the strict reading (bash may end the body there, inside a substitution).
- Over-block (round 3): a message heredoc whose opener line, or any line before it, is not plain (a quoted `-m`, a
  pipe, a second message heredoc) is read as commands in the strict reading: a message that mentions a refused
  action is refused there. Write the message to a file and use `-F file`, or open the heredoc on a plain line.
- Speed (round 2, fail-closed, accepted by the coordinator): text fed to a shell or to xargs is judged again as a
  script, and a body of parameter expansions fed to a shell spelled out three ways: at 80 KB a heredoc of many lines fed
  to bash takes about 5 s against main's 2.3 s, a body of `${x:-a}` fed to bash about 5 s against 1.1 s (4.6x, measured again in round 4), a heredoc
  of 70 KB fed to xargs about 3 s against 0.8 s. All far under the hook entry's 45 s guard budget. Round 5: a long list
  of here-strings fed to shells grows faster than linearly and reaches the hook entry's budget near 50 KB, where the
  hook blocks the call (fail-closed).
- The harness-removal rule doesn't look past command runners other than a few (`xargs`, `timeout` and the like in
  front of a removal, or a removal's target piped into xargs): on main too, with no expansion involved (round 1). What
  a heredoc or a here-string feeds xargs is also judged as the command xargs runs, without xargs in front.
- A command substitution in double quotes or backticks outside a heredoc body is judged as on main (round 1).
- In a C locale bash writes a non-ASCII `\u` escape as text; the guard decodes it as a UTF-8 locale does. The words the
  guard protects are ASCII, written the same way in both.

## Breaker rounds
- Round 1 · head c1814b2f260b556ccdb1d171acba15e11fa82bb6 · 2 findings (1 LOW fail-open, open on main; 1 MEDIUM speed): ESC-906, ESC-907 · fixed in the commit that records this round
  - 0 regressions against main in 4,000 targeted probes; about 7,660 guard runs, 5,500 of them against the execution
    oracle (bash 5.2, git, rm and mv as logging stubs); lexer-desync attempts all caught.
  - LOW, open on main: what a here-string or a heredoc feeds xargs was judged with xargs in front, where the
    harness-removal rule doesn't look; it is now also judged as the command xargs runs. The rule's own blindness to
    runners (no expansion involved) is a known limitation above, for a follow-up story. ESC-906.
  - MEDIUM, speed (fail-closed): a message heredoc body of thousands of command substitutions was judged one
    substitution at a time, about 85 times main at 80 KB (1.6 s); quote-free ones are now judged together (0.05 s).
    ESC-907.
  - Out of scope, open on main: a command substitution in double quotes or backticks outside a heredoc body (a known
    limitation above).
- Round 2 · head 5502579ec866e065481950b58f3e8a14532c2be6 · 3 findings (1 HIGH fail-open, open on main; 2 MEDIUM speed): ESC-908, ESC-909 · fixed in the commit that records this round
  - HIGH, open on main, in the strip this story reworks: a quote or a substitution left open at the end of a message
    heredoc's opener line carries that line on, so bash starts the body later than the line after it; both strips
    dropped from the next line, hiding a line bash runs. The strict strip now drops a body only where the lexer starts
    it, on the line after the opener's, and the lexer reads a heredoc's body only at a newline of its own level, as
    bash does. The coordinator's call: in scope, fixed. ESC-908.
  - MEDIUM speed (fail-closed): a heredoc of 70 KB fed to xargs was judged as two reconstructed commands, 6.2 s against
    main's 0.8 s; only the command xargs runs is judged now (2.8 s), with 0 inputs main refuses let through on 12,000
    drawn (6,000 shaped for xargs). ESC-909. Text fed to bash at 80 KB, 5 s against 2.3 s, and a body of parameter
    expansions, 3.7x, are known limitations (the coordinator's call).
  - 0 regressions against main, 0 new over-blocks on everyday commands, 0 holes in 4,000 inputs wrapped in the story's
    constructs; about 13,000 runs.
- Round 3 · head 1ae40d3626a7d0f1fbbc87fb500200ea470faaad · 2 findings (2 HIGH fail-open, open on main): ESC-910, ESC-911 · fixed in the commit that records this round
  - HIGH, open on main: a shift inside an array subscript, followed by a word and a blank, on a line that also commits,
    was read by the lexer as a heredoc opener; both strips dropped the next line, which bash runs. ESC-910.
  - HIGH, open on main: a case pattern's parenthesis inside a substitution, or quotes nested in a parameter expansion
    inside double quotes, desynced the lexer on a line that opens a message heredoc; both strips dropped a line bash
    runs. ESC-911.
  - The third round in a row where the strip failed open through a lexer misread: the coordinator's call replaces the
    strict strip with a simpler conservative rule (plain opener line after plain lines, see Result) instead of patching
    the misreads, which are known limitations above.
  - 0 regressions against main in about 14,000 runs (10,300 against the oracle), 0 new over-blocks, no new speed
    finding.
  - Note: a round 4 past the cap of three is the coordinator's call, so the new rule meets a cold breaker of its own.
- Round 4 · head 73f8dbfd8ecb0f57cd1cbfeefee38682aff5abcf · 1 finding (1 LOW fail-open, open on main): ESC-912 · fixed in the commit that records this round
  - LOW, open on main: inside a substitution bash ends a heredoc body at a line holding the delimiter followed by the
    substitution's closing parenthesis; both strips look only for a line that is exactly the delimiter, so a later lone
    delimiter line made them drop the commands bash runs between the two. The strict reading now drops nothing when a
    line before the body's end starts with the delimiter word, in both forms (the coordinator's call). ESC-912.
  - The round-3 over-block (a message on a line that isn't plain, read as commands) confirmed as documented; the speed
    figure for parameter expansions fed to a shell corrected to 4.6x; 0 regressions (the first reading is byte for byte
    main's strip, 0 differences on 3,000 inputs), 0 new over-blocks on everyday forms, about 6,000 oracle runs.
  - The coordinator's call: no more rounds of this session's; the coordinator's final cold breaker is round 5.
- Round 5 · head d84d7e30548ac7d657e9077122890b4004c46726 · clean
  - Coordinator's final cold breaker: about 106,000 inputs and about 12,200 oracle runs; 0 regressions against main. Every reading main judges is still judged, and the guard's errors block.
  - Out of scope and open on main, sent to the backlog: runner names hidden by quoting or indirection; brace expansion; other programs that run text they are given (patch input, an editor set to a shell, other interpreters, git plumbing); shell-in-shell nesting deeper than three levels.
  - Speed (LOW, fail-closed): a long list of here-strings fed to shells grows faster than linearly and reaches the hook budget near 50 KB; recorded as a known limitation.
