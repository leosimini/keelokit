---
name: check-health
description: Check and repair the health of a Keelokit project's harness — rules without enforcers, enforcers that point nowhere, expired or incomplete exceptions, gaps in docs/context, malformed stories — and add new rules with their checks. Use when the user says "doctor", "chequeá el harness", "¿está todo en orden?", "salud del proyecto", "agregá una regla", "esto no puede volver a pasar", "registrá una excepción", or when the doctor (`python3 .keelokit/bin/doctor.py`, `pnpm run doctor`) or CI's doctor step fails.
---

# Doctor — a rule without a check is a wish

## Run

```bash
python3 .keelokit/bin/doctor.py
```

## Fix by error type

| Error | Fix |
|---|---|
| MUST rule without an enforcer | Add the test, lint rule, hook or CI job that fails when the rule breaks, then list it in `enforced_by`. If nothing can check it, it is a SHOULD — downgrade it and say so. |
| Enforcer does not exist | Fix the path/name, or create the missing check. Never delete the rule to go green. |
| Enforced only by review | Acceptable for SHOULD; for MUST, find a computational check or tell the user it is weak. |
| Exception incomplete or expired | Ask the user: renew (new date, reason, approver) or remove it and comply. Never renew on your own. |
| docs/context missing / vague / untracked gap | Missing → `/keelokit:plan-intake`. Vague → ask for the number or name. Untracked gap → add its row to `gaps.md`. |
| CI-1: a job without `timeout-minutes`, or a timeout / test timeout / retries raised | Add the timeout. For a raise: undo it and split the job by kind of test or shard it (`docs/ci.md`); an exception only with the user's yes |
| CI-2: a CI job missing from `.keelokit/verify-map.toml`, or a step it names that `verify.sh` lacks | Add the job to the map with the verify step that runs it, or add the step to `scripts/verify.sh`; `ci_only` only for what can't run on a machine |
| FMT-1: no `eol=lf` in `.gitattributes`, or no `format:check` | Add `* text=auto eol=lf` (then `pnpm format` once, alone in its commit) and the script |
| FLAKY-1: a timeout or `retries` raised in a test config | Undo it; reproduce the intermittent failure, fix the race, add its row to `docs/escapes.md` |
| MIG-1: a migration that sorts before main's last, or two stories of a wave adding migrations | Rename the new one with a later timestamp after rebasing (never edit the applied ones); move one story to a later wave |
| Done state unknown: the clone is shallow and main's history is cut | Never read a count from a shallow clone. Locally run `git fetch --unshallow origin main`; in CI check out with `fetch-depth: 0` (an error there, a warning locally). Then run the doctor again |
| DEBT-1: a ledger row malformed, "decided" without a recommendation, or reading as "known issue / later" | Fix it or decide it with a recommendation; a missing 'Needs the owner' section is added empty |
| `verify: CUT` in `status.py`, or a verify that exits 4 (a required tool missing) / 3 (busy machine) | CUT: read the state file's step and the known causes the next red prints; fewer parallel sessions. 4: install the tool, or `KEELOKIT_ALLOW_MISSING=<tool>` knowingly. 3: wait, or `VERIFY_FORCE=1` |
| "N changed files match no route" | Add a route for that kind of file to `.keelokit/verify-routing.toml` (specific routes first) |
| Story errors | Fix front matter, file name, or unknown `depends_on`; remove any `status` field. |
| Invariant without a class, or a story naming an unknown one | Add `class: <class>` to the `INV-nnn` line in `domain.md` (how does it break? see the plugin's `references/invariants.md`); fix the story's `invariants`. A new invariant is a product rule: ask the user. |
| Story touches a critical area without `integrity`, or two stories of one area share a wave | Add `integrity` and the invariants it keeps; move one story to a later wave. Never shrink an area to go green. |
| A done story touches a critical area without `integrity` (a warning: the code shipped before the area, or despite it) | Add `integrity` and the invariants the code keeps to the story, with a test citing each (INV-1). |
| Done story's invariant not cited by a test (INV-1) | Delegate to the verifier: the test its class calls for, titled with the id. |
| Critical area points at a missing path | The code moved or went away: update `.keelokit/critical.toml`, don't delete the area unless the code is gone. |
| Escape row incomplete (ESC-1) | Fill in the class and the check that now catches it, or `none — <why>`. |
| Backlog unknown (the doctor, the dashboard and `status.py` read story states from `ledger.py --json`) | `python3 .keelokit/bin/ledger.py` says why: a cut history → `ledger.py history --ensure` (CI: `fetch-depth: 0`); no `.keelokit/bin/ledger.py` → `/keelokit:harness-upgrade`. Never read `Story:` trailers by hand instead. Reconstructed stories (done by a correction row) are listed apart: TRACE-1 and INV-1 skip them. |
| No main or origin/main (0 stories done, `--scope` exits 2) | Fetch main: `git fetch origin main`; in CI, `fetch-depth: 0` on the job's checkout. Never point the doctor at HEAD: a branch's own `Story:` trailers aren't done work (INV-005). |
| `doctor --scope` fails | Files outside `touches` → add them and re-check the wave, or split the change. Undeclared critical area → `integrity` + full mode. Acceptance tests edited outside `test(<ID>): …` → revert the edit; the verifier changes tests, openly. |

House rules (`.keelokit/harness/`) are inherited: don't edit them in the project. If one is wrong
for everyone, say so — it gets fixed in the Keelokit template and arrives with `copier update`. If
it is wrong only here, register an exception.

## Adding a rule (after an incident or a repeated mistake)

1. State it: `[MUST|MUST NOT|SHOULD] <actor> <verb> <object> <measurable qualifier>`.
2. Write the enforcer first and show it failing on the bad case, passing on the good one.
3. Add the entry to `.keelokit/rules.local.toml`: `id`, `level`, `rule`, `why` (the incident in one
   line), `enforced_by`, and `when` if it only applies when some path exists.
4. Run the doctor; commit rule and enforcer together.

**Profile drift.** When the doctor says the repo shows a trait the profile lacks (or lists one
nothing backs), check the evidence, propose the updated `kind`/`traits` to the user, and write
`.keelokit/profile.toml` on their yes. A profile still `unknown` (an adopted repo) gets diagnosed
the way `/keelokit:project-adopt` does.
5. If the lesson applies to every product, tell the user it should move to the house rules in
   Keelokit.

## Files the guard rejects

A file the guard blocks but the repo legitimately has (a public key such as `google-services.json`, a
`.env` template with placeholders) is not an exception: it goes in `.keelokit/guard-allow.toml`, per
path, for SEC-1 or SEC-2 only. That file is the human's: the guard blocks agents from editing it, so
tell the user which entry to add (rule, path or glob, reason, approver) and they commit it with
`git -c keelokit.allowTamper=true commit`. The doctor lists every active entry.

## Who approves the ledger's corrections

Correction rows (`backlog/ledger-corrections.toml`, from `ledger.py backfill --propose` or `correct`) are
approved the way the person chose once, in `[ledger.approval]` of `.keelokit/state.toml`
(docs/ledger.md, "Approval modes"):

| `mode` | Who approves | What the person does |
|---|---|---|
| `human` (the default, no table) | The person, row by row: `ledger.py backfill --accept` in their terminal | Reviews every row |
| `delegated` | Agents: run `/keelokit:ledger-review-flow` | Nothing required; checks the sample if they want (pending rows stay in the proposed file) |
| `mixed` (recommended with critical areas) | Agents for the clear rows; the person for what `human_for` lists (`critical`, `disagreement`, `low-confidence`) | Accepts, with `backfill --accept`, what the review left in the proposed file: that queue |

The table is the person's, like the corrections file: the guard blocks agents from changing it, a commit
that changes it needs `git -c keelokit.allowTamper=true commit`, and only the trunk's committed table
counts. Never change it yourself; tell the user what the modes mean and let them commit it. In a
delegated review the proposer never approves its own rows: two judges must agree and a skeptic must fail
to refute; a row the mechanical filter drops is never approved. A disagreement goes to the person
(`mixed`) or stays pending (`delegated`, `PENDING_REVIEW` in `ledger.py check`). Each delegated row says
`approver = "delegated:<run>"`, its verdicts are in `.keelokit/ledger-reviews/<run>.json`, and `ledger.py`
lists the story as *reconstructed (delegated)*. With `sample` above 0 the run ends with a few rows for the
person to check; a wrong one sends the whole run back with `ledger.py review --reject-sample <run>`, which
only the person runs.

## Registering an exception

Only with the user's explicit approval in chat. Add to `.keelokit/exceptions.toml`: `rule`,
`reason`, `approver` (the user's name), `expires` (a date; `permanent` only if the user says so).
A rule's own tests that must contain what QA-4 forbids (a skipped test, an `eslint-disable`) get an exception with
`paths` instead: `rule = "QA-4"`, `paths = ["exact/file.test.ts", …]` (files, no globs), with the same reason, approver
and expiry. The guard then lets the pattern through in those files only; QA-4 stays whole for the doctor. Only QA-4
can be scoped. Propose the entry in chat: the guard refuses an agent's edit or commit of an entry with `paths`, so the
user writes it and commits it with `git -c keelokit.allowTamper=true commit` (it counts only once committed).
