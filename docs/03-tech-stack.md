# 3. Tech stack

| Layer | Choice | Why | Rejected |
|---|---|---|---|
| Frontend | Next.js on Vercel | In the spec, quick to deploy | |
| Backend | Python 3.13, FastAPI, Pydantic | Pydantic models validate data, constrain Claude's output and generate the frontend's types | Node: weaker PDF parsing |
| Backend host | Vercel, as a second project from this repo | One platform, requests can run up to 300 seconds | A free-tier host that sleeps: a cold start could stall the demo |
| Database | Supabase Postgres, reached with `psycopg` through the connection pooler | Replacing a plan needs real transactions | Calling Supabase from the browser: exposes data rules to the client |
| Model | Claude Opus 5.6 (`claude-opus-5-6`) through the official `anthropic` SDK | Structured output and tool calling | Supporting Gemini too: twice the prompt testing for no demo value |
| Resume text | `pdfplumber` | In the spec | OCR for scanned PDFs: out of scope, we show a clear error |
| GitHub | REST API with a server token | 5,000 requests an hour | See the scan comparison below |
| Types | OpenAPI to TypeScript with `openapi-typescript` | Frontend and backend cannot drift apart | Hand-written types |
| Tests | `pytest`, recorded GitHub responses, local Postgres | Fast and repeatable without network access | |
| Tooling | `uv`, `ruff`, GitHub Actions | | |

## How we scan GitHub

Measured on 1 January 2027 against an account with 36 public, non-fork repositories, 8 requests at a time.

| Approach | Result |
|---|---|
| Download every repo as an archive | 62 seconds, and 4 repos hit the 40-second limit |
| **Read every file tree, then fetch only files that matter** | **4 seconds for all trees**, plus the selected files |

An unchanged tree requested with its ETag returned `304 Not Modified`, so repeat scans are cheap.

## Model settings

- **Effort:** `low` for parsing and grading, `medium` for the Profiler, Planner and chat.
- **Structured output** on every call that feeds the UI. A response that stops for any reason other
  than finishing is discarded and retried once.
- **Refusal fallback** is turned on, so a declined request is retried on another model.
- **Data retention:** Opus 5.6 requires 30-day retention of API data by Anthropic. Resumes are
  personal data, so the onboarding screen must say this.

**Estimated cost: about $1 per full demo journey** (onboarding, two quizzes, three chat questions).
This is calculated from expected token counts at $4 in and $20 out per million tokens. It has not
been measured yet.

## Settings the backend needs

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Claude |
| `GITHUB_TOKEN` | Fine-grained token with public read access only |
| `DATABASE_URL` | Supabase pooler connection string |
| `ALLOWED_ORIGINS` | Frontend addresses allowed to call the API |
| `DAILY_MODEL_CALL_LIMIT` | Spending guard |

Secrets live in Vercel settings and a local `.env` that git ignores. This repository is public.
