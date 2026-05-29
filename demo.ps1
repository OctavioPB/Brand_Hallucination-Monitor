#Requires -Version 5.1
<#
.SYNOPSIS
    hallucin8 -- one-command demo launcher.

.DESCRIPTION
    1.  Checks prerequisites (Docker, Python 3.12+, Node.js 20+).
    2.  Creates .env.local from .env.example if missing.
    3.  Starts Docker Compose core services (Postgres, Redis, Qdrant, Neo4j, Redpanda).
    4.  Waits for Postgres to be healthy, then runs Alembic migrations.
    5.  Launches FastAPI in a dedicated PowerShell window (port 8000).
    6.  Launches Next.js dashboard in a dedicated PowerShell window (port 3000).
    7.  Seeds AcmeCorp demo data.
    8.  Opens the dashboard in the default browser.

.PARAMETER SkipSeed
    Skip the AcmeCorp demo data seed (use if data already exists).

.EXAMPLE
    .\demo.ps1
    .\demo.ps1 -SkipSeed
#>

param([switch]$SkipSeed)

# ── Config ────────────────────────────────────────────────────────────────────

$RepoRoot      = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$ApiPort       = 8000
$DashPort      = 3000
$DashboardDir  = Join-Path $RepoRoot 'apps\dashboard'
$ApiDir        = Join-Path $RepoRoot 'apps\api'

# ── Helpers ───────────────────────────────────────────────────────────────────

function Write-Step { param([string]$Msg)
    Write-Host ""
    Write-Host "  >> $Msg" -ForegroundColor Cyan
}
function Write-Ok   { param([string]$Msg) Write-Host "  OK  $Msg" -ForegroundColor Green  }
function Write-Warn { param([string]$Msg) Write-Host "  !!  $Msg" -ForegroundColor Yellow }
function Write-Fail { param([string]$Msg) Write-Host "  XX  $Msg" -ForegroundColor Red    }

function Exit-Script {
    param([string]$Reason)
    Write-Fail $Reason
    Read-Host "`n  Press Enter to exit"
    exit 1
}

function Clear-Port {
    param([int]$Port)
    $lines = netstat -ano 2>$null | Where-Object { $_ -match ":$Port\s" }
    foreach ($line in $lines) {
        $parts  = ($line.Trim()) -split '\s+'
        $pidStr = $parts[-1]
        if ($pidStr -match '^\d+$') {
            $pidInt = [int]$pidStr
            if ($pidInt -le 4) { continue }
            try { Stop-Process -Id $pidInt -Force -ErrorAction SilentlyContinue } catch { }
        }
    }
}

function Wait-ForUrl {
    param([string]$Url, [int]$MaxAttempts = 40, [int]$DelaySeconds = 3)
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
            if ($r.StatusCode -lt 400) { return $true }
        } catch { }
        Write-Host "    Waiting... ($i/$MaxAttempts)" -ForegroundColor DarkGray
        Start-Sleep $DelaySeconds
    }
    return $false
}

