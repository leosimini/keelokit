+++
id = "HARN-023"
epic = "HARN"
title = "HARN-022's low residuals: a Decision after a squash, and str.splitlines on trailers and story bodies"
wave = 27
depends_on = ["HARN-022"]
touches = ["template/.keelokit/bin/ledger.py", ".keelokit/bin/ledger.py", "tests/test_breaker.py", "tests/test_ledger_swarm.py", "tests/test_ledger.py", "docs/ledger.md", "docs/escapes.md", "CHANGELOG.md", "backlog/stories/HARN-023-breaker-low-residuals.md"]
dimensions = ["logic", "dx"]
invariants = []
risky = true
+++
## Context
HARN-022's cold breaker rounds 6 and 7 left LOW findings, which the coordinator asked to keep out of HARN-022 (2026-11-28):

- (From HARN-024's coordinator breaker on 3c19cbc, 2026-11-29.) (a) The upgrade footprint `.keelokit/**` holds the
  always-risky judge files (risky.toml, state.toml, a `.keelokit/**/.gitattributes`) and the project's policy files
  (guard-allow.toml, exceptions.toml, critical.toml, verify-routing.toml): they change under a Decision alone. Consider
  leaving them out of the footprint, or having `upkeep_steps` show their diff to the person. (b) A Decision-alone line
  names no head, so a rewrite after the Decision still counts; consider `head <sha>` on such lines. (c) In a pull
  request the doctor's `upkeep --json` reads HEAD's risky.toml while `check` reads the base's: it only moves the doctor's
  TRACE-1/INV-1 skips.
- (From HARN-024's final coordinator breaker, 2026-11-29.) workflows/ledger-review-flow.js, resumed after its accept
  step ("decided earlier"), takes an untracked `COR-<n>-ledger-corrections.md` by its name: a stale COR story left by an
  earlier run would be committed with this run. It fails closed (the ledger's upkeep rule judges the commit), but the
  step should pick the story the run's own accept wrote.

- A person's `Decision` after a squash landing (the remedy `BREAKER_UNRESOLVED` offers) turns the squash's warnings
  into `BREAKER_STALE`: the decided round's head names no commit here, so it reaches nothing. Probe:
  /tmp/breaker7-HARN-022/probe_squash_decision.py (round 7).
- `parse_trailers` splits git's `%(trailers:only,unfold)` with `str.splitlines`, so a trailer value holding U+2028
  forges a second trailer git does not see (a `Swarm-Task`, a `Dropped`, a `Convoy`, a No-story category); show lists
  a forged swarm task. `breaker_record` splits the story body the same way. Probe:
  /tmp/breaker7-HARN-022/probe_trailer_sep.py (round 7).
- `show` prints a story's title without the line screen: a newline in the title forges a line of the card (a fake
  `state:` line). `next` already keeps it on one line. Probe: /tmp/breaker8-HARN-022/probes/p4_title_newline.py
  (round 8).
- The per-path 3-way check of a merge's own risky change (ESC-389) costs a `cat-file`, a `merge-file`, a
  `hash-object` and a temp directory per risky path that differs from both parents, per merge, on every check over the
  whole history: one clean sync merge of 600 risky files edited on both sides took 5.0 s (0.2 s before), 2000 took
  15.5 s. Probe: /tmp/breaker11-HARN-022/probes/p5_perf.py (round 11).
- `raw_pair_states` (like `pair_diffs`) tries every header for each entry, entries times headers, though the headers
  come in input order: 4000 merges take 10.5 s on synthetic output. Probe:
  /tmp/breaker12-HARN-022/probes/p3_pair_parse_cost.py (round 12).
- The risky rule matches paths, not what is on disk: a `No-story` directory symlink `apps/api/migrations ->
  ../../sql` and a later `No-story` write to `sql/0001.sql` change a migration with no RISKY_* (older than HARN-022).
  Probe: /tmp/breaker12-HARN-022/probes/p2_symlink_dir.py (round 12).
- A risky-to-risky rename across a sync merge gives a false `BREAKER_STALE` (main renamed the file the branch
  edited, or the other way round); accepted in HARN-022 as a fail-closed limitation and pinned by
  `test_HARN_022_S1_breaker12_a_sync_merge_across_a_risky_rename_is_stale_accepted_fail_closed`. A fix must not depend
  on rename detection. Probe: /tmp/breaker12-HARN-022/probes/p1_rename_sync_fp.py (round 12).
- `release_only` exempts a `No-story: release` commit whose paths all end in `/package.json`, wherever they sit, so
  `db/migrations/package.json` or `.keelokit/bin/package.json` inside a risky glob lands with no RISKY_NO_STORY
  (older than HARN-022, from HARN-021). Probe: /tmp/breaker13-HARN-022/probes/p3_release_package_json.py (round 13).
- With two independent adds of risky.toml there is no start (ESC-398, fail closed), so stories closed long before
  both adds are judged too (BREAKER_MISSING), not only commits after either add. Probe:
  /tmp/breaker19-HARN-022/probes/p3_concurrent_adds.py (round 19).
- ESC-398's graph walks cost: about six full ancestry walks per risky closed story and one ancestry set per add (31k
  commits, 600 risky stories: 17.9 s against 7.4 s before; 301 adds: 699 MB peak). Probes:
  /tmp/breaker19-HARN-022/probes/p5_perf.py, p6_perf_adds.py (round 19).
- RISKY_AFTER_CLOSE's detail names the lowest sha among the closes, not the first close (round 19).
- A correct re-close landed by squash is a RISKY_AFTER_CLOSE error, where squash and rebase landings are documented
  as warnings only (squash is not the documented landing). Probe: /tmp/breaker20-HARN-022/probes/p3_squash_reclose.py
  (round 20).
- On a case-insensitive filesystem a committed `.GITATTRIBUTES` steers git like `.gitattributes`, but the always-risky
  `**/.gitattributes` pathspec is case-sensitive (round 16, not reproduced on ext4).
- `glob_regex` misreads POSIX classes (`[[:alpha:]]`), which touches may use; story risk by touches only (round 16).
- A pull request checked on a stale merge ref (a queued job, a re-run of the event's sha) made before risky.toml
  reached the trunk is judged with no rules: the merge ref's first parent has none, so a risky story closed with no
  round passes the pull request and the trunk then reports BREAKER_MISSING (HARN-022 round 23, LOW, the mirror of
  ESC-402's false error). Probe: /tmp/breaker23-HARN-022/probes/p5_stale_merge_ref_before_rules.py.
- `resolve_head` resolves an abbreviated round head (7 to 63 hex digits) against the trunk's graph, which holds every
  tag and `refs/remotes/origin/*`: anyone who can push a branch can brute-force a commit sharing the head's first
  digits (about a minute for 7), so the head turns ambiguous and a landed, correct story reads BREAKER_BAD_ENTRY and
  RISKY_AFTER_CLOSE on the trunk (false error only; round lines written by build-story carry the full sha). Resolve
  heads against the trunk's own ancestry, or require a full sha (HARN-022 round 29, LOW). Probe:
  /tmp/breaker29-HARN-022/probes/p4_abbrev_collision.py.
- (From the coordinator's final breaker on HARN-026, 2026-11-29.) In the template, a by-hand `ci.py dispatch --ref
  <branch>` run now fails `checks` (the base's judge fails closed with no merge to take a base from), so `unit`, `e2e`
  and `build`, which need `checks`, are skipped too. docs/ledger.md ("The base's judge") mentions the red run but not
  the skipped downstream jobs, and template/docs/ci.md's audit-only setup (nightly and by hand, no `pull_request`) is
  affected: its runs by hand on a branch are red with nothing tested. Say so in both, or let a dispatch on a branch run
  the trunk's judge (LOW, fails closed). Its sibling, doctor.py `main_ref()` resolving the short name `origin/main`
  that a tag `refs/tags/origin/main` shadows, is fixed in HARN-028 (S4).

Does NOT do: anything HARN-022's open HIGH and MEDIUM findings need (they are HARN-022's, by the coordinator's call).

## User story
As the person who decides at the cap, I want my Decision to resolve a squash-landed story and no line separator to
forge a trailer, so that the remedy the ledger offers works and what git reads is what the ledger reads.

## Acceptance criteria
```gherkin
Scenario: [S1] A Decision after a squash landing resolves it
  Given a risky story whose rounds were recorded on a branch that was squash-landed
  When a decider's Decision line follows its last round
  Then check reports no BREAKER_STALE for it (the BAD_ENTRY warning stays)

Scenario: [S2] Line separators never forge a trailer
  Given a commit whose trailer value holds U+2028, U+2029 or U+0085
  Then the ledger reads exactly the trailers git reads, and a story body is split at newlines only

Scenario: [S3] A story title never forges a line of the card
  Given a story whose title holds a newline
  Then `show` prints it on one line, as `next` does
```

## Testable units
| Unit | Test type | File |
|---|---|---|
| a Decision after a squash | integration (real git) | tests/test_breaker.py |
| trailers and story bodies split at newlines only | integration (real git) | tests/test_ledger_swarm.py |
| the title on one line | integration (real git) | tests/test_ledger.py |

## Definition of done
`scripts/verify.sh` green, every scenario covered by a test titled with its id, the two ledger.py copies identical,
`Story: HARN-023` on the completing commit, its breaker rounds recorded below.
