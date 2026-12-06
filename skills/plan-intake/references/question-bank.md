# Question bank (product only)

Ask in the user's language, in your own words. **B** = blocking: unanswered → `Blocking: yes` gap.

## P — Product → product.md

| Id | Question | Accept only if | B |
|---|---|---|---|
| P01 | What problem does it solve, and who has it? Tell me about the last time someone suffered it. | Named user + concrete situation | B |
| P02 | What kinds of users are there, and what does each need to do? | Role + job, per role | B |
| P03 | What do they use today instead, and why isn't it enough? | Named alternative + failure | |
| P04 | How will we know it worked? A number and a date. | Metric + target + date | B |
| P05 | What is explicitly out of the launch? | At least 3 exclusions | B |
| P06 | How does money come in (who pays, how much, when)? | Payer + model, or "not monetised yet" | |
| P07 | Which countries and languages does it launch in? | Countries + languages | |
| P08 | What would make a user abandon the product? | Concrete scenario | |

## D — Domain → domain.md

| Id | Question | Accept only if | B |
|---|---|---|---|
| D01 | Name the 5–15 main things of the business and define each in one sentence. | Entity + definition | B |
| D02 | Which words do you use with a meaning different from the usual one? | Term + meaning | |
| D03 | Which business rule must never break? | Testable invariant | B |
| D03a | Where do amounts move (payments, refunds, fees, credits, stock)? What must always add up? | A sum that must hold, or "no amounts" | |
| D03b | What must happen at most once, even if a user taps twice or a job runs twice (a charge, a notice, an email)? | Named side effect | |
| D03c | What has a limit that two people could pass at the same time (seats, stock, quotas, one active X per person)? | Named limit + number | |
| D03d | What would a user see or receive that belongs to someone else, if it went wrong? | Named data + owner | |
| D04 | Which states does the main entity go through? Which transition is forbidden? | States + forbidden transitions | |
| D05 | Are there critical calculations (prices, fees, quotas)? Exactly how are they computed? | Formula or worked example | |
| D06 | Which events trigger work (a booking, a payment, a date)? | Event + reaction | |
| D07 | Which currencies, units and time zones apply? | Explicit values | |

## C — Constraints → constraints.md

| Id | Question | Accept only if | B |
|---|---|---|---|
| C01 | Which regulations apply (personal data, payments, minors, health, consumer law)? | Named law per country, or "none" confirmed | B |
| C02 | What is the monthly ceiling for infrastructure and services? | Amount + currency | |
| C03 | Are there dates that can't move? Why? | Date + driver | |
| C04 | Which external services must it integrate with (payments, maps, email, login)? | Named service per need | B |
| C05 | Must the data stay in a given country or region? | Region, or "no restriction" | |
| C06 | What must stay manual or go through a person? | Named step | |
| C07 | Store or platform requirements (App Store, Google Play, accessibility)? | Named requirement | |

## Q — Quality targets → constraints.md (`## Quality targets`)

How big, how fast and how safe the product must be. Each answer with a number becomes a quality target with an
`NFR-nnn` id (`references/context-format.md`); one with no number is a fact or a gap (see Adaptive rules).

| Id | Question | Accept only if | B |
|---|---|---|---|
| Q01 | How many people use it at launch, and how many in 12 months? | Two numbers (people or accounts): now and in 12 months | B |
| Q02 | At the busiest moment, how many use it at once? When is that? | A number at once + when (an hour, a day, an event) | |
| Q03 | Which is the main action, and within how many seconds must it answer? | Named action + a time in ms or s, for most requests (p95) | |
| Q04 | How long may it be down without real harm? Which hours matter most? | Hours or minutes down per month (or a % up) + the hours that matter | |
| Q05 | If the data were lost, how much of the latest work could be lost, and how soon must service be back? | Hours of data that may be lost + hours to restore | B |
| Q06 | How long is each kind of data kept, and when must it be deleted (on request, after a time)? | Kind of data + how long it is kept + what deletes it | |
| Q07 | Which accessibility level must the screens meet? | A level (e.g. WCAG 2.1 AA) or a store's named requirement, or "none" confirmed | |
| Q08 | When it breaks, who must be told, how, and within how many minutes? | Named person or role + channel + minutes | |

## E — Environments → environments.md

| Id | Question | Accept only if | B |
|---|---|---|---|
| E01 | Environments: local, staging, production (house default). Any other, or different? | Confirmed list | |
| E02 | Which domains or URLs will it use? | Domain names, or gap | |
| E03 | Which devices and browsers are supported? | Explicit matrix | |
| E04 | Who approves a production deploy? | Named person | |
| E05 | Who owns each account (hosting, app stores, payments, email)? | Owner per account | |

## Adaptive rules

- No mobile app → skip C07 (stores) and the device part of E03.
- No money flows → P06 = "not monetised yet"; skip D05 if nothing is calculated.
- No UI (an API, a CLI, a library) → skip Q07.
- One person or a prototype → Q02, Q04 and Q08 can take one short answer each ("one at once", "down is fine
  for a day", "nobody is told").
- An answer with no number ("nobody is told" for Q08, "none" for Q07) is written as a fact in constraints.md, outside
  `## Quality targets`, or as a gap, never as an NFR target: the doctor fails a target with no number.
- A word instead of a number ("fast", "always up", "a lot") → offer a number to accept or change (e.g. 800 ms
  at p95 with the Q02 peak); no number → a gap, never the word.
- Each Q answer with a number becomes one quality target. Its check: `test` when a test can prove it (Q01–Q03
  on seeded volume, a deletion rule from Q06), `monitor` when only production shows it (Q04, Q05, Q08), `review`
  when a person judges it (Q07).
- Existing repo → confirm what it shows (stack, entities in the schema, environments in CI)
  instead of asking cold.
- Always ask the blocking questions; everything else can wait as a non-blocking gap.
