param(
    [ValidateSet("F1","F2","F3","F4","F5","F7")][string]$Scenario = "F2",
    [string]$Sku = "PHONE-01",
    [ValidateRange(1,3)][int]$Count = 1,
    [ValidateRange(5,90)][int]$WaitSeconds = 45
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$base = "http://127.0.0.1:8000/api/v1"
$line = Get-Content -LiteralPath (Join-Path $root ".env") | Where-Object { $_ -match '^DEMO_ADMIN_TOKEN=' } | Select-Object -First 1
if (!$line) { throw "Run scripts/setup.ps1 first to create the local demo admin token." }
$token = $line.Substring("DEMO_ADMIN_TOKEN=".Length).Trim()
if (!$token) { throw "Demo admin token is blank. Run setup again." }
$key = "demo-" + $Scenario + "-" + ([Guid]::NewGuid().ToString("N"))
$faultBody = @{idempotency_key=$key;scenario=$Scenario;count=$Count;ttl_s=120} | ConvertTo-Json
$fault = Invoke-RestMethod -Method Post -Uri "$base/admin/faults" -Headers @{"X-Admin-Token"=$token} -ContentType "application/json" -Body $faultBody
Write-Host "Armed $($fault.scenario): $($fault.mode) at $($fault.step_name)"
$checkoutBody = @{customer_id="demo-c001";sku=$Sku;quantity=1;idempotency_key=$key} | ConvertTo-Json
$checkout = Invoke-RestMethod -Method Post -Uri "$base/checkouts" -ContentType "application/json" -Body $checkoutBody
$saga = $checkout.saga_id
Write-Host "Accepted durable saga: $saga"
if ($Scenario -eq "F7") {
    Write-Host "F7 deliberately exits the worker after the mock payment commits. Restart the worker after lease expiry."
    Write-Host "Run: cd D:\IDB\backend; python -m app.worker --once --saga-id $saga"
}
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$previous = ""
do {
    $detail = Invoke-RestMethod -Uri "$base/sagas/$saga"
    $status = "$($detail.state) / $($detail.current_step)"
    if ($status -ne $previous) { Write-Host $status; $previous = $status }
    if ($detail.state -in @("COMPLETED","MANUAL_REQUIRED","COMPENSATED","FAILED")) { break }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
$detail | ConvertTo-Json -Depth 8
$timeline = Invoke-RestMethod -Uri "$base/sagas/$saga/timeline"
$timeline.events | Select-Object observed_at,service,operation,outcome,error_code | Format-Table -AutoSize
if ($detail.incident_id) {
    $incident = Invoke-RestMethod -Uri "$base/incidents/$($detail.incident_id)"
    $incident | ConvertTo-Json -Depth 8
    if ($null -ne $incident.risk_score) {
        Write-Host "Business risk: $($incident.risk_score)/100 — $($incident.risk_tier); policy: $($incident.risk_policy_version)"
        Write-Host ("Dependencies: " + ($incident.dependency_analysis.topological_order -join " -> "))
        Write-Host ("Affected steps: " + ($incident.affected_steps -join ", "))
        $risk = $incident.risk_factors
        $factorRows = foreach ($name in @("amount", "sla", "impact", "dependency", "uncertainty")) {
            [pscustomobject]@{Factor=$name;Normalized=$risk.factors.$name;Weight=$risk.weights.$name;Points=$risk.contributions.$name}
        }
        $factorRows | Format-Table -AutoSize
    }
}
Write-Host "Demo uses one synthetic checkout. Pending orders may hold stock; completed orders commit it. No money moved."
