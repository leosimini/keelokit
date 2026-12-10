+++
id = "HARN-048"
epic = "HARN"
title = "The guard splits a command where bash does"
wave = 52
depends_on = ["HARN-047"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_split.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-048-guard-splits-a-command-where-bash-does.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-047 breaker rounds 6 and 8 (pre-existing on main)"
+++
## Context
Two holes HARN-047's breakers found, open on main and confirmed with bash as the oracle. The guard's segments() splits
a command at `;`, `&&`, `||`, `|` and newlines, but not everywhere bash splits:
- A lone `&` (run in the background and go on) split nothing for segments(), spaced or glued, so every rule that reads
  per segment missed the command after it: the harness-deletion rule (rm, mv or git rm of .keelokit, eval and runners
  too) and the env rule (a git configuration variable before a git command, after a glued `&` or `|&`). The force-push,
  settings, hooks-bypass and location rules already refused those lines (they read the whole line).
- A separator or a newline inside an unquoted `$(…)`, backquotes, `<(…)`, `${…}` or arithmetic split the outer command
  for segments() and not for bash: the outer command's later arguments landed in a segment no rule judged as that
  command's arguments (a deletion target, a force flag, a hooks-bypass flag, an env setting's git, an eval script).
  The double-quoted forms were refused already.

Does NOT do:
- Change any reading the guard has: every new reading is judged beside them, and any refusal counts (the HARN-039,
  040, 041, 046 and 047 rule).
- Read a `case … in x)` pattern inside `$(…)`, a comment inside backquotes, the head-reading long tail of HARN-047
  (exotic coprocesses, a pipe of both streams with quoted closes), words, names and programs the shell builds, or
  programs outside the runner list (see Known limitations).
- Fix main's over-blocks HARN-046 unhid: their own story.

## User story
As the person who owns the project, I want the guard to split a command where bash splits it, so that a command run
after a background `&`, or the arguments after a substitution holding a `;`, can't hide a harness deletion, a force
push, a hooks bypass or an env setting from the rules.

