+++
id = "HARN-029"
epic = "HARN"
title = "The doctor's own switches come from the trunk in a pull request"
wave = 33
depends_on = ["HARN-026"]
touches = ["template/.keelokit/bin/doctor.py", ".keelokit/bin/doctor.py", "template/.keelokit/bin/ux_gate.py", "template/.keelokit/verify-map.toml", "template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "tests/test_doctor.py", "tests/test_doctor_switches.py", "scripts/unit_shard.py", "docs/ledger.md", "docs/escapes.md", "template/docs/escapes.md", "template/docs/prelaunch-debt-ledger.md", "backlog/README.md", "template/backlog/README.md", "CHANGELOG.md", "backlog/stories/HARN-029-doctor-switches-from-the-trunk.md"]
dimensions = ["security", "logic", "integrity"]
invariants = ["INV-006"]
risky = true
+++
## Context
Found by HARN-026's cold breaker, round 1 (pre-existing, out of HARN-026's scope). Since HARN-026 a pull request is
judged by the base's doctor, but that doctor still reads some of its own switches from the pull request's tree:
- `.keelokit/ux.toml` (`[gate] enabled = false` turns off UX-3), a path that is not risky, so nothing asks a story;
- `check_ux` runs only when the pull request's own `.keelokit/bin/ux_gate.py` exists (template doctor.py `check_ux`),
  though it then runs the base's copy; deleting it is a risky change, so it needs a story and rounds, but the gate is off
  in that very pull request.

Direction: in a pull request (as the ledger reads `risky.toml` and `state.toml` from the base, ESC-312), the doctor
reads its switch files from the base commit, and asks whether a sibling exists next to itself, never in the tree.

## User story
As the person who owns the project, I want a pull request unable to switch off the checks that judge it, so that the
base's judge judges with the base's settings.

## Acceptance criteria
```gherkin
Scenario: [S1] A pull request that turns the UX gate off is judged with it on
  Given a trunk whose .keelokit/ux.toml enables the gate
  When a pull request sets [gate] enabled = false and changes a screen without captures
  Then the base's doctor reports UX-3

Scenario: [S2] A pull request that deletes ux_gate.py is still gated
  Given a trunk with .keelokit/bin/ux_gate.py
  When a pull request deletes it and changes a screen without captures
  Then the base's doctor reports UX-3
```

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, `Story: HARN-029` on the completing
commit, its breaker rounds recorded below.

## Scope as built
Grew with the breaker rounds and the coordinator's calls: the doctor's switches from the trunk (the original
direction), the ledger's `[ledger]` as the doctor runs it, the union rule for every presence gate (ESC-812), and the
stories done on the trunk judged by TRACE-1/INV-1 as the trunk has them (ESC-815, folded in after round 4).

