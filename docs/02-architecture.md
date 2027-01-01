# 2. Architecture

## The main idea

**The model proposes, code checks.** The model reads messy text and suggests things. Ordinary code
decides statuses, scores and schedules, so those are repeatable and can be explained.

| The model does | Code does |
|---|---|
| Pull skills out of a resume or job description | Match them to known skill names |
| Look through repos for evidence the rules missed | Accept or reject each piece of evidence |
| Write goals, build tasks and quiz questions | Calculate readiness and fit work into weeks |
| Grade the code question, explain answers | Grade multiple choice, set Struggling tags |

## System view

```mermaid
flowchart LR
  U[User] --> FE[Next.js frontend]
  FE -->|HTTPS, JSON| API[FastAPI backend]
  subgraph API_BOX[Backend]
    API --> ORC[Orchestrator]
    ORC --> PR[Profiler]
    ORC --> GA[Gap analyzer]
    ORC --> PL[Planner]
    ORC --> CO[Coach]
    PR --> EV[Evidence checker]
    GA --> SC[Readiness scorer]
    PL --> SH[Scheduler]
  end
  PR --> GH[GitHub REST API]
  PR --> CL[Gemini API, Groq as backup]
  GA --> CL
  PL --> CL
  CO --> CL
  API --> DB[(Supabase Postgres)]
```

The browser never talks to Supabase, GitHub or the model directly. All keys stay on the backend.

## Agents

| Agent | Tools | Output | Checked by |
|---|---|---|---|
| Profiler | `list_files`, `search_code`, `read_file`, `propose_evidence` | `skills[]` | Evidence checker |
| Gap analyzer | None. Reads the job post. | `gaps[]`, `readiness` | Readiness scorer |
| Planner | None. Resources come from the catalog. | `weeks[]` | Scheduler and repo list |
| Coach | None. Code gives it a snapshot of this user's journey. | quiz, grade, chat answer | Schema and citation check |

The **orchestrator** is plain code: a fixed order with saved results. The Profiler is
where the model chooses its own tool calls, within a fixed limit.

### One change from the original spec

A skill can only be Missing if we already know what the job needs. So the job post has to be read
**before** the Profiler finishes, not after it. We parse the resume and job description together
at onboarding. Agent outputs keep the shapes in the spec.

## The loop that makes it adaptive

```mermaid
flowchart TD
  A[Resume, GitHub, job description] --> B[Skill map]
  B --> C[Readiness and gaps]
  C --> D[Weekly plan]
  D --> E{User acts}
  E -->|Takes a quiz| F[Struggling tags]
  F -->|Add review session| D
  E -->|Pushes code| G[Re-scan]
  G -->|New evidence| B
```

## Repository layout

| Folder | Contents | Owner |
|---|---|---|
| `backend/` | FastAPI service, agents, tests | Chirag |
| `supabase/migrations/` | Database schema | Chirag |
| `contracts/` | Generated OpenAPI file and mock JSON | Chirag writes, both review |
| `frontend/` | Next.js app | Teammate |
| `docs/` | This plan | Both |