## Acceptance criteria
```gherkin
Scenario: [S1] A lone background `&` hides no later command from any rule
  Given a command after a lone `&` (spaced, glued, after a background group or subshell, after `!`, `time`, an if
    or a loop, inside a substitution, behind a comment or a document with a quote)
  When it deletes or moves .keelokit, runs eval or a runner with such a deletion, or sets a git configuration
    variable for a hook-running git
  Then the Claude hook refuses it, as it refuses that command alone

Scenario: [S2] A separator inside a substitution hides no later argument
  Given an unquoted `$(…)`, backquotes, `<(…)`, `$[…]` or `$((…))` holding a `;`, a pipe, `&&`, a lone `&` or a newline
  When a later argument of the outer command is a harness target, a force flag, a hooks-bypass flag, the git an env
    setting reaches, or an eval script
  Then the Claude hook refuses it

Scenario: [S3] Everyday commands still pass
  When a command runs jobs in the background or redirects (`npm run dev & npm test`, `sleep 1 & wait`, `make -j4 2>&1 |
    tee log &`, `cmd &> out`, `cmd >&2`, `exec 3>&1`, `make |& tee log`)
  Or uses quotes, tests and substitutions (`echo "a & b"`, `[[ $a && $b ]]`, `echo $(date; whoami) done`,
    `files=$(git ls-files | grep py) && echo $files`, `for f in $(ls); do echo $f; done`,
    `git log --format="%h" $(git merge-base a b)..HEAD`)
  Or is a commit or PR heredoc whose prose holds `&` and `$(…)` with `;`
  Or uses job control (`kill %1`, `wait $!`, `nohup x &`, `disown`)
  Then the Claude hook lets it through

Scenario: [S4] No slowdown on everyday commands
  When a command holds no lone `&` and no substitution holding a separator
  Then it is read no more times than on main
  And an 80 KB line of each new form is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| bash_split: a lone `&` and `|&` as bash splits them, each substitution holding a separator as one word | unit | tests/test_guard_split.py |
| split_readings and bash_problem, every rule family | unit | tests/test_guard_split.py |
| per_call and the per-call script memo: the same verdicts, within the budget | unit | tests/test_guard_split.py |
| bash 5 as the oracle: the hidden command runs | unit | tests/test_guard_split.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-048` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-10)
`bash_problem` adds readings, never removes one:
- `split_readings`: when the command holds a lone `&` (not `&&`, `>&`, `<&`, `&>`) or a substitution and a
  separator, each reading (its heredoc documents dropped as bash ends them, documents_texts) is also judged as
  `bash_split` reads it: each lone `&` outside quotes, `${…}` and arithmetic as `;`, inside substitutions too (so
  HARN-047's inner-command reading sees the command after it), each `|&` as a pipe; and then also with each outermost
  `$(…)`, backquoted command, process substitution, `${…}` or arithmetic expansion that holds a separator as one plain
  one (`$(:)`, a backquoted one too, `<(:)`, `${_}`, `$((0))`), so the outer command keeps its later arguments for every rule.
  Its inner commands are judged on the other readings, as HARN-047 S3 judges them. An unclosed substitution (a syntax
  error to bash) ends the split there.
- Speed: each new reading is a whole pass of the rules, as long as main's on the same line with `;`. `per_call`
  keeps the per-word filesystem answers (protected_why, in_plugin, claude_settings, claude_dir, settings_dir,
  mentions_settings) for the rest of one top-level call, and a script a shell or eval runs is judged once per call and
  depth (`eval x & eval x & …`); outside a call nothing is kept. Both are pure functions of their arguments, the files
  and the environment within one call; no rule changed.

Round 1, fixes (all additive or narrowing this story's own readings):
- `arith_end` tells arithmetic from a substitution as bash does (a `)` closing the first `(` and not followed by
  another makes `$((`/`((` a substitution or subshells, `$((true) & (rm …))`); such a one is spelled `$( (` on the
  split reading, so HARN-047's inner reading takes it for a substitution too. ESC-1174.
- A third split reading, `bash_split(…, "inner")`: from the innermost out, each nested substitution holding a separator
  or a quote reads as nothing, so a substitution's own command keeps its later arguments (`$(git push $(a;b) -f)`,
  `$(eval $(a;b) '…')`, `$(echo "$(echo "'")" & rm …)`); the lone `&` reads as `; ` (HARN-047's inner reading finds eval
  by its blanks). ESC-1175.
- The gates and bash_split read a `>`, `<` or `&` behind a backslash as plain (`echo \>& rm …`, `echo \&& rm …`,
  `$(echo \>|cat)`); a pipe after an escaped `>` is spaced (segments() read `\>|` as `>|`); a backquoted command
  without parentheses is read as `$(…)` with bash's backquote escapes resolved. ESC-1176.
- A lone `&` nested deeper than MAX_SPLIT_DEPTH substitutions refuses the command (SPLIT_WHY, fail-closed) instead of
  being kept as written. ESC-1177.
- The opaque reading also reads a substitution holding a quote as one word: a double-quoted substitution holding a
  quote of the other kind (`"$(printf "it's")"`) opened a quote for segments() to the end of the line, after any
  separator (main's own class, fixed here as S1 names quotes as decoys). ESC-1178.

Round 2, fixes (all additive or narrowing this story's own readings):
- `paren_matches` matches the parentheses once per text, quotes, `$'…'`, escapes and backquoted text skipped, and
  inside double quotes only a substitution's; arith_end looks its answer up (it scanned to the end from every `((`,
  70 s on 30 KB of unclosed ones), and a quoted `))` closes no arithmetic (`$(( "))" )) & rm …`). ESC-1179, ESC-1180.
- A further split reading reads every backquoted command as `$(…)` with its escapes resolved wherever that reads
  whole (`` x=`echo \\" & rm …` ``); the first split reading keeps round 1's narrower rule. ESC-1181.
- The inner reading also gathers each nested substitution's text as it read it (its own nested ones as nothing), and
  split_readings judges them as substitutions of their own (`: $(…)` lines): a level two deep keeps its arguments.
  ESC-1182.
- The split reading is also made for an escaped `>` before a pipe (`echo \>|rm …`), which it spaces; and the depth
  bound refuses only a lone `&`. ESC-1183.

Round 3, fixes (all additive, narrowing this story's own readings, or fail-closed):
- `split_subst_end`: bash_split ends a `$(…)` or process substitution reading a `${…}`, `$[…]` or `$'…'` whole, whose
  parentheses close nothing (`$(basename ${f%(*}) & rm …`); the shared substitution_end is left as it is. ESC-1184.
- The opaque and inner readings are also built from the escapes reading (`` `rm \$(a;) .keelokit` ``), and a
  backquoted command whose last backslash would escape the close is read with it as a word. ESC-1185.
- The inner reading refuses a separator nested deeper than MAX_SPLIT_DEPTH (SPLIT_WHY). ESC-1186.
- A `$((` whose text holds a backquote is read as a substitution on the split reading (a backquoted `)` makes it one
  to bash). ESC-1187.
- Past MAX_SPLIT_LINE (16 KB), split readings longer in all than MAX_SPLIT_VOLUME (8) times the command refuse it
  at once (SPLIT_LONG_WHY, fail-closed): each is a pass of the rules, and every base reading got its own. Long
  everyday scripts with `&`, substitutions and comments stay far below it; heredoc documents are dropped before it
  counts. ESC-1188.

Round 4, fixes (the coordinator's final breaker; its patch, applied to both guard copies; additive, or fail-closed):
- `dollar_brace_end` ends a `${…}` as bash does (nested only by another `${`, quotes, substitutions, `$[…]`,
  escapes and `$$` skipped); `first_close_differs`, a linear pre-check, has split_readings make its readings again
  (`split_more(…, again=True)` with `_FIRST_CLOSE`) wherever a `${…}` holding a bare `{` ends elsewhere for bash than
  for brace_end, or a `$((` that is no arithmetic ends elsewhere by its parentheses alone, or `$$'` is in the text;
  on those readings `split_brace_end` uses it, such a `$((` (or its `$( (` spelling) is ended by substitution_end, and
  `$$` is skipped. It only adds readings. ESC-1189, ESC-1190, ESC-1191.
- Round 3's volume cap counts against the base readings too (max of the command and their sum), and past 16 KB a
  split reading not begun SPLIT_SECONDS (30 s) into the call refuses the command (SPLIT_LONG_WHY, fail-closed under
  the 45 s budget): realistic long scripts pass whole. ESC-1192.

Round 5, fixes (the coordinator's final breaker; its patch, applied to both guard copies; only adds refusals):
- dollar_brace_end reads a `$'…'` whole, and it and the double-quote end it uses end a `$(…)` with split_subst_end
  (`${z#$(echo ${x%%(*})} & …`). ESC-1193, ESC-1196.
- first_close_differs always makes the readings again on `$${` or `\${`, and its count gate no longer skips a text
  holding `$'`, `$[` or `$(`. ESC-1194, ESC-1196.
- `fallback_end` ends a `$((` that is no arithmetic, or a `$( (`, on the readings made again by its parentheses
  with each inner `$(…)` as bash ends it; a `$( (` written in the text itself is read with split_subst_end
  (`_FIRST_CLOSE` "written" in split_more). ESC-1195.

Round 6, fixes (the coordinator's final breaker; its patch, applied to both guard copies; only adds refusals):
- first_close_differs is gone: split_readings makes its readings again whenever `${`, `$((` or `$$'` is written (a
  pre-check scanning the raw text stopped at a `${` bash never reads, in quotes, backquotes or a comment); a reading
  equal to one already made is dropped, and the again pass is skipped when its readings differ only in spelling
  from the same readings made with every expansion ended as on the first pass (`split_more(…, "plain")`): without
  that, HARN-046's long-line test ran past its limit and an 80 KB line main allows was refused at the deadline.
  ESC-1197.
- fallback_end reads a `$'…'` whole outside quotes, a `${…}` or `$[…]` whole inside double quotes, and skips `$$`.
  ESC-1198.
- `dollar_paren_end` ends a `$((` (and on the respelled readings a `$( (`) by its parentheses wherever it is nested,
  in a `$(…)` or a `${…}` too. ESC-1199.
- split_more gets a third mode, built from the base readings and run only where `written_differs` finds a `$( (`
  that ends elsewhere parsed as a command than by its parentheses: a written `$( (` is parsed as a command. ESC-1200.
- Speed only, same output: the "again only when it differs" check is now a flag set during the again pass
  (`_DIVERGED`, wherever it takes another end than the first pass would), and bash_split copies a run of plain
  characters at once (`PLAIN_RUN`); HARN-046's long-line test is back within 9e3c07f's time on a slow runner.

Round 7, fixes (the coordinator's final breaker; its patch, applied to both guard copies; only adds readings):
- The readings are also made again when the text holds `$$[` or `$$(` (a pid then a plain bracket or parenthesis,
  read as an opener on the first pass); the `$$` skip sets the divergence flag, so they are kept. ESC-1201.
- split_more gets one more written reading built from the text itself, its `$((` not respelled, gated by
  written_differs and the new `dparen_differs`: a written `$( (` and a `$((` that is no arithmetic each end where
  bash ends them in one reading. ESC-1202.

Other places where bash and segments() split differently, classified:
- `|&` (a pipe of both streams): segments() split at the pipe and left the `&` glued to the next command; the split
  reading reads it as a pipe (fixed).
- `;&` and `;;&` (case fall-through): already refused on main; the split reading reads the `&` as `;`.
- A newline or `&&` inside `[[ … ]]`, `;` or `|` inside `((…))`, a case pattern `a|b)`: segments() splits more than
  bash there; nothing runs inside those, and the head reading skips case patterns (HARN-047), so no command hides.
- A coprocess: no split mismatch (`coproc` is read by HARN-047's head reading).
- `${…}` and `$((…))` holding a separator: an over-split that cut the outer command; read whole on the opaque reading
  (fixed with the substitutions).

Known limitations (fail-closed, or no worse than main):
- A `case … in x)` pattern inside `$(…)` (HARN-041 round 21's G1): the substitution ends at the pattern's `)`.
- A comment inside backquotes; the head-reading long tail of HARN-047 (exotic coprocesses, a pipe of both streams
  with quoted closes).
- Words, names and programs the shell builds, and programs outside the runner list (`xargs`), as in HARN-041's
  limitations; an alias defined after a `&` (main's class).
- Fail-closed: two substitutions holding separators as a command word and its first argument (`$(a;b) $(c;d)`) read
  as main reads a built command word and argument, and are refused (main refuses `$(a) $(b)`).
- Main's over-blocks HARN-046 unhid: their own story.
- From round 1 (out of scope or main's own class): the env rule inside a double-quoted substitution
  (`"$(GIT_CONFIG_GLOBAL=x git commit …)"`, main's class as in HARN-047); a case arm inside `$(…)`; a backquoted command
  holding parentheses keeps its escapes unresolved on the split reading (round 2 resolves them wherever the command
  reads whole); main's `find … -exec` over-block, now also after a `&`.
- From round 3 (out of scope, main's own class, or fail-closed): an eval glued to a subshell's open with an
  expansion argument (`(eval $(:) '…')`, main's class with or without a separator; its own story); a command word
  built from a substitution's output; a `\"` bash resolves inside a double-quoted backquote; a backquoted `)` in
  arithmetic at command position whose subshell the inner reader misreads.
- From round 5 (syntax-error junk, no damage path found): an unclosed parameter expansion inside arithmetic and a
  bracketed arithmetic close inside an expansion still split unlike bash.
- From round 4 (fail-closed, or not realistic): past 16 KB the heaviest contrived split shapes (80 KB) refuse at
  the 30 s split deadline (fail-closed); some syntax-error junk in arithmetic contexts still splits differently from
  bash.
- From round 2 (out of scope or main's own class): a target the shell builds (`.keelokit${x#*}`, `.keelokit"$()"`);
  a case arm inside `$(…)`; the env rule inside a double-quoted substitution or backquotes.
- From round 8 (main's own class, or shared with earlier heads): a runner given options after a lone ampersand is
  read as main reads it, open without the ampersand too; case arms inside a command substitution, and targets and
  command words the shell builds, as above; two everyday shapes refused, as by earlier heads of this story: a
  nested shell call holding a substitution, and a heredoc close line holding an apostrophe inside a substitution.

## Breaker rounds
- Round 1 · head acb8c1213be00ff6af1b3e33ce6fe010f4e11a64 · 7 fail-open of this story's scope, all open on main (a double parenthesis bash reads as a substitution, a substitution nested in another, an escaped redirection or ampersand before a lone ampersand, an escaped redirection before a pipe, a lone ampersand nested past the depth bound, a quote of the other kind in a double-quoted substitution), 0 regressions, 0 everyday over-blocks, speed within budget: ESC-1174, ESC-1175, ESC-1176, ESC-1177, ESC-1178 · fixed in the commit that records this round
  - A cold breaker: about 52,700 attacks (a decoy, separator and attack grid, a nesting fuzzer, a token fuzzer, about
    500 by hand), every head-allowed one through bash 5 with a logging git stub; 889 everyday commands; 33 long-line
    shapes timed against main; the head against a copy without the per-call memo, 0 differences on 5,820 inputs.
  - Everyday: the only head-only refusals were main's `find … -exec` class after a `&` (main refuses it alone).
  - After the fix: the round's 584 damage repros all refused but the out-of-scope classes (the env rule inside a
    double-quoted substitution, a case arm inside `$(…)`); 0 everyday over-blocks; the worst long line 22.6 s against
    main's 7.8 s (`eval "$(a;b)" &` repeated, a third split reading's pass), the others at most 15.6 s.
- Round 2 · head 4af32d5aa0e31bab1206b56236d7b922a83edc23 · 1 speed regression of this story's reading (round 1's arithmetic test, quadratic on unclosed double parentheses: 70 s on 30 KB, past the hook's timeout), 3 fail-open of this story's scope (a quote inside arithmetic, backquote escapes beside a quote, a substitution two levels deep emptied whole), 0 regressions against main, 0 everyday over-blocks: ESC-1179, ESC-1180, ESC-1181, ESC-1182, ESC-1183 · fixed in the commit that records this round
  - A cold breaker: about 150,000 attacks (six token-fuzzer seeds, an arithmetic fuzzer, nesting, backquote-escape,
    escape-context, heredoc and S2 grids, about 150 by hand), every head-allowed one through bash 5 with a logging
    git stub; 2,068 new everyday commands and round 1's 861; round 1's repros as regressions.
  - Also fixed from its notes: an escaped `>` before a pipe with no `&` (main's class, ESC-1183), and the depth bound
    firing on `&&` or `2>&1`.
  - After the fix: the two rounds' 4,023 repros and grids all refused but the out-of-scope classes (targets the
    shell builds, case arms inside `$(…)`, the env rule inside double-quoted substitutions), and never looser than
    4af32d5; 0 everyday over-blocks beyond main's `find … -exec` class; 30 KB of unclosed parentheses decided at
    once; the worst long line 21.7 s against main's 8.6 s.
- Round 3 · head 01b2155a009882059f78d5cbf92d31dd8ddad65f · 1 speed finding (an 80 KB line mixing expansions, backquotes, nested substitutions, a lone ampersand and a comment took about 50 s against main's 10, every base reading getting its own split readings), 4 fail-open of this story's scope (a parenthesis inside a brace or arithmetic expansion in a substitution, an escaped substitution in backquotes, a separator nested past the bound, a backquoted close in arithmetic), 0 regressions against main or 4af32d5, 0 everyday over-blocks: ESC-1184, ESC-1185, ESC-1186, ESC-1187, ESC-1188 · fixed in the commit that records this round
  - A cold breaker: about 108,000 attacks (a paren-matcher fuzzer, a grammar fuzzer of nested substitutions, quotes,
    escapes, comments and heredocs, a backquote-escape grid, a nested-level grid, about 200 by hand, and the earlier
    rounds' 3,857 repros), every head-allowed one through bash 5 with a logging git stub; 1,535 new everyday
    commands plus the earlier 2,929.
  - After the fix: 7,240 repros and grids of the three rounds never looser than main or 01b2155; all refused but the
    out-of-scope classes (targets and command words the shell builds, an eval glued to a subshell's open, case arms
    inside `$(…)`, the env rule inside double-quoted substitutions, a `\"` in a double-quoted backquote, a
    backquoted close in arithmetic at command position, and junk glued to a force flag, which git rejects); 0
    everyday over-blocks in the three corpora (4,464 commands) beyond main's `find … -exec` class; the round's slow
    lines refused in about 1 s, and the worst of 92 long-line inputs 29.4 s against main's 15.0 s.
- Round 4 · head 6851c5a1cc219337e28210320ec3fa2a5ecfba20 · 4 findings (a bare brace inside a parameter expansion was counted as nesting where bash closes the expansion at the first close brace, so what follows was never split; a `$((` that is no arithmetic was split as if an expansion inside it opened something; a PID expansion followed by a quote was read as an ANSI-C string; the long-line cap counted readings per byte and refused realistic long scripts at once) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro re-run with fresh loads of main c2860c1, 01b2155, the head
    and the fix; bash deletes or moves the directory in every harness repro. ESC-1189 to ESC-1192.
  - The fix against the head: 0 looser and 34 stricter (all attack probes) on 26,011 inputs; 0 regressions on the
    diff, fuzz and grammar corpora; 17 everyday `${…{…}` commands equal to main.
  - Speed: the suites' worst 8.1 s against main's 24.0 s; 2,000 short commands 13.0 s against 15.4 s; realistic long
    scripts at 17 and 80 KB pass in 4.3 and 19.1 s; the heaviest 80 KB shapes refuse at the 30 s deadline.
- Round 5 · head 828c8c9304193f582633ed8a15ef324e525547b9 · 4 findings (a substitution inside a parameter expansion, its own expansion holding a parenthesis, was ended where bash does not end it; a brace after a PID expansion or an escaped dollar was counted as an expansion opener by the pre-check; a subshell substitution or a non-arithmetic double parenthesis holding such an expansion was ended by plain parenthesis matching; an ANSI-C string inside a double-quoted expansion was not read whole; in each the command after a lone ampersand was never split out) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro re-run with fresh loads of main c2860c1, 6851c5a, the head
    and the fix; bash deletes the directory in every repro; none a regression (main, 6851c5a and the head all allow
    them). ESC-1193 to ESC-1196.
  - The fix against the head: identical on 23,648 everyday commands; on 1,010 attacks 0 looser and 906 stricter;
    0 regressions on 54,676 differential inputs; 136 realistic long inputs of 16.5 to 100 KB pass, as on main.
  - Speed: 2,000 short commands 12.7 s against main's 14.6 s; heavy lines up to 16 KB 20.0 s against 9.3 s, under
    budget.
- Round 6 · head 9e3c07ff3ee12bbcb25d0884f9e40213df160d95 · 4 findings (the first-close pre-check scanned the raw text and stopped at an expansion opener that bash never reads, inside quotes, backquotes or a comment, so the readings made again never ran; the fallback end of a non-arithmetic double-paren substitution read an ANSI-C string and a double-quoted expansion differently from bash; a double-paren substitution nested in a command substitution or an expansion was ended by the substitution scanner instead of its parentheses; a written subshell inside a command substitution was ended by its parentheses on the opaque reading where bash parses it as a command) · fixed in the commit that records this round
  - The coordinator's cold breaker, every repro re-run with fresh loads of main c2860c1, 828c8c9, the head and the
    fix; bash deletes the directory in every harness repro; main allows every one. ESC-1197 to ESC-1200.
  - The fix: 0 hits on grids of 17,850, 33,750, 910 and 15,552 inputs; 0 regressions against 828c8c9 on the fuzz
    seeds; on the full corpus of 90,846, 0 looser and 2,338 stricter, all with bash damage, none main-refused; the
    everyday corpora (about 30,000) equal to 828c8c9.
  - Speed: the worst long shape 23.2 s against main's 9.7 s, under budget; 2,000 short commands 18.9 s against
    16.1 s; the long-input deadline refusals the same as the head's (round 4's class).
- Round 7 · head 8e5eb58fd593a7f476335ac42eeee432af2caa17 · 2 findings (a pid followed by a plain bracket or parenthesis inside a command substitution was read as an arithmetic or command substitution opener on the first pass, and the readings made again did not run on it, so the substitution swallowed the rest of the line; a written subshell beside a double-paren substitution that is no arithmetic was ended alike in every reading made again, so no reading ended both where bash does and the outer command lost its later arguments) · fixed in the commit that records this round
  - The coordinator's cold breaker, every repro re-run with fresh loads of main, 9e3c07f, 8e5eb58 and the fix; bash
    deletes the directory in every harness repro; main allows every one. ESC-1201 and ESC-1202.
  - The fix: verdicts equal to the breaker's own fix on 91,336 corpus commands; 0 regressions against main on
    113,686 differential commands; a 120,000-command fuzz found only the known case-arm class; the everyday corpora
    equal to 9e3c07f's.
  - Speed unchanged: the S6 80 KB subtest 14.5 s against the speed commit's 14.4 s; the heaviest shape 22.5 s.
- Round 8 · head edb37720c4b4402236de2ffb003c849566e24dfb · clean
