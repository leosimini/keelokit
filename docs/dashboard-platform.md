# The platform — one layer above every Keelokit plugin

Status: proposal (2026-12-04). Prototype: `prototypes/drilldown/v3/` (an invented project in business
language). It builds on `docs/dashboard-drilldown.md` (data, navigation) and `docs/dashboard-agents.md`
(agents, the bridge, intents), and changes their audience.

## 1. What changes

The earlier designs show Keelokit, Harbor and Swarm to the person who runs them. The platform hides them. It is a
cloud product for companies: a person who has never written code signs in, starts a project, and a team of
agents builds it. They see their project, their team, what waits for them and what happened. They never see a
plugin, a branch, a convoy or a model name.

Three rules decide every screen:

1. **Business words only.** No term of a tool, a programming language or a process framework reaches the
   interface. The technical name of each piece exists only behind "Mostrar detalles técnicos" in the person's
   profile, for the curious and for support.
2. **A team, not a pipeline.** The agents are shown as a team with roles a person already knows from an office:
   a project lead, a developer, a quality lead, a reviewer. Each one says what it does in one sentence and what
   it is doing now.
3. **The person decides; the team works.** The interface asks for a decision only when one is needed, offers the
   choices, and keeps working on everything else meanwhile.

## 2. Roles: who each one is and what it does

| In the interface (es) | In the interface (en) | What it does, as the page says it | Behind it (only with technical details on) |
|---|---|---|---|
| Asistente | Assistant | It is who you talk to. It understands what you ask, passes it to the right person and tells you what happened. | the bridge session that runs intents (`docs/dashboard-agents.md` §4) |
| Jefa o jefe de proyecto | Project lead | Orders the work: decides which task comes next, assigns it and watches that nothing gets stuck. | Keelokit's coordinator and Harbor's harbormaster |
| Responsable de entregas | Release lead | Gathers the finished tasks, tests them together and prepares each release. | Harbor's skipper (a convoy) and Keelokit's ship-release |
| Analista | Analyst | Checks that the idea and the definition are clear and complete before anything is built. | Keelokit's context-auditor, plan-intake, the PRD |
| Desarrolladora o desarrollador | Developer | Builds one task end to end until it passes all its checks. | a Harbor vessel session running build-story's builder |
| Responsable de calidad | Quality lead | Before building, writes how the task will be checked. At the end, confirms it does what was asked. | build-story's verifier (mode A, tests first; mode B, final walk) |
| Revisor | Reviewer | Reads finished work with fresh eyes and asks for changes. | build-story's reviewer |
| Auditor de fallas | Fault finder | Tries to break each task the way a careless or ill-meaning user would, before it reaches people. | build-story's breaker and cold breaker rounds |
| Equipo de revisión general | Product review team | Goes through the whole product looking for problems of use, wording, accessibility and safety. | check-bugbash and its lenses |
| Ayudante externa o externo | Extra help | Joins when there is more work than the team can take. | a Swarm member that claimed a task |
| Vos (responsable del producto) | You (product owner) | Decides what gets built and approves what the team cannot decide alone. | the gatekeeper; gates; person-only actions |

Not shown at all: Harbor's dispatchers (they deliver messages), the watch, accounts, seals, the ledger's judges.
Their effects are shown in words ("Una ayudante dejó de responder. Ya la reemplazamos; no tenés que hacer nada.").

Names follow the person's grammatical gender only where the agent was given one; otherwise the role takes the
form the organization chose in its settings. A role with a task reads "Desarrolladora · Reservas que se repiten
cada semana": who, then what about.

## 3. Words: the vocabulary of the interface

| Technical | Interface (es) | Interface (en) |
|---|---|---|
| intake | Idea | Idea |
| PRD; scope In / Later / Out | Definición; Qué incluye / Para más adelante / Qué no incluye | Definition; Included / Later / Not included |
| success metric | Cómo sabremos que funcionó | How we'll know it worked |
| gap | Pregunta abierta | Open question |
| invariant | Regla que nunca se rompe | Rule that never breaks |
| stack, skeleton | (no shown; part of Plan, decided by the team) | — |
| backlog; epic; story | Plan; Objetivo; Tarea | Plan; Goal; Task |
| wave | (not shown: the project lead orders tasks) | — |
| Gherkin scenario; test | Lo que tiene que cumplir; comprobación | What it must do; check |
| done-contract; dimensions | (folded into "Lo que tiene que cumplir") | — |
| build-story steps | Preparar las comprobaciones · Construir · Revisar · Buscar fallas · Confirmar que cumple · Lista para publicar | Prepare the checks · Build · Review · Find faults · Confirm it works · Ready to release |
| breaker round, finding | Ronda de búsqueda de fallas; falla encontrada | Fault-finding round; fault found |
| escape | Falla que se coló (y la comprobación que quedó) | A fault that slipped through (and the check it left) |
| on the trunk; in a version; production | Lista para publicar; Publicada; en manos de las personas | Ready to release; Released |
| convoy; sail | Publicación (un paquete de tareas); publicar | Release; release |
| bug bash | Revisión general | Product review |
| workstream; reopen a stage | Iniciativa; Cambiar algo de esta etapa | Initiative; Change something in this stage |
| intent kinds | Preguntar · Pedir un cambio · Encargar algo · Pausar · Aprobar | Ask · Request a change · Hand over a task · Pause · Approve |
| message states | Enviado · Lo vio · Respondió | Sent · Seen · Replied |
| model (opus, sonnet) | (not shown; "nivel de esfuerzo" only in settings) | — |
| session, worktree, branch, commit | (not shown) | — |

