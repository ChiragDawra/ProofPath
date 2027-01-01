# 3. Tech stack

| Layer | Choice | Why | Rejected |
|---|---|---|---|
| Frontend | Next.js on Vercel | In the spec, quick to deploy | |
| Backend | Python 3.13, FastAPI, Pydantic | Pydantic models validate data, constrain the model's output and generate the frontend's types | Node: weaker PDF parsing |
| Backend host | Vercel, as a second project from this repo | One platform, requests can run up to 300 seconds | A free-tier host that sleeps: a cold start could stall the demo |
| Database | Supabase Postgres, reached with `psycopg` through the connection pooler | Replacing a plan needs real transactions | Calling Supabase from the browser: exposes data rules to the client |
| Model | Gemini (`gemini-3.5-flash-lite`) through the official `google-genai` SDK | Structured output, tool calling, and a free tier | Claude: no API key available. Gemini Carbon and Neon: not on the free tier. |
| Backup model | Groq (`openai/gpt-oss-120b`), used when Gemini is over quota or down | Strict JSON output, free tier | Using Groq for everything: its free tier allows 8,000 tokens a minute, too few for searching repos |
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

The finished scanner also reads the chosen files and checks who committed them. The same account
takes 12 to 13 seconds, with 16 repos at a time. The model-led search after it takes another 10 to
20 seconds, mostly waiting for Gemini. A full skill map took 33 and 39 seconds from a laptop in India
with the database in Frankfurt. A re-scan with no changes takes about 1 second, because it only reads repos
whose `pushed_at` date has changed.

## Model settings

- **Which Gemini:** on 1 January 2027, `gemini-helium` took 24 to 39 seconds for a tiny request on our
  free-tier key, at every thinking level. `gemini-3.5-flash-lite` took 1 to 5 seconds, and its
  quizzes and grades were good enough. Change `GEMINI_MODEL` to switch.
- **Thinking level:** `low` for reading job posts, searching repos and chat. `medium` for plans,
  quizzes and grading.
- **Structured output** on every call that feeds the UI. A response that does not match the schema
  is discarded, and the model gets up to two more tries.
- **Backup:** if Gemini is over quota, down or silent for 30 seconds, short calls go to Groq. Its free
  tier allows 8,000 tokens a minute, so chat sends a shortened journey. Searching repos for extra
  evidence is skipped, and the response says so.
- **Privacy:** Google may use free-tier content to improve its products, so **resume text is never
  sent to a model**. Our own code reads it. The onboarding screen must say that the job post, quiz
  answers and questions go to Google or Groq, along with public code.

**Cost:** free on both free tiers, within their request limits. Google shows each project's own
limits in AI Studio, so check them before the demo. One full journey needs roughly 10 to 25 model
calls. That is an estimate, not a measurement.

## Settings the backend needs

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Main model |
| `GROQ_API_KEY` | Backup model, optional |
| `GITHUB_TOKEN` | Fine-grained token with public read access only |
| `DATABASE_URL` | Supabase transaction pooler string. The pooler supports neither prepared statements nor pipelining, so the code uses neither. |
| `ALLOWED_ORIGINS` | Frontend addresses allowed to call the API |
| `DAILY_MODEL_CALL_LIMIT` | Spending guard |

Secrets live in Vercel settings and a local `.env` that git ignores. This repository is public.
