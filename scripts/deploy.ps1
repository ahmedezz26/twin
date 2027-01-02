param(
    [string]$Environment = "dev",   # dev | test | prod
    [string]$ProjectName = "twin"
)
$ErrorActionPreference = "Stop"

# Without this key Terraform removes the monitoring from the backend, and nothing else would tell you
if (-not $env:TF_VAR_langfuse_public_key -and $env:WITHOUT_MONITORING -ne "yes") {
    throw "Langfuse's public key is missing, so this deploy would switch the monitoring off. Nothing was changed. Set `$env:TF_VAR_langfuse_public_key, or `$env:WITHOUT_MONITORING = 'yes' to deploy without it on purpose."
}

Write-Host "Deploying $ProjectName to $Environment ..." -ForegroundColor Green

# 1. Build the backend's Docker image and upload it to ECR: the same steps as scripts/push_image.sh, which explains them
Set-Location (Split-Path $PSScriptRoot -Parent)   # project root
Write-Host "Building and uploading the Docker image..." -ForegroundColor Yellow
$awsAccountId = aws sts get-caller-identity --query Account --output text
$awsRegion = if ($env:DEFAULT_AWS_REGION) { $env:DEFAULT_AWS_REGION } else { "eu-north-1" }
$registry = "$awsAccountId.dkr.ecr.$awsRegion.amazonaws.com"
$repository = "$ProjectName-backend"
$tag = "$((Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss'))-$(git rev-parse --short HEAD)"
aws ecr get-login-password --region $awsRegion | docker login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw "Could not log in to ECR" }
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --push -t "$registry/${repository}:$tag" backend
if ($LASTEXITCODE -ne 0) { throw "Could not build or upload the image" }
$digest = aws ecr describe-images --region $awsRegion --repository-name $repository --image-ids imageTag=$tag --query "imageDetails[0].imageDigest" --output text
if ($digest -notlike "sha256:*") { throw "ECR gave no digest for ${repository}:$tag" }
$ImageUri = "$registry/$repository@$digest"

# 2. Update the database's tables, before the code that needs them goes live: the same steps as scripts/migrate.sh, which explains them
Write-Host "Updating the database..." -ForegroundColor Yellow
$address = aws ssm get-parameter --name "/$ProjectName/$Environment/database_url" --with-decryption --region $awsRegion --query Parameter.Value --output text
if (-not $address) { throw "Could not read the database address from SSM: /$ProjectName/$Environment/database_url" }
$env:DATABASE_URL = $address.Replace("-pooler.", ".")
uv run --directory backend --locked alembic upgrade head
$migrated = $LASTEXITCODE -eq 0
Remove-Item Env:DATABASE_URL
if (-not $migrated) { throw "The migration failed" }

# 3. Terraform workspace & apply
Set-Location terraform
terraform init -input=false -reconfigure `
  -backend-config="bucket=twin-terraform-state-$awsAccountId" `
  -backend-config="key=$Environment/terraform.tfstate" `
  -backend-config="region=$awsRegion" `
  -backend-config="use_lockfile=true" `
  -backend-config="encrypt=true"

if (-not (terraform workspace list | Select-String $Environment)) {
    terraform workspace new $Environment
} else {
    terraform workspace select $Environment
}

if ($Environment -eq "prod") {
    terraform apply -var-file="prod.tfvars" -var="project_name=$ProjectName" -var="environment=$Environment" -var="image_uri=$ImageUri" -auto-approve
} else {
    terraform apply -var="project_name=$ProjectName" -var="environment=$Environment" -var="image_uri=$ImageUri" -auto-approve
}

$ApiUrl        = terraform output -raw api_url
$FrontendBucket = terraform output -raw s3_frontend_bucket
try { $CustomUrl = terraform output -raw custom_domain_url } catch { $CustomUrl = "" }

# 4. Build + deploy frontend
Set-Location ..\frontend

# Create production environment file with API URL
Write-Host "Setting API URL for production..." -ForegroundColor Yellow
"NEXT_PUBLIC_API_URL=$ApiUrl" | Out-File .env.production -Encoding utf8

npm ci --ignore-scripts  # exactly as locked, no install scripts (same as CI)
npm run build
aws s3 sync .\out "s3://$FrontendBucket/" --delete
Set-Location ..

# 5. Final summary
$CfUrl = terraform -chdir=terraform output -raw cloudfront_url
Write-Host "Deployment complete!" -ForegroundColor Green
Write-Host "CloudFront URL : $CfUrl" -ForegroundColor Cyan
if ($CustomUrl) {
    Write-Host "Custom domain  : $CustomUrl" -ForegroundColor Cyan
}
Write-Host "API Gateway    : $ApiUrl" -ForegroundColor Cyan

