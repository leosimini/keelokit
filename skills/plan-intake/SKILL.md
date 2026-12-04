---
name: plan-intake
description: Interview the user in their language (and read what already exists) to write a product's context in docs/context — problem, users, domain, constraints, environments, and every open gap with owner and question. Use when the user says "entrevistame", "intake", "relevamiento", "contexto del proyecto", "tengo una idea", "armá el contexto", "gather requirements", when project-new reaches gate 1, or when a new feature needs context the project doesn't have. Only asks what the house harness doesn't already answer.
---

# Intake — only what this product needs, never invented

The house harness (stack, coding, testing, security, CI, agent protocol) is already decided and
inherited. This interview covers **only the product**: why it exists, who uses it, its domain,
its hard limits, how big, fast and safe it must be, and its environments. Target: 15–25 questions, fewer when documents exist.

Read before starting: `references/question-bank.md` and `references/context-format.md`.

## 1. Harvest before asking

1. Ask once what already exists in writing and where (briefs, notes, decks, screenshots, a
   repo, links). List what you found and confirm the list before reading.
2. Read each source against the question bank. Pre-fill every question it answers, citing the
   source id (`S1`, `S2`…). A document that is undated, a draft, or contradicts another source
   is **to confirm**, not answered.
3. Existing repo: read the README, manifests, CI and top-level folders (structure and commands,
   not logic). What you derive is **inferred** until the user confirms it.
4. Show the delta before any question:
   ```
   Sources: 3 (S1–S3) · Answered by documents: 11/26 · To confirm: 4 · To ask: 11
   ```

## 2. Interview the delta

- At most 4 questions per turn, with the multiple-choice tool when the answer space is known,
  always with a free-text path and an "I don't know yet" option that records a gap.
- Accept only measurable answers: a number, a name, a date, a regulation, a concrete example.
  Re-probe a vague one once — "how would we know it holds?", "what number?", "what happens if
  it doesn't?" — then record a gap instead of writing the vague version.
- High-signal probes: the last time this problem hurt (a concrete story), what they use today
  and why it fails, what would make them abandon the product, the rule that must never break.
- Separate wish from requirement: "is it required to launch, or where you want to get to?"
  Wishes go to the PRD's Later bucket (`**Later:**` under Scope), not to constraints.
- Three unanswered in a row in one block → stop the block, record gaps with the right owner,
  move on.

## 3. Write docs/context

Write the five files exactly as `references/context-format.md` shows:
`product.md`, `domain.md`, `constraints.md`, `environments.md`, `gaps.md`.

- **Never invent.** No source, no fact: write `[GAP-nnn]` inline and add the row to `gaps.md`
  (file, what's missing, owner, exact question, blocking yes/no).
- Every fact carries its source id; inferred facts are marked `(inferred, S3)`.
- Constraints are written as `[MUST]` / `[MUST NOT]` with something measurable; if breaking it
  has no named consequence, it is not a constraint — move it to the PRD.
- Rules that must never break (D03–D03d) become invariants in `domain.md`: `[INV-nnn]`, the rule,
  `class: <class>` and the source. Ask how it breaks to pick the class; two ways → two
  invariants. Ids never change or get reused. Money, one-time side effects, limits and other
  people's data are where the worst bugs live: don't close the domain block without asking.
- Quality targets (block Q: volume, peak, response time, downtime, data loss and restore, retention,
  accessibility, who is told) go in `constraints.md` under `## Quality targets`: `[NFR-nnn]`, `[MUST]` or
  `[SHOULD]`, the target with its number, `check: test|monitor|review` and the source. Ids never change or get
  reused. "Fast" or "always up" with no number is a gap, not a target. Don't close the constraints block
  without the quality-targets block.
- No vague phrases ("robust", "user-friendly", "best practices"…) — `python3 .keelokit/bin/doctor.py` rejects them.
- No secrets, no personal data of real people; accounts are named by owner, never with values.

## 4. Keep the profile true

If the project has `.keelokit/profile.toml`, update its `traits` from what the context now says:
`personal-data` when it stores anything that identifies a person, `payments` when money moves,
`i18n` for more than one language, `developer-facing` when its users are developers. A new
feature that needs something new (an API, a database, a mobile app, hosting) adds it too — and
say so to the user: it changes which rules apply and what the bug bash hunts.

## 5. Check and hand back

1. If the project has `.keelokit/bin/doctor.py`, run it and fix every `docs/context` error.
2. For a deep review, delegate to the `context-auditor` agent (it didn't write the context, so it
   catches invention and vagueness the author misses).
3. Report: sources used, questions asked, gaps open by owner (blocking first), and the questions
   to ask next.

Resumable: the files on disk are the state. On a new session, read `docs/context/` and
`gaps.md`, say what is covered and continue with the open gaps.

## 6. Feature mode — a new feature after gate 2

When `docs/prd.md` exists and gate 2 is approved, a new feature amends what is there; it does not
start over.

1. Read the request, `docs/context/` and the PRD. Show what they already answer, as in step 1.
2. Ask only the delta: new users, new rules and invariants, new quality targets, new gaps. The rules
   of step 2 hold: measurable answers, at most 4 questions per turn.
   Wishes go to the PRD's Later bucket, as in a first intake.
3. Write the new facts in `docs/context/` as step 3 says. New `INV-nnn`, `NFR-nnn` and `GAP-nnn` ids
   go after the highest one in their file; never renumber an existing id.
4. Amend the PRD. New `SC-nnn`, `JRN-nnn` and `MET-nnn` lines take ids after the highest one of
   their kind, never reusing an id, not even one whose line was deleted. A line that moves between
   In, Later and Out keeps its id and gets a row in `## Changes` with the date and the reason why,
   in one sentence. A new line gets a Changes row too.
5. Show the amendment to the person: the new lines, the moved lines and their Changes rows. Get
   their approval and write their name in `Approved by`. No story is planned before the amendment
   is approved; then hand over to `/keelokit:plan-backlog`.
