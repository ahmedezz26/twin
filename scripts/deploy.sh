#!/bin/bash
set -e

ENVIRONMENT=${1:-dev}          # dev | test | prod
PROJECT_NAME=${2:-twin}

# Without this key Terraform removes the monitoring from the backend, and nothing else would tell you
if [ -z "$TF_VAR_langfuse_public_key" ] && [ "$WITHOUT_MONITORING" != "yes" ]; then
  echo "❌ Langfuse's public key is missing, so this deploy would switch the monitoring off. Nothing was changed." >&2
  echo "   With monitoring:     export TF_VAR_langfuse_public_key=pk-lf-..." >&2
  echo "   Without, on purpose: export WITHOUT_MONITORING=yes" >&2
  exit 1
fi

echo "🚀 Deploying ${PROJECT_NAME} to ${ENVIRONMENT}..."

# 1. Build the backend's Docker image and upload it to ECR
cd "$(dirname "$0")/.."        # project root
echo "🐳 Building and uploading the Docker image..."
IMAGE_URI=$(./scripts/push_image.sh "$PROJECT_NAME")
RELEASE=$(git rev-parse --short HEAD)

# 2. Update the database's tables, before the code that needs them goes live
echo "🗄️ Updating the database..."
./scripts/migrate.sh "$ENVIRONMENT" "$PROJECT_NAME"

# 3. Terraform workspace & apply
cd terraform
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
AWS_REGION=${DEFAULT_AWS_REGION:-eu-north-1}
terraform init -input=false -reconfigure \
  -backend-config="bucket=twin-terraform-state-${AWS_ACCOUNT_ID}" \
  -backend-config="key=${ENVIRONMENT}/terraform.tfstate" \
  -backend-config="region=${AWS_REGION}" \
  -backend-config="use_lockfile=true" \
  -backend-config="encrypt=true"

if ! terraform workspace list | grep -q "$ENVIRONMENT"; then
  terraform workspace new "$ENVIRONMENT"
else
  terraform workspace select "$ENVIRONMENT"
fi

# Use prod.tfvars for production environment
if [ "$ENVIRONMENT" = "prod" ]; then
  TF_APPLY_CMD=(terraform apply -var-file=prod.tfvars -var="project_name=$PROJECT_NAME" -var="environment=$ENVIRONMENT" -var="image_uri=$IMAGE_URI" -var="release=$RELEASE" -auto-approve)
else
  TF_APPLY_CMD=(terraform apply -var="project_name=$PROJECT_NAME" -var="environment=$ENVIRONMENT" -var="image_uri=$IMAGE_URI" -var="release=$RELEASE" -auto-approve)
fi

echo "🎯 Applying Terraform..."
"${TF_APPLY_CMD[@]}"

API_URL=$(terraform output -raw api_url)
FRONTEND_BUCKET=$(terraform output -raw s3_frontend_bucket)
CUSTOM_URL=$(terraform output -raw custom_domain_url 2>/dev/null || true)

# 4. Build + deploy frontend
cd ../frontend

# Create production environment file with API URL
echo "📝 Setting API URL for production..."
echo "NEXT_PUBLIC_API_URL=$API_URL" > .env.production

npm ci --ignore-scripts  # exactly as locked, no install scripts (same as CI)
npm run build
aws s3 sync ./out "s3://$FRONTEND_BUCKET/" --delete
cd ..

# 5. Final messages
echo -e "\n✅ Deployment complete!"
echo "🌐 CloudFront URL : $(terraform -chdir=terraform output -raw cloudfront_url)"
if [ -n "$CUSTOM_URL" ]; then
  echo "🔗 Custom domain  : $CUSTOM_URL"
fi
echo "📡 API Gateway    : $API_URL"
