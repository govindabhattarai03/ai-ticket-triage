# AI Ticket Triage

![tests](https://github.com/govindabhattarai03/ai-ticket-triage/actions/workflows/tests.yml/badge.svg)

An internal tool that uses an LLM to automate how a company handles incoming support tickets
(English and French): classify each ticket, score its urgency, summarise it, apply business rules
and route it to the right team with an SLA. Results are stored in SQLite, measured against
labelled data, and shown on a live dashboard. Everything runs with one `docker compose up`.

**Stack:** Python · FastAPI · Pydantic · Gemini (OpenAI-compatible API) / Ollama · SQLite ·
pandas · Streamlit · Docker · GitHub Actions · pytest

![Dashboard](docs/dashboard.png)

## Results

Measured on 50 labelled tickets (EN/FR) with `gemini-3.5-flash-lite`.
Full reports: [`reports/evaluation.md`](reports/evaluation.md) and
[`reports/model_comparison.md`](reports/model_comparison.md).

| Metric | Result |
|---|---|
| Category accuracy | **100%** |
| Urgency accuracy (after business rules) | **88%** (90% on a later run) |
| High-urgency tickets caught | **11 / 11** |
| Serious urgency errors (high ↔ low) | **0** |
| Invalid JSON answers retried | 0 |
| Tokens per ticket | ~383 (324 in, 59 out) |
| Estimated cost per 1,000 tickets (paid tier) | **~$0.24** |
| Median time per ticket (free tier) | 21.7 s on one day, 5.5 s on another |

### What the measurements showed

- **Urgency errors are all one step off.** The 6 wrong urgencies are medium ↔ high or medium ↔ low
  (3 too high, 3 too low). The model never called a high-urgency ticket low, which is the error
  that would hurt most.
- **Speed depends on the provider, not on the code.** Same model, same code, same tickets: the median
  time was 21.7 s one day and 5.5 s another. The metrics rule out the usual suspects: 0 rate limits
  (HTTP 429), 0 JSON retries, and short answers (~59 output tokens). The larger Gemini models answered
  `503 "high demand"` on the free tier. In production this means a paid tier, a timeout
  (`LLM_TIMEOUT`), retries with backoff, and a fallback, all of which the client already has.
- **The business rules changed no urgency on this dataset**, because the LLM already got those
  tickets right. They are guarantees, not fixes: the one security incident (T022) is always sent to
  the security team and to a human, whatever the model says. The rules are tested against all
  50 labels so they can never overturn a correct answer.
- **The LLM's confidence score is not useful.** Every answer had confidence ≥ 0.8, wrong ones
  included, so confidence alone cannot decide which tickets a human should check.
- **50 tickets is small.** 100% category accuracy here does not mean 100% in production; a bigger
  dataset is the first next step (see *Limitations*).

## Roadmap

- [x] **Stage 1:** project setup, ticket data model, FastAPI service, labelled sample dataset, tests
- [x] **Stage 2:** LLM client and ticket classification with validated JSON output
- [x] **Stage 3:** urgency and summary from the LLM, business rules, routing to teams with SLAs
- [x] **Stage 4:** SQLite storage and an idempotent, resumable batch job
- [x] **Stage 5:** evaluation against labels, and model comparison (accuracy, speed, rate limits, cost)
- [x] **Stage 6:** Docker and docker compose, CI that tests the container, Streamlit dashboard, documentation

## Quick start with Docker

```bash
cp .env.example .env        # Windows: copy .env.example .env
                            # then put your Gemini key in .env, or set LLM_PROVIDER=fake (no key needed)
docker compose up --build
```

- API: <http://localhost:8000/docs>
- Dashboard: <http://localhost:8501>

In a second terminal, triage the 50 sample tickets and watch the dashboard fill up:

```bash
docker compose exec api python -m app.batch data/sample_tickets.jsonl
```

The database lives in the Docker volume `ticket-data`, so it survives restarts and rebuilds.
`docker compose down` stops everything; `docker compose down -v` also deletes the data.

## How triage works

```mermaid
flowchart LR
    T[New ticket] --> C[1. LLM<br/>category, urgency,<br/>summary, confidence]
    C --> R[2. Business rules<br/>security, mass impact,<br/>customer urgency]
    R --> X[3. Routing<br/>team + SLA]
    X --> E[Engineering / Finance /<br/>Account support / Product /<br/>General support]
    X --> S[Security]
    X --> H[Human review]
```

The LLM is used for what it does well: understanding free text in English or French.
Decisions that must be predictable and auditable are made in plain code:

| Rule | Effect |
|---|---|
| Security incident (hacked, suspicious login, phishing, *piraté*…) | always **high**, sent to the **security** team, human review |
| Many people blocked (*"none of our 300 employees"*, *"all users"*…) | raised to **high** (not for feature requests) |
| Customer says "urgent" | never left at **low**, raised to **medium** only |
| Feature request | never **high**: capped at **medium** |

Every rule that fires is listed in `rules_applied`, so each decision can be explained.
Tickets the AI is unsure about (confidence < 0.5 or invalid output) go to **human review**.
The rules are tested against the 50 labelled tickets so they never overturn a correct label.

| Final urgency | SLA (first answer within) |
|---|---|
| high | 4 hours |
| medium | 24 hours |
| low | 72 hours |

## How classification works

```mermaid
flowchart LR
    T[Ticket] --> P[Prompt:<br/>categories + JSON format]
    P --> L[LLM<br/>Gemini / Ollama]
    L --> X[Extract JSON]
    X --> V{Valid?<br/>Pydantic}
    V -- yes --> R[Triage result]
    V -- no --> F[Ask again with<br/>the exact error]
    F --> L
    V -- still no after retries --> H[category = other<br/>needs human review]
```

LLMs don't always follow instructions: they wrap JSON in code fences, add sentences, or invent categories.
So the answer is never trusted blindly:

1. The JSON object is extracted from the answer, even if surrounded by text.
2. It is validated against a Pydantic model (category must be one of 5 values, confidence between 0 and 1).
3. If invalid, the LLM is asked again, and told exactly which field was wrong.
4. If it still fails, the ticket falls back to `other` and is flagged for a human. The API never crashes.
5. Low-confidence answers (< 0.5) are also flagged for human review.

The LLM is behind a small interface (`complete(system, user) -> str`), so the provider can be swapped by changing one setting:

| `LLM_PROVIDER` | What it uses |
|---|---|
| `gemini` | Google Gemini through its OpenAI-compatible API (free key from [Google AI Studio](https://aistudio.google.com)) |
| `ollama` | A model running locally with [Ollama](https://ollama.com), no key, no data leaves the machine |
| `fake` | A keyword-based stand-in: works offline, used for development and tests |

## Run it without Docker

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env             # then put your Gemini key in .env (or set LLM_PROVIDER=fake)
uvicorn app.main:app --reload    # open http://localhost:8000/docs
streamlit run app/dashboard.py   # open http://localhost:8501
pytest -q
```

Try it: `POST /tickets` to create a ticket, then `POST /tickets/{id}/triage`.
Tickets are saved in `tickets.db` (SQLite), so they are still there after a restart.

## Batch processing

Triage a whole file of tickets in one command (results are stored in `tickets.db`):

```bash
python -m app.batch data/sample_tickets.jsonl            # all 50 tickets
python -m app.batch data/sample_tickets.jsonl --limit 5  # just the first 5
```

```
[1/50] T001 bug             -> engineering     medium SLA 24h  (0.8s)
[2/50] T002 billing         -> finance         medium SLA 24h  (0.7s)
[3/50] T003 account_access  -> account_support high   SLA  4h  (0.9s)
...
=== Batch summary ===
Triaged now: 50   Already done (skipped): 0
All tickets in the database:
  by team           {'finance': 11, 'engineering': 10, ...}
```

The job is built like a production data pipeline:

- **Idempotent:** each ticket keeps its id from the file and finished tickets are skipped,
  so running the job twice never triages (or pays for) a ticket twice.
- **Resumable:** if the LLM stops answering (rate limit, quota, network), the job stops cleanly;
  run the same command again and it continues where it stopped.
- **Rate-limit friendly:** waits 4 seconds between LLM calls by default (`--delay`).

## Evaluation

After the batch job, compare the results with the correct labels:

```bash
python -m app.evaluate data/sample_tickets.jsonl
```

It prints a summary and writes a full report to [`reports/evaluation.md`](reports/evaluation.md):
category accuracy, urgency accuracy before and after the business rules, serious errors
(high ↔ low), confusion matrices, and whether the LLM's confidence can be trusted.

## Comparing models

Every triage records its cost: time, LLM requests, rate-limit waits (HTTP 429) and tokens.
Run the batch once per model into separate databases, then compare:

```bash
python -m app.batch data/sample_tickets.jsonl --model gemini-3.5-flash-lite --db runs/flash-lite.db
python -m app.batch data/sample_tickets.jsonl --model gemini-3.8-flash      --db runs/flash.db
python -m app.compare data/sample_tickets.jsonl runs/flash-lite.db runs/flash.db
```

The result is written to [`reports/model_comparison.md`](reports/model_comparison.md): accuracy,
median / 95th percentile time, retries, rate limits, tokens per ticket and the estimated cost
of 1,000 tickets at paid-tier prices.

New metric columns were added to the database with a small migration (`ALTER TABLE … ADD COLUMN`
on startup), so databases created before this stage keep working with their data intact.

## Analysing the results with SQL

Each ticket is one row in the `tickets` table, with the LLM's answer (`llm_urgency`) and the
final decision after the rules (`final_urgency`) in separate columns. Open `tickets.db` with
any SQLite tool (e.g. *DB Browser for SQLite*, or the *SQLite Viewer* extension in VS Code):

```sql
-- How many tickets each team received, by urgency
SELECT team, final_urgency, COUNT(*) AS tickets
FROM tickets GROUP BY team, final_urgency ORDER BY team;

-- Where the business rules overruled the LLM
SELECT id, subject, llm_urgency, final_urgency, rules_applied
FROM tickets WHERE llm_urgency <> final_urgency;

-- Tickets waiting for a human
SELECT id, subject, category, confidence FROM tickets WHERE needs_human_review = 1;
```

## Dashboard

`app/dashboard.py` is a Streamlit page that reads the same SQLite database as the API:
headline numbers (tickets routed, high-urgency share, human review, median time, estimated cost),
tickets per team and per urgency, accuracy against the labelled tickets, and the latest tickets.

- It opens the database **read-only** (`?mode=ro`), so it can never change or lock the API's data.
- Results are cached for 10 seconds, so the page stays fast while the batch job is writing.
- It copes with databases created before the metrics existed (stage 4): a read-only reader
  cannot migrate the schema, so missing columns are filled in after reading instead of crashing.
- The data logic (`app/dashboard_data.py`) is separate from the page, so it is unit-tested,
  and the page itself is rendered in the tests with Streamlit's `AppTest`.

## Docker and CI

- **One image, two services.** `docker compose` runs the API and the dashboard from the same image,
  sharing one named volume for the database.
- **Small and safe image:** `python:3.12-slim`, dependencies installed before the code is copied
  (so code changes rebuild in seconds), runs as a non-root user, `HEALTHCHECK` on `/health`.
- **No secrets in the image:** `.dockerignore` excludes `.env`, databases and local runs; the key
  is passed at runtime with `env_file`. Without a `.env`, the app starts with the offline fake LLM.
- **GitHub Actions** runs two jobs on every push: `test` (all unit tests) and `docker`, which builds
  the image, starts the API and the dashboard, creates and triages a ticket through the API, and
  checks the dashboard's health endpoint.

## API

| Method | Endpoint | What it does |
|---|---|---|
| GET | `/health` | Service status |
| POST | `/tickets` | Receive a new ticket (validated) |
| GET | `/tickets` | List tickets, newest first |
| GET | `/tickets/{id}` | Get one ticket |
| POST | `/tickets/{id}/classify` | LLM classification only |
| POST | `/tickets/{id}/triage` | Full workflow: LLM → business rules → team and SLA |
| GET | `/stats` | Ticket counts, total and per category |

## Project structure

```
app/
  main.py               FastAPI endpoints
  models.py             Ticket, Classification, TriageResult, Routing and TriageMetrics models (Pydantic)
  store.py              SQLite storage (one row per ticket, LLM answer and final decision in separate columns)
  config.py             settings from .env
  llm/
    base.py             the LLM interface
    openai_compat.py    HTTP client for Gemini / Ollama, with retries on rate limits
    fake.py             offline fake LLM
    factory.py          picks the client from LLM_PROVIDER
  triage/
    classifier.py       prompt, JSON extraction, validation, retries, fallback
    rules.py            business rules (security, mass impact, urgency)
    router.py           team lookup and SLA
    pipeline.py         connects the steps: LLM -> rules -> routing
  batch.py              command-line job: triage a JSONL file into the database
  evaluate.py           compares results with the labels, writes reports/evaluation.md
  compare.py            compares model runs side by side, writes reports/model_comparison.md
  dashboard.py          Streamlit page
  dashboard_data.py     the dashboard's data logic (read-only SQL, KPIs, accuracy), unit-tested
data/sample_tickets.jsonl   50 labelled tickets (EN/FR) for evaluation
reports/                    evaluation and model comparison reports
docs/dashboard.png          dashboard screenshot
tests/                      69 tests, no network, API key or database file needed
Dockerfile                  API / dashboard image
docker-compose.yml          API + dashboard + shared database volume
.github/workflows/tests.yml CI: unit tests, then build and smoke-test the container
```

## Limitations and next steps

- **Bigger evaluation set.** 50 tickets is enough to find bugs, not to prove accuracy.
  Next: a few hundred real (anonymised) tickets.
- **Better signal for human review.** The model's own confidence did not separate right from wrong
  answers. Options: ask twice and compare, or flag tickets where the rules and the LLM disagree.
- **Throughput.** Tickets are triaged one at a time inside the request. With real volume,
  triage would move to a queue with workers, and SQLite (one writer at a time) to PostgreSQL.
- **Security of the API.** There is no authentication yet; an internal deployment would sit
  behind the company's SSO.