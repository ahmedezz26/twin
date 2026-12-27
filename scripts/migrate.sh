#!/bin/bash
set -eo pipefail

# Brings an environment's live database to the newest version of its tables (backend/migrations).
# deploy.sh runs it before the new code goes live. Nothing to do = nothing changes. If it fails, the deploy
# stops, the old code stays live, and the database stays as it was: a migration is all or nothing.
#
# The old code keeps running for a few more minutes, so a migration must not break it: adding a table or a
# column is safe; before removing or renaming one, first deploy code that no longer uses it.

ENVIRONMENT=${1:?Usage: scripts/migrate.sh dev|test|prod}
PROJECT_NAME=${2:-twin}
AWS_REGION=${DEFAULT_AWS_REGION:-eu-north-1}
PARAMETER="/${PROJECT_NAME}/${ENVIRONMENT}/database_url"

cd "$(dirname "$0")/.."        # project root

# The address contains the password: never print it, and hand it over as an environment variable, not as an argument
ADDRESS=$(aws ssm get-parameter --name "$PARAMETER" --with-decryption --region "$AWS_REGION" \
  --query Parameter.Value --output text) || true
if [ -z "$ADDRESS" ]; then
  # Without this check Alembic would use the local database, and the deploy would go on
  echo "❌ Could not read the database address from SSM: $PARAMETER" >&2
  exit 1
fi

# The app uses Neon's pooled address. Migrations need a direct connection: the same address without `-pooler`
export DATABASE_URL="${ADDRESS/-pooler./.}"
ALEMBIC=(uv run --directory backend --locked alembic)

if [ -n "$GITHUB_ACTIONS" ]; then
  # Anyone can read the logs of a public repository, and PostgreSQL's errors can quote a row: a visitor's chat
  "${ALEMBIC[@]}" upgrade head >/dev/null 2>&1 || {
    echo "❌ The migration failed, and nothing was changed. The details are hidden, because this log is public." >&2
    echo "   To see them, run it on your own computer: ./scripts/migrate.sh $ENVIRONMENT" >&2
    exit 1
  }
else
  "${ALEMBIC[@]}" upgrade head
fi

echo "✅ Database version: $("${ALEMBIC[@]}" current 2>/dev/null)"
