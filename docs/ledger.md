# The ledger — design and plan (being built)

This is the design of the ledger and the plan to build it. Built so far: completing the trunk's history
(LEDGER-001, LEDGER-002), `ledger.py`'s states from git, its summary and `--json` (LEDGER-003), and the
corrections file with `backfill`, `correct`, a first `check` and the doctor's report of it (LEDGER-004), the
delegated review of corrections (LEDGER-015), and `show`, `next`, `--release` and every code of `check`
(LEDGER-005), and the doctor, the dashboard, `status.py` and the skills reading it (LEDGER-006), and the session start and every agreement pointing to it (LEDGER-007), and the CI snapshot, exact arrival times and the deploy branches (LEDGER-011); the decisions each took are in its story's addendum. The rest does not exist yet: [design.md](design.md)
describes Keelokit as it is. Each story in
`backlog/stories/LEDGER-*.md` cites the section of this file it implements; a story that needs
something this file does not say adds it here first.

The proposal and its premortem, in Spanish, are in the Claude doc *Registro de historias en Keelokit:
propuesta* (two tabs: the proposal, and the implementation plan this file mirrors).

## Why

On 2026-11-22 a coordinator in a project built with agents reported six trains as never shipped; one
had been on `main` since 2026-11-10. The facts were in git; the reading and the hand-kept board failed:

1. **A shallow clone.** Keelokit has the same failure today, silently. On this repo, with `main` at
   `a082db4`, `doctor.py --brief` says *16/20 done* with the full history (229 commits) and *3/20 done*
   on a `--depth 30` clone, with no error or warning. Cloud sessions clone shallow: this repo's clone in
   the session that measured it had 59 of 229 commits.
2. **States written by hand.** A board, `backlog/next.md` ("Where things stand after 0.8.3" while the
   repo is at 0.14.0): someone has to remember.
3. **No state per story outside `main`.** "In progress" is only visible on one machine (`status.py` reads
   worktrees); "delivered" is in Harbor's logbook; "in version 1.4" is rebuilt by hand in `ship-release`;
   "in production since" is nowhere. And only 20 of this repo's 229 commits on `main` carry `Story:`.

## The principle

A story's state is derived from facts, never declared by an agent. Keelokit already does this for one
state (INV-005: done iff a commit reachable from `main` carries `Story: <ID>`). The ledger extends it
to every state, keeps the *why* next to the *what*, and gives every session one command to ask.

`ledger.py` computes; it stores nothing a person or agent writes by hand. Hooks make sure the facts
exist. Harbor and Swarm feed it facts they already own, read-only. No GitHub Issues, Projects or API:
only git and the CI the project already has.

## Contracts

These are fixed before any story is built.

### Files

| File or ref | What it is | Owner |
|---|---|---|
| `.keelokit/bin/ledger.py` | The ledger. Python 3.11+, stdlib only. All hook logic lives here | Template (arrives with `harness-upgrade`) |
| `.githooks/prepare-commit-msg`, `.githooks/commit-msg` | Three-line wrappers that call `ledger.py hook prepare` and `ledger.py hook msg` | Template |
| `backlog/ledger-corrections.toml` | Approved corrections: old history and late attributions | Product (`_skip_if_exists` in `copier.yml`) |
| `.keelokit/ledger-corrections.proposed.toml` | What the backfill proposes, for review | Local, git-ignored |
| branch `keelokit/ledger` | The snapshot: `LEDGER.md`, `ledger.json`, `moves.toml` | The CI only |
| branches `deploy/staging`, `deploy/production` | Point at the commit deployed to each environment | The deploy job only |

### Configuration (`.keelokit/state.toml`; every key has a default)

```toml
[ledger]
stories = "backlog/stories/*.md"   # an adopted repo: e.g. "5-Roadmap/stories/*.md"
id_from = "front-matter"           # or "filename": the EPIC-NNN prefix of the file name
trunk = "main"                     # default: [harbor] trunk when present
since = "<sha>"                    # attribution is required from this commit on (the adoption commit)
enforce = "block"                  # block | warn: commit-msg, pre-push and CI follow it.
                                   # project-new and this repo: block; project-adopt: warn (see below)
no_story = ["harness", "docs", "release", "deps", "ci"]
stale_days = 7
history_seconds = 20               # the SessionStart hook's cap to complete the history
snapshot = "keelokit/ledger"       # "" turns the snapshot off
```

### Trailers

In the last paragraph of the message, as `git interpret-trailers` reads them.

| Trailer | Means | Written by |
|---|---|---|
| `Story: <ID>[, <ID>]` | Closes the story (as today). The commit has a body: what was decided and what was left out | The landing commit, in `build-story` |
| `Part-of: <ID>[, <ID>]` | Work of the story that does not close it | `prepare-commit-msg`, from `git config keelokit.story` |
| `No-story: <category>[ — <reason>]` | Work outside stories; the category is one of `[ledger] no_story` | Whoever commits; `commit-msg` requires one of the three |
| `Finding: <ID>` | Fixes a bug-bash or review finding | Whoever fixes it |
| `Convoy: <n>` | The merge commit of a Harbor convoy | `harbor.py convoy assemble` |
| `Swarm-Task: <id>` | Made by a swarm helper | The helper prompt, or the swarm runner |
| `Dropped: <ID>` | An abandoned attempt; the reason is the body | `ledger.py drop` |

- `<ID>` matches `[A-Z][A-Z0-9]*-[0-9]+` and exists among the configured stories.
- A `Story:` commit has a body: at least one line outside the subject and the trailers.
- A merge commit's trailers cover the commits it brings in: those reachable from its second parent and not
  from its first.
- A merge commit with no trailer of its own (GitHub's "Merge pull request #N from …", a sync of the trunk into a
  branch) is attributed when every non-merge commit it brings in — reachable from its non-first parents and not
  from its first — is attributed. A merge that brings nothing new is attributed. A merge that brings an
  unattributed commit is `UNATTRIBUTED`, and so is that commit.
- Git reads trailers only in the message's last paragraph: a `Story:`/`Part-of:` line in a paragraph of its own
  before `Co-Authored-By:` or `Claude-Session:` is not a trailer (`SQUASH_LOST_TRAILERS`). Put every trailer in
  the same final paragraph, with no blank line between them.
- `Claude-Session:`, which cloud sessions already add, links a commit to the session that made it.

### States

A story has one state: the most advanced one the facts prove. From lowest to highest:

| State | The fact that proves it | Source |
|---|---|---|
| `defined` | The story file is on the trunk | git |
| `ready` | Every `depends_on` is `on-trunk` or later | git |
| `in-progress` | Commits with `Part-of: <ID>` not on the trunk, on any `origin` branch whatever its name; or a Harbor worker holding the story | git, `harbor/log` |
| `delivered` | A Harbor vessel sealed on its exact head, with its convoy and state | `harbor/log` |
| `on-trunk` | A commit with `Story: <ID>` reachable from the trunk, or a correction row (shown as *reconstructed*) | git |
| `in-version` | The first `v*` tag that contains that commit; an `-rc.N` tag is a candidate | git |
| `in-staging`, `in-production` | `origin/deploy/staging` or `origin/deploy/production` contains the commit. A project without environments (library, plugin) stops at `in-version` | git |

- A revert of the `Story:` commit on the trunk (`This reverts commit <sha>.`) turns `on-trunk` back into
  `ready`, marked `reverted`.
- A state that depends on missing history is `unknown`, with the reason; never a lower state.
- `in-progress` with no new commit in `stale_days` carries the signal `stale` (a signal, not a state).
- Displayed in the language of `[dashboard] lang`.

### `ledger.py` commands

