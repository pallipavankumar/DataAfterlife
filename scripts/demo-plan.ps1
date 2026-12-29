param(
    [switch]$UseSystemPython,
    [ValidateSet("F1","F2")][string]$Scenario = "F2",
    [string]$Sku = "PHONE-01"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$base = "http://127.0.0.1:8000/api/v1"
$python = if ($UseSystemPython) { "python" } else { Join-Path $root ".venv\Scripts\python.exe" }
$line = Get-Content -LiteralPath (Join-Path $root ".env") | Where-Object { $_ -match '^DEMO_ADMIN_TOKEN=' } | Select-Object -First 1
if (!$line) { throw "Run setup first to create the local demo token." }
$token = $line.Substring("DEMO_ADMIN_TOKEN=".Length).Trim()
if (!$token) { throw "Demo admin token is blank." }
$headers = @{"X-Admin-Token"=$token}
$health = Invoke-RestMethod -Uri "$base/health"
if (!$health.ready) { throw "All four demo databases must be ready." }
Write-Host "Run with API-only startup; no general background worker. Creates one synthetic checkout."
$key = "demo-plan-" + $Scenario + "-" + ([Guid]::NewGuid().ToString("N"))
$fault = Invoke-RestMethod -Method Post -Uri "$base/admin/faults" -Headers $headers -ContentType "application/json" -Body (@{idempotency_key=$key;scenario=$Scenario;count=1;ttl_s=120} | ConvertTo-Json)
$checkout = Invoke-RestMethod -Method Post -Uri "$base/checkouts" -ContentType "application/json" -Body (@{customer_id="demo-c001";sku=$Sku;quantity=1;idempotency_key=$key} | ConvertTo-Json)
$saga = $checkout.saga_id
Write-Host "Saga: $saga | $($fault.scenario) at $($fault.step_name)"
Push-Location (Join-Path $root "backend")
try {
    & $python -m app.worker --once --saga-id $saga
    if ($LASTEXITCODE -ne 0) { throw "One-shot worker failed with code $LASTEXITCODE." }
} finally { Pop-Location }
$detail = Invoke-RestMethod -Uri "$base/sagas/$saga"
if ($detail.state -ne "WAITING" -or !$detail.incident_id) { throw "Expected a paused incident. Stop general workers and verify the selected SKU has stock." }
$batch = Invoke-RestMethod -Method Post -Uri "$base/incidents/$($detail.incident_id)/simulate" -Headers $headers
Write-Host "Simulation: $($batch.simulation_id) | Fresh: $($batch.fresh) | Advisory only: $($batch.advisory_only)"
Write-Host "Policy: $($batch.policy_version) | Snapshot: $($batch.snapshot_hash)"
$batch.candidates | ForEach-Object {
    [pscustomobject]@{
        Plan=$_.plan_type
        Status=$_.status
        Score=$_.score
        ProjectedState=$_.simulation_result.projected_state
        NetPaise=$_.simulation_result.net_payment_minor
    }
} | Format-Table -AutoSize
foreach ($plan in $batch.candidates) {
    Write-Host $plan.plan_type
    if ($plan.action_list.Count -gt 0) { Write-Host ("  " + (($plan.action_list | ForEach-Object { $_.action }) -join " -> ")) }
    foreach ($reason in $plan.reason.reasons) { Write-Host ("  " + $reason.code + ": " + $reason.message) }
}
Write-Host $batch.recommendation_note
Write-Host "No live compensation occurred. To finish normal forward recovery promptly:"
Write-Host "cd $root\backend; python -m app.worker --once --saga-id $saga"
