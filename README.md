# AI Customer Support

An AI email agent for **Preetom's Shop**, a home and outdoor store that sells on Amazon. It polls a Gmail inbox, sorts each customer email into a section, writes a reply from a Postgres knowledge base, and hands risky cases to a person.

> **Design rule:** *the models propose, Python decides.* LLMs classify and draft replies. Deterministic code makes the final reply-or-escalate call.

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

## Project structure

```
app/
├── poller.py         # Entry point: polling loop
├── pipeline.py       # Handles one message (idempotency, skips, tickets, send)
├── guards.py         # Skips mail the bot must not answer
├── gmail.py          # Gmail API wrapper + thread formatting
├── db.py             # Postgres access (events, tickets, messages, knowledge_base)
├── config.py         # Settings from .env (pydantic-settings)
├── main.py           # FastAPI app (/health)
└── ai/
    ├── decide.py     # Orchestrates the AI steps → Decision
    ├── classifier.py # Triage agent (fast model)
    ├── agent.py      # Reply agent with KB tools (stronger model)
    ├── rules.py      # Rules that pick the next step for an issue
    └── schemas.py    # Pydantic models: Classification, AgentReply, Issue, Decision
evals/
└── run_evals.py      # pydantic-evals on golden emails (section + action match)
scripts/
└── get_refresh_token.py  # One-time Gmail OAuth helper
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
| API | FastAPI |
| Evals | `pydantic-evals` |

---

## Setup

**1. Install**
```bash
uv sync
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

**4. Database.** You need these tables: `events`, `tickets`, `messages` and `knowledge_base` (`section`, `title`, `content`). Load the knowledge base with sections that match the classifier's sections, plus `brand-and-tone` and `escalation-rules`.

---

## Run

```bash
uv run python -m app.poller          # start the email agent
uv run fastapi dev app/main.py       # API (health check)
uv run python -m evals.run_evals     # run the golden-email evals
```

---

## Gmail labels

| Label | Meaning |
|-------|---------|
| `ai-processed` | The bot has handled the message (or skipped it, or gave up after 3 attempts) |
| `needs-human` | Escalated. The bot ignores this thread until a person removes the label |
