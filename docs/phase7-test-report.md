# Phase 7 test and evaluation report — Predictive failure warnings

Version 0.7.0 | 22 December 2026.
Phase 6 accepted per user confirmation; no exact terminal transcript supplied.

## Dataset (actual generated artifacts)

Seed 42, 100 independent chronologically separated synthetic runs, 100 checkouts per run.

| Artifact | Rows |
|---|---:|
| transactions.csv | 10,000 |
| events.csv | 48,638 |
| faults.csv | 1,003 |
| probes.csv | 39,695 |
| telemetry_windows.csv | 19,200 |
| positive windows | 2,747 |

Dataset SHA-256 of canonical file hashes: 7ceb77d4ec5c4d41b2e3889bba7ea59e73d352e47b53ee4a6167c9d037644651.
Files in datasets/generated; manifest stores per-file checksums, group IDs, feature
contract, missingness and label counts. No live customer/payment data was used.
The synthetic workload is a controlled stochastic approximation, not a validated
production workload. No recovery experiment comparison has been claimed yet.

## Actual held-out test (not training/validation)

Training/validation/test run groups: 70/15/15 (13,440/2,880/2,880 windows).
Eligible model windows: 13,419 / 2,880 / 2,880. The test contains 427 positive
windows (14.83% prevalence). Each feature window uses only the preceding 60s;
label is a new fault onset in the following 30s. Missing values use train-fitted
median and explicit missingness indicators. No run or overlapping interval crosses
splits. Model depth and decision threshold selected on validation only.

| Metric | Random Forest | Error-rate threshold |
|---|---:|---:|
| Threshold (validation selected) | 0.45 | 0.05 |
| Precision | 15.62% | 17.59% |
| Recall | 70.02% | 59.72% |
| F1 | 0.2554 | 0.2717 |
| PR-AUC (average precision) | 0.1933 | 0.1582 |
| TN / FP / FN / TP | 838 / 1615 / 128 / 299 | 1258 / 1195 / 172 / 255 |
| False alerts / 100 eligible windows | 56.08 | 41.49 |
| Forecastable onsets detected (within 30s before onset) | 114 / 144 | 97 / 144 |
| Median lead among detected onsets | 25s | 25s |

Model rf-85e5f50633cb0a9e. Forest has better recall and average precision but
**worse F1 and high false-alarm burden** versus the threshold baseline. It is
not production-ready or a calibrated probability model. Ten test onsets had
no eligible forecast window; lead-time denominator is disclosed. The actual
held-out predictions, model, feature importance and full JSON metrics are in
artifacts/ml. Feature importance is descriptive, not causal evidence.

## Observed checks

| Check | Result |
|---|---|
| Full CPU offline test suite | 108 passed, 36 integration cases skipped (9.64s) |
| New Phase 7 offline tests | 13 passed |
| New real PostgreSQL tests | 2 collected; pending user run |
| Real integration acceptance | Expected 144 tests, not yet observed |
| Control migration | control_0006; business heads unchanged |

The new real-store tests persist actual local health probes/completed attempt
windows, assert deterministic fallback with no invented probability and unchanged
saga/job state, then exercise real inference with a separately trained test
artifact and explicitly time-stamped historical probe fixtures. Test-only records
are cleaned up. The live monitor never calls service commands, changes risk
policy, automatically approves a plan, or triggers compensation.

## Runtime / limitations

- Monitor collects every 10s by default. A window needs at least three successful
  probe observations (observed ready or unavailable), 30s coverage, a recent
  probe and one finished attempt. High-load silence is not proof of failure.
- Missing, incompatible, corrupted or >30-day-old trusted local artifacts, policy
  horizon mismatch, inference failure or insufficient telemetry trigger a
  deterministic observed-rule detector. Fallback probability is NULL. Recorded
  history older than 30s is labelled stale and current probability/warning null.
- Current observed service availability/error thresholds are distinct from a
  forecast. Warnings are advisory and never bypass the recovery safety gates.
  Local synthetic features approximate pressure and queues; distribution shift
  to real workloads is expected. Do not use the model for production decisions.
- Joblib is used only for locally generated trusted artifacts with file checksum
  checked against manifest; a digest is not authentication against a malicious
  local artifact writer. Do not load untrusted model files.
- Training and monitoring are CPU-only. Model retraining is an explicit local
  CLI activity; no automatic production model promotion or calibration.

## Reproduce

```powershell
cd D:\IDB\backend
python -m app.prediction.train --seed 42 --runs 100 --checkouts 100
# or use verified existing dataset:
python -m app.prediction.train --reuse-data --seed 42
```

Stop app/worker/monitor before acceptance: in D:\IDB run
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall.


**Acceptance update:** The user confirmed Phase 7 passed. Full terminal transcript not provided to this agent.
