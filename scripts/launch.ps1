# Student entry point. Start only this project's existing stores; preserve all data.
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$root = (Get-Location).Path
$url = 'http://127.0.0.1:8000/dashboard/#home'
if (!(Test-Path 'frontend/dist/index.html')) { throw 'Dashboard build is missing. Run scripts/setup-dashboard.ps1 first.' }
if ($CheckOnly) {
    Write-Host 'Launcher files and compiled dashboard are present.'
    exit 0
}

function Test-DataAfterlifeApi {
    try {
        $result = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/' -TimeoutSec 2
        return $result.project -eq 'DataAfterlife'
    } catch { return $false }
}
function Test-ProjectDocker {
    try {
        $null = & docker info --format '{{.ServerVersion}}' 2>$null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
}
function Invoke-ProjectCommand {
    param([string]$Program,[string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed ($LASTEXITCODE). See the error above." }
}

if (Test-DataAfterlifeApi) {
    Write-Host 'DataAfterlife is already running. Opening the home page.'
    Start-Process $url
    exit 0
}
if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop and reopen the launcher.' }
if (!(Test-ProjectDocker)) {
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (!(Test-Path $desktop)) { throw 'Open Docker Desktop, wait for the engine to start, then retry.' }
    Write-Host 'Waiting for Docker Desktop to start...'
    Start-Process -FilePath $desktop -WindowStyle Hidden
    $deadline = (Get-Date).AddMinutes(2)
    do {
        Start-Sleep -Seconds 3
        $running = Test-ProjectDocker
    } until ($running -or (Get-Date) -ge $deadline)
    if (!$running) { throw 'Docker is not ready. Open Docker Desktop and check its engine status.' }
}

$venv = Join-Path $root '.venv\Scripts\python.exe'
$system = $false
if (Test-Path $venv) { $python = $venv }
elseif (Get-Command python -ErrorAction SilentlyContinue) {
    try {
        & python -c "import fastapi, uvicorn, sqlalchemy, psycopg2, alembic, sklearn, joblib, dotenv" 2>$null
        if ($LASTEXITCODE -eq 0) { $python = 'python'; $system = $true }
    } catch { Write-Host 'Python dependencies need setup.' }
}
if (!$python) {
    Write-Host 'First-time setup: installing Python dependencies and initializing the stores.'
    & "$PSScriptRoot\setup.ps1"
    if ($LASTEXITCODE -ne 0) { throw 'First-time setup did not complete.' }
    $python = $venv
} else {
    Write-Host 'Checking existing configuration and starting the four stores...'
    & "$PSScriptRoot\setup.ps1" -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw 'Local configuration check failed.' }
    Invoke-ProjectCommand docker @('compose','up','-d','--wait','--wait-timeout','120')
    Push-Location backend
    try {
        Invoke-ProjectCommand $python @('-m','app.cli','migrate')
        Invoke-ProjectCommand $python @('-m','app.cli','seed')
        Invoke-ProjectCommand $python @('-m','app.cli','health')
    } finally { Pop-Location }
}

Write-Host "Open $url after startup. Keep this window open." -ForegroundColor Cyan
# Open the user's browser only once the project API is responding.
$openBrowser = Start-Job -ArgumentList $url -ScriptBlock {
    param($target)
    for ($i=0; $i -lt 40; $i++) {
        try {
            $check=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/' -TimeoutSec 2
            if ($check.project -eq 'DataAfterlife') { Start-Process $target; break }
        } catch {}
        Start-Sleep -Seconds 2
    }
}
try { & "$root\start.ps1" -UseSystemPython:$system; $result=$LASTEXITCODE }
finally {
    Stop-Job -Job $openBrowser -ErrorAction SilentlyContinue
    Remove-Job -Job $openBrowser -Force -ErrorAction SilentlyContinue
}
exit $result

