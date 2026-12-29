param(
    [ValidateRange(1,30)][int]$Repeats = 2,
    [ValidateRange(0,2147483647)][int]$Seed = 42,
    [ValidateSet(0,40)][int]$WarmupSeconds = 0,
    [switch]$UseSystemPython,
    [switch]$KeepVolumes,
    [switch]$Quick
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = if ($UseSystemPython -or !(Test-Path (Join-Path $root ".venv\Scripts\python.exe"))) { "python" } else { Join-Path $root ".venv\Scripts\python.exe" }
$cliArgs = @("-m","app.experiments.cli","--repeats","$Repeats","--seed","$Seed","--warmup","$WarmupSeconds")
if ($Quick) { $cliArgs += @("--strategies","fixed_retry","fixed_saga","proposed","--scenarios","F2","F6","F7","F8") }
if ($KeepVolumes) { $cliArgs += "--keep-volumes" }
Push-Location (Join-Path $root "backend")
try {
    & $python @cliArgs
    if ($LASTEXITCODE -ne 0) { throw "Benchmark did not complete. Check progress and partial reports." }
} finally { Pop-Location }
Write-Host "Open DataAfterlife > Research experiments to see measured results."
