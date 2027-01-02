#!/bin/bash
set -e

# Check if environment parameter is provided
if [ $# -eq 0 ]; then
    echo "❌ Error: Environment parameter is required"
    echo "Usage: $0 <environment>"
    echo "Example: $0 dev"
    echo "Available environments: dev, test, prod"
    exit 1
fi

ENVIRONMENT=$1
PROJECT_NAME=${2:-twin}

case "$ENVIRONMENT" in
    dev | test | prod) ;;
    *)
        echo "❌ Error: Unknown environment '$ENVIRONMENT' (dev, test or prod)"
        exit 1
        ;;
esac

echo "🗑️ Preparing to destroy ${PROJECT_NAME}-${ENVIRONMENT} infrastructure..."

# Navigate to terraform directory
cd "$(dirname "$0")/../terraform"

# Get AWS Account ID and Region for backend configuration
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
AWS_REGION=${DEFAULT_AWS_REGION:-eu-north-1}

# Initialize terraform with S3 backend
echo "🔧 Initializing Terraform with S3 backend..."
terraform init -input=false -reconfigure \
  -backend-config="bucket=twin-terraform-state-${AWS_ACCOUNT_ID}" \
  -backend-config="key=${ENVIRONMENT}/terraform.tfstate" \
  -backend-config="region=${AWS_REGION}" \
  -backend-config="use_lockfile=true" \
  -backend-config="encrypt=true"

# Check if workspace exists (exact name match)
if ! terraform workspace list | sed 's/^[* ]*//' | grep -qx "$ENVIRONMENT"; then
    echo "❌ Error: Workspace '$ENVIRONMENT' does not exist"
    echo "Available workspaces:"
    terraform workspace list
    exit 1
fi

# Select the workspace
terraform workspace select "$ENVIRONMENT"

# Show what would be gone, and go on only after the environment's name is typed.
# On GitHub nobody can type here: the workflow asks for the name and passes it on as CONFIRM.
# `terraform state list` has a line for every single route, so count them by kind.
RESOURCES=$(terraform state list | grep -v '^data\.' | sed 's/\..*//' | sort | uniq -c || true)
WEBSITE=$(terraform output -raw cloudfront_url 2>/dev/null || true)
echo ""
echo "⚠️ This deletes ${PROJECT_NAME}-${ENVIRONMENT} from AWS:"
echo "$RESOURCES"
if [ -n "$WEBSITE" ]; then
    echo "   The website goes offline: $WEBSITE"
fi
echo "   The database, the secrets and the Docker images are kept."
echo ""
if [ "$GITHUB_ACTIONS" = "true" ]; then
    TYPED=$CONFIRM
else
    printf "Type the environment's name (%s) to delete it, anything else to stop: " "$ENVIRONMENT"
    read -r TYPED || true
fi
if [ "$TYPED" != "$ENVIRONMENT" ]; then
    echo ""
    echo "🛑 Stopped. Nothing was deleted."
    exit 1
fi

echo "📦 Emptying the frontend bucket..."

# Get the bucket name with account ID (matching Day 4 naming)
FRONTEND_BUCKET="${PROJECT_NAME}-${ENVIRONMENT}-frontend-${AWS_ACCOUNT_ID}"

# Empty frontend bucket if it exists
if aws s3 ls "s3://$FRONTEND_BUCKET" 2>/dev/null; then
    echo "  Emptying $FRONTEND_BUCKET..."
    aws s3 rm "s3://$FRONTEND_BUCKET" --recursive
else
    echo "  Frontend bucket not found or already empty"
fi

echo "🔥 Running terraform destroy..."

# -auto-approve: the question was asked above. Terraform asks for image_uri even to destroy; its value is not used.
if [ "$ENVIRONMENT" = "prod" ] && [ -f "prod.tfvars" ]; then
    terraform destroy -var-file=prod.tfvars -var="project_name=$PROJECT_NAME" -var="environment=$ENVIRONMENT" -var="image_uri=unused" -auto-approve
else
    terraform destroy -var="project_name=$PROJECT_NAME" -var="environment=$ENVIRONMENT" -var="image_uri=unused" -auto-approve
fi

echo "✅ Infrastructure for ${ENVIRONMENT} has been destroyed!"
echo ""
echo "ℹ️ Kept on purpose (not managed by this environment):"
echo "   - Conversations and learned Q&A in the PostgreSQL database (Neon)"
echo "   - Secrets in SSM Parameter Store (/${PROJECT_NAME}/...)"
echo "   - Backend images in the ECR repository ${PROJECT_NAME}-backend"
echo ""
echo "📨 The Telegram webhook still points at the deleted API. After deploying again, run:"
echo "   ./scripts/set_telegram_webhook.sh ${ENVIRONMENT}"
echo ""
echo "💡 To remove the workspace completely, run:"
echo "   terraform workspace select default"
echo "   terraform workspace delete $ENVIRONMENT"
