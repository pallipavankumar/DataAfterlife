param([switch]$Install)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path (Split-Path -Parent $PSScriptRoot) "frontend")
if (!(Get-Command node -ErrorAction SilentlyContinue)) { throw "Install Node.js 22.12+ to rebuild the dashboard." }
if ($Install -or !(Test-Path node_modules\vite\bin\vite.js)) {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "Dashboard dependency installation failed." }
}
npm test
if ($LASTEXITCODE -ne 0) { throw "Dashboard tests failed." }
npm run build
if ($LASTEXITCODE -ne 0) { throw "Dashboard build failed." }
Write-Host "Dashboard tests and production build passed. Restart the API and open http://127.0.0.1:8000/dashboard/"