## Audit — every switch the doctor reads in a pull request
Both copies of doctor.py (the template's and this repo's; the repo's has no UX-3, CI-2 or ux_gate.py) and ux_gate.py,
which the doctor runs. "Switch": a file or value that turns a check off, excuses it, or narrows what it looks at.
docs/ledger.md, "The base's switches", is the reference; S-ids are this story's tests (tests/test_doctor_switches.py).

| Read | Was (from the pull request's tree) | Now, in a pull request | Test |
|---|---|---|---|
| `.keelokit/ux.toml` `[gate]` (enabled, ui_paths, exempt_paths, evidence, critique) | turned UX-3 off or narrowed it | the base's whole file (the tree's must parse); UX-3 diffs against the base commit | S1, S3 |
| `.keelokit/bin/ux_gate.py` exists | deleting it skipped UX-3 | asked next to the doctor (the base's copy) | S2 |
| `.keelokit/profile.toml` `traits` | dropping a trait skipped rules with `needs`, and UX-3 (`ui`) | union of both sides; no profile on either side: every rule applies | S4, S8 |
| `.keelokit/harness/rules.toml`, `rules.local.toml` | dropping or remapping a rule skipped its enforcer | the base's rules as the base defines them, plus rules only the pull request has | S7 |
| `.keelokit/exceptions.toml` | any exception (free-text approver) excused a rule | active only when the base holds an active one for the rule too | S5, S6 |
| `.keelokit/critical.toml` areas | dropping an area skipped "touches critical area" | the base's areas join the pull request's | S9 |
| `.keelokit/verify-map.toml` `ci_only` | listing a job skipped CI-2 | CI-only only when both list it | S10 |
| `.keelokit/state.toml` `[ledger] snapshot` | `""` skipped LEDGER-1's snapshot jobs | checked unless both switch it off | S11 |
| `.keelokit/bin/ledger.py` exists | deleting it skipped CORRECTION_* and story states | asked next to the doctor | S12 |
| `.keelokit/state.toml` `[ledger]` as the ledger the doctor runs reads it (`stories`, `trunk`, `snapshot`, `id_from`) | `stories` pointing nowhere hid every done story from TRACE-1/INV-1 | `ledger.py --state-ref <base>` | S16, S23 |
| a rule's `when` path | deleting it switched the rule off | applies when the base has it (any spelling, through a link or a submodule) | S20, S27 |
| `.keelokit/verify-map.toml` itself, `scripts/verify.sh` | deleting either skipped CI-2 | the base's `jobs`; a deleted verify.sh the base has is an error | S18, S19 |
| `.prettierrc`, `package.json` exist | deleting either skipped FMT-1 | runs when the base has them | S24, S29 |
| UX-3's changed files (rename detection, `.gitmodules` `ignore`) | a screen moved into an exempt path, or an interface gitlink, read as unchanged | `--no-renames --ignore-submodules=none` | S25, S26 |
| a verify-map `step` name | `""` or a few letters mapped any job, the CI-only list's way round | whole words of a step's title | S28 |
| a trunk copy that can't be read | — | strictest, with a warning; unreadable trunk rules are an error | S13, S15, S21 |
| no base commit at all (the judge on no merge) | — | an error, every switch at its strictest | S14 |
| the project's own doctor in a pull-request job (`pnpm verify`) | — | reads the tree, as before: it is the pull request's code | S17 |

The union rule (the coordinator's, after rounds 1–3, ESC-812): every gate that runs a check by whether a file or path
exists goes through one helper, `present()`, true in a pull request when the tree or the trunk has it (the trunk side
looked up folder by folder, a link or a submodule on the way counting as there). The gates, both copies and ux_gate:

| Gate | Check it runs | Test |
|---|---|---|
| a rule's `when` paths | the rule | S20, S27 |
| `.keelokit/verify-map.toml` | CI-2 with the map (deleted: the trunk's `jobs`) | S18 |
| `scripts/verify.sh` | CI-2 (deleted while the trunk has it: an error) | S19 |
| `package.json`, `.prettierrc` | FMT-1 | S24, S29 |
| `docs/escapes.md` | the escape log's rows (deleted: an error) | S30 |
| `docs/prelaunch-debt-ledger.md` | DEBT-1 (deleted: an error) | S31 |
| `.keelokit/bin/run-local.sh` | RUN-1 (a note) | S32 |
| `.keelokit/ux.toml` (ux_gate) | UX-3 applies (settings stay the trunk's) | S33 |
| `ledger.py`, `ux_gate.py` | story states, corrections, UX-3: asked next to the doctor (the trunk's copies) | S2, S12 |
| `.keelokit/profile.toml` | missing on either side: every rule applies | S8 |

| a done story's file (`backlog/stories/*.md`: deleted, stripped, renamed, a scenario or an invariant dropped) | TRACE-1, INV-1: judged with the trunk's copy, the pull request's on top (ESC-815) | S34–S38 |
| the rows of `docs/escapes.md` and the debt ledger (emptied, hidden in a comment or fence, blanked) | the trunk's copy kept line by line, no Markdown read: non-row lines identical and in order, id rows in place with their cells (escape rows identical), new rows only under a delimiter, nothing but new rows after the last line, no markup added (`<`, `>`, `&`, control characters; a debt cell holding one unchanged), no link, ASCII ids, read as git stores them; unreadable trunk copy an error (ESC-814, ESC-816 to ESC-820) | S40–S63 |

No union needed where absence is itself an error: `docs/context/*` (domain.md's invariants included), the ledger's
hooks in `.githooks/`, an enforcer's target file or test, a critical area's path (its own file's check). Not gates:
`answers.yml` (which gates are shown), `.gitattributes` (FMT-1's note reads it; missing is the same note), the lockfile
(the package manager named in messages), ESLint's config and install (the judge runs no project code, HARN-002).

Read from the tree and not switches (they can't weaken a check the pull request is judged by): `[gates]` and
`answers.yml` (shown only); `[landing]` (a warning only); `[verify]` (shape only; verify_tools.py reads it from
origin/main); `guard-allow.toml` (the guard's; never excepts a doctor rule); `critical.toml` `mutation_break`
(scripts/mutation.sh's, unused by the doctor's verdicts); `[ledger]` `enforce`/`since` (shown; the step's own
`ledger.py check --ci` reads the base's `[ledger]`, ESC-317); `verify-map.toml` `jobs` and a rule's enforcer targets
(the content the checks judge); `run-local.sh` exists (RUN-1, a warning only). The commit line
`ux-gate: n/a — <reason>` is a per-change declaration the doctor reports as a warning for the reviewer, by design
(docs/ux-quality.md); unchanged. Local runs, a push to main and the plugin's hooks read the tree as before.

## Breaker rounds
- Round 1 · head a0979c30162e95ed3e4044328edf34d88e95049e · 6 findings (2 HIGH, 4 LOW): ESC-800, ESC-801, ESC-802, ESC-803, ESC-804, ESC-805 · fixed in the commit that records this round
  - HIGH, in scope (ESC-800): the doctor's ledger calls read the pull request's `[ledger]` (`stories`), hiding done
    stories from TRACE-1/INV-1; now `ledger.py --state-ref <base>`.
  - HIGH, fail-closed, in scope (ESC-801): any `doctor --ci` in a pull-request job (the template job's `pnpm verify`)
    went strict; now only the base's judge (not the project's own copy) reads the trunk's switches.
  - LOW, in scope (ESC-802, ESC-803): deleting verify-map.toml or verify.sh softened CI-2; deleting a rule's `when`
    path skipped it (pre-existing, called content). Now the trunk's.
  - LOW, in scope (ESC-804): unreadable trunk rules fell back to the pull request's; now an error.
  - LOW, fail-closed (ESC-805): a non-UTF-8 ux.toml/profile.toml crashed ux_gate.py; now a UX-3 error.
  - Known limitation, fail-closed, pre-existing: a ux.toml that is a link to an endless file (/dev/zero) hangs ux_gate
    until the job's timeout. Held: base_text (fixed paths, links and gitlinks unreadable, no ref shadowing), no
    replace objects or attributes reach the reads, the combination rules, `--base` validated, unit suites under the
    pull-request environment. Probes: /tmp/breaker1-HARN-029/probes/.
- Round 2 · head 169bea69bbf37c75ac56cd1383fa2c715802ff96 · 2 findings (1 MEDIUM, 1 LOW): ESC-806, ESC-807 · fixed in the commit that records this round
  - MEDIUM, in scope (ESC-806): deleting `.prettierrc` skipped FMT-1 (the class of ESC-802); now on while the trunk has it.
  - LOW, pre-existing (ESC-807): UX-3's diff followed renames into exempt paths; now `--no-renames`.
  - Outside this story, to the coordinator's backlog (pre-existing content checks, not the doctor's switches): CI-1 and
    FLAKY-1 compare a job or config by name only (LOW); the base's judge checks no lint enforcer (LOW, HARN-002 by
    design). Known limitation, fail-open, LOW: the trunk's critical areas match by path, and `touches` is
    self-declared. Held: no way around the switch handling (rules, exceptions, traits, ux.toml, verify-map, snapshot,
    `--state-ref`, siblings, base reads, being taken for the project's own copy). Probes: /tmp/breaker2-HARN-029/probes/.
- Round 3 · head 4a9a25d2508e2bb21dbb1e5aca61d3e9a98d0674 · 4 findings (1 MEDIUM, 3 LOW): ESC-808, ESC-809, ESC-810, ESC-811 · fixed in the commit that records this round
  - MEDIUM, pre-existing, in a tool the judge runs (ESC-808): UX-3's diff honoured the pull request's `.gitmodules`
    `ignore`; now `--ignore-submodules=none`.
  - LOW, in scope (ESC-809): whether the trunk has a `when` path missed submodules, links and other spellings; now
    looked up folder by folder, failing closed.
  - LOW, pre-existing (ESC-810): an empty or partial verify-map `step` mapped any job; now whole words of a title.
  - LOW, in scope (ESC-811): deleting package.json skipped FMT-1; now on while the trunk has it.
  - The cap is reached with these fixes not yet attacked (all tighten); the coordinator decides on a round past it.
    Held: telling a judge run apart, the rules, exceptions, traits, areas, ci_only, snapshot and `[ledger]`
    (`--state-ref`) combinations, ux.toml, the siblings, base reads, no traceback, no red in this repo's pull-request
    CI, non-pull-request runs. Probes: /tmp/breaker3-HARN-029/probes/.
- Round 4 · head 583009e462805228d3a080027c7982e8e1e65073 · 4 findings (1 HIGH, 3 LOW): ESC-813, ESC-814, ESC-815 · fixed in the commit that records this round
  - Rounds past the cap: the coordinator's call (2026-12-01), not a person's Decision; scoped to the union rule,
    at_base and ux_gate's diff.
  - HIGH, in scope (ESC-815, folded in by the coordinator): TRACE-1/INV-1 read only the tree's story files; now a
    story done on the trunk is judged with the trunk's copy, the pull request's on top.
  - LOW, in scope (ESC-813): a leading `:` read as pathspec magic in the trunk lookups; now literal.
  - LOW, in scope (ESC-814): emptying the escape log or debt ledger dodged ESC-812; now every trunk id must remain.
  - LOW, pre-existing, to the coordinator's backlog: UX-3 takes a touched file of an old, complete evidence piece as
    evidence for a new screen. Held: the other union gates, at_base's spellings and object types, ux_gate's diff
    against attributes, .gitmodules and config. Probes: /tmp/breaker4-HARN-029/probes/.
- Round 5 · head 1d7b7cd3618559bc23e60a568b393ed5f3c82664 · 5 findings (2 MEDIUM, 3 LOW): ESC-816 · fixed in the commit that records this round
  - Past the cap, the coordinator's call (2026-12-01); scoped to the done stories, literal lookups and kept rows.
  - MEDIUM, in scope: a trunk escape or debt row hidden in an HTML comment or a fence still counted; MEDIUM,
    pre-existing: four-digit ids matched nothing; LOW: a row's cells could be blanked; LOW: an unreadable trunk copy
    was a warning or nothing; LOW, pre-existing: MIG-1's trunk listing read pathspec magic. The spot kept producing
    findings, so the coordinator approved a simpler rule (ESC-816): the escape log append-only, line for line, as
    rendered table rows; debt ids kept as rendered rows; `\d{3,}`; unreadable is an error; MIG-1 literal.
  - Known limitations: a typo fix in an old escape row is red until a person merges it (fail-closed); a debt row's
    cells can be blanked (LOW, DEBT-1 judges what is left). Held: the done stories as the trunk has them (subfolder,
    case, link, upkeep label, id change, the folder replaced by a file), literal pathspecs on every trunk lookup.
    Probes: /tmp/breaker5-HARN-029/probes/.
- Round 6 · head 65e005587f0c74bb6f710c27565c993cbef45a08 · 9 findings (5 HIGH, 2 MEDIUM, 2 LOW): ESC-817 · fixed in the commit that records this round
  - Past the cap, the coordinator's call (2026-12-01); scoped to the escape-log and debt-ledger rows.
  - HIGH ×5, MEDIUM ×2, in scope: the judge's own Markdown reading differed from GitHub's (HTML blocks, header width,
    fence closers, comments before fences, Python-only line breaks, a narrowed header hiding cells, a `<!--` in a
    cell); LOW: odd trunk layouts unprotected, duplicate ids. The second round in a row in this spot: the coordinator
    approved a structural rule with no Markdown read (ESC-817): the trunk's copy kept line by line.
  - Known limitations, fail-closed (a person merges them): a typo fix in an old escape row, re-indenting a table, a
    row without its leading `|`, any edit of a line above the last row. LOW: a debt row's cells can be blanked.
    Probes: /tmp/breaker6-HARN-029/probes/.
- Round 7 · head 74dc6d33376e0cd3317325f4114b8b3954c5e06f · 5 findings (1 HIGH, 1 MEDIUM, 3 LOW): ESC-818 · fixed in the commit that records this round
  - Past the cap, the coordinator's call (2026-12-01); scoped to the line-by-line rule.
  - HIGH, in scope: HTML in a new row or a changed debt cell folded later rows into a collapsed block in the browser.
    MEDIUM/LOW: forged duplicate ids after the last line (a leading space, an entity); a link definition appended
    after the last line rewrote rows as shown; a new row between an id-row header and its delimiter. Fixed by the
    coordinator's tightening (ESC-818): nothing added holds `<`, `&` or a control character; after the last line only
    blank lines and plain new rows; a new row only under a delimiter; the doctor splits lines and cells as GitHub.
  - Known limitation, fail-closed: a new row without its trailing `|`. Stopping rule for this spot (the
    coordinator's): the guarantee is text-level; a finding only about how GitHub or a browser renders the trunk's own
    content is recorded as a known limitation. Probes: /tmp/breaker7-HARN-029/probes/.
- Round 8 · head 91a931f55b2ef96f2b63e44038b1aa52c5ba37d7 · 5 findings (1 MEDIUM, 3 LOW, 1 LOW fail-closed): ESC-819 · fixed in the commit that records this round
  - Past the cap, the coordinator's call (2026-12-01); scoped to the text-level rule.
  - MEDIUM: the tree's file replaced by a link to a copy (the judge followed it). LOW: an added `>` could close a trunk
    HTML block; a tail line of Unicode blanks or controls read as blank; Unicode-digit ids forged duplicates. LOW,
    fail-closed: a debt row holding its own `<` or `&` could not change its status. All fixed (ESC-819).
  - Notes, outside the text-level guarantee (the coordinator's stopping rule): rows appended after a trunk paragraph
    may join an inline opener in the trunk's own text; how GitHub renders the trunk's own content. Probes:
    /tmp/breaker8-HARN-029/probes/.
- Round 9 · head 993fb84307ad88e1008347b106e2f21e26b15431 · 2 findings (1 HIGH, 1 MEDIUM): ESC-820 · fixed in the commit that records this round
  - Past the cap, the coordinator's call (2026-12-01); scoped to the round-8 fixes.
  - HIGH: the two files were read from the checkout, which a pull request's attributes can make differ from the stored
    blob; now read as git stores them. MEDIUM: a debt row could move its own markup characters; now a cell holding
    one stays byte-identical.
  - Residual, to the coordinator's backlog as its own story: every other doctor check reads the checkout, which a pull
    request's attributes can make differ from the stored blobs (a class on main already). Probes:
    /tmp/breaker9-HARN-029/probes/.
- Round 10 · head fd85ee895c0fc1963947b6eb5cdea5f4655f945c · clean
  - Past the cap, the coordinator's call (2026-12-01); scoped to the round-9 fixes (the stored blobs, markup cells).
  - Held: HEAD is the merge that lands (the judge runs first, no replace refs or grafts fetched), every stored-copy
    shape (another encoding, a link, another case, duplicate entries, a submodule) is an error, cells split as GitHub
    splits them, a markup cell can't change or merge, no false red on an append or a status change.
  - Notes, to the coordinator's backlog: the doctor's git reads honour replace objects (the ledger's run with them
    off; none reach CI); a merge GitHub rebuilds after main moves is landed unjudged unless branches must be up to
    date (the general class); a changed debt cell may still add plain Markdown (an image, a link). Probes:
    /tmp/breaker10-HARN-029/probes/.

