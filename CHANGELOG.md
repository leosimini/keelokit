# Changelog

## Unreleased

- **The guard reads git config that runs programs, and where a hook-running git starts (HARN-052).** A `git config`
  write of a key git runs as a program (core.fsmonitor, core.pager, core.editor, diff, merge and filter drivers,
  credential helpers, gpg and the like), in any scope, is judged as the command it names: refused when the guard
  refuses that command, or when it holds a substitution, a variable or a glob; everyday values (`vim`, `code --wait`,
  `less -R`, `delta`, `store`) pass. A config file named by GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, GIT_CONFIG, HOME or
  XDG_CONFIG_HOME is refused on any git unless it is /dev/null or a file outside the project the line doesn't write.
  `git config`'s options that take a value (`--file`, `--blob`, `--type` …) no longer hide the key after them. A git
  that runs the hooks or writes history may not start inside `.git` (an option, a `cd`, or the session's directory).
- **The guard lets everyday commands through (HARN-051).** Main refused 617 of 3,753 everyday agent commands; 78 are
  left. A find cleanup passes when a `-name` filter before its actions can't match .keelokit, bin or a guard or hook
  file, or when it only runs readers (`find . -name __pycache__ -type d -exec rm -rf {} +`, `find . -name '*.py' -exec
  grep -l x {} +`). A redirection writes only its target: `git rm old.txt 2>/dev/null`, `git checkout … 2>/dev/null`
  and `cat .claude/settings.json 2>/dev/null` pass (HARN-034's intended over-block, lifted). A shell's or an
  interpreter's `-c` script alone on its line is no git config (`sh -c 'echo $A'`, `bash -euo pipefail -c 'echo
  $HOME'`); one that gets data from its line, its runner or a startup file is read as main reads it. Reading
  `$GIT_DIR` on a line that runs no hook-running git moves nothing, and `cd x && pip install -e .`, `git switch -c x
  >/dev/null` and `cp .env.example .env 2>/dev/null` pass. Every shape that removes the
  harness, writes the settings, sets a git config key through the shell or moves git's directory is still refused,
  and `find -delete` (no starting point), open on main, is now refused.
- **CI judges every commit a pull request brings (HARN-050).** A new `Commit judge` job runs the trunk's own guard
  (`guard.py git-ci <base> <head>`) over each commit of the pull request, each merge against every parent and the
  whole change as it lands, with the pre-commit's rules (SEC-1, SEC-2, QA-4, DB-1), so a commit made where no hook ran
  (a clone without `core.hooksPath`, GitHub's web editor, a conflict resolved on GitHub) can't land what the hook
  refuses. The judge reads stored objects only and runs with git from `/usr/bin` and none of the job's environment.
  A push to main is judged after the fact (a red run on main), and an octopus merge in a pull request fails.
  The shared rules got stricter: `.env` files and protected files in any case, a test-skip call with blanks around
  its dot, a test file that is a symlink to prose, and a migration added where main already has another. CI can't see
  the person's `keelokit.allowTamper` yes: a commit that needed it fails the job, and the person merges past it.
- **The guard's git rules read past every redirection bash accepts (HARN-049).** A clobber `>|`, `&>` or `&>>` among a
  git command's arguments, any redirection between `git` and its subcommand (`2>&1` included), a closed descriptor's
  word (`>&-word`), a redirection glued to a word, a quoted target with a blank, a target `--`, a heredoc between a git
  option and its value, a heredoc whose word or body bash reads otherwise, or a `#` inside an array subscript (compound
  assignments included) or a `[[ =~ ]]` regex group hid a force push, a hooks bypass, an env setting, a harness
  deletion, a settings checkout or an alias from the rules. The guard now reads them as bash does; everyday redirections
  (`>|log`, `2>&1 | tee`, `&>/dev/null`, `exec 3>&1`) and commit or PR heredocs still pass, and long lines of many git
  commands are read in linear time.
- **The guard splits a command where bash does (HARN-048).** A command after a lone background `&` (`true & …`,
  glued or after a group) was read by no rule that reads command by command, and a `;`, pipe or newline inside an
  unquoted `$(…)`, backquotes or arithmetic cut the outer command, so its later arguments (a deletion target, a force
  flag) were judged as no command's. The guard now also reads the command split where bash splits it. Background
  jobs, redirections such as `2>&1` and `&>`, `|&`, substitutions such as `$(date; whoami)` and commit or PR heredocs
  pass as before.
- **The guard sees every line bash runs (HARN-047).** An array assignment bash rejects (`a=(x ( 'y`) drops the rest
  of its line for bash, which then runs the next lines; the guard read the dropped quote as open and missed every later
  line. It now also reads the command with that line dropped. A quote in a plain document (`cat <<E`) no longer hides
  a later deletion of .keelokit from the harness rule, and a harness deletion, force push, hooks bypass or settings
  write inside `$(…)`, backquotes or a process substitution is refused, in double quotes and nested too. Real arrays,
  substitutions such as `"$(git rev-parse HEAD)"` and `$(git push --dry-run)`, and commit or PR heredocs pass as
  before.

- **The guard reads a command with its comments cut (HARN-046).** A quote inside a shell comment (`# it's`) no
  longer hides the lines after it from the guard: each command is also read with its comments cut as bash cuts them,
  in a script a heredoc feeds a shell, `source`, `eval` or `.` too, and a group or subshell whose heredoc is
  redirected after it (`{ . /dev/stdin; } <<B`) has the body read as its inner command's script. Commit messages and
  documents with `#`, quotes and headings pass as before.

- **The guard lets the test builtin through again (HARN-046).** Since HARN-041 a line such as `[ "$a" = b ]`,
  `if [ "$1" = "--help" ]` or `[[ $a == b ]]` was refused as a git the shell might build, even with no git on it.
  It passes now; a test before a git pointed at another git directory or work tree is still refused.

- **The guard refuses git pointed at another git directory, work tree or index (HARN-041).** A git command that runs
  the project's hooks or writes history (commit, merge, rebase, cherry-pick, revert, am, pull, push, an alias, any
  subcommand off a read-only list) is refused with `--git-dir`, `--work-tree`, `--bare` or `-c core.worktree` before
  its subcommand, or on a line that sets GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR, GIT_INDEX_FILE, GIT_OBJECT_DIRECTORY
  or GIT_ALTERNATE_OBJECT_DIRECTORIES (its hooks would run from elsewhere). Read-only git with those options,
  `git -C <dir>`, and `--git-dir .git --work-tree .` pass as before. A commit message that names one of those
  variables, given with `-m` on such a line, goes in a file (`-F file`) or a quoted heredoc instead.

## 0.18.0 — 2026-12-06

- **Keelokit's own CI runs its unit tests in fourteen shards (HARN-042).** The planning stories' tests took nine
  shards past six minutes each. `tests/test_doctor_prd.py`, `tests/test_doctor_quality.py` and `tests/test_guard.py`
  are split along their tests, so each file fits in a shard.

- **An open story needs every section a builder needs (PLAN-003).** The doctor now checks each open story (not done,
  not an upkeep story) for its five sections by a `#` or `##` heading, in English or Spanish (case and accents
  ignored): Context, User story, Acceptance criteria, Testable units, Definition of done, and a line in the Context
  starting with `Does NOT do` or `No hace`, followed by a colon or the end of the line (STORY-1). HTML comments and
  fenced code count for nothing. One error per story names everything it lacks; with the done state unknown (a shallow
  clone) it is a warning. A story with more than 12 scenarios or more than 10 touches gets a warning to split it. Done
  stories are not judged.

- **The dashboard shows what serves each PRD line, journey and metric (PLAN-006).** The backlog stage has a table of
  every `SC`, `JRN` and `MET` id with its bucket and priority and the stories that serve it, with their state; an In
  line, a journey or a metric no story serves reads "No story serves it". The product stage counts In, Later and Out
  lines. The page reads the PRD with the project's own doctor, so both agree on what nothing serves.
- **Every line of the PRD has an id, and the doctor checks the backlog covers it (PLAN-001).** The PRD template numbers
  its metrics (`MET-nnn`), key journeys (`JRN-nnn`) and scope lines (`SC-nnn`, under In, Later or Out, each In line
  with must, should or could), and every open story lists the ids it delivers in `serves`. New rule PRD-1: the doctor
  fails on an In line or journey no story serves (a warning while a done story has no `serves`: it may be that
  story's work), an open story serving a Later, Out or unknown-label line, and an id the PRD names but doesn't
  define. How the PRD is written (a malformed id, a line without an id, a missing priority or metric column) is a
  warning that says what to write. A line in a release plan (a top-level `## Milestones`, `## Roadmap`, `## Hoja de
  ruta`… outside Scope) loses to the same id written under a bucket label or heading, or inside a Scope section; an
  id only cited in another section (Dependencies, Acceptance criteria) leaves the plan's bucket standing. A plan
  heading inside Scope is Scope's, and neither a document title that names scope nor a scope log (`## Scope changes`)
  is a Scope section.
  `plan-backlog` orders waves must, should, could; `plan-intake` sends wishes to Later.
- **Quality targets are asked, written with ids and proven; a finished journey is walked by a test (PLAN-002).** The
  intake asks how many people use the product now and in 12 months, how many at once, how fast its main action answers,
  how long it may be down, how much data may be lost and how soon it is back, how long data is kept, the accessibility
  level and who is told when it breaks. Each answer becomes a quality target in `docs/context/constraints.md`:
  `- [NFR-001] [MUST] … 800 ms … — check: test (S1)`, with `check: test`, `monitor` or `review`. A story lists the
  targets it can break in `nfrs` (with the `nfr` dimension). New rule QUAL-1: the doctor fails on a malformed or
  duplicated target, `nfrs` naming an unknown one, and a done story whose `check: test` target no active test title
  cites; a tested target no story lists is a warning. New rule JRN-1: once every story that serves a journey is done,
  an active test title cites its `JRN-nnn`. `build-story`, the verifier, `plan-backlog` and the bug bash's `nfr` lens
  use the targets.
- **A new feature amends the PRD under its ids, and the person approves it before any story (PLAN-005).** On a
  project with a PRD, `/keelokit` sends a new feature to `plan-intake`'s feature mode: it reads the context, asks only
  what is new (users, rules, invariants, quality targets, gaps) and adds ids after the highest, never renumbering one.
  The PRD gets new `SC`, `JRN` and `MET` lines the same way, and a `## Changes` table (date, change, why, approved
  by): a line that moves between In, Later and Out keeps its id and gets a row with the reason. `plan-backlog` plans
  the approved lines with `origin = "feature:<date>"`. A done story whose line moved to Out is never edited:
  `plan-backlog` proposes a new story that removes the capability (it serves an In line the amendment adds for the
  removal), or moving the line back.
- **An agent that didn't write the plan audits it before each approval (PLAN-004).** A new read-only `backlog-auditor`
  agent reads the backlog cold before gate 5. It runs the doctor first, then checks what the doctor can't see: a story
  that cites an In line its scenarios don't deliver, a story that needs a table, endpoint or screen a later wave
  creates, touches that miss a path, dimensions the touches, scenarios or context imply, a declared dimension with not
  one uncomfortable case, and a wave order that puts a could before a must or leaves unknowns late. It judges only the
  lenses the project's profile gets. A story that introduces anything build-story adds a trait for, such as the first
  table, screen or API app, declares those lenses. It sizes stories as the doctor's STORY-1 does: 12 scenarios, 10
  touches. A backlog error is any doctor error that names a story or a `backlog/` path. It answers `READY`,
  `READY WITH FIXES` or `NOT READY`, with each finding's story id and fix, and a `READ: complete` or `READ: partial`
  line. With no `docs/prd.md` it skips the checks that need the PRD and says "no PRD: coverage not judged". Before it
  reads the ledger, it completes the history and fetches every pushed branch. With no `origin`, it reads the local
  branches and says so. If the fetch fails, or `ledger.py history` then doesn't say the history is complete, the
  output says `READ: partial`, and automatic mode stops on any `READ: partial` line. On a partial read the verdict is
  never `READY`, and each doctor warning that a story's done state is unknown is a finding the person accepts by name.
  The partial read is itself a finding, with its reason, and every backlog gate shows the `READ:` line with the
  verdict. It judges every story file on disk, drafts included, except those the ledger lists past `ready`. A finding
  on the content of one of those, or of one still `unknown`, is a note for the person, and `plan-backlog` never edits
  that story. A started story is never dropped, even when its line moves to Later or Out. A doctor error on it is
  never a note: it makes the verdict `NOT READY`, and `plan-backlog` shows the ways out: the line back through feature
  mode, or stopping or re-scoping the story. A line no story delivers still counts toward the verdict when only a
  started story cites it. A started story's file on disk must be unchanged since the round's base: the commit from
  `git rev-parse HEAD` when the round starts, after `plan-backlog` fast-forwards the trunk with `git pull --ff-only`.
  A change or a deletion makes the verdict `NOT READY`. A missing file the base never had means the checkout is behind
  origin, never a deletion. The auditor never compares with the story's branch. The `context-auditor` is no longer
  optional: every intake ends with it. It now checks the PRD's ids too: each In line traces to the context, each
  metric's way of measuring can count it, the journeys cover every user with an In line, and each quality target's
  check can see it fail. It reads as the planner as well, a reader it skips while there is no PRD yet. `READY` means
  no findings and no question a reader can't answer, and an open blocking gap is never `READY`. Both auditors leave
  the shape to the doctor. `plan-intake` and `plan-backlog` fix what their auditor finds and run it once more, never a
  third time. The count is per round: a round starts at the draft, at a change the person asks for and at a resume.
  After a requested change, the auditor runs again and the person is asked again. `project-new` and `project-adopt`
  show the latest verdict at the gate. On `NOT READY` or open findings the person accepts each finding by name,
  recorded with the approval, never with a bare yes. Automatic mode acts on the latest verdict. It approves the
  context only with no blocking gap open and on `READY` or `READY WITH GAPS`, and the backlog only on `READY` with no
  blocking gap open. On any other verdict it stops for the person. `project-new`, `project-adopt` and `plan-backlog`
  record that stop in `state.toml`, on every automatic run, and a `READ: partial` line is a stop too. The stop stays
  open until the person approves, which writes the gate's date and removes it. On a resume automatic mode runs the
  auditor again first. After a recorded stop, a resume is a new round too: the auditor runs again, so the person
  approves on the fresh verdict. While the stop is open, automatic mode waits for the person. Feature mode audits a
  PRD not yet approved before asking the person to approve it. It takes no bare yes on `NOT READY`, for that PRD or
  for an amendment. The amendment and its stories are committed only once the backlog order is approved, after a stop
  in the same step as the approval.
- **The guard reads the words bash builds by expansion (HARN-040).** ANSI-C quoting (`$'…'`) is judged decoded, and a
  parameter expansion with a default, an alternative or a pattern replacement is judged with its word and without it,
  so a refused command spelled through an expansion is refused. A heredoc or a here-string fed to a shell is judged as
  the script it is, and a command substitution in a heredoc whose delimiter is unquoted is judged as the command bash
  runs, in a commit message too (quote the delimiter, `<<'EOF'`, for a message that only mentions one). Ordinary
  `$'…'`, `${VAR:-default}` and quoted heredocs pass as before; nesting more than 64 deep is refused.

- **The guard reads a line continuation as bash does (HARN-039).** A backslash at the end of a line joins the two
  lines into one word, as bash runs it, so a word split over lines is judged whole; continuations in single quotes,
  comments and quoted heredocs stay as bash keeps them. Long commands split over lines pass as before; a command of
  more than 500 continuations is refused (join the lines, or write the script to a file and run it).

- **The guard sees Claude Code's settings replaced, not only edited (HARN-034).** A shell command may no longer remove,
  move, link or copy over the `.claude` directory as a whole, or restore it or its settings from another commit
  (`git checkout <commit> -- …`, `git restore --source …`). A copy, move, link or install that mentions `.claude` in
  any word is refused (copy it elsewhere in your own terminal), and so is a `git clean` that can remove ignored files
  (`-x`, `-X`) or runs outside the project's root; reading the settings and restoring other files are fine. Settings files count in any letter case, and so do the user's, `$CLAUDE_CONFIG_DIR`'s and the managed
  ones when a command names them. A Write or Edit may not drop the keelokit plugin's entry or its marketplace, and
  settings must stay strict JSON (Claude Code drops a file it can't read, the plugin's entry with it). The search-path
  check reads `Path` (and zsh's `path`) as PATH.

- **A pull request can't switch off the doctor checks that judge it (HARN-029).** In a pull request CI's base doctor
  now reads its own switches from the trunk commit: `.keelokit/ux.toml` (the UX gate, whole), the rules and their
  enforcers, exceptions, the traits a rule needs, critical areas, `ci_only` jobs and `[ledger] snapshot`; where the
  pull request's file also counts, the stricter side wins, and whether `ux_gate.py` or `ledger.py` exists is asked next
  to the doctor, not in the pull request. A trunk copy it can't read counts at its strictest. So an exception, a
  `ci_only` job or a remapped enforcer counts in pull requests once it is on main: land it in its own pull request
  first. Deleting a file never switches a check off in a pull request (a file the trunk has counts as there), a story
  done on the trunk is judged by TRACE-1/INV-1 with the trunk's copy of its file (a pull request may add scenarios,
  never drop one), and the escape log and debt ledger keep every row the trunk has. Local runs, `pnpm verify` in a
  pull-request job, and the trunk's own check read the tree as before.
- **The git pre-commit judges exactly what git commits, and clean merges are judged too (HARN-036).** The guard now
  reads the tree git will write from the index (its cached tree included), NUL-separated and by object id, so no file
  name (quoted, holding a line separator or tab, not UTF-8, or spelled like an index stage such as `0:x`) and no
  sparse checkout keeps a file from SEC-1, SEC-2, DB-1 or QA-4. An index whose entries disagree with the tree git
  would commit is refused: run `git reset` (your files stay) and stage again. New hook: `.githooks/pre-merge-commit`
  runs the same checks on a merge `git merge` commits by itself (before, such merges were never checked), and the
  doctor now expects it wherever it expects the pre-commit (`/keelokit:harness-upgrade` brings it; an adopted repo
  with its own hooks calls `guard.py git-pre-merge-commit` from its pre-merge-commit hook). A clean merge of
  `origin/main`'s tip still counts main's landed files as main's; any other merge that brings them is refused there
  and left in progress, and the `git commit` the message suggests judges it knowing what it merges.
  While git would honour a replace ref or a grafts file, the pre-commit refuses (remove them, or commit with
  `GIT_NO_REPLACE_OBJECTS=1`); a HEAD, an `origin/main` or any object it reads that can't be read whole stops the
  commit instead of reading as empty. So does a `GIT_*` variable other than those git gives its hooks and the few
  read alike (such as `GIT_OBJECT_DIRECTORY`, `GIT_NAMESPACE` or `GIT_TRACE`), and `core.useReplaceRefs` set
  anywhere: unset it and commit again.
- **Changing risky.toml never turns landed history red, nor clears it (HARN-025).** `ledger.py check`, `RISKY_OPEN`,
  the summary and the release gate judged every commit by the current `.keelokit/risky.toml`, so adding a path turned
  commits that had already landed into errors with no remedy (`RISKY_NO_STORY` on old `No-story:` commits,
  `RISKY_AFTER_CLOSE`, `BREAKER_MISSING` for a story closed while it was not risky), and removing one stopped judging
  earlier work. Each commit is now judged by every risky.toml version in its ancestry, so a tightening reaches only
  later work; a narrowing frees its paths only once a decider's Decision follows a round on it. A pull request's
  commits stay judged by the base's rules too. Also in `check`'s closed-story codes: a `[ledger] since` that exempts a
  state.toml change or names a side-branch commit exempts nothing more than the trunk held, a "revert" made where its
  target never was reverts nothing, a clean sync merge no longer makes a story risky, and `--release` no longer lists
  a story whose close the version reverts.
- **A lint rule counts only on files of a language it runs on (HARN-033).** A markdown, JSON or CSS file (a non-JS
  `language` in the ESLint config) no longer counts as coverage for a JS rule, so a rule off for all your code is not
  read as enforced because a files-less block also reaches your README or package.json. A rule that declares its
  languages (`json/*`, `css/*`) counts where it says; an undeclared rule of a language plugin (`markdown/*`, jsonc, yml)
  still counts everywhere, as before. A core rule counts as on only for scripts (.js, .ts, .jsx, .vue, .svelte, …),
  not for JSON or YAML a parser lints as JavaScript (eslint-plugin-jsonc's and -yml's presets).
- **A `lint:` enforcer is read from ESLint's own resolved config, not the config's text (HARN-002).** The doctor asks
  the project's installed ESLint (one `node` process, at most 60 s) for the config of every file it would lint: a rule
  a spread preset enables now counts, a rule set only for some files (`files: [...]`) is its scope, and a rule turned
  off for some files (by the config, by a `/* eslint rule: off */` comment, or by a nested config that never sets it)
  is a warning that names those files. A rule on for no file is an error, and so is a config the doctor can't
  resolve: without node or `node_modules/eslint`, or when the config throws, it says so instead of guessing, so run
  it after installing the dependencies. A rule a config block turns on that is on for no file in the repository yet is a warning listing the block's patterns.
  Reading the config runs it, so the base's judge in CI, the plugin's session-start hook and `--brief` don't: they
  warn that the lint enforcers went unchecked, and the project's own doctor (on main, in `scripts/verify.sh`) checks them.
  A file git lists but that is gone from disk is skipped, so it no longer makes every rule "couldn't resolve". A Yarn
  Plug'n'Play project is told PnP isn't supported: set `nodeLinker: node-modules` in `.yarnrc.yml` and reinstall.
  ESLint 8.23 to 8.56 with a flat config (`eslint.config.js`) is told it isn't supported: upgrade ESLint to 8.57 or
  later, since those versions can't be asked for the flat config their command line uses.
  ESLint before 8.57 with an `.eslintrc` reads it as 8.57 does: the same files, cascade holes and comment holes.
  ESLint 8.0 to 8.49 with an `.eslintrc`, when a file mentions eslint, is told those versions can't say which
  configuration comments they apply: upgrade ESLint to 8.57 or later.
- **Merging main into a branch is no longer refused for main's own content (HARN-035).** The git pre-commit judged
  a merge's commit against the branch alone, so a QA-4 pattern, a secret-shaped fixture or a registry change that main
  had already landed read as the branch's own and blocked every branch that merged main. While a merge is in
  progress, a file whose whole content is identical to a merged parent's already on `origin/main` (reached from it
  through objects that hash to their names) and to `origin/main`'s current copy is now main's; every other file is judged as before, and without
  `origin/main` nothing changes. A file main brings with such strings that both sides changed, or that you edit in
  the merge, is still refused: take main's version in the merge and re-apply your change in a plain commit after it.
  Merging an older commit of main whose files main has changed since is judged as before: merge the latest main.
  A file whose name is not plain printable ASCII is always judged as before during a merge.
- **The guard reads no config the environment names, and its hooks run what the project ships (HARN-032).** The
  person's yes is `git -c keelokit.allowTamper=true commit` only: a `keelokit.allowTamper` set in any git config file
  (local `.git/config`, global, system, included) no longer counts, so anyone who kept it in `.git/config` must pass
  `-c` on the commit, as the guard's messages always said. While a git alias can set config before git reads its
  subcommand (an alias that starts with one of git's own options, such as `-c` or `--config-env`, or a shell alias
  that mentions them), even `-c` gives no yes: remove that alias. An alias like `lg = log -c` doesn't count. This read needs git 2.18 or newer (`git config --show-origin --type=bool`); with an older
  git the pre-commit honours no allowTamper (it fails closed). Claude Code settings may no longer set, in `env`, what git reads to
  find its repository, config or programs (`GIT_DIR`, `GIT_CONFIG*`, `GIT_EXEC_PATH` …), `LD_*`, `DYLD_*` or `BASH_ENV`;
  `GIT_PAGER`, `GIT_EDITOR` and the like stay fine.
  The pre-commit reads every staged file's diff as text, so no setting, attribute or NUL byte that makes git call a
  file binary hides its added lines from QA-4's check. Every git hook runs its Python with `python3 -I`, so no module
  written next to its script, and no `PYTHON*` variable, changes what it runs. Claude's hook refuses a git command
  that runs the project's hooks (commit, merge, push …) with such a config file set (a `/dev/null` one is fine), with
  another place to find the hooks' programs (`PATH` other than appended to, `LD_*`),
  or with a config key the shell spells (`${K}…`, `$(…)`). `PATH=$PATH:dir` and settings for other commands of the
  line stay fine; a line that prepends to `PATH` and commits (`export PATH=dir:$PATH; git commit`) is refused by
  design, so set it in its own call. That check is a speed bump: shell spellings it misses are accepted residuals.
  A symlink inside the repository leading into a QA-4-listed file no longer passes when the path is given absolute.
- **Risky work under a story that never closes is still judged (HARN-027).** A `Part-of:` commit of an open story
  that changes a risky path reached the trunk with no breaker round, since the breaker codes judged a story only when
  it closed. `ledger.py check` now warns `RISKY_OPEN` (on the trunk and in a pull request) for each open story whose
  risky commits no clean round reaches, with its oldest such commit and how many; the summary, `show <ID>`, `--json`
  and so `/keelokit` show it. Risk comes from what the commits change, so a story file saying `risky = false` hides
  nothing. `ledger.py --release vX.Y.Z` (and `--release vX.Y.Z --tip`, before the tag exists) refuses a version
  that ships risky work no valid breaker round covers, of an open story or a closed one (a last round left with
  findings, a missing or stale round, work after the close, work naming no story), with one error line each and
  what to do in docs/releasing.md.
- Fixed (HARN-027): the release gate passed a risky commit that names a closed story and an open one when the
  closed story's round or Decision covered it, while `check` warned `RISKY_OPEN`. Such a commit is the open
  story's work, so the gate now refuses it as `RISKY_OPEN` until the open story's own round reaches it. A commit
  risky only by rules the closed story widened later is no open story's work, as `check` reads it, so the gate does
  not refuse it as `RISKY_OPEN`: only the closed stories whose closing rules make it risky judge it, so an open
  story's round no longer clears it, and the gate refuses it as `BREAKER_STALE` of that closed story, as `check` does.
  The gate now clears a commit only when every story judging it covers it: a closed story whose round misses the
  commit, or that closed with no round, no longer passes on another named story's round, and the gate refuses it as
  `BREAKER_STALE` or `BREAKER_MISSING`, as `check` does. Each refused commit is now named with the code `check`
  gives for it: a parallel delivery no close reaches is `BREAKER_STALE`, a risky change inside a re-close is
  `RISKY_AFTER_CLOSE`, and an invalid round head followed by a Decision is `BREAKER_STALE`. Parallel work under a
  story closed before the rule is `RISKY_AFTER_CLOSE`, and an open story with two files is `RISKY_OPEN`.
- **A registered path can let QA-4's patterns into one file (HARN-003).** A rule's own tests must contain what the
  rule forbids. `.keelokit/guard-allow.toml` now also takes `rule = "QA-4"` with a `path` (one exact file, no glob):
  the guard, in Claude's hook and in the git pre-commit hook, lets a skipped test or a silenced check into that file
  and still blocks it everywhere else. The file stays the person's (agents can't write it; a commit that changes it
  needs `keelokit.allowTamper`); a QA-4 entry lets no secret or .env file through, and the doctor checks it, lists it
  and still requires QA-4's enforcers. Both callers now read the registry only through git objects that hash to
  their names (no replace ref, no loose object rewritten in place), within bounds; the pre-commit reads the staged
  diff file by file, without rename detection, external diff, textconv or colour, so a file moved elsewhere carries
  its patterns with it (renaming a file that holds one needs `keelokit.allowTamper`) and an added line shaped like a
  diff header no longer moves the lines after it to another file.
- Fixed (LEDGER-014): a swarm delivery landed by squash or cherry-pick while its `swarm/<task>` branch stays on
  origin was listed twice by a full history, `in-progress` and `on-trunk`. A story's trunk commit with the same
  `Swarm-Task:` now drops the in-progress entry, as a shallow clone with a snapshot already did, so both list it
  once, on the trunk. Another task of the same story stays in progress (ESC-1074). One squash that names several
  tasks, each on a line that is exactly `Swarm-Task: <task>` (GitHub's squash body too), lands every one (ESC-1087).
  Such a line may be indented (git's own squash message), a shallow clone reads it as the full history does, and a
  reverted squash lists each of its tasks `reverted` (ESC-1088, ESC-1089, ESC-1090). Each landed task is now listed once, `on-trunk`
  then `reverted`, under the story its `swarm/<task>` branch names, in every squash format, also when a
  ledger-corrections row is what makes the commit a story's (ESC-1003, ESC-1004, ESC-1005). Once the branches are deleted,
  or when a branch names an id with no story file, a task stays under the stories named in its own paragraph of the
  landing message, else under the commit's stories, never under no story (ESC-1008). A `Swarm-Task:` line is read as
  git reads the key, in any letter case and with any spacing after the colon (ESC-1009). A corrections row on a
  trailer-less merge attributes what it brings for the swarm list too (ESC-1010). The swarm list holds at most 10000
  entries and `swarm.error` says when it was cut; `show` names every task a commit holds, and `show --json` adds
  `swarm_tasks` (ESC-1011). Such lines also read a space before the colon and a folded value as git does, `show` and a
  shallow clone's `--json` say when the list was cut, and a snapshot nested too deep is unreadable, not a crash
  (ESC-1015, ESC-1016, ESC-1017).

### Upgrading from 0.17.x

An open story without one of the five sections, or without its "Does NOT do" line, now fails the doctor (STORY-1).
In the story files the doctor names, add the missing sections, and a line starting with `Does NOT do` or
`No hace`, followed by a colon or the end of the line, in the Context; done stories stay as they are.

An existing `docs/prd.md` without ids gets one warning and PRD-1 stays off: nothing turns red. To turn it on, run
`/keelokit:plan-backlog` to re-plan: it adds the ids to the PRD and `serves` to every open story. Stories already
done need nothing: while one of them has no `serves`, an In line or journey no story serves is a warning, not an
error, since it may be that done story's work.

Once the PRD has ids, an `[SC-nnn]` written under no bucket label (a loose line, or a label that names no bucket)
is read as a must on the safe side: while no story serves it, the doctor fails. Move it under In, Later or Out, or
add it to a story's `serves`.

A project without quality targets gets nothing new: QUAL-1 has nothing to check. To add them, run
`/keelokit:plan-intake`: it asks the quality-targets block and writes `## Quality targets` in `constraints.md`; then
`/keelokit:plan-backlog` lists each target in `nfrs` on the open stories that can break it.

## 0.17.0 — 2026-11-29

- **No submodule setting hides a change from the ledger or the doctor (HARN-028).** git applies
  `submodule.<name>.ignore = all` from a committed `.gitmodules` (and `diff.ignoreSubmodules`) to its diffs, so a
  gitlink bumped at a risky path could make a `No-story: release` commit read as release-only, or a "revert" read as
  a true one. Every diff the ledger reads now takes `--ignore-submodules=none`, and so do `doctor.py --scope` and
  `--critical --changed`; the doctor reads main as `refs/remotes/origin/main` (else `refs/heads/main`), which no tag
  named `origin/main` shadows.
- **A pull request is judged by the base's ledger and doctor, never its own (HARN-026).** In a pull request, CI's
  checks job takes the whole `.keelokit/bin` of the base (the first parent of GitHub's merge, which must be on
  main) and runs its `doctor.py --ci` and `ledger.py check --ci` from the root, so a pull request that changes
  the judge cannot pass its own check; a base whose copy is missing or cannot run fails the check closed, saying why.
  A push to main runs the trunk's own copies, as before. A judge-upgrading pull request (a harness upgrade included)
  is judged by the old judge first. The workflow file itself is the residual: a `pull_request` run uses the pull
  request's copy, so require a person's review of `.github/workflows/` and `.keelokit/` (CODEOWNERS, branch
  protection); docs/ledger.md, "The base's judge". *Upgrading:* the update's pull request is judged by the version
  you come from (v0.16.0's doctor runs with v0.16.0's `ledger.py` and `ux_gate.py` in place).
- **A harness upgrade, and an accepted ledger correction, land green under the breaker rule (HARN-024).** Both
  change risky paths, so their old `No-story:` commits were `RISKY_NO_STORY` once `.keelokit/risky.toml` reached the
  trunk, in warn mode too. Each now gets a small risky **upkeep story** of its own: `ledger.py upkeep
  harness-upgrade <from> <to>` writes `UPG-NNN` (`/keelokit:harness-upgrade` runs it and commits the upgrade with
  `Part-of:`), and `backfill --accept` (also `--delegated`, and `review --reject-sample`) writes `COR-NNN` next to
  the rows. One closes with a cold breaker round, or with a Decision line that a decider writes in their own name
  (never an agent), which accepts the story as its first close has it. Only upkeep stories close on a Decision
  alone, and only one the ledger holds valid: its id prefix is its kind's, every version of its file carries the
  label with `risky = true`, and its commits change only what its kind may (for an upgrade, `.keelokit/` and
  `.githooks/`; one that also changes CI, scripts or other rendered files is an ordinary risky story and closes with
  breaker rounds); `ledger.py upkeep --json` says which and why. `No-story:` on a risky path is still an error. The doctor
  asks valid upkeep stories for no scenarios and no tests.
- **The last breaker round decides** (HARN-022): a risky story whose last recorded round is clean is resolved,
  whatever its number; past the cap no `Decision` is needed after a clean round. A last round with findings is still
  `BREAKER_UNRESOLVED`, and its detail says what comes next (the next round below the cap, a person at or past it).
  The cap stays where the build stops and asks.
- **`RISKY_AFTER_CLOSE`** (error, `ledger.py check`, in a pull request too): a risky change committed under the
  trailer of a story already closed (before the rule, or with its rounds) needs an open story with its own rounds.
  A story touching a directory (`apps/api`) now meets the risky globs beneath it (`**/migrations/**`).
- The ledger's swarm reading: finding a delivery's story through its merges is one pass per arrival (it was one walk
  per merge); a shallow clone no longer shows a snapshot's delivery in progress after it landed; bidi overrides,
  zero-width characters and line separators in authors and subjects never reach the terminal (`show`, `check`); and
  `show` asks git for authors once.

- **The ledger sees the swarm's deliveries (LEDGER-014).** A swarm helper's branch `swarm/<task>` with `Part-of:` and
  `Swarm-Task:` commits shows in its story's record (`ledger.py --json`'s `swarm` list: the task, the branch and its
  head, the commits, who made them, and the Harbor convoy that carries it), and once integrated `ledger.py show`
  lists each task with its author among the story's commits and the convoy that sailed it. A swarm branch without
  those trailers counts for no story, and `Swarm-Task:` never attributes a commit on its own. The ledger still never
  reads the swarm repo.

- **A risky story closes only after cold breaker rounds, and the ledger says when one didn't (HARN-021).**
  `.keelokit/risky.toml` (new, the project's; the template ships defaults for hooks, the harness, CI, scripts,
  migrations and auth) says what is risky, and `ledger.py risky <ID>` says whether a story is and why. For a risky
  story `/keelokit:build-story` runs a new breaker per head, briefed with the story, the diff and the invariants
  only; it keeps reproduced findings only, fixes each starting with a failing test, and records each round under
  `## Breaker rounds` in the story file, up to 3 rounds; past that, a person decides. `ledger.py check` reports a
  risky story closed with no round (`BREAKER_MISSING`, error) and a last round with findings and no decision
  (`BREAKER_UNRESOLVED`, warning), in a pull request too, by the base's rules. Stories closed before the file
  arrived are not flagged. In a pull request, `ledger.py check --ci` now reads the base branch's committed
  `state.toml`, so a pull request can no longer move its trunk or loosen its own `enforce`.

- **The ledger reads Harbor's logbook, and taking a story is Harbor's lock (LEDGER-013).** With Harbor, a story is
  `delivered` when a vessel sealed on its exact head sits in an open convoy, `in-progress` when an active worker holds
  it, and an on-trunk story names the convoy that sailed it, with the exact time Harbor saw it reach main;
  `ledger.py show` adds the convoy's events. `ledger.py take <ID>` asks Harbor first (`harbor.py story take`), and
  Harbor's `STORY_TAKEN` or `STORY_ON_TRUNK` reaches the session as one line with nothing set; `take --clear`
  releases it. New for Harbor: `ledger.py attribution <a>..<b> [--json]` (is every commit of a range attributed, as
  `check` says), `ledger.py show <ID> --json`, and `ledger.py check --rules-ref <rev>` (the committed rule files,
  such as `critical.toml` and `[ledger.approval]`, read from `<rev>`, so a convoy judged as landed cannot relax its
  own rules). Without Harbor nothing changes.

- **Opening a repo no longer runs its own guard, doctor or ledger (HARN-004).** The hooks always run the plugin's
  copy against the project's data; a project whose `.keelokit/bin` differs gets one line at the session start
  saying so. The plugin no longer turns a repo's git hooks on by itself: the session start says they are off, and
  you turn them on with `git config core.hooksPath .githooks` once you have reviewed them. The guard can no longer
  be stalled past its timeout.

## 0.16.0 — 2026-11-24

- **The agent brief carries the fleet's lessons (FLEET-006).** Push before any wait longer than a few minutes
  (the story's branch when verified, else `wip/<topic>` with the same commits); wait on state, never on a log
  line: `status.py` or the verify's exit code, a CI run's state, a remote ref; give how long a run takes as the
  range `status.py` prints; a cloud session archives itself once its work is pushed and reported; every
  delegated prompt says never `--no-verify`. `coordinate` and `build-story` say the same where they start
  sessions and agents. The brief stays at 90 lines. An existing project runs `/keelokit:harness-upgrade`.

- **The doctor checks that the ledger's pieces are alive (LEDGER-012).** New house rule LEDGER-1: every commit that
  reaches the trunk is attributed, and the project's state is read only from `ledger.py`. Each doctor run checks
  its enforcers: the three hooks in `.githooks/` (present, executable, calling `ledger.py`) and git running them
  (`core.hooksPath`), the CI step that runs `ledger.py check --ci`, the snapshot jobs unless `[ledger] snapshot = ""`,
  and the corrections file. A new `Ledger:` line gives the share of unattributed commits since `[ledger] since` and,
  under `enforce = "warn"`, recommends `block` when the trunk history earns it, without changing it. A missing git
  hook shared by several rules is now one line naming them all. A dated LEDGER-1 exception in
  `.keelokit/exceptions.toml` turns its errors into warnings, as for any rule.

- **The ledger knows when a commit reached main and what runs where (LEDGER-011).** A new CI job,
  `ledger-snapshot`, runs `ledger.py snapshot` on every push to main and every tag: the orphan branch
  `keelokit/ledger` gets `LEDGER.md`, `ledger.json` and, in `moves.toml`, the time the CI saw the push, written
  with plumbing (the checkout is never touched) and retried from the new tip when two runs race (5 tries). Only
  that job and the deploy jobs get `contents: write`; nothing the CI pushes starts a workflow. `ledger.py show`
  then gives an exact arrival time, and a shallow session whose history fetch is cut reads the snapshot (it says
  so, and how old it is) instead of answering unknown. The deploy jobs move `deploy/staging` and
  `deploy/production` (`ledger.py deploy`) after a deploy that succeeded, backwards on a rollback, which is the
  release workflow run again from an older tag: stories reach *in staging* and *in production* by themselves.
  `[ledger] snapshot = ""` turns the snapshot off. An existing project runs `/keelokit:harness-upgrade`.

- **Nothing unattributed reaches the trunk, whatever machine pushed it (LEDGER-010).** The pre-push runs
  `ledger.py prepush` before the verify, for a push to the trunk only: each new commit needs a `Story:`,
  `Part-of:` or `No-story:`, or a merge carrying one that brings it (`UNATTRIBUTED`, with its hash), and a commit
  whose tree is the tip of an unintegrated origin branch is a squash of it that must keep every `Story:` and
  `Part-of:` of that branch, or that the trunk already carries (`SQUASH_LOST_TRAILERS`; the same change as the
  branch's, without the same tree, only warns; `wip/` and `archive/` branches never count). The CI's doctor job (`fetch-depth: 0`) gets a
  `ledger.py check --ci` step: on a pull request it checks the branch's commits (GitHub's "Merge pull request"
  and sync merges of main count as attributed when what they bring is), on a push to main the trunk since
  `[ledger] since`, printing the exact `ledger.py correct` command for a commit that got through. An approved
  correction row now attributes the commit it names. All three follow `[ledger] enforce`. An existing project
  runs `/keelokit:harness-upgrade`.

- **Commits name their story by themselves, and a commit that names none is caught when it is made
  (LEDGER-009).** Two new git hooks in `.githooks/`: `prepare-commit-msg` appends `Part-of: <ID>` from the story
  `ledger.py take` recorded in the worktree, and `commit-msg` checks the trailer grammar (`UNATTRIBUTED`,
  `UNKNOWN_STORY`, `BAD_CATEGORY`, `STORY_NO_BODY`, `SQUASH_LOST_TRAILERS`), naming the exact lines to add;
  `[ledger] enforce = "block"` refuses the commit, `"warn"` lets it through. Merges and `fixup!` commits need no
  attribution. The plugin's SessionStart turns the hooks on (`core.hooksPath = .githooks`) when the key is unset,
  and says so in one line. The commits Keelokit's skills make carry `No-story: harness` (or `Finding:` with
  `Part-of:`). *Upgrading:* an adopted project sets `enforce = "warn"` in `[ledger]` before it gets the hooks.

- **A worktree knows which story it works on, and an abandoned attempt stays readable (LEDGER-008).**
  `ledger.py take <ID>` records the story in that worktree's own git config (`keelokit.story`), whatever the
  branch is called, pushes nothing, refuses a story already on the trunk and warns, naming the branch, when
  another branch already has its `Part-of:` commits; `take --clear` forgets it. `ledger.py drop <ID> --motivo "…"`
  pushes an empty `Dropped:` commit with the reason to `archive/<id>-<YYYYMMDD>` (on the current branch when
  `archive/` is refused) and clears the story, so `ledger.py show <ID>` lists the attempt. The pre-push runs no
  verify for `archive/`, as for `wip/`, and refuses a push that carries an archived attempt nobody verified.
  `build-story` and the agent brief run `take`, `drop` and `take --clear`. An existing project runs
  `/keelokit:harness-upgrade`.

- **A release commit names its story-less category.** `ship-release` now commits `release: vX.Y.Z` with
  `No-story: release` as its last paragraph, so `ledger.py check` no longer reports a project's release commit as
  `UNATTRIBUTED`. For a release commit already on the trunk without it, set `[ledger] since` to that commit
  (`check` starts after it) once the commits before it pass; a correction row can't attribute it, since rows
  name stories.

### Upgrading from 0.15.x

The ledger's phase 2 (LEDGER-008..012) needs three things in an existing project:

1. Run `/keelokit:harness-upgrade`. It brings `.githooks/commit-msg`, `prepare-commit-msg` and the new `pre-push`,
   the CI's "Ledger attribution" step, the `ledger-config` and `ledger-snapshot` jobs and the deploy jobs' last step.
2. Check that the CI may write to the repo: Settings → Actions → General → Workflow permissions. The
   `ledger-snapshot` job pushes the `keelokit/ledger` branch and the deploy jobs push `deploy/*` with
   `contents: write`; an organization that limits the token to read makes them fail. Without that, set
   `[ledger] snapshot = ""` in `.keelokit/state.toml` and the snapshot stays off.
3. Leave `[ledger] enforce = "warn"` (what `/keelokit:project-adopt` writes) until `python3 .keelokit/bin/doctor.py`
   recommends `block` on its `Ledger:` line: 3 days of trunk history with at least 20 commits, none unattributed and
   no error difference. A person, or the coordinator, makes the switch; the doctor never does. A generated project
   starts in `block` and needs nothing.

## 0.15.0 — 2026-11-24

- **A new session knows where the truth is (LEDGER-007).** The session start now prints, under one line that
  frames it as data, the ledger's summary (story states read from git) and one line of where to look —
  `ledger.py show <ID>` for a story, `/harbor:log` for what is under way, `backlog/` for what is asked — before
  the doctor's brief, in at most 12 lines. A generated project's `AGENTS.md` gains *Where the truth is*: each
  question a session asks ("Is X done, in which version?", "What do I take?", "Why did it end up this way?") with
  the `ledger.py` command that answers it, and the rule that the state is asked of the ledger, never of memory or
  of a handoff file. The agent brief and the execution protocol say the same, so an adopted repo gets it too.
- **The verify says how long it will take, as a range from its own runs.** Before the first test it prints
  "Estimate: about 55–80 min (from 12 runs)": each planned step's median to its 90th percentile over this machine's
  last green runs of the same level and the same test workers, or "no estimate yet" with fewer than 3 such runs.
  `status.py` shows the step a running verify is on and the range left. The history now keeps seconds per step id;
  older lines count too. An existing project runs `/keelokit:harness-upgrade`.
- **The verify fits its test workers to the memory the machine has.** It records each step's peak memory in
  `keelokit-verify.history`, starts the unit and integration runners with as many workers as fit in what is
  free (or in the container's cgroup limit), says so, and stops in seconds with exit 3 when even one worker would be
  killed for memory (`VERIFY_FORCE=1` runs it anyway); `[verify] memory_per_worker_mb` in `.keelokit/state.toml`
  overrides the measure, and `status` shows the workers chosen. An existing project runs `/keelokit:harness-upgrade`.
- **The doctor, the dashboard, `status.py` and the skills read the ledger (LEDGER-006).** Story states come from
  `ledger.py --json` alone, so every tool gives the same answer, whatever `[ledger]` configures (trunk, story
  files, ids). The doctor's done count is the ledger's (reverts and approved corrections included); stories done only by a correction row are listed as *Reconstructed* and
  skipped by TRACE-1 and INV-1, which they predate; "Next ready stories" leaves out work in progress elsewhere.
  The dashboard shows the version a story is in and marks *In progress* the stories with `Part-of:` commits on
  another machine's branch; `status.py` lists them. When the ledger can't answer (a cut history, no
  `.keelokit/bin/ledger.py`), all three say unknown, never a lower count — in a shallow clone that now includes
  stories whose `Story:` commit is visible, and the fix they name is `ledger.py history --ensure`. `build-story` reads `ledger.py show <ID>` before its contract and
  writes what was decided and left out in the `Story:` commit's body; `coordinate` checks a landing with `show`,
  `ship-release` lists a version's stories with `ledger.py --release`, and `plan-backlog`, `keelokit`,
  `check-health` and `project-report` read states from the ledger. Upgrading: `harness-upgrade` brings
  `ledger.py` with the doctor; without it the backlog reads unknown.
- **`ledger.py check` no longer flags GitHub's merge commits.** A merge with no trailer of its own ("Merge pull
  request #N from …", a sync of the trunk into a branch) is attributed when every commit it brings in is; a merge
  that brings an unattributed commit is still reported, with that commit. `SQUASH_LOST_TRAILERS` now says what is
  wrong: the `Story:`/`Part-of:` line sits outside the message's last paragraph, the only one git reads trailers
  from, and the fix is to put it in the same final paragraph as the other trailers.

- **The design critique comes from the design skills, and the UX gate checks it (FLEET-004).** `CRITIQUE.md`
  gains a `## Skills` section: one `### <skill id>` subsection per skill in `critique_skills` (new in
  `.keelokit/ux.toml`; defaults `design:design-critique`, `design:ux-copy`, `design:accessibility-review`), each
  with `Ran: YYYY-MM-DD` and its findings by priority, every P1 and P2 ending `— fixed in <commit or file>` or
  `— decided: <reason>`. The gate fails naming the missing skill or quoting the open finding; `ux-gate: n/a`
  works as before. A session without the skills asks the coordinator, who runs them in a subagent on a `wip/`
  branch; a later critique says whether it confirms or contradicts the earlier one; the reviewer checks every
  P1 and P2; and `docs/ux-quality.md` adds one navigation component per section of the app. `ux.toml` is
  product-owned, so an existing project gets the three defaults without the key: to change the list, add
  `critique_skills = [...]` under `[gate]` in `.keelokit/ux.toml` (`[]`, with the reason in a comment, when no
  design skills are available). A piece is checked when a branch that changes the interface touches it, so
  critiques already on main are not re-read until then.

- **`ledger.py show`, `next`, `--release` and a complete `check` (LEDGER-005).** `ledger.py show <ID>` answers
  "where is this story and why did it end up that way" in at most 60 lines (`--full` for the rest): state and
  date, commits with subject, body and `Claude-Session:`, the story file's addendum headings, rows of
  `docs/escapes.md` and bug-bash findings that name it or arrive through `Finding:`, abandoned attempts
  (`Dropped:` commits on any origin branch) and corrections, each with where it lives. `ledger.py next` lists the
  ready stories nobody works on, by wave and id; `ledger.py --release vX.Y.Z` the stories that entered a version.
  `ledger.py check [--ci] [--json]` now gives every code of docs/ledger.md: `UNKNOWN_STORY`, and from `[ledger]
  since` on `UNATTRIBUTED`, `BAD_CATEGORY`, `STORY_NO_BODY` and `SQUASH_LOST_TRAILERS` (errors with `enforce =
  "block"`, warnings with `"warn"`), plus the warnings `STALE_BRANCH`, `DONE_TWICE` and `SNAPSHOT_BEHIND`; `--ci`
  makes an incomplete history an error. Reads only: still a fixed number of git calls.

- **Corrections can be approved by agents, when the person delegates it (LEDGER-015).** `[ledger.approval]` in
  `.keelokit/state.toml` (`mode = "human"`, the default, `"delegated"` or `"mixed"`) says who approves the rows a
  backfill proposes. With delegation, `/keelokit:ledger-review-flow` runs `ledger.py review --filter` (a mechanical
  filter that drops rows whose commit is off the trunk or whose diff touches none of the story's paths), two
  independent judges per row and a skeptic that tries to refute what both approved; `ledger.py backfill --accept
  --delegated <run>` decides from those verdicts, writes the approved rows as `approver = "delegated:<run>"` and
  keeps every verdict in `.keelokit/ledger-reviews/<run>.json`. In `mixed`, critical stories, low confidence and
  disagreements go to the person; in `delegated` a doubtful row stays pending (`PENDING_REVIEW`). `ledger.py`
  shows *reconstructed (person)* or *(delegated)*, a delegated row counts only while its review file shows it
  approved, and `ledger.py review --reject-sample <run>` lets the person send a whole run back. The table is the
  person's: the guard blocks agents from changing it and a commit that does needs `keelokit.allowTamper`.
- **The ledger reconstructs the history that has no trailers, with evidence a person approves.**
  `ledger.py backfill --propose [--from FILE…]` writes candidate rows, each with a confidence and its evidence
  (commits and merged branches that name the story, train sheets, a `BOARD.md`, Harbor's imported board), to
  `.keelokit/ledger-corrections.proposed.toml`; `ledger.py correct <commit> --story <ID> --evidence "…"` proposes
  one late attribution. A person reviews them and runs `ledger.py backfill --accept` in their terminal, which
  appends them to `backlog/ledger-corrections.toml` with their name and the date; an accepted row makes its story
  `on-trunk`, marked reconstructed, and a `retract` row cancels one. The file is the person's: the guard blocks
  agents from writing it or accepting, a commit that changes it needs `keelokit.allowTamper`, and it is
  append-only. `ledger.py check` and the doctor report an invalid row (`CORRECTION_INVALID`) and a changed or
  removed one (`CORRECTION_EDITED`). New projects get the file with its format in comments; `harness-upgrade`
  adds it to existing ones.
- **A money story is attacked on its failure paths (FLEET-005).** For a money story (the `integrity` dimension, or a
  story that moves money in a project with the `payments` trait), the breaker's report has one line for each of six
  failure paths (a retry still running, a response lost after the money moved, a connection or credential removed
  mid-flight, a double submit, a close or delete with operations pending, a manual instruction shown while an
  automatic one runs), each with its test or the reason it cannot happen. `build-story` lists them in the contract
  before any test, `invariants.md` keeps the list under `once` with two real examples, and the reviewer's COPY-1
  asks of every text near money whether it can lead someone to move money twice, or not at all.
- **`ledger.py` says where every story stands, from git alone.** `python3 .keelokit/bin/ledger.py` prints a
  summary of at most ten lines and `ledger.py --json` the whole ledger (schema 1): each story `defined`, `ready`,
  `in-progress` (with its branch, and `stale` after `[ledger] stale_days`), `on-trunk` (with the commit and an
  approximate date), `in-version`, `in-staging` or `in-production`, and `reverted` when a revert of its `Story:`
  commit is on the trunk. A shallow clone that cuts the history makes every state `unknown` with the reason, never a
  lower one. `[ledger]` in `.keelokit/state.toml` sets the stories glob, ids from front matter or file names, the
  trunk and `since`; new and adopted projects get `since` written. Nothing reads it yet: the doctor and the dashboard
  move to it in a later release.
- **`pnpm verify` no longer passes a git hook's `GIT_DIR` to the tests.** Run by the pre-push hook in a linked worktree, it handed every test an absolute `GIT_DIR`, and a test's throwaway repo acted on the real one (commits, config, even a push). `scripts/verify.sh` now drops the inherited `GIT_*` variables first; `harness-upgrade` brings it to existing projects.
- **A session that starts in a shallow clone completes the trunk's history (main by default) before the doctor reads it.** The SessionStart
  hook runs `ledger.py history --ensure` (commits only, 20 s at most); offline or slower than the cap it says so in one
  line and goes on, with `git fetch --unshallow origin <trunk>` as the fix.
- **A shallow clone no longer reports a low story count.** When the clone cuts main's history, the doctor and the
  dashboard say the done state is unknown (with the commits it has and `git fetch --unshallow origin main`) instead of
  counting fewer done stories; in CI the doctor fails with `fetch-depth: 0` as the fix.
- **Tests that stay green (FLEET-003).** `references/stable-tests.md` holds the rules against intermittent
  tests, now eleven: rule 10, test data is deterministic (fixtures or a seeded generator, never `Math.random`,
  `randomUUID` or unseeded `faker`), and rule 11, an absence ("this route is closed") is asserted in one registry
  every spec reads. Four arch-specs fail naming the `file:line` that breaks rules 3, 4, 7 and 10 (sleeps, literal
  dates, inherited `GIT_*`, random test data); a new project gets them in `packages/shared/src/arch/`, run by
  `pnpm verify`. `.keelokit/bin/flaky.sh` reproduces an intermittent red under load and in other time zones and
  reports each failing run with its seed, zone and load. The verifier, the reviewer and `build-story` cite the
  rules. An existing project gets `flaky.sh` with `/keelokit:harness-upgrade`; the arch-specs are not added by an
  update (a codebase that already breaks a rule would turn red): copy them from `references/arch-specs/`.
- **Projects with an API pass the dependency audit again.** Prisma 7.10 pins `effect` 3.20.0, which carries a high
  advisory (GHSA-7589-6fvf-x4pw, ReDoS in `Schema.TemplateLiteral`) fixed in 3.22.1; the template now overrides it
  (`'@prisma/config>effect': ^3.22.1` in `pnpm-workspace.yaml`), like the other pinned fixes there, until Prisma ships
  it. An existing project runs `/keelokit:harness-upgrade`, then `pnpm install`.

### Upgrading from 0.14.x

1. `/keelokit:harness-upgrade` brings `ledger.py`, the SessionStart hook's new steps, the doctor, dashboard and
   `status.py` that read the ledger, and the verify's memory plan and estimate.
2. Write `[ledger] since = "<sha>"` in `.keelokit/state.toml`, with the trunk's current tip: from that commit on,
   every commit names its story (`Story:`, `Part-of:` or `No-story:`, in the message's last paragraph). Without
   it, `ledger.py check` reports every old commit that names an unknown id.
3. Choose who approves corrections. Without `[ledger.approval]` it is a person (`mode = "human"`). To delegate,
   add `mode = "delegated"` or `"mixed"` in a commit you make yourself with `git -c keelokit.allowTamper=true
   commit`; agents can't.
4. `python3 .keelokit/bin/ledger.py backfill --propose` proposes rows for the stories done before the trailers
   existed; review them and run `ledger.py backfill --accept` in your own terminal (or the delegated review).
5. `python3 .keelokit/bin/ledger.py check` should report no error. Until the commit hooks of 0.16.0, write the
   trailer in every commit's last paragraph by hand; an adopted project may set `[ledger] enforce = "warn"` until
   then.

## 0.14.0 — 2026-11-16

- **Product quality is part of the harness: the interface and the journeys (UX-2..UX-5).** A project with the `ui`
  trait inherits four rules and `docs/ux-quality.md`, the standard behind them: criteria for every screen and state,
  a consistency-and-coherence section (system, vocabulary, journeys, real device), the design critique with the
  specialist skills, and a release walk-through (P0 and P1 stop production).
  **A mechanical gate (UX-3):** the doctor runs `.keelokit/bin/ux_gate.py`; a branch that changes interface files
  without captures (`docs/design/captures/<piece>/<surface>-<width>-<theme>-<state>.png`) and a `CRITIQUE.md` with
  its four sections fails `pnpm verify`, the pre-push hook and CI, unless a commit says `ux-gate: n/a — <reason>`
  (it passes and the doctor reports it). `.keelokit/ux.toml` (product-owned) sets what is interface, the surfaces
  (mobile, desktop or both), widths, themes and where the evidence lives; with no `ui` trait and no file the gate
  stays out. `build-story` gets a design step, the `reviewer` a product-design check, `coordinate` the integrator's
  check and `ship-release` the walk-through. An adopted project runs `/keelokit:harness-upgrade`, then checks
  `ui_paths` in `.keelokit/ux.toml`.
- **The guard tells a variable from a password.** `postgresql://user:${DB_PASSWORD}@host/db`, `$DB_PASSWORD` and
  `${{ secrets.X }}` where a URL's password goes are no longer read as secrets (workflows, `compose.*.yml`); a literal
  there, alone or mixed with a reference, still is.
- **A product can register the paths SEC-1 and SEC-2 let through.** `.keelokit/guard-allow.toml` (product-owned) lists
  `[[allow]]` entries: a public key such as `google-services.json` (SEC-1) or `.env` templates (SEC-2), by path or a
  bounded glob, with reason, approver and optional expiry. Agents can't edit it; a human commits it with
  `git -c keelokit.allowTamper=true commit`. The doctor validates and lists the entries. An adopted project runs
  `/keelokit:harness-upgrade`, then registers its files in `.keelokit/guard-allow.toml` by hand. The Claude hook reads
  the registry as of the last commit, the pre-commit hook as staged; globs take only `*` and `?`; the registry is
  scanned for secrets like any file. The template's CI gitleaks job is not told about it: a project whose CI runs
  gitleaks needs its own `.gitleaks.toml` allowlist for the files it registers.
  A bare `$NAME` in a URL's password counts as a reference only in capitals (`${name}` in braces, any identifier).
- **The doctor no longer fails a repo that has no `.gitattributes`.** A missing file was reported twice: as the FMT-1
  warning it is, and as an error (`.gitattributes: can't be read`) that no exception could cover, so an adopted repo
  without one could never get a green doctor. Now it is only the warning.

## 0.13.0 — 2026-11-02 — what a grown monorepo taught the verify

A monorepo built with Keelokit logged every red of its verify, and why. This version brings the mechanisms that
came out of it, in a generic form: fewer reds that aren't bugs, a red integration step that doesn't cost the whole
suite again, date code tested at the clocks that break it, and a safe way to hand unfinished work over.

### Fewer reds that aren't bugs
- **A bigger heap by default.** `pnpm verify` gives Node 4 GB unless `NODE_OPTIONS` already sets a size: a worker out
  of memory was the most common red that wasn't a bug.
- **Six more known causes** after a red: a test worker stopped, a hook or test out of time, two specs sharing rows, an
  unbuilt workspace package, an error thrown after every test passed, a reused throwaway database name.
- **Integration files run one at a time** (`fileParallelism: false` in the API's integration config), so specs on one
  database never see each other's rows.
- **Tests that stay green.** The verifier writes them by seven rules (own data, a lock for global tables, no sleeps, a
  fixed clock, wait for the final state, nothing outliving teardown, every consumer of a changed contract).

### Narrower reruns
- **A red integration step reruns only what the fix reaches.** Its failed spec files are kept in the history; after a
  fix in the API's own sources or specs, `--rerun-failed` runs every other step again and the integration step only on
  the failed specs, the specs the fix changed and those `vitest related` finds for it. A fix in what every spec starts
  from (Prisma, test setup, seeds, a shared package, config) runs the whole suite. A narrowed green still completes the
  red run into a composite seal.

### Date code
- **Changed unit tests run at awkward clocks** (new step `zones`): late on a month's and a year's last day west of UTC,
  a leap day, the hour a DST change skips and the one it repeats, just after midnight east of UTC. The clocks live in
  `.keelokit/verify-clock.toml`, which the project owns: add your users' zones. It needs libfaketime, like the
  date-bomb rerun; without it the step is a note.

### The push gate
- **A commit that already passed can reach a branch from another checkout.** For a branch other than `main`, `master`
  or `release`, the pre-push hook accepts a commit that isn't checked out when that exact commit has a clean, full,
  green verify here against `origin/main` as it is now. `main` keeps refusing.
- **`wip/` branches for unfinished work** (opt-in, rule WIP-1). With `[verify] wip_branches = "wip/"` on `origin/main`,
  a push to `wip/<topic>` runs no verify and says it can't land; any other push is refused while it holds a `wip/` tip
  that `origin/main` lacks and no green verify proved, also after the branch was deleted. The doctor checks the key.

### Upgrading from 0.12.x
`/keelokit:harness-upgrade` brings the new `verify.sh`, `verify_tools.py`, pre-push hook, doctor, rules, agent brief,
`docs/verify.md` and the API's integration config, and adds `.keelokit/verify-clock.toml` (yours from then on). Nothing
to do by hand; what changes behaviour:

1. **Integration specs run one file at a time.** A suite that relied on running files in parallel against one database
   gets slower, and stops being flaky. If yours gives each worker its own database, set `fileParallelism` back.
2. **The integration step passes Vitest options** (`--reporter=default --reporter=json --outputFile.json=…`) to
   `apps/api`'s `test:integration` script. If you changed that script away from `vitest run`, keep it accepting them.
3. **Pushing a proven commit that isn't checked out to a branch now works**; to `main` it is still refused.
   The pre-push verify fetches its base from the URL the push goes to (a remote's `pushurl` included), and a push
   whose destination can't be fetched, or that a `url.*.insteadOf` rule would rewrite for a fetch, is refused.
4. **Optional:** add your users' zones to `.keelokit/verify-clock.toml`, install libfaketime where `pnpm verify` runs,
   and set `[verify] wip_branches = "wip/"` if sessions hand work over.

## 0.12.0 — 2026-11-02 — a gate that checks what it lets through

Running Harbor (the companion plugin, still in development) against a project generated with 0.11.0 showed where the
push gate and the first steps of a new project still had gaps. This version closes them, and gives every session one
canonical title.

### The push gate
- **The pre-push hook verifies what it pushes.** It ran `pnpm verify --use-seal` on HEAD whatever was pushed, so with a
  green HEAD `git push origin <red sha>:main`, or pushing another branch, reached the remote unverified. It now reads the
  pushed refs and refuses a commit other than HEAD ("check it out and push from there"); a push of only deletions
  verifies nothing; pushing HEAD runs exactly as before.
- **Writing Harbor's logbook doesn't run a verify.** The hook skips a push whose refs all go to the `[verify]
  shared_seals` branch (as `origin/main` sets it), when every commit it brings holds only regular files under the seals'
  folder and every seal it adds names a commit that passed a clean, full verify in this clone; anything else goes
  through the gate as before. Each logbook write used to verify the session's HEAD, and a red HEAD failed it.
- **A convoy session verifies its branch with a plain `pnpm verify`.** Same scope as `--since origin/main`, but it seals,
  so pushing the branch doesn't run it again (the agent brief and `build-story`).
- **The doctor's convoy note says what the pre-push hook does.** It said the hook protected only main; the hook verifies
  every push. The note now appears only for a hook that also verifies Harbor's logbook writes, and says how to update it.

### New projects
- **The first commit of a new product goes through.** The template's CI had `continue-on-error` set to true in the
  `ci-report` job, and project-new commits after `pnpm install` turns the git hooks on, so the guard (QA-4) blocked
  it. The line is gone: downloading timings that no job uploaded already succeeds.

### Session titles
- **`python3 .keelokit/bin/status.py title <ID>`** prints the canonical title of the session that builds a story,
  `<project> · wave <n> · <ID>` (`ola` when `[dashboard] lang` is Spanish), and `title --role coordinator` the
  coordinator's, `<project> · coordinator`. A story it can't find, or one without a wave, is exit 2 with the reason.
  The agent brief, `build-story` and `coordinate` title the sessions they start with it, rename their own when the tool
  can, and start each Agent's description with `<ID> · <role>`. Branches stay the id in lowercase.

### Upgrading from 0.11.x
`/keelokit:harness-upgrade` brings the new pre-push hook, `verify_tools.py`, `status.py`, the doctor, the agent brief and
`docs/verify.md`, and drops `continue-on-error` from the merged `ci.yml`. By hand, only if it applies:

1. **A `[verify] shared_seals` path without a folder** (`"origin/harbor/log:{head}.toml"`) is now a doctor error: move
   the seals into one (`"origin/harbor/log:harbor/seals/{head}.toml"`). The branch can't be `main`, `master` or
   `release`.
2. **Pushing a commit other than the checked-out one is refused.** Check it out and push from there; its seal skips the
   verify if it already passed.

## 0.11.0 — 2026-11-01 — a verify you can trust

What cost the most time in real use was the verify: an hour-long run that stopped at its first red, died unnoticed, or
skipped a scanner it should have run. Everything here is additive except the missing-tool failure (see *Upgrading*).

- **`pnpm verify --keep-going`** runs every independent step and lists all the reds at the end. A train that failed three
  full runs in a row, one cause per run, now costs one fix round. Setup steps (database, client) still stop the run.
- **`pnpm verify --preflight`**: tools, secret scan, format, lint, typecheck and the doctor, in minutes, before a run of an
  hour. It takes no lock.
- **A run you can tell is dead.** The verify writes its state (running / pass / fail, step, pid) in the git directory and
  `status.py` says **CUT** when a run's process is gone without finishing. A verify killed by a signal exits non-zero
  (143/130/129) and says at which step. After a red, the log is scanned for known causes (memory, disk, the database
  starting, formatting, secrets, lockfile, migrations, time zones, kills; add your own in `.keelokit/red-causes.toml`) and
  prints where to look first. The result is the exit code, never a phrase in the log.
- **The green seal.** A clean, green run records the commit and the base it passed against; the pre-push hook
  (`verify --use-seal`) skips the repeat only for that exact commit, base and clean tree. It replaces the
  `--no-verify`-after-a-green-run exception with a mechanism (`KEELOKIT_NO_SEAL=1` turns it off). Agents still can't use
  `--no-verify`.
- **A missing required tool fails.** `gitleaks` and `semgrep` absent used to print a note; two fake tokens reached main that
  way. Now exit 4, unless `KEELOKIT_ALLOW_MISSING="semgrep"` says so on purpose.
- **`--all` won't start on a busy machine** (load above 1.5 × cores, or a Jest/Vitest/Gradle/Playwright run going): exit 3;
  `VERIFY_FORCE=1` overrides.
- **`--since REF`** for a branch agent to run only its part. Never sealed.
- **Verify by what changed.** `.keelokit/verify-routing.toml` maps files to the steps they need: docs-only ⇒ the format check,
  the secret scan and the doctor. A file no route knows runs everything, `--all` is every step, the first matching route
  wins. When files match no route, verify says which kinds so the map grows.
- **Time per step** at the end of every run, and `keelokit-verify.history`, one JSON line per run.
- **Date bombs.** With libfaketime installed, `--all` reruns the unit tests a year ahead; the template's CI does it every
  night (new `clock` job). Verified with Vitest on Node 22.
- `docs/verify.md` in the generated project explains all of it. New rule: VER-1.

### A landing policy, so Keelokit can run under Harbor
Harbor is a companion plugin, still in development, that will land *convoys*: branches from many sessions, accounts and
machines, merged into `convoy/<n>`, verified once and pushed to main in one push. Keelokit keeps landing each session
directly unless a project says otherwise; with no `[landing]` table nothing changes.

- **`[landing] policy = "direct" | "convoy"`** in `.keelokit/state.toml`; absent means `direct`. Any other value is a
  doctor error.
- **The agent brief lands by policy.** `direct` is word for word what it was. `convoy`: the session pushes its own branch
  with `pnpm verify --since origin/main` green on the final hash, reports the branch, the full hash, the tier and the
  verify result, and never pushes main. A story is done when the convoy holding it reaches main with its `Story:` trailer.
- **`/keelokit:coordinate`** hands coordination to `/harbor:*` under `convoy` and only runs `status.py`, which now says
  **delivered, waiting for a convoy** for branches whose head is on origin, and keeps *not finished* for the rest.
- **The doctor notes, never fails,** that under `convoy` the pre-push hook only gates main: Harbor adds the per-branch gate.
- **Models by role and tier**, in the brief whatever the policy: Haiku for searches, logs, status and screenshots; Sonnet
  (the default, and the session's conductor) to implement, test and review light, integrate, resolve conflicts and write
  docs; Opus to review and test in the full tier and for design that is hard to undo. `build-story` says where it moves
  the verifier, reviewer and breaker to Opus; the agent files stay on Sonnet.

### Verify interfaces for Harbor
- **TRACE-1 reads Python tests.** `def test_AUTH_001_S1_…` in `test_*.py` / `*_test.py` (under `apps/`, `packages/`,
  `e2e/`, `tests/`, `test/`) cites `AUTH-001.S1`; a skipped, xfail or expected-failure test (or class, or module) cites
  nothing, and installed code (`.venv`, `site-packages`) is not read. A test enforcer can be a Python file too.
- **`pnpm verify --steps unit,e2e-stack`** runs only the named steps (the routing's names plus `secrets` and `doctor`);
  an unknown name is exit 2. Never sealed.
- **`pnpm verify --rerun-failed`** repeats what the last red run of this commit or an ancestor did not pass, plus what the
  files changed since then call for; when it can't tell, it says why and runs the normal verify.
- **A rerun that completes a red run seals the commit.** When `--rerun-failed` passes and, with the red run it builds on
  (same base, scope and level, clean tree), covers every step of the diff on the same packages, it writes the seal at that
  level; the history marks it `composite_of`. A pass is kept only where nothing it looks at moved: the audit, the clock,
  the doctor and Semgrep always run again, a new file reruns what reads the whole repo, and a file inside a package
  reruns every step that runs per package.
- **`pnpm verify --packages ./apps/api,…`** (or `--filter SELECTOR`, passed to pnpm as is) verifies those packages and
  their dependents. Never sealed.
- **The history says what a run covered**: full head, base, planned/passed/failed step names, the packages in scope and
  the steps that ran elsewhere (`lint` at the root, `integration` on the API).
- **Shared seals**: with `[verify] shared_seals = "origin/harbor/log:harbor/seals/{head}.toml"` in `state.toml`,
  `--use-seal` also accepts a seal another machine pushed, under the same conditions as a local one. Trusting that branch
  is trusting whoever can push to it; the doctor checks the key.

### Dependencies that turned the audit red with no code change
Two new high advisories with a fix hit every generated project: `happy-dom` 20.x (web) and `zod` under `@expo/cli`
(mobile). New projects start with `happy-dom` 21 and a `pnpm.overrides` entry for `@expo/cli>zod`.

### Upgrading from 0.10.x
`/keelokit:harness-upgrade` brings `verify_tools.py`, `verify-routing.toml`, `red-causes.toml`, `docs/verify.md` and the
merged `verify.sh`, `ci.yml` and pre-push hook. Then, by hand:

1. **Install `gitleaks` and `semgrep`** where `pnpm verify` runs (`brew install gitleaks semgrep`), or name the ones you
   skip on purpose: `KEELOKIT_ALLOW_MISSING="gitleaks semgrep" pnpm verify`. Without either, the verify now stops with
   exit 4 instead of printing a note.
2. **Bump `happy-dom` to `^21.0.4` in `apps/web/package.json`** (the product owns that file), or the audit stays red.
3. **Push the merged workflow**, so the nightly `clock` job runs.

What else changes behaviour: the pre-push hook is `pnpm verify --use-seal`; a docs-only change runs fewer steps; `--all`
may refuse a busy machine. `verify-map.toml` is now the template's file, so the update adds its new row (`clock`) to
yours. Adopted repos (`mode=harness`) get the scripts and the rule but not the routing and map files. The landing policy,
the new verify flags and the doctor's reading of Python tests need nothing: a project opts into `convoy` by adding
`[landing]` to its `state.toml`.

## 0.10.0 — 2026-10-11 — lessons from weeks of parallel use

Nine lessons from a real monorepo that ran many sessions at once, as rules with a check. Each is
opt-in or additive; nothing in a project that already uses Keelokit breaks (see *Upgrading*).

- **CI time budget (CI-1).** Every job has its own `timeout-minutes` and the doctor warns when one has
  none; it **fails when a job's timeout, a test timeout or `retries` grows against main**: split the
  job by kind of test or shard it (`docs/ci.md`). The template's CI was already split by kind of test
  (checks, unit, UI journeys, integration with the database), so that stays; new is the `ci-report`
  job, which writes each job's time and share of its budget (warning above 2/3) and the 10 slowest
  tests (vitest / Playwright JSON) into the run summary. `.keelokit/bin/ci.py budget` does the same by hand.
- **Cancelled is not green.** `ci.py health` counts the runs of main since its last green one; a
  failure or timeout at the head, or two runs in a row without a green (cancelled included), is an
  alarm. The nightly run prints it; `ci.py jobs` says which job and step failed (and not to read the
  database container's log).
- **The local gate decides, the CI audits (CI-2).** `pnpm verify` already ran the CI's checks routed by what
  changed; now it also runs mutation testing (when critical code changed) and Semgrep (when
  installed), takes a **per-machine lock** so parallel sessions wait instead of starving each other
  into fake timeouts, and `.keelokit/verify-map.toml` maps every CI job to its verify step: the
  doctor fails when a job isn't in the map or a step doesn't exist. The CI also runs nightly and by
  hand (`workflow_dispatch`); delete its `push` and `pull_request` triggers to bill minutes only for the audit.
- **Starting the CI without a person** (`docs/ci.md`): the nightly trigger, `ci.py dispatch` with a
  token that has Actions write, and what a 403 means (the token, not the CI).
- **Parallel sessions (SESS-1).** `.keelokit/harness/agent-brief.md` is the shared brief (one session = one
  finished and pushed job, reports ≤ 8 lines, paths not contents, one `until` to wait, machine limits,
  how to land); prompts say "read the brief". `/keelokit:coordinate` runs the rounds: a session that
  ends well doesn't message its parent, the coordinator verifies the hash on `origin/main`, and "done"
  without a push to main is not done. `.keelokit/bin/status.py` is the ten-line status (worktrees,
  branches not on main, verify lock, CI of main, backlog).
- **Migrations (MIG-1).** The doctor fails when a new migration sorts before the last one on main, or
  two pending stories of a wave both touch `migrations`.
- **Intermittent tests are races (FLAKY-1).** Never a longer timeout, a retry or a skip (the doctor and
  the guard enforce it); the cause and its check go in `docs/escapes.md`, which is the quality-gates
  log (it already had date, cause and check per row, so it stays instead of a second file).
- **Formatting (FMT-1).** `.gitattributes` pins line endings (the doctor warns without it) and
  `format:check` must exist; the rule to format before each commit, and to keep your content and
  reformat when a rebase conflicts only on formatting, is in the execution protocol.
- **Zero debt before launch (DEBT-1).** `docs/prelaunch-debt-ledger.md`: every finding ends fixed or
  decided *with a recommendation*, never "known issue"; a "Needs the owner" section lists what only
  the owner can supply. `doctor --launch` is the go/no-go, and `ship-release` checks it.
- Already there, now aligned: **risk-proportioned process** (`build-story`'s trivial / light / full tiers, tests by a
  separate verifier before the builder, a cold reviewer, the breaker in full mode) — unchanged.
- Left out on purpose: levels, product rules and texts specific to the project that taught these
  lessons.

### Upgrading from 0.9.x

`/keelokit:harness-upgrade` brings the new files (`ci.py`, `status.py`, the agent brief,
`docs/ci.md`, `docs/prelaunch-debt-ledger.md`, `.keelokit/verify-map.toml`, `.gitattributes`) and the
merged `ci.yml`, `verify.sh` and configs. Nothing fails because of what's new except: a CI job you
added yourself that `.keelokit/verify-map.toml` lacks (add it, same commit), a job whose timeout
you raise later, and `retries` or test timeouts that grow. A missing `.gitattributes` `eol=lf`
or a job without `timeout-minutes` are warnings. Adopted repos (`mode=harness`) get the new bin
files, the brief and the rules but not the map. The CI changes (nightly cron, `ci-report`, timing
reporters in the vitest and Playwright configs) need a push of the merged workflow.

## 0.9.1 — 2026-10-10

- **`build-story` chooses its own tier.** The agent now picks trivial, light or full from the story's dimensions and `touches` (never asking the user), goes up one tier when in doubt, and escalates (never lowers) if the diff turns out riskier than expected; `integrity`, critical areas, money, quotas, permissions and notices are always full. Trivial stories (docs, copy, config, styles with no promises) skip the separate verifier, reviewer and breaker. Every tier continues the same agent between rounds, batches findings, hands agents paths instead of files and caps reports at 10 lines; agents read only the dimension rows and invariant classes the story declares. Five skill descriptions (loaded in every session) were shortened.
- **Faster `pnpm verify`.** Outside `--all`, Prettier checks only the files changed since `origin/main` (with its cache; a formatter or linter config change checks everything), ESLint runs with `--cache`, and a green dependency audit is reused for the same lockfile for 24 hours. `pnpm verify --all` and CI run all of it, as before.

## 0.9.0 — 2026-10-03 — run your app on a phone, an emulator or a simulator

- **`/keelokit:run-local` and `.keelokit/bin/run-local.sh`:** the project's Expo app and its API on
  an Android phone or an iOS simulator, with one command (macOS only). The script looks at what
  the Mac is missing, shows it all at once, installs it after one yes, starts the database and the
  API, and launches the app, one target at a time; each step logs to `.local-dev/logs/` and a
  failure leaves `.local-dev/last-error.txt` for Claude to read, repair and run again (two repairs,
  then it stops). It never kills a process, stops a container or edits a tracked `ios/` without
  asking; for the simulator it can drop capabilities a simulator can't run (Sign in with Apple,
  push) from the generated `ios/`, showing the list first. Settings live in a `[local]` block in
  `profile.toml`, detected from the repo where missing (pnpm, npm or yarn; a backend in any
  folder; the API address variable). Messages follow the project's language, English or Spanish.
  New projects with a mobile app get the block and `pnpm run:local`; `project-adopt` writes the
  block after a yes. A new house rule, RUN-1 (SHOULD, mobile projects), asks for the script and the
  block; the doctor warns when the block is missing, and the dashboard shows the local
  environment. Launched on the iOS simulator and on a Galaxy S20 over USB (Intel Mac). Not tested: Expo Go on a phone, wireless debugging, Apple Silicon.
- **`run-local` does not rebuild what is already installed.** A second `android` or `ios` finds the
  app on the target and the native inputs unchanged since the last successful install (a
  fingerprint: `@expo/fingerprint` when the project has it, else a hash of dependencies, lockfiles,
  app config and tracked native folders), and only starts Metro and opens the app by its link. It
  says which path it took and why; `--rebuild` and `--no-build` force either way, a failed build
  never leaves a stale fingerprint, and `metro` starts only Metro (plus `adb reverse`).
- **Android, for people without a phone and with several.** With no phone connected it offers an
  emulator; with none created it offers to create one, shows that the system image is a 1–2 GB
  download and downloads only after a yes; it boots it in the background and waits for it.
  Several phones are listed with the choice remembered (`--device` overrides), `pair` walks through
  wireless debugging without keeping the address or code, and an emulator or a phone is never shut
  down without asking. When an install fails for lack of storage, it explains it and offers, each
  with its own yes, to uninstall the app and retry, to create a new emulator with an 8 GB data
  partition (`--new-avd`; an installed image is reused without a download), or to cold boot with
  `-wipe-data` (named, with the warning that it erases the emulator's apps and data); with `--yes` it
  stops and lists them. Not tested: the emulator itself and wireless debugging.
- **`run-local` asks what has a real choice, and keeps the test users at hand.**
  - With a phone connected and an emulator available, `android` asks "phone or emulator?" at a terminal
    (default: last time's, kept in `.local-dev/android_target_last`); `--phone` and `--emulator`, or
    `[local] android_target` (`ask`, the default; `auto`; `phone`; `emulator`) answer it, and with
    `--yes` or no terminal it takes the last choice and says how to change it.
  - Before launching it asks "Load the seed data?", recommending it when the database looks empty
    (best effort, through the compose service's `psql`) and saying so when it can't tell; the answer is
    the next default, `--seed` and `--no-seed` answer it, and `--yes` alone never seeds.
  - `users` prints the test accounts the project lists: `[local] users_file`, else `docs/test-users.md`,
    `docs/local-testing.md`, `docs/local-android-testing.md`, a README section (Test users, Demo
    accounts, Usuarios de prueba...), else the credential-looking lines of the last seed's log, as raw
    lines with their source (`--json` too, and in `status --json`). A short block is printed when a
    launch starts and after the seed. It reads only files of the project, never `.env`, and writes
    nothing. The skill asks the same questions with the question tool and maps them to the flags.
- **`run-local` no longer mistakes another project's API for its own.** Something answering on the
  API port is reused only when its working directory or command line is this project's (or its
  compose project publishes the port). Otherwise it says who holds the port, and asks: stop it (only
  with a yes), start this project's API on the next free port (passed to the app through the API URL
  variable and kept in `.local-dev/api_port`), or cancel. With `--yes` or no terminal it takes the
  next free port when the API reads `PORT`, else exits 3 and explains; it never reuses or stops a
  foreign API, and an owner it can't determine counts as foreign. `status --json` has `api.owned`.
- **`run-local` keeps Metro alive when nobody is at a terminal.** Run from Claude, CI or the
  background, Expo read the end of its input and shut Metro down, leaving the app installed with no
  Metro. The command now gets an input that never ends (and Expo Go's one `y` with `--yes`), stopped
  with the command, and if Metro still ends by itself with no Ctrl+C the script says so and exits 1
  with the log, instead of calling it a normal stop.
- **`users` takes the accounts table, not every line that mentions an email or a password.** It finds
  the largest run of consecutive lines with an email, adds the table header, the password sentence
  above it and a password note below it, drops env assignments, shell commands, links and install
  rows, cuts at 15 lines saying where the rest is, and when there is no table of two accounts it
  offers a guess from lines pairing a user with a password and says it is a guess.
- **Expo Go with `--yes`.** When Expo asks to install or update Expo Go on the simulator or phone
  (it downloads the app from Expo), `--yes` answers it and says so; without `--yes` at a terminal Expo
  asks as before. If that prompt is cancelled for lack of a terminal, the run fails with exit 3 and
  explains it, instead of looking like a stop.
- **iOS asks before a link opens the app.** On the simulator's fast path the script says that iOS
  asks "Open in <app>?" (tap Open) and opens the link. Launching the app first was tried on
  hardware: the dev launcher opens but does not reconnect to Metro by itself. Android has no such
  prompt.
- **`run-local` never waits on a menu nobody can answer.** With `--yes` it takes the remembered
  simulator, phone or emulator (else a booted simulator, else the first), says which and how to change
  it, and goes on (it never creates an emulator that way). Without `--yes` and without a terminal it
  gives up after 20 seconds (`RUN_LOCAL_ASK_TIMEOUT`) with exit 4 instead of blocking forever.
- **The rest of the environment.** `[local] services` (redis, mailpit...) start and stop with the
  database. The seed is detected and offered once, never run silently (`seed` runs it by name).
  The JDK follows React Native (17 from 0.73, 11 before) and Node follows `.nvmrc`, `.node-version`
  or `engines`; a Node from nvm is used for the run only and installing one needs a yes. yarn
  (classic and berry), bun, turborepo, nx and lerna are detected, and a root `dev:api`-style script
  is preferred.
- **Readable by Claude and by people.** `doctor --json`, `status [--json]` (what runs, and who holds
  each port), `logs [step]`, `clean` (lists what it would delete with sizes and asks per group;
  never touches what git tracks or anything outside the project), `--help` for every command,
  documented exit codes (3: only a person can fix it; 4: a question was declined), and the repair
  table is one block of data at the top of the script.
- Upgrading from 0.8.x: `/keelokit:harness-upgrade` brings the script. `profile.toml` is the
  project's, so a mobile project gets no `[local]` block from it: run `/keelokit:run-local` to
  detect and write one, or the doctor keeps warning (RUN-1).

- **Fixed (template): a generated mobile app no longer crashes at startup on a phone.** The shared
  translator used `Intl.PluralRules`, which Hermes (React Native's engine) does not have, so the app
  died with "undefined cannot be used as a constructor" on a simulator or phone while the tests and the
  web export passed. It now uses `Intl.PluralRules` when it exists and, otherwise, `one` for exactly 1
  and `other` for the rest (English and Spanish), with a test that removes `Intl.PluralRules`.
  `packages/shared/src` belongs to the product, so `harness-upgrade` does not bring it: an existing
  project applies the same change by hand (the new `pluralSelector` in `i18n.ts`). A locale with more
  plural categories still needs a polyfill or a library on native.

## 0.8.3 — 2026-10-03 — a description that says what sets Keelokit apart

- The plugin's description says what sets it apart: no agent calls its own code done, and every
  bug leaves a check.

## 0.8.2 — 2026-10-03 — new projects pass their audit, and a dashboard that puts first what comes first

- **New projects pass `verify` again.** Three high advisories with no fixed version upstream
  (in Expo, Jest and Astro dependencies) were failing every new project's dependency audit. The
  audit (`.keelokit/bin/audit.py`, in `verify` and CI) now fails on advisories that have a fix and
  lists the ones that don't yet; they start failing once upstream ships one. `harness-upgrade`
  brings it to existing projects.
- The dashboard's next step puts first what comes first: a blocking question before approving the
  context, and harness errors before any stage once the harness is in place (LOG-303).
- A bug bash under way shows on the dashboard and the report as running, with its findings so far,
  before its report exists (UX-5).
- Doctor keeps warning about a done story that touches a critical area without `integrity`; it used
  to go silent once the story merged (LOG-304).
- Document links in the report no longer sit inside the row that opens them, and each says which
  file it opens to a screen reader (A11Y-4).
- The guard's message for deleting or touching an `.env` file says that, not "don't write" (LOG-3).
- Two runs of `scripts/test-template.sh` on one machine take turns installing browsers (PKG-3).

## 0.8.1 — 2026-09-28 — a stricter guard, safer links and workflows, and accessibility fixes

- **Security:** the guard knows more kinds of keys (npm, GitLab, JWT, Azure storage) and catches a
  key split across two edits. Before a commit, it now scans each staged file whole, so a key split
  across two commits is also caught (SEC-1). `harness-upgrade` brings the new guard.
- **Security:** a link in a project document can't point outside the project in the dashboard or the
  report: `/etc/passwd` or a `../..` chain shows as plain text (SEC-4).
- **Security:** the bug bash workflow passes to its agents, marked as data and never as
  instructions, everything the repository says and every finding earlier agents wrote (SEC-5).
- The README says plainly what opening a repo with Keelokit on means: the plugin's hooks run the
  project's own `.keelokit/bin` code, so open only repos whose `.keelokit/` you trust (SEC-3). It
  also says the dashboard's link is saved in `.keelokit/state.toml` (SEC-6).
- The report writes dates in its language: "28 sep 2026" or "Sep 28, 2026" (I18N-5).
- Keyboard focus is visible everywhere on the dashboard and the report, including the blue band
  (A11Y-102). A screen reader announces "Copied" when you copy a command from the report (A11Y-6).
- Fixed: security reviews and bug bashes write their scope under a `## Scope` heading, where the
  dashboard reads the report's commit (DOC-203). `harness-upgrade` names every harness file the
  project keeps, `profile.toml` and `critical.toml` included (DOC-102). The plugin describes itself
  with one sentence in both manifests (CPY-4). The report's review pill uses a palette colour (UI-3).

## 0.8.0 — 2026-09-28 — a live dashboard, a report to share, the plugin ready to install

- **A lighter, live dashboard, built to spend as few tokens as possible.** `/keelokit:project-dashboard`
  is now the page you work from: where the project is, the next step and its command to copy, what
  waits for you (approvals and the decisions bug bashes and security reviews left, with the
  recommended option), the development waves with every story linked to its file, health and
  environments, links to the project's documents. It is published once as a shell with its design
  and kept current through the artifact's database: a refresh writes one small data document from
  a file, so the page never goes through the chat again — a refresh costs a small fraction of the
  tokens a full page did (the shell is about 20 KB, published once; the data about 8 KB, written
  without passing through the conversation) — and an open page updates by itself, keeping what you
  had open. Where the session has no database, the same page is published whole.
- **Status report to share or export:** `/keelokit:project-report` generates the complete,
  read-only page — every stage with its documents, bug bashes and security reviews with their
  findings, environments, decisions and history — as an Artifact you can share or a standalone
  HTML file. It has no buttons that send requests: it's for reading.
- **Every release carries the plugin ready to install:** `keelokit-plugin.zip`, attached to its
  GitHub Release, with the manifest at the zip's root and only the plugin inside (skills, agents,
  hooks, references and the project template — not the repository's CI, tests or scripts). Upload
  it in Claude (*Customize → Plugins → Upload*). The README and keelokit.com link to the latest
  one. *Source code (zip)* stays the whole repository, not the file to upload.
- **The bug bash runs as a workflow** where Claude Code can run them: `check-bugbash` starts
  `keelokit:check-bugbash-flow`, which fixes the procedure's shape in code — lenses from the
  profile at most four at a time, every finding reproduced by an independent skeptic (two for
  P0/P1), a completeness critic that sends more rounds while it finds gaps, merge by root cause,
  fixes one at a time each checked by an agent that didn't write it (undone if rejected), and the
  report. Its work stays out of the conversation, `/workflows` shows it live, and a run cut short
  resumes. Without workflows the skill runs the same steps as before.
- Finding prefixes for developer-facing lenses: `DX`, `DOC`, `PKG`.
- Fixed (INT-1): without `main` or `origin/main` the doctor and the dashboard took HEAD for main, so a
  pull request's own `Story:` trailers counted as done in CI and `doctor --scope` and `pnpm mutation`
  saw nothing changed. Now nothing counts as done and the doctor reports it, `--scope` exits 2 and
  `--critical --changed` takes every critical file. The generated CI's `checks` job fetches full
  history (`fetch-depth: 0`) so the doctor sees `origin/main`; `harness-upgrade` brings it.
- Fixed (LOG-4): the guard blocked `git commit -uno` (and any short flag with an n in it) as
  `commit -n`, and let through hook bypasses and force-pushes git accepts in other spellings:
  `--no-veri`/`--no-verif`, git's own options before the subcommand (`git -C dir commit -n`,
  `git -C dir push -f`, `git --config-env=core.hooksPath=… commit`), `core.hookspath` in any case,
  and `git push -uf`/`-vf`/`--mirror`. It now reads git's option grammar: n (or push's f) counts
  only as an option letter of a bundle, not as another option's value, `-n` after `--` is a path,
  and every prefix git accepts for `--no-verify` and `--mirror` is blocked (`--no-verify-signatures`
  and `--force-with-lease` pass). Already in 0.7.1; `harness-upgrade` brings the new guard.
- Fixed (DX-6): the guard exited 0 without a word when called with a mode it doesn't know, and
  crashed with exit 1 on hook input it couldn't read (empty or non-JSON stdin, JSON nested past
  Python's recursion limit, a `tool_input` that isn't an object), which Claude Code doesn't block
  on. Now both block (exit 2) and say why, as does any check that fails, so the guard ends in
  exactly 0 or 2. Already in 0.7.1; `harness-upgrade` brings the new guard.
- Fixed (DX-7): without python3 only the SessionStart hook said so; the PreToolUse hook failed on
  every call with a bare `exec: python3: not found` (exit 127) and the git pre-commit hook stopped
  the commit with the same unexplained error. Now PreToolUse turns off with Keelokit's message, as
  SessionStart does, and pre-commit stops the commit saying python3 is missing. Already in 0.7.1;
  `claude plugin update` brings the hook and `harness-upgrade` the new `.githooks/pre-commit`.
- Fixed (INT-2, LOG-2): a hand-edited `.keelokit/state.toml` that wasn't valid TOML, or an exception
  whose `expires` wasn't a date, crashed the doctor with a traceback in every mode, the SessionStart
  `--brief` included; so did a value of the wrong kind in any file it reads (`wave = "1"`,
  `gates = "…"`, a number or a date where a list goes), and a string where a list goes
  (`traits = "ui"`, `paths = "src"`) was read letter by letter. It also crashed on any file it reads
  saved in another encoding than UTF-8 (a `state.toml` or a story saved as Latin-1) or turned into a
  directory, an enforcer pointing at a directory (`test:apps/web`, `file:apps#x`) or an absolute
  glob (`test:/tmp/*`), and a critical area outside the repo (`paths = ["/etc/hostname"]` crashed
  `--critical`); an absolute or `..` path in an enforcer or `when` was looked up outside the repo.
  Now each is an ERROR naming the file, the key or the path, the value or entry is left out,
  `--brief` still prints its summary and `--ci` exits 1. Already in 0.7.1; `harness-upgrade` brings
  the new doctor.
- Fixed (DX-8): `doctor.py --scope` with no story id printed `No story  in backlog/stories` and
  exited 1; now it prints its usage and exits 2, as does an unknown mode or a stray argument.
- Fixed (CPY-1): the doctor's fix-it lines named commands the repo might not have: `--brief` ended
  with "run `pnpm doctor`" and a missing git hook said "run pnpm install", even in an adopted repo
  with no package.json. Worse, pnpm has its own `doctor` command, so that line never ran Keelokit's
  doctor in a generated project either: it printed nothing and exited 0. The doctor now says
  `python3 .keelokit/bin/doctor.py`, and for a missing hook names the repo's own install step (its
  package manager, when a package.json script sets the hooks up), the hooks path when the repo
  ships the hook, or what to add; the guard's `core.hooksPath` block says to ask a human. The docs
  and skills say `pnpm run doctor` (generated projects) or `python3 .keelokit/bin/doctor.py`.
  Already in 0.7.1; `harness-upgrade` brings the new doctor, guard and harness docs. Files the
  product owns keep the old wording: `README.md`, `docs/escapes.md`, `backlog/README.md`,
  `.keelokit/exceptions.toml`, `.keelokit/critical.toml`, `.keelokit/rules.local.toml` and, if you
  kept the example, `packages/shared/src/allocate.test.ts`. Find them with
  `git grep -n 'pnpm doctor'` and say `pnpm run doctor` (or `python3 .keelokit/bin/doctor.py`).
- Fixed (NFR-1): the doctor compared every pair of pending stories to find wave clashes, and
  searched every test title once per done story, so a backlog of a few thousand stories slowed
  every mode, the SessionStart `--brief` and the dashboard included (2000 stories in one wave: 8 s).
  It now indexes each wave's paths and critical areas and reads the test titles once: 2000 stories
  take 0.2 s. The dashboard also grouped its stories by scanning the whole backlog once per wave,
  per epic and per bug bash run (8000 stories in one-story waves: 6.8 s); it now groups them in one
  pass (2 s, most of it the doctor). Same findings and the same page as before. Already in 0.7.1;
  `harness-upgrade` brings the new doctor, and `claude plugin update` the new dashboard.
- Fixed (LOG-202): the doctor read a `ci:<job>` enforcer in one spelling only. A workflow whose jobs
  weren't indented by exactly two spaces had every job reported as missing; a job switched off with
  `if: false` (or `if: ${{ false }}`) and one with `continue-on-error: ${{ true }}` (or `True`,
  `'true'`, `"${{ true }}"`) passed as alive; and a two-space key outside `jobs:` (`push:` under
  `on:`) was taken for a job. It now reads jobs only under `jobs:`, at the indent the file uses,
  flags a job that never runs, and reads `true`/`false` in any case, bare or as `${{ true }}`, each
  unquoted or in single or double quotes. The guard blocks `continue-on-error` in the same
  spellings. A computed expression (`${{ 0 }}`, `${{ !true }}`) is still read as not constant. Already in 0.7.1; `harness-upgrade` brings the new
  doctor and guard. A job with `if: false` that enforces a rule is now an ERROR: remove the `if:` or
  register an exception with /keelokit:check-health.
- Fixed (LOG-207, LOG-208): the doctor took a `git-hook:<name>` enforcer as alive when any file of
  that name existed in the hooks path or in `.husky/`, whatever `core.hooksPath` said. An empty or
  non-executable hook, which git never runs or which checks nothing, a stray `.husky/<name>` while
  the hooks path points elsewhere or isn't set, and husky v9 (`core.hooksPath .husky/_`) before its
  install, or with `.husky/<name>` missing, all passed. It now looks only where git runs hooks
  (`core.hooksPath`, else the `.git/hooks` that linked worktrees share, which it used to miss) and
  asks for a non-empty, executable file, plus `.husky/<name>` under husky v9. Already in 0.7.1;
  `harness-upgrade` brings the new doctor. A hook it now reports is one git doesn't run: make it
  executable, install it (`core.hooksPath`, or the package manager's install for husky), or map or
  except the rule with /keelokit:check-health.
- Fixed (LOG-302): `pnpm verify` compared the root manifests with origin/main through `git diff`,
  which sees tracked files only, so a `pnpm-lock.yaml` git didn't track (a first commit made before
  `pnpm install`) read as unchanged and verify checked only the affected packages, while the
  lockfile never reached origin. pnpm's `[origin/main]` filter has the same blind spot, so a new file
  not yet added to git left its package out. Now an untracked root manifest runs everything and
  names the file, and every other untracked file adds its package (and its dependents), in one
  pass that starts no process per file, so a `.venv` or generated tree doesn't slow every push.
  `project-new` commits everything after `pnpm install`. Already in 0.7.1; `harness-upgrade` brings
  the new `scripts/verify.sh`.
- Fixed (INT-202): the doctor reported an ERROR for every `.md` under `backlog/stories/` without
  `+++` front matter, so an adopted repo that already kept its own tickets or a README there failed
  `doctor --ci` over files Keelokit never wrote, while the dashboard skipped them without a word.
  A file whose first line isn't `+++` is now not a story: a warning names it and both leave it out.
  One that opens with `+++` is still a story, and an ERROR when its front matter doesn't parse;
  front matter that closes at the end of the file now parses, as it does in the dashboard, and
  `doctor --scope <ID>` says why it found no story. Already in 0.7.1; `harness-upgrade` brings the
  new doctor.
- Fixed (DOC-1): `rules.toml` lists the guard as an enforcer of REL-1 (production only from a
  tag), but the guard never named REL-1: its docstring left it out and its production-deploy block
  cited only AGENT-1. That block now cites `AGENT-1/REL-1` and says production goes out from a
  `vX.Y.Z` tag through CI, and the docstring lists REL-1. Already in 0.7.1; `harness-upgrade`
  brings the new guard.
- Fixed (PKG-101): the generated Release workflow's check that `CHANGELOG.md` has the tag's entry
  matched the version as a prefix, so tagging `v0.7.1` passed with only a `## 0.7.10` (or
  `## 0.7.1-rc.1`) entry and went on to the production deploy. It now needs the heading
  `/keelokit:ship-release` writes, `## X.Y.Z — <date>`, as Keelokit's own release does; an entry
  written by hand without ` — <date>` no longer counts. Already in 0.7.0; `harness-upgrade` brings
  the new `.github/workflows/release.yml`.
- Fixed (DX-4, DX-5): a product name starting with a digit ("3D Store") stopped `project-new` and
  `project-adopt` at copier with a traceback, because the slug derived from it started with a
  digit, which copier's own check rejects; accented letters became dashes ("Peña" → `pe-a`). The
  slug now folds accents (`pena`, `strasse`, `lodz`) and puts `app-` in front of a digit or of a
  name with no Latin letters (`app-3d-store`), and `project-new` lets copier derive it. Already in
  0.7.1; affects new projects only (an existing project keeps its slug).
- Fixed (DX-2, NFR-3): the dashboard drew a full "new product" page for a `--root` that doesn't
  exist (or is a file), and crashed with a traceback when it couldn't write its page (a read-only
  checkout, a folder where the page goes). Now the first exits 2 and the second 1, each with one
  line naming the path and, for a write, pointing at `--out` or `--json`. Already in 0.7.1.
- Fixed (CPY-6): the dashboard had no singular, so a count of one read "1 exceptions recorded",
  "Of 1 rules", "1 open questions" or "1 historias" (and the same for errors, stories, waves,
  epics, steps and environments). Every count now agrees with its number, in English and Spanish.
  Already in 0.7.1.
- Fixed (I18N-1): a Spanish dashboard spliced the doctor's English into its own sentences: profile
  drift read "El perfil del proyecto quedó desactualizado: the repo shows `web` (apps/web) but the
  profile doesn't list it", and the health block showed the doctor's output as if it were the
  page's text. The page now reads the drift back into the trait and the path and says it in its
  own language, and the health block quotes the doctor's output as a log, under a caption that says
  it is in English (and marked `lang="en"` for screen readers). Already in 0.7.0;
  `claude plugin update` brings the new dashboard.
- Fixed (I18N-2): the dashboard found what it reads in the documents only by their English names,
  so a PRD written in Spanish showed "0 métricas · 0 en el alcance · 0 afuera" and no metrics or
  scope blocks, a Spanish bug bash or security report lost its pending decisions (and its "Decide"
  button) and could show a sha from the wrong section, a decision record with `Estado: Aceptada`
  (or `## Estado`) showed no status, and a `docs/stack.md` that says `Aplicaciones:` showed no apps.
  Each one is now found by its name in English or Spanish (`Métricas de éxito`, `Alcance`,
  `Dentro`, `Afuera`/`Fuera`, `Decisiones pendientes`, `Estado`, `Aplicaciones`), whatever the
  page's language, ignoring case and accents. A heading has to match whole words, so a
  `**Integrations:**` list inside Scope no longer counts as in scope, and a bold sub-label inside
  In or Out (`**Buyers**`) keeps its bullets there. Already in 0.7.1; `claude plugin update` brings
  the new dashboard.
- Fixed (UX-1): before a backlog existed (an adopted repo at intake, a new project before its
  stories, or every gate approved with no stories yet), the dashboard's "N harness errors to review"
  item and its "fix the harness" next step linked to the Build section, which the page only draws
  once there are stories, so the link went nowhere. The doctor's output now has its own Harness
  health section until there is a backlog (inside Build after that), and both links open it. In an
  adopted repo, the decisions card's ADRs linked to a Stack stage only new projects have; they now
  open their file. Already in 0.7.0; `claude plugin update` brings the new dashboard.
- Fixed (UX-2): the dashboard's "Build wave N in parallel" button sent `/keelokit:build-story` with
  only a count, which build-story spends on the first wave with ready stories, so with two waves
  ready the wave 2 button built wave 1; the next step's hint had the same count. Both now send the
  wave's stories by id (`/keelokit:build-story AUTH-002 AUTH-003`), and `build-story` takes several
  ids of one wave and builds exactly those in parallel. Already in 0.7.0; `claude plugin update`
  brings the new dashboard and skill.
- Fixed (UI-1): on a phone (320 px) a long story id, a blocked story's "Waits for …", the project
  name or a long word in a title, command or value pushed the dashboard and the report sideways, and
  the report's short facts squeezed their value to nothing. Every text now wraps inside its box, at
  any width. Already in 0.6.0; `claude plugin update` brings the new dashboard.
- Fixed (UI-2): in the report's backlog, with the view switched to "by epic", a link to a story
  landed on its hidden "by wave" copy and nothing opened. A link to a story now opens it in the view
  showing, and switches views when it points into the other. Already in 0.6.0.
- Fixed (A11Y-2): in the light theme the dashboard's secondary text, its "Not started" and review
  pills and its MUST tags were below WCAG AA contrast (3.5–4.3:1), "Not started" in dark too, and in
  both themes the eyebrows, stage numbers and labels on the blue band and its in-progress pill
  (2.6–4.0:1). All of it now reaches 4.5:1. Already in 0.6.0; `claude plugin update` brings the fix.

## 0.7.1 — 2026-09-27

- The plugin uploads to claude.ai (Customize → Plugins → Upload): the template's file names no
  longer carry Copier conditions like `{% if 'api' in apps %}` — claude.ai rejects paths with `{`,
  `%`, `'` or spaces. The conditions moved to `_exclude` in `copier.yml`; generated projects and
  `harness-upgrade` are unchanged. A test keeps every path in the repo plain.
- claude.ai's upload also rejects skill descriptions with anything that looks like a tag:
  `project-new`'s said "quiero construir <idea>". A test keeps descriptions plain.

## 0.7.0 — 2026-09-27 — ship it

- **The project's profile** (`.keelokit/profile.toml`): what the project is (`kind`: web product,
  mobile app, API service, library, CLI, plugin, static site) and its `traits` (UI, web, mobile,
  API, database, hosted, languages, personal data, payments, developer-facing). Diagnosed, not
  assumed: `project-new` generates only what the product needs and doesn't scaffold apps for a
  library, CLI or plugin; `project-adopt` reads it from the code. House rules declare what they
  `needs` and the doctor applies only those that fit — a plugin isn't held to UI, database or
  deploy rules. It keeps up as the project grows: `plan-intake` and `build-story` update it, and
  the doctor warns when the repo shows something it doesn't list (a first migration, a new app, a
  deploy config). The bug bash picks its lenses from it — data model, contracts and screens for a
  product; developer experience, docs and packaging (three new dimensions: `dx`, `docs`,
  `packaging`) for something developers use — and `check-security`, `ship-setup`, `ship-release`
  and the dashboard follow it too.
- **`/keelokit:ship-release`**: versions of the product. Picks the next semver from what landed,
  writes release notes users understand (each line tied to its story or finding), tags `vX.Y.Z`
  on `main` after the user's yes, and follows the deploy. New house rule **REL-1**: production
  only runs a tag on `main` with its `CHANGELOG.md` entry, after a person approves the
  `production` environment in GitHub. The template gains `.github/workflows/release.yml` (checks
  the tag and the notes, then deploys the API to Fly.io behind that approval) and `CHANGELOG.md`.
- **`/keelokit:ship-setup`**: staging and production for people who have never deployed.
  Writes `docs/deploy.md` with a checklist per environment, does what needs none of the user's
  credentials (Fly.io apps and config, GitHub environments with production approval, deploy
  tokens piped into GitHub secrets), walks the user through the rest, and verifies each step.
- **`/keelokit:check-security`**: security and privacy in depth — a map of the personal data
  (`docs/privacy/data-map.md`), the privacy law of each market, a threat model of the critical
  journeys, dependency, image and staging (OWASP ZAP) scans, and checks for personal data in logs,
  export and deletion, retention and encryption. Report in `docs/security/<date>/report.md`.
- **Built with Keelokit ♥**: projects carry a small credit by default — a badge in the README and
  a line at the foot of the public site (`visible`), just the badge and an invisible generator tag
  (`quiet`), or nothing (`off`). It's never asked up front and never touches the app's screens;
  the dashboard's footer shows the level and changes it. Adopted repos start without it.
- **`/keelokit:harness-upgrade`** (was `ship-upgrade`): the same skill, named for what it does —
  maintenance of the harness, not of the app.
- The dashboard adds **Environments** (each one's checklist from `docs/deploy.md`), **Security and
  privacy** (each review's findings, pending decisions and the stories it created), **What we
  found** for adopted repos (the stack, CI and hosting `project-adopt` detected, and how the house
  rules map onto the repo), and a notice when the project's harness is older than the plugin.

### Upgrading from 0.6.x

- `/keelokit:ship-upgrade` is now `/keelokit:harness-upgrade`; run it to bring REL-1, the release
  workflow and `CHANGELOG.md` into the project.
- `/keelokit:harness-upgrade` adds `.keelokit/profile.toml` from the project's apps; add
  `personal-data` or `payments` to its `traits` if they apply (`/keelokit:check-health` helps).
- REL-1's deploy job uses the GitHub environment `production`: give it required reviewers and its
  own `FLY_API_TOKEN` (the production app's deploy token). `/keelokit:ship-setup` does both.

## 0.6.0 — 2026-09-27 — the dashboard

- **Commands grouped by area.** Every skill now carries a prefix, so the `/keelokit:` menu lists
  them together: `project-new` (was `kickstart`), `project-adopt` (`adopt`), `project-dashboard`
  (new), `plan-intake` (`intake`), `plan-backlog` (`backlog`), `build-story` (`build`),
  `check-bugbash` (`bugbash`), `check-health` (`doctor`), `ship-upgrade` (`upgrade`). `/keelokit`
  stays the entry point, and asking in words ("kickstart a new product", "build the next
  story") still reaches the right skill.
- **Dashboard** (`/keelokit:project-dashboard`): one branded page, in the user's language, with every
  stage of project-new or project-adopt, its status and approval date, and — at the stage waiting for
  approval — what to check, with the documents rendered inline: context and open gaps, the PRD's
  scope and metrics, the stack, the backlog by development wave and by epic. It shows what waits
  for the user, the next step with a command to copy, and the difference between building one
  story at a time and several in parallel. It is rebuilt from the repo every time, so a paused
  run shows where it stopped. Published as an Artifact when the session can, otherwise a local
  HTML file; its look is fixed in `skills/project-dashboard/references/design.md`.
- project-new, project-adopt, plan-backlog and build-story refresh the dashboard at every gate, never ask for an
  approval without showing what it covers, explain each term of art (PRD, stack, epic, story,
  development wave, worktree) the first time it comes up, and say "olas de desarrollo" in Spanish.
- project-new writes `docs/stack.md` (the apps chosen and why) at the stack gate.
- **Run decisions, taken once**: at the start, project-new and project-adopt ask for the run mode —
  *stage by stage* or *automatic* (goes on alone and stops only where a person is required: the
  interview and blocking gaps, the PRD, a stack deviation, accounts, and what the execution
  protocol reserves for the human) — and for how stories are built (one at a time or up to N in
  parallel). Both live in `[run]` in `.keelokit/state.toml`; no skill asks again or changes them
  on its own. Automatic approvals are recorded as `"<date> auto"` and shown on the dashboard.
- The dashboard shows the project type (greenfield or brownfield) and every decision taken (run
  and build mode, apps, decision records), a **Bug bashes** section (each run's findings, what was
  fixed, the check it left, pending decisions and the stories it fed into the backlog, traced by
  a new optional story field `origin`) and a **History** of stories, bug bashes and approvals.
- **Ask Claude** on the dashboard: action buttons (approve, ask for changes, answer a gap, build
  a story or a wave, run a bug bash, add a feature…) fill a box that can be sent to the Claude
  session watching the page, or copied into any chat.
- A light/dark theme button (an icon) in the dashboard's top bar (remembered per viewer), and the page
  follows `[dashboard] lang` (`es`, `es-AR`, `Español`… all work) and marks its language.
- The dashboard takes the look of keelokit.com (Cormorant Garamond, Karla, Fragment Mono; the
  foam and sea palette) and opens only what matters now: the stage in progress, the wave with
  work left; everything else collapses to a one-line summary.

### Upgrading from 0.5.x

- Use the new command names; the old ones no longer exist. `/keelokit:ship-upgrade` (the old
  `/keelokit:upgrade`) brings the project's `AGENTS.md` and harness files to the new names.
- `.keelokit/state.toml` may gain `[run]` and `[dashboard]` tables; the gate keys (`intake`,
  `product`, `stack`, `skeleton`, `adopt`, `backlog`) don't change.

## 0.5.0 — 2026-09-27 — bugs come in classes

Aimed at the kinds of bug that kept reaching bug bashes: races on limits, side effects sent
twice, totals that don't add up, parallel stories colliding in shared code, E2E green against a
mocked API, text that promises what the code doesn't do, and suites that can't fail.

- **Invariants** with ids and classes in `docs/context/domain.md` (`[INV-001] … — class: limit`),
  a catalogue of classes and the test each calls for (`references/invariants.md`), stories that
  list the invariants they keep, and the `integrity` dimension. INV-1: doctor fails when a done
  story's invariant has no active test citing it.
- **Critical areas** in `.keelokit/critical.toml`: a story touching one declares `integrity`, is
  built in full mode, and never shares a wave with another story of the same area (CRIT-1).
- **Mutation testing** of critical code: `pnpm mutation` (Stryker, command runner) and a CI job
  that fails under `mutation_break` (MUT-1). `scripts/test-template.sh` proves a suite that can't
  fail is rejected.
- **Real-stack E2E**: `e2e/stack/` journeys against the real API and PostgreSQL, in `pnpm verify`
  and a new CI job `e2e-stack`; lint forbids network mocks there (E2E-2).
- **Breaker** agent: attacks each story's branch before landing (double submits, N parallel
  requests, replays, other tenants, window edges, copy promises), and the combination with main
  when main moved during the story (REVIEW-1). The reviewer now runs in light mode too, checks
  invariants and copy promises (COPY-1), and runs `doctor --scope`.
- **Acceptance tests stay the verifier's**: `doctor --scope` fails when a story's acceptance tests
  change outside a `test(<ID>): …` commit (VERIFY-2).
- **Escape log** `docs/escapes.md`: every bug that got past a story's tests, found in build or in
  a bug bash, with the check it left for its class (ESC-1).
- Template: `allocate()` in `packages/shared` with property tests (fast-check) as the example of a
  critical rule, and `race()` in `apps/api/src/testing` for concurrency tests.
- Mobile `e2e` exports with `--clear`: Metro reused the previous export's `EXPO_PUBLIC_API_URL`,
  so a hermetic run after a real-stack one (or the reverse) called the wrong API.
- Intake asks where amounts move, what must happen once, which limits two people could pass, and
  whose data could leak; backlog proposes critical areas; bug bash gets an `integrity` lens.

### Upgrading from 0.4.x

`copier update` brings the rules, CI, scripts and the new product files (`critical.toml`,
`docs/escapes.md`, `allocate.ts`, `race.ts`, the `e2e/stack/` specs). The product's own
`package.json` files are never rewritten, so add by hand:

1. `pnpm --filter ./packages/shared add -D fast-check` (and `--filter ./apps/api` if you have it).
2. With an API and a web app, in `apps/web/package.json`:
   `"e2e:stack": "pnpm --dir ../api build && VITE_API_URL=http://localhost:${E2E_API_PORT:-3100} vite build && playwright test -c playwright.stack.config.ts"`
3. With an API and a mobile app, in `apps/mobile/package.json`: add `--clear` to `expo export`
   in the `e2e` script (Metro kept the previous export's `EXPO_PUBLIC_API_URL`), and add:
   `"e2e:stack": "pnpm --dir ../api build && EXPO_PUBLIC_API_URL=http://localhost:${E2E_API_PORT:-3100} expo export --platform web --clear && playwright test -c playwright.stack.config.ts"`
4. Write the product's invariants in `docs/context/domain.md` and its critical areas in
   `.keelokit/critical.toml`, or delete the example area if you drop `allocate.ts`.
5. `pnpm install && pnpm verify --all && pnpm mutation --all`.

## 0.4.2 — 2026-09-27

- Plugin icon at `.claude-plugin/icon.svg` for the Claude plugin directory.
- `references/dimensions.md`: the API bug-bash lens is worded as a plain request per role, so the
  directory's lint no longer reads it as a shell pattern.

## 0.4.1 — 2026-09-26

- E2E browsers install one app at a time, in generated projects' CI and in Keelokit's own:
  parallel installs collided on Ubuntu's package lock when a project had both web and mobile.

## 0.4.0 — 2026-09-26 — first public version

- `/keelokit:kickstart`: intake → PRD → stack → a generated pnpm monorepo (NestJS + Prisma, Vite +
  React, Expo, Astro, shared contracts and design tokens) with CI and git hooks → first backlog.
- `/keelokit:adopt`: the harness on an existing repo — only `.keelokit/`, house rules mapped to the
  checks the repo already has, dated exceptions for the rest.
- `/keelokit:intake`, `/keelokit:backlog`, `/keelokit:build` (verifier writes the acceptance tests first,
  builder, cold reviewer, verification in the running app; `--light` for small changes),
  `/keelokit:bugbash`, `/keelokit:doctor`, `/keelokit:upgrade`, `/keelokit`.
- House rules where each rule points to what checks it; `doctor` checks those checks are alive,
  that story status comes from `Story:` trailers on `main`, and that every scenario of a done
  story is cited by an active test.
- One guard for Claude Code and git's pre-commit: secrets, `.env` files, applied migrations,
  bypassing hooks, silencing tests, production deploys.
- Unit tests for the guard and doctor; `scripts/test-template.sh` and CI generate projects and run
  their full checks.
