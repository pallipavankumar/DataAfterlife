# Phase 5 test report — advisory recovery planner

Version 0.5.0 | 22 December 2026.
Phase 4 accepted per the user's confirmation, without a terminal transcript.

## Scope and observed checks

Five candidate types: RESUME_FORWARD, COMPENSATE, RECONCILE_ONLY,
WAIT_AND_RECHECK, MANUAL_REQUIRED. Read-only double snapshots of actual business
facts and command receipts/outbox, isolated copied-state simulation, invariant
checks, normalized score components and persisted selection evidence.
Migration: control_0004; business stores unchanged at 0002.

| Check | Result |
|---|---|
| Offline suite | 83 passed, 23 integration tests skipped (2.58 s) |
| Phase 5 pure planner tests | 16 passed, including lost-ACK, unknown, outage, concurrent worker, conflicts, retries, expiry, restock, stock scarcity, measured objective |
| Real four-PostgreSQL check | Pending user acceptance; target 106 tests |

The additional three integration tests compare real store snapshots before/after
simulating a lost mock-payment acknowledgement, exercise authenticated API and
historical staleness (including actual worker completion), block unsafe mutations
when the confirm receipt is missing, and detect a changed stock row version.
They use test-only SKU/saga data and targeted cleanup.

## Decisions and limitations

- Forward effects and compensation are simulated using copied facts, including
  stock conservation, ledger net payment and terminal business predicates.
  They are not a live recovery or real financial transaction.
- A matching receipt and outbox plus corresponding business facts is required;
  unknown dispatch with an absent receipt cannot be treated as non-application.
  The actual fenced worker may later reconcile absence authoritatively.
- Ranking minimizes normalized J = .35T + .30C + .20B + .15F by default.
  Observed history needs five finished attempts and three successes; else
  explicitly conservative latency/failure estimates. Cost and disruption are
  demo assumptions; failure is a bounded heuristic, not a calibrated probability.
- Two read-only repeatable-read passes are a change detector, not globally atomic.
  Snapshots, versions and receipts must be revalidated under proper execution
  fencing in Phase 6. Current API responses expose fresh/stale status.
- Simulation persists control evidence only; no order, inventory, payment or
  command-receipt write. No executor or new authorization to perform compensation.
- Existing forward worker remains independent; its transitions stale old plans.
  Full RBAC, model calibration and dashboard are later phases.

## Acceptance

Stop the app and general worker; keep Docker open. Run:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
```

Expected four ready databases and **106 passed**. Do not proceed to Phase 6
until true integration acceptance.

**Acceptance update:** User confirmed completion; exact terminal transcript not supplied. Started Phase 6 on that confirmation.
