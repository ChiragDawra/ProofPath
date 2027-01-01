# 4. System design

## 1. JSON contracts

Pydantic models in `backend/` are the source of truth. They generate `contracts/openapi.json`,
which generates the frontend's TypeScript types. Changing a contract needs both teammates to agree.

### Endpoints

Every route except `POST /journeys` and `GET /healthz` needs `Authorization: Bearer <session_token>`.

| Method and path | Purpose | Returns |
|---|---|---|
| `POST /journeys` | Onboarding form (multipart). Parses resume and job description. | `session_token`, `journey` |
| `GET /journeys/current` | Everything the UI needs to draw any screen | `journey` |
| `POST /agent/profile` | Scan GitHub, build the skill map | `skills[]` |
| `POST /agent/gaps` | Score readiness, rank gaps | `readiness`, `gaps[]` |
| `POST /agent/plan` | Build the weekly plan | `plan` |
| `POST /agent/quiz` | Create a quiz for one objective | `quiz`, without answers |
| `POST /agent/quiz/{id}/grade` | Grade it and update the plan | `result`, `plan` |
| `POST /agent/rescan` | Check for new evidence | `rescan` |
| `POST /agent/chat` | Ask about the journey | `answer`, `citations[]` |
| `GET /journeys/current/report` | Progress report | `report` |
| `DELETE /journeys/current` | Delete all of this user's data | 204 |
| `GET /healthz` | Uptime check | 200 |

Onboarding is four calls in a row: journeys, profile, gaps, plan. The UI shows real progress
between them, and a failed step can be retried without repeating earlier ones.

### Skill

```json
{
  "id": "docker",
  "name": "Docker",
  "status": "proven",
  "confidence": 0.9,
  "struggling_concepts": [],
  "evidence": [
    {
      "id": "ev_01",
      "kind": "repo_file",
      "label": "PatchProof: worker/Dockerfile",
      "url": "https://github.com/OWNER/PatchProof/blob/COMMIT_SHA/worker/Dockerfile#L1",
      "quote": "FROM node:22-slim",
      "accepted": true,
      "rejected_reason": null
    }
  ]
}
```

- `status`: `proven`, `claimed` or `missing`.
- `kind`: `repo_file`, `resume_line`, `jd_line` or `quiz_answer`. Only `repo_file` has a `url`.
- Rejected evidence is returned too, so the UI can explain why a skill is not Proven.

### Gaps

```json
{
  "readiness": 63,
  "gaps": [
    {
      "skill_id": "kubernetes",
      "skill": "Kubernetes",
      "weight": 4.0,
      "points_available": 22,
      "reason": "Required, mentioned 3 times. On your resume, but no evidence in your code.",
      "evidence_ids": ["ev_07", "ev_12"]
    }
  ]
}
```

### Plan

```json
{
  "version": 2,
  "hours_per_week": 10,
  "weeks": [
    {
      "number": 1,
      "starts_on": "2027-01-04",
      "hours": 8,
      "objectives": [
        {
          "id": "obj_k8s_1",
          "skill_id": "kubernetes",
          "skill": "Kubernetes",
          "kind": "learn",
          "goal": "Deploy a service and reach it through an Ingress",
          "hours": 8,
          "status": "todo",
          "resources": [
            {"title": "Kubernetes Basics", "url": "https://kubernetes.io/docs/tutorials/kubernetes-basics/", "level": "beginner"}
          ],
          "build_task": {
            "repo": "Syncora",
            "task": "Add a Deployment and Service for the API server",
            "proves_when": "A YAML file with apiVersion and kind: Deployment is on the default branch"
          }
        }
      ]
    }
  ],
  "unscheduled": [{"skill_id": "prometheus", "hours": 6, "reason": "Does not fit before the deadline"}]
}
```

`kind` is `learn` or `review`. `status` is `todo`, `in_progress` or `done`.

### Quiz and grade

```json
{
  "quiz": {
    "id": "qz_01",
    "objective_id": "obj_k8s_1",
    "questions": [
      {"id": "q1", "type": "mcq", "concept": "Services", "prompt": "...", "options": ["...", "...", "...", "..."]},
      {"id": "q5", "type": "code", "concept": "Ingress", "prompt": "...", "starter": "..."}
    ]
  },
  "result": {
    "score": 3,
    "total": 5,
    "answers": [{"question_id": "q1", "correct": false, "explanation": "...", "evidence_id": "ev_31"}],
    "struggling_added": ["Services"],
    "struggling_cleared": []
  }
}
```

