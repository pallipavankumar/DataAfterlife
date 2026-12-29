# Phase 9 - Research experiment protocol

## Run the experiment

Start Docker Desktop and ensure its local Linux engine is accessible in PowerShell. Use the
normal Phase 8 dashboard and a separate PowerShell window for experiment execution.

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\run-experiments.ps1 -UseSystemPython -Quick -Repeats 1
```

This quick smoke run selects F2/F6/F7/F8, three strategies, and one repeat: 12 affected cases
plus three healthy controls. It checks the execution/export workflow, not scientific significance.
After the smoke run passes, run all eight failures and seven strategies:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-experiments.ps1 -UseSystemPython -Repeats 2
```

This is a pilot (112 affected + 14 healthy). The paper-oriented configuration is:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-experiments.ps1 -UseSystemPython -Repeats 30 -Seed 42 -WarmupSeconds 40
```

A full configuration has 1,680 affected + 210 healthy cases. It can take several hours;
40 seconds of warmup alone across 210 strategy/repeat batches is 140 minutes. Only
start it after the smoke run succeeds. Omit -UseSystemPython to use the installed venv
when available. Do not run simultaneous benchmark commands (reserved ports 56431-56434).

## Isolation and pairing

A new UUID-named Docker Compose project, network, four PostgreSQL containers, four volumes,
distinct randomly generated credentials and distinct loopback ports separate research data
from the normal dashboard. The CLI checks the local Docker socket, disjoint demo ports,
DB readiness, fixed initial policy and empty sagas. It does not reset the demo. Each trial gets
a unique synthetic SKU and 20 starting units. The seed determines failure ordering, bounded
failure counts, quantity and price; a case ID matches exactly across arms. Each repeat has
one healthy checkout and the same affected workload for every strategy. Arm order is
seeded and randomized by repeat, with one scheduler processing each batch. Each case
receives an initial forward dispatch before competing recovery tasks are scheduled.

The project name and workload SHA-256, code hash, model/version hash where available,
policy, hardware/software environment, configuration and randomized strategy order are
recorded. Completed batches are journaled in the isolated control store and exported.
The CLI tears down only its generated benchmark project and its synthetic volumes when
finished, including on an ordinary exception. -KeepVolumes preserves those volumes.
An externally terminated process may leave its isolated containers behind; inspect the
printed project name and Docker Desktop before manual cleanup. Never prune the normal
demo volumes. Existing host workloads may affect timing, so keep conditions consistent.

## Comparators

| Strategy | Recovery selection | Queue order | Prediction |
|---|---|---|---|
| B1 Fixed retry | Bounded forward retry/reconciliation; no recovery plan | FIFO | Off |
| B2 Fixed saga | Compensate when an eligible fresh terminal compensation exists; otherwise bounded worker | FIFO | Off |
| P DataAfterlife | Highest-ranked eligible terminal recovery plan | Risk + aging | Advisory |
| P minus predictor | Same ranked selection | Risk + aging | Off |
| P minus risk priority | Same ranked selection | FIFO | Advisory |
| P minus graph impact | Same ranked selection | Risk with conservative full-workflow dependency contribution | Advisory |
| P minus plan ranking | Fixed reconcile, resume, compensate preference among eligible plans | Risk + aging | Advisory |

All comparators retain the authoritative safety verifier, receipt reconciliation, leases,
fencing, retry limits, and manual fallback. B2 shares the safety simulation rather than
approximating an unsafe saga baseline. The graph ablation changes the dependency
contribution in queue priority, not the safety/verification graph. The no-ranking arm
still projects candidate safety and cost; it tests selection rather than removing simulation.
For clean comparisons, all simulation arms use the same conservative default historical
estimates, rather than estimates learned from an earlier arm. These are operational-policy
comparisons within the same implementation, not independent third-party systems.

Prediction consumes only actual prior completed-attempt and probe observations within
the isolated batch; it may shorten idle polling from 500 ms to 100 ms when warning.
It never bypasses safety, rejects orders, or changes a plan. Insufficient coverage or
model unavailability yields an explicit fallback/unscored mode. Warmup is identical
across arms, with model coverage reported; even after warming up there may be too few
completed attempts for a usable model score. Offline held-out synthetic model metrics
remain in Phase 7; do not interpret these operational samples as labeled forecasting
accuracy or claim predictive benefit if model coverage or warnings are absent.

## Measurement and exports

- Verified recovery: persisted terminal COMPLETED or COMPENSATED, authoritative stored
  PASS plus independent semantic verification against actual stores, zero observed extra
  logical effects, resolved incident and observed injected fault. Unverified cases remain
  in the affected denominator. H0 controls are summarized separately.
- Detection duration: incident detection minus recorded fault onset. Recovery duration:
  incident resolution minus detection, verified cases only. Missing values stay unknown;
  compare duration alongside verification rate and matching sample sizes.
- Measure extra logical domain effects (without counting duplicate journal representations),
  mock-refunded minor currency units, cancellation, stock hold duration, attempts,
  simulation decision time, approval time, healthy checkout p95 and unresolved/manual rates.
- Business disruption is a normalized illustrative index, not actual financial loss:
  0.5 x cancellation or unverified + 0.3 x min(1, refund / amount)
  + 0.2 x min(1, stock-hold milliseconds / 60,000). Record all underlying observations.
- Single-scenario rates use Wilson 95% intervals; combined rates use 1,000 seeded bootstrap
  draws resampling whole repeat clusters, as scenarios share a scheduler. A one-repeat
  combined interval is unavailable. Small-sample or degenerate intervals are not proof
  of significance. Paired differences match case ID and compare durations only if both
  arms verified. No claim of statistical significance or superiority is automatic.
- A batch has a 75-second recovery scheduling budget after initial dispatch. F7/F8 are
  durable commit-point interruptions: the controller creates a new worker identity and
  waits for the actual three-second lease. They are not OS process-kill benchmarks;
  the separate Phase 6 integration tests cover process restart. All failures are controlled
  scenarios, not real infrastructure outages.

Open http://127.0.0.1:8000/dashboard/#research after restarting the API to load Phase 9.
Select an experiment and scenario; inspect rates, durations, uncertainty, paired outcomes,
raw cases, observation modes, manifest and limitations. The page only reads local report
files; it does not run faults or reset data. Reports are written after completed batches:
artifacts/experiments/<experiment UUID>/report.json, cases.csv, strategies.csv,
scenarios.csv, paired.csv, plots.html. Partial reports identify incomplete batches;
only completed measured batches are included. The CSV/HTML files can be imported into a
research report after validation.

## Acceptance

Validate all normal database integration tests, a completed quick benchmark with 15
measured cases across 3 batches, observed F2/F6/F7/F8 faults, independent verification
evidence, matching cases and exported files. Review any unresolved outcomes (not
necessarily a benchmark failure for baseline strategies), fault-not-observed rows and
unexpected duplicate effects. Check the browser research view and download links.
Then consider the full pilot and longer repeated research study. The user has completed the quick study; its original actual report is retained at artifacts/experiments/0c1f770f-4f0b-46c2-b1e4-2176ae72420f. Full repeated study remains pending. Do not fill charts with synthetic outcome values or present the design as evidence of performance.
