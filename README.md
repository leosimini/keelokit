<p align="center"><img src="docs/assets/keelokit-icon.svg" width="120" alt="Keelokit icon: a hydrofoil board flying over the water"></p>

# Keelokit

<p align="center"><a href="https://keelokit.com/?ref=built-with"><img src="docs/assets/built-with-keelokit.svg" alt="Built with Keelokit"></a></p>

**A Claude Code harness for building apps in TypeScript monorepos.**

*[keelokit.com](https://keelokit.com) · [Leer en español](README.es.md)*

<p align="center"><a href="https://github.com/leosimini/keelokit/releases/latest/download/keelokit-plugin.zip"><b>⬇ Download the latest version from GitHub</b></a> (<code>keelokit-plugin.zip</code>) · <a href="https://github.com/leosimini/keelokit/releases">all versions</a><br>
<sub>The plugin ready to install: in Claude, <i>Customize → Plugins → Upload</i>. Each version's zip is on its release page.</sub></p>

I've been writing software for many years and starting things for most of my life. Coding agents
changed how I build: ideas that used to wait for a team or a free month now get a real first
version. Keelokit is the harness I use for that — my stack, my rules, the way I like to work —
and I maintain it as a hobby, on weekends and late nights with music on, learning as I go.

I'm sharing it in case it helps someone taking their first steps with agents, or founders and
teams — technical or not — laying the foundation of a first MVP. It is opinionated and built
around my preferences, so it won't fit every project or every team. Take what's useful.

## The idea

When I build with agents, the rules that matter shouldn't live only in a prompt. So in Keelokit each
rule points to something that checks it — a test, a lint rule, a git hook, a CI job — and a
small script (`doctor`) tells you when a rule has lost its check. Unknown facts become written
gaps instead of guesses, and the agent that writes the code isn't the one that says it's done.

## What it does

| Command | What happens |
|---|---|
| `/keelokit` | Where the project is, what's next, what's waiting for you |
| **Project** | |
| `/keelokit:project-new` | From an idea to a working skeleton: an interview that writes the product context, a short PRD, the stack, a generated monorepo with CI, and a first backlog |
| `/keelokit:project-adopt` | For an existing repo: adds only the harness (`.keelokit/`), maps its rules to the checks the repo already has, lists the rest as dated exceptions, and shows on the dashboard what it found |
| `/keelokit:project-dashboard` | The page you work from, kept live: where the project is, the next step with its command to copy, what waits for you, the development waves with every story, health and environments |
| `/keelokit:project-report` | The complete status, read-only: every stage with its documents, bug bashes, security reviews, decisions and history, to share or export as a file |
| **Plan** | |
| `/keelokit:plan-intake` | Reads what you already have, then asks only what's missing; what nobody knows yet is written down as an open question. Before you approve it, an agent that didn't write the context reads it cold |
| `/keelokit:plan-backlog` | Epics and stories with acceptance scenarios, the PRD lines they serve and the invariants they keep, grouped so parallel work doesn't touch the same files or the same critical area. Before you approve the order, an agent that didn't write the backlog checks that each story delivers what it serves and that the waves come in the right order |
| **Build** | |
| `/keelokit:build-story` | One story: a verifier writes the acceptance tests first, a builder makes them pass, a reviewer reads the diff, a breaker tries to break it (again after rebasing if main moved; for a risky story, a new cold breaker per round, each round recorded in the story and checked by the ledger), the verifier walks it in the running app |
| **Run** | |
| `/keelokit:run-local` | Your Expo app and its API on an Android phone, an Android emulator or an iOS simulator, with one command: it looks at what your Mac is missing, shows you, installs with one yes, doesn't rebuild what is already installed, and if something fails it keeps the error so Claude can fix it and try again |
| **Check** | |
| `/keelokit:check-bugbash` | A bug hunt across data, API, integrity, UX, i18n, accessibility, security and more; every bug that got through adds a check for its whole class so it doesn't come back. Runs as a workflow (`/workflows` shows it live) where Claude Code has them |
| `/keelokit:check-security` | Security and privacy in depth: a map of the personal data, the privacy law of each market, a threat model of the critical journeys, dependency and staging scans; fixes with a test and a check per class |
| `/keelokit:check-health` | Is every rule still checked? Add a rule, register an exception |
| **Ship** | |
| `/keelokit:ship-setup` | Staging and production for people who have never deployed: a guide with a checklist per environment, the steps that need none of your credentials done for you, each one verified |
| `/keelokit:ship-release` | A version of the product: release notes from what landed, a `vX.Y.Z` tag after your yes, and production only after a person approves it in GitHub |
| **Harness** | |
| `/keelokit:harness-upgrade` | Maintenance of the harness, not of your app: brings Keelokit's newer rules and checks into the project, on a branch, without touching its product code |

## Following along

<p align="center"><img src="docs/assets/dashboard-en.webp" width="900" alt="The Keelokit dashboard of a sample project: where it is, the next step, what waits for you and the development waves"></p>

You don't need to read agent logs to know where things are. `/keelokit:project-dashboard` builds one
short page from the repo, in your language, with the look of [keelokit.com](https://keelokit.com),
and keeps it live: each refresh updates the open page without sending it through the chat again.

- **Where you are and the next step:** the stages as a stepper, the one thing to do next and its
  command, ready to copy.
- **What waits for you:** approvals, decisions a bug bash or a security review left (with the
  recommended option), environments still being set up, harness updates — each with its request
  ready to copy or send to the Claude session watching the page.
- **Development waves:** every story under its wave, linked to its file in the repo, done, ready
  to build (copy its command) or waiting for another.
- **Health and environments:** the doctor, the last bug bash and security review, staging and
  production — and links to the project's documents.

For someone else, or to keep a copy, `/keelokit:project-report` generates the **full report**:
read-only, every stage with its documents, the findings of every bug bash and security review,
the decisions and the history — as a page to share or an HTML file to export.

And every Claude session starts knowing the state: the **ledger** (`.keelokit/bin/ledger.py`) reads each
story's state from git — defined, in progress, on main, in which version — and says why it ended up that way.

At the start you choose, once, how Keelokit works: **stage by stage** (it stops for you to
review each stage) or **automatic** (it goes on alone and stops only where a person is required:
questions only you can answer, the PRD, accounts, production, money, legal), and whether stories
are built one at a time or several in parallel.

## The stack it generates

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/stack-dark.svg">
  <img src="docs/assets/stack-light.svg" width="100%" alt="The stack Keelokit generates: pnpm, TypeScript, NestJS, Prisma, PostgreSQL, React, Vite, Expo, Astro, Zod, Vitest, GitHub Actions, Fly.io">
</picture>

pnpm workspaces · TypeScript strict · NestJS + Prisma + PostgreSQL · Vite + React · Expo ·
Astro · zod contracts and i18n in a shared package · design tokens in another · Vitest, Jest,
Playwright with axe · GitHub Actions · Fly.io. You pick which apps a product needs. The reasons
are in [`template/.keelokit/harness/stack.md`](template/.keelokit/harness/stack.md).

## Try it

You need Node 22 with pnpm 10, Python 3.11+, [uv](https://docs.astral.sh/uv/) (it runs
[Copier](https://copier.readthedocs.io/)), Docker, and git. macOS or Linux.

```bash
claude plugin marketplace add leosimini/keelokit
claude plugin install keelokit@keelokit
```

Or [download `keelokit-plugin.zip`](https://github.com/leosimini/keelokit/releases/latest/download/keelokit-plugin.zip) and upload it in Claude (*Customize → Plugins → Upload*).

Then, in an empty folder, open Claude Code and run `/keelokit:project-new`. In a repo you already
have, run `/keelokit:project-adopt`. To generate from your own fork, set `KEELOKIT_TEMPLATE=gh:<you>/keelokit`.

`/keelokit:run-local` works on macOS only for now. I have launched an app with it on the iOS simulator and on a Samsung
Galaxy S20 over USB, on an Intel Mac with Xcode 26, in a project that was not generated by
Keelokit. I haven't tried Expo Go, wireless debugging, the Android emulator, Apple Silicon or a
project the template generated, so treat those paths as untested. Besides `android`, `ios` and
`doctor`, the script has `metro` (only Metro, you open the app), `status`, `logs`, `clean` (it lists
what it would delete and asks group by group), `seed` and `pair`; `--help` says what each does.
With a phone and an emulator both available, `android` asks which; before launching it asks whether to
load the seed data (recommending it when the database looks empty); `users` prints the test accounts
the project's docs or seed list, and a short block shows them when a launch starts.
On the iOS simulator, opening the app by a link makes iOS ask "Open in <app>?" and someone has to tap
Open, every time. I tried launching the app first instead, and the dev launcher opens but does not
reconnect by itself. Android has no such prompt.

## Good to know

- It's opinionated on purpose. If your stack is different, `project-adopt` still gives you the rules,
  the guard and the checks, but not the skeleton.
- `build-story` and `check-bugbash` run several agents per story; they use more tokens than a single chat.
  `build-story` picks the lightest checks that fit each story's risk (trivial, light or full) on its own; anything touching money, permissions, quotas or notices always gets the full process.
- The guard that stops agents from bypassing hooks or writing secrets is a speed bump, not a
  sandbox. The git hooks and CI are the real backstop.
- Opening a repo doesn't run its code. The plugin's hooks (the guard on every tool call, the ledger and
  the doctor at the session start) always run the plugin's own copy against the project's rules and
  data. A project whose `.keelokit/bin` differs (an older harness, or scripts you changed) gets one line
  at the session start; `/keelokit:harness-upgrade` brings it up to date. Your own scripts still run when
  you run them, or from the project's git hooks, which the plugin never turns on: they run the repo's
  code, so after reviewing `.githooks` you turn them on with `git config core.hooksPath .githooks`.
  The guard runs in any project with a `.keelokit/` directory, and keeps running there once it has seen
  one (a mark in `~/.cache/keelokit`); removing both makes it not a Keelokit project, which is your call.
  An agent with a shell of its own, running as you, could remove them too: the guard is a speed bump. Running the project's tests, scripts or commands is still
  trusting it.
- `doctor` can tell a check is present and switched on, not that it's a good check. For the
  critical code, mutation testing measures that; elsewhere, reviews and bug hunts cover it.
- Bugs come in classes, so the harness aims at classes: the rules that must always hold
  (totals add up, a notice goes out once, a limit holds with two requests at once) are written
  as invariants and proven with property, concurrency and replay tests; the code where a bug
  costs most is listed as a critical area and built one story at a time. See
  [`docs/design.md`](docs/design.md#bugs-come-in-classes).
- Skills understand requests in English and Spanish.

## Data and network

Keelokit has no server of its own and collects nothing. What it writes (context, PRD, backlog,
code) stays in your repo. The network traffic is the one your usual tools already make:

- **GitHub:** `project-new`, `project-adopt` and `harness-upgrade` fetch the template with Copier
  (`gh:leosimini/keelokit`, or your fork via `KEELOKIT_TEMPLATE`). `project-new` asks before
  creating a private repo with `gh repo create --push`, which pushes your code to your account.
- **Package registries and Docker Hub:** installing the generated project's dependencies and images.
- **Fly.io:** only the generated project's CI deploys there, with a `FLY_API_TOKEN` secret you
  create in your repo's settings. The plugin never reads it.
- **claude.ai:** where Claude can publish pages, the dashboard is published as a private
  Artifact in your account, with your product documents in it; its fonts load from Google Fonts.
  In a terminal it is a local HTML file. The Artifact's link is committed in
  `.keelokit/state.toml`, so the whole team opens the same dashboard. The link alone gives nobody
  access to a private Artifact, but in a public repo anyone can see that it exists.

The interview doesn't record personal data of real people: accounts are named by role, never
with credentials.

## How it's built

[`docs/design.md`](docs/design.md) explains the pieces: the plugin, the template, the house rules,
and what `doctor` can and can't see. Keelokit tests itself: `python3 -m unittest discover -s tests`
for the guard, doctor and dashboard, and `scripts/test-template.sh` to generate projects and run their full
checks. Process rules from long parallel use (CI budget, health, local gate, sessions, migrations,
flaky tests, formatting, debt) are in [`docs/process-rules.md`](docs/process-rules.md).
Releases follow [`docs/releasing.md`](docs/releasing.md).

## Ideas I learned from

Spec-driven development ([OpenSpec](https://github.com/Fission-AI/OpenSpec),
[Spec Kit](https://github.com/github/spec-kit)), [Superpowers](https://github.com/obra/superpowers)
for separating who builds from who reviews, [Copier](https://copier.readthedocs.io/) for templates
that can be upgraded, and a lot of trial and error on my own projects.

## License

MIT — see [LICENSE](LICENSE). Made by [Leopoldo Simini](https://leopoldosimini.com).
