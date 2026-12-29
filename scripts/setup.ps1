param([switch]$PrepareOnly, [switch]$SkipInstall)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE." }
}
function New-Password {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
}
if (!(Test-Path .env)) {
    $contents = Get-Content .env.example -Raw
    foreach ($name in @("ORDER", "INVENTORY", "PAYMENT", "CONTROL")) {
        $password = New-Password
        $contents = $contents -replace "(?m)^(${name}_DB_PASSWORD=)\s*$", ('${1}' + $password)
    }
    Set-Content -LiteralPath .env -Value $contents -Encoding ASCII
    Write-Host "Generated local .env with four independent passwords."
} else {
    Write-Host "Preserving existing .env."
}
foreach ($role in @("ADMIN", "OPERATOR", "REVIEWER", "AUDITOR")) {
    $name = "DEMO_" + $role + "_TOKEN"
    $envText = Get-Content -LiteralPath .env -Raw
    if ($envText -match "(?m)^${name}=[ \t]*\r?$") {
        $envText = $envText -replace "(?m)^${name}=[ \t]*(?=\r?$)", ($name + "=" + (New-Password))
        Set-Content -LiteralPath .env -Value $envText -Encoding ASCII -NoNewline
    } elseif ($envText -notmatch "(?m)^${name}=") {
        Add-Content -LiteralPath .env -Value ("`r`n" + $name + "=" + (New-Password)) -Encoding ASCII
    }
}
Write-Host "Checked local role tokens. Existing values preserved."
Invoke-Checked docker @("compose", "config", "--quiet")
if ($PrepareOnly) { Write-Host "Compose configuration validated."; exit 0 }
if (!$SkipInstall) {
    if (!(Test-Path .venv\Scripts\python.exe)) {
        Invoke-Checked python @("-m", "venv", ".venv")
    }
    $python = Join-Path $root ".venv\Scripts\python.exe"
    Invoke-Checked $python @("-m", "pip", "install", "-r", "backend/requirements-lock.txt")
} else { $python = "python" }
Invoke-Checked docker @("info", "--format", "{{.ServerVersion}}")
Invoke-Checked docker @("compose", "up", "-d", "--wait", "--wait-timeout", "120")
Push-Location backend
try {
    Invoke-Checked $python @("-m", "app.cli", "migrate")
    Invoke-Checked $python @("-m", "app.cli", "seed")
    Invoke-Checked $python @("-m", "app.cli", "health")
    $env:DA_INTEGRATION = "1"
    Invoke-Checked $python @("-m", "pytest", "-q")
} finally { Remove-Item Env:DA_INTEGRATION -ErrorAction SilentlyContinue; Pop-Location }
Write-Host "DataAfterlife setup and checks passed. Start the API with .\start.ps1"
