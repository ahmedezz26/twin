#!/bin/bash
# Opens random chats of the live twin on this laptop, to read them: ./scripts/read_chats.sh --days 7
# The keys of the live Langfuse project are in .env.langfuse and not in .env: with them in .env, the twin on the
# laptop would send its own chats there.
set -e

cd "$(dirname "$0")/../backend"
exec uv run --env-file ../.env.langfuse python -m monitoring.read "$@"
