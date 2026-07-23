# deploy.ps1 — Build, push to ECR, and deploy to AWS App Runner via SAM
# Usage:
#   First deploy:   .\deploy.ps1 -OpenAIApiKey "sk-proj-..."
#   Re-deploy:      .\deploy.ps1 -OpenAIApiKey "sk-proj-..." -AgentBaseUrl "https://abc123.ap-south-1.awsapprunner.com"
#   New image only: .\deploy.ps1 -OpenAIApiKey "sk-proj-..." -PushOnly

param(
    [Parameter(Mandatory = $true)]
    [string]$OpenAIApiKey,

    [string]$AgentBaseUrl = "",

    [string]$StackName = "flight-booking-agent",

    [string]$Region = "ap-south-1",

    [string]$RepoName = "flight-booking-agent",

    [string]$ImageTag = "latest",

    # Only build+push the image; skip sam deploy
    [switch]$PushOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-Step([string]$msg) {
    Write-Host "`n==> $msg" -ForegroundColor Cyan
}

function Require-Command([string]$cmd) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Error "Required tool not found: $cmd. Please install it and re-run."
        exit 1
    }
}

# ── Prerequisites ────────────────────────────────────────────────────────────
Write-Step "Checking prerequisites"
Require-Command "aws"
Require-Command "docker"
if (-not $PushOnly) { Require-Command "sam" }

# ── AWS identity ─────────────────────────────────────────────────────────────
Write-Step "Resolving AWS account"
$accountId = (aws sts get-caller-identity --query Account --output text --region $Region)
if ($LASTEXITCODE -ne 0) { Write-Error "aws sts get-caller-identity failed. Check your AWS credentials."; exit 1 }
Write-Host "Account : $accountId"
Write-Host "Region  : $Region"

$ecrRegistry = "${accountId}.dkr.ecr.${Region}.amazonaws.com"
$imageUri     = "${ecrRegistry}/${RepoName}:${ImageTag}"

# ── ECR repository ───────────────────────────────────────────────────────────
Write-Step "Ensuring ECR repository exists: $RepoName"
$prevPref = $ErrorActionPreference
$ErrorActionPreference = "SilentlyContinue"
aws ecr describe-repositories --repository-names $RepoName --region $Region | Out-Null
$repoMissing = (-not $?)
$ErrorActionPreference = $prevPref

if ($repoMissing) {
    Write-Host "Creating ECR repository..."
    aws ecr create-repository --repository-name $RepoName --region $Region | Out-Null
    if (-not $?) { Write-Error "Failed to create ECR repository."; exit 1 }
    Write-Host "Created: $RepoName"
} else {
    Write-Host "Repository already exists."
}

# ── Docker build ─────────────────────────────────────────────────────────────
Write-Step "Building Docker image (linux/amd64 for App Runner)"
docker build --platform linux/amd64 -t "${RepoName}:${ImageTag}" .
if ($LASTEXITCODE -ne 0) { Write-Error "Docker build failed."; exit 1 }

# ── ECR login + push ─────────────────────────────────────────────────────────
Write-Step "Authenticating to ECR"
$ecrToken = aws ecr get-login-password --region $Region
if (-not $?) { Write-Error "Failed to get ECR login token."; exit 1 }
docker login --username AWS --password $ecrToken $ecrRegistry
if ($LASTEXITCODE -ne 0) { Write-Error "ECR login failed."; exit 1 }
Write-Host "ECR login succeeded."

Write-Step "Tagging and pushing image to ECR"
docker tag "${RepoName}:${ImageTag}" $imageUri
docker push $imageUri
if ($LASTEXITCODE -ne 0) { Write-Error "Docker push failed."; exit 1 }
Write-Host "Pushed: $imageUri"

if ($PushOnly) {
    Write-Host "`nImage pushed. Skipping SAM deploy (-PushOnly was set)." -ForegroundColor Yellow
    exit 0
}

# ── SAM deploy ───────────────────────────────────────────────────────────────
Write-Step "Running SAM deploy"

$samArgs = @(
    "deploy",
    "--stack-name", $StackName,
    "--region", $Region,
    "--capabilities", "CAPABILITY_IAM", "CAPABILITY_NAMED_IAM",
    "--resolve-s3",
    "--parameter-overrides",
        "OpenAIApiKey=$OpenAIApiKey",
        "ImageUri=$imageUri"
)

if ($AgentBaseUrl -ne "") {
    $samArgs += "AgentBaseUrl=$AgentBaseUrl"
}

sam @samArgs
if ($LASTEXITCODE -ne 0) { Write-Error "SAM deploy failed."; exit 1 }

# ── Capture ServiceUrl from stack outputs ────────────────────────────────────
Write-Step "Fetching stack outputs"
$serviceUrl = aws cloudformation describe-stacks `
    --stack-name $StackName `
    --region $Region `
    --query "Stacks[0].Outputs[?OutputKey=='ServiceUrl'].OutputValue" `
    --output text

Write-Host "ServiceUrl: $serviceUrl"

# ── If this was the first deploy, re-deploy with the real AGENT_BASE_URL ─────
if ($AgentBaseUrl -eq "" -and $serviceUrl -ne "") {
    Write-Step "First deploy detected - re-deploying with AgentBaseUrl=$serviceUrl"

    $samArgs += "AgentBaseUrl=$serviceUrl"
    sam @samArgs
    if (-not $?) { Write-Error "SAM re-deploy with AgentBaseUrl failed."; exit 1 }

    Write-Host "`nDeployment complete. Agent is live at: $serviceUrl" -ForegroundColor Green
} else {
    Write-Host "`nDeployment complete. Agent is live at: $serviceUrl" -ForegroundColor Green
}