function Open-Window {
    param([string]$Title, [string]$Command)
    $fullCmd = '$Host.UI.RawUI.WindowTitle = ''' + $Title + '''; ' + $Command
    $bytes   = [System.Text.Encoding]::Unicode.GetBytes($fullCmd)
    $encoded = [Convert]::ToBase64String($bytes)
    Start-Process powershell.exe `
        -ArgumentList "-NoExit", "-EncodedCommand", $encoded `
        -WorkingDirectory $RepoRoot
}

# ── Banner ────────────────────────────────────────────────────────────────────

Set-Location $RepoRoot

Write-Host ""
Write-Host "  ======================================================" -ForegroundColor DarkCyan
Write-Host "     hallucin8  --  Brand Hallucination Monitor         " -ForegroundColor Cyan
Write-Host "  ======================================================" -ForegroundColor DarkCyan
Write-Host ""

# =============================================================================
# STEP 1 -- Prerequisites
# =============================================================================

Write-Step "Checking prerequisites"

# Docker
$dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
if (-not $dockerCmd) {
    Exit-Script "Docker not found. Install Docker Desktop from https://docs.docker.com/desktop/"
}
$dockerInfo = docker info 2>&1
if ($LASTEXITCODE -ne 0) {
    Exit-Script "Docker daemon is not running. Start Docker Desktop and try again."
}
Write-Ok "Docker is running"

# Python
$pythonExe = $null
foreach ($candidate in @(
    (Join-Path $RepoRoot '.venv\Scripts\python.exe'),
    (Join-Path $RepoRoot  'venv\Scripts\python.exe')
)) {
    if (Test-Path $candidate) { $pythonExe = $candidate; break }
}
if (-not $pythonExe) {
    $sys = Get-Command python -ErrorAction SilentlyContinue
    if ($sys) { $pythonExe = $sys.Source }
}
if (-not $pythonExe) {
    Exit-Script "Python not found. Install Python 3.12+ and run: python -m venv .venv"
}
$pyVer = & $pythonExe --version 2>&1
Write-Ok "$pyVer  ->  $pythonExe"

# Node / npm
$npmCmd = Get-Command npm -ErrorAction SilentlyContinue
if (-not $npmCmd) {
    Exit-Script "Node.js / npm not found. Install Node.js 20+ from https://nodejs.org"
}
$nodeVer = node --version 2>&1
Write-Ok "Node $nodeVer"

# =============================================================================
# STEP 2 -- .env.local
# =============================================================================

Write-Step "Environment configuration"

$EnvFile     = Join-Path $RepoRoot '.env.local'
$EnvExample  = Join-Path $RepoRoot '.env.example'

if (-not (Test-Path $EnvFile)) {
    if (Test-Path $EnvExample) {
        Copy-Item $EnvExample $EnvFile
        Write-Warn ".env.local not found -- copied from .env.example"
        Write-Warn "Set OPENAI_API_KEY in .env.local to enable LLM probing."
        Write-Warn "Demo data (seeded below) works without it."
    } else {
        Exit-Script ".env.example missing from $RepoRoot"
    }
}

$loaded = 0
Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line -match '^\s*#') { return }
    if ($line -match '^([^=]+)=(.*)$') {
        $k = $matches[1].Trim()
        $v = $matches[2].Trim() -replace '\s+#.*$', '' -replace '^[''"]|[''"]$', ''
        [System.Environment]::SetEnvironmentVariable($k, $v, 'Process')
        $loaded++
    }
}
Write-Ok "$loaded variables loaded from .env.local"

# =============================================================================
# STEP 3 -- Clear ports
# =============================================================================

Write-Step "Clearing ports $ApiPort and $DashPort"
Clear-Port $ApiPort
Clear-Port $DashPort
Write-Ok "Ports cleared"

# =============================================================================
# STEP 4 -- Docker Compose (core services)
# =============================================================================

Write-Step "Starting infrastructure (Postgres, Redis, Qdrant, Neo4j, Redpanda)"

docker compose up -d --remove-orphans 2>&1 | Where-Object { $_ -match '(Started|Running|Created|healthy|error)' } | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }

if ($LASTEXITCODE -ne 0) {
    Exit-Script "docker compose up failed. Check Docker logs: docker compose logs"
}
Write-Ok "Docker services started"

# Wait for Postgres to be healthy (migrations need it)
Write-Step "Waiting for Postgres to be healthy"
$pgReady = $false
for ($i = 1; $i -le 30; $i++) {
    $health = docker inspect --format='{{.State.Health.Status}}' hallucin8-postgres 2>&1
    if ($health -eq "healthy") { $pgReady = $true; break }
    Write-Host "    Postgres not ready yet ($i/30)..." -ForegroundColor DarkGray
    Start-Sleep 3
}
if (-not $pgReady) {
    Exit-Script "Postgres did not become healthy in time. Run: docker compose logs postgres"
}
Write-Ok "Postgres is healthy"

# =============================================================================
# STEP 5 -- Python dependencies
# =============================================================================

Write-Step "Installing Python dependencies"

$uvicornCheck = & $pythonExe -c "import uvicorn" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "    Running: pip install -e .[dev]" -ForegroundColor DarkGray
    & $pythonExe -m pip install -e ".[dev]" --quiet
    if ($LASTEXITCODE -ne 0) {
        Exit-Script "pip install failed. Check pyproject.toml and your Python environment."
    }
    Write-Ok "Dependencies installed"
} else {
    Write-Ok "Python dependencies already installed"
}

# =============================================================================
# STEP 6 -- Alembic migrations
# =============================================================================

Write-Step "Running database migrations"

Push-Location $ApiDir
& $pythonExe -m alembic upgrade head 2>&1 | ForEach-Object {
    if ($_ -match '(Running|INFO|upgrade|head)') {
        Write-Host "    $_" -ForegroundColor DarkGray
    }
}
$migrationExit = $LASTEXITCODE
Pop-Location

if ($migrationExit -ne 0) {
    Exit-Script "Alembic migrations failed. Check DATABASE_URL in .env.local and re-run."
}
Write-Ok "Migrations applied"

# =============================================================================
# STEP 7 -- Launch FastAPI
# =============================================================================

Write-Step "Launching FastAPI (port $ApiPort)"

$apiCmd = 'Set-Location ''' + $RepoRoot + '''; & ''' + $pythonExe + ''' -m uvicorn apps.api.main:app --reload --port ' + $ApiPort

Open-Window "hallucin8 API :$ApiPort" $apiCmd
Write-Ok "FastAPI window opened"

# =============================================================================
# STEP 8 -- Node dependencies + Launch Next.js
# =============================================================================

Write-Step "Checking Node.js dependencies"

$nodeModules = Join-Path $DashboardDir 'node_modules'
if (-not (Test-Path $nodeModules)) {
    Write-Host "    Running: npm install" -ForegroundColor DarkGray
    Push-Location $DashboardDir
    npm install --silent 2>&1 | Out-Null
    $npmExit = $LASTEXITCODE
    Pop-Location
    if ($npmExit -ne 0) {
        Exit-Script "npm install failed in $DashboardDir"
    }
    Write-Ok "Node.js dependencies installed"
} else {
    Write-Ok "node_modules already present"
}

Write-Step "Launching Next.js dashboard (port $DashPort)"

$dashCmd = 'Set-Location ''' + $DashboardDir + '''; npm run dev'
Open-Window "hallucin8 Dashboard :$DashPort" $dashCmd
Write-Ok "Dashboard window opened"

# =============================================================================
# STEP 9 -- Wait for API, seed demo data
# =============================================================================

Write-Step "Waiting for API to respond at http://localhost:$ApiPort/health"

$apiReady = Wait-ForUrl "http://localhost:$ApiPort/health" -MaxAttempts 40 -DelaySeconds 3
if (-not $apiReady) {
    Write-Warn "API did not respond after 2 minutes -- check the API window for errors."
} else {
    Write-Ok "API is up"
}

if (-not $SkipSeed) {
    Write-Step "Seeding AcmeCorp demo data"
    try {
        $seed = Invoke-RestMethod -Uri "http://localhost:$ApiPort/api/v1/onboarding/demo/seed" `
            -Method POST -ErrorAction Stop
        $orgId = if ($seed.org_id) { $seed.org_id } else { 'acmecorp' }
        Write-Ok "Demo data seeded (org: $orgId)"
    } catch {
        Write-Warn "Seed request failed -- demo org may already exist, which is fine."
    }
} else {
    Write-Ok "Skipping seed (-SkipSeed flag set)"
}

# =============================================================================
# STEP 10 -- Wait for dashboard, open browser
# =============================================================================

Write-Step "Waiting for dashboard at http://localhost:$DashPort"

$dashReady = Wait-ForUrl "http://localhost:$DashPort" -MaxAttempts 30 -DelaySeconds 3
if ($dashReady) {
    Write-Ok "Dashboard is up"
} else {
    Write-Warn "Dashboard did not respond in time -- opening browser anyway"
}

Start-Process "http://localhost:$DashPort"
Write-Ok "Browser opened"

# =============================================================================
# Summary
# =============================================================================

$div = "  " + ("-" * 58)

Write-Host ""
Write-Host $div -ForegroundColor DarkGray
Write-Host ("  {0,-34} {1}" -f "Service", "URL") -ForegroundColor White
Write-Host $div -ForegroundColor DarkGray
Write-Host ("  {0,-34} {1}" -f "Dashboard",         "http://localhost:$DashPort")        -ForegroundColor Green
Write-Host ("  {0,-34} {1}" -f "API",                "http://localhost:$ApiPort")         -ForegroundColor Green
Write-Host ("  {0,-34} {1}" -f "API docs (Swagger)", "http://localhost:$ApiPort/api/docs") -ForegroundColor Cyan
Write-Host ("  {0,-34} {1}" -f "Redpanda Console",   "http://localhost:8080")             -ForegroundColor DarkGray
Write-Host ("  {0,-34} {1}" -f "Qdrant UI",          "http://localhost:6333/dashboard")   -ForegroundColor DarkGray
Write-Host ("  {0,-34} {1}" -f "Neo4j Browser",      "http://localhost:7474")             -ForegroundColor DarkGray
Write-Host $div -ForegroundColor DarkGray
Write-Host ""
Write-Host "  Stop services:  docker compose down" -ForegroundColor Gray
Write-Host "  Skip re-seed:   .\demo.ps1 -SkipSeed" -ForegroundColor Gray
Write-Host ""
