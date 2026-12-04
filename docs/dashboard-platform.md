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

Every agent has a first name and a role, and is always written "Name · Role": "Sofía · Desarrolladora". The task
it works on is said apart, in what it is doing now, never glued to the role. The team page says it once: they are
all AI assistants, each with a name and a role, like a team of people.

| In the interface (es) | (en) | What it does, as the page says it | Behind it (only with technical details on) |
|---|---|---|---|
| Asistente | Assistant | It is who you talk to. It answers about the project and, if needed, passes your request to the right person. | the bridge that runs intents (`docs/dashboard-agents.md` §4) |
| Lucía · Jefa de proyecto | Project lead | Orders the work: decides which task comes next, assigns it and watches that nothing gets stuck. | Keelokit's coordinator and Harbor's harbormaster |
| Elena · Coordinadora de lanzamientos | Launch coordinator | Gathers the finished tasks, tests them together and prepares each launch. | Harbor's skipper (a convoy) and ship-release |
| Nora · Analista | Analyst | Checks that the problem and what the app will do are clear and complete before anything is built. | context-auditor, plan-intake, the PRD |
| Sofía · Desarrolladora | Developer | Builds one task end to end until it does everything asked. | a Harbor vessel running build-story's builder |
| Clara · Responsable de calidad | Quality lead | Before starting, writes how each task will be verified. At the end, gives the final OK. | build-story's verifier (modes A and B) |
| Bruno · Revisor del trabajo | Work reviewer | Reads finished work with fresh eyes and asks for changes. | build-story's reviewer |
| Iván · Probador | Tester | Uses each task as someone in a hurry or with bad intentions would, to find errors before people do. | build-story's breaker and cold breaker rounds |
| Refuerzo 1, Refuerzo 2 | Extra help | Joins when there is more work than the team can take. | Swarm members that claim tasks |
| Vos (responsable del producto) | You (product owner) | Decides what gets built and approves what the team cannot decide alone. | the gatekeeper; gates; person-only actions |

The three quality roles read apart because each says when it acts: before (Clara writes how to verify), during
(Bruno reviews, Iván tests to break it) and at the end (Clara gives the final OK).

Not shown at all: Harbor's dispatchers, the watch, accounts, seals, the ledger's judges. Their effects are said in
words ("Un refuerzo dejó de responder. Ya lo reemplazamos; no tenés que hacer nada.").

## 3. Words: the vocabulary of the interface

| Technical | Interface (es) | Interface (en) |
|---|---|---|
| intake | El problema | The problem |
| PRD; scope In / Later / Out | Qué va a hacer; Qué incluye / Para más adelante / Qué no incluye | What it will do; Included / Later / Not included |
| success metric | Cómo sabremos que funcionó | How we'll know it worked |
| gap | Pregunta abierta | Open question |
| invariant | Regla que nunca se rompe | Rule that never breaks |
| backlog; epic; story | Tareas y orden; Objetivo; Tarea | Tasks and order; Goal; Task |
| build | Desarrollo | Development |
| stack, skeleton, wave | (not shown) | — |
| Gherkin scenario; test passes | Lo que tiene que cumplir; verificado | What it must do; verified |
| build-story steps | Preparar cómo verificarla · Armarla · Revisarla · Buscar errores · Visto bueno final · Lista para lanzar | Plan how to verify · Build · Review · Find errors · Final OK · Ready to launch |
| breaker finding; escape | Error encontrado y corregido; error que se coló (y la verificación que quedó) | Error found and fixed; an error that slipped through |
| on the trunk; released | Lista para lanzar; Ya la usa la gente | Ready to launch; In use |
| convoy; sail | Lanzamiento; lanzar | Launch; launch |
| bug bash | Control final | Final check |
| workstream | Pedido en curso; Pedir algo | Request in progress; Ask for something |
| intent kinds | Preguntar · Cambiar algo que ya existe · Pedir algo nuevo · Frenar esta tarea · Aprobar | Ask · Change something · Ask for something new · Stop this task · Approve |
| message states | Enviado · Lo vio · Respondió | Sent · Seen · Replied |
| staging | La versión de prueba (Ver la app) | The test version |
| model, session, worktree, branch, commit | (not shown) | — |

## 4. Structure of the product

- **Organization → projects.** The top bar names the organization and the project, with a switch between
  projects. Each project has its own team, stages and initiatives.
