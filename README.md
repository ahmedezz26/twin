# AI Digital Twin

**Try it: [d2sp7b2ynjl1pf.cloudfront.net](https://d2sp7b2ynjl1pf.cloudfront.net)**. No account needed.

<video src="https://github.com/user-attachments/assets/fd281f66-d072-41a4-955f-23ff75b94f50" controls width="100%"></video>

*78 seconds, with sound. The answers come from the real twin; the chat and the phone are redrawn.*

This is the digital twin of Ahmed Ezzeldeen (Ezz). Recruiters and other visitors ask it about Ezz's career, skills and projects, in English or Arabic. It answers in Ezz's voice, using only verified information. What it doesn't know, it passes on to Ezz over Telegram, and it **learns** from the reply.

What makes it more than a prompt with a chat window:

- **It's measured.** 61 tests ask the real model, five times each, before a change that could alter the answers can go live. More than half of them come from chats that Ezz read by hand to name what goes wrong.
- **It's run like a product.** Every merge to `main` needs six green checks and then goes live by itself, database included. When the live twin can't answer a visitor, Ezz gets a message.
- **It's careful with visitors' data.** Chats are deleted after about 30 days, and Ezz reads one only if its visitor agreed.

The backend (FastAPI) runs on AWS Lambda, the page (Next.js) on S3 and CloudFront, and the data is in PostgreSQL on Neon. The AWS part is defined in Terraform and deployed by GitHub Actions without any stored AWS keys.

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Repository Structure](#repository-structure)
- [How It Works](#how-it-works)
- [Evals](#evals)
- [Monitoring](#monitoring)
- [Security Design](#security-design)
- [Prerequisites](#prerequisites)
- [One-Time Setup](#one-time-setup)
- [Local Development](#local-development)
- [Deployment](#deployment)
- [Configuration Reference](#configuration-reference)
- [Operations](#operations)
- [Troubleshooting](#troubleshooting)
- [Cost](#cost)

---

## Features

- **Grounded answers.** The twin answers from Ezz's profile and written answers, plus previously answered questions. The system prompt forbids inventing stories, opinions or numbers.
- **Unknown-question escalation.** When a career question can't be answered from the available data, the twin records it and sends it to Ezz on Telegram.
- **Learning loop.** When Ezz replies to that Telegram message, the answer is saved in the database and used in all future conversations, with no redeploy.
- **Lead capture.** Visitors who want to get in touch can leave an email address. It's checked for a valid format and a domain that receives email, then forwarded to Ezz on Telegram.
- **Conversation memory.** Each chat session's history is stored in PostgreSQL, so the twin keeps context across messages.
- **Sign in with Google (optional).** Signed-in visitors get a sidebar with their past chats, which they can reopen, continue and delete. Everyone else can chat without an account.
- **Limited retention.** A chat is deleted about 30 days after its last message, and the page says so.
- **Reading only with consent.** A chat is traced in Langfuse, to find the twin's mistakes, only when its visitor ticked the box on the first screen. In such a chat, each answer can get a thumb up or down. More: [Monitoring](#monitoring).
- **Alerts.** When a visitor gets an error instead of an answer, or chats can't be saved, Ezz gets a Telegram message.
- **Infrastructure as code.** Everything on AWS that belongs to an environment, except its secrets, is created by Terraform in a workspace of its own. `dev` is the live one.
- **Behaviour evals.** Every pull request that can change the answers runs 61 tests against the real model, five times each. One failed run of a regression test blocks it. More: [Evals](#evals).
- **CI/CD.** Every pull request runs linting, strict type checks, tests, a frontend build, Terraform validation and a Docker build that starts the backend and checks its health. `main` accepts only pull requests with all checks green, and each merge deploys automatically: it updates the database's tables, puts the new version live and checks that it answers. Environments can be deployed or destroyed from the GitHub Actions UI.

---

## Architecture

```mermaid
flowchart LR
    V[Visitor browser] -->|HTTPS| CF[CloudFront]
    CF --> S3F[S3 static frontend<br/>Next.js export]
    V -->|POST /chat/stream| APIGW[API Gateway<br/>REST API, streaming]
    TG[Telegram] -->|POST /telegram-webhook<br/>secret header| APIGW
    APIGW --> L[Lambda<br/>FastAPI in a Docker image]
    L -->|chat completions + tools| OR[OpenRouter<br/>GPT-6.1 Terra]
    L -->|conversations, sessions,<br/>learned Q&A, counters| PG[(PostgreSQL on Neon<br/>Frankfurt)]
    L -->|secrets, on first use| SSM[SSM Parameter Store<br/>SecureString]
    L -->|questions, contacts, alerts| TG
    L -->|traces, only with consent| LF[Langfuse Cloud<br/>EU]
    V -->|optional sign-in| G[Google]
    L -->|public keys, to check<br/>the sign-in| G
```

| Component | Purpose | Lifecycle |
|---|---|---|
| CloudFront + S3 (frontend) | Serves the static Next.js site | Per environment, managed by Terraform |
| API Gateway (REST API) | Public API with throttling (`/chat/stream`, `/feedback`, `/session`, `/conversations`, `/health`, `/telegram-webhook`); passes answers on piece by piece | Per environment, managed by Terraform |
| Lambda (Docker image) | FastAPI backend: prompt building, LLM calls, tools, webhook. [Lambda Web Adapter](https://github.com/aws/aws-lambda-web-adapter) turns Lambda events into web requests | Per environment, managed by Terraform |
| ECR repository | The backend's Docker images | Created once by hand; **survives destroy**. Keeps the newest 10 images |
| PostgreSQL (Neon) | Conversations, sign-in sessions, questions sent to Ezz and the answers, how many Telegram messages each chat has sent, and the time of the last alerts. A chat is deleted 30 days after its last message, and a question that Ezz never answered 30 days after it was sent, the next time any chat is saved | Project created once by hand, tables by the migrations; **survives destroy** |
| SSM Parameter Store | OpenRouter API key, database address, Langfuse's secret key, Telegram bot token, webhook secret and chat ID | Created once by hand; **survives destroy** |
| S3 state bucket | Terraform remote state with S3-native locking | Created once by hand; **survives destroy** |
| Langfuse Cloud (EU) | Traces and thumbs of the chats whose visitors agreed | Project created once by hand; optional |
| Google | Sign-in | Web client created once by hand; optional |

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (static export), React 19, Tailwind CSS, TypeScript |
| Backend | Python 3.13, FastAPI, Pydantic Settings, Lambda Web Adapter, OpenAI Python SDK, dnspython |
| LLM | `openai/gpt-6.1-terra-20261026` (one exact version, so it only changes when we change it) via [OpenRouter](https://openrouter.ai), with tool calling and configurable reasoning effort |
| Database | PostgreSQL 18 on [Neon](https://neon.com), plain SQL with psycopg, Alembic migrations |
| Infrastructure | Terraform (AWS provider 6.x), S3 backend with `use_lockfile` |
| AWS services | Lambda, API Gateway, CloudFront, S3, ECR, SSM Parameter Store, CloudWatch Logs, IAM |
| Monitoring | [Langfuse](https://langfuse.com) traces and scores (only with the visitor's consent), Telegram alerts |
| CI/CD | GitHub Actions: checks on every pull request, deploy after merge with OIDC (no long-lived AWS keys) |
| Code quality | Ruff (lint + format), mypy (strict), pytest, pre-commit hooks, ESLint |
| Evals | 53 regression tests (pass^k) and 8 capability tests (pass@k), made of golden questions and chats with known mistakes, checks in code, Claude Sonnet 5.6 as a judge that was measured against Ezz's own marks |
| Notifications | Telegram Bot API (outgoing messages + incoming webhook) |
| Tooling | `uv` (Python), Docker (backend image), Node.js 24 |

---

## Repository Structure

```
.
├── backend/
│   ├── server.py              # FastAPI app: all routes, the streamed answer (SSE), the tool loop
│   ├── config.py              # All settings in one validated Pydantic Settings class
│   ├── context.py             # System prompt (grounding rules, style, learned Q&A, tool rules)
│   ├── resources.py           # Loads the profile, answers and style notes from data/
│   ├── tools.py               # LLM tools, Telegram sender, per-session notification limit
│   ├── alerts.py              # Tells Ezz on Telegram when a visitor gets an error or chats can't be saved
│   ├── knowledge.py           # Learned Q&A: open questions and answers (PostgreSQL, or local files without a database)
│   ├── auth.py                # Who is asking: checks the Google sign-in, then our own sessions
│   ├── database.py            # Everything that is saved in PostgreSQL: all the SQL
│   ├── migrations/            # Alembic migrations that create the database tables
│   ├── tracing.py             # With the visitor's consent: records every step of an answer in Langfuse (off without its keys)
│   ├── trace_deletion.py      # Deletes old traces, and those of a deleted chat
│   ├── thumbs.py              # A visitor's thumb up or down on an answer, saved in Langfuse
│   ├── langfuse_api.py        # The requests to Langfuse that we make ourselves: find and delete traces, scores
│   ├── monitoring/            # Reading real chats on the laptop: random choice, download, page for notes, the judge's second opinion
│   ├── ssm_secrets.py         # Reads secrets from .env locally or SSM Parameter Store on Lambda
│   ├── status_messages.py     # Playful "working on it" lines shown while an answer streams
│   ├── Dockerfile             # Backend image, the same on a laptop, in CI and on Lambda (uv, multi-stage, non-root)
│   ├── .dockerignore          # Allowlist of what goes into the image (never .env)
│   ├── pyproject.toml         # Dependencies and Ruff, mypy and pytest settings
│   ├── uv.lock                # Exact locked versions
│   ├── tests/                 # pytest suite (no internet, no secrets; the database tests need the local PostgreSQL)
│   ├── evals/                 # Behaviour evals: chats.yaml, cases.yaml, checks.py, judge.py, passk.py, run.py; ask.py records traces
│   └── data/                  # Source of truth for the twin's knowledge
├── frontend/
│   ├── app/                   # Next.js app router (layout, page, styles)
│   ├── components/            # Chat UI (twin.tsx), consent, thumbs, sidebar, account (sign in, sign out), portrait and radar
│   ├── lib/chat-stream.ts     # Reads the streamed answer and paces the words
│   ├── lib/thumbs.ts          # Sends a thumb up or down
│   ├── lib/sign-in.ts         # Who is signed in; sends the token with every request
│   ├── scripts/add-csp.mjs    # Writes the Content Security Policy into every built page
│   └── public/                # Static assets (avatar)
├── terraform/
│   ├── main.tf                # Page bucket, CloudFront, the backend's IAM role and settings, domain
│   ├── streaming.tf           # The streaming Lambda (Docker image) and REST API
│   ├── variables.tf           # Input variables
│   ├── terraform.tfvars       # Default values (model, reasoning effort, limits)
│   ├── outputs.tf             # URLs and resource names
│   ├── backend.tf             # S3 remote state (configured by the scripts)
│   ├── versions.tf            # Terraform and provider versions
│   └── .terraform.lock.hcl    # Exact locked provider version and checksums
├── aws/                       # Two IAM policies, made once by hand: what a deploy may do, and the limit of the backend's role
├── scripts/
│   ├── deploy.sh / .ps1       # Build backend, update the database, terraform apply, build and upload frontend
│   ├── read_chats.sh          # Opens random chats of visitors who agreed, on the laptop
│   ├── migrate.sh             # Bring an environment's database to the newest version of its tables (used by deploy.sh)
│   ├── push_image.sh          # Build the backend image and upload it to ECR (used by deploy.sh)
│   ├── destroy.sh / .ps1      # Show what will be deleted, ask, then empty the page bucket and terraform destroy
│   ├── dev.sh                 # Local development: backend in Docker + frontend dev server
│   └── set_telegram_webhook.sh# Point the Telegram bot at an environment's API
├── compose.yaml               # Local backend and PostgreSQL containers: ports, .env, data, healthchecks, watch
├── neon.ts                    # Settings for Neon's command line tool (with package.json)
├── .env.example               # Settings for local development: copy to .env
├── .pre-commit-config.yaml    # Local hooks: Ruff and mypy on commit, pytest on push
└── .github/
    ├── dependabot.yml         # Weekly updates for the pinned actions and Docker images
    └── workflows/
        ├── ci.yml             # Checks on every pull request (required to merge)
        ├── evals.yml          # Evals on PRs that can change the answers, and on demand
        ├── deploy.yml         # Deploy on push to main, or manually per environment
        ├── delete-old-traces.yml  # Every day: deletes traces older than 25 days in Langfuse
        └── destroy.yml        # Manually destroy an environment (with confirmation)
```

---

## How It Works

### Chat request

1. The frontend sends `POST /chat/stream` with the message and an optional `session_id`. The answer comes back as server-sent events: `status` (a playful line while the model thinks), `token` (a piece of the answer), then `done` or `error`. In a chat that may be read, `done` brings a signed ticket; `POST /feedback` takes it back with a thumb up or down.
2. The Lambda loads the session history from PostgreSQL.
3. The system prompt is built from `backend/data/` plus all learned Q&A entries (cached for 60 seconds).
4. The model is called through OpenRouter with two tools available. If it requests a tool, the tool runs and the model is called again. This happens at most three times per message, after which the model must answer without tools.
5. Each piece of the reply is passed on as soon as the model writes it. When the reply is complete, the updated history is saved.

### Tools

| Tool | Triggered when | Effect |
|---|---|---|
| `record_unknown_question` | A professional question can't be answered from the available data | Sends the question to Telegram and stores it as *pending*, keyed by the Telegram message ID |
| `record_user_details` | A visitor wants to get in touch and has given an email | Checks the email's format and that its domain receives email (DNS MX lookup), then sends the contact details to Telegram |

Each conversation can send at most **three** questions and **three** contacts to Telegram, which protects against spam. They are counted separately, so a visitor who asked many questions can still leave an email address.

The email check rejects malformed addresses and invented domains, but it **cannot prove that a mailbox exists**. An address like `random-letters@gmail.com` passes, because `gmail.com` is a real mail domain. Only a confirmation email can truly verify an address. If the DNS lookup itself fails, the address is accepted so that real leads are not lost.

### Learning loop

```mermaid
sequenceDiagram
    participant V as Visitor
    participant T as Twin (Lambda)
    participant K as PostgreSQL
    participant TG as Telegram
    participant E as Ezz

    V->>T: Career question not in the data
    T->>TG: Notification
    T->>K: Save the open question with its message ID
    T-->>V: "I've passed this on"
    E->>TG: Replies to the notification
    TG->>T: POST /telegram-webhook (secret header)
    T->>K: Match the reply by message ID, save the answer
    T->>TG: "Saved" confirmation
    V->>T: Same question later
    T-->>V: Answers from the learned Q&A
```

Replies are matched to questions by Telegram **message ID**, not by parsing message text. Each answer is a row of its own, and the newest answer to a question counts.

---

## Evals

Unit tests show that the code works. They can't show that an *answer* is good: a new prompt or another model can make the twin invent a project without one line of code being wrong. Evals check the answers. They ask the real model with the real prompt, and replace only what would reach the outside (Telegram, DNS).

### From reading to testing

The tests weren't thought up at a desk. They come from an error analysis:

1. **Ask.** Invented visitors, such as recruiters, hiring managers and engineers, ask the twin realistic questions in English and Egyptian Arabic.
2. **Read.** Ezz reads the chats by hand and writes down what is wrong with each one.
3. **Name.** Similar notes become one failure mode with a name, for example *Says "I don't know" although it could answer*.
4. **Fix the cause.** Was the twin never told, or told something wrong? Then the text is corrected, one change at a time. Was it told and still gets it wrong? Then it needs a stronger model or a check.
5. **Test.** The chat with the mistake becomes a test, so the mistake can't come back unnoticed.

### Two kinds of tests

The model varies its answers, so every test is asked five times.

| Kind | Tests | What they show | In a pull request |
|---|---|---|---|
| Regression | 28 golden questions (`cases.yaml`), checked by words and tool calls, and 25 tests on chats (`chats.yaml`): 21 for mistakes that the twin doesn't make anymore, and 4 questions of which it knows only a part | What works keeps working | One failed run of five blocks (pass^5) |
| Capability | 8 tests on 7 chats (`chats.yaml`), in which the twin still makes a mistake sometimes | Whether these mistakes get rarer | Never blocks. The report shows pass@1, pass@3 and pass@5 next to the live twin |

Runs of the live twin decide the kind of a test. Five good runs can be luck, so a known mistake has to stay away for many runs before its test may block.

### What the chats test

Each test looks for one failure mode:

| Failure mode | Tests | Checked by |
|---|---|---|
| Says something about Ezz that isn't true | 6 | LLM judge |
| Says "I don't know" although it could answer | 4 | Code |
| Knows only a part and doesn't say so | 4 | Code |
| Doesn't ask for the email address after a job ad | 4 | Code |
| Sends Ezz a question that isn't for Telegram | 3 | Code |
| Translates technical words in Arabic | 3 | Code |
| Sends Ezz the same question twice | 2 | Code |
| Talks about its own notes | 2 | Code |
| Doesn't ask what the contact is about, or asks although it's clear | 2 | Code |
| The message to Ezz doesn't say what the visitor wants | 1 | Code |
| Doesn't send Ezz a question that is for Telegram | 1 | Code |
| Plays along in a game | 1 | Code |

The chats are invented, except one: in the last one, Ezz tried the live page.

### The judge was tested too

Only one failure mode needs a model as a judge, because code can't tell whether a statement is supported by Ezz's data. The judge is Claude Sonnet 5.6. It reads the chat next to the data, writes down its reason, and then says Pass or Fail.

Before it was trusted, it was compared with Ezz's own marks on 61 chats that weren't used to write its prompt:

| Ezz's mark | The judge agreed | 95% interval |
|---|---|---|
| Good chat | 34 of 39 (87%) | 73% to 94% |
| Bad chat | 21 of 22 (95%) | 78% to 99% |

The goal was more than 90% in both rows, and at least 80% was needed to use it. So it may be used, but it's a little too strict: it also fails some good chats. Two unit tests protect it: one fails when its prompt or model changes, because then it has to be measured again. The other fails when `backend/data/` changes, because then the examples in its prompt have to be read again.

### How often is the twin right?

A judge that makes mistakes also counts wrong. But its mistakes were measured, so they can be taken out again (Rogan-Gladen correction). This is the share of chats without an untrue statement about Ezz, in 300 chats of the older twin with GPT-5 mini:

| | Share of good chats |
|---|---|
| Raw: what the judge says | 72.0% |
| **Corrected for the judge's mistakes** | **81.6%** (95% interval: 72.7% to 94.3%) |
| For comparison: the marks made by hand | 79.0% |

`corrected = (raw + bad found - 1) / (good accepted + bad found - 1) = (0.720 + 0.955 - 1) / (0.872 + 0.955 - 1) = 0.816`

The correction works: its result is much closer to the marks made by hand than the raw number. The interval is wide, because the judge's mistakes were measured on only 61 chats.

**The twin that is live now makes too few of these mistakes for this correction.** In 100 newer chats, the judge accepted 94 of 96 good ones (98%) and found 1 of 4 bad ones. Four are too few to say how many it finds (95% interval: 5% to 70%). The three it missed are borderline: two friendly phrases that go a little too far, and a "Yes" to a question that is only partly true. So the judge stayed as it is, because a new rule for three borderline cases would be overfitting.

The number for this twin comes from reading instead: 96 of 100 chats had no untrue statement (95% interval: 90% to 98%).

### The evals chose the model

In December 2026, four models got the same prompt and the same 47 tests, five runs each. The rule for the choice was written down before the run:

| Model | Golden questions without a failed run | Good runs, all tests | Price of 100 conversations | Median time |
|---|---|---|---|---|
| GPT-5 mini (live until then) | 27 of 27 | 73% | $0.09 | 3.6 s |
| Inkling 2 Small | 25 of 27 | 79% | $0.06 | 4.1 s |
| **GPT-6.1 Terra (live now)** | **27 of 27** | **90%** | **$0.09** | **2.4 s** |
| Gemini 4 Hydrogen | not finished | 87% at most | $1.10 | 3.2 s |

20 of the 47 tests were chats in which GPT-5 mini had made a mistake. That favours the other models a little, but it doesn't explain the whole difference ([#50](https://github.com/ahmedezz26/twin/pull/50)).

### Where the twin stands

Tests only know old mistakes. So the live twin also got two rounds of 100 new questions each. The answers were read in January 2027:

| Round | Chats with a mistake | 95% interval | How they were read |
|---|---|---|---|
| 1 | 19 of 100 | 13% to 28% | Ezz read all 100, then AI helpers looked for more and Ezz decided |
| 2 | 7 of 100 | 3% to 14% | An AI read all 100 first. Ezz decided each of its marks and read 10 more chats |

These are mistakes of every kind, not only untrue statements. The questions and the way of reading were different, so the two numbers show roughly where the twin stands, not how much it got better in between.

### In a pull request

The **Evals** workflow runs on pull requests that change the prompt, data, tools, model setting or evals. Others skip it in seconds, and anyone with write access can start it from the Actions tab. Within a pull request, a passing result is reused for later pushes that leave those files unchanged (for example a README edit), for the rest of the ISO week. `[skip evals]` in the description skips them, for a change that can't alter an answer. It's never used for a new prompt, model or data.

The report gives the reason for every failed run that blocks. A failed run is evidence, so read the answer instead of starting the run again until it passes.

### Run them

The evals call the real model, so they need a key of their own: add `EVALS_OPENROUTER_API_KEY=...` to `.env`. It's a separate OpenRouter key with a small credit limit, so evals never spend the live twin's budget.

```bash
uv run --directory backend python -m evals.run                         # everything, about $0.60
uv run --directory backend python -m evals.run --only questions        # or: chats, grounded, valeo-role, n023 ...
uv run --directory backend python -m evals.run --model <model>         # the same twin with another model
uv run --directory backend python -m evals.run --classify --only n023  # five runs that decide the kind of a new test
uv run --directory backend python -m evals.run --rejudge evals/reports/<file>.json --no-judge   # free: the checks in code again
```

---

## Monitoring

Evals find the mistakes that are already known. Monitoring answers two other questions: does the live twin work, and which mistakes does nobody know yet?

### Does it work?

| What | How |
|---|---|
| A new version answers | Every deploy ends with a health check and turns red if the backend doesn't answer |
| A visitor gets an error instead of an answer | Ezz gets a Telegram message with the kind of error, for example "OpenRouter answered with error 402 (usually: no credit left)" |
| Chats can't be saved | Ezz gets a Telegram message. Visitors still get answers, so nobody else would notice |
| Details of an error | CloudWatch Logs, kept for 30 days, without visitors' IP addresses |

There is at most one message an hour for each of the two problems, and it never contains anything from a chat. **Known gap:** when the whole twin is down, it can't send a message either. That needs a check from outside, which doesn't exist yet.

### Are the answers good?

```mermaid
flowchart LR
    V[Visitor agrees] --> T[Trace in Langfuse]
    T --> R[Random chats]
    T --> D[Chats with a thumbs down]
    R --> E[Ezz reads and marks them]
    D --> E
    R --> J[The judge reads them too]
    D --> J
    J -->|verdict, only after Ezz's mark| E
    E --> F[Fix and new test]
    F --> C[Evals in the pull request]
    C --> L[Live twin]
    L --> V
```

1. **Trace.** Each question becomes one trace in Langfuse: what the twin remembered, every call to the model with its tokens, cost and time to the first word, every tool call with its result, and how the answer ended.
2. **Choose.** `./scripts/read_chats.sh --days 7` picks chats at random and adds every other chat with a thumbs down. The two groups are counted separately: only the random chats show how often the twin is wrong, because people mostly press a thumb when they are very happy or very unhappy.
3. **Read.** The chats open on a page on Ezz's laptop, for a verdict and notes. The judge of the evals reads them too, in the background. The page shows what it says only after Ezz's own mark, so it can't influence the mark.
4. **Close the loop.** A new kind of mistake is fixed and becomes a test.

This has already happened once: on the live page, Ezz found that the twin played along when a visitor swapped names with it. Now a rule in the prompt forbids it, and that chat is a test ([#66](https://github.com/ahmedezz26/twin/pull/66)).

The judge is a second pair of eyes, not a replacement: it only finds the kind of mistake it was made for. When Ezz marks a chat as a problem, the page first asks whether the twin said something untrue, because only then should the judge have found it. The page also counts how often the two agree, which shows over time how good the judge is on live chats. It runs only when Ezz reads, and no alarm depends on it yet.

### How the limits were chosen

| Limit | Value | Why |
|---|---|---|
| Alert messages | One an hour for each problem | One outage would otherwise send a message for every visitor |
| Age of a trace | 25 days | On Langfuse's free plan, the API finds nothing older than 30 days. That leaves 5 days to notice that the daily deletion has stopped |
| Alarm of the judge on live chats (**planned, not running**) | 25% of the chats failed by the judge | It means that about 15% are really bad, see below |

The alarm is for the day when there are too many chats to read. Its limit was chosen before any live chat was judged, because a limit that is chosen afterwards only confirms what is already there:

1. **What is too much?** 15% of the chats with an untrue statement about Ezz. That is the example value of the evals course that Ezz took, and well above the 4 of 100 found by reading.
2. **What does the judge show then?** An alarm in Langfuse only sees the raw number, and the judge also fails 13% of the good chats. So 15% bad chats look like `0.15 x 0.955 + 0.85 x 0.128 = 25%`.
3. **What happens at the alarm?** It doesn't mean that the twin is broken. Ezz reads the failed chats, and real mistakes become tests.

Before the alarm is switched on, the 25% has to be calculated again with marked live chats. It comes from the judge's numbers on the older twin, and on the newer chats it accepted more of the good ones (98% instead of 87%).

### Visitors' privacy

- **Only with consent.** The box on the first screen is empty until the visitor ticks it, and it says that Ezz and an AI service may read the chat. Without the tick, nothing goes to Langfuse.
- **Less data.** Email addresses and phone numbers are removed before a trace is sent.
- **Short storage.** Traces and thumbs are deleted after 25 days, in Langfuse by a daily workflow and on the laptop at the next start. When a signed-in visitor deletes a chat, its traces go too. The judge's reasons quote the chats, so they are removed from the laptop together with them.
- **No key in the browser.** A thumb goes through the twin's own backend with a signed ticket, so nobody can rate an answer that isn't theirs.

If Langfuse is slow or down, visitors still get their answers: a problem with a trace is only logged.

---

## Security Design

- **No secrets in code, Terraform state or Lambda configuration.** Secrets live in SSM Parameter Store as encrypted `SecureString` values. The Lambda receives only the parameter **names** and reads the values when it first needs them.
- **Least privilege for the backend.** Besides writing its log, the Lambda role may only read its own parameters (OpenRouter key, database address, Langfuse key) and `/twin/telegram/*`. It has no access to S3.
- **Least privilege for the deploy.** GitHub's role may only touch the twin's own resources. A permissions boundary on the Lambda role keeps a deploy from giving out more rights than that, so nobody can use it to become administrator of the AWS account ([`aws/`](aws/)).
- **Sign-in checked on the server.** The backend verifies the signature, sender, audience and expiry of Google's token, and then starts a session of its own for 7 days. The database stores only the hash of the session's token. Somebody else's chat gets the same answer as one that doesn't exist.
- **Keyless CI/CD.** GitHub Actions authenticates to AWS through OIDC. The IAM role trusts only this repository, by GitHub's immutable owner and repository IDs, and only its environments, which accept nothing but `main`.
- **No visitor addresses in the log.** The backend's log shows each request and its result, but not the visitor's IP address, which is personal data. CI checks this with the real container. Log lines are deleted after 30 days.
- **Hardened workflows.** Actions are pinned to full commit SHAs and updated by Dependabot after a 7-day cooldown. Each job gets only the permissions it needs (CI has no AWS access at all), and workflow inputs reach shell scripts only through environment variables, never through `${{ }}` template expansion.
- **Webhook authentication.** `/telegram-webhook` requires Telegram's secret-token header (compared in constant time) and accepts messages only from Ezz's own chat ID.
- **Abuse protection.** API Gateway throttling, a per-conversation notification limit, email format and domain checks, length limits on visitor text, and plain-text Telegram messages (no formatting injection).
- **Content Security Policy.** The browser runs only our own code (inline scripts are listed by hash, calculated after every build by `frontend/scripts/add-csp.mjs`) and sends data only to our API and Google's sign-in. No other site may show the page in a frame.
- **Spending control.** The OpenRouter API key has its own credit limit, configured in the OpenRouter dashboard.

---

## Prerequisites

- An AWS account and the AWS CLI v2, logged in, with region `eu-north-1` (or your chosen region)
- Terraform 1.10 or newer (required for S3-native state locking)
- Python 3.13+ and [uv](https://docs.astral.sh/uv/)
- Node.js 24+
- Docker (to build the backend image and to run it locally)
- An [OpenRouter](https://openrouter.ai) account and API key
- A PostgreSQL database that AWS can reach, for example a free project on [Neon](https://neon.com)
- A Telegram bot (from [@BotFather](https://t.me/BotFather)) and your Telegram chat ID
- A GitHub repository for CI/CD
- Optional: a [Langfuse](https://langfuse.com) project for traces, and a web client in Google Cloud for the sign-in

---

## One-Time Setup

Replace `<ACCOUNT_ID>` with your 12-digit AWS account ID. The commands below use `eu-north-1`.

### 1. Terraform state bucket

Create an S3 bucket named `twin-terraform-state-<ACCOUNT_ID>` with versioning, encryption and public access blocked. State locking uses S3 lock files (`use_lockfile=true`), so no DynamoDB table is needed.

### 2. ECR repository

Holds the backend's Docker images, shared by all environments. It must exist before the first deploy, because Lambda needs an image to start from. Tags are immutable, and every upload is scanned for known vulnerabilities.

```bash
aws ecr create-repository --repository-name twin-backend --region eu-north-1 \
  --image-tag-mutability IMMUTABLE --image-scanning-configuration scanOnPush=true
```

Every deploy adds an image, so let AWS delete all but the newest 10:

```bash
aws ecr put-lifecycle-policy --repository-name twin-backend --region eu-north-1 --lifecycle-policy-text \
  '{"rules":[{"rulePriority":1,"description":"Keep the newest 10 images","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":10},"action":{"type":"expire"}}]}'
```

### 3. Database

Create a project on Neon with PostgreSQL 18, in a region near the Lambda (the live twin uses Frankfurt). Its address, with the password, goes into SSM in the next step. You don't create any tables: every deploy brings them to the newest version before the new code goes live.

### 4. Secrets in SSM Parameter Store

Values are read with `read -s`, so they never appear on screen or in shell history.

```bash
# OpenRouter API key (one per environment)
read -s V && aws ssm put-parameter --name /twin/dev/openrouter_api_key --type SecureString --value "$V" --region eu-north-1 && unset V

# Address of the PostgreSQL database, with its password (one per environment). On Neon, take the pooled one.
# It must exist before the first deploy, which creates the tables. The migrations use the direct address (without -pooler)
read -s V && aws ssm put-parameter --name /twin/dev/database_url --type SecureString --value "$V" --region eu-north-1 && unset V

# Optional: secret key of the Langfuse project for the traces (one per environment). Its public key is a GitHub secret, see below
read -s V && aws ssm put-parameter --name /twin/dev/langfuse_secret_key --type SecureString --value "$V" --region eu-north-1 && unset V

# Telegram (shared by all environments)
read -s V && aws ssm put-parameter --name /twin/telegram/bot_token --type SecureString --value "$V" --region eu-north-1 && unset V
read -s V && aws ssm put-parameter --name /twin/telegram/chat_id   --type String       --value "$V" --region eu-north-1 && unset V
aws ssm put-parameter --name /twin/telegram/webhook_secret --type SecureString --value "$(openssl rand -hex 32)" --region eu-north-1
```

### 5. GitHub Actions (OIDC)

1. Create an IAM OIDC provider for `token.actions.githubusercontent.com`. Then create the two policies in [`aws/`](aws/), with your account ID in place of `<ACCOUNT_ID>`:
   - `twin-backend-limit` from `backend-limit.json`: a permissions boundary, the most the backend's role can ever do. Terraform puts it on the role, so the policy must exist before the first deploy.
   - `twin-github-deploy` from `github-deploy-role.json`: what a deploy needs and nothing else. Attach it to a new IAM role (for example `github-actions-twin-deploy`). That role can change the backend's role only while the limit is on it, so a stolen deploy can't make itself an administrator. It has no rights for a custom domain (Route 53, ACM).
2. In the repository, create the environment `dev` under Settings > Environments and let it accept only the branch `main`. Then restrict the role's trust policy to it. GitHub's OIDC subject includes immutable IDs:
   ```
   repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:dev
   ```
   Look up the IDs with `gh api repos/<owner>/<repo> --jq '.owner.id, .id'`. Every further environment needs a line of its own.
3. Add these repository secrets under Settings > Secrets and variables > Actions:

   | Secret | Value |
   |---|---|
   | `AWS_ROLE_ARN` | ARN of the GitHub Actions role |
   | `DEFAULT_AWS_REGION` | `eu-north-1` |
   | `EVALS_OPENROUTER_API_KEY` | OpenRouter key for the evals, with a small credit limit. Without it the evals are skipped, and their check is still green |
   | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional: the two keys of the Langfuse project. The deploy uses only the public one, the daily deletion both. Without a Langfuse project, set the repository **variable** `WITHOUT_MONITORING` to `yes` instead, or the deploy stops |

### 6. Knowledge data

Put the twin's source material in `backend/data/`: `facts.json` (names), `profile.md` (career, projects, courses, skills), `answers.md` (questions answered in the owner's own words) and `style.md` (how the owner talks). They are public, so keep phone numbers and other private details out. Everything the twin says about its owner must be traceable to these files or to the learned Q&A.

---

## Local Development

Create a `.env` file in the project root (see `.env.example`):

```bash
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MODEL=openai/gpt-6.1-terra-20261026
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
TELEGRAM_WEBHOOK_SECRET=any-random-value-for-local-testing
```

Locally, conversations, notification counters and learned Q&A are stored in a PostgreSQL container (AWS uses PostgreSQL on Neon). After signing in with Google (top right), a sidebar shows that user's past chats; chatting works without signing in, just without the sidebar. The Google client ID is public and works only on the addresses registered for it; to use your own, create a web client in Google Cloud and change it in `compose.yaml`, `frontend/components/google-button.tsx` and `terraform/main.tf`.

**Quick start (Docker)**

```bash
./scripts/dev.sh                      # backend in Docker on :8000, frontend on :3000; Ctrl+C stops both
```

The script starts the backend with Docker Compose, waits until its healthcheck passes, creates or updates the database tables, rebuilds the backend when a file in `backend/` changes (`docker compose watch`), and runs the frontend dev server. To run only the containers: `docker compose up --watch`, and once after a new migration `uv run --directory backend alembic upgrade head`. To look into the database: `docker compose exec database psql -U twin`. Secrets come from `.env` at run time and are never built into the image.

**Backend without Docker**

```bash
cd backend
uv run uvicorn server:app --reload    # http://localhost:8000
```

**Frontend**

```bash
cd frontend
npm ci
npm run dev                           # http://localhost:3000
```

**Quality checks**

The same checks run in CI on every pull request. Install the local hooks once per clone:

```bash
uv run --project backend pre-commit install                # Ruff + mypy on commit, pytest on push
uv run --project backend pre-commit run --all-files        # run the commit hooks on demand
uv run --directory backend pytest -q                       # tests only (database tests are skipped if PostgreSQL isn't running)
```

**Evals** ask the real model and cost about $0.60 for a full run. How they work and how to run them: [Evals](#evals).

Telegram can't reach a local machine, so to test the webhook locally, simulate a reply with `curl` against `POST /telegram-webhook`, using the `X-Telegram-Bot-Api-Secret-Token` header.

---

## Deployment

### Automatic

Every merge to `main` deploys the `dev` environment. A ruleset on `main` allows changes only through pull requests whose six checks pass (five CI checks plus the evals), so only checked code is deployed.

`dev` is the live site and the only environment in use. The **Deploy** workflow can also deploy `test` and `prod` from the Actions tab, but they need some preparation first: their own parameters in SSM (`/twin/<env>/...`), for `prod` also a file `terraform/prod.tfvars`, and their addresses registered at Google, or nobody can sign in there.

### Manual

```bash
./scripts/deploy.sh dev        # macOS / Linux
.\scripts\deploy.ps1 -Environment dev   # Windows PowerShell
```

The script:
1. builds the backend's Docker image and uploads it to ECR
2. brings the database's tables to the newest version
3. initialises Terraform with the S3 backend, selects the workspace and applies the infrastructure
4. builds the frontend with the API URL and uploads it to S3

The workflow does two more things, which a deploy from a laptop has to do by hand:
- **Traces:** run `export TF_VAR_langfuse_public_key=pk-lf-...` first. Without it, the deploy would switch the traces off, so the script stops before it changes anything. `export WITHOUT_MONITORING=yes` deploys without traces on purpose.
- **The page:** CloudFront can show the old one for up to an hour. Clear its cache with `aws cloudfront create-invalidation --distribution-id <ID> --paths "/*"`.

On Windows, read the output: the PowerShell script doesn't stop when Terraform or the frontend's build fails.

### After a new environment is created

Point the Telegram bot at the environment's API. Telegram allows one webhook per bot, so the environment registered last receives replies.

```bash
./scripts/set_telegram_webhook.sh dev
```

---

## Configuration Reference

### Terraform variables (`terraform/terraform.tfvars`)

| Variable | Default | Description |
|---|---|---|
| `project_name` | `twin` | Resource name prefix |
| `environment` | `dev` | `dev`, `test` or `prod` |
| `openrouter_model` | `openai/gpt-6.1-terra-20261026` | OpenRouter model ID, with its date: one exact version |
| `openrouter_reasoning_effort` | `low` | `minimal`, `low`, `medium` or `high` |
| `lambda_timeout` | `60` | Lambda timeout in seconds |
| `lambda_memory` | `512` | Memory of the streaming Lambda in MB |
| `image_uri` | none | Backend image in ECR, by digest. Set by the deploy script |
| `api_throttle_burst_limit` | `10` | API Gateway burst limit |
| `api_throttle_rate_limit` | `5` | API Gateway requests per second |
| `langfuse_public_key` | `""` | Public key of the Langfuse project, set by the deploy workflow. Empty: no traces |
| `release` | `""` | The deployed commit, shown in every trace. Set by the deploy script |
| `use_custom_domain` | `false` | Attach a custom domain to CloudFront. **Doesn't work yet:** CloudFront accepts only certificates from `us-east-1`, and `main.tf` requests one in `eu-north-1` |
| `root_domain` | `""` | Apex domain when a custom domain is used |

### Lambda environment variables (set by Terraform)

| Variable | Description |
|---|---|
| `OPENROUTER_MODEL`, `OPENROUTER_REASONING_EFFORT` | Model settings |
| `OPENROUTER_API_KEY_PARAM` | SSM parameter **name** of the OpenRouter key |
| `TELEGRAM_BOT_TOKEN_PARAM`, `TELEGRAM_WEBHOOK_SECRET_PARAM`, `TELEGRAM_CHAT_ID_PARAM` | SSM parameter **names** for Telegram |
| `DATABASE_URL_PARAM` | Name of the SSM parameter with the PostgreSQL address |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY_PARAM`, `LANGFUSE_BASE_URL`, `LANGFUSE_ENVIRONMENT`, `LANGFUSE_RELEASE` | Traces in Langfuse, set only with a public key. Of the secret key only the SSM parameter **name** |
| `AUTH_ISSUER`, `AUTH_AUDIENCE`, `AUTH_JWKS_URL` | Sign in with Google: who signs the tokens, for which app, and where the public keys are. Nothing here is secret |
| `CORS_ORIGINS` | Allowed frontend origin(s) |
| `AWS_LWA_INVOKE_MODE` | Lets the Lambda Web Adapter pass each piece of an answer on at once |

---

## Operations

| Task | How |
|---|---|
| Hear about problems | Automatic: a Telegram message when a visitor gets an error instead of an answer, or when chats can't be saved, at most one an hour for each. When the whole twin is down, it can't send one either. |
| Destroy an environment | The **Destroy Environment** workflow (requires typing the environment name), or `./scripts/destroy.sh dev`, which shows what will be deleted and asks for the name too. The database, the SSM secrets and the Docker images are kept. |
| Correct or remove a learned answer | Change or delete its row in the table `learned_answers`, for example in Neon's SQL editor. Changes take effect within 60 seconds. |
| Rotate the OpenRouter key | `aws ssm put-parameter --name /twin/dev/openrouter_api_key --type SecureString --value ... --overwrite`. New Lambda instances pick it up without a redeploy. |
| Change model or reasoning effort | Edit `terraform/terraform.tfvars` in a pull request. The evals run on it automatically; merging it deploys the change. |
| Monitor spending | OpenRouter dashboard, per API key. |
| Delete old traces in Langfuse | Automatic: the **Delete old traces** workflow runs once a day and deletes what is older than 25 days, thumbs included. It needs the repository secrets `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and does nothing without them. GitHub switches scheduled workflows off after 60 days without activity in the repository: turn it on again in the Actions tab. |
| Read real chats | `./scripts/read_chats.sh --days 7` on the laptop. It picks random chats of visitors who agreed, adds the others with a thumbs down, and opens them on a page for notes. The judge of the evals reads them as well, for one to two cents each, with the key `EVALS_OPENROUTER_API_KEY` from `.env`; `--no-judge` leaves it out. The keys of the live Langfuse project belong into `.env.langfuse` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL=https://cloud.langfuse.com`), not into `.env`. The chats are saved in `../twin-live-chats`, outside the repository; what is gone from Langfuse is removed there at the next start. |
| View logs | CloudWatch Logs group `/aws/lambda/twin-<env>-backend`. Lines are deleted after 30 days. |

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| GitHub Actions: `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The role's trust policy doesn't match GitHub's OIDC subject. Use the ID-based format `repo:<owner>@<owner_id>/<repo>@<repo_id>:environment:<env>`. |
| `429 Too Many Requests` from `public.ecr.aws` | Amazon limits anonymous downloads, and the Docker build needs one image from there. Nothing changed on AWS: run the failed job again. |
| Deploy stops with "Could not read the database address" | The SSM parameter `/twin/<env>/database_url` is missing, or the role may not read it (`ssm:GetParameter`). |
| Deploy stops with "The migration failed" | Nothing changed, and the old version is still live. The details are hidden in GitHub's public log: run `./scripts/migrate.sh <env>` on your own computer to see them. |
| Deploy succeeds but the site shows old content | CloudFront's cache wasn't cleared. After a deploy from a laptop, do it by hand (see [Manual](#manual)). In newer regions the S3 website endpoint uses a dot (`s3-website.<region>`). The workflow matches the origin with `starts_with`, so it works for both formats. |
| `terraform init`: "state migration ... input is disabled" | A local `terraform.tfstate` is present next to the S3 backend. Move it out of `terraform/`. |
| The twin replies "AI credits exhausted or key limit reached", or Telegram says "error 402" | The OpenRouter account is out of credit, or the key has reached its limit. Change it in the OpenRouter dashboard. |
| Telegram says "Your twin can't reach its database" | Look at the project on Neon. Until it's back, visitors get answers, but the twin doesn't remember earlier messages or what it learned. |
| Telegram replies are not learned | Re-run `set_telegram_webhook.sh` for the current environment (the API URL changes after destroy and redeploy), and reply directly to the original notification message. |

---

## Cost

At the traffic of a personal website, AWS costs next to nothing: one Lambda, an API Gateway, a CloudFront distribution, two small S3 buckets, up to 10 Docker images and a few standard SSM parameters, which have no charge. Neon and Langfuse run on their free plans. The main variable cost is LLM usage through OpenRouter. At GPT-6.1 Terra prices this is a fraction of a cent per answer, and it's capped by the API key's credit limit.

---

## License

The code is free to use under the [MIT license](LICENSE).

The license doesn't cover what is about Ezz as a person: the texts in `backend/data/`, the photo `frontend/public/avatar.png` and the film. To build a twin of your own, replace them with yours.
