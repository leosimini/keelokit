# Dashboard drill-down — design

Status: proposal (2026-12-04). Prototype: `prototypes/drilldown/` (open it as described in §7). Nothing here
changes the plugin yet. §8 proposes the epic that would.

The current layout is v2 (§9, `prototypes/drilldown/v2/`); §4 describes the first prototype.

Who takes part and how a person directs them (Harbor, Swarm, the bridge, intents) is in
`docs/dashboard-agents.md`, which also adds DASH-009..016.

The dashboard today is one long page by stage (`skills/project-dashboard/scripts/dashboard.py`). This design
turns it into cascading panels, like Claude Desktop: each click opens a panel to the right, older panels fold
into narrow rails, and a breadcrumb holds the whole path. The page fills in as the project moves, from the
intake interview to the last breaker round, and it shows what runs now.

## 1. Levels

```
Project
├─ Now (live): sessions, worktrees, branches off the trunk, Harbor convoys, Swarm deliveries
├─ Stage: Intake → context file · gap GAP-nnn · invariant INV-nnn
├─ Stage: PRD → scope line SC-nnn · journey JRN-nnn · metric MET-nnn · quality target NFR-nnn
├─ Stage: Stack → app · decision
├─ Stage: Backlog / Build → epic → story
│                                   ├─ done-contract (dimensions, invariants, serves, nfrs, touches)
│                                   ├─ scenario S<n> → tests that cite it
│                                   ├─ session → role runs → commits
│                                   ├─ breaker round → findings → escape ESC-nnn
│                                   ├─ attempt (Dropped:) · branch · Harbor delivery · Swarm task
│                                   └─ commit
└─ Stage: Ship → version → stories · escapes by month · bug bash → finding · pending decision
```

Any id is also a door sideways: an invariant lists the stories that keep it, an escape names its story, a
scope line lists the stories that serve it.

## 2. Data inventory

This repo runs on its own harness, so it is the example. Counts are from `main@fa24244`.

### What exists, and where it is read