| Command | Does |
|---|---|
| `ledger.py` | The summary in at most 11 lines |
| `ledger.py show <ID> [--full\|--json]` | The story's card (`--json`: the record and the why as data, below): state, date (exact or approximate), commits with subject and `Claude-Session:`, version, environments, branches, the file and its *Addendum* headings, and the why: bodies of its `Story:`/`Part-of:` commits, rows of `docs/escapes.md` and findings of `docs/bugbash/` that name it or arrive through `Finding:`, attempts (`Dropped:`), corrections, convoy events. At most 60 lines without `--full`; paths, not long contents |
| `ledger.py next` | `ready` stories not `in-progress`, by wave and id |
| `ledger.py take <ID>` / `take --clear` | Sets or clears `git config --worktree keelokit.story` (see LEDGER-008); with Harbor, `harbor.py story take`/`release` first (LEDGER-013) |
| `ledger.py drop <ID> --motivo "…"` | Records an abandoned attempt (see LEDGER-008) |
| `ledger.py check [--ci] [--json]` | Every difference, with its code |
| `ledger.py --json` | Everything, for the dashboard, the coordinator, Harbor and the CI |
| `ledger.py --release vX.Y.Z [--tip]` | The stories that entered that version (`--tip`: what the trunk's tip would ship, before the tag exists; a close the version also reverts enters nothing, HARN-025); exit 1 when it ships risky work no valid round covers, an open story's (`RISKY_OPEN`) or a closed one's (`BREAKER_*`, `RISKY_AFTER_CLOSE`), or work naming no story (`RISKY_NO_STORY`): the release gate, HARN-027, "Risky work under an open story" |
| `ledger.py history --ensure` | Completes the trunk's history (SessionStart) |
| `ledger.py backfill --propose [--from FILE…]` / `backfill --accept` | Proposes correction rows / accepts them (a person only); with the breaker rule on the trunk, accepting also writes the rows' upkeep story (below) and says how a person closes it |
| `ledger.py upkeep harness-upgrade <from> <to>` | Writes a harness upgrade's upkeep story and prints its id (HARN-024, "Upkeep stories"); `harness-upgrade` runs it |
| `ledger.py correct <commit> --story <ID> --evidence "…"` | Proposes a late attribution |
| `ledger.py review --filter` / `backfill --accept --delegated <run>` / `review --reject-sample <run>` | The delegated review's mechanical filter / writing its approved rows / sending a run back (a person) |
| `ledger.py attribution <a>..<b> [--json]` | Whether every commit of a range is attributed, as `check` attributes it (Harbor's `convoy add` calls it; contract below) |
| `ledger.py hook prepare\|msg`, `ledger.py prepush` | The git hooks' logic |
| `ledger.py snapshot [--run ID] [--push BEFORE..AFTER]` / `snapshot --branch` | Writes the snapshot branch (the CI only; the time from `KEELOKIT_SNAPSHOT_AT`, the push event's) / prints its name, empty when off (the CI's gate) |
| `ledger.py deploy <staging\|production> <commit>` | Moves `deploy/<env>` to the deployed commit (the deploy jobs only, after a deploy that ran; backwards on a rollback) |

### `--json` (schema 1)

```json
{"schema": 1, "trunk": "main", "trunk_sha": "a082db4…", "history": "complete",
 "stories": [{"id": "UXC-113", "title": "…", "epic": "UXC", "wave": 3, "state": "in-version",
   "since": "2026-11-10T14:02:00Z", "since_exact": true, "commit": "a1b2c3d…", "convoy": 18,
   "version": "v1.15.0", "environments": {"staging": "…", "production": null},
   "reconstructed": false, "reverted": false, "branches": [], "attempts": [], "swarm": [], "signals": []}],
 "unattributed": {"since": "…", "commits": 0, "ratio": 0.0},
 "diffs": [{"level": "error", "code": "UNKNOWN_STORY", "detail": "…"}]}
```

`history` is `complete`, `snapshot:<sha>` or `incomplete`. New keys may be added; existing keys never
change meaning within schema 1.
LEDGER-013 added `harbor` (`logbook`: the logbook commit read or null, `skipped`, `error`) and, on each story,
`delivered` (null or `{convoy, convoy_state, branch, head}`) and `workers` (the active Harbor workers holding it).
LEDGER-014 added `swarm` (`error`) and fills each story's `swarm` list ("What the ledger reads of Swarm").
HARN-027 added `risky_open`: null when the history cannot say, else `[{id, path, commits, oldest, files}]`, the open
stories' risky work no round saw ("Risky work under an open story"); `show <ID> --json` has the story's commits as
`risky_open`.

### Exit codes and difference codes

Exit 0: no difference. 1: differences or a refusal. 2: the environment (no git, no trunk).

| Code | Level | Given by |
|---|---|---|
| `UNKNOWN_STORY`, `UNATTRIBUTED`, `BAD_CATEGORY`, `STORY_NO_BODY`, `SQUASH_LOST_TRAILERS` | error | `hook msg`, `prepush`, `check` |
| `CORRECTION_INVALID`, `CORRECTION_EDITED` | error | `check`, the doctor |
| `CORRECTION_UNCHECKED` (a partial clone lacks earlier versions of the corrections file, so append-only is checked in CI only) | warning | `check`, the doctor |
| `HISTORY_INCOMPLETE` | error in CI, warning in a session | every reader |
| `STALE_BRANCH`, `SNAPSHOT_BEHIND`, `DONE_TWICE`, `PENDING_REVIEW` | warning | `check` |
| `BREAKER_MISSING` (a risky story closed with no breaker round recorded; an upkeep story a decider's Decision closes with no round excepted, HARN-024), `BREAKER_CONFIG` (a `.keelokit/risky.toml` it cannot use: every closed story counts as risky) | error | `check` (a pull request too) |
| `RISKY_NO_STORY` (after the breaker rule's start, a commit, or a merge's own resolution, changes a risky path and names no story; a `No-story: release` commit touching only the release files excepted; a harness upgrade or an accepted correction names its upkeep story instead, HARN-024) | error | `check` (a pull request too) |
| `RISKY_AFTER_CLOSE` (after the breaker rule's start, a commit, or a merge's own resolution, changes a risky path under `Story:`/`Part-of:` of stories all closed by a live `Story:` commit of an earlier landing; commits the close reaches, commits the commit recording the resolved story's last round reaches, and reverts excepted) | error | `check` (a pull request too) |
| `BREAKER_STALE` (a risky commit of the story that does not come after its close — every minimal close reaches it, or it runs beside the close — is not reached by the head of its last clean round; a last round a person decided covers, besides its head's ancestry, what its first close after the decided round reaches, never a later re-close) | error | `check` (a pull request too) |
| `RISKY_OPEN` (after the breaker rule's start, risky commits of an open story, on the trunk or in what a pull request brings, that no clean round of the story reaches; with the story, its oldest such commit and how many, HARN-027) | warning (an error of `--release`) | `check` (a pull request too), the summary, `show`, `--release` |
| `BREAKER_UNRESOLVED` (the last round left findings with no person's Decision after it; the last round decides, past the cap too), `BREAKER_BAD_ENTRY` (a line under `## Breaker rounds` that is neither a round nor a Decision) | warning | `check` (a pull request too) |
| `MERGED_VIEW_BASE` (in a pull request, the checked-out HEAD is no merge into the trunk, so the pull request is judged against the merge base of HEAD and the trunk, not the commit GitHub merged it into) | warning | `check --ci` (a pull request) |
| `NO_STORY`, `STORY_TAKEN`, `STORY_ON_TRUNK`, `LEDGER_DIFF` | refusal | `harbor.py` (Harbor's plan) |
| `UNATTRIBUTED` | refusal | `swarm.py deliver` (Swarm's plan) |

### Breaker rounds (HARN-021)

A story is **risky** when its front matter says `risky = true`, when one of its `dimensions` is in
`.keelokit/risky.toml`'s `dimensions`, when one of its `touches` meets a glob of its `paths`, or when a trunk commit
of the story (`Story:` or `Part-of:`) changes such a path; `ledger.py risky <ID>` says whether and why. A risky story
closes only with its cold breaker rounds recorded in its file:

```
## Breaker rounds
- Round 1 · head <full sha> · 2 findings: ESC-312, ESC-313 · fixed in a1b2c3d, e4f5a6b
- Round 2 · head <full sha> · clean
- Decision · <person> · <YYYY-MM-DD> · <what was decided>      (when the last round left findings; or alone, on an upkeep story)
```

The last round decides, whatever its number (HARN-022): a clean last round resolves the story, past the cap too. A
last round with findings is `BREAKER_UNRESOLVED` until a later round is clean or a person's Decision follows it; its
detail says which comes next (below the cap: the next round; at or past it: a person). The cap is where the build
must stop and ask. A touch that names a directory (it ends in `/`, or its last part has no extension: `apps/api`,
`.github`) meets every glob that can match a path beneath it (`**/migrations/**`). A risky change committed under
the trailer of stories already closed by an earlier landing (before the rule, or with their rounds) is
`RISKY_AFTER_CLOSE`: their rounds never saw it and nothing closes them again, so it names an open story, which then
needs its own rounds. Before or after comes from the commit graph, never from the order commits arrived on the trunk's
first-parent chain (which a fast-forward landing reorders): a commit is after a close unless every minimal close of the
story (one that descends from no other close of it) reaches it, so concurrent closes leave only their common ancestry, and only an ancestor of the commit that added risky.toml is before the rule.
One rule, however the branch lands (merge, fast-forward, rebase) and in the pull request alike:
a later commit lands with the close when the commit that recorded the story's last round in its file comes after it
(reaches it), while that round is clean or a person's Decision follows it. So the closing branch's commits before its
round line are judged with the close, and a fix after the round was recorded is reported before it lands. A later
change to a closed story is accepted only when a new round line recorded after it covers it: a reopening with its own
round. A touch naming the repository root (`./`, `/`, `.`) meets every glob; every spelling of one directory is one;
`.` and `..` inside a touch are normalised, and one that leaves the repository names nothing. The commit that recorded
a round is found by the story's id, over every file under the stories' glob, never by its current path: renaming or
copying the file moves nothing.

A round's head (full, or 7 to 63 hex digits that resolve uniquely) must be a commit some live close of the story reaches: the head
the breaker attacked, on the branch that closes it. Any other head is `BREAKER_BAD_ENTRY` and that round counts as not
clean. When the last round is clean, a risky commit of the story that the close reaches and the round's head does not
(it landed after the round, the `Story:` commit itself included, or it landed on the trunk before the close outside
its branch, as a parallel delivery does; a merge counts by its own change: its tree against git's automatic merge of its parents, `git merge-tree`, conflicted paths included; and a risky path whose state differs from every parent's and that is absent at the merge base or in a parent, the only paths a rename can fill, is its own unless it equals a per-path, rename-free 3-way merge of that path at the merge base and the parents: one side's change, or a clean, text, same-mode `git merge-file`; a path present at the base and in both parents is judged by git's merge alone; path names stay raw bytes; no single merge base, or an octopus: own; known limitation, fail-closed: a clean sync merge across a rename from one risky path to another reads as `BREAKER_STALE`, remedied by a round on the sync merge (a Decision after a clean last round is not read); git's merge is read with no attributes, so a sync merge git merged by `merge=union` on a risky file is `BREAKER_STALE` too, the second known fail-closed limitation, with the same remedy; a non-empty `$GIT_DIR/info/attributes` makes every merge touching a risky path count, with a `MERGE_ATTRIBUTES` warning, and so does a key in any config scope git reads (the worktree's too) that steers a merge or a diff (a driver, `merge.default`, `merge.renormalize`, `merge.conflictStyle`, `diff.external`), with `MERGE_CONFIG` (`merge.ff`, `merge.tool` and the like change nothing); anything at `info/attributes` but an empty file fails closed; replace objects are off; every git read runs hermetic: no system, global or environment config, no system attributes, no pathspec switches, and blind to no submodule setting: each diff read takes `--ignore-submodules=none`, so a committed `.gitmodules` `ignore = all` or a `diff.ignoreSubmodules` hides no gitlink change, HARN-028) is `BREAKER_STALE` (error); a last round
a person decided covers what its head saw and what its first close after the decided round reaches (the minimal live closes descending from its head), never what a later re-close brings; the Decision line's history is never read: run a round on the code that lands. A branch rewritten as it lands (a rebase or a squash)
rewrites the heads away, so its rounds count as not clean on the trunk (warnings): merge `origin/main` after the
rounds and land with a merge commit. After the close, a change is covered only by a new round whose head reaches it,
recorded by a re-close (a later `Story:` commit); a revert counts only as the exact inverse of a commit that exists
here, and a revert of a risky change is itself a risky change: it needs its own round, like any change after the close. A revert of a merge reverts
a commit the merge brought only when it changes back exactly what that commit changed, path by path.

**The rules in force (HARN-025): the union rule.** Each commit is judged by the union of the risky paths and
dimensions of every `risky.toml` version in its ancestry, its own tree's included, never by the current file alone. A
tightening reaches only the commits that have it in their ancestry, so widening the file never turns landed history red
(an old `No-story:` commit, a closed story's past `Part-of:` commit, a story closed while it was not risky stay as they
were judged), and the verdict never depends on how a branch lands (merge, fast-forward, rebase, a pull of `origin/main`
pushed as it is). A narrowing never frees a path for its descendants, so reverts, merges, forks, orphan roots and the
rule's start cannot narrow anything; a revert can only put paths back. **The one exception:** a narrowing (a change
whose version lacks paths or dimensions its first parent's had) frees what it took out for its descendants, until a
later version in their ancestry puts it back, when a decider's Decision (one of `risky.toml`'s `deciders`, else a
person, never an agent) follows a round of a story it names whose head reaches it; for an upkeep story (HARN-024), the
decider's Decision alone. So **narrowing `risky.toml` frees nothing for later work until a decider's Decision follows
a round on the narrowing.** A commit whose own tree has no readable file after one was in its ancestry fails closed
(every closed story risky, ESC-331). A commit the trunk does not reach yet (what a pull request brings) is judged by
the base's current file too (ESC-312), so a pull request is judged by the base's rules and its own ancestry; one that
adds `risky.toml` first, to a base with no rule, is judged once it lands, as before. A commit that does not descend
from every add of `risky.toml` (a branch forked before the rule, an orphan root, however it lands) is judged by every
add's version too (ESC-398), never the current file, so a later widening re-judges none of it (ESC-737). Known
limitation, fail-closed (main is red there too): after a widening, a later merge of a pre-rule branch or an unrelated
history, or a reverted deletion of `risky.toml`, counts as an add with the widened version and re-judges landed work
below it by the widened rules (ESC-740). A commit that descends from a narrowing a decider accepted keeps it freed in
that floor too (ESC-744). In the floor, a broken add counts as its own paths and dimensions and those of every readable
version after it, however a branch lands (ESC-753); with none, the broken version judges
every story (ESC-745, ESC-746, ESC-748). In a commit's ancestry, a broken version counts with the readable versions that
fix it, for the commits holding a broken version that each fix descends from, back through every broken version
before it (ESC-752; a later fix of the same bytes re-judges no earlier history, ESC-751), so work made under a broken file, a first add's included, is judged once it is back (ESC-747), and puts back
what a decided narrowing freed with them (ESC-750). A broken file's paths and dimensions stay in the union (ESC-739). Known limitation, fail-closed: a
`risky.toml` that was broken at some point can re-judge work by a wider fix made later (a fix on a branch forked under
the broken file, a broken add's later widenings); the remedy is to fix a broken `risky.toml` in the next commit and
never re-introduce the same broken bytes. Only a commit with one parent can be a
narrowing: a merge names its branch's story, not the change (ESC-736). An off-trunk tag's commits take the stricter of the tag's file and
the trunk's too. A closed story is judged by the rules in force at its live closes, together: its front matter and what
its commits change, wherever they landed (ESC-325); deciders and the round cap are the current file's. `RISKY_OPEN`,
the summary and the release gate read the same per-commit rules. Rounds 1 to 13 broke every finer reading of
narrowings (ESC-702 to ESC-734); the union rule replaced them (the coordinator, 2026-11-30).

`check` reads the story file and `risky.toml` from the trunk's committed tree (`--rules-ref`'s with that flag, and
that commit's history for the rules in force), and
for a pull request the base's `risky.toml` and committed `[ledger]` with the pull request's story file. The rule holds
for `Story:` commits that the first commit to bring `risky.toml` to the trunk does not reach (a later add moves
nothing; its `since` key can only move the start later), and after `[ledger] since` when it is set: stories closed
before are exempt by position, never by editing them. `[ledger] since` exempts only what both the commit it names and
the point of the trunk's history it stands for reach: one naming a commit off the trunk's first-parent chain (a side
branch's) stands for the first-parent commit before the one that brought it, so it never exempts that branch's work
merged later (ESC-451), nor trunk work it does not reach, however a branch lands (ESC-710); a since that would exempt a change to
`state.toml` the rule's start does not exempts nothing, so it never exempts the change that set it (ESC-441; HARN-025,
as RISKY_OPEN and the gate read it). No `risky.toml` on the trunk: no rule. A `Decision` counts
when it names one of `risky.toml`'s `deciders`, or, with none listed, a name that is no agent's or model's. A closed
id whose story file is gone, moved or broken is still judged by what its commits change. An unknown key in
`risky.toml` is `BREAKER_CONFIG`. In a pull request, `check --ci` reads the base branch's committed `state.toml` when
it has one, so a pull request cannot move the trunk it is judged on (nor loosen its own `enforce`, which changes
what an existing pull request's attribution check says when it edits state.toml). Risk is the union over every copy
of the story's file, its earlier version (as `risky.toml` found it on the trunk, or as the base has it), and every
trunk or pull-request commit of the story that changes a risky path; the rounds come only from the file as it is.
Rounds numbered other than 1, 2, … count as none, and nothing inside a code fence or an HTML comment is a record.
`risky.toml`, `state.toml`, `backlog/ledger-corrections.toml` and `.gitattributes` at any depth are always risky paths; once `risky.toml` was on the
trunk (added by a commit or by a merge's own resolution), its absence fails closed. Risk is sticky across every
committed version of every file under the stories' glob, for the id its own front matter gives (whatever it is
named). Without `deciders`, a Decision name with digits, a non-Latin letter or a known agent, bot or model word is
refused. Only the `since` of `risky.toml` as it first
reached the trunk counts. A round is clean only when its whole result reads `clean`.

Reverts, ledger-wide: a commit reverts X only when its message says so and its change is X's inverted as git records
it (each path's modes and blob ids, gitlinks included whatever `.gitmodules` says: no whitespace rule, binary file or `.gitattributes` can fake it); a message-only or partial "revert" is an ordinary commit. With the whole history (the CI's
clone), a "revert" of a sha that is no commit reverts nothing, and a change git cannot read counts no revert on a
message's word (it fails closed, ESC-374); a shallow or partial clone keeps the message's word for its states, and the
CI's full clone decides. The breaker codes (`check`'s closed-story codes, RISKY_OPEN, the gate) read reverts
stricter (HARN-025): a revert counts only when its target is among the reverter's ancestors (a "revert" made where its
target never was reverts nothing, ESC-442), and in a clone that had to take any revert on its message's word none
counts (ESC-453). The line is a record, as a trailer is: `check` asks that it is there and well
formed, not that the round happened.

### Upkeep stories (HARN-024)

Two chores of the harness itself change risky paths: a harness upgrade (`.keelokit/bin/**`, `.keelokit/harness/**`,
CI, hooks, `state.toml`) and an accepted correction (`backlog/ledger-corrections.toml`, always risky). A `No-story:`
commit there is `RISKY_NO_STORY`, in warn mode too, and no category is exempt: each gets a small risky story of its
own, an **upkeep story**, judged like any risky change. `ledger.py upkeep harness-upgrade <from> <to>`
(`harness-upgrade`, step 6) and `backfill --accept`, `backfill --accept --delegated` and `review --reject-sample`
(when the trunk holds the breaker rule) write it in `[ledger] stories` as `UPG-NNN` or `COR-NNN`, the next number
of that prefix:

```toml
+++
id = "UPG-001"
epic = "UPG"
title = "Keelokit upgrade 0.16.0 → 0.17.0"
wave = 0
depends_on = []
touches = [".keelokit"]          # COR: ["backlog/ledger-corrections.toml"]
dimensions = ["logic"]
invariants = []
risky = true
upkeep = "harness-upgrade"       # or "ledger-correction"
+++
```

followed by a short context and an empty `## Breaker rounds`. The work is committed with `Part-of: <ID>` (the story
file in the same commit), and a `Story: <ID>` commit with a body closes it, after either:

- a cold breaker round on the work, recorded as any round is (`- Round 1 · head <full sha> · clean`), or
- **a decider's Decision alone**: `- Decision · <person> · <YYYY-MM-DD> · <what>`, one of `risky.toml`'s `deciders`
  (else a name that is no agent's or model's), written by that person. The skill and the commands print the line
  for the person and never write it; the ledger cannot tell who typed it, so, like a round line, it is a record
  the person answers for. It accepts the story as its first close has it (every earliest close's ancestry, a
  reverted earliest close voiding it, as a decided round's wider cover does); a risky commit beside that close is
  `BREAKER_STALE`, and one after it `RISKY_AFTER_CLOSE` or, under a re-close, `BREAKER_STALE`. Only a story whose
  front matter says `upkeep` with a known kind gets this; any other risky story still needs its rounds.

Every command that writes an upkeep story prints `Upkeep story: <ID> <path>` first. The delegated review
(workflows/ledger-review-flow.js) is an agent's: it commits the story with the corrections and `Part-of: <ID>`, never
a Decision, and the story stays open until a decider closes it (its risky work is RISKY_OPEN until then: HARN-027).
Ids come from what the branch sees: two branches that each write an upkeep story from the same trunk pick the same
id, which the story file's add/add conflict shows; renumber one before it lands (known, low: it fails closed).

**What makes a story an upkeep story** is one rule, `upkeep_kinds` in the ledger, which the doctor asks through
`ledger.py upkeep --json` (over HEAD's history; a shallow one fails closed). All of these must hold, else it is an
ordinary story and gets no exception (fail closed, the reason in `BREAKER_MISSING`'s detail and the doctor's warning):

1. its id's prefix is its kind's (`UPG-` for `harness-upgrade`, `COR-` for `ledger-correction`) and it says
   `risky = true`;
2. the label is sticky the other way round from risk (ESC-327's mirror): every committed version of every file with
   that id, and every copy, carries the same kind and `risky = true`. It cannot be added while closing, nor by a
   second file;
3. no merge commit names the story (no upkeep flow puts a trailer on a merge, and a merge's own resolution can drop
   the other side's change with no diff against its first parent, ESC-420), no commit naming it changes a gitlink
   (no upkeep flow writes one; paths are read blind to every submodule `ignore` setting, ESC-421), and every commit naming it
   (`Part-of:`/`Story:`; a rename counts both paths) changes only the kind's footprint, exact paths: its own story file (a path under
   `[ledger] stories`, never a risky one, whose version at that commit is a story file of that id, or, for a deletion,
   whose parent's version was), plus
   - `ledger-correction`: `backlog/ledger-corrections.toml` and `.keelokit/ledger-reviews/<run>.json`;
   - `harness-upgrade`: a path under `.keelokit/` or `.githooks/` (`UPGRADE_FOOTPRINT`), a fixed list. Nothing is
     derived from copier.yml, the answers or the template's history: breaker rounds 5 to 10 broke such a derivation
     five times (ESC-414 to ESC-418, superseded by ESC-419).

The upkeep exception covers only harness files and correction rows. An upgrade that also changes anything else (CI,
scripts, base configs, rendered project files) is an ordinary risky story: it closes with breaker rounds, and the
doctor asks it for scenarios and their tests like any story. `ledger.py upkeep --json` says which, and why.


The doctor asks an upkeep story for no scenario and skips TRACE-1 and INV-1 for it (there is no product behaviour
to test), but only on a story the ledger holds valid. Upkeep stories all have wave 0 and their kind's touches, and
wait for a person, not a builder: two open at once are no wave clash, and the doctor never offers one as next.

### Risky work under an open story (HARN-027)

The breaker codes judge a story when it closes; a story that never closes would carry its risky work to the trunk,
and into a release, with no round. So:

- **`RISKY_OPEN`** (a warning, in `check` on the trunk and in a pull request): each **open** story (a story file and
  no live `Story:` commit: none, or only reverted ones) with **risky work** after the rule's start: a commit, not
  reverted, that names it (`Story:`/`Part-of:`) and changes a risky path, or a merge whose own resolution does, as
  `BREAKER_STALE` reads merges. It names the story, its oldest such commit and how many. A commit is **seen** when
  the story's last round, as its file records it, is clean (or a decider's Decision follows it) and the round's head,
  a commit here, reaches it; with several story files of the id no round clears it (ESC-431). Closing the story with
  its rounds clears it too; from then on `BREAKER_*` and
  `RISKY_AFTER_CLOSE` judge it, unchanged. An upkeep story's Decision alone covers what its first close reaches, so
  an open upkeep story stays `RISKY_OPEN` until a decider closes it. RISKY_OPEN reads `[ledger] since` and reverts
  as the gate does (below): a since that would exempt a `state.toml` change exempts nothing, and a revert counts only
  when its target is among the reverter's ancestors (`check`'s closed-story codes read reverts so too since HARN-025).
- Risk comes from **what the commits change, never the front matter**: a story file written to carry a change, with
  `risky = false` and touches that are not risky, is `RISKY_OPEN` all the same (and risky once it closes,
  `ledger.py risky`). An id with no story file is no story: `RISKY_NO_STORY` reports its commits. A commit naming a
  closed story and an open one is the open one's work: the closed story's round or Decision does not clear it, in
  `check` or at the release gate.
- The summary (`ledger.py`, so `/keelokit`), `show <ID>` and `--json` (`risky_open`) show it. The summary asks the
  risky paths of the open stories' commits only (one `diff-tree --stdin`), so its cost grows with that work, not
  the history; a blob a partial clone lacks makes `risky_open` null (it cannot say), never a failed summary.
- **The release gate**: `ledger.py --release vX.Y.Z` and `--release vX.Y.Z --tip` (the trunk's tip, before the tag
  exists) exit 1 with one `error <CODE> …` line per kind of unjudged risky work in what the version ships. Keelokit's
  `scripts/release.sh` asks `--tip` first and refuses (docs/releasing.md, step 1). It judges commit by commit, never by
  re-reading `check`'s verdicts (four breaker rounds broke every such reading, ESC-429 to ESC-440):
  - **what it ships**: every commit the version's commit reaches, earlier versions' too (it ships them again); a tag
    off the trunk (a hotfix branch) as much as one on it, read with the same refs as the trunk and the tag;
  - **risky work**: a commit, or a merge by its own resolution, that changes a path of the `risky.toml` in force when
    it reached the trunk (HARN-025; a commit only the tag holds: the stricter of the tag's file and the trunk's), after
    the rule's start in the trunk's history (a branch forked before the rule gets
    no exemption; the first `risky.toml`'s own `since`, the documented adoption of work done on a branch that lands
    later, counts as `check` reads it: it is fixed as the file first reached the trunk and names a commit that
    existed then, so it exempts only work made before the rule) and after
    `[ledger] since` as both the trunk and the tag have it (a committed since this clone cannot read is none; with a
    rule start, `[ledger] since` exempts nothing the start does not, since one past it is set by a state.toml change
    after the start and one on a side branch would exempt that branch) (only what both exempt is exempt;
    a since that would exempt a change to `state.toml` the rule's start does not exempts nothing, so a since can
    never exempt the change that set it; the work tree's `since` counts only with the trunk's committed one beside it,
    RISKY_OPEN's too); a commit that a commit it also ships really reverts, with the target among
    the reverter's ancestors, is none (a later revert on the trunk changes nothing it ships; a "revert" made where
    its target never was reverts nothing; when this clone had to take any revert message at its word, a partial or
    shallow one, none counts); a `No-story: release` commit of the release files only is none;
  - **judged**: each story judging it (below; its one story file as the trunk has it now, else as the tag has it)
    records a last round, clean or followed by a decider's Decision, that covers it as the breaker codes read a round: an open
    story's by its head's ancestry, a closed story's by its head reached by a live close and what that covers; a
    closed upkeep story's decider's Decision alone by its first close (an upkeep story both as the trunk and as
    the tag have it, over every commit of either); with two `deciders` lists that share no name,
    nobody decides. So a close or re-close with its rounds since the tag clears it, and a note under the rounds
    changes nothing. Every story judging a commit must cover it, as `check` reads it (ESC-1006): each open story it
    names, where it is risky by the rules in force when it landed (a closed story's round never covers that), and
    each closed story it names that it does not come after, where it is risky by the rules in force or by that
    story's closing rules (one risky only by closing rules is no open story's work). It is refused under the first
    of them that does not cover it, with the code `check` gives (`RISKY_OPEN`, `BREAKER_STALE`, `BREAKER_MISSING`…).
    A commit that comes after the close of every story it names is `RISKY_AFTER_CLOSE`'s: a later round of any of
    them clears it, as `check` reads it;
  - each line says why: `RISKY_NO_STORY`, `RISKY_OPEN`, `BREAKER_BAD_ENTRY` (several files of the id),
    `BREAKER_MISSING`, `BREAKER_UNRESOLVED` (no valid resolved round), `BREAKER_STALE` or `RISKY_AFTER_CLOSE` (a round
    that does not reach it, before or after the close), `BREAKER_CONFIG` (a `risky.toml` it cannot use).

### Corrections file

```toml
[[row]]
story = "UXC-113"
commit = "a1b2c3d4e5f6…"   # full sha, reachable from the trunk
kind = "backfill"           # backfill | late | retract (cancels an earlier row: same story and commit)
evidence = "train sheet 18; BOARD.md row T18"
approver = "Leo"
date = "2026-11-25"
```

Append-only: no row already on the trunk may change, move or disappear (`CORRECTION_EDITED`); the versions read
are the first-parent ones and those each parent of a first-parent merge had. A bad edit is undone by putting the
rows back as they were (reverting the edit does it), then cancelling a wrong row with a `retract`. Protected like
`guard-allow.toml`: the Claude hook blocks writing it, a commit that changes it needs
`keelokit.allowTamper`, and `ledger.py backfill --accept` is denied to agents by a PreToolUse hook (as
Harbor denies `convoy approve`), except in a delegated approval (below).

### Approval modes

Who approves correction rows is the person's choice, made once per project (LEDGER-015):

```toml
[ledger.approval]
mode = "mixed"                     # human (default) | delegated | mixed
human_for = ["critical", "disagreement", "low-confidence"]   # mixed only
sample = 0.05                      # share of delegated approvals shown to the person for a spot check
```

| Mode | Who approves | The person's work |
|---|---|---|
| `human` | The person, row by row | Review everything |
| `delegated` | Agents, with an adversarial review | Nothing required; the sample if they want |
| `mixed` | Agents for the clear rows; the person for critical stories, low confidence and disagreements | Only the queue of exceptions |

A delegated review (`workflows/ledger-review-flow.js`): a mechanical filter with no model drops every row
it can prove wrong; two independent judges read the story's criteria, the diff and the evidence; a skeptic
tries to refute a row both approved. A row is approved only when both judges say yes and the skeptic
fails; otherwise it goes to the person (`mixed`) or stays pending (`PENDING_REVIEW`, `delegated`). Stories
in a critical area go to the person in `mixed`. A delegated row has `approver = "delegated:<run id>"` and
its verdicts are committed in `.keelokit/ledger-reviews/<run id>.json`; the ledger shows *reconstructed
(delegated)* or *(person)*. The `[ledger.approval]` table is protected like the corrections file, so no
agent authorizes itself. The proposer never approves its own rows.

### The base's judge (HARN-026)

A pull request's CI never runs the pull request's own `ledger.py` or `doctor.py`: it could change them to pass
anything, and its own run would say green. The rules already came from the base (ESC-312); now the code that applies
them does too. In a `pull_request` run, the checks job's step **The base's judge** (the same in this repo's
`.github/workflows/ci.yml` and the template's) does this, and the trunk's own `Harness doctor` and `Ledger attribution`
steps are skipped. Those run only on main: a run by hand on a branch (`ci.py dispatch --ref <branch>`) is no pull
request either, and its checks land on that branch's head, so it takes the base's judge too, which fails closed
there (no merge to take a base from):

1. **The base** is the first parent of the checked-out HEAD, which actions/checkout makes GitHub's merge of the pull
   request (`refs/pull/N/merge`). The run must be a pull request into main (`GITHUB_BASE_REF`), and the first parent
   on `refs/remotes/origin/main`, spelled in full since a tag (`refs/tags/origin/main`, fetched with every tag) shadows
   a short name. Another branch's judge is the pull request's to write, the trunk's ledger judges no pull request into
   another branch as one, and retargeting it to main reruns nothing (ESC-422, ESC-423). It is the commit the ledger
   already
   judges the merge against (`merged_base`, ESC-402), so the rules and the code that applies them come from the same
   commit. `github.event.pull_request.base.sha` is not used: it is the base when the event fired, while the merge
   being judged is built on HEAD's first parent, and the two can differ (a re-run, a merge ref GitHub rebuilt).
2. **Its whole `.keelokit/bin`** (`git archive <base>:.keelokit/bin`) goes to `.git/keelokit-judge/`. That is two
   levels under the repository root, as `.keelokit/bin` is, so each script finds the project where it always does
   (every version, v0.16.0's included, reads its root from its own path); `.git` keeps it out of the work tree. The
   doctor runs its siblings (`ledger.py`, `ux_gate.py`) from that copy too, with `--root` (HARN-004). What it reads
   is still the pull request's tree, but not its own switches: those come from the base too ("The base's switches"
   below, HARN-029).
3. It runs `python3 .git/keelokit-judge/ledger.py check --ci`, then `python3 .git/keelokit-judge/doctor.py --ci`,
   from the root, both, and fails if either does. **No code of the pull request runs in the step**: anything that
   did could rewrite the judge, or the step's own script as bash reads it, and choose its exit. A doctor with
   `sibling()` (this change on) runs only the copies next to it, and judges the pull request's whole tree,
   `.keelokit/bin` included. An older doctor runs `<root>/.keelokit/bin/ledger.py` and `ux_gate.py`, so while it
   runs just those two are the base's (plain `mv` and `cp`, no git; a missing one stays missing), and the pull
   request's come back after; the ledger runs before it (ESC-425 to ESC-427). The step exports `PYTHONSAFEPATH=1`, so
   no Python it starts puts its script's directory on `sys.path`: a module the pull request puts beside a script an
   older doctor runs from the tree cannot stand in for a stdlib one (ESC-428; the scripts are stdlib only). A
   `.keelokit` or `.keelokit/bin` that is a symlink fails closed. Exit 1 is the script's verdict (its errors are printed above);
   any other exit is "could not run (exit N)".

The step runs **first in its job**, before any of the pull request's own code (in a generated project, `pnpm install`
and its scripts, lint, typecheck): that code shares the checkout and could move HEAD or `refs/remotes/origin/main`, or
write `$GITHUB_PATH`/`$GITHUB_ENV`, to steer the step (ESC-424). Only actions and `git config core.hooksPath
.githooks` come before it; a test keeps it so.

It **fails closed**, with a `::error` that says why, when the run is no pull request into main, the HEAD is no merge (no second parent), its first parent
is not on main (a pull request into another branch), the base has no `.keelokit/bin` tree, or no `doctor.py` or `ledger.py` in it, the archive
cannot be read, or a copy crashes or exits with a code it does not document. It never falls back to the pull
request's copy. A push to main runs the trunk's own copies, which the pull request's review covered.

What follows from it:
- A pull request that **upgrades the judge** (a new rule, a fix) is judged by the old one first; the new one judges
  from the first push to main. A rule the new judge adds is enforced in pull requests once it is on the trunk.
- A **harness upgrade** is judged by the version it upgrades from. Up to v0.16.0 that ledger has no breaker rule, so
  an upgrade's upkeep story is no error in the pull request. A base whose ledger has the breaker rule but predates
  HARN-024 (an unreleased commit between them; no released version is one) does not know upkeep stories: one closed
  by a Decision alone is `BREAKER_MISSING` there, so close it with a cold breaker round (`harness-upgrade` says so).
- A base whose **doctor predates this change** (v0.16.0 and older) runs `<root>/.keelokit/bin/ledger.py` for story
  states and `ux_gate.py` for UX-3; with the swap above those are the base's copies. So that doctor cannot see a pull
  request delete or change those two files (the base's ledger still judges their commits, and the trunk's doctor
  after the merge); everything else in the tree it reads as the pull request has it, its own switches included (only
  a doctor with HARN-029 reads those from the base). `scripts/test-template.sh --update-from v0.16.0` runs the generated
  step on the update's pull request, judged by v0.16.0.
- **Accepted residual: the workflow itself.** A `pull_request` run uses the pull request's own copy of the workflow,
  so a pull request that edits `ci.yml` can drop this step; CI cannot judge the file it runs from. It is a risky path
  (`.github/workflows/**`), but the judge that says so is the one the edit removes. A `pull_request_target` workflow
  (taken from the base) does not close it either: required checks are matched by name, and any workflow the pull
  request brings can report a check of that name. What closes it is outside CI: branch protection that requires a
  person's review, and a CODEOWNERS entry for `.github/workflows/` and `.keelokit/`. Nothing here uses
  `pull_request_target`.

### The base's switches (HARN-029)

The base's doctor also reads, from the base, the files that switch one of its checks off or loosen it: a pull
request can't turn off the checks that judge it. The doctor is the base's judge when it runs with `--ci`,
`GITHUB_EVENT_NAME` is `pull_request` (or `pull_request_target`), and it is not the project's own
`.keelokit/bin/doctor.py` (the step runs `.git/keelokit-judge/doctor.py`); the base is then HEAD's first parent, as the
step above takes it (HEAD a merge, that parent on `refs/remotes/origin/main`). Every other run reads the tree as
before: local, a push to main, the plugin's hooks, and the project's own copy in any pull-request job (`pnpm verify`
there is the pull request's own code, ESC-801). A switch the pull request's tree holds counts only where the base agrees;
the pull request's own copy of each file is still checked as before (its shape, its paths).

| Switch | In a pull request |
|---|---|
| `.keelokit/ux.toml` (`[gate]`: `enabled`, `ui_paths`, `exempt_paths`, the captures, the critique) | the base's, whole; the tree's must still parse. UX-3 diffs against the base commit itself, renames off, no submodule hidden (ESC-807, ESC-808) |
| whether `ux_gate.py`, `ledger.py` exist | next to the doctor (the base's copies), never in the tree |
| whether `.prettierrc` and `package.json` exist (FMT-1 runs) | the tree's or the base's (ESC-806, ESC-811) |
| `.keelokit/profile.toml` `traits` (a rule's `needs`, whether UX-3 applies) | a trait counts when either side lists it; every rule applies when either side has no profile |
| `.keelokit/harness/rules.toml`, `.keelokit/rules.local.toml` | the base's rules as the base defines them (enforcers, `needs`, `when`), plus any rule only the pull request has; a `when` path the base has applies the rule, looked up folder by folder in the base's tree (a link or a submodule on the way counts as having it; ESC-803, ESC-809) |
| `.keelokit/exceptions.toml` | an exception counts only when the base holds an active one for that rule too |
| `.keelokit/critical.toml` areas | the base's areas join the pull request's |
| `.keelokit/verify-map.toml` `ci_only` | a job is CI-only only when both list it; a deleted verify-map is the base's `jobs`, a deleted `scripts/verify.sh` the base has is a CI-2 error (ESC-802) |
| `.keelokit/state.toml` `[ledger] snapshot` | the snapshot jobs are checked unless both switch it off |
| `.keelokit/state.toml` `[ledger]`, as the ledger the doctor runs reads it (`stories`, `trunk`, `snapshot`, …: story states, corrections, upkeep) | the base's: the doctor runs `ledger.py --state-ref <base>` (ESC-800) |

**The union rule.** Every gate that decides whether a check runs by whether a file or path exists is true in a pull
request when the tree has it OR the base has it: deleting the file switches no check off (ESC-812). The base side is
looked up folder by folder in the base's tree, the path normalised; a link or a submodule on the way, or a lookup git
refuses, counts as there. The gates: a rule's `when`, `.keelokit/verify-map.toml` and `scripts/verify.sh` (CI-2),
`package.json` and `.prettierrc` (FMT-1), `docs/escapes.md` and `docs/prelaunch-debt-ledger.md` (a deleted one the
base has is an error), `.keelokit/bin/run-local.sh` (RUN-1), `.keelokit/ux.toml` (UX-3 applies; its settings stay the
base's); a missing profile on either side already applies every rule. The tools the doctor runs (`ledger.py`,
`ux_gate.py`) are asked for next to the doctor: they are the base's copies. Files whose absence is itself an error
(`docs/context/*`, the ledger's hooks in `.githooks/`, an enforcer's target) need no union.

**Done stories as the trunk has them.** TRACE-1 and INV-1 judge a story done on the trunk with the trunk commit's own
`backlog/stories/*.md` copy (its scenarios and invariants), the pull request's on top: deleting, stripping or renaming
the file, or dropping a scenario or an invariant, takes nothing out of either check; a pull request may only add. A
trunk folder that can't be listed is an error (ESC-815). The rows of the escape log and the debt ledger work the same
way, line by line and with no Markdown read (lines split where GitHub splits them, on `\r\n`, `\r` and `\n`): every
trunk line that is no id row stays the same, in order; every trunk id row (`ESC-`, `D-`, `N-` and three digits or more,
first cell) stays in its place with its id and its number of cells (split on unescaped `|`), the same line in the
escape log, which is append-only, while a debt row may change its cells; before the trunk's last line the only new
lines are rows of a new id right after a row under a delimiter, the delimiter or another new row, with as many cells
as the line above; after it, only blank lines and plain rows of a new id; no id twice; a trunk line with a control
character other than a tab is never a row (ids take ASCII digits). A line the pull request adds or changes holds no
`<`, `>`, `&` or control character (C0, DEL, C1; a tab is fine) beyond those of the trunk row it replaces: it adds no
markup, and a debt cell holding one stays byte-identical; a blank line is spaces and tabs only; either file that
is a link, or under one, is an error (ESC-819); both are read as git stores them in the merge commit, never from the
checkout (ESC-820). Residual, its own story: every other check reads the checkout, which a pull request's attributes
can make differ from the stored blobs. A trunk copy that can't be read is an error (ESC-814,
ESC-816 to ESC-818). The guarantee is text-level: no trunk row leaves, moves or changes as the judge reads the text,
and the pull request adds no markup; how GitHub or a browser renders the trunk's own content is outside it. Known
limitations, fail-closed (a person merges them): a typo fix in an old escape row, re-indenting a table, a row added
without its leading or trailing `|`, any edit of a line above the last row, prose or a `<`/`&` in what is added. LOW: a debt row's cells can be blanked, which DEBT-1's own checks judge as any edit. Every trunk lookup
reads paths literally (`GIT_LITERAL_PATHSPECS=1`, ESC-813).

**Fail closed.** When the base's copy of a file can't be read (not valid TOML, a link or a directory there, not
UTF-8, git fails) that switch counts at its strictest and the doctor warns: no exception, no CI-only job, every rule
applying, the snapshot checked, the UX gate on with its defaults. The base's rules can't be replaced by the pull
request's own, so unreadable ones are an error, and so is no base at all (HEAD is no merge, or its first parent is not
on `refs/remotes/origin/main`; the step refuses that before the doctor runs) (ESC-804). Known limitation, fail-closed:
a trunk whose rules file is broken keeps every pull request red, the one fixing it too, until a person merges the fix. A base with no such file is the
base's setting (no ux.toml and no `ui` trait: UX-3 does not apply).

What follows from it: a pull request that adds an exception, a `ci_only` job, or remaps a rule's enforcer is judged
without it until the change is on the trunk, so land such a switch in its own pull request first (it changes nothing
the base's doctor fails on), and the code that needs it after. A pull request that renames a file a base rule
enforces with keeps the base's mapping: point the rule at the new file first, then move the old one.

Not switches, read from the pull request's tree as the content the checks judge: `[gates]` and `answers.yml` (shown,
never a failure), `[landing]` and `[verify]` (shape only; `verify_tools.py` reads `[verify]` from origin/main),
`guard-allow.toml` (the guard's, never excepts a doctor rule), `critical.toml` `mutation_break` (read by
`scripts/mutation.sh`, not the doctor), a rule's enforcer targets, `verify-map.toml` `jobs` (each checked against
`scripts/verify.sh`), `[ledger]` `enforce`/`since` as the doctor shows them (the ledger it runs takes the base's), and a
commit line `ux-gate: n/a — <reason>` (a declaration the doctor reports for the
reviewer, as designed).

### Performance and trust

- A fixed number of git calls, never one per story. Budget: under 2 s on 10 000 commits and 700 stories,
  measured by a test on a synthetic repo (as the doctor's NFR-1).
- As today, the plugin runs the project's `.keelokit/bin/`. Whatever HARN-004 decides applies to
  `ledger.py` too.

## Mechanisms

| Mechanism | When | Guarantees | Story |
|---|---|---|---|
| Fail-closed reading | every read | an incomplete history says `unknown`, never a low number | LEDGER-001 |
| SessionStart hook | each session | completes the trunk's history (commits only, capped), activates the git hooks, prints the summary and where to look; falls back to the snapshot | LEDGER-002, 007, 009, 011 |
| `take` / `drop` | starting / abandoning a story | the story the worktree works on; abandoned attempts stay readable | LEDGER-008 |
| `prepare-commit-msg` | each commit | `Part-of:` from `keelokit.story`, whatever the branch is called | LEDGER-009 |
| `commit-msg` | each commit | the trailer grammar; warns or blocks per `enforce` | LEDGER-009 |
| pre-push and CI | each push to the trunk, each PR | nothing unattributed reaches the trunk; a squash keeps its branch's trailers; a merge attributes what it brings | LEDGER-010 |
| Corrections | once for old history, and when something slipped through | the old history and late attributions, approved by a person or, when the person delegates it, by agents with an adversarial review | LEDGER-004, LEDGER-015 |
| CI snapshot | each push to the trunk and each tag | a cheap read for short sessions; the exact time each commit reached the trunk | LEDGER-011 |
| Deploy branches | each successful deploy | `in-staging`, `in-production` | LEDGER-011 |
| LEDGER-1 | each doctor run | every enforcer above is alive | LEDGER-012 |
| "Where the truth is" | each session reads it | state is asked of `ledger.py`, never of memory or a handoff file | LEDGER-007 |

## Harbor and Swarm

Each keeps its own state; the ledger reads it and never writes it. Both detect `ledger.py` and behave as
today without it.

- **Harbor** (plan: `docs/ledger-phase6.md` in `leosimini/keelokit-harbor`): `Convoy: <n>` on convoy
  merges; `convoy add` refuses an unattributed vessel (`NO_STORY`); `harbor.py story take` is a lock in the
  logbook (`STORY_TAKEN`); the harbormaster's round runs `ledger.py check --json` and the ok refuses a
  convoy with a difference (`LEDGER_DIFF`). Keelokit's side: LEDGER-013, below.
- **Swarm** (plan: `docs/ledger-refs.md` in `leosimini/enjambre`): an opaque `ref` on tasks; the helper
  prompt sets the hooks and the story; the runner writes `Part-of:` and `Swarm-Task:` itself; `deliver`
  refuses an unattributed delivery (`UNATTRIBUTED`); `swarm-ask` asks for `plugin:keelokit`. The ledger
  never reads the swarm repo: it sees deliveries as `swarm/*` branches in the code repo. Keelokit's side:
  LEDGER-014.

### What the ledger reads of Harbor, and the contracts Harbor reads (LEDGER-013)

The logbook (`origin/harbor/log`, as the last fetch left it; the ledger never fetches or writes it) is read with
git, as data, never by running Harbor. It only raises a story that is not on the trunk and dates or names the
convoy of one that is; it adds no difference, so nothing in it changes `check`, the diffs or an exit code. A file
that is not what Harbor writes (not UTF-8 TOML, a wrong type, larger than 1 MiB) is left out and counted in
`--json`'s `harbor.skipped`; a logbook git cannot read is none (`harbor.error`).

| Fact in the logbook | Gives |
|---|---|
| `workers/<account>/<host>/<session>.toml` with `state = "active"` and `story` (HRB-2) | `in-progress` (from `defined` or `ready`); the record's `workers` |
| `convoys/<n>.toml` assembling, waiting, ready or verifying, with a `[[vessels]]` whose `head` has a green run (`runs/<head>.toml` or `seals/<head>.toml`, `exit = 0`) and whose `origin/<branch>`, when it exists, is still that head | `delivered`, `convoy = n`, the record's `delivered` (`convoy`, `convoy_state`, `branch`, `head`); several convoys: the highest number |
| the `Convoy: <n>` trailer of the first-parent merge that brought an on-trunk story's commit (git, no logbook needed); else a sailed convoy whose `[sail]` `main_before..main_after` holds it; else a `main.toml` move with `cause = "convoy <n>"` | the record's `convoy` |
| `main.toml`'s move with `cause = "convoy <n>"` whose `from..to` holds the commit's arrival | `since` from its `seen`, `since_exact = true` (unless the CI's `moves.toml` already gave an exact time); a `loose` move gives none |

`show` adds the delivery, the workers and the convoy's events (the last 8; all with `--full`). The snapshot path
(a cut history) does not read the logbook.

**`ledger.py show <ID> --json`** prints `{"schema": 1, …the story's record as --json gives it, "history": …,
"why": {"addenda", "commits", "corrections", "escapes", "findings", "convoy_events"}}` (`why` is null with a cut
history); each commit is `{sha, date, kind ("Story"|"Part-of"), branches, subject, session, body}`. The id is
matched exactly, else without case. No such story: exit 1 and `{"schema": 1, "id": …, "error": …}`, with no
`state`.

**`ledger.py attribution <a>..<b> [--json] [--rules-ref <rev>]`** (Harbor's `convoy add`): exit 0 when it answered, even with
unattributed commits; 2 for a usage error, a range that is not `<a>..<b>`, or an end that does not resolve to a
commit; 3 when the history is incomplete.

```json
{"schema": 1, "range": "<a>..<b>", "ok": true,
 "commits": [{"sha": "<40 hex>", "subject": "…", "story": ["AUTH-001"], "part_of": [], "no_story": null,
              "merge": false, "attributed": true, "via": "own"}],
 "unattributed": ["<sha>"], "stories": ["AUTH-001"],
 "since": "<sha>|null", "diffs": [{"level": "error", "code": "BAD_CATEGORY", "detail": "…"}]}
```

`commits` are those `<b>` reaches and `<a>` does not, in `git rev-list --reverse` order, attributed exactly as
`check` attributes (the same function): a commit's own `Story:`/`Part-of:`/`No-story:`, an active correction row,
a merge with one that brings it, or, for a merge, everything it brings being attributed (`via`: `own`,
`correction`, `merge`; null when not attributed; a merge with its own trailer is `own`), with the arrivals of
`<b>`'s first-parent chain, as `check --ci` reads a pull request. `ok`: every non-merge commit is attributed.
`[ledger]` (`since`, `no_story`, `stories`) comes from the trunk's committed `state.toml` (origin/<trunk>), never
the checkout's; with `--rules-ref <rev>`, from `<rev>`'s, and the rules and corrections as for `check --rules-ref`.
`stories`: the union of `story` and `part_of`, sorted. As in `check`, commits `[ledger] since` reaches are left out
(`since` names it; null when it names no commit here, and then the whole range counts). `diffs` adds what `check`
says of those commits besides `UNATTRIBUTED` (`BAD_CATEGORY`, `UNKNOWN_STORY`, `STORY_NO_BODY`,
`SQUASH_LOST_TRAILERS`): a `No-story:` with an unknown category is attributed and still an error there. Without
`--json`: a line per unattributed commit, those diffs, and a summary line.

**`ledger.py check [--ci] --json [--rules-ref <rev>]`** (Harbor's harbormaster round and the ok, HRB-3) prints
`{"schema": 1, "diffs": [{"level": "error"|"warning", "code": "<CODE>", "detail": "…"}]}`; keys may be added,
none changes meaning within schema 1; exit 1 iff a diff is an error. `--rules-ref <rev>`: the rules come from
`<rev>`'s committed tree, never the trunk's or the checkout's (the whole `.keelokit/state.toml`, `critical.toml`, the
review files, `critical.toml` at a row's own arrival on `<rev>`'s history, and the story files' touches and
dimensions for the critical flag), and the corrections: a row counts only when `<rev>`'s own corrections file holds
it, identical (a row only the candidate adds attributes nothing and is no error). Harbor passes main's tip when it
judges a convoy as landed. Exit 2 when `<rev>` is
no commit here, or when a rule file it has is not in this clone (a partial clone).

### What the ledger reads of Swarm (LEDGER-014)

The ledger never reads the swarm repo. A swarm helper delivers a branch `swarm/<task>` in the code repo, and its
commits carry `Part-of: <ID>` and `Swarm-Task: <task>` (SWM-2). They add information to a story's record, its `swarm`
list, and nothing else: no difference, no attribution (a `Swarm-Task:` alone attributes nothing; `check`,
`attribution` and `--rules-ref` read only the trailers they always read), no state (an unintegrated delivery is
`in-progress` by its `Part-of:`, as any branch is).

| Fact | Gives, in the story's `swarm` list |
|---|---|
| a non-merge commit off the trunk on `origin/swarm/<task>` with `Part-of: <ID>` and one `Swarm-Task: <task>`, that same task | `{"task", "state": "in-progress", "branch": "swarm/<task>", "head": <the branch's tip>, …}`; `convoy`: the open convoy whose vessel is that branch sealed on that head (as `delivered` reads it), else null |
| a non-merge trunk commit that belongs to a story (its own `Story:`/`Part-of:`, an active ledger-corrections row, else the trunk merges that bring it with one or with a row) and names `<task>` | `{"task", "state": "on-trunk", "branch": null, "head": null, …}` for each task it names, under that task's own story; `"state": "reverted"` once a revert on the trunk undid it (as a `Story:` commit's revert is read); `convoy`: the convoy that brought it, read as an on-trunk story's convoy is |

A trunk commit that belongs to a story lands every task it names, by its `Swarm-Task:` trailer or a line that is
`Swarm-Task: <task>` (indented or not, in its trailer block or not), one rule for every squash format. The key on such
a line is read as git reads a trailer's: any letter case, spaces or tabs after the colon or none, the value stripped.
Spaces or tabs before the colon count too (`Swarm-Task : <task>`), and a value folded onto the next lines that start
with more spaces or tabs is joined as git joins it, on `Story:` and `Part-of:` lines as well. It is still a whole
line: a mention in the middle of a line names nothing. A trailer-less merge with an active ledger-corrections row
attributes the commits it brings, for the swarm list as for `check`. That task's branch is no longer listed in progress,
and the task is listed once, `on-trunk` (`reverted` once a revert undoes the commit), under
its own story. That story is the one its `swarm/<task>` branch's deliveries name, while that branch is on origin and
that story has a file. Otherwise it is each story named on a `Story:` or `Part-of:` line in the same paragraph of the
commit message as the task's `Swarm-Task:` line (paragraphs are split on blank lines: a `* ` paragraph of GitHub's
squash body, or the trailer block). Otherwise it is the commit's own stories. So deleting the branches after a landing
moves nothing, and a commit that belongs to a story never lists a task under no story. A shallow clone reading a
snapshot drops the in-progress entries such a commit lands by the same rule, corrections rows included, and every
in-progress entry of a story a commit since names.

The lists hold at most 10000 entries in all stories together (`SWARM_ENTRIES`; the environment variable
`KEELOKIT_SWARM_ENTRIES` can lower it, never raise it). Past that the list is cut, and `swarm.error` says it was cut
at that number. `show` then says so in a note under the deliveries, `show --json` gives the same text as
`swarm_error`, and a shallow clone's `--json` gives the error the snapshot stored.

Each entry: `{task, state, branch, head, commits (oldest first), authors (sorted), convoy}`, one per story, task,
state and convoy; `authors` are the commits' author names as recorded (no mailmap),
cut to 200 characters (control characters, tabs and newlines shown as `?`). A task id is `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`; a commit on a swarm branch with none, or with two
different ones, is no delivery, nor is one on a branch outside `swarm/<task>`. `--json` adds `swarm: {error}` (null, or why
the lists are empty or cut: whatever goes wrong reading Swarm's trailers is never a crash). `show` lists the deliveries
under *swarm deliveries* (task · state · branch@head · convoy · authors), and under each listed commit every task it
holds and its author; `show --json`'s commits add `author`, `swarm_tasks` (every task of the story's list the commit
holds, in order) and `swarm_task` (the first of them, or null). A snapshot carries the lists; an entry of the wrong
shape (a key missing or extra, a control character, tab or newline in a name) is left out, never the snapshot; a shallow clone
whose snapshot is behind the trunk leaves out the snapshot's trunk deliveries (on-trunk, reverted) when a revert
landed since, or may have (a history it cannot read back, a rewritten trunk): it cannot vouch for them now.

**`ledger.py take <ID>` with Harbor**: when `git config --local harbor.py` names an absolute path to a file called
`harbor.py` (Harbor records it when it adopts a project) and `harbor.py story take --help` exits 0 (asked by
feature, never by version), `take` first runs `harbor.py story take <ID>`: exit 0 is the take (its line is relayed,
then `keelokit.story` is set); exit 1 is Harbor's refusal (`STORY_TAKEN`, `STORY_ON_TRUNK`, …), relayed as one line,
exit 1, nothing set; any other exit, or no answer in `KEELOKIT_HARBOR_SECONDS` (default 180), is exit 2, nothing
set. An unregistered session's take is Harbor's check only (its `worker register --story` is the real take).
`take --clear` runs `harbor.py story release <ID>` of the worktree's story; the worktree is cleared whatever
Harbor says, and a release Harbor did not make is exit 1 (2 without an answer). The session id goes to Harbor as
Harbor reads it (`HARBOR_SESSION`, `CLAUDE_SESSION_ID`), else `CLAUDE_CODE_SESSION_ID` handed over as
`HARBOR_SESSION` (never as an argument). Without Harbor,
or with one without `story take`, `take` is as before.

## Plan

| Phase | Stories | Gate | Release |
|---|---|---|---|
| 0 — read well | LEDGER-001, LEDGER-002 | On a `--depth 30` clone of this repo the doctor says 16/20 after the hook, or that it cannot; never 3/20. The hook's time is measured on a fresh clone of a large project | (with phase 1) |
| 1 — the ledger, read-only | LEDGER-003, 004, 015, 005, 006, 007 | This repo's backfill accepted (by Leo, or in `mixed` mode with Leo's queue), `ledger.py check` with no error, and a fresh session answers "is HARN-020 done, and why did it end up that way?" by citing `ledger.py show` | Keelokit 0.15.0 |
| 2 — the fact always exists | LEDGER-008 to LEDGER-012 | `scripts/test-template.sh` walks a generated project from `take` to `in-production` against a local remote, with nobody writing a state | Keelokit 0.16.0 |
| 3 — Harbor and Swarm | HRB-1..3 (Harbor), SWM-1..3 (Swarm, can run alongside phase 2), LEDGER-013, LEDGER-014 | In a test project with Harbor and a swarm, a convoy carrying a swarm delivery lands and `ledger.py show` says each piece's story, who made it and which convoy sailed it | Keelokit 0.17.0, Harbor 0.6.0 |

Keelokit's stories are built one at a time (`[run] build = "serial"` here, and almost all of them touch
`ledger.py` or the doctor); their waves are 5 to 19 so no two share one (LEDGER-015 is wave 9).

### Versions and compatibility

| Version | Brings | Needs | On upgrade |
|---|---|---|---|
| Keelokit 0.15.0 | LEDGER-001..007, LEDGER-015 | — | `harness-upgrade`; write `[ledger] since`; choose `[ledger.approval] mode`; `ledger.py backfill --propose`, then the review |
| Keelokit 0.16.0 | LEDGER-008..012 | 0.15.0 | `harness-upgrade` brings the hooks, the CI step and job, the deploy jobs; `enforce = "warn"` in an adopted project, `block` in a generated one; CHANGELOG *Upgrading from 0.15.x* |
| Harbor 0.6.0 | HRB-1..3 | Keelokit 0.16.0 for the new parts; with an older one it behaves as 0.5 | `claude plugin update`; the logbook stays `schema = 1` (`story` on workers is an optional key) |
| Swarm: protocol v3, section 27 | SWM-1..3 | — unless SWM-1 finds that an unknown task field breaks older tools: then a new protocol version and `migrate` | update each swarm repo's template |
| Keelokit 0.17.0 | LEDGER-013, 014 | Harbor 0.6.0, Swarm section 27 | `harness-upgrade` |

Releases follow [releasing.md](releasing.md): a CHANGELOG line per story under `## Unreleased`,
`scripts/release.sh X.Y.Z` only when Leo asks, the CI's "update from" row moved to the new tag. A scan
finding from the plugin directory (the new hooks, the `core.hooksPath` change) gets a real fix or a line in
the submission notes.

### Measuring, switching to block, going back

- Measured with `ledger.py check --json`: the share of unattributed commits on the trunk since `since`, the
  error-level differences, and the hook's history time (it prints it).
- A generated project and Keelokit itself start in `block`: almost every commit is made by an agent with
  the hooks on, which write the attribution themselves, so there is nothing to get used to.
- An adopted project starts in `warn` and moves to `block` after 3 days in a row with zero unattributed
  commits and zero error differences, with at least 20 commits in that window. The doctor recommends it;
  the coordinator (or a person) switches it.
- Going back: `enforce = "warn"`; a dated LEDGER-1 exception in `exceptions.toml`; `snapshot = ""`; Harbor
  and Swarm detect the ledger. A wrong correction row is cancelled with a `retract` row.

## Decisions (taken by Leo on 2026-11-22; 6 and 7 by the coordinator on 2026-11-23)

These change existing rules or invariants, so a person decided them (execution protocol: new invariants
and product rules wait for the human). All five were accepted as proposed. INV-007 and INV-008 are in
`docs/context/domain.md`; INV-005's new wording lands with LEDGER-003.

1. **INV-005 changes.** Today: a story is done iff a commit reachable from `main` carries its `Story:`
   trailer. Proposed: *a story is on the trunk iff a commit reachable from the trunk carries its `Story:`
   trailer, or an approved correction names it, and no revert of that commit is on the trunk.*
   (LEDGER-003, LEDGER-004) **Accepted.**
2. **New invariants**, proposed for `docs/context/domain.md`:
   - *INV-007: every commit that reaches the trunk after `[ledger] since` is attributed, by its own
     trailers or by a merge that brings it — class: consistency.* (LEDGER-009, LEDGER-010)
   - *INV-008: no row of `backlog/ledger-corrections.toml` already on the trunk changes or disappears —
     class: consistency.* (LEDGER-004) **Both accepted.**
3. **The SessionStart hook activates `core.hooksPath`.** Today the doctor says "a human runs
   `git config core.hooksPath .githooks`". Every cloud session is a fresh clone, so without this the git
   hooks never run there. Alternative: keep it human and rely on the pre-push and the CI. (LEDGER-009)
   **Accepted: the hook turns them on.**
4. **Corrections are accepted only by a person in their terminal** (like `guard-allow.toml` and Harbor's
   `convoy approve`). (LEDGER-004) **Accepted, then widened the same day:** the person may delegate the
   approval to agents with an adversarial review (`delegated` or `mixed`; LEDGER-015). `mixed` is the
   recommended mode for projects with critical areas.
5. **TRACE-1 and INV-1 skip reconstructed stories**, which predate those rules. (LEDGER-006) **Accepted.**

6. **Block from the start where nothing needs getting used to.** Generated projects and Keelokit start in
   `enforce = "block"`; adopted ones in `warn`, moving to `block` after 3 days with zero unattributed
   commits (at least 20). Replaces the earlier 14-day window, which only delayed the guarantee.
7. **Coordination is delegated.** On 2026-11-23 Leo delegated the coordination, the decisions and the
   merges of this plan to a coordinator session (`[run] mode = "auto"` in `.keelokit/state.toml`). It stops
   only for what a person must do: pressing Publish in the plugin directory, GitHub settings, the one-time
   commit that enables delegated approval of corrections (LEDGER-015, protected on purpose), and access to
   repositories outside the session.

## How to launch

Order: phase 0 → gate → phase 1 → gate → release 0.15.0 → phase 2 → gate → release 0.16.0 → phase 3.
Swarm's SWM-1..3 can start any time; Harbor's HRB-1 waits for Keelokit 0.16.0.

**Keelokit (this repo).** One session per story, in order (the decisions above are taken). The prompt,
and nothing more about process:

```
Read .keelokit/harness/agent-brief.md and docs/ledger.md, then /keelokit:build-story LEDGER-001.
```

Title it with `python3 .keelokit/bin/status.py title LEDGER-001`. `/keelokit` and `doctor.py --brief` say
which story is ready next. `[run] mode = "auto"`: the coordinator merges each story once its CI is green
 and starts the next.

**Harbor.** A session in `leosimini/keelokit-harbor`:

```
Read docs/ledger-phase6.md and docs/design.md, then build HRB-1 (and only HRB-1): tests in tests/test_phase6.py first, then the code, then docs and CHANGELOG. Verify with python3 -m unittest discover -s tests and scripts/test-with-keelokit.sh.
```

**Swarm.** The project's own swarm builds it: in `leosimini/enjambre-dev`, a session publishes SWM-1, then
SWM-2 and SWM-3, with the task texts in `docs/ledger-refs.md` of `leosimini/enjambre` (`swarm-ask`), or one
session builds them in order following that file.

**JOUNA, now and independent of Keelokit.** A session in that repo, in Spanish:

```
Lee el documento «Registro de historias y entregas de JOUNA» y hacé solo su fase 0: un hook de inicio que corra git fetch --unshallow antes de leer cualquier estado; que el tablero marque un tren como zarpado por el commit aplastado con la línea «Tren: N» en su mensaje; y cerrar las filas viejas T18, T23, T24, T26, T28 y T29. Medí además cuánto tarda en un clon nuevo `git fetch --filter=blob:none --unshallow origin main` y `git fetch --unshallow origin main`, y anotá los dos tiempos.
```

## Out of scope, on purpose

- GitHub Issues, Projects and the deployments API: nothing the agents need. A mirror can be added later on
  top of `ledger.py --json` without touching any of this.
- Project-level hooks in `.claude/settings.json` or `.codex/hooks.json`: opening a repo would run its code
  unchecked, against what HARN-004 is after. Accounts that work on a Keelokit project install the plugin;
  Swarm asks for it with `requires`.
- Reading the swarm repo from the ledger.
- Rewriting `main`'s history: what is missing is fixed with new rows, never by editing commits.
- Judging the quality of the why: the hooks make sure the body exists; whether it is useful is the
  reviewer's call in `build-story`.
- A lock without Harbor: without it, `in-progress` is a signal, and two sessions can take the same story
  (`check` shows it).
- The ledger in projects without Keelokit: a fleet that uses only Harbor's session layer has no stories.
- Other CI systems: the template ships GitHub Actions; the job and its permissions for another CI are
  written apart.
