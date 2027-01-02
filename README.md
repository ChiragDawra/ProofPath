# ProofPath

Your resume says Kubernetes. Does your code?

ProofPath compares a resume with the public code on GitHub, shows which skills that code can prove,
and plans only what is still missing for the job you want. When you push new work, it checks again
and the skill turns **Proven**.

**Live app: [proof-path-six.vercel.app](https://proof-path-six.vercel.app)**

![Skill map: 59% ready, with each proven skill linked to the line of code behind it](docs/media/skill-map.png)

[Watch the demo](docs/media/demo.mp4) (3 minutes, with narration and captions). It checks a real GitHub account on
the live app, with a test resume, then shows the full loop with the built-in example profile, an invented developer.
Narration: [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), an AI voice. Music: Sascha Ende,
[ende.app](https://ende.app) (CC BY 4.0).

## How it works

1. **Check.** Give a GitHub username, a resume, and a job post or role. ProofPath reads your public
   repos and marks each skill.
2. **Plan.** It fits the missing skills into your hours and weeks, with things to build in your own repos.
3. **Practise.** Short quizzes find weak spots and add a review to the plan. They never change a
   skill's status or your score.
4. **Prove.** Push your work and press "Check my progress".

![After a push, Kubernetes turns Proven and the score goes from 59% to 65%](docs/media/proven.png)

| Status | Meaning |
|---|---|
| Proven | A file in a public repo you own shows it, with a link to the line |
| Claimed | It is on the resume, or the code only hints at it |
| Missing | The job asks for it, and it is in neither |

### The model proposes, code checks

AI models read job posts, search repos for evidence, and write plans, quizzes and answers. Ordinary
code decides what counts as proof, works out the score and fits the plan into weeks. A model cannot
mark a skill as Proven, and a database rule backs that up.

## Try it

Open the [live app](https://proof-path-six.vercel.app), or look through its
[API](https://proof-path-api.vercel.app/docs). To run the app on your own computer, you need
[Node.js](https://nodejs.org) 24:

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:3000. It uses the live API unless you set another one.

Either way, you can use:

- **Your own skills:** fill in the form. A first check takes about a minute.
- **Example profile:** press "Look around with an example profile". It makes no API calls, so it
  works without keys or a backend.

To run the backend as well, follow the [backend README](backend/README.md), then start the app with:

```bash
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

## Your data

- Only public repos that the account owns are read. ProofPath does not check who owns the account.
- Our own code reads the resume. Its text is never sent to an AI model.
- The job post, parts of your public code, quiz answers and questions go to Google Gemini, or to
  Groq if Gemini is unavailable.
- Everything is deleted after 30 days, or as soon as you press "Delete my data".

## What is in this repository

| Folder | Contents |
|---|---|
| [`frontend/`](frontend/) | The app: Next.js, React, TypeScript |
| [`backend/`](backend/) | The API and agents: Python, FastAPI, Gemini with Groq as backup |
| [`supabase/migrations/`](supabase/migrations/) | The Postgres tables |
| [`contracts/`](contracts/) | The API description and sample responses both sides share |
| [`docs/`](docs/) | Requirements, architecture, system design and build plan |

## Check your changes

```bash
cd backend && uv run pytest && uv run ruff check . && uv run ruff format --check .
cd frontend && npm run check && npm run build
```

The backend tests use a fake GitHub and a fake model, so they need no keys. After changing the API,
run the two commands in the [backend README](backend/README.md#for-the-frontend), then
`npm run contract` in `frontend/`. That updates the app's types and its example profile.