| Level | What there is | Source | How it is read |
|---|---|---|---|
| Project | name, mode (`harness` or `project`), description | `.keelokit/answers.yml` | text |
| Project | gates with their dates; run mode and build mode | `.keelokit/state.toml` `[gates]`, `[run]` | TOML |
| Project | trunk, trunk sha, whether the history is complete | `ledger.py --json` (`trunk`, `history`) | JSON |
| Project | plugin version | `.claude-plugin/plugin.json` | JSON |
| Intake | 5 context files with their sections | `docs/context/*.md` | Markdown headings |
| Intake | gaps: id, file, owner, question, blocking (1 here) | `docs/context/gaps.md` | table |
| Intake | invariants: id, level, text, class (8 here) | `docs/context/domain.md` | `- [INV-nnn] [MUST] … — class:` |
| PRD | problem, users, metrics, scope In/Out | `docs/prd.md` | Markdown; no ids before PLAN-001 |
| PRD (PLAN) | SC-nnn with bucket In/Later/Out and priority, JRN-nnn, MET-nnn, NFR-nnn | `docs/prd.md` | ids (PLAN-001, PLAN-002) |
| PRD (harness) | metrics, out of scope, users | `docs/context/product.md` | tables, no ids |
| Stack | apps and why; deviations | `docs/stack.md`, `docs/decisions/` | Markdown (absent in harness mode) |
| Backlog | epics: goal, serves, outside (3 here) | `backlog/epics.md` | first table |
| Story | id, epic, title, wave, depends_on, touches, dimensions, invariants, origin | `backlog/stories/*.md` front matter | TOML |
| Story (PLAN) | `serves = [SC-…, JRN-…]`, `nfrs = [NFR-…]` | front matter | TOML (PLAN-001, PLAN-002) |
| Story | context, "does NOT do", user story, scenarios `[S<n>]`, testable units, definition of done | story body | Markdown sections |
| Story | addenda and results (what was built differs) | story body | `## Addendum — <date>` headings |
| Story | breaker rounds: n, head, findings, severities, ESC range, fix (253 rounds in 20 stories) | story body `## Breaker rounds` | `- Round <n> · head <sha> · …` (ledger's `ROUND_LINE`) |
| Story | state (defined … in-production, unknown), since (exact or not), commit, version, environments | `ledger.py --json` | JSON, from git |
| Story | commits with kind (Story/Part-of), date, subject, body, `Claude-Session:` (848 commits, 42 sessions) | `ledger.py show <ID> --json` `why.commits` | JSON |
| Story | escapes and bug-bash findings that name it; corrections; convoy events | `show --json` `why` | JSON |
| Story | abandoned attempts (`Dropped:`), origin branches with `Part-of:`, Harbor workers, delivery, Swarm tasks | `ledger.py --json` `attempts`, `branches`, `workers`, `delivered`, `swarm` | JSON (all empty here) |
| Scenario | the tests whose title cites `<ID>.S<n>` (335 of 341 scenarios have one) | `tests/` (projects: their test files) | grep, as doctor TRACE-1 does |
| Live | worktrees and the story each one took | `git worktree list`, `git config --worktree keelokit.story` | git |
| Live | branches with commits off the trunk (6 here) | `git for-each-ref`, `rev-list` | git |
| Live | sessions per worktree, verify lock, CI health, last verify | `.keelokit/bin/status.py` (projects; this repo has no copy) | text only today |
| Live | convoys, vessels, seals, workers, watch | `origin/harbor/log` | TOML via the ledger (no logbook here) |
| Ship | versions per story; tags | `ledger.py --json` `version`; `--release vX.Y.Z` | JSON |
| Ship | escapes: id, date, found by, what, class, check (619 rows) | `docs/escapes.md` | table |
| Ship | bug bashes: findings (lens, severity, status, fix), pending decisions (50 and 17 here) | `docs/bugbash/<date>/report.md` | tables and `- **ID** —` lines |

### What does not exist today and would have to be recorded

| Missing | Today | Why the panel needs it |
|---|---|---|
| **Which subagent ran which role**, when, with which model, how long, how many tokens, with which verdict (DONE / NOT DONE, BLOCKING, BROKEN, clean) | Nothing. The coordinator and all its subagents sign with one `Claude-Session:`. The role is guessed from the commit subject (the prototype labels it "inferred"). | The session → role → result level is the heart of "who did what". |
| **Breaker findings as data**: id, severity, class, status (fixed, residual, moved to a story) | One text line per round; severities and the ESC range are inside free text. | A round panel lists findings and links each to its escape. |
| **Scenario results**: pass or fail per run, and the commit where its test first appeared | Only the test's existence (TRACE-1). | Proves verifier A wrote the test before the builder (red first). |
| **The intake interview**: questions, answers, and which context line each answer produced | Only the result in `docs/context/` with source tags S1..S4. | The intake panel starts with the conversation, not just its output. |
| **What runs now** across machines: session, story, role, step, since when | `status.py` sees this machine; Harbor sees workers that hold a story; nothing says the step. | The "Now" panel. |
| **Stage timeline**: when a stage started and who approved it | Gate dates only (a day, no person, no start). | History and "waits for you since". |
| **Stable PRD ids and `serves`** | Arriving with PLAN-001, PLAN-002 (branch `claude/epic-carson-177wtr`, not on origin when this was written). | PRD → epic → story coverage. |

The proposal for the first three: a **run log** per story, `docs/runs/<ID>.jsonl`, appended by build-story at each
step and committed with the story's commits (append-only, like `docs/escapes.md`). One line per role run:

```json
{"step": "5b", "role": "breaker", "mode": "C", "agent": "HARN-034 · cold breaker 12", "model": "opus",
 "head": "2deb183949c8", "started": "2026-12-01T10:02:11Z", "ended": "2026-12-01T10:31:40Z",
 "verdict": "findings", "findings": [{"id": "R12-1", "severity": "MEDIUM", "escape": "ESC-566", "status": "fixed"}],
 "session": "https://claude.ai/code/session_…"}
```

It lives in git, so the ledger can read it like everything else (`show --json` gains `runs`), and a cut history
says unknown as it does today. Tokens and duration are what the coordinator sees when the Agent tool returns; it
writes what it has and leaves out the rest. The intake interview goes to `docs/context/intake.md` with Q-nnn ids
that context lines cite. Live state stays out of git: `status.py --json` and Harbor's logbook.

## 3. Panels

Every panel has the same frame: eyebrow (the level and a qualifier), title (display face), one-line subtitle,
an optional status pill, a close button, then sections. Rows are buttons; the row whose panel is open to the
right is marked (`aria-current`, a left bar).

| Panel | Shows | Opens |
|---|---|---|
| Project | Now (summary), stages with status dot, date and one-line summary, the ready story, the record's health | Now, a stage, a story |
| Now | worktrees and their story, branches off the trunk with their stories, Harbor convoys and workers, Swarm tasks; "as of" time | a branch, a convoy, a story |
| Intake | context files, gaps (blocking first), invariants; later the interview | a file, a gap, an invariant |
| PRD | scope by bucket and priority, journeys, metrics with target and date, NFRs; coverage (PLAN-006) | a line → the stories that serve it |
| Backlog / Build | state bar from git, epics with progress, the last stories to reach the trunk | an epic, a story |
| Epic | goal, serves, outside, progress, stories by wave with state | a story |
| Story | state and since, version, commit, depends on; done-contract; does NOT do; scenarios with test status; testable units; sessions; breaker rounds as a strip (height = findings, green = clean); escapes; commits; addenda | a scenario, a session, a round, an escape, a commit, an invariant, a dependency |
| Session | link to claude.ai, time span, roles with counts, its commits; with the run log, one row per role run | a run, a commit |
| Breaker round | head attacked, severities, summary, findings → escapes | an escape |
| Ship | versions, escapes by month, bug bashes | a version, a bug bash |

## 4. Stacking, collapsing, breadcrumbs, links

- **Width.** A panel is 360 px; the last one grows to fill, from 400 to 720 px. When everything doesn't fit, the
  leftmost panels fold into 44 px rails with their number and their title written vertically. The rule is
  simple: fold from the left until the rest fits. On a wide screen with room left, a dashed ghost panel says
  "pick a row to open its detail here".
- **Rails.** Clicking a rail goes back to that level and keeps its open child, so the window slides left
  without losing the context. A rail is a button labelled "Back to <title>".
- **Close.** × closes a panel and everything to its right. Esc closes the last one.
- **Breadcrumb.** In the sea band, always the full path; each crumb goes back to its level. It scrolls sideways
  on a phone and never makes the page scroll.
- **Deep links.** The path is the URL hash: `#/stage/build/epic/HARN/story/HARN-034/round/12`. Back and forward
  move through it. A link to something that no longer exists opens as far as it resolves and says what it
  didn't find. The hash is not a store: the page reads it, nothing else.
- **Artifact caveat.** An Artifact page runs in a frame; whether its hash reaches the address bar, and whether a
  link with a hash opens the frame at that hash, has to be checked on claude.ai (DASH-005). If it doesn't, the
  page offers "copy link" with the path as a query the shell reads, and keeps the last path per viewer in
  `localStorage` (a convenience only).

## 5. Live and historical, and how the page fills in

- **Historical facts** come from git and the files. They are true at `trunk@sha`, which the sea band shows
  with the time the data was built ("data from 3 minutes ago · main@fa24244").
- **Live facts** (Now, a worker on a story, a convoy assembling) carry their own "as of" and a green dot. They
  never change a story's state: the ledger decides that, the live layer only adds information, as Harbor and
  Swarm already do in the ledger.
- **Filling in.** Each level appears when its source does:

| Moment | What appears |
|---|---|
| `project-new` starts | Project panel, all stages "not started", Intake "in progress" with the interview as it goes |
| intake approved | context files, gaps, invariants; PRD "in progress" |
| PRD approved | scope, journeys, metrics, NFRs with ids |
| stack, skeleton | apps, decisions; Build shows "no backlog yet" |
| backlog approved | epics, stories by wave, all "defined" or "ready"; PRD coverage |
| `build-story` takes a story | Now shows the worktree and session; the story turns "in progress"; its run log grows a row per role |
| breaker round | a bar on the story's strip, a round panel, escapes |
| story lands | state "on trunk" with its date; later "in version vX.Y.Z" |
| bug bash | Ship gains a bug bash with findings and pending decisions |

- A stage that doesn't apply (PRD and Stack in harness mode) says why and shows what stands in for it
  (`docs/context/product.md`). It is a dashed dot, not a gap.
- **Empty states** say what will fill them and which command does it ("Nobody took it. `/keelokit:build-story
  HARN-023` starts it"). Missing records are shown as such, in a foil callout ("Not recorded today: …"), so the
  page never makes up a role, a model or a result.
- **Loading.** The shell renders at once with skeleton rows; data comes embedded (static page) or from the
  ArtifactData document (live page). If it can't be read, the panel says so and how to fix it.

## 6. Accessibility and phones

- Each panel is a `section` labelled by its heading. Opening one moves focus to its heading and a polite live
  region says "Opened: <title>". ← and → move between panels; Tab moves inside one; Esc closes the last.
- Rows are real buttons, at least 40 px tall. State is never colour alone: every dot sits next to a word or a
  pill. Text keeps the contrast rules of `references/design.md` (AA in both themes); the prototype uses its
  tokens unchanged.
- `prefers-reduced-motion` removes the slide-in. Rails and the breadcrumb have text labels.
- **Phone (under 720 px).** One panel at a time, full width, no rails, no ghost. The panel shows "‹ <parent>"
  above its eyebrow; the breadcrumb stays in the sea band, scrolled to its end. The "as of" text shrinks to its
  dot. No horizontal page scroll at 320 px.

## 7. How it fits the current dashboard

- It stays a static page that `dashboard.py` generates and the Artifact tool publishes: no server. The drill-down
  is a new view of the same page, built from the same `collect()` facts plus `ledger.py show --json` per story.
- **Not live:** the data is embedded in the page as a JSON script element. For this repo the whole set is
  1.1 MB (59 stories, 848 commits, 619 escapes), well under the 16 MB Artifact limit.
- **Live:** the shell is published once; the data goes to ArtifactData. Today one document `dash/ops` holds the
  page. The drill-down adds `dash/drill` (project, stages, epics, story summaries; small) and one document per
  story, `dash/story-<ID>`, read when its panel opens. A refresh rewrites only the documents that changed.
- The operational view (`render_ops`) stays the landing panel's content: next step, what waits for you, Ask
  Claude. The drill-down is what opens from it.

### The prototype

```bash
python3 prototypes/drilldown/build_data.py                  # writes data.json from this repo (about 30 s)
cd prototypes/drilldown && python3 -m http.server 8000      # then open http://localhost:8000
# or, without a server: one file with the data inside
python3 prototypes/drilldown/build_data.py --inline /tmp/drilldown.html   # v1, open it with file://
python3 prototypes/drilldown/build_data.py --inline /tmp/v2.html --page prototypes/drilldown/v2/index.html   # v2
```

`data.json` is not committed: it quotes GAP-001's text, which names a lint-suppression comment, and the
guard refuses that in any added file (QA-4). Generate it first. `?theme=dark` or `?theme=light` forces a theme. Screenshots are in `prototypes/drilldown/shots/`. The prototype
reads real data only; where a record doesn't exist it says so. `scripts/package.sh` leaves `prototypes/` out of
the plugin zip.

## 8. Proposed epic: DASH

| Epic | Goal | Serves | Outside it |
|---|---|---|---|
| DASH | A person follows a project from the intake interview to each role's run in panels that open to the right, every fact read from git and the files, and what is missing said as missing | product.md: a founder who has never run a software project sees where it is and why | A server; editing the backlog from the page; other stacks |

Order: DASH-001 and DASH-002 record what is missing; DASH-003 and DASH-004 build the view; the rest add to it.
Almost all touch `dashboard.py`, so one per wave, after the session now changing it lands.

| Wave | Story | Title | Depends on |
|---|---|---|---|
| 1 | DASH-001 | Each role run of a story is recorded in its run log | — |
| 2 | DASH-002 | The ledger reads the run log and the breaker rounds as data | DASH-001 |
| 3 | DASH-003 | dashboard.py computes the drill-down data | DASH-002 |
| 4 | DASH-004 | The dashboard opens panels to the right | DASH-003 |
| 5 | DASH-005 | Deep links, and per-story data in the live page | DASH-004 |
| 6 | DASH-006 | The Now panel: sessions, worktrees, convoys and deliveries | DASH-004 |
| 7 | DASH-007 | The intake interview is recorded and shown | DASH-004 |
| 8 | DASH-008 | The PRD panel with coverage from serves | DASH-004, PLAN-001, PLAN-006 |

### DASH-001

~~~~markdown
+++
id = "DASH-001"
epic = "DASH"
title = "Each role run of a story is recorded in its run log"
wave = 1
depends_on = []
touches = ["skills/build-story/SKILL.md", "agents/verifier.md", "agents/reviewer.md", "agents/breaker.md", "template/.keelokit/harness/agent-brief.md", ".keelokit/bin/ledger.py", "template/.keelokit/bin/ledger.py", "tests/test_ledger.py", "docs/ledger.md", "CHANGELOG.md"]
dimensions = ["logic", "data", "dx", "docs"]
invariants = []
+++
## Context
Every role of build-story runs as a subagent, but nothing records which one ran, with which model, how long and
with which verdict: they all sign with the coordinator's `Claude-Session:`. The coordinator appends one JSON line
per role run to `docs/runs/<ID>.jsonl` (step, role, mode, agent description, model, head, start, end, verdict,
findings with severity and escape, session) and commits it with the story's commits. `ledger.py hook msg` checks
nothing new; `ledger.py check` reports a malformed line (RUNLOG_INVALID) and an edited or removed line already on
the trunk (append-only, like docs/escapes.md).

Does NOT do: record tokens the Agent tool doesn't return; record runs outside build-story; read the log (DASH-002).

## User story
As a person following a story, I want each role's run on record, so that I can see who did what and with what result.

## Acceptance criteria
```gherkin
Scenario: [S1] A role run leaves a line
  Given build-story runs the reviewer on HARN-099
  Then docs/runs/HARN-099.jsonl gains one line with role "reviewer", the model, the head, start and end, and the verdict

Scenario: [S2] A cold breaker round leaves its findings as data
  Given round 3 finds 2 findings, one fixed with ESC-700 and one a residual
  Then its line lists both with severity and status, and the first names ESC-700

Scenario: [S3] A malformed line is reported
  Given a line that is not JSON, or lacks role, head or verdict
  Then ledger.py check reports RUNLOG_INVALID naming the file and line

Scenario: [S4] The log is append-only
  Given a line of docs/runs/HARN-099.jsonl already on the trunk
  When a commit edits or removes it
  Then ledger.py check reports RUNLOG_EDITED
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| line schema, append-only check | unit, synthetic repos | tests/test_ledger.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, a CHANGELOG line, `Story: DASH-001`.
~~~~

### DASH-002

~~~~markdown
+++
id = "DASH-002"
epic = "DASH"
title = "The ledger reads the run log and the breaker rounds as data"
wave = 2
depends_on = ["DASH-001"]
touches = [".keelokit/bin/ledger.py", "template/.keelokit/bin/ledger.py", "tests/test_ledger.py", "docs/ledger.md"]
dimensions = ["logic", "contract"]
invariants = ["INV-005"]
+++
## Context
`show <ID> --json` gains `runs` (the run log's lines, oldest first) and `rounds` (each `- Round` line as
`{n, head, clean, findings, severities, escapes, summary}`; the ledger already matches that line for the breaker
rule). Sessions are grouped from the commits: `{session, first, last, commits, roles}` with roles from `runs`
when there are any and `null` otherwise, never guessed from a subject. Schema stays 1: new keys only.

Does NOT do: change any state (INV-005: the state comes from trailers and corrections only).

## User story
As the dashboard, I want runs, rounds and sessions as data from the ledger, so that no page parses story text.

## Acceptance criteria
```gherkin
Scenario: [S1] Runs in show --json
  Given HARN-099 has 4 lines in its run log
  Then show HARN-099 --json has runs with those 4, oldest first

Scenario: [S2] Rounds as data
  Given the line "- Round 2 · head 128c647 · 9 findings (5 HIGH, 2 MEDIUM, 1 LOW): ESC-535 to ESC-539 · fixed"
  Then rounds holds n 2, clean false, findings 9, severities HIGH, MEDIUM, LOW and escapes ESC-535..ESC-539

Scenario: [S3] No run log, no guessed roles
  Given a story with commits and no run log
  Then each session's roles is null

Scenario: [S4] A cut history
  Given a shallow clone
  Then runs, rounds and sessions are null with the reason, as why is today
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| round parser, session grouping, schema keys | unit | tests/test_ledger.py |

## Definition of done
`scripts/verify.sh` green, scenarios and INV-005 cited by tests, `docs/ledger.md` lists the keys, `Story: DASH-002`.
~~~~

### DASH-003

~~~~markdown
+++
id = "DASH-003"
epic = "DASH"
title = "dashboard.py computes the drill-down data"
wave = 3
depends_on = ["DASH-002"]
touches = ["skills/project-dashboard/scripts/dashboard.py", "tests/test_dashboard.py"]
dimensions = ["logic", "data", "nfr"]
invariants = []
+++
## Context
`dashboard.py --json` gains `drill`: project, stages with status and date, context (files, gaps, invariants),
PRD lines with ids, epics with progress, and per story its front matter, scenarios with the tests that cite them,
units, addenda, the ledger's record and `show --json`'s why, runs, rounds and sessions. Escapes and bug-bash
findings are referenced by id from a shared table. It calls `show` once per story or, better, a new `ledger.py
show --all --json` (one git pass).

Does NOT do: render anything (DASH-004).

## User story
As the page, I want every level's facts in one structure, so that panels only draw.

## Acceptance criteria
```gherkin
Scenario: [S1] Every level is there
  Given a fixture project with context, PRD ids, 2 epics, 3 stories, a run log and a bug bash
  Then drill holds each of them with the fields listed in docs/dashboard-drilldown.md section 3

Scenario: [S2] A stage that doesn't apply
  Given a harness-mode project with no docs/prd.md
  Then the PRD stage is "skipped" and names docs/context/product.md as what stands in

Scenario: [S3] Size stays bounded
  Given 300 stories with 20 commits each
  Then drill is computed in under 10 s and commit bodies are cut at 400 characters
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| drill structure, skipped stages, size | unit, fixture repos | tests/test_dashboard.py |

## Definition of done
`scripts/verify.sh` green, scenarios cited by tests, `Story: DASH-003`.
~~~~

### DASH-004

~~~~markdown
+++
id = "DASH-004"
epic = "DASH"
title = "The dashboard opens panels to the right"
wave = 4
depends_on = ["DASH-003"]
touches = ["skills/project-dashboard/scripts/dashboard.py", "skills/project-dashboard/references/design.md", "skills/project-dashboard/SKILL.md", "tests/test_dashboard.py", "tests/test_dashboard_layout.py", "CHANGELOG.md"]
dimensions = ["ui", "ux", "a11y", "i18n", "mobile"]
invariants = []
+++
## Context
The page becomes the cascade of section 4: panels of the same frame, rails for the ones that don't fit, a
breadcrumb in the sea band, Esc and arrow keys, one panel at a time under 720 px. The landing panel holds what
`render_ops` shows today. Copy in both languages; tokens and contrast from references/design.md.

Does NOT do: deep links (DASH-005); the Now panel's live sources (DASH-006).

## User story
As a founder, I want to open a stage, an epic, a story and its rounds one after another without losing where I
came from, so that I understand the project at the depth I choose.

## Acceptance criteria
```gherkin
Scenario: [S1] A click opens a panel to the right
  Given the Build panel is open
  When I click epic HARN
  Then an Epic panel opens to its right and the HARN row is marked current

Scenario: [S2] Panels that don't fit fold into rails
  Given 6 panels open at 1440 px
  Then the leftmost ones are rails with their titles, and clicking one goes back to it with its child open

Scenario: [S3] Keyboard
  Given a story panel is open
  Then Esc closes it and moves focus to its parent's heading, and ← and → move focus between panels

Scenario: [S4] Phone
  Given a 320 px wide screen
  Then one panel shows at a time with a back link to its parent, and the page has no horizontal scroll

Scenario: [S5] Missing records are said
  Given a story with no run log
  Then its session panel says what is not recorded and shows no role

Scenario: [S6] Contrast
  Then every text of every panel reaches AA in both themes, as A11Y-2 checks today
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| layout rule, rails, focus, phone width | Chromium (playwright) | tests/test_dashboard_layout.py |
| copy in es and en, empty states | unit | tests/test_dashboard.py |

## Definition of done
`scripts/verify.sh` green, scenarios cited by tests, design.md updated, a CHANGELOG line, `Story: DASH-004`.
~~~~

### DASH-005

~~~~markdown
+++
id = "DASH-005"
epic = "DASH"
title = "Deep links, and per-story data in the live page"
wave = 5
depends_on = ["DASH-004"]
touches = ["skills/project-dashboard/scripts/dashboard.py", "skills/project-dashboard/SKILL.md", "tests/test_dashboard.py", "tests/test_dashboard_layout.py"]
dimensions = ["ux", "nfr", "contract"]
invariants = []
+++
## Context
The path is the URL hash; back and forward walk it; a stale link opens as far as it resolves and says what it
didn't find. In the live page, `dash/drill` holds the summary and `dash/story-<ID>` each story, read when its
panel opens; a refresh writes only what changed. First check on claude.ai how a hash behaves in an Artifact
frame; if it doesn't reach the address bar, "copy link" puts the path in a query.

Does NOT do: store anything per viewer beyond the last path in localStorage.

## Acceptance criteria
```gherkin
Scenario: [S1] A link opens the path
  Given the link #/stage/build/epic/HARN/story/HARN-034/round/12
  Then the page opens those 5 panels with round 12 last

Scenario: [S2] A stale link
  Given a link to story HARN-999
  Then the page opens up to HARN and says it didn't find HARN-999

Scenario: [S3] Story data on demand
  Given the live page
  When I open HARN-034
  Then the page reads dash/story-HARN-034 and shows skeleton rows until it arrives

Scenario: [S4] A refresh writes only what changed
  Given only HARN-035 changed since the last refresh
  Then dashboard.py --live lists dash/drill and dash/story-HARN-035 to write, and nothing else
```

## Definition of done
`scripts/verify.sh` green, scenarios cited by tests, `Story: DASH-005`.
~~~~

### DASH-006

~~~~markdown
+++
id = "DASH-006"
epic = "DASH"
title = "The Now panel: sessions, worktrees, convoys and deliveries"
wave = 6
depends_on = ["DASH-004"]
touches = ["template/.keelokit/bin/status.py", "skills/project-dashboard/scripts/dashboard.py", "tests/test_status.py", "tests/test_dashboard.py"]
dimensions = ["logic", "ux"]
invariants = ["INV-005"]
+++
## Context
`status.py --json` prints what its ten lines say today (worktrees and their story, branches not finished, the
verify lock and step, CI health, stories elsewhere). The Now panel shows it with Harbor's convoys and workers and
Swarm's tasks from the ledger, each with its "as of". Live facts never change a story's state.

Does NOT do: watch in the background; the page shows what the last refresh saw.

## Acceptance criteria
```gherkin
Scenario: [S1] A worktree on a story
  Given a worktree with keelokit.story = HARN-099 and a verify running its unit step
  Then the Now panel shows the worktree, HARN-099 and "verify: unit", with the time it was read

Scenario: [S2] A convoy
  Given an open convoy 7 with two sealed vessels
  Then the Now panel lists convoy 7 with its state and both stories

Scenario: [S3] Live never changes state
  Given a worker holds a story that is on the trunk
  Then the story still reads on-trunk
```

## Definition of done
`scripts/verify.sh` green, scenarios and INV-005 cited by tests, `Story: DASH-006`.
~~~~

### DASH-007

~~~~markdown
+++
id = "DASH-007"
epic = "DASH"
title = "The intake interview is recorded and shown"
wave = 7
depends_on = ["DASH-004"]
touches = ["skills/plan-intake/SKILL.md", "skills/project-new/SKILL.md", "skills/project-dashboard/scripts/dashboard.py", "tests/test_dashboard.py"]
dimensions = ["ux", "docs", "i18n"]
invariants = []
+++
## Context
plan-intake writes each question and answer to `docs/context/intake.md` as Q-nnn, in the user's language, and
each context line it produces cites its Q-nnn. The Intake panel opens with the interview; a context line opens
the answer it came from. During the interview the page shows the questions answered so far.

Does NOT do: record anything the user asks to keep out; quote secrets (the guard's rules apply).

## Acceptance criteria
```gherkin
Scenario: [S1] The interview on record
  Given an intake of 12 questions
  Then docs/context/intake.md holds Q-001..Q-012 with their answers

Scenario: [S2] From a context line to its answer
  Given a line in product.md citing Q-004
  Then its panel opens Q-004

Scenario: [S3] While it runs
  Given 5 of 12 questions answered
  Then the Intake stage is "in progress" and lists the 5
```

## Definition of done
`scripts/verify.sh` green, scenarios cited by tests, `Story: DASH-007`.
~~~~

### DASH-008

~~~~markdown
+++
id = "DASH-008"
epic = "DASH"
title = "The PRD panel with coverage from serves"
wave = 8
depends_on = ["DASH-004", "PLAN-001", "PLAN-006"]
touches = ["skills/project-dashboard/scripts/dashboard.py", "tests/test_dashboard.py"]
dimensions = ["ux", "logic"]
invariants = []
+++
## Context
With PLAN-001's ids, the PRD panel lists scope lines by bucket (In, Later, Out) and priority, journeys, metrics
with target and date, and NFRs. Each line opens the stories that serve it (`serves`, `nfrs`) with their state;
an In line no story serves is marked, as PLAN-006's coverage table does.

Does NOT do: edit the PRD.

## Acceptance criteria
```gherkin
Scenario: [S1] A line and its stories
  Given SC-003 is served by AUTH-001 (on the trunk) and AUTH-002 (ready)
  Then the SC-003 panel lists both with their states

Scenario: [S2] An In line nobody serves
  Given SC-007 in bucket In and no story with SC-007 in serves
  Then the PRD panel marks SC-007 "no story serves it"
```

## Definition of done
`scripts/verify.sh` green, scenarios cited by tests, `Story: DASH-008`.
~~~~

## 9. v2: the layout after a cold review

The cascade of §4 was the first prototype. The second one, `prototypes/drilldown/v2/`, replaces it. An
independent review (a fresh agent with the screenshots and the code, not this document's conclusions) found
that the cascade made every level compete, and listed ten fixes. v2 applies them. §4's link and data rules
still hold; its panel stacking does not.

### What the person needs, by moment

| Moment | What they need to see | What they must be able to do | Where in v2 |
|---|---|---|---|
| Opening the project | where it is, the one next step, what waits for them, who works now | open the next step; answer or approve | Inicio: the hero with the next step, "Te espera", "Ahora" |
| Intake and PRD | the context, open questions, invariants; scope, metrics, coverage | answer a gap; reopen the stage; approve a change with its evidence | Etapas → Intake, PRD; a workstream's "Qué estás aprobando" |
| Build | which step each story is at, which agent works, what each one concluded | ask or tell an agent or a role; assign a task; ask for a session; open a branch of work | the story focus: Ciclo, Quién trabajó, the Equipo drawer |
| Something waits | the question with its options, the approval with its evidence, the alert with its cause | answer with one click, or in their own words; decide one by one | Te espera; the decision queue (`#/decide/<date>`) |
| Landing and release | what a convoy carries, its verify runs, what only they can approve | answer the harbormaster; copy the approval command for their terminal | Ship → convoy |
| Any time | what happened, across the three systems; any id | go back to any stage; open a new workstream; find anything | Actividad; the sidebar's Etapas and Frentes; ⌘K |

### Layout rules

- **Three zones at most.** Sidebar, focus, and either the list of siblings or the crew drawer, never both on a
  laptop. The focus column holds cards, at most 860 px wide.
- **Focus mode.** Opening a story, a workstream, a stage item or a decision folds the sidebar into a 60 px rail
  (icons, stage dots, workstream dots; » expands it). The sibling list fades to 55 % until hovered or focused.
- **The crew drawer opens on demand**: "Hablar con el equipo", "Preguntarle", an inbox answer, or the Equipo
  button. It is closed on arrival everywhere.
- **Leaves open as peeks** (an agent, a run, a round, an escape, a commit, a scenario, a task): a sheet over the
  focus, with a focus trap; Escape returns focus to what opened it.
- **Not a cascade.** Etapas stay in the sidebar, each with its state, and any of them can be reopened. Reopening
  opens a **workstream** (frente de trabajo): a line of work with its own path through the stages, its agents,
  what it produced and what waits for the person. Workstreams run in parallel and are listed like Claude
  Desktop's conversations.

### Directing agents

- **One name per agent**, the same in every place: "Vessel · HARN-023", "Breaker en frío · ronda 2",
  "Despachador · leo-a", "Ana · Codex". A demo agent has a dashed ring.
- **The composer adapts to the target.** "Para" lists the bridge and the agents of the current context. It says
  "Le podés pedir: …". The kinds a target can't receive are disabled with the reason (a finished subagent;
  a lost session; pausing someone else's Swarm agent).
- **Before sending**, a plain sentence says how it arrives and with what authority (pedido, mensaje,
  protocolo, lo hacés vos, no le llega). The command the bridge would run is behind "Ver detalle técnico".
- **After sending**, the message follows its life: En cola → Entregado → Leído → Respondido, with the record id
  and the answer in the thread. Every message from an agent says "sin verificar".
- **Questions with options** are answered with one click from the inbox, the convoy or the workstream. "Otra
  respuesta…" opens the composer with the reply wired to the question (`--re`).
- **Approvals show their evidence** (the scope lines added, the stories they bring, the documents) and take
  Aprobar, Pedir cambios or Rechazar; the last two need a reason. The decision is recorded with its time.

### Trust, accessibility, mobile

- One banner says what is demo, with a switch to hide it; no per-row tags.
- Focus never drops to the page: re-renders keep the focused control (chips, filters, the target select), and
  route changes move focus to the new heading. A skip link, ⌘K or "/" from anywhere, Escape closes the top
  layer. All text tokens were darkened (light) or lifted (dark) to keep AA on their surfaces.
- On a phone: one screen at a time, bottom tabs (Inicio, Te espera, Proyecto, Actividad, Equipo), the crew's
  agents as a horizontal strip so the thread keeps its room, "Qué va a pasar" folded.

### Still open

- The bridge offline: the chip turns red, but the composer should then queue intents for when it returns.
- Cost, tokens and session caps per agent and account: shown as "no registrado hoy" until the run log records them.
- A branch map (workstreams forking from stages and merging back) and notifications outside the page.
- Contrast was checked by eye after darkening tokens; the dashboard's `A11Y-2` test should cover the new page.
