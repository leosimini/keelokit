+++
id = "HARN-047"
epic = "HARN"
title = "The harness and push rules see every line bash runs"
wave = 51
depends_on = ["HARN-046"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard_hidden_lines.py", "scripts/unit_shard.py", ".keelokit/critical.toml", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-047-guard-sees-every-line-bash-runs.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
origin = "HARN-046 breaker rounds 1 to 4 (pre-existing on main)"
+++
## Context
Three holes HARN-046's breakers found, open on main and confirmed with bash as the oracle:
- A compound array assignment bash rejects (an unquoted `(`, `;`, `&`, `|`, `<` or `>` inside the array literal) is a
  syntax error for that line only: bash drops the rest of the line, a quote that opens there included, and goes on
  with the next lines. The guard kept reading that quote as open, so every later line was quoted text to every rule
  family (harness deletion, force push, settings writes, the env rule, the location rule).
- The harness-deletion rule splits the command with segments and shlex and knows no heredoc: a plain document
  (`cat <<E` … `E`) whose body holds one quote hid every later line from that rule. The other rules read the same
  command right (they use the heredoc lexer).
- A harness deletion or a force push inside a command substitution was not refused where the outer words hid it (a
  substitution's words on an `echo` line, a double-quoted one, a process substitution, nested ones). The settings-write
  rule had the same gap inside double quotes.

Does NOT do:
- Change any reading the guard has: every new reading is judged beside them, and any refusal counts (the HARN-039,
  040, 041 and 046 rule).
- Read a `case` pattern inside a substitution, words the shell builds, programs outside the runner list, an unbalanced
  quote or a heredoc inside backquotes (see Known limitations).
- Fix main's over-blocks HARN-046 unhid (a receiver word with location words in a commit body, a conda hook
  evaluated, `.env.local` writes, `git worktree list`): their own story.
- The hook-side backstop (the commit hook judging the commit itself): its own story in the backlog.

## User story
As the person who owns the project, I want the guard's harness and push rules to read every line bash runs, so that
an array literal bash rejects, a quote in a document or a command inside a substitution can't hide a harness deletion,
a force push or a settings write.

## Acceptance criteria
```gherkin
Scenario: [S1] An array literal bash rejects hides no later line from any rule
  Given a command holding an array assignment whose literal holds an unquoted `(`, `;`, `&`, `|`, `<` or `>` and then
    a quote (on its own line, after another command, inside a substitution, an if body or a multi-line literal, after
    a heredoc start or a continuation on that line, or followed by a comment with a quote)
  When a later line holds a keelokit harness deletion, a force push, a settings write, an env setting for a
    hook-running git or a location command
  Then the Claude hook refuses it, as it refuses that line alone

Scenario: [S2] A document's quote hides no later harness deletion
  Given a heredoc that nothing runs as a script (`cat <<E`, quoted or not, `<<-`, piped, in a substitution, two on one
    line) whose body holds one quote
  When a later line deletes or moves .keelokit or .keelokit/bin
  Then the Claude hook refuses it

Scenario: [S3] A substitution's command is judged as a command of its own
  Given a harness deletion, a force push, a hooks bypass or a settings write inside `$(…)`, backquotes, `<(…)` or
    `>(…)`
  When the substitution is an argument, in an assignment, in a double-quoted argument, nested in another, or in a test
  Then the Claude hook refuses it

Scenario: [S6] A group, subshell or reserved word hides no harness deletion
  Given a harness deletion inside a brace group, a subshell (its target glued to the close too), an if, for or while
    body, after `!` or `time`, or in a function body
  When the hook judges the command
  Then the Claude hook refuses it
  But a group or subshell removing other files passes

Scenario: [S4] Everyday commands still pass
  When a command assigns real arrays (`arr=(a b "c d")`, `files=($(git ls-files))`, `declare -a x=(1 2)`, multi-line
    arrays with comments)
  Or uses `echo "$(git rev-parse HEAD)"`, `x=$(git push --dry-run 2>&1)`, `$(git log -1 --format=%s)`,
    `$(rm -f tmp.txt)`, `$(git push origin main)`, the test builtin with substitutions
  Or an unclosed `$(` that bash never reads as a substitution: in single quotes, a quoted heredoc body (a commit or PR
    message, a document, markdown code), behind a backslash, in a sed or grep pattern
  Or a commit or PR heredoc names `rm -rf` and `--force` in prose, or `cat <<'EOF'` writes a document with
    apostrophes before ordinary commands
  Then the Claude hook lets it through

Scenario: [S5] No slowdown on everyday commands
  When a command holds no array literal bash rejects and no heredoc
  Then it is read no more times than on main
  And an 80 KB line of each new form is decided within the hook entry's budget
```
The guard still only blocks or lets a call through (INV-002). A dry run (`git push --dry-run`) pushes nothing and is
no force push; `git push -f --dry-run` is still refused, as on main.

## Testable units
| Unit | Test type | File |
|---|---|---|
| array_error_readings and array_end: bash's compound-assignment error, the line dropped from there | unit | tests/test_guard_hidden_lines.py |
| harness_removal on documents_dropped and without_heredoc_bodies(drop) | unit | tests/test_guard_hidden_lines.py |
| substitution_commands and substitution_problem: each inner command judged by the harness, hooks and settings rules | unit | tests/test_guard_hidden_lines.py |
| sourcing_command: a named descriptor's redirection | unit | tests/test_guard_hidden_lines.py |
| bash_problem and the Claude hook, every rule family | unit | tests/test_guard_hidden_lines.py |
| bash 5 as the oracle: the hidden command runs | unit | tests/test_guard_hidden_lines.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-047` on the completing commit, its breaker rounds recorded below.

## Result (2026-12-08)
`bash_problem` and `rules_problem` add readings, never remove one:
- `array_error_readings`, on the command as written and on every reading of a command holding `=(`: where an
  assignment word (`a=(`, `a+=(`, `a[1]=(`, after `declare` and the like too) opens an array literal that holds an
  unquoted `(`, `;`, `&`, `|`, `<` or `>` (found with bash 5: those, and only those, make it drop the line and go on;
  `<(…)`, `>(…)`, quotes, substitutions, `${…}` and comments are words or part of the literal), two readings: the
  command with that line dropped from the assignment (or from the outermost `$(…)`, process substitution or double
  quote holding it) to its end, and with the whole line dropped (a `<<` before it on the line starts no heredoc,
  since bash ran nothing of it). The newline stays; each later such line is dropped in the same pass. Heredoc bodies
  and backquoted commands are not scanned there (a backquoted command is judged as a command of its own). Each
  reading is also judged joined and with its comments cut.
- The harness-deletion rule also judges the command with its documents dropped (`documents_dropped`, the text pieces
  of heredoc_pieces) and as `without_heredoc_bodies(drop=True)` reads it (a body a shell reads joined to its line).
- `substitution_problem`: each `$(…)`, backquoted, `<(…)` and `>(…)` command's inner text, inside double quotes too,
  nested ones to the script depth, the heredoc documents dropped first, judged by the harness-deletion rule, the
  hooks-bypass and force-push rules (GIT_NO_HOOKS, as rules_problem reads them) and the settings-write rule. Each
  distinct inner text is judged once per process; inner texts longer in all than three times the command (deep
  nesting on a long line, never an everyday shape) are refused without reading (SUBSTITUTIONS_WHY, fail-closed).
- `sourcing_command` reads a named descriptor's redirection (`{fd}> f`, `{fd}>f`) as a redirection with its target
  (HARN-046 round 5's note); no verdict changes elsewhere.

Round 1, fixes (all additive or narrowing this story's own readings):
- A subscript is read with its quotes and substitutions, in the literal at a word's start (`[)]=x`) and in the
  assignment word (`a["]"]=(`, `a[$(echo ])]=(`); the array readings also run on the command with its documents
  dropped (a quote in a document inside the literal). ESC-1149.
- `documents_texts`: the documents dropped where bash ends them, at the delimiter line alone (heredoc_pieces mode 1)
  and also at `EOF)` (a new mode 3, as inside a substitution), and with a delimiter holding `$` read literally
  (`literal_delimiters`, `<<$x`); the harness rule judges those texts, and the substitution rule reads its inner
  commands from them instead of the fail-closed reading (a line that only starts with the delimiter, `EOFs are fine`,
  hid later lines from the harness rule, and in a commit message made the substitution rule read backquoted prose as
  commands). ESC-1150, ESC-1152.
- substitution_commands reads arithmetic's inner text for substitutions (`$(( $(…) ))`, `$[ $(…) ]`), and a script a
  shell or eval runs inside a substitution is judged as a command of its own. ESC-1151.
- The harness rule reads past a group, a subshell, a reserved word or a function head (`{ rm …; }`, `(rm …)`,
  `if …; then rm …`, `f() { rm …; }`), and a target glued to a subshell's or group's close; main let those through
  (sent by round 1's breaker as main's own class; small and additive, so fixed here at the coordinator's word, S6).
  ESC-1153.

Round 2, fixes (all additive or narrowing this story's own readings):
- The array reading scans inside arithmetic and `${…}` (each a frame), reads the word right after `"$(`, and takes a
  rejected literal inside another literal's unclosed substitution for an error on that line (one level, at most four
  words: each try may read to the end). Its heredoc bodies end where bash ends them (`EOF)` inside a substitution
  only). ESC-1154.
- documents_texts also reads a delimiter glued to a substitution's close (`$(cat <<EOF)`: bash reads the body from
  the next lines), a `$` delimiter's line followed by `)`, and an empty quoted delimiter's `)` line; mode 3 (`EOF)`)
  applies only to a heredoc started inside a substitution (a commit message's `END) is not the end` line is the
  message's at the top level). ESC-1155.
- substitution_commands also takes `$((…) )` that ends in no `))` as a substitution holding a subshell; a script a
  shell runs is also judged with the escapes bash resolves in double quotes resolved (`bash -lc "… \$(…)"`). ESC-1156.
- The harness rule's reading past what comes before the command (harness_command_words) also skips a case word and
  its pattern, `|&`'s `&`, `time -p`, `exec`, `coproc NAME`, `!(`, `f ()` and `f(){`, reads find's action with a glued
  close, and a target cut at a glued `&`, `|`, `;` or redirection; main's own reading of each segment stays as it was.
  ESC-1157.
- Round 1's glued-close reading took a lone `)` or `}` for a target (an empty word that reads as covering the
  harness) and read past a comment: a spaced close at a group's end is no target now, a word that starts a comment
  ends the words, and the documents readings of the harness rule cut comments too. ESC-1158.

Round 3, fixes (all additive or narrowing this story's own readings):
- The array reading takes `$$` as one token (the pid: `$$(` is `$$` and a rejected `(`), and, inside a substitution,
  an escaped operator in a literal for a rejected one, as bash 5.2 reads it there; the bracket cuts of HARN-046 also
  run on the array readings. ESC-1159.
- The harness rule also judges the documents texts cut by bash's comment rule (a comment's quote joined the next
  line's segment). ESC-1160.
- A shell or eval behind a group, a subshell, a reserved word, `command` or an assignment is read as such, in a
  substitution and at the top level (`{ eval '…'; }`, `$( ( eval '…' ) )`); the head reading also skips a spaced or
  glued case pattern, exec's options and a leading redirection, and reads find's action glued to a redirection.
  ESC-1161.
- A reading that joined continuations takes its substitutions and the harness rule's documents texts from the command
  as written, with its documents dropped there and each text joined after (a commit or PR message whose last line ends
  in a backslash was read past its delimiter, and its backquoted prose taken for commands); the harness rule's
  documents readings are the bash-exact ones only (the fail-closed one kept a body where a line only starts with its
  delimiter and read the prose as commands), and an inner command's own heredoc bodies are data. ESC-1162.
- A command longer than 16 KB that holds an array literal bash rejects is refused unread (ARRAYS_WHY): each of its
  readings was a pass of its own, 21 s against main's 2 s at 80 KB; such a literal is a syntax error, never an
  everyday command. ESC-1163.

Round 4, fixes (the coordinator's final breaker; its patch, applied to both guard copies; additive or narrowing this
story's own readings):
- The long-line refusal of a rejected array literal no longer looks at the bare continuation readings and their cuts
  (they hold no quote that could hide a line, and their split `$ (` and heredoc text read as commands turned real
  arrays and prose into rejected literals); the command as written and every other reading still count. ESC-1164.
- The head reading takes a leading redirection's target as glued only when a word follows the operator (`>> log rm
  …`), strips a reserved word or function head glued to a subshell (`then(rm …)`, `time(…)`, `f()(…)`), and reads a
  quoted case pattern holding a blank (`"a b")`). ESC-1165.
- Speed follow-up: harness_removal and join_continuations keep their answers for the texts they have already
  read (a cache; both are pure functions of their text). The documents check runs once per reading, and the readings
  repeat most of their texts, so HARN-046's long-line timing test passed its limit on a slower CI runner (about 20%
  over main on that input); with the cache it is within about 1 s of main. No rule changed.

Round 5, fixes (the coordinator's final breaker; its patch, applied to both guard copies; additive, never looser
than the head):
- The head reading skips more group, subshell and function head spellings: options of `time` glued to a subshell,
  spaced function heads, a function or coproc name glued to its subshell, a subshell after a pipe of both streams,
  a later case arm glued to its pattern, a case pattern with blanks before its close, and a brace body after an
  arithmetic for. Each branch fires only where the loop used to stop; a word before a lone close is skipped only
  when it holds no brackets, braces, bang or backquote (without that limit eval scripts were read twice). ESC-1166.
- The long-line refusal of a rejected array literal skips the blank-continuation reading and what is built from it
  alone, as round 4 skips the bare ones (a quoted message whose last line ends in a backslash ran into its delimiter
  line there); the command as written, the joined reading and the documents still count. ESC-1167.

Round 6, fixes (the coordinator's final breaker; its patch, applied to both guard copies; additive, never looser
than the head):
- Each head branch that drops a word because of the word after it (a spaced close, `f ()`, `f ( )`, `coproc NAME
  {`) records the words at that point, and harness_removal also judges each recorded list as the command, as
  before round 5: a quoted close or empty pair as a command's first argument no longer hides its arguments.
  ESC-1168.
- Function names take any word bash takes for one (FN_NAME), the spaced-close branch takes any word starting with
  a close, a glued remainder of a pipe of both streams is stripped, and a named descriptor's brace survives the
  subshell strip. ESC-1169.

Round 7, fixes (the coordinator's final breaker; its patch, applied to both guard copies; additive, never looser
than the head):
- harness_removal reads each segment that holds a `#` a second time, with each `#` that starts no comment (quoted,
  escaped, or not at a word's start) as a plain character (plain_hashes), and either reading's refusal counts:
  round 2's comment cut no longer cuts at a `#` that shlex has dequoted. ESC-1170.
- harness_removal keeps each word's protected-tree answer for the call, so the round 6 reading of the dropped words
  no longer checks every argument again for each of them. ESC-1171.

Known limitations (fail-closed, or no worse than main):
- A `case … in x)` pattern inside `$(…)` (HARN-041 round 21's G1): substitution_commands ends the inner text at the
  pattern's `)`.
- Words, names and programs the shell builds, and programs outside the runner list, as in HARN-041's limitations;
  the hook-side story in the backlog is their backstop.
- An unbalanced quote or a heredoc inside backquotes.
- An array literal rejected inside backquotes is read only by the backquoted command's own judgment.
- With extended globs on (off in the shell the hook's commands run in), `@(…)` in an array literal is a word to bash;
  the reading drops the line there anyway (stricter).
- Main's over-blocks HARN-046 unhid, listed above: their own story.
- From round 8 (main's own class or exotic, non-blocking): a separator or newline inside an unquoted command
  substitution or backquotes splits the command, so later arguments are judged by no rule (main's own class; the
  quoted forms are refused; to be a separate story); a comment inside backquotes behind a head (exotic, open on
  main); a coprocess named like a deletion command also reaches past a quoted hash (round 7's fail-closed class).
- From round 7 (fail-closed, exotic and open on main, or older than this story): a coprocess named like a deletion
  command is refused; a pipe of both streams glued to a command whose first argument is a quoted close, and
  `coproc` glued to a subshell with an empty-pair argument, are read as on main; a subshell's comment glued to its
  close and followed by a harness path is refused, as before this story.
- From round 6 (main's own class, or fail-closed): a command after a lone background separator is judged by no
  rule (main's own class, out of this story's scope, its own story); the case-arm branches can refuse an exotic
  unquoted substitution followed by a close and a deletion word (fail-closed).
- From round 5 (main's own class, or fail-closed): main's settings-file class reached inside a substitution (a
  settings read with its errors redirected inside `$(…)`); unended documents whose delimiter line is broken stay
  refused on long lines; a case arm inside `$(…)` (as from round 2).
- From round 4 (main's own class or out of scope): the head reading on quoted document prose written to a file;
  `$'…'` heredoc delimiters; an unbalanced `$'` in prose as a decoy for the substitution reading; a `#` inside
  `${…}` or `((…))` read as a comment; main's find-action class inside a substitution; the eval-behind-a-group reading
  costs about twice main's time on 64 nested groups (under budget). Looser than round 3's head only on `>> rm -rf
  .keelokit` (a redirection to a file named rm, which deletes nothing).
- From round 3 (out of scope, main's own class, or fail-closed): runners with options before the command (`env -i …`,
  `sudo -u …`, `nice -n …`) and a script piped to a shell, top level and in substitutions; `. <(…)`; the env rule
  inside a double-quoted substitution (main's class; HARN-032's rule reads the outer line); a CRLF document whose last
  delimiter line has no carriage return (refused, nothing runs); a recursion error on a few thousand nested `"$(`
  (fail-closed).
- Stricter: an unquoted document holding a backquoted harness deletion is refused even where bash fails on an
  unclosed `$(` earlier in the same body (without it, bash runs the backquote).
- From round 2 (out of scope or main's own class): `xargs` as a runner inside a substitution; a `case` arm inside
  `$(…)` or backquotes (HARN-041's G1); deliberately mangled heredoc delimiters (a continuation joining the delimiter
  line, a trailing blank, `<<$` with odd bodies) inside substitutions.
- Over-block (main's own class, surfaced): main refuses `find . … -delete` (the tree holds the harness); a group, an
  if body or a line after a document now reaches that rule too (`{ find . -name '*.pyc' -delete; }`).
- From round 1 (fail-closed, or as main): `--force-with-lease=…` inside a substitution is allowed, as at top level
  (policy); a substitution nested about 1,500 deep raises a recursion error and the hook blocks the call; a line of
  many `cat <<E; ` starts is slow on main and head alike; unbalanced `$(` shapes on a long line are refused
  (SUBSTITUTIONS_WHY) where main allowed them.

## Breaker rounds
- Round 1 · head 5e401a8bb327c00e41b5c6de5f1b1869e58bf36f · 6 fail-open of this story's readings (subscripts in and before the literal, a document in the literal, documents the lexer gave up on or with `$` delimiters, arithmetic and runners inside a substitution), 1 everyday over-block (a message line starting with its delimiter), 0 regressions, speed within budget: ESC-1149, ESC-1150, ESC-1151, ESC-1152 · fixed in the commit that records this round
  - About 4,300 attack inputs and 9,000 everyday inputs (test builtins, comments with quotes, substitutions and
    backquotes in ordinary commands, arrays, commit and PR heredocs), every head-allowed attack through bash 5 with
    a logging git stub; 39 long-line shapes timed against main.
  - Also sent as main's own class and fixed here: a group, subshell, reserved word or function head before a
    harness deletion.
  - Out of scope (Known limitations): an unbalanced quote or a rejected array inside backquotes; a recursion error on
    very deep nesting (fail-closed); a quadratic line of heredoc starts shared with main.
  - After the fix: the round's attack corpora all refused but the known backquote class and the allowed
    `--force-with-lease`; the everyday corpora (about 8,800 inputs) 0 over-blocks; speed equal to main.
- Round 2 · head 54158b96e2411af8bbb395a2ecec4cbbc2539ea9 · 8 fail-open of this story's readings (a literal after `"$(`, in arithmetic or `${…}`, or nested in another literal; a heredoc started in a closed substitution; a subshell in arithmetic's place; a glued `&` or redirection; a runner's double-quoted escapes; case arms and other heads before a harness deletion), 2 everyday over-blocks of round 1's reading (a spaced close at a group's end, a comment after a head), 0 regressions, speed within budget: ESC-1154, ESC-1155, ESC-1156, ESC-1157, ESC-1158 · fixed in the commit that records this round
  - About 35,000 inputs: 18,000 array, 6,000 heredoc, 3,800 substitution and 1,400 group shapes, every head-allowed
    one through bash 5 with a logging git stub; 17,600 everyday inputs; 33 long-line shapes against main.
  - The over-blocks: 203 of 214 in the everyday corpus were `( rm -rf .cache )` and the like.
  - After the fix: the round's corpora and round 1's refused but the out-of-scope classes above; the everyday
    corpora 0 over-blocks beyond main's `find .` class and messages whose `EOF)` line bash really ends at; a nested
    literal on a long line was quadratic in the first fix (66 s at 80 KB), bounded to one level (0.7 s).
- Round 3 · head 29c2ea171412dc7d98e70ac26c674b10e169dffb · 6 fail-open of this story's readings (an escaped operator or the pid in a literal, a comment after a document ended by its close, eval behind a head, more case and exec spellings, a bracket cut after a rejected literal), 1 everyday over-block (a message line ending in a backslash before its delimiter), 1 speed (a rejected literal with documents on a long line, 9.7 times main), 0 regressions: ESC-1159, ESC-1160, ESC-1161, ESC-1162, ESC-1163 · fixed in the commit that records this round
  - About 99,000 inputs: 66,000 array (12,000 structured, 54,000 random literals), 12,700 substitution, 11,700
    heredoc and 1,000 head shapes, every head-allowed one through bash 5 with a logging git stub; 15,100 everyday
    inputs; 70 long-line shapes against main.
  - The everyday over-block: `See docs\` as a message's last line, with a backquoted harness deletion in the prose.
    The re-run of the round's corpora found three more of the same family (a body line that only starts with the
    delimiter inside `"$(…)"`, the bare continuation reading, an inner command's own document), fixed the same way.
  - After the fix: the three rounds' corpora refused but the out-of-scope classes; the everyday corpora 0
    over-blocks beyond main's `find .` class and `EOF)` lines bash really ends at; the long-line shapes refused in
    about 1 s.
- Round 4 · head 6e8d10855477c4e3270d73dbb53cbab1f98d176a · 2 findings (the long-line array refusal fires on the bare continuation reading, whose split `$ (` and heredoc bodies read as commands turn any everyday array or prose `a=(x` in a command over 16 KB that holds a continuation into a rejected literal; the head pass reads a spaced leading redirection's target as the command, misses a reserved word or function head glued to a subshell, and misses a quoted case pattern holding a space) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro re-run with fresh loads of main a95f7f4, the head and the fix;
    bash deletes the directory in every fail-open repro. 0 regressions against main.
  - Speed: 85 serial shapes, head at most 35.6 s, fix 33.2 s, main 24.9 s (within budget).
  - The fix against the head: 0 differences on 33,165 everyday commands, 743 attacks, 288 long attack shapes and
    11,162 long, redirection or glued inputs; 549 guard tests OK on both.
  - ESC-1164 (an everyday over-block, 22 shapes at 20, 40 and 80 KB) and ESC-1165 (fail-open, open on main).
- Round 5 · head 303cb91c30aa6e1ce5ebe54ee913782f7640d0d1 · 2 findings (the head pass misses more group, subshell and function head spellings: `time -p(`, `f ()(`, `f ( ) {`, `function f(`, `coproc NAME(`, `|&(`, a later case arm glued to its pattern, a spaced case pattern `x | y )`, and a brace body after an arithmetic for; a quoted message over 16 KB whose last line ends in a backslash ran into its delimiter line in the blank-continuation reading, so prose that reads as a rejected array literal was refused unread) · fixed in the commit that records this round
  - The coordinator's final cold breaker on 303cb91's guard, every repro re-run with fresh loads of main, 652bb21
    and the fix; bash deletes the directory in every fail-open repro. 0 regressions (main and 6e8d108 behave the
    same). 652bb21's caches give the same verdict as 303cb91 on 39,960 inputs.
  - Speed: 115 serial shapes, main at most 18.3 s, head 26.5 s, 652bb21 24.7 s, fix 25.8 s (within budget).
  - The fix against the head: 0 differences on 80,497 everyday commands; on 28,897 attacks looser on 0 and
    stricter on 320 (all ESC-1166 spellings); 0 differences on 244 long attacks; 558 guard tests OK on both.
  - ESC-1166 (fail-open, open on main) and ESC-1167 (an everyday over-block, 24 of 576 message shapes).
- Round 6 · head 377a9a9fe29fd56fd5e8b46be376b2038c92609a · 2 findings (the round 5 head branches for a spaced close, `f ()` and `f ( )` drop the command word when its first argument is a quoted close or `()`, so its arguments are never read, which round 5's head did read; function names outside word characters, a later case arm's spaced close glued to its command, a subshell glued to a named descriptor redirection and a pipe of both streams glued to the command still hide a harness deletion) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro re-run with fresh loads of main a95f7f4, 652bb21, the head
    and the fix; bash deletes the directory in every repro. 1 regression against 652bb21 (ESC-1168), none
    against main; no everyday over-block.
  - Speed: worst case fix 27.4 s, head 26.9 s, main 14.5 s (within budget); 2,000 short commands main 18.6 s,
    fix 19.5 s; the slowest 80 KB shape fix 17.0 s against main 10.8 s.
  - The fix against the head: 0 looser and 0 stricter on 103,215 everyday commands; 0 looser on 59,869 attacks;
    0 regressions against main or 652bb21 on the diff, fuzz and grammar corpora; 569 guard tests OK on both.
  - ESC-1168 (a regression of this story's reading) and ESC-1169 (fail-open, open on main).
- Round 7 · head fe2c44fb82cc08009ae72a7c81a1bb80adc66d9b · 2 findings (a quoted, escaped or mid-word `#` before the target reads as a comment once shlex has removed the quotes, so a harness deletion inside a group, an if or loop body, a case arm or a subshell in a substitution is cut off; the round 6 reading of the words the head pass dropped checks every argument's protected tree again for each dropped word, about 40 times main's time on long lines with many of them) · fixed in the commit that records this round
  - The coordinator's final cold breaker, every repro re-run with fresh loads of main a95f7f4, 377a9a9, the head
    and the fix; bash deletes the directory in every repro of the first finding, which main, 377a9a9 and the head
    all let through (it dates from round 2's comment cut).
  - Speed: the two 8 KB shapes of many dropped words took 34.3 s and 44.6 s on the head (74.7 s for the first at
    16 KB, past the hook's limit) against 0.8 s with the fix and 0.7 s and 1.2 s on main; 2,000 short commands
    main 18.0 s, fix 19.0 s; the worst serial shape fix 29.4 s against main 15.3 s (a known shape, within budget).
  - The fix against the head: 0 looser on 137,694 everyday commands, stricter only on 4 shapes of a coprocess named
    like a deletion command; 0 looser on 78,651 attacks; 0 regressions against main on 101,647 diff, fuzz and
    regression inputs; 576 guard tests OK on both.
  - ESC-1170 (fail-open, open on main) and ESC-1171 (speed, a regression of this story's round 6).
- Round 8 · head d45d82ac9fd0740fdeba36053d933b2c5c1d1a60 · clean
  - The coordinator's final cold breaker; no blocking finding. 0 regressions against main and against fe2c44f on
    about 94,000 diff, fuzz and regression inputs and about 45,000 everyday commands; 582 guard tests OK.
  - Speed: worst case 30.9 s against main's 28.2 s; round 7's speed shapes take at most 1.5 times main.
