# No Docker required: starts the real uploaded-data recovery database.
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$root = (Get-Location).Path
$url = 'http://127.0.0.1:8000/dashboard/#home'
if (!(Test-Path 'frontend/dist/index.html')) { throw 'Build the dashboard using scripts/setup-dashboard.ps1.' }
$venv = Join-Path $root '.venv\Scripts\python.exe'
$system = $false
if (Test-Path $venv) { $python = $venv }
elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $python = 'python'
    $system = $true
} else { throw 'Install Python 3.11 or newer and retry.' }
& $python -c "import fastapi, uvicorn, sqlalchemy, psycopg2, sklearn, joblib, dotenv" 2>$null
if ($LASTEXITCODE -ne 0) {
    if ($CheckOnly) { throw 'Python dependencies are not installed.' }
    if (!(Test-Path $venv)) {
        & python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
    }
    & $venv -m pip install -r backend/requirements-lock.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    $python = $venv
    $system = $false
}
if ($CheckOnly) { Write-Host 'Student recovery launcher ready.'; exit 0 }
function Test-Api {
    try { (Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health/live' -TimeoutSec 2).status -eq 'alive' } catch { $false }
}
if (Test-Api) {
    Start-Process $url
    exit 0
}
Write-Host 'Starting the local SQLite recovery workspace. Docker is not needed.' -ForegroundColor Cyan
$openBrowser = Start-Job -ArgumentList $url -ScriptBlock {
    param($target)
    for ($i=0; $i -lt 40; $i++) {
        try {
            if ((Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health/live' -TimeoutSec 2).status -eq 'alive') {
                Start-Process $target; break
            }
        } catch {}
        Start-Sleep -Seconds 2
    }
}
try { & "$root\start.ps1" -UseSystemPython:$system -ApiOnly; $result=$LASTEXITCODE }
finally {
    Stop-Job -Job $openBrowser -ErrorAction SilentlyContinue
    Remove-Job -Job $openBrowser -Force -ErrorAction SilentlyContinue
}
exit $result