The interface never says "agente de IA" in its labels; the help ("Cómo funciona") says it once, plainly: the team
is made of AI agents, each with a role.

## 4. Structure of the product

- **Organization → projects.** The top bar names the organization and the project, with a switch between
  projects. Each project has its own team, stages and initiatives.
- **Top bar:** search (⌘K) over tasks, people and stages; notifications (what waits for you); the **Asistente**;
  your profile (notifications, people of the organization and their permissions, plan usage, technical details).
- **Left:** Inicio, Te espera, Equipo, Novedades; the six **Etapas** (Idea, Definición, Plan, Construcción,
  Revisión general, Publicación), each with its state and date; the **Iniciativas**, like Claude Desktop's
  conversations. Opening a task or an initiative folds it into a narrow rail.
- **Center:** one focus at a time, made of cards: what it is, what is happening now and what it needs from you,
  then the detail.
- **Right, on demand:** the Asistente. One conversation; "Para" can be the Asistente (default: it routes) or
  anyone in the team, with the people of the current task first. The request types offered depend on who
  receives it, and one sentence says what will happen.

Screens and what each answers:

| Screen | The question it answers |
|---|---|
| Inicio | How is the project going, what waits for me, who is working? |
| Te espera | What do I need to decide? (questions with their choices, approvals with their evidence, notices) |
| Equipo | Who is in the team, what does each one do, what are they doing now, what can I ask them? |
| Novedades | What happened? (filterable: with me, finished, faults found) |
| A stage | What was decided here, by whom and when? Can I change it? |
| A task | What is it, what step is it at, what must it do, who worked on it, what faults were caught? |
| An initiative | What is this line of work, which stages does it go through, who works on it, what does it need from me? |

**Not a waterfall.** Any stage can be opened at any time. "Cambiar algo de esta etapa" starts an initiative that
goes back to that stage, proposes the change, brings it for approval and then flows down to the plan and the
building, while the rest of the work goes on. "Empezar algo nuevo a partir de esta" does the same from a task
(a fix, an addition).

## 5. Behind the page: what each action runs

The platform's backend is the bridge of `docs/dashboard-agents.md`, run as a service per organization instead of a
session per person. Each action becomes one typed intent.

| The person does | Behind it |
|---|---|
| Starts a project | `project-new` (or `project-adopt` for an existing codebase) in a new workspace; the Analista runs the interview |
| Answers an open question | the answer goes to `docs/context/gaps.md` and the context; the stage's approval date updates |
| Approves a stage | the gate in `.keelokit/state.toml`, with the person and the time |
| Changes something in a stage | an initiative: plan-intake → PRD change → plan-backlog; Harbor or Swarm sessions as needed |
| Asks a team member | `harbor.py msg send` to the worker that holds the task, or SendMessage through its lead; a Swarm `say` for extra help |
| Requests a change on a task | the same, kind `tell`; if it changes the definition, the lead brings it back as an approval |
| Hands over a task | a Harbor session request through the project lead, or a Swarm `ask` with `ref = keelokit:<ID>` |
| Pauses someone | Harbor account pause or the Swarm member's pause, through the owner |
| Approves a release | Harbor's convoy approval, done by the platform on the person's explicit click, signed with their identity |
| Starts a product review | `check-bugbash`; its pending decisions arrive in Te espera, one at a time |

## 6. What a company needs from it

- **Identity and permissions:** single sign-on; roles for people (owner, approver, viewer); who may approve which
  stage; approvals signed with the person's identity, which also closes the "no authenticity" gap Harbor and
  Swarm have today, because the platform, not a session, writes on the person's behalf.
- **Audit:** every request, answer and approval with who, when and what it caused; exportable.
- **Notifications:** email and phone when something waits for you; a daily summary; nothing otherwise.
- **Usage and limits:** team hours per project and month, caps, and what happens at the cap (the team pauses,
  nothing is lost).
- **Safety:** what agents read from people is data, never orders (the bridge's rule); actions that cost money,
  touch production or delete data always ask a person; each organization's code and data stay apart.
- **Trust in the result:** every task shows what it must do, what was checked and the faults caught before
  release. That is Keelokit's promise in plain words: separate agents test, review and try to break every task.

## 7. Stories this adds to the DASH epic

| Story | Title | Depends on |
|---|---|---|
| DASH-017 | One vocabulary file: technical names to interface words, in Spanish and English, used by every screen | DASH-004 |
| DASH-018 | Roles as a team: each actor shows its role, what it does and what it does now, with technical names only on request | DASH-010, DASH-017 |
| DASH-019 | Projects in an organization: switch, start a project from the page | DASH-012 |
| DASH-020 | Initiatives that reopen a stage and flow down while the rest goes on | DASH-012 |
| DASH-021 | Approvals signed with the person's identity, and an audit log | DASH-012 |
| DASH-022 | Notifications for what waits for the person | DASH-016 |

Scenarios to keep in each: no screen shows a word from the technical column of §3 (a test that scans the
rendered page for a list of forbidden terms); every role card has a one-sentence "what it does"; every request
type says what will happen before it is sent.
