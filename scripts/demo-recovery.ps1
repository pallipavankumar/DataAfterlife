param(
    [switch]$UseSystemPython,
    [ValidateSet("F6","F8")][string]$Scenario = "F6",
    [string]$Sku = "PHONE-01"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$base = "http://127.0.0.1:8000/api/v1"
$python = if ($UseSystemPython) { "python" } else { Join-Path $root ".venv\Scripts\python.exe" }
$line = Get-Content -LiteralPath (Join-Path $root ".env") | Where-Object { $_ -match '^DEMO_ADMIN_TOKEN=' } | Select-Object -First 1
if (!$line) { throw "Run setup first." }
$token = $line.Substring("DEMO_ADMIN_TOKEN=".Length).Trim()
if (!$token) { throw "Demo admin token is blank." }
$headers = @{"X-Admin-Token"=$token}
$health = Invoke-RestMethod -Uri "$base/health"
if (!$health.ready) { throw "All stores must be ready." }
Write-Host "Use API-only startup; creates one synthetic checkout and executes the approved mock compensation."
$key = "demo-execution-" + $Scenario + "-" + ([Guid]::NewGuid().ToString("N"))
$fault = Invoke-RestMethod -Method Post -Uri "$base/admin/faults" -Headers $headers -ContentType "application/json" -Body (@{idempotency_key=$key;scenario=$Scenario;count=1;ttl_s=120} | ConvertTo-Json)
$checkout = Invoke-RestMethod -Method Post -Uri "$base/checkouts" -ContentType "application/json" -Body (@{customer_id="demo-c001";sku=$Sku;quantity=1;idempotency_key=$key} | ConvertTo-Json)
$saga = $checkout.saga_id
function Invoke-OneWorker {
    Push-Location (Join-Path $root "backend")
    try {
        & $python -m app.worker --once --saga-id $saga --lease-seconds 5 | Out-Host
        return $LASTEXITCODE
    } finally { Pop-Location }
}
$exitCode = Invoke-OneWorker
if ($exitCode -ne 0) { throw "Initial worker exited with code $exitCode." }
$detail = Invoke-RestMethod -Uri "$base/sagas/$saga"
if ($detail.state -ne "MANUAL_REQUIRED" -or !$detail.incident_id) { throw "Expected confirmation failure; check stock and API-only startup." }
$iid = $detail.incident_id
$batch = Invoke-RestMethod -Method Post -Uri "$base/incidents/$iid/simulate" -Headers $headers
$batch.candidates | Select-Object plan_type,status,score,@{n="projected";e={$_.simulation_result.projected_state}} | Format-Table -AutoSize
$plan = $batch.candidates | Where-Object { $_.plan_type -eq "COMPENSATE" -and $_.status -in @("SELECTED","ELIGIBLE") } | Select-Object -First 1
if (!$batch.fresh -or !$plan) { throw "No fresh safe compensation candidate. Inspect the incident." }
$approval = @{plan_id=$plan.plan_id;expected_snapshot_version=$batch.snapshot_hash} | ConvertTo-Json
$run = Invoke-RestMethod -Method Post -Uri "$base/incidents/$iid/execute" -Headers $headers -ContentType "application/json" -Body $approval
Write-Host "Queued run: $($run.run_id)"
$exitCode = Invoke-OneWorker
if ($exitCode -eq 75 -and $Scenario -eq "F8") {
    $run = Invoke-RestMethod -Uri "$base/recovery-runs/$($run.run_id)" -Headers $headers
    $run.actions | Select-Object action_type,state,attempts | Format-Table -AutoSize
    Write-Host "Actual mock refund committed before ACK; waiting for lease expiry and restarting worker."
    Start-Sleep -Milliseconds 5300
    $exitCode = Invoke-OneWorker
}
if ($exitCode -ne 0) { throw "Recovery worker exited with code $exitCode. Inspect the run." }
$run = Invoke-RestMethod -Uri "$base/recovery-runs/$($run.run_id)" -Headers $headers
$run.actions | Select-Object ordinal,action_type,target_service,state,attempts | Format-Table -AutoSize
$run.verification | ConvertTo-Json -Depth 6
$detail = Invoke-RestMethod -Uri "$base/sagas/$saga"
Write-Host "Saga: $saga | Run: $($run.state) | Live saga: $($detail.state)"
if ($run.state -ne "VERIFIED" -or $detail.state -ne "COMPENSATED" -or $run.verification.result -ne "PASS") {
    throw "Recovery did not achieve verified compensation. Inspect the run and incident."
}
Write-Host "Verified mock capture/refund net zero, cancelled order and reversed stock. No real money moved."
