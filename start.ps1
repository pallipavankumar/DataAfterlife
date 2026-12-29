param([switch]$Setup, [switch]$UseSystemPython, [switch]$ApiOnly, [switch]$NoMonitor)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ($Setup) {
    & "$PSScriptRoot\scripts\setup.ps1" -SkipInstall:$UseSystemPython
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$python = if ($UseSystemPython) { "python" } else { Join-Path $PSScriptRoot ".venv\Scripts\python.exe" }
if (!$UseSystemPython -and !(Test-Path $python)) {
    throw "Run .\start.ps1 -Setup to install dependencies and initialize stores."
}
$root = $PSScriptRoot
Set-Location backend
$worker = $null
$monitor = $null
try {
    if (!$ApiOnly) {
        $pythonPath = if ($UseSystemPython) { (Get-Command python).Source } else { $python }
        $logDir = Join-Path $root "artifacts"
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        $worker = Start-Process -FilePath $pythonPath -ArgumentList @("-m", "app.worker") -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir "worker.log") -RedirectStandardError (Join-Path $logDir "worker-error.log")
        Write-Host "Durable worker started (PID $($worker.Id)). Logs: artifacts\worker.log"
        if (!$NoMonitor) {
            $monitor = Start-Process -FilePath $pythonPath -ArgumentList @("-m", "app.monitor") -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDir "monitor.log") -RedirectStandardError (Join-Path $logDir "monitor-error.log")
            Write-Host "Advisory monitor started (PID $($monitor.Id)). Logs: artifacts\monitor.log"
        }
    }
    if (Test-Path (Join-Path $root "frontend/dist/index.html")) {
        Write-Host "Recovery command center: http://127.0.0.1:8000/dashboard/" -ForegroundColor Cyan
    } else {
        Write-Warning "Dashboard not built. Run scripts/setup-dashboard.ps1 and restart the API."
    }
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    $code = $LASTEXITCODE
} finally {
    if ($null -ne $monitor -and !$monitor.HasExited) { Stop-Process -InputObject $monitor -ErrorAction SilentlyContinue }
    if ($null -ne $worker -and !$worker.HasExited) { Stop-Process -InputObject $worker -ErrorAction SilentlyContinue }
}
exit $code
