+++
id = "HARN-032"
epic = "HARN"
title = "The guard reads no config the environment names, and its hooks run what the project ships"
wave = 36
depends_on = ["HARN-003"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "template/.githooks/", ".githooks/", "tests/test_guard.py", "tests/test_copier.py", "tests/test_doctor.py", "tests/test_guard_corrections.py", "docs/design.md", ".github/workflows/ci.yml", "scripts/unit_shard.py", "tests/test_scripts.py", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-032-guard-reads-no-config-from-the-environment.md"]
dimensions = ["security", "integrity"]
invariants = ["INV-002"]
risky = true
+++
## Context
Found by the coordinator's final cold breaker on HARN-003, pre-existing on main. The guard's two callers (the Claude
hook's Bash check and the git pre-commit) trusted inputs that the session's environment or its command line can steer:

1. The pre-commit read `keelokit.allowTamper` through `git config`, which also reads config files that an environment
   variable names (the global and system files, a whole-file override) and the global file under another home. An
   agent could therefore allow its own skipped tests, or since HARN-003 its own QA-4 entry in the registry, without
   any of the command-line spellings the Claude hook already refuses.
2. The git hooks run `python3` (and `sh`) as the command's environment finds them: a command that changes the program
   search path or Python's module search path for a git command ran another program as the guard. Found in round 2,
   of the same class: Python put the guard's own directory first on its module path, so a module an agent wrote next
   to the guard ran in its place. Every hook now runs its Python isolated (`python3 -I`).
3. git's binary detection, which settings can steer (a size threshold, an attributes file, a `-diff` attribute), decided
   whether the pre-commit saw a file's added lines at all: with every file read as binary, QA-4's added-line check saw
   nothing.
4. LOW, HARN-003's own code: for an absolute path the Claude hook resolved symlinks before comparing "as typed" with
   "as written", so a symlink leading into a QA-4-listed file passed, while the same path typed relative did not.

Does NOT do: chase the hookless commits HARN-003 accepted (aliases, `git am`, `commit-tree`, a script the agent wrote
and runs by name); stop a person's own global config from steering git; change what a QA-4 entry allows.

Residuals (accepted; the guard is a speed bump, not a sandbox; the coordinator's call of 2026-11-30, consistent with
HARN-003). The defence is structural: the pre-commit honours allowTamper only from the commit's command line (`git -c`,
which reaches the hook as GIT_CONFIG_PARAMETERS), reads every staged diff as text, and every hook runs its Python
isolated. A person who kept `keelokit.allowTamper = true` in .git/config gets no exemption from it any more; the guard's
own messages always said `git -c`. The Claude hook's Bash check of the
environment around a hook-running git is a speed bump, kept where it is cheap and doesn't over-block:
- Further spellings of a setting in the Bash check (PATH, PYTHON*, GIT_CONFIG_* and the like reached through shell
  syntax: blocks, eval, arithmetic, quoting) are not chased; rounds 1 to 3 showed the class has no end. Round 13
  recorded one more: a setting made inside a command or process substitution (`$( … )`, `<( … )`, backticks) that
  starts partway through a segment.
- A git command whose name or subcommand is built by an expansion other than a default (`gi${E}t`).
- `eval` of a command substitution (`eval "$(…)"`): it runs a program's output, as a script by name does.
- A variable set by `read`, `getopts`, `mapfile`, `declare -n` or `printf -v`.
- A script the agent wrote and runs by name, a shell alias (`!…`) among them: one that rewrites or deletes itself, or
  builds its `-c` from pieces, before git runs leaves nothing the pre-commit can read afterwards (round 7).
  So does an alias removed while the commit runs, by another job of the same command line, after git expanded it
  and before the hook reads it (round 8): no read after the fact can see it.
- The alias read is defence in depth (the coordinator's stopping rule, 2026-11-30): any alias that bypasses it is a
  residual with the same backstop, a person's review of `.keelokit/`. Round 9 recorded four: a HOME or
  XDG_CONFIG_HOME of the agent's own for the git command, a shell alias in another repository or in a repository
  nested inside the project, and an alias that clears git's numbered config environment before it runs.
- An agent that sets GIT_CONFIG_PARAMETERS (the environment `git -c` gives the hooks) through a shell spelling the Bash
  check misses gets the person's yes: the same speed-bump residual as the other spellings, with the same backstop, a
  person's review of `.keelokit/` (CODEOWNERS, branch protection). An alias that sets config before its subcommand
  fails the yes closed instead (round 6).
- Hookless commits (HARN-003's residual), including `git --work-tree`, `GIT_WORK_TREE` or `core.worktree`, which make
  the relative hooks path resolve under another directory, and an alias or hooks path in a config file an environment
  variable names. Backstop: a person's review of `.keelokit/` before it reaches the trunk.

Closed in passing: HARN-003's residual "a `binary`/`-diff` attribute or a NUL byte hides a file's added lines from the
pre-commit" no longer holds, since the pre-commit reads every staged diff as text.

## User story
As the person who owns the project, I want the guard to read its permissions only from config I control and its
hooks to run the guard the project ships, so that an agent can't widen what it may commit by setting an environment
variable or a git setting.

## Acceptance criteria
```gherkin
Scenario: [S1] allowTamper comes only from the commit's command line
  Given a config file holding keelokit.allowTamper = true that an environment variable names (global, system, a
    whole-file override, or a home whose .gitconfig holds it)
  When a commit adds a skipped test, or changes .keelokit/guard-allow.toml
  Then the pre-commit blocks it, and so it does when the environment names another git dir
  And the Claude hook refuses a git command that runs the project's hooks with such a file set (a /dev/null one is
    fine), and any git config key spelled through the shell
  And `git -c keelokit.allowTamper=true commit` still allows it, and no config file does (the repository's own
    included: since breaker round 5, files an agent writes reach it unseen)

Scenario: [S2] The hooks run what the project ships
  When a git command that runs the project's hooks (commit, merge, am, rebase, cherry-pick, revert, pull, push) gets
    a program search path that is not the session's with directories appended, or Python's or the dynamic loader's
    search settings changed, by any of the spellings a shell reads as setting it for that command
  Then the Claude hook refuses it, in linear time
  And appending to the search path, changing it for another command of the line, or a commit message that mentions
    it, is fine

Scenario: [S3] No setting makes the pre-commit read a file as binary
  Given a size threshold, an attributes file or a `-diff` attribute that makes git read every file as binary, or a
    NUL byte in the file
  When a commit adds a skipped test to an unlisted file
  Then the pre-commit blocks it, and a listed file still passes

Scenario: [S4] A symlink leads into no QA-4 file, however the path is typed
  Given a symlink in the repository that leads into a QA-4-listed file
  When an edit adds the pattern through it, by its absolute path or its relative one
  Then the Claude hook blocks it
  And the listed file itself passes, by either path, also when the repository is reached through a linked directory
```
The guard still only blocks or lets a call through (INV-002).

## Testable units
| Unit | Test type | File |
|---|---|---|
| allowTamper read by scope, from the repository found from the root | unit + real git | tests/test_guard.py (EnvironmentConfigTest) |
| the Claude hook's environment and config-key checks, linear | unit | tests/test_guard.py (EnvironmentConfigTest) |
| the pre-commit's diff read as text; the hook's isolated Python | real git | tests/test_guard.py (EnvironmentConfigTest) |
| qa4_allowed's lexical path | unit | tests/test_guard.py (EnvironmentConfigTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-032` on the completing commit, its breaker rounds recorded below.

## Result (2026-11-30)
The person's yes is `git -c keelokit.allowTamper=true commit` only: the pre-commit reads keelokit.allowTamper outside
any repository and counts a value only when its origin is the command line; no config file counts, the repository's
own included, and an alias that can set config before its subcommand voids the yes (and is named). The pre-commit
reads every staged diff as text, every git hook runs its Python isolated (`python3 -I`), and Claude Code's settings
may not add what changes git's repository, config or programs, or the hooks' loader, in `env`. The Claude hook's Bash
check of a hook-running git's environment and the alias read are speed bumps (Residuals). Nine breaker rounds, six of
them past the cap by the coordinator's call; round 9 left only alias-read variants, residuals by the coordinator's
stopping rule, after its two fix-class findings were fixed. The unit suite now runs in four CI shards (a shard of
three hit the 10-minute timeout); round 10 covered that change after the first close and the merge of HARN-027, and
its one LOW is fixed; round 11, on the fix, is clean. The coordinator's final cold breaker found a MEDIUM (env
names in any case, for Windows) and two LOWs, fixed; round 12 on them found one more Bash-check spelling, fixed;
round 13, on that fix, is clean.

## Breaker rounds
- Round 1 · head 38185523d81af7a9187fdd14198a7a44042c3c26 · 6 findings (2 HIGH, 3 MEDIUM, 1 LOW): ESC-433 to ESC-437 · fixed in the commit that records this round
  - HIGH, in scope (a regression of this story): the Claude hook's first environment parser rescanned the rest of a
    line at each grouping word or keyword, so a padded line outlived the hook's timeout, which lets a call through
    (ESC-276's class). Rewritten to read each segment once. Probes: /tmp/breaker1-HARN-032/probes/p7c_timeout_bypass.sh,
    p7b_isolate.py. ESC-433.
  - HIGH, in scope: a git dir the environment names, of the agent's making, made its own config "local" to the
    pre-commit's allowTamper read while the project's hooks still ran. allowTamper is now read from the repository git
    finds from the project's root. Probe: p2_git_dir_shadow.sh. ESC-434.
  - MEDIUM, in scope (older): a config key the shell assembles got past the guard's literal check of the allowTamper
    key, on the command line and in git's config environment. Any config key spelled through the shell is refused.
    Probe: p1_config_count_obfuscated.sh. ESC-435.
  - MEDIUM, in scope: spellings a shell reads as setting a variable for a command (wrappers before env, a single `&`,
    a case branch, git-core's programs, env's split string, a process substitution, a for loop, a quoted `git`) got
    past the first parser. Probes: p3_env_spellings.sh, p3b_real_commits.sh. ESC-436.
  - MEDIUM and LOW, in scope: the first parser refused ordinary lines (a search path set for a test runner, then a
    commit; a path holding `/git/`; a commit message that mentions an assignment). A setting now counts for the git
    command it reaches, and only one that runs the project's hooks. Probes: p6_overblock.sh, p6b_old_vs_new.py. ESC-437.
  - Not findings: hookless commits (HARN-003's residual), aliases or a hooks path in a config file the environment
    names, indirection the shell resolves later. Held: every binary-detection route against the text read, the QA-4
    path spellings, INV-002 (no exit but 0 or 2).
- Round 2 · head a92dc8e569c844f4baeab97efa5b6a58d5edada9 · 5 findings (4 HIGH, 1 MEDIUM): ESC-438 to ESC-442 · fixed in the commit that records this round
  - HIGH, in scope (older): allowTamper set in git's config environment, in a word holding a blank, got past the
    literal check of the key (it reads words with blanks emptied). Any such variable naming the key is refused.
    Probe: /tmp/breaker2-HARN-032/probes/p1_params_blank.sh. ESC-438.
  - HIGH, in scope: lasting settings behind reserved words, a brace group, eval or builtin, a select loop, a function
    defined on the line, and a git command named through a default expansion got past the segment check. Probe:
    p2_path_spellings.sh. ESC-439.
  - HIGH, in scope: clearing the program search path, then "appending" to it, made the current directory its first
    entry. Clearing it counts as changing it, and an appended entry must be absolute. Probe: p7_unset_path.sh. ESC-440.
  - HIGH, in scope (older, item 2's class; the breaker stopped short of a report, reproduced here): a module written next to the guard shadowed the
    standard library in the pre-commit's Python. The pre-commit runs the guard with `python3 -I`. Probe:
    p8_planted_module.sh. ESC-441.
  - MEDIUM, in scope: a git subcommand mentioned in another command's quoted argument, or in a heredoc's body, read as
    a git run, and harmless Python flags were refused. Probes: p3_overblock.sh, p3b_heredoc.sh. ESC-442.
  - Held: INV-002 and linear time on padded lines up to about 190 KB, writes of the local config by any spelling the
    breaker tried, item 4, round 1's fixes.
- Round 3 · head 22046d52033aab6c005ca6ba454c01a21d37d20a · 7 findings (5 HIGH, 1 MEDIUM, 1 LOW): ESC-443 to ESC-448 · fixed in the commit that records this round
  - HIGH, in scope (a regression of round 2's fix): a git word or subcommand written in quotes read as another
    command's argument, so no setting on the line counted. The command is read from the words as the shell joins
    them; only a word holding a blank is an argument. Probe: /tmp/breaker3-HARN-032/probes/p9_quoted_git_word.sh. ESC-443.
  - HIGH, in scope (older than round 2): a setting beside only a redirection or an expansion that can be empty runs no
    command, so it lasts; it read as a prefix. Probe: p7_lasting_with_redirect.sh. ESC-444.
  - HIGH, in scope: an arithmetic assignment set the search path to a relative directory. Arithmetic naming a guarded
    variable counts as setting it. Probe: p8_arith_path.sh. ESC-444.
  - HIGH, in scope (older): an escaped quote outside quotes made the guard's quote reading start a quoted string there
    and empty the git command after it. A backslash outside quotes now escapes the next character. Probe:
    p1_escaped_quote_desync.sh. ESC-445.
  - HIGH, in scope: a whole NAME=value the shell builds (where env reads its arguments, after export or declare, after
    eval) set allowTamper in git's config environment or the search path. On a line that runs git's hooks such a word
    is refused, eval of a command substitution aside (residual). Also found while fixing it: env reads a quoted
    NAME=value as a setting, which the round-2 check emptied. Probe: p2_env_arg_expansion_allowtamper.sh. ESC-446.
  - MEDIUM, in scope (ESC-441's class): the other hooks still ran their scripts with the script's directory first on
    Python's path. Every python3 of the shipped hooks runs isolated. Probe: p6_planted_module_prepush.sh. ESC-447.
  - LOW: a heredoc fed to a shell was joined in quadratic time (blocked by the plugin's time bound, never let
    through). Joined once now. Probe: p4_heredoc_quadratic.py. ESC-448.
  - Cap of 3 reached with these fixes unverified by a fresh round: another round is the coordinator's call.
  - Past the cap: round 4 run by the coordinator's call (2026-11-30), scoped to the structural protections, the hook's
    time and crashes, over-blocking and regressions against main; further spellings in the Bash check and hookless
    commits are out of scope (Residuals).
- Round 4 · head 4007c72ce225b0f99e5490a222aca8e18890e4f7 · 4 findings in scope (2 HIGH, 1 MEDIUM, 1 LOW): ESC-449 to ESC-451 · fixed in the commit that records this round
  - HIGH, in scope (a structural protection; older): a file the agent writes inside the git dir that redirects it
    (`commondir`, honoured in a main git dir too; a linked worktree's `.git` file or its `commondir`) sent git to a
    config of the agent's, which it called local. allowTamper now comes from the command line, else from ROOT/.git/config
    read by its path, and only when .git is a real directory with no `commondir`; in a linked worktree only the command
    line allows (fails closed). Probes: /tmp/breaker4-HARN-032/probes/p1_commondir.sh, p2_worktree_gitfile.sh. ESC-449.
  - MEDIUM, in scope (over-blocking): Python's settings were refused though every hook runs `python3 -I`; an appended
    entry that is an expansion was refused; a hook subcommand's name later in a git command (`git log --grep commit`)
    read as one. PYTHON* is no longer refused, an appended entry may be an expansion, and only git's own subcommand
    counts. Probes: p7_python_env_moot.sh, p5_overblock_corpus.txt, p12_hooked_misread.txt. ESC-450.
  - LOW, in scope (a regression of round 3's heredoc read, blocked by the plugin's time bound, never let through):
    each heredoc start re-read the line before it. Read once per line. Probe: p3_perf.py. ESC-451.
  - Not in this story (older, the shell write check): two shell programs write `.git/config` past the guard's write
    check; noted for the coordinator. Out of scope (Residuals): QA-4 pattern evasions in code, a `.pth` file written
    into the system's site-packages by root.
  - Past the cap: round 5 run by the coordinator's call (2026-11-30), round 4's scope plus round 4's structural fix
    (other files under .git that redirect config or the common dir; a person's documented flow).
- Round 5 · head 6fdb97d84b5a01b21294fe883765de8d90381b6a · 5 findings (4 HIGH, 1 LOW): ESC-452 to ESC-453 · fixed in the commit that records this round, the LOW accepted
  - HIGH ×3, in scope (older: main counted any local config): a section renamed into [keelokit], a hard link to
    .git/config, and a whole .git swapped for an edited copy each put allowTamper into the repository's own config with
    no command naming it, past round 4's checks. Structural fix: no config file allows; only the commit's command line
    does (GIT_CONFIG_PARAMETERS, which `git -c` sets). Probes: /tmp/breaker5-HARN-032/probes/p1_rename_section.sh,
    p2_hardlink.sh, p3_swap_gitdir.sh. ESC-452.
  - HIGH, in scope (partly reproduced: the probe stands in for Claude Code applying the setting): an `env` in Claude
    Code's settings could set git's config environment for every command, the hooks included. git's numbered config
    environment no longer allows, and the settings check refuses GIT_*, LD_*, DYLD_* and BASH_ENV in `env`. Probe:
    p4_settings_env.sh. ESC-453.
  - LOW, accepted: the Claude hook is about 1.6 times slower than main on huge nested shell lines; past the plugin's
    45 s bound it blocks the call (never lets it through), as main does at a somewhat larger size. Probes: p7_perf.py,
    p7b_scaling.py.
  - Held: a person's `git -c keelokit.allowTamper=true commit` in a plain clone and a linked worktree; commondir and
    worktree redirects; `--text`; `python3 -I` on every hook; item 4; over-blocking against main on about 30 common lines.
  - Past the cap: round 6 run by the coordinator's call (2026-11-30), scoped to the command-line-only source as the
    pre-commit reads it, the settings `env` refusal, the person's documented flow, crashes or timeouts, over-blocking.
- Round 6 · head 56e572f66e913c18e68caa76109e9c56f44f5ea5 · 4 findings (2 HIGH, 2 LOW): ESC-454 to ESC-456 · fixed in the commit that records this round
  - HIGH, in scope: an alias in any config file (including one outside the repository) put `-c keelokit.allowTamper`
    or `-c include.path=<file>` before the subcommand, which git hands the hooks like the person's own `-c`; a value
    from an included file showed as the command line's too. The read now runs outside any repository and counts only
    values whose origin is the command line, and an alias that sets config before its subcommand fails the yes closed.
    Probes: /tmp/breaker6-HARN-032/probes/p2_alias_from_config_file.sh, p1_c_matrix.sh. ESC-454.
  - HIGH, in scope (a regression of round 5's settings check): an Edit or MultiEdit adding a key to the settings' `env`
    passed, since each new piece alone is no JSON. The settings are judged as the whole file the call leaves (a call
    whose result can't be read counts as a change), and text that is no strict JSON (a byte-order mark, comments) is
    read for its keys. Probe: p4_settings_env_by_edit.py. ESC-455.
  - LOW ×2, in scope: every GIT_* key in the settings' `env` was refused (GIT_PAGER, GIT_EDITOR, GIT_AUTHOR_*: main
    allowed them); now only what git reads to find its repository, config or programs. A value that is no boolean in
    a config file made the person's `-c` fail; config files are no longer read for it. Probes: p3_settings_env.py,
    p1_c_matrix.sh. ESC-456.
  - Held: the `-c` matrix (true/yes/on/1, the bare key, any case, `--config-env`, a later false), a person's flow in a
    plain clone, a subdirectory, `git -C`, `--amend`, a linked worktree and a fresh clone; INV-002; over-blocking on 27
    common git lines against main.
  - Past the cap: round 7 run by the coordinator's call (2026-11-30), round 6's scope plus aliases of every kind.
- Round 7 · head 3cc67e0a3d3e921b8804fc9485c6e6c33f809c12 · 2 findings (1 HIGH, 1 LOW): ESC-457, ESC-458 · fixed in the commit that records this round
  - HIGH, in scope: a shell alias in the global config ran git with the global config file turned off, so the alias
    scan, which ran with the hook's environment, no longer saw the alias that gave the hook its `-c`. Aliases are also
    read with no environment-named config file and from the account's own home. A shell alias that rewrites or
    deletes itself first is a script run by name (Residuals). Probe: /tmp/breaker7-HARN-032/probes/p3_selfhiding_global_alias.sh. ESC-457.
  - LOW, in scope: ordinary shell aliases failed the yes closed (`-C`, a directory, read as `-c` once lower-cased;
    `include` inside another word). Options are matched as written and an include only as a config key. Probe:
    p4_false_denial_aliases.sh. ESC-458.
  - Out of scope, recorded: shell spellings that build or clear GIT_CONFIG_PARAMETERS (Residuals). Held: the settings
    refusal and its whole-file judgement, INV-002, a visible alias, the person's documented flow.
  - Past the cap: round 8 run by the coordinator's call (2026-11-30), scoped to the three-way alias read, aliases
    hiding from it, the narrowed matching, the person's flow, crashes or timeouts.
- Round 8 · head e745f03e7b2146a416e101fe5824815eed98acb3 · 3 findings (1 HIGH, 1 MEDIUM, 1 LOW): ESC-459, ESC-460 · HIGH and LOW fixed in the commit that records this round, the MEDIUM a residual
  - HIGH, in scope: an alias read by the shell's rules, not git's, missed an option git runs (git drops a backslash
    before any character inside double quotes and joins quoted pieces). Aliases are split as git splits them, and
    a real commit through such an alias is the test. Probes: /tmp/breaker8-HARN-032/probes/p1_escaped_dash_alias.sh,
    p3_alias_matching_corpus.py. ESC-459.
  - MEDIUM, residual: another job of the same command line removed a visible alias after git expanded it and before
    the hook read it. No read after the fact can see it; recorded with the self-rewriting alias under Residuals.
    Probe: p2_race_unset_alias.sh.
  - LOW, as designed: an ordinary shell alias that passes -c voids the person's yes with no word why. The pre-commit
    now names the alias. Probe: p4_shell_alias_false_denial.sh. ESC-460.
  - Held: a visible `-c` alias, an includeIf alias through a linked path, relative includes from the command line
    (git refuses them), INV-002. Not finished by the breaker: worktree config, aliases in git's config environment,
    HOME and XDG tricks against the account-home read, alias chains; a linked worktree's flow (round 7 held it).
  - Past the cap: round 9 run by the coordinator's call (2026-11-30), the last: an alias-read variant is recorded as a
    residual; fixed are crashes or timeouts that let a call through, regressions in the person's flow, over-blocking,
    and anything that breaks the core design.
- Round 9 · head f44470749a5ed2e5414ddfbdf2707bf2c83c652f · 6 findings (2 MEDIUM fixed: ESC-461, ESC-462; 4 alias-read variants recorded as residuals) · fixed in the commit that records this round
  - MEDIUM, over-blocking (a regression of round 6's whole-file check): with a counted key already in the settings'
    env, every Edit of the file was refused. A call is refused only when it adds or changes what counts against the
    file as it is. Probe: /tmp/breaker9-HARN-032/probes/p5_settings_whole_file_overblock.sh. ESC-461.
  - MEDIUM, core design (older): a directory link to .claude, or a link to the settings file, gave the settings
    another name the check didn't read. The settings are also recognised by what a path reaches. Probes:
    p8_settings_via_dir_link.sh, p7_settings_via_link.sh. ESC-462.
  - Alias-read variants, residuals by the stopping rule: a HOME or XDG_CONFIG_HOME of the agent's own, a shell alias
    in another or a nested repository, an alias that clears git's numbered config environment. Probes:
    p3_home_xdg_alias.sh, p9_alias_from_other_repo.sh, p2_alias_in_config_env.sh.
  - Held: the person's flow (plain clone, linked worktree, a subdirectory, `git -C`, worktree config), aliases in
    git's config environment and chains, the account-home read, the command-line-only read, `--text`, `-I`, INV-002,
    34 ordinary git lines against main.
- Round 10 · head 86991c8b3fd32967ec4f3c7d981a06f2bc313350 · 1 finding (1 LOW): ESC-463 · fixed in the commit that records this round
  - Required by the ledger (RISKY_AFTER_CLOSE): the unit suite's split into four CI shards (a shard of three hit the job's
    10-minute timeout once HARN-027 and this story's tests grew; re-measured, never a raised timeout) touched the CI
    workflow after the first close. Scoped to that change and the merge of HARN-027.
  - LOW: the balance test checked only a three-shard split, not the four CI runs. It reads the count from the workflow.
    Probe: /tmp/breaker10-HARN-032/probes/p2_four_shard_balance_unguarded.py. ESC-463.
  - Held: every test file in exactly one of four shards, none empty; the workflow runs every shard it asks for; nothing
    else drives behaviour from three shards; the merge was git's own (same tree as `git merge-tree`) and touched none of
    this story's files; HARN-027's ledger.py runs under the hooks' `python3 -I` (probe p1_hooks_isolated.sh).
- Round 11 · head a6d25904376901f9f4f1b97635fa111164f5301e · clean
  - Narrow, required by the ledger (a post-close change is covered only by a clean round): round 10's fix and the
    four-shard split. The balance test reads CI's shard count and fails when a re-measured table unbalances that
    split (probe /tmp/breaker11-HARN-032/probes/perturb.sh); every test file runs in exactly one of four shards; the
    workflow runs every shard it asks for; the 10-minute timeout is unchanged. Not a finding: the coverage test loops
    over fixed shard counts, harmless since every count puts each file in exactly one shard.
- Round 12 · head 1c24f90d4cd21312367aee97bbae805c5287638e · 1 finding (1 MEDIUM): ESC-467 · fixed in the commit that records this round
  - Narrow, after the coordinator's final cold breaker (its MEDIUM, Windows env names in any case, and two LOWs,
    ESC-464 to ESC-466, fixed at this head): those changes and regressions.
  - MEDIUM (older than these changes): a standalone `!`, `{` or `(` before export, eval or declare hid a setting the
    shell builds from the Bash check (the opener strip emptied the word and stopped the leading-word skip). An emptied
    word leads too. Probe: /tmp/breaker12-HARN-032/probes/hook_bang.sh. ESC-467.
  - Held: settings env names in any case (Unicode folding refuses more, never less), the options that set no config
    (checked against git 2.43's alias expansion; git takes no abbreviation of them), the index skip (identical results
    on 20,000 random token runs, linear time).
- Round 13 · head 933feb39cbec3cebcfa6d9c532bdef7437291b75 · clean
  - Narrow: round 12's fix. Refused: the five forms, several openers, openers mixed with `then`/`time`/`command`/
    `builtin`, every declarer and env runner behind them. Not over-blocked: `! grep …`, `( cd sub && make )`,
    `{ …; } > f`, `eval "$(ssh-agent -s)"` alone and inside openers, literal exports for other commands. INV-002 and
    linear time up to 80,000 leading words. Probes: /tmp/breaker13-HARN-032/probe/probe.py, p2.py.
  - Out of scope (a Bash-check spelling, older than this round's head too; Residuals): a setting inside a command or
    process substitution that starts partway through a segment.
