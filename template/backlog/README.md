# Backlog

- `epics.md` — epics in priority order, each with its goal and the stories it groups.
- `stories/<ID>-<slug>.md` — one story per file. `pnpm run doctor` validates them.

Story front matter is TOML between `+++` lines, from the first line of the file (a `.md` here that
doesn't start with `+++` isn't a story: doctor warns and ignores it, and the dashboard doesn't list it):

```
+++
id = "AUTH-001"            # EPIC-NNN, unique, also the file-name prefix
epic = "AUTH"
title = "Sign up with email"
wave = 1                   # stories in the same wave never touch the same files
depends_on = []            # story ids that must be done first
touches = ["apps/api/src/auth/", "apps/mobile/src/screens/SignUp.tsx"]
dimensions = ["api", "contract", "auth", "data", "ux", "ui", "i18n", "a11y", "mobile"]
invariants = []            # INV-nnn from docs/context/domain.md; any → add "integrity"
serves = ["SC-001", "JRN-001"]   # ids in docs/prd.md it delivers: In lines, journeys, metrics
nfrs = []                  # NFR-nnn from docs/context/constraints.md it can break; any → add "nfr"
# origin = "bugbash:2026-10-03 UX-4"   # optional: where the story came from
+++
```

Then: Context (with a "does NOT do" list), User story, Acceptance criteria (Gherkin, one
`Scenario: [S1] …` per behaviour), Testable units, Definition of done.
`pnpm run doctor` checks those five headings (English or Spanish) on every open story, and a line in the
Context starting with "Does NOT do" or "No hace", followed by a colon or the end of the line (STORY-1).
A story with more than 12 scenarios or more than 10 touches gets a warning to split it.

`dimensions` says what the story can break; `/keelokit:build-story` turns each into lines of its
done-contract. Every scenario of a done story must have a test whose title cites
`<ID>.S<n>` — `pnpm run doctor` checks it (TRACE-1) — and every invariant it keeps must have a test
whose title cites `INV-nnn` (INV-1). Stories in the same wave must not share `touches` or a
critical area (`.keelokit/critical.toml`), and a story that touches a critical area declares
`integrity`; doctor checks all of that too. Once `docs/prd.md` has ids, every open story lists in
`serves` the PRD ids it delivers, never a Later or Out line, and every In line and journey is served
by some story (PRD-1). A story lists in `nfrs` the quality targets it can break; once it is done, each
one checked by a test has a test whose title cites `NFR-nnn` (QUAL-1). When every story that serves a
journey is done, a test whose title cites its `JRN-nnn` walks it end to end (JRN-1). In a pull request a story done on `main` is judged with
`main`'s copy of its file: a pull request may add scenarios or invariants to it, never drop or rename one.
Rows of `docs/escapes.md` and the pre-launch debt ledger are plain text (no `<`, `>`, `&` or control characters:
write "less than", "→", "and") and are added, never moved or removed: CI refuses it in a pull request.

No status field: a story is done when a commit on `main` carries the trailer
`Story: AUTH-001` (the last line of the commit message). `pnpm run doctor --brief` lists what is
ready next.
