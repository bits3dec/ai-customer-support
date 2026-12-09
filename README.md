# AI Customer Support

An AI email agent for **Preetom's Shop**, a home and outdoor store that sells on Amazon. It polls a Gmail inbox, sorts each customer email into a section, writes a reply from a Postgres knowledge base, and hands risky cases to a person.

> **Design rule:** *the models propose, Python decides.* LLMs classify and draft replies. Deterministic code makes the final reply-or-escalate call.

The repo has two parts:

- **Backend** ([app/](app/)): a Python poller that runs the email pipeline, plus a FastAPI server with a small JSON API.
- **Frontend** ([dashboard/](dashboard/)): a React dashboard to watch events, read tickets and edit the knowledge base. FastAPI serves the built dashboard from `/`.

![Overview: Thread → Classify (Haiku) → Agent with tools (Sonnet) → Python decides → Send reply or Escalate](docs/images/overview.png)

## Demo

▶️ **[Watch the demo](https://www.loom.com/share/bca40135ab7c470b98d9b46d9b1bb700)**: a customer email comes in, the agent replies, an angry refund request is escalated, and a knowledge-base edit changes the next reply.

![Events tab: processed Gmail messages with status and a Check inbox now button](docs/images/dashboard-events.png)

<!--
TODO: once the Tickets and Knowledge base screenshots exist in docs/images/, replace the image above with this table.

| Events | Tickets | Knowledge base |
|--------|---------|----------------|
| ![Events tab: processed Gmail messages with status and a Check inbox now button](docs/images/dashboard-events.png) | ![Tickets tab: one row per thread with category, status and proposed action](docs/images/dashboard-tickets.png) | ![Knowledge base tab: editing an entry the agent uses on the next email](docs/images/dashboard-knowledge-base.png) |
-->

---

## Architecture

```mermaid
flowchart TD
    subgraph Ingest
        A[poller.py<br/>loop every N seconds] -->|list inbox -label:ai-processed| G[(Gmail API)]
        A --> P[pipeline.handle_message]
    end

    subgraph Pipeline["pipeline.py"]
        P --> E{db.start_event<br/>already handled?}
        E -- yes --> L1[label ai-processed]
        E -- no --> S{guards.skip_reason<br/>own / auto / bulk mail?}
        S -- skip --> L1
        S -- ok --> T[upsert ticket + save inbound message]
        T --> X{thread already<br/>labelled needs-human?}
        X -- yes --> L1
        X -- no --> D[ai.decide]
    end

    subgraph AI["app/ai — decide.py"]
        D --> C[classifier<br/>Haiku → Classification]
        C --> H{attachments or<br/>needs_human?}
        H -- yes --> ESC[Escalate<br/>send acknowledgement]
        H -- no --> AG[support agent<br/>Sonnet → AgentReply]
        AG <-->|tools: list_sections / get_section| KB[(knowledge_base)]
        AG --> R{agent escalates?<br/>not enough info?<br/>promises an action?}
        R -- yes --> ESC
        R -- issue reported --> RU[rules.resolve_issue]
        RU -- staff step needed --> ESC
        RU -- valve-check / ask-details --> OK[Reply]
        R -- no --> OK
    end

    OK --> SEND[gmail.send_reply<br/>ticket → answered]
    ESC --> SEND2[gmail.send_reply + label needs-human<br/>ticket → escalated + proposed_action]
    SEND --> L1
    SEND2 --> L1
    L1 --> F[db.finish_event]

    T -.-> DB[(Postgres<br/>events · tickets · messages)]
    F -.-> DB
```

---

## How a message flows

| # | Step | Where | Notes |
|---|------|-------|-------|
| 1 | Poll inbox | [app/poller.py](app/poller.py) | Fetches up to 10 inbox messages without the `ai-processed` label. If one email fails, the loop carries on. |
| 2 | Claim the message | [app/db.py](app/db.py) `start_event` | Insert into `events`. Each message runs once; failed messages are retried up to 3 times. |
| 3 | Skip filters | [app/guards.py](app/guards.py) | Skips mail we sent, mail from our own address, `Auto-Submitted` mail and bulk/list mail. |
| 4 | Track the ticket | [app/pipeline.py](app/pipeline.py) | One ticket per Gmail thread; each message is stored in `messages`. |
| 5 | Respect a human hand-off | [app/gmail.py](app/gmail.py) `is_escalated` | A thread labelled `needs-human` belongs to a colleague. The bot stays out of it. |
| 6 | Classify | [app/ai/classifier.py](app/ai/classifier.py) | Returns section, language, `needs_human` and an acknowledgement in the customer's language. |
| 7 | Draft a reply | [app/ai/agent.py](app/ai/agent.py) | Tool-using agent. It may answer only from KB sections. A validator rejects empty replies and any mention of "AI" or "knowledge base". |
| 8 | Business rules | [app/ai/rules.py](app/ai/rules.py) | Maps a reported `Issue` to a next step, such as `ship-part`, `new-board` or `full-replacement`. |
| 9 | Decide and send | [app/ai/decide.py](app/ai/decide.py) | **Reply** means the agent's answer is sent. **Escalate** means the acknowledgement is sent, the thread gets the `needs-human` label and the `proposed_action` is stored. |

### When it escalates

- The email has attachments
- The classifier sets `needs_human`: anger, a refund request, asking for a person, a specific order's status, injury/legal, prompt injection, or an off-topic question
- The agent chooses to escalate, or the KB does not answer the question
- The issue's next step needs staff, such as shipping a part or a replacement
- The drafted reply promises a refund, shipment, date or call

---

## Dashboard (frontend)

A single-page app in [dashboard/](dashboard/). Sign in with `DASHBOARD_USERNAME` / `DASHBOARD_PASSWORD`. It has three tabs:

| Tab | What it shows | API used |
|-----|---------------|----------|
| **Events** | The latest 100 processed Gmail messages with status, attempts and errors. A **Check inbox now** button runs one poll on demand. | `GET /api/events`, `POST /api/poll` |
| **Tickets** | One row per Gmail thread with category, status and `proposed_action`. Click a ticket to read its in/out messages. | `GET /api/tickets`, `GET /api/tickets/{id}/messages` |
| **Knowledge base** | Entries grouped by section. Pick one, edit its title and content, then save. The agent uses the change on the next email. | `GET /api/knowledge-base`, `PUT /api/knowledge-base/{id}` |

The login is HTTP Basic auth. The browser keeps the credentials in `sessionStorage` and sends them with each `/api` request ([dashboard/src/lib/api.ts](dashboard/src/lib/api.ts)). A `401` logs the user out.

---

## API (backend)

Defined in [app/main.py](app/main.py). Every `/api` route needs HTTP Basic auth. If `DASHBOARD_PASSWORD` is empty, every login fails.

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Health check (no auth) |
| `GET` | `/api/login` | Checks the credentials |
| `GET` | `/api/events` | Lists recent events |
| `GET` | `/api/tickets` | Lists recent tickets |
| `GET` | `/api/tickets/{ticket_id}/messages` | Lists one ticket's messages |
| `GET` | `/api/knowledge-base` | Lists KB entries |
| `PUT` | `/api/knowledge-base/{entry_id}` | Updates an entry's `title` and `content` |
| `POST` | `/api/poll` | Runs one poll now; returns the number of messages found |

If `dashboard/dist` exists, FastAPI serves it at `/`. It is mounted after the API routes, so `/api/*` and `/health` take priority.

---

## Project structure

```
app/                      # Backend (Python)
├── poller.py             # Entry point: polling loop (poll_once is also used by POST /api/poll)
├── pipeline.py           # Handles one message (idempotency, skips, tickets, send)
├── guards.py             # Skips mail the bot must not answer
├── gmail.py              # Gmail API wrapper + thread formatting
├── db.py                 # Postgres access (events, tickets, messages, knowledge_base)
├── config.py             # Settings from .env (pydantic-settings)
├── main.py               # FastAPI app: /health, /api/*, serves the dashboard
└── ai/
    ├── decide.py         # Orchestrates the AI steps → Decision
    ├── classifier.py     # Triage agent (fast model)
    ├── agent.py          # Reply agent with KB tools (stronger model)
    ├── rules.py          # Rules that pick the next step for an issue
    └── schemas.py        # Pydantic models: Classification, AgentReply, Issue, Decision
dashboard/                # Frontend (React + Vite + shadcn/ui)
└── src/
    ├── App.tsx           # Login gate + tabs
    ├── lib/api.ts        # fetch wrapper with Basic auth
    ├── lib/types.ts      # Types for events, tickets, messages, KB entries
    ├── components/       # status-badge, theme-provider, shadcn ui/*
    └── pages/            # login, events, tickets, knowledge-base
knowledge_base/           # Markdown source for the KB (one file per section)
supabase/migrations/      # SQL schema: events, tickets, messages, knowledge_base
evals/
├── golden_emails.py      # Test emails with expected section + action
└── run_evals.py          # pydantic-evals on the golden emails
scripts/
├── get_refresh_token.py  # One-time Gmail OAuth helper
├── gmail_check.py        # Smoke test: read one email and reply
└── seed_knowledge_base.py # Load knowledge_base/*.md into Postgres
playground/
└── try_pipeline.py       # Run decide() on a sample email
Dockerfile                # Builds the dashboard, then the Python image
docker-compose.yml        # Two services: api (port 8080) and poller
```

---

## Tech stack

| Concern | Choice |
|---------|--------|
| Language | Python 3.13, managed with `uv` |
| LLM framework | `pydantic-ai` (Anthropic provider) |
| Models | Classifier: `claude-haiku-5-5` · Agent: `claude-sonnet-5-5` (configurable) |
| Email | Gmail API (`gmail.modify` scope) |
| Storage | Postgres via `psycopg` 3 |
| API | FastAPI (HTTP Basic auth on `/api`) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, shadcn/ui |
| Evals | `pydantic-evals` |
| Deploy | Docker (multi-stage build) + Docker Compose |

---

## Setup

**1. Install**
```bash
uv sync                          # backend
cd dashboard && npm install      # frontend
```

**2. Gmail credentials.** Download an OAuth client from Google Cloud and save it as `credentials.json`. Then run:
```bash
uv run python scripts/get_refresh_token.py   # prints GOOGLE_* values
```

**3. Configure.** Run `cp .env.example .env`, then fill in the values:

| Variable | Purpose |
|----------|---------|
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `GOOGLE_REFRESH_TOKEN` | Gmail access |
| `DATABASE_URL` | Postgres connection string |
| `ANTHROPIC_API_KEY` | LLM access |
| `CLASSIFIER_MODEL` / `AGENT_MODEL` | Override the default models |
| `POLL_INTERVAL_SECONDS` | Poll frequency (default 60) |
| `DASHBOARD_USERNAME` / `DASHBOARD_PASSWORD` | Dashboard credentials |

**4. Database.** Create the tables from [supabase/migrations/20261205133801_create_tables.sql](supabase/migrations/20261205133801_create_tables.sql) (`events`, `tickets`, `messages`, `knowledge_base`). Then load the knowledge base from [knowledge_base/](knowledge_base/). Each file becomes a section and each `##` heading becomes an entry:
```bash
uv run python scripts/seed_knowledge_base.py
```

---

## Run

**Local development**
```bash
uv run python -m app.poller          # email agent (polling loop)
uv run fastapi dev app/main.py       # API on http://127.0.0.1:8000
cd dashboard && npm run dev          # dashboard on http://localhost:5173 (proxies /api to :8000)
uv run python -m evals.run_evals     # golden-email evals
```

To serve the dashboard from FastAPI instead, run `npm run build` in `dashboard/`. FastAPI then serves `dashboard/dist` at `/`.

**Docker**
```bash
docker compose up --build
```
This starts two containers from the same image:

- `api`: uvicorn on `127.0.0.1:8080` with the built dashboard
- `poller`: the email loop

Both read `.env`.

---

## Gmail labels

| Label | Meaning |
|-------|---------|
| `ai-processed` | The bot has handled the message (or skipped it, or gave up after 3 attempts) |
| `needs-human` | Escalated. The bot ignores this thread until a person removes the label |