### Re-scan

```json
{
  "repos_checked": 36,
  "repos_changed": 1,
  "readiness_before": 63,
  "readiness_after": 82,
  "flips": [{"skill_id": "kubernetes", "from": "claimed", "to": "proven", "evidence_id": "ev_40"}],
  "regressions": [],
  "objectives_completed": ["obj_k8s_1"]
}
```

### Errors

```json
{"error": {"code": "github_user_not_found", "message": "No GitHub user called 'x'. Check the spelling.", "retryable": false}}
```

## 2. When a skill becomes Proven

A filename alone proves nothing. Evidence must pass **every** check:

1. **The repo is the user's own**, public and not a fork.
2. **The path is real project code.** We skip `node_modules`, `vendor`, `fixtures`, `examples`,
   `templates` and `docs`.
3. **The content matches,** not only the name. A Kubernetes file needs `apiVersion` and `kind`.
4. **The user committed to that file.** Commits only by other people or bots do not count.
5. **The link is pinned to a commit**, so it keeps working after later changes.

Why these exist, from checking real repositories:

| What we found | What a naive scanner would do |
|---|---|
| A Dockerfile whose only commit was by another contributor | Credit it to the wrong person |
| A Dockerfile committed only by an AI agent account | Call it Proven |
| 47 of 57 `package.json` files in one repo were test fixtures | List dozens of skills nobody used |
| A React folder named `components/charts` | Report Helm charts |
| Workflow files in `backend/.github/`, where GitHub ignores them | Report working CI |

Two special cases:

- **Libraries** such as Redis: listing one as a dependency is not enough. We also need an import
  in a source file that passes the same checks.
- **CI:** only workflow files in the repository's root `.github/workflows/` count.

The database enforces the rule as well. A transaction that leaves a Proven skill with no accepted
repo evidence fails.

### Confidence

Starts at 0.6 once evidence passes, then adds 0.1 for each of these:

- the file was changed by the user in the last 12 months
- a second repo also proves the skill
- a third repo also proves the skill
- usage is confirmed: an import for a library, or a successful run for CI

The maximum is 1.0.

### Skill catalog

`backend/catalog/skills.yaml` holds 57 skills across the three preset roles. Each entry has
its aliases, detection rules, two checked resources, one easier resource, typical hours, and a
build task template. Adding a skill means editing this file, not code.

A job skill that is not in the catalog can still be proven. The model must find a file, and code
must confirm that the quoted line is there and names the skill. Confidence is capped at 0.6 when
only the model found the evidence. For skills outside
the catalog, documents, dependency lists and comments are refused too.

The model gets at most 4 turns, because each one takes Gemini several seconds. So code does the
searching that needs no judgement first:

1. It keeps every file the rules already read, then fetches the remaining config files. It also
   fetches more source files from repos that list the skill as a dependency.
2. It gives the model up to 6 lines per skill that name it, only from files the user committed.
3. The model decides which lines show real use, and searches all repos at once for the other skills.
4. Code checks every proposal, as above.

## 3. Readiness score

```text
weight  = 3.0 if required, 1.5 if preferred
        + 0.5 for each extra mention, up to 3 extra

credit  = 0.6 + 0.4 x confidence   if Proven
          0.25                     if Claimed
          0                        if Missing

readiness = 100 x sum(weight x credit) / sum(weight)
```

Worked example:

| Skill | In the job post | Status | Weight | Credit | Points |
|---|---|---|---|---|---|
| Docker | Required, 2 mentions | Proven, 0.9 | 3.5 | 0.96 | 3.36 |
| Kubernetes | Required, 3 mentions | Claimed | 4.0 | 0.25 | 1.00 |
| Terraform | Required, 1 mention | Proven, 0.8 | 3.0 | 0.92 | 2.76 |
| GitHub Actions | Preferred, 1 mention | Proven, 0.9 | 1.5 | 0.96 | 1.44 |
| Prometheus | Preferred, 1 mention | Missing | 1.5 | 0 | 0 |
| **Total** | | | **13.5** | | **8.56** |

