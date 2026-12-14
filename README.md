# Daily Curiosity Agent

Daily Curiosity Agent is a small editorial AI workflow that turns a daily stream of public topics into a polished email with three mini-lessons and a short news briefing. The goal is not to sound like a generic AI summary; the goal is to feel like a thoughtful digital publication.

## What the project does

The app is built around a simple daily loop:

- generate or refill a topic pool
- pick a few topics for the day
- research each topic
- produce a structured curiosity story with a hook, sections, takeaway, and sources
- prepare a short current-events summary
- render a Gmail-friendly HTML email
- send the email once per day with idempotent safeguards

It includes:

- configuration and environment validation
- MongoDB Atlas-backed state storage (topic pool, sent history, daily run state, locks, provider health)
- provider-independent LLM routing
- structured topic selection and deduplication
- research + story generation
- HTML email rendering with a publication-style design
- Gmail integration
- demo mode for local visual checks

## Quick start

### 1) Create the environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### 2) Configure your environment

Create a `.env` file in the project root with values like:

```dotenv
MONGO_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
MONGO_DATABASE=daily_curiosity
APP_ENV=development
LOG_LEVEL=INFO
TIMEZONE=Asia/Kolkata
OPENROUTER_API_KEY=your-openrouter-key
OPENROUTER_MODEL=openrouter/free
MISTRAL_API_KEY=your-mistral-key
TAVILY_API_KEY=your-tavily-key
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=your-16-char-app-password
GMAIL_RECIPIENT=you@example.com
```

Notes:

- The app currently expects MongoDB Atlas as the main persistent store.
- `MONGO_URI` must be a `mongodb://` or `mongodb+srv://` connection string.
- Keep all secrets in `.env` and do not commit them.

### GitHub Actions secrets for daily email

The repository includes a scheduled GitHub Actions workflow that runs daily at 10:00 Asia/Kolkata and can also be started manually from the Actions tab. To enable actual delivery, open the GitHub repository's **Settings → Secrets and variables → Actions** and add these repository secrets:

- `MONGO_URI`
- `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`
- `GEMINI_API_KEY`
- `OPENROUTER_API_KEY` and/or `MISTRAL_API_KEY` as fallbacks
- `TAVILY_API_KEY`
- `GMAIL_USER`
- `GMAIL_APP_PASSWORD`
- `GMAIL_RECIPIENT`

`GMAIL_APP_PASSWORD` is a Google App Password (requires 2-Step Verification), not your normal password. `GMAIL_RECIPIENT` is optional and defaults to `GMAIL_USER`.

The workflow tests Cloudflare Workers AI first using `@cf/meta/llama-3.1-8b-instruct`, then runs the newsletter with Cloudflare first in the LLM fallback order. The standalone API smoke test is non-blocking so OpenRouter and Mistral can still serve the newsletter if Cloudflare is unavailable.

The default model is OpenRouter's `openrouter/free` router. Free models have shared rate limits and availability can vary; add OpenRouter credits or choose a paid model in `OPENROUTER_MODEL` if the free route is unavailable.

### 3) Validate the app

```powershell
python -m app.main --check
```

This checks configuration and MongoDB connectivity without running the full workflow.

### 4) Run the test suite

```powershell
python -m pytest
```

### 5) Render a demo email locally

```powershell
python -m app.main --demo --demo-output .\demo-output.html
```

This writes a sample HTML email to disk so you can inspect the layout without calling external APIs.

### 6) Run the real daily workflow

```powershell
python -m app.main
```

This runs the full pipeline: topics, research, story generation, email rendering, and Gmail delivery when credentials are configured.

## Project structure

```text
app/
  bootstrap.py         assembles the runtime services and Mongo-backed repository
  config.py            environment-backed settings and validation
  logging_config.py    structured logging
  memory/
    mongo.py           MongoDB Atlas state store (values, hashes, lists, sets, locks, expiry)
    health.py          provider health and cooldown tracking
  llm/                 provider abstraction and router
  topics/              topic selection, deduplication, and pool logic
  research/            web research and structured briefs
  story/               editorial story generation and structured models
  news/                last-24-hours briefing
  email/               HTML rendering and SMTP sender
  orchestration/       daily workflow and delivery orchestration
  main.py              CLI entry point
```

## How the daily flow works

1. Configuration is loaded from `.env`.
2. MongoDB Atlas is connected and used as the persistence layer.
3. The topic pool is checked and refilled when needed.
4. A few topics are reserved for the day.
5. Each topic is researched from search results and context.
6. A structured curiosity story is generated with a hook, sections, takeaway, and sources.
7. A short news summary is assembled from recent developments.
8. The final HTML email is rendered with editorial styling.
9. Gmail sends the message once when configured.
10. The run state is stored so retries remain safe and idempotent.

## Storage

MongoDB Atlas is the only persistence layer. All state lives in one collection, `application_state`, one document per key. The app needs `MONGO_URI` and optionally `MONGO_DATABASE`.

## Required providers

The app can work with:

- OpenRouter for primary LLM generation
- Mistral for model fallback or alternate routing
- Tavily for search/research
- Gmail SMTP (App Password) for sending the final email

Demo mode can run without external providers.

## Editorial design goals

The output is meant to feel like a digital editorial publication rather than a raw AI digest. The current design emphasizes:

- warm parchment backgrounds
- teal or journal-style structure accents
- clear headline hierarchy
- readable narrative sections
- source lists separated from the main body
- a short rabbit-hole question that invites curiosity


## Security

- Keep `.env` local.
- Never commit API keys or the Gmail App Password.
- Avoid logging secret values.
- Use a secure secret store in production deployments.

## Useful commands

```powershell
python -m pytest
python -m app.main --check
python -m app.main --demo --demo-output .\demo-output.html
```
