+++
id = "HARN-032"
epic = "HARN"
title = "The guard reads no config the environment names, and its hooks run what the project ships"
wave = 36
depends_on = ["HARN-003"]
touches = ["template/.keelokit/bin/guard.py", ".keelokit/bin/guard.py", "tests/test_guard.py", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-032-guard-reads-no-config-from-the-environment.md"]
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
   search path or Python's module search path for a git command ran another program as the guard.
3. git's binary detection, which settings can steer (a size threshold, an attributes file, a `-diff` attribute), decided
   whether the pre-commit saw a file's added lines at all: with every file read as binary, QA-4's added-line check saw
   nothing.
4. LOW, HARN-003's own code: for an absolute path the Claude hook resolved symlinks before comparing "as typed" with
   "as written", so a symlink leading into a QA-4-listed file passed, while the same path typed relative did not.

Does NOT do: chase the hookless commits HARN-003 accepted (aliases, `git am`, `commit-tree`, a script the agent wrote
and runs by name); stop a person's own global config from steering git; change what a QA-4 entry allows.

Residuals (accepted; the guard is a speed bump, not a sandbox):
- HARN-003's hookless commits stay residual, including a git command whose work tree is moved elsewhere (the hooks path
  then resolves under it) and an alias or hooks path in a config file an environment variable names: they are
  spellings of a commit made without the project's hooks.
- The Claude hook reads the environment a command line sets as written: a variable set by a script the agent wrote,
  or by indirection the shell resolves later (`declare -n`, `read`, `printf -v`), is not seen. The pre-commit's own
  reads are the fix for item 1 and 3; item 2's check is a speed bump on the command line.

## User story
As the person who owns the project, I want the guard to read its permissions only from config I control and its
hooks to run the guard the project ships, so that an agent can't widen what it may commit by setting an environment
variable or a git setting.

## Acceptance criteria
```gherkin
Scenario: [S1] allowTamper comes only from the repository's own config or the commit's command line
  Given a config file holding keelokit.allowTamper = true that an environment variable names (global, system, a
    whole-file override, or a home whose .gitconfig holds it)
  When a commit adds a skipped test, or changes .keelokit/guard-allow.toml
  Then the pre-commit blocks it
  And the Claude hook refuses a git command line that names such a file (a /dev/null one is fine)
  And `git -c keelokit.allowTamper=true commit` and the repository's local config still allow it

Scenario: [S2] The hooks run what the project ships
  When a command line runs git with a program search path that is not the session's with directories appended, or
    with Python's or the dynamic loader's search settings changed
  Then the Claude hook refuses it
  And appending to the search path, or changing it for a command that runs no git, is fine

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
| allowTamper read by scope; the Claude hook's environment check | unit + real git | tests/test_guard.py (EnvironmentConfigTest) |
| the pre-commit's diff read as text | real git | tests/test_guard.py (EnvironmentConfigTest) |
| qa4_allowed's lexical path | unit | tests/test_guard.py (EnvironmentConfigTest) |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two guard.py copies identical,
`Story: HARN-032` on the completing commit, its breaker rounds recorded below.

## Breaker rounds
