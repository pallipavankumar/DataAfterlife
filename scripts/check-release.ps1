param([switch]$UseSystemPython, [switch]$Live)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = if ($UseSystemPython -or !(Test-Path (Join-Path $root ".venv\Scripts\python.exe"))) { "python" } else { Join-Path $root ".venv\Scripts\python.exe" }
$arguments = @("-m","app.release")
if ($Live) { $arguments += "--live" }
Push-Location (Join-Path $root "backend")
try {
    & $python @arguments
    if ($LASTEXITCODE -ne 0) { throw "One or more evidence checks require review. No databases or report files were changed." }
} finally { Pop-Location }
Write-Host "Release evidence checks passed. A pilot does not establish research superiority." -ForegroundColor Green
