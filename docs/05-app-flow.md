# 5. App flow

## Whole journey

```mermaid
flowchart TD
  L[Start page with the form] --> P[Progress screen]
  L -->|Example profile| M
  P --> M[Skill map and readiness]
  M --> W[Weekly plan]
  W --> Q[Quiz]
  Q -->|Plan updated| W
  W --> B[User builds and pushes code]
  B --> R[Check my progress]
  R -->|Skill proven| M
  M --> T[Progress report]
  M --> C[Ask ProofPath]
  W --> C
```

## Screens

| Screen | User sees | User does | API calls |
|---|---|---|---|
| Start page | One-line pitch, the three statuses, and a form: GitHub username, resume, job post or role, hours, deadline, data notice | Submits, or opens the example profile | `POST /journeys`, or none for the example |
| Progress | Four steps with live state | Waits, or retries a failed step | `profile`, `gaps`, `plan` in order |
| Skill map | Readiness bar with one block per skill, chips by status, evidence links, rejected evidence with reasons | Opens evidence | `GET /journeys/current` |
| Weekly plan | Weeks, objectives, resources, build tasks, what did not fit | Opens a quiz, presses "Check my progress" | `rescan` |
| Quiz | 5 questions, then explanations and the plan change | Answers, submits | `quiz`, `grade` |
| Report | Acquired, in progress, remaining, next steps | Reads, shares screen | `report` |
| Chat panel | Answers with clickable citations | Asks | `chat` |

## First visit, step by step

```mermaid
sequenceDiagram
  participant U as User
  participant F as Frontend
  participant B as Backend
  participant C as Gemini
  participant G as GitHub
  U->>F: Submit onboarding form
  F->>B: POST /journeys
  B->>B: Read the resume
  B->>C: Read the job post
  B-->>F: Session token and journey
  F->>B: POST /agent/profile
  B->>G: List repos, read trees and files
  B->>C: Look for evidence the rules missed
  B->>B: Check every piece of evidence
  B-->>F: Skill map
  F->>B: POST /agent/gaps
  B-->>F: Readiness and gaps
  F->>B: POST /agent/plan
  B->>C: Write goals and build tasks
  B-->>F: Weekly plan
```

## The main demo moment

```mermaid
sequenceDiagram
  participant U as User
  participant F as Frontend
  participant B as Backend
  participant G as GitHub
  U->>G: Push a Kubernetes manifest
  U->>F: Press Check my progress
  F->>B: POST /agent/rescan
  B->>G: Which repos changed?
  B->>G: Read new files and who committed them
  B->>B: Check evidence, update score and plan
  B-->>F: Kubernetes: Claimed to Proven
  F-->>U: Chip flips, score rises, first goal done
```

## States every screen must handle

| State | What to show |
|---|---|
| Loading | The step that is running, not a bare spinner |
| Empty | What to do next. Example: "No public repos found. Your plan will help you build some." |
| Error | The API's `message`, and a retry button if `retryable` is true |
| No change after re-scan | "No new evidence yet", plus what would count, taken from `proves_when` |
| Evidence moved back | Which skill changed and why |
| Returning user | Restore from the saved session token |
| Session missing | Return to the start page. There is no account recovery. |

## Rules for the UI

- Never show a Proven chip without a link.
- Use a word or icon as well as colour for each status.
- Show when GitHub was last checked.
- The readiness bar opens the score breakdown.