- **Top bar:** search (⌘K) over tasks, people and stages; **Ver la app** (the test version, safe to use);
  notifications (what waits for you); the **Asistente**; your profile (people and permissions, notifications,
  plan usage, security, technical details).
- **Left:** Inicio, Te espera, Equipo, Novedades; the six **Etapas** (El problema, Qué va a hacer, Tareas y orden,
  Desarrollo, Control final, Lanzamiento), each with its state and date; the **Pedidos en curso**, like Claude
  Desktop's conversations. Opening a task or a request folds it into a narrow rail.
- **Center:** one focus at a time, made of cards: what it is, what is happening now and what it needs from you,
  then the detail.
- **Right, on demand:** the Asistente. The Asistente button always opens the Asistente, which answers about the
  project (dates, what is left, what happened today) from its data and routes only what needs someone else, saying
  to whom. "Para" can be anyone in the team, each with their own conversation. You just write; the request type
  (Preguntar by default) is folded away, offers only what that person accepts, and one sentence says what will happen.

Screens and what each answers:

| Screen | The question it answers |
|---|---|
| Inicio | How is the project going, will we make the date, what waits for me, who is working? |
| Te espera | What do I need to decide? (questions with their choices, approvals with the real content and their impact, notices; what I just decided, with undo; everything I decided, exportable) |
| Equipo | Who is in the team, what does each one do, what are they doing now, what can I ask them? |
| Novedades | What happened? (filterable: with me, finished, faults found) |
| A stage | What was decided here, by whom and when? Can I change it? |
| A task | What is it, what step is it at, what must it do, who worked on it, what faults were caught? |
| A request in progress | What is this line of work, which stages does it go through, who works on it, what does it need from me? |

**Not a waterfall.** Any stage can be opened at any time. "Cambiar algo de esta etapa" starts a request that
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
| Changes something in a stage | a request in progress: plan-intake → PRD change → plan-backlog; Harbor or Swarm sessions as needed |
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
| DASH-020 | Requests that reopen a stage, show at once in Pedidos en curso, and flow down while the rest goes on | DASH-012 |
| DASH-021 | Approvals signed with the person's identity, and an audit log | DASH-012 |
| DASH-022 | Notifications for what waits for the person | DASH-016 |

Scenarios to keep in each: no screen shows a word from the technical column of §3 (a test that scans the
rendered page for a list of forbidden terms); every role card has a one-sentence "what it does"; every request
type says what will happen before it is sent.

## 8. What a non-technical review changed

A fresh agent used v3 as "Marta", head of operations, who has never written code, and as a product designer. It
kept: Te espera with its counter and "the team keeps working meanwhile", one-click answers, the progress bar with
the target date, numbered stages with a status line, the task's steps, "errors found and fixed before reaching
people", the team's one-line descriptions, the hint under each request type.

What changed after it:

- **Words.** Iniciativas → Pedidos en curso; Construcción → Desarrollo; Publicación → Lanzamiento; Revisión general
  → Control final; Idea, Definición, Plan → El problema, Qué va a hacer, Tareas y orden; Auditor de fallas →
  Probador; Responsable de entregas → Coordinadora de lanzamientos; Encargar algo / Pedir un cambio → Pedir algo
  nuevo / Cambiar algo que ya existe; Pausar → Frenar esta tarea. Agents have first names; avatars show their initial.
- **Approvals show the real thing**: the rules as a table, what happens if you approve ("sale el viernes, lo ven
  las tres oficinas"), the error the tester caught, a link to try it in the test version. Approving closes the
  sheet, says what happened, and can be undone.
- **What you decided stays visible**: "Respondiste: «Esperar al viernes» · Deshacer", and a log of decisions with
  date and reason, exportable.
- **The Asistente answers** dates, what is left for the launch and today's summary; its button always opens it;
  each team member has their own conversation.
- **Asking for something new creates it**: it appears at once in Pedidos en curso, with the Analyst on it, and the
  page goes there.
- **Inicio says whether we make the date**, and why not if not.
- **Consistency**: an approved stage with a pending change reads "aprobada · con un cambio en revisión"; an open
  question already handled by a request points to it; "Preguntarle a Sofía" on a task goes to Sofía.
- **Company basics**: Ver la app, people and permissions, notifications (email, Slack or Teams, daily summary),
  plan usage, security promises, a pending count per project.
- **Phone**: one navigation (the bottom tabs); the request type folded so the conversation keeps its room.

Still open: real permissions per stage, delegation during holidays, undoing a launch, a portfolio view across
projects, notification settings that do something.
