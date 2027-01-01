# 6. Build plan

## Decisions

Agreed on 1 January 2027.

| # | Question | Decision | Affects |
|---|---|---|---|
| D1 | Do files committed only by someone else or a bot count as proof? | **No.** Show them as rejected evidence with the reason. | Profiler |
| D2 | Which model? | **Gemini, with Groq as backup.** Both have free tiers. | All agents |
| D3 | Where does the backend run? | **Vercel**, as a second project | Deploy |
| D4 | Does the readiness score ignore quizzes? | **Yes.** It only measures code evidence. | Scorer |

## Needed from people

| # | Item | Who | Needed by |
|---|---|---|---|
| N1 | Submission deadline, judging criteria, and whether a live link is required | Chirag | Now. It sets the schedule. |
| N2 | Hackathon rules on existing code and AI tools | Chirag | Now |
| N3 | Gemini API key, and a Groq key if possible | Chirag | Day 1 |
| N4 | Approval to create a Supabase project | Chirag | Day 1 |
| N5 | Teammate added to this repository | Chirag | Day 1 |
| N6 | Fine-grained GitHub token, public read only | Chirag | Day 1 |
| N7 | A real Cloud/DevOps job post, and a resume PDF kept out of this repo | Chirag | Day 2 |

## Order of work

The days are a guide until N1 is answered.

| Step | Chirag: backend | Teammate: frontend | Finished when |
|---|---|---|---|
| **1. Contracts** (day 1) | Pydantic models, OpenAPI file, mock JSON, schema migration | Next.js app, types from contracts | The frontend draws the skill map from mock data |
| **2. Evidence** (day 1) | GitHub scanner, evidence checks, skill catalog, resume parsing | Onboarding, skill map | A real scan gives correct statuses, checked by hand |
| **3. Score and plan** (day 2) | Job parser, scorer, planner | Gauge, plan board, real API | Onboarding to plan works with real data |
| **4. Quiz** (day 3) | Quiz, grading, replanning | Quiz screen | A wrong answer visibly changes the plan |
| **5. Re-scan** (day 3) | Change detection, update | Flip animation | A real push flips a skill in under 10 seconds |
| **6. Report and chat** (day 3) | Report, chat with citations | Report page, chat panel | The three demo questions answer with valid citations |
| **7. Ship** (day 4) | Deploy, full run, fixes | README, video, second profile | The demo runs twice in a row on the live link |

Deploy an empty backend and frontend at the end of step 1, so deployment problems show up early.

**If time runs short, cut in this order:** model-led evidence search,
report page polish, the code question in quizzes. Never cut the evidence checks or re-scan.

## How we test

| What | How |
|---|---|
| Evidence checks | Recorded GitHub responses, with one test for each trap in the system design |
| Scorer and scheduler | Unit tests, including the worked example (63, then 82) |
| The Proven rule | A database test that tries to break it and must fail |
| Model outputs | Fake answers that break each rule. Real answers need a key, so they are not tested yet. |
| Full journey | One scripted run against the live link before recording |

## Demo risks

| Risk | Preparation |
|---|---|
| The live push does not show up | Rehearse it. Prepare the manifest on a branch and merge it live. |
| Conference wifi fails | Record a full run beforehand, and say so if it is used |
| The score differs from the script | Write the script after the first real scan. Do not promise a number in advance. |
| Kubernetes is already Proven from rehearsal | Rehearse in a different repo, then delete the file and re-scan |

## Working in the repository

- `main` always works. Each step gets its own branch and pull request.
- Each person stays in their own folders. Contract changes need both to agree.
- Never commit resumes, keys or `.env` files. The repository is public.
