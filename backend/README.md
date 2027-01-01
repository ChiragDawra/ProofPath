# ProofPath backend

FastAPI service with the agents, evidence checks and database code. Design:
[system design](../docs/04-system-design.md).

## Run it

You need [uv](https://docs.astral.sh/uv/) and a Postgres database.

```bash
cd backend
uv sync
cp .env.example .env          # then fill it in
createdb proofpath            # skip both lines if you use Supabase: its tables exist already
psql proofpath -f ../supabase/migrations/20270101165203_init.sql
uv run uvicorn app:app --reload
```

Open http://localhost:8000/docs to try every route.

| Without | What still works |
|---|---|
| A Gemini or Groq key | Everything except quizzes, code grading and chat. Plans use template text. |
| `GITHUB_TOKEN` | Onboarding only. Scanning needs a token: use a fine-grained one with public read access. |

With Supabase, set `DATABASE_URL` to the **transaction pooler** string (port 6543): click Connect in the
dashboard, copy it, and replace `[YOUR-PASSWORD]` **including the square brackets**. The direct string
(`db.<project>.supabase.co`) also works, but only from networks with IPv6.

The database is in Frankfurt, so `vercel.json` runs the API there too. From India each query takes about
170 ms, which makes a local server feel slow: about 2.5 seconds to load a journey.

## Test it

```bash
uv run pytest                 # starts its own throwaway Postgres if initdb is installed
uv run ruff check . && uv run ruff format --check .
```

Tests use a fake GitHub and a fake model, so they need no keys. To use another database, set
`TEST_DATABASE_URL`. That database is **wiped**, so its name must contain `test`.

## For the frontend

- `contracts/openapi.json` describes every route. Generate types with
  `npx openapi-typescript ../contracts/openapi.json -o types.ts`.
- `contracts/mocks/*.json` holds one real response per screen. The person and repos are made up, so
  the GitHub links in them do not open.

After changing `contracts.py` or a route:

```bash
uv run python scripts/export_contracts.py
uv run pytest tests/make_mocks.py
```

## Where things are

| File | Job |
|---|---|
| `proofpath/main.py` | Routes and error format |
| `proofpath/service.py` | What each route does, in order |
| `proofpath/scanner.py`, `github.py` | Finds evidence in repos and decides what counts |
| `proofpath/evidence.py` | Turns evidence into Proven, Claimed or Missing |
| `proofpath/documents.py` | Reads resumes and job posts |
| `proofpath/scoring.py`, `scheduler.py` | Readiness, and fitting work into weeks |
| `proofpath/agents/` | Everything that asks a model |
| `proofpath/llm.py` | Gemini, with Groq as backup |
| `proofpath/store.py` | All SQL |
| `catalog/` | Skills, detection rules, links and preset roles |

To add a skill, edit `catalog/skills.yaml`, then run `uv run python scripts/check_links.py`.