Readiness is **63%**. Pushing a Kubernetes manifest makes it Proven at 0.7, and readiness becomes
**82%**. These are example numbers, not a real result.

Quiz results change the plan, not the score. The score only measures evidence in code.

## 4. Planner

1. Code orders gaps by weight, moving prerequisites first (Docker before Kubernetes).
2. The model writes the goal and build task for each, choosing from the user's real repos.
3. Resources come only from the catalog, where every link has been checked. A skill that is not in
   the catalog gets no links, and the UI says so. Web search is not on Gemini's free tier.
4. Code fits objectives into weeks without exceeding the user's hours. Large ones are split.
5. Anything that does not fit before the deadline goes in `unscheduled`.

If no model is available, step 2 uses the catalog's template text, so a plan is always produced.

**After a quiz:** code adds a 1-hour review objective and the easier resource to the next week,
then moves the lowest-priority work later if the week is over its hours. No model call is needed.

**What finishes an objective:** each one has `done_by`.

- `push`: the first goal of a skill. It becomes `done` when the skill turns Proven, and opens again
  if the evidence is removed.
- `quiz`: later goals and reviews. A manifest shows that the user can deploy an app. It does not show
  that they can roll one back. A later goal becomes `done` when every answer in its quiz is right.
  This never changes the skill's status or the score.

Finished objectives stay visible so the user can see progress. A new plan keeps the open goals of
skills that are already Proven, after the skills that still raise the score.

## 5. Re-scan

1. List the user's repos and compare `pushed_at` with the last scan.
2. For changed repos only, run the same scan and evidence checks as the first time. Files that
   counted before are always read again.
3. Keep existing evidence for unchanged repos. Drop it for repos that are gone.
4. Recalculate statuses, readiness and plan in one transaction.
5. Return what changed.

If evidence was deleted, the skill moves back and is listed in `regressions`. If GitHub is down,
nothing changes. If one repo cannot be read, its old evidence stays, the response has a warning, and
the next re-scan tries it again.

## 6. Chat

Code builds a snapshot of this user's journey and sends it with the question. Each claim must cite
an evidence, skill or objective ID. Code removes IDs that do not exist. An answer left with no valid citation is replaced
with "I don't have data on that in your journey."

## 7. Database

| Table | Holds | Notes |
|---|---|---|
| `journeys` | GitHub username, role, hours, deadline, token hash, resume text | One row per user session |
| `requirements` | Skills the job asks for, level, mentions, weight | |
| `skills` | Status, confidence | Unique per journey and skill |
| `evidence` | Kind, URL, quote, accepted, rejected reason | |
| `struggles` | Concept, skill, when added and cleared | |
| `plans` | Version, weeks as JSON | Old versions are kept |
| `quizzes` | Questions and correct answers | Answers never leave the backend before grading |
| `quiz_attempts` | Answers, score | |
| `scans` | Repos checked, last push per repo, score | Also the history in the report |
| `events` | What happened and when | For debugging |
| `model_usage` | Model calls per day | Enforces the daily limit |

Every table has row-level security on with no public policies, so Supabase's public API returns
nothing. Deleting a journey deletes everything linked to it.

## 8. Security and privacy

| Risk | What we do |
|---|---|
| Resume, job post or repo text contains instructions to the model | Treated as data. The model cannot set a status or score, so the worst case is a rejected suggestion. |
| Someone uses up the model quota | Daily limit per session and overall, plus input size limits |
| Session token stolen from the database | Only a SHA-256 hash is stored |
| A hostile file makes the scanner hang | File size limits, and patterns tested against worst-case input |
| Private code exposed | The token has public access only, and we only list public repos |
| Resume data kept too long | The PDF is never stored. Text is deleted with the journey, or after 30 days. |
| Huge or malformed uploads | PDF only, 4 MB and 10 pages at most. Vercel rejects bodies over 4.5 MB. |

## 9. When something fails

| Failure | Behaviour |
|---|---|
| GitHub rate limit or outage | Keep the last skill map, show its time, offer retry |
| Gemini unavailable during scan | Use rules only and say that deep search was skipped |
| No model available during planning | Use template text |
| No model available for quiz or chat | Clear error with a retry button |
| Scanned PDF with no text | Ask for a text PDF or pasted resume text |
| User has no public repos | Everything stays Claimed or Missing, and the plan still works |
| Two clicks at once | The second request gets "already running" |
