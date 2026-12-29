param([switch]$CreateCheckout,[string]$Sku = "HEADSET-01")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$base = "http://127.0.0.1:8000/api/v1"
$model = Invoke-RestMethod -Uri "$base/model"
Write-Host "Trusted local model available: $($model.available); $($model.reason)"
if ($model.metadata) {
    Write-Host "Model: $($model.metadata.model_version) | Training source: $($model.metadata.source)"
    $model.metadata.heldout.PSObject.Properties | ForEach-Object {
        $m = $_.Value
        [pscustomobject]@{Algorithm=$_.Name;Precision=$m.precision;Recall=$m.recall;F1=$m.f1;AveragePrecision=$m.pr_auc_average_precision;FalseAlerts=$m.false_alerts}
    } | Format-Table -AutoSize
}
if ($CreateCheckout) {
    $key = "demo-ml-" + [Guid]::NewGuid().ToString("N")
    $req = @{customer_id="demo-c001";sku=$Sku;quantity=1;idempotency_key=$key} | ConvertTo-Json
    $saga = Invoke-RestMethod -Method Post -Uri "$base/checkouts" -ContentType "application/json" -Body $req
    Write-Host "Created one synthetic checkout: $($saga.saga_id). Normal worker should complete it."
}
Write-Host "Reading measured advisory history. A new model score needs 30+ seconds of probe coverage and a recent finished service attempt."
$rows = (Invoke-RestMethod -Uri "$base/predictions?latest=true").items
if (!$rows) { Write-Host "No observations yet. Start the application with its monitor and retry."; exit 0 }
$rows | Select-Object service,mode,current_probability,threshold,current_warning,observed_warning,is_stale,reason | Format-Table -AutoSize
$rows | ForEach-Object {
    Write-Host "$($_.service): samples=$($_.data_quality.sample_count); events=$($_.data_quality.event_count); source=$($_.data_quality.source)"
}
Write-Host "Predictions are experimental, advisory only; deterministic fallback has no probability."
