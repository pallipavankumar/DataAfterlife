# Phase 3 test report

Date: 22 December 2026. Version 0.3.0. **Acceptance confirmed by the user.**

Phase 1 passed 18 tests in the user's terminal. Phase 2 was confirmed passed by the user.
Phase 3 includes new immutable *_0002 migrations, service-local fences, durable jobs,
controlled faults, bounded rechecks and receipt reconciliation.

| Check | Observed result |
|---|---|
| Offline suite | **43 passed**, 17 real-store tests skipped (2.13 seconds) |
| Python compile | Pass |
| Worker entrypoint | Help output generated successfully |
| PostgreSQL migration/worker acceptance | Pending user run (assistant cannot reach the Docker stores) |

Offline checks include prior workflow/verification tests, per-store migration DDL, backoff limits,
pre-commit faults that never invoke the effect, lost ACK and crash signals emitted after effect,
error taxonomy and admin token rejection. These are not measured recovery performance.

Real-store integration checks include all prior acceptance scenarios, five one-shot fault scenarios,
bounded retry exhaustion, invalidated old lease and local stale-token rejection, a real
worker subprocess exit after payment effect followed by a new subprocess after lease expiry, and
the API's durable job acceptance without an in-process task.

Run from normal user PowerShell; stop any API and worker first:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
```

The user confirmed the Phase 3 tests passed. The exact terminal output and timing were not
supplied; this report records that confirmation without inventing executed-test metrics.

Limitations: forward recovery only; no risk-ranked queue, compensation, plan simulation or ML.
Fault wrappers are bounded and synthetic; F7 exits a real worker process, not the database.
The job lease bounds restart detection, and held control-row locks prioritize correctness over
immediate takeover. Full reproducible performance and actual database outage experiments come later.
