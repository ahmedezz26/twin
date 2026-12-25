#!/bin/bash
set -eo pipefail

# Builds the backend's Docker image for Lambda and uploads it to ECR (the storage room for images).
# Prints only the image's address on stdout, for deploy.sh to hand to Terraform; everything else goes to stderr.

REPOSITORY="${1:-twin}-backend"
AWS_REGION=${DEFAULT_AWS_REGION:-eu-north-1}

cd "$(dirname "$0")/.."        # project root

AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
# When it was built and from which commit. Tags can't be reused (the repository is immutable), so the time keeps them unique.
TAG="$(date -u +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD)"

aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "$REGISTRY" >&2

# linux/amd64: the Lambda's processor type (a Mac's is arm64). Lambda can't read the extra provenance/SBOM records.
docker buildx build --platform linux/amd64 --provenance=false --sbom=false \
  --push -t "${REGISTRY}/${REPOSITORY}:${TAG}" backend >&2

# By digest (the image's fingerprint), not by tag: Terraform sees every new image, and Lambda runs exactly this one
DIGEST=$(aws ecr describe-images --region "$AWS_REGION" --repository-name "$REPOSITORY" \
  --image-ids imageTag="$TAG" --query 'imageDetails[0].imageDigest' --output text)
if [[ "$DIGEST" != sha256:* ]]; then
  echo "❌ Uploaded ${REPOSITORY}:${TAG}, but ECR gave no digest for it (got: '${DIGEST}')" >&2
  exit 1
fi

echo "${REGISTRY}/${REPOSITORY}@${DIGEST}"
