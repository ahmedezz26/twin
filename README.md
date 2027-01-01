# AI Digital Twin

**Try it: [d2sp7b2ynjl1pf.cloudfront.net](https://d2sp7b2ynjl1pf.cloudfront.net)**. No account needed.

This is the digital twin of Ahmed Ezzeldeen (Ezz). Recruiters and other visitors ask it about Ezz's career, skills and projects, in English or Arabic. It answers in Ezz's voice, using only verified information. What it doesn't know, it passes on to Ezz over Telegram, and it **learns** from the reply.

What makes it more than a prompt with a chat window:

- **It's measured.** 61 tests ask the real model, five times each, before a change that could alter the answers can go live. More than half of them come from chats that Ezz read by hand to name what goes wrong.
- **It's run like a product.** Every merge to `main` needs six green checks and then goes live by itself, database included. When the live twin can't answer a visitor, Ezz gets a message.
- **It's careful with visitors' data.** Chats are deleted after about 30 days, and Ezz reads one only if its visitor agreed.

The backend (FastAPI) runs on AWS Lambda, the page (Next.js) on S3 and CloudFront, and the data is in PostgreSQL on Neon. The AWS part is defined in Terraform and deployed by GitHub Actions without any stored AWS keys.

---

<video src="https://github.com/user-attachments/assets/0e68bb76-9ed2-4869-aba9-b939ba9e5e80" controls width="100%"></video>

*The video is from October 2026 and shows an earlier design.*

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Repository Structure](#repository-structure)
- [How It Works](#how-it-works)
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
- **Reading only with consent.** A chat is traced in Langfuse, to find the twin's mistakes, only when its visitor ticked the box on the first screen. Email addresses and phone numbers are removed before sending, and traces are deleted after 25 days.
- **Thumbs.** In such a chat, each answer can get a thumb up or down. It is saved as a Langfuse score on the trace of that answer. Chats with a thumbs down are read first; how often the twin is wrong is still counted only from chats chosen at random.
- **Alerts.** When a visitor gets an error instead of an answer, or chats can't be saved, Ezz gets a Telegram message: at most one an hour for each of the two, and never with anything from the chat.
- **Infrastructure as code.** Everything on AWS that belongs to an environment, except its secrets, is created by Terraform in a workspace of its own. `dev` is the live one.
- **Behaviour evals.** Ezz read more than 100 test chats by hand and named what goes wrong. Every pull request that can change the answers asks the real model again, five times each: 53 regression tests show that what works keeps working, and one failed run blocks the pull request. 8 capability tests show whether the mistakes that still happen get rarer. The answers are checked with code and an LLM judge.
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
| PostgreSQL (Neon) | Conversations, sign-in sessions, questions sent to Ezz and the answers, how many Telegram messages each chat has sent, and the time of the last alerts. A chat is deleted 30 days after its last message, the next time any chat is saved | Project created once by hand, tables by the migrations; **survives destroy** |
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
│   ├── monitoring/            # Reading real chats on the laptop: random choice, download, page for notes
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
├── scripts/
│   ├── deploy.sh / .ps1       # Build backend, update the database, terraform apply, build and upload frontend
│   ├── read_chats.sh          # Opens random chats of visitors who agreed, on the laptop
│   ├── migrate.sh             # Bring an environment's database to the newest version of its tables (used by deploy.sh)
│   ├── push_image.sh          # Build the backend image and upload it to ECR (used by deploy.sh)
│   ├── destroy.sh / .ps1      # Empty the page bucket and terraform destroy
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

## Security Design

- **No secrets in code, Terraform state or Lambda configuration.** Secrets live in SSM Parameter Store as encrypted `SecureString` values. The Lambda receives only the parameter **names** and reads the values when it first needs them.
- **Least privilege for the backend.** Besides writing its log, the Lambda role may only read its own parameters (OpenRouter key, database address, Langfuse key) and `/twin/telegram/*`. It has no access to S3.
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

1. Create an IAM OIDC provider for `token.actions.githubusercontent.com` and an IAM role (for example `github-actions-twin-deploy`) with permissions to manage the resources in `terraform/`, and to upload images to the `twin-backend` repository (`ecr:GetAuthorizationToken`, plus push, `ecr:DescribeImages` and `ecr:GetRepositoryPolicy` on that repository only), to read the database address (`ssm:GetParameter` on `/twin/<env>/database_url` only), and to manage the backend's log group (`logs:CreateLogGroup`, `logs:DeleteLogGroup`, `logs:PutRetentionPolicy`, `logs:DeleteRetentionPolicy`, `logs:ListTagsForResource`, `logs:TagResource` and `logs:UntagResource` on `/aws/lambda/twin-*-backend` only).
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
   | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional: the two keys of the Langfuse project. The deploy uses only the public one, the daily deletion both. Without them nothing is traced |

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

**Evals**

Evals check the twin's *answers*, which unit tests (fake LLM) can't. They call the real model, so they need a key of their own: add `EVALS_OPENROUTER_API_KEY=...` to `.env` (a separate OpenRouter key with a small credit limit, so evals never spend the live twin's budget).

The model varies its answers, so every test is asked five times. There are two kinds:

| Kind | Tests | What they show | In a pull request |
|---|---|---|---|
| Regression | 28 golden questions (`cases.yaml`), checked by words and tool calls, and 25 tests on chats (`chats.yaml`): 21 for mistakes that the twin doesn't make anymore, and 4 questions of which it knows only a part | What works keeps working | One failed run blocks (pass^5) |
| Capability | 8 tests on 7 chats (`chats.yaml`), in which the twin still makes a mistake sometimes | Whether these mistakes get rarer | Never blocks. The report shows pass@1, pass@3 and pass@5 next to the live twin |

Runs of the live twin decide the kind of a test: a regression test needs only good ones, and a known mistake has to stay away for many runs, because five good ones can be luck. The chats are invented visitors and come from the error analysis, in which Ezz read test chats by hand and named what goes wrong. One is Ezz's own try on the live page. Each test looks for one failure mode. Code finds a question to Ezz that isn't for Telegram or that is missing there, an "I don't know" although the answer is in the data, an answer that hides what the twin doesn't know, the same question sent twice, technical words translated into Arabic, and answers that talk about the twin's own notes. It also finds contacts that go wrong: the twin doesn't ask what it is about or asks although it's clear, doesn't ask for the email address after a job ad, or sends Ezz a message without the reason. And it finds that the twin plays along in a game and gives up its name. No golden question may be answered with a phone number. A judge (Claude Sonnet 5.6) finds statements about Ezz that aren't true. It was compared with Ezz's own marks first: on 61 chats that weren't used to write its text, it accepted 34 of 39 good chats and caught 21 of 22 bad ones.

The report gives the reason for every failed run that blocks. A failed run is evidence, so read the answer instead of starting the run again until it passes.

```bash
uv run --directory backend python -m evals.run                         # everything, about $0.60
uv run --directory backend python -m evals.run --only questions        # or: chats, grounded, valeo-role, n023 ...
uv run --directory backend python -m evals.run --model <model>         # the same twin with another model
uv run --directory backend python -m evals.run --classify --only n023  # five runs that decide the kind of a new test
uv run --directory backend python -m evals.run --rejudge evals/reports/<file>.json --no-judge   # free: the checks in code again
```

Two unit tests protect the judge: one fails when its text or model changes, because then it has to be measured again. The other fails when `backend/data/` changes, because then the examples in its text have to be read again.

In CI, the **Evals** workflow runs on pull requests that change the prompt, data, tools, model setting or evals (others skip it in seconds), and anyone with write access can start it from the Actions tab. Within a pull request, a passing result is reused for later pushes that leave those files unchanged (for example a README edit), for the rest of the ISO week. `[skip evals]` in the description of a pull request skips them, for a change that can't alter an answer. It's never used for a new prompt, model or data.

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
- **Traces:** run `export TF_VAR_langfuse_public_key=pk-lf-...` first. Without it, the deploy switches the traces off.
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
| Destroy an environment | The **Destroy Environment** workflow (requires typing the environment name), or `./scripts/destroy.sh dev`, which starts **without asking**. The database, the SSM secrets and the Docker images are kept. |
| Correct or remove a learned answer | Change or delete its row in the table `learned_answers`, for example in Neon's SQL editor. Changes take effect within 60 seconds. |
| Rotate the OpenRouter key | `aws ssm put-parameter --name /twin/dev/openrouter_api_key --type SecureString --value ... --overwrite`. New Lambda instances pick it up without a redeploy. |
| Change model or reasoning effort | Edit `terraform/terraform.tfvars` in a pull request. The evals run on it automatically; merging it deploys the change. |
| Monitor spending | OpenRouter dashboard, per API key. |
| Delete old traces in Langfuse | Automatic: the **Delete old traces** workflow runs once a day and deletes what is older than 25 days, thumbs included. It needs the repository secrets `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`, and does nothing without them. GitHub switches scheduled workflows off after 60 days without activity in the repository: turn it on again in the Actions tab. |
| Read real chats | `./scripts/read_chats.sh --days 7` on the laptop. It picks random chats of visitors who agreed, adds the others with a thumbs down, and opens them on a page for notes. The keys of the live Langfuse project belong into `.env.langfuse` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL=https://cloud.langfuse.com`), not into `.env`. The chats are saved in `../twin-live-chats`, outside the repository; what is gone from Langfuse is removed there at the next start. |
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
